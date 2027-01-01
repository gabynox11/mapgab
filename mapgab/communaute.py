"""Savoir partagé avec la communauté, tiré de la bibliothèque du poste source — sans jamais livrer un DAMOS, un A2L,
un fichier calculateur ni une donnée personnelle.

1. formes      : forme anonyme de chaque carte connue (dimensions, nature et plage des axes, plage des valeurs, rôle).
                 Aucune adresse, aucun nom constructeur, aucun numéro de logiciel.
2. tendances   : ce que les vrais mappeurs changent, par famille de calculateur et par rôle de carte (gain médian,
                 quartiles, nombre de cartos), calculé sur les paires origine / modifiée. Aucune adresse, aucun fichier.
3. vehicules   : correspondance logiciel ↔ calculateur ↔ véhicule (marque, modèle, moteur, puissance). Aucun nom de
                 fichier, de dossier ou de client, aucun numéro de châssis.
4. logs        : cartes confirmées par un log réel (adresse prouvée par une mesure, jamais par un DAMOS).

Exporter : poste source uniquement (écrit dans communaute/…, publié par la mise à jour automatique).
Utiliser : partout (lu au démarrage avec les autres fichiers de la communauté)."""
import json
import re
import threading
import time
import zlib
from collections import defaultdict
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
COMMUN = RACINE / "communaute"
DOSSIERS = {"formes": COMMUN / "formes", "tendances": COMMUN / "stages", "vehicules": COMMUN / "vehicules",
            "logs": COMMUN / "logs", "signatures": COMMUN / "signatures"}


# =====================================================================================================================
# Export (poste source)
# =====================================================================================================================
def _famille_generique(f):
    from .reconnaissance import famille_courte
    return famille_courte(f or "") or ""


def formes(db, log=print):
    """Prototypes anonymes de toutes les cartes au rôle connu de la bibliothèque (définitions, profils, logs)."""
    from . import forme as FO
    vus, out, n = set(), [], 0
    from .reconnaissance import role_depuis_nom
    for fam, role, nom, nx, ny, ax, ay, donnees in db.execute(
            "SELECT famille, role, nom, nx, ny, axe_x, axe_y, donnees FROM etiquettes"):
        role = role or role_depuis_nom(nom)      # rôles ajoutés depuis (ralenti, EGR, capteurs) : retrouvés au nom
        if role not in FO.NOMS:
            continue
        n += 1
        try:
            x = np.asarray(json.loads(ax), float)
            y = np.asarray(json.loads(ay), float) if ny and ny > 1 else np.zeros(1)
            v = np.asarray(json.loads(zlib.decompress(donnees)), float)
        except Exception:  # noqa
            continue
        if v.size < 6 or np.ptp(v) == 0 or len(x) != nx:
            continue
        p = {"nx": int(nx), "ny": int(ny), "ax": FO.type_axe(x), "ay": FO.type_axe_y(y) if ny > 1 else "-",
             "x0": round(float(x[0])), "x1": round(float(x[-1])),
             "y0": round(float(y[0])) if ny > 1 else 0, "y1": round(float(y[-1])) if ny > 1 else 0,
             "vmin": round(float(v.min()), 1), "vmax": round(float(v.max()), 1),
             "role": role, "famille": _famille_generique(fam)}
        k = json.dumps(p, sort_keys=True)
        if k not in vus:
            vus.add(k)
            out.append(p)
    log(f"Formes : {len(out)} formes distinctes tirées de {n} cartes connues")
    return {"format": "mapgab-formes/1", "prototypes": out}


