// Profile form: show a box only when it matters. The city is for hybrid or onsite work, the typed role is for "Other".
// Picking a resume narrows the role list to the person's field and level.
(function () {
  var at = function (id) { return document.getElementById(id); };
  var city = at("seek_city"), ways = [].slice.call(document.querySelectorAll('[name="work_mode"]'));
  function where() { city.hidden = !ways.some(function (w) { return w.checked && w.value !== "remote"; }); }
  if (city) { ways.forEach(function (w) { w.addEventListener("change", where); }); where(); }

  var pick = at("seeking"), box = at("seeking_other");
  if (!pick || !box) return;
  var typed = box.querySelector("input"), hint = at("seeking_hint"), form = pick.closest("form"), cv = form.querySelector('[name="resume"]'), turn = 0;
  function sync() { box.hidden = pick.value !== "other"; typed.required = !box.hidden; }
  pick.addEventListener("change", sync);
  sync();
  cv.addEventListener("change", function () {
    var file = cv.files[0], mine = ++turn, said = hint.textContent;
    if (!file || file.size > 5 * 1024 * 1024) return;
    var data = new FormData();
    data.append("csrf", form.querySelector('[name="csrf"]').value);
    data.append("resume", file);
    hint.textContent = "Reading your resume for roles that fit\u2026";
    fetch("/profile/resume/roles", {method: "POST", body: data}).then(function (r) { return r.json(); }).then(function (d) {
      if (mine !== turn) return;
      if (!d.groups.length) { hint.textContent = "Couldn't tell your field from this resume. Pick the closest role."; return; }
      var had = pick.value, other = pick.querySelector('option[value="other"]');
      [].slice.call(pick.querySelectorAll("optgroup")).forEach(function (g) { g.remove(); });
      d.groups.forEach(function (g) {
        var og = document.createElement("optgroup");
        og.label = g[0];
        g[1].forEach(function (name) { og.appendChild(new Option(name)); });
        pick.insertBefore(og, other);
      });
      pick.value = had;
      if (pick.selectedIndex < 0) { pick.value = "other"; typed.value = had; }  // keep what they had already picked
      hint.textContent = "Based on " + d.title + ", from your resume. Looking for something different? Pick Other.";
      pick.dispatchEvent(new Event("change", {bubbles: true}));
    }).catch(function () { if (mine === turn) hint.textContent = said; });
  });
})();

// How complete the profile is, live as they fill it in; a few sparks the moment it reaches 100%.
(function () {
  var box = document.getElementById("complete"), form = box && box.closest("form");
  if (!form) return;
  var parts = JSON.parse(box.getAttribute("data-parts")), bar = box.querySelector(".progress"), fill = bar.firstElementChild;
  var count = box.querySelector("p b"), next = box.querySelector("p span"), lit = false, saved = 0;
  function weight(ps) { return ps.reduce(function (n, p) { return n + (p[3] || 1); }, 0); }  // what earns trust counts more
  var total = weight(parts);
  function input(k) { return form.querySelector('[name="' + k + '"]'); }
  function done(k, had) {
    var el = input(k);
    if (!el) return k === "title" ? had || done("resume", false) : had;  // at sign-up the title is read from the resume
    if (el.type === "file") {
      if (el.files.length) return true;
      if (k === "photo") { var gone = input("photo_remove"); return had && !(gone && gone.checked); }
      return k === "resume" ? parts.some(function (p) { return p[0] === k && p[2]; }) : had;
    }
    if (k === "seeking" && el.value === "other") return !!input("seeking_other").value.trim();
    return !!el.value.trim();
  }
  var spots = {linkedin: '[form="li-photo"]', work: '#work input', roles: '#careers_url'};  // trust steps have no input of their own
  function go(k) {
    var el = input(k) || (spots[k] && document.querySelector(spots[k])) || input("resume"), fold = el.closest("details");
    if (fold) fold.open = true;
    el.scrollIntoView({block: "center"});
    el.focus({preventScroll: true});
  }
  function sync() {
    var left = parts.filter(function (p) { return !done(p[0], p[2]); });
    var pct = Math.floor(100 * (total - weight(left)) / total);
    fill.style.width = pct + "%";
    bar.setAttribute("aria-valuenow", pct);
    count.textContent = pct + "% complete";
    box.classList.toggle("full", pct === 100);
    next.textContent = "";
    if (left.length) {
      var b = document.createElement("button");
      b.type = "button";
      b.textContent = "Next: " + left[0][1];
      b.onclick = function () { go(left[0][0]); };
      next.appendChild(b);
    } else next.textContent = saved === 100 ? "Nicely done. Your profile has everything." : "That's everything. Save to keep it.";
    return pct;
  }
  function celebrate() {
    if (lit) return;
    lit = true;
    box.classList.add("pop");
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    var c = document.createElement("canvas"), w = c.width = innerWidth, h = c.height = innerHeight, g = c.getContext("2d");
    c.className = "sparks";
    document.body.appendChild(c);
    var r = bar.getBoundingClientRect(), y = Math.max(120, Math.min(h * .6, r.top - 60)), colours = ["#0E5A4E", "#2F9E86", "#E8B64C", "#E2735A", "#9FD3C3"], bits = [];
    [[.15, 0, 0], [.85, 180, -50], [.5, 360, -90]].forEach(function (b) {
      for (var i = 0; i < 34; i++) {
        var a = Math.PI * 2 * i / 34, v = 2 + Math.random() * 4.5;
        bits.push({x: r.left + r.width * b[0], y: Math.max(60, y + b[2]), vx: Math.cos(a) * v, vy: Math.sin(a) * v - 1.5, at: b[1], k: colours[i % 5], s: 2 + Math.random() * 2.5});
      }
    });
    var t0 = performance.now();
    (function draw(t) {
      var age = t - t0;
      g.clearRect(0, 0, w, h);
      bits.forEach(function (p) {
        var life = (age - p.at) / 1100;
        if (life < 0 || life > 1) return;
        p.x += p.vx; p.y += p.vy; p.vx *= .965; p.vy = p.vy * .965 + .07;
        g.globalAlpha = 1 - life * life;
        g.strokeStyle = p.k; g.lineWidth = p.s; g.lineCap = "round";
        g.beginPath(); g.moveTo(p.x, p.y); g.lineTo(p.x - p.vx * 2.2, p.y - p.vy * 2.2); g.stroke();
      });
      if (age < 1600) requestAnimationFrame(draw); else c.remove();
    })(t0);
  }
  saved = Math.floor(100 * weight(parts.filter(function (p) { return p[2]; })) / total);
  var was = sync();
  // Reached on saving (the title came from the resume). Otherwise it already went off while they typed.
  try { if (box.hasAttribute("data-party") && !sessionStorage.getItem("sparks")) celebrate(); sessionStorage.removeItem("sparks"); } catch (e) {}
  function changed() {
    var now = sync();
    if (now === 100 && was < 100) { celebrate(); try { sessionStorage.setItem("sparks", "1"); } catch (e) {} }
    was = now;
  }
  form.addEventListener("input", changed);
  form.addEventListener("change", changed);
  // Show the photo they picked straight away.
  var photo = input("photo");
  photo.addEventListener("change", function () {
    var file = photo.files[0], old = form.querySelector(".me-top .avatar");
    if (!file || !/^image\//.test(file.type)) return;
    var rd = new FileReader();
    rd.onload = function () { var im = new Image(); im.className = "avatar"; im.alt = ""; im.src = rd.result; old.replaceWith(im); };
    rd.readAsDataURL(file);
  });
})();
