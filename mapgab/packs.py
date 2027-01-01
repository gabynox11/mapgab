"""Map packs partagés : les cartes que MapGab a nommées lui-même, par numéro de logiciel, gratuits pour tous.

Contenu d'un pack : nom, adresse, dimensions, unité et niveau de confiance de chaque carte. Jamais : un octet du fichier,
un châssis, un nom, ni quoi que ce soit venu d'un DAMOS, d'un A2L ou d'un map pack acheté : seules les cartes trouvées par
les règles de structure de MapGab, prouvées par un log MapGab, ou relevées en lisant le programme du calculateur, y entrent.
Format .xdf (TunerPro, texte lisible par tous) ; MapGab en fait un .kp pour WinOLS."""
import json
import re
from pathlib import Path
from xml.sax.saxutils import escape

from . import nommage as N

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "communaute" / "packs"
INDEX = DOSSIER / "index.json"
MINI = 15               # moins de cartes que ça : le pack n'aiderait personne


def cartes_partageables(data, cartes):
    """[[adresse, nx, ny, type, rang, sur, niveau]] : structure seulement."""
    st = N.par_structure(data, cartes)
    par = {c.offset: c for c in cartes}
    return [[hex(o), int(par[o].nx), int(par[o].ny), x["type"], x["rang"], x["sur"], x["niveau"], par[o].format, par[o].endian]
            for o, x in sorted(st.items())]


def _axe(ident, adr, n, unite="", gros=True):
    return (f'<XDFAXIS id="{ident}" uniqueid="0x0"><EMBEDDEDDATA mmedtypeflags="0x{0 if gros else 2:02X}" mmedaddress="0x{adr:X}" '
            f'mmedelementsizebits="16" mmedcolcount="{n}" mmedmajorstridebits="0" mmedminorstridebits="0" />'
            f'<units>{escape(unite)}</units><indexcount>{n}</indexcount><embedinfo type="1" /><datatype>0</datatype><unittype>0</unittype>'
            '<DALINK index="0" /><MATH equation="X"><VAR id="X" /></MATH></XDFAXIS>')


def xdf(logiciel, famille, lignes, prouvees=None):
    """Texte du pack. Les valeurs sont rangées par point de l'axe X (régime) : une ligne XDF = un régime."""
    prouvees = prouvees or {}
    dossiers = sorted({N.TYPES[l[3]][1] for l in lignes})
    s = ['<?xml version="1.0" encoding="UTF-8"?>', f"<!-- Map pack MapGab, logiciel {escape(str(logiciel))}. Cartes trouvées par MapGab ; "
         "à vérifier avant toute modification. Checksum : à faire dans ton outil. -->", '<XDFFORMAT version="1.60"><XDFHEADER>',
         f"<flags>0x1</flags><deftitle>MapGab {escape(famille)} {escape(str(logiciel))}</deftitle>"
         '<BASEOFFSET offset="0" subtract="0" /><DEFAULTS datasizeinbits="16" sigdigits="2" outputtype="1" signed="0" lsbfirst="0" float="0" />']
    s += [f'<CATEGORY index="0x{i:X}" name="{escape(d)}" />' for i, d in enumerate(dossiers)] + ["</XDFHEADER>"]
    for i, (a, nx, ny, t, rang, sur, niveau, fmt, ordre) in enumerate(lignes, 1):
        nom, dossier, unite, fac, _ = N.TYPES[t]
        o, gros = int(a, 16), ordre == ">"
        ax = o + (4 if fmt == "A" else 2)
        ay = ax + 2 * nx + (0 if fmt == "A" else 2)
        z = (ay + 2 * ny) if ny > 1 else ax + 2 * nx
        signe = 1 if t == "avance" else 0
        niveau = "prouvée par un log" if a.lower() in prouvees else niveau
        titre = f"{escape(N.libelle(t, rang, sur))} [{niveau}]"          # deux fois : WinOLS lit son Nom dans la description
        s.append(f'<XDFTABLE uniqueid="0x{i:X}" flags="0x0"><title>{titre}</title><description>{titre}</description>'
                 f'<CATEGORYMEM index="0" category="{dossiers.index(dossier) + 1}" />'
                 + (_axe("x", ay, ny, gros=gros) + _axe("y", ax, nx, "tr/min" if t != "duree_injection" else "", gros) if ny > 1 else _axe("x", ax, nx, "tr/min", gros))
                 + f'<XDFAXIS id="z"><EMBEDDEDDATA mmedtypeflags="0x{(0 if gros else 2) | signe:02X}" mmedaddress="0x{z:X}" mmedelementsizebits="16" '
                 f'mmedrowcount="{nx if ny > 1 else 1}" mmedcolcount="{ny if ny > 1 else nx}" mmedmajorstridebits="0" mmedminorstridebits="0" />'
                 f'<units>{escape(unite)}</units><decimalpl>2</decimalpl><outputtype>1</outputtype>'
                 f'<MATH equation="X*{fac}"><VAR id="X" /></MATH></XDFAXIS></XDFTABLE>')
    return "\n".join(s + ["</XDFFORMAT>", ""])


