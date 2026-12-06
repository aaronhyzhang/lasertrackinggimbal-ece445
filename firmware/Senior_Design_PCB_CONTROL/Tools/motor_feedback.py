"""Compact, timestamped paired motor feedback. Read-only polling, default 200 Hz.
No motor commands, heartbeats, calibration or DISABLE. Vision code is untouched.
Python standard library only. Requires paired MOTION firmware.
"""
import argparse
import csv
from datetime import datetime, timezone
import math
from pathlib import Path
import secrets
import socket
import threading
import time

FIELDS = ['session','seq','us'] + [f'{key}{i}{suffix}' for i in (0,1)
          for key,suffix in [('p','_mdeg'),('v','_mrpm'),('sample','_us'),('age','_us'),
                             ('state',''),('fault',''),('zero','')]]


def parse(text, session, sequence):
    if text.startswith('ERR'):
        raise RuntimeError(text)
    if not text.startswith('M1 '):
        return None
    d = {k:int(v) for k,v in (item.split('=',1) for item in text.split()[1:])}
    if d.get('supported') == 0:
        raise RuntimeError('Requires dual-axis MOTION firmware')
    if d.get('session') != session or d.get('seq') != sequence:
        return None  # Delayed/duplicate response: never replace a newer sample.
    if any(k not in d for k in FIELDS):
        raise ValueError('Incomplete MOTION packet')
    return d


def aged(frame, now, max_age_ms=None):
    result = dict(frame)
    host_age = max(0, now-frame['received_monotonic'])
    result['cache_age_ms'] = host_age*1000
    for i in (0,1):
        # Includes full RTT as a conservative allowance for response transit.
        # This is not a synchronized one-way latency measurement.
        result[f'age{i}_bound_ms'] = frame[f'age{i}_us']/1000 + frame['rtt_ms'] + host_age*1000
        result[f'p{i}_deg'] = frame[f'p{i}_mdeg']/1000 if frame[f'p{i}_mdeg'] != -2147483648 else math.nan
        result[f'v{i}_rpm'] = frame[f'v{i}_mrpm']/1000 if frame[f'v{i}_mrpm'] != -2147483648 else math.nan
    if max_age_ms is not None and max(result['age0_bound_ms'],result['age1_bound_ms']) > max_age_ms:
        raise TimeoutError(f'Motor feedback exceeds {max_age_ms:g} ms age bound')
    return result


