"""Croisement des données partagées par la communauté (formes, rôles prouvés par des logs, mesures).

Le relais publie tout seul ce qui passe ses contrôles : quelqu'un qui se trompe, ou qui veut nuire, peut donc
envoyer de faux rôles de cartes. Rien de ce qu'envoie un seul poste n'est cru sur parole :
  * « sûre »          : donnée publiée et signée par le poste source, ou apprise sur CE poste ;
  * « certifiée »     : prouvée par un log fait et signé par MapGab (certificat.py) : une seule source suffit ;
  * « confirmée »     : la même chose dite par plusieurs sources différentes (voir SEUILS), sans contradiction ;
  * « non confirmée » : pas assez de sources. Affichable comme simple piste, JAMAIS utilisée pour un profil ou
                        un stage ;
  * rejetée           : valeur impossible, aberrante face aux autres sources, ou contredite par une donnée sûre.
Une « source » = une origine distincte : le relais marque chaque envoi d'une empreinte anonyme de sa connexion
(« origine ») ; à défaut, l'identifiant du poste. Plusieurs envois d'une même connexion comptent pour un.
"""
import hashlib
import json
import re
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
MANIFESTE = RACINE / "signature_version.json"
SEUILS = {"formes": 3, "logs": 2}
_CONTRIB = re.compile(r"^(formes|logs|signatures)_([0-9a-f]{10})\.json$")
_CACHE = {}


def _empreintes_signees():
    try:
        st = MANIFESTE.stat().st_mtime
    except OSError:
        return None
    if _CACHE.get("m") != st:
        try:
            _CACHE["f"] = json.loads(MANIFESTE.read_text(encoding="utf-8")).get("fichiers") or {}
        except (OSError, ValueError):
            _CACHE["f"] = {}
        _CACHE["m"] = st
    return _CACHE["f"]


def _mon_poste():
    try:
        from .communaute import _poste
        return _poste()
    except Exception:  # noqa
        return ""


def sure(chemin: Path) -> bool:
    """Fichier communautaire de confiance : dans la version signée avec la même empreinte, ou envoyé par ce poste.
    Sans version signée (ancienne installation) : les fichiers de base (pas « type_<poste>.json »)."""
    chemin = Path(chemin)
    m = _CONTRIB.match(chemin.name)
    if m and m.group(2) == _mon_poste():
        return True
    signes = _empreintes_signees()
    try:
        rel = chemin.resolve().relative_to(RACINE).as_posix()
    except ValueError:
        rel = ""
    if signes:
        from .signature import empreinte
        try:
            return signes.get(rel) == empreinte(chemin.read_bytes())
        except OSError:
            return False
    return not m


def origine(chemin: Path, d: dict) -> str:
    """Source d'une contribution : empreinte de connexion ajoutée par le relais, sinon identifiant du poste."""
    o = d.get("origine") if isinstance(d, dict) else None
    if isinstance(o, str) and o:
        return "o:" + o
    m = _CONTRIB.match(Path(chemin).name)
    return "p:" + (m.group(2) if m else hashlib.sha1(Path(chemin).name.encode()).hexdigest()[:10])


def _mediane(v):
    v = sorted(v)
    n = len(v)
    return (v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2) if n else 0.0


# ---------------------------------------------------------------------------------------------------------------
# Formes
# ---------------------------------------------------------------------------------------------------------------
AXES = {"regime", "patm", "pct_ou_debit", "air", "autre", "court", "non_monotone", "charge", "-"}


def forme_valide(p) -> bool:
    """Forme physiquement possible (sinon rejetée d'office)."""
    import math
    try:
        if not (1 <= int(p["nx"]) <= 64 and 1 <= int(p["ny"]) <= 64):
            return False
        if p.get("ax") not in AXES or p.get("ay") not in AXES:
            return False
        nums = [float(p[k]) for k in ("x0", "x1", "y0", "y1", "vmin", "vmax")]
        if not all(math.isfinite(x) and abs(x) < 1e7 for x in nums):
            return False
        if int(p["nx"]) > 1 and not nums[1] > nums[0]:
            return False
        if int(p["ny"]) > 1 and not nums[3] > nums[2]:
            return False
        return nums[5] >= nums[4]
    except (KeyError, TypeError, ValueError):
        return False


