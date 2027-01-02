"""Identification des cartes par un log.

Principe : une carte de consigne (turbo, rail, air, avance…) donne, aux points de fonctionnement relevés
(régime, quantité, pédale…), la même forme que la consigne lue sur la voiture.
Pour chaque carte du fichier et chaque combinaison d'entrées du log, MapGab interpole la carte aux points
du log et mesure la ressemblance (R²) avec chaque consigne. Les échelles (brut calculateur ↔ unités du log)
sont trouvées automatiquement ; la comparaison ne dépend pas de l'échelle des valeurs.
Une carte n'est retenue que si elle explique la consigne nettement mieux qu'une simple combinaison des entrées."""
import re

import numpy as np

# consignes reconnues dans les noms de colonnes -> rôle MapGab (ou étiquette)
CIBLES = [
    ("turbo", ["turbo demand", "consigne turbo", "boost desired", "pression turbo demandée", "suralimentation demand"], "consigne_turbo"),
    ("rail", ["rampe demand", "rail demand", "consigne rail", "rail desired"], "consigne_rail"),
    ("air", ["masse d'air demand", "air demand", "consigne air", "maf desired"], "consigne_air_egr"),
    ("quantite", ["quantité injectée demand", "quantite demand", "quantité demand"], "quantite_demandee"),
    ("avance", ["avance injection", "début injection", "soi"], "avance"),
    ("egr", ["egr", "vanne egr"], "commande_egr"),
    ("couple", ["couple demandé", "driver demand"], "demande_conducteur"),
    ("ralenti", ["consigne ralenti", "régime ralenti consigne", "régime de ralenti demandé", "ralenti demand",
                 "idle speed set", "idle speed desired", "régime ralenti théorique"], "consigne_ralenti"),
]
ENTREES = ["régime", "regime", "rpm", "quantité injectée totale", "quantité injectée", "quantite", "pédale", "pedale",
           "pression atmosph", "masse d'air mesurée", "charge", "pression turbo mesurée", "pression de rampe mesurée",
           "température air", "vitesse", "pression collecteur", "température moteur", "température eau",
           "température liquide", "coolant"]
MULT = (1, 2.5, 4, 0.83, 1.2, 1.25, 0.8)
ECHELLES = sorted({m * 10 ** n for n in range(-3, 4) for m in MULT})


def _num(col):
    return np.array([np.nan if v is None else v for v in col], float)


def _echelles(axe, v):
    """Facteurs k plausibles pour que v*k couvre l'axe brut de la carte."""
    a = np.asarray(axe, float)
    if len(a) < 2 or not np.all(np.diff(a) > 0):
        return []
    vv = v[~np.isnan(v)]
    if len(vv) < 10:
        return []
    p5, p95 = np.percentile(vv, [5, 95])
    if p95 - p5 <= 0:
        return []
    span = a[-1] - a[0]
    out = []
    for k in ECHELLES:
        lo, hi = p5 * k, p95 * k
        if lo >= a[0] - 0.15 * span and hi <= a[-1] + 0.15 * span and (hi - lo) >= 0.2 * span:
            out.append(((hi - lo) / span, k))
    out.sort(reverse=True)
    ks = [k for _, k in out[:4]]
    if 1 in [k for _, k in out] and 1 not in ks:
        ks.append(1)                     # même unité : toujours essayé
    return ks


def _interp(axe, v):
    """Indices fractionnaires (bornés) de v sur l'axe."""
    a = np.asarray(axe, float)
    return np.interp(v, a, np.arange(len(a)))


def _bilineaire(Z, fx, fy):
    ny, nx = Z.shape
    x0 = np.clip(np.floor(fx).astype(int), 0, nx - 1); x1 = np.clip(x0 + 1, 0, nx - 1)
    y0 = np.clip(np.floor(fy).astype(int), 0, ny - 1); y1 = np.clip(y0 + 1, 0, ny - 1)
    tx, ty = fx - x0, fy - y0
    return (Z[y0, x0] * (1 - tx) * (1 - ty) + Z[y0, x1] * tx * (1 - ty) + Z[y1, x0] * (1 - tx) * ty + Z[y1, x1] * tx * ty)


