"""Style des mappeurs pros, appris sur TOUTES les paires origine → modifiée de la bibliothèque.

Pour chaque famille de calculateur (EDC15, EDC16, EDC17, PCR2.1, SID, MED17…) et chaque calculateur précis, et pour
chaque rôle de carte (limiteur de couple, demande, fumée, turbo, rail, durée, avance…), MapGab mesure :
  - de combien les pros modifient (médiane = réglage sûr, 75e centile = poussé, 90e = maxi constaté) ;
  - OÙ ils modifient : profil le long du régime (10 tranches) et de la charge (10 tranches) — le « geste » du pro ;
  - la part de la carte touchée et la douceur des transitions ;
  - la COHÉRENCE entre cartes : quand le couple monte de X %, de combien montent turbo, rail, fumée, durée…
Les modifications bâclées ou hors sujet (cartes mises à zéro, valeurs aberrantes, suppressions FAP/EGR) sont écartées.

Résultat : bibliotheque/style_pro.json (+ rapport lisible style_pro_rapport.md). Il ne contient que des statistiques
(pourcentages, profils) : aucune adresse, aucun nom de DAMOS, aucun fichier — partageable avec la communauté.
"""
import json
import re
import time
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
SORTIE = RACINE / "bibliotheque" / "style_pro.json"
RAPPORT = RACINE / "bibliotheque" / "style_pro_rapport.md"
COMMUN = RACINE / "communaute" / "style_pro.json"
TRANCHES = 10
MIN_PAIRES = 3                     # en dessous, pas de statistique (pas assez d'exemples)
ROLES_STAGE = ("demande_conducteur", "limiteur_couple", "couple_vers_quantite", "limiteur_fumee", "consigne_turbo",
               "turbo_max", "consigne_rail", "duree_injection", "avance")


def _famille(ecu):
    from .reconnaissance import famille_courte, famille
    f = famille(ecu or "")
    return famille_courte(f) if f else ""


def _profil(r, ch, axe):
    """Ratio médian des cellules modifiées par tranche de l'axe (0 = début, 9 = fin), None si rien dans la tranche."""
    n = r.shape[axe]
    out = []
    for t in range(TRANCHES):
        a, b = int(t * n / TRANCHES), max(int((t + 1) * n / TRANCHES), int(t * n / TRANCHES) + 1)
        sl = (slice(None), slice(a, b)) if axe == 1 else (slice(a, b), slice(None))
        m = ch[sl]
        out.append(float(np.median(r[sl][m])) if m.any() else None)
    return out


def _douceur(r):
    """0 = marches d'escalier, 1 = transitions douces (écart moyen entre cellules voisines rapporté au gain)."""
    g = np.abs(r - 1)
    if g.max() < 1e-6:
        return 1.0
    d = [np.abs(np.diff(r, axis=a)).mean() for a in (0, 1) if r.shape[a] > 1]
    return float(max(0.0, 1 - (np.mean(d) / g.max() if d else 0)))


def _suspect(role, r, ori):
    """Modification à écarter : carte mise à zéro / suppression, ratios absurdes."""
    if not np.isfinite(r).all():
        return True
    if (r <= 0.05).mean() > 0.2 and role not in ("limiteur_fumee",):      # carte vidée (suppression)
        return True
    if r.max() > 4 or (role != "limiteur_fumee" and r.min() < 0.4):
        return True
    return False


def _roles_connus(db):
    """(logiciel, offset) → rôle et clé d'axes → rôle, d'après les noms (DAMOS, WinOLS, ECM) et identifications."""
    from .reconnaissance import init
    init(db)
    par_adr, par_cle = {}, defaultdict(lambda: defaultdict(int))
    for sw, off, role, cle in db.execute("SELECT logiciel, offset, role, cle_axes FROM etiquettes WHERE role<>''"):
        par_adr[(sw, off)] = role
        par_cle[cle][role] += 1
    try:
        for sw, adr, role in db.execute("SELECT logiciel, adresse, role FROM identifications "
                                        "WHERE role<>'' AND COALESCE(etat,'')<>'rejete'"):
            par_adr.setdefault((sw, adr), role)
    except Exception:  # noqa
        pass
    cle_role = {c: max(d, key=d.get) for c, d in par_cle.items()
                if max(d.values()) >= 2 and max(d.values()) / sum(d.values()) >= 0.7}
    return par_adr, cle_role


