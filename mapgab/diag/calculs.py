"""Profils véhicule et calculs sur les logs (repris d'AlfaLog : CarProfile + Computed).
- canaux calculés : suralimentation, air par coup, remplissage, rapport engagé ;
- puissance mesurée sur route à partir d'un tirage (régime + vitesse, ou régime + rapport connu)."""
import numpy as np

R_AIR, CDA, CRR, INERTIE = 287.05, 0.65, 0.013, 1.05

VEHICULES = {
    # km/h pour 1000 tr/min, rapports 1 à 6 (0 = inconnu). Alfa GT : rapports 1 à 4 mesurés sur les logs du 13/11.
    "ALFA_GT": {"nom": "Alfa Romeo GT 1.9 JTDM", "cylindree": 1910, "cylindres": 4, "masse": 1500, "rapports": [9.0, 14.0, 23.5, 33.2, 0, 0]},
    "DELTA3": {"nom": "Lancia Delta 2.0 Multijet", "cylindree": 1956, "cylindres": 4, "masse": 1500, "rapports": [0] * 6},
    "GOLF6": {"nom": "VW Golf 6 1.6 TDI", "cylindree": 1598, "cylindres": 4, "masse": 1400, "rapports": [0] * 6},
    "POLO5": {"nom": "VW Polo 5 1.6 TDI", "cylindree": 1598, "cylindres": 4, "masse": 1250, "rapports": [0] * 6},
    "DIESEL": {"nom": "Générique diesel", "cylindree": 2000, "cylindres": 4, "masse": 1450, "rapports": [0] * 6},
    "ESSENCE": {"nom": "Générique essence", "cylindree": 1600, "cylindres": 4, "masse": 1250, "rapports": [0] * 6},
}


def _col(L, *mots):
    for i, n in enumerate(L["colonnes"]):
        nl = n.lower()
        if any(m in nl for m in mots):
            return np.array([np.nan if v is None else v for v in L["donnees"][i]], float)
    return None


def rapport(vitesse, regime, rapports):
    if vitesse is None or regime < 700 or vitesse < 5:
        return 0
    r = vitesse / (regime / 1000)
    best, err = 0, 0.07
    for i, g in enumerate(rapports):
        if g > 0 and abs(r - g) / g < err:
            best, err = i + 1, abs(r - g) / g
    return best


def puissance_route(L, vehicule="ALFA_GT", rapport_impose=0, pertes=0.15, masse=None):
    """Analyse un tirage pleine charge : renvoie les points (régime, ch roue, ch moteur estimés, Nm moteur)."""
    V = VEHICULES.get(vehicule, VEHICULES["DIESEL"])
    m = masse or V["masse"]
    t = np.array([np.nan if v is None else v for v in L["donnees"][0]], float)
    rpm = _col(L, "régime", "regime", "rpm")
    vit = _col(L, "vitesse", "speed")
    if rpm is None:
        return {"erreur": "Le log ne contient pas le régime moteur"}
    if vit is None or np.all(np.isnan(vit)):
        if not rapport_impose or V["rapports"][rapport_impose - 1] <= 0:
            return {"erreur": "Pas de vitesse dans le log : indique le rapport du tirage (et ses km/h à 1000 tr/min dans le profil)"}
        vit = rpm / 1000 * V["rapports"][rapport_impose - 1]
    ok = ~(np.isnan(t) | np.isnan(rpm) | np.isnan(vit))
    t, rpm, vit = t[ok], rpm[ok], vit[ok]
    if len(t) < 6:
        return {"erreur": "Trop peu de points"}
    # plus longue montée en régime continue (le tirage)
    meilleurs, debut = (0, 0), 0
    for i in range(1, len(rpm)):
        if rpm[i] < rpm[i - 1] - 30 or t[i] - t[i - 1] > 3:
            if i - debut > meilleurs[1] - meilleurs[0]:
                meilleurs = (debut, i)
            debut = i
    if len(rpm) - debut > meilleurs[1] - meilleurs[0]:
        meilleurs = (debut, len(rpm))
    a, b = meilleurs
    if b - a < 5 or rpm[b - 1] - rpm[a] < 800:
        return {"erreur": "Aucun tirage exploitable (il faut une montée en régime continue d'au moins 800 tr/min)"}
    t, rpm, v = t[a:b], rpm[a:b], vit[a:b] / 3.6
    rapport_v = float(np.median(v * 3.6 / (rpm / 1000)))
    # vitesse lissée (déduite du régime, plus fine), puis dérivée par régression glissante
    vl = rpm / 1000 * rapport_v / 3.6
    pts = []
    for i in range(2, len(t) - 2):
        tt, vv = t[i - 2:i + 3], vl[i - 2:i + 3]
        acc = np.polyfit(tt - tt[0], vv, 1)[0]
        if acc <= 0:
            continue
        f = m * INERTIE * acc + 0.5 * 1.2 * CDA * vl[i] ** 2 + CRR * m * 9.81
        ch_roue = f * vl[i] / 735.5
        ch_mot = ch_roue / (1 - pertes)
        pts.append({"regime": float(rpm[i]), "ch_roue": round(ch_roue, 1), "ch_moteur": round(ch_mot, 1),
                    "couple_nm": round(ch_mot * 735.5 / (rpm[i] * 2 * np.pi / 60), 1)})
    if not pts:
        return {"erreur": "Pas d'accélération mesurable"}
    pic = max(pts, key=lambda p: p["ch_moteur"])
    return {"points": pts, "pic": pic, "couple_max": max(p["couple_nm"] for p in pts), "rapport_kmh_1000": round(rapport_v, 2),
            "duree_s": round(float(t[-1] - t[0]), 1),
            "avertissement": "Estimation route (masse, aérodynamique, pente et vent influent) : à comparer à elle-même avant/après."}
