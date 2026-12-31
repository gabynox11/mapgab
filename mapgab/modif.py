"""Modification de cartes — écrit TOUJOURS une copie, jamais l'original."""
import json
import datetime as dt
from pathlib import Path
import numpy as np
from .maps import Carte
from .francais import pour_telephone

PLAFOND_DEFAUT = 35.0  # % max par cellule sauf déblocage explicite


def _ecrire(data: bytearray, c: Carte, arr: np.ndarray):
    data[c.data_offset:c.fin] = c.encoder(arr)


def modifier_carte(data: bytearray, c: Carte, pourcent=0.0, offset=0, ratio=None,
                   lignes=None, colonnes=None, plafond=PLAFOND_DEFAUT, valeur_max=None):
    """pourcent : gain global ; ratio : matrice cellule par cellule (concordance) ;
    lignes/colonnes : tranches (ex. (5, None)) pour ne toucher qu'une zone (ex. pleine charge)."""
    o = c.lire(bytes(data)).astype(float)
    m = o.copy()
    sl = (slice(*lignes) if lignes else slice(None), slice(*colonnes) if colonnes else slice(None))
    if ratio is not None:
        r = np.clip(np.array(ratio, float), 1 - plafond / 100, 1 + plafond / 100)
        m[sl] = o[sl] * r[sl]
    else:
        f = 1 + max(min(pourcent, plafond), -plafond) / 100
        m[sl] = o[sl] * f + offset
    if valeur_max is not None:
        m = np.minimum(m, valeur_max)
    _ecrire(data, c, m)
    return {"carte": c.nom, "max_avant": int(o.max()), "max_apres": int(np.rint(m).max()),
            "cellules_changees": int((np.rint(m) != o).sum())}


def sauvegarder(data: bytearray, source: str, suffixe: str, journal: list) -> str:
    src = Path(source)
    out = src.with_name(f"{src.stem}_{suffixe}_{dt.datetime.now():%Y%m%d_%H%M}{src.suffix}")
    out.write_bytes(bytes(data))
    Path(str(out) + ".journal.json").write_text(json.dumps({"source": src.name, "modifs": journal},
                                                           ensure_ascii=False, indent=1), encoding="utf-8")
    return str(out)


AVERTISSEMENT_CHECKSUM = pour_telephone(
    "⚠ Checksum NON corrigé : passe le fichier dans WinOLS (module checksum) ou ECM Titanium "
    "avant écriture, sinon le calculateur peut refuser le fichier ou ne plus démarrer.")
