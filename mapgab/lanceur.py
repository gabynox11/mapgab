"""Lance MapGab dans sa propre fenêtre (WebView2 de Windows). Repli : navigateur par défaut."""
import sys
from pathlib import Path
if sys.stdout is None or sys.stderr is None:   # lancé sans console (pythonw) : journal dans un fichier
    _log = open(Path(__file__).resolve().parent.parent / "mapgab.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _log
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


def _relancer_seul():
    """Relance MapGab sans dépendre de la fenêtre noire de lancer.bat (si elle a été fermée, le code de sortie 3
    ne relançait plus rien et MapGab restait arrêté). Le nouveau MapGab démarre 4 s après, port libéré."""
    import subprocess
    import sys
    racine = Path(__file__).resolve().parent.parent
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe" and (exe.parent / "pythonw.exe").exists():
        exe = exe.parent / "pythonw.exe"
    try:
        subprocess.Popen(f'cmd /c ping -n 5 127.0.0.1 >nul & "{exe}" -m mapgab.lanceur', cwd=str(racine),
                         creationflags=0x00000008 | 0x00000200 | 0x08000000, env=os.environ.copy())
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
            _relancer_seul()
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
    srv.should_exit = True


if __name__ == "__main__":
    main()
