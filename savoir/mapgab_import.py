"""
mapgab_import.py — Importeurs universels de définitions de cartographies.

Lit les principaux formats de définitions publics et les ramène tous à UN
format commun (classe Definition) que MapGab peut stocker et réutiliser,
quelle que soit la marque ou le calculateur :

  * TunerPro .xdf (XML)            — BMW, GM, Ford, Nissan, VAG, Fiat…
  * RomRaider .xml (ecu_defs, Nissan, Subaru…) avec héritage « base= »
  * EcuFlash .xml (Mitsubishi, Subaru…) avec <include> et <scaling>
  * ASAP2 .a2l (Damos/A2L constructeur : CHARACTERISTIC/AXIS_PTS/COMPU_METHOD)
  * me7-tools .xml (motifs de code C167 pour localiser les cartes ME7)

Python 3.10+, bibliothèque standard uniquement. Lecture seule.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, asdict
from pathlib import Path


@dataclass
class Axe:
    adresse: int | None = None
    n: int | None = None
    bits: int = 16
    signe: bool = False
    boutisme: str = "big"
    equation: str = "x"
    unite: str = ""
    valeurs_fixes: list | None = None   # axe « statique » (étiquettes)


@dataclass
class Definition:
    nom: str
    adresse: int | None
    type: str = "3D"              # constante / 2D / 3D
    nx: int = 1                   # colonnes
    ny: int = 1                   # lignes
    bits: int = 16
    signe: bool = False
    flottant: bool = False
    boutisme: str = "big"
    equation: str = "x"           # valeur physique = f(x brut)
    unite: str = ""
    symbole: str = ""             # nom constructeur (KFMIOP, K_MS_SOUND…)
    categorie_source: str = ""
    description: str = ""
    axe_x: Axe | None = None
    axe_y: Axe | None = None
    ordre_colonnes: bool = False  # True = stockage colonne par colonne

    def dict(self) -> dict:
        return asdict(self)


@dataclass
class Calibration:
    """Un jeu de définitions pour UN logiciel / ROM précis."""
    source: str                   # xdf / romraider / ecuflash / a2l / me7tools
    fichier: str
    marque: str = ""
    modele: str = ""
    moteur: str = ""
    calculateur: str = ""
    rom_id: str = ""
    id_adresse: int | None = None   # où lire l'identifiant dans le .bin
    id_chaine: str = ""             # ce qu'on doit y trouver
    taille_fichier: int | None = None
    decalage_adresse: int = 0       # adresse mémoire calculateur - position dans le .bin
    checksums: list = field(default_factory=list)
    definitions: list[Definition] = field(default_factory=list)


def _int(v, defaut=None):
    if v is None or v == "":
        return defaut
    v = str(v).strip()
    try:
        return int(v, 16) if v.lower().startswith("0x") else int(v)
    except ValueError:
        try:
            return int(v, 16)
        except ValueError:
            return defaut


def _hexint(v, defaut=None):
    """Adresses EcuFlash / RomRaider : hexadécimal avec ou sans 0x."""
    if v is None or v == "":
        return defaut
    try:
        return int(str(v).strip(), 16)
    except ValueError:
        return defaut


def _taille_fichier(txt: str | None) -> int | None:
    if not txt:
        return None
    m = re.match(r"\s*(\d+)\s*(kb|k|mb|m)?", txt.lower())
    if not m:
        return None
    n = int(m.group(1))
    return n * (1024 if m.group(2) in ("kb", "k") else 1024 * 1024 if m.group(2) in ("mb", "m") else 1)


def _lire_xml(chemin: Path) -> ET.Element | None:
    b = chemin.read_bytes()
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        t = b.decode("utf-16", errors="ignore")
    else:
        t = b.decode("utf-8", errors="ignore").lstrip("﻿")
    t = re.sub(r"<\?xml[^>]*\?>", "", t, count=1)
    t = re.sub(r"\sxmlns(:\w+)?=\"[^\"]*\"", "", t)       # supprime les espaces de noms
    t = re.sub(r"\s\w+:\w+=\"[^\"]*\"", "", t)
    if "<roms" in t and "</roms>" not in t:      # fragment RomRaider (ex. ScalingData.xml Nissan)
        t = t + "</roms>"
    try:
        return ET.fromstring(t)
    except ET.ParseError:
        try:   # certains fichiers ont plusieurs racines (<rom>…</rom><rom>…</rom>)
            return ET.fromstring("<racine>" + t + "</racine>")
        except ET.ParseError:
            return None


# ---------------------------------------------------------------------------
# TunerPro XDF
# ---------------------------------------------------------------------------

def _xdf_axe(ax: ET.Element, defauts: dict, base: int) -> tuple[Axe, int, bool]:
    emb = ax.find("EMBEDDEDDATA")
    a = Axe()
    n = _int(ax.findtext("indexcount"), 1) or 1
    cols = n
    colmaj = False
    if emb is not None:
        fl = _int(emb.get("mmedtypeflags"), 0) or 0
        a.adresse = _int(emb.get("mmedaddress"))
        if a.adresse is not None:
            a.adresse -= base
        a.bits = _int(emb.get("mmedelementsizebits"), defauts["bits"]) or defauts["bits"]
        a.signe = bool(fl & 0x01) or defauts["signe"]
        a.boutisme = "little" if (fl & 0x02 or defauts["lsb"]) else "big"
        colmaj = bool(fl & 0x04)
        rc = _int(emb.get("mmedrowcount"))
        cc = _int(emb.get("mmedcolcount"))
        if rc:
            n = rc
        if cc:
            cols = cc
    math = ax.find("MATH")
    if math is not None and math.get("equation"):
        a.equation = math.get("equation").replace("X", "x")
    a.unite = (ax.findtext("units") or "").strip()
    labels = [lb.get("value") for lb in ax.findall("LABEL")]
    if a.adresse is None and labels and any(l not in (None, "0.000000") for l in labels):
        a.valeurs_fixes = labels
    a.n = n
    return a, cols, colmaj


def lire_xdf(chemin: str | Path) -> Calibration | None:
    chemin = Path(chemin)
    r = _lire_xml(chemin)
    if r is None or r.tag != "XDFFORMAT":
        return None
    h = r.find("XDFHEADER")
    d = h.find("DEFAULTS") if h is not None else None
    defauts = {"bits": _int(d.get("datasizeinbits"), 8) if d is not None else 8,
               "signe": (d.get("signed") == "1") if d is not None else False,
               "lsb": (d.get("lsbfirst") == "1") if d is not None else False}
    bo = h.find("BASEOFFSET") if h is not None else None
    base = 0
    if bo is not None:
        base = _int(bo.get("offset"), 0) or 0
        if bo.get("subtract") == "1":
            base = -base
    cats = {}
    if h is not None:
        for c in h.findall("CATEGORY"):
            cats[_int(c.get("index"), -1)] = c.get("name", "")
    reg = h.find("REGION") if h is not None else None
    cal = Calibration("xdf", str(chemin))
    if reg is not None:
        cal.taille_fichier = _int(reg.get("size"))
    if h is not None:
        cal.calculateur = (h.findtext("description") or "").strip()[:200]
        for ck in r.findall("XDFCHECKSUM"):
            cal.checksums.append((ck.findtext("title") or "").strip())

    def categories(el):
        return " / ".join(cats.get(_int(c.get("category"), 0) - 1, "") or cats.get(_int(c.get("category"), 0), "")
                          for c in el.findall("CATEGORYMEM"))

    for t in r.findall("XDFTABLE"):
        axes = {ax.get("id"): ax for ax in t.findall("XDFAXIS")}
        if "z" not in axes:
            continue
        z, cols, colmaj = _xdf_axe(axes["z"], defauts, base)
        if z.adresse is None:
            continue
        dfn = Definition(nom=(t.findtext("title") or "").strip(), adresse=z.adresse,
                         bits=z.bits, signe=z.signe, boutisme=z.boutisme,
                         equation=z.equation, unite=z.unite,
                         description=(t.findtext("description") or "").strip(),
                         categorie_source=categories(t), ordre_colonnes=colmaj)
        ax_, _, _ = _xdf_axe(axes["x"], defauts, base) if "x" in axes else (None, 1, False)
        ay_, _, _ = _xdf_axe(axes["y"], defauts, base) if "y" in axes else (None, 1, False)
        dfn.nx = ax_.n if ax_ else 1
        dfn.ny = ay_.n if ay_ else 1
        dfn.axe_x = ax_ if ax_ and dfn.nx > 1 else None
        dfn.axe_y = ay_ if ay_ and dfn.ny > 1 else None
        dfn.type = "3D" if dfn.nx > 1 and dfn.ny > 1 else "2D" if dfn.nx * dfn.ny > 1 else "constante"
        m = re.match(r"^([A-Z][A-Z0-9_]{2,})\b", dfn.description)
        if m:
            dfn.symbole = m.group(1)
        cal.definitions.append(dfn)
    for c in r.findall("XDFCONSTANT"):
        emb = c.find("EMBEDDEDDATA")
        if emb is None or _int(emb.get("mmedaddress")) is None:
            continue
        fl = _int(emb.get("mmedtypeflags"), 0) or 0
        math = c.find("MATH")
        dfn = Definition(nom=(c.findtext("title") or "").strip(),
                         adresse=_int(emb.get("mmedaddress")) - base, type="constante",
                         bits=_int(emb.get("mmedelementsizebits"), defauts["bits"]) or 8,
                         signe=bool(fl & 1) or defauts["signe"],
                         boutisme="little" if (fl & 2 or defauts["lsb"]) else "big",
                         equation=(math.get("equation") if math is not None else "X").replace("X", "x"),
                         unite=(c.findtext("units") or "").strip(),
                         description=(c.findtext("description") or "").strip(),
                         categorie_source=categories(c))
        m = re.match(r"^([A-Z][A-Z0-9_]{2,})\b", dfn.description)
        if m:
            dfn.symbole = m.group(1)
        cal.definitions.append(dfn)
    return cal


# ---------------------------------------------------------------------------
# RomRaider / EcuFlash (héritage base= / <include>)
# ---------------------------------------------------------------------------

_STOCKAGE = {"uint8": (8, False, False), "int8": (8, True, False), "uint16": (16, False, False),
             "int16": (16, True, False), "uint32": (32, False, False), "int32": (32, True, False),
             "float": (32, True, True), "bloblist": (8, False, False)}


class _BaseRoms:
    """Index de toutes les <rom> d'un ensemble de fichiers, pour résoudre
    l'héritage (RomRaider : <rom base="X">, EcuFlash : <include>X</include>)."""

    def __init__(self):
        self.roms: dict[str, ET.Element] = {}
        self.fichier: dict[str, str] = {}
        self.scalings: dict[str, ET.Element] = {}

    def ajouter_fichier(self, chemin: Path):
        r = _lire_xml(chemin)
        if r is None:
            return
        roms = [r] if r.tag == "rom" else r.iter("rom")
        for rom in roms:
            xid = (rom.findtext("romid/xmlid") or "").strip()
            if xid:
                self.roms[xid] = rom
                self.fichier[xid] = str(chemin)
            for s in rom.findall("scaling"):
                if s.get("name"):
                    self.scalings[s.get("name")] = s
        for s in r.iter("scalingbase"):
            if s.get("name"):
                self.scalings[s.get("name")] = s

    def chaine(self, xid: str, vus=None) -> list[ET.Element]:
        """Liste [base la plus ancienne … rom] pour un xmlid."""
        vus = vus or set()
        rom = self.roms.get(xid)
        if rom is None or xid in vus:
            return []
        vus.add(xid)
        parents = []
        if rom.get("base"):
            parents += self.chaine(rom.get("base"), vus)
        for inc in rom.findall("include"):
            parents += self.chaine((inc.text or "").strip(), vus)
        return parents + [rom]


