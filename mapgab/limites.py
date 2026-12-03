"""Contrôle d'un log pied au plancher après un palier du stage max : dit si le moteur supporte le palier suivant.
Règles fixes de mappeur : turbo qui ne suit plus ou dépasse, rail qui décroche, EGT, air trop chaud, fumée,
patinage d'embrayage. Un seul défaut = on s'arrête et on garde le palier précédent."""
import numpy as np

CANAUX = {   # signal -> mots-clés (minuscules) dans le nom des colonnes du log
    "regime": ["régime moteur", "régime", "rpm"],
    "pedale": ["pédale", "accélérateur"],
    "vitesse": ["vitesse véhicule", "vitesse"],
    "turbo_cons": ["consigne turbo", "pression turbo demandée"],
    "turbo_mes": ["pression turbo mesurée", "pression collecteur absolue", "pression collecteur", "pression turbo"],
    "rail_cons": ["consigne rail", "pression de rampe demandée"],
    "rail_mes": ["pression de rampe mesurée", "pression rampe", "pression rail"],
    "egt": ["température gaz", "egt", "échappement"],
    "t_air": ["température air admission", "température d'air", "t° air"],
    "lambda": ["lambda"],
    "vnt": ["commande turbo", "commande vnt", "vnt", "électrovanne turbo", "n75", "rapport cyclique turbo"],
    "quantite": ["quantité injectée", "quantite injectee", "débit injecté"],
}


def _col(log, signal, exclure=()):
    for mot in CANAUX[signal]:
        for nom, v in zip(log["colonnes"], log["donnees"]):
            n = nom.lower()
            if mot in n and not any(e in n for e in exclure):
                return np.array([np.nan if x is None else x for x in v], float)
    return None


def _duree(masque, t, mini=0.8):
    """Vrai si le masque reste vrai au moins `mini` secondes d'affilée."""
    debut = None
    for i, m in enumerate(masque):
        if m:
            debut = t[i] if debut is None else debut
            if t[i] - debut >= mini:
                return True
        else:
            debut = None
    return False


def controler(log, moteur, palier):
    from .expertise import effectif
    moteur = effectif(moteur)                    # limites matérielles + tolérance du profil
    t = np.array([np.nan if x is None else x for x in log["donnees"][0]], float)
    r, ped = _col(log, "regime"), _col(log, "pedale")
    if r is None or ped is None:
        return {"ok": False, "verdict": "incomplet", "defauts": ["il faut au moins le régime et la pédale dans le log"]}
    pp = ped >= (90 if np.nanmax(ped) > 1.5 else 0.9)           # pied au plancher (en % ou en 0-1)
    pp &= (r > 1800) & (r < 4600)
    if pp.sum() < 10:
        return {"ok": False, "verdict": "incomplet", "defauts": [
            "pas assez de points pied au plancher : fais deux accélérations à fond de 1500 à 4500 tr/min en 3e"]}
    defauts, mesures, absents = [], {}, []

    tc, tm = _col(log, "turbo_cons"), _col(log, "turbo_mes", exclure=("consigne", "demandée"))
    if tc is not None and tm is not None:
        ecart = tm - tc
        mesures["turbo_ecart_max_mbar"] = int(np.nanmax(np.abs(ecart[pp])))
        if _duree(pp & (ecart > 150), t):
            defauts.append("turbo en dépassement (> 150 mbar au-dessus de la consigne) : géométrie variable en butée")
        if _duree(pp & (ecart < -200) & (r > 2200), t, 1.0):
            defauts.append("le turbo ne suit plus la consigne (> 200 mbar en dessous) : il est à sa limite")
    else:
        absents.append("pression turbo consigne et mesurée")
    if tm is not None and np.nanmax(tm[pp]) > moteur.get("turbo_max_mbar", 2600):
        defauts.append(f"pression turbo {int(np.nanmax(tm[pp]))} mbar > maxi matériel {moteur.get('turbo_max_mbar', 2600)}")

    rc, rm = _col(log, "rail_cons"), _col(log, "rail_mes", exclure=("consigne", "demandée"))
    if rc is not None and rm is not None:
        mesures["rail_ecart_max_bar"] = int(np.nanmax(np.abs((rc - rm)[pp])))
        if _duree(pp & (rc - rm > 100), t):
            defauts.append("le rail décroche (> 100 bar sous la consigne) : pompe HP à sa limite")
    else:
        absents.append("pression rail consigne et mesurée")

    egt = _col(log, "egt")
    if egt is not None:
        mesures["egt_max_c"] = int(np.nanmax(egt[pp]))
        if _duree(pp & (egt > moteur.get("egt_max_c", 780)), t, 1.0):
            defauts.append(f"température d'échappement > {moteur.get('egt_max_c', 780)} °C")
    else:
        absents.append("température d'échappement (EGT)")
    ta = _col(log, "t_air")
    if ta is not None:
        mesures["t_air_max_c"] = int(np.nanmax(ta[pp]))
        if mesures["t_air_max_c"] > moteur.get("t_air_max_c", 60):
            defauts.append(f"air d'admission à {mesures['t_air_max_c']} °C : échangeur saturé")
    la = _col(log, "lambda")
    if la is not None:
        mesures["lambda_min"] = round(float(np.nanmin(la[pp])), 3)
        if _duree(pp & (la < 1.02), t, 0.5):
            defauts.append(f"lambda {mesures['lambda_min']} : trop de fumée")

    v = _col(log, "vitesse")                                     # patinage : régime qui monte plus vite que la vitesse
    if v is not None:
        ok = pp & (v > 30)
        if ok.sum() > 10:
            k = r[ok] / v[ok]
            d = np.abs(np.diff(k)) / k[:-1]
            if np.nanpercentile(d, 95) > 0.04:
                defauts.append("rapport régime / vitesse instable pied au plancher : l'embrayage patine")
    else:
        absents.append("vitesse véhicule (patinage d'embrayage)")

    if defauts:
        return {"ok": False, "verdict": "limite atteinte", "palier": palier, "defauts": defauts, "mesures": mesures,
                "absents": absents, "conseil": f"garde le palier {palier - 1 if palier > 1 else 'stage 2'} : c'est le maximum sûr de ce moteur"}
    if len(absents) >= 3:
        return {"ok": False, "verdict": "incomplet", "palier": palier, "mesures": mesures, "absents": absents,
                "defauts": ["trop de paramètres manquants pour valider sans risque : ajoute " + ", ".join(absents)]}
    return {"ok": True, "verdict": "sain", "palier": palier, "mesures": mesures, "absents": absents,
            "conseil": f"palier {palier} validé : le palier {palier + 1} est permis"}
