"""Bibliothèque auto-apprenante : indexe un ou plusieurs dossiers/disques de fichiers calculateur,
reconnaît seule les paires origine/modifié, apprend les modifications carte par carte et propose
des concordances statistiques (médiane de tous les fichiers similaires) pour un nouveau fichier.

Tout reste en local, dans bibliotheque/index.db (SQLite). Les fichiers du disque ne sont jamais modifiés."""
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path
import numpy as np
from .maps import trouver_cartes
from .profils import numero_logiciel
from . import reconnaissance as RC, formats, definitions as DF, pc_fichiers

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "bibliotheque" / "index.db"
CONFIG = RACINE / "bibliotheque" / "config.json"
EXT = {".bin", ".ori", ".mod", ".org", ".hex", ".dat", ".rom", ""}
TAILLE_MIN, TAILLE_MAX = 128 * 1024, 8 * 1024 * 1024
MOTS_ORI = re.compile(r"(^|[^a-z])(ori|orig|origine|original|stock|serie|série|lecture|read|backup)([^a-z]|$)", re.I)

_verrou = threading.Lock()
etat = {"en_cours": False, "message": "inactif", "fichiers": 0, "paires": 0, "cartes": 0, "dernier": None,
        "reconnaissables": 0, "calculateurs": 0, "descripteurs": 0}


_SCHEMA_OK = {"fait": False}
_verrou_schema = threading.Lock()


def _db():
    """Connexion à la base. Mode WAL : la lecture (ouverture d'un fichier glissé) n'est jamais bloquée par
    l'apprentissage qui écrit en même temps ; attente jusqu'à 60 s au lieu d'une erreur « database is locked »."""
    BASE.parent.mkdir(parents=True, exist_ok=True)
    if _SCHEMA_OK["fait"]:
        return sqlite3.connect(BASE, check_same_thread=False, timeout=60)
    with _verrou_schema:
        try:
            return _ouvrir_base()
        except sqlite3.DatabaseError as e:
            if isinstance(e, sqlite3.OperationalError) or not re.search("malformed|not a database", str(e)):
                raise
            from . import surete                        # base abîmée : la dernière sauvegarde prend sa place
            s = surete.restaurer_base(BASE)
            if s is None:
                raise
            print(f"Base de la bibliothèque abîmée : reprise de la sauvegarde {s}")
            return _ouvrir_base()


def _ouvrir_base():
    c = sqlite3.connect(BASE, check_same_thread=False, timeout=60)
    try:
        if not _SCHEMA_OK["fait"]:
            try:
                c.execute("PRAGMA journal_mode=WAL")
            except sqlite3.OperationalError:
                pass
            _schema(c)
            _SCHEMA_OK["fait"] = True
        return c
    except sqlite3.DatabaseError:
        c.close()
        raise


