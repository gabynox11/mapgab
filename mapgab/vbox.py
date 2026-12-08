"""Pilotage des machines virtuelles VirtualBox (VM ECM Titanium ou VM WinOLS), comme celles de VMware.

* démarrage sans fenêtre (« headless »), reprise de la veille, mise en veille (« savestate ») ;
* dossier partagé « MapGab » (= echange_vm) visible dans la VM : \\\\vboxsvr\\MapGab (Guest Additions) ;
* écran : capture par VBoxManage (« screenshotpng ») ; clavier : codes de touches envoyés par VBoxManage ;
  souris : API de VirtualBox (COM), position absolue. Rien ne s'affiche et rien ne bouge sur l'écran du PC.

Les objets EcranVbox s'utilisent exactement comme le client VNC (vnc.Vnc) : capture(), clic(), touche(), taper()…
"""
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

from . import chemins

RACINE = Path(__file__).resolve().parent.parent
ECHANGE = RACINE / "echange_vm"
PARTAGE_INVITE = r"\\vboxsvr\MapGab"
SUIVI = RACINE / "bibliotheque" / "vbox_mapgab.json"     # veilles faites par MapGab, mémoire d'origine des VM
SANS_FENETRE = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def dispo():
    return bool(chemins.trouver("vboxmanage"))


def _cmd(*args, delai=60):
    vb = chemins.trouver("vboxmanage")
    if not vb:
        return -1, "VirtualBox (VBoxManage) introuvable"
    try:
        r = subprocess.run([vb, *map(str, args)], capture_output=True, text=True, timeout=delai,
                           creationflags=SANS_FENETRE, encoding="utf-8", errors="replace")
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:  # noqa
        return -1, str(e) or type(e).__name__


def _ident(vm):
    """vm : dict (id, fichier) ou texte (nom / UUID)."""
    return (vm.get("id") or vm.get("nom") or "") if isinstance(vm, dict) else str(vm)


def info(vm):
    c, out = _cmd("showvminfo", _ident(vm), "--machinereadable", delai=30)
    if c != 0 and isinstance(vm, dict) and vm.get("fichier") and Path(vm["fichier"]).exists():
        # VM copiée sur ce disque mais jamais ouverte dans VirtualBox : on l'enregistre (rien n'est modifié)
        _cmd("registervm", vm["fichier"], delai=60)
        c, out = _cmd("showvminfo", _ident(vm), "--machinereadable", delai=30)
        if c != 0:
            nom = re.search(r'<Machine [^>]*name="([^"]*)"', Path(vm["fichier"]).read_text(encoding="utf-8", errors="ignore"))
            if nom:
                vm["id"] = nom.group(1)
                c, out = _cmd("showvminfo", vm["id"], "--machinereadable", delai=30)
    if c != 0:
        return {}
    return dict(re.findall(r'^"?([\w/. -]+?)"?="?(.*?)"?\s*$', out, re.M))


def disques(i):
    """Disques virtuels de la VM (chemins complets)."""
    return [v for v in i.values() if re.search(r"\.(vmdk|vdi|vhdx?)$", v, re.I)]


def _disques_vmx(vmx):
    try:
        txt = Path(vmx).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    d = Path(vmx).parent
    return [str(Path(n) if Path(n).is_absolute() else d / n)
            for n in re.findall(r'^\w+:\d+\.fileName\s*=\s*"([^"]+\.vmdk)"', txt, re.M)]


def disque_vmware(i):
    """VM VMware qui utilise le même disque que cette VM VirtualBox (fichier .vmx), ou None. Les deux ne doivent jamais
    tourner l'une après l'autre sur une veille : le disque changerait sous la VM en veille et l'abîmerait."""
    ici = {os.path.normcase(os.path.normpath(d)) for d in disques(i)}
    if not ici:
        return None
    try:
        from . import logiciels
        vmx = [v["fichier"] for v in logiciels.charger().get("vms", []) if v.get("type") == "vmware"]
    except Exception:  # noqa
        vmx = []
    for x in vmx:
        if ici & {os.path.normcase(os.path.normpath(d)) for d in _disques_vmx(x)}:
            return x
    return None


