"""Connaissances de MapGab : apprentissage traçable des cartes, indépendant de WinOLS et d'ECM Titanium.

Module complémentaire, désactivable (bibliotheque/config.json : "savoir": false). Il ne remplace rien :
la reconnaissance, la bibliothèque et les automatismes WinOLS / ECM restent tels quels. Il ajoute :

  - un historique : chaque information sur une carte est gardée avec sa source, sa lignée et sa date, jamais écrasée ;
  - des niveaux de confiance calculés à partir des preuves (jamais déclarés) :
        inconnue    structure détectée, aucune source ne la nomme
        hypothese   rôle supposé d'après la forme seule
        deduite     reconnue par ressemblance avec une carte d'un autre logiciel (exemple de la bibliothèque)
        extraite    donnée par une seule source (WinOLS, ECM, définition…)
        recoupee    au moins deux sources INDÉPENDANTES d'accord (même adresse, même rôle)
        verifiee    recoupée + contrôles techniques réussis (axes, plages de valeurs)
        confirmee   validée par un log réel (ou une définition officielle + contrôles)
    Deux sources qui donnent les mêmes noms Bosch (même DAMOS d'origine probable) ne comptent que pour une ;
  - un registre des structures inconnues (jamais nommées au hasard) ;
  - un banc de test : fichiers d'apprentissage et de test séparés, taux mesurés (bonnes et fausses identifications).
Aucune écriture dans un calculateur, aucune modification de fichier : uniquement des tables ajoutées dans index.db."""
import datetime
import hashlib
import json
import re
import zlib

import numpy as np

from . import biblio
from . import reconnaissance as RC

NIVEAUX = ["inconnue", "hypothese", "deduite", "extraite", "recoupee", "verifiee", "confirmee"]
LIBELLES = {"inconnue": "structure inconnue", "hypothese": "hypothèse", "deduite": "déduite (ressemblance)",
            "extraite": "extraite (1 source)", "recoupee": "recoupée (sources indépendantes)",
            "verifiee": "vérifiée (recoupée + contrôles)", "confirmee": "confirmée (log réel)"}
# sources automatiques (outils) et « vérités » (fichiers de description, profil saisi, logs)
OUTILS = {"winols_demo", "winols", "ecm", "transfert", "bibliotheque", "mapgab"}
LIGNEES = {"winols_demo": "evc_recherche", "winols": "projet_winols", "ecm": "driver_ecm", "log": "log_reel",
           "profil": "profil", "mapgab": "structure_binaire", "bibliotheque": "exemple_bibliotheque"}


def actif():
    try:
        return biblio.config().get("savoir", True) is not False
    except Exception:  # noqa
        return True


def _db():
    db = biblio._db()
    db.executescript("""
    CREATE TABLE IF NOT EXISTS savoir_faits(id INTEGER PRIMARY KEY, logiciel TEXT, ecu TEXT, famille TEXT, offset INT,
        nx INT, ny INT, endian TEXT, source TEXT, lignee TEXT, nom TEXT, role TEXT, preuve TEXT, quand TEXT);
    CREATE INDEX IF NOT EXISTS i_sf ON savoir_faits(logiciel, offset);
    CREATE TABLE IF NOT EXISTS savoir_etat(logiciel TEXT, offset INT, ecu TEXT, famille TEXT, nx INT, ny INT,
        signature TEXT, nom TEXT, role TEXT, niveau TEXT, sources TEXT, independantes INT, controles TEXT,
        preuve TEXT, quand TEXT, PRIMARY KEY(logiciel, offset));
    CREATE INDEX IF NOT EXISTS i_se_sig ON savoir_etat(signature);
    CREATE TABLE IF NOT EXISTS savoir_tests(id INTEGER PRIMARY KEY, quand TEXT, resultat TEXT);
    """)
    return db


def _maintenant():
    return datetime.datetime.now().isoformat(timespec="seconds")


