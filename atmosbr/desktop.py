"""Integracao com o Windows: janela do mapa atras dos icones, iniciar com o sistema e pausas.

Usa o Edge (ou Chrome) que ja vem no Windows, numa janela sem bordas colocada dentro da area de
trabalho. So ctypes: nada alem do Python precisa ser instalado para isto. Fora do Windows, nao faz nada."""
import ctypes, logging, os, secrets, subprocess, sys, threading, time
from .config import HOME, WIN

log = logging.getLogger("atmosbr.desktop")
TITLE = "AtmosBR papel de parede"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DESK = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "SHELLDLL_DefView", "Windows.UI.Core.CoreWindow",
        "XamlExplorerHostIslandWindow", "ForegroundStaging", "MultitaskingViewFrame"}


class Win:
    """Chamadas do Windows com os tipos certos para 64 bits."""

    def __init__(self):
        from ctypes import wintypes as W
        self.W = W
        u = self.u = ctypes.WinDLL("user32", use_last_error=True)
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        H, I = W.HWND, ctypes.c_int
        LP = ctypes.c_ssize_t
        self.CB = ctypes.WINFUNCTYPE(W.BOOL, H, LP)
        self.MCB = ctypes.WINFUNCTYPE(W.BOOL, W.HMONITOR, W.HDC, ctypes.POINTER(W.RECT), LP)
        for n, r, a in (("FindWindowW", H, [W.LPCWSTR, W.LPCWSTR]), ("FindWindowExW", H, [H, H, W.LPCWSTR, W.LPCWSTR]),
                        ("SendMessageTimeoutW", LP, [H, W.UINT, ctypes.c_size_t, LP, W.UINT, W.UINT, ctypes.c_void_p]),
                        ("EnumWindows", W.BOOL, [self.CB, LP]), ("EnumDisplayMonitors", W.BOOL, [W.HDC, ctypes.c_void_p, self.MCB, LP]),
                        ("GetWindowTextW", I, [H, W.LPWSTR, I]), ("GetClassNameW", I, [H, W.LPWSTR, I]), ("IsWindow", W.BOOL, [H]),
                        ("IsWindowVisible", W.BOOL, [H]), ("IsZoomed", W.BOOL, [H]), ("SetParent", H, [H, H]), ("GetParent", H, [H]),
                        ("GetWindow", H, [H, W.UINT]),
                        ("GetWindowLongPtrW", LP, [H, I]), ("SetWindowLongPtrW", LP, [H, I, LP]),
                        ("SetWindowPos", W.BOOL, [H, H, I, I, I, I, W.UINT]), ("ShowWindow", W.BOOL, [H, I]),
                        ("SetLayeredWindowAttributes", W.BOOL, [H, W.DWORD, ctypes.c_ubyte, W.DWORD]),
                        ("GetWindowRect", W.BOOL, [H, ctypes.POINTER(W.RECT)]), ("GetForegroundWindow", H, []),
                        ("MapWindowPoints", I, [H, H, ctypes.c_void_p, W.UINT]), ("GetWindowThreadProcessId", W.DWORD, [H, ctypes.POINTER(W.DWORD)]),
                        ("SystemParametersInfoW", W.BOOL, [W.UINT, W.UINT, ctypes.c_void_p, W.UINT])):
            f = getattr(u, n)
            f.restype, f.argtypes = r, a
        try:
            u.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))     # pixels reais em todos os monitores
        except AttributeError:
            u.SetProcessDPIAware()

    def cls(self, h):
        b = ctypes.create_unicode_buffer(128)
        self.u.GetClassNameW(h, b, 128)
        return b.value

    def text(self, h):
        b = ctypes.create_unicode_buffer(256)
        self.u.GetWindowTextW(h, b, 256)
        return b.value

    def tops(self):
        out = []
        self.u.EnumWindows(self.CB(lambda h, _: out.append(h) or True), 0)
        return out

    def rect(self, h):
        r = self.W.RECT()
        self.u.GetWindowRect(h, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def monitors(self):
        """Principal primeiro (o que contem 0,0), depois da esquerda para a direita."""
        out = []
        self.u.EnumDisplayMonitors(None, None, self.MCB(lambda m, d, r, _: out.append((r[0].left, r[0].top, r[0].right, r[0].bottom)) or True), 0)
        return sorted(out, key=lambda r: ((r[0], r[1]) != (0, 0), r))

    def host(self):
        """Janela da area de trabalho que recebe o mapa: (pai, camada dos icones ou None)."""
        u = self.u
        pm = u.FindWindowW("Progman", None)
        if not pm:
            return None, None
        u.SendMessageTimeoutW(pm, 0x052C, 0xD, 0, 0, 1000, None)
        u.SendMessageTimeoutW(pm, 0x052C, 0xD, 1, 0, 1000, None)
        icons = u.FindWindowExW(pm, None, "SHELLDLL_DefView", None)
        if icons and u.FindWindowExW(pm, None, "WorkerW", None):
            return pm, icons                       # Windows 11 24H2 em diante: tudo dentro do Progman
        for h in self.tops():                      # Windows 10 e 11 ate 23H2: WorkerW logo atras dos icones
            if u.FindWindowExW(h, None, "SHELLDLL_DefView", None):
                w = u.FindWindowExW(None, h, "WorkerW", None)
                if w:
                    return w, None
        return pm, icons or None

    def embed(self, h, r, top=0):
        """Poe a janela h atras dos icones ocupando r; `top` esconde uma barra de titulo que sobre."""
        u = self.u
        p, icons = self.host()
        if not p:
            return None
        u.SetWindowLongPtrW(h, -16, (u.GetWindowLongPtrW(h, -16) & ~(0x00CF0000 | 0x80000000)) | 0x40000000)     # filha, sem borda
        ex = (u.GetWindowLongPtrW(h, -20) & ~0x00040000) | 0x08000000 | 0x80                                   # sem botao na barra
        if icons:
            ex |= 0x00080000
        u.SetWindowLongPtrW(h, -20, ex)
        if icons:
            u.SetLayeredWindowAttributes(h, 0, 255, 2)
        if u.GetParent(h) != p:
            u.SetParent(h, p)
        o = (self.W.LONG * 2)(r[0], r[1])
        u.MapWindowPoints(None, p, o, 1)
        u.SetWindowPos(h, icons, o[0], o[1] - top, r[2] - r[0], r[3] - r[1] + top, 0x0070 | (0 if icons else 0x4))
        if icons:                                  # o papel de parede original fica por baixo
            w = u.FindWindowExW(p, None, "WorkerW", None)
            if w:
                u.SetWindowPos(w, 1, 0, 0, 0, 0, 0x13)
        return p

    def shifted(self, h):
        """A janela do mapa saiu do lugar na ordem z?

        O Explorer reordena as camadas da area de trabalho ao bloquear e desbloquear a sessao:
        a janela pode ir para tras do WorkerW (papel de parede padrao) ou subir por cima dos
        icones, bloqueando os cliques. A ordem certa e: SHELLDLL_DefView, mapa, WorkerW."""
        u = self.u
        p = u.GetParent(h)
        if not p or self.cls(p) != "Progman" or not u.FindWindowExW(p, None, "WorkerW", None):
            return False                           # layout antigo: nao ha WorkerW dentro do Progman
        hr = self.rect(h)
        ww, wh = hr[2] - hr[0], hr[3] - hr[1]
        icons = me = False
        cur = u.GetWindow(p, 5)                    # primeiro filho: topo da ordem z
        while cur:
            if cur == h:
                if not icons:                      # subiu por cima dos icones
                    return True
                me = True
            elif self.cls(cur) == "SHELLDLL_DefView":
                icons = True
            elif self.cls(cur) == "WorkerW":
                r = self.rect(cur)
                if r[2] - r[0] >= .9 * ww and r[3] - r[1] >= .9 * wh:
                    return not me                  # WorkerW por cima do mapa, ou ordem certa
            cur = u.GetWindow(cur, 2)              # proximo irmao, descendo na ordem z
        return False

    def busy(self, area, me):
        """Ha um programa cobrindo a tela do papel de parede (ou a sessao esta bloqueada)?"""
        h = self.u.GetForegroundWindow()
        if not h:
            return True
        c = self.cls(h)
        if c == "Windows.UI.Core.CoreWindow" and self.text(h).lower().startswith(("lockapp", "tela de bloqueio", "windows default lock")):
            return True
        if h == me or c in DESK:
            return False
        a, b, c, d = self.rect(h)
        w, z = min(c, area[2]) - max(a, area[0]), min(d, area[3]) - max(b, area[1])
        # maximizado deixa a barra de tarefas de fora: ~90 % da tela
        return w > 0 and z > 0 and w * z > .88 * (area[2] - area[0]) * (area[3] - area[1])

    def on_battery(self):
        b = (ctypes.c_ubyte * 12)()
        return bool(self.k.GetSystemPowerStatus(b)) and b[0] == 0

    def repaint(self):
        self.u.SystemParametersInfoW(20, 0, None, 2)      # redesenha o papel de parede do usuario


def browser():
    pf = [os.environ.get(k, "") for k in ("ProgramFiles(x86)", "ProgramFiles", "ProgramW6432", "LOCALAPPDATA")]
    for sub in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe", r"BraveSoftware\Brave-Browser\Application\brave.exe"):
        for p in pf:
            f = os.path.join(p, sub)
            if p and os.path.isfile(f):
                return f
    return None


def launch_command():
    """Comando gravado no registro: o mesmo Python, sem console, direto no papel de parede."""
    d = os.path.dirname(sys.executable)
    w = os.path.join(d, "pythonw.exe")
    return f'"{w if os.path.isfile(w) else sys.executable}" "{os.path.join(ROOT, "AtmosBR.pyw")}" --fundo'


class Desktop:
    def __init__(self, hub, port, win=None):
        self.hub, self.port, self.token = hub, port, secrets.token_hex(16)
        self.lock = threading.Lock()
        self.win, self.err = win, ""
        if WIN and win is None:
            try:
                self.win = Win()
            except (OSError, AttributeError) as e:
                self.err = str(e)
        self.proc, self.thread, self.quit = None, None, threading.Event()
        self.kick = threading.Event()
        self.hwnd = self.parent = None
        self.page = None                    # tamanho em pixels que a pagina diz ter
        self.top = 0
        self.state = ""
        self.loop = None

    # ---------- estado ----------
    def monitors(self):
        try:
            return self.win.monitors() if self.win else []
        except OSError:
            return []

    def info(self):
        return dict(supported=bool(self.win), on=bool(self.hwnd), state=self.state, monitors=[f"{r[2] - r[0]}×{r[3] - r[1]}" for r in self.monitors()])

    def area(self):
        m = self.monitors()
        k = self.hub.cfg["wallpaper"]["monitor"]
        if not m:
            return 0, 0, 1920, 1080
        if k == "all":
            return min(r[0] for r in m), min(r[1] for r in m), max(r[2] for r in m), max(r[3] for r in m)
        return m[int(k)] if k.isdigit() and int(k) < len(m) else m[0]

    # ---------- comandos da tela de opcoes ----------
    def apply(self):
        """Aplica a configuracao. Devolve um aviso para o usuario, se houver."""
        if not self.win:
            return "O papel de parede e o início automático só funcionam no Windows." if self.hub.cfg["wallpaper"]["on"] or self.hub.cfg["autostart"] else ""
        with self.lock:
            msg = self.autostart(self.hub.cfg["autostart"])
            on = self.hub.cfg["wallpaper"]["on"]
            if on and not self.thread:
                if not browser():
                    return "Não encontrei o Edge nem o Chrome neste computador. O papel de parede precisa de um deles."
                self.quit = threading.Event()
                self.thread = threading.Thread(target=self.run, args=(self.quit,), daemon=True)
                self.thread.start()
            elif not on and self.thread:
                self.stop()
            self.kick.set()
            return msg

    def autostart(self, on):
        import winreg
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as k:
                if on:
                    winreg.SetValueEx(k, "AtmosBR", 0, winreg.REG_SZ, launch_command())
                else:
                    try:
                        winreg.DeleteValue(k, "AtmosBR")
                    except FileNotFoundError:
                        pass
            return ""
        except OSError as e:
            return f"O Windows não deixou alterar o início automático: {e}"

    def stop(self):
        t, self.thread = self.thread, None
        self.quit.set()
        self.kick.set()
        if t and t is not threading.current_thread():
            t.join(6)

    # ---------- janela ----------
    def open(self):
        a = self.area()
        self.close()
        self.page, self.top = None, 0
        # sem estas opcoes o navegador congela a pagina por ela estar "escondida" atras dos icones
        self.proc = subprocess.Popen([
            browser(), f"--app=http://127.0.0.1:{self.port}/?wallpaper", "--start-fullscreen", f"--user-data-dir={os.path.join(HOME, 'navegador')}",
            f"--window-position={a[0]},{a[1]}", f"--window-size={a[2] - a[0]},{a[3] - a[1]}", "--no-first-run", "--no-default-browser-check",
            "--disable-features=CalculateNativeWinOcclusion,Translate,msEdgeSidebarV2,msHubApps", "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding", "--disable-background-timer-throttling", "--disable-extensions", "--disable-sync",
            "--disable-component-update", "--disk-cache-size=100000000", "--hide-crash-restore-bubble", "--mute-audio"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(120):
            if self.quit.wait(.25):
                return False
            for h in self.win.tops():
                if self.win.cls(h).startswith("Chrome_WidgetWin") and self.win.text(h).startswith(TITLE) and self.win.u.IsWindowVisible(h):
                    self.hwnd = h
                    self.parent = self.win.embed(h, a)
                    return bool(self.parent)
        return False

    def close(self):
        p, self.proc, self.hwnd, self.parent = self.proc, None, None, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()

    def reanchor(self):
        """Recoloca a janela logo abaixo dos icones, sem mexer em tamanho nem posicao."""
        u = self.win.u
        icons = u.FindWindowExW(self.parent, None, "SHELLDLL_DefView", None)
        if not icons:
            return False
        u.SetWindowPos(self.hwnd, icons, 0, 0, 0, 0, 0x13)     # NOSIZE|NOMOVE|NOACTIVATE: logo abaixo dos icones
        w = u.FindWindowExW(self.parent, None, "WorkerW", None)
        if w:                                                 # e o papel de parede original no fundo
            u.SetWindowPos(w, 1, 0, 0, 0, 0, 0x13)
        return True

    def fit(self, a):
        """Se a pagina ficou mais baixa que a tela, sobrou barra de titulo: empurra para fora."""
        if not self.page:
            return
        gap = a[3] - a[1] + self.top - self.page[1]
        if 2 < gap < 160 and self.top == 0:
            self.top = gap
            self.win.embed(self.hwnd, a, gap)

    def tell(self, on):
        if self.loop:
            self.loop.call_soon_threadsafe(self.hub.set_paused, on)

    def run(self, quit):
        fails, last, paused, hits = 0, None, False, 0
        try:
            while not quit.is_set():
                w = self.hub.cfg["wallpaper"]
                try:
                    alive = self.hwnd and self.win.u.IsWindow(self.hwnd) and self.win.u.IsWindow(self.parent)
                    if not alive:                       # primeira vez, ou o Explorer reiniciou
                        self.state = "Abrindo…"
                        if not self.open():
                            fails += 1
                            self.close()
                            self.state = "A janela não abriu; tentando de novo."
                            log.warning("papel de parede: janela nao abriu (%d)", fails)
                            quit.wait(min(120, 5 * 2 ** fails))
                            continue
                        fails, self.state, last, paused = 0, "", self.area(), False
                    a = self.area()
                    if a != last:                       # outro monitor ou resolucao
                        last, self.top, self.page = a, 0, None
                        self.win.embed(self.hwnd, a)
                    else:
                        self.fit(a)
                        if self.win.shifted(self.hwnd):
                            log.info("papel de parede: camadas reordenadas pelo Windows; reancorando")
                            self.reanchor()
                    want = (w["pause_fullscreen"] and self.win.busy(a, self.hwnd)) or (w["pause_battery"] and self.win.on_battery())
                    hits = hits + 1 if want != paused else 0
                    if hits >= 2:                       # evita piscar ao trocar de janela
                        paused, hits = want, 0
                        self.tell(paused)
                except OSError as e:
                    log.warning("papel de parede: %r", e)
                self.kick.wait(1)
                self.kick.clear()
        finally:
            self.close()
            self.tell(False)
            self.state = ""
            try:
                self.win.repaint()
            except OSError:
                pass