def _r2(pred, cible):
    if np.std(pred) < 1e-9:
        return 0.0
    c = np.corrcoef(pred, cible)[0, 1]
    return float(c * c) if c > 0 else 0.0


def _r2_lin(X, cible):
    """R² d'une régression linéaire des entrées seules (référence à battre)."""
    A = np.column_stack(X + [np.ones(len(cible))])
    coef, *_ = np.linalg.lstsq(A, cible, rcond=None)
    res = cible - A @ coef
    tot = np.sum((cible - cible.mean()) ** 2)
    return float(1 - np.sum(res ** 2) / tot) if tot > 0 else 0.0


def _preuve(D, r, masque=None):
    """Points anonymes qui prouvent la carte r (voir certificat.py)."""
    from .certificat import points
    ix, iy, it = r.pop("_i")
    m = ~(np.isnan(D[ix]) | np.isnan(D[it]) | (np.isnan(D[iy]) if iy is not None else False))
    if masque is not None:
        m &= masque
    return {"r2": r["r2"], "pts": points(D[ix][m] * r["echelle_x"], D[iy][m] * r["echelle_y"] if iy is not None else None, D[it][m])}


def identifier(cartes, data, log, max_par_cible=3, prog=None):
    cols = log["colonnes"]
    D = [_num(c) for c in log["donnees"]]
    noms = [c.lower() for c in cols]
    cibles = []
    for cle, motifs, role in CIBLES:
        for i, n in enumerate(noms):
            if any(m in n for m in motifs) and np.nanstd(D[i]) > 1e-6:
                cibles.append((i, cle, role)); break
    entrees = [i for i, n in enumerate(noms) if i and any(m in n for m in ENTREES) and np.nanstd(D[i]) > 1e-6
               and i not in [c[0] for c in cibles]]
    if not cibles:
        return {"erreur": "Le log ne contient aucune consigne reconnue (turbo / rampe / air demandés, avance…). "
                          "Enregistre-le en mode Fiat avec ces paramètres cochés.", "cibles": [], "entrees": [cols[i] for i in entrees]}
    if not entrees:
        return {"erreur": "Le log ne contient pas d'entrées (régime, quantité, pédale…)", "cibles": [], "entrees": []}
    qualite = qualite_log(log)
    # log lent (paramètres lus l'un après l'autre) : on ne garde que les points stables, sinon régime et
    # consigne ne correspondent pas au même instant
    if qualite["cadence_s"] > 1.0:
        m = np.ones(len(D[0]), bool)
        for i in entrees:
            v = D[i]
            vv = v[~np.isnan(v)]
            if len(vv) < 10:
                continue
            tol = 0.12 * (np.percentile(vv, 95) - np.percentile(vv, 5) + 1e-9)
            d = np.abs(np.diff(v)) < tol
            m[1:] &= d; m[:-1] &= d
        if m.sum() >= 20:
            D = [np.where(m, v, np.nan) for v in D]
            qualite["points_stables"] = int(m.sum())

    resultats = {cle: [] for _, cle, _ in cibles}
    # une entrée qui recopie déjà la consigne (ex. turbo mesuré ≈ turbo demandé) ne doit pas servir à l'expliquer
    suiveuses = {}
    for it, _, _ in cibles:
        s = set()
        for ie in entrees:
            m = ~(np.isnan(D[ie]) | np.isnan(D[it]))
            if m.sum() > 10 and abs(np.corrcoef(D[ie][m], D[it][m])[0, 1]) > 0.9:
                s.add(ie)
        suiveuses[it] = s
    for n_c, c in enumerate(cartes, 1):
        if prog and n_c % 5 == 0:
            prog(n_c, len(cartes))
        if c.nx < 4 or (c.ny > 1 and c.ny < 3):
            continue
        try:
            Z = c.lire(data).astype(float)
        except Exception:  # noqa
            continue
        if np.ptp(Z) == 0:
            continue
        combos = []
        for ix in entrees:
            for kx in _echelles(c.axe_x, D[ix]):
                if c.ny == 1:
                    combos.append((ix, kx, None, None))
                else:
                    for iy in entrees:
                        if iy == ix:
                            continue
                        for ky in _echelles(c.axe_y, D[iy]):
                            combos.append((ix, kx, iy, ky))
        for ix, kx, iy, ky in combos:
            for it, cle, role in cibles:
                if ix in suiveuses[it] or (iy is not None and iy in suiveuses[it]):
                    continue
                m = ~(np.isnan(D[ix]) | np.isnan(D[it]) | (np.isnan(D[iy]) if iy is not None else False))
                if m.sum() < 15:
                    continue
                fx = _interp(c.axe_x, D[ix][m] * kx)
                if c.ny == 1:
                    pred = np.interp(D[ix][m] * kx, np.asarray(c.axe_x, float), Z[0])
                else:
                    pred = _bilineaire(Z, fx, _interp(c.axe_y, D[iy][m] * ky))
                cible = D[it][m]
                r2 = _r2(pred, cible)
                if r2 < 0.8:
                    continue
                base = _r2_lin([D[ix][m]] + ([D[iy][m]] if iy is not None else []), cible)
                gain = r2 - base
                if base > 0.97 or (r2 < 0.97 and gain < 0.03) or gain < 0.005:
                    continue
                resultats[cle].append({"carte": c.nom, "offset": c.offset, "taille": f"{c.nx}×{c.ny}",
                                       "entree_x": cols[ix], "echelle_x": kx,
                                       "entree_y": cols[iy] if iy is not None else "", "echelle_y": ky,
                                       "r2": round(r2, 4), "gain_sur_lineaire": round(gain, 4),
                                       "confiance": round(min(1.0, 0.6 * r2 + 0.4 * min(1, max(0, gain) * 10 + (0.5 if r2 > 0.99 else 0))), 2),
                                       "consigne": cols[it], "role": role, "_i": (ix, iy, it)})
    out = []
    for it, cle, role in cibles:
        meilleurs = {}
        for r in sorted(resultats[cle], key=lambda r: (-r["r2"], -r["gain_sur_lineaire"])):
            meilleurs.setdefault(r["offset"], r)
        top = list(meilleurs.values())[:max_par_cible]
        for i, r in enumerate(top):    # « sûr » si nettement devant le suivant
            marge = r["r2"] - (top[i + 1]["r2"] if i + 1 < len(top) else 0.8)
            r["certitude"] = "sûre" if i == 0 and r["r2"] > 0.99 and marge > 0.01 else ("probable" if i == 0 and r["r2"] > 0.97 else "possible")
            r["preuve"] = _preuve(D, r)
        out.append({"consigne": cols[it], "role": role, "candidats": top})
    out += identifier_derivees(cartes, data, cols, D, max_par_cible)
    return {"cibles": out, "entrees": [cols[i] for i in entrees], "points": int(len(D[0])), "qualite": qualite}


