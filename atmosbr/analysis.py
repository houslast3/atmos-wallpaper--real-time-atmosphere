"""Analise objetiva: parte de um campo de fundo (modelo) e o corrige com todas as estacoes,
em tres passadas (Barnes), rejeitando leituras incoerentes com as vizinhas."""
import datetime as dt, json, logging, time
import numpy as np
from scipy.ndimage import map_coordinates, gaussian_filter
from scipy.spatial import cKDTree
from .geo import FIELD, LON0, LON1, LAT0, LAT1, elevation, merc_x, merc_y

log = logging.getLogger("atmosbr.analysis")
STEP = 2.0
NLON = np.arange(LON0, LON1 + .1, STEP)
NLAT = np.arange(LAT0, LAT1 + .1, STEP)
LAPSE = .0062
HV = ["temperature_2m", "dew_point_2m", "pressure_msl", "wind_speed_10m", "wind_direction_10m", "precipitation",
      "wind_speed_850hPa", "wind_direction_850hPa", "wind_speed_250hPa", "wind_direction_250hPa"]


class Background:
    """Open-Meteo em 575 pontos, com serie horaria: uma busca a cada 3 h basta."""

    def __init__(self):
        self.t = None
        self.f = {}

    async def fetch(self, net):
        la, lo = np.meshgrid(NLAT, NLON, indexing="ij")
        la, lo = la.ravel(), lo.ravel()
        res = []
        for i in range(0, len(la), 96):
            b = await net.get("https://api.open-meteo.com/v1/forecast", params=dict(
                latitude=",".join(f"{x:g}" for x in la[i:i + 96]), longitude=",".join(f"{x:g}" for x in lo[i:i + 96]),
                hourly=",".join(HV), past_hours="26", forecast_hours="8", wind_speed_unit="ms", timeformat="unixtime"))
            res += json.loads(b)
        sh = (len(NLAT), len(NLON))
        nt = len(res[0]["hourly"]["time"])
        g = {k: np.array([[np.nan if v is None else v for v in r["hourly"][k]] for r in res], "f4").T.reshape(nt, *sh) for k in HV}
        z = np.array([r.get("elevation") or 0 for r in res], "f4").reshape(sh)
        for k in g:
            g[k] = np.where(np.isfinite(g[k]), g[k], np.nanmean(g[k]))

        def uv(s, d):
            a = np.radians(d)
            return -s * np.sin(a), -s * np.cos(a)
        f = {"T": g[HV[0]] + LAPSE * z, "Td": g[HV[1]] + LAPSE * .5 * z, "P": g[HV[2]], "r": g[HV[5]]}
        f["u"], f["v"] = uv(g[HV[3]], g[HV[4]])
        f["u850"], f["v850"] = uv(g[HV[6]], g[HV[7]])
        f["u250"], f["v250"] = uv(g[HV[8]], g[HV[9]])
        self.t, self.f = np.array(res[0]["hourly"]["time"], "f8"), f

    def _tw(self, t):
        x = np.clip((np.asarray(t, "f8") - self.t[0]) / 3600, 0, len(self.t) - 1.001)
        i = x.astype(int)
        return i, x - i

    def grid(self, k, t):
        """Campo na grade FIELD no instante t."""
        i, w = self._tw(t)
        a = self.f[k][i] * (1 - w) + self.f[k][i + 1] * w
        r, c = (FIELD.lat - LAT0) / STEP, (FIELD.lon - LON0) / STEP
        R, C = np.meshgrid(r, c, indexing="ij")
        o = map_coordinates(a, [R, C], order=3, mode="nearest").astype("f4")
        return o - self._lap(k) * elevation()

    @staticmethod
    def _lap(k):
        return LAPSE if k == "T" else LAPSE * .5 if k == "Td" else 0

    def at(self, k, t, lon, lat, z):
        """Valor em pontos e instantes individuais (altitude real da estacao)."""
        i, w = self._tw(t)
        r, c = (lat - LAT0) / STEP, (lon - LON0) / STEP
        a = map_coordinates(self.f[k], [i, r, c], order=1, mode="nearest")
        b = map_coordinates(self.f[k], [i + 1, r, c], order=1, mode="nearest")
        return a * (1 - w) + b * w - self._lap(k) * z


