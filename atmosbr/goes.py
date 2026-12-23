"""GOES-19 (NOAA, bucket publico na AWS): nuvens (banda 13) e raios (GLM).
Do arquivo do disco completo (24 MB) baixa apenas os blocos sobre o Brasil (~5 MB)."""
import datetime as dt, io, re, urllib.request, zlib, logging
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import h5py
from .geo import FRAME, LON0, LON1, LAT0, LAT1
from .net import UA

log = logging.getLogger("atmosbr.goes")
BASE = "https://noaa-goes19.s3.amazonaws.com/"
BT_MIN, BT_MAX = 180.0, 310.0
traffic = [0]


def _http(url, rng=None):
    h = {"User-Agent": UA}
    if rng:
        h["Range"] = f"bytes={rng[0]}-{rng[1] - 1}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=40) as r:
        b = r.read()
    traffic[0] += len(b)
    return b


def listing(prefix, after=None):
    u = BASE + "?list-type=2&prefix=" + prefix
    if after:
        u += "&start-after=" + after
    s = _http(u).decode()
    return [(k, int(n)) for k, n in re.findall(r"<Key>(.*?)</Key>.*?<Size>(\d+)</Size>", s)]


def key_time(key):
    m = re.search(r"_s(\d{4})(\d{3})(\d{2})(\d{2})(\d{2})", key)
    y, j, H, M, S = map(int, m.groups())
    return (dt.datetime(y, 1, 1, H, M, S, tzinfo=dt.timezone.utc) + dt.timedelta(days=j - 1)).timestamp()


def hours_back(prefix, n, extra=""):
    now = dt.datetime.now(dt.timezone.utc)
    out = []
    for i in range(n, -1, -1):
        t = now - dt.timedelta(hours=i)
        out += listing(f"{prefix}/{t:%Y/%j/%H}/{extra}")
    return out


class RangeFile(io.RawIOBase):
    """Arquivo remoto com leitura por blocos."""

    def __init__(self, url, size, block=65536):
        self.url, self.size, self.block = url, size, block
        self.pos, self.cache = 0, {}

    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos

    def seek(self, o, w=0):
        self.pos = o if w == 0 else self.pos + o if w == 1 else self.size + o
        return self.pos

    def readinto(self, buf):
        n = min(len(buf), self.size - self.pos)
        if n <= 0:
            return 0
        done = 0
        while done < n:
            b, o = divmod(self.pos, self.block)
            if b not in self.cache:
                self.cache[b] = _http(self.url, (b * self.block, min(self.size, (b + 1) * self.block)))
            c = self.cache[b][o:o + n - done]
            buf[done:done + len(c)] = c
            done += len(c)
            self.pos += len(c)
        return n


class _Nav:
    """Pixel da nossa grade -> linha/coluna do disco completo de 2 km."""

    def __init__(self):
        a, b, H, l0 = 6378137.0, 6356752.31414, 35786023.0 + 6378137.0, np.radians(-75.0)
        e2 = 1 - b * b / a / a
        self.col, self.row = np.empty(FRAME.shape, "f4"), np.empty(FRAME.shape, "f4")
        lon = np.radians(FRAME.lon)[None, :]
        for i in range(0, FRAME.h, 128):            # em faixas, para nao ocupar memoria
            pc = np.arctan(b * b / a / a * np.tan(np.radians(FRAME.lat[i:i + 128])[:, None]))
            rc = b / np.sqrt(1 - e2 * np.cos(pc) ** 2)
            sx = H - rc * np.cos(pc) * np.cos(lon - l0)
            sy = -rc * np.cos(pc) * np.sin(lon - l0)
            sz = rc * np.sin(pc)
            self.row[i:i + 128] = (0.151844 - np.arctan(sz / sx)) / 5.6e-05
            self.col[i:i + 128] = (np.arcsin(-sy / np.sqrt(sx * sx + sy * sy + sz * sz)) + 0.151844) / 5.6e-05


_nav = None


def nav():
    global _nav
    if _nav is None:
        _nav = _Nav()
    return _nav


