"""Identification du calculateur à partir d'un fichier .bin (lecture seule)."""
import re
from pathlib import Path

# Signatures : communaute/signatures.json (publié avec MapGab, enrichi par la communauté)
# + bibliotheque/signatures_locales.json (les tiennes, même format). Repli sur une liste minimale si absent.
RACINE = Path(__file__).resolve().parent.parent
FICHIERS_SIG = [RACINE / "communaute" / "signatures.json", RACINE / "bibliotheque" / "signatures_locales.json"]
_SECOURS = [(rb"EDC1[5-7]C\d{1,2}", "EDC", "Bosch"), (rb"MED17\.\d", "MED17", "Bosch"), (rb"ME7\.\d", "ME7", "Bosch"),
            (rb"SID\d{3}", "SID", "Siemens/Continental"), (rb"PCR2\.1", "PCR2.1", "Siemens/Continental")]
_CACHE = {}


def motif_sur(m) -> bool:
    """Motif court et sans quantificateur imbriqué (même règle que le relais) : un motif partagé ne peut pas
    bloquer MapGab."""
    if not isinstance(m, str) or not 3 <= len(m) <= 80:
        return False
    if re.search(r"\([^)]*[+*][^)]*\)\s*[+*{]", m) or re.search(r"\.\*|\.\+", m) or re.search(r"\\[1-9]", m):
        return False
    try:
        re.compile(m)
    except re.error:
        return False
    return True


def _fichiers_sig():
    """Liste commune, contributions de la communauté (communaute/signatures/*.json), puis les tiennes."""
    contrib = sorted((RACINE / "communaute" / "signatures").glob("*.json"))
    return [FICHIERS_SIG[0], *contrib, FICHIERS_SIG[1]]


def signatures():
    """{"familles": [(regex compilée, famille, constructeur, motif)], "refs": [(regex, marque, clé)]} — relu si un
    fichier change. Un motif invalide est ignoré (jamais d'erreur)."""
    import json
    import os
    fichiers = _fichiers_sig()
    cle = tuple((str(f), os.path.getmtime(f)) for f in fichiers if f.exists())
    if _CACHE.get("cle") == cle:
        return _CACHE["sig"]
    fam, refs, vus = [], [], set()
    for f in fichiers:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa
            continue
        for e in d.get("familles") or []:
            m = str(e.get("motif", ""))
            if not m or m in vus or (f != FICHIERS_SIG[0] and not motif_sur(m)):
                continue
            try:
                fam.append((re.compile(m.encode("ascii")), str(e.get("famille", "?")), str(e.get("constructeur", "?")), m))
                vus.add(m)
            except (re.error, UnicodeEncodeError):
                pass
        for e in d.get("refs") or []:
            m = str(e.get("motif", ""))
            if not m or m in vus or (f != FICHIERS_SIG[0] and not motif_sur(m)):
                continue
            try:
                refs.append((re.compile(m.encode("ascii")), str(e.get("marque", "?")), str(e.get("cle", ""))))
                vus.add(m)
            except (re.error, UnicodeEncodeError):
                pass
    if not fam:
        fam = [(re.compile(m), f_, c, m.decode()) for m, f_, c in _SECOURS]
    _CACHE.update(cle=cle, sig={"familles": fam, "refs": refs})
    return _CACHE["sig"]


SIGNATURES = [(r.pattern, f, c) for r, f, c, _ in signatures()["familles"]]     # compatibilité

TAILLES = {
    0x40000: "256 Ko (EDC15 / ME7 / petite flash)",
    0x80000: "512 Ko (EDC16 / MJD / PCR2.1 partiel)",
    0x100000: "1 Mo (EDC16 C3x / EDC17 partiel)",
    0x180000: "1,5 Mo",
    0x200000: "2 Mo (EDC17 / MED17 / PCR2.1 complet)",
    0x400000: "4 Mo (EDC17 CP / MD1)",
}


def _strings(data: bytes, mini=6):
    return [m.group().decode("ascii", "ignore") for m in re.finditer(rb"[\x20-\x7e]{%d,}" % mini, data)]


def identifier(path: str, data: bytes = None) -> dict:
    if data is None:
        from .formats import lire
        data = lire(path)[0]
    res = {"fichier": Path(path).name, "taille": len(data),
           "taille_info": TAILLES.get(len(data), "taille non standard (lecture partielle ? data seule ?)"),
           "familles": [], "materiel_bosch": [], "logiciel_bosch": [], "refs_constructeur": [], "chaines_utiles": []}
    sig = signatures()
    vus = set()
    for motif, fam, cons, _m in sig["familles"]:
        for m in motif.finditer(data):
            k = (fam, m.group().decode("ascii", "ignore"))
            if k not in vus:
                vus.add(k)
                res["familles"].append({"famille": fam, "constructeur": cons, "texte": k[1], "offset": hex(m.start())})
            if len(vus) > 60:
                break
    bosch = {"materiel_bosch": set(), "logiciel_bosch": set()}
    refs, marques = set(), []
    for motif, marque, cle in sig["refs"]:
        for m in motif.finditer(data):
            t = m.group().decode("ascii", "ignore")
            if len(set(t.replace(" ", "").replace("-", ""))) < 4:      # 55554444 : des données, pas un numéro
                continue
            if cle in bosch:
                bosch[cle].add(t)
            elif t not in refs and len(refs) < 40:
                refs.add(t)
                marques.append({"ref": t, "marque": marque, "offset": hex(m.start())})
    res["materiel_bosch"] = sorted(bosch["materiel_bosch"])
    res["logiciel_bosch"] = sorted(bosch["logiciel_bosch"])
    res["refs_constructeur"] = sorted(refs)[:20]
    res["refs_marques"] = marques[:20]
    cpt = {}
    for r_ in marques:
        cpt[r_["marque"]] = cpt.get(r_["marque"], 0) + 1
    res["marque_probable"] = max(cpt, key=cpt.get) if cpt else ""
    utiles = [s for s in _strings(data) if re.search(r"EDC|MED|MD1|MG1|PCR|SID|SIMOS|MJD|IAW|DCM|DELPHI|DENSO|0281|0261|1037|5WS|5WK|ECU|DIESEL|TDI|JTD|HDI|DCI|CDTI", s, re.I)]
    res["chaines_utiles"] = utiles[:25]
    # Verdict
    if res["familles"]:
        res["verdict"] = f'{res["familles"][0]["constructeur"]} {res["familles"][0]["texte"]}'
    else:
        from .biblio import ecu_de
        fam = ecu_de(data, path)
        if fam != "inconnu":
            res["verdict"] = fam + (" (déduit du n° de pièce / matériel ou du dossier)")
        elif res["materiel_bosch"]:
            res["verdict"] = "Bosch (n° matériel 0281 trouvé, famille non lisible)"
        else:
            res["verdict"] = "Inconnu — fichier crypté/compressé ou zone data seule"
    # Fichier crypté / compressé ? (entropie par zones : voir chiffrement.py)
    from . import chiffrement
    ch = chiffrement.analyser(data)
    res["chiffrement"] = ch
    res["entropie"] = ch.get("entropie_max", 0.0)
    if ch["statut"] != "clair":
        res["alerte"] = ch["message"]
        if ch["statut"] == "crypte" and not res["familles"] and not res["materiel_bosch"]:
            res["verdict"] = "Fichier crypté ou compressé : lecture à refaire en clair (décryptée) avec l'outil"
    return res
