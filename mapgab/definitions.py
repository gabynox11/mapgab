"""Fichiers de définition de cartes : A2L (ASAP2), DAMOS (.dam), TunerPro (.xdf), listes CSV/TXT.

Chaque format est traduit en « spécifications » de cartes (nom, adresse, disposition, conversions),
puis instancié sur une image binaire en objets CarteDef, lisibles et modifiables comme les autres cartes."""
import re
import zlib
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np

TYPES = {"UBYTE": "u1", "SBYTE": "i1", "UWORD": "u2", "SWORD": "i2", "ULONG": "u4", "SLONG": "i4",
         "A_UINT64": "u8", "A_INT64": "i8", "FLOAT32_IEEE": "f4", "FLOAT64_IEEE": "f8"}


# ======================================================================
# Carte définie par un fichier de description
# ======================================================================
class CarteDef:
    """Même interface que maps.Carte : offset, data_offset, fin, nx, ny, axe_x, axe_y, lire(), encoder()."""

    def __init__(self, nom, desc, offset, data_offset, nx, ny, dtype, ordre, axe_x, axe_y,
                 conv=None, conv_x=None, conv_y=None, unite="", unite_x="", unite_y="", source=""):
        self.nom, self.categorie, self.offset, self.data_offset = nom, desc, offset, data_offset
        self.nx, self.ny, self.dt, self.ordre = nx, max(ny, 1), np.dtype(dtype), ordre
        self.axe_x, self.axe_y = [float(v) if self.dt.kind == "f" else int(v) for v in axe_x], \
                                 [float(v) if self.dt.kind == "f" else int(v) for v in axe_y]
        self.conv, self.conv_x, self.conv_y = conv, conv_x, conv_y
        self.unite, self.unite_x, self.unite_y, self.source = unite, unite_x, unite_y, source
        self.format = source.split(" ")[0] if source else "DEF"
        self.endian = "<" if self.dt.byteorder in ("<", "=", "|") else ">"
        self.pos_x = self.pos_y = None      # position des axes dans l'image (si stockés), et leur type
        self.dt_x = self.dt_y = None
        self.confiance = 1.0

    @property
    def taille(self):
        return self.nx * self.ny * self.dt.itemsize

    @property
    def fin(self):
        return self.data_offset + self.taille

    def lire(self, data):
        a = np.frombuffer(data, dtype=self.dt, count=self.nx * self.ny, offset=self.data_offset)
        if self.ny == 1:
            return a.reshape(1, self.nx)
        return a.reshape(self.nx, self.ny).T if self.ordre == "col" else a.reshape(self.ny, self.nx)

    def encoder(self, m):
        m = np.asarray(m, float)
        if self.dt.kind in "ui":
            info = np.iinfo(self.dt)
            m = np.clip(np.rint(m), info.min, info.max)
        m = m.astype(self.dt)
        return (m.ravel() if self.ny == 1 or self.ordre == "row" else m.T.ravel()).tobytes()

    def physique(self, data):
        f = self.conv or (lambda v: v)
        fx = self.conv_x or (lambda v: v)
        fy = self.conv_y or (lambda v: v)
        return (np.vectorize(f)(self.lire(data).astype(float)),
                [fx(v) for v in self.axe_x], [fy(v) for v in self.axe_y])


def _lineaire(a, b):
    return lambda v: a * v + b


def _plausible_axe(ax):
    return len(ax) < 2 or all(y >= x for x, y in zip(ax, ax[1:])) or all(y <= x for x, y in zip(ax, ax[1:]))


# ======================================================================
# A2L
# ======================================================================
_JETON = re.compile(r'"(?:[^"\\]|\\.)*"|/\*.*?\*/|//[^\n]*|/begin|/end|[^\s"/]+(?:/(?![*/])[^\s"/]*)*|/', re.S)


def _jetons(texte):
    """Découpe en jetons en traitant chaînes et commentaires ensemble (un "/*" dans une chaîne n'est pas un commentaire)."""
    return [t for t in _JETON.findall(texte) if not (t.startswith("/*") or t.startswith("//"))]


def _blocs(jetons, types):
    """Extrait les blocs /begin TYPE ... /end TYPE (non imbriqués du même type)."""
    out, i, n = [], 0, len(jetons)
    while i < n:
        if jetons[i] == "/begin" and i + 1 < n and jetons[i + 1] in types:
            t, j, prof = jetons[i + 1], i + 2, 1
            while j < n and prof:
                if jetons[j] == "/begin":
                    prof += 1
                elif jetons[j] == "/end":
                    prof -= 1
                j += 1
            out.append((t, jetons[i + 2:j - 1]))
            i = j
        else:
            i += 1
    return out


def _sans_sousblocs(tok):
    """Sépare les jetons de premier niveau et les sous-blocs."""
    plat, sous, i = [], [], 0
    while i < len(tok):
        if tok[i] == "/begin":
            t, j, prof = tok[i + 1], i + 2, 1
            while j < len(tok) and prof:
                if tok[j] == "/begin":
                    prof += 1
                elif tok[j] == "/end":
                    prof -= 1
                j += 1
            sous.append((t, tok[i + 2:j - 1]))
            i = j
        else:
            plat.append(tok[i]); i += 1
    return plat, sous


def _nombre(s):
    s = s.strip()
    return int(s, 16) if s.lower().startswith("0x") else float(s)


