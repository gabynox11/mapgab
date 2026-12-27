"""Certificat d'un log : la preuve qu'une carte est bien celle qu'on croit.

Un log enregistré par MapGab (paramètres choisis, mesures écrites et arrêt faits par lui) reçoit une signature. Une carte
qu'il prouve avec certitude est acceptée tout de suite, sans attendre une deuxième personne. Un log venu d'un autre logiciel
est accepté aussi, mais croisé : il faut deux sources (consensus.py).
La preuve partagée tient en quelques dizaines de points anonymes (deux entrées, la valeur demandée) : aucun châssis, aucune
date, aucune position. Avant d'utiliser une carte partagée, chaque MapGab refait le calcul sur le fichier ouvert : ce n'est
pas pour douter du log, c'est pour ne jamais viser le mauvais endroit si le fichier est différent."""
import hashlib
import json
import re
from pathlib import Path

import numpy as np

FORMAT = "mapgab-signature-log/1"
POINTS = 60
R2_MINI = 0.93          # le fichier de l'autre peut être d'origine et celui du log préparé : même forme, valeurs proches


def _fiche(chemin):
    return Path(str(chemin) + ".signature.json")


def _empreinte(chemin):
    return hashlib.sha256(Path(chemin).read_bytes()).hexdigest()


def signer(chemin, mode, canaux, ident=None):
    """À l'arrêt d'un log enregistré par MapGab. Le mode démonstration n'est jamais signé."""
    if mode == "demo" or not Path(chemin).exists():
        return False
    sw = re.search(r"\b1037\d{6}\b", " ".join(str(v) for v in (ident or {}).values()))
    _fiche(chemin).write_text(json.dumps({"format": FORMAT, "empreinte": _empreinte(chemin), "parametres": len(canaux),
                                          "logiciel_voiture": sw.group() if sw else ""}), encoding="utf-8")
    return True


def lire(chemin):
    """Fiche de signature si le log est bien celui que MapGab a enregistré (ni remplacé, ni retouché), sinon None."""
    try:
        d = json.loads(_fiche(chemin).read_text(encoding="utf-8"))
        return d if d.get("format") == FORMAT and d.get("empreinte") == _empreinte(chemin) else None
    except Exception:  # noqa — pas de fiche : log d'un autre logiciel
        return None


def points(x, y, v):
    """Preuve partageable : au plus 60 points bien répartis [x, y, valeur demandée], aux échelles de la carte."""
    x, v = np.asarray(x, float), np.asarray(v, float)
    y = np.zeros(len(x)) if y is None else np.asarray(y, float)
    o = np.lexsort((y, x))
    o = o[np.unique(np.linspace(0, len(o) - 1, min(POINTS, len(o))).astype(int))]
    return [[round(float(x[i]), 1), round(float(y[i]), 1), round(float(v[i]), 2)] for i in o]


def valable(p):
    """Preuve bien formée (elle peut venir d'un autre poste)."""
    l = p.get("pts") if isinstance(p, dict) else None
    return isinstance(l, list) and 25 <= len(l) <= POINTS and all(
        isinstance(t, list) and len(t) == 3 and all(isinstance(n, (int, float)) and abs(n) < 1e7 for n in t) for t in l)


def refaire(p, carte, data):
    """Ressemblance (R², 0 à 1) entre la preuve et la carte de CE fichier."""
    from .identlog import _bilineaire, _interp, _r2
    if not valable(p):
        return 0.0
    a = np.asarray(p["pts"], float)
    try:
        Z = np.asarray(carte.lire(data)).astype(float)
        if carte.ny <= 1:
            pred = np.interp(a[:, 0], np.asarray(carte.axe_x, float), Z.ravel())
        else:
            pred = _bilineaire(Z, _interp(carte.axe_x, a[:, 0]), _interp(carte.axe_y, a[:, 1]))
        return float(_r2(pred, a[:, 2]))
    except Exception:  # noqa
        return 0.0
