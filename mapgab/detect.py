"""Identification du calculateur à partir d'un fichier .bin (lecture seule)."""
import re
from pathlib import Path

SIGNATURES = [
    # (motif regex sur octets, famille, constructeur)
    (rb"EDC17C\d{2}", "EDC17", "Bosch"),
    (rb"EDC17CP\d{2}", "EDC17", "Bosch"),
    (rb"EDC16C\d{1,2}", "EDC16", "Bosch"),
    (rb"EDC16U\d{1,2}", "EDC16", "Bosch"),
    (rb"EDC15[CPV]\d{0,2}", "EDC15", "Bosch"),
    (rb"MED17\.\d", "MED17", "Bosch"),
    (rb"ME7\.\d", "ME7", "Bosch"),
    (rb"MD1C[SP]\d{3}", "MD1", "Bosch"),
    (rb"PCR2\.1", "PCR2.1", "Siemens/Continental"),
    (rb"SID\d{3}", "SID", "Siemens/Continental"),
    (rb"SIMOS\d{1,2}", "SIMOS", "Siemens/Continental"),
    (rb"5WS\d{5}", "Siemens/Conti (n° 5WS)", "Siemens/Continental"),
    (rb"MJD\s?6[FJO]\d", "MJD", "Magneti Marelli"),
    (rb"MJ\s?8F\d", "MJ8F", "Magneti Marelli"),
    (rb"IAW\s?\w{2,4}", "IAW", "Magneti Marelli"),
    (rb"DCM\d\.\d", "DCM", "Delphi"),
]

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
    vus = set()
    for motif, fam, cons in SIGNATURES:
        for m in re.finditer(motif, data):
            k = (fam, m.group().decode("ascii", "ignore"))
            if k not in vus:
                vus.add(k)
                res["familles"].append({"famille": fam, "constructeur": cons, "texte": k[1], "offset": hex(m.start())})
    res["materiel_bosch"] = sorted({m.group().decode() for m in re.finditer(rb"0281\d{6}", data)})
    res["logiciel_bosch"] = sorted({m.group().decode() for m in re.finditer(rb"1037\d{6}", data)})
    # Références FIAT/Alfa/Lancia (55xxxxxx / 51xxxxxx), VAG (03L906..., 03G906...)
    refs = set(m.group().decode() for m in re.finditer(rb"5[15]\d{6}", data))
    refs |= set(m.group().decode() for m in re.finditer(rb"0[0-9][A-Z]9\d{5}[A-Z]{0,2}", data))
    res["refs_constructeur"] = sorted(refs)[:20]
    utiles = [s for s in _strings(data) if re.search(r"EDC|MED|PCR|SID|MJD|0281|1037|5WS|ECU|DIESEL|TDI|JTD", s)]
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
    # Entropie grossière : fichier crypté ?
    import math
    from collections import Counter
    c = Counter(data)
    n = sum(c.values())
    ent = -sum(v / n * math.log2(v / n) for v in c.values())
    res["entropie"] = round(abs(ent), 2)
    if ent > 7.8:
        res["alerte"] = "Entropie très élevée : fichier probablement crypté/compressé (lecture outil ?)"
    return res