def _kw(plat, mot, n):
    for i, t in enumerate(plat):
        if t == mot:
            return plat[i + 1:i + 1 + n]
    return None


def lire_a2l(chemin):
    tok = _jetons(Path(chemin).read_text(encoding="latin-1", errors="ignore"))
    big = True
    for _, b in _blocs(tok, {"MOD_COMMON"}):
        p, _ = _sans_sousblocs(b)
        bo = _kw(p, "BYTE_ORDER", 1)
        if bo:
            big = bo[0] in ("MSB_FIRST", "BIG_ENDIAN")
    epk = ""
    for _, b in _blocs(tok, {"MOD_PAR"}):
        p, _ = _sans_sousblocs(b)
        e = _kw(p, "EPK", 1)
        if e:
            epk = e[0].strip('"')
    tous = _blocs(tok, {"RECORD_LAYOUT", "COMPU_METHOD", "AXIS_PTS", "CHARACTERISTIC", "COMPU_VTAB"})
    layouts, convs, axes, carac = {}, {}, {}, []
    for t, b in tous:
        p, sous = _sans_sousblocs(b)
        if t == "RECORD_LAYOUT":
            ent = {}
            i = 1
            while i < len(p):
                k = p[i]
                if k in ("FNC_VALUES", "AXIS_PTS_X", "AXIS_PTS_Y", "NO_AXIS_PTS_X", "NO_AXIS_PTS_Y",
                         "SRC_ADDR_X", "SRC_ADDR_Y", "RIP_ADDR_X", "RIP_ADDR_Y", "RIP_ADDR_W", "OFFSET_X", "OFFSET_Y",
                         "SHIFT_OP_X", "SHIFT_OP_Y", "DIST_OP_X", "DIST_OP_Y", "IDENTIFICATION"):
                    try:
                        ent[k] = (int(p[i + 1]), p[i + 2], p[i + 3] if i + 3 < len(p) else "")
                    except (ValueError, IndexError):
                        pass
                    i += 3
                elif k == "RESERVED":
                    try:
                        ent.setdefault("RESERVED", []).append((int(p[i + 1]), p[i + 2]))
                    except (ValueError, IndexError):
                        pass
                    i += 3
                elif k in ("FIX_NO_AXIS_PTS_X", "FIX_NO_AXIS_PTS_Y"):
                    ent[k] = int(p[i + 1]); i += 2
                else:
                    i += 1
            layouts[p[0]] = ent
        elif t == "COMPU_METHOD":
            nom, typ, unite = p[0], p[2] if len(p) > 2 else "", p[4].strip('"') if len(p) > 4 else ""
            f = None
            c = _kw(p, "COEFFS", 6)
            if c and typ == "RAT_FUNC":
                a, b_, cc, d, e, ff = map(float, c)
                if a == 0 and d == 0 and e == 0 and b_:
                    f = _lineaire(ff / b_, -cc / b_)         # phys = (raw*f - c) / b
            cl = _kw(p, "COEFFS_LINEAR", 2)
            if cl and typ == "LINEAR":
                f = _lineaire(float(cl[0]), float(cl[1]))
            convs[nom] = (f, unite)
        elif t == "AXIS_PTS":
            try:
                axes[p[0]] = {"adr": _nombre(p[2]), "layout": p[4], "conv": p[6], "max": int(float(p[7])),
                              "bo": (_kw(p, "BYTE_ORDER", 1) or [None])[0]}
            except (IndexError, ValueError):
                pass
        elif t == "CHARACTERISTIC":
            if len(p) < 9 or p[2] not in ("MAP", "CURVE", "VALUE", "VAL_BLK"):
                continue
            try:
                c = {"nom": p[0], "desc": p[1].strip('"'), "type": p[2], "adr": _nombre(p[3]), "layout": p[4],
                     "conv": p[6], "bo": (_kw(p, "BYTE_ORDER", 1) or [None])[0], "axes": [],
                     "nombre": int(_kw(p, "NUMBER", 1)[0]) if _kw(p, "NUMBER", 1) else None}
            except (IndexError, ValueError):
                continue
            for st, sb in sous:
                if st != "AXIS_DESCR":
                    continue
                sp, _ = _sans_sousblocs(sb)
                ax = {"attr": sp[0], "conv": sp[2], "max": int(float(sp[3])),
                      "ref": (_kw(sp, "AXIS_PTS_REF", 1) or [None])[0],
                      "fix": _kw(sp, "FIX_AXIS_PAR", 3), "fixd": _kw(sp, "FIX_AXIS_PAR_DIST", 3)}
                c["axes"].append(ax)
            carac.append(c)
    return {"format": "A2L", "epk": epk, "big": big, "layouts": layouts, "convs": convs, "axes": axes, "carac": carac}


def _aligne(pos, taille):
    return pos + (-pos % taille) if taille in (2, 4, 8) else pos


def _lire_val(data, pos, typ, big):
    dt = np.dtype(("<" if not big else ">") + TYPES.get(typ, "u2"))
    return np.frombuffer(data, dt, 1, pos)[0], dt


