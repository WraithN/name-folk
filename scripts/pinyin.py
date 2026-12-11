#!/usr/bin/env python3
"""Split pinyin into syllables, and say each one in English letters.

Two jobs, both needed by the transliteration page:

  split("Màikè'ěr")  -> ["Mài", "kè", "ěr"]
  reading("Màikè'ěr") -> "my-kuh-ar"

Splitting is done against the standard Hanyu Pinyin syllable inventory with a
shortest-segmentation pass, not a greedy match: greedy turns Dānní'ěr into
dān-níe-r because "nie" is a legal syllable. Apostrophes in the source are hard
boundaries, so they are cut first and the rest of each chunk is segmented.

The English reading is a respelling, not IPA. It exists because "Mài" tells an
English reader nothing, and every list of Chinese names that shows only pinyin
leaves the reader guessing at the one thing they came for. Tones are dropped in
the respelling on purpose: English cannot carry them, and pretending otherwise
with extra capitals or numbers makes the reading worse. The tone marks stay in
the pinyin column, which is where they belong.
"""

import unicodedata

# The standard syllable inventory, tone-less. Two hundred and change entries;
# anything not in here is not a pinyin syllable, which is what makes the
# segmentation below trustworthy.
SYLLABLES = set("""
a ai an ang ao e ei en eng er o ou
ba bai ban bang bao bei ben beng bi bian biao bie bin bing bo bu
pa pai pan pang pao pei pen peng pi pian piao pie pin ping po pou pu
ma mai man mang mao me mei men meng mi mian miao mie min ming miu mo mou mu
fa fan fang fei fen feng fo fou fu
da dai dan dang dao de dei deng di dia dian diao die ding diu dong dou du duan dui dun duo
ta tai tan tang tao te teng ti tian tiao tie ting tong tou tu tuan tui tun tuo
na nai nan nang nao ne nei nen neng ni nian niang niao nie nin ning niu nong nou nu nuan nuo nü nüe
la lai lan lang lao le lei leng li lia lian liang liao lie lin ling liu lo long lou lu luan lun luo lü lüe
ga gai gan gang gao ge gei gen geng gong gou gu gua guai guan guang gui gun guo
ka kai kan kang kao ke ken keng kong kou ku kua kuai kuan kuang kui kun kuo
ha hai han hang hao he hei hen heng hong hou hu hua huai huan huang hui hun huo
ji jia jian jiang jiao jie jin jing jiong jiu ju juan jue jun
qi qia qian qiang qiao qie qin qing qiong qiu qu quan que qun
xi xia xian xiang xiao xie xin xing xiong xiu xu xuan xue xun
zha zhai zhan zhang zhao zhe zhei zhen zheng zhi zhong zhou zhu zhua zhuai zhuan zhuang zhui zhun zhuo
cha chai chan chang chao che chen cheng chi chong chou chu chua chuai chuan chuang chui chun chuo
sha shai shan shang shao she shei shen sheng shi shou shu shua shuai shuan shuang shui shun shuo
ra ran rang rao re ren reng ri rong rou ru rua ruan rui run ruo
za zai zan zang zao ze zei zen zeng zi zong zou zu zuan zui zun zuo
ca cai can cang cao ce cen ceng ci cong cou cu cuan cui cun cuo
sa sai san sang sao se sen seng si song sou su suan sui sun suo
ya yan yang yao ye yi yin ying yo yong you yu yuan yue yun
wa wai wan wang wei wen weng wo wu
""".split())

INITIALS = ["zh", "ch", "sh", "b", "p", "m", "f", "d", "t", "n", "l",
            "g", "k", "h", "j", "q", "x", "r", "z", "c", "s", "y", "w"]

# Tone marks, mapped to the plain letter and the tone they carry.
_TONED = {
    "ā": ("a", 1), "á": ("a", 2), "ǎ": ("a", 3), "à": ("a", 4),
    "ē": ("e", 1), "é": ("e", 2), "ě": ("e", 3), "è": ("e", 4),
    "ī": ("i", 1), "í": ("i", 2), "ǐ": ("i", 3), "ì": ("i", 4),
    "ō": ("o", 1), "ó": ("o", 2), "ǒ": ("o", 3), "ò": ("o", 4),
    "ū": ("u", 1), "ú": ("u", 2), "ǔ": ("u", 3), "ù": ("u", 4),
    "ǖ": ("ü", 1), "ǘ": ("ü", 2), "ǚ": ("ü", 3), "ǜ": ("ü", 4),
    "ń": ("n", 2), "ň": ("n", 3), "ǹ": ("n", 4),
    "ḿ": ("m", 2),
}

