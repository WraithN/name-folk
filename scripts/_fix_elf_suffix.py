import json

p = r"src/data/elf.json"
d = json.load(open(p, encoding="utf-8"))

# The two short suffixes collided with the join rules and produced bare
# prefixes ("El" + "el"). Rename them to something that always composes.
RENAME = {
    "high": {"el": ("vyn", "of the light")},
    "wood": {"el": ("lin", "sapling")},
}

for fam in d["families"]:
    for old, new in RENAME.get(fam["id"], {}).items():
        for s in fam["suffixes"]:
            if s["syl"].lower() == old:
                s["syl"], s["gloss"] = new

with open(p, "w", encoding="utf-8") as f:
    f.write(json.dumps(d, ensure_ascii=False, indent=2) + "\n")

BRIDGE = {"high": "l", "wood": "r", "dark": "l", "sea": "n"}
VOW = "aeiouy"


def join(fid, a, b):
    last, first = a[-1], b[0].lower()
    if last == first:
        body = a + b[1:]
    elif len(a) >= 2 and len(b) > 2 and a[-2:] == b[:2].lower():
        body = a + b[2:]
    elif last in VOW and first in VOW:
        body = a + BRIDGE[fid] + b
    else:
        body = a + b
    return body[0].upper() + body[1:]


total = 0
short = []
for fam in d["families"]:
    for pre in fam["prefixes"]:
        for suf in fam["suffixes"]:
            total += 1
            n = join(fam["id"], pre["syl"], suf["syl"])
            if len(n) < 5:
                short.append((fam["id"], n, pre["gloss"] + " · " + suf["gloss"]))
print("total", total)
print("short names:", short)
