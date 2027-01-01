"""Mises à jour automatiques de MapGab par GitHub, à chaque démarrage.

* Poste source (fichier « poste_source.txt » à la racine de MapGab) : MapGab publie sur GitHub la version
  publique de son code. Il la nettoie des données personnelles, vérifie qu'elle compile et qu'aucune donnée
  privée ne reste, puis l'envoie avec le jeton de « publication_jeton.txt ». Si quelqu'un d'autre a modifié
  GitHub entre-temps, rien n'est écrasé : la publication attend que ces changements soient récupérés.
* Signature : le poste source signe chaque version avec sa clé secrète (signature_cle.txt, créée sur ce poste,
  jamais publiée). Les autres postes n'installent QUE les fichiers de la liste signée (signature_version.json)
  dont l'empreinte correspond, vérifiés avec la clé publique écrite dans leur propre code (CLE_PUBLIQUE). Un
  jeton GitHub volé ou un compte piraté ne permet donc pas de faire exécuter du code chez les autres.
* Tous les autres postes : MapGab regarde s'il existe une nouvelle version sur GitHub, la vérifie, sauvegarde
  les fichiers qu'il remplace (sauvegardes/mises_a_jour) puis l'installe. Il redémarre ensuite tout seul.
  Les données de l'utilisateur (fichiers, bibliothèque, profils, logs, sauvegardes…) ne sont jamais touchées.
  Pour désactiver : créer un fichier « pas_de_mise_a_jour.txt » à la racine de MapGab.
"""
import base64
import datetime as dt
import hashlib
import io
import json
import re
import shutil
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

DEPOT = "gabynox11/mapgab"
BRANCHE = "main"
RACINE = Path(__file__).resolve().parent.parent
SOURCE = RACINE / "poste_source.txt"
JETON = RACINE / "publication_jeton.txt"
DESACTIVE = RACINE / "pas_de_mise_a_jour.txt"
PAUSE = RACINE / "publication_en_pause.txt"              # poste source : tant que ce fichier existe, rien n'est envoyé
CLE = RACINE / "signature_cle.txt"                       # clé secrète du poste source : jamais publiée
CLE_PUB_F = RACINE / "signature_cle_publique.txt"        # sa clé publique (lisible, sans danger)
MANIFESTE = "signature_version.json"
# clé publique du poste source (vide = signature pas encore activée : ancien fonctionnement)
CLE_PUBLIQUE = "03876493dc360fb30c11209fb1441652b35c412539a527ba3bc1c9e6c04e5c74"
ETAT = RACINE / ".maj_etat.json"
SAUVEGARDES = RACINE / "sauvegardes" / "mises_a_jour"
API = "https://api.github.com"

# ---- ce que le poste source publie -------------------------------------------------------------------------
INCLURE = ["mapgab/**/*.py", "mapgab/static/*.js", "mapgab/static/*.html", "mapgab/static/*.css",
           "mapgab/outils/*.ps1", "mapgab/mobile_mini.json", "mapgab/diag/donnees/*.json", "mapgab/static/i18n/*.json",
           "savoir/*.py", "savoir/*.md", "savoir/tests/*.py",
           "savoir/donnees/glossaire_symboles.json", "savoir/donnees/signatures_ecu_openremap.json",
           "connaissances/*.md", "connaissances/qr/*.json", "mapgab/recettes_vm/*.json", "communaute/**/*.json", "communaute/**/*.md", "communaute/packs/**/*.xdf",
           "mapgab/static/mobile_qr.svg", "mobile/apk.json", "mobile/version.json", "mobile/*.gradle", "mobile/gradle.properties",
           "mobile/*.sh", "mobile/*.ps1", "mobile/*.bat", "mobile/*.md", "mobile/app/build.gradle", "mobile/app/src/main/**/*.java",
           "mobile/app/src/main/**/*.py", "mobile/app/src/main/**/*.xml", "mobile/app/src/main/res/drawable/*.png",
           "donnees/vehicules/*", "poste_externe/*", "*.bat", "*.ps1", "requirements.txt", "MapGab.ico"]
