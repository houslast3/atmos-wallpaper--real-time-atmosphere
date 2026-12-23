import { Renderer, lut, iconAtlas } from './gl.js';

const WP = new URLSearchParams(location.search).has('wallpaper');
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const el = (t, a = {}, ...c) => { const e = document.createElement(t); for (const k in a) k === 'html' ? e.innerHTML = a[k] : k.startsWith('on') ? e[k] = a[k] : k in e && k !== 'list' ? e[k] = a[k] : e.setAttribute(k, a[k]); e.append(...c.filter(x => x != null)); return e; };
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const n1 = (x, d = 1) => x == null ? '–' : Number(x).toLocaleString('pt-BR', { minimumFractionDigits: d, maximumFractionDigits: d });
const TZ = 'America/Sao_Paulo';
const hm = t => new Date(t * 1000).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit', timeZone: TZ });
const COMP = ['N', 'NNE', 'NE', 'ENE', 'L', 'ESE', 'SE', 'SSE', 'S', 'SSO', 'SO', 'OSO', 'O', 'ONO', 'NO', 'NNO'];
const comp = d => d == null ? '' : COMP[Math.round(d / 22.5) % 16];
const ago = s => s < 90 ? `${Math.max(0, Math.round(s))} s` : s < 5400 ? `${Math.round(s / 60)} min` : s < 172800 ? `${n1(s / 3600, 0)} h` : `${n1(s / 86400, 0)} d`;

