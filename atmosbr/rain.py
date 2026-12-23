"""Chuva: une radar (medida) e satelite (estimativa onde nao ha radar) e acumula no tempo."""
import io, json, math, struct, datetime as dt, logging
import numpy as np
from scipy.ndimage import uniform_filter, gaussian_filter, maximum_filter
from .geo import FRAME, FIELD, resize

log = logging.getLogger("atmosbr.rain")


def dbz_to_mm(d):
    """Marshall-Palmer (Z = 200 R^1.6)."""
    return np.where(d > 5, (10 ** (np.minimum(d, 53) / 10) / 200) ** .625, 0).astype("f4")


def mm_to_dbz(r):
    return np.where(r > .05, 10 * np.log10(200 * np.maximum(r, .05) ** 1.6), 0).astype("f4")


def clean(dbz, bt, clear):
    """Remove ruido do radar e confirma cada eco com o satelite:
    eco sob ceu limpo (topo quente) e interferencia, nao chuva."""
    echo = (dbz > 10).astype("f4")
    dens = uniform_filter(echo, 7)
    ok = dens > .28
    if bt is not None:
        cold = maximum_filter(clear - bt, 9)
        ok &= cold > 7
        # chuva forte exige nuvem de verdade
        ok &= (dbz < 40) | (cold > 14)
    return np.where(ok & (dbz > 8), dbz, 0).astype("f4")


