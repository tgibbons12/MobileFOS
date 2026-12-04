"""Read-only checks against the saved master and a temporary XLSX fixture."""
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from schedule_source import schedule_rows, MASTER_SCHEDULE_PATH
from pairing_engine import load_legs
from network_search import search_network

class Airports:
    def known(self, code): return True
    def off(self, code): return {'PHX': -7, 'SJC': -8}[code]

class WorkbookTests(unittest.TestCase):
    def fixture(self, path, arrival):
        values = ['Domestic','E175','E7W','3504','3505','PHX','SJC','SJC','PHX',
                  '1546',arrival,'0208','1824','2019','0155','EMY']
        cells = ''.join(f'<c r="{chr(65+i)}2" t="inlineStr"><is><t>{v}</t></is></c>' for i,v in enumerate(values))
        with ZipFile(path, 'w', ZIP_DEFLATED) as z:
            z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
            z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
            z.writestr('xl/workbook.xml','<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Smart Routes" sheetId="1" r:id="rId1"/></sheets></workbook>')
            z.writestr('xl/_rels/workbook.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
            z.writestr('xl/worksheets/sheet1.xml',f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="2">{cells}</row></sheetData></worksheet>')

    def test_workbook_turn_and_refresh(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'master.xlsx'; self.fixture(path,'1754')
            out, back = load_legs(path, Airports(), {'E175'}, 'EMY')
            self.assertAlmostEqual(back['dep']-out['arr'],.5)
            self.assertAlmostEqual((back['arr']-7)%24,20+19/60)
            rows=search_network({'flight':'3504'},path)['results']
            self.assertEqual(rows[0]['arrival'],'1754')
            self.fixture(path,'1755')
            self.assertEqual(schedule_rows(path)[0][10],'1755')

    def test_one_canonical_workbook_for_network_and_pairing_engine(self):
        import network_search, pairing_engine
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(Path(MASTER_SCHEDULE_PATH),root / 'NAC SMART ROUTES.xlsx')
        self.assertEqual(network_search.MASTER_SCHEDULE_PATH,pairing_engine.MASTER_SCHEDULE_PATH)
        self.assertFalse((root / 'data' / 'NAC SMART ROUTES.xlsx').exists())

    def test_actual_master_matches_network(self):
        row=next(r for r in schedule_rows() if r[3]=='3504' and r[5]=='PHX')
        rows=search_network({'flight':'3504','operator':'EMY'})['results']
        self.assertEqual(rows[0]['departure'],row[9])
        self.assertEqual(rows[0]['arrival'],row[10])

if __name__ == '__main__': unittest.main()
