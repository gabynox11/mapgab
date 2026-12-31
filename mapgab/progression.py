"""Suivi des travaux en cours (barre de chargement de l'interface).

Usage :
    with Tache("Ouverture de q2", total=5) as t:
        t.avance(etape="Lecture du fichier")      # +1
        t.avance(fait=3, etape="Reconnaissance")  # position exacte
Sans total, la barre est « indéterminée » (animation) avec le texte de l'étape.
"""
import itertools
import threading
import time

from .francais import clair

_taches = {}
_verrou = threading.Lock()
_ids = itertools.count(1)
a_la_fin = None          # rappel appelé quand un travail long se termine (annonce vocale)
DUREE_ANNONCE = 30


class Annule(BaseException):
    """Travail arrêté par l'utilisateur (croix de l'encart). BaseException : les « except Exception »
    des boucles de travail ne l'avalent pas, il remonte jusqu'en haut du travail et l'arrête."""


class Tache:
    def __init__(self, nom, total=None, type_="analyse"):
        self.id = next(_ids)
        self.nom, self.total, self.type = nom, total, type_
        self.fait, self.etape, self.debut, self.fini = 0, "", time.time(), None
        self.annule = self.masque = False
        with _verrou:
            _taches[self.id] = self

    def verifier(self):
        if self.annule:
            raise Annule(self.nom)

    def avance(self, fait=None, etape=None, total=None, plus=1):
        self.verifier()
        with _verrou:
            if total is not None:
                self.total = total
            self.fait = fait if fait is not None else self.fait + plus
            if self.total:
                self.fait = min(self.fait, self.total)
            if etape is not None:
                self.etape = clair(etape)[:140]
        return self

    def journal(self, log=None, plus=1):
        """Renvoie une fonction log qui écrit aussi l'étape dans la barre."""
        def f(texte, *a, **k):
            self.avance(etape=texte, plus=plus)
            if log:
                return log(texte, *a, **k)

        def sur(texte, *a, **k):
            """Écrit même après un arrêt demandé (fermeture des logiciels) : ne relance jamais l'arrêt."""
            if log:
                try:
                    return log(texte, *a, **k)
                except Exception:  # noqa
                    pass
        f.verifier, f.sur = self.verifier, sur
        return f

    def fin(self):
        with _verrou:
            if self.fini:
                return
            self.fini = time.time()
            if self.total:
                self.fait = self.total
        if a_la_fin and self.fini - self.debut >= DUREE_ANNONCE:
            try:
                a_la_fin(self)
            except Exception:  # noqa
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.fin()
        return False


def liste():
    maintenant = time.time()
    with _verrou:
        for k in [k for k, t in _taches.items() if t.fini and maintenant - t.fini > 1.5]:
            del _taches[k]
        out = []
        for t in _taches.values():
            if t.masque:                        # fermé par la croix : n'apparaît plus, même s'il finit de s'arrêter
                continue
            pct = round(100 * t.fait / t.total) if t.total else None
            duree = maintenant - t.debut
            restant = None
            if pct and 3 <= pct < 100 and duree > 10 and not t.fini:
                restant = round(duree * (100 - pct) / pct)
            out.append({"annule": t.annule, "restant": restant, "id": t.id, "nom": t.nom, "type": t.type, "etape": t.etape, "fait": t.fait, "total": t.total,
                        "pourcent": 100 if t.fini else pct, "fini": bool(t.fini),
                        "duree": round(maintenant - t.debut)})
    return sorted(out, key=lambda x: x["id"])


def annuler(id_):
    """Demande l'arrêt d'un travail : il s'arrête à sa prochaine étape (et referme ce qu'il avait ouvert)."""
    with _verrou:
        t = _taches.get(int(id_))
        if not t:
            return False
        if t.fini:
            del _taches[t.id]
            return True
        t.annule = t.masque = True
        t.etape = "Arrêt demandé…"
    return True