# ----------------------------------------------------------------------
# Cartes sans consigne affichée : on les retrouve par le comportement du moteur
#   - limiteur de couple  : couple demandé à pleine pédale = f(régime)
#   - limiteur de fumée   : quantité demandée à pleine pédale = f(régime, masse d'air)
#   - couple → quantité   : quantité demandée en charge partielle = f(régime, couple demandé)
# ----------------------------------------------------------------------
def _col(noms, motifs, exclure=()):
    for m in motifs:
        for i, n in enumerate(noms):
            if m in n and not any(e in n for e in exclure):
                return i
    return None


def _ajuster(cartes, data, D, ix, iy, it, masque, dim):
    res = []
    for c in cartes:
        if (dim == 1) != (c.ny == 1) or c.nx < 4:
            continue
        try:
            Z = c.lire(data).astype(float)
        except Exception:  # noqa
            continue
        if np.ptp(Z) == 0:
            continue
        m = masque & ~(np.isnan(D[ix]) | np.isnan(D[it]) | (np.isnan(D[iy]) if iy is not None else False))
        if m.sum() < 12:
            continue
        for kx in _echelles(c.axe_x, D[ix][m]):
            kys = [None] if dim == 1 else _echelles(c.axe_y, D[iy][m])
            for ky in kys:
                if dim == 1:
                    pred = np.interp(D[ix][m] * kx, np.asarray(c.axe_x, float), Z[0])
                else:
                    pred = _bilineaire(Z, _interp(c.axe_x, D[ix][m] * kx), _interp(c.axe_y, D[iy][m] * ky))
                r2 = _r2(pred, D[it][m])
                if r2 < 0.8:
                    continue
                base = _r2_lin([D[ix][m]] + ([D[iy][m]] if iy is not None else []), D[it][m])
                if base > 0.97 or r2 - base < 0.01:
                    continue
                res.append({"carte": c.nom, "offset": c.offset, "taille": f"{c.nx}×{c.ny}", "r2": round(r2, 4),
                            "gain_sur_lineaire": round(r2 - base, 4), "echelle_x": kx, "echelle_y": ky})
    meilleurs = {}
    for r in sorted(res, key=lambda r: -r["r2"]):
        meilleurs.setdefault(r["offset"], r)
    return list(meilleurs.values())


