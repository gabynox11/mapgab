"""Comparaison ori/modifié, concordances entre fichiers, bibliothèque de paires."""
import json
from pathlib import Path
import numpy as np
from .maps import trouver_cartes, Carte
from .detect import identifier

BIB = Path(__file__).resolve().parent.parent / "bibliotheque" / "concordances.json"


# ---------- Comparaison ----------
def zones_modifiees(a: bytes, b: bytes, ecart=16):
    n = min(len(a), len(b))
    x = np.frombuffer(a[:n], np.uint8) != np.frombuffer(b[:n], np.uint8)
    idx = np.flatnonzero(x)
    zones = []
    if idx.size:
        deb = prec = int(idx[0])
        for k in idx[1:]:
            k = int(k)
            if k - prec > ecart:
                zones.append((deb, prec + 1))
                deb = k
            prec = k
        zones.append((deb, prec + 1))
    return zones


def comparer(path_ori: str, path_mod: str) -> dict:
    a, b = Path(path_ori).read_bytes(), Path(path_mod).read_bytes()
    zones = zones_modifiees(a, b)
    cartes = trouver_cartes(a, courbes=True)
    modifs = []
    hors_carte = []
    for z0, z1 in zones:
        c = next((c for c in cartes if c.data_offset <= z0 < c.fin or z0 <= c.data_offset < z1), None)
        if c is None:
            hors_carte.append({"debut": hex(z0), "fin": hex(z1), "nb_octets": z1 - z0})
            continue
        if any(m["nom"] == c.nom for m in modifs):
            continue
        o, m = c.lire(a).astype(float), c.lire(b).astype(float)
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.where(o > 0, m / o, 1.0)
        chg = o != m
        modifs.append({**c.resume(), "cellules_modifiees": int(chg.sum()),
                       "gain_moyen_%": round((r[chg].mean() - 1) * 100, 1) if chg.any() else 0,
                       "gain_max_%": round((r.max() - 1) * 100, 1),
                       "max_ori": int(o.max()), "max_mod": int(m.max())})
    return {"taille_identique": len(a) == len(b), "nb_zones": len(zones),
            "cartes_modifiees": modifs, "zones_hors_carte": hors_carte[:50],
            "note": "Zones hors carte = souvent checksums, n° de version ou cartes non détectées."}


# ---------- Concordances ----------
def _sim(u, v):
    u, v = np.asarray(u, float), np.asarray(v, float)
    if u.shape != v.shape:
        return 0.0
    if u.std() == 0 or v.std() == 0:
        return 1.0 if np.allclose(u, v) else 0.0
    return float(np.corrcoef(u.ravel(), v.ravel())[0, 1])


def chercher_concordance(modele: dict, data: bytes, cartes=None, seuil=0.9):
    """modele : dict avec nx, ny, axe_x, axe_y, ori (liste 2D). Renvoie les cartes du fichier cible qui correspondent."""
    cartes = cartes if cartes is not None else trouver_cartes(data)
    out = []
    for c in cartes:
        if (c.nx, c.ny) != (modele["nx"], modele["ny"]):
            continue
        sx = _sim(c.axe_x, modele["axe_x"])
        sy = _sim(c.axe_y, modele["axe_y"]) if c.ny > 1 else 1.0
        sd = _sim(c.lire(data), modele["ori"])
        axes_ident = list(c.axe_x) == list(modele["axe_x"]) and list(c.axe_y) == list(modele["axe_y"])
        score = 0.35 * sx + 0.25 * sy + 0.4 * sd + (0.05 if axes_ident else 0)
        if score >= seuil:
            out.append({"carte": c, "score": round(min(score, 1.0), 3), "axes_identiques": axes_ident})
    return sorted(out, key=lambda x: -x["score"])


# ---------- Bibliothèque (apprentissage par paires ori/modifié) ----------
def _charger_bib():
    return json.loads(BIB.read_text(encoding="utf-8")) if BIB.exists() else {"paires": []}


def apprendre_paire(path_ori: str, path_mod: str, etiquette: str, stage: str = "1") -> dict:
    """Enregistre les cartes modifiées d'une paire ori/modifié (tes propres fichiers validés)."""
    a, b = Path(path_ori).read_bytes(), Path(path_mod).read_bytes()
    cartes = trouver_cartes(a, courbes=True)
    zones = zones_modifiees(a, b)
    entrees = []
    for c in cartes:
        if not any(c.data_offset <= z0 < c.fin or z0 <= c.data_offset < z1 for z0, z1 in zones):
            continue
        o, m = c.lire(a), c.lire(b)
        if np.array_equal(o, m):
            continue
        entrees.append({"nom": c.nom, "categorie": c.categorie, "nx": c.nx, "ny": c.ny, "endian": c.endian,
                        "axe_x": list(c.axe_x), "axe_y": list(c.axe_y),
                        "ori": o.tolist(), "mod": m.tolist()})
    bib = _charger_bib()
    bib["paires"].append({"etiquette": etiquette, "stage": stage, "ecu": identifier(path_ori)["verdict"],
                          "taille": len(a), "cartes": entrees})
    BIB.parent.mkdir(parents=True, exist_ok=True)
    BIB.write_text(json.dumps(bib, ensure_ascii=False), encoding="utf-8")
    return {"etiquette": etiquette, "cartes_apprises": len(entrees)}


def lister_bib():
    return [{"etiquette": p["etiquette"], "stage": p["stage"], "ecu": p["ecu"], "cartes": len(p["cartes"])}
            for p in _charger_bib()["paires"]]


def proposer_depuis_bib(path_cible: str, etiquette: str = None, seuil=0.9) -> list:
    """Cherche dans le fichier cible les cartes correspondant à celles apprises, et propose le même ratio cellule par cellule."""
    data = Path(path_cible).read_bytes()
    cartes = trouver_cartes(data)
    props = []
    for p in _charger_bib()["paires"]:
        if etiquette and p["etiquette"] != etiquette:
            continue
        for e in p["cartes"]:
            for h in chercher_concordance(e, data, cartes, seuil)[:1]:
                c = h["carte"]
                o, m = np.array(e["ori"], float), np.array(e["mod"], float)
                with np.errstate(divide="ignore", invalid="ignore"):
                    ratio = np.where(o > 0, m / o, 1.0)
                props.append({"source": p["etiquette"], "carte_source": e["nom"], "cible": c.nom,
                              "offset_cible": hex(c.data_offset), "score": h["score"],
                              "axes_identiques": h["axes_identiques"],
                              "gain_moyen_%": round((ratio[ratio != 1].mean() - 1) * 100, 1) if (ratio != 1).any() else 0,
                              "_ratio": ratio.tolist(), "_carte": c})
    return props
