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
  var tagGroups = form.querySelectorAll("[data-ai-tags]");
  var cultureSelect = form.querySelector("#ai-culture");
  var genderField = form.querySelector("[data-ai-gender]");
  var libraryURL = form.getAttribute("data-library") || "assets/data/library.json";
  var library = null;
  var busy = false;

  // The share links point at the page, never at a per-choice URL: there is no
  // server-side state for a shortlist, and a share that encoded the chosen name
  // would be a claim the page cannot re-show. Resolved at init so the token is
  // already absolute by the time a card is chosen.
  var SHARE_URL = (form.getAttribute("data-share-url") || "") || location.href.split("#")[0];

  // Brand marks, drawn in the site's stroke (1.5px, currentColor) rather than
  // pasted as fills: the row reads as one system, and no icon font or CDN is
  // loaded — the CSP stays exactly as it is.
  var SHARE_ICONS = {
    x: '<svg class="ai-ic" width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M3 2.5l10 11M13 2.5l-10 11"/></svg>',
    facebook: '<svg class="ai-ic" width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M10.5 13.5V3.4c0-1 .6-1.7 1.7-1.7h.9"/><path d="M7.2 6.6h3.3"/></svg>',
    reddit: '<svg class="ai-ic" width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><circle cx="8" cy="9.6" r="4.6"/><circle cx="6.2" cy="9.3" r=".85" fill="currentColor" stroke="none"/><circle cx="9.8" cy="9.3" r=".85" fill="currentColor" stroke="none"/><path d="M6.4 11.3c1 .8 2.2.8 3.2 0"/><path d="M9.8 5L12 3.9"/><circle cx="12.7" cy="3.3" r=".9"/></svg>',
    whatsapp: '<svg class="ai-ic" width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 2.8a5 5 0 0 1 4.3 7.6l.7 2.2-2.3-.6A5 5 0 1 1 8 2.8z"/><rect x="6.8" y="5.3" width="2.3" height="5" rx="1.15" transform="rotate(38 7.9 7.8)"/></svg>',
    telegram: '<svg class="ai-ic" width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13.7 2.5L2.7 7.5l3.7 1.5 1.4 4.1 2-2.8 2.9 2.1z"/><path d="M6.4 9l7.3-6.5"/></svg>'
  };

  // The chop: a red square, a paper border, one character. Inserted only when a
  // name is chosen, so the stamp is the confirmation of an action — never
  // decoration waiting on a page load.
  var SEAL_SVG = '<svg viewBox="0 0 64 64" aria-hidden="true">'
    + '<rect width="64" height="64" fill="currentColor"/>'
    + '<rect x="6" y="6" width="52" height="52" fill="none" style="stroke: var(--paper);" stroke-width="2"/>'
    + '<text x="32" y="44" text-anchor="middle" font-size="30" style="fill: var(--paper);" '
    + 'font-family="Fraunces, \'Songti SC\', \'Noto Serif CJK SC\', serif" font-weight="600">名</text></svg>';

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

  function currentCulture() {
    return (cultureSelect && cultureSelect.value) || "chinese";
  }

  function showTagGroup(culture) {
    Array.prototype.forEach.call(tagGroups, function (group) {
      group.hidden = group.getAttribute("data-for") !== culture;
    });
    // Elf names are not gendered in this library, so the question is not
    // answered differently by the data — hiding it is more honest than leaving
    // a control that does nothing.
    if (genderField) genderField.hidden = culture === "elf";
  }

  function clearTags() {
    Array.prototype.forEach.call(tagChips, function (chip) {
      chip.setAttribute("aria-pressed", "false");
    });
  }

  function setStatus(text) {
    if (status) status.textContent = text;
  }

  function payload() {
    return {
      name: (form.querySelector("#ai-name") || {}).value || "",
      culture: currentCulture(),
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
    var nm = el("span", "nm", item.name);
    art.appendChild(nm);
    art.appendChild(el("span", "rm", item.roman || ""));
    art.appendChild(el("span", "mn", item.meaning || ""));
    if (item.why) art.appendChild(el("span", "why", item.why));
    if (item.tags && item.tags.length) {
      var tags = el("span", "tags");
      item.tags.slice(0, 3).forEach(function (t) { tags.appendChild(el("span", "tag", t)); });
      art.appendChild(tags);
    }
    // The choose button exists on every card but only does anything after the
    // model answered: the server-rendered example is a demonstration, not a
    // shortlist to commit to.
    var choose = el("button", "ai-choose", "Choose this name");
    choose.type = "button";
    choose.hidden = true;
    art.appendChild(choose);
    return art;
  }

  // ---- choosing one -------------------------------------------------------

  function shareLine(item) {
    return item.name + " (" + (item.roman || "") + ") — " + (item.meaning || "")
      + ". Found with the Namefolk AI name generator:";
  }

  function shareTargets(item) {
    var text = shareLine(item);
    var url = SHARE_URL;
    return [
      { id: "x", label: "X", href: "https://twitter.com/intent/tweet?text="
          + encodeURIComponent(text) + "&url=" + encodeURIComponent(url) },
      { id: "facebook", label: "Facebook", href: "https://www.facebook.com/sharer/sharer.php?u="
          + encodeURIComponent(url) + "&quote=" + encodeURIComponent(text) },
      { id: "reddit", label: "Reddit", href: "https://www.reddit.com/submit?url="
          + encodeURIComponent(url) + "&title="
          + encodeURIComponent(text.slice(0, 290)) },
      { id: "whatsapp", label: "WhatsApp", href: "https://wa.me/?text=" + encodeURIComponent(text + " " + url) },
      { id: "telegram", label: "Telegram", href: "https://t.me/share/url?url="
          + encodeURIComponent(url) + "&text=" + encodeURIComponent(text) },
    ];
  }

  function chosenView(grid, art, item) {
    // Collapse the shortlist to the one chosen card, stamp it, and put the share
    // row underneath. The other two cards disappear entirely (removed, not just
    // faded) so the chosen one reflows into the row on its own; the seal lands
    // on it and the CSS plays the stamp — one motion for one decision.
    Array.prototype.forEach.call(grid.querySelectorAll(".namecard"), function (other) {
      if (other !== art) other.remove();
    });
    art.classList.add("namecard-chosen");
    var choose = art.querySelector(".ai-choose");
    if (choose) choose.remove();
    var seal = el("span", "ai-seal");
    seal.innerHTML = SEAL_SVG;
    art.appendChild(seal);

    var done = el("p", "ai-chosen-note");
    done.appendChild(document.createTextNode("Chosen: "));
    done.appendChild(el("b", null, item.name));
    done.appendChild(document.createTextNode(
      (item.roman ? " (" + item.roman + ")" : "") + " — sealed. Share it, or try a different brief."));

    var share = el("div", "ai-share");
    var label = el("span", "field-label", "Share it");
    share.appendChild(label);
    shareTargets(item).forEach(function (t) {
      var a = el("a", "btn btn-ghost ai-share-link");
      a.href = t.href;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.innerHTML = (SHARE_ICONS[t.id] || "") + "<span>" + t.label + "</span>";
      share.appendChild(a);
    });
    var again = el("button", "btn btn-ghost", "Try a different brief");
    again.type = "button";
    again.addEventListener("click", function () {
      form.querySelector("#ai-brief").focus();
      form.scrollIntoView({ block: "center" });
    });
    share.appendChild(again);
    grid.appendChild(done);
    grid.appendChild(share);
    art.scrollIntoView({ block: "center" });
  }

  function wireChoose(grid, names) {
    Array.prototype.forEach.call(grid.querySelectorAll(".namecard"), function (art, i) {
      var item = names[i];
      var choose = art.querySelector(".ai-choose");
      if (!item || !choose) return;
      choose.hidden = false;
      choose.addEventListener("click", function () {
        chosenView(grid, art, item);
      });
    });
  }

  function render(names, note, banner) {
    results.textContent = "";
    if (banner) results.appendChild(el("p", "ai-banner", banner));
    // Cards in one wrapper: the grid keeps the row at the top while the note
    // and the actions stay full-width below it.
    var grid = el("div", "ai-cards");
    names.forEach(function (n) { grid.appendChild(card(n)); });
    results.appendChild(grid);
    wireChoose(grid, names);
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

  function tagMatches(lib, culture, tags) {
    var set = {};
    var rows = (lib.tags && lib.tags[culture]) || [];
    tags.forEach(function (id) {
      var row = rows.filter(function (t) { return t.id === id; })[0];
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
      var fams = culture.families.filter(function (f) {
        return !opts.tags.length || opts.tags.indexOf(f.id) !== -1;
      });
      if (!fams.length) fams = culture.families;
      var seed = hash(opts.brief + opts.name + Date.now());
      for (var i = 0; i < 3 && fams.length; i++) {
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

    var want = tagMatches(lib, opts.culture, opts.tags);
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
    for (var k = 0; k < 3 && k < scored.length; k++) {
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
    var headers = window.NFAccess
      ? window.NFAccess.headers({ "content-type": "application/json" })
      : { "content-type": "application/json" };
    return fetch(form.getAttribute("action") || "api/name", {
      method: "POST",
      headers: headers,
      credentials: "omit",
      body: body
    }).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (data) {
        return { ok: res.ok, status: res.status, data: data };
      });
    });
  }

  function skeleton() {
    // Three slots breathing where the cards will land: the wait answers the
    // click, occupies exactly the space the results will occupy (no shift when
    // they arrive), and says "typesetting" in the plate's own vocabulary.
    results.textContent = "";
    var grid = el("div", "ai-cards ai-skel");
    for (var i = 0; i < 3; i++) {
      var s = el("article", "namecard namecard-ai");
      s.appendChild(el("span", "sk sk-name"));
      s.appendChild(el("span", "sk sk-rom"));
      s.appendChild(el("span", "sk sk-line"));
      s.appendChild(el("span", "sk sk-line short"));
      grid.appendChild(s);
    }
    results.appendChild(grid);
  }

  function run() {
    if (busy) return;
    busy = true;
    var opts = payload();
    if (submit) submit.disabled = true;
    setStatus("Reading your brief…");
    skeleton();

    send(opts).then(function (r) {
      if (window.NFAccess && r.data && r.data.quota) {
        window.NFAccess.updateQuota(r.data.quota);
      }
      if (r.ok && r.data && r.data.ok && r.data.names && r.data.names.length) {
        render(r.data.names, r.data.note, "");
        setStatus(r.data.names.length + " names");
      } else if (r.data && (r.data.error === "rate_limited" || r.data.error === "paid_unavailable")) {
        var paidDown = r.data.error === "paid_unavailable";
        fallback(opts, paidDown
          ? "The paid-credit service is temporarily unavailable, so no model request was made. These library picks still work."
          : "Today's free AI request for this network is used. These library picks are still free.");
        if (window.NFAccess) window.NFAccess.openFor(form, r.data.quota || null);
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

  if (cultureSelect) {
    cultureSelect.addEventListener("change", function () {
      // A tag means something different in each culture ("Native Korean" is not
      // a Japanese filter), so carrying a selection across the switch would send
      // the API a word it will only drop. Clear, then show the right group.
      clearTags();
      showTagGroup(currentCulture());
    });
    showTagGroup(currentCulture());
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    run();
  });

  if (window.NFAccess) {
    window.NFAccess.resume({
      root: form.getAttribute("data-root") || "",
      tool: "name",
      status: status
    });
  }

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
