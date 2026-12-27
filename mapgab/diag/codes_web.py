"""Code de marque inconnu : recherche de sa définition sur Internet, puis mémoire (une seule recherche par code et par voiture).
Beaucoup de sites donnent un même texte pour toutes les marques : une page ne compte que si elle parle de cette marque ET donne un libellé
juste après le code. Deux pages d'accord sur le même système = « recoupé » ; une seule = « à confirmer » ; pas d'accord = on le dit."""
import datetime as dt
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import anglais, listes
from .defauts import CODE, GROUPES, groupe, sans_accent

MEMOIRE = Path(__file__).resolve().parents[2] / "bibliotheque" / "codes_web.json"
VERSION = 6                          # façon de lire les pages : une recherche ratée par une version plus ancienne est refaite
RETENTER_J = 30                      # recherche restée sans réponse : nouvel essai après un mois
# sites « dictionnaire » : le même texte est servi quelle que soit la marque
DICTIONNAIRES = ("carverif", "auto-doc", "autodoc", "go-parts", "avtotachki", "diagnostictrouble", "ipeindia", "dtcdecode", "engine-codes", "obd-codes", "autocodes", "klavkarr",
                 "scribd", "pinterest", "youtube", "facebook", "tiktok")
SYSTEMES = [("MISFIRE", r"rates? (de combustion|d.allumage)|misfire"), ("ECT", r"temperature (du |de )?(liquide|la culasse|moteur|d.eau)"), ("CHAUFADD", r"thermoplongeur|chauffage (additionnel|du liquide)|rechauffeur (d.eau|additionnel)"),
            ("O2", r"rapport air ?/ ?carburant"), ("STOPSTART", r"stop.?(&.?)?start"), ("REGP", r"rampe de distribution"), ("PCV", r"ventilation du carter|vapeurs d.huile"), ("SWIRL", r"admission d.air dans le collecteur"), ("THROTTLE", r"^(commande|moteur|actuateur)[^-]{0,12}papillon"), ("DPF", r"filtre a particule|\bfap\b|\bdpf\b|additif|eolys|suie|particulate"), ("ADBLUE", r"adblue|\bscr\b|\buree\b|reductant"), ("NOX", r"\bnox\b"),
            ("GLOW", r"pre-?chauffage|post-?chauffage|bougies? de pre|glow plug|preheat"), ("EGR", r"\begr\b|recirculation"),
            ("TURBO", r"turbo|suraliment|wastegate|geometrie variable|\bboost\b"), ("SWIRL", r"swirl|volets? d.admission|volet collecteur|tubulure"),
            ("RAIL", r"capteur (de )?(haute )?pression (de )?(rampe|rail|carburant|gasoil|gazole)|rail pressure sensor"),
            ("REGP", r"haute pression|pression (de |du )?(rampe|rail|carburant|gasoil|gazole)|regulateur (de )?(pression|debit)|fuel pressure|rail pressure"),
            ("INJ", r"injecteur|injector"), ("FUELPUMP", r"pompe (a |de )?(carburant|essence|gavage)|fuel pump"), ("O2", r"sonde (lambda|a oxygene|o2)|oxygen sensor"),
            ("CAT", r"catalyseur|catalyst"), ("COIL", r"bobine|allumage|ignition"), ("MISFIRE", r"rates? (de combustion|d.allumage)|misfire"),
            ("CHAUFADD", r"thermoplongeur|chauffage (additionnel|habitacle)|rechauffeur (d.eau|additionnel)"), ("CRANK", r"vilebrequin|\bpmh\b|crankshaft|regime moteur"), ("CAM", r"arbre a cames|camshaft"), ("MAF", r"debitmetre|debit d.air|air flow"),
            ("COOLPUMP", r"circuit de refroidissement|by-?pass|liquide de refroidissement|coolant"), ("ECT", r"temperature (d.eau|moteur|du liquide)"),
            ("THROTTLE", r"papillon|throttle"), ("TPS", r"pedale (d.)?acceler|accelerator"), ("BRAKE", r"contacteur (de )?(frein|stop)|brake switch"),
            ("CLUTCH", r"contacteur (d.)?embrayage|clutch"), ("CRUISE", r"regulateur de vitesse|cruise"), ("FAN", r"ventilateur|groupe moto|cooling fan"),
            ("AC", r"climatisation|compresseur de clim|refrigerant"), ("IMMO", r"antidemarrage|immobili"), ("SHIFT", r"boite de vitesses|electrovanne de sequence|gearbox|transmission"),
            ("VSS", r"vitesse (du )?vehicule|vehicle speed"), ("CAN", r"multiplex|\bcan\b|communication"), ("VOLT", r"tension (batterie|d.alimentation)|battery voltage"),
            ("IAT", r"temperature (d.|de l.)?air"), ("BARO", r"pression atmospherique|barometr"), ("MAP", r"pression absolue|pression (du |de |d.)?(collecteur|admission)|depression du collecteur"), ("FUELT", r"temperature (du |de )?(carburant|gazole)"),
            ("EGT", r"temperature (des |de )?(gaz d.)?echappement|surchauffe echappement"), ("KNOCK", r"cliquetis"), ("VVT", r"(levee|distribution|calage) variable|dephaseur|valvetronic|vanos"), ("AIRSEC", r"air secondaire|pompe a air"),
            ("FUELTRIM", r"richesse|melange (trop )?(pauvre|riche)|correction (de |du )?(melange|carburant)|adaptation du melange"), ("FUELLVL", r"niveau (de |du )?(carburant|reservoir)|jauge"), ("ALT", r"alternateur"), ("STARTER", r"demarreur|demarrage"),
            ("THERMO", r"thermostat"), ("IDLE", r"ralenti"), ("OILP", r"pression (d.|de l.)?huile|pompe (d.|a )huile"), ("OILT", r"huile moteur|temperature (d.|de l.)?huile|niveau d.huile"), ("TORQUE", r"couple"),
            ("WHEELSPD", r"vitesse (de |des )?roue|capteur (de )?roue"), ("STEER", r"direction assistee|angle (de |du )?(volant|direction)|colonne de direction"), ("AIRBAG", r"airbag|coussin gonflable|ignit[eo]u?r"), ("SEATBELT", r"ceinture|pretensionneur"),
            ("SUSP", r"suspension|hauteur (de caisse|d.assiette)|amortiss|antiroulis"), ("PARKBRK", r"frein (de stationnement|a main|de parking)"), ("BRAKEP", r"\bfrein|\babs\b"), ("ACCEL", r"\besp\b|lacet|antipatinage"),
            ("AWD", r"differentiel|boite de transfert|quatre roues|4x4"), ("GEARPOS", r"levier (de vitesse|de selection)|position de vitesse|position n/parking|neutre|point mort"), ("SHIFT", r"changement de vitesse|embrayage|\brapport\b|convertisseur de couple|electrovanne de pression"),
            ("LAMPE", r"(temoin|voyant)"), ("EXHVALVE", r"echappement"), ("FUELPUMP", r"carburant|gazole|\bessence\b"), ("IGNSW", r"relais principal|contacteur a cle|alimentation"), ("VOLT", r"batterie"),
            ("ECU", r"calculateur|boitier electronique|\becu\b|checksum"), ("EVAP", r"canister|purge|\bevap\b"), ("GEN", r"capteur|circuit|electrovanne|relais|sensor")]
