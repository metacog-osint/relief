/* Relief's world map: countries shaded by how much of what this year's UN-coordinated plans require is funded,
   with a dot on each country a WHO notice named in the last 12 months. Draws data/world.json (country outlines
   already projected to SVG path data at build time) with no map library and no outside request.

   ReliefMap.draw(box, world, data) where data = { names: {cc: name}, plans: {cc: {req, fund, n}},
   unpriced: {cc: [{name, fund}]} (plans that state no required amount for the country alone),
   notices: {cc: {n, first, day, disease}}, usd: fn, day: fn }.
   No HTML strings: every label goes in through textContent. Positions and sizes are set through the CSSOM and
   SVG attributes, which a Content-Security-Policy of style-src 'self' allows. */
(function () {
  "use strict";
  var NS = "http://www.w3.org/2000/svg";
  var DOT_PX = 4.5, RING_PX = 8, HIT_PX = 12, PIN_PX = 4;   // radii on screen, whatever the map's width
  var SMALL = 70;   // a shaded country whose outline's box is under this many square map units also gets a pin

  function svg(name, attrs, cls) {
    var e = document.createElementNS(NS, name);
    for (var k in attrs) { if (Object.prototype.hasOwnProperty.call(attrs, k)) { e.setAttribute(k, attrs[k]); } }
    if (cls) { e.setAttribute("class", cls); }
    return e;
  }
  function div(cls, text) {
    var e = document.createElement("div");
    e.className = cls;
    if (text !== undefined) { e.textContent = text; }
    return e;
  }

  // The four steps of the legend, from the share of the plans' requirements that is funded: 4 is the least funded.
  function bin(share) {
    if (share === null || share === undefined || isNaN(share)) { return 0; }
    return share < 0.25 ? 4 : share < 0.5 ? 3 : share < 0.75 ? 2 : 1;
  }
  function share(p) { return p && p.req > 0 ? p.fund / p.req : null; }

  // The shade of a country: "0" to "4" for its plans' funded share, "r" (hatched) when its only plans state no
  // required amount for it alone, "" when it has no plan.
  function shade(cc, data) {
    return data.plans[cc] ? String(bin(share(data.plans[cc]))) : (data.unpriced || {})[cc] ? "r" : "";
  }

  function lines(cc, data) {
    var p = data.plans[cc], w = data.notices[cc], u = (data.unpriced || {})[cc] || [], out = [];
    if (p) {
      var s = share(p);
      out.push([s === null ? "–" : Math.round(s * 100) + "% funded",
        "of " + data.usd(p.req) + " required by " + (p.n === 1 ? "its UN-coordinated plan" : p.n + " UN-coordinated plans") + (data.mixed ? "" : " this year")]);
    } else if (!u.length) {
      out.push(data.mixed ? ["No UN-coordinated plan", "current or listed for this year"] : ["No UN-coordinated plan", "this year"]);
    }
    u.forEach(function (x) {
      out.push([data.usd(x.fund) + " funded", "for this country under " + x.name + ", which states no required amount for it alone"]);
    });
    if (w) {
      out.push([w.n + (w.n === 1 ? " WHO notice" : " WHO notices"), "in the last 12 months; latest " + data.day(w.day) + ", " + w.disease]);
      if (w.first) { out.push(["First in two years", "one of them was WHO's first notice naming the country in two years"]); }
    }
    return out;
  }

  function draw(box, world, data) {
    while (box.firstChild) { box.removeChild(box.firstChild); }
    var vb = world.viewbox;
    var root = svg("svg", { viewBox: "0 0 " + vb[0] + " " + vb[1], role: "img", "aria-labelledby": "map-h map-sum" }, "mp-svg");
    var land = svg("g", {}, "mp-land"), pins = svg("g", {}, "mp-pins"), dots = svg("g", {}, "mp-dots");
    // Hatching, not a fifth shade: the share is unknown. The fill is set through the CSSOM so that url(#) means this page.
    var defs = svg("defs", {}), hatch = svg("pattern", { id: "mp-hatch", width: 4, height: 4, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" });
    hatch.appendChild(svg("rect", { width: 4, height: 4 }, "mp-hatch-bg"));
    hatch.appendChild(svg("rect", { width: 1.4, height: 4 }, "mp-hatch-line"));
    defs.appendChild(hatch);
    root.appendChild(defs);
    function paint(el, s) { if (s === "r") { el.style.fill = "url(#mp-hatch)"; } return el; }
    var sized = [];   // [circle, radius in screen pixels]
    var at = {};
    world.countries.forEach(function (c) {
      at[c.cc] = c.at;
      var s = shade(c.cc, data);
      var known = s || data.notices[c.cc];
      var path = svg("path", { d: c.d, "data-cc": c.cc }, "mp-c" + (s ? " mp-f" + s : "") + (known ? " mp-has" : ""));
      land.appendChild(paint(path, s));
    });
    root.appendChild(land);
    root.appendChild(pins);
    root.appendChild(dots);
    // On a narrow screen the map keeps a readable width and its box scrolls sideways; the tooltip sits outside
    // the scrolling box, so it is placed against what is on screen.
    var scroll = div("mp-scroll");
    scroll.appendChild(root);
    box.appendChild(scroll);

    // A shaded country too small to see at this scale also gets a pin of its shade on its spot.
    Array.prototype.forEach.call(land.querySelectorAll(".mp-c[class*='mp-f']"), function (path) {
      var cc = path.getAttribute("data-cc"), bb;
      try { bb = path.getBBox(); } catch (e) { return; }
      if (bb.width * bb.height >= SMALL) { return; }
      var s = shade(cc, data);
      var pin = paint(svg("circle", { cx: at[cc][0], cy: at[cc][1], "data-cc": cc }, "mp-pin mp-f" + s), s);
      pins.appendChild(pin);
      sized.push([pin, PIN_PX]);
    });
    Object.keys(data.notices).forEach(function (cc) {
      if (!at[cc]) { return; }
      var w = data.notices[cc], x = at[cc][0], y = at[cc][1];
      if (w.first) { var ring = svg("circle", { cx: x, cy: y }, "mp-ring"); dots.appendChild(ring); sized.push([ring, RING_PX]); }
      var dot = svg("circle", { cx: x, cy: y }, "mp-dot");
      var hit = svg("circle", { cx: x, cy: y, "data-cc": cc }, "mp-hit");
      dots.appendChild(dot); dots.appendChild(hit);
      sized.push([dot, DOT_PX]); sized.push([hit, HIT_PX]);
    });

    // Markers keep their size on screen at every map width, a little smaller on a narrow map so they do not
    // cover it. A box that scrolls sideways can take the keyboard's focus, so arrow keys scroll it.
    var centred = false;
    function size() {
      var w = root.getBoundingClientRect().width;
      if (!w) { return; }
      var unit = vb[0] / w, k = Math.max(0.7, Math.min(1, w / 800));
      sized.forEach(function (s) { s[0].setAttribute("r", (s[1] * (s[1] === HIT_PX ? 1 : k) * unit).toFixed(2)); });
      var over = scroll.scrollWidth > scroll.clientWidth + 1;
      if (over) {
        scroll.setAttribute("tabindex", "0"); scroll.setAttribute("role", "group");
        scroll.setAttribute("aria-label", "World map; scrolls sideways");
        if (!centred) { scroll.scrollLeft = (scroll.scrollWidth - scroll.clientWidth) * 0.55; centred = true; }
      } else {
        scroll.removeAttribute("tabindex"); scroll.removeAttribute("role"); scroll.removeAttribute("aria-label");
      }
    }
    size();
    if (window.ResizeObserver) { new ResizeObserver(size).observe(box); } else { window.addEventListener("resize", size); }

    // One tooltip for the whole map: the country's name, then its figures, the value first.
    var tip = div("mp-tip");
    tip.hidden = true;
    tip.setAttribute("role", "status");
    box.appendChild(tip);
    var shown = null, lit = null;
    function hide() {
      tip.hidden = true; shown = null;
      if (lit) { lit.classList.remove("mp-lit"); lit = null; }
    }
    function show(cc, ev) {
      if (shown !== cc) {
        while (tip.firstChild) { tip.removeChild(tip.firstChild); }
        tip.appendChild(div("mp-tip-h", data.names[cc] || cc));
        lines(cc, data).forEach(function (l) {
          var row = div("mp-tip-r");
          var v = document.createElement("b"); v.textContent = l[0];
          row.appendChild(v); row.appendChild(document.createTextNode(" " + l[1]));
          tip.appendChild(row);
        });
        if (lit) { lit.classList.remove("mp-lit"); }
        lit = land.querySelector('.mp-c[data-cc="' + cc + '"]');
        if (lit) { lit.classList.add("mp-lit"); }
        shown = cc;
      }
      tip.hidden = false;
      var r = box.getBoundingClientRect(), tw = tip.offsetWidth, th = tip.offsetHeight;
      var x = ev.clientX - r.left + 14, y = ev.clientY - r.top + 14;
      if (x + tw > r.width) { x = Math.max(0, ev.clientX - r.left - tw - 14); }
      if (x + tw > r.width) { x = Math.max(0, r.width - tw); }
      if (y + th > r.height) { y = Math.max(0, ev.clientY - r.top - th - 14); }
      tip.style.left = x + "px";
      tip.style.top = y + "px";
    }
    function over(ev) {
      var t = ev.target, cc = t && t.getAttribute ? t.getAttribute("data-cc") : null;
      if (cc && (shade(cc, data) || data.notices[cc])) { show(cc, ev); } else { hide(); }
    }
    root.addEventListener("pointermove", over);
    root.addEventListener("click", over);
    root.addEventListener("pointerleave", function (ev) { if (ev.pointerType !== "touch") { hide(); } });
    scroll.addEventListener("scroll", hide);
    document.addEventListener("click", function (ev) { if (!root.contains(ev.target)) { hide(); } });
  }

  window.ReliefMap = { draw: draw, bin: bin, shade: shade, lines: lines };
})();