/* ---------- estado ---------- */
const DEF = {
  clouds: true, cloudA: 1, rain: true, drops: true, ltg: true, wind: true, level: 'sfc', motion: false, grad: 'none', acc: 24, gradA: .7,
  nets: { inmet: true, metar: true, cemaden: true, amador: true, rio: true, boia: true, navio: true }, on: true, off: true, values: true,
  strict: false, fFall: false, fallMin: 1, fRain: false, rainMin: 1, planes: true, ships: true, radars: false, cov: false, alerts: false, mode: 'loop',
};
let V = structuredClone(DEF);
const setView = o => { V = { ...structuredClone(DEF), ...o, nets: { ...DEF.nets, ...(o?.nets || {}) } }; };
let cfg = null, desk = {}, meta = null, skew = 0, paused = false, playing = true, scrub = null;
const now = () => Date.now() / 1000 + skew;
let saveT; const save = () => { if (WP) return; clearTimeout(saveT); saveT = setTimeout(() => post({ view: V }), 500); };
const post = async d => { const r = await fetch('api/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(d) }); const j = await r.json(); cfg = j.cfg; desk = j.desktop; return j; };

/* ---------- projecao: tudo em fracao do dominio (0..1) ---------- */
const mx = lon => (lon + 180) / 360, my = lat => (1 - Math.asinh(Math.tan(lat * Math.PI / 180)) / Math.PI) / 2;
const X0 = mx(-76), X1 = mx(-28), Y0 = my(8), Y1 = my(-36), DX = X1 - X0, DY = Y1 - Y0;
const ux = lon => (mx(lon) - X0) / DX, uy = lat => (my(lat) - Y0) / DY;
const HOME = [-52.5, -14.6];

/* ---------- mapa base ---------- */
const OFM = 'https://tiles.openfreemap.org';
const L = (id, sl, type, paint, extra = {}) => ({ id, source: 'o', 'source-layer': sl, type, paint, ...extra });
const style = {
  version: 8, glyphs: OFM + '/fonts/{fontstack}/{range}.pbf',
  sources: {
    o: { type: 'vector', url: OFM + '/planet' }, rel: { type: 'raster', tiles: [OFM + '/natural_earth/ne2sr/{z}/{x}/{y}.png'], tileSize: 256, maxzoom: 6 },
    al: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } }, rd: { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
  },
  layers: [
    { id: 'bg', type: 'background', paint: { 'background-color': '#0f161e' } },
    { id: 'rel', type: 'raster', source: 'rel', paint: { 'raster-saturation': -1, 'raster-brightness-max': .34, 'raster-contrast': .35, 'raster-opacity': ['interpolate', ['linear'], ['zoom'], 5, .42, 8, .12] } },
    L('wood', 'landcover', 'fill', { 'fill-color': '#12221f', 'fill-opacity': .5 }, { filter: ['==', 'class', 'wood'], minzoom: 6 }),
    L('water', 'water', 'fill', { 'fill-color': '#060b11' }),
    L('river', 'waterway', 'line', { 'line-color': '#0a141d', 'line-width': 1.2 }, { minzoom: 6 }),
    L('urban', 'landuse', 'fill', { 'fill-color': '#1a232d' }, { filter: ['==', 'class', 'residential'], minzoom: 7 }),
    L('road2', 'transportation', 'line', { 'line-color': '#1c2732', 'line-width': 1 }, { filter: ['in', 'class', 'secondary', 'tertiary'], minzoom: 9 }),
    L('road', 'transportation', 'line', { 'line-color': '#24313e', 'line-width': ['interpolate', ['linear'], ['zoom'], 5, .5, 10, 2] }, { filter: ['in', 'class', 'motorway', 'trunk', 'primary'], minzoom: 5.5 }),
    { id: 'alf', type: 'fill', source: 'al', paint: { 'fill-color': ['get', 'c'], 'fill-opacity': .13 } },
    { id: 'all', type: 'line', source: 'al', paint: { 'line-color': ['get', 'c'], 'line-width': 1.4, 'line-opacity': .85 } },
    { id: 'rdl', type: 'line', source: 'rd', paint: { 'line-color': '#56d6c2', 'line-width': 1, 'line-opacity': .5, 'line-dasharray': [3, 3] } },
    { id: 'town', source: 'o', 'source-layer': 'place', type: 'symbol', minzoom: 7.5, filter: ['in', 'class', 'town', 'village', 'suburb'], layout: { 'text-field': ['coalesce', ['get', 'name:pt'], ['get', 'name']], 'text-font': ['Noto Sans Regular'], 'text-size': 11 }, paint: { 'text-color': '#8b9aa7', 'text-halo-color': '#0a0f15', 'text-halo-width': 1.2 } },
  ],
};
const map = new maplibregl.Map({ container: 'map', style, center: HOME, zoom: 3.6, minZoom: 2.6, maxZoom: 12, attributionControl: false, interactive: !WP, dragRotate: false, pitchWithRotate: false, touchPitch: false, fadeDuration: 0, renderWorldCopies: false, maxBounds: [[-112, -56], [8, 30]] });
map.touchZoomRotate?.disableRotation(); map.keyboard?.disableRotation?.();
map.on('error', () => { });
const home = (t = 900) => map.flyTo({ center: HOME, zoom: Math.max(2.8, Math.log2(Math.min(innerWidth * .9, (innerHeight - 90) * .97) / 512 / DX)) , duration: t, essential: true });
const pad = () => { if (!WP) map.jumpTo({ center: HOME, zoom: Math.log2(Math.min(innerWidth * .8, innerHeight * 1.02) / 512 / DX) }); };

/* ---------- desenho ---------- */
let R, T = {}, ATL;
const cv = $('#gl'), lc = $('#labels'), lg = lc.getContext('2d');
const RAMP = {
  T: { u: '°C', name: 'Temperatura', r: [-2, 42], s: [[0, '#4a3fb5'], [.23, '#3a78cf'], [.41, '#36a6b0'], [.56, '#7cc083'], [.69, '#e2c455'], [.82, '#e8773a'], [.93, '#cf3148'], [1, '#8d1a5c']], iso: 0 },
  RH: { u: '%', name: 'Umidade do ar', r: [10, 100], s: [[0, '#9c4a1c'], [.25, '#cf9345'], [.5, '#66736e'], [.75, '#2c8391'], [1, '#3252e0']], iso: 0 },
  P: { u: 'hPa', name: 'Pressão ao nível do mar', r: [998, 1026], s: [[0, '#7a3fd6'], [.3, '#2f6fd8'], [.52, '#2c9c93'], [.75, '#cdb657'], [1, '#e07b39']], iso: 2 },
  dp3: { u: 'hPa em 3 h', name: 'Variação da pressão', r: [-6, 6], s: [[0, '#ff1f5a', 1], [.22, '#ff6a2e', .95], [.38, '#eab33f', .7], [.47, '#6b6b5a', .12], [.53, '#4a5b6b', .12], [.7, '#2f7fd0', .7], [1, '#6fd3ff', .95]], iso: 1 },
  ws: { u: 'km/h', name: 'Velocidade do vento', r: [0, 25], k: 3.6, s: [[0, '#13283a', .5], [.12, '#1d6a80', .8], [.3, '#38b58a'], [.5, '#e3cf4c'], [.72, '#ee7a3a'], [1, '#d42a68']], iso: 0 },
  acc: { u: 'mm', name: 'Chuva acumulada', r: [0, 120], q: 1, s: [[0, '#1c4a7a', 0], [.05, '#1c5a8a', .0], [.12, '#2272b5', .7], [.26, '#25a3c9', .85], [.4, '#38c98f'], [.55, '#e8d44b'], [.7, '#ee8036'], [.85, '#d8334f'], [1, '#c43bd0']], iso: 0 },
};
const RAIN = [[0, '#2f7fb8'], [.16, '#2b8fd0'], [.32, '#27b7dd'], [.45, '#35d39a'], [.56, '#f2dc4a'], [.68, '#f58b34'], [.8, '#ee3f4d'], [.92, '#d53fd0'], [1, '#ffffff']];
const LEVEL = { sfc: ['u', 'v', 'Vento na superfície (10 m)'], 850: ['u850', 'v850', 'Vento a 1.500 m (850 hPa)'], 250: ['u250', 'v250', 'Vento a 10.500 m (250 hPa)'] };

const frames = { sat: new Map(), rain: new Map(), flow: new Map() };
let satT = [], rainT = [], covTex = null, F = {}, FW = 256, FH = 249, gradTex = { a: null, b: null, t0: 0, key: '' }, windTex = null, windKey = '';
let ltgBuf = [], ltgDirty = false, stations = null, stIdx = [], planes = new Map(), ships = [], radars = [], fadeIn = 0;

async function image(url) { const r = await fetch(url); if (!r.ok) throw 0; return createImageBitmap(await r.blob(), { colorSpaceConversion: 'none', premultiplyAlpha: 'none' }); }
let busy = false;
async function syncFrames() {
  if (busy || !meta || !R) return; busy = true;
  try {
    satT = meta.sat; rainT = meta.rain;
    for (const [k] of [...satT].reverse()) if (!frames.sat.has(k)) {
      const im = await image(`api/sat/${k}.webp`), fb = await (await fetch(`api/flow/${k}.bin`)).arrayBuffer();
      frames.sat.set(k, R.texImage(im)); im.close(); if (!fadeIn) fadeIn = performance.now();
      frames.flow.set(k, R.texData(meta.flow[0], meta.flow[1], new Uint16Array(fb), 'rgba16h'));
    }
    for (const [k, v] of [...rainT].reverse()) if (frames.rain.get(k)?.v !== v) {
      const im = await image(`api/rain/${k}.webp?v=${v}`), o = frames.rain.get(k); frames.rain.set(k, { v, t: R.texImage(im) }); im.close(); if (o) R.del(o.t);
    }
    if (meta.cov && !covTex) { const im = await image('api/cov.webp'); covTex = R.texImage(im); im.close(); }
    for (const [m, L] of [['sat', satT], ['flow', satT], ['rain', rainT]]) for (const k of [...frames[m].keys()]) if (!L.some(x => x[0] === k)) { R.del(frames[m].get(k).t || frames[m].get(k)); frames[m].delete(k); }
    ticks();
  } catch (e) { } finally { busy = false; }
}

let fver = 0;
async function syncFields() {
  if (!meta?.ver.fields || meta.ver.fields === fver) return; fver = meta.ver.fields;
  const b = await (await fetch('api/fields.bin?v=' + fver)).arrayBuffer(); if (b.byteLength < 8) { fver = 0; return; }
  const n = new DataView(b).getUint32(0, true), h = JSON.parse(new TextDecoder().decode(new Uint8Array(b, 4, n))); let o = 4 + n; const N = h.w * h.h; FW = h.w; FH = h.h;
  for (const [k, s] of h.f) { const q = new Int16Array(b, o, N), f = new Float32Array(N); for (let i = 0; i < N; i++) f[i] = q[i] / s; F[k] = f; o += N * 2; }
  R.del(T.temp); T.temp = R.texData(FW, FH, F.T, 'r16f');
  windKey = ''; upWind(); upGrad();
}
function upWind() {
  if (!F.u) return; if (windKey === V.level + fver) return; windKey = V.level + fver; const [a, b] = LEVEL[V.level], d = new Float32Array(FW * FH * 2);
  for (let i = 0; i < FW * FH; i++) { d[2 * i] = F[a][i]; d[2 * i + 1] = F[b][i]; } R.del(windTex); windTex = R.texData(FW, FH, d, 'rg16f');
}
function gradField() { if (V.grad === 'ws') { const [a, b] = LEVEL[V.level]; return F[a].map((u, i) => Math.hypot(u, F[b][i])); } return F[V.grad === 'acc' ? 'r' + V.acc : V.grad]; }
function upGrad() {
  if (V.grad === 'none' || !F.T) return; const key = V.grad + (V.grad === 'acc' ? V.acc : V.grad === 'ws' ? V.level : ''), f = gradField(); if (!f) return;
  const t = R.texData(FW, FH, f, 'r16f'); R.del(gradTex.a);
  if (gradTex.key === key) { gradTex.a = gradTex.b; gradTex.t0 = performance.now(); } else { R.del(gradTex.b); gradTex.a = null; gradTex.t0 = 0; }
  gradTex.b = t; gradTex.key = key;
}
const sample = (f, x, y) => { const a = Math.min(FW - 1.001, Math.max(0, x * FW - .5)), b = Math.min(FH - 1.001, Math.max(0, y * FH - .5)), i = a | 0, j = b | 0, p = a - i, q = b - j, g = (r, c) => f[r * FW + c]; return (g(j, i) * (1 - p) + g(j, i + 1) * p) * (1 - q) + (g(j + 1, i) * (1 - p) + g(j + 1, i + 1) * p) * q; };

/* ---------- tempo ---------- */
let cur = 0, loopT = 0, fade = 1;
const span = () => V.mode === 'loop2' ? 7200 : 3600;
function range() { const t1 = now(), t0 = Math.max(t1 - span(), satT.length ? satT[0][1] : t1 - span()); return [Math.min(t0, t1 - 600), t1]; }
function advance(dt) {
  const [a, b] = range(); fade = 1;
  if (scrub != null) { cur = scrub; return; }
  if (V.mode === 'live') { cur = b; return; }
  if (!playing) { cur = Math.min(Math.max(cur || b, a), b); return; }
  // 1 h passa em ~11 s, depois segura no presente
  const run = (b - a) / 330, hold = 7; loopT += dt; if (loopT > run + hold) loopT = 0;
  cur = Math.min(b, a + loopT * 330); if (loopT < .35) fade = loopT / .35; else if (loopT > run + hold - .35) fade = (run + hold - loopT) / .35;
}
function pick(list, tex, t, off) {
  // par de quadros em torno de t; depois do ultimo, extrapola com o fluxo
  const L = list.filter(x => tex.has(x[0])).map(x => [x[0], off ? x[1] : x[0]]); if (!L.length) return null;
  let i = L.findIndex(x => x[1] > t); const g = k => { const q = tex.get(k); return q.t || q; };
  const fl = k => { let b = null, d = 1e9; for (const [q, m] of satT) if (frames.flow.has(q) && Math.abs(m - k) < d) { d = Math.abs(m - k); b = q; } return b != null ? frames.flow.get(b) : null; };
  if (i === 0) return { a: g(L[0][0]), b: null, f: fl(L[0][1]), ta: 0, tb: 0, w: 0 };
  if (i < 0) { const e = L.at(-1); return { a: g(e[0]), b: null, f: fl(e[1]), ta: Math.min(t - e[1], 2400) / 3600, tb: 0, w: 0, last: e[1] }; }
  const A = L[i - 1], B = L[i], w = (t - A[1]) / (B[1] - A[1]); if (B[1] - A[1] > 2400) return { a: g((w < .5 ? A : B)[0]), b: null, f: fl(A[1]), ta: 0, tb: 0, w: 0 };
  return { a: g(A[0]), b: g(B[0]), f: fl(B[1]), ta: (t - A[1]) / 3600, tb: (B[1] - t) / 3600, w: w * w * (3 - 2 * w) };
}

/* ---------- quadro ---------- */
let lastDraw = 0, view, T0 = performance.now(), lost = false;
const S = () => cfg?.wallpaper || {};
function camera() {
  const c = map.getCenter(), z = map.getZoom(), W = innerWidth, H = innerHeight, ws = 512 * 2 ** z, dpr = Math.min(devicePixelRatio || 1, 2) * (WP ? S().scale || 1 : 1);
  return { w: W, h: H, dpr, cx: (mx(c.lng) - X0) / DX, cy: (my(c.lat) - Y0) / DY, hx: W / 2 / ws / DX, hy: H / 2 / ws / DY, dx: DX * ws, dy: DY * ws, z };
}
function draw() {
  if (!R || lost) return; const ms = performance.now(), v = view = camera(); v.time = ((ms - T0) / 1000) % 3600; R.begin(v);
  const nw = now(), tr = nw - TB, on = V.grad !== 'none' && gradTex.b, g = RAMP[V.grad], live = nw - cur < 90;
  if (on) R.field({ a: gradTex.a, b: gradTex.b, lut: T[V.grad], mix: gradTex.t0 ? Math.min(1, (ms - gradTex.t0) / 2500) : 1, alpha: V.gradA, range: [g.r[0], g.r[1], g.q || 0, g.iso] });
  if (V.clouds || V.rain || V.cov) {
    const s = V.clouds ? pick(satT, frames.sat, cur, 1) : null, r = V.rain ? pick(rainT, frames.rain, cur, 0) : null;
    if (s || r || V.cov) R.atmos({ sat: s, rain: r, temp: T.temp, lut: T.rain, cov: covTex, cloud: V.cloudA * (on ? .55 : 1), rainA: V.grad === 'acc' ? .45 : 1, drops: V.drops ? 1 : 0, fade: fade * (fadeIn ? Math.min(1, (ms - fadeIn) / 900) : 0), showCov: V.cov });
  }
  if (nBr) { R.lines('bd', nBr, nOut, [.55, .65, .75, .22]); R.lines('bd', 0, nBr, [.72, .82, .90, .40]); }
  const lk = satT.at(-1)?.[0];
  if (V.wind && windTex) R.trails({ tex: windTex, step: 24, len: V.level === 'sfc' ? 9 : 5, mode: 0, alpha: V.motion ? .6 : .95, width: 1.15 });
  if (V.motion && frames.flow.has(lk)) R.trails({ tex: frames.flow.get(lk), sat: frames.sat.get(lk), step: 46, len: 5.5, mode: 1, alpha: .95, width: 1.35 });
  if (V.ltg) { if (ltgDirty) upLtg(); R.points('ltg', 'lt', { uNow: live ? tr : cur - TB, uReplay: live ? 0 : 1 }); }
  const sc = Math.min(1.9, Math.max(.62, .62 + (v.z - 3.6) * .24));
  R.points('dot', 'st', { uNow: tr, uSc: sc });
  if (V.ships) R.icons('sh', ATL, { uNow: tr, uSc: Math.min(1.5, .8 + (v.z - 3.6) * .15) });
  if (V.planes) R.icons('ac', ATL, { uNow: tr, uSc: Math.min(1.7, .72 + (v.z - 3.6) * .17) });
  if (V.radars) R.icons('rd', ATL, { uNow: tr, uSc: 1 });
}
const TB = Math.floor(Date.now() / 1000) - 7200;      // base local p/ precisao de float32
let prev = performance.now(), acc = 0, slow = 0, nBr = 0, nOut = 0;
function loop(ms) {
  requestAnimationFrame(loop); if (paused || lost) return;
  const fps = WP ? S().fps || 30 : 60, dt = ms - prev; if (dt < 1000 / fps - 2.5) return; prev = ms;
  advance(Math.min(.2, dt / 1000)); camTick(ms, dt); if (ms - lastDraw > 4) { draw(); lastDraw = ms; } knob();
}
map.on('move', () => { if (paused) return; advance(0); draw(); lastDraw = performance.now(); labels(); if (tipFor) hideTip(); });
addEventListener('resize', () => { map.resize(); labels(); });

/* ---------- estacoes ---------- */
const NETC = { inmet: 'INMET', metar: 'Aeroportos', cemaden: 'CEMADEN', amador: 'Amadoras', rio: 'Alerta Rio', boia: 'Boias', navio: 'Navios (observação)' };
const isOn = s => { const a = now() - s.t; if (V.strict) return a <= 60; const n = meta?.nets[s.net]; return n ? a <= n.every + n.tol + 60 : a < 3600; };
const isFall = s => (s.dp != null && s.dp <= -V.fallMin) || (s.dp3 != null && s.dp3 <= -V.fallMin * 1.5);
const accOf = s => s['r' + V.acc];
let sver = 0;
async function syncStations() {
  if (!meta?.ver.stations || meta.ver.stations === sver) return; sver = meta.ver.stations;
  const d = await (await fetch('api/stations.json')).json(), old = new Map((stations || []).map(s => [s.id, s])), nw = now(); let i = 0;
  stations = d.rows.map(r => { const s = {}; d.k.forEach((k, j) => s[k] = r[j]); s.x = ux(s.lon); s.y = uy(s.lat); const o = old.get(s.id); s.up = o ? (s.t > o.t ? nw + Math.random() * 8 : o.up) : -1e4; i++; return s; });
  upStations(); labels(); layersUI(true);
}
const hexC = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const ON = hexC('#3ddc84'), OFF = hexC('#ff4b4b');
const rampAt = (k, v) => { const g = RAMP[k], x = Math.min(1, Math.max(0, (v - g.r[0]) / (g.r[1] - g.r[0]))), q = g.q ? Math.sqrt(x) : x; let i = 0; while (i < g.s.length - 2 && q > g.s[i + 1][0]) i++; const [a, c] = g.s[i], [b, e] = g.s[i + 1], t = (q - a) / (b - a), A = hexC(c), B = hexC(e); return A.map((m, j) => m + (B[j] - m) * t); };
function visible(s) { if (!V.nets[s.net]) return false; const o = isOn(s); if (o ? !V.on : !V.off) return false; if (V.fFall && !isFall(s)) return false; if (V.fRain && !(accOf(s) >= V.rainMin)) return false; return true; }
function upStations() {
  if (!stations || !R) return; stIdx = stations.filter(visible).sort((a, b) => (a.net === 'cemaden' ? 0 : 1) - (b.net === 'cemaden' ? 0 : 1) || isOn(b) - isOn(a));
  const b = new ArrayBuffer(stIdx.length * 24), f = new Float32Array(b), u = new Uint8Array(b);
  stIdx.forEach((s, i) => {
    const o = isOn(s), fall = isFall(s) && V.fFall; let c = o ? ON : OFF; if (V.fRain && accOf(s) != null) c = rampAt('acc', Math.max(1.5, accOf(s)));
    const small = s.net === 'cemaden' && !V.fRain; f[i * 6] = s.x; f[i * 6 + 1] = s.y; u.set([...c, small ? (o ? 150 : 95) : o ? 255 : 210], i * 24 + 8);
    f[i * 6 + 3] = small ? 2.1 : V.fRain ? 3 + Math.min(5, Math.sqrt(accOf(s) || 0) * .6) : 4; f[i * 6 + 4] = s.up < 0 ? -1e4 : s.up - TB; f[i * 6 + 5] = fall ? 1 : 0;
  });
  const g = R.gl; R.buffer('st', b, 24, [[0, 2, g.FLOAT, false, 0], [1, 4, g.UNSIGNED_BYTE, true, 8], [2, 3, g.FLOAT, false, 12]]);
}

/* ---------- raios, aeronaves, navios ---------- */
function upLtg() { ltgDirty = false; const c = now() - (V.mode === 'live' ? 660 : 7400); ltgBuf = ltgBuf.filter(p => p[0] > c).slice(-45000); const d = new Float32Array(ltgBuf.length * 4); ltgBuf.forEach((p, i) => { d[i * 4] = p[4] ??= ux(p[1]); d[i * 4 + 1] = p[5] ??= uy(p[2]); d[i * 4 + 2] = p[6] - TB; d[i * 4 + 3] = Math.min(1, Math.sqrt(p[3]) / 30); }); R.buffer('lt', d, 16, [[0, 4, R.gl.FLOAT, false, 0]]); }
function addLtg(m) {
  // os raios chegam em lotes de 20 s: cada um pisca no proprio instante, com atraso fixo
  const nw = now(); const last = m.p.at(-1)?.[0] || nw, d = m.first ? 0 : Math.max(0, nw - last) + 2; const base = m.first ? 0 : m.p.length ? nw - m.p[0][0] : 0;
  for (const p of m.p) { p[6] = m.first ? p[0] : p[0] + base + Math.random() * .4; ltgBuf.push(p); } ltgDirty = true;
}
const ALT = [[0, '#ff9d4d'], [8000, '#ffd35c'], [18000, '#9fe08a'], [28000, '#6fd8e8'], [38000, '#b9b4ff'], [45000, '#f0a6ff']];
const altC = a => { a = a || 0; let i = 0; while (i < ALT.length - 2 && a > ALT[i + 1][0]) i++; const [x, c] = ALT[i], [y, d] = ALT[i + 1], t = Math.min(1, (a - x) / (y - x)), A = hexC(c), B = hexC(d); return A.map((m, j) => m + (B[j] - m) * t); };
const DEG = 1 / 111.12;
function kin(o, gs, trk) { // velocidade em fracao do dominio por segundo (gs em nos)
  const k = (gs || 0) * 1.852 / 3600 * DEG, a = (trk || 0) * Math.PI / 180, c = Math.cos(o.lat * Math.PI / 180); return [k * Math.sin(a) / c / 360 / DX, -k * Math.cos(a) / c / 360 / DY];
}
const posOf = (o, t) => { const dt = Math.min(150, Math.max(0, t - o.t)); return [o.x + o.vx * dt + o.ex * Math.exp(-Math.max(0, t - o.t1) * 1.6), o.y + o.vy * dt + o.ey * Math.exp(-Math.max(0, t - o.t1) * 1.6)]; };
function track(list, old, gsK, trkK) {
  const t = now(), m = new Map();
  for (const o of list) { o.x = ux(o.lon); o.y = uy(o.lat);[o.vx, o.vy] = kin(o, o[gsK], o[trkK]); o.ex = o.ey = 0; o.t1 = t; const p = old.get(o.id); if (p) { const a = posOf(p, t), b = posOf(o, t); if (Math.abs(a[0] - b[0]) < .02) { o.ex = a[0] - b[0]; o.ey = a[1] - b[1]; } } m.set(o.id, o); }
  return m;
}
const ICON = g => [[0, 4, g.FLOAT, false, 0], [1, 4, g.FLOAT, false, 16], [2, 4, g.UNSIGNED_BYTE, true, 48], [3, 4, g.FLOAT, false, 32]];
function upIcons(name, list, trk, type, size, col) {
  const b = new ArrayBuffer(list.length * 52), f = new Float32Array(b), u = new Uint8Array(b);
  list.forEach((o, i) => { const k = i * 13; f.set([o.x, o.y, (o[trk] || 0) * Math.PI / 180, type(o), o.vx, o.vy, o.t - TB, size(o), o.ex, o.ey, o.t1 - TB, 0], k); u.set(col(o), i * 52 + 48); });
  R.buffer(name, b, 52, ICON(R.gl), true);
}
let shipM = new Map();
function onTraffic(m) {
  if (!R) return; planes = track(m.ac, planes, 'gs', 'trk'); shipM = track(m.sh, shipM, 'sog', 'cog'); ships = [...shipM.values()];
  upIcons('ac', [...planes.values()], 'trk', o => /^(R22|R44|R66|EC|AS|A109|A119|A139|B06|B407|B429|H1|H500|S76|B412|BK17)/.test(o.typ) || o.cat === 'A7' ? 1 : 0, o => o.alt === 0 ? 5 : ['A4', 'A5'].includes(o.cat) ? 10.5 : o.cat === 'A1' ? 7 : 8.6, o => [...altC(o.alt), o.alt === 0 ? 150 : 255]);
  upIcons('sh', ships, 'cog', () => 2, () => 7, () => [120, 190, 255, 255]); layersUI(true);
}
async function loadRadars() {
  radars = await (await fetch('api/radars.json')).json(); const f = [];
  for (const r of radars) { r.x = ux(r.lon); r.y = uy(r.lat); r.vx = r.vy = r.ex = r.ey = 0; r.t1 = r.tt = r.t; const c = []; for (let i = 0; i <= 72; i++) { const a = i * 5 * Math.PI / 180; c.push([r.lon + 240 / 111.2 / Math.cos(r.lat * Math.PI / 180) * Math.sin(a), r.lat + 240 / 111.2 * Math.cos(a)]); } f.push({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: c } }); }
  if (map.getSource('rd')) map.getSource('rd').setData({ type: 'FeatureCollection', features: V.radars ? f : [] });
  if (R) upIcons('rd', radars, 'zz', () => 3, () => 9, r => now() - r.tt < 5400 ? [...ON, 255] : [...OFF, 255]);
}
let alerts = [], aver = 0;
async function syncAlerts() { if (!meta?.ver.alerts) return; if (meta.ver.alerts !== aver) { aver = meta.ver.alerts; alerts = await (await fetch('api/alerts.json')).json(); } if (map.getSource('al')) map.getSource('al').setData({ type: 'FeatureCollection', features: V.alerts ? alerts.filter(a => a.when === 'hoje').map(a => ({ type: 'Feature', properties: { c: a.color, id: a.id }, geometry: a.geom })) : [] }); }

