"""Client VNC minimal (protocole RFB 3.8) : MapGab voit l'écran de la VM WinOLS et y clique / tape,
sans dépendre de la fenêtre VMware, du focus ni de la disposition du clavier.

Serveur : TightVNC Server installé dans la VM (service Windows, port 5900, mot de passe dans les réglages).
Aucune dépendance : DES (authentification VNC) est codé ici.
"""
import socket
import struct
import time

# ---------------------------------------------------------------- DES (authentification VNC uniquement)
_PC1 = [57, 49, 41, 33, 25, 17, 9, 1, 58, 50, 42, 34, 26, 18, 10, 2, 59, 51, 43, 35, 27, 19, 11, 3, 60, 52, 44, 36,
        63, 55, 47, 39, 31, 23, 15, 7, 62, 54, 46, 38, 30, 22, 14, 6, 61, 53, 45, 37, 29, 21, 13, 5, 28, 20, 12, 4]
_PC2 = [14, 17, 11, 24, 1, 5, 3, 28, 15, 6, 21, 10, 23, 19, 12, 4, 26, 8, 16, 7, 27, 20, 13, 2,
        41, 52, 31, 37, 47, 55, 30, 40, 51, 45, 33, 48, 44, 49, 39, 56, 34, 53, 46, 42, 50, 36, 29, 32]
_ROT = [1, 1, 2, 2, 2, 2, 2, 2, 1, 2, 2, 2, 2, 2, 2, 1]
_IP = [58, 50, 42, 34, 26, 18, 10, 2, 60, 52, 44, 36, 28, 20, 12, 4, 62, 54, 46, 38, 30, 22, 14, 6,
       64, 56, 48, 40, 32, 24, 16, 8, 57, 49, 41, 33, 25, 17, 9, 1, 59, 51, 43, 35, 27, 19, 11, 3,
       61, 53, 45, 37, 29, 21, 13, 5, 63, 55, 47, 39, 31, 23, 15, 7]
_FP = [40, 8, 48, 16, 56, 24, 64, 32, 39, 7, 47, 15, 55, 23, 63, 31, 38, 6, 46, 14, 54, 22, 62, 30,
       37, 5, 45, 13, 53, 21, 61, 29, 36, 4, 44, 12, 52, 20, 60, 28, 35, 3, 43, 11, 51, 19, 59, 27,
       34, 2, 42, 10, 50, 18, 58, 26, 33, 1, 41, 9, 49, 17, 57, 25]
_E = [32, 1, 2, 3, 4, 5, 4, 5, 6, 7, 8, 9, 8, 9, 10, 11, 12, 13, 12, 13, 14, 15, 16, 17,
      16, 17, 18, 19, 20, 21, 20, 21, 22, 23, 24, 25, 24, 25, 26, 27, 28, 29, 28, 29, 30, 31, 32, 1]
