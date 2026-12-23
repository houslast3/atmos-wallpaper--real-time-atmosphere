"""Movimento das nuvens: compara dois quadros de satelite e estima, ponto a ponto,
quanto cada nuvem andou (casamento de blocos com precisao subpixel)."""
import numpy as np
from scipy.ndimage import uniform_filter, gaussian_filter
from .geo import FLOW, resize

R = 4        # busca +-4 px da grade FLOW (~14 km cada) -> ate ~90 m/s em 10 min


def flow(bt0, bt1, dt, winds=None):
    """Devolve (u, v) em px FLOW por segundo e a confianca. v positivo = sul."""
    a = resize(np.minimum(bt0, 285), FLOW.shape)
    b = resize(np.minimum(bt1, 285), FLOW.shape)
    a, b = gaussian_filter(a, .7), gaussian_filter(b, .7)
    n = 2 * R + 1
    cost = np.empty((n, n) + a.shape, "f4")
    pad = np.pad(a, R, mode="edge")
    H, W = a.shape
    for j in range(n):
        for i in range(n):
            # deslocamento (dx,dy) = (i-R, j-R): b(x) = a(x-d)
            s = pad[2 * R - j:2 * R - j + H, 2 * R - i:2 * R - i + W]
            cost[j, i] = uniform_filter((b - s) ** 2, 11)
    dist = np.hypot(*np.mgrid[-R:R + 1, -R:R + 1])[..., None, None]
    var = uniform_filter(b * b, 11) - uniform_filter(b, 11) ** 2
    c = cost + .012 * dist * (var + 1)
    k = c.reshape(n * n, -1).argmin(0)
    jj, ii = np.divmod(k, n)
    p = np.arange(H * W)
    flat = cost.reshape(n, n, -1)

    def sub(cm, c0, cp):
        d = cm - 2 * c0 + cp
        return np.where(d > 1e-6, np.clip(.5 * (cm - cp) / np.maximum(d, 1e-6), -.5, .5), 0)
    ic, jc = np.clip(ii, 1, n - 2), np.clip(jj, 1, n - 2)
    c0 = flat[jc, ic, p]
    dx = (ic - R + sub(flat[jc, ic - 1, p], c0, flat[jc, ic + 1, p])).reshape(H, W)
    dy = (jc - R + sub(flat[jc - 1, ic, p], c0, flat[jc + 1, ic, p])).reshape(H, W)
    best = c0.reshape(H, W)
    # confianca: textura boa, erro pequeno, fora da borda de busca, ha nuvem
    w = np.clip(var / 40, 0, 1) * np.clip(1 - best / (var + 2), 0, 1) ** 2
    w *= np.clip((288 - resize(bt1, FLOW.shape)) / 15, 0.02, 1)
    w[(np.abs(dx) > R - .6) | (np.abs(dy) > R - .6)] = 0
    u, v = dx / dt, dy / dt
    if winds is not None and len(winds):
        # vetores oficiais DMW/NOAA reforcam a estimativa
        kx = 1000 / (FLOW.km_per_px() * 1000)
        cx, cy = FLOW.px(winds[:, 0], winds[:, 1])
        r, q = np.clip(np.rint(cy).astype(int), 0, H - 1), np.clip(np.rint(cx).astype(int), 0, W - 1)
        wu, wv, ww = np.zeros((H, W)), np.zeros((H, W)), np.zeros((H, W))
        s = kx[r] / 1000
        np.add.at(wu, (r, q), winds[:, 2] * s)
        np.add.at(wv, (r, q), -winds[:, 3] * s)
        np.add.at(ww, (r, q), 1.0)
        u, v, w = u * w + .6 * wu, v * w + .6 * wv, w + .6 * ww
    else:
        u, v = u * w, v * w
    ou, ov, ow = 0, 0, 1e-6
    for sg, g in ((5, 1.0), (14, .12), (40, .01)):       # suaviza e preenche vazios
        ou = ou + g * gaussian_filter(u, sg)
        ov = ov + g * gaussian_filter(v, sg)
        ow = ow + g * gaussian_filter(w, sg)
    return (ou / ow).astype("f4"), (ov / ow).astype("f4"), np.clip(gaussian_filter(w, 4) * 3, 0, 1).astype("f4")
