"""Messages techniques -> français. Python, Windows, Internet et les machines virtuelles parlent anglais : tout ce que
MapGab affiche passe par clair(). Trois niveaux : phrases connues, puis mot à mot, puis « erreur technique » avec le
texte d'origine entre guillemets (utile pour signaler un problème). Un texte déjà en français n'est jamais touché.
Aucun service de traduction : cela marche aussi hors ligne."""
import functools
import re

PAS_INTERNET = "pas d'Internet pour l'instant, MapGab réessaiera"
COUPEE = "la connexion a été coupée"
# (motif, français) — du plus précis au plus général ; \1 reprend un morceau du texte d'origine
PHRASES = [(re.compile(a, re.I | re.S), b) for a, b in (
    # ---- Internet
    (r"<?urlopen error \[Errno (?:11001|11002|11004|-2|-3|-5|7|8)\][^>\n]*>?", PAS_INTERNET),
    (r"(?:HTTPS?ConnectionPool\([^\n]*?(?:Name ?Resolution|getaddrinfo|Failed to resolve|Max retries)[^\n]*)", PAS_INTERNET),
    (r"\[Errno (?:11001|11002|11004|-2|-3|-5)\] [^\n>)]*", PAS_INTERNET),
    (r"(?:socket\.)?gaierror|getaddrinfo failed|Temporary failure in name resolution|Name or service not known|NameResolutionError", PAS_INTERNET),
    (r"<?urlopen error (?:The read operation |_ssl\.c:\d+: The handshake operation )?timed out>?", "le site met trop de temps à répondre"),
    (r"HTTPS?ConnectionPool\([^\n]*?timed out[^\n]*", "le site met trop de temps à répondre"),
    (r"HTTPS?ConnectionPool\([^\n]*", "le site ne répond pas"),
    (r"<?urlopen error [^\n]*?(?:CERTIFICATE_VERIFY_FAILED|SSL)[^\n>]*>?|\[SSL[^\]]*\][^\n]*", "connexion sécurisée refusée (vérifie la date et l'heure du PC, ou l'antivirus)"),
    (r"HTTP Error 401[^\n]*|401 Client Error[^\n]*", "accès refusé : identification non valable"),
    (r"HTTP Error 403: rate limit exceeded|API rate limit exceeded[^\n]*", "trop de demandes à GitHub, réessaie dans une heure"),
    (r"HTTP Error 403[^\n]*|403 Client Error[^\n]*", "accès refusé par le site"),
    (r"HTTP Error 404[^\n]*|404 Client Error[^\n]*", "page introuvable sur le site"),
    (r"HTTP Error 409[^\n]*|HTTP Error 422[^\n]*", "envoi refusé par le site : contenu en conflit"),
    (r"HTTP Error 429[^\n]*|429 Client Error[^\n]*", "trop de demandes au site, réessaie plus tard"),
    (r"HTTP Error 5\d\d[^\n]*|5\d\d Server Error[^\n]*", "le site est en panne pour l'instant, réessaie plus tard"),
    (r"HTTP Error (\d+)[^\n]*", r"le site a répondu par l'erreur \1"),
    # ---- connexions (VM, IA locale, adaptateur OBD)
    (r"\(?'?Connection aborted\.?'?[^\n]*|Remote end closed connection without response|Connection reset by peer|ConnectionResetError|ConnectionAbortedError|BrokenPipeError|\[Errno 32\] Broken pipe", COUPEE),
    (r"\[Errno 111\] Connection refused|Connection refused|ConnectionRefusedError|No connection could be made because the target machine actively refused it", "le programme demandé ne répond pas (il n'est pas lancé)"),
    (r"\[Errno 1?0?1?1?0?\] (?:Network is unreachable|No route to host)|Network is unreachable|No route to host", "le réseau n'est pas joignable"),
    (r"<?urlopen error ([^\n>]*)>?", r"\1"),
    (r"Command '?\[?[^\n]*?\]?'? timed out after ([\d.]+) seconds", r"le programme n'a pas répondu en \1 secondes"),
    (r"Command '?\[?[^\n]*?\]?'? returned non-zero exit status (\S+?)\.?(?=$|\s)", r"le programme s'est arrêté sur une erreur (code \1)"),
    (r"(?:The read operation |Read |Connection |Connect )?timed out\.?(?: \(read timeout=[^)]*\))?|(?:Read|Connect)?Timeout(?:Error|Expired)?\b|TimeoutExpired", "pas de réponse à temps"),
    (r"could not open port '?([^':\s]+)'?:? ?PermissionError[^\n]*", r"le port \1 est déjà utilisé par un autre programme"),
    (r"could not open port '?([^':\s]+)'?:? ?FileNotFoundError[^\n]*", r"le port \1 n'existe pas : branche l'adaptateur"),
    (r"could not open port '?([^':\s]+)'?[^\n]*", r"impossible d'ouvrir le port \1"),
    (r"(?:Write timeout|SerialTimeoutException)", "l'adaptateur ne répond pas"),
    (r"device reports readiness to read but returned no data[^\n]*|ClearCommError failed[^\n]*|GetOverlappedResult failed[^\n]*|WriteFile failed[^\n]*", "l'adaptateur a été débranché"),
    (r"Unable to get the IP address|unable to get ip address", "adresse de la machine virtuelle introuvable"),
    (r"The virtual machine is not powered on:?[^\n]*", "la machine virtuelle n'est pas démarrée"),
    (r"The (?:file|virtual machine) is already in use|The specified virtual machine is (?:locked|in use)[^\n]*|Insufficient permissions? in (?:the )?host operating system", "la machine virtuelle est déjà utilisée par un autre programme"),
    (r"Cannot open VM: ?([^\n,]*)[^\n]*", r"impossible d'ouvrir la machine virtuelle \1"),
    # ---- fichiers et disque
    (r"\[(?:Errno|WinError) \d+\] (No space left on device|There is not enough space on the disk)[^\n]*|No space left on device", "le disque est plein"),
    (r"\[Errno 13\] Permission denied(?:: '?([^'\n]*)'?)?", r"accès refusé \1"),
    (r"\[Errno 2\] No such file or directory(?:: '?([^'\n]*)'?)?", r"fichier introuvable \1"),
    (r"\[Errno 17\] File exists(?:: '?([^'\n]*)'?)?", r"le fichier existe déjà \1"),
    (r"\[Errno 22\] Invalid argument(?:: '?([^'\n]*)'?)?", r"nom ou réglage non accepté \1"),
    (r"\[Errno 28\][^\n]*", "le disque est plein"),
    (r"\bPermissionError\b", "accès refusé"), (r"\bFileNotFoundError\b", "fichier introuvable"), (r"\bIsADirectoryError\b|\bNotADirectoryError\b", "ce n'est pas un fichier"),
    (r"\[(?:WinError|Errno) \d+\] (?=\w*[éèàêç]|[A-ZÉ][a-zéèêàç’']+ )", ""),                  # Windows français : on retire juste le numéro
    (r"File is not a zip file|BadZipFile|Bad magic number for (?:file header|central directory)|Bad CRC-32[^\n]*", "fichier compressé abîmé"),
    (r"Not a gzipped file[^\n]*|Error -\d+ while decompressing data[^\n]*|Compressed file ended before[^\n]*", "fichier compressé abîmé"),
    # ---- contenu
    (r"'[\w-]+' codec can't (?:de|en)code [^\n]*", "le fichier contient des caractères illisibles"), (r"\bUnicode(?:Decode|Encode)?Error\b", "caractères illisibles"),
    (r"Expecting (?:value|property name|',' delimiter|':' delimiter)[^\n]*|\bJSONDecodeError\b|Extra data: line[^\n]*|Unterminated string[^\n]*", "réponse vide ou illisible"),
    (r"no element found: line[^\n]*|not well-formed[^\n]*|mismatched tag[^\n]*|syntax error: line[^\n]*", "le fichier est abîmé ou incomplet"),
    (r"database is locked", "la bibliothèque est occupée, réessaie dans un instant"), (r"database disk image is malformed|file is not a database", "le fichier de la bibliothèque est abîmé"),
    (r"attempt to write a readonly database", "la bibliothèque est en lecture seule"), (r"no such (?:table|column): ?(\S+)", r"la bibliothèque n'a pas encore « \1 »"),
    (r"Unable to allocate [^\n]*|\bMemoryError\b|out of memory", "pas assez de mémoire libre sur le PC"),
    (r"No module named '?([\w.]+)'?", r"il manque un composant de MapGab (\1)"), (r"\b(?:ModuleNotFound|Import)Error\b", "il manque un composant de MapGab"),
    (r"DLL load failed[^\n]*", "un composant Windows de MapGab ne se charge pas"),
    # ---- erreurs internes : sans intérêt pour l'utilisateur, dites simplement
    (r"'NoneType' object [^\n]*|'?\w+'? object (?:has no attribute|is not|does not)[^\n]*", "information manquante"),
    (r"(?:list |string |tuple |pop )?index out of range|index \d+ is out of bounds[^\n]*|pop from empty \w+", "le fichier est plus court que prévu"),
    (r"could not convert string to float:?[^\n]*|invalid literal for int\(\)[^\n]*", "un nombre est illisible"),
    (r"(?:float |integer )?division by zero|ZeroDivisionError", "calcul impossible (division par zéro)"),
    (r"unpack requires a buffer[^\n]*|buffer (?:is smaller|size must)[^\n]*|unpack_from requires[^\n]*", "le fichier est plus court que prévu"),
    (r"cannot reshape array[^\n]*|operands could not be broadcast[^\n]*|zero-size array[^\n]*", "taille de carte incohérente"),
    (r"(?:not enough|too many) values to unpack[^\n]*", "réponse incomplète"),
    (r"\b(?:Attribute|Type|Name|Key|Index|Value|Runtime|Assertion|Lookup|OS|IO)Error\b(?!\w)", "erreur interne"), (r"\b(?:HTTP|URL|SSL|Connection|Request|Protocol|ChunkedEncoding)(?:Error|Exception)\b", COUPEE),
    # ---- serveur local et navigateur
    (r"Internal Server Error", "erreur interne de MapGab"), (r"\bNot Found\b", "introuvable"), (r"Method Not Allowed", "demande non acceptée"),
    (r"Failed to fetch|NetworkError when attempting to fetch resource\.?|Load failed", "MapGab ne répond pas : il redémarre peut-être, attends quelques secondes"),
    (r"There was an error parsing the body", "la demande est illisible"), (r"\bField required\b", "valeur à remplir"),
    (r"Input should be a valid (?:number|integer|decimal)[^\n;]*", "il faut un nombre"), (r"Input should be a valid (?:string|boolean|list|dictionary)[^\n;]*", "valeur non acceptée"),
    (r"Input should be greater than or equal to (\S+)", r"il faut au moins \1"), (r"Input should be less than or equal to (\S+)", r"il faut au plus \1"),
    # ---- WinOLS et ECM dans leur machine virtuelle
    (r"\bboîte « flash drive not detected » refermée", "message « clé non détectée » refermé"), (r"« Potential maps \((\d+)\) »", r"« Cartes possibles (\1) »"),
    (r"\bpage « Found properties »", "page « Propriétés trouvées »"), (r"\bNext(?= \()", "bouton Suivant"), (r"\bFinish(?= \()", "bouton Terminer"), (r"\(Similar\)", "(projets semblables)"),
    (r"source de données « File »", "source de données « Fichier »"), (r"\bShared Folders\b", "Dossiers partagés"), (r"\bLocal Disk\b", "Disque local"),
)]

