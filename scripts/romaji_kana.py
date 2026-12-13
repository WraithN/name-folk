# -*- coding: utf-8 -*-
"""Hepburn romaji -> hiragana, deterministic and dependency-free.

The Japanese library stores no kana, only kanji plus Hepburn romaji with
macrons stripped (long vowels are not recoverable from the data). Feeding raw
kanji to a TTS engine risks a wrong nanori reading; feeding hiragana converted
from the romaji we already display makes the spoken clip match the page.

This module is deliberately conservative: an unrecognised tail raises rather
than guessing, so a name the converter cannot prove stays visible.
"""

# Monographs first, then digraphs are matched by length before their prefixes.
_MONO = {
    "a": "あ", "i": "い", "u": "う", "e": "え", "o": "お",
    "ka": "か", "ki": "き", "ku": "く", "ke": "け", "ko": "こ",
    "ga": "が", "gi": "ぎ", "gu": "ぐ", "ge": "げ", "go": "ご",
    "sa": "さ", "su": "す", "se": "せ", "so": "そ",
    "shi": "し", "chi": "ち", "tsu": "つ", "fu": "ふ",
    "ji": "じ",
    "za": "ざ", "zu": "ず", "ze": "ぜ", "zo": "ぞ",
    "ta": "た", "te": "て", "to": "と",
    "da": "だ", "de": "で", "do": "ど",
    "na": "な", "ni": "に", "nu": "ぬ", "ne": "ね", "no": "の",
    "ha": "は", "hi": "ひ", "he": "へ", "ho": "ほ",
    "ba": "ば", "bi": "び", "bu": "ぶ", "be": "べ", "bo": "ぼ",
    "pa": "ぱ", "pi": "ぴ", "pu": "ぷ", "pe": "ぺ", "po": "ぽ",
    "ma": "ま", "mi": "み", "mu": "む", "me": "め", "mo": "も",
    "ya": "や", "yu": "ゆ", "yo": "よ",
    "ra": "ら", "ri": "り", "ru": "る", "re": "れ", "ro": "ろ",
    "wa": "わ", "wo": "を", "n": "ん",
}
_DIGRAPHS = {
    "kya": "きゃ", "kyu": "きゅ", "kyo": "きょ",
    "gya": "ぎゃ", "gyu": "ぎゅ", "gyo": "ぎょ",
    "sha": "しゃ", "shu": "しゅ", "sho": "しょ",
    "ja": "じゃ", "ju": "じゅ", "jo": "じょ",
    "cha": "ちゃ", "chu": "ちゅ", "cho": "ちょ",
    "nya": "にゃ", "nyu": "にゅ", "nyo": "にょ",
    "hya": "ひゃ", "hyu": "ひゅ", "hyo": "ひょ",
    "bya": "びゃ", "byu": "びゅ", "byo": "びょ",
    "pya": "ぴゃ", "pyu": "ぴゅ", "pyo": "ぴょ",
    "mya": "みゃ", "myu": "みゅ", "myo": "みょ",
    "rya": "りゃ", "ryu": "りゅ", "ryo": "りょ",
}
_VOWELS = set("aiueo")

# One map, longest match wins: three-letter moras (shi, tsu, sha…) are tried
# before their two-letter prefixes.
_MAP = {**_MONO, **_DIGRAPHS}


def romaji_to_hiragana(text):
    """Convert one lowercased Hepburn word. Raises ValueError on a tail it
    cannot parse, so callers never get a half-converted clip."""
    s = text.strip().lower()
    out = []
    i = 0
    while i < len(s):
        # Geminate: kk -> っ plus the following mora's onset.
        if i + 1 < len(s) and s[i] == s[i + 1] and s[i] not in _VOWELS and s[i] != "n":
            out.append("っ")
            i += 1
            continue
        # Moraic n: nn, n before a consonant, or terminal n. Before a vowel it
        # is the start of na/ni/nu/ne/no and must fall through to normal match.
        if s[i] == "n":
            if i + 1 == len(s) or (i + 1 < len(s) and s[i + 1] not in _VOWELS):
                out.append("ん")
                i += 1
                continue
        matched = False
        for length in (3, 2, 1):
            piece = s[i:i + length]
            if len(piece) == length and piece in _MAP:
                out.append(_MAP[piece])
                i += length
                matched = True
                break
        if not matched:
            raise ValueError(f"unparsable romaji tail {s[i:]!r} in {text!r}")
    return "".join(out)
