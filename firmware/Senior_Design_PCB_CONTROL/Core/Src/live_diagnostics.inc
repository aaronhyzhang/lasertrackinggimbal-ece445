/* Foreground read-only diagnostics. Serialize capture, never printf under IRQ lock.
 * Two sub-MTU replies keep IP fragmentation unnecessary. All wire motion is /1000.
 * INT32_MIN represents an unavailable/nonfinite scaled measurement. */
#if CONTROL_DUAL_AXIS
#include <limits.h>
static long diag_scaled(float v) {
    double scaled=(double)v*1000.0;
    if(!isfinite(v) || scaled<=INT32_MIN || scaled>=INT32_MAX)return INT32_MIN;
    return (long)lround(scaled);
}
void app_motion_text(char *text,size_t length,uint32_t session,uint32_t sequence) {
    /* One coherent pair, no slow ADC/driver acquisition and no lease changes.
     * Sample timestamp is the encoder sample used by position_tick, not the
     * newer unprocessed raw I2C sample nor the 50-ms debugger snapshot. */
    struct {float pos,rpm;uint32_t sample;unsigned state,fault,zero,valid;} a[2];
    uint32_t m=board_lock(),now=board_us();
    for(unsigned i=0;i<2;i++) {
        const position_control_t *s=&dual[i].servo;
        a[i].pos=s->position_deg;a[i].rpm=s->velocity_rpm;a[i].sample=s->previous_encoder_us;
        a[i].state=s->state;a[i].fault=s->fault;a[i].zero=s->zero_set;
        a[i].valid=s->unwrap_started && s->encoder_reject==ENCODER_ACCEPTED;
    }
    board_unlock(m);
    int n=snprintf(text,length,
        "M1 session=%lu seq=%lu us=%lu "
        "p0_mdeg=%ld v0_mrpm=%ld sample0_us=%lu age0_us=%lu state0=%u fault0=%u zero0=%u "
        "p1_mdeg=%ld v1_mrpm=%ld sample1_us=%lu age1_us=%lu state1=%u fault1=%u zero1=%u",
        (unsigned long)session,(unsigned long)sequence,(unsigned long)now,
        diag_scaled(a[0].pos),diag_scaled(a[0].rpm),(unsigned long)a[0].sample,
        (unsigned long)(a[0].valid?now-a[0].sample:UINT32_MAX),a[0].state,a[0].fault,a[0].zero,
        diag_scaled(a[1].pos),diag_scaled(a[1].rpm),(unsigned long)a[1].sample,
        (unsigned long)(a[1].valid?now-a[1].sample:UINT32_MAX),a[1].state,a[1].fault,a[1].zero);
    if(n<0 || (size_t)n>=length)snprintf(text,length,"ERR motion_overflow");
}
void app_diag_text(char *text,size_t length) {
    unsigned axis=command_axis;
    uint32_t m=board_lock();
    dual_axis_t d=dual[axis];
    control_input_t in={0};pcb_control_read_axis(axis,&in);
    uint32_t now=HAL_GetTick(),tick_age=board_us()-dual_last_tick;
    uint32_t fg_age=now-dual_foreground_ms,max_tick=g_axis_status[axis].max_control_us;
    board_unlock(m);
    const position_control_t *s=&d.servo;
    int used=snprintf(text,length,
        "D1 axis=%u ms=%lu state=%u fault=%u cal=%u zero=%u settled=%u weak=%u "
        "rx_mdeg=%ld target_mdeg=%ld traj_mdeg=%ld pos_mdeg=%ld "
        "v_mrpm=%ld tv_mrpm=%ld vr_mrpm=%ld a_mrpm_s=%ld ta_mrpm_s=%ld "
        "rx_n=%lu rx_age_ms=%lu rx_dt_ms=%lu rx_min_ms=%lu rx_max_ms=%lu lease_age_ms=%lu valid=%u "
        "vq_mv=%ld requested_mv=%ld limit_mv=%ld sat=%u duty_a=%ld duty_b=%ld duty_c=%ld "
        "enc_age_us=%lu cur_age_us=%lu fg_age_ms=%lu tick_age_us=%lu max_tick_us=%lu max_fast_us=%lu "
        "max_mrpm=%ld accel_mrpm_s=%ld continuous_abs=%u target_v_mrpm=%ld follow_mdeg=%ld",
        axis,(unsigned long)now,s->state,s->fault,s->commutation_calibrated,s->zero_set,s->settled,s->weak_magnet,
        diag_scaled(d.target),diag_scaled(s->target_deg),diag_scaled(s->trajectory_deg),diag_scaled(s->position_deg),
        diag_scaled(s->velocity_rpm),diag_scaled(s->trajectory_rpm),diag_scaled(s->velocity_target_rad_s*9.549296586f),
        diag_scaled(d.measured_accel),diag_scaled(d.trajectory_accel),
        (unsigned long)d.rx_count,(unsigned long)(d.rx_count?now-d.rx_ms:UINT32_MAX),
        (unsigned long)d.rx_dt_ms,(unsigned long)d.rx_min_ms,(unsigned long)d.rx_max_ms,
        (unsigned long)(now-d.command_ms),d.valid,
        diag_scaled(s->vq_v),diag_scaled(s->requested_v),diag_scaled(position_voltage_limit(s,in.bus_v)),
        s->voltage_saturated,diag_scaled(s->duty[0]),diag_scaled(s->duty[1]),diag_scaled(s->duty[2]),
        (unsigned long)(in.now_us-in.encoder_us),(unsigned long)(in.now_us-in.current_us),
        (unsigned long)fg_age,(unsigned long)tick_age,(unsigned long)max_tick,(unsigned long)s->max_fast_us,
        diag_scaled(s->config.max_rpm),diag_scaled(s->move_accel_rpm_s),CONTROL_CONTINUOUS_ABSOLUTE,
        diag_scaled(s->tracking_target_rpm),diag_scaled(s->tracking_following_deg));
    if(used<0 || (size_t)used>=length)snprintf(text,length,"ERR diagnostic_overflow");
}
void app_health_text(char *text,size_t length) {
    unsigned axis=command_axis;
    uint32_t m=board_lock(),saved=board_active_axis;board_select_axis(axis);
    position_control_t s=dual[axis].servo;
    motor_input_t b={0};uint16_t pots[2];board_inputs(&b,pots);
    control_input_t in={0};pcb_control_read_axis(axis,&in);
    sense_driver_t driver={0};board_feedback_driver(axis,&driver);
    driver_trip_snapshot_t trip=g_driver_trip;network_diagnostics_t net=g_network;
    bool stop=board_stop_pressed();board_select_axis(saved);board_unlock(m);
    /* Record the actual first-trip predicates, not post-inhibit validity.
     * A mask describes observed failed conditions, not inferred hardware cause. */
    const control_input_t *f=&s.trip_input;unsigned failed=0;
    if(s.trip_captured) {
        if(!f->current_valid)failed|=1u<<0;
        if(f->now_us-f->current_us>CONTROL_CURRENT_MAX_AGE_US)failed|=1u<<1;
        if(!f->zero_ready)failed|=1u<<2;
        if(!f->encoder_transport)failed|=1u<<3;
        if(f->now_us-f->encoder_us>CONTROL_ENCODER_MAX_AGE_US)failed|=1u<<4;
        if(!(f->encoder_status&0x20u))failed|=1u<<5;
        if(!f->driver_good)failed|=1u<<6;
        if(f->hard_fault)failed|=1u<<7;
        if(!isfinite(f->bus_v) || f->bus_v<18 || f->bus_v>28)failed|=1u<<8;
        if(!f->analog_valid)failed|=1u<<9;
        if(!f->temperature_valid || !isfinite(f->temperature_c) || f->temperature_c>60)failed|=1u<<10;
        if(s.trip_encoder_reject!=ENCODER_ACCEPTED)failed|=1u<<11;
    }
    unsigned link_mode=net.special_status&0x1cu;
    unsigned mbps=net.state!=NETWORK_LINK_UP?0:(link_mode==0x18 || link_mode==0x08)?100:10;
    int used=snprintf(text,length,
        "H1 axis=%u ms=%lu board_fault=%u driver_good=%u drv_trip=%u awake=%u configured=%u pwm=%u stop=%u "
        "read_mask=%u failed_reg=%u r0=%u r1=%u r2=%u r3=%u r4=%u r5=%u r6=%u "
        "trip=%u trip_state=%u trip_ms=%lu trip_enc=%u trip_enc_age_us=%lu trip_cur_age_us=%lu "
        "enc_reject=%u enc_ok=%u analog_ok=%u cur_ok=%u window=%u zero_ok=%u temp_ok=%u "
        "adc_failed=%u adc_fresh=%u adc0=%lu adc1=%lu adc2=%lu "
        "bus_mv=%ld temp_mc=%ld ia_ma=%ld ib_ma=%ld ic_ma=%ld sum_ma=%ld "
        "phase_trip=%u net=%u mbps=%u duplex=%u phy_mode=%lu tx=%lu rx=%lu syntax_err=%lu "
        "cmd_err=%lu owner_err=%lu seq_err=%lu reject_ms=%lu reject_axis=%lu "
        "f_mask=%u f_enc_ok=%u f_enc_status=%u f_cur_ok=%u f_analog_ok=%u f_zero_ok=%u "
        "f_drv_ok=%u f_hard=%u f_bus_mv=%ld f_adc_failed=%u f_raw_a=%u f_raw_b=%u f_raw_c=%u",
        axis,(unsigned long)in.now_ms,b.external_fault,b.driver_good,trip.source,
        driver.awake,driver.configured,driver.pwm_active,stop,driver.read_mask,driver.failed_address,
        driver.reg[0],driver.reg[1],driver.reg[2],driver.reg[3],driver.reg[4],driver.reg[5],driver.reg[6],
        s.trip_captured,s.trip_state,(unsigned long)s.trip_input.now_ms,s.trip_encoder_reject,
        (unsigned long)(s.trip_input.now_us-s.trip_input.encoder_us),
        (unsigned long)(s.trip_input.now_us-s.trip_input.current_us),
        s.encoder_reject,in.encoder_transport,in.analog_valid,in.current_valid,in.current_window_valid,
        b.current_zero_ready,in.temperature_valid,in.adc_failed_mask,in.adc_fresh_mask,
        (unsigned long)in.adc_errors[0],(unsigned long)in.adc_errors[1],(unsigned long)in.adc_errors[2],
        diag_scaled(in.bus_v),diag_scaled(in.temperature_c),diag_scaled(in.current_a[0]),
        diag_scaled(in.current_a[1]),diag_scaled(in.current_a[2]),diag_scaled(s.current_sum_a),
        CONTROL_SOFTWARE_PHASE_TRIP_ENABLED,net.state,mbps,link_mode==0x18 || link_mode==0x14,
        (unsigned long)net.special_status,(unsigned long)net.tx_frames,(unsigned long)net.rx_frames,
        (unsigned long)net.rejected,(unsigned long)net.command_rejected,(unsigned long)net.owner_rejected,
        (unsigned long)net.sequence_rejected,(unsigned long)net.last_reject_ms,(unsigned long)net.last_reject_axis,
        failed,f->encoder_transport,f->encoder_status,f->current_valid,f->analog_valid,f->zero_ready,
        f->driver_good,f->hard_fault,diag_scaled(f->bus_v),f->adc_failed_mask,
        f->current_raw[0],f->current_raw[1],f->current_raw[2]);
    if(used<0 || (size_t)used>=length)snprintf(text,length,"ERR diagnostic_overflow");
}
#else
void app_motion_text(char *text,size_t length,uint32_t session,uint32_t sequence) {
    (void)session;(void)sequence;snprintf(text,length,"M1 supported=0");
}
void app_diag_text(char *text,size_t length) {snprintf(text,length,"D1 supported=0");}
void app_health_text(char *text,size_t length) {snprintf(text,length,"H1 supported=0");}
#endif
