"""Logiciels de cartographie présents sur ce PC, trouvés tout seuls : WinOLS (démo ou licence, installé sur le PC ou
dans une machine virtuelle) et ECM Titanium (sur le PC ou en machine virtuelle).

Où MapGab cherche :
* au démarrage : registre Windows (logiciels installés), Program Files, machines virtuelles connues de VMware
  (liste des VM récentes) et de VirtualBox ;
* pendant le scan unique des disques : tous les fichiers de machine virtuelle (.vmx, .vbox), même sur un disque
  externe ou une VM jamais ouverte sur ce PC.

Le résultat (bibliotheque/logiciels.json) règle tout seul les chemins dont MapGab a besoin, sans jamais remplacer un
réglage fait à la main.
"""
import glob
import json
import os
import re
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
FICHIER = RACINE / "bibliotheque" / "logiciels.json"
ROLES = RACINE / "bibliotheque" / "vms_roles.json"      # rôle choisi à la main pour une VM (« ecm », « winols », « aucun »)
WINOLS_CFG = RACINE / "bibliotheque" / "winols" / "reglages.json"
WINOLS = re.compile(r"win\s*ols|\bols\b", re.I)
ECM = re.compile(r"ecm|titanium|alientech", re.I)


def _pf():
    return [p for p in dict.fromkeys([os.environ.get("ProgramFiles", r"C:\Program Files"),
                                      os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                                      os.environ.get("ProgramW6432", "")]) if p]


