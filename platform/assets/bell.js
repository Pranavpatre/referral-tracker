// The notification bell: opening it marks everything as seen; a click elsewhere or Escape closes it.
(function () {
  var bell = document.querySelector("details.bell");
  if (!bell) return;
  bell.addEventListener("toggle", function () {
    var count = bell.querySelector("summary i");
    if (!bell.open || !count) return;
    count.remove();
    bell.querySelector("summary").setAttribute("aria-label", "Notifications");
    fetch("/notifications/seen", {
      method: "POST", credentials: "same-origin", keepalive: true, redirect: "manual",
      body: new URLSearchParams({ csrf: bell.getAttribute("data-csrf") })
    }).catch(function () {});
  });
  document.addEventListener("click", function (ev) { if (!bell.contains(ev.target)) bell.open = false; });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape" && bell.open) { bell.open = false; bell.querySelector("summary").focus(); }
  });
})();
