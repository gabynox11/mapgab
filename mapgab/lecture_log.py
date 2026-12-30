"""Lecteur de logs universel : ouvre le log de n'importe quel logiciel de diag et le ramène au format de MapGab.

1. lire      : fichier (csv, txt, tsv, log, msl, mlg, xlsx, zip, gz ; toutes les façons d'écrire du texte) -> tableau.
2. structure : trouve seul le séparateur, les lignes d'en-tête (noms, unités, codes), le début des mesures et le temps.
               Formats particuliers : VCDS (un temps par groupe), Car Scanner (une mesure par ligne), Haltech (canaux
               décrits avant le tableau), MegaSquirt / Speeduino / rusEFI .mlg (binaire).
3. traduire  : « Boost Pressure (specified) hPa » -> « Pression turbo demandée (mbar) », valeur convertie. Un nom non
               reconnu reste tel quel : il s'affiche, mais MapGab ne s'en sert pas. Rien n'est inventé.

La position GPS n'est jamais gardée."""
import csv
import datetime as dt
import gzip
import io
import re
import struct
import zipfile
from pathlib import Path

import numpy as np

EXT = (".csv", ".txt", ".tsv", ".log", ".msl", ".mlg", ".xlsx", ".zip", ".gz")
FERMES = {   # formats fermés : le logiciel d'origine sait exporter en CSV
    ".xrk": "Race Studio (AiM)", ".xrz": "Race Studio (AiM)", ".daq": "AEMdata", ".llg": "PCLink", ".hpl": "HP Tuners VCM Scanner",
    ".brc": "Car Scanner", ".xdl": "TunerPro", ".adx": "TunerPro", ".emuprolog": "ECUMaster", ".ld": "MoTeC i2", ".dl": "le logiciel d'origine",
    ".xls": "Excel (enregistrer en .xlsx ou .csv)", ".frf": "VCDS", ".pdf": "le logiciel de diag"}
MAX_OCTETS = 300_000_000
MAX_POINTS = 60_000


csv.field_size_limit(10_000_000)


class ErreurLog(ValueError):
    """Fichier non lu : le message dit quoi faire."""


# =====================================================================================================================
# Valeurs
# =====================================================================================================================
VIDE = {"", "-", "--", "—", "n/a", "na", "nan", "null", "none", "∞", "inf", "?", "not running", "n.a."}
OUI_NON = {"on": 1.0, "off": 0.0, "true": 1.0, "false": 0.0, "yes": 1.0, "no": 0.0, "oui": 1.0, "non": 0.0, "y": 1.0, "n": 0.0}
NOMBRE = re.compile(r"^[-+]?(\d+([.,]\d*)?|[.,]\d+)([eE][-+]?\d+)?$")
AVEC_UNITE = re.compile(r"^([-+]?\d+(?:[.,]\d+)?)\s*([a-zA-Z%°µ³²/*]{1,12})$")


def nombre(v):
    """« 12.5 », « 12,5 », « 1 234,5 », « 850 rpm », « ON » -> nombre ; None si ce n'en est pas un."""
    v = v.strip().strip('"').replace("\u00a0", "").replace("\u202f", "")
    if NOMBRE.match(v):
        return float(v.replace(",", "."))
    b = v.lower()
    if b in VIDE:
        return None
    if b in OUI_NON:
        return OUI_NON[b]
    s = v.replace(" ", "")
    if re.match(r"^[-+]?\d{1,3}(,\d{3})+(\.\d+)?$", s):          # 1,234.5
        return float(s.replace(",", ""))
    if NOMBRE.match(s):
        return float(s.replace(",", "."))
    m = AVEC_UNITE.match(v)
    return float(m[1].replace(",", ".")) if m else None


DATES = ("%Y-%m-%d", "%Y/%m/%d", "%d-%b-%Y", "%d.%m.%Y", "%d/%m/%Y", "%m/%d/%Y")


def instant(v):
    """Temps d'une cellule en secondes : nombre, hh:mm:ss.ms, ou date et heure. None sinon."""
    v = v.strip().strip('"')
    n = nombre(v) if ":" not in v else None
    if n is not None:
        return n
    m = re.search(r"(?:(\d+):)?(\d{1,3}):(\d{1,2}(?:[.,:]\d+)?)\s*(am|pm)?\s*$", v, re.I) \
        or re.search(r"\b(\d{1,2}):(\d{2}):(\d{2}(?:[.,]\d+)?)\b()", v)
    if not m:
        return None
    s = re.sub(r"[,:]", ".", m[3])
    h = int(m[1] or 0)
    if m[4]:
        h = h % 12 + (12 if m[4].lower() == "pm" else 0)
    t = h * 3600 + int(m[2]) * 60 + float(s)
    d = re.search(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/.](?:\d{1,2}|[A-Za-z]{3})[-/.]\d{4}", v)
    if d:
        for f in DATES:
            try:
                return t + dt.datetime.strptime(d[0], f).toordinal() * 86400.0
            except ValueError:
                pass
    return t


# =====================================================================================================================
# Fichier -> texte ou tableau
# =====================================================================================================================
def _decoder(o):
    if o[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return o.decode("utf-16", "replace")
    if o[:3] == b"\xef\xbb\xbf":
        return o[3:].decode("utf-8", "replace")
    tete = o[:4000]
    if tete.count(b"\0") > len(tete) // 4:                        # UTF-16 sans marque
        return o.decode("utf-16-le" if tete[1:2] == b"\0" else "utf-16-be", "replace")
    if b"\0" in tete:
        raise ErreurLog("Ce fichier n'est pas du texte : c'est un format fermé. Exporte le log en CSV depuis le logiciel qui l'a fait.")
    try:
        return o.decode("utf-8")
    except UnicodeDecodeError:
        return o.decode("cp1252", "replace")


def _xlsx(o):
    """Lignes de la feuille la plus remplie d'un classeur Excel (sans bibliothèque)."""
    import xml.etree.ElementTree as ET
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(o)) as z:
        if sum(i.file_size for i in z.infolist()) > MAX_OCTETS:
            raise ErreurLog("Classeur Excel trop gros : enregistre la feuille du log en CSV.")
        textes = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(ns + "si"):
                textes.append("".join(t.text or "" for t in si.iter(ns + "t")))
        mieux = []
        for f in (n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)):
            lignes = []
            for r in ET.fromstring(z.read(f)).iter(ns + "row"):
                l = []
                for c in r.iter(ns + "c"):
                    col = 0
                    for x in re.match(r"[A-Z]+", c.get("r") or "A")[0]:
                        col = col * 26 + ord(x) - 64
                    v = c.find(ns + "v")
                    t = textes[int(v.text)] if c.get("t") == "s" and v is not None else \
                        "".join(x.text or "" for x in c.iter(ns + "t")) if c.get("t") == "inlineStr" else (v.text or "") if v is not None else ""
                    l += [""] * (max(col, 1) - 1 - len(l)) + [t]
                lignes.append(l)
            mieux = max(mieux, lignes, key=len)
    return mieux