# sites qui ont une page par code ET par marque, à une adresse prévisible : lus directement, sans moteur de recherche
DIRECTS = {"icarsoft-france.fr": "https://www.icarsoft-france.fr/pages/code-defaut/code-defaut-{m}-{c}", "cardiag.me": "https://www.cardiag.me/obd2-fr/{c}-{m}/"}
MARQUES_URL = {"FIAT": ["alfa-romeo", "fiat", "lancia"], "VAG": ["volkswagen", "audi", "seat", "skoda", "seat-skoda"], "PSA": ["peugeot", "citroen"], "RENAULT": ["renault", "dacia"],
               "BMW": ["bmw", "mini"], "MERCEDES": ["mercedes-benz", "mercedes", "smart"], "TOYOTA": ["toyota", "lexus"], "KIA": ["kia", "hyundai"],
               "JAGUAR": ["land-rover", "jaguar"], "CHRYSLER": ["jeep", "chrysler", "dodge"]}
# listes tenues par des passionnés ou un éditeur d'outil, une par marque, en anglais. Écartées après lecture : les listes Peugeot, Citroën et Mercedes
# de gerritspeek.nl, mélangées avec des codes Ford.
LISTE = "https://www.gerritspeek.nl/obd/dtc_{m}.html"
MARQUES_LISTE = {"FIAT": ["fiat"], "OPEL": ["opel"], "VOLVO": ["volvo"], "BMW": ["bmw", "mini"], "FORD": ["ford"], "NISSAN": ["nissan"], "TOYOTA": ["toyota"], "MAZDA": ["mazda"], "HONDA": ["honda"],
                 "KIA": ["kia", "hyundai"], "MITSUBISHI": ["mitsubishi"], "SUZUKI": ["suzuki"], "SUBARU": ["subaru"], "JAGUAR": ["landrover", "jaguar"]}