def signature(c, data):
    """Empreinte indépendante de l'adresse : dimensions, ordre des octets, forme des axes, allure des valeurs."""
    try:
        v = c.lire(data).astype(float)
        forme = [round(float(v.mean()) / 500), round(float(v.std()) / 200), int(np.sign(np.diff(v, axis=1).mean()) if v.shape[1] > 1 else 0)]
    except Exception:  # noqa
        forme = []
    base = json.dumps([c.nx, c.ny, c.endian, list(c.axe_x), list(c.axe_y), forme])
    return hashlib.sha1(base.encode()).hexdigest()[:16]


def _nom_norm(n):
    return re.sub(r"[^a-z0-9]", "", (n or "").lower())


def _lignees(sources):
    """{source: nom} -> groupes de sources indépendantes. Des noms identiques au caractère près (identifiants Bosch)
    chez deux outils signent une même définition d'origine : ils ne forment qu'une lignée."""
    groupes = []
    for src, nom in sources.items():
        n = _nom_norm(nom)
        g = next((g for g in groupes if n and len(n) > 5 and n in g["noms"]), None)
        if g:
            g["sources"].append(src); g["noms"].add(n)
        else:
            groupes.append({"sources": [src], "noms": {n} if n else set()})
    return groupes


# ---------- contrôles techniques (jamais une preuve à eux seuls) ----------
def controles(c, data, role):
    """Vérifie que la carte est techniquement compatible avec le rôle annoncé. Renvoie {nom: bool}."""
    from . import profils as P
    out = {}
    try:
        ax = np.array(c.axe_x, float)
        v = c.lire(data).astype(float)
    except Exception:  # noqa
        return {"lecture": False}
    out["axes_croissants"] = bool(len(ax) >= 2 and np.all(np.diff(ax) > 0))
    regime = bool(len(ax) and 2500 <= ax.max() <= 7500 and ax.min() >= 0)
    E = P.ECHELLES
    if role in ("demande_conducteur", "limiteur_couple", "limiteur_fumee", "consigne_turbo", "turbo_max", "consigne_rail",
                "couple_vers_quantite", "duree_injection"):
        out["axe_regime"] = regime or bool(len(c.axe_y) and 2500 <= max(c.axe_y) <= 7500)
    if role in ("consigne_turbo", "turbo_max"):
        m = v.max() * E.get("turbo", 1)
        out["plage_turbo"] = bool(900 <= m <= 4000)
    if role == "consigne_rail":
        m = v.max() * E.get("rail", 1)
        out["plage_rail"] = bool(150 <= m <= 3000)
    if role == "limiteur_fumee":
        out["plage_lambda"] = bool(0.8 <= v.mean() * E.get("lambda", 1) <= 4.0) if "lambda" in E else True
    return out


# ---------- enregistrement ----------
def noter(db, sw, ecu, fam, c, source, nom, role, preuve, quand):
    """Ajoute un fait à l'historique, seulement s'il diffère du dernier fait de cette source pour cette carte."""
    der = db.execute("SELECT nom, role FROM savoir_faits WHERE logiciel=? AND offset=? AND source=? ORDER BY id DESC LIMIT 1",
                     (sw, c.offset, source)).fetchone()
    if der and der[0] == (nom or "") and der[1] == (role or ""):
        return False
    db.execute("INSERT INTO savoir_faits(logiciel,ecu,famille,offset,nx,ny,endian,source,lignee,nom,role,preuve,quand) "
               "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (sw, ecu, fam, c.offset, c.nx, c.ny, c.endian, source, LIGNEES.get(source, "definition:" + source),
                nom or "", role or "", preuve or "", quand))
    return True


