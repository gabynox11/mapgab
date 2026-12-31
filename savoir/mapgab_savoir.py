"""
mapgab_savoir.py — Base de connaissances « calculateurs » pour MapGab.

Python 3.10+, bibliothèque standard uniquement (aucune installation).

Rassemble ce qui a été appris dans deux projets open source :
  * VAGEDCSuite (Dilemma) : détection structurelle des cartes EDC15/EDC16/EDC17,
    règles de nommage (taille / ID d'axes → nom de carte), base de ~3 160 numéros
    Bosch → véhicule / moteur / calculateur, checksum EDC15 « TDI41 ».
  * OpenRemap (MIT, v-arapidis) : signatures d'identification par famille
    (EDC15/16/17, ME7, Siemens PPD/SIMOS/SID, Marelli…), disposition EDC16
    (DECAFE + 1037xxxxxx), classification probabiliste des cartes inconnues.

Rien ici ne MODIFIE un fichier : tout est en lecture (identifier, trouver,
nommer, classer, vérifier). La lecture du fichier d'origine n'est jamais écrite.

Utilisation en ligne de commande :
    python mapgab_savoir.py fichier.bin            -> résumé en français
    python mapgab_savoir.py fichier.bin --json     -> rapport JSON complet

Utilisation depuis MapGab :
    from mapgab_savoir import analyser
    rapport = analyser("chemin/vers/fichier.bin")
"""
from __future__ import annotations

import ast
import json
import re
import struct
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path

DOSSIER_DONNEES = Path(__file__).resolve().parent / "donnees"

_cache: dict[str, dict] = {}


def _charger(nom: str) -> dict:
    if nom not in _cache:
        f = DOSSIER_DONNEES / nom
        if not f.exists():                               # téléphone : reçu du PC, gardé hors des fichiers de l'appli
            f = DOSSIER_DONNEES.parent.parent / "bibliotheque" / "savoir" / nom
        # données tierces sans licence claire : non livrées dans la version publique, à ajouter soi-même
        _cache[nom] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"familles": {}, "cartes": [], "numeros_bosch": {}, "codes_moteur": {}}
    return _cache[nom]


# ---------------------------------------------------------------------------
# 1. IDENTIFICATION DU CALCULATEUR
# ---------------------------------------------------------------------------

def _sig_bytes(s: dict) -> bytes:
    return bytes.fromhex(s["hex"]) if "hex" in s else s["ascii"].encode("latin-1")


def _regex(s: dict) -> re.Pattern:
    return re.compile(s["ascii"].encode("latin-1"))


def _taille_ok(fam: dict, n: int) -> bool | None:
    for cle in ("SUPPORTED_SIZES", "VALID_FILE_SIZES", "VALID_SIZES", "FALLBACK_VALID_SIZES"):
        if isinstance(fam.get(cle), list):
            return any(0 <= n - t <= 256 for t in fam[cle])
    for cle in ("EXPECTED_SIZE", "EMS2000_FILE_SIZE", "MS43_FILE_SIZE", "SUPPORTED_SIZE",
                "SID801_FILE_SIZE", "IAW_1AV_FILE_SIZE", "SIMTEC56_FILE_SIZE", "MULTEC_S_FILE_SIZE"):
        if isinstance(fam.get(cle), int):
            return n == fam[cle]
    return None  # pas de contrainte connue


def _edc16_disposition(data: bytes) -> dict | None:
    """Disposition EDC16 (OpenRemap) : magic DE CA FE à active+0x3D et
    version logicielle ASCII '1037xxxxxx' à active+0x10."""
    sig = _charger("signatures_ecu_openremap.json")["familles"]["bosch/edc16"]
    n = len(data)
    taille = next((t for t in sig["ACTIVE_STARTS_BY_SIZE"] if 0 <= n - int(t) <= 256), None)
    if taille is None:
        return None
    for debut in sig["ACTIVE_STARTS_BY_SIZE"][taille]:
        if data[debut + 0x3D: debut + 0x40] != b"\xde\xca\xfe":
            continue
        m = re.match(rb"103[79][\dA-Fa-f]{6}", data[debut + 0x10: debut + 0x20])
        if m:
            return {"debut_zone_active": hex(debut), "logiciel": m.group().decode()}
    return None


_NOMS_FAMILLES = {"M1X55": "M1.5.5", "M1X": "M1.x", "M2X": "M2.x", "M3X": "M3.x / MP3.x", "M4X": "M4.x",
                  "M5X": "M5.x", "ME79": "ME7.9", "ME155": "ME1.5.5", "EDC3X": "EDC3.x", "DENSO": "Denso",
                  "HITACHI": "Hitachi", "MULTEC": "Multec", "MULTEC_S": "Multec S", "MOTRONIC_LEGACY": "Motronic (ancien)",
                  "LH": "LH-Jetronic", "MONO": "Mono-Motronic", "IAW_1AP": "IAW 1AP", "IAW_1AV": "IAW 1AV",
                  "IAW_4LV": "IAW 4LV", "MJD6JF": "MJD 6JF", "SIMTEC56": "Simtec 56"}

_CLES_IDENT = ("IDENT_PATTERN", "PAT_VARIANT", "IDENT_CONFIRMATION_PATTERN", "HW_SW_PATTERN",
               "IDENT_PATTERN_VAG", "IDENT_PATTERN_OPEL", "GAP_IDENT_PATTERN", "KE_IDENT_RE")