def _slug(t):
    return re.sub(r"[^\w.\-]+", "_", str(t))[:40] or "autre"


def index():
    try:
        return json.loads(INDEX.read_text(encoding="utf-8"))["packs"]
    except Exception:  # noqa
        return {}


def ecrire(logiciel, famille, lignes, vehicule="", prouvees=None):
    """Écrit le pack et met l'index à jour. Renvoie le chemin, ou None (trop peu de cartes, rien de nouveau)."""
    if not re.fullmatch(r"[\w.\-]{4,40}", str(logiciel or "")) or len(lignes) < MINI:
        return None
    fam = re.sub(r"^(EDC16)\w*$", r"\1", _slug(famille or "autre"))
    p, texte = DOSSIER / fam / f"{_slug(logiciel)}.xdf", xdf(logiciel, famille, lignes, prouvees)
    if p.exists() and p.read_text(encoding="utf-8") == texte:
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(texte, encoding="utf-8")
    d = index()
    d[str(logiciel)] = {"famille": famille, "vehicule": vehicule, "cartes": len(lignes), "sures": sum(l[6] == N.SUR for l in lignes),
                        "prouvees": len(prouvees or {}), "fichier": p.relative_to(DOSSIER).as_posix()}
    INDEX.write_text(json.dumps({"format": "mapgab-packs/1", "packs": dict(sorted(d.items()))}, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def chemin(logiciel):
    x = index().get(str(logiciel))
    p = (DOSSIER / x["fichier"]).resolve() if x else None
    return p if p and p.is_relative_to(DOSSIER.resolve()) and p.exists() else None


def reserves(data):
    """Packs faits pour UN logiciel précis (« reserve » : son identifiant interne) présent dans ce fichier : appliqués à l'ouverture
    comme une définition. Les autres passent par structure(), eux aussi sans rien cliquer."""
    d = bytes(data)
    return [str(p) for k, x in index().items() if len(str(x.get("reserve", ""))) > 8 and str(x["reserve"]).encode("latin-1", "ignore") in d
            and (p := chemin(k))]


TABLE = re.compile(r"<XDFTABLE .*?<title>(.*?)</title>.*?<XDFAXIS id=\"z\"><EMBEDDEDDATA [^>]*?mmedaddress=\"0x([0-9A-Fa-f]+)\""
                   r"[^>]*?mmedrowcount=\"(\d+)\" mmedcolcount=\"(\d+)\"", re.S)


def structure(data, cartes):
    """Map pack partagé de ce numéro de logiciel, lu comme les règles de structure : {offset: {type, niveau, raison, rang, sur}}.
    Vide s'il n'y en a pas, ou si moins de 80 % de ses cartes tombent juste sur celles trouvées dans ce fichier."""
    from html import unescape
    from .profils import numero_logiciel
    sw = numero_logiciel(bytes(data)) or ""
    p = chemin(sw) if sw and not index().get(sw, {}).get("reserve") else None
    if not p:
        return {}
    types, par, out, total = {v[0]: k for k, v in N.TYPES.items()}, {c.data_offset: c for c in cartes}, {}, 0
    for titre, adr, lig, col in TABLE.findall(p.read_text(encoding="utf-8")):
        m = N.MARQUE.search(unescape(titre))
        nom = unescape(titre)[:m.start()] if m else ""
        r = re.search(r" (\d+)$", nom)
        t = types.get(nom) or types.get(nom[:r.start()] if r else "")
        if not t:
            continue
        total += 1
        c = par.get(int(adr, 16))
        if c is not None and sorted((int(lig), int(col))) == sorted((c.nx, max(c.ny, 1))):
            out[c.offset] = {"type": t, "niveau": N.PROBABLE if m[1] == "probable" else N.SUR, "raison": f"map pack partagé du logiciel {sw}",
                             "rang": int(r[1]) if r and nom not in types else 1, "sur": 1}
    if total < 8 or len(out) < .8 * total:
        return {}
    for x in out.values():
        x["sur"] = sum(y["type"] == x["type"] for y in out.values())
    return out


def collecter(log=print):
    """Poste source, au démarrage : un pack pour chaque logiciel reconnu chez les autres et confirmé (contributions)."""
    from . import contributions as CB
    c, n = CB.communautaires(), 0
    for sw, l in c["structures"].items():
        bonnes = [x for x in l if isinstance(x, list) and len(x) == 9 and x[3] in N.TYPES and re.fullmatch(r"0x[0-9a-f]{1,8}", str(x[0]))
                  and all(isinstance(v, int) and 0 < v < 64 for v in (x[1], x[2], x[4], x[5])) and x[7] in "ABC" and x[8] in "<>"
                  and x[6] in (N.SUR, N.PROBABLE)]
        preuves = {a: 1 for a, k in (c["roles"].get(sw) or {}).get("cartes", {}).items() if k.get("statut") in ("sure", "certifiee", "confirmee")}
        if len(bonnes) == len(l) and ecrire(sw, c["familles"].get(sw) or "EDC16", bonnes, (index().get(sw) or {}).get("vehicule", ""), preuves):
            n += 1
    if n:
        log(f"Map packs partagés : {n} pack(s) mis à jour")
    return n
