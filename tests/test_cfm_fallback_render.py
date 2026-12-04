import unittest
from unittest.mock import patch
from tests.test_tps_requested_fixes import RequestedTpsFixTests
from thrust_fallback import get_tps_thrust

class CfmFallbackRender(unittest.TestCase):
    def test_substitute_values_are_starred_and_table_is_named(self):
        def missing_variant(icao,engine,*args,**options):
            return get_tps_thrust(icao,'CFM56-5B9',*args,**options)
        with patch('write_tps_section.get_tps_thrust',side_effect=missing_variant):
            text,_=RequestedTpsFixTests().render(flex='38')
        self.assertIn('* N1 APPROX: SUBSTITUTE CFM56-5B3 TABLE',text)
        self.assertRegex(text,r'\d{2}\.\d\*')

if __name__=='__main__':unittest.main()
