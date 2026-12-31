"""Partage à la fermeture : jamais perdu (hors ligne, coupure, refus), jamais annoncé « envoyé » à tort."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from mapgab import communaute as CO, maj  # noqa: E402

ok = ko = 0


def verifie(nom, cond):
    global ok, ko
    ok, ko = ok + bool(cond), ko + (not cond)
    if not cond:
        print("ÉCHEC :", nom)


T = Path(tempfile.mkdtemp())
CO.ETAT_PARTAGE, CO.ETAT_EXPORT, CO.ATTENTE, CO.ENVOYES, CO.RACINE = T / "etat.json", T / "exp.json", T / "att.json", T / "env.json", T
CO.DOSSIERS = {k: T / "communaute" / k for k in CO.DOSSIERS}
CO.formes_a_partager = lambda: ("formes_x.json", '{"format": "mapgab-formes/1", "prototypes": []}', 1)
CO.logs_a_partager = CO.signatures_a_partager = lambda: None
CO._empreinte_savoir = lambda db: "e1"
CO.exporter = lambda **k: None
from mapgab import biblio  # noqa: E402
biblio._db = lambda: None
journal = []
log = lambda t, *_: journal.append(str(t))  # noqa: E731
etat = lambda: CO.etat_partage().get("etat")  # noqa: E731
RELAIS = T / "relais.json"
RELAIS.write_text('{"url": "https://exemple.invalid/x"}')
CO.RELAIS = RELAIS


class Rep:
    def __init__(self, code):
        self.status_code = code

    def json(self):
        return {"erreur": "non"}


def poste(source, ligne, publier=None, codes=None):
    """Installe un faux poste : source ou collaborateur, en ligne ou non."""
    maj.SOURCE, maj.JETON = T / "source.txt", T / "jeton.txt"
    for f in (maj.SOURCE, maj.JETON):
        f.write_text("x") if source else f.unlink(missing_ok=True)
    CO.en_ligne = (lambda: ligne) if not callable(ligne) else ligne
    maj.publier = publier or (lambda *a: (_ for _ in ()).throw(AssertionError("envoi interdit")))
    import requests
    l = list(codes or [])
    requests.post = lambda *a, **k: Rep(l.pop(0)) if l else (_ for _ in ()).throw(OSError("réseau"))
    journal.clear()


# ---- poste qui publie ----
poste(True, False)
verifie("hors ligne : rien ne part, tout est gardé", not CO.partager_sur(log) and etat() == "a_faire")
verifie("hors ligne : fichier préparé sur le disque", (T / "communaute" / "formes" / "formes_x.json").exists())
verifie("hors ligne : dit la vérité", any("gardé" in x for x in journal) and not any("tout est envoyé" in x for x in journal))
n = []
poste(True, True, lambda *a: n.append(1) or ["a"])
verifie("connexion revenue : le partage gardé part, même sans rien de nouveau", CO.partager_sur(log) and etat() == "fait" and n == [1])
poste(True, True, lambda *a: None)
verifie("publication refusée : jamais « envoyé »", not CO.partager_sur(log) and etat() == "a_faire" and CO.etat_partage()["raison"] == "bloque")
essais = []


def capricieux(*a):
    essais.append(1)
    if len(essais) < 3:
        raise OSError("coupure")
    return []


poste(True, True, capricieux)
verifie("coupure pendant l'envoi : réessaie et réussit", CO.partager_sur(log, pauses=(0, 0)) and len(essais) == 3 and etat() == "fait")
vu = []
poste(True, True, lambda *a: vu.append(etat()) or [])
CO.partager_sur(log)
verifie("noté « à faire » avant l'envoi (coupure de courant)", vu == ["a_faire"])

# ---- collaborateur (relais) ----
poste(False, False)
verifie("collaborateur hors ligne : gardé", not CO.partager_sur(log) and etat() == "a_faire" and CO.attente())
poste(False, True, codes=[429])
verifie("relais occupé : gardé pour plus tard", not CO.partager_sur(log) and CO.etat_partage()["raison"] == "plus_tard")
poste(False, True, codes=[200])
verifie("collaborateur en ligne : envoyé", CO.partager_sur(log) and etat() == "fait" and not CO.attente())
poste(False, True)
verifie("déjà envoyé : rien à refaire", CO.partager_sur(log) and etat() == "fait")

# ---- à l'ouverture : un seul essai, aucune tâche de fond ----
CO.noter_partage("a_faire", "reseau")
passages = []
poste(True, lambda: passages.append(1) and False)
CO.reprendre_partage(log, 0)
verifie("ouverture sans Internet : un seul essai, toujours gardé", len(passages) == 1 and etat() == "a_faire")
poste(True, True, lambda *a: ["a"])
verifie("Internet revenu en cours de route : part à la fermeture", CO.partager_sur(log) and etat() == "fait")
CO.noter_partage("a_faire", "reseau")
CO.reprendre_partage(log, 0)
verifie("ouverture avec Internet : le partage gardé part", etat() == "ouvert")
poste(True, True, lambda *a: ["a"])
CO.reprendre_partage(log, 0)
verifie("PC éteint sans fermer MapGab : partagé à l'ouverture suivante", any("tout est envoyé" in x for x in journal))
CO.noter_partage("fait")
poste(True, True)
CO.reprendre_partage(log, 0)
verifie("rien en attente : rien n'est renvoyé", etat() == "ouvert" and any("Dernier partage" in x for x in journal))

# ---- terminal ----
src = (Path(__file__).resolve().parents[2] / "mapgab" / "lanceur.py").read_text(encoding="utf-8")
d = src.index("def _ollama_du_terminal")
ns = {}
exec(src[d:src.index("def _fermer_ollama")], ns)
P = {1: (0, "explorer.exe"), 10: (1, "cmd.exe"), 11: (10, "ollama.exe"), 12: (10, "pythonw.exe"), 13: (12, "pythonw.exe"), 20: (1, "ollama.exe"), 30: (1, "cmd.exe"), 31: (30, "ollama.exe")}
verifie("Ollama du terminal trouvé, les autres laissés", ns["_ollama_du_terminal"](P, 13) == [11] and ns["_ollama_du_terminal"](P, 12) == [11])
verifie("pas de terminal : rien n'est fermé", ns["_ollama_du_terminal"]({5: (1, "pythonw.exe"), 1: (0, "explorer.exe"), 20: (1, "ollama.exe")}, 5) == [])
verifie("fermeture : partage, puis arrêt complet", src.index("    _partager_en_partant()\n") < src.index("    _fermer_ollama()\n") < src.index("    os._exit(0)                                 #"))
print(f"{ok}/{ok + ko} réussis")
sys.exit(1 if ko else 0)
