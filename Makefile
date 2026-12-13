KDIR ?= /lib/modules/$(shell uname -r)/build

.PHONY: all clean calibrate test
# Keep outputs in build/ even with Kbuild versions that ignore MO=.
all: build/rdmsr_bench.c build/Kbuild
	$(MAKE) -C "$(KDIR)" M="$(CURDIR)/build" modules

build/rdmsr_bench.c: rdmsr_bench.c
	mkdir -p build
	cp $< $@

build/Kbuild: Makefile
	mkdir -p build
	printf '%s\n' 'obj-m := rdmsr_bench.o' > $@

test:
	python3 -m unittest discover -s tests -v

clean:
	rm -rf -- "$(CURDIR)/build"

# One hook: validate CSV, generate shared calibration, build the three stubs.
calibrate:
	python3 calibrate.py "$(CSV)"
	$(CC) $(CPPFLAGS) $(CFLAGS) -Wall -Wextra -Ibuild vmx_main.c -o build/vmx_main
	$(CC) $(CPPFLAGS) $(CFLAGS) -Wall -Wextra -Ibuild vmx_entry_exit.c -o build/vmx_entry_exit
	$(CC) $(CPPFLAGS) $(CFLAGS) -Wall -Wextra -Ibuild vmx_other.c -o build/vmx_other
