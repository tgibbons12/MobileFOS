"""One intersection reached by several taxiways must resolve, not read as ambiguous.

KMIA 08R has two taxiways, L2 and M2, that enter the same point at the same
9,189.6 ft TORA. CCI groups them as 08RX precisely because they are
interchangeable. Counting the (group, taxiway) pairs instead of the groups made
a correct paste for that intersection look like two candidates, so it was
rejected as ambiguous — and on production, where the binding is absent
entirely, the pasted result silently replaced the FULL-LENGTH 08R row.
"""
import unittest
import xml.etree.ElementTree as ET

import dispatch_tps_override as override
from write_tps_section import (calculator_intersection, get_intersection_groups,
                               load_full_runway_index, load_runway_index)

PASTE = """TAKEOFF PERFORMANCE
N804YK B737-8K5(WL) CFM56-7B26

RUNWAY AND WEATHER:
   APT    KMIA/MIA     WIND     110/09
   RWY   08R/-1316     HW/XW      8/ 4
   TORA       9190     OAT          27
   HDG          92     QNH       30.08
   ELEV          9     RWY COND    DRY

INPUTS:
   WEIGHT    147.9     FLAPS         1
   THRUST      TO2     BLEEDS     AUTO
   FLEX/ATM   AUTO     A/ICE      AUTO

OUTPUTS:
   FLAPS         1     V1          148
   THRUST    D-TO2     VR          148
   SEL TEMP     38     V2          154

   RWY LIM   160.1     BLEEDS       ON
   LIM CODE  CLIMB     A/ICE       OFF

   STOP MARGN 1042     VREF40      143

MESSAGES:
NONE
"""


def _row(rwy, mtow, v1):
    return dict(rwy=rwy, flap='5', flap_fmt='05', apu_status='ON', v1=v1, vr=v1,
                v2=v1 + 6, mtow=mtow, thr_display='TO', at_display='MAX-WT',
                v215_display='', ext_display='', vfs_display='', thrust_mode='TO',
                thrust_rating_k=None, bump=False, bump_gain_lbs=0,
                effective_limit_lb=0, effective_limit_code='', wind_adjm=False,
                rwy_message='')


class SharedGroupIntersectionTest(unittest.TestCase):
    def setUp(self):
        self.index = load_runway_index()
        self.full = load_full_runway_index()['KMIA']['08R']['tora_ft']
        self.scenario = override.parse(PASTE)

    def test_paste_carries_a_numeric_shift_not_a_taxiway(self):
        """SimBrief writes the displacement into RWY, as "08R/-1316"."""
        self.assertEqual(self.scenario['runway'], '08R')
        self.assertIsNone(self.scenario.get('taxiway'))
        self.assertEqual(self.scenario.get('runway_shift'), '-1316')
        self.assertEqual(self.scenario['tora_ft'], 9190)

    def test_l2_and_m2_share_one_group(self):
        groups = get_intersection_groups('KMIA', '08R', self.full, 0, self.index)
        shared = [g for g in groups if set(g['taxiways']) == {'L2', 'M2'}]
        self.assertEqual(len(shared), 1, 'L2 and M2 are one intersection')
        self.assertEqual(shared[0]['id'], '08RX')

    def test_resolves_without_a_named_taxiway(self):
        self.assertEqual(
            calculator_intersection(self.scenario, self.full, self.index)[0], '08RX')

    def test_named_taxiway_is_preserved(self):
        for taxiway in ('L2', 'M2'):
            scenario = dict(self.scenario, taxiway=taxiway)
            self.assertEqual(
                calculator_intersection(scenario, self.full, self.index),
                ('08RX', taxiway))

    def test_two_different_groups_stay_ambiguous(self):
        """L3 (08RY) and M3 (08RZ) share a TORA but not a point."""
        scenario = dict(self.scenario, tora_ft=8422)
        with self.assertRaises(override.OverrideError):
            calculator_intersection(scenario, self.full, self.index)

    def test_taxiway_outside_every_group_is_refused(self):
        """JJ is indexed at 6,374 ft but belongs to no TPS group."""
        scenario = dict(self.scenario, tora_ft=6375)
        with self.assertRaises(override.OverrideError):
            calculator_intersection(scenario, self.full, self.index)

    def test_full_length_paste_resolves_to_no_intersection(self):
        scenario = dict(self.scenario, tora_ft=round(self.full))
        scenario.pop('runway_shift')
        self.assertIsNone(calculator_intersection(scenario, self.full, self.index))


