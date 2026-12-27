"""Journal des erreurs (mapgab.log) : date et heure sur chaque ligne utile, taille limitée."""
import datetime as dt
import threading
from pathlib import Path

LIMITE = 2_000_000           # au-delà, le journal devient « mapgab.ancien.log » au démarrage suivant


class Journal:
    """Remplace la console : chaque ligne complète est datée ; les lignes en retrait (détail d'une erreur) restent telles quelles."""
    encoding = "utf-8"

    def __init__(self, chemin):
        self.chemin, self.verrou, self.debut = Path(chemin), threading.Lock(), {}
        try:
            if self.chemin.exists() and self.chemin.stat().st_size > LIMITE:
                self.chemin.replace(self.chemin.with_name("mapgab.ancien.log"))
        except OSError:                        # encore ouvert par un autre MapGab : au prochain démarrage
            pass
        self.f = open(self.chemin, "a", encoding="utf-8", errors="replace", buffering=1)

    def write(self, texte):
        texte = str(texte)
        with self.verrou:
            qui = threading.get_ident()
            t = self.debut.pop(qui, "") + texte
            *lignes, reste = t.split("\n")
            if reste:                          # ligne pas finie : attend la suite du même travail, sans se mêler aux autres
                self.debut[qui] = reste
            h = dt.datetime.now().strftime("%d/%m/%Y %H:%M:%S")
            for l in lignes:
                self.f.write((f"{h}  {l}" if l.strip() and not l[0].isspace() else l) + "\n")
        return len(texte)

    def flush(self):
        try:
            self.f.flush()
        except (OSError, ValueError):
            pass

    def isatty(self):
        return False

    def writable(self):
        return True

    def fileno(self):
        return self.f.fileno()
