# Current dual-axis tracking checkpoint — 2026-10-29

This checkpoint captures the active CONTROL project's source and reset defaults.
Both axes use encoder-based sinusoidal voltage commutation, independent velocity
PI gains, Ethernet commands, and continuous absolute position mode. Current PI
remains disabled. Runtime Ethernet SET changes remain RAM-only.

| Reset setting | Tilt / J3 / axis 0 | Pan / J4 / axis 1 |
|---|---:|---:|
| UDP port | 5005 | 5006 |
| Velocity Kp | 0.215 | 0.43 |
| Velocity Ki | 18.795 | 42.3 |
| Position Kp | 11 | 10 |
| Maximum RPM | 110 | 110 |
| Acceleration, RPM/s | 150 | 199.502 |
| Run voltage limit, V | 6 | 6 |
| Calibration voltage, V | 3 | 3 |
| Command range, degrees | 2–358 | 2–337 |

`CONTROL_DUAL_AXIS=1` and `CONTROL_CONTINUOUS_ABSOLUTE=1` are enabled by default.
See CONTINUOUS_ABSOLUTE.md for command-rate estimation and velocity shaping;
LIVE_TELEMETRY.md for read-only feedback and frozen fault diagnostics;
TRACKING_EMULATOR.md and TRACKING_TUNING.md for host tests.

This is a usable tracking checkpoint, not a declaration that all hardware issues
are resolved. A subsequent tilt fault snapshot showed `encoder_transport=false`
with otherwise healthy driver/current/analog checks and a fresh encoder timestamp.
The I2C error code is still needed to distinguish timeout, NACK, and bus errors.
See CAMERA_FAULT_20261029.md for the earlier recording's separate evidence.

The existing temporary dual-axis software phase-current magnitude bypass remains
enabled. Invalid/stale feedback checks and hardware driver protection remain.
No gains, fault checks, or motion behavior were changed as part of publishing
this checkpoint; test expectations were updated to match the active defaults.