_P = [16, 7, 20, 21, 29, 12, 28, 17, 1, 15, 23, 26, 5, 18, 31, 10, 2, 8, 24, 14, 32, 27, 3, 9, 19, 13, 30, 6, 22, 11, 4, 25]
_S = [
    [14, 4, 13, 1, 2, 15, 11, 8, 3, 10, 6, 12, 5, 9, 0, 7, 0, 15, 7, 4, 14, 2, 13, 1, 10, 6, 12, 11, 9, 5, 3, 8,
     4, 1, 14, 8, 13, 6, 2, 11, 15, 12, 9, 7, 3, 10, 5, 0, 15, 12, 8, 2, 4, 9, 1, 7, 5, 11, 3, 14, 10, 0, 6, 13],
    [15, 1, 8, 14, 6, 11, 3, 4, 9, 7, 2, 13, 12, 0, 5, 10, 3, 13, 4, 7, 15, 2, 8, 14, 12, 0, 1, 10, 6, 9, 11, 5,
     0, 14, 7, 11, 10, 4, 13, 1, 5, 8, 12, 6, 9, 3, 2, 15, 13, 8, 10, 1, 3, 15, 4, 2, 11, 6, 7, 12, 0, 5, 14, 9],
    [10, 0, 9, 14, 6, 3, 15, 5, 1, 13, 12, 7, 11, 4, 2, 8, 13, 7, 0, 9, 3, 4, 6, 10, 2, 8, 5, 14, 12, 11, 15, 1,
     13, 6, 4, 9, 8, 15, 3, 0, 11, 1, 2, 12, 5, 10, 14, 7, 1, 10, 13, 0, 6, 9, 8, 7, 4, 15, 14, 3, 11, 5, 2, 12],
    [7, 13, 14, 3, 0, 6, 9, 10, 1, 2, 8, 5, 11, 12, 4, 15, 13, 8, 11, 5, 6, 15, 0, 3, 4, 7, 2, 12, 1, 10, 14, 9,
     10, 6, 9, 0, 12, 11, 7, 13, 15, 1, 3, 14, 5, 2, 8, 4, 3, 15, 0, 6, 10, 1, 13, 8, 9, 4, 5, 11, 12, 7, 2, 14],
    [2, 12, 4, 1, 7, 10, 11, 6, 8, 5, 3, 15, 13, 0, 14, 9, 14, 11, 2, 12, 4, 7, 13, 1, 5, 0, 15, 10, 3, 9, 8, 6,
     4, 2, 1, 11, 10, 13, 7, 8, 15, 9, 12, 5, 6, 3, 0, 14, 11, 8, 12, 7, 1, 14, 2, 13, 6, 15, 0, 9, 10, 4, 5, 3],
    [12, 1, 10, 15, 9, 2, 6, 8, 0, 13, 3, 4, 14, 7, 5, 11, 10, 15, 4, 2, 7, 12, 9, 5, 6, 1, 13, 14, 0, 11, 3, 8,
     9, 14, 15, 5, 2, 8, 12, 3, 7, 0, 4, 10, 1, 13, 11, 6, 4, 3, 2, 12, 9, 5, 15, 10, 11, 14, 1, 7, 6, 0, 8, 13],
    [4, 11, 2, 14, 15, 0, 8, 13, 3, 12, 9, 7, 5, 10, 6, 1, 13, 0, 11, 7, 4, 9, 1, 10, 14, 3, 5, 12, 2, 15, 8, 6,
     1, 4, 11, 13, 12, 3, 7, 14, 10, 15, 6, 8, 0, 5, 9, 2, 6, 11, 13, 8, 1, 4, 10, 7, 9, 5, 0, 15, 14, 2, 3, 12],
    [13, 2, 8, 4, 6, 15, 11, 1, 10, 9, 3, 14, 5, 0, 12, 7, 1, 15, 13, 8, 10, 3, 7, 4, 12, 5, 6, 11, 0, 14, 9, 2,
     7, 11, 4, 1, 9, 12, 14, 2, 0, 6, 10, 13, 15, 3, 5, 8, 2, 1, 14, 7, 4, 10, 8, 13, 15, 12, 9, 0, 3, 5, 6, 11]]


def _perm(v, table, n):
    r = 0
    for p in table:
        r = (r << 1) | ((v >> (n - p)) & 1)
    return r


def _des_bloc(cle, bloc):
    k = _perm(int.from_bytes(cle, "big"), _PC1, 64)
    c, d = k >> 28, k & 0xFFFFFFF
    sous = []
    for r in _ROT:
        c = ((c << r) | (c >> (28 - r))) & 0xFFFFFFF
        d = ((d << r) | (d >> (28 - r))) & 0xFFFFFFF
        sous.append(_perm((c << 28) | d, _PC2, 56))
    v = _perm(int.from_bytes(bloc, "big"), _IP, 64)
    g, dr = v >> 32, v & 0xFFFFFFFF
    for sk in sous:
        x = _perm(dr, _E, 32) ^ sk
        s = 0
        for i in range(8):
            six = (x >> (42 - 6 * i)) & 0x3F
            s = (s << 4) | _S[i][(((six & 0x20) >> 4) | (six & 1)) * 16 + ((six >> 1) & 0xF)]
        g, dr = dr, g ^ _perm(s, _P, 32)
    return _perm((dr << 32) | g, _FP, 64).to_bytes(8, "big")


