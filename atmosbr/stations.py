"""Estacoes meteorologicas: INMET (via SYNOP/OMM), aeroportos (METAR), CEMADEN,
Alerta Rio, estacoes amadoras (CWOP/APRS, Sensor.Community, openSenseMap), boias e navios."""
import asyncio, csv, datetime as dt, io, json, logging, math, os, re, time
import xml.etree.ElementTree as ET
from .geo import ASSETS, LON0, LON1, LAT0, LAT1, uf_at
from .net import Source

log = logging.getLogger("atmosbr.stations")
UTC = dt.timezone.utc

# rede: (nome, cadencia esperada em s, tolerancia de transmissao em s)
NETS = {
    "inmet": ("INMET", 3600, 3600), "metar": ("Aeroporto", 3600, 900), "cemaden": ("CEMADEN", 3600, 1500),
    "amador": ("Amadora", 600, 900), "boia": ("Boia", 3600, 5400), "navio": ("Navio (VOS)", 21600, 7200),
    "rio": ("Alerta Rio", 900, 1200),
}


def rh_from(t, td):
    if t is None or td is None:
        return None
    e = lambda x: math.exp(17.625 * x / (243.04 + x))
    return max(1, min(100, 100 * e(td) / e(t)))


def td_from(t, rh):
    if t is None or not rh or rh <= 0:
        return None
    g = math.log(rh / 100) + 17.625 * t / (243.04 + t)
    return 243.04 * g / (17.625 - g)


def mslp(p, z, t):
    """Reduz pressao da estacao ao nivel do mar."""
    tk = (t if t is not None else 20) + 273.15
    return p * (1 - .0065 * z / (tk + .0065 * z)) ** -5.257


def inside(lon, lat):
    return LON0 < lon < LON1 and LAT0 < lat < LAT1


LIM = dict(T=(-15, 48), Td=(-30, 33), RH=(1, 100), P=(950, 1050), ws=(0, 60), gust=(0, 80), r1=(0, 150))


class Store:
    def __init__(self, path=None):
        self.s = {}
        self.path = path
        self.dirty = 0

    def put(self, id, net, name, lat, lon, t, elev=None, **v):
        """Registra uma leitura; guarda historico para queda de pressao."""
        now = time.time()
        if not inside(lon, lat) or t > now + 900:
            return
        t = min(t, now)
        for k, (a, b) in LIM.items():
            if v.get(k) is not None and not a <= v[k] <= b:
                v[k] = None
        s = self.s.get(id)
        if s is None:
            s = self.s[id] = dict(id=id, net=net, name=name, lat=round(lat, 4), lon=round(lon, 4), elev=elev,
                                  uf=uf_at(lon, lat), t=0, seen=now, hist=[])
        s.update(lat=round(lat, 4), lon=round(lon, 4))
        s["checked"] = now
        if t < s["t"]:
            self._hist(s, t, v)
            return
        if t > s["t"]:
            s["seen"] = now
            self.dirty += 1
        s["t"] = t
        for k, x in v.items():
            if x is not None:
                s[k] = x
                s.setdefault("vt", {})[k] = t
        self._hist(s, t, v)

    @staticmethod
    def _hist(s, t, v):
        if v.get("P") is None:
            return
        h = s["hist"]
        t = int(t)
        if any(abs(x[0] - t) < 30 for x in h):
            return
        if h and 0 < t - h[-1][0] < 240:      # nao guarda mais de uma leitura a cada 4 min
            return
        h.append([t, round(v["P"], 1), None if v.get("T") is None else round(v["T"], 1)])
        h.sort()
        cut = h[-1][0] - 26 * 3600
        s["hist"] = [x for x in h if x[0] > cut]

    def pressure(self):
        """dp = variacao desde a leitura anterior; dp3 = variacao em 3 h."""
        for s in list(self.s.values()):
            h = s["hist"]
            s["dp"] = s["dpm"] = s["dp3"] = None
            if len(h) < 2 or time.time() - h[-1][0] > 3 * 3600:
                continue
            t, p = h[-1][:2]
            # leitura anterior: a mais recente com ao menos 10 min de diferenca
            for q in reversed(h[:-1]):
                if t - q[0] >= 600:
                    s["dp"], s["dpm"] = round(p - q[1], 1), round((t - q[0]) / 60)
                    break
            c = min(h, key=lambda q: abs(t - q[0] - 10800))
            if 7200 <= t - c[0] <= 14400:
                s["dp3"] = round((p - c[1]) * 10800 / (t - c[0]), 1)

    def prune(self):
        now = time.time()
        keep = {"cemaden": 7 * 86400, "amador": 86400, "navio": 8 * 3600}
        self.s = {k: s for k, s in self.s.items() if now - s["t"] < keep.get(s["net"], 2 * 86400)}

    def get(self, s, k, maxage=5400):
        """Valor recente de uma variavel."""
        x = s.get(k)
        return x if x is not None and time.time() - s.get("vt", {}).get(k, 0) < maxage else None

    def dumps(self):
        """Rapido e atomico em relacao as coletas (roda no laco principal)."""
        return json.dumps(self.s)

    def write(self, txt):
        if self.path:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf8") as f:
                f.write(txt)
            os.replace(tmp, self.path)

    def load(self):
        try:
            with open(self.path, encoding="utf8") as f:
                self.s = json.load(f)
            self.prune()
        except (OSError, ValueError, TypeError):
            self.s = {}