def identifier_derivees(cartes, data, cols, D, max_par_cible=3):
    noms = [c.lower() for c in cols]
    i_rpm = _col(noms, ["régime moteur", "régime", "rpm"])
    i_ped = _col(noms, ["pédale", "pedale"])
    i_qd = _col(noms, ["quantité injectée demandée", "quantité demandée", "quantite demand"])
    i_cd = _col(noms, ["couple demandé", "driver demand"])
    i_air = _col(noms, ["masse d'air mesurée", "débit d'air", "masse d'air"], exclure=["demand"])
    if i_rpm is None or i_ped is None:
        return []
    ped = D[i_ped]
    pmax = np.nanpercentile(ped, 98) if np.isfinite(ped).any() else 0
    plein = ped >= 0.9 * pmax if pmax > 0 else np.zeros(len(ped), bool)
    partiel = (ped > 0.05 * pmax) & (ped < 0.75 * pmax) if pmax > 0 else np.zeros(len(ped), bool)
    taches = []
    if i_cd is not None:
        taches.append(("Couple demandé à pleine pédale", "limiteur_couple", i_rpm, None, i_cd, plein, 1))
    if i_qd is not None and i_air is not None:
        taches.append(("Quantité demandée à pleine pédale", "limiteur_fumee", i_rpm, i_air, i_qd, plein, 2))
    if i_qd is not None and i_cd is not None:
        taches.append(("Quantité demandée en charge partielle", "couple_vers_quantite", i_rpm, i_cd, i_qd, partiel, 2))
    out = []
    for libelle, role, ix, iy, it, masque, dim in taches:
        top = _ajuster(cartes, data, D, ix, iy, it, masque, dim)[:max_par_cible]
        for i, r in enumerate(top):
            r["_i"] = (ix, iy, it)
            r["preuve"] = _preuve(D, r, masque)
            marge = r["r2"] - (top[i + 1]["r2"] if i + 1 < len(top) else 0.8)
            r.update(entree_x=cols[ix], entree_y=cols[iy] if iy is not None else "", consigne=libelle, role=role,
                     confiance=round(r["r2"], 2),
                     certitude="sûre" if i == 0 and r["r2"] > 0.985 and marge > 0.01 else
                     ("probable" if i == 0 and r["r2"] > 0.95 else "possible"))
        out.append({"consigne": libelle, "role": role, "candidats": top,
                     "points": int(np.sum(masque))})
    return out


