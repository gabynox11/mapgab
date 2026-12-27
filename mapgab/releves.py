"""Relevés WinOLS / ECM déjà faits pour le même logiciel : réutilisés au lieu de relancer une VM pendant 10 à 20 minutes.

Deux cartos du même logiciel ont leurs cartes aux mêmes adresses, modifiées ou non. Rien n'est pris sur parole : un relevé
n'est repris que si ses adresses tombent sur les cartes réellement détectées dans le fichier ouvert. Mesuré sur de vrais
fichiers : 0,81 à 1,00 pour le bon logiciel, 0,03 au plus pour un autre logiciel ou un relevé mal lu."""
import json
import re
from pathlib import Path

ACCORD_MINI = 0.7
MINI_CARTES = {"winols": 60, "demo": 60, "ecm": 8}


def _lire(f):
    try:
        d = json.loads(Path(f).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else {"attendu": 0, "cartes": d} if isinstance(d, list) else None


def accord(liste, cartes):
    """Part des adresses du relevé qui sont celles d'une carte détectée dans le fichier ouvert."""
    adr = {c.data_offset for c in cartes} | {c.offset for c in cartes}
    utiles = [x["adresse"] for x in liste if isinstance(x, dict) and x.get("adresse", 0) > 0x1000]
    return (sum(a in adr for a in utiles) / len(utiles) if utiles else 0.0), len(utiles)


def _fichiers(dossier, sw, outil):
    if not re.fullmatch(r"[\w.-]{6,80}", str(sw or "")) or str(sw).startswith("f_"):
        return []                                    # logiciel non identifié : rien n'est rapproché
    fin = r"(_[0-9a-f]{12})?" + ("__demo" if outil == "demo" else "") + r"\.json"
    return [f for f in Path(dossier).glob(f"{sw}*.json") if re.fullmatch(re.escape(str(sw)) + fin, f.name)]


def chercher(dossier, sw, outil, cartes, sauf=""):
    """Meilleur relevé du même logiciel, vérifié sur le fichier ouvert : {cartes, attendu, fichier, accord} ou None."""
    bons, partiels = [], []
    for f in _fichiers(dossier, sw, outil):
        d = _lire(f)
        if f.stem == sauf or not d or d.get("copie_de") or not d.get("cartes"):
            continue
        l, attendu = d["cartes"], d.get("attendu") or 0
        if any(isinstance(x, dict) and x.get("voisin") for x in l):
            continue                                 # driver d'un autre logiciel : simple hypothèse, pas réutilisée
        a, n = accord(l, cartes)
        if n >= MINI_CARTES[outil] and a >= ACCORD_MINI:
            # incomplet = relevé peut-être interrompu ; complet connu d'abord, puis ancien format sans nombre attendu
            entier = not attendu or len(l) >= 0.9 * attendu
            (bons if entier else partiels).append((bool(attendu), round(a, 3), n, f.stem, d))
    # deux relevés partiels faits séparément qui disent la même chose : l'outil n'en montre pas plus, ce n'est pas un raté
    for i, x in enumerate(partiels):
        A = {c["adresse"] for c in x[4]["cartes"]}
        for y in partiels[:i] + partiels[i + 1:]:
            B = {c["adresse"] for c in y[4]["cartes"]}
            if len(A & B) >= 0.95 * max(len(A), len(B)):
                bons.append((False, *x[1:4], {**x[4], "attendu": len(x[4]["cartes"])}))
                break
    if not bons:
        return None
    _, a, _, nom, d = max(bons, key=lambda x: x[:4])
    return {"cartes": d["cartes"], "attendu": d.get("attendu") or len(d["cartes"]), "fichier": nom, "accord": a}


def essais_vides(dossier, sw, outil="ecm"):
    """Combien de fichiers de ce logiciel ont déjà été ouverts sans aucun résultat."""
    return sum(1 for f in _fichiers(dossier, sw, outil) if re.search(r"_[0-9a-f]{12}(__demo)?$", f.stem)
               and (_lire(f) or {}).get("cartes") == [])


def duree(s):
    s = int(round(s))
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60:02d}"
