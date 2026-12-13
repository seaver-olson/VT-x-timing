# VMCALL

**Status:** Hardware collector not implemented.

**Measurement:** exit-path.

Use VMCALL as the trigger within a [launch or resume record](../FORMAT.md#guest-transitions).
Require a fresh guest token, reason 18, the expected guest RIP and length 3.
Keep initial host handling outside the interval. Use a separate fixture
for injected events even when the handler also exits through VMCALL.

Follow the shared [measurement contract](../../CALIBRATION.md). Preserve raw readings and the success evidence before making a gem5 timing claim.
