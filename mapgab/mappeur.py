"""Style pro : le stage écrit comme le ferait un mappeur expérimenté, et non par pourcentages appliqués à plat.

Appris en comparant, carte par carte, une vingtaine de préparations réelles du même calculateur (1.9 JTDM 16v, EDC16C39) à
leur origine, et recoupé avec les guides publics de mise au point diesel :
  1. l'air d'abord : la demande de turbo monte de quelques centaines de mbar au plus, seulement en forte charge, peu en bas
     (pompage), et redescend en haut (survitesse) ; la pression maxi suit avec sa marge d'origine ;
  2. le gazole ensuite, calé sur l'air réellement disponible : lambda visé régime par régime. Hors pleine charge, le limiteur
     de fumée d'origine ne bouge pas (la relance reste propre) ;
  3. le couple : demande et limiteur ouverts juste ce qu'il faut, pédale progressive ;
  4. rail en forte charge, dans sa limite ; l'avance compense la moitié de l'allongement de l'injection ;
  5. les cartes jumelles (copies du turbo et du rail) reçoivent la même retouche : une copie oubliée est l'erreur classique.
La durée d'injection n'est pas rallongée : la carte d'origine est juste, la gonfler cache du gazole au calculateur."""
import numpy as np

from . import banc, profils as P

LAMBDA = {"1": ([1500, 2000, 2500, 3500, 4000, 4500, 4750], [1.10, 1.09, 1.10, 1.11, 1.12, 1.17, 1.21]),
          "2": ([1500, 2000, 2500, 3500, 4000, 4500, 4750], [1.10, 1.09, 1.09, 1.09, 1.09, 1.10, 1.13])}
TURBO_PCT = {"1": 5.5, "2": 7.5}                     # si la bibliothèque n'a rien appris pour cette famille
DEGRE = 0.0234375                                    # avance : degrés vilebrequin par unité
REGIMES = np.arange(1500, 4751, 250)


def _v(c, data):
    return c.lire(bytes(data)).astype(float)


def _signe(a):
    return np.where(a > 32767, a - 65536, a)


def _carte(cartes, a):
    c = next((c for c in cartes if a in (c.offset, c.data_offset)), None)
    return c or next((c for c in cartes if min(c.offset, c.data_offset) <= a < c.fin), None)


def _sur(c, v, x, y):
    """Valeurs de la carte c relues aux points (x, y), bornées aux axes comme dans le calculateur."""
    t = np.array([np.interp(x, np.array(c.axe_x, float), l) for l in v])
    return np.array([np.interp(y, np.array(c.axe_y, float), t[:, j]) for j in range(t.shape[1])]).T


def jumelles(data, c, cartes, portee=0x900):
    """Copies de la carte c : même taille, mêmes unités, presque les mêmes valeurs aux mêmes points, juste à côté."""
    if c.ny < 8:
        return []
    v, out = _v(c, data), []
    for k in cartes:
        if k.offset == c.offset or abs(k.offset - c.offset) > portee or (k.nx, k.ny) != (c.nx, c.ny):
            continue
        w = _v(k, data)
        if not 0.8 <= w.max() / max(1.0, v.max()) <= 1.1:
            continue
        x = np.array([a for a in k.axe_x if c.axe_x[0] <= a <= min(c.axe_x[-1], 4500) and a >= 1500], float)
        y = np.array([a for a in k.axe_y if c.axe_y[0] <= a <= c.axe_y[-1]], float)
        if len(x) < 5 or len(y) < 6:
            continue
        a, b = _sur(c, v, x, y), _sur(k, w, x, y)
        if a.std() > 0 and b.std() > 0 and np.corrcoef(a.ravel(), b.ravel())[0, 1] > 0.94 and np.abs(b / np.maximum(a, 1) - 1).mean() < 0.16:
            out.append(k)
    return out


def cartes_avance(data, cartes, durees):
    """Avance principale des 1.9 JTDM EDC16C39 : au moins 3 copies identiques qui se suivent, avant la carte de durée. Au moindre
    doute, aucune : l'avance n'est alors pas touchée."""
    if not durees:
        return []
    l = [c for c in cartes if (c.nx, c.ny) == (16, 16) and 0 < durees[0].offset - c.offset < 0x10000
         and 4000 <= c.axe_x[-1] <= 5000 and c.axe_x[0] >= 100 and 6000 <= c.axe_y[-1] <= 8500]
    for c in l:
        v = _signe(_v(c, data))
        serie = [k for k in l if k.offset >= c.offset and (k.offset - c.offset) % (c.fin - c.offset) < 8 and
                 bytes(data[k.data_offset:k.fin]) == bytes(data[c.data_offset:c.fin])]
        haut = v[-1][np.array(c.axe_x) >= 2000]
        if len(serie) >= 3 and v.min() >= -60 and 600 <= v.max() <= 1400 and (np.diff(haut) >= 0).all() and haut[-1] == v.max():
            return serie[:6]
    return []


