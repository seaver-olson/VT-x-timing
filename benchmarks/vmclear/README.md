# VMCLEAR

**Status:** Hardware collector not implemented.

**Measurement:** root-instruction.

Separate current, active noncurrent and inactive targets. Record prior
launch state and modifications. Verify the expected current pointer and
test the launch lifecycle outside the bracket. Launch state cannot be
sampled by VMREAD.

Follow the shared [measurement contract](../../CALIBRATION.md). Preserve raw readings and the success evidence before making a gem5 timing claim.
