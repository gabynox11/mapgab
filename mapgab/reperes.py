"""Cartes reconnues par leur allure, à partir des formes apprises par le poste source (communaute/formes/formes_reperes.json).

Chaque forme ne contient que des chiffres généraux : dimensions, début et fin des axes, mini, maxi, médiane et sens de variation.
Aucune adresse, aucun nom constructeur, aucune donnée de fichier. Le fichier contient aussi des formes de cartes SANS intérêt
(type vide) : une carte qui leur ressemble autant qu'à une carte utile n'est pas nommée. Dans le doute, rien n'est affirmé.

Essai en cachant à chaque fois le logiciel testé (49 logiciels Bosch diesel et essence) : voir savoir/tests/test_reperes.py."""
import json
import re
from pathlib import Path

import numpy as np

FICHIER = Path(__file__).resolve().parent.parent / "communaute" / "formes" / "formes_reperes.json"
POIDS = np.array([.5, 1.5, .3, 1.5, .7, 1.5, 1., 1.])
SEUIL, MARGE, IDENTIQUE = 1., 1.5, .02
BOSCH = re.compile(r"EDC1[567]|ME[DV]*\d|MEVD|MD1|MG1|Bosch|Inconnu|^$", re.I)
# type : (nom affiché, rôle du profil MapGab ou "")
NOMS = {"demande_conducteur": ("Demande conducteur", "demande_conducteur"), "limiteur_couple": ("Limiteur de couple", "limiteur_couple"),
        "couple_vers_quantite": ("Conversion couple → gazole", "couple_vers_quantite"),
        "limiteur_fumee": ("Limiteur de fumée (lambda)", "limiteur_fumee"), "turbo_max": ("Pression turbo maxi selon l'altitude", "turbo_max"),
        "consigne_turbo": ("Pression turbo demandée", "consigne_turbo"), "consigne_rail": ("Pression de rail demandée", "consigne_rail"),
        "duree_injection": ("Durée d'injection", "duree_injection"), "consigne_air_egr": ("Masse d'air demandée (EGR)", "consigne_air_egr"),
        "avance": ("Avance à l'injection", ""), "ailettes": ("Ailettes du turbo", ""),
        "consigne_turbo_2": ("Pression demandée au 2e turbo", ""), "turbo_max_2": ("Pression maxi du 2e turbo", ""),
        "avance_essence": ("Avance à l'allumage", ""), "couple_vers_charge": ("Conversion couple → charge", ""),
        "couple_optimal": ("Couple optimal selon la charge", ""), "charge_max": ("Charge maxi selon le régime", ""),
        "turbo_rapport_max": ("Rapport de pression turbo maxi", ""), "pedale_essence": ("Demande pédale", ""),
        "lambda_pleine_charge": ("Lambda à pleine charge", "")}
TYPES_ESSENCE = {"avance_essence", "couple_vers_charge", "couple_optimal", "charge_max", "turbo_rapport_max", "pedale_essence", "lambda_pleine_charge"}
JUMEAUX = {"consigne_turbo": "consigne_turbo_2", "turbo_max": "turbo_max_2"}      # biturbo : les deux étages se ressemblent
JUMEAUX.update({v: k for k, v in list(JUMEAUX.items())})
LOCAL = FICHIER.parents[2] / "bibliotheque" / "reperes_appris.json"
MARQUE = re.compile(r"repere-([01])$")             # champ « famille » des formes de ce module (1 : carte principale de son type)
SOURCES_MINI = 2                                   # autant d'utilisateurs différents d'accord avant qu'une forme serve à un stage
_CACHE = {}


def traits(f):
    """Forme d'une carte (forme.caracteristiques) en 8 nombres comparables."""
    l = [float(np.sign(f[k]) * np.log1p(abs(f[k]))) for k in ("x0", "x1", "y0", "y1", "vmin", "vmax", "vmed")]
    return l + [float(f.get("croit_y", f.get("decroit_x", 0)))]


