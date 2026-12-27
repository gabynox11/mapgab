"""Pilotage d'ECM Titanium dans sa machine virtuelle (VMware Player), pour le fichier que tu ouvres dans MapGab.

Rien n'est installé dans la VM : MapGab
  1. démarre la VM si besoin (VMware Player) et ferme les messages d'erreur de Windows XP ;
  2. dépose le fichier dans le dossier d'échange unique de MapGab (voir echange.py), partagé « MapGab » dans la VM ;
  3. dans ECM : « Parcourez » (fichier d'origine), choisit le fichier, accepte l'original connu ou le driver trouvé ;
  4. ouvre chaque carte de « Cartos disponibles » et lit son nom, son adresse, sa taille et son facteur ;
  5. referme chaque carte. Rien n'est modifié ni enregistré dans ECM.

Tout se fait à la souris et par lecture de l'écran (OCR Windows) : le clavier de la VM n'est pas fiable
(disposition de clavier différente), donc aucune saisie de texte.
"""
import json
import re
import shutil
import time
from pathlib import Path

from .winols import ocr_zone, EtapeRatee
from . import chemins

RACINE = Path(__file__).resolve().parent.parent
ECHANGE = RACINE / "echange_vm"      # ancien emplacement ; le dossier réel vient de echange.dossier()


def _ech():
    """Dossier d'échange unique de MapGab (partagé « MapGab » dans la VM)."""
    from . import echange
    return echange.dossier()
DOSSIER = RACINE / "bibliotheque" / "ecm"
REGLAGES = DOSSIER / "reglages.json"


def reglages():
    try:
        return {"auto": True, "vmx": "", **json.loads(REGLAGES.read_text(encoding="utf-8"))}
    except Exception:  # noqa
        return {"auto": True, "vmx": ""}


def sauver_reglages(r):
    DOSSIER.mkdir(parents=True, exist_ok=True)
    REGLAGES.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")


def sauver(sw, liste):
    DOSSIER.mkdir(parents=True, exist_ok=True)
    (DOSSIER / f"{sw or 'inconnu'}.json").write_text(json.dumps(liste, ensure_ascii=False), encoding="utf-8")


def charger(sw):
    """Relevé ECM déjà fait pour ce fichier exact (logiciel + empreinte). Un ancien relevé vide, sans empreinte, ne
    compte pas : il peut venir d'un fichier qui n'était pas le bon (ancien dossier partagé) ; ECM sera relancé."""
    f = DOSSIER / f"{sw or 'inconnu'}.json"
    try:
        r = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    except (OSError, ValueError):
        return None
    if r == [] and not re.search(r"_[0-9a-f]{12}$", str(sw)):
        return None
    return r


# ---------------------------------------------------------------- VM
def trouver_vmx():
    """La VM « Ecm Titanium » d'après la liste des VM récentes de VMware Player."""
    r = reglages()
    if r.get("vmx") and Path(r["vmx"]).exists():
        return r["vmx"]
    if r.get("vbox") and r.get("hyperviseur") == "virtualbox":
        return ""                      # VM ECM VirtualBox choisie : MapGab pilote celle-là
    import os
    pref = Path(os.environ.get("APPDATA", "")) / "VMware" / "preferences.ini"
    cands = []
    try:
        txt = pref.read_text(encoding="utf-8", errors="ignore")
        noms = dict(re.findall(r'pref\.mruVM(\d+)\.displayName\s*=\s*"([^"]*)"', txt))
        for n, f in re.findall(r'pref\.mruVM(\d+)\.filename\s*=\s*"([^"]*)"', txt):
            if "ecm" in (noms.get(n, "") + f).lower() and Path(f).exists():
                cands.append(f)
    except Exception:  # noqa
        pass
    if not cands:                      # poste externe : VM copiée dans le dossier « VM » à côté de MapGab
        cands = [str(f) for f in (RACINE / "VM").glob("**/*.vmx") if "ecm" in str(f).lower()]
    if not cands:                      # VM trouvée sur n'importe quel disque par la recherche des logiciels
        try:
            from . import logiciels
            cands = [v["fichier"] for v in logiciels.charger().get("vms", [])
                     if v.get("role") == "ecm" and v.get("type") == "vmware" and Path(v.get("fichier", "")).exists()]
        except Exception:  # noqa
            pass
    return cands[0] if cands else ""


def trouver_vbox():
    """VM ECM Titanium sous VirtualBox : {id, fichier, nom} ou None."""
    r = reglages()
    if r.get("vbox"):
        return {"id": r["vbox"], "fichier": r.get("vbox_fichier", ""), "nom": r.get("vbox_nom", "")}
    try:
        from . import logiciels
        v = next((v for v in logiciels.charger().get("vms", []) if v.get("role") == "ecm" and v.get("type") == "virtualbox"), None)
        return {"id": v["id"], "fichier": v.get("fichier", ""), "nom": v.get("nom", "")} if v else None
    except Exception:  # noqa
        return None


def demarrer_vbox(log):
    """VM ECM sous VirtualBox : démarrée sans fenêtre et pilotée par VirtualBox lui-même. None si pas de VM VirtualBox."""
    from . import vbox
    if trouver_vmx():
        return None                    # VM VMware trouvée : c'est elle qui sert
    vm = trouver_vbox()
    if not vm or not vbox.dispo():
        return None
    if not vbox.demarrer(vm, log):
        raise EtapeRatee("la VM ECM (VirtualBox) ne démarre pas")
    e = EcranVnc(vbox.EcranVbox(vm))
    e.vbox, e.reseau = vm, vbox.PARTAGE_INVITE
    log(f"ECM : VM VirtualBox en arrière-plan (écran {e.v.w}×{e.v.h})")
    try:
        ok = e.attendre(r"\bstart\b|d[ée]marrer|ECM Titanium|Alientech|Recycle|Corbeille|Shortcut|Titanium|My Computer|Parcourez", 240)
    except BaseException:                          # arrêt demandé, VM plantée… : la VM ne reste pas allumée
        e.fermer()
        vbox.veille(vm, log)
        raise
    if not ok:
        e.fermer()
        vbox.veille(vm, log)
        raise EtapeRatee("Windows n'a pas fini de démarrer dans la VM")
    if not vbox.guest_additions(vm, attente=30):       # sans elles : ni souris exacte ni dossier partagé
        if vbox.installer_additions(vm, e.v, log):
            vbox.partager(vm, log)
            if not e.attendre(r"\bstart\b|d[ée]marrer|ECM Titanium|Alientech|Recycle|Corbeille|Shortcut|Titanium|My Computer", 240):
                e.fermer(); vbox.veille(vm, log)
                raise EtapeRatee("Windows n'a pas redémarré dans la VM")
        else:
            e.fermer(); vbox.veille(vm, log)
            raise EtapeRatee("Guest Additions absentes dans la VM VirtualBox et installation automatique impossible : "
                             "sans elles MapGab ne peut ni cliquer dans la VM ni lui donner la carto. Installe-les une "
                             "fois (VirtualBox > Périphériques > Insérer l'image CD des Additions invité)")
    e.lancee_ici = True
    return e


def _reseau(e):
    """Chemin de carto.bin par le réseau de la VM (VMware ou VirtualBox)."""
    return getattr(e, "reseau", r"\\vmware-host\Shared Folders\MapGab") + r"\carto.bin"


def _fenetre_vm():
    from pywinauto import Desktop
    for w in Desktop(backend="win32").windows():
        try:
            t = w.window_text() or ""
            if "ecm" in t.lower() and "vmware" in t.lower() and w.is_visible():
                return w
        except Exception:  # noqa
            continue
    for w in Desktop(backend="win32").windows():      # plein écran : titre réduit au nom de la VM
        try:
            if (w.window_text() or "").strip().lower().startswith("ecm titanium") and w.class_name().startswith("VMUI"):
                return w
        except Exception:  # noqa
            continue
    return None


BANDEAU_VMWARE = re.compile(r"Ctrl\+G|virtual printing|Virtual device|start disconnected|VMware Tools|^\W*Player\W*$", re.I)