def _fusion_table(cible: dict, el: ET.Element):
    for k, v in el.attrib.items():
        cible[k] = v
    sc = el.find("scaling")
    if sc is not None:
        cible["_scaling_el"] = sc
    donnees = [e.text for e in el.findall("data")]
    if donnees:
        cible["_data"] = donnees
    enfants = cible.setdefault("_enfants", {})
    for i, ch in enumerate(el.findall("table")):
        ty, nm = (ch.get("type") or "").upper(), (ch.get("name") or "")
        if ty.startswith("X") or nm.upper() == "X":
            cle = "X"
        elif ty.startswith("Y") or "Y AXIS" in ty or nm.upper() == "Y":
            cle = "Y"
        else:
            cle = nm or str(i)
        _fusion_table(enfants.setdefault(cle, {}), ch)


def _scaling(t: dict, base: _BaseRoms, locaux: dict | None = None) -> dict:
    s = t.get("_scaling_el")
    attrs = dict(s.attrib) if s is not None else {}
    nom_ref = t.get("scaling") or attrs.get("base") or attrs.get("name")
    ref_el = (locaux or {}).get(nom_ref) if nom_ref else None
    if ref_el is None and nom_ref:
        ref_el = base.scalings.get(nom_ref)
    if ref_el is not None:
        ref = dict(ref_el.attrib)
        ref.update({k: v for k, v in attrs.items() if k != "name"})
        attrs = ref
    return attrs


