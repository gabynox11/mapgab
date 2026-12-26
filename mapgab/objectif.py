"""Réglage par objectif : au lieu d'un pourcentage fixe, MapGab essaie plusieurs réglages au banc virtuel et garde le
meilleur pour ce que tu veux : puissance, réactif, fiable ou éco.

Règles : valeurs calculées à partir de la vraie origine quand elle est connue (jamais deux réglages empilés), limites du
profil moteur respectées, turbo qui redescend en haut comme sur l'origine, transitions douces à la pédale et au régime.
Jamais touché : EGR, FAP, AdBlue, durée d'injection, avance, cartes protégées du profil."""
import itertools

import numpy as np

from . import banc, profils as P
from .origine import _carte

OBJECTIFS = {
    "puissance": {"titre": "Puissance", "but": "le plus de chevaux dans les limites du moteur", "pedale": 0.10,
                  "lam": 1.06, "egt": 0, "turbo": 0},
    "reactif": {"titre": "Réactif", "but": "plus vif à chaque appui et plus de couple en bas", "pedale": 0.21,
                "lam": 1.06, "egt": 0, "turbo": 0},
    "fiable": {"titre": "Fiable", "but": "un vrai gain en gardant de la marge sur la chaleur, la fumée et le turbo",
               "pedale": 0.08, "lam": 1.10, "egt": -15, "turbo": -50},
    "eco": {"titre": "Éco", "but": "du couple en bas pour rouler sur un rapport plus haut, en limitant la fumée", "pedale": 0.0,
            "lam": 1.13, "egt": -25, "turbo": -100},
}
SYNONYMES = {"puissance": r"puissan|chevaux|perf|patate|max", "reactif": r"r[ée]acti|vif|vive|nerveu|p[ée]dale|reprise|relance",
             "fiable": r"fiab|s[ûu]r|dur(er|able)|longévité|marge|chauff", "eco": r"[ée]co|conso|gasoil|carburant|sobre"}
GRILLE = {"gt": (0.04, 0.08, 0.12, 0.18), "lam": (1.06, 1.09, 1.11, 1.13), "pb": (0.03, 0.08, 0.13),
          "dp": (0, 50, 100), "ph": (0.03, 0.06, 0.10)}
NOTE_ECO = ("Le banc ne calcule pas la consommation : l'économie viendra surtout de ta conduite sur le couple, à vérifier sur "
            "plusieurs pleins. L'avance et la géométrie du turbo ne sont pas touchées.")


def reconnaitre(texte):
    """« je veux que ça pousse mais que ce soit fiable » → objectif le plus prudent des mots trouvés."""
    import re
    t = str(texte or "").lower()
    trouves = [k for k, m in SYNONYMES.items() if re.search(m, t)]
    if t in OBJECTIFS:
        return t
    for k in ("fiable", "eco", "reactif", "puissance"):
        if k in trouves:
            return k
    return None


def _roles(profil, cartes):
    interdit = {int(a, 16) for a in (profil.get("interdites") or {})}
    out = {}
    for r in ("demande_conducteur", "limiteur_couple", "limiteur_fumee", "consigne_turbo", "turbo_max", "consigne_rail"):
        l = []
        for a in P.adresses(profil, r):
            c = _carte(cartes, a)
            if c is None:
                raise ValueError(f"Carte « {P.ROLES[r][0]} » introuvable à 0x{a:X} : réassigne-la dans l'onglet Profil")
            if c.offset in interdit or c.data_offset in interdit:
                raise ValueError(f"Carte {c.nom} protégée par le profil")
            l.append(c)
        out[r] = l
    return out


