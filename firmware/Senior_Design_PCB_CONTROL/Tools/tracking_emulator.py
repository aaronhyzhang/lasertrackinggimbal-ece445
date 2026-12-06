"""Stream synthetic vision targets to the existing dual-axis firmware; no reflash.

Absolute degrees, tilt UDP5005/pan5006. S1 arms once; S2/Ctrl-C stops both.
No gains, calibration, zero, firmware or current-protection settings are changed.
"""
import argparse
import bisect
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import statistics
import time
from position_client import Client
from random_trajectory import RandomAxis

AXES=('tilt','pan')


def reference(t, profile, duration, centres, amplitudes, period):
    stage=profile
    local=t
    if profile=='mixed':
        index=min(2,int(t/(duration/3)))
        stage=('sine','triangle','steps')[index]
        local=t-index*duration/3
    angle=2*math.pi*local/period
    if stage=='sine':value=math.sin(angle)
    elif stage=='triangle':value=2/math.pi*math.asin(math.sin(angle))
    elif stage=='steps':value=(0,1,-1,0.5,0)[int(local/(period/4))%5]
    else:raise ValueError('Unknown profile')
    return stage,[centres[i]+amplitudes[i]*value for i in (0,1)]


def sample_reference(args,t):
    if getattr(args,'_random_plan',None):
        samples=[axis.sample(t) for axis in args._random_plan]
        return samples[0][3],[s[0] for s in samples],[(s[1]/6,s[2]/6) for s in samples]
    phase,targets=reference(t,args.profile,args.duration,args.centres,args.amplitudes,args.period)
    return phase,targets,None


def validate(args):
    if not hasattr(args,'speed_limits'):
        args.speed_limits=[args.max_rpm if v is None else v for v in (args.tilt_max_rpm,args.pan_max_rpm)]
        args.accel_limits=[args.accel_rpm_s if v is None else v for v in (args.tilt_accel_rpm_s,args.pan_accel_rpm_s)]
    for key in ('duration','period','rate_hz','telemetry_hz','arm_timeout','centre_timeout','settle_timeout','vision_timeout','interruption_duration'):
        value=getattr(args,key)
        if not math.isfinite(value) or value<=0:raise ValueError(f'{key} must be positive and finite')
    if not 5<=args.rate_hz<=100 or not 5<=args.telemetry_hz<=100:raise ValueError('Rates must be within 5..100 Hz')
    if args.duration<3 or args.period<1:raise ValueError('Use duration >=3 s and period >=1 s')
    for axis,(centre,amplitude,low,high) in enumerate(zip(args.centres,args.amplitudes,(2,2),(358,337))):
        if not all(math.isfinite(v) for v in (centre,amplitude)) or amplitude<=0 or centre-amplitude<low or centre+amplitude>high:
            raise ValueError(f'{AXES[axis]} reference exceeds its safe software range')
    if not all(math.isfinite(v) and v>0 for v in args.speed_limits+args.accel_limits):raise ValueError('Random speed/acceleration bounds must be positive and finite')
    if args.check_small_moves and any(c-5<lo or c+5>hi for c,lo,hi in zip(args.centres,(2,2),(358,337))):raise ValueError('Small-check targets exceed axis limits')
    if args.interrupt_at is not None:
        if not math.isfinite(args.interrupt_at) or not 0<args.interrupt_at<args.duration:raise ValueError('interrupt-at must be inside stream duration')
        if args.interruption_duration<0.75:raise ValueError('Interruption observation must be >=0.75 s for the current 500-ms firmware lease')
        if args.vision_timeout>=0.5:raise ValueError('Host vision timeout must be less than the firmware 500-ms lease')
    if args.tilt_port==args.pan_port or not all(1<=v<=65535 for v in (args.tilt_port,args.pan_port)):raise ValueError('Use two distinct valid UDP ports')


