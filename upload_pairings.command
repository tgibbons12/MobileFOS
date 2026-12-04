#!/bin/bash
set -e
cd "$(dirname "$0")"
echo "Syncing the timetable workbook and replacing PBS pairing packs..."
.venv/bin/python3 bulk_import_packs.py --url https://mobilefos-production.up.railway.app --username jetcentric
echo
read -r -p "Done. Press Return to close..."
