"""Reconnaissance du rôle des cartes par leur FORME, sans définition ni données de quiconque.

Chaque carte détectée est décrite par des caractéristiques générales : dimensions, nature des axes (régime,
pression atmosphérique, pédale/pourcentage, débit…), plage et allure des valeurs. Deux sources de règles :
  1. des règles de base écrites à la main (diesel Bosch EDC15/16/17), valables partout ;
  2. des « prototypes » appris EN LOCAL à partir d'une définition (DAMOS, A2L, XDF, KP), d'un profil confirmé ou
     de cartes reconnues par l'utilisateur. Un prototype ne contient que des caractéristiques chiffrées
     (dimensions, plages d'axes et de valeurs) : ni adresse, ni nom, ni donnée du fichier. Il peut donc être
     partagé avec la communauté (communaute/formes/<famille>.json) pour rendre la reconnaissance meilleure
     chez tout le monde."""
import json
import re
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
LOCAL = RACINE / "bibliotheque" / "formes_apprises.json"
COMMUN = RACINE / "communaute" / "formes"

NOMS = {"demande_conducteur": "Demande conducteur (couple selon pédale)",
        "limiteur_couple": "Limiteur de couple",
        "couple_vers_quantite": "Conversion couple → quantité injectée",
        "limiteur_fumee": "Limiteur de fumée (lambda mini)",
        "consigne_turbo": "Consigne de pression turbo",
        "turbo_max": "Pression turbo maxi (selon pression atmosphérique)",
        "consigne_rail": "Consigne de pression rail",
        "duree_injection": "Durée d'injection",
        "consigne_ralenti": "Consigne de régime de ralenti",
        "consigne_air_egr": "Consigne de masse d'air (régulation EGR) — lecture seule",
        "linearisation_capteur": "Linéarisation de capteur — lecture seule"}


# ---------------- caractéristiques ----------------
def type_axe(a):
    a = np.asarray(a, float)
    if len(a) < 3:
        return "court"
    if not np.all(np.diff(a) > 0):
        return "non_monotone"
    lo, hi = a.min(), a.max()
    if 2500 <= hi <= 8000 and lo <= 1500:
        return "regime"
    if 450 <= lo and 900 <= hi <= 1200:
        return "patm"
    if lo <= 100 and 6000 <= hi <= 10500:
        return "pct_ou_debit"            # pédale (% × 100) ou débit / couple (× 100)
    if lo >= 1000 and hi >= 10000:
        return "air"                     # masse d'air (mg/coup × 10) ou pression rail
    return "autre"


def type_axe_y(a):
    """Axe Y (EDC15/16/17 : l'axe X est presque toujours le régime) : pression atmosphérique, masse d'air, ou
    « charge » (pédale, quantité injectée, couple)."""
    a = np.asarray(a, float)
    if len(a) < 3 or not np.all(np.diff(a) > 0):
        return "non_monotone"
    lo, hi = a.min(), a.max()
    if 450 <= lo and 900 <= hi <= 1200:
        return "patm"
    if lo >= 1000 and hi >= 9000:
        return "air"
    if lo <= 1000 and 2000 <= hi <= 12000:
        return "charge"
    return "autre"


def caracteristiques(c, data):
    v = c.lire(data).astype(float)
    f = {"nx": int(c.nx), "ny": int(c.ny), "ax": type_axe(c.axe_x),
         "ay": type_axe_y(c.axe_y) if c.ny > 1 else "-",
         "x0": float(c.axe_x[0]), "x1": float(c.axe_x[-1]),
         "y0": float(c.axe_y[0]) if c.ny > 1 else 0.0, "y1": float(c.axe_y[-1]) if c.ny > 1 else 0.0,
         "vmin": float(v.min()), "vmax": float(v.max()), "vmed": float(np.median(v)),
         "plat": bool(np.ptp(v) == 0)}
    if c.ny > 1:                          # croît-elle avec l'axe Y (pédale, débit) ?
        f["croit_y"] = float(np.mean(np.diff(v, axis=0) >= 0))
    elif v.size > 2:                      # courbe : décroît-elle le long de X (ralenti selon température) ?
        f["decroit_x"] = float(np.mean(np.diff(v.ravel()) <= 0))
    return f


