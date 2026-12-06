# Live tracking diagnostics

## Fast paired feedback (MOTION extension)

The large DIAG dashboard defaults to 20 Hz. That is a host polling choice, not
a firmware position publication limit. Servo position is updated at 1 kHz from
interrupt-driven I2C encoder samples (roughly 1 kHz with maintenance-read gaps).
STATUS already reads that live servo state, not the 50-ms debugger telemetry.
There is no unsolicited position push; replies are sent when a host requests them.
The actual vision polling/cache cadence is outside this project and was not changed.

The new `MOTION` request returns a **coherent pair** of tilt and pan positions
and velocities in one compact reply. It also includes a request session/sequence
echo, MCU snapshot time, the actual encoder timestamp used for each servo
position, sample age, state, fault, and mechanical-zero flag. It is read-only and
can be requested from either axis port without taking command ownership. It does
not obtain a new encoder measurement on demand or extrapolate old position.

```powershell
py -3 .\Tools\motor_feedback.py --rate-hz 200 --duration 30
```

After rebuilding/flashing this extension, this test requests **200 paired replies
per second**, or one pair every 5 ms. It prints actual achieved reception rate,
sample ages, RTT, faults and zero flags, and records CSV. `--rate-hz 500` can be
used to measure a higher requested rate, but 500 Hz is not a verified hardware
throughput guarantee. The tool never modifies vision code or motor commands.
The firmware must continue servicing motor work; requesting arbitrarily faster
feedback does not create fresher encoder samples.

`motor_feedback.py` also exposes the independent `MotorFeedback` reader class.
Its background receiver overwrites a single latest-frame slot rather than queuing
positions. Responses must echo the current session/sequence; delayed, duplicate,
or unrelated responses cannot overwrite a newer frame. `latest(max_age_ms=50)`
returns a copied frame or raises if its conservative age bound exceeds 50 ms.
This is a caller-side data check and never trips or disables the motors itself.
The bound adds MCU sample age + full request RTT + time in the host cache. It is
not a synchronized one-way timing measurement. The caller must also inspect
`zero0/1`, `state0/1`, and `fault0/1` before using the coordinates for control.

MOTION is added alongside STATUS/DIAG; existing vision polling behavior does not
automatically change. Raising this standalone reader's rate does not update
another process's cached positions. The vision owner can later choose to use this
endpoint without changing firmware again. Image capture/processing timestamps
also matter: a current motor position may not correspond to an older camera
frame. Faster position polling alone does not establish the cause of oscillation.

Wire request: `G1 <session> <sequence> MOTION`. Reply prefix `M1`, with signed
millidegree positions `p0_mdeg`, `p1_mdeg`, milli-RPM velocities `v0_mrpm`,
`v1_mrpm`, microsecond `sample0_us` / `sample1_us`, and `age0_us` / `age1_us`.
`age=4294967295` marks rejected/unavailable encoder continuity. Counters wrap
at 32 bits; explicit firmware age fields avoid requiring synchronized clocks.
Encoder timestamps are I2C-read completion times; they do not include the AS5600's
internal sensing/filter delay or identify camera exposure time.

## Full diagnostic dashboard

Rebuild and flash the CONTROL project once for this protocol extension. Calibrate
and zero after reset, then run the vision command sender as usual. In a **second
terminal** in this project:

```powershell
py -3 .\Tools\live_telemetry.py
```

For a full dashboard, enlarge the terminal (roughly 160 columns by 55 rows), or
use `--full`. Short terminals automatically show a summary; all fields are still
logged. For one-line status suitable for terminal scrollback:

```powershell
py -3 .\Tools\live_telemetry.py --plain
py -3 .\Tools\live_telemetry.py --axis 0 --duration 30 --out logs\camera_tilt
```

Standard library only; no pip packages needed. Default fast polling is 20 Hz per
axis and health polling is 2 Hz. `--rate-hz` supports 1..50, but laptop polls are
not synchronized MCU traces. Both UDP replies remain below the 1500-byte IP MTU.
The diagnostic additions do not change the gains, calibration voltages, speed,
acceleration, travel limits, watchdogs, or motor-control scheme.