def preflight(clients, centres, amplitudes):
    status=[c.request('STATUS') for c in clients]
    configs=[c.request('CONFIG') for c in clients]
    for i,(s,cfg) in enumerate(zip(status,configs)):
        if not (s['axis']==i and str(s.get('dual'))=='1' and s['source']==1 and s['enabled'] and
                s['state']==5 and not s['fault'] and s['calibrated'] and s['zero'] and s.get('regulation')=='voltage'):
            raise RuntimeError(f'{AXES[i]} must be READY, calibrated and zeroed in dual voltage mode: {s}')
        if cfg.get('axis')!=i or str(cfg.get('dual'))!='1':raise RuntimeError('CONFIG axis/dual mismatch')
        if not cfg['min_mdeg']<=round((centres[i]-amplitudes[i])*1000) or round((centres[i]+amplitudes[i])*1000)>cfg['max_mdeg']:
            raise RuntimeError(f'{AXES[i]} reference exceeds actual firmware CONFIG bounds')
    return status,configs


def pair_position(clients, desired):
    spans=[]
    for i,c in enumerate(clients):
        begin=time.monotonic();c.request('POSITION',round(desired[i]*1000));end=time.monotonic()
        spans.append((begin,end))
    return spans


def disable(clients):
    outcomes=[]
    for c in clients:
        try:c.request('DISABLE');outcomes.append(True)
        except (OSError,RuntimeError,TimeoutError,ValueError):outcomes.append(False)
    return outcomes


def statuses(clients, running=False):
    result=[]
    for i,c in enumerate(clients):
        s=c.request('STATUS')
        if s['axis']!=i or str(s.get('dual'))!='1':raise RuntimeError('Axis identity changed')
        if s['fault']:raise RuntimeError(f'{AXES[i]} controller fault: {s}')
        if running and s['state']!=7:raise RuntimeError(f'{AXES[i]} stopped; no automatic rearm: {s}')
        result.append(s)
    return result


def stable_update(state, s, desired, now):
    pos=s['position_mdeg']/1000
    if not s['settled'] or s['target_mdeg']!=round(desired*1000) or abs(pos-desired)>1:
        state.clear();return False
    if not state:state.update(since=now,low=pos,high=pos)
    state['low']=min(state['low'],pos);state['high']=max(state['high'],pos)
    if state['high']-state['low']>0.5:state.update(since=now,low=pos,high=pos)
    return now-state['since']>=0.5


def hold(clients, desired, timeout, phase, emit, arm=False):
    deadline=time.monotonic()+timeout;running=[False,False];stable=[{},{}];next_report=0
    while time.monotonic()<deadline:
        for c in clients:c.request('HEARTBEAT')
        samples=statuses(clients)
        now=time.monotonic()
        for i,s in enumerate(samples):
            if s['state']==7:running[i]=True
            elif running[i] or s['state'] not in (5,6):raise RuntimeError(f'{AXES[i]} stopped; no rearm')
            emit(phase,0,i,desired[i],s,now,None,0)
        if arm and all(running):return
        if all(running) and all([stable_update(stable[i],s,desired[i],now) for i,s in enumerate(samples)]):return
        if now>=next_report:
            print(f'{phase}: '+', '.join(f'{AXES[i]}={s["position_mdeg"]/1000:.2f} deg state={s["state"]}' for i,s in enumerate(samples)),flush=True)
            next_report=now+1
        time.sleep(.06)
    raise TimeoutError(f'{phase} timed out')