# ---------------- règles de base (diesel EDC15/16/17, valeurs brutes) ----------------
def _regles_base(f):
    """Score 0..1 par rôle d'après des connaissances générales."""
    s = {}
    d2 = f["ny"] > 1
    if d2 and f["ax"] == "regime" and 800 <= f["vmin"] <= 1200 and 1800 <= f["vmax"] <= 3600 \
            and f["ay"] == "charge":
        s["consigne_turbo"] = 0.8
    if d2 and f["ax"] == "regime" and f["ay"] == "patm" and 1800 <= f["vmin"] and f["vmax"] <= 3800:
        s["turbo_max"] = 0.85
    if d2 and f["ax"] == "regime" and 700 <= f["vmin"] <= 1300 and 1050 <= f["vmax"] <= 2500 \
            and f["ay"] in ("air", "charge"):
        s["limiteur_fumee"] = 0.75
    if d2 and f["ax"] == "regime" and f["ay"] == "charge" and 1500 <= f["vmin"] <= 5000 and 9000 <= f["vmax"] <= 22000:
        s["consigne_rail"] = 0.75
    if not d2 and f["ax"] == "regime" and 1000 <= f["vmax"] <= 8000 and f["nx"] >= 8 and f["vmin"] >= 0:
        s["limiteur_couple"] = 0.45            # beaucoup de courbes ont cette allure : faible sans apprentissage
    if d2 and f["ax"] == "regime" and f["ay"] == "charge" and f["vmin"] <= 50 and 1500 <= f["vmax"] <= 8000 \
            and f.get("croit_y", 0) > 0.9 and f["y1"] >= 6000:
        s["demande_conducteur"] = 0.6          # Y = pédale (0..100 % × 100)
    if d2 and f["ax"] == "regime" and f["ay"] == "charge" and f["vmin"] <= 50 and 5000 <= f["vmax"] <= 15000 \
            and f.get("croit_y", 0) > 0.9 and f["y1"] < 6000:
        s["couple_vers_quantite"] = 0.55       # Y = couple (Nm × 10), valeurs = quantité (mg × 100)
    if d2 and f["ax"] not in ("regime",) and f["x1"] >= 12000 and f["vmin"] <= 50 and 1000 <= f["vmax"] <= 6000:
        s["duree_injection"] = 0.6
    # ralenti : courbe selon la température moteur (0,1 K brut ou °C), régime qui baisse quand le moteur chauffe
    if not d2 and 5 <= f["nx"] <= 20 and 600 <= f["vmin"] <= 1100 and 750 <= f["vmax"] <= 1800 \
            and f["vmax"] > f["vmin"] and f.get("decroit_x", 0) >= 0.8:
        temp = (2200 <= f["x0"] <= 2900 and 3300 <= f["x1"] <= 4100) or (-50 <= f["x0"] <= 30 and 50 <= f["x1"] <= 140)
        s["consigne_ralenti"] = 0.65 if temp else 0.4
    return s


# ---------------- prototypes appris ----------------
def _proche(f, p):
    """Distance d'une carte à un prototype (0 = identique). None si incompatible."""
    if f["nx"] != p["nx"] or f["ny"] != p["ny"] or f["ax"] != p["ax"] or f["ay"] != p["ay"]:
        return None
    dist = 0.0
    for k, tol in (("x0", 0.25), ("x1", 0.25), ("y0", 0.3), ("y1", 0.3), ("vmin", 0.35), ("vmax", 0.35)):
        ref = max(abs(p[k]), 50.0)
        dist += min(1.0, abs(f[k] - p[k]) / (ref * tol)) / 6
    return dist


_CACHE_PROTOS = {}


def charger_prototypes(famille="", confirmes=False):
    """Prototypes locaux + communautaires (même famille de calculateur si connue). Les formes partagées passent
    par le croisement (consensus.py) : chacune porte « _statut » (sure / confirmee / non_confirmee) ; les
    aberrantes et les contredites sont écartées. confirmes=True : sans les non confirmées."""
    from . import consensus as CS
    fichiers = [LOCAL] + (sorted(COMMUN.glob("*.json")) if COMMUN.exists() else [])
    cle = tuple((str(f), f.stat().st_mtime) for f in fichiers if f.exists())
    if _CACHE_PROTOS.get("cle") != cle:
        tous = []
        for f in fichiers:
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            local = f == LOCAL
            sur = local or CS.sure(f)
            org = "local" if local else CS.origine(f, d)
            for p in d.get("prototypes", []) if isinstance(d, dict) else []:
                if isinstance(p, dict) and not str(p.get("famille", "")).startswith("repere-"):      # celles-là : reperes.py
                    tous.append({**p, "_sure": sur, "_origine": org})
        _CACHE_PROTOS.update(cle=cle, protos=CS.statuer_formes(tous, _proche, NOMS))
    out = []
    for p in _CACHE_PROTOS["protos"]:
        if confirmes and p["_statut"] == "non_confirmee":
            continue
        if not famille or not p.get("famille") or _meme_famille(p["famille"], famille):
            out.append(p)
    return out


def _meme_famille(a, b):
    a, b = re.sub(r"\W", "", a.upper()), re.sub(r"\W", "", b.upper())
    return a[:5] == b[:5]                 # EDC16C39 ~ EDC16C8 ~ EDC16U : même génération


