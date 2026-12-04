"""Langue de l'interface et de l'assistant (fr ou en), gardée d'un démarrage à l'autre."""
from pathlib import Path

FICHIER = Path(__file__).resolve().parent.parent / "bibliotheque" / "langue.txt"
LANGUES = ("fr", "en")


def get():
    try:
        l = FICHIER.read_text(encoding="utf-8").strip()
        return l if l in LANGUES else "fr"
    except OSError:
        return "fr"


def set(l):
    if l not in LANGUES:
        raise ValueError(l)
    FICHIER.parent.mkdir(parents=True, exist_ok=True)
    FICHIER.write_text(l, encoding="utf-8")
    return l


def consigne_ia():
    """Phrase ajoutée aux consignes de l'assistant quand l'interface est en anglais."""
    return ("\nIMPORTANT : l'utilisateur a choisi l'anglais. Réponds TOUJOURS en anglais (English), même si la question "
            "ou tes consignes sont en français. Garde les noms de cartes, numéros et unités tels quels."
            if get() == "en" else "")
