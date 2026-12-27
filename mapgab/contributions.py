"""Ce que les logs apprennent à MapGab, en version anonyme et partageable avec la communauté.

* roles   : cartes confirmées par un log réel, par numéro de logiciel (adresse, dimensions, rôle). Uniquement ce
            qu'un log a prouvé : jamais une adresse venue d'un DAMOS ou d'un A2L.
* mesures : résumé chiffré d'un log pied au plancher (turbo, rail, EGT, lambda, air) par moteur, calculateur et
            état de la carto (origine / modifiée), pour recaler le banc virtuel et les limites de chacun.

Jamais partagé : le log brut, le fichier calculateur, le numéro de châssis, la position GPS, les dates et heures,
les noms de fichiers ou de clients.
"""
import hashlib
import json
import re
import time
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
LOCAL = RACINE / "bibliotheque" / "contributions_logs.json"
COMMUN = RACINE / "communaute" / "logs"
FORMAT = "mapgab-logs/1"
TRANCHES = list(range(1500, 4501, 500))          # régimes pour le résumé par tranche


def _charger(p=None):
    try:
        return json.loads(Path(p or LOCAL).read_text(encoding="utf-8"))
    except Exception:  # noqa
        return {}


def _sauver(d):
    LOCAL.parent.mkdir(parents=True, exist_ok=True)
    LOCAL.write_text(json.dumps(d, ensure_ascii=False, indent=0), encoding="utf-8")


# ---------- 1. cartes confirmées par un log ----------
def noter_role(sw, famille, carte, role, nom_role, source="log", preuve=None):
    """Appelé quand un log confirme le rôle d'une carte. Rien n'est noté sans numéro de logiciel. preuve : points du log,
    seulement s'il est signé par MapGab (certificat)."""
    if not sw or not role or not source.startswith("log"):
        return
    d = _charger()
    e = d.setdefault("roles", {}).setdefault(str(sw), {"famille": famille or "", "cartes": {}})
    e["famille"] = famille or e.get("famille", "")
    e["cartes"][hex(carte.offset)] = {"role": role, "nom": nom_role, "nx": int(getattr(carte, "nx", 0) or 0),
                                     "ny": int(getattr(carte, "ny", 0) or 0), **({"preuve": preuve} if preuve else {})}
    _sauver(d)


def noter_structure(sw, famille, cartes):
    """Cartes nommées « sûr » par leur structure sur une carto d'origine : [[adresse, nx, ny, type, rang, sur]]."""
    if not sw or len(cartes) < 15:
        return False
    d = _charger()
    e = d.setdefault("roles", {}).setdefault(str(sw), {"famille": famille or "", "cartes": {}})
    if e.get("structure") == cartes:
        return False
    e["structure"] = cartes
    _sauver(d)
    return True


# ---------- 2. mesures d'un log ----------
def resumer(log):
    """Résumé d'un log pied au plancher, ou None s'il n'y en a pas assez (comme le contrôle des paliers)."""
    from .limites import _col
    r, ped = _col(log, "regime"), _col(log, "pedale")
    if r is None or ped is None or not len(r):
        return None
    pp = (ped >= (90 if np.nanmax(ped) > 1.5 else 0.9)) & (r > 1300) & (r < 4800)
    if pp.sum() < 10:
        return None
    sig = {"turbo_mes": _col(log, "turbo_mes", exclure=("consigne", "demandée")), "turbo_cons": _col(log, "turbo_cons"),
           "rail_mes": _col(log, "rail_mes", exclure=("consigne", "demandée")), "rail_cons": _col(log, "rail_cons"),
           "egt": _col(log, "egt"), "lambda": _col(log, "lambda"), "t_air": _col(log, "t_air"),
           "quantite": _col(log, "quantite")}
    sig = {k: v for k, v in sig.items() if v is not None and np.isfinite(v[pp]).sum() >= 5}
    if not sig:
        return None
    res = {"points": int(pp.sum()), "regime": [int(np.nanmin(r[pp])), int(np.nanmax(r[pp]))], "maxi": {}, "tranches": {}}
    for k, v in sig.items():
        res["maxi"][k] = round(float(np.nanmin(v[pp]) if k == "lambda" else np.nanmax(v[pp])), 2)
    for a in TRANCHES:
        m = pp & (r >= a - 250) & (r < a + 250)
        if m.sum() >= 3:
            res["tranches"][str(a)] = {k: round(float(np.nanmedian(v[m])), 2) for k, v in sig.items()
                                       if np.isfinite(v[m]).sum() >= 2}
    if "turbo_mes" in sig and "turbo_cons" in sig:
        res["maxi"]["turbo_ecart"] = round(float(np.nanmax(np.abs(sig["turbo_mes"][pp] - sig["turbo_cons"][pp]))), 1)
    return res


def noter_mesures(log, contexte):
    """Garde le résumé d'un log pied au plancher avec son contexte anonyme. Renvoie le résumé ou None."""
    res = resumer(log)
    if not res:
        return None
    entree = {"contexte": {k: v for k, v in (contexte or {}).items() if v not in (None, "", {})}, **res}
    cle = hashlib.sha1(json.dumps(entree, sort_keys=True).encode()).hexdigest()[:16]   # même log importé 2 fois
    d = _charger()
    l = d.setdefault("mesures", [])
    if any(x.get("id") == cle for x in l):
        return res
    l.append({"id": cle, **entree})
    d["mesures"] = l[-300:]
    _sauver(d)
    return res


