#!/usr/bin/env python3
"""Append the December batch of Elf on the Shelf names (each with origin)."""
import json, os

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "data", "elf-shelf.json")

NEW = [
    ("Arlo", "boy", "from Irish, a fortified hill", "for the elf that guards the biscuit tin"),
    ("Baxter", "boy", "the old word for a baker", "leaves flour trails and denies it"),
    ("Cedric", "boy", "from Old English, kindly and loved", "the polite one, which makes it funnier"),
    ("Clive", "boy", "from the Old English for cliff", "spends the month on the highest shelf"),
    ("Huxley", "boy", "from Old English, Hugh's clearing", "modern and slightly too cool for the decor"),
    ("Ivan", "boy", "from John, God is gracious", "the one with the tiny borrowed props"),
    ("Jarvis", "boy", "from Old French, spear servant", "official-sounding; reads like staff"),
    ("Lionel", "boy", "from Latin, little lion", "grand name for a nine-inch animal"),
    ("Silas", "boy", "from Latin, of the forest", "quiet and woodsy"),
    ("Winston", "boy", "from Old English, joy stone", "statesmanlike, which is the joke"),
    ("Bex", "girl", "short for Rebecca", "clipped, one syllable, hard to mishear"),
    ("Elodie", "girl", "from Greek, foreign riches", "the fanciest name on this list"),
    ("Esme", "girl", "from French, esteemed", "short and a little old-fashioned"),
    ("Flora", "girl", "the Roman goddess of flowers", "green-fingered and tidy"),
    ("Goldie", "girl", "simply golden", "for the one wrapped in tinsel"),
    ("Kitty", "girl", "from Katherine, pure", "small, quick, slightly mischievous"),
    ("Lulu", "girl", "a diminutive, of uncertain root", "two syllables a toddler can shout"),
    ("Marigold", "girl", "the flower", "long, glamorous, and impossible to shorten badly"),
    ("Peggy", "girl", "from Margaret, pearl", "warm and unstoppable"),
    ("Verity", "girl", "truth", "the one that never quite tells it"),
    ("Bubbles", "any", "bubbles", "chaos in a name; adults tire of it first"),
    ("Custard", "any", "the pudding", "for the elf that ends up in the fridge"),
    ("Figgy", "any", "from fig, as in figgy pudding", "food-adjacent without being a meal"),
    ("Nutmeg", "any", "the spice", "a warm, kitchen-shelf word"),
    ("Pippin", "any", "an apple variety, and a Hobbit", "cheerful and slightly literary"),
    ("Sprocket", "any", "a gear tooth", "mechanical mischief"),
    ("Toffee", "any", "the sweet", "sticky, which fits most elves"),
    ("Waffle", "any", "the food, and the verb", "works for a dawdling elf"),
    ("Nibbles", "any", "to nibble", "plural, so it survives being said crossly"),
    ("Truffle", "any", "the fungus, and the chocolate", "fancy and slightly ridiculous"),
]

with open(PATH, encoding="utf-8") as f:
    data = json.load(f)

have = {e["name"] for e in data["names"]}
added = 0
for name, vibe, origin, note in NEW:
    if name in have:
        continue
    data["names"].append({"name": name, "vibe": vibe, "note": note, "origin": origin})
    added += 1

with open(PATH, "w", encoding="utf-8", newline="\n") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
    f.write("\n")

print(f"added {added}, total {len(data['names'])}")
