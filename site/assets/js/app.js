/* Namefolk — generator engine.
   No build step, no framework. Names come from the local library (db.js), never from a network call. */

(function () {
  "use strict";

  var DB = window.NF_DB || {};
  var state = {};

  /* ---------- helpers ---------- */

  function stripped(s) {
    if (!s) return "";
    return s
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/ǚ|ü|Ü/g, "u");
  }

  function initialOf(pinyin) {
    var s = stripped(pinyin).trim();
    return s ? s.charAt(0).toUpperCase() : "#";
  }

  function weightOf(item) {
    if (item.rarity === "rare") return 1;
    if (item.rarity === "mid") return 2;
    return 4;
  }

  function weightedPick(pool) {
    var total = 0, i;
    for (i = 0; i < pool.length; i++) total += weightOf(pool[i]);
    var r = Math.random() * total;
    for (i = 0; i < pool.length; i++) {
      r -= weightOf(pool[i]);
      if (r <= 0) return pool[i];
    }
    return pool[pool.length - 1];
  }

  function filterByRarity(pool, rarity) {
    if (!rarity || rarity === "any") return pool;
    return pool.filter(function (x) { return x.rarity === rarity; });
  }

  function matches(item, q) {
    if (!q) return true;
    var qq = q.toLowerCase();
    var hay = [
      item.hanzi, item.kanji, item.syl, item.pinyin, item.romaji,
      stripped(item.pinyin || ""), stripped(item.romaji || ""), item.meaning
    ].filter(Boolean).join(" ").toLowerCase();
    return hay.indexOf(qq) !== -1;
  }

  function el(html) {
    var d = document.createElement("div");
    d.innerHTML = html.trim();
    return d.firstElementChild;
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  function copyText(text, btn) {
    var done = function () {
      var old = btn.textContent;
      btn.textContent = "Copied";
      setTimeout(function () { btn.textContent = old; }, 1200);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () { fallback(); });
    } else {
      fallback();
    }
    function fallback() {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); done(); } catch (e) { /* silent */ }
      document.body.removeChild(ta);
    }
  }

  /* ---------- rendering ---------- */

  function nameCard(o) {
    var tags = (o.tags || []).slice(0, 3).map(function (t) {
      return '<span class="tag">' + esc(t) + "</span>";
    }).join("");
    var node = el(
      '<article class="namecard">' +
        '<button class="copy" type="button" aria-label="Copy name" data-copy="' +
          esc(o.copy || o.name) + '">Copy</button>' +
        '<span class="nm">' + esc(o.name) + "</span>" +
        '<span class="rm">' + esc(o.roman) + "</span>" +
        '<span class="mn">' + esc(o.meaning) + "</span>" +
        '<span class="tags">' + tags + "</span>" +
      "</article>"
    );
    node.querySelector(".copy").addEventListener("click", function (e) {
      copyText(o.copy || o.name, e.currentTarget);
    });
    return node;
  }

  /* Cards rendered at build time have no listeners yet; bind them in place so a
     server-rendered page behaves like a generated one from the first click. */
  function bindCopies(root) {
    Array.prototype.forEach.call(root.querySelectorAll(".namecard .copy"), function (btn) {
      if (btn.getAttribute("data-bound")) return;
      btn.setAttribute("data-bound", "1");
      btn.addEventListener("click", function (e) {
        copyText(btn.getAttribute("data-copy") || "", e.currentTarget);
      });
    });
  }

  function initialItems() {
    var el = document.getElementById("nf-initial");
    if (!el) return null;
    try {
      var data = JSON.parse(el.textContent);
      return data && data.length ? data : null;
    } catch (e) { return null; }
  }

  function listRow(o) {
    return el(
      '<div class="row">' +
        '<span class="cell"><span class="han">' + esc(o.hanzi) + "</span>" +
        '<span class="py">' + esc(o.pinyin) + "</span></span>" +
        '<span class="gl">' + esc(o.meaning) + "</span>" +
        '<span class="rk">' + (o.rank ? "#" + o.rank : esc(o.rarity || "")) + "</span>" +
      "</div>"
    );
  }

  function fillResults(box, items, builder) {
    box.innerHTML = "";
    if (!items.length) {
      box.appendChild(el('<p class="empty">No match. Try a shorter word, or clear the filters.</p>'));
      return;
    }
    items.forEach(function (o) { box.appendChild(builder(o)); });
  }

  /* Tell review.js which name is on screen. Cheap, and silent when no one listens. */
  function announce(list, culture) {
    try {
      document.dispatchEvent(new CustomEvent("nf:results", {
        detail: {
          name: (list[0] && list[0].name) || "",
          count: list.length,
          culture: culture
        }
      }));
    } catch (e) { /* old browser: the review block keeps its default wording */ }
  }

  function chipGroup(name, options, current, onChange) {
    var wrap = document.querySelector('[data-chips="' + name + '"]');
    if (!wrap) return;
    wrap.innerHTML = "";
    options.forEach(function (opt) {
      var b = el('<button class="chip" type="button" aria-pressed="' +
        (opt.value === current ? "true" : "false") + '">' + esc(opt.label) + "</button>");
      b.addEventListener("click", function () {
        wrap.querySelectorAll(".chip").forEach(function (c) { c.setAttribute("aria-pressed", "false"); });
        b.setAttribute("aria-pressed", "true");
        onChange(opt.value);
      });
      wrap.appendChild(b);
    });
  }

  /* ---------- generators ---------- */

  function chineseFull(cfg) {
    var zh = DB.chinese;
    var rarity = cfg.rarity || "any";
    var gender = cfg.gender || "any";
    var givenPool = gender === "female" ? zh.female : gender === "male" ? zh.male : zh.female.concat(zh.male);
    var surnames = filterByRarity(zh.surnames, rarity);
    var givens = filterByRarity(givenPool, rarity);
    var out = [], seen = {};
    var max = cfg.count || 10;
    while (out.length < max && Object.keys(seen).length < surnames.length * Math.min(givens.length, 200)) {
      var s = weightedPick(surnames);
      var g = weightedPick(givens);
      var full = s.hanzi + g.hanzi;
      if (seen[full]) continue;
      seen[full] = 1;
      out.push({
        name: full,
        roman: s.pinyin + " " + g.pinyin,
        meaning: g.meaning,
        tags: (g.tags || []).slice(0, 3),
        copy: full + " (" + s.pinyin + " " + g.pinyin + ")",
        rarity: g.rarity
      });
    }
    return out;
  }

  function koreanFull(cfg) {
    var ko = DB.korean;
    var rarity = cfg.rarity || "any";
    var gender = cfg.gender || "any";
    var givenPool = gender === "female" ? ko.female : gender === "male" ? ko.male : ko.female.concat(ko.male);
    var givens = givenPool.filter(function (x) { return rarity === "any" || x.rarity === rarity; });
    var surnames = ko.surnames;
    var pool = givens.length ? givens : givenPool;
    var out = [], seen = {}, max = cfg.count || 12;
    while (out.length < max && Object.keys(seen).length < 400) {
      var s = surnames[Math.floor(Math.random() * surnames.length)];
      var g = pool[Math.floor(Math.random() * pool.length)];
      var full = s.hangul + g.hangul;
      if (seen[full]) continue;
      seen[full] = 1;
      out.push({
        name: full,
        roman: s.roman + " " + g.roman,
        meaning: g.meaning,
        tags: (g.tags || []).slice(0, 3),
        copy: full + " (" + s.roman + " " + g.roman + ")",
        rarity: g.rarity
      });
    }
    return out;
  }

  function japaneseFull(cfg) {
    var ja = DB.japanese;
    var rarity = cfg.rarity || "any";
    var gender = cfg.gender || "any";
    var givenPool = gender === "female" ? ja.female : gender === "male" ? ja.male : ja.female.concat(ja.male);
    var surnames = filterByRarity(ja.surnames, rarity);
    var givens = filterByRarity(givenPool, rarity);
    var out = [], seen = {}, max = cfg.count || 10;
    while (out.length < max && Object.keys(seen).length < 400) {
      var s = weightedPick(surnames);
      var g = weightedPick(givens);
      var romaji = s.romaji + " " + g.romaji;
      if (seen[romaji]) continue;
      seen[romaji] = 1;
      out.push({
        name: s.kanji + g.kanji,
        roman: romaji,
        meaning: g.meaning,
        tags: (g.tags || []).slice(0, 3),
        copy: s.kanji + g.kanji + " (" + romaji + ")",
        rarity: g.rarity
      });
    }
    return out;
  }

  var BRIDGE = { high: "l", wood: "r", dark: "l", sea: "n" };

  function elfName(family) {
    var pre = family.prefixes[Math.floor(Math.random() * family.prefixes.length)];
    var suf = family.suffixes[Math.floor(Math.random() * family.suffixes.length)];
    var a = pre.syl.toLowerCase();
    var b = suf.syl;
    var last = a.slice(-1);
    var first = b.charAt(0).toLowerCase();
    var vowels = "aeiouy";
    var body;

    if (last === first) {
      body = a + b.slice(1);                                  // Syl + lyth -> Syll yth, drop the doubled letter
    } else if (b.length > 2 && a.slice(-2) === b.slice(0, 2).toLowerCase()) {
      body = a + b.slice(2);                                  // Ith + thil -> Ithil, drop the doubled pair
    } else if (vowels.indexOf(last) !== -1 && vowels.indexOf(first) !== -1) {
      body = a + (BRIDGE[family.id] || "l") + b;              // vowel + vowel needs a consonant between them
    } else {
      body = a + b;
    }
    body = body.charAt(0).toUpperCase() + body.slice(1);

    return {
      name: body,
      roman: family.label,
      meaning: pre.gloss + " · " + suf.gloss,
      tags: [],
      copy: body,
      rarity: "common"
    };
  }

  function elfBatch(cfg) {
    var families = DB.elf.families;
    var fam = families.filter(function (f) { return f.id === (cfg.family || "high"); })[0] || families[0];
    var out = [], seen = {}, max = cfg.count || 12;
    while (out.length < max && Object.keys(seen).length < 600) {
      var n = elfName(fam);
      if (seen[n.name]) continue;
      seen[n.name] = 1;
      out.push(n);
    }
    return out;
  }

  /* ---------- list mode ---------- */

  function listMode(cfg, box) {
    var source;
    if (cfg.source === "cn-surnames") source = DB.chinese.surnames.map(function (x) {
      return { hanzi: x.hanzi, pinyin: x.pinyin, meaning: x.meaning, rarity: x.rarity, rank: x.rank };
    });
    else if (cfg.source === "cn-given") source = DB.chinese[cfg.gender === "male" ? "male" : "female"].map(function (x) {
      return { hanzi: x.hanzi, pinyin: x.pinyin, meaning: x.meaning, rarity: x.rarity, rank: null };
    });
    else if (cfg.source === "jp-given") source = DB.japanese[cfg.gender === "male" ? "male" : "female"].map(function (x) {
      return { hanzi: x.kanji, pinyin: x.romaji, meaning: x.meaning, rarity: x.rarity, rank: null };
    });
    else if (cfg.source === "kr-given") source = DB.korean[cfg.gender === "male" ? "male" : "female"].map(function (x) {
      return { hanzi: x.hangul, pinyin: x.roman, meaning: x.meaning, rarity: x.rarity, rank: null };
    });
    else if (cfg.source === "shelf") source = DB.shelf.map(function (x) {
      return { hanzi: x.name, pinyin: x.origin || "", meaning: x.note, rarity: x.vibe, rank: null };
    });
    else source = DB.japanese.surnames.map(function (x) {
      return { hanzi: x.kanji, pinyin: x.romaji, meaning: x.meaning, rarity: x.rarity, rank: null };
    });

    var view = { q: "", initial: "any", vibe: "all", sort: "rank", limit: 60 };

    /* The build already wrote the first slice into the HTML. Start the view at
       that length so the first render reproduces it instead of collapsing the
       list under the reader. */
    var ssr = parseInt(box.getAttribute("data-ssr") || "0", 10);
    if (ssr > 0) view.limit = ssr;

    function render() {
      var items = source.filter(function (x) {
        if (view.vibe !== "all" && x.rarity !== view.vibe) return false;
        if (view.initial !== "any" && initialOf(x.pinyin) !== view.initial) return false;
        return matches(x, view.q);
      });
      if (view.sort === "pinyin") {
        // Tone marks are ignored for ordering: Wáng and Wāng sit together, as
        // they do in a Chinese dictionary index.
        items = items.slice().sort(function (a, b) {
          return stripped(a.pinyin).toLowerCase() < stripped(b.pinyin).toLowerCase() ? -1 : 1;
        });
      }
      var shown = items.slice(0, view.limit);
      fillResults(box, shown, listRow);
      var more = document.getElementById("more");
      if (more) {
        more.hidden = items.length <= view.limit;
        more.textContent = "Show more (" + (items.length - view.limit) + " left)";
      }
      var tally = document.getElementById("tally");
      if (tally) tally.textContent = items.length + " of " + source.length + " names shown";
    }

    var search = document.getElementById("q");
    if (search) {
      search.addEventListener("input", function () {
        view.q = search.value.trim();
        view.limit = 60;
        render();
      });
    }

    var letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ".split("");
    chipGroup("initial", [{ value: "any", label: "All" }].concat(letters.map(function (l) {
      return { value: l, label: l };
    })), "any", function (v) { view.initial = v; view.limit = 60; render(); });

    /* Only the Elf on the Shelf list has a meaningful "who is it for" split;
       the letter row above is pointless there, so the page ships one or the
       other and this wires whichever exists. */
    chipGroup("vibe", [
      { value: "all", label: "All" },
      { value: "boy", label: "Boy" },
      { value: "girl", label: "Girl" },
      { value: "any", label: "Either" }
    ], "all", function (v) { view.vibe = v; view.limit = 60; render(); });

    chipGroup("sort", [
      { value: "rank", label: "By frequency" },
      { value: "pinyin", label: "By pinyin" }
    ], "rank", function (v) { view.sort = v; view.limit = 60; render(); });

    var more = document.getElementById("more");
    if (more) more.addEventListener("click", function () { view.limit += 60; render(); });

    render();
  }

  /* ---------- wiring ---------- */

  function init(cfg) {
    cfg = cfg || {};
    var box = document.getElementById("results");
    if (!box) return;

    if (cfg.mode === "cn-full" || cfg.mode === "jp-full" || cfg.mode === "kr-full" || cfg.mode === "elf-gen") {
      state.cfg = { gender: "any", rarity: "any", family: "high", count: cfg.count || 12 };

      // Korean searches use male and female; Chinese and Japanese use girl and boy.
      var gendered = cfg.mode === "kr-full";
      chipGroup("gender", [
        { value: "any", label: "Any" },
        { value: "female", label: gendered ? "Female" : "Girl" },
        { value: "male", label: gendered ? "Male" : "Boy" }
      ], "any", function (v) { state.cfg.gender = v; run(); });

      if (cfg.mode !== "elf-gen") {
        chipGroup("rarity", [
          { value: "any", label: "Any" },
          { value: "common", label: "Common" },
          { value: "rare", label: "Rare" }
        ], "any", function (v) { state.cfg.rarity = v; run(); });
      }

      if (cfg.mode === "elf-gen") {
        chipGroup("family", DB.elf.families.map(function (f) {
          return { value: f.id, label: f.label };
        }), "high", function (v) { state.cfg.family = v; run(); });
      }

      var go = document.getElementById("go");
      if (go) go.addEventListener("click", run);

      var copyAll = document.getElementById("copyall");
      if (copyAll) copyAll.addEventListener("click", function () {
        var names = (state.last || []).map(function (o) { return o.name; }).join(", ");
        if (names) copyText(names, copyAll);
      });

      function run() {
        var list;
        if (cfg.mode === "cn-full") list = chineseFull(state.cfg);
        else if (cfg.mode === "jp-full") list = japaneseFull(state.cfg);
        else if (cfg.mode === "kr-full") list = koreanFull(state.cfg);
        else list = elfBatch(state.cfg);
        state.last = list;
        fillResults(box, list, nameCard);
        var st = document.getElementById("status");
        if (st) st.textContent = list.length + " names · drawn from the local library";
        announce(list, cfg.mode === "cn-full" ? "zh" : cfg.mode === "jp-full" ? "ja" : cfg.mode === "kr-full" ? "ko" : "elf");
      }

      var seeded = initialItems();
      if (seeded) {
        // Built into the HTML: keep it, and wire the copy buttons it shipped with.
        state.last = seeded;
        var st0 = document.getElementById("status");
        if (st0) st0.textContent = seeded.length + " names · drawn from the local library";
        bindCopies(box);
        // Still announce: the interest block reads the name from this event, and
        // it is the top of the funnel — skipping run() must not skip either.
        announce(seeded, cfg.mode === "cn-full" ? "zh" : cfg.mode === "jp-full" ? "ja" : "elf");
      } else {
        run();
      }
      return;
    }

    if (cfg.mode === "list") {
      listMode(cfg, box);
      return;
    }

    if (cfg.mode === "elf-list") {
      var famSel = cfg.family || "all";
      chipGroup("family", [{ value: "all", label: "All families" }].concat(
        DB.elf.families.map(function (f) { return { value: f.id, label: f.label }; })
      ), famSel, function (v) { famSel = v; runList(); });

      function runList() {
        var total = cfg.count || 24;
        var list;
        var famLabel = "four syllable families";
        if (famSel === "all") {
          var fams = DB.elf.families;
          var per = Math.ceil(total / fams.length);
          list = [];
          fams.forEach(function (f) {
            list = list.concat(elfBatch({ family: f.id, count: per }));
          });
          list = list.slice(0, total);
        } else {
          list = elfBatch({ family: famSel, count: total });
          DB.elf.families.forEach(function (f) {
            if (f.id === famSel) famLabel = f.label.toLowerCase();
          });
        }
        state.last = list;
        fillResults(box, list, nameCard);
        var st = document.getElementById("status");
        if (st) st.textContent = list.length + " names · " + famLabel;
        announce(list, "elf");
      }

      var copyAllElf = document.getElementById("copyall");
      if (copyAllElf) copyAllElf.addEventListener("click", function () {
        var names = (state.last || []).map(function (o) { return o.name; }).join(", ");
        if (names) copyText(names, copyAllElf);
      });

      var seededElf = initialItems();
      if (seededElf) {
        state.last = seededElf;
        var famLabel = famSel === "all" ? "all four families" : famSel + " elf";
        var stElf = document.getElementById("status");
        if (stElf) stElf.textContent = seededElf.length + " names · " + famLabel;
        bindCopies(box);
        announce(seededElf, "elf");
      } else {
        runList();
      }
    }
  }

  window.NF = { init: init };
})();
