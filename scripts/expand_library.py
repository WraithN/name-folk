#!/usr/bin/env python3
"""Expand the small seed library in src/data/ into load-ready CSVs.

The seed files hold the curated atoms: surnames, given names, elf syllables.
This script materialises every legal combination so the database has rows to
index, count and slice instead of assembling strings at request time.

Output columns match the `names` table in db/schema.sql, in order, so the files
can be loaded with \\copy (Postgres) or anything that reads CSV.

Run:
    python scripts/expand_library.py
    python scripts/expand_library.py --max-full 20000
"""

import argparse
import csv
import json
import os
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "src", "data")
OUT = os.path.join(ROOT, "data", "expanded")

COLUMNS = [
    "culture", "kind", "script", "script_norm", "roman", "roman_norm", "initial",
    "gender", "meaning", "syllables", "rarity", "style", "rank", "tags",
    "weight", "source", "confidence",
]

BRIDGE = {"high": "l", "wood": "r", "dark": "l", "sea": "n"}
VOWELS = "aeiouy"


def load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


def strip_marks(s):
    if not s:
        return ""
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return s.replace("ǚ", "u").replace("ü", "u").replace("Ü", "u")


def roman_norm(roman):
    return strip_marks(roman).replace(" ", "").replace("-", "").lower()


def weight_for(rarity):
    return {"common": 4, "mid": 2, "rare": 1}.get(rarity, 4)


def tags_of(atomrow):
    """Atoms are already serialized rows, so their tags field is '{a,b}'. Unwrap it."""
    raw = atomrow.get("tags") or ""
    if isinstance(raw, (list, tuple)):
        return list(raw)
    return [t for t in raw.strip("{}").split(",") if t]


def row(culture, kind, script, roman, meaning, gender, rarity, style=None,
        rank=None, source="seed", syllables=None, tags=None, confidence=1.0):
    return {
        "culture": culture,
        "kind": kind,
        "script": script,
        "script_norm": script.strip().lower(),
        "roman": roman,
        "roman_norm": roman_norm(roman),
        "initial": (strip_marks(roman).strip()[:1] or "").upper() or None,
        "gender": gender,
        "meaning": meaning,
        "syllables": syllables,
        "rarity": rarity,
        "style": style,
        "rank": rank if rank is not None else "",
        "tags": "{" + ",".join(tags or []) + "}",
        "weight": weight_for(rarity),
        "source": source,
        "confidence": confidence,
    }


def write(name, rows):
    path = os.path.join(OUT, name)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return len(rows), path


# ---------------------------------------------------------------- Chinese

def chinese():
    ch = load("chinese.json")
    atoms = []

    for s in ch["surnames"]:
        atoms.append(row("zh", "surname", s["hanzi"], s["pinyin"], s["meaning"], "any",
                         s.get("rarity", "common"), rank=s.get("rank"),
                         syllables=len(s["hanzi"]), tags=s.get("tags")))

    for gender, key in (("female", "female"), ("male", "male")):
        for g in ch[key]:
            atoms.append(row("zh", "given", g["hanzi"], g["pinyin"], g["meaning"], gender,
                             g.get("rarity", "common"), syllables=len(g["hanzi"]),
                             tags=g.get("tags"), style="modern" if "modern" in (g.get("tags") or []) else "classic"))

    # 组合全名：姓 + 名，性别继承自名，含义继承自名（姓氏含义对取名没有意义）
    surnames = [a for a in atoms if a["kind"] == "surname"]
    givens = [a for a in atoms if a["kind"] == "given"]
    full = []
    for s in surnames:
        for g in givens:
            full.append(row(
                "zh", "full", s["script"] + g["script"],
                s["roman"] + " " + g["roman"], g["meaning"], g["gender"], g["rarity"],
                style=g["style"], source="combinatorial",
                syllables=(s["syllables"] or 1) + (g["syllables"] or 2),
                tags=tags_of(g), confidence=1.0,
            ))
    return atoms, full


# ---------------------------------------------------------------- Japanese

