import json, os, sys, threading

WIN = sys.platform == "win32"
HOME = os.environ.get("ATMOSBR_HOME") or (os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "AtmosBR") if WIN
                                          else os.path.expanduser("~/.local/share/atmosbr"))
DEFAULT = {
    "ais_key": "",
    "autostart": False,
    "wallpaper": {
        "on": False,
        "monitor": "primary",          # primary | all | 0,1,2...
        "mode": "fixed",               # fixed | tour | drift | storm
        "center": [-52.5, -14.5], "zoom": 3.9,
        "places": [
            {"name": "Brasil", "center": [-52.5, -14.5], "zoom": 3.9},
            {"name": "Nordeste", "center": [-39.5, -8.5], "zoom": 5.4},
            {"name": "Sudeste", "center": [-45.5, -21.0], "zoom": 5.6},
            {"name": "Sul", "center": [-52.0, -28.0], "zoom": 5.5},
            {"name": "Centro-Oeste", "center": [-53.0, -16.0], "zoom": 5.1},
            {"name": "Norte", "center": [-60.5, -4.5], "zoom": 4.9},
        ],
        "dwell": 45,                   # s em cada lugar
        "fps": 30, "scale": 1.0,
        "hud": True, "labels": True, "dim": 0,
        "pause_fullscreen": True, "pause_battery": False,
    },
    "view": {},                        # camadas e filtros, compartilhados com o papel de parede
}


def merge(a, b):
    """Copia b sobre a, so chaves conhecidas e do mesmo tipo."""
    o = dict(a)
    for k, v in (b or {}).items():
        if k not in a:
            continue
        if isinstance(a[k], dict) and isinstance(v, dict):
            o[k] = merge(a[k], v) if a[k] else v
        elif isinstance(a[k], bool) or isinstance(v, bool):
            if isinstance(a[k], bool) and isinstance(v, bool):
                o[k] = v
        elif isinstance(v, type(a[k])) or (isinstance(a[k], (int, float)) and isinstance(v, (int, float))):
            o[k] = v
    return o


class Config:
    def __init__(self):
        os.makedirs(HOME, exist_ok=True)
        self.path = os.path.join(HOME, "config.json")
        self.lock = threading.Lock()
        self.d = DEFAULT
        try:
            with open(self.path, encoding="utf8") as f:
                self.d = merge(DEFAULT, json.load(f))
        except (OSError, ValueError):
            pass

    def __getitem__(self, k):
        return self.d[k]

    def update(self, x):
        with self.lock:
            self.d = merge(self.d, x)
            if isinstance(x.get("view"), dict):
                self.d["view"] = x["view"]
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf8") as f:
                json.dump(self.d, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)

    def public(self):
        d = json.loads(json.dumps(self.d))
        d["ais_key"] = bool(d["ais_key"])      # a chave nunca volta ao navegador
        return d