# mot à mot, pour ce qui n'est pas dans la liste (littéral, mais lisible)
MOTS = {
    "a": "un", "an": "un", "the": "le", "and": "et", "or": "ou", "not": "pas", "no": "aucun", "of": "de", "to": "à", "in": "dans", "on": "sur", "for": "pour",
    "from": "depuis", "with": "avec", "without": "sans", "by": "par", "at": "à", "is": "est", "are": "sont", "was": "était", "were": "étaient", "be": "être", "been": "été",
    "has": "a", "have": "ont", "had": "avait", "must": "doit", "should": "devrait", "can": "peut", "cannot": "ne peut pas", "can't": "ne peut pas", "could": "pouvait",
    "will": "va", "this": "ce", "that": "que", "it": "il", "its": "son", "but": "mais", "if": "si", "when": "quand", "while": "pendant", "during": "pendant", "before": "avant",
    "after": "après", "already": "déjà", "only": "seulement", "than": "que", "more": "plus", "less": "moins", "too": "trop", "all": "tous", "any": "aucun", "other": "autre",
    "error": "erreur", "errors": "erreurs", "warning": "attention", "failed": "a échoué", "failure": "échec", "fail": "échec", "unable": "impossible", "invalid": "non valable",
    "missing": "manquant", "unknown": "inconnu", "unexpected": "inattendu", "expected": "attendu", "found": "trouvé", "find": "trouver", "exist": "existe", "exists": "existe",
    "open": "ouvrir", "opened": "ouvert", "close": "fermer", "closed": "fermé", "read": "lire", "reading": "lecture", "write": "écrire", "writing": "écriture", "load": "charger",
    "loading": "chargement", "save": "enregistrer", "saved": "enregistré", "start": "démarrer", "started": "démarré", "stop": "arrêter", "stopped": "arrêté", "running": "en marche",
    "run": "lancer", "wait": "attendre", "waiting": "attente", "connect": "connecter", "connected": "connecté", "connection": "connexion", "disconnected": "déconnecté",
    "send": "envoyer", "sent": "envoyé", "receive": "recevoir", "received": "reçu", "response": "réponse", "request": "demande", "answer": "réponse", "reply": "réponse",
    "file": "fichier", "files": "fichiers", "folder": "dossier", "directory": "dossier", "path": "chemin", "name": "nom", "size": "taille", "length": "longueur", "data": "données",
    "value": "valeur", "values": "valeurs", "number": "nombre", "type": "type", "format": "format", "version": "version", "device": "appareil", "driver": "pilote", "port": "port",
    "disk": "disque", "drive": "lecteur", "memory": "mémoire", "window": "fenêtre", "screen": "écran", "button": "bouton", "menu": "menu", "program": "programme", "process": "programme",
    "service": "service", "server": "serveur", "network": "réseau", "address": "adresse", "host": "ordinateur", "machine": "machine", "virtual": "virtuelle", "system": "système",
    "access": "accès", "denied": "refusé", "refused": "refusé", "allowed": "autorisé", "permission": "autorisation", "required": "nécessaire", "supported": "pris en charge",
    "unsupported": "non pris en charge", "available": "disponible", "unavailable": "indisponible", "empty": "vide", "full": "plein", "large": "grand", "small": "petit",
    "long": "long", "short": "court", "time": "temps", "timeout": "délai dépassé", "seconds": "secondes", "second": "seconde", "minutes": "minutes", "bytes": "octets", "byte": "octet",
    "line": "ligne", "column": "colonne", "character": "caractère", "string": "texte", "password": "mot de passe", "user": "utilisateur", "model": "modèle", "image": "image",
    "operation": "opération", "completed": "terminé", "successfully": "avec succès", "done": "terminé", "cancelled": "annulé", "canceled": "annulé", "aborted": "interrompu",
    "aborting": "arrêt", "interrupted": "interrompu", "lost": "perdu", "broken": "cassé", "corrupt": "abîmé", "corrupted": "abîmé", "damaged": "abîmé", "locked": "verrouillé",
    "busy": "occupé", "use": "utilisation", "used": "utilisé", "using": "avec", "being": "en cours", "another": "un autre", "same": "même", "different": "différent", "wrong": "mauvais",
    "bad": "mauvais", "please": "merci de", "try": "essayer", "again": "encore", "retry": "réessayer", "check": "vérifier", "install": "installer", "installed": "installé",
    "update": "mise à jour", "internal": "interne", "end": "fin", "begin": "début", "beginning": "début", "position": "position", "range": "plage", "limit": "limite", "exceeded": "dépassé",
    "maximum": "maximum", "minimum": "minimum", "reached": "atteint", "point": "point", "input": "entrée", "output": "sortie", "source": "source", "target": "cible",
    "create": "créer", "created": "créé", "delete": "supprimer", "deleted": "supprimé", "remove": "retirer", "removed": "retiré", "copy": "copier", "move": "déplacer", "set": "régler",
    "get": "obtenir", "make": "faire", "made": "fait", "enough": "assez", "space": "place", "left": "restant", "valid": "valable", "support": "prise en charge", "function": "fonction",
    "object": "objet", "list": "liste", "key": "clé", "code": "code", "status": "état", "message": "message", "signature": "signature", "certificate": "certificat"}