def _ouvrir(chemin):
    """(octets, nom) du log, sorti de son .zip ou .gz s'il le faut."""
    p = Path(chemin)
    if p.suffix.lower() in FERMES:
        raise ErreurLog(f"Le format {p.suffix} est fermé. Dans {FERMES[p.suffix.lower()]}, exporte le log en CSV puis importe ce fichier.")
    if p.stat().st_size > MAX_OCTETS:
        raise ErreurLog("Log trop gros (plus de 300 Mo) : coupe-le en plusieurs morceaux.")
    o, nom = p.read_bytes(), p.name
    if o[:2] == b"\x1f\x8b":
        with gzip.open(io.BytesIO(o)) as g:
            o = g.read(MAX_OCTETS + 1)
        nom = re.sub(r"\.gz$", "", nom, flags=re.I)
    elif o[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(o)) as z:
            if "xl/workbook.xml" not in z.namelist():
                l = [i for i in z.infolist() if not i.is_dir() and Path(i.filename).suffix.lower() in EXT and i.file_size <= MAX_OCTETS]
                if not l:
                    raise ErreurLog("Aucun log lisible dans ce fichier compressé.")
                i = max(l, key=lambda i: i.file_size)
                o, nom = z.read(i), Path(i.filename).name
    if len(o) > MAX_OCTETS:
        raise ErreurLog("Log trop gros une fois décompressé.")
    return o, nom


# =====================================================================================================================
# Formats particuliers
# =====================================================================================================================
TAILLES_MLG = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 8, 7: 4, 10: 1, 11: 2, 12: 4}


def _mlg(o):
    """MegaSquirt / Speeduino / rusEFI (.mlg, format MLVLG publié par EFI Analytics)."""
    v = struct.unpack(">h", o[6:8])[0]
    if v not in (1, 2):
        raise ErreurLog("Version de fichier .mlg inconnue : exporte le log en CSV depuis TunerStudio ou MegaLogViewer.")
    pos = 12
    if v == 1:
        _, debut, taille, n = struct.unpack(">hihh", o[pos:pos + 10])
        pos += 10
    else:
        _, debut, taille, n = struct.unpack(">iihh", o[pos:pos + 12])
        pos += 12
    genres = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "q", 7: "f"}
    pas = 55 if v == 1 else 89
    champs, off = [], 0
    for k in range(n):
        b = o[pos + k * pas:pos + (k + 1) * pas]
        t = b[0]
        nom, unite = (x.split(b"\0")[0].decode("latin-1").strip() for x in (b[1:35], b[35:45]))
        if t in genres:
            f = genres[t]
            ech, dec = struct.unpack(">ff", b[46:54])
            champs.append((nom, unite, off, f, ech, dec))
        elif t in (10, 11, 12):                                   # groupe de bits : sans intérêt pour un réglage
            f = {10: "B", 11: "H", 12: "I"}[t]
        else:                                                     # genre inconnu : sa taille = ce qui manque dans l'enregistrement
            reste = taille - sum(TAILLES_MLG.get(o[pos + j * pas], 0) for j in range(n))
            if reste <= 0 or sum(o[pos + j * pas] not in TAILLES_MLG for j in range(n)) != 1:
                raise ErreurLog("Fichier .mlg abîmé ou trop récent : exporte le log en CSV depuis TunerStudio.")
            off += reste
            continue
        off += TAILLES_MLG[t]
    bloc = 4 + taille + 1
    p, pris = debut, []
    while p + 4 < len(o):
        if o[p] == 0:
            if p + bloc <= len(o):
                pris.append(p)
            p += bloc
        elif o[p] == 1:
            p += 54
        else:
            break
    if not champs or not pris:
        raise ErreurLog("Ce fichier .mlg ne contient aucune mesure.")
    brut = np.frombuffer(o, np.uint8)
    idx = np.array(pris)[:, None]
    def colonne(d, f):
        return brut[idx + d + np.arange(struct.calcsize(f))].copy().view(">" + np.dtype(f).str[1:]).ravel().astype(float)
    dent = colonne(2, "H")                                        # horloge 10 µs sur 16 bits : elle tourne
    t = np.concatenate([[0], np.cumsum(np.mod(np.diff(dent), 65536))]) * 1e-5
    noms, unites, vals = [], [], []
    for nom, unite, d, f, ech, dec in champs:
        noms.append(nom); unites.append(unite); vals.append((colonne(4 + d, f) + dec) * ech)
    k = next((i for i, x in enumerate(noms) if x.lower() == "time"), None)
    if k is not None and np.all(np.diff(vals[k]) >= 0) and np.ptp(vals[k]) > 0:
        t = vals[k]
        for l in (noms, unites, vals):
            l.pop(k)
    return noms, unites, t, vals, "MegaSquirt / Speeduino (.mlg)"


HALTECH = {   # genre de canal -> (unité, division, décalage)
    "EngineSpeed": ("tr/min", 1, 0), "AbsPressure": ("kPa", 10, 0), "Pressure": ("kPa rel", 10, -101.3), "Percentage": ("%", 10, 0),
    "Angle": ("°", 10, 0), "BatteryVoltage": ("V", 1000, 0), "Temperature": ("°C", 10, -273.15), "Speed": ("km/h", 10, 0),
    "AFR": ("lambda", 1000, 0), "Time_us": ("ms", 1000, 0), "Time_ms": ("ms", 1, 0), "Gear": ("", 1, 0), "MassOverTime": ("g/s", 1, 0)}


