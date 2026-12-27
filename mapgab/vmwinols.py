"""VM WinOLS (version complète, dans une machine virtuelle) : détection et démarrage.

MapGab cherche la VM dont le nom contient « winols » dans VirtualBox (VBoxManage) et dans VMware Player
(liste des VM récentes). Ce qu'il trouve est noté dans bibliotheque/vms_detectees.json.
"""
import json
import os
import threading
import re
import subprocess
import time
from pathlib import Path

from . import chemins

RACINE = Path(__file__).resolve().parent.parent
DETECTEES = RACINE / "bibliotheque" / "vms_detectees.json"
REGLAGES = RACINE / "bibliotheque" / "winols_vm" / "reglages.json"
SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _vbox():
    return chemins.trouver("vboxmanage")


def _cmd(args, delai=60):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=delai, creationflags=SANS_FENETRE,
                           encoding="utf-8", errors="replace")
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:  # noqa
        return -1, str(e) or type(e).__name__


def vms_virtualbox():
    vb = _vbox()
    if not vb:
        return []
    _, txt = _cmd([vb, "list", "vms"])
    _, actives = _cmd([vb, "list", "runningvms"])
    out = []
    for nom, uuid in re.findall(r'^"(.*)"\s+\{([0-9a-f-]+)\}', txt, re.M):
        _, info = _cmd([vb, "showvminfo", uuid, "--machinereadable"])
        g = dict(re.findall(r'^"?([\w/]+)"?="?(.*?)"?$', info, re.M))
        partages = re.findall(r'^SharedFolderNameMachineMapping\d+="(.*)"', info, re.M)
        out.append({"type": "virtualbox", "nom": nom, "id": uuid, "os": g.get("ostype", ""),
                    "etat": g.get("VMState", ""), "active": uuid in actives,
                    "fichier": g.get("CfgFile", ""), "partages": partages})
    return out


def vms_vmware():
    pref = Path(os.environ.get("APPDATA", "")) / "VMware" / "preferences.ini"
    out = []
    try:
        txt = pref.read_text(encoding="utf-8", errors="ignore")
    except Exception:  # noqa
        return out
    noms = dict(re.findall(r'pref\.mruVM(\d+)\.displayName\s*=\s*"([^"]*)"', txt))
    for n, f in re.findall(r'pref\.mruVM(\d+)\.filename\s*=\s*"([^"]*)"', txt):
        if Path(f).exists():
            out.append({"type": "vmware", "nom": noms.get(n, Path(f).stem), "id": f, "fichier": f})
    return out


def detecter():
    """Toutes les VM connues, et celle de WinOLS si son nom la désigne."""
    vms = vms_virtualbox() + vms_vmware()
    winols = [v for v in vms if "winols" in (v["nom"] + v.get("fichier", "")).lower().replace(" ", "")]
    res = {"quand": time.strftime("%Y-%m-%d %H:%M:%S"), "vms": vms, "winols": winols[0] if winols else None}
    try:
        DETECTEES.parent.mkdir(parents=True, exist_ok=True)
        DETECTEES.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:  # noqa
        pass
    return res


def reglages():
    try:
        return json.loads(REGLAGES.read_text(encoding="utf-8"))
    except Exception:  # noqa
        return {}


def vm():
    r = reglages()
    if r.get("id") and (r.get("type") != "vmware" or Path(r.get("fichier", "")).exists()):
        return r
    v = detecter()["winols"]
    if not v:                          # VM trouvée sur n'importe quel disque (ou rôle choisi à la main)
        try:
            from . import logiciels
            v = next(({k: x[k] for k in ("type", "nom", "id", "fichier") if k in x}
                      for x in logiciels.charger().get("vms", []) if x.get("role") == "winols"), None)
        except Exception:  # noqa
            v = None
    if not v:                          # poste externe : VM copiée dans le dossier « VM » à côté de MapGab
        f = [x for x in (RACINE / "VM").glob("**/*.vmx") if "winols" in str(x).lower().replace(" ", "")]
        if f:
            v = {"type": "vmware", "nom": f[0].stem, "id": str(f[0]), "fichier": str(f[0])}
    if v and r.get("id"):              # garde les réglages (mot de passe VNC, clavier…) avec le nouveau chemin
        v = {**r, **v}
    return v


# ---------------------------------------------------------------- VM VMware « WinOls »
ECHANGE = RACINE / "echange_vm"
PARTAGE_INVITE = r"\\vmware-host\Shared Folders\MapGab"


def vmx():
    v = vm()
    return v["fichier"] if v and v.get("type") == "vmware" else ""


def fenetre():
    """Fenêtre VMware Player de la VM WinOLS (titre « WinOls - 4.51 NP - VMware Workstation 16 Player »)."""
    from pywinauto import Desktop
    for w in Desktop(backend="win32").windows():
        try:
            t = (w.window_text() or "").lower()
            if "winols" in t.replace(" ", "") and ("vmware" in t or w.class_name().startswith("VMUI")) and w.is_visible():
                return w
        except Exception:  # noqa
            continue
    return None


def _vmrun(*args, delai=120):
    return _cmd([chemins.chemin("vmrun"), "-T", "player", *args], delai)


def allumee():
    """La VM tourne-t-elle (avec ou sans fenêtre) ?"""
    x = vmx()
    if not x:
        return False
    c, out = _vmrun("list", delai=30)
    return Path(x).name.lower() in (out or "").lower()


def demarrer(log=print):
    """Démarre (ou reprend) la VM WinOLS SANS fenêtre VMware Player : Player désactive de force le serveur VNC
    intégré (« -sRemoteDisplay.vnc.enabled=FALSE ») ; lancée par vmrun « nogui », le VNC reste actif."""
    x = vmx()
    if not x:
        raise RuntimeError("VM WinOLS introuvable")
    port = vnc_vmware()
    try:
        from . import memoire
        if memoire.decharger_ia():               # IA locale (≈3 Go) retirée de la mémoire pendant le pilotage
            log("Mémoire : IA locale retirée de la mémoire le temps du pilotage de la VM")
    except Exception:  # noqa
        pass
    if non_persistant() and any(Path(x).parent.glob("*.vmss")) and not allumee():
        log("VM WinOLS : session précédente abandonnée, la VM repart propre…")
        arreter_propre(log)
    if not allumee():
        from . import memoire

        def ecm_en_veille():
            from . import ecm
            vx = ecm.trouver_vmx()
            c, out = _vmrun("list", delai=30)
            if vx and Path(vx).name.lower() in (out or "").lower():
                return ecm.fermer_vm(lambda t: None, vx)
            return False
        memoire.preparer(3.6, log, ecm_en_veille)
    if allumee():
        if not port or _port_ouvert("127.0.0.1", port, 1.5):
            return True
        # ouverte dans la fenêtre Player : VNC coupé -> mise en veille puis reprise sans fenêtre
        log("VM WinOLS : ouverte dans VMware Player (VNC coupé par Player) : mise en veille puis reprise sans fenêtre…")
        _vmrun("suspend", x, "hard", delai=240)
        fin = time.time() + 120
        while time.time() < fin and allumee():
            time.sleep(3)
    while SAUVEGARDE_EN_COURS.is_set():
        time.sleep(5)
    _regler_vmx(log)
    from . import vbox
    vbox.veille_vmware_perimee(x, log)
    _mdp_vnc_dans_vmx(log, sans_mdp=reglages().get("vnc_mdp", VNC_MDP) == "")
    log("VM WinOLS : démarrage (sans fenêtre, pilotée par VNC)…")
    c, out = _vmrun("start", x, "nogui", delai=300)
    if c != 0:
        log(f"VM WinOLS : démarrage sans fenêtre refusé ({(out or '').strip()[:120]}), ouverture dans Player")
        subprocess.Popen([chemins.chemin("vmplayer"), x])
    fin = time.time() + 150
    while time.time() < fin:
        if port and _port_ouvert("127.0.0.1", port, 1.5):
            break
        time.sleep(3)
    partage(log)
    return allumee()


def _mdp_vnc_dans_vmx(log=print, sans_mdp=False):
    """VM arrêtée ou en veille : remplace le mot de passe VNC chiffré (inconnu) par celui de MapGab.
    VMware Player n'a pas l'onglet « VNC Connections » : seul le fichier .vmx permet de le régler."""
    try:
        f = Path(vmx())
        txt = f.read_text(encoding="utf-8", errors="ignore")
        mdp = reglages().get("vnc_mdp", VNC_MDP)
        if not sans_mdp and f'RemoteDisplay.vnc.password = "{mdp}"' in txt and "RemoteDisplay.vnc.key" not in txt:
            return False
        bak = f.with_suffix(".vmx.avant_mdp_vnc.bak")
        if not bak.exists():
            __import__("shutil").copy2(f, bak)
        txt = re.sub(r'^RemoteDisplay\.vnc\.(key|password|ip)\s*=.*\n', "", txt, flags=re.M)
        txt = txt.rstrip("\n") + '\nRemoteDisplay.vnc.ip = "127.0.0.1"\n'      # VNC joignable depuis ce PC seulement
        if not sans_mdp:
            txt = txt.rstrip("\n") + f'\nRemoteDisplay.vnc.password = "{mdp}"\n'
        f.write_text(txt, encoding="utf-8")
        log("VM WinOLS : " + ("VNC sans mot de passe (accessible seulement depuis ce PC)" if sans_mdp
                              else "mot de passe VNC de MapGab réglé dans la VM"))
        return True
    except Exception as e:  # noqa
        log(f"VM WinOLS : réglage du mot de passe VNC impossible ({e})")
        return False


def _regler_vmx(log=print):
    """VM arrêtée ou en veille : clavier français pour le VNC de VMware (sinon Windows 7 reçoit un clavier QWERTY)."""
    try:
        f = Path(vmx())
        txt = f.read_text(encoding="utf-8", errors="ignore")
        # disque « non persistant » laissé tel quel (choix de l'utilisateur) : à chaque arrêt complet, la VM revient
        # d'elle-même à son état propre ; la mise en veille, elle, garde la session en cours.
        # Windows 7 de la VM est en clavier anglais (EN) : la table VNC doit être « us » (une table « fr »
        # transforme a->q, w->z, m->;)
        # sans réglage, VMware prend la disposition du PC (AZERTY) : a→q, w→z, m→; dans la VM. On l'écrit donc.
        if not re.search(r'^RemoteDisplay\.vnc\.keyMap\s*=\s*"us"', txt, re.M):
            txt = re.sub(r'^RemoteDisplay\.vnc\.keyMap\s*=.*\n', "", txt, flags=re.M)
            txt = txt.rstrip("\n") + '\nRemoteDisplay.vnc.keyMap = "us"\n'
            f.write_text(txt, encoding="utf-8")
            log("VM WinOLS : clavier VNC réglé en anglais (comme Windows dans la VM)")
    except Exception:  # noqa
        pass


