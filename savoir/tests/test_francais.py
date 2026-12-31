"""Pas d'anglais technique à l'écran, et aucun texte français abîmé."""
import ast
import json
import re
import sys
from pathlib import Path

R = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(R))
from mapgab.francais import clair  # noqa: E402

ok = ko = 0


def verifie(nom, cond):
    global ok, ko
    ok, ko = ok + bool(cond), ko + (not cond)
    if not cond:
        print("ÉCHEC :", nom)


NET = "pas d'Internet pour l'instant, MapGab réessaiera"
for en, fr in {
        "Mise à jour automatique : <urlopen error [Errno 11001] getaddrinfo failed>": "Mise à jour automatique : " + NET,
        "x : HTTPSConnectionPool(host='a.fr', port=443): Max retries exceeded with url: / (Caused by NameResolutionError(\"a\"))": "x : " + NET,
        "VM : démarrer impossible (Command '['vmrun', '-T']' timed out after 120 seconds)": "VM : démarrer impossible (le programme n'a pas répondu en 120 secondes)",
        "COM3 : pas de réponse (could not open port 'COM3': PermissionError(13, 'Accès refusé.', None, 5))": "COM3 : pas de réponse (le port COM3 est déjà utilisé par un autre programme)",
        "Relance impossible : [WinError 10061] Aucune connexion n’a pu être établie": "Relance impossible : Aucune connexion n’a pu être établie",
        "Empreintes : database is locked": "Empreintes : la bibliothèque est occupée, réessaie dans un instant",
        "Définition illisible : 'utf-8' codec can't decode byte 0x82 in position 80: invalid start byte": "Définition illisible : le fichier contient des caractères illisibles",
        "Analyse : 'NoneType' object has no attribute 'get'": "Analyse : information manquante",
        "Sauvegarde : [Errno 28] No space left on device": "Sauvegarde : le disque est plein",
        "VNC : écran non reçu timed out": "VNC : écran non reçu à temps",
        "Internal Server Error": "erreur interne de MapGab", "TimeoutError": "pas de réponse à temps"}.items():
    verifie(f"{en[:60]} -> {clair(en)}", clair(en) == fr)
verifie("inconnu : mot à mot", "appareil ne peut pas être ouvert" in clair("Voix : The audio device cannot be opened"))
verifie("inconnu et intraduisible : texte d'origine gardé", "texte d'origine « quantum" in clair("Truc : quantum flux capacitor not found with the frobnicator of zorg"))
VOULUS = ("flash drive", "Potential maps", "Local Disk", "Shared Folders")
textes = set(json.loads((R / "mapgab" / "static" / "i18n" / "en.json").read_text(encoding="utf-8")))
for p in (R / "mapgab").rglob("*.py"):
    if p.name in ("francais.py", "anglais.py"):
        continue
    for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", "")) in ("log", "HTTPException", "journal", "RuntimeError", "ValueError", "avance", "Tache", "ErreurLog"):
            for a in n.args:
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    textes.add(a.value)
                elif isinstance(a, ast.JoinedStr):
                    textes.add("".join(v.value if isinstance(v, ast.Constant) else "X1" for v in a.values))
abimes = [t for t in textes if clair(t).strip() != t.strip() and not any(v in t for v in VOULUS)]
verifie(f"{len(textes)} textes français inchangés {abimes[:3]}", len(textes) > 500 and not abimes)
s = (R / "mapgab" / "serveur.py").read_text(encoding="utf-8")
verifie("journal, erreurs et étapes passent par le traducteur", re.search(r"def log\(self, texte.*\n\s+texte = clair\(texte\)", s) and "exception_handler(ErreurWeb)" in s
        and "clair(etape)" in (R / "mapgab" / "progression.py").read_text(encoding="utf-8"))
print(f"{ok}/{ok + ko} réussis")
sys.exit(1 if ko else 0)
