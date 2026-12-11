/* ai.js — the brief form for /ai-name-generator/.
 *
 * The page has two modes and says which one it is in:
 *
 *   model  — POST /api/name. The server sends the brief and a numbered
 *            candidate list to a model, gets indices back, and returns names
 *            rebuilt from the library. Nothing here trusts model text as markup;
 *            every string is inserted with textContent.
 *   library— when the endpoint answers 503 (no key configured), 429, 404 or
 *            anything else, the same library file is picked locally by tag and
 *            the panel says so. The names are still real; the reading of the
 *            brief is what is missing.
 *
 * That fallback is the reason this feature can ship before a key exists, and it
 * is labelled rather than passed off as the model.
 */
(function () {
  "use strict";

  var form = document.querySelector("[data-ai-form]");
  if (!form) return;

  var results = document.getElementById("ai-results");
  var status = document.getElementById("ai-status");
  var submit = form.querySelector('button[type="submit"]');
  var genderChips = form.querySelectorAll('[data-chips="ai-gender"] .chip');
  var tagChips = form.querySelectorAll("[data-ai-tag]");
  var libraryURL = form.getAttribute("data-library") || "assets/data/library.json";
  var library = null;
  var busy = false;

  function selectedGender() {
    for (var i = 0; i < genderChips.length; i++) {
      if (genderChips[i].getAttribute("aria-pressed") === "true") {
        return genderChips[i].getAttribute("data-value") || "any";
      }
    }
    return "any";
  }

  function selectedTags() {
    var out = [];
    Array.prototype.forEach.call(tagChips, function (chip) {
      if (chip.getAttribute("aria-pressed") === "true") out.push(chip.getAttribute("data-ai-tag"));
    });
    return out;
  }

  function setStatus(text) {
    if (status) status.textContent = text;
  }

  function payload() {
    return {
      name: (form.querySelector("#ai-name") || {}).value || "",
      culture: (form.querySelector("#ai-culture") || {}).value || "chinese",
      gender: selectedGender(),
      tags: selectedTags(),
      brief: (form.querySelector("#ai-brief") || {}).value || "",
      company: ""
    };
  }

  // ---- rendering ----------------------------------------------------------

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function card(item) {
    var art = el("article", "namecard namecard-ai");
    var copy = el("button", "copy", "Copy");
    copy.type = "button";
    copy.setAttribute("aria-label", "Copy name");
    copy.setAttribute("data-copy", item.name);
    art.appendChild(copy);
    art.appendChild(el("span", "nm", item.name));
    art.appendChild(el("span", "rm", item.roman || ""));
    art.appendChild(el("span", "mn", item.meaning || ""));
    if (item.why) art.appendChild(el("span", "why", item.why));
    if (item.tags && item.tags.length) {
      var tags = el("span", "tags");
      item.tags.slice(0, 4).forEach(function (t) { tags.appendChild(el("span", "tag", t)); });
      art.appendChild(tags);
    }
    return art;
  }

  function render(names, note, banner) {
    results.textContent = "";
    if (banner) results.appendChild(el("p", "ai-banner", banner));
    names.forEach(function (n) { results.appendChild(card(n)); });
    if (note) results.appendChild(el("p", "ai-note", note));
    var actions = el("div", "ai-actions");
    var again = el("button", "btn btn-ghost", "Try a different brief");
    again.type = "button";
    again.addEventListener("click", function () {
      form.querySelector("#ai-brief").focus();
      form.scrollIntoView({ block: "center" });
    });
    actions.appendChild(again);
    results.appendChild(actions);
  }

  function fail(message) {
    results.textContent = "";
    results.appendChild(el("p", "ai-banner", message));
  }

  // ---- local library mode -------------------------------------------------

  function loadLibrary() {
    if (library) return Promise.resolve(library);
    return fetch(libraryURL, { credentials: "omit" })
      .then(function (r) { if (!r.ok) throw new Error("library"); return r.json(); })
      .then(function (data) { library = data; return data; });
  }

  function tagMatches(lib, tags) {
    var set = {};
    tags.forEach(function (id) {
      var row = (lib.tags || []).filter(function (t) { return t.id === id; })[0];
      (row ? row.matches : []).forEach(function (t) { set[t] = 1; });
    });
    return set;
  }

  function hash(str) {
    var h = 0;
    for (var i = 0; i < str.length; i++) h = (h * 31 + str.charCodeAt(i)) | 0;
    return Math.abs(h);
  }

  function localPick(lib, opts) {
    var culture = lib.cultures[opts.culture] || lib.cultures.chinese;
    var out = [];

    if (opts.culture === "elf") {
      var fams = culture.families;
      var seed = hash(opts.brief + opts.name + Date.now());
      for (var i = 0; i < 5 && fams.length; i++) {
        var fam = fams[(seed + i) % fams.length];
        var pre = fam.prefixes[(seed + i * 3) % fam.prefixes.length];
        var suf = fam.suffixes[(seed + i * 7) % fam.suffixes.length];
        out.push({
          name: pre.syl + suf.syl,
          roman: fam.label,
          meaning: pre.gloss + " · " + suf.gloss,
          why: "Library pick — " + fam.label.toLowerCase() + ": " + pre.gloss + " + " + suf.gloss,
          tags: [fam.id]
        });
      }
      return out;
    }

    var want = tagMatches(lib, opts.tags);
    var pool = culture.given.filter(function (g) {
      return opts.gender === "any" || g.gender === opts.gender;
    });
    if (pool.length < 10) pool = culture.given.slice();

    var scored = pool.map(function (g, i) {
      var score = 0;
      (g.tags || []).forEach(function (t) { if (want[t]) score += 2; });
      if (opts.tags.indexOf("rare") !== -1 && g.rarity === "rare") score += 2;
      if (opts.tags.indexOf("short") !== -1 && Array.from(g.name).length <= 2) score += 2;
      return { g: g, i: i, score: score };
    });
    scored.sort(function (a, b) { return (b.score - a.score) || (a.i - b.i); });

    var seed = hash(opts.brief + opts.name + Date.now());
    for (var k = 0; k < 5 && k < scored.length; k++) {
      var g = scored[k].g;
      var s = culture.surnames[(seed + k * 7) % culture.surnames.length];
      out.push({
        name: s.name + g.name,
        roman: s.roman + " " + g.roman,
        meaning: g.meaning,
        why: "Library pick — " + (g.tags && g.tags.length ? g.tags.slice(0, 2).join(" + ") : "closest match"),
        tags: g.tags || []
      });
    }
    return out;
  }

  function fallback(opts, reason) {
    loadLibrary().then(function (lib) {
      var names = localPick(lib, opts);
      render(names, null,
        reason + " These are library picks sorted by tag — the brief was not read by a model.");
      setStatus("Library mode");
    }).catch(function () {
      fail("The library could not be loaded. The generator pages still work without JavaScript.");
      setStatus("Unavailable");
    });
  }

  // ---- the request --------------------------------------------------------

  function send(opts) {
    var body = JSON.stringify(opts);
    return fetch(form.getAttribute("action") || "api/name", {
      method: "POST",
      headers: { "content-type": "application/json" },
      credentials: "omit",
      body: body
    }).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (data) {
        return { ok: res.ok, status: res.status, data: data };
      });
    });
  }

  function run() {
    if (busy) return;
    busy = true;
    var opts = payload();
    if (submit) submit.disabled = true;
    setStatus("Reading your brief…");
    results.textContent = "";
    results.appendChild(el("p", "ai-spin", "Reading the brief and checking the library…"));

    send(opts).then(function (r) {
      if (r.ok && r.data && r.data.ok && r.data.names && r.data.names.length) {
        render(r.data.names, r.data.note, "");
        setStatus(r.data.names.length + " names");
      } else if (r.data && (r.data.error === "rate_limited")) {
        fallback(opts, "You have used today's twelve requests.");
      } else if (r.data && (r.data.error === "ai_unconfigured")) {
        fallback(opts, "The model is not configured on this deployment.");
      } else {
        fallback(opts, "The model did not answer this time.");
      }
    }).catch(function () {
      fallback(opts, "The model could not be reached.");
    }).then(function () {
      busy = false;
      if (submit) submit.disabled = false;
    });
  }

  // ---- wiring -------------------------------------------------------------

  Array.prototype.forEach.call(genderChips, function (chip) {
    chip.addEventListener("click", function () {
      Array.prototype.forEach.call(genderChips, function (other) {
        other.setAttribute("aria-pressed", other === chip ? "true" : "false");
      });
    });
  });

  Array.prototype.forEach.call(tagChips, function (chip) {
    chip.addEventListener("click", function () {
      chip.setAttribute("aria-pressed", chip.getAttribute("aria-pressed") === "true" ? "false" : "true");
    });
  });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    run();
  });

  document.addEventListener("click", function (e) {
    var btn = e.target && e.target.closest ? e.target.closest("[data-copy]") : null;
    if (!btn) return;
    var text = btn.getAttribute("data-copy");
    if (!navigator.clipboard || !text) return;
    navigator.clipboard.writeText(text).then(function () {
      var was = btn.textContent;
      btn.textContent = "Copied";
      setTimeout(function () { btn.textContent = was; }, 1200);
    }).catch(function () {});
  });
})();
