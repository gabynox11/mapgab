"""Toute la mémoire de MapGab PC sur le téléphone associé : la bibliothèque (paires, modifications apprises, cartes
reconnaissables…) et la base universelle. Le PC est la référence, le téléphone en a une copie exacte.

Les tables voyagent par blocs de lignes compressés. Chaque bloc a une empreinte : une coupure ne fait rien perdre, et ensuite
seuls les blocs qui ont changé repartent. L'échange passe par la liaison chiffrée du téléphone associé, jamais par Internet.
Rien n'est reçu sans l'accord donné sur le téléphone, et cette mémoire peut y être effacée pour rendre la place."""
import base64
import hashlib
import json
import marshal
import re
import shutil
import sqlite3
import sys
import threading
import time
import zlib
from pathlib import Path

from . import biblio, formats, pc_fichiers

RACINE = Path(__file__).resolve().parent.parent
BIB = RACINE / "bibliotheque"
DONNEES = BIB / "savoir" if pc_fichiers.appli() else RACINE / "savoir" / "donnees"       # même endroit que savoir/mapgab_base.py
UNIVERSELLE = DONNEES / "mapgab_savoir.db"
FICHE = BIB / "memoire_pc.json"                    # téléphone : accord, et mémoire reçue
RESERVE = 400_000_000                              # place toujours laissée libre sur le téléphone
TAILLE_BLOC = 200_000_000

# base, table, lignes par bloc, colonnes qui sont des chemins de fichiers du PC
TABLES = {
    "bib.fichiers": (5000, ("chemin",)), "bib.paires": (10000, ()), "bib.apprises": (1000, ()), "bib.etiquettes": (2500, ()),
    "bib.descripteurs": (2000, ("chemin", "cible")), "bib.empreintes": (2000, ()), "bib.identifications": (10000, ()),
    "bib.winols_vu": (10000, ()), "bib.savoir_faits": (10000, ()), "bib.savoir_etat": (5000, ()), "bib.catalogue": (5000, ("dossier",)),
    "uni.calibrations": (1000, ()), "uni.cartes": (20000, ()),
}
# petits fichiers de référence, à côté des bases
DOCS = {n: DONNEES / n for n in ("base_calculateurs_vagedcsuite.json", "me7_motifs.json", "regles_maps_vagedcsuite.json")}
DOCS["style_pro.json"] = BIB / "style_pro.json"
DOCS["profils_pc.json"] = BIB / "profils_pc.json"          # profils intégrés propres à ce PC : jamais publiés, donc absents du code du téléphone
DEMARRE = int(time.time())                         # repère de ce démarrage de MapGab
_verrou = threading.RLock()
pc_fichiers.demenager()


