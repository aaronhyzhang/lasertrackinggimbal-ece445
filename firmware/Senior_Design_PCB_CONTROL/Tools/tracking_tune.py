"""Compare tracking gains on one axis, validate a winner, restore starting gains.

No firmware changes; uses tracking_emulator and the existing runtime SET API.
Each physical trial requires S1 again. STOP/fault/timeout cancels the batch.
"""
import argparse
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import struct
import time
from position_client import Client
import tracking_emulator as tracking

GAIN_KEYS=('velocity_kp','velocity_ki','position_kp')
ALL_KEYS=('velocity_kp','velocity_ki','position_kp','max_rpm','accel_rpm_s','run_volts')


def checked_config(client, axis):
    c=client.request('CONFIG')
    if c.get('schema')!=1 or c.get('axis')!=axis or str(c.get('dual'))!='1' or c.get('current_pi')!=0:
        raise RuntimeError('Requires dual voltage-mode CONFIG for the expected axis')
    checksum=2166136261
    for key in (*ALL_KEYS,'duty_span','voltage_limit'):
        for byte in struct.pack('<I',c[key]):checksum=((checksum^byte)*16777619)&0xffffffff
    if c.get('checksum')!=checksum:raise RuntimeError('CONFIG checksum mismatch')
    return c


def ready(clients, timeout=2):
    deadline=time.monotonic()+timeout
    while True:
        states=[c.request('STATUS') for c in clients]
        if any(s['fault'] for s in states):raise RuntimeError(f'Fault latched; reset/recalibration may be required: {states}')
        if all(s['state'] in (0,5) for s in states):return
        if time.monotonic()>=deadline:raise RuntimeError('Both axes must be inhibited before changing gains')
        time.sleep(.02)


def set_gains(clients, axis, values, baseline):
    ready(clients)
    if set(values)!=set(GAIN_KEYS):raise ValueError('Specify all three gains and no limits')
    limits=dict(velocity_kp=(0,50),velocity_ki=(0,500),position_kp=(.001,200))
    for key in GAIN_KEYS:
        v=values[key]
        if not math.isfinite(v) or not limits[key][0]<=v<=limits[key][1]:raise ValueError(f'Invalid gain {key}')
        clients[axis].request('SET',f'{ALL_KEYS.index(key)} {round(v*1000)}')
    actual=[checked_config(c,i) for i,c in enumerate(clients)]
    for i,c in enumerate(actual):
        for key in ALL_KEYS:
            expected=round(values[key]*1000) if i==axis and key in GAIN_KEYS else baseline[i][key]
            if c[key]!=expected:raise RuntimeError(f'Unexpected configuration change on axis {i}: {key}')
    outcomes=tracking.disable(clients) # Release SET ownership before emulator opens its sockets.
    if not all(outcomes):raise RuntimeError('Could not release parameter ownership before trial')
    ready(clients)
    return actual


def candidate_plan(base):
    def gain(name,key,factor):
        values=dict(base);values[key]=round(values[key]*factor,3)
        return dict(name=name,gains=values)
    return [gain('position_lower','position_kp',.8),gain('position_higher','position_kp',1.2),
            gain('velocity_damping','velocity_kp',1.25),gain('velocity_integral','velocity_ki',1.25)]


def csv_metrics(report, axis):
    path=Path(report['log_base']).with_suffix('.csv')
    rows=[r for r in csv.DictReader(path.open()) if int(r['axis'])==axis]
    checks={}
    for phase in ('small_positive','small_negative','small_return'):
        rs=[r for r in rows if r['phase']==phase]
        if not rs:raise RuntimeError(f'Missing {phase} qualification trace')
        target=float(rs[0]['requested_deg']);direction=-1 if phase=='small_negative' else 1
        positions=[float(r['position_deg']) for r in rs]
        checks[phase]=dict(overshoot_deg=max(0,max(direction*(v-target) for v in positions)),
            final_error_deg=abs(positions[-1]-target))
    tail=[r for r in rows if r['phase']=='final_hold']
    if not tail:raise RuntimeError('Missing final hold')
    return dict(small=checks,final_error_deg=abs(float(tail[-1]['error_deg'])))