def matrices(ori, R, M, p):
    """Cartes complètes pour un jeu de réglages p (gt couple, lam lambda, pb turbo bas, pm turbo maxi, ph turbo en haut,
    pedale). Tout part de l'origine : appliqué deux fois, le résultat est le même."""
    E, out = P.ECHELLES, []
    emb = M["limite_embrayage_nm"] / E["couple"]
    for c in R["limiteur_couple"]:
        o = c.lire(ori).astype(float)
        x = np.array(c.axe_x, float)
        w = np.interp(x, [1500, 1750, 4750, 5000], [0, 1, 1, 0])
        out.append(("limiteur_couple", c, np.maximum(np.minimum(o * (1 + p["gt"] * w), emb), np.minimum(o, emb))))
    for c in R["demande_conducteur"]:
        o = c.lire(ori).astype(float)
        x, u = np.array(c.axe_x, float), np.array(c.axe_y, float) / max(1.0, float(c.axe_y[-1]))
        wx = np.interp(x, [1000, 1500, 2000, 3500, 4000, 4500, 5000], [0, .6, 1, 1, .7, .35, 0])
        wf = np.interp(x, [1000, 1500, 1750, 4500, 4750, 5000], [0, .6, 1, 1, .7, 0])
        up, uf = np.interp(u, [.1, .2, .5, .8], [0, 1, 1, 0]), np.interp(u, [.5, .8], [0, 1])
        m = o * (1 + p["pedale"] * np.outer(up, wx) + p["gt"] * np.outer(uf, wf))
        m = np.maximum(np.minimum(m, emb + 300), np.minimum(o, emb + 300))
        out.append(("demande_conducteur", c, np.maximum.accumulate(m, axis=0) if (np.diff(o, axis=0) >= 0).all() else m))
    for c in R["limiteur_fumee"]:
        o = c.lire(ori).astype(float)
        cible = p["lam"] / E["lambda"]
        m = np.where(o > cible, cible, np.minimum(cible, o + 0.06 / E["lambda"]))
        w = np.interp(np.array(c.axe_x, float), [1250, 1500], [0, 1])
        out.append(("limiteur_fumee", c, o + (m - o) * w))
    for c in R["consigne_turbo"]:
        o = c.lire(ori).astype(float)
        x, y = np.array(c.axe_x, float), np.array(c.axe_y, float)
        bas = np.interp(x, [1500, 1750, 2000], [0, .8, 1]) * p["pb"]
        haut = np.interp(x, [3500, 4500, 4750, 5000], [max(p["pb"], .02), p["ph"], p["ph"], 0])
        g = np.where(x <= 3500, bas, np.minimum(haut, bas))
        m = o * (1 + np.outer(np.interp(y, [3000, 5500], [0, 1]), g))
        out.append(("consigne_turbo", c, np.maximum(np.minimum(m, p["pm"] / E["turbo"]), o)))
    for c in R["turbo_max"]:
        o = c.lire(ori).astype(float)
        m = o.copy()
        for i, y in enumerate(c.axe_y if c.ny > 1 else [1013]):
            if y >= 950:                       # altitude : la protection d'origine contre la survitesse reste
                m[i, :] = np.maximum(o[i, :], np.minimum(o[i, :] + 100, (p["pm"] + 50) / E["turbo"]))
        out.append(("turbo_max", c, m))
    for c in R["consigne_rail"]:
        o = c.lire(ori).astype(float)
        w = np.interp(np.array(c.axe_y, float), [2500, 4000], [0, .04])
        out.append(("consigne_rail", c, np.maximum(np.minimum(o * (1 + w[:, None]), M["rail_max_bar"] / E["rail"]), o)))
    return [(r, c, np.rint(m)) for r, c, m in out]


def _ecrire(data, mats):
    d = bytearray(data)
    for _, c, m in mats:
        d[c.data_offset:c.fin] = c.encoder(m)
    return d


