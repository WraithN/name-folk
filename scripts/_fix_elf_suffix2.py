import json

p = r"src/data/elf.json"
d = json.load(open(p, encoding="utf-8"))

# Three snippets collided with the join rules and produced common English
# words: Ver+ery -> "Very", Nai+il -> "Nail", Ura+an -> "Uran".
RENAME_PREFIX = {"wood": {"Ver": ("Vayn", "vervain")},
                 "sea": {"Ura": ("Und", "salt-deep")}}
RENAME_SUFFIX = {"sea": {"il": ("yll", "tide")}}

for fam in d["families"]:
    for old, new in RENAME_PREFIX.get(fam["id"], {}).items():
        for s in fam["prefixes"]:
            if s["syl"].lower() == old.lower():
                s["syl"], s["gloss"] = new
    for old, new in RENAME_SUFFIX.get(fam["id"], {}).items():
        for s in fam["suffixes"]:
            if s["syl"].lower() == old.lower():
                s["syl"], s["gloss"] = new

with open(p, "w", encoding="utf-8") as f:
    f.write(json.dumps(d, ensure_ascii=False, indent=2) + "\n")

BRIDGE = {"high": "l", "wood": "r", "dark": "l", "sea": "n"}
VOW = "aeiouy"
WORDS = {"very", "nail", "mail", "sail", "tail", "fail", "real", "more", "less", "none",
         "moon", "sun", "star", "tree", "deer", "rear", "near", "tear", "ulna"}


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


names, hits, short = [], [], []
for fam in d["families"]:
    for pre in fam["prefixes"]:
        for suf in fam["suffixes"]:
            n = join(fam["id"], pre["syl"], suf["syl"])
            names.append(n)
            if n.lower() in WORDS:
                hits.append((fam["id"], n, pre["gloss"] + " · " + suf["gloss"]))
            if len(n) < 5:
                short.append(n)
print("total", len(names), "unique", len(set(names)))
print("english-word collisions:", hits)
print("short count:", len(short), sorted(set(short)))