# Respellings, initial + final. The final table is generic; INITIAL_FINALS
# overrides the combinations where the generic rule produces something an
# English reader would say wrong ("m" + "eye" for 迈 would come out "meye").
FINALS = {
    "a": "ah", "ai": "eye", "an": "ahn", "ang": "ahng", "ao": "ow",
    "e": "uh", "ei": "ay", "en": "un", "eng": "ung", "er": "ar",
    "i": "ee", "ia": "yah", "ian": "yen", "iang": "yahng", "iao": "yow",
    "ie": "yeh", "in": "in", "ing": "ing", "iong": "yong", "iu": "yo",
    "o": "aw", "ong": "ong", "ou": "oh",
    "u": "oo", "ua": "wah", "uai": "why", "uan": "wahn", "uang": "wahng",
    "ui": "way", "un": "wun", "uo": "waw",
    "ü": "yoo", "üan": "ywen", "üe": "yweh", "ün": "yoon",
}

# Whole-syllable respellings where the pieces do not add up. Keyed by the plain
# syllable; anything not here goes through the rules below.
EXACT = {
    # -i after the retroflex and dental series is not "ee".
    "zhi": "jir", "chi": "chir", "shi": "shir", "ri": "rir",
    "zi": "dzuh", "ci": "tsuh", "si": "suh",
    # b p m f + o is "waw", not "aw".
    "bo": "bwaw", "po": "pwaw", "mo": "mwaw", "fo": "fwaw",
    # b p m + ai is one syllable in English, not "m-eye".
    "bai": "by", "pai": "py", "mai": "my",
    # the rest of -ai: the initial + "y" is the closest English syllable
    "dai": "dye", "tai": "tie", "nai": "nye", "lai": "lye",
    "gai": "guy", "kai": "kye", "hai": "high",
    # j q x + u is ü, and the y-series is written with y.
    "ju": "jyoo", "qu": "chyoo", "xu": "shyoo", "yu": "yoo",
    "jue": "jyweh", "que": "chyweh", "xue": "shyweh", "yue": "yweh",
    "juan": "jywen", "quan": "chywen", "xuan": "shywen", "yuan": "ywen",
    "jun": "jyoon", "qun": "chyoon", "xun": "shyoon", "yun": "yoon",
    "yi": "ee", "ya": "yah", "yan": "yen", "yang": "yahng", "yao": "yow",
    "ye": "yeh", "yin": "yin", "ying": "ying", "yong": "yong", "you": "yo",
    "wu": "woo", "wa": "wah", "wai": "why", "wan": "wahn", "wang": "wahng",
    "wei": "way", "wen": "wun", "weng": "wung", "wo": "waw",
    "huai": "hwye",
    # j q x take the flat i.
    "ji": "jee", "qi": "chee", "xi": "shee",
    "jia": "jyah", "qia": "chyah", "xia": "shyah",
    "jian": "jyen", "qian": "chyen", "xian": "shyen",
    "jiang": "jyahng", "qiang": "chyahng", "xiang": "shyahng",
    "jiao": "jyow", "qiao": "chyow", "xiao": "shyow",
    "jie": "jyeh", "qie": "chyeh", "xie": "shyeh",
    "jin": "jin", "qin": "chin", "xin": "shin",
    "jing": "jing", "qing": "ching", "xing": "shing",
    "jiong": "jyong", "qiong": "chyong", "xiong": "shyong",
    "jiu": "jyo", "qiu": "chyo", "xiu": "shyo",
    "nü": "nyoo", "lü": "lyoo", "nüe": "nyweh", "lüe": "lyweh",
    "yo": "yaw", "lo": "law", "me": "muh", "ne": "nuh", "de": "duh",
    "ge": "guh", "ke": "kuh", "he": "huh", "te": "tuh", "le": "luh",
    "re": "ruh", "ze": "dzuh", "ce": "tsuh", "se": "suh",
    "zhe": "juh", "che": "chuh", "she": "shuh",
    "zhu": "joo", "chu": "choo", "shu": "shoo", "ru": "roo",
    "zhuo": "jwaw", "chuo": "chwaw", "shuo": "shwaw", "ruo": "rwaw",
    "zuo": "dzwaw", "cuo": "tswaw", "suo": "swaw",
    "zhua": "jwah", "chua": "chwah", "shua": "shwah",
    "zhuai": "jwhy", "chuai": "chwhy", "shuai": "shwhy",
    "zhuan": "jwahn", "chuan": "chwahn", "shuan": "shwahn",
    "zhuang": "jwahng", "chuang": "chwahng", "shuang": "shwahng",
    "zhui": "jway", "chui": "chway", "shui": "shway",
    "zhun": "jwun", "chun": "chwun", "shun": "shwun",
    "zhei": "jay", "shei": "shay",
    "zha": "jah", "cha": "chah", "sha": "shah",
    "zhai": "jye", "chai": "chye", "shai": "shy",
    "zhan": "jahn", "chan": "chahn", "shan": "shahn",
    "zhang": "jahng", "chang": "chahng", "shang": "shahng",
    "zhao": "jow", "chao": "chow", "shao": "show",
    "zhe": "juh", "chen": "chun", "shen": "shun",
    "zheng": "jung", "cheng": "chung", "sheng": "shung",
    "zhou": "joh", "chou": "choh", "shou": "shoh",
    "zhong": "jong", "chong": "chong",
    "za": "dzah", "ca": "tsah", "sa": "sah",
    "zai": "dzeye", "cai": "tseye", "sai": "sigh",
    "zan": "dzahn", "can": "tsahn", "san": "sahn",
    "zang": "dzahng", "cang": "tsahng", "sang": "sahng",
    "zao": "dzow", "cao": "tsow", "sao": "sow",
    "zen": "dzun", "cen": "tsun", "sen": "sun",
    "zeng": "dzung", "ceng": "tsung", "seng": "sung",
    "zong": "dzong", "cong": "tsong", "song": "song",
    "zou": "dzoh", "cou": "tsoh", "sou": "soh",
    "zu": "dzoo", "cu": "tsoo", "su": "soo",
    "zuan": "dzwahn", "cuan": "tswahn", "suan": "swahn",
    "zui": "dzway", "cui": "tsway", "sui": "sway",
    "zun": "dzwun", "cun": "tswun", "sun": "swun",
    "ran": "rahn", "rang": "rahng", "rao": "row",
    "ren": "run", "reng": "rung", "rong": "rong",
    "ruan": "rwahn", "rui": "rway", "run": "rwun",
    "ri": "rih",
}


