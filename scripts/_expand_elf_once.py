import json

p = r"src/data/elf.json"
d = json.load(open(p, encoding="utf-8"))

ADD = {
    "high": {
        "prefixes": [("Aer", "air"), ("Lum", "glow"), ("Ser", "brightness"), ("Tir", "spire"),
                     ("Eil", "halo"), ("Sol", "sun"), ("Cal", "crystal"), ("Riel", "crown-light"),
                     ("Il", "starlight"), ("Mael", "princely")],
        "suffixes": [("el", "of the light"), ("ion", "of the sky"), ("mir", "mirror"),
                     ("nor", "north star"), ("yra", "bright"), ("tor", "keeper")],
    },
    "wood": {
        "prefixes": [("Bel", "birch"), ("Bram", "bramble"), ("Ced", "cedar"), ("Haz", "hazel"),
                     ("Iva", "ivy"), ("Rus", "rush"), ("Myr", "myrtle"), ("Ol", "olive"),
                     ("Sal", "willow"), ("Ver", "vervain")],
        "suffixes": [("ell", "hollow"), ("ery", "orchard"), ("ath", "hearth"), ("el", "sapling"),
                     ("um", "canopy"), ("yth", "hedge")],
    },
    "dark": {
        "prefixes": [("Sar", "obsidian"), ("Nyx", "nightfall"), ("Vel", "smoke"), ("Ul", "hollow"),
                     ("Kor", "cold"), ("Xul", "deep pit"), ("Thae", "thirst"), ("Bre", "briar"),
                     ("Dre", "dread"), ("Ony", "onyx")],
        "suffixes": [("eth", "whisper"), ("ure", "frost"), ("ist", "edge"), ("yl", "spiral"),
                     ("om", "abyss"), ("ive", "void")],
    },
    "sea": {
        "prefixes": [("Nai", "water-spirit"), ("Oce", "ocean"), ("Cym", "wave-crest"),
                     ("Bri", "brine"), ("Del", "delta"), ("Gul", "gulf"), ("Sho", "shoal"),
                     ("Lun", "lagoon"), ("Tid", "tide-race"), ("Ura", "salt-deep")],
        "suffixes": [("une", "moon-tide"), ("elle", "shell-song"), ("ora", "shore"),
                     ("wyn", "wave-song"), ("al", "salt air"), ("yne", "spray")],
    },
}

for fam in d["families"]:
    extra = ADD[fam["id"]]
    for key in ("prefixes", "suffixes"):
        have = {x["syl"].lower() for x in fam[key]}
        for syl, gloss in extra[key]:
            if syl.lower() not in have:
                fam[key].append({"syl": syl, "gloss": gloss})

with open(p, "w", encoding="utf-8") as f:
    f.write(json.dumps(d, ensure_ascii=False, indent=2) + "\n")

total = 0
for fam in d["families"]:
    n = len(fam["prefixes"]) * len(fam["suffixes"])
    total += n
    print(f'{fam["label"]}: {len(fam["prefixes"])} x {len(fam["suffixes"])} = {n}')
print("total:", total)