# ----------------------------------------------------------------------
# Logs numérotés pour compléter le profil d'un stage
# ----------------------------------------------------------------------
STAGES_ROLES = {
    "1": ["demande_conducteur", "limiteur_couple", "couple_vers_quantite", "limiteur_fumee", "consigne_turbo"],
    "2": ["demande_conducteur", "limiteur_couple", "couple_vers_quantite", "limiteur_fumee", "consigne_turbo",
          "turbo_max", "consigne_rail"],
    "3": ["demande_conducteur", "limiteur_couple", "couple_vers_quantite", "limiteur_fumee", "consigne_turbo",
          "turbo_max", "consigne_rail", "duree_injection"],
}
STAGES_ROLES["4"] = STAGES_ROLES["3"]
LOGS_PROFIL = [
    {"numero": 1, "titre": "Demande conducteur", "roles": ["demande_conducteur"],
     "signaux": ["regime", "pedale", "couple_dem"], "cles": ["couple_dem", "regime", "pedale"],
     "conduite": "En 3e, pédale tenue fixe à 20 %, 40 %, 60 % puis 80 %, chaque fois de 1200 à 3500 tr/min. 2 à 3 minutes."},
    {"numero": 2, "titre": "Pleine charge : limiteurs de couple et de fumée", "roles": ["limiteur_couple", "limiteur_fumee"],
     "signaux": ["regime", "pedale", "quantite_dem", "couple_dem", "air_mes"], "cles": ["regime", "pedale", "quantite_dem", "air_mes"],
     "conduite": "Moteur chaud, en 3e puis en 4e : 3 accélérations pied au plancher de 1300 à 4500 tr/min. Route fermée ou circuit."},
    {"numero": 3, "titre": "Conversion couple → quantité", "roles": ["couple_vers_quantite"],
     "signaux": ["regime", "pedale", "couple_dem", "quantite_dem"], "cles": ["couple_dem", "quantite_dem", "regime", "pedale"],
     "conduite": "Charges partielles variées : accélérations douces et reprises entre 1200 et 3500 tr/min, pédale entre 10 et 70 %. 3 minutes."},
    {"numero": 4, "titre": "Turbo : consigne et pression maxi", "roles": ["consigne_turbo", "turbo_max"],
     "signaux": ["regime", "quantite", "turbo_cons", "turbo_mes", "patm"], "cles": ["turbo_cons", "regime"],
     "conduite": "En 3e : accélérations à mi-pédale puis pied au plancher de 1300 à 4500 tr/min, et quelques phases stabilisées."},
    {"numero": 5, "titre": "Pression de rail", "roles": ["consigne_rail"],
     "signaux": ["regime", "quantite", "rail_cons", "rail_mes"], "cles": ["rail_cons", "regime"],
     "conduite": "Ralenti 20 s, puis accélérations progressives et pied au plancher de 1300 à 4500 tr/min."},
    {"numero": 6, "titre": "Masse d'air et EGR (lecture seule)", "roles": ["consigne_air_egr"],
     "signaux": ["regime", "quantite", "air_cons", "air_mes", "pedale"], "cles": ["air_cons", "regime"],
     "conduite": "Moteur chaud : ralenti 20 s, puis charges partielles stables (pédale 15 à 40 %) entre 1200 et 3000 tr/min, "
                 "quelques reprises douces. 3 minutes. (Identifiée pour comprendre la carto : MapGab ne la modifie jamais.)"},
    {"numero": 7, "titre": "Régime de ralenti", "roles": ["consigne_ralenti"],
     "signaux": ["regime", "ralenti_cons", "t_moteur"], "cles": ["ralenti_cons", "t_moteur"],
     "conduite": "Idéalement moteur froid : démarre et laisse tourner au ralenti, sans toucher la pédale, jusqu'à ce que le "
                 "moteur soit chaud (10 à 15 minutes). Le log suit la baisse du ralenti avec la température."},
]
# « Log seul » : les mêmes logs, rangés par catégorie, pour identifier TOUTES les cartes loggables d'une carto
CATEGORIES_LOG = [
    ("Couple et pédale", [1, 3]),
    ("Pleine charge (limiteurs)", [2]),
    ("Suralimentation (turbo)", [4]),
    ("Injection (rail)", [5]),
    ("Air et EGR", [6]),
    ("Ralenti", [7]),
]
NON_LOGGABLES = {"duree_injection": "la durée d'injection se lit dans le fichier (pas de consigne visible en log) : "
                                     "MapGab la propose d'après la bibliothèque, à valider dans l'onglet Profil"}


