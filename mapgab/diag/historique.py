"""Historique des défauts, voiture par voiture : ce qui a été lu, effacé, et ce qui revient. Reste sur ce PC."""
import datetime as dt
import json
import threading
from pathlib import Path

FICHIER = Path(__file__).resolve().parents[2] / "bibliotheque" / "historique_defauts.json"
GARDER = 300                   # passages gardés par voiture
MEME = 600                     # secondes : relire la même chose dans ce délai n'ajoute pas de ligne
_verrou = threading.RLock()


def _lire():
    try:
        d = json.loads(FICHIER.read_text(encoding="utf-8"))
        return d if isinstance(d.get("voitures"), dict) else {"voitures": {}, "alias": {}}
    except (OSError, ValueError, AttributeError):
        return {"voitures": {}, "alias": {}}


def _ecrire(d):
    FICHIER.parent.mkdir(parents=True, exist_ok=True)
    FICHIER.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def identite(ident, mode="", marque=""):
    """(clé, nom proposé, sûre ?) : numéro de châssis, sinon références du calculateur, sinon voiture non reconnue."""
    from .constructeur import marque_annee
    ident = ident or {}
    vin = str(ident.get("VIN") or "").strip().upper()
    if len(vin) == 17:
        m, annee, modele = marque_annee(vin)
        return "VIN:" + vin, " ".join(str(x) for x in (m or "Voiture", modele, annee) if x) + f" (châssis …{vin[-6:]})", True
    if ident.get("materiel"):
        return f"ECU:{ident['materiel']}|{ident.get('code', '')}", f"Fiat / Alfa / Lancia, calculateur {ident['materiel']}", True
    return "SANS:" + (marque or mode or "?"), "Voiture non reconnue", False


def _h(t):
    return dt.datetime.fromisoformat(t).strftime("%d/%m/%Y à %H:%M")


def _passe(passages, code, statut=""):
    """Ce que l'historique dit d'un code qui vient d'être lu. « passages » : même module, du plus ancien au plus récent."""
    lus = [p for p in passages if p["genre"] == "lecture"]
    vu = [p for p in passages if any(c["code"] == code for c in p["codes"])]
    effaces = [p for p in passages if p["genre"] == "effacement" and p["ok"]]
    eff = effaces[-1] if effaces else None
    if eff and (code in eff["avant"] or any(c["code"] == code for c in eff["codes"])):
        if statut == "permanent":
            return {"genre": "permanent", "texte": f"Effacé le {_h(eff['date'])}, mais noté « permanent » : ce type de code ne part pas à "
                    "l'appareil, il disparaît tout seul après plusieurs trajets sans le défaut."}
        n = sum(code in e["avant"] for e in effaces)
        return {"genre": "revenu", "texte": f"Revenu après l'effacement du {_h(eff['date'])}" + (f" (effacé {n} fois en tout)" if n > 1 else "")
                + " : le défaut est toujours là."}
    if vu:
        a, b = _h(vu[0]["date"]), _h(vu[-1]["date"])
        return {"genre": "connu", "texte": f"Déjà vu le {b}" + (f", la première fois le {a}" if a != b else "") + "."}
    if lus:
        return {"genre": "nouveau", "texte": f"Nouveau : absent à la lecture du {_h(lus[-1]['date'])}."}
    return None


