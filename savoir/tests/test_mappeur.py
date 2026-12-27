"""Examen du style pro (sans IA, sans Internet, sans voiture) : python savoir/tests/test_mappeur.py
Il lui faut une lecture d'origine avec un profil complet dans « fichiers/origine » ; sans elle, il est ignoré."""
import sys
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RACINE), str(Path(__file__).resolve().parent)]
from mapgab import banc, mappeur, objectif as OB, profils as P, recette  # noqa: E402
from mapgab.maps import trouver_cartes  # noqa: E402
from test_reglages import COMPLET, une_origine  # noqa: E402


def main():
    x = une_origine()
    if x is None:
        print("Examen du style pro ignoré : pas de lecture d'origine EDC16 avec un profil complet")
        return 0
    ori, _, prof = x
    prof = {**prof, "moteur": {**P.MOTEUR_DEFAUT, **prof["moteur"], "palier_valide": 0}}
    M, cartes, ko, n = prof["moteur"], trouver_cartes(ori, courbes=True), [], 0

    def verifie(nom, ok):
        nonlocal n
        n += 1
        if not ok:
            ko.append(nom)

    def stage(s, style="pro", base=ori, p=prof):
        d, j = bytearray(base), []
        recette.appliquer(d, p, s, j, log=lambda *a: None, cartes=cartes, materiel=COMPLET, style=style)
        return bytes(d), j

    pts = lambda d: {p["regime"]: p for p in banc.simuler(d, prof, cartes)["points"] if 1500 <= p["regime"] <= 4750}
    O = pts(ori)
    ch = {}
    for s in ("1", "2"):
        d, j = stage(s)
        p = pts(d)
        ch[s] = max(v["couple_nm"] * r for r, v in p.items())
        verifie(f"stage {s} : écrit", d != ori and len(d) == len(ori) and len(j) >= 5)
        verifie(f"stage {s} : lambda", all(p[r]["lambda"] >= min(M["lambda_mini"], O[r]["lambda"]) - 0.006 for r in p))
        verifie(f"stage {s} : échappement", all(p[r]["egt_c"] <= max(M["egt_max_c"], O[r]["egt_c"]) + 5 for r in p))
        verifie(f"stage {s} : turbo dans la limite", max(v["turbo_mbar"] for v in p.values())
                <= max(M["turbo_max_mbar"], max(v["turbo_mbar"] for v in O.values())) + 1)
        verifie(f"stage {s} : le turbo redescend en haut", p[4500]["turbo_mbar"] <= O[4500]["turbo_mbar"] * 1.11)
        verifie(f"stage {s} : couple jamais sous l'origine", all(p[r]["couple_nm"] >= O[r]["couple_nm"] * 0.99 for r in p))
        verifie(f"stage {s} : pédale sans marche", not OB.cassures_pedale(d, ori, prof, cartes))
        verifie(f"stage {s} : couple sans cassure", not banc.marches(banc.simuler(d, prof, cartes), {"points": list(O.values())}))
        t = mappeur._carte(cartes, P.adresses(prof, "consigne_turbo")[0])
        for c in mappeur.jumelles(ori, t, cartes):
            verifie(f"stage {s} : copie du turbo {c.nom} suivie", (c.lire(d) != c.lire(ori)).any())
        for a in P.adresses(prof, "duree_injection"):
            c = mappeur._carte(cartes, a)
            verifie(f"stage {s} : durée d'injection intacte", ori[c.data_offset:c.fin] == d[c.data_offset:c.fin])
        l = mappeur._carte(cartes, P.adresses(prof, "limiteur_couple")[0])
        for a in P.adresses(prof, "demande_conducteur"):
            c, x_ = mappeur._carte(cartes, a), range(1500, 4751, 250)
            e = lambda q: np.interp(x_, c.axe_x, c.lire(q)[-1].astype(float)) - np.interp(x_, l.axe_x, l.lire(q).max(axis=0).astype(float))
            verifie(f"stage {s} : la pédale demande plus que le limiteur ({c.nom})", (e(d) >= np.minimum(e(ori), 150) - 15).all())
        verifie(f"stage {s} : vraiment différent du style MapGab", d != stage(s, "mapgab")[0])
        # seules les cartes annoncées dans le journal changent
        dites = {l["carte"] for l in j}
        zones = [(c.data_offset, c.fin) for c in cartes if c.nom in dites]
        verifie(f"stage {s} : aucune autre zone touchée",
                all(any(a <= i < b for a, b in zones) for i in range(len(ori)) if ori[i] != d[i]))
    verifie("stage 2 au-dessus du stage 1", ch["2"] > ch["1"])

    def refuse(f):
        try:
            f()
        except ValueError:
            return True
        return False
    verifie("stage 3 toujours refusé", refuse(lambda: stage("3")))
    verifie("palier 2 refusé sans log", refuse(lambda: stage("max2")))
    a = P.adresses(prof, "limiteur_fumee")[0]
    d = bytearray(ori)
    protege = {**prof, "interdites": {hex(a): "essai"}}
    verifie("carte protégée : refus", refuse(lambda: recette.appliquer(d, protege, "1", [], log=lambda *a: None, cartes=cartes, style="pro")))
    verifie("refus : rien d'écrit à moitié", bytes(d) == ori)
    print("\n".join("✗ " + x for x in ko) or f"{n} contrôles du style pro : tout est bon")
    return 1 if ko else 0


if __name__ == "__main__":
    sys.exit(main())
