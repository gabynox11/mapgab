"""Lien direct entre MapGab PC et MapGab mobile, sur le même réseau (box de la maison ou partage de connexion du téléphone).

Rien ne passe par Internet ni par GitHub : cartos, logs et numéros de châssis restent entre le téléphone et le PC.

* Trouver : le PC demande sur le réseau « un MapGab mobile est là ? », le téléphone répond. C'est toujours le PC qui appelle :
  Windows n'a donc aucune autorisation de pare-feu à demander.
* Association, une seule fois : le PC affiche un QR code, le téléphone le scanne (sans caméra : un code à taper). Le code prouve
  aux deux qu'ils se parlent bien sans personne au milieu (il est lié au certificat du téléphone), puis le téléphone donne au
  PC une clé longue.
* Ensuite, tout est automatique et chiffré (TLS). Le PC refuse tout autre certificat que celui du téléphone associé.
* Échange des fichiers dans les deux sens. Rien n'est jamais effacé ni perdu : une version remplacée est gardée dans
  sauvegardes/synchro, et deux versions différentes du même fichier sont gardées toutes les deux.
* Ce que chacun a appris (historique des défauts, véhicules, formes, fiches de codes) est fusionné, pas remplacé.
"""
import datetime as dt
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import ssl
import subprocess
import threading
import time
import zlib
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import MOBILE
from .photos import est_photo

RACINE = Path(__file__).resolve().parent.parent
BIB = RACINE / "bibliotheque"
PORT_APPEL, PORT_LIEN = 47860, 47861
APPEL, FORMAT = b"MAPGAB-MOBILE?1", 1
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"          # sans I, O, 0, 1 : rien à confondre en recopiant
CODE_DUREE, CODE_ESSAIS = 600, 5
TAILLE_MAX = 32 * 1024 * 1024
# jamais échangé, où que ce soit : tout ce qui peut s'exécuter
PROGRAMMES = {".exe", ".dll", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".msi", ".msp", ".scr",
              ".pif", ".cpl", ".lnk", ".url", ".reg", ".inf", ".sys", ".drv", ".jar", ".apk", ".py", ".pyw", ".pyc", ".sh", ".html", ".htm", ".svg",
              ".iso", ".img", ".chm", ".tmp", ".part"}
DOSSIERS = {
    "fichiers": None,                          # une carto peut avoir n'importe quelle extension (« q2 », .OR1, .std…) : tout sauf les programmes
    "logs": {".csv", ".txt", ".tsv", ".log", ".json", ".xlsx", ".msl", ".mlg", ".zip", ".gz"},
    "logs_importes": {".csv", ".txt", ".tsv", ".log", ".json", ".xlsx", ".msl", ".mlg", ".zip", ".gz"},
    "profils": {".json"},
    "traces_mobile": {".txt"},                 # causes des plantages de l'appli, pour les réparer
}
# relevés WinOLS / ECM faits par le PC, essais et cartes prouvées par log : utiles des deux côtés, la version la plus récente gagne
SAVOIR = ("winols", "ecm", "essais", "profils_logs")
# mémoires fusionnées. True : ce qui est retiré d'un côté l'est aussi de l'autre (« Oublier » une voiture)
FUSION = {"historique_defauts.json": True, "vehicules.json": False, "formes_apprises.json": False, "reperes_appris.json": False, "codes_web.json": False}
MARQUE_QR = "MAPGAB-LIEN:"
_verrou = threading.RLock()
_journal = [lambda t, type_="info": print(t)]


def _dire(t, type_="diag"):
    _journal[0](t, type_)


# =============================================================================================================
# Commun : preuves, fichiers
# =============================================================================================================
def nouveau_code():
    return "-".join("".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(3))


def _normal(code):
    return re.sub(r"[^A-Z0-9]", "", str(code or "").upper())


def _cle(code, empreinte):
    """Clé tirée du code et du certificat vu : un intrus placé au milieu a un autre certificat, sa preuve sera fausse."""
    return hashlib.pbkdf2_hmac("sha256", _normal(code).encode(), b"mapgab-lien|" + empreinte.encode(), 200_000)


def _preuve(cle, qui, empreinte, alea):
    return hmac.new(cle, f"{qui}|{empreinte}|{alea}".encode(), hashlib.sha256).hexdigest()


def _lire(p, vide):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa
        return vide


