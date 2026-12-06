import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'Tools'))
import remote_arm


class Peer:
    def __init__(self, axis, supported=True, zero=1):
        self.axis=axis;self.ops=[];self.supported=supported;self.zero=zero;self.armed=False;self.closed=False
    def request(self, op, value=None):
        self.ops.append((op,value))
        if op=='STATUS':
            return dict(axis=self.axis,source=1,enabled=1,state=7 if self.armed else 5,
                        fault=0,calibrated=1,zero=self.zero,position_mdeg=170000,target_mdeg=170000)
        if op=='CONFIG':return dict(dual=1,remote_arm=int(self.supported),min_mdeg=2000,max_mdeg=337000)
        if op=='ARM':self.armed=True
        return 'OK'
    def close(self):self.closed=True


class Tests(unittest.TestCase):
    def test_targets_precede_arm_on_same_clients(self):
        peers=[Peer(0),Peer(1)]
        with contextlib.redirect_stdout(io.StringIO()):remote_arm.arm_targets(peers,[170,180])
        for peer,target in zip(peers,[170000,180000]):
            self.assertEqual(peer.ops[-2:],[('POSITION',target),('ARM',None)])

    def test_old_firmware_and_missing_zero_rejected_before_motion(self):
        for peers in ([Peer(0,supported=False),Peer(1)],[Peer(0),Peer(1,zero=0)]):
            with self.assertRaises(RuntimeError):remote_arm.preflight(peers,[170,170])
            self.assertFalse(any(op in ('POSITION','ARM') for peer in peers for op,_ in peer.ops))

    def test_cli_waits_for_enter_and_disables_on_completion(self):
        peers=[Peer(0),Peer(1)]
        def enter(_):
            self.assertFalse(any(op in ('POSITION','ARM') for peer in peers for op,_ in peer.ops))
            return ''
        with patch.object(remote_arm,'Client',side_effect=peers),patch('builtins.input',side_effect=enter),contextlib.redirect_stdout(io.StringIO()):
            remote_arm.main(['--tilt-position','170','--pan-position','170','--duration','.01'])
        for peer in peers:
            self.assertEqual(peer.ops[-1][0],'DISABLE');self.assertTrue(peer.closed)

    def test_cancel_before_enter_never_arms_or_stops_other_clients(self):
        peers=[Peer(0),Peer(1)]
        with patch.object(remote_arm,'Client',side_effect=peers),patch('builtins.input',side_effect=KeyboardInterrupt),contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(KeyboardInterrupt):
                remote_arm.main(['--tilt-position','170','--pan-position','170'])
        self.assertTrue(all(peer.closed for peer in peers))
        self.assertFalse(any(op in ('POSITION','ARM','DISABLE') for peer in peers for op,_ in peer.ops))


if __name__=='__main__':unittest.main()
