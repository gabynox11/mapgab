"""
mapgab_base.py — Base de connaissances universelle de MapGab (SQLite).

* Stocke les définitions de cartes de TOUTES les sources importées
  (XDF, RomRaider, EcuFlash, A2L…) dans un seul fichier donnees/mapgab_savoir.db.
* Donne à chaque carte un rôle en français (glossaire + mots-clés multilingues).
* Retrouve la ou les définitions qui correspondent à un .bin inconnu :
    1. identifiant interne exact (RomRaider/EcuFlash : adresse + chaîne)
    2. sinon plausibilité structurelle (axes croissants aux adresses prévues)
* Lit les valeurs physiques d'une carte (équation de la définition).

Python 3.10+, bibliothèque standard. Ne modifie jamais un .bin.

Ligne de commande :
    python mapgab_base.py importer <fichier_ou_dossier> [...]   ajoute des définitions
    python mapgab_base.py chercher <fichier.bin>                trouve les définitions adaptées
    python mapgab_base.py stats                                 contenu de la base
"""
from __future__ import annotations

import ast
import json
import math
import re
import os
import sqlite3
import struct
import sys
from pathlib import Path

import mapgab_import as imp

DOSSIER = Path(__file__).resolve().parent / "donnees"
# téléphone : dans « bibliotheque », que les nouvelles versions de l'appli ne remplacent jamais
BASE = (DOSSIER.parent.parent / "bibliotheque" / "savoir" if os.environ.get("MAPGAB_MOBILE") and (DOSSIER.parent.parent / ".version_mobile").exists() else DOSSIER) / "mapgab_savoir.db"


def _preparer_base() -> None:
    """Au premier lancement, décompresse mapgab_savoir.db.gz si la base n'existe pas encore."""
    gz = BASE.with_name(BASE.name + ".gz")
    if not BASE.exists() and gz.exists():
        import gzip
        import shutil
        tmp = BASE.with_name(BASE.name + ".tmp")
        with gzip.open(gz, "rb") as src, open(tmp, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 20)
        tmp.replace(BASE)


_preparer_base()

# ---------------------------------------------------------------------------
# Rôle en français
# ---------------------------------------------------------------------------

ROLES_FR = {
    "injection_carburant": "Injection / carburant",
    "richesse_lambda": "Richesse / lambda",
    "avance_allumage": "Avance à l'allumage",
    "cliquetis": "Cliquetis",
    "turbo_suralimentation": "Turbo / suralimentation",
    "couple": "Couple",
    "charge_air": "Charge / air (débitmètre, MAP)",
    "papillon_pedale": "Papillon / pédale",
    "limiteur_regime": "Limiteur de régime",
    "limiteur_vitesse": "Limiteur de vitesse",
    "ralenti": "Ralenti",
    "demarrage": "Démarrage / préchauffage",
    "temperatures": "Températures / corrections",
    "egr": "EGR",
    "fap_adblue": "FAP / AdBlue / dépollution",
    "distribution_vvt": "Distribution variable",
    "boite_vitesses": "Boîte de vitesses",
    "diagnostic_dtc": "Diagnostic / codes défaut",
    "capteurs": "Étalonnage capteurs",
    "echappement_son": "Échappement / son (pops & bangs)",
    "immobiliseur": "Antidémarrage",
    "divers": "Divers",
}

