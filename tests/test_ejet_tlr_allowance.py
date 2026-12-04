import unittest
from calm_wind_tlr import atow_delta_lbs
class EjetAllowance(unittest.TestCase):
 def test_ejet_uses_requested_weight(self):
  for code in ['E170','E175','E75L','E75S','E70L']:
   self.assertEqual(atow_delta_lbs(85000,code),0)
 def test_other_aircraft_unchanged(self):
  self.assertEqual(atow_delta_lbs(85000),1000)
  self.assertEqual(atow_delta_lbs(200000,'A321'),2000)
  self.assertEqual(atow_delta_lbs(400000,'A333'),3000)