def statuer_formes(protos, proche, roles_valides) -> list:
    """protos : [{…forme…, "_sure": bool, "_origine": str}]. Renvoie les formes gardées, chacune avec
    « _statut » (sure / confirmee / non_confirmee) et « _sources » (nombre d'origines d'accord)."""
    ok = [p for p in protos if forme_valide(p) and p.get("role") in roles_valides]
    par_struct = {}
    for p in ok:
        par_struct.setdefault((p["nx"], p["ny"], p["ax"], p["ay"]), []).append(p)
    gardes = []
    for groupe in par_struct.values():
        # 1er passage : valeurs aberrantes face aux autres sources du même rôle (elles ne soutiennent personne)
        aberrantes = set()
        for i, p in enumerate(groupe):
            if p.get("_sure"):
                continue
            pairs = [q for q in groupe if q["role"] == p["role"] and q["_origine"] != p["_origine"]]
            if len({q["_origine"] for q in pairs}) >= 3:
                med = _mediane([q["vmax"] for q in pairs])
                if abs(p["vmax"] - med) > 0.5 * max(abs(med), 50.0):
                    aberrantes.add(i)
        groupe = [p for i, p in enumerate(groupe) if i not in aberrantes]
        for p in groupe:
            if p.get("_sure"):
                gardes.append({**p, "_statut": "sure", "_sources": 1})
                continue
            pour, contre, sure_contre = {p["_origine"]}, set(), False
            for q in groupe:
                if q is p:
                    continue
                dist = proche(p, q)
                if dist is None or dist >= 0.25:
                    continue
                if q["role"] == p["role"]:
                    pour.add(q["_origine"])
                else:
                    contre.add(q["_origine"])
                    sure_contre |= bool(q.get("_sure"))
            if sure_contre:
                continue                                  # contredite par une donnée sûre : rejetée
            n = len(pour)
            statut = "confirmee" if n >= SEUILS["formes"] and n >= 2 * len(contre) else "non_confirmee"
            gardes.append({**p, "_statut": statut, "_sources": n})
    return gardes


# ---------------------------------------------------------------------------------------------------------------
# Rôles prouvés par des logs
# ---------------------------------------------------------------------------------------------------------------
def statuer_roles(entrees) -> dict:
    """entrees : [(logiciel, adresse, rôle, carte, origine, sure)]. Renvoie {logiciel: {adresse: {…carte…,
    "role", "sources", "statut"}}} — un rôle contredit à égalité (ou par une source sûre) est écarté."""
    from .certificat import valable
    votes = {}
    for sw, a, role, c, org, sur in entrees:
        v = votes.setdefault((sw, a), {})
        e = v.setdefault(role, {"origines": set(), "sure": False, "carte": dict(c), "certifie": False})
        e["origines"].add(org)
        if valable(c.get("preuve")):                       # log fait et signé par MapGab : une seule personne suffit
            e["certifie"], e["carte"]["preuve"] = True, c["preuve"]
        elif not e["certifie"]:
            e["carte"].pop("preuve", None)
        e["sure"] |= bool(sur)
    out = {}
    for (sw, a), roles in votes.items():
        classes = sorted(roles.items(), key=lambda kv: (kv[1]["sure"], kv[1]["certifie"], len(kv[1]["origines"])), reverse=True)
        role, e = classes[0]
        n = len(e["origines"])
        autres = classes[1:]
        if autres and any(x["sure"] for _, x in autres) and not e["sure"]:
            continue
        if autres and not e["sure"] and (autres[0][1]["certifie"] if e["certifie"] else len(autres[0][1]["origines"]) * 2 > n):
            continue                                      # pas de majorité nette : on ne choisit pas
        statut = "sure" if e["sure"] else "certifiee" if e["certifie"] else ("confirmee" if n >= SEUILS["logs"] else "non_confirmee")
        out.setdefault(sw, {})[a] = {**e["carte"], "role": role, "sources": n, "statut": statut}
    return out


def filtrer_mesures(mesures) -> list:
    """Écarte les résumés de logs aberrants (au-delà de 4 écarts médians de la médiane du même moteur)."""
    groupes = {}
    for m in mesures:
        c = m.get("contexte", {}) if isinstance(m, dict) else {}
        groupes.setdefault((c.get("famille"), c.get("cylindree"), c.get("carto")), []).append(m)
    out = []
    for g in groupes.values():
        if len(g) < 5:
            out += g
            continue
        rejet = set()
        cles = {k for m in g for k in (m.get("maxi") or {})}
        for k in cles:
            v = [(i, float(m["maxi"][k])) for i, m in enumerate(g) if isinstance((m.get("maxi") or {}).get(k), (int, float))]
            if len(v) < 5:
                continue
            med = _mediane([x for _, x in v])
            mad = _mediane([abs(x - med) for _, x in v]) or max(abs(med) * 0.05, 1e-6)
            rejet |= {i for i, x in v if abs(x - med) > 4 * mad}
        out += [m for i, m in enumerate(g) if i not in rejet]
    return out