def _haltech(lignes):
    canaux, k = [], 0
    for k, l in enumerate(lignes):
        c, _, v = l.partition(":")
        c, v = c.strip(), v.strip()
        if c == "Channel":
            canaux.append([v, ""])
        elif c == "Type" and canaux:
            canaux[-1][1] = v
        elif canaux and l.count(",") >= len(canaux):
            break
    rows = [r for r in csv.reader(lignes[k:]) if len(r) > len(canaux)]
    if not canaux or not rows:
        raise ErreurLog("Log Haltech sans mesures.")
    noms, unites, vals = [], [], []
    for i, (nom, genre) in enumerate(canaux, 1):
        u, div, dec = HALTECH.get(genre, ("", 1, 0))
        v = np.array([np.nan if (x := nombre(r[i])) is None or abs(x) >= 2147480000 else x for r in rows], float)
        noms.append(nom); unites.append(u); vals.append(v / div + dec)
    return noms, unites, _temps_propre([instant(r[0]) for r in rows], ""), vals, "Haltech"


def _long(rows, e):
    """Une mesure par ligne (Car Scanner : SECONDS;PID;VALUE;UNITS) -> une colonne par paramètre."""
    b = [c.strip().lower() for c in e]
    it, ip, iv = b.index("seconds"), b.index("pid"), b.index("value")
    iu = next((i for i, c in enumerate(b) if c.startswith("unit")), None)
    series = {}
    for r in rows:
        if len(r) <= max(it, ip, iv):
            continue
        t, v = instant(r[it]), nombre(r[iv])
        if t is None or v is None:
            continue
        s = series.setdefault(r[ip].strip(), [r[iu].strip() if iu is not None and len(r) > iu else "", [], []])
        s[1].append(t); s[2].append(v)
    if not series:
        raise ErreurLog("Aucune mesure lisible dans ce log.")
    t, vals = _caler([(np.array(s[1]), np.array(s[2])) for s in series.values()])
    return list(series), [s[0] for s in series.values()], t, vals, "Car Scanner"


def _caler(series):
    """Séries lues chacune à leur moment -> même horloge (celle du paramètre le plus rafraîchi), par interpolation."""
    base = max((s[0] for s in series), key=len)
    if len(base) < 2:
        base = np.unique(np.concatenate([s[0] for s in series]))
    vals = []
    for t, v in series:
        m = np.isfinite(t) & np.isfinite(v)
        if not m.any():
            vals.append(np.full(len(base), np.nan))
            continue
        o = np.argsort(t[m], kind="stable")
        vals.append(np.interp(base, t[m][o], v[m][o]))
    return base, vals


# =====================================================================================================================
# Tableau à colonnes
# =====================================================================================================================
MOT_TEMPS = re.compile(r"(?i)^\W*(log |device |relative |elapsed[ _]?|run)?(temps|time|timer|timestamp|time ?stamp|zeit|zeitstempel|tempo|tiempo|tid|tids?-?|"
                       r"czas|seconds?|secondes?|sekunden|runtime|elapsed|duration|dur[ée]e|t|stamp|marke|tijd)([ _]?time)?\b\W*(\(?\s*(s|sec|secs|seconds?|ms|msec|hh.*|unix time)?\s*\)?)?\W*$")
HORLOGE = re.compile(r"(?i)^\W*(time|tid|tids|zeit|temps|tempo|tiempo|czas|tijd|aika)\W*(stamp|stempel|st[äa]mpel|marke|st)?\W*$")
CODE = re.compile(r"(?i)^((loc\.?|pos\.?|emplac\.?)\s*(ide|eng|mas)\S*|(ide|eng|mas)\d{4,6}(-\S+)?|g\d{2,4}|f\d{1,3}|group\s*[a-d]:?|gruppe\s*[a-d]:?|groupe\s*[a-d]:?|'?\d{2,3}|\d+:\s*\w+|calc|marker|markierung|markering|marqueur|marcador)$")
UNITE = re.compile(r"(?i)^[(\[]?\s*(/min|1/min|rpm|tr/min|u/min|°\s?\w{0,5}|\*\s?\w{0,4}|\.?[cf]|deg\w*|degrees|%|m?bar|[hk]?pa|mpa|psi|v|volts?|a|ma|nm|n·m|ft-?lbs?|m?g/(s|sec|str|stroke|h|r|cyl|rev)|mg/(hub|coup|str\w*)|"
                     r"kg/h|lb/min|mm3\S*|mm³\S*|ms|s|sec|µs|us|usec|km/?h|kmh|mph|m/s|km|l|l/h|l/100\s?km|cc/min|hz|g|kw|hp|ch|ps|lambda|λ|afr|ratio|x|ve|lat|lon|deg/s|ut|sats|m|date|time|unix time|k|ohm|ω|steps?|raw|gear|enum|bit)?\s*[)\]]?$")