def noter(ident, mode, marque, module, genre, defauts, ok=True, quand=None):
    """Ajoute un passage et rend {code: ce que dit l'historique}. genre : « lecture » ou « effacement » (défauts = ce qui reste)."""
    if mode == "demo":
        return {}
    quand = quand or dt.datetime.now()
    codes = [{"code": x["code"], "statut": x.get("statut", ""), "libelle": x.get("libelle", "")} for x in defauts]
    with _verrou:
        d = _lire()
        cle, nom, sure = identite(ident, mode, marque)
        cle = d.setdefault("alias", {}).get(cle, cle)
        v = d["voitures"].setdefault(cle, {"nom": nom, "sure": sure, "passages": []})
        memes = [p for p in v["passages"] if p["module"] == module]
        date = quand.isoformat(timespec="seconds")
        der = memes[-1] if memes else None
        if genre == "effacement":
            avant = [c["code"] for c in (der or {}).get("codes", [])]
            v["passages"].append({"date": date, "genre": genre, "module": module, "ok": bool(ok), "avant": avant, "codes": codes})
            out = {}
            for c in codes if ok else ():
                out[c["code"]] = {"genre": "revenu", "texte": "Revenu aussitôt après l'effacement : le défaut est présent maintenant."} \
                    if c["statut"] != "permanent" else _passe(memes + [v["passages"][-1]], c["code"], "permanent")
        else:
            pareil = der and der["genre"] == "lecture" and {c["code"] for c in der["codes"]} == {c["code"] for c in codes} \
                and (quand - dt.datetime.fromisoformat(der.get("fin", der["date"]))).total_seconds() < MEME
            avant = memes[:-1] if pareil else memes
            out = {c["code"]: _passe(avant, c["code"], c["statut"]) for c in codes}
            if pareil:
                der["fin"] = date
            else:
                v["passages"].append({"date": date, "genre": genre, "module": module, "ok": True, "codes": codes})
        v["passages"] = v["passages"][-GARDER:]
        d["derniere"] = cle
        _ecrire(d)
    return {k: x for k, x in out.items() if x} if sure else {}


def voir(cle=""):
    """La liste des voitures et le détail de l'une d'elles (la dernière branchée par défaut)."""
    with _verrou:
        d = _lire()
    vs = d["voitures"]
    if cle not in vs:
        cle = d.get("derniere") if d.get("derniere") in vs else next(iter(vs), "")
    liste = sorted(({"cle": k, "nom": v["nom"], "derniere": _h(v["passages"][-1]["date"]), "tri": v["passages"][-1]["date"]}
                    for k, v in vs.items() if v["passages"]), key=lambda x: x["tri"], reverse=True)
    if not cle:
        return {"voitures": [], "cle": "", "passages": [], "reviennent": []}
    v, retours, connus = vs[cle], {}, {}
    for p in v["passages"]:                     # un code compte une fois par effacement après lequel il est revenu
        m = connus.setdefault(p["module"], {})
        for c in p["codes"]:
            if m.pop(c["code"], None) and c["statut"] != "permanent":
                r = retours.setdefault((p["module"], c["code"]), {"code": c["code"], "libelle": c["libelle"], "module": p["module"], "fois": 0})
                r["fois"] += 1
        if p["genre"] == "effacement" and p["ok"]:
            restants = {c["code"] for c in p["codes"]}
            for c in p["avant"]:
                if c in restants and next(x for x in p["codes"] if x["code"] == c)["statut"] != "permanent":
                    r = retours.setdefault((p["module"], c), {"code": c, "libelle": next(x["libelle"] for x in p["codes"] if x["code"] == c),
                                                             "module": p["module"], "fois": 0})
                    r["fois"] += 1
                elif c not in restants:
                    m[c] = True
    return {"voitures": liste, "cle": cle, "nom": v["nom"], "sure": v.get("sure", True),
            "passages": [{**p, "date": _h(p["date"])} for p in reversed(v["passages"])],
            "reviennent": sorted(retours.values(), key=lambda r: -r["fois"])}


def nommer(cle, nom):
    """Donne un nom à la voiture. Un nom déjà pris par une autre fiche : les deux n'en font plus qu'une."""
    nom = " ".join(str(nom).split())[:60]
    with _verrou:
        d = _lire()
        vs = d["voitures"]
        if cle not in vs or not nom:
            return None
        autre = next((k for k, v in vs.items() if k != cle and v["nom"].lower() == nom.lower()), None)
        if autre:
            vs[autre]["passages"] = sorted(vs[autre]["passages"] + vs[cle]["passages"], key=lambda p: p["date"])[-GARDER:]
            vs[autre]["sure"] = vs[autre].get("sure", True) or vs[cle].get("sure", True)
            del vs[cle]
            al = d.setdefault("alias", {})
            al.update({k: autre for k, x in al.items() if x == cle})
            al[cle] = autre
            cle = autre
            d["derniere"] = cle
        vs[cle]["nom"] = nom
        _ecrire(d)
    return cle


def oublier(cle):
    with _verrou:
        d = _lire()
        d["voitures"].pop(cle, None)
        d["alias"] = {k: x for k, x in d.get("alias", {}).items() if x != cle}
        _ecrire(d)