def _instancier_a2l(D, data, base):
    out = []
    for c in D["carac"]:
        if c["type"] not in ("MAP", "CURVE"):
            continue
        L = D["layouts"].get(c["layout"])
        if not L or "FNC_VALUES" not in L:
            continue
        big = D["big"] if c["bo"] is None else c["bo"] in ("MSB_FIRST", "BIG_ENDIAN")
        o = int(c["adr"]) - base
        if not 0 <= o < len(data):
            continue
        try:
            dims, valeurs_axes, conv_axes, unites_axes = [], [], [], []
            pos = o
            elems = sorted([(v[0], k, v) for k, v in L.items() if isinstance(v, tuple)], key=lambda e: e[0])
            compte = {}
            for ax_i, ax in enumerate(c["axes"][:2]):
                xy = "XY"[ax_i]
                if ax["attr"] == "COM_AXIS" and ax["ref"] in D["axes"]:
                    A = D["axes"][ax["ref"]]
                    LA = D["layouts"].get(A["layout"], {})
                    pa = int(A["adr"]) - base
                    abig = big if A["bo"] is None else A["bo"] in ("MSB_FIRST", "BIG_ENDIAN")
                    n = A["max"]
                    if "NO_AXIS_PTS_X" in LA:
                        v, dtn = _lire_val(data, pa, LA["NO_AXIS_PTS_X"][1], abig)
                        n, pa = int(v), pa + dtn.itemsize
                    elif "FIX_NO_AXIS_PTS_X" in LA:
                        n = LA["FIX_NO_AXIS_PTS_X"]
                    typ = LA.get("AXIS_PTS_X", (0, "UWORD"))[1]
                    dta = np.dtype((">" if abig else "<") + TYPES.get(typ, "u2"))
                    pa = _aligne(pa, dta.itemsize)
                    vals = np.frombuffer(data, dta, n, pa).tolist()
                    compte[xy] = ("ext", n, vals, A["conv"], pa, dta)
                elif ax["attr"] in ("FIX_AXIS",):
                    if ax["fix"]:
                        o0, sh, n = (int(_nombre(x)) for x in ax["fix"])
                        vals = [o0 + i * (1 << sh) for i in range(n)]
                    elif ax["fixd"]:
                        o0, d, n = (_nombre(x) for x in ax["fixd"])
                        vals = [o0 + i * d for i in range(int(n))]
                    else:
                        raise ValueError
                    compte[xy] = ("ext", len(vals), vals, ax["conv"])
                else:
                    compte[xy] = ("int", L.get(f"FIX_NO_AXIS_PTS_{xy}"), None, ax["conv"])
            # lecture séquentielle de l'enregistrement
            n_int = {}
            for _, k, v in elems:
                typ = v[1]
                dt = np.dtype((">" if big else "<") + TYPES.get(typ, "u2"))
                if k.startswith("NO_AXIS_PTS_"):
                    pos = _aligne(pos, dt.itemsize)
                    n_int[k[-1]] = int(np.frombuffer(data, dt, 1, pos)[0]); pos += dt.itemsize
                elif k.startswith("AXIS_PTS_"):
                    xy = k[-1]
                    if xy not in compte:
                        continue
                    n = n_int.get(xy) or compte[xy][1] or c["axes"]["XY".index(xy)]["max"]
                    if n <= 0 or n > 512:
                        raise ValueError
                    pos = _aligne(pos, dt.itemsize)
                    vals = np.frombuffer(data, dt, n, pos).tolist()
                    compte[xy] = ("lu", n, vals, compte[xy][3], pos, dt)
                    pos += n * dt.itemsize
                elif k == "FNC_VALUES":
                    pos = _aligne(pos, dt.itemsize)
                    data_pos, dtf, ordre = pos, dt, "row" if v[2] == "ROW_DIR" else "col"
                    nx = compte["X"][1] if "X" in compte else (c["nombre"] or 1)
                    nx = n_int.get("X") or nx
                    ny = (n_int.get("Y") or compte["Y"][1]) if "Y" in compte else 1
                    if not nx or nx > 512 or not ny or ny > 512:
                        raise ValueError
                    pos += nx * ny * dt.itemsize
                else:
                    pos = _aligne(pos, dt.itemsize) + dt.itemsize
            ax_x = compte["X"][2] if "X" in compte else list(range(nx))
            ax_y = compte["Y"][2] if "Y" in compte else []
            if ax_x is None or (ny > 1 and ax_y is None) or not _plausible_axe(ax_x) or not _plausible_axe(ax_y or []):
                continue
            if data_pos + nx * ny * dtf.itemsize > len(data):
                continue
            cv, un = D["convs"].get(c["conv"], (None, ""))
            cx, ux = D["convs"].get(compte["X"][3], (None, "")) if "X" in compte else (None, "")
            cy, uy = D["convs"].get(compte["Y"][3], (None, "")) if "Y" in compte else (None, "")
            cd = CarteDef(c["nom"], c["desc"], o, data_pos, len(ax_x), max(1, len(ax_y)), dtf, ordre, ax_x, ax_y,
                          cv, cx, cy, un, ux, uy, "A2L")
            for xy, attr in (("X", "x"), ("Y", "y")):
                if xy in compte and len(compte[xy]) > 4:
                    setattr(cd, "pos_" + attr, compte[xy][4]); setattr(cd, "dt_" + attr, compte[xy][5])
            out.append(cd)
        except (ValueError, IndexError, KeyError, TypeError):
            continue
    return out


# ======================================================================
# DAMOS (.dam, ASAP2DAM)
# ======================================================================
_DAM_SPZ = re.compile(r"(\d+), /SPZ, ([^,]+), \{([^}]*)\}, (\d+), \$([0-9A-Fa-f]+)")
_DAM_L = re.compile(r"/(SPW|SPX|SPY|FKX|FKY), ([^\n;]*)")


