"""Pont entre MapGab et la base de connaissances universelle (dossier « savoir » à la racine de MapGab).

Tout est automatique et en lecture seule sur les cartos :
  - identification élargie (35 familles, base de n° Bosch → véhicule / moteur / puissance d'origine) ;
  - définitions toutes marques (735 logiciels, 287 000 cartes : XDF, RomRaider, EcuFlash, A2L) appliquées
    d'office quand aucune définition locale n'existe pour le fichier ouvert ;
  - nommage des cartes trouvées automatiquement (règles VAGEDCSuite EDC15/16/17) et cartes ME7 par motifs de code ;
  - vérification du checksum EDC15 (sans correction) ;
  - apprentissage : chaque XDF / A2L / XML RomRaider-EcuFlash vu par MapGab enrichit la base ;
  - contexte et outils pour l'assistant IA.
Si le dossier « savoir » est absent ou abîmé, MapGab continue exactement comme avant (toutes les fonctions
renvoient un résultat vide)."""
import json
import sys
import threading
from pathlib import Path

import numpy as np

SAVOIR = Path(__file__).resolve().parent.parent / "savoir"
_verrou = threading.RLock()
_M = {}


def _mods():
    """Charge mapgab_savoir / mapgab_base / mapgab_import une seule fois (None si indisponibles)."""
    with _verrou:
        if "ok" not in _M:
            try:
                if str(SAVOIR) not in sys.path:
                    sys.path.insert(0, str(SAVOIR))
                from .pc_fichiers import demenager
                demenager()
                import mapgab_savoir as MS
                import mapgab_base as MB
                import mapgab_import as MI
                _M.update(ok=True, MS=MS, MB=MB, MI=MI)
            except Exception as e:  # noqa
                _M.update(ok=False, erreur=str(e))
        return _M if _M.get("ok") else None


def disponible():
    return _mods() is not None


def _cx():
    m = _mods()
    if not m:
        return None
    cx = m["MB"].connexion()
    cx.execute("CREATE TABLE IF NOT EXISTS importes(chemin TEXT PRIMARY KEY, mtime REAL, nb INTEGER)")
    return cx


def preparer(log=print):
    """Au démarrage (en arrière-plan) : décompresse la base si besoin et annonce son contenu."""
    m = _mods()
    if not m:
        log(f"Base universelle indisponible ({_M.get('erreur', 'dossier savoir absent')})")
        return
    try:
        s = m["MB"].stats(_cx())
        log(f"Base universelle prête : {s['calibrations']} logiciels, {s['cartes']} cartes définies "
            f"({', '.join(f'{k} {v}' for k, v in list(s['par_marque'].items())[:6])})")
    except Exception as e:  # noqa
        log(f"Base universelle : {e}")


# ---------------------------------------------------------------------------
# Identification
# ---------------------------------------------------------------------------
def identifier(data: bytes) -> dict:
    m = _mods()
    if not m:
        return {}
    try:
        i = m["MS"].identifier(data)
    except Exception:  # noqa
        return {}
    r = {"famille": i.famille, "fabricant": i.fabricant, "confiance": i.confiance, "carburant": i.carburant,
         "boutisme": i.boutisme, "numero_bosch": i.numero_bosch, "logiciel": i.logiciel,
         "reference": i.reference_constructeur, "chaine_famille": i.chaine_famille, "remarques": i.remarques}
    if i.vehicule:
        r["vehicule"] = i.vehicule
    if i.moteur:
        r["moteur"] = i.moteur
    return r


def texte_identite(u: dict) -> str:
    if not u or not u.get("famille"):
        return ""
    t = f"{u.get('fabricant') or ''} {u['famille']}".strip()
    if u.get("numero_bosch"):
        t += f", n° {u['numero_bosch']}"
    v = u.get("vehicule") or {}
    if v:
        t += " — " + " ".join(str(v[k]) for k in ("carMake", "carType", "engineType") if v.get(k))
    mo = u.get("moteur") or {}
    if mo.get("hp"):
        t += f" ({mo['hp']} ch" + (f" / {mo['tq']} Nm" if mo.get("tq") else "") + " d'origine)"
    return t


# ---------------------------------------------------------------------------
# Définitions de la base → cartes MapGab
# ---------------------------------------------------------------------------
_ROLES_MAPGAB = {   # rôle de la base (cartes 3D) -> rôle du profil MapGab, quand le nom ne suffit pas
    ("couple", True): "limiteur_couple",
    ("turbo_suralimentation", True): "turbo_max",
    ("turbo_suralimentation", False): "consigne_turbo",
    ("papillon_pedale", False): "demande_conducteur",
}


