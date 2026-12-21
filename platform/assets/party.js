// Someone just made their referral page: open the share pop-up and set off two party poppers behind it.
(function () {
  var box = document.getElementById("party");
  if (!box || !box.showModal) return;
  box.showModal();
  // Reloading, or coming back to this page, doesn't celebrate again.
  if (/[?&](new|ready)=1/.test(location.search)) history.replaceState(null, "", location.pathname + location.search.replace(/[?&](new|ready)=1/, "").replace(/^&/, "?"));
  box.addEventListener("click", function (ev) { if (ev.target === box) box.close(); });

  // Both buttons copy their text, as edited here, and open LinkedIn: the profile to paste it into, or a new post with it filled in.
  box.querySelectorAll("a[data-share]").forEach(function (a) {
    var text = document.getElementById(a.getAttribute("data-share")), label = a.textContent;
    a.addEventListener("click", function () {
      if (a.id === "party-post") a.href = "https://www.linkedin.com/feed/?shareActive=true&text=" + encodeURIComponent(text.value);
      // Copied at once, not in the background: the new tab takes the focus, and a late copy would be refused.
      text.select();
      var ok = document.execCommand("copy");
      if (!ok && navigator.clipboard) navigator.clipboard.writeText(text.value).catch(function () {});
      if (!ok) return;
      a.textContent = "Copied. Opening LinkedIn";
      setTimeout(function () { a.textContent = label; }, 2500);
    });
  });

  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  var c = document.createElement("canvas"), g = c.getContext("2d"), w = innerWidth, h = innerHeight, d = Math.min(2, devicePixelRatio || 1);
  c.width = w * d; c.height = h * d; c.className = "sparks"; c.setAttribute("aria-hidden", "true");
  box.appendChild(c);  // inside the dialog, or it would sit under it
  var colours = ["#0E5A4E", "#2F9E86", "#E8B64C", "#E2735A", "#9FD3C3"], bits = [], power = Math.sqrt(h) * .75;
  [[0, 1, 0], [w, -1, 160]].forEach(function (popper) {
    for (var i = 0; i < 60; i++) {
      var a = (35 + Math.random() * 45) * Math.PI / 180, v = power * (.45 + Math.random() * .65);
      bits.push({x: popper[0], y: h * .85, vx: Math.cos(a) * v * popper[1] * Math.min(1, w / 900 + .25), vy: -Math.sin(a) * v, at: popper[2] + Math.random() * 90,
                 k: colours[i % 5], s: 6 + Math.random() * 6, r: Math.random() * 6, spin: (Math.random() - .5) * .3, round: i % 4 === 0});
    }
  });
  var t0 = performance.now(), last = t0;
  (function draw(t) {
    var age = t - t0, step = Math.min(3, Math.max(0, t - last) / 16.7);  // same speed on every screen
    last = t;
    g.setTransform(d, 0, 0, d, 0, 0);
    g.clearRect(0, 0, w, h);
    bits.forEach(function (p) {
      var life = (age - p.at) / 2600;
      if (life < 0 || life > 1) return;
      var drag = Math.pow(.965, step);
      p.x += p.vx * step; p.y += p.vy * step; p.vx *= drag; p.vy = p.vy * drag + .32 * step; p.r += p.spin * step;
      g.save();
      g.globalAlpha = Math.min(1, (1 - life) * 2.5);
      g.fillStyle = p.k;
      g.translate(p.x, p.y); g.rotate(p.r);
      if (p.round) { g.beginPath(); g.arc(0, 0, p.s / 2.4, 0, 7); g.fill(); }
      else { g.scale(1, Math.cos(p.r * 2)); g.fillRect(-p.s / 2, -p.s / 4, p.s, p.s / 2); }
      g.restore();
    });
    if (age < 2900 && box.open) requestAnimationFrame(draw); else c.remove();
  })(t0);
})();