def _lire(f, defaut):
    try:
        return json.loads(Path(f).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaut


def _ecrire(f, d):
    f = Path(f)
    f.parent.mkdir(parents=True, exist_ok=True)
    t = f.with_suffix(f.suffix + ".tmp")
    t.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    t.replace(f)


def _connexion(base):
    if base == "bib":
        return biblio._db()
    c = sqlite3.connect(UNIVERSELLE, timeout=60, check_same_thread=False)
    c.execute("PRAGMA cache_size=-32000")
    return c


def _colonnes(db, table):
    return [r[1] for r in db.execute(f'PRAGMA table_info("{table}")')]


# =============================================================================================================
# PC : faire la liste des blocs, donner un bloc
# =============================================================================================================
def _lignes(db, t, n):
    """(colonnes, lignes) du bloc n : le numéro de ligne d'abord ; chemins à la façon du téléphone."""
    table, (pas, chemins) = t.split(".")[1], TABLES[t]
    cols = _colonnes(db, table)
    rows = db.execute(f'SELECT rowid, {", ".join(chr(34) + c + chr(34) for c in cols)} FROM "{table}" WHERE rowid>=? AND rowid<? ORDER BY rowid',
                      (n * pas, (n + 1) * pas)).fetchall()
    ou = [i + 1 for i, c in enumerate(cols) if c in chemins]
    if ou:
        rows = [tuple(v.replace("\\", "/") if i in ou and isinstance(v, str) else v for i, v in enumerate(r)) for r in rows]
    return cols, rows


def _empreinte(cols, rows):
    return hashlib.sha256(marshal.dumps((cols, rows), 2)).hexdigest()[:20]


def inventaire(avant=None, souffler=0.01):
    """{table: {numéro de bloc: empreinte}} de ce PC. `avant` : inventaire précédent, pour ne pas relire la plus grosse table si
    aucune ligne n'y a été ajoutée ni retirée (elle ne fait que grandir)."""
    out, comptes = {}, {}
    for base in ("bib", "uni"):
        if base == "uni" and not UNIVERSELLE.exists():
            continue
        db = _connexion(base)
        try:
            presentes = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for t, (pas, _) in TABLES.items():
                b, table = t.split(".")
                if b != base or table not in presentes:
                    continue
                nb, bas, haut = db.execute(f'SELECT COUNT(*), MIN(rowid), MAX(rowid) FROM "{table}"').fetchone()
                comptes[t] = [nb, haut or 0]
                if t == "uni.cartes" and avant and avant.get("comptes", {}).get(t) == comptes[t] and avant["blocs"].get(t):
                    out[t] = avant["blocs"][t]
                    continue
                out[t] = {}
                for n in range((bas or 0) // pas, (haut or 0) // pas + 1) if nb else ():
                    cols, rows = _lignes(db, t, n)
                    if rows:
                        out[t][str(n)] = _empreinte(cols, rows)
                    time.sleep(souffler)                        # ce travail ne doit pas se sentir sur le PC
        finally:
            db.close()
    fics, absents = fichiers_utiles()
    from . import profils
    if profils.PROFILS_INTEGRES and _lire(DOCS["profils_pc.json"], None) != json.loads(json.dumps(profils.PROFILS_INTEGRES)):
        _ecrire(DOCS["profils_pc.json"], profils.PROFILS_INTEGRES)
    docs = {n: hashlib.sha256(f.read_bytes()).hexdigest()[:20] for n, f in DOCS.items() if f.exists()}
    return {"blocs": out, "docs": docs, "comptes": comptes, "fics": fics, "absents": absents}


_origines = {}


def fichiers_utiles():
    """({clé: [chemin, version]}, clés absentes pour l'instant) : ce que MapGab relit sur les disques du PC pour nommer les cartes.
    Les définitions apprises et leur fichier de référence, et la carto d'origine de chaque carto de MapGab."""
    from . import niveau_stage
    db = biblio._db()
    try:
        chemins = {c for l in db.execute("SELECT chemin, cible FROM descripteurs WHERE nb>0 AND cible<>''") for c in l if c}
    finally:
        db.close()
    for f in (RACINE / "fichiers").glob("*/*"):
        try:
            st = f.stat()
            k = (str(f), st.st_size, int(st.st_mtime))
            if k not in _origines and 32768 <= st.st_size <= 24_000_000 and f.suffix.lower() not in (".json", ".csv", ".txt"):
                _origines[k] = niveau_stage.origine(formats.lire(f)[0])[1]
            if _origines.get(k):
                chemins.add(_origines[k])
        except Exception:  # noqa — un fichier illisible n'empêche pas les autres
            _origines[k] = None
    fics, absents = {}, []
    for c in sorted(chemins):
        p = Path(c)
        if RACINE / "fichiers" in p.parents:                    # déjà échangé avec les cartos
            continue
        try:
            st = p.stat()
            if st.st_size <= pc_fichiers.MAXI:
                fics[pc_fichiers.cle(c)] = [c, f"{st.st_size}-{int(st.st_mtime)}"]
        except OSError:                                         # disque débranché : le téléphone garde ce qu'il a déjà
            absents.append(pc_fichiers.cle(c))
    return fics, absents


def bloc(t, n):
    """(empreinte, contenu compressé) d'un bloc, tel qu'il est maintenant."""
    db = _connexion(t.split(".")[0])
    try:
        cols, rows = _lignes(db, t, int(n))
    finally:
        db.close()
    d = {"cols": cols, "rows": [[{"b": base64.b64encode(v).decode()} if isinstance(v, bytes) else v for v in r] for r in rows]}
    return _empreinte(cols, rows), zlib.compress(json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode(), 6)


def poids():
    """Octets occupés sur ce PC par ce qui serait copié."""
    n = sum(f.stat().st_size for f in (biblio.BASE, UNIVERSELLE, *DOCS.values()) if f.exists())
    db = biblio._db()
    try:
        for c in {c for l in db.execute("SELECT chemin, cible FROM descripteurs WHERE nb>0 AND cible<>''") for c in l if c}:
            try:
                n += Path(c).stat().st_size // 4                # gardés compressés sur le téléphone
            except OSError:
                pass
    finally:
        db.close()
    return n


PC = {"inv": None, "signe": None, "etat": "", "fait": 0, "total": 0, "octets": 0}


def _signe():
    disques = sorted({Path(c).anchor for c, _ in ((PC["inv"] or {}).get("fics") or {}).values()} | set("CDEFGHIJ") if sys.platform == "win32" else [])
    return [Path(d if len(d) > 1 else d + ":\\").exists() for d in disques] + [(f.stat().st_size, int(f.stat().st_mtime)) for f in (biblio.BASE, Path(str(biblio.BASE) + "-wal"), UNIVERSELLE) if f.exists()]


def _inventaire_pc():
    """Fait à la première demande, puis refait seulement si une base a bougé depuis."""
    if PC["inv"] is None or PC["signe"] != _signe():
        PC["etat"] = "preparation"
        s = _signe()
        PC.update(inv=inventaire(PC["inv"]), signe=s)
    return PC["inv"]


def envoyer(tel, dire=print, occupe=lambda: False):
    """Un passage : propose, puis envoie ce qui manque au téléphone. Rend True quand il a tout."""
    e = tel.demander("GET", "/memoire_pc")
    if e.get("accord") is None:
        tel.demander("POST", "/memoire_pc/proposer", {"octets": poids()})
        return False
    if not e["accord"]:
        return False
    inv = _inventaire_pc()
    cible = {f"{t}/{n}": h for t, l in inv["blocs"].items() for n, h in l.items()}
    cible.update({f"doc.{n}/0": h for n, h in inv["docs"].items()})
    cible.update({f"fic.{k}/0": v for k, (_, v) in inv["fics"].items()})
    la = e["blocs"]
    cible.update({k: la[k] for k in (f"fic.{x}/0" for x in inv["absents"]) if k in la})
    manque = [k for k, h in cible.items() if la.get(k) != h]
    trop = [k for k in la if k not in cible]
    if e.get("complet") and len(trop) > max(20, len(la) * 0.2):       # une base qui fond d'un coup est un accident, pas une nouveauté
        dire("Le PC connaît soudain beaucoup moins de cartes que le téléphone : rien n'est effacé sur le téléphone. "
             "Vérifie la bibliothèque du PC", "danger")
        return True
    if not manque and not trop and e.get("complet"):
        PC.update(etat="", fait=0, total=0)
        return True
    premier = not e.get("complet")
    PC.update(etat="envoi", fait=0, total=len(manque), octets=0)
    if premier and manque:
        dire(f"Envoi de la bibliothèque au téléphone : {len(manque)} blocs, tu peux continuer à travailler", "ok")
    tel.demander("POST", "/memoire_pc/debut", {"total": len(cible), "reste": len(manque), "octets": poids() if premier else 0})
    for k in manque:
        while occupe():                                         # log en cours ou logiciel piloté : la place est laissée
            time.sleep(2)
        t, n = k.rsplit("/", 1)
        if t.startswith("fic."):
            try:
                b, h = pc_fichiers.emballer(inv["fics"][t[4:]][0]), cible[k]
            except OSError:                                     # disque débranché en cours de route : au prochain passage
                PC["signe"] = None
                cible.pop(k)
                continue
        elif t.startswith("doc."):
            b = DOCS[t[4:]].read_bytes()
            h, b = hashlib.sha256(b).hexdigest()[:20], zlib.compress(b, 6)
        else:
            h, b = bloc(t, n)
        tel.demander("PUT", f"/memoire_pc/bloc?t={t}&n={n}&h={h}", b)
        PC["fait"] += 1
        PC["octets"] += len(b)
    r = tel.demander("POST", "/memoire_pc/fin", {"cles": sorted(cible)})
    PC.update(etat="")
    if manque or trop:
        dire(f"Bibliothèque du téléphone à jour : {r['fichiers']} fichiers, {r['reconnaissables']} cartes reconnaissables, "
             f"{r['universelle']} cartes de la base universelle ({PC['octets'] / 1e6:.0f} Mo envoyés)", "ok")
    return True


# =============================================================================================================
# Téléphone : accord, réception, effacement
# =============================================================================================================
TEL = {"fait": 0, "total": 0, "etat": "", "vu": 0.0, "erreur": "", "plus_tard": False}


def fiche():
    return _lire(FICHE, {})


def installee():
    """Vrai si ce téléphone a la mémoire d'un PC : il n'apprend plus rien de son côté, le PC le fait pour les deux."""
    return bool(fiche().get("complet"))


def _suivi(db):
    db.execute("CREATE TABLE IF NOT EXISTS replique(cle TEXT PRIMARY KEY, h TEXT)")


def blocs_recus():
    out = {k: h for k, h in fiche().get("docs", {}).items()          # noté reçu et toujours là
           if ((pc_fichiers.DOSSIER / f"{k[4:].rsplit('/', 1)[0]}.z") if k.startswith("fic.") else DOCS.get(k[4:].rsplit("/", 1)[0], RACINE / "absent")).exists()}
    for base in ("bib", "uni"):
        if base == "uni" and not UNIVERSELLE.exists():
            continue
        db = _connexion(base)
        try:
            _suivi(db)
            out.update(db.execute("SELECT cle, h FROM replique").fetchall())
        finally:
            db.close()
    return out


def etat_tel():
    f = fiche()
    return {"accord": f.get("accord"), "complet": bool(f.get("complet")), "blocs": blocs_recus() if f.get("accord") else {}}


def ecran():
    """Pour l'écran du téléphone."""
    f = fiche()
    if not f:
        return None
    en_cours = TEL["etat"] == "reception" and time.time() - TEL["vu"] < 60
    return {"accord": f.get("accord"), "octets": f.get("octets", 0), "complet": bool(f.get("complet")), "date": f.get("date", ""),
            "fichiers": f.get("fichiers", 0), "en_cours": en_cours, "fait": TEL["fait"], "total": TEL["total"], "erreur": TEL["erreur"],
            "libre": shutil.disk_usage(RACINE).free, "manque_place": bool(f.get("octets")) and not f.get("complet") and not _assez(f["octets"]),
            "plus_tard": TEL["plus_tard"]}


def _occupe():
    return sum(f.stat().st_size for f in (biblio.BASE, UNIVERSELLE) if f.exists())


def _assez(octets):
    return shutil.disk_usage(RACINE).free + _occupe() > octets + RESERVE


def proposer(octets):
    with _verrou:
        f = fiche()
        if f.get("accord") is None and f.get("octets") != int(octets):
            _ecrire(FICHE, {**f, "accord": None, "octets": int(octets)})


def decider(oui):
    with _verrou:
        f = fiche()
        if oui and f.get("octets") and not _assez(f["octets"]):
            raise ValueError(f"Pas assez de place sur le téléphone : il faut environ {(f['octets'] + RESERVE) / 1e9:.1f} Go libres")
        _ecrire(FICHE, {**f, "accord": bool(oui)})
        TEL.update(plus_tard=False, erreur="")


def _schema_universel():
    """La base universelle du téléphone, prête à recevoir."""
    if str(RACINE / "savoir") not in sys.path:
        sys.path.insert(0, str(RACINE / "savoir"))
    import mapgab_base as MB
    DONNEES.mkdir(parents=True, exist_ok=True)
    c = MB.connexion(UNIVERSELLE)
    c.execute("PRAGMA journal_mode=WAL")
    c.commit()
    c.close()


def _tables_annexes(db):
    from . import catalogue, empreintes, savoir
    savoir._db().close()
    empreintes._table(db)
    catalogue._table(db)
    biblio._table_ident(db)
    db.execute("CREATE TABLE IF NOT EXISTS winols_vu(logiciel TEXT, ecu TEXT, adresse INT, type TEXT, etat TEXT, "
               "carte INT, PRIMARY KEY(logiciel, adresse))")
    db.commit()


def debut(total, reste, octets):
    """Avant le premier bloc : ce que ce téléphone avait appris seul laisse la place (ses fichiers sont aussi sur le PC)."""
    f = fiche()
    if not f.get("accord"):
        raise ValueError("pas d'accord sur le téléphone")
    if octets and not _assez(octets):
        TEL["erreur"] = "Pas assez de place sur le téléphone"
        raise ValueError(TEL["erreur"])
    with _verrou:
        _schema_universel()
        for base in ("bib", "uni"):
            db = _connexion(base)
            try:
                if base == "bib":
                    _tables_annexes(db)
                _suivi(db)
                if not f.get("commence"):
                    for t in TABLES:
                        if t.startswith(base + "."):
                            db.execute(f'DELETE FROM "{t.split(".")[1]}"')
                    if base == "bib":
                        db.execute("DELETE FROM comparaisons")
                    db.execute("DELETE FROM replique")
                db.commit()
            finally:
                db.close()
        if not f.get("commence"):
            _ecrire(FICHE, {**f, "commence": True, "docs": {}})
    TEL.update(etat="reception", total=int(total), fait=int(total) - int(reste), vu=time.time(), erreur="")


_cx = threading.local()


def _garde(base):
    """Une connexion par fil et par base pendant la réception (rouverte si la base a été effacée entre-temps)."""
    d = getattr(_cx, "d", None)
    if d is None:
        d = _cx.d = {}
    if base not in d:
        d[base] = _connexion(base)
    return d[base]


def recevoir(t, n, h, corps):
    if not fiche().get("commence"):
        raise ValueError("réception pas commencée")
    if t.startswith("fic."):
        pc_fichiers.ranger(t[4:], corps)
        with _verrou:
            f = fiche()
            _ecrire(FICHE, {**f, "docs": {**f.get("docs", {}), f"{t}/0": h}})
        TEL.update(fait=min(TEL["total"], TEL["fait"] + 1), vu=time.time(), etat="reception")
        return
    z = zlib.decompressobj()
    b = z.decompress(corps, 400_000_000)
    if z.unconsumed_tail:
        raise ValueError("bloc trop gros")
    if t.startswith("doc."):
        nom = t[4:]
        if nom not in DOCS or hashlib.sha256(b).hexdigest()[:20] != h:
            raise ValueError("fichier refusé")
        json.loads(b)
        DOCS[nom].parent.mkdir(parents=True, exist_ok=True)
        x = DOCS[nom].with_suffix(".tmp")
        x.write_bytes(b)
        x.replace(DOCS[nom])
        with _verrou:
            f = fiche()
            _ecrire(FICHE, {**f, "docs": {**f.get("docs", {}), f"{t}/0": h}})
    else:
        if t not in TABLES:
            raise ValueError("table inconnue")
        base, table = t.split(".")
        d, pas, n = json.loads(b), TABLES[t][0], int(n)
        with _verrou:
            db = _garde(base)
            ici = _colonnes(db, table)
            cols = d["cols"]
            if not all(re.fullmatch(r"\w+", c) for c in cols):
                raise ValueError("colonne refusée")
            garde = [i for i, c in enumerate(cols) if c in ici]          # colonne inconnue de cette version : laissée de côté
            rows = []
            for r in d["rows"]:
                if not n * pas <= r[0] < (n + 1) * pas:
                    raise ValueError("ligne hors du bloc")
                v = [base64.b64decode(x["b"]) if isinstance(x, dict) else x for x in r]
                rows.append([v[0]] + [v[i + 1] for i in garde])
            # une colonne « id » est le numéro de ligne lui-même : elle est déjà dans la liste des colonnes
            noms = ["rowid"] + [f'"{cols[i]}"' for i in garde]
            try:
                db.execute("BEGIN IMMEDIATE")
                db.execute(f'DELETE FROM "{table}" WHERE rowid>=? AND rowid<?', (n * pas, (n + 1) * pas))
                db.executemany(f'INSERT OR REPLACE INTO "{table}"({", ".join(noms)}) VALUES({",".join("?" * len(noms))})', rows)
                db.execute("INSERT OR REPLACE INTO replique VALUES(?,?)", (f"{t}/{n}", h))
                db.commit()
            except Exception:
                db.rollback()
                raise
    TEL.update(fait=min(TEL["total"], TEL["fait"] + 1), vu=time.time(), etat="reception")


def fin(cles):
    """Tout est arrivé : ce que le PC n'a plus est retiré, et MapGab mobile s'en sert tout de suite."""
    cles = set(cles)
    manque = cles - set(blocs_recus())
    if manque:
        raise ValueError(f"{len(manque)} bloc(s) manquant(s)")
    with _verrou:
        for base in ("bib", "uni"):
            db = _connexion(base)
            try:
                for (k,) in db.execute("SELECT cle FROM replique").fetchall():
                    if k not in cles:
                        t, n = k.rsplit("/", 1)
                        if t in TABLES:
                            pas = TABLES[t][0]
                            db.execute(f'DELETE FROM "{t.split(".")[1]}" WHERE rowid>=? AND rowid<?', (int(n) * pas, (int(n) + 1) * pas))
                        db.execute("DELETE FROM replique WHERE cle=?", (k,))
                db.commit()
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                if base == "bib":
                    biblio._maj_etat(db)
                else:
                    uni = db.execute("SELECT COUNT(*) FROM cartes").fetchone()[0]
            finally:
                db.close()
        biblio.etat["dernier"] = time.strftime("%d/%m %H:%M")
        f = fiche()
        docs = f.get("docs", {})
        for k in [k for k in docs if k not in cles]:
            if k.startswith("fic."):
                pc_fichiers.oter(k[4:].rsplit("/", 1)[0])
            docs.pop(k)
        _ecrire(FICHE, {**f, "docs": docs, "definitions": sum(k.startswith("fic.") for k in docs), "complet": True, "date": biblio.etat["dernier"], "fichiers": biblio.etat["fichiers"], "universelle": uni})
    _relire()
    TEL.update(etat="", fait=0, total=0)
    return {"fichiers": biblio.etat["fichiers"], "reconnaissables": biblio.etat["reconnaissables"], "universelle": uni}


def _relire():
    """Les modules qui gardaient l'ancienne mémoire en tête la relisent."""
    from . import universel
    m = universel._M.get("MS")
    if m is not None:
        m._cache.clear()
    universel._M.clear()
    _profils()


def _profils():
    from . import profils
    d = _lire(DOCS["profils_pc.json"], {})
    if isinstance(d, dict):
        profils.PROFILS_INTEGRES.update({k: v for k, v in d.items() if isinstance(v, dict) and "cartes" in v})


def au_demarrage():
    """Téléphone avec la mémoire du PC : les compteurs sont ceux de cette mémoire."""
    _profils()
    db = biblio._db()
    try:
        biblio._maj_etat(db)
    finally:
        db.close()
    biblio.etat["dernier"] = fiche().get("date")


def effacer():
    """Rend la place. Le téléphone garde ses fichiers et réapprend seul, comme avant."""
    with _verrou:
        for base in ("bib", "uni"):
            if base == "uni" and not UNIVERSELLE.exists():
                continue
            db = _connexion(base)
            try:
                _suivi(db)
                for t in TABLES:
                    if t.startswith(base + ".") and _colonnes(db, t.split(".")[1]):
                        db.execute(f'DELETE FROM "{t.split(".")[1]}"')
                db.execute("DELETE FROM replique")
                db.commit()
                db.execute("VACUUM")
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                if base == "bib":
                    biblio._maj_etat(db)
            finally:
                db.close()
        shutil.rmtree(pc_fichiers.DOSSIER, ignore_errors=True)
        DOCS["profils_pc.json"].unlink(missing_ok=True)
        f = fiche()
        _ecrire(FICHE, {"accord": False, "octets": f.get("octets", 0)})
    TEL.update(etat="", fait=0, total=0)
    _relire()
