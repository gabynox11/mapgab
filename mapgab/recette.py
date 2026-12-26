"""Recettes de stage automatiques, appliquées par rôle de carte (profil calculateur).
Stage 1 et 2, puis « stage max » par paliers : chaque palier n'est permis que si le log du précédent est sain
(limites.controler). Les plafonds matériels du profil (embrayage, turbo, rail, lambda) ne sont jamais dépassés."""
import numpy as np
from .maps import trouver_cartes
from . import profils as P, modif

RECETTES = {
    "1": {"demande": 10, "limiteur": 10, "fumee": -4, "lambda_plancher": 1.05, "turbo": 5, "turbo_plus_mbar": 0,
          "rail": 4, "pedale_min": 0.6, "regime_min": 1500, "regime_max": 4750},
    # Vrai stage 2 (turbo d'origine poussé à sa limite sûre, avec échangeur renforcé et ligne libérée — FAP, catalyseur
    # et EGR conservés) : ≈ +30–35 % de couple au lieu des +18 % de l'ancien « stage 2 » (qui était un stage 1+).
    # Le turbo redescend après 3500 tr/min comme sur l'origine (« turbo_haut » : gain maxi à 4500 tr/min) et le lambda reste
    # à 1,09 : au banc, 2600 mbar tenus jusqu'à 4500 et lambda 1,03 montaient l'échappement à 815 °C pour peu de gain. La
    # durée d'injection n'est plus rallongée : cela ajoutait du gazole que le calculateur ne voyait pas.
    "2": {"demande": 30, "limiteur": 32, "fumee": -12, "lambda_plancher": 1.09, "turbo": 16, "turbo_plus_mbar": 280,
          "turbo_haut": 10, "rail": 8, "pedale_min": 0.5, "regime_min": 1500, "regime_max": 4750},
}
# Matériel exigé pour le vrai stage 2 : sans lui, l'air plus chaud et l'échappement freiné font monter l'EGT et la fumée.
MATERIEL_STAGE2 = {"intercooler": "Échangeur (intercooler) renforcé / plus gros",
                   "ligne": "Ligne d'échappement libérée (downpipe/ligne inox, FAP et catalyseur conservés)"}
PALIERS_MAX = 8


def _effectif(m):
    from .expertise import effectif
    return effectif(m)


def recette_max(n: int):
    """Palier n du stage max : au-delà du vrai stage 2, +3 % de couple, +2 % / +50 mbar de turbo et +1 % de rail par
    palier, chacun validé par un log sain du palier précédent."""
    n = max(1, min(PALIERS_MAX, int(n)))
    return {"demande": 30 + 3 * n, "limiteur": 32 + 3 * n, "fumee": -12 - n, "lambda_plancher": round(max(1.05, 1.09 - 0.006 * n), 3),
            "turbo": 16 + 2 * n, "turbo_plus_mbar": 280 + 50 * n, "turbo_haut": 10 + n, "rail": 8 + n, "pedale_min": 0.5,
            "regime_min": 1250, "regime_max": 4750}


def recette_de(stage):
    s = str(stage).lower()
    if s.startswith("max"):
        return recette_max(int(s[3:] or 1))
    if s not in RECETTES:
        raise ValueError("Stage 3 et 4 : pas de recette automatique (calibration au banc selon le matériel).")
    return RECETTES[s]


# Contrôle technique : carto « propre », plus sobre en fumée que l'origine (test d'opacité diesel en accélération
# libre). Lambda mini relevée (moins de gazole quand l'air manque), pression de rail un peu plus haute (pulvérisation
# plus fine). Couple, turbo et limiteurs ne sont pas augmentés. Prévue pour rester dans la voiture.
CT = {"fumee": 12, "lambda_plancher": 1.30, "rail": 4}


