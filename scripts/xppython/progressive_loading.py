"""Concurrent simulator loading presets, not certified service rates.

Pure planning only; the plugin applies each step on its simulator callback.
Existing onboard loads are the start point. No implicit empty/reset operation.
"""
import math


class LoadingPlan:
    def __init__(self,start,target):
        self.start,self.target = dict(start),dict(target)
        for state in (self.start,self.target):
            for key in ('pax','forward','aft','fuel'):
                value = state[key]
                if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:
                    raise ValueError('Invalid loading target or starting mass/count.')
                state[key] = int(round(value))
        self.pax_time = abs(self.target['pax']-self.start['pax'])/15*60
        self.cargo_time = (abs(self.target['forward']-self.start['forward'])+
                           abs(self.target['aft']-self.start['aft']))/800*60
        self.fuel_time = abs(self.target['fuel']-self.start['fuel'])/3000*60
        self.duration = max(self.pax_time,self.cargo_time,self.fuel_time)
        self.elapsed = 0.0

    def step(self,seconds):
        if not isinstance(seconds,(int,float)) or not math.isfinite(seconds) or seconds<0:
            raise ValueError('Invalid loading time interval.')
        # Do not jump through minutes of loading after a pause/stall.
        self.elapsed = min(self.duration,self.elapsed+min(seconds,5.0))
        state = {}
        for key,duration in (('pax',self.pax_time),('forward',self.cargo_time),
                             ('aft',self.cargo_time),('fuel',self.fuel_time)):
            fraction = min(1,self.elapsed/duration) if duration else 1
            difference = self.target[key]-self.start[key]
            change = abs(difference)*fraction
            change = math.floor(change+1e-8) if key=='pax' else round(change)
            state[key] = self.start[key]+(change if difference>=0 else -change)
        state['done'] = self.elapsed>=self.duration
        state['percent'] = int(100*self.elapsed/self.duration) if self.duration else 100
        state['remaining'] = math.ceil(self.duration-self.elapsed)
        return state
