"""Aeronaves (ADS-B comunitario) e navios (AIS)."""
import asyncio, json, logging, math, time
import aiohttp
from .geo import LON0, LON1, LAT0, LAT1

log = logging.getLogger("atmosbr.traffic")


class Planes:
    """Circulos de 250 mn cobrindo o Brasil. Regioes movimentadas sao consultadas mais vezes."""

    PTS = [(-23.5, -47), (-15.8, -48), (-9, -36.5), (-29, -51.5), (-20, -41.5), (-3.5, -40), (-12.8, -40.5), (-3, -60), (-1.5, -48.5),
           (-18, -54.5), (-25, -57.5), (-10, -45), (-7, -53), (-12.5, -58), (-9.5, -65), (-4, -67), (3, -61), (2.5, -53),
           (-33.5, -57), (-16.5, -66), (-23, -65), (-31, -66), (-5, -33), (-27, -44), (-20, -34), (3, -46), (-12, -73), (4.5, -71)]

    def __init__(self):
        self.ac = {}
        self.when = [0.0] * len(self.PTS)
        self.n = [50 if i < 7 else 5 for i in range(len(self.PTS))]
        self.k = 0

    def due(self):
        now, best, bi = time.time(), 1.0, None
        for i, t in enumerate(self.when):
            every = 25 if self.n[i] > 25 else 45 if self.n[i] > 8 else 100 if self.n[i] > 1 else 240
            r = (now - t) / every
            if r > best:
                best, bi = r, i
        return bi

    async def step(self, net, src):
        i = self.due()
        if i is None:
            return False
        la, lo = self.PTS[i]
        self.when[i] = time.time()
        self.k += 1
        urls = [f"https://api.adsb.lol/v2/lat/{la}/lon/{lo}/dist/250", f"https://opendata.adsb.fi/api/v3/lat/{la}/lon/{lo}/dist/250"]
        err = None
        for u in (urls if self.k % 2 else urls[::-1]):
            try:
                d = json.loads(await net.get(u, timeout=20))
                break
            except Exception as e:
                err = e
        else:
            raise err
        now = time.time()
        n = 0
        for a in d.get("ac") or d.get("aircraft") or []:
            if a.get("lat") is None or not (LON0 < a["lon"] < LON1 and LAT0 < a["lat"] < LAT1):
                continue
            t = now - float(a.get("seen_pos") or 0)
            o = self.ac.get(a["hex"])
            n += 1
            if o and o["t"] > t:
                continue
            alt = a.get("alt_baro")
            self.ac[a["hex"]] = dict(
                id=a["hex"], lon=round(a["lon"], 4), lat=round(a["lat"], 4), t=round(t, 1),
                alt=0 if alt == "ground" else alt if alt is not None else a.get("alt_geom"), gs=a.get("gs"), trk=a.get("track", a.get("true_heading")),
                vs=a.get("baro_rate", a.get("geom_rate")), cs=(a.get("flight") or "").strip(), reg=a.get("r") or "", typ=a.get("t") or "",
                sq=a.get("squawk") or "", cat=a.get("category") or "", ws=a.get("ws"), wd=a.get("wd"), oat=a.get("oat"))
        self.n[i] = n
        self.ac = {k: a for k, a in self.ac.items() if now - a["t"] < 300}
        src.ok(len(self.ac), now)
        return True


class Ships:
    def __init__(self):
        self.v = {}

    def put(self, id, lon, lat, t, **k):
        if LON0 < lon < LON1 and LAT0 < lat < LAT1:
            s = self.v.setdefault(id, dict(id=id))
            s.update(lon=round(lon, 4), lat=round(lat, 4), t=round(t), **{a: b for a, b in k.items() if b is not None})

    def prune(self):
        now = time.time()
        self.v = {k: s for k, s in self.v.items() if now - s["t"] < 3600}


async def aisstream(hub, src):
    """AIS ao vivo (aisstream.io). Requer chave gratuita do proprio usuario."""
    wait = 15
    while True:
        key = hub.cfg["ais_key"]
        src.enabled = bool(key)
        if not key:
            await asyncio.sleep(5)
            continue
        try:
            async with hub.net.session.ws_connect("wss://stream.aisstream.io/v0/stream", heartbeat=30) as ws:
                await ws.send_json(dict(APIKey=key, BoundingBoxes=[[[LAT0, -56], [LAT1, LON1]], [[-5, -70], [1, -48]]],
                                        FilterMessageTypes=["PositionReport", "ShipStaticData"]))
                async for m in ws:
                    if hub.cfg["ais_key"] != key:
                        break
                    if m.type not in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                        break
                    d = json.loads(m.data)
                    if "error" in d:
                        raise RuntimeError("AISStream: " + str(d["error"]))
                    wait = 15
                    md, now = d.get("MetaData", {}), time.time()
                    id = "I" + str(md.get("MMSI"))
                    pr, sd = d["Message"].get("PositionReport"), d["Message"].get("ShipStaticData")
                    if pr:
                        hub.ships.put(id, pr["Longitude"], pr["Latitude"], now, name=(md.get("ShipName") or "").strip() or id[1:],
                                      sog=pr.get("Sog"), cog=pr.get("Cog"), src="AIS")
                    elif sd and id in hub.ships.v:
                        hub.ships.v[id].update(dest=(sd.get("Destination") or "").strip(), kind=sd.get("Type"))
                    src.ok(sum(1 for k in hub.ships.v if k[0] == "I"), now)
            raise ConnectionError("conexao encerrada")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            src.fail(e)
            await asyncio.sleep(wait)
            wait = min(wait * 2, 900)
