# Ethernet ARM for the dual-axis voltage controller

`G1 <session> <sequence> ARM` requests run arming for the axis whose UDP port
receives it (tilt 5005, pan 5006). Both requests are needed to arm both axes.
Physical S1 still arms queued axes together; physical S2 and DISABLE still stop
both. No automatic rearm occurs after stopping, a fault, or lease expiry.

The active firmware must be rebuilt/flashed after installing this change.
`CONTROL_ETHERNET_ARM_ENABLED=1` enables it; set 0 and rebuild for physical-S1-only
run arming. CONFIG reports `remote_arm=1` or `remote_arm=0`. The legacy single-axis
build rejects ARM. Motor profiles and control-loop behavior are unchanged.

## Preconditions and ownership

- Electrical calibration and mechanical zero are complete; axis is READY.
- No physical/pending stop, shared fault, or calibration is active.
- A position target has already been accepted within the 500-ms command lease.
- ARM uses that target owner's same IP, source UDP port and session, with a newer
  sequence. It cannot acquire a new owner or be sent by a separate helper process
  while vision owns the endpoint. ARM does not renew the motor command timestamp.
- The next control tick consumes the one-shot request and uses SERVO_ARM, with
  the usual encoder checks and driver/current-zero wake prerequisites. An ACK
  means request accepted, not that RUNNING has already been reached.
- Continue POSITION updates or HEARTBEAT messages on both axis connections. The
  existing timeout remains; polling STATUS/HEALTH does not maintain the lease.

## Standalone keyboard test

Stop vision and other command scripts first. Calibrate/zero both axes, choose
clear target positions, and run from Senior_Design_PCB_CONTROL:

```powershell
py -3 .\Tools\remote_arm.py --tilt-position 170 --pan-position 170 --duration 120
```

No position/ARM commands are sent until Enter is pressed. Enter queues both
targets and arms both axes. The script maintains their leases for the requested
duration. S2/Ctrl-C stops; normal completion and errors send global DISABLE.
This test owns the connections and does not hand them off to vision.

## Vision integration (vision source was not modified)

The vision program should wait for Enter, then use its existing persistent axis
clients to send initial POSITION targets followed by ARM on each client. With
our Python Client API:

```python
input('Press Enter to enable tracking: ')
tilt_client.request('POSITION', round(initial_tilt_deg * 1000))
pan_client.request('POSITION', round(initial_pan_deg * 1000))
tilt_client.request('ARM')
pan_client.request('ARM')
# Continue normal target updates/heartbeats using these same clients.
```

Abort/disarm both if either request fails. Wait for both status states to reach
RUNNING (7) before treating tracking as enabled; WAKE_RUN (6) normally precedes
it. Stopping requires a fresh explicit ARM to resume. Do not auto-retry ARM on
reconnection or keep resending it inside the tracking loop.

UDP session ownership and sequencing are not authentication. This feature is
for the existing controlled laptop/PCB network, not an authenticated remote API.
