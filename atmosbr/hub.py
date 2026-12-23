"""Nucleo: agenda as coletas, funde os dados e avisa as telas abertas."""
import asyncio, io, json, logging, math, os, time, zlib
from collections import deque
import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, maximum_filter
from . import analysis, aprs, goes, motion, radar, rain, stations as S, traffic
from .config import Config, HOME
from .geo import ASSETS, FIELD, FLOW, FRAME, LON0, LON1, LAT0, LAT1, UF_MASK, bilinear, resize, uf_at
from .net import Net, Source

log = logging.getLogger("atmosbr.hub")
KEEP = 13                 # quadros (2 h)
SAT_LAG = 330             # a varredura chega ao Brasil ~5,5 min apos o inicio
SCALE = {"T": 100, "Td": 100, "P": 20, "u": 200, "v": 200, "RH": 100, "dp3": 500, "u850": 200, "v850": 200, "u250": 200, "v250": 200,
         "r1": 50, "r3": 50, "r6": 50, "r12": 50, "r24": 50}


def webp(a, q=88):
    b = io.BytesIO()
    Image.fromarray(a).save(b, "WEBP", quality=q, method=3)
    return b.getvalue()


class Packed:
    """Imagem u1 comprimida: 13 quadros de 4 MB viram poucos MB na memoria."""
    __slots__ = ("b", "shape")

    def __init__(self, a):
        self.shape, self.b = a.shape, zlib.compress(a, 1)

    def __call__(self):
        return np.frombuffer(zlib.decompress(self.b), "u1").reshape(self.shape)