def apprendre(data, cartes, roles_connus: dict, famille, source):
    """roles_connus : {offset: rôle} issu d'une définition, d'un profil ou d'une confirmation. Enregistre des
    prototypes ANONYMES (caractéristiques seulement) dans bibliotheque/formes_apprises.json. Renvoie le nombre."""
    par_off = {c.offset: c for c in cartes}
    par_off.update({c.data_offset: c for c in cartes})
    nouveaux = []
    for off, role in roles_connus.items():
        c = par_off.get(off)
        if c is None or role not in NOMS:
            continue
        f = caracteristiques(c, data)
        if f["plat"]:
            continue
        nouveaux.append({**{k: f[k] for k in ("nx", "ny", "ax", "ay", "x0", "x1", "y0", "y1", "vmin", "vmax")},
                         "role": role, "famille": famille or "", "source": source})
    try:
        base = json.loads(LOCAL.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        base = {"format": "mapgab-formes/1", "prototypes": []}
    vus = {json.dumps({k: v for k, v in p.items() if k != "source"}, sort_keys=True) for p in base["prototypes"]}
    n = 0
    for p in nouveaux:
        k = json.dumps({k: v for k, v in p.items() if k != "source"}, sort_keys=True)
        if k not in vus:
            vus.add(k)
            base["prototypes"].append(p)
            n += 1
    LOCAL.parent.mkdir(parents=True, exist_ok=True)
    LOCAL.write_text(json.dumps(base, ensure_ascii=False, indent=0), encoding="utf-8")
    return n


# ---------------- reconnaissance ----------------
def reconnaitre(data, cartes, famille="", prototypes=None):
    """{offset: {"role", "nom", "confiance", "par", "principale"}} pour les cartes dont le rôle est reconnu."""
    protos = charger_prototypes(famille) if prototypes is None else prototypes
    index = {}                              # milliers de formes : on ne compare qu'aux formes de même structure
    for p in protos:
        index.setdefault((p["nx"], p["ny"], p["ax"], p["ay"]), []).append(p)
    res = {}
    for c in cartes:
        try:
            f = caracteristiques(c, data)
        except Exception:  # noqa
            continue
        if f["plat"] or c.nx * max(c.ny, 1) < 6:
            continue
        best, par_role = None, {}
        for p in index.get((f["nx"], f["ny"], f["ax"], f["ay"]), ()):
            dist = _proche(f, p)
            if dist is not None and dist < 0.45:
                conf = round(0.97 - dist, 2)
                par = "forme apprise"
                if p.get("_statut") == "non_confirmee":   # une seule source : simple piste, jamais pour un stage
                    conf, par = min(conf, 0.5), f"forme partagée non confirmée ({p.get('_sources', 1)} source)"
                elif p.get("_statut") == "confirmee":
                    par = f"forme partagée confirmée par {p.get('_sources')} sources"
                par_role[p["role"]] = max(conf, par_role.get(p["role"], 0))
                if not best or conf > best[1]:
                    best = (p["role"], conf, par)
        if best and len(par_role) > 1:          # deux rôles presque aussi proches : on le dit, on ne devine pas
            second = sorted(par_role.values())[-2]
            if best[1] - second < 0.05:
                best = (best[0], round(min(best[1], 0.55), 2), "forme apprise (ambiguë)")
        if not best:
            s = _regles_base(f)
            if s:
                r = max(s, key=s.get)
                best = (r, s[r], "règles de base")
        if best:
            res[c.offset] = {"role": best[0], "nom": NOMS[best[0]], "confiance": best[1], "par": best[2]}
    # la plus « typique » de chaque rôle = principale, les autres = variantes (régénération, modes, rapports)
    for role in NOMS:
        offs = [o for o, r in res.items() if r["role"] == role]
        if offs:
            p = max(offs, key=lambda o: (res[o]["confiance"], -o))
            for o in offs:
                res[o]["principale"] = (o == p)
                if o != p:
                    res[o]["nom"] += " (variante)"
    return res


def evaluer(data, cartes, verite: dict, famille="", prototypes=None):
    """Compare la reconnaissance à une vérité connue {offset: rôle}. Pour mesurer et améliorer les règles."""
    r = reconnaitre(data, cartes, famille, prototypes)
    par_data = {c.data_offset: c.offset for c in cartes}
    ok, rate, faux = [], [], []
    for off, role in verite.items():
        o = par_data.get(off, off)
        if r.get(o, {}).get("role") == role:
            ok.append((hex(o), role))
        else:
            rate.append((hex(o), role, r.get(o, {}).get("role")))
    connus = {par_data.get(o, o) for o in verite}
    faux = [(hex(o), x["role"]) for o, x in r.items() if o not in connus and x["confiance"] >= 0.7 and x.get("principale")]
    return {"trouvees": len(ok), "total": len(verite), "ratees": rate, "fausses_principales": faux,
            "reconnues": len(r)}
