"""Banc de puissance virtuel (diesel) : rejoue la chaîne de couple du calculateur à pleine charge.

Pour chaque régime : demande conducteur (pédale 100 %) -> limiteur de couple -> conversion couple→quantité
-> consigne turbo (bridée par la pression maxi) -> masse d'air -> limiteur de fumée -> quantité finale
-> couple recalculé par la carte du calculateur lui-même -> puissance, lambda, EGT, rail, angle d'injection.

C'est une ESTIMATION (± 10 % environ) : elle suppose que le turbo atteint sa consigne et que le moteur est sain.
Elle sert à comparer avant/après et à repérer les incohérences, pas à remplacer un vrai banc."""
import numpy as np
from .maps import trouver_cartes, Carte
from . import profils as P

PCI_GAZOLE = 42.8e6   # J/kg
STOECH = 14.5
R_AIR = 287.0
CP_GAZ = 1150.0       # J/kg/K
PART_ECHAPPEMENT = 0.33


class _Lecteur:
    def __init__(self, data: bytes, cartes=None):
        self.data = data
        self.cartes = cartes or trouver_cartes(data, courbes=True)
        self.par_entete = {c.offset: c for c in self.cartes}
        self.par_donnees = {c.data_offset: c for c in self.cartes}

    def carte(self, adr: int) -> Carte:
        c = self.par_entete.get(adr) or self.par_donnees.get(adr)
        if c is None:
            raise ValueError(f"Aucune carte trouvée à l'adresse {adr:06X}")
        return c

    def valeurs(self, c):
        return c.lire(self.data).astype(float)


def _interp1(xp, fp, x):
    return float(np.interp(x, np.asarray(xp, float), np.asarray(fp, float)))


def _interp2(c: Carte, v: np.ndarray, x, y):
    """Interpolation bilinéaire, bornée aux axes (comme le calculateur)."""
    if c.ny == 1:
        return _interp1(c.axe_x, v[0], x)
    col = np.array([_interp1(c.axe_x, v[i], x) for i in range(c.ny)])
    return _interp1(c.axe_y, col, y)


def _couple_depuis_quantite(c, v, regime, q_brut):
    """Inverse de la carte couple→quantité à un régime donné."""
    qcol = np.array([_interp1(c.axe_x, v[i], regime) for i in range(c.ny)])
    qcol = np.maximum.accumulate(qcol)
    ys = np.asarray(c.axe_y, float)
    _, idx = np.unique(qcol, return_index=True)
    return _interp1(qcol[idx], ys[idx], q_brut)


