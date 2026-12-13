// Relais MapGab : reçoit les fichiers anonymes partagés par les MapGab de la communauté (formes, logs, signatures),
// les contrôle, puis les publie dans communaute/… du dépôt GitHub — sans que l'utilisateur ait de compte GitHub.
//
// Réglages (Cloudflare › Worker › Settings › Variables) :
//   GITHUB_TOKEN  (secret)  jeton GitHub limité au dépôt : Contents + Pull requests en lecture/écriture
//   DEPOT                   ex. gabynox11/mapgab
//   MODE                    "relecture" (une proposition par poste, à accepter sur GitHub)  ou  "direct"
//   LIMITES       (option)  espace KV : au plus un envoi par poste et par type toutes les 6 heures
//
// Chaque envoi publié porte une « origine » anonyme (empreinte salée de la connexion) : MapGab ne croit une
// donnée que si plusieurs origines différentes disent la même chose (consensus.py).
// Ce qui est accepté : uniquement les formats MapGab prévus, champs listés, taille limitée, sans numéro de châssis,
// position GPS, adresse e-mail, chemin de fichier ni nom de client. Tout le reste est refusé.

const TYPES = {
  formes: { format: "mapgab-formes/1", dossier: "communaute/formes" },
  logs: { format: "mapgab-logs/1", dossier: "communaute/logs" },
  signatures: { format: "mapgab-signatures/1", dossier: "communaute/signatures" },
};
const CLES_SIG = new Set(["motif", "famille", "constructeur", "marque", "cle", "note", "octets"]);
// motif d'identification : court, sans quantificateur imbriqué (pas de motif qui « explose » au calcul)
function motifSur(m) {
  if (typeof m !== "string" || m.length < 3 || m.length > 80) return false;
  if (/\([^)]*[+*][^)]*\)\s*[+*{]/.test(m) || /\.\*|\.\+/.test(m) || /\\[1-9]/.test(m)) return false;
  try { new RegExp(m); } catch (e) { return false; }
  return true;
}
const TAILLE_MAXI = 600 * 1024;
const CLES_FORME = new Set(["nx", "ny", "ax", "ay", "x0", "x1", "y0", "y1", "vmin", "vmax", "role", "famille"]);
const CLES_LOGS = new Set(["format", "roles", "mesures"]);
const INTERDITS = [
  [/\b[A-HJ-NPR-Z0-9]{17}\b/, "numéro de châssis"],
  [/[\w.+-]+@[\w-]+\.[\w.]+/, "adresse e-mail"],
  [/"(lat|lon|latitude|longitude|gps)"\s*:/i, "position GPS"],
  [/[A-Za-z]:\\\\|\\\\Users\\\\|\/home\/|\/Users\//, "chemin de fichier"],
  [/"(vin|client|nom_fichier|fichier|chemin|date|heure)"\s*:/i, "champ privé"],
];

function rep(statut, corps) {
  return new Response(JSON.stringify(corps), {
    status: statut,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

function base64(texte) {
  const octets = new TextEncoder().encode(texte);
  let bin = "";
  for (let i = 0; i < octets.length; i += 0x8000) bin += String.fromCharCode(...octets.subarray(i, i + 0x8000));
  return btoa(bin);
}

function controler(type, texte) {
  if (texte.length > TAILLE_MAXI) return "fichier trop gros";
  let d;
  try {
    d = JSON.parse(texte);
  } catch (e) {
    return "JSON illisible";
  }
  if (!d || d.format !== TYPES[type].format) return "format inattendu";
  if (type === "formes") {
    if (!Array.isArray(d.prototypes) || d.prototypes.length === 0 || d.prototypes.length > 5000) return "formes absentes";
    for (const p of d.prototypes) {
      if (typeof p !== "object" || Array.isArray(p) || p === null) return "forme illisible";
      for (const [k, v] of Object.entries(p)) {
        if (!CLES_FORME.has(k)) return `champ non prévu : ${k}`;
        if (k === "role" || k === "famille") {
          if (typeof v !== "string" || v.length > 40) return `champ ${k} invalide`;
        } else if (k === "ax" || k === "ay") {
          if (typeof v !== "string" || !/^[\w\-]{1,20}$/.test(v)) return `champ ${k} invalide`;
        } else if (typeof v !== "number" || !isFinite(v)) return `champ ${k} invalide`;
      }
    }
  } else if (type === "signatures") {
    for (const k of Object.keys(d)) if (!["format", "familles", "refs", "note"].includes(k)) return `champ non prévu : ${k}`;
    const lignes = [...(d.familles || []), ...(d.refs || [])];
    if (!lignes.length || lignes.length > 300) return "signatures absentes ou trop nombreuses";
    for (const e of lignes) {
      if (typeof e !== "object" || Array.isArray(e) || e === null) return "signature illisible";
      for (const [k, v] of Object.entries(e)) {
        if (!CLES_SIG.has(k)) return `champ non prévu : ${k}`;
        if (k === "octets") { if (![8, 16, 32].includes(v)) return "champ octets invalide"; }
        else if (typeof v !== "string" || v.length > 120) return `champ ${k} invalide`;
      }
      if (!motifSur(e.motif)) return `motif refusé : ${String(e.motif).slice(0, 40)}`;
    }
  } else {
    for (const k of Object.keys(d)) if (!CLES_LOGS.has(k)) return `champ non prévu : ${k}`;
    if (typeof d.roles !== "object" || !Array.isArray(d.mesures)) return "contenu de logs illisible";
    for (const sw of Object.keys(d.roles)) if (!/^[\w.\-]{4,40}$/.test(sw)) return "numéro de logiciel invalide";
  }
  for (const [motif, quoi] of INTERDITS) if (motif.test(texte)) return `contient un(e) ${quoi}`;
  return null;
}

async function gh(env, methode, chemin, corps) {
  const r = await fetch(`https://api.github.com/repos/${env.DEPOT}${chemin}`, {
    method: methode,
    headers: {
      authorization: `Bearer ${env.GITHUB_TOKEN}`,
      accept: "application/vnd.github+json",
      "user-agent": "mapgab-relais",
      "x-github-api-version": "2022-11-28",
      ...(corps ? { "content-type": "application/json" } : {}),
    },
    body: corps ? JSON.stringify(corps) : undefined,
  });
  const texte = await r.text();
  let json = null;
  try {
    json = texte ? JSON.parse(texte) : null;
  } catch (e) {
    json = null;
  }
  return { ok: r.ok, statut: r.status, json };
}

async function publier(env, type, poste, texte) {
  const chemin = `${TYPES[type].dossier}/${type}_${poste}.json`;
  const direct = (env.MODE || "relecture") === "direct";
  const branche = direct ? "main" : `contrib/${type}-${poste}`;
  if (!direct) {
    const b = await gh(env, "GET", `/git/ref/heads/${branche}`);
    if (b.statut === 404) {
      const main = await gh(env, "GET", "/git/ref/heads/main");
      if (!main.ok) return { erreur: "dépôt inaccessible" };
      const cree = await gh(env, "POST", "/git/refs", { ref: `refs/heads/${branche}`, sha: main.json.object.sha });
      if (!cree.ok) return { erreur: "branche impossible à créer" };
    }
  }
  const existant = await gh(env, "GET", `/contents/${chemin}?ref=${encodeURIComponent(branche)}`);
  const ecrit = await gh(env, "PUT", `/contents/${chemin}`, {
    message: `Communauté : ${type} partagées par un poste MapGab (${poste})`,
    content: base64(texte),
    branch: branche,
    ...(existant.ok && existant.json && existant.json.sha ? { sha: existant.json.sha } : {}),
  });
  if (!ecrit.ok) return { erreur: `écriture refusée par GitHub (${ecrit.statut})` };
  if (direct) return { publie: chemin };
  const [proprio] = env.DEPOT.split("/");
  const ouvertes = await gh(env, "GET", `/pulls?state=open&head=${proprio}:${encodeURIComponent(branche)}`);
  if (ouvertes.ok && Array.isArray(ouvertes.json) && ouvertes.json.length) {
    return { proposition: ouvertes.json[0].html_url, mise_a_jour: true };
  }
  const pr = await gh(env, "POST", "/pulls", {
    title: `Communauté : ${type} d'un poste MapGab (${poste})`,
    head: branche,
    base: "main",
    body: "Envoyé automatiquement à la fermeture de MapGab, contrôlé par le relais (format, champs, confidentialité).",
  });
  return pr.ok ? { proposition: pr.json.html_url } : { erreur: `proposition impossible (${pr.statut})` };
}

export default {
  async fetch(requete, env) {
    if (requete.method === "GET") return rep(200, { relais: "mapgab", ok: true });
    if (requete.method !== "POST") return rep(405, { erreur: "méthode non permise" });
    if (!env.GITHUB_TOKEN || !env.DEPOT) return rep(500, { erreur: "relais pas encore réglé" });
    let d;
    try {
      d = await requete.json();
    } catch (e) {
      return rep(400, { erreur: "requête illisible" });
    }
    const { type, poste, contenu } = d || {};
    if (!TYPES[type]) return rep(400, { erreur: "type inconnu" });
    if (typeof poste !== "string" || !/^[0-9a-f]{10}$/.test(poste)) return rep(400, { erreur: "poste invalide" });
    if (typeof contenu !== "string") return rep(400, { erreur: "contenu absent" });
    const pb = controler(type, contenu);
    if (pb) return rep(422, { erreur: `refusé : ${pb}` });
    if (env.LIMITES) {
      const cle = `${type}:${poste}`;
      const dernier = Number((await env.LIMITES.get(cle)) || 0);
      if (Date.now() - dernier < 6 * 3600 * 1000) return rep(429, { erreur: "déjà reçu récemment, réessaie plus tard" });
      await env.LIMITES.put(cle, String(Date.now()), { expirationTtl: 7 * 24 * 3600 });
    }
    // origine anonyme de l'envoi (empreinte de la connexion, salée par un secret : l'adresse n'est pas
    // retrouvable). MapGab compte les sources par origine : plusieurs postes d'une même connexion = une source.
    const ip = requete.headers.get("cf-connecting-ip") || "";
    const h = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`${ip}|${env.GITHUB_TOKEN}`));
    const origine = [...new Uint8Array(h)].slice(0, 6).map((b) => b.toString(16).padStart(2, "0")).join("");
    const marque = JSON.stringify({ ...JSON.parse(contenu), origine });
    const r = await publier(env, type, poste, marque);
    return rep(r.erreur ? 502 : 200, r);
  },
};