def consolider(data, cartes, reco, listes, log=None):
    """Après le croisement : enregistre ce que chaque source a dit et recalcule le niveau de chaque carte.
    listes = {"winols_demo": [...], "winols": [...], "ecm": [...]} (listes brutes des outils)."""
    if not actif():
        return None
    from . import winols
    db = _db()
    sw, ecu = biblio.numero_logiciel(data) or "", biblio.ecu_de(data)
    fam = RC.famille_courte(RC.famille(ecu))
    quand = _maintenant()
    par_off = {c.offset: c for c in cartes if hasattr(c, "data_offset")}
    vues = {off: {} for off in par_off}               # offset carte -> {source: nom}
    for src, liste in (listes or {}).items():
        if not liste:
            continue
        comp = winols.comparer(cartes, liste, data, reco)
        noms = {d["adresse"]: d.get("nom", "") for d in liste}
        for l in comp.get("lignes", []):
            if l.get("carte") in vues and l["etat"] in ("commune", "désaccord"):
                nom = noms.get(l["adresse"], "") or ""
                if re.match(r"^(Carte|Map|Kennfeld)\b|\"Bosch", nom, re.I) or not nom.strip():
                    nom = ""                          # nom générique de WinOLS : seulement l'emplacement
                vues[l["carte"]][src] = nom
    stats = {n: 0 for n in NIVEAUX}
    for off, c in par_off.items():
        if c.ny == 1 and c.nx < 6:
            continue
        r = reco.get(off) or {}
        sources = dict(vues[off])
        # ce que dit MapGab (définition chargée, profil, log, ou ressemblance avec la bibliothèque)
        src_mg = r.get("source") or ""
        if r.get("nom") or r.get("role"):
            cle = "log" if src_mg.startswith("log") else ("profil" if src_mg == "profil" else
                  ("bibliotheque" if src_mg in OUTILS or r.get("exemple") else src_mg or "bibliotheque"))
            sources.setdefault(cle, r.get("nom") or r.get("role"))
        if db.execute("SELECT 1 FROM savoir_faits WHERE logiciel=? AND offset=? AND source='log' LIMIT 1",
                      (sw, off)).fetchone() and "log" not in sources:
            sources["log"] = (db.execute("SELECT nom FROM savoir_faits WHERE logiciel=? AND offset=? AND source='log' "
                                         "ORDER BY id DESC LIMIT 1", (sw, off)).fetchone() or [""])[0]
        role = r.get("role") or next((RC.role_depuis_nom(n) for n in sources.values() if RC.role_depuis_nom(n or "")), "")
        nom = r.get("nom") or next((n for s, n in sources.items() if n and s in ("ecm", "winols")), "") or \
            next((n for n in sources.values() if n), "")
        for s, n in sources.items():
            noter(db, sw, ecu, fam, c, s, n, RC.role_depuis_nom(n or "") or (role if s == "bibliotheque" else ""),
                  f"confiance MapGab {r.get('confiance')}" if s == "bibliotheque" else "", quand)
        # niveau à partir des preuves
        nommees = {s: n for s, n in sources.items() if n and s != "winols_demo"}
        externes = {s: n for s, n in nommees.items() if s not in ("bibliotheque",)}
        groupes = _lignees(externes)
        # accord sur le rôle entre lignées indépendantes
        roles_groupes = [{RC.role_depuis_nom(sources[s] or "") for s in g["sources"]} - {""} for g in groupes]
        accord = sum(1 for rg in roles_groupes if role and role in rg) if role else 0
        independantes = len(groupes) + (1 if "winols_demo" in sources else 0)
        ctl = controles(c, data, role) if role else {}
        ctl_ok = bool(ctl) and all(ctl.values())
        if "log" in sources and role:
            niveau = "confirmee"
        elif role and accord >= 2 and ctl_ok:
            niveau = "verifiee"
        elif (role and accord >= 2) or (nom and len(groupes) >= 2 and not role):
            niveau = "recoupee"
        elif externes:
            niveau = "extraite"
        elif "bibliotheque" in nommees:
            niveau = "deduite"
        elif role:
            niveau = "hypothese"
        else:
            niveau = "inconnue"
        if niveau in ("recoupee", "verifiee") and any(
                rg and role not in rg for rg in roles_groupes):        # une lignée contredit : on redescend
            niveau = "extraite"
        stats[niveau] += 1
        preuve = "; ".join(f"{s}: {n or 'emplacement'}" for s, n in sources.items()) or "structure détectée par MapGab"
        db.execute("INSERT OR REPLACE INTO savoir_etat VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (sw, off, ecu, fam, c.nx, c.ny, signature(c, data), nom, role, niveau,
                    json.dumps(sorted(sources)), independantes, json.dumps(ctl), preuve[:500], quand))
    db.commit()
    if log:
        log("Connaissances : " + ", ".join(f"{v} {LIBELLES[k]}" for k, v in stats.items() if v))
    return stats