def _motifs_ident(data: bytes, sigs: dict) -> list[tuple[float, str]]:
    """Familles reconnues par leur bloc d'identification (regex OpenRemap)."""
    res = []
    # les longues plages d'effacement (FF / 00) rendent certaines regex quadratiques
    compact = re.sub(rb"\x00{17,}", b"\x00" * 16, re.sub(rb"\xff{17,}", b"\xff" * 16, data))
    for nom, fam in sigs.items():
        for cle in _CLES_IDENT:
            v = fam.get(cle)
            if not v:
                continue
            motif = v.get("regex") if isinstance(v, dict) and "regex" in v else v
            if isinstance(motif, dict) and "ascii" in motif:
                motif = motif["ascii"]
            if not isinstance(motif, str):
                continue
            zone = compact
            reg = fam.get("IDENT_REGION")
            if isinstance(reg, dict) and "slice" in reg:
                zone = data[slice(*reg["slice"])]
            try:
                if re.search(motif.encode("latin-1"), zone):
                    excl = [e for e in fam.get("EXCLUSION_SIGNATURES", [])
                            if isinstance(e, dict) and ("ascii" in e or "hex" in e) and _sig_bytes(e) in data]
                    if not excl:
                        res.append((0.65, nom))
                        break
            except re.error:
                continue
    return res


def _ancres(data: bytes, sigs: dict) -> list[tuple[float, str]]:
    """Ancres à position fixe (OpenRemap) pour les familles sans chaîne ASCII
    fiable : en-têtes, marqueurs de synchro, bloc « ZZ » des Motronic."""
    n, res = len(data), []

    def at(off: int, b: bytes) -> bool:
        return data[off:off + len(b)] == b
    zz = 0x10000
    if n > zz + 4 and at(zz, b"ZZ"):
        if b"/ME1.5.5/" in data:
            res.append((0.8, "bosch/me155"))
        elif b"EDC1" not in data:
            res.append((0.7, "bosch/me7"))
    if n == 0x40000 and at(0, bytes.fromhex("c0f068a6")):
        res.append((0.8, "siemens/ems2000"))
    if n == 0x80000 and (at(0, bytes.fromhex("0e00e683")) or b"AMERLL" in data):
        res.append((0.8, "marelli/iaw_4lv"))
    if n in (458752, 462848) and bytes.fromhex("aa55cc33") in data and b"MAG" in data and b"6JF" in data:
        res.append((0.8, "marelli/mjd6jf"))
    if n == 0x10000 and at(0x4810, bytes.fromhex("aa55cc33")) and b"1ap" in data:
        res.append((0.8, "marelli/iaw_1ap"))
    if n in (0x40000, 0x80000) and at(0x3D, b"\xde\xca\xfe"):
        res.append((0.75, "bosch/edc16"))   # lecture partielle sans n° logiciel lisible
    return res


@dataclass
class Identite:
    famille: str | None = None            # ex. "EDC16C39"
    fabricant: str | None = None          # Bosch / Siemens / Marelli / Delphi…
    carburant: str | None = None          # diesel / essence
    boutisme: str | None = None           # big / little
    numero_bosch: str | None = None       # 0281xxxxxx / 0261xxxxxx
    logiciel: str | None = None           # 1037xxxxxx
    reference_constructeur: str | None = None  # 03G906016xx, 55xxxxxx…
    chaine_famille: str | None = None     # "EDC16C39/009/C456/…"
    disposition: dict | None = None
    vehicule: dict | None = None          # issu de la base VAGEDCSuite
    moteur: dict | None = None            # puissance / couple / injection
    candidats: list = field(default_factory=list)
    confiance: float = 0.0
    remarques: list = field(default_factory=list)


_DIESEL = ("EDC", "PPD", "SID", "MJD", "EMS2000", "MULTEC", "DCM", "MD1")
_ESSENCE = ("ME7", "ME9", "MED", "ME1", "M1", "M2", "M3", "M4", "M5", "MP", "MONO",
            "LH", "IAW", "SIMOS", "SIMTEC", "MS4", "MA1", "MSA")


def _carburant(fam: str | None) -> str | None:
    if not fam:
        return None
    f = fam.upper()
    if f.startswith("MSA"):
        return "diesel"  # MSA6/11/12/15 = diesel VAG (VAGEDCSuite)
    if f.startswith(_DIESEL):
        return "diesel"
    if f.startswith(_ESSENCE):
        return "essence"
    return None


