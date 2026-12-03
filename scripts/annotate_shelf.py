#!/usr/bin/env python3
"""Add a one-line origin to every Elf on the Shelf name.

    python scripts/annotate_shelf.py

The page sells names on behaviour, but "what does this name actually mean" is
the question a buyer asks, and for a Christmas elf most answers are a word
origin: Holly is a plant, Buddy is a brother, Noelle is a birth. This fills the
second line of each row so the list answers it without another section.
"""

import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "src", "data", "elf-shelf.json")

ORIGINS = {
    "Buddy": "from brother, in the old sense of a close friend",
    "Sparky": "from spark",
    "Jasper": "a gemstone name",
    "Milo": "of uncertain origin; popular again since the 2000s",
    "Pip": "from Philip, horse-lover",
    "Finn": "from Fionn, fair",
    "Ollie": "from Oliver, olive tree",
    "Toby": "from Tobias",
    "Ziggy": "short for Sigmund",
    "Cosmo": "from kosmos, order",
    "Chip": "a chip of wood",
    "Rudy": "from Rudolf, famous wolf",
    "Gus": "from Augustus, venerable",
    "Max": "from Maximus, greatest",
    "Alfie": "from Alfred, elf counsel",
    "Bruno": "brown",
    "Chester": "from the Roman fort",
    "Dex": "from Dexter, right-handed",
    "Eli": "from Elijah, my God",
    "Felix": "lucky",
    "Hank": "from Henry, home ruler",
    "Otis": "from Odo, wealth",
    "Percy": "from Percival",
    "Quinn": "Irish, descendant of Conn",
    "Rex": "king",
    "Sam": "from Samuel, heard by God",
    "Theo": "from Theodore, gift of God",
    "Wally": "from Walter, army ruler",
    "Nix": "German, nothing",
    "Rolo": "a chocolate",
    "Sid": "from Sidney",
    "Bertie": "from Albert, bright",
    "Casper": "from Jasper, treasurer",
    "Frankie": "from Francis, Frenchman",
    "Gil": "from Gilbert, bright pledge",
    "Hugo": "from Hugh, mind",
    "Jonty": "from Jonathan",
    "Klaus": "from Nikolaus",
    "Lenny": "from Leonard, lion-bold",
    "Monty": "from Montgomery",
    "Nico": "from Nicholas, victory of the people",
    "Ozzy": "from Oswald, god-ruler",
    "Pete": "from Peter, rock",
    "Sonny": "simply a son",
    "Teddy": "from Theodore, gift of God",
    "Sparkle": "to sparkle",
    "Twinkle": "to twinkle",
    "Sugarplum": "a sugar plum sweet",
    "Holly": "the holly plant",
    "Ivy": "the ivy plant",
    "Noelle": "from natalis, birth",
    "Belle": "beautiful",
    "Clara": "clear, bright",
    "Maisie": "from Margaret, pearl",
    "Poppy": "the poppy",
    "Ruby": "the red gem",
    "Sadie": "from Sarah, princess",
    "Tilly": "from Matilda, mighty in battle",
    "Wren": "the bird",
    "Zara": "blooming, radiance",
    "Clementine": "mild, merciful",
    "Daisy": "day's eye",
    "Elsie": "from Elizabeth, God is abundance",
    "Faye": "faith",
    "Ginger": "the spice",
    "Hazel": "the hazel tree",
    "Iris": "rainbow",
    "Juniper": "the juniper tree",
    "Lily": "the lily",
    "Mabel": "lovable",
    "Nora": "honour",
    "Pearl": "the gem",
    "Rosie": "from Rose",
    "Snow": "snow",
    "Trixie": "from Beatrice, she who brings joy",
    "Willow": "the willow tree",
    "Winter": "the season",
    "Pixie": "a pixie",
    "Pepper": "the spice",
    "Pippa": "from Philippa, horse-lover",
    "Winnie": "from Winifred, peace",
    "Ada": "noble",
    "Cleo": "glory",
    "Dot": "from Dorothy, gift of God",
    "Effie": "from Euphemia, well-spoken",
    "Flo": "from Florence, flourishing",
    "Greta": "from Margaret, pearl",
    "Hattie": "from Harriet, home ruler",
    "Lottie": "from Charlotte, free man",
    "Nell": "from Eleanor, light",
    "Romy": "from Rosemary",
    "Suzy": "from Susan, lily",
    "Suki": "Japanese, beloved",
    "Snowflake": "a snowflake",
    "Jingle": "to jingle",
    "Tinsel": "the shiny trim",
    "Coco": "from cocoa",
    "Cocoa": "the drink",
    "Frost": "frost",
    "Glitter": "to glitter",
    "Comet": "a comet",
    "Dash": "to dash",
    "Patches": "patches",
    "Pickles": "pickles",
    "Pixel": "a pixel",
    "Sprinkles": "sprinkles",
    "Zigzag": "a zigzag",
    "Mittens": "mittens",
    "Noodle": "a noodle",
    "Pudding": "the pudding",
    "Gizmo": "a gadget",
    "Biscuit": "a biscuit",
    "Cricket": "the insect",
    "Pebble": "a pebble",
    "Twig": "a twig",
    "Moss": "moss",
    "Clove": "the spice",
    "Cedar": "the cedar tree",
    "Fig": "the fruit",
    "Plum": "the fruit",
    "Sage": "the herb",
    "Star": "a star",
}


def main():
    with open(PATH, encoding="utf-8") as f:
        data = json.load(f)

    missing = []
    for entry in data["names"]:
        origin = ORIGINS.get(entry["name"])
        if origin:
            entry["origin"] = origin
        else:
            missing.append(entry["name"])

    with open(PATH, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"annotated {len(data['names']) - len(missing)}/{len(data['names'])}")
    if missing:
        print("no origin for:", ", ".join(missing))


if __name__ == "__main__":
    main()