## Read-only behavior

The viewer sends only CONFIG, DIAG and HEALTH. These requests bypass command
ownership without acquiring it, changing sequence state, renewing any command
lease, arming, calibrating or disabling. Ctrl-C closes this viewer without stopping
the independent vision sender. It is **not a motor STOP tool**; S2 remains STOP.
If the vision sender stops, the viewer cannot keep its command lease alive.

Old firmware responds `ERR syntax`; install the new firmware. A single-axis build
responds `supported=0`. The active feature is for the dual-axis build.

## Motion meanings

* **RX** (`rx_mdeg`): latest accepted absolute Ethernet POSITION, even before the
  next control tick. It is not renewed or changed by a HEARTBEAT. Rejected packets
  do not change it. Retained after a normal stop; `valid` shows command validity.
* **Effective target**: control target after per-axis endpoint clamping.
* **Trajectory**: the PCB's acceleration/speed-limited reference at this instant.
* **Measured position**: encoder position relative to the captured mechanical zero.
  It is unwrapped, so can be negative or beyond one turn if physically moved there.
* **From viewer start**: measured position minus the first observed measurement.
* **Velocity demand**: trajectory feedforward plus position correction, limited to
  the configured speed. This can differ from trajectory velocity.
* **Measured acceleration**: change in filtered encoder RPM over at least 20 ms.
  It is an estimate, not a precision acceleration sensor. Encoder quantization and
  velocity filtering introduce noise/delay. It updates in firmware, independent
  of host polling. Trajectory acceleration is the 1 ms reference-speed derivative;
  final reference snapping or a stop can create a diagnostic spike.
* **Requested V**: velocity PI voltage before saturation. **Applied Vq** is the
  last fast commutation command, which can differ in sign due to electrical
  polarity. When PWM is off, these fast-path fields can retain their last values;
  inspect state/PWM before interpreting them as applied physical effort.
* **Limit V**: current min(run volts, compile-time ceiling, bus voltage * .25).
  `sat` is the last velocity-loop saturation flag. Duty is reported in thousandths
  of full scale (250 means 25%). This is voltage-mode control, not current PI.

## How to localize a tracking bottleneck

| Observation | Where to investigate |
|---|---|
| RX is late, irregular or jumps while object motion is smooth | Camera frame rate, detections, pixel-to-angle conversion, host scheduling, command publisher |
| RX age grows but lease age remains small | Heartbeats keeping an old target alive; check vision freshness |
| Effective target differs from RX | Command endpoint clamping |
| Target-minus-trajectory is large while trajectory-minus-measured is small | PCB trajectory limiting/replanning, speed/acceleration policy; more PI gain will not remove this gap |
| Trajectory-minus-measured is large, requested voltage exceeds limit | Effort saturation/load/bus limit; do not infer that a gain increase creates more available effort |
| Trajectory-minus-measured is large without saturation | Feedback gain, friction, inertia, mechanical load, commutation and velocity estimate |
| RX is smooth but measured RPM fluctuates near rest | Encoder quantization/filtering, mechanical vibration or loop behavior; inspect position as well |
| Driver or ADC/encoder ages/errors change | Acquisition/driver/timing path before gain tuning |

The rolling RMS values summarize up to 10 seconds of observed samples. They
separate target-to-measured, effective-target-to-trajectory, and trajectory-to-
measured errors; RMS quantities do not add algebraically. Reported saturation
fraction is sampled at the host poll rate and can miss brief events. These
indicators localize likely sources; they do not identify causation alone.

## Command timing and faults

Accepted POSITION count, last interval, min/max interval and position age are
per-axis and reset on MCU reset. They span pauses/stops too; a large maximum may
be an intentional idle gap. The millisecond timebase cannot resolve sub-ms
arrival intervals. Lease age is separate and can be renewed by heartbeat.