def stream(clients, args, emit):
    start=time.monotonic();next_command=start;next_status=start;next_report=start
    desired=list(args.centres);spans=None;frame=0;missed=0;last_command=None
    max_gap=0;max_pair_skew=0;max_rtt=0;interruption=None;disable_at=None
    while True:
        now=time.monotonic();elapsed=now-start
        if args.interrupt_at is not None and elapsed>=args.interrupt_at and interruption is None:
            interruption=now
            print(f'Interruption: {args.failure_mode}; no more target updates or heartbeats will be sent.',flush=True)
        if interruption is not None:
            age=now-interruption
            if args.failure_mode=='vision-freeze' and age>=args.vision_timeout and disable_at is None:
                outcomes=disable(clients);disable_at=time.monotonic()
                if not any(outcomes):raise RuntimeError('Host vision timeout: DISABLE not acknowledged')
            samples=[c.request('STATUS') for c in clients]
            for i,s in enumerate(samples):
                if s['axis']!=i:raise RuntimeError('Axis identity changed')
                emit('interruption',frame,i,desired[i],s,time.monotonic(),spans,missed)
            if age>=args.interruption_duration:
                stopped=all(s['state'] in (0,5,8) for s in samples)
                if not stopped:raise RuntimeError(f'Interruption did not stop both axes: {samples}')
                if args.failure_mode=='silence':
                    if not any(s['fault']==9 for s in samples) or any(s['fault'] not in (0,9) for s in samples):
                        raise RuntimeError(f'Expected command-timeout fault after silence: {samples}')
                elif any(s['fault'] for s in samples):raise RuntimeError(f'Unexpected fault during host vision-timeout test: {samples}')
                return dict(interruption_passed=True,failure_mode=args.failure_mode,status=samples,
                            missed_command_intervals=missed,max_command_gap_s=max_gap,max_pair_send_skew_s=max_pair_skew,max_ack_rtt_s=max_rtt)
            time.sleep(min(.05,1/args.telemetry_hz));continue
        if elapsed>=args.duration:break
        if now>=next_command:
            stage,desired,args._reference_motion=sample_reference(args,elapsed)
            if last_command is not None:max_gap=max(max_gap,now-last_command)
            last_command=now;spans=pair_position(clients,desired);frame+=1
            max_pair_skew=max(max_pair_skew,spans[1][0]-spans[0][0])
            max_rtt=max(max_rtt,max(end-begin for begin,end in spans))
            next_command+=1/args.rate_hz
            after=time.monotonic()
            if next_command<after:
                skipped=math.floor((after-next_command)*args.rate_hz)+1
                missed+=skipped;next_command+=skipped/args.rate_hz
        if now>=next_status:
            samples=statuses(clients,running=True)
            for i,s in enumerate(samples):emit(stage,frame,i,desired[i],s,time.monotonic(),spans,missed)
            next_status=time.monotonic()+1/args.telemetry_hz
        if now>=next_report:
            print(f'{elapsed:.1f}/{args.duration:.1f} s, {stage}, frame={frame}, missed intervals={missed}',flush=True)
            next_report=now+1
        time.sleep(max(0,min(next_command,next_status,start+args.duration)-time.monotonic()))
    return dict(interruption_passed=None,missed_command_intervals=missed,max_command_gap_s=max_gap,
                max_pair_send_skew_s=max_pair_skew,max_ack_rtt_s=max_rtt,last_target=desired,frames=frame,
                effective_command_hz=frame/(time.monotonic()-start))


def percentile(values, fraction):
    ordered=sorted(values)
    return ordered[min(len(ordered)-1,math.ceil(fraction*len(ordered))-1)]


def estimate_lag(rows):
    # Approximate apparent following delay; not a network latency measurement.
    # Fit against recorded held commands, not idealized nominal frame times.
    if len(rows)<10 or rows[-1]['time_s']-rows[0]['time_s']<2:return None
    times=[r['time_s'] for r in rows];targets=[r['requested_deg'] for r in rows]
    if max(targets)-min(targets)<1:return None
    best=None
    for step in range(101):
        lag=step*.01;errors=[]
        for row in rows:
            t=row['time_s']-lag
            if t<times[0]+1:continue
            i=bisect.bisect_right(times,t)-1
            errors.append((row['position_deg']-targets[i])**2)
        if len(errors)<5:continue
        score=math.sqrt(statistics.mean(errors))
        if best is None or score<best[0]:best=(score,lag)
    return dict(approximate_lag_s=best[1],lag_compensated_rms_deg=best[0],search_boundary=best[1] in (0,1)) if best else None


