// Profile form: the city box only matters for onsite work, so show it only when Onsite is chosen.
(function () {
  var mode = document.getElementById("work_mode"), city = document.getElementById("seek_city");
  if (!mode || !city) return;
  function sync() { city.hidden = mode.value !== "onsite"; }
  mode.addEventListener("change", sync);
  sync();
})();
