"""Serveur local de MapGab (127.0.0.1 uniquement) : relie l'interface au moteur d'analyse, au banc, à la bibliothèque et à l'IA."""
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from . import progression as PG
from .francais import clair, pour_telephone
from pathlib import Path
import numpy as np
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.exceptions import HTTPException as ErreurWeb
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import detect, maps, modif, recette, banc, biblio, profils as P, ia, stages, formats, definitions as DF
from . import universel as U
from . import pc_fichiers
from . import origine as OG
from . import surete
from . import photos as PH

RACINE = Path(__file__).resolve().parent.parent
FICHIERS = RACINE / "fichiers"
STATIC = Path(__file__).resolve().parent / "static"
FICHIERS.mkdir(exist_ok=True)
# Rangement strict : cartos d'origine, cartos modifiées et définitions dans des dossiers séparés (jamais mélangés)
ORIGINE, MODIFIEES, DEFINITIONS = FICHIERS / "origine", FICHIERS / "modifiees", FICHIERS / "definitions"
for _d in (ORIGINE, MODIFIEES, DEFINITIONS):
    _d.mkdir(exist_ok=True)
_MOT_ORI = re.compile(r"(?i)(^|[^a-z])(ori|orig|origin\w*|original\w*|stock|serie|série)([^a-z]|$)")
_MOT_MOD = re.compile(r"(?i)(mod|stage|stg|(^|[^a-z])st[1-4]([^a-z0-9]|$)|mapgab|sans_checksum|tun|remap|chk|cs_ok|"
                      r"perf|power|evo|(^|[^a-z])[1-4]pp?([^a-z]|$))")


def _dossier_pour(nom):
    """origine / modifiees / definitions, d'après l'extension et le nom (« ori », « stage », « MOD », « MAPGAB »…)."""
    n = Path(nom).name
    if n.lower().endswith(".journal.json"):
        return MODIFIEES
    if Path(n).suffix.lower() in DF.EXT_DEF or Path(n).suffix.lower() == ".xml":
        return DEFINITIONS
    if _MOT_ORI.search(Path(n).stem):
        return ORIGINE
    return MODIFIEES if _MOT_MOD.search(n) else ORIGINE


def _chemin(nom):
    n = Path(nom).name
    for d in (ORIGINE, MODIFIEES, DEFINITIONS, FICHIERS):
        if (d / n).exists():
            return d / n
    return _dossier_pour(n) / n


def _ranger_fichiers():
    """Range les fichiers posés en vrac dans « fichiers » (une fois au démarrage, puis à chaque import)."""
    for f in list(FICHIERS.iterdir()):
        if not f.is_file() or f.name.startswith("."):
            continue
        d = _dossier_pour(f.name)
        cible = d / f.name
        if cible.exists():
            cible = d / f"{f.stem}_{int(f.stat().st_mtime)}{f.suffix}"
        try:
            shutil.move(str(f), str(cible))
        except OSError:
            pass


def deplacer_fichier(nom, vers):
    """Correction manuelle : met un fichier (et son journal) dans « origine » ou « modifiees »."""
    src = _chemin(nom)
    d = {"origine": ORIGINE, "modifiees": MODIFIEES}[vers]
    for f in (src, Path(str(src) + ".journal.json")):
        if f.exists() and f.parent != d:
            shutil.move(str(f), str(d / f.name))
    return d / src.name


_ranger_fichiers()


class Session:
    def __init__(self):
        self.verrou = threading.RLock()
        self.evts, self.n = [], 0
        self.nom = None
        self.base = None          # octets d'origine (jamais modifiés)
        self.travail = None       # copie de travail
        self.journal = []
        self.n_enregistre = 0     # nombre de modifications déjà enregistrées dans un fichier
        self.sw, self.profil, self.ident = None, None, None
        self._cartes = None
        self.reco, self.freq = {}, {}
        self.defs, self.def_nom, self.base_img, self.fmt = [], None, 0, "brut"
        self.def_etat, self._noms, self._noms_cle = "", {}, None     # la définition correspond ? ; noms et niveaux de confiance
        self.plan_log, self.dernier_identlog, self.log_stage = None, None, None
        self.stage_applique, self.n_stage = None, 0     # stage de la recette appliquée (pour le nom du fichier)
        self.niveau_stage = None                        # niveau détecté de la carto ouverte (origine, 1 à 4)

    def log(self, texte, type_="info"):
        texte = clair(texte)                            # jamais d'anglais technique à l'écran
        if MOBILE:                                      # WinOLS, ECM et les VM n'existent pas sur un téléphone
            texte = pour_telephone(str(texte))
        with self.verrou:
            self.n += 1
            self.evts.append({"n": self.n, "h": dt.datetime.now().strftime("%H:%M:%S"), "type": type_, "texte": str(texte)})
            self.evts = self.evts[-400:]

    def exige(self):
        if self.base is None:
            raise HTTPException(400, "Ouvre d'abord un fichier")

    @property
    def seules(self):
        """Cartes que MapGab trouve seul dans le fichier, sans aucune définition."""
        fam = " ".join(filter(None, [(self.ident or {}).get("verdict", ""),
                                     ((self.ident or {}).get("universel") or {}).get("famille", "")]))
        v = getattr(self, "_seules", None)
        if v is None or v[0] is not self.base or v[1] != fam:
            v = self._seules = (self.base, fam, maps.trouver_cartes(self.base, courbes=True, famille=fam or None))
        return v[2]

    @property
    def calculs(self):
        """Cartes pour les stages et le banc : une définition glissée ajoute des noms, elle ne change jamais un réglage."""
        l = self.cartes
        if not self.defs:
            return l
        v = getattr(self, "_calculs", None)
        if v is None or v[0] is not l:
            from dataclasses import replace
            noms = {d.data_offset: d.nom for d in self.defs}
            auto = [replace(c, nom=noms.get(c.data_offset) or c.nom) for c in self.seules]
            vus = {c.data_offset for c in auto}
            v = self._calculs = (l, auto + [d for d in self.defs if d.data_offset not in vus])
        return v[1]

    @property
    def cartes(self):
        """Cartes décrites (A2L/DAMOS/XDF) + cartes trouvées automatiquement qui ne les chevauchent pas."""
        if self._cartes is None:
            auto = list(self.seules)
            if self.defs:
                zones = sorted((c.data_offset, c.fin) for c in self.defs)
                import bisect
                debuts = [z[0] for z in zones]
                def libre(c):
                    i = bisect.bisect_right(debuts, c.data_offset) - 1
                    return not (i >= 0 and zones[i][0] <= c.data_offset < zones[i][1])
                auto = [c for c in auto if libre(c) and c.offset not in {d.offset for d in self.defs}]
            self._cartes = list(self.defs) + auto
        return self._cartes

    def carte(self, off):
        for c in self.cartes:
            if c.offset == off:
                return c
        # définition chargée : la même carte y est rangée à l'adresse de ses données, pas à celle de son en-tête
        d = next((c.data_offset for c in self.seules if c.offset == off), None) if self.defs else None
        for c in self.cartes if d is not None else []:
            if c.data_offset == d:
                return c
        raise HTTPException(404, f"Carte {off:06X} introuvable")

    def roles(self):
        r = {}
        for role in P.ROLES:
            for a in P.adresses(self.profil or {}, role):
                r[a] = P.ROLES[role][0]
        return r


S = Session()
SECOURS = surete.Brouillon(S)


class ReponseClaire(JSONResponse):
    """Réponses de MapGab : les messages qu'elles contiennent ne gardent pas d'anglais technique."""
    def render(self, content):
        if isinstance(content, dict):
            content = {k: clair(v) if k in ("message", "erreur", "raison") and isinstance(v, str) else v for k, v in content.items()}
        return super().render(content)


app = FastAPI(docs_url=None, redoc_url=None, default_response_class=ReponseClaire)


@app.exception_handler(ErreurWeb)
def _erreur_web(requete, e):
    d = e.detail
    return JSONResponse({"detail": clair(d) if isinstance(d, str) else d}, e.status_code, headers=getattr(e, "headers", None))


@app.exception_handler(RequestValidationError)
def _erreur_saisie(requete, e):
    return JSONResponse({"detail": [{"loc": [str(x) for x in p.get("loc", [])], "msg": clair(p.get("msg", ""))} for p in e.errors()]}, 422)


@app.exception_handler(Exception)
def _erreur_interne(requete, e):
    """Le détail technique va dans mapgab.log (pour réparer) ; l'écran reçoit une phrase claire."""
    q = f"information manquante ({e.args[0]})" if isinstance(e, KeyError) and e.args else clair(str(e) or type(e).__name__)
    return JSONResponse({"detail": f"MapGab n'a pas pu terminer cette action : {q}"}, 500)


def _f(x):
    return None if x is None else round(float(x), 2)


@app.on_event("startup")
def _demarrage():
    S.log("MapGab démarré — tout fonctionne en local", "ok")
    PH.ecarter(FICHIERS, lambda t: S.log(t, "info"))
    biblio.Surveillant(lambda t: S.log(t, "biblio")).start()
    # MapGab démarre VIERGE : aucune carto n'est rouverte, c'est toi qui glisses ou choisis le fichier.
    # (Seule exception : une relance d'essai demandée explicitement dans bibliotheque/a_relancer.json, une fois.)
    if RELANCE_F.exists():
        threading.Thread(target=_rouvrir_dernier, daemon=True).start()
    else:
        S.log("Prêt : glisse une carto (ou choisis-la en haut) quand tu en as besoin", "ok")
    def plus_tard(f, s):
        threading.Timer(s, f).start()
    from . import PORTABLE, maj
    try:                                        # modifications non enregistrées : copiées au fur et à mesure, proposées au démarrage
        SECOURS.demarrer()
        a = SECOURS.attente()
        if a:
            S.log(f"{a['modifs']} modification(s) non enregistrée(s) retrouvée(s) sur {a['nom']} ({a['date']}) : à reprendre ou "
                  "à oublier dans l'onglet Fichier", "attention")
    except Exception as e:  # noqa — jamais bloquant
        S.log(f"Reprise des modifications indisponible : {e}", "attention")
    threading.Thread(target=SECOURS.boucle, daemon=True).start()
    if maj.SOURCE.exists() and not PORTABLE:    # poste source : mémoire copiée chaque jour sur un autre disque
        surete.veilleur(lambda t: S.log(t, "biblio"),
                        occupe=lambda: bool([t for t in PG.liste() if not t["fini"]]) or getattr(DIAG, "fichier", None))
    threading.Thread(target=_preparer_universel, daemon=True).start()
    if not MOBILE:
        threading.Thread(target=_extraction, daemon=True).start()
    if not MOBILE:                          # téléphone : aucun modèle d'IA n'y est téléchargé ni supprimé
        plus_tard(_preparer_ia, 30)
    if MOBILE:
        from . import replique
        if replique.installee():
            replique.au_demarrage()
    if MOBILE:                              # téléphone : ni VM, ni voix à installer ; les logs reçus sont analysés comme sur le PC
        _surveiller_logs()
        from . import maj_mobile
        maj_mobile.veiller(lambda t, type_="info": S.log(t, type_))
        from . import communaute as CM
        threading.Thread(target=CM.partage_mobile, args=(S.log,), daemon=True).start()
        return
    LM.demarrer_pc(lambda t, type_="diag": S.log(t, type_))
    if PORTABLE:                            # clé USB : rien n'est installé ni modifié sur l'ordinateur hôte
        S.log("MapGab portable : VM WinOLS / ECM, installation de voix et de Tesseract désactivées", "ok")
        return
    plus_tard(_preparer_voix, 45)
    plus_tard(_verifier_ocr, 60)
    plus_tard(_detecter_vms, 90)
    plus_tard(_verifier_tout, 120)
    ia.surveiller_telephone(lambda t: S.log(t, "ia"))
    plus_tard(lambda: ia.resumer_echanges(lambda t: S.log(t, "ia")), 150)   # échanges de la dernière fois → mémoire
    PG.a_la_fin = _fin_de_mission
    _surveiller_logs()
    from . import empreintes as EM
    EM.veilleur(lambda t: S.log(t, "biblio"), _tache_empreintes)
    threading.Thread(target=synchro_formes, daemon=True).start()
    threading.Thread(target=synchro_logs, daemon=True).start()
    from . import communaute as CM               # poste source : savoir partagé reconstruit et publié tout seul
    CM.veilleur(lambda t: S.log(t, "biblio"),
                occupe=lambda: bool([t for t in PG.liste() if not t["fini"]]) or getattr(DIAG, "fichier", None))
    from . import catalogue as CA
    CA.au_demarrage(lambda t: S.log(t, "biblio"), _tache_catalogue)


def _extraction():
    try:
        from . import extraction_apprentissage
        extraction_apprentissage.lancer(lambda t: S.log(t, "biblio"))
    except Exception as e:  # noqa
        S.log(f"Apprentissage des définitions : {e}", "attention")


def _preparer_universel():
    """Base universelle (toutes marques) : prête en arrière-plan, puis apprend les définitions déjà rangées."""
    U.preparer(lambda t: S.log(t, "biblio"))
    if biblio._memoire_du_pc():                 # téléphone avec la mémoire du PC : les définitions y sont déjà
        return
    n = U.apprendre_dossier(DEFINITIONS, lambda t: S.log(t, "biblio"))
    if n:
        S.log(f"Base universelle : {n} logiciel(s) appris depuis « fichiers/definitions »", "biblio")
    U.reprise_bibliotheque(lambda t: S.log(t, "biblio"))
    try:                                        # la même base pour tout le monde
        from . import definitions_libres
        definitions_libres.completer(lambda t: S.log(t, "biblio"))
    except Exception as e:  # noqa
        S.log(f"Définitions libres : {e}", "attention")


def _charger_universel():
    """Aucune définition locale : on cherche dans la base universelle (735 logiciels toutes marques et tout ce
    que MapGab a appris). Appliquée d'office si elle correspond (identifiant interne, n° logiciel ou structure)."""
    try:
        cs, nom, roles = U.definition(S.base, lambda t: S.log(t, "attention"))
    except Exception as e:  # noqa
        S.log(f"Base universelle : {e}", "attention")
        return 0
    if len(cs) < 5:
        return 0
    with S.verrou:
        S.defs, S.def_nom, S._cartes = cs, nom, None
        S.roles_universel = roles
    lim = sum(1 for c in cs if getattr(c, "limiteur", False))
    if S.ident and str(S.ident.get("verdict", "")).startswith("Inconnu"):
        S.ident["verdict"] = nom.replace("Base universelle : ", "") + " (définition reconnue)"
    S.log(f"{nom} : {len(cs)} cartes nommées avec unités ({lim} limiteurs). Confiance {cs[0].confiance:.0%} "
          "— à confirmer avec WinOLS / ECM avant d'écrire.", "ok")
    return len(cs)


def _verifier_tout():
    """Au démarrage, sans rien ouvrir ni lancer : tout ce qu'il faut pour analyser la prochaine carto est-il prêt ?
    (VM WinOLS et ECM trouvées, leurs disques présents, VNC réglé, VMware, WinOLS démo, dossier partagé)."""
    from . import vmwinols, ecm
    ok, pb = [], []
    try:                                               # WinOLS / ECM Titanium sur le PC ou en VM : chemins réglés seuls
        from . import logiciels
        logiciels.detecter(log=lambda t: S.log(t, "biblio"))
    except Exception as e:  # noqa
        S.log(f"Recherche des logiciels (WinOLS, ECM) impossible : {e}", "attention")
    try:
        from . import chemins
        if not chemins.trouver("vmrun") and (vmwinols.vmx() or ecm.trouver_vmx()):
            pb.append("VMware (vmrun) introuvable : indique son chemin dans l'onglet Bibliothèque")

        def disques(vmx):
            d = Path(vmx).parent
            txt = Path(vmx).read_text(encoding="utf-8", errors="ignore")
            noms = re.findall(r'^\w+:\d+\.fileName\s*=\s*"([^"]+\.vmdk)"', txt, re.M)
            return [n for n in noms if not (d / n).exists() and not Path(n).exists()]

        for nom, x, port in (("VM WinOLS", vmwinols.vmx(), vmwinols.vnc_vmware()),
                             ("VM ECM Titanium", ecm.trouver_vmx(), None)):
            if not x:
                continue                                   # pas de VM VMware de ce type sur ce PC : rien à régler
            if not Path(x).exists():
                pb.append(f"{nom} introuvable (disque débranché ?)")
                continue
            manque = disques(x)
            if manque:
                pb.append(f"{nom} : disque virtuel absent ({manque[0]}) — disque externe débranché ?")
                continue
            if nom == "VM ECM Titanium":
                port = ecm._vnc_vmx(x)[0]
                if not port and not ecm._allumee(x):          # VM arrêtée ou en veille : on règle le VNC tout de suite
                    port = ecm._regler_vnc_vmx(x, lambda t: S.log(t, "biblio"))
            ok.append(f"{nom}" + (f" (VNC {port})" if port else " (sans VNC : ouverte en fenêtre)"))
        from . import vbox
        for nom, vm in (("VM WinOLS", vmwinols.vm() if (vmwinols.vm() or {}).get("type") == "virtualbox" else None),
                        ("VM ECM Titanium", None if ecm.trouver_vmx() else ecm.trouver_vbox())):
            if not vm:
                continue
            if not vbox.dispo():
                pb.append(f"{nom} (VirtualBox) : VirtualBox introuvable — indique VBoxManage.exe dans l'onglet Bibliothèque")
            elif not vbox.info(vm):
                pb.append(f"{nom} (VirtualBox) introuvable (disque débranché ?)")
            else:
                ok.append(f"{nom} (VirtualBox, pilotée sans fenêtre)")
        if winols_reglages().get("auto") and _exe_demo():
            ok.append("WinOLS démo")
        ECHANGE_VM = Path(__file__).resolve().parent.parent / "echange_vm"
        ECHANGE_VM.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # noqa
        pb.append(f"vérification incomplète ({e})")
    if pb:
        S.log("Vérification : à régler — " + " ; ".join(pb) + (" | prêt : " + ", ".join(ok) if ok else ""), "attention")
        annoncer("Attention, un élément n'est pas prêt : " + pb[0])
    elif ok:
        S.log("Vérification : tout est prêt (" + ", ".join(ok) + "). Glisse ta carto quand tu veux.", "ok")
    else:
        S.log("Vérification : tout est prêt. Pas de WinOLS ni d'ECM Titanium sur ce PC : MapGab identifie les cartes "
              "seul (bibliothèque, base de la communauté, logs). Glisse ta carto quand tu veux.", "ok")


@app.post("/api/vm/winols/restaurer")
def api_vm_winols_restaurer():
    """Remise à zéro de la VM WinOLS : état actuel copié sur E:, puis état d'origine remis."""
    from . import vmwinols

    def travail():
        with _verrou_ecran:
            try:
                with PG.Tache("Remise à zéro de la VM WinOLS", total=1, type_="recherche") as tw:
                    vmwinols.restaurer_origine(log=lambda t: S.log(t, "ok"), tache=tw)
                annoncer("La remise à zéro de la VM WinOLS est terminée.")
            except Exception as e:  # noqa
                S.log(f"Remise à zéro de la VM WinOLS impossible : {e}", "danger")
    threading.Thread(target=travail, daemon=True).start()
    return {"lance": True}


# ---------------------------------------------------------------- voyants des VM (vert / orange / rouge)
@app.get("/api/echange")
def api_echange():
    """Dossier d'échange unique (carto.bin lu par WinOLS et ECM, en VM ou sur le PC)."""
    from . import echange
    d = echange.dossier()
    return {"dossier": str(d), "dans_vm_winols": "Shared Folders › " + " › ".join(echange.chemin_vm()) + " › carto.bin",
            "dans_vm_ecm": "Shared Folders › MapGab › carto.bin", "carto_presente": (d / echange.NOM).exists()}


@app.get("/api/communaute/catalogue")
def api_catalogue(q: str = ""):
    """Catalogue partagé : index complet (marque › modèle › moteur › calculateur) ou recherche."""
    from . import catalogue_commun as CC
    return {"resultats": CC.chercher(q)} if q else CC.index()


@app.post("/api/ia/prechauffer")
def api_ia_prechauffer():
    """Onglet Assistant ouvert : l'IA est chargée en mémoire tout de suite (sauf pendant le pilotage d'une VM)."""
    if not _verrou_ecran.locked():
        threading.Thread(target=ia.prechauffer, daemon=True).start()
    return {"ok": True}


@app.get("/api/vms")
def api_vms():
    from . import vms
    r = vms.etat()
    return {"vms": r, "pilotage": _verrou_ecran.locked()}


@app.post("/api/vms/{vm_id}/{action}")
def api_vms_action(vm_id: str, action: str):
    """Mise en veille ou arrêt d'une VM à la demande (ex. pour laisser toute la mémoire à l'IA)."""
    from . import vms
    if action not in ("veille", "eteindre") or vm_id not in ("winols", "ecm"):
        return JSONResponse({"erreur": "action inconnue"}, status_code=400)
    if not _verrou_ecran.acquire(blocking=False):
        return JSONResponse({"erreur": "MapGab pilote une VM en ce moment : attends la fin du relevé"}, status_code=409)

    def travail():
        try:
            f = vms.veille if action == "veille" else vms.eteindre
            f(vm_id, log=lambda t: S.log(t, "ok"))
        except Exception as e:  # noqa
            S.log(f"VM : {action} impossible ({e})", "attention")
        finally:
            _verrou_ecran.release()
    threading.Thread(target=travail, daemon=True).start()
    return {"lance": True}


# ---------------------------------------------------------------- mode guidé de la VM WinOLS
@app.post("/api/guide_vm/demarrer")
def api_guide_vm_demarrer(p: dict = None):
    """Démarre la VM WinOLS en mode guidé : MapGab n'agit plus seul, il attend les actions une par une."""
    from . import guide_vm as G
    if G.ETAT["actif"]:
        return {"deja": True, "message": G.ETAT["message"]}
    if not _verrou_ecran.acquire(blocking=False):
        return JSONResponse({"erreur": "WinOLS ou ECM est déjà en cours de pilotage"}, status_code=409)
    chemin = (p or {}).get("chemin")

    def travail():
        try:
            G.demarrer(chemin, log=lambda t: S.log("Mode guidé : " + t, "biblio"))
        except Exception as e:  # noqa
            G.ETAT["message"] = f"erreur : {e}"
            S.log(f"Mode guidé VM WinOLS impossible : {e}", "attention")
            G.ETAT["actif"] = False
            _verrou_ecran.release()
    threading.Thread(target=travail, daemon=True).start()
    return {"lance": True}


@app.get("/api/guide_vm/etat")
def api_guide_vm_etat():
    from . import guide_vm as G
    return {"actif": G.ETAT["actif"], "pret": G.ETAT["e"] is not None, "message": G.ETAT["message"],
            "journal": G.ETAT["journal"][-30:], "etapes": G.ETAT["etapes"]}


@app.get("/api/guide_vm/ecran")
def api_guide_vm_ecran():
    from . import guide_vm as G
    return G.ecran()


@app.get("/api/guide_vm/ecran.jpg")
def api_guide_vm_ecran_jpg(x0: int = 0, y0: int = 0, x1: int = 0, y1: int = 0, z: float = 1.0):
    """Dernière capture du mode guidé (pleine taille), ou une zone agrandie (x0,y0,x1,y1, zoom z)."""
    from . import guide_vm as G
    from PIL import Image
    import io
    from fastapi.responses import Response
    im = Image.open(G.CAPTURE)
    if x1 > x0 and y1 > y0:
        im = im.crop((x0, y0, x1, y1))
    if z != 1.0:
        im = im.resize((int(im.width * z), int(im.height * z)), Image.NEAREST)
    b = io.BytesIO()
    im.convert("RGB").save(b, "JPEG", quality=92)
    return Response(b.getvalue(), media_type="image/jpeg")


@app.post("/api/guide_vm/action")
def api_guide_vm_action(a: dict):
    from . import guide_vm as G
    return G.action(a)


@app.post("/api/guide_vm/annuler_derniere")
def api_guide_vm_annuler():
    from . import guide_vm as G
    return G.annuler_derniere()


@app.post("/api/guide_vm/enregistrer")
def api_guide_vm_enregistrer(p: dict = None):
    from . import guide_vm as G
    return G.enregistrer((p or {}).get("nom", "import_winols"))


@app.post("/api/guide_vm/arreter")
def api_guide_vm_arreter():
    from . import guide_vm as G
    try:
        return G.arreter(log=lambda t: S.log("Mode guidé : " + t, "biblio"))
    finally:
        if _verrou_ecran.locked():
            _verrou_ecran.release()


def _detecter_vms():
    from . import vmwinols
    try:
        r = vmwinols.detecter()
        vmwinols.raccourcis()
        if vmwinols.besoin_sauvegarde():
            with PG.Tache("Sauvegarde de la VM WinOLS", total=1, type_="recherche") as tw:
                vmwinols.sauvegarder(log=lambda t: S.log(t, "ok"), tache=tw)
            annoncer("La sauvegarde de la VM WinOLS est terminée.")
        vmwinols.preparer_vnc()
        if vmwinols.fenetre():
            vmwinols.partage(lambda t: S.log(t, "biblio"))
        w = r.get("winols")
        S.log(f"VM WinOLS trouvée : {w['nom']} ({w['type']})" if w else
              f"VM WinOLS non trouvée parmi {len(r['vms'])} VM", "ok" if w else "attention")
    except Exception as e:  # noqa
        S.log(f"Détection des VM impossible ({str(e) or type(e).__name__})", "attention")


def _verifier_ocr():
    from . import ocr
    with PG.Tache("Vérification de la lecture d'écran (WinOLS / ECM)", type_="analyse"):
        ocr.AVERTIR = lambda t: S.log("⚠ " + t, "attention")
        m = ocr.verifier(log=lambda t: S.log(t, "biblio"))
    S.log(f"Lecture d'écran prête : {m}" if m else "Lecture d'écran indisponible : le pilotage de WinOLS et ECM ne marchera pas",
          "ok" if m else "attention")


def _fin_de_mission(t):
    """Chaque travail long (plus de 30 s) terminé est annoncé à voix haute. La reconnaissance d'un fichier glissé
    (WinOLS + ECM) a sa propre annonce, à la toute fin."""
    if biblio.PAUSE.is_set() or getattr(t, "silencieux", False) or t.nom.startswith(("WinOLS", "ECM", "Ouverture")):
        return
    noms = {"Bibliothèque": "l'apprentissage de la bibliothèque", "Identification par log": "l'analyse du log",
            "Analyse du log": "l'analyse du log", "Transfert": "le transfert de définition",
            "Assistant IA : choix": "l'installation du modèle d'intelligence artificielle", "Protocole constructeur": "la recherche du protocole constructeur"}
    quoi = next((v for k, v in noms.items() if t.nom.startswith(k)), t.nom.split(":")[0].lower())
    annoncer(f"MapGab a terminé {quoi}.")


def _preparer_voix():
    """Voix naturelle (Piper) téléchargée une fois, puis voix Windows de secours."""
    try:
        from . import voix
        cle = voix.reglages()["voix"]
        if cle in voix.VOIX and voix.VOIX[cle][1]:
            if voix.installee(cle) or voix.installer(cle, log=lambda t: S.log(t, "ok")):
                S.log(f"Voix des annonces : {voix.VOIX[cle][0].split(' —')[0]} (voix naturelle)", "ok")
                return                      # la voix Windows ne sert qu'en secours : rien d'autre à préparer
    except Exception as e:  # noqa
        S.log(f"Voix naturelle : {e}", "attention")
    import subprocess
    script = Path(__file__).resolve().parent / "outils" / "voix.ps1"
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                           capture_output=True, text=True, timeout=900,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        lignes = (r.stdout or "").strip().splitlines()
        res = lignes[-1] if lignes else ""
        if res.startswith("ok:"):
            S.log(f"Voix des annonces : {res[3:]}", "ok")
        else:
            S.log("Voix française féminine non disponible : les annonces utiliseront la voix par défaut", "attention")
    except Exception as e:  # noqa
        S.log(f"Préparation de la voix impossible : {e}", "attention")


def _rouvrir_dernier():
    try:
        nom = json.loads(SESSION_F.read_text(encoding="utf-8")).get("dernier")
    except Exception:  # noqa
        return
    if nom and _chemin(nom).exists() and S.base is None:
        S.log(f"Réouverture du dernier fichier : {nom}", "ok")
        try:
            with PG.Tache(f"Ouverture de {nom}", total=6) as t:
                _ouvrir(Ouvrir(nom=nom), t, auto=False)    # sans relancer WinOLS / ECM à chaque redémarrage
        except Exception as e:  # noqa
            S.log(f"Réouverture impossible : {e}", "attention")
            return
        _relance_demandee()


RELANCE_F = Path(__file__).resolve().parent.parent / "bibliotheque" / "a_relancer.json"


def _relance_demandee():
    """Demande ponctuelle déposée dans bibliotheque/a_relancer.json (ex. {"ecm": true}) : après la réouverture,
    MapGab relance l'analyse demandée une seule fois, puis efface la demande."""
    try:
        d = json.loads(RELANCE_F.read_text(encoding="utf-8"))
        RELANCE_F.unlink()
    except Exception:  # noqa
        return
    quoi = next((k for k in ("tout", "ecm", "winols", "winols_demo") if d.get(k)), None)
    if quoi and S.base is not None:
        S.log(f"Relance demandée : analyse {quoi.replace('_', ' ')}", "biblio")
        try:
            _ia_lancer(quoi, forcer=bool(d.get("forcer", True)))
        except Exception as e:  # noqa
            S.log(f"Relance impossible : {e}", "attention")


def _preparer_ia():
    with PG.Tache("Assistant IA : choix et installation du modèle", type_="ia") as t:
        ia.preparer(log=t.journal(lambda x: S.log(x, "ia"), plus=0), tache=t)


# ---------- fichiers ----------
@app.get("/api/etat")
def etat():
    liste = lambda d: sorted((p.name for p in d.iterdir() if p.is_file() and not p.name.startswith(".")
                              and not p.name.endswith(".json") and p.suffix.lower() not in DF.EXT_DEF
                              and p.suffix.lower() not in PH.EXT), key=str.lower)
    ori, mod = liste(ORIGINE), liste(MODIFIEES)
    return {"fichiers": ori + mod, "origine": ori, "modifiees": mod,
            "dossier_ouvert": _chemin(S.nom).parent.name if S.nom else None,
            "definition": S.def_nom, "format": S.fmt,
            "ouvert": S.nom, "modifs": len(S.journal), "ia": ia.disponible(), "modele": ia.modele_affiche(),
            "biblio": {k: biblio.etat[k] for k in ("en_cours", "message", "fichiers", "paires", "cartes", "dernier")}}


@app.post("/api/importer")
async def importer(f: UploadFile = File(...)):
    nom = Path(f.filename).name
    debut = f.file.read(16)
    f.file.seek(0)
    if PH.est_photo(nom, debut):
        raise HTTPException(400, PH.REFUS.format(nom))
    dst = _chemin(nom) if _chemin(nom).exists() else _dossier_pour(nom) / nom
    with open(dst, "wb") as o:
        shutil.copyfileobj(f.file, o)
    S.log(f"Fichier importé dans « {dst.parent.name} » : {dst.name}", "ok")
    if dst.suffix.lower() in U.EXT:
        threading.Thread(target=U.apprendre_definition, args=(dst, lambda t: S.log(t, "biblio")), daemon=True).start()
    est_def = dst.suffix.lower() in DF.EXT_DEF
    if est_def and S.base is not None:
        n, erreur = 0, ""
        try:
            n = appliquer_definition(Definition(nom=dst.name))["cartes"]
        except HTTPException as e:
            erreur = str(e.detail)
            S.log(erreur, "attention")
        except Exception as e:  # noqa — fichier abîmé ou format non lu
            erreur = f"Définition illisible : {e}"
            S.log(erreur, "attention")
        return {"nom": dst.name, "definition": True, "etat": S.def_etat if n else "non", "cartes": n, "erreur": erreur,
                "bilan": _bilan()}
    return {"nom": dst.name, "definition": est_def}


class Ouvrir(BaseModel):
    nom: str


class Deplacer(BaseModel):
    nom: str
    vers: str


@app.post("/api/fichier/deplacer")
def fichier_deplacer(d: Deplacer):
    if d.vers not in ("origine", "modifiees"):
        raise HTTPException(400, "Destination : origine ou modifiees")
    if not _chemin(d.nom).exists():
        raise HTTPException(404, "Fichier introuvable")
    p = deplacer_fichier(d.nom, d.vers)
    S.log(f"{p.name} rangé dans « {d.vers} »", "ok")
    return {"ok": True}


@app.post("/api/ouvrir")
def ouvrir(o: Ouvrir):
    biblio.PAUSE.set()            # l'apprentissage de fond s'arrête dès qu'un fichier est glissé
    try:
        with PG.Tache(f"Ouverture de {Path(o.nom).name}", total=6) as t:
            r = _ouvrir(o, t)
        AUTO["resultat"] = None
        AUTO["version"] += 1
        threading.Timer(2, auto_expertise, args=("ouverture",)).start()   # première expertise tout de suite
        return r
    except Exception:
        biblio.PAUSE.clear()       # échec : l'apprentissage reprend (sinon c'est la fin des recherches qui le relance)
        raise


SESSION_F = Path(__file__).resolve().parent.parent / "bibliotheque" / "session.json"


@app.post("/api/fermer")
def fermer(ouverture: bool = False):
    """Retire la carto de l'écran : l'emplacement redevient vide. Les fichiers ne sont pas touchés, et des modifications non
    enregistrées restent à reprendre dans l'onglet Fichier. `ouverture` : MapGab mobile vient d'être ouvert, il démarre vierge."""
    from .maj_mobile import travail_en_cours
    if S.base is None:
        return {"ok": True, "gardees": False}
    pris = ("Arrête d'abord le log en cours" if DIAG.fichier else "WinOLS ou ECM travaille sur cette carto : attends la fin"
            if _verrou_ecran.locked() else f"Attends la fin de « {travail_en_cours()} »" if travail_en_cours() else "")
    if pris:
        if ouverture:
            return {"ok": False, "gardees": False}
        raise HTTPException(409, pris)
    try:
        gardees = SECOURS.garder()
    except ValueError as e:
        if ouverture:
            return {"ok": False, "gardees": False}
        raise HTTPException(409, str(e))
    nom = S.nom
    with S.verrou:                                  # même état qu'au démarrage ; seul le journal affiché est gardé
        neuf = {k: v for k, v in Session().__dict__.items() if k not in ("verrou", "evts", "n")}
        for k in [k for k in S.__dict__ if k not in neuf and k not in ("verrou", "evts", "n")]:
            delattr(S, k)
        S.__dict__.update(neuf)
    AUTO["resultat"] = None
    AUTO["version"] += 1
    try:
        SESSION_F.write_text(json.dumps({"dernier": None}), encoding="utf-8")
    except OSError:
        pass
    S.log(f"{nom} retiré de l'écran" + (" : ses modifications non enregistrées sont à reprendre dans l'onglet Fichier" if gardees else ""), "ok")
    return {"ok": True, "gardees": gardees}


