/* Planner/outer-loop tests. The ideal actuator below follows requested velocity;
 * this is not electrical/thermal/load qualification or a claim about real gains. */
#include "position_control.h"
#include "control_config.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
#define TAU 6.28318530718f
static control_input_t input;
static position_control_t motor(float position) {
    position_control_t s;position_init_axis(&s,PCB_TEST_AXIS);
    s.state=SERVO_RUNNING;s.commutation_calibrated=s.zero_set=s.unwrap_started=true;
    s.position_deg=s.trajectory_deg=position;
    input=(control_input_t){0};input.encoder_transport=input.driver_good=input.zero_ready=true;
    input.current_valid=input.analog_valid=input.temperature_valid=input.command_valid=true;
    input.encoder_status=0x33;input.bus_v=24;input.temperature_c=25;
    input.target_deg=position;input.position_sequence=1;
    return s;
}
static void target(float p) {
    input.target_deg=p;++input.position_sequence;input.position_ms=input.now_ms;
}
static void tick(position_control_t *s,bool follow) {
    input.now_us+=1000;input.now_ms=input.command_ms=input.now_us/1000;
    input.encoder_us=input.current_us=input.now_us;
    s->previous_encoder_us=input.encoder_us; /* Inject known measured state, no encoder differentiation. */
    s->velocity_rad_s=s->velocity_rpm*TAU/60;
    position_tick(s,&input,SERVO_NO_ACTION);
    if(follow && s->state==SERVO_RUNNING) {
        s->velocity_rpm=s->velocity_target_rad_s*60/TAU;
        s->position_deg+=s->velocity_rpm*6*.001f;
    }
}
int main(void) {
    assert(CONTROL_CONTINUOUS_ABSOLUTE && CONTROL_SOURCE_ETHERNET);
    position_control_t s=motor(170);target(260);
    for(unsigned k=0;k<5000;k++) {
        float previous=s.tracking_velocity_rpm;tick(&s,true);
        assert(s.state==SERVO_RUNNING);
        assert(fabsf(s.tracking_velocity_rpm)<=s.config.max_rpm+.001f);
        assert(fabsf(s.tracking_velocity_rpm-previous)<=s.config.accel_rpm_s*.001f+.001f);
    }
    assert(fabsf(s.position_deg-260)<1 && s.settled);
    assert(fabsf(s.tracking_target_rpm)<.01f); /* One step never becomes invented target velocity. */
    s=motor(170);
    for(unsigned k=0;k<2000;k++) {
        if(k%10==0)target(170+.12f*(k/10)); /* 12 deg/s moving target. */
        float previous=s.tracking_velocity_rpm;tick(&s,true);
        assert(s.state==SERVO_RUNNING);
        assert(fabsf(s.tracking_velocity_rpm-previous)<=s.config.accel_rpm_s*.001f+.001f);
        if(k>200)assert(s.tracking_velocity_rpm>1); /* No reset at each streamed target. */
    }
    assert(s.tracking_target_rpm>1.9f && s.tracking_target_rpm<2.1f);
    assert(fabsf(input.target_deg-s.position_deg)<.5f);
    /* A large retarget is not itself a following-error fault. */
    target(300);tick(&s,true);assert(s.state==SERVO_RUNNING);
    /* Reverse without a velocity jump. */
    target(20);
    for(unsigned k=0;k<150;k++) {
        float previous=s.tracking_velocity_rpm;tick(&s,true);
        assert(s.state==SERVO_RUNNING);
        assert(fabsf(s.tracking_velocity_rpm-previous)<=s.config.accel_rpm_s*.001f+.001f);
    }
    assert(s.tracking_velocity_rpm<0);
    /* Heartbeats cannot keep a nonzero target-velocity estimate fresh. */
    for(unsigned k=0;k<500;k++)tick(&s,true);
    assert(fabsf(s.tracking_target_rpm)<.01f);
    position_stop(&s);assert(!s.tracking_started && s.tracking_velocity_rpm==0);
    s=motor(170);tick(&s,true);target(175);tick(&s,true);
    assert(s.tracking_raw_rpm==0); /* One discontinuous step is not a velocity waypoint. */
    target(175);tick(&s,true);assert(s.tracking_raw_rpm==0);
    target(176);tick(&s,true);assert(s.tracking_raw_rpm==0);
    target(177);tick(&s,true);assert(s.tracking_raw_rpm>0);
    input.position_ms=s.tracking_target_ms;target(178);input.position_ms=s.tracking_target_ms;
    tick(&s,true);assert(s.tracking_raw_rpm==0); /* Two accepted packets in one ms. */
    s=motor(170);target(300);
    for(unsigned k=0;k<3000 && s.state!=SERVO_FAULT;k++)tick(&s,false);
    assert(s.fault==SERVO_FOLLOWING && s.trip_state==SERVO_RUNNING);
    s=motor(170);input.command_valid=false;tick(&s,false);assert(s.fault==SERVO_COMMAND_TIMEOUT);
    s=motor(170);input.encoder_transport=false;tick(&s,false);assert(s.fault==SERVO_FEEDBACK);
    s=motor(170);input.bus_v=29;tick(&s,false);assert(s.fault==SERVO_SUPPLY);
    s=motor(170);input.temperature_c=61;tick(&s,false);assert(s.fault==SERVO_TEMPERATURE);
    s=motor(170);input.current_valid=false;tick(&s,false);assert(s.fault==SERVO_FEEDBACK);
    float upper=PCB_TEST_AXIS?PAN_COMMAND_MAX_DEG:TILT_COMMAND_MAX_DEG;
    s=motor(upper-1);s.velocity_rpm=40;target(upper);tick(&s,false);
    assert(s.tracking_velocity_rpm<10 && s.tracking_velocity_rpm>=0); /* Endpoint envelope. */
    s=motor(upper);target(upper);tick(&s,false);assert(s.tracking_velocity_rpm<=0);
    s=motor(2);target(0);tick(&s,false);assert(s.target_deg==2 && s.tracking_velocity_rpm>=0);
    s=motor(170);target(200);tick(&s,true);
    position_tick(&s,&input,SERVO_STOP);assert(s.state==SERVO_READY && !s.tracking_started);
    puts("PASS continuous steps/ramp/retarget/reversal, bounded speed/accel, fresh-rate FF, settle, stall and retained faults");
}
