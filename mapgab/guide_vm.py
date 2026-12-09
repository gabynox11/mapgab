"""Mode guidé de la VM WinOLS.

Claude regarde l'écran de la VM (capture pleine taille + textes lus par l'OCR) et dit à MapGab où cliquer.
MapGab exécute UNE action à la fois, rien d'autre (aucun automatisme : ni « Restart Later », ni refus de mise à
jour ajoutés de lui-même). Chaque action validée est notée dans une « recette » :
    repère texte (motif) + décalage, ou position fixe pour ce qui n'a pas de texte (petits carrés, cases).
La recette est ensuite rejouée seule par MapGab (rejouer), étape par étape, en vérifiant chaque repère.
Rien n'est écrit dans la carto ; la VM reste non persistante (arrêt complet = elle repart propre)."""
import json
import re
import shutil
import threading
import time
from pathlib import Path

from . import vmwinols as W

DOSSIER = W.RACINE / "bibliotheque" / "recettes_vm"
CAPTURE = W.DEBUG / "guide_courant.jpg"
LIGNES = W.DEBUG / "guide_courant.json"
ETAT = {"actif": False, "e": None, "etapes": [], "journal": [], "message": ""}
_verrou = threading.Lock()


def _log(t):
    ETAT["journal"].append(time.strftime("%H:%M:%S ") + t)
    ETAT["journal"] = ETAT["journal"][-200:]
    ETAT["message"] = t


def demarrer(chemin=None, log=None):
    """Démarre la VM WinOLS et s'y connecte (VNC). Si chemin est donné, la carto est copiée dans le dossier dédié."""
    lg = (lambda t: (_log(t), log and log(t)))
    ETAT.update(actif=True, etapes=[], journal=[], e=None)
    dc, chemin_vm = W.dossier_cartos()
    if chemin:
        dc.mkdir(parents=True, exist_ok=True)
        for f in dc.iterdir():
            if f.is_file():
                f.unlink()
        shutil.copy2(chemin, dc / "carto.bin")
        lg(f"carto copiée dans {dc}\\carto.bin")
    if not W.demarrer(lg):
        raise W.EtapeVm("la VM WinOLS ne démarre pas")
    W.partage(lg)
    v = W.connecter_vnc(lg)
    ETAT["e"] = W.Ecran(v)
    ETAT["dossiers_vm"] = chemin_vm
    lg("mode guidé prêt : MapGab attend les actions une par une")
    return ecran()


