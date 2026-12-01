/* filter.js — a text box over a rendered grid.
 *
 * The Chinese transliteration table is 150 rows of static HTML on purpose: it
 * has to be in the source for a crawler and for anyone with JavaScript off. This
 * only hides rows that do not match; nothing is fetched and nothing is rendered.
 */
(function () {
  "use strict";

  Array.prototype.forEach.call(document.querySelectorAll("[data-filter]"), function (input) {
    var key = input.getAttribute("data-filter");
    var list = document.querySelector('[data-filter-list="' + key + '"]');
    if (!list) return;

    var items = Array.prototype.slice.call(list.querySelectorAll(".name-item"));
    var tally = document.getElementById(key + "-tally");

    function apply() {
      var q = input.value.trim().toLowerCase();
      var shown = 0;
      items.forEach(function (el) {
        var hit = !q || el.textContent.toLowerCase().indexOf(q) !== -1;
        el.style.display = hit ? "" : "none";
        if (hit) shown += 1;
      });
      if (tally) {
        tally.textContent = shown === items.length
          ? items.length + " names"
          : shown + " of " + items.length + " names";
      }
    }

    input.addEventListener("input", apply);
    apply();
  });
})();
