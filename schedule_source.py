"""Read authoritative saved Smart Routes values; never recalculate Excel formulas."""
import csv
from io import BytesIO
from functools import lru_cache
from pathlib import Path
from openpyxl import load_workbook

MASTER_SCHEDULE_PATH = str(Path(__file__).resolve().parent / 'NAC SMART ROUTES.xlsx')


# CCI supplies these readers. Standalone schedule consumers use the local file.
uploaded_digest = lambda: None
uploaded_rows = None


def schedule_version(path):
    source = Path(path).resolve()
    if source == Path(MASTER_SCHEDULE_PATH).resolve():
        digest = uploaded_digest()
        if digest is not None:
            return str(source), digest, None
    stat = source.stat()
    return str(source), stat.st_mtime_ns, stat.st_size


def schedule_rows(path=MASTER_SCHEDULE_PATH):
    return _read_rows(*schedule_version(path))


@lru_cache(maxsize=2)
def _read_rows(path, modified, size):
    if size is None:
        return uploaded_rows(modified)
    if Path(path).suffix.lower() == '.csv':
        # Only for explicitly supplied legacy data; never a workbook fallback.
        with open(path, newline='', encoding='utf-8') as stream:
            reader = csv.reader(stream)
            width = _schedule_width(next(reader, ()))
            return _normalize(reader, width)
    else:
        return workbook_rows(path)


def workbook_rows(source):
    if isinstance(source, bytes):
        source = BytesIO(source)
    workbook = load_workbook(source, read_only=True, data_only=True)
    try:
        if 'Smart Routes' not in workbook.sheetnames:
            raise ValueError('Master workbook requires a Smart Routes tab')
        sheet = workbook['Smart Routes']
        rows = sheet.iter_rows(max_col=17, values_only=True)
        width = _schedule_width(next(rows, ()))
        return _normalize(rows, width)
    finally:
        workbook.close()


def _schedule_width(header):
    return 17 if len(header) > 16 and str(header[16]).strip().upper() == 'CS' else 16


def _normalize(rows, width):
    def text(value):
        if value is None:
            return ''
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value).strip()
    result = tuple(tuple(text(v) for v in row[:width]) for row in rows
                   if len(row) >= 16 and any(v is not None and str(v).strip() for v in row[:width]))
    if not result:
        raise ValueError('Master schedule contains no route rows')
    return result