# ---------- consultation ----------
def etat(sw=None):
    db = _db()
    q, p = ("SELECT niveau, COUNT(*) FROM savoir_etat" + (" WHERE logiciel=?" if sw else "") + " GROUP BY niveau",
            (sw,) if sw else ())
    par = dict(db.execute(q, p).fetchall())
    der = db.execute("SELECT quand, resultat FROM savoir_tests ORDER BY id DESC LIMIT 1").fetchone()
    return {"actif": actif(), "niveaux": [{"niveau": n, "libelle": LIBELLES[n], "nb": par.get(n, 0)} for n in NIVEAUX],
            "logiciels": db.execute("SELECT COUNT(DISTINCT logiciel) FROM savoir_etat").fetchone()[0],
            "faits": db.execute("SELECT COUNT(*) FROM savoir_faits").fetchone()[0],
            "dernier_test": {"quand": der[0], **json.loads(der[1])} if der else None}


def carte(sw, offset):
    db = _db()
    e = db.execute("SELECT * FROM savoir_etat WHERE logiciel=? AND offset=?", (sw, offset)).fetchone()
    cols = [d[1] for d in db.execute("PRAGMA table_info(savoir_etat)")]
    hist = db.execute("SELECT quand, source, lignee, nom, role, preuve FROM savoir_faits WHERE logiciel=? AND offset=? "
                      "ORDER BY id", (sw, offset)).fetchall()
    # la même forme ailleurs (autres logiciels) : variantes connues
    var = []
    if e:
        sig = e[cols.index("signature")]
        var = [{"logiciel": a, "offset": hex(b), "nom": n, "niveau": nv} for a, b, n, nv in db.execute(
            "SELECT logiciel, offset, nom, niveau FROM savoir_etat WHERE signature=? AND logiciel<>? LIMIT 20", (sig, sw))]
    return {"etat": dict(zip(cols, e)) if e else None,
            "historique": [dict(zip(("quand", "source", "lignee", "nom", "role", "preuve"), h)) for h in hist],
            "variantes": var}


def inconnues(sw, limite=200):
    db = _db()
    return [{"offset": hex(o), "dims": f"{nx}x{ny}", "signature": s} for o, nx, ny, s in db.execute(
        "SELECT offset, nx, ny, signature FROM savoir_etat WHERE logiciel=? AND niveau='inconnue' ORDER BY offset LIMIT ?",
        (sw, limite))]


# ---------- banc de test ----------
def _verites(db):
    """Cartes nommées par une description (A2L, DAMOS, CSV, profil, log) : la « vérité » des tests."""
    rows = db.execute("SELECT logiciel, offset, nom, role, nx, ny, source FROM etiquettes WHERE logiciel<>''").fetchall()
    par = {}
    for sw, off, nom, role, nx, ny, src in rows:
        if (src or "").lower() in OUTILS:
            continue
        par.setdefault(sw, []).append({"offset": off, "nom": nom, "role": role, "nx": nx, "ny": ny})
    return par