/* ---------- rotulos ---------- */
let cities = [];
const scr = (x, y) => [(x - view.cx) / view.hx * view.w / 2 + view.w / 2, (y - view.cy) / view.hy * view.h / 2 + view.h / 2];
function labels() {
  const d = Math.min(devicePixelRatio || 1, 2), W = innerWidth, H = innerHeight; if (lc.width !== Math.round(W * d) || lc.height !== Math.round(H * d)) { lc.width = Math.round(W * d); lc.height = Math.round(H * d); }
  lg.setTransform(d, 0, 0, d, 0, 0); lg.clearRect(0, 0, W, H); if (!view || (WP && S().labels === false)) return;
  view = { ...view, ...camera() }; const z = view.z, used = new Set(), key = (x, y) => `${x / 58 | 0},${y / 18 | 0}`, free = (x, y, w) => { for (let q = x - 6; q < x + w; q += 40) for (const e of [-9, 0, 9]) if (used.has(key(q, y + e))) return false; for (let q = x - 6; q < x + w; q += 40) used.add(key(q, y)); return true; };
  const text = (s, x, y, c) => { if (WP && S().hud && x < 430 && y > H - 190) return; lg.strokeText(s, x, y); lg.fillStyle = c; lg.fillText(s, x, y); };
  lg.lineJoin = 'round'; lg.strokeStyle = 'rgba(5,9,13,.85)'; lg.lineWidth = 3; lg.textBaseline = 'middle';
  if (V.values && z > 4.7 && stIdx.length) {
    const k = V.fRain || V.grad === 'acc' ? 'acc' : V.grad === 'none' ? 'T' : V.grad; lg.font = '500 11px PlexMono';
    for (let i = stIdx.length - 1; i >= 0; i--) { const s = stIdx[i]; if (s.net === 'cemaden' && k !== 'acc') continue; const v = k === 'acc' ? accOf(s) : k === 'ws' ? s.ws != null ? s.ws * 3.6 : null : s[k]; if (v == null || (k === 'acc' && v < .2)) continue; const [x, y] = scr(s.x, s.y); if (x < 0 || y < 0 || x > W || y > H) continue; const t = k === 'P' || k === 'ws' || k === 'RH' ? Math.round(v) + '' : n1(v, k === 'T' ? 0 : 1); if (free(x + 7, y, 26)) text(t + (k === 'T' ? '°' : ''), x + 7, y, `rgb(${rampAt(k, k === 'ws' ? v / 3.6 : v).map(q => 95 + q * .63 | 0)})`); }
  }
  lg.lineWidth = 3.2;
  for (const [n, x, y, cap, pop, br] of cities) {
    if (cap ? z < (br ? 3.2 : 4) : z < (pop > 4e5 ? 5.2 : pop > 1.2e5 ? 6 : 6.8)) continue; if (!cap && z > 8.5) continue; const [a, b] = scr(x, y); if (a < -60 || b < -10 || a > W + 10 || b > H + 10) continue; lg.font = cap && br ? '500 12px Plex' : '400 11.5px Plex'; const w = lg.measureText(n).width; if (!free(a + 7, b - 8, w)) continue; text(n, a + 7, b - 8, cap && br ? '#eef3f6' : '#a9b7c2'); lg.fillStyle = cap && br ? '#eef3f6' : '#8d9ca9'; lg.beginPath(); lg.arc(a, b, cap && br ? 1.8 : 1.3, 0, 7); lg.fill();
  }
}

