"""Libellés anglais des codes défaut -> français, par règles et vocabulaire écrit à la main (aucune traduction automatique).
Un mot inconnu suffit pour refuser la traduction : on affiche alors le système en français et le texte d'origine."""
import json
import re
from pathlib import Path

_D = json.loads((Path(__file__).parent / "donnees" / "anglais.json").read_text(encoding="utf-8"))
P = {k: tuple(v) for k, v in _D["mots"].items()}
MAXI = max(len(k.split()) for k in P)
AB = [(re.compile(a, re.I if f else 0), b) for a, f, b in _D["abrev"]]
RG = [(re.compile(a), k) for a, k in _D["familles"]]
MQ = [(re.compile(a, re.I), k) for a, k in _D["familles_marque"]]
RATE = re.compile(_D["douteux"])
LETTRES=re.compile(r'^"?([A-Z]{1}(/[A-Z])?|\d+(/\d+)?)"?$')
DU=re.compile(r'^(cylindre|moteur|système|turbo|catalyseur|servofrein|chargeur|convertisseur|réservoir|siège|filtre|papillon|véhicule|circuit|collecteur|compresseur|signal|refroidisseur|régulateur|démarreur|calculateur|boîtier|liquide|carburant|convertisseur|capteur|papillon|volant|levier|différentiel|toit|radiateur|post-traitement|relais|verrou|ventilateur|sélecteur|carter|témoin)\b')
LA=re.compile(r'^(batterie|boîte de vitesses|transmission|pompe|turbine|colonne|prise|trappe|vanne|sonde|commande|pédale|bobine|climatisation|direction|suspension|culasse|boucle)\b')
L_=re.compile(r"^(onduleur|embrayage|arbre|échangeur|EGR|évaporateur|injecteur|alterno|alternateur|échappement|admission|actionneur|électrovanne|huile)\b")
def de(m):
    if DU.match(m): return 'du '+m
    if LA.match(m): return 'de la '+m
    if L_.match(m): return "de l'"+m
    return ("d'" if re.match(r"^[aeiouyéèêàâîïôœh]",m,re.I) and not re.match(r'^(haut|hayon|hybride)',m,re.I) else 'de ')+m
def groupe(seg,inconnus):
    """Un segment sans parenthèse ni tiret -> texte français."""
    toks=seg.replace(',','').split(); i=0; out=[]
    while i<len(toks):
        for n in range(min(MAXI,len(toks)-i),0,-1):
            k=' '.join(toks[i:i+n]).lower()
            if k in P: out.append([P[k][0],P[k][1],'']); i+=n; break
        else:
            t=toks[i]; m=re.match(r'^([A-Z])/(Open|Clutch)$',t)
            if m:
                (out[-1].__setitem__(2,out[-1][2]+f' « {m[1]} »') if out else None); toks[i]=m[2] if m[2]=='Clutch' else 'Open'; 
                if m[2]=='Open': out.append(['circuit ouvert','S','']); i+=1
                continue
            m=LETTRES.match(t)
            if m:
                lab=m[1] if m[1][0].isdigit() else '« '+m[1].replace('/',' » / « ')+' »'
                if out and (out[-1][1]!='S'): out[-1][2]+=' '+lab
                elif out and out[-1][1]=='S': out[-1][2]+=' '+lab
                else: out.append(['','L',lab])
            elif t.lower() in('or','and','with','to','from','in','during','of','at','for','between','/','not','than','on','the','a','after','while','due'):
                out.append([{'or':'ou','and':'et','with':'avec','to':'vers','from':'depuis','in':'dans','during':'pendant','of':'de','at':'à','for':'pour','between':'entre','/':'/','not':'non','after':'après'}.get(t.lower(),t),'C',''])
            else: inconnus.append(t); out.append([t,'N',''])
            i+=1
    # découpe aux mots de liaison, puis inversion des noms
    morceaux=[[]]
    for x in out:
        if x[1]=='C': morceaux.append(x); morceaux.append([])
        else: morceaux[-1].append(x)
    txt=[]; fin=[]
    for m in morceaux:
        if m and isinstance(m[0],str): txt.append(m[0]); continue
        noms=[]; adj=[]; lab=''
        groupes=[]
        for f,k,l in m:
            if k=='L': lab=l
            elif k=='N': groupes.append([f+l,adj]); adj=[]
            elif k=='A': adj=adj+[f+l]
            else: fin.append((f+l).strip())
        s=''
        for f,a in reversed(groupes):
            s+=(' ' if s else '')+(de(f) if s else f)+''.join(' '+y for y in a)
        if adj: s=(s+' '+' '.join(adj)).strip()
        if lab: s=(lab+' '+s).strip()
        if s: txt.append(s)
    return ' '.join(txt), [f for f in fin if f]