_pages = {}                          # listes déjà lues : gardées une heure
PROCHES = [{"THROTTLE", "TPS"}, {"REGP", "RAIL", "FUELPUMP", "PUMP"}, {"TURBO", "BOOST_HI", "BOOST_LO", "MAP"}, {"O2", "O2H"}, {"CAM", "VVT", "SYNC"}, {"CRANK", "SYNC"}, {"FAN", "COOLPUMP"},
           {"SHIFT", "GEARPOS", "GEARSPD", "TCC", "AWD"}, {"BRAKE", "BRAKEP"}, {"COIL", "MISFIRE"}, {"CLIM", "AC"}]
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


def noter(code, marque, modele, avis, libelle=""):
    """Avis de l'utilisateur : « juste » (vérifié à la valise) ou « faux » (oublié et plus jamais proposé tel quel)."""
    with _verrou:
        d, k = _lire(), _cle(code, groupe(marque), modele)
        e = d.get(k) or souvenir(code, marque, modele)
        if not e or e.get("perime"):
            e = _local(code, marque, modele) or e
        if not e:
            return False
        e = {x: y for x, y in e.items() if x not in ("autre_modele", "perime", "local")}
        choix = e.pop("choix", [])
        if avis == "juste":
            c = next((c for c in choix if c["libelle"] == libelle), None)
            if choix and not c:                              # deux définitions : il faut dire laquelle
                return False
            if c:
                e.update(c, autres=[])
            e["fiabilite"] = "confirme"
        else:
            e = {"date": f"{dt.date.today()}", "libelle": "", "rejete": True, "modele": modele, "refuses": e.get("refuses", []) + ([c["libelle"] for c in choix] or [e.get("libelle", "")])}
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
    locaux = listes.prets(grp)                  # liste de la marque déjà sur le PC : inutile de relire le site
    liste = [(site, m, adr.format(m=m, c=c.lower())) for site, adr in DIRECTS.items() if site not in locaux for m in noms]
    with ThreadPoolExecutor(4) as ex:
        lues = list(ex.map(lambda x: web.lire_page(x[2], 0, 60000), liste))
    pages, dits = [], []
    for site in [s for s in DIRECTS if s not in locaux]:
        rep, bon = "", False
        for (s, m, u), p in zip(liste, lues):
            if s != site or bon:
                continue
            if p.get("texte"):
                t = _definition(c, p["texte"], p.get("titre", ""))
                rep = "définition trouvée" if t else "page sans définition claire"
                if t:
                    bon = True
                    fr, s_, en = anglais.francais(t) if listes.en_anglais(t) else (t, "", "")       # site français qui a laissé un libellé en anglais
                    pages.append({"titre": "", "url": u, "extrait": "", "definition": fr or f"Définition en anglais seulement : « {en} »", "systeme": s_, "origine": en, "brut": not fr})
            elif not rep or rep == "pas de page pour ce code":
                e = str(p.get("erreur", ""))
                rep = "pas de page pour ce code" if "404" in e else "refuse la lecture automatique" if re.search(r"\b(403|429|503)\b", e) else "injoignable"
        dits.append([site, rep])
    return pages, dits


VAGUES = {"circuit", "capteur", "defaut", "defaillant", "panne", "signal", "plausible", "moteur", "calculateur", "relais", "commande", "boitier", "systeme", "erreur", "valeur", "tension",
          "coupure", "electrovanne", "ouvert", "court", "masse", "code", "sonde", "position", "carburant", "admission", "temperature", "pression", "vanne", "defaillance", "electrique", "capteurs", "niveau", "dans", "pour", "avec", "gestion", "electronique", "anomalie", "incorrecte", "interne"}


def _mots(t):
    return {m[:6] for m in re.findall(r"[a-z]{5,}", sans_accent(t)) if m not in VAGUES}


