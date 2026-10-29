"""Deterministic random waypoints joined by bounded quintic position curves.

Each segment starts/ends at rest with zero acceleration. Velocity/acceleration
are analytic reference bounds, not claims about the physical motor response.
"""
import math
import random

MAX_SLOPE=1.875
MAX_CURVATURE=10/math.sqrt(3)

class RandomAxis:
    def __init__(self, centre, amplitude, duration, max_rpm, accel_rpm_s, seed, suite=False):
        self.segments=[];rng=random.Random(seed);position=centre
        stages=[('random_slow',1/6,.15),('random_medium',.5,.5),('random_fast',1,1)] if suite else [('random',1,1)]
        for stage,(name,vs,acs) in enumerate(stages):
            begin=duration*stage/len(stages);end=duration*(stage+1)/len(stages);t=begin
            speed=max_rpm*6*vs;accel=accel_rpm_s*6*acs
            while t<end-1e-9:
                target=rng.uniform(centre-amplitude,centre+amplitude)
                # Vary speed and acceleration demands as well as target positions.
                v=speed*rng.uniform(.4,1);a=accel*rng.uniform(.4,1)
                distance=abs(target-position)
                travel=max(.25,MAX_SLOPE*distance/v,math.sqrt(MAX_CURVATURE*distance/a))
                remaining=end-t
                if travel>remaining:
                    travel=remaining
                    allowed=min(v*travel/MAX_SLOPE,a*travel*travel/MAX_CURVATURE)*.999
                    target=position+math.copysign(min(distance,allowed),target-position)
                self.segments.append(dict(start=t,end=t+travel,initial=position,target=target,stage=name,
                    max_rpm=max_rpm*vs,accel_rpm_s=accel_rpm_s*acs))
                t+=travel;position=target
        self.duration=duration

    def sample(self,t):
        t=max(0,min(t,self.duration))
        seg=self.segments[-1]
        for candidate in self.segments:
            if t<candidate['end']:
                seg=candidate;break
        length=seg['end']-seg['start'];u=max(0,min(1,(t-seg['start'])/length))
        d=seg['target']-seg['initial']
        f=u*u*u*(10+u*(-15+6*u))
        slope=30*u*u*(1-u)*(1-u)
        curvature=60*u*(1-u)*(1-2*u)
        return seg['initial']+d*f,d*slope/length,d*curvature/(length*length),seg['stage']

    def report(self):
        result=[]
        for s in self.segments:
            length=s['end']-s['start'];distance=abs(s['target']-s['initial'])
            result.append({**s,'peak_reference_rpm':MAX_SLOPE*distance/length/6,
                'peak_reference_accel_rpm_s':MAX_CURVATURE*distance/(length*length)/6})
        return result
