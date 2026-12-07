"""État des machines virtuelles pour les voyants de MapGab (vert = active, orange = en veille, rouge = éteinte),
mise en veille / arrêt à la demande, et lecture de l'écran d'une VM active pour l'assistant IA (sans aucun clic)."""
import threading
import time
from pathlib import Path

_CACHE = {"t": 0.0, "r": None}
_VERROU = threading.Lock()


def _machines():
    """[(id, nom, vmx)] des VM VMware connues de MapGab."""
    from . import vmwinols, ecm
    out = []
    try:
        m = vmwinols.vm() or {}
        if m.get("type") != "virtualbox":
            out.append(("winols", "VM WinOLS", vmwinols.vmx()))
    except Exception:  # noqa
        pass
    try:
        out.append(("ecm", "VM ECM Titanium", ecm.trouver_vmx()))
    except Exception:  # noqa
        pass
    return out


def etat(force=False):
    """[{id, nom, etat: active|veille|eteinte|absente}] ; vmrun interrogé au plus toutes les 5 s."""
    from . import vmwinols
    with _VERROU:
        if not force and _CACHE["r"] is not None and time.time() - _CACHE["t"] < 5:
            return _CACHE["r"]
        c, liste = vmwinols._vmrun("list", delai=30)
        liste = (liste or "").lower()
        r = []
        for i, nom, vmx in _machines():
            if not vmx or not Path(vmx).exists():
                r.append({"id": i, "nom": nom, "etat": "absente"})
                continue
            if Path(vmx).name.lower() in liste:
                e = "active"
            elif any(Path(vmx).parent.glob("*.vmss")):
                e = "veille"
            else:
                e = "eteinte"
            r.append({"id": i, "nom": nom, "etat": e})
        _CACHE.update(t=time.time(), r=r)
        return r


def _vmx(i):
    return next((v for k, _, v in _machines() if k == i), None)


def veille(i, log=print):
    from . import vmwinols, ecm
    x = _vmx(i)
    if not x:
        return False
    if i == "winols":
        ok = vmwinols.veille(log)
    else:
        ok = ecm.fermer_vm(log, x)
    _CACHE["r"] = None
    return ok


def eteindre(i, log=print):
    from . import vmwinols
    x = _vmx(i)
    if not x:
        return False
    if i == "winols":
        ok = vmwinols.arreter_propre(log)
    else:
        # VM ECM (disque normal) : arrêt propre de Windows d'abord, arrêt direct seulement en dernier recours
        allumee = lambda: Path(x).name.lower() in (vmwinols._vmrun("list", delai=30)[1] or "").lower()
        if any(Path(x).parent.glob("*.vmss")) and not allumee():
            vmwinols._vmrun("start", x, "nogui", delai=240)          # en veille : reprise puis arrêt
            time.sleep(15)
        vmwinols._vmrun("stop", x, "soft", delai=180)
        fin = time.time() + 90
        while time.time() < fin and allumee():
            time.sleep(3)
        if allumee():
            vmwinols._vmrun("stop", x, "hard", delai=120)
            time.sleep(5)
        ok = not allumee()
        if ok:
            log("VM ECM Titanium : éteinte")
    _CACHE["r"] = None
    return ok


def lire_ecran(i):
    """Textes visibles à l'écran d'une VM ACTIVE (lecture seule : aucun clic, aucune touche). Pour l'assistant IA."""
    from . import vmwinols, ecm, ocr
    from .vnc import Vnc
    e = next((x for x in etat(force=True) if x["id"] == i), None)
    if not e:
        return {"erreur": f"VM inconnue : {i} (choix : winols, ecm)"}
    if e["etat"] != "active":
        return {"erreur": f"{e['nom']} est {e['etat']} : rien à lire. Elle doit être allumée."}
    try:
        if i == "winols":
            port = vmwinols.vnc_vmware()
            v = Vnc("127.0.0.1", port, vmwinols.reglages().get("vnc_mdp", vmwinols.VNC_MDP))
        else:
            port, _ = ecm._vnc_vmx(_vmx(i))
            v = Vnc("127.0.0.1", port, "")
        img = v.capture()
        try:
            v.fermer()
        except Exception:  # noqa
            pass
    except Exception as ex:  # noqa
        return {"erreur": f"écran de {e['nom']} illisible ({ex})"}
    lignes = ocr.lire_image(img)
    lignes.sort(key=lambda l: (l["y"] // 12, l["x"]))
    return {"vm": e["nom"], "ecran": f"{img.width}×{img.height}",
            "textes": [l["t"] for l in lignes if len(l["t"].strip()) > 1][:150]}