def lieu(t):
    """Retire et traduit banc / capteur / cylindre en fin de libellé."""
    l=[]
    def r(m):
        l.append(m[0]); return ' '
    t=re.sub(r'\(?\bBank ?(\d)( Sensor (\d|[A-Z]))?\)?( or Single Sensor\)?)?',r,t)
    f=[]
    for x in l:
        b=re.search(r'Bank ?(\d)',x)[1]; c=re.search(r'Sensor (\d|[A-Z])\b',x)
        f.append(f"banc {b}"+(f", capteur {c[1]}" if c else '')+(' ou capteur unique' if 'Single' in x else ''))
    return re.sub(r'\s+',' ',t).strip(' /'), ' / '.join(f)
SPEC=[(r'^Closed Loop (.*?) Control At Limit - (.*)$','Régulation en limite : {} – {}'),(r'^Internal Control Module (?!Mem|Keep|Ran|Read|Non|Main|Moni|Soft)(.*?) Performance$','Calculateur, contrôle interne : {} – performance'),(r'^Lost Communication With (.*)$','Perte de communication avec : {}'),(r'^Invalid Data Received From (.*)$','Données invalides reçues de : {}'),(r'^Software Incompatibility With (.*)$','Logiciel incompatible avec : {}'),(r'^Invalid Data from (.*)$','Données invalides reçues de : {}'),
 (r'^(.*) Received Invalid Data From (.*)$','{} : données invalides reçues de {}')]
def titre(en,inc=None):
    en=en.replace('Intake Manifold Tuning (IMT) Valve','Intake Manifold Tuning Valve')
    inc=inc if inc is not None else []
    for p,f in SPEC:
        m=re.match(p,en)
        if m: return f.format(*[titre(x,inc)[0].lower()+titre(x,[])[1:] if not titre(x,[])[:2].isupper() else titre(x,[]) for x in m.groups()])
    en=en.replace('—','-').replace('–','-')
    en=re.sub(r'(\d+) Volt Power Module',r'Power Module',en) if 'Volt Power' not in en else en.replace(re.search(r'\d+ Volt Power Module',en)[0],'Power Module '+re.search(r'(\d+) Volt',en)[1]+'V')
    arb=re.match(r'^"?([A-D])"? (?=Camshaft|Rocker)',en)
    if arb: en=en[arb.end():]
    t,l=lieu(en)
    if arb: l='arbre « '+arb[1]+' »'+(', '+l if l else '')

    segs=[s for s in re.split(r'\s+-\s+|\s*\((?![+\-]\)|KAM|RAM|ROM|NVRAM|ABS|IPC|4WD)|\)(?=\s|$)(?<!\+\))(?<!-\))(?<!KAM\))(?<!RAM\))(?<!ROM\))(?<!ABS\))(?<!IPC\))(?<!4WD\))',t) if s and s.strip()]
    noms=[];fin=[]
    for s in segs:
        a,b=groupe(s.strip(),inc)
        if a: noms.append(a)
        fin+=b
    if 'Circuit' in en or 'Signal' in en: fin=['signal '+f if f in('bas','haut') else f for f in fin]
    s=' – '.join(noms+([', '.join(fin)] if fin else []))
    s=re.sub(r'\s+',' ',s).replace("d' ","d'").strip()
    s=s[:1].upper()+s[1:]
    return s+(f' ({l})' if l else '')


def genre(en):
    e=en.lower()
    for m,k in ((r'correlation|incompatible|swapped','correl'),(r'intermittent','intermit'),(r'control circuit/open|control circuit$|control circuit \(','commande'),(r'/open|circuit open','ouvert'),(r'(circuit|voltage|signal).*\blow\b|\blow$','bas'),(r'(circuit|voltage|signal).*\bhigh\b|\bhigh$','haut'),(r'lost communication|communication bus|invalid data','com'),(r'efficiency','rendement'),(r'slow|delayed','lent'),(r'no activity|no signal','inactif'),(r'misfire','rate'),(r'leak','fuite'),(r'internal control module|memory|processor','interne'),(r'too high|over ?temp|overboost|overspeed','trop_haut'),(r'too low|underboost','trop_bas'),(r'range/performance|performance|stuck|too |incorrect|exceed|limit','plage'),(r'circuit','circuit')):
        if re.search(m,e): return k
    return ''