def japanese():
    ja = load("japanese.json")
    atoms = []

    for s in ja["surnames"]:
        atoms.append(row("ja", "surname", s["kanji"], s["romaji"], s["meaning"], "any",
                         s.get("rarity", "common"), syllables=len(s["kanji"]), tags=s.get("tags")))

    for gender, key in (("female", "female"), ("male", "male")):
        for g in ja[key]:
            atoms.append(row("ja", "given", g["kanji"], g["romaji"], g["meaning"], gender,
                             g.get("rarity", "common"), syllables=len(g["kanji"]), tags=g.get("tags")))

    surnames = [a for a in atoms if a["kind"] == "surname"]
    givens = [a for a in atoms if a["kind"] == "given"]
    full = []
    for s in surnames:
        for g in givens:
            full.append(row(
                "ja", "full", s["script"] + g["script"], s["roman"] + " " + g["roman"],
                g["meaning"], g["gender"], g["rarity"], source="combinatorial",
                syllables=(s["syllables"] or 2) + (g["syllables"] or 1),
                tags=tags_of(g),
            ))
    return atoms, full


# ---------------------------------------------------------------- Elf

def join_syllables(prefix, suffix, family_id):
    a, b = prefix.lower(), suffix
    last, first = a[-1], b[0].lower()
    if last == first:
        return a + b[1:]
    if last in VOWELS and first in VOWELS:
        return a + BRIDGE.get(family_id, "l") + b
    return a + b


def elf():
    data = load("elf.json")
    atoms, full = [], []

    for fam in data["families"]:
        for item in fam["prefixes"]:
            atoms.append(row("elf", "syllable", item["syl"], item["syl"], item["gloss"], "any",
                             "common", style=fam["id"], syllables=1, tags=["prefix"]))
        for item in fam["suffixes"]:
            atoms.append(row("elf", "syllable", item["syl"], item["syl"], item["gloss"], "any",
                             "common", style=fam["id"], syllables=1, tags=["suffix"]))

        for p in fam["prefixes"]:
            for s in fam["suffixes"]:
                name = join_syllables(p["syl"], s["syl"], fam["id"]).capitalize()
                full.append(row("elf", "full", name, name,
                                p["gloss"] + " " + s["gloss"], "any", "common",
                                style=fam["id"], source="combinatorial", syllables=2,
                                tags=[fam["id"], s["gloss"].split(" ")[-1]]))
    return atoms, full


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-full", type=int, default=0,
                    help="cap the number of full-name rows per culture (0 = no cap)")
    args = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    manifest = {}
    total = 0

    for culture, fn in (("zh", chinese), ("ja", japanese), ("elf", elf)):
        atoms, full = fn()
        if args.max_full:
            full = full[:args.max_full]

        n1, p1 = write(f"names_{culture}_atoms.csv", atoms)
        n2, p2 = write(f"names_{culture}_full.csv", full)

        # 全名里有重复（同名不同姓不算重复，同字符串才算），做一次去重
        seen, dedup = set(), []
        for r in full:
            key = (r["culture"], r["kind"], r["script_norm"], r["roman_norm"])
            if key in seen:
                continue
            seen.add(key)
            dedup.append(r)
        if len(dedup) != len(full):
            n2, p2 = write(f"names_{culture}_full.csv", dedup)

        manifest[culture] = {"atoms": n1, "full": len(dedup), "files": [os.path.basename(p1), os.path.basename(p2)]}
        total += n1 + len(dedup)

    manifest["total_rows"] = total
    with open(os.path.join(OUT, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    print(f"{'culture':8} {'atoms':>6} {'full names':>11}")
    for c in ("zh", "ja", "elf"):
        print(f"{c:8} {manifest[c]['atoms']:>6} {manifest[c]['full']:>11}")
    print(f"{'total':8} {total:>18}")
    print(f"\nwritten to {OUT}")
    if total < 100000:
        print("\nNOTE: this is the seed-only build. To reach the 10–20万 target, "
              "extend the given-name pools in src/data/*.json (each 100 extra "
              "given names adds ~10k Chinese full names), then rerun this script.")


if __name__ == "__main__":
    main()