def _tables(formes):
    """formes : lignes de 12 valeurs (type, principale, nx, ny, 8 traits) + éventuellement la provenance en 13e. Un trait absent (None)
    n'est pas comparé."""
    t = {}
    for d2 in (False, True):
        l = [x for x in formes if (x[3] > 1) == d2]
        if l:
            t[d2] = (np.array([[np.nan if v is None else v for v in x[4:12]] for x in l], float), np.log(np.array([x[2:4] for x in l], float)),
                     np.array([x[0] for x in l]), np.array([x[1] for x in l]), np.array([x[12] if len(x) > 12 else "" for x in l]))
    return t


def _ligne(p, provenance=""):
    """Forme partagée (champs du relais) -> ligne. Les bornes sont en valeurs brutes, sans médiane ni sens de variation."""
    m = MARQUE.match(str(p.get("famille", "")))
    if not m or not (p.get("role") == "" or p.get("role") in NOMS):
        return None
    try:
        n = [float(p[k]) for k in ("x0", "x1", "y0", "y1", "vmin", "vmax")]
        nx, ny = int(p["nx"]), int(p["ny"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (3 <= nx <= 64 and 1 <= ny <= 64 and all(np.isfinite(n)) and n[1] > n[0] and n[5] > n[4] and (ny == 1 or n[3] > n[2])):
        return None
    return [p["role"], int(m[1]), nx, ny, *[float(np.sign(v) * np.log1p(abs(v))) for v in n], None, None, provenance]


def charger():
    """Toutes les formes connues : celles du dépôt (fichier de la version signée), celles apprises sur ce poste, et celles des
    autres utilisateurs (chacune avec sa provenance)."""
    from . import consensus as CS, maj
    from .forme import COMMUN
    fichiers = [f for f in (FICHIER, LOCAL, *(sorted(COMMUN.glob("formes_*.json")) if COMMUN.exists() else [])) if f.exists()]
    cle = tuple(dict.fromkeys((str(f), f.stat().st_mtime) for f in fichiers))
    if _CACHE.get("m") == cle:
        return _CACHE["t"]
    l = []
    for f in dict.fromkeys(fichiers):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if f == FICHIER:
                if CS.sure(f) or maj.SOURCE.exists():
                    l += [x for x in d.get("formes", []) if isinstance(x, list) and len(x) == 12 and (x[0] == "" or x[0] in NOMS)]
                continue
            org = "" if f == LOCAL or CS.sure(f) and not CS.origine(f, d).startswith("o:") else CS.origine(f, d)
            l += [x for p in d.get("prototypes", []) if isinstance(p, dict) and (x := _ligne(p, org))]
        except Exception:  # noqa — fichier abîmé : on fait sans
            continue
    _CACHE.update(m=cle, t=_tables(l))
    return _CACHE["t"]


def reconnaitre(data, cartes, famille="", tables=None):
    """Formes vérifiées d'abord (dépôt et ce poste), puis ce qu'y ajoutent les autres utilisateurs : leur avis complète, il n'efface
    jamais une réponse vérifiée. Même résultat que _reconnaitre."""
    tables = charger() if tables is None else tables
    if not any((t[4] != "").any() for t in tables.values()):
        return _reconnaitre(data, cartes, famille, tables)
    sures = {k: tuple(x[t[4] == ""] for x in t) for k, t in tables.items() if (t[4] == "").any()}
    a, b = _reconnaitre(data, cartes, famille, sures, False), _reconnaitre(data, cartes, famille, tables, False)
    return _numeroter({**b, **{o: x for o, x in a.items() if x["identique"] or o not in b or b[o].get("a_confirmer") or not b[o]["identique"]}})


def _plausible(t, v, dims, table):
    """Deuxième avis sur une forme envoyée par un seul utilisateur : parmi les cartes UTILES vérifiées, la plus ressemblante est-elle
    du même type ?"""
    M, D, types, _, org = table
    k = (org == "") & (types != "")
    if not k.any():
        return False
    d = np.nansum(np.minimum(np.abs(M[k] - v) * POIDS, 2.), axis=1) + .6 * np.abs(D[k] - dims).sum(1)
    i = int(np.argmin(d))
    return bool(d[i] < 4 and types[k][i] == t)


def _reconnaitre(data, cartes, famille, tables, numeroter=True):
    """{offset: {type, nom, role, confiance, identique, principale}}. famille : texte du calculateur reconnu."""
    from .forme import caracteristiques
    if not tables:
        return {}
    bosch, out = bool(BOSCH.search(famille or "")), {}
    for c in cartes:
        if c.nx * max(c.ny, 1) < 6 or (c.ny > 1) not in tables:
            continue
        try:
            f = caracteristiques(c, data)
        except Exception:  # noqa
            continue
        if f["plat"]:
            continue
        M, dims, types, princ, org = tables[c.ny > 1]
        d = np.nansum(np.minimum(np.abs(M - np.array(traits(f))) * POIDS, 2.), axis=1) + .6 * np.abs(dims - np.log([c.nx, max(c.ny, 1)])).sum(1)
        i = int(np.argmin(d))
        t, d0 = str(types[i]), float(d[i])
        libre = lambda m: float(d[m].min()) if m.any() else 9.
        limite, jumeau = max(MARGE * d0, IDENTIQUE), JUMEAUX.get(t, t)
        d1 = libre((types != t) & (types != jumeau))
        if not t or d0 >= (SEUIL if bosch else IDENTIQUE) or d1 <= limite:
            continue
        if t == "demande_conducteur" and not (c.ny > 1 and f["y1"] >= 5500):      # un axe de la carte est toujours la pédale (0 à 100 %)
            continue
        if jumeau != t and libre(types == jumeau) <= limite:       # lequel des deux turbos ? on le dit, on ne devine pas
            x = min(t, jumeau, key=len)
            out[c.offset] = {"type": x + "_?", "nom": NOMS[x][0] + " (étage à confirmer)", "role": "", "confiance": .9,
                             "identique": d0 < IDENTIQUE, "principale": False}
            continue
        out[c.offset] = {"type": t, "nom": NOMS[t][0], "role": NOMS[t][1], "confiance": round(.97 - .07 * min(d0, 1.), 3),
                         "identique": d0 < IDENTIQUE, "principale": bool(princ[d < max(d0 + 1e-9, IDENTIQUE)].any())}
        out[c.offset].update(courbe=c.ny <= 1, **({"bornes": (f["x1"], f["y1"])} if t == "limiteur_fumee" and c.ny > 1 else {}))
        if t == "consigne_rail" and c.ny > 1 and f["x1"] <= 1600:          # bas régimes seulement : démarrage
            out[c.offset].update(demarrage=True, role="")
        pour = set(org[(types == t) & (d < max(d0, .3))].tolist())         # qui le dit ? « » : ce poste ou le dépôt vérifié
        if "" not in pour and len(pour) < SOURCES_MINI and not _plausible(t, np.array(traits(f)), np.log([c.nx, max(c.ny, 1)]), tables[c.ny > 1]):
            out[c.offset].update(role="", confiance=.9, a_confirmer=len(pour))
    return _numeroter(out) if numeroter else out


def _etages_turbo(out):
    """La pression turbo demandée en conduite normale est toujours la dernière de son groupe, juste avant la carte de pression maxi
    (vérifié sur 8 logiciels BMW EDC16 sur 8) ; celles d'avant servent à la régénération. Un deuxième groupe, plus loin, est celui du
    2e turbo. Cette place tranche quand l'allure ne suffit pas."""
    base = lambda x: x["type"].replace("_?", "")
    dem = sorted(o for o, x in out.items() if base(x) in ("consigne_turbo", "consigne_turbo_2"))
    maxi = sorted(o for o, x in out.items() if base(x) in ("turbo_max", "turbo_max_2"))
    groupes = [(max(a), m) for m in maxi if (a := [o for o in dem if 0 < m - o <= 0x300])]
    if not groupes:
        return out
    def pose(o, t, nom="", place=False):
        out[o] = {**out[o], "type": t, "nom": nom or NOMS[t][0], "role": NOMS[t][1] if place else "", "principale": place, "place": place}
        out[o].pop("a_confirmer", None)
    o1, m1 = groupes[0]
    if dem[0] < o1 - 0x900:                                  # le premier groupe n'a pas sa carte maxi : celui-ci est le 2e turbo
        pose(o1, "consigne_turbo_2", place=True)
        pose(m1, "turbo_max_2", place=True)
        return out
    for o in dem:
        if o1 - 0x900 <= o < o1:
            pose(o, "consigne_turbo", "Pression turbo demandée, variante (régénération…)")
    pose(o1, "consigne_turbo", place=True)
    pose(m1, "turbo_max", place=True)
    for o2, m2 in groupes[1:2]:
        pose(o2, "consigne_turbo_2", place=True)
        pose(m2, "turbo_max_2", place=True)
    return out


def _rail_normal(out):
    """Rail : la petite carte (bas régimes seulement) sert au démarrage du moteur, et la grande qui la suit est celle de la conduite
    normale ; celles d'avant servent à la régénération. Vérifié sur les BMW EDC16 appris."""
    rail = sorted(o for o, x in out.items() if x["type"] == "consigne_rail")
    strt = [o for o in rail if out[o].get("demarrage")]
    for o in strt:
        out[o] = {**out[o], "nom": "Pression de rail au démarrage du moteur", "role": "", "principale": False, "place": True}
    o1 = next((o for o in rail if strt and 0 < o - strt[0] <= 0x400 and o not in strt), None)
    if o1 is None:
        return out
    for o in rail:
        if o not in strt:
            n = o == o1
            out[o] = {**out[o], "nom": "Pression de rail demandée" + ("" if n else ", variante (régénération…)"), "role": "consigne_rail" if n else "",
                      "principale": n, "place": True}
            out[o].pop("a_confirmer", None)
    return out


def _couple_et_fumee(out):
    """Limiteur de couple : dans un groupe de courbes qui se touchent, la dernière est la principale (les autres : secours et diagnostic).
    Fumée : la principale est la dernière avant la conversion couple -> gazole ; ses soeurs (rapports courts, 2e réglage) ont le même
    axe d'air, les cartes de régénération et par défaut en ont un autre. Vérifié sur les BMW EDC16 appris."""
    def pose(o, nom, role, principale=False):
        out[o] = {**out[o], "nom": nom, "role": role, "principale": principale, "place": True}
        out[o].pop("a_confirmer", None)
    lim = sorted(o for o, x in out.items() if x["type"] == "limiteur_couple" and x.get("courbe"))
    groupe = lim[:1]
    for o in lim[1:]:
        if o - groupe[-1] <= 0x70:
            groupe.append(o)
        elif len(groupe) >= 2:
            break
        else:
            groupe = [o]
    if len(groupe) >= 2:
        for o in lim:
            n = o == groupe[-1]
            pose(o, "Limiteur de couple" + ("" if n else ", variante (secours…)"), "limiteur_couple" if n else "", n)
    q = sorted(o for o, x in out.items() if x["type"] == "couple_vers_quantite")
    fum = sorted(o for o, x in out.items() if x["type"] == "limiteur_fumee" and x.get("bornes"))
    avant = [o for o in fum if q and 0 < q[0] - o <= 0x1000]
    if len(fum) >= 3 and avant:
        ref = out[avant[-1]]["bornes"]
        for o in fum:
            b = out[o]["bornes"]
            n = q[0] - 0x3000 <= o < q[0] and abs(b[0] - ref[0]) <= .02 * ref[0] and abs(b[1] - ref[1]) <= .02 * ref[1]
            pose(o, "Limiteur de fumée (lambda)" + ("" if n else ", variante (régénération, défaut…)"), "limiteur_fumee" if n else "", o == avant[-1])
    # conversion couple -> gazole : dans le premier groupe, la dernière est celle de la conduite normale ; plus loin, la régénération
    tete = q[:1]
    for o in q[1:]:
        if o - tete[-1] > 0x270:
            break
        tete.append(o)
    if len(tete) >= 2 and fum and avant:
        for o in q:
            n = o == tete[-1]
            pose(o, "Conversion couple → gazole" + ("" if n else ", variante (secours, régénération…)"), "couple_vers_quantite" if n else "", n)
    return out


def _numeroter(out):
    _etages_turbo(out)
    _rail_normal(out)
    _couple_et_fumee(out)
    for t in {x["type"] for x in out.values()}:              # numérotées dans l'ordre du fichier
        offs = sorted(o for o, x in out.items() if x["type"] == t)
        principale = any(out[o]["principale"] for o in offs)
        # logiciel connu, mais seulement des cartes annexes de ce type (régénération, secours…) : nommées, sans rôle
        annexes = not principale and all(out[o]["identique"] for o in offs)
        for k, o in enumerate(offs, 1):
            if len(offs) > 1 and not out[o].get("place"):
                out[o]["nom"] += f" {k}"
            if out[o].get("a_confirmer"):
                out[o]["nom"] += " (vue par un autre utilisateur, à confirmer)"
            if annexes:
                out[o]["role"] = ""
        if not principale:
            out[max(offs, key=lambda x: out[x]["confiance"])]["principale"] = True
    return out


ESSENCE = re.compile(r"\bME[DV]*\d|MEVD|\bMS[DVS]\d|\bMS4\d|\bM[1-7]\.\d|SIMOS ?\d", re.I)


def essence(texte):
    """Calculateur essence reconnu : les règles générales de MapGab, écrites pour le diesel, n'y valent rien."""
    return bool(ESSENCE.search(texte or "")) and not re.search("EDC|PCR", texte or "")


# ---------------- apprentissage : une définition (Damos, A2L…) devient des formes anonymes ----------------
# nom constructeur -> type. Sert seulement à lire la définition de l'utilisateur, sur son poste : ce nom n'est jamais gardé.
LECTURE = [(t, re.compile(m)) for t, m in (
    ("consigne_turbo_2", r"PCR_pBDes(Bas|LP)(?!MaxAP)\w*_MAP$"), ("turbo_max_2", r"PCR_pBDesMaxAP\w*_MAP$"),
    ("demande_conducteur", r"AccPed_trqEng(High|Low|Rev|\d)*_MAP$"), ("limiteur_couple", r"EngPrt_trqLim(DA|\d)?_(CUR|MAP)$"),
    ("couple_vers_quantite", r"(FMTC|CnvSet|PhyMod)_trq2q(Bas|Rgn)\w*_MAP$"),
    ("limiteur_fumee", r"(FlMng_rLmbdSmk\w*_MAP|SmkLim_rLamSmk\d?\w*_G?MAP)$"), ("turbo_max", r"PCR_pDesMaxAP_MAP$"),
    ("consigne_turbo", r"PCR_pDesBas(?!EGR)(?!\w*Ofs)\w*_MAP$"), ("consigne_rail", r"Rail_pSetPoint(Base\w*|Rgn\d?)_MAP$"),
    ("duree_injection", r"InjVCD_tiET_MAP$"), ("consigne_air_egr", r"AirCtl_mDesBas\w*_MAP$"),
    ("avance", r"InjCrv_phiMI1(Bas\d|Rgn\d?)\w*_MAP$"), ("ailettes", r"PCR_r(BP)?CtlBas(?!\w*Cor)\w*_MAP$"),
    ("avance_essence", r"KFZW(OP)?\d?(_\w+)?$"), ("couple_vers_charge", r"KFMIRLS?(_\w+)?$"), ("couple_optimal", r"KFMIOPS?(_\w+)?$"),
    ("charge_max", r"(LDRXN|KFLDRXN)(_\w+)?$"), ("turbo_rapport_max", r"KFLDHBN(_\w+)?$"), ("pedale_essence", r"KFPED\w*$"),
    ("lambda_pleine_charge", r"LAMFA\w*$"))]
PRINCIPALES = re.compile(r"(AccPed_trqEng(High|Low|\d)_MAP|EngPrt_trqLim_(CUR|MAP)|(FMTC|CnvSet|PhyMod)_trq2qBas_MAP|FlMng_rLmbdSmk_MAP|PCR_pDesBas_MAP"
                         r"|PCR_pDesMaxAP_MAP|Rail_pSetPointBase_MAP|InjVCD_tiET_MAP|AirCtl_mDesBas_MAP|PCR_rCtlBas_MAP|InjCrv_phiMI1Bas1_MAP"
                         r"|KFMIRL|KFMIOP|LDRXN|KFLDHBN|KFZW)$")
PROCHE, MAXI = 2.2, 2500


def type_du_nom(nom):
    nom = str(nom or "").strip()
    t = next((t for t, m in LECTURE if m.match(nom)), "")
    return t or next((t for t, (n, _) in NOMS.items() if n == re.sub(r" \d+$", "", nom)), "")


def apprendre(data, cartes, defs):
    """Formes anonymes des cartes que MapGab trouve seul dans le fichier ET que la définition nomme, plus celles, sans intérêt, qui
    leur ressemblent. Gardées dans bibliotheque/reperes_appris.json, puis partagées. Renvoie le nombre de formes nouvelles."""
    from .forme import caracteristiques
    noms = {d.data_offset: d for d in defs if max(d.nx, d.ny) >= 4}
    vues, justes = [], 0
    for c in cartes:
        d = noms.get(c.data_offset)
        ok = d is not None and {d.nx, max(d.ny, 1)} == {c.nx, max(c.ny, 1)}
        justes += ok
        if c.nx * max(c.ny, 1) < 6:
            continue
        try:
            f = caracteristiques(c, data)
        except Exception:  # noqa
            continue
        if not f["plat"]:
            vues.append((c, f, traits(f), type_du_nom(d.nom) if ok else "", d.nom if ok else ""))
    if justes < 20 or sum(bool(v[3]) for v in vues) < 3:          # définition d'un autre logiciel, ou sans carte connue
        return 0
    avec = {type_du_nom(d.nom) for d in defs if PRINCIPALES.match(str(d.nom))}
    connues, lignes = charger(), []
    for c, f, t, typ, nom in vues:
        if (c.ny > 1) in connues:                                  # la même forme, du même type, est déjà partagée
            M, D, types, _, org = connues[c.ny > 1]
            k = (types == typ) & (org == "") & (np.abs(D - np.log([c.nx, max(c.ny, 1)])).sum(1) < 1e-6)
            if k.any() and float(np.nansum(np.minimum(np.abs(M[k] - t) * POIDS, 2.), axis=1).min()) < IDENTIQUE:
                continue
        if not typ:
            proches = [v for v in vues if v[3] and (v[0].ny > 1) == (c.ny > 1)]
            if not proches or min(float((np.minimum(np.abs(np.array(v[2]) - t) * POIDS, 2.)).sum()) for v in proches) > PROCHE:
                continue
        lignes.append({**{k: int(f[k]) for k in ("nx", "ny")}, "ax": f["ax"], "ay": f["ay"], **{k: round(f[k], 2) for k in ("x0", "x1", "y0", "y1", "vmin", "vmax")},
                       "role": typ, "famille": f"repere-{int(bool(PRINCIPALES.match(nom)) or bool(typ) and typ not in avec)}"})
    if not any(x["role"] for x in lignes):
        return 0
    try:
        base = json.loads(LOCAL.read_text(encoding="utf-8"))["prototypes"]
    except (OSError, ValueError, KeyError):
        base = []
    cles = {json.dumps(x, sort_keys=True) for x in base}
    neuves = [x for x in {json.dumps(x, sort_keys=True): x for x in lignes}.values() if json.dumps(x, sort_keys=True) not in cles]
    if neuves and len(base) + len(neuves) <= MAXI:
        LOCAL.parent.mkdir(parents=True, exist_ok=True)
        tmp = LOCAL.with_suffix(".tmp")
        tmp.write_text(json.dumps({"format": "mapgab-formes/1", "prototypes": base + neuves}, ensure_ascii=False, indent=0), encoding="utf-8")
        tmp.replace(LOCAL)
        return len(neuves)
    return 0


def a_partager():
    """Formes de ce poste, dans le format du partage."""
    try:
        return json.loads(LOCAL.read_text(encoding="utf-8"))["prototypes"][:MAXI]
    except (OSError, ValueError, KeyError):
        return []