def appliquer_ct(data, profil, journal, log, par, ok, note):
    M, E = profil["moteur"], P.ECHELLES
    if not P.adresses(profil, "limiteur_fumee"):
        raise ValueError("Mode contrôle technique : la carte « limiteur de fumée » doit d'abord être identifiée (onglet Profil / Identification)")
    plancher = CT["lambda_plancher"] / E["lambda"]
    for a in P.adresses(profil, "limiteur_fumee"):
        c = ok(par[a])
        o = c.lire(bytes(data)).astype(float)
        m = np.maximum(o * (1 + CT["fumee"] / 100), plancher)
        data[c.data_offset:c.fin] = c.encoder(m)
        note("limiteur_fumee", c, {"carte": c.nom, "max_avant": int(o.max()), "max_apres": int(np.rint(m).max()),
                                   "cellules_changees": int((np.rint(m) != o).sum())})
    if P.adresses(profil, "consigne_rail"):
        c = ok(par[P.adresses(profil, "consigne_rail")[0]])
        note("consigne_rail", c, modif.modifier_carte(data, c, pourcent=CT["rail"], valeur_max=M["rail_max_bar"] / E["rail"]))
    log("Contrôle technique : moins de fumée à l'accélération (lambda mini relevée), puissance pleine charge un peu en "
        "dessous de l'origine")
    return journal


def verifier_materiel(stage, materiel):
    """Vrai stage 2 (et paliers max) : le matériel doit être déclaré. Renvoie la limite d'embrayage à utiliser (Nm)
    ou None (pas de changement)."""
    st = str(stage).lower()
    if st != "2" and not st.startswith("max"):
        return None
    m = materiel or {}
    manque = [t for k, t in MATERIEL_STAGE2.items() if not m.get(k)]
    if manque:
        raise ValueError("Stage 2 : matériel à confirmer avant d'appliquer — " + " ; ".join(manque)
                         + ". Sans eux, reste en stage 1.")
    try:
        nm = int(m.get("embrayage_nm") or 0)
    except (TypeError, ValueError):
        nm = 0
    return nm if nm > 0 else None


def recette_style_pro(stage, ecu=""):
    """Recette du stage au « style pro » (appris sur la bibliothèque) : mêmes sécurités que MapGab (lambda mini,
    plages de régime, limites du profil), gains et geste des pros."""
    from . import style_pro
    base = recette_de(stage)
    if base is None:
        return None
    pro = style_pro.recette(stage, ecu=ecu)
    if not pro:
        raise ValueError("Style pro indisponible pour ce calculateur : lance l'analyse « style des pros » de la "
                         "bibliothèque (ou il n'y a pas assez de paires de cette famille)")
    R = dict(base)
    for k in ("demande", "limiteur", "turbo", "rail", "duree", "fumee"):
        R[k] = pro[k]
    R["turbo_max_pct"] = pro["turbo_max_pct"]
    R["turbo_plus_mbar"] = 0                         # les pros montent le SVBL en %, pas d'un bloc de mbar
    R["formes"], R["source_style"] = pro["formes"], pro["source_style"]
    return R


def _ratio_forme(c, pct, forme, lignes=None, colonnes=None):
    """Matrice de ratios : gain pct réparti le long du régime (axe X) selon le geste des pros (10 tranches)."""
    nx, ny = c.nx, max(c.ny, 1)
    r = np.ones((ny, nx))
    for j in range(nx):
        t = min(9, int(j * 10 / nx))
        f = forme[t] if forme and forme[t] is not None else 1.0
        r[:, j] = 1 + pct * f / 100
    sl = (slice(*lignes) if lignes else slice(None), slice(*colonnes) if colonnes else slice(None))
    m = np.ones_like(r)
    m[sl] = r[sl]
    return m