def lire_dam(chemin):
    t = Path(chemin).read_text(encoding="latin-1", errors="ignore")
    m = re.search(r"/EPK, \{([^}]*)\}", t)
    ent = {}
    for bloc in re.split(r";\s*\n", t):
        s = _DAM_SPZ.search(bloc)
        if not s:
            continue
        e = {"id": int(s.group(1)), "nom": s.group(2).strip(), "desc": s.group(3), "type": int(s.group(4)),
             "adr": int(s.group(5), 16)}
        for k, v in _DAM_L.findall(bloc):
            e[k] = [x.strip() for x in v.split(",")]
        ent[e["id"]] = e
    return {"format": "DAMOS", "epk": m.group(1) if m else "", "entrees": ent}


def _conv_dam(spw):
    """Conversion linéaire déduite des bornes physiques et de la taille (DAMOS)."""
    try:
        taille, mn, mx = int(spw[1]), float(spw[2]), float(spw[3])
    except (ValueError, IndexError, TypeError):
        return None, 2
    nb = abs(taille) or 2
    if mx <= mn:
        return None, nb
    lo, hi = (-(1 << (8 * nb - 1)), (1 << (8 * nb - 1)) - 1) if taille < 0 else (0, (1 << (8 * nb)) - 1)
    f = (mx - mn) / (hi - lo)
    return _lineaire(f, mn - lo * f), nb


def _dt_dam(spw, little):
    try:
        t = int(spw[1])
    except (ValueError, IndexError, TypeError):
        t = 2
    return np.dtype(("<" if little else ">") + ("i" if t < 0 else "u") + str(abs(t) or 2))


def _instancier_dam(D, data, base):
    E = D["entrees"]
    # ordre des octets : on teste sur les cartes à compteur intégré
    votes = 0
    for e in list(E.values())[:4000]:
        if e["type"] in (2, 3) and e.get("FKX"):
            o = e["adr"] - base
            if 0 <= o < len(data) - 2:
                fk = int(e["FKX"][0] or 0)
                if fk:
                    votes += (int.from_bytes(data[o:o + 2], "little") == fk) - (int.from_bytes(data[o:o + 2], "big") == fk)
    little = votes >= 0
    bo = "<" if little else ">"

    def axe_ext(ref):
        A = E.get(int(ref)) if ref and ref.isdigit() else None
        if not A:
            return None
        n = int(A.get("FKX", ["0"])[0] or 0)
        dta = _dt_dam(A.get("SPX"), little)
        o = A["adr"] - base
        if not n or not 0 <= o < len(data):
            return None
        vals = np.frombuffer(data, dta, n, o).tolist()
        if vals and (vals[0] == n or not _plausible_axe(vals)):   # compteur en tête
            o += dta.itemsize
            vals = np.frombuffer(data, dta, n, o).tolist()
        return vals, dta, o

    out = []
    for e in E.values():
        typ, o = e["type"], e["adr"] - base
        if typ not in (2, 3, 4, 5, 7, 8) or not 0 <= o < len(data) - 4:
            continue
        try:
            dtw = _dt_dam(e.get("SPW"), little)
            dtx, dty = _dt_dam(e.get("SPX"), little), _dt_dam(e.get("SPY"), little)
            fkx, fky = int(e.get("FKX", ["0"])[0] or 0), int(e.get("FKY", ["0"])[0] or 0)
            if typ in (2, 3):                                     # axes intégrés : [nx][ny][X][Y][W]
                p = o
                nx = int(np.frombuffer(data, dtx, 1, p)[0]); p += dtx.itemsize
                ny = 1
                if typ == 3:
                    ny = int(np.frombuffer(data, dty, 1, p)[0]); p += dty.itemsize
                if not (1 < nx <= 64) or not (1 <= ny <= 64):
                    continue
                p = _aligne(p, dtx.itemsize)
                posx = p
                ax = np.frombuffer(data, dtx, nx, p).tolist(); p += nx * dtx.itemsize
                ay, posy = [], None
                if typ == 3:
                    p = _aligne(p, dty.itemsize)
                    posy = p
                    ay = np.frombuffer(data, dty, ny, p).tolist(); p += ny * dty.itemsize
                p = _aligne(p, dtw.itemsize)
            elif typ in (4, 5):                                   # courbe / carte à axe fixe (pas d'axe stocké)
                nx, ny = fkx, max(1, fky)
                if not (1 < nx <= 1024):
                    continue
                ax, ay, p = list(range(nx)), list(range(ny)) if ny > 1 else [], o
                posx = posy = None
                e = dict(e, SPX=None, SPY=None)
            else:                                                 # axes partagés (groupe)
                rx = e.get("SPX", [None] * 5)[4] if len(e.get("SPX", [])) > 4 else None
                ry = e.get("SPY", [None] * 5)[4] if len(e.get("SPY", [])) > 4 else None
                gx = axe_ext(rx)
                if not gx:
                    continue
                ax, nx, posx, dtx = gx[0], len(gx[0]), gx[2], gx[1]
                ay, ny, posy = [], 1, None
                if typ == 8:
                    gy = axe_ext(ry)
                    if not gy:
                        continue
                    ay, ny, posy, dty = gy[0], len(gy[0]), gy[2], gy[1]
                p = o
            if not _plausible_axe(ax) or not _plausible_axe(ay):
                continue
            if p + nx * ny * dtw.itemsize > len(data):
                continue
            cv, _ = _conv_dam(e.get("SPW"))
            cx, _ = _conv_dam(e.get("SPX"))
            cy, _ = _conv_dam(e.get("SPY"))
            c = CarteDef(e["nom"], e["desc"], o, p, nx, ny, dtw, "col", ax, ay, cv, cx, cy, source="DAMOS")
            if ny > 1:   # sens de rangement : on garde le plus « lisse »
                r = CarteDef(e["nom"], e["desc"], o, p, nx, ny, dtw, "row", ax, ay, cv, cx, cy, source="DAMOS")
                lis = lambda m: np.abs(np.diff(m, axis=0)).sum() + np.abs(np.diff(m, axis=1)).sum()
                if lis(r.lire(data).astype(float)) < lis(c.lire(data).astype(float)):
                    c = r
            c.pos_x, c.dt_x = posx, dtx if posx is not None else None
            c.pos_y, c.dt_y = posy, dty if posy is not None else None
            out.append(c)
        except (ValueError, IndexError):
            continue
    return out


