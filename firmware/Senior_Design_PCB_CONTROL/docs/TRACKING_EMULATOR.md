# Tracking emulator

`Tools/tracking_emulator.py` uses the existing dual firmware and the Python
standard library. No firmware flash, gain change, calibration or zero change is
performed. It sends absolute tilt/pan angle targets on UDP5005/5006, back-to-back;
these are not an atomic paired command. Physical S1 still arms both motors.
S2, Ctrl-C, exceptions and normal completion stop both. A timeout never rearms.

## First run

Start with both axes calibrated, zeroed, READY and no other control client running.
The current dual firmware has its temporary software current-magnitude bypass;
current sensing remains unqualified. Keep voltage/gains/limits unchanged.

    py -3 .\Tools\tracking_emulator.py --dry-run
    py -3 .\Tools\tracking_emulator.py

The default first queues170deg on each motor. Press S1 once. After both axes
reach/stabilize at their centres, streaming begins:30s total,10s each of sine,
triangle and steps. Targets stay155..185deg. Command updates25Hz, status polling
up to20Hz. There is no per-target settle/dwell during tracking. At the end the
last position is held until stable, then both drives are disabled.

The status telemetry rate is an upper bound: synchronous request/response latency
can lower both actual rates. Missed command intervals are skipped, never replayed
in a burst. The report records actual command gaps, missed intervals, effective
command rate, per-request ACK round trips, and tilt/pan send skew. STOP or a
controller fault cancels the session. Firmware command leases remain enforced.

## Repeatable update-rate and motion tests

Compare the same reference and settings, changing only command update rate:

    py -3 .\Tools\tracking_emulator.py --profile sine --duration 30 --rate-hz 10 --out logs\tracking_10hz
    py -3 .\Tools\tracking_emulator.py --profile sine --duration 30 --rate-hz 25 --out logs\tracking_25hz
    py -3 .\Tools\tracking_emulator.py --profile sine --duration 30 --rate-hz 50 --out logs\tracking_50hz

S1 is required for each new invocation. Do not change gains while comparing.
--profile accepts sine,triangle,steps,mixed. --period8 sets the sine/triangle
period in seconds; step interval is period/4. --tilt-centre/--pan-centre and
--tilt-amplitude/--pan-amplitude are degrees. References are validated against
both fixed geometry and actual firmware CONFIG min/max before commands are sent.
--duration is streaming time, excluding arming/centring/final hold. --telemetry-hz
sets status polling, separate from command rate. A slower physical response to a
new target is measured rather than treated as per-frame failure.

## Controlled interruption tests

After the centring stage, stop all motion commands and heartbeats at stream t=5s:

    py -3 .\Tools\tracking_emulator.py --profile sine --interrupt-at 5 --failure-mode silence --out logs\tracking_link_loss

The socket remains connected so read-only STATUS can confirm the result. At
least one axis must report command timeout9, both must be inhibited. Observe
for1s, disable, end; no automatic rearm. Reset and recalibrate/zero afterward
because the firmware fault is latched. This tests command loss, not Ethernet
PHY cable/link detection. Pulling the cable is a separate test: the script
will save the communication failure and attempt DISABLE; board lease/link
handling must stop the motors without a successful reply.

Simulate a frozen camera feed with a host freshness watchdog:

    py -3 .\Tools\tracking_emulator.py --profile sine --interrupt-at 5 --failure-mode vision-freeze --vision-timeout 0.25 --out logs\tracking_camera_loss

Fresh targets and heartbeats stop immediately. At250ms the HOST sends DISABLE.
Both axes must inhibit without a controller fault. This validates emulator-side
camera freshness handling. Existing PCB firmware cannot distinguish a frozen
camera if a separate client keeps renewing old targets/heartbeats. The actual
vision program must adopt the freshness rule, or firmware needs a separate
vision-frame freshness protocol before relying on board-side enforcement.

## Reports

CSV stores laptop timestamps, phase/frame/axis, requested target, firmware-echoed
target, measured position, error, RPM, state/fault/settled, command send time and
ACK round-trip time. JSON includes actual firmware CONFIG, initial status,
completion/failure, cleanup acknowledgments, stream timing and per-axis/profile
RMS/p95/max error, fraction within1deg and peak sampledRPM. Sine/triangle also
have a coarse apparent following-delay estimate from0..1s. A search-boundary
result is inconclusive, not a measured physical limit.

These are laptop-polled samples, not high-rate physical instrumentation. ACK
round-trip time is not motor response delay. Tracking errors include phase lag
and intentional step transients; step RMS is not a steady-state accuracy claim.
Metrics exclude initial centring and final hold. Compare identical profiles,
periods and amplitudes at different update rates. Unexpected errors cancel
both axes and preserve logs. No automatic gain optimization or gain application.

Software verification: simulated clocks/motors cover bounds, streaming without
per-frame settle waits, command-loss timeout, host camera timeout, network-failure
cleanup, final reports and a known delayed sine. No hardware motion was executed
by the agent while developing this tool.

## Random motion with explicit speed and acceleration bounds

No firmware change is needed. The generator uses independent seeded pan/tilt
waypoints joined by quintic curves, with zero velocity/acceleration at each
waypoint and no intentional dwell. Each move randomly selects40..100% of its
stage's speed and acceleration ceilings. The curve duration is computed from
the analytic derivative maxima, not by clipping a position curve afterward.
Both axes remain inside centre +/- amplitude; final stage endpoints are at rest.
The seed, settings and complete segment plan are saved so a trial is repeatable.

First run a three-stage suite over110..230deg on both motors:

    py -3 .\Tools\tracking_emulator.py --profile random-suite --duration 90 --tilt-amplitude 60 --pan-amplitude 60 --seed 1 --out logs\tracking_random_suite

Press S1 once. After initial centring, the stages last30s each:

| Stage | Reference speed ceiling | Reference acceleration ceiling |
|---|---:|---:|
| Slow |5RPM|15RPM/s|
| Medium |15RPM|50RPM/s|
| Fast |30RPM|100RPM/s|

These ceilings describe the generated target motion, not firmware gain/limit
changes or guaranteed measured motor speed. Short moves may never reach a speed
ceiling. Position samples are rounded to millidegrees for UDP; analytic bounds
apply to the continuous reference before that quantization and packet timing.
A missed command interval can skip samples; the report retains timing evidence.
Firmware speed/acceleration/current/STOP behavior is unchanged.

A single custom-demand run:

    py -3 .\Tools\tracking_emulator.py --profile random --duration 60 --tilt-amplitude 60 --pan-amplitude 45 --max-rpm 20 --accel-rpm-s 60 --seed 2 --out logs\tracking_random_custom

--max-rpm and --accel-rpm-s here are REFERENCE bounds, not firmware SET commands.
For different bounds on each motor, use --tilt-max-rpm, --pan-max-rpm,
--tilt-accel-rpm-s and --pan-accel-rpm-s. Other motors inherit the common bounds.
For random-suite, --max-rpm/--accel-rpm-s set the fastest stage; slower stages
use speed factors1/6 and1/2, acceleration factors.15 and.5. Defaults are30/100.
--period applies only to the older sine/triangle/steps profiles.
--rate-hz still controls packet updates; reducing it does not change the
underlying random reference's time-domain velocity/acceleration limits.

Add --dry-run to inspect positions, referenceRPM/acceleration and every segment
without opening a socket. CSV adds reference_rpm/reference_accel_rpm_s columns.
JSON reports tracking error and sampled reference/motor peaks separately for
random_slow/random_medium/random_fast, plus analytic segment peaks. Use identical
seed, duration, amplitudes and bounds to repeat a path at another packet rate.
