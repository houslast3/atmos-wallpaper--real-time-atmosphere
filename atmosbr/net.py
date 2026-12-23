"""Cliente HTTP educado: um unico pedido por fonte, cache condicional (ETag),
intervalo minimo por servidor, recuo exponencial e respeito a Retry-After.
E isso - e nao truques - que evita bloqueio pelos provedores."""
import asyncio, logging, random, time
import aiohttp

log = logging.getLogger("atmosbr.net")
UA = "AtmosBR/1.0 (painel meteorologico pessoal; leitura de dados publicos)"

# intervalo minimo entre pedidos ao mesmo servidor (s)
HOST_GAP = {
    "aviationweather.gov": 5, "www.ogimet.com": 20, "api.open-meteo.com": 2,
    "api.adsb.lol": 1.5, "opendata.adsb.fi": 1.5, "data.inpe.br": .4,
    "tilecache.rainviewer.com": .7 / 1.0, "resources.cemaden.gov.br": 2,
    "noaa-goes19.s3.amazonaws.com": 0, "data.sensor.community": 5,
}


class Blocked(Exception):
    pass


class Source:
    """Estado publico de uma fonte de dados, mostrado no painel."""

    def __init__(self, key, name, what, every):
        self.key, self.name, self.what, self.every = key, name, what, every
        self.last_ok = self.last_try = self.data_time = 0
        self.error, self.count = "", 0
        self.enabled = True

    def ok(self, count=None, data_time=None):
        self.last_ok = time.time()
        self.error = ""
        if count is not None:
            self.count = int(count)
        if data_time:
            self.data_time = float(data_time)

    def fail(self, e):
        self.error = (str(e) or type(e).__name__)[:160]

    def dump(self):
        now = time.time()
        late = now - self.last_ok > max(3 * self.every, 180)
        st = "off" if not self.enabled else "wait" if not self.last_ok and not self.error else \
             "bad" if late else "ok"
        return dict(key=self.key, name=self.name, what=self.what, every=self.every, state=st,
                    last_ok=self.last_ok, data_time=self.data_time, error=self.error, count=self.count)


class Net:
    def __init__(self):
        self.session = None
        self.etag = {}
        self.locks = {}
        self.next_at = {}
        self.until = {}
        self.fails = {}
        self.bytes = 0
        self.requests = 0

    async def open(self):
        self.session = aiohttp.ClientSession(
            headers={"User-Agent": UA, "Accept-Encoding": "gzip, deflate"},
            timeout=aiohttp.ClientTimeout(total=60, connect=15),
            connector=aiohttp.TCPConnector(limit=16, limit_per_host=6, ttl_dns_cache=600))

    async def close(self):
        if self.session:
            await self.session.close()

    async def get(self, url, cond=False, headers=None, timeout=None, params=None):
        """Bytes da resposta; None quando nada mudou (304)."""
        host = url.split("/", 3)[2]
        now = time.time()
        if self.until.get(host, 0) > now:
            raise Blocked(f"aguardando {int(self.until[host] - now)} s antes de tentar {host} de novo")
        gap = HOST_GAP.get(host, 1.0)
        if gap:
            lock = self.locks.setdefault(host, asyncio.Lock())
            async with lock:
                wait = self.next_at.get(host, 0) - time.time()
                if wait > 0:
                    await asyncio.sleep(wait)
                self.next_at[host] = time.time() + gap * random.uniform(1, 1.25)
        h = dict(headers or {})
        if cond and url in self.etag:
            et, lm = self.etag[url]
            if et:
                h["If-None-Match"] = et
            if lm:
                h["If-Modified-Since"] = lm
        kw = dict(headers=h, params=params)
        if timeout:
            kw["timeout"] = aiohttp.ClientTimeout(total=timeout)
        try:
            self.requests += 1
            async with self.session.get(url, **kw) as r:
                if r.status == 304:
                    self.fails[host] = 0
                    return None
                if r.status in (403, 429, 500, 502, 503, 504):
                    self._backoff(host, r.headers.get("Retry-After"), hard=r.status in (403, 429))
                if r.status >= 400:
                    raise RuntimeError(f"HTTP {r.status} em {host}")
                b = await r.read()
                self.bytes += len(b)
                self.fails[host] = 0
                if cond:
                    self.etag[url] = (r.headers.get("ETag"), r.headers.get("Last-Modified"))
                return b
        except (aiohttp.ClientConnectionError, asyncio.TimeoutError) as e:
            self._backoff(host)
            raise RuntimeError(f"sem resposta de {host} ({type(e).__name__})") from None

    def forget(self, url):
        self.etag.pop(url, None)

    def _backoff(self, host, retry_after=None, hard=False):
        n = self.fails[host] = self.fails.get(host, 0) + 1
        if not hard and n < 3:
            return
        try:
            d = float(retry_after)
        except (TypeError, ValueError):
            d = min(1800, (60 if hard else 10) * 2 ** min(n - 1, 5))
        self.until[host] = time.time() + d * random.uniform(1, 1.2)
        log.warning("recuo de %.0fs para %s", d, host)
