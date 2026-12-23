"""Radares: mosaico RainViewer (todos os radares do pais, a cada 10 min) e
catalogo STAC do INPE com a refletividade bruta (dBZ) de cada radar."""
import asyncio, io, json, os, re, time, datetime as dt, logging
import numpy as np
from PIL import Image
from .geo import FRAME, ASSETS, LON0, LON1, LAT0, LAT1, X0, X1, Y0, Y1, merc_x, merc_y

log = logging.getLogger("atmosbr.radar")
Z = 5
S = 512 * 2 ** Z
TX0, TX1 = int(X0 * 2 ** Z), int(X1 * 2 ** Z)
TY0, TY1 = int(Y0 * 2 ** Z), int(Y1 * 2 ** Z)
STAC = "https://data.inpe.br/bdc/stac/v1/collections/br-weather-radar-cappi-1/items"

NAMES = {
    "petrolina": "Petrolina/PE", "macae": "Macaé/RJ", "santatereza": "Santa Teresa/ES", "cangucu": "Canguçu/RS",
    "morroigreja": "Morro da Igreja/SC", "picocouto": "Pico do Couto/RJ", "saoroque": "São Roque/SP",
    "salvador": "Salvador/BA", "maceio": "Maceió/AL", "saofrancisco": "São Francisco/MG", "chapeco": "Chapecó/SC",
    "quixeramobim": "Quixeramobim/CE", "fortaleza": "Fortaleza/CE", "tefe": "Tefé/AM", "saogabriel": "São Gabriel da Cachoeira/AM",
    "saoluis": "São Luís/MA", "boavista": "Boa Vista/RR", "macapa": "Macapá/AP", "cruzeirodosul": "Cruzeiro do Sul/AC",
    "portovelho": "Porto Velho/RO", "manaus": "Manaus/AM", "belem": "Belém/PA", "santarem": "Santarém/PA",
    "natal": "Natal/RN", "jaraguari": "Jaraguari/MS", "gama": "Gama/DF", "almenara": "Almenara/MG", "tresmarias": "Três Marias/MG",
    "santiago": "Santiago/RS", "guaratiba": "Guaratiba/RJ", "ararangua": "Araranguá/SC", "lontras": "Lontras/SC", "tabatinga": "Tabatinga/AM",
}

_t = json.load(open(os.path.join(ASSETS, "rv_universal_blue.json")))
_pal = np.array([[int(c[i:i + 2], 16) for i in (1, 3, 5, 7)] for _, c in _t], "i4")
_dbz = np.array([d for d, _ in _t], "f4")
_lut = {}


def decode_tile(b):
    """PNG do RainViewer -> dBZ (float), -99 sem eco."""
    a = np.asarray(Image.open(io.BytesIO(b)).convert("RGBA")).astype("i4")
    key = (a[..., 0] << 24 | a[..., 1] << 16 | a[..., 2] << 8 | a[..., 3]).astype("i8")
    out = np.full(key.shape, -99, "f4")
    for k in np.unique(key):
        if k & 255 == 0:
            continue
        if k not in _lut:
            c = np.array([(k >> 24) & 255, (k >> 16) & 255, (k >> 8) & 255, k & 255])
            d = ((_pal - c) ** 2).sum(1)
            i = int(d.argmin())
            _lut[k] = float(_dbz[i]) if d[i] < 400 else -99.0
        out[key == k] = _lut[k]
    return out


def _crop(m, mode):
    box = (X0 * S - TX0 * 512, Y0 * S - TY0 * 512, X1 * S - TX0 * 512, Y1 * S - TY0 * 512)
    return np.asarray(Image.fromarray(m).resize((FRAME.w, FRAME.h), mode, box=box))


async def _mosaic(net, fmt, conv, fill):
    m = np.full(((TY1 - TY0 + 1) * 512, (TX1 - TX0 + 1) * 512), fill, "f4")

    async def one(x, y):
        b = await net.get(fmt.format(z=Z, x=x, y=y))
        m[(y - TY0) * 512:(y - TY0 + 1) * 512, (x - TX0) * 512:(x - TX0 + 1) * 512] = conv(b)
    await asyncio.gather(*[one(x, y) for x in range(TX0, TX1 + 1) for y in range(TY0, TY1 + 1)])
    return m


