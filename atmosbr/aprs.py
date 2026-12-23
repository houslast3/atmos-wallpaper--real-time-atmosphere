"""APRS-IS (somente leitura): fluxo continuo das estacoes amadoras CWOP e de navios com AIS retransmitido."""
import asyncio, logging, re, time
from .geo import LON0, LON1, LAT0, LAT1

log = logging.getLogger("atmosbr.aprs")
POS = re.compile(r"(\d\d)([\d ]\d\.[\d ]{2})([NS])(.)(\d{3})([\d ]\d\.[\d ]{2})([EW])(.)(.*)", re.S)


def b91(s):
    n = 0
    for c in s:
        n = n * 91 + ord(c) - 33
    return n


def parse(line):
    """-> dict(call, lat, lon, sym, body, ship) ou None"""
    if ">" not in line or ":" not in line or line[0] == "#":
        return None
    head, info = line.split(":", 1)
    call = head.split(">", 1)[0]
    if not info:
        return None
    k = info[0]
    if k in "!=":
        body = info[1:]
    elif k in "/@":
        body = info[8:]
    elif k == ";" and len(info) > 18:
        call, body = info[1:10].strip(), info[18:]
    else:
        return None
    m = POS.match(body)
    if m:
        la = int(m[1]) + float(m[2].replace(" ", "0")) / 60
        lo = int(m[5]) + float(m[6].replace(" ", "0")) / 60
        return dict(call=call, lat=-la if m[3] == "S" else la, lon=-lo if m[7] == "W" else lo, sym=m[4] + m[8], body=m[9], comp=None)
    if len(body) >= 13 and all(33 <= ord(c) < 125 for c in body[:10]):
        return dict(call=call, lat=90 - b91(body[1:5]) / 380926, lon=-180 + b91(body[5:9]) / 190463, sym=body[0] + body[9],
                    body=body[13:], comp=body[10:13])
    return None


def weather(p):
    """Campos meteorologicos APRS -> SI."""
    b = p["body"]
    f = lambda r: (lambda m: float(m[1]) if m else None)(re.search(r, b))
    v = {}
    m = re.match(r"(\d{3})/(\d{3})", b)
    if m:
        v["wd"], v["ws"] = float(m[1]) % 360, float(m[2]) * .44704
    elif p["comp"] and p["comp"][0] != " ":
        c, s = ord(p["comp"][0]) - 33, ord(p["comp"][1]) - 33
        if 0 <= c <= 89:
            v["wd"], v["ws"] = c * 4.0, (1.08 ** s - 1) * .5144
    g, t = f(r"g(\d{3})"), f(r"t(-?\d{2,3})")
    v["gust"] = g * .44704 if g is not None else None
    v["T"] = (t - 32) / 1.8 if t is not None else None
    r, d = f(r"r(\d{3})"), f(r"p(\d{3})")
    v["r1"] = r * .254 if r is not None else None
    v["r24"] = d * .254 if d is not None else None
    h, q = f(r"h(\d{2})"), f(r"b(\d{5})")
    v["RH"] = (h or 100) if h is not None else None
    v["P"] = q / 10 if q else None
    return v


async def run(hub, host, src, ships):
    """Mantem a conexao; reconecta com recuo."""
    from .stations import td_from
    st, wait, seen = hub.st, 10, {}
    while True:
        try:
            r, w = await asyncio.wait_for(asyncio.open_connection(host, 14580), 20)
            w.write(f"user ATMSBR pass -1 vers AtmosBR 1.0 filter a/{LAT1:.0f}/{LON0:.0f}/{LAT0:.0f}/{LON1:.0f}\r\n".encode())
            await w.drain()
            while True:
                l = await asyncio.wait_for(r.readline(), 120)
                if not l:
                    raise ConnectionError("conexao encerrada")
                wait = 10
                src.last_ok, src.error = time.time(), ""
                try:
                    p = parse(l.decode("latin1").strip())
                except (ValueError, IndexError):
                    continue
                if not p:
                    continue
                now = time.time()
                if p["sym"][1] == "_":
                    v = weather(p)
                    if all(x is None for x in v.values()):
                        continue
                    v["Td"] = td_from(v.get("T"), v.get("RH"))
                    cw = re.match(r"[A-Z]W\d{4}$", p["call"])
                    st.put("A" + p["call"], "amador", f"{'CWOP' if cw else 'APRS'} {p['call']}", p["lat"], p["lon"], now,
                           code=p["call"], **v)
                    seen[p["call"]] = now
                    src.data_time = now
                    src.count = sum(1 for t in seen.values() if now - t < 3600)
                elif p["sym"][1] == "s" and ships is not None:
                    m = re.match(r"(\d{3})/(\d{3})", p["body"])
                    ships.put("A" + p["call"], p["lon"], p["lat"], now, name=p["call"], sog=float(m[2]) if m else None,
                              cog=float(m[1]) if m else None, src="APRS")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            src.fail(e)
            await asyncio.sleep(wait)
            wait = min(wait * 2, 600)