# Mots-clés (anglais, allemand, abréviations Bosch, français) → rôle.
# L'ordre compte : la première règle qui correspond l'emporte.
_MOTS = [
    ("immobiliseur", r"\bimmo|\bwfs\b|antidémarr|\bewm\b"),
    ("diagnostic_dtc", r"\bdtc\b|\bcel\b|\bmil\b|\bobd|fault|diagnos|malfunction|\bdfc\b|\bdfes|\bfehler|\bp[0-3]\d{3}\b|readiness|monitor|supmask|\bcid\d|\bdiag"),
    ("fap_adblue", r"\bdpf|\bfap\b|particul|regen|\bscr\b|adblue|urea|\bnox|\bkat|catalyst|\bcat\b|kathos|\bpm\b sensor|dpfrgn"),
    ("egr", r"\begr|\bagr\b|recircul|\bairctl"),
    ("echappement_son", r"burble|crackle|\bpops?\b|exhaust flap|klappe|sound|overrun|\bsot\b"),
    ("cliquetis", r"knock|\biam\b|klopf|\bkr\b|detonat|cliquet|\bkr ?\w*"),
    ("limiteur_vitesse", r"speed limit|\bvmax|v max|top speed|vehicle speed limit|vsscd|vitesse max"),
    ("limiteur_regime", r"rev limit|rpm limit|\bnmax|fuel cut.*rpm|rev cut|engprt nmax|régime max|rupteur|launch|limp|stalling"),
    ("boite_vitesses", r"\bgear|shift|transmission|\btcu|clutch|torque converter|\bclth|getriebe|\bdsg\b|\bboîte|\bsmg\b|\btcc\b|\bga\b"),
    ("distribution_vvt", r"\bcam\b|camshaft|\bvvt|vanos|\bavcs|vtec|valvetronic|nockenwelle|\bkfnw|\bnw\b|\bvvl"),
    ("demarrage", r"crank|\bstart|cranking|glow|glwctl|\bglüh|préchauff|démarr"),
    ("ralenti", r"\bidle|leerlauf|\bralenti|\bll\b"),
    ("turbo_suralimentation", r"boost|wastegate|\bwgdc|turbo|\bldr|\blde|\bpcr\b|charge pressure|ladedruck|\bn75|\bvnt\b|\bvgt\b|compressor|suralim|kfldr|kfldimx|kfldhbn|ldpbn|\bwg\b|antilag|\bpld\b|\bverdichter"),
    ("avance_allumage", r"ignition|spark|timing(?!.*inject)|\bkfzw|zünd|\bzw|advance(?!.*inject)|allumage|brenngrenze"),
    ("richesse_lambda", r"lambda|\bafr\b|air.?fuel|open loop|closed loop|\blamfa|kflbts|stoich|richesse|enrich|\bo2\b|oxygen|\blam\b|\blsu"),
    ("injection_carburant", r"fuel|inject|injector|\biq\b|\bkrkte|\btvub|kraftstoff|einspritz|\brail\b|mg/st|mm3|\bsoi\b|start of injection|pulse width|\bfmtc|injcrv|\bpilot|\blpfp|\bhpfp|\bpump|\bti\b|\bkrst|\bhdp|carbur"),
    ("papillon_pedale", r"throttle|pedal|accel|fahrpedal|\bkfped|\bdk\b|accped|papillon|driver.?s? wish|volonté|\bwdk|\bedk|drossel|\bpwg"),
    ("couple", r"torque|\bnm\b|\bmd\b|kfmiop|drehmoment|\btrq|couple|\bmxmom|mdmax|\bmdk|\bmd\w*|moment"),
    ("charge_air", r"\bload|airmass|air mass|\bmaf\b|\bmap\b|g/rev|mass air|luftmasse|mlhfm|kfmirl|kfkhfm|\brl\b|airflow|manifold|débitm|\bhfm|volumetric|\bve\b|\bfupsrf|\bps soll|\bsaugrohr"),
    ("temperatures", r"coolant|\bect\b|\biat\b|temperatur|\btemp\b|°c|kftarx|\bfan\b|lüfter|radiator|\begt\b|abgastemp|\btabg|\btmot|\btans\b"),
    ("capteurs", r"sensor|scaling|calibration of|volt|\bmv\b|linearis|capteur|\bp umg|ambient|pressure sensor|normierung"),
]
_MOTS_C = [(r, re.compile(p, re.I)) for r, p in _MOTS]
_LIMITE = re.compile(r"limit|max|\bcut\b|begrenz|protect|cap\b|clamp|limiteur", re.I)

_glossaire = None


def _gloss() -> dict:
    global _glossaire
    if _glossaire is None:
        _glossaire = json.loads((DOSSIER / "glossaire_symboles.json").read_text(encoding="utf-8"))["symboles"]
    return _glossaire


def role(nom: str, symbole: str = "", categorie: str = "", unite: str = "") -> tuple[str, bool, str]:
    """→ (code_role, est_limiteur, explication_fr)"""
    g = _gloss()
    for s in (symbole, nom):
        if s and s in g:
            e = g[s]
            return e["role"], bool(e.get("limiteur")), e["fr"]
        if s:
            for k, e in g.items():
                if k.endswith("_") and s.startswith(k):
                    return e["role"], bool(e.get("limiteur")), e["fr"]
    nom_n = (nom or "").replace("_", " ")
    symb_n = (symbole or "").replace("_", " ")
    texte = " ".join(x for x in (nom_n, symb_n, (categorie or "").replace("_", " "), unite) if x)
    lim = bool(_LIMITE.search(texte))
    for r, rx in _MOTS_C:
        if rx.search(nom_n) or rx.search(symb_n):
            return r, lim, ""
    for r, rx in _MOTS_C:
        if rx.search(texte):
            return r, lim, ""
    return "divers", lim, ""