def fetch_clouds(key, size):
    """Temperatura de brilho (K) da banda 13 na grade FRAME."""
    from scipy.ndimage import map_coordinates
    n = nav()
    url = BASE + key
    f = RangeFile(url, size)
    with h5py.File(f, "r") as h:
        d = h["CMI"]
        cs = d.chunks[0]
        sc, of = float(d.attrs["scale_factor"][0]), float(d.attrs["add_offset"][0])
        r0, r1 = int(n.row.min()) // cs, int(n.row.max() + 1) // cs
        c0, c1 = int(n.col.min()) // cs, int(n.col.max() + 1) // cs
        if d.compression != "gzip":
            raw = d[r0 * cs:(r1 + 1) * cs, c0 * cs:(c1 + 1) * cs]
        else:
            jobs = []
            for r in range(r0, r1 + 1):
                for c in range(c0, c1 + 1):
                    i = d.id.get_chunk_info_by_coord((r * cs, c * cs))
                    if i.byte_offset is not None:
                        jobs.append((i.byte_offset, i.size, r, c, i.filter_mask))
            jobs.sort()
            groups = [[jobs[0]]]
            for j in jobs[1:]:
                p = groups[-1][-1]
                if j[0] - (p[0] + p[1]) < 16384 and j[0] - groups[-1][0][0] < 1 << 20:
                    groups[-1].append(j)
                else:
                    groups.append([j])
            raw = np.full(((r1 - r0 + 1) * cs, (c1 - c0 + 1) * cs), -1, "i2")
            shuffle, dtype = d.shuffle, d.dtype

            def load(g):
                a = g[0][0]
                b = _http(url, (a, g[-1][0] + g[-1][1]))
                for off, sz, r, c, mask in g:
                    z = zlib.decompress(b[off - a:off - a + sz])
                    if shuffle:
                        z = np.frombuffer(z, "u1").reshape(2, -1).T.tobytes()
                    raw[(r - r0) * cs:(r - r0 + 1) * cs, (c - c0) * cs:(c - c0 + 1) * cs] = \
                        np.frombuffer(z, dtype).reshape(cs, cs)
            with ThreadPoolExecutor(4) as ex:
                list(ex.map(load, groups))
    bt = raw.astype("f4") * sc + of
    bt[raw < 0] = 295.0
    out = np.empty(FRAME.shape, "f4")
    for i in range(0, FRAME.h, 128):
        map_coordinates(bt, [n.row[i:i + 128] - r0 * cs, n.col[i:i + 128] - c0 * cs], order=1, mode="nearest",
                        prefilter=False, output=out[i:i + 128])
    return out


def encode_bt(bt):
    return np.clip((BT_MAX - bt) / (BT_MAX - BT_MIN) * 255, 0, 255).astype("u1")


def fetch_lightning(key):
    """Lista [t_epoch, lon, lat, energia_fJ] dos relampagos sobre a area."""
    b = _http(BASE + key)
    with h5py.File(io.BytesIO(b), "r") as h:
        lat, lon = h["flash_lat"][()], h["flash_lon"][()]
        d = h["flash_time_offset_of_first_event"]
        off = d[()].astype("u2") * float(d.attrs["scale_factor"][0]) + float(d.attrs["add_offset"][0])
        e = h["flash_energy"]
        en = (e[()].astype("u2") * float(e.attrs["scale_factor"][0]) + float(e.attrs["add_offset"][0])) * 1e15
        q = h["flash_quality_flag"][()]
    t = key_time(key) + off
    m = (lat > LAT0) & (lat < LAT1) & (lon > LON0) & (lon < LON1) & (q == 0)
    return np.stack([t[m], lon[m], lat[m], en[m]], 1) if m.any() else np.zeros((0, 4))


def fetch_cloud_winds(key):
    """Vetores oficiais de vento derivados das nuvens (DMW): lon, lat, u, v, pressao."""
    b = _http(BASE + key)
    with h5py.File(io.BytesIO(b), "r") as h:
        lat, lon = h["lat"][()], h["lon"][()]
        s, d, p, q = h["wind_speed"][()], h["wind_direction"][()], h["pressure"][()], h["DQF"][()]
    m = (q == 0) & (lat > LAT0) & (lat < LAT1) & (lon > LON0) & (lon < LON1) & (s >= 0) & (s < 120)
    r = np.radians(d[m])
    return np.stack([lon[m], lat[m], -s[m] * np.sin(r), -s[m] * np.cos(r), p[m]], 1).astype("f4")
