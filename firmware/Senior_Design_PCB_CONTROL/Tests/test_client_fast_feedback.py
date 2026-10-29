import sys
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Tools'))
import motor_feedback as tool

def packet(session=7,seq=8):
    d=dict.fromkeys(tool.FIELDS,0)
    d.update(session=session,seq=seq,p0_mdeg=123456,p1_mdeg=78901,age0_us=1000,age1_us=2000)
    return 'M1 '+' '.join(f'{k}={v}' for k,v in d.items())

class FeedbackTests(unittest.TestCase):
    def test_reject_old_or_other_session(self):
        self.assertIsNone(tool.parse(packet(seq=6),7,8))
        self.assertIsNone(tool.parse(packet(session=3),7,8))
        self.assertEqual(tool.parse(packet(),7,8)['p0_mdeg'],123456)

    def test_age_bound_includes_host_cache_and_rtt(self):
        frame=tool.parse(packet(),7,8);frame.update(received_monotonic=10,rtt_ms=2)
        d=tool.aged(frame,10.01,50)
        self.assertAlmostEqual(d['age1_bound_ms'],14)
        self.assertAlmostEqual(d['p0_deg'],123.456)
        with self.assertRaises(TimeoutError):tool.aged(frame,10.1,50)

    def test_unavailable_sample_never_fresh(self):
        d=tool.parse(packet(),7,8);d.update(age0_us=0xFFFFFFFF,received_monotonic=10,rtt_ms=1)
        with self.assertRaises(TimeoutError):tool.aged(d,10,50)

    def test_old_firmware_and_malformed_fail(self):
        with self.assertRaises(RuntimeError):tool.parse('ERR syntax',7,8)
        with self.assertRaises(RuntimeError):tool.parse('M1 supported=0',7,8)
        with self.assertRaises(ValueError):tool.parse('M1 session=7 seq=8',7,8)

    def test_cache_copy_and_rate_validation(self):
        r=tool.MotorFeedback(rate_hz=200)
        with self.assertRaises(TimeoutError):r.latest()
        with self.assertRaises(ValueError):tool.MotorFeedback(rate_hz=float('nan'))
        with self.assertRaises(ValueError):r.latest(max_age_ms=-1)

    def test_background_keeps_matching_pair_only_and_never_controls_motor(self):
        reader=tool.MotorFeedback()
        class Sock:
            def __init__(self):self.sent=[];self.receives=0
            def __enter__(self):return self
            def __exit__(self,*a):pass
            def connect(self,address):pass
            def settimeout(self,t):pass
            def send(self,p):self.sent.append(p.decode())
            def recv(self,n):
                self.receives+=1
                if self.receives==1:return packet(reader.session,reader.sequence-1).encode()
                reader.stop.set()
                return packet(reader.session,reader.sequence).encode()
        sock=Sock()
        with patch.object(tool.socket,'socket',return_value=sock):
            reader.start();reader.thread.join(timeout=1);reader.close()
        self.assertFalse(reader.thread.is_alive())
        self.assertEqual(reader.frames,1)
        self.assertEqual(reader.latest()['seq'],reader.sequence)
        self.assertEqual(len(sock.sent),1)
        self.assertTrue(sock.sent[0].endswith(' MOTION'))

if __name__=='__main__':unittest.main()
