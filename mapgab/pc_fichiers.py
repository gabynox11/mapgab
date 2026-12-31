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


def demenager():
    """Téléphone : la base universelle reçue du PC va dans « bibliotheque ». À côté du code, chaque nouvelle version de l'appli
    l'aurait effacée. Fait une fois, avant de l'ouvrir."""
    if not MOBILE:
        return
    racine = DOSSIER.parent.parent
    vieux, neuf = racine / "savoir" / "donnees", racine / "bibliotheque" / "savoir"
    with _verrou:
        if (neuf / "mapgab_savoir.db").exists() or not (vieux / "mapgab_savoir.db").exists():
            return
        neuf.mkdir(parents=True, exist_ok=True)
        for n in ("base_calculateurs_vagedcsuite.json", "me7_motifs.json", "regles_maps_vagedcsuite.json",
                  "mapgab_savoir.db-wal", "mapgab_savoir.db-shm", "mapgab_savoir.db"):      # la base en dernier
            if (vieux / n).exists():
                (vieux / n).replace(neuf / n)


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
