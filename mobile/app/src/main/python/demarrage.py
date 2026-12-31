"""Démarre MapGab dans le téléphone : le code (apporté par l'appli) est posé dans le dossier privé de l'appli, puis le
serveur de MapGab répond sur le téléphone seulement, avec une clé tirée au sort à chaque ouverture."""
import json
import os
import secrets
import shutil
import socket
import sys
import threading
import time
import zipfile
from pathlib import Path

ETAT = {}
CODE = ("mapgab", "savoir", "connaissances", "communaute", "donnees")      # remplacés à chaque nouvelle version de l'appli


def _installer(racine, version, archive):
    """Code neuf si l'appli a changé de version. Les fichiers de l'utilisateur ne sont jamais touchés."""
    marque = racine / ".version_mobile"
    if marque.exists() and marque.read_text(encoding="utf-8") == version and (racine / "mapgab").is_dir():
        return
    neuf = racine.parent / "MapGab_neuf"
    shutil.rmtree(neuf, ignore_errors=True)
    with zipfile.ZipFile(archive) as z:
        for n in z.namelist():
            if n.startswith("/") or ".." in Path(n).parts:
                raise ValueError("archive de MapGab abîmée")
        z.extractall(neuf)
    racine.mkdir(parents=True, exist_ok=True)
    marque.unlink(missing_ok=True)
    for d in neuf.iterdir():
        c = racine / d.name
        if d.is_dir() and d.name in CODE:
            shutil.rmtree(c, ignore_errors=True)
            d.rename(c)
        elif d.is_file():
            d.replace(c)
    shutil.rmtree(neuf, ignore_errors=True)
    for d in ("fichiers", "bibliotheque", "logs", "profils"):
        (racine / d).mkdir(exist_ok=True)
    (racine / "PORTABLE").write_text("MapGab mobile\n", encoding="utf-8")
    marque.write_text(version, encoding="utf-8")