def appliquer(data: bytearray, profil: dict, stage: str, journal: list, log=print, cartes=None, materiel=None,
              style="mapgab", ecu=""):
    if str(stage).lower() != "ct" and style == "pro":
        R = recette_style_pro(stage, ecu)
        log(f"Stage {stage} au style pro (appris sur {R['source_style']}) : couple {R['limiteur']:+.1f} %, demande "
            f"{R['demande']:+.1f} %, turbo {R['turbo']:+.1f} %, SVBL {R['turbo_max_pct']:+.1f} %, rail {R['rail']:+.1f} %, "
            f"durée {R['duree']:+.1f} %, fumée {R['fumee']:+.1f} %")
    else:
        R = recette_de(stage) if str(stage).lower() != "ct" else None
    embrayage = verifier_materiel(stage, materiel) if R is not None else None
    if R is not None and str(stage).lower().startswith("max"):
        n, ok_ = int(str(stage)[3:] or 1), int(profil["moteur"].get("palier_valide", 0))
        if n > ok_ + 1:
            raise ValueError(f"Palier {n} refusé : le palier {ok_ + 1} doit d'abord être validé par un log pied au plancher")
    manque = P.manquants(profil) if R is not None else []
    if manque:
        raise ValueError("Profil incomplet : " + ", ".join(P.ROLES[m][0] for m in manque))
    M, E = profil["moteur"], P.ECHELLES   # stage sans log : limites du profil, jamais la zone de tolérance
    if R is not None:
        R = {**R, "regime_max": P.regime_gain(M)}          # gain jusqu'à 5000 tr/min par défaut, 5500 au plus
    cs = trouver_cartes(bytes(data), courbes=True)
    tout = list(cs) + list(cartes or [])               # cartes de MapGab (définitions, WinOLS, ECM) comprises
    par0 = {c.offset: c for c in cs} | {c.data_offset: c for c in cs}
    par0 |= {c.offset: c for c in cartes or []} | {c.data_offset: c for c in cartes or []}

    class _Par(dict):
        def __missing__(self, a):
            c = next((c for c in tout if min(c.offset, c.data_offset) <= a < c.fin), None)
            if c is None:
                roles = [P.ROLES[r][0] for r in profil.get("cartes", {}) if r in P.ROLES and a in P.adresses(profil, r)]
                raise ValueError(f"Carte du profil introuvable à 0x{a:X}" + (f" ({', '.join(roles)})" if roles else "")
                                 + " : réassigne-la dans l'onglet Profil")
            return c
    par = _Par(par0)
    interdit = {int(a, 16) for a in profil.get("interdites", {})}
    X = lambda c, v: int(np.searchsorted(c.axe_x, v))
    lim_nm = max(M["limite_embrayage_nm"], embrayage or 0) / E["couple"]   # embrayage renforcé déclaré : sa tenue
    if R is not None and str(stage) == "2" and not embrayage:
        log(f"Stage 2 : embrayage d'origine (tenue {M['limite_embrayage_nm']} Nm) : le couple est plafonné à cette valeur. "
            "Embrayage renforcé conseillé (indique sa tenue en Nm pour en profiter).")

    def ok(c):
        if c.offset in interdit or c.data_offset in interdit:
            raise ValueError(f"Carte {c.nom} protégée par le profil")
        return c

    formes = (R or {}).get("formes") or {}

    def mod(role, c, pourcent, lignes=None, colonnes=None, valeur_max=None, plafond=modif.PLAFOND_DEFAUT):
        """Gain uniforme (style MapGab) ou réparti le long du régime comme les pros (style pro)."""
        if role in formes and c.ny >= 1 and c.nx >= 5:
            r = _ratio_forme(c, pourcent, formes[role], lignes, colonnes)
            return modif.modifier_carte(data, c, ratio=r, valeur_max=valeur_max, plafond=plafond)
        return modif.modifier_carte(data, c, pourcent=pourcent, lignes=lignes, colonnes=colonnes,
                                    valeur_max=valeur_max, plafond=plafond)

    def note(role, c, r):
        r |= {"role": P.ROLES[role][0]}
        journal.append(r)
        log(f"{P.ROLES[role][0]} ({c.nom}) : {r.get('max_avant')} → {r.get('max_apres')}, {r.get('cellules_changees')} cellules")

    if R is None:
        return appliquer_ct(data, profil, journal, log, par, ok, note)
    for a in P.adresses(profil, "demande_conducteur"):
        c = ok(par[a])
        y0 = int(np.searchsorted(c.axe_y, c.axe_y[-1] * R["pedale_min"]))
        if "demande_conducteur" not in formes and c.ny > 4:
            # gain progressif de la mi-pédale au plancher : d'un bloc à partir de 50 %, la réponse faisait une marche
            u, x = np.array(c.axe_y, float) / max(1.0, float(c.axe_y[-1])), np.array(c.axe_x, float)
            gu = np.interp(u, [R["pedale_min"] - 0.3, 0.8], [0, 1])
            rm = R["regime_max"]
            gx = np.interp(x, [R["regime_min"] - 500, R["regime_min"], R["regime_min"] + 250, rm - 1500, rm - 500, rm - 250, rm],
                           [0, .6, 1, 1, .7, .55, 0])
            r = modif.modifier_carte(data, c, ratio=1 + R["demande"] / 100 * np.outer(gu, gx), valeur_max=lim_nm + 300,
                                     plafond=max(40, R["demande"] + 5))
            note("demande_conducteur", c, r)
            continue
        note("demande_conducteur", c, mod("demande_conducteur", c, R["demande"], lignes=(y0, None),
             colonnes=(X(c, R["regime_min"]), X(c, R["regime_max"]) + 1), valeur_max=lim_nm + 300, plafond=max(40, R["demande"] + 5)))
    c = ok(par[P.adresses(profil, "limiteur_couple")[0]])
    note("limiteur_couple", c, mod("limiteur_couple", c, R["limiteur"],
         colonnes=(X(c, R["regime_min"] + 250), X(c, R["regime_max"]) + 1), valeur_max=lim_nm, plafond=max(40, R["limiteur"] + 5)))
    plancher = max(R["lambda_plancher"], 1.0) / E["lambda"]
    for a in P.adresses(profil, "limiteur_fumee"):
        c = ok(par[a])
        o = c.lire(bytes(data)).astype(float)
        m = np.where(o > plancher, np.maximum(o * (1 + R["fumee"] / 100), plancher), o)
        data[c.data_offset:c.fin] = c.encoder(m)
        note("limiteur_fumee", c, {"carte": c.nom, "max_avant": int(o.max()), "max_apres": int(np.rint(m).max()),
                                   "cellules_changees": int((np.rint(m) != o).sum())})
    c = ok(par[P.adresses(profil, "consigne_turbo")[0]])
    pmax = min(c.lire(bytes(data)).max() + R["turbo_plus_mbar"], M.get("turbo_max_mbar", 2600) / E["turbo"])
    q0 = int(np.searchsorted(c.axe_y, 3500))
    o = c.lire(bytes(data)).astype(float)
    r = mod("consigne_turbo", c, R["turbo"], lignes=(q0, None),
            colonnes=(X(c, 1750), X(c, R["regime_max"] - 250) + 1), valeur_max=pmax)
    if R.get("turbo_haut") and not formes:
        x = np.array(c.axe_x, float)
        plafond = o * (1 + np.interp(x, [3500, 4500], [R["turbo"], R["turbo_haut"]]) / 100)
        m = c.lire(bytes(data)).astype(float)
        m = np.where(x > 3500, np.minimum(m, np.maximum(plafond, o)), m)
        data[c.data_offset:c.fin] = c.encoder(m)
        r |= {"max_apres": int(np.rint(m).max()), "cellules_changees": int((np.rint(m) != o).sum())}
    note("consigne_turbo", c, r)
    if R.get("turbo_max_pct") and P.adresses(profil, "turbo_max"):     # style pro : SVBL en %
        c = ok(par[P.adresses(profil, "turbo_max")[0]])
        note("turbo_max", c, modif.modifier_carte(data, c, pourcent=R["turbo_max_pct"], plafond=30,
             valeur_max=M.get("turbo_max_mbar", 2600) / E["turbo"] + 100))
    elif R["turbo_plus_mbar"] and P.adresses(profil, "turbo_max"):
        c = ok(par[P.adresses(profil, "turbo_max")[0]])
        note("turbo_max", c, modif.modifier_carte(data, c, offset=R["turbo_plus_mbar"], plafond=30,
             valeur_max=M.get("turbo_max_mbar", 2600) / E["turbo"] + 100))
    if P.adresses(profil, "consigne_rail"):
        c = ok(par[P.adresses(profil, "consigne_rail")[0]])
        note("consigne_rail", c, mod("consigne_rail", c, R["rail"],
             lignes=(int(np.searchsorted(c.axe_y, 3000)), None), valeur_max=M["rail_max_bar"] / E["rail"]))
    if R.get("duree") and P.adresses(profil, "duree_injection"):
        # plus de gazole à pleine charge : la durée d'injection doit suivre, seulement en haut de charge
        c = ok(par[P.adresses(profil, "duree_injection")[0]])
        note("duree_injection", c, mod("duree_injection", c, R["duree"],
             lignes=(int(len(c.axe_y) * 0.6), None), plafond=R["duree"] + 3))
    return journal