def _def_romraider(nom: str, t: dict, base: _BaseRoms, endian_rom: str, locaux: dict | None = None) -> Definition | None:
    adr = _hexint(t.get("storageaddress") or t.get("address"))
    if adr is None:
        return None
    sc = _scaling(t, base, locaux)
    st = t.get("storagetype") or sc.get("storagetype") or "uint8"
    bits, signe, flot = _STOCKAGE.get(st.lower(), (8, False, False))
    endian = (t.get("endian") or sc.get("endian") or endian_rom or "big").lower()
    typ = (t.get("type") or "").upper()
    d = Definition(nom=nom, adresse=adr, bits=bits, signe=signe, flottant=flot,
                   boutisme="little" if endian.startswith("l") else "big",
                   equation=sc.get("expression") or sc.get("toexpr") or "x",
                   unite=sc.get("units", ""), categorie_source=t.get("category", ""))
    nx = _int(t.get("sizex")) or _int(t.get("elements"))
    ny = _int(t.get("sizey"))
    for cle, ch in (t.get("_enfants") or {}).items():
        ct = (ch.get("type") or ch.get("name") or cle).upper()
        csc = _scaling(ch, base, locaux)
        cst = ch.get("storagetype") or csc.get("storagetype") or "uint8"
        cb, cs, _ = _STOCKAGE.get(cst.lower(), (8, False, False))
        ax = Axe(adresse=_hexint(ch.get("storageaddress") or ch.get("address")),
                 n=_int(ch.get("elements")) or _int(ch.get("sizex")) or _int(ch.get("sizey")),
                 bits=cb, signe=cs, boutisme=d.boutisme,
                 equation=csc.get("expression") or csc.get("toexpr") or "x",
                 unite=csc.get("units", ""))
        if ax.adresse is None:
            vals = ch.get("_data")
            if vals:
                ax.valeurs_fixes, ax.n = vals, len(vals)
        if cle == "X":
            d.axe_x = ax
            nx = nx or ax.n
        else:
            d.axe_y = ax
            ny = ny or ax.n
    if "3D" in typ or (d.axe_x and d.axe_y):
        d.type = "3D"
        if d.axe_x is None and d.axe_y is not None and not nx:
            nx = 1
    elif "2D" in typ or d.axe_x or d.axe_y:
        d.type = "2D"
        if d.axe_y and not d.axe_x:          # EcuFlash/RomRaider 2D : axe « Y »
            d.axe_x, d.axe_y = d.axe_y, None
            nx = nx or ny
            ny = 1
    else:
        d.type = "constante"
    d.nx, d.ny = nx or 1, ny or 1
    if d.axe_x and not d.axe_x.n:
        d.axe_x.n = d.nx
    if d.axe_y and not d.axe_y.n:
        d.axe_y.n = d.ny
    if t.get("swapxy") == "true":
        d.ordre_colonnes = True
    return d


