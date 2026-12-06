import copy
import contextlib
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Tools'))
import tracking_tune as tune

class Peer:
    def __init__(self,axis):
        self.axis=axis;self.calls=[];self.fault=0
        self.config=dict(schema=1,axis=axis,dual=1,current_pi=0,velocity_kp=215 if axis==0 else 430,
            velocity_ki=18795 if axis==0 else 42300,position_kp=5500 if axis==0 else 5000,
            max_rpm=110000,accel_rpm_s=150000 if axis==0 else 199502,run_volts=6000,duty_span=250,voltage_limit=6000)
    def request(self,op,value=None):
        self.calls.append((op,value))
        if op=='STATUS':return dict(state=8 if self.fault else 5,fault=self.fault)
        if op=='SET':
            key,v=map(int,value.split());self.config[tune.ALL_KEYS[key]]=v;return 'OK'
        if op=='CONFIG':
            c=dict(self.config);h=2166136261
            for key in (*tune.ALL_KEYS,'duty_span','voltage_limit'):
                for b in struct.pack('<I',c[key]):h=((h^b)*16777619)&0xffffffff
            c['checksum']=h;return c
        return 'OK'

def metric(value):
    return dict(objective=value,phases={p:dict(rms_error_deg=value,p95_abs_error_deg=value*1.3,max_abs_error_deg=value*2)
        for p in ('random_slow','random_medium','random_fast')},final_hold_s=1,small_completion_s=1,
        effective_command_hz=100,missed_fraction=0,final_error_deg=.1,
        small={p:dict(overshoot_deg=.5,final_error_deg=.1) for p in ('small_positive','small_negative','small_return')})

class TuningTests(unittest.TestCase):
    def args(self):return tune.parser().parse_args(['--axis','0'])
    def batch(self,folder,mode=None):
        peers=[Peer(0),Peer(1)];seen=[];starting=[dict(p.config) for p in peers]
        def runner(argv):
            args=tune.tracking.parser().parse_args(argv);name=args.out.name;seen.append(name)
            if mode=='fault' and name=='position_lower':raise TimeoutError('lost packet')
            if mode=='stop' and name=='position_lower':raise KeyboardInterrupt()
            if mode=='restore_fault' and name=='position_lower':peers[0].fault=5;raise RuntimeError('controller fault')
            value=7 if name in ('position_higher','winner_repeat','holdout_candidate') else 10 if name in ('baseline','holdout_baseline') else 11
            selected=metric(value);other=metric(5)
            if mode=='no_improvement':selected=metric(10)
            if mode=='holdout_failure' and name=='holdout_candidate':selected=metric(12)
            if mode=='other_regression' and value==7:other=metric(10)
            return dict(config=[dict(p.config) for p in peers],log_base=str(args.out/'trial'),_scores=[selected,other])
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                report=tune.batch(peers,self.args(),folder,runner=runner,scorer=lambda r,axis:r['_scores'][axis])
            return report,peers,starting,seen
        finally:
            self.last_peers=peers;self.starting=starting
    def test_winner_requires_repeat_and_matched_holdout_then_restores(self):
        with tempfile.TemporaryDirectory() as folder:
            report,peers,start,seen=self.batch(folder)
            self.assertTrue(report['recommendation']['verified']);self.assertTrue(report['baseline_restored'])
            self.assertEqual(seen[-3:],['winner_repeat','holdout_baseline','holdout_candidate'])
            for peer,cfg in zip(peers,start):self.assertEqual(peer.config,cfg)
            self.assertFalse(any(op=='SET' for op,_ in peers[1].calls))
            self.assertTrue(all(int(v.split()[0])<3 for op,v in peers[0].calls if op=='SET'))
    def test_no_improvement_recommends_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            report,_,_,seen=self.batch(folder,'no_improvement')
            self.assertIsNone(report['recommendation']);self.assertNotIn('winner_repeat',seen)
    def test_holdout_failure_rejects_winner(self):
        with tempfile.TemporaryDirectory() as folder:
            report,_,_,_=self.batch(folder,'holdout_failure');self.assertIsNone(report['recommendation'])
    def test_other_axis_regression_rejects_candidate(self):
        with tempfile.TemporaryDirectory() as folder:
            report,_,_,_=self.batch(folder,'other_regression');self.assertIsNone(report['recommendation'])
    def test_fault_cancels_and_restores(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(TimeoutError):self.batch(folder,'fault')
            r=json.loads(Path(folder,'tuning_report.json').read_text());self.assertTrue(r['baseline_restored']);self.assertIn('lost packet',r['error'])
    def test_keyboard_stop_restores(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(KeyboardInterrupt):self.batch(folder,'stop')
            self.assertTrue(json.loads(Path(folder,'tuning_report.json').read_text())['baseline_restored'])
    def test_latched_fault_records_restore_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(RuntimeError):self.batch(folder,'restore_fault')
            r=json.loads(Path(folder,'tuning_report.json').read_text());self.assertFalse(r['baseline_restored']);self.assertIn('restore_error',r)
    def test_stage_regression_rejected_even_if_mean_better(self):
        b=metric(10);v=metric(7);v['phases']['random_fast']['rms_error_deg']=20
        self.assertTrue(tune.qualify(v,b,self.args()))
    def test_small_overshoot_and_timing_gates(self):
        v=metric(7);v['small']['small_positive']['overshoot_deg']=3
        self.assertIn('Small moves did not qualify',tune.qualify(v,metric(10),self.args()))
        v=metric(7);v['effective_command_hz']=50
        self.assertIn('Command timing did not qualify',tune.qualify(v,metric(10),self.args()))
    def test_dry_run_opens_no_socket(self):
        with patch.object(tune,'Client',side_effect=AssertionError('network')),contextlib.redirect_stdout(io.StringIO()):tune.main(['--axis','0','--dry-run'])
    def test_only_gain_changes_allowed(self):
        peers=[Peer(0),Peer(1)];baseline=[tune.checked_config(p,i) for i,p in enumerate(peers)]
        with self.assertRaises(ValueError):tune.set_gains(peers,0,dict(velocity_kp=.2,velocity_ki=20,position_kp=5,run_volts=7),baseline)
        self.assertFalse(any(op=='SET' for op,_ in peers[0].calls))

    def test_actual_emulator_report_and_small_move_csv_can_be_scored(self):
        from test_client_tracking import Clock,Peer as Motor
        clock=Clock();peers=[Motor(i,clock) for i in (0,1)]
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(tune.tracking,'Client',side_effect=peers),patch.object(tune.tracking.time,'monotonic',side_effect=clock.monotonic),patch.object(tune.tracking.time,'sleep',side_effect=clock.sleep),contextlib.redirect_stdout(io.StringIO()):
                report=tune.tracking.main(['--profile','random-suite','--duration','12','--rate-hz','10','--telemetry-hz','10','--check-small-moves','--out',folder])
            value=tune.score(report,0)
            self.assertLess(value['objective'],.001);self.assertLess(value['final_error_deg'],.001)
            self.assertEqual(len(value['small']),3)
    def test_final_accuracy_regression_is_rejected(self):
        value=metric(7);value['final_error_deg']=.6
        self.assertIn('Final accuracy regressed',tune.qualify(value,metric(10),self.args()))
