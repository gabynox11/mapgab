"""Code de marque inconnu : recherche de sa définition sur Internet, puis mémoire (une seule recherche par code et par voiture).
Beaucoup de sites donnent un même texte pour toutes les marques : une page ne compte que si elle parle de cette marque ET donne un libellé
juste après le code. Deux pages d'accord sur le même système = « recoupé » ; une seule = « à confirmer » ; pas d'accord = on le dit."""
import datetime as dt
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlparse

from .defauts import CODE, GROUPES, groupe, sans_accent

MEMOIRE = Path(__file__).resolve().parents[2] / "bibliotheque" / "codes_web.json"
VERSION = 4                          # façon de lire les pages : une recherche ratée par une version plus ancienne est refaite
RETENTER_J = 30                      # recherche restée sans réponse : nouvel essai après un mois
# sites « dictionnaire » : le même texte est servi quelle que soit la marque
DICTIONNAIRES = ("carverif", "auto-doc", "autodoc", "go-parts", "avtotachki", "diagnostictrouble", "ipeindia", "dtcdecode", "engine-codes", "obd-codes", "autocodes", "klavkarr",
                 "scribd", "pinterest", "youtube", "facebook", "tiktok")
SYSTEMES = [("DPF", r"filtre a particule|\bfap\b|\bdpf\b|additif|eolys|suie|particulate"), ("ADBLUE", r"adblue|\bscr\b|\buree\b|reductant"), ("NOX", r"\bnox\b"),
            ("GLOW", r"pre-?chauffage|post-?chauffage|bougies? de pre|glow plug|preheat"), ("EGR", r"\begr\b|recirculation"),
            ("TURBO", r"turbo|suraliment|wastegate|geometrie variable|\bboost\b"), ("SWIRL", r"swirl|volets? d.admission|volet collecteur|tubulure"),
            ("RAIL", r"capteur (de )?(haute )?pression (de )?(rampe|rail|carburant|gasoil|gazole)|rail pressure sensor"),
            ("REGP", r"haute pression|pression (de |du )?(rampe|rail|carburant|gasoil|gazole)|regulateur (de )?(pression|debit)|fuel pressure|rail pressure"),
            ("INJ", r"injecteur|injector"), ("FUELPUMP", r"pompe (a |de )?(carburant|essence|gavage)|fuel pump"), ("O2", r"sonde (lambda|a oxygene|o2)|oxygen sensor"),
            ("CAT", r"catalyseur|catalyst"), ("COIL", r"bobine|allumage|ignition"), ("MISFIRE", r"rates? (de combustion|d.allumage)|misfire"),
            ("CLIM", r"thermoplongeur|chauffage (additionnel|habitacle)|rechauffeur (d.eau|additionnel)"), ("CRANK", r"vilebrequin|\bpmh\b|crankshaft|regime moteur"), ("CAM", r"arbre a cames|camshaft"), ("MAF", r"debitmetre|debit d.air|air flow"),
            ("COOLPUMP", r"circuit de refroidissement|by-?pass|liquide de refroidissement|coolant"), ("ECT", r"temperature (d.eau|moteur|du liquide)"),
            ("THROTTLE", r"papillon|throttle"), ("TPS", r"pedale (d.)?acceler|accelerator"), ("BRAKE", r"contacteur (de )?(frein|stop)|brake switch"),
            ("CLUTCH", r"contacteur (d.)?embrayage|clutch"), ("CRUISE", r"regulateur de vitesse|cruise"), ("FAN", r"ventilateur|groupe moto|cooling fan"),
            ("AC", r"climatisation|compresseur de clim|refrigerant"), ("IMMO", r"antidemarrage|immobili"), ("SHIFT", r"boite de vitesses|electrovanne de sequence|gearbox|transmission"),
            ("VSS", r"vitesse (du )?vehicule|vehicle speed"), ("CAN", r"multiplex|\bcan\b|communication"), ("VOLT", r"tension (batterie|d.alimentation)|battery voltage"),
            ("ECU", r"calculateur|\becu\b|checksum"), ("EVAP", r"canister|purge|\bevap\b"), ("GEN", r"capteur|circuit|electrovanne|relais|sensor")]