def score(report, axis):
    if not report.get('completed') or report.get('error'):raise RuntimeError('Incomplete trial cannot be scored')
    data=report['tracking']['tilt' if axis==0 else 'pan']
    phases=('random_slow','random_medium','random_fast')
    if any(name not in data or data[name]['samples']<20 for name in phases):raise RuntimeError('Insufficient samples for all three demand stages')
    quality=csv_metrics(report,axis)
    return dict(objective=sum(data[name]['rms_error_deg'] for name in phases)/3,
        phases={name:{key:data[name][key] for key in ('rms_error_deg','p95_abs_error_deg','max_abs_error_deg')} for name in phases},
        final_hold_s=report['final_hold_s'],small_completion_s=max(c['completion_s'] for c in report['small_checks'] if c['phase']!='small_centre'),
        effective_command_hz=report['stream']['effective_command_hz'],
        missed_fraction=report['stream']['missed_command_intervals']/max(1,report['stream']['frames']+report['stream']['missed_command_intervals']),**quality)


def qualify(value, baseline, args):
    reasons=[]
    if value['effective_command_hz']<.9*args.rate_hz or value['missed_fraction']>.05:reasons.append('Command timing did not qualify')
    if value['final_error_deg']>1:reasons.append('Final error exceeds one degree')
    if any(c['final_error_deg']>1 or c['overshoot_deg']>args.max_small_overshoot for c in value['small'].values()):reasons.append('Small moves did not qualify')
    if baseline is not None:
        if value['final_error_deg']>baseline['final_error_deg']+.2:reasons.append('Final accuracy regressed')
        for phase,c in value['small'].items():
            if c['final_error_deg']>baseline['small'][phase]['final_error_deg']+.2 or c['overshoot_deg']>baseline['small'][phase]['overshoot_deg']*(1+args.max_regression)+.2:reasons.append(f'{phase} accuracy/overshoot regressed')
        for phase,metrics in value['phases'].items():
            for key in ('rms_error_deg','p95_abs_error_deg'):
                if metrics[key]>baseline['phases'][phase][key]*(1+args.max_regression)+.1:
                    reasons.append(f'{phase} {key} regressed')
            if metrics['max_abs_error_deg']>baseline['phases'][phase]['max_abs_error_deg']*1.2+.5:reasons.append(f'{phase} peak error regressed')
        for key in ('final_hold_s','small_completion_s'):
            if value[key]>baseline[key]*(1+args.max_regression)+.1:reasons.append(f'{key} regressed')
    return reasons


def trial_arguments(args, baseline, seed, out):
    result=['--host',args.host,'--tilt-port',str(args.tilt_port),'--pan-port',str(args.pan_port),
        '--profile','random-suite','--duration',str(args.duration),'--rate-hz',str(args.rate_hz),
        '--telemetry-hz',str(args.telemetry_hz),'--seed',str(seed),'--check-small-moves','--out',str(out),
        '--tilt-centre',str(args.tilt_centre),'--pan-centre',str(args.pan_centre),
        '--tilt-amplitude',str(args.tilt_amplitude),'--pan-amplitude',str(args.pan_amplitude),
        '--arm-timeout',str(args.arm_timeout),'--settle-timeout',str(args.settle_timeout)]
    for axis,name in enumerate(('tilt','pan')):
        result+=['--'+name+'-max-rpm',str(baseline[axis]['max_rpm']/1000),
                 '--'+name+'-accel-rpm-s',str(baseline[axis]['accel_rpm_s']/1000)]
    return result