def partage(log=print):
    """Dossier partagé « MapGab » = dossier d'échange unique (echange.py), visible dans la VM :
    \\\\vmware-host\\Shared Folders\\MapGab."""
    from . import vbox, echange
    x = vmx()
    if not x:
        return False
    ok = vbox.partage_vmware(x, echange.dossier(), log)      # toujours le dossier d'échange de CE MapGab
    log(f"VM WinOLS : dossier partagé MapGab {'prêt' if ok else 'non réglé'}")
    return ok


def dossier_cartos():
    """(dossier d'échange sur le PC, [dossiers à ouvrir dans la VM sous Shared Folders]) — voir echange.py."""
    from . import echange
    return echange.dossier(), echange.chemin_vm()


def non_persistant():
    try:
        return bool(re.search(r'\.mode\s*=\s*"independent-nonpersistent"',
                              Path(vmx()).read_text(encoding="utf-8", errors="ignore")))
    except Exception:  # noqa
        return False


def arreter_propre(log=print):
    """Arrêt complet de la VM : avec son disque non persistant, elle repart à neuf au prochain démarrage (aucun
    projet, aucune boîte restée ouverte). Une veille est abandonnée de la même façon. Ne lève jamais d'erreur."""
    x = vmx()
    try:
        if x and any(Path(x).parent.glob("*.vmss")) and not allumee():
            _vmrun("start", x, "nogui", delai=240)        # veille : reprise puis arrêt, sans rien garder
            time.sleep(15)
        if x and allumee():
            _vmrun("stop", x, "hard", delai=180)
        fin = time.time() + 60
        while time.time() < fin and allumee():
            time.sleep(3)
        if not allumee():
            log("VM WinOLS : arrêtée, elle repartira propre (rien n'est gardé)")
            return True
    except Exception:  # noqa
        pass
    return False


def veille(log=print):
    """Mise en veille de la VM (reprise rapide). Ne lève jamais d'erreur."""
    x = vmx()
    try:
        if x:
            c, _ = _vmrun("suspend", x, "hard", delai=180)
            if c == 0 or not allumee():
                log("VM WinOLS : mise en veille")
                return True
    except Exception:  # noqa
        pass
    f = fenetre()
    if f:
        try:
            f.close()
            time.sleep(2)
            from pywinauto import keyboard
            keyboard.send_keys("{ENTER}")
        except Exception:  # noqa
            pass
    return not allumee()


def raccourcis():
    """Raccourcis « VM WinOLS » et « VM ECM Titanium » dans le dossier MapGab."""
    cibles = {}
    w = vmx()
    if w:
        cibles["VM WinOLS"] = w
    try:
        from . import ecm
        e = ecm.trouver_vmx()
        if e:
            cibles["VM ECM Titanium"] = e
    except Exception:  # noqa
        pass
    for nom, f in cibles.items():
        lnk = RACINE / f"{nom}.lnk"
        if lnk.exists():
            continue
        ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut('" + str(lnk).replace("'", "''") + "');"
              "$s.TargetPath='" + chemins.chemin("vmplayer").replace("'", "''") + "';$s.Arguments='\"" + f.replace("'", "''") + "\"';"
              "$s.WorkingDirectory='" + str(Path(f).parent).replace("'", "''") + "';$s.Save()")
        _cmd(["powershell", "-NoProfile", "-Command", ps], 30)
    r = reglages()
    if w and not r.get("id"):
        REGLAGES.parent.mkdir(parents=True, exist_ok=True)
        REGLAGES.write_text(json.dumps({"type": "vmware", "nom": "WinOLS", "id": w, "fichier": w}, ensure_ascii=False),
                            encoding="utf-8")
    return list(cibles)


# ---------------------------------------------------------------- pilotage de WinOLS 4.51 dans la VM, par VNC
PILOTE_PRET = True
VNC_MDP = "mapgab"
MSI_VNC = "tightvnc-2.8.85-gpl-setup-32bit.msi"
DEBUG = RACINE / "bibliotheque" / "debug"


class EtapeVm(Exception):
    pass


def _port_ouvert(ip, port=5900, delai=0.4):
    import socket
    try:
        with socket.create_connection((ip, port), timeout=delai):
            return True
    except OSError:
        return False


def _ip_par_mac():
    """Adresse MAC de la VM (fichier .vmx) retrouvée dans la table ARP de Windows."""
    try:
        txt = Path(vmx()).read_text(encoding="utf-8", errors="ignore")
        macs = [m.lower().replace(":", "-") for m in
                re.findall(r'ethernet\d+\.(?:generatedAddress|address)\s*=\s*"([0-9a-fA-F:]+)"', txt)]
        _, arp = _cmd(["arp", "-a"], 20)
        for l in arp.splitlines():
            if any(mac in l.lower() for mac in macs):
                return l.split()[0]
    except Exception:  # noqa
        pass
    return None


def _ip_par_balayage():
    """Balaye les réseaux VMware de l'hôte (VMnet1 / VMnet8) à la recherche d'un serveur VNC."""
    from concurrent.futures import ThreadPoolExecutor
    _, txt = _cmd(["ipconfig"], 20)
    reseaux, dans = [], False
    for l in txt.splitlines():
        if re.search(r"VMnet\d", l):
            dans = True
        elif l and not l.startswith(" "):
            dans = False
        m = re.search(r"IPv4.*?:\s*(\d+\.\d+\.\d+)\.(\d+)", l)
        if dans and m:
            reseaux.append((m.group(1), int(m.group(2))))
    for base, hote in reseaux:
        ips = [f"{base}.{i}" for i in range(2, 255) if i != hote]
        with ThreadPoolExecutor(64) as ex:
            for ip, ok in zip(ips, ex.map(_port_ouvert, ips)):
                if ok:
                    return ip
    return None


def ip_invitee(log=print, delai=240):
    """IP de la VM : mémorisée, puis VMware Tools, puis table ARP, puis balayage des réseaux VMware (port 5900)."""
    r = reglages()
    if r.get("ip") and _port_ouvert(r["ip"], delai=1.5):
        return r["ip"]
    fin = time.time() + delai
    while time.time() < fin:
        c, out = _vmrun("getGuestIPAddress", vmx(), delai=30)
        m = re.search(r"(\d+\.\d+\.\d+\.\d+)", out or "")
        ip = (m.group(1) if c == 0 and m else None) or _ip_par_mac() or _ip_par_balayage()
        if ip:
            if _port_ouvert(ip, delai=1.5):
                r["ip"] = ip
                REGLAGES.parent.mkdir(parents=True, exist_ok=True)
                REGLAGES.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
            return ip
        time.sleep(10)
    raise EtapeVm("adresse IP de la VM WinOLS introuvable : la VM a-t-elle une carte réseau (NAT ou Host-only) ? "
                  "TightVNC Server est-il installé dedans (installer_vnc.bat) ?")


def vnc_vmware():
    """Serveur VNC intégré à VMware (option « VNC Connections » de la VM) : il tourne sur le PC lui-même,
    sans réseau ni logiciel dans la VM. Renvoie le port, ou None s'il n'est pas activé."""
    try:
        txt = Path(vmx()).read_text(encoding="utf-8", errors="ignore")
    except Exception:  # noqa
        return None
    if not re.search(r'RemoteDisplay\.vnc\.enabled\s*=\s*"TRUE"', txt, re.I):
        return None
    m = re.search(r'RemoteDisplay\.vnc\.port\s*=\s*"(\d+)"', txt)
    return int(m.group(1)) if m else 5900


def _essayer_vnc(hote, port, log):
    """Une seule tentative avec le mot de passe retenu : VMware bloque un moment après un mauvais mot de passe."""
    from .vnc import Vnc
    return Vnc(hote, port, reglages().get("vnc_mdp", VNC_MDP))


import threading
DEMANDE_MDP = {"attente": False, "evt": threading.Event(), "mdp": None}


def demander_mdp(log, delai=600):
    """Demande le mot de passe VNC à l'utilisateur (fenêtre dans MapGab) et l'attend."""
    DEMANDE_MDP["mdp"] = None
    DEMANDE_MDP["evt"].clear()
    DEMANDE_MDP["attente"] = True
    log("VM WinOLS : tape le mot de passe VNC de la VM dans la fenêtre ouverte par MapGab")
    try:
        if not DEMANDE_MDP["evt"].wait(delai) or not DEMANDE_MDP["mdp"]:
            raise EtapeVm("mot de passe VNC non saisi")
    finally:
        DEMANDE_MDP["attente"] = False
    r = reglages(); r["vnc_mdp"] = DEMANDE_MDP["mdp"]
    REGLAGES.parent.mkdir(parents=True, exist_ok=True)
    REGLAGES.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")


def recevoir_mdp(mdp):
    DEMANDE_MDP["mdp"] = mdp
    DEMANDE_MDP["evt"].set()


def connecter_vnc(log=print, delai=180):
    from .vnc import Vnc
    port = vnc_vmware()
    if port:                                    # 1) VNC intégré à VMware, sur ce PC (le plus fiable)
        fin, err = time.time() + 90, ""
        while time.time() < fin:
            try:
                v = _essayer_vnc("127.0.0.1", port, log)
                log(f"VM WinOLS : connecté par le VNC de VMware (port {port}, écran {v.w}×{v.h})")
                return v
            except Exception as e:  # noqa
                err = str(e) or type(e).__name__
                print("VNC VMware :", err)
                essai = getattr(connecter_vnc, "mdp_regle", 0)
                if "mot de passe" in err and essai < 2:
                    # mot de passe inconnu : veille, réglage du mot de passe de MapGab dans la VM (puis, si
                    # VMware ne l'accepte pas, VNC sans mot de passe), reprise
                    connecter_vnc.mdp_regle = essai + 1
                    log("VM WinOLS : mot de passe VNC inconnu, MapGab règle le sien (veille + reprise de la VM)…")
                    r = reglages(); r["vnc_mdp"] = VNC_MDP
                    REGLAGES.parent.mkdir(parents=True, exist_ok=True)
                    REGLAGES.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
                    _vmrun("suspend", vmx(), "hard", delai=240)
                    t0 = time.time()
                    while time.time() - t0 < 120 and allumee():
                        time.sleep(3)
                    _mdp_vnc_dans_vmx(log, sans_mdp=essai == 1)
                    if essai == 1:
                        r = reglages(); r["vnc_mdp"] = ""
                        REGLAGES.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
                    _vmrun("start", vmx(), "nogui", delai=300)
                    t0 = time.time()
                    while time.time() - t0 < 150 and not _port_ouvert("127.0.0.1", port, 1.5):
                        time.sleep(3)
                    fin = max(fin, time.time() + 60)
                    continue
                if "mot de passe" in err:
                    demander_mdp(log)          # l'utilisateur tape le mot de passe, puis on réessaie
                    time.sleep(8)              # VMware fait patienter après un mot de passe refusé
                    fin = max(fin, time.time() + 60)
                    continue
                time.sleep(6)
        log(f"VM WinOLS : VNC de VMware (port {port}) sans réponse ({err}), essai par le réseau de la VM…")
        if not vmx():
            raise EtapeVm("VM WinOLS introuvable")
    ip = ip_invitee(log)
    mdp = reglages().get("vnc_mdp", VNC_MDP)
    fin, err = time.time() + delai, ""
    while time.time() < fin:
        try:
            v = Vnc(ip, 5900, mdp)
            log(f"VM WinOLS : connecté par VNC ({ip}, écran {v.w}×{v.h})")
            return v
        except Exception as e:  # noqa
            err = str(e) or type(e).__name__
            time.sleep(5)
    raise EtapeVm(f"TightVNC Server ne répond pas dans la VM ({ip} : {err}). Dans la VM, lance une fois "
                  r"\\vmware-host\Shared Folders\MapGab\installer_vnc.bat (clic droit > Exécuter en tant qu'administrateur)")


