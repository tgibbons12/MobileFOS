"""Presentation-only spacing rules for the fixed-width release exporters."""


def prepare_pdf_lines(lines):
    """Remove blank page edges and redundant breaks without reflowing columns.

    Internal blank lines, leading spaces and trailing table padding are retained.
    TPS/TLR split markers are metadata and must never appear on printed pages.
    """
    result, blanks = [], []
    page_has_content = False
    last_content_index = -1
    for raw in lines:
        line = str(raw) if raw is not None else ''
        stripped = line.strip()
        if stripped in {'[TPS_START]', '[TLR_START]'}:
            continue
        if not stripped:
            if page_has_content:
                blanks.append(line)
            continue
        if stripped == '[PAGEBREAK]':
            blanks.clear()
            if page_has_content:
                result.append(line)
            page_has_content = False
            continue
        metadata = stripped.startswith(('[RELEASE_CODE:', '[INDEX_ENTRY:',
                    '[PAGE_HEADER_L2:', '[DESK_LINE_PLACEHOLDER]')) or stripped in {
                    '[WATERMARK_END]', '[WEATHER_MARKER]', '[NOTAM_START]', '[NOTAM_END]'}
        if not metadata:
            result.extend(blanks)
            blanks.clear()
            page_has_content = True
        result.append(line)
        if not metadata:
            last_content_index = len(result) - 1
    # An explicit final break must not create an empty trailing page.
    return [line for index, line in enumerate(result)
            if line.strip() != '[PAGEBREAK]' or index < last_content_index]


def minimum_block_lines(line):
    """Keep fixed-width headings with their first value/row, not on a page alone."""
    text = str(line).strip()
    if text.startswith('RWY') and ('MTOW' in text or 'INTXN TAKEOFFS' in text):
        return 3
    if ((text.startswith('STA') and 'PRES ALT' in text)
            or ('TEMP' in text and 'PTOW' in text)
            or ('TOW CG' in text and 'STAB' in text)
            or ('LOAD' in text and 'TOTALS' in text)):
        return 2
    return 1