# ---------- SYNOP / INMET ----------
WMO = json.load(open(os.path.join(ASSETS, "wmo_br.json"), encoding="utf8"))


def parse_synop(txt):
    """Decodifica FM-12 SYNOP. Devolve dict com T, Td, P, ws, wd, r1, r24."""
    g = txt.replace("=", "").split()
    if len(g) < 4 or g[0] != "AAXX":
        return None
    iw = g[1][-1]
    v, sec, i = {}, 1, 5
    n = lambda x: float(x) if x.isdigit() else None
    w = g[4] if len(g) > 4 else ""
    if len(w) == 5 and w[1:].isdigit():
        dd, ff = int(w[1:3]), int(w[3:5])
        if dd <= 36 and ff < 99:
            v["wd"], v["ws"] = dd * 10.0, ff * (.5144 if iw in "34" else 1.0)
    P0 = None
    while i < len(g):
        x = g[i]
        i += 1
        if x in ("333", "222", "444", "555"):
            sec = int(x[0]); continue
        if len(x) != 5:
            continue
        k, r = x[0], x[1:]
        if sec == 1:
            if k == "1" and r.isdigit():
                v["T"] = (-1 if r[0] == "1" else 1) * int(r[1:]) / 10
            elif k == "2" and r.isdigit() and r[0] != "9":
                v["Td"] = (-1 if r[0] == "1" else 1) * int(r[1:]) / 10
            elif k == "2" and r[0] == "9" and r.isdigit():
                v["RH"] = float(r[1:])
            elif k == "3" and r.isdigit():
                P0 = int(r) / 10 + (1000 if int(r) < 5000 else 0)
            elif k == "4" and r.isdigit() and r[0] in "09":
                v["P"] = int(r) / 10 + (1000 if r[0] == "0" else 0)
        if k == "6" and r[:3].isdigit():
            q = int(r[:3])
            mm = (q - 990) / 10 if q >= 990 else float(q)
            tr = r[3]
            key = {"5": "r1", "1": "r6", "2": "r12", "4": "r24", "7": "r3"}.get(tr)
            if key:
                v[key] = mm
        if sec == 3 and k == "7" and r.isdigit():
            v["r24"] = int(r) / 10
    v["P0"] = P0
    if v.get("RH") is None:
        v["RH"] = rh_from(v.get("T"), v.get("Td"))
    return v


