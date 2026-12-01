/* review.js — ties the review offer to the name on screen, and counts three
   things on the way to a decision. No cookies, no IP, no session: see
   functions/api/event.js for exactly what is stored. */
(function () {
  "use strict";

  var block = document.querySelector("[data-review]");
  var current = "";
  var culture = block ? (block.getAttribute("data-review") || "") : "";

  /* The address lives in the HTML (build.py owns it). Reading it here instead of
   * repeating it means changing the address in one place cannot leave the JS
   * rewriting every mailto back to the old one. */
  function mailBase(selector) {
    var el = block && block.querySelector(selector);
    var href = el ? el.getAttribute("href") || "" : "";
    return href.split("?")[0];
  }
  var payBase = mailBase("[data-review-pay]");
  var waitBase = mailBase("[data-review-wait]");

  function send(kind, name) {
    if (!window.fetch) return;
    var body = JSON.stringify({ k: kind, p: location.pathname, n: name || "", c: culture });
    try {
      fetch("/api/event", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: body,
        keepalive: true,
        credentials: "omit"
      }).catch(function () { /* counting is best-effort and never blocks the page */ });
    } catch (e) { /* file:// preview, blocked network: ignore */ }
  }

  function setName(name) {
    if (!block || !name) return;
    current = name;
    var el = block.querySelector("[data-review-name]");
    if (el) el.textContent = name;

    var pay = block.querySelector("[data-review-pay]");
    if (pay) pay.setAttribute("href", payBase + "?subject=" +
      encodeURIComponent("Name review — " + name));

    var wait = block.querySelector("[data-review-wait]");
    if (wait) wait.setAttribute("href", waitBase + "?subject=" +
      encodeURIComponent("Automatic review waitlist — " + name));
  }

  document.addEventListener("nf:results", function (e) {
    var d = (e && e.detail) || {};
    if (d.name) setName(d.name);
    send("generate", d.name);
  });

  if (block) {
    var pay = block.querySelector("[data-review-pay]");
    if (pay) pay.addEventListener("click", function () { send("review_click", current); });

    var wait = block.querySelector("[data-review-wait]");
    if (wait) wait.addEventListener("click", function () { send("review_waitlist", current); });
  }
})();
