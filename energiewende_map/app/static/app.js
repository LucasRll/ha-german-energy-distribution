/* Energiewende Live – map frontend (no external dependencies). */
(() => {
  "use strict";

  const GROUPS = [
    { key: "wind_onshore", label: "Wind an Land", color: "#5b8def" },
    { key: "wind_offshore", label: "Wind auf See", color: "#2c6fc2" },
    { key: "solar", label: "Solar", color: "#f2c94c" },
    { key: "biomass", label: "Biomasse", color: "#3fbf6a" },
    { key: "hydro", label: "Wasserkraft", color: "#2ec4b6" },
    { key: "gas", label: "Erdgas", color: "#f08a3c" },
    { key: "coal", label: "Kohle", color: "#d64045" },
    { key: "other", label: "Sonstige", color: "#8a8f98" },
    { key: "storage", label: "Speicher", color: "#e86bb0" },
  ];
  const GROUP = Object.fromEntries(GROUPS.map((g) => [g.key, g]));

  // inner point (at the border) and outer point (label) as [lon, lat]
  const NEIGHBOURS = {
    NO: { name: "Norwegen", a: [8.6, 54.2], b: [7.6, 56.9] },
    DK: { name: "Dänemark", a: [9.4, 54.85], b: [9.9, 56.4] },
    SE: { name: "Schweden", a: [10.9, 54.1], b: [12.9, 55.9] },
    PL: { name: "Polen", a: [14.6, 52.5], b: [16.9, 52.9] },
    CZ: { name: "Tschechien", a: [13.2, 50.4], b: [15.4, 49.8] },
    AT: { name: "Österreich", a: [12.9, 47.8], b: [14.4, 47.2] },
    CH: { name: "Schweiz", a: [8.4, 47.7], b: [8.0, 46.5] },
    FR: { name: "Frankreich", a: [7.9, 48.6], b: [5.5, 48.0] },
    LU: { name: "Luxemburg", a: [6.45, 49.75], b: [5.6, 49.25] },
    BE: { name: "Belgien", a: [6.2, 50.6], b: [4.4, 50.8] },
    NL: { name: "Niederlande", a: [6.8, 52.4], b: [4.8, 52.7] },
  };

  const CITIES = [
    ["Hamburg", 9.99, 53.55], ["Bremen", 8.8, 53.08], ["Berlin", 13.4, 52.52],
    ["Hannover", 9.73, 52.37], ["Magdeburg", 11.63, 52.13], ["Leipzig", 12.37, 51.34],
    ["Dresden", 13.74, 51.05], ["Köln", 6.96, 50.94], ["Frankfurt", 8.68, 50.11],
    ["Nürnberg", 11.08, 49.45], ["Stuttgart", 9.18, 48.78], ["München", 11.58, 48.14],
  ];

  const $ = (id) => document.getElementById(id);
  const cv = { base: $("base"), plants: $("plants"), wind: $("wind"), fx: $("fx") };
  const ctx = Object.fromEntries(Object.entries(cv).map(([k, c]) => [k, c.getContext("2d")]));

  let geo = null, plants = null, state = null, plantsVersion = null;
  let W = 0, H = 0, DPR = 1, proj = null, FS = 1;
  let plantLayers = {};       // key -> {crisp, glow, pts}
  // zoom/pan: screen = baseProjection * z + (tx, ty)
  let view = { z: 1, tx: 0, ty: 0 };
  let renderedView = { z: 1, tx: 0, ty: 0 }; // view the cached layers were drawn at
  let baseProj = null;
  const baseBuf = document.createElement("canvas");
  const MAX_ZOOM = 12;
  let particles = [];

  const fmt = (v, d = 1) => (v == null || isNaN(v)) ? "–"
    : Number(v).toLocaleString("de-DE", { minimumFractionDigits: d, maximumFractionDigits: d });
  const hhmm = (t) => new Date(t * 1000).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Berlin" });

  // ------------------------------------------------------------ projection
  const KX = Math.cos((51.2 * Math.PI) / 180);
  function makeProjection() {
    const wide = W / DPR > 820;
    const left = wide ? 230 * DPR : 0;
    const right = wide ? 340 * DPR : 0;
    const box = { lon0: 3.4, lon1: 17.6, lat0: 45.9, lat1: 57.4 };
    const bw = (box.lon1 - box.lon0) * KX, bh = box.lat1 - box.lat0;
    const aw = W - left - right, ah = H - 30 * DPR;
    const s = Math.min(aw / bw, ah / bh);
    const cx = left + aw / 2, cy = ah / 2 + 4 * DPR;
    const lonC = (box.lon0 + box.lon1) / 2, latC = (box.lat0 + box.lat1) / 2;
    return {
      s,
      p: (lon, lat) => [cx + (lon - lonC) * KX * s, cy - (lat - latC) * s],
      inv: (x, y) => [(x - cx) / (KX * s) + lonC, latC - (y - cy) / s],
    };
  }

  function applyView() {
    const b = baseProj, { z, tx, ty } = view;
    proj = {
      s: b.s * z,
      s0: b.s,
      p: (lon, lat) => { const [x, y] = b.p(lon, lat); return [x * z + tx, y * z + ty]; },
      inv: (x, y) => b.inv((x - tx) / z, (y - ty) / z),
    };
  }

  // transform that maps a layer rendered at renderedView onto the current view
  function layerTransform(c) {
    const k = view.z / renderedView.z;
    c.setTransform(k, 0, 0, k, view.tx - renderedView.tx * k, view.ty - renderedView.ty * k);
  }

  // -------------------------------------------------------------- base map
  function ring(c, pts) {
    pts.forEach(([lon, lat], i) => {
      const [x, y] = proj.p(lon, lat);
      i ? c.lineTo(x, y) : c.moveTo(x, y);
    });
  }

  function blitBase() {
    const c = ctx.base;
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.fillStyle = "#0a0c0f";
    c.fillRect(0, 0, W, H);
    layerTransform(c);
    c.drawImage(baseBuf, 0, 0);
    c.setTransform(1, 0, 0, 1, 0, 0);
  }

  function drawBase() {
    baseBuf.width = W; baseBuf.height = H;
    const c = baseBuf.getContext("2d");
    c.fillStyle = "#0a0c0f";
    c.fillRect(0, 0, W, H);
    if (!geo) return;
    c.lineJoin = "round";
    for (const country of geo.countries) {
      if (country.de) continue;
      c.beginPath();
      country.rings.forEach((r) => ring(c, r));
      c.fillStyle = "#14171b";
      c.fill();
      c.strokeStyle = "rgba(255,255,255,0.13)";
      c.lineWidth = 0.8 * DPR;
      c.stroke();
    }
    const de = geo.countries.find((x) => x.de);
    if (de) {
      c.beginPath();
      de.rings.forEach((r) => ring(c, r));
      c.fillStyle = "#1a1e23";
      c.fill();
      c.strokeStyle = "rgba(255,255,255,0.16)";
      c.lineWidth = 0.7 * DPR;
      c.beginPath();
      geo.stateBorders.forEach((l) => ring(c, l));
      c.stroke();
      c.beginPath();
      de.rings.forEach((r) => ring(c, r));
      c.strokeStyle = "rgba(255,255,255,0.6)";
      c.lineWidth = 1.2 * DPR;
      c.stroke();
    }
    // let distant countries sink softly into the background
    const [gx, gy] = proj.p(10.4, 51.2);
    const r0 = proj.s0 * 6 * view.z, r1 = proj.s0 * 12 * view.z;
    const vg = c.createRadialGradient(gx, gy, r0, gx, gy, r1);
    vg.addColorStop(0, "rgba(10,12,15,0)");
    vg.addColorStop(1, "rgba(10,12,15,1)");
    c.fillStyle = vg;
    c.fillRect(0, 0, W, H);
  }

  function drawCities(c) {
    c.font = `600 ${11 * DPR * FS}px Inter, system-ui, sans-serif`;
    c.textAlign = "center";
    for (const [name, lon, lat] of CITIES) {
      const [x, y] = proj.p(lon, lat);
      c.fillStyle = "rgba(255,255,255,0.9)";
      c.beginPath(); c.arc(x, y, 1.6 * DPR, 0, 7); c.fill();
      c.lineWidth = 3 * DPR; c.strokeStyle = "rgba(10,12,15,0.85)";
      c.strokeText(name, x, y - 5 * DPR);
      c.fillText(name, x, y - 5 * DPR);
    }
  }

  // ------------------------------------------------------------ plant dots
  function buildPlantLayers() {
    plantLayers = {};
    if (!plants || !plants.groups) return;
    const r = Math.max(0.5 * DPR, proj.s0 * 0.0085 * Math.sqrt(view.z));
    for (const g of GROUPS) {
      const pts = (plants.groups[g.key] || []).map(([lon, lat]) => proj.p(lon, lat));
      if (!pts.length) continue;
      const crisp = document.createElement("canvas");
      crisp.width = W; crisp.height = H;
      const cc = crisp.getContext("2d");
      cc.fillStyle = g.color;
      cc.beginPath();
      for (const [x, y] of pts) { cc.moveTo(x + r, y); cc.arc(x, y, r, 0, 6.283); }
      cc.fill();
      const glow = document.createElement("canvas");
      glow.width = W; glow.height = H;
      const gc = glow.getContext("2d");
      gc.filter = `blur(${2.5 * DPR}px)`;
      gc.drawImage(crisp, 0, 0);
      plantLayers[g.key] = { crisp, glow, pts };
    }
  }

  const shownCf = {};
  function capacityFactor(key) {
    if (!state || !state.power) return 0.3;
    const gen = state.power.groups_gw[key] || 0;
    const inst = (state.installed_gw || {})[key] || 1;
    return Math.max(0, Math.min(1, gen / inst));
  }

  let lastPlantDraw = 0;
  function drawPlants(t) {
    if (t - lastPlantDraw < 50) return; // ~20 fps is plenty
    lastPlantDraw = t;
    const c = ctx.plants;
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.clearRect(0, 0, W, H);
    layerTransform(c);
    c.globalCompositeOperation = "lighter";
    GROUPS.forEach((g, i) => {
      const L = plantLayers[g.key];
      if (!L) return;
      // Visibility follows how much of the installed capacity is producing
      // right now: idle categories (e.g. solar at night) almost disappear.
      // The value eases towards new data instead of jumping.
      const target = capacityFactor(g.key);
      const cur = shownCf[g.key] ?? target;
      const cf = cur + (target - cur) * 0.06;
      shownCf[g.key] = cf;
      const pulse = 0.92 + 0.08 * Math.sin(t / 900 + i * 1.7);
      // ~55 % of installed capacity is about the practical maximum -> full brightness
      const a = Math.pow(Math.min(1, cf / 0.55), 0.85) * pulse;
      const crisp = 0.04 + 0.96 * a;
      if (crisp < 0.02) return;
      c.globalAlpha = Math.min(1, a * 1.1);
      c.drawImage(L.glow, 0, 0);
      c.globalAlpha = Math.min(1, crisp);
      c.drawImage(L.crisp, 0, 0);
    });
    c.globalAlpha = 1;
    c.globalCompositeOperation = "source-over";
    c.setTransform(1, 0, 0, 1, 0, 0);
  }

  // A few plants light up softly now and then. Each glint fades in and out
  // over ~2 s; categories that currently produce more glint more often.
  const glints = [];
  const MAX_GLINTS = 6, GLINT_MS = 2200;
  const reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let lastGlint = 0;

  function sparkle(c, t) {
    if (reducedMotion) return;
    // spawn about one glint per 0.6 s, category weighted by output
    if (glints.length < MAX_GLINTS && t - lastGlint > 600) {
      lastGlint = t;
      const weights = GROUPS.map((g) => (plantLayers[g.key] ? capacityFactor(g.key) : 0));
      const total = weights.reduce((x, y) => x + y, 0);
      if (total > 0) {
        let r = Math.random() * total, i = 0;
        while (r > weights[i]) r -= weights[i++];
        const L = plantLayers[GROUPS[i].key];
        const [px, py] = L.pts[(Math.random() * L.pts.length) | 0];
        // store in base-map coordinates so glints follow zoom and pan
        const k = renderedView.z;
        glints.push({ bx: (px - renderedView.tx) / k, by: (py - renderedView.ty) / k,
          color: GROUPS[i].color, born: t });
      }
    }
    for (let i = glints.length - 1; i >= 0; i--) {
      const gl = glints[i];
      const age = (t - gl.born) / GLINT_MS;
      if (age >= 1) { glints.splice(i, 1); continue; }
      const a = Math.sin(Math.PI * age); // smooth in and out
      const x = gl.bx * view.z + view.tx, y = gl.by * view.z + view.ty;
      if (x < -20 || y < -20 || x > W + 20 || y > H + 20) continue;
      const R = 6 * DPR;
      const grd = c.createRadialGradient(x, y, 0, x, y, R);
      grd.addColorStop(0, `rgba(255,255,255,${0.75 * a})`);
      grd.addColorStop(0.35, gl.color + Math.round(160 * a).toString(16).padStart(2, "0"));
      grd.addColorStop(1, gl.color + "00");
      c.fillStyle = grd;
      c.fillRect(x - R, y - R, 2 * R, 2 * R);
    }
  }

  // ------------------------------------------------------------ wind field
  function windAt(lon, lat) {
    const w = state && state.wind;
    if (!w) return null;
    const fx = (lon - w.lon0) / w.step, fy = (lat - w.lat0) / w.step;
    if (fx < 0 || fy < 0 || fx > w.cols - 1 || fy > w.rows - 1) return null;
    const x0 = Math.floor(fx), y0 = Math.floor(fy);
    const x1 = Math.min(x0 + 1, w.cols - 1), y1 = Math.min(y0 + 1, w.rows - 1);
    const tx = fx - x0, ty = fy - y0;
    const at = (arr, x, y) => arr[y * w.cols + x];
    const bil = (arr) =>
      at(arr, x0, y0) * (1 - tx) * (1 - ty) + at(arr, x1, y0) * tx * (1 - ty) +
      at(arr, x0, y1) * (1 - tx) * ty + at(arr, x1, y1) * tx * ty;
    return [bil(w.u), bil(w.v)];
  }

  const TRAIL = 10; // positions kept per particle

  function windRect() {
    const [x0, y1] = proj.p(DE_BOX.lon0 - 1.2, DE_BOX.lat0 - 1);
    const [x1, y0] = proj.p(DE_BOX.lon1 + 1.2, DE_BOX.lat1 + 1);
    return [Math.max(0, x0), Math.max(0, y0), Math.min(W, x1), Math.min(H, y1)];
  }

  function spawn(p) {
    const [x0, y0, x1, y1] = windRect();
    p.trail = [x0 + Math.random() * Math.max(0, x1 - x0), y0 + Math.random() * Math.max(0, y1 - y0)];
    p.age = 0;
    p.life = 60 + Math.random() * 90;
    return p;
  }

  // The wind layer is cleared completely every frame and each particle draws
  // its own short trail. Fading old frames instead would leave a faint
  // residue (8-bit alpha never reaches 0) that shows up as a bright box.
  function drawWind() {
    const c = ctx.wind;
    c.clearRect(0, 0, W, H);
    if (!state || !state.wind) return;
    const w = state.wind;
    const [bx0, by0, bx1, by1] = windRect();
    const target = Math.round((Math.max(0, bx1 - bx0) * Math.max(0, by1 - by0)) / (DPR * DPR) / 220);
    while (particles.length < target) particles.push(spawn({}));
    particles.length = Math.min(particles.length, target);
    const k = 0.18 * DPR;
    const LEVELS = 6;
    const buckets = Array.from({ length: LEVELS }, () => []);
    for (const p of particles) {
      const n = p.trail.length;
      const x = p.trail[n - 2], y = p.trail[n - 1];
      const [lon, lat] = proj.inv(x, y);
      const uv = windAt(lon, lat);
      if (!uv || ++p.age > p.life) { spawn(p); continue; }
      p.trail.push(x + uv[0] * k, y - uv[1] * k);
      if (p.trail.length > TRAIL * 2) p.trail.splice(0, 2);
      const f = Math.min(windFade(lon, lat, w), Math.min(p.age, p.life - p.age) / 15);
      if (f > 0.02 && p.trail.length >= 4) buckets[Math.min(LEVELS - 1, Math.floor(f * LEVELS))].push(p.trail);
    }
    c.lineWidth = 0.9 * DPR;
    c.lineCap = "round";
    c.lineJoin = "round";
    buckets.forEach((trails, i) => {
      if (!trails.length) return;
      c.beginPath();
      for (const t of trails) {
        c.moveTo(t[0], t[1]);
        for (let j = 2; j < t.length; j += 2) c.lineTo(t[j], t[j + 1]);
      }
      c.strokeStyle = `rgba(220,230,255,${(0.3 * (i + 0.5)) / LEVELS})`;
      c.stroke();
    });
  }

  // Wind is strongest over Germany and fades out softly towards the
  // surrounding countries, long before the edge of the wind grid is reached.
  const DE_BOX = { lon0: 5.9, lon1: 15.0, lat0: 47.3, lat1: 55.1 };
  const smooth = (x) => { x = Math.max(0, Math.min(1, x)); return x * x * (3 - 2 * x); };
  function windFade(lon, lat, w) {
    const dx = Math.max(DE_BOX.lon0 - lon, 0, lon - DE_BOX.lon1) * KX;
    const dy = Math.max(DE_BOX.lat0 - lat, 0, lat - DE_BOX.lat1);
    const outside = smooth(1 - Math.hypot(dx, dy) / 1.1);
    const edge = Math.min(lon - w.lon0, w.lon0 + (w.cols - 1) * w.step - lon,
      lat - w.lat0, w.lat0 + (w.rows - 1) * w.step - lat);
    return Math.min(outside, smooth(edge / 1.0));
  }

  // ----------------------------------------------------------- border flows
  function drawFlows(c, t) {
    const flows = state && state.flows && state.flows.flows_gw;
    c.font = `700 ${11 * DPR * FS}px Inter, system-ui, sans-serif`;
    c.textAlign = "center";
    for (const [key, n] of Object.entries(NEIGHBOURS)) {
      const v = flows ? flows[key] : null;
      const A = proj.p(...n.a), B = proj.p(...n.b);
      const mag = Math.abs(v || 0);
      const active = v != null && mag >= 0.05;
      if (active) {
        // line thickness shows the amount (≈ 1.8 px per GW, capped at 8 GW)
        const w = (1 + Math.min(mag, 8) * 1.8) * DPR;
        c.lineCap = "round";
        c.setLineDash([]);
        c.beginPath(); c.moveTo(...A); c.lineTo(...B);
        c.strokeStyle = "rgba(255,255,255,0.08)";
        c.lineWidth = w + 6 * DPR;
        c.stroke();
        c.strokeStyle = "rgba(255,255,255,0.4)";
        c.lineWidth = w;
        c.stroke();
        // slow, constant flow: export = away from Germany, import = towards it
        const dir = v < 0 ? 1 : -1;
        const dash = Math.max(3 * DPR, w * 0.6);
        c.setLineDash([dash, dash * 2.2]);
        c.lineDashOffset = -dir * (t / 1000) * 7 * DPR;
        c.strokeStyle = "rgba(255,255,255,0.9)";
        c.lineWidth = w * 0.55;
        c.lineCap = "butt";
        c.stroke();
        c.setLineDash([]);
      } else {
        c.setLineDash([2 * DPR, 4 * DPR]);
        c.strokeStyle = "rgba(255,255,255,0.18)";
        c.lineWidth = 1 * DPR;
        c.beginPath(); c.moveTo(...A); c.lineTo(...B); c.stroke();
        c.setLineDash([]);
      }
      const above = B[1] < A[1];
      const ty = above ? B[1] - 18 * DPR * FS : B[1] + 14 * DPR * FS;
      const sub = v == null ? "keine Daten" : !active ? "kein Stromfluss"
        : `${v < 0 ? "Export" : "Import"} ${fmt(mag)} GW`;
      c.lineWidth = 3 * DPR; c.strokeStyle = "rgba(10,12,15,0.85)";
      c.font = `700 ${11 * DPR * FS}px Inter, system-ui, sans-serif`;
      c.strokeText(n.name, B[0], ty); c.fillStyle = "#fff"; c.fillText(n.name, B[0], ty);
      c.font = `500 ${10 * DPR * FS}px Inter, system-ui, sans-serif`;
      c.strokeText(sub, B[0], ty + 12 * DPR * FS); c.fillStyle = "#c9ced6"; c.fillText(sub, B[0], ty + 12 * DPR * FS);
    }
  }

  // ------------------------------------------------------------- main loop
  function frame(t) {
    drawPlants(t);
    drawWind();
    const c = ctx.fx;
    c.clearRect(0, 0, W, H);
    sparkle(c, t);
    drawFlows(c, t);
    drawCities(c);
    requestAnimationFrame(frame);
  }

  function resize() {
    DPR = Math.min(window.devicePixelRatio || 1, 2);
    const r = cv.base.getBoundingClientRect();
    W = Math.round(r.width * DPR); H = Math.round(r.height * DPR);
    for (const c of Object.values(cv)) { c.width = W; c.height = H; }
    baseProj = makeProjection();
    view = { z: 1, tx: 0, ty: 0 };
    applyView();
    FS = Math.max(0.72, Math.min(1, W / DPR / 1100));
    particles = [];
    rerender();
    drawPriceChart();
  }

  // ------------------------------------------------------------ zoom & pan
  function rerender() {
    renderedView = { ...view };
    drawBase();
    buildPlantLayers();
    blitBase();
    lastPlantDraw = 0;
  }

  let rerenderTimer = null;
  function setView(z, tx, ty) {
    z = Math.max(1, Math.min(MAX_ZOOM, z));
    // keep the map covering the screen
    tx = Math.min(0, Math.max(W - W * z, tx));
    ty = Math.min(0, Math.max(H - H * z, ty));
    const old = view;
    if (z === old.z && tx === old.tx && ty === old.ty) return;
    view = { z, tx, ty };
    applyView();
    // move live wind trails along with the map
    const k = z / old.z;
    for (const p of particles) {
      for (let j = 0; j < p.trail.length; j += 2) {
        p.trail[j] = (p.trail[j] - old.tx) * k + tx;
        p.trail[j + 1] = (p.trail[j + 1] - old.ty) * k + ty;
      }
    }
    blitBase();
    lastPlantDraw = 0;
    cv.fx.style.touchAction = z > 1 ? "none" : "pan-y";
    $("zreset").disabled = z === 1;
    clearTimeout(rerenderTimer);
    rerenderTimer = setTimeout(rerender, 220); // sharp redraw once the gesture pauses
  }

  function zoomAt(sx, sy, factor) {
    const z = Math.max(1, Math.min(MAX_ZOOM, view.z * factor));
    const f = z / view.z;
    setView(z, sx - (sx - view.tx) * f, sy - (sy - view.ty) * f);
  }

  function setupZoom() {
    const el = cv.fx;
    el.style.touchAction = "pan-y";
    const pos = (e) => { const r = el.getBoundingClientRect(); return [(e.clientX - r.left) * DPR, (e.clientY - r.top) * DPR]; };
    el.addEventListener("wheel", (e) => {
      e.preventDefault();
      const [x, y] = pos(e);
      const dy = e.deltaMode === 1 ? e.deltaY * 33 : e.deltaY;
      zoomAt(x, y, Math.exp(-dy * 0.0016));
    }, { passive: false });
    el.addEventListener("dblclick", (e) => { const [x, y] = pos(e); zoomAt(x, y, 2); });

    const pointers = new Map();
    let last = null; // {x, y, d}
    const gesture = () => {
      const pts = [...pointers.values()];
      const x = pts.reduce((a, p) => a + p[0], 0) / pts.length;
      const y = pts.reduce((a, p) => a + p[1], 0) / pts.length;
      const d = pts.length > 1 ? Math.hypot(pts[0][0] - pts[1][0], pts[0][1] - pts[1][1]) : 0;
      return { x, y, d };
    };
    el.addEventListener("pointerdown", (e) => {
      pointers.set(e.pointerId, pos(e));
      el.setPointerCapture(e.pointerId);
      last = gesture();
      el.style.cursor = "grabbing";
    });
    el.addEventListener("pointermove", (e) => {
      if (!pointers.has(e.pointerId)) return;
      pointers.set(e.pointerId, pos(e));
      const g = gesture();
      if (pointers.size > 1 && last.d > 0 && g.d > 0) {
        const f = g.d / last.d;
        const z = Math.max(1, Math.min(MAX_ZOOM, view.z * f));
        const k = z / view.z;
        setView(z, g.x - (last.x - view.tx) * k, g.y - (last.y - view.ty) * k);
      } else if (pointers.size === 1) {
        setView(view.z, view.tx + g.x - last.x, view.ty + g.y - last.y);
      }
      last = g;
    });
    const up = (e) => {
      pointers.delete(e.pointerId);
      last = pointers.size ? gesture() : null;
      if (!pointers.size) el.style.cursor = "";
    };
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);

    const centre = () => [W / 2, H / 2];
    $("zin").addEventListener("click", () => zoomAt(...centre(), 1.6));
    $("zout").addEventListener("click", () => zoomAt(...centre(), 1 / 1.6));
    $("zreset").addEventListener("click", () => setView(1, 0, 0));
    $("zreset").disabled = true;
  }

  // ------------------------------------------------------------ screenshot
  let h2cPromise = null;
  function loadHtml2canvas() {
    if (window.html2canvas) return Promise.resolve();
    h2cPromise = h2cPromise || new Promise((resolve, reject) => {
      const sc = document.createElement("script");
      sc.src = "static/vendor-html2canvas.min.js";
      sc.onload = resolve;
      sc.onerror = () => { h2cPromise = null; reject(new Error("html2canvas")); };
      document.head.appendChild(sc);
    });
    return h2cPromise;
  }

  function shotName(d) {
    const p = (n) => String(n).padStart(2, "0");
    return `energiewende-${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}.png`;
  }

  let shotUrl = null, shotFile = null;
  async function takeScreenshot() {
    const btn = $("shot");
    btn.classList.add("busy");
    const now = new Date();
    const stamp = $("stamp"), stampText = stamp.textContent;
    stamp.textContent = now.toLocaleString("de-DE", {
      weekday: "short", day: "2-digit", month: "2-digit", year: "numeric",
      hour: "2-digit", minute: "2-digit", timeZone: "Europe/Berlin" }) + " Uhr  ·  " + stampText;
    document.body.classList.add("capturing");
    try {
      await loadHtml2canvas();
      const stage = $("stage");
      const canvas = await window.html2canvas(stage, {
        backgroundColor: "#0a0c0f",
        scale: Math.min(window.devicePixelRatio || 1, 2),
        logging: false,
        width: stage.scrollWidth, height: stage.scrollHeight,
        windowWidth: document.documentElement.clientWidth,
        ignoreElements: (el) => el.id === "tools" || el.id === "shotDialog",
      });
      const blob = await new Promise((r) => canvas.toBlob(r, "image/png"));
      if (shotUrl) URL.revokeObjectURL(shotUrl);
      shotUrl = URL.createObjectURL(blob);
      shotFile = new File([blob], shotName(now), { type: "image/png" });
      $("shotImg").src = shotUrl;
      $("shotSave").href = shotUrl;
      $("shotSave").download = shotFile.name;
      $("shotShare").hidden = !(navigator.canShare && navigator.canShare({ files: [shotFile] }));
      $("shotDialog").hidden = false;
    } catch (e) {
      alert("Screenshot fehlgeschlagen: " + e.message);
    } finally {
      document.body.classList.remove("capturing");
      stamp.textContent = stampText;
      btn.classList.remove("busy");
    }
  }

  function setupScreenshot() {
    $("shot").addEventListener("click", takeScreenshot);
    $("shotClose").addEventListener("click", () => { $("shotDialog").hidden = true; });
    $("shotDialog").addEventListener("click", (e) => { if (e.target.id === "shotDialog") $("shotDialog").hidden = true; });
    $("shotShare").addEventListener("click", async () => {
      try { await navigator.share({ files: [shotFile], title: "Energiewende Live" }); } catch (e) { /* cancelled */ }
    });
  }

  // ---------------------------------------------------------------- panels
  function renderPanels() {
    const p = state.power;
    if (p) {
      $("ren").textContent = fmt(p.renewable_share_load);
      $("load").textContent = fmt(p.load_gw);
      const exp = p.net_export_gw;
      $("netLabel").textContent = exp >= 0 ? "Nettoexport" : "Nettoimport";
      $("net").textContent = fmt(Math.abs(exp));
      $("co2").textContent = p.co2_g_per_kwh == null ? "–" : `≈ ${p.co2_g_per_kwh}`;
      renderMix(p);
    }
    const pr = state.price;
    if (pr && pr.current) {
      $("price").textContent = fmt(pr.current.ct_per_kwh, 2);
      $("priceSlot").textContent = `${hhmm(pr.current.start)}–${hhmm(pr.current.end)} Uhr`;
    }
    if (pr && pr.cheapest) {
      const ch = pr.cheapest;
      $("cheapest").textContent =
        `Am günstigsten ${ch.day}: ${hhmm(ch.start)}–${hhmm(ch.end)} mit ${fmt(ch.ct_per_kwh, 2)} ct/kWh.`;
    }
    if (state.frequency) $("freq").textContent = fmt(state.frequency.hz, 3);
    const parts = [];
    if (p) parts.push(`Strommix ${hhmm(p.timestamp)}`);
    if (state.flows) parts.push(`Grenzflüsse ${hhmm(state.flows.timestamp)}`);
    if (state.frequency) parts.push(`Frequenz ${hhmm(state.frequency.timestamp)}`);
    const errs = Object.keys(state.errors || {});
    $("stamp").textContent = (parts.length ? "Stand: " + parts.join(" · ") : "Warte auf Daten …")
      + (errs.length ? `  ·  ⚠ nicht erreichbar: ${errs.join(", ")}` : "");
    drawPriceChart();
  }

  function renderMix(p) {
    const exp = p.net_export_gw;
    const max = Math.max(p.generation_gw, p.load_gw, p.load_gw + exp, p.generation_gw - exp) || 1;
    const pct = (x) => `${(x / max) * 100}%`;
    let off = 0, html = "";
    for (const g of GROUPS) {
      const v = p.groups_gw[g.key] || 0;
      html += `<div class="row"><span class="sw" style="background:${g.color}"></span><span>${g.label}</span>
        <span class="bar"><i style="left:${pct(off)};width:${pct(v)};background:${g.color}"></i></span>
        <span class="val">${fmt(v)} GW</span></div>`;
      off += v;
    }
    const lbl = exp >= 0 ? "Nettoexport" : "Nettoimport";
    const start = exp >= 0 ? p.load_gw : p.generation_gw;
    html += `<div class="row"><span class="sw hatch"></span><span>${lbl}</span>
      <span class="bar"><i class="hatch" style="left:${pct(start)};width:${pct(Math.abs(exp))}"></i></span>
      <span class="val">${fmt(Math.abs(exp))} GW</span></div>`;
    html += `<div class="row total"><span class="sw" style="background:#fff"></span><span>Verbrauch</span>
      <span class="bar"><i style="left:0;width:${pct(p.load_gw)};background:#fff"></i></span>
      <span class="val">${fmt(p.load_gw)} GW</span></div>`;
    $("mix").innerHTML = html;
  }

  function drawPriceChart() {
    const canvas = $("priceChart");
    const pr = state && state.price;
    const cw = canvas.clientWidth;
    if (!cw) return;
    const dpr = DPR || 1;
    canvas.width = cw * dpr; canvas.height = 110 * dpr;
    const c = canvas.getContext("2d");
    c.scale(dpr, dpr);
    c.clearRect(0, 0, cw, 110);
    if (!pr || !pr.series.length) return;
    const series = pr.series.filter((s) => s[1] != null);
    if (!series.length) return;
    const dayStart = (() => {
      const d = new Date(series[0][0] * 1000);
      const s = new Date(d.toLocaleString("en-US", { timeZone: "Europe/Berlin" }));
      return series[0][0] - (s.getHours() * 3600 + s.getMinutes() * 60);
    })();
    const span = 2 * 86400;
    const vals = series.map((s) => s[1]);
    const vmax = Math.max(10, Math.ceil(Math.max(...vals) / 10) * 10);
    const vmin = Math.min(0, Math.floor(Math.min(...vals) / 10) * 10);
    const L = 22, R = cw - 4, T = 14, B = 92;
    const X = (t) => L + ((t - dayStart) / span) * (R - L);
    const Y = (v) => B - ((v - vmin) / (vmax - vmin)) * (B - T);
    c.font = "9px Inter, system-ui, sans-serif";
    c.fillStyle = "#8b939e";
    c.textAlign = "right";
    for (let v = vmin; v <= vmax; v += vmax > 40 ? 20 : 10) {
      c.fillText(String(v), L - 4, Y(v) + 3);
      c.fillStyle = "rgba(255,255,255,0.06)"; c.fillRect(L, Y(v), R - L, 1); c.fillStyle = "#8b939e";
    }
    const now = Date.now() / 1000;
    const bw = Math.max(1, ((pr.step / span) * (R - L)) - 0.6);
    for (const [t, v] of series) {
      const tomorrow = t >= dayStart + 86400;
      c.fillStyle = tomorrow ? "rgba(255,255,255,0.92)" : t + pr.step < now ? "rgba(255,255,255,0.28)" : "rgba(255,255,255,0.6)";
      const y0 = Y(0), y1 = Y(v);
      c.fillRect(X(t), Math.min(y0, y1), bw, Math.abs(y1 - y0) || 1);
    }
    c.textAlign = "left";
    c.fillStyle = "#8b939e";
    c.fillText("0:00", X(dayStart), 104);
    c.fillText("12:00", X(dayStart + 43200) - 10, 104);
    c.fillText("0:00", X(dayStart + 86400), 104);
    c.fillText("12:00", X(dayStart + 129600) - 10, 104);
    // "Jetzt" marker and "Morgen" divider
    const xn = X(now);
    c.fillStyle = "#fff"; c.fillRect(xn, T - 2, 1, B - T + 2);
    c.font = "600 9px Inter, system-ui, sans-serif";
    c.fillStyle = "#0b0d10"; c.fillRect(xn - 14, 1, 28, 12);
    c.strokeStyle = "#fff"; c.strokeRect(xn - 14 + 0.5, 1.5, 27, 11);
    c.fillStyle = "#fff"; c.textAlign = "center"; c.fillText("Jetzt", xn, 10);
    const xm = X(dayStart + 86400);
    c.fillStyle = "rgba(255,255,255,0.4)"; c.fillRect(xm, T - 2, 1, B - T + 2);
    c.fillStyle = "#fff"; c.textAlign = "left"; c.fillText("Morgen", xm + 4, 10);
  }

  // ------------------------------------------------------------------ data
  async function getJSON(url) {
    const r = await fetch(url, { cache: "no-store" });
    if (!r.ok) throw new Error(r.status);
    return r.json();
  }

  async function poll() {
    try {
      state = await getJSON("api/state");
      renderPanels();
      // reload plant locations whenever the backend has (re)loaded them
      if (state.plants_version && state.plants_version !== plantsVersion) {
        const pl = await getJSON("api/plants");
        plantsVersion = state.plants_version;
        plants = pl;
        buildPlantLayers();
      }
    } catch (e) {
      $("stamp").textContent = "⚠ Keine Verbindung zum Add-on-Backend";
    }
  }

  async function init() {
    geo = await getJSON("static/geo.json");
    resize();
    setupZoom();
    setupScreenshot();
    let rt;
    window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(resize, 200); });
    await poll();
    setInterval(poll, 60000);
    requestAnimationFrame(frame);
  }

  init();
})();
