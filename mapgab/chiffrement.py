"""Fichier crypté ou compressé ? (lecture seule)

Beaucoup de lectures récentes (Bosch MD1/MG1, certains Siemens/Continental, lectures « tool » de certains
outils) arrivent cryptées ou compressées : les octets y sont du bruit (entropie ≈ 8 bits/octet). Chercher des
cartes là-dedans ne donne que des fausses cartes. MapGab le dit donc clairement et ne cherche des cartes que
dans les zones en clair. Il ne tente jamais de décrypter : c'est le rôle de l'outil de lecture.

Méthode : entropie de Shannon par blocs de 4 Ko (une calibration ou du code en clair reste sous ≈ 7,3 ;
du crypté/compressé est au-dessus de 7,8), zones de bruit contiguës, signatures de compression connues au
début des zones, et part de texte lisible.
"""
import numpy as np

BLOC = 4096
SEUIL = 7.8            # bits/octet : au-dessus, le bloc ressemble à du bruit (crypté/compressé)
COMPRESSIONS = [       # (octets au début de la zone, nom)
    (b"\x1f\x8b\x08", "gzip"),
    (b"PK\x03\x04", "zip"),
    (b"BZh", "bzip2"),
    (b"\xfd7zXZ\x00", "xz"),
    (b"\x5d\x00\x00", "lzma"),
    (b"\x78\x01", "zlib"), (b"\x78\x5e", "zlib"), (b"\x78\x9c", "zlib"), (b"\x78\xda", "zlib"),
]


def entropies(data: bytes, bloc: int = BLOC) -> np.ndarray:
    """Entropie (bits/octet) de chaque bloc complet."""
    n = len(data) // bloc
    if n == 0:
        return np.zeros(0)
    a = np.frombuffer(data[: n * bloc], dtype=np.uint8).reshape(n, bloc)
    ent = np.empty(n)
    for i in range(n):                      # bincount par bloc : rapide (≈ 1000 blocs pour 4 Mo)
        c = np.bincount(a[i], minlength=256)
        p = c[c > 0] / bloc
        ent[i] = -(p * np.log2(p)).sum()
    return ent


def _zones(haut: np.ndarray, bloc: int):
    """Suites de blocs « bruit » → [(début, fin)] en octets (trous d'un bloc tolérés)."""
    z, i, n = [], 0, len(haut)
    while i < n:
        if not haut[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and (haut[j + 1] or (j + 2 < n and haut[j + 2])):
            j += 1
        z.append((i * bloc, (j + 1) * bloc))
        i = j + 1
    return z


def analyser(data: bytes) -> dict:
    """{"statut": "clair" | "partiel" | "crypte", "part_bruit", "zones", "compression", "message"}."""
    taille = len(data)
    if taille < BLOC * 4:
        return {"statut": "clair", "part_bruit": 0.0, "zones": [], "compression": None, "message": ""}
    ent = entropies(data)
    # un bloc entièrement rempli (FF/00) a une entropie nulle : il ne compte pas dans la part « utile »
    a = np.frombuffer(data[: len(ent) * BLOC], dtype=np.uint8).reshape(len(ent), BLOC)
    plein = (a == 0xFF).all(1) | (a == 0x00).all(1)
    haut = ent >= SEUIL
    utiles = max(1, int((~plein).sum()))
    part = float(haut.sum()) / utiles
    zones = [(d, f) for d, f in _zones(haut, BLOC) if f - d >= 4 * BLOC]      # zones d'au moins 16 Ko
    compression = None
    for d, _ in zones[:20]:
        for motif, nom in COMPRESSIONS:
            for k in range(-16, 1):                                           # en-tête juste avant la zone
                o = d + k
                if 0 <= o and data[o:o + len(motif)] == motif:
                    compression = nom
                    break
            if compression:
                break
        if compression:
            break
    texte = len(__import__("re").findall(rb"[\x20-\x7e]{12,}", data))
    if part >= 0.6 and texte < taille / 20000:
        statut = "crypte"
    elif part >= 0.6 or sum(f - d for d, f in zones) >= taille * 0.2:
        statut = "partiel"
    else:
        statut = "clair"
        zones = []
    quoi = f"compressé ({compression})" if compression else "crypté ou compressé"
    if statut == "crypte":
        msg = (f"Fichier {quoi} : {round(part * 100)} % du contenu est du bruit. MapGab ne peut pas y lire de cartes "
               "et n'en cherche pas. Refais la lecture en mode « décrypté » avec ton outil (ou fais-le décrypter), "
               "puis glisse le nouveau fichier.")
    elif statut == "partiel":
        n = sum(f - d for d, f in zones)
        msg = (f"Fichier en partie {quoi} : {len(zones)} zone(s), {n // 1024} Ko en tout ({round(part * 100)} % du "
               "contenu). Les cartes ne sont cherchées que dans les zones en clair ; celles de la partie cryptée "
               "manqueront tant que la lecture n'est pas décryptée.")
    else:
        msg = ""
    return {"statut": statut, "part_bruit": round(part, 3), "zones": zones, "compression": compression,
            "message": msg, "entropie_max": round(float(ent.max()), 2) if len(ent) else 0.0}


def dans_bruit(zones, debut: int, fin: int) -> bool:
    """La zone [debut, fin[ touche-t-elle une zone de bruit ?"""
    return any(debut < f and fin > d for d, f in zones)