def _xy(lon, lat):
    """Coordenadas aproximadas em km (escala local corrigida na distancia)."""
    return np.stack([merc_x(lon), merc_y(lat)], -1) * 40075.0


_gx = _xy(*np.meshgrid(FIELD.lon, FIELD.lat))
_gc = np.cos(np.radians(FIELD.lat))[:, None, None]


def _spread(tree, r, w, xy, cs, L, k, skip=0, eps=.25, query=None):
    """Pesos gaussianos de Barnes para os k vizinhos mais proximos, em float32.

    Devolve (media ponderada, soma dos pesos, consulta). A consulta a arvore pode ser
    reaproveitada entre escalas: so os pesos mudam de uma escala para outra."""
    kk = min(k + skip, len(r))
    cut = L * 3.2 / .8
    if query is None:
        d, i = tree.query(xy, k=kk, distance_upper_bound=cut, workers=1)
        if kk == 1:
            d, i = d[..., None], i[..., None]
        query = d[..., skip:], i[..., skip:]
    d, i = query
    bad = ~np.isfinite(d)
    np.copyto(i, 0, where=bad)
    f = d.astype("f4")
    f *= np.float32(1.0 / L) * np.asarray(cs, "f4")
    np.square(f, out=f)
    f *= np.float32(-.5)
    np.exp(f, out=f)                                  # vizinho ausente (inf) vira peso 0
    np.multiply(f, d <= cut, out=f)                   # mesmo raio de corte em todas as escalas
    f *= np.asarray(w, "f4")[i]
    num = np.einsum("...k,...k->...", f, np.asarray(r, "f4")[i])
    den = f.sum(-1, dtype="f4")
    return num / (den + eps), den, query


def barnes(lon, lat, res, q, scales, eps=.25, limit=None):
    """Espalha residuos de estacoes na grade FIELD. Devolve (campo, aceitas)."""
    ok = np.isfinite(res)
    out = np.zeros(FIELD.shape, "f4")
    if ok.sum() < 3:
        return out, ok
    p, c = _xy(lon, lat), np.cos(np.radians(lat))
    if limit:                                   # coerencia com vizinhas
        idx = np.flatnonzero(ok)
        t = cKDTree(p[idx])
        m, s, _ = _spread(t, res[idx], q[idx], p[idx], c[idx, None], scales[0], 12, skip=1)
        off = np.abs(res[idx] - m) > limit * (1 + 1.5 / (1 + s))
        ok[idx[off]] = False
    idx = np.flatnonzero(ok)
    if len(idx) < 3:
        return out, ok
    t = cKDTree(p[idx])
    r = res[idx].astype("f8").copy()
    w = q[idx].astype("f4", copy=False)
    k = min(16, len(idx))
    qg = qs = None
    for L in scales:
        g, _, qg = _spread(t, r, w, _gx, _gc, L, k, query=qg)
        out += g
        a, _, qs = _spread(t, r, w, p[idx], c[idx, None], L, k, query=qs)
        r -= a
    return out, ok


QW = {"inmet": 1.0, "metar": 1.0, "boia": .9, "navio": .6, "rio": .7, "amador": .35, "cemaden": 1.0}