# ---------- Stage propre : moins de fumée à forte charge, sur n'importe quelle carto ouverte ----------
# Le limiteur de fumée fixe le lambda mini (rapport air/gazole) : en dessous de ≈ 1,15–1,20 un diesel fume noir.
# Le stage propre remonte ce plancher, sans jamais rendre la carte plus pauvre que l'origine quand elle est connue
# (donc pas moins de puissance que l'origine), et sans toucher au reste (couple demandé, turbo, rail).
PROPRE = {"leger": 1.10, "moyen": 1.15, "fort": 1.20}


def stage_propre(data: bytearray, profil: dict, cartes, niveau="moyen", ori=None, journal=None, log=print):
    if niveau not in PROPRE:
        raise ValueError("niveau : leger, moyen ou fort")
    adrs = P.adresses(profil, "limiteur_fumee")
    if not adrs:
        raise ValueError("Stage propre : la carte « limiteur de fumée » doit d'abord être identifiée "
                         "(onglet Profil / Identification)")
    E = P.ECHELLES
    cible = PROPRE[niveau] / E["lambda"]
    journal = journal if journal is not None else []
    interdit = {int(a, 16) for a in profil.get("interdites", {})}
    for a in adrs:
        c = next((c for c in cartes if min(c.offset, c.data_offset) <= a < c.fin), None)
        if c is None:
            raise ValueError(f"Limiteur de fumée introuvable à 0x{a:X} : réassigne-le dans l'onglet Profil")
        if c.offset in interdit or c.data_offset in interdit:
            raise ValueError(f"Carte {c.nom} protégée par le profil")
        v = c.lire(bytes(data)).astype(float)
        if ori is not None:
            o = c.lire(bytes(ori)).astype(float)
            plafond = np.maximum(np.minimum(cible, o), v)   # jamais plus pauvre que l'origine
        else:
            plafond = np.maximum(v, cible)
        m = np.where(v < cible, plafond, v)
        data[c.data_offset:c.fin] = c.encoder(m)
        r = {"carte": c.nom, "role": P.ROLES["limiteur_fumee"][0], "max_avant": int(v.min()), "max_apres": int(np.rint(m).min()),
             "cellules_changees": int((np.rint(m) != v).sum()), "source": f"stage propre ({niveau})"}
        journal.append(r)
        ch = np.rint(m) != v
        if ch.any():                         # sur les cellules relevées seulement (les autres ne bougent pas)
            log(f"Stage propre ({niveau}) : {c.nom} — lambda moyen des zones riches {v[ch].mean() * E['lambda']:.2f} → "
                f"{np.rint(m)[ch].mean() * E['lambda']:.2f} ({int(ch.sum())} cellules ; jamais plus pauvre que l'origine)")
        else:
            log(f"Stage propre ({niveau}) : {c.nom} déjà assez propre, rien à changer")
    if ori is None:
        log("Stage propre : origine non trouvée dans la bibliothèque, plancher appliqué partout (vérifie au banc "
            "que le couple bas régime te convient)")
    return journal