def lire_roms_xml(fichiers: list[Path], source: str = "romraider") -> list[Calibration]:
    """Charge un ensemble de fichiers RomRaider/EcuFlash et renvoie une
    Calibration par ROM concrète (celles qui ont un identifiant interne)."""
    base = _BaseRoms()
    for f in fichiers:
        base.ajouter_fichier(Path(f))
    sorties = []
    for xid, rom in base.roms.items():
        rid = rom.find("romid")
        if rid is None or not (rid.findtext("internalidaddress") or "").strip():
            continue          # ROM de base (modèle), pas un fichier réel
        tables: dict[str, dict] = {}
        locaux: dict = {}
        for r in base.chaine(xid):
            for sc in r.findall("scaling"):
                if sc.get("name"):
                    locaux[sc.get("name")] = sc
            for t in r.findall("table"):
                if t.get("name"):
                    _fusion_table(tables.setdefault(t.get("name"), {}), t)
        cal = Calibration(source, base.fichier[xid],
                          marque=(rid.findtext("make") or "").strip(),
                          modele=" ".join(x for x in ((rid.findtext("model") or "").strip(),
                                                       (rid.findtext("submodel") or "").strip(),
                                                       (rid.findtext("year") or "").strip()) if x),
                          calculateur=(rid.findtext("memmodel") or "").strip(),
                          rom_id=xid,
                          id_adresse=_hexint(rid.findtext("internalidaddress")),
                          id_chaine=(rid.findtext("internalidstring") or "").strip(),
                          taille_fichier=_taille_fichier(rid.findtext("filesize")))
        for ck in rom.iter("checksum"):
            cal.checksums.append(dict(ck.attrib))
        if rid.findtext("checksummodule"):
            cal.checksums.append({"module": rid.findtext("checksummodule")})
        endian = (rid.findtext("endian") or "").strip()
        for nom, t in tables.items():
            d = _def_romraider(nom, t, base, endian, locaux)
            if d:
                cal.definitions.append(d)
        sorties.append(cal)
    return sorties


