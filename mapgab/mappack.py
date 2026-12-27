"""Map packs : export des cartes de MapGab en map pack WinOLS (.kp) ou TunerPro (.xdf), et lecture des .kp.

S'appuie sur xdfkit (moteur de nyetlabs, version XDFKIT-TH d'AlexDev-TH), licence LGPL-3.0, utilisé tel quel
comme programme séparé : MapGab\\outils\\xdfkit\\xdfkit.exe (licence et adresse des sources à côté).

Disposition EDC15/16/17 (vérifiée par aller-retour) : les données sont rangées axe X par axe X (axe Y le plus
rapide) : rows = nx lignes stockées de cols = ny cellules ; dans WinOLS l'axe X de MapGab (souvent le régime)
apparaît donc en lignes."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from . import profils as P

RACINE = Path(__file__).resolve().parent.parent
EXE = RACINE / "outils" / "xdfkit" / ("xdfkit.exe" if sys.platform == "win32" else "xdfkit")

UNITES = {"couple": "Nm", "quantite": "mg/cp", "lambda": "lambda", "turbo": "mbar", "rail": "bar", "duree": "us"}
ECHELLE_ROLE = {"demande_conducteur": "couple", "limiteur_couple": "couple", "couple_vers_quantite": "quantite",
                "limiteur_fumee": "lambda", "consigne_turbo": "turbo", "turbo_max": "turbo",
                "consigne_rail": "rail", "duree_injection": "duree"}
DOSSIERS = {"demande_conducteur": "Couple", "limiteur_couple": "Couple", "couple_vers_quantite": "Injection",
            "duree_injection": "Injection", "limiteur_fumee": "Fumée", "consigne_turbo": "Turbo",
            "turbo_max": "Turbo", "consigne_rail": "Rail"}


def disponible():
    return EXE.exists()


def _run(args, timeout=120):
    r = subprocess.run([str(EXE), *args], capture_output=True, text=True, timeout=timeout,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "xdfkit a échoué").strip()[-400:])
    return r.stderr.strip()


def _txt(t):
    """WinOLS stocke le texte en ISO-8859-15 : on remplace ce qu'il ne connaît pas."""
    t = (t or "").replace("→", "->").replace("λ", "lambda").replace("µ", "u").replace("’", "'").replace("…", "...")
    return t.encode("iso-8859-15", "replace").decode("iso-8859-15").replace("?", "?")


def _axe(adr, endian):
    return {"source": "image", "stored": "absolute", "address": f"0x{adr:X}",
            "data": {"bits": 16, "endian": endian},
            "value": {"conversion": {"factor": 1.0, "offset": 0.0}, "precision": 0, "units": ""}}


