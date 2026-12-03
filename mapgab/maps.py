"""Recherche heuristique de cartographies (courbes 2D / cartes 3D) dans un binaire.

Formats reconnus (mots 16 bits, little ou big endian) :
  A : [nx][ny][axeX...][axeY...][données nx*ny]   (EDC16/EDC17 classique)
  B : [nx][axeX...][ny][axeY...][données]          (EDC15 / Marelli)
  C : [n][axe...][données n]                       (courbe)
"""
from dataclasses import dataclass, asdict, field
import numpy as np

NMIN, NMAX = 3, 32
ORDRE = {"<": "Lo-Hi (Intel)", ">": "Hi-Lo (Motorola)"}


@dataclass
class Carte:
    offset: int            # offset de l'en-tête
    data_offset: int       # offset des données
    nx: int
    ny: int                # 1 pour une courbe
    endian: str            # "<" ou ">"
    format: str
    axe_x: list = field(default_factory=list)
    axe_y: list = field(default_factory=list)
    nom: str = ""
    categorie: str = ""

    @property
    def taille(self):
        return self.nx * self.ny * 2

    @property
    def fin(self):
        return self.data_offset + self.taille

    def lire(self, data: bytes) -> np.ndarray:
        """Renvoie une matrice lignes = axe Y, colonnes = axe X.
        Bosch EDC15/16/17 stocke les données colonne par colonne (axe Y le plus rapide)."""
        a = np.frombuffer(data, dtype=self.endian + "u2", count=self.nx * self.ny, offset=self.data_offset)
        if self.ny == 1:
            return a.reshape(1, self.nx)
        return a.reshape(self.nx, self.ny).T

    def encoder(self, m: np.ndarray) -> bytes:
        """Inverse de lire() : matrice (Y, X) -> octets dans l'ordre du calculateur."""
        m = np.clip(np.rint(m), 0, 0xFFFF).astype(self.endian + "u2")
        return (m.ravel() if self.ny == 1 else m.T.ravel()).tobytes()

    def resume(self):
        return {"nom": self.nom, "categorie": self.categorie, "offset_entete": hex(self.offset),
                "offset_donnees": hex(self.data_offset), "nb_x": self.nx, "nb_y": self.ny,
                "ordre_octets": ORDRE[self.endian], "format": self.format,
                "axe_x": list(self.axe_x), "axe_y": list(self.axe_y)}


def _croissant(v):
    return len(v) >= 2 and all(b > a for a, b in zip(v, v[1:])) and (v[-1] - v[0]) >= len(v)


def _plausible(arr):
    # rejette les zones remplies (0x0000 / 0xFFFF) et les données sans aucune structure
    if arr.size == 0:
        return False
    if np.all(arr == arr.flat[0]) and arr.flat[0] in (0, 0xFFFF):
        return False
    if (arr == 0xFFFF).mean() > 0.3:
        return False
    return True


def trouver_cartes(data: bytes, courbes=False, endians=("<", ">")) -> list:
    res = []
    for e in endians:
        w = np.frombuffer(data[: len(data) // 2 * 2], dtype=e + "u2").tolist()
        n = len(w)
        i = 0
        while i < n - 8:
            nx = w[i]
            if not (NMIN <= nx <= NMAX):
                i += 1
                continue
            trouve = None
            # Format A
            ny = w[i + 1]
            if NMIN <= ny <= NMAX and i + 2 + nx + ny + nx * ny <= n:
                ax = w[i + 2: i + 2 + nx]
                ay = w[i + 2 + nx: i + 2 + nx + ny]
                if _croissant(ax) and _croissant(ay):
                    d0 = i + 2 + nx + ny
                    trouve = Carte(i * 2, d0 * 2, nx, ny, e, "A", ax, ay)
            # Format B
            if trouve is None and i + 1 + nx < n:
                ax = w[i + 1: i + 1 + nx]
                if _croissant(ax):
                    j = i + 1 + nx
                    ny = w[j] if j < n else 0
                    if NMIN <= ny <= NMAX and j + 1 + ny + nx * ny <= n:
                        ay = w[j + 1: j + 1 + ny]
                        if _croissant(ay):
                            trouve = Carte(i * 2, (j + 1 + ny) * 2, nx, ny, e, "B", ax, ay)
                    if trouve is None and courbes and i + 1 + 2 * nx <= n:
                        trouve = Carte(i * 2, (i + 1 + nx) * 2, nx, 1, e, "C", ax, [])
            if trouve is not None and _plausible(trouve.lire(data)):
                res.append(trouve)
                i = trouve.fin // 2
            else:
                i += 1
    # dédoublonnage : on garde le meilleur endian par zone
    res.sort(key=lambda c: (c.offset, -c.nx * c.ny))
    final, fin = [], -1
    for c in res:
        if c.offset >= fin:
            final.append(c)
            fin = c.fin
    for c in final:
        c.nom = c.nom or f"CARTE_{c.offset:06X}"
        c.categorie = c.categorie or suggerer_categorie(c)
    return final


def suggerer_categorie(c: Carte) -> str:
    """Suggestion grossière d'après les axes — À VALIDER par l'utilisateur."""
    ax, ay = c.axe_x, c.axe_y
    rpm_x = 600 <= ax[0] <= 1500 and 3500 <= ax[-1] <= 6500 if ax else False
    rpm_y = 600 <= ay[0] <= 1500 and 3500 <= ay[-1] <= 6500 if ay else False
    if c.ny == 1:
        return "courbe (limiteur ? à identifier)"
    if rpm_x or rpm_y:
        autre = ay if rpm_x else ax
        if autre and autre[-1] <= 1100:
            return "probable : quantité/couple vs régime (mg/cp ×0.01 ou Nm ×0.1)"
        if autre and 1500 <= autre[-1] <= 4000:
            return "probable : pression (turbo hPa / rail bar×10) vs régime"
        return "carte vs régime (à identifier)"
    return "à identifier"