def _cle_vnc(mdp):
    b = (mdp.encode("latin-1") + b"\0" * 8)[:8]
    return bytes(int(f"{x:08b}"[::-1], 2) for x in b)       # VNC : bits de chaque octet inversés


def reponse_vnc(mdp, defi):
    k = _cle_vnc(mdp)
    return _des_bloc(k, defi[:8]) + _des_bloc(k, defi[8:16])


# ---------------------------------------------------------------- touches (keysyms X11)
TOUCHES = {"enter": 0xFF0D, "return": 0xFF0D, "esc": 0xFF1B, "escape": 0xFF1B, "tab": 0xFF09, "backspace": 0xFF08,
           "delete": 0xFFFF, "home": 0xFF50, "left": 0xFF51, "up": 0xFF52, "right": 0xFF53, "down": 0xFF54,
           "pgup": 0xFF55, "pgdn": 0xFF56, "end": 0xFF57, "insert": 0xFF63, "f1": 0xFFBE, "f2": 0xFFBF, "f3": 0xFFC0,
           "f4": 0xFFC1, "f5": 0xFFC2, "f6": 0xFFC3, "f10": 0xFFC7, "f12": 0xFFC9, "ctrl": 0xFFE3, "shift": 0xFFE1,
           "alt": 0xFFE9, "win": 0xFFEB, "space": 0x20, "menu": 0xFF67}


def _keysym(c):
    if len(c) == 1:
        o = ord(c)
        return o if o < 0x100 else 0x01000000 | o
    return TOUCHES[c.lower()]


# Clavier AZERTY dans la VM alors que VMware traduit les touches VNC en QWERTY : pour obtenir un caractère,
# on envoie la touche QWERTY située au même endroit (ex. « a » -> touche Q).
_US_MAJ = dict(zip("1234567890-=[];'\\,./`", "!@#$%^&*()_+{}:\"|<>?~"))
_AZ = {}
for _us, (_bas, _haut) in {"1": "&1", "2": "é2", "3": "\"3", "4": "'4", "5": "(5", "6": "-6", "7": "è7", "8": "_8",
                           "9": "ç9", "0": "à0", "-": ")°", "=": "=+", "q": "aA", "w": "zZ", "a": "qQ", "z": "wW",
                           ";": "mM", "'": "ù%", "\\": "*µ", "m": ",?", ",": ";.", ".": ":/", "/": "!§",
                           "[": "^¨", "]": "$£"}.items():
    _AZ.setdefault(_bas, (_us, False, False)); _AZ.setdefault(_haut, (_us, True, False))
for _l in "ertyuiopsdfghjklxcvbn":
    _AZ[_l] = (_l, False, False); _AZ[_l.upper()] = (_l, True, False)
for _us, _c in {"2": "~", "3": "#", "4": "{", "5": "[", "6": "|", "7": "`", "8": "\\", "9": "^", "0": "@",
                "-": "]", "=": "}"}.items():
    _AZ[_c] = (_us, False, True)
_AZ[" "] = (" ", False, False)


