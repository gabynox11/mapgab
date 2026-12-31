"""Lance MapGab dans sa propre fenêtre (WebView2 de Windows). Repli : navigateur par défaut."""
import sys
from pathlib import Path
if sys.stdout is None or sys.stderr is None:   # lancé sans console (pythonw) : journal dans un fichier
    from .journal import Journal
    sys.stdout = sys.stderr = Journal(Path(__file__).resolve().parent.parent / "mapgab.log")
    print("===== MapGab démarre =====")
import os
import socket
import threading
import time
import webbrowser
import uvicorn
from .serveur import app

HOTE, PORT = "127.0.0.1", 7860


def _libre(port):
    with socket.socket() as s:
        return s.connect_ex((HOTE, port)) != 0


RACINE = Path(__file__).resolve().parent


def _empreinte():
    """Date du fichier de MapGab le plus récent. Un fichier qui disparaît pendant le calcul (fichier temporaire) est
    ignoré : sinon la surveillance s'arrêtait et les mises à jour ne s'installaient plus jusqu'au prochain démarrage."""
    plus_recent = 0
    for ext in ("*.py", "*.js", "*.html", "*.css", "*.ps1", "*.json"):
        try:
            fichiers = list(RACINE.rglob(ext))
        except OSError:
            continue
        for f in fichiers:
            if "__pycache__" in f.parts or "piper" in f.parts or f.name.endswith(".onnx.json"):
                continue
            try:
                plus_recent = max(plus_recent, f.stat().st_mtime)
            except OSError:
                continue
    return plus_recent


def _parent_vivant():
    """La fenêtre de lancer.bat (le processus parent) est-elle encore ouverte ?"""
    try:
        import ctypes
        ppid = os.getppid()
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, ppid)      # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return bool(ok) and code.value == 259                             # STILL_ACTIVE
    except Exception:  # noqa
        return False


def _relancer_seul():
    """Fenêtre de lancer.bat fermée : MapGab relance lancer.bat lui-même (par PowerShell, après 3 s)."""
    import subprocess
    racine = Path(__file__).resolve().parent.parent
    bat = racine / "lancer.bat"
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command",
                          f"Start-Sleep 3; Start-Process -FilePath '{bat}' -WorkingDirectory '{racine}' -WindowStyle Minimized"],
                         cwd=str(racine), creationflags=0x08000000)
    except Exception as e:  # noqa
        print("relance :", e)


def _surveiller_mises_a_jour():
    """Quand des fichiers de MapGab sont mis à jour, MapGab redémarre tout seul dès qu'il est inoccupé
    (code de sortie 3 : lancer.bat le relance)."""
    from . import progression as PG
    from .serveur import S, DIAG
    ref = None
    while ref is None:
        try:
            ref = _empreinte()
        except Exception as e:  # noqa
            print("surveillance mises à jour :", e)
            time.sleep(15)
    while True:
        time.sleep(15)
        try:
            if _empreinte() == ref:
                continue
            time.sleep(5)                       # laisser finir la copie de tous les fichiers
            # on attend la fin d'une analyse, d'un pilotage WinOLS/ECM ou d'un log ; l'apprentissage de la
            # bibliothèque, lui, reprend tout seul où il en était après le redémarrage
            prevenu = False
            while [t for t in PG.liste() if not t["fini"] and not t["nom"].startswith("Bibliothèque")] \
                    or getattr(DIAG, "fichier", None) or len(S.journal) > getattr(S, "n_enregistre", 0):
                if len(S.journal) > getattr(S, "n_enregistre", 0) and not prevenu:   # jamais pendant un travail non enregistré : il serait perdu
                    S.log("Mise à jour de MapGab prête : elle s'installera dès que tu auras enregistré ou annulé tes "
                          "modifications.", "attention")
                    prevenu = True
                time.sleep(5)                   # pas pendant une analyse, un pilotage WinOLS, un log ou des modifications
            S.log("Mise à jour de MapGab installée : redémarrage automatique…", "ok")
            time.sleep(2)
            if _parent_vivant():
                os._exit(3)                     # lancer.bat est là : il relance MapGab (code 3)
            _relancer_seul()                    # fenêtre de lancer.bat fermée : MapGab se relance lui-même
            os._exit(0)
        except Exception as e:  # noqa
            print("surveillance mises à jour :", e)