def _separateur(lignes):
    """Séparateur le plus régulier : même nombre de colonnes sur le plus de lignes."""
    mieux, note = ",", -1.0
    ech = lignes[:30] + lignes[len(lignes) // 2:len(lignes) // 2 + 60]
    for s in ("\t", ";", ",", "|"):
        n = [l.count(s) for l in ech]
        if not max(n, default=0):
            continue
        mode = max(set(x for x in n if x), key=n.count)
        x = sum(abs(k - mode) <= max(1, mode * .1) for k in n) / len(n) * (1 + min(mode, 60) / 100) + (.15 if s != "," else 0)
        if x > note:
            mieux, note = s, x
    return mieux


def _numerique(r):
    pleins = [c for c in r if c.strip().strip('"').lower() not in VIDE]
    if len(pleins) < 2:
        return False
    return sum(nombre(c) is not None or instant(c) is not None for c in pleins) >= max(2, .6 * len(pleins))


def _fusion(entetes, n):
    """Lignes d'en-tête -> (noms, unités, codes) par colonne : « Boost Pressure » + « (specified) » + « mbar »."""
    noms, unites, bruts = [], [], []
    pleine = [sum(bool(c.strip()) for c in r) for r in entetes]
    for k in range(n):
        cell = [r[k].strip().strip('"').strip() if k < len(r) else "" for r in entetes]
        bruts.append([c for c in cell if c])
        utiles = [c for c in cell if c and not CODE.match(c)]
        u = ""
        if len(entetes) > 1 and utiles and UNITE.match(utiles[-1]) and (len(utiles) > 1 or not cell[pleine.index(max(pleine))]):
            u = utiles.pop()
        nom = " ".join(dict.fromkeys(utiles)) or " ".join(c for c in cell if c and c != u and not re.match(r"(?i)^marker", c))
        noms.append(re.sub(r"\s+", " ", nom)); unites.append(u.strip("()[] "))
    return noms, unites, bruts


def _temps_propre(l, unite):
    """Temps en secondes depuis le début, toujours croissant : trous, reprises et passages à zéro sont recousus."""
    t = np.array([np.nan if x is None else x for x in l], float)
    ok = np.isfinite(t)
    if ok.sum() < 2:
        return None
    t = np.interp(np.arange(len(t)), np.flatnonzero(ok), t[ok])
    if re.search(r"(?i)\b(ms|msec|millis\w*)\b", unite):
        t = t / 1000
    elif re.search(r"(?i)µs|\bus\b", unite):
        t = t / 1e6
    d = np.diff(t)
    med = float(np.median(d[d > 0])) if (d > 0).any() else 1.0
    if len(d) > 2 and d[0] < 0 and (d[1:] >= 0).mean() > .95:      # 1re ligne : durée de la session précédente
        t[0], d = t[1], np.diff(np.concatenate([[t[1]], t[1:]]))
    d = np.where((d < 0) | (d > max(3600, 1000 * med)), med, d)   # nouvelle session dans le même fichier
    t = np.concatenate([[0.0], np.cumsum(d)])
    if (np.diff(t) == 0).mean() > .3:                              # horloge à la seconde : mesures réparties dans la seconde
        u, deb, nb = np.unique(t, return_index=True, return_counts=True)
        fin = np.append(u[1:], u[-1] + (u[-1] - u[-2] if len(u) > 1 else 1))
        t = np.concatenate([a + (b - a) * np.arange(n) / n for a, b, n in zip(u, fin, nb)])
    return t


def _tableau(rows, entetes, unite_temps=""):
    n = max(max(len(r) for r in rows[:200]), max((len(r) for r in entetes), default=0))
    rows = [r + [""] * (n - len(r)) for r in rows]
    noms, unites, bruts = _fusion(entetes, n)
    # VCDS : une colonne TIME / STAMP devant chaque groupe ou chaque valeur
    vcds = [k for k in range(n) if bruts[k] and all(HORLOGE.match(c) or re.match(r"(?i)^(stamp|stempel|st[äa]mpel|marke|marca)\W*$", c) or CODE.match(c) for c in bruts[k])
            and any(HORLOGE.match(c) for c in bruts[k])]
    if len(vcds) > 1:
        series, nn, uu = [], [], []
        horloges = {k: np.array([np.nan if (x := nombre(r[k])) is None else x for r in rows], float) for k in vcds}
        for k in range(n):
            h = max((x for x in vcds if x < k), default=None)
            if k in vcds or h is None or not (noms[k] or unites[k]):
                continue
            v = np.array([np.nan if (x := nombre(r[k])) is None else x for r in rows], float)
            if np.isfinite(v).sum() >= 2:
                series.append((horloges[h], v)); nn.append(noms[k]); uu.append(unites[k])
        if not series:
            raise ErreurLog("Aucune mesure lisible dans ce log.")
        series = [(t, v) if np.isfinite(t).sum() > 1 else (horloges[vcds[0]], v) for t, v in series]
        m = [np.isfinite(t) for t, _ in series]
        t, vals = _caler([(a[k], v[k]) for (a, v), k in zip(series, m)])
        return nn, uu, t - t[0], vals
    # une seule horloge : la colonne qui en porte le nom, sinon la 1re si elle ne fait que monter
    kt = None
    cand = [k for k in range(n) if MOT_TEMPS.match(noms[k]) or (bruts[k] and all(HORLOGE.match(c) or re.match(r"(?i)^stamp$", c) for c in bruts[k]))]
    cand.sort(key=lambda k: (bool(re.search(r"(?i)gps", noms[k])), k))
    for k in cand:
        l = [instant(r[k]) for r in rows]
        v = np.array([x for x in l if x is not None], float)
        if len(v) > .5 * len(rows) and np.ptp(v) > 0 and (np.diff(v) >= 0).mean() > .9:
            kt = k
            break
    if kt is None and not re.search(r"(?i)sample|frame|index|n°|\bid\b|record|marker|rpm|régime", noms[0] or ""):
        l = [instant(r[0]) for r in rows]
        v = np.array([x for x in l if x is not None], float)
        if len(v) > .9 * len(rows) and np.ptp(v) > 0 and np.all(np.diff(v) >= 0):
            kt = 0
    t = None
    if kt is not None:
        u = noms[kt] + " " + unites[kt] + " " + unite_temps
        t = _temps_propre([instant(r[kt]) for r in rows], u)
        # temps sans unité et pas entiers de plus de 15 : ce sont des millisecondes
        ech = [r[kt] for r in rows[:50]]
        if t is not None and not re.search(r"(?i)\(?\b(s|sec|secs|seconds|secondes|ms|msec)\b\)?|unix", u) and len(t) > 5 \
                and all(re.match(r"^\d+$", x.strip()) for x in ech) and np.median(np.diff(t)) >= 15:
            t = t / 1000
    nn, uu, vals = [], [], []
    for k in range(n):
        if k == kt or k in cand or not (noms[k] or unites[k]):
            continue
        l = [nombre(r[k]) for r in rows]
        v = np.array([np.nan if x is None else x for x in l], float)
        if np.isfinite(v).sum() >= max(2, .004 * len(v)):
            nn.append(noms[k]); uu.append(unites[k]); vals.append(v)
    return nn, uu, t, vals


def _combler(v):
    """Cases vides d'un paramètre lu moins souvent : dernière valeur connue gardée."""
    ok = np.isfinite(v)
    if ok.all() or not ok.any():
        return v
    i = np.maximum.accumulate(np.where(ok, np.arange(len(v)), -1))
    return np.where(i >= 0, v[np.maximum(i, 0)], np.nan)


SOURCES = [(r"VCID|VCDS|VAG-COM|Ross-Tech|\bGr(oup|uppe|oupe|uppo) ?[A-D]:", "VCDS"), (r"BlueDriver", "BlueDriver"), (r"RaceChrono", "RaceChrono"), (r"%DataLog%", "Haltech"),
           (r"^#Ecu CALID|MHD ", "MHD"), (r"GPS Time, ?Device Time", "Torque Pro"), (r"Multi ?ECU ?Scan", "MultiECUScan"), (r"AlfaOBD", "AlfaOBD"),
           (r"AP Info:|Accessport", "COBB"), (r"HP Tuners", "HP Tuners"), (r"# StartTime =", "OBDLink"), (r"\bPLX\b|RomRaider", "RomRaider"),
           (r"Tune Datalog export", "Honda Tuning Suite"), (r"drivetrain/|engine/rpm", "ECUMaster"), (r"Autocom|Delphi|DS150", "Delphi / Autocom"),
           (r"ODIS|Offboard Diagnostic", "ODIS"), (r"Diagbox|PP2000|Lexia", "Diagbox")]


# groupes VAG où deux valeurs portent le même nom : (numéro, unité) -> sens de la 1re et de la 2e
GROUPES_VAG = {(3, "mg"): ("specified", "actual"), (11, "mbar"): ("specified", "actual"), (115, "mbar"): ("specified", "actual"),
               (31, ""): ("actual", "specified")}


def _groupes_vag(noms, unites, entetes):
    """VCDS, blocs de valeurs : « Air/Stroke, Air/Stroke » du groupe 003 = consigne puis mesure (ordre fixé par VW)."""
    nums = []
    for l in entetes:
        g = [(k, int(m[1])) for k, c in enumerate(l) if (m := re.match(r"^\W*(\d{3})$", c.strip()))]
        nums = nums or g
    if not nums:
        return noms
    out, pris, i = list(noms), [], 0
    titres = _fusion(entetes, max(len(l) for l in entetes))[0]
    for k, t in enumerate(titres):                                # colonne du fichier de chaque nom gardé
        if i < len(noms) and t == noms[i]:
            pris.append(max((g for g in nums if g[0] <= k), default=(0, 0))[1])
            i += 1
    if len(pris) != len(noms):
        return noms
    for k in range(len(noms) - 1):
        if noms[k] == noms[k + 1] and pris[k] == pris[k + 1] and not CONSIGNE.search(noms[k]) and not re.search(r"(?i)actual|\bist\b|mesur", noms[k]):
            for (g, u), sens in GROUPES_VAG.items():
                if g == pris[k] and unites[k].lower().startswith(u):
                    out[k], out[k + 1] = f"{noms[k]} ({sens[0]})", f"{noms[k + 1]} ({sens[1]})"
    return out


def lire_brut(chemin):
    """(noms, unités, temps ou None, valeurs, logiciel d'origine) : le log tel qu'il est écrit."""
    o, nom = _ouvrir(chemin)
    if o[:6] == b"MLVLG\0":
        return _mlg(o)
    if o[:4] == b"PK\x03\x04":
        tab = [r for r in _xlsx(o) if any(c.strip() for c in r)]
        lignes = [",".join(r) for r in tab[:200]]
    else:
        lignes = [l for l in _decoder(o).splitlines() if l.strip()]
        tab = None
    if len(lignes) < 2:
        raise ErreurLog("Ce fichier est vide.")
    debut = "\n".join(lignes[:60])
    source = "MapGab" if re.match(r"\W*Temps \((s|mesure n°)\);", lignes[0]) else \
        next((s for texte in (debut, nom) for m, s in SOURCES if re.search(m, texte, re.M)), "")      # contenu, puis nom du fichier
    if lignes[0].startswith("%DataLog%"):
        return _haltech(lignes)
    if tab is None:
        sep = _separateur(lignes)
        if sep == "," and sum(1 for l in lignes[-50:] if re.search(r"\d,\d+\s+\d", l)) > 25 and lignes[-1].count(",") < 3:
            sep = "\t"
        tab = list(csv.reader(lignes, delimiter=sep))
    # colonnes en trop à droite (séparateur final)
    b = [c.strip().lower() for c in next((r for r in tab[:10] if "pid" in [c.strip().lower() for c in r]), [])]
    if {"seconds", "pid", "value"} <= set(b):
        k = next(i for i, r in enumerate(tab[:10]) if "pid" in [c.strip().lower() for c in r])
        return _long(tab[k + 1:], tab[k])
    if sum(bool(re.match(r"\s*\d{1,3}\s*,\s*\d\s*,\s*[^\d\s]", l)) for l in lignes) > .5 * len(lignes):
        raise ErreurLog("C'est un relevé fixe des blocs VCDS (blockmap), pas un log. Dans VCDS : Blocs de valeurs, puis « Log » et « Démarrer ».")
    num = [_numerique(r) for r in tab]
    if sum(num) < 3:
        raise ErreurLog("Aucune série de mesures trouvée : ce fichier n'est pas un log, ou il faut l'exporter en CSV depuis le logiciel de diag.")
    larg = sorted(len(r) for r, k in zip(tab, num) if k)[sum(num) // 2]
    d = next((k for k in range(len(tab) - 2) if num[k] and num[k + 1] and num[k + 2] and len(tab[k]) >= .7 * larg), None)
    if d is None:
        raise ErreurLog("Les mesures de ce log sont trop irrégulières pour être lues : exporte-le en CSV.")
    h, k = [], d - 1
    while k >= 0 and len(h) < 6 and len(tab[k]) >= min(.5 * larg, larg - 3) and not num[k] \
            and (sum(bool(c.strip()) for c in tab[k]) >= 2 or any(HORLOGE.match(c) for c in tab[k])):
        h.insert(0, tab[k]); k -= 1
    # lignes d'introduction (date, version, véhicule) collées à l'en-tête
    while len(h) > 1 and re.search(r"(?i)version|vcid|\b(19|20)\d\d\b|^\s*(mon|tues|wednes|thurs|fri|satur|sun)day|^note|session", " ".join(h[0])):
        h.pop(0)
    if not h:
        if re.search(r"[A-Za-z]{3}", " ".join(tab[max(0, d - 1)])):
            h = [tab[d - 1]]
        else:
            raise ErreurLog("Les mesures sont là, mais pas les noms des colonnes : réexporte le log avec sa ligne de titres.")
    nn, uu, t, vals = _tableau([r for r, k in zip(tab[d:], num[d:]) if k], h)
    if not vals:
        raise ErreurLog("Aucune mesure lisible dans ce log.")
    if source == "VCDS":
        nn = _groupes_vag(nn, uu, h)
    return nn, uu, t, vals, source


# =====================================================================================================================
# Noms et unités -> ceux de MapGab
# =====================================================================================================================
CONSIGNE = re.compile(r"(?i)specif|target|desired|request|\breq\b|set ?point|set val|demand|command|consigne|\bsoll|\bbör|nominal|cible|théorique|theoretical|\bspec\b|\bcmd\b|_cmd\b|_spt?\b|vorgabe|richiest|obiettiv|solicitad|objetivo")
GPS = re.compile(r"(?i)latitude|longitude|\blat\b|\blon\b|\blng\b|gps|altitude|bearing|horizontal dilution")
MAPGAB = re.compile(r"(?i)^(régime|regime moteur|position (pédale|papillon)|pression |température|temperature (eau|air|gaz|huile|liquide)|quantité|masse d'air|débit|avance |couple |"
                    r"charge moteur|vitesse|lambda (mesur|demand|consigne)|commande |temps |consommation|tension|régulateur|ouverture|retrait|consigne |écart)")


def _unite(nom, u):
    """(nom sans son unité, unité normalisée)."""
    if not u:
        m = re.search(r"[(\[]\s*([^()\[\]]{1,14})\s*[)\]]\s*$", nom)
        if m and UNITE.match(m[1].strip()) and m[1].strip():
            nom, u = nom[:m.start()].strip(), m[1]
        else:
            m = re.search(r"\s(g/s|kpa|mbar|hpa|psi|km/h|mph|bar|%|°c|°f|ms|mg/str\w*|mg/stk)$", nom, re.I)
            if m:
                nom, u = nom[:m.start()].strip(), m[1]
    x = u.lower().strip("()[] ").replace("·", "").replace(" ", "")
    for motif, v in ((r"^(/min|1/min|rpm|tr/min|u/min)$", "tr/min"), (r"^[°*.]?c$|^degc$|^celsius$", "°C"), (r"^[°*.]?f$|^degf$|^fahrenheit$", "°F"),
                     (r"^kparel$", "kPa rel"), (r"^kpa$", "kPa"), (r"^(hpa|mbar)$", "mbar"), (r"^bar$", "bar"), (r"^psi\w*$", "psi"), (r"^mpa$", "MPa"), (r"^k$", "K"),
                     (r"^(%|pct|percent)$", "%"), (r"^g/s(ec)?$", "g/s"), (r"^kg/h$", "kg/h"), (r"^lb/min$", "lb/min"),
                     (r"^mg/(r|h|hub|str\w*|stk|coup|cyl|asp|inj|c)$", "mg/coup"), (r"^mm[3³].*$", "mm³/coup"), (r"^(ms|msec)$", "ms"), (r"^(µs|us|usec)$", "µs"),
                     (r"^(km/?h|kph)$", "km/h"), (r"^mph$", "mph"), (r"^m(eters)?/s(ec|econd)?$", "m/s"), (r"^nm$", "Nm"), (r"^(ft-?lbs?|lb-?ft)$", "lb-ft"),
                     (r"^v(olts?)?$", "V"), (r"^(lambda|λ)$", "lambda"), (r"^afr$", "afr"), (r"^(°\w*|\*\w*|deg\w*)$", "°")):
        if re.match(motif, x):
            return nom, v
    return nom, u.strip("()[] ")


def _pression(v, u, vers):
    """Vers mbar ou bar ; None si l'unité n'est pas une pression connue."""
    k = {"mbar": 1, "kPa": 10, "kPa rel": 10, "bar": 1000, "psi": 68.9476, "MPa": 10000}.get(u)
    return None if k is None else v * k / (1000 if vers == "bar" else 1)


def _temp(v, u):
    return ((v - 32) / 1.8 if u == "°F" else v - 273.15 if u == "K" else v), "" if u in ("°C", "°F", "K") else "unité de température non indiquée"


def traduire(nom, u, v):
    """(nom MapGab, valeurs converties, remarque) ou None si le paramètre n'est pas reconnu avec certitude."""
    brut, u = _unite(nom, u)
    n = " " + re.sub(r"[_./|:,\-]+", " ", brut.lower()) + " "
    n = re.sub(r"\s+", " ", n)
    cons = bool(CONSIGNE.search(n + brut))
    def a(motif):
        return re.search(motif, n) is not None
    med = float(np.nanmedian(v)) if np.isfinite(v).any() else 0.0
    if a(r"derivative|deviation|differen|\bdelta\b|adder|correction factor|status|\bstate\b|\braw\b|\bflag|\blimit|\blim\b|error|minimum|maximum|counter|\bmode\b"
         r"|enable|active|fault|filter|transient|\badd\b|\btable\b|heater|firing|traction|currently|monitor|correcting|secondary|\bmod\b|diagnos|predict|learn|adapt|average|catalyst|\bdpf\b|particul|cooler"):
        return None
    # ---- régimes et vitesse
    if a(r"\bidle\b|leerlauf|ralenti"):
        if not (u == "tr/min" or a(r"speed|rpm|drehzahl|régime")):
            return None
        return ("Régime ralenti consigne (tr/min)", v, "") if cons and not a(r"valve|duty|torque") else None
    if (a(r"\brpms?\b|rpm's|\brev(s|olutions)?\b|engine speed|motordrehzahl|\bdrehzahl|régime|regime moteur|regimen|giri|varvtal|motorspeed|\bn mot")
            and not a(r"target|turb|wheel|gear|fan|pump|input|output|idle|match|limit|per ") and u in ("", "tr/min", "raw")):
        return "Régime moteur (tr/min)", v, ""
    if a(r"vehicle speed|\bvss\b(?! accel)|fahrzeuggeschw|road speed|vitesse véhic|vitesse du véhic|velocità") or (u in ("km/h", "mph") and a(r"\bspeed\b|\bmph\b|\bkm h\b|vehicle") and not a("wheel|gps|fan")) or (n == " speed " and u in ("km/h", "mph", "m/s")):
        k = {"mph": 1.609344, "m/s": 3.6}.get(u, 1.609344 if not u and a(r"\bmph\b") else 1)
        return "Vitesse véhicule (km/h)", v * k, ""
    # ---- pédale et papillon
    if a(r"accel\w* ?ped|\bapp\b|pedal pos|accelerator|fahrpedal|gaspedal|pédale|pedale|acceleratore"):
        return ("Position pédale accélérateur (%)", v, "") if u in ("%", "") else None
    if a(r"throttle|\btps\b|drossel|papillon|\btp\b") and not a(r"error|motor|torque|spring"):
        return None if u not in ("%", "°", "") or cons else (f"Position papillon ({'°' if u == '°' else '%'})", v, "")
    # ---- commandes
    if a(r"\bn75\b|wastegate|\bwgdc\b|(boost|turbo|charge\w*|ladedruck)\b.*(duty|valve|solenoid|actuator|tast)|\bvnt\b|\bvgt\b|guide vane") and u in ("%", ""):
        return None if cons and not a("wgdc|duty") else ("Commande turbo (%)", v, "")
    if a(r"\begr\b|exhaust gas recirc|\bagr\b") and u in ("%", "") and not a(r"temp"):
        return ("Consigne vanne EGR (%)" if cons else "Commande EGR (%)"), v, ""
    # ---- pressions
    p = u in ("mbar", "kPa", "kPa rel", "bar", "psi", "MPa")
    if a(r"rail|rampe|haute pression carb|(high|hi).{0,10}fuel.{0,6}press|fuel (high )?press.*(rail|high)|kraftstoffhochdruck|hpfp|rampe") and p:
        return f"Pression de rampe {'demandée' if cons else 'mesurée'} (bar)", _pression(v, u, "bar"), ""
    if a(r"atmos|barom|\bbaro\b|ambient (air )?press|\bamb press|umgebungsdruck|altitude press") and p:
        return "Pression atmosphérique (mbar)", _pression(v, u, "mbar"), ""
    if a(r"\bboost\b|charge (air )?press|ladedruck|manifold|\bmap\b|suralim|laddtryck|turbo press|pression turbo|intake press|\bpsi\b|supercharg|sovralim") and not a(r"fuel|oil|temp|exhaust|gps|estim|duty|control"):
        rem = ""
        if not u:                                                  # unité absente : déduite de l'ordre de grandeur
            haut = float(np.nanmax(v)) if np.isfinite(v).any() else 0
            u = "mbar" if haut > 700 else "kPa" if haut > 60 else ""
            if not u:
                return None
            rem = f"unité absente, lue en {u}"
        elif not p:
            return None
        x = _pression(v, u, "mbar")
        if u == "kPa rel" or np.nanpercentile(x, 2) < 150 and (a(r"boost|psi") or np.nanpercentile(x, 2) < -50):
            x, rem = x + 1013, "pression relative ramenée en absolue (+1013 mbar)"
        return f"Pression turbo {'demandée' if cons else 'mesurée'} (mbar)", x, rem
    # ---- air
    if a(r"fuel|kraftstoff") and u in ("g/s", "kg/h"):
        return None
    if a(r"mass air|air ?mass|\bmaf\b|luftmasse|air ?flow|air stroke|masse d.air|débit d.air|débitmètre|luftmenge|massa aria|\bg s\b") or u == "g/s":
        if a(r"(volt|freq|hz)") or u in ("V", "Hz", "%"):
            return None
        if u == "mg/coup":
            return f"Masse d'air {'demandée' if cons else 'mesurée'} (mg/coup)", v, ""
        k = {"g/s": 1, "kg/h": 1 / 3.6, "lb/min": 7.55987}.get(u, 1 if a(r"\bg s\b") else None)
        return None if k is None else (f"Débit d'air {'demandé' if cons else 'mesuré'} (g/s)", v * k, "")
    # ---- injection
    if a(r"start of inj|injection (start|begin|timing|advance)|\bsoi\b|spritzbeginn|förderbeginn|begin of inj") and u in ("°", ""):
        return f"Avance injection {'demandée ' if cons else ''}(°)", v, ""
    if a(r"\binj\w*\b|\bpw\b|\bspw\b|einspritz|durée d.inj|temps d.inj|fuel pw|pulse ?width|iniezione") and (u in ("ms", "µs") or (not u and a(r"\bs?pw\b|time|zeit|durée|temps|duration"))) and not a(r"dead|batt|offset|2\b"):
        return "Temps d'injection (ms)", v / (1000 if u == "µs" else 1), ""
    if a(r"\binj\w*.*(duty|\bdc\b)|duty ?cycle ?1?\b.*inj|\bdc%") and u in ("%", ""):
        return "Ouverture injecteurs (%)", v, ""
    if u in ("mg/coup", "mm³/coup") and a(r"inj\w*\.? ?(quant|amount|mass|vol)|einspritzmenge|\biq\b|fuel quant|injected quant|quantity inj|quantité (d.)?inj|qté inj|volume inj|main.injection.quant") or (u in ("mg/coup", "mm³/coup") and a("inj|fuel|drivers? wish|kraftstoff")):
        if a(r"pilot|pre |post|torque|smoke|cruise|main injection|haupteinspritz"):
            return None if not a("main") else (f"Quantité injection principale ({u or 'mg/coup'})", v, "")
        return f"Quantité injectée {'demandée' if cons or a('drivers? wish') else 'totale'} ({u or 'mg/coup'})", v, ""
    # ---- allumage
    if a(r"knock|klopf|cliquet|timing cor|\bknk(r|retard)?\b|\bkr\b") and u in ("°", "") and a(r"retard|cor\b|cor |correct|knk|\bkr\b|zündwinkel|knockr"):
        c = re.search(r"(?:cyl\w*|cylinder|zyl\w*) ?(\d)", n)
        return f"Retrait cliquetis{' cylindre ' + c[1] if c else ''} (°)", v, ""
    if a(r"ignition|\bspark|timing adv|zündwinkel|\bign\b|spark ?adv|avance (à l.)?allum|\bspk\b|timing cyl|anticipo") and u in ("°", "") and not a(r"coil|volt|dwell|switch|table|retard|cut|key|energy"):
        return f"Avance allumage {'demandée ' if cons else ''}(°)", v, ""
    # ---- richesse
    if a(r"(short|long).{0,12}(fuel|term)|\bstft\b|\bltft\b|ft short|ft long|fuel trim|lambda (control|regel|corr)|ego cor|time corr") and u in ("%", ""):
        court = a(r"short|stft|control|regel|ego")
        if u == "" and abs(med - 1) < .35:
            v = (v - 1) * 100
        elif abs(med - 100) < 35:
            v = v - 100
        return f"Correction carburant {'court' if court else 'long'} terme (%)", v, ""
    if a(r"lambda|\bafr\d?\b|a f ratio|air fuel|equivalence ratio|\bwb\b|wideband") and u not in ("V", "mA", "%", "°C", "ms"):
        if u == "afr" or 7 < med < 25:
            return f"Lambda {'demandé' if cons else 'mesuré'}", v / 14.7, "AFR ramené en lambda (÷ 14,7)"
        if .5 < med < 2.5:
            return f"Lambda {'demandé' if cons else 'mesuré'}", v, ""
        return None
    # ---- températures
    chaud = u in ("°C", "°F", "K")
    if a(r"exhaust.{0,14}temp|\begt\b|abgastemp|gaz d.échap|exh temp|turbine inlet") and (chaud or med > 150):
        x, r = _temp(v, u)
        if np.isfinite(x).any() and np.nanmax(x) < 5:
            return None
        return "Température gaz échappement (°C)", x, r
    for motif, t in ((r"coolant|\bect\b|\bclt\b|\bcts\b|kühlmittel|water temp|engine temp|liquide|température (de l.|d.)?eau|température moteur|acqua|kylv", "Température liquide (°C)"),
                     (r"intake.{0,12}temp|\biat\b|\bmat\b|ansaugluft|air temp|charge air temp|température (de l.|d.)?air|air (d.)?admission|aria aspir", "Température air admission (°C)"),
                     (r"oil.{0,14}temp|öltemp|température (d')?huile", "Température huile (°C)"), (r"fuel temp|kraftstofftemp", "Température carburant (°C)")):
        if a(motif) and not a(r"press|ambient|sensor volt|level|fan") and (chaud or not u):
            x, r = _temp(v, u)
            if r and np.isfinite(x).any() and np.nanmax(x) > 135:
                return None                                       # sans unité et trop haut pour des °C : on ne devine pas
            if np.isfinite(x).any() and np.nanmax(x) < -45:
                return None                                       # sonde absente
            return t, x, r
    # ---- le reste
    if a(r"torque|drehmoment|couple|coppia") and u in ("Nm", "lb-ft"):
        x = v * (1.355818 if u == "lb-ft" else 1)
        return f"Couple {'demandé' if cons else 'moteur'} (Nm)", x, ""
    if a(r"engine load|\bload\b|motorlast|charge moteur|primary load") and u in ("%", ""):
        return None if cons else ("Charge moteur (%)", v, "")
    if a(r"batt\w*|ecu volt|control module volt|supply volt|bordspannung") and u in ("V", "") and 5 < med < 32:
        return "Tension batterie (V)", v, ""
    if a(r"^ ?gear ?$|gear position|\brapport\b"):
        return "Rapport engagé", v, ""
    return None


def lire(chemin):
    """Log prêt pour MapGab : {colonnes, donnees, source, reconnus, inconnus, remarques}. Temps en 1re colonne."""
    try:
        noms, unites, t, vals, source = lire_brut(chemin)
    except (ErreurLog, OSError):
        raise
    except Exception as e:  # noqa — fichier abîmé ou tronqué
        raise ErreurLog(f"Fichier abîmé ou format inconnu ({type(e).__name__}) : exporte le log en CSV depuis le logiciel de diag.") from e
    rem, garde = [], []
    if t is None:
        t = np.arange(len(vals[0]), dtype=float)
        nom_t = "Temps (mesure n°)"
        rem.append("Pas de temps dans ce log : les mesures sont numérotées.")
    else:
        nom_t = "Temps (s)"
        t = t - t[0]
    lignes, cand = [], {}
    for nom, u, v in zip(noms, unites, vals):
        if GPS.search(nom):
            continue
        v = _combler(v)
        brut = f"{nom} ({u})" if u and f"({u})" not in nom else nom
        if not np.isfinite(v).any():
            continue
        fr = MAPGAB.match(nom)                                    # déjà un nom français que MapGab connaît
        if source == "MapGab" or fr and re.search(r"(?i)demandée?|mesurée?|injecté", nom):
            r = (brut, v, "")
        else:
            r = traduire(nom, u, v) or ((brut, v, "") if fr else None)
        if r and source != "MapGab" and not np.nanmax(np.abs(v)) and re.match(r"Pression|Temp.*gaz|Lambda|Débit|Masse|Position pédale", r[0]):
            r = None                                              # capteur absent : toujours à zéro
        lignes.append([brut, v, r])
        if r:
            cand.setdefault(r[0], []).append(len(lignes) - 1)
    for final, l in cand.items():                                 # plusieurs colonnes pour un même paramètre
        if len(l) == 1:
            continue
        bouge = [k for k in l if np.nanmax(lignes[k][1]) > np.nanmin(lignes[k][1])] or l
        memes = [k for k in bouge if lignes[k][0] == lignes[bouge[0]][0]]
        if len(memes) > 1 and not final.startswith(("Régime moteur", "Vitesse")):
            rem.append(f"« {lignes[memes[0]][0]} » est écrit deux fois sans dire laquelle est la consigne : non utilisé.")
            garder = None
        else:
            garder = bouge[0]
        for k in l:
            if k != garder:
                lignes[k][2] = None
                if garder is not None and lignes[k][0] == lignes[garder][0]:
                    lignes[k][0] = ""                             # le régime, répété dans chaque groupe VCDS
    vus, reconnus, inconnus = set(), [], []
    for brut, v, r in lignes:
        if not brut:
            continue
        final = r[0] if r else brut
        k = 2
        while final in vus:
            final, k = f"{brut} [{k}]", k + 1
        vus.add(final)
        (reconnus if r else inconnus).append((final, brut))
        if r and r[2]:
            rem.append(f"{final} : {r[2]}.")
        garde.append((not r, len(garde), final, r[1] if r else v))
    if nom_t != "Temps (s)" and not reconnus:
        raise ErreurLog("Aucun temps ni paramètre moteur reconnu : ce fichier n'a pas l'air d'être un log.")
    if not garde:
        raise ErreurLog("Aucune mesure lisible dans ce log.")
    garde.sort(key=lambda x: x[:2])                               # paramètres reconnus d'abord
    pas = 1
    if len(t) > MAX_POINTS:
        pas = int(np.ceil(len(t) / MAX_POINTS))
        rem.append(f"Log très long : une mesure gardée sur {pas}.")
    def sortie(v, d):
        return [None if not np.isfinite(x) else round(float(x), d) for x in v[::pas]]
    return {"colonnes": [nom_t] + [g[2] for g in garde], "donnees": [sortie(t, 3)] + [sortie(g[3], 4) for g in garde],
            "source": source or "format inconnu, lu quand même", "reconnus": reconnus, "inconnus": inconnus,
            "remarques": list(dict.fromkeys(rem))}


def ecrire(L, chemin):
    """Log lu -> CSV de MapGab (« ; », point décimal), relu tel quel par tous les outils."""
    with open(chemin, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(L["colonnes"])
        for r in zip(*L["donnees"]):
            w.writerow(["" if x is None else x for x in r])
