import unittest
from atis_runways import parse_atis_runways, runway_confirmed

ATIS = ('SFO ATIS INFO X 0256Z. 30012G24KT 10SM FEW003 16/12 A2978. '
        'SIMUL VISUAL APPROACH RWY 28L AND QUIET BRIDGE VISUAL RWY 28R. '
        'DEPG RWYS 1L, 1R. TWY F CLSD BTN TWY B AND, TWY L, '
        'TWY L CLSD BTN RY 28L AND, TWY F.')

class AtisRunwaysTests(unittest.TestCase):
    def test_sfo_operations(self):
        self.assertEqual(parse_atis_runways(ATIS),
                         ({'01L', '01R'}, {'28L', '28R'}))

    def test_parallel_is_not_confirmed(self):
        self.assertTrue(runway_confirmed('01L', {'01L'}))
        self.assertFalse(runway_confirmed('01R', {'01L'}))
        self.assertTrue(runway_confirmed('01R', {'01'}))

    def test_taxiway_reference_is_not_operational(self):
        self.assertEqual(parse_atis_runways('TWY L CLSD BTN RWY 28L AND TWY F'),
                         (set(), set()))

    def test_existing_departure_forms(self):
        for text in ('DEPARTING RUNWAYS 1L AND 1R', 'DEPARTURE RWY 01L/01R'):
            self.assertEqual(parse_atis_runways(text)[0], {'01L', '01R'})

if __name__ == '__main__':
    unittest.main()