# ---------- Débridage de la Vmax (seulement si la carto a un limiteur de vitesse identifié) ----------
PNEUS = {"V": 240, "W": 270, "Y": 300}          # indice de vitesse des pneus montés : on ne le dépasse jamais
VMAX_PLAFOND = 300


def vmax_lue(c, data):
    """Vmax lue dans la carte (km/h) si sa définition donne la conversion, sinon None."""
    if getattr(c, "conv", None):
        try:
            return float(np.max(c.physique(bytes(data))[0]))
        except Exception:  # noqa
            return None
    return None


def debrider_vmax(data: bytearray, profil: dict, cartes, nouvelle, pneu, actuelle=None, journal=None, log=print):
    """Relève le limiteur de vitesse : toutes ses valeurs × (nouvelle / actuelle). Rien d'autre n'est touché
    (ni couple, ni régime maxi). Plafond : indice de vitesse des pneus et 300 km/h."""
    adrs = P.adresses(profil, "limiteur_vitesse")
    if not adrs:
        raise ValueError("Aucun limiteur de vitesse identifié dans cette carto : la Vmax vient alors de la puissance, de "
                         "l'aérodynamique et de la boîte, il n'y a rien à débrider")
    if pneu not in PNEUS:
        raise ValueError("Indique l'indice de vitesse de tes pneus (V, W ou Y, inscrit sur le flanc)")
    plafond = min(VMAX_PLAFOND, PNEUS[pneu])
    nouvelle = float(nouvelle)
    if nouvelle > plafond:
        raise ValueError(f"{nouvelle:.0f} km/h dépasse ce que tiennent tes pneus (indice {pneu} : {PNEUS[pneu]} km/h)"
                         if nouvelle > PNEUS[pneu] else f"Au-delà de {VMAX_PLAFOND} km/h : refusé")
    journal = journal if journal is not None else []
    interdit = {int(a, 16) for a in profil.get("interdites", {})}
    for a in adrs:
        c = next((c for c in cartes if min(c.offset, c.data_offset) <= a < c.fin), None)
        if c is None:
            raise ValueError(f"Limiteur de vitesse introuvable à 0x{a:X} : réassigne-le dans l'onglet Profil")
        if c.offset in interdit or c.data_offset in interdit:
            raise ValueError(f"Carte {c.nom} protégée par le profil")
        act = actuelle or vmax_lue(c, data)
        if not act:
            raise ValueError("Vmax actuelle inconnue pour cette carte : indique la vitesse de bridage actuelle (km/h)")
        act = float(act)
        if nouvelle <= act:
            raise ValueError(f"La nouvelle Vmax ({nouvelle:.0f}) doit être au-dessus de l'actuelle ({act:.0f} km/h)")
        v = c.lire(bytes(data)).astype(float)
        m = v * (nouvelle / act)
        data[c.data_offset:c.fin] = c.encoder(m)
        r = {"carte": c.nom, "role": P.ROLES["limiteur_vitesse"][0], "max_avant": int(v.max()), "max_apres": int(np.rint(m).max()),
             "cellules_changees": int((np.rint(m) != v).sum()), "source": f"Vmax {act:.0f} → {nouvelle:.0f} km/h"}
        journal.append(r)
        log(f"Vmax : {c.nom} — bridage {act:.0f} → {nouvelle:.0f} km/h (pneus indice {pneu}, {PNEUS[pneu]} km/h maxi)")
    return journal


