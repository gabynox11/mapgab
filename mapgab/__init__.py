"""MapGab — outil local d'analyse et calibration de fichiers calculateur."""
from pathlib import Path as _P

# Version portable (clé USB) : présence du fichier PORTABLE à la racine. Rien n'est installé sur l'ordinateur
# hôte (pas de Tesseract, pas de voix, pas de VM WinOLS / ECM ni de sauvegarde).
import os as _os
MOBILE = bool(_os.environ.get("MAPGAB_MOBILE"))      # MapGab dans un téléphone Android (posé par l'appli mobile)
PORTABLE = MOBILE or (_P(__file__).resolve().parent.parent / "PORTABLE").exists()

from . import surete as _surete  # noqa: E402
_surete.activer()                       # la mémoire de MapGab ne peut plus être vidée par une coupure