def evaluer(maxi=30, tache=None, log=print):
    """Sépare les logiciels décrits en apprentissage (4/5) et test (1/5, choisis par empreinte, toujours les mêmes).
    Sur chaque logiciel de test, MapGab reconnaît les cartes SANS utiliser ce logiciel ni ses propres exemples,
    puis on compare à la vérité. Résultats mesurés, jamais supposés."""
    from . import formats
    from .maps import trouver_cartes
    db = _db()
    verites = _verites(db)
    test = sorted(sw for sw in verites if int(hashlib.md5(sw.encode()).hexdigest(), 16) % 5 == 0)[:maxi]
    m = {"logiciels_test": 0, "logiciels_apprentissage": len(verites) - len(test), "cartes_verite": 0,
         "adresse_trouvee": 0, "dimensions_exactes": 0, "role_attendu": 0, "role_correct": 0, "fausse_identification": 0,
         "sans_role_laissee_inconnue": 0, "sans_role": 0, "manquants": []}
    if tache:
        tache.avance(0, "Banc de test", total=len(test) or 1)
    for k, sw in enumerate(test):
        if tache:
            tache.avance(k, f"Test {k + 1}/{len(test)} : {sw}")
        row = db.execute("SELECT chemin FROM fichiers WHERE logiciel=? ORDER BY est_ori DESC, id LIMIT 1", (sw,)).fetchone()
        if not row:
            m["manquants"].append(sw); continue
        try:
            data, _, _ = formats.lire(row[0])
        except Exception:  # noqa
            m["manquants"].append(sw); continue
        cartes = trouver_cartes(data, courbes=True)
        reco = RC.reconnaitre(db, data, cartes, sw, biblio._ecu_court(data), exclure={sw})
        par = {c.offset: c for c in cartes}
        m["logiciels_test"] += 1
        for v in verites[sw]:
            m["cartes_verite"] += 1
            c = par.get(v["offset"])
            if c is None:
                continue
            m["adresse_trouvee"] += 1
            m["dimensions_exactes"] += int(c.nx == v["nx"] and c.ny == v["ny"])
            pred = (reco.get(c.offset) or {}).get("role", "")
            if v["role"]:
                m["role_attendu"] += 1
                if pred == v["role"]:
                    m["role_correct"] += 1
                elif pred:
                    m["fausse_identification"] += 1
            else:
                m["sans_role"] += 1
                if pred:
                    m["fausse_identification"] += 1
                else:
                    m["sans_role_laissee_inconnue"] += 1
    pc = lambda a, b: round(100 * a / b, 1) if b else None
    res = {**m, "taux_adresses_%": pc(m["adresse_trouvee"], m["cartes_verite"]),
           "taux_dimensions_%": pc(m["dimensions_exactes"], m["adresse_trouvee"]),
           "taux_reconnaissance_%": pc(m["role_correct"], m["role_attendu"]),
           "taux_fausses_%": pc(m["fausse_identification"], m["role_attendu"] + m["sans_role"]),
           "taux_inconnues_respectees_%": pc(m["sans_role_laissee_inconnue"], m["sans_role"])}
    res["manquants"] = res["manquants"][:20]
    db.execute("INSERT INTO savoir_tests(quand, resultat) VALUES(?,?)", (_maintenant(), json.dumps(res)))
    db.commit()
    if log:
        log(f"Banc de test ({res['logiciels_test']} logiciels jamais vus) : rôles corrects {res['taux_reconnaissance_%']} %, "
            f"fausses identifications {res['taux_fausses_%']} %, adresses trouvées {res['taux_adresses_%']} %, "
            f"dimensions exactes {res['taux_dimensions_%']} %")
    return res


def confirmer_par_log(data, c, nom, role, quand=None):
    """Une carte reproduit le comportement mesuré dans un log réel : niveau « confirmée » (si les contrôles techniques
    ne la contredisent pas ; sinon « vérifiée » au mieux, avec la raison)."""
    if not actif():
        return None
    db = _db()
    sw, ecu = biblio.numero_logiciel(data) or "", biblio.ecu_de(data)
    fam = RC.famille_courte(RC.famille(ecu))
    quand = quand or _maintenant()
    noter(db, sw, ecu, fam, c, "log", nom, role, "identification par log réel", quand)
    ctl = controles(c, data, role) if role else {}
    niveau = "confirmee" if not ctl or all(ctl.values()) else "extraite"
    old = db.execute("SELECT sources FROM savoir_etat WHERE logiciel=? AND offset=?", (sw, c.offset)).fetchone()
    srcs = sorted(set(json.loads(old[0]) if old else []) | {"log"})
    db.execute("INSERT OR REPLACE INTO savoir_etat VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (sw, c.offset, ecu, fam, c.nx, c.ny, signature(c, data), nom, role, niveau, json.dumps(srcs),
                len(srcs), json.dumps(ctl), "log réel" + ("" if niveau == "confirmee" else " (contrôle technique en défaut)"),
                quand))
    db.commit()
    return niveau