def modele(cartes, profil, nom_projet, sw="", noms=None):
    """Modèle xdfkit (schema 1) des cartes trouvées par MapGab, nommées et rangées par dossier. noms : voir nommage.py."""
    noms = noms or {}
    roles = {}
    for role in P.ROLES:
        for off in P.adresses(profil or {}, role):
            roles[off] = role
    noms_dossiers, objets = [], []

    def dossier(nom):
        if nom not in noms_dossiers:
            noms_dossiers.append(nom)
        return noms_dossiers.index(nom) + 2               # 0 et 1 = « My maps » et « Hexdump » de WinOLS

    vus = set()
    for c in cartes:
        role = roles.get(c.offset) or roles.get(c.data_offset)
        e = "big" if c.endian == ">" else "little"
        lib = P.ROLES[role][0] if role else ""
        nom = c.nom or f"CARTE_{c.offset:06X}"
        if role and nom.startswith("CARTE_"):
            nom = f"{lib} {c.offset:06X}"
        nm = noms.get(c.offset) or {}
        if nm.get("niveau"):
            nom = nm["nom"]
        cle = nom
        while cle in vus:
            cle += "_"
        vus.add(cle)
        ech = ECHELLE_ROLE.get(role)
        f = P.ECHELLES[ech] if ech else 1.0
        if nm.get("type"):                                  # nom trouvé par MapGab : son dossier, son unité, son niveau
            cat, f = nm["dossier"], nm["facteur"]
        elif role:
            cat = DOSSIERS.get(role, "Identifiées")
        elif not nom.startswith("CARTE_"):
            cat = "Identifiées (" + (nom.split("_")[0] if "_" in nom else "autres") + ")"
        else:
            cat = "Détectées (à identifier)"
        ax = c.offset + (4 if c.format == "A" else 2)
        o = {"key": _txt(cle), "id": _txt(cle), # WinOLS affiche « description » dans sa colonne Nom (« id » n'est visible que dans les propriétés)
             "description": _txt(f"{nom} [{nm['niveau']}]" if nm.get("niveau") else lib or (c.categorie or "")),
             "categories": [dossier(cat)],
             "address": f"0x{c.data_offset:X}", "data": {"bits": 16, "endian": e},
             "value": {"conversion": {"factor": f, "offset": 0.0}, "precision": 3 if ech == "lambda" else
                       (2 if ech == "quantite" or f < .1 else 1 if f < 1 else 0), "units": _txt(nm.get("unite") or UNITES.get(ech, ""))}}
        if c.ny <= 1:
            o.update(shape="1d", rows=1, cols=c.nx, x=_axe(ax, e))
        else:
            ay = ax + 2 * c.nx + (0 if c.format == "A" else 2)
            # lignes stockées = points de l'axe X (régime…), cellules d'une ligne = axe Y : disposition 2D standard,
            # lue pareil par toutes les versions (le « 2D inverse » de WinOLS n'est pas confirmé partout)
            o.update(shape="2d", rows=c.nx, cols=c.ny, x=_axe(ay, e), y=_axe(ax, e))
        objets.append(o)
    return {"schema": "xdfkit-model/1", "project": {"name": _txt(nom_projet[:60]), "version": sw or ""},
            "provenance": {"format": "image", "origin": "detected"},
            "categories": [{"id": i + 2, "name": _txt(n)} for i, n in enumerate(noms_dossiers)], "objects": objets}


def exporter(cartes, profil, image: bytes, sortie: Path, sw="", noms=None):
    """Écrit le map pack (.kp WinOLS ou .xdf TunerPro selon l'extension). Renvoie (chemin, avertissements)."""
    if not disponible():
        raise RuntimeError("xdfkit absent (MapGab\\outils\\xdfkit)")
    sortie = Path(sortie)
    fmt = "xdf" if sortie.suffix.lower() == ".xdf" else "kp"
    with tempfile.TemporaryDirectory() as t:
        mj, img = Path(t) / "modele.json", Path(t) / "image.bin"
        mj.write_text(json.dumps(modele(cartes, profil, sortie.stem, sw, noms), ensure_ascii=False), encoding="utf-8")
        args = ["-f", fmt, "--force", str(mj), str(sortie)]
        if fmt == "xdf":
            img.write_bytes(image)
            args[0:0] = ["-i", str(img)]
        avert = _run(args)
    return sortie, avert


def convertir(xdf, sortie):
    """Map pack partagé (.xdf) → .kp WinOLS."""
    if not disponible():
        raise RuntimeError("xdfkit absent (MapGab\\outils\\xdfkit)")
    with tempfile.TemporaryDirectory() as t:
        x = Path(t) / "pack.xdf"
        x.write_text(_txt(Path(xdf).read_text(encoding="utf-8")), encoding="utf-8")
        _run(["-f", "kp", "--force", str(x), str(sortie)])
    return Path(sortie)


def lire_kp(chemin):
    """Map pack WinOLS (.kp) → définition XDF lue par MapGab (via une conversion xdfkit)."""
    from . import definitions as D
    if not disponible():
        return None
    with tempfile.TemporaryDirectory() as t:
        x = Path(t) / "pack.xdf"
        try:
            _run(["-f", "xdf", "--force", str(chemin), str(x)])
        except Exception:  # noqa — KP illisible : on l'ignore
            return None
        return D.lire_xdf(x)