/* ---------- selecao ---------- */
let tipFor = null; const tip = $('#tip'), card = $('#card');
function hit(px, py) {
  if (!view) return null; let b = null, d = 15 ** 2; const t = now(), tr = (o, k, w = 1) => { const p = o.vx != null && o.t1 && k !== 'st' && k !== 'rd' ? posOf(o, t) : [o.x, o.y], s = scr(p[0], p[1]), q = ((s[0] - px) ** 2 + (s[1] - py) ** 2) * w; if (q < d) { d = q; b = [k, o]; } };
  if (V.planes) planes.forEach(o => tr(o, 'ac', .8)); if (V.ships) ships.forEach(o => tr(o, 'sh', .8)); if (V.radars) radars.forEach(o => tr(o, 'rd', .6)); stIdx.forEach(o => tr(o, 'st', o.net === 'cemaden' ? 2.2 : 1)); return b;
}
const hideTip = () => { tip.hidden = true; tipFor = null; };
if (!WP) {
  map.on('mousemove', e => {
    const h = hit(e.point.x, e.point.y); map.getCanvas().style.cursor = h ? 'pointer' : ''; if (!h) return hideTip(); const [k, o] = h; tipFor = o;
    tip.innerHTML = k === 'ac' ? `${esc(o.cs || o.reg || o.id)}<small>${esc(o.typ)} ${o.alt === 0 ? 'no solo' : n1((o.alt || 0) * .3048, 0) + ' m'} · ${n1((o.gs || 0) * 1.852, 0)} km/h</small>` : k === 'sh' ? `${esc(o.name)}<small>${o.sog != null ? n1(o.sog) + ' nós' : 'AIS'}</small>` : k === 'rd' ? `Radar ${esc(o.name)}<small>${esc(o.owner)} · ${hm(o.tt)}</small>`
      : `${esc(o.name)}<small>${NETC[o.net]} · ${[o.T != null && n1(o.T) + '°', o.P != null && n1(o.P) + ' hPa', o.r1 != null && n1(o.r1) + ' mm/h'].filter(Boolean).join(' · ') || 'sem leitura'} · há ${ago(now() - o.t)}</small>`;
    tip.hidden = false; const w = tip.offsetWidth; tip.style.left = Math.min(innerWidth - w - 8, e.point.x + 14) + 'px'; tip.style.top = Math.max(6, e.point.y - 46) + 'px';
  });
  map.on('mouseout', hideTip); map.on('click', e => { const h = hit(e.point.x, e.point.y); h ? open(...h) : point(e.lngLat); });
}
const dl = a => `<dl>${a.filter(x => x[1] != null && x[1] !== '' && x[1] !== false).map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('')}</dl>`;
const head = (t, s) => `<header><h2>${esc(t)}<small>${s}</small></h2><button aria-label="Fechar">✕</button></header>`;
const show = h => { card.innerHTML = h; card.hidden = false; card.querySelector('header button').onclick = () => { card.hidden = true; }; };
const windTxt = (ws, wd) => ws == null ? null : ws < .3 ? 'calmo' : `${n1(ws * 3.6, 0)} km/h de ${comp(wd)}`;
function spark(h) {
  if (!h || h.length < 3) return ''; const x0 = h[0][0], x1 = h.at(-1)[0], ys = h.map(p => p[1]), a = Math.min(...ys) - .3, b = Math.max(...ys) + .3, X = t => (t - x0) / (x1 - x0) * 262 + 2, Y = v => 44 - (v - a) / (b - a) * 38;
  return `<svg class="sp" viewBox="0 0 268 58"><polyline fill="none" stroke="#56d6c2" stroke-width="1.6" points="${h.map(p => X(p[0]).toFixed(1) + ',' + Y(p[1]).toFixed(1)).join(' ')}"/><g fill="#8d9ca9" font-size="9.5" font-family="PlexMono"><text x="2" y="56">${hm(x0)}</text><text x="266" y="56" text-anchor="end">${hm(x1)}</text><text x="266" y="9" text-anchor="end">pressão ${n1(b - .3)} máx · ${n1(a + .3)} mín</text></g></svg>`;
}
async function open(k, o) {
  if (k === 'ac') return show(head(o.cs || o.reg || o.id.toUpperCase(), `${esc(o.typ || 'Aeronave')}${o.reg ? ' · ' + esc(o.reg) : ''}`) + dl([['Altitude', o.alt === 0 ? 'no solo' : `${n1(o.alt * .3048, 0)} m (${n1(o.alt, 0)} pés)`], ['Velocidade', o.gs != null && n1(o.gs * 1.852, 0) + ' km/h'], ['Rumo', o.trk != null && `${Math.round(o.trk)}° ${comp(o.trk)}`], ['Subida/descida', o.vs ? `${o.vs > 0 ? '+' : ''}${n1(o.vs * .00508)} m/s` : null], ['Vento medido a bordo', o.ws != null && `${n1(o.ws * 1.852, 0)} km/h de ${comp(o.wd)}`], ['Temperatura externa', o.oat != null && o.oat + ' °C'], ['Transponder', esc(o.sq)], ['Posição há', ago(now() - o.t)]]));
  if (k === 'sh') return show(head(o.name, 'Navio · ' + esc(o.src)) + dl([['Velocidade', o.sog != null && n1(o.sog) + ' nós'], ['Rumo', o.cog != null && Math.round(o.cog) + '°'], ['Destino', esc(o.dest)], ['Posição há', ago(now() - o.t)]]));
  if (k === 'rd') return show(head('Radar ' + o.name, `${esc(o.owner)} · via INPE`) + `<p class="st ${now() - o.tt < 5400 ? '' : 'off'}">Última varredura às ${hm(o.tt)}</p>` + (o.thumb_t ? `<img src="api/radar/${o.id}.png?t=${o.thumb_t}" alt="Refletividade do radar"><p class="note">Imagem original do INPE, ${hm(o.thumb_t)}. Refletividade a 3 km de altitude.</p>` : '<p class="note">O INPE ainda não publicou a imagem desta varredura.</p>'));
  const s = await (await fetch('api/station/' + encodeURIComponent(o.id))).json(), on = isOn(o);
  show(head(s.name, `${NETC[s.net]}${s.code ? ' · ' + esc(s.code) : ''}${s.elev != null ? ` · ${n1(s.elev, 0)} m` : ''}`) + `<p class="st ${on ? '' : 'off'}" style="margin-bottom:8px">${on ? 'Online' : 'Sem dados novos'}, leitura das ${hm(s.t)} (há ${ago(now() - s.t)})</p>` + dl([['Temperatura', o.T != null && n1(o.T) + ' °C'], ['Umidade', o.RH != null && Math.round(o.RH) + ' %'], ['Pressão', o.P != null && n1(o.P) + ' hPa'], ['Desde a leitura anterior', o.dp != null && `${o.dp > 0 ? '+' : ''}${n1(o.dp)} hPa em ${o.dpm} min`], ['Em 3 horas', o.dp3 != null && `${o.dp3 > 0 ? '+' : ''}${n1(o.dp3)} hPa`], ['Vento', windTxt(o.ws, o.wd)], ['Rajada', o.gust != null && n1(o.gust * 3.6, 0) + ' km/h'], ['Chuva 1 h', o.r1 != null && n1(o.r1) + ' mm'], ['Chuva 3 h', o.r3 != null && n1(o.r3) + ' mm'], ['Chuva 24 h', o.r24 != null && n1(o.r24) + ' mm'], ['Ondas', s.hs != null && n1(s.hs) + ' m'], ['Água do mar', s.sst != null && n1(s.sst) + ' °C']])
    + spark(s.hist) + (s.bad.length ? `<p class="note" style="margin-top:8px">Leitura de ${s.bad.map(b => ({ T: 'temperatura', Td: 'umidade', P: 'pressão', u: 'vento', v: 'vento' }[b])).filter((x, i, a) => a.indexOf(x) === i).join(' e ')} destoa das vizinhas e ficou fora do gradiente.</p>` : '') + (s.raw ? `<pre>${esc(s.raw)}</pre>` : ''));
}
async function point(ll) {
  const r = await fetch(`api/point?lon=${ll.lng.toFixed(3)}&lat=${ll.lat.toFixed(3)}`); if (!r.ok) return; const p = await r.json(); if (p.T == null) return;
  const sky = p.dbz > 10 ? `Chovendo, cerca de ${n1(p.mmh)} mm/h` : p.T - p.top > 45 ? 'Nuvens altas ou de tempestade' : p.T - p.top > 14 ? 'Nublado' : 'Céu aberto ou poucas nuvens';
  show(head(p.km < 4 ? p.near : `${p.km} km de ${p.near}`, `${p.uf ? p.uf + ' · ' : ''}análise de todas as fontes`) + `<p style="margin-bottom:8px">${sky}</p>` + dl([['Temperatura', n1(p.T) + ' °C'], ['Umidade', Math.round(p.RH) + ' %'], ['Pressão', n1(p.P) + ' hPa'], ['Variação em 3 h', `${p.dp3 > 0 ? '+' : ''}${n1(p.dp3)} hPa`], ['Vento', windTxt(Math.hypot(p.u, p.v), (Math.atan2(-p.u, -p.v) * 180 / Math.PI + 360) % 360)], ['Topo das nuvens', p.T - p.top > 14 ? n1(p.top, 0) + ' °C' : null], ['Nuvens indo para', p.T - p.top > 14 && p.ckmh > 3 ? `${comp(p.cto)} a ${p.ckmh} km/h` : null], ['Chuva 1 h', n1(p.r1) + ' mm'], ['Chuva 24 h', n1(p.r24) + ' mm'], ['Raio mais próximo', p.ltgkm != null ? p.ltgkm + ' km' : null], ['Raios a menos de 50 km', p.ltg50 || null], ['Chuva medida por', p.dbz > 10 ? (p.radar ? 'radar' : 'satélite (estimativa)') : null]]));
}

