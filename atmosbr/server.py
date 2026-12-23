"""Servidor web local: entrega a pagina, os campos e o fluxo ao vivo."""
import asyncio, json, logging, os
import numpy as np
from aiohttp import web, WSMsgType
from .geo import FLOW, LON0, LON1, LAT0, LAT1

log = logging.getLogger("atmosbr.web")
WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
LOCAL = ("127.0.0.1", "localhost")


@web.middleware
async def guard(req, handler):
    """So aceita pedidos feitos ao proprio endereco e, para alterar algo, da propria pagina."""
    host = req.host.rsplit(":", 1)[0]
    if req.app["local"] and host not in LOCAL:
        raise web.HTTPForbidden()
    o = req.headers.get("Origin")
    if o and (req.method != "GET" or req.path == "/ws") and o.split("://", 1)[-1] != req.headers.get("X-Forwarded-Host", req.host):
        raise web.HTTPForbidden()
    r = await handler(req)
    if not isinstance(r, web.WebSocketResponse) and not r.prepared:
        r.headers.setdefault("Cache-Control", "no-cache")
        r.headers["X-Content-Type-Options"] = "nosniff"
    return r


def make_app(hub, desktop, local=True, stop=None):
    app = web.Application(middlewares=[guard], client_max_size=2 ** 18)
    app["local"] = local
    R = app.router
    forever = {"Cache-Control": "public, max-age=86400, immutable"}

    def js(d):
        return web.json_response(d, dumps=lambda x: json.dumps(x, separators=(",", ":"), ensure_ascii=False))

    async def index(req):
        return web.FileResponse(os.path.join(WEB, "index.html"))

    async def meta(req):
        return js(hub.meta())

    async def sat(req):
        f = hub.sat.get(int(req.match_info["t"]))
        if not f:
            raise web.HTTPNotFound()
        return web.Response(body=f["img"], content_type="image/webp", headers=forever)

    async def flow(req):
        f = hub.sat.get(int(req.match_info["t"]))
        if not f:
            raise web.HTTPNotFound()
        a = f["flow"]
        if a is None:
            a = np.zeros((3, FLOW.h, FLOW.w), "f2")
        # px/s -> fracao do dominio por hora
        o = np.stack([a[0].astype("f4") * 3600 / FLOW.w, a[1].astype("f4") * 3600 / FLOW.h, a[2].astype("f4"), a[2] * 0 + 1], -1)
        return web.Response(body=o.astype("<f2").tobytes(), content_type="application/octet-stream")

    async def rain(req):
        f = hub.rain.get(int(req.match_info["t"]))
        if not f:
            raise web.HTTPNotFound()
        return web.Response(body=f["img"], content_type="image/webp", headers=forever)

    async def cov(req):
        if not hub.cov_img:
            raise web.HTTPNotFound()
        return web.Response(body=hub.cov_img, content_type="image/webp")

    async def fields(req):
        r = web.Response(body=hub.fields_bin, content_type="application/octet-stream")
        if not local:
            r.enable_compression()
        return r

    async def stations(req):
        r = js(hub.stations_json())
        if not local:
            r.enable_compression()
        return r

    async def station(req):
        s = hub.st.s.get(req.match_info["id"])
        if not s:
            raise web.HTTPNotFound()
        d = {k: v for k, v in s.items() if k not in ("rh", "vt")}
        d["bad"] = hub.bad.get(s["id"], [])
        return js(d)

    async def point(req):
        try:
            lon, lat = float(req.query["lon"]), float(req.query["lat"])
        except (KeyError, ValueError):
            raise web.HTTPBadRequest()
        if not (LON0 < lon < LON1 and LAT0 < lat < LAT1):
            raise web.HTTPNotFound()
        return js(hub.point(lon, lat))

    async def alerts(req):
        return js(hub.alerts)

    async def radars(req):
        return js([{k: r.get(k) for k in ("id", "name", "owner", "lon", "lat", "t", "thumb_t", "bbox")} for r in hub.inpe.radars.values()])

    async def radar_img(req):
        r = hub.inpe.radars.get(req.match_info["id"])
        if not r or not r["thumb"]:
            raise web.HTTPNotFound()
        if r.get("thumb_got") != r["thumb"]:
            r["thumb_png"] = await hub.net.get(r["thumb"])
            r["thumb_got"] = r["thumb"]
        return web.Response(body=r["thumb_png"], content_type="image/png")

    async def config_get(req):
        return js(dict(cfg=hub.cfg.public(), desktop=desktop.info(), local=local))

    async def config_set(req):
        d = await req.json()
        if not isinstance(d, dict):
            raise web.HTTPBadRequest()
        hub.cfg.update(d)
        msg = await asyncio.to_thread(desktop.apply)
        hub.send(dict(k="cfg", cfg=hub.cfg.public(), desktop=desktop.info()))
        return js(dict(cfg=hub.cfg.public(), desktop=desktop.info(), msg=msg))

    async def quit_(req):
        if not local or stop is None:
            raise web.HTTPForbidden()
        asyncio.get_running_loop().call_later(.4, stop.set)
        return js({})

    async def ws(req):
        s = web.WebSocketResponse(heartbeat=25, compress=not local)
        await s.prepare(req)
        q = asyncio.Queue()
        hub.clients[s] = dict(q=q, wp="wp" in req.query)
        _ = hub.watched
        q.put_nowait(json.dumps(hub.meta()))
        q.put_nowait(json.dumps(dict(k="ltg", p=list(hub.ltg), first=1)))
        q.put_nowait(json.dumps(hub.traffic_msg()))
        q.put_nowait(json.dumps(dict(k="cfg", cfg=hub.cfg.public(), desktop=desktop.info())))
        if hub.paused:
            q.put_nowait('{"k":"pause","on":true}')

        async def pump():
            while True:
                await s.send_str(await q.get())
        p = asyncio.create_task(pump())
        try:
            async for m in s:
                if m.type == WSMsgType.ERROR:
                    break
                if m.type == WSMsgType.TEXT and "wp" in req.query and local:
                    try:                                # tamanho real da pagina, para o encaixe na tela
                        w, h = json.loads(m.data)["size"]
                        desktop.page = (int(w), int(h))
                    except (ValueError, KeyError, TypeError):
                        pass
        finally:
            p.cancel()
            hub.clients.pop(s, None)
        return s

    R.add_get("/", index)
    R.add_get("/ws", ws)
    R.add_get("/api/meta", meta)
    R.add_get(r"/api/sat/{t:\d+}.webp", sat)
    R.add_get(r"/api/flow/{t:\d+}.bin", flow)
    R.add_get(r"/api/rain/{t:\d+}.webp", rain)
    R.add_get("/api/cov.webp", cov)
    R.add_get("/api/fields.bin", fields)
    R.add_get("/api/stations.json", stations)
    R.add_get("/api/station/{id}", station)
    R.add_get("/api/point", point)
    R.add_get("/api/alerts.json", alerts)
    R.add_get("/api/radars.json", radars)
    R.add_get("/api/radar/{id}.png", radar_img)
    R.add_get("/api/config", config_get)
    R.add_post("/api/config", config_set)
    R.add_post("/api/quit", quit_)
    R.add_static("/", WEB)
    return app
