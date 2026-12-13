# VMXOFF

**Status:** Hardware collector not implemented.

**Measurement:** root-instruction.

Begin in VMX root operation after clearing active VMCSs. Keep VMXON and
teardown bookkeeping outside the sample. Verify return flags and a fresh
root cycle outside the bracket.

Follow the shared [measurement contract](../../CALIBRATION.md). Preserve raw readings and the success evidence before making a gem5 timing claim.
