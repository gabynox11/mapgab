"""Base de reconnaissance auto-apprenante des cartes.

Sources d'apprentissage (toutes automatiques) :
  - fichiers de description trouvés sur les disques : A2L (ASAP2), CSV/TXT « nom ; adresse » (export DAMOS, mappack) ;
  - profils (intégrés ou que tu remplis dans l'onglet Profil) ;
  - noms des dossiers (marque, calculateur).
Chaque carte nommée devient un exemple : dimensions + axes + valeurs + nom + rôle.
Pour un nouveau fichier, chaque carte trouvée est comparée aux exemples (même famille de calculateur) :
la plus ressemblante donne son nom et son rôle, avec un indice de confiance."""
import hashlib
import json
import re
import zlib
from pathlib import Path
import numpy as np

# familles de calculateur reconnues dans un texte (contenu du fichier, nom de dossier, EPK…)
_FAM_SURES = (r"EDC\s?1[5-7]\s?[A-Z]{0,2}\d{0,2}|EDC\s?7\w{0,4}|MEVD\s?17[\.\d]*|MED\s?(?:1[57]|9)[\.\d]*|MEV\s?\d+[\.\d]*"
              r"|ME\s?1?7[\.\d]*|ME\s?9[\.\d]*|ME\s?2\.\d[\.\d]*|MD1\w{0,6}|MG1\w{0,6}|MSD\s?8\d|MSV\s?\d{2}|MSS\s?\d{2}|MS\s?4\d"
              r"|PCR\s?2\.1|PPD\s?1\.\d|SID\s?\d{3}\w?|SIMOS\s?\d{0,2}[\.\d]*|MJD\s?\w{0,4}|MJ\s?8F\d|IAW\s?\w{2,4}|DCM\s?\d\.\d\w?"
              r"|DDCR|SIRIUS\s?\d+|EMS\s?3\d{3}|S[23]000\w{0,3}|DCU\s?\d+")
FAMILLE = re.compile(r"(?<![A-Z0-9])(" + _FAM_SURES + r")(?![A-Z])", re.I)
# dans un nom de dossier on accepte aussi les anciennes Motronic (M1.x à M7.x), trop ambiguës dans un binaire
FAMILLE_CHEMIN = re.compile(r"(?<![A-Z0-9])(" + _FAM_SURES + r"|M\s?[1-7]\.\d[\.\d]*)(?![A-Z])", re.I)

# nom de carte (conventions Bosch / courantes) -> rôle MapGab
ROLES_NOMS = [
    ("demande_conducteur", r"AccPed_trqEng|DrvWsh|FahrerWunsch|MDFAW|AccPed_.*[Tt]rq"),
    ("limiteur_couple", r"EngPrt_trqLim|TrqLim|MDBGRZ|trqLimMax|Lim.*Trq.*Eng"),
    ("couple_vers_quantite", r"FMTC_trq2q|trq2q|MEAB|Trq2Qnt"),
    ("limiteur_fumee", r"FlMng_rLmbdSmk(?!Rgn)|SmkLim|Rauch|rLmbdSmk(?!Rgn)|qLimSmk"),
    ("turbo_max", r"PCR_pDesMax|LDHMX|pBstMax|BstPrs.*Max"),
    ("consigne_turbo", r"PCR_pDesBas(?!Rgn)|LDRLMX|BstSP|pBstDes"),
    ("consigne_rail", r"Rail_pSetPoint(Base)?$|RailP_pSet|pRailDes|RailPDes"),
    ("duree_injection", r"InjVCD_tiET|tiET$|ti_ET"),
    ("limiteur_vitesse", r"VSSCD_vMax|vVeh_?Max(?!Gear)|VehV_?Max|vFzg_?Max|VFZG_?MX|FGR_vMax|SpdLim_v|VMax_?Lim"),
    ("consigne_ralenti", r"LIGov_nSetPoint|LIGov_nSet|nLLSoll|NLLM\b|IdlSpd_?n?Set|IdleSpdSet|LLR_nSoll|nmot_?ll_?soll"),
    ("consigne_air_egr", r"AirCtl_mDes|AirCtl_.*Des(Bas|Val)|MLSOLL|mL_?soll|EGR_?(Rate|Des|SP)|AGR_?Soll|EGRVlv_?.*Des"),
    ("linearisation_capteur", r"_?(SensLin|LinTab|CurLin|Lin_?CUR)|(Bst|Rail|Air|Atm|CTS|EngT|IAT|MAF|HFM)\w*_?(Lin|lin)\b|HFM_?Kenn|MAF_?Lin"),
]


def famille(texte: str, chemin=False) -> str:
    m = (FAMILLE_CHEMIN if chemin else FAMILLE).search((texte or "").replace("_", " "))
    return re.sub(r"\s", "", m.group()).upper().rstrip(".") if m else ""


