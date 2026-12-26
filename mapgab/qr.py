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
_SYN.update({"gasoil": "gazole", "gazoil": "gazole", "defaut": "defaut", "defauts": "defaut", "pannes": "panne", "electrovanne": "vanne",
             "remplacer": "changer", "changement": "changer", "remplacement": "changer", "controler": "tester", "verifier": "tester", "test": "tester",
             "controle": "tester", "maximum": "maxi", "max": "maxi", "minimum": "mini", "min": "mini", "fumee": "fume", "fumees": "fume",
             "sifflement": "siffle", "noire": "noir", "blanche": "blanc", "bleue": "bleu", "augmenter": "monter", "monte": "monter",
             "debimetre": "maf", "symptomes": "symptome", "demarre": "demarrer", "demarrage": "demarrer", "boites": "boite",
             "bv6": "boite", "volants": "volant", "bimasse": "bimasse", "regime": "regime", "tours": "regime", "knock": "cliquetis",
             "rampe": "rail", "zero": "0", "launch": "launch", "bangs": "bang", "pops": "pop", "ethanol": "e85", "superethanol": "e85"})
_CACHE = {"mtime": None, "entrees": [], "idf": {}, "vocab": set()}


def _norm(t):
    t = unicodedata.normalize("NFD", str(t).lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9+]+", " ", t).strip()


_VIDES_N = {_norm(v) for v in _VIDES} | set("va vais aller peu plus tout toute tous j n s t m qu lequel laquelle avoir ai as etre cela "
                                             "bonjour salut merci stp svp voila alors vraiment juste savoir voudrais aimerais".split())


