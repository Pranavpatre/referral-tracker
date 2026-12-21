// Profile form: when the company is filled in and the careers page box is empty, ask RefSort for the company's
// careers page and put it in the box, with a note to check it. Nothing is saved until the person saves the form.
(function () {
  var box = document.getElementById("careers_url");
  var company = document.querySelector('input[name="company"]');
  if (!box || !company) return;
  var email = document.querySelector('input[name="work_email"]');
  var hint = box.parentNode.querySelector("small");
  if (!hint) { hint = document.createElement("small"); box.parentNode.appendChild(hint); }
  var original = hint.textContent, suggested = "", asked = "";

  function lookup() {
    var name = company.value.trim();
    if (!name || name === asked) return;
    if (box.value.trim() && box.value.trim() !== suggested) return; // never replace a link they typed
    asked = name;
    hint.textContent = "Looking up " + name + "'s careers page…";
    var q = "company=" + encodeURIComponent(name) + (email && email.value ? "&email=" + encodeURIComponent(email.value.trim()) : "");
    var stop = window.AbortController ? new AbortController() : null;
    var timer = setTimeout(function () { if (stop) stop.abort(); }, 20000);  // never leave "Looking up…" hanging
    fetch("/profile/careers/suggest?" + q, { credentials: "same-origin", signal: stop ? stop.signal : undefined })
      .then(function (r) { clearTimeout(timer); return r.json(); })
      .then(function (d) {
        if (company.value.trim() !== name) return; // they changed the company meanwhile
        if (d.url && (!box.value.trim() || box.value.trim() === suggested)) {
          box.value = suggested = d.url;
          box.classList.add("suggested");
        }
        hint.textContent = d.note || original;
      })
      .catch(function () {
        clearTimeout(timer);
        asked = "";
        hint.textContent = "Couldn't look it up. Paste your careers page link, or ";
        var again = document.createElement("button");
        again.type = "button"; again.className = "link"; again.textContent = "try again";
        again.onclick = lookup;
        hint.appendChild(again);
      });
  }

  company.addEventListener("change", lookup);
  if (email) email.addEventListener("change", function () { asked = ""; lookup(); });
  box.addEventListener("input", function () { box.classList.remove("suggested"); });
  if (!box.value.trim()) lookup();
  if (location.hash === "#careers_url") box.scrollIntoView({ block: "center" });
})();