# ---------------------------------------------------------------------------
# Schéma SQLite
# ---------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS calibrations(
  id INTEGER PRIMARY KEY, source TEXT, fichier TEXT, marque TEXT, modele TEXT, moteur TEXT,
  calculateur TEXT, rom_id TEXT, id_adresse INTEGER, id_chaine TEXT, taille_fichier INTEGER,
  checksums TEXT, nb_cartes INTEGER, decalage_adresse INTEGER DEFAULT 0, UNIQUE(source, fichier, rom_id));
CREATE TABLE IF NOT EXISTS cartes(
  calib INTEGER REFERENCES calibrations(id), nom TEXT, symbole TEXT, role TEXT, limiteur INTEGER,
  type TEXT, adresse INTEGER, nx INTEGER, ny INTEGER, bits INTEGER, signe INTEGER, flottant INTEGER,
  boutisme TEXT, equation TEXT, unite TEXT, categorie TEXT, description TEXT,
  ordre_colonnes INTEGER, axe_x TEXT, axe_y TEXT);
CREATE INDEX IF NOT EXISTS i_cartes_calib ON cartes(calib);
CREATE INDEX IF NOT EXISTS i_cartes_role ON cartes(role);
CREATE INDEX IF NOT EXISTS i_cartes_symb ON cartes(symbole);
CREATE INDEX IF NOT EXISTS i_calib_id ON calibrations(id_chaine);
CREATE INDEX IF NOT EXISTS i_calib_taille ON calibrations(taille_fichier);
CREATE TABLE IF NOT EXISTS apprentissage(
  empreinte TEXT, fichier TEXT, calib INTEGER, score REAL, date TEXT DEFAULT CURRENT_TIMESTAMP);