def _lisser(y):
    """Enlève les bosses d'une courbe sans jamais la remonter."""
    y = np.array(y, float)
    for _ in range(2):
        m = y.copy()
        m[1:-1] = (y[:-2] + 2 * y[1:-1] + y[2:]) / 4
        y = np.minimum(y, m)
    return y


def _reglages(stage, ecu, M, t0):
    """Ce que ce stage demande : gain de turbo appris sur les vraies préparations, plafonds, lambda visé."""
    from . import style_pro
    s = str(stage).lower()
    n = max(1, min(8, int(s[3:] or 1))) if s.startswith("max") else 0
    cle = "1" if s == "1" else "2"
    appris = None
    try:
        appris = style_pro.recette("1" if s == "1" else "2", ecu=ecu)
    except Exception:  # noqa — sans statistiques, les valeurs relevées sur les 1.9 JTDM servent
        pass
    pct = min(9.0, max(4.0, (appris or {}).get("turbo") or TURBO_PCT[cle])) + 0.3 * n
    plafond = min(M["turbo_max_mbar"], t0 + (180 if cle == "1" else 250))      # les vraies préparations : + 125 à + 190 mbar
    x, l = LAMBDA[cle]
    return {"pct": pct, "plafond": max(t0, plafond), "lam": lambda r: np.maximum(1.07, np.interp(r, x, l) - 0.002 * n),
            "haut": (0.97, 0.925, 0.895) if cle == "1" else (0.99, 0.955, 0.925), "vif": 0.05 if cle == "1" else 0.06}