def identifier(data: bytes) -> Identite:
    sigs = _charger("signatures_ecu_openremap.json")["familles"]
    ident = Identite()
    scores = []
    for nom, fam in sigs.items():
        det = list(fam.get("DETECTION_SIGNATURES") or [])
        for cle in ("PRIMARY_DETECTION_SIGNATURE", "DETECTION_SIGNATURE", "DETECTION_SIGNATURE_OPEL",
                    "DETECTION_MAGIC", "DENSO_COPR", "DENSO_CPYR", "DENSO_COPYRIGHT", "ME155_FAMILY_ANCHOR"):
            if isinstance(fam.get(cle), dict) and ("ascii" in fam[cle] or "hex" in fam[cle]):
                det.append(fam[cle])
        det = [d for d in det if isinstance(d, dict) and ("ascii" in d or "hex" in d)]
        if not det:
            continue
        trouves = [d for d in det if _sig_bytes(d) in data]
        # signatures trop génériques : ne suffisent pas seules
        if not [d for d in trouves if d.get("ascii") not in ("Bosch", "BOSCH", "MOTRONIC")]:
            continue
        exclus = [e for e in fam.get("EXCLUSION_SIGNATURES", [])
                  if isinstance(e, dict) and ("ascii" in e or "hex" in e) and _sig_bytes(e) in data]
        if exclus:
            continue
        score = 0.5 + 0.1 * min(len(trouves), 3)
        t = _taille_ok(fam, len(data))
        if t is True:
            score += 0.15
        elif t is False:
            score -= 0.3
        scores.append((round(score, 2), nom))
    # EDC16 : la disposition DECAFE prime (marche même sans chaîne "EDC16")
    disp = _edc16_disposition(data)
    if disp:
        scores.append((0.95, "bosch/edc16"))
        ident.disposition = disp
        ident.logiciel = disp["logiciel"]
    else:
        for s, nom in _ancres(data, sigs) + _motifs_ident(data, sigs):
            scores.append((s, nom))
    scores.sort(reverse=True)
    ident.candidats = [{"famille": n, "score": s} for s, n in scores[:5]]
    if scores:
        ident.confiance, meilleur = scores[0]
        ident.fabricant = {"denso": "Denso", "hitachi": "Hitachi"}.get(meilleur, meilleur.split("/")[0].capitalize())
        ident.famille = _NOMS_FAMILLES.get(meilleur.split("/")[-1].upper(), meilleur.split("/")[-1].upper())
        if meilleur == "bosch/edc17":   # la famille OpenRemap « edc17 » couvre MEDC17/MED17/ME17/MD1/MED9
            for v in (b"MEDC17", b"MED17", b"ME17", b"MD1", b"MED9", b"EDC17"):
                if v in data:
                    ident.famille = v.decode()
                    break

    # Chaîne de famille précise (EDC16C39/…, EDC17C46…, ME7.5…, PPD1.2…)
    for motif in (rb"EDC1[567][A-Z]{0,2}\d{0,3}[A-Z]?/[\w/_\- .]{10,}", rb"MEDC17\.?\d*",
                  rb"MED17[\d.]*\d|MED17", rb"ME17[\d.]*\d", rb"MD1[A-Z]{1,2}\d{1,3}",
                  rb"MED9[\d.]*\d|MED9", rb"ME9[\d.]*\d|ME9\b",
                  rb"EDC17[A-Z]{1,2}\d{1,3}", rb"ME7[\d.]*\d", rb"PPD1\.\d", rb"SID80\d\w?",
                  rb"EDC15[A-Z]\d*\+*"):
        m = re.search(motif, data)
        if m:
            txt = m.group().decode("latin-1")
            ident.chaine_famille = txt
            ident.famille = txt.split("/")[0]
            break

    # Numéros
    m = re.search(rb"0281\d{6}|0261\d{6}|0281\s?\d{3}\s?\d{3}", data)
    if m:
        ident.numero_bosch = re.sub(r"\D", "", m.group().decode())
    if not ident.logiciel:
        m = re.search(rb"(?:1037|1039|1277)[\dA-F]{6}", data)
        if m:
            ident.logiciel = m.group().decode()
    m = re.search(rb"(?<![A-Z0-9])0[0-9][A-Z]9\d{2}\d{3}[A-Z]{0,2}(?![A-Z0-9])", data)
    if m:
        ident.reference_constructeur = m.group().decode()

    # Base VAGEDCSuite : numéro Bosch → véhicule
    base = _charger("base_calculateurs_vagedcsuite.json")
    rec = base["numeros_bosch"].get(ident.numero_bosch or "")
    if rec:
        ident.vehicule = rec
        if rec.get("ecuType") and (not ident.famille or ident.famille in ("EDC16", "EDC15", "EDC17", "ME7")):
            ident.famille = rec["ecuType"]
        moteur = base["codes_moteur"].get(rec.get("engineType", ""))
        if moteur:
            ident.moteur = moteur

    ident.carburant = _carburant(ident.famille)
    if ident.famille:
        f = ident.famille.upper()
        if f.startswith(("EDC15", "ME7", "MSA", "M3", "M5")):
            ident.boutisme = "little"   # C167
        elif f.startswith("EDC16"):
            ident.boutisme = "big"      # MPC5xx (PowerPC)
        elif f.startswith(("EDC17", "MED17", "ME17", "MD1", "MG1")):
            ident.boutisme = "little"   # TriCore
    if ident.famille and ident.famille.upper().startswith("EDC16") and not disp:
        ident.remarques.append("Chaîne EDC16 trouvée mais pas la disposition DECAFE/1037 : lecture partielle, chiffrée ou autre découpage.")
    if not scores and ident.famille is None and b"MOTRONIC" in data:
        ident.fabricant, ident.famille, ident.confiance = "Bosch", "Motronic (version à confirmer)", 0.4
    if not scores and not ident.numero_bosch:
        ident.remarques.append("Famille inconnue : demander marque/modèle/moteur à l'utilisateur ou croiser avec WinOLS / ECM Titanium.")
    return ident


# ---------------------------------------------------------------------------
# 2. RECHERCHE DES CARTES (structure binaire)
# ---------------------------------------------------------------------------

@dataclass
class Carte:
    adresse: int          # début des données
    nx: int
    ny: int
    adresse_axe_x: int
    adresse_axe_y: int | None
    octets: int
    id_x: int | None = None
    id_y: int | None = None
    boutisme: str = "big"
    nom: str | None = None
    nom_en: str | None = None
    categorie: str | None = None
    facteur: float | None = None
    facteur_x: float | None = None
    facteur_y: float | None = None
    offset: float | None = None
    axe_x: str | None = None
    axe_y: str | None = None
    valeurs: str | None = None
    source_nom: str | None = None      # "VAGEDCSuite" / "classification"
    confiance_nom: float | None = None

    def hex(self) -> str:
        return f"0x{self.adresse:06X}"


def _u16(data: bytes, off: int, bo: str) -> int:
    return int.from_bytes(data[off:off + 2], "little" if bo == "little" else "big")


def _axe(data: bytes, off: int, n: int, bo: str) -> list[int]:
    return list(struct.unpack_from(("<" if bo == "little" else ">") + f"{n}H", data, off))


def _croissant(v: list[int]) -> bool:
    return all(a < b for a, b in zip(v, v[1:]))