def simuler(data: bytes, profil: dict, cartes=None) -> dict:
    manque = P.manquants(profil)
    if manque:
        raise ValueError("Profil incomplet, cartes à assigner : " + ", ".join(P.ROLES[m][0] for m in manque))
    L, M, E = _Lecteur(data, cartes), profil["moteur"], P.ECHELLES
    g = lambda role: [L.carte(a) for a in P.adresses(profil, role)]
    dem, lim, fmtc = g("demande_conducteur")[0], g("limiteur_couple")[0], g("couple_vers_quantite")[0]
    fum, tur = g("limiteur_fumee")[0], g("consigne_turbo")[0]
    tmax = (g("turbo_max") or [None])[0]
    rail = (g("consigne_rail") or [None])[0]
    duree = (g("duree_injection") or [None])[0]
    V = {c.offset: L.valeurs(c) for c in [dem, lim, fmtc, fum, tur] + [x for x in (tmax, rail, duree) if x]}

    v_cyl = M["cylindree_cm3"] * 1e-6 / M["cylindres"]
    t_adm = M["t_admission_c"] + 273.15
    r_max = min(P.REGIME_MAX_AUTORISE, max(M["regime_max"], P.regime_gain(M)))
    regimes = np.arange(M["regime_min"], r_max + 1, M["pas_regime"])
    eta0 = M.get("rendement_maxi", 0.39)
    # au bout de l'axe quantité, la carte de durée ne suit plus : l'injecteur ne donne pas un milligramme de plus
    q_duree = float(duree.axe_y[-1]) if duree is not None and duree.ny > 1 and 4000 <= duree.axe_y[-1] <= 20000 else None
    lignes = []
    for n in regimes:
        dv = V[dem.offset]
        couple_dem = _interp1(dem.axe_x, dv[-1], n)                      # pédale 100 %
        couple_lim = _interp2(lim, V[lim.offset], n, 0)
        couple_cmd = min(couple_dem, couple_lim)
        q_dem = _interp2(fmtc, V[fmtc.offset], n, couple_cmd)            # brut (×0,01 mg)
        q = q_dem
        for _ in range(4):
            p_cons = _interp2(tur, V[tur.offset], n, q)
            p_max = _interp2(tmax, V[tmax.offset], n, 1000) if tmax else 9e9
            p = min(p_cons, p_max)
            m_air = p * 100 * v_cyl / (R_AIR * t_adm) * M["rendement_volumetrique"] * 1e6   # mg/coup
            lam_min = _interp2(fum, V[fum.offset], n, m_air / E["air"]) * E["lambda"]
            q_fumee = m_air / (lam_min * STOECH) / E["quantite"]
            q_nouv = min(q_dem, q_fumee)
            if abs(q_nouv - q) < 1:
                q = q_nouv
                break
            q = q_nouv
        bride = "fumée" if q_fumee < q_dem else ("limiteur couple" if couple_lim < couple_dem else "demande")
        if q_duree and q > q_duree:
            q, bride = q_duree, "durée d'injection"
        couple = _couple_depuis_quantite(fmtc, V[fmtc.offset], n, q) * E["couple"]
        q_mg = q * E["quantite"]
        lam = m_air / (q_mg * STOECH) if q_mg > 0 else 9.99
        egt = M["t_admission_c"] + PART_ECHAPPEMENT * q_mg * PCI_GAZOLE / (CP_GAZ * (m_air + q_mg))
        r_bar = _interp2(rail, V[rail.offset], n, q) * E["rail"] if rail else None
        angle = None
        if duree and rail:
            us = _interp2(duree, V[duree.offset], r_bar / E["rail_axe"], q)
            angle = us * n * 6e-6
        kw = couple * n / 9549
        # puissance réelle estimée : énergie du gazole réellement brûlable × rendement. Le rendement baisse quand
        # l'air manque (lambda < 1,3 : combustion incomplète, fumée) et à haut régime (frottements, pompage).
        eta = eta0 * min(1.0, max(0.6, 1 - 0.45 * max(0.0, 1.3 - lam))) * (1 - 0.05 * max(0.0, n - 4000) / 1000)
        kw_reel = M["cylindres"] * n / 120 * q_mg * 1e-6 * PCI_GAZOLE * eta / 1000
        lignes.append({"regime": int(n), "couple_nm": couple, "puissance_ch": kw * 1.35962,
                       "puissance_roue_ch": kw * 1.35962 * (1 - M["pertes_transmission"]),
                       "puissance_reelle_ch": kw_reel * 1.35962, "couple_reel_nm": kw_reel * 9549 / n if n else 0,
                       "quantite_mg": q_mg, "turbo_mbar": p, "turbo_consigne_mbar": p_cons,
                       "air_mg": m_air, "lambda": lam, "lambda_mini_carte": lam_min, "egt_c": egt,
                       "rail_bar": r_bar, "angle_injection_deg": angle, "bride_par": bride,
                       "couple_demande_nm": couple_dem * E["couple"], "couple_limite_nm": couple_lim * E["couple"]})
    return {"points": lignes, "_duree": (duree, V[duree.offset]) if duree and rail else None}


def gazole_reel(res, ref):
    """Durée d'injection changée à quantité égale : l'injecteur donne plus (ou moins) que ce que croit le calculateur.
    Le lambda et la température sont recalculés sur le gazole réellement injecté."""
    a, b = res.get("_duree"), (ref or {}).get("_duree")
    if not a or not b or a[1].shape != b[1].shape or (a[1] == b[1]).all():
        return
    for p in res["points"]:
        if not p["quantite_mg"] or p["rail_bar"] is None:
            continue
        x, y = p["rail_bar"] / P.ECHELLES["rail_axe"], p["quantite_mg"] / P.ECHELLES["quantite"]
        o = _interp2(b[0], b[1], x, y)
        k = _interp2(a[0], a[1], x, y) / o if o > 0 else 1.0
        if abs(k - 1) < 0.01:
            continue
        p["gazole_reel_pct"] = (k - 1) * 100
        p["egt_c"] = p["egt_c"] * 1.0 if k <= 1 else (p["egt_c"] - 45) * k * (p["air_mg"] + p["quantite_mg"]) / \
            (p["air_mg"] + p["quantite_mg"] * k) + 45
        p["lambda"] = p["lambda"] / k


