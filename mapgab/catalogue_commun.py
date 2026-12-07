"""Catalogue partagé de la communauté : pour chaque logiciel de calculateur, les cartes identifiées (adresse, rôle,
dimensions, plages) avec leurs EMPREINTES, rangé par marque › modèle › moteur › calculateur.

Empreintes (non réversibles, aucun octet du fichier n'est publié) :
  - empreinte_axes    : SHA-1 tronqué des dimensions et des valeurs d'axes de la carte. Deux cartes aux axes identiques
                        ont la même empreinte, même à une autre adresse : retrouve la carte dans une autre version du
                        logiciel, ou sur un autre véhicule de la même famille.
  - empreinte_octets  : SHA-1 tronqué du contenu de la carte (valeurs lues dans les octets du fichier d'origine).
                        Même empreinte = même calibration d'origine.

Ce qui est publié : numéro de logiciel, famille de calculateur, véhicule (marque, modèle, moteur, puissance),
adresse, rôle (nom générique MapGab), dimensions, plages d'axes et de valeurs, empreintes.
Jamais publié : un fichier calculateur, un octet de carte, une adresse ou un nom venus d'un DAMOS, d'un A2L, d'un
fichier de définition ou d'un map pack, un nom de carte d'un logiciel commercial, un numéro de châssis, un nom.

Sources acceptées : log réel (adresse prouvée par une mesure), WinOLS (structure trouvée par sa recherche
automatique), ECM Titanium seulement quand WinOLS a trouvé la même carte de son côté (rôle générique uniquement).

Utilisation (tous les postes, sans WinOLS ni ECM) : à l'ouverture d'un fichier, chaque carte détectée par MapGab
est comparée au catalogue : même logiciel et même adresse, ou même empreinte d'axes dans la même famille."""
import hashlib
import json
import re
import time
import zlib
from collections import defaultdict
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "communaute" / "catalogue"
FORMAT = "mapgab-catalogue/1"
SOURCES_SURES = ("log", "log (identification)", "winols")
SOURCES_INTERDITES = ("definition", "profil", "a2l", "dam", "damos", "xdf", "kp", "csv", "mappack", "universel")


def empreinte_axes(nx, ny, axe_x, axe_y):
    """Identique à reconnaissance.cle_axes : même calcul des deux côtés."""
    return hashlib.sha1(json.dumps([nx, ny, list(axe_x), list(axe_y)]).encode()).hexdigest()[:16]


def empreinte_octets(valeurs):
    v = [round(float(x), 3) for x in valeurs]
    return hashlib.sha1(json.dumps(v).encode()).hexdigest()[:16]


def _slug(t):
    t = re.sub(r"[^\w.-]+", "_", str(t or "").strip()).strip("_")
    return t[:40] or "inconnu"


# =====================================================================================================================
# Export (poste source)
# =====================================================================================================================
def construire(db, vehicules=None, log=print):
    """{logiciel: fiche} depuis la base de reconnaissance (table etiquettes), avec les seules sources sûres."""
    from . import forme as FO
    from .reconnaissance import role_depuis_nom, famille_courte, famille
    vehicules = vehicules or {}
    try:
        confirmees = set()
        for sw_, a, k in db.execute("SELECT logiciel, adresse, carte FROM winols_vu WHERE etat='commune'"):
            confirmees.add((sw_, a))
            if k is not None:
                confirmees.add((sw_, k))     # carte MapGab correspondante (l'adresse WinOLS peut différer)
    except Exception:  # noqa
        confirmees = set()
    fiches = {}
    n = 0
    for sw, ecu, fam, nom, role, src, off, nx, ny, ax, ay, donnees, cle in db.execute(
            "SELECT logiciel, ecu, famille, nom, role, source, offset, nx, ny, axe_x, axe_y, donnees, cle_axes "
            "FROM etiquettes"):
        if not sw or not re.fullmatch(r"[0-9A-Z]{6,14}", str(sw)):
            continue
        s = (src or "").lower()
        if any(s.startswith(x) for x in SOURCES_INTERDITES):
            continue
        if s == "ecm":
            if (sw, off) not in confirmees:
                continue                       # adresse vue seulement par ECM : pas publiée
        elif s not in SOURCES_SURES:
            continue
        role = role or role_depuis_nom(nom) or ""
        if role and role not in FO.NOMS:
            role = ""
        try:
            x = json.loads(ax)
            y = json.loads(ay)
            v = json.loads(zlib.decompress(donnees))
        except Exception:  # noqa
            continue
        flat = [float(a) for a in (sum(v, []) if v and isinstance(v[0], list) else v)]
        if not flat or (ny == 1 and nx < 6):
            continue
        f = fiches.setdefault(sw, {"format": FORMAT, "logiciel": sw,
                                   "famille": famille_courte(fam or famille(ecu or "")) or (fam or ""),
                                   "vehicule": {k: vehicules.get(sw, {}).get(k) for k in
                                                ("marque", "modele", "moteur", "puissance")
                                                if vehicules.get(sw, {}).get(k)},
                                   "cartes": []})
        f["cartes"].append({
            "adresse": hex(int(off)), "role": role, "nom": FO.NOMS.get(role, f"Carte {nx}×{ny}"),
            "nx": int(nx), "ny": int(ny),
            "axe_x": [round(float(x[0]), 2), round(float(x[-1]), 2)] if x else [],
            "axe_y": [round(float(y[0]), 2), round(float(y[-1]), 2)] if ny > 1 and y else [],
            "valeurs": [round(min(flat), 3), round(max(flat), 3)],
            "empreinte_axes": cle or empreinte_axes(nx, ny, x, y),   # même calcul que la reconnaissance
            "empreinte_octets": empreinte_octets(flat),
            "source": "log" if s.startswith("log") else ("winols+ecm" if s == "ecm" else "winols")})
        n += 1
    for f in fiches.values():
        f["cartes"].sort(key=lambda c: int(c["adresse"], 16))
        f["date"] = time.strftime("%Y-%m-%d")
    log(f"Catalogue : {n} carte(s) sur {len(fiches)} logiciel(s), sources sûres uniquement")
    return fiches


