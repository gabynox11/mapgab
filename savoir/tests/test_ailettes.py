"""Examen du réglage automatique des ailettes du turbo (sans voiture) : python savoir/tests/test_ailettes.py
Une partie demande une lecture d'origine dans « fichiers/origine » ; sans elle, seule la logique est contrôlée."""
import sys
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RACINE), str(Path(__file__).resolve().parent)]
from mapgab import ailettes as AI, recette  # noqa: E402
from mapgab.maps import trouver_cartes  # noqa: E402
from test_reglages import COMPLET, une_origine  # noqa: E402


class Carte:
    """Carte d'essai 16×16, rangée comme dans un EDC16 common rail."""
    nx = ny = 16

    def __init__(self, off, nom=""):
        self.offset, self.data_offset, self.fin, self.nom = off, off + 68, off + 68 + 512, nom
        self.axe_x, self.axe_y = list(np.linspace(1000, 5000, 16).astype(int)), list(np.linspace(0, 7500, 16).astype(int))

    def lire(self, d):
        return np.frombuffer(bytes(d[self.data_offset:self.fin]), ">u2").reshape(16, 16)

    def encoder(self, m):
        return np.asarray(m).astype(">u2").tobytes()


def fichier():
    l = [Carte(1000 + p, f"A{i}") for i, p in enumerate((0, 0x488, 0x710, 0x954))]
    d = bytearray(8000)
    for c in l:
        d[c.data_offset:c.fin] = c.encoder(np.rint(6144 - np.outer(np.linspace(.5, 1, 16), np.linspace(0, 3000, 16))))
    return bytes(d), l


def main():
    ko, n = [], 0

    def verifie(nom, ok):
        nonlocal n
        n += 1
        if not ok:
            ko.append(nom)

    def zones(f, cons=2400, etat="ok"):
        return [{"de": r, "a": r + 500, "etat": etat, "valeur": f(r), "cons": cons, "mes": cons + f(r), "mes_max": cons + f(r) + 20}
                for r in range(1500, 4500, 500)]
    d, l = fichier()
    neuf = bytearray(d)
    neuf[0:2] = b"\1\1"
    ori, mod = {"etat": "origine", "origine": d}, {"etat": "modifiee", "origine": d}
    P = lambda f, org=mod, lim=2650, cartes=l, **k: AI.proposer(zones(f, **k), d, cartes, org, lim)
    verifie("cartes reconnues", len(AI.reconnaitre(d, l)) == 4)
    verifie("cartes mal espacées : refusées", AI.reconnaitre(d, l[:3]) == [])
    verifie("essai incomplet : on attend", P(lambda r: -200, etat="manque")["etat"] == "attente")
    verifie("turbo qui suit : rien à changer", P(lambda r: 60 if r < 3000 else -80)["etat"] == "bon")
    mou, trop = P(lambda r: -180 if r >= 3000 else 0), P(lambda r: 200 if r == 2500 else 0)
    verifie("turbo mou : correction prête, vers le haut", mou["etat"] == "pret" and max(z["points"] for z in mou["zones"]) == 1.8
            and min(z["points"] for z in mou["zones"]) == 0)
    verifie("turbo trop haut : correction vers le bas", trop["etat"] == "pret" and min(z["points"] for z in trop["zones"]) < -2)
    verifie("grosse perte : panne, aucune correction", P(lambda r: -450)["etat"] == "doute")
    verifie("écart sur carto d'origine : aucune correction", P(lambda r: -200, ori)["etat"] == "doute")
    verifie("cartes inconnues : aucune correction", P(lambda r: -200, cartes=[])["etat"] == "doute")
    verifie("pression déjà à la limite : on ne monte pas", P(lambda r: -180, lim=2250)["etat"] == "doute")
    verifie("au-dessus de la limite : on baisse", P(lambda r: 50, lim=2430)["etat"] == "pret")
    sans = {"etat": "inconnue", "origine": None}
    verifie("sans origine : jamais de hausse", P(lambda r: -200, sans)["etat"] == "doute" and P(lambda r: 200, sans)["etat"] == "pret")
    autre = [{"regime": r, "turbo_consigne_mbar": 1900} for r in (1500, 4500)]
    verifie("mauvaise carto ouverte : signalée", AI.proposer(zones(lambda r: -200), d, l, mod, 2650, autre)["etat"] == "doute")
    t = bytearray(d)
    j = AI.appliquer(t, d, l, mou["zones"], d)
    un = bytes(t)
    AI.appliquer(t, d, l, mou["zones"], d)
    verifie("deux clics ne s'empilent pas", bytes(t) == un and len(j) == 4)
    e = (l[0].lire(un).astype(float) - l[0].lire(d)) * AI.POINT
    verifie("faible charge et bas régime intacts", (e[:7] == 0).all() and (e[:, :3] == 0).all() and 1.5 < e.max() <= 2.01)
    for _ in range(5):                                    # essais répétés : la hausse totale reste bornée
        u = bytearray(un)
        AI.appliquer(u, un, l, [{"regime": 3000, "points": 2.0}, {"regime": 4000, "points": 2.0}], d)
        un = bytes(u)
    e = (l[0].lire(un).astype(float) - l[0].lire(d)) * AI.POINT
    verifie("jamais plus de 3 points au total, ni plus que le maximum d'origine", e.max() <= 3.01 and l[0].lire(un).max() <= l[0].lire(d).max())
    x = une_origine()
    if x:
        o, _, prof = x
        cs = trouver_cartes(o, courbes=True)
        v = AI.reconnaitre(o, cs)
        if v:
            s = bytearray(o)
            recette.appliquer(s, {**prof, "moteur": {**prof["moteur"], "palier_valide": 0}}, "1", [], log=lambda *a: None, cartes=cs, materiel=COMPLET, style="pro")
            t = bytearray(s)
            AI.appliquer(t, bytes(s), cs, mou["zones"], o)
            zone = [(c.data_offset, c.fin) for c in v]
            verifie("vraie carto : seules les ailettes changent", t != s and all(any(a <= i < b for a, b in zone) for i in range(len(s)) if s[i] != t[i]))
    print("\n".join("✗ " + k for k in ko) or f"{n} contrôles des ailettes du turbo : tout est bon")
    return 1 if ko else 0


if __name__ == "__main__":
    sys.exit(main())