def appliquer(data, profil, stage, journal, log=print, cartes=None, embrayage=None, ecu=""):
    """Écrit le stage pro dans data (bytearray) et remplit le journal. Lève ValueError si une carte manque."""
    from .maps import trouver_cartes
    uniques = {}
    for c in list(cartes or []) + list(trouver_cartes(bytes(data), courbes=True)):
        uniques.setdefault(c.offset, c)
    cartes = list(uniques.values())
    interdit = {int(a, 16) for a in (profil.get("interdites") or {})}
    M, E, ori = {**P.MOTEUR_DEFAUT, **profil["moteur"]}, P.ECHELLES, bytes(data)

    def role(r):
        l = []
        for a in P.adresses(profil, r):
            c = _carte(cartes, a)
            if c is None:
                raise ValueError(f"Carte « {P.ROLES[r][0]} » introuvable à 0x{a:X} : réassigne-la dans l'onglet Profil")
            if c.offset in interdit or c.data_offset in interdit:
                raise ValueError(f"Carte {c.nom} protégée par le profil")
            l.append(c)
        return l

    def ecrire(c, m):
        data[c.data_offset:c.fin] = c.encoder(np.rint(m))

    pts = lambda: {p["regime"]: p for p in banc.simuler(bytes(data), profil, cartes)["points"]}
    ref = pts()
    r_ok = [n for n in REGIMES if n in ref]
    courbe = lambda d, cle: np.array([d[n][cle] for n in r_ok], float)
    R_ = np.array(r_ok, float)
    turbo, svbl, rail = role("consigne_turbo")[0], role("turbo_max"), role("consigne_rail")
    durees, fumee, lim, dem = role("duree_injection"), role("limiteur_fumee"), role("limiteur_couple")[0], role("demande_conducteur")
    t0 = float(_v(turbo, ori).max()) * E["turbo"]
    G = _reglages(stage, ecu, M, t0)
    faites = []

    # --- 1. l'air : pression visée à pleine charge, régime par régime
    p0 = courbe(ref, "turbo_mbar")
    monte = np.interp(R_, [1500, 1750, 2000, 2250, 2750, 3250, 4000, 4250], [0.2, 0.75, 1, 1.2, 1.2, 1, 1, 1.3])   # peu en bas : pompage
    toit = G["plafond"] * np.interp(R_, [3500, 4000, 4500, 4750], [1, *G["haut"]])                  # moins en haut : survitesse
    cible = np.maximum(p0, np.minimum(p0 * (1 + G["pct"] / 100 * monte), toit))
    delta = lambda x: np.interp(x, np.r_[1250, R_, 5000], np.r_[0, cible - p0, 0])

    def pousser_turbo(c):
        o = _v(c, ori)
        x, y = np.array(c.axe_x, float), np.array(c.axe_y, float)
        w = np.interp(y, [2800, 4000, 5500], [0, 0.6, 1])                                         # montée progressive avec la charge
        m = o + np.outer(w, delta(x)) / E["turbo"]
        return np.maximum(o, np.minimum(m, G["plafond"] / E["turbo"]))
    copies = jumelles(ori, turbo, cartes)
    for c in svbl:                                                                                # la limite suit, avec sa marge
        o, m = _v(c, ori), _v(c, ori)
        marge = np.interp(np.array(c.axe_x, float), R_, cible) + 50
        for i, y in enumerate(c.axe_y if c.ny > 1 else [1013]):
            if y >= 950:                                                                          # en altitude : protection d'origine
                m[i] = np.maximum(o[i], np.minimum(marge / E["turbo"], (G["plafond"] + 50) / E["turbo"]))
        faites.append(("turbo_max", c, o, m))
        ecrire(c, m)
    for c in [turbo] + copies:
        faites.append(("consigne_turbo", c, _v(c, ori), pousser_turbo(c)))
        ecrire(c, faites[-1][3])

    # --- 2. le rail : seulement en forte charge, sous la limite du circuit
    for r in rail:
        for c in [r] + jumelles(ori, r, cartes):
            o = _v(c, ori)
            w = np.interp(np.array(c.axe_y, float), [3000, 4500, 5500], [0, 0.6, 1])
            wx = np.interp(np.array(c.axe_x, float), [1250, 1750], [0, 1])
            m = np.maximum(o, np.minimum(o * (1 + 0.04 * np.outer(w, wx)), M["rail_max_bar"] / E["rail"]))
            faites.append(("consigne_rail", c, o, m))
            ecrire(c, m)

    # --- 3. le couple : ouvert avant le gazole, pour que l'air reste le vrai chef
    emb = max(M["limite_embrayage_nm"], embrayage or 0) / E["couple"]
    fmtc = role("couple_vers_quantite")[0]
    vf = _v(fmtc, ori)
    air = courbe(pts(), "air_mg")
    lam_egt = (banc.PART_ECHAPPEMENT * banc.PCI_GAZOLE / (banc.CP_GAZ * (M["egt_max_c"] - 5 - M["t_admission_c"])) - 1) / banc.STOECH
    q0 = courbe(ref, "quantite_mg")
    lam = np.maximum(G["lam"](R_), lam_egt)                                                       # fumée ET température
    lam = np.minimum(lam, air / (banc.STOECH * q0 * 1.015))                                       # l'air ajouté nettoie, sans rendre de couple
    q = air / (lam * banc.STOECH) / E["quantite"]
    couple = _lisser([min(emb, banc._couple_depuis_quantite(fmtc, vf, n, k)) for n, k in zip(R_, q)])
    # marge de 3 % jusqu'à 4000 tr/min (l'air commande) ; au-dessus, c'est le limiteur qui dessine la fin de courbe
    besoin = lambda x: np.interp(x, np.r_[1250, R_, 5000], np.r_[0, couple * np.interp(R_, [4000, 4250], [1.03, 1]), 0])
    o = _v(lim, ori)
    faites.append(("limiteur_couple", lim, o, np.maximum(np.minimum(o, emb), np.minimum(besoin(np.array(lim.axe_x, float)), emb)[None, :])))
    ecrire(lim, faites[-1][3])
    lx, lo, ln = np.array(lim.axe_x, float), _v(lim, ori).max(axis=0), _v(lim, data).max(axis=0)
    for c in dem:
        o = _v(c, ori)
        x, u = np.array(c.axe_x, float), np.array(c.axe_y, float) / max(1.0, float(c.axe_y[-1]))
        # la demande garde au-dessus du limiteur l'écart d'origine (20 à 35 Nm) : c'est le limiteur qui règle le couple, sans à-coup
        avant, apres = np.interp(x, lx, lo), np.interp(x, lx, ln)
        ecart = np.clip(o[-1] - avant, 20 / E["couple"], 35 / E["couple"])
        manque = np.where((x >= 1500) & (x <= 4750) & (apres > avant), np.maximum(0, apres + ecart - o[-1]), 0)
        for i in range(len(x) - 2, -1, -1):                                                       # pente douce vers les bas régimes
            if x[i] >= 1500:
                manque[i] = max(manque[i], manque[i + 1] - 0.024 * (x[i + 1] - x[i]) / E["couple"])
        s = np.clip((u - 0.3) / 0.55, 0, 1)
        s = s * s * (3 - 2 * s)                                                                   # montée en S : aucune marche
        vif = np.outer(np.interp(u, [.08, .3, .55, .9], [0, 1, 1, 0]), np.interp(x, [1000, 1500, 2000, 3500, 4500], [0, .7, 1, .8, 0]))
        m = o * (1 + G["vif"] * vif) + np.outer(s, manque)
        m = np.minimum(m, np.maximum(o[-1], m[-1])[None, :])
        if (np.diff(o, axis=0) >= 0).all():
            m = np.maximum.accumulate(m, axis=0)
        faites.append(("demande_conducteur", c, o, m))
        ecrire(c, m)

    # --- 4. le gazole calé sur l'air : lambda visé à pleine charge seulement
    for c in fumee:
        o = _v(c, ori)
        x, y = np.array(c.axe_x, float), np.array(c.axe_y, float) * E["air"]
        m = o.copy()
        for j, n in enumerate(x):
            if n < 1375:
                continue
            if j == len(x) - 1:                                                                   # dernière colonne : sert à tous les régimes au-dessus
                k = R_ >= n
                if k.any():                                                                      # air borné au bout de l'axe : le plus riche des lambdas visés
                    a, l_ = np.minimum(air[k], y[-1]), lam[k]
                    u = np.unique(a)
                    vise, plein = np.interp(y, u, [l_[a == b].min() for b in u]), a.min()
                else:
                    vise, plein = np.full(len(y), np.interp(n, R_, lam)), np.interp(n, R_, air)
            else:
                vise, plein = np.full(len(y), np.interp(n, R_, lam)), np.interp(n, R_, air)
            w = np.interp(y / plein, [0.78, 0.95], [0, 1]) * np.interp(n, [1250, 1500], [0, 1])     # turbo pas encore monté : anti-fumée d'origine
            v = np.minimum(vise / E["lambda"], o[:, j] + 60)
            m[:, j] = o[:, j] + (v - o[:, j]) * w
        faites.append(("limiteur_fumee", c, o, m))
        ecrire(c, m)

    # --- 5. l'avance compense la moitié de l'allongement de l'injection
    avances = cartes_avance(ori, cartes, durees)
    if avances and rail:
        fin = pts()
        plus = np.array([(fin[n]["angle_injection_deg"] or 0) - (ref[n]["angle_injection_deg"] or 0) for n in r_ok])
        deg = np.clip(plus / 2, 0, 1.2) * np.interp(R_, [1750, 2500], [0, 1])
        for c in avances:
            o = _signe(_v(c, ori))
            w = np.interp(np.array(c.axe_y, float), [3000, 5000, 6000], [0, 0.7, 1])
            m = o + np.outer(w, np.interp(np.array(c.axe_x, float), np.r_[1500, R_], np.r_[0, deg])) / DEGRE
            faites.append(("avance", c, o, np.rint(m)))
            ecrire(c, np.where(np.rint(m) < 0, np.rint(m) + 65536, np.rint(m)))

    noms = {"avance": "Avance à l'injection"}
    for r, c, o, m in faites:
        m = np.rint(m)
        if (m != o).any():
            nom = noms.get(r) or P.ROLES[r][0]
            journal.append({"carte": c.nom, "role": nom, "max_avant": int(o.max()), "max_apres": int(m.max()),
                            "cellules_changees": int((m != o).sum())})
            log(f"{nom} ({c.nom}) : {int(o.max())} → {int(m.max())}, {int((m != o).sum())} cellules")
    log(f"Style pro : turbo jusqu'à {cible.max():.0f} mbar, lambda visé {lam.min():.2f} à {lam.max():.2f}, "
        + (f"{len(copies)} copie(s) du turbo suivie(s), " if copies else "")
        + (f"avance recalée sur {len(avances)} cartes" if avances else "avance non touchée (carte non reconnue avec certitude)"))
    return journal
