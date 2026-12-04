"""Nonblocking FUEL PRED GW/CG entry; never write a GW value into INIT ZFWCG.

Call step once per simulator callback. Every key is separated by a callback;
page, scratchpad, aircraft, load and FMS readbacks gate successful completion.
"""
import math
import re
import time


class FuelPredCG:
    def __init__(self, xp, simdata, clock=time.monotonic):
        self.xp, self.sim, self.clock = xp, simdata, clock
        self.deadline = clock()+45
        self.aircraft = xp.getNthAircraftModel(0)[1]
        data = simdata.read_from_sim()
        if not data or data.get('family') != 'toliss':
            raise ValueError('ToLiss applied weights unavailable.')
        self.cg = data.get('cg_percent')
        if not isinstance(self.cg,(int,float)) or not math.isfinite(self.cg) or not 0 < self.cg < 100:
            raise ValueError('Applied GW CG unavailable.')
        self.zfw, self.fuel = data['zfw_lbs'], data['fob_lbs']
        self.text = f'/{self.cg:.1f}'
        self.prefix, self.state, self.ticks = '', 'open', 0
        self.commands = {}
        names = ['FuelPred','KeySlash','KeyDecimal'] + ['Key'+c for c in set(self.text) if c.isdigit()]
        names += [f'LSK{row}{side}' for row in range(1,7) for side in ('L','R')]
        for name in names:
            command = xp.findCommand('AirbusFBW/MCDU1'+name)
            if command is None:
                raise ValueError('MCDU command unavailable: '+name)
            self.commands[name] = command
        if self.scratch():
            raise ValueError('Clear MCDU1 scratchpad before closeout; no existing text was changed.')

    def text_ref(self, name):
        ref = self.xp.findDataRef('AirbusFBW/MCDU1'+name)
        if ref is None:
            return None
        count = self.xp.getDatab(ref)
        if not isinstance(count,int) or not 0 <= count <= 2048:
            raise ValueError('Invalid MCDU text length.')
        buffer = [0]*count
        self.xp.getDatab(ref,buffer)
        return bytes(buffer).split(b'\0',1)[0].decode('ascii','replace')

    def scratch(self):
        strings = [self.text_ref('sp'+color) for color in ('w','a')]
        if all(s is None for s in strings):
            raise ValueError('MCDU scratchpad readback unavailable.')
        return ''.join(s.strip() for s in strings if s).strip()

    def fuel_page(self):
        return any('FUEL PRED' in (self.text_ref('title'+c) or '') for c in ('w','g','y','b','s'))

    def find_key(self):
        keys = set()
        for row in range(1,7):
            for color in ('w','g','y','b','s'):
                text = self.text_ref(f'label{row}{color}') or ''
                match = re.search(r'GW\s*/\s*CG',text)
                if match:
                    keys.add(f'LSK{row}'+('L' if match.start()<12 else 'R'))
        if len(keys) != 1:
            raise ValueError('FUEL PRED editable GW/CG field not identified; no entry sent.')
        return keys.pop()

    def step(self):
        self.ticks += 1
        if self.clock()>self.deadline or self.ticks>30:
            raise ValueError('FUEL PRED entry timed out; verify MCDU manually.')
        if self.xp.getNthAircraftModel(0)[1] != self.aircraft:
            raise ValueError('Aircraft changed during MCDU entry.')
        data = self.sim.read_from_sim()
        if not data or abs(data['zfw_lbs']-self.zfw)>2 or abs(data['fob_lbs']-self.fuel)>50:
            raise ValueError('Aircraft load/fuel changed during CG entry; retry closeout.')
        if abs(data['cg_percent']-self.cg)>.15:
            raise ValueError('Aircraft CG changed during MCDU entry; retry closeout.')
        if self.state == 'open':
            if self.scratch():
                raise ValueError('MCDU scratchpad changed; entry cancelled.')
            self.xp.commandOnce(self.commands['FuelPred'])
            self.state = 'page'
            return None
        if not self.fuel_page():
            raise ValueError('MCDU1 left FUEL PRED; entry cancelled. Verify scratchpad manually.')
        if self.state == 'page':
            self.key = self.find_key()
            self.state = 'type'
        if self.state == 'type':
            if self.scratch() != self.prefix:
                raise ValueError('MCDU scratchpad differs from expected entry; cancelled without clearing it.')
            if len(self.prefix)<len(self.text):
                char = self.text[len(self.prefix)]
                name = 'KeySlash' if char=='/' else 'KeyDecimal' if char=='.' else 'Key'+char
                self.xp.commandOnce(self.commands[name])
                self.prefix += char
            else:
                self.xp.commandOnce(self.commands[self.key])
                self.state = 'verify'
            return None
        if self.scratch():
            raise ValueError('FUEL PRED did not accept GW CG; verify MCDU error/scratchpad.')
        gw_cg = self.sim._read_num('AirbusFBW/FMSCGLocation')
        zfw_cg = self.sim._read_num('toliss_airbus/init/ZFWCG')
        zfw = self.sim._read_num('toliss_airbus/init/ZFW')
        fuel = self.sim._read_num('toliss_airbus/init/BlockFuel')
        if (gw_cg is None or not math.isfinite(gw_cg) or abs(gw_cg-round(self.cg,1))>.15
                or zfw_cg is None or not math.isfinite(zfw_cg) or not 0<zfw_cg<100
                or zfw is None or abs(zfw*self.sim.KG_TO_LB-self.zfw)>200+1e-6
                or fuel is None or abs(fuel*self.sim.KG_TO_LB-self.fuel)>200+1e-6):
            raise ValueError('MCDU GW CG / derived ZFW CG / weight readback not verified.')
        return {'gw_cg':gw_cg,'zfw_cg':zfw_cg,'zfw_lbs':self.zfw,'fuel_lbs':self.fuel}
