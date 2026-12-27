"""Fausse interface ELM327 en Bluetooth avec une fausse voiture : sert à mesurer et vérifier la liaison sans voiture.
Les délais sont ceux d'une interface Bluetooth ordinaire ; « echelle » les réduit pour les examens automatiques."""
import re
import threading
import time


class FauxPort:
    echelle = 1.0
    bus = "can"                       # can | kwp
    modules = {"10": 5, "20": 5, "58": 4}
    defauts = {"10": [(0x02, 0x37, 0x60)], "20": [(0x50, 0x31, 0x60)], "58": []}
    journal = []
    refus = 0

    def __init__(self, port, bauds=0, timeout=0.1, write_timeout=2):
        self.timeout, self.is_open, self.tampon, self.ligne = timeout, True, [], b""
        self.proto, self.cible, self.ouverts, self.vu = "0", "10", {}, 0.0
        self.v = threading.Lock()
        type(self).journal = []

    # --- côté port série ---
    def _pret(self):
        t = time.time()
        return b"".join(o for q, o in self.tampon if q <= t)

    @property
    def in_waiting(self):
        return len(self._pret())

    def read(self, n=1):
        fin, out = time.time() + self.timeout, b""
        while True:
            t = time.time()
            reste = []
            for q, o in self.tampon:
                if q <= t and len(out) < n:
                    out += o[:n - len(out)] if len(out) + len(o) > n else o
                    if len(o) > n - 0 and False:
                        reste.append((q, o))
                else:
                    reste.append((q, o))
            self.tampon = reste
            if len(out) >= n or time.time() >= fin:
                return out
            time.sleep(0.002)

    def reset_input_buffer(self):
        self.tampon = []

    def close(self):
        self.is_open = False

    def write(self, b):
        cmd = b.decode().strip().upper()
        rep, delai = self._repond(cmd)
        type(self).journal.append(cmd)
        t = time.time() + delai * self.echelle
        for c in (rep + "\r\r>").encode():
            self.tampon.append((t, bytes([c])))

    # --- côté interface et voiture ---
    def _session(self, a):
        return time.time() - self.ouverts.get(a, 0) < 5.0 * self.echelle

    def _repond(self, c):
        if c in ("ATZ", "ATWS"):
            return "ELM327 v2.2", 0.9 if c == "ATZ" else 0.25
        if c.startswith("AT"):
            if m := re.match(r"ATSP(A?)(\w)$", c):
                self.proto, self.init = (m[2] if not (m[1] and m[2] == "0") else "0"), False
            if m := re.match(r"ATSH81(\w\w)", c):
                self.cible, self.init = m[1], False
            if c == "ATPC":
                self.init = False
            return {"ATI": "ELM327 v2.2", "ATDPN": "A6" if self.bus == "can" else "A5"}.get(c, "OK"), 0.045
        if self.bus == "rien":
            return "UNABLE TO CONNECT", 2.0
        if self.bus == "can" and self.cible and self.proto in ("4", "5"):
            return "BUS INIT: ...ERROR", 0.6 if self.proto == "5" else 2.9        # ligne K muette sur une voiture en CAN
        if self.bus == "can":
            d = 0.07
            if not getattr(self, "init", False):
                self.init, d = True, 0.25 if self.proto == "6" else 2.6          # recherche automatique du protocole
            return self._obd(c, d)
        if c == "0100" and not self.init:
            return "UNABLE TO CONNECT", 4.0                                        # calculateur Fiat : ne parle pas l'OBD standard
        return self._kwp(c)

    def _obd(self, c, d):
        lst = self.defauts["10"]
        if c == "0100":
            return "41 00 BE 3F A8 13", d
        if c == "0902":
            return "014\r0: 49 02 01 56 46 33\r1: 36 44 52 48 52 48 32\r2: 31 32 33 34 35 36 37", d + 0.1
        if c == "03":
            return "43 %02X " % len(lst) + " ".join(f"{a:02X} {b:02X}" for a, b, _ in lst), d
        if c in ("07", "0A"):
            return "NO DATA", d + 0.3
        if c == "04":
            if self.refus:
                return f"7F 04 {self.refus:02X}", d
            type(self).defauts = {**self.defauts, "10": []}
            return "44", d + 0.1
        if c.startswith("01"):
            return f"41 {c[2:4]} 50 50 50 50", d
        return "NO DATA", d + 0.3

    def _kwp(self, c):
        a, d = self.cible, 0.09
        if not getattr(self, "init", False):
            if a not in self.modules or int(self.proto or 0) != self.modules[a] or self._session(a):
                return "BUS INIT: ...ERROR", 0.6 if self.proto == "5" else 2.9
            self.init, d = True, 0.4 if self.proto == "5" else 2.6
        self.ouverts[a] = time.time() + d * self.echelle
        if c == "82":
            self.ouverts[a], self.init = 0, False
            return "C2", d
        if c.startswith("1A"):
            return f"5A {c[2:]} 30 32 38 31 30 31 35 32 32 38", d
        if c == "1800FF00":
            return "58 %02X " % len(self.defauts[a]) + " ".join("%02X %02X %02X" % x for x in self.defauts[a]), d
        if c == "14FF00":
            type(self).defauts = {**self.defauts, a: []}
            return "54 FF 00", d + 0.1
        if c.startswith("21"):
            return f"61 {c[2:4]} 10 20 30 40 50 60", d
        return "7E" if c == "3E" else "7F 21 12", d
