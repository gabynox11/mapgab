"""Signature des versions de MapGab (Ed25519, RFC 8032), en Python pur : aucune bibliothèque à installer.

Le poste source garde une clé secrète (signature_cle.txt, jamais publiée, jamais envoyée nulle part). À chaque
publication, il signe la liste des fichiers publiés avec leur empreinte SHA-256 (signature_version.json). Les
autres MapGab n'installent une mise à jour que si cette signature est bonne pour la clé publique écrite dans
leur propre code (maj.CLE_PUBLIQUE) et si chaque fichier de code correspond à la liste signée. Un jeton GitHub
volé ou un compte piraté ne suffit donc plus à faire exécuter du code chez les autres.
"""
import hashlib
import json
import os

# ---- Ed25519 (implémentation de référence RFC 8032, coordonnées étendues) ----------------------------------
_p = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_d = -121665 * pow(121666, _p - 2, _p) % _p
_I = pow(2, (_p - 1) // 4, _p)


def _inv(x):
    return pow(x, _p - 2, _p)


def _recup_x(y, signe):
    if y >= _p:
        return None
    x2 = (y * y - 1) * _inv(_d * y * y + 1)
    if x2 == 0:
        return None if signe else 0
    x = pow(x2, (_p + 3) // 8, _p)
    if (x * x - x2) % _p != 0:
        x = x * _I % _p
    if (x * x - x2) % _p != 0:
        return None
    if (x & 1) != signe:
        x = _p - x
    return x


_gy = 4 * _inv(5) % _p
_gx = _recup_x(_gy, 0)
_G = (_gx, _gy, 1, _gx * _gy % _p)


def _add(P, Q):
    A, B = (P[1] - P[0]) * (Q[1] - Q[0]) % _p, (P[1] + P[0]) * (Q[1] + Q[0]) % _p
    C, D = 2 * P[3] * Q[3] * _d % _p, 2 * P[2] * Q[2] % _p
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % _p, G * H % _p, F * G % _p, E * H % _p)


def _mul(s, P):
    Q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            Q = _add(Q, P)
        P = _add(P, P)
        s >>= 1
    return Q


def _egal(P, Q):
    return (P[0] * Q[2] - Q[0] * P[2]) % _p == 0 and (P[1] * Q[2] - Q[1] * P[2]) % _p == 0


def _comp(P):
    zi = _inv(P[2])
    x, y = P[0] * zi % _p, P[1] * zi % _p
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decomp(s):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    signe = y >> 255
    y &= (1 << 255) - 1
    x = _recup_x(y, signe)
    return None if x is None else (x, y, 1, x * y % _p)


def _h(m):
    return int.from_bytes(hashlib.sha512(m).digest(), "little")


def _secret(cle_privee: bytes):
    h = hashlib.sha512(cle_privee).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= (1 << 254)
    return a, h[32:]


def cle_publique(cle_privee: bytes) -> bytes:
    a, _ = _secret(cle_privee)
    return _comp(_mul(a, _G))


def signer(cle_privee: bytes, msg: bytes) -> bytes:
    a, prefixe = _secret(cle_privee)
    A = _comp(_mul(a, _G))
    r = _h(prefixe + msg) % _L
    R = _comp(_mul(r, _G))
    s = (r + _h(R + A + msg) * a) % _L
    return R + int.to_bytes(s, 32, "little")


def verifier(cle_pub: bytes, msg: bytes, sig: bytes) -> bool:
    if len(cle_pub) != 32 or len(sig) != 64:
        return False
    A, R = _decomp(cle_pub), _decomp(sig[:32])
    if not A or not R:
        return False
    s = int.from_bytes(sig[32:], "little")
    if s >= _L:
        return False
    h = _h(sig[:32] + cle_pub + msg) % _L
    return _egal(_mul(s, _G), _add(R, _mul(h, A)))


def nouvelle_cle() -> bytes:
    return os.urandom(32)


# ---- manifeste d'une version --------------------------------------------------------------------------------
FORMAT = "mapgab-version/1"
# dossiers alimentés par le relais (contributions anonymes) : des données, jamais du code ; elles s'installent
# sans signature mais ne comptent comme « de confiance » que si leur empreinte figure dans la liste signée
CONTRIBUTIONS = ("communaute/formes/", "communaute/logs/", "communaute/signatures/")


def empreinte(octets: bytes) -> str:
    return hashlib.sha256(octets.replace(b"\xef\xbb\xbf", b"", 1).replace(b"\r\n", b"\n")).hexdigest()


def _message(m: dict) -> bytes:
    return json.dumps({k: m[k] for k in ("format", "date", "fichiers")}, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def manifeste(fichiers: dict, cle_privee: bytes, date: str) -> dict:
    """fichiers : {chemin relatif: octets}. Renvoie le manifeste signé (à publier en signature_version.json)."""
    m = {"format": FORMAT, "date": date, "fichiers": {r: empreinte(o) for r, o in sorted(fichiers.items())}}
    m["cle"] = cle_publique(cle_privee).hex()
    m["signature"] = signer(cle_privee, _message(m)).hex()
    return m


def controler_manifeste(m: dict, cle_pub_hex: str) -> bool:
    try:
        return m.get("format") == FORMAT and verifier(bytes.fromhex(cle_pub_hex), _message(m), bytes.fromhex(m["signature"]))
    except Exception:  # noqa
        return False


def controler_version(nouveaux: dict, m: dict, cle_pub_hex: str):
    """Liste des problèmes qui empêchent d'installer la version (vide = tout est signé et conforme)."""
    if not controler_manifeste(m, cle_pub_hex):
        return ["signature de la version absente ou fausse"]
    signes = m.get("fichiers") or {}
    pb = []
    for rel, octets in nouveaux.items():
        if rel == "signature_version.json" or rel.startswith(CONTRIBUTIONS):
            continue
        if rel not in signes:
            continue                      # hors liste signée (documentation, relais…) : simplement pas installé
        if signes[rel] != empreinte(octets):
            pb.append(f"{rel} : modifié après signature")
    for rel in signes:
        if rel not in nouveaux and not rel.startswith(CONTRIBUTIONS):
            pb.append(f"{rel} : manquant")
    return pb