def _plages(regimes, pas=250):
    """[1750, 2000, 2250, 4000] → « 1750–2250 et 4000 tr/min »"""
    out = []
    for r in regimes:
        if out and r - out[-1][1] <= pas:
            out[-1][1] = r
        else:
            out.append([r, r])
    t = [f"{a}–{b}" if a != b else f"{a}" for a, b in out]
    return (", ".join(t[:-1]) + " et " + t[-1] if len(t) > 1 else t[0]) + " tr/min"


DEJA = " — déjà présent dans le fichier de référence"


def _par_regime(pts, ref, cle, hors, pire, marge):
    """Sépare les régimes hors limite : ceux que l'origine avait déjà (à la marge près) et ceux créés par la carto."""
    R = {p["regime"]: p[cle] for p in (ref or {"points": []})["points"]}
    deja, crees = [], []
    for p in pts:
        if hors(p[cle]):
            o = R.get(p["regime"])
            (deja if o is not None and hors(o) and not pire(p[cle], o, marge) else crees).append(p)
    return deja, crees, R


def marches(res, ref):
    """Cassures : entre deux régimes voisins, le couple saute nettement plus que sur l'origine (à-coup au volant)."""
    if not ref:
        return []
    a, b = ({p["regime"]: p["couple_nm"] for p in r["points"]} for r in (res, ref))
    n = sorted(set(a) & set(b))
    c, o = [a[x] for x in n], [b[x] for x in n]
    out = []
    for i in range(1, len(n)):
        d, e = c[i] - c[i - 1], o[i] - o[i - 1]
        if n[i - 1] >= 1500 and n[i] <= 4750 and abs(d) > 1.3 * abs(e) + 30:
            out.append((n[i - 1], n[i], d))
    return out


def _pic(points, cle):
    i = int(np.argmax([p[cle] for p in points]))
    return round(float(points[i][cle]), 1), points[i]["regime"]