ANGLAIS = re.compile(r"\b(the|and|not|with|from|failed|error|unable|cannot|can't|could|must|should|invalid|missing|unknown|found|expected|unexpected|while|without|been|was|were|has|have|"
                     r"timed|denied|refused|supported|required|exceeded|already|please|try|again|file|read|write|open|close|closed|is|are|of|to)\b", re.I)
FRANCAIS = re.compile(r"[éèêàùçôîœ]|\b(le|la|les|un|une|des|du|de|et|est|pas|pour|dans|sur|avec|sans|par|que|qui|ce|il|en|au|aux|trop|non)\b|\b[ldnsjcm]'", re.I)
MORCEAU = re.compile(r"[^():;«»\n]+")


def _anglais(t):
    mots = re.findall(r"[A-Za-z']{2,}", t)
    return len(mots) >= 2 and len(ANGLAIS.findall(t)) >= max(2, .25 * len(mots)) and not FRANCAIS.search(t)


def _mot_a_mot(m):
    t = m[0]
    if not _anglais(t):
        return t
    mots = re.findall(r"[A-Za-z']+", t)
    connus = sum(x.lower() in MOTS for x in mots)
    if connus < .7 * len(mots):
        return f"{t[:len(t) - len(t.lstrip())]}erreur technique, texte d'origine « {t.strip()} »"
    return re.sub(r"[A-Za-z']+", lambda x: MOTS.get(x[0].lower(), x[0]), t)


