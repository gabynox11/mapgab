"""Scan unique de tous les disques + catalogue organisé de tout ce qui sert à la cartographie.

1. Scan (une seule fois) : tous les disques internes et externes branchés, dossiers système exclus. Trouve :
   - les fichiers calculateur (lectures, ori, modifiés) quelle que soit l'extension (reconnus à leur contenu) ;
   - les définitions : A2L, DAMOS, XDF TunerPro, map packs WinOLS .kp, listes de cartes CSV ;
   - les projets WinOLS .ols (ils contiennent un fichier et ses cartes : à ouvrir dans WinOLS) ;
   - les logs de diag (CSV avec régime) et les archives à décompresser (zip, rar, 7z au nom parlant).
   Les dossiers utiles sont ajoutés à la bibliothèque, qui les apprend une fois.
2. Catalogue : chaque fichier calculateur classé Marque › Modèle › Moteur › Calculateur › Logiciel, avec son
   rôle (origine / modifié), ses définitions et son dossier, consultable dans MapGab et exporté en CSV.
Ensuite, au quotidien, seul MapGab\\fichiers est surveillé (à chaque démarrage et toutes les 15 min).
Rien n'est déplacé, renommé ni modifié sur les disques : le catalogue est une vue."""
import csv
import json
import os
import re
import string
import sys
import threading
import time
from pathlib import Path

from . import biblio, vehicule as VH

RACINE = biblio.RACINE
ETAT_F = RACINE / "bibliotheque" / "scan_global.json"
CSV_F = RACINE / "bibliotheque" / "catalogue.csv"
EXCLUS = {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin", "recovery",
          "system volume information", "$windows.~bt", "$windows.~ws", "msocache", "perflogs", "appdata",
          "node_modules", ".git", "__pycache__", "intel", "amd", "nvidia", "drivers", "boot", "efi", "temp", "tmp"}
EXT_DEF = {".a2l", ".dam", ".damos", ".xdf", ".kp"}
EXT_BIN_SUSPECTES = {".ecu", ".dmp", ".eep", ".fls", ".mpc", ".bdm", ".frm", ".full", ".flash", ".read", ".bak",
                     ".mod1", ".mod2", ".st1", ".st2", ".stage1", ".stage2", ".tun", ".tuned", ".orig", ".original"}
ARCHIVES = {".zip", ".rar", ".7z"}
PARLANT = re.compile(r"ecu|damos|a2l|ori|dump|tun|stage|remap|map|edc|med|me7|sid|pcr|winols|kp|carto|flash|bosch|"
                     r"siemens|delphi|marelli|continental|denso", re.I)
SIGNATURES = re.compile(rb"0281\d{6}|1037\d{6}|EDC1[5-7]|MED?1[57]|ME7\.|MED9|SID\d{3}|PCR2|5WS4|5WK9|MJD\s?\d|"
                        rb"IAW\s?\d|DCM\d\.\d|SIMOS|MSD8|MSV7|DDE\d")
LOG_ENTETE = re.compile(r"r.{1,2}gime|rpm|drehzahl|engine speed|tr/min|n_mot", re.I)
ETAT = {"en_cours": False, "phase": "", "vus": 0, "trouves": {}, "fait": False}


def _etat_disque():
    try:
        return json.loads(ETAT_F.read_text(encoding="utf-8"))
    except Exception:  # noqa
        return {}


def deja_fait():
    return bool(_etat_disque().get("fait"))


def lecteurs():
    """Disques internes et amovibles branchés (pas les lecteurs réseau ni CD)."""
    if sys.platform != "win32":
        return ["/"]
    import ctypes
    k = ctypes.windll.kernel32
    out = []
    masque = k.GetLogicalDrives()
    for i, l in enumerate(string.ascii_uppercase):
        if masque >> i & 1:
            r = f"{l}:\\"
            if k.GetDriveTypeW(r) in (2, 3):          # amovible, fixe
                out.append(r)
    return out


def _puissance2(t):
    return 64 * 1024 <= t <= 8 * 1024 * 1024 and t & (t - 1) == 0