/* ---------- interface ---------- */
const tog = (k, name, extra) => { const i = el('input', { type: 'checkbox', checked: V[k], onchange: () => { V[k] = i.checked; changed(k); } }); return el('label', { className: 'row' }, i, name, extra ? el('span', { className: 'n', html: extra }) : null); };
const seg = (opts, val, f, cls = 'seg') => el('div', { className: cls }, ...opts.map(([v, n]) => el('button', { className: v === val ? 'on' : '', textContent: n, onclick: () => f(v) })));
const rng = (min, max, step, val, fmt, f) => { const o = el('output', { textContent: fmt(val) }), i = el('input', { type: 'range', min, max, step, value: val, oninput: () => { o.textContent = fmt(+i.value); f(+i.value); } }); i.value = val; return el('div', { className: 'rng' }, i, o); };
let uiT = 0;
function layersUI(soft) {
  if (WP) return; const t = performance.now(); if (soft && t - uiT < 4000) return; const B = $('#layers'); if (soft && B.matches(':hover,:focus-within')) return; uiT = t; const y = B.scrollTop, cnt = {};
  for (const s of stations || []) { const c = cnt[s.net] ??= [0, 0]; c[isOn(s) ? 0 : 1]++; } const tot = Object.values(cnt).reduce((a, c) => [a[0] + c[0], a[1] + c[1]], [0, 0]);
  B.replaceChildren(
    tog('clouds', 'Nuvens'), tog('rain', 'Chuva'), tog('ltg', 'Raios', meta?.summary.ltg5 != null ? `${n1(meta.summary.ltg5, 0)} em 7 min` : ''),
    tog('wind', 'Vento'), ...(V.wind || V.grad === 'ws' ? [el('div', { className: 'sub' }, seg([['sfc', 'Solo'], ['850', '1,5 km'], ['250', '10,5 km']], V.level, v => { V.level = v; changed('level'); }))] : []),
    tog('motion', 'Direção das nuvens'),
    el('h3', { textContent: 'Gradiente de cor' }),
    seg([['none', 'Nenhum'], ['T', 'Temperatura'], ['RH', 'Umidade'], ['P', 'Pressão'], ['dp3', 'Queda de pressão'], ['ws', 'Vento'], ['acc', 'Chuva acumulada']], V.grad, v => { V.grad = v; changed('grad'); }, 'chips'),
    ...(V.grad === 'acc' || V.fRain ? [el('div', { style: 'margin-top:7px' }, seg([1, 3, 6, 12, 24].map(h => [h, h + ' h']), V.acc, v => { V.acc = v; changed('acc'); }))] : []),
    el('h3', { textContent: 'Estações' }),
    el('label', { className: 'row' }, chk('on'), 'Online', el('span', { className: 'n', html: `<b>${n1(tot[0], 0)}</b>` })), el('label', { className: 'row' }, chk('off'), 'Sem dados', el('span', { className: 'n', html: `<s>${n1(tot[1], 0)}</s>` })),
    tog('strict', 'Vermelho após 1 min exato'), tog('values', 'Valores ao aproximar'),
    el('h3', { textContent: 'Filtrar por leitura' }),
    tog('fFall', 'Pressão em queda', stations ? n1(stations.filter(s => isOn(s) && isFall(s)).length, 0) : ''), ...(V.fFall ? [el('div', { className: 'sub' }, rng(.3, 5, .1, V.fallMin, v => `≥ ${n1(v)} hPa`, v => { V.fallMin = v; upStations(); labels(); save(); }))] : []),
    tog('fRain', `Chuva em ${V.acc} h`, stations ? n1(stations.filter(s => accOf(s) >= V.rainMin).length, 0) : ''), ...(V.fRain ? [el('div', { className: 'sub' }, rng(.2, 100, .2, V.rainMin, v => `≥ ${n1(v)} mm`, v => { V.rainMin = v; upStations(); labels(); save(); }))] : []),
    el('h3', { textContent: 'Redes' }),
    ...Object.entries(NETC).map(([k, n]) => { const i = el('input', { type: 'checkbox', checked: V.nets[k], onchange: () => { V.nets[k] = i.checked; changed('nets'); } }), c = cnt[k] || [0, 0]; return el('label', { className: 'row' }, i, n, el('span', { className: 'n', html: `<b>${c[0]}</b>${c[1] ? ` <s>${c[1]}</s>` : ''}` })); }),
    el('h3', { textContent: 'Tráfego e apoio' }),
    tog('planes', 'Aeronaves', n1(planes.size, 0)), tog('ships', 'Navios (AIS)', n1(ships.length, 0)), tog('radars', 'Radares', radars.length || ''), tog('cov', 'Alcance dos radares'), tog('alerts', 'Avisos do INMET', alerts.filter(a => a.when === 'hoje').length || ''),
    el('h3', { textContent: 'Aparência' }),
    tog('drops', 'Gotas animadas'), el('div', { className: 'note', textContent: 'Opacidade das nuvens' }), rng(.2, 1, .05, V.cloudA, v => Math.round(v * 100) + ' %', v => { V.cloudA = v; save(); }),
    el('div', { className: 'note', textContent: 'Opacidade do gradiente' }), rng(.2, 1, .05, V.gradA, v => Math.round(v * 100) + ' %', v => { V.gradA = v; save(); }));
  B.scrollTop = y;
}
const chk = k => { const i = el('input', { type: 'checkbox', checked: V[k], onchange: () => { V[k] = i.checked; changed(k); } }); return i; };
function changed(k) {
  if (['grad', 'acc', 'level'].includes(k)) { upWind(); upGrad(); } if (k === 'radars') loadRadars(); if (k === 'alerts') syncAlerts();
  upStations(); labels(); layersUI(); legend(); save();
}
function apply() { upWind(); upGrad(); upStations(); labels(); layersUI(); legend(); modeUI(); loadRadars(); syncAlerts(); }
const css = (s, q) => `linear-gradient(90deg,${s.map(([p, c, a = 1]) => `${c}${Math.round(a * 255).toString(16).padStart(2, '0')} ${p * 100}%`).join(',')})`;
function legend() {
  if (WP) return; const L = [], g = RAMP[V.grad];
  if (V.rain) L.push(el('div', { className: 'lg', html: `<p>Chuva agora (mm/h)</p><i style="background:${css(RAIN.slice(1))}"></i><div><span>0,5</span><span>3</span><span>12</span><span>50</span><span>100+</span></div>` }));
  if (g) { const k = g.k || 1, [a, b] = g.r, tk = g.q ? [0, .25, .5, .75, 1].map(x => a + (b - a) * x * x) : [0, .25, .5, .75, 1].map(x => a + (b - a) * x); L.push(el('div', { className: 'lg', html: `<p>${g.name}${V.grad === 'acc' ? ` em ${V.acc} h` : ''} (${g.u})</p><i style="background:${css(g.s)}"></i><div>${tk.map(t => `<span>${n1(t * k, 0)}</span>`).join('')}</div>` })); }
  $('#legend').replaceChildren(...L); $('#legend').hidden = !L.length;
}
function nowUI() {
  if (WP || !meta) return; const s = meta.summary, B = $('#now'); if (!s.counts || B.matches(':hover')) return;
  const go = (lon, lat, z = 7) => map.flyTo({ center: [lon, lat], zoom: Math.max(z, map.getZoom()), duration: 1400, essential: true });
  const li = (a, b, f, sub) => el('button', { className: 'li', onclick: f }, el('span', { html: esc(a) + (sub ? `<small>${sub}</small>` : '') }), el('b', { innerHTML: b }));
  const sec = (t, L) => L.length ? [el('h3', { textContent: t }), ...L] : [];
  const it = (L, u, d = 1) => (L || []).map(x => li(x.name.replace(/ · .*?([^·]+)$/, ' · $1'), n1(x.v, d) + ' ' + u, () => { go(x.lon, x.lat, 7.5); const o = stations?.find(q => q.id === x.id); if (o) open('st', o); }));
  B.replaceChildren(el('div', { className: 'big', html: `<div><b>${s.rainpct == null ? '–' : n1(s.rainpct) + '%'}</b>do país com chuva</div><div><b>${s.cloudpct == null ? '–' : s.cloudpct + '%'}</b>sob nuvens</div><div><b>${n1(s.ltgbr ?? s.ltg5, 0)}</b>raios em 7 min</div>` }),
    ...sec('Tempestades ativas', (s.storms || []).map(x => li(`${x.km > 25 ? x.km + ' km de ' : ''}${x.near}${x.uf ? '/' + x.uf : ''}`, x.kmh > 4 ? `${x.kmh} km/h <span class="ar" style="display:inline-block;flex:none;overflow:visible;transform:rotate(${x.to}deg)">↑</span>` : 'parada', () => go(x.lon, x.lat, 6.8), `${x.dbz >= 50 ? 'muito forte' : x.dbz >= 42 ? 'forte' : x.dbz >= 32 ? 'moderada' : 'fraca'} · ${n1(x.ltg, 0)} raios`))),
    ...sec('Maiores quedas de pressão em 3 h', it(s.fall, 'hPa')), ...sec('Mais chuva em 1 h', it(s.rain1, 'mm')), ...sec('Mais chuva em 24 h', it(s.rain24, 'mm')), ...sec('Mais quente', it(s.hot, '°C')), ...sec('Mais frio', it(s.cold, '°C')), ...sec('Vento mais forte', it(s.wind, 'km/h', 0)));
}
function srcUI() {
  if (WP || !meta) return; const S = meta.sources, bad = S.filter(s => s.state === 'bad').length, on = S.filter(s => s.state === 'ok').length; $('#srcbad').textContent = `${on}/${S.length}`;
  const L = $('#live'); L.className = on > 4 ? 'ok' : ''; const age = satT.length ? now() - satT.at(-1)[1] : null; L.querySelector('span').textContent = age == null ? 'Recebendo o satélite…' : `Satélite de ${hm(satT.at(-1)[1])}${rainT.length ? `, radar de ${hm(rainT.at(-1)[0])}` : ''}`;
  if (!$('#sources').open) return; const B = $('#srclist');
  B.replaceChildren(el('div', { className: 'box', textContent: `Cada fonte é consultada uma única vez por este programa, com cache, no ritmo em que ela publica. Se um servidor recusar ou cair, o programa espera e tenta de novo mais tarde. Baixado nesta sessão: ${n1(meta.traffic.mb, 0)} MB.` }), ...S.map(s => el('div', { className: 'srow ' + s.state, html: `<i></i><b style="font-weight:500">${esc(s.name)}</b><span>${esc(s.what)}</span><em class="num">${n1(s.count, 0)}</em><em class="num">${s.state === 'off' ? 'sem chave' : s.data_time ? 'há ' + ago(now() - s.data_time) : '…'}</em>${s.error && s.state !== 'off' ? `<p>${esc(s.error)}</p>` : ''}` })),
    el('h3', { textContent: 'Navios AIS ao vivo' }), el('p', { className: 'note', html: 'Não existe fonte pública de AIS para o Brasil sem cadastro. A chave do AISStream é gratuita: entre em <a href="https://aisstream.io" target="_blank" rel="noopener" style="color:var(--acc)">aisstream.io</a>, gere a chave e cole aqui. Ela fica só neste computador.' }),
    (() => { const i = el('input', { className: 'txt', type: 'password', placeholder: cfg?.ais_key ? 'Chave salva' : 'Chave da API', autocomplete: 'off' }); return el('div', { className: 'acts' }, i, el('button', { className: 'btn pri', textContent: 'Salvar chave', onclick: async () => { await post({ ais_key: i.value.trim() }); srcUI(); } })); })());
}
/* papel de parede */
const MODES = { fixed: ['Local fixo', 'Fica parado onde você escolher'], tour: ['Passeio', 'Visita os lugares da lista'], drift: ['Deriva lenta', 'Desliza devagar em volta do local'], storm: ['Caça-tempestade', 'Segue as tempestades mais fortes'] };
function wallUI(msg) {
  if (WP || !cfg) return; const w = cfg.wallpaper, B = $('#wallform'), y = B.scrollTop, set = async (o, r = true) => { Object.assign(w, o); const j = await post({ wallpaper: o }); if (r) wallUI(j.msg); };
  const sw = (k, n) => { const i = el('input', { type: 'checkbox', checked: w[k], onchange: () => set({ [k]: i.checked }) }); return el('label', { className: 'row' }, i, n); };
  const c = map.getCenter(), z = +map.getZoom().toFixed(2), cc = [+c.lng.toFixed(3), +c.lat.toFixed(3)]; const nm = el('input', { className: 'txt', placeholder: 'Nome do lugar', maxLength: 40 });
  const auto = el('input', { type: 'checkbox', checked: cfg.autostart, disabled: !desk.supported, onchange: async () => { const j = await post({ autostart: auto.checked }); wallUI(j.msg); } });
  B.replaceChildren(
    ...(desk.supported ? [] : [el('div', { className: 'box', textContent: 'Aqui você está vendo a versão de demonstração no navegador. Para colocar no fundo da área de trabalho, rode o programa no seu Windows com o iniciar.bat. As opções abaixo já funcionam na pré-visualização.' })]),
    ...(msg ? [el('div', { className: 'box', textContent: msg })] : []),
    el('div', { className: 'acts', style: 'margin-top:0' }, el('button', { className: 'btn pri', disabled: !desk.supported, textContent: w.on ? 'Remover do fundo da tela' : 'Usar como plano de fundo', onclick: () => set({ on: !w.on }) }), el('a', { className: 'btn', href: '?wallpaper', target: '_blank', style: 'text-decoration:none', textContent: 'Pré-visualizar' })),
    el('label', { className: 'row', style: 'margin-top:8px' }, auto, 'Iniciar junto com o Windows'),
    el('h3', { textContent: 'Câmera' }), el('div', { className: 'modes' }, ...Object.entries(MODES).map(([k, [a, b]]) => el('button', { className: w.mode === k ? 'on' : '', html: `<b>${a}</b>${b}`, onclick: () => set({ mode: k }) }))),
    ...(w.mode === 'fixed' || w.mode === 'drift' ? [el('div', { className: 'acts' }, el('button', { className: 'btn', textContent: 'Usar a vista atual do mapa', onclick: () => set({ center: cc, zoom: z }) }), el('span', { className: 'note num', textContent: `${n1(w.center[1], 2)}, ${n1(w.center[0], 2)} · zoom ${n1(w.zoom)}` }))] : []),
    ...(w.mode === 'tour' ? [el('div', { className: 'places' }, ...w.places.map((p, i) => el('div', {}, el('button', { textContent: p.name, style: 'color:var(--ink)', onclick: () => map.flyTo({ center: p.center, zoom: p.zoom }) }), el('span', { textContent: `${n1(p.center[1])}, ${n1(p.center[0])}` }), el('button', { textContent: 'Remover', disabled: w.places.length < 2, onclick: () => set({ places: w.places.filter((_, j) => j !== i) }) })))),
    el('div', { className: 'acts' }, nm, el('button', { className: 'btn', textContent: 'Adicionar vista atual', onclick: () => set({ places: [...w.places, { name: nm.value.trim() || `Lugar ${w.places.length + 1}`, center: cc, zoom: z }] }) }))] : []),
    ...(w.mode === 'tour' || w.mode === 'storm' ? [el('div', { className: 'note', style: 'margin-top:8px', textContent: 'Tempo em cada lugar' }), rng(10, 300, 5, w.dwell, v => v + ' s', v => { clearTimeout(dwT); dwT = setTimeout(() => set({ dwell: v }, false), 300); })] : []),
    el('h3', { textContent: 'Tela e desempenho' }),
    el('div', { className: 'f2' }, el('div', {}, el('div', { className: 'note', textContent: 'Monitor' }), (() => { const s = el('select', { className: 'txt', onchange: () => set({ monitor: s.value }) }, ...[['primary', 'Principal'], ['all', 'Todos, como uma tela só'], ...(desk.monitors || []).map((m, i) => [String(i), `Monitor ${i + 1} (${m})`])].map(([v, n]) => el('option', { value: v, textContent: n }))); s.value = w.monitor; return s; })()),
      el('div', {}, el('div', { className: 'note', textContent: 'Quadros por segundo' }), seg([[15, '15'], [24, '24'], [30, '30'], [60, '60']], w.fps, v => set({ fps: v }))),
      el('div', {}, el('div', { className: 'note', textContent: 'Resolução dos efeitos' }), seg([[.5, 'Leve'], [.75, 'Média'], [1, 'Total']], w.scale, v => set({ scale: v }))),
      el('div', {}, el('div', { className: 'note', textContent: 'Escurecer' }), rng(0, .7, .05, w.dim, v => Math.round(v * 100) + ' %', v => { clearTimeout(dwT); dwT = setTimeout(() => set({ dim: v }, false), 250); }))),
    sw('pause_fullscreen', 'Pausar quando houver programa em tela cheia ou maximizado'), sw('pause_battery', 'Pausar na bateria'), sw('hud', 'Mostrar relógio e resumo'), sw('labels', 'Mostrar nomes de cidades e valores'),
    ...(desk.supported ? [el('div', { className: 'acts' }, el('button', { className: 'btn', textContent: 'Encerrar o AtmosBR', onclick: async () => { await fetch('api/quit', { method: 'POST' }); document.body.innerHTML = '<p style="display:grid;place-items:center;height:100vh">AtmosBR encerrado. Pode fechar esta aba.</p>'; } }), el('span', { className: 'note', textContent: desk.state || 'Fechar esta aba não encerra o programa nem o papel de parede.' }))] : []),
    el('p', { className: 'note', style: 'margin-top:12px', textContent: 'O papel de parede usa as mesmas camadas e filtros que você deixar ligados no painel principal.' }));
  B.scrollTop = y;
}
let dwT;