def _ecrire(p, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_suffix(p.suffix + ".tmp")
    t.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(t, p)


def chemin_sur(rel):
    """Chemin local d'un fichier échangé, ou erreur : seulement les dossiers et les types prévus, jamais ailleurs."""
    rel = str(rel or "")
    morceaux = rel.split("/")
    if (len(morceaux) == 3 and morceaux[0] == "bibliotheque" and morceaux[1] in SAVOIR and morceaux[2].lower() != "reglages.json"
            and re.fullmatch(r"[\w() -][\w.() -]{0,150}\.json", morceaux[2])):
        p = BIB / morceaux[1] / morceaux[2]
        if p.resolve().parent != (BIB / morceaux[1]).resolve():
            raise ValueError(f"fichier refusé : {rel[:80]}")
        return p
    if (len(morceaux) < 2 or morceaux[0] not in DOSSIERS or "\\" in rel or len(rel) > 400
            or any(m in ("", ".", "..") or m.startswith(".") or m != m.strip() or m.endswith(".")
                   or re.search(r'[<>:"|?*\x00-\x1f]', m) for m in morceaux)
            or any(re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", m) for m in morceaux)
            or any(s.lower().strip() in PROGRAMMES for s in Path(morceaux[-1]).suffixes[-1:])
            or (DOSSIERS[morceaux[0]] is not None and Path(morceaux[-1]).suffix.lower() not in DOSSIERS[morceaux[0]])):
        raise ValueError(f"fichier refusé : {rel[:80]}")
    if est_photo(morceaux[-1]):
        raise ValueError(f"photo, pas une carto : {rel[:80]}")
    base = (RACINE / morceaux[0]).resolve()
    p = (RACINE / rel).resolve()
    if base not in p.parents:
        raise ValueError(f"fichier refusé : {rel[:80]}")
    return p


_EMPREINTES = {}


def _empreinte_fichier(p, st):
    k = str(p)
    c = _EMPREINTES.get(k)
    if c and c[0] == st.st_size and c[1] == st.st_mtime_ns:
        return c[2]
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    _EMPREINTES[k] = (st.st_size, st.st_mtime_ns, h.hexdigest())
    return h.hexdigest()


def _en_cours():
    try:
        from .serveur import DIAG
        return Path(DIAG.fichier.name).resolve() if DIAG.fichier else None
    except Exception:  # noqa
        return None


def inventaire():
    """{chemin: empreinte} de ce qui s'échange. Le log en cours d'écriture attend d'être fini."""
    out, occupe, t = {}, _en_cours(), time.time()
    for d in DOSSIERS:
        for ou, sous, noms in os.walk(RACINE / d):
            sous[:] = [s for s in sous if not s.startswith(".")]
            for n in noms:
                p = Path(ou) / n
                try:
                    rel = p.relative_to(RACINE).as_posix()
                    if chemin_sur(rel) == occupe:
                        continue
                    st = p.stat()
                    if st.st_size <= TAILLE_MAX and t - st.st_mtime > 1.5:       # pas un fichier encore en train d'être écrit
                        out[rel] = _empreinte_fichier(p, st)
                except (OSError, ValueError):
                    continue
    return out


def inventaire_savoir():
    """{chemin: [empreinte, date]} des relevés et essais."""
    out = {}
    for d in SAVOIR:
        for p in (BIB / d).glob("*.json"):
            rel = f"bibliotheque/{d}/{p.name}"
            try:
                chemin_sur(rel)
                st = p.stat()
                if st.st_size <= TAILLE_MAX:
                    out[rel] = [_empreinte_fichier(p, st), int(st.st_mtime)]
            except (OSError, ValueError):
                continue
    return out


def _canon(d):
    return hashlib.sha256(json.dumps(d, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def memoire(nom):
    d = _lire(BIB / nom, {})
    return d if isinstance(d, dict) else {}


def ecrire_memoire(nom, d, attendu):
    """Remplace une mémoire fusionnée, seulement si elle n'a pas bougé entre-temps (sinon : au prochain tour)."""
    if nom not in FUSION or not isinstance(d, dict):
        raise ValueError("mémoire inconnue")
    from .diag import historique
    with historique._verrou if nom == "historique_defauts.json" else _verrou:
        if _canon(memoire(nom)) != attendu:
            return False
        _ecrire(BIB / nom, d)
        return True


_RIEN = object()


def fusion(base, a, b, effacer=False):
    """Réunit deux versions parties d'une même base. Sans « effacer », rien de ce qu'un côté connaît ne disparaît."""
    if a is _RIEN or b is _RIEN:
        x = b if a is _RIEN else a
        return _RIEN if effacer and base is not _RIEN and x == base else x
    if a == b:
        return a
    if isinstance(a, dict) and isinstance(b, dict):
        base = base if isinstance(base, dict) else {}
        out = {}
        for k in [*a, *(k for k in b if k not in a)]:
            v = fusion(base.get(k, _RIEN), a.get(k, _RIEN), b.get(k, _RIEN), effacer)
            if v is not _RIEN:
                out[k] = v
        return out
    if isinstance(a, list) and isinstance(b, list):
        cle = lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False)  # noqa: E731
        ca, cb, c0 = {cle(x) for x in a}, {cle(x) for x in b}, {cle(x) for x in (base if isinstance(base, list) else [])}
        out = [x for x in a if not (effacer and cle(x) in c0 and cle(x) not in cb)]
        out += [x for x in b if cle(x) not in ca and not (effacer and cle(x) in c0)]
        return sorted(out, key=lambda x: str(x["date"])) if out and all(isinstance(x, dict) and "date" in x for x in out) else out
    return b if a == base else a


def recevoir(rel, octets, empreinte):
    """Pose un fichier reçu. L'ancienne version, s'il y en a une, est d'abord gardée dans sauvegardes/synchro."""
    p = chemin_sur(rel)
    if len(octets) > TAILLE_MAX or hashlib.sha256(octets).hexdigest() != empreinte:
        raise ValueError(f"{rel} : fichier abîmé pendant l'échange")
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        if p.read_bytes() == octets:
            return p
        g = RACINE / "sauvegardes" / "synchro" / f"{dt.datetime.now():%Y-%m-%d_%H%M%S}" / rel
        g.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, g)
    t = p.with_name(p.name + ".recu.tmp")
    t.write_bytes(octets)
    os.replace(t, p)
    if rel.startswith(("profils/", "bibliotheque/profils_logs/")):       # cartes identifiées sur l'autre appareil
        try:
            from .serveur import profil_recu
            profil_recu(p.stem)
        except Exception as e:  # noqa — l'échange continue
            print("profil reçu :", type(e).__name__, e)
    return p


def reunir_profils(p, autre):
    """Le même profil complété sur les deux appareils : chaque carte identifiée est gardée. À désaccord, la version d'ici reste.
    Rend le contenu réuni, ou None si l'un des deux n'est pas un profil."""
    from . import profils as P
    try:
        a, b = json.loads(p.read_text(encoding="utf-8")), json.loads(autre)
        r = {**b, **a, "moteur": {**b.get("moteur", {}), **a.get("moteur", {})}, "cartes": {**b.get("cartes", {}), **a.get("cartes", {})}}
        for role, x in a.get("cartes", {}).items():
            y = b.get("cartes", {}).get(role)
            if not x and y:
                r["cartes"][role] = y
            elif role in P.ROLES and P.ROLES[role][1] and isinstance(x, list) and isinstance(y, list):
                vus = {str(v).lower() for v in x}
                r["cartes"][role] = x + [v for v in y if str(v).lower() not in vus]
        return json.dumps(r, ensure_ascii=False, indent=1).encode()
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def deplacer(de, vers, empreinte):
    """Un fichier rangé ailleurs par l'autre appareil (« origine » ↔ « modifiees ») est rangé pareil ici."""
    a, b = chemin_sur(de), chemin_sur(vers)
    if not a.is_file() or b.exists() or hashlib.sha256(a.read_bytes()).hexdigest() != empreinte:
        return False
    b.parent.mkdir(parents=True, exist_ok=True)
    os.replace(a, b)
    return True


# =============================================================================================================
# Côté téléphone : répond au PC associé
# =============================================================================================================
LIEN_F = BIB / "lien_pc.json"              # PC associés (la clé n'est gardée que sous forme d'empreinte)
CERT_F, SECRET_F = BIB / "lien_certificat.pem", BIB / "lien_secret.pem"
TEL = {"carto": None, "indice": "", "code": None, "fin": 0, "essais": 0, "empreinte": "", "pc": {}, "adresse": ""}


def _certificat():
    """Certificat propre à ce téléphone, fabriqué une fois. Son secret ne quitte jamais le dossier privé de l'appli."""
    if not (CERT_F.exists() and SECRET_F.exists()):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
        k = ec.generate_private_key(ec.SECP256R1())
        nom = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "MapGab mobile")])
        j = dt.datetime(2026, 1, 1)
        c = (x509.CertificateBuilder().subject_name(nom).issuer_name(nom).public_key(k.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(j).not_valid_after(j + dt.timedelta(days=36500))
             .sign(k, hashes.SHA256()))
        BIB.mkdir(parents=True, exist_ok=True)
        SECRET_F.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        CERT_F.write_bytes(c.public_bytes(serialization.Encoding.PEM))
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(CERT_F.read_text())).hexdigest()