# ---------------------------------------------------------------------------
# ASAP2 / A2L
# ---------------------------------------------------------------------------

_A2L_TYPES = {"UBYTE": (8, False, False), "SBYTE": (8, True, False), "UWORD": (16, False, False),
              "SWORD": (16, True, False), "ULONG": (32, False, False), "SLONG": (32, True, False),
              "FLOAT32_IEEE": (32, True, True)}


def _a2l_blocs(texte: str, mot: str) -> list[tuple[list[str], str]]:
    """Retourne [(entête_tokens, corps)] pour chaque /begin MOT … /end MOT."""
    res = []
    for m in re.finditer(r"/begin\s+" + mot + r"\b(.*?)/end\s+" + mot + r"\b", texte, re.S):
        corps = m.group(1)
        toks = re.findall(r'"[^"]*"|\S+', re.sub(r"/begin.*", "", corps, flags=re.S))
        res.append((toks, corps))
    return res


def _a2l_formule(cm: dict | None) -> str:
    if not cm:
        return "x"
    if cm["type"] == "IDENTICAL":
        return "x"
    if cm["type"] == "LINEAR" and cm.get("coeffs"):
        a, b = cm["coeffs"][:2]
        return f"x*{a}+{b}"
    if cm["type"] == "RAT_FUNC" and cm.get("coeffs") and len(cm["coeffs"]) == 6:
        a, b, c, d, e, f = cm["coeffs"]
        # phys -> brut : x = (a*p²+b*p+c)/(d*p²+e*p+f). Cas courant : a=d=e=0
        if a == 0 and d == 0 and e == 0 and b != 0:
            return f"(x*{f}-{c})/{b}"
        return f"RAT_FUNC({a},{b},{c},{d},{e},{f})"
    return "x"