def partage_vmware(vmx, echange, log=print, nom="MapGab"):
    """Dossier partagé « MapGab » d'une VM VMware TOUJOURS dirigé vers le dossier d'échange du MapGab qui tourne.
    (Une VM réglée par une autre copie de MapGab gardait l'ancien dossier : elle lisait un vieux carto.bin.)"""
    echange = str(echange)
    Path(echange).mkdir(parents=True, exist_ok=True)
    vmrun = chemins.trouver("vmrun")
    # 1) le fichier .vmx (VM éteinte ou en veille : pris au prochain démarrage)
    try:
        f = Path(vmx)
        txt = f.read_text(encoding="utf-8", errors="ignore")
        n = re.search(r'^(sharedFolder\d+)\.guestName\s*=\s*"' + re.escape(nom) + '"', txt, re.M | re.I)
        if n:
            cle = n.group(1)
            neuf = re.sub(r'^' + cle + r'\.hostPath\s*=.*$', lambda _: f'{cle}.hostPath = "{echange}"', txt, flags=re.M)
            if neuf != txt:
                f.write_text(neuf, encoding="utf-8")
                log(f"VM « {f.stem} » : dossier partagé MapGab redirigé vers {echange}")
    except OSError:
        pass
    if not vmrun:
        return False
    # 2) VM allumée : réglage immédiat
    def run(*a):
        try:
            r = subprocess.run([vmrun, "-T", "player", *a], capture_output=True, text=True, timeout=60,
                               creationflags=SANS_FENETRE)
            return r.returncode, (r.stdout or "") + (r.stderr or "")
        except Exception as e:  # noqa
            return -1, str(e)
    run("enableSharedFolders", vmx)
    c, out = run("setSharedFolderState", vmx, nom, echange, "writable")
    if c != 0:
        c, out = run("addSharedFolder", vmx, nom, echange)
        if c != 0 and "exist" in out.lower():
            run("removeSharedFolder", vmx, nom)
            c, out = run("addSharedFolder", vmx, nom, echange)
    return c == 0


def veille_vmware_perimee(vmx, log=print):
    """VM VMware en veille dont le disque a été modifié depuis (par une autre VM qui le partage) : sa veille n'est plus
    fiable. Elle est mise de côté (gardée en .perimee) et la VM redémarre normalement : son disque reste sain."""
    d = Path(vmx).parent
    vmss = list(d.glob("*.vmss"))
    if not vmss:
        return False
    t_veille = max(f.stat().st_mtime for f in vmss)
    stems = [Path(x).stem for x in _disques_vmx(vmx)]
    t_disque = max([f.stat().st_mtime for s in stems for f in d.glob(s + "*.vmdk")] or [0])
    if t_disque <= t_veille + 60:
        return False
    for f in vmss + list(d.glob("*.vmem")):
        try:
            f.rename(f.with_name(f.name + ".perimee"))
        except OSError:
            pass
    try:
        txt = Path(vmx).read_text(encoding="utf-8", errors="ignore")
        neuf = re.sub(r'^checkpoint\.vmState\s*=.*$', 'checkpoint.vmState = ""', txt, flags=re.M)
        if neuf != txt:
            Path(vmx).with_suffix(".vmx.avant_veille_perimee.bak").write_text(txt, encoding="utf-8")
            Path(vmx).write_text(neuf, encoding="utf-8")
    except OSError:
        pass
    log(f"VM VMware « {Path(vmx).stem} » : son disque a été modifié depuis sa mise en veille, démarrage normal "
        "(veille mise de côté en .perimee)")
    return True


def etat(vm):
    return info(vm).get("VMState", "")


def allumee(vm):
    return etat(vm) == "running"


def guest_additions(vm, attente=0):
    """Les Guest Additions tournent-elles dans la VM ? (souris, dossier partagé). Elles ne démarrent qu'avec Windows :
    `attente` laisse le temps à Windows de finir de démarrer avant de conclure."""
    fin = time.time() + attente
    while True:
        i = info(vm)
        if bool(i.get("GuestAdditionsVersion")) or i.get("GuestAdditionsRunLevel", "0") not in ("", "0"):
            return True
        if time.time() >= fin:
            return False
        time.sleep(5)


PLANTEE = ("gurumeditation", "aborted", "stuck")


def _suivi():
    try:
        import json
        return json.loads(SUIVI.read_text(encoding="utf-8"))
    except Exception:  # noqa
        return {}


def _noter(cle, uuid, valeur):
    import json
    s = _suivi()
    s.setdefault(cle, {})
    if valeur is None:
        s[cle].pop(uuid, None)
    else:
        s[cle][uuid] = valeur
    SUIVI.parent.mkdir(parents=True, exist_ok=True)
    SUIVI.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")