EXCLURE = {"test_ocr.bat"}
TEXTE = {".py", ".js", ".html", ".css", ".md", ".txt", ".json", ".bat", ".ps1", ".csv", ".xdf", ".java", ".gradle", ".xml", ".sh",
         ".properties", ".svg", ""}

PROFILS_PUBLICS = (
    "# Profils fournis avec MapGab. La version publique n'en contient aucun : les adresses tirées d'un DAMOS ou d'un\n"
    "# A2L constructeur ne sont pas redistribuables. Chacun complète son profil dans l'onglet Profil, et les profils\n"
    "# vérifiés à la main peuvent être partagés dans communaute/profils (voir CONTRIBUER.md).\n"
    "PROFILS_INTEGRES = {}\n")

# nettoyage commun : les profils intégrés (adresses DAMOS) ne sont jamais publiés. Les noms, chemins et mots
# privés propres au poste source sont dans poste_source.txt (JSON : « remplacements » [[motif, remplacement]…] et
# « interdits » [motifs…]), qui reste sur ce poste.
NETTOYAGE = [(r"(?ms)^PROFILS_INTEGRES = \{\n.*?^\}\n", PROFILS_PUBLICS)]
INTERDITS = [r"PROFILS_INTEGRES\s*=\s*\{\s*[\"']"]
VIN = re.compile(r"\b(?=[A-HJ-NPR-Z0-9]{17}\b)(?=[A-Z0-9]*\d)(?=[0-9]*[A-HJ-NPR-Z])[A-HJ-NPR-Z0-9]{17}\b")
VIN_EXEMPLES = {"ZAR93700005123456"}

# ---- ce que la mise à jour ne touche jamais ------------------------------------------------------------------
PROTEGES = ("fichiers/", "bibliotheque/", "profils/", "logs", "sauvegardes/", "echange_vm/", "voix/", ".venv/",
            "debug/", ".github/", "docs/", "signature_cle", "signature_apk", "mobile_apk/", "publication_jeton", "poste_source")
EN_COURS = {"lancer.bat", "lancer_admin.bat"}     # lus par Windows pendant que MapGab tourne : pas de remplacement


def _rien(texte, type_="info"):
    print(texte)


