"""Base ouverte de véhicules hors ligne (gor3a/vehicle-makes-models, données sous licence ODbL 1.0,
voir donnees/vehicules/LICENSE-DATA) : marques, modèles, générations, moteurs (cylindrée, ch, Nm, années).
Elle contient des erreurs : c'est une source parmi d'autres, recoupée avec Internet avant de remplir un profil."""
import csv
import re
import unicodedata
from collections import Counter
from pathlib import Path

FICHIER = Path(__file__).resolve().parent.parent / "donnees" / "vehicules" / "engines.csv"
_LIGNES = []
ALIAS = {"VW": "VOLKSWAGEN", "ALFA": "ALFA ROMEO", "MERCEDES": "MERCEDES-BENZ"}
CARBU = {"diesel": "diesel", "essence": "gasoline"}


def _sans_accent(t):
    """« Škoda » et « Citroën » de la base = « SKODA » et « CITROEN » de MapGab."""
    return "".join(c for c in unicodedata.normalize("NFD", t or "") if not unicodedata.combining(c)).upper().strip()


def _charger():
    if not _LIGNES and FICHIER.exists():
        with FICHIER.open(encoding="utf-8", newline="") as f:
            _LIGNES.extend(csv.DictReader(f))
        for r in _LIGNES:
            r["_marque"], m = _sans_accent(r["make"]), _sans_accent(r["model"])
            r["_modele"] = m[len(r["_marque"]) + 1:] if m.startswith(r["_marque"] + " ") else m      # « SKODA Fabia » -> « FABIA »
    return _LIGNES


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def versions(marque, modele="", cylindree=None, puissance=None, carburant=None, annee=None):
    """Moteurs de la base qui collent au véhicule (tolérances : ±60 cm³, ±4 ch)."""
    marque = _sans_accent(marque)
    marque = ALIAS.get(marque, marque)
    mod = re.sub(r"\s+", " ", _sans_accent(modele))
    out = []
    for r in _charger():
        if r["_marque"] != marque:
            continue
        if mod and not (r["_modele"] == mod or r["_modele"].startswith(mod + " ")):
            continue
        fuel = (r["fuel_type"] or "").lower()
        if carburant in CARBU and CARBU[carburant] not in fuel:
            continue
        cc, ch = _num(r["displacement_cc"]), _num(r["power_hp"])
        if cylindree and cc and abs(cc - cylindree) > 60:
            continue
        if puissance and ch and abs(ch - puissance) > 4:
            continue
        a0, a1 = _num(r["gen_year_start"]), _num(r["gen_year_end"])
        if annee and a0 and (annee < a0 - 1 or (a1 and annee > a1 + 1)):
            continue
        out.append(r)
    return out


def fiche(marque, modele="", cylindree=None, puissance=None, carburant=None, annee=None):
    """Valeurs les plus fréquentes parmi les versions qui collent. None si rien."""
    vs = versions(marque, modele, cylindree, puissance, carburant, annee)
    if not vs:
        return None

    def mode(col, conv=int):
        c = Counter(conv(_num(r[col])) for r in vs if _num(r[col]))
        return c.most_common(1)[0][0] if c else None

    puiss = Counter(int(_num(r["power_hp"])) for r in vs if _num(r["power_hp"]))
    gens = sorted({f"{r['generation']} ({r['gen_year_start']}-{r['gen_year_end'] or '…'})" for r in vs})
    return {"puissance_ch": mode("power_hp"), "couple_nm": mode("torque_nm"), "cylindree_cm3": mode("displacement_cc"),
            "cylindres": mode("cylinders"), "puissances_possibles": sorted(puiss),
            "generations": gens[:6], "versions": sorted({r["engine_label"] for r in vs})[:8], "n": len(vs)}