def summarize(rows):
    result={}
    for axis in (0,1):
        groups={}
        for r in rows:
            if r['axis']==axis and (r['phase'] in ('sine','triangle','steps') or r['phase'].startswith('random')):
                groups.setdefault(r['phase'],[]).append(r)
        result[AXES[axis]]={}
        for phase,rs in groups.items():
            errors=[abs(r['position_deg']-r['requested_deg']) for r in rs]
            result[AXES[axis]][phase]=dict(samples=len(rs),rms_error_deg=math.sqrt(statistics.mean(v*v for v in errors)),
                p95_abs_error_deg=percentile(errors,.95),max_abs_error_deg=max(errors),
                within_one_degree_fraction=sum(v<=1 for v in errors)/len(errors),peak_sampled_rpm=max(abs(r['rpm']) for r in rs),
                peak_reference_rpm=max((abs(r['reference_rpm']) for r in rs if r.get('reference_rpm') is not None),default=None),
                peak_reference_accel_rpm_s=max((abs(r['reference_accel_rpm_s']) for r in rs if r.get('reference_accel_rpm_s') is not None),default=None),
                apparent_following_delay=estimate_lag(rs) if phase in ('sine','triangle') else None)
    return result


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host',default='192.168.10.2');p.add_argument('--tilt-port',type=int,default=5005);p.add_argument('--pan-port',type=int,default=5006)
    p.add_argument('--profile',choices=('sine','triangle','steps','mixed','random','random-suite'),default='mixed')
    p.add_argument('--duration',type=float,default=30);p.add_argument('--period',type=float,default=8)
    p.add_argument('--rate-hz',type=float,default=25);p.add_argument('--telemetry-hz',type=float,default=20)
    p.add_argument('--tilt-centre',type=float,default=170);p.add_argument('--pan-centre',type=float,default=170)
    p.add_argument('--tilt-amplitude',type=float,default=15);p.add_argument('--pan-amplitude',type=float,default=15)
    p.add_argument('--seed',type=int,default=1)
    p.add_argument('--max-rpm',type=float,default=30,help='Random reference velocity ceiling (not a firmware SET)')
    p.add_argument('--accel-rpm-s',type=float,default=100,help='Random reference acceleration ceiling')
    p.add_argument('--tilt-max-rpm',type=float);p.add_argument('--pan-max-rpm',type=float)
    p.add_argument('--tilt-accel-rpm-s',type=float);p.add_argument('--pan-accel-rpm-s',type=float)
    p.add_argument('--arm-timeout',type=float,default=60);p.add_argument('--centre-timeout',type=float,default=30)
    p.add_argument('--settle-timeout',type=float,default=15)
    p.add_argument('--check-small-moves',action='store_true',help='After tracking, check +/-5 degree held moves around centres')
    p.add_argument('--interrupt-at',type=float);p.add_argument('--failure-mode',choices=('silence','vision-freeze'),default='silence')
    p.add_argument('--interruption-duration',type=float,default=1);p.add_argument('--vision-timeout',type=float,default=.25)
    p.add_argument('--out',type=Path,default=Path('logs/tracking'));p.add_argument('--dry-run',action='store_true')
    return p