def _infos():
    try:
        return json.loads(os.environ.get("MAPGAB_MOBILE") or "{}")
    except ValueError:
        return {}


lien = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)      # serveur à part : le PC n'a accès qu'à ces quelques adresses


def _pc(req: Request):
    """Le PC associé qui appelle, sinon refus. Les adresses venant d'Internet sont refusées avant tout."""
    if not ipaddress.ip_address(req.client.host).is_private:
        raise HTTPException(403, "réseau local seulement")
    j = hashlib.sha256((req.headers.get("x-mapgab") or "").encode()).hexdigest()
    for i, pc in _lire(LIEN_F, {}).items():
        if hmac.compare_digest(j, pc.get("cle", "")):
            TEL["pc"][i] = time.time()
            return i
    raise HTTPException(401, "PC non associé")


class Association(BaseModel):
    nom: str
    alea: str
    preuve: str


@lien.post("/association")
def _association(a: Association, req: Request):
    if not ipaddress.ip_address(req.client.host).is_private:
        raise HTTPException(403, "réseau local seulement")
    with _verrou:
        if not TEL["code"] or time.time() > TEL["fin"]:
            raise HTTPException(409, "Le téléphone n'attend pas d'association : touche « PC » dans MapGab mobile")
        TEL["essais"] += 1
        if TEL["essais"] > CODE_ESSAIS:
            TEL["code"] = None
            raise HTTPException(429, "Trop d'essais : demande un nouveau code sur le téléphone")
        k = _cle(TEL["code"], TEL["empreinte"])
        if not hmac.compare_digest(a.preuve, _preuve(k, "pc", TEL["empreinte"], a.alea)):
            raise HTTPException(401, "Ce n'est pas le bon code")
        TEL["code"] = None                                          # un code ne sert qu'une fois
        i, cle = secrets.token_hex(8), secrets.token_urlsafe(32)
        d = _lire(LIEN_F, {})
        d[i] = {"nom": re.sub(r"[^\w .()-]", "", a.nom)[:40] or "PC", "cle": hashlib.sha256(cle.encode()).hexdigest(),
                "date": f"{dt.datetime.now():%d/%m/%Y}"}
        _ecrire(LIEN_F, d)
        TEL["pc"][i] = time.time()
    _dire(f"PC associé : {d[i]['nom']}. Les échanges se font maintenant tout seuls.", "ok")
    return {"cle": cle, "preuve": _preuve(k, "tel", TEL["empreinte"], a.alea), "nom": _infos().get("telephone", "Téléphone")}


def _resume_direct():
    from .serveur import DIAG, S
    return {"connecte": DIAG.session is not None, "enregistrement": Path(DIAG.fichier.name).name if DIAG.fichier else None, "carto": S.nom}


@lien.get("/etat")
def _etat_tel(req: Request, carto: str = ""):
    _pc(req)
    from . import maj_mobile, replique
    TEL["carto"] = carto[:200] or None                              # la carto ouverte sur le PC, proposée ici
    return {"format": FORMAT, "nom": _infos().get("telephone", "Téléphone"), "version": _infos().get("version", ""), "code": int(_infos().get("code") or 0), "code_seul": 1, "memoire_pc": replique.DEMARRE, "memoire_accord": replique.fiche().get("accord"), "attend": bool(maj_mobile.avis()),
            "code_date": _lire(RACINE / "code_mobile.json", {}).get("date", ""), **_resume_direct()}


@lien.get("/liste")
def _liste_tel(req: Request):
    _pc(req)
    return inventaire()


@lien.get("/savoir")
def _savoir_tel(req: Request):
    _pc(req)
    return {"fichiers": inventaire_savoir(), "memoires": {n: _canon(memoire(n)) for n in FUSION}}


@lien.get("/memoire")
def _memoire_tel(nom: str, req: Request):
    _pc(req)
    if nom not in FUSION:
        raise HTTPException(400, "mémoire inconnue")
    return memoire(nom)


class Memoire(BaseModel):
    nom: str
    attendu: str
    contenu: dict


