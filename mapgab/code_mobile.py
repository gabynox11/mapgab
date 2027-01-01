"""Le code de MapGab mobile se met à jour comme celui du PC : seulement les fichiers changés, puis redémarrage, sans réinstaller l'appli.

Chaque version est une liste signée par le poste source (Ed25519, la même que pour les PC). Le téléphone vérifie cette signature avec
la clé publique écrite dans son propre code, puis l'empreinte de chaque fichier reçu : un PC associé ou un réseau piraté ne peut donc
pas lui faire exécuter autre chose. Une version plus ancienne que la sienne est refusée. Les fichiers attendent dans « maj_code » :
rien n'est posé sans l'accord de l'utilisateur, et seulement en redémarrant ; si MapGab ne redémarre pas avec eux, l'ancienne version revient (demarrage.py).
Seule la partie Android (écran, Bluetooth, appareil photo) demande encore une nouvelle APK."""
import io
import json
import shutil
import threading
import time
import zipfile
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
ATTENTE = RACINE / "maj_code"
AVIS = ATTENTE / "attente.json"                          # reçu, attend l'accord de l'utilisateur
PRET = ATTENTE / "pret.json"                             # accord donné : posé au démarrage suivant (demarrage.py)
VERSION = RACINE / "code_mobile.json"                    # {"date": …} : date du code en place
MINI = "mapgab/mobile_mini.json"                         # {"apk": n} : ce code a besoin au moins de cette appli
DOSSIERS = ("mapgab/", "savoir/", "connaissances/", "donnees/")
SANS = ("savoir/tests/", "mapgab/outils/", "mapgab/recettes_vm/")
TAILLE_MAX = 80 * 1024 * 1024
_verrou = threading.Lock()


def concerne(rel):
    rel = str(rel)
    return (rel.startswith(DOSSIERS) and not rel.startswith(SANS) and "\\" not in rel and ":" not in rel
            and all(m and m not in (".", "..") for m in rel.split("/")))


def _lire(p):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ---- téléphone ------------------------------------------------------------------------------------------------
def controler(m):
    """Fichiers qui manquent pour cette version signée. ValueError si elle n'est pas de nous ou trop vieille."""
    from . import maj, signature as SG
    if not isinstance(m, dict) or not SG.controler_manifeste(m, maj.CLE_PUBLIQUE):
        raise ValueError("version non signée par MapGab : refusée")
    if str(m["date"]) < str(_lire(VERSION).get("date", "")):
        return []
    refus = _lire(RACINE / "maj_code_refusee.json").get("date")
    if refus and str(m["date"]) <= refus:
        return []
    out = []
    for rel, h in m["fichiers"].items():
        if concerne(rel):
            p = RACINE / rel
            if not p.is_file() or SG.empreinte(p.read_bytes()) != h:
                out.append(rel)
    deja = _lire(AVIS).get("empreintes", {})             # déjà reçus : pas renvoyés à chaque liaison
    return [] if out and all(deja.get(r) == m["fichiers"][r] for r in out) and set(deja) == set(out) else sorted(out)


def recevoir(m, archive):
    """Range les fichiers d'une version signée ; tout ou rien. Rend le nombre de fichiers à poser au redémarrage."""
    from . import signature as SG
    from .lien_mobile import _infos
    manque = controler(m)
    if not manque:
        return 0
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        if sum(i.file_size for i in z.infolist()) > TAILLE_MAX:
            raise ValueError("mise à jour trop grosse")
        contenu = {n: z.read(n) for n in z.namelist() if concerne(n)}
    for rel in manque:
        if rel not in contenu or SG.empreinte(contenu[rel]) != m["fichiers"][rel]:
            raise ValueError(f"{rel} : fichier absent ou modifié après signature")
        if rel.endswith(".py"):
            compile(contenu[rel].decode("utf-8"), rel, "exec")
    mini = json.loads(contenu[MINI]) if MINI in contenu else _lire(RACINE / MINI)
    if int(mini.get("apk", 0)) > int(_infos().get("code") or 0):
        raise ValueError("cette version attend d'abord la nouvelle appli")
    with _verrou:
        shutil.rmtree(ATTENTE, ignore_errors=True)
        for rel in manque:
            p = ATTENTE / "fichiers" / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(contenu[rel])
        t = AVIS.with_suffix(".tmp")
        t.write_text(json.dumps({"date": m["date"], "fichiers": manque, "empreintes": {r: m["fichiers"][r] for r in manque}}), encoding="utf-8")
        t.replace(AVIS)                                  # écrit en dernier : sans lui, il n'y a pas de mise à jour
    return len(manque)


def en_attente():
    return len((_lire(AVIS) or _lire(PRET)).get("fichiers", []))


def date_recue():
    return str((_lire(AVIS) or _lire(PRET)).get("date", ""))


def approuver():
    """L'utilisateur est d'accord : les fichiers seront posés au redémarrage."""
    with _verrou:
        if AVIS.exists():
            AVIS.replace(PRET)
    return PRET.exists()


def _de_la_communaute(rel):
    rel = str(rel)
    return (rel.startswith("communaute/") and rel.endswith((".json", ".xdf")) and "\\" not in rel and ":" not in rel
            and all(x and x not in (".", "..") for x in rel.split("/")))