/* linha do tempo */
function ticks() { if (WP) return; const [a, b] = range(), X = t => (t - a) / (b - a) * 100, h = []; for (const [, m] of satT) if (m > a) h.push(`<i style="left:${X(m)}%"></i>`); for (const [t] of rainT) if (t > a) h.push(`<i class="r" style="left:${X(t)}%"></i>`); const st = span() > 3600 ? 1800 : 900; for (let t = Math.ceil(a / st) * st; t < b - 120; t += st) if (X(t) > 3) h.push(`<u style="left:${X(t)}%">${hm(t)}</u>`); $('#ticks').innerHTML = h.join(''); }
let kT = 0;
function knob() { if (WP) return; const [a, b] = range(), p = Math.min(100, Math.max(0, (cur - a) / (b - a) * 100)); $('#knob').style.left = $('#fill').style.width = p + '%'; const t = performance.now(); if (t - kT < 120) return; kT = t; const lag = b - cur, last = satT.at(-1)?.[1]; $('#stamp').innerHTML = `${hm(cur)}<small>${lag < 45 ? (last && b - last > 300 ? 'agora, projetado' : 'agora') : `há ${ago(lag)}`}</small>`; }
function modeUI() { $$('#mode button').forEach(b => b.classList.toggle('on', b.dataset.m === V.mode)); $('#play').classList.toggle('off', !playing); }
if (!WP) {
  $$('#mode button').forEach(b => b.onclick = () => { V.mode = b.dataset.m; scrub = null; playing = true; loopT = 0; ltgDirty = true; modeUI(); ticks(); save(); });
  $('#play').onclick = () => { playing = !playing; if (playing) scrub = null; modeUI(); };
  const tr = $('#track'), mv = e => { const r = tr.getBoundingClientRect(), [a, b] = range(); if (V.mode === 'live') { V.mode = 'loop'; } scrub = a + Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * (b - a); playing = false; modeUI(); };
  tr.onpointerdown = e => { tr.setPointerCapture(e.pointerId); mv(e); tr.onpointermove = mv; }; tr.onpointerup = () => { tr.onpointermove = null; };
  tr.onkeydown = e => { const d = { ArrowLeft: -600, ArrowRight: 600 }[e.key]; if (d) { const [a, b] = range(); scrub = Math.min(b, Math.max(a, (scrub ?? cur) + d)); playing = false; modeUI(); } };
  $$('.fold').forEach(b => b.onclick = () => b.parentElement.classList.toggle('shut'));
  $$('[data-open]').forEach(b => b.onclick = () => { $('#' + b.dataset.open).showModal(); srcUI(); wallUI(); });
  $$('dialog').forEach(d => d.addEventListener('click', e => { if (e.target === d) d.close(); }));
  const bare = () => document.body.classList.toggle('bare'); $('#hide').onclick = $('#show').onclick = bare;
  addEventListener('keydown', e => { if (e.target.matches('input,select')) return; if (e.key === 'h' || e.key === 'H') bare(); if (e.key === ' ' && !e.target.matches('button')) { e.preventDefault(); $('#play').click(); } if (e.key === 'Escape') card.hidden = true; });
  $$('#zoom button').forEach(b => b.onclick = () => +b.dataset.z ? map.easeTo({ zoom: map.getZoom() + +b.dataset.z, duration: 300 }) : home());
}
setInterval(() => {
  const d = new Date(now() * 1000), t = d.toLocaleTimeString('pt-BR', { timeZone: TZ }); if (!WP) { $('#clock').innerHTML = `<b>${t}</b> Brasília`; return; }
  if (paused) return; $('#hudt').textContent = t.slice(0, 5); const s = meta?.summary; if (s?.counts) { $('#huds').textContent = [s.hot[0] && `${n1(s.hot[0].v, 0)}° em ${s.hot[0].name}`, s.rainpct != null && `chuva em ${n1(s.rainpct)}% do país`, `${n1(s.ltgbr, 0)} raios em 7 min`].filter(Boolean).join('  ·  '); }
}, 1000);