def plan_stage(stage, roles_ok, canaux=None, lent=False, faits=None, moteur=None):
    """Liste numérotée des logs à faire pour pouvoir appliquer le stage. roles_ok : rôles déjà connus. moteur : voir motorisation.py."""
    from . import motorisation as MO
    faits = faits or {}
    requis = [r for r in STAGES_ROLES.get(str(stage), STAGES_ROLES["1"]) if r not in MO.absents(moteur)]
    manque = [r for r in requis if r not in roles_ok]
    limite = MAX_CANAUX_KLINE + 1 if lent else MAX_CANAUX
    logs = []
    for L in filter(None, (MO.adapter(x, moteur) for x in LOGS_PROFIL)):
        a_faire = [r for r in L["roles"] if r in manque]
        if not a_faire:
            continue
        item = {"numero": L["numero"], "titre": L["titre"], "roles": a_faire, "conduite": L["conduite"],
                "signaux": [SIGNAUX[s][0] for s in L["signaux"]], "fait": faits.get(str(L["numero"])),
                "canaux": [], "manquants": [], "possible": True}
        if canaux is not None:
            absents = [SIGNAUX[k][0] for k in L["cles"] if not _trouver(k, canaux)]
            if absents:
                item["possible"] = False
                item["impossible"] = ("non réalisable avec cette connexion : il faut " + ", ".join(absents)
                                      + " (essaie le protocole constructeur ou une autre interface)")
            for s_ in L["signaux"]:
                c = _trouver(s_, canaux)
                if c and c["id"] not in item["canaux"] and len(item["canaux"]) < limite:
                    item["canaux"].append(c["id"])
                    item.setdefault("canaux_det", []).append({"id": c["id"], "nom": c["nom"], "signal": SIGNAUX[s_][0]})
                elif not c:
                    item["manquants"].append(SIGNAUX[s_][0])
        if not item["possible"]:
            item["canaux"] = []
        logs.append(item)
    for i, l in enumerate(logs, 1):
        l["ordre"] = i
    return {"stage": str(stage), "manque": manque, "logs": logs, "note": MO.note(moteur),
            "non_loggables": {r: NON_LOGGABLES[r] for r in manque if r in NON_LOGGABLES}}


def cadence(n, lent):
    """Mesures par seconde estimées pour n paramètres (K-line : ~0,25 s par paramètre ; CAN : ~0,05 s)."""
    return round(1.0 / max(n * (0.25 if lent else 0.05), 0.05), 1) if n else 0.0