# Cas inverse (constaté sur la VM WinOLS) : VMware traduit les touches VNC avec une table FRANÇAISE alors que
# Windows dans la VM est en clavier ANGLAIS. Pour obtenir un caractère US, on envoie le caractère AZERTY
# situé sur la même touche physique.
_TOUCHES_US_AZ = [  # (us, us_maj, az, az_maj)
    ("1", "!", "&", "1"), ("2", "@", "é", "2"), ("3", "#", '"', "3"), ("4", "$", "'", "4"), ("5", "%", "(", "5"),
    ("6", "^", "-", "6"), ("7", "&", "è", "7"), ("8", "*", "_", "8"), ("9", "(", "ç", "9"), ("0", ")", "à", "0"),
    ("-", "_", ")", "°"), ("=", "+", "=", "+"), ("q", "Q", "a", "A"), ("w", "W", "z", "Z"), ("a", "A", "q", "Q"),
    ("z", "Z", "w", "W"), (";", ":", "m", "M"), ("'", '"', "ù", "%"), ("m", "M", ",", "?"), (",", "<", ";", "."),
    (".", ">", ":", "/"), ("/", "?", "!", "§"), ("]", "}", "$", "£"), ("\\", "|", "*", "µ")]
_US_VIA_FR = {}
for _u, _U, _z, _Z in _TOUCHES_US_AZ:
    _US_VIA_FR[_u] = _z
    _US_VIA_FR[_U] = _Z


class ErreurVnc(Exception):
    pass


