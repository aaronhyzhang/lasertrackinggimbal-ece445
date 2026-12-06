#ifndef CONTROL_CONFIG_H
#define CONTROL_CONFIG_H
#include "pcb_config.h"
#include "motor_profiles.h"
#if PCB_STAGE != PCB_MOTOR_RUN || PCB_BENCH_CAPTURE_DRIVER_FAULT || PCB_BENCH_ALLOW_CPUV_HISTORY
#error Control project requires motor pin mapping and normal immediate driver shutdown
#endif
/* Initial commissioning limits, not established motor capabilities. */
#ifndef CONTROL_SOURCE_ETHERNET
#define CONTROL_SOURCE_ETHERNET 1
#endif
/* Tilt is commissioned. Pan has hard stops; keep it inhibited until its safe
 * travel/zero are defined. An explicit CLI define overrides this build default. */
#ifndef CONTROL_MOTION_ENABLED
#define CONTROL_MOTION_ENABLED (PCB_TEST_AXIS == 1)
#endif
/* First commissioning stage: encoder-based sinusoidal VOLTAGE commutation.
 * Current PI is reserved for the later FOC stage, never enabled implicitly. */
#ifndef CONTROL_CURRENT_PI_ENABLED
#define CONTROL_CURRENT_PI_ENABLED 0
#endif
/* User's fixed encoder reports MD + ML. Keep the warning visible. MD, freshness,
 * continuity and plausibility checks remain required; this is not a health pass. */
/* 0: existing stop-at-target trajectory; 1: streamed absolute reference.
 * Active bench project opts in; reset/reflash is required to change mode. */
#ifndef CONTROL_CONTINUOUS_ABSOLUTE
#define CONTROL_CONTINUOUS_ABSOLUTE 1
#endif
/* Explicit ARM command for the dual Ethernet supervisor; physical S1 remains. */
#ifndef CONTROL_ETHERNET_ARM_ENABLED
#define CONTROL_ETHERNET_ARM_ENABLED 1
#endif
#if CONTROL_ETHERNET_ARM_ENABLED != 0 && CONTROL_ETHERNET_ARM_ENABLED != 1
#error Invalid Ethernet arm option
#endif
#define CONTROL_TRACKING_VELOCITY_FF 1.0f
#define CONTROL_TRACKING_FILTER_MS 10.0f
#define CONTROL_TRACKING_VELOCITY_MAX_AGE_MS 100u
#if CONTROL_CONTINUOUS_ABSOLUTE != 0 && CONTROL_CONTINUOUS_ABSOLUTE != 1
#error Invalid continuous absolute mode
#endif

#define CONTROL_ALLOW_WEAK_MAGNET 1
#define CONTROL_ENCODER_MAX_AGE_US 4000u
/* One ADC sequence per 50 us; dual mode alternates axis contexts. Preserve
 * the original three-frame freshness tolerance at the actual per-axis rate. */
#define CONTROL_CURRENT_SAMPLE_US (CONTROL_DUAL_AXIS?100u:50u)
#define CONTROL_CURRENT_MAX_AGE_US (3u*CONTROL_CURRENT_SAMPLE_US)
#define CONTROL_COMMAND_MAX_AGE_MS 500u
#define CONTROL_IQ_LIMIT_A 0.5f
#define CONTROL_PHASE_TRIP_A 1.5f
/* Temporary user-authorized dual voltage-mode bring-up bypass. Hardware driver
 * protection remains enabled; current measurements are not yet qualified. */
#ifndef CONTROL_SOFTWARE_PHASE_TRIP_ENABLED
#define CONTROL_SOFTWARE_PHASE_TRIP_ENABLED (!CONTROL_DUAL_AXIS)
#endif
#if CONTROL_CURRENT_PI_ENABLED && !CONTROL_SOFTWARE_PHASE_TRIP_ENABLED
#error Current PI requires software phase-current protection
#endif
#define CONTROL_VOLT_LIMIT 6.0f
#define CONTROL_CURRENT_KP 2.0f
#define CONTROL_CURRENT_KI 300.0f
#define CONTROL_VELOCITY_KP 0.08f
#define CONTROL_VELOCITY_KI 0.10f
#define CONTROL_CAL_VOLTS 6.0f
#define CONTROL_END_MARGIN_DEG 2.0f
#define CONTROL_LONG_PRESS_MS 2000u
#define DEMO_UDP_PORT 5005u
#if (CONTROL_SOURCE_ETHERNET != 0 && CONTROL_SOURCE_ETHERNET != 1) || \
    (CONTROL_MOTION_ENABLED != 0 && CONTROL_MOTION_ENABLED != 1) || \
    (CONTROL_CURRENT_PI_ENABLED != 0 && CONTROL_CURRENT_PI_ENABLED != 1)
#error Invalid control configuration
#endif
#endif