/* ---------- camera do papel de parede ---------- */
let camI = -1, camAt = 0, camNew = true, camReady = false, driftA = 0, driftN = 0, wpLabel = '';
function camTick(ms, dt) {
  if (!WP || !cfg) return; const w = S();
  if (camNew) { const first = !camReady; camNew = false; camReady = true; camI = -1; camAt = 0; map.stop(); if (w.mode === 'fixed' || w.mode === 'drift') { const o = { center: w.center, zoom: w.zoom }; first ? map.jumpTo(o) : map.flyTo({ ...o, duration: 3000, essential: true }); $('#hudp').textContent = ''; } driftA = 0; camAt = ms + (w.mode === 'drift' ? 3500 : 0); }
  if (w.mode === 'drift' && ms > camAt) { driftA += dt / 1000 / 240 * Math.PI * 2; if (ms - driftN > 1000 / Math.min(30, w.fps || 30)) { driftN = ms; const r = 90 / (512 * 2 ** w.zoom) * 360, g = Math.min(1, driftA * 3); map.jumpTo({ center: [w.center[0] + r * 1.7 * Math.sin(driftA) * g, w.center[1] + r * .8 * Math.sin(driftA * 2) * g] }); } }
  if ((w.mode === 'tour' || w.mode === 'storm') && ms > camAt) {
    const L = w.mode === 'tour' ? w.places : (meta?.summary.storms || []).map(s => ({ name: `Tempestade ${s.km > 25 ? `a ${s.km} km de` : 'em'} ${s.near}`, center: [s.lon, s.lat], zoom: 6.3 }));
    if (!L.length) { if (camI !== -2) { camI = -2; map.flyTo({ center: w.center, zoom: w.zoom, duration: 4000, essential: true }); $('#hudp').textContent = ''; } camAt = ms + 15000; return; }
    camI = (Math.max(-1, camI) + 1) % L.length; const p = L[camI]; if (L.length > 1 || camAt === 0 || w.mode === 'storm') map.flyTo({ center: p.center, zoom: p.zoom, duration: camAt ? 5200 : 0, curve: 1.2, essential: true }); $('#hudp').textContent = p.name; camAt = ms + (w.dwell || 45) * 1000;
  }
}