Q = (FRAME.h // 4, FRAME.w // 4)       # grade de trabalho das estimativas (~10 km)


def ir_rain(bt, ltg=None):
    """Chuva estimada (mm/h, grade Q) onde nao ha radar: topo frio (Vicente et al. 1998) no nucleo
    da nuvem e, sobretudo, com raios por perto. Calibrada contra os pluviometros do CEMADEN."""
    s = resize(bt, Q)
    r = np.minimum(1.1183e11 * np.exp(-3.6382e-2 * np.clip(s, 195, 260) ** 1.2), 50)
    core = np.clip((gaussian_filter(s, 8) - s) / 12 + .5, 0, 1)
    return np.maximum(r * core * (.5 if ltg is None else .15 + .85 * ltg) - 12, 0).astype("f4")


def _count(lon, lat, w=None):
    a = np.zeros(Q, "f4")
    cx, cy = FRAME.px(lon, lat)
    np.add.at(a, (np.clip(cy / 4, 0, Q[0] - 1).astype(int), np.clip(cx / 4, 0, Q[1] - 1).astype(int)), 1 if w is None else w)
    return a


def lightning_field(pts):
    """Densidade de raios recentes (0..1), grade Q. pts: lon, lat."""
    return np.clip(gaussian_filter(_count(pts[:, 0], pts[:, 1]), 1.5) * 1.5, 0, 1)


def gauge_field(g, sg=4):
    """Peso 0..1 da estimativa: cai onde varios pluviometros vizinhos estao secos. g: lon, lat, mm."""
    k = 2 * math.pi * sg * sg
    n = gaussian_filter(_count(g[:, 0], g[:, 1]), sg) * k
    wet = gaussian_filter(_count(g[:, 0], g[:, 1], (g[:, 2] >= .2).astype("f4")), sg) * k
    return 1 - np.clip(n - .3, 0, 1) * (1 - np.clip(wet / (n + 1e-3) * 2.5, 0, 1))


def fuse(dbz, cov, bt, gain=.2, ltg=None, gauge=None):
    """Campo final em dBZ equivalente. Onde ha radar ativo, vale o radar; fora do alcance,
    ou onde o radar esta mudo sob nuvem fria com raios, vale o satelite."""
    if bt is None:
        return dbz
    e = ir_rain(bt, ltg) * gain
    if gauge is not None:
        e *= gauge
    w = np.clip(gaussian_filter(resize(cov.astype("f4"), Q), 3) * 2 - 1, 0, 1)
    if ltg is not None:
        need = gaussian_filter(((e > .5) & (ltg > .3)).astype("f4"), 8)
        have = gaussian_filter((resize(dbz, Q) > 4).astype("f4"), 18)
        w *= 1 - np.clip(need * 6, 0, 1) * np.clip(1 - have / .012, 0, 1)
    return np.maximum(dbz, mm_to_dbz(resize(np.maximum(e * (1 - w), 0), FRAME.shape)))


def gain_from(dbz, cov, bt, old, ltg):
    """Calibra a estimativa de satelite com o que os radares mediram agora."""
    c = resize(cov.astype("f4"), Q) > .5
    a, b = resize(dbz_to_mm(dbz), Q)[c].mean(), ir_rain(bt, ltg)[c].mean()
    if b < .02:
        return old
    return float(np.clip(.8 * old + .2 * a / b, .1, .4))


# ---------- MERGE/CPTEC (GRIB2) ----------
def _bits(buf, n, w, pos=0):
    """n inteiros de w bits."""
    if w == 0:
        return np.zeros(n, "i8")
    b = np.unpackbits(np.frombuffer(buf, "u1")[pos // 8:(pos + n * w + 7) // 8 + 1])[pos % 8:pos % 8 + n * w]
    return b.reshape(n, w).astype("i8") @ (1 << np.arange(w - 1, -1, -1, dtype="i8"))


def grib2(b):
    """Primeiro campo de um GRIB2 com empacotamento complexo (template 5.3).
    Devolve (valores, lats, lons)."""
    p, S = 16, {}
    end = struct.unpack(">Q", b[8:16])[0]
    while p < end - 4:
        n, s = struct.unpack(">IB", b[p:p + 5])
        S[s] = b[p:p + n]
        p += n
    g, d, z = S[3], S[5], S[7][5:]
    ni, nj = struct.unpack(">II", g[30:38])

    def sg(x, n):
        v = int.from_bytes(x, "big")
        m = 1 << (8 * n - 1)
        return -(v & (m - 1)) if v & m else v
    la1, lo1 = sg(g[46:50], 4) / 1e6, sg(g[50:54], 4) / 1e6
    dx, dy = struct.unpack(">II", g[63:71])
    scan = g[71]
    if struct.unpack(">H", d[9:11])[0] != 3:
        raise ValueError("GRIB2: empacotamento nao previsto")
    N = struct.unpack(">I", d[5:9])[0]
    R = struct.unpack(">f", d[11:15])[0]
    E, D = sg(d[15:17], 2), sg(d[17:19], 2)
    nb, miss = d[19], d[22]
    ng = struct.unpack(">I", d[31:35])[0]
    wref, wb = d[35], d[36]
    lref, linc = struct.unpack(">IB", d[37:42])
    llast, lb = struct.unpack(">IB", d[42:47])
    order, ex = d[47], d[48]
    o = 0
    first = []
    for _ in range(order):
        first.append(sg(z[o:o + ex], ex)); o += ex
    gmin = sg(z[o:o + ex], ex); o += ex
    refs = _bits(z[o:], ng, nb); o += (ng * nb + 7) // 8
    wid = _bits(z[o:], ng, wb) + wref; o += (ng * wb + 7) // 8
    ln = _bits(z[o:], ng, lb) * linc + lref; o += (ng * lb + 7) // 8
    ln[-1] = llast
    v = np.zeros(N, "i8")
    ms = np.zeros(N, bool)
    pos, k = 0, 0
    for r, w, l in zip(refs.tolist(), wid.tolist(), ln.tolist()):
        if w:
            x = _bits(z[o:], l, w, pos)
            v[k:k + l] = x + r
            if miss:
                ms[k:k + l] = x == (1 << w) - 1
            pos += l * w
        else:
            v[k:k + l] = r
            if miss and r == (1 << nb) - 1:
                ms[k:k + l] = True
        k += l
    q = v[~ms]
    if order:
        q[order:] += gmin
        q[:order] = first
        if order == 1:
            q = np.cumsum(q)
        else:
            t = np.empty_like(q)
            f1 = q[1] - q[0]
            t[1:] = np.cumsum(np.concatenate([[f1], q[2:]]))
            t[0] = q[0]
            q = np.cumsum(t)
    out = np.full(N, np.nan)
    out[~ms] = (R + q * 2.0 ** E) / 10.0 ** D
    full = out
    if S.get(6) and S[6][5] == 0:
        bm = np.unpackbits(np.frombuffer(S[6][6:], "u1"))[:ni * nj].astype(bool)
        full = np.full(ni * nj, np.nan)
        full[bm] = out
    a = full.reshape(nj, ni)
    lat = la1 + np.arange(nj) * dy / 1e6 * (1 if scan & 0x40 else -1)
    if lo1 > 180:
        lo1 -= 360
    return a, lat, lo1 + np.arange(ni) * dx / 1e6


def merge_to_field(b):
    """GRIB2 do MERGE -> mm/h na grade FIELD."""
    from scipy.ndimage import map_coordinates
    a, la, lo = grib2(b)
    a = np.where(np.isfinite(a) & (a >= 0) & (a < 300), a, 0)
    r = (FIELD.lat - la[0]) / (la[1] - la[0])
    c = (FIELD.lon - lo[0]) / (lo[1] - lo[0])
    Rr, Cc = np.meshgrid(r, c, indexing="ij")
    return map_coordinates(uniform_filter(a, 2), [Rr, Cc], order=1, mode="constant").astype("f4")


class Accumulator:
    """Chuva por hora: MERGE oficial quando publicado; antes disso, nossa fusao radar+satelite."""

    def __init__(self):
        self.official = {}      # inicio da hora (epoch) -> grade mm
        self.frames = {}        # t do quadro -> grade mm/h

    def add_frame(self, t, dbz):
        self.frames[int(t)] = resize(dbz_to_mm(dbz), FIELD.shape).astype("f2")
        old = t - 26 * 3600
        self.frames = {k: v for k, v in self.frames.items() if k > old}

    def add_official(self, t, f):
        self.official[int(t)] = f.astype("f2")
        self.official = {k: v for k, v in self.official.items() if k > t - 50 * 3600}

    def total(self, now, hours):
        out = np.zeros(FIELD.shape, "f4")
        t0 = now - hours * 3600
        ks = sorted(self.frames)
        h = int(t0 // 3600) * 3600
        while h < now:
            w = min(h + 3600, now) - max(h, t0)
            if w > 0:
                if h in self.official:
                    out += self.official[h] * (w / 3600)
                else:
                    a, b = max(h, t0), min(h + 3600, now)
                    f = [self.frames[k] for k in ks if a - 300 <= k < b + 300]
                    if not f and ks:
                        k = min(ks, key=lambda k: abs(k - (a + b) / 2))
                        f = [self.frames[k]] if abs(k - (a + b) / 2) < 2700 else []
                    if f:
                        out += np.mean(f, 0, dtype="f4") * (w / 3600)
            h += 3600
        return out