# sites qui ont une page par code ET par marque, à une adresse prévisible : lus directement, sans moteur de recherche
DIRECTS = {"icarsoft-france.fr": "https://www.icarsoft-france.fr/pages/code-defaut/code-defaut-{m}-{c}", "cardiag.me": "https://www.cardiag.me/obd2-fr/{c}-{m}/"}
MARQUES_URL = {"FIAT": ["alfa-romeo", "fiat", "lancia"], "VAG": ["volkswagen", "audi", "seat", "skoda", "seat-skoda"], "PSA": ["peugeot", "citroen"], "RENAULT": ["renault", "dacia"],
               "BMW": ["bmw", "mini"], "MERCEDES": ["mercedes-benz", "mercedes", "smart"], "TOYOTA": ["toyota", "lexus"], "KIA": ["kia", "hyundai"],
               "JAGUAR": ["land-rover", "jaguar"], "CHRYSLER": ["jeep", "chrysler", "dodge"]}
_verrou = threading.Lock()


def systeme(texte):
    t = sans_accent(texte)
    return next((k for k, r in SYSTEMES if re.search(r, t)), "")


# ---------- mémoire ----------
def _lire():
    try:
        d = json.loads(MEMOIRE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _ecrire(d):
    MEMOIRE.parent.mkdir(parents=True, exist_ok=True)
    tmp = MEMOIRE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(MEMOIRE)


def modele_net(m):
    return " ".join(re.findall(r"[a-z0-9.]+", sans_accent(m)))[:40]


def _cle(code, grp, modele):
    return f"{grp}|{modele_net(modele)}|{code[:5].upper()}"


def souvenir(code, marque, modele=""):
    """Définition gardée pour cette voiture, sinon pour la marque (alors signalée comme trouvée sur un autre modèle)."""
    grp, d = groupe(marque), _lire()
    if not grp:
        return None
    e = d.get(_cle(code, grp, modele))
    if e and (e.get("libelle") or e.get("rejete")):       # trouvée par une version moins sûre et jamais confirmée : montrée, mais recherchée à nouveau
        return {**e, "perime": True} if e.get("libelle") and e.get("fiabilite") != "confirme" and e.get("v", 1) < VERSION else e
    if e and e.get("v", 1) >= VERSION and (dt.date.today() - dt.date.fromisoformat(e["date"])).days < RETENTER_J:
        return e
    autres = [v for k, v in d.items() if k.startswith(grp + "|") and k.endswith("|" + code[:5].upper()) and v.get("libelle") and v.get("fiabilite") != "faible"]
    return {**autres[0], "autre_modele": autres[0].get("modele") or "sans modèle précisé"} if autres else None


def noter(code, marque, modele, avis):
    """Avis de l'utilisateur : « juste » (vérifié à la valise) ou « faux » (oublié et plus jamais proposé tel quel)."""
    with _verrou:
        d, k = _lire(), _cle(code, groupe(marque), modele)
        e = d.get(k) or souvenir(code, marque, modele)
        if not e:
            return False
        e = {x: y for x, y in e.items() if x not in ("autre_modele", "perime")}
        if avis == "juste":
            e["fiabilite"] = "confirme"
        else:
            e = {"date": f"{dt.date.today()}", "libelle": "", "rejete": True, "modele": modele, "refuses": e.get("refuses", []) + [e.get("libelle", "")]}
        d[k] = e
        _ecrire(d)
    return True


# ---------- lecture des résultats ----------
def _libelles(code, texte):
    """Ce qui est écrit juste après le code : « P1351 : circuit relais… ». Une phrase ou une question n'est pas un libellé."""
    out = []
    texte = re.sub(r"\s*\n\s*", "\n", texte)
    # « P1351 Peugeot : relais préchauffage — solutions » (titre) et « le code P1351 (…) concerne le circuit de préchauffage. » (phrase)
    for m in re.finditer(rf"\b{code}\b(?: +(?:sur|chez|de|une?|votre|les|la) +| +)(?:[A-ZÉ][\w./\-]*|\d[\w.]*)(?: +[\w./\-]+){{0,4}}? *: *([^\n.?!|—]{{6,110}})", texte):
        out.append(re.split(r"\s[-–]\s|, (?:que|comment|causes|symptômes|coût)", m[1])[0])
    for ph in re.split(r"(?<=[.?!])\s+|\n", texte):
        i = re.search(rf"\b{code}\b", ph)
        if not i or ph.rstrip().endswith("?") or re.search(r"\b(j'ai|mon|ma|bonjour|merci|quelqu'un)\b", ph, re.I):
            continue
        m = re.search(r"\b(?:est défini comme|correspond (?:à|au|aux)|concerne|touche|désigne|signale|indique|signifie|renvoie (?:à|au|aux)|est lié (?:à|au|aux))\b\s*(.{6,160})", ph[i.end():i.end() + 260], re.I)
        avant = ph[i.end():i.end() + m.start()] if m else ""
        if m and not re.search(r"\b[PCBU][0-3][0-9A-F]{3}\b|\bn['e]\b|\bn'|différent|contrairement", avant, re.I) and not re.match(r"pas\b|plus\b|rien\b", m[1], re.I):
            t = re.sub(r"^(?:généralement |souvent |que |« ?|un[e]? |le |la |les |l'|des |du |au |aux )+", "", m[1], flags=re.I)
            t = re.sub(r"^(?:défaut|dysfonctionnement|problème|anomalie|souci|panne)s?\b[^,]{0,25}?\b(?:du|de la|de l'|des|dans le|dans la|au niveau du|au niveau de la|sur le|de)\s*", "", t, flags=re.I)
            out.append(re.split(r"[.,;»]|\s(?:qui|dont|lorsque|quand|des (?:Peugeot|Renault|Citro|Alfa|Fiat|Opel)|sur (?:les|votre|une)|chez)\b", t)[0])
    out = [t for t in (re.sub(r"\s+", " ", x).strip(" .,:-–|()\"'«»") for x in out) if 6 <= len(t) <= 110 and systeme(t) not in ("", "GEN")]
    out = [t[0].upper() + t[1:] for t in out]
    for m in re.finditer(rf"\b{code}(?:-?[0-9A-F]{{2}})?\b\s*(?:[:=–—|\-]+|\(|description du d[ée]faut|correspond [àa]|signifie|,)\s*([^\n\r]{{6,220}})", texte, re.I):
        t = re.split(r"\s(?=[PCBU][0-3][0-9A-F]{3}\b)|\s[-–•|]\s*(?=statut|origine|caract)|(?<=[a-zé])\.\s|\?|;|\)\s", m[1])[0]
        t = re.sub(r"\s+", " ", t).strip(" .,:-–|()\"'«»")
        t = " ".join(t.split()[:14])
        if 8 <= len(t) <= 110 and systeme(t) and not re.search(r"\b(bonjour|merci|quelqu|esque|est-ce|j'ai|je |ma voiture|votre|signifie|que faire)\b", t, re.I):
            out.append(t[0].upper() + t[1:])
    return out


def _definition(code, texte, titre=""):
    """Page consacrée à ce code et à cette marque : titre « P1300 Fiat : capteur… », définition entre guillemets, sinon le titre de la page."""
    for ph in re.split(r"(?<=[.?!])\s+|\n", texte):
        ph = ph.strip()
        m = re.match(rf"{code} [\w\-/ ]{{2,25}} ?: ([^?]{{6,120}})$", ph)
        if not m and re.search(rf"\b{code}\b", ph):
            m = re.search(r"(?:définition|signifie|défini|correspond|libellé)[^«»]{0,40}«\s*([^»]{6,120}?)\s*»", ph)
        if m:
            t = re.sub(r"\s+", " ", m[1]).strip(" .")
            return t[0].upper() + t[1:]
    m = re.search(rf"\b{code} [\w\-/ ]{{2,25}} ?: ([^?|—]{{6,90}})", titre)
    t = re.split(r"\s[-–]\s|, (?:que|comment|causes|symptômes|coût)", m[1])[0].strip(" .…") if m else ""
    if t and not re.match(r"(?:causes?|signification|solutions?|symptômes?|comprendre|définition|que faire|comment)\b", t, re.I):
        return t[0].upper() + t[1:]
    return next(iter(_libelles(code, texte)), "")


def _directs(c, grp, marque, modele, web):
    """[pages lues avec leur définition], [[site, réponse]]. Une seule page gardée par site, la marque précise d'abord."""
    dit = sans_accent(f"{marque} {modele}")
    noms = sorted(MARQUES_URL.get(grp, [grp.lower()]), key=lambda m: m.replace("-", " ") not in dit)
    liste = [(site, m, adr.format(m=m, c=c.lower())) for site, adr in DIRECTS.items() for m in noms]
    with ThreadPoolExecutor(4) as ex:
        lues = list(ex.map(lambda x: web.lire_page(x[2], 0, 60000), liste))
    pages, dits = [], []
    for site in DIRECTS:
        rep, bon = "", False
        for (s, m, u), p in zip(liste, lues):
            if s != site or bon:
                continue
            if p.get("texte"):
                t = _definition(c, p["texte"], p.get("titre", ""))
                rep = "définition trouvée" if t else "page sans définition claire"
                if t:
                    bon = True
                    pages.append({"titre": "", "url": u, "extrait": "", "definition": t})
            elif not rep or rep == "pas de page pour ce code":
                e = str(p.get("erreur", ""))
                rep = "pas de page pour ce code" if "404" in e else "refuse la lecture automatique" if re.search(r"\b(403|429|503)\b", e) else "injoignable"
        dits.append([site, rep])
    return pages, dits


VAGUES = {"circuit", "capteur", "defaut", "defaillant", "panne", "signal", "plausible", "moteur", "calculateur", "relais", "commande", "boitier", "systeme", "erreur", "valeur", "tension",
          "coupure", "electrovanne", "ouvert", "court", "masse", "code", "sonde", "position", "dans", "pour", "avec", "gestion", "electronique", "anomalie", "incorrecte", "interne"}


def _mots(t):
    return {m[:6] for m in re.findall(r"[a-z]{5,}", sans_accent(t)) if m not in VAGUES}


def analyser(code, marque, modele, resultats):
    """Résultats de recherche [{titre, url, extrait}] -> {libelle, systeme, fiabilite, sites, autres}"""
    grp = groupe(marque)
    mots = [w for w in GROUPES[grp][1].split() if len(w) > 2 and w not in ("land", "benz")]
    pages, vus = [], set()
    for x in resultats:
        site = urlparse(x.get("url", "")).netloc.replace("www.", "")
        entier = f"{x.get('titre', '')}\n{x.get('extrait', '')}\n{x.get('texte', '')}"
        contexte = sans_accent(unquote(x.get("url", "")) + " " + entier)
        if not site or any(d in site for d in DICTIONNAIRES) or not any(re.search(rf"\b{re.escape(w)}\b", contexte) for w in mots):
            continue
        if not x.get("definition") and any(p["direct"] and p["site"] == site for p in pages):
            continue                                       # autre page d'un site déjà lu directement : pas une deuxième source
        l = [x["definition"]] if x.get("definition") else _libelles(code, entier)
        if l and x["url"].split("/latest")[0] not in vus:
            vus.add(x["url"].split("/latest")[0])
            pages.append({"site": site, "url": x["url"], "libelle": l[0], "systeme": systeme(l[0]) or "GEN", "direct": bool(x.get("definition")),
                          "modele": bool(modele_net(modele)) and all(w in contexte for w in modele_net(modele).split()[:1])})
    if not pages:
        return {"libelle": "", "sites": []}
    # mêmes systèmes, ou mêmes mots importants : ces pages disent la même chose
    groupes = []
    for p in sorted(pages, key=lambda p: p["systeme"] == "GEN"):
        g = next((g for g in groupes if any((p["systeme"] == q["systeme"] != "GEN") or _mots(p["libelle"]) & _mots(q["libelle"]) for q in g)), None)
        groupes.append([p]) if g is None else g.append(p)
    groupes.sort(key=lambda g: (g[0]["systeme"] != "GEN" or any(p["direct"] for p in g), len(g), sum(p["direct"] for p in g), sum(p["modele"] for p in g)), reverse=True)
    l, s = groupes[0], groupes[0][0]["systeme"]
    # une page consacrée à ce code et à cette marque qui dit autre chose compte toujours, sauf face à trois pages d'accord
    contre = [g[0] for g in groupes[1:] if g[0]["systeme"] != "GEN" or g[0]["direct"]]
    egal = any(g[0] in contre and (len(g) >= len(l) or (any(p["direct"] for p in g) and len(l) < 3)) for g in groupes[1:])
    fiab = "faible" if egal or (s == "GEN" and not any(p["direct"] for p in l)) else "recoupe" if len(l) >= 2 else "seule"
    best = max(l, key=lambda p: (p["direct"], p["modele"], len(p["libelle"]) <= 70, len(p["libelle"])))
    return {"libelle": best["libelle"], "systeme": s, "fiabilite": fiab, "sites": [{"site": p["site"], "url": p["url"]} for p in l[:4] + (contre[:2] if egal else [])],
            "autres": [p["libelle"] for p in contre][:3]}


def chercher(code, marque, modele="", web=None, forcer=False):
    """Mémoire d'abord, Internet ensuite. {etat: memoire | trouve | rien | hors_ligne | marque}"""
    if web is None:
        from .. import web
    g, grp = CODE.match(str(code).strip().upper()), groupe(marque)
    if not g or not grp:
        return {"etat": "marque"}
    c = g[1]
    e = None if forcer else souvenir(c, marque, modele)
    if e and not e.get("autre_modele") and not e.get("perime"):
        return {"etat": "memoire" if e.get("libelle") else "rien", **e}
    nom = GROUPES[grp][0].split(" / ")[0] if not modele else ""
    dit = f"{marque if str(marque).upper() not in GROUPES else GROUPES[grp][0].split(' / ')[0]} {modele}".strip()
    res, dits = _directs(c, grp, marque, modele, web)
    ok = any(d[1] in ("définition trouvée", "pas de page pour ce code", "page sans définition claire") for d in dits)
    moteurs = {}
    for q in (f"code défaut {c} {dit}", f"{c} {nom or dit} forum valise signification"):
        if analyser(c, marque, modele, res).get("fiabilite") == "recoupe":
            break
        r = web.rechercher(q, 10)
        for nom, rep in getattr(web, "JOURNAL", []):
            if isinstance(r, list) and "résultat" in rep:
                rep = f"{len(r)} résultats, {sum(c in (x.get('titre', '') + x.get('extrait', '') + x.get('url', '')).upper() for x in r)} sur {c}"
            moteurs[nom] = rep
        if isinstance(r, list):
            ok = True
            res += [x for x in r if x.get("url") not in [y.get("url") for y in res]]
    if not ok:
        return {"etat": "hors_ligne"}
    a = analyser(c, marque, modele, res)
    if a.get("fiabilite") != "recoupe":            # extraits trop courts : lecture des trois meilleures pages
        mots = [w for w in GROUPES[grp][1].split() if len(w) > 2]
        cand = [x for x in res if not x.get("definition") and not any(d in x.get("url", "") for d in DICTIONNAIRES) and any(w in sans_accent(x.get("url", "") + x.get("titre", "") + x.get("extrait", "")) for w in mots)]
        for x in cand[:3]:
            p = web.lire_page(x["url"], 0, 60000)
            if isinstance(p, dict) and p.get("texte"):
                x["texte"] = p["texte"]
        a = analyser(c, marque, modele, res)
    with _verrou:
        d, k = _lire(), _cle(c, grp, modele)
        refus = (d.get(k) or {}).get("refuses", [])
        if a.get("libelle") in refus:
            a = {"libelle": "", "sites": []}
        d[k] = {"date": f"{dt.date.today()}", "heure": f"{dt.datetime.now():%H:%M}", "interroges": dits + [list(z) for z in moteurs.items()], "v": VERSION, "modele": modele, **a, **({"refuses": refus} if refus else {})}
        _ecrire(d)
        return {"etat": "trouve" if a.get("libelle") else "rien", **d[k]}


def completer(f, base, marque, modele=""):
    """Fiche inconnue + définition trouvée : le libellé vient d'Internet, les contrôles viennent des codes génériques du même système."""
    if f.get("niveau") == "sure" or (f.get("niveau") == "probable" and "anglais" not in f["libelle"]):
        if f.get("niveau") == "probable" and groupe(marque):       # définition de la base, non officielle : recoupée à la demande
            e = souvenir(f["code"], marque, modele)
            f["verifiable"] = not e
            if e and e.get("libelle"):
                f["sites"] = e.get("sites", [])
                f["avertissement"] = ("Définition confirmée par toi." if e.get("fiabilite") == "confirme" else "Définition de la base et pages Internet d'accord sur le même système."
                                      if e["systeme"] == f["composant"] else f"Attention, Internet donne autre chose pour cette marque : « {e['libelle']} ». À vérifier à la valise avant de réparer.")
            elif e:
                f["avertissement"] += " Cherché sur Internet : rien de fiable pour la confirmer."
        return f
    e = souvenir(f["code"], marque, modele)
    f["cherchable"] = bool(groupe(marque)) and (not e or bool(e.get("perime")))
    if not e or not e.get("libelle"):
        f["deja_cherche"] = bool(e)
        f["interroges"], f["cherche_le"] = (e or {}).get("interroges", []), f"{(e or {}).get('date', '')} {(e or {}).get('heure', '')}".strip()
        return f
    if e.get("fiabilite") == "faible" and e.get("autres"):          # on ne choisit pas à la place de l'utilisateur ; la piste générique reste
        f.update(libelle="Deux définitions trouvées : « " + " » ou « ".join([e["libelle"]] + e["autres"][:1]) + " »", niveau="internet", sites=e.get("sites", []), fiabilite="faible",
                 avertissement="Les pages ne sont pas d'accord entre elles : lis le libellé à la valise avant de changer une pièce.")
        return f
    C = base._detail(f, e["systeme"], "")
    fiab = e.get("fiabilite")
    f.update(libelle=e["libelle"], niveau="internet", causes=list(C.get("causes", [])), sites=e.get("sites", []), fiabilite=fiab, portee=f"Code propre à {GROUPES[groupe(marque)][0]}",
             avertissement={"confirme": "Définition trouvée sur Internet et confirmée par toi.",
                            "recoupe": f"Définition trouvée sur Internet, {len(e.get('sites', []))} pages d'accord." + (f" Une autre page dit autre chose : « {e['autres'][0]} »." if e.get("autres") else ""),
                            "seule": "Définition trouvée sur une seule page Internet : à confirmer avant de changer une pièce.",
                            "faible": "Les pages trouvées ne sont pas d'accord entre elles" + (f" (aussi vu : {' ; '.join(e['autres'])})" if e.get("autres") else "") + " : à vérifier à la valise."}[fiab]
             + (f" Trouvée pour un autre modèle ({e['autre_modele']})." if e.get("autre_modele") else ""))
    if C:
        f.pop("piste", None)
    return f