def _schema(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS fichiers(id INTEGER PRIMARY KEY, chemin TEXT UNIQUE, taille INT, mtime REAL,
        empreinte TEXT, logiciel TEXT, ecu TEXT, est_ori INT);
    CREATE TABLE IF NOT EXISTS paires(id INTEGER PRIMARY KEY, ori INT, modif INT, nb_cartes INT, UNIQUE(ori, modif));
    CREATE TABLE IF NOT EXISTS apprises(id INTEGER PRIMARY KEY, paire INT, logiciel TEXT, ecu TEXT, signature TEXT,
        offset INT, nx INT, ny INT, axe_x TEXT, axe_y TEXT, ori TEXT, ratio TEXT, gain REAL);
    CREATE INDEX IF NOT EXISTS i_sig ON apprises(signature);
    CREATE INDEX IF NOT EXISTS i_ecu ON apprises(ecu);
    CREATE TABLE IF NOT EXISTS ecartes(chemin TEXT PRIMARY KEY, taille INT, mtime REAL);
    CREATE TABLE IF NOT EXISTS comparaisons(ori INT, modif INT, resultat TEXT, PRIMARY KEY(ori, modif));
    CREATE TABLE IF NOT EXISTS meta(cle TEXT PRIMARY KEY, valeur TEXT);
    """)
    for col in ("indice TEXT", "base INT", "format TEXT", "taille_image INT"):
        try:
            c.execute("ALTER TABLE fichiers ADD COLUMN " + col)
        except sqlite3.OperationalError:
            pass
    RC.init(c)
    c.commit()


def config():
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception:
        return {"dossiers": [], "auto": True, "intervalle_min": 15}


def sauver_config(cfg):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")


def signature(c):
    """Signature indépendante de l'adresse : dimensions + forme des axes."""
    return f"{c.nx}x{c.ny}:{','.join(map(str, c.axe_x))}|{','.join(map(str, c.axe_y))}"


DESC_EXT = {".a2l", ".dam", ".xdf", ".kp"}
DESC_TXT = re.compile(r"damos|a2l|map|carto|pack|kp|ols|ident", re.I)
IGNORE = {".ols", ".kp", ".rar", ".zip", ".7z", ".pdf", ".exe", ".dll", ".jpg", ".png", ".doc", ".docx", ".xls",
          ".xlsx", ".htm", ".html", ".ini", ".log", ".json", ".py", ".drv", ".msi", ".iso",
          ".sys", ".cab", ".inf", ".cat", ".lnk", ".mp4", ".avi", ".mkv", ".chm", ".ttf", ".ocx", ".bat", ".cmd",
          ".reg", ".vmdk", ".vmem", ".vmsn", ".ico", ".gif", ".bmp", ".msu", ".jar", ".apk", ".url", ".db"}
TAILLE_MAX_TEXTE = 24 * 1024 * 1024


def _connus(db):
    """Fichiers déjà vus (indexés ou écartés) : chemin -> (taille, mtime). Ils ne sont plus jamais relus tant
    qu'ils ne changent pas."""
    d = {r[0]: (r[1], r[2], False) for r in db.execute("SELECT chemin, taille, mtime FROM fichiers")}
    d.update({r[0]: (r[1], r[2], True) for r in db.execute("SELECT chemin, taille, mtime FROM ecartes")})
    return d


def _inchange(connus, p, st):
    v = connus.get(str(p))
    return v is not None and v[0] == st.st_size and abs(v[1] - st.st_mtime) < 1


def _candidats(dossier, descripteurs=None, connus=None, db=None):
    """Binaires et images HEX/S19 (reconnus par leur contenu, quelle que soit l'extension) + fichiers de définition."""
    connus = connus or {}
    for racine, _, noms in os.walk(dossier):
        for n in noms:
            p = Path(racine) / n
            suf = p.suffix.lower()
            if descripteurs is not None and (suf in DESC_EXT or (suf in (".csv", ".txt") and DESC_TXT.search(n))):
                descripteurs.append(p)
                continue
            if descripteurs is not None and suf == ".xml":
                from . import universel as U
                if U.est_definition_xml(p):          # définitions RomRaider / EcuFlash : pour la base universelle
                    descripteurs.append(p)
                    continue
            if suf in IGNORE or "SANS_CHECKSUM" in n.upper() or "_MAPGAB_SCS" in n.upper():
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            t = st.st_size
            if not TAILLE_MIN // 4 <= t <= TAILLE_MAX_TEXTE:
                continue
            if _inchange(connus, p, st):
                if connus[str(p)][2]:
                    continue                    # déjà écarté (pas un fichier calculateur) : on ne le relit pas
                yield p                         # déjà indexé : simple vérification de date, sans lecture
                continue
            if suf in EXT and TAILLE_MIN <= t <= TAILLE_MAX:
                yield p
                continue
            try:
                with open(p, "rb") as f:
                    ok = formats.type_fichier(f.read(512)) != "brut"
                    if not ok and TAILLE_MIN // 2 <= t <= TAILLE_MAX and (t & (t - 1) == 0 or re.search(r"\d", suf)):
                        from .catalogue import SIGNATURES       # lecture brute à extension inhabituelle (.Bin114-679, .2024…)
                        f.seek(0)
                        ok = bool(SIGNATURES.search(f.read()))
            except OSError:
                continue
            if ok:
                yield p
            elif db is not None:
                db.execute("INSERT OR REPLACE INTO ecartes VALUES(?,?,?)", (str(p), st.st_size, st.st_mtime))


def lire_image(chemin):
    """Image binaire d'un fichier (brut, Intel HEX, S19)."""
    return formats.lire(chemin)


def _texte(data):
    """Chaînes lisibles du binaire (pour chercher la famille sans faux positifs dans les données)."""
    return " ".join(m.group().decode("ascii", "ignore") for m in re.finditer(rb"[\x20-\x7e]{5,}", data))


def _ecu_court(data):
    return ecu_de(data)


# numéros matériel Bosch 0281…… (diesel) : plages sans ambiguïté -> famille
PLAGES_BOSCH = [((1000000, 1999999), "EDC15"), ((10000000, 10999999), "EDC15"), ((12000000, 14999999), "EDC16"),
                ((17000000, 19999999), "EDC17"), ((30000000, 39999999), "MD1")]
MARQUES = re.compile(r"\b(ALFA|FIAT|LANCIA|ABARTH|BMW|MINI|MERCEDES|AUDI|VW|VOLKSWAGEN|SEAT|SKODA|PORSCHE|RENAULT|DACIA|NISSAN|"
                     r"PEUGEOT|CITROEN|OPEL|FORD|VOLVO|TOYOTA|HYUNDAI|KIA|MAZDA|HONDA|SAAB|JEEP|CHRYSLER|LAND ?ROVER|JAGUAR)\b", re.I)
MOTEURS_RENAULT = re.compile(r"\b([KFMDHVR]\d[A-Z]\d{0,3}|K9K\w*|F4R\w*|K4M\w*|D4F\w*|M4R\w*|H4J\w*|V4Y\w*|R9M\w*|M9R\w*)", re.I)


# références pièce VAG connues -> famille (liste volontairement courte : seulement les cas sûrs)
VAG_PIECES = [(rb"03L906023", "PCR2.1"), (rb"03L906018|03L906022", "EDC17"), (rb"03G906018", "EDC16")]


def ecu_de(data, chemin=""):
    """Famille du calculateur : 1) texte du binaire, 2) n° matériel Bosch, 3) nom du fichier / des dossiers,
    4) à défaut, marque + moteur lus dans le chemin (pour le classement, sans filtrer la reconnaissance)."""
    f = RC.famille(_texte(data)) if data else ""
    if f:
        return f
    if data:
        for motif, fam in VAG_PIECES:
            if re.search(motif, data):
                return fam
        for m in re.finditer(rb"0281(\d{6})", data):
            n = int(m.group(1))
            fam = next((v for (a, b), v in PLAGES_BOSCH if a <= n <= b), None)
            if fam:
                return fam
    f = RC.famille(str(chemin), chemin=True)
    if f:
        return f
    ch = str(chemin).replace("_", " ")
    m = re.search(r"(?<!\d)0281(\d{6})(?!\d)", ch)
    if m:
        n = int(m.group(1))
        fam = next((v for (a, b), v in PLAGES_BOSCH if a <= n <= b), None)
        if fam:
            return fam
    marque = MARQUES.search(ch)
    if data and re.search(rb"1037\d{6}", data):
        return f"Bosch ({marque.group().upper()})" if marque else "Bosch"
    if marque:
        mot = MOTEURS_RENAULT.search(Path(ch).name) if marque.group().upper() in ("RENAULT", "DACIA", "NISSAN") else None
        return f"{marque.group().upper()}{' ' + mot.group().upper() if mot else ''}"
    return "inconnu"


VERSION_CLASSEMENT = 3


def reclasser(db, log=print):
    """Relit les fichiers « inconnu » déjà indexés pour leur donner une famille (une fois par version des règles)."""
    db.execute("CREATE TABLE IF NOT EXISTS meta(cle TEXT PRIMARY KEY, valeur TEXT)")
    v = db.execute("SELECT valeur FROM meta WHERE cle='classement'").fetchone()
    if v and int(v[0]) >= VERSION_CLASSEMENT:
        return 0
    rows = db.execute("SELECT id, chemin, ecu, logiciel FROM fichiers WHERE ecu='inconnu' OR ecu IS NULL OR ecu='' "
                      "OR logiciel IS NULL OR logiciel=''").fetchall()
    n = 0
    for k, (i, ch, ecu0, sw0) in enumerate(rows):
        if k % 20 == 0:
            _pause()
        try:
            data = formats.lire(ch)[0] if Path(ch).exists() else b""
        except Exception:  # noqa
            data = b""
        if not data:
            continue
        e = ecu_de(data, ch) if ecu0 in (None, "", "inconnu") else ecu0
        sw = sw0 or numero_logiciel(data) or ""       # n° VAG (pièce + jeu de données) pour les non-Bosch
        if e != ecu0 or sw != sw0:
            db.execute("UPDATE fichiers SET ecu=?, logiciel=? WHERE id=?", (e, sw, i))
            n += 1
    db.execute("INSERT OR REPLACE INTO meta VALUES('classement', ?)", (str(VERSION_CLASSEMENT),))
    db.commit()
    if n:
        log(f"Classement : {n} fichiers « inconnu » rattachés à une famille de calculateur ou une marque")
    return n


PAUSE = threading.Event()      # posée pendant qu'un fichier glissé est analysé (WinOLS, ECM…)


def _pause(tache=None, db=None):
    """Bloque l'apprentissage de fond tant que MapGab travaille sur un fichier glissé."""
    if not PAUSE.is_set():
        return
    if db is not None:
        try:
            db.commit()
        except sqlite3.Error:
            pass
    ancienne = tache.etape if tache else ""
    if tache:
        tache.avance(plus=0, etape="En pause : MapGab travaille sur le fichier que tu as glissé")
    while PAUSE.is_set():
        if tache:
            tache.verifier()
        time.sleep(1)
    if tache:
        tache.avance(plus=0, etape=ancienne)


def indexer(dossiers=None, log=print, stop=None):
    """Indexe les nouveaux fichiers, crée les paires, apprend. Peut être relancé : ne refait que le neuf."""
    if not _verrou.acquire(blocking=False):
        log("Indexation déjà en cours")
        return
    from . import progression as PG
    tache = PG.Tache("Bibliothèque : apprentissage", total=1000, type_="recherche")
    log = tache.journal(log, plus=0)

    db_courante = [None]

    def phase(debut, fin, i, n, etape):
        """Pourcentage global stable : chaque phase occupe une tranche fixe de la barre."""
        _pause(tache, db_courante[0])
        f = (i / n) if n else 1
        tache.avance(fait=int(10 * (debut + (fin - debut) * f)), etape=etape)
    try:
        etat["en_cours"] = True
        db = _db()
        dossiers = list(dict.fromkeys([str(RACINE / "fichiers")] + list(dossiers or config()["dossiers"])))
        nouveaux, descs = 0, []
        db_courante[0] = db
        connus = _connus(db)
        # 1) inventaire (0-5 %) : on liste d'abord tout, pour connaître le total
        liste = []
        for d in dossiers:
            if not Path(d).exists():
                log(f"Dossier introuvable (disque débranché ?) : {d}")
                continue
            for k, p in enumerate(_candidats(d, descs, connus, db)):
                if k % 50 == 0:
                    _pause(tache, db)
                if k % 500 == 0:
                    db.commit()
                liste.append(p)
                if k % 200 == 0:
                    tache.avance(fait=min(49, 5 + len(liste) // 400), etape=f"Inventaire : {len(liste)} fichiers trouvés…")
                if stop and stop.is_set():
                    return
        log(f"Inventaire : {len(liste)} fichiers calculateur et {len(descs)} définitions dans {len(dossiers)} dossier(s)")
        # 2) indexation (5-55 %)
        for i, p in enumerate(liste, 1):
            _pause(tache, db)
            if i % 5 == 1 or len(liste) < 200:
                phase(5, 55, i - 1, len(liste), f"Indexation : fichier {i}/{len(liste)} — {p.name}")
            if True:
                if stop and stop.is_set():
                    return
                st = p.stat()
                row = db.execute("SELECT taille, mtime FROM fichiers WHERE chemin=?", (str(p),)).fetchone()
                if row and row[0] == st.st_size and abs(row[1] - st.st_mtime) < 1:
                    continue
                try:
                    data, base_img, fmt = formats.lire(p)
                except (OSError, MemoryError):
                    continue
                if len(data) < TAILLE_MIN // 4:
                    db.execute("INSERT OR REPLACE INTO ecartes VALUES(?,?,?)", (str(p), st.st_size, st.st_mtime))
                    continue
                sw = numero_logiciel(data) or ""
                ori = 1 if MOTS_ORI.search(p.stem) else 0
                ecu = ecu_de(data, p)
                indice = " / ".join(p.parent.parts[-3:])
                db.execute("INSERT OR REPLACE INTO fichiers(chemin,taille,mtime,empreinte,logiciel,ecu,est_ori,indice) VALUES(?,?,?,?,?,?,?,?)",
                           (str(p), st.st_size, st.st_mtime, hashlib.sha1(data).hexdigest(), sw, ecu, ori, indice))
                db.execute("UPDATE fichiers SET base=?, format=?, taille_image=? WHERE chemin=?", (base_img, fmt, len(data), str(p)))
                nouveaux += 1
                etat["message"] = f"Indexé : {p.name}"
                if nouveaux % 25 == 0:
                    db.commit()
                    log(f"{nouveaux} nouveaux fichiers indexés…")
        db.commit()
        log(f"{nouveaux} nouveau(x) fichier(s) indexé(s)")
        phase(5, 55, 1, 1, "Classement des calculateurs inconnus")
        reclasser(db, log)
        _apparier(db, log, stop, prog=lambda i, n, e: phase(55, 85, i, n, e))
        _descripteurs(db, descs, log, stop, prog=lambda i, n, e: phase(85, 97, i, n, e))
        phase(97, 100, 0, 1, "Intégration des relevés WinOLS")
        apprendre_winols_tout(log)
        phase(97, 100, 1, 1, "Mise à jour de la base de reconnaissance")
        _maj_etat(db)
        etat["dernier"] = time.strftime("%d/%m %H:%M")
        log(f"Bibliothèque : {etat['fichiers']} fichiers, {etat['calculateurs']} types de calculateur, {etat['paires']} paires, "
            f"{etat['cartes']} modifs apprises, {etat['reconnaissables']} cartes reconnaissables")
    finally:
        try:                                    # arrêt demandé : on garde ce qui a déjà été appris
            if db_courante[0] is not None:
                db_courante[0].commit()
        except Exception:  # noqa
            pass
        tache.silencieux = not locals().get("nouveaux")     # rien de neuf appris : pas d'annonce vocale
        tache.fin()
        etat["en_cours"] = False
        etat["message"] = "inactif"
        _verrou.release()


def _descripteurs(db, descs, log, stop, prog=None):
    """Lit A2L / DAMOS / XDF / CSV, les associe aux binaires voisins et apprend toutes les cartes décrites."""
    for n_d, d in enumerate(descs, 1):
        if prog:
            prog(n_d - 1, len(descs), f"Définitions : {n_d}/{len(descs)} — {d.name}")
        if stop and stop.is_set():
            return
        try:
            mt = d.stat().st_mtime
        except OSError:
            continue
        if d.suffix.lower() in (".xdf", ".a2l", ".xml"):
            try:                       # la base universelle apprend chaque définition (une fois par version)
                from . import universel as U
                U.apprendre_definition(d, log)
            except Exception:  # noqa
                pass
            if d.suffix.lower() == ".xml":
                continue
        row = db.execute("SELECT mtime FROM descripteurs WHERE chemin=?", (str(d),)).fetchone()
        if row and abs(row[0] - mt) < 1:
            continue
        etat["message"] = f"Lecture de {d.name}"
        try:
            D = DF.lire_definition(d)
        except Exception as e:  # noqa
            log(f"{d.name} illisible : {e}")
            D = None
        total, cible, sw_c, base_c = 0, "", "", 0
        if D:
            bins = [b for b in db.execute("SELECT chemin, logiciel, ecu, base FROM fichiers WHERE chemin LIKE ? ORDER BY est_ori DESC, mtime",
                                          (str(d.parent) + os.sep + "%",)).fetchall() if Path(b[0]).parent == d.parent]
            epk = (D.get("epk") or "").strip().encode("latin-1", "ignore")[:40]
            essais = []
            for chemin, sw, ecu, base in bins[:8]:
                try:
                    data, base_img, _ = formats.lire(chemin)
                except OSError:
                    continue
                score = (3 if epk and len(epk) > 8 and epk in data else 0) + (2 if sw and (sw in d.name or sw[-6:] in d.name) else 0) \
                        + (1 if Path(chemin).stem.lower()[:6] in d.stem.lower() else 0)
                essais.append((score, chemin, sw, ecu, data, base_img))
            essais.sort(key=lambda e: -e[0])
            for score, chemin, sw, ecu, data, base_img in essais[:3]:
                cs, base = DF.instancier(D, data, base_img, trouver_cartes(data, courbes=True) if D["format"] == "CSV" else None)
                attendu = len(D.get("carac") or D.get("entrees") or D.get("tables") or D.get("noms") or [1])
                if len(cs) < max(5, 0.02 * attendu):
                    continue
                for c in cs:
                    if c.ny > 1 or c.nx >= 6 or RC.role_depuis_nom(c.nom):
                        RC.ajouter(db, sw, ecu if ecu != "inconnu" else RC.famille(D.get("epk", "")) or ecu, c, data, c.nom,
                                   f"{D['format']} {d.name}")
                        total += 1
                cible, sw_c, base_c = chemin, sw, base
                log(f"{D['format']} {d.name} → {Path(chemin).name} : {len(cs)} cartes décodées"
                    + (f", {total} apprises" if total else ""))
                break
            if not total:
                log(f"{d.name} : aucun binaire correspondant trouvé dans le dossier")
        db.execute("INSERT OR REPLACE INTO descripteurs(chemin, mtime, nb, format, epk, cible, logiciel, base) VALUES(?,?,?,?,?,?,?,?)",
                   (str(d), mt, total, D["format"] if D else "", (D or {}).get("epk", ""), cible, sw_c, base_c))
        db.commit()


def definition_pour(data: bytes, dossier_local=None):
    """Retrouve une définition (A2L/DAMOS/XDF/CSV) pour cette image : même EPK, même logiciel, ou fichier voisin."""
    db = _db()
    sw = numero_logiciel(data) or ""
    cands = []
    for chemin, fmt, epk, lsw in db.execute("SELECT chemin, format, epk, logiciel FROM descripteurs WHERE nb>0").fetchall():
        e = (epk or "").strip().encode("latin-1", "ignore")[:40]
        if (e and len(e) > 8 and e in data) or (sw and lsw == sw):
            cands.append(chemin)
    if dossier_local:
        cands += [str(p) for p in Path(dossier_local).iterdir() if p.suffix.lower() in DESC_EXT
                  and not re.search(r"_MapGab$", p.stem)]        # nos propres exports ne sont pas des définitions
    from . import packs as PK
    cands += PK.reserves(data)                                       # map packs partagés, faits pour ce logiciel précis
    for chemin in dict.fromkeys(cands):
        if not pc_fichiers.present(chemin):
            continue
        try:
            D = DF.lire_definition(chemin)
        except Exception:  # noqa
            continue
        yield chemin, D

def definitions_disponibles(ecu_cible=""):
    """Définitions apprises (A2L/DAMOS/XDF) avec leur binaire de référence ; même famille en premier."""
    db = _db()
    fam = RC.famille_courte(RC.famille(ecu_cible))
    out = []
    for chemin, fmt, nb, cible, sw in db.execute("SELECT chemin, format, nb, cible, logiciel FROM descripteurs WHERE nb>0 AND cible<>''").fetchall():
        row = db.execute("SELECT ecu, COALESCE(taille_image, taille) FROM fichiers WHERE chemin=?", (cible,)).fetchone()
        ecu = row[0] if row else ""
        out.append({"chemin": chemin, "nom": Path(chemin).name, "format": fmt, "cartes": nb, "cible": cible,
                    "ecu": ecu, "taille_image": row[1] if row else 0,
                    "meme_famille": bool(fam) and RC.famille_courte(RC.famille(ecu)) == fam})
    out.sort(key=lambda d: (not d["meme_famille"], -d["cartes"]))
    return out


def apprendre_profil(data: bytes, profil: dict, source: str):
    """Les rôles d'un profil (intégré ou rempli par toi) deviennent des exemples de reconnaissance."""
    from .profils import adresses, ROLES
    db = _db()
    sw, ecu = numero_logiciel(data) or "", _ecu_court(data)
    cs = {c.offset: c for c in trouver_cartes(data, courbes=True)}
    n = 0
    for role in ROLES:
        for a in adresses(profil, role):
            c = cs.get(a)
            if c is None:
                continue
            ex = db.execute("SELECT nom FROM etiquettes WHERE logiciel=? AND offset=?", (sw, c.offset)).fetchone()
            RC.ajouter(db, sw, ecu, c, data, ex[0] if ex and ex[0] else ROLES[role][0], source, role=role)
            n += 1
    db.commit()
    return n


def apprendre_winols(data: bytes, cartes, comparaison: dict, reco=None, log=None):
    """Les emplacements confirmés par WinOLS ET MapGab deviennent des exemples de reconnaissance
    (forme, axes, valeurs) : MapGab les retrouvera sur d'autres logiciels de la même famille."""
    db = _db()
    sw, ecu = numero_logiciel(data) or "", _ecu_court(data)
    par_off = {c.offset: c for c in cartes}
    reco = reco or {}
    db.execute("""CREATE TABLE IF NOT EXISTS winols_vu(logiciel TEXT, ecu TEXT, adresse INT, type TEXT, etat TEXT,
                  carte INT, PRIMARY KEY(logiciel, adresse))""")
    n = 0
    for l in comparaison.get("lignes", []):
        db.execute("INSERT OR REPLACE INTO winols_vu VALUES(?,?,?,?,?,?)",
                   (sw, ecu, l["adresse"], l.get("winols", ""), l["etat"], l.get("carte")))
        if l["etat"] != "commune":
            continue
        c = par_off.get(l.get("carte"))
        if c is None or (c.ny == 1 and c.nx < 6):
            continue
        ex = db.execute("SELECT nom, role, source FROM etiquettes WHERE logiciel=? AND offset=?", (sw, c.offset)).fetchone()
        r = reco.get(c.offset, {})
        if ex and ex[2] not in ("winols",):          # déjà mieux décrite (définition, profil, log) : on garde
            continue
        nom = r.get("nom") or (ex[0] if ex else "") or f"Carte {c.nx}×{c.ny} confirmée WinOLS ({l.get('winols', '')})"
        RC.ajouter(db, sw, ecu, c, data, nom, "winols", role=r.get("role", "") if r.get("confiance", 0) >= 0.9 else "")
        n += 1
    db.commit()
    if log and n:
        log(f"{n} emplacements confirmés par WinOLS ajoutés à la base de reconnaissance ({sw or 'logiciel ?'})")
    return n


# ---------------------------------------------------------------- base des identifications
def _table_ident(db):
    db.execute("""CREATE TABLE IF NOT EXISTS identifications(logiciel TEXT, ecu TEXT, famille TEXT, source TEXT, adresse INT,
                  nom TEXT, role TEXT, nx INT, ny INT, facteur REAL, carte INT, etat TEXT, quand TEXT,
                  PRIMARY KEY(logiciel, source, adresse))""")


def noter_identifications(data, source, comparaison, liste_source=None, log=None):
    """Garde tout ce qu'une source (winols, ecm, log, profil) a dit de ce logiciel : adresse, nom, taille, facteur,
    carte MapGab correspondante. Sert à déchiffrer plus vite ce logiciel et ses voisins."""
    import datetime
    db = _db(); _table_ident(db)
    sw, ecu = numero_logiciel(data) or "", ecu_de(data)
    fam = RC.famille_courte(RC.famille(ecu)) or ecu
    src = {d["adresse"]: d for d in (liste_source or [])}
    quand = datetime.datetime.now().isoformat(timespec="seconds")
    n = 0
    for l in comparaison.get("lignes", []):
        if l["etat"] == "MapGab seul":
            continue
        d = src.get(l["adresse"], {})
        nom = d.get("nom") or l.get("winols", "")
        db.execute("INSERT OR REPLACE INTO identifications VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (sw, ecu, fam, source, l["adresse"], nom, RC.role_depuis_nom(nom) or l.get("role", ""),
                    d.get("nx", 0), d.get("ny", 0), d.get("facteur", 1.0), l.get("carte"), l["etat"], quand))
        n += 1
    db.commit()
    return n


def apprendre_nommees(data, cartes, comparaison, liste_source, source, log=None):
    """Cartes nommées par une source externe (ECM) ET retrouvées par MapGab : deviennent des exemples
    de reconnaissance avec leur nom et leur rôle."""
    db = _db()
    sw, ecu = numero_logiciel(data) or "", ecu_de(data)
    par_off = {c.offset: c for c in cartes}
    noms = {d["adresse"]: d.get("nom", "") for d in liste_source or []}
    n = 0
    for l in comparaison.get("lignes", []):
        c = par_off.get(l.get("carte"))
        nom = noms.get(l["adresse"], "")
        if c is None or not nom or l["etat"] not in ("commune", "désaccord"):
            continue
        ex = db.execute("SELECT source FROM etiquettes WHERE logiciel=? AND offset=?", (sw, c.offset)).fetchone()
        if ex and ex[0] in ("definition", "profil", "log", "a2l", "dam", "xdf"):
            continue
        RC.ajouter(db, sw, ecu, c, data, nom, source, role=RC.role_depuis_nom(nom))
        n += 1
    db.commit()
    if log and n:
        log(f"{n} cartes nommées par {source.upper()} ajoutées à la base de reconnaissance")
    return n


def voisins(data, limite=8):
    """Fichiers de la bibliothèque proches : même logiciel, même matériel, même famille et même taille."""
    db = _db(); _table_ident(db)
    sw, ecu = numero_logiciel(data) or "", ecu_de(data)
    fam = RC.famille_courte(RC.famille(ecu))
    hw = sorted({m.group().decode() for m in re.finditer(rb"0281\d{6}", data)})
    out = {"logiciel": sw, "ecu": ecu, "famille": fam, "materiel": hw, "fichiers": [], "identifications": {}}
    rows = db.execute("SELECT chemin, logiciel, ecu, COALESCE(taille_image, taille) FROM fichiers").fetchall()
    def score(r):
        s = 0
        if sw and r[1] == sw: s += 10
        if fam and RC.famille_courte(RC.famille(r[2] or "")) == fam: s += 3
        if r[3] == len(data): s += 1
        if sw and r[1] and r[1][:7] == sw[:7] and r[1] != sw: s += 2
        return s
    cl = sorted(((score(r), r) for r in rows), key=lambda t: -t[0])
    out["fichiers"] = [{"chemin": r[0], "logiciel": r[1], "ecu": r[2], "score": sc} for sc, r in cl[:limite] if sc >= 3]
    for src, n in db.execute("SELECT source, COUNT(*) FROM identifications WHERE logiciel=? GROUP BY source", (sw,)):
        out["identifications"][src] = n
    out["meme_famille_identifiee"] = db.execute(
        "SELECT COUNT(DISTINCT logiciel) FROM identifications WHERE famille=? AND logiciel<>?", (fam, sw)).fetchone()[0] if fam else 0
    return out


def apprendre_winols_tout(log=print):
    """Rejoue l'apprentissage pour chaque liste WinOLS enregistrée dont le fichier est dans la bibliothèque."""
    from . import winols
    if not winols.DOSSIER.exists():
        return 0
    db = _db()
    total = 0
    for f in winols.DOSSIER.glob("*.json"):
        sw = f.stem
        if sw in ("inconnu", "reglages"):
            continue
        cle, ver = f"winols:{sw}", str(int(f.stat().st_mtime))
        v = db.execute("SELECT valeur FROM meta WHERE cle=?", (cle,)).fetchone()
        if v and v[0] == ver:
            continue                            # déjà intégrée
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (cle, ver)); db.commit()
        # la liste n'est apprise que sur le fichier exact relevé par WinOLS (empreinte dans le nom du relevé) :
        # un autre fichier du même logiciel peut avoir ses cartes ailleurs
        m = re.fullmatch(r"(.+)_([0-9a-f]{12})(?:__demo)?", sw)
        if not m:
            continue                            # ancien relevé sans empreinte : fichier exact inconnu, pas appris
        import hashlib
        data = None
        for (chemin,) in db.execute("SELECT chemin FROM fichiers WHERE logiciel=?", (m.group(1),)).fetchall():
            try:
                d, _, _ = formats.lire(chemin)
            except Exception:  # noqa
                continue
            if hashlib.sha1(bytes(d)).hexdigest()[:12] == m.group(2):
                data = d
                break
        if data is None:
            continue
        try:
            cartes = trouver_cartes(data, courbes=True)
            comp = winols.comparer(cartes, winols.charger(sw), data, reconnaitre(data, cartes))
            total += apprendre_winols(data, cartes, comp, reconnaitre(data, cartes))
        except Exception as e:  # noqa
            log(f"Liste WinOLS {sw} non apprise : {e}")
    if total:
        log(f"WinOLS : {total} emplacements confirmés intégrés à la reconnaissance")
    return total


def reconnaitre(data: bytes, cartes):
    return RC.reconnaitre(_db(), data, cartes, numero_logiciel(data) or "", _ecu_court(data))


def frequence_modif(cartes):
    """Combien de paires apprises ont modifié chaque carte (même forme) : repère les cartes « de préparation »."""
    db = _db()
    out = {}
    for c in cartes:
        n = db.execute("SELECT COUNT(DISTINCT paire) FROM apprises WHERE signature=?", (signature(c),)).fetchone()[0]
        if n:
            out[c.offset] = n
    return out


def _maj_etat(db):
    etat["fichiers"] = db.execute("SELECT COUNT(*) FROM fichiers").fetchone()[0]
    etat["paires"] = db.execute("SELECT COUNT(*) FROM paires").fetchone()[0]
    etat["cartes"] = db.execute("SELECT COUNT(*) FROM apprises").fetchone()[0]
    etat["reconnaissables"] = db.execute("SELECT COUNT(*) FROM etiquettes").fetchone()[0]
    etat["calculateurs"] = db.execute("SELECT COUNT(DISTINCT ecu) FROM fichiers WHERE ecu<>'inconnu'").fetchone()[0]
    etat["descripteurs"] = db.execute("SELECT COUNT(*) FROM descripteurs WHERE nb>0").fetchone()[0]


def _apparier(db, log, stop, prog=None):
    lignes = db.execute("SELECT id, chemin, empreinte, est_ori, mtime, logiciel, COALESCE(taille_image, taille) FROM fichiers").fetchall()
    groupes = {}
    for r in lignes:
        cle = (r[5] or "dossier:" + str(Path(r[1]).parent), r[6])
        groupes.setdefault(cle, []).append(r)
    multi = [(k, g) for k, g in groupes.items() if len(g) >= 2]
    for n_g, ((sw, _), g) in enumerate(multi, 1):
        if prog:
            prog(n_g - 1, len(multi), f"Comparaison origine / modifié : groupe {n_g}/{len(multi)} ({len(g)} fichiers)")
        ref = sorted(g, key=lambda r: (-r[3], r[4]))[0]
        a_faire = [r for r in g if r[0] != ref[0] and r[2] != ref[2]
                   and not db.execute("SELECT 1 FROM comparaisons WHERE ori=? AND modif=?", (ref[0], r[0])).fetchone()
                   and not db.execute("SELECT 1 FROM paires WHERE ori=? AND modif=?", (ref[0], r[0])).fetchone()]
        if not a_faire:
            continue                            # tout ce groupe est déjà compris : aucune relecture
        try:
            a = formats.lire(ref[1])[0]
        except OSError:
            continue
        cartes = None
        for r in a_faire:
            if stop and stop.is_set():
                return
            try:
                b = formats.lire(r[1])[0]
            except OSError:
                continue
            res = "taille"
            if len(b) == len(a):
                nd = int((np.frombuffer(a, np.uint8) != np.frombuffer(b, np.uint8)).sum())
                res = "identique" if nd < 8 else ("autre" if nd > len(a) * 0.05 else "paire")
            db.execute("INSERT OR REPLACE INTO comparaisons VALUES(?,?,?)", (ref[0], r[0], res))
            if res != "paire":                  # identique, ou autre logiciel / autre lecture
                continue
            cartes = cartes or trouver_cartes(a, courbes=True)
            n = _apprendre(db, ref[0], r[0], sw if not sw.startswith("dossier:") else "", a, b, cartes)
            log(f"Paire apprise : {Path(ref[1]).name} → {Path(r[1]).name} : {n} cartes modifiées")
        db.commit()

def _apprendre(db, id_ori, id_mod, sw, a, b, cartes):
    cur = db.execute("INSERT OR IGNORE INTO paires(ori, modif, nb_cartes) VALUES(?,?,0)", (id_ori, id_mod))
    pid = cur.lastrowid
    ecu = _ecu_court(a)
    n = 0
    for c in cartes:
        o, m = c.lire(a).astype(float), c.lire(b).astype(float)
        if np.array_equal(o, m):
            continue
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.where(o > 0, m / o, 1.0)
        ch = r != 1
        db.execute("INSERT INTO apprises(paire,logiciel,ecu,signature,offset,nx,ny,axe_x,axe_y,ori,ratio,gain) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (pid, sw, ecu, signature(c), c.offset, c.nx, c.ny, json.dumps(list(c.axe_x)), json.dumps(list(c.axe_y)),
                    json.dumps(o.astype(int).tolist()), json.dumps(np.round(r, 7).tolist()),
                    float((r[ch].mean() - 1) * 100) if ch.any() else 0.0))
        n += 1
    db.execute("UPDATE paires SET nb_cartes=? WHERE id=?", (n, pid))
    return n