def famille_courte(f: str) -> str:
    m = re.match(r"(EDC1[5-7]|EDC7|MEVD17|MED1[57]|MED9|MEV\d+|ME17|ME7|ME9|ME2|MD1|MG1|MSD8|MSV|MSS|MS4|PCR2\.1|PPD1|SID|SIMOS|MJD|DCM|MJ8F|IAW|DDCR|SIRIUS|EMS3|S[23]000|DCU|M[1-7]\.\d)", f or "")
    return m.group() if m else (f or "")


# noms français (ECM Titanium, WinOLS en français, damos traduits)
ROLES_NOMS_FR = [
    ("demande_conducteur", r"demande de couple en r[ée]gime standard|volont[ée] conducteur|demande de couple(?!.*(vitesse|d[ée]marrage|sport|acc[ée]l))"),
    ("limiteur_couple", r"limiteur de couple|couple maximum(?! (pour|sur) vitesse)"),
    ("couple_vers_quantite", r"masse inject[ée]e f\(?rpm|conversion couple|couple.*(d[ée]bit|quantit[ée])"),
    ("limiteur_fumee", r"limiteur fum[ée]e|limiteur de fum[ée]e|smoke"),
    ("turbo_max", r"(limiteur|maxi\w*).*(suralimentation|turbo|boost)|(suralimentation|turbo).*max"),
    ("consigne_turbo", r"(pression de )?suralimentation(?!.*max)|consigne.*turbo|turbo.*consigne|boost"),
    ("consigne_rail", r"pression (de )?rail|consigne.*rail|rail.*consigne"),
    ("duree_injection", r"temps (d')?injection|dur[ée]e d'injection"),
    ("limiteur_vitesse", r"vitesse (du )?v[ée]hicule max|limit\w* (de )?vitesse (max|v[ée]hicule)|limiteur (de )?vitesse|\bv ?max\b"),
    ("consigne_ralenti", r"r[ée]gime (de )?ralenti|consigne.*ralenti|ralenti.*consigne"),
    ("consigne_air_egr", r"(consigne|cible).*(masse d'air|d[ée]bit d'air|egr|recirculation)|taux (d')?egr|egr.*consigne"),
    ("linearisation_capteur", r"lin[ée]aris|courbe (du |de )?capteur|caract[ée]ristique (du |de )?capteur"),
]


def role_depuis_nom(nom: str) -> str:
    for role, motif in ROLES_NOMS:
        if re.search(motif, nom or ""):
            return role
    for role, motif in ROLES_NOMS_FR:
        if re.search(motif, nom or "", re.I):
            return role
    return ""


VERSION = 2


def init(db):
    db.execute("CREATE TABLE IF NOT EXISTS version_base(v INT)")
    v = db.execute("SELECT v FROM version_base").fetchone()
    if not v or v[0] < VERSION:
        db.executescript("DROP TABLE IF EXISTS etiquettes; DROP TABLE IF EXISTS descripteurs; DELETE FROM version_base;")
        db.execute("INSERT INTO version_base VALUES(?)", (VERSION,))
    db.executescript("""
    CREATE TABLE IF NOT EXISTS etiquettes(id INTEGER PRIMARY KEY, logiciel TEXT, ecu TEXT, famille TEXT, nom TEXT, role TEXT,
        source TEXT, unite TEXT, offset INT, nx INT, ny INT, cle_axes TEXT, axe_x TEXT, axe_y TEXT, donnees BLOB,
        UNIQUE(logiciel, offset));
    CREATE INDEX IF NOT EXISTS i_et_cle ON etiquettes(cle_axes);
    CREATE INDEX IF NOT EXISTS i_et_dims ON etiquettes(nx, ny, famille);
    CREATE INDEX IF NOT EXISTS i_et_ecu ON etiquettes(ecu);
    CREATE TABLE IF NOT EXISTS descripteurs(chemin TEXT PRIMARY KEY, mtime REAL, nb INT, format TEXT, epk TEXT,
        cible TEXT, logiciel TEXT, base INT);
    CREATE INDEX IF NOT EXISTS i_desc_sw ON descripteurs(logiciel);
    """)
    db.commit()


def cle_axes(c):
    return hashlib.sha1(json.dumps([c.nx, c.ny, list(c.axe_x), list(c.axe_y)]).encode()).hexdigest()[:16]


def ajouter(db, logiciel, ecu, carte, data, nom, source, role=None):
    role = role if role is not None else role_depuis_nom(nom)
    db.execute("""INSERT INTO etiquettes(logiciel,ecu,famille,nom,role,source,unite,offset,nx,ny,cle_axes,axe_x,axe_y,donnees)
                  VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                  ON CONFLICT(logiciel, offset) DO UPDATE SET nom=excluded.nom,
                  role=CASE WHEN excluded.role<>'' THEN excluded.role ELSE role END, source=excluded.source""",
               (logiciel, ecu, famille_courte(famille(ecu)), nom, role, source, getattr(carte, "unite", ""), carte.offset,
                carte.nx, carte.ny, cle_axes(carte), json.dumps(list(carte.axe_x)), json.dumps(list(carte.axe_y)),
                zlib.compress(json.dumps(carte.lire(data).astype(float).round(4).tolist()).encode(), 6)))


