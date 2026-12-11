/* filter.js — a text box over a rendered grid.
 *
 * The transliteration tables are static HTML on purpose: they have to be in the
 * source for a crawler and for anyone with JavaScript off. This only hides rows
 * that do not match; nothing is fetched and nothing is rendered.
 *
 * On the Chinese page the same input also drives a result card, so answering
 * "what is my name in Chinese?" takes one field instead of a scan of 143 cells.
 * The card is server-rendered with a real example; this fills the same five
 * fields from the matching row's data-* attributes, which are built from the
 * same record the table renders.
 */
(function () {
  "use strict";

  Array.prototype.forEach.call(document.querySelectorAll("[data-filter]"), function (input) {
    var key = input.getAttribute("data-filter");
    var list = document.querySelector('[data-filter-list="' + key + '"]');
    if (!list) return;

    var items = Array.prototype.slice.call(list.querySelectorAll(".name-item"));
    var tally = document.getElementById(key + "-tally");
    var card = document.getElementById(key + "-lookup");
    var hit = card ? card.querySelector("[data-lookup-hit]") : null;
    var miss = card ? card.querySelector("[data-lookup-miss]") : null;
    var resting = hit ? hit.innerHTML : "";

    function field(name) {
      return hit ? hit.querySelector('[data-field="' + name + '"]') : null;
    }

    function paint(item) {
      if (!hit) return;
      [["hanzi", "hanzi"], ["pinyin", "pinyin"], ["reading", "reading"],
       ["latin", "latin"], ["kind", "kind"]].forEach(function (pair) {
        var el = field(pair[1]);
        if (el) el.textContent = item.getAttribute("data-" + pair[0]) || "";
      });
      var count = item.getAttribute("data-syllables") || "";
      var syllable = field("syllables");
      if (syllable) syllable.textContent = count + (count === "1" ? " syllable" : " syllables");
    }

    function apply() {
      var q = input.value.trim().toLowerCase();
      var shown = 0;
      var first = null;

      items.forEach(function (el) {
        var hay = el.textContent.toLowerCase() + " " + (el.getAttribute("data-latin") || "").toLowerCase();
        var match = !q || hay.indexOf(q) !== -1;
        el.style.display = match ? "" : "none";
        if (match) {
          shown += 1;
          if (!first) first = el;
        }
      });

      if (tally) {
        tally.textContent = shown === items.length
          ? items.length + " names"
          : shown + " of " + items.length + " names";
      }

      if (!card) return;
      if (!q) {
        hit.innerHTML = resting;
        hit.hidden = false;
        miss.hidden = true;
      } else if (first) {
        paint(first);
        hit.hidden = false;
        miss.hidden = true;
      } else {
        hit.hidden = true;
        miss.hidden = false;
      }
    }

    input.addEventListener("input", apply);
    apply();
  });
})();