def plan_seul(roles_ok, canaux=None, lent=False, faits=None, moteur=None):
    """Tous les logs d'identification, rangés par catégorie. Pour chaque étape : rôles à identifier ou déjà
    connus, paramètres présélectionnés (cochés) dans la limite qui garde une lecture rapide, conduite à suivre."""
    from . import motorisation as MO
    faits = faits or {}
    roles_ok = set(roles_ok or [])
    limite = MAX_CANAUX_KLINE if lent else MAX_CANAUX
    par_num = {L["numero"]: MO.adapter(L, moteur) for L in LOGS_PROFIL}
    cats, ordre = [], 0
    for titre_cat, nums in CATEGORIES_LOG:
        etapes = []
        for num in nums:
            L = par_num[num]
            if not L:
                continue
            roles = L["roles"]
            ordre += 1
            item = {"numero": num, "ordre": ordre, "titre": L["titre"], "categorie": titre_cat, "roles": roles,
                    "a_identifier": [r for r in roles if r not in roles_ok], "connus": [r for r in roles if r in roles_ok],
                    "conduite": L["conduite"], "signaux": [SIGNAUX[x][0] for x in L["signaux"]],
                    "fait": faits.get(str(num)), "canaux": [], "canaux_det": [], "autres": [], "manquants": [],
                    "possible": True, "nom_log": f"log{num}_{re.sub(r'[^a-z0-9]+', '_', L['titre'].lower()).strip('_')[:30]}"}
            if canaux is not None:
                absents = [SIGNAUX[k][0] for k in L["cles"] if not _trouver(k, canaux)]
                if absents:
                    item["possible"] = False
                    item["impossible"] = ("pas faisable avec cette connexion : il manque " + ", ".join(absents)
                                          + " (essaie le protocole constructeur, le mode Fiat/Alfa/Lancia ou une autre interface)")
                for s_ in sorted(L["signaux"], key=lambda x: x not in L["cles"]):   # indispensables d'abord
                    c = _trouver(s_, canaux)
                    if c and c["id"] not in item["canaux"]:
                        d = {"id": c["id"], "nom": c["nom"], "signal": SIGNAUX[s_][0], "cle": s_ in L["cles"]}
                        if len(item["canaux"]) < limite:
                            item["canaux"].append(c["id"])
                            item["canaux_det"].append(d)
                        else:
                            item["autres"].append(d)          # utile mais décoché : la lecture resterait rapide
                    elif not c:
                        item["manquants"].append(SIGNAUX[s_][0])
                item["cadence"] = cadence(len(item["canaux"]), lent)
            etapes.append(item)
        if etapes:
            cats.append({"titre": titre_cat, "etapes": etapes})
    tous = [e for c in cats for e in c["etapes"]]
    return {"categories": cats, "total": len(tous), "faits": sum(1 for e in tous if e["fait"]),
            "a_identifier": sorted({r for e in tous for r in e["a_identifier"]}), "limite": limite, "lent": lent,
            "note": MO.note(moteur)}


def qualite_log(log):
    """Cadence et plage couverte : explique pourquoi un log ne suffit pas, et quoi refaire."""
    cols = log["colonnes"]
    D = [_num(c) for c in log["donnees"]]
    t = D[0]
    cad = float(np.nanmedian(np.diff(t))) if len(t) > 2 else 0.0
    q = {"cadence_s": round(cad, 2), "points": int(len(t)), "conseils": []}
    ir = next((i for i, c in enumerate(cols) if "régime" in c.lower() or "rpm" in c.lower()), None)
    if ir is not None:
        r = D[ir][~np.isnan(D[ir])]
        if len(r):
            q["regime"] = [int(np.percentile(r, 2)), int(np.percentile(r, 98))]
            if q["regime"][1] < 3200:
                q["conseils"].append(f"le régime n'est monté qu'à {q['regime'][1]} tr/min : fais des accélérations jusqu'à 4000-4500 tr/min")
    if cad > 1.0:
        n = len(cols) - 1
        q["conseils"].append(f"une mesure toutes les {cad:.1f} s ({n} paramètres lus l'un après l'autre) : régime et consigne ne "
                             "sont pas lus au même instant. Utilise le log de reconnaissance (4-5 paramètres seulement)")
    if len(t) < 150:
        q["conseils"].append("log court : roule 3 à 5 minutes")
    return q


