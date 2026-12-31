"""MapGab mobile : l'APK distribuée par GitHub, et la preuve que c'est bien la nôtre.

Deux verrous indépendants :
* Android n'installe une mise à jour que si elle est signée par la même clé que l'appli déjà installée. Cette clé
  (signature_apk.jks) reste sur le poste source, comme celle des versions de MapGab.
* mobile/apk.json contient l'empreinte de l'APK et fait partie de la liste signée de MapGab (signature_version.json) : le PC
  contrôle l'APK téléchargée avant de la donner, et le téléphone ne propose une nouvelle version que si cette liste est bonne.
"""
import hashlib
import json
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
FICHE = RACINE / "mobile" / "apk.json"
LOCALE = RACINE / "mobile_apk" / "MapGab-Mobile.apk"           # poste source : APK signée, prête à publier
DEPOT, BALISE, NOM = "gabynox11/mapgab", "mobile", "MapGab-Mobile.apk"
LIEN = f"https://github.com/{DEPOT}/releases/download/{BALISE}/"
BRUT = f"https://raw.githubusercontent.com/{DEPOT}/main/"
TAILLE_MAX = 300 * 1024 * 1024


A_SIGNER = RACINE / "mobile_apk" / "empreinte_a_signer.txt"
PORT_DON, DUREE_DON = 47862, 1200
DON = {"serveur": None, "adresse": "", "fin": 0.0, "etape": ""}


class ApkRefusee(Exception):
    pass


def _valide(f):
    ok = (isinstance(f, dict) and re.fullmatch(r"\d+(\.\d+){1,3}", str(f.get("version"))) and isinstance(f.get("code"), int)
          and re.fullmatch(r"[0-9a-f]{64}", str(f.get("sha256"))))
    return f if ok else None


def fiche():
    try:
        return _valide(json.loads(FICHE.read_text(encoding="utf-8-sig")))
    except Exception:  # noqa
        return None


def nom_version(f):
    return f"MapGab-Mobile-{f['version']}.apk"


def _lire(url, maxi, delai=60):
    req = urllib.request.Request(url, headers={"User-Agent": "MapGab"})
    with urllib.request.urlopen(req, timeout=delai) as r:
        b = r.read(maxi + 1)
    if len(b) > maxi:
        raise ApkRefusee("fichier trop gros")
    return b


def telecharger(dossier=None, avance=None):
    """Télécharge l'APK de la version connue, vérifie son empreinte, la range dans Téléchargements. Rend le chemin."""
    f = fiche()
    if not f:
        raise ApkRefusee("MapGab mobile n'est pas encore publié")
    b = LOCALE.read_bytes() if LOCALE.exists() else b""         # poste source : déjà ici
    if hashlib.sha256(b).hexdigest() != f["sha256"]:
        b = _lire(LIEN + nom_version(f), TAILLE_MAX, 120)
    if hashlib.sha256(b).hexdigest() != f["sha256"]:
        raise ApkRefusee("Le fichier reçu n'est pas celui que MapGab a signé : il n'a pas été gardé")
    d = Path(dossier) if dossier else Path.home() / "Downloads"
    d.mkdir(parents=True, exist_ok=True)
    p = d / nom_version(f)
    t = p.with_suffix(".tmp")
    t.write_bytes(b)
    os.replace(t, p)
    return p


def signee_ici():
    """Fiche de l'APK signée présente sur ce PC (poste source), sinon None."""
    f = fiche()
    return f if f and LOCALE.exists() and LOCALE.stat().st_size == json.loads(FICHE.read_text(encoding="utf-8-sig")).get("taille") else None