def chercher_cartes_edc16(data: bytes, strict: bool = True, boutisme: str = "big") -> list[Carte]:
    """Motif Bosch EDC16 (VAGEDCSuite) : [nX][nY][axe X][axe Y][données], 16 bits.
    strict=True ajoute le contrôle « axes strictement croissants » (méthode EDC17
    de VAGEDCSuite) pour éliminer l'essentiel des faux positifs."""
    cartes, i, n = [], 0, len(data) - 32
    while i < n:
        nx, ny = _u16(data, i, boutisme), _u16(data, i + 2, boutisme)
        saut = 2
        if 0 < nx < 32 and 0 < ny < 32 and (nx > 1 or ny > 1):
            ax = i + 4
            ay = ax + nx * 2
            ad = ay + ny * 2
            oct_ = nx * ny * 2
            fin = ad + oct_
            if oct_ < 800 and fin <= len(data):
                ok = True
                if strict:
                    ok = (nx == 1 or _croissant(_axe(data, ax, nx, boutisme))) and \
                         (ny == 1 or _croissant(_axe(data, ay, ny, boutisme)))
                    ok = ok and nx * ny >= 4
                if ok:
                    cartes.append(Carte(ad, nx, ny, ax, ay, oct_, boutisme=boutisme))
                    saut = (nx + ny) * 2 + oct_ + 4
        i += saut + (saut & 1)
    return cartes


def chercher_cartes_edc17(data: bytes) -> list[Carte]:
    """Motif EDC17 (VAGEDCSuite) : comme EDC16 mais petit-boutiste (TriCore),
    jusqu'à 64 points, axes strictement croissants obligatoires."""
    cartes, i, n = [], 0, len(data) - 32
    while i < n:
        nx, ny = _u16(data, i, "little"), _u16(data, i + 2, "little")
        saut = 2
        if 1 < nx <= 64 and 0 <= ny <= 64 and not (nx == 1 and ny == 1):
            if ny == 0:
                ax, ay, ad, nyy = i + 2, None, i + 2 + nx * 2, 1
            else:
                ax = i + 4
                ay = ax + nx * 2
                ad = ay + ny * 2
                nyy = ny
            oct_ = nx * nyy * 2
            if ad + oct_ <= len(data):
                ok = _croissant(_axe(data, ax, nx, "little")) and \
                    (ay is None or ny == 1 or _croissant(_axe(data, ay, ny, "little")))
                if ok and nx * nyy >= 4:
                    cartes.append(Carte(ad, nx, nyy, ax, ay, oct_, boutisme="little"))
                    saut = (ad - i) + oct_
        i += saut + (saut & 1)
    return cartes


_ID_AXES_EDC15 = {0xDB, 0xC0, 0xC1, 0xC2, 0xC4, 0xC5, 0xE0, 0xE4, 0xE5, 0xE9, 0xEA,
                  0xEB, 0xEC, 0xDA, 0xDD, 0xDE, 0xF9, 0xFE, 0xE8}


def _id_axe_ok(i: int) -> bool:
    return (i >> 8) in _ID_AXES_EDC15


def _long_ok(n: int, id_: int) -> bool:
    return 0 < n <= 32 if ((id_ >> 8) & 0xF0) == 0xE0 else 0 < n < 32


def chercher_cartes_edc15(data: bytes, strict: bool = True) -> list[Carte]:
    """Motif EDC15 / MSA (C167, petit-boutiste) : chaque axe est précédé d'un
    ID 16 bits et de sa longueur. Version simplifiée de VAGEDCSuite : les
    cartes multiples à sélecteur (par température, boîte…) sont vues comme
    une seule carte."""
    cartes, t, n = [], 0, len(data) - 0x100
    while t < n:
        saut = 2
        xid = _u16(data, t, "little")
        if _id_axe_ok(xid):
            xl = _u16(data, t + 2, "little")
            if _long_ok(xl, xid) and (not strict or xl == 1 or _croissant(_axe(data, t + 4, xl, "little"))):
                p = t + 4 + xl * 2
                yid, yl = _u16(data, p, "little"), _u16(data, p + 2, "little")
                if _id_axe_ok(yid) and _long_ok(yl, yid) and (
                        not strict or yl == 1 or _croissant(_axe(data, p + 4, yl, "little"))):
                    ad = p + 4 + yl * 2
                    zid, zl = _u16(data, ad, "little"), _u16(data, ad + 2, "little")
                    if _id_axe_ok(zid) and _long_ok(zl, zid):   # sélecteur
                        ad += max(16, 4 + zl * 2)
                    oct_ = xl * yl * 2
                    cartes.append(Carte(ad, xl, yl, t + 4, p + 4, oct_, xid, yid, "little"))
                    saut = (ad - t) + oct_
                elif xl >= 4:
                    ad = t + 4 + xl * 2
                    cartes.append(Carte(ad, xl, 1, t + 4, None, xl * 2, xid, None, "little"))
                    saut = (ad - t) + xl * 2
        t += saut + (saut & 1)
    return cartes


def chercher_cartes(data: bytes, ident: Identite) -> tuple[str, list[Carte]]:
    f = (ident.famille or "").upper()
    if f.startswith(("EDC15", "MSA")):
        return "EDC15", chercher_cartes_edc15(data)
    if f.startswith(("EDC17", "MEDC17", "MED17", "MD1")):
        return "EDC17", chercher_cartes_edc17(data)
    if f.startswith("EDC16"):
        return "EDC16", chercher_cartes_edc16(data, boutisme="big")
    # Inconnu : on tente le motif générique dans le boutisme connu
    bo = ident.boutisme or "big"
    return f"générique ({bo})", chercher_cartes_edc16(data, boutisme=bo)


# ---------------------------------------------------------------------------
# 3. NOMMAGE (règles VAGEDCSuite) + CLASSIFICATION (OpenRemap)
# ---------------------------------------------------------------------------

_NOMS_OK = {"x_len", "y_len", "octets", "x_id", "y_id", "max_x", "max_y", "min_x",
            "min_y", "marque_bmw"}