class MotorFeedback:
    """One background receiver overwrites one latest-frame slot; no FIFO backlog.
    Use start()/close() or a context manager. latest() never sends a packet.
    This class does not change any motor state when data is missing/stale.
    """
    def __init__(self, host='192.168.10.2', port=5005, rate_hz=200):
        if not math.isfinite(rate_hz) or not 1 <= rate_hz <= 500:
            raise ValueError('rate_hz must be 1..500')
        self.host,self.port,self.rate_hz = host,port,rate_hz
        self.session = secrets.randbelow(0xFFFFFFFF)+1
        self.sequence = 0
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.frame = None
        self.last_error = None
        self.frames = self.timeouts = 0
        self.thread = None
        self.started = None

    def start(self):
        if self.thread is not None:
            raise RuntimeError('Reader already started')
        self.started = time.monotonic()
        self.thread = threading.Thread(target=self._run,daemon=True,name='motor-feedback')
        self.thread.start()
        return self

    def __enter__(self):return self.start()
    def __exit__(self,*args):self.close()

    def close(self):
        self.stop.set()
        if self.thread is not None:self.thread.join(timeout=1)

    def latest(self, max_age_ms=50):
        if max_age_ms is not None and (not math.isfinite(max_age_ms) or max_age_ms <= 0):
            raise ValueError('max_age_ms must be positive and finite')
        with self.lock:
            frame = dict(self.frame) if self.frame else None
            error = self.last_error
        if frame is None:raise TimeoutError(f'No motor feedback yet: {error or "waiting"}')
        return aged(frame,time.monotonic(),max_age_ms)

    def _run(self):
        try:
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
                sock.connect((self.host,self.port))
                sock.settimeout(.02)
                next_send=time.monotonic()
                while not self.stop.is_set():
                    if self.stop.wait(max(0,next_send-time.monotonic())):break
                    self.sequence=(self.sequence+1)&0xFFFFFFFF
                    begin=time.monotonic()
                    try:
                        sock.send(f'G1 {self.session} {self.sequence} MOTION'.encode('ascii'))
                        deadline=begin+.02
                        while not self.stop.is_set():
                            remaining=deadline-time.monotonic()
                            if remaining<=0:raise TimeoutError('MOTION reply deadline')
                            sock.settimeout(remaining)
                            packet=sock.recv(1024).decode('ascii')
                            d=parse(packet,self.session,self.sequence)
                            if d is not None:
                                end=time.monotonic()
                                d.update(received_monotonic=end,rtt_ms=(end-begin)*1000)
                                with self.lock:
                                    self.frame=d;self.frames+=1;self.last_error=None
                                break
                    except (OSError,TimeoutError,RuntimeError,ValueError) as e:
                        with self.lock:self.timeouts+=1;self.last_error=str(e)
                    next_send=max(next_send+1/self.rate_hz,time.monotonic())
        except OSError as e:
            with self.lock:self.last_error=str(e)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host',default='192.168.10.2')
    p.add_argument('--port',type=int,default=5005)
    p.add_argument('--rate-hz',type=float,default=200)
    p.add_argument('--duration',type=float,default=30)
    p.add_argument('--out',type=Path,default=Path('logs/fast_feedback'))
    args=p.parse_args()
    if (not math.isfinite(args.duration) or args.duration<=0 or not math.isfinite(args.rate_hz)
            or not 1<=args.rate_hz<=500):p.error('duration positive; rate 1..500 Hz')
    args.out.mkdir(parents=True,exist_ok=True)
    path=args.out/('motion_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')+'.csv')
    cols=['host_s','rtt_ms','cache_age_ms','age0_bound_ms','age1_bound_ms']+FIELDS
    print(f'Read-only paired feedback requested at {args.rate_hz:g} Hz. CSV: {path}')
    print('Ctrl-C closes reader; vision/motor commands continue unchanged.')
    with path.open('w',newline='') as f,MotorFeedback(args.host,args.port,args.rate_hz) as reader:
        writer=csv.DictWriter(f,fieldnames=cols,extrasaction='ignore');writer.writeheader()
        start=time.monotonic();next_print=start;last_seq=None;max_rtt=0;max_age=0
        try:
            while time.monotonic()-start<args.duration:
                now=time.monotonic()
                try:
                    d=reader.latest(max_age_ms=None)
                    if d['seq']!=last_seq:
                        writer.writerow(dict(d,host_s=now-start));last_seq=d['seq']
                        max_rtt=max(max_rtt,d['rtt_ms']);max_age=max(max_age,d['age0_bound_ms'],d['age1_bound_ms'])
                    if now>=next_print:
                        fresh=max(d['age0_bound_ms'],d['age1_bound_ms'])<50
                        print(f"{'FRESH' if fresh else 'STALE'} tilt={d['p0_deg']:.3f} pan={d['p1_deg']:.3f} deg "
                              f"sample age={d['age0_us']/1000:.2f}/{d['age1_us']/1000:.2f}ms "
                              f"RTT={d['rtt_ms']:.2f}ms actual={reader.frames/max(.001,now-start):.1f}Hz "
                              f"faults={d['fault0']}/{d['fault1']} zero={d['zero0']}/{d['zero1']} "
                              f"errors={reader.timeouts}",flush=True)
                        f.flush();next_print=now+1
                except TimeoutError as e:
                    if now>=next_print:print(str(e),flush=True);next_print=now+1
                time.sleep(min(.001,.5/args.rate_hz))
        except KeyboardInterrupt:pass
        elapsed=time.monotonic()-start
        print(f'Received {reader.frames} pairs / {elapsed:.2f}s = {reader.frames/max(.001,elapsed):.1f}Hz; '
              f'max RTT {max_rtt:.2f}ms; max observed age bound {max_age:.2f}ms; errors {reader.timeouts}')
    print(f'Log: {path}')


if __name__=='__main__':main()
