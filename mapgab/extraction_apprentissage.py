"""Apprentissage en arrière-plan : chaque définition (Damos, A2L, XDF…) de la bibliothèque, liée à sa carto, devient des formes
anonymes (reperes.py), une seule fois. Elles partent à la fermeture, avec le reste du partage : aucun utilisateur n'a à refaire ce qu'un
autre a déjà appris. La définition, ses noms, ses adresses et la carto ne quittent jamais ce poste."""
import json
import time
from pathlib import Path

ETAT = Path(__file__).resolve().parent.parent / "bibliotheque" / "definitions_lues.json"
VERSION = 1


def _faites():
    try:
        d = json.loads(ETAT.read_text(encoding="utf-8"))
        return d["faites"] if d.get("version") == VERSION else {}
    except (OSError, ValueError, KeyError):
        return {}


def passer(log=print, pause=.5):
    """Lit les définitions pas encore apprises. Renvoie le nombre de formes nouvelles."""
    from . import biblio, definitions as DF, formats, maps, reperes as RP
    db = biblio._db()
    l = db.execute("SELECT chemin, mtime, cible FROM descripteurs WHERE nb>=20 AND cible<>''").fetchall()
    db.close()
    faites, vus, n, lues = _faites(), set(), 0, 0
    for chemin, mtime, cible in l:
        cle = f"{chemin}|{mtime}"
        if cle in faites or not (Path(chemin).exists() and Path(cible).exists()):
            continue
        while biblio.PAUSE.is_set():
            time.sleep(5)
        k = 0
        try:
            D = DF.lire_definition(chemin)
            data, base, _ = formats.lire(cible)
            if (Path(chemin).name, len(data), hash(data)) not in vus:
                vus.add((Path(chemin).name, len(data), hash(data)))
                defs, _ = DF.instancier(D, data, base)
                if len(defs) >= 20 and any(RP.type_du_nom(d.nom) for d in defs):
                    k = RP.apprendre(data, maps.trouver_cartes(data, courbes=True), defs)
        except Exception:  # noqa — une définition illisible n'arrête pas les autres
            pass
        faites[cle] = k
        n, lues = n + k, lues + 1
        if lues % 10 == 0:
            ETAT.write_text(json.dumps({"version": VERSION, "faites": faites}, ensure_ascii=False), encoding="utf-8")
        time.sleep(pause)
    if lues:
        ETAT.write_text(json.dumps({"version": VERSION, "faites": faites}, ensure_ascii=False), encoding="utf-8")
        log(f"Définitions de la bibliothèque : {lues} lue(s), {n} forme(s) anonyme(s) de plus pour tous les utilisateurs")
    return n


def lancer(log=print):
    time.sleep(240)                          # laisse MapGab s'ouvrir et la bibliothèque se mettre à jour
    while True:
        passer(log)
        time.sleep(1800)
