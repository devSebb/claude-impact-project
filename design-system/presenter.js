/* Presenter mode: load in <head>. See core/presenter.py.
   On: ?details=0, or window.QWELL_PRESENTER (DEMO_PRESENTER=1). Off: ?details=1.
   In presenter mode, .detail is hidden until "Show details" is pressed; .pres shows only in presenter mode. */
(function () {
  var q = new URLSearchParams(location.search).get("details");
  var on = q === "0" ? true : q === "1" ? false : !!window.QWELL_PRESENTER;
  var root = document.documentElement;
  root.classList.toggle("presenter", on);
  // Inside the console's frame the console already shows the QWELL header and rainbow band: don't repeat them.
  root.classList.toggle("in-frame", window.self !== window.top);
  var css = document.createElement("style");
  css.textContent =
    ".in-frame body::before,.in-frame .q-header{display:none !important}" +
    ".presenter:not(.details-open) .detail{display:none !important}" +
    "html:not(.presenter) .pres{display:none !important}" +
    ".q-details-toggle{position:fixed;right:16px;bottom:16px;z-index:50;font:600 14px/20px var(--q-font,system-ui);" +
    "color:var(--q-ink-muted,#5F5B66);background:var(--q-white,#fff);border:1.5px solid var(--q-track,#E6E0D9);" +
    "border-radius:999px;padding:6px 14px;cursor:pointer}" +
    ".q-details-toggle:hover{color:var(--q-ink,#24212B);border-color:var(--q-ink,#24212B)}";
  document.head.appendChild(css);
  if (!on) return;
  document.addEventListener("DOMContentLoaded", function () {
    var t = document.createElement("button");
    t.type = "button";
    t.className = "q-details-toggle quiet";
    t.textContent = "Show details";
    t.setAttribute("aria-pressed", "false");
    t.onclick = function () {
      var open = root.classList.toggle("details-open");
      t.textContent = open ? "Hide details" : "Show details";
      t.setAttribute("aria-pressed", String(open));
    };
    var slot = document.querySelector("[data-details-slot]");  // a page may place it; default: bottom right
    if (slot) { t.style.position = "static"; slot.appendChild(t); } else document.body.appendChild(t);
  });
})();