def _role(row, par_adr, cle_role, protos_index):
    from .reconnaissance import cle_axes
    from . import forme
    sw, off, nx, ny, ax, ay = row["logiciel"], row["offset"], row["nx"], row["ny"], row["ax"], row["ay"]
    r = par_adr.get((sw, off))
    if r:
        return r, "nom"
    c = SimpleNamespace(nx=nx, ny=ny, axe_x=ax, axe_y=ay)
    r = cle_role.get(cle_axes(c))
    if r:
        return r, "structure"
    o = row["ori"]
    f = {"nx": nx, "ny": ny, "ax": forme.type_axe(ax), "ay": forme.type_axe_y(ay) if ny > 1 else "-",
         "x0": float(ax[0]), "x1": float(ax[-1]), "y0": float(ay[0]) if ny > 1 else 0.0,
         "y1": float(ay[-1]) if ny > 1 else 0.0, "vmin": float(o.min()), "vmax": float(o.max()),
         "vmed": float(np.median(o)), "plat": bool(np.ptp(o) == 0)}
    if ny > 1:
        f["croit_y"] = float(np.mean(np.diff(o, axis=0) >= 0))
    elif o.size > 2:
        f["decroit_x"] = float(np.mean(np.diff(o.ravel()) <= 0))
    best = None
    for p in protos_index.get((f["nx"], f["ny"], f["ax"], f["ay"]), ()):
        d = forme._proche(f, p)
        if d is not None and d < 0.35 and (best is None or d < best[1]):
            best = (p["role"], d)
    if best and best[0] not in ("duree_injection", "avance"):    # formes trop proches d'autres cartes : écartées
        return best[0], "forme"
    return None, None                       # règles générales trop vagues pour une statistique de pros


def _resume(v):
    a = np.array(v, float)
    return {"n": int(a.size), "med": round(float(np.median(a)), 1), "p10": round(float(np.percentile(a, 10)), 1),
            "p25": round(float(np.percentile(a, 25)), 1),
            "p75": round(float(np.percentile(a, 75)), 1), "p90": round(float(np.percentile(a, 90)), 1)}


def _profil_moyen(lst):
    out = []
    for t in range(TRANCHES):
        vals = [p[t] for p in lst if p and p[t] is not None]
        out.append(round((float(np.median(vals)) - 1) * 100, 1) if len(vals) >= 2 else None)
    return out


