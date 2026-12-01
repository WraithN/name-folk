/* interest.js — one job: let someone say "I want this" without an account.
 *
 * Nothing here sells anything. It posts an address and a feature name to
 * /api/interest, replaces the form with a plain confirmation, and counts the
 * submission so the funnel has a top and a bottom.
 *
 * It also keeps the results block pointing at the name on screen: app.js
 * dispatches nf:results, this file puts that name in the heading and in the
 * form's subject so the email says which name the person was looking at.
 */
(function () {
  "use strict";

  var block = document.querySelector("[data-interest-block]");
  var culture = block ? (block.getAttribute("data-interest-block") || "") : "";
  var current = "";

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
      }).catch(function () { /* counting is best-effort */ });
    } catch (e) { /* file:// preview: ignore */ }
  }

  document.addEventListener("nf:results", function (e) {
    var d = (e && e.detail) || {};
    if (d.name && block) {
      current = d.name;
      var el = block.querySelector("[data-interest-name]");
      if (el) el.textContent = d.name;
    }
    send("generate", d.name);
  });

  function validEmail(value) {
    return /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(value);
  }

  Array.prototype.forEach.call(document.querySelectorAll(".interest-form"), function (form) {
    var status = form.querySelector("[data-interest-status]");
    var button = form.querySelector("button[type=submit]");

    function say(text, isError) {
      if (!status) return;
      status.textContent = text;
      status.className = "interest-status" + (isError ? " is-error" : " is-ok");
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();

      var emailField = form.querySelector("input[name=email]");
      var featureField = form.querySelector("[name=feature]");
      var honeypot = form.querySelector("input[name=company]");
      var email = (emailField && emailField.value || "").trim();
      var feature = featureField ? featureField.value : form.getAttribute("data-interest") || "";

      if (honeypot && honeypot.value) return;          // bot: stay silent
      if (!validEmail(email)) { say("That address does not look right.", true); return; }

      if (button) { button.disabled = true; button.textContent = "Sending…"; }

      fetch("/api/interest", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          email: email,
          feature: feature,
          path: location.pathname,
          name: current
        }),
        credentials: "omit"
      }).then(function (res) {
        if (!res.ok) throw new Error(String(res.status));
        form.innerHTML = '<p class="interest-status is-ok">Thank you — one email, when this exists. ' +
          'Nothing else, and you can ask for the address to be removed at any time.</p>';
        send("interest_submit", current);
      }).catch(function () {
        if (button) { button.disabled = false; button.textContent = "Tell me when it exists"; }
        say("Could not send that. Try again, or email support@namefolk.app.", true);
      });
    });
  });
})();