# ======================================================================
# Plan de log : quels paramètres enregistrer pour confirmer les cartes manquantes
# ======================================================================
SIGNAUX = {   # signal -> (libellé, mots-clés dans le nom des canaux, par ordre de préférence)
    "regime": ("Régime moteur", ["régime moteur", "régime"]),
    "pedale": ("Pédale d'accélérateur", ["pédale"]),
    "quantite": ("Quantité injectée", ["quantité injectée totale", "quantité injectée"]),
    "charge": ("Charge moteur", ["charge moteur"]),
    "patm": ("Pression atmosphérique", ["pression atmosph"]),
    "couple_dem": ("Couple demandé (conducteur)", ["couple demandé"]),
    "turbo_cons": ("Consigne turbo", ["consigne turbo", "pression turbo demandée"]),
    "turbo_mes": ("Pression turbo mesurée", ["pression turbo mesurée", "pression collecteur absolue", "pression collecteur"]),
    "rail_cons": ("Consigne rail", ["consigne rail", "pression de rampe demandée"]),
    "rail_mes": ("Pression rail mesurée", ["pression de rampe mesurée", "pression rampe"]),
    "quantite_dem": ("Quantité demandée", ["quantité injectée demandée"]),
    "air_cons": ("Masse d'air demandée", ["masse d'air demandée"]),
    "air_mes": ("Masse d'air mesurée", ["masse d'air mesurée", "débit d'air"]),
    "avance": ("Avance injection", ["avance injection"]),
    "t_moteur": ("Température moteur", ["température moteur", "température eau", "température liquide", "coolant"]),
    "ralenti_cons": ("Consigne de ralenti", ["consigne ralenti", "régime ralenti consigne", "régime de ralenti demandé",
                                              "idle speed set", "idle speed desired"]),
}
# rôle -> (signaux indispensables, signaux utiles) ; la consigne est toujours le premier indispensable
BESOINS = {
    "demande_conducteur": (["couple_dem", "regime", "pedale"], []),
    "consigne_turbo": (["turbo_cons", "regime"], ["quantite", "charge", "pedale", "patm", "turbo_mes"]),
    "consigne_rail": (["rail_cons", "regime"], ["quantite", "charge", "pedale", "rail_mes"]),
    "consigne_ralenti": (["ralenti_cons", "t_moteur"], ["regime"]),
    "consigne_air_egr": (["air_cons", "regime"], ["quantite", "pedale", "air_mes"]),
}
CONSEIL_CONDUITE = ("Moteur chaud, sur route fermée ou circuit : 1) ralenti 20 s ; 2) en 3e, accélérations à mi-pédale "
                    "de 1200 à 3500 tr/min ; 3) deux accélérations pied au plancher de 1300 à 4500 tr/min ; "
                    "4) phases à pédale constante (25 %, 50 %, 75 %) à différents régimes ; 5) décélération pied levé. "
                    "3 à 5 minutes suffisent. Arrête le log : MapGab analyse tout seul.")
MAX_CANAUX = 8          # CAN (rapide)
MAX_CANAUX_KLINE = 4    # K-line : chaque paramètre coûte ~0,25 s, il faut rester sous ~1 s par mesure


def _trouver(signal, canaux):
    for mot in SIGNAUX[signal][1]:
        for c in canaux:
            if mot in c["nom"].lower():
                return c
    return None


def plan(roles, canaux=None, lent=False):
    """roles : rôles à confirmer. canaux : paramètres de la connexion en cours (ou None si pas connecté).
    Renvoie les signaux voulus, les canaux à cocher, et ce qui ne peut pas être mesuré."""
    voulus, utiles = [], []
    for r in roles:
        ind, ut = BESOINS.get(r, ([], []))
        voulus += [s for s in ind if s not in voulus]
        utiles += [s for s in ut if s not in utiles]
    signaux = voulus + [s for s in utiles if s not in voulus]
    out = {"roles": roles, "signaux": [{"id": s, "nom": SIGNAUX[s][0], "indispensable": s in voulus} for s in signaux],
           "canaux": [], "manquants": [], "confirmables": [], "impossibles": [], "conseil": CONSEIL_CONDUITE}
    if canaux is None:
        return out
    trouves = {}
    for s in signaux:
        c = _trouver(s, canaux)
        if c and c["id"] not in [x["id"] for x in trouves.values()]:
            trouves[s] = c
    for r in roles:
        ind = BESOINS.get(r, ([], []))[0]
        (out["confirmables"] if ind and all(s in trouves for s in ind) else out["impossibles"]).append(r)
    # canaux cochés : d'abord les indispensables des rôles confirmables, puis les utiles, dans la limite
    ordre = [s for r in out["confirmables"] for s in BESOINS[r][0]] + [s for r in out["confirmables"] for s in BESOINS[r][1]]
    ids = []
    for s in ordre:
        if s in trouves and trouves[s]["id"] not in ids and len(ids) < (MAX_CANAUX_KLINE if lent else MAX_CANAUX):
            ids.append(trouves[s]["id"])
    out["canaux"] = ids
    out["manquants"] = [SIGNAUX[s][0] for s in voulus if s not in trouves]
    return out