@lien.put("/memoire")
def _memoire_prendre(m: Memoire, req: Request):
    _pc(req)
    try:
        return {"ok": ecrire_memoire(m.nom, m.contenu, m.attendu)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@lien.put("/version")
async def _version_prendre(version: str, code: int, h: str, req: Request):
    """Nouvelle version de MapGab mobile envoyée par le PC associé. Android contrôle la signature à l'installation."""
    from . import apk, maj_mobile
    _pc(req)
    if int(req.headers.get("content-length") or apk.TAILLE_MAX + 1) > apk.TAILLE_MAX:
        raise HTTPException(413, "fichier trop gros")
    b = await req.body()
    try:
        return {"ok": maj_mobile.recevoir(b, version, code, h)}
    except (OSError, ValueError) as e:
        raise HTTPException(400, str(e))


@lien.post("/code")
async def _code_controler(req: Request):
    """Liste signée du code du PC : rend les fichiers qui manquent ici."""
    from . import code_mobile
    _pc(req)
    b = await req.body()
    if len(b) > 5_000_000:
        raise HTTPException(413, "liste trop grosse")
    try:
        return {"manque": code_mobile.controler(json.loads(b))}
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(400, str(e))


@lien.put("/code")
async def _code_prendre(req: Request):
    from . import code_mobile
    _pc(req)
    if int(req.headers.get("content-length") or code_mobile.TAILLE_MAX + 1) > code_mobile.TAILLE_MAX:
        raise HTTPException(413, "mise à jour trop grosse")
    b = await req.body()
    try:
        import io
        import zipfile
        with zipfile.ZipFile(io.BytesIO(b)) as z:
            m = json.loads(z.read("version.json"))
        return {"n": code_mobile.recevoir(m, b)}
    except (ValueError, KeyError, TypeError, SyntaxError, zipfile.BadZipFile, OSError) as e:
        raise HTTPException(400, str(e))


def _memoire_faire(f, *a):
    try:
        return f(*a)
    except (OSError, ValueError, KeyError, TypeError, zlib.error, sqlite3.Error) as e:
        raise HTTPException(400, str(e))


@lien.get("/memoire_pc")
def _memoire_pc(req: Request):
    from . import replique
    _pc(req)
    return _memoire_faire(replique.etat_tel)


class Proposition(BaseModel):
    octets: int


@lien.post("/memoire_pc/proposer")
def _memoire_pc_proposer(p: Proposition, req: Request):
    from . import replique
    _pc(req)
    _memoire_faire(replique.proposer, p.octets)
    return {"ok": True}


class DebutMemoire(BaseModel):
    total: int
    reste: int
    octets: int = 0


@lien.post("/memoire_pc/debut")
def _memoire_pc_debut(p: DebutMemoire, req: Request):
    from . import replique
    _pc(req)
    _memoire_faire(replique.debut, p.total, p.reste, p.octets)
    return {"ok": True}


@lien.put("/memoire_pc/bloc")
async def _memoire_pc_bloc(t: str, n: int, h: str, req: Request):
    from starlette.concurrency import run_in_threadpool

    from . import replique
    _pc(req)
    if int(req.headers.get("content-length") or replique.TAILLE_BLOC + 1) > replique.TAILLE_BLOC:
        raise HTTPException(413, "bloc trop gros")
    b = await req.body()
    await run_in_threadpool(_memoire_faire, replique.recevoir, t, n, h, b)
    return {"ok": True}


class FinMemoire(BaseModel):
    cles: list


@lien.post("/memoire_pc/fin")
def _memoire_pc_fin(p: FinMemoire, req: Request):
    from . import replique
    _pc(req)
    return _memoire_faire(replique.fin, p.cles)


class Deplacement(BaseModel):
    de: str
    vers: str
    empreinte: str


@lien.post("/deplacer")
def _deplacer_tel(d: Deplacement, req: Request):
    _pc(req)
    try:
        return {"ok": deplacer(d.de, d.vers, d.empreinte)}
    except (OSError, ValueError) as e:
        raise HTTPException(400, str(e))


@lien.get("/fichier")
def _donner(p: str, req: Request):
    _pc(req)
    try:
        c = chemin_sur(p)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not c.is_file():
        raise HTTPException(404, "fichier absent")
    return FileResponse(c, media_type="application/octet-stream")


@lien.put("/fichier")
async def _prendre(p: str, h: str, req: Request):
    _pc(req)
    if int(req.headers.get("content-length") or TAILLE_MAX + 1) > TAILLE_MAX:
        raise HTTPException(413, "fichier trop gros")
    b = await req.body()
    try:
        recevoir(p, b, h)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@lien.get("/direct/etat")
def _direct_etat(req: Request):
    _pc(req)
    from .serveur import DIAG
    e = DIAG.etat()
    e.pop("ident", None)
    return {**e, "ident": DIAG.ident}


@lien.get("/direct")
def _direct(req: Request, depuis: float = 0.0):
    _pc(req)
    from .serveur import DIAG
    return DIAG.lecture(depuis)


class OrdreLog(BaseModel):
    nom: str = ""


@lien.post("/log/{geste}")
def _log_a_distance(geste: str, o: OrdreLog, req: Request):
    """Démarrer ou arrêter un enregistrement depuis le PC. Rien d'autre ne se commande à distance."""
    _pc(req)
    from .serveur import DIAG
    if geste == "demarrer" and DIAG.session is not None:
        return {"fichier": DIAG.demarrer_log(o.nom)}
    if geste == "arreter":
        DIAG.arreter_log()
        return {"ok": True}
    raise HTTPException(400, "Le téléphone n'est pas connecté à la voiture")


def _repondre_appels():
    """« Un MapGab mobile est là ? » : le nom du téléphone n'est donné que pendant une association."""
    while True:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.bind(("0.0.0.0", PORT_APPEL))
            while True:
                b, qui = s.recvfrom(256)
                if b != APPEL or not ipaddress.ip_address(qui[0]).is_private:
                    continue
                ouvert = bool(TEL["code"]) and time.time() < TEL["fin"]
                r = {"mapgab": FORMAT, "id": TEL["empreinte"][:16], "port": TEL["port"], "association": ouvert, "indice": TEL["indice"] if ouvert else ""}
                if ouvert:
                    r["nom"] = _infos().get("telephone", "Téléphone")
                s.sendto(json.dumps(r).encode(), qui)
        except OSError as e:
            print("appels du réseau :", e)
            time.sleep(5)


def demarrer_telephone(port=PORT_LIEN, hote="0.0.0.0"):
    import uvicorn
    from .serveur import S
    _journal[0] = lambda t, type_="diag": S.log(t, type_)
    TEL["empreinte"], TEL["port"] = _certificat(), port
    srv = uvicorn.Server(uvicorn.Config(lien, host=hote, port=port, log_level="warning", ssl_certfile=str(CERT_F),
                                        ssl_keyfile=str(SECRET_F), server_header=False))
    srv.install_signal_handlers = lambda: None
    threading.Thread(target=srv.run, daemon=True).start()
    threading.Thread(target=_repondre_appels, daemon=True).start()
    return srv


# =============================================================================================================
# Côté PC : cherche le téléphone, échange tout seul
# =============================================================================================================
TELS_F = BIB / "telephones.json"           # téléphones associés : certificat attendu et clé
PC = {"qr": None, "qr_fin": 0.0, "carto": None, "vus": {}, "lie": None, "etat": {}, "erreur": "", "chercher": 0.0, "derniere": "", "echanges": 0, "travail": ""}


class LienErreur(Exception):
    pass


class LienRefuse(LienErreur):
    pass


class Telephone:
    """Liaison chiffrée vers UN téléphone précis : son certificat est contrôlé avant d'envoyer quoi que ce soit."""

    def __init__(self, ip, port, empreinte="", cle="", delai=8):
        self.ip, self.port, self.empreinte, self.cle, self.delai, self.c = ip, port, empreinte, cle, delai, None

    def _ouvrir(self):
        x = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        x.check_hostname, x.verify_mode = False, ssl.CERT_NONE         # remplacé par un contrôle plus strict, juste dessous
        x.minimum_version = ssl.TLSVersion.TLSv1_2
        c = http.client.HTTPSConnection(self.ip, self.port, timeout=self.delai, context=x)
        c.connect()
        vu = hashlib.sha256(c.sock.getpeercert(binary_form=True)).hexdigest()
        if self.empreinte and not hmac.compare_digest(vu, self.empreinte):
            c.close()
            raise LienRefuse("cet appareil n'est pas le téléphone associé")
        self.empreinte, self.c = vu, c

    def fermer(self):
        if self.c:
            self.c.close()
        self.c = None

    def demander(self, methode, chemin, corps=None, brut=False):
        if isinstance(corps, dict):
            corps, type_ = json.dumps(corps).encode(), "application/json"
        else:
            type_ = "application/octet-stream"
        for essai in range(2):
            neuf = self.c is None
            try:
                if neuf:
                    self._ouvrir()
                self.c.request(methode, chemin, body=corps, headers={"X-MapGab": self.cle, "Content-Type": type_})
                r = self.c.getresponse()
                b = r.read()
                break
            except (OSError, http.client.HTTPException) as e:
                self.fermer()
                if neuf or essai:
                    raise LienErreur(f"téléphone injoignable ({type(e).__name__})")
        if r.status >= 400:
            try:
                m = json.loads(b).get("detail")
            except Exception:  # noqa
                m = f"code {r.status}"
            raise (LienRefuse if r.status in (401, 403) else LienErreur)(str(m))
        return b if brut else json.loads(b)


def _adresses_locales():
    out = set()
    try:
        out |= {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        pass
    try:                                                                # la route habituelle (aucun paquet n'est envoyé)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            out.add(s.getsockname()[0])
    except OSError:
        pass
    return [a for a in out if ipaddress.ip_address(a).is_private and not a.startswith("127.")]


def appeler(large=False, attente=0.7, port=PORT_APPEL, extra=()):
    """Demande qui est là. large : en plus de l'appel général, chaque adresse du réseau (box qui bloquent l'appel général)."""
    vus = {}
    cibles = {"255.255.255.255", *extra}
    for a in _adresses_locales():
        r = ipaddress.ip_network(a + "/24", strict=False)
        cibles.add(str(r.broadcast_address))
        if large:
            cibles |= {str(x) for x in r.hosts()}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(0.1)
        for c in cibles:
            try:
                s.sendto(APPEL, (c, port))
            except OSError:
                pass
        fin = time.time() + attente
        while time.time() < fin:
            try:
                b, qui = s.recvfrom(1024)
                r = json.loads(b)
                if r.get("mapgab") == FORMAT and re.fullmatch(r"[0-9a-f]{16}", str(r.get("id"))):
                    vus[r["id"]] = {"ip": qui[0], "port": int(r["port"]), "association": bool(r.get("association")), "indice": str(r.get("indice") or "")[:16],
                                    "nom": str(r.get("nom") or "")[:40]}
            except (OSError, ValueError, KeyError, TypeError):          # Windows signale aussi les adresses vides par une erreur
                continue
    return vus


def _indice(code):
    """Dit au PC quel téléphone a scanné SON code, sans rien révéler du code (130 bits tirés au sort)."""
    return hashlib.sha256(b"mapgab-indice|" + _normal(code).encode()).hexdigest()[:16]


def _attendre_scan(code):
    """Tant que le QR code est affiché : dès qu'un téléphone l'a scanné, l'association se fait toute seule."""
    n = 0
    while PC["qr"] == code and time.time() < PC["qr_fin"]:
        n += 1
        vus = {i: v for i, v in appeler(large=n % 4 == 0, attente=0.8).items() if v["association"] and v.get("indice") == _indice(code)}
        if vus:
            try:
                associer(code, vus)
                PC["qr"] = None
                return
            except (LienErreur, OSError) as e:
                PC["erreur"] = str(e)
        time.sleep(0.7)


def associer(code, vus=None):
    """Une seule fois : prouve le code au téléphone, vérifie que lui aussi le connaît, garde sa clé."""
    if vus is None:
        if len(_normal(code)) != 12:
            raise LienErreur("Le code compte 12 lettres et chiffres")
        for large in (False, True):
            vus = {i: v for i, v in appeler(large, 1.2).items() if v["association"]}
            if vus:
                break
    if not vus:
        raise LienErreur("Aucun téléphone trouvé. Vérifie que le PC et le téléphone sont sur le même réseau et que le code est affiché sur le téléphone")
    derniere = None
    for v in vus.values():
        t = Telephone(v["ip"], v["port"])
        try:
            t._ouvrir()
            k, alea = _cle(code, t.empreinte), secrets.token_hex(16)
            r = t.demander("POST", "/association", {"nom": socket.gethostname(), "alea": alea, "preuve": _preuve(k, "pc", t.empreinte, alea)})
            if not hmac.compare_digest(str(r.get("preuve")), _preuve(k, "tel", t.empreinte, alea)):
                raise LienRefuse("cet appareil n'a pas prouvé qu'il affiche ce code")
            with _verrou:
                d = _lire(TELS_F, {})
                d[t.empreinte[:16]] = {"nom": r["nom"][:40], "empreinte": t.empreinte, "cle": r["cle"], "ip": v["ip"], "port": v["port"],
                                       "date": f"{dt.datetime.now():%d/%m/%Y}"}
                _ecrire(TELS_F, d)
            _dire(f"Téléphone associé : {r['nom']}. Il sera reconnu tout seul dès qu'il est sur le même réseau.", "ok")
            return r["nom"]
        except (LienErreur, OSError) as e:
            derniere = e
        finally:
            t.fermer()
    raise LienErreur(str(derniere))


def _marquer(rel):
    """« carto.bin » → « carto (téléphone).bin »"""
    p = Path(rel)
    return (p.parent / f"{p.stem} (téléphone){p.suffix}").as_posix()


def synchroniser(tel, ident):
    """Un tour d'échange. Rend (reçus, envoyés). « commun » : dernière version que les deux avaient."""
    f = BIB / f"synchro_{ident}.json"
    commun, ici, la_bas = _lire(f, {}), inventaire(), tel.demander("GET", "/liste")
    recus, envoyes, change, fautes = [], [], False, []

    def tirer(rel, dest=None):
        recevoir(dest or rel, tel.demander("GET", "/fichier?p=" + quote(rel), brut=True), la_bas[rel])
        recus.append(dest or rel)

    def pousser(rel):
        tel.demander("PUT", f"/fichier?p={quote(rel)}&h={ici[rel]}", chemin_sur(rel).read_bytes())
        envoyes.append(rel)
    # rangé ailleurs d'un côté (même nom, même contenu) : rangé pareil de l'autre, au lieu de laisser un double
    for cote, autre in ((ici, la_bas), (la_bas, ici)):
        for vers in [r for r in cote if r not in autre and r not in commun]:
            de = next((r for r in autre if r not in cote and commun.get(r) == autre[r] == cote[vers] and Path(r).name == Path(vers).name), None)
            if not de:
                continue
            try:
                fait = deplacer(de, vers, cote[vers]) if autre is ici else tel.demander("POST", "/deplacer", {"de": de, "vers": vers, "empreinte": cote[vers]})["ok"]
            except (OSError, ValueError):
                fait = False
            if fait:
                autre[vers] = autre.pop(de)
                commun[vers], change = commun.pop(de), True
    a_faire = [r for r in sorted(set(ici) | set(la_bas)) if not est_photo(r) and (ici.get(r) != la_bas.get(r) or commun.get(r) != ici.get(r))]
    for n, rel in enumerate(a_faire):
        a, b, c = ici.get(rel), la_bas.get(rel), commun.get(rel)
        PC["travail"] = f"{n + 1}/{len(a_faire)}"
        try:
            chemin_sur(rel)
            if a == b:
                nouveau = a
            elif b is None:
                if c is not None:                                       # effacé exprès sur le téléphone : on n'efface rien ici, on ne renvoie pas
                    continue
                pousser(rel)
                nouveau = a
            elif a is None:
                if c is not None:
                    continue
                tirer(rel)
                nouveau = b
            elif c == a:
                tirer(rel)
                nouveau = b
            elif c == b:
                pousser(rel)
                nouveau = a
            else:                                                       # modifié des deux côtés : les deux versions sont gardées
                if c == f"{a}|{b}":
                    continue
                m = reunir_profils(chemin_sur(rel), tel.demander("GET", "/fichier?p=" + quote(rel), brut=True)) if rel.startswith("profils/") else None
                if m:                                                   # cartes identifiées de chaque côté : le profil a les deux
                    ici[rel] = hashlib.sha256(m).hexdigest()
                    recevoir(rel, m, ici[rel])
                    pousser(rel)
                    commun[rel], change = ici[rel], True
                    continue
                tirer(rel, _marquer(rel))
                nouveau = f"{a}|{b}"
            commun[rel] = nouveau
            change = True
            if n % 20 == 19:
                _ecrire(f, commun)
        except LienErreur as e:
            if "injoignable" in str(e) or isinstance(e, LienRefuse):
                _ecrire(f, commun)
                raise
            fautes.append(f"{rel} : {e}")
        except (OSError, ValueError) as e:                              # un fichier impossible n'arrête pas les autres
            fautes.append(f"{rel} : {e}")
    PC["travail"] = ""
    if change:
        _ecrire(f, commun)
    if fautes and PC.get("fautes") != fautes:
        _dire(f"Échange avec le téléphone : {len(fautes)} fichier(s) refusé(s), par exemple {fautes[0]}", "attention")
    PC["fautes"] = fautes
    return recus, envoyes


def synchroniser_savoir(tel, ident):
    """Relevés et essais : le plus récent des deux. Mémoires : fusionnées. Rend le nombre de changements."""
    f = BIB / f"synchro_{ident}_savoir.json"
    commun, n, change = _lire(f, {}), 0, False
    la_bas, ici = tel.demander("GET", "/savoir"), inventaire_savoir()
    for rel in sorted(set(ici) | set(la_bas["fichiers"])):
        a, b = ici.get(rel), la_bas["fichiers"].get(rel)
        try:
            chemin_sur(rel)
            if a and b and a[0] == b[0]:
                continue
            if b and (not a or b[1] > a[1]):
                recevoir(rel, tel.demander("GET", "/fichier?p=" + quote(rel), brut=True), b[0])
            else:
                tel.demander("PUT", f"/fichier?p={quote(rel)}&h={a[0]}", chemin_sur(rel).read_bytes())
            n += 1
        except (OSError, ValueError) as e:
            print("échange du savoir :", rel, e)
    for nom, effacer in FUSION.items():
        a = memoire(nom)
        ha, hb = _canon(a), la_bas["memoires"].get(nom)
        if hb is None:                                   # téléphone pas encore à jour : il ne connaît pas cette mémoire
            continue
        if ha == hb:
            if commun.get(nom) != a:
                commun[nom], change = a, True
            continue
        b = tel.demander("GET", "/memoire?nom=" + quote(nom))
        r = fusion(commun.get(nom, _RIEN), a, b, effacer)
        r = {} if r is _RIEN else r
        hr = _canon(r)
        if (hr == ha or ecrire_memoire(nom, r, ha)) and (
                hr == hb or tel.demander("PUT", "/memoire", {"nom": nom, "attendu": hb, "contenu": r}).get("ok")):
            commun[nom], change = r, True
            n += 1
    if change:
        _ecrire(f, commun)
    return n


def envoyer_version(tel, etat):
    """L'APK signée de ce PC est plus récente que celle du téléphone : il la reçoit et s'installe tout seul. Une fois par liaison."""
    from . import apk
    f = apk.signee_ici()
    if not f or not etat.get("code") or etat["code"] >= f["code"]:        # avant la 0.5, le téléphone ne sait pas la prendre
        return False
    b = apk.LOCALE.read_bytes()
    if hashlib.sha256(b).hexdigest() != f["sha256"]:
        return False
    t = Telephone(tel.ip, tel.port, tel.empreinte, tel.cle, delai=120)
    try:
        ok = t.demander("PUT", f"/version?version={quote(f['version'])}&code={f['code']}&h={f['sha256']}", b).get("ok")
    finally:
        t.fermer()
    if ok:
        _dire(f"MapGab mobile {f['version']} envoyé au téléphone : l'installation attend ton accord", "ok")
    return bool(ok)


def _boucle_pc():
    """Tant qu'aucun téléphone n'est associé, MapGab n'envoie rien sur le réseau."""
    tour = 0
    while True:
        tels = _lire(TELS_F, {})
        if not tels:
            PC["lie"] = None
            time.sleep(2)
            continue
        tour += 1
        vus = appeler(large=tour % 8 == 4, extra=[t["ip"] for t in tels.values()])
        i = next((i for i in vus if i in tels), None)
        if not i:
            time.sleep(2.5)
            continue
        t, v = tels[i], vus[i]
        tel = Telephone(v["ip"], v["port"], t["empreinte"], t["cle"])
        try:
            PC["etat"] = tel.demander("GET", "/etat")
            if v["ip"] != t["ip"]:
                with _verrou:
                    d = _lire(TELS_F, {})
                    if i in d:
                        d[i]["ip"] = v["ip"]
                        _ecrire(TELS_F, d)
            PC.update(lie=i, erreur="", nom=t["nom"], acces=(v["ip"], v["port"], t["empreinte"], t["cle"]))
            _dire(f"Téléphone trouvé sur le réseau : {t['nom']}", "ok")
            tour = 0
            prochain, enr, propose, code_vu = 0.0, None, None, False
            while i in _lire(TELS_F, {}):
                PC["etat"] = tel.demander("GET", "/etat?carto=" + quote(_carto_ouverte() or ""))
                if enr and not PC["etat"]["enregistrement"]:            # un log vient de finir : il arrive tout de suite
                    prochain = time.time() + 2
                enr = PC["etat"]["enregistrement"]
                d = PC["etat"].get("code_date") or ""
                if d and PC.get("code_date") not in (None, d):
                    _dire(f"{t['nom']} a redémarré avec sa mise à jour", "ok")
                PC["code_date"] = d or PC.get("code_date")
                from . import apk
                f = apk.signee_ici()                                    # rien tant que la signature n'est pas finie : on regarde à chaque tour
                if f and propose != f["sha256"]:
                    envoyer_version(tel, PC["etat"])
                    propose = f["sha256"]
                if not code_vu:                                         # MapGab PC redémarre quand son code change : une fois par liaison suffit
                    code_vu = True
                    from . import code_mobile
                    try:
                        n = code_mobile.envoyer(tel, PC["etat"])
                        if n:
                            _dire(f"Mise à jour envoyée à {t['nom']} ({n} fichier(s)) : elle attend ton accord sur le téléphone", "ok")
                    except LienErreur as e:
                        if "injoignable" in str(e):
                            raise
                        _dire(f"Mise à jour du téléphone impossible : {e}", "attention")
                    except (OSError, ValueError) as e:
                        print("code du téléphone :", e)
                if time.time() >= prochain:
                    r, e = synchroniser(tel, i)
                    if synchroniser_savoir(tel, i):
                        PC["derniere"] = f"{dt.datetime.now():%d/%m %H:%M}"
                    if r or e:
                        PC["echanges"] += len(r) + len(e)
                        PC["derniere"] = f"{dt.datetime.now():%d/%m %H:%M}"
                        _dire(f"Échange avec {t['nom']} : {len(r)} fichier(s) reçu(s), {len(e)} envoyé(s)"
                              + (f" (dont {Path((r or e)[-1]).name})" if r or e else ""), "ok")
                    prochain = time.time() + 5
                time.sleep(1)
        except LienRefuse as e:
            if PC["erreur"] != str(e):
                _dire(f"{t['nom']} refuse la liaison : {e}. Associe-le de nouveau.", "attention")
            PC["erreur"] = str(e)
            time.sleep(15)
        except LienErreur as e:
            PC["erreur"] = str(e)
            if PC["lie"]:
                _dire(f"{t['nom']} a quitté le réseau : l'échange reprendra tout seul à son retour", "diag")
        except Exception as e:  # noqa — la liaison ne s'arrête jamais sur une erreur
            print("lien mobile :", type(e).__name__, e)
            time.sleep(5)
        finally:
            tel.fermer()
            PC.update(lie=None, etat={}, travail="")


def _boucle_memoire():
    """La bibliothèque du PC part sur sa propre liaison : les logs et les fichiers n'attendent jamais derrière elle.
    Une seule vérification par démarrage (du PC ou du téléphone) : une fois à jour, plus rien ne circule pour elle."""
    from . import replique
    from .serveur import DIAG, _verrou_ecran
    dit, propose, fait = "", None, None
    while True:
        time.sleep(4)
        e = PC["etat"]
        seance = (PC["lie"], e.get("memoire_pc"))                       # change quand MapGab mobile redémarre
        if not PC["lie"] or not PC.get("acces") or not seance[1] or seance == fait:
            continue
        if e.get("memoire_accord") is False or e.get("memoire_accord") is None and seance == propose:
            continue                                                    # refusé, ou en attente de la réponse sur le téléphone
        tel = Telephone(*PC["acces"], delai=180)
        try:
            fini = replique.envoyer(tel, _dire, occupe=lambda: bool(DIAG.fichier) or bool(PC["etat"].get("enregistrement")) or _verrou_ecran.locked())
            dit, propose = "", seance
            if fini:
                fait = seance
        except LienErreur as e:
            if "injoignable" not in str(e) and dit != str(e):
                dit = str(e)
                _dire(f"Bibliothèque du téléphone : {e}", "attention")
            time.sleep(5 if "injoignable" in str(e) else 30)
        except Exception as e:  # noqa — jamais bloquant
            print("mémoire du téléphone :", type(e).__name__, e)
            time.sleep(60)
        finally:
            replique.PC["etat"] = ""
            tel.fermer()


def demarrer_pc(journal=None):
    if journal:
        _journal[0] = journal
    threading.Thread(target=_boucle_memoire, daemon=True).start()
    threading.Thread(target=_boucle_pc, daemon=True).start()


def _carto_ouverte():
    from .serveur import S
    return S.nom


_direct_local = threading.local()


def _tel_direct():
    a = PC.get("acces")
    t = getattr(_direct_local, "t", None)
    if t is None or (t.ip, t.port, t.empreinte, t.cle) != a:
        t = _direct_local.t = Telephone(*a, delai=3)
    return t


def voiture_du_telephone():
    """Vrai quand le téléphone est relié à la voiture : le tableau de bord du PC montre alors ses mesures en direct."""
    return bool(PC["lie"] and PC["etat"].get("connecte"))


def distant(chemin, corps=None):
    try:
        return _tel_direct().demander("GET" if corps is None else "POST", chemin, corps)
    except LienErreur as e:
        raise HTTPException(503, f"Le téléphone ne répond plus : {e}")


# =============================================================================================================
# Pour l'écran (PC et téléphone)
# =============================================================================================================
ecran = APIRouter()


@ecran.get("/api/mobile")
def etat():
    if MOBILE:
        ouvert = bool(TEL["code"]) and time.time() < TEL["fin"]
        present = any(time.time() - t < 12 for t in TEL["pc"].values())
        from . import maj_mobile, replique
        return {"role": "telephone", "maj": maj_mobile.ETAT, "avis": maj_mobile.avis(), "memoire": replique.ecran(), "droits": maj_mobile.droits(), "code_date": _lire(RACINE / "code_mobile.json", {}).get("date", ""), **_infos(), "carto_autre": TEL["carto"] if present else None, "scanne": ouvert and bool(TEL["indice"]), "code": TEL["code"] if ouvert else None, "reste": max(0, int(TEL["fin"] - time.time())) if ouvert else 0,
                "associes": [{"id": i, "nom": p["nom"], "date": p["date"], "present": time.time() - TEL["pc"].get(i, 0) < 12} for i, p in _lire(LIEN_F, {}).items()]}
    from . import apk, replique
    return {"role": "pc", "memoire": {k: replique.PC[k] for k in ("etat", "fait", "total")}, "a_preparer": apk.a_signer(), "carto_autre": PC["etat"].get("carto"), "associes": [{"id": i, "nom": t["nom"], "date": t["date"], "present": i == PC["lie"]} for i, t in _lire(TELS_F, {}).items()],
            "erreur": PC["erreur"], "derniere": PC["derniere"], "travail": PC["travail"], "voiture": voiture_du_telephone(),
            "enregistrement": PC["etat"].get("enregistrement")}


@ecran.post("/api/mobile/code")
def donner_code():
    if not MOBILE:
        raise HTTPException(400, "Le code s'affiche sur le téléphone")
    with _verrou:
        TEL.update(code=nouveau_code(), fin=time.time() + CODE_DUREE, essais=0, indice="")
    return etat()


@ecran.post("/api/mobile/qr")
def donner_qr():
    """PC : le texte du QR code à scanner avec MapGab mobile. Un nouveau à chaque ouverture, valable 10 minutes, une seule fois."""
    if MOBILE:
        raise HTTPException(400, "Le QR code s'affiche sur le PC")
    code = "".join(secrets.choice(ALPHABET) for _ in range(26))
    PC.update(qr=code, qr_fin=time.time() + CODE_DUREE, erreur="")
    threading.Thread(target=_attendre_scan, args=(code,), daemon=True).start()
    return {"texte": MARQUE_QR + code}


@ecran.post("/api/mobile/qr/fermer")
def fermer_qr():
    PC["qr"] = None
    return {"ok": True}


class Scan(BaseModel):
    texte: str


@ecran.post("/api/mobile/scan")
def scanner(s: Scan):
    """Téléphone : QR code lu sur l'écran du PC. Le PC va appeler dans la seconde."""
    if not MOBILE:
        raise HTTPException(400, "Le QR code se scanne avec le téléphone")
    t = s.texte.strip()
    if not t.startswith(MARQUE_QR) or not re.fullmatch(f"[{ALPHABET}]{{26}}", t[len(MARQUE_QR):]):
        raise HTTPException(400, "Ce n'est pas le QR code de liaison : sur le PC, touche « 📱 Téléphone » et scanne celui de l'étape 2")
    code = t[len(MARQUE_QR):]
    with _verrou:
        TEL.update(code=code, fin=time.time() + 120, essais=0, indice=_indice(code))
    return etat()


class Code(BaseModel):
    code: str


@ecran.post("/api/mobile/associer")
def associer_ecran(c: Code):
    if MOBILE:
        raise HTTPException(400, "Le code se tape sur le PC")
    try:
        return {"nom": associer(c.code)}
    except (LienErreur, OSError) as e:
        raise HTTPException(400, str(e))


@ecran.post("/api/mobile/adaptateurs")
def adaptateurs():
    """Téléphone : recherche des adaptateurs OBD autour, puis la liste triée."""
    if not MOBILE:
        raise HTTPException(400, "Réservé au téléphone")
    from .diag import transports
    from .serveur import _ports_tries
    pb = transports.probleme()
    if not pb:
        transports.chercher(8)
    return {"probleme": pb, "ports": _ports_tries()}


@ecran.post("/api/mobile/memoire/{geste}")
def memoire_geste(geste: str):
    """Téléphone : recevoir la bibliothèque du PC, plus tard, ou l'effacer pour rendre la place."""
    from . import replique
    if not MOBILE or geste not in ("recevoir", "plus_tard", "effacer"):
        raise HTTPException(400, "Réservé au téléphone")
    try:
        if geste == "plus_tard":
            replique.TEL["plus_tard"] = True
        elif geste == "recevoir":
            replique.decider(True)
        else:
            replique.effacer()
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@ecran.post("/api/mobile/maj/{geste}")
def maj_geste(geste: str):
    """Téléphone : « Mettre à jour » ou « Plus tard »."""
    from . import maj_mobile
    if not MOBILE or geste not in ("lancer", "plus_tard"):
        raise HTTPException(400, "Réservé au téléphone")
    if geste == "plus_tard":
        maj_mobile.plus_tard()
        return {"ok": True}
    from .serveur import S
    try:
        return {"garde": maj_mobile.lancer(lambda t, type_="info": S.log(t, type_))}
    except ValueError as e:
        raise HTTPException(409, str(e))


@ecran.get("/api/mobile/apk")
def apk_etat():
    from . import apk, maj
    f = apk.fiche()
    if not MOBILE:                               # pas encore en ligne : ce PC la donne lui-même, par le réseau
        local = bool(apk.signee_ici()) and maj.en_pause()
        return {"version": f["version"] if f else None, "a_signer": apk.a_signer(), "local": local, "etape": apk.DON["etape"] if apk.DON["serveur"] else ""}
    return {"version": _infos().get("version")}


@ecran.post("/api/mobile/apk/{geste}")
def apk_geste(geste: str):
    from . import apk
    if MOBILE or geste not in ("preparer", "donner", "fermer"):
        raise HTTPException(400, "Réservé au PC")
    try:
        if geste == "preparer":
            return {"version": apk.signer_ici()}
        if geste == "donner":
            return {"adresse": apk.donner()}
        apk.fermer_don()
        return {"ok": True}
    except apk.ApkRefusee as e:
        raise HTTPException(400, str(e))
    except subprocess.TimeoutExpired:
        raise HTTPException(400, "La signature a pris trop de temps : réessaie")
    except OSError as e:
        raise HTTPException(400, f"Le PC ne peut pas ouvrir le partage : {e}")


@ecran.post("/api/mobile/apk")
def apk_telecharger():
    from . import apk
    if MOBILE:
        raise HTTPException(400, "Réservé au PC")
    try:
        p = apk.telecharger()
    except (apk.ApkRefusee, OSError) as e:
        raise HTTPException(400, str(e) if isinstance(e, apk.ApkRefusee) else "Téléchargement impossible : vérifie Internet et réessaie")
    return {"fichier": p.name}


class Oubli(BaseModel):
    id: str


@ecran.post("/api/mobile/oublier")
def oublier(o: Oubli):
    f = LIEN_F if MOBILE else TELS_F
    with _verrou:
        d = _lire(f, {})
        d.pop(o.id, None)
        _ecrire(f, d)
    return etat()