"""


def connexion(chemin: Path = BASE) -> sqlite3.Connection:
    Path(chemin).parent.mkdir(parents=True, exist_ok=True)
    cx = sqlite3.connect(chemin)
    cx.executescript(_SCHEMA)
    return cx


def ajouter(cx: sqlite3.Connection, cal: imp.Calibration) -> int | None:
    cur = cx.execute(
        "INSERT OR IGNORE INTO calibrations(source,fichier,marque,modele,moteur,calculateur,rom_id,"
        "id_adresse,id_chaine,taille_fichier,checksums,nb_cartes,decalage_adresse) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (cal.source, cal.fichier, cal.marque, cal.modele, cal.moteur, cal.calculateur, cal.rom_id,
         cal.id_adresse, cal.id_chaine, cal.taille_fichier,
         json.dumps(cal.checksums, ensure_ascii=False), len(cal.definitions), cal.decalage_adresse))
    if cur.rowcount == 0:
        return None
    cid = cur.lastrowid
    lignes = []
    for d in cal.definitions:
        r, lim, _ = role(d.nom, d.symbole, d.categorie_source, d.unite)
        lignes.append((cid, d.nom, d.symbole, r, int(lim), d.type, d.adresse, d.nx, d.ny, d.bits,
                       int(d.signe), int(d.flottant), d.boutisme, d.equation, d.unite,
                       d.categorie_source, d.description[:300], int(d.ordre_colonnes),
                       json.dumps(d.axe_x.__dict__) if d.axe_x else None,
                       json.dumps(d.axe_y.__dict__) if d.axe_y else None))
    cx.executemany("INSERT INTO cartes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", lignes)
    return cid


def importer(chemins: list[str], cx: sqlite3.Connection | None = None) -> int:
    cx = cx or connexion()
    n = 0
    for c in chemins:
        for cal in imp.importer(c):
            if ajouter(cx, cal):
                n += 1
    cx.commit()
    return n


# ---------------------------------------------------------------------------
# Lecture des valeurs
# ---------------------------------------------------------------------------

_FONCS = {"exp": math.exp, "log": math.log, "sqrt": math.sqrt, "abs": abs, "pow": pow}


def appliquer(equation: str, x: float) -> float | None:
    """Évalue une équation de définition (x = valeur brute) sans eval()."""
    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.Name):
            if n.id.lower() == "x":
                return x
            raise ValueError(n.id)
        if isinstance(n, ast.UnaryOp):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            op = type(n.op)
            if op is ast.Add: return a + b
            if op is ast.Sub: return a - b
            if op is ast.Mult: return a * b
            if op is ast.Div: return a / b
            if op is ast.Pow: return a ** b
            if op is ast.Mod: return a % b
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id.lower() in _FONCS:
            return _FONCS[n.func.id.lower()](*[ev(a) for a in n.args])
        raise ValueError("non autorisé")
    try:
        eq = (equation or "x").replace("^", "**")
        return ev(ast.parse(eq, mode="eval"))
    except Exception:
        return None


def lire_brut(data: bytes, adr: int, n: int, bits: int, signe: bool, flottant: bool, bo: str) -> list | None:
    lg = bits // 8
    if adr is None or adr < 0 or adr + n * lg > len(data) or lg not in (1, 2, 4):
        return None
    p = "<" if bo == "little" else ">"
    c = {1: "b", 2: "h", 4: "i"}[lg]
    c = "f" if flottant and lg == 4 else (c if signe else c.upper())
    return list(struct.unpack_from(p + c * n, data, adr))


def lire_carte(data: bytes, ligne: sqlite3.Row | dict) -> dict:
    """Retourne la carte en valeurs physiques {axe_x, axe_y, valeurs[ligne][col]}."""
    L = dict(ligne)
    res = {"nom": L["nom"], "unite": L["unite"], "role": L["role"]}
    brut = lire_brut(data, L["adresse"], L["nx"] * L["ny"], L["bits"], bool(L["signe"]),
                     bool(L["flottant"]), L["boutisme"])
    if brut is None:
        res["erreur"] = "hors du fichier"
        return res
    phys = [appliquer(L["equation"], v) for v in brut]
    nx, ny = L["nx"], L["ny"]
    if L["ordre_colonnes"]:
        res["valeurs"] = [[phys[c * ny + r] for c in range(nx)] for r in range(ny)]
    else:
        res["valeurs"] = [phys[r * nx:(r + 1) * nx] for r in range(ny)]
    for cle in ("axe_x", "axe_y"):
        if L[cle]:
            a = json.loads(L[cle])
            if a.get("valeurs_fixes"):
                res[cle] = a["valeurs_fixes"]
            elif a.get("adresse") is not None and a.get("n"):
                b = lire_brut(data, a["adresse"], a["n"], a["bits"], a["signe"], False, a["boutisme"])
                res[cle] = [appliquer(a["equation"], v) for v in b] if b else None
    return res


# ---------------------------------------------------------------------------
# Correspondance bin ↔ définitions
# ---------------------------------------------------------------------------

def _croissant(v: list | None) -> bool:
    return bool(v) and len(v) > 1 and all(a < b for a, b in zip(v, v[1:]))


def score_structurel(data: bytes, cx: sqlite3.Connection, calib: int, max_cartes: int = 60) -> tuple[float, int]:
    """Part des cartes 2D/3D de la définition dont les axes sont strictement
    croissants à l'adresse prévue dans CE fichier (≈ 1.0 = définition adaptée)."""
    lignes = cx.execute("SELECT axe_x, axe_y FROM cartes WHERE calib=? AND type IN ('2D','3D') "
                        "AND axe_x IS NOT NULL LIMIT ?", (calib, max_cartes)).fetchall()
    ok = tot = 0
    for ax, ay in lignes:
        for a in (ax, ay):
            if not a:
                continue
            a = json.loads(a)
            if a.get("adresse") is None or not a.get("n") or a["n"] < 3:
                continue
            v = lire_brut(data, a["adresse"], a["n"], a["bits"], a["signe"], False, a["boutisme"])
            tot += 1
            if _croissant(v) or (v and all(p > q for p, q in zip(v, v[1:]))):
                ok += 1
    return (ok / tot if tot else 0.0), tot


def _jetons_id(fichier: str, rom_id: str) -> list[str]:
    nom = Path(fichier or "").stem + " " + (rom_id or "")
    # un n° décimal entier, jamais le début d'un identifiant plus long (« 000021571D8202 » donnait « 000021571 », présent
    # par hasard dans une Golf PCR2.1, prise pour une BMW) ; « SW1037397456 » est accepté
    toks = {t for t in re.findall(r"(?:(?<![0-9A-Za-z])|(?<=SW)|(?<=sw))(\d{7,10})(?![0-9A-Za-z])", nom) if not t.startswith("000")}
    toks |= {t for t in re.findall(r"(?<![0-9A-Fa-f])([0-9A-F]{12,16})(?![0-9A-Fa-f])", nom)}
    return sorted(toks, key=len, reverse=True)


def _present(data: bytes, tok: str) -> bool:
    if tok.encode() in data:
        return True
    if tok.isdigit() and int(tok) < 2 ** 32:
        v = int(tok)
        if v.to_bytes(4, "big") in data or v.to_bytes(4, "little") in data:
            return len(tok) >= 8      # un entier 32 bits court peut apparaître par hasard
    if len(tok) >= 12 and re.fullmatch(r"[0-9A-F]+", tok):
        return bytes.fromhex(tok if len(tok) % 2 == 0 else "0" + tok) in data
    return False