def tendances(db, log=print):
    """Gain médian par famille et par rôle, d'après les paires origine / modifiée de la bibliothèque."""
    from . import biblio, profils as P
    from .reconnaissance import role_depuis_nom
    gains = defaultdict(list)
    roles = {}
    for sw, off, role, nom, fam in db.execute("SELECT logiciel, offset, role, nom, famille FROM etiquettes"):
        role = role or role_depuis_nom(nom)
        fam_g = _famille_generique(fam)
        # seulement les cartes de performance d'une famille connue (ni EGR, ni capteurs, ni ralenti)
        if role and role not in P.LECTURE_SEULE and role != "consigne_ralenti" and fam_g:
            roles[(sw, off)] = (role, fam_g)
    exclues = biblio.paires_suppression(db)          # jamais les cartos « EGR / FAP / AdBlue off »
    for paire, sw, off, ratio in db.execute("SELECT paire, logiciel, offset, ratio FROM apprises"):
        rf = roles.get((sw, off))
        if not rf or paire in exclues:
            continue
        try:
            r = np.asarray(json.loads(ratio), float).ravel()
        except Exception:  # noqa
            continue
        ch = np.abs(r - 1) > 1e-4
        if ch.any():
            g = float((r[ch].mean() - 1) * 100)
            if -40 < g < 80:                       # écarte les cartes désactivées, mal appariées ou mal reconnues
                gains[rf].append(g)
    out = {}
    for (role, fam), l in gains.items():
        if len(l) < 3:
            continue                               # trop peu de cartos : pas une tendance
        a = np.asarray(l)
        out.setdefault(fam or "?", {})[role] = {"cartos": len(l), "gain_median_pct": round(float(np.median(a)), 1),
                                                "gain_q1_pct": round(float(np.percentile(a, 25)), 1),
                                                "gain_q3_pct": round(float(np.percentile(a, 75)), 1)}
    log(f"Tendances : {sum(len(v) for v in out.values())} rôle(s) × famille, {sum(len(v) for v in gains.values())} cartes modifiées")
    return {"format": "mapgab-tendances/1", "familles": out}


def vehicules(db, log=print):
    """Logiciel → calculateur → véhicule, depuis le catalogue et les véhicules connus (indiqués ou déduits)."""
    from . import vehicule as VH
    par = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))
    try:
        rows = db.execute("SELECT logiciel, calculateur, marque, modele, moteur, puissance FROM catalogue "
                          "WHERE logiciel<>'' AND marque NOT IN ('', '?')").fetchall()
    except Exception:  # noqa
        rows = []
    for sw, ecu, ma, mo, mot, pu in rows:
        for k, v in (("calculateur", ecu), ("marque", ma), ("modele", mo), ("moteur", mot), ("puissance", pu)):
            if v not in (None, "", "?", 0):
                par[sw][k][v] += 1
    for sw, v in VH._cache().items():             # véhicules déduits ou indiqués à la main pour chaque logiciel
        if not re.fullmatch(r"[0-9A-Z]{6,14}", str(sw)) or not v.get("marque"):
            continue
        poids = 5 if v.get("manuel") else 2
        for k in ("marque", "modele", "moteur", "puissance", "famille"):
            if v.get(k):
                par[sw]["calculateur" if k == "famille" else k][v[k]] += poids
    out = {}
    for sw, d in par.items():
        if not re.fullmatch(r"[0-9A-Z]{6,14}", str(sw)):
            continue                               # uniquement de vrais numéros de logiciel
        out[sw] = {k: max(vals.items(), key=lambda kv: kv[1])[0] for k, vals in d.items() if vals}
    log(f"Véhicules : {len(out)} logiciel(s) reliés à leur calculateur et leur véhicule")
    return {"format": "mapgab-vehicules/1", "logiciels": out}


def logs(db, log=print):
    """Cartes confirmées par un log réel (savoir_faits, source « log ») + contributions locales."""
    from . import contributions as CB, forme as FO
    d = CB.a_partager()
    roles = d["roles"]
    try:
        rows = db.execute("SELECT logiciel, famille, offset, nx, ny, role FROM savoir_faits WHERE source='log' AND role<>''").fetchall()
    except Exception:  # noqa
        rows = []
    for sw, fam, off, nx, ny, role in rows:
        if not sw or role not in FO.NOMS:
            continue
        e = roles.setdefault(sw, {"famille": _famille_generique(fam), "cartes": {}})
        e["cartes"][hex(off)] = {"role": role, "nom": FO.NOMS[role], "nx": nx, "ny": ny}
    log(f"Logs : {sum(len(e['cartes']) for e in roles.values())} carte(s) confirmée(s) par log, {len(d['mesures'])} résumé(s)")
    return {**d, "roles": roles}


