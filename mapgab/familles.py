"""Profils de familles de calculateurs : un fichier de description par famille (communaute/familles/*.json)
au lieu de code propre à chaque marque.

Chaque profil dit :
  - comment chercher les cartes (formats 16 bits classiques, 8 bits, virgule flottante, axes partagés, ordre des
    octets) ;
  - comment le calculateur protège sa flash (type de checksum / signature). C'est INFORMATIF : MapGab ne
    recalcule jamais un checksum, c'est l'outil de lecture/écriture qui le fait ;
  - les plages de valeurs physiques plausibles (contrôles de cohérence) ;
  - si les lectures arrivent souvent cryptées.
Tes propres profils (ou corrections) : bibliotheque/familles_locales/*.json, même format ; ils passent avant.
"""
import json
import re
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DOSSIERS = [RACINE / "bibliotheque" / "familles_locales", RACINE / "communaute" / "familles"]
FORMAT = "mapgab-famille/1"
_CACHE = {}


def tous() -> dict:
    """{nom de famille: profil}. Relu si un fichier change. Un fichier illisible est ignoré."""
    fichiers = [f for d in DOSSIERS if d.exists() for f in sorted(d.glob("*.json"))]
    cle = tuple((str(f), f.stat().st_mtime) for f in fichiers)
    if _CACHE.get("cle") == cle:
        return _CACHE["profils"]
    profils = {}
    for f in reversed(fichiers):               # communaute d'abord, puis le local écrase
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa
            continue
        if d.get("format") != FORMAT or not d.get("famille"):
            continue
        profils[d["famille"]] = d
    _CACHE.update(cle=cle, profils=profils)
    return profils


def profil(famille: str):
    """Profil d'une famille à partir d'un texte comme « EDC16C39 », « Bosch MED17.3.1 », « SID803A »."""
    if not famille:
        return None
    p = tous()
    t = famille.upper().replace(" ", "")
    meilleur, lg = None, 0
    for nom, d in p.items():
        for motif in [nom, *(d.get("alias") or [])]:
            m = motif.upper().replace(" ", "")
            if m and m in t and len(m) > lg:
                meilleur, lg = d, len(m)
    return meilleur


def famille_du_fichier(data: bytes) -> str:
    """Famille lue dans le fichier (signatures), sans le reste de l'identification."""
    try:
        from . import detect
        for motif, fam, cons, _m in detect.signatures()["familles"]:
            m = motif.search(data)
            if m:
                return f'{fam} {m.group().decode("ascii", "ignore")}'      # ex. « EDC16 EDC16C39 »
    except Exception:  # noqa
        pass
    return ""


def recherche(famille, data: bytes = None) -> dict:
    """Réglages de recherche de cartes pour cette famille ({} si inconnue : formats classiques seulement)."""
    if not famille and data is not None:
        famille = famille_du_fichier(data)
    d = profil(famille or "")
    return dict(d.get("cartes") or {}) if d else {}


def resume(famille: str) -> str:
    """Une phrase pour le journal à l'ouverture."""
    d = profil(famille)
    if not d:
        return ""
    c, k = d.get("cartes") or {}, d.get("checksum") or {}
    fmt = ["16 bits"] if c.get("formats_16", True) else []
    if c.get("octets_8"):
        fmt.append("8 bits")
    if c.get("flottants"):
        fmt.append("virgule flottante")
    if c.get("axes_partages"):
        fmt.append("une partie à axes partagés (invisibles sans définition : charge un A2L/DAMOS ou passe par ECM/WinOLS)")
    t = f"Profil de famille {d['famille']} ({d.get('constructeur', '?')}) : cartes {', '.join(fmt)}"
    if k.get("type"):
        t += f" ; protection : {k['type']}"
    if d.get("crypte_souvent"):
        t += " ; lectures souvent cryptées"
    return t


def controle_plage(famille: str, grandeur: str, valeur: float):
    """None si pas de plage connue, sinon True/False (valeur physique dans la plage plausible)."""
    d = profil(famille)
    pl = ((d or {}).get("plages") or {}).get(grandeur)
    if not pl:
        return None
    return pl[0] <= valeur <= pl[1]