def batch(clients, args, folder, runner=tracking.main, scorer=score):
    baseline=[checked_config(c,i) for i,c in enumerate(clients)]
    base={key:baseline[args.axis][key]/1000 for key in GAIN_KEYS}
    report=dict(axis=args.axis,baseline=baseline,candidates=[],recommendation=None,
        baseline_restored=False,error=None,objective='Mean RMS across slow/medium/fast; per-stage error, small-move and final-hold regression gates')
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    def save():Path(folder,'tuning_report.json').write_text(json.dumps(report,indent=2)+'\n')
    def execute(name,gains,seed):
        print(f'\n{name}: axis {args.axis}, gains={gains}. Fresh S1 required.',flush=True)
        config=set_gains(clients,args.axis,gains,baseline)
        result=runner(trial_arguments(args,baseline,seed,folder/name))
        for i,c in enumerate(result['config']):
            for key in ALL_KEYS:
                if c[key]!=config[i][key]:raise RuntimeError('Emulator trial CONFIG does not match applied settings')
        record=dict(name=name,gains=gains,seed=seed,log_base=result['log_base'],score=scorer(result,args.axis),other_score=scorer(result,1-args.axis))
        save();return record
    try:
        ready(clients)
        initial=execute('baseline',base,args.seed);report['baseline_trial']=initial
        reasons=qualify(initial['score'],None,args)
        reasons+=qualify(initial['other_score'],None,args)
        if reasons:raise RuntimeError('Baseline did not qualify: '+'; '.join(reasons))
        best=None
        for candidate in candidate_plan(base)[:args.max_candidates]:
            record=execute(candidate['name'],candidate['gains'],args.seed)
            record['rejection_reasons']=qualify(record['score'],initial['score'],args)+['Other axis: '+v for v in qualify(record['other_score'],initial['other_score'],args)]
            record['improvement_fraction']=(1-record['score']['objective']/initial['score']['objective']) if initial['score']['objective']>1e-9 else 0
            record['eligible']=not record['rejection_reasons'] and record['improvement_fraction']>=args.min_improvement
            report['candidates'].append(record);save()
            print(f"Result: mean RMS {record['score']['objective']:.3f} deg; improvement {record['improvement_fraction']:.1%}; eligible={record['eligible']}",flush=True)
            if record['eligible'] and (best is None or record['score']['objective']<best['score']['objective']):best=record
        if best is None:
            report['reason']='No candidate demonstrated the required improvement without regressions';return report
        repeat=execute('winner_repeat',best['gains'],args.seed);report['winner_repeat']=repeat
        if qualify(repeat['score'],initial['score'],args) or qualify(repeat['other_score'],initial['other_score'],args) or repeat['score']['objective']>initial['score']['objective']*(1-args.min_improvement):
            report['reason']='Winner did not repeat its improvement';return report
        held_base=execute('holdout_baseline',base,args.seed+10001);report['holdout_baseline']=held_base
        if qualify(held_base['score'],None,args) or qualify(held_base['other_score'],None,args):report['reason']='Holdout baseline did not qualify';return report
        held=execute('holdout_candidate',best['gains'],args.seed+10001);report['holdout_candidate']=held
        reasons=qualify(held['score'],held_base['score'],args)+['Other axis: '+v for v in qualify(held['other_score'],held_base['other_score'],args)]
        if reasons or held['score']['objective']>held_base['score']['objective']*(1-args.min_improvement):
            report['reason']='Winner did not qualify on independent seed';report['holdout_rejections']=reasons;return report
        report['recommendation']=dict(gains=best['gains'],axis=args.axis,verified=True,
            apply_command=f"py -3 .\\Tools\\run_commission.py set --axis {args.axis} --port {args.tilt_port if args.axis==0 else args.pan_port} "+' '.join(f'--{key.replace("_","-")} {best["gains"][key]}' for key in GAIN_KEYS))
        return report
    except BaseException as e:
        report['error']=f'{type(e).__name__}: {e}';raise
    finally:
        report['disable_acknowledged']=tracking.disable(clients)
        try:set_gains(clients,args.axis,base,baseline);report['baseline_restored']=True
        except (OSError,RuntimeError,TimeoutError,ValueError) as e:
            report['restore_error']=str(e)
            print('Baseline restoration failed. Both drives were sent DISABLE; retain this report for recovery. Do not continue testing.',flush=True)
        save()
        print(f'Report: {folder}/tuning_report.json',flush=True)


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--axis',type=int,choices=(0,1),required=True)
    p.add_argument('--host',default='192.168.10.2');p.add_argument('--tilt-port',type=int,default=5005);p.add_argument('--pan-port',type=int,default=5006)
    p.add_argument('--duration',type=float,default=30);p.add_argument('--rate-hz',type=float,default=100);p.add_argument('--telemetry-hz',type=float,default=20)
    p.add_argument('--tilt-centre',type=float,default=170);p.add_argument('--pan-centre',type=float,default=170)
    p.add_argument('--tilt-amplitude',type=float,default=60);p.add_argument('--pan-amplitude',type=float,default=60)
    p.add_argument('--seed',type=int,default=3);p.add_argument('--max-candidates',type=int,choices=range(1,5),default=4)
    p.add_argument('--arm-timeout',type=float,default=60);p.add_argument('--settle-timeout',type=float,default=15)
    p.add_argument('--min-improvement',type=float,default=.05);p.add_argument('--max-regression',type=float,default=.15)
    p.add_argument('--max-small-overshoot',type=float,default=2)
    p.add_argument('--out',type=Path,default=Path('logs/tracking_tuning'));p.add_argument('--dry-run',action='store_true')
    return p


