# Camera tracking fault: 2026-10-29 16:58 run

Inputs: `run-20261029-165808-728727-73616.log`, matching telemetry JSON and CSV
from the user's Downloads folder. Source analysis uses the active CONTROL project.

## Established sequence

1. Both motors ran in continuous absolute mode, with tilt position Kp=11 and pan
   Kp=10, max speed 110 RPM, accelerations 150 / 199.502 RPM/s, run limit 6 V.
2. At MCU time **678428 ms**, tilt / axis 0 / J3 captured a first
   **SERVO_FEEDBACK (2)** fault while **SERVO_RUNNING (7)**.
3. The final snapshot shows tilt FAULT with zero invalidated. Pan is READY,
   fault=0: shared shutdown stopped it rather than an independent pan fault.
4. At MCU time **678431 ms**, an application command to pan was rejected.
   The host then raised `ERR G1 3650586032 3456`. This was after the firmware
   trip, not evidence that Ethernet loss caused it.

The last ordinary CSV sample is 7 ms before the fault (axis 1) and 13 ms before
it (axis 0). The first-trip evidence is in the JSON final snapshot and the log's
TELEMETRY_FINAL records, not an ordinary CSV fault row.

## Frozen evidence available in this recording

| Item | Value | Interpretation |
|---|---:|---|
| Fault / trip state | 2 / 7 | Generic feedback rejection in RUNNING |
| Encoder sample age at trip | 1567 us | Below the 4000-us control limit |
| Current frame age at trip | 4 us | Below the 300-us dual limit |
| Last stored encoder reject | ACCEPTED | Does not prove fast-path encoder validity at the later instant |
| Board fault / driver trip | 0 / NONE | No board-layer driver trip was recorded |
| ADC errors / failed mask | all 0 / 0 | No regular ADC stream error was logged |
| Last observed following discrepancy | only a few degrees | Not a following-error trip |
| PHY state | LINK_UP, 100 Mb/s full duplex | Link was still operating |

The fast commutation function maps several independent checks to SERVO_FEEDBACK.
The original HEALTH reply did not publish the frozen `encoder_transport`, raw
encoder status, `current_valid`, `analog_valid`, `zero_ready`, `driver_good`,
`hard_fault`, or bus voltage. It published only the two ages and the previous
encoder reject code. **This recording cannot uniquely identify the failing
predicate.** A recent sample can be invalid; sample age is not validity.

Tilt zero changing from true to false establishes that encoder continuity was
invalidated during/after this event. Source code invalidates zero when encoder
transport/magnet/freshness/continuity is rejected, not on a normal stop. This
makes a transient encoder transport or magnet-detected interruption a leading
suspect. It does not prove which predicate first caused the fast-path trip, and
does not exclude a driver/live-level or current-validity event at that instant.
The weak-field warning alone is allowed by this build and is not a sufficient cause.

The board was reset before the remaining frozen trip input could be inspected.
That reset erased the missing details; they cannot be reconstructed from these logs.

## What not to infer from shutdown values

`driver_good=0`, `current_valid=0`, zero-calibration-not-ready and large converted
current values after driver sleep are shutdown observations. They are not proof
of the original cause or a real overcurrent. Driver registers are cached verification
reads and can predate the event; zero cached fault registers do not exclude every
brief physical nFAULT event.

## Before-fault operating observations

There are 363 RUNNING CSV samples per axis, roughly 18 s of motion.
No sampled voltage saturation was reported. Requested PI effort stayed between
approximately -1.05 and +0.99 V for tilt and -1.73 and +1.87 V for pan, versus
the 6 V ceiling. Peak sampled shaft speed was about 38.2 RPM, below 110 RPM.
Health samples during this interval show bus near 24 V and NTC below 30 C.
Those sampled observations do not rule out an unobserved transient.

Actual host feedback rate during tracking was typically about 55--66 Hz despite
the 100-Hz request setting. Logged feedback age was usually in the tens of ms;
DIAG round-trip time was approximately 6 ms median. This can matter to tracking
latency but does not explain the recorded MCU-local feedback rejection by itself.

## Diagnostic addition for the next run

HEALTH now appends a frozen-predicate mask and first-trip validity bits, raw encoder
status, bus voltage, ADC failed mask, and raw current ADC values. The terminal viewer
decodes and records them. No gain, limit, fault threshold, motor-control behavior,
or vision code was changed for this diagnostic addition.

After flashing the diagnostic build and calibrating/zeroing, run the independent
read-only viewer while running the unchanged vision system:

```powershell
py -3 .\Tools\live_telemetry.py --out logs\camera_fault_capture
```

If the board faults, leave the viewer running at least one more second so HEALTH
captures the frozen trip. The viewer cannot arm or keep a motor command alive.
Save CSV/JSON before resetting. The frozen fields survive a normal DISABLE/STOP;
they do not survive MCU reset.
