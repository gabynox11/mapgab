"""Base de questions-réponses vérifiées : réponses instantanées et exemples pour l'IA.

- Fichiers : connaissances/qr/*.json (fournis avec MapGab, partagés avec la communauté) et
  bibliotheque/qr_perso.json (ajouts locaux). Chaque entrée :
      {"q": ["question", "variante", …], "r": "réponse", "niveau": "verifiee" | "probable",
       "sources": ["…"], "cles": ["mot-clé obligatoire", …]}
- Une question qui ressemble assez à une question connue reçoit la réponse tout de suite, sans faire travailler
  l'IA (moins d'une seconde). Sinon, les entrées les plus proches sont jointes à l'IA comme exemples sûrs.
- Les questions qui parlent du fichier ouvert (cartes, valeurs, stage en cours) ne sont jamais servies par la
  base : elles dépendent de la carto et passent par l'IA et les outils de MapGab."""
import json
import math
import re
import unicodedata
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DOSSIERS = [RACINE / "connaissances" / "qr"]
PERSO = RACINE / "bibliotheque" / "qr_perso.json"

_VIDES = set("""le la les l un une des de du d au aux a à et ou en dans sur sous pour par avec sans ce cet cette ces
c est sont es suis qu que qui quoi quel quelle quels quelles comment pourquoi combien est-ce ça ca cela il elle ils
elles on je tu nous vous mon ma mes ton ta tes son sa ses leur leurs y ne pas tres très bien faire fait
peux peut veux veut dois doit dit dis me te se si donc alors quand ou où exactement stp svp moi toi""".split())
# formes courantes ramenées à un même mot (pluriels, abréviations du métier)
_SYN = {"turbos": "turbo", "cartes": "carte", "cartos": "carto", "cartographie": "carto", "map": "carte",
        "maps": "carte", "injecteurs": "injecteur", "capteurs": "capteur", "vannes": "vanne",
        "electrovanne": "vanne", "électrovanne": "vanne", "calculateur": "ecu", "calculateurs": "ecu",
        "boitier": "ecu", "egts": "egt", "fap": "dpf", "egr": "egr", "reprogrammation": "reprog",
        "remap": "reprog", "reprogrammer": "reprog", "debitmetre": "maf", "débitmètre": "maf",
        "wastegates": "wastegate", "suralimentation": "turbo", "boost": "turbo", "couple": "couple",
        "nm": "couple", "chevaux": "puissance", "ch": "puissance", "cv": "puissance"}
_CACHE = {"mtime": None, "entrees": [], "idf": {}}


def _norm(t):
    t = unicodedata.normalize("NFD", str(t).lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9+]+", " ", t).strip()


def _mots(t):
    out = []
    for m in _norm(t).split():
        if m in _VIDES or (len(m) < 2 and not m.isdigit()):
            continue
        m = _SYN.get(m, m)
        if len(m) > 4 and m.endswith("s") and not m.endswith("ss"):
            m = m[:-1]
        out.append(m)
    return out


def _fichiers():
    fs = []
    for d in DOSSIERS:
        if d.exists():
            fs += sorted(d.glob("*.json"))
    if PERSO.exists():
        fs.append(PERSO)
    return fs


def charger():
    fs = _fichiers()
    cle = tuple((str(f), f.stat().st_mtime) for f in fs)
    if _CACHE["mtime"] == cle:
        return _CACHE["entrees"]
    entrees = []
    for f in fs:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for e in (d.get("entrees", d) if isinstance(d, dict) else d):
            if e.get("q") and e.get("r"):
                e = dict(e)
                e["_vars"] = [set(_mots(q)) for q in e["q"]]
                e["_cles"] = [_norm(c) for c in e.get("cles", [])]
                e["_fichier"] = f.stem
                entrees.append(e)
    n = max(1, len(entrees))
    df = {}
    for e in entrees:
        for m in set().union(*e["_vars"]):
            df[m] = df.get(m, 0) + 1
    _CACHE.update(mtime=cle, entrees=entrees, idf={m: math.log(1 + n / c) for m, c in df.items()})
    return entrees


