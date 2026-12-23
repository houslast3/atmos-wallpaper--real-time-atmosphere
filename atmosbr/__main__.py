"""python -m atmosbr [--fundo] [--porta 8777] [--rede]"""
import argparse, asyncio, json, logging, logging.handlers, os, sys, urllib.request, webbrowser
from .mem import tune
tune()
from aiohttp import web
from . import __version__
from .config import HOME, WIN


def running(port):
    """O AtmosBR ja esta aberto nesta porta?"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/meta", timeout=2) as r:
            return json.load(r).get("k") == "meta"
    except (OSError, ValueError):
        return False


def setup_log():
    os.makedirs(HOME, exist_ok=True)
    h = [logging.handlers.RotatingFileHandler(os.path.join(HOME, "atmosbr.log"), maxBytes=500_000, backupCount=1, encoding="utf8")]
    if sys.stderr:
        h.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", handlers=h)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)


def gentle():
    """Prioridade abaixo do normal: os seus programas sempre passam na frente."""
    if WIN:
        import ctypes
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)
    else:
        os.nice(5)


async def serve(a):
    from .desktop import Desktop
    from .hub import Hub
    from .server import make_app
    hub, stop = Hub(), asyncio.Event()
    desk = Desktop(hub, a.porta)
    desk.loop = asyncio.get_running_loop()
    r = web.AppRunner(make_app(hub, desk, local=not a.rede, stop=stop), shutdown_timeout=2)
    await r.setup()
    await web.TCPSite(r, "0.0.0.0" if a.rede else "127.0.0.1", a.porta).start()
    await hub.start()
    logging.info("AtmosBR %s em http://127.0.0.1:%d", __version__, a.porta)
    if WIN:
        await asyncio.to_thread(desk.apply)
    if not a.fundo and not a.rede:
        webbrowser.open(f"http://127.0.0.1:{a.porta}/")
    try:
        await stop.wait()
    finally:
        await asyncio.to_thread(desk.stop)
        await hub.stop()
        await r.cleanup()


def main():
    p = argparse.ArgumentParser(prog="atmosbr", description="Atmosfera do Brasil em tempo real")
    p.add_argument("--fundo", action="store_true", help="nao abre o navegador (usado ao iniciar com o Windows)")
    p.add_argument("--porta", type=int, default=8777)
    p.add_argument("--rede", action="store_true", help="aceita acessos de outros computadores")
    a = p.parse_args()
    if running(a.porta):
        if not a.fundo:
            webbrowser.open(f"http://127.0.0.1:{a.porta}/")
        return
    setup_log()
    gentle()
    try:
        asyncio.run(serve(a))
    except KeyboardInterrupt:
        pass
    except OSError as e:
        logging.error("nao foi possivel abrir a porta %d: %s", a.porta, e)
        sys.exit(1)


if __name__ == "__main__":
    main()
