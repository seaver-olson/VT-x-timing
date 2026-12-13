// SPDX-License-Identifier: GPL-2.0
/* Native Intel x86-64 RDMSR timing. No MSR writes or VMX state changes. */
#include <linux/module.h>
#include <linux/cpu.h>
#include <linux/mm.h>
#include <linux/proc_fs.h>
#include <linux/seq_file.h>
#include <linux/slab.h>
#include <asm/msr.h>
#include <asm/processor.h>
#include <asm/tsc.h>
#if __has_include(<asm/cpuid/api.h>)
#include <asm/cpuid/api.h>
#endif

#define WARMUP_PAIRS 1000

static unsigned int cpu = 3;
static unsigned int samples = 10000;
static unsigned int msr = 0xe8;
module_param(cpu, uint, 0444);
module_param(samples, uint, 0444);
module_param(msr, uint, 0444);
MODULE_PARM_DESC(msr, "Read-only target: 0xe8 APERF, 0xe7 MPERF, or 0x10 TSC");

struct sample { u64 empty, rdmsr; };
static struct sample *results;
static struct proc_dir_entry *entry;
static u32 signature, core_type, tsc_den, tsc_num, crystal_hz, kernel_tsc_khz;
struct feedback { u64 aperf, mperf; };
static struct feedback before, after;
static bool have_feedback;

static bool read_counter(u32 index, u64 *value)
{
	u32 lo, hi;

	if (rdmsr_safe(index, &lo, &hi))
		return false;
	*value = ((u64)hi << 32) | lo;
	return true;
}

/* Same order at both ends. This covers the full sampling loop, including
 * interrupts and scheduling between pairs. Do not infer per-pair cycles.
 */
static bool read_feedback(struct feedback *f)
{
	return read_counter(0xe8, &f->aperf) && read_counter(0xe7, &f->mperf);
}

/* One asm block prevents compiler motion into the measured interval.
 * LFENCE before the ending RDTSC waits for RDMSR to complete. The two
 * variants have identical brackets and ECX setup; only RDMSR differs.
 * Start timestamp register copies and fences are included in both.
 */
#define MEASURE(body) do { \
	u32 lo, hi, start_lo, start_hi; \
	asm volatile("lfence\n\trdtsc\n\tlfence\n\t" \
		     "movl %%eax, %2\n\tmovl %%edx, %3\n\t" \
		     "movl %4, %%ecx\n\t" body \
		     "lfence\n\trdtsc\n\tlfence" \
		     : "=&a" (lo), "=&d" (hi), \
		       "=&r" (start_lo), "=&r" (start_hi) \
		     : "r" (msr) : "rcx", "memory"); \
	return (((u64)hi << 32) | lo) - (((u64)start_hi << 32) | start_lo); \
} while (0)

static noinline u64 measure_empty(void) { MEASURE(""); }
static noinline u64 measure_rdmsr(void) { MEASURE("rdmsr\n\t"); }

static long collect(void *unused)
{
	unsigned int i;
	unsigned long flags;
	u32 ignored, max_leaf;
	u64 value;
	const struct cpuinfo_x86 *info = &cpu_data(cpu);

	/* Record identity on the worker CPU. Logical CPU numbering on a
	 * hybrid part does not tell us whether this is a P-core.
	 */
	if (info->x86_vendor != X86_VENDOR_INTEL ||
	    cpu_has(info, X86_FEATURE_HYPERVISOR) ||
	    !cpu_has(info, X86_FEATURE_MSR) || !cpu_has(info, X86_FEATURE_TSC) ||
	    !cpu_has(info, X86_FEATURE_CONSTANT_TSC) ||
	    !cpu_has(info, X86_FEATURE_NONSTOP_TSC))
		return -ENODEV;
	if (msr != 0x10 && !cpu_has(info, X86_FEATURE_APERFMPERF))
		return -ENODEV;
	max_leaf = cpuid_eax(0);
	signature = cpuid_eax(1);
	if (max_leaf >= 0x1a)
		core_type = cpuid_eax(0x1a) >> 24;
	if (max_leaf >= 0x15)
		cpuid_count(0x15, 0, &tsc_den, &tsc_num, &crystal_hz, &ignored);
	kernel_tsc_khz = tsc_khz;

	/* Fault-safe probe before using bare RDMSR in the timed path. */
	if (!read_counter(msr, &value))
		return -EIO;
	for (i = 0; i < samples + WARMUP_PAIRS; i++) {
		struct sample s;
		/* Only a pair of measurements with interrupts disabled at a time.
		 * NMI/SMI noise remains visible in the raw distribution.
		 */
		preempt_disable();
		if (smp_processor_id() != cpu) {
			preempt_enable();
			return -EXDEV;
		}
		local_irq_save(flags);
		if (i == WARMUP_PAIRS && msr != 0x10)
			have_feedback = read_feedback(&before);
		if ((i - WARMUP_PAIRS) & 1) {
			s.rdmsr = measure_rdmsr();
			s.empty = measure_empty();
		} else {
			s.empty = measure_empty();
			s.rdmsr = measure_rdmsr();
		}
		if (i + 1 == samples + WARMUP_PAIRS && have_feedback)
			have_feedback = read_feedback(&after);
		local_irq_restore(flags);
		preempt_enable();
		if (i >= WARMUP_PAIRS)
			results[i - WARMUP_PAIRS] = s;
		cond_resched();
	}
	return 0;
}