def _ross_tech(c):
    """Adresse de la fiche VAG chez Ross-Tech (éditeur de VCDS) : n° VAG / code P / valeur."""
    n = int(c[1:]) if c[1:].isdigit() else 0
    return f"https://wiki.ross-tech.com/wiki/index.php/{n + (16408 if n < 2000 else 16456)}/{c}/{int(c[1:], 16):06d}" if c[0] == "P" and (1000 <= n < 2000 or 3000 <= n < 4000) else ""


def _listes(c, grp, marque, modele, web):
    """Sources en anglais : la définition est donnée en français, le texte d'origine est gardé."""
    dit = sans_accent(f"{marque} {modele}")
    if grp == "VAG":
        u = _ross_tech(c)
        srcs, site = [u] if u else [], "wiki.ross-tech.com"
    else:
        srcs, site = [] if "gerritspeek.nl" in listes.prets(grp) else [LISTE.format(m=m) for m in sorted(MARQUES_LISTE.get(grp, []), key=lambda m: m not in dit)], "gerritspeek.nl"
    if not srcs:
        return [], []
    pages, rep = [], "pas de page pour ce code"
    for u in srcs:
        t, quand = _pages.get(u, ("", 0))
        if not t or time.time() - quand > 3600:
            p = web.lire_page(u, 0, 400000)
            t = p.get("texte", "")
            if not t:
                e = str(p.get("erreur", ""))
                rep = "pas de page pour ce code" if "404" in e else "refuse la lecture automatique" if re.search(r"\b(403|429|503)\b", e) else "injoignable"
                continue
            if grp != "VAG":
                _pages[u] = (t, time.time())
        lignes = re.findall(rf"/{c}/\d+ - ([^\n]{{4,160}})", t)[:1] if grp == "VAG" else re.findall(rf"(?m)^\W*{c}\s+([^\n]{{3,200}})", t)
        for i, l in enumerate(dict.fromkeys(x.strip() for x in lignes)):
            fr, s, en = anglais.francais(l)
            if i < 3:
                pages.append({"titre": "", "url": u + (f"#{c}" if grp != "VAG" else "") + (f"-{i + 1}" if i else ""), "extrait": "", "definition": fr or f"Définition en anglais seulement : « {en} »", "systeme": s, "origine": en, "brut": not fr})
        if pages:
            rep = "définition trouvée"
            break
        rep = "code absent de la liste" if grp != "VAG" else "page sans définition claire"
    return pages, [[site, rep]]


def _proches(a, b):
    return a == b or any(a in g and b in g for g in PROCHES)


