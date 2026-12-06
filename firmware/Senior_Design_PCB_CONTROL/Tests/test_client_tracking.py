import contextlib
import io
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Tools'))
import tracking_emulator as tool

class Clock:
    def __init__(self):self.now=10.0
    def monotonic(self):return self.now
    def sleep(self,dt):self.now+=max(0,dt)
class Peer:
    def __init__(self,axis,clock,fail_after=None):
        self.axis=axis;self.clock=clock;self.target=170000;self.running=False;self.fault=0
        self.last=clock.now;self.calls=[];self.positions=0;self.fail_after=fail_after;self.closed=False
    def request(self,op,*values):
        self.calls.append(op);self.clock.now+=.001
        if self.running and self.clock.now-self.last>.5:self.fault=9;self.running=False
        if op=='CONFIG':return dict(axis=self.axis,dual=1,min_mdeg=2000,max_mdeg=337000 if self.axis else 358000)
        if op=='STATUS':return dict(axis=self.axis,dual=1,source=1,enabled=1,calibrated=1,zero=1,
            state=8 if self.fault else 7 if self.running else 5,fault=self.fault,
            regulation='voltage',position_mdeg=self.target,target_mdeg=self.target,rpm_milli=0,settled=int(self.running))
        if op=='POSITION':
            self.positions+=1
            if self.fail_after and self.positions>=self.fail_after:raise TimeoutError('scripted packet loss')
            self.target=values[0];self.running=True;self.last=self.clock.now
        elif op=='HEARTBEAT':self.last=self.clock.now
        elif op=='DISABLE':self.running=False
        return 'OK'
    def close(self):self.closed=True

class TrackingTests(unittest.TestCase):
    def args(self,extras=()):
        a=tool.parser().parse_args(list(extras));a.centres=[a.tilt_centre,a.pan_centre];a.amplitudes=[a.tilt_amplitude,a.pan_amplitude];return a
    def test_reference_bounds(self):
        for profile in ('sine','triangle','steps','mixed'):
            for i in range(301):
                _,values=tool.reference(i/10,profile,30,[170,180],[15,20],8)
                self.assertTrue(155<=values[0]<=185 and 160<=values[1]<=200)
    def test_bad_bounds_and_nonfinite(self):
        for extras in [('--pan-centre','335'),('--rate-hz','nan'),('--duration','inf'),('--tilt-amplitude','0'),('--pan-port','5005')]:
            with self.subTest(extras=extras),self.assertRaises(ValueError):tool.validate(self.args(extras))
    def test_interrupt_validation(self):
        for extras in [('--interrupt-at','31'),('--interrupt-at','1','--interruption-duration','.2'),('--interrupt-at','1','--vision-timeout','.6')]:
            with self.assertRaises(ValueError):tool.validate(self.args(extras))
    def test_dry_run_never_opens_socket(self):
        with patch.object(tool,'Client',side_effect=AssertionError('network')),contextlib.redirect_stdout(io.StringIO()):tool.main(['--dry-run'])
    def exercise(self,extra=(),fail_after=None):
        clock=Clock();peers=[Peer(i,clock,fail_after) for i in (0,1)]
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(tool,'Client',side_effect=peers),patch.object(tool.time,'monotonic',side_effect=clock.monotonic),patch.object(tool.time,'sleep',side_effect=clock.sleep),contextlib.redirect_stdout(io.StringIO()):
                if fail_after:
                    with self.assertRaises(TimeoutError):tool.main(['--duration','3','--rate-hz','10','--telemetry-hz','10','--out',folder,*extra])
                else:tool.main(['--duration','3','--rate-hz','10','--telemetry-hz','10','--out',folder,*extra])
            report=json.loads(next(Path(folder).glob('*.json')).read_text())
            self.assertTrue(all(p.closed and p.calls[-1]=='DISABLE' for p in peers))
            return report,peers
    def test_stream_updates_without_settle_wait_between_targets(self):
        report,peers=self.exercise()
        self.assertTrue(report['completed']);self.assertGreater(peers[0].positions,20)
        self.assertIn('sine',report['tracking']['tilt']);self.assertIn('final_hold_s',report)
        self.assertTrue(all('SET' not in p.calls and 'CALIBRATE' not in p.calls for p in peers))
    def test_silence_expires_lease(self):
        report,_=self.exercise(['--interrupt-at','1','--failure-mode','silence'])
        self.assertTrue(report['stream']['interruption_passed']);self.assertEqual(report['stream']['status'][0]['fault'],9)
    def test_vision_freeze_disables_before_lease(self):
        report,_=self.exercise(['--interrupt-at','1','--failure-mode','vision-freeze'])
        self.assertTrue(report['stream']['interruption_passed']);self.assertEqual(report['stream']['status'][0]['fault'],0)
    def test_packet_failure_disables_both_and_saves_failure(self):
        report,_=self.exercise(fail_after=4)
        self.assertFalse(report['completed']);self.assertIn('packet loss',report['error'])
    def test_echo_mismatch_cannot_settle(self):
        state={};s=dict(position_mdeg=10000,target_mdeg=11000,settled=1)
        self.assertFalse(tool.stable_update(state,s,10,1));self.assertFalse(state)
    def test_lag_estimate_known_delayed_sine(self):
        rows=[dict(time_s=i*.05,requested_deg=10*math.sin(i*.05),position_deg=10*math.sin(i*.05-.2)) for i in range(160)]
        self.assertAlmostEqual(tool.estimate_lag(rows)['approximate_lag_s'],.2,delta=.05)