def statistiques():
    db = _db()
    _maj_etat(db)
    par_ecu = db.execute("""SELECT f.ecu, COUNT(DISTINCT f.id), COUNT(DISTINCT p.id),
                            (SELECT COUNT(*) FROM etiquettes e WHERE e.ecu=f.ecu) FROM fichiers f
                            LEFT JOIN paires p ON p.ori=f.id GROUP BY f.ecu ORDER BY 2 DESC LIMIT 60""").fetchall()
    return {**etat, "dossiers": config()["dossiers"],
            "par_ecu": [{"ecu": e, "fichiers": n, "paires": p, "reconnaissables": r} for e, n, p, r in par_ecu]}


SUPPRESSION = re.compile(r"egr|dpf|fap|adblue|davinci|\bdtc\b|delete|[_\W]off\b", re.I)


def paires_suppression(db):
    """Paires dont la carto modifiée est une suppression EGR / FAP / AdBlue (DaVinci, « EGR off »…) : jamais
    utilisées pour proposer des modifications ni pour les tendances partagées."""
    try:
        return {pid for pid, ch in db.execute("SELECT p.id, f.chemin FROM paires p JOIN fichiers f ON f.id=p.modif")
                if SUPPRESSION.search(Path(ch).name)}
    except Exception:  # noqa
        return set()


