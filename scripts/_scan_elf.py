import json, re

D = json.load(open(r"src/data/elf.json", encoding="utf-8"))
BRIDGE = {"high": "l", "wood": "r", "dark": "l", "sea": "n"}
VOW = "aeiouy"


def join(fid, a, b):
    last, first = a[-1], b[0].lower()
    if last == first:
        body = a + b[1:]
    elif last in VOW and first in VOW:
        body = a + BRIDGE[fid] + b
    else:
        body = a + b
    return body[0].upper() + body[1:]


names = []
for fam in D["families"]:
    for pre in fam["prefixes"]:
        for suf in fam["suffixes"]:
            names.append((fam["id"], join(fam["id"], pre["syl"], suf["syl"]),
                          pre["gloss"] + " · " + suf["gloss"]))

bad = re.compile(r"(.)\1\1|ii|uu|aeae|oeae|yy|thth|ssh|lll|rrr", re.I)
flags = []
for fid, n, m in names:
    low = n.lower()
    why = []
    if len(n) > 13:
        why.append("len" + str(len(n)))
    if bad.search(low):
        why.append("triple/odd")
    if flags and False:
        pass
    if why:
        flags.append((fid, n, m, ",".join(why)))

print("total", len(names), "unique", len({n for _, n, _ in names}))
print("flagged", len(flags))
for f in flags:
    print(" | ".join(f))
