#!/usr/bin/env python3
"""Merge src/data/japanese-given-extra.json into src/data/japanese.json.

Run once, and again after adding more names:

    python scripts/merge_given.py

Duplicates are dropped by romaji (case-insensitive), so the same reading cannot
appear twice in one pool — the list pages render the source array as-is, and a
repeated reading would look like a mistake rather than a coincidence.
"""

import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "src", "data")


def key(entry):
    return entry["romaji"].strip().lower()


def merge(base, extra, label):
    seen = {key(e) for e in base}
    added = 0
    for entry in extra:
        k = key(entry)
        if k in seen:
            continue
        seen.add(k)
        base.append(entry)
        added += 1
    print(f"{label}: +{added} (total {len(base)})")
    return base


def main():
    path = os.path.join(DATA, "japanese.json")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    with open(os.path.join(DATA, "japanese-given-extra.json"), encoding="utf-8") as f:
        extra = json.load(f)

    data["female"] = merge(data["female"], extra["female"], "female")
    data["male"] = merge(data["male"], extra["male"], "male")

    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