def propre(s):
    s=s.replace('.,',' ').replace(',',' ')
    s=re.sub(r'\.(?=\s|$)',' ',s)
    for a,b in AB: s=a.sub(b,s)
    return s.strip(' -/')


# ---------- libellé complet ----------
NOMS = {"MAF": "Débitmètre d'air", "MAP": "Pression d'admission", "BARO": "Pression atmosphérique", "IAT": "Température d'air d'admission", "ECT": "Température moteur", "TPS": "Pédale d'accélérateur / position papillon",
        "O2": "Sonde lambda", "O2H": "Chauffage de sonde lambda", "RAIL": "Capteur de pression de rampe", "REGP": "Pression de carburant", "PUMP": "Pompe haute pression", "INJ": "Injection", "TURBO": "Commande de turbo",
        "BOOST_HI": "Pression de turbo trop haute", "BOOST_LO": "Pression de turbo trop basse", "EGR": "EGR", "DPF": "Filtre à particules", "EGT": "Température d'échappement", "GLOW": "Préchauffage", "CRANK": "Régime / vilebrequin",
        "CAM": "Arbre à cames", "SYNC": "Synchronisation moteur", "KNOCK": "Cliquetis", "COIL": "Allumage", "MISFIRE": "Ratés de combustion", "CAT": "Catalyseur", "EVAP": "Vapeurs d'essence", "FUELT": "Température de carburant",
        "FUELLVL": "Niveau de carburant", "OILP": "Pression d'huile", "OILT": "Huile moteur", "VSS": "Vitesse du véhicule", "IDLE": "Ralenti", "VOLT": "Batterie / tension", "ECU": "Calculateur", "REF": "Alimentation des capteurs",
        "FAN": "Motoventilateur", "AC": "Climatisation", "CRUISE": "Régulateur de vitesse", "BRAKE": "Contacteur de frein", "THROTTLE": "Papillon motorisé", "SWIRL": "Volets d'admission", "CAN": "Réseau entre calculateurs",
        "CLUTCH": "Contacteur d'embrayage", "STARTER": "Démarrage", "ALT": "Alternateur", "THERMO": "Thermostat", "VVT": "Calage variable", "FUELTRIM": "Richesse du mélange", "FUELPUMP": "Pompe / circuit de carburant",
        "IMMO": "Antidémarrage", "SHIFT": "Boîte de vitesses", "GEARPOS": "Position du levier de vitesses", "GEARSPD": "Capteur de vitesse de boîte", "TCC": "Convertisseur de couple", "AWD": "Transmission intégrale",
        "WHEELSPD": "Vitesse de roue", "BRAKEP": "Freinage", "STEER": "Direction assistée", "AIRSEC": "Air secondaire", "COOLPUMP": "Refroidissement", "CLIM": "Chauffage de l'habitacle", "IGNSW": "Alimentation du calculateur",
        "TORQUE": "Gestion du couple", "LAMPE": "Voyant moteur", "ACCEL": "ESP / antipatinage", "EXHVALVE": "Échappement", "SUPPORT": "Supports moteur", "CYLDEACT": "Commande des soupapes", "HVBAT": "Batterie de traction", "WATER": "Eau dans le carburant"}