def main(argv=None):
    p=parser();args=p.parse_args(argv)
    if not all(math.isfinite(v) and v>0 for v in (args.duration,args.rate_hz,args.telemetry_hz,args.arm_timeout,args.settle_timeout,args.max_small_overshoot)) or not 0<args.min_improvement<1 or not 0<=args.max_regression<1:p.error('Invalid tuning limits')
    if args.duration<12:p.error('Use at least12s for three demand stages')
    # Validate reference geometry/rates offline before any SET or ownership claim.
    dummy=[dict(max_rpm=110000,accel_rpm_s=150000),dict(max_rpm=110000,accel_rpm_s=199502)]
    ref=tracking.parser().parse_args(trial_arguments(args,dummy,args.seed,args.out/'preview'))
    ref.centres=[ref.tilt_centre,ref.pan_centre];ref.amplitudes=[ref.tilt_amplitude,ref.pan_amplitude]
    try:tracking.validate(ref)
    except ValueError as e:p.error(str(e))
    if args.dry_run:
        example=dict(zip(GAIN_KEYS,(.215,18.795,5.5) if args.axis==0 else (.43,42.3,5)))
        print(json.dumps(dict(note='Illustrative defaults only; live run reads actual CONFIG',axis=args.axis,
            candidates=candidate_plan(example)[:args.max_candidates],max_physical_trials=1+args.max_candidates+3,
            stages=['random_slow','random_medium','random_fast','small held moves']),indent=2));return
    folder=args.out/('axis'+str(args.axis)+'_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ'))
    clients=[]
    try:
        for port in (args.tilt_port,args.pan_port):clients.append(Client(args.host,port))
        tracking.preflight(clients,[args.tilt_centre,args.pan_centre],[args.tilt_amplitude,args.pan_amplitude])
        report=batch(clients,args,folder)
        if not report['baseline_restored']:raise RuntimeError('Baseline restore failed; see tuning_report.json')
        print(json.dumps(dict(recommendation=report['recommendation'],baseline_restored=report['baseline_restored'],reason=report.get('reason')),indent=2),flush=True)
    finally:
        for c in clients:c.close()

if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:print('Batch stopped by user.');raise SystemExit(130)
    except (OSError,RuntimeError,TimeoutError,ValueError) as e:print(f'FAIL: {e}');raise SystemExit(1)