def _etat():
    try:
        return json.loads(ETAT.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _sauver_etat(e):
    ETAT.write_text(json.dumps(e, ensure_ascii=False, indent=1), encoding="utf-8")


def _http(url, methode="GET", donnees=None, jeton=None, accept="application/vnd.github+json", delai=60):
    corps = json.dumps(donnees).encode() if donnees is not None else None
    req = urllib.request.Request(url, data=corps, method=methode, headers={
        "Accept": accept, "User-Agent": "MapGab", "X-GitHub-Api-Version": "2022-11-28",
        **({"Authorization": f"Bearer {jeton}"} if jeton else {}),
        **({"Content-Type": "application/json"} if corps else {})})
    with urllib.request.urlopen(req, timeout=delai) as r:
        return r.read()


def _api(chemin, methode="GET", donnees=None, jeton=None):
    return json.loads(_http(API + chemin, methode, donnees, jeton) or b"null")


def _sha_blob(octets):
    return hashlib.sha1(b"blob %d\0" % len(octets) + octets).hexdigest()


def _normal(octets):
    return octets.replace(b"\xef\xbb\xbf", b"", 1).replace(b"\r\n", b"\n")


# =============================================================================================================
# Poste source : publication
# =============================================================================================================
def regles_privees():
    try:
        r = json.loads(SOURCE.read_text(encoding="utf-8-sig") or "{}")
    except (OSError, ValueError):
        r = {}
    return [tuple(x) for x in r.get("remplacements", [])], list(r.get("interdits", []))


def nettoyer(texte, regles=None):
    remplacements = (regles or regles_privees())[0]
    for motif, rempl in NETTOYAGE + remplacements:
        texte = re.sub(motif, rempl, texte)
    return texte


def controler(rel, texte, regles=None):
    """Liste des problèmes qui empêchent de publier ce fichier."""
    interdits = INTERDITS + (regles or regles_privees())[1]
    pb = [f"{rel} : motif privé n°{i + 1}" for i, m in enumerate(interdits) if re.search(m, texte)]
    pb += [f"{rel} : numéro de châssis {v}" for v in set(VIN.findall(texte)) - VIN_EXEMPLES]
    if rel.endswith(".py"):
        try:
            compile(texte, rel, "exec")
        except SyntaxError as e:
            pb.append(f"{rel} : erreur de syntaxe ligne {e.lineno}")
    return pb


def fichiers_publics(regles=None):
    """{chemin relatif: octets nettoyés} de tout ce que le poste source publie."""
    regles = regles or regles_privees()
    vus = {}
    for motif in INCLURE:
        for f in RACINE.glob(motif):
            rel = f.relative_to(RACINE).as_posix()
            if not f.is_file() or "__pycache__" in f.parts or f.name in EXCLURE or f.suffix == ".part" or rel in vus:
                continue
            octets = f.read_bytes()
            if f.suffix.lower() in TEXTE:
                try:
                    octets = nettoyer(octets.decode("utf-8"), regles).encode("utf-8")
                except UnicodeDecodeError:
                    pass
            vus[rel] = octets
    return vus


def _cle_secrete(journal=_rien):
    """Clé secrète du poste source, créée la première fois (et copiée sur E: si présent, en cas de panne du PC)."""
    from . import signature as SG
    if CLE.exists():
        return bytes.fromhex(CLE.read_text(encoding="utf-8").strip())
    k = SG.nouvelle_cle()
    CLE.write_text(k.hex(), encoding="utf-8")
    CLE_PUB_F.write_text(SG.cle_publique(k).hex(), encoding="utf-8")
    journal("Signature des versions : clé créée sur ce poste (signature_cle.txt). Ne la donne jamais à personne.", "ok")
    try:
        e = Path("E:/MapGab_sauvegarde_cle")
        if Path("E:/").exists():
            e.mkdir(exist_ok=True)
            shutil.copy2(CLE, e / CLE.name)
            journal("Copie de secours de la clé de signature : E:\\MapGab_sauvegarde_cle (à garder pour toi).", "ok")
    except Exception:  # noqa
        pass
    return k


def _manifeste_signe(local, distant, jeton, journal):
    """Octets de signature_version.json pour ces fichiers. Garde le manifeste déjà publié s'il est identique
    (pas de nouvelle publication pour rien). None si la clé ne correspond pas à celle des autres postes."""
    from . import signature as SG
    k = _cle_secrete(journal)
    pub = SG.cle_publique(k).hex()
    if not CLE_PUB_F.exists():
        CLE_PUB_F.write_text(pub, encoding="utf-8")
    if CLE_PUBLIQUE and pub != CLE_PUBLIQUE:
        journal("Publication GitHub bloquée : la clé de signature de ce poste n'est pas celle que connaissent les "
                "autres MapGab (signature_cle.txt remplacée ?). Rien n'est envoyé.", "danger")
        return None
    fichiers = {r: o for r, o in local.items() if r != MANIFESTE}
    empreintes = {r: SG.empreinte(o) for r, o in sorted(fichiers.items())}
    if distant.get(MANIFESTE):
        try:
            ancien = json.loads(base64.b64decode(_api(f"/repos/{DEPOT}/git/blobs/{distant[MANIFESTE]}", jeton=jeton)["content"]))
            if ancien.get("fichiers") == empreintes and SG.controler_manifeste(ancien, pub):
                return json.dumps(ancien, ensure_ascii=False, indent=0, sort_keys=True).encode("utf-8")
        except Exception:  # noqa
            pass
    m = SG.manifeste(fichiers, k, dt.datetime.now().isoformat(timespec="seconds"))
    return json.dumps(m, ensure_ascii=False, indent=0, sort_keys=True).encode("utf-8")


def examen():
    """Avant de publier : l'assistant et les réglages repassent leur examen. Rend le premier échec, ou None."""
    import os
    import subprocess
    import sys
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    py = Path(sys.executable)
    if py.name.lower() == "pythonw.exe" and py.with_name("python.exe").exists():
        py = py.with_name("python.exe")
    for nom in ("test_assistant.py", "test_reglages.py", "test_ecran.py", "test_essai.py", "test_defauts.py", "test_liaison.py", "test_surete.py", "test_historique.py", "test_mappeur.py", "test_ailettes.py", "test_nommage.py", "test_reperes.py", "test_ethanol.py", "test_logs.py", "test_partage.py", "test_francais.py", "test_mobile.py", "test_replique.py"):
        f = RACINE / "savoir" / "tests" / nom
        if not f.exists():
            continue
        try:
            r = subprocess.run([str(py), str(f)], cwd=str(RACINE), env=env, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as e:
            return f"{nom} : {type(e).__name__}"
        if r.returncode:
            return f"{nom} : " + ((r.stdout or r.stderr).strip().splitlines() or ["échec"])[-1][:200]
    return None


def en_pause():
    """La pause se lève en supprimant le fichier, ou en y écrivant « non » (pratique à distance)."""
    try:
        return not PAUSE.read_text(encoding="utf-8-sig").strip().lower().startswith("non")
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True                                      # illisible : dans le doute, rien ne part


_PUBLIE = threading.Lock()


def publier(journal=_rien, essai=False):
    """Une publication à la fois (démarrage, fermeture et partage gardé peuvent tomber ensemble)."""
    with _PUBLIE:
        return _publier(journal, essai)


def _publier(journal=_rien, essai=False):
    if en_pause():
        journal("Publication GitHub en pause (publication_en_pause.txt) : rien n'est envoyé.", "attention")
        return None
    if not JETON.exists():
        journal("Publication GitHub : pas de jeton (publication_jeton.txt), rien n'est envoyé.", "attention")
        return None
    jeton = JETON.read_text(encoding="utf-8").strip()
    ref = _api(f"/repos/{DEPOT}/git/ref/heads/{BRANCHE}", jeton=jeton)
    tete = ref["object"]["sha"]
    etat = _etat()
    venus_dailleurs = set()
    if etat.get("publie") and etat["publie"] != tete:
        # changements faits sur GitHub par d'autres : seules les contributions communautaires (formes, profils
        # partagés, récupérés par MapGab lui-même) passent ; le reste doit d'abord être récupéré sur ce poste
        diff = _api(f"/repos/{DEPOT}/compare/{etat['publie']}...{tete}", jeton=jeton)
        autres = [f["filename"] for f in diff.get("files", []) if not f["filename"].startswith("communaute/")]
        if diff.get("status") not in ("ahead", "identical") or autres:
            journal("Publication GitHub en attente : GitHub contient des changements faits par quelqu'un d'autre ("
                    + ", ".join(autres[:5]) + "). Il faut d'abord les récupérer sur ce poste, pour ne rien écraser.", "attention")
            return None
        venus_dailleurs = {f["filename"] for f in diff.get("files", [])}
    arbre = _api(f"/repos/{DEPOT}/git/trees/{tete}?recursive=1", jeton=jeton)
    distant = {e["path"]: e["sha"] for e in arbre["tree"] if e["type"] == "blob"}

    regles = regles_privees()
    if not regles[1]:
        journal("Publication GitHub : poste_source.txt ne contient aucun mot privé à surveiller, rien n'est envoyé.", "attention")
        return None
    local = fichiers_publics(regles)
    problemes = []
    for rel, octets in local.items():
        if Path(rel).suffix.lower() in TEXTE:
            try:
                problemes += controler(rel, octets.decode("utf-8"), regles)
            except UnicodeDecodeError:
                pass
    if problemes:
        journal("Publication GitHub bloquée (rien n'est envoyé) : " + " ; ".join(problemes[:5]), "danger")
        return None

    # ---- signature de la version ----
    try:
        m = _manifeste_signe(local, distant, jeton, journal)
    except Exception as e:  # noqa
        journal(f"Publication GitHub bloquée : signature impossible ({e}). Rien n'est envoyé.", "danger")
        return None
    if m is None:
        return None
    local[MANIFESTE] = m

    changes = []
    for rel, octets in sorted(local.items()):
        sha = distant.get(rel)
        if sha == _sha_blob(octets) or rel in venus_dailleurs:   # une contribution récente n'est pas écrasée
            continue
        if sha:   # même contenu à l'encodage près (BOM, fins de ligne Windows) : rien à publier
            ancien = base64.b64decode(_api(f"/repos/{DEPOT}/git/blobs/{sha}", jeton=jeton)["content"])
            if _normal(ancien) == _normal(octets):
                continue
        changes.append(rel)
    supprimes = sorted(p for p in distant if p.startswith("mapgab/") and p not in local
                       and Path(p).suffix in (".py", ".js", ".html", ".css")
                       and not (RACINE / p).exists())
    if not changes and not supprimes:
        if not etat.get("publie"):
            _sauver_etat({**etat, "publie": tete})
        return []
    if essai:
        return changes + [f"(supprimé) {p}" for p in supprimes]
    rate = examen() if any(c.endswith((".py", ".json")) and c != MANIFESTE for c in changes) else None
    if rate:
        journal(f"Publication GitHub bloquée : l'examen automatique a échoué ({rate}). Rien n'est envoyé.", "danger")
        return None

    if "mobile/apk.json" in changes:             # l'APK d'abord, son annonce ensuite : personne ne tombe sur un lien vide
        from . import apk
        if not apk.publier(_api, jeton, journal):
            return None

    entrees = []
    for rel in changes:
        b = _api(f"/repos/{DEPOT}/git/blobs", "POST", {"content": base64.b64encode(local[rel]).decode(),
                                                        "encoding": "base64"}, jeton)
        entrees.append({"path": rel, "mode": "100644", "type": "blob", "sha": b["sha"]})
    entrees += [{"path": p, "mode": "100644", "type": "blob", "sha": None} for p in supprimes]
    commit_tete = _api(f"/repos/{DEPOT}/git/commits/{tete}", jeton=jeton)
    nouvel_arbre = _api(f"/repos/{DEPOT}/git/trees", "POST",
                        {"base_tree": commit_tete["tree"]["sha"], "tree": entrees}, jeton)
    noms = [Path(p).name for p in changes + supprimes]
    message = (f"Mise à jour automatique : {', '.join(noms[:8])}" + (f" et {len(noms) - 8} autres" if len(noms) > 8 else ""))
    commit = _api(f"/repos/{DEPOT}/git/commits", "POST",
                  {"message": message, "tree": nouvel_arbre["sha"], "parents": [tete]}, jeton)
    _api(f"/repos/{DEPOT}/git/refs/heads/{BRANCHE}", "PATCH", {"sha": commit["sha"], "force": False}, jeton)
    _sauver_etat({**etat, "publie": commit["sha"], "date_publication": dt.datetime.now().isoformat(timespec="seconds")})
    journal(f"MapGab publié sur GitHub : {len(changes)} fichier(s) mis à jour"
            + (f", {len(supprimes)} supprimé(s)" if supprimes else "") + ". Tout le monde le recevra à son prochain démarrage.", "ok")
    return changes + supprimes


# =============================================================================================================
# Autres postes : mise à jour
# =============================================================================================================
def _proteges(rel):
    return rel.startswith(PROTEGES) or "__pycache__" in rel


def mettre_a_jour(journal=_rien):
    if SOURCE.exists() or DESACTIVE.exists():
        return None
    sha = _http(f"{API}/repos/{DEPOT}/commits/{BRANCHE}", accept="application/vnd.github.sha", delai=20).decode().strip()
    etat = _etat()
    if not re.fullmatch(r"[0-9a-f]{40}", sha) or sha == etat.get("version"):
        return []
    archive = zipfile.ZipFile(io.BytesIO(_http(f"https://codeload.github.com/{DEPOT}/zip/{sha}", delai=180)))
    nouveaux = {}
    for nom in archive.namelist():
        if nom.endswith("/"):
            continue
        rel = nom.split("/", 1)[1]
        if rel and not _proteges(rel):
            nouveaux[rel] = archive.read(nom)
    if "mapgab/lanceur.py" not in nouveaux or "mapgab/serveur.py" not in nouveaux:
        raise RuntimeError("archive GitHub incomplète")
    if CLE_PUBLIQUE:                                # version signée : seuls les fichiers signés s'installent
        from . import signature as SG
        try:
            m = json.loads(nouveaux.get(MANIFESTE, b"{}").decode("utf-8"))
        except ValueError:
            m = {}
        pb = SG.controler_version(nouveaux, m, CLE_PUBLIQUE)
        if pb:
            if etat.get("refusee") != sha:
                journal("Mise à jour NON installée : elle n'est pas signée par le poste source ("
                        + " ; ".join(pb[:3]) + (f" ; +{len(pb) - 3}" if len(pb) > 3 else "")
                        + "). MapGab garde sa version actuelle et réessaiera plus tard.", "attention")
                _sauver_etat({**etat, "refusee": sha})
            return []
        signes = m.get("fichiers") or {}
        nouveaux = {r: o for r, o in nouveaux.items()            # rien d'inconnu : liste signée + données partagées
                    if r in signes or r == MANIFESTE or (r.startswith(SG.CONTRIBUTIONS) and r.endswith((".json", ".md")))}
    for rel, octets in nouveaux.items():            # rien n'est installé si une seule pièce est cassée
        if rel.endswith(".py"):
            compile(octets.decode("utf-8"), rel, "exec")

    dossier = SAUVEGARDES / dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    changes, attente = [], []
    for rel, octets in sorted(nouveaux.items()):
        dest = RACINE / rel
        if dest.exists() and _normal(dest.read_bytes()) == _normal(octets):
            continue
        if rel in EN_COURS:
            attente.append(rel)
            continue
        if dest.exists():
            (dossier / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, dossier / rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".maj")
        tmp.write_bytes(octets)
        tmp.replace(dest)
        changes.append(rel)
    for rel in etat.get("fichiers", []):            # fichiers retirés de MapGab (code seulement)
        f = RACINE / rel
        if rel not in nouveaux and rel.startswith("mapgab/") and f.exists():
            (dossier / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), dossier / rel)
            changes.append(rel)
    _sauver_etat({**etat, "version": sha, "date": dt.datetime.now().isoformat(timespec="seconds"),
                  "fichiers": sorted(nouveaux)})
    for vieux in sorted(SAUVEGARDES.glob("*"))[:-3] if SAUVEGARDES.exists() else []:
        shutil.rmtree(vieux, ignore_errors=True)
    if attente:
        journal("Nouveau lanceur disponible (" + ", ".join(attente) + ") : retélécharger MapGab sur GitHub pour l'avoir.", "attention")
    if changes:
        if not any(r.startswith("mapgab/") for r in changes):
            (RACINE / "mapgab" / "__init__.py").touch()     # redémarrage pour prendre en compte le reste
        journal(f"Mise à jour de MapGab téléchargée ({len(changes)} fichier(s)) : redémarrage dès que MapGab est libre.", "ok")
    return changes


INTERVALLE = 30 * 60          # MapGab ouvert longtemps : nouvelle vérification toutes les 30 minutes


def demarrer(journal=_rien, attente=20):
    """Lancé au démarrage de MapGab, en arrière-plan. Chez les utilisateurs, la vérification recommence toutes les
    30 minutes : une mise à jour publiée pendant que MapGab est ouvert s'installe sans avoir à le relancer (le
    redémarrage attend que MapGab soit inoccupé et que les modifications soient enregistrées)."""
    time.sleep(attente)
    premier = True
    while True:
        try:
            if SOURCE.exists():
                if premier:
                    try:                                 # packs venus des autres MapGab, contrôlés avant d'entrer
                        from . import packs
                        packs.collecter(journal)
                    except Exception as e:  # noqa
                        journal(f"Map packs partagés non mis à jour : {e}", "attention")
                    publier(journal)
            else:
                mettre_a_jour(journal)
        except Exception as e:  # noqa — pas de réseau, GitHub indisponible… on réessaiera plus tard
            if premier:
                journal(f"Mise à jour automatique : {e}", "attention")
        premier = False
        if SOURCE.exists():
            return
        time.sleep(INTERVALLE)


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "essai":
        print(publier(essai=True))
    else:
        print(publier() if SOURCE.exists() else mettre_a_jour(print))
