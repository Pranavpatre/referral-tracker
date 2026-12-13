// Admin heatmap: draws the recorded clicks over the page shown in the frame.
(function () {
  var frame = document.getElementById("heat-frame"), canvas = document.getElementById("heat-canvas");
  if (!frame || !canvas) return;
  var pts = JSON.parse(canvas.getAttribute("data-points") || "[]");
  function draw() {
    var W = frame.clientWidth, H = frame.clientHeight, g = canvas.getContext("2d");
    canvas.width = W; canvas.height = H;
    g.globalCompositeOperation = "lighter";
    pts.forEach(function (p) {
      var x = W / 2 + p[0], y = p[1], r = 26, grad = g.createRadialGradient(x, y, 0, x, y, r);
      grad.addColorStop(0, "rgba(255,70,0,0.45)"); grad.addColorStop(1, "rgba(255,70,0,0)");
      g.fillStyle = grad; g.fillRect(x - r, y - r, 2 * r, 2 * r);
    });
  }
  frame.addEventListener("load", draw);
  if (frame.contentDocument && frame.contentDocument.readyState === "complete") draw();
})();
