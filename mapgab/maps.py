"""Recherche heuristique de cartographies (courbes 2D / cartes 3D) dans un binaire.

Formats reconnus (mots 16 bits, little ou big endian) :
  A : [nx][ny][axeX...][axeY...][données nx*ny]   (EDC16/EDC17 classique)
  B : [nx][axeX...][ny][axeY...][données]          (EDC15 / Marelli)
  C : [n][axe...][données n]                       (courbe)
Formats ajoutés, activés selon le profil de la famille (familles/*.json) ; famille inconnue : tous cherchés, en
confiance basse (essai famille forcée inconnue : ME7.5 28/31 exactes, EDC17C46 6/8) :
  A8    : [nx][ny][axeX][axeY][données] tout en octets (ME7, vieux Marelli IAW, Siemens MS4x)
          — contrôlé sur deux ME7.5 avec leur DAMOS : 71 cartes exactes sur 77
  AF/BF : axes et données en virgule flottante 32 bits, en-tête [nx][ny] en u16 ou u32 (Bosch EDC17/MD1/MG1,
          Delphi et Denso récents) — contrôlé sur un EDC17C46 avec son A2L : 6 sur 6 exactes
Les cartes à axes partagés (EDC17, MED17, Siemens) n'ont aucun en-tête près des données : une recherche à
l'aveugle ne peut pas les trouver de façon fiable (essai : 0 sur 68). Pour ces familles, il faut une définition
(A2L, DAMOS, XDF) ou ECM/WinOLS : le profil de la famille le signale.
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
    typ: str = "u2"        # type des valeurs (numpy) : u1, u2, i2, f4…
    confiance: float = 1.0  # < 1 : carte trouvée par un format moins sûr (axes partagés…)

    @property
    def dt(self):
        return np.dtype(("|" if self.typ in ("u1", "i1") else self.endian) + self.typ)

    @property
    def taille(self):
        return self.nx * self.ny * self.dt.itemsize

    @property
    def fin(self):
        return self.data_offset + self.taille

    def lire(self, data: bytes) -> np.ndarray:
        """Renvoie une matrice lignes = axe Y, colonnes = axe X.
        Bosch EDC15/16/17 stocke les données colonne par colonne (axe Y le plus rapide)."""
        a = np.frombuffer(data, dtype=self.dt, count=self.nx * self.ny, offset=self.data_offset)
        if self.ny == 1:
            return a.reshape(1, self.nx)
        return a.reshape(self.nx, self.ny).T

    def encoder(self, m: np.ndarray) -> bytes:
        """Inverse de lire() : matrice (Y, X) -> octets dans l'ordre du calculateur."""
        dt = self.dt
        if dt.kind == "f":
            m = np.asarray(m, float).astype(dt)
        else:
            i = np.iinfo(dt)
            m = np.clip(np.rint(m), i.min, i.max).astype(dt)
        return (m.ravel() if self.ny == 1 else m.T.ravel()).tobytes()

    def resume(self):
        return {"nom": self.nom, "categorie": self.categorie, "offset_entete": hex(self.offset),
                "offset_donnees": hex(self.data_offset), "nb_x": self.nx, "nb_y": self.ny,
                "ordre_octets": ORDRE[self.endian], "format": self.format, "type": self.typ,
                "confiance": self.confiance,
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


def trouver_cartes(data: bytes, courbes=False, endians=("<", ">"), bruit=None, famille=None) -> list:
    """bruit : résultat de chiffrement.analyser(data) (calculé ici s'il n'est pas fourni). Les zones cryptées ou
    compressées sont ignorées : on n'y cherche pas de cartes (que des fausses)."""
    if bruit is None:
        from . import chiffrement
        bruit = chiffrement.analyser(data)
    if bruit.get("statut") == "crypte":
        return []
    zones_bruit = bruit.get("zones") or []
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
            if trouve is not None and zones_bruit and any(trouve.offset < f and trouve.fin > d for d, f in zones_bruit):
                trouve = None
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
    # formats supplémentaires selon le profil de la famille (8 bits, virgule flottante, axes partagés)
    try:
        from . import familles
        rech = familles.recherche(famille, data)
    except Exception:  # noqa
        rech = {}
    inconnue = not rech
    if inconnue:            # famille non reconnue : on cherche tous les formats, résultats en confiance basse
        rech = {"octets_8": True, "flottants": True}
    if rech:
        en = [e for e in endians if e in (rech.get("endian") or endians)] or list(endians)
        extra = []
        if rech.get("octets_8"):
            extra += _cartes_8(data, courbes)
        if rech.get("flottants"):
            for e in en:
                extra += _cartes_f(data, e, courbes)
        if zones_bruit:
            extra = [c for c in extra if not any(c.offset < f and c.fin > d for d, f in zones_bruit)]
        if inconnue:
            for c in extra:
                c.confiance = round(c.confiance * 0.6, 2)
                c.categorie = "confiance basse (famille du calculateur inconnue) — à confirmer"
        final = _fusionner(final, extra)
    for c in final:
        c.nom = c.nom or f"CARTE_{c.offset:06X}"
        c.categorie = c.categorie or suggerer_categorie(c)
    return final


# =====================================================================================================================
# Formats supplémentaires
# =====================================================================================================================
LISSE_MAX = 0.2        # une vraie carte varie doucement d'une case à l'autre (médiane ≈ 0,07 sur EDC15/16)


def _lisse(m) -> float:
    """Variation moyenne entre cases voisines rapportée à l'étendue (0 = parfaitement lisse). 9 = constante."""
    m = np.asarray(m, float)
    r = float(np.nanmax(m) - np.nanmin(m)) if m.size else 0.0
    if not np.isfinite(r) or r == 0:
        return 9.0
    s = []
    if m.shape[1] > 1:
        s.append(np.abs(np.diff(m, axis=1)).mean())
    if m.shape[0] > 1:
        s.append(np.abs(np.diff(m, axis=0)).mean())
    return float(sum(s) / len(s) / r)


def _donnees_ok(m, typ) -> bool:
    """Données d'une carte trouvée par un format supplémentaire : variées, lisses, pas de remplissage."""
    m = np.asarray(m)
    if m.size < 4:
        return False
    if typ == "f4":
        if not np.all(np.isfinite(m)) or np.abs(m).max() > 1e7:
            return False
        nz = np.abs(m[m != 0])
        if nz.size and nz.min() < 1e-9:           # dénormaux : pas des valeurs physiques
            return False
    else:
        plein = 0xFF if typ == "u1" else 0xFFFF
        if (m == plein).mean() > 0.3:
            return False
    if len(np.unique(m)) < 4:
        return False
    return _lisse(m) <= LISSE_MAX


def _runs_rapide(v: np.ndarray) -> np.ndarray:
    """Comme _runs, en numpy (longueurs des suites croissantes)."""
    n = len(v)
    if n < 2:
        return np.ones(n, dtype=np.int32)
    inc = np.concatenate([v[1:] > v[:-1], [False]])
    # position de la prochaine rupture à partir de chaque i
    idx = np.where(~inc, np.arange(n), n)
    prochaine = np.minimum.accumulate(idx[::-1])[::-1]
    return (prochaine - np.arange(n) + 1).astype(np.int32)


def _cartes_8(data: bytes, courbes=False, nmin=3, nmax=16) -> list:
    """A8 : [nx][ny][axeX][axeY][données], tout en octets. (La disposition [nx][axeX][ny][axeY] en octets a été
    essayée : 0 carte exacte sur 19 avec les DAMOS, elle n'est pas cherchée.)"""
    v = np.frombuffer(data, dtype=np.uint8)
    n = len(v)
    run = _runs_rapide(v.astype(np.int16))
    res = []
    cand = np.nonzero((v >= nmin) & (v <= nmax))[0]
    fin = -1
    for i in cand:
        i = int(i)
        if i < fin or i + 2 >= n:
            continue
        nx = int(v[i])
        t = None
        ny = int(v[i + 1])
        if nmin <= ny <= nmax and i + 2 + nx + ny + nx * ny <= n and run[i + 2] >= nx and run[i + 2 + nx] >= ny:
            ax, ay = v[i + 2:i + 2 + nx], v[i + 2 + nx:i + 2 + nx + ny]
            if int(ax[-1]) - int(ax[0]) >= nx and int(ay[-1]) - int(ay[0]) >= ny:
                t = Carte(i, i + 2 + nx + ny, nx, ny, "<", "A8", ax.tolist(), ay.tolist(), typ="u1")
        if t is not None and _donnees_ok(t.lire(data), "u1"):
            t.confiance = 0.8
            res.append(t)
            fin = t.fin
    return res


def _flottants(data: bytes, e: str, decal: int):
    b = data[decal:]
    b = b[: len(b) // 4 * 4]
    with np.errstate(all="ignore"):
        f = np.frombuffer(b, dtype=e + "f4").astype(np.float64)
    ok = np.isfinite(f) & (np.abs(f) < 1e7) & ((f == 0) | (np.abs(f) > 1e-6))
    return f, ok


def _cartes_f(data: bytes, e: str, courbes=False, nmin=3, nmax=32) -> list:
    """AF : [nx][ny] (deux u16 ou deux u32) puis [axeX f32][axeY f32][données f32] ;
    BF : [nx u32][axeX][ny u32][axeY][données]
    (compteurs 16 ou 32 bits, alignés sur 4 octets). Axes croissants, données finies et lisses."""
    res = []
    for decal in (0, 2):
        f, ok = _flottants(data, e, decal)
        n = len(f)
        if n < 8:
            continue
        vals = np.where(ok, f, np.nan)
        run = _runs_rapide(np.nan_to_num(vals, nan=-np.inf))
        w16 = np.frombuffer(data[decal:decal + n * 4], dtype=e + "u2").reshape(n, 2)
        w32 = np.frombuffer(data[decal:decal + n * 4], dtype=e + "u4")
        fin = -1
        # candidats : un axe flottant (≥ nmin valeurs croissantes) qui commence à i+1
        for i in np.nonzero(run[1:] >= nmin)[0]:
            i = int(i)
            if i < fin or not ok[i + 1]:
                continue
            t = None
            # AF : le mot i contient nx et ny (deux u16)
            nx, ny = int(w16[i][0]), int(w16[i][1])          # deux u16 : nx à l'adresse basse, puis ny
            if nmin <= nx <= nmax and nmin <= ny <= nmax and run[i + 1] >= nx and i + 1 + nx + ny + nx * ny <= n \
                    and run[i + 1 + nx] >= ny and ok[i + 1:i + 1 + nx + ny].all():
                d0 = i + 1 + nx + ny
                t = Carte(decal + i * 4, decal + d0 * 4, nx, ny, e, "AF", f[i + 1:i + 1 + nx].tolist(),
                          f[i + 1 + nx:d0].tolist(), typ="f4")
            # AF32 : deux mots u32 [nx][ny] puis axe X, axe Y, données (Bosch EDC17/MD1/MG1)
            if t is None and i >= 1:
                nx, ny = int(w32[i - 1]), int(w32[i])
                if nmin <= nx <= nmax and nmin <= ny <= nmax and run[i + 1] >= nx and i + 1 + nx + ny + nx * ny <= n \
                        and run[i + 1 + nx] >= ny and ok[i + 1:i + 1 + nx + ny].all():
                    d0 = i + 1 + nx + ny
                    t = Carte(decal + (i - 1) * 4, decal + d0 * 4, nx, ny, e, "AF", f[i + 1:i + 1 + nx].tolist(),
                              f[i + 1 + nx:d0].tolist(), typ="f4")
            # BF : le mot i (u32) vaut nx, puis l'axe X, puis ny (u32), puis l'axe Y
            if t is None:
                nx = int(w32[i])
                if nmin <= nx <= nmax and run[i + 1] >= nx and i + 2 + nx < n:
                    j = i + 1 + nx
                    ny = int(w32[j])
                    if nmin <= ny <= nmax and j + 1 + ny + nx * ny <= n and run[j + 1] >= ny and ok[j + 1:j + 1 + ny].all():
                        d0 = j + 1 + ny
                        t = Carte(decal + i * 4, decal + d0 * 4, nx, ny, e, "BF", f[i + 1:i + 1 + nx].tolist(),
                                  f[j + 1:d0].tolist(), typ="f4")
                    elif courbes and i + 1 + 2 * nx <= n:
                        t = Carte(decal + i * 4, decal + (i + 1 + nx) * 4, nx, 1, e, "CF", f[i + 1:i + 1 + nx].tolist(),
                                  [], typ="f4")
            if t is not None and _donnees_ok(t.lire(data), "f4"):
                t.confiance = 0.85
                res.append(t)
                fin = (t.fin - decal) // 4
    return res


def _fusionner(base: list, extra: list) -> list:
    """Ajoute les cartes des formats supplémentaires qui ne chevauchent aucune carte déjà trouvée."""
    if not extra:
        return base
    zones = sorted((c.offset, c.fin) for c in base)
    import bisect
    debuts = [z[0] for z in zones]
    out = list(base)
    extra.sort(key=lambda c: (-c.confiance, c.offset))
    pris = []
    for c in extra:
        k = bisect.bisect_right(debuts, c.fin) - 1
        chevauche = any(zones[j][0] < c.fin and zones[j][1] > c.offset for j in range(max(0, k - 3), k + 1)) if k >= 0 else False
        if chevauche or any(a < c.fin and b > c.offset for a, b in pris):
            continue
        pris.append((c.offset, c.fin))
        out.append(c)
    out.sort(key=lambda c: c.offset)
    return out


def suggerer_categorie(c: Carte) -> str:
    """Suggestion grossière d'après les axes — À VALIDER par l'utilisateur."""
    ax, ay = c.axe_x, c.axe_y
    if c.typ == "f4" or c.typ == "u1":
        if c.ny == 1:
            return "courbe (à identifier)"
        r = lambda a: bool(a) and 400 <= a[0] <= 1500 and 3000 <= a[-1] <= 8000
        return "carte vs régime (à identifier)" if r(ax) or r(ay) else "à identifier"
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