async def inmet(net, st, src, hours=1):
    now = dt.datetime.now(UTC)
    a = now - dt.timedelta(hours=hours)
    b = await net.get("https://www.ogimet.com/cgi-bin/getsynop", timeout=90, params=dict(
        begin=f"{a:%Y%m%d%H}00", end=f"{now:%Y%m%d%H}59", state="Bra"))
    n, last = set(), 0
    rows = []
    for l in b.decode("latin1").splitlines():
        p = l.split(",", 6)
        if len(p) == 7 and p[0] in WMO:
            rows.append((dt.datetime(*map(int, p[1:6]), tzinfo=UTC).timestamp(), p[0], p[6]))
    if not rows and b"Status" in b[:300]:
        raise RuntimeError("OGIMET pediu para aguardar")
    rows.sort()
    rain = {}
    for t, k, txt in rows:
        v = parse_synop(txt)
        if not v:
            continue
        m = WMO[k]
        P0 = v.pop("P0")
        if v.get("P") is None and P0 and m[3] < 800:
            v["P"] = mslp(P0, m[3], v.get("T"))
        name = m[0] + (f"/{m[4]}" if m[4] else "")
        if v.get("r1") is not None:
            rain.setdefault(k, {})[t] = v["r1"]
        st.put("I" + k, "inmet", name, m[1], m[2], t, elev=m[3], code=m[5] or k, **v)
        n.add(k)
        last = max(last, t)
    for k, r in rain.items():           # acumulados a partir das horas recebidas
        s = st.s.get("I" + k)
        if s:
            h = s.setdefault("rh", {})
            h.update({str(int(t)): x for t, x in r.items()})
            t1 = s["t"]
            s["rh"] = h = {q: x for q, x in h.items() if int(q) > t1 - 25 * 3600}
            for d in (3, 6, 12, 24):
                q = [x for q, x in h.items() if int(q) > t1 - d * 3600]
                if len(q) >= d * .8 or (len(q) >= 3 and sum(q) > 0):
                    s[f"r{d}"] = round(sum(q), 1)
                    s.setdefault("vt", {})[f"r{d}"] = t1
    src.ok(sum(1 for s in st.s.values() if s["net"] == "inmet"), last or None)
    return len(n), last


# ---------- METAR ----------
async def metar(net, st, src, hours=1):
    b = await net.get("https://aviationweather.gov/api/data/metar", params=dict(
        bbox=f"{LAT0},{LON0},{LAT1},{LON1}", format="json", hours=str(hours)))
    d = json.loads(b) if b else []
    last = 0
    for m in sorted(d, key=lambda m: m.get("obsTime") or 0):
        if m.get("lat") is None or not m.get("obsTime"):
            continue
        t, td, kt = m.get("temp"), m.get("dewp"), .5144
        wd = m.get("wdir")
        cl = m.get("clouds") or []
        ws = m.get("wspd")
        nm = (m.get("name") or m["icaoId"]).split(",")[0]
        st.put("M" + m["icaoId"], "metar", nm, m["lat"], m["lon"], m["obsTime"], elev=m.get("elev"), code=m["icaoId"],
               T=t, Td=td, RH=rh_from(t, td), P=float(m["altim"]) if m.get("altim") else None,
               ws=ws * kt if ws is not None else None, wd=float(wd) if isinstance(wd, (int, float)) else None,
               gust=m["wgst"] * kt if m.get("wgst") else None, wx=m.get("wxString") or "",
               sky=m.get("cover") or "", base=min([c["base"] for c in cl if c.get("base")], default=None),
               vis=m.get("visib"), raw=m.get("rawOb"))
        last = max(last, m["obsTime"])
    src.ok(sum(1 for s in st.s.values() if s["net"] == "metar"), last or None)


