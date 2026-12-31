"""Photos et vidéos : ce ne sont jamais des cartos. Elles sont refusées à l'import, absentes des listes et jamais échangées avec le
téléphone. Les dossiers, eux, restent tous utilisables : une carto peut très bien être rangée au milieu de photos."""
import shutil
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
EXT = {".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".gif", ".webp", ".heic", ".heif", ".avif", ".bmp", ".tif", ".tiff", ".dng", ".svg",
       ".mp4", ".mov", ".avi", ".mkv", ".webm", ".3gp", ".m4v"}
REFUS = "« {} » est une photo ou une vidéo, pas une carto : elle n'a pas été importée"


def est_photo(nom, debut=b""):
    """D'après l'extension, sinon d'après les premiers octets (photo sans extension). « .mod » n'est pas ici : c'est une carto."""
    if Path(str(nom)).suffix.lower() in EXT:
        return True
    d = bytes(debut[:16])
    return (d[:3] == b"\xff\xd8\xff" and d[6:10] in (b"JFIF", b"Exif")) or d[:8] == b"\x89PNG\r\n\x1a\n" or d[:6] in (b"GIF87a", b"GIF89a") \
        or (d[:4] == b"RIFF" and d[8:12] == b"WEBP") or (d[4:8] == b"ftyp" and d[8:12] in (b"heic", b"heix", b"mif1", b"avif", b"isom", b"mp42"))


def _debut(p):
    try:
        with open(p, "rb") as f:
            return f.read(16)
    except OSError:
        return b""


def ecarter(dossier, log=print):
    """Photos déjà importées par erreur : mises de côté dans sauvegardes/photos_ecartees, jamais effacées."""
    n = []
    for p in list(Path(dossier).rglob("*")):
        if p.is_file() and est_photo(p.name, _debut(p)):
            d = RACINE / "sauvegardes" / "photos_ecartees"
            d.mkdir(parents=True, exist_ok=True)
            c, i = d / p.name, 1
            while c.exists():
                c, i = d / f"{p.stem}_{i}{p.suffix}", i + 1
            try:
                shutil.move(str(p), str(c))
                n.append(p.name)
            except OSError:
                pass
    if n:
        log(f"Pas une carto, mis de côté dans sauvegardes/photos_ecartees : {', '.join(n[:3])}" + (f" et {len(n) - 3} autre(s)" if len(n) > 3 else ""))
    return n
