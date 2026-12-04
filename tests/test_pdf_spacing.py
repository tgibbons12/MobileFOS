"""Release spacing preserves data and prevents blank edges/orphaned table heads."""
import os
import sys
import tempfile
import unittest
import io
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pypdf import PdfReader
from pdf_text_layout import prepare_pdf_lines, minimum_block_lines
from release_engine import MASTERLOG, load_format


class PdfSpacingTests(unittest.TestCase):
    def test_trim_page_edges_preserves_fixed_columns_and_internal_gaps(self):
        source=['','[TPS_START]','  HEADER   ','','  199.0  200.0  ','','','[PAGEBREAK]','','[PAGEBREAK]','','  NEXT  ','']
        self.assertEqual(prepare_pdf_lines(source),['  HEADER   ','','  199.0  200.0  ','[PAGEBREAK]','  NEXT  '])

    def test_trailing_metadata_does_not_create_a_blank_page(self):
        self.assertEqual(prepare_pdf_lines(['DATA','[PAGEBREAK]','[WATERMARK_END]']),['DATA','[WATERMARK_END]'])

    def test_fixed_headings_stay_with_values(self):
        for line in ['STA PRES ALT FLT/DTE','TEMP PTOW ATOW ZFW','TOW CG STAB']:
            self.assertEqual(minimum_block_lines(line),2)
        self.assertEqual(minimum_block_lines('RWY CONF APU N1 V1 VR V2 AT MTOW'),3)

    def test_exporters_have_no_blank_first_or_last_pages(self):
        with tempfile.TemporaryDirectory() as directory:
            for kind in ['flightkeys','fos','jetplan']:
                generator=MASTERLOG if kind=='flightkeys' else load_format(kind)
                generator.ask_font_selection=lambda:'1'
                path=Path(directory)/(kind+'.pdf')
                generator.save_as_pdf(str(path),'\n[PAGEBREAK]\n[TPS_START]\n  FIRST  123\n\n[PAGEBREAK]\n\n[PAGEBREAK]\n  SECOND  456\n\n[PAGEBREAK]\n')
                pages=PdfReader(path).pages
                self.assertEqual(len(pages),2,kind)
                self.assertIn('FIRST  123',pages[0].extract_text())
                self.assertIn('SECOND  456',pages[1].extract_text())
                self.assertNotIn('[TPS_START]', ''.join(p.extract_text() for p in pages))

    def test_column_header_not_orphaned_by_automatic_pagination(self):
        with tempfile.TemporaryDirectory() as directory:
            for kind in ['flightkeys','fos','jetplan']:
                generator=MASTERLOG if kind=='flightkeys' else load_format(kind)
                generator.ask_font_selection=lambda:'1'
                path=Path(directory)/(kind+'.pdf')
                filler=65 if kind=='flightkeys' else 61
                text='\n'.join(['FILLER']*filler+['RWY CONF APU N1 V1 VR V2 AT MTOW','--------------------------------','25R 02 OFF 99.3 150 155 156 MAX 205.0S'])
                generator.save_as_pdf(str(path),text)
                pages=[p.extract_text() or '' for p in PdfReader(path).pages]
                table=next(p for p in pages if 'RWY CONF' in p)
                self.assertIn('25R 02 OFF',table,kind)

    def test_map_page_finishes_before_portrait_tps(self):
        from PIL import Image
        data = io.BytesIO()
        Image.new('RGB', (1400, 700), 'white').save(data, format='PNG')
        response = SimpleNamespace(content=data.getvalue(), raise_for_status=lambda: None)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'map-tps.pdf'
            content = ('RELEASE\n[PAGEBREAK]\nRoute map\n[IMAGE:https://example.invalid/map.png]\n\n'
                       'Vertical profile\n[IMAGE:https://example.invalid/profile.png]\n\n'
                       '[PAGEBREAK]\n[TPS_START]\nSTA PRES ALT FLT/DTE\nPHL -419 3200/29\n')
            with patch.object(MASTERLOG.requests, 'get', return_value=response), \
                    patch.object(MASTERLOG, 'ask_font_selection', return_value='1'):
                MASTERLOG.save_as_pdf(str(path), content)
            pages = PdfReader(path).pages
            self.assertEqual(len(pages), 4)
            for page in pages[1:3]:
                self.assertGreater(float(page.mediabox.width), float(page.mediabox.height))
                self.assertEqual(len(page.images), 1)
                self.assertNotIn('STA PRES ALT', page.extract_text())
            self.assertLess(float(pages[-1].mediabox.width), float(pages[-1].mediabox.height))
            self.assertEqual(len(pages[-1].images), 0)
            self.assertIn('PHL -419 3200/29', pages[-1].extract_text())


if __name__=='__main__':unittest.main()
