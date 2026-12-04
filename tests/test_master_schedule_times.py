"""Master-clock regression tests; never search or generate pairings."""
import csv
import math
import tempfile
import unittest
import pairing_engine as engine

class Airports:
    def known(self, code): return code in ('PHX', 'SJC')
    def off(self, code): return {'PHX': -7, 'SJC': -8}[code]

class MasterScheduleTests(unittest.TestCase):
    def load(self, arrival='1754', outbound=None):
        row = ['Domestic','E175','E7W','3504','3505','PHX','SJC','SJC','PHX',
               '1546',arrival,'0208','1824','2019','0155','EMY']
        if outbound is not None:
            row[9:12] = outbound
        with tempfile.NamedTemporaryFile(mode='w', suffix='.csv') as f:
            writer = csv.writer(f); writer.writerow(['header']*16); writer.writerow(row); f.flush()
            return engine.load_legs_csv(f.name, Airports(), {'E175'}, 'EMY')

    def test_published_clocks_and_turn(self):
        outbound, inbound = self.load()
        self.assertAlmostEqual((outbound['arr']-8)%24,17+54/60)
        self.assertAlmostEqual((inbound['dep']-8)%24,18+24/60)
        self.assertAlmostEqual((inbound['dep']-outbound['arr'])%24,0.5)
        self.assertAlmostEqual(outbound['blk'],2+8/60)
        self.assertAlmostEqual(inbound['blk'],1+55/60)

    def test_next_day_keeps_published_arrival(self):
        leg = self.load()[0]
        self.assertAlmostEqual(engine.arrival_at_departure(leg,leg['dep']+24),leg['arr']+24)
        self.assertEqual(engine.published_arrival_utc(23,1,0),25)

    def test_unscheduled_direction_does_not_block_scheduled_return(self):
        legs = self.load(outbound=['', '', ''])
        self.assertEqual([leg['f'] for leg in legs], ['3505'])

    def test_partial_schedule_still_rejected(self):
        with self.assertRaisesRegex(ValueError, 'saved schedule values'):
            self.load(outbound=['1546', '1754', ''])

    def test_actual_737_recovery_network_skips_empty_planning_rows(self):
        legs, _ = engine.get_route_data(fleet='737/D,737/I', opr='NAC')
        self.assertTrue(legs)
        self.assertFalse(any(leg['f'] == '914' and leg['o'] == 'MIA' for leg in legs))

    def test_missing_arrival_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'published departure/arrival'):
            self.load('')

if __name__ == '__main__': unittest.main()