# ======================================================================
# TunerPro XDF
# ======================================================================
def lire_xdf(chemin):
    try:
        racine = ET.parse(chemin).getroot()
    except ET.ParseError:
        return {"format": "XDF", "tables": []}
    tables = []
    for t in racine.iter("XDFTABLE"):
        nom = (t.findtext("title") or "").strip()
        axes = {}
        for a in t.findall("XDFAXIS"):
            ed = a.find("EMBEDDEDDATA")
            math = a.find("MATH")
            axes[a.get("id")] = {
                "adr": int(ed.get("mmedaddress", "0"), 16) if ed is not None and ed.get("mmedaddress") else None,
                "bits": int(ed.get("mmedelementsizebits", "8")) if ed is not None else 8,
                "flags": int(ed.get("mmedtypeflags", "0"), 16) if ed is not None and ed.get("mmedtypeflags") else 0,
                "lignes": int(ed.get("mmedrowcount", "1")) if ed is not None and ed.get("mmedrowcount") else 1,
                "cols": int(ed.get("mmedcolcount", "1")) if ed is not None and ed.get("mmedcolcount") else 1,
                "n": int(a.findtext("indexcount") or 0),
                "eq": math.get("equation") if math is not None else "X",
                "labels": [float(l.get("value")) for l in a.findall("LABEL") if _num(l.get("value"))],
                "unite": a.findtext("units") or ""}
        if "z" in axes:
            tables.append({"nom": nom, "desc": (t.findtext("description") or "").strip(), "axes": axes})
    consts = []
    for t in racine.iter("XDFCONSTANT"):
        ed, math = t.find("EMBEDDEDDATA"), t.find("MATH")
        if ed is not None and ed.get("mmedaddress"):
            fl = int(ed.get("mmedtypeflags", "0"), 16)
            consts.append({"nom": (t.findtext("title") or "").strip(), "adr": int(ed.get("mmedaddress"), 16), "unite": t.findtext("units") or "",
                           "conv": _eq(math.get("equation")) if math is not None else None,
                           "dt": ("<" if fl & 2 else ">") + ("i" if fl & 1 else "u") + str(max(1, int(ed.get("mmedelementsizebits", "8")) // 8))})
    # « fichier=XXXX » dans la description de l'en-tête : définition faite pour CE logiciel seulement, jamais appliquée à un autre
    m = re.search(r"\bfichier=(\S{9,40})", racine.findtext("XDFHEADER/description") or "")
    return {"format": "XDF", "tables": tables, "constantes": consts, "epk": m[1] if m else "", "exclusif": bool(m)}


def _num(s):
    try:
        float(s); return True
    except (TypeError, ValueError):
        return False


def _eq(eq):
    eq = (eq or "X").replace("^", "**")
    if not re.fullmatch(r"[\sXx0-9\.\+\-\*/\(\)]+", eq):
        return None
    try:
        a = eval(eq.replace("x", "X"), {"__builtins__": {}}, {"X": 1.0}) - eval(eq.replace("x", "X"), {"__builtins__": {}}, {"X": 0.0})
        b = eval(eq.replace("x", "X"), {"__builtins__": {}}, {"X": 0.0})
        return _lineaire(a, b)
    except Exception:  # noqa
        return None


def _instancier_xdf(D, data, base):
    out = []
    for t in D["tables"]:
        z = t["axes"]["z"]
        if z["adr"] is None:
            continue
        o = z["adr"] - base
        nb = max(1, z["bits"] // 8)
        signe = bool(z["flags"] & 1)
        lsb = bool(z["flags"] & 2)
        dt = np.dtype(("<" if lsb else ">") + ("i" if signe else "u") + str(nb))
        ny, nx = z["lignes"], z["cols"]
        if o < 0 or o + nx * ny * nb > len(data) or nx * ny < 2:
            continue

        def axe(k, n):
            a = t["axes"].get(k)
            if not a:
                return list(range(n)), None, ""
            f = _eq(a["eq"])
            if a["adr"] is not None:
                ao = a["adr"] - base
                adt = np.dtype(("<" if a["flags"] & 2 else ">") + ("i" if a["flags"] & 1 else "u") + str(max(1, a["bits"] // 8)))
                if 0 <= ao < len(data):
                    return np.frombuffer(data, adt, n, ao).tolist(), f, a["unite"]
            if len(a["labels"]) == n:
                return a["labels"], None, a["unite"]
            return list(range(n)), None, a["unite"]
        ax, fx, ux = axe("x", nx)
        ay, fy, uy = axe("y", ny) if ny > 1 else ([], None, "")
        ordre = "col" if z["flags"] & 4 else "row"      # TunerPro 0x04 = rangée colonne par colonne (EDC15/16/17)
        out.append(CarteDef(t["nom"], t["desc"], o, o, nx, ny, dt, ordre, ax, ay, _eq(z["eq"]), fx, fy,
                            z["unite"], ux, uy, "XDF"))
    return out


# ======================================================================
# CSV / TXT (nom + adresse seulement)
# ======================================================================
LIGNE_CSV = re.compile(r"([A-Za-z][\w\.\[\]]{3,})[^\n]*?\b(?:0x|\$)?([0-9A-Fa-f]{5,8})\b")


def lire_csv(chemin):
    out = []
    for ligne in Path(chemin).read_text(encoding="latin-1", errors="ignore").splitlines()[:50000]:
        m = LIGNE_CSV.search(ligne)
        if m and "_" in m.group(1):
            out.append((m.group(1), int(m.group(2), 16)))
    return {"format": "CSV", "noms": out, "epk": ""}


# ======================================================================
# Entrée commune
# ======================================================================
def lire_kp(chemin):
    """Map pack WinOLS (.kp), converti par xdfkit."""
    from .mappack import lire_kp as _l
    return _l(chemin)


EXT_DEF = {".a2l": lire_a2l, ".dam": lire_dam, ".xdf": lire_xdf, ".kp": lire_kp, ".csv": lire_csv, ".txt": lire_csv}


def lire_definition(chemin):
    from .pc_fichiers import trouver
    f = EXT_DEF.get(Path(chemin).suffix.lower())
    return f(trouver(chemin)) if f else None


def instancier(D, data, base_image=0, cartes_trouvees=None):
    """Place la définition sur l'image : essaie plusieurs bases d'adresse et garde la meilleure.
    -> (liste de cartes, base retenue)"""
    if D is None:
        return [], 0
    bases = [base_image, 0, 0x80000000, 0xA0000000, 0x800000, 0x400000, 0x1000000, 0x80000, 0x10000000,
             0x80040000, 0xA0040000, 0x80800000]
    bases = list(dict.fromkeys(bases))
    meilleur, bbase = [], base_image
    for b in bases:
        if D["format"] == "A2L":
            r = _instancier_a2l(D, data, b)
        elif D["format"] == "DAMOS":
            r = _instancier_dam(D, data, b)
        elif D["format"] == "XDF":
            r = _instancier_xdf(D, data, b)
        else:   # CSV : on nomme les cartes trouvées automatiquement
            par = {}
            for c in cartes_trouvees or []:
                par[c.offset] = c; par[c.data_offset] = c
            r = []
            for nom, adr in D["noms"]:
                c = par.get(adr - b)
                if c is not None:
                    c.nom = nom; r.append(c)
        if len(r) > len(meilleur):
            meilleur, bbase = r, b
        if len(meilleur) > 50 and b == base_image:
            break
    return meilleur, bbase


def compresser(arr) -> bytes:
    return zlib.compress(np.asarray(arr).astype("<f8").tobytes(), 6)


def decompresser(b: bytes, forme):
    return np.frombuffer(zlib.decompress(b), "<f8").reshape(forme)


# ======================================================================
# Transfert d'une définition vers un autre logiciel de la même famille
# ======================================================================
def _copie(c, delta, delta_x, delta_y, B, confiance, methode=""):
    n = CarteDef(c.nom, c.categorie, c.offset + delta, c.data_offset + delta, c.nx, c.ny, c.dt, c.ordre,
                 c.axe_x, c.axe_y, c.conv, c.conv_x, c.conv_y, c.unite, c.unite_x, c.unite_y, c.source + " transféré")
    for a, d in (("x", delta_x), ("y", delta_y)):
        pos, dt = getattr(c, "pos_" + a), getattr(c, "dt_" + a)
        if pos is None or dt is None or d is None:
            continue
        p = pos + d
        k = c.nx if a == "x" else c.ny
        if 0 <= p and p + k * dt.itemsize <= len(B):
            v = np.frombuffer(B, dt, k, p).tolist()
            if _plausible_axe(v) and len(set(v)) > 1:
                setattr(n, "axe_" + a, [float(x) if dt.kind == "f" else int(x) for x in v])
                setattr(n, "pos_" + a, p); setattr(n, "dt_" + a, dt)
    n.confiance = round(confiance, 3)
    n.methode = methode
    return n


def _corr(u, v):
    u, v = np.asarray(u, float).ravel(), np.asarray(v, float).ravel()
    if u.shape != v.shape or not len(u):
        return 0.0
    if u.std() == 0 or v.std() == 0:
        return 1.0 if np.allclose(u, v, rtol=0.05) else 0.0
    return float(np.corrcoef(u, v)[0, 1])


def _unique(B, motif, debut=0):
    i = B.find(motif, debut)
    if i < 0:
        return []
    out = [i]
    j = B.find(motif, i + 1)
    while j >= 0 and len(out) < 6:
        out.append(j); j = B.find(motif, j + 1)
    return out


_CACHE_NCC = {}


def _signal(B, zone, dt):
    cle = (id(B), zone, dt.str)
    if cle not in _CACHE_NCC:
        out = []
        for align in range(dt.itemsize):
            a0 = zone[0] + align
            n = (zone[1] - a0) // dt.itemsize
            with np.errstate(invalid="ignore", over="ignore"):
                sig = np.nan_to_num(np.frombuffer(B, dt, n, a0).astype(float), nan=0.0, posinf=0.0, neginf=0.0)
            if dt.kind == "f":
                sig = np.clip(sig, -1e12, 1e12)
            c1 = np.concatenate([[0], np.cumsum(sig)]); c2 = np.concatenate([[0], np.cumsum(sig * sig)])
            out.append((a0, sig, c1, c2, np.fft.rfft(sig, 1 << int(np.ceil(np.log2(len(sig) + 4096))))))
        _CACHE_NCC.clear()
        _CACHE_NCC[cle] = out
    return _CACHE_NCC[cle]


def _cherche_ncc(B, zone, c, v_src):
    """Corrélation normalisée du bloc de valeurs (dans l'ordre de stockage) sur toute la zone ; pic unique exigé."""
    brut = np.frombuffer(c.encoder(v_src), c.dt).astype(float)
    m = len(brut)
    p = brut - brut.mean()
    np_ = np.sqrt((p * p).sum())
    if np_ == 0:
        return None
    meilleurs = []
    for a0, sig, c1, c2, F in _signal(B, zone, c.dt):
        L = len(sig) - m + 1
        if L <= 0:
            continue
        nfft = 2 * (len(F) - 1)
        P = np.fft.rfft(p[::-1], nfft)
        num = np.fft.irfft(F * P, nfft)[m - 1:m - 1 + L]
        s1 = c1[m:m + L] - c1[:L]; s2 = c2[m:m + L] - c2[:L]
        var = s2 - s1 * s1 / m
        den = np.sqrt(np.maximum(var, 1e-12)) * np_
        ncc = np.where(var > 1e-9, num / den, 0)
        k = int(np.argmax(ncc))
        meilleurs.append((float(ncc[k]), a0 + k * c.dt.itemsize, ncc, a0))
    if not meilleurs:
        return None
    meilleurs.sort(key=lambda x: -x[0])
    best, pos, ncc, a0 = meilleurs[0]
    if best < 0.985:
        return None
    # unicité : aucun autre pic proche (hors voisinage immédiat) dans aucun alignement
    k = (pos - a0) // c.dt.itemsize
    autre = np.concatenate([ncc[:max(0, k - m)], ncc[k + m:]]) if len(ncc) > 2 * m else np.array([0])
    second = max([float(autre.max()) if len(autre) else 0] + [x[0] for x in meilleurs[1:]])
    if best - second < 0.01:
        return None
    v = np.frombuffer(B, c.dt, m, pos).astype(float)
    rel = v.mean() / brut.mean() if brut.mean() else 1
    if not 0.7 < rel < 1.4:
        return None
    return pos, 0.6 + 0.3 * best


def transferer(source, A: bytes, B: bytes, log=None):
    """source : cartes (CarteDef) placées sur l'image A. Renvoie (cartes placées sur B, statistiques)."""
    import bisect
    from .maps import trouver_cartes
    places, ancres, petites = {}, [], []
    # 1) enregistrement identique (axes intégrés + valeurs), présent une seule fois
    for c in source:
        deb = min(c.offset, c.data_offset)
        motif = A[deb:c.fin]
        if len(motif) < 16 or len(set(motif)) < 4:
            continue
        pos = _unique(B, motif)
        if len(pos) == 1:
            d = pos[0] - deb
            if len(motif) >= 48:
                places[c.nom + hex(c.offset)] = _copie(c, d, d, d, B, 1.0, "identique")
                ancres.append((c.offset, d))
            else:
                petites.append((c, d))
    ancres.sort()
    # ancres aberrantes (décalage sans rapport avec leurs voisines) : retirées
    if len(ancres) >= 5:
        garde = []
        for i, (p, d) in enumerate(ancres):
            vois = [ancres[j][1] for j in range(max(0, i - 3), min(len(ancres), i + 4)) if j != i]
            if any(abs(d - v) <= 512 for v in vois):
                garde.append((p, d))
            else:
                places.pop(next(k for k, r in places.items() if r.offset - d == next(c.offset for c in source if c.offset == p)), None)
        ancres = garde
    cles_a = [a[0] for a in ancres]

    def delta_proche(pos):
        if not ancres:
            return 0
        i = bisect.bisect_left(cles_a, pos)
        cands = [ancres[j] for j in (i - 1, i) if 0 <= j < len(ancres)]
        return min(cands, key=lambda a: abs(a[0] - pos))[1]

    def coherent(pos, d, tol=512):
        if not ancres:
            return True
        i = bisect.bisect_left(cles_a, pos)
        voisins = [ancres[j][1] for j in range(max(0, i - 3), min(len(ancres), i + 3))]
        return any(abs(d - v) <= tol for v in voisins)

    # petites cartes identiques : seulement si le décalage concorde avec les grandes voisines
    for c, d in petites:
        if coherent(c.offset, d):
            places[c.nom + hex(c.offset)] = _copie(c, d, d, d, B, 0.97, "identique")
    if log:
        log(f"Transfert : {len(places)} cartes identiques retrouvées (ancres)")

    # cartes détectées automatiquement dans B (axes intégrés), indexées par dimensions
    auto_b = {}
    for cb in trouver_cartes(B, courbes=True):
        auto_b.setdefault((cb.nx, cb.ny), []).append(cb)
    prises = {r.data_offset for r in places.values()}

    n2 = n3 = n4 = n5 = 0
    if ancres:
        pos_b = sorted(a[0] + a[1] for a in ancres)
        zone = (max(0, pos_b[0] - 0x10000), min(len(B), pos_b[-1] + 0x10000))
    else:
        zone = (0, len(B))
    for c in source:
        cle = c.nom + hex(c.offset)
        if cle in places:
            continue
        v_src = c.lire(A).astype(float)
        d0 = delta_proche(c.offset)
        taille = c.nx * c.ny
        meilleur = None
        # 2) mêmes axes intégrés (en-tête identique), valeurs proches — écart net exigé si plusieurs candidats
        deb = min(c.offset, c.data_offset)
        tete = A[deb:c.data_offset]
        if len(tete) >= 8 and len(set(tete)) >= 3:
            cands = []
            for p in _unique(B, tete):
                d = p - deb
                if c.data_offset + d < 0 or c.fin + d > len(B) or c.data_offset + d in prises:
                    continue
                cc = CarteDef(c.nom, "", c.offset + d, c.data_offset + d, c.nx, c.ny, c.dt, c.ordre, c.axe_x, c.axe_y)
                cands.append((_corr(v_src, cc.lire(B)), d))
            cands.sort(reverse=True)
            if cands and cands[0][0] > 0.9 and (len(cands) == 1 or cands[0][0] - cands[1][0] > 0.05 or cands[0][1] == d0):
                meilleur = (1, cands[0][1], 0.85 + 0.15 * cands[0][0], "axes")
                n2 += 1
        # 3a) même décalage que les grandes cartes voisines, vérification stricte
        if meilleur is None and ancres:
            d = d0
            if 0 <= c.data_offset + d and c.fin + d <= len(B) and c.data_offset + d not in prises:
                cc = CarteDef(c.nom, "", c.offset + d, c.data_offset + d, c.nx, c.ny, c.dt, c.ordre, c.axe_x, c.axe_y)
                v = cc.lire(B).astype(float)
                if taille < 12:
                    ok = np.array_equal(v, v_src)
                else:
                    rel = v.mean() / v_src.mean() if v_src.mean() else (1 if v.mean() == 0 else 0)
                    ok = np.array_equal(v, v_src) or (_corr(v_src, v) > 0.995 and 0.9 < rel < 1.1)
                if ok:
                    meilleur = (1, d, 0.9, "voisines")
                    n3 += 1
        # 4) cartes recalibrées : parmi les cartes détectées dans B de mêmes dimensions,
        #    axes et valeurs ressemblants + position cohérente, avec un net écart sur la 2e
        if meilleur is None and taille >= 12 and (c.nx, c.ny) in auto_b:
            cands = []
            for cb in auto_b[(c.nx, c.ny)]:
                if cb.data_offset in prises:
                    continue
                ax = _corr(c.axe_x, cb.axe_x)
                ay = 1.0 if c.ny == 1 else _corr(c.axe_y, cb.axe_y)
                if ax < 0.97 or ay < 0.97:
                    continue
                vb = cb.lire(B).astype(float)
                if c.dt.itemsize != 2 or (cb.endian == ">") != (c.dt.byteorder == ">"):
                    continue                    # cartes détectées automatiquement : 16 bits, même ordre d'octets
                dc = _corr(v_src, vb)
                rel = vb.mean() / v_src.mean() if v_src.mean() else 1
                if dc < 0.9 or not 0.6 < rel < 1.6:
                    continue
                prox = np.exp(-abs((cb.data_offset - c.data_offset) - d0) / 20000)
                cands.append((0.55 * dc + 0.25 * (ax + ay) / 2 + 0.2 * prox, cb, dc))
            cands.sort(key=lambda x: -x[0])
            if cands and (len(cands) == 1 or cands[0][0] - cands[1][0] > 0.02):
                sc, cb, dc = cands[0]
                d = cb.data_offset - c.data_offset
                meilleur = (1, d, 0.6 + 0.35 * dc, "recalibrée")
                n5 += 1
        # 5) recherche par ressemblance dans la zone de calibration (pic unique)
        if meilleur is None and taille >= 12 and zone:
            r = _cherche_ncc(B, zone, c, v_src)
            if r and r[0] not in prises:
                meilleur = (1, r[0] - c.data_offset, r[1], "ressemblance")
                n4 += 1
        if meilleur:
            _, d, conf, meth = meilleur
            dx = d if c.pos_x is not None and abs(c.pos_x - c.offset) < 4096 else (delta_proche(c.pos_x) if c.pos_x is not None else None)
            dy = d if c.pos_y is not None and abs(c.pos_y - c.offset) < 4096 else (delta_proche(c.pos_y) if c.pos_y is not None else None)
            places[cle] = _copie(c, d, dx, dy, B, conf, meth)
            prises.add(c.data_offset + d)
    res = list(places.values())
    stats = {"source": len(source), "identiques": len(ancres), "par_axes": n2, "par_decalage": n3, "recalibrees": n5,
             "par_ressemblance": n4,
             "places": len(res),
             "taux": round(len(res) / max(1, len(source)) * 100, 1)}
    if log:
        log(f"Transfert : {stats['places']}/{stats['source']} cartes placées ({stats['taux']} %)")
    return res, stats
