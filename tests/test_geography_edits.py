"""Regression checks for location editing and deletion (no Streamlit or solver required)."""
import unittest
import pandas as pd
from core.generator import generate
from core.geography import city_matches, country_profile
from core.location_edits import add_or_correct_dc, add_or_correct_region
from core.data_loader import validate
from ui_edit import apply_edits
from ui_style import money

class GeographyTests(unittest.TestCase):
    def setUp(self):
        self.data = generate(7, 'small', region='europe')
        self.ath = city_matches('GR', 'Athens')[0]

    def test_greece_profile(self):
        d = generate(7, 'small', profile=country_profile('GR'))
        self.assertEqual(validate(d), [])
        self.assertEqual(set(d['datacenters'].zone), {'GR'})
        self.assertAlmostEqual(self.ath['lat'], 37.984, places=2)
        self.assertAlmostEqual(self.ath['lon'], 23.728, places=2)

    def test_correct_manual_site(self):
        d = self.data
        row = d['datacenters'].iloc[0].to_dict()
        row.update(dc_id='GR', city='Athens', lat=42.457, lon=4., zone='GR')
        d['datacenters'] = pd.concat([d['datacenters'], pd.DataFrame([row])], ignore_index=True)
        new = add_or_correct_dc(d, self.ath, 'PAR', 'GR')
        self.assertEqual(validate(new), [])
        self.assertTrue(new['servers'].dc_id.eq('GR').any())
        self.assertEqual(new['links'].dc_id.eq('GR').sum(), len(d['regions']))
        self.assertAlmostEqual(new['datacenters'].set_index('dc_id').loc['GR','lon'], self.ath['lon'])

    def test_add_and_delete(self):
        d = add_or_correct_dc(self.data, self.ath, 'PAR')
        s = d['datacenters'].dc_id.iloc[-1]
        d = add_or_correct_region(d, self.ath, d['regions'].region_id.iloc[0])
        r = d['regions'].region_id.iloc[-1]
        ed = {t: d[t].assign(**{'Delete?': d[t][key].eq(v)}) for t,key,v in
              [('datacenters','dc_id',s), ('regions','region_id',r)]}
        new, errors = apply_edits(d, ed)
        self.assertEqual(errors, [])
        self.assertFalse(new['servers'].dc_id.eq(s).any())
        self.assertFalse(new['links'].dc_id.eq(s).any())
        self.assertFalse(new['links'].region_id.eq(r).any())
        self.assertFalse(new['demand'].region_id.eq(r).any())
        self.assertEqual(len(new['datacenters']), len(self.data['datacenters']))

    def test_currency_no_conversion(self):
        self.assertEqual(money(342.26, self.data), '342.26 CU')
        self.data['meta']['currency'] = 'EUR'
        self.assertEqual(money(342.26, self.data), '342.26 EUR')

    def test_invalid_coordinate(self):
        self.data['datacenters'].loc[0,'lat'] = 92
        self.assertTrue(any('latitude' in e for e in validate(self.data)))

if __name__ == '__main__':
    unittest.main()