def _base(ch):
    """The bare letter behind a tone-marked one, either case."""
    if ch in _TONED:
        return _TONED[ch][0]
    folded = unicodedata.normalize("NFD", ch)[0]
    if folded in ("ü", "Ü"):
        return "ü"
    return folded.lower() if folded.isalpha() else ch.lower()


def _pairs(text):
    """(index, plain letter) for every character, apostrophes removed."""
    return [(i, _base(ch)) for i, ch in enumerate(text) if ch != "'"]


def _segment(chunk):
    """Fewest-syllable segmentation of a tone-less chunk, longest match first.

    Returns a list of (start, end) offsets into the plain string, or None."""
    n = len(chunk)
    best = {n: (0, [])}
    for i in range(n - 1, -1, -1):
        live = []
        for j in range(n, i, -1):
            piece = chunk[i:j]
            if piece in SYLLABLES and j in best:
                live.append((j, piece))
        if live:
            # Fewest remaining pieces wins; on a tie the longer syllable wins,
            # which is the reading a Chinese speaker gives ("yue-han", not
            # "yu-e-han" for 约翰).
            j, piece = min(live, key=lambda p: (best[p[0]][0], -len(p[1])))
            best[i] = (1 + best[j][0], [piece] + best[j][1])
    return best.get(0, (0, None))[1]


def split(pinyin):
    """Split pinyin into syllable strings, tone marks intact."""
    chunks = pinyin.split("'") if "'" in pinyin else [pinyin]
    out = []
    for chunk in chunks:
        pairs = _pairs(chunk)
        plain = "".join(p[1] for p in pairs)
        pieces = _segment(plain)
        if not pieces:
            out.append(chunk)
            continue
        at = 0
        for piece in pieces:
            out.append(chunk[at:at + len(piece)])
            at += len(piece)
    return out


def tone(syllable):
    """1-4, or 0 for a neutral syllable."""
    for ch in syllable:
        if ch in _TONED:
            return _TONED[ch][1]
    return 0


def plain(syllable):
    """The syllable without its tone mark."""
    return "".join(_base(ch) for ch in syllable)


def reading(syllable):
    """An English respelling of one syllable. Approximate by design."""
    s = plain(syllable).lower()
    if s in EXACT:
        return EXACT[s]
    if s in SYLLABLES and not any(s.startswith(i) and len(s) > len(i) for i in INITIALS):
        return FINALS.get(s, s)
    for initial in INITIALS:
        if s.startswith(initial) and len(s) > len(initial):
            final = s[len(initial):]
            if initial in ("j", "q", "x", "y"):
                if final == "u":
                    final = "ü"
                elif final.startswith("u"):
                    final = "ü" + final[1:]
            base = FINALS.get(final)
            if base is None:
                return s
            head = {"zh": "j", "ch": "ch", "sh": "sh", "z": "dz", "c": "ts",
                    "q": "ch", "x": "sh", "j": "j"}.get(initial, initial)
            return head + base
    return s


def reading_of(pinyin):
    """The whole name as one hyphenated respelling: my-kuh-ar."""
    return "-".join(reading(s) for s in split(pinyin))


def hyphenated(pinyin):
    """The pinyin with syllable boundaries marked, apostrophes dropped."""
    return "-".join(split(pinyin))


if __name__ == "__main__":
    for sample in ("Màikè'ěr", "Dānní'ěr", "Yuēhàn", "Kèlǐsītuōfú", "Shǐmìsī"):
        print(sample, "->", split(sample), "->", reading_of(sample))