def classer(p: Path, taille: int):
    """Type de fichier utile, ou None."""
    s, n = p.suffix.lower(), p.name
    if s == ".vmx":                                   # machines virtuelles (VM WinOLS / ECM Titanium)
        return "vm_vmware"
    if s == ".vbox":
        return "vm_virtualbox"
    if s in EXT_DEF:
        return "definition"
    if s == ".ols":
        return "projet_winols"
    if s in ARCHIVES:
        return "archive" if PARLANT.search(str(p)) else None
    if s in (".csv", ".txt"):
        try:
            with open(p, "r", encoding="latin-1", errors="ignore") as f:
                tete = f.read(4000)
        except OSError:
            return None
        if "/begin CHARACTERISTIC" in tete or (biblio.DESC_TXT.search(n) and re.search(r"0x[0-9A-Fa-f]{5,8}", tete)):
            return "definition"
        if LOG_ENTETE.search(tete.split("\n", 2)[0] if "\n" in tete else tete) and tete.count("\n") > 20:
            return "log"
        return None
    if s in biblio.IGNORE:
        return None
    if s in biblio.EXT or s in EXT_BIN_SUSPECTES or _puissance2(taille) or re.fullmatch(r"\.\w{0,4}\d[\w-]*", s or "."):
        if not 32 * 1024 <= taille <= 16 * 1024 * 1024:
            return None
        try:
            with open(p, "rb") as f:
                d = f.read()
        except OSError:
            return None
        from . import formats
        if formats.type_fichier(d[:512]) != "brut" or SIGNATURES.search(d):
            return "calculateur"
    return None


def _marcher(racine, vus, trouve, stop):
    pile = [racine]
    while pile:
        if stop and stop.is_set():
            return
        d = pile.pop()
        try:
            it = list(os.scandir(d))
        except OSError:
            continue
        for e in it:
            try:
                if e.is_dir(follow_symlinks=False):
                    if e.name.lower() not in EXCLUS and not e.name.startswith("."):
                        pile.append(e.path)
                    continue
                if not e.is_file(follow_symlinks=False):
                    continue
                vus[0] += 1
                ETAT["vus"] = vus[0]
                typ = classer(Path(e.path), e.stat().st_size)
                if typ:
                    trouve.setdefault(typ, []).append(e.path)
                    ETAT["trouves"][typ] = len(trouve[typ])
            except OSError:
                continue


def _regrouper(chemins):
    """Dossiers à apprendre : le dossier de chaque fichier, sans doublon parent/enfant."""
    ds = sorted({str(Path(c).parent) for c in chemins}, key=len)
    out = []
    for d in ds:
        if not any(d == o or d.startswith(o.rstrip("\\/") + os.sep) for o in out):
            out.append(d)
    return out


def scanner(log=print, tache=None, stop=None):
    """Scan unique de tous les disques. Ajoute les dossiers utiles à la bibliothèque et lance l'apprentissage."""
    if ETAT["en_cours"]:
        return
    ETAT.update(en_cours=True, phase="scan des disques", vus=0, trouves={})
    try:
        disques = lecteurs()
        log(f"Scan unique de tous les disques : {', '.join(disques)} (dossiers système exclus)")
        vus, trouve = [0], {}
        for r in disques:
            if tache:
                tache.avance(plus=0, etape=f"Disque {r} — {vus[0]} fichiers vus")
            _marcher(r, vus, trouve, stop)
        try:                                           # WinOLS / ECM Titanium, sur le PC ou en VM
            from . import logiciels
            logiciels.detecter(trouve.get("vm_vmware", []), trouve.get("vm_virtualbox", []), log)
        except Exception as e:  # noqa
            log(f"Recherche des logiciels (WinOLS, ECM) impossible : {e}")
        mapgab = str(RACINE)
        utiles = [c for t in ("calculateur", "definition") for c in trouve.get(t, []) if not c.startswith(mapgab)]
        nouveaux = _regrouper(utiles)
        cfg = biblio.config()
        archives = list(dict.fromkeys(cfg.get("archives", []) + cfg.get("dossiers", []) + nouveaux))
        archives = [a for a in _regrouper_dossiers(archives) if not a.startswith(str(RACINE / "fichiers"))]
        cfg["archives"] = archives
        cfg["dossiers"] = [str(RACINE / "fichiers")]       # au quotidien : seulement MapGab\fichiers
        biblio.sauver_config(cfg)
        resume = {t: len(v) for t, v in trouve.items()}
        ETAT_F.parent.mkdir(parents=True, exist_ok=True)
        ETAT_F.write_text(json.dumps({"fait": True, "date": time.strftime("%Y-%m-%d %H:%M"), "fichiers_vus": vus[0],
                                      "trouves": resume, "archives": archives,
                                      "projets_winols": trouve.get("projet_winols", [])[:5000],
                                      "logs": trouve.get("log", [])[:5000],
                                      "archives_compressees": trouve.get("archive", [])[:5000]},
                                     ensure_ascii=False, indent=1), encoding="utf-8")
        log(f"Scan terminé : {vus[0]} fichiers vus — " + ", ".join(f"{v} {k}" for k, v in resume.items())
            + f" — {len(archives)} dossier(s) à apprendre")
        ETAT["phase"] = "apprentissage de la bibliothèque"
        biblio.indexer(archives + [str(RACINE / "fichiers")], log, stop)
        ETAT["phase"] = "classement du catalogue"
        construire(log, tache)
        ETAT["phase"] = "empreintes de contenu"
        from . import empreintes as EM
        EM.calculer(log, tache)
        ETAT["fait"] = True
    finally:
        ETAT["en_cours"] = False
        ETAT["phase"] = ""