def proposer(data: bytes, cartes=None, seuil=0.98, min_sources=1):
    """Pour chaque carte du fichier, retrouve les cartes apprises équivalentes et renvoie le ratio médian
    cellule par cellule. Même logiciel : même adresse exigée. Autre logiciel : axes et contenu quasi identiques,
    et chaque carte apprise n'est associée qu'à une seule carte du fichier (la plus ressemblante)."""
    db = _db()
    cartes = cartes or trouver_cartes(data, courbes=True)
    ecu, sw = _ecu_court(data), numero_logiciel(data) or ""
    exclues = paires_suppression(db)
    sql = "SELECT id, paire, logiciel, offset, ori, ratio, axe_x, axe_y FROM apprises WHERE nx=? AND ny=? AND (ecu=? OR logiciel=?)"
    meilleurs = {}   # (paire, offset appris) -> (score, carte cible, ligne)
    for c in cartes:
        if c.ny == 1 and c.nx < 6:
            continue
        v = c.lire(data).astype(float)
        for l in db.execute(sql, (c.nx, c.ny, ecu, sw)).fetchall():
            if l[1] in exclues:
                continue
            if l[2] == sw and sw and l[3] == c.offset:
                score = 2.0
            else:
                o = np.array(json.loads(l[4]), float)
                if _corr(json.loads(l[6]), c.axe_x) < seuil or (c.ny > 1 and _corr(json.loads(l[7]), c.axe_y) < seuil):
                    continue
                cr = _corr(o, v)
                rel = v.mean() / o.mean() if o.mean() else 0
                if cr < seuil or not 0.85 < rel < 1.15:
                    continue
                score = cr - abs(1 - rel)
            k = (l[1], l[3])
            if k not in meilleurs or score > meilleurs[k][0]:
                meilleurs[k] = (score, c, l)
    par_carte = {}
    for score, c, l in meilleurs.values():
        par_carte.setdefault(c.offset, (c, []))[1].append(l)
    props = []
    for c, ls in par_carte.values():
        if len(ls) < min_sources:
            continue
        ratios = np.median(np.array([json.loads(l[5]) for l in ls]), axis=0)
        ch = np.abs(ratios - 1) > 1e-4
        props.append({"carte": c.nom, "offset": hex(c.offset), "sources": len(ls),
                      "meme_logiciel": sum(1 for l in ls if l[2] == sw),
                      "gain_median_%": round(float((ratios[ch].mean() - 1) * 100), 1) if ch.any() else 0.0,
                      "_carte": c, "_ratio": ratios})
    return sorted(props, key=lambda p: (-p["sources"], p["offset"]))