def _registre():
    """(nom, dossier, icône) des logiciels installés."""
    out = []
    try:
        import winreg
    except ImportError:
        return out
    for h, k in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                 (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                 (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")):
        try:
            with winreg.OpenKey(h, k) as base:
                for i in range(winreg.QueryInfoKey(base)[0]):
                    try:
                        with winreg.OpenKey(base, winreg.EnumKey(base, i)) as sk:
                            v = {}
                            for nom in ("DisplayName", "InstallLocation", "DisplayIcon"):
                                try:
                                    v[nom] = str(winreg.QueryValueEx(sk, nom)[0])
                                except OSError:
                                    v[nom] = ""
                            if v["DisplayName"]:
                                out.append((v["DisplayName"], v["InstallLocation"], v["DisplayIcon"].split(",")[0].strip('"')))
                    except OSError:
                        pass
        except OSError:
            pass
    return out


def _exe_valide(p):
    n = Path(p).name.lower()
    return p and Path(p).is_file() and n.endswith(".exe") and not n.startswith(("unins", "setup", "install", "update"))


def winols_local(reg=None):
    """WinOLS installés sur ce PC : [{exe, edition (démo / licence), nom}]."""
    cands = []
    for pf in _pf():
        cands += glob.glob(os.path.join(pf, "EVC", "*", "ols*.exe")) + glob.glob(os.path.join(pf, "*WinOLS*", "ols*.exe"))
    for nom, dossier, icone in reg if reg is not None else _registre():
        if WINOLS.search(nom.replace(" ", "")) or "winols" in nom.lower().replace(" ", ""):
            if dossier:
                cands += glob.glob(os.path.join(dossier, "ols*.exe"))
            if icone.lower().endswith(".exe"):
                cands.append(icone)
    out, vus = [], set()
    for e in cands:
        k = os.path.normcase(os.path.abspath(e))
        if k in vus or not _exe_valide(e) or not Path(e).name.lower().startswith("ols"):
            continue
        vus.add(k)
        demo = "demo" in e.lower()
        out.append({"exe": e, "edition": "démo" if demo else "licence", "nom": Path(e).parent.name})
    out.sort(key=lambda x: (x["edition"] != "licence", "64" not in Path(x["exe"]).name))   # licence 64 bits d'abord
    return out


def ecm_local(reg=None):
    """ECM Titanium installé directement sur ce PC (hors machine virtuelle)."""
    cands = []
    for pf in _pf():
        for motif in ("*Alientech*", "*ECM*Titanium*", "*Titanium*"):
            for d in glob.glob(os.path.join(pf, motif)):
                cands += glob.glob(os.path.join(d, "*.exe")) + glob.glob(os.path.join(d, "*", "*.exe"))
    for nom, dossier, icone in reg if reg is not None else _registre():
        if re.search(r"ecm\s*titanium", nom, re.I):
            if dossier:
                cands += glob.glob(os.path.join(dossier, "*.exe"))
            if icone.lower().endswith(".exe"):
                cands.append(icone)
    out, vus = [], set()
    for e in cands:
        k = os.path.normcase(os.path.abspath(e))
        if k in vus or not _exe_valide(e) or not re.search(r"ecm|titanium", Path(e).name, re.I):
            continue
        vus.add(k)
        out.append({"exe": e, "nom": Path(e).parent.name})
    return out


def _infos_vmx(f):
    try:
        t = Path(f).read_text(encoding="utf-8", errors="ignore")[:20000]
    except OSError:
        return {}
    nom = re.search(r'^displayName\s*=\s*"([^"]*)"', t, re.M)
    os_ = re.search(r'^guestOS\s*=\s*"([^"]*)"', t, re.M)
    return {"nom": nom.group(1) if nom else Path(f).stem, "os": os_.group(1) if os_ else ""}


def _infos_vbox(f):
    try:
        t = Path(f).read_text(encoding="utf-8", errors="ignore")[:20000]
    except OSError:
        return {}
    nom = re.search(r'<Machine [^>]*name="([^"]*)"', t)
    os_ = re.search(r'OSType="([^"]*)"', t)
    return {"nom": nom.group(1) if nom else Path(f).stem, "os": os_.group(1) if os_ else ""}


def _cle_vm(v):
    return os.path.normcase(str(v.get("fichier") or v.get("id") or "")).replace("\\\\", "\\")


def roles_choisis():
    try:
        return json.loads(ROLES.read_text(encoding="utf-8"))
    except Exception:  # noqa
        return {}


def _role(v):
    """Ce que contient la VM : le choix fait dans l'onglet Bibliothèque, sinon d'après son nom et son dossier."""
    choix = roles_choisis().get(_cle_vm(v))
    if choix in ("ecm", "winols"):
        return choix
    if choix == "aucun":
        return ""
    t = f"{v.get('nom', '')} {v.get('fichier', '')}"
    if ECM.search(t):
        return "ecm"
    if WINOLS.search(t.replace("_", " ")) or "winols" in t.lower().replace(" ", ""):
        return "winols"
    return ""


def machines_virtuelles(vmx_trouves=(), vbox_trouves=()):
    try:
        from . import vmwinols
        connues = vmwinols.vms_virtualbox() + vmwinols.vms_vmware()
    except Exception:  # noqa
        connues = []
    vms, vus = [], set()
    for v in connues:
        k = _cle_vm(v)
        if k and k not in vus:
            vus.add(k)
            vms.append(v)
    for f in vmx_trouves:
        k = _cle_vm({"fichier": f})
        if k not in vus and Path(f).exists():
            vus.add(k)
            vms.append({"type": "vmware", "id": f, "fichier": f, **_infos_vmx(f)})
    for f in vbox_trouves:
        k = _cle_vm({"fichier": f})
        if k not in vus and Path(f).exists():
            vus.add(k)
            i = _infos_vbox(f)
            vms.append({"type": "virtualbox", "id": i.get("nom", Path(f).stem), "fichier": f, **i})
    choix = roles_choisis()
    for v in vms:
        v["role"] = _role(v)
        v["choix"] = choix.get(_cle_vm(v), "")
    return vms


def _pilotage(v, vmrun, vbox=None):
    """Ce que MapGab sait faire tout seul avec cette VM."""
    if not v.get("role"):
        return ""
    if v["type"] == "vmware":
        return "automatique" if vmrun else "VMware (vmrun) introuvable : indique son chemin plus bas"
    if not vbox:
        return "VirtualBox (VBoxManage) introuvable : indique son chemin plus bas"
    try:
        from . import vbox as VB
        autre = VB.disque_vmware(VB.info(v))
    except Exception:  # noqa
        autre = None
    if autre:
        try:
            VB.remettre_reglages(v)
        except Exception:  # noqa
            pass
        return f"même disque que la VM VMware « {Path(autre).stem} » : MapGab utilise celle de VMware"
    return "automatique"


def chercher_vms(delai=30, profondeur=5):
    """Recherche rapide des fichiers de machine virtuelle (.vmx, .vbox) sur tous les disques, à chaque démarrage :
    une VM copiée sur un disque externe ou jamais ouverte sur ce PC est trouvée sans attendre le scan complet."""
    try:
        from .catalogue import lecteurs, EXCLUS
    except Exception:  # noqa
        return [], []
    vmx, vbox, fin = [], [], time.time() + delai
    for racine in lecteurs():
        pile = [(racine, 0)]
        while pile and time.time() < fin:
            d, n = pile.pop()
            try:
                it = list(os.scandir(d))
            except OSError:
                continue
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if n < profondeur and e.name.lower() not in EXCLUS and not e.name.startswith((".", "$")):
                            pile.append((e.path, n + 1))
                    elif e.name.lower().endswith(".vmx"):
                        vmx.append(e.path)
                    elif e.name.lower().endswith(".vbox"):
                        vbox.append(e.path)
                except OSError:
                    continue
    return vmx, vbox


def charger():
    try:
        return json.loads(FICHIER.read_text(encoding="utf-8"))
    except Exception:  # noqa
        return {}


def detecter(vmx_trouves=(), vbox_trouves=(), log=print, forcer=None):
    """Cherche les logiciels, garde le résultat et règle les chemins encore vides. Renvoie le résultat."""
    forcer = os.path.normcase(str(forcer)).replace("\\\\", "\\") if forcer else None
    ancien = charger()
    if not vmx_trouves and not vbox_trouves:      # démarrage ou bouton « Chercher » : recherche rapide des VM
        vmx_trouves, vbox_trouves = chercher_vms()
    # les VM trouvées par un scan précédent restent connues (un disque externe peut être débranché aujourd'hui)
    vmx_trouves = list(dict.fromkeys(list(vmx_trouves) + ancien.get("vmx_trouves", [])))
    vbox_trouves = list(dict.fromkeys(list(vbox_trouves) + ancien.get("vbox_trouves", [])))
    reg = _registre()
    res = {"date": time.strftime("%Y-%m-%d %H:%M"), "winols": winols_local(reg), "ecm": ecm_local(reg),
           "vms": machines_virtuelles(vmx_trouves, vbox_trouves),
           "vmx_trouves": vmx_trouves, "vbox_trouves": vbox_trouves}
    try:
        from . import chemins
        vmrun, vbox = chemins.trouver("vmrun"), chemins.trouver("vboxmanage")
    except Exception:  # noqa
        vmrun = vbox = None
    for v in res["vms"]:
        v["pilotage"] = _pilotage(v, vmrun, vbox)
    res["reglages"] = appliquer(res, log, forcer)
    try:
        FICHIER.parent.mkdir(parents=True, exist_ok=True)
        FICHIER.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass
    cle = lambda d: {k: v for k, v in d.items() if k not in ("date", "reglages")}
    if cle(res) != cle(ancien):
        log("Logiciels trouvés : " + (resume(res) or "ni WinOLS ni ECM Titanium sur ce PC"))
    return res


def choisir_role(fichier, role, log=print):
    """Rôle d'une VM choisi à la main dans l'onglet Bibliothèque ; elle devient la VM utilisée pour ce rôle."""
    if role not in ("ecm", "winols", "aucun", ""):
        raise ValueError("rôle inconnu")
    roles = roles_choisis()
    cle = _cle_vm({"fichier": fichier})
    if role:
        roles[cle] = role
    else:
        roles.pop(cle, None)
    _ecrire(ROLES, roles)
    ancien = charger()
    return detecter(ancien.get("vmx_trouves") or [], ancien.get("vbox_trouves") or [], log=log,
                    forcer=fichier if role in ("ecm", "winols") else None)


def tester(fichier, log=print):
    """Essai réel du pilotage d'une VM VirtualBox : démarrage sans fenêtre, capture de l'écran, souris, puis remise
    en veille si MapGab l'a démarrée. Renvoie {ok, image (PNG base64), message}."""
    import base64
    import io
    from . import vbox
    vm = next((v for v in charger().get("vms", []) if _cle_vm(v) == _cle_vm({"fichier": fichier})), None)
    if not vm:
        return {"ok": False, "message": "VM introuvable : relance la recherche"}
    if vm["type"] != "virtualbox":
        return {"ok": False, "message": "le test concerne les VM VirtualBox (les VM VMware sont testées au démarrage)"}
    if not vbox.dispo():
        return {"ok": False, "message": "VirtualBox (VBoxManage) introuvable"}
    deja = vbox.allumee(vm)
    e = None
    try:
        if not vbox.demarrer(vm, log):
            return {"ok": False, "message": "la VM ne démarre pas"}
        ga = vbox.guest_additions(vm, attente=0 if deja else 150)     # Windows a fini de démarrer
        e = vbox.EcranVbox(vm)
        souris = "souris OK"
        try:
            e.bouger(e.w // 2, e.h // 2)
        except Exception as ex:  # noqa
            souris = f"souris indisponible ({type(ex).__name__})"
        img = e.capture()
        img.thumbnail((640, 480))
        b = io.BytesIO()
        img.save(b, "PNG")
        msg = f"écran {e.w}×{e.h} lu, {souris}" + ("" if ga else " — Guest Additions absentes : installe-les dans la VM")
        log(f"VM « {vm.get('nom')} » (VirtualBox) : test du pilotage — {msg}")
        return {"ok": "OK" in souris and ga, "message": msg, "image": base64.b64encode(b.getvalue()).decode()}
    except Exception as ex:  # noqa
        return {"ok": False, "message": f"{type(ex).__name__} : {ex}"}
    finally:
        if e:
            e.fermer()
        if not deja:
            vbox.veille(vm, log)


def resume(res):
    morceaux = [f"WinOLS {w['edition']} ({w['nom']})" for w in res.get("winols", [])]
    morceaux += [f"ECM Titanium sur le PC ({e['nom']})" for e in res.get("ecm", [])]
    morceaux += [f"VM {'WinOLS' if v['role'] == 'winols' else 'ECM Titanium'} « {v.get('nom', '?')} » ({v['type']})"
                 for v in res.get("vms", []) if v.get("role")]
    return ", ".join(morceaux)


def _lire(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa
        return {}


def _ecrire(p, d):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def appliquer(res, log=print, forcer=None):
    """Règle ce qui est encore vide : VM ECM, VM WinOLS, WinOLS démo et WinOLS sous licence sur le PC.
    forcer = VM dont le rôle vient d'être choisi à la main : elle remplace le réglage actuel de ce rôle."""
    fait = []
    choisie = next((v for v in res["vms"] if forcer and _cle_vm(v) == forcer and v.get("role")), None)
    # VM ECM Titanium : VMware de préférence, sinon VirtualBox (ou celle choisie à la main)
    try:
        from . import ecm
        r = ecm.reglages()
        vmx_ok = bool(r.get("vmx") and Path(r["vmx"]).exists())
        vbox_ok = bool(r.get("vbox")) and r.get("hyperviseur") == "virtualbox"
        v = None
        if choisie and choisie["role"] == "ecm":
            v = choisie
        elif not vmx_ok and not vbox_ok:
            v = next((v for v in res["vms"] if v["role"] == "ecm" and v["type"] == "vmware" and Path(v["fichier"]).exists()), None) \
                or next((v for v in res["vms"] if v["role"] == "ecm" and v["type"] == "virtualbox"), None)
        if v and v["type"] == "vmware" and (v["fichier"] != r.get("vmx") or r.get("hyperviseur") == "virtualbox"):
            ecm.sauver_reglages({**r, "vmx": v["fichier"], "hyperviseur": "vmware"})
            fait.append(f"VM ECM Titanium : {v.get('nom')}")
        elif v and v["type"] == "virtualbox" and (v["id"] != r.get("vbox") or r.get("hyperviseur") != "virtualbox"):
            ecm.sauver_reglages({**r, "vmx": "", "hyperviseur": "virtualbox", "vbox": v["id"],
                                 "vbox_fichier": v.get("fichier", ""), "vbox_nom": v.get("nom", "")})
            fait.append(f"VM ECM Titanium : {v.get('nom')} (VirtualBox)")
    except Exception as e:  # noqa
        log(f"Logiciels : réglage de la VM ECM impossible ({e})")
    # VM WinOLS
    try:
        from . import vmwinols
        r = vmwinols.reglages()
        ok = r.get("id") and (r.get("type") != "vmware" or Path(r.get("fichier", "")).exists())
        v = None
        if choisie and choisie["role"] == "winols":
            v = choisie
        elif not ok:
            v = next((v for v in res["vms"] if v["role"] == "winols"), None)
        if v and v.get("id") != r.get("id"):
            garde = {k: x for k, x in r.items() if k not in ("icone_winols", "ip")}   # autre VM : autre écran, autre IP
            _ecrire(vmwinols.REGLAGES, {**garde, **{k: v[k] for k in ("type", "nom", "id", "fichier") if k in v}})
            fait.append(f"VM WinOLS : {v.get('nom')}")
    except Exception as e:  # noqa
        log(f"Logiciels : réglage de la VM WinOLS impossible ({e})")
    # WinOLS sur le PC : démo (lecture des cartes potentielles) et licence (pilotage complet sans VM)
    cfg = _lire(WINOLS_CFG)
    change = False
    demo = next((w for w in res["winols"] if w["edition"] == "démo"), None)
    lic = next((w for w in res["winols"] if w["edition"] == "licence"), None)
    if demo and not (cfg.get("exe_demo") and Path(cfg["exe_demo"]).exists()):
        cfg["exe_demo"] = demo["exe"]
        change = True
        fait.append(f"WinOLS démo : {demo['nom']}")
    if lic and not (cfg.get("exe") and Path(cfg["exe"]).exists()):
        cfg["exe"] = lic["exe"]
        change = True
        fait.append(f"WinOLS sous licence : {lic['nom']}")
    if change:
        _ecrire(WINOLS_CFG, cfg)
    if fait:
        log("Chemins réglés tout seuls : " + ", ".join(fait))
    return fait
