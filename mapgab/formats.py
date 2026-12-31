"""Lecture des formats de fichiers calculateur : binaire brut, Intel HEX, Motorola S-record.
Renvoie toujours une image binaire + l'adresse de base (utile pour placer les adresses des A2L / DAMOS)."""
from pathlib import Path


def _intel(lignes):
    seg, mem = 0, {}
    for l in lignes:
        l = l.strip()
        if not l.startswith(":"):
            continue
        try:
            b = bytes.fromhex(l[1:])
        except ValueError:
            continue
        n, adr, typ = b[0], (b[1] << 8) | b[2], b[3]
        data = b[4:4 + n]
        if typ == 0:
            mem[seg + adr] = data
        elif typ == 2:
            seg = int.from_bytes(data, "big") << 4
        elif typ == 4:
            seg = int.from_bytes(data, "big") << 16
        elif typ == 1:
            break
    return mem


def _srec(lignes):
    mem = {}
    tailles = {"1": 2, "2": 3, "3": 4}
    for l in lignes:
        l = l.strip()
        if len(l) < 4 or l[0] != "S" or l[1] not in tailles:
            continue
        try:
            b = bytes.fromhex(l[2:])
        except ValueError:
            continue
        na = tailles[l[1]]
        mem[int.from_bytes(b[1:1 + na], "big")] = b[1 + na:-1]
    return mem


def _image(mem, max_taille=16 * 1024 * 1024):
    if not mem:
        return None, 0
    debut = min(mem)
    fin = max(a + len(d) for a, d in mem.items())
    # ignore un bloc isolé très éloigné (ex. zone de configuration) qui gonflerait l'image
    if fin - debut > max_taille:
        adrs = sorted(mem)
        debut = adrs[len(adrs) // 2] & ~0xFFFF
        while fin - debut > max_taille:
            debut += 0x10000
        mem = {a: d for a, d in mem.items() if debut <= a < debut + max_taille}
        fin = max(a + len(d) for a, d in mem.items())
    img = bytearray(b"\xff" * (fin - debut))
    for a, d in mem.items():
        img[a - debut:a - debut + len(d)] = d
    return bytes(img), debut


def type_fichier(tete: bytes) -> str:
    t = tete.lstrip(b"\xef\xbb\xbf")
    for l in t.splitlines()[:8]:
        l = l.strip()
        if not l or l.startswith(b";"):
            continue
        if l.startswith(b":") and all(c in b"0123456789ABCDEFabcdef" for c in l[1:20]):
            return "intel"
        if len(l) > 4 and l[:1] == b"S" and l[1:2] in b"0123" and all(c in b"0123456789ABCDEFabcdef" for c in l[2:20]):
            return "srec"
        break
    return "brut"


def lire(chemin) -> tuple:
    """-> (image binaire, adresse de base, format)"""
    from .pc_fichiers import trouver
    p = trouver(chemin)
    brut = p.read_bytes()
    t = type_fichier(brut[:4096])
    if t == "brut":
        return brut, 0, "brut"
    lignes = brut.decode("latin-1", "ignore").splitlines()
    mem = _intel(lignes) if t == "intel" else _srec(lignes)
    img, base = _image(mem)
    if img is None:
        return brut, 0, "brut"
    return img, base, t
