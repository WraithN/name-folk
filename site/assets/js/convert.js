/* convert.js — Latin name to katakana, in the browser.
 *
 * Two layers, in this order:
 *   1. a dictionary of the names people actually type, hand-checked against
 *      real Japanese usage (Michael -> マイケル, not ミチャエル);
 *   2. a rule engine for everything else, labelled as approximate because it is.
 *
 * Nothing leaves the page. No API, no key, no cost, and the same input always
 * gives the same output — which is the point: a name you cannot reproduce is
 * not a name you can put on a form.
 */
(function () {
  "use strict";

  var dict = {};
  var payload = document.getElementById("nf-kana");
  if (payload) {
    try {
      JSON.parse(payload.textContent).forEach(function (x) {
        dict[x.latin.toLowerCase()] = x.kana;
      });
    } catch (e) { /* dictionary missing: rule engine only */ }
  }

  var VOWEL = { a: "ア", i: "イ", u: "ウ", e: "エ", o: "オ" };

  var CV = {
    k: { a: "カ", i: "キ", u: "ク", e: "ケ", o: "コ" },
    g: { a: "ガ", i: "ギ", u: "グ", e: "ゲ", o: "ゴ" },
    s: { a: "サ", i: "シ", u: "ス", e: "セ", o: "ソ" },
    z: { a: "ザ", i: "ジ", u: "ズ", e: "ゼ", o: "ゾ" },
    t: { a: "タ", i: "ティ", u: "トゥ", e: "テ", o: "ト" },
    d: { a: "ダ", i: "ディ", u: "ドゥ", e: "デ", o: "ド" },
    n: { a: "ナ", i: "ニ", u: "ヌ", e: "ネ", o: "ノ" },
    h: { a: "ハ", i: "ヒ", u: "フ", e: "ヘ", o: "ホ" },
    b: { a: "バ", i: "ビ", u: "ブ", e: "ベ", o: "ボ" },
    p: { a: "パ", i: "ピ", u: "プ", e: "ペ", o: "ポ" },
    m: { a: "マ", i: "ミ", u: "ム", e: "メ", o: "モ" },
    r: { a: "ラ", i: "リ", u: "ル", e: "レ", o: "ロ" },
    l: { a: "ラ", i: "リ", u: "ル", e: "レ", o: "ロ" },
    w: { a: "ワ", i: "ウィ", u: "ウ", e: "ウェ", o: "ウォ" },
    y: { a: "ヤ", i: "イ", u: "ユ", e: "イェ", o: "ヨ" },
    f: { a: "ファ", i: "フィ", u: "フ", e: "フェ", o: "フォ" },
    v: { a: "ヴァ", i: "ヴィ", u: "ヴ", e: "ヴェ", o: "ヴォ" },
    j: { a: "ジャ", i: "ジ", u: "ジュ", e: "ジェ", o: "ジョ" },
    c: { a: "カ", i: "シ", u: "ク", e: "セ", o: "コ" },
    q: { a: "クア", i: "クイ", u: "ク", e: "クエ", o: "クオ" },
    x: { a: "ザ", i: "シ", u: "クス", e: "セ", o: "ゾ" }
  };

  /* Three letters that a consonant+vowel table would get wrong. */
  var TRI = {
    sha: "シャ", shi: "シ", shu: "シュ", she: "シェ", sho: "ショ",
    cha: "チャ", chi: "チ", chu: "チュ", che: "チェ", cho: "チョ",
    tha: "サ", thi: "シ", thu: "ス", the: "セ", tho: "ソ",
    pha: "ファ", phi: "フィ", phu: "フ", phe: "フェ", pho: "フォ",
    wha: "ワ", whi: "ウィ", whu: "ウ", whe: "ウェ", who: "フ",
    qua: "クア", qui: "クイ", que: "クエ", quo: "クオ",
    tsu: "ツ", dzu: "ズ"
  };

  var DOUBLE = "bcdfgklmnprstvz";

  /* A consonant with no vowel after it still has to become something sayable.
     ッ is a doubling mark, not a vowel-less consonant, so appending it produced
     "ッビッニエッ" for Zbigniew. These are the kana Japanese actually reaches for
     when a foreign cluster has no matching syllable. */
  var DEFAULT = {
    b: "ブ", c: "ク", d: "ド", f: "フ", g: "グ", h: "フ", j: "ジ", k: "ク",
    l: "ル", m: "ム", n: "ン", p: "プ", q: "ク", r: "ル", s: "ス", t: "ト",
    v: "ヴ", w: "ウ", x: "クス", y: "イ", z: "ズ"
  };

  function rule(word) {
    var s = word.toLowerCase().replace(/[^a-z]/g, "");
    var out = "";
    var i = 0;
    while (i < s.length) {
      var three = s.substr(i, 3);
      var two = s.substr(i, 2);
      var one = s[i];
      var next = s[i + 1] || "";

      if (two === "ck") { out += "ッ"; i += 1; continue; }
      if (one === next && DOUBLE.indexOf(one) !== -1 && /[aeiouy]/.test(s[i + 2] || "")) {
        out += "ッ";
        i += 1;
        continue;
      }
      if (TRI[three]) { out += TRI[three]; i += 3; continue; }
      if (CV[one] && CV[one][next]) { out += CV[one][next]; i += 2; continue; }
      if (VOWEL[one]) { out += VOWEL[one]; i += 1; continue; }
      if (one === "n") { out += "ン"; i += 1; continue; }
      if (one === "r") { out += "ー"; i += 1; continue; }
      if (DEFAULT[one]) { out += DEFAULT[one]; i += 1; continue; }
      i += 1;
    }
    return out.replace(/ッッ+/g, "ッ");
  }

  function convertName(raw) {
    var words = raw.trim().split(/\s+/).filter(Boolean);
    var parts = [];
    var fromDict = 0;
    words.forEach(function (w) {
      var hit = dict[w.toLowerCase().replace(/[^a-z]/g, "")];
      if (hit) { parts.push(hit); fromDict += 1; }
      else { parts.push(rule(w)); }
    });
    return { kana: parts.join(" "), known: fromDict === words.length && words.length > 0 };
  }

  var form = document.getElementById("convert-form");
  if (!form) return;
  var input = document.getElementById("latin-name");
  var out = document.querySelector("[data-kana]");
  var status = document.getElementById("convert-status");
  var copy = document.getElementById("convert-copy");

  function run(e) {
    if (e) e.preventDefault();
    var value = input.value.trim();
    if (!value) return;
    var r = convertName(value);
    out.textContent = r.kana || "—";
    if (status) {
      status.textContent = r.known
        ? "From the checked list — this is the spelling Japanese uses."
        : "Rule-generated from the sounds. Close, not authoritative: ask a speaker before you print it.";
    }
  }

  form.addEventListener("submit", run);
  input.addEventListener("input", run);
  if (copy) {
    copy.addEventListener("click", function () {
      var text = out.textContent.trim();
      if (!text || text === "—") return;
      if (navigator.clipboard) navigator.clipboard.writeText(text);
      copy.textContent = "Copied";
      setTimeout(function () { copy.textContent = "Copy"; }, 1200);
    });
  }
})();
