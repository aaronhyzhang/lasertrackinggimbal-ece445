# Team 19 — Laser Tracking Gimbal Lab Notebook

## System design and signal flow

```mermaid
flowchart LR
    A[USB camera: image in pixels] --> B[Latest-frame capture worker]
    B --> C[YOLO ball detection: bounding box]
    C --> D[Calibrated camera ray: pan and tilt error]
    D --> E[Host target calculation and travel limits]
    E -->|UDP G1 absolute POSITION in millidegrees| F[H743 control firmware]
    F --> G[Position controller and velocity PI]
    G --> H[Sinusoidal voltage commutation and PWM]
    H --> I[DRV8304 bridges and two motors]
    I --> J[Camera and laser orientation]
    J --> A
    K[AS5600 encoder feedback] --> F
    K -->|Position status| E
    L[Current, bus voltage, temperature, nFAULT, STOP] --> F
```

**Figure 1.** Functional block diagram reconstructed from `vision/run.py`, `vision/position.py`, `vision/gimbal.py`, and the CONTROL firmware.

The laptop performs vision; the MCU handles time-critical motor control and fault handling. UDP endpoints separate tilt (axis 0/J3, port 5005) and pan (axis 1/J4, port 5006) which was done during ETHERNET communication between the laptop and the PCB. After the laptop performs vision detection and calculates the motor offsets, it sends those values to the PCB via ethernet, which then sends that offset to the motor for movement. To complete this full loop, the laptop also reads the motor's current position to understand the offset for the next detection.

## Dated engineering entries

### 2026-09-13 — Repo init