class Vnc:
    def __init__(self, hote, port=5900, mdp="", delai=15):
        self.args, self.delai = (hote, port, mdp, delai), delai
        self.s = socket.create_connection((hote, port), timeout=delai)
        self.s.settimeout(delai)
        v = self._lire(12)
        if not v.startswith(b"RFB "):
            raise ErreurVnc(f"pas un serveur VNC ({v!r})")
        try:
            mineure = int(v[8:11])
        except ValueError:
            mineure = 8
        self.version = v.decode("latin-1").strip()
        if mineure >= 7:                                   # RFB 3.7 / 3.8 : liste des sécurités proposées
            self.s.sendall(b"RFB 003.008\n" if mineure >= 8 else b"RFB 003.007\n")
            n = self._lire(1)[0]
            if n == 0:
                raise ErreurVnc("refus du serveur VNC : " + self._raison())
            types = self._lire(n)
            if 2 in types:
                if not mdp:
                    raise ErreurVnc("mot de passe VNC demandé")
                self.s.sendall(b"\x02")
                self.s.sendall(reponse_vnc(mdp, self._lire(16)))
            elif 1 in types:
                self.s.sendall(b"\x01")
                if mineure < 8:
                    types = None
            else:
                raise ErreurVnc(f"authentification VNC non gérée {list(types)}")
            if types is not None and self._resultat_auth() != 0:
                raise ErreurVnc("mot de passe VNC refusé" + (" : " + self._raison() if mineure >= 8 else ""))
        else:                                              # RFB 3.3 : le serveur impose la sécurité
            self.s.sendall(b"RFB 003.003\n")
            t = struct.unpack(">I", self._lire(4))[0]
            if t == 0:
                raise ErreurVnc("refus du serveur VNC : " + self._raison())
            if t == 2:
                if not mdp:
                    raise ErreurVnc("mot de passe VNC demandé")
                self.s.sendall(reponse_vnc(mdp, self._lire(16)))
                if self._resultat_auth() != 0:
                    raise ErreurVnc("mot de passe VNC refusé")
        self.s.sendall(b"\x01")                            # session partagée
        self.w, self.h = struct.unpack(">HH", self._lire(4))
        self._lire(16)
        self._lire(struct.unpack(">I", self._lire(4))[0])  # nom du bureau
        # 32 bits/pixel, BGRX little-endian
        self.s.sendall(struct.pack(">BxxxBBBBHHHBBBxxx", 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))
        self.s.sendall(struct.pack(">BxH", 2, 2) + struct.pack(">ii", 0, -223))     # Raw + DesktopSize
        self.ecran = bytearray(self.w * self.h * 4)
        self.souris = (0, 0)

    def _resultat_auth(self):
        """VMware coupe la connexion au lieu de répondre « refusé » : c'est aussi un mot de passe refusé."""
        try:
            return struct.unpack(">I", self._lire(4))[0]
        except (ErreurVnc, OSError):
            raise ErreurVnc("mot de passe VNC refusé (connexion coupée par le serveur)")

    def _lire(self, n):
        b = bytearray()
        while len(b) < n:
            c = self.s.recv(n - len(b))
            if not c:
                raise ErreurVnc("connexion VNC fermée")
            b += c
        return bytes(b)

    def _raison(self):
        try:
            return self._lire(struct.unpack(">I", self._lire(4))[0]).decode("latin-1")
        except Exception:  # noqa
            return ""

    def fermer(self):
        try:
            self.s.close()
        except Exception:  # noqa
            pass

    # ---- écran
    def _recevoir_maj(self, delai):
        """Lit les messages du serveur jusqu'à une mise à jour d'écran complète."""
        self.s.settimeout(delai)
        try:
            while True:
                t = self._lire(1)[0]
                if t == 0:
                    self._lire(1)
                    redim = False
                    for _ in range(struct.unpack(">H", self._lire(2))[0]):
                        x, y, w, h, enc = struct.unpack(">HHHHi", self._lire(12))
                        if enc == 0:
                            data = self._lire(w * h * 4)
                            for r in range(h):
                                o = ((y + r) * self.w + x) * 4
                                self.ecran[o:o + w * 4] = data[r * w * 4:(r + 1) * w * 4]
                        elif enc == 1:                     # CopyRect
                            sx, sy = struct.unpack(">HH", self._lire(4))
                            src = bytes(self.ecran)
                            for r in range(h):
                                o, so = ((y + r) * self.w + x) * 4, ((sy + r) * self.w + sx) * 4
                                self.ecran[o:o + w * 4] = src[so:so + w * 4]
                        elif enc == -223:                  # nouvelle taille d'écran
                            self.w, self.h = w, h
                            self.ecran = bytearray(w * h * 4)
                            redim = True
                        else:
                            raise ErreurVnc(f"encodage VNC inattendu ({enc})")
                    if redim:
                        self.s.sendall(struct.pack(">BBHHHH", 3, 0, 0, 0, self.w, self.h))
                        continue
                    return
                elif t == 2:                               # bip
                    continue
                elif t == 3:                               # presse-papiers du serveur
                    self._lire(3)
                    self._lire(struct.unpack(">I", self._lire(4))[0])
                else:
                    raise ErreurVnc(f"message VNC inattendu ({t})")
        finally:
            self.s.settimeout(self.delai)

    def reconnecter(self):
        self.fermer()
        self.__init__(*self.args)

    def capture(self, incremental=False):
        """Image PIL de l'écran de la VM. En cas de silence ou de flux incompris : reconnexion et nouvel essai.
        Une VM peut se figer plus d'une minute (disque externe, hôte) puis repartir : on patiente jusqu'à ~5 min."""
        from PIL import Image
        ESSAIS = 10
        debut = time.time()
        for essai in range(ESSAIS):
            try:
                self.s.sendall(struct.pack(">BBHHHH", 3, 1 if incremental and essai == 0 else 0, 0, 0, self.w, self.h))
                self._recevoir_maj(3 if essai == 0 else 25)     # 1er essai court : un raté coûte 3 s, pas 25
                if essai:                       # image figée : ce temps ne compte pas dans les délais de pilotage
                    from . import attente
                    attente.ajouter(time.time() - debut)
                break
            except (ErreurVnc, OSError) as e:
                print("VNC : écran non reçu", e, "- reconnexion", f"({essai + 1}/{ESSAIS})")
                if essai == ESSAIS - 1:
                    raise ErreurVnc(f"l'écran de la VM ne s'affiche plus par VNC depuis ~5 min ({e})")
                time.sleep(0.3 if essai == 0 else 5)     # presque toujours, une simple reconnexion suffit
                try:
                    self.reconnecter()          # VM encore figée : la reconnexion peut échouer, on réessaie
                except (ErreurVnc, OSError) as e2:
                    print("VNC : reconnexion impossible pour l'instant", e2)
        return Image.frombuffer("RGBX", (self.w, self.h), bytes(self.ecran), "raw", "BGRX").convert("RGB")

    # ---- souris / clavier
    def bouger(self, x, y, boutons=0):
        self.souris = (int(x), int(y))
        self.s.sendall(struct.pack(">BBHH", 5, boutons, max(0, int(x)), max(0, int(y))))

    def clic(self, x, y, double=False, droit=False):
        b = 4 if droit else 1
        # la souris se pose d'abord (VMware peut perdre un appui envoyé dans la même milliseconde que le déplacement)
        self.bouger(max(0, x - 2), max(0, y - 2))
        time.sleep(0.08)
        self.bouger(x, y)
        time.sleep(0.15)
        for k in range(2 if double else 1):
            self.bouger(x, y, b)
            time.sleep(0.1 if not double else 0.05)
            self.bouger(x, y, 0)
            if not double:
                # relâchement renvoyé : après une reprise de veille, VMware en perd parfois un et le bouton reste
                # enfoncé dans la VM (la boîte « Parcourez » ne s'ouvre jamais)
                time.sleep(0.05)
                self.bouger(x, y, 0)
            time.sleep(0.08)
        time.sleep(0.3)

    def molette(self, x, y, crans=-3):
        b = 16 if crans < 0 else 8                          # 8 = haut, 16 = bas
        for _ in range(abs(crans)):
            self.bouger(x, y, b)
            self.bouger(x, y, 0)
            time.sleep(0.03)

    def touche(self, combo, fois=1):
        """« ctrl+n », « enter », « alt+f4 », « shift+p », « a »…"""
        ks = [_keysym(p) for p in combo.split("+")] if len(combo) > 1 else [_keysym(combo)]
        for _ in range(fois):
            for k in ks:
                self.s.sendall(struct.pack(">BBxxI", 4, 1, k))
            for k in reversed(ks):
                self.s.sendall(struct.pack(">BBxxI", 4, 0, k))
            time.sleep(0.06)
        time.sleep(0.2)

    def taper(self, texte, majuscules=None):
        """Tape le texte. VMware ne déduit pas toujours la touche Maj du caractère : on l'appuie nous-mêmes
        pour les caractères qui en ont besoin (`majuscules` = jeu de caractères « avec Maj »)."""
        maj = set('~!@#$%^&*()_+{}|:"<>?') if majuscules is None else majuscules
        env = lambda k, d: self.s.sendall(struct.pack(">BBxxI", 4, 1 if d else 0, k))
        for c in texte:
            k = _keysym(c)
            avec_maj = c.isupper() or c in maj
            if avec_maj:
                env(0xFFE1, True)
            env(k, True); env(k, False)
            if avec_maj:
                env(0xFFE1, False)
            time.sleep(0.03)
        time.sleep(0.2)

    def taper_azerty(self, texte):
        """Tape du texte dans une VM en AZERTY quand VMware convertit en QWERTY."""
        env = lambda k, d: self.s.sendall(struct.pack(">BBxxI", 4, 1 if d else 0, k))
        for c in texte:
            us, maj, altgr = _AZ.get(c, (c, False, False))
            k = _keysym(_US_MAJ.get(us, us.upper()) if maj and us in _US_MAJ else (us.upper() if maj else us))
            mods = [0xFFE3, 0xFFE9] if altgr else []          # AltGr = Ctrl + Alt
            for m in mods:
                env(m, True)
            env(k, True); env(k, False)
            for m in reversed(mods):
                env(m, False)
            time.sleep(0.03)
        time.sleep(0.2)

    def taper_us_via_fr(self, texte):
        """Windows de la VM en anglais mais table VNC française : on tape la touche physique équivalente."""
        # sur un clavier AZERTY, chiffres et « ° + % . / § ? £ µ » demandent Maj
        self.taper("".join(_US_VIA_FR.get(c, c) for c in texte), majuscules=set("0123456789°+%./§?£µ¨"))

    def presse_papiers(self, texte):
        b = texte.encode("latin-1", "replace")
        self.s.sendall(struct.pack(">BxxxI", 6, len(b)) + b)
