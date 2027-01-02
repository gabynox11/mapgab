"""Essence ou diesel, turbo ou atmosphérique : ce que le moteur ouvert possède vraiment, pour ne jamais demander un log
(turbo, rampe commune, fumée…) sur une pièce qu'il n'a pas. Un doute reste un doute (None) : rien n'est alors retiré."""
import re

TURBO = re.compile(r"TFSI|\bTSI\b|T-?JET|\bTHP\b|\bTCE\b|\bTBI\b|T-?GDI|ECO ?BOOST|PURETECH (?:1[1-9]\d|2\d\d)|BI-?TURBO|TURBO|KOMPRESSOR|SUPERCHARGED|COMPRESSEUR|\b\d[.,]\d ?T\b", re.I)
ATMO = re.compile(r"\bMPI\b|\bMPFI\b|\bHTP\b|ATMO|(?<!T)\bFSI\b|\bVTI\b|TWIN ?SPARK|\bJTS\b|\bSDI\b", re.I)
DIRECTE = re.compile(r"T?FSI|\bTSI\b|GDI|\bTHP\b|\bJTS\b|ECO ?BOOST", re.I)
ECU_DIRECT = re.compile(r"\bMED|\bMEVD|\bMG1|SIMOS ?(?:[89]|1\d)", re.I)             # essence à injection directe : rampe haute pression
ECU_INDIRECT = re.compile(r"\bME ?[1-7]\.|\bM[1-5]\.\d|SIMOS ?[2-7](?!\d)|\bIAW|\bMS4\d", re.I)
ROLES_TURBO = {"consigne_turbo", "turbo_max"}
ROLES_DIESEL = {"limiteur_fumee", "couple_vers_quantite", "duree_injection", "consigne_air_egr"}


def _base(v, indirecte):
    """Turbo ou non d'après la base ouverte : seulement si toutes les versions possibles sont d'accord."""
    m = re.match(r"\s*([0-8])[.,](\d)(?!\d)", v.get("moteur") or "")            # le moteur écrit prime : la fiche peut garder une cylindrée par défaut
    cyl = int(m.group(1)) * 1000 + int(m.group(2)) * 100 if m else v.get("cylindree")
    if not (v.get("marque") and v.get("modele") and cyl):
        return None
    from . import base_vehicules as BV
    avis = set()
    for r in BV.versions(v["marque"], v["modele"], cyl, v.get("puissance"), "essence", v.get("annee")):
        nom = r["engine_label"] or ""
        if indirecte and DIRECTE.search(nom):                       # ce calculateur ne sait pas piloter une injection directe
            continue
        nm, cc = BV._num(r["torque_nm"]), BV._num(r["displacement_cc"])
        if TURBO.search(nom):
            avis.add(True)
        elif nm and cc:
            avis.add(False if nm / cc * 1000 <= 115 else True if nm / cc * 1000 >= 135 else None)
    return avis.pop() if len(avis) == 1 else None


def type_moteur(carburant, vehicule=None, ecu=""):
    """{carburant, turbo, directe} : True, False, ou None si rien ne le prouve. Ce que dit le véhicule passe avant la base."""
    v = vehicule or {}
    texte = " ".join(str(v.get(k) or "") for k in ("modele", "moteur"))
    turbo = True if TURBO.search(texte) else False if ATMO.search(texte) else None
    if carburant != "essence":
        return {"carburant": carburant, "turbo": False if turbo is False else True, "directe": True}
    indirecte = bool(ECU_INDIRECT.search(ecu or "")) and not ECU_DIRECT.search(ecu or "")
    directe = True if ECU_DIRECT.search(ecu or "") or DIRECTE.search(texte) else False if indirecte else None
    if turbo is None:
        turbo = _base(v, indirecte)
    return {"carburant": "essence", "turbo": turbo, "directe": directe}


def absents(t):
    """Rôles de cartes que ce moteur n'a pas : jamais demandés, ni comptés comme manquants."""
    t, r = t or {}, set()
    if t.get("carburant") == "essence":
        r |= ROLES_DIESEL
        if t.get("directe") is False:
            r.add("consigne_rail")
    if t.get("turbo") is False:
        r |= ROLES_TURBO
    return r


def nom(t):
    t = t or {}
    return (t.get("carburant") or "?") + {True: " turbo", False: " atmosphérique"}.get(t.get("turbo"), "" if t.get("carburant") == "diesel" else " (turbo ou atmosphérique : non précisé)")


def note(t):
    """Une phrase pour l'écran des logs. Vide pour un diesel turbo : rien ne change."""
    if not absents(t):
        return ""
    sans = (["turbo"] if t.get("turbo") is False else []) + (["rampe commune"] if t.get("directe") is False else []) + \
           (["fumée", "quantité de gazole"] if t.get("carburant") == "essence" else [])
    s = f"Moteur {nom(t)} : pas de log {', '.join(sans)}."
    if t.get("carburant") == "essence":
        s += " Les stages de MapGab sont réglés pour le diesel turbo" + (" et, sans turbo, le gain possible reste faible." if t.get("turbo") is False else ".")
        s += " Une essence demande aussi l'avance à l'allumage et la richesse, que ces logs ne vérifient pas."
    return s


def adapter(etape, t):
    """Copie d'une étape de log sans les cartes que ce moteur n'a pas. None si elle n'a plus de raison d'être."""
    roles = [r for r in etape["roles"] if r not in absents(t)]
    if not roles:
        return None
    e = {**etape, "roles": roles}
    if (t or {}).get("carburant") != "essence":
        return e
    if "limiteur_couple" in roles:
        e.update(titre="Pleine charge : limiteur de couple", signaux=["regime", "pedale", "couple_dem", "charge", "air_mes"],
                 cles=["regime", "pedale", "couple_dem"])
    else:
        e["signaux"] = list(dict.fromkeys("charge" if s in ("quantite", "quantite_dem") else s for s in etape["signaux"]))
    return e