# ---------- CEMADEN ----------
class Cemaden:
    UFS = "SP RJ MG ES BA PE AL SE PB RN CE PI MA PA AP AM RR AC RO TO GO DF MT MS PR SC RS".split()
    W = {"SP": 2, "RJ": 2, "MG": 2, "SC": 2, "PE": 2, "BA": 2, "RS": 2, "PR": 2, "ES": 2}

    def __init__(self):
        self.pos = {}
        self.i = 0
        self.order = []
        for r in range(2):
            self.order += [u for u in self.UFS if r == 0 or self.W.get(u)]

    async def coords(self, net):
        b = await net.get("https://resources.cemaden.gov.br/dados/311_24.json", cond=True)
        if b:
            s = b.decode("utf8", "replace")
            d = json.loads(s[s.index("(") + 1:s.rindex(")")])
            for e in d[0]["estacao"]:
                self.pos[e["idestacao"]] = (e["latitude"], e["longitude"])

    async def step(self, net, st, src):
        """Um estado por vez, em rodizio."""
        uf = self.order[self.i % len(self.order)]
        self.i += 1
        b = await net.get("https://resources.cemaden.gov.br/graficos/interativo/getJson2.php", params={"uf": uf})
        f = lambda x: float(x) if isinstance(x, (int, float)) or re.fullmatch(r"-?[\d.]+", str(x)) else None
        last = 0
        for e in json.loads(b.decode("utf8", "replace")):
            p, d = self.pos.get(e["idestacao"]), e.get("datahoraUltimovalor")
            if not p or not d or e.get("tipoestacao") not in (1, 3, 5, 10):
                continue
            t = dt.datetime.strptime(d, "%d/%m/%y %H:%M").replace(tzinfo=UTC).timestamp()
            # sem acumulado publicado = nao choveu na janela
            fresh = time.time() - t < 7200
            a = {k: (f(e.get(j)) if f(e.get(j)) is not None else (0.0 if fresh else None)) for k, j in
                 dict(r1="acc1hr", r3="acc3hr", r6="acc6hr", r12="acc12hr", r24="acc24hr", r48="acc48hr", r72="acc72hr").items()}
            st.put(f"C{e['idestacao']}", "cemaden", f"{e['nomeestacao'].strip()} · {e['cidade'].title()}/{uf}", p[0], p[1], t,
                   code=str(e["idestacao"]), **a)
            last = max(last, min(t, time.time()))
        src.ok(sum(1 for s in st.s.values() if s["net"] == "cemaden"), max(last, src.data_time))


async def alerta_rio(net, st, src):
    b = await net.get("http://alertario.rio.rj.gov.br/upload/xml/Chuvas.xml")
    if b"<estacao" not in b:
        raise RuntimeError("Alerta Rio recusou o pedido (resposta inválida)")
    last = 0
    f = lambda x: float(x) if x not in (None, "", "None", "ND", "-") else None
    for e in ET.fromstring(b.lstrip()).iter("estacao"):
        l, c, m = e.find("localizacao"), e.find("chuvas"), e.find("met")
        if l is None or c is None or not c.get("hora"):
            continue
        t = dt.datetime.fromisoformat(c.get("hora"))
        t = t.replace(tzinfo=dt.timezone(dt.timedelta(hours=-3))) if t.tzinfo is None else t
        m = m if m is not None else {}
        T, RH = f(m.get("temperatura")), f(m.get("umidade"))
        ws = f(m.get("velvento"))
        st.put("R" + e.get("id"), "rio", f"{e.get('nome')} · Rio de Janeiro/RJ", float(l.get("latitude")), float(l.get("longitude")),
               t.timestamp(), code=e.get("id"), r1=f(c.get("h01")), r24=f(c.get("h24")), T=T, RH=RH, Td=td_from(T, RH),
               P=f(m.get("pressao")), ws=ws / 3.6 if ws is not None else None, wd=f(m.get("dirvento")))
        last = max(last, t.timestamp())
    src.ok(sum(1 for s in st.s.values() if s["net"] == "rio"), last)


