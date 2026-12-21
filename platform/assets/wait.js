// Check your email: once the link is clicked (in this browser or another), move on by itself.
(function () {
  var tries = 0;
  function check() {
    if (document.hidden || ++tries > 360) return;
    fetch("/check-email/status", { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (d) { if (d.next) location.href = d.next; })
      .catch(function () {});
  }
  setInterval(check, 5000);
  document.addEventListener("visibilitychange", check);
})();
