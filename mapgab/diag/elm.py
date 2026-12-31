"""Couche INTERFACE : dialogue avec l'adaptateur ELM327 / vLinker (commandes AT + envoi de trames hexadécimales).
Ne connaît aucun service constructeur. Repris de l'architecture AlfaLog (Elm327 / BtTransport)."""
import re
import threading
import time

from .. import MOBILE
from . import transports

try:
    import serial
    import serial.tools.list_ports
except ImportError:   # pyserial absent : seul le mode démo fonctionne
    serial = None


def lister_ports():
    if MOBILE:
        return transports.lister()
    if serial is None:
        return []
    out = []
    for p in serial.tools.list_ports.comports():
        desc = f"{p.device} — {p.description or ''}".strip(" —")
        bt = "bluetooth" in (p.description or "").lower() or "bthenum" in (p.hwid or "").lower()
        out.append({"port": p.device, "description": desc, "bluetooth": bt})
    return out


class ErreurElm(Exception):
    pass


class EnPause(ErreurElm):
    """La liaison est réservée à une lecture ou un effacement des défauts : le direct attend son tour."""


class Elm:
    def __init__(self, port, bauds=38400, delai=3.0, log=None):
        self.port, self.bauds, self.delai = port, bauds, delai
        self.log = log or (lambda *a: None)
        self.ser = None
        self.verrou = threading.Lock()
        self.version = ""
        self.protocole = ""
        self.reserve = None                     # fil (thread) qui passe devant le direct
        self.derniere = 0.0                     # heure du dernier échange avec la voiture

    # ------------------------------------------------------------------
    def ouvrir(self):
        if MOBILE:
            try:
                self.ser = transports.ouvrir(self.port)
            except Exception as e:  # noqa — erreurs Java comprises
                raise ErreurElm(f"Connexion impossible : {str(e).split('Exception: ')[-1]}. Vérifie que l'adaptateur est branché, "
                                "contact mis, et qu'aucune autre appli ne l'utilise.")
            self.preparer()
            self.log(f"Adaptateur : {self.version}")
            return self.version
        if serial is None:
            raise ErreurElm("Module pyserial absent (relance installer.bat)")
        try:
            self.ser = serial.Serial(self.port, self.bauds, timeout=0.05, write_timeout=2)
        except serial.SerialException as e:
            raise ErreurElm(f"Impossible d'ouvrir {self.port} : {e}. Un autre logiciel (MultiECUScan, AlfaOBD…) l'utilise peut-être.")
        time.sleep(0.05)
        self.preparer()
        self.log(f"Interface : {self.version} sur {self.port}")
        return self.version

    def preparer(self):
        """Interface remise dans son état de départ (aussi entre deux façons de parler à la voiture)."""
        # ATWS = remise à zéro complète sans le test des voyants (bien plus court que ATZ) ; ATZ en secours
        if not any(re.search(r"ELM|OBD|STN|V\d\.\d", l, re.I) for l in self.at("ATWS", delai=1.5)):
            self.at("ATZ", delai=3)
        for c in ("ATE0", "ATL0", "ATS1", "ATH0", "ATAT1"):
            self.at(c)
        self.version = " ".join(self.at("ATI")) or "?"

    def fermer(self):
        try:
            if self.ser:
                self.ser.close()
        finally:
            self.ser = None

    @property
    def ouvert(self):
        return self.ser is not None and self.ser.is_open

    # ------------------------------------------------------------------
    def _brut(self, cmd, delai=None):
        if not self.ouvert:
            raise ErreurElm("Interface non connectée")
        if self.reserve and self.reserve != threading.get_ident():
            raise EnPause("lecture des défauts en cours")
        with self.verrou:
            self.ser.reset_input_buffer()
            self.ser.write((cmd + "\r").encode("ascii"))
            fin = time.time() + (delai or self.delai)
            tampon = b""
            while time.time() < fin:
                b = self.ser.read(self.ser.in_waiting or 1)      # dès que ça arrive, sans attendre 256 octets
                if b:
                    tampon += b
                    if b">" in b:
                        break
            texte = tampon.decode("ascii", "ignore").replace(">", "")
            lignes = [l.strip() for l in re.split(r"[\r\n]+", texte) if l.strip() and l.strip() != cmd]
            return lignes

    def at(self, cmd, delai=None):
        """Commande destinée à l'INTERFACE (jamais transmise au véhicule)."""
        return self._brut(cmd, delai)

    def envoyer(self, hexa, delai=None):
        """Trame destinée au VÉHICULE. Renvoie une liste de réponses (listes d'octets)."""
        lignes = self._brut(hexa.replace(" ", ""), delai)
        self.derniere = time.time()
        erreurs = [l for l in lignes if any(k in l.upper() for k in ("NO DATA", "UNABLE", "ERROR", "STOPPED", "?", "BUS INIT", "CAN ERROR"))]
        lignes = [l for l in lignes if l not in erreurs and not l.upper().startswith("SEARCHING")]
        if not lignes and erreurs:
            raise ErreurElm(erreurs[0])
        return _decoder_lignes(lignes)


def _decoder_lignes(lignes):
    """Gère les réponses simples et multi-trames ISO-TP (« 0: … 1: … »)."""
    rep, multi = [], {}
    for l in lignes:
        m = re.match(r"^([0-9A-F]):\s*(.*)$", l, re.I)
        if m:
            multi[int(m.group(1), 16)] = m.group(2)
            continue
        if re.fullmatch(r"[0-9A-F]{3}", l, re.I):     # longueur annoncée (ISO-TP)
            continue
        h = re.sub(r"[^0-9A-Fa-f]", "", l)
        if len(h) >= 2 and len(h) % 2 == 0:
            rep.append(list(bytes.fromhex(h)))
    if multi:
        h = re.sub(r"[^0-9A-Fa-f]", "", "".join(multi[k] for k in sorted(multi)))
        rep.insert(0, list(bytes.fromhex(h[: len(h) // 2 * 2])))
    return rep