def _regrouper_dossiers(ds):
    ds = sorted(dict.fromkeys(ds), key=len)
    out = []
    for d in ds:
        if not any(d == o or d.startswith(o.rstrip("\\/") + os.sep) for o in out):
            out.append(d)
    return out


# ---------------- catalogue ----------------
def _table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS catalogue(id INTEGER PRIMARY KEY, marque TEXT, modele TEXT, moteur TEXT,
                  puissance INT, calculateur TEXT, logiciel TEXT, materiel TEXT, role TEXT, nom TEXT, dossier TEXT)""")
    db.commit()


def _vehicule(data, chemin):
    """Marque / modèle / moteur sans Internet : texte du fichier, VIN, nom du fichier et des dossiers."""
    ind = {}
    for t in (str(Path(chemin).parent), Path(chemin).name):
        for k, v in VH.indices_texte(t).items():
            if v:
                ind[k] = v
    for v in VH.vins(data)[:1]:
        dv = VH.decoder_vin(v)
        for k in ("marque", "modele"):
            if dv.get(k):
                ind[k] = dv[k]
    for s in VH._chaines(data)[:5]:
        for k, v in VH.indices_texte(s).items():
            if v and k not in ind:
                ind[k] = v
    return ind


def construire(log=print, tache=None):
    """Classe chaque fichier calculateur de la bibliothèque. Ne relit que ceux pas encore classés."""
    db = biblio._db()
    _table(db)
    rows = db.execute("SELECT f.id, f.chemin, f.logiciel, f.ecu, f.est_ori FROM fichiers f LEFT JOIN catalogue c "
                      "ON c.id=f.id WHERE c.id IS NULL").fetchall()
    log(f"Catalogue : {len(rows)} fichier(s) à classer")
    for i, (fid, chemin, sw, ecu, est_ori) in enumerate(rows):
        biblio._pause(tache, db)
        if tache and i % 50 == 0:
            tache.avance(plus=0, etape=f"Catalogue {i}/{len(rows)}")
        try:
            data = biblio.lire_image(chemin)[0]
        except Exception:  # noqa
            data = b""
        ind = _vehicule(data, chemin) if data else VH.indices_texte(chemin)
        connu = VH._cache().get(sw or "") or {}          # véhicule déjà déduit pour ce logiciel (VIN, Internet, toi)
        for k in ("marque", "modele", "moteur", "puissance"):
            if connu.get(k) and (connu.get("manuel") or not ind.get(k)):
                ind[k] = connu[k]
        role_ori = est_ori or re.search(r"(?i)\b(ori|orig|original|stock|origine|lecture|read)\b",
                                        re.sub(r"[_\-.]", " ", Path(chemin).stem + " " + Path(chemin).parent.name))
        hw = re.search(rb"0281\d{6}", data or b"")
        db.execute("INSERT OR REPLACE INTO catalogue VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (fid, (ind.get("marque") or "?").upper(), (ind.get("modele") or "?").upper(),
                    ind.get("moteur") or "", ind.get("puissance"), ecu or "?", sw or "",
                    hw.group().decode() if hw else "",
                    "abîmé (ne pas utiliser)" if data and data.count(b"\xef\xbf\xbd") > 50 else
                    "origine" if role_ori else "modifié",
                    Path(chemin).name, str(Path(chemin).parent)))
        if i % 200 == 199:
            db.commit()
    db.commit()
    # même logiciel = même voiture : on complète les fichiers sans marque à partir des autres
    db.execute("""UPDATE catalogue SET marque=(SELECT c2.marque FROM catalogue c2 WHERE c2.logiciel=catalogue.logiciel
                  AND c2.marque<>'?' GROUP BY c2.marque ORDER BY COUNT(*) DESC LIMIT 1),
                  modele=(SELECT c2.modele FROM catalogue c2 WHERE c2.logiciel=catalogue.logiciel AND c2.modele<>'?'
                  GROUP BY c2.modele ORDER BY COUNT(*) DESC LIMIT 1)
                  WHERE marque='?' AND logiciel<>'' AND EXISTS(SELECT 1 FROM catalogue c3
                  WHERE c3.logiciel=catalogue.logiciel AND c3.marque<>'?')""")
    db.execute("UPDATE catalogue SET modele='?' WHERE modele IS NULL")
    db.commit()
    exporter_csv()
    log(f"Catalogue à jour : {db.execute('SELECT COUNT(*) FROM catalogue').fetchone()[0]} fichiers classés "
        f"({CSV_F.name} dans bibliotheque)")


def exporter_csv():
    db = biblio._db()
    _table(db)
    rows = db.execute("SELECT marque, modele, moteur, puissance, calculateur, logiciel, materiel, role, nom, dossier "
                      "FROM catalogue ORDER BY marque, modele, moteur, calculateur, logiciel, role DESC, nom").fetchall()
    with open(CSV_F, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Marque", "Modèle", "Moteur", "ch", "Calculateur", "Logiciel", "Matériel", "Rôle", "Fichier", "Dossier"])
        w.writerows(rows)


def chercher(q="", limite=300):
    """Recherche dans le catalogue (marque, modèle, moteur, calculateur, logiciel, nom) + arbre de synthèse."""
    db = biblio._db()
    _table(db)
    mots = [m for m in re.split(r"\s+", q.strip()) if m]
    where = " AND ".join(["(marque||' '||modele||' '||moteur||' '||calculateur||' '||logiciel||' '||materiel||' '||nom) "
                          "LIKE ?"] * len(mots)) or "1"
    params = [f"%{m}%" for m in mots]
    lignes = db.execute(f"SELECT marque, modele, moteur, puissance, calculateur, logiciel, materiel, role, nom, dossier "
                        f"FROM catalogue WHERE {where} ORDER BY marque, modele, moteur, calculateur, logiciel, role DESC "
                        f"LIMIT {int(limite)}", params).fetchall()
    arbre = db.execute(f"SELECT marque, modele, calculateur, COUNT(*), SUM(role='origine') FROM catalogue WHERE {where} "
                       f"GROUP BY marque, modele, calculateur ORDER BY COUNT(*) DESC LIMIT 200", params).fetchall()
    total = db.execute("SELECT COUNT(*) FROM catalogue").fetchone()[0]
    cols = ["marque", "modele", "moteur", "ch", "calculateur", "logiciel", "materiel", "role", "nom", "dossier"]
    return {"total": total, "lignes": [dict(zip(cols, l)) for l in lignes],
            "arbre": [{"marque": a, "modele": b, "calculateur": c, "fichiers": n, "origines": o or 0}
                      for a, b, c, n, o in arbre], "scan": _etat_disque() | {"en_cours": ETAT["en_cours"],
                                                                             "phase": ETAT["phase"], "vus": ETAT["vus"],
                                                                             "trouves_direct": ETAT["trouves"]}}


def au_demarrage(log, lancer):
    """Premier démarrage après la mise à jour : scan unique ; ensuite, le catalogue se complète tout seul."""
    def go():
        time.sleep(240)                      # laisse MapGab démarrer et l'IA se connecter
        if not deja_fait():
            lancer(lambda t: scanner(log, t))
        else:
            try:
                construire(log)              # nouveaux fichiers de MapGab\fichiers classés
            except Exception as e:  # noqa
                log(f"Catalogue : {e}")
    threading.Thread(target=go, daemon=True).start()