def _poser_code(racine):
    """Nouveau code reçu (déjà vérifié par MapGab) : posé avant de démarrer. L'ancien est gardé tant que le nouveau n'a pas fait ses preuves."""
    essai, avant, attente = racine / "maj_code_essai.json", racine / "maj_code_avant", racine / "maj_code"

    def revenir():
        d = json.loads(essai.read_text(encoding="utf-8"))
        for rel in d["fichiers"]:
            v, c = avant / rel, racine / rel
            if v.is_file():
                c.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(v, c)
            elif c.is_file():
                c.unlink()
        (racine / "code_mobile.json").write_text(json.dumps({"date": d["ancienne"]}), encoding="utf-8")
        (racine / "maj_code_refusee.json").write_text(json.dumps({"date": d["date"]}), encoding="utf-8")
        essai.unlink()

    if essai.exists():                                   # le démarrage précédent n'est pas allé au bout avec ce code
        revenir()
    pret = attente / "pret.json"
    if not pret.exists():
        return
    d = json.loads(pret.read_text(encoding="utf-8"))
    try:
        ancienne = json.loads((racine / "code_mobile.json").read_text(encoding="utf-8"))["date"]
    except (OSError, ValueError, KeyError):
        ancienne = ""
    shutil.rmtree(avant, ignore_errors=True)
    for rel in d["fichiers"]:
        if (racine / rel).is_file():
            (avant / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(racine / rel, avant / rel)
    essai.write_text(json.dumps({**d, "ancienne": ancienne}), encoding="utf-8")
    for rel in d["fichiers"]:
        (racine / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(attente / "fichiers" / rel, racine / rel)
    (racine / "code_mobile.json").write_text(json.dumps({"date": d["date"]}), encoding="utf-8")
    shutil.rmtree(attente, ignore_errors=True)


def _archive(cache):
    """Le fichier mapgab.zip rangé dans l'appli."""
    from fr.mapgab.mobile import App                                       # pont Chaquopy vers Android
    f = App.contexte().getAssets().open("mapgab.zip")
    cible = Path(cache) / "mapgab.zip"
    with open(cible, "wb") as s:
        while True:
            b = f.readNBytes(1 << 20) if hasattr(f, "readNBytes") else None
            if b is None:                                                  # Android avant la version 13
                from java import jarray, jbyte
                t = jarray(jbyte)(1 << 16)
                n = f.read(t)
                if n < 0:
                    break
                s.write(bytes(t)[:n])
                continue
            b = bytes(b)
            if not b:
                break
            s.write(b)
    f.close()
    return cible


def _port():
    for p in list(range(7860, 7880)) + [0]:
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", p))
            return s
        except OSError:
            s.close()
    raise OSError("aucun port libre")


class Porte:
    """Seul l'écran de MapGab a la clé : une autre appli du téléphone ne peut ni lire ni commander MapGab."""

    def __init__(self, app, cle, port):
        self.app, self.cle, self.hote = app, cle, f"127.0.0.1:{port}"

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        t = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        q = scope.get("query_string", b"").decode("latin-1")
        if t.get("host") == self.hote:
            if scope["path"] == "/" and secrets.compare_digest(q.encode(), f"cle={self.cle}".encode()):
                await send({"type": "http.response.start", "status": 303, "headers": [
                    (b"location", b"/"), (b"set-cookie", f"mapgab={self.cle}; Path=/; HttpOnly; SameSite=Strict".encode())]})
                return await send({"type": "http.response.body", "body": b""})
            cookies = dict(c.strip().split("=", 1) for c in t.get("cookie", "").split(";") if "=" in c)
            if secrets.compare_digest(cookies.get("mapgab", "").encode(), self.cle.encode()):
                return await self.app(scope, receive, send)
        await send({"type": "http.response.start", "status": 403, "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
        await send({"type": "http.response.body", "body": "Accès réservé à l'appli MapGab".encode()})


def demarrer(dossier, telephone="Téléphone", version="0", code=0, archive=None):
    if ETAT:
        return ETAT["adresse"]
    t0 = time.time()
    racine = Path(dossier) / "MapGab"
    os.environ["MAPGAB_MOBILE"] = json.dumps({"telephone": telephone, "version": version, "code": int(code)})
    os.environ.setdefault("HOME", dossier)
    if not (racine / ".version_mobile").exists() or (racine / ".version_mobile").read_text(encoding="utf-8") != f"{version}-{code}":
        _installer(racine, f"{version}-{code}", archive or _archive(dossier))
        (Path(dossier) / "mapgab.zip").unlink(missing_ok=True)
        for x in ("maj_code_essai.json", "maj_code_refusee.json"):         # appli neuve : son propre code fait foi
            (racine / x).unlink(missing_ok=True)
        shutil.rmtree(racine / "maj_code", ignore_errors=True)
    _poser_code(racine)
    sys.path.insert(0, str(racine))
    os.chdir(racine)
    import uvicorn
    from mapgab.serveur import app
    from mapgab import lien_mobile
    s = _port()
    port, cle = s.getsockname()[1], secrets.token_urlsafe(32)
    srv = uvicorn.Server(uvicorn.Config(Porte(app, cle, port), log_level="warning", lifespan="on"))
    srv.install_signal_handlers = lambda: None
    threading.Thread(target=srv.run, kwargs={"sockets": [s]}, daemon=True).start()
    while not srv.started:
        time.sleep(0.05)
        if time.time() - t0 > 180:
            raise RuntimeError("le moteur ne répond pas")
    lien_mobile.demarrer_telephone()
    (racine / "maj_code_essai.json").unlink(missing_ok=True)               # le nouveau code démarre : adopté
    ETAT.update(adresse=f"http://127.0.0.1:{port}/?cle={cle}", serveur=srv)
    print(f"MapGab prêt en {time.time() - t0:.1f} s")
    return ETAT["adresse"]


def occupe():
    from mapgab.serveur import DIAG
    return bool(DIAG.fichier)


def arreter():
    from mapgab.serveur import DIAG
    DIAG.deconnecter()                                                     # le log en cours est fermé proprement
