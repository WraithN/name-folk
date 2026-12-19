/* ai-access.js — anonymous paid-credit codes for the two AI tools.
 *
 * The code is a bearer credential. It is kept in localStorage only when the
 * visitor buys a pack or restores a code, sent as an X-AI-Code header on AI
 * requests, and otherwise POSTed to the two balance/checkout endpoints. It is
 * never placed in a URL or sent to analytics. The server stores only its
 * SHA-256 hash. Nothing here knows the reviewed name or the generator brief.
 */
(function () {
  "use strict";

  var KEY = "namefolk.ai.access-code";
  var packPromise = null;

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null && text !== "") node.textContent = text;
    return node;
  }

  function normalize(value) {
    var compact = String(value || "").toUpperCase().replace(/[\s-]/g, "");
    if (!/^NF[A-F0-9]{32}$/.test(compact)) return "";
    return "NF-" + compact.slice(2).match(/.{4}/g).join("-");
  }

  function getCode() {
    try { return normalize(window.localStorage.getItem(KEY)); } catch (e) { return ""; }
  }

  function saveCode(code) {
    var valid = normalize(code);
    if (!valid) return false;
    try { window.localStorage.setItem(KEY, valid); } catch (e) { /* private mode */ }
    return true;
  }

  function createCode() {
    if (!window.crypto || !window.crypto.getRandomValues) return "";
    var bytes = new Uint8Array(16);
    window.crypto.getRandomValues(bytes);
    var hex = Array.prototype.map.call(bytes, function (b) {
      return ("0" + b.toString(16)).slice(-2);
    }).join("").toUpperCase();
    return "NF-" + hex.match(/.{4}/g).join("-");
  }

  function rootPath(root) {
    root = root || "";
    return root && root.charAt(root.length - 1) !== "/" ? root + "/" : root;
  }

  function url(root, path) {
    return rootPath(root) + path;
  }

  function requestJSON(target, options) {
    return fetch(target, options).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (data) {
        return { ok: res.ok, status: res.status, data: data };
      });
    });
  }

  function postJSON(target, body) {
    return requestJSON(target, {
      method: "POST",
      credentials: "omit",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body)
    });
  }

  function headers(base) {
    var out = {};
    Object.keys(base || {}).forEach(function (key) { out[key] = base[key]; });
    var code = getCode();
    if (code) out["x-ai-code"] = code;
    return out;
  }

  function updateQuota(quota) {
    if (!quota) return;
    var line = document.querySelector("[data-ai-quota]");
    if (!line) return;
    var limit = Number(quota.freeLimit) || 0;
    var left = Number(quota.freeRemaining) || 0;
    var paid = quota.paidRemaining;
    var text;
    if (quota.refunded) {
      text = "The model request failed, so its reserved paid credit was returned. Paid credits left: " + paid + ".";
    } else if (quota.source === "paid") {
      text = "Paid request used. Paid credits left: " + paid + ".";
    } else {
      text = "Free AI requests left today: " + left + " of " + limit + " (per network, UTC day).";
      if (paid !== null && paid !== undefined) text += " Paid credits: " + paid + ".";
    }
    line.textContent = text;
  }

  function copyText(text, button) {
    var done = function () {
      var old = button.textContent;
      button.textContent = "Copied";
      setTimeout(function () { button.textContent = old; }, 1400);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () {});
    }
  }

  function showNewCode(box, code) {
    var codeBox = box.querySelector("[data-nf-new-code]");
    if (!codeBox) return;
    codeBox.hidden = false;
    codeBox.querySelector("code").textContent = code;
  }

  function lookup(root, code) {
    return postJSON(url(root, "api/entitlements"), { code: code });
  }

  function mount(slot, options) {
    if (!slot) return null;
    var existing = slot.querySelector("[data-nf-access]");
    if (existing) return existing;

    var root = options.root || "";
    var tool = options.tool === "name" ? "name" : "review";
    var noun = tool === "review" ? "review" : "name-generation";
    var box = el("section", "ai-access");
    box.setAttribute("data-nf-access", "1");

    box.appendChild(el("p", "ai-access-intro",
      "Paid credits are optional. The daily free allowance is used first; paid credits are spent only after it runs out."));

    var packRow = el("div", "ai-access-pack");
    var buy = el("button", "btn btn-ghost", "Buy more AI credits");
    buy.type = "button";
    buy.hidden = true;
    var packPrice = el("span", "ai-access-price", "");
    packRow.appendChild(buy);
    packRow.appendChild(packPrice);
    box.appendChild(packRow);

    var newCode = el("div", "ai-access-code");
    newCode.setAttribute("data-nf-new-code", "1");
    newCode.hidden = true;
    newCode.appendChild(el("p", "ai-access-warning",
      "Save this code now. It is the only way to restore paid credits after clearing browser data or changing device. The site does not store your name or email with the code."));
    var codeLine = el("p", "ai-code-line");
    var codeEl = el("code", null, "");
    var copy = el("button", "btn btn-ghost", "Copy code");
    copy.type = "button";
    copy.addEventListener("click", function () { copyText(codeEl.textContent, copy); });
    codeLine.appendChild(codeEl);
    codeLine.appendChild(copy);
    newCode.appendChild(codeLine);
    box.appendChild(newCode);

    var restore = el("div", "ai-access-restore");
    var label = el("label", "field-label", "Have an access code?");
    var inputId = "nf-code-" + tool + "-" + Math.random().toString(36).slice(2, 8);
    label.setAttribute("for", inputId);
    var input = el("input", "search");
    input.id = inputId;
    input.type = "text";
    // Canonical codes are 42 characters; allow spaces from copied groups too.
    input.maxLength = 48;
    input.autocomplete = "off";
    input.spellcheck = false;
    input.placeholder = "NF-XXXX-…";
    var restoreBtn = el("button", "btn btn-ghost", "Restore balance");
    restoreBtn.type = "button";
    var status = el("p", "ai-access-status hint", "");
    restore.appendChild(label);
    restore.appendChild(input);
    restore.appendChild(restoreBtn);
    restore.appendChild(status);
    box.appendChild(restore);

    var checkoutLink = el("a", "btn ai-access-checkout", "Continue to Waffo checkout");
    checkoutLink.hidden = true;
    checkoutLink.target = "_blank";
    checkoutLink.rel = "noopener noreferrer";
    box.appendChild(checkoutLink);
    slot.appendChild(box);

    function reportBalance(credits) {
      var n = credits && Number(credits[tool]);
      if (!Number.isFinite(n)) return;
      status.textContent = n > 0
        ? "This code has " + n + " paid " + noun + " credit" + (n === 1 ? "" : "s") + " left."
        : "No paid " + noun + " credits remain on this code for this tool. They may have been used or refunded.";
      if (typeof options.onBalance === "function") options.onBalance(credits);
    }

    var saved = getCode();
    if (saved) {
      input.value = saved;
      lookup(root, saved).then(function (r) {
        if (r.ok && r.data && r.data.credits) reportBalance(r.data.credits);
      }).catch(function () { /* entering the code can be retried */ });
    }

    // A code pasted and then used directly should be sent with the AI request
    // even if the visitor did not first press "Restore balance".
    input.addEventListener("change", function () {
      var code = normalize(input.value);
      if (code) saveCode(code);
    });
    input.addEventListener("keydown", function (event) {
      if (event.key !== "Enter") return;
      event.preventDefault();
      event.stopPropagation();
      restoreBtn.click();
    });

    restoreBtn.addEventListener("click", function () {
      var code = normalize(input.value);
      if (!code) {
        status.textContent = "Enter the full code, including NF- and all eight groups.";
        input.focus();
        return;
      }
      restoreBtn.disabled = true;
      status.textContent = "Checking the code…";
      lookup(root, code).then(function (r) {
        if (r.ok && r.data && r.data.credits) {
          saveCode(code);
          input.value = code;
          reportBalance(r.data.credits);
        } else if (r.status === 503) {
          status.textContent = "Paid balances are temporarily unavailable. Try again later.";
        } else {
          status.textContent = "That code could not be checked. Confirm every character and try again.";
        }
      }).catch(function () {
        status.textContent = "The balance service could not be reached. Try again in a moment.";
      }).then(function () { restoreBtn.disabled = false; });
    });

    buy.addEventListener("click", function () {
      var code = getCode();
      if (!code) code = createCode();
      if (!code) {
        status.textContent = "This browser cannot create a secure access code. Enable Web Crypto or use a current browser.";
        return;
      }
      saveCode(code);
      input.value = code;
      showNewCode(box, code);
      buy.disabled = true;
      checkoutLink.hidden = true;
      status.textContent = "Creating a secure checkout…";
      postJSON(url(root, "api/checkout"), { tool: tool, code: code }).then(function (r) {
        if (r.ok && r.data && r.data.checkoutUrl) {
          status.textContent = "Your code is ready. Save it, then continue to Waffo to pay.";
          checkoutLink.href = r.data.checkoutUrl;
          checkoutLink.hidden = false;
        } else if (r.data && r.data.error === "checkout_not_configured") {
          status.textContent = "Card checkout is not configured on this deployment. No charge was made.";
        } else {
          status.textContent = "Waffo checkout could not be started. Your code is saved; check its balance before trying again to avoid a duplicate payment.";
        }
      }).catch(function () {
        status.textContent = "The checkout service could not be reached. Your code is saved; check its balance before trying again.";
      }).then(function () { buy.disabled = false; });
    });

    if (!packPromise) {
      packPromise = requestJSON(url(root, "api/checkout")).catch(function () { return null; });
    }
    packPromise.then(function (r) {
      var pack = r && r.ok && r.data && r.data.packs && r.data.packs[tool];
      if (!pack) return;
      buy.hidden = false;
      buy.textContent = "Buy " + pack.credits + " paid " + noun + " credit" + (pack.credits === 1 ? "" : "s");
      packPrice.textContent = pack.priceLabel
        ? pack.priceLabel + " · one-time Waffo checkout"
        : "Price shown securely at Waffo checkout";
    });

    return box;
  }

  function openFor(form, quota) {
    if (!form) return null;
    var details = form.querySelector("[data-ai-access-details]");
    if (!details) return null;
    details.open = true;
    var slot = details.querySelector("[data-ai-access-slot]");
    var box = mount(slot, {
      root: details.getAttribute("data-root") || form.getAttribute("data-root") || "",
      tool: details.getAttribute("data-tool") || "review"
    });
    if (quota && box) {
      var status = box.querySelector(".ai-access-status");
      if (status && !status.textContent && quota.invalidCode) {
        status.textContent = "That access code is not valid. Check all eight groups and try again.";
        var input = box.querySelector("input");
        if (input) input.focus();
      } else if (status && !status.textContent && quota.paidUnavailable) {
        status.textContent = "The paid-credit service is temporarily unavailable. No provider request was made; try again shortly.";
      } else if (status && !status.textContent && quota.paidRemaining === 0) {
        status.textContent = "This code has no paid credits left for this tool.";
      }
    }
    if (typeof details.scrollIntoView === "function") {
      details.scrollIntoView({ block: "nearest" });
    }
    return box;
  }

  function wire() {
    Array.prototype.forEach.call(document.querySelectorAll("[data-ai-access-details]"), function (details) {
      var mounted = false;
      details.addEventListener("toggle", function () {
        if (!details.open || mounted) return;
        mounted = true;
        mount(details.querySelector("[data-ai-access-slot]"), {
          root: details.getAttribute("data-root") || "",
          tool: details.getAttribute("data-tool") || "review"
        });
      });
    });
  }

  function resume(options) {
    var params = new URLSearchParams(window.location.search);
    if (params.get("paid") !== "1") return;
    var status = options.status || null;
    var code = getCode();
    if (!code) {
      if (status) {
        status.textContent = "Returned from Waffo. If you saved an access code, open “Paid credits or access code” to restore it.";
      }
      return;
    }
    if (status) status.textContent = "Checking your paid-credit balance…";
    lookup(options.root || "", code).then(function (r) {
      var credits = r.ok && r.data && r.data.credits;
      var n = credits && Number(credits[options.tool]);
      if (status && Number.isFinite(n)) {
        status.textContent = n > 0
          ? n + " paid AI credit" + (n === 1 ? "" : "s") + " ready."
          : "No paid credits have arrived yet. If payment completed, open “Paid credits or access code” and check again shortly.";
      } else if (status) {
        status.textContent = "Payment return detected. Open “Paid credits or access code” to check your balance.";
      }
    }).catch(function () {
      if (status) status.textContent = "Payment return detected. Open “Paid credits or access code” to check your balance.";
    });
  }

  window.NFAccess = {
    normalize: normalize,
    getCode: getCode,
    headers: headers,
    updateQuota: updateQuota,
    mount: mount,
    openFor: openFor,
    resume: resume
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", wire);
  } else {
    wire();
  }
})();