@app.get("/api/brouillon")
def brouillon():
    """Modifications non enregistrées laissées par la dernière séance (plantage, coupure, fenêtre fermée)."""
    return SECOURS.attente() or {}


@app.post("/api/brouillon/oublier")
def brouillon_oublier():
    SECOURS.oublier()
    return {"ok": True}


@app.post("/api/brouillon/reprendre")
def brouillon_reprendre():
    a = SECOURS.attente()
    if not a:
        raise HTTPException(400, "Plus rien à reprendre")
    if S.base is not None and len(S.journal) > S.n_enregistre:
        raise HTTPException(400, "Enregistre ou annule d'abord les modifications en cours")
    with PG.Tache(f"Ouverture de {a['nom']}", total=6) as t:
        r = _ouvrir(Ouvrir(nom=a["nom"]), t, auto=False)       # sans relancer WinOLS / ECM ni l'expertise
    try:
        n = SECOURS.reprendre()
    except ValueError as e:
        raise HTTPException(400, str(e))
    S.log(f"{n} modification(s) reprise(s) sur {a['nom']}. Vérifie-les, puis enregistre", "ok")
    return r


def _ouvrir(o, t, auto=True):
    p = _chemin(o.nom)
    if not p.exists():
        raise HTTPException(404, "Fichier introuvable")
    try:
        SESSION_F.write_text(json.dumps({"dernier": p.name}), encoding="utf-8")
    except Exception:  # noqa
        pass
    t.avance(0, "Lecture et décodage du fichier")
    with S.verrou:
        img, S.base_img, S.fmt = formats.lire(p)
        S.nom, S.base = p.name, img
        S.travail, S.journal, S._cartes, S.n_enregistre = bytearray(S.base), [], None, 0
        S.stage_applique, S.n_stage = None, 0
        S.ident = detect.identifier(str(p), img)
        S.ident["universel"] = U.identifier(img)
        S.roles_universel = {}
        S.sw, S.profil = P.charger(S.base)
        S.defs, S.def_nom, S.def_etat, S.def_brute = [], None, "", None
    _vehicule(p, internet=False)
    if S.fmt != "brut":
        S.log(f"{p.name} : format {S.fmt.upper()} décodé (image {len(img) // 1024} Ko, base {S.base_img:#x})", "ok")
    S.log(f"Ouverture de {p.name} : {S.ident['verdict']}, logiciel {S.sw or '?'}", "ok")
    try:
        from . import familles as FA
        tf = FA.resume(" ".join(filter(None, [S.ident.get("verdict", ""), (S.ident.get("universel") or {}).get("famille", "")])))
        if tf:
            S.log(tf, "biblio")
    except Exception:  # noqa
        pass
    ch = S.ident.get("chiffrement") or {}
    if ch.get("statut") == "crypte":
        S.log("⛔ " + ch["message"], "danger")
        annoncer("Ce fichier est crypté ou compressé. Je ne peux pas y lire de cartes : refais la lecture en clair.")
    elif ch.get("statut") == "partiel":
        S.log("⚠ " + ch["message"], "attention")
    tu = U.texte_identite(S.ident.get("universel"))
    if tu:
        S.log(f"Base universelle : {tu}", "biblio")
        if S.ident["verdict"].startswith("Inconnu") and S.ident["universel"].get("famille"):
            S.ident["verdict"] = tu + " (base universelle)"
    for txt, ty in U.controles(img, S.ident.get("universel")):
        S.log(txt, ty)
    if S.fmt == "brut":
        from . import expertise as EX
        integ = EX.integrite(S.base)
        if not integ["ok"]:
            S.log("⛔ FICHIER SUSPECT, ne pas l'écrire : " + " ; ".join(integ["problemes"]), "danger")
            annoncer("Attention, ce fichier semble abîmé. Ne l'écris pas dans la voiture.")
    t.avance(etape="Recherche d'une définition (A2L, DAMOS, XDF…)")
    if not _charger_definition():
        _charger_universel()
    t.avance(etape="Recherche des cartes dans le fichier")
    if auto:
        threading.Thread(target=_recherches_auto, args=(p,), daemon=True).start()
    S.log(f"{len(S.cartes)} cartes détectées. Profil : {S.profil['nom']}")
    t.avance(etape="Reconnaissance par la bibliothèque")
    if not P.manquants(S.profil):
        biblio.apprendre_profil(S.base, S.profil, "profil")      # le profil connu enrichit la reconnaissance
    S.reco = biblio.reconnaitre(S.base, [c for c in S.cartes if not isinstance(c, DF.CarteDef)])
    _completer_communaute()
    for c in S.defs:   # les cartes décrites donnent leur rôle directement
        r = _role_def(c)
        if r:
            S.reco[c.offset] = {"nom": c.nom, "role": r, "confiance": 1.0, "source": S.def_nom, "exemple": ""}
        elif c.offset in (getattr(S, "roles_universel", None) or {}):
            S.reco[c.offset] = {"nom": c.nom, "role": S.roles_universel[c.offset], "confiance": 0.7,
                                "source": "base universelle (rôle déduit du nom)", "exemple": ""}
    # cartes trouvées automatiquement et reconnues par leur forme (règles VAGEDCSuite EDC15/16/17)
    try:
        noms_u = U.nommer_auto(S.base, S.ident.get("universel"))
        n_u = 0
        for c in S.cartes:
            if isinstance(c, DF.CarteDef) or c.offset in S.reco:
                continue
            u = noms_u.get(c.data_offset)
            if u:
                if not c.nom:
                    c.nom = u["nom"]
                S.reco[c.offset] = {"nom": u["nom"], "role": __import__("mapgab.reconnaissance", fromlist=["x"])
                                    .role_depuis_nom(u["nom"]) or "", "confiance": 0.6,
                                    "source": "forme (règles VAGEDCSuite)", "exemple": ""}
                n_u += 1
        if n_u:
            S.log(f"Base universelle : {n_u} carte(s) nommée(s) d'après leur forme (taille et axes)", "biblio")
    except Exception as e:  # noqa
        S.log(f"Nommage par la forme impossible : {e}", "attention")
    _formes_ouverture()
    _nommer_structure()
    _verifier_pistes()
    _logs_communaute_ouverture()
    _ecarter_suppositions()
    S.freq = biblio.frequence_modif(S.cartes)
    if S.reco:
        S.log(f"Reconnaissance : {len(S.reco)} cartes identifiées grâce à la bibliothèque", "biblio")
    manque = P.manquants(S.profil)
    if manque and S.reco:
        n = __import__("mapgab.reconnaissance", fromlist=["x"]).profil_auto(S.reco, S.profil)
        if n:
            S.log(f"Profil complété automatiquement : {n} rôle(s) reconnus — vérifie-les dans l'onglet Profil", "attention")
        manque = P.manquants(S.profil)
    if manque:
        S.log("Profil incomplet pour le banc virtuel : assigne les cartes dans l'onglet Profil", "attention")
    try:
        from . import identlog
        ident_manque = [r for r in identlog.STAGES_ROLES["2"] if r not in _roles_ok() | _absents()]
        if ident_manque:
            S.log(f"Définition incomplète : {len(ident_manque)} carte(s) de stage non identifiée(s). L'onglet Identification "
                  "te propose des logs guidés (arrêt automatique) pour les trouver avec certitude.", "attention")
    except Exception:  # noqa
        pass
    t.avance(etape="Vérification des informations manquantes")
    S.log("Cartes : " + _bilan()["texte"], "ok")
    _pack_ouverture()
    threading.Thread(target=_detecter_niveau_auto, daemon=True).start()   # stage 1, 2, 3, 4 ou origine ?
    _preparer_plan_log()
    return {"identification": S.ident, "profil": S.profil["nom"], "manquants": manque, "nb_cartes": len(S.cartes),
            "definition": S.def_nom, "nb_decrites": len(S.defs), "format": S.fmt, "plan_log": S.plan_log}


def _role_def(c):
    """Rôle d'une carte décrite : dit par nos map packs partagés, sinon déduit de son nom."""
    from . import reconnaissance as RC
    return getattr(c, "role_mg", None) or RC.role_depuis_nom(c.nom)


def _noms():
    """{offset: nom, niveau (sûr / probable), raison…} du fichier ouvert, recalculé seulement si quelque chose a changé."""
    from . import nommage as N
    cle = (id(S.base), id(S.defs), S.def_etat, json.dumps((S.profil or {}).get("cartes", {}), sort_keys=True, default=str),
           hash(tuple(sorted((o, str(r.get("nom")), str(r.get("source"))) for o, r in S.reco.items()))))
    if S._noms_cle != cle:
        S._noms = N.nommer(S.base, S.seules, S.profil, S.reco, S.defs, S.def_etat, S.def_nom or "",
                           bool(S.sw) and S.sw in P.PROFILS_INTEGRES)
        S._noms_cle = cle
    return S._noms


def _nommer_structure():
    """Noms trouvés par la structure du calculateur. Ne remplace jamais un log, une définition ou un profil ; remplace les
    suppositions « par la forme », qui se trompent plus souvent."""
    from . import nommage as N
    try:
        st = N.structure(S.base, S.seules, S.reco)
        if not st:
            return
        par = {c.offset: c for c in S.cartes if not isinstance(c, DF.CarteDef)}
        prouve = lambda r: r.get("source") == "log" or bool(S.defs and r.get("source") == S.def_nom)
        roles = {N.TYPES[x["type"]][4] for x in st.values()} - {None}
        for off, r in list(S.reco.items()):              # même fonction supposée ailleurs que là où elle est : fausse piste
            if off not in st and not prouve(r) and (str(r.get("source", "")).startswith("forme") or r.get("role") in roles
                                                   or "(variante)" in str(r.get("nom"))):
                if off in par and par[off].nom == r.get("nom"):
                    par[off].nom = f"CARTE_{off:06X}"
                del S.reco[off]
        for off, x in st.items():
            ex = S.reco.get(off, {})
            if off not in par or prouve(ex):
                continue
            nom, role = N.libelle(x["type"], x["rang"], x["sur"]), N.TYPES[x["type"]][4] or ""
            # paire turbo ou rail : la dernière est celle de la conduite normale, les autres servent à la régénération
            conf = (.97 if x["niveau"] == N.SUR else .75) + (.01 if x["rang"] == x["sur"] > 1 else 0)
            S.reco[off] = {"nom": nom, "role": role, "confiance": round(conf, 2), "source": f"structure ({x['niveau']})", "exemple": ""}
            par[off].nom = nom
    except Exception as e:  # noqa — jamais bloquant
        S.log(f"Nommage par la structure impossible : {e}", "attention")


def _verifier_pistes():
    """Un nom de la bibliothèque que le contenu de la carte contredit perd son rôle : il ne servira pas à un stage."""
    from . import nommage as N, pistes as PI
    try:
        par, n = {c.offset: c for c in S.cartes if not isinstance(c, DF.CarteDef)}, 0
        for off, r in S.reco.items():
            if r.get("role") and off in par and r.get("nom") and PI.SOURCES.match(str(r.get("source", ""))) and "log" not in str(r["source"]):
                if PI.lire(r["nom"], N._F(par[off], S.base))[1] in (PI.ECARTEE, PI.CORRIGEE, PI.NEUTRE):
                    r["role"] = ""
                    n += 1
        if n:
            S.log(f"Bibliothèque : {n} nom(s) contredit(s) par le contenu de la carte, non utilisé(s) pour les stages", "biblio")
    except Exception as e:  # noqa — jamais bloquant
        S.log(f"Vérification des pistes impossible : {e}", "attention")


def _pack_ouverture():
    """Carto reconnue par sa structure : la liste des cartes (jamais le fichier) rejoint les map packs partagés."""
    from . import packs as PK, contributions as CB, maj
    try:
        l = PK.cartes_partageables(S.base, S.seules)
        if S.sw and len(l) >= PK.MINI:
            CB.noter_structure(S.sw, _famille_ouverte(), l)
            if maj.SOURCE.exists():
                PK.ecrire(S.sw, _famille_ouverte() or "EDC16", l, (PK.index().get(S.sw) or {}).get("vehicule", ""))
    except Exception as e:  # noqa — jamais bloquant
        S.log(f"Map pack partagé non préparé : {e}", "attention")


def _bilan():
    from . import nommage as N
    return {**N.bilan(_noms(), _roles_ok()), "definition": S.def_nom, "etat": S.def_etat}


@app.get("/api/reconnaissance")
def reconnaissance_bilan():
    S.exige()
    return _bilan()


def _charger_definition(chemin=None):
    """Cherche (ou applique) un fichier de définition pour le fichier ouvert. Une définition qui tombe de travers sur ce
    fichier n'est pas appliquée ; d'une version proche, seules les cartes qui tombent juste sont gardées."""
    from . import nommage as N
    S.def_refus = ""
    sources = [(chemin, DF.lire_definition(chemin))] if chemin else biblio.definition_pour(S.base, DEFINITIONS)
    for ch, D in sources:
        if not D:
            continue
        if D.get("exclusif") and D["epk"].encode("latin-1", "ignore") not in S.base:     # faite pour un autre logiciel
            if chemin:
                S.def_refus = "non"
                S.log(f"{Path(ch).name} est faite pour un autre logiciel : rien n'est appliqué", "attention")
            continue
        cs, base = DF.instancier(D, S.base, S.base_img, maps.trouver_cartes(S.base, courbes=True) if D["format"] == "CSV" else None)
        etat, total = "", len(cs)
        if len(cs) >= 5:
            epk = str(D.get("epk") or "").strip().encode("latin-1", "ignore")[:40]
            etat, cs = N.concordance(cs, S.seules, len(epk) > 8 and epk in S.base)
        for c in cs:                                      # map pack partagé : le niveau est écrit dans le titre
            m = N.MARQUE.search(c.nom)
            if m:
                c.nom, c.niveau = c.nom[:m.start()], N.PROBABLE if m[1] == "probable" else N.SUR
                c.role_mg = N.role_du_nom(c.nom)
        if len(cs) >= 5:
            with S.verrou:
                S.defs, S.def_nom, S.def_etat, S._cartes = cs, Path(ch).name, etat, None
                S.def_brute = (D, base) if etat != "proche" else None      # constantes (mode éthanol)
            if etat == "proche":
                S.log(f"« {Path(ch).name} » vient d'une version proche : {len(cs)} cartes sur {total} tombent juste, les autres sont "
                      "laissées de côté", "attention")
            S.log(f"Définition {D['format']} « {Path(ch).name} » appliquée : {len(cs)} cartes nommées avec unités", "ok")
            return len(cs)
        if chemin:
            S.def_refus = etat or "non"
            S.log(f"{Path(ch).name} ne correspond pas à ce fichier : rien n'est appliqué", "attention")
    return 0


TRANSFERT_MINI = 40        # % de cartes retrouvées : en dessous, la définition vient d'un logiciel trop éloigné, ses noms se trompent


def _transferer(source_def, auto=False):
    """Transfère une définition apprise (autre logiciel de la même famille) vers le fichier ouvert."""
    from . import reconnaissance as RC
    D = DF.lire_definition(source_def["chemin"])
    A, base_a, _ = formats.lire(source_def["cible"])
    src, _ = DF.instancier(D, A, base_a)
    if not src:
        return None
    nom_ouvert = S.nom
    with PG.Tache(f"Transfert de la définition {source_def['nom']}") as tt:
        res, st = DF.transferer(src, A, S.base, log=tt.journal(lambda t: S.log(t, "biblio")))
    if S.nom != nom_ouvert:      # fichier changé entre-temps
        return None
    if st["places"] < (30 if auto else 5) or auto and st["taux"] < TRANSFERT_MINI:
        S.log(f"Transfert depuis {source_def['nom']} : trop peu de cartes retrouvées ({st['places']}), non appliqué", "attention")
        return st
    with S.verrou:
        S.def_etat = "proche"
        S.defs, S.def_nom, S._cartes = res, f"{source_def['nom']} (transféré : {st['places']} cartes, {st['taux']} %)", None
    for c in res:
        r = _role_def(c)
        if r:
            S.reco[c.offset] = {"nom": c.nom, "role": r, "confiance": c.confiance, "source": "transfert", "exemple": ""}
    if P.manquants(S.profil):
        n = RC.profil_auto(S.reco, S.profil)
        if n:
            S.log(f"Profil complété avec {n} rôle(s) issus du transfert — à vérifier", "attention")
    S.log(f"Définition transférée depuis {source_def['nom']} : {st['places']}/{st['source']} cartes "
          f"({st['identiques']} identiques, {st['par_axes']} par axes, {st['recalibrees']} recalibrées, "
          f"{st['par_decalage']} par voisinage, {st['par_ressemblance']} par ressemblance). Vérifie les cartes à confiance < 90 %.", "ok")
    return st


def _transfert_auto():
    with PG.Tache("Recherche d'une définition voisine (transfert)") as t:
        _transfert_auto_(t)


def _transfert_auto_(t):
    try:
        cands = [d for d in biblio.definitions_disponibles((S.ident or {}).get("verdict", "")) if d["meme_famille"]]
        cands.sort(key=lambda d: (d["taille_image"] != len(S.base), -d["cartes"]))
        for d in cands[:2]:
            if S.defs:
                return
            if pc_fichiers.present(d["cible"]) and pc_fichiers.present(d["chemin"]):
                S.log(f"Pas de définition pour ce logiciel : essai de transfert depuis {d['nom']}…", "biblio")
                t.avance(etape=f"Transfert depuis {d['nom']}")
                _transferer(d, auto=True)
    except Exception as e:  # noqa
        S.log(f"Transfert automatique impossible : {e}", "attention")


# ---------- fichier inconnu : transfert puis WinOLS automatique ----------
WINOLS_CFG = Path(__file__).resolve().parent.parent / "bibliotheque" / "winols" / "reglages.json"
_verrou_winols = threading.Lock()


def winols_reglages():
    import json
    try:
        return {"auto": True, "exe": "", **json.loads(WINOLS_CFG.read_text(encoding="utf-8"))}
    except Exception:  # noqa
        return {"auto": True, "exe": ""}


def _vehicule(p=None, internet=True):
    """Marque / modèle / moteur du fichier ouvert (profil, chaînes du fichier, bibliothèque, nom, Internet)."""
    from . import vehicule as VH
    try:
        v = VH.deduire(S.base, S.nom or "", S.ident, S.sw, (S.profil or {}).get("nom", ""),
                       (S.profil or {}).get("moteur"), internet=internet, log=lambda t: S.log(t, "biblio"))
    except Exception as e:  # noqa
        S.log(f"Véhicule non déduit : {e}", "attention")
        return None
    if S.ident is not None:
        avant = (S.ident.get("vehicule") or {}).get("marque"), (S.ident.get("vehicule") or {}).get("modele")
        S.ident["vehicule"], S.ident["vehicule_txt"] = v, VH.resume(v)
        if internet or not v.get("marque") or avant != (v.get("marque"), v.get("modele")):
            S.log(f"Véhicule : {VH.resume(v)}", "ok" if v.get("marque") else "attention")
    return v


@app.get("/api/dictee")
def dictee_etat():
    from . import dictee as D
    return D.etat()


@app.post("/api/dictee/debut")
def dictee_debut():
    """Micro du PC → Whisper en local. Premier usage : installation automatique, puis il faut recliquer."""
    from . import dictee as D
    if D.etat()["etat"] in ("absent",):
        D.installer(log=lambda t: S.log(t, "ia"))
        return {"etat": "installation"}
    if D.etat()["etat"] == "installation":
        return {"etat": "installation"}
    try:
        D.debut()
    except Exception as e:  # noqa
        raise HTTPException(400, f"Micro indisponible : {e}")
    return {"etat": "enregistre"}


@app.post("/api/dictee/fin")
def dictee_fin():
    from . import dictee as D
    with PG.Tache("Je t'écoute… transcription", type_="ia"):
        try:
            t = D.fin()
        except Exception as e:  # noqa
            raise HTTPException(400, f"Transcription impossible : {e}")
    return {"texte": t}


@app.get("/api/ia/modele")
def ia_modele_get():
    return {"telephone": ia.sur_telephone(), "installes": ia.modeles_telephone() if ia.sur_telephone() else [],
            "choix": ia._reglage().get("modele_telephone", "auto"), "actif": ia.modele_affiche()}


class ChoixModele(BaseModel):
    nom: str


@app.post("/api/ia/modele")
def ia_modele_set(c: ChoixModele):
    ia.choisir_modele_telephone(c.nom)
    S.log(f"IA du téléphone : modèle {c.nom if c.nom != 'auto' else 'automatique'} (chargement…)", "ia")
    return ia_modele_get()


@app.get("/api/apercu/etat")
def apercu_etat():
    from . import apercu
    return apercu.etat()