class Hub:
    def __init__(self):
        self.cfg = Config()
        self.net = Net()
        self.st = S.Store(os.path.join(HOME, "estacoes.json"))
        self.st.load()
        self.bg = analysis.Background()
        self.acc = rain.Accumulator()
        self.inpe = radar.Inpe()
        self.planes, self.ships = traffic.Planes(), traffic.Ships()
        self.sat, self.rain = {}, {}
        self.cov = None
        self.cov_img = b""
        self.gain = .2
        self.fields, self.fields_bin = {}, b""
        self.winds = None
        self.ltg = deque(maxlen=150000)
        self.bad = {}
        self.alerts = []
        self.summary = {}
        self.ver = dict(stations=0, fields=0, alerts=0)
        self.clients = {}             # ws -> info
        self.last_client = time.time()
        self.paused = False
        self.cpu = asyncio.Lock()     # um calculo pesado por vez
        self.src = {k: Source(k, *a) for k, a in {
            "goes": ("GOES-19 banda 13", "Nuvens · satélite NOAA", 600),
            "glm": ("GOES-19 GLM", "Raios em tempo real", 20),
            "dmw": ("GOES-19 DMW", "Vento medido pelas nuvens", 3600),
            "rv": ("RainViewer", "Mosaico de radares", 600),
            "inpe": ("INPE · radares", "Refletividade bruta por radar", 300),
            "merge": ("INPE · MERGE", "Chuva horária oficial", 3600),
            "inmet": ("INMET (SYNOP/OMM)", "Estações automáticas", 900),
            "metar": ("METAR", "Estações de aeroportos", 60),
            "cemaden": ("CEMADEN", "Pluviômetros", 30),
            "rio": ("Alerta Rio", "Estações do Rio de Janeiro", 300),
            "cwop": ("CWOP", "Estações amadoras", 60),
            "aprs": ("APRS-IS", "Radioamadores e navios", 60),
            "sensor": ("Sensor.Community", "Estações amadoras", 120),
            "osem": ("openSenseMap", "Estações amadoras", 180),
            "ndbc": ("NDBC boias", "Boias oceânicas", 600),
            "vos": ("NDBC navios", "Navios observadores", 900),
            "ais": ("AISStream", "Navios AIS (chave grátis)", 60),
            "adsb": ("adsb.lol + adsb.fi", "Aeronaves ADS-B", 30),
            "model": ("Open-Meteo", "Campo de fundo", 10800),
            "alerts": ("INMET Avisos", "Avisos meteorológicos", 600)}.items()}
        self.cities = json.load(open(os.path.join(ASSETS, "..", "web", "data", "cities.json"), encoding="utf8"))
        self.tasks = []

    # ---------- telas ----------
    @property
    def watched(self):
        if any(not (self.paused and c["wp"]) for c in self.clients.values()):
            self.last_client = time.time()
        return time.time() - self.last_client < 90

    def send(self, msg):
        s = json.dumps(msg, separators=(",", ":"))
        for ws in list(self.clients):
            q = self.clients[ws]["q"]
            if q.qsize() < 50:
                q.put_nowait(s)

    def meta(self):
        return dict(k="meta", now=time.time(), domain=[LON0, LON1, LAT0, LAT1], field=[FIELD.w, FIELD.h], flow=[FLOW.w, FLOW.h],
                    sat=[[k, round(k + SAT_LAG)] for k in sorted(self.sat)], rain=[[k, v["ver"]] for k, v in sorted(self.rain.items())],
                    ver=self.ver, paused=self.paused, nets={k: dict(name=a, every=b, tol=c) for k, (a, b, c) in S.NETS.items()},
                    cov=bool(self.cov_img), sources=[s.dump() for s in self.src.values()], summary=self.summary,
                    traffic=dict(mb=round((self.net.bytes + goes.traffic[0]) / 1e6, 1), req=self.net.requests))

    def set_paused(self, on):
        """Papel de parede coberto por outro programa: a pagina para de desenhar e a coleta desacelera."""
        self.paused = on
        self.send(dict(k="pause", on=on))

    def bump(self, what=None):
        if what:
            self.ver[what] = int(time.time())
        self.send(self.meta())

    # ---------- execucao ----------
    async def start(self):
        await self.net.open()
        J = [self.l_sat(), self.l_radar(), self.l_glm(), self.l_analysis(), self.l_planes(), self.l_push(),
             self.every("inpe", 300, self.j_inpe), self.every("merge", 1500, self.j_merge), self.every("dmw", 1200, self.j_dmw),
             self.every("inmet", 300, self.j_inmet, 4), self.every("metar", 60, self.j_metar), self.l_cemaden(),
             self.every("rio", 300, lambda: S.alerta_rio(self.net, self.st, self.src["rio"])),
             self.every("sensor", 120, lambda: S.sensor_community(self.net, self.st, self.src["sensor"])),
             self.every("osem", 180, lambda: S.opensensemap(self.net, self.st, self.src["osem"])),
             self.every("ndbc", 600, lambda: S.buoys(self.net, self.st, self.src["ndbc"])),
             self.every("vos", 900, lambda: S.ships_vos(self.net, self.st, self.src["vos"])),
             self.every("model", 10800, self.j_model), self.every("alerts", 600, self.j_alerts),
             aprs.run(self, "cwop.aprs.net", self.src["cwop"], None), aprs.run(self, "rotate.aprs2.net", self.src["aprs"], self.ships),
             traffic.aisstream(self, self.src["ais"])]
        self.tasks = [asyncio.create_task(j) for j in J]

    async def stop(self):
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.st.write(self.st.dumps())
        await self.net.close()

    async def every(self, key, sec, job, delay=0):
        """Repete uma coleta; em erro, tenta de novo com recuo."""
        src = self.src[key]
        await asyncio.sleep(delay)
        n = 0
        while True:
            t = time.time()
            src.last_try = t
            try:
                r = await job()
                n = 0
                wait = r if isinstance(r, (int, float)) and r else sec
            except asyncio.CancelledError:
                raise
            except Exception as e:
                n += 1
                src.fail(e)
                log.info("%s: %r", key, e)
                wait = min(sec * 3, max(20, min(sec, 45) * 2 ** min(n - 1, 5)))
            await asyncio.sleep(max(1, wait - (time.time() - t)))

    # ---------- satelite ----------
    async def l_sat(self):
        src = self.src["goes"]
        pre = "OR_ABI-L2-CMIPF-M6C13"
        while True:
            try:
                ks = await asyncio.to_thread(goes.hours_back, "ABI-L2-CMIPF", 2 if not self.sat else 1, pre)
                todo = [(k, n) for k, n in ks if int(goes.key_time(k)) not in self.sat][-7 if not self.sat else -4:]
                for k, n in reversed(todo):
                    await self.add_sat(k, n)
                self.src["goes"].ok(len(self.sat), max(self.sat, default=0) + SAT_LAG)
            except Exception as e:
                src.fail(e)
                log.info("goes: %r", e)
            # o arquivo de :X0 fica pronto ~10 min depois; consulta so quando faz sentido
            nxt = max(self.sat, default=0) + 600 + 592
            await asyncio.sleep(min(600, max(20 if self.watched else 60, nxt - time.time())))

    async def add_sat(self, key, size):
        t = int(goes.key_time(key))
        bt = await asyncio.to_thread(goes.fetch_clouds, key, size)
        async with self.cpu:
            await asyncio.to_thread(self._sat, t, bt)
        self.bump()
        await self.redo_rain(t)

    def _sat(self, t, bt):
        e = goes.encode_bt(bt)
        self.sat[t] = dict(bt=Packed(e), img=webp(e), flow=None, raw=None)
        ts = sorted(self.sat)
        for old in ts[:-KEEP]:
            del self.sat[old]
        # fluxo do quadro anterior ate este (e deste ate o seguinte, se chegou fora de ordem)
        for a, b in zip(ts[:-1], ts[1:]):
            if t in (a, b) and b in self.sat and a in self.sat and b - a < 2000:
                u, v, w = motion.flow(self.bt(a), self.bt(b), b - a, self.winds)
                self.sat[b]["flow"] = np.stack([u, v, w]).astype("f2")
        n = min((k for k in self.sat if self.sat[k]["flow"] is not None), key=lambda k: abs(k - t), default=None)
        if n is not None and self.sat.get(t) and self.sat[t]["flow"] is None:
            self.sat[t]["flow"] = self.sat[n]["flow"]

    def bt(self, t):
        return goes.BT_MAX - self.sat[t]["bt"]().astype("f4") / 255 * (goes.BT_MAX - goes.BT_MIN)

    def nearest_bt(self, t, tol=1500):
        k = min(self.sat, key=lambda k: abs(k + SAT_LAG - t), default=None)
        return self.bt(k) if k is not None and abs(k + SAT_LAG - t) < tol else None

    # ---------- radar e chuva ----------
    async def l_radar(self):
        src = self.src["rv"]
        while not self.sat and time.time() - self.last_client < 40:   # espera o primeiro satelite
            await asyncio.sleep(1)
        while True:
            try:
                host, fr = await radar.rv_index(self.net)
                if self.cov is None:
                    self.cov = await radar.rv_coverage(self.net, host)
                    self.cov_img = await asyncio.to_thread(webp, (self.cov * 255).astype("u1"), 60)
                new = [f for f in fr if f[0] not in self.rain or self.rain[f[0]]["dbz"] is None]
                for t, p in reversed(new[-7 if not self.rain else -3:] if len(self.rain) < 7 else new[-4:]):
                    d = await radar.rv_frame(self.net, host, p)
                    self.inpe.merge(d, t)
                    await self.add_rain(t, d)
                src.ok(len(self.rain), max(t for t, _ in fr))
            except Exception as e:
                src.fail(e)
                log.info("radar: %r", e)
                await self.rain_fallback()
            last = max(self.rain, default=0)
            await asyncio.sleep(min(300, max(45, last + 600 + 330 - time.time())))

    async def rain_fallback(self):
        """RainViewer fora do ar: monta a chuva so com INPE + satelite."""
        if not self.sat:
            return
        t = int(max(self.sat) // 600 * 600 + 600)
        if t in self.rain or t > time.time():
            return
        d = np.full(FRAME.shape, -99, "f4")
        n = self.inpe.merge(d, t - 600)
        if self.cov is None:
            self.cov = maximum_filter(d, 5) > -50 if n else np.zeros(FRAME.shape, bool)
        await self.add_rain(t, d)
        self.rain[t]["dbz"] = None      # refaz quando o mosaico voltar

    async def add_rain(self, t, dbz):
        async with self.cpu:
            await asyncio.to_thread(self._rain, t, dbz)
        self.bump()

    async def redo_rain(self, t_sat):
        """Satelite novo: refaz os quadros de chuva mais proximos dele."""
        for t in [t for t in self.rain if abs(t_sat + SAT_LAG - t) < 700 and self.rain[t]["dbz"] is not None]:
            async with self.cpu:
                await asyncio.to_thread(self._rain, t, self.rain[t]["dbz"]().astype("f4") / 4)
            self.bump()

    def ltg_field(self, t, span=1200):
        L = list(self.ltg)
        if not L or L[0][0] > t - 300:          # ainda sem historico de raios para este horario
            return None
        p = np.array([x[1:3] for x in L if t - span < x[0] < t + 300]).reshape(-1, 2)
        return rain.lightning_field(p)

    def gauges(self, t):
        """Pluviometros com leitura da ultima hora, para conferir a estimativa do satelite."""
        now = time.time()
        if now - t > 3600:
            return None
        g = [(s["lon"], s["lat"], s["r1"]) for s in list(self.st.s.values()) if s.get("r1") is not None and now - s["vt"].get("r1", s["t"]) < 4000]
        return rain.gauge_field(np.array(g)) if len(g) > 50 else None

    def _rain(self, t, dbz):
        bt = self.nearest_bt(t)
        clear = resize(self.fields["T"], FRAME.shape) + 273.15 - 4 if self.fields else np.full(FRAME.shape, 294, "f4")
        c = rain.clean(dbz, bt, clear) if t not in self.rain or bt is not None else dbz
        lf = self.ltg_field(t)
        if bt is not None and self.cov is not None and self.cov.any():
            self.gain = rain.gain_from(c, self.cov, bt, self.gain, lf)
        f = rain.fuse(c, self.cov if self.cov is not None else np.zeros(FRAME.shape, bool), bt, self.gain, lf, self.gauges(t))
        e = np.clip(f * 4, 0, 255).astype("u1")
        self.rain[t] = dict(img=webp(e, 90), dbz=Packed(np.clip(np.maximum(dbz, 0) * 4, 0, 255).astype("u1")), f=Packed(e), ver=int(time.time() * 10) % 10 ** 7)
        self.acc.add_frame(t, f)
        for old in sorted(self.rain)[:-KEEP]:
            del self.rain[old]

    async def j_inpe(self):
        n, t = await self.inpe.update(self.net)
        self.src["inpe"].ok(n, t)

    async def j_merge(self):
        """Ultimas 24 h de chuva oficial; so baixa as horas que faltam."""
        d = json.loads(await self.net.get("https://data.inpe.br/bdc/stac/v1/collections/prec_merge_hourly-1/items", params={"limit": "26"}))
        import datetime as dt
        last = 0
        for f in d["features"]:
            # MERGE_AAAAMMDDHH = chuva acumulada na hora que termina em HH
            t = int(dt.datetime.fromisoformat(f["properties"]["datetime"].replace("Z", "+00:00")).timestamp())
            last = max(last, t)
            if t - 3600 not in self.acc.official and time.time() - t < 27 * 3600:
                b = await self.net.get(f["assets"]["merge_hourly"]["href"])
                self.acc.add_official(t - 3600, await asyncio.to_thread(rain.merge_to_field, b))
        self.src["merge"].ok(len(self.acc.official), last)

    async def j_dmw(self):
        ks = await asyncio.to_thread(goes.hours_back, "ABI-L2-DMWF", 2)
        ks = [k for k, _ in ks if "C14_" in k or "C02_" in k or "C07_" in k]
        if ks:
            last = max(goes.key_time(k) for k in ks)
            if last != self.src["dmw"].data_time:
                w = [await asyncio.to_thread(goes.fetch_cloud_winds, k) for k in ks if goes.key_time(k) == last]
                self.winds = np.concatenate(w)
            self.src["dmw"].ok(len(self.winds), last)

    # ---------- raios ----------
    async def l_glm(self):
        src, last = self.src["glm"], None
        while True:
            t0 = time.time()
            try:
                if last is None or t0 - goes.key_time(last) > 700:
                    ks = await asyncio.to_thread(goes.hours_back, "GLM-L2-LCFA", 1)
                    ks = [k for k, _ in ks if goes.key_time(k) > t0 - 660]
                else:
                    p = [f"GLM-L2-LCFA/{time.strftime('%Y/%j/%H', time.gmtime(x))}/" for x in {t0 - 90, t0}]
                    ks = []
                    for q in sorted(p):
                        ks += [k for k, _ in await asyncio.to_thread(goes.listing, q, last) if k > last]
                    ks = sorted(set(ks))
                if ks:
                    sem = asyncio.Semaphore(4)

                    async def one(k):
                        async with sem:
                            return await asyncio.to_thread(goes.fetch_lightning, k)
                    r = np.concatenate(await asyncio.gather(*[one(k) for k in ks]))
                    last = ks[-1]
                    pts = [[round(float(a), 1), round(float(b), 3), round(float(c), 3), round(float(d))] for a, b, c, d in r[r[:, 0].argsort()]]
                    self.ltg.extend(pts)
                    cut = time.time() - 9000
                    while self.ltg and self.ltg[0][0] < cut:
                        self.ltg.popleft()
                    self.send(dict(k="ltg", p=pts))
                    src.ok(sum(1 for x in self.ltg if x[0] > time.time() - 300), goes.key_time(last) + 20)
                else:
                    src.ok()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                src.fail(e)
                log.info("glm: %r", e)
            await asyncio.sleep(max(4, (12 if self.watched else 180) - (time.time() - t0)))

    # ---------- estacoes ----------
    async def j_inmet(self):
        """Dado horario: busca 25 h na primeira vez e insiste apos a virada da hora ate a rede publicar."""
        first = self.src["inmet"].last_ok == 0
        n, last = await S.inmet(self.net, self.st, self.src["inmet"], 25 if first else 1)
        age = time.time() - last
        return 600 if age > 4200 else 240 if age > 3700 else max(120, 3700 - age)

    async def j_metar(self):
        await S.metar(self.net, self.st, self.src["metar"], 4 if self.src["metar"].last_ok == 0 else 1)

    async def l_cemaden(self):
        c, src = S.Cemaden(), self.src["cemaden"]
        n = 0
        while True:
            try:
                if n % 60 == 0 or not c.pos:
                    await c.coords(self.net)
                await c.step(self.net, self.st, src)
                n += 1
            except asyncio.CancelledError:
                raise
            except Exception as e:
                src.fail(e)
                log.info("cemaden: %r", e)
                await asyncio.sleep(20)
            await asyncio.sleep(1 if n < 27 else 14)

    async def j_model(self):
        await self.bg.fetch(self.net)
        self.src["model"].ok(self.bg.t is not None and analysis.NLON.size * analysis.NLAT.size, time.time())

    async def j_alerts(self):
        d = json.loads(await self.net.get("https://apiprevmet3.inmet.gov.br/avisos/ativos"))
        out = []
        for grp in ("hoje", "futuro"):
            for a in d.get(grp) or []:
                try:
                    g = json.loads(a["poligono"]) if isinstance(a["poligono"], str) else a["poligono"]
                    out.append(dict(id=a["id"], when=grp, title=a.get("descricao") or a.get("aviso_condicao") or "Aviso",
                                    sev=a.get("severidade") or a.get("aviso_severidade") or "", color=a.get("aviso_cor") or a.get("cor") or "#f5c542",
                                    start=f"{(a.get('data_inicio') or '')[:10]} {a.get('hora_inicio') or ''}",
                                    end=f"{(a.get('data_fim') or '')[:10]} {a.get('hora_fim') or ''}", risks=a.get("riscos") or [], geom=g))
                except (KeyError, ValueError, TypeError):
                    continue
        self.alerts = out
        self.src["alerts"].ok(len(out), time.time())
        self.bump("alerts")

    # ---------- analise ----------
    async def l_analysis(self):
        await asyncio.sleep(6)
        n = 0
        while True:
            t0 = time.time()
            try:
                self.st.pressure()
                async with self.cpu:
                    f, bad = await asyncio.to_thread(analysis.run, self.st, self.bg, self.acc, self.winds)
                    self.fields, self.bad = f, bad
                    self.fields_bin = await asyncio.to_thread(self._pack, f)
                    self.summary = await asyncio.to_thread(self._summary)
                self.ver["stations"] = int(t0)
                self.bump("fields")
                n += 1
                if n % 10 == 3:
                    self.st.prune()
                    await asyncio.to_thread(self.st.write, self.st.dumps())
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("analise")
            # nos primeiros minutos refaz mais rapido, conforme os dados chegam
            await asyncio.sleep(max(3, (12 if n < 6 else 60 if self.watched else 300) - (time.time() - t0)))

    @staticmethod
    def _pack(f):
        head = {"w": FIELD.w, "h": FIELD.h, "t": time.time(), "f": [[k, SCALE[k]] for k in f]}
        h = json.dumps(head).encode()
        h += b" " * (-(len(h) + 4) % 4)
        return len(h).to_bytes(4, "little") + h + b"".join(np.clip(np.rint(v * SCALE[k]), -32767, 32767).astype("<i2").tobytes() for k, v in f.items())

    def _near(self, lon, lat):
        c = math.cos(math.radians(lat))
        b = min(self.cities, key=lambda q: ((q[1] - lon) * c) ** 2 + (q[2] - lat) ** 2)
        d = math.hypot((b[1] - lon) * c, b[2] - lat) * 111.2
        return b[0], round(d)

    def _summary(self):
        now = time.time()
        br = [s for s in list(self.st.s.values()) if s["uf"] and not (s["net"] == "metar" and s["id"][1:3] not in ("SB", "SD", "SI", "SN", "SS", "SW")) and now - s["t"] < 5400 and s["id"] not in self.bad]

        def top(k, rev, nets=None, val=None, mn=None):
            v = [(val(s) if val else s.get(k), s) for s in br if (not nets or s["net"] in nets) and
                 (s.get(k) is not None) and now - s.get("vt", {}).get(k, s["t"]) < 5400]
            v = [x for x in v if x[0] is not None and (mn is None or abs(x[0]) >= mn)]
            v.sort(key=lambda x: x[0], reverse=rev)
            return [dict(id=s["id"], name=s["name"], v=round(x, 1), lon=s["lon"], lat=s["lat"]) for x, s in v[:3]]
        N = ("inmet", "metar")
        o = dict(hot=top("T", True, N), cold=top("T", False, N), wind=top("ws", True, N, lambda s: s["ws"] * 3.6),
                 rain1=top("r1", True, ("inmet", "cemaden", "rio"), mn=.2), rain24=top("r24", True, ("inmet", "cemaden", "rio"), mn=.2),
                 fall=top("dp3", False, N, mn=1.5))
        o["counts"] = {k: sum(1 for s in list(self.st.s.values()) if s["net"] == k) for k in S.NETS}
        t5 = [x for x in self.ltg if x[0] > now - 420]
        o["ltg5"] = len(t5)
        o["ltgbr"] = sum(1 for x in t5 if uf_at(x[1], x[2]))
        o["storms"], o["rainpct"], o["cloudpct"] = [], None, None
        if self.rain:
            t = max(self.rain)
            q = (FRAME.h // 4, FRAME.w // 4)
            r = resize(self.rain[t]["f"]().astype("f4") / 4, q)
            br_m = resize((UF_MASK > 0).astype("f4"), q) > .5
            o["rainpct"] = round(float((r[br_m] > 12).mean() * 100), 1)
            if self.sat and self.fields:
                b = resize(self.bt(max(self.sat)), q)
                o["cloudpct"] = round(float(((resize(self.fields["T"], q) + 273.15 - b)[br_m] > 14).mean() * 100))
            lt = np.zeros(q, "f4")
            if t5:
                a = np.array([x[1:3] for x in t5])
                cx, cy = FRAME.px(a[:, 0], a[:, 1])
                np.add.at(lt, (np.clip(cy / 4, 0, q[0] - 1).astype(int), np.clip(cx / 4, 0, q[1] - 1).astype(int)), 1)
            sc = gaussian_filter(rain.dbz_to_mm(r), 5) * br_m
            sc = sc * (1 + 40 * gaussian_filter(lt, 6))
            fl = self.sat[max(self.sat)]["flow"] if self.sat else None
            for _ in range(6):
                j = int(sc.argmax())
                y, x = divmod(j, q[1])
                if sc[y, x] < .6:
                    break
                lon, lat = float(np.interp((x + .5) * 4, np.arange(FRAME.w), FRAME.lon)), float(FRAME.lat[min(FRAME.h - 1, y * 4 + 2)])
                nm, d = self._near(lon, lat)
                box = np.s_[max(0, y - 12):y + 13, max(0, x - 12):x + 13]
                s = dict(lon=round(lon, 2), lat=round(lat, 2), near=nm, uf=uf_at(lon, lat), km=d, dbz=round(float(r[box].max())), ltg=int(lt[box].sum()))
                if fl is not None:
                    fy, fx = int(y * 4 / FRAME.h * FLOW.h), int(x * 4 / FRAME.w * FLOW.w)
                    k = FLOW.km_per_px()[fy] * 3600
                    u, v = float(fl[0, fy, fx]) * k, -float(fl[1, fy, fx]) * k
                    s["kmh"], s["to"] = round(math.hypot(u, v)), round(math.degrees(math.atan2(u, v)) % 360)
                o["storms"].append(s)
                sc[max(0, y - 34):y + 35, max(0, x - 34):x + 35] = 0
        return o

    def point(self, lon, lat):
        """Situacao em um ponto qualquer do mapa."""
        o = {k: round(float(bilinear(FIELD, f, np.array([lon]), np.array([lat]))[0]), 1) for k, f in self.fields.items()}
        o["near"], o["km"] = self._near(lon, lat)
        o["uf"] = uf_at(lon, lat)
        cx, cy = FRAME.px(lon, lat)
        x, y = int(np.clip(round(float(cx)), 0, FRAME.w - 1)), int(np.clip(round(float(cy)), 0, FRAME.h - 1))
        if self.sat:
            t = max(self.sat)
            o["top"] = round(float(goes.BT_MAX - self.sat[t]["bt"]()[y, x] / 255 * (goes.BT_MAX - goes.BT_MIN) - 273.15), 1)
            f = self.sat[t]["flow"]
            if f is not None:
                a, b = int(y / FRAME.h * FLOW.h), int(x / FRAME.w * FLOW.w)
                k = FLOW.km_per_px()[a] * 3600
                u, v = float(f[0, a, b]) * k, -float(f[1, a, b]) * k
                o["ckmh"], o["cto"] = round(math.hypot(u, v)), round(math.degrees(math.atan2(u, v)) % 360)
        if self.rain:
            d = self.rain[max(self.rain)]["f"]()[max(0, y - 1):y + 2, max(0, x - 1):x + 2].max() / 4
            o["dbz"], o["mmh"] = round(float(d)), round(float(rain.dbz_to_mm(np.array(float(d)))), 1)
            o["radar"] = bool(self.cov is not None and self.cov[y, x])
        c = math.cos(math.radians(lat))
        L = [(math.hypot((x[1] - lon) * c, x[2] - lat) * 111.2, x[0]) for x in list(self.ltg) if x[0] > time.time() - 900]
        o["ltg50"] = sum(1 for q in L if q[0] < 50)
        o["ltgkm"] = round(min(L)[0]) if L else None
        return o

    def stations_json(self):
        now = time.time()
        r1 = lambda x, n=1: None if x is None else round(x, n)
        K = ["id", "net", "name", "lon", "lat", "t", "seen", "T", "RH", "P", "ws", "wd", "gust", "r1", "r3", "r6", "r12", "r24", "dp", "dpm", "dp3", "bad"]
        rows = []
        for s in self.st.s.values():
            vt = s.get("vt", {})
            g = lambda k, n=1: r1(s.get(k), n) if s["t"] - vt.get(k, s["t"]) < 5400 else None
            rows.append([s["id"], s["net"], s["name"], s["lon"], s["lat"], round(s["t"]), round(s["seen"]), g("T"), g("RH", 0), g("P"), g("ws"), g("wd", 0),
                         g("gust"), g("r1"), g("r3"), g("r6"), g("r12"), g("r24"), s.get("dp"), s.get("dpm"), s.get("dp3"), 1 if s["id"] in self.bad else 0])
        return dict(k=K, now=now, rows=rows)

    # ---------- trafego e envio ----------
    async def l_planes(self):
        src = self.src["adsb"]
        while True:
            try:
                if self.watched:
                    await self.planes.step(self.net, src)
                self.ships.prune()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                src.fail(e)
                await asyncio.sleep(10)
            await asyncio.sleep(1.5)

    async def l_push(self):
        n = 0
        while True:
            await asyncio.sleep(5)
            if any(not (self.paused and c["wp"]) for c in self.clients.values()):
                self.send(self.traffic_msg())
                if n % 3 == 0:
                    self.send(self.meta())
                n += 1

    def traffic_msg(self):
        return dict(k="traf", now=time.time(), ac=list(self.planes.ac.values()), sh=list(self.ships.v.values()))