def exporter(log=print, publier=True):
    """Construit les 4 fichiers dans communaute/… (poste source), les contrôle, puis les publie."""
    from . import biblio, maj
    if not maj.SOURCE.exists():
        raise RuntimeError("l'export du savoir se fait sur le poste source uniquement")
    db = biblio._db()
    regles = maj.regles_privees()
    date = time.strftime("%Y%m%d")
    faits = {}
    for cle, f in (("formes", formes), ("tendances", tendances), ("vehicules", vehicules), ("logs", logs)):
        try:
            d = f(db, log)
        except Exception as e:  # noqa
            log(f"{cle} : export impossible ({e})")
            continue
        texte = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
        nom = f"{cle}_base.json"
        pb = maj.controler(f"communaute/{cle}/{nom}", texte, regles)
        if pb:
            log(f"{cle} : NON exporté, contrôle de confidentialité : " + " ; ".join(pb[:3]))
            continue
        DOSSIERS[cle].mkdir(parents=True, exist_ok=True)
        (DOSSIERS[cle] / nom).write_text(texte, encoding="utf-8")
        faits[cle] = len(texte)
    try:                                     # 5. catalogue rangé, avec les empreintes de chaque carte
        from . import catalogue_commun as CC
        try:
            veh = vehicules(db, lambda *_: None).get("logiciels", {})
        except Exception:  # noqa
            veh = {}
        fiches = CC.construire(db, veh, log)
        n = CC.ecrire(fiches, controler=lambda rel, t: maj.controler(rel, t, regles), log=log)
        if n:
            faits["catalogue"] = sum(len(json.dumps(f)) for f in fiches.values())
    except Exception as e:  # noqa
        log(f"catalogue : export impossible ({e})")
    log(f"Savoir de la communauté prêt ({date}) : " + ", ".join(f"{k} {v // 1024} Ko" for k, v in faits.items()))
    if publier and faits:
        maj.publier(lambda t, *_: log(t))
    return faits


ETAT_EXPORT = RACINE / "bibliotheque" / "communaute_export.json"


def _empreinte_savoir(db):
    """Change dès que la bibliothèque apprend quelque chose qui compte pour le savoir partagé."""
    from . import contributions as CB, vehicule as VH
    e = []
    for sql in ("SELECT COUNT(*), MAX(id) FROM etiquettes WHERE role<>''", "SELECT COUNT(*), MAX(id) FROM apprises",
                "SELECT COUNT(*) FROM catalogue", "SELECT COUNT(*) FROM savoir_faits WHERE source='log'"):
        try:
            e.append(list(db.execute(sql).fetchone()))
        except Exception:  # noqa
            e.append(None)
    for f in (VH.CACHE, CB.LOCAL):
        e.append(int(f.stat().st_mtime) if f.exists() else 0)
    return json.dumps(e)


def veilleur(log=print, occupe=lambda: False, intervalle=1800):
    """Poste source : toutes les 30 min, si la bibliothèque a appris du nouveau (nouveaux DAMOS, cartos, paires,
    véhicules, logs) et que MapGab est libre, reconstruit le savoir partagé et le publie tout seul."""
    import threading
    from . import biblio, maj
    if not maj.SOURCE.exists():
        return

    def boucle():
        time.sleep(300)                      # laisse MapGab démarrer
        while True:
            try:
                if not occupe():
                    emp = _empreinte_savoir(biblio._db())
                    try:
                        avant = json.loads(ETAT_EXPORT.read_text(encoding="utf-8")).get("empreinte")
                    except Exception:  # noqa
                        avant = None
                    if emp != avant:
                        log("Savoir partagé : la bibliothèque a appris du nouveau, mise à jour pour la communauté…")
                        exporter(log=log, publier=True)
                        ETAT_EXPORT.parent.mkdir(parents=True, exist_ok=True)
                        ETAT_EXPORT.write_text(json.dumps({"empreinte": emp, "date": time.strftime("%Y-%m-%d %H:%M")}),
                                               encoding="utf-8")
            except Exception as e:  # noqa
                log(f"Savoir partagé : mise à jour automatique impossible ({e})")
            time.sleep(intervalle)
    threading.Thread(target=boucle, daemon=True).start()