def ecrire(fiches, controler=None, log=print):
    """communaute/catalogue/<famille>/<logiciel>.json + index.json (marque › modèle › moteur › calculateur)."""
    DOSSIER.mkdir(parents=True, exist_ok=True)
    index = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    ecrits = 0
    for sw, f in sorted(fiches.items()):
        texte = json.dumps(f, ensure_ascii=False, separators=(",", ":"))
        rel = f"communaute/catalogue/{_slug(f['famille'])}/{_slug(sw)}.json"
        if controler:
            pb = controler(rel, texte)
            if pb:
                log(f"Catalogue : {sw} NON publié (contrôle de confidentialité : {pb[0]})")
                continue
        p = RACINE / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(texte, encoding="utf-8")
        ve = f.get("vehicule") or {}
        index[ve.get("marque") or "Marque inconnue"][ve.get("modele") or "Modèle inconnu"][
            ve.get("moteur") or "Moteur inconnu"].append(
            {"logiciel": sw, "calculateur": f["famille"], "puissance": ve.get("puissance"),
             "cartes": len(f["cartes"]), "roles": sorted({c["role"] for c in f["cartes"] if c["role"]}),
             "fichier": rel.split("communaute/catalogue/", 1)[1]})
        ecrits += 1
    idx = {"format": "mapgab-catalogue-index/1", "date": time.strftime("%Y-%m-%d"),
           "marques": {m: {mo: dict(mots) for mo, mots in sorted(mods.items())} for m, mods in sorted(index.items())}}
    texte = json.dumps(idx, ensure_ascii=False, indent=1)
    if not controler or not controler("communaute/catalogue/index.json", texte):
        (DOSSIER / "index.json").write_text(texte, encoding="utf-8")
    log(f"Catalogue rangé : {ecrits} logiciel(s) publiés (marque › modèle › moteur › calculateur)")
    return ecrits


# =====================================================================================================================
# Utilisation (tous les postes)
# =====================================================================================================================
_CACHE = {"t": 0, "par_sw": {}, "par_emp": {}}


def _charger():
    if time.time() - _CACHE["t"] < 600 and _CACHE["par_sw"]:
        return _CACHE
    par_sw, par_emp = {}, defaultdict(list)
    for p in DOSSIER.glob("*/*.json") if DOSSIER.exists() else []:
        try:
            f = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if f.get("format") != FORMAT:
            continue
        par_sw[str(f.get("logiciel"))] = f
        for c in f.get("cartes", []):
            if c.get("role"):
                par_emp[c["empreinte_axes"]].append((f.get("famille", ""), f.get("logiciel"), c))
    _CACHE.update(t=time.time(), par_sw=par_sw, par_emp=par_emp)
    return _CACHE


def reconnaitre(data, cartes, logiciel, famille_txt=""):
    """{offset: {nom, role, confiance, source, exemple}} pour les cartes trouvées dans le catalogue partagé."""
    from .reconnaissance import cle_axes, famille_courte, famille
    cat = _charger()
    fam = famille_courte(famille(famille_txt or "")) or ""
    out = {}
    fiche = cat["par_sw"].get(str(logiciel)) if logiciel else None
    adr = {int(c["adresse"], 16): c for c in (fiche or {}).get("cartes", [])}
    for k in cartes:
        if getattr(k, "ny", 1) == 1 and getattr(k, "nx", 0) < 6:
            continue
        c = adr.get(k.offset)
        if c and c.get("role") and c["nx"] == k.nx and c["ny"] == k.ny:
            out[k.offset] = {"nom": c["nom"], "role": c["role"], "confiance": 0.97,
                             "source": f"communauté (même logiciel, {c['source']})", "exemple": logiciel}
            continue
        cands = [x for x in cat["par_emp"].get(cle_axes(k), []) if not fam or not x[0] or x[0][:5] == fam[:5]]
        if not cands:
            continue
        roles = {x[2]["role"] for x in cands}
        if len(roles) != 1:
            continue                               # empreinte partagée par des cartes de rôles différents : ambigu
        try:
            emp_v = empreinte_octets(k.lire(data).astype(float).ravel().tolist())
        except Exception:  # noqa
            emp_v = ""
        meme = any(x[2].get("empreinte_octets") == emp_v for x in cands)
        c = cands[0][2]
        out[k.offset] = {"nom": c["nom"], "role": c["role"], "confiance": 0.95 if meme else 0.88,
                         "source": "communauté (" + ("même carte" if meme else "mêmes axes") + f", {len(cands)} logiciel(s))",
                         "exemple": cands[0][1]}
    return out


def index():
    try:
        return json.loads((DOSSIER / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"marques": {}}


def chercher(texte):
    """Logiciels du catalogue dont la marque, le modèle, le moteur ou le calculateur contiennent le texte."""
    t = texte.lower().strip()
    out = []
    for m, mods in index().get("marques", {}).items():
        for mo, mots in mods.items():
            for mt, lst in mots.items():
                for e in lst:
                    if t in " ".join([m, mo, mt, e.get("calculateur", ""), e.get("logiciel", "")]).lower():
                        out.append({"marque": m, "modele": mo, "moteur": mt, **e})
    return out[:50]