class Ecran:
    """Écran de la VM vu par VNC + lecture OCR, coordonnées = pixels de la VM."""

    def __init__(self, v):
        self.v, self.img, self.lignes = v, None, []

    def lire(self):
        from . import ocr, apercu
        if getattr(self, "verifier", None):
            self.verifier()                     # arrêt demandé : on s'arrête tout de suite
        self.img = self.v.capture()
        apercu.publier(self.img, "WinOLS (VM)")
        self.lignes = ocr.lire_image(self.img)
        if self._checksum_en_ligne() or self._refuser_internet() or self._sans_enregistrer():   # checksum en ligne, mises à jour : refusés
            time.sleep(1)
            self.img = self.v.capture()
            apercu.publier(self.img, "WinOLS (VM)")
            self.lignes = ocr.lire_image(self.img)
        return self.lignes

    def _sans_enregistrer(self):
        """« Save changes? » de WinOLS (projet resté ouvert) : MapGab n'enregistre jamais rien -> « Close ALL WITHOUT
        saving » (ou « Non »)."""
        t = " ".join(l["t"] for l in self.lignes)
        if not re.search(r"Save changes|unsaved changes|[ÄA]nderungen speichern|Enregistrer les modifications", t, re.I):
            return False
        b = next((l for l in self.lignes if re.search(r"WITHOUT\s+saving|ohne\s+Speichern|sans\s+enregistrer", l["t"], re.I)), None)
        if b:
            from .ocr import x_de
            self.v.clic(x_de(b, r"WITHOUT|ohne|sans") + 20, b["y"])
            return True
        return False

    def _refuser_internet(self):
        """Toute demande de mise à jour, de recherche ou d'enregistrement par Internet est refusée (la VM n'a pas
        Internet et doit rester telle quelle) : Non / Annuler / Plus tard, jamais Oui."""
        cles = [l for l in self.lignes
                if re.search(r"update|aktualisier|mise.{0,3}jour|internet|online|en ligne|download|t[ée]l[ée]charg|"
                             r"search now|register now|enregistrer maintenant|web.?shop|evc\.de", l["t"], re.I)
                and not re.search(r"perhaps due to an update|hasn.t been updated|not registered|Register now\.{3}",
                                  l["t"], re.I)]          # bandeau permanent de WinOLS : pas une question
        if not cles:
            return False
        boutons = [l for l in self.lignes if re.match(r"^\W*(No|Non|Nein|Cancel|Annuler|Abbrechen|Later|Plus tard|"
                                                      r"Sp[äa]ter|Close|Fermer|Schlie[ßs]en|Restart Later)\W*$", l["t"], re.I)]
        # le bouton doit appartenir à la même boîte : juste en dessous du texte qui parle d'Internet / mise à jour
        b = next((x for x in boutons for c in cles if 0 < x["y"] - c["y"] < 260 and abs(x["x"] - c["x"]) < 600), None)
        if not b:
            return False
        self.v.clic(b["x"] + 10, b["y"])
        return True

    def _checksum_en_ligne(self):
        """L'utilisateur vérifie lui-même son checksum : l'assistant WinOLS de recherche de checksum en ligne
        (qui enverrait des données à evc.de) est fermé par « Cancel », jamais lancé."""
        t = " ".join(l["t"] for l in self.lignes)
        if re.search(r"search online for matching checksum|No checksums were found|online.{0,20}checksum module", t, re.I):
            # « Aucun checksum trouvé, chercher en ligne ? » (Oui / Non) : toujours Non. Les boutons de cette boîte
            # ne sont pas toujours lus à l'écran : « No » est repéré par rapport à « Don't display this message again »
            # (Non = 121 px à droite, 22 px plus bas), sinon Échap (= fermer sans chercher).
            non = next((l for l in self.lignes if re.match(r"^\W*(No|Non|Nein)\W*$", l["t"], re.I)), None)
            if non:
                self.v.clic(non["x"] + 8, non["y"])
            else:
                ref = next((l for l in self.lignes if re.search(r"display.{0,8}message again|nicht mehr anzeigen|ne plus afficher",
                                                                 l["t"], re.I)), None)
                if ref:
                    self.v.clic(int(ref["x"]) + 121, int(ref["y"]) + 22)
                else:
                    self.v.touche("esc")
            return True
        if not re.search(r"checksum.?online|Search checksum", t, re.I):
            return False
        an = next((l for l in self.lignes if re.match(r"^\W*(Cancel|Annuler)\W*$", l["t"], re.I)), None)
        if an:
            self.v.clic(an["x"] + 10, an["y"])
        else:
            self.v.touche("esc")
        return True

    def texte(self):
        return " | ".join(l["t"] for l in self.lignes)

    def cherche(self, motif, lignes=None, dernier=False):
        from .ocr import x_de
        lignes = self.lignes if lignes is None else lignes
        tr = [l for l in lignes if re.search(motif, l["t"], re.I)]
        if not tr:
            return None
        l = max(tr, key=lambda l: l["y"]) if dernier else tr[0]
        return {**l, "x": x_de(l, motif.lstrip("^").rstrip("$"))}

    def attendre(self, motif, delai=30, absent=False):
        from .attente import Delai
        d = Delai(delai)
        while d.reste():
            self.lire()
            l = self.cherche(motif)
            if (l is None) == absent:
                return l or True
            time.sleep(1.5)
        return None

    def clic_texte(self, l, dx=10, double=False):
        from . import apercu
        apercu.clic(l["x"] + dx, l["y"])
        self.v.clic(l["x"] + dx, l["y"], double=double)

    def debug(self, nom):
        try:
            DEBUG.mkdir(parents=True, exist_ok=True)
            base = DEBUG / f"{time.strftime('%Y%m%d_%H%M%S')}_{nom}"
            if self.img is not None:
                self.img.save(str(base) + ".jpg", quality=75)
            Path(str(base) + ".txt").write_text(json.dumps(self.lignes, ensure_ascii=False, indent=1), encoding="utf-8")
            return str(base)
        except Exception:  # noqa
            return None


MSG_OK = r"^\W*(OK|Oui|Yes|Ja|Restart Later|Red[ée]marrer plus tard|Plus tard|Later)\W*$"
MSG_NON = r"^\W*(Non|No|Nein|Ne pas enregistrer|Don't Save|Nicht speichern)\W*$"
IMPORT = r"Import|Assistant|Wizard|Ouvrir|Open|[ÖO]ffnen"
FIN_IMPORT = r"Terminer imm|Finish imm|Sofort fertig|Terminer|Finish|Fertig stellen|Fertigstellen"
SUIVANT = r"^\W*(Suivant|Next|Weiter)\b"
# le nombre entre parenthèses est parfois lu « (O) » au lieu de « (0) » : O, o, l et I sont acceptés comme chiffres
ENTETE = re.compile(r"(Cartes?\s+potentielles?|Potential maps?|M[öo]gliche Kennfelder|Kennfeldvorschl\w*)\s*\(([\dOoIl]+)\)", re.I)
LISTE_VIDE = {"vide": False}        # dernière lecture : WinOLS annonçait « Potential maps (0) »


def _nombre(t):
    return int(t.translate(str.maketrans("OoIl", "0011")))
LIGNE = re.compile(r"^\W*([0-9A-F]{4,8})\s+(.+?)\s*$", re.I)


def _fermer_messages(e):
    """Petites boîtes (redémarrer plus tard, info, avertissements) : bouton OK / Plus tard."""
    for _ in range(4):
        if re.search(r"Import.?Wizard|Assistant d.import", e.texte(), re.I):
            # assistant d'import resté ouvert d'une session interrompue : annulé, on repart d'un WinOLS propre
            b = e.cherche(r"^\W*(Cancel|Annuler|Abbrechen)\W*$", dernier=True)
            if b:
                e.clic_texte(b, dx=10)
            else:
                e.v.touche("esc")
            time.sleep(2)
            e.lire()
            continue
        b = e.cherche(r"Restart Later|Red[ée]marrer plus tard")
        if not b:
            b = e.cherche(MSG_OK) if re.search(r"Microsoft Windows|Information|Hinweis|Avertissement|Warning|Achtung",
                                                e.texte(), re.I) else None
        if not b:
            return
        e.clic_texte(b, dx=5)
        time.sleep(1.5)
        e.lire()


def _winols_ouvert(e):
    t = e.texte()
    return bool(re.search(r"WinOLS\s*4\.\d|Map selection|Projects,\s*Versions|S[ée]lection (des )?cartes|"
                          r"Kennfeldauswahl|Press F1 to receive help", t, re.I) or
                (re.search(r"\bProje[ck]t", t) and re.search(r"Hardware|Miscell|Window|Fen[êe]tre|Ansicht|View", t)))