def _debloquer(vm, uuid, log):
    """VM bloquée en « stopping » (processus VirtualBox figé après un plantage) : on arrête ce processus-là seulement."""
    if _attendre_etat(vm, ("poweroff", "aborted", "saved", "running", "paused"), 45):
        return
    ps = ("Get-CimInstance Win32_Process -Filter \"name='VBoxHeadless.exe' or name='VirtualBoxVM.exe'\" | "
          f"Where-Object {{ $_.CommandLine -match '{uuid}' }} | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force }}")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=60, creationflags=SANS_FENETRE)
        log("VM VirtualBox : processus de la VM figé arrêté")
    except Exception:  # noqa
        pass
    _attendre_etat(vm, ("poweroff", "aborted", "saved"), 60)


def _adapter_memoire(vm, i, log):
    """PC avec peu de mémoire libre : la mémoire de la VM est ramenée à ce que le PC peut lui donner (au moins
    512 Mo, assez pour Windows XP / 7 et ECM ou WinOLS). La valeur d'origine est notée et remise par remettre_memoire().
    Seulement VM éteinte, et seulement si sa veille vient de MapGab (sinon on ne touche à rien)."""
    uuid, mem = i.get("UUID", ""), int(i.get("memory", "0") or 0)
    libre = _memoire_libre_mo()
    if not mem or libre is None or libre >= mem + 400:
        return
    if i.get("VMState") == "saved":
        if uuid not in _suivi().get("veilles", {}):
            return                      # veille faite par l'utilisateur : on ne la perd jamais
        _cmd("discardstate", _ident(vm), delai=60)
        _noter("veilles", uuid, None)
    elif i.get("VMState") not in ("poweroff", "aborted"):
        return
    nouveau = max(512, min(mem, (libre - 400) // 64 * 64))
    if nouveau >= mem:
        return
    if _cmd("modifyvm", _ident(vm), "--memory", nouveau, delai=60)[0] == 0:
        if uuid not in _suivi().get("memoire", {}):
            _noter("memoire", uuid, mem)
        log(f"VM VirtualBox : mémoire de la VM ramenée de {mem} à {nouveau} Mo (ce PC n'a que {libre} Mo libres)")


def _adapter_souris(vm, i, log):
    """Souris en position absolue (tablette USB) : sans elle, et sans Guest Additions, la VM ne place pas le pointeur
    là où MapGab clique. Réglage fait VM éteinte (ou en veille faite par MapGab), valeur d'origine notée."""
    pointeur = i.get("hidpointing", "")
    uuid = i.get("UUID", "")
    ancien = _suivi().get("souris", {}).get(uuid)
    if _ancien_windows(i):              # XP / 2000 : pas de pilote de tablette USB ; souris d'origine remise
        if ancien and pointeur == "usbtablet" and i.get("VMState") == "saved" and uuid in _suivi().get("veilles", {}):
            _cmd("discardstate", _ident(vm), delai=60)
            _noter("veilles", uuid, None)
            i = info(vm)
        if ancien and pointeur == "usbtablet" and i.get("VMState") in ("poweroff", "aborted"):
            if _cmd("modifyvm", _ident(vm), "--mouse", ancien, delai=60)[0] == 0:
                _noter("souris", uuid, None)
                log(f"VM VirtualBox : souris d'origine remise ({ancien}) — Windows XP utilise celle des Guest Additions")
                return info(vm)
        return i
    if not pointeur or pointeur == "usbtablet":
        return i
    if i.get("VMState") == "saved":
        if uuid not in _suivi().get("veilles", {}):
            return i
        _cmd("discardstate", _ident(vm), delai=60)
        _noter("veilles", uuid, None)
    elif i.get("VMState") not in ("poweroff", "aborted"):
        return i
    _cmd("modifyvm", _ident(vm), "--usbohci", "on", delai=60)
    if _cmd("modifyvm", _ident(vm), "--mouse", "usbtablet", delai=60)[0] == 0:
        _noter("souris", uuid, pointeur)
        log(f"VM VirtualBox : souris réglée en tablette USB (position exacte des clics ; avant : {pointeur})")
    return info(vm)


def _ancien_windows(i):
    return bool(re.search(r"WindowsXP|Windows2000|WindowsNT|Windows9|Windows2003", i.get("ostype", "") + i.get("OSType", ""), re.I))


ISO_ADDITIONS = "VBoxGuestAdditions.iso"


def _lecteur_dvd(i):
    """Emplacement du lecteur de CD de la VM (contrôleur, port, unité)."""
    for k, v in i.items():
        m = re.fullmatch(r"(.+)-(\d+)-(\d+)", k)
        if m and (v == "emptydrive" or v.lower().endswith(".iso")):
            return m.group(1), m.group(2), m.group(3)
    return None


def installer_additions(vm, ecran, log=print, delai=600):
    """Installe les Guest Additions dans la VM, au clavier seulement (sans souris) : CD des Additions inséré, installation
    silencieuse, avertissements de pilote acceptés, redémarrage. Sans elles : ni souris exacte ni dossier partagé.
    Renvoie True si elles tournent ensuite."""
    from . import ocr
    vb = chemins.trouver("vboxmanage")
    iso = Path(vb).parent / ISO_ADDITIONS if vb else None
    i = info(vm)
    lecteur = _lecteur_dvd(i)
    if not iso or not iso.exists() or not lecteur:
        log("VM VirtualBox : installation des Guest Additions impossible (CD des Additions ou lecteur de CD absent)")
        return False
    ctl, port, dev = lecteur
    c, out = _cmd("storageattach", _ident(vm), "--storagectl", ctl, "--port", port, "--device", dev,
                  "--type", "dvddrive", "--medium", str(iso), "--forceunmount", delai=60)
    if c != 0:
        log(f"VM VirtualBox : CD des Guest Additions non inséré ({out.strip()[:120]})")
        return False
    log("VM VirtualBox : installation des Guest Additions dans la VM (une seule fois, quelques minutes)…")
    time.sleep(8)
    ecran.touche("esc")
    ecran.touche("win+r")
    time.sleep(2)
    ecran.taper(r'cmd /c for %d in (D E F G H) do if exist %d:\VBoxWindowsAdditions.exe start "" %d:\VBoxWindowsAdditions.exe /S')
    ecran.touche("enter")
    fin, calme = time.time() + delai, 0
    while time.time() < fin:
        time.sleep(6)
        try:
            lignes = ocr.lire_image(ecran.capture())
        except Exception:  # noqa
            continue
        texte = " | ".join(l["t"] for l in lignes)
        if re.search(r"Continue Anyway|Continuer", texte, re.I):           # XP : pilote non signé
            ecran.touche("alt+c"); calme = 0
        elif re.search(r"Would you like to install this device software|Install this driver", texte, re.I):
            ecran.touche("alt+i"); calme = 0                                 # Windows 7 : « Installer »
        elif re.search(r"Found New Hardware|Nouveau mat", texte, re.I):
            ecran.touche("alt+n"); calme = 0
        elif re.search(r"Oracle VM VirtualBox Guest Additions|Installing|Installation", texte, re.I):
            calme = 0
        else:
            calme += 1
        if calme >= 5:                                                       # plus rien à l'écran depuis 30 s : fini
            break
    _cmd("storageattach", _ident(vm), "--storagectl", ctl, "--port", port, "--device", dev,
         "--type", "dvddrive", "--medium", "emptydrive", "--forceunmount", delai=60)
    log("VM VirtualBox : redémarrage de Windows dans la VM pour finir l'installation")
    ecran.touche("win+r")
    time.sleep(2)
    ecran.taper("shutdown -r -t 0" if not _ancien_windows(i) else "shutdown -r -f -t 0")
    ecran.touche("enter")
    time.sleep(40)
    ok = guest_additions(vm, attente=300)
    log("VM VirtualBox : Guest Additions " + ("installées et actives" if ok else "pas encore actives"))
    return ok


def remettre_reglages(vm, log=print):
    """Remet la VM comme MapGab l'a trouvée (mémoire, souris), quand MapGab ne s'en sert plus. Une veille faite par
    MapGab est abandonnée pour cela (rien d'utile dedans) ; une veille faite par l'utilisateur, jamais."""
    i = info(vm)
    uuid = i.get("UUID", "")
    s = _suivi()
    if not (uuid in s.get("memoire", {}) or uuid in s.get("souris", {})):
        return
    if i.get("VMState") == "saved" and uuid in s.get("veilles", {}):
        _cmd("discardstate", _ident(vm), delai=60)
        _noter("veilles", uuid, None)
        i = info(vm)
    if i.get("VMState") not in ("poweroff", "aborted"):
        return
    remettre_memoire(vm, log)
    m = s.get("souris", {}).get(uuid)
    if m and _cmd("modifyvm", _ident(vm), "--mouse", m, delai=60)[0] == 0:
        _noter("souris", uuid, None)
        log(f"VM VirtualBox « {i.get('name', '')} » : réglages d'origine remis (souris {m})")


def remettre_memoire(vm, log=print):
    """Remet la mémoire d'origine de la VM (VM éteinte)."""
    i = info(vm)
    m = _suivi().get("memoire", {}).get(i.get("UUID", ""))
    if m and i.get("VMState") in ("poweroff", "aborted"):
        if _cmd("modifyvm", _ident(vm), "--memory", m, delai=60)[0] == 0:
            _noter("memoire", i["UUID"], None)
            log(f"VM VirtualBox : mémoire d'origine remise ({m} Mo)")


def _attendre_etat(vm, etats, delai):
    fin = time.time() + delai
    while time.time() < fin:
        if etat(vm) in etats:
            return True
        time.sleep(2)
    return False


def _vmware_actives():
    """VM VMware encore allumées : VMware et VirtualBox ne doivent pas tourner en même temps (processeur partagé)."""
    vmrun = chemins.trouver("vmrun")
    if not vmrun:
        return 0
    try:
        r = subprocess.run([vmrun, "list"], capture_output=True, text=True, timeout=30, creationflags=SANS_FENETRE)
        m = re.search(r"Total running VMs:\s*(\d+)", r.stdout or "")
        return int(m.group(1)) if m else 0
    except Exception:  # noqa
        return 0


def _memoire_libre_mo():
    try:
        from .signaler import memoire_libre_go
        g = memoire_libre_go()
        return None if g is None else int(g * 1024)
    except Exception:  # noqa
        return None


def _liberer_memoire(besoin_mo, log):
    """Pas assez de mémoire pour la VM : le modèle de l'assistant IA est déchargé (il se recharge tout seul à la
    question suivante)."""
    libre = _memoire_libre_mo()
    if libre is None or libre >= besoin_mo:
        return True
    try:
        import requests
        from . import ia
        for m in {ia.MODELE, getattr(ia, "modele_telephone", lambda: ia.MODELE)()}:
            requests.post(f"{ia.LOCAL}/api/generate", json={"model": m, "keep_alive": 0}, timeout=20)
        time.sleep(3)
        log(f"VM VirtualBox : mémoire libérée pour la VM (assistant IA mis en pause, {libre} Mo libres avant)")
    except Exception:  # noqa
        pass
    libre = _memoire_libre_mo()
    return libre is None or libre >= besoin_mo


def _tuer(filtre):
    ps = (f"Get-CimInstance Win32_Process -Filter \"{filtre}\" | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force }}")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=60, creationflags=SANS_FENETRE)
    except Exception:  # noqa
        pass


def service_ok(log=print):
    """Le service de VirtualBox répond-il ? Figé (souvent après une VM plantée faute de mémoire) : il est arrêté puis
    relancé tout seul par la commande suivante. Toutes ses VM étaient de toute façon bloquées."""
    c, out = _cmd("list", "runningvms", delai=25)
    if c == 0:
        return True
    if "timed out" not in out and "TimeoutExpired" not in out and "délai" not in out:
        return False
    log("VirtualBox ne répond plus : redémarrage de son service")
    _tuer("name='VBoxHeadless.exe' or name='VirtualBoxVM.exe' or name='VirtualBox.exe'")
    _tuer("name='VBoxSVC.exe'")
    time.sleep(5)
    return _cmd("list", "runningvms", delai=60)[0] == 0


def demarrer(vm, log=print, delai=180):
    """Démarre ou reprend la VM sans fenêtre. True si elle tourne."""
    if not service_ok(log):
        raise RuntimeError("le service de VirtualBox ne répond pas")
    i = info(vm)
    if not i:
        raise RuntimeError("VM VirtualBox introuvable : " + _ident(vm))
    autre = disque_vmware(i)
    if autre:
        raise RuntimeError(f"cette VM VirtualBox utilise le même disque que la VM VMware « {Path(autre).stem} » : "
                           "MapGab utilise la VM VMware pour ne pas abîmer ce disque")
    nom = _ident(vm)
    if i.get("VMState") == "running" and not guest_additions(vm) and (
            (i.get("hidpointing", "usbtablet") != "usbtablet" and not _ancien_windows(i))
            or (_ancien_windows(i) and i.get("hidpointing") == "usbtablet" and _suivi().get("souris", {}).get(i.get("UUID")))):
        log("VM VirtualBox : souris de la VM à régler — mise en veille puis redémarrage")
        veille(vm, log)                              # veille notée : la souris peut ensuite être réglée
        i = info(vm)
    if i.get("VMState") == "running":
        partager(vm, log)
        return True
    if i.get("VMState") in ("stopping", "starting", "saving", "restoring"):
        _debloquer(vm, i.get("UUID", ""), log)
        i = info(vm)
    if i.get("VMState") in PLANTEE:                  # plantée la dernière fois : arrêt net puis démarrage propre
        log(f"VM {i.get('name', nom)} (VirtualBox) : arrêtée en erreur la dernière fois, redémarrage propre")
        _cmd("controlvm", nom, "poweroff", delai=60)
        _attendre_etat(vm, ("poweroff", "aborted", "saved"), 60)
        i = info(vm)
    if i.get("VMState") == "paused":
        _cmd("controlvm", nom, "resume")
    else:
        fin = time.time() + 120                      # une VM VMware se met en veille : on attend qu'elle ait fini
        while _vmware_actives() and time.time() < fin:
            time.sleep(4)
        i = _adapter_souris(vm, i, log)
        besoin = int(i.get("memory", "512") or 512) + 400
        if not _liberer_memoire(besoin, log):
            _adapter_memoire(vm, i, log)
            i = info(vm)
            besoin = int(i.get("memory", "512") or 512) + 400
        if not _liberer_memoire(besoin, log):
            log(f"VM VirtualBox : mémoire du PC juste ({_memoire_libre_mo()} Mo libres, {besoin} Mo conseillés) — "
                "ferme des programmes si la VM s'arrête")
        log(f"VM {i.get('name', nom)} (VirtualBox) : démarrage sans fenêtre…")
        c, out = _cmd("startvm", nom, "--type", "headless", delai=180)
        if c != 0 and i.get("VMState") == "saved":   # veille illisible : on repart d'un démarrage normal
            log("VM VirtualBox : reprise de la veille impossible, démarrage normal")
            _cmd("discardstate", nom, delai=60)
            c, out = _cmd("startvm", nom, "--type", "headless", delai=180)
        if c != 0 and "timed out" in out and service_ok(log):      # service figé pendant le démarrage
            c, out = _cmd("startvm", nom, "--type", "headless", delai=180)
        if c != 0:
            raise RuntimeError("démarrage refusé par VirtualBox : " + out.strip()[:160])
    fin = time.time() + delai
    while time.time() < fin and etat(vm) != "running":
        time.sleep(3)
    if etat(vm) != "running":
        return False
    for mode in (("clipboard", "mode", "bidirectional"), ("clipboard", "bidirectional")):   # VirtualBox 7 / 6
        if _cmd("controlvm", nom, *mode, delai=20)[0] == 0:
            break
    partager(vm, log)
    return True


def partager(vm, log=print):
    """Dossier partagé « MapGab » = dossier d'échange unique de MapGab, le temps de la session (rien n'est gardé
    dans la VM). Un ancien partage vers un autre dossier est remplacé."""
    from . import echange
    ech = echange.dossier()
    nom = _ident(vm)
    _cmd("sharedfolder", "remove", nom, "--name", "MapGab", "--transient", delai=30)
    c, out = _cmd("sharedfolder", "add", nom, "--name", "MapGab", "--hostpath", str(ech), "--transient",
                  "--automount", delai=60)
    if c != 0 and not re.search(r"exist|already", out, re.I):
        c, out = _cmd("sharedfolder", "add", nom, "--name", "MapGab", "--hostpath", str(ech), "--transient",
                      delai=60)
    ok = c == 0 or re.search(r"exist|already", out, re.I)
    log(f"VM VirtualBox : dossier partagé MapGab {'prêt (' + PARTAGE_INVITE + ')' if ok else '(' + out.strip()[:120] + ')'}")
    return bool(ok)


def veille(vm, log=print):
    """Mise en veille (reprise rapide la prochaine fois). Ne lève jamais d'erreur."""
    try:
        if etat(vm) in PLANTEE:
            _cmd("controlvm", _ident(vm), "poweroff", delai=60)
            log("VM VirtualBox : arrêtée (elle était en erreur)")
            return True
        if allumee(vm):
            c, out = _cmd("controlvm", _ident(vm), "savestate", delai=240)
            if c == 0:
                _noter("veilles", info(vm).get("UUID", _ident(vm)), time.strftime("%Y-%m-%d %H:%M"))
                log("VM VirtualBox : mise en veille (reprise rapide la prochaine fois)")
                return True
            log(f"VM VirtualBox : mise en veille impossible ({out.strip()[:120]})")
    except Exception:  # noqa
        pass
    return False


# ---------------------------------------------------------------- clavier : codes de touches (jeu 1)
_SC = {**{c: v for c, v in zip("1234567890", range(0x02, 0x0C))},
       **dict(zip("qwertyuiop", range(0x10, 0x1A))), **dict(zip("asdfghjkl", range(0x1E, 0x27))),
       **dict(zip("zxcvbnm", range(0x2C, 0x33))),
       "-": 0x0C, "=": 0x0D, "[": 0x1A, "]": 0x1B, ";": 0x27, "'": 0x28, "`": 0x29, "\\": 0x2B, ",": 0x33,
       ".": 0x34, "/": 0x35, " ": 0x39}
_SC_MAJ = {"!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7", "*": "8", "(": "9", ")": "0",
           "_": "-", "+": "=", "{": "[", "}": "]", ":": ";", '"': "'", "~": "`", "|": "\\", "<": ",", ">": ".", "?": "/"}
# clavier français (AZERTY) dans la VM : touche physique (code US) + Maj / AltGr pour obtenir le caractère
_AZ = {**{c: (c, False, False) for c in "bcdefghijklnoprstuvxy"},
       "a": ("q", False, False), "q": ("a", False, False), "z": ("w", False, False), "w": ("z", False, False),
       "m": (";", False, False), **{d: (d, True, False) for d in "1234567890"},
       "&": ("1", False, False), "é": ("2", False, False), '"': ("3", False, False), "'": ("4", False, False),
       "(": ("5", False, False), "-": ("6", False, False), "è": ("7", False, False), "_": ("8", False, False),
       "ç": ("9", False, False), "à": ("0", False, False), ")": ("-", False, False), "=": ("=", False, False),
       ",": ("m", False, False), ";": (",", False, False), ":": (".", False, False), "!": ("/", False, False),
       ".": (",", True, False), "/": (".", True, False), "?": ("m", True, False), " ": (" ", False, False),
       "\\": ("8", False, True), "@": ("0", False, True), "~": ("2", False, True), "#": ("3", False, True),
       "{": ("4", False, True), "[": ("5", False, True), "|": ("6", False, True), "]": ("-", False, True),
       "}": ("=", False, True), "+": ("=", True, False), "%": ("'", True, False)}
_SPECIALES = {"enter": 0x1C, "esc": 0x01, "escape": 0x01, "tab": 0x0F, "backspace": 0x0E, "space": 0x39,
              "shift": 0x2A, "ctrl": 0x1D, "control": 0x1D, "alt": 0x38,
              **{f"f{i}": 0x3A + i for i in range(1, 11)}, "f11": 0x57, "f12": 0x58}
_ETENDUES = {"home": 0x47, "end": 0x4F, "up": 0x48, "down": 0x50, "left": 0x4B, "right": 0x4D, "pgup": 0x49,
             "pageup": 0x49, "pgdn": 0x51, "pagedown": 0x51, "delete": 0x53, "del": 0x53, "insert": 0x52,
             "win": 0x5B, "super": 0x5B}
_MAJ, _ALTGR = 0x2A, [0x1D, 0x38]           # AltGr = Ctrl + Alt


def _appui(code, etendu=False):
    return ([0xE0] if etendu else []) + [code]


def _relache(code, etendu=False):
    return ([0xE0] if etendu else []) + [code | 0x80]


def _touche_codes(nom):
    """Codes (appui, relâche) d'une touche nommée (« enter », « f4 », « a », « home »…)."""
    n = nom.lower()
    if n in _ETENDUES:
        return _appui(_ETENDUES[n], True), _relache(_ETENDUES[n], True), False
    if n in _SPECIALES:
        return _appui(_SPECIALES[n]), _relache(_SPECIALES[n]), False
    if n in _SC_MAJ:
        b = _SC[_SC_MAJ[n]]
        return _appui(b), _relache(b), True
    c = n[:1]
    if c in _SC:
        return _appui(_SC[c]), _relache(_SC[c]), nom[:1].isupper()
    return None, None, False


class EcranVbox:
    """Écran, clavier et souris d'une VM VirtualBox allumée — mêmes méthodes que vnc.Vnc."""

    def __init__(self, vm):
        self.vm, self.nom = vm, _ident(vm)
        self._session = self._souris = None
        self._png = Path(tempfile.gettempdir()) / f"mapgab_vbox_{os.getpid()}.png"
        self.souris = (0, 0)
        img = self.capture()
        self.w, self.h = img.size

    # ---- écran
    def capture(self, incremental=False):
        from PIL import Image
        err = ""
        for _ in range(3):
            c, out = _cmd("controlvm", self.nom, "screenshotpng", str(self._png), delai=30)
            if c == 0 and self._png.exists():
                with Image.open(self._png) as im:
                    img = im.convert("RGB")
                self.w, self.h = img.size
                return img
            err = out.strip()[:160]
            e = etat(self.vm)
            if e in PLANTEE or e in ("poweroff", "saved"):
                raise RuntimeError(f"la VM VirtualBox s'est arrêtée (état « {e} »)"
                                   + (" : mémoire du PC insuffisante ou VMware encore actif" if e in PLANTEE else ""))
            time.sleep(2)
        raise RuntimeError(f"écran de la VM VirtualBox illisible ({err or 'VBoxManage sans réponse'})")

    # ---- souris (API COM de VirtualBox : position absolue, comme une tablette)
    def _mouse(self):
        if self._souris is None:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            vbox = win32com.client.Dispatch("VirtualBox.VirtualBox")
            self._session = win32com.client.Dispatch("VirtualBox.Session")
            vbox.FindMachine(self.nom).LockMachine(self._session, 1)      # 1 = verrou partagé (VM déjà lancée)
            self._souris = self._session.Console.Mouse
        return self._souris

    def bouger(self, x, y, boutons=0):
        self.souris = (int(x), int(y))
        b = (1 if boutons & 1 else 0) | (2 if boutons & 4 else 0) | (4 if boutons & 2 else 0)
        dz = -1 if boutons & 16 else (1 if boutons & 8 else 0)
        self._mouse().PutMouseEventAbsolute(max(0, int(x)) + 1, max(0, int(y)) + 1, dz, 0, b)

    def clic(self, x, y, double=False, droit=False):
        b = 4 if droit else 1
        self.bouger(x, y)
        time.sleep(0.05)
        for _ in range(2 if double else 1):
            self.bouger(x, y, b)
            time.sleep(0.05)
            self.bouger(x, y, 0)
            time.sleep(0.08)
        time.sleep(0.3)

    def molette(self, x, y, crans=-3):
        for _ in range(abs(crans)):
            self.bouger(x, y, 16 if crans < 0 else 8)
            time.sleep(0.03)

    # ---- clavier
    def _envoyer(self, codes):
        for i in range(0, len(codes), 120):
            _cmd("controlvm", self.nom, "keyboardputscancode", *[f"{c:02x}" for c in codes[i:i + 120]], delai=30)

    def touche(self, combo, fois=1):
        """« ctrl+n », « enter », « alt+f4 », « shift+home », « a »…"""
        parties = combo.split("+") if len(combo) > 1 else [combo]
        appuis, relaches = [], []
        for p in parties:
            a, r, maj = _touche_codes(p)
            if a is None:
                continue
            if maj:
                appuis += _appui(_MAJ)
                relaches = _relache(_MAJ) + relaches
            appuis += a
            relaches = r + relaches
        self._envoyer((appuis + relaches) * fois)
        time.sleep(0.2)

    def taper(self, texte, majuscules=None):
        """Texte tapé avec un clavier anglais (QWERTY) dans la VM."""
        codes = []
        for c in texte:
            base = _SC_MAJ.get(c, c.lower())
            code = _SC.get(base)
            if code is None:
                continue
            maj = c.isupper() or c in _SC_MAJ
            codes += (_appui(_MAJ) if maj else []) + _appui(code) + _relache(code) + (_relache(_MAJ) if maj else [])
        self._envoyer(codes)
        time.sleep(0.2)

    def taper_azerty(self, texte):
        """Texte tapé avec un clavier français (AZERTY) dans la VM."""
        codes = []
        for c in texte:
            us, maj, altgr = _AZ.get(c, (c.lower(), c.isupper(), False))
            if c.isalpha() and c.isupper() and c.lower() in _AZ:
                us, maj = _AZ[c.lower()][0], True
            code = _SC.get(us)
            if code is None:
                continue
            mods = _ALTGR if altgr else ([_MAJ] if maj else [])
            codes += sum((_appui(m) for m in mods), []) + _appui(code) + _relache(code) + \
                sum((_relache(m) for m in reversed(mods)), [])
        self._envoyer(codes)
        time.sleep(0.2)

    def taper_us_via_fr(self, texte):
        self.taper(texte)               # les codes de touches sont physiques : rien à convertir

    def presse_papiers(self, texte):
        pass                            # presse-papiers partagé par VirtualBox (mode bidirectionnel)

    def fermer(self):
        try:
            if self._session is not None:
                self._session.UnlockMachine()
        except Exception:  # noqa
            pass
        self._session = self._souris = None
        try:
            self._png.unlink()
        except OSError:
            pass