# ---------- Ralenti : à ajuster après certaines modifications (volant, embrayage, turbo…) ou pour le stabiliser ----------
RALENTI_LIMITES = {"chaud_min": 700, "max": 1200, "pas_max": 150}


def ralenti(data: bytearray, profil: dict, cartes, delta: int, chaud: bool = True, log=print):
    """Décale la consigne de régime de ralenti de `delta` tr/min (moteur chaud seulement par défaut, à partir de 60 °C).
    Reste entre 700 et 1200 tr/min moteur chaud. Écrit dans la copie de travail ; renvoie le journal."""
    adrs = P.adresses(profil, "consigne_ralenti")
    if not adrs:
        raise ValueError("Carte de ralenti pas encore identifiée : fais un log au ralenti (onglet Identification) ou "
                         "indique-la dans l'onglet Profil")
    delta = int(max(-RALENTI_LIMITES["pas_max"], min(RALENTI_LIMITES["pas_max"], delta)))
    tout = list(cartes or []) + list(trouver_cartes(bytes(data), courbes=True))
    journal = []
    for a in adrs:
        c = next((k for k in tout if a in (k.offset, k.data_offset)), None)
        if c is None:
            raise ValueError(f"Carte de ralenti introuvable à 0x{a:X} : réassigne-la dans l'onglet Profil")
        v = c.lire(bytes(data)).astype(float)
        if not (450 <= v.min() and v.max() <= 2500):
            raise ValueError(f"{c.nom} : valeurs {v.min():.0f}–{v.max():.0f} inattendues pour un régime de ralenti, "
                             "modification refusée (vérifie la carte dans l'onglet Profil)")
        x = np.asarray(c.axe_x, float)
        t = x / 10 - 273.15 if x.max() > 1000 else x            # axe en 0,1 K ou en °C
        zone = t >= 60 if chaud else np.ones_like(t, bool)
        m = v.copy()
        m[..., zone] = np.clip(v[..., zone] + delta, RALENTI_LIMITES["chaud_min"] if chaud else 600,
                               RALENTI_LIMITES["max"])
        data[c.data_offset:c.fin] = c.encoder(m)
        r = {"carte": c.nom, "role": P.ROLES["consigne_ralenti"][0], "max_avant": int(v.max()),
             "max_apres": int(np.rint(m).max()), "cellules_changees": int((np.rint(m) != v).sum()),
             "ralenti_chaud_avant": int(v[..., zone].min()) if zone.any() else None,
             "ralenti_chaud_apres": int(np.rint(m[..., zone]).min()) if zone.any() else None}
        journal.append(r)
        log(f"Ralenti ({c.nom}) : {delta:+d} tr/min" + (" moteur chaud" if chaud else "")
            + (f", ralenti chaud {r['ralenti_chaud_avant']} → {r['ralenti_chaud_apres']} tr/min" if zone.any() else ""))
    return journal