def lire_a2l(chemin: str | Path) -> Calibration:
    chemin = Path(chemin)
    brut = chemin.read_bytes()
    try:
        t = brut.decode("utf-8")
    except UnicodeDecodeError:
        t = brut.decode("latin-1")
    t = re.sub(r"/\*.*?\*/", " ", t, flags=re.S)
    t = re.sub(r"//[^\n]*", " ", t)
    compu = {}
    for toks, corps in _a2l_blocs(t, "COMPU_METHOD"):
        if len(toks) >= 6:
            nom, typ, unite = toks[0], toks[2], toks[4].strip('"')
            cm = {"type": typ, "unite": unite}
            m = re.search(r"COEFFS\s+([-\d.eE+\s]+)", corps)
            if m:
                cm["coeffs"] = [float(v) for v in m.group(1).split()[:6]]
            m = re.search(r"COEFFS_LINEAR\s+([-\d.eE+]+)\s+([-\d.eE+]+)", corps)
            if m:
                cm["type"], cm["coeffs"] = "LINEAR", [float(m.group(1)), float(m.group(2))]
            compu[nom] = cm
    layouts = {}
    for toks, corps in _a2l_blocs(t, "RECORD_LAYOUT"):
        m = re.search(r"FNC_VALUES\s+\d+\s+(\w+)\s+(\w+)", corps)
        layouts[toks[0]] = {"type": m.group(1) if m else "UWORD",
                            "colonne": bool(m and "COLUMN" in m.group(2)),
                            "nx_inclus": "NO_AXIS_PTS_X" in corps,
                            "ny_inclus": "NO_AXIS_PTS_Y" in corps}
    axpts = {}
    for toks, corps in _a2l_blocs(t, "AXIS_PTS"):
        if len(toks) >= 8:
            axpts[toks[0]] = {"adresse": _int(toks[2]), "layout": toks[4], "compu": toks[6],
                              "n": _int(toks[7])}
    cal = Calibration("a2l", str(chemin))
    m = re.search(r"/begin\s+MODULE\s+(\S+)", t)
    if m:
        cal.calculateur = m.group(1)
    for toks, corps in _a2l_blocs(t, "CHARACTERISTIC"):
        if len(toks) < 7:
            continue
        nom, desc, typ, adr, lay, _, cmn = toks[:7]
        lt = layouts.get(lay, {"type": "UWORD", "colonne": False})
        bits, signe, flot = _A2L_TYPES.get(lt["type"], (16, False, False))
        cm = compu.get(cmn)
        d = Definition(nom=nom, symbole=nom, description=desc.strip('"'), adresse=_int(adr),
                       bits=bits, signe=signe, flottant=flot, equation=_a2l_formule(cm),
                       unite=(cm or {}).get("unite", ""), ordre_colonnes=lt["colonne"],
                       boutisme="little" if "BYTE_ORDER MSB_LAST" in t[:20000] else "big")
        axes = []
        for _, ac in [(None, a) for a in re.findall(r"/begin\s+AXIS_DESCR(.*?)/end\s+AXIS_DESCR", corps, re.S)]:
            at = re.findall(r'"[^"]*"|\S+', ac)
            ax = Axe(n=_int(at[3]) if len(at) > 3 else None, equation=_a2l_formule(compu.get(at[2])) if len(at) > 2 else "x")
            m2 = re.search(r"AXIS_PTS_REF\s+(\S+)", ac)
            if m2 and m2.group(1) in axpts:
                ap = axpts[m2.group(1)]
                ax.adresse, ax.n = ap["adresse"], ap["n"]
                apl = layouts.get(ap["layout"], {"type": "UWORD"})
                m3 = re.search(r"AXIS_PTS_X\s+\d+\s+(\w+)", t[t.find("RECORD_LAYOUT " + ap["layout"]):][:400]) if ap["layout"] else None
                ax.bits, ax.signe, _ = _A2L_TYPES.get(m3.group(1) if m3 else apl["type"], (16, False, False))
                ax.equation = _a2l_formule(compu.get(ap["compu"]))
            axes.append(ax)
        if typ == "VALUE":
            d.type = "constante"
        elif typ == "CURVE" and axes:
            d.type, d.axe_x, d.nx = "2D", axes[0], axes[0].n or 1
        elif typ == "MAP" and len(axes) >= 2:
            d.type, d.axe_x, d.axe_y = "3D", axes[0], axes[1]
            d.nx, d.ny = axes[0].n or 1, axes[1].n or 1
        else:
            d.type = typ.lower()
        for a in axes:
            a.boutisme = d.boutisme
        cal.definitions.append(d)
    # Adresses A2L = adresses mémoire du calculateur. On les ramène à des
    # positions dans le fichier .bin (TriCore : 0x80000000 / 0xA0000000…).
    adrs = [d.adresse for d in cal.definitions if d.adresse]
    if adrs and min(adrs) >= 0x10000000:
        dec = min(adrs) & 0xFFF00000
        dec = dec & 0xF0000000 if (min(adrs) - (dec & 0xF0000000)) < 0x1000000 else dec
        cal.decalage_adresse = dec
        for d in cal.definitions:
            if d.adresse is not None:
                d.adresse -= dec
            for a in (d.axe_x, d.axe_y):
                if a and a.adresse is not None:
                    a.adresse -= dec
    return cal