def _eval_sur(expr: str, env: dict) -> bool:
    """Évaluateur restreint (pas d'eval) : comparaisons, and/or/not, + - * // %."""
    arbre = ast.parse(expr, mode="eval")

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.BoolOp):
            vals = [ev(v) for v in n.values]
            return all(vals) if isinstance(n.op, ast.And) else any(vals)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            return not ev(n.operand)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        if isinstance(n, ast.Compare):
            g = ev(n.left)
            for op, d in zip(n.ops, n.comparators):
                dv = ev(d)
                ok = {ast.Eq: g == dv, ast.NotEq: g != dv, ast.Lt: g < dv, ast.LtE: g <= dv,
                      ast.Gt: g > dv, ast.GtE: g >= dv}[type(op)]
                if not ok:
                    return False
                g = dv
            return True
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            return {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b,
                    ast.FloorDiv: lambda: a // b, ast.Mod: lambda: a % b,
                    ast.BitAnd: lambda: a & b}[type(n.op)]()
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.Name) and n.id in _NOMS_OK:
            return env[n.id]
        raise ValueError(f"expression non autorisée : {expr}")
    return bool(ev(arbre))


def nommer_cartes(data: bytes, cartes: list[Carte], famille_regles: str, marque_bmw: bool = False) -> None:
    regles = _charger("regles_maps_vagedcsuite.json")["familles"]
    cle = {"EDC15": "EDC15P", "EDC16": "EDC16", "EDC17": "EDC17"}.get(famille_regles, famille_regles)
    lst = regles.get(cle, {}).get("regles", [])
    if cle == "EDC15P":   # EDC15V/C/M et EDC15P6 partagent la même logique d'ID
        for autre in ("EDC15P6", "EDC15V", "EDC15C", "EDC15M"):
            lst = lst + regles.get(autre, {}).get("regles", [])
    compteur: dict[str, int] = {}
    for c in cartes:
        ax = _axe(data, c.adresse_axe_x, c.nx, c.boutisme)
        ay = _axe(data, c.adresse_axe_y, c.ny, c.boutisme) if c.adresse_axe_y else [0]
        env = {"x_len": c.nx, "y_len": c.ny, "octets": c.octets, "x_id": c.id_x or 0,
               "y_id": c.id_y or 0, "max_x": max(ax), "min_x": min(ax), "max_y": max(ay),
               "min_y": min(ay), "marque_bmw": marque_bmw}
        for r in lst:
            if not r["evaluable"]:
                continue
            try:
                if all(_eval_sur(cond, env) for cond in r["conditions"]):
                    k = r["nom_fr"]
                    compteur[k] = compteur.get(k, 0) + 1
                    c.nom = f"{k} #{compteur[k]}"
                    c.nom_en = r["nom_en"]
                    for a in ("categorie", "facteur", "facteur_x", "facteur_y", "offset",
                              "axe_x", "axe_y", "valeurs"):
                        if a in r:
                            setattr(c, a, r[a])
                    c.source_nom = "VAGEDCSuite"
                    c.confiance_nom = 0.8
                    break
            except (ValueError, KeyError, ZeroDivisionError):
                continue