# ---------- amadoras ----------
async def sensor_community(net, st, src):
    b = await net.get("https://data.sensor.community/airrohr/v1/filter/country=BR")
    g = {}
    for x in json.loads(b):
        l = x["location"]
        if l.get("indoor"):
            continue
        t = dt.datetime.strptime(x["timestamp"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC).timestamp()
        e = g.setdefault(l["id"], dict(lat=float(l["latitude"]), lon=float(l["longitude"]), z=float(l.get("altitude") or 0), t=0))
        e["t"] = max(e["t"], t)
        for q in x["sensordatavalues"]:
            try:
                e[q["value_type"]] = float(q["value"])
            except ValueError:
                pass
    for i, e in g.items():
        T, RH = e.get("temperature"), e.get("humidity")
        P = e.get("pressure_at_sealevel")
        P = P / 100 if P else mslp(e["pressure"] / 100, e["z"], T) if e.get("pressure") else None
        if T is None and P is None and RH is None:
            continue
        st.put(f"S{i}", "amador", f"Sensor.Community {i}", e["lat"], e["lon"], e["t"], elev=e["z"], code=str(i),
               T=T, RH=RH, Td=td_from(T, RH), P=P)
    src.ok(sum(1 for k, s in st.s.items() if k[0] == "S"), max((e["t"] for e in g.values()), default=0))


async def opensensemap(net, st, src):
    b = await net.get("https://api.opensensemap.org/boxes", params=dict(bbox=f"{LON0},{LAT0},{LON1},{LAT1}", full="true"))
    n, last = 0, 0
    for x in json.loads(b):
        if x.get("exposure") == "indoor":
            continue
        try:
            c = x.get("currentLocation", {}).get("coordinates") or x["loc"][0]["geometry"]["coordinates"]
            v, t = {}, 0
            for s in x["sensors"]:
                m = s.get("lastMeasurement")
                if not isinstance(m, dict) or not m.get("value"):
                    continue
                ts = dt.datetime.fromisoformat(m["createdAt"].replace("Z", "+00:00")).timestamp()
                if time.time() - ts > 86400:
                    continue
                nm, un, q = s["title"].lower(), (s.get("unit") or "").lower(), float(m["value"])
                if "temp" in nm and "c" in un:
                    v.setdefault("T", q)
                elif "umid" in nm or "humid" in nm or "feucht" in nm:
                    v.setdefault("RH", q)
                elif "press" in nm or "druck" in nm:
                    v["P0"] = q / 100 if q > 2000 else q
                else:
                    continue
                t = max(t, ts)
            if not t:
                continue
            z = c[2] if len(c) > 2 else None
            p0 = v.pop("P0", None)
            if p0 and z is not None:
                v["P"] = mslp(p0, z, v.get("T"))
            st.put("O" + x["_id"], "amador", x["name"], c[1], c[0], t, elev=z, code="openSenseMap", Td=td_from(v.get("T"), v.get("RH")), **v)
            n, last = n + 1, max(last, t)
        except (KeyError, ValueError, IndexError, TypeError):
            continue
    src.ok(n, last or None)


# ---------- boias e navios ----------
def _mm(x):
    return None if x in ("MM", "") else float(x)


async def buoys(net, st, src):
    b = await net.get("https://www.ndbc.noaa.gov/data/latest_obs/latest_obs.txt", cond=True)
    if b is None:
        return src.ok()
    n, last = 0, 0
    for l in b.decode("latin1").splitlines()[2:]:
        p = l.split()
        try:
            la, lo = float(p[1]), float(p[2])
            if not inside(lo, la):
                continue
            t = dt.datetime(*map(int, p[3:8]), tzinfo=UTC).timestamp()
            T, Td = _mm(p[17]), _mm(p[19])
            st.put("B" + p[0], "boia", f"Boia {p[0]}", la, lo, t, elev=0, code=p[0], wd=_mm(p[8]), ws=_mm(p[9]), gust=_mm(p[10]),
                   hs=_mm(p[11]), P=_mm(p[15]), T=T, sst=_mm(p[18]), Td=Td, RH=rh_from(T, Td))
            n, last = n + 1, max(last, t)
        except (ValueError, IndexError):
            continue
    src.ok(n, last)


async def ships_vos(net, st, src):
    """Navios de observacao voluntaria: posicao e tempo a bordo, uma mensagem por hora ou menos."""
    b = await net.get("https://www.ndbc.noaa.gov/data/realtime2/ship_obs.txt", cond=True)
    if b is None:
        return src.ok()
    now, n, last = time.time(), 0, 0
    for l in b.decode("latin1").splitlines()[2:]:
        p = l.split()
        try:
            la, lo = float(p[5]), float(p[6])
            if not inside(lo, la):
                continue
            t = dt.datetime(*map(int, p[1:5]), tzinfo=UTC).timestamp()
            if now - t > 7 * 3600:
                continue
            T, Td = _mm(p[14]), _mm(p[16])
            # identificadores sao mascarados (SHIP): o ponto e unico por hora/posicao
            st.put(f"V{int(t)}_{la:.1f}_{lo:.1f}", "navio", "Navio observador" if p[0] == "SHIP" else p[0], la, lo, t, elev=0,
                   code=p[0], wd=_mm(p[7]), ws=_mm(p[8]), hs=_mm(p[10]), P=_mm(p[13]), T=T, sst=_mm(p[15]), Td=Td, RH=rh_from(T, Td))
            n, last = n + 1, max(last, t)
        except (ValueError, IndexError):
            continue
    src.ok(n, last)