def _corr(u, v):
    u, v = np.asarray(u, float).ravel(), np.asarray(v, float).ravel()
    if u.shape != v.shape:
        return 0.0
    if u.std() == 0 or v.std() == 0:
        return 1.0 if np.allclose(u, v, rtol=0.02) else 0.0
    return float(np.corrcoef(u, v)[0, 1])


def _memoire_du_pc():
    """Téléphone qui a reçu (ou reçoit) la mémoire du PC : c'est le PC qui apprend, pour les deux."""
    from . import MOBILE
    if not MOBILE:
        return False
    from . import replique
    return bool(replique.fiche().get("accord"))


class Surveillant(threading.Thread):
    """Relance l'indexation périodiquement : la bibliothèque s'enrichit seule dès qu'on ajoute des fichiers."""
    def __init__(self, log):
        super().__init__(daemon=True)
        self.log, self.stop = log, threading.Event()

    def run(self):
        time.sleep(180)                         # laisse MapGab démarrer et ouvrir le fichier sans ralentissement
        while not self.stop.is_set():
            cfg = config()
            if cfg.get("auto", True) and not _memoire_du_pc():
                try:
                    indexer(cfg["dossiers"], self.log, self.stop)
                except Exception as e:  # noqa
                    self.log(f"Erreur d'indexation : {e}")
            self.stop.wait(60 * cfg.get("intervalle_min", 15))
