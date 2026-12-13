// Reply kit: copy buttons. Each button copies the text box named in data-copy, as the user has edited it.
document.querySelectorAll("button[data-copy]").forEach(function (b) {
  var label = b.textContent;
  b.addEventListener("click", function () {
    var box = document.getElementById(b.getAttribute("data-copy"));
    if (!box) return;
    var done = function () {
      b.textContent = "Copied";
      setTimeout(function () { b.textContent = label; }, 1600);
    };
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(box.value).then(done, function () { box.select(); document.execCommand("copy"); done(); });
    } else {
      box.select();
      document.execCommand("copy");
      done();
    }
  });
});