# ---------- 3. partage ----------
def a_partager():
    """Contenu partageable : uniquement les champs prévus, rien d'autre."""
    d = _charger()
    roles = {sw: {"famille": e.get("famille", ""),
                  "cartes": {a: {k: c[k] for k in ("role", "nom", "nx", "ny", "preuve") if k in c} for a, c in e.get("cartes", {}).items()},
                  **({"structure": e["structure"]} if e.get("structure") else {})}
             for sw, e in d.get("roles", {}).items() if e.get("cartes") or e.get("structure")}
    cles_ctx = ("famille", "logiciel", "carburant", "cylindree", "cylindres", "puissance_origine", "couple_origine",
                "carto", "stage")
    mesures = [{"contexte": {k: m["contexte"][k] for k in cles_ctx if k in m.get("contexte", {})},
                **{k: m[k] for k in ("points", "regime", "maxi", "tranches") if k in m}} for m in d.get("mesures", [])]
    return {"format": FORMAT, "roles": roles, "mesures": mesures}


def etat():
    d = _charger()
    com = communautaires()
    return {"roles_logiciels": len(d.get("roles", {})), "cartes": sum(len(e.get("cartes", {})) for e in d.get("roles", {}).values()),
            "mesures": len(d.get("mesures", [])), "commun_logiciels": len(com["roles"]), "commun_mesures": len(com["mesures"])}


# ---------- 4. contributions de la communauté ----------
def communautaires():
    """Contributions de la communauté, croisées (consensus.py) : un rôle n'est « confirmé » que si plusieurs
    sources différentes le prouvent par un log, sans contradiction ; les mesures aberrantes sont écartées."""
    from . import consensus as CS
    entrees, mesures, familles, structures = [], [], {}, {}
    for f in sorted(COMMUN.glob("*.json")) if COMMUN.exists() else []:
        d = _charger(f)
        if d.get("format") != FORMAT:
            continue
        sur, org = CS.sure(f), CS.origine(f, d)
        for sw, e in (d.get("roles") or {}).items():
            if not isinstance(e, dict):
                continue
            familles.setdefault(sw, e.get("famille", ""))
            if isinstance(e.get("structure"), list) and len(e["structure"]) < 80:
                structures.setdefault(sw, {}).setdefault(json.dumps(e["structure"]), set()).add("sure" if sur else org)
            for a, c in (e.get("cartes") or {}).items():
                if isinstance(c, dict) and c.get("role") and re.fullmatch(r"0x[0-9a-fA-F]{1,8}", str(a)):
                    entrees.append((sw, a.lower(), c["role"], {k: c[k] for k in ("nom", "nx", "ny", "preuve") if k in c}, org, sur))
        mesures += [m for m in (d.get("mesures") or []) if isinstance(m, dict)]
    roles = {sw: {"famille": familles.get(sw, ""), "cartes": cartes}
             for sw, cartes in CS.statuer_roles(entrees).items()}
    # structure : retenue si elle vient d'une source sûre, ou si deux sources différentes disent exactement la même chose
    accord = {sw: json.loads(t) for sw, x in structures.items() for t, o in x.items() if "sure" in o or len(o) >= CS.SEUILS["logs"]}
    return {"roles": roles, "mesures": CS.filtrer_mesures(mesures), "structures": accord, "familles": familles}


def reconnaitre(sw, cartes, data=None):
    """{offset: {role, nom, confirmations, statut}} pour les cartes de ce logiciel prouvées par des logs de la
    communauté (même adresse ET mêmes dimensions). statut : sure / certifiee / confirmee / non_confirmee / ailleurs
    (log valable, mais la carte de CE fichier est différente : on ne l'utilise pas ici)."""
    e = communautaires()["roles"].get(str(sw)) if sw else None
    if not e:
        return {}
    par_off = {c.offset: c for c in cartes}
    out = {}
    for a, c in e["cartes"].items():
        k = par_off.get(int(a, 16))
        if k is None or (c.get("nx") and int(getattr(k, "nx", 0) or 0) != c["nx"]) or \
                (c.get("ny") and int(getattr(k, "ny", 0) or 0) != c["ny"]):
            continue
        statut = c.get("statut", "non_confirmee")
        if data is not None and c.get("preuve"):
            from .certificat import R2_MINI, refaire
            if refaire(c["preuve"], k, data) < R2_MINI:
                statut = "ailleurs"
        out[k.offset] = {"role": c.get("role"), "nom": c.get("nom"), "confirmations": c.get("sources", 1), "statut": statut}
    return out


def mesures_moteur(famille, cylindree=None):
    """Mesures réelles de la communauté pour une famille de calculateur (et cylindrée si connue)."""
    out = []
    for m in communautaires()["mesures"]:
        c = m.get("contexte", {})
        if famille and c.get("famille") != famille:
            continue
        if cylindree and c.get("cylindree") and abs(float(c["cylindree"]) - float(cylindree)) > 60:
            continue
        out.append(m)
    return out