def controler(res: dict, M: dict, ref: dict = None) -> list:
    """Liste d'alertes {niveau: ok|attention|danger, texte}."""
    A, tous = [], res["points"]
    pts = [p for p in tous if p["regime"] >= 1500] or tous   # sous 1500 tr/min le turbo n'atteint pas sa consigne
    if ref:
        ref = {"points": [p for p in ref["points"] if p["regime"] >= 1500] or ref["points"]}
    def ajoute(niv, txt):
        A.append({"niveau": niv, "texte": txt})
    lmin = min(p["lambda"] for p in pts)
    dj, cr, R = _par_regime(pts, ref, "lambda", lambda v: v < M["lambda_mini"] - 0.001, lambda v, o, m: v < o - m, 0.01)
    for l, suite in ((cr, ""), (dj, DEJA)):
        if l:
            m = min(l, key=lambda p: p["lambda"])
            o = R.get(m["regime"])
            ajoute("danger" if m["lambda"] < 1.0 else "attention",
                   f"Lambda {m['lambda']:.2f} à {m['regime']} tr/min (mini conseillé {M['lambda_mini']}), "
                   + ("fumée noire assurée" if m["lambda"] < 1.0 else "risque de fumée") + f" : {_plages([p['regime'] for p in l])}"
                   + (suite if suite else f" — créé par la modification (origine {o:.2f})" if o is not None else ""))
    if not dj and not cr:
        ajoute("ok", f"Lambda mini {lmin:.2f} : combustion propre")
    egt = max(p["egt_c"] for p in pts)
    dj, cr, R = _par_regime(pts, ref, "egt_c", lambda v: v > M["egt_max_c"], lambda v, o, m: v > o + m, 5)
    for l, suite in ((cr, ""), (dj, DEJA)):
        if l:
            m = max(l, key=lambda p: p["egt_c"])
            o = R.get(m["regime"])
            ajoute("danger" if m["egt_c"] > M["egt_max_c"] + 50 else "attention",
                   f"Échappement estimé à {m['egt_c']:.0f} °C à {m['regime']} tr/min (limite {M['egt_max_c']} °C) : "
                   + _plages([p["regime"] for p in l])
                   + (suite if suite else f" — créé par la modification (origine {o:.0f} °C)" if o is not None else ""))
    if not dj and not cr:
        ajoute("ok", f"EGT estimée maxi {egt:.0f} °C (limite {M['egt_max_c']} °C)")
    gz = [p for p in pts if p.get("gazole_reel_pct", 0) > 3]
    if gz:
        m = max(gz, key=lambda p: p["gazole_reel_pct"])
        ajoute("attention", f"Durée d'injection rallongée : environ {m['gazole_reel_pct']:.0f} % de gazole de plus que ce que "
               f"croit le calculateur ({_plages([p['regime'] for p in gz])}). Lambda et température en tiennent compte.")
    for x, y, d in marches(res, ref):
        ajoute("attention", f"Cassure de couple entre {x} et {y} tr/min ({d:+.0f} Nm d'un coup) : à lisser")
    c, r = _pic(pts, "couple_nm")
    from .expertise import effectif
    Me = effectif(M)                              # limite + tolérance du profil (0 à 10 %)
    ajoute("danger" if c > Me["limite_embrayage_nm"] else "attention" if c > M["limite_embrayage_nm"] else "ok",
           f"Couple maxi {c:.0f} Nm à {r} tr/min (embrayage ~{M['limite_embrayage_nm']} Nm, toléré jusqu'à "
           f"{Me['limite_embrayage_nm']})")
    rails = [p["rail_bar"] for p in pts if p["rail_bar"] is not None]
    if rails:
        rm = max(rails)
        ajoute("danger" if rm > Me["rail_max_bar"] + 5 else "attention" if rm > M["rail_max_bar"] + 0.5 else "ok",
               f"Rail maxi {rm:.0f} bar (limite {M['rail_max_bar']} bar, toléré jusqu'à {Me['rail_max_bar']})")
    angles = [p["angle_injection_deg"] for p in pts if p["angle_injection_deg"] is not None]
    if angles:
        am = max(angles)
        ajoute("attention" if am > M["angle_injection_max_deg"] else "ok",
               f"Durée d'injection maxi {am:.1f} °vilebrequin (limite conseillée {M['angle_injection_max_deg']}°)")
    bride = [p for p in pts if p["turbo_consigne_mbar"] > p["turbo_mbar"] + 5]
    if bride:
        ajoute("attention", f"Consigne turbo bridée par la pression maxi sur {len(bride)} régimes : relever la carte maxi si voulu")
    fum = [p["regime"] for p in pts if p["bride_par"] == "fumée"]
    if fum:
        ajoute("attention", f"Le limiteur de fumée bride la quantité ({_plages(fum)}) : le gain y est limité")
    sat = [p for p in pts if p["quantite_mg"] >= 99.5]
    if sat:
        ajoute("danger", "Quantité au bout de la carte couple→quantité : prolonger la carte")
    if ref:
        p0, _ = _pic(ref["points"], "puissance_ch")
        p1, _ = _pic(pts, "puissance_ch")
        gain = (p1 / p0 - 1) * 100 if p0 else 0
        ajoute("attention" if gain > 30 else "ok", f"Gain de puissance {gain:+.1f} %")
        trous = [p["regime"] for p, q in zip(pts, ref["points"]) if p["couple_nm"] < q["couple_nm"] - 5]
        if trous:
            ajoute("attention", f"Couple en baisse par rapport à l'origine à {trous[0]}–{trous[-1]} tr/min")
    return A