def main(argv=None):
    p=parser();args=p.parse_args(argv);args.centres=[args.tilt_centre,args.pan_centre];args.amplitudes=[args.tilt_amplitude,args.pan_amplitude]
    args.speed_limits=[args.max_rpm if v is None else v for v in (args.tilt_max_rpm,args.pan_max_rpm)]
    args.accel_limits=[args.accel_rpm_s if v is None else v for v in (args.tilt_accel_rpm_s,args.pan_accel_rpm_s)]
    try:validate(args)
    except ValueError as e:p.error(str(e))
    args._random_plan=[RandomAxis(args.centres[i],args.amplitudes[i],args.duration,args.speed_limits[i],
        args.accel_limits[i],args.seed+i*1009,args.profile=='random-suite') for i in (0,1)] if args.profile.startswith('random') else None
    if args.dry_run:
        samples=[]
        for i in range(41):
            at=i*args.duration/40;stage,targets,motion=sample_reference(args,at)
            samples.append(dict(t=round(at,3),phase=stage,targets=targets,reference_rpm_accel=motion))
        print(json.dumps(dict(rate_hz=args.rate_hz,preview=samples,
            random_segments=[axis.report() for axis in args._random_plan] if args._random_plan else None),indent=2));return
    args.out.mkdir(parents=True,exist_ok=True)
    base=args.out/('tracking_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ'))
    summary=dict(log_base=str(base),settings={k:str(v) if isinstance(v,Path) else v for k,v in vars(args).items() if not k.startswith('_')},completed=False,error=None)
    if args._random_plan:summary['random_segments']=[axis.report() for axis in args._random_plan]
    clients=[];rows=[];attempted=False
    origin=time.monotonic()
    try:
        for port in (args.tilt_port,args.pan_port):clients.append(Client(args.host,port))
        initial,configs=preflight(clients,args.centres,args.amplitudes);summary.update(initial_status=initial,config=configs)
        if any(str(s.get('phase_trip_enabled'))=='0' for s in initial):
            print('Note: firmware reports the temporary software phase-current magnitude bypass.',flush=True)
        with base.with_suffix('.csv').open('w',newline='') as f:
            fields=['time_s','phase','frame','axis','requested_deg','echo_target_deg','position_deg','error_deg','rpm','state','fault','settled','command_sent_s','ack_rtt_s','missed_command_intervals','reference_rpm','reference_accel_rpm_s']
            writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
            def emit(phase,frame,axis,target,s,now,spans,missed):
                sent,end=spans[axis] if spans else (None,None)
                row=dict(time_s=now-origin,phase=phase,frame=frame,axis=axis,requested_deg=target,
                         echo_target_deg=s['target_mdeg']/1000,position_deg=s['position_mdeg']/1000,
                         error_deg=s['position_mdeg']/1000-target,rpm=s['rpm_milli']/1000,
                         state=s['state'],fault=s['fault'],settled=s['settled'],
                         command_sent_s=sent-origin if sent is not None else None,
                         ack_rtt_s=end-sent if sent is not None else None,missed_command_intervals=missed)
                motion=getattr(args,'_reference_motion',None) if phase.startswith('random') else None
                row['reference_rpm']=motion[axis][0] if motion else None
                row['reference_accel_rpm_s']=motion[axis][1] if motion else None
                rows.append(row);writer.writerow(row);f.flush()
            attempted=True;pair_position(clients,args.centres)
            print('Press physical S1 once. Both motors first move to the reference centres; S2/Ctrl-C stops.',flush=True)
            hold(clients,args.centres,args.arm_timeout,'arming',emit,arm=True)
            hold(clients,args.centres,args.centre_timeout,'centring',emit)
            summary['stream']=stream(clients,args,emit)
            if args.interrupt_at is None:
                print('Reference finished; holding final target to measure settling.',flush=True)
                hold_start=time.monotonic()
                hold(clients,summary['stream']['last_target'],args.settle_timeout,'final_hold',emit)
                summary['final_hold_s']=time.monotonic()-hold_start
            if args.check_small_moves and args.interrupt_at is None:
                summary['small_checks']=[]
                for label,offset in [('small_centre',0),('small_positive',5),('small_negative',-5),('small_return',0)]:
                    targets=[v+offset for v in args.centres];began=time.monotonic()
                    pair_position(clients,targets)
                    hold(clients,targets,args.settle_timeout,label,emit)
                    summary['small_checks'].append(dict(phase=label,targets=targets,completion_s=time.monotonic()-began))
            summary['completed']=True
    except BaseException as error:
        summary['error']=f'{type(error).__name__}: {error}';raise
    finally:
        if attempted:summary['disable_acknowledged']=disable(clients)
        for c in clients:c.close()
        summary['tracking']=summarize(rows)
        base.with_suffix('.json').write_text(json.dumps(summary,indent=2)+'\n')
        print('Measured tracking metrics (laptop-polled, include motion transients):',flush=True)
        print(json.dumps(summary['tracking'],indent=2),flush=True)
        print(f'Logs: {base}.csv / .json',flush=True)
    return summary

if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:print('Stopped by user.');raise SystemExit(130)
    except (OSError,RuntimeError,TimeoutError,ValueError) as error:print(f'FAIL: {error}');raise SystemExit(1)