DIAG shows the current servo fault name/state. HEALTH includes board-layer fault,
shared driver-trip source, all seven cached DRV8304 registers, driver read mask,
failed register, GPIO-level permission/ready flags, ADC errors and masks, current
and temperature validity, weak-field acceptance and frozen first-trip evidence.
Registers are **cached configuration/verification reads**, not an SPI transaction
per telemetry request. After shutdown they may be the last pre-fault reads and
must not be presented as a definitive fresh driver-fault cause. `read_mask` says
which registers were read. The shared nFAULT trip source can still record a
brief event when cached registers do not show its cause.

HEALTH also appends optional `f_` fields from the **frozen first trip input**,
not the current post-shutdown input. They are meaningful only when `trip=1`:
`f_enc_ok` (transport), `f_enc_status` (raw AS5600 status), `f_cur_ok`,
`f_analog_ok`, `f_zero_ok`, `f_drv_ok`, `f_hard`, `f_bus_mv`, `f_adc_failed`,
and `f_raw_a/b/c` (current ADC codes). `f_mask` decodes the failed predicates:

| Bit | Predicate that failed at the captured trip |
|---|---|
| 0 | Current valid |
| 1 | Current age |
| 2 | Current zero ready |
| 3 | Encoder transport |
| 4 | Encoder age |
| 5 | Encoder magnet-detected bit |
| 6 | Driver good |
| 7 | Hard fault was asserted |
| 8 | Valid/in-range bus voltage |
| 9 | Analog valid |
| 10 | Valid/in-range temperature |
| 11 | Encoder continuity/reject code |

This mask describes captured conditions; several can fail together. It is not
a hardware root-cause classification. In particular `trip_enc=ACCEPTED` can be
the preceding 1-kHz encoder result, while a later fast callback sees failed
transport or a missing magnet-detected bit. The frozen bits resolve that ambiguity.
After a trip, leave this read-only viewer running another second before resetting
so its 2-Hz HEALTH poll records the frozen details. RESET erases them; ordinary
STOP/DISABLE does not. Old firmware without these optional fields remains readable.

Current readings remain unqualified in the existing dual voltage mode. The
temporary software phase-magnitude bypass remains explicit (`phase_trip=0`);
this work does not enable current regulation or establish safe motor heating.
The PCB NTC is not a motor winding-temperature measurement.

Ethernet reports negotiated Mbps/duplex, frame counters, malformed packet count,
application command rejection count, owner rejection count, and sequence rejection
count. The last rejection timestamp/axis refers to **application-level** command
rejection, not every malformed/owner/sequence packet. These are global counters,
so they can increase due to either endpoint. The negotiated PHY speed does not
measure application throughput.

## Wire format and logs

Both new read-only operations use the existing command envelope:

```text
G1 12345 1 DIAG
G1 12345 2 HEALTH
```

Replies are `D1 key=value ...` and `H1 key=value ...`. All motion, RPM, RPM/s,
voltage, current and temperature integers are scaled by 1000. Ages are unscaled
microseconds/milliseconds as named. INT32_MIN (`-2147483648`) means an unavailable
or nonfinite scaled measurement. Counter and bitmask fields are unsigned values.

CSV rows contain `d_` fast fields and the most recent `h_` health fields. `d_ms`
and `h_ms` are the separate MCU snapshot times. `health_host_age_s` explicitly
records the age of the cached health reply, and `rtt_ms` records the DIAG
round-trip time. The two axes are queried sequentially; they are not an atomic
simultaneous capture. JSON contains starting CONFIG readbacks, host errors and
the recent summary. On packet failure, the dashboard marks communication errors
and retries on later polls, but never changes the motor state. A MCU reset is
recognized from the timestamp and starts a fresh rolling window/viewer reference.

For a useful comparison, record 20--30 seconds on the same camera trajectory with
the same load/configuration. Keep command sending in the vision process. Send
the CSV and JSON paths afterward so planner gaps, inner-loop gaps, saturation,
faults and command cadence can be compared together.
