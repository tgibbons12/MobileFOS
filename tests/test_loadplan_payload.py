"""Mass conservation and stable planned/actual CCI loading."""
import unittest
from loadplan_payload import cargo_split, build_load_packet


class PayloadTests(unittest.TestCase):
    def test_bins_conserve_exact_weight(self):
        for cargo in (0,1,99,2772,6090,6200,100000):
            for flight in range(30):
                bins = cargo_split(cargo,str(flight))
                self.assertEqual(bins['forward_lbs']+bins['aft_lbs'],cargo)
                self.assertEqual(bins['cargo_lbs'],cargo)
                self.assertGreaterEqual(bins['forward_lbs'],0)
                self.assertGreaterEqual(bins['aft_lbs'],0)

    def test_planned_does_not_change_when_actual_varies(self):
        packet = build_load_packet('A321:1746:KLAX:KATL:2026-10-15',6090,187,220,152567)
        self.assertEqual(packet,build_load_packet('A321:1746:KLAX:KATL:2026-10-15',6090,187,220,152567))
        planned,actual = packet['planned'],packet['actual']
        self.assertEqual(planned['cargo_lbs'],6090)
        self.assertEqual(planned['zfw_lbs'],152567)
        self.assertEqual(actual['cargo_lbs'],actual['forward_lbs']+actual['aft_lbs'])
        self.assertEqual(actual['expected_zfw_lbs'],152567+(actual['pax_count']-187)*220+actual['cargo_lbs']-6090)

    def test_invalid_cargo(self):
        for value in (None,'bad',float('nan'),-1):
            with self.assertRaises(ValueError):
                cargo_split(value,'test')


if __name__ == '__main__':
    unittest.main()
