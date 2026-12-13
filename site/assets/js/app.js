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

  /* Must match speak_svg()/speak_button() in build.py byte for byte, so a
     server-rendered row or card keeps identical markup when JS re-renders it. */
  var SPEAK_SVG =
    '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">' +
    '<path d="M4 9v6h4l5 4V5L8 9H4z" fill="currentColor"/>' +
    '<path d="M16 8.5a4.5 4.5 0 0 1 0 7" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>' +
    '<path d="M18.5 6a8 8 0 0 1 0 12" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>';

  function speakBtn(urls, name) {
    if (!urls || !urls.length) return "";
    return '<button class="speak" type="button" aria-label="Play pronunciation of ' +
      esc(name) + '" data-speak="' + esc(urls.join("|")) + '">' + SPEAK_SVG + "</button>";
  }

  /* Must match GENDER_CLASS / gender_span() in build.py byte for byte. */
  var GENDER_CLASS = {
    Female: "gender-female",
    Male: "gender-male",
    Unisex: "gender-unisex",
    Nonbinary: "gender-nonbinary"
  };

  function genderSpan(label) {
    if (!label) return "";
    return '<span class="gender ' + GENDER_CLASS[label] + '">' + esc(label) + "</span>";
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
        genderSpan(o.gender) +
        '<button class="copy" type="button" aria-label="Copy name" data-copy="' +
          esc(o.copy || o.name) + '">Copy</button>' +
        '<span class="nm">' + esc(o.name) + "</span>" +
        '<span class="rm">' + speakBtn(o.speak, o.name) + esc(o.roman) + "</span>" +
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
        '<span class="py">' + esc(o.pinyin) + "</span>" +
        speakBtn(o.au ? [o.au] : null, o.hanzi) +
        genderSpan(o.gender) + "</span>" +
        '<span class="gl">' + esc(o.meaning) + "</span>" +
        '<span class="rk">' + (o.rank ? "#" + o.rank : esc(o.rarity || "")) + "</span>" +
      "</div>"
    );
  }

  /* The nonbinary list carries two extra fields, so its row differs from the
     CJK rows: the usage class sits beside the reading, and the third column
     holds the lean above the commonness. Must match nb_rows() in build.py. */
  function nbRow(o) {
    return el(
      '<div class="row row-nb">' +
        '<span class="cell"><span class="han">' + esc(o.hanzi) + "</span>" +
        '<span class="py">' + esc(o.pinyin) + " · " + esc(o.style) + "</span>" +
        genderSpan(o.gender) + "</span>" +
        '<span class="gl">' + esc(o.meaning) + "</span>" +
        '<span class="rk"><span class="rk-lean">' + esc(o.lean) + "</span>" +
        '<span class="rk-n">' + esc(o.common) + "</span></span>" +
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
        rarity: g.rarity,
        gender: g.gender,
        speak: [s.au, g.au].filter(Boolean)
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
        rarity: g.rarity,
        gender: g.gender,
        speak: [s.au, g.au].filter(Boolean)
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
        rarity: g.rarity,
        gender: g.gender,
        speak: [s.au, g.au].filter(Boolean)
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
      return { hanzi: x.hanzi, pinyin: x.pinyin, meaning: x.meaning, rarity: x.rarity, rank: x.rank, au: x.au };
    });
    else if (cfg.source === "cn-given") source = DB.chinese[cfg.gender === "male" ? "male" : "female"].map(function (x) {
      return { hanzi: x.hanzi, pinyin: x.pinyin, meaning: x.meaning, rarity: x.rarity, rank: null, au: x.au, gender: x.gender };
    });
    else if (cfg.source === "jp-given") source = DB.japanese[cfg.gender === "male" ? "male" : "female"].map(function (x) {
      return { hanzi: x.kanji, pinyin: x.romaji, meaning: x.meaning, rarity: x.rarity, rank: null, au: x.au, gender: x.gender };
    });
    else if (cfg.source === "kr-given") source = DB.korean[cfg.gender === "male" ? "male" : "female"].map(function (x) {
      return { hanzi: x.hangul, pinyin: x.roman, meaning: x.meaning, rarity: x.rarity, rank: null, au: x.au, gender: x.gender };
    });
    else if (cfg.source === "nb") source = DB.nb.map(function (x) {
      return { hanzi: x.name, pinyin: x.say, meaning: x.meaning + " — " + x.origin,
               lean: x.lean, style: x.style, common: x.common, gender: x.gender,
               initial: x.name.charAt(0).toUpperCase() };
    });
    else if (cfg.source === "shelf") source = DB.shelf.map(function (x) {
      return { hanzi: x.name, pinyin: x.origin || "", meaning: x.note, rarity: x.vibe, rank: null };
    });
    else source = DB.japanese.surnames.map(function (x) {
      return { hanzi: x.kanji, pinyin: x.romaji, meaning: x.meaning, rarity: x.rarity, rank: null, au: x.au };
    });

    var view = { q: "", initial: "any", lean: "all", vibe: "all", sort: "rank", limit: 60 };

    /* The build already wrote the first slice into the HTML. Start the view at
       that length so the first render reproduces it instead of collapsing the
       list under the reader. */
    var ssr = parseInt(box.getAttribute("data-ssr") || "0", 10);
    if (ssr > 0) view.limit = ssr;
    /* The English list ships every row, so a filter must not silently drop ten
       of them behind "Show more"; the other lists keep their 60-row page. */
    var resetLimit = cfg.source === "nb" ? source.length : 60;

    function render() {
      var items = source.filter(function (x) {
        if (view.lean !== "all" && x.lean !== view.lean) return false;
        if (view.vibe !== "all" && x.rarity !== view.vibe) return false;
        if (view.initial !== "any" && (x.initial || initialOf(x.pinyin)) !== view.initial) return false;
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
      fillResults(box, shown, cfg.source === "nb" ? nbRow : listRow);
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
        view.limit = resetLimit;
        render();
      });
    }

    var letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ".split("");
    chipGroup("initial", [{ value: "any", label: "All" }].concat(letters.map(function (l) {
      return { value: l, label: l };
    })), "any", function (v) { view.initial = v; view.limit = resetLimit; render(); });

    /* Only the Elf on the Shelf list has a meaningful "who is it for" split;
       the letter row above is pointless there, so the page ships one or the
       other and this wires whichever exists. */
    chipGroup("vibe", [
      { value: "all", label: "All" },
      { value: "boy", label: "Boy" },
      { value: "girl", label: "Girl" },
      { value: "any", label: "Either" }
    ], "all", function (v) { view.vibe = v; view.limit = resetLimit; render(); });

    chipGroup("lean", [
      { value: "all", label: "All" },
      { value: "neutral", label: "Neutral" },
      { value: "masculine", label: "Masculine" },
      { value: "feminine", label: "Feminine" }
    ], "all", function (v) { view.lean = v; view.limit = resetLimit; render(); });

    chipGroup("sort", [
      { value: "rank", label: "By frequency" },
      { value: "pinyin", label: "By pinyin" }
    ], "rank", function (v) { view.sort = v; view.limit = resetLimit; render(); });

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
      // A gendered generator page (e.g. /japanese-girl-name-generator/) passes a
      // preset in modecfg; the main generators leave it undefined and start on Any.
      var presetGender = cfg.gender || "any";
      state.cfg = { gender: presetGender, rarity: "any", family: "high", count: cfg.count || 12 };

      // Korean searches use male and female; Chinese and Japanese use girl and boy.
      var gendered = cfg.mode === "kr-full";
      chipGroup("gender", [
        { value: "any", label: "Any" },
        { value: "female", label: gendered ? "Female" : "Girl" },
        { value: "male", label: gendered ? "Male" : "Boy" }
      ], presetGender, function (v) { state.cfg.gender = v; run(); });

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

  /* ---------- pronunciation audio ----------
     One delegated listener covers build-time rows/cards and anything generated
     later, so no per-node binding is needed. A generated full name is two clips
     (surname, then given): both preload in parallel and chain on `ended`, which
     keeps the join close to gapless. The pinyin text stays the no-JS reading. */
  (function () {
    var currentBtn = null;
    var tracks = [];

    function reset() {
      tracks.forEach(function (a) {
        a.onended = null; a.onerror = null;
        a.pause(); a.src = "";
      });
      tracks = [];
      if (currentBtn) {
        currentBtn.classList.remove("is-playing");
        currentBtn.removeAttribute("aria-pressed");
        currentBtn = null;
      }
    }

    function play(btn, urls) {
      reset();
      currentBtn = btn;
      btn.classList.add("is-playing");
      btn.setAttribute("aria-pressed", "true");
      tracks = urls.map(function (u) {
        var a = new Audio(u);
        a.preload = "auto";
        return a;
      });
      var finished = false;
      function done() {
        if (finished) return;
        finished = true;
        if (currentBtn === btn) reset();
      }
      tracks.forEach(function (a, i) {
        a.addEventListener("ended", function () {
          if (i + 1 < tracks.length) tracks[i + 1].play().catch(done);
          else done();
        });
        a.addEventListener("error", done);
      });
      tracks[0].play().catch(done);
    }

    document.addEventListener("click", function (e) {
      var t = e.target;
      var btn = t && t.closest ? t.closest(".speak") : null;
      if (!btn) return;
      var urls = (btn.getAttribute("data-speak") || "").split("|").filter(Boolean);
      if (!urls.length) return;
      if (currentBtn === btn) { reset(); return; }
      play(btn, urls);
    });
  })();

  /* Top-nav disclosures. The <details> elements are fully functional without
     this script; it only adds the desktop niceties: one menu open at a time,
     close on outside click and close on Escape. Nothing here builds content. */
  (function () {
    var nav = document.querySelector(".topnav");
    if (!nav) return;
    var drops = Array.prototype.slice.call(nav.querySelectorAll(".nav-drop"));
    if (!drops.length) return;
    drops.forEach(function (d) {
      d.addEventListener("toggle", function () {
        if (d.open) drops.forEach(function (other) { if (other !== d) other.open = false; });
      });
    });
    document.addEventListener("click", function (e) {
      if (!nav.contains(e.target)) drops.forEach(function (d) { d.open = false; });
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" || e.key === "Esc") drops.forEach(function (d) { d.open = false; });
    });
  })();

  window.NF = { init: init };
})();
