"""Grade geografica comum (Mercator) usada por satelite, radar, estacoes e tela."""
import math, os, json
import numpy as np

LON0, LON1, LAT0, LAT1 = -76.0, -28.0, -36.0, 8.0
ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


def merc_x(lon):
    return (np.asarray(lon, dtype=np.float64) + 180.0) / 360.0


def merc_y(lat):
    return (1 - np.arcsinh(np.tan(np.radians(np.asarray(lat, dtype=np.float64)))) / math.pi) / 2


def inv_y(y):
    return np.degrees(np.arctan(np.sinh(math.pi * (1 - 2 * np.asarray(y, dtype=np.float64)))))


X0, X1 = float(merc_x(LON0)), float(merc_x(LON1))
Y0, Y1 = float(merc_y(LAT1)), float(merc_y(LAT0))        # Y0 = norte
ASPECT = (Y1 - Y0) / (X1 - X0)


class Grid:
    """Grade regular em Mercator, linha 0 = norte, pontos no centro do pixel."""

    def __init__(self, w):
        self.w, self.h = w, round(w * ASPECT)
        self.lon = LON0 + (np.arange(w) + .5) / w * (LON1 - LON0)
        self.lat = inv_y(Y0 + (np.arange(self.h) + .5) / self.h * (Y1 - Y0))
        self.shape = (self.h, w)

    def px(self, lon, lat):
        """lon/lat -> (coluna, linha) fracionarias."""
        cx = (merc_x(lon) - X0) / (X1 - X0) * self.w - .5
        cy = (merc_y(lat) - Y0) / (Y1 - Y0) * self.h - .5
        return cx, cy

    def km_per_px(self):
        """km por pixel em cada linha."""
        return (LON1 - LON0) / self.w * 111.32 * np.cos(np.radians(self.lat))


FRAME = Grid(2048)      # satelite e chuva  (~2,4 km)
FIELD = Grid(256)       # campos das estacoes (~20 km)
FLOW = Grid(384)        # movimento das nuvens

_elev = np.load(os.path.join(ASSETS, "elev.npy")).astype("f4")
assert _elev.shape == FIELD.shape


def elevation():
    return _elev


def bilinear(grid, field, lon, lat):
    """Amostra um campo da grade em pontos lon/lat."""
    from scipy.ndimage import map_coordinates
    cx, cy = grid.px(lon, lat)
    return map_coordinates(field, [cy, cx], order=1, mode="nearest", prefilter=False)


def resize(a, shape):
    """Redimensiona um campo float com interpolacao bilinear / media."""
    from PIL import Image
    h, w = shape
    f = Image.BOX if a.shape[0] > h else Image.BILINEAR
    return np.asarray(Image.fromarray(np.asarray(a, "f4")).resize((w, h), f))


def _uf():
    from PIL import Image
    im = np.asarray(Image.open(os.path.join(ASSETS, "uf.png")))
    return im, json.load(open(os.path.join(ASSETS, "uf.json")))


UF_MASK, UF_NAMES = _uf()


def uf_at(lon, lat):
    h, w = UF_MASK.shape
    c = int((float(merc_x(lon)) - X0) / (X1 - X0) * w)
    r = int((float(merc_y(lat)) - Y0) / (Y1 - Y0) * h)
    return UF_NAMES[UF_MASK[r, c]] if 0 <= r < h and 0 <= c < w else ""
