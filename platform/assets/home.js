// The home page video: a pause button, and no autoplay for anyone who asked their device for less motion.
(function () {
  var v = document.getElementById("hero-video"), b = document.getElementById("hero-pause");
  if (!v || !b) return;
  function label() { b.setAttribute("aria-label", v.paused ? "Play the video" : "Pause the video"); b.classList.toggle("paused", v.paused); }
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { v.removeAttribute("autoplay"); v.pause(); }
  b.hidden = false;
  b.addEventListener("click", function () { if (v.paused) v.play(); else v.pause(); });
  v.addEventListener("play", label); v.addEventListener("pause", label); label();
})();