def analyser(log=print, avance=None):
    """Parcourt toutes les cartes apprises de la bibliothèque et construit le style des pros. Une seule passe."""
    from . import biblio, forme
    db = biblio._db()
    t0 = time.time()
    par_adr, cle_role = _roles_connus(db)
    protos = forme.charger_prototypes("", confirmes=True)
    idx = {}
    for p in protos:
        idx.setdefault((p["nx"], p["ny"], p["ax"], p["ay"]), []).append(p)
    total = db.execute("SELECT COUNT(*) FROM apprises").fetchone()[0]
    # cartos produites par MapGab lui-même (stages, essais) : ce ne sont pas des pros, on ne s'apprend pas soi-même
    maison = {pid for pid, ch in db.execute("SELECT p.id, f.chemin FROM paires p JOIN fichiers f ON f.id = p.modif")
              if re.search(r"mapgab|_SCS_|stage\s?max", ch or "", re.I)}
    log(f"Style des pros : analyse de {total} cartes modifiées ({len(par_adr)} rôles connus par nom, "
        f"{len(cle_role)} par structure, {len(protos)} formes ; {len(maison)} paires faites par MapGab ignorées)")
    G = defaultdict(lambda: defaultdict(lambda: {"gains": [], "gmax": [], "pr": [], "pc": [], "part": [], "douceur": []}))
    paires_roles = defaultdict(dict)          # paire -> {role: gain}
    paires_niv = defaultdict(set)             # niveau (famille / ecu) -> paires
    ecartees, vues, par_quoi = 0, 0, defaultdict(int)
    for i, (pid, sw, ecu, off, nx, ny, axx, axy, ori, ratio) in enumerate(db.execute(
            "SELECT paire, logiciel, ecu, offset, nx, ny, axe_x, axe_y, ori, ratio FROM apprises")):
        if avance and i % 2000 == 0:
            avance(int(i * 100 / max(total, 1)))
        if pid in maison:
            continue
        try:
            ax, ay = json.loads(axx), json.loads(axy)
            o, r = np.array(json.loads(ori), float), np.array(json.loads(ratio), float)
        except Exception:  # noqa
            continue
        if r.ndim == 1:
            r, o = r.reshape(1, -1), o.reshape(1, -1)
        role, par = _role({"logiciel": sw, "offset": off, "nx": nx, "ny": ny, "ax": ax, "ay": ay, "ori": o},
                          par_adr, cle_role, idx)
        if role not in ROLES_STAGE:
            continue
        vues += 1
        if _suspect(role, r, o):
            ecartees += 1
            continue
        par_quoi[par] += 1
        ch = np.abs(r - 1) > 1e-4
        if not ch.any():
            continue
        gain = float((np.median(r[ch]) - 1) * 100)
        gmax = float((r[ch].max() - 1) * 100) if role != "limiteur_fumee" else float((r[ch].min() - 1) * 100)
        fam, e = _famille(ecu), (ecu or "").upper()
        for niveau in filter(None, ("*", fam and f"F:{fam}", e and f"E:{e}")):
            d = G[niveau][role]
            d["gains"].append(gain)
            d["gmax"].append(gmax)
            d["pr"].append(_profil(r, ch, 1))
            if r.shape[0] > 1:
                d["pc"].append(_profil(r, ch, 0))
            d["part"].append(float(ch.mean() * 100))
            d["douceur"].append(_douceur(r))
            paires_niv[niveau].add(pid)
        paires_roles[(pid, fam)][role] = gain
    # cohérence : pour chaque paire où le couple bouge, rapport des autres gains au gain de couple
    coh = defaultdict(lambda: defaultdict(list))
    for (pid, fam), d in paires_roles.items():
        ref = d.get("limiteur_couple") or d.get("demande_conducteur")
        if not ref or abs(ref) < 2:
            continue
        for role, g in d.items():
            if role not in ("limiteur_couple", "demande_conducteur"):
                for niveau in ("*", fam and f"F:{fam}"):
                    if niveau:
                        coh[niveau][role].append(g / ref)
    out = {"version": 1, "date": time.strftime("%Y-%m-%d %H:%M"), "cartes_vues": vues, "ecartees": ecartees,
           "roles_par": dict(par_quoi), "niveaux": {}}
    for niveau, roles in G.items():
        if len(paires_niv[niveau]) < MIN_PAIRES:
            continue
        bloc = {"paires": len(paires_niv[niveau]), "roles": {}, "coherence": {}}
        for role, d in roles.items():
            if len(d["gains"]) < MIN_PAIRES:
                continue
            bloc["roles"][role] = {"gain": _resume(d["gains"]), "gain_maxi_carte": _resume(d["gmax"]),
                                   "profil_regime": _profil_moyen(d["pr"]), "profil_charge": _profil_moyen(d["pc"]),
                                   "part_touchee": round(float(np.median(d["part"])), 1),
                                   "douceur": round(float(np.median(d["douceur"])), 2)}
        for role, v in coh.get(niveau, {}).items():
            if len(v) >= MIN_PAIRES:
                bloc["coherence"][role] = round(float(np.median(v)), 2)
        if bloc["roles"]:
            out["niveaux"][niveau] = bloc
    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    SORTIE.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    RAPPORT.write_text(rapport(out), encoding="utf-8")
    # partage : familles seulement (pas de calculateur précis ni de logiciel), statistiques pures
    commun = {**{k: out[k] for k in ("version", "date", "cartes_vues", "ecartees")},
              "niveaux": {k: v for k, v in out["niveaux"].items() if k == "*" or k.startswith("F:")}}
    try:
        COMMUN.parent.mkdir(parents=True, exist_ok=True)
        COMMUN.write_text(json.dumps(commun, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    nf = sum(1 for k in out["niveaux"] if k.startswith("F:"))
    ne = sum(1 for k in out["niveaux"] if k.startswith("E:"))
    log(f"Style des pros prêt en {time.time() - t0:.0f} s : {vues} cartes de stage analysées, {ecartees} écartées "
        f"(bâclées ou suppressions), {nf} familles et {ne} calculateurs précis")
    return out


NOMS = {"demande_conducteur": "Demande conducteur", "limiteur_couple": "Limiteur de couple",
        "couple_vers_quantite": "Couple → quantité", "limiteur_fumee": "Limiteur de fumée",
        "consigne_turbo": "Consigne turbo", "turbo_max": "Turbo maxi (SVBL)", "consigne_rail": "Pression rail",
        "duree_injection": "Durée d'injection", "avance": "Avance"}


def rapport(out):
    L = [f"# Style des mappeurs pros — appris sur la bibliothèque ({out['date']})", "",
         f"{out['cartes_vues']} cartes de stage analysées, {out['ecartees']} écartées (cartes vidées, valeurs "
         "aberrantes, suppressions). Gains en % sur les cellules modifiées : médiane = réglage sûr, "
         "75e centile = poussé, 90e = maxi constaté. Profil régime : gain par dixième de l'axe régime (bas → haut).", ""]
    def bloc(nom, b):
        L.append(f"## {nom} — {b['paires']} paires")
        L.append("| Carte | n | médiane | poussé (p75) | maxi (p90) | part touchée | profil régime bas→haut |")
        L.append("|---|---|---|---|---|---|---|")
        for role in ROLES_STAGE:
            if role in b["roles"]:
                d = b["roles"][role]
                g = d["gain"]
                pousse, maxi = (g["p25"], g["p10"]) if role == "limiteur_fumee" else (g["p75"], g["p90"])  # fumée : vers le bas
                pr = " ".join("·" if x is None else f"{x:+.0f}" for x in d["profil_regime"])
                L.append(f"| {NOMS[role]} | {g['n']} | {g['med']:+.1f} % | {pousse:+.1f} % | "
                         f"{maxi:+.1f} % | {d['part_touchee']:.0f} % | {pr} |")
        if b["coherence"]:
            L.append("")
            L.append("Cohérence (gain de la carte / gain de couple) : " + ", ".join(
                f"{NOMS.get(r, r)} × {v}" for r, v in sorted(b["coherence"].items())))
        L.append("")
    N = out["niveaux"]
    if "*" in N:
        bloc("Tous calculateurs", N["*"])
    for k in sorted(k for k in N if k.startswith("F:")):
        bloc(f"Famille {k[2:]}", N[k])
    for k in sorted(k for k in N if k.startswith("E:")):
        bloc(f"Calculateur {k[2:]}", N[k])
    return "\n".join(L) + "\n"


def charger():
    """Style local, sinon celui de la communauté."""
    for p in (SORTIE, COMMUN):
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return None


MIN_FIABLE = 50          # un calculateur précis n'est pris seul qu'avec assez de paires (sinon un seul préparateur)


def pour(ecu="", famille=""):
    """Le style le plus précis ET fiable pour ce calculateur : calculateur exact (≥ 50 paires), sinon famille,
    sinon tous calculateurs."""
    s = charger()
    if not s:
        return None, None
    N = s.get("niveaux", {})
    fam = famille or _famille(ecu)
    for k, mini in ((ecu and f"E:{ecu.upper()}", MIN_FIABLE), (fam and f"F:{fam}", MIN_PAIRES), ("*", MIN_PAIRES)):
        if k and k in N and N[k].get("paires", 0) >= mini:
            return N[k], k
    return None, None


BORNES = {"demande": (0, 35), "limiteur": (0, 45), "turbo": (0, 15), "turbo_max_pct": (0, 15), "rail": (0, 8),
          "duree": (0, 15), "fumee": (-15, 0)}
CLES = {"demande": "demande_conducteur", "limiteur": "limiteur_couple", "turbo": "consigne_turbo",
        "turbo_max_pct": "turbo_max", "rail": "consigne_rail", "duree": "duree_injection", "fumee": "limiteur_fumee"}


def recette(stage, ecu="", famille=""):
    """Recette « style pro » d'un stage : stage 1 = réglage sûr des pros (médiane), stage 2 = réglage poussé
    (75e centile), palier max n = du poussé vers le maxi constaté (90e centile) en 8 paliers. Gains bornés, et le
    geste (répartition selon le régime) des pros pour chaque carte. None si aucun style fiable n'existe."""
    st, niveau = pour(ecu, famille)
    if not st:
        return None
    s = str(stage).lower()
    R = {"source_style": niveau, "formes": {}}
    for cle, role in CLES.items():
        d = (st["roles"].get(role) or {}).get("gain")
        if not d:
            R[cle] = 0.0
            continue
        bas = role == "limiteur_fumee"                 # la fumée se règle vers le bas
        med, pou, mx = d["med"], d["p25" if bas else "p75"], d["p10" if bas else "p90"]
        if s == "1":
            v = med
        elif s == "2":
            v = pou
        elif s.startswith("max"):
            n = max(1, min(8, int(s[3:] or 1)))
            v = pou + (mx - pou) * n / 8
        else:
            return None
        lo, hi = BORNES[cle]
        R[cle] = round(float(min(max(v, lo), hi)), 1)
        pr = st["roles"][role].get("profil_regime") or []
        vals = [x for x in pr if x is not None]
        if cle != "fumee" and len(vals) >= 5 and np.mean(vals) > 0.5:
            moy = float(np.mean(vals))
            R["formes"][role] = [None if x is None else round(max(0.3, min(2.0, x / moy)), 3) for x in pr]
    return R