def analyser(code, marque, modele, resultats, refus=()):
    """Résultats de recherche [{titre, url, extrait}] -> {libelle, systeme, fiabilite, sites, autres}"""
    grp = groupe(marque)
    mots = [w for w in GROUPES[grp][1].split() if len(w) > 2 and w not in ("land", "benz")]
    pages, vus = [], set()
    for x in resultats:
        site = urlparse(x.get("url", "")).netloc.replace("www.", "")
        entier = f"{x.get('titre', '')}\n{x.get('extrait', '')}\n{x.get('texte', '')}"
        contexte = sans_accent(unquote(x.get("url", "")) + " " + entier)
        if not site or any(d in site for d in DICTIONNAIRES) or not x.get("definition") and not any(re.search(rf"\b{re.escape(w)}\b", contexte) for w in mots):
            continue
        if not x.get("definition") and any(p["direct"] and p["site"] == site for p in pages):
            continue                                       # autre page d'un site déjà lu directement : pas une deuxième source
        l = [x["definition"]] if x.get("definition") else _libelles(code, entier)
        l = [t for t in l if t not in refus]
        if l and x["url"].split("/latest")[0] not in vus:
            vus.add(x["url"].split("/latest")[0])
            pages.append({"site": site, "url": x["url"], "libelle": l[0], "systeme": x.get("systeme") or systeme(l[0]) or "GEN", "direct": bool(x.get("definition")), "origine": x.get("origine", ""),
                          "modele": bool(modele_net(modele)) and all(w in contexte for w in modele_net(modele).split()[:1])})
    if not pages:
        return {"libelle": "", "sites": []}
    # mêmes systèmes, ou mêmes mots importants : ces pages disent la même chose
    groupes = []
    for p in sorted(pages, key=lambda p: p["systeme"] == "GEN"):
        g = next((g for g in groupes if any((p["systeme"] != "GEN" and _proches(p["systeme"], q["systeme"])) or _mots(p["libelle"]) & _mots(q["libelle"]) for q in g)), None)
        groupes.append([p]) if g is None else g.append(p)
    nb = lambda g: len({p["site"] if p["direct"] else p["url"] for p in g})       # deux lignes de la même liste ne font pas deux avis
    groupes.sort(key=lambda g: (g[0]["systeme"] != "GEN" or any(p["direct"] for p in g), nb(g), any(p["direct"] and not p["origine"] for p in g), sum(p["direct"] for p in g), sum(p["modele"] for p in g)), reverse=True)
    l, s = groupes[0], groupes[0][0]["systeme"]
    # une page consacrée à ce code et à cette marque qui dit autre chose compte toujours, sauf face à trois pages d'accord
    contre = [g[0] for g in groupes[1:] if g[0]["systeme"] != "GEN" or g[0]["direct"]]
    egal = any(g[0] in contre and (nb(g) >= nb(l) or (any(p["direct"] for p in g) and nb(l) < 3)) for g in groupes[1:])
    fiab = "faible" if egal or (s == "GEN" and not any(p["direct"] for p in l)) else "recoupe" if nb(l) >= 2 else "seule"
    choix = []
    for g in [l] + [g for g in groupes[1:] if g[0] in contre][:2]:
        b = max(g, key=lambda p: (p["direct"], not p["origine"], p["modele"], len(p["libelle"]) <= 70, len(p["libelle"])))
        choix.append({"libelle": b["libelle"], "systeme": next((p["systeme"] for p in g if p["systeme"] != "GEN"), "GEN"), "origine": b["origine"], "sites": [{"site": p["site"], "url": p["url"]} for p in g[:4]]})
    return {"libelle": choix[0]["libelle"], "systeme": s, "fiabilite": fiab, "origine": choix[0]["origine"], "sites": [x for c in (choix if egal else choix[:1]) for x in c["sites"]][:6],
            "autres": [c["libelle"] for c in choix[1:]], **({"choix": choix} if egal and len(choix) > 1 else {})}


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
    with _verrou:
        refus = (_lire().get(_cle(c, grp, modele)) or {}).get("refuses", [])
    listes.prendre([grp], web, pause=0.2)
    loc = listes.definitions(c, grp, marque, modele)
    ici = {urlparse(x["url"]).netloc.replace("www.", "") for x in loc}
    (res, dits), (r2, d2) = _directs(c, grp, marque, modele, web), _listes(c, grp, marque, modele, web)
    res, dits = res + loc + r2, dits + [[s, "définition trouvée" if s in ici else "code absent de la liste"] for s in sorted(listes.prets(grp))] + d2
    if any(not x.get("brut") for x in res):                   # texte non traduit : incomparable, montré seulement s'il est seul
        res = [x for x in res if not x.get("brut")]
    ok = any(d[1] in ("définition trouvée", "pas de page pour ce code", "page sans définition claire", "code absent de la liste") for d in dits)
    moteurs = {}
    for q in (f"code défaut {c} {dit}", f"{c} {nom or dit} forum valise signification"):
        if analyser(c, marque, modele, res, refus).get("fiabilite") == "recoupe":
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
    a = analyser(c, marque, modele, res, refus)
    if a.get("fiabilite") != "recoupe":            # extraits trop courts : lecture des trois meilleures pages
        mots = [w for w in GROUPES[grp][1].split() if len(w) > 2]
        cand = [x for x in res if not x.get("definition") and not any(d in x.get("url", "") for d in DICTIONNAIRES) and any(w in sans_accent(x.get("url", "") + x.get("titre", "") + x.get("extrait", "")) for w in mots)]
        for x in cand[:3]:
            p = web.lire_page(x["url"], 0, 60000)
            if isinstance(p, dict) and p.get("texte"):
                x["texte"] = p["texte"]
        a = analyser(c, marque, modele, res, refus)
    with _verrou:
        d, k = _lire(), _cle(c, grp, modele)
        d[k] = {"date": f"{dt.date.today()}", "heure": f"{dt.datetime.now():%H:%M}", "interroges": dits + [list(z) for z in moteurs.items()], "v": VERSION, "modele": modele, **a, **({"refuses": refus} if refus else {})}
        _ecrire(d)
        return {"etat": "trouve" if a.get("libelle") else "rien", **d[k]}


