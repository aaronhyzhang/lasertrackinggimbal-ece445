/* Position-only streaming adapter for the reference position+velocity tracking
 * architecture: bounded target-rate estimate + position correction -> continuous
 * velocity demand -> existing velocity PI. Not a ROS spline implementation.
 * Inputs are absolute mechanical degrees. Never accumulate them as offsets. */
static float continuous_absolute_step(position_control_t *s,const control_input_t *in) {
    float max_rpm=s->config.max_rpm,accel=s->config.accel_rpm_s;
    if(!s->tracking_started) {
        s->tracking_started=true;s->tracking_target_sequence=in->position_sequence;
        s->tracking_target_ms=in->position_ms;s->tracking_previous_target_deg=s->target_deg;
        s->tracking_previous_rate_rpm=s->tracking_raw_rpm=s->tracking_target_rpm=s->tracking_following_deg=0;
        s->tracking_velocity_rpm=clamp(s->velocity_rpm,-max_rpm,max_rpm);
    }
    if(in->position_sequence!=s->tracking_target_sequence) {
        uint32_t dt=in->position_ms-s->tracking_target_ms;
        /* No estimate across a pause/restart, or unresolved sub-ms timestamps.
         * Repeated positions explicitly estimate zero rather than renewing an
         * old nonzero derivative. Heartbeats never enter this branch. */
        float rate=(dt && dt<=CONTROL_TRACKING_VELOCITY_MAX_AGE_MS)?
            clamp((s->target_deg-s->tracking_previous_target_deg)*(1000.0f/6.0f)/(float)dt,-max_rpm,max_rpm):0;
        /* A single position step is not evidence of a moving target. Require
         * consecutive same-direction increments before adding rate feedforward. */
        s->tracking_raw_rpm=rate*s->tracking_previous_rate_rpm>0?rate:0;
        s->tracking_previous_rate_rpm=rate;
        s->tracking_target_sequence=in->position_sequence;s->tracking_target_ms=in->position_ms;
        s->tracking_previous_target_deg=s->target_deg;
    }
    if(in->now_ms-s->tracking_target_ms>CONTROL_TRACKING_VELOCITY_MAX_AGE_MS)
        s->tracking_previous_rate_rpm=s->tracking_raw_rpm=0;
    s->tracking_target_rpm+=(s->tracking_raw_rpm-s->tracking_target_rpm)/(CONTROL_TRACKING_FILTER_MS+1.0f);
    float error=s->target_deg-s->position_deg;
    float requested=CONTROL_TRACKING_VELOCITY_FF*s->tracking_target_rpm+s->config.position_kp*error/6.0f;
    requested=clamp(requested,-max_rpm,max_rpm);
    /* Near a stationary destination, cap approach speed by stopping distance.
     * During a moving stream, feedforward need not become zero just because
     * the shaft passes the instantaneous target. */
    if(fabsf(s->tracking_target_rpm)<0.5f && requested*error>0)
        requested=copysignf(fminf(fabsf(requested),sqrtf(2*accel*fabsf(error)/6.0f)),requested);
    float lo=s->axis?PAN_COMMAND_MIN_DEG:TILT_COMMAND_MIN_DEG;
    float hi=s->axis?PAN_COMMAND_MAX_DEG:TILT_COMMAND_MAX_DEG;
    float positive=sqrtf(2*accel*fmaxf(0,hi-s->position_deg)/6.0f);
    float negative=sqrtf(2*accel*fmaxf(0,s->position_deg-lo)/6.0f);
    requested=clamp(requested,-negative,positive);
    s->tracking_velocity_rpm+=clamp(requested-s->tracking_velocity_rpm,-accel*0.001f,accel*0.001f);
    /* Endpoint envelope overrides ordinary slew if measured motion has already
     * outrun it. This limits commanded velocity, not physical stopping distance.
     * Existing outward-effort blocks and measured-travel trips remain active. */
    s->tracking_velocity_rpm=clamp(s->tracking_velocity_rpm,-negative,positive);
    s->move_accel_rpm_s=accel; /* Never relatch the small rest-to-rest pan policy per camera frame. */
    s->trajectory_deg=s->target_deg;s->trajectory_rpm=s->tracking_velocity_rpm;
    return s->tracking_velocity_rpm*(TURN/60.0f);
}