def ecran():
    """Capture brute (sans aucun clic automatique) + textes OCR ; capture gardée en pleine taille sur le disque."""
    from . import ocr, apercu
    e = ETAT["e"]
    if e is None:
        raise W.EtapeVm("mode guidé non démarré")
    with _verrou:
        e.img = e.v.capture()
        e.lignes = ocr.lire_image(e.img)
    apercu.publier(e.img, "WinOLS (VM) – mode guidé")
    W.DEBUG.mkdir(parents=True, exist_ok=True)
    e.img.convert("RGB").save(CAPTURE, quality=90)
    LIGNES.write_text(json.dumps(e.lignes, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"w": e.img.width, "h": e.img.height,
            "lignes": [{"t": l["t"], "x": l["x"], "y": l["y"]} for l in e.lignes]}


def _repere(motif):
    e = ETAT["e"]
    return e.cherche(motif) if motif else None


def action(a):
    """a = {type: clic|double|droit|touche|molette|attendre, x, y | ancre (motif) + dx, dy, touche, crans,
            note, attendu (motif qui doit apparaître ensuite), facultatif (bool), noter (bool, défaut vrai)}"""
    e = ETAT["e"]
    if e is None:
        raise W.EtapeVm("mode guidé non démarré")
    typ = a.get("type", "clic")
    x, y = a.get("x"), a.get("y")
    ancre = a.get("ancre")
    if ancre:
        r = _repere(ancre)
        if not r:
            return {"ok": False, "erreur": f"repère « {ancre} » introuvable à l'écran"}
        dx, dy = a.get("dx", 10), a.get("dy", 0)
        x, y = int(r["x"]) + dx, int(r["y"]) + dy
    with _verrou:
        if typ in ("clic", "double", "droit"):
            from . import apercu
            apercu.clic(int(x), int(y))
            e.v.clic(int(x), int(y), double=typ == "double", droit=typ == "droit")
        elif typ == "touche":
            e.v.touche(a["touche"])
        elif typ == "molette":
            e.v.molette(int(x), int(y), crans=int(a.get("crans", -3)))
        elif typ == "attendre":
            pass
        else:
            return {"ok": False, "erreur": f"type d'action inconnu : {typ}"}
    time.sleep(float(a.get("pause", 1.5)))
    etape = {k: a[k] for k in ("type", "ancre", "dx", "dy", "touche", "crans", "note", "attendu", "facultatif", "pause")
             if k in a}
    if not ancre and typ in ("clic", "double", "droit", "molette"):
        etape.update(x=int(x), y=int(y))           # pas de texte (petit carré, case) : position fixe
    if a.get("noter", True):
        ETAT["etapes"].append(etape)
    _log(f"action {typ} " + (f"« {ancre} »" if ancre else f"({x}, {y})" if x is not None else a.get("touche", "")))
    res = ecran()
    if a.get("attendu"):
        res["attendu_vu"] = bool(re.search(a["attendu"], " | ".join(l["t"] for l in res["lignes"]), re.I))
    return {"ok": True, "x": x, "y": y, **res}


def annuler_derniere():
    if ETAT["etapes"]:
        ETAT["etapes"].pop()
    return {"etapes": len(ETAT["etapes"])}


def enregistrer(nom="import_winols"):
    DOSSIER.mkdir(parents=True, exist_ok=True)
    f = DOSSIER / (re.sub(r"[^\w-]", "_", nom) + ".json")
    f.write_text(json.dumps({"nom": nom, "date": time.strftime("%Y-%m-%d %H:%M"), "etapes": ETAT["etapes"]},
                            ensure_ascii=False, indent=1), encoding="utf-8")
    _log(f"recette « {nom} » enregistrée ({len(ETAT['etapes'])} étapes)")
    return {"fichier": str(f), "etapes": len(ETAT["etapes"])}


DEFAUT = Path(__file__).resolve().parent / "recettes_vm"     # recettes fournies avec MapGab (repli)


def charger(nom="import_winols"):
    for f in (DOSSIER / f"{nom}.json", DEFAUT / f"{nom}.json"):
        try:
            if f.exists():
                return json.loads(f.read_text(encoding="utf-8")).get("etapes") or []
        except (OSError, ValueError):
            continue
    return []


def _avec_dossiers(etapes, dossiers):
    """Remplace les étapes « liste : <dossier> » de la recette par les dossiers du chemin de CE PC (chaque
    utilisateur a son propre chemin vers carto.bin dans la VM)."""
    import re as _re
    idx = [i for i, s in enumerate(etapes) if str(s.get("note", "")).startswith("liste :")]
    if not idx or not dossiers:
        return etapes
    modele = etapes[idx[0]]
    nouvelles = []
    for d in dossiers:
        # tolérant aux erreurs de lecture d'écran (« Maqçab_cartos ») : début et fin du nom, milieu libre
        debut = ("[lI1|]" if d[0].lower() in "li1" else _re.escape(d[0])) + _re.escape(d[1])
        motif = (r"^\W*" + debut + r"\S{0,8}" + _re.escape(d[-5:])) if len(d) > 7 else \
            (r"^\W*" + debut + r"\S{0,3}" + _re.escape(d[-2:]) + r"\W*$")
        nouvelles.append({**modele, "ancre": motif, "note": f"liste : {d}", "attendu": None})
    nouvelles[-1]["attendu"] = r"carto\W?bin"
    for k in nouvelles:
        if k["attendu"] is None:
            k.pop("attendu")
    return etapes[:idx[0]] + nouvelles + etapes[idx[-1] + 1:]


INFOS = {}         # informations lues pendant le dernier passage de recette (ex. état du checksum vu par WinOLS)


def rejouer(e, nom="import_winols", log=print, delai=25, depuis=0, dossiers=None):
    """Rejoue une recette sur l'écran e (Ecran). Chaque repère est attendu ; une étape facultative absente est
    sautée ; une étape obligatoire absente arrête tout (renvoie False) avec une capture de débogage."""
    etapes = charger(nom)
    INFOS.clear()
    if not etapes:
        return None
    if dossiers:
        n0 = len(etapes)
        etapes = _avec_dossiers(etapes, dossiers)
        depuis = depuis if len(etapes) == n0 else depuis   # les étapes remplacées sont après « depuis »
    for i, s in enumerate(etapes, 1):
        if i <= depuis:
            continue
        x, y = s.get("x"), s.get("y")
        if s.get("si"):                         # étape conditionnelle : seulement si cet écran est affiché
            lignes = e.lire()
            if not e.cherche(s["si"], lignes):
                continue
            if s.get("lire"):                   # information lue à l'écran et notée (ex. état du checksum)
                vu = e.cherche(s["lire"], lignes)
                if vu:
                    log(f"VM WinOLS : {s.get('lu', 'checksum vu par WinOLS')} : {vu['t'].strip()}")
                    INFOS["checksum"] = vu["t"].strip()
        if s.get("ancre"):
            r = e.attendre(s["ancre"], delai=8 if s.get("facultatif") else delai)
            if not r:
                if s.get("facultatif"):
                    continue
                log(f"VM WinOLS (recette) : étape {i} — « {s['ancre']} » introuvable, arrêt")
                e.debug(f"recette_etape{i}")
                return False
            r = e.cherche(s["ancre"])
            x, y = int(r["x"]) + s.get("dx", 10), int(r["y"]) + s.get("dy", 0)
        t = s.get("type", "clic")
        if t in ("clic", "double", "droit"):
            e.v.clic(int(x), int(y), double=t == "double", droit=t == "droit")
        elif t == "touche":
            e.v.touche(s["touche"])
        elif t == "molette":
            e.v.molette(int(x), int(y), crans=int(s.get("crans", -3)))
        try:                                   # souris écartée : elle ne cache plus le texte lu à l'écran
            e.v.bouger(max(10, e.v.w - 40), max(10, e.v.h // 2))
        except Exception:  # noqa
            pass
        time.sleep(float(s.get("pause", 1.5)))
        if s.get("attendu") and not e.attendre(s["attendu"], delai=15):
            log(f"VM WinOLS (recette) : étape {i} — écran attendu « {s['attendu']} » absent, arrêt")
            e.debug(f"recette_etape{i}")
            return False
        if s.get("note"):
            log(f"VM WinOLS (recette) : {s['note']}")
    return True


def arreter(log=None):
    lg = (lambda t: (_log(t), log and log(t)))
    e = ETAT.get("e")
    try:
        if e:
            e.v.fermer()
    except Exception:  # noqa
        pass
    ETAT.update(actif=False, e=None)
    W.arreter_propre(lg)
    return {"arrete": True}