/* One seq_file record per pair keeps a million-row export from requiring
 * one multi-megabyte output buffer and repeated formatting of the full run.
 */
static void *bench_start(struct seq_file *m, loff_t *pos)
{
	if (!*pos)
		return SEQ_START_TOKEN;
	if (*pos > samples)
		return NULL;
	return &results[*pos - 1];
}

static void *bench_next(struct seq_file *m, void *v, loff_t *pos)
{
	++*pos;
	return bench_start(m, pos);
}

static void bench_stop(struct seq_file *m, void *v)
{
}

static int bench_show(struct seq_file *m, void *v)
{
	const struct sample *s = v;
	unsigned int i;

	if (v != SEQ_START_TOKEN) {
		i = s - results;
		seq_printf(m, "%u,%llu,%llu\n", i, s->empty, s->rdmsr);
		return 0;
	}
	seq_printf(m, "# cpu=%u msr=0x%x samples=%u units=tsc_ticks "
		   "warmup=%u order=empty_first_even signature=0x%x core_type=0x%x "
		   "kernel_tsc_khz=%u tsc_den=%u tsc_num=%u crystal_hz=%u",
		   cpu, msr, samples, WARMUP_PAIRS, signature, core_type,
		   kernel_tsc_khz, tsc_den, tsc_num, crystal_hz);
	if (have_feedback)
		seq_printf(m, " aperf_start=%llu mperf_start=%llu "
			   "aperf_end=%llu mperf_end=%llu",
			   before.aperf, before.mperf, after.aperf, after.mperf);
	seq_puts(m, "\nsample,empty_ticks,rdmsr_ticks\n");
	return 0;
}

static const struct seq_operations bench_ops = {
	.start = bench_start,
	.next = bench_next,
	.stop = bench_stop,
	.show = bench_show,
};

static int __init bench_init(void)
{
	long ret;
	if (!samples || samples > 1000000 ||
	    (msr != 0xe8 && msr != 0xe7 && msr != 0x10))
		return -EINVAL;
	results = kvcalloc(samples, sizeof(*results), GFP_KERNEL);
	if (!results)
		return -ENOMEM;
	cpus_read_lock();
	if (cpu >= nr_cpu_ids || !cpu_online(cpu))
		ret = -EINVAL;
	else
		ret = work_on_cpu(cpu, collect, NULL);
	cpus_read_unlock();
	if (ret)
		goto free_results;
	entry = proc_create_seq("rdmsr_bench", 0400, NULL, &bench_ops);
	if (!entry) {
		ret = -ENOMEM;
		goto free_results;
	}
	pr_info("rdmsr_bench: %u samples on CPU %u, MSR 0x%x; /proc/rdmsr_bench\n",
		samples, cpu, msr);
	return 0;
free_results:
	kvfree(results);
	return ret;
}

static void __exit bench_exit(void)
{
	proc_remove(entry);
	kvfree(results);
}
module_init(bench_init);
module_exit(bench_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Ordered TSC measurement of native RDMSR and empty brackets");