@app.get("/api/apercu.jpg")
def apercu_image():
    from . import apercu
    from fastapi.responses import Response
    b = apercu.image()
    if not b:
        raise HTTPException(404, "Pas d'aperçu")
    return Response(b, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


def _fiche(v, forcer=False):
    """Fiche technique Internet (puissance, couple, cylindrée…) du véhicule : gardée pour ce logiciel et reportée
    dans le profil là où rien n'a été saisi à la main. Sert au banc, aux stages et à l'IA."""
    from . import fiche as F, vehicule as VH
    if not v or not v.get("marque"):
        return None
    f = v.get("fiche")
    if f is None or forcer:
        try:
            with PG.Tache("Fiche technique du véhicule sur Internet", type_="recherche"):
                f = F.chercher(v, log=lambda t: S.log(t, "biblio"))
        except Exception as e:  # noqa
            S.log(f"Fiche technique non trouvée : {e}", "attention")
            return None
        if f is None:
            return None
        v["fiche"] = f
        cle = S.sw or (Path(S.nom).stem if S.nom else "")
        if cle:
            VH._garder(cle, v)
    if S.ident is not None:
        S.ident["fiche"] = f
    if S.profil is not None:
        faits = F.completer_profil(S.profil, f, P.MOTEUR_DEFAUT)
        if faits:
            P.sauver(S.sw, S.profil)
            S.log("Profil complété depuis Internet : " + ", ".join(faits) + " (tu peux corriger dans l'onglet Profil)", "ok")
    return f


def _vehicule_complet(v):
    """Marque, modèle et motorisation connus, et sûrs (indiqués par toi, ou trouvés avec une bonne confiance) :
    indispensables aux recherches par marque et modèle d'ECM Titanium et de WinOLS, et au rangement de la carto."""
    v = v or {}
    return bool(v.get("marque") and v.get("modele") and (v.get("moteur") or v.get("cylindree"))
                and (v.get("manuel") or (v.get("confiance") or 0) >= 0.8))


def _exiger_vehicule(nom, delai=900):
    """Avant tout envoi de la carto à WinOLS ou ECM : marque, modèle et motorisation. S'ils manquent, MapGab les
    demande (fenêtre pré-remplie avec ce qu'il a trouvé) et attend la réponse. True si on peut continuer."""
    if _vehicule_complet((S.ident or {}).get("vehicule")):
        return True
    S.veh_requis = nom
    S.log("Avant d'envoyer la carto à WinOLS et ECM Titanium : indique la marque, le modèle et la motorisation "
          "(ex. Volkswagen · Golf 6 · 1.6 TDI) dans la fenêtre qui s'ouvre", "attention")
    annoncer("Indique-moi la marque, le modèle et la motorisation du véhicule, pour WinOLS et ECM.")
    try:
        with PG.Tache("En attente : marque, modèle et motorisation", type_="recherche") as t:
            fin = time.time() + delai
            while time.time() < fin and S.nom == nom:
                if _vehicule_complet((S.ident or {}).get("vehicule")):
                    return True
                t.verifier()
                time.sleep(2)
    except PG.Annule:
        pass
    finally:
        S.veh_requis = None
    return S.nom == nom and _vehicule_complet((S.ident or {}).get("vehicule"))


@app.get("/api/vehicule")
def vehicule_get():
    S.exige()
    v = (S.ident or {}).get("vehicule") or {}
    # à demander : rien trouvé, même après Internet ; requis : WinOLS / ECM attendent marque, modèle et motorisation
    return {"vehicule": v, "texte": (S.ident or {}).get("vehicule_txt", ""),
            "a_demander": bool(v) and not v.get("marque") and bool(v.get("internet_essaye")),
            "requis": bool(getattr(S, "veh_requis", None)) and S.veh_requis == S.nom}


class Vehicule(BaseModel):
    marque: str
    modele: str = ""
    moteur: str = ""
    puissance: str = ""


@app.post("/api/vehicule")
def vehicule_set(b: Vehicule):
    """Marque / modèle indiqués par l'utilisateur : gardés pour ce logiciel, puis ECM relancé s'il n'avait rien trouvé."""
    from . import vehicule as VH, ecm
    S.exige()
    if not b.marque.strip():
        raise HTTPException(400, "Indique au moins la marque")
    fams = (S.ident or {}).get("familles") or []
    v = VH.renseigner(S.sw or Path(S.nom).stem, b.marque, b.modele, b.moteur, b.puissance,
                      fams[0]["famille"] if fams else "")
    S.ident["vehicule"], S.ident["vehicule_txt"] = v, VH.resume(v)
    S.log(f"Véhicule indiqué : {VH.resume(v)}", "ok")
    threading.Thread(target=_fiche, args=(v, True), daemon=True).start()
    relance = False
    if getattr(S, "veh_requis", None) == S.nom:       # WinOLS / ECM attendaient ces infos : ils repartent tout seuls
        return {"vehicule": v, "texte": VH.resume(v), "ecm_relance": False, "reprise": True}
    if ecm_reglages_get()["auto"] and not (ecm.charger(_cle()) or []):     # ECM n'avait rien : nouvel essai
        r = _ia_lancer("ecm", forcer=True)
        relance = r.get("lance", False)
        if relance:
            S.log("ECM Titanium relancé avec ces informations (recherche par marque et modèle)", "biblio")
    return {"vehicule": v, "texte": VH.resume(v), "ecm_relance": relance}


def _famille_ouverte():
    try:
        return ((S.ident or {}).get("familles") or [{}])[0].get("famille", "") or \
            ((S.ident or {}).get("universel") or {}).get("famille", "") or ""
    except Exception:  # noqa
        return ""


def _logs_communaute_ouverture():
    """Cartes de ce logiciel confirmées par des logs d'autres utilisateurs (même adresse, mêmes dimensions)."""
    try:
        from . import contributions as CB
        trouves = CB.reconnaitre(S.sw, S.cartes, S.base)
        n = 0
        for off, x in trouves.items():
            if off in S.reco and S.reco[off].get("confiance", 0) >= (0.99 if x.get("statut") == "certifiee" else 0.9):
                continue
            if x.get("statut") == "ailleurs":            # log valable, mais la carte de ce fichier est différente
                continue
            c = S.carte(off)
            if not c.nom or c.nom.startswith("CARTE_"):
                c.nom = x["nom"] or c.nom
            if x.get("statut") == "non_confirmee":       # une seule source : piste affichée, jamais pour un stage
                if off in S.reco:
                    continue
                S.reco[off] = {"nom": x["nom"], "role": x["role"], "confiance": 0.5, "non_confirme": True,
                               "source": f"communauté (log, NON CONFIRMÉ : {x['confirmations']} source)", "exemple": ""}
                n += 1
                continue
            certifie = x.get("statut") == "certifiee"
            S.reco[off] = {"nom": x["nom"], "role": x["role"], "confiance": 0.98 if certifie else 0.9,
                           "source": "communauté (certifié par un log MapGab)" if certifie else
                           f"communauté (log, {'source sûre' if x.get('statut') == 'sure' else str(x['confirmations']) + ' sources'})",
                           "exemple": ""}
            n += 1
        if n:
            S.log(f"Communauté : {n} carte(s) de ce logiciel reconnue(s) grâce aux logs d'autres utilisateurs", "biblio")
    except Exception as e:  # noqa
        S.log(f"Contributions de la communauté non lues : {e}", "attention")


def _reperes_ouverture():
    """Cartes reconnues par les formes apprises par le poste source et livrées avec MapGab. Renvoie les rôles trouvés."""
    from . import reperes as RP
    try:
        brutes = [c for c in S.cartes if not isinstance(c, DF.CarteDef)]
        ou = " ".join(filter(None, [_famille_ouverte(), (S.ident or {}).get("verdict", "")]))
        r, n = RP.reconnaitre(S.base, brutes, ou), 0
        for c in brutes:
            x, ex = r.get(c.offset), S.reco.get(c.offset)
            sur = x and (x["identique"] or x.get("place"))
            if x and ex and not sur and x["role"] and not ex.get("role") and not ex.get("non_confirme") and ex.get("nom") == x["nom"]:
                ex["role"] = x["role"]
            if not x or ex and (not sur or ex.get("source") in ("log", "profil") or ex.get("role") == x["role"] != ""
                                or S.defs and ex.get("source") == S.def_nom):
                continue
            if not c.nom or c.nom.startswith("CARTE_") or ex and c.nom == ex.get("nom"):
                c.nom = x["nom"]
            S.reco[c.offset] = {"nom": x["nom"], "role": x["role"], "confiance": x["confiance"] if x["principale"] else min(x["confiance"], .9),
                                "source": "forme (apprise par MapGab" + (", logiciel connu)" if x["identique"] and not x.get("a_confirmer") else ")"), "exemple": "",
                                **({"non_confirme": True} if x.get("a_confirmer") else {})}
            n += 1
        if n:
            ident = sum(x["identique"] for x in r.values())
            S.log(f"Formes apprises : {n} carte(s) nommée(s)" + (", ce logiciel est déjà connu de MapGab" if ident >= max(8, .6 * len(r)) else ""), "biblio")
        types = [x["type"].replace("_?", "") for x in r.values()]
        ess = sum(t in RP.TYPES_ESSENCE for t in types)
        poses = {y.get("role") for o in r if (y := S.reco.get(o))}                # un rôle resté sans carte : les autres règles cherchent encore
        return (poses & {RP.NOMS[t][1] for t in types}) - {"", None} | ({"essence"} if ess >= 2 and ess > len(types) / 2 else set())
    except Exception as e:  # noqa — jamais bloquant
        S.log(f"Formes apprises : {e}", "attention")
        return set()


def _ecarter_suppositions():
    """Avant de remplir le profil : là où une carte est reconnue par les formes apprises, les autres cartes seulement supposées du même
    rôle le perdent (elles gardent leur nom). Sur un Bosch diesel, une demande conducteur sans axe de pédale n'en est
    jamais une."""
    try:
        appris, prouve = {}, lambda r: bool(S.defs and r.get("source") == S.def_nom) or str(r.get("source", "")).startswith(
            ("log", "profil", "structure", "transfert", "communauté (certifié", "communauté (log"))
        for o, r in S.reco.items():
            if r.get("role") and str(r.get("source", "")).startswith("forme (apprise par MapGab"):
                appris.setdefault(r["role"], set()).add(o)
        diesel = "EDC1" in f"{_famille_ouverte()} {(S.ident or {}).get('verdict', '')}"          # axe de pédale connu : Bosch diesel
        par = {c.offset: c for c in S.cartes}
        for o, r in S.reco.items():
            role, c = r.get("role"), par.get(o)
            if not role or prouve(r):
                continue
            if role in appris and o not in appris[role] or diesel and role == "demande_conducteur" and c is not None and (
                    c.ny <= 1 or float(c.axe_y[-1]) < 5500):
                r["role"] = ""
    except Exception as e:  # noqa — jamais bloquant
        S.log(f"Tri des suppositions : {e}", "attention")


def _formes_ouverture():
    """1. Une définition (DAMOS, A2L, XDF, KP) est appliquée : MapGab en tire des formes ANONYMES (dimensions, plages
    d'axes et de valeurs, rôle) qui lui servent ensuite sur toutes les cartos de la même famille.
    2. Les cartes encore sans rôle sont reconnues par leur forme (règles MapGab + formes apprises et partagées)."""
    from . import forme as FO
    fam = _famille_ouverte()
    try:
        connus = {}
        for c in S.defs:
            r = _role_def(c)
            if r in FO.NOMS:
                connus[c.offset] = r
        if connus:
            n = FO.apprendre(S.base, [c for c in S.cartes if not isinstance(c, DF.CarteDef)], connus, fam, "définition")
            if n:
                S.log(f"Formes apprises de la définition : {n} (anonymes, partageables avec la communauté)", "biblio")
        if S.defs and S.def_etat != "proche":
            from . import reperes as RP
            n = RP.apprendre(S.base, [c for c in S.cartes if not isinstance(c, DF.CarteDef)] if S.seules is None else S.seules, S.defs)
            if n:
                S.log(f"Définition apprise : {n} formes anonymes de plus, envoyées aux autres utilisateurs à la fermeture", "biblio")
    except Exception as e:  # noqa
        S.log(f"Apprentissage des formes : {e}", "attention")
    vus = _reperes_ouverture()
    try:
        brutes = [c for c in S.cartes if not isinstance(c, DF.CarteDef)]
        rf = FO.reconnaitre(S.base, brutes, fam)
        from . import reperes as RP
        connu = sum("logiciel connu" in str(r.get("source")) for r in S.reco.values()) >= 8
        if connu or RP.essence(f"{fam} {(S.ident or {}).get('verdict', '')}") or "essence" in vus:
            rf = {}          # logiciel déjà appris : rien à supposer ; essence : ces règles et ces formes sont écrites pour le diesel
            for x in S.reco.values():                     # rôles seulement déduits d'une ressemblance avec une autre voiture
                if str(x.get("source", "")).lower().startswith("base universelle") and not S.defs:
                    x["role"] = ""
        n_f = 0
        for c in brutes:
            x = rf.get(c.offset)
            if c.offset in S.reco or not x or x["confiance"] < 0.6 or x["role"] in vus:      # déjà trouvé, avec mieux qu'une supposition
                continue
            if not c.nom or c.nom.startswith("CARTE_"):
                c.nom = x["nom"]
            S.reco[c.offset] = {"nom": x["nom"], "role": x["role"],
                                "confiance": round(x["confiance"] * (1 if x.get("principale") else 0.8), 2),
                                "source": f"forme ({x['par']})", "exemple": ""}
            n_f += 1
        if n_f:
            S.log(f"Reconnaissance par la forme : {n_f} carte(s) nommée(s) "
                  f"({sum(1 for x in rf.values() if x.get('principale'))} rôles principaux)", "biblio")
    except Exception as e:  # noqa
        S.log(f"Reconnaissance par la forme : {e}", "attention")


def _completer_communaute():
    """Cartes que la bibliothèque locale ne connaît pas encore : catalogue partagé de la communauté (même logiciel
    et même adresse, ou même empreinte dans la même famille). Marche sans WinOLS ni ECM."""
    try:
        from . import catalogue_commun as CC
        brutes = [c for c in S.cartes if not isinstance(c, DF.CarteDef)]
        r = CC.reconnaitre(S.base, brutes, S.sw or "", (S.ident or {}).get("verdict", ""))
        n = 0
        for off, v in r.items():
            ex = S.reco.get(off)
            if not ex or ex.get("confiance", 0) < v["confiance"] or (v["role"] and not ex.get("role")):
                S.reco[off] = v
                n += 1
        if n:
            S.log(f"Communauté : {n} carte(s) identifiée(s) grâce au catalogue partagé (empreintes)", "biblio")
    except Exception as e:  # noqa
        S.log(f"Catalogue de la communauté illisible : {e}", "attention")


def _exe_winols_pc():
    """WinOLS installé sur le PC : la démo de préférence, sinon une version sous licence (installée plus tard
    par l'utilisateur, trouvée seule au démarrage)."""
    e = _exe_demo()
    if e:
        return e
    lic = winols_reglages().get("exe")
    return lic if lic and Path(lic).exists() else None


def _outils_dispo():
    """Quels logiciels externes existent vraiment sur ce PC (rien n'est lancé pour le savoir)."""
    from . import vmwinols, ecm
    d = {"demo": False, "vm_winols": False, "ecm": False}
    try:
        d["demo"] = bool(_exe_winols_pc())
    except Exception:  # noqa
        pass
    try:
        v = vmwinols.vm() or {}
        d["vm_winols"] = bool(v) and (v.get("type") != "vmware" or Path(v.get("fichier") or v.get("id") or "").exists())
    except Exception:  # noqa
        pass
    try:
        x = ecm.trouver_vmx()
        d["ecm"] = bool(x and Path(x).exists()) or bool(ecm.trouver_vbox())
    except Exception:  # noqa
        pass
    return d


def _recherches_auto(p):
    """À chaque fichier ouvert : définition voisine, puis WinOLS démo, VM WinOLS et VM ECM Titanium, l'un après l'autre
    (ils partagent l'écran). Les résultats déjà connus pour ce logiciel sont réutilisés sans relancer les logiciels."""
    biblio.PAUSE.set()                  # (déjà posée par l'ouverture) l'apprentissage reste en pause
    S.log("Apprentissage de la bibliothèque en pause : MapGab se consacre à ton fichier", "biblio")
    externes, temps, depart = False, [], time.time()
    try:
        time.sleep(1.5)
        if not S.defs:
            _transfert_auto()
        nom = S.nom
        v = _vehicule(p, internet=True)
        if v is not None and v.get("marque"):
            _fiche(v)
        try:
            S.log("Fichiers voisins : " + _resume_voisins(), "biblio")
        except Exception:  # noqa
            pass
        from . import winols, ecm, PORTABLE
        if PORTABLE:                    # pas de WinOLS ni d'ECM sur un ordinateur quelconque
            return
        dispo = _outils_dispo()
        if not any(dispo.values()):
            # PC sans WinOLS ni ECM Titanium : rien n'est cherché ni lancé, MapGab identifie seul
            S.log("Identification sans WinOLS ni ECM : bibliothèque, base de la communauté, base universelle "
                  "et logs (les logs confirment les cartes utiles au stage)", "ok")
            return
        if (winols_reglages()["auto"] or ecm_reglages_get()["auto"]) and not _exiger_vehicule(nom):
            S.log("WinOLS et ECM Titanium non lancés : marque, modèle et motorisation pas indiqués (ils seront lancés "
                  "dès que tu les indiques)", "attention")
            return
        if winols_reglages()["auto"] and dispo["demo"]:    # 1) WinOLS démo (sur le PC, la plus rapide)
            t0 = time.time()
            _etape_winols_demo(p, nom)
            temps.append(("WinOLS démo", time.time() - t0))
        if S.nom == nom and winols_reglages()["auto"] and dispo["vm_winols"]:   # 2) VM WinOLS 4.51
            t0 = time.time()
            _etape_winols(p, nom)
            temps.append(("WinOLS (VM)", time.time() - t0))
        if S.nom == nom and ecm_reglages_get()["auto"] and dispo["ecm"]:        # 3) VM ECM Titanium (driver)
            t0 = time.time()
            _etape_ecm(p, nom)
            temps.append(("ECM Titanium", time.time() - t0))
        externes = any(t > 15 for _, t in temps)           # un logiciel a vraiment été lancé (sinon : relevés repris)
        if S.nom == nom:                                   # 4) croisement des trois sources
            try:
                croisement()
            except Exception as e:  # noqa
                S.log(f"Croisement des sources impossible : {e}", "attention")
    finally:
        biblio.PAUSE.clear()
        from .releves import duree
        S.log(f"Analyse terminée en {duree(time.time() - depart)}" + (
            " (" + ", ".join(f"{n} {duree(t)}" for n, t in temps) + ")" if temps else ""), "ok")
        S.log("Reconnaissance terminée : l'apprentissage de la bibliothèque reprend", "ok")
        if S.nom == nom:
            threading.Thread(target=auto_expertise, args=("reconnaissance",), daemon=True).start()
        if externes:
            _ramener_mapgab()
            annoncer("MapGab a fini avec WinOLS démo, WinOLS et ECM Titanium. Sources croisées, tout est refermé.")


def _ia_lancer(quoi, forcer=False):
    """L'assistant IA lance réellement les logiciels (en arrière-plan) puis croise les résultats."""
    if MOBILE:
        return {"lance": False, "message": "WinOLS et ECM Titanium sont sur le PC : ouvre la carto sur MapGab PC, ses relevés arriveront ici tout seuls"}
    from . import ecm, winols
    S.exige()
    if _verrou_ecran.locked():
        return {"lance": False, "message": "WinOLS ou ECM est déjà piloté en ce moment : attends la fin, le croisement suivra"}
    p, nom = _chemin(S.nom), S.nom
    if forcer:                                  # relevé neuf : on oublie l'ancien résultat de ce logiciel
        for f in ([ecm.DOSSIER / f"{_cle()}.json"] if quoi in ("ecm", "tout") else []):
            if f.exists():
                f.unlink()

    def travail():
        try:
            if quoi == "tout":
                _recherches_auto(p)
                return
            if quoi == "ecm":
                _etape_ecm(p, nom, forcer)
            elif quoi == "winols":
                _etape_winols(p, nom, forcer)
            elif quoi == "winols_demo":
                _etape_winols_demo(p, nom, forcer)
            if S.nom == nom:
                croisement()
        except Exception as e:  # noqa
            S.log(f"Analyse demandée par l'assistant impossible : {e}", "attention")
    threading.Thread(target=travail, daemon=True).start()
    lib = {"ecm": "ECM Titanium (VM)", "winols": "WinOLS (VM)", "winols_demo": "WinOLS démo",
           "tout": "WinOLS démo, WinOLS (VM) puis ECM Titanium"}[quoi]
    S.log(f"Assistant : lancement de {lib} sur {nom}, puis croisement des sources", "ia")
    return {"lance": True, "message": f"{lib} lancé en arrière-plan sur {nom}. Ne touche pas à la souris. Le croisement "
            "se fera tout seul à la fin ; appelle croisement_sources dans quelques minutes pour lire le résultat."}


def annoncer(texte):
    """Annonce vocale : voix naturelle Piper si installée, sinon voix Windows. Les annonces passent l'une après l'autre."""
    try:
        from . import voix
        voix.dire(texte)
    except Exception:  # noqa
        try:
            import winsound
            winsound.MessageBeep()
        except Exception:  # noqa
            pass


def _ramener_mapgab():
    try:
        from pywinauto import Desktop
        for w in Desktop(backend="win32").windows():
            if (w.window_text() or "").startswith("MapGab"):
                w.restore(); w.set_focus(); break
    except Exception:  # noqa
        pass


def _resume_voisins():
    v = biblio.voisins(S.base)
    txt = f"{len(v['fichiers'])} fichiers proches dans la bibliothèque (famille {v['famille'] or '?'})"
    if v["identifications"]:
        txt += " ; déjà identifié par " + ", ".join(f"{k} ({n})" for k, n in v["identifications"].items())
    if v["meme_famille_identifiee"]:
        txt += f" ; {v['meme_famille_identifiee']} autres logiciels de la même famille déjà identifiés"
    try:
        from . import empreintes as EM
        pr = EM.proches(S.base, 3)
        if pr["fichiers"]:
            txt += " ; contenu le plus proche : " + ", ".join(
                f"{Path(x['chemin']).name} ({x['ressemblance'] * 100:.0f} %)" for x in pr["fichiers"])
    except Exception:  # noqa
        pass
    return txt


def _reprendre_releve(outil):
    """Relevé déjà fait sur une autre carto du même logiciel et vérifié sur celle-ci : recopié pour ce fichier. True si oui."""
    from . import releves, winols, ecm
    dossier = ecm.DOSSIER if outil == "ecm" else winols.DOSSIER
    cle = _cle_demo() if outil == "demo" else _cle()
    try:
        r = releves.chercher(dossier, S.sw, outil, [c for c in S.cartes if not isinstance(c, DF.CarteDef)], sauf=cle)
        if not r:
            return False
        if outil == "ecm":
            ecm.sauver(cle, r["cartes"])
        else:
            (dossier / f"{cle}.json").write_text(json.dumps({"attendu": r["attendu"], "cartes": r["cartes"],
                                                             "copie_de": r["fichier"]}), encoding="utf-8")
    except Exception as e:  # noqa — au moindre doute, l'outil est relancé normalement
        S.log(f"Relevé déjà connu non repris ({e})", "attention")
        return False
    nom = {"demo": "WinOLS démo", "winols": "WinOLS (VM)", "ecm": "ECM Titanium"}[outil]
    S.log(f"{nom} : relevé déjà fait pour ce logiciel, vérifié sur ta carto ({r['accord'] * 100:.0f} % des adresses "
          f"retrouvées) : {len(r['cartes'])} cartes reprises sans relancer le logiciel", "ok")
    return True


_verrou_ecran = threading.Lock()      # WinOLS et ECM utilisent la souris et l'écran : un seul à la fois


def _etape_winols(p, nom, force=False):
    from . import winols, vmwinols
    if not force and not winols.charger(_cle()):
        _reprendre_releve("winols")
    if winols.vide(_cle()):
        S.log("WinOLS (VM) avait déjà ouvert ce fichier sans y trouver de carte potentielle : pas relancé", "biblio")
        return
    if winols.charger(_cle()):
        S.log("Liste WinOLS déjà connue pour ce logiciel : comparaison", "biblio")
        try:
            winols_comparer()
        except Exception:  # noqa
            pass
        return
    if not _exiger_vehicule(nom):                  # marque, modèle, motorisation : avant tout envoi
        return
    with _verrou_ecran:
        try:
            S.log("MapGab ouvre WinOLS pour relever ses cartes (VM WinOLS si elle existe)", "biblio")
            reg = winols_reglages()
            attendu = 0
            if vmwinols.vmx() or (vmwinols.vm() or {}).get("type") == "virtualbox":   # VM WinOLS (VMware ou VirtualBox)
                with PG.Tache("WinOLS (VM) : relevé des cartes", total=8, type_="recherche") as tw:
                    liste, attendu = vmwinols.piloter(str(p), log=tw.journal(lambda t: S.log(t, "biblio")),
                                                      ind=_fiche_winols())
                    tw.avance(etape="Comparaison avec les cartes MapGab")
            else:
                with PG.Tache("WinOLS : relevé des cartes potentielles", total=8, type_="recherche") as tw:
                    liste = winols.piloter(str(p), exe=reg["exe"] or winols.EXE_DEFAUT, log=tw.journal(lambda t: S.log(t, "biblio")))
                    tw.avance(etape="Comparaison avec les cartes MapGab")
            if S.nom != nom:
                return
            if not liste:
                if vmwinols.LISTE_VIDE.get("vide"):
                    winols.noter_vide(_cle())
                    S.log("WinOLS (VM) ne trouve aucune carte potentielle dans ce fichier (fréquent sur les Siemens/"
                          "Continental) : noté, il ne sera pas relancé pour ce fichier. ECM, la bibliothèque et les logs "
                          "prennent le relais.", "attention")
                else:
                    S.log("WinOLS : aucune carte relevée pour ce fichier (WinOLS n'a proposé aucune carte potentielle)",
                          "attention")
                return
            nc = winols.corriger_adresses(liste, [c.data_offset for c in S.cartes if hasattr(c, "data_offset")])
            if nc:
                S.log(f"WinOLS : {nc} adresses mal lues à l'écran corrigées d'après les cartes MapGab", "biblio")
            winols.sauver(_cle(), liste, attendu or 0)
            r = winols_comparer()
            nommees = [d for d in liste if d.get("nom") and not NOM_GENERIQUE.match(d["nom"])]
            if nommees:
                _appliquer_noms(liste, r, source="winols")
                S.log(f"WinOLS (VM) : {len(nommees)} cartes nommées, noms repris dans MapGab et appris", "biblio")
            for l in [l for l in r["lignes"] if l["etat"] == "MapGab seul" and l.get("role")][:5]:
                S.log(f"{l['mapgab']} ({l['role']}) : {l['avis']}", "biblio")
            S.log("Comparaison WinOLS prête dans l'onglet Fichier.", "ok")
        except Exception as e:  # noqa
            from . import ocr
            import traceback; traceback.print_exc()
            d = ocr.garder_debug("winols")
            e = str(e) or type(e).__name__
            e = f"{e}. {ocr.message()}".rstrip(". ") if ocr.message() else e
            S.log(f"Pilotage WinOLS interrompu : {e}" + (f" (capture gardée : {Path(d).name})" if d else ""), "attention")


def _fiche_winols():
    """Fiche du projet WinOLS : véhicule, ECU (n° ECU s'il est connu) et moteur. Une valeur inconnue reste vide."""
    veh = (S.ident or {}).get("vehicule") or {}
    fams = (S.ident or {}).get("familles") or []
    marque = (veh.get("marque") or "").strip()
    winols = {"ALFA ROMEO": "Alfa", "VOLKSWAGEN": "VW", "MERCEDES": "Mercedes-Benz"}.get(marque.upper(), marque.title())
    cyl = veh.get("cylindree")
    moteur = veh.get("moteur") or (f"{cyl / 1000:.1f}" if cyl else "")
    return {"marque": marque.title(), "marque_winols": winols, "modele": veh.get("modele"), "moteur": moteur,
            "annee": veh.get("annee"), "puissance": veh.get("puissance"),
            "cylindree_l": f"{cyl / 1000:.1f}" if cyl else "",
            "fabricant_ecu": (fams[0].get("constructeur") if fams else "") or "",
            "build": (fams[0].get("texte") or fams[0].get("famille")) if fams else "",
            "n_ecu": ((S.ident or {}).get("materiel_bosch") or [""])[0],
            "logiciel": S.sw or ""}


def _cle():
    """Clé des relevés WinOLS / ECM : le logiciel ET l'empreinte exacte du fichier ouvert. Un relevé n'est comparé
    qu'au fichier même qui a été ouvert dans WinOLS ou ECM : jamais à un autre fichier du même logiciel."""
    import hashlib
    b = bytes(S.base or b"")
    if getattr(S, "_cle_cache", (None, None))[0] != (S.nom, len(b)):
        S._cle_cache = ((S.nom, len(b)), hashlib.sha1(b).hexdigest()[:12])
    return f"{S.sw or 'inconnu'}_{S._cle_cache[1]}"


def _cle_demo():
    return f"{_cle()}__demo"


DEMO_EXACT = r"C:\Program Files\EVC\WinOLS_Demo\ols.64Bit.exe"     # emplacement relevé sur ce PC


def _exe_demo():
    """Chemin de WinOLS démo : réglage, emplacement relevé, puis recherche (Program Files, registre). Le chemin trouvé
    est enregistré dans les réglages pour les fois suivantes."""
    import glob, os
    reg = winols_reglages()
    cands = [reg.get("exe_demo"), DEMO_EXACT]
    for pf in {os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")}:
        cands += sorted(glob.glob(os.path.join(pf, "EVC", "WinOLS*Demo*", "ols*.exe")), reverse=True)
    try:
        import winreg
        for h, k in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                     (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                     (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")):
            try:
                with winreg.OpenKey(h, k) as base:
                    for i_ in range(winreg.QueryInfoKey(base)[0]):
                        with winreg.OpenKey(base, winreg.EnumKey(base, i_)) as sk:
                            try:
                                nom = winreg.QueryValueEx(sk, "DisplayName")[0]
                                if "winols" in nom.lower().replace(" ", "") and "demo" in nom.lower():
                                    cands += sorted(glob.glob(os.path.join(winreg.QueryValueEx(sk, "InstallLocation")[0], "ols*.exe")), reverse=True)
                            except OSError:
                                pass
            except OSError:
                pass
    except ImportError:
        pass
    for e in cands:
        if e and Path(e).exists() and "unins" not in Path(e).name.lower():
            if reg.get("exe_demo") != e:
                try:
                    import json
                    WINOLS_CFG.parent.mkdir(parents=True, exist_ok=True)
                    WINOLS_CFG.write_text(json.dumps({**reg, "exe_demo": e}, ensure_ascii=False), encoding="utf-8")
                except Exception:  # noqa
                    pass
            return e
    return ""


def _etape_winols_demo(p, nom, force=False):
    """WinOLS démo (version récente, sur le PC) : recherche de cartes potentielles, gardée à part de la VM."""
    from . import winols
    if not force and not winols.charger(_cle_demo()):
        _reprendre_releve("demo")
    if not winols.charger(_cle_demo()):
        if not _exiger_vehicule(nom):              # marque, modèle, motorisation : avant tout envoi
            return
        with _verrou_ecran:
            try:
                S.log("MapGab ouvre WinOLS démo pour sa recherche de cartes (ne touche pas à la souris)", "biblio")
                with PG.Tache("WinOLS démo : relevé des cartes", total=8, type_="recherche") as tw:
                    from . import echange
                    carto = echange.deposer(p)       # dossier d'échange unique : la même carto pour tous les outils
                    liste = winols.piloter(str(carto), exe=_exe_winols_pc(), log=tw.journal(lambda t: S.log(t, "biblio")))
                if S.nom != nom:
                    return
                winols.corriger_adresses(liste, [c.data_offset for c in S.cartes if hasattr(c, "data_offset")])
                winols.sauver(_cle_demo(), liste)
            except Exception as e:  # noqa
                from . import ocr
                d = ocr.garder_debug("winols_demo")
                S.log(f"WinOLS démo interrompu : {str(e) or type(e).__name__}" + (f" (capture : {Path(d).name})" if d else ""), "attention")
                return
    else:
        S.log("Liste WinOLS démo déjà connue pour ce logiciel", "biblio")
    try:
        r = winols.comparer(S.cartes, winols.charger(_cle_demo(), meme_incomplete=True), S.base, S.reco)
        biblio.noter_identifications(S.base, "winols_demo", r)
        rs = r["resume"]
        S.log(f"WinOLS démo / MapGab : {rs['commune']} communes, {rs['désaccord']} désaccords, {rs['WinOLS seul']} démo seule", "biblio")
    except Exception as e:  # noqa
        S.log(f"Comparaison WinOLS démo impossible : {e}", "attention")


SOURCES_EXT = (("winols_demo", "WinOLS démo"), ("winols", "WinOLS (VM)"), ("ecm", "ECM Titanium"))


@app.get("/api/croisement")
def croisement():
    """Croise MapGab, WinOLS démo, WinOLS (VM) et ECM Titanium carte par carte. Une carte vue par plusieurs sources
    gagne en confiance ; les noms viennent d'ECM, puis de la VM WinOLS ; les désaccords sont signalés."""
    from . import winols, ecm
    S.exige()
    listes = {"winols_demo": winols.charger(_cle_demo(), meme_incomplete=True),
              "winols": winols.charger(_cle(), meme_incomplete=True),
              # driver voisin (autre logiciel) : pas une source fiable pour les connaissances, il reste en hypothèse
              "ecm": [{"adresse": d["adresse"], "type": d["nom"], "nom": d["nom"]} for d in (ecm.charger(_cle()) or [])
                      if not d.get("voisin")]}
    par = {}                       # carte MapGab (offset) ou adresse seule -> vues par source
    for src, lab in SOURCES_EXT:
        if not listes[src]:
            continue
        r = winols.comparer(S.cartes, listes[src], S.base, S.reco)
        noms = {d["adresse"]: d.get("nom") for d in listes[src]}
        for l in r["lignes"]:
            if l["etat"] == "MapGab seul":
                continue
            cle = l.get("carte") if l.get("carte") is not None else f"0x{l['adresse']:X}"
            e = par.setdefault(cle, {"carte": l.get("carte"), "adresse": l["adresse"], "sources": {}, "desaccords": []})
            nom = noms.get(l["adresse"])
            e["sources"][lab] = nom if nom and not NOM_GENERIQUE.match(nom) else (l.get("winols") or "vue")
            if l["etat"] == "désaccord":
                e["desaccords"].append(f"{lab} : {l.get('avis', 'taille ou adresse différente')}")
    lignes, confirmees = [], 0
    for e in par.values():
        n = len(e["sources"]) + (1 if e["carte"] is not None else 0)     # MapGab compte comme une source
        nom = next((e["sources"][lab] for _, lab in reversed(SOURCES_EXT)
                    if lab in e["sources"] and e["sources"][lab] != "vue" and not NOM_GENERIQUE.match(str(e["sources"][lab]))), "")
        conf = {1: 0.5, 2: 0.8, 3: 0.92}.get(n, 0.97) - (0.15 if e["desaccords"] else 0)
        if e["carte"] is not None:
            rr = S.reco.setdefault(e["carte"], {})
            if rr.get("source") not in ("definition", "profil", "log"):
                rr["confiance"] = round(max(rr.get("confiance", 0), conf), 2)
                rr["sources"] = sorted(["MapGab", *e["sources"]])
                if nom and not rr.get("nom"):
                    from . import reconnaissance as RC
                    rr.update(nom=nom, role=RC.role_depuis_nom(nom) or rr.get("role", ""))
        confirmees += n >= 3
        lignes.append({"carte": e["carte"], "adresse": f"0x{e['adresse']:X}", "nom": nom, "nb_sources": n,
                       "sources": ["MapGab"] * (e["carte"] is not None) + list(e["sources"]), "desaccords": e["desaccords"],
                       "confiance": round(conf, 2)})
    lignes.sort(key=lambda x: (-x["nb_sources"], x["adresse"]))
    dispo = [lab for src, lab in SOURCES_EXT if listes[src]]
    try:                                    # connaissances traçables (module complémentaire, désactivable)
        from . import savoir
        savoir.consolider(S.base, [c for c in S.cartes if not isinstance(c, DF.CarteDef)], S.reco, listes,
                          log=lambda t: S.log(t, "biblio"))
    except Exception as e:  # noqa
        S.log(f"Connaissances non enregistrées : {e}", "attention")
    S.log(f"Croisement ({', '.join(['MapGab'] + dispo)}) : {len(lignes)} cartes, {confirmees} vues par au moins 3 sources, "
          f"{sum(1 for x in lignes if x['desaccords'])} désaccords à vérifier", "ok")
    return {"sources": ["MapGab"] + dispo, "cartes": lignes}


def _etape_ecm(p, nom, force=False):
    from . import ecm, releves
    if not force and not ecm.charger(_cle()) and not _reprendre_releve("ecm") and ecm.charger(_cle()) is None:
        vides = releves.essais_vides(ecm.DOSSIER, S.sw)
        if vides >= 2:
            S.log(f"ECM Titanium non relancé : {vides} cartos de ce logiciel y ont déjà été ouvertes sans aucune carte. Pour "
                  "réessayer quand même, utilise le bouton d'analyse ECM.", "biblio")
            return
    if ecm.charger(_cle()) is not None:
        S.log("Relevé ECM Titanium déjà connu pour ce logiciel : comparaison", "biblio")
        try:
            ecm_comparer()
        except Exception:  # noqa
            pass
        return
    if not _exiger_vehicule(nom):                  # marque, modèle, motorisation : avant tout envoi
        return
    with _verrou_ecran:
        try:
            S.log("MapGab ouvre ECM Titanium dans sa VM pour identifier les cartes (ne touche pas à la souris pendant ce temps)", "biblio")
            with PG.Tache("ECM Titanium : identification des cartes", type_="recherche") as te:
                v = (S.ident or {}).get("vehicule") or {}
                if not v.get("internet_essaye"):
                    v = _vehicule(p, internet=True) or v
                ind = {k: v.get(k) for k in ("marque", "modele", "moteur", "famille", "cylindree", "puissance")}
                ind["calculateurs"] = [f.get("texte") or f.get("famille") for f in (S.ident or {}).get("familles") or []]
                liste = ecm.analyser(str(p), log=te.journal(lambda t: S.log(t, "biblio"), plus=0),
                                     prog=lambda n, e: te.avance(fait=n, etape=e), ind=ind)
            if S.nom != nom:
                return
            ecm.sauver(_cle(), liste)
            if liste:
                ecm_comparer()
                v = liste[0].get("voisin")
                S.log(f"ECM Titanium : {len(liste)} cartes nommées" + (f" avec le driver voisin {v} (autre logiciel : "
                      "seules les cartes retrouvées à la même adresse et de même taille sont reprises, en hypothèse)"
                      if v else "") + ", comparaison prête dans l'onglet Fichier.", "ok")
        except Exception as e:  # noqa
            from . import ocr
            import traceback; traceback.print_exc()
            d = ocr.garder_debug("ecm")
            e = str(e) or type(e).__name__
            e = f"{e}. {ocr.message()}".rstrip(". ") if ocr.message() else e
            S.log(f"Pilotage ECM interrompu : {e}" + (f" (capture gardée : {Path(d).name})" if d else ""), "attention")


@app.get("/api/ecm/comparer")
def ecm_comparer():
    from . import ecm, winols
    S.exige()
    liste = ecm.charger(_cle())
    if liste is None:
        raise HTTPException(404, "Pas encore de relevé ECM pour ce logiciel")
    if not liste:
        raise HTTPException(404, "ECM Titanium n'a pas de driver pour ce logiciel")
    r = winols.comparer(S.cartes, [{"adresse": d["adresse"], "type": d["nom"]} for d in liste], S.base, S.reco)
    try:
        mg = [c for c in S.cartes if not isinstance(c, DF.CarteDef)]
        if not any(d.get("voisin") for d in liste):     # driver d'un autre logiciel : rien n'est appris
            biblio.noter_identifications(S.base, "ecm", r, liste)
            biblio.apprendre_nommees(S.base, mg, r, liste, "ecm", log=lambda t: S.log(t, "biblio"))
        _appliquer_noms(liste, r, conf=0.75 if any(d.get("voisin") for d in liste) else 0.97)
    except Exception as e:  # noqa
        S.log(f"Apprentissage ECM non enregistré : {e}", "attention")
    rs = r["resume"]
    S.log(f"ECM / MapGab : {rs['commune']} communes, {rs['désaccord']} désaccords, {rs['WinOLS seul']} ECM seul, "
          f"{rs['MapGab seul']} MapGab seul", "biblio")
    r["source"] = "ECM Titanium"
    return r


NOM_GENERIQUE = re.compile(r"^\W*(map|maps|kennfeld|kennlinie|carte|courbe|curve|table|values?|valeurs?|"
                           r"\d+\s*[x×]\s*\d+|2d|3d|potenti\w*|unbekannt|unknown|inconnu\w*)?\W*#?\s*\d*\W*$", re.I)


def _appliquer_noms(liste, r, source="ecm", conf=0.97):
    """Les noms ECM / WinOLS deviennent les noms des cartes dans MapGab (sauf si une vraie définition les nomme déjà)."""
    from . import reconnaissance as RC
    noms = {d["adresse"]: d["nom"] for d in liste if d.get("nom") and not NOM_GENERIQUE.match(d["nom"])}
    for l in r["lignes"]:
        if l.get("carte") is None or l["etat"] not in ("commune", "désaccord"):
            continue
        rr = S.reco.setdefault(l["carte"], {})
        if rr.get("source") in ("definition", "profil", "log"):
            continue
        nom = noms.get(l["adresse"])
        if nom:
            rr.update(nom=nom, source=source, confiance=max(rr.get("confiance", 0), conf),
                      role=RC.role_depuis_nom(nom) or rr.get("role", ""))


class MdpVnc(BaseModel):
    mdp: str


@app.get("/api/vmwinols/demande")
def vmwinols_demande():
    from . import vmwinols
    return {"attente": vmwinols.DEMANDE_MDP["attente"]}


@app.post("/api/vmwinols/mdp")
def vmwinols_mdp(m: MdpVnc):
    from . import vmwinols
    vmwinols.recevoir_mdp(m.mdp)
    return {"ok": True}


class ReglagesEcm(BaseModel):
    auto: bool = True
    vmx: str = ""


@app.get("/api/ecm/reglages")
def ecm_reglages_get():
    from . import ecm
    return ecm.reglages()


@app.post("/api/ecm/reglages")
def ecm_reglages_set(r: ReglagesEcm):
    from . import ecm
    ecm.sauver_reglages({**ecm.reglages(), **r.dict()})     # garde le choix de la VM (VMware / VirtualBox)
    return ecm.reglages()


class ReglagesChemins(BaseModel):
    vmrun: str = ""
    vmplayer: str = ""
    vboxmanage: str = ""
    lecteur_vm: str = "Z:"


@app.get("/api/chemins")
def chemins_get():
    """Chemins de VMware / VirtualBox : réglés dans l'onglet Bibliothèque (vide = trouvé automatiquement)."""
    from . import chemins
    return chemins.etat()


@app.post("/api/chemins")
def chemins_set(r: ReglagesChemins):
    from . import chemins
    return chemins.sauver(r.dict())


@app.post("/api/ecm/piloter")
def ecm_piloter():
    from . import ecm
    S.exige()
    f = ecm.DOSSIER / f"{_cle()}.json"
    if f.exists():
        f.unlink()
    threading.Thread(target=_etape_ecm, args=(_chemin(S.nom), S.nom, True), daemon=True).start()
    return {"ok": True}


def _tache_empreintes(f):
    def run():
        try:
            with PG.Tache("Empreintes de contenu de la bibliothèque", type_="recherche") as t:
                f(t)
        except Exception as e:  # noqa
            S.log(f"Empreintes : {e}", "attention")
    threading.Thread(target=run, daemon=True).start()


def _tache_catalogue(f):
    def run():
        try:
            with PG.Tache("Scan unique des disques et catalogue", type_="recherche") as t:
                f(t)
            annoncer("Le scan de tous les disques est terminé. Le catalogue est prêt dans l'onglet Bibliothèque.")
        except Exception as e:  # noqa
            S.log(f"Scan des disques : {e}", "attention")
    threading.Thread(target=run, daemon=True).start()


@app.get("/api/catalogue")
def catalogue_get(q: str = ""):
    from . import catalogue as CA
    return CA.chercher(q)


@app.post("/api/catalogue/scanner")
def catalogue_scanner():
    """Refaire le scan complet (normalement inutile : il se fait une seule fois, tout seul)."""
    from . import catalogue as CA
    if CA.ETAT["en_cours"]:
        return {"ok": True, "deja": True}
    _tache_catalogue(lambda t: CA.scanner(lambda x: S.log(x, "biblio"), t))
    return {"ok": True}


DEPOT_GITHUB = "gabynox11/mapgab"


def synchro_formes():
    """Télécharge les formes partagées par la communauté (dépôt GitHub public, lecture seule)."""
    from . import forme as FO
    import requests
    try:
        r = requests.get(f"https://api.github.com/repos/{DEPOT_GITHUB}/contents/communaute/formes", timeout=15)
        if r.status_code != 200:
            return 0
        FO.COMMUN.mkdir(parents=True, exist_ok=True)
        n = 0
        for f in r.json():
            if f.get("name", "").endswith(".json") and f.get("download_url"):
                d = requests.get(f["download_url"], timeout=20)
                if d.ok:
                    (FO.COMMUN / f["name"]).write_bytes(d.content)
                    n += 1
        if n:
            S.log(f"Formes communautaires à jour : {n} fichier(s) de {DEPOT_GITHUB}", "biblio")
        try:                                 # postes sans jeton : ce qui a été préparé à la dernière fermeture
            from . import communaute as CO
            att = CO.attente()
            if att:
                S.log(f"Partage communauté : {len(att['fichiers'])} fichier(s) gardé(s) (formes, logs), ils partent tout seuls "
                      "à l'ouverture ou à la fermeture, dès qu'il y a Internet", "attention")
        except Exception:  # noqa
            pass
        return n
    except Exception:  # noqa — hors ligne : on garde la dernière copie
        return 0


@app.get("/api/formes")
def formes_etat():
    from . import forme as FO
    try:
        n_loc = len(json.loads(FO.LOCAL.read_text(encoding="utf-8")).get("prototypes", []))
    except (OSError, ValueError):
        n_loc = 0
    n_com = 0
    for f in FO.COMMUN.glob("*.json") if FO.COMMUN.exists() else ():
        try:
            n_com += len(json.loads(f.read_text(encoding="utf-8")).get("prototypes", []))
        except (OSError, ValueError):           # fichier en cours d'arrivée : compté au prochain passage
            continue
    return {"locales": n_loc, "communautaires": n_com}


@app.post("/api/formes/partager")
def formes_partager():
    """Partage les formes apprises : uniquement des formes anonymes (aucune adresse, aucun nom, aucune donnée).
    - Poste qui publie (jeton GitHub présent) : fichier déposé dans communaute/formes puis envoyé tout seul sur GitHub.
    - Autres postes : fichier prêt dans « a_partager », et la page GitHub d'envoi (communaute/formes) s'ouvre :
      il suffit d'y glisser le fichier (GitHub crée alors la contribution)."""
    from . import forme as FO, maj
    try:
        protos = json.loads(FO.LOCAL.read_text(encoding="utf-8")).get("prototypes", [])
    except (OSError, ValueError):
        protos = []
    if not protos:
        raise HTTPException(400, "Aucune forme apprise pour l'instant (ouvre une carto avec une définition, ou valide un profil)")
    cles = ("nx", "ny", "ax", "ay", "x0", "x1", "y0", "y1", "vmin", "vmax", "role", "famille")
    propres = [{k: p[k] for k in cles if k in p} for p in protos]
    texte = json.dumps({"format": "mapgab-formes/1", "prototypes": propres}, ensure_ascii=False, indent=0)
    page = f"https://github.com/{DEPOT_GITHUB}/tree/main/communaute/formes"
    envoyer = f"https://github.com/{DEPOT_GITHUB}/upload/main/communaute/formes"
    pb = maj.controler("communaute/formes/formes.json", texte)
    if pb:
        S.log("Formes NON partagées (contrôle de confidentialité) : " + " ; ".join(pb[:3]), "danger")
        raise HTTPException(400, "Partage bloqué : le fichier contiendrait une information privée")
    from . import communaute as CO
    nom = CO.formes_a_partager()[0]          # un seul fichier par poste, remplacé à chaque partage
    if maj.SOURCE.exists() and maj.JETON.exists():
        sortie = FO.COMMUN / nom
        deja = sortie.exists()
        FO.COMMUN.mkdir(parents=True, exist_ok=True)
        sortie.write_text(texte, encoding="utf-8")

        def envoi():
            try:
                maj.publier(lambda t, *_: S.log(f"Formes : {t}", "biblio"))
            except Exception as e:  # noqa
                S.log(f"Formes : envoi sur GitHub impossible ({type(e).__name__})", "attention")
        threading.Thread(target=envoi, daemon=True).start()
        S.log(f"{len(propres)} formes anonymes envoyées sur GitHub (communaute/formes/{nom})"
              + (" — déjà partagées à l'identique" if deja else ""), "ok")
        return {"auto": True, "chemin": f"communaute/formes/{nom}", "formes": len(propres), "page": page, "envoyer": envoyer}
    sortie = RACINE / "a_partager" / nom
    sortie.parent.mkdir(exist_ok=True)
    sortie.write_text(texte, encoding="utf-8")
    S.log(f"Formes prêtes à partager : {sortie} ({len(propres)} formes, anonymes). Glisse-le sur la page GitHub qui "
          "vient de s'ouvrir.", "ok")
    if sys.platform == "win32":
        try:
            subprocess.Popen(["explorer", "/select,", str(sortie)])
        except OSError:
            pass
        try:
            import webbrowser
            webbrowser.open(envoyer)
        except Exception:  # noqa
            pass
    return {"auto": False, "chemin": str(sortie), "formes": len(propres), "page": page, "envoyer": envoyer}


@app.post("/api/formes/ouvrir_github")
def formes_ouvrir_github(d: dict):
    """Ouvre dans le navigateur la page GitHub communaute/formes du projet (envoi ou consultation), rien d'autre."""
    import webbrowser
    url = str(d.get("url", ""))
    permises = (f"https://github.com/{DEPOT_GITHUB}/upload/main/communaute/formes",
                f"https://github.com/{DEPOT_GITHUB}/tree/main/communaute/formes")
    if url not in permises:
        raise HTTPException(400, "Adresse refusée")
    webbrowser.open(url)
    return {"ok": True}


@app.get("/api/empreintes")
def empreintes_etat():
    from . import empreintes as EM
    db = biblio._db()
    EM._table(db)
    total = db.execute("SELECT COUNT(*) FROM empreintes").fetchone()[0]
    return {**{k: v for k, v in EM.ETAT.items() if k != "stop"}, "faites": total, "a_faire": EM.a_faire(db)}


@app.post("/api/empreintes/lancer")
def empreintes_lancer():
    from . import empreintes as EM
    if EM.ETAT["en_cours"]:
        return {"ok": True, "deja": True}
    _tache_empreintes(lambda t: EM.calculer(lambda x: S.log(x, "biblio"), t))
    return {"ok": True}


@app.post("/api/empreintes/arreter")
def empreintes_arreter():
    from . import empreintes as EM
    EM.ETAT["stop"] = True
    return {"ok": True}


@app.get("/api/proches")
def api_proches():
    """Fichiers de la bibliothèque qui partagent le plus de contenu avec la carto ouverte."""
    from . import empreintes as EM
    S.exige()
    p = _chemin(S.nom)
    return EM.proches(S.base, 10, str(p) if p else None)


class Pack(BaseModel):
    format: str = "kp"


@app.post("/api/mappack")
def mappack_exporter(b: Pack):
    """Exporte les cartes trouvées par MapGab en map pack WinOLS (.kp) ou TunerPro (.xdf)."""
    from . import mappack as MP
    S.exige()
    fmt = "xdf" if b.format.lower() == "xdf" else "kp"
    DEFINITIONS.mkdir(parents=True, exist_ok=True)
    sortie = DEFINITIONS / f"{Path(S.nom).stem}_MapGab.{fmt}"
    with PG.Tache(f"Export map pack {fmt.upper()}", type_="analyse"):
        try:
            p, avert = MP.exporter(S.cartes, S.profil or {}, bytes(S.travail), sortie, S.sw or "", _noms())
        except Exception as e:  # noqa
            raise HTTPException(500, f"Export impossible : {e}")
    n_noms = sum(1 for x in _noms().values() if x["niveau"])
    S.log(f"Map pack {fmt.upper()} : {p} ({len(S.cartes)} cartes, dont {n_noms} nommées)", "ok")
    if sys.platform == "win32":
        try:
            subprocess.Popen(["explorer", "/select,", str(p)])
        except OSError:
            pass
    return {"chemin": str(p), "cartes": len(S.cartes), "nommees": n_noms, "avertissements": avert}


class PackPartage(BaseModel):
    logiciel: str
    format: str = "xdf"


@app.get("/api/packs")
def packs_liste():
    """Map packs partagés, trouvés par MapGab, par numéro de logiciel."""
    from . import packs as PK, mappack as MP
    return {"ouvert": S.sw if S.base is not None else "", "kp": MP.disponible(),
            "packs": [{"logiciel": k, **{c: v.get(c, "") for c in ("famille", "vehicule", "cartes", "sures")}} for k, v in PK.index().items()]}


@app.post("/api/packs/telecharger")
def packs_telecharger(b: PackPartage):
    from . import packs as PK, mappack as MP
    src = PK.chemin(b.logiciel)
    if not src:
        raise HTTPException(404, "Pas de map pack partagé pour ce logiciel")
    dossier = RACINE / "map_packs"
    dossier.mkdir(exist_ok=True)
    try:
        if b.format == "kp":
            p = MP.convertir(src, dossier / f"MapGab_{src.stem}.kp")
        else:
            p = Path(shutil.copy2(src, dossier / f"MapGab_{src.stem}.xdf"))
    except Exception as e:  # noqa
        raise HTTPException(500, f"Map pack non créé : {e}")
    S.log(f"Map pack partagé enregistré : {p}", "ok")
    if sys.platform == "win32":
        try:
            subprocess.Popen(["explorer", "/select,", str(p)])
        except OSError:
            pass
    return {"chemin": str(p)}


# ======================================================================
# Automatisation : expertise, choix de l'IA, map pack et logs, sans rien cliquer
# ======================================================================
AUTO = {"version": 0, "resultat": None, "logs_vus": set(), "en_cours": False}
_verrou_auto = threading.Lock()


def _publier_auto(r, quoi):
    AUTO["resultat"] = {**r, "quoi": quoi}
    AUTO["version"] += 1


def _appliquer_choix(r, choix_ids, source):
    """Applique sur la COPIE DE TRAVAIL les corrections retenues (« Annuler tout » revient en arrière ;
    rien n'est écrit dans un fichier ni dans la voiture sans « Enregistrer »)."""
    from . import expertise as EX
    ids = [c["id"] for c in EX.corrections.derniere if c["id"] in choix_ids]
    if not ids:
        return None
    r2 = expertise_corriger(Corriger(ids=ids))
    S.log(f"Appliqué automatiquement ({source}) : {', '.join(r2.get('appliquees', []))} — « Annuler tout » pour revenir",
          "modif")
    return r2


def auto_expertise(raison="ouverture", appliquer=True):
    """Expertise → l'IA choisit → bloquantes et choix de l'IA appliqués sur la copie de travail → ré-expertise."""
    if S.base is None or not _verrou_auto.acquire(blocking=False):
        return
    AUTO["en_cours"] = True
    try:
        from . import expertise as EX
        nom = S.nom
        r = _expertise()
        corr = list(EX.corrections.derniere)
        if corr and appliquer and S.nom == nom:
            bloq = {c["id"] for c in corr if c.get("coche")}
            try:
                ch = ia.choisir_corrections(EX.texte(r), corr)
                ids = set(ch["ids"]) | bloq
                for c in r.get("corrections", []):
                    c["raison"] = ch["raisons"].get(c["id"], "")
            except Exception:  # noqa
                ids = bloq
            EX.corrections.derniere = corr
            r2 = _appliquer_choix(r, ids, "expertise") if ids else None
            if r2:
                r = r2
        _publier_auto(r, raison)
        if r.get("niveau") == "danger":
            annoncer("Expertise : à ne pas écrire en l'état. Regarde l'onglet Fichier.")
        elif r.get("appliquees"):
            n = len(r["appliquees"])
            annoncer(f"Expertise terminée. {n} correction{'s' if n > 1 else ''} appliquée{'s' if n > 1 else ''}. "
                     + r["verdict"].split(" :")[0] + ".")
        try:                                             # map pack WinOLS prêt à importer, sans rien demander
            from . import mappack as MP
            if MP.disponible():
                DEFINITIONS.mkdir(parents=True, exist_ok=True)
                MP.exporter(S.cartes, S.profil or {}, bytes(S.travail),
                            DEFINITIONS / f"{Path(S.nom).stem}_MapGab.kp", S.sw or "", _noms())
        except Exception as e:  # noqa
            S.log(f"Map pack automatique : {e}", "attention")
    except Exception as e:  # noqa
        S.log(f"Expertise automatique : {e}", "attention")
    finally:
        AUTO["en_cours"] = False
        _verrou_auto.release()


def auto_log(nom):
    """Nouveau log arrivé : l'IA règle la carto ouverte d'après lui (correction + un cran de plus là où il y a de la
    marge), appliqué sur la copie de travail, puis ré-expertise."""
    if S.base is None or not _verrou_auto.acquire(timeout=300):   # une seule analyse automatique à la fois
        return
    AUTO["en_cours"] = True
    try:
        _auto_log(nom)
    finally:
        AUTO["en_cours"] = False
        _verrou_auto.release()


def _auto_log(nom):
    try:
        r = expertise_affiner(Affiner(log=nom, pousser=True))
    except Exception as e:  # noqa
        S.log(f"Analyse automatique du log {nom} : {e}", "attention")
        return
    ids = {c["id"] for c in r.get("corrections", []) if c.get("coche")}
    r2 = _appliquer_choix(r, ids, f"log {nom}") if ids else None
    res = {**(r2 or r), "notes": r.get("notes", []), "log": nom,
           "verdict": (r2 or {}).get("verdict") or r["verdict"]}
    if r2:
        res["appliquees"] = r2.get("appliquees")
    elif not r.get("corrections"):
        res["cran"] = True
    _publier_auto(res, "log")
    n = len(ids)
    annoncer(f"Log analysé. {n} réglage{'s' if n > 1 else ''} appliqué{'s' if n > 1 else ''} sur la copie de travail."
             if ids else "Log analysé : rien à changer, la carto est au maximum de ce que le log permet.")


def _surveiller_logs():
    """Toutes les 20 s : un nouveau log (diag MapGab, import, dossiers des applis de diag) est traité tout seul dès
    qu'il ne grossit plus. Les logs des parcours guidés (stage, palier, identification) gardent leur propre analyse."""
    def boucle():
        try:
            AUTO["logs_vus"] = {l["nom"] for l in DG.lister_logs()}
        except Exception:  # noqa
            pass
        tailles = {}
        while True:
            time.sleep(20)
            try:
                if S.base is None or AUTO["en_cours"] or getattr(DIAG, "fichier", None):
                    continue
                for l in DG.lister_logs()[:5]:
                    n = l["nom"]
                    if n in AUTO["logs_vus"]:
                        continue
                    if tailles.get(n) != l["taille"]:          # encore en cours d'écriture : on attend
                        tailles[n] = l["taille"]
                        continue
                    AUTO["logs_vus"].add(n)
                    if re.search(r"stage\d+_log|palier\d+_|_essai_", n) or getattr(S, "plan_log", None):
                        continue
                    S.log(f"Nouveau log détecté : {n} — analyse automatique", "diag")
                    auto_log(n)
            except Exception as e:  # noqa
                S.log(f"Surveillance des logs : {e}", "attention")
    threading.Thread(target=boucle, daemon=True).start()


@app.get("/api/auto")
def auto_etat(version: int = -1):
    """Dernier résultat automatique (expertise ou log) ; l'interface l'affiche dès qu'il change."""
    return {"version": AUTO["version"], "en_cours": AUTO["en_cours"],
            "resultat": AUTO["resultat"] if version != AUTO["version"] else None}


@app.get("/api/voisins")
def api_voisins():
    S.exige()
    return biblio.voisins(S.base)


class ReglagesWinols(BaseModel):
    auto: bool = True
    exe: str = ""
    exe_demo: str = ""


@app.get("/api/winols/reglages")
def winols_reglages_get():
    return winols_reglages()


@app.post("/api/winols/reglages")
def winols_reglages_set(r: ReglagesWinols):
    import json
    WINOLS_CFG.parent.mkdir(parents=True, exist_ok=True)
    WINOLS_CFG.write_text(json.dumps(r.dict(), ensure_ascii=False), encoding="utf-8")
    return winols_reglages()


@app.post("/api/winols/piloter")
def winols_piloter():
    S.exige()
    p = _chemin(S.nom)
    threading.Thread(target=_lancer_pilotage, args=(p,), daemon=True).start()
    return {"ok": True}


def _lancer_pilotage(p):
    from . import winols
    if not _verrou_ecran.acquire(blocking=False):
        S.log("WinOLS ou ECM est déjà en cours de pilotage", "attention"); return
    try:
        reg = winols_reglages()
        with PG.Tache("WinOLS : relevé des cartes potentielles", total=8, type_="recherche") as tw:
            liste = winols.piloter(str(p), exe=reg["exe"] or winols.EXE_DEFAUT, log=tw.journal(lambda t: S.log(t, "biblio")))
        nc = winols.corriger_adresses(liste, [c.data_offset for c in S.cartes if hasattr(c, "data_offset")])
        if nc:
            S.log(f"WinOLS : {nc} adresses mal lues à l'écran corrigées d'après les cartes MapGab", "biblio")
        winols.sauver(_cle(), liste)
        winols_comparer()
        S.log("Comparaison WinOLS prête. Tu peux fermer WinOLS (ne pas enregistrer le projet).", "ok")
    except Exception as e:  # noqa
        S.log(f"Pilotage WinOLS interrompu : {e}", "attention")
    finally:
        _verrou_ecran.release()


@app.get("/api/definitions")
def definitions_liste():
    S.exige()
    return biblio.definitions_disponibles((S.ident or {}).get("verdict", ""))


class Transfert(BaseModel):
    chemin: str


@app.post("/api/definition/transferer")
def definition_transferer(t: Transfert):
    S.exige()
    d = next((x for x in biblio.definitions_disponibles() if x["chemin"] == t.chemin), None)
    if not d:
        raise HTTPException(404, "Définition inconnue de la bibliothèque")
    st = _transferer(d)
    if not st or st["places"] < 5:
        raise HTTPException(400, "Trop peu de cartes retrouvées : ce n'est probablement pas la même famille de logiciel")
    return st


class Definition(BaseModel):
    nom: str


@app.post("/api/definition")
def appliquer_definition(d: Definition):
    S.exige()
    n = _charger_definition(str(_chemin(d.nom)))
    if not n:
        raise HTTPException(400, "Cette définition ne correspond pas au fichier ouvert")
    from . import reconnaissance as RC
    logs = {o: r for o, r in S.reco.items() if r.get("source") == "log"}
    S.reco = biblio.reconnaitre(S.base, [c for c in S.cartes if not isinstance(c, DF.CarteDef)])
    _completer_communaute()
    for c in S.defs:                                     # les cartes décrites donnent leur rôle directement
        r = _role_def(c)
        if r:
            S.reco[c.offset] = {"nom": c.nom, "role": r, "confiance": 1.0 if S.def_etat == "correspond" else 0.85,
                                "source": S.def_nom, "exemple": ""}
    _nommer_structure()
    _logs_communaute_ouverture()
    _verifier_pistes()
    S.reco.update({o: r for o, r in logs.items() if any(c.offset == o for c in S.cartes)})
    if P.manquants(S.profil):
        RC.profil_auto(S.reco, S.profil)
    _preparer_plan_log(annoncer=False)
    return {"cartes": n}


# ---------- cartes ----------
@app.get("/api/cartes")
def cartes():
    S.exige()
    roles, noms = S.roles(), _noms()
    out = []
    for c in S.cartes:
        if c.ny == 1 and c.offset not in noms and c.offset not in roles and c.offset not in S.reco and not isinstance(c, DF.CarteDef):
            continue
        mod = bytes(S.travail[c.data_offset:c.fin]) != S.base[c.data_offset:c.fin]
        rc = S.reco.get(c.offset, {})
        est_def = isinstance(c, DF.CarteDef)
        nm = noms.get(c.offset, {})
        out.append({"niveau": nm.get("niveau", ""), "raison": nm.get("raison", ""), "offset": c.offset, "nom": c.nom if est_def else (nm.get("nom") or rc.get("nom") or c.nom), "adresse": hex(c.offset),
                    "taille": f"{c.nx}×{c.ny}", "decrite": est_def, "unite": getattr(c, "unite", ""),
                    "transfert": f"{getattr(c, 'methode', '')} · {getattr(c, 'confiance', 1):.0%}" if getattr(c, "methode", "") else "",
                    "role": roles.get(c.offset, "") or (P.ROLES[rc["role"]][0] if rc.get("role") else ""),
                    "reconnue": f"{rc.get('source', '?')} · confiance {rc.get('confiance', 0):.0%}" if rc else "",
                    "preparateurs": S.freq.get(c.offset, 0),
                    "categorie": c.categorie, "modifiee": mod,
                    "x": f"{c.axe_x[0]}…{c.axe_x[-1]}", "y": f"{c.axe_y[0]}…{c.axe_y[-1]}" if c.axe_y else ""})
    out.sort(key=lambda r: (r["role"] == "", {"sûr": 0, "probable": 1, "piste": 2}.get(r["niveau"], 3), not r["modifiee"], not r["reconnue"], not r["decrite"], -r["preparateurs"], r["offset"]))
    return out


@app.get("/api/carte/{off}")
def carte(off: int):
    S.exige()
    c = S.carte(off)
    rc, nm = S.reco.get(c.offset, {}), _noms().get(c.offset, {})
    return {"niveau": nm.get("niveau", ""), "raison": nm.get("raison", ""), "nom": nm.get("nom") if nm and not isinstance(c, DF.CarteDef) else (rc.get("nom") + " · " + c.nom) if rc.get("nom") and rc.get("nom") != c.nom else c.nom,
            "role": S.roles().get(c.offset, "") or (P.ROLES[rc["role"]][0] if rc.get("role") else ""), "offset": hex(c.offset), "donnees": hex(c.data_offset),
            "ordre": maps.ORDRE[c.endian], "axe_x": list(c.axe_x), "axe_y": list(c.axe_y) or [0],
            "base": c.lire(S.base).tolist(), "travail": c.lire(bytes(S.travail)).tolist(),
            **_physique(c)}


def _physique(c):
    if not isinstance(c, DF.CarteDef):
        return {}
    pb, ax, ay = c.physique(S.base)
    pt, _, _ = c.physique(bytes(S.travail))
    r = lambda m: np.round(np.asarray(m, float), 4).tolist()
    return {"phys": {"base": r(pb), "travail": r(pt), "axe_x": r(ax), "axe_y": r(ay) or [0],
                     "unite": c.unite, "unite_x": c.unite_x, "unite_y": c.unite_y}, "description": c.categorie}


class Modif(BaseModel):
    offset: int
    pourcent: float = 0
    decalage: float = 0
    y0: int = 0
    y1: int | None = None
    x0: int = 0
    x1: int | None = None
    valeur_max: float | None = None
    source: str = "modification à la main"


def _role_carte(c):
    for r in P.ROLES:
        adrs = P.adresses(S.profil or {}, r)
        if c.offset in adrs or c.data_offset in adrs:
            return r
    from .reconnaissance import role_depuis_nom
    return (S.reco.get(c.offset) or {}).get("role") or role_depuis_nom(c.nom or "")


def _lecture_seule(c):
    """EGR et capteurs : reconnus pour comprendre la carto, jamais modifiés par MapGab."""
    return _role_carte(c) in P.LECTURE_SEULE


@app.post("/api/carte/modifier")
def carte_modifier(m: Modif):
    S.exige()
    c = S.carte(m.offset)
    if hex(c.offset) in [k.lower() for k in S.profil.get("interdites", {})]:
        raise HTTPException(400, "Carte protégée par le profil")
    if _lecture_seule(c):
        raise HTTPException(400, f"{c.nom} : carte EGR ou capteur, en lecture seule. MapGab ne modifie ni l'EGR ni les "
                                 "capteurs (aucune suppression EGR / FAP / AdBlue)")
    with S.verrou:
        r = modif.modifier_carte(S.travail, c, pourcent=m.pourcent, offset=m.decalage,
                                 lignes=(m.y0, m.y1), colonnes=(m.x0, m.x1), valeur_max=m.valeur_max)
        role = _role_carte(c)
        S.journal.append(r | {"source": m.source, "role_cle": role,
                              "role": P.ROLES[role][0] if role in P.ROLES else "",
                              "detail": f"{m.pourcent:+g} %" + (f", décalage {m.decalage:+g}" if m.decalage else "")})
    S.log(f"{c.nom} : {m.pourcent:+g} % sur la zone choisie → max {r['max_avant']} → {r['max_apres']}", "modif")
    return r


@app.post("/api/annuler")
def annuler():
    S.exige()
    S.travail, S.journal, S.n_enregistre = bytearray(S.base), [], 0
    S.stage_applique, S.n_stage = None, 0
    S.log("Toutes les modifications ont été annulées", "attention")
    threading.Thread(target=auto_expertise, args=("annulation", False), daemon=True).start()
    return {"ok": True}


class Enregistrer(BaseModel):
    stage: str | None = None        # stage indiqué à la main (3 ou 4, ou 1-2 faits à la main)


def _etiquette_stage(stage_main=None):
    """STAGE1, STAGE2, STAGE2_MAX3 (palier 3 du stage max), + _PLUS_MANUEL si retouché après, ou MODIF_MANUELLE."""
    st = S.stage_applique if S.stage_applique and S.journal[:S.n_stage] else None
    if st:
        t = (f"STAGE2_MAX{str(st)[3:]}" if str(st).lower().startswith("max") else
             "CT_PROPRE" if str(st).lower() == "ct" else str(st)[9:].upper() if str(st).startswith("objectif_") else f"STAGE{st}")
        return t + ("_PLUS_MANUEL" if len(S.journal) > S.n_stage else "")
    if stage_main and str(stage_main).strip() in "1234" and str(stage_main).strip():
        return f"STAGE{str(stage_main).strip()}"
    eth = next((x.get("melange") for x in S.journal if x.get("source") == "éthanol"), None)
    if eth:
        return "ETHANOL" + re.sub(r"\D.*", "", eth)
    return "MODIF_MANUELLE"


@app.get("/api/enregistrer/etiquette")
def enregistrer_etiquette():
    S.exige()
    return {"stage": _etiquette_stage(), "modifs": len(S.journal)}


@app.post("/api/enregistrer")
def enregistrer(e: Enregistrer | None = None):
    S.exige()
    if not S.journal:
        raise HTTPException(400, "Aucune modification à enregistrer")
    tag = _etiquette_stage(e.stage if e else None)
    src = MODIFIEES / S.nom              # une carto modifiée va toujours dans « modifiees », jamais à côté de l'origine
    if S.fmt != "brut":   # entrée HEX/S19 : on enregistre l'image binaire
        src = src.with_suffix(".bin")
    src = src.with_name(re.sub(r"_(STAGE\d\w*?|ETHANOL\d+|MODIF_MANUELLE|MANU)?_?MAPGAB_(SANS_CHECKSUM|SCS)_\d{8}_\d{4}", "", src.stem)
                        + src.suffix)
    out = modif.sauvegarder(S.travail, str(src), f"{tag.replace('MODIF_MANUELLE', 'MANU')}_MAPGAB_SCS", S.journal)
    S.n_enregistre = len(S.journal)
    S.sha_enregistre = hashlib.sha256(bytes(S.travail)).hexdigest()
    S.log(f"Enregistré dans « modifiees » : {Path(out).name} — corrige le checksum (WinOLS / ECM Titanium) avant écriture", "ok")
    return {"fichier": Path(out).name, "chemin": out, "stage": tag}


# ---------- stage ----------
class Stage(BaseModel):
    stage: str
    materiel: dict | None = None             # vrai stage 2 : {"intercooler": bool, "ligne": bool, "embrayage_nm": int}
    style: str = "mapgab"                    # « mapgab » (recette MapGab, poussée) ou « pro » (appris sur la bibliothèque)
    accepte: bool = False                    # averti que des cartes ne sont que probables, l'utilisateur continue


def _origine_ouverte():
    """État de la carto ouverte (origine, modifiée, inconnue…), recalculé si le fichier ou les cartes connues changent."""
    cle = (S.nom, id(S.base), json.dumps((S.profil or {}).get("cartes", {}), sort_keys=True), len(S.cartes))
    if getattr(S, "_origine_cle", None) != cle:
        try:
            S._origine = OG.analyser(S.base, _chemin(S.nom), S.profil, S.calculs, S.sw, ORIGINE)
        except Exception as e:  # noqa — jamais bloquant
            S.log(f"Contrôle de l'origine indisponible : {e}", "attention")
            S._origine = {"etat": "inconnue", "origine": None, "nom": None, "roles": [], "niveau": None, "texte": ""}
        S._origine_cle = cle
    return S._origine


class Objectif(BaseModel):
    objectif: str
    materiel: dict | None = None


def _chercher_objectifs(materiel):
    from . import objectif as OB
    S.exige()
    faibles = _cartes_peu_sures("2")
    if faibles:
        raise HTTPException(400, "Réglage refusé par sécurité : ces cartes ne sont que supposées — " + " ; ".join(faibles)
                            + ". Confirme-les par les logs guidés de l'onglet Identification.")
    org = _origine_ouverte()
    ori = org["origine"] or bytes(S.base)
    with PG.Tache("Essais au banc virtuel", type_="analyse") as t:
        try:
            r = OB.chercher(bytes(S.base), ori, S.profil, S.calculs, materiel,
                            avance=lambda i, n: t.avance(fait=i, total=n, etape=f"Essai {i} / {n}"))
        except ValueError as e:
            raise HTTPException(400, str(e))
    return OB, org, ori, r


@app.post("/api/objectif/comparer")
def objectif_comparer(o: Objectif):
    """Les quatre réglages possibles, avec leurs gains et leurs pertes. Rien n'est modifié."""
    OB, org, ori, r = _chercher_objectifs(o.materiel)
    fiches = []
    for k, g in r["reglages"].items():
        d = bytearray(S.base)
        OB.appliquer(d, ori, S.profil, S.calculs, g, r["moteur"], r["R"])
        fiches.append(OB.fiche(k, d, ori, bytes(S.base) if org["etat"] == "modifiee" else None, S.profil, S.calculs))
    S.log(f"Réglage par objectif : {r['essais']} essais au banc virtuel, {len(fiches)} proposition(s)", "banc")
    return json.loads(json.dumps({"fiches": fiches, "essais": r["essais"], "materiel_complet": r["complet"],
                                  "avertissement": org["texte"] if org["etat"] in OG.AVERTIR else "",
                                  "note": "Estimations du banc virtuel (± 10 %), à confirmer par un log pleine charge."}, default=_f))


@app.post("/api/objectif")
def objectif_appliquer(o: Objectif):
    """Applique le réglage choisi sur la copie de travail, puis lance le banc."""
    from . import objectif as OB
    k = OB.reconnaitre(o.objectif)
    if k is None:
        raise HTTPException(400, "Objectif inconnu : puissance, réactif, fiable ou éco")
    OB, org, ori, r = _chercher_objectifs(o.materiel)
    if k not in r["reglages"]:
        raise HTTPException(400, f"Aucun réglage « {OB.OBJECTIFS[k]['titre']} » ne tient dans les limites du profil moteur.")
    with S.verrou:
        S.travail, S.journal, S.n_enregistre = bytearray(S.base), [], 0
        S.journal += [{**e, "source": f"objectif {OB.OBJECTIFS[k]['titre'].lower()}"} for e in
                      OB.appliquer(S.travail, ori, S.profil, S.calculs, r["reglages"][k], r["moteur"], r["R"])]
    S.stage_applique, S.n_stage = f"objectif_{k}", len(S.journal)
    if org["etat"] == "modifiee":
        S.log(f"Carto déjà modifiée : les cartes de puissance sont recalculées depuis l'origine « {org['nom']} », le reste du "
              "fichier est gardé.", "attention")
    S.log(f"Réglage « {OB.OBJECTIFS[k]['titre']} » appliqué ({len(S.journal)} cartes, {r['essais']} essais). "
          "Checksum à corriger avant d'écrire.", "ok")
    threading.Thread(target=auto_expertise, args=("objectif", False), daemon=True).start()
    return banc_virtuel()


@app.get("/api/stages")
def lister_stages():
    r = {k: {**stages.profil(k), "auto": k in recette.RECETTES} for k in "1234"}
    r["ct"] = {"titre": "Contrôle technique", "auto": True, "materiel": "Origine, aucune pièce",
               "notes": "Carto plus propre que l'origine pour passer le test d'opacité haut la main : moins de fumée "
                        "à l'accélération (lambda mini relevée), rail un peu plus haut. Couple et turbo non augmentés, "
                        "puissance légèrement en dessous de l'origine. À garder dans la voiture. Ne remplace pas un "
                        "FAP/EGR en état de marche : s'ils sont défaillants, la carto ne suffira pas."}
    return r


@app.get("/api/stage/avis")
def stage_avis(stage: str):
    """Avant d'appliquer : les cartes du stage qui ne sont que probables (averti, jamais bloqué)."""
    S.exige()
    return {"faibles": _cartes_peu_sures(stage)}


def _cartes_peu_sures(stage):
    """Cartes que la recette modifierait mais dont l'identité n'est que supposée (déduite / hypothèse / inconnue)."""
    from . import savoir, identlog
    if not savoir.actif():
        return []
    st = str(stage).lower()
    roles = (["limiteur_fumee", "consigne_rail"] if st == "ct" else
             identlog.STAGES_ROLES["2" if st.startswith("max") else (st if st in ("1", "2") else "1")])
    db = savoir._db()
    rang = {n: i for i, n in enumerate(savoir.NIVEAUX)}
    faibles = []
    for r in roles:
        for adr in P.adresses(S.profil, r):
            off = int(adr, 16) if isinstance(adr, str) else int(adr)
            row = db.execute("SELECT niveau FROM savoir_etat WHERE logiciel=? AND offset=?", (S.sw or "", off)).fetchone()
            src = (S.reco.get(off) or {}).get("source", "")
            if (_noms().get(off) or {}).get("niveau") == "sûr":
                continue
            if row and rang.get(row[0], 0) < rang["extraite"] and src not in ("profil", "log") and not S.def_nom:
                faibles.append(f"{P.ROLES[r][0]} ({hex(off)}, {savoir.LIBELLES[row[0]]})")
    return faibles


# dit partout où MapGab règle une carto sans mesure : il prévient, il ne bloque jamais
AVIS_THEORIE = ("Calcul théorique : MapGab ne voit que le fichier, pas l'usure de la voiture (injecteurs, admission, sondes…). "
                "Un log après l'écriture est vivement conseillé pour vérifier.")


@app.post("/api/stage")
def appliquer_stage(s: Stage):
    S.exige()
    org = _origine_ouverte()
    faibles = _cartes_peu_sures(s.stage)
    if faibles:
        msg = "Cartes seulement probables : " + " ; ".join(faibles) + ". Un log guidé (onglet Identification) les confirmerait."
        S.log(msg, "attention")
        if not s.accepte:
            raise HTTPException(409, msg)
    with S.verrou:
        S.travail, S.journal, S.n_enregistre = bytearray(S.base), [], 0
        S.log(("Application de la carto Contrôle technique" if str(s.stage).lower() == "ct" else
               f"Application du stage {s.stage}") + (" par-dessus une carto déjà modifiée…" if org["etat"] in OG.AVERTIR
                                                     else " sur la base d'origine…"), "modif")
        if org["etat"] in OG.AVERTIR:
            S.log("⚠ " + org["texte"], "attention")
        try:
            from . import biblio as _B
            recette.appliquer(S.travail, S.profil, s.stage, S.journal, log=lambda t: S.log(t, "modif"),
                              cartes=S.calculs, materiel=s.materiel, style=s.style,
                              ecu=_B._ecu_court(bytes(S.base)) or "")
        except ValueError as e:
            S.log(str(e), "danger")
            raise HTTPException(400, str(e))
    origine = "carto Contrôle technique" if str(s.stage).lower() == "ct" else f"stage {s.stage}"
    for e in S.journal:
        e.setdefault("source", origine)
    S.stage_applique, S.n_stage = s.stage, len(S.journal)
    S.log(("Carto Contrôle technique" if str(s.stage).lower() == "ct" else f"Stage {s.stage}")
          + f" appliqué(e) ({len(S.journal)} cartes). Lancement du banc virtuel…", "ok")
    S.log(AVIS_THEORIE, "attention")
    if str(s.stage).lower() != "ct":
        threading.Thread(target=auto_expertise, args=("stage",), daemon=True).start()
    return banc_virtuel()


class Propre(BaseModel):
    niveau: str = "moyen"


@app.get("/api/stage/niveau")
def stage_niveau():
    """Quel stage est la carto ouverte (comparée à l'origine du même logiciel trouvée dans la bibliothèque) ?"""
    from . import niveau_stage as NS
    S.exige()
    org = _origine_ouverte()
    d = NS.detecter(S.base, S.profil, S.calculs, ori=org["origine"], nom=org["nom"])
    if org["niveau"]:                      # le journal de MapGab sait quel stage il a appliqué : plus sûr que les écarts
        d["niveau"] = org["niveau"].replace("stage ", "")
    S.niveau_stage = d
    return {**d, "texte": NS.texte(d), "etat": org["etat"], "avertissement": org["texte"] if org["etat"] in OG.AVERTIR else ""}


@app.post("/api/stage/propre")
def stage_propre(p: Propre):
    """Moins de fumée à forte charge sur la carto ouverte (stage 1, 2… glissé ou appliqué par MapGab)."""
    from . import niveau_stage as NS
    S.exige()
    ori, _ = NS.origine(S.base)
    with S.verrou:
        avant = len(S.journal)
        try:
            recette.stage_propre(S.travail, S.profil, S.calculs, p.niveau, ori=ori, journal=S.journal,
                                 log=lambda t: S.log(t, "modif"))
        except ValueError as e:
            S.log(str(e), "danger")
            raise HTTPException(400, str(e))
    S.log(f"Stage propre ({p.niveau}) appliqué : moins de fumée à forte charge ({len(S.journal) - avant} carte(s)). "
          "Lancement du banc virtuel…", "ok")
    return banc_virtuel()


class Vmax(BaseModel):
    nouvelle: float
    pneu: str
    actuelle: float | None = None


@app.get("/api/vmax")
def vmax_etat():
    """La carto a-t-elle un limiteur de vitesse identifié ? (lu par sa définition quand elle en donne l'unité)"""
    S.exige()
    out = []
    for a in P.adresses(S.profil, "limiteur_vitesse"):
        c = next((c for c in S.cartes if min(c.offset, c.data_offset) <= a < c.fin), None)
        if c is not None:
            out.append({"carte": c.nom, "offset": hex(c.offset), "vmax_lue": recette.vmax_lue(c, S.travail)})
    if not out:
        for off, r in (S.reco or {}).items():
            if r.get("role") == "limiteur_vitesse":
                out.append({"carte": r.get("nom"), "offset": hex(off), "vmax_lue": None, "a_confirmer": True})
    msg = ("Limiteur de vitesse identifié" if out and not out[0].get("a_confirmer") else
           "Limiteur de vitesse peut-être trouvé : à confirmer dans l'onglet Profil (rôle « Limiteur de vitesse »)" if out
           else "Aucun limiteur de vitesse identifié : la Vmax de cette voiture vient de sa puissance, de son "
                "aérodynamique et de sa boîte, pas d'un bridage électronique")
    return {"limiteur": bool(out) and not out[0].get("a_confirmer"), "cartes": out, "message": msg,
            "pneus": recette.PNEUS}


@app.post("/api/vmax")
def vmax_debrider(v: Vmax):
    S.exige()
    with S.verrou:
        try:
            recette.debrider_vmax(S.travail, S.profil, S.cartes, v.nouvelle, v.pneu.upper(), actuelle=v.actuelle,
                                  journal=S.journal, log=lambda t: S.log(t, "modif"))
        except ValueError as e:
            S.log(str(e), "attention")
            raise HTTPException(400, str(e))
    S.log("Vmax débridée : pense à la tenue des freins et des pneus. Usage circuit / route fermée.", "attention")
    return {"ok": True, "message": f"Bridage relevé à {v.nouvelle:.0f} km/h"}


def _detecter_niveau_auto():
    nom = S.nom
    try:
        from . import niveau_stage as NS
        org = _origine_ouverte()
        d = NS.detecter(S.base, S.profil, S.calculs, ori=org["origine"], nom=org["nom"])
        if S.nom != nom:                                # carto retirée ou remplacée pendant le calcul
            return
        if org["niveau"]:
            d["niveau"] = org["niveau"].replace("stage ", "")
        S.niveau_stage = d
        if d.get("niveau"):
            S.log(NS.texte(d), "ok")
        if org["etat"] in OG.AVERTIR:
            S.log("⚠ " + org["texte"], "attention")
            annoncer("Attention, cette carto n'est pas d'origine. Un stage dessus risque de ne pas être fiable.")
    except Exception as e:  # noqa
        if S.nom == nom:
            S.log(f"Niveau de stage non déterminé ({e})", "attention")


def _verifier_citee(adresse, colonnes=0, lignes=0):
    """Cohérence entre une adresse trouvée sur Internet et le fichier ouvert."""
    S.exige()
    try:
        a = int(str(adresse).strip(), 16)
    except ValueError:
        return {"erreur": "adresse hexa invalide"}
    if not 0 <= a < len(S.base):
        return {"coherent": False, "raison": f"0x{a:X} est hors du fichier ({len(S.base)} octets) : autre logiciel ou autre décalage"}
    c = next((c for c in S.cartes if min(c.offset, c.data_offset) <= a < c.fin), None)
    if c is None:
        proches = sorted(S.cartes, key=lambda c: abs(c.offset - a))[:3]
        return {"coherent": False, "raison": "aucune carte détectée à cette adresse",
                "cartes_proches": [{"offset": hex(x.offset), "ecart": x.offset - a, "dims": [len(x.axe_x), len(x.axe_y)]} for x in proches],
                "conseil": "si les écarts sont tous identiques, le fichier de la source est décalé : applique cet écart aux autres adresses"}
    dims = [len(c.axe_x), len(c.axe_y)]
    ok_dims = (not colonnes or colonnes in dims) and (not lignes or lignes in dims)
    v = c.lire(bytes(S.base))
    return {"coherent": ok_dims, "carte": c.nom, "offset": hex(c.offset), "debut_donnees": hex(c.data_offset),
            "exacte": a in (c.offset, c.data_offset), "dims": dims, "axe_x": [int(x) for x in c.axe_x[:16]],
            "axe_y": [int(x) for x in c.axe_y[:16]], "min": int(v.min()), "max": int(v.max())}


# ---------- voix des annonces ----------
@app.get("/api/voix")
def voix_etat():
    from . import voix
    return voix.etat()


class ChoixVoix(BaseModel):
    voix: str
    vitesse: float | None = None
    salutation: bool | None = None


@app.post("/api/voix")
def voix_choisir(c: ChoixVoix):
    from . import voix
    if c.voix not in voix.VOIX:
        raise HTTPException(400, "Voix inconnue")
    r = voix.reglages()
    change = r["voix"] != c.voix
    r["voix"] = c.voix
    if c.vitesse:
        r["vitesse"] = max(0.7, min(1.4, float(c.vitesse)))
    if c.salutation is not None:
        r["salutation"] = bool(c.salutation)
    voix.sauver(r)

    def suite():
        if voix.installer(c.voix, log=lambda t: S.log(t, "ok")) and change:
            annoncer("Bonjour, je suis la nouvelle voix de MapGab.")
    threading.Thread(target=suite, daemon=True).start()
    return voix.etat()


_SALUE = {"fait": False}


def _dire_bonjour():
    from . import voix
    try:
        if not voix.reglages().get("salutation", True):
            return
        h = dt.datetime.now().hour
        mot = "Bonsoir" if h >= 18 or h < 5 else "Bonjour"
        S.log(f"{mot} !", "ok")
        annoncer(mot)
    except Exception as e:  # noqa
        S.log(f"Bonjour vocal impossible : {e}", "attention")


@app.post("/api/salut")
def salut():
    """Bonjour à l'ouverture de la page (une fois par lancement de MapGab, pas à chaque actualisation)."""
    if _SALUE["fait"]:
        return {"salue": False}
    _SALUE["fait"] = True
    threading.Thread(target=_dire_bonjour, daemon=True).start()
    return {"salue": True}


class EssaiVoix(BaseModel):
    voix: str | None = None
    vitesse: float | None = None


PHRASE_ESSAI = ("Bonjour, je suis la voix de MapGab. Phase deux : pied au plancher, de mille trois cents "
                "à quatre mille cinq cents tours. C'est bon, tu peux relâcher, l'analyse est en cours.")


@app.post("/api/voix/test")
def voix_test(e: EssaiVoix | None = None):
    """Écoute d'essai d'une voix, sans la choisir. Télécharge la voix si besoin (une seule fois)."""
    from . import voix
    cle = (e.voix if e and e.voix in voix.VOIX else None)
    vit = e.vitesse if e and e.vitesse else None

    def suite():
        if cle and not voix.installee(cle) and not voix.installer(cle, log=lambda t: S.log(t, "ok")):
            return
        voix.dire(PHRASE_ESSAI, cle, vit)
    threading.Thread(target=suite, daemon=True).start()
    return {"ok": True, "a_telecharger": bool(cle and not voix.installee(cle))}


# ---------- identification guidée par logs ----------
def _ident_plan():
    from . import guide, identlog, motorisation as MO
    mot = _moteur_type()
    connecte = DIAG.session is not None
    lent = connecte and "KWP" in (getattr(DIAG.session, "nom", "") or "")
    ok, faits = _roles_ok() - set(_bilan()["doute_roles"]), _faits()      # une carte seulement probable reste à confirmer
    limite = identlog.MAX_CANAUX_KLINE + 1 if lent else identlog.MAX_CANAUX
    etapes = []
    for e in filter(None, (MO.adapter(x, mot) for x in guide.ETAPES)):
        it = {k: e[k] for k in ("numero", "code", "groupe", "titre", "roles", "pourquoi", "preparation", "duree_max")}
        it["remplace"] = e.get("remplace")
        it["phases"] = [{"texte": t, "duree": d} for t, d in e["phases"]]
        it["duree_prevue"] = guide.duree_prevue(e)
        it["roles_lib"] = [P.ROLES[r][0] for r in e["roles"]]
        it["connus"] = [P.ROLES[r][0] for r in e["roles"] if r in ok]
        it["a_faire"] = any(r not in ok for r in e["roles"])
        f_ = faits.get(str(e["numero"]))
        it["fait"] = {**f_, "confirmes": [P.ROLES.get(r, (r,))[0] for r in f_.get("confirmes", [])]} if f_ else None
        it["signaux"] = [identlog.SIGNAUX[x][0] for x in e["signaux"]]
        it["canaux_det"], it["manquants"] = [], []
        if connecte:
            for sg in e["signaux"]:
                c = identlog._trouver(sg, DIAG.canaux_dispo)
                if c and c["id"] not in [x["id"] for x in it["canaux_det"]] and len(it["canaux_det"]) < limite:
                    it["canaux_det"].append({"id": c["id"], "nom": c["nom"], "signal": identlog.SIGNAUX[sg][0], "cle": sg})
                elif not c:
                    it["manquants"].append(identlog.SIGNAUX[sg][0])
            absents = [identlog.SIGNAUX[k][0] for k in e["cles"] if not identlog._trouver(k, DIAG.canaux_dispo)]
            if absents:
                it["impossible"] = "cette connexion ne donne pas : " + ", ".join(absents) + " (essaie le protocole constructeur)"
        etapes.append(it)
    route = [x for x in etapes if x["groupe"] == "route" and x["a_faire"]]
    arret = [x for x in etapes if x["groupe"] == "arret"]
    return {"connecte": connecte, "lent": lent, "definition": S.def_nom, "nb_reconnues": len(S.reco or {}),
            "arret_faits": all(x["fait"] or not x["a_faire"] for x in arret),
            "route_restant": len(route), "route_duree": sum(x["duree_prevue"] for x in route),
            "manque": [P.ROLES[r][0] for r in identlog.STAGES_ROLES["2"] if r not in ok | MO.absents(mot)], "etapes": etapes, "note": MO.note(mot),
            "suivi": dict(guide.SUIVI)}


@app.get("/api/ident/plan")
def ident_plan():
    S.exige()
    return _ident_plan()


class IdentLancer(BaseModel):
    numero: int
    canaux: list[str] | None = None


@app.post("/api/ident/lancer")
def ident_lancer(l: IdentLancer):
    from . import guide
    S.exige()
    if guide.SUIVI.get("actif"):
        raise HTTPException(400, "Une identification est déjà en cours d'enregistrement")
    e = guide.etape(l.numero)
    if not e:
        raise HTTPException(404, "Étape inconnue")
    if DIAG.session is None:
        _auto_connecter()
    it = next((x for x in _ident_plan()["etapes"] if x["numero"] == l.numero), None)
    if not it:
        raise HTTPException(400, "Ce moteur n'a pas les cartes de cette étape")
    e = {**e, "roles": it["roles"], "titre": it["titre"]}
    if it.get("impossible"):
        raise HTTPException(400, "Étape impossible : " + it["impossible"])
    det = it["canaux_det"]
    if l.canaux:
        det = [c for c in det if c["id"] in l.canaux] or det
    if not det:
        raise HTTPException(400, "Aucun paramètre utile sur cette connexion")
    DIAG.choisir([c["id"] for c in det])
    S.log_stage = {"stage": "3", "numero": e["numero"], "roles": e["roles"], "titre": e["titre"]}
    f = _diag(DIAG.demarrer_log, f"stage3_log{e['numero']}_{S.sw or 'fichier'}")
    ids = {c["cle"]: c["id"] for c in det}
    threading.Thread(target=guide.surveiller, args=(DIAG, e, ids, annoncer, S.log), daemon=True).start()
    S.log(f"Identification {e.get('code')} ({e['titre']}) : enregistrement démarré, arrêt automatique. {e['preparation']}", "diag")
    return {"fichier": f, "duree_prevue": guide.duree_prevue(e)}


@app.get("/api/ident/suivi")
def ident_suivi():
    from . import guide
    return {**guide.SUIVI, "faits": _faits() if S.base is not None else {}}


@app.post("/api/ident/arreter")
def ident_arreter():
    from . import guide
    guide.SUIVI["actif"] = False
    DIAG.arreter_log()
    S.log("Identification arrêtée à la main : analyse de ce qui a été enregistré", "attention")
    return {"ok": True}


# ---------- connaissances (apprentissage traçable) ----------
@app.get("/api/savoir")
def savoir_etat():
    from . import savoir
    r = savoir.etat()
    if S.base is not None and S.sw:
        r["fichier"] = savoir.etat(S.sw)["niveaux"]
    return r


@app.get("/api/savoir/carte")
def savoir_carte(offset: str):
    from . import savoir
    S.exige()
    return savoir.carte(S.sw or "", int(str(offset), 0))


@app.get("/api/savoir/inconnues")
def savoir_inconnues():
    from . import savoir
    S.exige()
    return savoir.inconnues(S.sw or "")


class Actif(BaseModel):
    actif: bool


@app.post("/api/savoir/actif")
def savoir_actif(a: Actif):
    cfg = biblio.config()
    cfg["savoir"] = bool(a.actif)
    biblio.sauver_config(cfg)
    S.log("Apprentissage des connaissances " + ("activé" if a.actif else "désactivé"), "biblio")
    return {"actif": a.actif}


@app.post("/api/savoir/evaluer")
def savoir_evaluer():
    from . import savoir

    def travail():
        try:
            with PG.Tache("Banc de test des connaissances", type_="recherche") as t:
                savoir.evaluer(tache=t, log=lambda x: S.log(x, "ok"))
        except PG.Annule:
            S.log("Banc de test arrêté", "attention")
        except Exception as e:  # noqa
            S.log(f"Banc de test impossible : {e}", "attention")
    threading.Thread(target=travail, daemon=True).start()
    return {"lance": True}


# ---------- stage max par paliers ----------
@app.get("/api/stage/max")
def stage_max_etat():
    S.exige()
    v = int(S.profil["moteur"].get("palier_valide", 0))
    n = min(v + 1, recette.PALIERS_MAX)
    return {"palier_valide": v, "palier_suivant": n if v < recette.PALIERS_MAX else None, "paliers": recette.PALIERS_MAX,
            "recette_suivante": recette.recette_max(n), "limites": {k: S.profil["moteur"].get(k) for k in
            ("limite_embrayage_nm", "turbo_max_mbar", "rail_max_bar", "egt_max_c", "t_air_max_c")},
            "en_cours": getattr(S, "log_palier", None)}


class Palier(BaseModel):
    palier: int


@app.post("/api/stage/max/log")
def stage_max_log(p: Palier):
    """Démarre le log de validation d'un palier (à faire avec le palier écrit dans le calculateur)."""
    from . import limites
    S.exige()
    if DIAG.session is None:
        _auto_connecter()
    if DIAG.session is None:
        raise HTTPException(400, "Branche l'interface OBD et connecte-toi au calculateur")
    lent = "KWP" in (getattr(DIAG.session, "nom", "") or "")
    ids = []
    for sig in ("regime", "pedale", "turbo_cons", "turbo_mes", "rail_cons", "rail_mes", "egt", "vitesse", "t_air", "lambda"):
        for mot in limites.CANAUX[sig]:
            c = next((c for c in DIAG.canaux_dispo if mot in c["nom"].lower() and c["id"] not in ids
                      and not (sig.endswith("_mes") and ("consigne" in c["nom"].lower() or "demandée" in c["nom"].lower()))), None)
            if c:
                ids.append(c["id"])
                break
    ids = ids[:4 if lent else 8]
    DIAG.choisir(ids)
    S.log_palier = int(p.palier)
    f = _diag(DIAG.demarrer_log, f"palier{p.palier}_{S.sw or 'fichier'}")
    S.log(f"Log de validation du palier {p.palier} démarré ({len(ids)} paramètres). Moteur chaud, route fermée ou circuit : "
          "deux accélérations pied au plancher en 3e de 1500 à 4500 tr/min, puis arrête le log.", "diag")
    return {"fichier": f, "canaux": ids}


def _controler_palier(nom, palier, enregistrer=True):
    from . import limites
    L = DG.lire_log(DG.chemin_log(nom))
    r = limites.controler(L, S.profil["moteur"], palier)
    if enregistrer:
        if r["ok"]:
            S.profil["moteur"]["palier_valide"] = max(int(S.profil["moteur"].get("palier_valide", 0)), palier)
            P.sauver(S.sw, S.profil)
            S.log(f"Palier {palier} validé ({r['mesures']}). " + r["conseil"], "ok")
            annoncer(f"Palier {palier} validé. Le palier suivant est permis.")
        else:
            S.log(f"Palier {palier} : {r['verdict']} — " + " ; ".join(r["defauts"]) + (f". {r['conseil']}" if r.get("conseil") else ""),
                  "danger" if r["verdict"] == "limite atteinte" else "attention")
            annoncer(f"Palier {palier} : {r['verdict']}.")
    return r


# ---------- banc ----------
@app.get("/api/banc")
def banc_virtuel():
    S.exige()
    with PG.Tache("Banc virtuel : simulation du moteur", type_="analyse"):
        return _banc_virtuel()


def _banc_virtuel():
    try:
        org = _origine_ouverte()
        # la vraie origine sert de référence dès qu'on l'a : une carto modifiée n'est plus prise pour une origine
        ref = org["origine"] if org["etat"] in ("modifiee", "proche") else None
        r = banc.banc(bytes(S.travail), S.profil, ref or (S.base if S.journal else None))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if "EDC16" not in (S.ident or {}).get("verdict", ""):
        r["alertes"].insert(0, {"niveau": "attention", "texte": "Banc étalonné sur EDC16 : pour ce calculateur l'estimation est indicative "
                                "(vérifie les rôles et unités dans le Profil)"})
    if ref or S.journal:
        try:
            from . import objectif as OB
            r["alertes"] += [{"niveau": "attention", "texte": t}
                             for t in OB.cassures_pedale(bytes(S.travail), ref or S.base, S.profil, S.calculs)]
        except Exception as e:  # noqa — un contrôle en plus ne doit jamais casser le banc
            S.log(f"Contrôle de douceur indisponible : {e}", "attention")
    r["origine"] = {"etat": org["etat"], "nom": org["nom"], "texte": org["texte"]}
    if org["etat"] in OG.AVERTIR:
        t = org["texte"]
        if S.journal and str(S.stage_applique).startswith("objectif_") and org["etat"] == "modifiee":
            t = (f"Carto ouverte déjà modifiée : les cartes de puissance ont été recalculées depuis ton origine « {org['nom']} », "
                 "les autres zones du fichier sont restées telles quelles.")
        elif S.journal:
            t = "Modification faite par-dessus. " + t
        r["alertes"].insert(0, {"niveau": "attention", "texte": t})
    if r["verdict"] == "ok" and any(a["niveau"] == "attention" for a in r["alertes"]):
        r["verdict"], r["verdict_texte"] = "attention", "points à surveiller"
    rs, rr = r["resume"], r["resume_ref"]
    if rr:
        S.log(f"Banc : {rr['puissance_ch']:.0f} ch / {rr['couple_nm']:.0f} Nm → {rs['puissance_ch']:.0f} ch / {rs['couple_nm']:.0f} Nm", "banc")
    else:
        S.log(f"Banc : {rs['puissance_ch']:.0f} ch / {rs['couple_nm']:.0f} Nm (fichier non modifié)", "banc")
    for a in r["alertes"]:
        if a["niveau"] != "ok":
            S.log(a["texte"], a["niveau"])
    return json.loads(json.dumps(r, default=_f))


# ---------- profil ----------
@app.get("/api/profil")
def profil_get():
    S.exige()
    return {"sw": S.sw, "profil": S.profil, "roles": {k: v[0] for k, v in P.ROLES.items()},
            "obligatoires": [k for k, v in P.ROLES.items() if v[2]], "multiples": [k for k, v in P.ROLES.items() if v[1]],
            "cartes": [{"offset": hex(c.offset), "nom": c.nom, "taille": f"{c.nx}×{c.ny}"} for c in S.cartes]}


@app.post("/api/profil")
def profil_set(p: dict):
    S.exige()
    S.profil = {**S.profil, **{k: v for k, v in p.items() if k != "auto"}}
    if "cartes" in p:                         # tu as enregistré la liste des cartes : elles sont confirmées
        P.confirmer(S.profil)
    S.profil["moteur"] = {**P.MOTEUR_DEFAUT, **S.profil.get("moteur", {})}
    P.sauver(S.sw, S.profil)
    n = biblio.apprendre_profil(S.base, S.profil, "toi (onglet Profil)")
    S.log(f"Profil enregistré — {n} carte(s) ajoutée(s) à la base de reconnaissance", "ok")
    try:                                      # profil confirmé par toi : formes anonymes apprises
        from . import forme as FO
        connus = {int(a, 16): r for r in P.ROLES for a in [hex(x) for x in P.adresses(S.profil, r)]}
        FO.apprendre(S.base, [c for c in S.cartes if not isinstance(c, DF.CarteDef)], connus, _famille_ouverte(),
                     "profil confirmé")
    except Exception as e:  # noqa
        S.log(f"Formes du profil : {e}", "attention")
    return {"manquants": P.manquants(S.profil)}


# ---------- disques / dossiers ----------
def _info_disque(racine):
    try:
        u = shutil.disk_usage(racine)
        txt = f"{u.total / 1e9:.0f} Go, {u.free / 1e9:.0f} Go libres"
    except OSError:
        return None
    nom = ""
    if os.name == "nt":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(261)
            ctypes.windll.kernel32.GetVolumeInformationW(racine, buf, 261, None, None, None, None, 0)
            nom = buf.value
        except Exception:  # noqa
            pass
    return nom, txt


@app.get("/api/lecteurs")
def lecteurs(chemin: str = ""):
    """Sans chemin : liste des disques branchés. Avec chemin : ses sous-dossiers."""
    if not chemin:
        out = []
        if os.name == "nt":
            import string
            for L in string.ascii_uppercase:
                r = f"{L}:\\"
                if os.path.exists(r):
                    i = _info_disque(r)
                    if i:
                        out.append({"chemin": r, "nom": f"{L}: {i[0]}".strip(), "info": i[1]})
        else:
            for r in ["/"] + [str(p) for base in ("/media", "/mnt") if Path(base).exists() for p in Path(base).iterdir()]:
                i = _info_disque(r)
                if i:
                    out.append({"chemin": r, "nom": r, "info": i[1]})
        return {"chemin": "", "parent": None, "dossiers": out}
    p = Path(chemin)
    if not p.is_dir():
        raise HTTPException(404, "Dossier introuvable")
    ds = []
    try:
        for e in sorted(p.iterdir(), key=lambda e: e.name.lower()):
            if e.is_dir() and not e.name.startswith(("$", ".")) and e.name not in ("System Volume Information",):
                ds.append({"chemin": str(e), "nom": e.name})
    except PermissionError:
        pass
    parent = "" if p.parent == p else str(p.parent)
    return {"chemin": str(p), "parent": parent, "dossiers": ds[:500]}


# ---------- bibliothèque ----------
@app.get("/api/biblio")
def biblio_get():
    return biblio.statistiques() | {"auto": biblio.config().get("auto", True)}


class Dossier(BaseModel):
    chemin: str
    retirer: bool = False


@app.post("/api/biblio/dossier")
def biblio_dossier(d: Dossier):
    cfg = biblio.config()
    ch = d.chemin.strip().strip('"')
    if d.retirer:
        cfg["dossiers"] = [x for x in cfg["dossiers"] if x != ch]
    else:
        if not Path(ch).exists():
            raise HTTPException(400, "Dossier introuvable (disque branché ?)")
        if ch not in cfg["dossiers"]:
            cfg["dossiers"].append(ch)
    biblio.sauver_config(cfg)
    S.log(("Dossier retiré : " if d.retirer else "Dossier ajouté à la bibliothèque : ") + ch, "biblio")
    if not d.retirer:
        biblio_indexer()
    return cfg


@app.post("/api/biblio/indexer")
def biblio_indexer():
    threading.Thread(target=biblio.indexer, kwargs={"log": lambda t: S.log(t, "biblio")}, daemon=True).start()
    return {"ok": True}


@app.get("/api/biblio/propositions")
def biblio_props():
    S.exige()
    roles = S.roles()
    return [{k: v for k, v in p.items() if not k.startswith("_")} | {"role": roles.get(p["_carte"].offset, "")}
            for p in biblio.proposer(S.base, S.cartes)]


class Appliquer(BaseModel):
    offsets: list[str] = []


@app.post("/api/biblio/appliquer")
def biblio_appliquer(a: Appliquer):
    S.exige()
    n = 0
    for p in biblio.proposer(S.base, S.cartes):
        if a.offsets and p["offset"] not in a.offsets:
            continue
        if _lecture_seule(p["_carte"]):
            continue
        plafond_val = None
        if p["_carte"].offset in P.adresses(S.profil, "consigne_rail"):
            plafond_val = S.profil["moteur"]["rail_max_bar"] / P.ECHELLES["rail"]
        r = modif.modifier_carte(S.travail, p["_carte"], ratio=p["_ratio"], valeur_max=plafond_val)
        S.journal.append(r | {"source": f"bibliothèque ({p['sources']} fichiers)"})
        S.log(f"{p['carte']} : ratio médian de {p['sources']} fichier(s), {p['gain_median_%']:+.1f} %", "modif")
        n += 1
    return {"appliquees": n}


# ---------- IA ----------
class Chat(BaseModel):
    message: str
    historique: list = []


def _outils():
    def lister():
        S.exige()
        return cartes()[:60]
    def voir(offset: str):
        d = carte(int(offset, 16))
        b = np.array(d["base"]); t = np.array(d["travail"])
        return {"nom": d["nom"], "role": d["role"], "axe_x": d["axe_x"], "axe_y": d["axe_y"],
                "min": int(b.min()), "max": int(b.max()), "max_modifie": int(t.max()), "valeurs": d["travail"]}
    def mod(offset: str, pourcent: float, pedale_ou_ligne_min: int = 0, colonne_min: int = 0, colonne_max: int = None):
        return carte_modifier(Modif(offset=int(offset, 16), pourcent=pourcent, y0=pedale_ou_ligne_min,
                                    x0=colonne_min, x1=colonne_max, source="assistant IA"))
    def bv():
        r = banc_virtuel()
        return {"avant": r["resume_ref"], "apres": r["resume"], "verdict": r["verdict"], "alertes": r["alertes"]}
    def ecran_vm(vm: str):
        from . import vms
        if _verrou_ecran.locked():
            return {"erreur": "MapGab pilote une VM en ce moment : lecture de l'écran impossible tant que ce n'est pas fini"}
        return vms.lire_ecran(vm.lower().replace("vm", "").strip(" _-") or "winols")
    return {
        "catalogue_communaute": (lambda texte="": __import__("mapgab.catalogue_commun", fromlist=["chercher"]).chercher(texte),
                                 "Cherche dans le catalogue partagé de la communauté (marque, modèle, moteur, calculateur "
                                 "ou numéro de logiciel) : logiciels connus et rôles de cartes identifiés",
                                 {"texte": "string"}),
        "etat_vms": (lambda: __import__("mapgab.vms", fromlist=["etat"]).etat(force=True),
                     "État des machines virtuelles WinOLS et ECM Titanium : active, veille ou éteinte", {}),
        "ecran_vm": (ecran_vm,
                     "Lit les textes affichés à l'écran d'une VM allumée (vm = « winols » ou « ecm »), en lecture "
                     "seule, sans cliquer. Utile quand l'utilisateur demande ce qu'il y a dans la VM",
                     {"vm": "string"}),
        "corriger_expertise": (lambda: __import__("mapgab.expertise", fromlist=["texte"]).texte(
                                   expertise_corriger(Corriger())),
                               "Applique les corrections proposées par la dernière expertise (seulement si l'utilisateur "
                               "l'a demandé), puis refait l'expertise", {}),
        "affiner_expertise": (lambda log: {k: v for k, v in expertise_affiner(Affiner(log=log)).items()
                                           if k in ("notes", "corrections")},
                              "Propose des corrections fines par régime d'après un log pleine charge (nom du log)",
                              {"log": "string"}),
        "pousser_au_max": (lambda log: {k: v for k, v in expertise_affiner(Affiner(log=log, pousser=True)).items()
                                        if k in ("notes", "corrections")},
                           "Pousse la carto d'un cran là où le log pleine charge montre de la marge (turbo, rail, "
                           "carburant, couple), dans les limites du profil ; propose, n'applique pas", {"log": "string"}),
        "fichiers_proches": (lambda: api_proches(),
                             "Fichiers de la bibliothèque dont le CONTENU ressemble le plus à la carto ouverte "
                             "(utile quand le numéro de logiciel est inconnu ou différent)", {}),
        "exporter_mappack": (lambda format="kp": mappack_exporter(Pack(format=format)),
                             "Exporte les cartes de la carto ouverte en map pack WinOLS (.kp) ou TunerPro (.xdf)",
                             {"format": "string"}),
        "catalogue": (lambda q="": {k: v for k, v in __import__("mapgab.catalogue", fromlist=["chercher"])
                                    .chercher(q, 40).items() if k in ("total", "lignes", "arbre")},
                      "Cherche dans le catalogue de tous les fichiers calculateur trouvés sur les disques (marque, "
                      "modèle, moteur, calculateur, n° logiciel) : où sont les origines et les modifiés", {"q": "string"}),
        "expertise": (lambda: __import__("mapgab.expertise", fromlist=["texte"]).texte(_expertise()),
                       "Expertise complète du fichier ouvert : intégrité, comparaison avec l'origine et la version "
                       "précédente (cartes par régime), dépassement turbo des logs, fumée, embrayage, checksum, verdict", {}),
        "fichier_ouvert": (lambda: {"fichier": S.nom, "identification": S.ident, "profil": S.profil and S.profil["nom"],
                                    "modifications": S.journal}, "Infos sur le fichier ouvert et les modifications en cours", {}),
        "lister_cartes": (lister, "Liste les cartes du fichier ouvert (offset, rôle, modifiée ?)", {}),
        "voir_carte": (voir, "Valeurs d'une carte. offset en hexa ex. 0x1C1CFC", {"offset": "string"}),
        "modifier_carte": (mod, "Modifie une carte en % (zone optionnelle : indices de ligne/colonne). Les cartes EGR et "
                           "capteurs sont en lecture seule : jamais de suppression EGR / FAP / AdBlue",
                           {"offset": "string", "pourcent": "number"}),
        "ajuster_ralenti": (lambda delta, chaud=True: ralenti_ajuster(Ralenti(delta=int(delta), chaud=bool(chaud))),
                            "Décale la consigne de ralenti de delta tr/min (entre -150 et +150), moteur chaud seulement "
                            "par défaut ; reste entre 700 et 1200 tr/min. Pour stabiliser le ralenti ou après un volant / "
                            "embrayage / turbo modifié", {"delta": "integer", "chaud": "boolean"}),
        "appliquer_stage": (lambda stage, intercooler=False, ligne=False, embrayage_nm=0, style="mapgab":
                            {k: v for k, v in appliquer_stage(Stage(stage=str(stage), style=str(style or "mapgab"),
                                materiel={"intercooler": bool(intercooler), "ligne": bool(ligne),
                                          "embrayage_nm": int(embrayage_nm or 0)})).items()
                             if k in ("resume", "resume_ref", "verdict", "alertes")},
                            "Applique une recette : stage « 1 », vrai stage « 2 » (exige intercooler=true et ligne=true "
                            "déclarés par l'utilisateur ; embrayage_nm = tenue de l'embrayage renforcé s'il y en a un), "
                            "ou palier « max1 » à « max8 » (mêmes conditions, seulement le palier validé + 1), puis lance "
                            "le banc. style « mapgab » (recette MapGab poussée, par défaut) ou « pro » (gains et geste "
                            "appris des mappeurs pros de la bibliothèque). Ne jamais cocher le matériel sans que "
                            "l'utilisateur l'ait dit",
                            {"stage": "string", "intercooler": "boolean", "ligne": "boolean", "embrayage_nm": "integer",
                             "style": "string"}),
        "comparer_objectifs": (lambda intercooler=False, ligne=False, embrayage_nm=0: objectif_comparer(Objectif(objectif="",
                                   materiel={"intercooler": bool(intercooler), "ligne": bool(ligne),
                                             "embrayage_nm": int(embrayage_nm or 0)})),
                               "Essaie des centaines de réglages au banc virtuel et donne 4 propositions (puissance, réactif, "
                               "fiable, éco) avec gains et pertes chiffrés. Ne modifie rien. À utiliser quand l'utilisateur "
                               "dit ce qu'il cherche (plus vif, plus fiable, économique…)",
                               {"intercooler": "boolean", "ligne": "boolean", "embrayage_nm": "integer"}),
        "regler_objectif": (lambda objectif, intercooler=False, ligne=False, embrayage_nm=0:
                            {k: v for k, v in objectif_appliquer(Objectif(objectif=str(objectif),
                                materiel={"intercooler": bool(intercooler), "ligne": bool(ligne),
                                          "embrayage_nm": int(embrayage_nm or 0)})).items()
                             if k in ("resume", "resume_ref", "verdict", "alertes")},
                            "Applique sur la copie de travail le réglage « puissance », « reactif », « fiable » ou « eco ». "
                            "Seulement si l'utilisateur l'a demandé clairement ; ne jamais inventer le matériel",
                            {"objectif": "string", "intercooler": "boolean", "ligne": "boolean", "embrayage_nm": "integer"}),
        "niveau_stage": (lambda: {k: v for k, v in stage_niveau().items() if k in ("niveau", "texte", "ecarts", "avertissement")},
                         "Dit si la carto ouverte est d'origine, un stage 1, 2, 3 ou 4 (comparée à l'origine du même "
                         "logiciel dans la bibliothèque)", {}),
        "stage_propre": (lambda niveau="moyen": {k: v for k, v in stage_propre(Propre(niveau=str(niveau))).items()
                                                  if k in ("resume", "resume_ref", "verdict", "alertes")},
                         "Réduit la fumée à forte charge de la carto ouverte (lambda mini remonté, jamais plus pauvre "
                         "que l'origine) : niveau « leger », « moyen » ou « fort », puis lance le banc", {"niveau": "string"}),
        "banc_virtuel": (bv, "Lance le banc virtuel : ch/Nm avant-après et contrôles", {}),
        "propositions_bibliotheque": (lambda: biblio_props(), "Modifs apprises sur le disque pour ce fichier", {}),
        "annuler_tout": (annuler, "Annule toutes les modifications", {}),
        "profil_stage": (lambda stage: stages.profil(stage), "Repères d'un stage 1 à 4", {"stage": "string"}),
        "profil_moteur": (lambda: {"profil": S.profil and S.profil.get("nom"), "moteur": S.profil and S.profil.get("moteur"),
                                   "cartes_connues": sorted(_roles_ok()) if S.profil else [], "manquantes": P.manquants(S.profil) if S.profil else []},
                          "Profil du calculateur : limites matérielles (embrayage, turbo, rail, EGT), palier max validé, cartes connues", {}),
        "stage_max_etat": (lambda: stage_max_etat(), "Stage max : palier validé, palier suivant permis, recette du palier suivant", {}),
        "controler_palier": (lambda nom: _controler_palier(nom, int(S.profil["moteur"].get("palier_valide", 0)) + 1, enregistrer=False),
                             "Contrôle un log pied au plancher (turbo, rail, EGT, air, fumée, embrayage) sans rien valider", {"nom": "string"}),
        "recherche_web": (lambda requete: __import__("mapgab.web", fromlist=["x"]).rechercher(requete),
                          "Recherche sur Internet (forums de reprog, fiches moteur, damos publics, gains constatés, limites turbo/injecteurs)",
                          {"requete": "string"}),
        "connaissance_carte": (lambda offset: __import__("mapgab.savoir", fromlist=["x"]).carte(S.sw or "", int(str(offset), 0)),
                               "Historique d'une carte : chaque source, sa lignée, son niveau de confiance (inconnue → confirmée) "
                               "et ses variantes dans d'autres logiciels", {"offset": "string"}),
        "connaissances_etat": (lambda: __import__("mapgab.savoir", fromlist=["x"]).etat(S.sw or None),
                               "Bilan des connaissances : nombre de cartes par niveau de confiance et dernier banc de test", {}),
        "structures_inconnues": (lambda: __import__("mapgab.savoir", fromlist=["x"]).inconnues(S.sw or "", 60),
                                 "Structures détectées que personne ne nomme encore (à étudier, jamais à nommer au hasard)", {}),
        "analyser_avec_ecm": (lambda: _ia_lancer("ecm", True),
                              "LANCE VRAIMENT ECM Titanium (VM) sur le fichier ouvert : charge la carto, relève le driver et "
                              "les cartes (relevé neuf), puis croise avec WinOLS et la bibliothèque", {}),
        "analyser_avec_winols": (lambda: _ia_lancer("winols"),
                                 "LANCE VRAIMENT la VM WinOLS sur le fichier ouvert (cartes nommées), puis croise", {}),
        "analyser_avec_winols_demo": (lambda: _ia_lancer("winols_demo"),
                                      "LANCE VRAIMENT WinOLS démo (recherche des cartes potentielles), puis croise", {}),
        "analyser_tout": (lambda: _ia_lancer("tout"),
                          "LANCE les trois logiciels l'un après l'autre (WinOLS démo, VM WinOLS, VM ECM) puis croise tout", {}),
        "croisement_sources": (lambda: {k: (v[:60] if k == "cartes" else v) for k, v in croisement().items()},
                               "Cartes vues par MapGab, WinOLS démo, WinOLS (VM) et ECM Titanium, avec noms, accords et désaccords", {}),
        "recherche_forums": (lambda requete: __import__("mapgab.web", fromlist=["x"]).rechercher_forums(requete),
                             "Recherche dans les forums de reprog (ecuconnections, digital-kaos, mhhauto, nefmoto, motor-talk…) : "
                             "adresses de cartes, numéros SW, retours de mappeurs. Mets le calculateur et le SW dans la requête",
                             {"requete": "string"}),
        "verifier_carte_citee": (lambda adresse, colonnes=0, lignes=0: _verifier_citee(adresse, int(colonnes or 0), int(lignes or 0)),
                                 "Vérifie dans le fichier ouvert une carte citée par une source (adresse hexa, dimensions si connues) : "
                                 "existe-t-elle, ses axes et valeurs sont-ils plausibles", {"adresse": "string"}),
        "lire_page_web": (lambda url, debut=0: __import__("mapgab.web", fromlist=["x"]).lire_page(url, int(debut or 0)),
                          "Lit le texte d'une page Internet trouvée par recherche_web (debut : pour lire la suite)", {"url": "string"}),
        "diag_valeurs": (lambda: {"etat": {k: v for k, v in DIAG.etat().items() if k != "canaux"},
                                  "valeurs": {next((c["nom"] + " (" + c["unite"] + ")" for c in DIAG.canaux_dispo if c["id"] == k), k): v
                                              for k, v in DIAG.dernier.items()}},
                         "Valeurs en direct lues sur la voiture (diagnostic connecté)", {}),
        "diag_defauts": (lambda: [{k: d.get(k) for k in ("code", "libelle", "statut", "gravite", "causes")} for d in _diag(DIAG.defauts)],
                         "Lit les codes défaut du véhicule avec leur fiche", {}),
        "diag_logs": (lambda: DG.lister_logs()[:20], "Liste des logs enregistrés", {}),
        "diag_resume_log": (lambda nom: _resume_log(nom), "Résumé (min/max/moyenne) d'un log", {"nom": "string"}),
        "identifier_par_log": (lambda nom: [{"consigne": c["consigne"], "candidats": [{k: x[k] for k in ("carte", "offset", "r2", "certitude", "entree_x", "entree_y")}
                                                                                     for x in c["candidats"]]} for c in identlog_lancer(nom)["cibles"]],
                               "Identifie les cartes du fichier ouvert grâce aux consignes d'un log", {"nom": "string"}),
    }


def _expertise():
    """Expertise du fichier ouvert (lecture seule) : intégrité, origine, version précédente, vigilance."""
    from . import expertise as EX
    S.exige()
    r = EX.expertiser(bytes(S.travail), _chemin(S.nom), S.profil or {}, S.cartes, S.sw, ORIGINE, MODIFIEES,
                      DG.lister_logs(), DG.lire_log, DG.chemin_log, modifie=bool(S.journal))
    S.log(f"Expertise : {r['verdict']}", {"danger": "danger", "attention": "attention"}.get(r["niveau"], "ok"))
    return r


@app.get("/api/expertise")
def expertise_get():
    with PG.Tache("Expertise de la carto", type_="analyse"):
        return _expertise()


class Corriger(BaseModel):
    ids: list[str] = []


@app.post("/api/expertise/choix_ia")
def expertise_choix_ia():
    """L'IA choisit parmi les corrections proposées (tu valides ensuite avec « Appliquer »)."""
    from . import expertise as EX
    S.exige()
    corr = EX.corrections.derniere
    if not corr:
        raise HTTPException(400, "Aucune correction proposée : relance l'expertise")
    with PG.Tache("L'IA choisit les corrections", type_="ia"):
        r = _expertise() if not S.journal and corr and corr[0]["id"] not in ("log_turbo", "log_fumee") else None
        EX.corrections.derniere = corr          # l'expertise refaite ne doit pas remplacer les propositions affichées
        txt = EX.texte(r) if r else ""
        c = ia.choisir_corrections(txt, corr)
    S.log(f"Choix de l'IA ({c['modele']}) : {', '.join(c['ids']) or 'aucune correction'}", "ia")
    return c


@app.get("/api/expertise/plan_log")
def expertise_plan_log():
    """Ce qu'il faut enregistrer pour affiner la carto, et les canaux correspondants si le diag est connecté."""
    from . import expertise as EX
    dispo = getattr(DIAG, "canaux_dispo", []) or []
    ids = []
    for mot in EX.PLAN_LOG["canaux"]:
        m = mot.lower().split(" (")[0]
        c = next((x for x in dispo if m in x["nom"].lower() and x["id"] not in ids), None)
        if c:
            ids.append(c["id"])
    manquants = [f"{m} ({EX.CANAUX_MAX[m][0]})" for m in EX.CANAUX_MAX
                 if dispo and not any(m.lower() in x["nom"].lower() for x in dispo)]
    return {**EX.PLAN_LOG, "connecte": bool(dispo), "ids": ids, "manquants": manquants,
            "pourquoi": {m: v[0] for m, v in EX.CANAUX_MAX.items()},
            "trouves": [x["nom"] for x in dispo if x["id"] in ids], "logs": DG.lister_logs()[:10]}


class Affiner(BaseModel):
    log: str
    pousser: bool = False


@app.post("/api/expertise/affiner")
def expertise_affiner(a: Affiner):
    """Corrections fines par régime d'après un log pleine charge (à valider avec « Appliquer »)."""
    from . import expertise as EX
    S.exige()
    p = DG.chemin_log(a.log)
    if not p.exists():
        raise HTTPException(404, "Log introuvable")
    ori_p, _ = EX.retrouver(_chemin(S.nom), S.base, S.sw, ORIGINE, MODIFIEES)
    moteur = EX.effectif({**P.MOTEUR_DEFAUT, **((S.profil or {}).get("moteur") or {})})
    corr, notes = EX.affiner_par_log(bytes(S.travail), ori_p.read_bytes() if ori_p else None, S.cartes,
                                     S.profil or {}, moteur, DG.lire_log(p), pousser=a.pousser)
    S.log(f"{'Poussée' if a.pousser else 'Affinage'} avec {a.log} : {len(corr)} proposition(s)", "modif")
    props = [{k: v for k, v in c.items() if k != "_matrices"} for c in corr]
    if a.pousser and props:                    # l'IA choisit tout de suite ; tu n'as plus qu'à appliquer
        with PG.Tache("L'IA choisit les réglages", type_="ia"):
            ch = ia.choisir_corrections(
                f"Log pleine charge {a.log}. Notes : " + " ; ".join(notes), corr,
                "But : pousser la carto au maximum possible en restant dans les limites du profil moteur "
                f"(turbo {moteur.get('turbo_max_mbar')} mbar, lambda {moteur.get('lambda_mini')}, "
                f"embrayage {moteur.get('limite_embrayage_nm')} Nm, rail {moteur.get('rail_max_bar')} bar).")
        for c in props:
            c["coche"] = c["id"] in ch["ids"]
            c["raison"] = ch["raisons"].get(c["id"], "")
        S.log(f"Choix de l'IA ({ch['modele']}) : {', '.join(ch['ids']) or 'rien'}", "ia")
    return {"log": a.log, "notes": notes, "niveau": "info", "corrections": props, "vigilance": [], "cartes": [],
            "verdict": ("Pousser au maximum" if a.pousser else "Affinage") + f" avec le log {a.log}",
            "cran": a.pousser}


@app.post("/api/expertise/corriger")
def expertise_corriger(b: Corriger):
    """Applique les corrections proposées par la dernière expertise (copie de travail seulement), puis ré-expertise."""
    from . import expertise as EX
    S.exige()
    choisies = [c for c in EX.corrections.derniere if not b.ids or c["id"] in b.ids]
    if not choisies:
        raise HTTPException(400, "Aucune correction à appliquer : relance l'expertise")
    with S.verrou:
        for c in choisies:
            for carte, m in c["_matrices"]:
                avant = carte.lire(bytes(S.travail)).astype(float)
                modif._ecrire(S.travail, carte, m)
                role = _role_carte(carte)
                S.journal.append({"carte": carte.nom or hex(carte.offset), "max_avant": int(avant.max()),
                                  "max_apres": int(np.rint(m).max()),
                                  "cellules_changees": int((np.rint(m) != avant).sum()),
                                  "role": P.ROLES[role][0] if role in P.ROLES else "", "role_cle": role,
                                  "source": "correction de l'expertise", "pourquoi": c["titre"]})
            S.log(f"Correction appliquée : {c['titre']}", "modif")
    r = _expertise()
    r["appliquees"] = [c["titre"] for c in choisies]
    return r


def _resume_log(nom):
    L = DG.lire_log(DG.chemin_log(nom))
    out = {}
    for c, d in zip(L["colonnes"][1:], L["donnees"][1:]):
        v = [x for x in d if x is not None]
        if v:
            out[c] = {"min": round(min(v), 2), "max": round(max(v), 2), "moyenne": round(sum(v) / len(v), 2)}
    return {"log": nom, "duree_s": (L["donnees"][0] or [0])[-1] if L["donnees"] else 0, "colonnes": out}


@app.post("/api/chat")
def chat(c: Chat):
    S.log(f"Toi : {c.message}", "chat")
    with PG.Tache("L'assistant IA réfléchit", type_="ia") as t:
        def trace(nom, args):
            t.avance(etape=f"utilise l'outil {nom}")
            S.log(f"IA → outil {nom} {args or ''}", "ia")
        if ia.sur_telephone():
            m = ia.modele_adapte(c.message, ia._niveau(c.message, S.base is not None))
        else:
            m = ia.MODELE
        t.avance(etape=f"modèle {m}")
        S.log(f"IA : {m} pour cette question" + ("" if ia.sur_telephone() else " (PC)"), "ia")
        rep = ia.discuter(c.historique, c.message, outils={**_outils(), **U.outils(S)}, trace=trace, fichier=S.base is not None, modele=m)
    S.log("IA : réponse envoyée", "ia")
    return {"reponse": rep}


def _contexte_vehicule():
    """Ce que MapGab sait du fichier ouvert : véhicule, calculateur, fiche technique Internet."""
    if S.base is None or not S.ident:
        return ""
    t = f"Fichier ouvert : {S.nom} — véhicule : {S.ident.get('vehicule_txt', '?')}"
    fams = S.ident.get("familles") or []
    if fams:
        t += f" — calculateur identifié dans le fichier : {fams[0]['famille']}"
    f = S.ident.get("fiche") or {}
    if f.get("valeurs"):
        t += f" — fiche technique (Internet, concordante) : {f['valeurs']}"
    try:
        t += U.contexte(S)
    except Exception:  # noqa
        pass
    return t


@app.post("/api/chat/flux")
def chat_flux(c: Chat):
    """Comme /api/chat, mais la réponse s'affiche au fur et à mesure. Les demandes qui ont besoin des outils de
    MapGab (carto ouverte, stage, banc…) passent par le mode complet et arrivent d'un bloc."""
    from fastapi.responses import StreamingResponse
    niveau = ia._niveau(c.message, S.base is not None)
    # 1) réponse sûre des bases (codes, calculs, véhicules, bibliothèque, questions connues), même avec une carto ouverte,
    #    sauf si la question porte sur ce fichier ; 2) sinon l'IA, avec ce que les bases savent
    from . import faits, qr
    direct = None
    if not ia.RETIENS.match(c.message) and not (S.base is not None and qr.FICHIER_OUVERT.search(c.message)):
        direct = faits.repondre(c.message) or qr.reponse_directe(c.message)
    if direct:
        S.log(f"Toi : {c.message}", "chat")
        S.log("IA : réponse immédiate (bases de MapGab)", "ia")
        rep = direct["r"].replace("**", "") + "\n\n" + qr.badge(direct)
        src = [x for x in direct.get("sources", []) if x not in ("référence technique",)][:3]
        rep += (" · source : " + ", ".join(src)) if src else ""
        ia.noter_echange(c.message, rep)
        return StreamingResponse(iter([rep]), media_type="text/plain; charset=utf-8")
    if niveau == "complet":
        def bloc():
            rep = chat(c)["reponse"]
            ia.noter_echange(c.message, rep)
            yield rep
            if ia.sur_telephone() and ia.AFFIRME.search(rep):
                yield "\n\n🔎 Vérification sur Internet…"
                yield "\r" + ia.verifier(c.historique, c.message, rep,
                                          ia.modele_adapte(c.message, "savoir"))
        return StreamingResponse(bloc(), media_type="text/plain; charset=utf-8")
    S.log(f"Toi : {c.message}", "chat")
    r = ia.RETIENS.match(c.message)
    if r and len(c.message[r.end():].strip()) > 3:            # « retiens que… » : gardé tout de suite
        ia.retenir(c.message[r.end():])
        S.log("Mémoire de l'IA : noté", "ia")
        return StreamingResponse(iter(["C'est noté, je m'en souviendrai."]), media_type="text/plain; charset=utf-8")
    m = ia.modele_adapte(c.message, niveau) if ia.sur_telephone() else ia.MODELE
    S.log(f"IA : {m} pour cette question (réponse en direct" + ("" if ia.sur_telephone() else ", PC") + ")", "ia")

    def flux():
        rep = ""
        if not ia.sur_telephone():
            from .signaler import memoire_libre_go
            libre = memoire_libre_go()
            if libre is not None and libre < 2.5:
                avert = (f"(⚠️ Le PC n'a que {libre:.1f} Go de mémoire libre : l'IA du PC va être très lente, voire "
                         "bloquée. Ferme les machines virtuelles WinOLS / ECM et les programmes lourds, ou relance "
                         "l'IA du téléphone.)\n\n")
                S.log(avert.strip("()\n"), "attention")
                yield avert
        for bout in ia.discuter_flux(c.historique, c.message, m, contexte=_contexte_vehicule()):
            rep += bout
            yield bout
        ia.noter_echange(c.message, rep)
        S.log("IA : réponse envoyée", "ia")
    return StreamingResponse(flux(), media_type="text/plain; charset=utf-8")


@app.post("/api/chat/clore")
def chat_clore(c: Chat):
    """« Nouvelle conversation » : ce qui doit durer est résumé en mémoire, en arrière-plan."""
    threading.Thread(target=ia.resumer_echanges, args=(lambda t: S.log(t, "ia"),), daemon=True).start()
    return {"ok": True}


class AnnulerTache(BaseModel):
    id: int


@app.post("/api/progression/annuler")
def progression_annuler(a: AnnulerTache):
    ok = PG.annuler(a.id)
    S.log("Arrêt demandé : le travail s'arrête et referme ce qu'il avait ouvert", "attention")
    return {"ok": ok}


@app.get("/api/progression")
def progression():
    return PG.liste()


@app.get("/api/evenements")
def evenements(depuis: int = 0):
    if not _SALUE["fait"]:                  # la page vient de s'afficher : bonjour (une fois par lancement)
        threading.Timer(1.5, _dire_bonjour).start()
        _SALUE["fait"] = True
    return [e for e in S.evts if e["n"] > depuis]


# ---------- diagnostic (AlfaLog intégré) ----------
from .diag import gestion as DG
from .diag.elm import lister_ports, ErreurElm
from . import lien_mobile as LM, MOBILE
from .diag.garde import Refus

DIAG = DG.Diagnostic(lambda t: S.log(t, "diag"))


# ---------- log de reconnaissance : proposé quand des cartes ne sont pas confirmées ----------
ROLES_A_CONFIRMER = ["demande_conducteur", "consigne_turbo", "consigne_rail"]   # les seuls qu'une consigne lue confirme


def _roles_a_confirmer():
    sures = {r["role"] for r in (S.reco or {}).values()
             if r.get("role") and (r.get("confiance", 0) >= 0.95 or r.get("source") in ("log", "profil", S.def_nom))}
    if S.defs:      # une vraie définition nomme déjà les cartes
        sures |= {r["role"] for r in (S.reco or {}).values() if r.get("role")}
    for role in P.ROLES:
        if P.adresses(S.profil, role) and S.sw in P.PROFILS_INTEGRES:
            sures.add(role)
    return [r for r in ROLES_A_CONFIRMER if r not in sures]


def profil_recu(sw):
    """L'autre appareil a identifié des cartes de ce logiciel (par log, le plus souvent). Si sa carto est ouverte ici, elle en
    profite tout de suite : profil, noms des cartes et logs qui restent à faire."""
    from . import reconnaissance as RC
    if S.base is None or not sw or sw != (P.cle_fichier(S.base) or ""):
        return
    neuf = P.charger(S.base)[1]
    with S.verrou:
        avant = {r: P.adresses(S.profil or {}, r) for r in P.ROLES}
        S.profil = neuf
    prouves = {r for f in _faits().values() if isinstance(f, dict) for r in f.get("confirmes", [])}
    cs = {}
    for c in S.cartes:
        cs.setdefault(c.offset, c)
    ajoutes, a_garder = [], []
    for r in P.ROLES:
        for a in P.adresses(neuf, r):
            c = cs.get(a)
            if a in avant[r] or c is None:
                continue
            source = "log" if r in prouves else "profil"
            a_garder.append((c, P.ROLES[r][0], "log (identification)" if r in prouves else "profil", r))
            S.reco[a] = {"nom": P.ROLES[r][0], "role": r, "confiance": 1.0, "source": source, "exemple": ""}
            ajoutes.append(P.ROLES[r][0].split(" (")[0])
    RC.profil_auto(S.reco, neuf)                          # et ce que MapGab suppose encore, comme à l'ouverture
    _preparer_plan_log(annoncer=False)
    if ajoutes:
        S.log(f"Cartes identifiées sur {'le PC' if MOBILE else 'le téléphone'}, ajoutées à la carto ouverte : "
              + ", ".join(dict.fromkeys(ajoutes)), "ok")
        base, ecu = S.base, (S.ident or {}).get("verdict", "")

        def garder():                                     # la bibliothèque est peut-être en train d'apprendre : on attend son tour
            for _ in range(10):
                try:
                    db = biblio._db()
                    try:
                        for c, nom, source, r in a_garder:
                            RC.ajouter(db, sw, ecu, c, base, nom, source, role=r)
                        db.commit()
                        return
                    finally:
                        db.close()
                except Exception as e:  # noqa — jamais bloquant
                    print("carte identifiée, bibliothèque occupée :", e)
                    time.sleep(30)
        threading.Thread(target=garder, daemon=True).start()


def _preparer_plan_log(annoncer=True):
    from . import identlog
    if S.base is None:
        S.plan_log = None
        return None
    roles = _roles_a_confirmer()
    if not roles:
        S.plan_log = None
        return None
    connecte = DIAG.session is not None
    lent = connecte and "KWP" in (getattr(DIAG.session, "nom", "") or "")
    pl = identlog.plan(roles, DIAG.canaux_dispo if connecte else None, lent=lent)
    pl["connecte"] = connecte
    pl["libelles"] = {r: P.ROLES[r][0] for r in roles}
    S.plan_log = pl
    if connecte and pl["canaux"]:
        DIAG.choisir(pl["canaux"])
    if annoncer:
        noms = ", ".join(P.ROLES[r][0].split(" (")[0].lower() for r in roles)
        if not connecte:
            S.log(f"Infos manquantes pour confirmer : {noms}. Un log de reconnaissance est prêt : branche l'interface "
                  "(onglet Diagnostic), les paramètres utiles seront cochés automatiquement.", "attention")
        else:
            S.log(f"Log de reconnaissance prêt : {len(pl['canaux'])} paramètres cochés. Lance-le dans l'onglet Diagnostic.", "attention")
            if pl["impossibles"]:
                S.log("Non confirmable avec cette connexion (paramètre absent) : "
                      + ", ".join(P.ROLES[r][0].split(" (")[0].lower() for r in pl["impossibles"])
                      + (f" — manque : {', '.join(pl['manquants'])}" if pl["manquants"] else ""), "attention")
    return pl


def _apres_connexion():
    if S.plan_log is not None or S.base is not None:
        _preparer_plan_log()


def _apres_log(nom):
    """Après chaque log : si des cartes restaient à confirmer, analyse automatique et validation des résultats sûrs."""
    from . import identlog
    ls = getattr(S, "log_stage", None)
    if S.base is not None and ls and f"stage{ls['stage']}_log{ls['numero']}_" in nom:
        return _analyser_log_stage(nom, ls)
    lp = getattr(S, "log_palier", None)
    if S.base is not None and lp and f"palier{lp}_" in nom:
        S.log_palier = None
        try:
            return _controler_palier(nom, lp)
        except Exception as e:  # noqa
            S.log(f"Contrôle du palier {lp} impossible : {e}", "attention")
            return
    if S.base is None or not S.plan_log:
        return
    attendus = set(S.plan_log["roles"])
    try:
        L = DG.lire_log(DG.chemin_log(nom))
        if len(L["donnees"][0]) < 30:
            S.log("Log trop court pour l'analyse (moins de 30 points) : refais-le un peu plus long", "attention")
            return
        S.log(f"Analyse automatique du log {nom}…", "biblio")
        with PG.Tache(f"Analyse du log {nom}", total=len(S.cartes)) as t:
            r = identlog.identifier(S.cartes, S.base, L, prog=lambda i, n: t.avance(fait=i, etape=f"carte {i}/{n}"))
        if r.get("erreur"):
            S.log("Analyse : " + r["erreur"], "attention")
            return
        for cs_ in r.get("qualite", {}).get("conseils", []):
            S.log("Qualité du log : " + cs_, "attention")
        confirmes, a_voir = [], []
        for c in r["cibles"]:
            if not c["candidats"]:
                S.log(f"{c['consigne']} : aucune carte ne la reproduit (couvre plus de régimes ou de charges)", "attention")
                continue
            k = c["candidats"][0]
            if k["certitude"] == "sûre" and c["role"] in P.ROLES and c["role"] in attendus:
                identlog_valider(Validation(offset=k["offset"], role=c["role"], nom=P.ROLES[c["role"]][0], log=nom, preuve=k.get("preuve")))
                confirmes.append(P.ROLES[c["role"]][0])
            else:
                a_voir.append(f"{c['consigne']} → {k['carte']} ({k['certitude']}, R² {k['r2']})")
        if confirmes:
            S.log("Confirmé et enregistré par le log : " + ", ".join(confirmes), "ok")
        for t in a_voir:
            S.log("À valider à la main (Diagnostic > Logs > Identifier) : " + t, "attention")
        S.dernier_identlog = {"log": nom, **r}
        reste = _preparer_plan_log(annoncer=False)
        if reste:
            S.log("Encore à confirmer : " + ", ".join(P.ROLES[x][0].split(" (")[0].lower() for x in reste["roles"])
                  + ". Refais un log en couvrant plus de régimes et de positions de pédale.", "attention")
        else:
            S.log("Toutes les cartes clés sont confirmées pour ce logiciel.", "ok")
    except Exception as e:  # noqa
        S.log(f"Analyse automatique du log impossible : {e}", "attention")


def _contexte_log():
    """Contexte anonyme d'un log : calculateur, logiciel, moteur, carto d'origine ou modifiée. Aucun nom, aucune date."""
    if S.base is None:
        return {}
    m = (S.profil or {}).get("moteur") or {}
    ctx = {"famille": _famille_ouverte(), "logiciel": S.sw or "", "cylindree": m.get("cylindree_cm3"),
           "cylindres": m.get("cylindres"), "puissance_origine": m.get("puissance_origine_ch"),
           "couple_origine": m.get("couple_origine_nm"), "stage": S.stage_applique}
    try:
        row = biblio._db().execute("SELECT chemin FROM fichiers WHERE logiciel=? AND est_ori=1 ORDER BY id LIMIT 1",
                                   (S.sw,)).fetchone() if S.sw else None
        if row and pc_fichiers.present(row[0]):
            ori = pc_fichiers.trouver(row[0]).read_bytes()
            if len(ori) == len(S.base):
                ctx["carto"] = "origine" if ori == bytes(S.base) else "modifiée"
    except Exception:  # noqa
        pass
    return ctx


def _noter_log(nom=None, L=None):
    """Chaque log pied au plancher enrichit le savoir de MapGab (résumé anonyme, partageable)."""
    try:
        from . import contributions as CB
        L = L or DG.lire_log(DG.chemin_log(nom))
        if CB.noter_mesures(L, _contexte_log()):
            S.log("Log résumé et ajouté au savoir de MapGab (anonyme, partageable dans l'onglet Bibliothèque)", "biblio")
    except Exception as e:  # noqa
        S.log(f"Résumé du log non enregistré : {e}", "attention")


def _apres_log_tout(nom):
    _noter_log(nom)
    return _apres_log(nom)


DIAG.apres_connexion = _apres_connexion
DIAG.apres_log = _apres_log_tout


# ---------- logs numérotés pour compléter le profil d'un stage ----------
PROFILS_LOGS = Path(__file__).resolve().parent.parent / "bibliotheque" / "profils_logs"


def _roles_ok():
    return {r for r in P.ROLES if P.adresses(S.profil or {}, r)} if S.profil else set()


def _faits():
    try:
        return json.loads((PROFILS_LOGS / f"{S.sw or 'inconnu'}.json").read_text(encoding="utf-8"))
    except Exception:  # noqa
        return {}


def _plan_stage(stage):
    from . import identlog
    connecte = DIAG.session is not None
    lent = connecte and "KWP" in (getattr(DIAG.session, "nom", "") or "")
    pl = identlog.plan_stage(stage, _roles_ok(), DIAG.canaux_dispo if connecte else None, lent, _faits(), _moteur_type())
    pl["connecte"] = connecte
    ls = getattr(S, "log_stage", None)
    pl["en_cours"] = ls["numero"] if ls and getattr(DIAG, "fichier", None) is not None else None
    pl["libelles"] = {r: P.ROLES[r][0] for r in P.ROLES}
    return pl


def _moteur_type():
    """Carburant, turbo ou atmosphérique, rampe ou non : voir motorisation.py."""
    from . import motorisation as MO
    i = S.ident or {}
    c = _carburant_sur()
    return MO.type_moteur("diesel" if c == "inconnu" else c, i.get("vehicule"), f"{i.get('verdict', '')} {(i.get('universel') or {}).get('famille', '')}")


def _absents():
    from . import motorisation as MO
    return MO.absents(_moteur_type())


def _carburant():
    """diesel / essence, d'après le profil de la famille du calculateur ouvert (diesel par défaut)."""
    try:
        from . import familles as FA
        d = FA.profil(" ".join(filter(None, [(S.ident or {}).get("verdict", ""),
                                              ((S.ident or {}).get("universel") or {}).get("famille", "")])))
        if d and d.get("carburant") == "essence":
            return "essence"
    except Exception:  # noqa
        pass
    return "diesel"


def _plan_seul():
    from . import identlog, motorisation as MO
    connecte = DIAG.session is not None
    lent = connecte and "KWP" in (getattr(DIAG.session, "nom", "") or "")
    pl = identlog.plan_seul(_roles_ok(), DIAG.canaux_dispo if connecte else None, lent, _faits(), _moteur_type())
    ls = getattr(S, "log_stage", None)
    pl.update(connecte=connecte, session=getattr(DIAG.session, "nom", "") if connecte else "",
              en_cours=ls["numero"] if ls and ls.get("stage") == "seul" and getattr(DIAG, "fichier", None) is not None else None,
              libelles={r: P.ROLES[r][0] for r in P.ROLES}, carburant=MO.nom(_moteur_type()),
              fichier=S.nom, logiciel=S.sw or "", calculateur=(S.ident or {}).get("verdict", ""))
    return pl


# ---------- « Tester ma carto » : essais courts, tranches gardées en mémoire ----------
def _vehicule_essai():
    v = (S.ident or {}).get("vehicule") or {}
    t = " ".join(str(v.get(k) or "") for k in ("marque", "modele", "moteur")).upper()
    for mots, cle in ((("ALFA", "GT"), "ALFA_GT"), (("LANCIA", "DELTA"), "DELTA3"), (("GOLF", "6"), "GOLF6"), (("POLO",), "POLO5")):
        if all(re.search(rf"\b{m}\b", t) for m in mots):
            return cle
    return "ESSENCE" if _carburant() == "essence" else "DIESEL"


def _rapport_essai(r=0):
    """Rapport choisi s'il est connu pour cette voiture (sans vitesse lue, il sert à calculer les chevaux)."""
    from .diag.calculs import VEHICULES
    l = VEHICULES[_vehicule_essai()]["rapports"]
    return r if 1 <= r <= len(l) and l[r - 1] > 0 else 0


def _banc_essai():
    try:
        return banc.banc(bytes(S.base), S.profil, data_origine=_origine_ouverte()["origine"])["modifie"]["points"]
    except Exception:  # noqa — profil incomplet : essai sans comparaison au banc
        return []


def _resultat_essai(test, pts):
    from . import essai as ES
    m = ES.charger(_cle(), test)
    tr = ES.tranches(test, m, _vehicule_essai(), m.get("rapport") or 0)
    v = ES.verdict(test, tr, (S.profil or {}).get("moteur"), pts)
    comp = []
    for a in ES.autres(S.sw or "inconnu", _cle(), test):
        comp.append({"carto": a.get("carto") or "autre carto",
                     "tranches": [x for x in ES.tranches(test, a, _vehicule_essai(), a.get("rapport") or 0) if x["etat"] == "ok"]})
    ail = _ailettes(tr, pts) if test == "turbo" else None
    if ail and ail["etat"] == "pret":                    # un bouton corrige : pas de conseil contraire à la main
        for p in v["phrases"]:
            p["texte"] = p["texte"].split(" Baisse la consigne turbo")[0].split(" Il est à sa limite")[0]
    return {"ailettes": ail, "test": test, "titre": ES.TESTS[test]["titre"], "question": ES.TESTS[test]["question"], "unite": ES.TESTS[test]["unite"],
            "tranches": tr, "verdict": v, "passages": len(m["passages"]), "cadence_s": m.get("cadence_s"),
            "reste": ES.consigne_conduite(tr), "comparaison": comp}


def _cartes_ailettes():
    """Cartes d'ailettes du fichier ouvert, cherchées une seule fois (indépendant des définitions chargées)."""
    from . import ailettes as AI
    if getattr(S, "_ailettes_cache", (None,))[0] != _cle():
        S._ailettes_cache = (_cle(), AI.reconnaitre(S.base, maps.trouver_cartes(bytes(S.base), courbes=True)))
    return S._ailettes_cache[1]


def _ailettes(tr, pts):
    """Réglage des ailettes proposé après l'essai turbo (jamais bloquant)."""
    from . import ailettes as AI
    from .expertise import effectif
    try:
        M = effectif({**P.MOTEUR_DEFAUT, **((S.profil or {}).get("moteur") or {})})
        r = AI.proposer(tr, bytes(S.base), _cartes_ailettes(), _origine_ouverte(), M["turbo_max_mbar"], pts)
    except Exception as x:  # noqa
        return {"etat": "doute", "texte": f"Ailettes : calcul impossible ({x}).", "zones": []}
    if r["etat"] == "pret":
        r["fait"] = any(e.get("source") == "ailettes (essai turbo)" for e in S.journal[:S.n_enregistre])
    return r


@app.post("/api/essai/ailettes")
def essai_ailettes():
    """Un seul clic : corrige les ailettes d'après l'essai et enregistre une nouvelle carto. L'originale n'est jamais touchée."""
    from . import ailettes as AI, essai as ES
    S.exige()
    if ES.SUIVI.get("actif"):
        raise HTTPException(400, "Termine d'abord l'essai en cours")
    m = ES.charger(_cle(), "turbo")
    r = _ailettes(ES.tranches("turbo", m, _vehicule_essai(), m.get("rapport") or 0), _banc_essai())
    if r["etat"] != "pret":
        raise HTTPException(400, r["texte"])
    with S.verrou:
        S.journal[:] = [e for e in S.journal if e.get("source") != "ailettes (essai turbo)"]
        lignes = AI.appliquer(S.travail, bytes(S.base), _cartes_ailettes(), r["zones"], _origine_ouverte()["origine"])
        S.journal += lignes
    st = re.search(r"stage\s*_?([1-4])", S.nom, re.I)
    e = enregistrer(Enregistrer(stage=st.group(1) if st else None))
    S.log(f"Ailettes du turbo corrigées d'après l'essai ({len(lignes)} cartes) : {e['fichier']}. Corrige le checksum, écris-la dans la "
          "voiture, ouvre-la ici, puis refais seulement l'essai Turbo.", "ok")
    return {"ok": True, "fichier": e["fichier"], "cartes": len(lignes)}


@app.get("/api/essai")
def essai_etat():
    """État des trois essais de la carto ouverte : tranches gardées, tranches à refaire, verdict."""
    from . import essai as ES
    if S.base is None:
        return {"ouvert": False}
    pts = _banc_essai()
    e = ES.SUIVI.get("essai") if ES.SUIVI.get("actif") else None
    return json.loads(json.dumps({
        "ouvert": True, "carto": S.nom, "actif": bool(e), "test": ES.SUIVI.get("test") if e else None,
        "etat": e.etat if e else None, "message": e.message if e else "", "perdu": bool(e and ES.SUIVI.get("perdu")),
        "cadence": round(DIAG.cadence, 1) if DIAG.session is not None else None, "connecte": DIAG.session is not None,
        "securite": ES.SECURITE, "essais": [_resultat_essai(t, pts) for t in ES.ORDRE]}, default=_f))


class EssaiLancer(BaseModel):
    test: str = "tout"                       # tout | turbo | injection | puissance
    rapport: int = 3


@app.post("/api/essai/lancer")
def essai_lancer(d: EssaiLancer):
    """Un seul clic : connexion, choix des paramètres, départ et arrêt automatiques. Seules les tranches manquantes sont mesurées."""
    from . import essai as ES
    S.exige()
    if ES.SUIVI.get("actif"):
        raise HTTPException(400, "Un essai est déjà en cours")
    if getattr(DIAG, "fichier", None) is not None:
        raise HTTPException(400, "Un log est en cours : arrête-le d'abord")
    if d.test != "tout" and d.test not in ES.TESTS:
        raise HTTPException(400, "Essai inconnu")
    if DIAG.session is None:
        try:
            port = json.loads(DERNIERE_CNX.read_text(encoding="utf-8")).get("port")
        except Exception:  # noqa — première utilisation
            port = None
        if _vehicule_essai() in ("ALFA_GT", "DELTA3") and port in [p["port"] for p in lister_ports()]:
            try:                                   # ce mode donne les pressions demandées, l'OBD standard non
                DIAG.connecter(port, "fiat", None, True)
                _noter_connexion(port, "fiat")
            except Exception as x:  # noqa
                S.log(f"Mode Fiat / Alfa / Lancia : pas de réponse ({x}), j'essaie l'OBD standard", "diag")
        if DIAG.session is None:
            _auto_connecter()
    file, refus = [], []
    for t in ES.ORDRE if d.test == "tout" else [d.test]:
        canaux, manque = ES.choisir_canaux(t, DIAG.canaux_dispo)
        if manque:
            refus.append(f"{ES.TESTS[t]['titre']} : il manque {', '.join(manque)}")
        else:
            file.append((t, canaux))
    if not file:
        raise HTTPException(400, "Cette connexion ne donne pas les bons paramètres (" + " ; ".join(refus) + "). Sur une Alfa, Fiat ou "
                            "Lancia, choisis le mode « Fiat / Alfa / Lancia » dans l'onglet Connexion.")
    for r in refus:
        S.log(f"Essai sauté — {r}", "attention")
    cle, nom, sw, veh, rap = _cle(), S.nom, S.sw, _vehicule_essai(), _rapport_essai(d.rapport)
    par = dict(file)

    def fin(test, e, complet):
        e.m["sw"] = sw
        ES.sauver(cle, test, e.m)
        if S.nom != nom:
            return
        r = _resultat_essai(test, _banc_essai())
        for p in r["verdict"]["phrases"]:
            S.log(f"Essai {r['titre'].lower()} : {p['texte']}", {"rouge": "danger", "orange": "attention"}.get(p["niveau"], "ok"))
        if complet:
            if test != "puissance":
                try:
                    AUTO["logs_vus"].add(ES.exporter(test, e.m, par[test], sw, DG.LOGS))
                except OSError as x:
                    S.log(f"Log de l'essai non exporté : {x}", "attention")
            annoncer(f"Essai {r['titre'].lower()} terminé. " + (r["verdict"]["phrases"][0]["texte"].split(". ")[0] + ".")
                     + (" Une correction automatique est prête, un clic suffit." if (r.get("ailettes") or {}).get("etat") == "pret" else ""))

    def travail():
        try:
            ES.executer(DIAG, [t for t, _ in file], lambda t: ES.Essai(t, par[t], cle, annoncer, nom, veh, rap), annoncer, S.log, fin)
            S.log("Essais terminés : tu peux débrancher l'interface. Les zones mesurées sont gardées en mémoire.", "ok")
        except Exception as x:  # noqa
            import traceback; traceback.print_exc()
            ES.SUIVI["actif"] = False
            S.log(f"Essai interrompu : {x}. Ce qui a été mesuré est gardé.", "attention")
    ES.SUIVI.update(actif=True, test=file[0][0], essai=ES.Essai(file[0][0], par[file[0][0]], cle, vehicule=veh, rapport=rap), perdu=False)
    threading.Thread(target=travail, daemon=True).start()
    S.log(f"Tester ma carto : {', '.join(ES.TESTS[t]['titre'].lower() for t, _ in file)}. {ES.SECURITE}", "diag")
    return {"ok": True, "sautes": refus}


@app.post("/api/essai/arreter")
def essai_arreter():
    from . import essai as ES
    ES.SUIVI["actif"] = False
    return {"ok": True}


class EssaiEffacer(BaseModel):
    test: str = ""


@app.post("/api/essai/effacer")
def essai_effacer(d: EssaiEffacer):
    """Oublie les mesures gardées (après une réparation, par exemple) pour repartir de zéro."""
    from . import essai as ES
    S.exige()
    if ES.SUIVI.get("actif"):
        raise HTTPException(400, "Arrête d'abord l'essai en cours")
    ES.effacer(_cle(), d.test if d.test in ES.TESTS else None)
    return {"ok": True}


@app.get("/api/log_seul")
def log_seul():
    if S.base is None:
        return {"ouvert": False}
    return {"ouvert": True, **_plan_seul()}


class LogSeul(BaseModel):
    numero: int
    canaux: list[str] | None = None
    nom: str = ""


@app.post("/api/log_seul/lancer")
def log_seul_lancer(l: LogSeul):
    S.exige()
    pl = _plan_seul()
    if not pl["connecte"]:
        _auto_connecter()
        pl = _plan_seul()
    item = next((e for c in pl["categories"] for e in c["etapes"] if e["numero"] == l.numero), None)
    if not item:
        raise HTTPException(400, "Étape inconnue pour ce calculateur")
    if l.canaux:
        dispo = {c["id"] for c in DIAG.canaux_dispo}
        choix = [c for c in l.canaux if c in dispo]
        if choix:
            item["canaux"] = choix
    if not item["canaux"]:
        raise HTTPException(400, "Cette connexion ne donne aucun des paramètres utiles : " + ", ".join(item["manquants"]))
    DIAG.choisir(item["canaux"])
    S.log_stage = {"stage": "seul", "numero": l.numero, "roles": item["roles"], "titre": item["titre"]}
    nom = re.sub(r"[^\w\-]+", "_", l.nom.strip())[:40] if l.nom.strip() else item["nom_log"]
    f = _diag(DIAG.demarrer_log, f"stageseul_log{l.numero}_{S.sw or 'fichier'}_{nom}")
    S.log(f"Log seul, étape {item['ordre']} ({item['titre']}) démarré : {len(item['canaux'])} paramètres. "
          f"{item['conduite']}", "diag")
    return {"fichier": f}


@app.get("/api/stage/plan")
def stage_plan(stage: str = "1"):
    S.exige()
    return _plan_stage(stage)


class LogStage(BaseModel):
    stage: str
    numero: int
    canaux: list[str] | None = None      # paramètres cochés par l'utilisateur (sinon : présélection)


DERNIERE_CNX = Path(__file__).resolve().parent.parent / "bibliotheque" / "diag_derniere.json"


def _noter_connexion(port, mode):
    try:
        DERNIERE_CNX.write_text(json.dumps({"port": port, "mode": mode}), encoding="utf-8")
    except Exception:  # noqa
        pass


def _auto_connecter():
    """Branche-toi tout seul : dernier port qui a marché, puis chaque port série (OBD générique + protocole constructeur)."""
    try:
        der = json.loads(DERNIERE_CNX.read_text(encoding="utf-8"))
    except Exception:  # noqa
        der = {}
    ports = [p["port"] for p in _ports_tries() if not p.get("douteux")]
    essais = ([(der["port"], der.get("mode", "obd"))] if der.get("port") in ports else []) + \
             [(p, der.get("mode", "obd")) for p in ports if p != der.get("port")]
    if not essais:
        raise HTTPException(400, "Aucune interface OBD trouvée : branche-la (ou associe-la en Bluetooth) et mets le contact")
    for port, mode in essais:
        try:
            S.log(f"Connexion automatique à l'interface ({port})…", "diag")
            _noter_connexion(port, DIAG.connecter_auto(port, mode, constructeur=True))
            return
        except Exception as e:  # noqa
            S.log(f"{port} : pas de réponse ({str(e) or type(e).__name__})", "diag")
    raise HTTPException(400, "L'interface ne répond pas : vérifie qu'elle est branchée, contact mis (ou moteur tournant)")


@app.post("/api/stage/log")
def stage_log(l: LogStage):
    S.exige()
    pl = _plan_stage(l.stage)
    item = next((x for x in pl["logs"] if x["numero"] == l.numero), None)
    if not item:
        raise HTTPException(400, "Ce log n'est plus nécessaire : les cartes correspondantes sont connues")
    if not pl["connecte"]:
        _auto_connecter()
        pl = _plan_stage(l.stage)
        item = next((x for x in pl["logs"] if x["numero"] == l.numero), None)
        if not item:
            raise HTTPException(400, "Ce log n'est plus nécessaire")
    if l.canaux:
        dispo = {c["id"] for c in DIAG.canaux_dispo}
        choix = [c for c in l.canaux if c in dispo]
        if choix:
            item["canaux"] = choix
    if not item["canaux"]:
        raise HTTPException(400, "Cette connexion ne donne aucun des paramètres utiles : " + ", ".join(item["manquants"]))
    DIAG.choisir(item["canaux"])
    S.log_stage = {"stage": l.stage, "numero": l.numero, "roles": item["roles"], "titre": item["titre"]}
    f = _diag(DIAG.demarrer_log, f"stage{l.stage}_log{l.numero}_{S.sw or 'fichier'}")
    S.log(f"Log {l.numero} ({item['titre']}) démarré : {len(item['canaux'])} paramètres. {item['conduite']}", "diag")
    return {"fichier": f}


def _analyser_log_stage(nom, ls):
    from . import identlog
    try:
        L = DG.lire_log(DG.chemin_log(nom))
        if len(L["donnees"][0]) < 30:
            S.log(f"Log {ls['numero']} trop court (moins de 30 mesures) : refais-le un peu plus long", "attention")
            return
        with PG.Tache(f"Analyse du log {ls['numero']} ({ls['titre']})", total=len(S.cartes)) as t:
            r = identlog.identifier(S.cartes, S.base, L, prog=lambda i, n: t.avance(fait=i, etape=f"carte {i}/{n}"))
        for c_ in r.get("qualite", {}).get("conseils", []):
            S.log("Qualité du log : " + c_, "attention")
        confirmes, a_voir = [], []
        for c in r.get("cibles", []):
            if c["role"] not in ls["roles"] or not c["candidats"]:
                continue
            k = c["candidats"][0]
            # rôle à plusieurs cartes (ex. 2 limiteurs de fumée identiques) : les jumelles parfaites comptent toutes
            jumelles = [x for x in c["candidats"] if P.ROLES[c["role"]][1] and k["r2"] > 0.99 and x["r2"] >= k["r2"] - 0.002]
            if k["certitude"] == "sûre" or len(jumelles) > 1:
                for x in (jumelles if len(jumelles) > 1 else [k]):
                    identlog_valider(Validation(offset=x["offset"], role=c["role"], nom=P.ROLES[c["role"]][0], log=nom, preuve=x.get("preuve")))
                confirmes.append(c["role"])
            else:
                a_voir.append(f"{P.ROLES[c['role']][0]} → {k['carte']} ({k['certitude']}, R² {k['r2']})")
        import datetime
        faits = _faits()
        faits[str(ls["numero"])] = {"date": datetime.datetime.now().strftime("%d/%m %H:%M"), "log": nom,
                                    "confirmes": confirmes, "a_valider": a_voir}
        PROFILS_LOGS.mkdir(parents=True, exist_ok=True)
        (PROFILS_LOGS / f"{S.sw or 'inconnu'}.json").write_text(json.dumps(faits, ensure_ascii=False), encoding="utf-8")
        if confirmes:
            S.log(f"Log {ls['numero']} : confirmé et ajouté au profil : " + ", ".join(P.ROLES[x][0] for x in confirmes), "ok")
        for t_ in a_voir:
            S.log(f"Log {ls['numero']} : à valider à la main (onglet Stage) : {t_}", "attention")
        manquants = [x for x in ls["roles"] if x not in confirmes]
        if manquants and not a_voir:
            S.log(f"Log {ls['numero']} : aucune carte ne reproduit le comportement mesuré pour "
                  + ", ".join(P.ROLES[x][0] for x in manquants) + ". Refais-le en suivant bien la conduite indiquée.", "attention")
        if ls["stage"] == "seul":                     # log seul : on enchaîne sur l'étape suivante
            ps = _plan_seul()
            suivant = next((e for c in ps["categories"] for e in c["etapes"] if not e["fait"]), None)
            annoncer(f"Analyse du log {ls['numero']} terminée."
                     + (f" Étape suivante : {suivant['titre']}." if suivant else " Toutes les étapes sont faites."))
            S.log_stage = None
            return
        reste = _plan_stage(ls["stage"])
        if not reste["manque"]:
            S.log(f"Profil complet : le stage {ls['stage']} peut être appliqué.", "ok")
            annoncer(f"Profil complet. Le stage {ls['stage']} peut être appliqué.")
        else:
            suivant = reste["logs"][0] if reste["logs"] else None
            annoncer(f"Analyse du log {ls['numero']} terminée." + (f" Prochain : log {suivant['numero']}." if suivant else ""))
        S.log_stage = None
    except Exception as e:  # noqa
        S.log(f"Analyse du log {ls.get('numero')} impossible : {e}", "attention")


@app.get("/api/log_reco")
def log_reco():
    if S.base is None:
        return {"plan": None}
    return {"plan": _preparer_plan_log(annoncer=False)}


@app.post("/api/log_reco/lancer")
def log_reco_lancer():
    pl = _preparer_plan_log(annoncer=False)
    if not pl:
        raise HTTPException(400, "Rien à confirmer pour ce fichier")
    if not pl["connecte"]:
        raise HTTPException(400, "Connecte d'abord l'interface (onglet Diagnostic > Connexion)")
    if not pl["canaux"]:
        raise HTTPException(400, "Cette connexion ne donne aucun paramètre utile : " + ", ".join(pl["manquants"]))
    DIAG.choisir(pl["canaux"])
    f = _diag(DIAG.demarrer_log, f"reconnaissance_{S.sw or 'fichier'}")
    S.log(f"Log de reconnaissance démarré ({len(pl['canaux'])} paramètres). {identlog_conseil()}", "diag")
    return {"fichier": f}


def identlog_conseil():
    from . import identlog
    return identlog.CONSEIL_CONDUITE


def _diag(f, *a):
    try:
        return f(*a)
    except (ErreurElm, Refus) as e:
        raise HTTPException(400, str(e))


def _ports_tries():
    """Le port de la dernière connexion réussie d'abord, puis les liaisons Bluetooth et USB ; les ports internes du PC à la fin."""
    try:
        der = json.loads(DERNIERE_CNX.read_text(encoding="utf-8")).get("port")
    except Exception:  # noqa
        der = None

    def rang(p):
        interne = re.search(r"active management|\bSOL\b|\(LPT|printer|imprimante", p["description"], re.I)
        return 0 if p["port"] == der else 4 if p.get("douteux") else 3 if interne else 1 if p["bluetooth"] else 2
    return [{**p, "derniere": p["port"] == der} for p in sorted(lister_ports(), key=rang)]


@app.get("/api/diag/ports")
def diag_ports():
    return {"ports": _ports_tries(), "ecus": DIAG.ecus()}


class Connexion(BaseModel):
    port: str = ""
    mode: str = "obd"        # obd | fiat | demo
    ecu: str | None = None
    constructeur: bool = True   # chercher le protocole constructeur sur Internet (OBDb)


@app.post("/api/diag/connecter")
def diag_connecter(c: Connexion):
    if c.mode != "demo" and not c.port:
        raise HTTPException(400, "Choisis le port COM de ton interface")
    r = _diag(DIAG.connecter, c.port, c.mode, c.ecu, c.constructeur)
    if c.mode != "demo":
        _noter_connexion(c.port, c.mode)
    return r


@app.get("/api/diag/constructeur/modeles")
def diag_modeles():
    from .diag import constructeur as CST
    m = (DIAG.constructeur or {}).get("marque")
    return {"marque": m, "actuel": (DIAG.constructeur or {}).get("depot"),
            "modeles": CST.depots(m, log=lambda t: S.log(t, "diag")) if m else []}


class Depot(BaseModel):
    depot: str = ""


@app.post("/api/diag/constructeur")
def diag_choisir_constructeur(d: Depot):
    return _diag(DIAG.changer_constructeur, d.depot)


@app.post("/api/diag/deconnecter")
def diag_deconnecter():
    DIAG.deconnecter()
    S.log("Interface déconnectée", "diag")
    return {"ok": True}


@app.get("/api/diag/etat")
def diag_etat():
    if DIAG.session is None and LM.voiture_du_telephone():      # voiture reliée au téléphone : ses mesures s'affichent ici
        return {**LM.distant("/direct/etat"), "telephone": True}
    return DIAG.etat()


@app.get("/api/diag/direct")
def diag_direct(depuis: float = 0):
    if DIAG.session is None and LM.voiture_du_telephone():
        return LM.distant(f"/direct?depuis={depuis}")
    return DIAG.lecture(depuis)


class Canaux(BaseModel):
    ids: list[str]


@app.post("/api/diag/canaux")
def diag_canaux(c: Canaux):
    return {"actifs": DIAG.choisir(c.ids)}


class NomLog(BaseModel):
    nom: str = ""


@app.post("/api/diag/log/demarrer")
def diag_log_on(n: NomLog):
    if DIAG.session is None and LM.voiture_du_telephone():      # enregistré dans le téléphone, puis reçu ici tout seul
        return LM.distant("/log/demarrer", {"nom": n.nom})
    return {"fichier": _diag(DIAG.demarrer_log, n.nom)}


@app.post("/api/diag/log/arreter")
def diag_log_off():
    if DIAG.session is None and LM.voiture_du_telephone():
        return LM.distant("/log/arreter", {})
    DIAG.arreter_log()
    return {"ok": True}


@app.get("/api/diag/logs")
def diag_logs():
    return DG.lister_logs()


@app.get("/api/diag/log")
def diag_log(nom: str):
    p = DG.chemin_log(nom)
    if not p.exists():
        raise HTTPException(404, "Log introuvable")
    return DG.lire_log(p)


@app.post("/api/diag/log/importer")
def diag_log_importer(f: UploadFile = File(...), strict: bool = False):
    """Log de n'importe quel logiciel : lu, traduit au format de MapGab et rangé dans logs_importes (l'original est gardé
    dans « originaux »). La carto ouverte n'est PAS réglée d'office : ce log vient peut-être d'une autre voiture.
    strict : refuse aussi un tableau sans temps ni paramètre moteur (fichier glissé dans la fenêtre)."""
    from . import lecture_log as LL, maj
    nom = Path(f.filename or "log.csv").name
    propre = re.sub(r"[^\w .()+-]", "_", maj.VIN.sub("VIN", re.sub(r"[_]+", " ", Path(nom).stem))).strip()[:80] or "log"
    d = DG.IMPORTES / "originaux"
    d.mkdir(parents=True, exist_ok=True)
    octets = f.file.read(LL.MAX_OCTETS + 1)
    ori, k = d / (propre + Path(nom).suffix.lower()), 2
    while ori.exists() and ori.read_bytes() != octets:            # autre log du même nom : les deux sont gardés
        ori, k = d / f"{propre} ({k}){Path(nom).suffix.lower()}", k + 1
    neuf = not ori.exists()
    ori.write_bytes(octets)
    try:
        L = LL.lire(ori)
        if strict and (L["colonnes"][0] != "Temps (s)" or not L["reconnus"]):
            raise LL.ErreurLog("Ce fichier n'a pas l'air d'être un log.")
    except LL.ErreurLog as e:
        if neuf:
            ori.unlink(missing_ok=True)
        if not strict:
            S.log(f"Log non importé ({nom}) : {e}", "attention")
        raise HTTPException(400, str(e))
    dst = DG.IMPORTES / (ori.stem + ".csv")
    AUTO.setdefault("logs_vus", set()).add(dst.name)
    LL.ecrire(L, dst)
    t = L["donnees"][0]
    duree = t[-1] if L["colonnes"][0] == "Temps (s)" else 0
    S.log(f"Log importé : {dst.name} ({L['source']}) — {len(L['reconnus'])} paramètres reconnus, {len(L['inconnus'])} autres, "
          f"{len(t)} mesures", "diag")
    return {"nom": dst.name, "source": L["source"], "mesures": len(t), "duree_s": round(duree, 1),
            "cadence_s": round(duree / max(1, len(t) - 1), 2), "reconnus": L["reconnus"], "inconnus": L["inconnus"],
            "remarques": L["remarques"], "carto": S.nom if S.base is not None else ""}


class LogAnalyser(BaseModel):
    nom: str


@app.post("/api/diag/log/analyser")
def diag_log_analyser(b: LogAnalyser):
    """L'utilisateur confirme que ce log importé vient de la voiture de la carto ouverte : même analyse qu'un log MapGab."""
    S.exige()
    if not DG.chemin_log(b.nom).exists():
        raise HTTPException(404, "Log introuvable")
    if AUTO["en_cours"]:
        raise HTTPException(409, "Une analyse est déjà en cours : attends qu'elle se termine.")
    _noter_log(b.nom)
    threading.Thread(target=auto_log, args=(b.nom,), daemon=True).start()
    return {"ok": True}


def _historique(module, genre, l, marque="", ok=True):
    """Note ce qui vient d'être lu ou effacé dans l'historique de la voiture, et le rappelle sur chaque fiche."""
    from .diag import historique as HI
    try:
        r = HI.noter(DIAG.ident, DIAG.mode, marque or DIAG.marque(), module, genre, l, ok)
        return [{**f, "passe": r.get(f["code"])} for f in l]
    except Exception as e:  # noqa — jamais bloquant : la lecture passe avant
        S.log(f"Historique des défauts non enregistré : {e}", "attention")
        return l


def _nom_module(m):
    return "moteur" if m["adresse"] == "10" else m["nom"]


@app.get("/api/diag/historique")
def diag_historique(cle: str = ""):
    from .diag import historique as HI
    return HI.voir(cle)


class VoitureHisto(BaseModel):
    cle: str
    nom: str = ""


@app.post("/api/diag/historique/nommer")
def diag_historique_nommer(v: VoitureHisto):
    from .diag import historique as HI
    cle = HI.nommer(v.cle, v.nom)
    if not cle:
        raise HTTPException(400, "Donne un nom à la voiture")
    return HI.voir(cle)


@app.post("/api/diag/historique/oublier")
def diag_historique_oublier(v: VoitureHisto):
    from .diag import historique as HI
    HI.oublier(v.cle)
    return HI.voir()


@app.get("/api/diag/defauts")
def diag_defauts(marque: str = "", essence: bool = False, modele: str = ""):
    from .diag import codes_web as CW
    l = _diag(lambda: DIAG.defauts(marque, essence))
    return _historique("moteur", "lecture", [CW.completer(f, DIAG.base_defauts, marque or DIAG.marque(), modele) for f in l], marque)


@app.get("/api/diag/codes")
def diag_codes(q: str = "", marque: str = "", essence: bool = False, modele: str = ""):
    """Recherche dans la base multimarque, sans voiture branchée : codes (« P0299 P0401 ») ou mots (« pression fap »)."""
    from .diag import defauts as DF
    b = DIAG.base_defauts
    r = b.chercher(q, marque or DIAG.marque(), essence=essence)
    import re as _re
    codes = [c for c in _re.split(r"[\s,;/]+", q.upper()) if DF.CODE.match(c)]
    if codes:
        from .diag import codes_web as CW
        r = [CW.completer(f, b, marque or DIAG.marque(), modele) for f in r]
    return {"resultats": r, "detail": bool(codes), "conseil": b.ensemble(codes)}


class CodeWeb(BaseModel):
    code: str
    marque: str = ""
    modele: str = ""
    forcer: bool = False


@app.post("/api/diag/codes/internet")
def diag_code_internet(d: CodeWeb):
    """Définition d'un code de marque inconnu, cherchée une seule fois puis gardée en mémoire."""
    from .diag import codes_web as CW
    r = CW.chercher(d.code, d.marque or DIAG.marque(), d.modele, forcer=d.forcer)
    if r["etat"] == "trouve":
        S.log(f"{d.code} : définition trouvée sur Internet et gardée en mémoire", "diag")
    return r


class AvisCode(BaseModel):
    code: str
    marque: str = ""
    modele: str = ""
    avis: str
    libelle: str = ""


@app.post("/api/diag/codes/avis")
def diag_code_avis(d: AvisCode):
    from .diag import codes_web as CW
    if d.avis not in ("juste", "faux"):
        raise HTTPException(400, "Avis inconnu")
    return {"ok": CW.noter(d.code, d.marque or DIAG.marque(), d.modele, d.avis, d.libelle)}


@app.get("/api/diag/marques")
def diag_marques(marque: str = ""):
    from .diag import defauts as DF
    b = DIAG.base_defauts
    from .diag import listes as LI
    m = DIAG.marque() if DIAG.session is not None else ""
    LI.en_fond(marque or m, log=lambda t: S.log(t, "diag"))         # une page par marque, une fois tous les quatre mois
    codes = {k: len(set(LI.index(k)) | {c for c, x in (b.m.get(k) or {}).items() if x[0]}) for k in DF.GROUPES}
    return {"marques": [{"cle": k, "nom": v[0], "codes": codes[k]} for k, v in DF.GROUPES.items()],
            "reconnue": DF.groupe(m), "nombre": {"generiques": b.nombre()["generiques"], "constructeur": sum(codes.values())}, "listes": dict(LI.ETAT)}


@app.get("/api/diag/explorer")
def diag_explorer(marque: str = "", famille: int = -1, q: str = "", debut: int = 0):
    """Codes rangés par famille, pour parcourir ou filtrer pendant la frappe."""
    from .diag import listes as LI
    return LI.explorer(DIAG.base_defauts, marque or DIAG.marque(), famille, q, 60, debut)


class Confirmation(BaseModel):
    confirme: bool = False
    marque: str = ""
    modele: str = ""
    essence: bool = False


@app.post("/api/diag/defauts/effacer")
def diag_effacer(c: Confirmation):
    if not c.confirme:
        raise HTTPException(400, "Confirmation requise")
    from .diag import codes_web as CW
    r = _diag(lambda: DIAG.effacer_et_verifier(c.marque, c.essence))
    r["restants"] = _historique("moteur", "effacement", [CW.completer(f, DIAG.base_defauts, c.marque or DIAG.marque(), c.modele)
                                                         for f in r["restants"]], c.marque, r["ok"])
    return r


class Rapide(BaseModel):
    port: str = ""
    mode: str = ""
    ecu: str | None = None
    marque: str = ""
    modele: str = ""
    essence: bool = False


@app.post("/api/diag/rapide")
def diag_rapide(d: Rapide):
    """Connexion si besoin + lecture des défauts, en un geste. Port et mode : ceux de la dernière connexion réussie."""
    from .diag import codes_web as CW
    port, mode = d.port, d.mode or "obd"
    if DIAG.session is None and mode != "demo":
        try:
            der = json.loads(DERNIERE_CNX.read_text(encoding="utf-8"))
        except Exception:  # noqa
            der = {}
        ports = [p["port"] for p in lister_ports() if not p.get("douteux")]
        if not port or port not in ports:
            port = der["port"] if der.get("port") in ports else (ports[0] if len(ports) == 1 else "")
        if not d.mode and der.get("mode") in ("obd", "fiat"):
            mode = der["mode"]
        if not port:
            raise HTTPException(400, "Choisis le port de ton interface dans l'onglet Connexion" if ports else
                                "Aucune interface trouvée : branche-la (ou associe-la en Bluetooth) et mets le contact")
    neuf = DIAG.session is None
    l, temps = _diag(lambda: DIAG.rapide(port, mode, d.ecu, d.marque, d.essence, auto=not d.mode))
    if neuf and mode != "demo":
        _noter_connexion(port, DIAG.mode or mode)
    l = _historique("moteur", "lecture", [CW.completer(f, DIAG.base_defauts, d.marque or DIAG.marque(), d.modele) for f in l], d.marque)
    return {"defauts": l, "temps": temps, "etat": DIAG.etat()}


@app.post("/api/diag/modules/scanner")
def diag_scanner(complet: bool = False):
    from .diag import codes_web as CW
    r = _diag(lambda: DIAG.scanner(complet))
    return [{**m, "defauts": _historique(_nom_module(m), "lecture", [CW.completer(f, DIAG.base_defauts, DIAG.marque() or "FIAT")
                                                                     for f in m["defauts"]])} for m in r]


@app.post("/api/diag/modules/effacer_tout")
def diag_effacer_modules(c: Confirmation):
    if not c.confirme:
        raise HTTPException(400, "Confirmation requise")
    return [{**m, "restants": _historique(_nom_module(m), "effacement", m["restants"], ok=m["ok"])} for m in _diag(DIAG.effacer_modules)]


class Module(BaseModel):
    adresse: str
    confirme: bool = False


@app.post("/api/diag/modules/effacer")
def diag_effacer_module(m: Module):
    if not m.confirme:
        raise HTTPException(400, "Confirmation requise")
    ok = _diag(DIAG.effacer_module, m.adresse)
    r = DIAG.dernier_effacement
    _historique(_nom_module(r), "effacement", r["restants"], ok=ok)
    return {"ok": ok}


@app.get("/api/diag/vehicules")
def diag_vehicules():
    from .diag.calculs import VEHICULES
    return VEHICULES


@app.get("/api/diag/tirage")
def diag_tirage(log: str, vehicule: str = "ALFA_GT", rapport: int = 0):
    """Puissance mesurée sur route (tirage), comparée au banc virtuel du fichier ouvert si disponible."""
    from .diag.calculs import puissance_route
    r = puissance_route(DG.lire_log(DG.chemin_log(log)), vehicule, rapport,
                        pertes=(S.profil or {}).get("moteur", {}).get("pertes_transmission", 0.15))
    if "erreur" in r:
        raise HTTPException(400, r["erreur"])
    if S.base is not None and S.profil and not P.manquants(S.profil):
        try:
            b = banc.banc(bytes(S.travail), S.profil, data_origine=_origine_ouverte()["origine"])
            r["banc"] = [{"regime": p["regime"], "ch": round(p["puissance_ch"], 1)} for p in b["modifie"]["points"]]
        except ValueError:
            pass
    S.log(f"Tirage {log} : pic estimé {r['pic']['ch_moteur']:.0f} ch moteur ({r['pic']['ch_roue']:.0f} ch roue) à {r['pic']['regime']:.0f} tr/min", "banc")
    return r


@app.get("/api/identlog")
def identlog_lancer(log: str):
    """Identifie les cartes du fichier ouvert en les comparant aux consignes relevées dans un log."""
    from . import identlog
    S.exige()
    L = DG.lire_log(DG.chemin_log(log))
    S.log(f"Identification par log ({log}) : comparaison de {len(S.cartes)} cartes aux consignes…", "biblio")
    with PG.Tache(f"Identification par log ({log})", total=len(S.cartes)) as t:
        r = identlog.identifier(S.cartes, S.base, L, prog=lambda i, n: t.avance(fait=i, etape=f"carte {i}/{n}"))
    if r.get("erreur"):
        raise HTTPException(400, r["erreur"])
    for cs_ in r.get("qualite", {}).get("conseils", []):
        S.log("Qualité du log : " + cs_, "attention")
    for c in r["cibles"]:
        if c["candidats"]:
            k = c["candidats"][0]
            S.log(f"{c['consigne']} → {k['carte']} (R² {k['r2']}, {k['certitude']})", "ok" if k["certitude"] == "sûre" else "biblio")
        else:
            S.log(f"{c['consigne']} : aucune carte ne la reproduit (consigne corrigée ou carte non détectée)", "attention")
    return r


class Validation(BaseModel):
    offset: int
    role: str
    nom: str
    log: str = ""                 # log qui l'a prouvée
    preuve: dict | None = None    # points anonymes du log (certificat.py)


def _certificat(v):
    """(partageable, preuve) : la preuve n'accompagne la carte que si le log a été fait et signé par MapGab. Un log pris sur
    une voiture dont le logiciel n'est pas celui du fichier ouvert reste valable ici, mais n'est pas partagé."""
    from . import certificat as CE
    try:
        f = CE.lire(DG.chemin_log(v.log)) if v.log else None
    except Exception:  # noqa
        f = None
    if f and f.get("logiciel_voiture") and S.sw and f["logiciel_voiture"] != S.sw:
        S.log(f"Le logiciel lu dans la voiture ({f['logiciel_voiture']}) n'est pas celui du fichier ouvert ({S.sw}) : la carte est "
              "gardée ici, mais pas partagée", "attention")
        return False, None
    return True, v.preuve if f and CE.valable(v.preuve) else None


@app.post("/api/identlog/valider")
def identlog_valider(v: Validation):
    """La carte validée reçoit son nom (et son rôle) : profil + base de reconnaissance."""
    from . import reconnaissance as RC
    S.exige()
    c = S.carte(v.offset)
    if v.role in P.ROLES:
        cartes = S.profil.setdefault("cartes", {})
        if P.ROLES[v.role][1]:
            l = cartes.setdefault(v.role, [])
            if hex(c.offset) not in [x.lower() for x in l]:
                l.insert(0, hex(c.offset))
        else:
            cartes[v.role] = hex(c.offset)
        P.confirmer(S.profil, v.role, c.offset if P.ROLES[v.role][1] else None)
        P.sauver(S.sw, S.profil)
    db = biblio._db()
    RC.ajouter(db, S.sw or "", (S.ident or {}).get("verdict", ""), c, S.base, v.nom, "log (identification)",
               role=v.role if v.role in P.ROLES else "")
    db.commit()
    S.reco[c.offset] = {"nom": v.nom, "role": v.role if v.role in P.ROLES else "", "confiance": 1.0,
                        "source": "log", "exemple": ""}
    try:
        from . import savoir
        savoir.confirmer_par_log(S.base, c, v.nom, v.role if v.role in P.ROLES else "")
    except Exception as e:  # noqa
        S.log(f"Connaissance non enregistrée : {e}", "attention")
    if v.role in P.ROLES:                         # partageable : rôle prouvé par un log (nom générique MapGab)
        try:
            from . import contributions as CB
            partage, preuve = _certificat(v)
            if partage:
                CB.noter_role(S.sw, _famille_ouverte(), c, v.role, P.ROLES[v.role][0], preuve=preuve)
        except Exception as e:  # noqa
            S.log(f"Contribution non enregistrée : {e}", "attention")
    S.log(f"{c.nom} validée comme « {v.nom} » — ajoutée au profil et à la bibliothèque", "ok")
    return {"ok": True}


# ---------- comparaison WinOLS ----------
@app.post("/api/winols/lire")
def winols_lire():
    from . import winols
    S.exige()
    liste, diag = winols.lire_fenetre()
    S.log(f"Lecture de WinOLS : {diag}", "biblio" if liste else "attention")
    if not liste:
        raise HTTPException(400, "Liste WinOLS non lue : " + diag + ". Ouvre le projet dans WinOLS, déplie « Cartes potentielles », "
                                 "et lance MapGab avec lancer_admin.bat si WinOLS est en administrateur. Sinon, colle la liste.")
    winols.sauver(_cle(), liste)
    return winols_comparer()


class Texte(BaseModel):
    texte: str


@app.post("/api/winols/coller")
def winols_coller(t: Texte):
    from . import winols
    S.exige()
    liste = winols.analyser_texte(t.texte)
    if not liste:
        raise HTTPException(400, "Aucune ligne reconnue (format attendu : adresse puis type, ex. 1C1674 Carte \"Bosch II 16\")")
    winols.sauver(_cle(), liste)
    S.log(f"Liste WinOLS collée : {len(liste)} cartes", "biblio")
    return winols_comparer()


@app.get("/api/winols/comparer")
def winols_comparer():
    from . import winols
    S.exige()
    liste = winols.charger(_cle(), meme_incomplete=True)
    if not liste:
        raise HTTPException(404, "Pas encore de liste WinOLS pour ce logiciel")
    r = winols.comparer(S.cartes, liste, S.base, S.reco)
    try:
        biblio.apprendre_winols(S.base, [c for c in S.cartes if not isinstance(c, DF.CarteDef)], r, S.reco,
                                log=lambda t: S.log(t, "biblio"))
        biblio.noter_identifications(S.base, "winols", r)
    except Exception as e:  # noqa
        S.log(f"Apprentissage WinOLS non enregistré : {e}", "attention")
    rs = r["resume"]
    S.log(f"WinOLS / MapGab : {rs['commune']} communes, {rs['désaccord']} désaccords, {rs['WinOLS seul']} WinOLS seul, "
          f"{rs['MapGab seul']} MapGab seul", "biblio")
    return r


@app.get("/api/carte/{off}/points")
def carte_points(off: int, log: str, cx: str = "", cy: str = ""):
    """Points de fonctionnement d'un log, à superposer sur une carte (axes choisis ou devinés)."""
    S.exige()
    c = S.carte(off)
    L = DG.lire_log(DG.chemin_log(log))
    cols = L["colonnes"]
    def devine(unites, mots):
        for i, n in enumerate(cols):
            if any(m in n.lower() for m in mots):
                return n
        return ""
    ux = (getattr(c, "unite_x", "") or "").lower()
    uy = (getattr(c, "unite_y", "") or "").lower()
    cx = cx or devine(ux, ["régime", "regime", "rpm"])
    mots_y = ["quantité injectée totale", "quantité", "quantite"]
    if "%" in uy:
        mots_y = ["pédale", "pedale", "charge"]
    elif "hpa" in uy or "mbar" in uy:
        mots_y = ["turbo mesurée", "pression turbo", "collecteur"]
    cy = cy or (devine(uy, mots_y) if c.ny > 1 else "")
    gx = L["donnees"][cols.index(cx)] if cx in cols else []
    gy = L["donnees"][cols.index(cy)] if cy in cols else [0] * len(gx)
    pts = [(x, y) for x, y in zip(gx, gy) if x is not None and y is not None]
    def facteur(axe, vals):   # échelle suggérée (axes bruts du calculateur ↔ unités du log)
        vals = sorted(abs(v) for v in vals if v)
        if not vals or not axe:
            return 1
        r = max(abs(a) for a in axe) / vals[int(len(vals) * 0.95)]
        return 1 if 0.3 < r < 3 else float(10 ** round(np.log10(r)))
    ax_x, ax_y = (c.physique(S.base)[1:] if isinstance(c, DF.CarteDef) else (c.axe_x, c.axe_y))
    return {"colonnes": cols, "cx": cx, "cy": cy, "x": [p[0] for p in pts], "y": [p[1] for p in pts],
            "fx": facteur(ax_x, [p[0] for p in pts]), "fy": facteur(ax_y, [p[1] for p in pts]) if c.ny > 1 else 1}


# ---------- statique ----------
@app.get("/plotly.js")
def plotly_js():
    import plotly
    return FileResponse(Path(plotly.__file__).parent / "package_data" / "plotly.min.js", media_type="text/javascript")


# nouvelle ouverture de l'appli (pas un simple retour à l'écran) : MapGab, resté actif derrière, repart sans carto
OUVERTURE_MOBILE = """window.MAPGAB_MOBILE = true;
try { if (!sessionStorage.mapgab) { sessionStorage.mapgab = 1; const x = new XMLHttpRequest(); x.open("POST", "/api/fermer?ouverture=1", false); x.send(); } } catch (e) {}"""


@app.get("/")
def index():
    if MOBILE:                                  # le téléphone sait dès la première ligne qu'il est un téléphone
        t = (STATIC / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(t.replace("<head>", "<head><script>" + OUVERTURE_MOBILE + "</script>", 1).replace("<body>", '<body class="mobile">', 1))
    return FileResponse(STATIC / "index.html")


if MOBILE:
    @app.middleware("http")
    async def _pas_sur_telephone(req, suite):
        if re.match(r"/api/(winols|ecm|vms|vmwinols|guide_vm|logiciels|chemins|apercu|chat|dictee)\b", req.url.path):
            return JSONResponse({"detail": "Cette fonction est sur MapGab PC"}, 404)
        return await suite(req)
app.include_router(LM.ecran)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def _sans_cache(requete, suite):
    """La fenêtre de MapGab ne doit jamais garder une ancienne version de la page après une mise à jour."""
    rep = await suite(requete)
    if requete.url.path == "/" or requete.url.path.startswith("/static/"):
        rep.headers["Cache-Control"] = "no-store, must-revalidate"
    return rep


# ---- Langue de l'interface (fr / en) -------------------------------------------------------------------------------
from . import langue as LG
MANQUANTES = RACINE / "bibliotheque" / "traductions_manquantes.json"


@app.get("/api/langue")
def langue_get():
    return {"langue": LG.get(), "langues": list(LG.LANGUES)}


@app.post("/api/langue")
def langue_set(d: dict):
    try:
        l = LG.set(str(d.get("langue", "")))
    except ValueError:
        raise HTTPException(400, "Langue inconnue")
    S.log("Language: English" if l == "en" else "Langue : français", "ok")
    return {"langue": l}


@app.post("/api/langue/manquants")
def langue_manquants(d: dict):
    """Phrases affichées sans traduction : la liste sert à compléter static/i18n/<langue>.json."""
    l = str(d.get("langue", "en"))
    try:
        tout = json.loads(MANQUANTES.read_text(encoding="utf-8")) if MANQUANTES.exists() else {}
    except ValueError:
        tout = {}
    t = tout.setdefault(l, {})
    for p in (d.get("phrases") or [])[:500]:
        p = str(p)[:600]
        t[p] = t.get(p, 0) + 1
    if len(t) > 5000:
        tout[l] = dict(sorted(t.items(), key=lambda x: -x[1])[:5000])
    MANQUANTES.parent.mkdir(parents=True, exist_ok=True)
    MANQUANTES.write_text(json.dumps(tout, ensure_ascii=False, indent=0), encoding="utf-8")
    return {"ok": True, "total": len(tout[l])}


# ---- Signaler un problème (ticket GitHub anonymisé + bilan de santé) ----------------------------------------------
from . import signaler as SG


@app.post("/api/signaler")
def signaler_preparer(d: dict):
    return SG.rapport(S, str(d.get("onglet", ""))[:30], str(d.get("description", ""))[:3000])


@app.post("/api/signaler/ouvrir")
def signaler_ouvrir(d: dict):
    import webbrowser
    url = str(d.get("url", ""))
    if not url.startswith(SG.NOUVEAU_TICKET + "?"):
        raise HTTPException(400, "Adresse refusée")
    webbrowser.open(url)
    return {"ok": True}


# ---- Installateur MapGab-Setup.exe proposé aux installations faites avec le zip -----------------------------------
_INSTALLATEUR = {}
VU_INSTALLATEUR = RACINE / "bibliotheque" / "installateur_ignore.txt"


def _installateur_en_ligne():
    """Adresse de MapGab-Setup.exe dans la dernière version publiée sur GitHub (vérifié une fois par démarrage)."""
    if "url" not in _INSTALLATEUR:
        _INSTALLATEUR["url"] = None
        try:
            import requests
            r = requests.get("https://api.github.com/repos/gabynox11/mapgab/releases/latest", timeout=8,
                             headers={"Accept": "application/vnd.github+json"})
            for a in (r.json().get("assets") or []) if r.ok else []:
                if a.get("name", "").lower().endswith("setup.exe"):
                    _INSTALLATEUR["url"] = a.get("browser_download_url")
                    _INSTALLATEUR["page"] = r.json().get("html_url")
        except Exception:  # noqa
            pass
    return _INSTALLATEUR.get("url")


@app.get("/api/installateur")
def installateur_etat():
    """Proposé seulement si MapGab a été installé à la main (zip + .venv), pas sur le poste source ni après le .exe."""
    if MOBILE or (RACINE / "poste_source.txt").exists() or (RACINE / "python" / "python.exe").exists() or VU_INSTALLATEUR.exists():
        return {"proposer": False}
    url = _installateur_en_ligne()
    return {"proposer": bool(url), "url": url, "dossier": str(RACINE)}


@app.post("/api/installateur/ignorer")
def installateur_ignorer():
    VU_INSTALLATEUR.parent.mkdir(parents=True, exist_ok=True)
    VU_INSTALLATEUR.write_text("1", encoding="utf-8")
    return {"ok": True}


@app.post("/api/installateur/telecharger")
def installateur_telecharger():
    import webbrowser
    url = _installateur_en_ligne()
    if not url or not url.startswith("https://github.com/gabynox11/mapgab/"):
        raise HTTPException(404, "Installateur pas encore disponible")
    webbrowser.open(url)
    return {"ok": True}


# ---- Logiciels de cartographie trouvés (WinOLS démo / licence, ECM Titanium, sur le PC ou en VM) -------------------
@app.get("/api/logiciels")
def logiciels_get():
    from . import logiciels
    r = logiciels.charger()
    return {**r, "resume": logiciels.resume(r)}


@app.post("/api/logiciels/chercher")
def logiciels_chercher():
    from . import logiciels
    r = logiciels.detecter(log=lambda t: S.log(t, "biblio"))
    return {**r, "resume": logiciels.resume(r)}


class RoleVm(BaseModel):
    fichier: str
    role: str = ""


@app.post("/api/logiciels/role")
def logiciels_role(r: RoleVm):
    """Rôle d'une VM choisi à la main (WinOLS, ECM Titanium ou rien) : elle devient la VM pilotée pour ce rôle."""
    from . import logiciels
    try:
        res = logiciels.choisir_role(r.fichier, r.role, log=lambda t: S.log(t, "biblio"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {**res, "resume": logiciels.resume(res)}


@app.post("/api/logiciels/tester")
def logiciels_tester(r: RoleVm):
    """Essai réel du pilotage d'une VM VirtualBox (démarrage, écran, souris, veille)."""
    from . import logiciels
    with _verrou_ecran:
        return logiciels.tester(r.fichier, log=lambda t: S.log(t, "biblio"))


# ---- Logs de la communauté : ce que chaque log analysé apprend à MapGab (anonyme, partageable) --------------------
def synchro_logs():
    """Télécharge les contributions « logs » de la communauté (dépôt GitHub public, lecture seule)."""
    from . import contributions as CB
    import requests
    try:
        r = requests.get(f"https://api.github.com/repos/{DEPOT_GITHUB}/contents/communaute/logs", timeout=15)
        if r.status_code != 200:
            return 0
        CB.COMMUN.mkdir(parents=True, exist_ok=True)
        n = 0
        for f in r.json():
            if f.get("name", "").endswith(".json") and f.get("download_url"):
                d = requests.get(f["download_url"], timeout=20)
                if d.ok:
                    (CB.COMMUN / f["name"]).write_bytes(d.content)
                    n += 1
        if n:
            S.log(f"Logs de la communauté à jour : {n} contribution(s)", "biblio")
        return n
    except Exception:  # noqa — hors ligne : on garde la dernière copie
        return 0


@app.get("/api/contributions")
def contributions_etat():
    from . import contributions as CB
    return CB.etat()


@app.post("/api/contributions/partager")
def contributions_partager():
    """Prépare le fichier à partager : cartes confirmées par log et résumés de logs, anonymes."""
    from . import contributions as CB
    d = CB.a_partager()
    if not d["roles"] and not d["mesures"]:
        raise HTTPException(400, "Rien à partager pour l'instant : fais un log pied au plancher avec une carto ouverte")
    sortie = RACINE / "a_partager" / f"logs_{time.strftime('%Y%m%d_%H%M')}.json"
    sortie.parent.mkdir(exist_ok=True)
    sortie.write_text(json.dumps(d, ensure_ascii=False, indent=0), encoding="utf-8")
    nc = sum(len(e["cartes"]) for e in d["roles"].values())
    S.log(f"Contribution prête : {nc} carte(s) confirmée(s) par log, {len(d['mesures'])} résumé(s) de log — {sortie}", "ok")
    if sys.platform == "win32":
        try:
            subprocess.Popen(["explorer", "/select,", str(sortie)])
        except OSError:
            pass
    return {"chemin": str(sortie), "cartes": nc, "mesures": len(d["mesures"]),
            "envoyer": f"https://github.com/{DEPOT_GITHUB}/upload/main/communaute/logs"}


# ---- Savoir partagé : formes, tendances des mappeurs, véhicules, logs (communaute.py) ------------------------------
@app.get("/api/communaute/tendances")
def communaute_tendances():
    from . import communaute as CM, forme as FO
    fam = _famille_ouverte() if S.base is not None else ""
    return {"famille": fam, "roles": CM.tendances_famille(fam) if fam else {}, "noms": FO.NOMS}


@app.post("/api/style_pro/analyser")
def style_pro_analyser():
    """Apprend le style des mappeurs pros sur TOUTES les paires origine → modifiée de la bibliothèque (une passe)."""
    from . import style_pro as SP, maj

    def tache():
        with PG.Tache("Style des pros : analyse de la bibliothèque", total=100, type_="recherche") as t:
            SP.analyser(log=lambda x: S.log(x, "biblio"), avance=lambda pc: t.avance(fait=pc, etape=f"{pc} %"))
        if maj.SOURCE.exists() and maj.JETON.exists():
            try:
                maj.publier(lambda x, *_: S.log(f"Style des pros : {x}", "biblio"))
            except Exception as e:  # noqa
                S.log(f"Style des pros : publication impossible ({type(e).__name__})", "attention")
    threading.Thread(target=tache, daemon=True).start()
    return {"lance": True}


@app.get("/api/style_pro")
def style_pro_lire():
    """Style des pros pour le calculateur ouvert (calculateur exact, sinon famille, sinon global) + rapport complet."""
    from . import style_pro as SP
    ecu = ""
    if S.base is not None:
        from . import biblio
        ecu = biblio._ecu_court(bytes(S.base)) or ""
    st, niveau = SP.pour(ecu=ecu)
    try:
        rap = SP.RAPPORT.read_text(encoding="utf-8")
    except OSError:
        rap = ""
    return {"calculateur": ecu, "niveau": niveau, "style": st, "rapport": rap}


@app.post("/api/communaute/exporter")
def communaute_exporter():
    """Poste source : construit et publie le savoir partagé (formes de tous les DAMOS/A2L, tendances, véhicules,
    logs). Aucun DAMOS, aucune adresse tirée d'un DAMOS, aucun fichier, aucune donnée personnelle."""
    from . import communaute as CM, maj
    if not maj.SOURCE.exists():
        raise HTTPException(403, "Réservé au poste source")

    def tache():
        with PG.Tache("Savoir partagé : préparation et publication", total=5, type_="recherche") as t:
            CM.exporter(log=lambda x: (S.log(x, "biblio"), t.avance(etape=x[:60])))
    threading.Thread(target=tache, daemon=True).start()
    return {"lance": True}



# ---- Ralenti -------------------------------------------------------------------------------------------------------
class Ralenti(BaseModel):
    delta: int = 50
    chaud: bool = True


@app.post("/api/ralenti")
def ralenti_ajuster(r: Ralenti):
    """Décale la consigne de ralenti sur la copie de travail (combinable avec un stage), jamais sur l'original."""
    S.exige()
    with S.verrou:
        try:
            j = recette.ralenti(S.travail, S.profil, S.calculs, r.delta, r.chaud, log=lambda t: S.log(t, "modif"))
            for e in j:
                e.update(source="réglage du ralenti", role_cle="consigne_ralenti",
                         detail=f"{r.delta:+d} tr/min" + (" moteur chaud" if r.chaud else ""))
        except ValueError as e:
            S.log(str(e), "attention")
            raise HTTPException(400, str(e))
        S.journal.extend(j)
    return {"journal": j, "modifications": len(S.journal)}


@app.get("/api/ralenti")
def ralenti_etat():
    if S.base is None:
        return {"carte": False}
    return {"carte": bool(P.adresses(S.profil or {}, "consigne_ralenti"))}


# ---- Éthanol : carto réglée pour la part d'E85 choisie (essence seulement) ------------------------------------------
class Ethanol(BaseModel):
    part: float = 30                 # % d'E85 dans le plein
    saison: str = "hiver"
    essence: int = 10                # E5 ou E10
    mesure: float | None = None      # taux d'éthanol mesuré de l'E85
    froid: str = "normal"
    ms: float | None = None          # temps d'injection relevé à fond, et régime
    regime: float | None = None
    part_actuelle: float = 0
    essence_confirmee: bool = False


class EthanolCarte(BaseModel):
    role: str
    adresse: str = ""                # vide : oublier le choix fait pour ce rôle
    type: str = ""                   # valeur unique : <u2, >u2, u1…


def _carburant_sur():
    """essence / diesel / inconnu, sans supposer (contrairement à _carburant, qui prend diesel par défaut)."""
    from . import familles as FA
    v = str(((S.ident or {}).get("vehicule") or {}).get("carburant") or "").lower()
    d = FA.profil(" ".join(filter(None, [(S.ident or {}).get("verdict", ""),
                                          ((S.ident or {}).get("universel") or {}).get("famille", "")]))) or {}
    f = str(d.get("carburant") or "").lower()
    return f if f in ("essence", "diesel") else v if v in ("essence", "diesel") else "inconnu"


def _roles_ethanol():
    from . import ethanol as ET
    brute = getattr(S, "def_brute", None)
    return ET.reperer(S.cartes, S.profil, ET.constantes(brute[0], S.base, brute[1], S.defs[0].endian) if brute and S.defs else (), S.base)


@app.post("/api/ethanol/calcul")
def ethanol_calcul(e: Ethanol):
    """Tableau de bord du mélange choisi. Marche sans fichier ouvert ; ne modifie rien."""
    from . import ethanol as ET
    try:
        r = ET.calcul(e.part, e.saison, e.essence, e.mesure, e.ms, e.regime, e.part_actuelle)
    except ValueError as x:
        raise HTTPException(400, str(x))
    r["ouvert"] = S.base is not None
    if S.base is None:
        return r
    roles = _roles_ethanol()
    r["carburant"] = _carburant_sur()
    r["cartes"] = [{"role": k, "titre": v[0], "trouvees": [{"nom": c.nom, "adresse": hex(c.data_offset), "taille": f"{c.nx}×{c.ny}"}
                    for c in roles.get(k, [])]} for k, v in ET.ROLES.items()]
    r["pret"] = bool(roles.get("constante") or roles.get("injection"))
    r["flex"] = ET.flex([c.nom for c in S.defs], S.base)
    r["applique"] = next((x.get("melange") for x in S.journal if x.get("source") == ET.SOURCE), None)
    return r


@app.post("/api/ethanol/carte")
def ethanol_carte(c: EthanolCarte):
    """L'utilisateur désigne lui-même la carte (ou la constante) d'un rôle éthanol."""
    from . import ethanol as ET
    S.exige()
    if c.role not in ET.ROLES:
        raise HTTPException(400, "Rôle inconnu")
    eth = {k: v for k, v in (S.profil.get("ethanol") or {}).items() if k != c.role}
    if c.adresse.strip():
        try:
            a = int(c.adresse.strip().lower().replace("0x", "").replace("$", ""), 16)
        except ValueError:
            raise HTTPException(400, "Adresse illisible : écris-la en hexadécimal, par exemple 1A2B4")
        k = next((k for k in S.cartes if a in (k.offset, k.data_offset)), None)
        if k is None and c.type not in ("u1", "<u2", ">u2"):
            raise HTTPException(400, f"Aucune carte à 0x{a:X}. Pour une valeur unique, choisis son format.")
        if k is None and (c.role != "constante" or not 0 <= a < len(S.base) - 4):
            raise HTTPException(400, "Une valeur unique ne peut servir que de constante carburant.")
        eth[c.role] = [{"adresse": hex(a), "nom": k.nom if k else f"Constante 0x{a:X}", "type": "" if k else c.type}]
    S.profil["ethanol"] = eth
    if S.sw:
        P.sauver(S.sw, S.profil)
    S.log(f"Éthanol : {ET.ROLES[c.role][0]} " + (f"→ {eth[c.role][0]['adresse']}" if c.role in eth else "→ choix automatique"), "ok")
    return {"ok": True}


@app.post("/api/ethanol")
def ethanol_appliquer(e: Ethanol):
    """Applique la carto éthanol sur la copie de travail. Changer de pourcentage refait le calcul depuis le fichier ouvert."""
    from . import ethanol as ET
    S.exige()
    carb = _carburant_sur()
    if carb == "diesel":
        raise HTTPException(400, "Ce calculateur est un diesel : l'E85 est réservé aux moteurs essence.")
    if carb == "inconnu" and not e.essence_confirmee:
        raise HTTPException(409, "MapGab n'est pas sûr que ce soit une essence. Coche « C'est bien un moteur essence » pour continuer.")
    with S.verrou:
        copie = bytearray(S.travail)
        for x in S.journal:                                   # réglage éthanol précédent retiré avant le nouveau
            if x.get("source") == ET.SOURCE:
                a, b = int(x["adresse"], 16), int(x["fin"], 16)
                copie[a:b] = S.base[a:b]
        roles = _roles_ethanol()
        try:
            lignes, r = ET.appliquer(copie, S.base, roles, e.part, e.saison, e.essence, e.mesure, e.froid)
        except ValueError as x:
            S.log(str(x), "attention")
            raise HTTPException(400, str(x))
        fins = {hex(c.data_offset): hex(c.fin) for l in roles.values() for c in l}
        for x in lignes:
            x.update(fin=fins[x["adresse"]], melange=f"{e.part:g} % d'E85")
        S.travail[:] = copie
        S.journal[:] = [x for x in S.journal if x.get("source") != ET.SOURCE] + lignes
    S.log(f"Carto éthanol pour {e.part:g} % d'E85 (≈ {r['taux_reel']:.0f} % d'éthanol réel) : {r['carburant_pct']:+.1f} % de carburant, "
          f"{len(lignes)} carte(s). Allumage non modifié. Checksum à corriger avant d'écrire.", "ok")
    S.log(AVIS_THEORIE, "attention")
    org = _origine_ouverte()
    if org["etat"] in OG.AVERTIR:
        r["conseils"].insert(0, "Ce fichier n'est pas d'origine : s'il est déjà réglé pour l'éthanol, le carburant serait ajouté deux fois. "
                                "Pars plutôt de la lecture d'origine.")
    return {**r, "journal": lignes}


# ---- Avant / après : ce que le stage (ou toute modification) a changé, carte par carte -------------------------------
@app.get("/api/avant_apres")
def avant_apres(maxi: int = 12):
    """Cartes qui diffèrent entre l'original et la copie de travail : valeurs avant / après, écart %, profil le long
    de l'axe X (pleine charge : maximum par colonne, minimum pour la fumée), plus le résumé du banc."""
    if S.base is None or S.travail is None:
        return {"cartes": [], "banc": None}
    from .expertise import ECHELLE_ROLE
    base, trav = bytes(S.base), bytes(S.travail)
    roles = {}
    for r in P.ROLES:
        for a in P.adresses(S.profil or {}, r):
            roles[a] = r
    out = []
    for c in S.cartes:
        if base[c.data_offset:c.fin] == trav[c.data_offset:c.fin]:
            continue
        o, m = c.lire(base).astype(float), c.lire(trav).astype(float)
        role = roles.get(c.offset) or roles.get(c.data_offset) or (S.reco.get(c.offset) or {}).get("role") or ""
        ech, unite = ECHELLE_ROLE.get(role, (None, ""))
        f = P.ECHELLES.get(ech, 1.0) if ech else 1.0
        if isinstance(c, DF.CarteDef):
            try:
                o, _, _ = c.physique(base)
                m, _, _ = c.physique(trav)
                o, m, f, unite = np.asarray(o, float), np.asarray(m, float), 1.0, c.unite or unite
            except Exception:  # noqa
                pass
        o2, m2 = o * f, m * f
        if o2.ndim == 1:
            o2, m2 = o2.reshape(1, -1), m2.reshape(1, -1)
        with np.errstate(divide="ignore", invalid="ignore"):
            pct = np.where(np.abs(o2) > 1e-9, (m2 - o2) / np.abs(o2) * 100, 0.0)
        ch = np.abs(m2 - o2) > 1e-9
        fumee = role == "limiteur_fumee"
        prof_o = (o2.min(axis=0) if fumee else o2.max(axis=0)).tolist()
        prof_m = (m2.min(axis=0) if fumee else m2.max(axis=0)).tolist()
        rc = S.reco.get(c.offset) or {}
        out.append({"offset": hex(c.offset), "nom": c.nom, "role": P.ROLES[role][0] if role in P.ROLES else
                    (rc.get("nom") or ""), "unite": unite, "axe_x": list(c.axe_x), "axe_y": list(c.axe_y) or [0],
                    "avant": np.round(o2, 3).tolist(), "apres": np.round(m2, 3).tolist(),
                    "ecart_pct": np.round(pct, 1).tolist(), "profil_avant": np.round(prof_o, 3).tolist(),
                    "profil_apres": np.round(prof_m, 3).tolist(), "cellules": int(ch.sum()),
                    "ecart_moyen_pct": round(float(pct[ch].mean()), 1) if ch.any() else 0.0,
                    "ecart_max_pct": round(float(pct[ch].max() if not fumee else pct[ch].min()), 1) if ch.any() else 0.0})
    out.sort(key=lambda x: (not x["role"], -x["cellules"]))
    banc_r = None
    try:                                     # banc sans écrire dans le journal (appelé à chaque rafraîchissement)
        b = json.loads(json.dumps(banc.banc(trav, S.profil, base, _origine_ouverte()["origine"]), default=_f))
        pts = lambda k: [{"regime": p["regime"], "ch": p.get("puissance_ch"), "nm": p.get("couple_nm")}
                         for p in ((b.get(k) or {}).get("points") or [])]
        banc_r = {"avant": b.get("resume_ref"), "apres": b.get("resume"), "verdict": b.get("verdict"),
                  "courbe_avant": pts("reference"), "courbe_apres": pts("modifie")}
    except Exception:  # noqa
        pass
    return {"cartes": out[:maxi], "total": len(out), "banc": banc_r}


# ---- Détail des modifications en cours : quoi, d'où, pourquoi ------------------------------------------------------
POURQUOI = {
    "demande_conducteur": "Ce que le moteur donne pour une position de pédale : relevée pour que la voiture réponde plus fort à "
                          "l'accélérateur.",
    "limiteur_couple": "Plafond de couple selon le régime : relevé pour laisser passer le couple supplémentaire, dans la limite "
                       "de l'embrayage.",
    "couple_vers_quantite": "Convertit le couple demandé en gazole injecté : ajustée pour que le couple demandé soit réellement "
                            "injecté.",
    "limiteur_fumee": "Limite le gazole selon l'air disponible (lambda mini) : abaissée, avec un plancher de sécurité, pour "
                      "autoriser plus de gazole sans fumée excessive.",
    "consigne_turbo": "Pression turbo visée : relevée pour faire entrer plus d'air, sous le maxi matériel du turbo.",
    "turbo_max": "Plafond de pression turbo (selon l'altitude) : relevé pour ne pas brider la nouvelle consigne.",
    "consigne_rail": "Pression d'injection : relevée pour une meilleure pulvérisation, sous le maxi de la pompe.",
    "duree_injection": "Durée d'injection autorisée : allongée pour pouvoir injecter la quantité supplémentaire.",
    "consigne_ralenti": "Régime de ralenti visé selon la température moteur : décalé pour stabiliser le ralenti.",
}


@app.get("/api/modifications")
def modifications_detail():
    """Chaque modification de la copie de travail : carte, rôle, origine (stage, expertise, ralenti, à la main,
    bibliothèque), valeurs avant / après et explication du rôle."""
    if S.base is None:
        return {"modifications": [], "stage": None}
    par_lib = {v[0]: k for k, v in P.ROLES.items()}
    out = []
    for e in S.journal:
        cle = e.get("role_cle") or par_lib.get(e.get("role", ""), "")
        out.append({"carte": e.get("carte"), "role": e.get("role") or (P.ROLES[cle][0] if cle in P.ROLES else ""),
                    "source": e.get("source") or "modification", "detail": e.get("detail", ""),
                    "avant": e.get("max_avant"), "apres": e.get("max_apres"), "cellules": e.get("cellules_changees"),
                    "pourquoi": e.get("pourquoi") or POURQUOI.get(cle, "")})
    return {"modifications": out, "stage": _etiquette_stage() if S.journal else None}
