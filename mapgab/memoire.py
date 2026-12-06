"""Mémoire du PC avant de démarrer une VM : sur un PC de 8 Go, la VM (3 Go), l'IA locale gardée en mémoire et l'autre
VM ne tiennent pas ensemble ; MapGab manquait alors de mémoire et s'arrêtait net (« Unable to allocate »)."""
import ctypes
import json
import time
import urllib.request


def libre_go():
    class M(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    try:
        m = M()
        m.dwLength = ctypes.sizeof(M)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.ullAvailPhys / 1e9
    except Exception:  # noqa
        return 99.0


def decharger_ia():
    """Retire de la mémoire les modèles de l'IA locale (Ollama les recharge seul à la prochaine question)."""
    n = 0
    try:
        with urllib.request.urlopen("http://localhost:11434/api/ps", timeout=3) as r:
            modeles = [m.get("name") or m.get("model") for m in json.loads(r.read()).get("models", [])]
        for m in modeles:
            req = urllib.request.Request("http://localhost:11434/api/generate",
                                         data=json.dumps({"model": m, "keep_alive": 0}).encode(),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=20).read()
            n += 1
    except Exception:  # noqa
        pass
    return n


def preparer(besoin_go, log=print, autre_vm=None):
    """Avant de démarrer une VM : libère la mémoire si besoin (IA locale déchargée, puis l'autre VM mise en veille)."""
    if libre_go() >= besoin_go:
        return
    if decharger_ia():
        log("Mémoire : IA locale retirée de la mémoire le temps du pilotage de la VM")
        time.sleep(2)
    if libre_go() < besoin_go and autre_vm:
        try:
            if autre_vm():
                log("Mémoire : l'autre VM a été mise en veille pour laisser la place")
        except Exception:  # noqa
            pass