# ---------------------------------------------------------------------------
# me7-tools (motifs de code C167)
# ---------------------------------------------------------------------------

def lire_me7tools(dossier: str | Path) -> list[dict]:
    """Charge les définitions maplocator (une carte = un motif dans le code
    C167 qui charge l'adresse de la carte). Retourne des dict bruts utilisés
    par mapgab_savoir.localiser_me7()."""
    res = []
    for f in sorted(Path(dossier).rglob("*.xml")):
        if f.name == "mapdef.xsd":
            continue
        r = _lire_xml(f)
        if r is None or r.tag != "map":
            continue
        conv = r.find("conversion")
        adr = r.find("address")
        ln = r.find("length")
        d = {"id": r.findtext("id"), "marque": f.name.split(".")[-2].upper(),
             "motifs": [p.text.strip() for p in r.findall("pattern") if p.text],
             "facteur": float(conv.findtext("factor") or 1) if conv is not None else 1.0,
             "offset": float(conv.findtext("offset") or 0) if conv is not None else 0.0,
             "largeur": int(conv.findtext("width") or 1) if conv is not None else 1,
             "signe": (conv.findtext("signed") or "") == "true" if conv is not None else False,
             "facteur_alt": float(conv.findtext("alt/factor")) if conv is not None and conv.findtext("alt/factor") else None,
             "dpp_offset": _int(adr.findtext("dppOffset")) if adr is not None else None,
             "dpp": adr.findtext("dpp") if adr is not None else None,
             "offset_adresse": _int(adr.findtext("offset")) if adr is not None else None,
             "longueur_fixe": _int(ln.findtext("hardcoded")) if ln is not None else None,
             "axe_lignes": [i.text for i in r.findall("rowAxis/id")],
             "axe_colonnes": [i.text for i in r.findall("colAxis/id")],
             "apres_axe_col": (r.findtext("afterColAxis") or "") == "true",
             "apres_axe_lig": (r.findtext("afterRowAxis") or "") == "true"}
        res.append(d)
    return res


# ---------------------------------------------------------------------------
# Détection automatique du format
# ---------------------------------------------------------------------------

def importer(chemin: str | Path) -> list[Calibration]:
    """Importe un fichier ou un dossier de définitions, format détecté seul."""
    p = Path(chemin)
    fichiers = [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file()]
    res, xmls = [], []
    for f in fichiers:
        ext = f.suffix.lower()
        if ext == ".xdf":
            c = lire_xdf(f)
            if c and c.definitions:
                res.append(c)
        elif ext == ".a2l":
            c = lire_a2l(f)
            if c.definitions:
                res.append(c)
        elif ext == ".xml":
            xmls.append(f)
    if xmls:
        tete = xmls[0].read_bytes()[:3000].lower()
        source = "ecuflash" if b"<include>" in tete or b"toexpr" in tete else "romraider"
        res += lire_roms_xml(xmls, source)
    return res
