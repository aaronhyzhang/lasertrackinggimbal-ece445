# Tracking gain-tuning batch

`Tools/tracking_tune.py` uses the existing dual firmware and runtime SET commands.
No flash, firmware modification, calibration, zero, limit or voltage change is
performed. Both axes must start READY, calibrated and zeroed. Close other motor
clients before running. Software current-magnitude protection remains in the
existing temporary bypass state; this tool neither changes nor qualifies it.

## First batch: tilt

    py -3 .\Tools\tracking_tune.py --axis 0 --tilt-amplitude 150 --pan-amplitude 145 --duration 30 --rate-hz 100 --out logs\tune_tilt_tracking

The real baseline gains/configuration are read from both endpoints, with checksum
verification. Commands always keep firmware speed/acceleration/voltage limits
unchanged. The random-suite reference uses those existing speed/acceleration
limits for its fast stage and lower fractions for slow/medium. Pan/tilt targets
stay inside their centre +/- amplitude windows and actual firmware travel bounds.
Reference starts after centring; default duration30s is10s per demand stage.
Each run then holds its final target and performs centre,+5,-5,centre held checks.

The sequence has up to8 physical trials:

1. Fresh baseline on seed3.
2. Four local candidates on the SAME path: positionKp x.8, positionKp x1.2,
   velocityKp x1.25, velocityKi x1.25. Other gains remain at the starting values.
3. Repeat the best qualifying candidate on seed3.
4. Baseline and candidate on the independent seed10004, matched to one another.

Press S1 again for EACH trial: existing firmware disables between trials. This
is physical arming, not an approval request. There is no remote ARM or automatic
rearm. S2/Ctrl-C cancels the entire batch. Packet failures, controller faults,
invalid readbacks and timeouts also cancel; trials do not continue after them.
A four-candidate batch takes at least4min of streaming plus centring, small moves,
settling and time waiting for S1. --max-candidates1 runs only the first local
candidate; defaults to4. This is an empirical local comparison, not model-based
proof that any candidate improves control.

## Scoring and validation

Per-axis score is the mean of slow/medium/fast tracking RMS errors. Candidate
must improve it by at least5% versus the matched baseline. Qualification also
checks each stage's RMS/p95/peak error, small-move overshoot/final accuracy,
final-hold accuracy/time, small-move completion time, and actual command timing.
The unchanged axis must also stay within the regression allowances.

Default regression allowance is15% with small absolute noise allowances, not
zero degradation: RMS/p95 +.1deg; final accuracy +.2deg; small overshoot +.2deg;
completion +.1s. Absolute final/small accuracy must remain within1deg, sampled
small overshoot <=2deg. Command rate must achieve >=90% requested, missed command
intervals <=5%. A poor baseline must be resolved before candidates are tested.
--min-improvement,--max-regression,--max-small-overshoot are explicit scoring
preferences, not firmware safety limits. Peak/settling metrics are laptop-polled
and can miss brief events; reports retain the full CSV for review.

A candidate becomes a verified recommendation only after repeat AND independent
seed validation. No recommendation is valid merely because a trial completed.
No improvement means the baseline remains the recommendation in practice; no
new gains are applied automatically. A local grid may miss better gains and
cannot tune unexposed feedforward/trajectory-generator behavior.

## Restoration, output and second axis

Starting gains are restored after successful completion, no recommendation,
Ctrl-C or an ordinary failure. Readback verifies all three selected-axis gains,
other-axis gains, and both axes' original speed/accel/voltage limits. DISABLE
releases parameter-session ownership before the emulator opens its motion clients.

If a latched fault prevents SET, restoration may fail. The report records the
failure and the original full configuration; DISABLE is attempted on both axes.
Do not continue until the fault is resolved. A reset restores COMPILED defaults,
which might differ from the batch's RAM baseline; use the saved CONFIG to recover
custom RAM gains. The tool never automatically resets/recalibrates/rearms.

Every session has tuning_report.json plus subfolders for each emulator run
containing its CSV/JSON/configuration. The summary records every score, candidate
rejection, repeat/holdout result, recommendation and restoration outcome. A verified
recommendation includes an explicit run_commission SET command for manual use.
SET remains RAM-only. Keep/review the report before choosing to persist settings.

After reviewing/applying tilt's recommendation, run the same process for pan:

    py -3 .\Tools\tracking_tune.py --axis 1 --tilt-amplitude 150 --pan-amplitude 145 --duration 30 --rate-hz 100 --out logs\tune_pan_tracking

This tunes only pan; both motors continue moving. If tilt was not manually
updated, pan runs use the original tilt gains. After both decisions, validate
both selected configurations together on a further unused seed in the emulator.

Offline plan preview (no socket/motion):

    py -3 .\Tools\tracking_tune.py --axis 0 --dry-run

Dry-run gain values are labelled illustrative defaults; the actual batch always
reads the live firmware values. --seed chooses the training path, with seed+10001
reserved for matched validation. Geometry and network arguments mirror the emulator.

Software tests cover real emulator CSV scoring, SET/readback and ownership release,
selection/no-improvement, repeat/holdout rejection, other-axis regressions, small
accuracy gates, cancellation/restoration and fault-blocked restoration. Tests use
simulated motors, not hardware. No tuning trials were executed by the agent.
