"""Garde-fou des réponses de l'IA : tout chiffre, calculateur, code ou adresse qu'elle affirme doit se trouver dans ce
qu'on lui a donné (fiches, bases, outils, fichier ouvert, question). Ce qui n'y est pas est signalé à l'utilisateur.
Vérification mécanique : instantanée, sans Internet et sans IA."""
import re

from . import faits, qr

_ECU = re.compile(r"\b(?:edc ?1[567][a-z]{0,2}\d*|med ?1?7(?:\.\d+)*|med ?9(?:\.\d+)*|mevd ?17(?:\.\d+)*|me ?[79](?:\.\d+)*|md1\w*|mg1\w*|"
                  r"sid ?\d{3}\w?|pcr ?2\.1|ppd ?1(?:\.\w)?|simos ?\d+(?:\.\d+)?|dcm ?\d(?:\.\d)?|crd ?[23]|mjd ?\w{3}|msd ?8\d|ms ?4\d|iaw ?\w+)\b", re.I)
_CODE = re.compile(r"\b[pubc][0-3][0-9a-f]{3}\b", re.I)
_HEXA = re.compile(r"\b0x[0-9a-f]{3,8}\b", re.I)
_COMPOSANT = re.compile(r"\b[GNJV]\d{2,3}\b")
_NORME = re.compile(r"\b(?:\d{1,2}w-?\d{2}|api ?[a-z]{2}-?\d?|gl-?\d|acea ?[a-c]\d|dot ?\d|dexron\w*)\b", re.I)
_PIECE = re.compile(r"\b(?:m20|m32|f40|dq\d{3}|[68]hp\d{2}|0[a-z0-9]{2}|gt[ab]?\d{4}\w*|k0\d|td0\d\w*|cp[134])\b", re.I)
_UNITES = (r"ch|cv|kw|nm|bars?|mbar|psi|mg(?:/c\w*)?|°c|degr[ée]s|km|litres?|tr/min|rpm|mm3?|µs|ms|ohms?|Ω|volts?|v|%|cm3|cm³|°|euros?|€")
_CHIFFRE = re.compile(r"(?<![\w.,])(\d{1,3}(?:[  ]\d{3})+|\d+(?:[.,]\d+)?)\s*(?:(?:à|-|–|et|ou)\s*(\d{1,3}(?:[  ]\d{3})+|\d+(?:[.,]\d+)?)\s*)?(" + _UNITES + r")(?![\w])", re.I)


def _nb(s):
    return float(re.sub(r"[  ]", "", s).replace(",", "."))


def _phrases(t):
    return [p for p in re.split(r"(?<=[.;!?])\s+|\n+", re.sub(r"(?<=\d)[  ](?=\d{3}\b)", "", t)) if p.strip()]


def _idx(sources):
    """Pour chaque nombre des sources : les mots des phrases où il apparaît (avec la phrase d'avant, qui porte souvent le sujet)."""
    d, avant = {}, set()
    for p in _phrases(sources):
        mots = {m for m in qr._mots(p) if not m.isdigit()}
        for n in re.findall(r"\d+(?:[.,]\d+)?", p):
            d.setdefault(round(float(n.replace(",", ".")), 3), []).append(mots | avant)
        avant = mots
    return d


def non_fondes(reponse, sources, question=""):
    """Éléments précis affirmés dans la réponse et que les sources ne disent pas. Un chiffre ne compte comme fondé que si
    une phrase des sources le donne SUR LE MÊME SUJET : « 2300 mbar » pris dans un exemple ne prouve rien sur un turbo."""
    src = qr._sans_accent(sources)
    plat = re.sub(r"[\s\-]", "", src)
    out = []
    for motif in (_ECU, _CODE, _HEXA, _NORME, _PIECE):
        for m in motif.finditer(reponse):
            if re.sub(r"[\s\-]", "", qr._sans_accent(m[0])) not in plat:
                out.append(m[0])
    out += [m[0] for m in _COMPOSANT.finditer(reponse) if m[0].lower() not in src]
    # une pièce ou un calculateur attribué à un modèle précis : une même phrase des sources doit réunir les deux
    ph_src = [re.sub(r"[\s\-]", "", qr._sans_accent(p)) for p in _phrases(sources)]
    for ph in _phrases(reponse):
        v = {m for m in re.findall(r"[a-z0-9]+", qr._sans_accent(ph)) if m in faits._MODELES or m in faits._CHASSIS}
        for m in list(_ECU.finditer(ph)) + list(_PIECE.finditer(ph)):
            k = re.sub(r"[\s\-]", "", qr._sans_accent(m[0]))
            if v and k in plat and not any(k in p and any(x in p for x in v) for p in ph_src):
                out.append(f"{m[0]} sur {' '.join(sorted(v)).capitalize()}")
    idx = _idx(sources)
    unites = set(qr._mots(_UNITES.replace("|", " "))) | {"mbar", "bar", "couple", "puissance", "absolu", "environ", "maxi", "mini"}
    dits = {round(float(n.replace(",", ".")), 3) for n in re.findall(r"\d+(?:[.,]\d+)?", question)}
    for ph in _phrases(reponse):
        mots = {m for m in qr._mots(ph) if not m.isdigit()} - unites
        refs = {m for m in mots if re.search(r"\d", m) and re.search(r"[a-z]", m)}
        for m in _CHIFFRE.finditer(ph):
            for g in (m[1], m[2]):
                if not g:
                    continue
                x = _nb(g)
                if x in dits:
                    continue
                ctx = [c for n in (x, round(x * 1000, 3), round(x / 1000, 3)) for c in idx.get(round(n, 3), [])]
                if not any(refs <= c and (refs or len(mots & c) >= min(2, len(mots))) for c in ctx):
                    out.append(m[0].strip())
                    break
        # nombre sans unité reconnue (« 18 à 22 cc ») : signalé aussi s'il ne vient de nulle part
        for m in re.finditer(r"(?<![\w.,])(\d+(?:[.,]\d+)?)(?![\w]|[.,]\d)", ph):
            x = _nb(m[1])
            if (x >= 10 or "," in m[1] or "." in m[1]) and x not in dits and x not in idx and not any(m[1] in o for o in out):
                out.append(ph[m.start():m.end() + 14].split(",")[0].strip() if m.end() < len(ph) else m[1])
    return list(dict.fromkeys(out))


def bilan(reponse, sources, sur=False, question=""):
    """Ligne ajoutée sous la réponse de l'IA."""
    if len(reponse.strip()) < 25 or reponse.lstrip().startswith("("):
        return ""
    x = non_fondes(reponse, sources, question)
    if x:
        return ("⚠️ À vérifier : " + ", ".join(x[:6]) + ("…" if len(x) > 6 else "") +
                (" ne vient" if len(x) == 1 else " ne viennent") + " pas de mes sources. Ne t'en sers pas sans confirmation.")
    return "🟡 Rédigé par l'IA " + ("à partir de mes fiches." if sur else "sans fiche de ma base sur ce point : à confirmer.")