def banc(data: bytes, profil: dict, data_ref: bytes = None, data_origine: bytes = None) -> dict:
    """Simule le fichier (et la référence si fournie), calibre si la puissance d'origine est connue.
    data_origine : vraie origine quand la référence (ou le fichier seul) est déjà modifiée ; elle sert au calage."""
    M = profil["moteur"]
    res = simuler(data, profil)
    ref = simuler(data_ref, profil) if data_ref else None
    ori = simuler(data_origine, profil) if data_origine else None
    for x in (res, ref):
        if x:
            gazole_reel(x, ori or ref)
    tous = [x for x in (res, ref, ori) if x]
    k = 1.0
    if (M.get("puissance_origine_ch") or M.get("couple_origine_nm")) and (ref or not data_ref):
        # Calage sur la fiche technique : le couple d'origine fixe l'échelle au régime du pic de couple, la
        # puissance d'origine celle du pic de puissance ; entre les deux, la correction varie en douceur.
        base = ori or ref or res
        pts = base["points"]
        pc = max(pts, key=lambda p: p["couple_nm"])
        pp = max(pts, key=lambda p: p["puissance_ch"])
        kp = M["puissance_origine_ch"] / pp["puissance_ch"] if M.get("puissance_origine_ch") and pp["puissance_ch"] else None
        kc = M["couple_origine_nm"] / pc["couple_nm"] if M.get("couple_origine_nm") and pc["couple_nm"] else None
        kc, kp = kc or kp, kp or kc
        n1, n2 = pc["regime"], max(pp["regime"], pc["regime"] + 1)

        def kn(n):
            if n <= n1:
                return kc
            if n >= n2:
                return kp
            return kc + (kp - kc) * (n - n1) / (n2 - n1)
        for r in tous:
            for p in r["points"]:
                f = kn(p["regime"])
                for cle in ("couple_nm", "puissance_ch", "puissance_roue_ch"):
                    p[cle] *= f
        k = kp
    base = ori or ref or res
    pr0 = max(p["puissance_reelle_ch"] for p in base["points"])
    cible = M.get("puissance_origine_ch") or (max(p["puissance_ch"] for p in base["points"]) if ref or ori else None)
    kr = cible / pr0 if cible and pr0 else 1.0
    kr = min(1.25, max(0.8, kr))       # le rendement ne s'écarte pas de plus de 20-25 % du modèle physique
    for r in tous:
        for p in r["points"]:
            p["puissance_reelle_ch"] *= kr
            p["couple_reel_nm"] *= kr

    def resume(r):
        if r is None:
            return None
        pc, rc = _pic(r["points"], "puissance_ch")
        cc, rcc = _pic(r["points"], "couple_nm")
        pr, _ = _pic(r["points"], "puissance_roue_ch")
        prr, rr = _pic(r["points"], "puissance_reelle_ch")
        cr, rcr = _pic(r["points"], "couple_reel_nm")
        return {"puissance_ch": pc, "a_regime": rc, "couple_nm": cc, "couple_a": rcc, "puissance_roue_ch": pr,
                "puissance_reelle_ch": prr, "reelle_a": rr, "couple_reel_nm": cr, "couple_reel_a": rcr}
    alertes = controler(res, M, ref)
    rs = resume(res)
    if rs["puissance_ch"] and rs["puissance_reelle_ch"] < rs["puissance_ch"] * 0.92:
        alertes.append({"niveau": "attention", "texte": f"Puissance réelle estimée {rs['puissance_reelle_ch']:.0f} ch, sous les "
                        f"{rs['puissance_ch']:.0f} ch annoncés par le calculateur : manque d'air (lambda bas) ou haut régime"})
    nouv = [a for a in alertes if "déjà présent" not in a["texte"]]
    anciens = [a for a in alertes if "déjà présent" in a["texte"] and a["niveau"] != "ok"]
    niv = "danger" if any(a["niveau"] == "danger" for a in nouv) else \
          "attention" if any(a["niveau"] == "attention" for a in nouv) or anciens else "ok"
    texte = {"ok": "aucun problème détecté", "attention": "points à surveiller", "danger": "risque créé par la modification"}[niv]
    if anciens and niv != "danger":
        texte = f"{len(anciens)} risque(s) déjà présent(s) à l'origine"
    for x in tous:
        x.pop("_duree", None)
    return {"modifie": res, "reference": ref, "resume": resume(res), "resume_ref": resume(ref),
            "alertes": alertes, "verdict": niv, "verdict_texte": texte, "calibration": round(k, 3),
            "calibration_reelle": round(kr, 3),
            "avertissement": "Puissance moteur : modèle de couple du calculateur. Puissance réelle estimée : gazole injecté × "
                             "rendement (baisse si lambda bas ou haut régime), calée sur l'origine. Turbo supposé atteindre sa "
                             "consigne. Précision ±10 %. À confirmer par des logs et un vrai banc."}