def _score(qm, var, idf):
    """Recouvrement pondéré (les mots rares comptent plus) entre la question et une variante connue."""
    if not qm or not var:
        return 0.0
    poids = lambda s: sum(idf.get(m, 2.5) for m in s)
    commun = poids(qm & var)
    return commun / max(poids(qm | var), 1e-6)


def chercher(question, n=3):
    """[(score, entrée)] des entrées les plus proches, meilleure d'abord."""
    entrees = charger()
    qm = set(_mots(question))
    qn = " " + _norm(question) + " "
    out = []
    for e in entrees:
        if e["_cles"] and not all(f" {c} " in qn or c in qm for c in e["_cles"]):
            continue
        s = max(_score(qm, v, _CACHE["idf"]) for v in e["_vars"])
        if s > 0:
            out.append((s, e))
    out.sort(key=lambda x: -x[0])
    return out[:n]


FICHIER_OUVERT = re.compile(r"\b(montre|affiche|ouvre|augmente|baisse|diminue|rel[eè]ve|mets|passe[sz]? |enl[eè]ve|"
                            r"supprime|corrige|compare|ce fichier|cette carto|ma carto|mon fichier|le fichier|cette carte|la carte ouverte|"
                            r"dans (le|ce) (bin|fichier)|modifi[ée]e?s?\b|applique|fais (un|le) stage|banc|"
                            r"mes logs?|ce log|valeurs? de)", re.I)


CODE = re.compile(r"\b([pubc][0-3][0-9a-f]{3})\b", re.I)


def codes_cites(question):
    """Entrées des codes défaut cités : ([entrées connues], [codes absents de la base])."""
    connus, absents = [], []
    for c in dict.fromkeys(x.lower() for x in CODE.findall(question)):
        e = next((e for e in charger() if e["_cles"] == [c]), None)
        connus.append(e) if e else absents.append(c.upper())
    return connus, absents


def reponse_directe(question, seuil=0.62):
    """Réponse validée si la question est assez proche d'une question connue (sinon None)."""
    if len(question.strip()) < 4 or FICHIER_OUVERT.search(question):
        return None
    connus, absents = codes_cites(question)
    if len(connus) + len(absents) > 1:    # plusieurs codes : une explication par code, jamais un seul des deux
        if not connus or len(_mots(question)) > len(connus) + len(absents) + 3:
            return None
        r = "\n\n".join(e["r"] for e in connus)
        if absents:
            r += "\n\nPas dans ma base : " + ", ".join(absents) + "."
        return {"q": [question], "r": r, "sources": sorted({s for e in connus for s in e.get("sources", [])}),
                "niveau": "verifiee" if all(e.get("niveau") == "verifiee" for e in connus) else "probable"}
    r = chercher(question, n=2)
    if not r:
        return None
    s0, e0 = r[0]
    if s0 >= 0.95:                        # question connue mot pour mot
        return e0
    if s0 < (0.45 if e0["_cles"] else seuil):   # mot-clé précis présent (code défaut, composant) : seuil plus bas
        return None
    if len(r) > 1 and r[1][0] > s0 - 0.03 and r[1][1]["r"] != e0["r"]:
        return None                       # deux réponses différentes aussi proches : on laisse l'IA trancher
    return e0


def badge(e):
    return "✅ Vérifié" if e.get("niveau") == "verifiee" else "🟡 Probable (à approfondir)"


def exemples(question, n=3, seuil=0.25):
    """Questions-réponses sûres les plus proches, à joindre à l'IA comme exemples."""
    r = [(1.0, e) for e in codes_cites(question)[0][:4]]      # un code défaut cité est toujours expliqué à l'IA
    r += [(s, e) for s, e in chercher(question, n=n) if s >= seuil and all(e is not x for _, x in r)]
    if not r:
        return ""
    return "\nRéponses déjà vérifiées sur des questions proches (appuie-toi dessus, ne les contredis pas) :\n" + \
        "\n".join(f"- Q : {e['q'][0]}\n  R : {e['r']}" for _, e in r)


def stats():
    e = charger()
    return {"entrees": len(e), "verifiees": sum(1 for x in e if x.get("niveau") == "verifiee"),
            "fichiers": sorted({x["_fichier"] for x in e})}
