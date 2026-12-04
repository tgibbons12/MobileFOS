import tempfile
from pathlib import Path

from pypdf import PdfReader

import MASTERLOG_FOS


def test_fos_notams_remain_portrait_courier_new_text():
    old_choice = MASTERLOG_FOS._cached_font_choice
    MASTERLOG_FOS._cached_font_choice = "1"
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "fos-notams.pdf"
            MASTERLOG_FOS.save_as_pdf(
                str(output),
                "FOS RELEASE\n[NOTAM_START]\n"
                "========================================================================\n"
                "KDFW A1234/26 TWY A CLSD\n"
                "[NOTAM_END]\nEND RELEASE\n",
            )
            reader = PdfReader(str(output))
            _, uses_reference_face = MASTERLOG_FOS._fos_default_font()
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
            assert "KDFW A1234/26 TWY A CLSD" in text
            assert "[NOTAM_START]" not in text
            assert "[NOTAM_END]" not in text
            assert all(float(page.mediabox.height) > float(page.mediabox.width)
                       for page in reader.pages)
            fonts = {
                str(font.get_object().get("/BaseFont", ""))
                for page in reader.pages
                for font in page["/Resources"].get("/Font", {}).get_object().values()
            }
            expected_face = "CourierNewPSMT" if uses_reference_face else "CourierNew"
            assert any(font.endswith("+" + expected_face) for font in fonts)
            assert "/Courier" not in fonts
            assert not any("DIN" in font for font in fonts)
    finally:
        MASTERLOG_FOS._cached_font_choice = old_choice


if __name__ == "__main__":
    test_fos_notams_remain_portrait_courier_new_text()
    print("FOS NOTAMs remain portrait Courier New text.")