# ---------- lecture des fichiers de description ----------
A2L_CARAC = re.compile(r"/begin\s+CHARACTERISTIC\s+(\S+)\s+\"[^\"]*\"\s+(MAP|CURVE|VAL_BLK|VALUE|CUBOID)\s+(0x[0-9A-Fa-f]+)", re.S)
LIGNE_CSV = re.compile(r"([A-Za-z][\w\.\[\]]{3,})[^\n]*?\b(?:0x)?([0-9A-Fa-f]{5,8})\b")


def lire_descripteur(chemin: Path):
    """Renvoie [(nom, adresse)] depuis un A2L ou un CSV/TXT."""
    try:
        txt = chemin.read_text(encoding="latin-1", errors="ignore")
    except OSError:
        return []
    if chemin.suffix.lower() == ".a2l":
        return [(n, int(a, 16)) for n, _, a in A2L_CARAC.findall(txt)]
    out = []
    for ligne in txt.splitlines()[:20000]:
        m = LIGNE_CSV.search(ligne)
        if m and "_" in m.group(1):
            out.append((m.group(1), int(m.group(2), 16)))
    return out


def appliquer_descripteur(paires_nom_adr, cartes, data):
    """Associe les adresses (avec décalage de base éventuel) aux cartes trouvées dans le binaire."""
    par_e = {c.offset: c for c in cartes}
    par_d = {c.data_offset: c for c in cartes}
    meilleur, base_ok = [], 0
    for base in (0, 0x80000000, 0xA0000000, 0x800000, 0x400000, 0x1000000, 0x80000, 0x10000000):
        res = []
        for nom, adr in paires_nom_adr:
            a = adr - base
            c = par_e.get(a) or par_d.get(a)
            if c is not None:
                res.append((nom, c))
        if len(res) > len(meilleur):
            meilleur, base_ok = res, base
    return meilleur, base_ok


# ---------- reconnaissance ----------
def _corr(u, v):
    u, v = np.asarray(u, float).ravel(), np.asarray(v, float).ravel()
    if u.shape != v.shape:
        return 0.0
    if u.std() == 0 or v.std() == 0:
        return 1.0 if np.allclose(u, v, rtol=0.03) else 0.0
    return float(np.corrcoef(u, v)[0, 1])


def _corr_lot(M, v):
    """Même calcul que _corr, pour toutes les lignes d'une matrice d'un coup (rapide)."""
    v = np.asarray(v, float).ravel()
    if M.ndim != 2 or M.shape[1] != v.size:
        return np.array([_corr(m, v) for m in M]) if len(M) else np.zeros(0)
    mu, sv = M - M.mean(1, keepdims=True), v - v.mean()
    sm, ss = np.sqrt((mu ** 2).sum(1)), np.sqrt((sv ** 2).sum())
    with np.errstate(invalid="ignore", divide="ignore"):
        r = (mu @ sv) / (sm * ss)
    plat = (sm == 0) | (ss == 0)
    if plat.any():
        r[plat] = [1.0 if np.allclose(M[i], v, rtol=0.03) else 0.0 for i in np.where(plat)[0]]
    return np.nan_to_num(r)


def _matrice(axes):
    try:
        return np.array(axes, float)
    except ValueError:
        return np.zeros((0, 0))


_CACHE = {"version": None, "lignes": {}}


def _lignes_cache(db, sql, cle, params):
    """Les exemples de la base, axes déjà décodés, gardés en mémoire tant que la base ne change pas
    (évite de relire et décoder des dizaines de milliers d'exemples à chaque ouverture)."""
    if cle not in _CACHE["lignes"]:
        ls = [(l[0], l[1], l[2], l[3], l[4], l[5], json.loads(l[6]), json.loads(l[7]), l[8])
              for l in db.execute(sql, params).fetchall()]
        _CACHE["lignes"][cle] = (ls, _matrice([l[6] for l in ls]), _matrice([l[7] for l in ls]))
    return _CACHE["lignes"][cle]