class Ecran:
    """Lecture (OCR) et clics dans la fenêtre de la VM, en coordonnées écran."""

    def __init__(self, fen):
        self._fen = fen

    @property
    def fen(self):
        try:
            if self._fen.is_visible():
                self._fen.rectangle()
                return self._fen
        except Exception:  # noqa
            pass
        for _ in range(20):                     # fenêtre recréée (démarrage, plein écran) : on la retrouve
            f = _fenetre_vm()
            if f:
                self._fen = f
                return f
            time.sleep(1)
        raise EtapeRatee("fenêtre de la VM ECM perdue")

    def rect(self):
        f = self.fen
        r = f.rectangle()
        if r.left <= -30000 or r.right - r.left < 300:      # fenêtre réduite dans la barre des tâches : on la rouvre
            try:
                f.restore(); f.maximize(); f.set_focus()
            except Exception:  # noqa
                pass
            time.sleep(1.5)
            r = f.rectangle()
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def lire(self, facteur=None, entier=False):
        # écran entier : ×2 suffit (image déjà grande) ; fenêtre réduite : ×3
        if getattr(self, "verifier", None):
            self.verifier()                     # arrêt demandé : on s'arrête tout de suite
        x, y, w, h = self.rect()
        try:                                    # souris hors de la zone utile : pas d'info-bulle sur la liste
            from pywinauto import mouse
            mouse.move(coords=(x + 8, y + h - 8))
            time.sleep(0.6)
        except Exception:  # noqa
            pass
        facteur = facteur or (2 if w * h > 1500000 else 3)
        lignes = ocr_zone(x, y, w, h, facteur)
        return [l for l in lignes if not BANDEAU_VMWARE.search(l["t"])]

    def cherche(self, motif, lignes=None, dernier=False):
        """Ligne contenant le motif ; x est placé sur le mot trouvé (bouton au milieu d'une ligne fusionnée)."""
        from .ocr import x_de
        lignes = lignes if lignes is not None else self.lire()
        tr = [l for l in lignes if re.search(motif, l["t"], re.I)]
        if not tr:
            return None
        l = max(tr, key=lambda l: l["y"]) if dernier else tr[0]
        return {**l, "x": x_de(l, motif.lstrip("^").rstrip("$"))}

    def attendre(self, motif, delai=30, absent=False):
        fin = time.time() + delai
        while time.time() < fin:
            lignes = self.lire()
            l = self.cherche(motif, lignes)
            if (l is None) == absent:
                return l or True
            time.sleep(1.5)
        return None

    def clic(self, x, y, double=False):
        """Clic « humain » : la souris se pose, VMware transmet sa position à la VM, puis on appuie. Un clic instantané
        (déplacement + clic dans la même milliseconde) arrive dans la VM à l'ANCIENNE position de la souris : il est perdu."""
        from pywinauto import mouse
        x, y = int(x), int(y)
        mouse.move(coords=(x - 3, y - 2))
        time.sleep(0.15)
        mouse.move(coords=(x, y))
        time.sleep(0.35)
        for k in range(2 if double else 1):
            mouse.press(coords=(x, y))
            time.sleep(0.09)
            mouse.release(coords=(x, y))
            if double and k == 0:
                time.sleep(0.12)
        time.sleep(0.4)

    def clic_texte(self, ligne, dx=15, double=False):
        self.clic(ligne["x"] + dx, ligne["y"], double)

    def dans_vm(self):
        """Pointeur au centre de l'écran de la VM, sans cliquer. Avec les VMware Tools, VMware n'envoie le clavier à la
        VM que si la souris est sur son écran ; or la lecture OCR range la souris dans un coin, hors de l'écran XP."""
        try:
            from pywinauto import mouse
            x, y, w, h = self.rect()
            mouse.move(coords=(x + w // 2 + 3, y + h // 2 + 3))
            time.sleep(0.15)
            mouse.move(coords=(x + w // 2, y + h // 2))
            time.sleep(0.5)
        except Exception:  # noqa
            pass

    def touche(self, k):
        from pywinauto import keyboard
        self.dans_vm()
        keyboard.send_keys(k)
        time.sleep(0.25)


def fermer_vm(log, vmx=None):
    """Met la VM en veille (reprise rapide la prochaine fois) ; à défaut, ferme la fenêtre VMware."""
    import subprocess
    vmx = vmx or trouver_vmx()
    vmrun = chemins.trouver("vmrun")
    if vmrun and vmx:
        for mode in ("hard",):               # « hard » : veille directe, sans attendre les outils de la VM
            try:
                r = subprocess.run([vmrun, "-T", "player", "suspend", vmx, mode], capture_output=True, text=True,
                                   timeout=180, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if r.returncode == 0 or not _fenetre_vm():
                    log("ECM : machine virtuelle mise en veille (reprise rapide la prochaine fois)")
                    return True
            except Exception:  # noqa  (délai dépassé, vmrun absent…) : on passe à la fermeture de la fenêtre
                if not _fenetre_vm():
                    return True
    fen = _fenetre_vm()
    if fen:
        try:
            fen.close()                     # VMware propose alors « mettre en veille » : choix par défaut
            time.sleep(2)
            from pywinauto import keyboard
            keyboard.send_keys("{ENTER}")
            log("ECM : fenêtre de la VM refermée")
            return True
        except Exception:  # noqa
            pass
    return False


def demarrer_vm(log):
    fen = _fenetre_vm()
    if fen:
        from . import vbox
        vmx = trouver_vmx()
        if vmx and not vbox.partage_vmware(vmx, _ech(), log):
            raise EtapeRatee("dossier partagé de la VM non réglé : analyse annulée pour ne pas ouvrir un autre fichier")
        e = Ecran(fen); e.lancee_ici = False
        return e
    vmx = trouver_vmx()
    if not vmx:
        raise EtapeRatee("VM ECM Titanium introuvable (indique son fichier .vmx dans l'onglet Bibliothèque)")
    vmplayer = chemins.trouver("vmplayer")
    if not vmplayer:
        raise EtapeRatee("VMware Player introuvable (indique vmplayer.exe dans l'onglet Bibliothèque)")
    import subprocess
    log("ECM : démarrage de la machine virtuelle…")
    subprocess.Popen([vmplayer, vmx])
    fin = time.time() + 90
    while time.time() < fin and not _fenetre_vm():
        time.sleep(2)
    time.sleep(5)                               # VMware remplace sa fenêtre de démarrage par celle de la VM
    fen = _fenetre_vm()
    if not fen:
        raise EtapeRatee("la fenêtre de la VM ne s'est pas ouverte")
    from . import vbox
    if not vbox.partage_vmware(vmx, _ech(), log):
        raise EtapeRatee("dossier partagé de la VM non réglé : analyse annulée pour ne pas ouvrir un autre fichier")
    e = Ecran(fen)
    try:
        e.fen.maximize()
    except Exception:  # noqa
        pass
    if not e.attendre(r"\bstart\b|d[ée]marrer|ECM Titanium|Alientech|Recycle|Corbeille|Shortcut|Titanium|My Computer|Parcourez", 240):
        raise EtapeRatee("Windows XP n'a pas fini de démarrer dans la VM")
    r = reglages(); r["vmx"] = vmx; sauver_reglages(r)
    e.lancee_ici = True
    return e


# ---------------------------------------------------------------------------------------------------------------
# Pilotage SANS FENÊTRE : la VM tourne en arrière-plan (vmrun « nogui ») et MapGab la voit et la commande par le
# serveur VNC intégré à VMware (port local, ce PC seulement). Rien ne s'affiche et rien ne bouge sur l'écran du PC :
# pas de souris prise, pas de clavier AZERTY/QWERTY à convertir, pas de fenêtre VMware devant MapGab.
PORT_VNC_ECM = 6301
DEBUG = RACINE / "bibliotheque" / "debug"


def _vmrun(*args, delai=120):
    import subprocess
    try:
        r = subprocess.run([chemins.chemin("vmrun"), "-T", "player", *args], capture_output=True, text=True, timeout=delai,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as ex:  # noqa
        return 1, str(ex)


def _allumee(vmx):
    c, out = _vmrun("list", delai=30)
    return Path(vmx).name.lower() in (out or "").lower()


def _port_ouvert(port, delai=1.0):
    import socket
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=delai):
            return True
    except OSError:
        return False


def _vnc_vmx(vmx):
    try:
        txt = Path(vmx).read_text(encoding="utf-8", errors="ignore")
    except Exception:  # noqa
        return None, ""
    if not re.search(r'RemoteDisplay\.vnc\.enabled\s*=\s*"TRUE"', txt, re.I):
        return None, txt
    m = re.search(r'RemoteDisplay\.vnc\.port\s*=\s*"(\d+)"', txt)
    return (int(m.group(1)) if m else 5900), txt


def _regler_vnc_vmx(vmx, log):
    """VM arrêtée ou en veille : VNC de VMware actif, sur ce PC seulement, sans mot de passe, clavier US
    (comme Windows XP dans la VM). Une copie du .vmx est gardée avant la première modification."""
    f = Path(vmx)
    txt = f.read_text(encoding="utf-8", errors="ignore")
    port = _vnc_vmx(vmx)[0] or PORT_VNC_ECM
    neuf = re.sub(r'^RemoteDisplay\.vnc\.(enabled|port|ip|key|password|keyMap)\s*=.*\n', "", txt, flags=re.M | re.I)
    neuf = neuf.rstrip("\n") + (f'\nRemoteDisplay.vnc.enabled = "TRUE"\nRemoteDisplay.vnc.port = "{port}"\n'
                                'RemoteDisplay.vnc.ip = "127.0.0.1"\n')
    if neuf != txt:
        bak = f.with_suffix(".vmx.avant_vnc_mapgab.bak")
        if not bak.exists():
            __import__("shutil").copy2(f, bak)
        f.write_text(neuf, encoding="utf-8")
        log(f"ECM : VNC de la VM activé (port {port}, accessible depuis ce PC seulement)")
    return port


class _FenVide:
    def set_focus(self):
        pass

    def maximize(self):
        pass


class EcranVnc:
    """Même usage que Ecran, mais l'écran de la VM est reçu par VNC (aucune fenêtre sur le PC)."""
    vnc = True

    def __init__(self, v):
        self.v, self.img, self.lignes = v, None, []
        self.fen = _FenVide()

    def rect(self):
        return 0, 0, self.v.w, self.v.h

    zone = None              # (x0, y0, x1, y1) : seule partie lue pendant le relevé des cartes (fenêtres d'ECM)

    def lire(self, facteur=None, entier=False):
        from . import ocr
        from . import apercu
        if getattr(self, "verifier", None):
            self.verifier()
        self.img = self.v.capture()
        apercu.publier(self.img, "ECM Titanium (VM)")
        k = 3 if self.img.width <= 1400 else 2
        z = None if entier else self.zone
        if z:                    # fenêtre d'ECM seulement : 3 à 5 fois moins de pixels à lire que l'écran entier
            lignes = ocr.lire_image(self.img.crop(z), k=k)
            for l in lignes:
                l["x"] += z[0]; l["y"] += z[1]
                l["mots"] = [[mx + z[0], mt] for mx, mt in (l.get("mots") or [])]
        else:
            lignes = ocr.lire_image(self.img, k=k)
        self.lignes = [l for l in lignes if not BANDEAU_VMWARE.search(l["t"])]
        if getattr(self, "cadrage", False):
            self.cadrer(self.lignes)
        return self.lignes

    def cadrer(self, lignes):
        """Zone lue = fenêtre principale d'ECM (+ éditeur de table vu au moins une fois), avec une marge."""
        h, w = self.v.h, self.v.w
        ancres = [l for l in lignes if re.search(r"Cartos disponibles|Titanium\s*1\.|Alientech|Fichier d.ORIGINE|table\s*:|^\W*Adr|^\W*Taille", l["t"], re.I)
                 and l["y"] < h - 45]           # pas la barre des tâches ni l'icône du bureau
        if not ancres:
            return
        x0 = min(l["x"] for l in ancres) - 120
        y0 = min(l["y"] for l in ancres) - 40
        dedans = [l for l in lignes if l["x"] >= x0 and y0 <= l["y"] < h - 45]
        def fin(l):
            m = (l.get("mots") or [[l["x"], l["t"]]])[-1]
            return m[0] + 9 * len(m[1])
        x1 = max(fin(l) for l in dedans) + 60
        y1 = max(l["y"] for l in dedans) + 60
        if any(re.match(r"\W*(Adr|Taille)", l["t"]) for l in ancres):
            x1 = max(x1, min(l["x"] for l in ancres if re.match(r"\W*(Adr|Taille)", l["t"])) + 960)
        z = [max(0, x0), max(0, y0), min(w, x1), min(h, y1)]
        if self.zone:                        # union : la zone ne fait que grandir pendant le relevé
            z = [min(z[0], self.zone[0]), min(z[1], self.zone[1]), max(z[2], self.zone[2]), max(z[3], self.zone[3])]
        self.zone = tuple(z)

    def cherche(self, motif, lignes=None, dernier=False):
        from .ocr import x_de
        lignes = lignes if lignes is not None else self.lire()
        tr = [l for l in lignes if re.search(motif, l["t"], re.I)]
        if not tr:
            return None
        l = max(tr, key=lambda l: l["y"]) if dernier else tr[0]
        return {**l, "x": x_de(l, motif.lstrip("^").rstrip("$"))}

    def attendre(self, motif, delai=30, absent=False):
        from .attente import Delai
        d, entier = Delai(delai), False
        while d.reste():
            l = self.cherche(motif, self.lire(entier=entier))
            if (l is None) == absent:
                return l or True
            if self.zone and not entier and d.utile() > min(6, delai / 2):
                entier = True                # rien dans la fenêtre d'ECM : on regarde tout l'écran
            time.sleep(0.5)
        return None

    def clic(self, x, y, double=False):
        from . import apercu
        apercu.clic(x, y)
        self.v.clic(int(x), int(y), double=double)
        time.sleep(0.3)

    def clic_texte(self, ligne, dx=15, double=False):
        self.clic(ligne["x"] + dx, ligne["y"], double)

    def dans_vm(self):
        pass

    def touche(self, k):
        for combo in _combos(k):
            self.v.touche(combo)
        time.sleep(0.2)

    def taper(self, texte):
        self.v.taper(texte)

    def pixel_coche(self, x, y):
        if self.img is None:
            self.lire()
        im = self.img.crop((x - 5, y - 5, x + 5, y + 5)).convert("RGB")
        return sum(1 for p in im.getdata() if sum(p) < 330 or (p[1] > p[0] + 40 and p[1] > p[2] + 40))

    def debug(self, nom):
        try:
            DEBUG.mkdir(parents=True, exist_ok=True)
            base = DEBUG / f"{time.strftime('%Y%m%d_%H%M%S')}_{nom}"
            if self.img is not None:
                self.img.save(str(base) + ".jpg", quality=80)
            Path(str(base) + ".txt").write_text(json.dumps({"lignes": self.lignes}, ensure_ascii=False, indent=1),
                                                encoding="utf-8")
            return str(base)
        except Exception:  # noqa
            return None

    def fermer(self):
        try:
            self.v.fermer()
        except Exception:  # noqa
            pass


_NOMS_TOUCHES = {"ENTER": "enter", "ESC": "esc", "ESCAPE": "esc", "HOME": "home", "END": "end", "DELETE": "delete",
                 "DEL": "delete", "DOWN": "down", "UP": "up", "LEFT": "left", "RIGHT": "right", "TAB": "tab",
                 "BACKSPACE": "backspace", "BKSP": "backspace", "PGDN": "pgdn", "PGUP": "pgup", "SPACE": "space",
                 **{f"F{i}": f"f{i}" for i in range(1, 13)}}


def _combos(k):
    """Syntaxe pywinauto (« %{F4} », « +{HOME} », « {DOWN}{ENTER} », « %n », « ^v ») → combinaisons VNC."""
    out, mods, i = [], [], 0
    while i < len(k):
        c = k[i]
        if c in "+^%":
            mods.append({"+": "shift", "^": "ctrl", "%": "alt"}[c]); i += 1; continue
        if c == "{":
            j = k.index("}", i)
            nom, *n = k[i + 1:j].split()
            t = _NOMS_TOUCHES.get(nom.upper(), nom.lower())
            i = j + 1
        else:
            t, i = c, i + 1
        for _ in range(int(n[0]) if c == "{" and n else 1):
            out.append("+".join(mods + [t]))
        mods = []
    return out


def demarrer_vnc(log):
    """Démarre (ou reprend) la VM ECM sans fenêtre et s'y connecte par VNC. None si impossible (on garde la fenêtre)."""
    from .vnc import Vnc
    vmx = trouver_vmx()
    if not vmx or not chemins.trouver("vmrun"):
        return None
    try:
        port, _ = _vnc_vmx(vmx)
        if not _allumee(vmx):
            from . import memoire, vmwinols
            memoire.preparer(2.2, log, lambda: vmwinols.allumee() and vmwinols.veille(lambda t: None))
        if _allumee(vmx):
            if port and _port_ouvert(port, 1.5):
                from . import vbox
                if not vbox.partage_vmware(vmx, _ech(), log):
                    raise EtapeRatee("dossier partagé de la VM non réglé : analyse annulée pour ne pas ouvrir un autre fichier")
                v = Vnc("127.0.0.1", port, "")
                log(f"ECM : VM déjà en marche, pilotée en arrière-plan par VNC (écran {v.w}×{v.h})")
                return EcranVnc(v)
            # ouverte dans la fenêtre VMware Player (qui coupe le VNC) : veille, puis reprise sans fenêtre
            log("ECM : VM ouverte dans VMware Player : mise en veille puis reprise en arrière-plan…")
            _vmrun("suspend", vmx, "hard", delai=240)
            fin = time.time() + 120
            while time.time() < fin and _allumee(vmx):
                time.sleep(3)
        port = _regler_vnc_vmx(vmx, log)
        from . import vbox
        vbox.veille_vmware_perimee(vmx, log)
        vbox.partage_vmware(vmx, _ech(), log)
        log("ECM : démarrage de la VM en arrière-plan (aucune fenêtre)…")
        c, out = _vmrun("start", vmx, "nogui", delai=300)
        if c != 0:
            log(f"ECM : démarrage sans fenêtre refusé ({(out or '').strip()[:120]})")
            return None
        fin = time.time() + 150
        while time.time() < fin and not _port_ouvert(port, 1.5):
            time.sleep(3)
        if not vbox.partage_vmware(vmx, _ech(), log):   # toujours le dossier d'échange de CE MapGab
            raise EtapeRatee("dossier partagé de la VM non réglé : analyse annulée pour ne pas ouvrir un autre fichier")
        v = None
        for _ in range(20):
            try:
                v = Vnc("127.0.0.1", port, "")
                break
            except Exception as ex:  # noqa
                err = str(ex)
                time.sleep(5)
        if v is None:
            log(f"ECM : VNC de la VM sans réponse ({err})")
            return None
        e = EcranVnc(v)
        log(f"ECM : VM en arrière-plan, pilotée par VNC (écran {v.w}×{v.h})")
        if not e.attendre(r"\bstart\b|d[ée]marrer|ECM Titanium|Alientech|Recycle|Corbeille|Shortcut|Titanium|My Computer|Parcourez", 240):
            e.fermer()
            raise EtapeRatee("Windows XP n'a pas fini de démarrer dans la VM")
        r = reglages(); r["vmx"] = vmx; sauver_reglages(r)
        e.lancee_ici = True
        return e
    except EtapeRatee:
        raise
    except Exception as ex:  # noqa
        log(f"ECM : pilotage en arrière-plan impossible ({type(ex).__name__} : {ex}), ouverture dans VMware Player")
        return None


def _fermer_messages(e, lignes=None):
    """Messages de Windows XP au démarrage (Synaptics, VBoxTray) : on les ferme avant tout."""
    n = 0
    for _ in range(4):
        lignes = lignes if lignes is not None else e.lire()
        fait = False
        # Rapport d'erreur XP : JAMAIS de clic sur la ligne des boutons (l'OCR colle « Send Error Report » et
        # « Don't Send » sur une seule ligne : le clic tombait sur « Send »). On clique le texte du message puis Échap,
        # qui vaut « Don't Send ».
        rapport = e.cherche(r"encountered a problem|Send Error Report|Don'?t\s*Send|Error Report", lignes)
        if rapport:
            texte = e.cherche(r"encountered a problem|sorry for the inconvenience|Please tell Microsoft", lignes) or rapport
            if texte is rapport:
                from .ocr import x_de
                x = x_de(rapport, "Don") if re.search(r"Don'?t", rapport["t"]) else None
                if x is not None:
                    e.clic(x + 8, rapport["y"]); n += 1; fait = True
            if not fait:
                e.clic_texte(texte, dx=10)
                e.touche("{ESC}")
                n += 1; fait = True
        else:
            l = e.cherche(r"^OK$", lignes)
            if l and e.cherche(r"VBoxTray|VbglR3|error|erreur", lignes):
                e.clic_texte(l, dx=10); n += 1; fait = True
        if not fait:
            titre = e.cherche(r"Synaptics|encountered a problem|Box ?Tray|vbg.?R3", lignes)
            if titre:                       # bouton illisible : la boîte d'erreur XP se ferme avec Échap
                e.clic_texte(titre, dx=10)
                e.touche("{ESC}")
                fait = True
        if not fait:
            break
        time.sleep(1.5)
        lignes = None
    return n


def _ressemble(a, b):
    import difflib
    n = lambda t: re.sub(r"[^a-z]", "", t.lower())
    return difflib.SequenceMatcher(None, n(a), n(b)).ratio()


def icone_ecm(lignes, e=None):
    """Raccourci « Shortcut to / Titanium » du bureau, même mal lu (« Shi ut to ») : un mot proche de « Titanium » avec, juste
    au-dessus, un texte proche de « Shortcut to ». Jamais le dossier « Ecm titanium 1.61 », qui n'a pas ce texte."""
    net = next((l for l in lignes if re.search(r"S\w?ortcut", l["t"], re.I)), None)
    if net:
        from .ocr import x_de
        return {**net, "x": x_de(net, r"S\w?ortcut")}
    for l in lignes:
        for mx, mt in (l.get("mots") or [[l["x"], l["t"]]]):
            if _ressemble(mt, "Titanium") < 0.75:
                continue
            for h in lignes:
                if not 7 <= l["y"] - h["y"] <= 26:
                    continue
                mots = [(x, t) for x, t in (h.get("mots") or [[h["x"], h["t"]]]) if mx - 45 <= x <= mx + 75]
                if mots and _ressemble(" ".join(t for _, t in mots), "Shortcut to") >= 0.55:
                    return {"t": "Shortcut to", "x": mots[0][0], "y": h["y"], "mots": [list(m) for m in mots]}
    m = reglages().get("icone") if e is not None else None      # dernière position qui a ouvert ECM, même taille d'écran
    if m and list(m[2:]) == list(e.rect()[2:]):
        return {"t": "Shortcut to", "x": m[0], "y": m[1], "mots": []}
    return None


def _ouvrir_icone(e, x, y, essai):
    """1er essai par VNC : vrai double-clic rapide (clic + Entrée ouvrait l'icône sélectionnée AVANT si le premier clic ne
    faisait que donner la main au bureau : « Caution… Bfx File »). Si ECM ne s'est pas ouvert, une VM figée a pris les deux
    clics pour deux clics simples : l'icône est restée sélectionnée, alors on la reclique et on valide par Entrée."""
    if getattr(e, "vnc", False) and essai != 2:
        e.clic(x, y, double=True)
        return
    e.clic(x, y)                                       # un clic pour sélectionner l'icône, puis Entrée
    time.sleep(0.6)                                    # (un double-clic trop lent devient « renommer »)
    e.touche("{ENTER}")


def lancer_ecm(e, log):
    _fermer_messages(e)
    lignes = e.lire()
    if e.cherche(r"Alientech|ECM Titanium 1\.", lignes) and e.cherche(r"Parcourez", lignes):
        return
    log("ECM : lancement d'ECM Titanium dans la VM…")
    for essai in range(3):
        icone = icone_ecm(lignes, e) or e.cherche(r"^\W*Titanium\W*$", lignes)
        if not icone:
            raise EtapeRatee("raccourci ECM Titanium introuvable sur le bureau de la VM")
        dy = 25 if re.search(r"ortcut", icone["t"], re.I) else 35
        e.clic(icone["x"] + 20, icone["y"] - dy)          # premier clic : la VM prend la souris
        e.clic(icone["x"] + 20, icone["y"] - dy, double=True)
        if e.attendre(r"Parcourez|Alientech|Fichier d.ORIGINE", 90):
            return
        _fermer_messages(e)
        lignes = e.lire()
    raise EtapeRatee("ECM Titanium ne s'est pas ouvert")


# ---------------------------------------------------------------- lecture d'un fichier
TITRE = re.compile(r"(?:Editer|Éditer|diter)\s+table\s*:?\s*(.+?)\s*(?:-\s*Valeurs|$)", re.I)
TAILLE_FICHIER = [0]                       # taille du fichier analysé : une adresse lue au-delà est un chiffre en trop
ADR = re.compile(r"Adr\W{0,3}\s*[0Oo]\s*[xX×]\s*((?:[0-9A-Fa-fOoIlSsZ]\s?){4,7})", re.I)  # « Adr. 0x1 F06S4 » (OCR)
TAILLE = re.compile(r"Taille\s*(\d+)\s*[xX×]\s*(\d+)")
FACT = re.compile(r"K\s*=\s*(\d+(?:[.,]\d+)?)(?![\w.,])")
ITEM = re.compile(r"^(.{3,80}?)\s*[\(\[{]\s*([\dlIi|]{1,3})\s*[\)\]}]?\s*$")   # « (1) » lu « (l) », « (1 »…


def _adresse_courte(brut):
    """Adresse lue avec un chiffre de moins qu'il n'en faut pour ce fichier (2 Mo : 0x1xxxxx, 6 chiffres)."""
    hx = re.sub(r"\s", "", brut)
    besoin = len(f"{max(TAILLE_FICHIER[0] - 1, 0):X}") if TAILLE_FICHIER[0] else 0
    return besoin >= 6 and len(hx) < besoin and hx[:1] in "1lI"   # commence par 1 mais trop courte : chiffre sauté


def _texte_rangs(lignes, tol=8):
    """Texte de l'écran remis dans l'ordre de lecture : par rangée (même hauteur à ±tol px), de gauche à droite.
    L'OCR rend « Adr. » et « 0x1DAFA8 » comme deux lignes éloignées dans sa liste : jointes telles quelles,
    l'adresse n'était plus trouvée."""
    rangs = []
    for x in sorted(lignes, key=lambda x: x["y"]):
        if rangs and abs(rangs[-1][0] - x["y"]) <= tol:
            rangs[-1][1].append(x)
        else:
            rangs.append([x["y"], [x]])
    return " | ".join(" ".join(m["t"] for m in sorted(r, key=lambda m: m["x"])) for _, r in rangs)


def _relire_barre(e, ecran):
    """Relit, agrandie, la barre d'état de l'éditeur de table (« Adr. 0x… », « Taille 14x16 », « K = 0.1 »)."""
    img = getattr(e, "img", None)
    adr = next((l for l in ecran if re.match(r"\W*Adr", l["t"])), None) or \
        next((l for l in ecran if re.match(r"\W*Taille", l["t"])), None)
    if img is None or not adr:
        return ""
    try:
        from . import ocr
        from PIL import Image, ImageOps
        y0, y1 = max(0, adr["y"] - 14), min(img.height, adr["y"] + 14)
        x0 = max(0, adr["x"] - 60)
        bout = img.crop((x0, y0, min(img.width, x0 + 900), y1))
        bout = ImageOps.expand(bout.resize((bout.width * 2, bout.height * 2), Image.LANCZOS), 20, fill="white")
        txt = _texte_rangs(ocr.lire_image(bout, k=2))
        # chiffres lus comme lettres (« K=O.I », « 0x1C3S6C ») : corrigés seulement dans les nombres
        return re.sub(r"(K\s*=\s*)([0-9OoIl.,]+)", lambda m: m.group(1) + m.group(2).translate(str.maketrans("OoIl", "0011")), txt)
    except Exception:  # noqa
        return ""


def _souris_ailleurs(e):
    """Pointeur rangé en bas à droite de l'écran de la VM (il cache le texte qu'il survole)."""
    try:
        if getattr(e, "vnc", False):
            e.v.bouger(e.v.w - 3, e.v.h - 60)
    except Exception:  # noqa
        pass


def _norm_nom(t):
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())


def _nom_item(l):
    m = ITEM.match(l["t"].strip())
    return _norm_nom(m.group(1)) if m else ""


def _lire_cartes(e, log, prog=None):
    """Ouvre chaque carte de « Cartos disponibles » et lit nom / adresse / taille / facteur.
    Une carte à la fois, positions relues avant chaque ouverture (ECM fait défiler sa liste quand il reprend la main).
    Un éditeur ouvert en retard est lu quand il apparaît (avant, il cachait la liste et la lecture s'arrêtait)."""
    vus, cartes, adresses = set(), [], set()
    noms = set()                             # cartes déjà ouvertes (nom lu dans le titre de l'éditeur)
    essais = {}
    EDITEUR = r"table\s*:"

    def items_de(lignes, zone):
        return sorted([x for x in lignes if x["x"] > zone["x"] - 20 and x["y"] > zone["y"] + 8
                       and ITEM.match(x["t"].strip())], key=lambda x: x["y"])

    def lire_editeur(ecran, l=None):
        txt = _texte_rangs(ecran)            # rangée par rangée, de gauche à droite (« Adr. » puis « 0x1DAFA8 »)
        # titre pris sur SA ligne seulement (le texte joint de tout l'écran collait le menu au nom de la carte)
        m_t = next((m for m in (TITRE.search(x["t"]) for x in ecran) if m), None)
        if m_t:
            noms.add(_norm_nom(m_t.group(1)))
        m_a = ADR.search(txt)
        m_s, m_k = TAILLE.search(txt), FACT.search(txt)
        if m_a and _adresse_courte(m_a.group(1)):
            m_a = None                       # chiffre sauté (« 0x1F0C0 » pour 0x1F0C0x) : relue agrandie
        if not (m_a and m_s and m_k):       # barre d'état en petite police : relue agrandie (l'OCR saute « 0x1C356C »)
            bas = _relire_barre(e, ecran)
            m_a2 = ADR.search(bas)
            m_a = m_a or (m_a2 if m_a2 and not _adresse_courte(m_a2.group(1)) else None)
            m_s, m_k = m_s or TAILLE.search(bas), FACT.search(bas) or m_k
        nom = (m_t.group(1) if m_t else (ITEM.match(l["t"].strip()).group(1) if l else "")).strip()
        if not m_a or not nom:
            e.debug(f"ecm_carte_sans_adresse_{len(vus)}")
        else:
            hx = re.sub(r"\s", "", m_a.group(1)).translate(str.maketrans("OoIlSsZ", "0011552"))
            while TAILLE_FICHIER[0] and len(hx) > 4 and int(hx, 16) >= TAILLE_FICHIER[0]:
                hx = hx[:-1]                # « 0x1C43B8D » : lettre d'à côté collée par l'OCR
            a = int(hx, 16)
            if a not in adresses and (not TAILLE_FICHIER[0] or a < TAILLE_FICHIER[0]):   # rouverte : comptée une fois
                adresses.add(a)
                cartes.append({"adresse": a, "nom": nom,
                               "nx": int(m_s.group(1)) if m_s else 0, "ny": int(m_s.group(2)) if m_s else 0,
                               "facteur": float(m_k.group(1).replace(",", ".")) if m_k else 1.0})
                if prog:
                    prog(len(cartes), f"ECM : {nom} @ 0x{a:X}")
        # fermeture de la carte : Alt+F4 (la fenêtre d'édition est au premier plan)
        e.touche("%{F4}")
        if not e.attendre(EDITEUR, 6, absent=True):
            e.touche("%{F4}")
            e.attendre(EDITEUR, 6, absent=True)

    vnc = getattr(e, "vnc", False)
    if vnc:
        e.zone, e.cadrage = None, True       # zone calée sur la fenêtre d'ECM à la première lecture
    try:
        return _relever(e, log, prog, vus, cartes, adresses, noms, essais, EDITEUR, items_de, lire_editeur, vnc)
    finally:
        if vnc:
            e.zone, e.cadrage = None, False


def _relever(e, log, prog, vus, cartes, adresses, noms, essais, EDITEUR, items_de, lire_editeur, vnc):
    sans_nouveau = echecs = perdus = 0
    lignes = None
    for tour in range(600):
        lignes = lignes or e.lire()
        if any(re.search(EDITEUR, x["t"]) for x in lignes):     # éditeur ouvert (en retard, ou resté ouvert)
            lire_editeur(lignes)
            lignes = None
            continue
        zone = e.cherche(r"Cartos disponibles", lignes)
        if not zone:
            _souris_ailleurs(e)
            time.sleep(1)
            lignes = e.lire(entier=True) if vnc else e.lire()
            if any(re.search(EDITEUR, x["t"]) for x in lignes):
                continue
            zone = e.cherche(r"Cartos disponibles", lignes)
            if not zone:
                perdus += 1
                if perdus >= 3:
                    if not cartes:
                        raise EtapeRatee("liste des cartes d'ECM introuvable")
                    break
                time.sleep(3)
                lignes = None
                continue
        perdus = 0
        nouveaux = [x for x in items_de(lignes, zone) if x["t"].strip() not in vus and _nom_item(x) not in noms]
        if not nouveaux:
            # plus rien de neuf à l'écran : on fait défiler (dernier élément sélectionné puis flèche bas)
            sans_nouveau += 1
            its = items_de(lignes, zone)
            if sans_nouveau >= 3 or not its:
                break
            if getattr(e, "vnc", False) and hasattr(e.v, "molette"):
                e.v.molette(its[-1]["x"] + 20, its[-1]["y"], crans=-6)   # molette : ne change pas la sélection
            else:
                e.clic_texte(its[-1], dx=20)
                e.touche("{DOWN}" * 12)
            _souris_ailleurs(e)
            time.sleep(0.5)
            lignes = None
            continue
        sans_nouveau = 0
        # ECM reprend la main au premier clic et sa liste peut alors défiler : on sélectionne d'abord la carte (clic
        # simple), on relit l'écran, puis on double-clique la MÊME carte à sa position du moment.
        l = nouveaux[0]
        cle = l["t"].strip()
        essais[cle] = essais.get(cle, 0) + 1
        if essais[cle] >= 2:
            vus.add(cle)                        # deux essais sans éditeur : on passe à la suivante
        e.clic_texte(l, dx=20)
        _souris_ailleurs(e)                 # le pointeur posé sur le texte empêche de le lire
        time.sleep(0.5)
        lignes = e.lire()
        zone = e.cherche(r"Cartos disponibles", lignes) or zone
        meme = [x for x in items_de(lignes, zone) if _nom_item(x) == _nom_item(l)]
        if not meme:
            continue
        e.clic_texte(meme[0], dx=20, double=True)
        _souris_ailleurs(e)
        if not e.attendre(EDITEUR, 25):
            echecs += 1
            lignes = None
            if echecs > 60:
                break
            continue
        vus.add(cle)
        ecran = (getattr(e, "lignes", None) if getattr(e, "vnc", False) else None) or e.lire()   # écran déjà lu
        lire_editeur(ecran, l)
        lignes = getattr(e, "lignes", None) if getattr(e, "vnc", False) else None
    log(f"ECM : {len(cartes)} cartes lues")
    return cartes


def analyser(chemin, log=print, prog=None, ind=None):
    """Pilote ECM Titanium pour un fichier. Renvoie la liste des cartes ECM [{adresse, nom, nx, ny, facteur}] ou []."""
    _ech().mkdir(parents=True, exist_ok=True)
    for f in list(_ech().glob("mg_*")) + list(_ech().glob("carto*")):
        try:
            f.unlink()
        except OSError:
            pass
    nom = "carto.bin"          # nom court et fixe : facile à lire à l'écran dans la VM
    shutil.copy2(chemin, _ech() / nom)
    TAILLE_FICHIER[0] = Path(chemin).stat().st_size
    e = demarrer_vnc(log) or demarrer_vbox(log) or demarrer_vm(log)
    e.verifier = getattr(log, "verifier", None)       # arrêt demandé : vu à chaque lecture de l'écran
    sur = getattr(log, "sur", log)
    try:
        return _analyser(e, nom, log, prog, ind)
    finally:
        log = sur                                    # la fermeture se fait jusqu'au bout, même après un arrêt
        e.verifier = None
        if getattr(e, "vnc", False):
            _quitter_ecm(e)                          # ECM fermé avant la veille : il ne se fige pas à la reprise
            e.fermer()
        else:
            try:
                from pywinauto import keyboard
                keyboard.send_keys("{VK_CONTROL down}{VK_MENU down}{VK_MENU up}{VK_CONTROL up}")   # Ctrl+Alt : la VM rend la main
            except Exception:  # noqa
                pass
        try:
            if getattr(e, "vbox", None):
                from . import vbox
                vbox.veille(e.vbox, log)
            else:
                fermer_vm(log)
        except BaseException as ex:  # noqa  la fermeture ne doit jamais faire échouer la reconnaissance
            log(f"ECM : mise en veille de la VM impossible ({type(ex).__name__})")
        for f in list(_ech().glob("mg_*")) + list(_ech().glob("carto*")):
            try:
                f.unlink()
            except OSError:
                pass


OUI = r"^\W*(Yes|Oui)\W*$"


CALC = re.compile(r"\b(EDC\s?1[5-7]\s?[A-Z]{0,2}\s?\d{1,2}\w?|MED\s?\d{1,2}[.\d]*\w*|MEV?D?\s?\d{1,2}[.\d]+\w*|"
                  r"SID\s?\d{3}\w*|SIMOS\s?\d[\w.]*|PCR\s?2[.\d]*|DCM\s?\d[.\d]*|MJD\s?\d\w*|IAW\s?\w+|DDCR|PPD\s?1[.\d]*)",
                  re.I)


def _norme_calc(t):
    return re.sub(r"[\s.]", "", t).upper()


def _autre_calculateur(lignes, attendus):
    """Le driver trouvé par ECM est-il pour un autre calculateur que le fichier ouvert dans MapGab ? Renvoie
    (calculateur ECM, calculateur MapGab) en cas de désaccord net, sinon None (pas d'avis = pas de blocage)."""
    att = {_norme_calc(a) for a in (attendus or []) if a}
    if not att:
        return None
    vus = {_norme_calc(m.group(1)) for l in lignes for m in CALC.finditer(l["t"])}
    if not vus or vus & att:
        return None
    # même famille écrite autrement (EDC16C39 / EDC16C3) : pas de désaccord
    if any(v.startswith(a) or a.startswith(v) for v in vus for a in att):
        return None
    return sorted(vus)[0], sorted(att)[0]


def _meilleur_driver(lignes, ind):
    """Résultat de « Recherche Driver » : choisit la ligne la plus sûre au lieu de la première.
    Chaque ligne (driver) est notée d'après ce que MapGab sait du fichier : calculateur (famille exacte),
    marque, modèle, cylindrée, puissance. À égalité, l'ordre d'ECM est gardé (il met le plus proche en tête).
    Renvoie (cellule « Nom » à cliquer, texte de la ligne, note, nb de drivers, égalité en tête) ou None."""
    ind = ind or {}
    nom_col = next((l for l in lignes if re.fullmatch(r"\W*Nom\W*", l["t"].strip())), None)
    if not nom_col:
        return None
    fin_y = min([l["y"] for l in lignes if re.search(r"Effacer driver|Modifier\s*driver|T[ée]l[ée]charger|Sortie", l["t"])
                 and l["y"] > nom_col["y"]] or [nom_col["y"] + 400])
    corps = [l for l in lignes if nom_col["y"] + 8 < l["y"] < fin_y - 8 and l["x"] >= nom_col["x"] - 40]
    rangs = []
    for l in sorted(corps, key=lambda l: l["y"]):
        if rangs and abs(rangs[-1][0] - l["y"]) <= 8:
            rangs[-1][1].append(l)
        else:
            rangs.append([l["y"], [l]])
    att = {_norme_calc(a) for a in (ind.get("calculateurs") or []) + [ind.get("famille") or ""] if a}
    marque = (ind.get("marque") or "").upper()
    modele = (ind.get("modele") or "").upper()
    cyl, pw = ind.get("cylindree"), ind.get("puissance")
    notes = []
    for rang, (y, cellules) in enumerate(rangs):
        cellules.sort(key=lambda c: c["x"])
        nom = next((c for c in cellules if abs(c["x"] - nom_col["x"]) < 40), None)
        if not nom:
            continue
        t = " ".join(c["t"] for c in cellules)
        T = t.upper()
        n = 0
        vus = {_norme_calc(m.group(1)) for m in CALC.finditer(t)}
        if att and vus:
            if vus & att:
                n += 4                                   # calculateur exact
            elif any(v.startswith(a) or a.startswith(v) for v in vus for a in att):
                n += 2                                   # même famille, écrit autrement
            else:
                n -= 6                                   # autre calculateur
        if marque and any(a in T for a in ALIAS_MARQUE.get(marque, [marque])):
            n += 2
        if modele and modele in T:
            n += 2
        if cyl:
            cyls = {int(c) for c in re.findall(r"\b(1[0-9]00|2[0-9]00|3[0-9]00)\b", T)}
            n += 2 if cyl in cyls else (-2 if cyls else 0)
        if pw:
            pws = {int(c) for c in re.findall(r"\b(\d{2,3})\s*(?:CV|CH|HP|PS)\b", T)}
            n += 2 if pw in pws else (-1 if pws else 0)
        notes.append((n, -rang, nom, t))
    if not notes:
        return None
    notes.sort(key=lambda x: (x[0], x[1]), reverse=True)
    n, _, nom, t = notes[0]
    egal = len(notes) > 1 and notes[1][0] == n
    return nom, t, n, len(notes), egal


def _etat(e, lignes):
    """Où en est l'écran de la VM ? (lu, jamais supposé)"""
    t = " | ".join(l["t"] for l in lignes)
    if re.search(r"Synaptics|encountered a problem|Box ?Tray|vbg.?R3|Send Error Report", t, re.I) or \
            any(re.fullmatch(r"\W*Error Reporting\W*", l["t"].strip(), re.I) for l in lignes):
        return "erreur_xp"
    if re.search(ARRET_XP, t, re.I):
        return "arret_xp"                    # « Arrêter l'ordinateur » ouvert par erreur : Annuler
    if re.search(r"flash drive not detected|cl[ée] USB.{0,20}(non|pas) d[ée]tect", t, re.I):
        return "msg_upgrade"                 # « ECM Titanium Upgrade Program : flash drive not detected » : OK
    if re.search(r"(?:É|E|)diter table|table\s*:", t):
        return "editeur"
    if re.search(r"Souhaitez.vous enregistrer|enregistrer ce fichier", t, re.I):
        return "msg_enregistrer"             # « enregistrer ce fichier d'origine dans la Banque de Données ? » : Non
    if re.search(r"attempting to open a file|tentez d.ouvrir un fichier", t, re.I):
        return "mauvais_fichier"             # mauvaise icône du bureau ouverte : on annule
    if re.search(r"Informations? du driver", t, re.I):
        return "info_driver"                 # fenêtre d'information après le choix du driver : OK
    if re.search(r"effac[ée]es|continuez", t):
        return "msg_effacer"
    if re.search(r"d[ée]j[àa] enregistr", t):
        return "msg_deja"
    if re.search(r"Parcourir Base", t):
        return "parcourir_bdd"
    if re.search(r"Recherche Driver", t):
        return "recherche_driver"
    # « Look in » n'existe que dans la boîte d'ouverture ; l'OCR lit parfois mal « Files of type » / « Cancel »
    if re.search(r"Look in|Regarder dans", t) or (
            re.search(r"S[ée]lection EPROM|File\s?name\s*:|Nom du fichier\s*:", t) and
            re.search(r"Files?\s*[oa][fl]\s*\w{0,5}pe|Type de fichiers|Cancel|Annuler|My Recent", t)):
        return "dialogue_fichier"
    if re.search(r"File and Folder Tasks|Other Places|Autres emplacements|T[âa]ches de gestion", t, re.I):
        return "explorateur"                 # une fenêtre de dossier XP (ex. « Ecm titanium 1.61 ») cache ECM
    if re.search(r"Alientech|ECM Titanium 1\.", t):
        return "principal"
    if any(re.fullmatch(r"\W*(start|d[ée]marrer)\W*", l["t"].strip(), re.I) for l in lignes) or \
            re.search(r"Recycle|Corbeille|S\w?ortcut", t, re.I) or icone_ecm(lignes):
        return "bureau"
    if re.search(r"Windows\s?XP|Copyright|Bienvenue|Welcome|Loading your|Chargement", t, re.I):
        return "demarrage"
    return "inconnu"


def _presse_papiers(texte):
    try:
        import win32clipboard
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(texte, win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        return True
    except Exception:  # noqa
        import subprocess
        try:
            subprocess.run(["powershell", "-NoProfile", "-Command", f"Set-Clipboard -Value '{texte}'"], timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return True
        except Exception:  # noqa
            return False


# Codes de touches d'un clavier US (jeu 1) : la VM est en QWERTY US alors que le PC est en AZERTY. En envoyant les
# codes physiques des touches US, le texte arrive juste dans la VM, sans souris ni presse-papiers.
_SC_US = {**{c: v for c, v in zip("1234567890", range(0x02, 0x0C))},
          **dict(zip("qwertyuiop", range(0x10, 0x1A))), **dict(zip("asdfghjkl", range(0x1E, 0x27))),
          **dict(zip("zxcvbnm", range(0x2C, 0x33))),
          ".": 0x34, "\\": 0x2B, " ": 0x39, "-": 0x0C, "/": 0x35, ";": 0x27, ",": 0x33, "'": 0x28}
_SC_US_MAJ = {":": 0x27, "_": 0x0C, "?": 0x35, "!": 0x02, "(": 0x0A, ")": 0x0B, "\"": 0x28}


def _taper_us(texte):
    import ctypes
    from ctypes import wintypes
    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    SCAN, UP = 0x0008, 0x0002

    def touche(sc, haut):
        i = INPUT(type=1)
        i.u.ki = KEYBDINPUT(0, sc, SCAN | (UP if haut else 0), 0, 0)
        ctypes.windll.user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT))
        time.sleep(0.03)

    for ch in texte:
        maj = ch.isupper() or ch in _SC_US_MAJ
        sc = _SC_US_MAJ.get(ch) or _SC_US.get(ch.lower())
        if not sc:
            continue
        if maj:
            touche(0x2A, False)
        touche(sc, False); touche(sc, True)
        if maj:
            touche(0x2A, True)
        time.sleep(0.04)


def _taper_chemin(e, lignes, forcer=False):
    """Tape le chemin de carto.bin dans « File name » au clavier (Alt+N place le curseur dans le champ), vérifie
    à l'écran puis Entrée. Aucun clic : les clics de la VM peuvent arriver décalés (pilote souris des VMware Tools)."""
    lab = e.cherche(r"File name|Nom du fichier\s*:", lignes)
    _taper_chemin.essais = getattr(_taper_chemin, "essais", 0) + 1
    z_ok = _taper_chemin.essais % 2 == 1 and not getattr(e, "vbox", None)
    chemin = chemins.carto_dans_vm() if z_ok else _reseau(e)
    e.touche("%n")
    time.sleep(0.4)
    e.touche("{END}+{HOME}{DELETE}")
    e.dans_vm()
    e.taper(chemin) if getattr(e, "vnc", False) else _taper_us(chemin)
    time.sleep(1.2)
    relu = e.lire()
    y = lab["y"] if lab else None
    champ = [l for l in relu if (y is None or abs(l["y"] - y) < 14) and
             re.search(r"M\w*G\w*\W+[cd]\W?[ao]rt\w?\W*\.?\s?b\w*n", l["t"].strip(), re.I)]
    if not champ and not forcer:
        e.touche("{END}+{HOME}{DELETE}")
        return False
    e.touche("{ENTER}")
    time.sleep(3)
    return True


def _coller_chemin(e, lignes):
    """Colle Z:\\MapGab\\carto.bin dans « File name » (le presse-papiers de Windows est partagé avec la VM)
    puis Entrée. Évite toute navigation dans les dossiers. Renvoie True si le chemin est bien apparu."""
    lab = e.cherche(r"File name|Nom du fichier\s*:", lignes)
    if not lab:
        return False
    typ = e.cherche(r"[TtF][ao]u?s les fichiers|All [Ff]iles|Files of type|Type de fichiers", lignes)
    combo = next((l for l in lignes if re.search(r"[TtF][ao]u?s les fichiers|All [Ff]iles", l["t"])), None)
    x = (combo["x"] + 40) if combo else (lab["x"] + (e.rect()[2] // 12))
    # Nom seul seulement si « Look in » (même ligne) montre le dossier MapGab — pas une autre fenêtre « MapGab »
    # ouverte derrière. Sinon chemin complet : Z:\MapGab (VMware Tools installées) ou chemin réseau, en alternance.
    look = e.cherche(r"Look in|Regarder dans", lignes)
    dans_mapgab = bool(look) and any(abs(l["y"] - look["y"]) < 10 and l["x"] > look["x"] and
                                     re.search(r"^\W*Map\s?Gab\W*$", l["t"]) for l in lignes)
    lettre = re.escape(chemins.lecteur_vm()[0])
    z_ok = any(re.search(r"vmware.?h\w*st.{0,6}\(?\s?" + lettre, l["t"], re.I) for l in lignes) and not getattr(e, "vbox", None)
    _coller_chemin.essais = getattr(_coller_chemin, "essais", 0) + 1
    if dans_mapgab and _coller_chemin.essais % 3 == 1:
        chemin = "carto.bin"
    elif z_ok and _coller_chemin.essais % 2 == 1:
        chemin = chemins.carto_dans_vm()
    else:
        chemin = _reseau(e)
    if not _presse_papiers(chemin):
        return False
    e.clic(x, lab["y"])
    e.clic(x, lab["y"])
    e.touche("{END}+{HOME}{DELETE}")           # vide le champ (Ctrl+A ne sélectionne rien sous Windows XP)
    e.touche("^v")
    time.sleep(1.2)
    relu = e.lire()
    # le champ doit contenir le chemin seul (pas « carto.binZ:\… » collé derrière un ancien texte)
    champ = [l for l in relu if abs(l["y"] - lab["y"]) < 14 and
             re.search(r"^\W*((Z\W{1,3}|\W{0,2}v\w*.{0,30})M\w*G\w*\W+)?[cd]\W?[ao]rt\w?\W*\.?\s?b\w*n\W*$", l["t"].strip(), re.I)]
    if not champ:
        e.touche("{END}+{HOME}{DELETE}")
        return False
    ok = e.cherche(r"^\W*(Open|Ouvrir)\W*$", relu, dernier=True)
    e.clic_texte(ok, dx=5) if ok else e.touche("{ENTER}")
    time.sleep(2)
    return True


def ecm_debug(e, nom):
    if getattr(e, "vnc", False):
        e.lire()
        e.debug(nom)
        return
    try:
        from .ocr import garder_debug
        e.lire()
        garder_debug(nom)
    except Exception:  # noqa
        pass


def _carto_visible(e, lignes):
    regard = e.cherche(r"Look in|Regarder dans", lignes)
    y_liste = regard["y"] + 12 if regard else 0
    lab = e.cherche(r"File name|Nom du fichier", lignes)
    y_fin = lab["y"] - 8 if lab else 10 ** 6
    return any(y_liste < l["y"] < y_fin and re.match(r"^\W*c\W?art\w?\W*(\.?\s?b\w*n)?\W*$", l["t"].strip(), re.I)
               for l in lignes)


def _ouvrir_element(e, item, lignes, dx=10):
    """Ouvre un dossier ou un fichier de la boîte : un clic pour le sélectionner, puis le bouton « Open ».
    Un double-clic qui arrive trop lentement dans la VM devient « renommer » (le nom passe en édition) : on l'évite."""
    e.clic_texte(item, dx=dx)
    time.sleep(0.8)
    ok = e.cherche(r"^\W*(Open|Ouvrir)\W*$", lignes, dernier=True)
    if not ok:                     # « Open » mal lu : il est au-dessus de « Cancel », sur la ligne de « File name »
        ca = e.cherche(r"^\W*(Cancel|Annuler)\W*$", lignes, dernier=True)
        fn = e.cherche(r"File name|Nom du fichier\s*:", lignes)
        if ca and fn:
            ok = {"x": ca["x"], "y": fn["y"], "t": "Open"}
    if ok:
        e.clic_texte(ok, dx=5)
    else:
        e.touche("{ENTER}")
    time.sleep(3)


def _ouvrir_au_clavier(e, item, dans_liste, lignes):
    """Ouvre un élément de la liste sans cliquer dessus (un clic sur un nom déjà sélectionné le met en « renommer ») :
    clic dans le vide de la liste, puis Début, Bas × rang, Entrée. Ces touches ne dépendent pas du clavier de la VM."""
    fn = e.cherche(r"File name|Nom du fichier\s*:", lignes)
    y_max = fn["y"] - 12 if fn else 10 ** 6
    ca = e.cherche(r"^\W*(Cancel|Annuler)\W*$", lignes, dernier=True)
    x_max = ca["x"] if ca else 10 ** 6                      # pas les icônes du bureau à droite de la boîte
    items = sorted((l for l in dans_liste if l["y"] < y_max and l["x"] < x_max), key=lambda l: l["y"])
    rangs = []                                              # une entrée par ligne de la liste
    for l in items:
        if not rangs or abs(l["y"] - rangs[-1]["y"]) > 6:
            rangs.append(l)
    # rang d'après la position (l'OCR peut sauter des noms) : 1re ligne ~30 px sous « Look in », ~17 px par ligne
    regard = e.cherche(r"Look in|Regarder dans", lignes)
    pas = 17.0
    ecarts = [b_["y"] - a_["y"] for a_, b_ in zip(rangs, rangs[1:]) if 10 <= b_["y"] - a_["y"] <= 24]
    if ecarts:
        pas = sorted(ecarts)[len(ecarts) // 2]
    y0 = (regard["y"] + 30) if regard else rangs[0]["y"]
    rang = max(0, int(round((item["y"] - y0) / pas)))
    vide = min(max(l["x"] for l in rangs) + 260, x_max - 40)   # à droite des noms : zone vide de la liste
    e.clic(vide, item["y"])
    time.sleep(0.6)
    e.touche("{HOME}" + "{DOWN}" * rang + "{ENTER}")
    time.sleep(3)
    return True


def _dans_dialogue(e, lignes, souche):
    """Boîte d'ouverture de fichier, à la souris seulement : Poste de travail → Z: (dossiers partagés) → MapGab →
    double-clic sur « carto ». Décide d'après le dossier affiché dans « Look in », pour ne jamais revenir en arrière."""
    regard = e.cherche(r"Look in|Regarder dans", lignes)
    if not regard:
        return None
    y_liste = regard["y"] + 12                              # tout ce qui est sous « Look in » = la liste
    x_liste = regard["x"] - 20                              # à droite du panneau de raccourcis (Desktop, My Computer…)
    dans_liste = [l for l in lignes if l["y"] > y_liste and l["x"] >= x_liste]
    ici = " ".join(l["t"] for l in lignes if abs(l["y"] - regard["y"]) < 10 and l["x"] > regard["x"])
    f = next((l for l in dans_liste if re.match(r"^\W*[cd]\W?[ao]rt\w?\b", l["t"].strip(), re.I)), None)
    if f:
        _ouvrir_au_clavier(e, f, dans_liste, lignes) or _ouvrir_element(e, f, lignes, dx=8)
        return "fichier"
    mapgab = r"(M\w{0,2}p\s?|^\W*\w?\s?)G[ae]b\W*$"     # « MapGab », ou « a Gab » quand le nom est surligné
    if re.search(mapgab, ici, re.I):                        # dans MapGab mais carto.bin pas lu : on tapera le nom
        return None
    if re.search(r"Shared|vmware|vboxsvr|\(Z", ici, re.I):           # dans Z: → ouvrir MapGab
        c = e.cherche(mapgab, dans_liste)
        if c:
            _ouvrir_au_clavier(e, c, dans_liste, lignes) or _ouvrir_element(e, c, lignes, dx=15)
            return "dossier"
        return "dossier"                                    # liste pas encore affichée : on relit
    c = e.cherche(r"Shared F\w*ders|vmware.?h\w*st|vboxsvr|\(Z\s*:?\s*\)", dans_liste)
    if c:
        _ouvrir_au_clavier(e, c, dans_liste, lignes) or _ouvrir_element(e, c, lignes, dx=15)
        return "dossier"
    if re.search(r"My Computer|Poste de travail", ici, re.I):
        return None                                         # Z: absent du poste de travail : on laisse le collage
    pc = [l for l in lignes if re.search(r"My Computer|Poste de travail", l["t"])]
    if pc:
        e.clic_texte(min(pc, key=lambda l: l["x"]), dx=10); time.sleep(4); return "poste"
    return None


def _parcourez(e, lignes, essai=0):
    """Position du bouton « Parcourez » du fichier d'origine. Lu à l'écran si possible ; sinon déduit de deux
    repères toujours lisibles (« Nom du fichier » et le bouton « Ouvrir » de la base de données), qui donnent
    l'échelle de l'affichage quelle que soit la taille de la fenêtre de la VM."""
    from .ocr import x_de
    # titres des deux blocs, en MAJUSCULES (ne pas confondre avec le menu « Modifier » ni « d'Origine » de la base)
    orig = next((l for l in sorted(lignes, key=lambda l: l["y"]) if re.search(r"d.?\s?ORIGINE", l["t"])), None)
    modif = next((l for l in sorted(lignes, key=lambda l: l["y"]) if re.search(r"MODIFI[ÉE]", l["t"])), None)

    def du_haut(motif):                                     # le plus haut = bloc du fichier d'ORIGINE
        tous = [l for l in lignes if re.search(motif, l["t"])]
        cands = [l for l in tous if (not orig or l["y"] > orig["y"] - 5) and (not modif or l["y"] < modif["y"] - 5)]
        if not cands and not orig and not modif:
            cands = tous
        return min(cands, key=lambda l: l["y"]) if cands else None   # jamais le bouton du fichier MODIFIÉ
    # l'OCR lit souvent « arcourez » (P collé au bord du bouton)
    pz = du_haut(r"[Pp]?arcour|ourez")
    if pz:
        return x_de(pz, r"[Pp]?arcour|ourez") + 12, pz["y"]
    # bouton « Modifier » juste en dessous, même colonne : on clique 21 px plus haut
    md = du_haut(r"^\W*M?odifier\W*$")
    if md and orig:
        return x_de(md, r"M?odifier") + 12, md["y"] - 21
    labs = sorted([l for l in lignes if re.search(r"N[ao]m du [Ff]ichier", l["t"])], key=lambda l: l["y"])
    ouvs = sorted([{**l, "x": __import__("mapgab.ocr", fromlist=["x_de"]).x_de(l, "Ouvrir")}
                   for l in lignes if re.search(r"Ouvrir", l["t"])], key=lambda l: l["y"])
    if not labs or not ouvs:
        return None
    lab, ouv = labs[0], ouvs[0]
    decal = (0, -35, 35, -70, 70)[essai % 5]
    return int(lab["x"] + 2.05 * (ouv["x"] - lab["x"]) + decal), lab["y"]


MARQUES = [(r"alfa", "ALFA ROMEO"), (r"lancia", "LANCIA"), (r"fiat", "FIAT"), (r"abarth", "ABARTH"),
           (r"\bvw\b|volkswagen|golf|polo|passat|touran|tiguan", "VOLKSWAGEN"), (r"audi", "AUDI"),
           (r"seat", "SEAT"), (r"skoda", "SKODA"), (r"bmw", "BMW"), (r"mercedes", "MERCEDES"), (r"peugeot", "PEUGEOT"),
           (r"citro", "CITROEN"), (r"renault", "RENAULT"), (r"opel", "OPEL"), (r"ford", "FORD")]


def indices(profil_nom="", famille="", cylindree=None, puissance=None):
    """Ce que MapGab sait du véhicule, pour la recherche manuelle d'ECM (Marque / Modèle) et le choix du driver."""
    t = profil_nom or ""
    marque = next((m for r_, m in MARQUES if re.search(r_, t, re.I)), None)
    modele = None
    m = re.search(r"\b(?:alfa(?:\s*romeo)?|lancia|fiat|vw|volkswagen|audi|seat|skoda|bmw|peugeot|citro\w*|renault|opel|ford)"
                  r"\s+([A-Za-z0-9]+)", t, re.I)
    if m:
        modele = m.group(1).upper()
    elif re.search(r"golf|polo|passat|delta", t, re.I):
        modele = re.search(r"golf|polo|passat|delta", t, re.I).group().upper()
    if not famille:
        f = re.search(r"(EDC1[67]\w*|MED\w+|ME7\.\w+|SID\w+|PCR\w+|MJD\w+|DCM\w+)", t, re.I)
        famille = f.group(1) if f else ""
    if not puissance:
        pw = re.search(r"(\d{2,3})\s*(?:ch|cv|hp)\b", t, re.I)
        puissance = int(pw.group(1)) if pw else None
    cyl = int(round(cylindree / 100.0) * 100) if cylindree else None
    return {"marque": marque, "modele": modele, "famille": (famille or "").upper(), "cylindree": cyl,
            "puissance": puissance}


def _coche(ligne, e=None):
    """La case à gauche du texte est-elle cochée ? (pixels sombres ou verts dans la case)"""
    if getattr(e, "vnc", False):
        return e.pixel_coche(int(ligne["x"]) - 12, int(ligne["y"])) >= 6
    try:
        from PIL import ImageGrab
        x, y = int(ligne["x"]) - 12, int(ligne["y"])
        im = ImageGrab.grab(bbox=(x - 5, y - 5, x + 5, y + 5)).convert("RGB")
        fonces = sum(1 for p in im.getdata() if sum(p) < 330 or (p[1] > p[0] + 40 and p[1] > p[2] + 40))
        return fonces >= 6
    except Exception:  # noqa
        return False


ALIAS_MARQUE = {"VOLKSWAGEN": ["VOLKSWAGEN", "VW"], "MERCEDES": ["MERCEDES", "MERCEDES-BENZ", "MERCEDES BENZ"],
                "CITROEN": ["CITROEN", "CITROËN"], "ALFA ROMEO": ["ALFA ROMEO", "ALFA"]}


def _choisir_liste(e, label, valeurs, log, prefixe=False):
    """Combo à droite du libellé : on l'ouvre, on lit la liste, on clique la valeur (exacte ; sinon, si prefixe,
    la seule option qui commence par elle, ex. « GOLF » → « GOLF VI »). Rien de sûr : on referme sans choisir."""
    lignes = e.lire()
    lab = e.cherche(label, lignes)
    if not lab:
        return False
    e.clic(lab["x"] + 150, lab["y"])
    time.sleep(1.2)
    lignes = [l for l in e.lire() if l["y"] > lab["y"] + 6 and l["x"] > lab["x"] + 40]
    opt = None
    for v in valeurs:
        opt = next((l for l in lignes if re.fullmatch(r"\W*" + re.escape(v) + r"\W*", l["t"].strip(), re.I)), None)
        if opt:
            break
    if not opt and prefixe:
        cand = [l for v in valeurs for l in lignes if re.match(r"\W*" + re.escape(v) + r"\b", l["t"].strip(), re.I)]
        opt = cand[0] if len(cand) == 1 else None
    if not opt:
        e.touche("{ESC}")
        log(f"ECM : « {valeurs[0]} » pas trouvé dans la liste ({label.strip('^$W*').replace(chr(92), '')})")
        return False
    e.clic_texte(opt, dx=8)
    time.sleep(0.8)
    return True


RANG_DRIVER = re.compile(r"^\W*([A-Z]\d{3}[_\-]?\w{3,4})\b")


def _bons(rangs, ind):
    fam = re.sub(r"\W", "", (ind or {}).get("famille") or "").upper()
    return [l for l in rangs if not fam or fam in re.sub(r"\W", "", l["t"].upper())]


def _lancer_recherche(e, log, ind, rapide):
    """« Lancer la recherche » avec ou sans « Rechercher entre les drivers déjà disponibles ». La recherche dans
    toute la base est longue : au-delà de 2 min, « Abandonner recherche » et on garde ce qui est déjà listé."""
    lignes = e.lire()
    dispo = e.cherche(r"Rechercher entre les drivers", lignes)
    if dispo and _coche(dispo, e) != rapide:
        e.clic(dispo["x"] - 12, dispo["y"])
        time.sleep(0.8)
    lanc = e.cherche(r"Lancer la recherche", e.lire())
    if not lanc:
        log("ECM : bouton « Lancer la recherche » introuvable")
        return []
    e.clic_texte(lanc, dx=20)
    quoi = "parmi les drivers déjà sur le PC" if rapide else "dans toute la base d'ECM (2 min au plus)"
    log(f"ECM : recherche {ind['marque']} {ind.get('modele') or ''} {quoi}…")
    t0, rangs, dernier_msg = time.time(), [], 0
    limite = 45 if rapide else 120
    while time.time() - t0 < limite:
        time.sleep(2)
        lignes = e.lire()
        rangs = [l for l in lignes if RANG_DRIVER.match(l["t"].strip()) and re.search(r"[A-Z]{3,}", l["t"][6:])]
        abandon = e.cherche(r"Abandonner", lignes)
        en_cours = re.search(r"en cours", " ".join(l["t"] for l in lignes))
        if rangs and not en_cours and time.time() - t0 > 4:
            break
        if time.time() - dernier_msg > 20:
            dernier_msg = time.time()
            log(f"ECM : recherche en cours, {len(rangs)} driver(s) listé(s), {int(time.time() - t0)} s")
    else:
        ab = e.cherche(r"Abandonner", e.lire())
        if ab:
            e.clic_texte(ab, dx=10)
            time.sleep(2)
            log("ECM : recherche trop longue, arrêtée : on garde les drivers déjà listés")
        rangs = [l for l in e.lire() if RANG_DRIVER.match(l["t"].strip()) and re.search(r"[A-Z]{3,}", l["t"][6:])]
    log(f"ECM : {len(rangs)} driver(s) trouvé(s), dont {len(_bons(rangs, ind))} de la même famille")
    return rangs


def _recherche_manuelle(e, ind, log):
    """« Aucun driver compatible » : recherche par Marque / Modèle (comme on le ferait à la main), puis choix du
    driver le plus proche (même famille de calculateur, même cylindrée, même puissance). Renvoie son nom ou None."""
    if not ind or not ind.get("marque"):
        log("ECM : marque du véhicule inconnue, pas de recherche manuelle")
        return None
    lignes = e.lire()
    ok = e.cherche(r"^\W*OK\W*$", lignes)           # message « aucun driver » éventuel
    if ok:
        e.clic_texte(ok, dx=5)
        time.sleep(1)
        lignes = e.lire()
    rm = e.cherche(r"Recherche manuelle", lignes)
    if not rm:                                  # l'OCR coupe souvent la ligne : « manuelle (ne tient pas compte… »
        m2 = e.cherche(r"manuelle\s*\(|ne tient pas compte", lignes)
        if m2:
            rm = {**m2, "x": max(0, m2["x"] - 75)}  # la case est devant « Recherche »
    if not rm:
        log("ECM : case « Recherche manuelle » introuvable")
        return None
    if not _coche(rm, e):
        e.clic(rm["x"] - 12, rm["y"])
        time.sleep(1)
    onglet = e.cherche(r"Fabricant et Mod", e.lire())
    if onglet:
        e.clic_texte(onglet, dx=10)
        time.sleep(0.6)
    if not _choisir_liste(e, r"^\W*Marque\W*$", ALIAS_MARQUE.get(ind["marque"], [ind["marque"]]), log):
        return None
    if ind.get("modele"):                       # modèle introuvable : on cherche sur toute la marque
        _choisir_liste(e, r"^\W*Mod[èe]le\W*$", [ind["modele"]], log, prefixe=True)
    rangs = _lancer_recherche(e, log, ind, rapide=True)          # 1) drivers déjà sur le PC : quelques secondes
    if not _bons(rangs, ind):
        rangs = _lancer_recherche(e, log, ind, rapide=False) or rangs   # 2) toute la base d'ECM, 2 min au plus
    if not _bons(rangs, ind) and ind.get("modele"):              # 3) toute la marque (sans le modèle)
        log(f"ECM : rien d'exact pour {ind['marque']} {ind['modele']}, recherche sur toute la marque…")
        _choisir_liste(e, r"^\W*Mod[èe]le\W*$", ["(tous)", "Tous", "(all)", "*"], log, prefixe=True)
        rangs = _lancer_recherche(e, log, ind, rapide=False) or rangs
    if not _bons(rangs, ind):                                    # 4) onglet « Boitier » : même calculateur, autre marque
        calc = ((ind.get("calculateurs") or [""])[0] or ind.get("famille") or "").strip()
        ong = e.cherche(r"^\W*Bo[iî]tier\W*$", e.lire())
        if calc and ong:
            log(f"ECM : recherche par calculateur {calc} (toutes marques)…")
            e.clic_texte(ong, dx=10)
            time.sleep(0.8)
            if _choisir_liste(e, r"^\W*Bo[iî]tier\W*$", [calc, calc[:7], calc[:5]], log, prefixe=True):
                rangs = _lancer_recherche(e, log, ind, rapide=False) or rangs
    if not rangs:
        log("ECM : la recherche manuelle ne donne aucun driver, même voisin")
        return None
    calc = re.sub(r"\W", "", ((ind.get("calculateurs") or [""])[0] or "")).upper()
    fam = re.sub(r"\W", "", ind.get("famille") or "").upper()
    cyl, pw = ind.get("cylindree"), ind.get("puissance")
    marque = (ind.get("marque") or "").upper()

    def score(l):
        t = re.sub(r"\s+", " ", l["t"].upper())
        c = re.sub(r"\W", "", t)
        sc = 0
        if calc and calc in c:
            sc += 8                                  # même calculateur exact (EDC16C39)
        elif calc and calc[:7] in c:
            sc += 4                                  # même génération (EDC16C3x)
        elif fam and fam in c:
            sc += 3                                  # même famille (EDC16)
        if marque and marque.split()[0] in t:
            sc += 2
        if cyl and str(cyl) in t:
            sc += 3
        if pw and re.search(rf"\b{pw}\s*C[VH]", t):
            sc += 3
        if ind.get("modele") and re.search(rf"\b{re.escape(ind['modele'])}\b", t):
            sc += 1
        return sc
    best = max(rangs, key=score)
    proche = "même calculateur" if score(best) >= 8 else ("calculateur proche" if score(best) >= 3 else "voisin éloigné")
    log(f"ECM : meilleur driver parmi {len(rangs)} : {proche} (à confirmer, adresses à vérifier)")
    nom = RANG_DRIVER.match(best["t"].strip()).group(1)
    e.clic_texte(best, dx=6)
    time.sleep(0.8)
    acc = e.cherche(r"Accepter driver", e.lire())
    if not acc:
        log("ECM : bouton « Accepter driver » introuvable")
        return None
    e.clic_texte(acc, dx=10)
    log(f"ECM : driver voisin {nom} choisi ({best['t'].strip()[:90]}). Logiciel différent : adresses à vérifier")
    time.sleep(3)
    return nom


def _croix_fenetre(e, titre):
    """Bouton rouge « fermer » (X) au bout de la barre de titre, cherché dans l'image (XP Luna)."""
    img = getattr(e, "img", None)
    if img is None or not titre:
        return None
    rgb = img.convert("RGB")
    y = titre["y"]
    rouge = [x for x in range(titre["x"], img.width) if (lambda p: p[0] > 170 and p[1] < 110 and p[2] < 110)(rgb.getpixel((x, y)))]
    if not rouge:
        return None
    # premier bloc rouge continu après le titre (le X de cette fenêtre, pas celui d'une autre)
    fin = rouge[0]
    for x in rouge[1:]:
        if x - fin > 3:
            break
        fin = x
    return (rouge[0] + fin) // 2, y


def _quitter_ecm(e):
    """Fin d'analyse : ferme ECM proprement (éditeur, boîtes, puis ECM), en répondant NON à toute question
    (rien n'est jamais enregistré). Limité à ~20 s, sans erreur possible."""
    try:
        fin = time.time() + 20
        while time.time() < fin:
            lignes = e.lire()
            texte = " ".join(x["t"] for x in lignes)
            oui = e.cherche(OUI, lignes)        # un bouton Oui n'existe que dans une question
            non = oui and next((x for x in lignes if re.match(r"^\W*(No|Non)\W*$", x["t"], re.I)
                                and abs(x["y"] - oui["y"]) < 12), None)
            if non and re.search(r"enregistr\w*\s+(ce|le|les|la)|sauv|save", texte, re.I):
                e.clic_texte(non, dx=5)         # enregistrer ? NON : rien n'est jamais écrit
                time.sleep(1)
                continue
            if oui:
                e.clic_texte(oui, dx=5)         # « quitter ECM ? » : oui
                time.sleep(1.5)
                continue
            msg = next((l for l in lignes if re.search(r"flash drive not detected", l["t"], re.I)), None)
            if msg:                              # boîte d'ECM Titanium Upgrade : titre puis OK sous le message
                titre = e.cherche(r"Upgrade Program", lignes)
                if titre:
                    e.clic_texte(titre, dx=10)
                ok = e.cherche(r"^\W*OK\W*$", lignes, dernier=True)
                e.clic_texte(ok, dx=3) if ok else e.clic(msg["x"] + 63, msg["y"] + 45)   # début du message → bouton OK
                time.sleep(1.5)
                continue
            if _annuler_arret_xp(e, lignes):
                continue
            etat = _etat(e, lignes)
            if etat in ("bureau",):
                return
            # JAMAIS de touche sans avoir d'abord cliqué la barre de titre d'une fenêtre d'ECM : Alt+F4 envoyé au
            # bureau de XP ouvre « Arrêter l'ordinateur » (la VM s'était éteinte ainsi)
            titre = e.cherche(TITRES_ECM, lignes)
            if not titre:
                return                           # rien d'ECM à l'écran : rien à fermer
            e.clic_texte(titre, dx=40)
            time.sleep(0.4)
            e.touche("{ESC}" if etat in ("dialogue_fichier", "parcourir_bdd", "recherche_driver") else "%{F4}")
            time.sleep(1.5)
    except BaseException:  # noqa
        pass


TITRES_ECM = r"Alientech|ECM Titanium 1\.\d+\s*-|Parcourir Base|Recherche Driver|S[ée]lection EPROM|(?:É|E|)diter table"
ARRET_XP = r"Turn off computer|Arr[êe]ter l.ordinateur|Log Off Windows|Fermer la session|Shut Down Windows"


def _annuler_arret_xp(e, lignes):
    """Boîte « Arrêter l'ordinateur » / « Fermer la session » de XP ouverte par erreur : Annuler, jamais Entrée."""
    if not e.cherche(ARRET_XP, lignes):
        return False
    an = e.cherche(r"^\W*(Cancel|Annuler)\W*$", lignes)
    if an:
        e.clic_texte(an, dx=5)
    else:
        e.touche("{ESC}")
    time.sleep(1.5)
    return True


def _fermer_ecm(e, titre):
    """Ferme ECM même figé : Alt+F4, sinon la croix de la fenêtre puis « Terminer maintenant » de Windows XP."""
    if not titre:
        return False
    e.clic_texte(titre, dx=40)               # la fenêtre d'ECM d'abord au premier plan (jamais Alt+F4 au bureau)
    time.sleep(0.4)
    e.touche("%{F4}")
    time.sleep(3)
    lignes = e.lire()
    oui = e.cherche(OUI, lignes)
    if oui:
        e.clic_texte(oui, dx=5)
    if e.attendre(r"Alientech|ECM Titanium 1\.", 8, absent=True):
        return True
    x = _croix_fenetre(e, e.cherche(r"Alientech|ECM Titanium 1\.", e.lire()) or titre)
    if x:
        e.clic(*x)
    fin = time.time() + 40
    while time.time() < fin:                 # programme qui ne répond pas : « Terminer maintenant » / « End Now »
        lignes = e.lire()
        tm = e.cherche(r"Terminer maintenant|End Now", lignes)
        if tm:
            e.clic_texte(tm, dx=10)
            time.sleep(3)
        if not e.cherche(r"Alientech|ECM Titanium 1\.", e.lire()):
            return True
        time.sleep(2)
    return False


SANS_MEMOIRE = True     # chaque carto : ECM relancé à neuf, sa base d'originaux enregistrés n'est jamais utilisée


def _session_neuve(e, log):
    """Avant chaque carto : tout ce qui reste d'ECM dans la VM (fenêtres, boîtes, éditeur, Upgrade) est refermé,
    pour que la lecture parte d'un ECM qui vient d'être lancé, sans rien de la carto précédente."""
    _fermer_messages(e)
    lignes = e.lire()
    if _annuler_arret_xp(e, lignes):
        lignes = e.lire()
    if _etat(e, lignes) in ("bureau", "demarrage") and not e.cherche(r"flash drive not detected", lignes):
        return
    log("ECM : session précédente refermée, ECM repart à neuf pour cette carto")
    _quitter_ecm(e)
    lignes = e.lire()
    titre = e.cherche(TITRES_ECM, lignes)
    if titre:
        _fermer_ecm(e, titre)


def _analyser(e, nom, log, prog, ind=None):
    """Automate : lit l'écran, reconnaît l'état d'ECM et fait l'action suivante, jusqu'à la liste des cartes.
    Quel que soit l'état de départ (bureau, erreur XP, boîte de dialogue restée ouverte, carte ouverte…)."""
    e.fen.set_focus()
    souche = Path(nom).stem.lower()
    choisi, accepte, demande_parcourez, essais_lancement, inconnus = False, False, 0, 0, 0
    essais_coller, sans_icone, boucles_dialogue, essais_taper = 0, 0, 0, 0
    manuelle, voisin = False, None             # recherche manuelle par marque / modèle, driver voisin choisi
    vide_depuis, relances = None, 0          # fenêtre principale revenue sans fichier chargé : on relance, pas d'attente sans fin
    upgrade = 0                              # essais pour refermer la boîte d'ECM Titanium Upgrade
    manque_acc = 0                           # lectures sans le bouton « Accepter fichier d'origine »
    base_refusee, fermetures_bdd = False, 0  # base d'ECM (originaux déjà enregistrés) jamais utilisée
    relance_ecm = False                      # ECM resté ouvert dans la VM mise en veille : on le relance une fois
    if SANS_MEMOIRE:
        _session_neuve(e, log)
        relance_ecm = True                   # déjà fait ici
    from .attente import Delai
    d_total = Delai(540, 1500)               # 9 min utiles : les coupures d'image de la VM ne comptent pas (25 min au plus)
    while d_total.reste():
        lignes = e.lire()
        etat = _etat(e, lignes)
        inconnus = inconnus + 1 if etat == "inconnu" else 0
        if inconnus and inconnus % 15 == 0:      # écran non reconnu depuis un moment : on réveille la VM
            x, y, w, h = e.rect()
            e.clic(x + w // 2, y + h // 2)
            e.touche("{ESC}")
        if etat == "erreur_xp":
            _fermer_messages(e, lignes)
        elif etat == "arret_xp":
            _annuler_arret_xp(e, lignes)
        elif etat == "editeur":
            t = e.cherche(r"(?:É|E|)diter table|table\s*:", lignes)
            if t:
                e.clic_texte(t, dx=40)          # éditeur au premier plan avant Alt+F4
                time.sleep(0.3)
                e.touche("%{F4}")
        elif etat == "msg_effacer":
            oui = e.cherche(OUI, lignes)
            e.clic_texte(oui, dx=5) if oui else e.touche("{ENTER}")
        elif etat == "msg_enregistrer":         # MapGab n'ajoute rien à la base d'ECM : Non
            non = e.cherche(r"^\W*(Non|No)\W*$", lignes, dernier=True)
            e.clic_texte(non, dx=3) if non else e.touche("n")
            time.sleep(2)
        elif etat == "info_driver":
            ok = e.cherche(r"^\W*OK\W*$", lignes, dernier=True)
            e.clic_texte(ok, dx=3) if ok else e.touche("{ENTER}")
            time.sleep(2)
        elif etat == "msg_upgrade":
            # boîte d'un AUTRE programme (ECM Titanium Upgrade) : Entrée seul n'y arrive pas (pas le focus).
            # On clique d'abord son titre, puis OK (lu, ou sous le message), puis Alt+F4 en dernier recours.
            upgrade += 1
            if upgrade == 1:
                log("ECM : boîte « flash drive not detected » refermée (OK)")
            ok = e.cherche(r"^\W*OK\W*$", lignes, dernier=True)
            msg = next((l for l in lignes if re.search(r"flash drive not detected|non d[ée]tect", l["t"], re.I)), None)
            titre = e.cherche(r"Upgrade Program", lignes)
            if titre:
                e.clic_texte(titre, dx=10)
            if ok:
                e.clic_texte(ok, dx=3)
            elif msg and upgrade % 3 != 0:
                e.clic(msg["x"] + 63, msg["y"] + 45)   # début du message → bouton OK
            elif titre:                         # touches seulement si sa barre de titre vient d'être cliquée
                e.touche("%{F4}" if upgrade % 3 == 0 else "{ENTER}")
            time.sleep(1.5)
            if upgrade > 8:
                raise EtapeRatee("boîte « flash drive not detected » impossible à refermer")
        elif etat == "msg_deja":
            # original déjà dans la base d'ECM : NON, on ne s'en sert pas. Chaque carto est lue comme si ECM la
            # découvrait (session neuve) : driver reconnu d'après le fichier lui-même.
            non = e.cherche(r"^\W*(Non|No)\W*$", lignes, dernier=True)
            e.clic_texte(non, dx=3) if non else e.touche("n")
            if not base_refusee:
                log("ECM : original déjà dans la base d'ECM : non utilisé, identification depuis le fichier")
            base_refusee = True
            time.sleep(2)
        elif etat == "parcourir_bdd" and SANS_MEMOIRE:
            # fenêtre « Parcourir Base de Données » : mémoire d'ECM, jamais utilisée. Fermée par sa croix.
            fermetures_bdd += 1
            if fermetures_bdd > 4:
                raise EtapeRatee("fenêtre « Parcourir Base de Données » d'ECM impossible à refermer")
            titre = e.cherche(r"Parcourir Base", lignes)
            x = _croix_fenetre(e, titre) if titre else None
            if x:
                e.clic(*x)
            elif titre:
                e.clic_texte(titre, dx=40)
                time.sleep(0.3)
                e.touche("%{F4}")
            time.sleep(2)
        elif etat == "parcourir_bdd":
            rang = next((l for l in lignes if re.search(r"\d{4}-\d{2}-\d{2}", l["t"])), None)
            if rang:
                e.clic_texte(rang, dx=5)
            acc = e.cherche(r"cepter fichier|Accepter|cepter\s*f", lignes)
            if not acc:
                # bouton mal lu (souvent coupé « ccepter fichier d'Origin ») : il est en bas à droite, sur la ligne
                # de « Supprimer le fichier », sous la colonne « Dernière modification »
                sup = e.cherche(r"Supprimer le fichier", lignes)
                der = e.cherche(r"Derni.re modif", lignes)
                manque_acc += 1
                if sup and der and manque_acc >= 2:
                    acc = {**sup, "x": der["x"] + 100}
                else:
                    if manque_acc > 4:
                        raise EtapeRatee("bouton « Accepter fichier d'origine » introuvable")
                    _souris_ailleurs(e)
                    time.sleep(1)
                    continue
            e.clic_texte(acc, dx=10)
            accepte = True
        elif etat == "recherche_driver":
            if re.search(r"nouvelle version de ce driver|vouloir le t[ée]l[ée]charger|voulez.vous le t[ée]l[ée]charger",
                         " ".join(l["t"] for l in lignes), re.I):
                # « une nouvelle version de ce driver existe : la télécharger ? » → Non : le driver présent suffit
                # pour relever les cartes, et rien n'est téléchargé sans l'accord de l'utilisateur
                non = e.cherche(r"^\W*(No|Non)\W*$", lignes)
                e.clic_texte(non, dx=5) if non else e.touche("n")
                log("ECM : nouvelle version du driver proposée par ECM : non téléchargée, driver actuel utilisé")
                time.sleep(2)
                continue
            if not choisi:                      # fenêtre restée d'une autre utilisation (pas notre fichier) : on la ferme
                so = e.cherche(r"^\W*Sortie\W*$", lignes)
                e.clic_texte(so, dx=5) if so else e.touche("{ESC}")
                time.sleep(2)
                continue
            if re.search(r"en cours", " ".join(l["t"] for l in lignes)):
                log("ECM : recherche du driver dans la base d'ECM…")
                if not e.attendre(r"Recherche dans la Base de Donn[ée]es en cours", 120, absent=True):
                    ab = e.cherche(r"Abandonner", e.lire())
                    if ab:
                        e.clic_texte(ab, dx=10)
                        log("ECM : recherche automatique trop longue (2 min), arrêtée")
                continue
            if accepte and voisin:              # message après « Accepter driver » (driver d'un autre logiciel) : Oui
                oui = e.cherche(OUI, lignes) or e.cherche(r"^\W*OK\W*$", lignes)
                if oui:
                    e.clic_texte(oui, dx=5)
                else:                           # ECM charge le driver : on attend sans recliquer
                    time.sleep(2)
                continue
            if e.cherche(r"Aucun driver compatible", lignes) or (manuelle and not voisin):
                if not manuelle:
                    log("ECM : aucun driver compatible en recherche automatique, recherche par marque et modèle…")
                    manuelle = True
                    voisin = _recherche_manuelle(e, ind, log)
                    if voisin:
                        accepte = True
                        continue
                so = e.cherche(r"Sortie", lignes)
                if so:
                    e.clic_texte(so, dx=5)
                log("ECM : aucun driver compatible pour ce fichier")
                return []
            # plusieurs drivers proposés : le plus sûr d'après le fichier (calculateur, marque, modèle, cylindrée,
            # puissance), pas forcément le premier
            choix = _meilleur_driver(lignes, ind)
            rang = choix[0] if choix else None
            if choix and choix[3] > 1:
                log(f"ECM : {choix[3]} drivers proposés, choisi le plus proche du fichier : « {choix[1][:90]} »"
                    + (" (à égalité avec un autre : ordre d'ECM gardé, à vérifier)" if choix[4] else ""))
            # nom du driver (« D571_513 », lu « DS71_S13 ») : 1re ligne sous l'en-tête « Nom » du résultat
            rang = rang or next((l for l in lignes if re.match(r"^[A-Z][A-Z0-9]\d{2,}[_\-]?\w*$", l["t"].strip())), None)
            nom_col = e.cherche(r"^\W*Nom\W*$", lignes)
            if not rang and nom_col:
                sous = sorted([l for l in lignes if abs(l["x"] - nom_col["x"]) < 40 and 8 < l["y"] - nom_col["y"] < 40],
                              key=lambda l: l["y"])
                rang = sous[0] if sous else None
            autre = _autre_calculateur(lignes, (ind or {}).get("calculateurs"))
            if autre and not voisin:
                so = e.cherche(r"^\W*Sortie\W*$", lignes)
                e.clic_texte(so, dx=5) if so else e.touche("{ESC}")
                raise EtapeRatee(f"ECM a reconnu un autre calculateur ({autre[0]}) que celui du fichier ouvert dans MapGab "
                                 f"({autre[1]}) : relevé refusé pour ne pas croiser deux fichiers différents")
            if rang:
                e.clic_texte(rang, dx=5)
                _souris_ailleurs(e)
                time.sleep(0.8)
                lignes = e.lire()               # bouton grisé tant qu'aucun driver n'est sélectionné : relu après le clic
            acc = e.cherche(r"cepter\s*driver|epter\s*driver|Accepter", lignes)
            if not acc:
                tel = e.cherche(r"T[ée]l[ée]charger\s*driver", lignes)
                so = e.cherche(r"^\W*Sortie\W*$", lignes)
                mo = e.cherche(r"Modifier\s*driver", lignes)
                if tel:                         # bouton mal lu : juste à droite de « Télécharger driver »
                    acc = {**tel, "x": tel["x"] + 165}
                elif so:                        # sinon juste au-dessus de « Sortie » (même bord droit de la fenêtre)
                    acc = {**so, "x": so["x"] - 62, "y": (mo["y"] if mo else so["y"] - 46)}
                elif mo:                        # ou sur la ligne de « Modifier driver », côté droit
                    acc = {**mo, "x": mo["x"] + 643}
                if acc:
                    log("ECM : bouton « Accepter driver » mal lu, cliqué d'après sa place")
            if not acc:
                raise EtapeRatee("bouton « Accepter driver » introuvable")
            e.clic_texte(acc, dx=10)
            accepte = True
        elif etat == "dialogue_fichier":
            if choisi:
                # le fichier vient d'être choisi : on laisse à la boîte le temps de se fermer avant de conclure
                if e.attendre(r"S[ée]lection EPROM|Look in|Regarder dans", 20, absent=True):
                    continue
                boucles_dialogue += 1
                ecm_debug(e, f"ecm_dialogue_{boucles_dialogue}")
                if boucles_dialogue >= 3:
                    raise EtapeRatee("ECM n'accepte pas le fichier : la boîte « Sélection EPROM d'Origine » reste ouverte")
                e.touche("{ENTER}")             # « Open » peut ne pas avoir été pris : on valide une fois
                time.sleep(3)
                if e.attendre(r"S[ée]lection EPROM|Look in|Regarder dans", 15, absent=True):
                    continue
                e.touche("{ESC}")                # Annuler au clavier (un clic décalé ne ferait que biper)
                choisi = False
            else:
                # D'abord à la souris (Z: → MapGab → carto.bin) : fiable, sans clavier ni presse-papiers, dont la
                # synchronisation avec la VM n'est pas garantie (un ancien « carto.bin » restait collé).
                essais_taper += 1
                if essais_taper <= 4 and _taper_chemin(e, lignes, forcer=essais_taper == 4):
                    choisi = True
                    log("ECM : chemin du fichier tapé dans ECM Titanium")
                    continue
                r = _dans_dialogue(e, lignes, souche)
                if r == "fichier":
                    choisi = True
                    log("ECM : fichier chargé dans ECM Titanium")
                elif r is None and essais_coller < 2 and (essais_coller := essais_coller + 1) and _coller_chemin(e, lignes):
                    choisi = True
                    log("ECM : fichier chargé dans ECM Titanium (chemin collé)")
        elif etat == "principal":
            charge = any(re.search(r"carto\.?bin", l["t"], re.I) for l in lignes)
            items = [l for l in lignes if ITEM.match(l["t"].strip())]
            if choisi and (charge or accepte) and items:
                time.sleep(2)
                cartes = _lire_cartes(e, log, prog)
                for c in cartes:
                    if voisin:
                        c["voisin"] = voisin
                return cartes
            if choisi and charge and e.cherche(r"Aucun driver", lignes):
                return []
            if not choisi and not essais_lancement and not relance_ecm and not charge:
                # ECM était déjà ouvert à la reprise de la VM : sa boîte « Parcourez » reste alors bloquée (lecteur
                # réseau de l'ancienne session). On le ferme et on le relance depuis le bureau, une seule fois.
                relance_ecm = True
                titre = e.cherche(r"Alientech|ECM Titanium 1\.", lignes)
                if titre:
                    e.clic_texte(titre, dx=40)
                    time.sleep(0.5)
                log("ECM : ECM était resté ouvert dans la VM, relancé pour repartir proprement")
                _fermer_ecm(e, titre)
                continue
            if not choisi:
                if demande_parcourez >= 8:
                    raise EtapeRatee("la boîte d'ouverture de fichier d'ECM ne s'ouvre pas")
                pos = _parcourez(e, lignes, demande_parcourez)
                if pos:
                    e.clic(*pos)
                    demande_parcourez += 1
                    # XP peut mettre près d'une minute à afficher la boîte (lecteur réseau Z:) : on ne reclique pas avant
                    e.attendre(r"Look in|Regarder dans|S[ée]lection EPROM|effac[ée]es|continuez|Files of type", 75)
            # fichier choisi mais rien de chargé (champ « Nom du fichier » vide, pas de recherche en cours) :
            # la boîte s'est refermée sans prendre le fichier. Après 25 s on recommence par « Parcourez » (2 fois au plus).
            if choisi and not charge and not accepte and not re.search(r"en cours|Recherche", " ".join(l["t"] for l in lignes)):
                vide_depuis = vide_depuis or time.time()
                if time.time() - vide_depuis > 25:
                    relances += 1
                    ecm_debug(e, f"ecm_non_charge_{relances}")
                    if relances > 2:
                        raise EtapeRatee("ECM n'a pas pris le fichier (boîte d'ouverture refermée sans fichier, 3 essais)")
                    log(f"ECM : le fichier n'a pas été pris, nouvel essai ({relances}/2)…")
                    choisi, essais_coller, boucles_dialogue, demande_parcourez, vide_depuis, essais_taper = False, 0, 0, 0, None, 0
                    continue
            else:
                vide_depuis = None
        elif etat == "mauvais_fichier":
            an = e.cherche(r"^\W*(Cancel|Annuler)\W*$", lignes)
            e.clic_texte(an, dx=5) if an else e.touche("{ESC}")
            time.sleep(1.5)
            continue
        elif etat == "explorateur":              # dossier ouvert par erreur : on le referme (Alt+F4 sur ce dossier)
            ad = e.cherche(r"^\W*(Address|Adresse)\W*$", lignes) or e.cherche(r"Other Places|Autres emplacements", lignes)
            if ad:
                e.clic_texte(ad, dx=5)
                time.sleep(0.5)
                e.touche("%{F4}")
                log("ECM : fenêtre de dossier refermée")
                time.sleep(2)
            continue
        elif etat == "demarrage":                # Windows XP démarre ou reprend : on patiente
            time.sleep(5)
            continue
        elif etat == "bureau":
            # le raccourci « Shortcut to Titanium » (icône rouge), jamais le dossier « Ecm titanium 1.61 »
            dossiers = [l for l in lignes if re.search(r"^\W*1[\.,]6\d", l["t"]) or re.search(r"titanium\s*1[\.,]6", l["t"], re.I)]
            def pas_dossier(l):
                return not any(abs(d["x"] - l["x"]) < 40 and 0 <= d["y"] - l["y"] < 30 for d in dossiers) and \
                    not re.search(r"1[\.,]6\d", l["t"])
            icone = icone_ecm(lignes, e) or e.cherche(r"^\W*Titanium\W*$", lignes) or \
                e.cherche(r"^\W*Ecm\s?[Tt]itanium\W*$", [l for l in lignes if l["y"] < e.rect()[1] + e.rect()[3] * 0.9
                                                          and pas_dossier(l)])
            if not icone:                       # bureau encore en train de s'afficher : on attend
                sans_icone += 1
                if sans_icone > 40:
                    raise EtapeRatee("raccourci ECM Titanium introuvable sur le bureau de la VM")
                time.sleep(3)
                continue
            if essais_lancement >= 3:
                raise EtapeRatee("ECM Titanium ne s'est pas ouvert")
            essais_lancement += 1
            log("ECM : lancement d'ECM Titanium dans la VM…")
            dy = 25 if re.search(r"ortcut", icone["t"], re.I) else 35
            _ouvrir_icone(e, icone["x"] + 20, icone["y"] - dy, essais_lancement)
            if e.attendre(r"Alientech|Parcourez", 90) and re.search(r"ortcut", icone["t"], re.I):
                try:                             # position retenue : elle servira si le nom est illisible un jour
                    r = reglages()
                    r["icone"] = [int(icone["x"]), int(icone["y"]), *map(int, e.rect()[2:])]
                    sauver_reglages(r)
                except Exception:  # noqa
                    pass
        time.sleep(1.5)
    p = d_total.passe() - d_total.utile()
    raise EtapeRatee("ECM ne répond pas comme prévu (9 min dépassées" + (f", sans compter {p / 60:.0f} min de coupures d'image"
                                                                       if p >= 60 else "") + ")")
