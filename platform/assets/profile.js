// Profile form: the city box only matters for onsite or hybrid work, so show it only then.
(function () {
  var mode = document.getElementById("work_mode"), city = document.getElementById("seek_city");
  if (!mode || !city) return;
  function sync() { city.hidden = mode.value !== "onsite" && mode.value !== "hybrid"; }
  mode.addEventListener("change", sync);
  sync();
})();
