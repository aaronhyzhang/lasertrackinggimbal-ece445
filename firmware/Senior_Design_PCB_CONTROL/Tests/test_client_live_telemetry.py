import contextlib
import csv
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Tools'))
import live_telemetry as tool
from position_client import Client

def diag(axis):
    d=dict.fromkeys(tool.DIAG_KEYS,0)
    d.update(axis=axis,ms=100,state=7,rx_mdeg=110000,target_mdeg=110000,traj_mdeg=105000,pos_mdeg=103000,
             rx_n=10,rx_age_ms=10,limit_mv=6000,requested_mv=6500,vq_mv=6000,sat=1)
    return d

def health(axis):
    d=dict.fromkeys(tool.HEALTH_KEYS,0);d.update(axis=axis,ms=100,mbps=100,duplex=1);return d

class Clock:
    def __init__(self):self.now=1
    def monotonic(self):return self.now
    def sleep(self,t):self.now+=t

class Peer:
    def __init__(self,axis):self.axis=axis;self.calls=[];self.closed=False
    def request(self,op):
        self.calls.append(op)
        assert op in ('CONFIG','DIAG','HEALTH'), 'Viewer attempted a state-changing command'
        if op=='CONFIG':return {'axis':self.axis}
        return diag(self.axis) if op=='DIAG' else health(self.axis)
    def close(self):self.closed=True

class LiveTests(unittest.TestCase):
    def test_error_separation(self):
        self.assertEqual(tool.observation(diag(0)),dict(target_error=7,planner_error=5,motor_error=2,sat=True))
        self.assertEqual(tool.metrics([tool.observation(diag(0))])['saturated_fraction'],1)

    def test_unknown_or_incomplete_firmware(self):
        for d in ({'supported':0}, {'axis':1}, {'axis':0}):
            with self.assertRaises(ValueError):tool.validate(d,0,tool.DIAG_KEYS)

    def test_client_parses_extended_packet(self):
        class Sock:
            def send(self,p):self.packet=p
            def recv(self,n):
                self.limit=n
                return ('D1 '+' '.join(f'{k}={v}' for k,v in diag(0).items())).encode()
        c=Client.__new__(Client);c.sock=Sock();c.session=1;c.sequence=0
        self.assertEqual(c.request('DIAG')['rx_mdeg'],110000)
        self.assertGreaterEqual(c.sock.limit,1400)

    def test_dashboard_fault_and_units(self):
        d=diag(0);d['fault']=8;h=health(0);h.update(trip=1,trip_state=7,drv_trip=3,board_fault=1)
        text=tool.dashboard({0:d},{0:h},{0:[tool.observation(d)]},{0:100},{},{0:.001},{0:.5})
        for word in ('FOLLOWING','NFAULT_EDGE','FROZEN TRIP','100Mb/s','110.000','5.000','2.000'):
            self.assertIn(word,text)

    def test_continuous_mode_is_labelled(self):
        d=diag(0);d.update(continuous_abs=1,target_v_mrpm=2500,follow_mdeg=1200)
        text=tool.dashboard({0:d},{},{0:[tool.observation(d)]},{0:100},{},{},{})
        self.assertIn('tracking=1',text)
        self.assertIn('direct position reference',text)
        self.assertIn('2.50RPM',text)

    def test_frozen_feedback_reasons_are_not_post_stop_flags(self):
        d=diag(0);h=health(0);h.update(trip=1,trip_state=7)
        h.update(dict.fromkeys(tool.EXTRA_HEALTH_KEYS,0))
        h.update(f_mask=8,f_enc_status=0x33,f_cur_ok=1,f_analog_ok=1,f_zero_ok=1,f_drv_ok=1,f_bus_mv=24000)
        text=tool.dashboard({0:d},{0:h},{0:[tool.observation(d)]},{0:100},{},{},{})
        self.assertIn('FROZEN CHECKS  ENCODER_TRANSPORT',text)
        self.assertIn('status=0x33',text)
        self.assertIn('bus=24.00V',text)

    def test_read_only_capture_and_exit(self):
        peers={i:Peer(i) for i in (0,1)};clock=Clock()
        with tempfile.TemporaryDirectory() as out, \
             patch.object(tool,'Client',side_effect=lambda host,port:peers[port-5005]), \
             patch.object(tool.time,'monotonic',clock.monotonic),patch.object(tool.time,'sleep',clock.sleep), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(tool.main(['--duration','.15','--out',out,'--plain']),0)
            files=list(Path(out).glob('*.csv'));self.assertEqual(len(files),1)
            with files[0].open() as f:rows=list(csv.DictReader(f))
            self.assertGreaterEqual(len(rows),4)
            self.assertIn('h_ms',rows[0]);self.assertEqual(rows[0]['d_rx_mdeg'],'110000')
            self.assertTrue(json.loads(next(Path(out).glob('*.json')).read_text())['read_only'])
        for p in peers.values():
            self.assertTrue(p.closed)
            self.assertNotIn('DISABLE',p.calls);self.assertNotIn('HEARTBEAT',p.calls)

    def test_startup_failure_closes_without_disable(self):
        peer=Peer(0)
        def request(op):peer.calls.append(op);raise RuntimeError('ERR syntax')
        peer.request=request
        with tempfile.TemporaryDirectory() as out,patch.object(tool,'Client',return_value=peer), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(tool.main(['--axis','0','--duration','.1','--out',out]),1)
        self.assertTrue(peer.closed);self.assertEqual(peer.calls,['CONFIG'])

if __name__=='__main__':unittest.main()
