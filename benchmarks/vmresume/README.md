# VMRESUME

**Status:** Hardware collector not implemented.

**Measurement:** entry-exit.

Use a launched VMCS and verified guest execution. Match the guest and exit to VMLAUNCH where possible; the difference is not standalone entry latency.

Follow the shared [measurement contract](../../CALIBRATION.md). Preserve raw readings and the success evidence before making a gem5 timing claim.