def _local(code, marque, modele):
    """Réponse immédiate avec les listes enregistrées sur ce PC, sans Internet."""
    grp = groupe(marque)
    l = listes.definitions(code, grp, marque, modele) if grp and str(code)[:1] in "PCBU" else []
    a = analyser(str(code)[:5].upper(), marque, modele, l) if l else {}
    return {**a, "v": VERSION, "modele": modele, "local": True} if a.get("libelle") else None


def completer(f, base, marque, modele=""):
    """Fiche inconnue + définition trouvée : le libellé vient d'Internet, les contrôles viennent des codes génériques du même système."""
    if f.get("niveau") == "sure" or (f.get("niveau") == "probable" and "anglais" not in f["libelle"]):
        if f.get("niveau") == "probable" and groupe(marque):       # définition de la base, non officielle : recoupée à la demande
            e = souvenir(f["code"], marque, modele)
            e = e if e and not e.get("perime") else _local(f["code"], marque, modele) or e
            f["verifiable"] = not e
            if e and e.get("libelle"):
                f["sites"] = e.get("sites", [])
                accord = _proches(e["systeme"], f["composant"]) or bool(_mots(e["libelle"]) & _mots(f["libelle"]))
                if accord and not e.get("origine") and not e.get("choix"):      # libellé écrit en français par un site, plutôt que celui traduit par règles
                    f["libelle"] = e["libelle"]
                f["avertissement"] = ("Définition confirmée par toi." if e.get("fiabilite") == "confirme" else "Définition de la base et pages Internet d'accord sur le même système."
                                      if accord else f"Attention, Internet donne autre chose pour cette marque : « {e['libelle']} ». À vérifier à la valise avant de réparer.")
            elif e:
                f["avertissement"] += " Cherché sur Internet : rien de fiable pour la confirmer."
        return f
    e = souvenir(f["code"], marque, modele)
    if not e or e.get("perime"):
        e = _local(f["code"], marque, modele) or e
    f["cherchable"] = bool(groupe(marque)) and (not e or bool(e.get("perime")) or bool(e.get("local")))      # réponse locale affichée tout de suite, vérifiée ensuite en arrière-plan
    if not e or not e.get("libelle"):
        f["deja_cherche"] = bool(e)
        f["interroges"], f["cherche_le"] = (e or {}).get("interroges", []), f"{(e or {}).get('date', '')} {(e or {}).get('heure', '')}".strip()
        return f
    if e.get("fiabilite") == "faible" and e.get("autres"):          # on ne choisit pas à la place de l'utilisateur ; la piste générique reste
        f["choix"] = [{**{k: v for k, v in c.items()}, **{k: base.comp.get(c["systeme"], {}).get(k) or ([] if k != "role" else "") for k in ("role", "causes", "travaux")},
                       "gravite": base.grav.get(c["systeme"], "")} for c in e.get("choix", [])]
        if any(c["travaux"] for c in f["choix"]):               # chaque définition a ses contrôles : la piste large ne sert plus
            f.pop("piste", None)
        nom = ["", "", "Deux", "Trois"][min(3, len(e["autres"][:2]) + 1)]
        f.update(libelle=f"{nom} définitions trouvées : « " + " » ou « ".join([e["libelle"]] + e["autres"][:2]) + " »", niveau="internet", sites=e.get("sites", []), fiabilite="faible",
                 avertissement="Les pages ne sont pas d'accord entre elles : lis le libellé à la valise avant de changer une pièce.")
        return f
    C = base._detail(f, e["systeme"], "")
    fiab = e.get("fiabilite")
    f.update(libelle=e["libelle"], niveau="internet", causes=list(C.get("causes", [])), sites=e.get("sites", []), fiabilite=fiab, origine=e.get("origine", ""), portee=f"Code propre à {GROUPES[groupe(marque)][0]}",
             avertissement={"confirme": "Définition trouvée sur Internet et confirmée par toi.",
                            "recoupe": f"Définition trouvée sur Internet, {len(e.get('sites', []))} pages d'accord." + (f" Une autre page dit autre chose : « {e['autres'][0]} »." if e.get("autres") else ""),
                            "seule": "Définition trouvée sur une seule page Internet : à confirmer avant de changer une pièce.",
                            "faible": "Les pages trouvées ne sont pas d'accord entre elles" + (f" (aussi vu : {' ; '.join(e['autres'])})" if e.get("autres") else "") + " : à vérifier à la valise."}[fiab]
             + (f" Trouvée pour un autre modèle ({e['autre_modele']})." if e.get("autre_modele") else ""))
    if C:
        f.pop("piste", None)
    return f
