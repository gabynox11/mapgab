"""Fichiers de travail du PC présents sur le téléphone : définitions (A2L, DAMOS, XDF…), leur fichier de référence et les cartos
d'origine de la bibliothèque. La mémoire du PC les cite par leur chemin d'origine (« F:/Damos/x.a2l ») : ici, ce chemin est
traduit vers la copie du téléphone. Sur un PC, rien ne change."""
import hashlib
import json
import shutil
import threading
import zlib
from pathlib import Path

from . import MOBILE

DOSSIER = Path(__file__).resolve().parent.parent / "bibliotheque" / "pc"
OUVERTS = DOSSIER / "ouverts"                      # copies dépliées : les dernières utilisées seulement
GARDES = 6
MAXI = 200_000_000
_verrou = threading.Lock()


def appli():
    """Vrai seulement dans l'appli Android installée (fichier posé par elle). La variable d'environnement ne suffit pas : les
    examens passés sur le PC la posent aussi, et ils ne doivent jamais toucher aux bases du PC."""
    return MOBILE and (DOSSIER.parent.parent / ".version_mobile").exists()


BASES = ("base_calculateurs_vagedcsuite.json", "me7_motifs.json", "regles_maps_vagedcsuite.json",
         "mapgab_savoir.db-wal", "mapgab_savoir.db-shm", "mapgab_savoir.db")               # la base en dernier


def demenager():
    """La base universelle est à sa place avant d'être ouverte. Téléphone : dans « bibliotheque », car à côté du code chaque
    nouvelle version de l'appli l'effacerait. PC : dans « savoir/donnees » ; déplacée par erreur, elle y revient."""
    racine = DOSSIER.parent.parent
    code, abri = racine / "savoir" / "donnees", racine / "bibliotheque" / "savoir"
    de, vers = (code, abri) if appli() else (abri, code)
    if MOBILE and not appli():                                   # examen passé sur un PC
        return
    with _verrou:
        try:
            ici, la = de / "mapgab_savoir.db", vers / "mapgab_savoir.db"
            if not ici.exists() or la.exists() and la.stat().st_size >= ici.stat().st_size:
                return
            vers.mkdir(parents=True, exist_ok=True)
            for n in BASES[3:5]:                                 # restes de la petite base remplacée
                if not (de / n).exists():
                    (vers / n).unlink(missing_ok=True)
            for n in BASES:
                if (de / n).exists():
                    (de / n).replace(vers / n)
        except OSError as e:                                     # base ouverte ailleurs : au prochain démarrage
            print("base universelle :", e)


def cle(chemin):
    return hashlib.sha1(str(chemin).replace("\\", "/").encode()).hexdigest()[:20]


def emballer(chemin):
    """PC : le fichier et son chemin, compressés."""
    c = str(chemin).replace("\\", "/")
    return zlib.compress(json.dumps({"chemin": c}).encode() + b"\n" + Path(chemin).read_bytes(), 6)


def deballer(b):
    """(chemin d'origine, contenu)"""
    z = zlib.decompressobj()
    d = z.decompress(b, MAXI + 5000)
    if z.unconsumed_tail:
        raise ValueError("fichier trop gros")
    tete, _, corps = d.partition(b"\n")
    return json.loads(tete)["chemin"], corps


def ranger(k, b):
    chemin, _ = deballer(b)
    if cle(chemin) != k:
        raise ValueError("fichier refusé")
    DOSSIER.mkdir(parents=True, exist_ok=True)
    t = DOSSIER / f"{k}.tmp"
    t.write_bytes(b)
    t.replace(DOSSIER / f"{k}.z")
    shutil.rmtree(OUVERTS / k, ignore_errors=True)


def oter(k):
    (DOSSIER / f"{k}.z").unlink(missing_ok=True)
    shutil.rmtree(OUVERTS / k, ignore_errors=True)


def present(chemin):
    return Path(chemin).exists() or (MOBILE and (DOSSIER / f"{cle(chemin)}.z").exists())


def trouver(chemin):
    """Le fichier à lire pour ce chemin : lui-même, ou sa copie venue du PC."""
    p = Path(chemin)
    if not MOBILE or p.exists():
        return p
    k = cle(chemin)
    f = DOSSIER / f"{k}.z"
    if not f.exists():
        return p
    with _verrou:
        d = OUVERTS / k
        deja = [x for x in d.glob("*") if x.suffix != ".tmp"] if d.exists() else []
        if deja:
            d.touch()
            return deja[0]
        origine, corps = deballer(f.read_bytes())
        d.mkdir(parents=True, exist_ok=True)
        nom = origine.rsplit("/", 1)[-1][-120:]
        t = d / "x.tmp"
        t.write_bytes(corps)
        t.replace(d / nom)
        for vieux in sorted((x for x in OUVERTS.iterdir() if x != d), key=lambda x: x.stat().st_mtime, reverse=True)[GARDES - 1:]:
            shutil.rmtree(vieux, ignore_errors=True)
        return d / nom