@functools.lru_cache(4096)
def clair(texte):
    """Texte à afficher, sans anglais technique. Le français passe inchangé."""
    s = str(texte)
    t = s
    for motif, fr in PHRASES:
        if motif.search(t):
            t = motif.sub(fr, t)
    # le mot à mot ne touche pas ce qui est entre guillemets : noms de menus, de cartes et de fichiers
    t = "".join(p if p.startswith("«") else MORCEAU.sub(_mot_a_mot, p) for p in re.split(r"(«[^»]*»)", t))
    if t == s:
        return s
    t = re.sub(r"(erreur interne|pas de réponse à temps|la connexion a été coupée|pas d'Internet pour l'instant, MapGab réessaiera) ?: ?(?=\S)", "", t)
    t = re.sub(r"\(([^()]*)\)", lambda m: f"({m[1].strip()})", t)
    t = t.replace("non reçu pas de réponse à temps", "non reçu à temps")
    t += ")" * (t.count("(") - t.count(")"))          # parenthèse emportée avec le texte anglais
    return re.sub(r" +([).,])", r"\1", re.sub(r"[ \t]{2,}", " ", t)).strip()


def pour_telephone(t):
    """Sur le téléphone, les phrases qui renvoient à WinOLS, ECM Titanium ou aux VM renvoient au PC. Sur le PC : inchangé."""
    from . import MOBILE
    if not MOBILE:
        return t
    for motif, r in ((r"dans WinOLS \(module checksum\) ou ECM Titanium", "sur le PC, dans ton outil de checksum"),
                     (r"\(WinOLS ?/ ?ECM Titanium\)", "sur le PC"),
                     (r"(avec|dans|par) (la VM )?WinOLS( démo)?( ?(/|ou|et) ?(la VM )?ECM( Titanium)?)?", "sur le PC"),
                     (r"(avec|dans|par) ECM Titanium", "sur le PC"),
                     (r" ou passe par (ECM|WinOLS)[/ A-Za-z]*(?=[).,]|$)", " sur le PC"),
                     (r"( ou| et) (la VM )?(WinOLS|ECM Titanium)(?=[).,]|$)", r"\1 le PC"),
                     (r"un map pack WinOLS|le map pack WinOLS", "un map pack")):
        t = re.sub(motif, r, t)
    return t
