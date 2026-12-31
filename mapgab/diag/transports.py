"""Liaisons avec l'adaptateur OBD sur le téléphone : Bluetooth, Bluetooth basse consommation, Wi-Fi et câble USB.

Sur le PC, tout passe par un port série (pyserial) et rien ne change. Sur Android, il n'y a pas de port série : la partie
Java de l'appli (Adaptateurs) ouvre la liaison, et cet objet lui donne les mêmes gestes qu'un port série."""
import json
import re
import time

VITESSES_USB = (38400, 115200, 9600, 500000, 57600, 230400)      # réglages d'usine des câbles ELM327, OBDLink et clones


def _java():
    from java import jclass                                      # fourni par Chaquopy, seulement sur Android
    return jclass("fr.mapgab.mobile.Adaptateurs")


class Prise:
    """Même usage que serial.Serial pour elm.py."""

    def __init__(self, lien, attente=0.05):
        self.lien, self.attente = lien, attente

    @property
    def is_open(self):
        return bool(self.lien.estOuvert())

    @property
    def in_waiting(self):
        return int(self.lien.disponible())

    def reset_input_buffer(self):
        self.lien.vider()

    def write(self, b):
        self.lien.ecrire(bytes(b))
        return len(b)

    def read(self, n=1):
        return bytes(self.lien.lire(int(n), int(self.attente * 1000)))

    def close(self):
        self.lien.fermer()


def _repond(prise, delai=0.8):
    """L'adaptateur renvoie-t-il son invite « > » à cette vitesse ?"""
    for cmd in (b"\r", b"ATI\r"):                                # le premier retour termine une commande restée en plan
        prise.reset_input_buffer()
        prise.write(cmd)
        fin, t = time.time() + delai, b""
        while time.time() < fin and b">" not in t:
            t += prise.read(256)
    return b">" in t and bool(re.search(rb"[A-Z0-9]{3}", t))


def ouvrir(port):
    a = _java()
    if not port.startswith("usb:"):
        return Prise(a.ouvrir(port, 38400))
    for v in VITESSES_USB:
        p = Prise(a.ouvrir(port, v))
        try:
            if _repond(p):
                return p
        except Exception:  # noqa — vitesse suivante
            pass
        p.close()
        time.sleep(0.1)
    raise OSError("le câble USB est branché, mais l'adaptateur ne répond pas")


def _ports(texte):
    out = []
    for p in json.loads(str(texte)):
        out.append({"port": p["port"], "description": f"{p['description']} — {p['type']}", "bluetooth": p["bluetooth"], "douteux": not p["sur"]})
    return out


def lister():
    return _ports(_java().lister())


def chercher(secondes=8):
    return _ports(_java().chercher(int(secondes)))


def probleme():
    return str(_java().probleme())