def chercher(data: bytes, cx: sqlite3.Connection | None = None, max_res: int = 5) -> list[dict]:
    cx = cx or connexion()
    res = []
    # 1) identifiant interne exact
    for row in cx.execute("SELECT id, source, marque, modele, calculateur, rom_id, id_adresse, id_chaine, nb_cartes "
                          "FROM calibrations WHERE id_chaine != '' AND id_adresse IS NOT NULL"):
        cid, src, mq, mo, ca, rid, ad, ch, nb = row
        b = ch.encode("latin-1", "ignore")
        if ad is not None and data[ad:ad + len(b)] == b:
            s, n = score_structurel(data, cx, cid)
            res.append({"calib": cid, "source": src, "marque": mq, "modele": mo, "calculateur": ca,
                        "rom_id": rid, "methode": "identifiant interne", "score": round(0.5 + 0.5 * s, 2),
                        "axes_testes": n, "nb_cartes": nb})
    # 2) numéro de logiciel présent dans le nom de la définition (OS GM, n° BMW,
    #    n° Bosch…) retrouvé dans le .bin en ASCII ou en entier 32 bits
    if not res:
        for cid, src, mq, mo, ca, rid, fi, nb in cx.execute(
                "SELECT id, source, marque, modele, calculateur, rom_id, fichier, nb_cartes FROM calibrations"):
            for tok in _jetons_id(fi, rid):
                if _present(data, tok):
                    s, n = score_structurel(data, cx, cid)
                    res.append({"calib": cid, "source": src, "marque": mq, "modele": mo, "calculateur": ca,
                                "rom_id": rid or Path(fi).stem, "methode": f"n° logiciel {tok}",
                                "score": round(0.6 + 0.4 * s, 2) if n else 0.6, "axes_testes": n, "nb_cartes": nb})
                    break
    # 3) taille de fichier identique → plausibilité structurelle
    if not res:
        cands = cx.execute("SELECT id, source, marque, modele, calculateur, rom_id, fichier, nb_cartes FROM calibrations "
                           "WHERE taille_fichier = ? OR taille_fichier IS NULL", (len(data),)).fetchall()
        for cid, src, mq, mo, ca, rid, fi, nb in cands:
            s, n = score_structurel(data, cx, cid)
            if n >= 3 and s >= 0.6:
                res.append({"calib": cid, "source": src, "marque": mq, "modele": mo, "calculateur": ca,
                            "rom_id": rid or Path(fi).stem, "methode": "structure (axes)", "score": round(s, 2),
                            "axes_testes": n, "nb_cartes": nb})
    res.sort(key=lambda r: (r["score"], r["axes_testes"]), reverse=True)
    return res[:max_res]


def cartes_de(cx: sqlite3.Connection, calib: int, roles: list[str] | None = None) -> list[sqlite3.Row]:
    cx.row_factory = sqlite3.Row
    q = "SELECT * FROM cartes WHERE calib=?"
    args: list = [calib]
    if roles:
        q += " AND role IN (%s)" % ",".join("?" * len(roles))
        args += roles
    out = cx.execute(q + " ORDER BY role, nom", args).fetchall()
    cx.row_factory = None
    return out


def stats(cx: sqlite3.Connection | None = None) -> dict:
    cx = cx or connexion()
    return {
        "calibrations": cx.execute("SELECT COUNT(*) FROM calibrations").fetchone()[0],
        "cartes": cx.execute("SELECT COUNT(*) FROM cartes").fetchone()[0],
        "par_marque": dict(cx.execute("SELECT COALESCE(NULLIF(marque,''),'?'), COUNT(*) FROM calibrations GROUP BY 1 ORDER BY 2 DESC").fetchall()),
        "par_source": dict(cx.execute("SELECT source, COUNT(*) FROM calibrations GROUP BY 1").fetchall()),
        "par_role": dict(cx.execute("SELECT role, COUNT(*) FROM cartes GROUP BY 1 ORDER BY 2 DESC").fetchall()),
    }


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "importer":
        print(f"{importer(sys.argv[2:])} calibration(s) ajoutée(s)")
    elif cmd == "chercher":
        d = Path(sys.argv[2]).read_bytes()
        for r in chercher(d):
            print(r)
    elif cmd == "stats":
        print(json.dumps(stats(), ensure_ascii=False, indent=1))