def main():
    port = PORT if _libre(PORT) else next(p for p in range(7861, 7900) if _libre(p))
    url = f"http://{HOTE}:{port}"
    srv = uvicorn.Server(uvicorn.Config(app, host=HOTE, port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    threading.Thread(target=_surveiller_mises_a_jour, daemon=True).start()
    from . import maj                           # mise à jour par GitHub (ou publication, sur le poste source)
    from .serveur import S
    threading.Thread(target=maj.demarrer, args=(S.log,), daemon=True).start()
    from . import communaute                    # partage gardé (hors ligne, PC éteint…) : un essai à l'ouverture
    threading.Thread(target=communaute.reprendre_partage, args=(S.log,), daemon=True).start()
    for _ in range(50):
        if srv.started:
            break
        time.sleep(0.1)
    try:
        import webview

        class Api:
            def presse_papiers_lire(self):
                """Texte du presse-papiers Windows (la fenêtre intégrée n'a pas de menu « Coller »)."""
                import ctypes
                u, k = ctypes.windll.user32, ctypes.windll.kernel32
                u.GetClipboardData.restype = ctypes.c_void_p
                k.GlobalLock.restype = ctypes.c_void_p
                k.GlobalLock.argtypes = [ctypes.c_void_p]
                k.GlobalUnlock.argtypes = [ctypes.c_void_p]
                if not u.OpenClipboard(None):
                    return ""
                try:
                    h = u.GetClipboardData(13)          # CF_UNICODETEXT
                    if not h:
                        return ""
                    pt = k.GlobalLock(h)
                    try:
                        return ctypes.wstring_at(pt) if pt else ""
                    finally:
                        k.GlobalUnlock(h)
                finally:
                    u.CloseClipboard()

            def presse_papiers_ecrire(self, texte):
                import ctypes
                u, k = ctypes.windll.user32, ctypes.windll.kernel32
                k.GlobalAlloc.restype = ctypes.c_void_p
                k.GlobalLock.restype = ctypes.c_void_p
                k.GlobalLock.argtypes = [ctypes.c_void_p]
                k.GlobalUnlock.argtypes = [ctypes.c_void_p]
                u.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
                data = (texte or "").encode("utf-16-le") + b"\x00\x00"
                if not u.OpenClipboard(None):
                    return False
                try:
                    u.EmptyClipboard()
                    h = k.GlobalAlloc(0x0002, len(data))
                    pt = k.GlobalLock(h)
                    ctypes.memmove(pt, data, len(data))
                    k.GlobalUnlock(h)
                    u.SetClipboardData(13, h)
                    return True
                finally:
                    u.CloseClipboard()

            def choisir_dossier(self):
                r = webview.windows[0].create_file_dialog(webview.FOLDER_DIALOG)
                return r[0] if r else ""

        webview.create_window("MapGab — calibration locale", url, width=1500, height=920, min_size=(1100, 700),
                              background_color="#0f1216", js_api=Api())
        webview.start()
    except Exception as e:  # pas de WebView2 : on ouvre le navigateur
        print(f"Fenêtre intégrée indisponible ({e}), ouverture dans le navigateur : {url}")
        webbrowser.open(url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    _partager_en_partant()
    srv.should_exit = True
    _fermer_ollama()
    print("MapGab est fermé.")
    for f in (sys.stdout, sys.stderr):
        try:
            f.flush()
        except Exception:  # noqa
            pass
    os._exit(0)                                 # une tâche qui traîne ne garde pas le terminal ouvert


def _partager_en_partant(delai=900):
    """Fenêtre fermée : MapGab attend que le partage soit confirmé. Sans Internet, il est gardé sur le PC et part
    à une prochaine ouverture ou fermeture (communaute.reprendre_partage). 15 min au plus : au-delà il reste noté « à faire »."""
    from . import communaute
    print("MapGab se ferme : partage avec la communauté (formes, logs, savoir)…")
    fini = threading.Event()

    def travail():
        try:
            communaute.partager_sur(log=print)
        except Exception as e:  # noqa
            print("partage à la fermeture impossible, il reprendra à la prochaine ouverture :", e)
        fini.set()
    threading.Thread(target=travail, daemon=True).start()
    if not fini.wait(delai):
        print("partage à la fermeture : trop long, il reprendra à la prochaine ouverture")


def _processus():
    """{pid: (pid du parent, nom du programme)} de tout Windows."""
    import ctypes
    from ctypes import wintypes as w

    class Entree(ctypes.Structure):
        _fields_ = [("taille", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("tas", ctypes.c_size_t), ("module", w.DWORD),
                    ("fils", w.DWORD), ("parent", w.DWORD), ("priorite", w.LONG), ("drapeaux", w.DWORD), ("nom", w.WCHAR * 260)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = w.HANDLE
    k.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(Entree)]
    k.CloseHandle.argtypes = [w.HANDLE]
    h = k.CreateToolhelp32Snapshot(2, 0)
    out, e = {}, Entree()
    e.taille = ctypes.sizeof(Entree)
    ok = k.Process32FirstW(h, ctypes.byref(e))
    while ok:
        out[e.pid] = (e.parent, e.nom.lower())
        ok = k.Process32NextW(h, ctypes.byref(e))
    k.CloseHandle(h)
    return out


def _ollama_du_terminal(proc, moi):
    """Les Ollama démarrés par le terminal de MapGab (lancer.bat) : ils y restent accrochés et le gardent ouvert.
    Un Ollama lancé autrement (icône, démarrage de Windows) n'est pas touché."""
    parents, p = [], moi
    while p in proc and proc[p][0] not in parents and len(parents) < 6:
        p = proc[p][0]
        parents.append(p)
        if proc.get(p, (0, ""))[1] == "cmd.exe":
            return [i for i, (parent, nom) in proc.items() if parent == p and nom == "ollama.exe"]
    return []


def _fermer_ollama():
    if os.name != "nt":
        return
    import subprocess
    try:
        for pid in _ollama_du_terminal(_processus(), os.getpid()):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=20, creationflags=0x08000000)
            print("Ollama (IA locale) fermé avec MapGab.")
    except Exception as e:  # noqa
        print("fermeture d'Ollama :", e)


if __name__ == "__main__":
    main()
