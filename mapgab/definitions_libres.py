"""Définitions libres : la même base universelle pour tout le monde.

Les définitions viennent des dépôts publics où leurs auteurs les ont mises en ligne (sources_libres.py). Chaque MapGab les prend
lui-même chez l'auteur (rien n'est recopié dans MapGab : la plupart n'ont pas donné de licence), contrôle leur empreinte et les
apprend une seule fois, en arrière-plan. Sans Internet : au prochain démarrage. Une définition déjà connue n'est pas reprise.

N'entre dans la liste qu'une définition essayée sur des cartos d'autres calculateurs sans s'y appliquer à tort."""
import gzip
import hashlib
import io
import json
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
ETAT = RACINE / "bibliotheque" / "definitions_libres.json"
MAXI, MAXI_LOT = 20_000_000, 60_000_000
_verrou = threading.Lock()


def _etat():
    try:
        return set(json.loads(ETAT.read_text(encoding="utf-8"))["faits"])
    except Exception:  # noqa
        return set()


def _sauver(faits):
    ETAT.parent.mkdir(parents=True, exist_ok=True)
    t = ETAT.with_suffix(".tmp")
    t.write_text(json.dumps({"faits": sorted(faits)}), encoding="utf-8")
    t.replace(ETAT)


def _lire(url, maxi):
    req = urllib.request.Request(url, headers={"User-Agent": "MapGab", "Accept-Encoding": "gzip"})
    for essai in range(6):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                b = r.read(maxi + 1)
                if r.headers.get("Content-Encoding") == "gzip":
                    b = gzip.decompress(b)
            break
        except urllib.error.HTTPError as e:                   # GitHub demande de ralentir : on attend, puis on reprend
            if e.code not in (429, 502, 503) or essai == 5:
                raise
            time.sleep(15 * (essai + 1))
    if len(b) > maxi:
        raise ValueError("fichier trop gros")
    return b


def _fichier(m, depot, version, marque, nom, chemin, empreinte):
    """Une définition XDF : [Calibration]. Refusée si ce n'est pas exactement le fichier vérifié."""
    b = _lire(f"https://raw.githubusercontent.com/{depot}/{version}/{urllib.parse.quote(chemin)}", MAXI)
    if hashlib.sha256(b).hexdigest() != empreinte:
        raise ValueError("fichier différent de celui qui a été vérifié")
    with tempfile.TemporaryDirectory() as d:                  # nom court : les chemins des auteurs dépassent la limite de Windows
        f = Path(d) / "d.xdf"
        f.write_bytes(b)
        cals = m["MI"].importer(f)
    for c in cals:
        c.fichier, c.marque = nom, marque or c.marque
        if nom.count("/") > 1:
            c.modele = " / ".join(nom.split("/")[1:-1])
    return cals


def _ensemble(m, depot, version, dossier, fmt, nombre, empreinte):
    """Une collection RomRaider / EcuFlash : [Calibration], une par logiciel."""
    z = zipfile.ZipFile(io.BytesIO(_lire(f"https://codeload.github.com/{depot}/zip/{version}", MAXI_LOT)))
    noms = {n.split("/", 1)[1]: n for n in z.namelist() if "/" in n and n.lower().endswith(".xml")}
    noms = {k: n for k, n in sorted(noms.items()) if k.startswith(dossier)}
    if len(noms) != nombre or sum(z.getinfo(n).file_size for n in noms.values()) > 4 * MAXI_LOT:
        raise ValueError("collection différente de celle qui a été vérifiée")
    h, prefixe = hashlib.sha256(), depot.replace("/", "_")
    with tempfile.TemporaryDirectory() as d:
        court = {}
        for i, (k, n) in enumerate(noms.items()):
            b = z.read(n)
            h.update(k.encode() + b"\0" + hashlib.sha256(b).digest())
            f = Path(d) / f"{i:04}.xml"
            f.write_bytes(b)
            court[f.name] = f"{prefixe}/{k}"
        if h.hexdigest() != empreinte:
            raise ValueError("collection différente de celle qui a été vérifiée")
        cals = m["MI"].lire_roms_xml([Path(d) / f for f in court], fmt)
    for c in cals:
        c.fichier = court.get(Path(c.fichier).name, c.fichier)
    return cals


def _connu(connus, nom):
    return nom in connus or any(f.endswith("/" + nom) for f in connus)


def completer(log=print):
    """Apprend ce qui manque. -> nombre de logiciels ajoutés."""
    from . import MOBILE, biblio, universel as U
    from .sources_libres import ENSEMBLES, FICHIERS
    m = U._mods()
    if MOBILE or not m:
        return 0
    with _verrou:
        faits = _etat()
        travail = [(x[3], x[1] or f"{d.replace('/', '_')}/{x[2]}", _fichier, (d, v, x[0], x[1] or f"{d.replace('/', '_')}/{x[2]}", x[2], x[3]))
                   for (d, v, _), l in FICHIERS.items() for x in l]
        travail += [(e[5], f"{e[0].replace('/', '_')}/{e[2]}", _ensemble, e) for e in ENSEMBLES]
        travail = [t for t in travail if t[0] not in faits]
        if not travail:
            return 0
        cx = U._cx()
        connus = {str(f).replace("\\", "/") for (f,) in cx.execute("SELECT DISTINCT fichier FROM calibrations")}
        cx.close()
        log(f"Définitions libres : {len(travail)} à vérifier, en arrière-plan…")
        n = echecs = 0
        for cle, nom, prendre, args in travail:
            while biblio.PAUSE.is_set():                      # tu travailles sur une carto : on attend
                time.sleep(5)
            deja = any(f.startswith(nom) for f in connus) if prendre is _ensemble else _connu(connus, nom)
            if not deja:
                try:
                    cals = prendre(m, *args)
                    with U._verrou:
                        cx = U._cx()
                        try:
                            n += sum(bool(m["MB"].ajouter(cx, c)) for c in cals)
                            cx.commit()
                        finally:
                            cx.close()
                except Exception as e:  # noqa — pas d'Internet, fichier retiré, base occupée : réessayé au prochain démarrage
                    print(f"définitions libres : {nom} : {e}")
                    echecs += 1
                    if echecs >= 3 and not n:
                        break
                    continue
            faits.add(cle)
            _sauver(faits)
            time.sleep(0.02 if deja else 0.3)
        if n:
            log(f"Définitions libres : {n} logiciel(s) de plus dans la base universelle")
        if echecs:
            log(f"Définitions libres : {echecs} non prise(s) pour l'instant, nouvel essai au prochain démarrage")
        return n