def run(store, bg, acc, winds, now=None):
    """Todos os campos da tela. Devolve dict nome -> grade float32."""
    now = now or time.time()
    out, bad = {}, {}
    L = [s for s in list(store.s.values()) if now - s["t"] < 7200]
    has = bg.t is not None

    def pick(k, ks=None, age=7200):
        a = [(s["lon"], s["lat"], s["vt"].get(k, s["t"]), s[k], s.get("elev"), QW[s["net"]], s["id"]) for s in L
             if s.get(k) is not None and now - s.get("vt", {}).get(k, s["t"]) < age]
        if not a:
            return None
        c = list(zip(*a))
        z = np.array([np.nan if x is None else x for x in c[4]], "f8")
        lon, lat = np.array(c[0]), np.array(c[1])
        cx, cy = FIELD.px(lon, lat)
        zg = map_coordinates(elevation(), [cy, cx], order=1, mode="nearest")
        return lon, lat, np.array(c[2], "f8"), np.array(c[3], "f8"), np.where(np.isfinite(z), z, zg), np.array(c[5]), c[6]

    base = {"T": 25.0, "Td": 18.0, "P": 1012.0, "u": 0.0, "v": 0.0}

    def field(k, d, val, scales, limit):
        G = bg.grid(k, now) if has else np.full(FIELD.shape, base[k], "f4") - Background._lap(k) * elevation()
        if d is None:
            return G
        lon, lat, t, _, z, q, ids = d
        B = bg.at(k, t, lon, lat, z) if has else base[k] - Background._lap(k) * z
        cor, ok = barnes(lon, lat, val - B, q, scales, limit=limit)
        for i in np.flatnonzero(~ok):
            bad.setdefault(ids[i], []).append(k)
        return G + cor
    S = (320, 140, 60)
    d = pick("T"); out["T"] = field("T", d, d[3] if d else None, S, 6)
    d = pick("Td"); out["Td"] = np.minimum(field("Td", d, d[3] if d else None, S, 7), out["T"])
    d = pick("P"); out["P"] = gaussian_filter(field("P", d, d[3] if d else None, (350, 170, 90), 3.5), 1)
    d = pick("ws")
    if d:
        wd = np.array([store.s[i].get("wd") if store.s[i].get("wd") is not None else np.nan for i in d[6]], "f8")
        calm = d[3] < .3
        a = np.radians(np.where(calm, 0, wd))
        u, v = np.where(calm, 0, -d[3] * np.sin(a)), np.where(calm, 0, -d[3] * np.cos(a))
        out["u"], out["v"] = field("u", d, u, S, 7), field("v", d, v, S, 7)
    else:
        out["u"], out["v"] = field("u", None, None, S, 7), field("v", None, None, S, 7)
    e = lambda x: np.exp(17.625 * x / (243.04 + x))
    out["RH"] = np.clip(100 * e(out["Td"]) / e(out["T"]), 1, 100).astype("f4")
    d = pick("dp3", age=10800) if any(s.get("dp3") is not None for s in L) else None
    G = bg.grid("P", now) - bg.grid("P", now - 10800) if has else np.zeros(FIELD.shape, "f4")
    if d:
        B = (bg.at("P", d[2], d[0], d[1], d[4]) - bg.at("P", d[2] - 10800, d[0], d[1], d[4])) if has else 0
        G = G + barnes(d[0], d[1], d[3] - B, d[5], (300, 140, 80), limit=3.0)[0]
    out["dp3"] = gaussian_filter(G, 1)
    for lv, (a, b) in {"850": (700, 1100), "250": (100, 350)}.items():
        for c, j in (("u", 2), ("v", 3)):
            G = bg.grid(c + lv, now) if has else np.zeros(FIELD.shape, "f4")
            if winds is not None and len(winds):
                w = winds[(winds[:, 4] >= a) & (winds[:, 4] < b)][::2]
                if len(w) > 20:
                    B = bg.at(c + lv, np.full(len(w), now), w[:, 0], w[:, 1], 0) if has else 0
                    G = G + barnes(w[:, 0], w[:, 1], w[:, j] - B, np.ones(len(w)), (200, 90), limit=12)[0]
            out[c + lv] = G.astype("f4")
    for h in (1, 3, 6, 12, 24):
        k = f"r{h}"
        G = acc.total(now, h)
        d = pick(k, age=5400)
        if d:
            cx, cy = FIELD.px(d[0], d[1])
            B = map_coordinates(G, [cy, cx], order=1, mode="nearest")
            # pluviometro em zero no meio de vizinhos molhados costuma estar entupido
            q = np.where((d[3] == 0) & (B > 5), .25, d[5])
            G = G + barnes(d[0], d[1], d[3] - B, q, (55, 25), eps=.35)[0]
        out[k] = np.maximum(G, 0).astype("f4")
    return out, bad