def _sans_accent(t):
    t = unicodedata.normalize("NFD", str(t).lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _mots(t):
    out = []
    for m in _norm(t).split():
        if m in _VIDES_N or (len(m) < 2 and not m.isdigit()):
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
                e["_int"] = [intention(q) for q in e["q"]]
                e["_tout"] = set(_mots(e["r"])).union(*e["_vars"]) | set(" ".join(e["_cles"]).split())
                entrees.append(e)
    n = max(1, len(entrees))
    df = {}
    for e in entrees:
        for m in set().union(*e["_vars"]):
            df[m] = df.get(m, 0) + 1
    _CACHE.update(mtime=cle, entrees=entrees, vocab=set(df).union(*(e["_tout"] for e in entrees)) if entrees else set(), idf={m: math.log(1 + n / c) for m, c in df.items()})
    return entrees


def intention(q):
    """Ce que la question attend : une définition, une marche à suivre, une cause, une valeur, un test… (None = indéterminé).
    Une définition n'est jamais une bonne réponse à « comment faire »."""
    t = _norm(q)
    if re.search(r"\boù\b", q, re.I) or re.search(r"\b(ou (se |est |sont )|emplacement|localis)", t):
        return "lieu"
    if re.search(r"\b(c est quoi|qu est ce|definition|veut dire|veulent dire|signifie|a quoi sert|a quoi servent|qu appelle)\b", t):
        return "definition"
    if re.search(r"\b(tester|test|controler|mesurer|verifier)\b", t):
        return "test"
    if re.search(r"\b(pourquoi|cause|causes|vient)\b", t):
        return "cause"
    if re.search(r"\bcomment\b.*\b(marche|fonctionne|appelle|connaitre|savoir|reconnaitre)\b", t):
        return None
    if re.search(r"\b(comment|etapes?|methode|procedure)\b", t):
        return "faire"
    if re.search(r"\b(combien|quel(le)?s? (est la |est le )?(valeur|pression|couple|temperature|tension|limite|intervalle|quantite|huile))\b", t):
        return "valeur"
    return None


_COMPATIBLES = {("cause", "test"), ("test", "cause"), ("faire", "test"), ("test", "faire")}


def _repond_bien(question, qm, e, i):
    """La réponse traite-t-elle vraiment la question ? 1) même attente ; 2) aucun mot important de la question absent
    de l'entrée : « quelle huile pour 2.0 HDi » ne doit jamais recevoir la fiche générale du 2.0 HDi."""
    a, b = intention(question), e["_int"][i]
    if a and b and a != b and (a, b) not in _COMPATIBLES:
        return False
    if "lieu" in (a, b) and a != b:
        return False
    if a in ("faire", "test") and b is None and not re.search(r"\d\.|d'abord|puis|dans l'ordre|on |il faut|contrôl|mesur|vérifi|branch|débranch", e["r"]):
        return False
    if a in ("faire", "test", "valeur") and b is None and e["_fichier"] in ("moteurs_boites", "cartographie", "composants") and qm - e["_vars"][i]:
        return False
    if a == "valeur" and not re.search(r"\d", e["r"]):
        return False
    # mots en plus : admis s'ils sont dans une autre formulation de la même question ; admis dans la seule réponse
    # uniquement si toute la question connue est déjà là (sinon « calculateur HS » recevrait la fiche du débitmètre)
    plus = qm - set().union(*e["_vars"]) - set(" ".join(e["_cles"]).split()) - _NEUTRES
    if plus and e["_vars"][i] <= qm:
        plus -= e["_tout"]
    return not plus


_NEUTRES = {"moteur", "voiture", "vehicule", "diesel", "auto", "probleme", "marche", "sais", "aide", "bon", "bien", "actuellement", "normal"}


# réponses générales : le véhicule cité ne change pas la réponse (« ma golf 6 fume noir », « embrayage d'origine alfa gt »)
_GENERALES = {"calculateurs_symptomes", "diagnostic", "codes_defaut_2", "non_demarrage", "pannes_tests", "limites_materiel"}


def _corriger(mots):
    """Faute de frappe ou de dictée sur un mot du métier (« embreillage » → embrayage), jamais sur un chiffre."""
    import difflib
    v = _CACHE["vocab"]
    out = []
    for m in mots:
        if m not in v and len(m) >= 7 and m.isalpha():
            p = difflib.get_close_matches(m, [x for x in v if x[:2] == m[:2] and abs(len(x) - len(m)) <= 2], 1, 0.84)
            m = p[0] if p else m
        out.append(m)
    return out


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
    qm = set(_corriger(_mots(question)))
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


def reponse_directe(question, seuil=0.5):
    """Réponse validée si la question est assez proche d'une question connue ET si la réponse la traite vraiment."""
    if len(question.strip()) < 4:
        return None
    entrees = charger()
    qm = set(_corriger(_mots(question)))
    if not qm:
        return None
    mot = [e for e in entrees for i, v in enumerate(e["_vars"]) if v == qm and _norm(e["q"][i]) == _norm(question)] or \
          [e for e in entrees for i, v in enumerate(e["_vars"]) if v == qm and intention(question) in (e["_int"][i], None)]
    if mot:                                       # question connue (aux petits mots près)
        return mot[0]
    if FICHIER_OUVERT.search(question):
        return None
    qn = " " + _norm(question) + " "
    from . import faits
    sans = qm - faits.mots_vehicule(question)
    bons = []
    for e in entrees:
        qm_ = sans if sans and (e.get("general") or e["_fichier"] in _GENERALES) else qm
        if e["_cles"] and not all(f" {c} " in qn or c in qm for c in e["_cles"]):
            continue
        for i, v in enumerate(e["_vars"]):
            s = _score(qm_, v, _CACHE["idf"])
            if s >= (0.45 if e["_cles"] else seuil) and _repond_bien(question, qm_, e, i):
                bons.append((s, e))
    bons.sort(key=lambda x: -x[0])
    if not bons:
        return None
    s0, e0 = bons[0]
    rival = next((s for s, e in bons if e["r"] != e0["r"]), 0)
    if s0 < 0.95 and rival > s0 - 0.05:       # deux réponses différentes aussi proches : l'IA tranche, avec les deux sous les yeux
        return None
    return e0


def proche(question):
    """Réponse connue qui parle du même sujet sans être exactement la question : montrée telle quelle avant l'IA."""
    from . import faits
    if FICHIER_OUVERT.search(question):
        return None
    entrees = charger()
    qm = set(_corriger(_mots(question)))
    sujet = qm - faits.mots_vehicule(question) - _NEUTRES
    if not sujet:
        return None
    codes = codes_cites(question)[0]
    if codes:
        return codes[0]
    rare = sorted(sujet, key=lambda m: -_CACHE["idf"].get(m, 9))       # le mot le plus précis doit être traité
    a = intention(question)
    best = None
    for e in entrees:
        if e["_cles"] and not all(c in qm for c in e["_cles"]):
            continue
        for i, v in enumerate(e["_vars"]):
            b = e["_int"][i]
            if (a and b and a != b and (a, b) not in _COMPATIBLES) or ("lieu" in (a, b) and a != b):
                continue
            if rare[0] not in v and not (len(v) >= 3 and v <= sujet):
                continue
            s = _score(sujet, v, _CACHE["idf"])
            if len(v) >= 3 and v <= sujet:             # la question connue est entière dans une question plus longue
                s = max(s, 0.6)
            if s >= 0.5 and len(sujet & v) >= 2 and (best is None or s > best[0]):
                best = (s, e)
    return best[1] if best else None


def badge(e):
    if e.get("niveau") == "inconnu":
        return "⚪ Pas dans ma base"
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
