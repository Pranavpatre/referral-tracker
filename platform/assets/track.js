// RefSort's own click counts for the admin heatmap: where on the page, and the label of the link or button.
// Also one signal per page that a person is here (mouse, touch, wheel or key), so bots can be left out of the counts.
// Never what anyone types. No cookies; sent only to refsort.com.
(function () {
  var screen = document.body && document.body.getAttribute("data-screen");
  if (!screen || !navigator.sendBeacon) return;
  var signs = ["pointermove", "pointerdown", "touchstart", "wheel", "keydown"];
  function here(ev) {
    if (!ev.isTrusted) return;
    signs.forEach(function (k) { document.removeEventListener(k, here, true); });
    navigator.sendBeacon("/t", new Blob([JSON.stringify({s: screen, here: 1})], {type: "application/json"}));
  }
  signs.forEach(function (k) { document.addEventListener(k, here, {capture: true, passive: true}); });
  document.addEventListener("click", function (ev) {
    var hit = ev.target.closest ? ev.target.closest("a,button,summary,label,input,select,textarea") : null;
    var label = "";
    if (hit && /^(A|BUTTON|SUMMARY)$/.test(hit.tagName)) label = hit.innerText || hit.getAttribute("aria-label") || "";
    else if (hit) label = hit.tagName.toLowerCase() + (hit.name ? ":" + hit.name : "");
    var w = document.documentElement.clientWidth;
    var data = {s: screen, x: Math.round(ev.pageX - w / 2), y: Math.round(ev.pageY), m: w < 768 ? 1 : 0,
                l: label.replace(/\s+/g, " ").trim().slice(0, 40)};
    navigator.sendBeacon("/t", new Blob([JSON.stringify(data)], {type: "application/json"}));
  }, true);
})();
