#!/usr/bin/env python3
"""Summarize a recorded session using only Python's standard library."""

import argparse
import csv
import json
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("capture_directory", type=Path, help="e.g. sessions/session_001/nokov")
args = parser.parse_args()
metadata = json.loads((args.capture_directory / "capture_metadata.json").read_text(encoding="utf-8"))
print(f"Status: {metadata['status']} | simulated: {metadata['simulated']}")
counts = {}
with (args.capture_directory / "nokov_rigid_bodies.csv").open(encoding="utf-8-sig", newline="") as stream:
    for row in csv.DictReader(stream):
        info = counts.setdefault(row["rigid_body_name"], {"rows": 0, "valid_numeric": 0})
        info["rows"] += 1
        info["valid_numeric"] += int(row["valid_numeric"])
print(json.dumps(counts, ensure_ascii=False, indent=2))