# =====================================================================================================================
# Partage automatique à la fermeture de MapGab (tous les postes)
# =====================================================================================================================
ATTENTE = RACINE / "bibliotheque" / "partage_en_attente.json"


def _poste():
    """Identifiant anonyme et stable de ce poste (aucun nom, aucune adresse) : un seul fichier par poste et par
    type dans la communauté, remplacé à chaque partage au lieu d'en ajouter un nouveau."""
    import hashlib
    import uuid
    from . import MOBILE
    if MOBILE:                                # Android ne donne pas d'adresse stable : un numéro tiré au sort une fois, gardé ici
        f = RACINE / "bibliotheque" / "poste.json"
        try:
            i = str(json.loads(f.read_text(encoding="utf-8"))["id"])
            if re.fullmatch(r"[0-9a-f]{10}", i):
                return i
        except (OSError, ValueError, KeyError, TypeError):
            pass
        i = uuid.uuid4().hex[:10]
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"id": i}), encoding="utf-8")
        return i
    return hashlib.sha1(f"mapgab-{uuid.getnode()}".encode()).hexdigest()[:10]


def formes_a_partager():
    """Formes apprises sur ce poste, en version anonyme : (nom de fichier, texte, nombre) ou None."""
    from . import forme as FO
    try:
        protos = json.loads(FO.LOCAL.read_text(encoding="utf-8")).get("prototypes", [])
    except (OSError, ValueError):
        protos = []
    from . import reperes as RP
    protos = RP.a_partager() + protos                         # limites du relais : 5000 formes, 600 Ko
    if not protos:
        return None
    cles = ("nx", "ny", "ax", "ay", "x0", "x1", "y0", "y1", "vmin", "vmax", "role", "famille")
    propres = [{k: p[k] for k in cles if k in p} for p in protos][:4500]
    ecrit = lambda l: json.dumps({"format": "mapgab-formes/1", "prototypes": l}, ensure_ascii=False, separators=(",", ":"))
    while len(texte := ecrit(propres)) > 580_000:
        propres = propres[:-200]
    return f"formes_{_poste()}.json", texte, len(propres)