def _note(k, pts, ref, M):
    """Note d'un essai pour l'objectif k ; None s'il sort des limites."""
    O = OBJECTIFS[k]
    egt = M["egt_max_c"] + O["egt"]
    lim_t = max(M["turbo_max_mbar"] + O["turbo"], M["_turbo_origine"])   # jamais sous le turbo d'origine
    n = [p for p in pts if p["regime"] >= 1500 and p["regime"] <= 4750]
    ro = {p["regime"]: p for p in ref}
    pen = 0.0
    for p in n:
        o = ro[p["regime"]]
        if p["lambda"] < min(O["lam"], o["lambda"] + 0.05) - 0.005:
            return None
        if p["turbo_mbar"] > max(lim_t, o["turbo_mbar"]) + 1 or p["bride_par"] == "durée d'injection":
            return None
        if p["egt_c"] > max(egt, o["egt_c"]) + 1 or p["couple_nm"] < o["couple_nm"] * (
                0.97 if o["lambda"] >= M["lambda_mini"] else 0.92):       # là où l'origine fume déjà, on accepte d'en perdre un peu
            return None
        pen += max(0.0, p["egt_c"] - egt) * 0.05
    moy = lambda cle, a, b: float(np.mean([p[cle] for p in n if a <= p["regime"] <= b]))
    pmax = max(p["puissance_ch"] for p in n)
    if k == "reactif":
        s = 0.6 * moy("couple_nm", 1500, 3000) + 0.25 * pmax
    elif k == "eco":
        s = moy("couple_nm", 1500, 2500) - 0.4 * max(0.0, pmax - 1.08 * max(p["puissance_ch"] for p in ref)) \
            - 0.02 * moy("turbo_mbar", 2500, 4500)
    else:
        s = pmax + 0.5 * moy("puissance_ch", 2500, 4250) + 0.05 * moy("couple_nm", 1500, 2500)
    # le turbo souffre surtout tout en haut (survitesse) et tout en bas (pompage) : chaque mbar doit se mériter
    bas = max(0.0, moy("turbo_mbar", 1750, 2250) - float(np.mean([p["turbo_mbar"] for p in ref if 1750 <= p["regime"] <= 2250])))
    return s - pen - 0.004 * moy("turbo_mbar", 3500, 4500) - (0.02 if k == "fiable" else 0.005) * bas


def chercher(base, ori, profil, cartes, materiel=None, avance=None):
    """{objectif: réglages} : une seule série d'essais, notée une fois par objectif."""
    manque = P.manquants(profil)
    if manque:
        raise ValueError("Profil incomplet : " + ", ".join(P.ROLES[m][0] for m in manque))
    M = {**P.MOTEUR_DEFAUT, **profil["moteur"]}
    m = materiel or {}
    emb = int(m.get("embrayage_nm") or 0)
    if emb > 0:
        M["limite_embrayage_nm"] = emb
    complet = bool(m.get("intercooler")) and bool(m.get("ligne"))
    R = _roles(profil, cartes)
    ref = banc.simuler(ori, profil, cartes)["points"]
    t0 = M["_turbo_origine"] = max(float(c.lire(ori).max()) for c in R["consigne_turbo"]) * P.ECHELLES["turbo"]
    plafond = M["turbo_max_mbar"] if complet else min(M["turbo_max_mbar"], t0 + 60)
    essais = []
    combis = list(itertools.product(*GRILLE.values()))
    for i, v in enumerate(combis):
        p = dict(zip(GRILLE, v))
        if not complet and (p["gt"] > 0.12 or p["lam"] < 1.08 or p["ph"] > 0.06 or p["pb"] > 0.08):
            continue
        p = {**p, "pm": max(t0, plafond - p["dp"]), "pedale": 0.0}
        d = _ecrire(base, matrices(ori, R, M, p))
        essais.append((p, banc.simuler(bytes(d), profil, cartes)["points"]))
        if avance and i % 40 == 0:
            avance(i, len(combis))
    out = {}
    for k, O in OBJECTIFS.items():
        notes = [(s, i) for i, (p, pts) in enumerate(essais) if (s := _note(k, pts, ref, M)) is not None]
        if notes:
            out[k] = {**essais[max(notes)[1]][0], "pedale": O["pedale"]}
    return {"reglages": out, "essais": len(essais), "moteur": M, "complet": complet, "R": R}


def appliquer(data, ori, profil, cartes, reglage, M, R):
    """Écrit le réglage dans data (bytearray) et rend les lignes de journal."""
    journal = []
    for role, c, m in matrices(ori, R, M, reglage):
        a = c.lire(bytes(data)).astype(float)
        if (a != m).any():
            data[c.data_offset:c.fin] = c.encoder(m)
            journal.append({"carte": c.nom, "role": P.ROLES[role][0], "max_avant": int(a.max()), "max_apres": int(m.max()),
                            "cellules_changees": int((a != m).sum())})
    return journal


def pedale_a(data, profil, cartes, regime, pct):
    c = _carte(cartes, P.adresses(profil, "demande_conducteur")[0])
    return banc._interp2(c, c.lire(data).astype(float), regime, float(c.axe_y[-1]) * pct / 100) * P.ECHELLES["couple"]


