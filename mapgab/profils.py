"""Profils calculateur : quelle carte joue quel rôle, avec quelles unités, + paramètres moteur.
Un profil est un fichier JSON dans le dossier 'profils', retrouvé automatiquement par n° de logiciel."""
import json
import re
from pathlib import Path

DOSSIER = Path(__file__).resolve().parent.parent / "profils"

# rôle -> (libellé, multiple ?, obligatoire pour le banc ?)
ROLES = {
    "demande_conducteur": ("Demande conducteur (couple vs pédale/régime)", True, True),
    "limiteur_couple": ("Limiteur de couple (vs régime)", False, True),
    "couple_vers_quantite": ("Conversion couple → quantité", False, True),
    "limiteur_fumee": ("Limiteur de fumée (lambda mini)", True, True),
    "consigne_turbo": ("Consigne de pression turbo", False, True),
    "turbo_max": ("Pression turbo maxi (vs pression atmo)", False, False),
    "consigne_rail": ("Consigne pression rail", False, False),
    "duree_injection": ("Durée d'injection (µs)", False, False),
    "consigne_ralenti": ("Consigne de régime de ralenti (vs température moteur)", True, False),
    "limiteur_vitesse": ("Limiteur de vitesse maxi du véhicule (Vmax)", True, False),
    "consigne_air_egr": ("Consigne de masse d'air (régulation EGR)", True, False),
    "linearisation_capteur": ("Linéarisation de capteur (pression, débit, température)", True, False),
}
# Reconnues et nommées pour comprendre la carto, mais jamais modifiées par MapGab (stage, IA, bibliothèque, édition) :
# MapGab ne fait aucune suppression ni désactivation EGR / FAP / AdBlue, et ne fausse pas les capteurs.
LECTURE_SEULE = {"consigne_air_egr", "linearisation_capteur"}

MOTEUR_DEFAUT = {
    "nom": "Diesel 4 cylindres", "cylindres": 4, "cylindree_cm3": 1910, "rendement_volumetrique": 0.92,
    "t_admission_c": 45, "pertes_transmission": 0.15, "limite_embrayage_nm": 400, "egt_max_c": 780,
    "rail_max_bar": 1600, "angle_injection_max_deg": 32, "lambda_mini": 1.05,
    "turbo_max_mbar": 2600, "t_air_max_c": 60, "palier_valide": 0,
    "puissance_origine_ch": None, "couple_origine_nm": None, "depassement_limites_pct": 5, "regime_min": 1000, "regime_max": 5500, "pas_regime": 250,
    "regime_max_gain": 5000, "rendement_maxi": 0.39,
}

# Échelles : valeur réelle = brute × facteur
ECHELLES = {"couple": 0.1, "quantite": 0.01, "lambda": 0.001, "air": 0.1, "turbo": 1.0,
            "rail": 0.1, "rail_axe": 0.1, "duree": 1.0, "patm": 1.0}

# Profils fournis avec MapGab. La version publique n'en contient aucun : les adresses tirées d'un DAMOS ou d'un
# A2L constructeur ne sont pas redistribuables. Chacun complète son profil dans l'onglet Profil, et les profils
# vérifiés à la main peuvent être partagés dans communaute/profils (voir CONTRIBUER.md).
PROFILS_INTEGRES = {}


def numero_logiciel(data: bytes):
    """Identifiant du logiciel : n° Bosch 1037…, sinon n° de pièce VAG + jeu de données (Siemens/Continental, Delphi…).
    Ces textes ne changent pas quand on modifie la carto : l'original et ses versions modifiées gardent le même."""
    m = re.search(rb"1037\d{6}", data)
    if m:
        return m.group().decode()
    piece = re.search(rb"(?<![0-9A-Z])0[0-9A-Z]{2}9(?:06|07)\d{3}[A-Z]{0,3}(?![0-9A-Z])", data)
    jeu = re.search(rb"EV_[A-Z0-9]{6,30}", data)
    if piece or jeu:
        return "_".join(x.group().decode() for x in (piece, jeu) if x)
    return None


def cle_fichier(data: bytes):
    """Clé de secours quand aucun numéro n'est lisible : empreinte de la zone programme (début du fichier)."""
    import hashlib
    return numero_logiciel(data) or "f_" + hashlib.sha1(data[:0x10000]).hexdigest()[:10]


def charger(data: bytes):
    sw = cle_fichier(data)
    if sw:
        f = DOSSIER / f"{sw}.json"
        if f.exists():
            p = json.loads(f.read_text(encoding="utf-8"))
            p["moteur"] = {**MOTEUR_DEFAUT, **p.get("moteur", {})}
            return sw, p
        if sw in PROFILS_INTEGRES:
            return sw, json.loads(json.dumps(PROFILS_INTEGRES[sw]))
    return sw, {"nom": f"Profil à compléter ({sw or 'logiciel inconnu'})", "cartes": {}, "moteur": dict(MOTEUR_DEFAUT)}


def confirmer(profil, role=None, adresse=None):
    """Une supposition de MapGab devient sûre (validée par un log ou par l'utilisateur). Sans rôle : toutes."""
    auto = profil.get("auto") or {}
    if role is None:
        profil["auto"] = {}
    elif role in auto:
        auto[role] = [a for a in auto[role] if adresse is not None and int(a, 16) != adresse]
        if not auto[role]:
            del auto[role]


def sans_suppositions(profil):
    """Le profil à garder : les cartes que MapGab a seulement devinées (« auto ») n'y sont pas. Elles sont retrouvées à chaque
    ouverture ; enregistrées, elles passeraient ensuite pour certaines, et le log qui les vérifie ne serait plus proposé."""
    auto = {r: {int(a, 16) for a in l} for r, l in (profil.get("auto") or {}).items()}
    cartes = {}
    for r, v in (profil.get("cartes") or {}).items():
        if r in auto:
            v = [a for a in v if int(a, 16) not in auto[r]] if isinstance(v, list) else ("" if v and int(v, 16) in auto[r] else v)
            if not v:
                continue
        cartes[r] = v
    return {**{k: v for k, v in profil.items() if k != "auto"}, "cartes": cartes}


def sauver(sw: str, profil: dict):
    profil = sans_suppositions(profil)
    DOSSIER.mkdir(exist_ok=True)
    (DOSSIER / f"{sw or 'inconnu'}.json").write_text(json.dumps(profil, ensure_ascii=False, indent=1), encoding="utf-8")


def adresses(profil, role):
    v = profil.get("cartes", {}).get(role)
    if not v:
        return []
    return [int(x, 16) for x in (v if isinstance(v, list) else [v])]


def manquants(profil):
    return [r for r, (_, _, obl) in ROLES.items() if obl and not adresses(profil, r)]


REGIME_MAX_AUTORISE = 5500


def regime_gain(M):
    """Régime jusqu'où les recettes ajoutent du couple (5500 tr/min au plus)."""
    return int(min(REGIME_MAX_AUTORISE, max(3500, M.get("regime_max_gain") or 5000)))