AVANT = [(re.compile(a), k) for a, k in ((r"Message|Data.?Bus|CAN (Bus|Line)", "CAN"), (r"Exhaust Gas Recirc|\bEGR|Vacuum Regulator", "EGR"), (r"Cam(shaft)? Timing|Variable Cam", "VVT"), (r"Misfire", "MISFIRE"), (r"Pedal(?!.*(Brake|Clutch))|Accelerator", "TPS"), (r"Air ?/ ?Fuel (Ratio )?Sensor|A/F Sensor", "O2"), (r"\bFRP\b", "RAIL"),
         (r"\bASCD\b", "CRUISE"), (r"\b(ESP|TCS|Traction Control)\b", "ACCEL"), (r"Turbocharger|\bTurbo\b|Boost|Charge Pressure", "TURBO"), (r"Fuel Trim", "FUELTRIM"), (r"Coolant Temp|Engine (Temp|Overheat)", "ECT"), (r"Coolant Blower|Electric Fan|Fan Control|Cooling Fan", "FAN"),
         (r"\bAC\b|Air Condition", "AC"), (r"Intake Manifold (Air|Changeover|Tuning|Runner|Flap)|Swirl", "SWIRL"), (r"Mass Air ?Flow", "MAF"), (r"(Fuel|Diesel).*Pressure|Pressure.*Fuel", "REGP"), (r"Water", "WATER"),
         (r"Fuel Inj(?!ection Pump)|Injector", "INJ"), (r"Torque (Control|Monitor|Calc|Signal|Request)", "TORQUE"), (r"Main Relay|Engine Control Relay", "IGNSW"))]


def famille(en):
    if en.strip().lower() == "additive":                    # additif de FAP ou correction « additive » de richesse : impossible à savoir
        return "GEN"
    k = next((k for r, k in AVANT if r.search(en)), "")
    if k and not (k == "WATER" and "Fuel" not in en):
        return k
    k = next((k for r, k in RG if r.search(en)), "") or next((k for r, k in MQ if r.search(en)), "GEN")
    if k == "GEARPOS" and not re.search(r"Transmission|Gear|Park|Neutral|Lever|Selector|\bPNP\b|Shift", en) or k == "ECU" and not re.search(r"\b(ECU|ECM|PCM|ECU'S|RAM|ROM|KAM|EEPROM|Control (Module|Unit)|Processor|Memory|Module|Checksum|Program\w*|Coding)\b", en):
        return "GEN"
    return "GEN" if k == "SHIFT" and not re.search(r"Transmission|Shift|Gear|Clutch|Hydraulic|Friction", en) else k


def _etat(en):
    for m, t in ((r"open.*short|short.*open", "circuit ouvert ou en court-circuit"), (r"implausib|not plausib|incorrect signal", "signal non plausible"), (r"short.*(ground|earth)", "court-circuit à la masse"), (r"short.*(b ?\+|battery|positive)", "court-circuit au +"), (r"short", "court-circuit"),
                 (r"open circ|circuit open|/ ?open", "circuit ouvert"), (r"out of (limit|range)|range ?/ ?perf|above limit", "hors plage"), (r"program|coding", "erreur de programmation"), (r"no signal|missing", "signal absent"),
                 (r"deviation", "écart de régulation"), (r"leak", "fuite"), (r"too low", "trop bas"), (r"too high", "trop haut"), (r"intermittent", "signal intermittent"), (r"circuit", "défaut du circuit"),
                 (r"malfunction|fault|error|problem|failure|defective", "défaut")):
        if re.search(m, en, re.I):
            return t
    return ""


def francais(brut):
    """Libellé anglais d'une liste de marque -> (libellé français, système, texte anglais nettoyé). Traduction complète si tous les mots sont connus, sinon « Système – état »."""
    en = re.sub(r"[\x80-\x9f\u2013\u2014]", "-", str(brut)).replace("H02S", "HO2S").replace("‘", "'").replace("’", "'")
    en = re.split(r"\s>\s|\s(?=Wiring\b)|\s(?=Earth points\b)|\*", en)[0]
    en = re.sub(r"\s+", " ", re.sub(r"\((?:[A-Z][A-Za-z0-9/]{1,5})\)", " ", en)).strip(" .,;-")
    mots = propre(re.sub(r"\b[a-z]", lambda m: m[0].upper(), en).replace("'S", "'s"))
    mots = re.sub(r" ?/ ?", "/", mots)
    inconnus = []
    try:
        t = titre(mots, inconnus)
    except (IndexError, KeyError, TypeError):
        t, inconnus = "", ["?"]
    s = famille(mots)
    if inconnus or RATE.search(t) or re.search(r"au-dessus de,|, limite$|de la commande$|absence de,|^État |du moteur du|de tension$|de hybride|mode –", t) or not 8 < len(t) <= 110:
        e = _etat(en)
        t = NOMS.get(s, "") + (f" – {e}" if e and s in NOMS else "")
    return t, s, en