def fiche(k, data, ori, actuel, profil, cartes):
    """Gains et pertes d'un réglage, en clair, face à l'origine (et à la carto ouverte si elle est modifiée)."""
    b = banc.banc(bytes(data), profil, ori)
    pt = lambda r: {p["regime"]: p for p in r["points"] if p["regime"] >= 1500}
    n, o = pt(b["modifie"]), pt(b["reference"])
    a = pt(banc.banc(actuel, profil, ori)["modifie"]) if actuel is not None else None
    haut = lambda r, cle, f=max: f(p[cle] for p in r.values())
    res = lambda r: {"puissance_ch": round(haut(r, "puissance_ch")), "couple_nm": round(haut(r, "couple_nm")),
                     "lambda_mini": round(haut(r, "lambda", min), 2), "echappement_c": round(haut(r, "egt_c")),
                     "couple": {x: round(r[x]["couple_nm"]) for x in (1500, 2000, 3000, 4000) if x in r}}
    f = {"objectif": k, "titre": OBJECTIFS[k]["titre"], "but": OBJECTIFS[k]["but"], "nouveau": res(n), "origine": res(o),
         "pedale_40": {"origine": round(pedale_a(ori, profil, cartes, 2000, 40)),
                       "nouveau": round(pedale_a(bytes(data), profil, cartes, 2000, 40))},
         "verdict": b["verdict"], "alertes": [x["texte"] for x in b["alertes"] if x["niveau"] != "ok"]}
    if a:
        f["ouverte"] = res(a)
        f["pedale_40"]["ouverte"] = round(pedale_a(actuel, profil, cartes, 2000, 40))
    moins = []
    if f["nouveau"]["couple"].get(1500, 0) < f["origine"]["couple"].get(1500, 0) - 2:
        moins.append("un peu moins de couple à 1500 tr/min que l'origine")
    pire = [x for x in n if n[x]["egt_c"] > o[x]["egt_c"] + 10]
    if pire:
        moins.append(f"échappement plus chaud que l'origine : {banc._plages(pire)}")
    fume = [x for x in n if n[x]["lambda"] < o[x]["lambda"] - 0.03]
    if fume:
        moins.append(f"un peu plus de fumée possible que l'origine : {banc._plages(fume)}")
    f["pertes"] = moins
    if k == "eco":
        f["note"] = NOTE_ECO
    return f


def cassures_pedale(data, ori, profil, cartes):
    """À mi-pédale : entre deux appuis ou deux régimes voisins, la demande saute bien plus que sur l'origine."""
    pires = {}
    for a in P.adresses(profil, "demande_conducteur"):
        c = _carte(cartes, a)
        if c is None or c.ny < 4:
            continue
        m, o = (c.lire(d).astype(float) * P.ECHELLES["couple"] for d in (data, ori))
        x, u = np.array(c.axe_x, float), np.array(c.axe_y, float) / max(1.0, float(c.axe_y[-1])) * 100
        for ax in (0, 1):
            d, e = np.diff(m, axis=ax), np.diff(o, axis=ax)
            ex = np.abs(d) - 1.3 * np.abs(e) - 20
            for i, j in zip(*np.where(ex > 0)):
                i2, j2 = (i + 1, j) if ax == 0 else (i, j + 1)
                if not (1500 <= x[j] and x[j2] <= 4750 and 10 <= u[i] and u[i2] <= 90) or u[i] == u[i2] and ax == 0:
                    continue
                if ex[i, j] > pires.get(ax, (0,))[0]:
                    pires[ax] = (float(ex[i, j]), float(d[i, j]), x[j], x[j2], u[i], u[i2])
    out = []
    if 0 in pires:
        _, d, x, _, u1, u2 = pires[0]
        out.append(f"Pédale : la demande saute de {d:.0f} Nm entre {u1:.0f} et {u2:.0f} % d'appui à {x:.0f} tr/min, bien plus que "
                   "sur l'origine. La réponse sera brusque : à lisser.")
    if 1 in pires:
        _, d, x1, x2, u1, _ = pires[1]
        out.append(f"Pédale : à {u1:.0f} % d'appui, la demande {'chute' if d < 0 else 'saute'} de {abs(d):.0f} Nm entre {x1:.0f} et "
                   f"{x2:.0f} tr/min, bien plus que sur l'origine : à lisser.")
    return out