def _profil_axe(v: list[int]) -> tuple[str, float]:
    """Port de map_classifier._axis_profile_score (OpenRemap)."""
    def trap(x, lo, hi):
        return 0.0 if x <= lo else 1.0 if x >= hi else (x - lo) / (hi - lo)

    def band(x, lo, hi):
        if lo <= x <= hi:
            return 1.0
        return trap(x, lo / 2.0, lo) if x < lo else 1.0 - trap(x, hi, hi * 1.5)
    pas = sorted(b - a for a, b in zip(v, v[1:])) or [0]
    med = (pas[len(pas) // 2] + pas[(len(pas) - 1) // 2]) / 2
    first, last = v[0], v[-1]
    s = {
        "rpm": 0.8 * band(last, 2800, 7000) * trap(first, -1, 1200) + 0.2 * band(med, 100, 500),
        "charge": 0.7 * band(last, 30, 130) * trap(first, -1, 30) + 0.3 * band(med, 2, 15),
        "pression": 0.7 * band(last, 1800, 2600) * trap(first, -1, 500) + 0.3 * band(med, 40, 250),
        "vitesse": 0.7 * band(last, 150, 280) * trap(first, -1, 20) + 0.3 * band(med, 10, 60),
        "pedale": 0.7 * band(last, 60, 100) * trap(first, -1, 20) + 0.3 * band(med, 2, 10),
    }
    best = max(s.items(), key=lambda kv: kv[1])
    return ("autre", best[1]) if best[1] < 0.3 else best


def classer_carte(data: bytes, c: Carte, carburant: str | None) -> tuple[str, float]:
    """Port simplifié de map_classifier.classify_table (OpenRemap) — étiquette
    PROBABLE (jamais un nom vérifié) : carburant / avance / turbo / couple / durée."""
    cells = _axe(data, c.adresse, c.nx * c.ny, c.boutisme)
    px, _ = _profil_axe(_axe(data, c.adresse_axe_x, c.nx, c.boutisme)) if c.nx > 1 else ("autre", 0)
    py = "autre"
    if c.adresse_axe_y and c.ny > 1:
        py, _ = _profil_axe(_axe(data, c.adresse_axe_y, c.ny, c.boutisme))
    cols, rows = c.nx, c.ny
    rm = [sum(cells[r * cols:(r + 1) * cols]) / cols for r in range(rows)]
    cm = [sum(cells[r * cols + k] for r in range(rows)) / rows for k in range(cols)]

    def pente(m):
        n = len(m)
        if n < 2:
            return 0.0
        mx, my = (n - 1) / 2, sum(m) / n
        num = sum((x - mx) * (y - my) for x, y in enumerate(m))
        dx = sum((x - mx) ** 2 for x in range(n))
        dy = sum((y - my) ** 2 for y in m)
        return 0.0 if dx == 0 or dy == 0 else num / (dx * dy) ** 0.5
    rs, cs = pente(rm), pente(cm)
    cmax = max(cells) or 1
    plateau = sum(1 for v in cells if v >= 0.98 * cmax) / len(cells)
    moy = sum(cells) / len(cells)
    rel = (max(cells) - min(cells)) / moy if moy else 0
    is1d = rows == 1
    flat = rows > 1 and all(cells[r * cols:(r + 1) * cols] == cells[:cols] for r in range(1, rows))
    rpm = 1.0 if "rpm" in (px, py) else 0.2
    ch = 1.0 if {px, py} & {"charge", "pedale"} else 0.2
    sc = {"couple": 0.35 * (1 if is1d else 0.3) + 0.35 * min(plateau * 1.5, 1)
          + 0.15 * (1 if "rpm" in (px, py) else 0.2) + 0.15 * (1 if flat else 0.3)}
    if not is1d:
        sc["carburant"] = 0.3 * rpm + 0.2 * ch + 0.3 * max(0, rs) + 0.1 * max(0, -cs) + 0.1 * (1 if 0.03 < rel < 1.5 else 0.2)
        sc["avance"] = 0.3 * rpm + 0.2 * ch + 0.3 * max(0, -rs) + 0.1 * max(0, cs) + 0.1 * (1 if 0.03 < rel < 1.5 else 0.2)
        sc["turbo"] = 0.3 * rpm + 0.2 * ch + 0.3 * max(0, rs) + 0.2 * max(0, cs)
        sc["duree_injection"] = 0.25 * rpm + 0.2 * ch + 0.45 * max(0, rs) + 0.1 * (1 if rel > 0.4 else 0.2)
    if carburant == "diesel":
        sc.pop("avance", None)
        sc["couple"] *= 1.1
    elif carburant == "essence":
        sc.pop("duree_injection", None)
        if "avance" in sc:
            sc["avance"] *= 1.1
    lab = max(sc, key=sc.get)
    return ("inconnu", round(sc[lab], 2)) if sc[lab] < 0.45 else (lab, round(min(sc[lab], 1.0), 2))


# ---------------------------------------------------------------------------
# 4. CHECKSUM EDC15 « TDI41 » (VAGEDCSuite) — VÉRIFICATION SEULE
# ---------------------------------------------------------------------------

def _tdi41_calc(buf: bytes, deb: int, fin: int, sa: int, sb: int) -> int:
    M = 0xFFFF
    while True:
        v2 = 0
        sa ^= buf[deb] | (buf[deb + 1] << 8)
        deb += 2
        if sb & 0xF:
            v1 = sa >> (16 - (sb & 0xF))
            sa = ((sa << (sb & 0xF)) & M) | v1
            v2 = sa & 1
        sb = (sb - (buf[deb] | (buf[deb + 1] << 8))) & M
        sb = (sb - v2) & M
        deb += 2
        sb ^= sa
        if deb == fin:
            break
        sa = (sa - (buf[deb] | (buf[deb + 1] << 8))) & M
        deb += 2
        sa = (sa + 0xDAAC) & M
        sb ^= buf[deb] | (buf[deb + 1] << 8)
        deb += 2
        if sa & 0xF:
            v1 = (sb << (16 - (sa & 0xF))) & M
            sb = (sb >> (sa & 0xF)) | v1
        if deb == fin:
            break
    sa = (sa - 0x8631 + 0xDAAC) & M
    sb ^= 0xDF9B
    return (sb << 16) | sa


def verifier_checksum_edc15(data: bytes) -> dict:
    """Vérifie (sans corriger) les blocs checksum EDC15 TDI41 v1 et v2.
    Un fichier d'origine doit donner 'OK' sur une des variantes ; sinon ce
    n'est pas cet algorithme (ex. TDI41 2002 non porté ici)."""
    if len(data) < 0x80000:
        return {"statut": "non applicable (fichier < 512 Ko)"}
    res = {}
    for nom, blocs in (("tdi41", [0x10000, 0x14000, 0x4C000, 0x50000, 0x50B80, 0x5C000,
                                  0x60000, 0x60B80, 0x6C000, 0x70000, 0x70B80, 0x7C000]),
                       ("tdi41v2", [0x10000, 0x14000, 0x58000, 0x58B80, 0x64000, 0x70000,
                                    0x70B80, 0x7C000])):
        sa = sb = 0
        premier, bons, faux, vides = True, 0, 0, 0
        for a, b in zip(blocs, blocs[1:]):
            if not premier:
                sa |= 0x8631
                sb |= 0xEFCD
            stocke = int.from_bytes(data[b - 4:b], "little")
            calc = _tdi41_calc(data, a, b - 4, sa, sb)
            if stocke == 0xC3C3C3C3:
                vides += 1
            elif stocke == calc:
                bons += 1
            else:
                faux += 1
            premier = False
        res[nom] = {"blocs_ok": bons, "blocs_faux": faux, "blocs_vides": vides}
    meilleur = max(res, key=lambda k: res[k]["blocs_ok"])
    r = res[meilleur]
    statut = "OK" if r["blocs_faux"] == 0 and r["blocs_ok"] > 0 else \
        "À CORRIGER" if r["blocs_ok"] > 3 else "algorithme non reconnu"
    return {"statut": statut, "variante": meilleur, "detail": res}


# ---------------------------------------------------------------------------
# 4 bis. LOCALISATION ME7 PAR MOTIFS DE CODE (me7-tools / maplocator)
# ---------------------------------------------------------------------------

def _motif_ok(toks: list[str], data: bytes, pos: int, etapes: list[int]) -> int:
    """Port de PatternMatcher.patternMatches : -1 si échec, sinon position du
    marqueur MM (ou 0 s'il n'y en a pas)."""
    cur, marque = pos, -1
    for i, tok in enumerate(toks):
        if cur >= len(data):
            return -1
        if tok.startswith("$$"):
            p = etapes[int(tok[2:])]
            if p == -1 or data[cur:cur + 2] != data[p:p + 2]:
                return -1
            cur += 2
            continue
        if tok.startswith("MM"):
            tok = tok[2:]
            marque = cur
        if tok == "XX":
            cur += 1
            continue
        if tok.startswith("XX"):
            maxi = int(tok[2:])
            for decal in range(maxi + 1):
                r = _motif_ok(toks[i + 1:], data, cur + decal, etapes)
                if r != -1:
                    return marque if marque != -1 else r
            return -1
        if data[cur] != int(tok, 16):
            return -1
        cur += 1
    return marque if marque != -1 else 0


def _chercher_motif(motif: str, data: bytes) -> int:
    etapes: list[int] = []
    pos = -1
    for etape in motif.split("|"):
        toks = etape.split()
        premier = next((t for t in toks if re.fullmatch(r"(MM)?[0-9A-Fa-f]{2}", t)), None)
        pos = -1
        if premier and not toks[0].startswith(("XX", "$$", "MMXX")):
            b0 = bytes([int(toks[0][-2:], 16)])
            i = data.find(b0)
            while i != -1:
                r = _motif_ok(toks, data, i, etapes)
                if r != -1:
                    pos = r if r > 0 else i
                    break
                i = data.find(b0, i + 1)
        else:
            for i in range(len(data)):
                r = _motif_ok(toks, data, i, etapes)
                if r != -1:
                    pos = r if r > 0 else i
                    break
        etapes.append(pos)
    return pos


def localiser_me7(data: bytes) -> list[dict]:
    """Retrouve les cartes ME7 (KFMIOP, KFZW, LDRXN, MLHFM, KRKTE…) même quand
    l'adresse change d'un logiciel à l'autre, grâce au code qui les charge.
    Marques prises en charge par les motifs : Audi/VW, BMW, Smart, Volvo."""
    defs = _charger("me7_motifs.json")["cartes"]
    marque = "AUDI"
    if b"VOLVO" in data:
        marque = "VOLVO"
    if b"350476" in data:
        marque = "BMW"
    if b"026120500" in data:
        marque = "SMART"
    dpp_def = {"AUDI": 0x204, "VOLVO": 0, "BMW": 0x204, "SMART": 0x4}[marque]
    base_ = {"AUDI": -0x800000, "VOLVO": -0x800000, "BMW": -0x810000, "SMART": 0}[marque]

    def u16(o):
        return int.from_bytes(data[o:o + 2], "little")
    trouves = {}
    for d in defs:
        if d["marque"] != marque:
            continue
        adr = None
        if d["motifs"]:
            pos = -1
            for m in d["motifs"]:
                pos = _chercher_motif(m, data)
                if pos != -1:
                    break
            if pos == -1:
                continue
            dpp = dpp_def
            if d["dpp"]:
                dpp = int(d["dpp"], 16)
            if d["dpp_offset"] is not None:
                dpp = u16(pos + d["dpp_offset"])
            a = u16(pos + (d["offset_adresse"] or 0))
            adr = dpp * 0x4000 + base_ + a
            if not (0 <= adr < len(data)):
                continue
        trouves[d["id"]] = {"id": d["id"], "adresse": adr, "def": d}
    axes = {i for d in defs for i in d["axe_lignes"] + d["axe_colonnes"]}
    for k, t in list(trouves.items()):
        d = t["def"]
        if k in axes and t["adresse"] is not None and d["longueur_fixe"] is None:
            larg = d["largeur"]
            n = data[t["adresse"]] if larg == 1 else u16(t["adresse"])
            if larg == 2 and n > 255:
                n = data[t["adresse"]]
                larg = 1
            t["n"] = n
            t["adresse"] += larg
    res = []
    for k, t in trouves.items():
        if k in axes:
            continue
        d = t["def"]
        col = next((trouves[i] for i in d["axe_colonnes"] if i in trouves), None)
        lig = next((trouves[i] for i in d["axe_lignes"] if i in trouves), None)
        if d["axe_colonnes"] and not col or d["axe_lignes"] and not lig:
            continue
        adr = t["adresse"]
        if d["apres_axe_col"] and col:
            adr = col["adresse"] + col["def"]["largeur"] * col.get("n", 0)
        if d["apres_axe_lig"] and lig:
            adr = lig["adresse"] + lig["def"]["largeur"] * lig.get("n", 0)
        if adr is None:
            continue
        res.append({"symbole": k, "adresse": adr, "adresse_hex": f"0x{adr:06X}",
                    "nx": col.get("n", 1) if col else 1, "ny": lig.get("n", 1) if lig else 1,
                    "largeur_octets": d["largeur"], "facteur": d["facteur"], "signe": d["signe"],
                    "axe_x_adresse": col["adresse"] if col else None,
                    "axe_y_adresse": lig["adresse"] if lig else None, "marque_motifs": marque})
    return sorted(res, key=lambda r: r["adresse"])


# ---------------------------------------------------------------------------
# 5. ANALYSE COMPLÈTE
# ---------------------------------------------------------------------------

def analyser(chemin: str | Path, max_cartes_classees: int = 400) -> dict:
    data = Path(chemin).read_bytes()
    ident = identifier(data)
    motif, cartes = chercher_cartes(data, ident)
    bmw = bool(re.search(rb"EDC17_CPx2|EDC17_C06", data)) or \
        (ident.vehicule or {}).get("carMake", "").upper() == "BMW"
    nommer_cartes(data, cartes, motif.split()[0], bmw)
    for c in cartes[:max_cartes_classees] if len(cartes) > max_cartes_classees else cartes:
        if c.nom is None and c.nx * c.ny >= 16:
            lab, conf = classer_carte(data, c, ident.carburant)
            if lab != "inconnu":
                c.nom = f"{lab} (probable)"
                c.source_nom = "classification"
                c.confiance_nom = conf
    rapport = {
        "fichier": str(chemin),
        "taille": len(data),
        "identite": asdict(ident),
        "motif_de_recherche": motif,
        "nb_cartes": len(cartes),
        "nb_cartes_nommees": sum(1 for c in cartes if c.source_nom == "VAGEDCSuite"),
        "nb_cartes_classees": sum(1 for c in cartes if c.source_nom == "classification"),
        "cartes": [dict(asdict(c), adresse_hex=c.hex()) for c in cartes],
    }
    if (ident.famille or "").upper().startswith(("EDC15", "MSA")):
        rapport["checksum"] = verifier_checksum_edc15(data)
    if (ident.famille or "").upper().startswith("ME7"):
        try:
            rapport["cartes_me7_par_motif"] = localiser_me7(data)
        except Exception as e:  # motif inattendu : on n'empêche pas le reste de l'analyse
            rapport["cartes_me7_par_motif"] = {"erreur": str(e)}
    # Base universelle (XDF / RomRaider / EcuFlash / A2L importés)
    try:
        import mapgab_base as B
        if B.BASE.exists():
            cx = B.connexion()
            corr = B.chercher(data, cx)
            rapport["definitions_correspondantes"] = corr
            if corr and not ident.famille:
                rapport["identite"]["fabricant"] = corr[0]["marque"] or None
                rapport["identite"]["famille"] = (corr[0]["calculateur"] or "d'après définition")[:40]
                rapport["identite"]["confiance"] = corr[0]["score"]
                rapport["identite"]["remarques"] = [f"Identifié par la base de définitions ({corr[0]['methode']})."]
            if corr and corr[0]["score"] >= 0.6:
                lignes = B.cartes_de(cx, corr[0]["calib"])
                rapport["cartes_definition"] = [
                    {"nom": l["nom"], "symbole": l["symbole"], "role": l["role"],
                     "role_fr": B.ROLES_FR.get(l["role"], l["role"]), "limiteur": bool(l["limiteur"]),
                     "type": l["type"], "adresse_hex": f"0x{l['adresse']:06X}" if l["adresse"] is not None else None,
                     "nx": l["nx"], "ny": l["ny"], "unite": l["unite"]} for l in lignes]
    except Exception as e:
        rapport["definitions_correspondantes"] = {"erreur": str(e)}
    return rapport


def resume_fr(r: dict) -> str:
    i = r["identite"]
    l = [f"Fichier : {r['fichier']} ({r['taille'] // 1024} Ko)",
         f"Calculateur : {i['fabricant'] or '?'} {i['famille'] or 'inconnu'} "
         f"(confiance {i['confiance']:.2f}, {i['carburant'] or 'carburant ?'}, boutisme {i['boutisme'] or '?'})"]
    if i["numero_bosch"]:
        l.append(f"N° Bosch : {i['numero_bosch']}")
    if i["logiciel"]:
        l.append(f"Logiciel : {i['logiciel']}")
    if i["reference_constructeur"]:
        l.append(f"Réf. constructeur : {i['reference_constructeur']}")
    if i["chaine_famille"]:
        l.append(f"Chaîne famille : {i['chaine_famille'][:60]}")
    if i["vehicule"]:
        v = i["vehicule"]
        l.append("Véhicule (base VAGEDCSuite) : " + " ".join(
            str(v[k]) for k in ("carMake", "carType", "engineType") if v.get(k)))
    if i["moteur"]:
        m = i["moteur"]
        l.append(f"Moteur d'origine : {m.get('hp', '?')} ch / {m.get('tq', '?')} Nm "
                 f"{m.get('injection', '')}".rstrip())
    for rq in i["remarques"]:
        l.append("⚠ " + rq)
    l.append(f"Cartes : {r['nb_cartes']} trouvées ({r['motif_de_recherche']}), "
             f"{r['nb_cartes_nommees']} nommées, {r['nb_cartes_classees']} classées par forme")
    for c in r["cartes"]:
        if c["source_nom"] == "VAGEDCSuite":
            l.append(f"  {c['adresse_hex']}  {c['nx']}x{c['ny']}  {c['nom']}")
    if "checksum" in r:
        l.append(f"Checksum EDC15 : {r['checksum']['statut']}")
    me7 = r.get("cartes_me7_par_motif")
    if isinstance(me7, list) and me7:
        l.append(f"Cartes ME7 localisées par le code : {len(me7)}")
        for c in me7:
            l.append(f"  {c['adresse_hex']}  {c['nx']}x{c['ny']}  {c['symbole']}")
    corr = r.get("definitions_correspondantes")
    if isinstance(corr, list):
        if corr:
            c = corr[0]
            l.append(f"Définition trouvée : {c['marque']} {c['modele']} [{c['rom_id']}] "
                     f"({c['methode']}, score {c['score']}, {c['nb_cartes']} cartes)")
            cd = r.get("cartes_definition") or []
            if cd:
                import collections
                par = collections.Counter(x["role_fr"] for x in cd)
                l.append("  Par rôle : " + ", ".join(f"{k} {v}" for k, v in par.most_common(8)))
                l.append(f"  Limiteurs : {sum(1 for x in cd if x['limiteur'])}")
        else:
            l.append("Aucune définition connue pour ce logiciel dans la base (à compléter avec un XDF/A2L/XML).")
    return "\n".join(l)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    rep = analyser(sys.argv[1])
    if "--json" in sys.argv:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print(resume_fr(rep))