async def rv_index(net):
    d = json.loads(await net.get("https://api.rainviewer.com/public/weather-maps.json"))
    return d["host"], [(f["time"], f["path"]) for f in d["radar"]["past"]]


async def rv_frame(net, host, path):
    m = await _mosaic(net, host + path + "/512/{z}/{x}/{y}/2/0_0.png", decode_tile, -99)
    return _crop(m, Image.NEAREST).copy()


async def rv_coverage(net, host):
    conv = lambda b: (np.asarray(Image.open(io.BytesIO(b)).convert("RGBA"))[..., 3] < 128).astype("f4")
    m = await _mosaic(net, host + "/v2/coverage/0/512/{z}/{x}/{y}/0/0_0.png", conv, 0)
    return _crop(m, Image.BILINEAR) > .5


# ---------- INPE ----------
class Inpe:
    def __init__(self):
        self.radars = {}          # nome -> info
        self.scans = {}           # nome -> [(t, sub-recorte, slice)]

    async def update(self, net, grids=True):
        d = json.loads(await net.get(STAC, params={"limit": "90"}))
        now = time.time()
        for f in d["features"]:
            p = f["properties"]
            n = p["radar"]
            t = dt.datetime.fromisoformat(p["datetime"].replace("Z", "+00:00")).timestamp()
            b = f["bbox"]
            r = self.radars.setdefault(n, dict(id=n, name=NAMES.get(n, n.title()), owner=p["owner"].upper(), t=0,
                                               lon=(b[0] + b[2]) / 2, lat=(b[1] + b[3]) / 2, thumb="", thumb_t=0, nc="", nc_t=0))
            if t > r["t"]:
                r["t"] = t
            a = f["assets"]
            if "thumbnail" in a and t > r["thumb_t"]:
                r["thumb"], r["thumb_t"], r["bbox"] = a["thumbnail"]["href"], t, b
            c = a.get("cappi15l")
            if c and c.get("bdc:size", 1e9) < 160_000 and t > r["nc_t"] and now - t < 7200:
                r["nc"], r["nc_t"], r["nc_new"] = c["href"], t, True
        if grids:
            for n, r in self.radars.items():
                if r.pop("nc_new", False):
                    try:
                        b = await net.get(r["nc"])
                        g = await asyncio.to_thread(self._read, b)
                        self.scans[n] = [s for s in self.scans.get(n, []) if now - s[0] < 2700] + [(r["nc_t"], *g)]
                    except Exception as e:
                        log.info("INPE %s: %s", n, e)
        return len(self.radars), max((r["t"] for r in self.radars.values()), default=0)

    @staticmethod
    def _read(b):
        """CAPPI 3 km do NetCDF -> recorte na grade FRAME (maior dBZ por pixel)."""
        import h5py
        with h5py.File(io.BytesIO(b), "r") as h:
            v = h["dbz"][0, 1].astype("f4")
            la, lo = h["lat"][()], h["lon"][()]
        cx, cy = FRAME.px(lo, la)
        cx, cy = np.rint(cx).astype(int), np.rint(cy).astype(int)
        x0, y0 = cx.min(), cy.min()
        out = np.full((cy.max() - y0 + 1, cx.max() - x0 + 1), -99, "f4")
        Yi, Xi = np.meshgrid(cy - y0, cx - x0, indexing="ij")
        np.maximum.at(out, (Yi, Xi), v)
        return np.clip(out, -99, 80).astype("i1"), int(y0), int(x0)

    def merge(self, dbz, t):
        """Soma ao mosaico os radares do INPE cuja varredura e do mesmo horario."""
        n = 0
        for sc in self.scans.values():
            s = min(sc, key=lambda s: abs(s[0] - t), default=None)
            if s is None or abs(s[0] - t) > 330:
                continue
            g, y0, x0 = s[1:]
            a, b = max(0, y0), max(0, x0)
            c, d = min(dbz.shape[0], y0 + g.shape[0]), min(dbz.shape[1], x0 + g.shape[1])
            if c > a and d > b:
                np.maximum(dbz[a:c, b:d], g[a - y0:c - y0, b - x0:d - x0], out=dbz[a:c, b:d])
                n += 1
        return n
