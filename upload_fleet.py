#!/usr/bin/env python3
"""Validate the NAC/EMY fleet roster and its local aircraft artwork."""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import fleet_catalog


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def validate() -> tuple[list[dict], list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    if not fleet_catalog.FLEET_CSV.is_file():
        return [], [f"Fleet CSV not found: {fleet_catalog.FLEET_CSV}"], []

    try:
        records = fleet_catalog.records()
    except Exception as exc:  # pragma: no cover - protects the double-click workflow
        return [], [f"Fleet CSV could not be parsed: {exc}"], []

    if not records:
        errors.append("Fleet CSV contains no NAC or EMY aircraft.")

    counts = Counter(record["operator"] for record in records)
    for operator in sorted(fleet_catalog.SUPPORTED_OPERATORS):
        if not counts[operator]:
            errors.append(f"Fleet CSV contains no {operator} aircraft.")

    missing_codes = [
        record for record in records if not str(record.get("fleet_code", "")).strip()
    ]
    if missing_codes:
        errors.append(f"{len(missing_codes)} aircraft are missing a DECS EQ CODE.")

    png_files = sorted(fleet_catalog.FLEET_DIR.glob("*.png"))
    if not png_files:
        errors.append(f"No PNG aircraft images found in {fleet_catalog.FLEET_DIR}.")
    for image_path in png_files:
        try:
            if image_path.read_bytes()[:8] != PNG_SIGNATURE:
                errors.append(f"Invalid PNG image: {image_path.name}")
        except OSError as exc:
            errors.append(f"Could not read {image_path.name}: {exc}")

    fleet_codes = sorted({record["fleet_code"] for record in records})
    for fleet_code in fleet_codes:
        fleet_records = [record for record in records if record["fleet_code"] == fleet_code]
        if not any(record.get("image_file") for record in fleet_records):
            warnings.append(f"No exact PNG image for DECS EQ CODE {fleet_code}.")

    return records, errors, warnings


def main() -> int:
    records, errors, warnings = validate()
    for warning in warnings:
        print(f"WARNING: {warning}")
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    if errors:
        return 1

    counts = Counter(record["operator"] for record in records)
    print(
        "Fleet validation passed: "
        f"{len(records)} aircraft (NAC {counts['NAC']}, EMY {counts['EMY']}) and "
        f"{len(list(fleet_catalog.FLEET_DIR.glob('*.png')))} PNG images."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