def reconnaitre(db, data: bytes, cartes, logiciel: str, ecu: str, exclure=()):
    """Renvoie {offset: {nom, role, confiance, source}} pour les cartes reconnues.
    exclure : logiciels dont les exemples sont ignorés (banc de test : reconnaître sans « tricher »)."""
    fam = famille_courte(famille(ecu))
    out = {}
    ver = db.execute("SELECT MAX(id), (SELECT COUNT(*) FROM etiquettes WHERE id > 0) FROM etiquettes").fetchone()
    if _CACHE["version"] != ver:          # la base a changé : on relira les exemples
        _CACHE.update(version=ver, lignes={})
    sql = "SELECT logiciel, ecu, nom, role, source, offset, axe_x, axe_y, donnees FROM etiquettes WHERE "
    for c in cartes:
        if c.ny == 1 and c.nx < 6:
            continue
        lignes = db.execute(sql + "logiciel=? AND offset=? LIMIT 1", (logiciel, c.offset)).fetchall() \
            if logiciel and logiciel not in exclure else []
        axs = None
        if lignes:
            lignes = [(l[0], l[1], l[2], l[3], l[4], l[5], json.loads(l[6]), json.loads(l[7]), l[8]) for l in lignes]
        if not lignes:
            ck = cle_axes(c)
            lignes, MX, MY = _lignes_cache(db, sql + "cle_axes=? LIMIT 200", ("axes", ck), (ck,))
            axs = (MX, MY)
        if not lignes:
            lignes, MX, MY = _lignes_cache(db, sql + "nx=? AND ny=? AND (famille=? OR ?='') LIMIT 300", ("dims", c.nx, c.ny, fam),
                                           (c.nx, c.ny, fam, fam))
            axs = (MX, MY)
        if not lignes:
            continue
        if axs is not None:      # corrélation des axes de tous les exemples en une seule opération
            cx = _corr_lot(axs[0], c.axe_x)
            cy = np.ones(len(lignes)) if c.ny == 1 else _corr_lot(axs[1], c.axe_y)
        v = c.lire(data).astype(float)
        best = None
        for k_l, l in enumerate(lignes):
            if exclure and l[0] in exclure:
                continue
            if l[0] == logiciel and logiciel and l[5] == c.offset:
                sc = 1.0
            else:
                if axs is not None and (cx[k_l] < 0.97 or cy[k_l] < 0.97):
                    continue
                if fam and famille_courte(famille(l[1])) not in ("", fam):
                    continue
                ax = float(cx[k_l]) if axs is not None else _corr(l[6], c.axe_x)
                ay = float(cy[k_l]) if axs is not None else (1.0 if c.ny == 1 else _corr(l[7], c.axe_y))
                if ax < 0.97 or ay < 0.97:
                    continue
                o = np.array(json.loads(zlib.decompress(l[8])), float)
                dc = _corr(o, v)
                rel = v.mean() / o.mean() if o.mean() else 0
                if dc < 0.85 or not 0.6 < rel < 1.6:
                    continue
                ident = list(l[6]) == list(c.axe_x) and (c.ny == 1 or list(l[7]) == list(c.axe_y))
                sc = 0.5 * dc + 0.2 * (ax + ay) / 2 + 0.2 * (1 - min(1, abs(1 - rel))) + (0.1 if ident else 0)
            if best is None or sc > best[0]:
                best = (sc, l)
        if best and best[0] >= 0.8:
            l = best[1]
            out[c.offset] = {"nom": l[2], "role": l[3], "confiance": round(best[0], 2), "source": l[4],
                             "exemple": l[0]}
    # un rôle simple ne doit être donné qu'une fois : on garde la plus sûre
    vus = {}
    for off, r in sorted(out.items(), key=lambda kv: -kv[1]["confiance"]):
        if r["role"]:
            vus.setdefault(r["role"], []).append(off)
    for role, offs in vus.items():
        limite = 3 if role in ("demande_conducteur", "limiteur_fumee") else 1
        for off in offs[limite:]:
            out[off]["role"] = ""
    return out


def profil_auto(reco: dict, profil: dict):
    """Complète les rôles manquants d'un profil avec la reconnaissance. Renvoie le nb de rôles ajoutés."""
    cartes, auto = profil.setdefault("cartes", {}), profil.setdefault("auto", {})      # auto : supposées, pas encore confirmées
    n = 0
    multiples = {"demande_conducteur", "limiteur_fumee"}
    for off, r in sorted(reco.items(), key=lambda kv: -kv[1]["confiance"]):
        role = r["role"]
        if r.get("non_confirme") or "NON CONFIRM" in str(r.get("source", "")) or "non confirmée" in str(r.get("source", "")):
            continue                                       # donnée de la communauté non confirmée : jamais au profil
        if not role or cartes.get(role) and role not in multiples:
            continue
        if role in multiples:
            l = cartes.setdefault(role, [])
            if hex(off) not in [x.lower() for x in l] and len(l) < (4 if str(r.get("source", "")).startswith(("structure", "forme (apprise")) else 3):
                l.append(hex(off)); n += 1
                auto.setdefault(role, []).append(hex(off))
        else:
            cartes[role] = hex(off); n += 1
            auto[role] = [hex(off)]
    return n