def _dtype(bits, signe, flottant, boutisme):
    o = "<" if boutisme == "little" else ">"
    if flottant and bits == 32:
        return np.dtype(o + "f4")
    return np.dtype(o + ("i" if signe else "u") + str(max(1, bits // 8)))


def _conv(MB, eq):
    if not eq or eq.strip().lower() == "x":
        return None
    if MB.appliquer(eq, 1.0) is None:
        return None
    def f(v, _e=eq):
        r = MB.appliquer(_e, float(v))
        return float(v) if r is None else r
    return f


def _axe(MB, data, a, n):
    """-> (valeurs brutes, conversion, unité, position, dtype)"""
    if not a:
        return list(range(n)), None, "", None, None
    if a.get("adresse") is not None and a.get("n"):
        b = MB.lire_brut(data, a["adresse"], a["n"], a["bits"], a["signe"], False, a["boutisme"])
        if b:
            return b, _conv(MB, a.get("equation")), a.get("unite", ""), a["adresse"], \
                _dtype(a["bits"], a["signe"], False, a["boutisme"])
    lab = a.get("valeurs_fixes") or []
    try:
        vals = [float(x) for x in lab]
        if len(vals) == n:
            return vals, None, a.get("unite", ""), None, None
    except (TypeError, ValueError):
        pass
    return list(range(n)), None, a.get("unite", ""), None, None


def definition(data: bytes, log=print):
    """Cherche dans la base une définition qui correspond à la carto.
    -> (liste de CarteDef, nom de la définition, rôles {offset: rôle MapGab}) ou ([], None, {})."""
    m = _mods()
    if not m:
        return [], None, {}
    from . import definitions as DF
    MB = m["MB"]
    try:
        cx = _cx()
        res = MB.chercher(data, cx)
    except Exception as e:  # noqa
        log(f"Base universelle : recherche impossible ({e})")
        return [], None, {}
    if not res or res[0]["score"] < 0.6:
        return [], None, {}
    meilleur = res[0]
    lignes = MB.cartes_de(cx, meilleur["calib"])
    dec = cx.execute("SELECT COALESCE(decalage_adresse,0) FROM calibrations WHERE id=?", (meilleur["calib"],)).fetchone()[0]
    cartes, roles, vus = [], {}, set()
    for l in lignes:
        adr = l["adresse"]
        if adr is None or adr in vus:
            continue
        nx, ny = max(1, l["nx"] or 1), max(1, l["ny"] or 1)
        dt = _dtype(l["bits"], l["signe"], l["flottant"], l["boutisme"])
        if adr < 0 or adr + nx * ny * dt.itemsize > len(data):
            continue
        ax = json.loads(l["axe_x"]) if l["axe_x"] else None
        ay = json.loads(l["axe_y"]) if l["axe_y"] else None
        vx, fx, ux, px, dx = _axe(MB, data, ax, nx)
        vy, fy, uy, py, dy = _axe(MB, data, ay, ny) if ny > 1 else ([], None, "", None, None)
        desc = " — ".join(x for x in (MB.ROLES_FR.get(l["role"], ""), l["symbole"], l["categorie"]) if x)
        try:
            c = DF.CarteDef(l["nom"] or l["symbole"] or f"carte {adr:06X}", desc, adr, adr, nx, ny, dt,
                            "col" if l["ordre_colonnes"] else "row", vx, vy, _conv(MB, l["equation"]), fx, fy,
                            l["unite"] or "", ux, uy, f"BASE {meilleur['source'].upper()}")
        except Exception:  # noqa
            continue
        c.pos_x, c.pos_y, c.dt_x, c.dt_y = px, py, dx, dy
        c.confiance = float(meilleur["score"])
        c.role_universel, c.limiteur = l["role"], bool(l["limiteur"])
        vus.add(adr)
        cartes.append(c)
        if l["type"] == "3D":
            r = _ROLES_MAPGAB.get((l["role"], bool(l["limiteur"])))
            if r:
                roles[adr] = r
    nom = (f"Base universelle : {meilleur['marque']} {meilleur['modele']} [{meilleur['rom_id']}] "
           f"({meilleur['methode']}, score {meilleur['score']})").replace("  ", " ")
    if dec:
        nom += f" — adresses A2L décalées de {dec:#x}"
    return cartes, nom, roles


# ---------------------------------------------------------------------------
# Nommage des cartes trouvées automatiquement, ME7, checksum
# ---------------------------------------------------------------------------
def nommer_auto(data: bytes, ident_u: dict) -> dict:
    """{data_offset: {nom, role, categorie, facteur…}} pour les cartes EDC15/16/17 reconnues par leur forme."""
    m = _mods()
    if not m:
        return {}
    MS = m["MS"]
    try:
        i = MS.identifier(data) if not ident_u else None
        if i is None:
            i = MS.Identite(famille=ident_u.get("famille"), boutisme=ident_u.get("boutisme"),
                            carburant=ident_u.get("carburant"))
        motif, cartes = MS.chercher_cartes(data, i)
        bmw = b"EDC17_CPx2" in data or b"EDC17_C06" in data
        MS.nommer_cartes(data, cartes, motif.split()[0], bmw)
    except Exception:  # noqa
        return {}
    return {c.adresse: {"nom": c.nom.split(" #")[0], "nom_en": c.nom_en, "categorie": c.categorie,
                        "facteur": c.facteur, "axe_x": c.axe_x, "axe_y": c.axe_y, "valeurs": c.valeurs}
            for c in cartes if c.source_nom == "VAGEDCSuite"}


def controles(data: bytes, ident_u: dict) -> list:
    """Messages (texte, type) : checksum EDC15, cartes ME7 retrouvées par le code."""
    m = _mods()
    out = []
    if not m or not ident_u:
        return out
    fam = (ident_u.get("famille") or "").upper()
    try:
        if fam.startswith(("EDC15", "MSA")):
            ck = m["MS"].verifier_checksum_edc15(data)
            if ck["statut"] == "OK":
                out.append(("Checksum EDC15 (TDI41) : correct", "ok"))
            elif ck["statut"] == "À CORRIGER":
                out.append(("Checksum EDC15 (TDI41) : FAUX — à corriger (WinOLS / ECM) avant toute écriture", "danger"))
        if fam.startswith("ME7"):
            r = m["MS"].localiser_me7(data)
            if r:
                out.append((f"ME7 : {len(r)} carte(s) retrouvée(s) par le code ({', '.join(x['symbole'] for x in r[:8])})", "biblio"))
    except Exception:  # noqa
        pass
    return out


# ---------------------------------------------------------------------------
# Apprentissage : XDF / A2L / XML RomRaider-EcuFlash
# ---------------------------------------------------------------------------
EXT = {".xdf", ".a2l", ".xml"}


def est_definition_xml(p: Path) -> bool:
    try:
        if p.suffix.lower() != ".xml" or p.stat().st_size > 30 * 1024 * 1024:
            return False
        t = p.open("rb").read(6000)
    except OSError:
        return False
    return b"<rom" in t or b"XDFFORMAT" in t or b"<scalingbase" in t


def apprendre_definition(chemin, log=print) -> int:
    """Ajoute un fichier (ou dossier) de définitions à la base, une seule fois par version de fichier.
    -> nombre de logiciels ajoutés."""
    m = _mods()
    if not m:
        return 0
    p = Path(chemin)
    if p.is_file() and p.suffix.lower() not in EXT:
        return 0
    if p.is_file() and p.suffix.lower() == ".xml" and not est_definition_xml(p):
        return 0
    try:
        mt = p.stat().st_mtime
    except OSError:
        return 0
    with _verrou:
        cx = _cx()
        row = cx.execute("SELECT mtime FROM importes WHERE chemin=?", (str(p),)).fetchone()
        if row and abs(row[0] - mt) < 1:
            return 0
        n = 0
        try:
            if p.is_file() and p.suffix.lower() == ".xml":
                # RomRaider / EcuFlash : les ROM héritent de « bases » rangées à côté → on lit le dossier parent entier
                racine = p.parent.parent if p.parent.parent.exists() else p.parent
                xmls = [f for f in racine.rglob("*.xml") if est_definition_xml(f)][:4000]
                cals = m["MI"].lire_roms_xml(xmls, "ecuflash" if b"<include>" in p.read_bytes()[:20000] else "romraider")
                cals = [c for c in cals if Path(c.fichier) == p] or cals[:0]
            else:
                cals = m["MI"].importer(p)
            for c in cals:
                if m["MB"].ajouter(cx, c):
                    n += 1
            cx.execute("INSERT OR REPLACE INTO importes VALUES(?,?,?)", (str(p), mt, n))
            cx.commit()
        except Exception as e:  # noqa
            log(f"Base universelle : {p.name} non importé ({e})")
            return 0
    if n:
        log(f"Base universelle : {p.name} appris ({n} logiciel(s) ajouté(s))")
    return n


def apprendre_dossier(dossier, log=print) -> int:
    d = Path(dossier)
    if not d.exists():
        return 0
    n = 0
    for f in d.rglob("*"):
        if f.is_file() and f.suffix.lower() in EXT:
            n += apprendre_definition(f, log)
    return n


REPRISE_F = Path(__file__).resolve().parent.parent / "bibliotheque" / "universel_reprise.json"


def reprise_bibliotheque(log=print):
    """Une seule fois : importe dans la base universelle toutes les définitions (XDF, A2L) que la bibliothèque
    avait déjà apprises avant son intégration. Reprend où elle s'était arrêtée si MapGab est fermé en cours."""
    if REPRISE_F.exists() or not _mods():
        return
    import time
    from . import biblio
    try:
        db = biblio._db()
        chemins = [r[0] for r in db.execute("SELECT chemin FROM descripteurs")]
        db.close()
    except Exception as e:  # noqa
        log(f"Base universelle : reprise de la bibliothèque impossible ({e})")
        return
    chemins = [c for c in chemins if Path(c).suffix.lower() in (".xdf", ".a2l")]
    if not chemins:
        REPRISE_F.write_text(json.dumps({"fait": True, "definitions": 0}), encoding="utf-8")
        return
    log(f"Base universelle : import des {len(chemins)} définitions déjà connues de la bibliothèque (une seule fois)…")
    n = lus = 0
    t0 = time.time()
    for c in chemins:
        while biblio.PAUSE.is_set():          # tu travailles sur une carto : on attend
            time.sleep(5)
        p = Path(c)
        if p.exists():
            n += apprendre_definition(p, lambda t: None)
            lus += 1
        time.sleep(0.02)
    REPRISE_F.write_text(json.dumps({"fait": True, "definitions": lus, "logiciels_ajoutes": n,
                                     "duree_s": round(time.time() - t0)}), encoding="utf-8")
    log(f"Base universelle : reprise terminée — {lus} définitions lues, {n} logiciel(s) ajouté(s) "
        f"en {round(time.time() - t0)} s")


# ---------------------------------------------------------------------------
# Assistant IA
# ---------------------------------------------------------------------------
def contexte(S) -> str:
    """Une ligne pour l'IA : ce que la base universelle sait du fichier ouvert."""
    u = (S.ident or {}).get("universel") or {}
    t = texte_identite(u)
    out = f" — base universelle : {t}" if t else ""
    if S.def_nom and S.def_nom.startswith("Base universelle"):
        lim = sum(1 for c in S.defs if getattr(c, "limiteur", False))
        out += f" — définition appliquée : {S.def_nom} ({len(S.defs)} cartes dont {lim} limiteurs)"
    return out


def outils(S):
    """Outils supplémentaires pour l'assistant (même format que serveur._outils)."""
    def cartes_par_role(role: str = ""):
        if S.base is None:
            return {"erreur": "aucun fichier ouvert"}
        sel = [c for c in S.defs if getattr(c, "role_universel", None)]
        if role:
            sel = [c for c in sel if role.lower() in (c.role_universel or "") or role.lower() in c.nom.lower()]
        return [{"offset": f"0x{c.offset:06X}", "nom": c.nom, "role": c.role_universel, "limiteur": c.limiteur,
                 "taille": f"{c.nx}x{c.ny}", "unite": c.unite} for c in sel[:80]]

    def definitions_candidates():
        m = _mods()
        if not m or S.base is None:
            return []
        return m["MB"].chercher(bytes(S.base), _cx())

    def stats():
        m = _mods()
        return m["MB"].stats(_cx()) if m else {"erreur": "base indisponible"}

    def apprendre(chemin: str):
        return {"logiciels_ajoutes": apprendre_definition(chemin)}

    return {
        "base_universelle_cartes": (cartes_par_role,
                                    "Cartes de la définition toutes marques appliquée au fichier ouvert, filtrables par rôle "
                                    "(turbo_suralimentation, injection_carburant, avance_allumage, couple, charge_air, "
                                    "richesse_lambda, cliquetis, limiteur_regime, limiteur_vitesse, papillon_pedale, egr…)",
                                    {"role": "string"}),
        "base_universelle_definitions": (definitions_candidates,
                                         "Définitions de la base universelle qui correspondent à la carto ouverte (méthode, score)", {}),
        "base_universelle_stats": (stats, "Contenu de la base universelle : logiciels et cartes par marque, source et rôle", {}),
        "base_universelle_apprendre": (apprendre,
                                       "Ajoute à la base universelle un fichier ou un dossier de définitions (XDF, A2L, XML "
                                       "RomRaider/EcuFlash) : chemin complet", {"chemin": "string"}),
    }