def savoir_commun(m, lire, log=print):
    """Base partagée (formes, map packs, cartes prouvées par des logs, catalogue…) : les mêmes fichiers que sur les PC, pris dans la
    version signée. Ce sont des données, pas du code : posées tout de suite, sans redémarrer. Rend le nombre de fichiers reçus."""
    from . import maj, signature as SG
    if not isinstance(m, dict) or not SG.controler_manifeste(m, maj.CLE_PUBLIQUE):
        raise ValueError("version non signée par MapGab : refusée")
    ici = RACINE / maj.MANIFESTE
    if str(m["date"]) < str(_lire(ici).get("date", "")):
        return 0
    n, rates = 0, 0
    for rel, h in m["fichiers"].items():
        p = RACINE / rel
        if not _de_la_communaute(rel) or p.is_file() and SG.empreinte(p.read_bytes()) == h:
            continue
        try:
            o = lire(rel)
            if SG.empreinte(o) != h:
                raise ValueError("modifié après signature")
            p.parent.mkdir(parents=True, exist_ok=True)
            t = p.with_name(p.name + ".tmp")
            t.write_bytes(o)
            t.replace(p)
            n += 1
        except Exception as e:  # noqa — celui-là à la prochaine ouverture, les autres passent
            rates += 1
            print("base partagée :", rel, type(e).__name__, e)
    t = ici.with_name(ici.name + ".tmp")                 # consensus.py y lit quels fichiers viennent bien de la version signée
    t.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    t.replace(ici)
    if n:
        log(f"Base partagée à jour : {n} fichier(s) de formes, map packs et cartes prouvées" + (f", {rates} à reprendre" if rates else ""), "ok")
    return n


def depuis_internet(log):
    """À l'ouverture : la version publiée sur GitHub, si elle est signée et plus récente."""
    from . import apk, maj
    m = json.loads(apk._lire(apk.BRUT + maj.MANIFESTE, 5_000_000, 15))
    try:
        savoir_commun(m, lambda rel: apk._lire(apk.BRUT + rel, 20_000_000, 30), log)
    except Exception as e:  # noqa — le code se met à jour quand même
        print("base partagée :", type(e).__name__, e)
    manque = controler(m)
    if not manque or en_attente():
        return 0
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for rel in manque:
            z.writestr(rel, apk._lire(apk.BRUT + rel, 20_000_000, 30))
    n = recevoir(m, b.getvalue())
    if n:
        log(f"Mise à jour de MapGab mobile téléchargée ({n} fichier(s))", "ok")
    return n


# ---- PC -------------------------------------------------------------------------------------------------------
_PC = {"m": None, "fichiers": {}}


def version_du_pc():
    """(liste signée, contenus) du code de ce PC. Poste source : signée ici ; ailleurs : celle reçue de GitHub, si le code y est conforme."""
    from . import maj, signature as SG
    if _PC["m"] is None:
        if maj.SOURCE.exists():
            regles = maj.regles_privees()
            f = maj.fichiers_publics(regles)
            for rel, o in f.items():
                if concerne(rel) and Path(rel).suffix.lower() in maj.TEXTE and maj.controler(rel, o.decode("utf-8", "replace"), regles):
                    raise ValueError(f"{rel} contient une donnée privée")
            k = maj._cle_secrete()
            if SG.cle_publique(k).hex() != maj.CLE_PUBLIQUE:
                raise ValueError("clé de signature différente")
            import datetime as dt
            _PC["m"] = SG.manifeste({r: o for r, o in f.items() if concerne(r)}, k, dt.datetime.now().isoformat(timespec="seconds"))
            _PC["fichiers"] = {r: o for r, o in f.items() if concerne(r)}
        else:
            m = _lire(RACINE / maj.MANIFESTE)
            if not SG.controler_manifeste(m, maj.CLE_PUBLIQUE):
                raise ValueError("pas de version signée sur ce PC")
            _PC["m"], _PC["fichiers"] = m, {r: (RACINE / r).read_bytes() for r in m["fichiers"] if concerne(r) and (RACINE / r).is_file()}
    return _PC["m"], _PC["fichiers"]


def envoyer(tel, etat):
    """Donne au téléphone les fichiers de code qui lui manquent. Rend leur nombre."""
    if not etat.get("code_seul"):                        # avant la 0.8, il ne sait pas les prendre
        return 0
    m, f = version_du_pc()
    if int(json.loads(f.get(MINI, b"{}")).get("apk", 0)) > int(etat.get("code") or 0):
        return 0                                         # il lui faut d'abord la nouvelle appli
    manque = tel.demander("POST", "/code", m).get("manque", [])
    if not manque or any(r not in f for r in manque):
        return 0
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("version.json", json.dumps(m))
        for r in manque:
            z.writestr(r, f[r])
    return int(tel.demander("PUT", "/code", b.getvalue()).get("n", 0))


def veiller(log):
    """Téléphone : regarde sur Internet une fois, à l'ouverture. L'utilisateur est prévenu à l'écran, rien ne se lance tout seul."""
    def travail():
        try:
            depuis_internet(log)
        except Exception as e:  # noqa — hors ligne : à la prochaine ouverture
            print("code mobile :", type(e).__name__, e)
    threading.Thread(target=travail, daemon=True).start()
