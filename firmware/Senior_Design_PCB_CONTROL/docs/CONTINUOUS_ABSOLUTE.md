# Continuous absolute-position mode

Active CONTROL project: continuous mode is enabled. The repository defaults to
the original mode so a checkout remains opt-in. In `Core/Inc/control_config.h`:

```c
#define CONTROL_CONTINUOUS_ABSOLUTE 1 // Continuous absolute tracking
// Set to 0, rebuild and flash to restore the original point-to-point trajectory.
```

This is a compile-time selection, not a RAM SET key. Query CONFIG (`run_commission.py
info`) to verify `continuous_abs=1` in the running dual firmware. The full diagnostic
viewer also shows `tracking=1`. Absolute POSITION wire format, units, ports, S1/S2,
electrical calibration, zeroing and command ownership are unchanged. Vision code
is untouched. Both motors use the selected mode, with their separate existing gains.

## Reference and adaptation

The design follows the reference architecture of position/velocity tracking error
and velocity feedforward, followed by an actuator velocity controller:
[ROS joint trajectory controller documentation](https://control.ros.org/foxy/doc/ros2_controllers/joint_trajectory_controller/doc/userdoc.html).
That reference discusses timed waypoints and position+velocity spline interpolation.
This firmware is **not a port of ROS or its cubic/quintic spline code**. The current
Ethernet interface has no waypoint timestamp or velocity field, so it uses a
position-only streaming adapter. It preserves continuous, rate-limited velocity
commands rather than claiming exact C1/C2 interpolation of unknown future targets.

At each 1-ms control tick, in mechanical units:

```text
error_deg = clamped_latest_absolute_target - measured_position
desired_rpm = target_velocity_feedforward + position_kp * error_deg / 6
desired_rpm = speed / stopping-distance limited
velocity_command = slew(previous_velocity_command, desired_rpm, acceleration * .001)
existing velocity PI -> existing voltage limit -> existing sine commutation
```

No position FIFO, per-command completion wait or trajectory-velocity reset is
introduced. New targets replace the old target immediately. The velocity command
can remain nonzero when passing an intermediate moving target. Inputs are always
absolute mechanical angles, never accumulated relative offsets.

## Target velocity estimate

Accepted POSITION count and arrival time are passed to the controller separately
from command-lease time. HEARTBEAT does not create a velocity observation.
For successive commands, rate is target difference / arrival-time difference.
The estimate is capped at the configured maximum motor RPM. Two consecutive
same-direction increments are required before adding feedforward, so a single
static position step is not interpreted as a moving object.

`CONTROL_TRACKING_FILTER_MS=40` low-passes that rate at the 1-kHz tick.
`CONTROL_TRACKING_VELOCITY_FF=1.0` scales it. Setting this gain to zero disables
feedforward while retaining continuous position-error-to-velocity control.
Repeated identical POSITION commands supply a zero rate. No usable new POSITION
for more than `CONTROL_TRACKING_VELOCITY_MAX_AGE_MS=100` makes raw estimated rate
zero, and the filtered value decays. A long pause or two commands in the same
millisecond does not produce a divide-by-zero or a large invented rate.

This estimate uses arrival times, not camera exposure times or a synchronized
host clock. Noisy targets or irregular delivery can affect feedforward. It is
observable and configurable; hardware tracking quality still needs validation.

## Speed, acceleration, braking and travel

Each motor retains its configured maximum RPM, normal acceleration, voltage
ceiling and coordinate limits. Continuous mode uses normal configured acceleration;
the pan-specific small *rest-to-rest* move policy is not reapplied to every camera
update. Switching the flag to zero restores that original small-move policy.

Near a stationary destination, approach speed is capped using stopping distance.
Toward either command boundary, a stopping-distance envelope is always applied
using measured position and configured acceleration. Existing outward-effort
blocks and measured-travel/overspeed faults remain. If measured motion already
outruns this envelope, its velocity cap overrides ordinary slew. This is a demand
constraint, not a guarantee of physical braking or a replacement for hard-stop
clearance. Available voltage, load and motor behavior still determine deceleration.

No FOC/current-PI conversion was made. The temporary dual software phase-current
magnitude bypass is unchanged. Driver, supply, temperature, encoder/current
validity, STOP, watchdog and command-timeout handling remain.

## Following error and completion

Original mode still checks trajectory-minus-measured position (>30 degrees for
200 ms). In continuous mode the position reference can legitimately jump by
hundreds of degrees, so that difference is not a motor-following violation.
Instead, the controller integrates `(limited_velocity_demand - measured_velocity)`
into a motion-following discrepancy in degrees and uses the same 30-degree / 200-ms
trip condition. It resets on arm/stop and qualified settlement. It catches a stalled
shaft commanded to move without confusing a new destination with a stalled motor.

Completion still requires the measured shaft within 1 degree of the request and
a position span no larger than .5 degree for 250 ms. Continuous mode additionally
requires target-rate estimate below .5 RPM and limited velocity demand below
2 RPM. Target changes reset the stable window. Completion never blocks acceptance
of new POSITION commands. A moving tracking stream normally does not report settled.

## Diagnostics

In continuous mode the legacy `trajectory_deg` field means the direct position
reference (the clamped target), not an acceleration-limited intermediate position.
`trajectory_rpm` is the continuous limited velocity demand. These two fields are
not a differentiable pair in this mode. The viewer shows the mode explicitly.
The target-minus-trajectory planner gap is therefore zero by design; do not compare
that metric directly with the original mode.

`g_axis_status[i].servo` exposes:

* `tracking_target_rpm`: filtered estimated target rate before FF scaling.
* `tracking_velocity_rpm`: limited velocity request to the existing PI loop.
* `tracking_following_deg`: integrated motion discrepancy used for fault monitoring.
* `target_deg`, `position_deg`, `velocity_rpm`, `voltage_saturated`: existing fields.

DIAG adds `continuous_abs`, `target_v_mrpm`, and `follow_mdeg`; the terminal viewer
records those as optional extra columns and displays their human units. Existing
read-only paired MOTION feedback is unchanged.

## First hardware comparison

Flash the new Debug image, calibrate/zero normally and keep vision commands
absolute. Start with modest motion away from pan's ends. Run the same camera
trajectory with the same load while recording:

```powershell
py -3 .\Tools\live_telemetry.py --duration 30 --out logs\continuous_tracking
```

Compare measured target error, oscillation, requested/measured RPM, feedforward
estimate, voltage saturation, accepted-command timing and following discrepancy.
The previous gains are starting values; no claim of optimality under the camera
load is made. To compare the old planner, set the flag to zero, rebuild/flash,
recalibrate/zero and repeat the same motion. Do not increase gains, voltage, speed
and acceleration together while comparing modes.

Host verification covers original-mode regressions, continuous steps, moving
ramps, large retargets, reversals, normal acceleration/speed bounds, endpoint
velocity demand, static settlement, isolated steps, repeated/sub-ms commands,
stale target-rate decay, stalls and retained faults. The simulated actuator is
ideal and does not establish real electrical, thermal or mechanical performance.