class FullLengthRowIsPreservedTest(unittest.TestCase):
    """The plan's full-length row must survive an intersection scenario."""

    def setUp(self):
        self.scenario = override.parse(PASTE)
        self.root = ET.fromstring(
            '<OFP><origin><icao_code>KMIA</icao_code></origin>'
            '<aircraft><reg>N804YK</reg></aircraft></OFP>')
        self.rows = [_row('08R', '175.3T', 140), _row('08RX', '168.0T', 138),
                     _row('26L', '170.1T', 141)]

    def _apply(self, intersection):
        return override.replace_runway(list(self.rows), self.scenario, self.root,
                                       airbus=False, thrust_column='THR',
                                       intersection=intersection)

    def test_intersection_scenario_leaves_full_length_alone(self):
        rows = {row['rwy']: row for row in self._apply(('08RX', 'L2'))}
        self.assertEqual(rows['08R']['mtow'], '175.3T', 'full length keeps the plan')
        self.assertEqual(rows['08R']['v1'], 140)
        self.assertIsNone(rows['08R'].get('dispatch_override'))
        self.assertEqual(rows['08RX']['v1'], 148, 'the paste lands on the intersection')
        self.assertEqual(rows['08RX']['dispatch_intersection'], 'L2')
        self.assertEqual(rows['26L']['mtow'], '170.1T', 'other runways untouched')

    def test_unresolved_intersection_would_overwrite_full_length(self):
        """The old behaviour, kept as the thing this change prevents."""
        rows = {row['rwy']: row for row in self._apply(None)}
        self.assertEqual(rows['08R']['v1'], 148)
        self.assertIsNotNone(rows['08R'].get('dispatch_override'))


class MultipleResultsTest(unittest.TestCase):
    """Up to five results in one paste, each applied to its own row."""

    def setUp(self):
        self.root = ET.fromstring(
            '<OFP><origin><icao_code>KMIA</icao_code></origin>'
            '<aircraft><reg>N804YK</reg></aircraft></OFP>')

    def _at(self, tora, shift):
        return PASTE.replace('08R/-1316', f'08R/{shift}').replace('TORA       9190',
                                                                  f'TORA       {tora}')

    def test_each_result_is_parsed_in_order(self):
        both = self._at(9190, -1316) + '\n' + self._at(8422, -2084)
        got = override.parse_many(both)
        self.assertEqual([s['tora_ft'] for s in got], [9190, 8422])

    def test_single_result_is_unchanged(self):
        self.assertEqual(len(override.parse_many(PASTE)), 1)

    def test_empty_paste_yields_nothing(self):
        self.assertEqual(override.parse_many('   '), [])

    def test_five_is_allowed_and_six_is_refused(self):
        self.assertEqual(len(override.parse_many('\n'.join([PASTE] * 5))), 5)
        with self.assertRaises(override.OverrideError):
            override.parse_many('\n'.join([PASTE] * 6))

    def test_each_result_lands_on_its_own_row(self):
        """The whole point: several runways updated, none overwriting another."""
        rows = [_row('08R', '175.3T', 140), _row('08RX', '168.0T', 138),
                _row('26L', '170.1T', 141)]
        first, second = override.parse_many(self._at(9190, -1316) + '\n' + PASTE)
        second['runway'] = '26L'
        out = override.replace_runway(list(rows), first, self.root, airbus=False,
                                      thrust_column='THR', intersection=('08RX', 'L2'))
        out = override.replace_runway(out, second, self.root, airbus=False,
                                      thrust_column='THR', intersection=None)
        applied = {r['rwy']: r for r in out}
        self.assertEqual(applied['08R']['mtow'], '175.3T', 'full length still untouched')
        self.assertEqual(applied['08RX']['v1'], 148)
        self.assertEqual(applied['26L']['v1'], 148)
        self.assertIsNotNone(applied['08RX'].get('dispatch_override'))
        self.assertIsNotNone(applied['26L'].get('dispatch_override'))
        self.assertIsNone(applied['08R'].get('dispatch_override'))


class PacketLinkTest(unittest.TestCase):
    """Every pasted result must be traceable to a row in the DECS packet.

    The check compared the whole list of pasted scenarios against one row's
    single scenario, so once a paste carried any results the comparison could
    never match and the release was refused with "The overridden TPS could not
    be linked to this release's packet."
    """

    def setUp(self):
        from takeoff_payload import json_value
        self.json_value = json_value
        self.scenarios = override.parse_many(
            PASTE + '\n' + PASTE.replace('08R/-1316', '08R/-2776')
                                 .replace('TORA       9190', 'TORA       7730'))

    def _linked(self, rows):
        return [(row.get('tps_values') or {}).get('dispatch_override') for row in rows]

    def test_scenario_survives_the_packet_conversion_exactly(self):
        """Membership only works if the conversion is value-identical."""
        for scenario in self.scenarios:
            self.assertEqual(self.json_value(scenario), scenario)

    def test_all_results_linked_passes(self):
        rows = [{'tps_values': self.json_value({'dispatch_override': s})}
                for s in self.scenarios] + [{'tps_values': {}}]
        linked = self._linked(rows)
        self.assertTrue(all(s in linked for s in self.scenarios))

    def test_a_missing_result_is_still_caught(self):
        rows = [{'tps_values': self.json_value({'dispatch_override': self.scenarios[0]})}]
        linked = self._linked(rows)
        self.assertFalse(all(s in linked for s in self.scenarios))

    def test_comparing_the_list_to_a_row_never_matches(self):
        """The old form, kept so the regression cannot return silently."""
        rows = [{'tps_values': self.json_value({'dispatch_override': s})}
                for s in self.scenarios]
        self.assertFalse(any(entry == self.scenarios for entry in self._linked(rows)))


if __name__ == '__main__':
    unittest.main()