**Evidence:** [`9d39627`](https://github.com/aaronhyzhang/lasertrackinggimbal-ece445/commit/9d39627), initial commit.

Created notebook

### 2026-10-07 and 2026-10-11

**Evidence:** [`726a341`](https://github.com/aaronhyzhang/lasertrackinggimbal-ece445/commit/726a341), initial STM32CubeIDE project; [`e394401`](https://github.com/aaronhyzhang/lasertrackinggimbal-ece445/commit/e394401), H753 development firmware and bring-up documentation; [firmware overview](firmware/README.md).

**Implementation:** a generated MCU baseline was followed by a dedicated development-board motor project.

### 2026-10-13

**Evidence:** `d92426c`, `c9a2657`, `8186c92`, `290fc43`, `d823dde`, `e0acf5c`; [staged switching procedure](firmware/Senior_Design_DEV_FW/docs/BENCH_SWITCHING_VALIDATION.md); [physical control design](firmware/Senior_Design_DEV_FW/docs/OPEN_LOOP_BOARD_CONTROL.md).

**Objective:** exercise motor switching without requiring the camera, Ethernet, encoder zero, and closed-loop calibration to work simultaneously.

### 2026-10-13

**Evidence:** `2bea789`, `979c4ce`, `f4c1b6f`; [development validation log](firmware/Senior_Design_DEV_FW/docs/VALIDATION.md); [phase-B investigation](firmware/Senior_Design_DEV_FW/docs/PHASE_B_PWM_DIAGNOSTIC.md).

**Recorded observations:** With the EVM attached, GLA-to-ground switched to approximately 10 V, while GHA-to-ground initially stayed near 0 V. After hardware MODE was set to ground for six-PWM operation, GHA-to-ground reached about 34 V on a stated 24 V bus.

### 2026-10-14

**Evidence:** [`c9194ff`](https://github.com/aaronhyzhang/lasertrackinggimbal-ece445/commit/c9194ff), `49ac00d`; [vision instructions](vision/README.md); [position estimator](vision/position.py); [calibration implementation](vision/utils/calibration.py); [test scope](vision/unit_tests/README.md).

**Implementation:** introduce camera capture, YOLO detection, camera calibration, position estimation, overlays, per-frame CSV logging, and timing instrumentation.

**Note** Initially included vision tests which were later removed.

**Camera calibration:** a printed out 5×7-square ChArUco board, 34 mm squares and 20.4 mm markers. A [saved calibration](vision/calibration/camera_calibration.npz) and [board image](vision/calibration/charuco_board.png) exist for documentation.

**Saved calibration:** [mpstesting.csv](vision/measurements/mpstesting.csv) contains 268 rows, all with a reported detection. Its acquisition date is not encoded in the filename; it entered history with the October 14 vision commit. The first row records 976.572 ms inference and 1050.796 ms total loop duration. Across all rows, median capture/inference/display/loop durations are 21.624/13.758/18.696/56.819 ms. These component medians are not additive. Detection presence on this sequence is not a labeled accuracy or recall score.

### 2026-10-14 and 2026-10-17

**Evidence:** `cbb2152`, self-contained H753 open-loop demo; `c4cb138`, H753 Ethernet/networking; [network integration audit](firmware/Senior_Design_PCB_CONTROL/docs/ETHERNET_AUDIT.md).

Addition to PCB firmware

### 2026-10-23

**Evidence:** `be6d6bb`, `e45d056`, `80d02bf`, `fde86fc`, `d416199`, `58f6778`; [PCB bring-up record](firmware/Senior_Design_PCB_BRINGUP/docs/BRINGUP.md).

**Implementation:** distinct I/O, MCU-PWM, driver-only, and motor-run stages; VR1 on PA4; S1 ARM and S2 STOP; shared SPI2 configuration/readback for DRV8304S drivers. Driver-only checks keep PWM physically off. The nominal bus is 24 V, driver gain 20 V/V, and initial gate currents 15 mA source / 30 mA sink. The suggested 2 A supply limit is a bus setting, not a phase-current regulation loop.

**Recorded fault:** driver registers `[0x400, 0x040, 0x080, 0x300, 0x300, 0x300, 0x280]` included charge-pump undervoltage (CPUV). Configuration registers matched the intended profile, but status verification failed. Previously measured VM was 23.7 V.

**Figure 3 — retained source schematic crops:** [axis 0](firmware/Senior_Design_PCB_BRINGUP/docs/images/charge-pump-page-6.png), [axis 1](firmware/Senior_Design_PCB_BRINGUP/docs/images/charge-pump-page-7.png). These are schematic evidence, not oscilloscope measurements.

### 2026-10-23

**Evidence:** `8f74d3f`, `f6cd9ea`, `68dc396`, `12e38a1`, `be52575`; [fault-readback design](firmware/Senior_Design_PCB_BRINGUP/docs/FAULT_READBACK.md); [J4 audit](firmware/Senior_Design_PCB_BRINGUP/docs/J4_FIRMWARE_AUDIT.md).

**Experiment:** select J4/TIM8 for comparison, first driver-only and then PWM authorization with the motor disconnected. The MCU PWM reportedly looked correct in the disabled-driver check, but the motor-run stage still faulted.

**Recorded result:** the frozen first-trip record showed `DRIVER_TRIP_NFAULT_EDGE`, PE6 low, `driver_ready=true`, `pwm_authorized=true`, and wake age 21 ms. Startup SPI fault registers were zero before this event. This establishes an asserted shared nFAULT input during authorized PWM, but does not identify which driver or electrical mechanism caused it.

### 2026-10-24

**Evidence:** `ee4b29f`, `a35616f`, `6bad70b`, `238d6e1`, `1830abf`, [`f0abc6a`](https://github.com/aaronhyzhang/lasertrackinggimbal-ece445/commit/f0abc6a); [J3/J4 comparison](firmware/Senior_Design_PCB_BRINGUP/docs/J3_J4_FIRMWARE_COMPARISON.md); [post-repair procedure](firmware/Senior_Design_PCB_BRINGUP/docs/POST_REPAIR_OUTPUT_CHECK.md); [working checkpoint](firmware/Senior_Design_PCB_BRINGUP/docs/WORKING_CHECKPOINT_2026-10-24.md).

**Result and choice:** The saved J4 checkpoint uses a signed ±150 RPM mechanical-equivalent field-speed ceiling, 11 pole pairs, 2.5 V phase amplitude, 10 RPM/s ramp, nominal 24 V bus and 20 kHz carrier, with 1 V / 2 s alignment and a 500 ms alignment ramp.

### 2026-10-26

**Evidence:** [`6b6c166`](https://github.com/aaronhyzhang/lasertrackinggimbal-ece445/commit/6b6c166); [commissioning procedure](firmware/Senior_Design_PCB_CONTROL/docs/COMMISSIONING.md); [motor test plan](firmware/Senior_Design_PCB_CONTROL/docs/MOTOR_TEST_PLAN.md); [third-party record](firmware/Senior_Design_PCB_CONTROL/THIRD_PARTY.md).

**Design:** progress from generated open-loop angle to encoder-based sinusoidal voltage commutation, position control, and velocity PI. Keep current PI disabled in the documented voltage-control configuration; do not describe this checkpoint as a qualified current-regulated FOC system. Commissioning tools provide calibration, mechanical zero, bounded commands, trace capture, and configuration checks over Ethernet.

### 2026-10-27

**Evidence:** `3323cde`; [dated bench record](firmware/Senior_Design_PCB_CONTROL/docs/BENCH_TUNING_20261027.md).

**Setup:** axis 0/J3 near 180°, representative mechanism/load reported, 24 V supply, sinusoidal voltage control, current PI off. Compare local target changes with unchanged position gain and trajectory limits.

**Observed baseline:** velocity Kp/Ki = 0.5/0.5 repeatedly stopped roughly 1.75° short of the 185° target during a three-second segment. A candidate Kp = 0.215 V/(rad/s), Ki = 18.795 V/rad, position Kp = 5 s⁻¹ passed 175/185° trials and repeated 176.5/183.5° holdouts.

**Reported results:** approximately 10° moves entered and remained within ±1° in 0.265–0.273 s; approximately 7° holdouts in 0.199–0.222 s. Largest overshoot was approximately 0.104°. The final half-second error span was one AS5600 count, 0.087890625°. This is encoder repeatability, not independent angle accuracy; a weak-field warning remained present. Largest sampled phase current was approximately 0.107 A and board NTC approximately 29.1 °C. Neither is a continuous maximum or motor-case temperature.

| Configured acceleration (RPM/s) | Worst ±1° arrival (ms) | Worst stability confirmation (ms) |
| ------------------------------: | ---------------------: | --------------------------------: |
|                              75 |                    275 |                               905 |
|                           86.25 |                    262 |                               957 |
|                          99.187 |                    244 |                               930 |
|                         114.066 |                    240 |                               937 |
|                         131.175 |                    238 |                               908 |
|                             150 |                    200 |                               906 |

![Acceleration search results](notebook_assets/acceleration_search.png)

**Figure 4.** Six reported local acceleration trial settings. Values are transcribed from the dated bench note; the original raw logs referenced there are not assumed present. No interpolation establishes performance beyond the tested points.

**Decision and improvement:** all listed settings passed the repeated local ±5° tests. Arrival improved `(275−200)/275 × 100% = 27.3%`. The initial tool preferred 75 RPM/s because final confirmation was 0.926 ms faster. The scoring rule was corrected to rank worst arrival among stability-qualified trials, matching the stated objective. Preserved records then selected 150 RPM/s without rerunning the hardware experiment.

### 2026-10-27

**Evidence:** `1af4fd0`, `4ef2ab4`, `bb53c26`, `b3a74ab`, `d3ea212`, `49e51b5`; [pan checkpoint](firmware/Senior_Design_PCB_CONTROL/docs/PAN_WORKING_CHECKPOINT.md); [dual-axis design](firmware/Senior_Design_PCB_CONTROL/docs/DUAL_AXIS.md); [historical host bridge](https://github.com/aaronhyzhang/lasertrackinggimbal-ece445/blob/b3a74ab/host/README.md) (the `host/` directory is absent from the reviewed working tree).

**Pan checkpoint:** J4/axis 1, velocity gains 0.43/42.3, position gain 5 s⁻¹, speed limit 110 RPM, normal acceleration 199.502 RPM/s, with ≤20° near-rest moves capped at 114.066 RPM/s, and 6 V phase-voltage ceiling. Reported physical travel was approximately 339.8°; command bounds were 2–337° and tested sweep 15–320°. These margins avoid equating estimated travel with the usable command interval.

| Reported pan move | Worst arrival (s) | Overshoot (deg) |
| ----------------: | ----------------: | --------------: |
|               10° |             0.291 |           0.645 |
|               50° |             0.406 |           0.860 |
|              150° |             0.718 |           0.079 |

The final mixed 12-move sweep reportedly passed without fault, with final errors ≤0.381° and sampled overshoot ≤0.445°. Its roughly 12 Hz sampling does not prove continuous ±1° tracking. The checkpoint itself explicitly did not qualify dual-axis operation.

**Integration choices:** dual-axis voltage control was added, and current freshness was scaled to the dual-axis acquisition rate. A temporary software phase-current-magnitude bypass was made explicit in the bring-up configuration; this must not be interpreted as independently qualified phase-current protection. The host bridge maps vision output to axis-specific G1 commands. Separate host and firmware tests help isolate protocol behavior before attributing failures to the motors.

### 2026-10-28 data / 2026-10-29 commit

**Evidence:** `2f31703`; [saved final benchmark](vision/benchmarks/apple-m3pro-final-20261028.json); [backend comparison validation](vision/benchmarks/apple-coreml-validation-20261028.json); [CPU comparison](vision/benchmarks/cpu_results.json); [direct Core ML implementation](vision/coreml_detect.py); [focus helper](vision/camera_focus.py).

**Note:** This teste was done because the original .pt base models provided by Ultralytics for YOLOv26 were too slow on M3 Pro achieving only around 15-20 FPS.

**Alternatives:** CPU model/input-size combinations; PyTorch MPS FP32/FP16; Core ML FP16/INT8; 640 versus 512 input settings. The dated local benchmark filenames identify October 28; the October 29 commit records the deployed optimization. The local JSON files were untracked at compilation.

| YOLO26s backend, 640 setting | Mean inference (ms) | p95 inference (ms) | Inference-only rate (frames/s) |
| ---------------------------- | ------------------: | -----------------: | -----------------------------: |
| MPS FP32                     |              10.693 |             11.016 |                           93.5 |
| MPS FP16                     |               9.556 |             10.018 |                          104.6 |
| Core ML FP16, 384×640        |               3.476 |              3.996 |                          287.7 |
| Core ML INT8, 384×640        |               3.283 |              3.562 |                          304.6 |

![Backend timing comparison](notebook_assets/backend_comparison.png)

**Figure 5.** Saved benchmark results, 20 warmup calls and 300 measured iterations per row. These are repeated-fixture inference measurements, not full camera-loop FPS or detector accuracy.

**Interpretation:** Core ML FP16 mean duration is about 67.5% below MPS FP32 in this comparison. INT8's roughly 0.193 ms advantage over FP16 does not itself establish an accuracy advantage. The current vision instructions select the FP16 384×640 package.

### 2026-10-29 — Working tracking integration and continuous commands

**Evidence:** `c5f6f8d`, `751b32f`; [continuous tracking design](firmware/Senior_Design_PCB_CONTROL/docs/CONTINUOUS_ABSOLUTE.md); [host target calculation](vision/gimbal.py); [host settings](vision/gimbal.json).

**Implementation:** estimate the encoder pose at image receipt minus configured capture delay; form the observed absolute goal from that pose, then make a bounded correction from the newest measured pose.

### 2026-11-03 — Additional PCB CONTROL source snapshot

**Evidence:** [`b7aba24`](https://github.com/aaronhyzhang/lasertrackinggimbal-ece445/commit/b7aba24), “Add final PCB Control firmware”; [top-level snapshot](Senior_Design_PCB_CONTROL/README.md).

This commit adds a top-level CONTROL tree, including controller, protocol, sensing, and networking sources.

## Calculations and annotated control logic

### Camera geometry

Source: [Position.estimate](vision/position.py). Let distortion-corrected box center be `(u,v)` in pixels; focal lengths `(fx,fy)` and principal point `(cx,cy)` are in pixels. Define dimensionless rays `rx=(u−cx)/fx`, `ry=(v−cy)/fy`.

```text
pan_error_rad  = atan2(rx, 1)
tilt_error_rad = -atan2(ry, 1)
zx_m = fx_px * ball_diameter_m / corrected_box_width_px
zy_m = fy_px * ball_diameter_m / corrected_box_height_px
z_m = (zx_m + zy_m) / 2
x_m = z_m * rx; y_m = z_m * ry
range_m = sqrt(x_m² + y_m² + z_m²)
```

Camera coordinates are +X right, +Y down, +Z forward; tilt error is positive up. Pixel units cancel in depth, leaving meters. The code's default diameter is **0.24 m**. The README describes a ping-pong-ball project, so the actual test object's measured diameter must be confirmed: this configuration is not evidence of a measured ping-pong-ball diameter. All depth scales linearly with assumed diameter; angular error does not depend on diameter in this estimator. Edge-clipped boxes retain angle estimates but have unavailable metric depth.

### PWM and electrical rotation

Source: [development switching derivation](firmware/Senior_Design_DEV_FW/docs/BENCH_SWITCHING_VALIDATION.md), [PCB checkpoint](firmware/Senior_Design_PCB_BRINGUP/docs/WORKING_CHECKPOINT_2026-10-24.md).

`T_PWM = 1 / 20,000 Hz = 50 µs`. With `p=11` pole pairs and commanded mechanical-equivalent speed `n` in RPM, `f_e = p n / 60` Hz. Thus 100 RPM corresponds to 18.333 Hz and an electrical period of 54.545 ms; a 120° envelope separation corresponds to 18.182 ms. At 150 RPM, electrical field frequency is 27.5 Hz. These are generated-field calculations, not tachometer results.

For ideal sinusoidal phase voltage `v_phase` and bus `Vbus`, duty is approximately `0.5 + v_phase/Vbus` before dead time/quantization. A ±2 V reference on 24 V gives 41.67–58.33% duty while the phase node still switches near the bus rails. A requested 500 ns MCU dead time at a 100 MHz timer clock corresponds to 50 nominal 10 ns ticks; actual transistor non-overlap requires gate measurements.

The recorded gate-charge estimate is `29 nC / 15 mA = 1.93 µs`, below the configured 4 µs TDRIVE. This rough charge/current estimate does not model Miller behavior, switching losses, or ringing, and does not replace measured switching acceptance.

### Encoder resolution and continuous-control units

For a 12-bit AS5600, one count is `360°/4096 = 0.087890625°`. Quantization is not the complete absolute-angle error budget; magnet alignment, mounting, calibration, and mechanical compliance remain relevant.

Annotated pseudocode adapted from the continuous-mode design, not a new firmware implementation:

```text
on each nominal 1 ms control tick:
    validate encoder/current/analog/driver state and command lease
    if STOP or a fault: inhibit both axes and latch required fault state
    else:
        error_deg = bounded_latest_absolute_target_deg - measured_deg
        desired_rpm = target_rate_feedforward_rpm + position_kp_per_s * error_deg / 6
        apply speed and stopping-distance constraints
        slew velocity demand using acceleration_rpm_per_s * 0.001 s
        velocity PI -> bounded phase-voltage demand -> sine commutation -> PWM
```

`1 RPM = 6 deg/s`, so the division by 6 converts degree/s demand to RPM. For speed `v` and acceleration magnitude `a` in compatible units, ideal stopping distance is `d=v²/(2a)`; this is a command envelope, not a guarantee of achieved braking. Code purpose is split among [position_control.c](firmware/Senior_Design_PCB_CONTROL/Core/Src/position_control.c), [host gimbal.py](vision/gimbal.py), and the documented [continuous mode](firmware/Senior_Design_PCB_CONTROL/docs/CONTINUOUS_ABSOLUTE.md).

## Code origin, modifications, and AI acknowledgment

| Code or artifact                               | Purpose and origin                                                                                       | Recorded project modification / limitation                                                                                                                                                                                                                        |
| ---------------------------------------------- | -------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| STM32 startup, CMSIS, HAL, LwIP                | Vendor infrastructure; provenance in [THIRD_PARTY.md](firmware/Senior_Design_PCB_CONTROL/THIRD_PARTY.md) | PCB-specific pins, driver interface, controller, and UDP endpoint built around it; preserve vendor licenses                                                                                                                                                       |
| YOLO/Ultralytics weights and inference         | Pretrained object detector used for ball bounding boxes                                                  | All model weights were used following the Ultralytics documentation.                                                                                                                                                                                              |
| `vision/position.py` and calibration utilities | Project camera geometry and calibration pipeline, introduced in `c9194ff`                                | Calibration code followed this guide: https://learnopencv.com/camera-calibration-using-opencv/. Camera geometry math was implemented based on online tutorials, and connecting the individual scripts was done using Codex.                                       |
| `vision/gimbal.py`                             | Host image-error to absolute motor target controller                                                     | Pose history and loop feedback was implemented using Codex to read the firmware drivers and connect it all together between the vision and firmware side.                                                                                                         |
| CONTROL portable logic and tools               | Project-specific commutation/controllers/commissioning per third-party record                            | Encoder and voltage-control                                                                                                                                                                                                                                       |
| Continuous absolute mode                       | Reference architecture discussed in the source design note                                               | Position-only streaming adapter waypoints                                                                                                                                                                                                                         |
| This notebook and plotting script              | Generated with **OpenAI Codex assistance on December 6, 2026**                                           | AI reviewed and summarized the commit history across the notebook. Then, brief explanations were added after having it include a general template for the .md notebook. Codex generated the plot_notebook.py script along with the flowchart diagram in this .md. |

### TA meeting and feedback

TA Name: Wesley Pang
Meeting time: Every Tuesday at 4 PM

10/13: No feedback, only status update on PCB details.

11/17 Zoom meeting: Informing us about mock presentation and checking on status of project. No feedback.

12/1 Mock demo/presentation: Feedback received to print out high level system requirements and how we met them. Informed us to dress semi-professionally for the final demo and to make sure we introduce the entire system well and to make sure the professor understands the entire pipeline.

### Final validation

We have provided final validation to satisfy our high-level requirements by recording demo videos of ourselves performing the demo and manually editing to capture the amoutn of time it takes for the camera to lock into the ball when entering the frame. Next, logs were kept to measure the amount of frames taken within a time frame, which can be seen in `detection.csv`.