class RandomTrajectoryTests(unittest.TestCase):
    def test_continuous_bounds_and_rest_endpoints(self):
        for suite in (False,True):
            axis=tool.RandomAxis(170,60,90,30,100,1,suite)
            for i in range(18001):
                pos,v,a,phase=axis.sample(i*.005)
                self.assertTrue(110-1e-9<=pos<=230+1e-9)
                speed=5 if phase=='random_slow' else 15 if phase=='random_medium' else 30
                accel=15 if phase=='random_slow' else 50 if phase=='random_medium' else 100
                self.assertLessEqual(abs(v)/6,speed+1e-7)
                self.assertLessEqual(abs(a)/6,accel+1e-7)
            for seg in axis.segments:
                for end in (seg['start'],seg['end']):
                    _,v,a,_=axis.sample(end)
                    self.assertAlmostEqual(v,0,places=6);self.assertAlmostEqual(a,0,places=6)
    def test_seed_reproducible_and_axes_independent(self):
        a=tool.RandomAxis(170,60,30,15,50,42)
        b=tool.RandomAxis(170,60,30,15,50,42)
        c=tool.RandomAxis(170,60,30,15,50,1051)
        self.assertEqual(a.report(),b.report());self.assertNotEqual(a.report(),c.report())
    def test_segment_analytic_peaks_respect_stage_limits(self):
        axis=tool.RandomAxis(170,75,60,30,100,9,True)
        for s in axis.report():
            self.assertLessEqual(s['peak_reference_rpm'],s['max_rpm']+1e-8)
            self.assertLessEqual(s['peak_reference_accel_rpm_s'],s['accel_rpm_s']+1e-8)
    def test_short_run_and_low_limits_still_finish_at_rest(self):
        axis=tool.RandomAxis(170,100,3,.1,.1,7,True)
        self.assertAlmostEqual(axis.segments[-1]['end'],3)
        self.assertAlmostEqual(axis.sample(3)[1],0);self.assertAlmostEqual(axis.sample(3)[2],0)
    def test_random_dry_run_opens_no_socket(self):
        with patch.object(tool,'Client',side_effect=AssertionError('network')),contextlib.redirect_stdout(io.StringIO()) as output:
            tool.main(['--profile','random-suite','--duration','9','--dry-run'])
        report=json.loads(output.getvalue());self.assertEqual(len(report['random_segments']),2)
        self.assertIn('reference_rpm_accel',report['preview'][0])
    def test_negative_limits_rejected(self):
        a=tool.parser().parse_args(['--profile','random','--max-rpm','-1'])
        a.centres=[170,170];a.amplitudes=[60,60]
        with self.assertRaises(ValueError):tool.validate(a)

    def test_random_suite_streams_and_saves_reference_metadata(self):
        report,peers=TrackingTests().exercise(['--profile','random-suite'])
        self.assertTrue(report['completed']);self.assertEqual(len(report['random_segments']),2)
        for axis in ('tilt','pan'):
            self.assertIn('random_fast',report['tracking'][axis])
            self.assertIsNotNone(report['tracking'][axis]['random_fast']['peak_reference_rpm'])
        self.assertGreater(peers[0].positions,20)