def a_signer():
    """Poste source : version construite qui attend encore sa signature, sinon None."""
    if not (RACINE / "poste_source.txt").exists() or not A_SIGNER.exists():
        return None
    try:
        v = json.loads((RACINE / "mobile" / "version.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    f = signee_ici()
    return None if f and f["code"] >= v["code"] and LOCALE.stat().st_mtime >= A_SIGNER.stat().st_mtime else str(v["nom"])


def signer_ici():
    """Bouton « Préparer » : lance mobile/signer.ps1 sur le poste source. La clé reste dans ses fichiers, MapGab ne la lit pas."""
    if not a_signer():
        raise ApkRefusee("Rien à signer sur ce PC")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(RACINE / "mobile" / "signer.ps1")],
                       capture_output=True, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    t = r.stdout.decode("utf-8", "replace") if b"\xc3" in r.stdout else r.stdout.decode("cp850", "replace")
    if r.returncode or a_signer():
        l = [x.strip() for x in (t + "\n" + r.stderr.decode("cp850", "replace")).splitlines() if x.strip()]
        raise ApkRefusee("La signature n'a pas abouti : " + (l[-1][:300] if l else "aucun message"))
    return fiche()["version"]


# ---- don direct au téléphone, par le réseau local, sans passer par Internet --------------------------------------------
_PAGE = """<!DOCTYPE html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MapGab mobile</title>
<style>body{margin:0;background:#0D1320;color:#E7ECF5;font:17px/1.5 system-ui,sans-serif;padding:32px 22px;max-width:520px}b{color:#5DB8FF}
a{display:block;text-align:center;background:#5DB8FF;color:#0D1320;font-weight:700;text-decoration:none;border-radius:12px;padding:16px;margin:22px 0}li{margin:8px 0}</style>
<h1>Map<b>Gab</b> mobile VERSION</h1><p>Le téléchargement démarre tout seul. Sinon, touche ici :</p><a href="LIEN">Télécharger MapGab mobile</a>
<ol><li>Ouvre le fichier reçu (en haut de l'écran, ou dans Téléchargements).</li><li>Si le téléphone le demande, autorise l'installation depuis ce navigateur.</li>
<li>Ouvre MapGab, touche « Scanner le QR code du PC » et vise le deuxième QR code.</li></ol>
<script>setTimeout(function(){location.href="LIEN"},600)</script></html>"""


def _adresse_pc():
    from .lien_mobile import _adresses_locales
    import socket
    try:                                                         # la carte réseau vraiment utilisée, pas celles des machines virtuelles
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            a = s.getsockname()[0]
            if a in _adresses_locales():
                return a
    except OSError:
        pass
    l = _adresses_locales()
    return l[0] if l else None


def donner(port=PORT_DON):
    """Ouvre pour 20 minutes une adresse secrète, sur le réseau local seulement, qui ne donne que l'APK signée. Rend l'adresse."""
    import ipaddress
    f = signee_ici()
    if not f:
        raise ApkRefusee("Pas d'APK signée sur ce PC")
    octets = LOCALE.read_bytes()
    if hashlib.sha256(octets).hexdigest() != f["sha256"]:
        raise ApkRefusee("L'APK de ce PC a été modifiée : elle n'est pas donnée")
    ip = _adresse_pc()
    if not ip:
        raise ApkRefusee("Ce PC n'est sur aucun réseau : relie-le au Wi-Fi ou au partage de connexion du téléphone")
    fermer_don()
    cle = secrets.token_urlsafe(9)
    nom = nom_version(f)

    class Reponse(BaseHTTPRequestHandler):
        server_version, sys_version, timeout = "MapGab", "", 60

        def log_message(self, *a):
            pass

        def do_HEAD(self):
            self.do_GET(corps=False)

        def do_GET(self, corps=True):
            if not ipaddress.ip_address(self.client_address[0]).is_private or time.time() > DON["fin"]:
                return self.send_error(403)
            if self.path == f"/{cle}":
                DON["etape"] = DON["etape"] or "ouvert"
                b, type_ = _PAGE.replace("VERSION", f["version"]).replace("LIEN", f"/{cle}/{nom}").encode(), "text/html; charset=utf-8"
            elif self.path == f"/{cle}/{nom}":
                b, type_ = octets, "application/vnd.android.package-archive"
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", type_)
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            if b is octets:
                self.send_header("Content-Disposition", f'attachment; filename="{nom}"')
            self.end_headers()
            if not corps:
                return
            if b is octets:
                DON["etape"] = "envoi"
            try:
                for i in range(0, len(b), 1 << 18):
                    self.wfile.write(b[i:i + (1 << 18)])
                if b is octets:
                    DON["etape"] = "recu"
            except OSError:                                      # téléchargement annulé ou repris autrement par le téléphone
                pass

    ThreadingHTTPServer.allow_reuse_address = os.name != "nt"    # Windows laisserait sinon deux programmes sur le même port
    try:
        srv = ThreadingHTTPServer((ip, port), Reponse)
    except OSError:                                              # port pris par un autre logiciel
        srv = ThreadingHTTPServer((ip, 0), Reponse)
    srv.daemon_threads, srv.block_on_close = True, False
    DON.update(serveur=srv, adresse=f"http://{ip}:{srv.server_address[1]}/{cle}", fin=time.time() + DUREE_DON, etape="")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    t = threading.Timer(DUREE_DON, lambda: DON["serveur"] is srv and fermer_don())
    t.daemon = True
    t.start()
    return DON["adresse"]


def fermer_don():
    s, DON["serveur"] = DON["serveur"], None
    DON["adresse"] = ""
    if s:
        s.shutdown()                                             # fermé pour de bon avant d'en rouvrir un autre
        s.server_close()


def nouvelle_version(code_actuel):
    """Téléphone : version plus récente publiée ET signée par le poste source, sinon None."""
    from . import maj, signature as SG
    m = json.loads(_lire(BRUT + maj.MANIFESTE, 5_000_000, 15))
    b = _lire(BRUT + "mobile/apk.json", 10_000, 15)
    if not SG.controler_manifeste(m, maj.CLE_PUBLIQUE) or (m.get("fichiers") or {}).get("mobile/apk.json") != SG.empreinte(b):
        return None
    f = _valide(json.loads(b.decode("utf-8-sig")))
    return {"version": f["version"], "code": f["code"], "sha256": f["sha256"], "url": LIEN + nom_version(f)} if f and f["code"] > int(code_actuel) else None


def publier(api, jeton, journal=print):
    """Poste source : met l'APK signée dans les versions de GitHub avant d'annoncer sa fiche. Vrai si tout est en ligne."""
    f = fiche()
    if not f:
        return True                                              # pas encore de version mobile : rien à faire
    base = f"/repos/{DEPOT}/releases"
    try:
        r = api(f"{base}/tags/{BALISE}", jeton=jeton)
    except Exception as e:  # noqa
        if getattr(e, "code", None) != 404:
            raise
        r = None
    attendu = "sha256:" + f["sha256"]
    en_ligne = {a["name"]: a for a in (r or {}).get("assets", [])}
    if all(en_ligne.get(n, {}).get("digest") == attendu for n in (NOM, nom_version(f))):
        return True
    b = LOCALE.read_bytes() if LOCALE.exists() else b""
    if hashlib.sha256(b).hexdigest() != f["sha256"]:
        journal("MapGab mobile : l'APK signée de ce poste ne correspond pas à sa fiche, elle n'est pas publiée.", "attention")
        return False
    texte = ("MapGab pour téléphone Android (64 bits, Android 8 ou plus récent).\n\nTouche **MapGab-Mobile.apk** ci-dessous depuis le "
             "téléphone, puis ouvre le fichier pour l'installer.\n\nEmpreinte SHA-256 : `" + f["sha256"] + "`")
    if r is None:
        r = api(base, "POST", {"tag_name": BALISE, "name": "MapGab mobile", "body": texte, "make_latest": "false"}, jeton)
    for n in (nom_version(f), NOM):
        a = en_ligne.get(n)
        if a and a.get("digest") == attendu:
            continue
        if a:
            api(f"{base}/assets/{a['id']}", "DELETE", jeton=jeton)
        req = urllib.request.Request(f"https://uploads.github.com/repos/{DEPOT}/releases/{r['id']}/assets?name={n}", data=b, method="POST",
                                     headers={"Authorization": f"Bearer {jeton}", "Content-Type": "application/vnd.android.package-archive",
                                              "User-Agent": "MapGab"})
        with urllib.request.urlopen(req, timeout=900) as x:
            x.read()
    api(f"{base}/{r['id']}", "PATCH", {"body": texte}, jeton)
    journal(f"MapGab mobile {f['version']} mis en ligne sur GitHub", "ok")
    return True