def signatures_a_partager():
    """Signatures ajoutées sur ce poste (bibliotheque/signatures_locales.json) : seules celles qui ne sont pas déjà
    dans la liste commune partent, contrôlées (motif court et sûr). (nom de fichier, texte, nombre) ou None."""
    from . import detect
    try:
        loc = json.loads(detect.FICHIERS_SIG[-1].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        commun = json.loads(detect.FICHIERS_SIG[0].read_text(encoding="utf-8"))
        deja = {e.get("motif") for e in (commun.get("familles") or []) + (commun.get("refs") or [])}
    except (OSError, ValueError):
        deja = set()
    cles = ("motif", "famille", "constructeur", "marque", "cle", "note", "octets")
    out = {"familles": [], "refs": []}
    for k in out:
        for e in loc.get(k) or []:
            if isinstance(e, dict) and e.get("motif") not in deja and detect.motif_sur(e.get("motif")):
                out[k].append({c: e[c] for c in cles if c in e})
    n = len(out["familles"]) + len(out["refs"])
    if not n:
        return None
    texte = json.dumps({"format": "mapgab-signatures/1", **out}, ensure_ascii=False, indent=0)
    return f"signatures_{_poste()}.json", texte, n


def logs_a_partager():
    """Ce que les logs de ce poste ont prouvé (anonyme) : (nom de fichier, texte, nombre) ou None."""
    from . import contributions as CB
    d = CB.a_partager()
    n = len(d.get("roles") or {}) + len(d.get("mesures") or [])
    if not n:
        return None
    texte = json.dumps({"format": CB.FORMAT, **d}, ensure_ascii=False, separators=(",", ":"))
    return f"logs_{_poste()}.json", texte, n


# ---- un partage n'est jamais perdu : son état reste sur le disque tant qu'il n'est pas confirmé -------------------
ETAT_PARTAGE = RACINE / "bibliotheque" / "partage_etat.json"
_VERROU = threading.Lock()                    # fermeture et envoi en arrière-plan ne se marchent pas dessus


def etat_partage():
    """{etat, date, raison} — « a_faire » : gardé, à envoyer ; « ouvert » : MapGab en marche (ou coupé net) ; « fait »."""
    try:
        return json.loads(ETAT_PARTAGE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def noter_partage(etat, raison=""):
    ETAT_PARTAGE.parent.mkdir(parents=True, exist_ok=True)
    tmp = ETAT_PARTAGE.with_name(ETAT_PARTAGE.name + ".tmp")
    tmp.write_text(json.dumps({"etat": etat, "date": time.strftime("%d/%m/%Y %H:%M"), "raison": raison},
                              ensure_ascii=False), encoding="utf-8")
    tmp.replace(ETAT_PARTAGE)                 # jamais un fichier à moitié écrit


def en_ligne():
    """Le site qui reçoit le partage (GitHub, ou le relais) répond-il ? Sert à distinguer « pas d'Internet »."""
    import socket
    from urllib.parse import urlparse
    from . import maj
    hote = "api.github.com"
    if not (maj.SOURCE.exists() and maj.JETON.exists()):
        try:
            hote = urlparse(json.loads(RELAIS.read_text(encoding="utf-8")).get("url", "")).hostname or hote
        except (OSError, ValueError):
            pass
    try:
        socket.create_connection((hote, 443), 5).close()
        return True
    except OSError:
        return False


def partager_sur(log=print, essais=3, pauses=(5, 20), fin="fait"):
    """Partage confirmé, ou gardé pour plus tard. Vrai seulement si tout est vraiment parti.
    Noté « à faire » AVANT de commencer : une coupure en plein envoi le fait reprendre à la prochaine ouverture."""
    with _VERROU:
        noter_partage("a_faire", "envoi commencé")
        raison = ""
        for k in range(essais):
            ligne = en_ligne()
            try:
                r = partager_fermeture(log=log, envoyer=ligne)
                complet, raison = r["complet"], r["raison"]
            except Exception as e:  # noqa — connexion coupée en route, GitHub indisponible…
                complet, raison = False, "reseau"
                log(f"Partage interrompu ({type(e).__name__})")
            if complet:
                noter_partage(fin)
                log("Partage avec la communauté : terminé, tout est envoyé")
                return True
            if not ligne or raison != "reseau" or k == essais - 1:
                break
            time.sleep(pauses[min(k, len(pauses) - 1)])
        noter_partage("a_faire", raison)
        log("Pas d'Internet : partage gardé sur ce PC, il partira à la prochaine ouverture ou fermeture avec Internet" if raison == "reseau" else
            "Partage pas encore accepté : gardé sur ce PC, il sera renvoyé à la prochaine ouverture ou fermeture")
        return False


def reprendre_partage(journal, attente=45):
    """À l'ouverture, une seule fois : ce qui n'est pas parti (hors ligne, PC éteint, envoi coupé) est envoyé si Internet
    répond. Sinon il reste gardé et part à la fermeture, ou à l'ouverture suivante. Aucune tâche de fond."""
    dernier = etat_partage()
    if dernier.get("etat") not in ("a_faire", "ouvert"):
        noter_partage("ouvert")
        if dernier.get("etat") == "fait":
            journal(f"Dernier partage avec la communauté : envoyé le {dernier.get('date', '')}", "ok")
        return
    time.sleep(attente)                       # laisse MapGab finir de s'ouvrir
    partager_sur(lambda t, *_: journal(t), essais=1, fin="ouvert")


def partage_mobile(journal, attente=90, toutes=3600):
    """Téléphone : ce qu'il a appris part vers la communauté, à l'ouverture puis toutes les heures s'il y a du nouveau. Associé à un PC,
    il lui donne tout et c'est le PC qui partage : le même travail ne compte pas pour deux utilisateurs."""
    from .lien_mobile import LIEN_F
    while True:
        time.sleep(attente)
        attente = toutes
        try:
            if json.loads(LIEN_F.read_text(encoding="utf-8")):
                continue
        except (OSError, ValueError):
            pass
        try:
            if formes_a_partager() or logs_a_partager():
                partager_sur(lambda t, *_: print(t), essais=1)
        except Exception as e:  # noqa — au prochain tour
            print("partage du téléphone :", type(e).__name__, e)


def partager_fermeture(log=print, envoyer=True):
    """À chaque fermeture : tout ce que ce poste a appris et qui se partage (formes, logs, savoir de la
    bibliothèque) part vers la communauté, sans clic. Chaque fichier passe le contrôle de confidentialité.
    - Poste qui publie (jeton) : déposé dans communaute/ puis envoyé sur GitHub tout de suite.
    - Autres postes : GitHub refuse un envoi sans compte ; les fichiers sont préparés dans « a_partager » et
      partent par le relais.
    envoyer=False (hors ligne) : tout est préparé sur le disque, rien ne part. « complet » : tout est parti."""
    from . import biblio, maj
    regles = maj.regles_privees()
    lots = [("formes", formes_a_partager()), ("logs", logs_a_partager()), ("signatures", signatures_a_partager())]
    source = maj.SOURCE.exists() and maj.JETON.exists()
    prets, nouveaux = [], 0
    for cle, lot in lots:
        if not lot:
            continue
        nom, texte, n = lot
        if maj.controler(f"communaute/{cle}/{nom}", texte, regles):
            log(f"Partage {cle} : bloqué par le contrôle de confidentialité (rien envoyé)")
            continue
        dest = (DOSSIERS[cle] if source else RACINE / "a_partager") / nom
        try:
            pareil = dest.read_text(encoding="utf-8") == texte
        except OSError:
            pareil = False
        if not pareil:                        # un seul fichier par poste : remplacé seulement s'il a changé
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(texte, encoding="utf-8")
            nouveaux += 1
        prets.append({"type": cle, "fichier": str(dest), "n": n})
    if source:
        try:                                  # savoir de la bibliothèque, seulement s'il a changé
            db = biblio._db()
            emp = _empreinte_savoir(db)
            try:
                avant = json.loads(ETAT_EXPORT.read_text(encoding="utf-8")).get("empreinte")
            except Exception:  # noqa
                avant = None
            if emp != avant:
                exporter(log=log, publier=False)
                ETAT_EXPORT.write_text(json.dumps({"empreinte": emp, "date": time.strftime("%Y-%m-%d %H:%M")}),
                                       encoding="utf-8")
                nouveaux += 1
        except Exception as e:  # noqa
            log(f"Partage : savoir de la bibliothèque non exporté ({e})")
        if not envoyer:
            return {"envoye": False, "complet": False, "raison": "reseau", "fichiers": prets}
        # toujours comparé à GitHub : un envoi raté la fois d'avant repart, même sans rien de nouveau
        parti = maj.publier(lambda t, *_: log(t))     # None = bloqué (pause, contrôle), liste = ce qui est parti
        return {"envoye": bool(parti), "complet": parti is not None, "raison": "" if parti is not None else "bloque", "fichiers": prets}
    raisons = []
    restants = _par_relais(prets, log, raisons) if envoyer else prets       # relais en ligne : sans compte GitHub
    if restants:
        ATTENTE.write_text(json.dumps({"date": time.strftime("%Y-%m-%d %H:%M"), "fichiers": restants},
                                      ensure_ascii=False), encoding="utf-8")
    elif ATTENTE.exists():
        ATTENTE.unlink()
    return {"envoye": len(restants) < len(prets), "complet": not restants, "fichiers": prets,
            "raison": "" if not restants else "reseau" if not envoyer or "reseau" in raisons else "plus_tard" if "plus_tard" in raisons else "bloque"}


RELAIS = COMMUN / "relais.json"               # adresse du relais, publiée avec MapGab (vide = pas de relais)
ENVOYES = RACINE / "bibliotheque" / "partage_envoye.json"


def _par_relais(prets, log=print, raisons=None):
    """Envoie au relais les fichiers prêts (contenu inchangé depuis le dernier envoi = rien renvoyé).
    Renvoie ceux qui n'ont pas pu partir ; raisons reçoit « reseau », « plus_tard » ou « bloque »."""
    raisons = raisons if raisons is not None else []
    import hashlib
    try:
        url = json.loads(RELAIS.read_text(encoding="utf-8")).get("url", "").strip()
    except Exception:  # noqa
        url = ""
    if not url.startswith("https://") or not prets:
        return prets
    import requests
    try:
        faits = json.loads(ENVOYES.read_text(encoding="utf-8"))
    except Exception:  # noqa
        faits = {}
    restants = []
    for f in prets:
        try:
            texte = Path(f["fichier"]).read_text(encoding="utf-8")
        except OSError:
            continue
        emp = hashlib.sha1(texte.encode()).hexdigest()
        if faits.get(f["type"]) == emp:
            continue                          # déjà envoyé tel quel
        try:
            r = requests.post(url, json={"type": f["type"], "poste": _poste(), "contenu": texte}, timeout=(5, 30))
            if r.status_code == 200:
                faits[f["type"]] = emp
                log(f"Partage {f['type']} : envoyé à la communauté par le relais")
                continue
            if r.status_code == 429:          # le relais a déjà reçu ce poste il y a peu : la suite partira plus tard
                raisons.append("plus_tard")
            elif r.status_code >= 500:
                raisons.append("reseau")
            else:
                raisons.append("bloque")
                log(f"Partage {f['type']} : refusé par le relais ({r.json().get('erreur', r.status_code)})")
        except Exception as e:  # noqa
            raisons.append("reseau")
            log(f"Partage {f['type']} : relais injoignable ({type(e).__name__})")
        restants.append(f)
    ENVOYES.parent.mkdir(parents=True, exist_ok=True)
    ENVOYES.write_text(json.dumps(faits), encoding="utf-8")
    return restants


def attente():
    """Fichiers préparés à la dernière fermeture et pas encore envoyés (postes sans jeton)."""
    try:
        d = json.loads(ATTENTE.read_text(encoding="utf-8"))
        d["fichiers"] = [f for f in d.get("fichiers", []) if Path(f["fichier"]).exists()]
        return d if d["fichiers"] else None
    except Exception:  # noqa
        return None


# =====================================================================================================================
# Utilisation (tous les postes)
# =====================================================================================================================
_CACHE = {}


def _lire_tous(cle, fmt):
    if cle in _CACHE and time.time() - _CACHE[cle][0] < 600:
        return _CACHE[cle][1]
    out = []
    d = DOSSIERS[cle]
    for f in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if j.get("format") == fmt:
            out.append(j)
    _CACHE[cle] = (time.time(), out)
    return out


def vehicule_logiciel(sw):
    """{marque, modele, moteur, puissance, calculateur} connus de la communauté pour ce numéro de logiciel."""
    if not sw:
        return {}
    for j in _lire_tous("vehicules", "mapgab-vehicules/1"):
        v = (j.get("logiciels") or {}).get(str(sw))
        if v:
            return v
    return {}


def tendance(famille, role):
    """Gain constaté chez les mappeurs pour ce rôle et cette famille (ou None)."""
    fam = _famille_generique(famille)
    for j in _lire_tous("tendances", "mapgab-tendances/1"):
        for f, roles in (j.get("familles") or {}).items():
            if role in roles and fam and f[:5] == fam[:5]:
                return {**roles[role], "famille": f}
    return None


def tendances_famille(famille):
    fam = _famille_generique(famille)
    out = {}
    for j in _lire_tous("tendances", "mapgab-tendances/1"):
        for f, roles in (j.get("familles") or {}).items():
            if fam and f[:5] == fam[:5]:
                for r, t in roles.items():
                    if r not in out or t["cartos"] > out[r]["cartos"]:
                        out[r] = {**t, "famille": f}
    return out