def _lancer_winols(e, log):
    log("VM WinOLS : lancement de WinOLS…")
    for _ in range(3):
        e.v.bouger(e.v.w // 2, e.v.h // 2)                       # la souris ne doit pas cacher le nom de l'icône
        time.sleep(0.5)
        e.lire()
        ic = e.cherche(r"^\W*W\w{0,3}\s?OLS\W*$")
        r = reglages()
        if ic:
            pos = (ic["x"] + 12, ic["y"] - 30)                  # l'icône est au-dessus de son nom
            if r.get("icone_winols") != list(pos):
                r["icone_winols"] = list(pos)
                REGLAGES.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        elif r.get("icone_winols"):
            pos = tuple(r["icone_winols"])
        else:
            pos = (57, 210)                                      # 2e icône en haut à gauche (sous la Corbeille)
        e.v.clic(*pos, double=True)
        for _ in range(40):
            time.sleep(3)
            e.lire()
            _fermer_messages(e)
            if _winols_ouvert(e):
                return
    raise EtapeVm("WinOLS ne s'ouvre pas dans la VM")


DIALOGUE_FICHIER = r"File name|Nom du fichier|Dateiname|Look in|Rechercher dans|Suchen in"


def _fermer_aide(e):
    """Fenêtre d'aide de WinOLS (« Hide Back Forward Home Print ») ouverte par erreur : on la ferme par sa croix."""
    if e.cherche(r"Hide.*Back.*Forward|^\W*Hide\W*$") and e.cherche(r"WinOLS 4\.50"):
        t = e.cherche(r"WinOLS 4\.50")
        e.v.clic(e.v.w - 20, t["y"])
        time.sleep(1)
        e.lire()


def _menu(e, nom, items):
    """Ouvre un menu de WinOLS par la souris et clique la première entrée trouvée parmi `items` (regex)."""
    m = next((l for l in e.lignes if l["y"] < 80 and re.search(nom, l["t"])), None)
    if not m:
        return False
    from .ocr import x_de
    e.v.clic(x_de(m, nom) + 15, m["y"])
    time.sleep(1.2)
    e.lire()
    for it in items:
        l = next((l for l in e.lignes if l["y"] > m["y"] + 8 and re.search(it, l["t"], re.I)), None)
        if l:
            e.v.clic(x_de(l, it) + 20, l["y"])
            return True
    e.v.touche("esc")
    e.v.touche("esc")
    return False


def _saisir(e, texte, y_champ, motif):
    """Tape un texte dans le champ cliqué et vérifie à l'écran (QWERTY, puis AZERTY si VMware convertit).
    La table clavier du VNC de VMware ne change qu'au démarrage complet de la VM : après une veille, la bonne façon
    de taper peut changer. On garde celle dont le résultat ressemble le plus au texte voulu."""
    from difflib import SequenceMatcher
    def coller(t):
        # presse-papiers du VNC puis Ctrl+V : aucune dépendance à la disposition du clavier (« \\ », a/q, w/z…)
        e.v.presse_papiers(t)
        time.sleep(0.4)
        e.v.touche("ctrl+v")
    modes = {"coller": coller, "normal": e.v.taper, "us_via_fr": e.v.taper_us_via_fr, "azerty": e.v.taper_azerty}
    connu = reglages().get("mode_clavier")
    # Windows de la VM en QWERTY (anglais) et VNC réglé « us » : frappe QWERTY normale juste après le collage
    # Windows de la VM en QWERTY (anglais) et VNC réglé « us » : frappe QWERTY normale d'abord (constaté : en
    # « us_via_fr », a donne q -> la table VNC est bien US) ; le collage ne passe pas par le VNC de VMware.
    ordre = ["normal", "us_via_fr", "azerty"]
    cible = re.sub(r"\W", "", texte.lower())
    meilleur, score_max = ordre[0], -1.0
    for mode in ordre:
        taper = modes[mode]
        e.v.touche("end")                           # vide le champ sans dépendre de la touche A
        e.v.touche("shift+home")
        e.v.touche("delete")
        taper(texte)
        time.sleep(2.5 if texte.startswith("\\\\") else 0.6)   # chemin réseau : Windows le résout avant d'afficher
        e.lire()
        proches = [l for l in e.lignes if abs(l["y"] - y_champ) < 18]
        score = max((SequenceMatcher(None, cible, re.sub(r"\W", "", l["t"].lower())).ratio() for l in proches), default=0)
        try:
            (DEBUG / "saisie_modes.txt").open("a", encoding="utf-8").write(
                f"{time.strftime('%H:%M:%S')} {mode}: {score:.2f} | " + " / ".join(l["t"] for l in proches) + "\n")
        except Exception:  # noqa
            pass
        if score > score_max:
            meilleur, score_max = mode, score
        if any(re.search(motif, l["t"], re.I) for l in proches) or score >= 0.8:
            r = reglages()
            if r.get("mode_clavier") != mode:            # on retient la bonne façon de taper
                r["mode_clavier"] = mode
                REGLAGES.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
            return True
    e.debug("vmwinols_saisie")
    # rien de sûr à l'écran : on retape avec la façon qui a donné le résultat le plus proche
    e.v.touche("end")
    e.v.touche("shift+home")
    e.v.touche("delete")
    modes[meilleur](texte)
    time.sleep(0.4)
    return score_max >= 0.6


def _carre_droite(img, y_texte):
    """Les deux petits carrés clairs en haut à droite, juste au-dessus du bandeau : centre de celui de droite."""
    W = img.width
    for y in range(y_texte - 8, max(0, y_texte - 60), -1):
        ligne = [img.getpixel((x, y)) > 232 for x in range(W - 70, W)]
        runs, debut = [], None
        for i, b in enumerate(ligne + [False]):
            if b and debut is None:
                debut = i
            elif not b and debut is not None:
                runs.append((debut, i - 1))
                debut = None
        petits = [r for r in runs if 5 <= r[1] - r[0] + 1 <= 14]
        if len(petits) >= 2:
            # hauteur du carré : lignes claires consécutives à cette abscisse
            x0 = W - 70 + (petits[-1][0] + petits[-1][1]) // 2
            h = [yy for yy in range(y - 12, y + 13) if img.getpixel((x0, yy)) > 232]
            if 5 <= len(h) <= 16:
                return x0, (min(h) + max(h)) // 2
    return None


def _nettoyer_demarrage(e, log, delai=40):
    """Juste après l'ouverture de WinOLS, avant tout : la fenêtre Windows « You must restart your computer » arrive
    quelques secondes plus tard (→ « Restart Later ») et le bandeau de mise à jour s'affiche (→ sa croix).
    On attend que les deux soient réglés et que l'écran reste calme deux lectures de suite."""
    fin, calme = time.time() + delai, 0
    while time.time() < fin and calme < 2:
        time.sleep(2.5)
        e.lire()
        b = e.cherche(r"^\W*(Restart Later|Red[ée]marrer plus tard|Sp[äa]ter neu starten)\W*$")
        if b:
            e.clic_texte(b, dx=10)
            log("VM WinOLS : « Restart Later » (redémarrage de Windows refusé)")
            calme = 0
            continue
        if e.cherche(r"not registered|been updated|re.?registered|Search now for updates"):
            _fermer_bandeau(e, log)
            calme = 0
            continue
        calme += 1


def _fermer_bandeau(e, log):
    """Bandeau « WinOLS hasn't been updated… / Search now for updates » au démarrage : fermé par sa croix (en haut à
    droite du bandeau, visible seulement au survol). Jamais « Search now for updates » (pas d'Internet dans la VM)."""
    for _ in range(2):
        e.lire()
        l = e.cherche(r"not registered|been updated|re.?registered") or e.cherche(r"Search now for updates")
        if not l or e.img is None:
            return False
        img = e.img.convert("L")
        x = img.width - 14
        # haut du bandeau : première ligne au-dessus du texte dont la teinte change nettement
        haut, ref = int(l["y"]) - 10, img.getpixel((x, int(l["y"])))
        for y in range(int(l["y"]) - 4, max(0, int(l["y"]) - 40), -1):
            if abs(img.getpixel((x, y)) - ref) > 18:
                haut = y + 1
                break
        # bande foncée juste au-dessus du bandeau, avec deux petits carrés blancs à droite : le bandeau se ferme par
        # le carré de DROITE (pas de croix visible) — d'après les photos de l'utilisateur
        carre = _carre_droite(img, int(l["y"]))
        if carre:
            if True:
                cx, ym = carre
                e.v.bouger(cx, ym)
                time.sleep(0.4)
                e.v.clic(cx, ym)
                time.sleep(1.2)
                e.lire()
                if not e.cherche(r"not registered|been updated|re.?registered|Search now for updates"):
                    log("VM WinOLS : bandeau de mise à jour refermé (carré de droite)")
                    return True
        e.v.bouger(x - 6, haut + 9)                      # survol : la croix apparaît
        time.sleep(0.7)
        im2 = e.v.capture().convert("L")
        sombres = [(xx, yy) for xx in range(img.width - 40, img.width - 1) for yy in range(haut, haut + 24)
                   if im2.getpixel((xx, yy)) < 90]
        if sombres:
            cx = sum(p[0] for p in sombres) // len(sombres)
            cy = sum(p[1] for p in sombres) // len(sombres)
        else:
            cx, cy = x - 6, haut + 9
        e.v.clic(cx, cy)
        time.sleep(1)
        e.lire()
        if not e.cherche(r"not registered|been updated|re.?registered|Search now for updates"):
            log("VM WinOLS : bandeau de mise à jour refermé (aucune recherche lancée)")
            return True
    return False


CHAMPS_VEHICULE = [("marque", r"^\W*(Producer|Manufacturer|Make|Hersteller|Constructeur|Fabricant|Marque)\W*:?\s*$"),
                   ("modele", r"^\W*(Model|Series|Mod[èe]le|S[ée]rie|Modell|Baureihe)\W*:?\s*$"),
                   ("moteur", r"^\W*(Engine|Motor|Moteur|Motorisation)\W*:?\s*$")]


def _valeur_a_droite(e, lab, largeur=260):
    """Texte du champ à droite d'une étiquette (vide ou exemple grisé « e.g. … » = vide)."""
    t = " ".join(l["t"] for l in e.lignes if abs(l["y"] - lab["y"]) < 10 and lab["x"] + 20 < l["x"] < lab["x"] + largeur)
    return "" if re.match(r"^\s*(e\.?\s?g\.?|z\.?\s?B\.?|ex\.)", t, re.I) else t.strip()


def _ecrire_champ(e, lab, val, decal=None):
    x = lab["x"] + (decal or (9 * len(lab["t"].strip()) + 60))
    e.v.clic(int(min(x, e.v.w - 40)), int(lab["y"]))
    time.sleep(0.3)
    return _saisir(e, val, lab["y"], re.escape(val[:4]))


def _champ_au_dessus(e, typ):
    """Champ blanc du nom de fichier, juste au-dessus de la liste des types : cherché dans l'image (l'écart varie
    selon la VM : 29 px sur la VM d'origine, 43 sur l'ancienne)."""
    x = int(typ["x"]) + 150
    if e.img is not None:
        img = e.img.convert("L")
        blanc = [y for y in range(int(typ["y"]) - 12, max(0, int(typ["y"]) - 60), -1) if img.getpixel((x, y)) > 235]
        if blanc:
            bloc = [blanc[0]]
            for y in blanc[1:]:
                if bloc[-1] - y > 1:
                    break
                bloc.append(y)
            if len(bloc) >= 8:
                return (bloc[0] + bloc[-1]) // 2
    return int(typ["y"]) - 29


def _remplir_fiche(e, ind, log):
    """Page « Project properties » de l'assistant : fiche véhicule, fiche ECU (avec le n° ECU s'il est connu) et
    moteur. Ce que WinOLS a lui-même lu dans le fichier (constructeur, build, n° de logiciel…) n'est jamais remplacé :
    MapGab ne remplit que les champs vides."""
    if not e.cherche(r"properties|Eigenschaften|Propri[ée]t[ée]s"):
        return False
    fait = []
    prod = sorted([l for l in e.lignes if re.fullmatch(r"\W*(Producer|Hersteller|Constructeur)\W*:?\W*", l["t"].strip())],
                  key=lambda l: (l["x"], l["y"]))
    # colonne de gauche = véhicule ; colonne du milieu : en haut l'ECU, en bas le moteur
    gauche = [l for l in prod if l["x"] < e.v.w * 0.25]
    milieu = sorted([l for l in prod if l["x"] >= e.v.w * 0.25], key=lambda l: l["y"])
    cibles = []
    if gauche:
        cibles.append((gauche[0], ind.get("marque_winols") or ind.get("marque"), True))
    # fiche WinOLS 4.51 : véhicule « Series » = modèle, « Model » = motorisation ; ECU « ECU-Nr. ECU » = n° Bosch
    for motif, cle, forcer in ((r"^\W*(Series|Baureihe|S[ée]rie)\W*:?\W*$", "modele", True),
                               (r"^\W*(Model|Modell|Mod[èe]le)\W*:?\W*$", "moteur", True),
                               (r"^\W*(Model year|Baujahr|Ann[ée]e)\W*:?\W*$", "annee", True),
                               (r"^\W*Build\W*:?\W*$", "build", False),
                               (r"^\W*ECU.?Nr\.?\s*ECU\W*:?\W*$", "n_ecu", False),
                               (r"^\W*Software\W*:?\W*$", "logiciel", False),
                               (r"^\W*Displacement\W*:?\W*$", "cylindree_l", False),
                               (r"^\W*(Output|Leistung|Puissance)\W*:?\W*$", "puissance", False)):
        lab = e.cherche(motif)
        if lab:
            cibles.append((lab, ind.get(cle), forcer))
    if milieu:
        cibles.append((milieu[0], ind.get("fabricant_ecu"), False))
    if len(milieu) > 1:
        cibles.append((milieu[-1], ind.get("marque_winols") or ind.get("marque"), False))
    for lab, val, forcer in cibles:
        val = str(val or "").strip()
        if not val:
            continue                                    # inconnu : on passe outre
        actuel = _valeur_a_droite(e, lab)
        if actuel and not forcer:
            continue                                    # déjà lu par WinOLS dans le fichier : on n'y touche pas
        if actuel.upper() == val.upper():
            continue
        if _ecrire_champ(e, lab, val):
            fait.append(f"{lab['t'].strip(' :')} {val}")
        e.lire()
    if fait:
        log("VM WinOLS : fiche du projet remplie (" + ", ".join(fait) + ")")
    return bool(fait)


def _remplir_vehicule(e, ind, log):
    """Page de l'assistant d'import avec les champs du véhicule : marque, modèle et motorisation y sont écrits, pour
    que le projet WinOLS soit bien rangé et retrouvé par les recherches par marque et modèle. Rien n'est écrit si
    les étiquettes ne sont pas lues à l'écran."""
    fait = []
    for cle, motif in CHAMPS_VEHICULE:
        val = str((ind or {}).get(cle) or "").strip()
        lab = e.cherche(motif)
        if not val or not lab:
            continue
        x = lab["x"] + 9 * len(lab["t"].strip()) + 60             # champ juste à droite de l'étiquette
        e.v.clic(int(min(x, e.v.w - 40)), int(lab["y"]))
        time.sleep(0.3)
        if _saisir(e, val, lab["y"], re.escape(val[:4])):
            fait.append(f"{cle} {val}")
    if fait:
        log("VM WinOLS : véhicule écrit dans le projet (" + ", ".join(fait) + ")")
    return bool(fait)


def _champ_dossier_ok(e, y_champ):
    """Le champ « Source folder » contient-il le dossier partagé de MapGab ? L'OCR coupe souvent la ligne
    (« vmware-host / Shared » seul) : le début du chemin suffit, rien d'autre n'y est jamais écrit par MapGab."""
    return any(abs(l["y"] - y_champ) < 40 and re.search(r"vmware.?h\w*st\W{1,3}Shared|MapGab\W{0,2}import.?winols",
                                                        l["t"], re.I) for l in e.lignes)


def _parcourir_dossier(e, y_champ, log):
    """Choisit le dossier d'import avec le bouton « … » et la souris : Ordinateur → dossiers partagés de VMware →
    MapGab → import_winols. Rien à taper : le clavier de la VM (anglais) et celui de VMware ne se contredisent plus."""
    btn = next((l for l in e.lignes if abs(l["y"] - y_champ) < 18 and re.fullmatch(r"\W*\.{2,3}\W*", l["t"].strip())), None)
    lab = e.cherche(r"Source folder|Dossier source|Quellordner")
    if btn:
        e.v.clic(btn["x"] + 6, btn["y"])
    elif lab:                                           # bouton « … » : 1118 px à droite de l'étiquette (fenêtre fixe)
        e.v.clic(int(min(lab["x"] + 1118, e.v.w - 10)), int(lab["y"] + 33))
    else:
        return False
    if not e.attendre(r"Browse for (Files or )?Folders?|Please choose a directory|Rechercher un dossier|Ordner suchen|"
                      r"Select (a )?folder", 10):
        log("VM WinOLS : la fenêtre de choix du dossier ne s'ouvre pas")
        return False
    e.debug("vmwinols_parcourir_1")
    dossier = e.cherche(r"^\W*(Folder|Dossier|Ordner)\W*:")
    if dossier and any(abs(l["y"] - dossier["y"]) < 14 and re.search(r"import.?winols", l["t"], re.I) for l in e.lignes):
        etapes = []                                     # déjà sur import_winols : OK suffit
    elif e.cherche(r"Shared Folders|Dossiers partag"):
        etapes = [r"Shared Folders|Dossiers partag", r"^\W*MapGab\W*$", r"import.?winols"]
    else:
        etapes = [r"^\W*(Network|R[ée]seau)\W*$", r"vmware.?host", r"Shared Folders|Dossiers partag",
                  r"^\W*MapGab\W*$", r"import.?winols"]
    for i, motif in enumerate(etapes):
        el = None
        for _ in range(6):
            e.lire()
            el = e.cherche(motif)
            if el:
                break
            time.sleep(1)
        if not el:
            log(f"VM WinOLS : « {motif} » introuvable dans la fenêtre de choix du dossier")
            e.v.touche("esc")
            return False
        e.clic_texte(el, dx=12)                         # sélectionne
        if i < len(etapes) - 1:
            e.v.touche("right")                         # déplie le dossier (flèche droite)
            time.sleep(1.2)
    e.lire()
    e.debug("vmwinols_parcourir_2")
    e.v.touche("enter")                                 # OK de la fenêtre de choix (bouton par défaut)
    time.sleep(1.5)
    e.lire()
    e.debug("vmwinols_parcourir_3")
    if e.cherche(r"Browse for (Files or )?Folders?|Please choose a directory"):
        log("VM WinOLS : la fenêtre de choix du dossier ne se referme pas")
        e.v.touche("esc")
        return False
    return _champ_dossier_ok(e, y_champ)


ASSISTANT = r"Import.?Wizard|Import assistant|Assistant d.import|Importassistent"


def _signe_moins(e, l):
    """Centre du petit carré [–] de l'arbre, à gauche de l'icône de la ligne l (cherché aux pixels)."""
    if e.img is None:
        return None
    im = e.img.convert("RGB")
    y0, xt = int(l["y"]), int(l["x"])
    gris = lambda px: 270 <= sum(px) <= 600 and max(px) - min(px) < 40
    pix = lambda x, y: 0 <= x < im.width and 0 <= y < im.height and gris(im.getpixel((x, y)))
    cols = [x for x in range(max(0, xt - 90), xt + 20)
            if sum(1 for y in range(y0 - 7, y0 + 8) if pix(x, y)) >= 7]
    for a in cols:                                      # deux bords verticaux espacés de 7 à 14 px…
        for b in (c for c in cols if 7 <= c - a <= 14):
            ys = [y for y in range(y0 - 8, y0 + 9) if sum(1 for x in range(a, b + 1) if pix(x, y)) >= b - a - 1]
            if len(ys) >= 2 and 7 <= ys[-1] - ys[0] <= 14:  # …et deux bords horizontaux : le carré [–]
                return (a + b) // 2, (ys[0] + ys[-1]) // 2
    return None


def _replier_disque_c(e, log):
    """Replie « Local Disk (C:) » (clic sur son [–]) pour que « Shared Folders » remonte sous « Computer »."""
    e.lire()
    ld = e.cherche(r"Local Disk|Disque local|Lokaler Datentr")
    if not ld:
        return False
    pos = _signe_moins(e, ld)
    if pos:
        e.v.clic(*pos)
        how = "[–] cliqué"
    else:                                               # secours : sélection puis flèche gauche (replie le nœud)
        e.clic_texte(ld, dx=10)
        time.sleep(0.4)
        e.v.touche("left")
        how = "sélection + flèche gauche"
    time.sleep(1.2)
    e.lire()
    log(f"VM WinOLS : « Local Disk (C:) » replié ({how})")
    return True


def _meme_nom(texte, nom):
    """Nom de dossier lu à l'écran, malgré les fautes de lecture (« MÈRGab_cartos » = « MapGab_cartos »)."""
    import difflib
    t = re.sub(r"^\W+", "", texte.strip()).split()[0] if texte.strip() else ""
    if re.match(re.escape(nom) + r"\b", t, re.I):
        return True
    return len(t) >= 5 and difflib.SequenceMatcher(None, t.lower(), nom.lower()).ratio() >= 0.75


def _choisir_par_clics(e, dossiers, log):
    """Page « Select file(s) » : comme à la main — arbre « Shared Folders (\\\\vmware-host) (Z:) », puis double-clic
    sur chaque dossier dans la liste de droite, puis clic sur carto.bin. Aucune frappe au clavier."""
    sf = e.cherche(r"Shared Folders")
    if not sf:
        _replier_disque_c(e, log)                       # comme à la main : [–] de « Local Disk (C:) »
        sf = e.cherche(r"Shared Folders")
    arbre = e.cherche(r"^\W*(Desktop|Computer|Users|Libraries)\W*$")
    for _ in range(6):                                  # « Shared Folders » plus bas dans l'arbre : on fait défiler
        if sf or not arbre:
            break
        if hasattr(e.v, "molette"):
            e.v.molette(int(arbre["x"]) + 40, int(arbre["y"]) + 120, crans=-5)
        else:
            e.v.bouger(int(arbre["x"]) + 40, int(arbre["y"]) + 120, 16)
        time.sleep(0.8)
        e.lire()
        sf = e.cherche(r"Shared Folders")
    if not sf:
        log("VM WinOLS : « Shared Folders » introuvable dans l'arbre de l'assistant")
        return False
    e.clic_texte(sf, dx=25)
    time.sleep(2)
    for i, nom in enumerate(dossiers):
        e.lire()
        droite = [l for l in e.lignes if l["x"] > sf["x"] + 150]     # liste de droite (pas l'arbre)
        cands = [l for l in droite if _meme_nom(l["t"], nom)]
        if not cands and any(_meme_nom(l["t"], d) for d in dossiers[i + 1:] for l in droite):
            continue                                    # déjà dans ce dossier : le suivant est affiché
        if not cands:
            log(f"VM WinOLS : dossier « {nom} » introuvable dans la fenêtre d'import")
            return False
        e.clic_texte(min(cands, key=lambda l: l["y"]), dx=15, double=True)
        time.sleep(2)
    e.lire()
    f = [l for l in e.lignes if re.match(r"^\W*carto(\.bin)?\b", l["t"].strip(), re.I) and l["x"] > sf["x"] + 150]
    if not f:
        log("VM WinOLS : carto.bin introuvable dans le dossier partagé")
        return False
    e.clic_texte(f[0], dx=15)
    time.sleep(0.8)
    log("VM WinOLS : carto sélectionnée dans Shared Folders\\" + "\\".join(dossiers))
    return True


def _importer_projet(e, fichier_invite, log, ind=None, dossiers_vm=None):
    """Nouveau projet (Ctrl+N) puis assistant d'import (Ctrl+I) avec le fichier de MapGab : le projet est ouvert et
    l'assistant passe par la page « Project properties », remplie par MapGab. Renvoie True si l'import est fait."""
    log("VM WinOLS : nouveau projet + assistant d'import")
    for _ in range(4):                                  # messages au démarrage de WinOLS (« Not all projects… ») : OK
        e.lire()
        b = e.cherche(r"^\W*OK\W*$", dernier=True) if e.cherche(r"MSG\d{3,5}|Not all projects|not registered") else None
        if not b:
            break
        e.clic_texte(b, dx=5)
        time.sleep(1.5)
    for essai in range(2):
        _fermer_aide(e)
        e.v.touche("ctrl+n")
        time.sleep(2)
        e.lire()
        b = e.cherche(MSG_NON)                         # « enregistrer le projet en cours ? » → Non
        if b:
            e.clic_texte(b, dx=5)
            time.sleep(1)
        e.lire()
        src = e.cherche(r"choose a data source|Datenquelle|source de donn")
        fic = src and next((l for l in e.lignes if re.match(r"^\W*(File|Datei|Fichier)\W*$", l["t"])
                            and l["y"] > src["y"]), None)
        if fic:
            # WinOLS neuf : page « Please choose a data source » du nouveau projet → « File »
            e.clic_texte(fic, dx=10)
        else:
            e.v.touche("ctrl+i")
        if e.attendre(ASSISTANT + r"|File ?name|Dateiname|Nom du fichier|Tuning files", 20):
            break
        e.v.touche("esc")
    else:
        return False
    # « Auto-confirm » coché : l'assistant saute ses pages (dont « Properties », la fiche) → on le décoche
    ac = e.cherche(r"Auto.?confirm|Auto.?best[äa]tig|Confirmation auto")
    if ac and e.img is not None:
        x, y0 = int(ac["x"]) - 17, int(ac["y"])
        coche = lambda: sum(1 for px in e.img.convert("RGB").crop((x - 6, y0 - 6, x + 6, y0 + 6)).getdata()
                            if sum(px) < 200) >= 6     # coche noire dans la case
        for _ in range(3):
            if not coche():
                break
            e.v.clic(x, y0)
            time.sleep(0.8)
            e.lire()
            ac2 = e.cherche(r"Auto.?confirm|Auto.?best[äa]tig|Confirmation auto")
            if ac2:
                x, y0 = int(ac2["x"]) - 17, int(ac2["y"])
        if coche():
            log("VM WinOLS : « Auto-confirm » toujours coché (vérifié sur l'image)")
        else:
            log("VM WinOLS : « Auto-confirm » décoché (vérifié sur l'image)")
    # page « Select file(s) » : d'abord comme à la main, par clics (aucune frappe)
    par_clics = bool(dossiers_vm) and _choisir_par_clics(e, dossiers_vm, log)
    typ = e.cherche(r"Tuning files|Files of type|All files|Tous les fichiers|Alle Dateien")
    lab = e.cherche(r"File ?name|Dateiname|Nom du fichier|Filename")
    if par_clics:
        pass                                           # fichier choisi : on passe aux pages suivantes
    elif typ:
        y = _champ_au_dessus(e, typ)
        e.v.clic(int(typ["x"]) + 150, y)
    elif lab:
        y = int(lab["y"])
        e.v.clic(int(min(lab["x"] + 9 * len(lab["t"].strip()) + 120, e.v.w - 60)), y)
    else:
        log("VM WinOLS : champ du fichier introuvable dans l'assistant d'import")
        e.v.touche("esc")
        return False
    time.sleep(0.3)
    if not par_clics and not _saisir(e, fichier_invite, y, r"import.?winols\W{0,2}carto|cartos\W{0,2}carto|carto\.bin"):
        log("VM WinOLS : chemin du fichier non accepté dans l'assistant d'import")
        e.v.touche("esc")
        return False
    if not par_clics and not typ and not e.cherche(ASSISTANT):
        e.v.touche("enter")                            # boîte « Ouvrir » de Windows : Entrée ouvre le fichier
        time.sleep(2)
    fiche = False
    for _ in range(25):
        time.sleep(2)
        e.lire()
        if not e.cherche(ASSISTANT) and not e.cherche(SUIVANT) and not e.cherche(FIN_IMPORT):
            if e.cherche(MSG_OK):
                e.clic_texte(e.cherche(MSG_OK), dx=5)
                continue
            break                                      # assistant refermé : import terminé
        if ind and not fiche and e.cherche(r"Producer|Hersteller|Constructeur") and e.cherche(r"Software|Logiciel"):
            fiche = _remplir_fiche(e, ind, log) or True
            e.lire()
        b = e.cherche(SUIVANT) or e.cherche(FIN_IMPORT)
        if b:
            e.clic_texte(b, dx=8)
        elif e.cherche(MSG_OK):
            e.clic_texte(e.cherche(MSG_OK), dx=5)
        elif e.cherche(ASSISTANT):
            e.v.touche("enter")                        # « Next » caché sous la barre des tâches : Entrée
    # recherche des cartes potentielles en arrière-plan : on attend la ligne « Potential maps (N) »
    fin = time.time() + 240
    while time.time() < fin:
        time.sleep(4)
        e.lire()
        b = e.cherche(MSG_OK)
        if b:
            e.clic_texte(b, dx=5)
            continue
        if any(ENTETE.search(l["t"]) for l in e.lignes):
            break
    log("VM WinOLS : projet ouvert")
    if ind and not fiche:                              # fiche du projet : « Project properties » (Maj+P)
        e.v.touche("shift+p")
        if e.attendre(r"Project properties|Projekteigenschaften|Propri[ée]t[ée]s du projet", 15) and \
                e.attendre(r"^\W*(Series|Software|Displacement)\W*:?\W*$", 10):
            _remplir_fiche(e, ind, log)
            e.lire()
            ok = e.cherche(r"^\W*OK\W*$", dernier=True)
            e.clic_texte(ok, dx=5) if ok else e.v.touche("enter")
            time.sleep(2)
            e.lire()
            if e.cherche(r"Project properties|Projekteigenschaften|Propri[ée]t[ée]s du projet"):
                # OK grisé (WinOLS non enregistré) : la fiche reste ouverte et cachait la liste des cartes
                an = e.cherche(r"^\W*(Cancel|Annuler|Abbrechen)\W*$", dernier=True)
                e.clic_texte(an, dx=8) if an else e.v.touche("esc")
                time.sleep(1.5)
                log("VM WinOLS : fiche remplie mais non validable (WinOLS non enregistré) : refermée pour lire la liste")
            for _ in range(3):
                e.lire()
                b = e.cherche(MSG_OK)
                if not b:
                    break
                e.clic_texte(b, dx=5)
                time.sleep(1)
        else:
            log("VM WinOLS : fenêtre « Project properties » non ouverte (Maj+P)")
    return True


def _importer(e, dossier_invite, log, ind=None):
    """Project > Import directory : le dossier partagé ne contient que la carto à importer."""
    log("VM WinOLS : import du fichier (Project > Import directory)")
    for essai in range(3):
        e.lire()
        _fermer_aide(e)
        if e.cherche(r"Import directory|Source folder"):
            break
        if not _menu(e, r"Proje[ck]t|Projet", [r"Import\s*dir|Import\s*folder|R[ée]pertoire|Verzeichnis"]):
            e.v.touche("esc")
        time.sleep(2.5)
        e.lire()
        if e.cherche(r"Import directory|Source folder"):
            break
        e.v.touche("esc")
    else:
        e.debug("vmwinols_import")
        raise EtapeVm("la fenêtre « Import directory » de WinOLS ne s'ouvre pas")
    lab = e.cherche(r"Source folder|Dossier source|Quellordner")
    y = lab["y"] + 33 if lab else 95                     # le champ est juste sous l'étiquette
    haut = lab["y"] if lab else 60
    y = int(haut + 31) if lab else y
    deja = _champ_dossier_ok(e, y)
    if deja:
        log("VM WinOLS : dossier d'import déjà renseigné (retenu par WinOLS)")
    if not deja:
        if _parcourir_dossier(e, y, log):
            log("VM WinOLS : dossier d'import choisi avec la souris (MapGab › import_winols)")
        else:                                          # rien n'est tapé au hasard : le champ resterait faux
            raise EtapeVm("dossier d'import non choisi dans WinOLS (fenêtre de choix du dossier)")
    ok = e.cherche(r"^\W*OK\W*$", dernier=True)
    if ok:
        e.clic_texte(ok, dx=8)
    else:
        e.v.touche("enter")
    # import : messages, assistant éventuel, puis fin
    for _ in range(30):
        time.sleep(2.5)
        e.lire()
        if e.cherche(r"Import directory|Source folder"):
            continue                                   # encore ouvert (import en cours)
        if ind and (e.cherche(SUIVANT) or e.cherche(FIN_IMPORT)):
            if not _remplir_fiche(e, ind, log):            # page « Project properties » : fiche complète
                _remplir_vehicule(e, ind, log)             # autres pages : véhicule renseigné
            e.lire()
            b = e.cherche(SUIVANT) or e.cherche(FIN_IMPORT)   # on parcourt les pages (pas « terminer » tout de suite)
        else:
            b = e.cherche(FIN_IMPORT) or e.cherche(SUIVANT)
        if b:
            e.clic_texte(b, dx=8)
            continue
        if e.cherche(MSG_OK):
            e.clic_texte(e.cherche(MSG_OK), dx=5)
            continue
        if _winols_ouvert(e):
            break
    # « la recherche a trouvé N cartes » et autres messages
    for _ in range(5):
        time.sleep(1.5)
        e.lire()
        b = e.cherche(MSG_OK)
        if not b:
            break
        e.clic_texte(b, dx=5)


ADR_SEULE = re.compile(r"^\W*([0-9A-F]{4,8})\W*$", re.I)


_HEX_OCR = str.maketrans({"I": "1", "l": "1", "|": "1", "i": "1", "O": "0", "o": "0", "Q": "0", "&": "8", "S": "5",
                          "s": "5", "G": "6", "Z": "2", "z": "2", "g": "9", "T": "7"})


def _adresse_ocr(t):
    """Adresse de la liste mal lue par l'OCR (petite police de WinOLS) : « IC13&4 » → « 1C1384 », « ICIAF( » →
    « 1C1AF »… Seul le premier mot est corrigé, et seulement s'il devient un hexadécimal de 4 à 8 chiffres."""
    m = re.match(r"^(\W*)(\S{4,9})(.*)$", t)
    if not m:
        return t
    brut = m.group(2).translate(_HEX_OCR)
    mot = re.sub(r"[^0-9A-Fa-f]+$", "", brut)
    if mot != brut and len(mot) < 6:                 # caractère final illisible : adresse tronquée, on ne devine pas
        return t
    if re.fullmatch(r"[0-9A-Fa-f]{4,8}", mot) and not re.fullmatch(r"[0-9A-Fa-f]{4,8}", m.group(2)):
        return m.group(1) + mot.upper() + m.group(3)
    return t


def _lignes_carte(lignes):
    """Lignes « adresse nom » de la liste. Les colonnes « Address » et « Name » de WinOLS sont souvent lues comme
    deux textes séparés : l'adresse seule est recollée au nom écrit à sa droite sur la même ligne."""
    out = []
    lignes = [{**l, "t": _adresse_ocr(l["t"])} if l["x"] < 120 else l for l in lignes]
    for l in lignes:
        if ADR_SEULE.match(l["t"]):
            voisins = [x for x in lignes if x is not l and abs(x["y"] - l["y"]) < 7 and 0 < x["x"] - l["x"] < 600
                       and not ADR_SEULE.match(x["t"])]
            if voisins:
                n = min(voisins, key=lambda x: x["x"])
                out.append({**l, "t": f"{l['t'].strip()} {n['t'].strip()}"})
                continue
        out.append(l)
    return out


def _elargir_liste(e, log):
    """Élargit le panneau « Map selection » (trop étroit : noms coupés, petite police mal lue) en tirant la barre de
    séparation vers la droite, bas de l'écran (loin de la petite flèche « < » qui replierait le panneau)."""
    try:
        e.lire()
        nom = e.cherche(r"^\W*Name\W*$")
        if nom and nom["x"] > 600:
            return                                       # déjà large
        im = e.img.convert("RGB")
        y = int(im.height * 0.85)
        # barre de séparation : bande grise claire à droite du panneau (entre x 200 et 400)
        xs = [x for x in range(200, 400) if all(190 <= v <= 225 for v in im.getpixel((x, y)))
              and all(190 <= v <= 225 for v in im.getpixel((x, y - 40)))]
        runs, cur = [], []
        for x in xs:                                     # plus longue bande continue = la barre (pas l'ascenseur à damier)
            if cur and x != cur[-1] + 1:
                runs.append(cur)
                cur = []
            cur.append(x)
        if cur:
            runs.append(cur)
        runs = [r for r in runs if len(r) >= 6]
        if not runs:
            return
        r = max(runs, key=len)
        x0 = (r[0] + r[-1]) // 2
        x1 = min(950, e.v.w - 300)
        e.v.bouger(x0, y, 0)
        time.sleep(0.2)
        e.v.bouger(x0, y, 1)
        time.sleep(0.2)
        for k in range(1, 11):
            e.v.bouger(x0 + (x1 - x0) * k // 10, y, 1)
            time.sleep(0.05)
        e.v.bouger(x1, y, 0)
        time.sleep(1)
        e.lire()
        nom = e.cherche(r"^\W*Name\W*$")
        log("VM WinOLS : panneau de la liste élargi" + ("" if nom and nom["x"] > 300 else " (non vérifié)"))
    except Exception:  # noqa
        pass


def _lire_liste(e, log, max_pages=120):
    """Liste des cartes du projet (panneau de gauche) : adresse + nom, page par page."""
    _elargir_liste(e, log)
    e.lire()
    ent = [(l, ENTETE.search(l["t"])) for l in e.lignes if ENTETE.search(l["t"])]
    attendu = _nombre(ent[-1][1].group(2)) if ent else 0
    LISTE_VIDE["vide"] = False
    if ent and attendu == 0 and not any(LIGNE.match(l["t"]) for l in e.lignes):
        LISTE_VIDE["vide"] = True                       # WinOLS n'a trouvé aucune carte : rien à lire
        log("VM WinOLS : WinOLS ne propose aucune carte potentielle pour ce fichier (« Potential maps (0) »)")
        return [], 0
    cible = ent[-1][0] if ent else next((l for l in e.lignes if LIGNE.match(l["t"])), None)
    if not cible:
        e.debug("vmwinols_liste")
        raise EtapeVm("liste des cartes introuvable à l'écran de la VM")
    e.clic_texte(cible, dx=15)
    if ent:
        e.v.touche("right")
        time.sleep(0.6)
        e.v.touche("down")
    e.v.bouger(e.v.w - 200, e.v.h - 250)               # souris hors de la liste : pas d'infobulle sur les lignes
    time.sleep(0.5)
    log(f"VM WinOLS : lecture de la liste des cartes{f' ({attendu} annoncées)' if attendu else ''}…")
    trouvees, vides, y0 = {}, 0, cible["y"]
    for page in range(max_pages):
        time.sleep(0.5)
        nouv = 0
        lignes = e.lire()
        if page == 0:
            e.debug("vmwinols_liste_debut")             # trace de la liste telle que lue (diagnostic)
        for l in _lignes_carte(lignes):
            if page == 0 and l["y"] <= y0:
                continue
            m = LIGNE.match(l["t"])
            if not m:
                continue
            try:
                a = int(m.group(1), 16)
            except ValueError:
                continue
            nom = m.group(2).strip().strip('"“”«»')
            if a in trouvees or len(nom) < 2:
                continue
            trouvees[a] = {"adresse": a, "type": nom, "nom": nom}
            nouv += 1
        if attendu and len(trouvees) >= attendu:
            break
        vides = vides + 1 if nouv == 0 else 0
        if vides >= 3:
            break
        e.v.touche("pgdn")
    log(f"VM WinOLS : {len(trouvees)} cartes lues")
    return sorted(trouvees.values(), key=lambda d: d["adresse"]), attendu


def _fermer_winols(e, log):
    """Ferme WinOLS sans rien enregistrer."""
    for _ in range(6):
        e.v.touche("alt+f4")
        time.sleep(2)
        e.lire()
        b = e.cherche(MSG_NON)
        if b:
            e.clic_texte(b, dx=5)
            time.sleep(2)
            e.lire()
        if not _winols_ouvert(e):
            log("VM WinOLS : WinOLS refermé (rien n'est enregistré)")
            return


def piloter(chemin, log=print, ind=None):
    """Ouvre le fichier dans WinOLS 4.51 (VM), relève la liste des cartes (adresse + nom) et referme tout.
    Renvoie (liste, attendu)."""
    from . import echange
    echange.deposer(chemin)                     # dossier d'échange unique : carto.bin = la carto glissée
    dc, chemin_vm = dossier_cartos()
    machine = vm() or {}
    vb = machine.get("type") == "virtualbox"
    if vb:                                      # VM VirtualBox : démarrée et pilotée par VirtualBox lui-même
        from . import vbox
        if not vbox.demarrer(machine, log):
            raise EtapeVm("la VM WinOLS (VirtualBox) ne démarre pas")
        v = vbox.EcranVbox(machine)
        if not vbox.guest_additions(machine, attente=150) and not vbox.installer_additions(machine, v, log):
            log("VM WinOLS : Guest Additions absentes dans la VM VirtualBox : souris et dossier partagé peuvent manquer")
        invite = vbox.PARTAGE_INVITE
        log(f"VM WinOLS : VM VirtualBox pilotée en arrière-plan (écran {v.w}×{v.h})")
    else:
        if not demarrer(log):
            raise EtapeVm("la VM WinOLS ne démarre pas")
        if not partage(log):
            raise EtapeVm("dossier partagé de la VM non réglé : relevé annulé pour ne pas ouvrir un autre fichier")
        v = connecter_vnc(log)
        invite = PARTAGE_INVITE
    e = Ecran(v)
    e.verifier = getattr(log, "verifier", None)
    sur = getattr(log, "sur", log)
    try:
        e.lire()
        _fermer_messages(e)
        if not _winols_ouvert(e):
            _lancer_winols(e, log)
        _nettoyer_demarrage(e, log)
        if not vb:
            fic = r"\\vmware-host\Shared Folders" + "\\" + "\\".join(chemin_vm) + r"\carto.bin"
        else:
            fic = invite + r"\carto.bin"
        from . import guide_vm
        ok = None
        if not vb:
            # recette apprise en mode guidé (comme à la main) : Project › New › File › Shared Folders › … › Finish,
            # avec les dossiers du chemin de CE PC (log_app_beta › MapGab_cartos, ou MapGab)
            log("VM WinOLS : import selon la recette apprise en mode guidé")
            ok = guide_vm.rejouer(e, "import_winols", log, depuis=3, dossiers=chemin_vm)
        if ok is False:
            e.lire()
            _fermer_messages(e)                        # assistant resté à mi-chemin : annulé avant la méthode de secours
        if not ok and not _importer_projet(e, fic, log, ind, chemin_vm):
            _importer(e, fic.rsplit("\\", 1)[0], log, ind)          # ancienne méthode, en secours
        _fermer_bandeau(e, log)
        liste, attendu = _lire_liste(e, log)
        if not liste:
            e.debug("vmwinols_vide")
        return liste, attendu
    except Exception:
        e.debug("vmwinols")
        raise
    finally:
        log = sur                               # fermeture jusqu'au bout, même après un arrêt demandé
        e.verifier = None
        try:
            _fermer_winols(e, log)
        except BaseException:  # noqa
            pass
        v.fermer()
        if vb:
            vbox.veille(machine, log)
        elif non_persistant():
            arreter_propre(log)                 # disque non persistant : tout ce que WinOLS a fait est effacé
        else:
            veille(log)
        pass


def preparer_vnc():
    """Dépose l'installateur TightVNC Server et son script dans le dossier partagé (une seule fois)."""
    src = RACINE / "mapgab" / "outils" / MSI_VNC
    if (vm() or {}).get("type") != "virtualbox":
        return                                  # VMware a son propre VNC : rien à déposer dans le dossier d'échange
    from . import echange
    ECH = echange.dossier()
    try:
        if src.exists() and not (ECH / MSI_VNC).exists():
            import shutil
            shutil.copy2(src, ECH / MSI_VNC)
        mdp = reglages().get("vnc_mdp", VNC_MDP)
        bat = ("@echo off\r\necho Installation de TightVNC Server pour MapGab...\r\n"
               f'copy /y "%~dp0{MSI_VNC}" "%TEMP%\\{MSI_VNC}" >nul\r\n'
               f'msiexec /i "%TEMP%\\{MSI_VNC}" /qb /norestart ADDLOCAL=Server SERVER_REGISTER_AS_SERVICE=1 '
               "SERVER_ADD_FIREWALL_EXCEPTION=1 SERVER_ALLOW_SAS=1 SET_USEVNCAUTHENTICATION=1 "
               f"VALUE_OF_USEVNCAUTHENTICATION=1 SET_PASSWORD=1 VALUE_OF_PASSWORD={mdp} "
               "SET_USECONTROLAUTHENTICATION=1 VALUE_OF_USECONTROLAUTHENTICATION=1 SET_CONTROLPASSWORD=1 "
               f"VALUE_OF_CONTROLPASSWORD={mdp}\r\n"
               "netsh advfirewall firewall add rule name=\"MapGab VNC\" dir=in action=allow protocol=TCP localport=5900 >nul\r\n"
               "echo Termine. Tu peux fermer cette fenetre.\r\npause\r\n")
        (ECH / "installer_vnc.bat").write_bytes(bat.encode("ascii"))
    except Exception:  # noqa
        pass



# ---------------------------------------------------------------- sauvegarde de la VM (avant de rendre son disque persistant)
SAUVEGARDE_NOM = "Sauvegarde VM WinOLS"
SAUVEGARDE_EN_COURS = threading.Event()


def _disques():
    try:
        from .catalogue import lecteurs
        return [Path(l) for l in lecteurs()]
    except Exception:  # noqa
        return []


def sauvegarde_faite():
    s = reglages().get("sauvegarde")
    if s and (Path(s) / "SAUVEGARDE_COMPLETE.txt").exists():
        return True
    return any(any((d / SAUVEGARDE_NOM).glob("*/SAUVEGARDE_COMPLETE.txt")) for d in _disques())


def besoin_sauvegarde():
    """Une sauvegarde n'est utile qu'avant que MapGab rende persistant un disque « non persistant » (c'est la seule
    modification qu'il fait au disque de la VM). Sinon, rien n'est copié."""
    x = vmx()
    if not x or sauvegarde_faite():
        return False
    try:
        return bool(re.search(r'\.mode\s*=\s*"independent-nonpersistent"', Path(x).read_text(encoding="utf-8", errors="ignore")))
    except OSError:
        return False


def _destination(src, total):
    """Disque de la sauvegarde : un autre disque que celui de la VM s'il a la place, sinon le même."""
    import shutil
    ici = Path(src.anchor)
    autres = [d for d in _disques() if d.resolve() != ici.resolve()] + [ici]
    for d in autres:
        try:
            if shutil.disk_usage(d).free >= total * 1.05:
                return d
        except OSError:
            continue
    return None


def sauvegarder(log=print, tache=None):
    """Copie complète du dossier de la VM WinOLS (état d'origine) sur un autre disque si possible, avant toute modification du disque.
    Le disque d'origine est en mode non persistant : il n'est jamais écrit, la copie est donc fidèle même VM allumée."""
    import shutil
    src = Path(vmx()).parent
    if not src.exists():
        raise EtapeVm("dossier de la VM WinOLS introuvable")
    fichiers = [f for f in src.iterdir() if f.is_file() and not re.search(r"\.(lck|vmem|vmss)$|REDO_|\.dmp$|scoreboard|\.log$", f.name, re.I)]
    total = sum(f.stat().st_size for f in fichiers)
    disque = _destination(src, total)
    if not disque:
        raise EtapeVm(f"pas assez de place sur les disques pour sauvegarder la VM ({total / 1e9:.1f} Go nécessaires)")
    dest = disque / SAUVEGARDE_NOM / (src.name + " - " + time.strftime("%Y-%m-%d %H%M"))
    dest.mkdir(parents=True, exist_ok=True)
    SAUVEGARDE_EN_COURS.set()
    try:
        log(f"Sauvegarde de la VM WinOLS vers {dest} ({total / 1e9:.1f} Go)…")
        fait = 0
        for f in sorted(fichiers, key=lambda f: f.stat().st_size):
            with open(f, "rb") as a, open(dest / f.name, "wb") as b:
                while True:
                    bloc = a.read(8 << 20)
                    if not bloc:
                        break
                    b.write(bloc)
                    fait += len(bloc)
                    if tache and fait % (64 << 20) < (8 << 20):
                        tache.avance(fait=fait, total=total, etape=f"{f.name} — {fait / 1e9:.1f} / {total / 1e9:.1f} Go")
            shutil.copystat(f, dest / f.name)
        # contrôle : mêmes tailles
        for f in fichiers:
            if (dest / f.name).stat().st_size != f.stat().st_size:
                raise EtapeVm(f"copie incomplète de {f.name}")
        (dest / "SAUVEGARDE_COMPLETE.txt").write_text(
            "Sauvegarde de la VM WinOLS faite par MapGab le " + time.strftime("%d/%m/%Y %H:%M") + ".\r\n"
            f"Source : {src}\r\n\r\nPour revenir à cet état : VM éteinte, recopier tous ces fichiers dans le dossier "
            "source (en remplaçant), sauf ce texte.\r\n", encoding="utf-8")
        log(f"Sauvegarde de la VM WinOLS terminée : {dest}")
        r = reglages(); r["sauvegarde"] = str(dest)
        REGLAGES.parent.mkdir(parents=True, exist_ok=True)
        REGLAGES.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        return str(dest)
    finally:
        SAUVEGARDE_EN_COURS.clear()


def restaurer_origine(log=print, tache=None, disque="E:\\"):
    """Remise à zéro de la VM WinOLS : son état actuel est d'abord copié sur le disque E: (dans
    « Sauvegarde VM WinOLS / … - avant remise a zero … »), puis le disque d'origine sauvegardé par MapGab le jour où il
    a pris la VM en main est remis à sa place. Rien n'est effacé sans copie complète vérifiée."""
    import shutil
    x = vmx()
    if not x:
        raise EtapeVm("VM WinOLS introuvable")
    src = Path(x).parent
    base = Path(disque) / SAUVEGARDE_NOM
    origines = sorted([d for d in base.glob("*") if (d / "SAUVEGARDE_COMPLETE.txt").exists()
                       and "avant remise" not in d.name], key=lambda d: d.name)
    if not origines:
        raise EtapeVm(f"copie d'origine de la VM WinOLS introuvable dans {base}")
    origine = origines[0]                                # la plus ancienne = état de départ
    SAUVEGARDE_EN_COURS.set()
    try:
        # 1) VM arrêtée (une veille est abandonnée : la VM est relancée puis coupée)
        if allumee():
            log("Remise à zéro VM WinOLS : arrêt de la VM…")
            _vmrun("stop", x, "hard", delai=180)
        if any(src.glob("*.vmss")):
            log("Remise à zéro VM WinOLS : veille abandonnée (VM relancée puis coupée)…")
            _vmrun("start", x, "nogui", delai=240)
            time.sleep(20)
            _vmrun("stop", x, "hard", delai=180)
        fin = time.time() + 120
        while time.time() < fin and allumee():
            time.sleep(3)
        if allumee():
            raise EtapeVm("la VM WinOLS ne s'arrête pas")
        time.sleep(5)
        # 2) copie de l'état actuel sur E:
        fichiers = [f for f in src.iterdir() if f.is_file() and not re.search(r"\.(lck|vmem|vmss)$|\.dmp$|scoreboard|\.log$", f.name, re.I)]
        total = sum(f.stat().st_size for f in fichiers)
        if shutil.disk_usage(disque).free < total * 1.05:
            raise EtapeVm(f"pas assez de place sur {disque} pour copier l'état actuel ({total / 1e9:.1f} Go)")
        dest = base / (src.name + " - avant remise a zero " + time.strftime("%Y-%m-%d %H%M"))
        dest.mkdir(parents=True, exist_ok=True)
        log(f"Remise à zéro VM WinOLS : copie de l'état actuel vers {dest} ({total / 1e9:.1f} Go)…")
        fait = 0
        for f in sorted(fichiers, key=lambda f: f.stat().st_size):
            with open(f, "rb") as a, open(dest / f.name, "wb") as b:
                while True:
                    bloc = a.read(8 << 20)
                    if not bloc:
                        break
                    b.write(bloc)
                    fait += len(bloc)
                    if tache and fait % (128 << 20) < (8 << 20):
                        tache.avance(fait=fait, total=total * 2, etape=f"Copie de l'état actuel : {fait / 1e9:.1f} / {total / 1e9:.1f} Go")
            shutil.copystat(f, dest / f.name)
        for f in fichiers:
            if (dest / f.name).stat().st_size != f.stat().st_size:
                raise EtapeVm(f"copie de l'état actuel incomplète ({f.name}) : rien n'a été remplacé")
        (dest / "SAUVEGARDE_COMPLETE.txt").write_text(
            "État de la VM WinOLS juste avant sa remise à zéro par MapGab le " + time.strftime("%d/%m/%Y %H:%M") +
            ".\r\nSource : " + str(src) + "\r\n", encoding="utf-8")
        # 3) état d'origine remis en place
        orig = [f for f in origine.iterdir() if f.is_file() and f.name != "SAUVEGARDE_COMPLETE.txt"]
        tot2 = sum(f.stat().st_size for f in orig)
        log(f"Remise à zéro VM WinOLS : remise de l'état d'origine ({origine.name}, {tot2 / 1e9:.1f} Go)…")
        for f in src.iterdir():                          # restes de l'état actuel (veille, mémoire) : retirés
            if f.is_file() and re.search(r"\.(vmss|vmem)$", f.name, re.I):
                try:
                    f.unlink()
                except OSError:
                    pass
        fait2 = 0
        for f in sorted(orig, key=lambda f: f.stat().st_size):
            with open(f, "rb") as a, open(src / f.name, "wb") as b:
                while True:
                    bloc = a.read(8 << 20)
                    if not bloc:
                        break
                    b.write(bloc)
                    fait2 += len(bloc)
                    if tache and fait2 % (128 << 20) < (8 << 20):
                        tache.avance(fait=total + fait2, total=total + tot2, etape=f"Remise de l'origine : {fait2 / 1e9:.1f} / {tot2 / 1e9:.1f} Go")
            shutil.copystat(f, src / f.name)
        for f in orig:
            if (src / f.name).stat().st_size != f.stat().st_size:
                raise EtapeVm(f"remise de {f.name} incomplète : l'état d'avant est dans {dest}")
        r = reglages()
        r["sauvegarde"] = str(origine)
        REGLAGES.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        log(f"Remise à zéro VM WinOLS terminée : VM remise dans son état d'origine. Ancien état gardé dans {dest}")
        return str(dest)
    finally:
        SAUVEGARDE_EN_COURS.clear()
