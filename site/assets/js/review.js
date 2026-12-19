/* review.js — the "is this existing name right for me?" report.
 *
 * Unlike ai.js, this does not pick from the library. It asks a model for a
 * qualitative second opinion and renders the server's verified facts separately
 * from that opinion. Every string goes in through textContent; nothing typed
 * into the form is treated as markup. Analytics events carry only culture, use
 * and verdict — never the name, reading, meaning or brief.
 */
(function () {
  "use strict";

  var form = document.querySelector("[data-review-form]");
  if (!form) return;

  var results = document.getElementById("rv-results");
  var status = document.getElementById("rv-status");
  var submit = form.querySelector('button[type="submit"]');
  var cultureSelect = document.getElementById("rv-culture");
  var nameInput = document.getElementById("rv-name");
  var useSelect = document.getElementById("rv-use");
  var priorities = form.querySelectorAll("[data-rv-priority]");
  var busy = false;

  var CULTURES = {
    chinese: {
      nameLabel: "Chinese name (characters)",
      hint: "Hanzi is best. If you only have pinyin, enter it, but the characters and meaning cannot be verified from it.",
      guide: "chinese-name-check/",
      guideLabel: "Read the three Chinese name tests"
    },
    japanese: {
      nameLabel: "Japanese name (kanji or kana)",
      hint: "Enter the writing you were given. If you only have romaji, several kanji and readings may be possible.",
      guide: "japanese-names/",
      guideLabel: "Read how Japanese names and readings work"
    },
    korean: {
      nameLabel: "Korean name (Hangul, with hanja if known)",
      hint: "Hangul is best for the spelling. If you know the hanja, add it in the meaning field — Hangul alone often does not fix the meaning.",
      guide: "korean-names/",
      guideLabel: "Read how Korean names and romanization work"
    }
  };

  var VERDICTS = {
    promising: "Promising, with the checks below",
    mixed: "Mixed — it depends on the context",
    "needs-work": "Worth changing, or checking carefully",
    unknown: "Not enough verified information"
  };

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null && text !== "") node.textContent = text;
    return node;
  }

  function track(event, props) {
    try {
      if (window.pvuv && typeof window.pvuv === "function") {
        window.pvuv("event", event, props || {});
      }
    } catch (e) { /* analytics never blocks the tool */ }
  }

  function setStatus(text) {
    if (status) status.textContent = text;
  }

  function currentCulture() {
    return (cultureSelect && cultureSelect.value) || "chinese";
  }

  function updateCultureHint() {
    var c = CULTURES[currentCulture()] || CULTURES.chinese;
    var label = document.querySelector("[data-rv-name-label]");
    var hint = document.getElementById("rv-name-hint");
    if (label) label.textContent = c.nameLabel;
    if (hint) hint.textContent = c.hint;
    // Use the right CJK font for the selected tradition. Chinese is the default
    // stack; Japanese and Korean need their own families for variant glyphs.
    document.body.classList.remove("culture-ja", "culture-ko", "culture-multi");
    if (currentCulture() === "japanese") document.body.classList.add("culture-ja");
    if (currentCulture() === "korean") document.body.classList.add("culture-ko");
  }

  function prefillCulture() {
    var hash = (location.hash || "").replace(/^#/, "").split(/[?&]/)[0];
    var params = new URLSearchParams(location.search);
    var wanted = params.get("culture") || hash;
    if (wanted && CULTURES[wanted] && cultureSelect) cultureSelect.value = wanted;
    updateCultureHint();
  }

  function selectedPriorities() {
    var out = [];
    Array.prototype.forEach.call(priorities, function (chip) {
      if (chip.getAttribute("aria-pressed") === "true") out.push(chip.getAttribute("data-rv-priority"));
    });
    return out;
  }

  function payload() {
    return {
      culture: currentCulture(),
      candidate: nameInput ? nameInput.value : "",
      use: useSelect ? useSelect.value : "person",
      priorities: selectedPriorities(),
      ownName: (document.getElementById("rv-own-name") || {}).value || "",
      reading: (document.getElementById("rv-reading") || {}).value || "",
      meaning: (document.getElementById("rv-meaning") || {}).value || "",
      mustInclude: (document.getElementById("rv-include") || {}).value || "",
      mustAvoid: (document.getElementById("rv-avoid") || {}).value || "",
      brief: (document.getElementById("rv-brief") || {}).value || "",
      company: ""
    };
  }

  // ---- report pieces ------------------------------------------------------

  function pointList(items, cls) {
    var ul = el("ul", cls);
    (items || []).forEach(function (item) {
      var li = el("li");
      if (item.title) li.appendChild(el("strong", null, item.title + ". "));
      li.appendChild(document.createTextNode(item.detail || ""));
      ul.appendChild(li);
    });
    return ul;
  }

  function factsBlock(facts, input) {
    var box = el("section", "rv-facts");
    box.appendChild(el("h3", null, facts.matched ? "What this site verifies" : "What is not verified"));

    var badge = el("p", "rv-badge " + (facts.matched ? "rv-badge-ok" : "rv-badge-warn"),
      facts.matched ? "Exact writing found in the checked library" : "Not in the checked library");
    if (facts.ambiguousSplit) {
      badge.textContent = "Possible component matches — confirm the split";
      badge.className = "rv-badge rv-badge-warn";
    }
    box.appendChild(badge);
    box.appendChild(el("p", "rv-candidate", input.candidate));
    box.appendChild(el("p", "rv-fact-note", facts.note));

    var surnames = facts.surnames && facts.surnames.length
      ? facts.surnames
      : (facts.surname ? [facts.surname] : []);
    surnames.forEach(function (s) {
      var row = el("p", "rv-fact-line");
      row.appendChild(el("b", null, s.name));
      if (s.roman) row.appendChild(document.createTextNode(" · " + s.roman));
      if (s.meaning) row.appendChild(document.createTextNode(" · " + s.meaning));
      if (facts.ambiguousSplit) row.appendChild(el("span", "rv-tag", "possible surname"));
      box.appendChild(row);
    });

    (facts.given || []).forEach(function (g) {
      var row = el("p", "rv-fact-line");
      row.appendChild(el("b", null, g.name));
      if (g.roman) row.appendChild(document.createTextNode(" · " + g.roman));
      if (g.meaning) row.appendChild(document.createTextNode(" · " + g.meaning));
      if (g.gender) row.appendChild(el("span", "rv-tag", g.gender));
      if (g.rarity) row.appendChild(el("span", "rv-tag", g.rarity));
      box.appendChild(row);
    });

    if (!facts.matched) {
      if (input.reading) box.appendChild(el("p", "rv-user-fact", "Reading you supplied: " + input.reading));
      if (input.meaning) box.appendChild(el("p", "rv-user-fact", "Meaning you supplied: " + input.meaning));
      if (!input.reading && !input.meaning) {
        box.appendChild(el("p", "rv-fact-note",
          "If you know the reading or the meaning you were given, add it in the form so the report can reason about what you actually know. It will still be treated as unverified user context, not as a dictionary entry."));
      }
    }

    var family = facts.family || {};
    if (family.mustInclude) {
      box.appendChild(el("p", "rv-family-flag",
        (family.includesMust ? "Yes: the required character " : "No: the required character ")
        + family.mustInclude + (family.includesMust ? " is present." : " is missing.")));
    }
    if (family.mustAvoid) {
      box.appendChild(el("p", "rv-family-flag",
        (family.containsAvoid ? "Warning: the character to avoid " : "The character to avoid ")
        + family.mustAvoid + (family.containsAvoid ? " appears in the name." : " does not appear.")));
    }

    if (facts.cultureNote) box.appendChild(el("p", "rv-culture-note", facts.cultureNote));
    return box;
  }

  function reportMarkup(data, input) {
    var facts = data.facts || {};
    var review = data.review || {};
    var wrap = el("article", "rv-report");
    var heading = el("div", "rv-verdict rv-verdict-" + (review.verdict || "unknown"));
    heading.appendChild(el("p", "rv-kicker", "AI second opinion · not a certification"));
    var h = el("h2", null, VERDICTS[review.verdict] || VERDICTS.unknown);
    h.tabIndex = -1;
    h.setAttribute("data-rv-report-heading", "1");
    heading.appendChild(h);
    if (review.summary) heading.appendChild(el("p", "rv-summary", review.summary));
    wrap.appendChild(heading);

    wrap.appendChild(factsBlock(facts, input));

    var grid = el("div", "rv-two-col");
    if (review.strengths && review.strengths.length) {
      var good = el("section", "rv-panel rv-good");
      good.appendChild(el("h3", null, "What works"));
      good.appendChild(pointList(review.strengths));
      grid.appendChild(good);
    }
    if (review.watchouts && review.watchouts.length) {
      var watch = el("section", "rv-panel rv-watch");
      watch.appendChild(el("h3", null, "Worth checking"));
      watch.appendChild(pointList(review.watchouts));
      grid.appendChild(watch);
    }
    if (grid.childNodes.length) wrap.appendChild(grid);

    if (review.nativeChecks && review.nativeChecks.length) {
      var nativeBox = el("section", "rv-native");
      nativeBox.appendChild(el("h3", null, "Ask a native speaker"));
      var ol = el("ol");
      review.nativeChecks.forEach(function (q) { ol.appendChild(el("li", null, q)); });
      nativeBox.appendChild(ol);
      wrap.appendChild(nativeBox);
    }

    if (review.nextStep) wrap.appendChild(el("p", "rv-next", review.nextStep));

    var actions = el("div", "rv-actions");
    var copy = el("button", "btn btn-ghost", "Copy the report");
    copy.type = "button";
    copy.addEventListener("click", function () { copyReport(data, input, copy); });
    actions.appendChild(copy);
    var again = el("button", "btn btn-ghost", "Review another name");
    again.type = "button";
    again.addEventListener("click", function () {
      form.reset();
      clearChips();
      updateCultureHint();
      nameInput.focus();
      results.textContent = "";
      results.appendChild(emptyState());
      setStatus("Ready");
    });
    actions.appendChild(again);
    wrap.appendChild(actions);

    wrap.appendChild(el("p", "rv-disclaimer",
      "The AI can judge fit and suggest questions; it cannot certify pronunciation, dialect homophones, family custom, trademark availability or whether a name is 'lucky'. The checked facts above and the model's opinion are deliberately shown as separate blocks."));
    return wrap;
  }

  function plainReport(data, input) {
    var r = data.review || {};
    var f = data.facts || {};
    var lines = [
      "Namefolk AI name review",
      "Culture: " + input.culture + " · use: " + input.use,
      "Name: " + input.candidate,
      "",
      VERDICTS[r.verdict] || VERDICTS.unknown,
      r.summary || "",
      "",
      f.matched ? "Verified in the Namefolk library" : "Not verified in the Namefolk library",
      f.note || "",
    ];
    var surnames = f.surnames && f.surnames.length ? f.surnames : (f.surname ? [f.surname] : []);
    surnames.forEach(function (s) {
      lines.push([s.name, s.roman, s.meaning].filter(Boolean).join(" · ")
        + (f.ambiguousSplit ? " (possible surname)" : ""));
    });
    (f.given || []).forEach(function (g) {
      lines.push([g.name, g.roman, g.meaning].filter(Boolean).join(" · "));
    });
    if (r.strengths && r.strengths.length) {
      lines.push("", "What works:");
      r.strengths.forEach(function (x) { lines.push("- " + (x.title ? x.title + ": " : "") + x.detail); });
    }
    if (r.watchouts && r.watchouts.length) {
      lines.push("", "Worth checking:");
      r.watchouts.forEach(function (x) { lines.push("- " + (x.title ? x.title + ": " : "") + x.detail); });
    }
    if (r.nativeChecks && r.nativeChecks.length) {
      lines.push("", "Ask a native speaker:");
      r.nativeChecks.forEach(function (q, i) { lines.push((i + 1) + ". " + q); });
    }
    if (r.nextStep) lines.push("", r.nextStep);
    lines.push("", "AI opinion, not certification. Pronunciation, dialect homophones and family custom still need a native speaker.");
    return lines.join("\n");
  }

  function copyReport(data, input, btn) {
    var text = plainReport(data, input);
    var done = function () {
      var old = btn.textContent;
      btn.textContent = "Copied";
      setTimeout(function () { btn.textContent = old; }, 1400);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () { fallbackCopy(text, done); });
    } else {
      fallbackCopy(text, done);
    }
  }

  function fallbackCopy(text, done) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); done(); } catch (e) { /* silent */ }
    document.body.removeChild(ta);
  }

  // ---- empty / loading / errors -----------------------------------------

  function emptyState() {
    var box = el("div", "rv-empty");
    box.setAttribute("data-rv-empty", "1");
    box.appendChild(el("p", "rv-kicker", "What you get"));
    box.appendChild(el("h2", null, "A report in three layers"));
    var ol = el("ol", "rv-empty-list");
    [
      ["Checked facts", "The reading and meaning only when the exact writing is in this site's library."],
      ["AI fit review", "How the name works for the use you chose, with concrete strengths and watchouts."],
      ["Human checks", "The exact questions to ask a native speaker about sound, dialect and family custom."],
    ].forEach(function (row) {
      var li = el("li");
      li.appendChild(el("b", null, row[0] + ". "));
      li.appendChild(document.createTextNode(row[1]));
      ol.appendChild(li);
    });
    box.appendChild(ol);
    box.appendChild(el("p", "rv-fact-note",
      "This application does not save your name or notes. It writes an anonymous daily request count and, only if you buy or restore paid credits, the hash of your access code and its credit ledger. The name and context are sent to the configured model provider and are not written to this site's database."));
    return box;
  }

  function loadingState() {
    var box = el("div", "rv-loading");
    box.setAttribute("aria-busy", "true");
    for (var i = 0; i < 3; i++) {
      var row = el("div", "rv-skel");
      row.appendChild(el("span", "sk sk-line"));
      row.appendChild(el("span", "sk sk-line short"));
      box.appendChild(row);
    }
    return box;
  }

  function errorState(message, code) {
    var box = el("div", "rv-error");
    box.appendChild(el("p", "ai-banner", message));
    var c = CULTURES[currentCulture()] || CULTURES.chinese;
    var root = form.getAttribute("data-root") || "";
    var a = el("a", "btn btn-ghost", c.guideLabel);
    a.href = root + c.guide;
    box.appendChild(a);
    if (code) box.setAttribute("data-error-code", code);
    return box;
  }

  // ---- request -----------------------------------------------------------

  function clearChips() {
    Array.prototype.forEach.call(priorities, function (chip) {
      chip.setAttribute("aria-pressed", "false");
    });
  }

  function run() {
    if (busy) return;
    if (!nameInput || !nameInput.value.trim()) {
      nameInput.focus();
      setStatus("Enter the name you already have.");
      return;
    }

    busy = true;
    var input = payload();
    if (submit) submit.disabled = true;
    form.setAttribute("aria-busy", "true");
    setStatus("Reading the name and your context…");
    results.textContent = "";
    results.appendChild(loadingState());
    track("review_submit", { culture: input.culture, use: input.use });

    var action = form.getAttribute("action") || "api/review";
    var headers = window.NFAccess
      ? window.NFAccess.headers({ "content-type": "application/json" })
      : { "content-type": "application/json" };
    fetch(action, {
      method: "POST",
      headers: headers,
      credentials: "omit",
      body: JSON.stringify(input)
    }).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (data) {
        return { status: res.status, data: data };
      });
    }).then(function (r) {
      if (window.NFAccess && r.data && r.data.quota) {
        window.NFAccess.updateQuota(r.data.quota);
      }
      if (r.status === 200 && r.data && r.data.ok && r.data.review) {
        results.textContent = "";
        results.appendChild(reportMarkup(r.data, input));
        setStatus("Review complete");
        track("review_complete", {
          culture: input.culture,
          use: input.use,
          verdict: r.data.review.verdict || "unknown",
          matched: !!(r.data.facts && r.data.facts.matched)
        });
        var heading = results.querySelector("[data-rv-report-heading]");
        if (heading) heading.focus({ preventScroll: false });
        return;
      }

      var code = r.data && r.data.error ? r.data.error : "http_" + r.status;
      var message;
      if (code === "rate_limited") {
        var freeLimit = r.data && r.data.quota && r.data.quota.freeLimit
          ? r.data.quota.freeLimit : 3;
        message = "Today's " + freeLimit + " free AI review requests for this network are used up. "
          + "You can try again after midnight UTC, use paid credits, or continue with the DIY checks below.";
      } else if (code === "ai_unconfigured") {
        message = "The AI reviewer is not configured on this deployment, so nothing was sent to a model. The DIY checks still work.";
      } else if (code === "paid_unavailable") {
        message = "The paid-credit service is temporarily unavailable, so no model request was made and no credit was used. Try again shortly.";
      } else if (code === "upstream_timeout" || code === "upstream_error") {
        message = "The model did not answer in time. Your form is still filled in; try again in a moment. If a paid credit was reserved, it was returned.";
      } else {
        message = "The review could not be completed. Your form is still filled in, and the name was not stored by this site.";
      }
      results.textContent = "";
      results.appendChild(errorState(message, code));
      if ((code === "rate_limited" || code === "paid_unavailable") && window.NFAccess) {
        window.NFAccess.openFor(form, (r.data && r.data.quota) || null);
      }
      setStatus("Review unavailable");
      track("review_error", { culture: input.culture, use: input.use, code: code });
    }).catch(function () {
      results.textContent = "";
      results.appendChild(errorState(
        "The request could not reach the reviewer. Check your connection and try again; the name was not stored by this site.",
        "network"
      ));
      setStatus("Review unavailable");
      track("review_error", { culture: input.culture, use: input.use, code: "network" });
    }).then(function () {
      busy = false;
      if (submit) submit.disabled = false;
      form.removeAttribute("aria-busy");
    });
  }

  // ---- wiring ------------------------------------------------------------

  if (cultureSelect) cultureSelect.addEventListener("change", updateCultureHint);
  Array.prototype.forEach.call(priorities, function (chip) {
    chip.addEventListener("click", function () {
      chip.setAttribute("aria-pressed", chip.getAttribute("aria-pressed") === "true" ? "false" : "true");
    });
  });
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    run();
  });

  prefillCulture();
  if (window.NFAccess) {
    window.NFAccess.resume({
      root: form.getAttribute("data-root") || "",
      tool: "review",
      status: status
    });
  }
  // The empty report is already in the SSR HTML. Only fill it when this script
  // is mounted on a template where that initial markup is absent.
  if (!results.querySelector("[data-rv-empty]")) {
    results.textContent = "";
    results.appendChild(emptyState());
  }
})();