/* ---------- ligacao ao vivo ---------- */
function onCfg(m) { const first = !cfg; cfg = m.cfg; desk = m.desktop; camNew = true; if (WP || first) { setView(cfg.view); if (R) apply(); } if (WP) { document.body.classList.toggle('hud', !!S().hud); $('#dim').style.opacity = S().dim || 0; labels(); } else if ($('#wall').open && !first) wallUI(); }
function onMeta(m) {
  meta = m; skew = Math.abs(m.now - Date.now() / 1000) > 5 ? m.now - Date.now() / 1000 : 0; if (!R) return;
  syncFrames(); syncFields().catch(() => { fver = 0; }); syncStations().catch(() => { sver = 0; }); syncAlerts().catch(() => { }); nowUI(); srcUI(); ticks();
  if (!radars.length && m.sources.find(s => s.key === 'inpe')?.count) loadRadars(); boot();
}
function boot() { const b = $('#boot'); if (b.classList.contains('done')) return; if (frames.sat.size || (meta && now() - BOOT > 14)) b.classList.add('done'); else { $('#bootmsg').textContent = satT.length ? 'Montando as nuvens…' : 'Baixando o satélite e as estações…'; setTimeout(boot, 400); } }
let wsW = 0, wsH = 0;
const size = () => { if (WP && ws?.readyState === 1) { const a = Math.round(innerWidth * devicePixelRatio), b = Math.round(innerHeight * devicePixelRatio); if (a !== wsW || b !== wsH) { wsW = a; wsH = b; ws.send(JSON.stringify({ size: [a, b] })); } } };
addEventListener('resize', size); if (WP) { document.title = 'AtmosBR papel de parede'; setInterval(size, 10000); }
const BOOT = Date.now() / 1000; let ws, wait = 1000;
function connect() {
  ws = new WebSocket(new URL(WP ? 'ws?wp' : 'ws', location.href).href.replace(/^http/, 'ws')); ws.onopen = () => { wait = 1000; paused = false; prev = performance.now(); wsW = wsH = 0; size(); };
  ws.onmessage = e => { const m = JSON.parse(e.data); if (m.k === 'meta') onMeta(m); else if (m.k === 'ltg') addLtg(m); else if (m.k === 'traf') onTraffic(m); else if (m.k === 'cfg') onCfg(m); else if (m.k === 'pause' && WP) { paused = m.on; prev = performance.now(); } };
  ws.onclose = () => { $('#live').className = 'bad'; $('#live span').textContent = 'Sem contato com o programa, reconectando…'; setTimeout(connect, wait); wait = Math.min(15000, wait * 1.7); };
}
function initGL() {
  R = new Renderer(cv); T = { rain: lut(R, RAIN) }; for (const k in RAMP) T[k] = lut(R, RAMP[k].s); ATL = iconAtlas(R); if (bd) R.buffer('bd', bd, 8, [[0, 2, R.gl.FLOAT, false, 0]]);
}
let bd = null;
cv.addEventListener('webglcontextlost', e => { e.preventDefault(); lost = true; }); cv.addEventListener('webglcontextrestored', () => { lost = false; frames.sat.clear(); frames.rain.clear(); frames.flow.clear(); covTex = windTex = null; gradTex = { a: null, b: null, t0: 0, key: '' }; fver = 0; T = {}; initGL(); if (meta) onMeta(meta); apply(); });
(async () => {
  document.body.classList.toggle('wp', WP); pad();
  try { initGL(); } catch (e) { $('#bootmsg').textContent = 'Este navegador não oferece WebGL2, necessário para desenhar o mapa. ' + e.message; throw e; }
  const [b, c] = await Promise.all([fetch('data/borders.bin').then(r => r.arrayBuffer()), fetch('data/cities.json').then(r => r.json())]);
  const n = new Uint32Array(b, 0, 2), f = new Float32Array(b, 8); bd = new Float32Array(f.length); for (let i = 0; i < f.length; i += 2) { bd[i] = (f[i] - X0) / DX; bd[i + 1] = (f[i + 1] - Y0) / DY; } nBr = n[0] * 2; nOut = n[1] * 2; R.buffer('bd', bd, 8, [[0, 2, R.gl.FLOAT, false, 0]]);
  const known = () => map.setFilter('town', ['all', ['in', 'class', 'town', 'village', 'suburb'], ['!in', 'name', ...c.map(q => q[0])]]); map.isStyleLoaded() ? known() : map.once('load', known);
  cities = c.map(q => [q[0], ux(q[1]), uy(q[2]), q[3], q[4], q[5]]); view = camera(); await Promise.all(['500 12px Plex', '500 11px PlexMono'].map(f => document.fonts.load(f))).catch(() => { });
  connect(); modeUI(); legend(); labels(); requestAnimationFrame(loop); map.on('load', () => { syncAlerts(); loadRadars(); }); setInterval(() => { upStations(); if (R && !WP) srcUI(); }, 20000); setInterval(loadRadars, 300000);
})();
window.__a = { map, get V() { return V; }, set: o => { Object.assign(V, o); apply(); }, get st() { return { sat: frames.sat.size, rain: frames.rain.size, planes: planes.size, n: stIdx.length, cur, meta, err: R?.gl.getError() }; }, scrub: t => { scrub = t; } };
