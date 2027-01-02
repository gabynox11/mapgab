"use strict";
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const COUL = {accent:"#5DB8FF", avant:"#6B7892", texte:"#E7ECF5", doux:"#8592AA", bord:"#1F2A3D", att:"#F0B44C", dan:"#EF5F5F", info:"#4FD1C5", violet:"#A99BFF", ok:"#3FCF8E"};
const LAYOUT = {paper_bgcolor:"rgba(0,0,0,0)", plot_bgcolor:"rgba(0,0,0,0)", font:{color:COUL.texte, family:"Segoe UI, sans-serif", size:12},
  margin:{l:60,r:64,t:40,b:80}, xaxis:{gridcolor:COUL.bord, zerolinecolor:COUL.bord}, yaxis:{gridcolor:COUL.bord, zerolinecolor:COUL.bord},
  legend:{orientation:"h", y:-0.22, x:0}, title:{x:0.01, xanchor:"left", font:{size:14}}, separators:", "};
const CFG = {displaylogo:false, responsive:true, modeBarButtonsToRemove:["select2d","lasso2d"]};
const etat = {carte:null, mode:"valeurs", cartes:[], dernierEvt:0, chat:[], ouvert:null};

let enAttente = 0;
async function api(url, opts={}) {
  const suivi = !/\/api\/(progression|evenements|diag\/direct|etat|vmwinols\/demande|apercu|vehicule)/.test(url);
  if (suivi) { enAttente++; setTimeout(majTravaux, 350); }
  try { return await api_(url, opts); } finally { if (suivi) { enAttente--; setTimeout(majTravaux, 50); } }
}
async function api_(url, opts={}) {
  if (opts.json !== undefined) { opts.method = opts.method || "POST"; opts.headers = {"Content-Type":"application/json"}; opts.body = JSON.stringify(opts.json); }
  let r;
  try { r = await fetch(url, opts); }
  catch (_) { if (_.name === "AbortError") throw _; throw new Error("MapGab ne répond pas : il redémarre peut-être, attends quelques secondes"); }   // sinon « Failed to fetch »
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    // message lisible même quand le serveur renvoie une liste ou un objet (sinon on lit « [object Object] »)
    let m = d.detail;
    if (Array.isArray(m)) m = m.map(x => (x.loc ? x.loc.slice(1).join(".") + " : " : "") + (x.msg || JSON.stringify(x))).join(" ; ");
    else if (m && typeof m === "object") m = m.message || JSON.stringify(m);
    m = m || `Erreur ${r.status} sur ${url.split("?")[0]}`;
    toast(m, true); throw new Error(m);
  }
  return d;
}
function toast(t, err) { const e = $("#toast"); e.textContent = t; e.className = "vu" + (err ? " danger" : ""); clearTimeout(e._t); e._t = setTimeout(() => e.className = "", 3500); }
const fmt = (v, d=0) => v == null ? "—" : Number(v).toLocaleString("fr-FR", {maximumFractionDigits:d, minimumFractionDigits:d});
function occupe(btn, on) { if (btn) btn.disabled = on; document.body.style.cursor = on ? "progress" : ""; }

// ---------- navigation ----------
$$("nav button").forEach(b => b.onclick = () => vue(b.dataset.vue));
function vue(v) {
  $$("nav button").forEach(b => b.classList.toggle("actif", b.dataset.vue === v));
  $$(".vue").forEach(s => s.classList.toggle("actif", s.id === "v-" + v));
  if (v === "cartes" && etat.ouvert) { chargerCartes(); chargerLogs(); }
  if (v === "diag") { chargerPorts(); api("/api/diag/etat").then(afficherEtatDiag); afficherPlanLog(); }
  if (v === "biblio") chargerBiblio();
  if (v === "profil" && etat.ouvert) chargerProfil();
  if (v === "stage") chargerStages();
  if (v === "ident") chargerIdent();
  if (v === "ia") { chargerVoix(); fetch("/api/ia/prechauffer", {method: "POST"}).catch(() => {}); }
  setTimeout(() => window.dispatchEvent(new Event("resize")), 50);
}

// ---------- état global ----------
function listeOuverte(sel) {
  try { return sel.matches(":open"); } catch (e) {}                 // navigateur plus ancien : touchée il y a moins d'une minute
  return document.activeElement === sel && Date.now() - (sel._touche || 0) < 60000;
}
$("#selFichier").addEventListener("pointerdown", e => { e.currentTarget._touche = Date.now(); });
$("#selFichier").addEventListener("change", e => { e.currentTarget._touche = 0; e.currentTarget.blur(); });
async function viderCarto() {
  try { await api("/api/fermer", {json: {}}); } catch (e) { return rafraichir(); }      // refus : la raison est affichée
  location.reload();                                                 // écran remis à neuf ; des modifications non enregistrées y sont proposées
}
$("#btnVider").onclick = viderCarto;
async function rafraichir() {
  const e = await api("/api/etat");
  const sel = $("#selFichier"), cur = sel.value;
  const opt = l => l.map(f => `<option>${f.replace(/</g, "&lt;")}</option>`).join("");
  const liste = '<option value="">— choisir un fichier —</option>'
    + `<optgroup label="📁 Cartos d'origine (${e.origine.length})">${opt(e.origine)}</optgroup>`
    + `<optgroup label="📁 Cartos modifiées (${e.modifiees.length})">${opt(e.modifiees)}</optgroup>`;
  // refaire la liste referme le menu déroulant : seulement si elle a changé, et jamais pendant qu'il est ouvert
  if (!listeOuverte(sel)) {
    if (sel._liste !== liste) { sel.innerHTML = sel._liste = liste; sel.value = cur; }
    const v = e.ouvert || cur || "";
    if (sel.value !== v) sel.value = v;
  }
  $("#btnVider").style.display = e.ouvert ? "" : "none";
  if (e.ouvert !== etat._identPour) {            // nouveau fichier : badge « cartes de stage à identifier »
    etat._identPour = e.ouvert;
    if (e.ouvert) api("/api/ident/plan").then(p => { $("#badgeIdent").hidden = !p.manque.length; $("#badgeIdent").textContent = p.manque.length; }).catch(() => {});
    else $("#badgeIdent").hidden = true;
  }
  let rg = $("#btnRanger");
  if (!rg) {
    rg = document.createElement("button"); rg.id = "btnRanger"; rg.className = "btn discret"; $("#btnVider").after(rg);
    rg.onclick = async () => {
      const nom = sel.value; if (!nom) return toast("Choisis un fichier", true);
      const vers = etat.dossierSel === "origine" ? "modifiees" : "origine";
      await api("/api/fichier/deplacer", {json:{nom, vers}}); rafraichir();
    };
  }
  etat.dossierSel = e.origine.includes(sel.value) ? "origine" : e.modifiees.includes(sel.value) ? "modifiees" : null;
  rg.style.display = etat.dossierSel ? "" : "none";
  rg.textContent = etat.dossierSel === "origine" ? "→ Modifiées" : "→ Origine";
  rg.title = (etat.dossierSel === "origine" ? "Ranger ce fichier dans les cartos modifiées" : "Ranger ce fichier dans les cartos d'origine")
    + " (si MapGab s'est trompé de dossier)";
  if (!sel.dataset.rg) { sel.dataset.rg = 1; sel.addEventListener("change", () => {
    etat.dossierSel = e.origine.includes(sel.value) ? "origine" : "modifiees"; rafraichir(); }); }
  const pm = $("#puceModifs"); pm.textContent = `${e.modifs} modification${e.modifs > 1 ? "s" : ""}`; pm.className = "puce " + (e.modifs ? "attention" : "vide");
  const pi = $("#puceIA");
  pi.textContent = e.ia.ok ? (e.ia.occupe ? "IA occupée" : e.ia.modele_present ? "IA prête" : "IA : modèle absent") : "IA arrêtée";
  pi.className = "puce " + (e.ia.ok && e.ia.modele_present ? "ok" : "vide");
  pi.title = e.ia.ok ? `Ollama, modèle ${e.modele}` : "Ollama n'est pas lancé : l'assistant est indisponible, le reste fonctionne";
}
async function evenements() {
  try {
    const ev = await api("/api/evenements?depuis=" + etat.dernierEvt);
    const zone = $("#evenements");
    ev.forEach(e => {
      etat.dernierEvt = e.n;
      const d = document.createElement("div"); d.className = "evt " + e.type;
      d.innerHTML = `<span class="h">${e.h}</span>${e.texte.replace(/</g, "&lt;")}`;
      zone.prepend(d);
    });
    if (ev.length) rafraichir();
  } catch (_) {}
}
setInterval(evenements, 1200);
setInterval(rafraichir, 8000);

// ---------- fichier ----------
$("#selFichier").onchange = e => e.target.value ? ouvrir(e.target.value) : etat._identPour && viderCarto();
$("#inpImport").onchange = e => e.target.files[0] && importer(e.target.files[0]);
// glisser-déposer accepté partout dans la fenêtre
const dep = $("#zoneDepot");
// … sauf dans les champs de saisie : on y glisse du texte (ou un fichier .txt / .csv dont le contenu est inséré)
const estChamp = el => el && (el.tagName === "TEXTAREA" || (el.tagName === "INPUT" && !/^(checkbox|radio|file|button|submit|range|color)$/i.test(el.type)) || el.isContentEditable);
const aDesFichiers = e => [...(e.dataTransfer?.types || [])].includes("Files");
const TEXTE_EXT = /\.(txt|csv|tsv|md|json|log|xml|ini)$/i;
function insererTexte(el, t) {
  el.focus();
  if (el.isContentEditable) { document.execCommand("insertText", false, t); return; }
  const a = el.selectionStart ?? el.value.length, b = el.selectionEnd ?? el.value.length;
  el.setRangeText(t, a, b, "end");
  el.dispatchEvent(new Event("input", {bubbles: true})); el.dispatchEvent(new Event("change", {bubbles: true}));
}
window.addEventListener("dragover", e => {
  if (estChamp(e.target) && !aDesFichiers(e)) return;          // texte glissé dans un champ : comportement normal
  e.preventDefault();
  if (estChamp(e.target)) return;
  document.body.classList.add("depot-actif"); dep.classList.add("survol");
});
window.addEventListener("dragleave", e => { if (!e.relatedTarget) { document.body.classList.remove("depot-actif"); dep.classList.remove("survol"); } });
window.addEventListener("drop", e => {
  document.body.classList.remove("depot-actif"); dep.classList.remove("survol");
  const f = e.dataTransfer.files[0];
  if (estChamp(e.target)) {
    if (!f) return;                                                   // texte : le navigateur l'insère lui-même
    e.preventDefault();
    if (TEXTE_EXT.test(f.name) || (f.type || "").startsWith("text/")) { f.text().then(t => insererTexte(e.target, t)); return; }
  }
  e.preventDefault();
  if (f) { toast("Import de " + f.name + "…"); importer(f).then(r => { if (r !== "log") vue("accueil"); }); }
});

// ---- Menu clic droit dans les champs (la fenêtre intégrée n'en a pas) : couper, copier, coller, tout sélectionner
const ppLire = async () => { try { if (window.pywebview?.api?.presse_papiers_lire) return await window.pywebview.api.presse_papiers_lire(); } catch (x) {}
  try { return await navigator.clipboard.readText(); } catch (x) { return ""; } };
const ppEcrire = async t => { try { if (window.pywebview?.api?.presse_papiers_ecrire) return await window.pywebview.api.presse_papiers_ecrire(t); } catch (x) {}
  try { await navigator.clipboard.writeText(t); } catch (x) {} };
const menuPP = document.createElement("div");
menuPP.id = "menuPP"; menuPP.hidden = true;
menuPP.innerHTML = '<button data-a="couper">Couper</button><button data-a="copier">Copier</button><button data-a="coller">Coller</button><button data-a="tout">Tout sélectionner</button>';
document.body.appendChild(menuPP);
let champPP = null;
window.addEventListener("contextmenu", e => {
  if (!estChamp(e.target)) return;
  e.preventDefault(); champPP = e.target;
  menuPP.style.left = Math.min(e.clientX, innerWidth - 170) + "px"; menuPP.style.top = Math.min(e.clientY, innerHeight - 150) + "px";
  menuPP.hidden = false;
});
window.addEventListener("click", e => { if (!menuPP.contains(e.target)) menuPP.hidden = true; });
menuPP.onclick = async e => {
  const a = e.target.dataset.a, el = champPP; menuPP.hidden = true;
  if (!a || !el) return;
  const sel = el.value !== undefined ? el.value.slice(el.selectionStart, el.selectionEnd) : String(getSelection());
  if (a === "copier" || a === "couper") { await ppEcrire(sel); if (a === "couper" && sel) insererTexte(el, ""); }
  else if (a === "coller") { const t = await ppLire(); if (t) insererTexte(el, t); else toast("Presse-papiers vide"); }
  else if (a === "tout") { el.focus(); el.select ? el.select() : document.execCommand("selectAll"); }
};
// Ctrl+V : si la fenêtre intégrée ne colle pas d'elle-même, on colle depuis le presse-papiers Windows
window.addEventListener("keydown", async e => {
  if (!(e.ctrlKey && (e.key === "v" || e.key === "V")) || !estChamp(e.target) || !window.pywebview?.api?.presse_papiers_lire) return;
  e.preventDefault();
  const t = await ppLire(); if (t) insererTexte(e.target, t);
}, true);

async function importer(f) {
  if (/^(image|video)\//.test(f.type) && !/\.mod$/i.test(f.name)) { toast(`« ${f.name} » est une photo ou une vidéo, pas une carto`, true); $("#inpImport").value = ""; return; }
  const fd = new FormData(); fd.append("f", f);
  const r = await api("/api/importer", {method:"POST", body:fd});
  await rafraichir();
  if (r.definition) { if (etat.ouvert && r.etat) definitionImportee(r); else toast("Définition importée : " + r.nom + ". Elle servira à la prochaine carto ouverte."); return; }
  ouvrir(r.nom);
}
// modifications non enregistrées retrouvées au démarrage : proposées, jamais reprises toutes seules
async function proposerReprise() {
  const b = await api("/api/brouillon"), z = $("#reprise");
  z.hidden = !b.nom; if (!b.nom) return;
  $("#repriseTxt").textContent = `${b.modifs} modification(s) non enregistrée(s) sur ${b.nom}, du ${b.date}.`;
  $("#btnReprendre").onclick = async e => { occupe(e.target, true); try { await ouvrir(b.nom, true); majApresModif(); z.hidden = true; } finally { occupe(e.target, false); } };
  $("#btnOublier").onclick = async () => { if (!confirm("Oublier ces modifications ? Elles seront perdues.")) return; await api("/api/brouillon/oublier", {json:{}}); z.hidden = true; };
}
proposerReprise().catch(() => {});
async function ouvrir(nom, reprise) {
  const r = await api(reprise ? "/api/brouillon/reprendre" : "/api/ouvrir", {json:{nom}});
  etat.ouvert = nom; etat.carte = null;
  const ze = $("#expRes"); if (ze) ze.innerHTML = '<p class="petit">🔎 Expertise automatique en cours…</p>';
  if (r.plan_log) toast("Infos manquantes : un log de reconnaissance est prêt dans l'onglet Diagnostic");
  if (r.manquants && r.manquants.length) planStage(etat.stagePlan || "4");
  const id = r.identification;
  $("#puceEcu").textContent = id.verdict; $("#puceEcu").className = "puce ok";
  $("#tuilesId").innerHTML = [
    ["Calculateur", id.verdict], ["Logiciel", (id.logiciel_bosch || [])[0] || "—"], ["Cartes détectées", r.nb_cartes]
  ].map(([l, v]) => `<div class="tuile"><div class="l">${l}</div><div class="v">${v}</div></div>`).join("");
  $("#detailsId").innerHTML = [
    ["Véhicule", `<span id="vehId">${id.vehicule_txt || "recherche en cours…"}</span> <a href="#" id="vehModif" class="petit">✏️ corriger</a>`],
    ["Fichier", id.fichier], ["Taille", `${fmt(id.taille / 1024)} Ko — ${id.taille_info}`],
    ["Réf. constructeur", (id.refs_constructeur || []).join(", ") || "—"], ["Profil", r.profil],
    ["Définition des cartes", r.definition ? `📘 ${r.definition} (${r.nb_decrites} cartes nommées)` : "aucune — importe un A2L / DAMOS / XDF / CSV, ou ajoute le dossier qui le contient dans la Bibliothèque"],
    ["Format du fichier", r.format === "brut" ? "binaire" : r.format.toUpperCase() + " décodé"],
    ["Profil complet", r.manquants.length ? "non — à compléter dans l'onglet Profil" : "oui (stage auto + banc disponibles)"],
    ["Chaînes", (id.chaines_utiles || []).slice(0, 3).join("<br>")]
  ].map(([k, v]) => `<div>${k}</div><div>${v}</div>`).join("");
  rafraichir();
  toast(`${nom} ouvert`);
  // la recherche Internet du véhicule finit après l'ouverture : on met la ligne à jour
  $("#vehModif").onclick = ev => { ev.preventDefault(); demanderVehicule(true); };
  etat.vehDemande = false;
  [8000, 20000, 45000, 90000].forEach(t => setTimeout(async () => {
    try {
      if (etat.ouvert !== nom) return;
      const v = await api("/api/vehicule"); const el = $("#vehId");
      if (el && v.texte) el.textContent = v.texte;
      if (v.a_demander && !etat.vehDemande) { etat.vehDemande = true; demanderVehicule(false); }
    } catch (e) {}
  }, t));
  chargerDefsSrc();
}

$("#btnAnnuler").onclick = async () => { if (!confirm("Annuler toutes les modifications en cours ?")) return; await api("/api/annuler", {json:{}}); majApresModif(); };
$("#btnEnregistrer").onclick = async () => {
  let et; try { et = await api("/api/enregistrer/etiquette"); } catch (e) { return; }
  if (!et.modifs) return toast("Aucune modification à enregistrer", true);
  let stage = null;
  if (et.stage === "MODIF_MANUELLE") {     // aucune recette appliquée : indiquer le stage (3 ou 4 faits à la main…)
    const st = prompt("Modifications manuelles : quel stage représentent-elles, pour le nom du fichier ? (1, 2, 3 ou 4 — vide : « MANU »)", "");
    if (st === null) return;
    if (/^[1-4]$/.test(st.trim())) stage = st.trim();
  }
  try { const r = await api("/api/enregistrer", {json:{stage}}); toast("Enregistré dans « modifiées » : " + r.fichier); rafraichir(); } catch (e) {}
};
function majApresModif() { rafraichir(); if (etat.carte != null) afficherCarte(etat.carte); if ($("#v-cartes").classList.contains("actif")) chargerCartes(); }

// ---------- cartes ----------
async function chargerCartes() { etat.cartes = await api("/api/cartes"); filtrerCartes(); chargerBilan(); }
$("#rechCarte").oninput = filtrerCartes; $("#chkRoles").onchange = filtrerCartes;
function filtrerCartes() {
  const q = $("#rechCarte").value.toLowerCase(), roles = $("#chkRoles").checked;
  const l = etat.cartes.filter(c => (!roles || c.role) && (!q || (c.nom + c.role + c.offset.toString(16)).toLowerCase().includes(q)));
  $("#listeCartes").innerHTML = l.map(c => `<div class="ligne-carte ${c.offset === etat.carte ? "sel" : ""}" data-o="${c.offset}">
     <div class="n">${c.nom} <span>${c.niveau ? `<span class="puce niv ${c.niveau === "sûr" ? "ok" : c.niveau === "piste" ? "vide" : "attention"}" title="${echap(c.raison)}">${c.niveau}</span> ` : ""}${c.modifiee ? '<i class="point" title="modifiée"></i>' : ""} <span class="petit">${c.taille}</span></span></div>
     ${c.raison && !c.decrite ? `<div class="c">${echap(c.raison)}</div>` : c.role ? `<div class="r">${c.role}</div>` : `<div class="c">${c.categorie}</div>`}
     ${c.decrite ? `<div class="c">${c.transfert ? "🔁 transférée · " + c.transfert : "📘 décrite"}${c.unite ? " · " + c.unite : ""} · ${c.adresse}</div>` : ""}
     ${c.reconnue && !c.decrite && !c.raison ? `<div class="c">🧠 ${c.reconnue}</div>` : ""}${c.preparateurs ? `<div class="c">🔧 modifiée dans ${c.preparateurs} fichier(s) préparé(s)</div>` : ""}</div>`).join("") || '<p class="petit" style="padding:10px">Aucune carte</p>';
  $$(".ligne-carte").forEach(d => d.onclick = () => afficherCarte(+d.dataset.o));
}
$("#chkPhys").onchange = () => etat.carte != null && afficherCarte(etat.carte);
$$("#ongletsVue button").forEach(b => b.onclick = () => {
  $$("#ongletsVue button").forEach(x => x.classList.toggle("actif", x === b)); etat.mode = b.dataset.m;
  if (etat.carte != null) afficherCarte(etat.carte);
});
async function afficherCarte(off) {
  if (etat.carte !== off && etat.surcouche && etat.surcouche.carte !== undefined && etat.surcouche.carte !== off) etat.surcouche = null;
  etat.carte = off;
  $$(".ligne-carte").forEach(d => d.classList.toggle("sel", +d.dataset.o === off));
  const c0 = await api("/api/carte/" + off); etat.detail = c0;
  const phys = c0.phys && $("#chkPhys").checked;
  const c = phys ? {...c0, base:c0.phys.base, travail:c0.phys.travail, axe_x:c0.phys.axe_x.map(v => +v.toFixed(2)), axe_y:c0.phys.axe_y.map(v => +v.toFixed(2))} : c0;
  const ux = phys ? c0.phys.unite_x : "", uy = phys ? c0.phys.unite_y : "", uz = phys ? c0.phys.unite : "";
  $("#descCarte").textContent = [c0.niveau ? `Nom ${c0.niveau} : ${c0.raison}.` : c0.raison ? c0.raison + "." : "", c0.description].filter(Boolean).join(" ");
  $("#nomCarte").textContent = `${c.nom}  ·  ${c.offset}`;
  $("#roleCarte").textContent = c.role || c.ordre; $("#roleCarte").className = "puce " + (c.role ? "ok" : "vide");
  const ecart = c.travail.map((l, i) => l.map((v, j) => c.base[i][j] ? (v / c.base[i][j] - 1) * 100 : 0));
  const unDim = c.axe_y.length === 1;
  $("#tableCarte").hidden = etat.mode !== "tableau"; $("#graphCarte").hidden = etat.mode === "tableau";
  if (etat.mode === "tableau") {
    $("#tableCarte").innerHTML = `<table><tr><th>Y \\ X</th>${c.axe_x.map(x => `<th>${x}</th>`).join("")}</tr>` +
      c.travail.map((l, i) => `<tr><th>${c.axe_y[i]}</th>${l.map((v, j) => `<td class="${v !== c.base[i][j] ? "mod" : ""}" title="origine ${c.base[i][j]}">${v}</td>`).join("")}</tr>`).join("") + "</table>";
  } else if (unDim) {
    Plotly.react("graphCarte", [
      {x:c.axe_x, y:c.base[0], name:"Origine", line:{color:COUL.avant, dash:"dot", width:2}},
      {x:c.axe_x, y:c.travail[0], name:"Modifié", line:{color:COUL.accent, width:3}}], {...LAYOUT, title:{...LAYOUT.title, text:"Courbe"}}, CFG);
  } else if (etat.mode === "3d") {
    Plotly.react("graphCarte", [
      {type:"surface", x:c.axe_x, y:c.axe_y, z:c.base, opacity:.35, showscale:false, colorscale:[[0, "#555"], [1, "#999"]], name:"Origine"},
      {type:"surface", x:c.axe_x, y:c.axe_y, z:c.travail, colorscale:"Viridis", name:"Modifié"}],
      {...LAYOUT, margin:{l:0, r:0, t:10, b:0}, scene:{xaxis:{title:"X", gridcolor:COUL.bord}, yaxis:{title:"Y", gridcolor:COUL.bord}, zaxis:{gridcolor:COUL.bord}}}, CFG);
  } else {
    const diff = etat.mode === "ecart";
    const z = diff ? ecart : c.travail, m = Math.max(1, ...ecart.flat().map(Math.abs));
    const ov = etat.surcouche && etat.surcouche.carte === off ? etat.surcouche : (etat.surcouche && !etat.surcouche.carte ? (etat.surcouche.carte = off, etat.surcouche) : null);
    const cat = ov ? "linear" : "category";
    const traces_ov = ov ? [{type:"scatter", mode:"markers", x:ov.x, y:ov.y, name:"Log : " + ov.nom,
      marker:{size:5, color:"rgba(255,255,255,.55)", line:{color:"#000", width:.5}}}] : [];
    Plotly.react("graphCarte", [{type:"heatmap", x:ov ? c.axe_x : c.axe_x.map(String), y:ov ? c.axe_y : c.axe_y.map(String), z,
      colorscale: diff ? [[0, COUL.dan], [.5, "#1d222a"], [1, COUL.accent]] : "Viridis", zmin: diff ? -m : undefined, zmax: diff ? m : undefined,
      text: c.travail.map((l, i) => l.map((v, j) => `${v}${v !== c.base[i][j] ? ` (origine ${c.base[i][j]}, ${ecart[i][j] > 0 ? "+" : ""}${ecart[i][j].toFixed(1)} %)` : ""}`)),
      hovertemplate:"X %{x}<br>Y %{y}<br>%{text}<extra></extra>", colorbar:{title: diff ? "%" : uz}}].concat(traces_ov),
      {...LAYOUT, showlegend:!!ov, xaxis:{...LAYOUT.xaxis, title:"X " + ux, type:cat}, yaxis:{...LAYOUT.yaxis, title:"Y " + uy, type:cat}}, CFG);
  }
  const opt = (a, sel) => a.map((v, i) => `<option value="${i}" ${i === sel ? "selected" : ""}>${typeof v === "number" ? +v.toFixed(2) : v}</option>`).join("");
  $("#mY0").innerHTML = opt(c.axe_y, 0); $("#mY1").innerHTML = opt(c.axe_y, c.axe_y.length - 1);
  $("#mX0").innerHTML = opt(c.axe_x, 0); $("#mX1").innerHTML = opt(c.axe_x, c.axe_x.length - 1);
}
$("#btnModifier").onclick = async e => {
  if (etat.carte == null) return toast("Choisis une carte", true);
  occupe(e.target, true);
  try {
    const mx = $("#mMax").value;
    const r = await api("/api/carte/modifier", {json:{offset:etat.carte, pourcent:+$("#mPct").value,
      y0:+$("#mY0").value, y1:+$("#mY1").value + 1, x0:+$("#mX0").value, x1:+$("#mX1").value + 1, valeur_max: mx === "" ? null : +mx}});
    toast(`${r.cellules_changees} cellules modifiées`); majApresModif();
  } finally { occupe(e.target, false); }
};

// ---------- stage ----------
function styleStage() {     // « mapgab » ou « pro »
  const r = document.querySelector('input[name="styleStage"]:checked');
  return r ? r.value : "mapgab";
}
function materielS2() {     // matériel déclaré pour le vrai stage 2 (et les paliers max)
  const v = id => document.getElementById(id);
  return {intercooler: !!(v("s2Ic") && v("s2Ic").checked), ligne: !!(v("s2Ligne") && v("s2Ligne").checked),
          embrayage_nm: v("s2Emb") ? (+v("s2Emb").value || 0) : 0};
}
async function chargerStages() {
  const s = await api("/api/stages");
  $("#stageAutresGrille").innerHTML = "";
  $("#cartesStage").innerHTML = Object.entries(s).map(([k, v]) => `<div class="stage stage-${k}"><h2>${v.titre || "Stage " + k}</h2>
    <p><b>Matériel :</b> ${v.materiel}</p><p>${v.notes}</p>
    ${k === "2" ? `<div class="materiel-s2 petit">
      <label><input type="checkbox" id="s2Ic"> Échangeur (intercooler) renforcé monté</label><br>
      <label><input type="checkbox" id="s2Ligne"> Ligne libérée montée (downpipe/inox, FAP et catalyseur conservés)</label><br>
      <label>Embrayage renforcé : tenue <input type="number" id="s2Emb" min="0" step="10" style="width:6em" placeholder="Nm"> Nm (vide = origine)</label>
    </div>` : ""}
    ${v.auto ? `<button class="btn principal" data-s="${k}">${k === "ct" ? "Appliquer la carto Contrôle technique" : "Appliquer le stage " + k}</button>` : `<button class="btn" disabled>Calibration au banc (manuel)</button>`}</div>`).join("");
  $$("#cartesStage [data-s]").forEach(b => b.onclick = async () => {
    if (!etat.ouvert) return toast("Ouvre d'abord un fichier", true);
    const acc = await stageAccepte(b.dataset.s); if (!acc) return;
    occupe(b, true);
    try { const r = await api("/api/stage", {json:{...acc, stage:b.dataset.s, materiel:materielS2(), style:styleStage()}}); afficherBanc(r); vue("banc"); majApresModif(); }
    catch (e) { planStage(b.dataset.s); $("#planStage").scrollIntoView({behavior:"smooth"}); }
    finally { occupe(b, false); }
  });
  $("#cartesStage").insertAdjacentHTML("afterbegin", `<div class="stage stage-style"><h2>Style du stage</h2>
    <label><input type="radio" name="styleStage" value="mapgab" checked> <b>MapGab</b> (recette MapGab, poussée)</label><br>
    <label><input type="radio" name="styleStage" value="pro"> <b>Style pro</b> (écrit régime par régime, comme un mappeur :
      turbo d'abord, puis rail, couple, pédale, fumée et avance)</label>
    <p id="styleProInfo" class="petit">Calculé pour ta voiture : le gazole suit l'air disponible, les cartes en double sont
      modifiées ensemble et la fin de courbe est arrondie. Après l'écriture, fais l'essai Turbo : MapGab règle alors les ailettes du
      turbo tout seul, si besoin. <button class="btn discret" id="btnProEssai">Ouvrir l'essai</button></p></div>`);
  $("#btnProEssai").onclick = () => $("#btnBancEssai").onclick();
  $("#cartesStage").insertAdjacentHTML("afterbegin", `<div class="stage stage-propre"><h2>Stage propre (moins de fumée)</h2>
    <p id="niveauStage" class="petit">Niveau de la carto ouverte : —</p>
    <p>Réduit le nuage de fumée à forte charge de la carto ouverte (stage 1, 2… glissé ou appliqué ici) en remontant le
      lambda mini. Jamais plus pauvre que l'origine. Un peu moins de couple très bas dans les tours, le banc te le montre.</p>
    <label>Intensité : <select id="propreNiv"><option value="leger">légère (lambda 1,10)</option>
      <option value="moyen" selected>moyenne (lambda 1,15)</option><option value="fort">forte (lambda 1,20)</option></select></label>
    <button class="btn principal" id="btnPropre">Appliquer le stage propre</button></div>`);
  $("#btnPropre").onclick = async e => {
    if (!etat.ouvert) return toast("Ouvre d'abord un fichier", true);
    occupe(e.target, true);
    try { const r = await api("/api/stage/propre", {json:{niveau:$("#propreNiv").value}}); afficherBanc(r); vue("banc"); majApresModif(); }
    finally { occupe(e.target, false); }
  };
  $("#cartesStage").insertAdjacentHTML("afterbegin", `<div class="stage stage-objectif" style="grid-column:1/-1"><h2>Réglage par objectif</h2>
    <p id="avertOrigine" class="alerte attention" hidden><b></b><span></span></p>
    <p>MapGab essaie des centaines de réglages au banc virtuel et te propose le meilleur pour ce que tu cherches :
      puissance, réactif, fiable ou éco. Rien n'est modifié tant que tu n'as pas choisi.</p>
    <p class="petit">Le matériel coché dans la case « Stage 2 » (échangeur, ligne, embrayage) est pris en compte.</p>
    <button class="btn principal" id="btnObjectifs">Comparer les 4 réglages</button>
    <div id="fichesObjectif"></div></div>`);
  $("#btnObjectifs").onclick = async e => {
    if (!etat.ouvert) return toast("Ouvre d'abord un fichier", true);
    occupe(e.target, true);
    try { afficherObjectifs(await api("/api/objectif/comparer", {json:{objectif:"", materiel:materielS2()}})); }
    catch (er) {} finally { occupe(e.target, false); }
  };
  $("#cartesStage").insertAdjacentHTML("beforeend", `<div class="stage stage-vmax"><h2>Vmax (limiteur de vitesse)</h2>
    <p id="vmaxEtat" class="petit">—</p>
    <label><input type="checkbox" id="vmaxCase"> Débrider la Vmax</label>
    <div id="vmaxChamps" hidden>
      <label>Bridage actuel <input type="number" id="vmaxAct" style="width:6em" placeholder="km/h"> km/h (vide = lu dans la carto)</label><br>
      <label>Nouvelle Vmax <input type="number" id="vmaxNew" style="width:6em" placeholder="km/h"> km/h</label><br>
      <label>Indice de vitesse des pneus <select id="vmaxPneu"><option value="">?</option><option value="V">V (240 km/h)</option>
        <option value="W">W (270 km/h)</option><option value="Y">Y (300 km/h)</option></select></label><br>
      <button class="btn principal" id="btnVmax">Relever le bridage</button>
    </div></div>`);
  rangerStages();
  $("#vmaxCase").onchange = () => { $("#vmaxChamps").hidden = !$("#vmaxCase").checked; };
  $("#btnVmax").onclick = async e => {
    if (!etat.ouvert) return toast("Ouvre d'abord un fichier", true);
    occupe(e.target, true);
    try {
      const r = await api("/api/vmax", {json:{nouvelle:+$("#vmaxNew").value, pneu:$("#vmaxPneu").value,
        actuelle: $("#vmaxAct").value === "" ? null : +$("#vmaxAct").value}});
      toast(r.message); majApresModif();
    } finally { occupe(e.target, false); }
  };
  if (etat.ouvert) api("/api/vmax").then(v => {
    $("#vmaxEtat").textContent = v.message;
    $("#vmaxCase").disabled = !v.limiteur;
    const lu = (v.cartes || []).map(c => c.vmax_lue).find(x => x);
    if (lu) $("#vmaxAct").placeholder = Math.round(lu);
  }).catch(() => {});
  if (etat.ouvert) api("/api/stage/niveau").then(n => {
    $("#niveauStage").textContent = n.texte;
    $("#avertOrigine").hidden = !n.avertissement;
    $("#avertOrigine span").textContent = n.avertissement || "";
  }).catch(() => {});
  if (etat.ouvert) planStage(etat.stagePlan || "4");
  stageMax();
}
// l'essentiel reste devant (objectif, stages automatiques) ; le reste va dans le volet « Autres réglages »
function rangerStages() {
  const g = $("#stageAutresGrille");
  $$("#cartesStage > .stage").filter(s => s.matches(".stage-style,.stage-propre,.stage-ct,.stage-vmax") || s.querySelector(":scope > button:disabled")).forEach(s => g.append(s));
  const dire = () => { $("#stageAutresChoix").textContent = styleStage() === "pro" ? "pro" : "MapGab"; };
  $$('input[name="styleStage"]').forEach(r => r.addEventListener("change", dire)); dire();
}
$$("#stageAutres [data-aller]").forEach(b => b.onclick = e => {      // ouvre l'encart et montre le réglage choisi
  e.preventDefault(); $("#stageAutres").open = true;
  const c = $("#stageAutres " + b.dataset.aller); if (!c) return;
  c.scrollIntoView({behavior: "smooth", block: "center"}); c.classList.remove("montre"); void c.offsetWidth; c.classList.add("montre");
});
// volets : le contenu d'un cadre [data-repli] s'ouvre d'un clic sur son titre, et le choix est retenu
$$("[data-repli]").forEach(p => {
  const t = p.firstElementChild, cle = "mapgab_volet_" + t.textContent.trim().slice(0, 30);
  let ouvert = false; try { ouvert = localStorage.getItem(cle) === "1"; } catch (_) {}
  const poser = () => { p.classList.toggle("volet-ouvert", ouvert); t.setAttribute("aria-expanded", ouvert); };
  t.classList.add("volet-titre"); t.tabIndex = 0; t.setAttribute("role", "button"); poser();
  const changer = e => { if (e.target !== t && e.target.closest("button,input,a,label,select")) return; ouvert = !ouvert; poser(); try { localStorage.setItem(cle, ouvert ? "1" : "0"); } catch (_) {} };
  t.addEventListener("click", changer);
  t.addEventListener("keydown", e => { if (e.target === t && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); changer(e); } });
});

// ---------- réglage par objectif : quatre propositions chiffrées, gains et pertes ----------
function afficherObjectifs(r) {
  const col = [["Origine", "origine"], ...(r.fiches[0] && r.fiches[0].ouverte ? [["Ta carto", "ouverte"]] : [])];
  const cel = (f, c, x) => (f[c] || {})[x] ?? "—";
  const F = r.fiches, L = [["Puissance maxi (ch)", "puissance_ch"], ["Couple maxi (Nm)", "couple_nm"],
    ["Lambda mini", "lambda_mini"], ["Échappement maxi (°C)", "echappement_c"]];
  if (!F.length) { $("#fichesObjectif").innerHTML = "<p>Aucun réglage ne tient dans les limites du profil moteur.</p>"; return; }
  const lig = (t, g) => `<tr><td>${t}</td>${col.map(([, c]) => `<td>${g(F[0], c)}</td>`).join("")}${F.map(f => `<td><b>${g(f, "nouveau")}</b></td>`).join("")}</tr>`;
  $("#fichesObjectif").innerHTML = `<div style="overflow-x:auto"><table class="petit"><tr><th></th>${col.map(([t]) => `<th>${t}</th>`).join("")}${F.map(f => `<th>${f.titre}</th>`).join("")}</tr>
    ${L.map(([t, x]) => lig(t, (f, c) => cel(f, c, x))).join("")}
    ${[2000, 3000, 4000].map(n => lig(`Couple à ${n} tr/min (Nm)`, (f, c) => ((f[c] || {}).couple || {})[n] ?? "—")).join("")}
    ${lig("Demande à 40 % de pédale, 2000 tr/min (Nm)", (f, c) => f.pedale_40[c] ?? "—")}</table></div>
    ${F.map(f => `<p><b>${f.titre}</b> : ${f.but}.${f.pertes.length ? " <i>En échange : " + f.pertes.join(" ; ") + ".</i>" : ""}${f.note ? " " + f.note : ""}<br>
      <button class="btn" data-obj="${f.objectif}">Appliquer « ${f.titre} »</button></p>`).join("")}
    <p class="petit">${r.essais} essais. ${r.note}${r.materiel_complet ? "" : " Matériel d'origine : réglages limités (échangeur et ligne non cochés)."}</p>`;
  $$("#fichesObjectif [data-obj]").forEach(b => b.onclick = async () => {
    occupe(b, true);
    try { const x = await api("/api/objectif", {json:{objectif:b.dataset.obj, materiel:materielS2()}}); afficherBanc(x); vue("banc"); majApresModif(); }
    catch (er) {} finally { occupe(b, false); }
  });
}

// ---------- stage max : paliers validés un par un par un log pied au plancher ----------
async function stageMax() {
  let box = $("#stageMax");
  if (!box) { box = document.createElement("div"); box.id = "stageMax"; box.className = "stage"; $("#cartesStage").after(box); }
  if (!etat.ouvert) { box.innerHTML = ""; return; }
  let m; try { m = await api("/api/stage/max"); } catch (e) { box.innerHTML = ""; return; }
  const n = m.palier_suivant, r = m.recette_suivante, L = m.limites;
  box.innerHTML = `<h2>Stage max (paliers)</h2>
    <p>Au-delà du stage 2, MapGab monte par paliers. Chaque palier doit être écrit puis validé par un log pied au plancher :
    au premier défaut (turbo, rail, EGT, air, fumée, embrayage), le palier précédent est le maximum de ce moteur.</p>
    <p><b>Palier validé :</b> ${m.palier_valide || "aucun"} / ${m.paliers}
    — limites : embrayage ${L.limite_embrayage_nm} Nm, turbo ${L.turbo_max_mbar} mbar, rail ${L.rail_max_bar} bar, EGT ${L.egt_max_c} °C</p>
    ${n ? `<p><b>Palier ${n} :</b> couple +${r.demande} %, turbo +${r.turbo} % (+${r.turbo_plus_mbar} mbar), rail +${r.rail} %, lambda ≥ ${r.lambda_plancher}</p>
    <button class="btn principal" id="smAppliquer">Appliquer le palier ${n}</button>
    <button class="btn" id="smLog">${m.en_cours ? "Log du palier " + m.en_cours + " en cours…" : "Log de validation du palier " + n}</button>`
         : `<p>Dernier palier validé.</p>`}`;
  if (!n) return;
  $("#smAppliquer").onclick = async e => {
    const acc = await stageAccepte("max" + n); if (!acc) return;
    occupe(e.target, true);
    try { const x = await api("/api/stage", {json:{...acc, stage:"max" + n, materiel:materielS2(), style:styleStage()}}); afficherBanc(x); vue("banc"); majApresModif(); }
    catch (er) {} finally { occupe(e.target, false); }
  };
  $("#smLog").onclick = async e => {
    if (!confirm(`Le palier ${n} doit être écrit dans le calculateur (checksum corrigé). Démarrer le log ?`)) return;
    try { await api("/api/stage/max/log", {json:{palier:n}}); toast("Log démarré : deux accélérations à fond en 3e, puis arrête le log"); stageMax(); }
    catch (er) {}
  };
}

// ---------- logs numérotés pour compléter le profil ----------
async function planStage(stage) {
  etat.stagePlan = stage;
  $$("#psStages [data-ps]").forEach(b => b.classList.toggle("principal", b.dataset.ps === stage));
  let pl; try { pl = await api("/api/stage/plan?stage=" + stage); } catch (e) { return; }
  if (!pl.manque.length) {
    $("#psCorps").innerHTML = `<p class="ok">✅ Profil complet pour le stage ${stage} : tu peux l'appliquer.</p>${pl.note ? `<p class="st">${pl.note}</p>` : ""}`; return;
  }
  const lib = r => (pl.libelles[r] || r).split(" (")[0];
  const logs = pl.logs, n = logs.length;
  const courant = logs.find(l => !l.fait) || logs[0];
  const faits = logs.filter(l => l.fait).length;
  // fil des étapes : ✔ fait, ▶ à faire maintenant, ○ ensuite
  let h = `<div class="ps-fil">${logs.map(l => `<span class="ps-etape ${l.fait ? "fait" : l === courant ? "courant" : ""}"
      title="${l.titre}">${l.fait ? "✔" : l === courant ? "▶" : "○"} ${l.ordre}</span>`).join('<span class="ps-trait"></span>')}
    <span class="petit">&nbsp;${faits}/${n} logs faits — il manque : <b>${pl.manque.map(lib).join(", ")}</b></span></div>
    <p class="petit">${pl.connecte ? "Interface connectée." : "Interface non connectée : le bouton « Lancer » s'y connecte tout seul (interface branchée, contact mis)."}
    Chaque log s'analyse tout seul à l'arrêt et complète le profil.</p>${pl.note ? `<p class="st">${pl.note}</p>` : ""}`;
  h += logs.map(l => {
    const f = l.fait, cours = pl.en_cours === l.numero, ouvert = l === courant || cours;
    const statut = cours ? `<span class="puce attention">● enregistrement</span>` :
      f ? `<span class="puce ok">✔ fait le ${f.date}</span>` : `<span class="puce vide">à faire</span>`;
    // paramètres présélectionnés (cases cochées) : canaux réels si connecté, sinon les signaux demandés
    const params = (l.canaux_det && l.canaux_det.length)
      ? l.canaux_det.map(c => `<label class="ps-param"><input type="checkbox" data-canal="${c.id}" checked> ${c.signal}</label>`).join("")
      : l.signaux.map(sg => `<label class="ps-param"><input type="checkbox" checked disabled> ${sg}</label>`).join("");
    const bouton = cours ? `<button class="btn" data-stop="1">■ Arrêter et analyser</button>`
      : `<button class="btn ${ouvert ? "principal" : ""}" data-log="${l.numero}" ${l.impossible ? "disabled" : ""}>▶ ${f ? "Refaire" : "Lancer"} le log ${l.ordre}</button>`;
    return `<details class="carte-panneau ps-log" ${ouvert ? "open" : ""} data-num="${l.numero}">
      <summary class="titre-carte"><b>Étape ${l.ordre}/${n} — ${l.titre}</b> ${statut}</summary>
      <p><b>Pour :</b> ${l.roles.map(lib).join(", ")}</p>
      <div class="ps-params">${params}</div>
      ${l.manquants.length ? `<p class="st">Absent sur cette connexion : ${l.manquants.join(", ")}</p>` : ""}
      <p><b>Conduite :</b> ${l.conduite}</p>
      ${l.impossible ? `<p class="st">⛔ ${l.impossible}</p>` : ""}
      ${f && f.confirmes && f.confirmes.length ? `<p class="ok">Confirmé : ${f.confirmes.map(lib).join(", ")}</p>` : ""}
      ${f && f.a_valider && f.a_valider.length ? `<p class="st">À valider à la main : ${f.a_valider.join(" ; ")}</p>` : ""}
      ${bouton}</details>`;
  }).join("");
  const nl = Object.values(pl.non_loggables || {});
  if (nl.length) h += `<p class="petit">${nl.join("<br>")}</p>`;
  $("#psCorps").innerHTML = h;
  $$("#psCorps [data-log]").forEach(b => b.onclick = async () => {
    const carte = b.closest(".ps-log");
    const canaux = [...carte.querySelectorAll("[data-canal]")].filter(x => x.checked).map(x => x.dataset.canal);
    occupe(b, true);
    try {
      await api("/api/stage/log", {json:{stage, numero:+b.dataset.log, canaux: canaux.length ? canaux : null}});
      toast("Log lancé : roule en suivant la conduite indiquée"); planStage(stage);
    } catch (e) { /* message déjà affiché */ }
    finally { occupe(b, false); }
  });
  $$("#psCorps [data-stop]").forEach(b => b.onclick = async () => {
    await api("/api/diag/log/arreter", {json:{}}); toast("Log arrêté : analyse automatique en cours"); setTimeout(() => planStage(stage), 4000);
  });
}
$$("#psStages [data-ps]").forEach(b => b.onclick = () => planStage(b.dataset.ps));

// ---------- log seul : identification des cartes, par catégorie ----------
async function logSeul() {
  let pl; try { pl = await api("/api/log_seul"); } catch (e) { return; }
  if (!pl.ouvert) { $("#lsContexte").innerHTML = ""; $("#lsCorps").innerHTML = '<p class="petit">Ouvre d\'abord la carto de la voiture à loguer.</p>'; return; }
  const lib = r => (pl.libelles[r] || r).split(" (")[0];
  $("#lsContexte").innerHTML = `<div><span>Carto</span><b>${pl.fichier || "—"}</b></div><div><span>Calculateur</span><b>${pl.calculateur || "—"}</b></div>
    <div><span>Logiciel</span><b>${pl.logiciel || "—"}</b></div><div><span>Moteur</span><b>${pl.carburant}</b></div>
    <div><span>Interface</span><b>${pl.connecte ? pl.session + (pl.lent ? " (lente : " + pl.limite + " paramètres max)" : "") : "non connectée (le bouton « Lancer » s'y connecte tout seul)"}</b></div>`;
  const toutes = pl.categories.flatMap(c => c.etapes);
  const courant = toutes.find(e => pl.en_cours === e.numero) || toutes.find(e => !e.fait && e.a_identifier.length && !e.impossible)
               || toutes.find(e => !e.fait && !e.impossible);
  let h = `<div class="ps-fil">${toutes.map(e => `<span class="ps-etape ${e.fait ? "fait" : e === courant ? "courant" : ""}"
      title="${e.categorie} — ${e.titre}">${e.fait ? "✔" : e === courant ? "▶" : "○"} ${e.ordre}</span>`).join('<span class="ps-trait"></span>')}
    <span class="petit">&nbsp;${pl.faits}/${pl.total} étapes faites${pl.a_identifier.length ? " — reste à identifier : <b>" + pl.a_identifier.map(lib).join(", ") + "</b>" : " — toutes les cartes loggables sont identifiées"}</span></div>${pl.note ? `<p class="st">${pl.note}</p>` : ""}`;
  for (const c of pl.categories) {
    h += `<h3 class="ls-cat">${c.titre}</h3>`;
    h += c.etapes.map(e => {
      const f = e.fait, cours = pl.en_cours === e.numero, ouvert = e === courant || cours;
      const statut = cours ? `<span class="puce attention">● enregistrement</span>` : f ? `<span class="puce ok">✔ fait le ${f.date}</span>`
        : e.impossible ? `<span class="puce danger">impossible ici</span>` : !e.a_identifier.length ? `<span class="puce ok">déjà connue</span>` : `<span class="puce vide">à faire</span>`;
      const params = e.canaux_det.length
        ? e.canaux_det.map(d => `<label class="ps-param" title="${d.nom}"><input type="checkbox" data-canal="${d.id}" checked> ${d.signal}${d.cle ? " *" : ""}</label>`).join("")
          + e.autres.map(d => `<label class="ps-param petit" title="${d.nom} — décoché pour garder une lecture rapide"><input type="checkbox" data-canal="${d.id}"> ${d.signal}</label>`).join("")
        : e.signaux.map(sg => `<label class="ps-param"><input type="checkbox" checked disabled> ${sg}</label>`).join("");
      const bouton = cours ? `<button class="btn" data-stop="1">■ Arrêter et analyser</button>`
        : `<button class="btn ${ouvert ? "principal" : ""}" data-log="${e.numero}" ${e.impossible ? "disabled" : ""}>▶ ${f ? "Refaire" : "Lancer"} l'étape ${e.ordre}</button>`;
      return `<details class="carte-panneau ps-log" ${ouvert ? "open" : ""} data-num="${e.numero}">
        <summary class="titre-carte"><b>Étape ${e.ordre}/${pl.total} — ${e.titre}</b> ${statut}</summary>
        <p><b>Cartes :</b> ${e.roles.map(r => lib(r) + (e.connus.includes(r) ? " ✔" : "")).join(", ")}</p>
        <div class="ps-params">${params}</div>
        ${e.canaux_det.length ? `<p class="petit">* indispensable. ${e.canaux_det.length} paramètre(s) coché(s) : environ ${e.cadence} mesure(s) par seconde.</p>` : ""}
        ${e.manquants.length ? `<p class="st">Absent sur cette connexion : ${e.manquants.join(", ")}</p>` : ""}
        <p><b>Conduite :</b> ${e.conduite}</p>
        ${e.impossible ? `<p class="st">⛔ ${e.impossible}</p>` : ""}
        ${f && f.confirmes && f.confirmes.length ? `<p class="ok">Identifiée(s) : ${f.confirmes.map(lib).join(", ")}</p>` : ""}
        ${f && f.a_valider && f.a_valider.length ? `<p class="st">À valider à la main (onglet Stages) : ${f.a_valider.join(" ; ")}</p>` : ""}
        <div class="ligne-form"><label>Nom du log <input data-nom value="${e.nom_log}" style="width:240px"></label> ${bouton}</div></details>`;
    }).join("");
  }
  $("#lsCorps").innerHTML = h;
  $$("#lsCorps [data-log]").forEach(b => b.onclick = async () => {
    const carte = b.closest(".ps-log");
    const canaux = [...carte.querySelectorAll("[data-canal]")].filter(x => x.checked).map(x => x.dataset.canal);
    occupe(b, true);
    try {
      await api("/api/log_seul/lancer", {json:{numero:+b.dataset.log, canaux: canaux.length ? canaux : null, nom: carte.querySelector("[data-nom]").value}});
      toast("Log lancé : roule en suivant la conduite indiquée"); logSeul();
    } catch (e) { /* message déjà affiché */ }
    finally { occupe(b, false); }
  });
  $$("#lsCorps [data-stop]").forEach(b => b.onclick = async () => {
    await api("/api/diag/log/arreter", {json:{}}); toast("Log arrêté : analyse automatique en cours"); setTimeout(logSeul, 4000); setTimeout(logSeul, 15000);
  });
}

// ---------- banc ----------
$("#btnBanc").onclick = async e => { occupe(e.target, true); try { afficherBanc(await api("/api/banc")); } finally { occupe(e.target, false); } };
function afficherBanc(r) {
  const a = r.resume_ref, b = r.resume, p = r.modifie.points, q = r.reference ? r.reference.points : null;
  const gain = (x, y) => a ? `<span class="gain">${y - x >= 0 ? "+" : ""}${fmt(y - x)}</span>` : "";
  $("#tuilesBanc").innerHTML = [
    ["Puissance moteur", `${fmt(b.puissance_ch)} ch${a ? gain(a.puissance_ch, b.puissance_ch) : ""}`, a ? `origine ${fmt(a.puissance_ch)} ch` : `à ${b.a_regime} tr/min`],
    ["Couple", `${fmt(b.couple_nm)} Nm${a ? gain(a.couple_nm, b.couple_nm) : ""}`, a ? `origine ${fmt(a.couple_nm)} Nm` : `à ${b.couple_a} tr/min`],
    ["Puissance réelle estimée", `${fmt(b.puissance_reelle_ch)} ch${a ? gain(a.puissance_reelle_ch, b.puissance_reelle_ch) : ""}`,
     `à ${b.reelle_a} tr/min · ${fmt(b.couple_reel_nm)} Nm` + (a ? ` · origine ${fmt(a.puissance_reelle_ch)} ch` : "")],
    ["Puissance roue (estim.)", `${fmt(b.puissance_roue_ch)} ch`, "après pertes de transmission"],
    ["Verdict", {ok:"✔ Sain", attention:"⚠ À surveiller", danger:"✖ Risqué"}[r.verdict], r.verdict_texte + (r.calibration !== 1 ? ` · calibré ×${r.calibration}` : "")]
  ].map(([l, v, s]) => `<div class="tuile"><div class="l">${l}</div><div class="v">${v}</div><div class="s">${s}</div></div>`).join("");
  const rx = p.map(x => x.regime), tr = [];
  if (q) tr.push({x:rx, y:q.map(x => x.puissance_ch), name:"Puissance origine", line:{color:COUL.avant, dash:"dot", width:2}},
                 {x:rx, y:q.map(x => x.couple_nm), name:"Couple origine", yaxis:"y2", line:{color:COUL.avant, dash:"dash", width:2}});
  tr.push({x:rx, y:p.map(x => x.puissance_reelle_ch), name:"Puissance réelle estimée", line:{color:COUL.dan, width:2, dash:"dashdot", shape:"spline"}});
  tr.push({x:rx, y:p.map(x => x.puissance_ch), name:"Puissance (ch)", line:{color:COUL.accent, width:3, shape:"spline"}},
          {x:rx, y:p.map(x => x.couple_nm), name:"Couple (Nm)", yaxis:"y2", line:{color:COUL.info, width:3, shape:"spline"}});
  Plotly.react("graphPuissance", tr, {...LAYOUT, title:{...LAYOUT.title, text:"Courbes de puissance et de couple (pleine charge)"},
    xaxis:{...LAYOUT.xaxis, title:"Régime (tr/min)"}, yaxis:{...LAYOUT.yaxis, title:"ch"},
    yaxis2:{title:"Nm", overlaying:"y", side:"right", gridcolor:"rgba(0,0,0,0)", tickformat:".0f"}}, CFG);
  const tl = [{x:rx, y:p.map(x => x.lambda), name:"Lambda", line:{color:COUL.accent, width:3}},
              {x:rx, y:p.map(x => x.egt_c), name:"EGT (°C)", yaxis:"y2", line:{color:COUL.dan, width:3}}];
  if (q) tl.unshift({x:rx, y:q.map(x => x.lambda), name:"Lambda origine", line:{color:COUL.avant, dash:"dot"}},
                    {x:rx, y:q.map(x => x.egt_c), name:"EGT origine", yaxis:"y2", line:{color:COUL.avant, dash:"dash"}});
  Plotly.react("graphLambda", tl, {...LAYOUT, title:{...LAYOUT.title, text:"Lambda et température d'échappement"},
    shapes:[{type:"line", xref:"paper", x0:0, x1:1, y0:1.05, y1:1.05, line:{color:COUL.att, dash:"dot", width:1}}],
    xaxis:{...LAYOUT.xaxis, title:"tr/min"}, yaxis:{...LAYOUT.yaxis, title:"λ"}, yaxis2:{title:"°C", overlaying:"y", side:"right", gridcolor:"rgba(0,0,0,0)", tickformat:".0f"}}, CFG);
  const tt = [{x:rx, y:p.map(x => x.turbo_mbar), name:"Turbo (mbar abs)", line:{color:COUL.violet, width:3}},
              {x:rx, y:p.map(x => x.rail_bar), name:"Rail (bar)", yaxis:"y2", line:{color:COUL.att, width:3}}];
  if (q) tt.unshift({x:rx, y:q.map(x => x.turbo_mbar), name:"Turbo origine", line:{color:COUL.avant, dash:"dot"}});
  Plotly.react("graphTurbo", tt, {...LAYOUT, title:{...LAYOUT.title, text:"Pression turbo et rail"},
    xaxis:{...LAYOUT.xaxis, title:"tr/min"}, yaxis:{...LAYOUT.yaxis, title:"mbar"}, yaxis2:{title:"bar", overlaying:"y", side:"right", gridcolor:"rgba(0,0,0,0)", tickformat:".0f"}}, CFG);
  $("#alertes").innerHTML = r.alertes.map(x => `<div class="alerte ${x.niveau}"><b></b><span>${x.texte}</span></div>`).join("");
  $("#avertBanc").textContent = r.avertissement;
}

// ---------- bibliothèque ----------
async function chargerSavoir() {
  let r; try { r = await api("/api/savoir"); } catch (e) { return; }
  $("#savoirActif").checked = r.actif;
  const niv = r.fichier || r.niveaux;
  $("#savoirNiveaux").innerHTML = niv.map(n => `<div class="tuile"><div class="l">${n.libelle}</div><div class="v">${n.nb}</div>
    <div class="s">${r.fichier ? "fichier ouvert" : "tous logiciels"}</div></div>`).join("");
  const t = r.dernier_test;
  $("#savoirTestRes").textContent = t ? `Dernier banc de test (${t.quand.replace("T", " ")}, ${t.logiciels_test} logiciels jamais vus) : `
    + `rôles corrects ${t["taux_reconnaissance_%"] ?? "–"} %, fausses identifications ${t["taux_fausses_%"] ?? "–"} %, `
    + `adresses ${t["taux_adresses_%"] ?? "–"} %, dimensions ${t["taux_dimensions_%"] ?? "–"} %, `
    + `inconnues respectées ${t["taux_inconnues_respectees_%"] ?? "–"} %` : "Aucun banc de test encore lancé.";
}
$("#savoirActif").onchange = async e => { await api("/api/savoir/actif", {json:{actif:e.target.checked}}); chargerSavoir(); };
$("#savoirTest").onclick = async () => { await api("/api/savoir/evaluer", {json:{}}); toast("Banc de test lancé (voir Travaux en cours)"); };
setInterval(() => { if ($("#v-biblio").classList.contains("actif")) chargerSavoir(); }, 15000);   // chiffres toujours à jour

async function chargerBiblio() {
  chargerSavoir();
  chargerDisques();
  const b = await api("/api/biblio");
  $("#listeDossiers").innerHTML = b.dossiers.map(d => `<div class="ligne-form"><span class="puce">${d}</span>
    <button class="btn discret" data-d="${d.replace(/"/g, "&quot;")}">Retirer</button></div>`).join("") || '<p class="petit">Aucun dossier pour l\'instant.</p>';
  $$("#listeDossiers [data-d]").forEach(x => x.onclick = async () => { await api("/api/biblio/dossier", {json:{chemin:x.dataset.d, retirer:true}}); chargerBiblio(); });
  $("#tuilesBiblio").innerHTML = [["Fichiers indexés", b.fichiers], ["Types de calculateur", b.calculateurs],
    ["Cartes reconnaissables", b.reconnaissables], ["Fichiers A2L / DAMOS lus", b.descripteurs], ["Paires ori / modifié", b.paires], ["Modifs apprises", b.cartes],
    ["État", b.en_cours ? "analyse en cours…" : (b.dernier ? "à jour (" + b.dernier + ")" : "en attente")]]
    .map(([l, v]) => `<div class="tuile"><div class="l">${l}</div><div class="v">${v}</div></div>`).join("");
  $("#parEcu").innerHTML = b.par_ecu.length ? `<table class="simple"><tr><th>Calculateur</th><th>Fichiers</th><th>Paires apprises</th><th>Cartes reconnaissables</th></tr>` +
    b.par_ecu.map(e => `<tr><td>${e.ecu}</td><td>${e.fichiers}</td><td>${e.paires}</td><td>${e.reconnaissables}</td></tr>`).join("") + "</table>" : '<p class="petit">—</p>';
}
async function ajouterDossier(c) { c = (c || $("#inpDossier").value).trim(); if (!c) return toast("Choisis un disque ou un dossier", true);
  await api("/api/biblio/dossier", {json:{chemin:c}}); $("#inpDossier").value = ""; toast("Ajouté : " + c + " — analyse lancée"); chargerBiblio(); }
$("#btnAjDossier").onclick = () => ajouterDossier();
$("#btnParcourir").onclick = async () => {
  if (window.pywebview && window.pywebview.api) {           // explorateur Windows natif
    const c = await window.pywebview.api.choisir_dossier(); if (c) { $("#inpDossier").value = c; ajouterDossier(c); } return;
  }
  explorer("");                                              // repli : explorateur intégré
};
async function chargerDisques() {
  const l = await api("/api/lecteurs");
  $("#disques").innerHTML = l.dossiers.map(d => `<button class="disque" data-c="${d.chemin.replace(/"/g, "&quot;")}" title="Ajouter ce disque à la bibliothèque">
     <b>💽 ${d.nom}</b><span>${d.info || ""}</span></button>`).join("") || '<p class="petit">Aucun disque détecté.</p>';
  $$("#disques .disque").forEach(b => b.onclick = () => explorer(b.dataset.c));
}
async function explorer(chemin) {
  const l = await api("/api/lecteurs?chemin=" + encodeURIComponent(chemin));
  const m = $("#explorateur"); m.hidden = false;
  $("#exChemin").textContent = l.chemin || "Ordinateur";
  $("#exListe").innerHTML = (l.parent !== null ? `<div class="ex" data-c="${(l.parent || "").replace(/"/g, "&quot;")}">⬆ Dossier parent</div>` : "") +
    l.dossiers.map(d => `<div class="ex" data-c="${d.chemin.replace(/"/g, "&quot;")}">📁 ${d.nom} <span class="petit">${d.info || ""}</span></div>`).join("");
  $$("#exListe .ex").forEach(x => x.onclick = () => explorer(x.dataset.c));
  $("#exChoisir").disabled = !l.chemin; $("#exChoisir").onclick = () => { m.hidden = true; ajouterDossier(l.chemin); };
}
$("#exFermer").onclick = () => $("#explorateur").hidden = true;
$("#btnIndexer").onclick = async () => { await api("/api/biblio/indexer", {json:{}}); toast("Analyse lancée"); setTimeout(chargerBiblio, 1500); };
$("#btnProps").onclick = async e => {
  occupe(e.target, true);
  try {
    const p = await api("/api/biblio/propositions");
    $("#props").innerHTML = p.length ? `<table class="simple"><tr><th></th><th>Carte</th><th>Rôle</th><th>Sources</th><th>Même logiciel</th><th>Gain médian</th></tr>` +
      p.map(x => `<tr><td><input type="checkbox" value="${x.offset}" checked></td><td>${x.carte}</td><td>${x.role || "—"}</td><td>${x.sources}</td><td>${x.meme_logiciel}</td><td>${x["gain_median_%"] > 0 ? "+" : ""}${x["gain_median_%"]} %</td></tr>`).join("") + "</table>"
      : "Aucune modification apprise ne correspond encore à ce fichier. Ajoute des paires ori/modifié du même calculateur.";
  } finally { occupe(e.target, false); }
};
$("#btnAppProps").onclick = async () => {
  const o = $$("#props input:checked").map(x => x.value);
  if (!o.length) return toast("Rien de sélectionné", true);
  const r = await api("/api/biblio/appliquer", {json:{offsets:o}}); toast(`${r.appliquees} cartes appliquées — lance le banc`); majApresModif();
};

// ---------- assistant ----------
// Mise en forme des réponses de l'IA (gras, italique, listes, titres) : le texte est d'abord échappé, aucun HTML
// venant de l'IA n'est jamais interprété.
function mdIA(t) {
  const e = String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  return e.split("\n").map(l => {
    l = l.replace(/^\s*#{1,6}\s+(.*)$/, "<b>$1</b>")
         .replace(/^\s*[-*•]\s+/, "• ")
         .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
         .replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, "$1<i>$2</i>")
         .replace(/`([^`\n]+)`/g, "<code>$1</code>")
         .replace(/\*\*/g, "");                      // ** restés seuls (réponse en cours d'écriture)
    return l;
  }).join("<br>");
}
function bulle(t, cls) { const d = document.createElement("div"); d.className = "msg " + cls; d.textContent = t; $("#fil").append(d); $("#fil").scrollTop = 1e9; return d; }
// Une seule question à la fois : pendant la réponse, « Envoyer » devient « Arrêter » (la génération est coupée
// aussi sur le téléphone). L'historique de la page repart à zéro à chaque lancement ; la mémoire durable de
// l'IA (ta façon de travailler, vos travaux) est gardée côté MapGab.
const conv = {ctrl: null};
async function envoyer(t) {
  if (conv.ctrl) return toast("Attends la fin de la réponse, ou clique sur Arrêter");
  t = (t || $("#inpChat").value).trim(); if (!t) return;
  $("#inpChat").value = ""; bulle(t, "moi");
  const att = bulle("L'IA réfléchit… (voir « Ce qui se passe » à droite)", "ia attente");
  conv.ctrl = new AbortController();
  $("#btnChat").textContent = "Arrêter";
  enAttente++; setTimeout(majTravaux, 350);
  let rep = "";
  try {
    const r = await fetch("/api/chat/flux", {method: "POST", headers: {"Content-Type": "application/json"},
                                             body: JSON.stringify({message: t, historique: etat.chat}),
                                             signal: conv.ctrl.signal});
    if (!r.ok || !r.body) throw new Error("flux");
    const lect = r.body.getReader(), dec = new TextDecoder();
    for (;;) {
      const {value, done} = await lect.read(); if (done) break;
      rep += dec.decode(value, {stream: true});
      rep = rep.replace(/🔎 Vérification sur Internet…\r/, "");   // le résultat remplace « vérification… »
      if (rep.trim()) { att.className = "msg ia"; att.innerHTML = mdIA(rep); $("#fil").scrollTop = 1e9; }
    }
    if (!rep.trim()) att.textContent = "(pas de réponse)";
    etat.chat.push({role:"user", content:t}, {role:"assistant", content:rep});
    etat.chat = etat.chat.slice(-12);
    majApresModif();
  } catch (e) {
    if (e.name === "AbortError") { att.className = "msg ia"; att.innerHTML = mdIA((rep ? rep + "\n" : "") + "(réponse arrêtée)"); }
    else att.textContent = "Erreur de l'assistant";
  } finally {
    conv.ctrl = null; $("#btnChat").textContent = "Envoyer";
    enAttente--; setTimeout(majTravaux, 50);
  }
}
function nouvelleConversation() {
  if (conv.ctrl) conv.ctrl.abort();
  if (etat.chat.length) api("/api/chat/clore", {json: {message: "", historique: etat.chat}}).catch(() => {});
  etat.chat = []; $("#fil").innerHTML = ""; toast("Nouvelle conversation (l'IA garde en mémoire ce qui compte)");
}
$("#btnChat").onclick = () => conv.ctrl ? conv.ctrl.abort() : envoyer();
$("#btnNouvelle").onclick = nouvelleConversation;
$("#inpChat").addEventListener("keydown", e => { if (e.key === "Enter") envoyer(); });
$$(".suggestions button").forEach(b => b.onclick = () => envoyer(b.textContent));

// ---------- profil ----------
async function chargerProfil() {
  const p = await api("/api/profil"); etat.profil = p;
  const opts = sel => '<option value="">—</option>' + p.cartes.map(c => `<option value="${c.offset}" ${sel.includes(c.offset.toLowerCase()) ? "selected" : ""}>${c.nom} (${c.taille})</option>`).join("");
  $("#formRoles").className = "form-roles";
  $("#formRoles").innerHTML = Object.entries(p.roles).map(([k, l]) => {
    let v = p.profil.cartes[k] || []; v = (Array.isArray(v) ? v : [v]).map(x => x.toLowerCase());
    const n = p.multiples.includes(k) ? 3 : 1;
    return `<label><span>${l}${p.obligatoires.includes(k) ? ' <em class="etoile">*</em>' : ""}</span><span>${Array.from({length:n}, (_, i) =>
      `<select data-role="${k}" style="width:100%;margin-bottom:4px">${opts(v[i] ? [v[i]] : [])}</select>`).join("")}</span></label>`;
  }).join("");
  const M = p.profil.moteur, lib = {nom:"Moteur", cylindres:"Cylindres", cylindree_cm3:"Cylindrée (cm³)", rendement_volumetrique:"Rendement volumétrique",
    t_admission_c:"T° admission (°C)", pertes_transmission:"Pertes transmission (0–1)", limite_embrayage_nm:"Limite embrayage (Nm)",
    egt_max_c:"EGT maxi (°C)", rail_max_bar:"Rail maxi (bar)", turbo_max_mbar:"Turbo maxi (mbar abs)", t_air_max_c:"Air admission maxi (°C)", angle_injection_max_deg:"Durée injection maxi (°)", lambda_mini:"Lambda mini",
    puissance_origine_ch:"Puissance d'origine connue (ch)", couple_origine_nm:"Couple d'origine connu (Nm)", depassement_limites_pct:"Dépassement toléré des limites matérielles (turbo, rail, embrayage) en % (0-10)", regime_min:"Régime mini banc", regime_max:"Régime maxi banc", regime_max_gain:"Gain jusqu'à (tr/min, 5500 maxi)", rendement_maxi:"Rendement maxi (0,36-0,42)", pas_regime:"Pas (tr/min)"};
  $("#formMoteur").className = "form-moteur";
  $("#formMoteur").innerHTML = Object.entries(lib).map(([k, l]) => `<label>${l}<input data-m="${k}" value="${M[k] ?? ""}" ${k === "nom" ? "" : 'type="number" step="any"'}></label>`).join("") +
    '<p class="petit">Astuce : avec la puissance et le couple d\'origine (fiche technique), le banc se cale sur ta voiture.</p>';
}
$("#btnProfil").onclick = async () => {
  const cartes = {};
  $$("#formRoles select").forEach(s => { if (!s.value) return; const k = s.dataset.role;
    if (etat.profil.multiples.includes(k)) (cartes[k] = cartes[k] || []).push(s.value); else cartes[k] = s.value; });
  const moteur = {};
  $$("#formMoteur input").forEach(i => moteur[i.dataset.m] = i.type === "number" ? (i.value === "" ? null : +i.value) : i.value);
  const r = await api("/api/profil", {json:{cartes, moteur}});
  toast(r.manquants.length ? "Profil enregistré (incomplet)" : "Profil enregistré et complet");
};

rafraichir(); evenements();

// =====================================================================
// DIAGNOSTIC (AlfaLog intégré)
// =====================================================================
const D = {etat:null, depuis:0, mm:{}, trace:{}, minuteur:null};
$$("#ongletsDiag button").forEach(b => b.onclick = () => ongletDiag(b.dataset.d));
function ongletDiag(d) {
  $$("#ongletsDiag button").forEach(x => x.classList.toggle("actif", x.dataset.d === d));
  $$("#v-diag .sous").forEach(s => s.classList.toggle("actif", s.id === "d-" + d));
  if (d === "logs") { chargerLogs(); chargerVehicules(); }
  if (d === "logseul") logSeul();
  if (d === "defauts") chargerMarques().catch(() => {});
  setTimeout(() => window.dispatchEvent(new Event("resize")), 50);
}
async function chargerPorts() {
  const r = await api("/api/diag/ports");
  $("#dPort").innerHTML = r.ports.map(p => `<option value="${p.port}">${p.bluetooth ? "🔵 " : ""}${p.description}${p.derniere ? " · dernière connexion" : ""}</option>`).join("") || '<option value="">aucun port détecté</option>';
  $("#dEcu").innerHTML = r.ecus.map(e => `<option value="${e.id}">${e.nom}</option>`).join("");
  majModeDiag();
}
function majModeDiag() { $("#dEcuL").style.display = $("#dMode").value === "obd" ? "none" : "";
  $("#dCstL").style.display = $("#dMode").value === "obd" ? "" : "none"; }
$("#dMode").onchange = () => { D.modeChoisi = true; majModeDiag(); };
$("#dPort").onchange = () => { D.portChoisi = true; };
$("#dRafr").onclick = chargerPorts;
$("#dConnecter").onclick = async e => {
  occupe(e.target, true);
  try {
    const r = await api("/api/diag/connecter", {json:{port:$("#dPort").value, mode:$("#dMode").value, ecu:$("#dEcu").value, constructeur:$("#dCst").checked}});
    afficherEtatDiag(r); toast("Connecté"); ongletDiag("tdb"); afficherPlanLog();
  } finally { occupe(e.target, false); }
};
$("#dDeconnecter").onclick = async () => { D.modelesCharges = false; await api("/api/diag/deconnecter", {json:{}}); afficherEtatDiag(await api("/api/diag/etat")); };
function afficherEtatDiag(r) {
  D.etat = r;
  const p = $("#diagEtat");
  p.textContent = r.connecte ? `${r.session}${r.enregistrement ? " · ● enregistrement" : ""}` : "déconnecté";
  p.className = "puce " + (r.connecte ? (r.enregistrement ? "danger" : "ok") : "vide");
  const cst = r.constructeur;
  const cstTxt = cst ? (cst.depot ? `OBDb ${cst.depot} (${cst.parametres} paramètres en plus)` : `générique${cst.marque ? " (rien de plus trouvé pour " + cst.marque + ")" : ""}`) : "";
  $("#dCstChoix").hidden = !(r.connecte && r.mode === "obd" && cst && cst.marque);
  if (!$("#dCstChoix").hidden && !D.modelesCharges) chargerModeles();
  $("#dIdent").innerHTML = r.connecte ? Object.entries({Interface:r.interface, Protocole:r.protocole, ...(cst ? {"Protocole constructeur": cstTxt} : {}), ...r.ident})
    .map(([k, v]) => `<div>${k}</div><div>${v || "—"}</div>`).join("") : "—";
  $("#dCanaux").innerHTML = r.canaux.map(c => `<label><input type="checkbox" value="${c.id}" ${r.actifs.includes(c.id) ? "checked" : ""}>
     ${c.nom} <span class="petit">${c.unite}</span>${c.statut && c.statut !== "confirme" && c.statut !== "norme" ? ` <span class="st">${c.statut}</span>` : ""}</label>`).join("");
  construireJauges();
  if (r.connecte && !D.minuteur) D.minuteur = setInterval(rafraichirDirect, 400);
  if (!r.connecte && D.minuteur) { clearInterval(D.minuteur); D.minuteur = null; }
}
window.rafraichirDiag = async () => afficherEtatDiag(await api("/api/diag/etat"));      // voiture reliée au téléphone (mobile.js)
$("#dAppCanaux").onclick = async () => {
  const ids = $$("#dCanaux input:checked").map(i => i.value);
  const r = await api("/api/diag/canaux", {json:{ids}}); D.etat.actifs = r.actifs; construireJauges(); toast(`${r.actifs.length} paramètres lus`);
};
function construireJauges() {
  if (!D.etat) return;
  const can = D.etat.canaux.filter(c => D.etat.actifs.includes(c.id));
  D.mm = {}; D.trace = {};
  $("#dJauges").innerHTML = can.map(c => `<div class="jauge" id="j-${c.id.replace(/:/g, "_")}"><div class="l" title="${c.nom}">${c.nom}</div>
     <div><span class="v">—</span><span class="u">${c.unite}</span></div><div class="mm">min — · max —</div><div class="barre" style="width:0"></div></div>`).join("");
  Plotly.react("dGraphe", can.slice(0, 6).map((c, i) => ({x:[], y:[], name:`${c.nom} (${c.unite})`, yaxis: i ? "y" + (i + 1) : "y",
    line:{width:2}})), {...LAYOUT, title:{...LAYOUT.title, text:"En direct (60 dernières secondes)"}, xaxis:{...LAYOUT.xaxis, title:"s"},
    ...Object.fromEntries(can.slice(1, 6).map((c, i) => ["yaxis" + (i + 2), {overlaying:"y", visible:false}])), showlegend:true}, CFG);
  D.t0 = null;
}
async function rafraichirDirect() {
  if (!$("#v-diag").classList.contains("actif") && !D.etat?.enregistrement) return;
  let r; try { r = await api("/api/diag/direct?depuis=" + D.depuis); } catch (_) { return; }
  if (r.connecte === false) { afficherEtatDiag(await api("/api/diag/etat")); return; }      // MapGab s'est déconnecté tout seul
  $("#dCadence").textContent = r.cadence ? `${r.cadence} lectures/s` + (r.enregistrement ? ` · enregistrement : ${r.enregistrement}` : "") : "";
  for (const [id, v] of Object.entries(r.dernier)) {
    const el = $("#j-" + id.replace(/:/g, "_")); if (!el) continue;
    const m = D.mm[id] = D.mm[id] || {min:v, max:v}; m.min = Math.min(m.min, v); m.max = Math.max(m.max, v);
    el.querySelector(".v").textContent = fmt(v, Math.abs(v) < 10 ? 2 : Math.abs(v) < 100 ? 1 : 0);
    el.querySelector(".mm").textContent = `min ${fmt(m.min, 1)} · max ${fmt(m.max, 1)}`;
    el.querySelector(".barre").style.width = (m.max > m.min ? (v - m.min) / (m.max - m.min) * 100 : 0) + "%";
  }
  if (r.points.length) {
    D.t0 = D.t0 || r.points[0][0];
    const can = D.etat.canaux.filter(c => D.etat.actifs.includes(c.id)).slice(0, 6);
    const xs = can.map(() => []), ys = can.map(() => []);
    r.points.forEach(([t, v]) => can.forEach((c, i) => { if (v[c.id] !== undefined) { xs[i].push(t - D.t0); ys[i].push(v[c.id]); } }));
    try { Plotly.extendTraces("dGraphe", {x:xs, y:ys}, can.map((_, i) => i), 600);
          const tmax = r.points[r.points.length - 1][0] - D.t0; Plotly.relayout("dGraphe", {"xaxis.range":[Math.max(0, tmax - 60), tmax]}); } catch (_) {}
    D.depuis = r.points[r.points.length - 1][0];
  }
}
$("#dRec").onclick = async () => { const r = await api("/api/diag/log/demarrer", {json:{nom:$("#dNomLog").value}}); toast("Enregistrement : " + r.fichier); afficherEtatDiag(await api("/api/diag/etat")); };
$("#dStop").onclick = async () => { await api("/api/diag/log/arreter", {json:{}}); toast("Log enregistré"); afficherEtatDiag(await api("/api/diag/etat")); setTimeout(afficherPlanLog, 4000); };

const aucunDefaut = '<p>✔ Aucun défaut enregistré.</p>';
async function montrerDefauts(l) {
  const cs = l.map(d => d.code).join(" "), t = l.length > 1 ? await api("/api/diag/codes?q=" + encodeURIComponent(cs)) : {};
  $("#dDefauts").innerHTML = l.length ? (t.conseil ? `<div class="alerte attention"><b></b><span>${t.conseil}</span></div>` : "") + l.map(ficheDefaut).join("") : aucunDefaut;
  D.lus = l.map(d => d.code);
  chercherInternet(l, async () => {            // fiches complétées par Internet : on ne redemande rien à la voiture
    const r = await api(`/api/diag/codes?q=${encodeURIComponent(cs)}&${choixDefaut("")}`), par = Object.fromEntries(r.resultats.map(x => [x.code, x]));
    $("#dDefauts").innerHTML = (r.conseil ? `<div class="alerte attention"><b></b><span>${r.conseil}</span></div>` : "") + l.map(d => ficheDefaut({...par[d.code] || d, statut: d.statut, source: d.source, passe: d.passe})).join("");
  });
}
const secondes = x => String(x).replace(".", ",") + " s";
$("#dLireDef").onclick = async e => {
  occupe(e.target, true); $("#dTemps").textContent = D.etat?.connecte ? "Lecture…" : "Connexion et lecture…";
  try {
    const neuf = !D.etat?.connecte, mode = D.modeChoisi ? $("#dMode").value : "";      // sinon : comme la dernière connexion réussie
    const r = await api("/api/diag/rapide", {json: {port: D.portChoisi ? $("#dPort").value : "", mode, ecu: $("#dEcu").value, marque: $("#dMarque").value, modele: $("#dModele").value.trim(), essence: $("#dCarbu").value === "essence"}});
    if (neuf) afficherEtatDiag(r.etat);
    $("#dTemps").textContent = `${r.defauts.length} code(s) en ${secondes(r.temps.total)}` + (neuf ? ` (connexion ${secondes(r.temps.connexion)}, lecture ${secondes(r.temps.lecture)})` : "");
    await montrerDefauts(r.defauts);
  } catch (x) { $("#dTemps").textContent = ""; throw x; } finally { occupe(e.target, false); }
};
// historique par voiture : affiché seulement quand on le demande
async function montrerHistorique(r) {
  const z = $("#dHistoBloc"); z.hidden = false;
  if (!r.voitures.length) { z.innerHTML = '<p class="petit">Encore rien. Chaque lecture et chaque effacement seront notés ici, voiture par voiture.</p>'; return; }
  const bouton = c => `<button class="btn discret" data-code="${echap(c.code)}" title="${echap(c.libelle || "")}">${echap(c.code)}</button>`;
  const ligne = p => p.genre === "lecture" ? (p.codes.length ? p.codes.map(bouton).join("") : "aucun défaut")
    : !p.ok ? "effacement refusé par le calculateur" : `effacé${p.avant.length ? " : " + p.avant.map(echap).join(", ") : ""}. ${p.codes.length ? "Encore là juste après : " + p.codes.map(bouton).join("") : "Plus aucun code juste après."}`;
  z.innerHTML = `<div class="ligne-form"><label>Voiture <select id="hiVoiture">${r.voitures.map(v => `<option value="${echap(v.cle)}">${echap(v.nom)} — ${v.derniere}</option>`).join("")}</select></label>
      <input id="hiNom" value="${echap(r.nom)}" maxlength="60" aria-label="Nom de la voiture" style="min-width:220px"> <button class="btn discret" id="hiNommer">Renommer</button>
      <button class="btn discret" id="hiOublier">Effacer cet historique</button></div>
    ${r.sure ? "" : '<p class="petit">Cette voiture ne donne pas son numéro de châssis : plusieurs voitures peuvent être mélangées ici.</p>'}
    ${r.reviennent.length ? `<div class="alerte danger"><b></b><span>Reviennent après effacement : ${r.reviennent.map(c => `${bouton(c)} ${c.fois} fois${c.module === "moteur" ? "" : " (" + echap(c.module) + ")"}`).join(" · ")}</span></div>` : ""}
    ${r.passages.slice(0, 30).map(p => `<div class="histo-ligne"><b>${p.date}</b>${p.module === "moteur" ? "" : " · " + echap(p.module)} — ${ligne(p)}</div>`).join("")}
    ${r.passages.length > 30 ? `<p class="petit">Les 30 derniers passages sur ${r.passages.length}.</p>` : ""}`;
  $("#hiVoiture").value = r.cle;
  $("#hiVoiture").onchange = async e => montrerHistorique(await api("/api/diag/historique?cle=" + encodeURIComponent(e.target.value)));
  $("#hiNommer").onclick = async () => montrerHistorique(await api("/api/diag/historique/nommer", {json: {cle: r.cle, nom: $("#hiNom").value}}));
  $("#hiOublier").onclick = async () => { if (confirm(`Effacer l'historique de « ${r.nom} » ? Les défauts de la voiture ne sont pas touchés.`)) montrerHistorique(await api("/api/diag/historique/oublier", {json: {cle: r.cle}})); };
}
$("#dHisto").onclick = async () => { const z = $("#dHistoBloc"); if (!z.hidden) { z.hidden = true; return; } montrerHistorique(await api("/api/diag/historique")); };
$("#dHistoBloc").addEventListener("click", e => { const c = e.target.closest("[data-code]"); if (c) { chercherCode(c.dataset.code); $("#dDefauts").scrollIntoView({behavior: "smooth", block: "nearest"}); } });
// recherche dans la base multimarque, sans voiture branchée
const choixDefaut = p => `${p}marque=${encodeURIComponent($("#dMarque").value)}&essence=${$("#dCarbu").value === "essence"}&modele=${encodeURIComponent($("#dModele").value.trim())}`;
async function chercherCode(q) {
  if (q !== undefined) $("#dCode").value = q;
  const t = $("#dCode").value.trim(); if (!t) return;
  clearTimeout(EX.minuteur); cacherPropositions();
  const r = await api(`/api/diag/codes?q=${encodeURIComponent(t)}&${choixDefaut("")}`);
  $("#dDefauts").innerHTML = (r.conseil ? `<div class="alerte attention"><b></b><span>${r.conseil}</span></div>` : "") + (!r.resultats.length
    ? "<p>Rien trouvé. Essaie un code (P0299) ou des mots simples (pression fap, sonde lambda, capteur roue).</p>"
    : r.detail ? r.resultats.map(ficheDefaut).join("")
    : `<p class="petit">${r.resultats.length} code(s). Clique pour ouvrir la fiche.</p>` + r.resultats.map(d => `<div class="defaut" style="cursor:pointer" data-code="${d.code}"><b>${d.code}</b> — ${echap(d.libelle)}</div>`).join(""));
  if (r.detail) chercherInternet(r.resultats, () => chercherCode());
}
// codes de marque inconnus : une recherche Internet, puis la mémoire
let netEnCours = false;
async function chercherInternet(l, suite) {
  const a = l.filter(d => d.cherchable).slice(0, 6); if (!a.length || netEnCours) return;
  netEnCours = true; let change = false, coupe = false;
  try {
    for (const d of a) {
      const z = $(`#dDefauts [data-net="${d.code}"]`); if (z) z.textContent = "Recherche de la définition sur Internet…";
      const r = await api("/api/diag/codes/internet", {json: {code: d.code, marque: $("#dMarque").value, modele: $("#dModele").value.trim()}});
      if (r.etat === "hors_ligne") { coupe = true; if (z) z.textContent = "Pas d'Internet : la définition sera cherchée la prochaine fois."; break; }
      change = true;
    }
  } catch (_) { coupe = true; } finally { netEnCours = false; }
  if (change && !coupe) suite();
}
$("#dDefauts").addEventListener("click", async e => {
  const v = e.target.closest("[data-verif]");
  if (v) {
    v.disabled = true; v.textContent = "Recherche…";
    const r = await api("/api/diag/codes/internet", {json: {code: v.dataset.verif, forcer: !!v.dataset.forcer, marque: $("#dMarque").value, modele: $("#dModele").value.trim()}});
    if (r.etat === "hors_ligne") { v.disabled = false; v.textContent = "Pas d'Internet, réessayer"; return; }
    return chercherCode(v.dataset.verif);
  }
  const b = e.target.closest("[data-avis]"); if (!b) return;
  await api("/api/diag/codes/avis", {json: {code: b.dataset.pour, avis: b.dataset.avis, libelle: b.dataset.libelle || "", marque: $("#dMarque").value, modele: $("#dModele").value.trim()}});
  toast(b.dataset.avis === "juste" ? "Définition confirmée et gardée" : "Définition oubliée"); chercherCode(b.dataset.pour);
});
$("#dDefauts").addEventListener("click", e => { const c = e.target.closest("[data-code]"); if (c) { chercherCode(c.dataset.code); $("#dCode").scrollIntoView({block: "center"}); } });
$("#dModules").addEventListener("click", e => { const c = e.target.closest("[data-code]"); if (c) chercherCode(c.dataset.code); });
$("#dChercher").onclick = () => chercherCode();
$("#dCode").addEventListener("keydown", e => { if (e.key === "Enter") chercherCode(); });
let marquesVues = false;
async function chargerMarques() {
  const r = await api("/api/diag/marques?marque=" + encodeURIComponent($("#dMarque").value));
  const noms = r.marques.map(m => `<option value="${m.cle}">${m.nom}${m.codes ? ` (${m.codes.toLocaleString("fr-FR")} codes)` : ""}</option>`).join("");
  const mq = $("#dMarque"), avant = mq.value;
  if (!marquesVues) {
    marquesVues = true;
    let garde = ""; try { garde = localStorage.getItem("mapgab_marque") || ""; } catch (_) {}
    $("#dMarque").innerHTML = '<option value="">Marque : reconnue toute seule</option>' + noms;
    $("#dMarque").value = garde;
    try { $("#dModele").value = localStorage.getItem("mapgab_modele") || ""; } catch (_) {}
    $("#dModele").onchange = () => { try { localStorage.setItem("mapgab_modele", $("#dModele").value); } catch (_) {} };
    $("#dMarque").onchange = () => { try { localStorage.setItem("mapgab_marque", $("#dMarque").value); } catch (_) {} proposer().catch(() => {}); };
  } else { mq.innerHTML = '<option value="">Marque : reconnue toute seule</option>' + noms; mq.value = avant; }
  $("#dNbCodes").textContent = `${r.nombre.generiques.toLocaleString("fr-FR")} codes communs à toutes les marques, ${r.nombre.constructeur.toLocaleString("fr-FR")} codes propres à une marque.`;
  const li = r.listes; if (li.en_cours) $("#dNbCodes").textContent = `Enregistrement des codes par marque : ${li.fait}/${li.total}…`;
  if (li.en_cours) setTimeout(() => chargerMarques().catch(() => {}), 2500);
}
$("#dEffDef").onclick = async e => {
  if (!D.etat?.connecte) { toast("Lis d'abord les défauts : note-les avant de les effacer", true); return; }
  if (!confirm("Effacer les défauts du calculateur ?\nMoteur arrêté, contact mis. Les défauts encore présents reviendront.")) return;
  occupe(e.target, true); $("#dTemps").textContent = "Effacement et vérification…";
  try {
    const r = await api("/api/diag/defauts/effacer", {json: {confirme: true, marque: $("#dMarque").value, modele: $("#dModele").value.trim(), essence: $("#dCarbu").value === "essence"}});
    $("#dTemps").textContent = (r.ok ? "Effacé" : "Non effacé") + ` et relu en ${secondes(r.temps)}`;
    toast(r.ok ? (r.restants.length ? `Effacé, mais ${r.restants.length} code(s) reviennent : défaut présent` : "Défauts effacés, plus aucun code") : "Le calculateur a refusé" + (r.refus ? " : " + r.refus : ""), !r.ok);
    await montrerDefauts(r.restants);
  } finally { occupe(e.target, false); }
};

// ---- pendant la frappe : quelques propositions, et la fiche dès que le code est complet. Rien d'affiché sinon. ----
const EX = {n: 0, minuteur: null};
const CODE_ENTIER = /^[PCBU][0-3][0-9A-F]{3}$/i;
function cacherPropositions() { EX.n++; $("#dExplorer").hidden = true; $("#dExListe").innerHTML = ""; }
async function proposer() {
  const q = $("#dCode").value.trim(), mots = q.split(/[\s,;/]+/).filter(Boolean);
  if (q.length < 2) return cacherPropositions();
  if (mots.every(c => CODE_ENTIER.test(c))) { cacherPropositions(); return chercherCode(); }
  const n = ++EX.n, r = await api(`/api/diag/explorer?marque=${encodeURIComponent($("#dMarque").value)}&q=${encodeURIComponent(q)}`);
  if (n !== EX.n) return;                      // une frappe plus récente est déjà partie
  $("#dExplorer").hidden = !r.total;
  $("#dExListe").innerHTML = r.codes.slice(0, 8).map(c => `<div class="defaut" style="cursor:pointer;padding:6px 12px;margin:4px 0" data-code="${c.code}"><b>${c.code}</b> — ${echap(c.libelle || "définition en anglais seulement")}</div>`).join("")
    + (r.total > 8 ? `<p class="petit">et ${(r.total - 8).toLocaleString("fr-FR")} autres : continue à taper pour préciser.</p>` : "");
}
$("#dExplorer").addEventListener("click", e => { const c = e.target.closest("[data-code]"); if (c) chercherCode(c.dataset.code); });
$("#dCode").addEventListener("input", () => { clearTimeout(EX.minuteur); EX.minuteur = setTimeout(() => proposer().catch(() => {}), 150); });

async function chargerLogs() {
  const l = await api("/api/diag/logs");
  const groupe = src => l.filter(x => (x.source || "MapGab") === src).map(x => `<option value="${x.nom}">${x.nom} (${x.date})</option>`).join("");
  const o = ["importés", "MapGab", "MultiECUScan", "Delphi"].map(src => { const g = groupe(src);
    return g ? `<optgroup label="Logs ${src}">${g}</optgroup>` : ""; }).join("");
  $("#dLogs").innerHTML = o || '<option value="">aucun log</option>';
  $("#ovLog").innerHTML = '<option value="">— aucun —</option>' + o;
}
$("#dOuvrirLog").onclick = async () => {
  const nom = $("#dLogs").value; if (!nom) return;
  const L = await api("/api/diag/log?nom=" + encodeURIComponent(nom)); D.log = L;
  if (!L.colonnes.length) return toast(L.erreur || "Ce log est vide", true);
  $("#dLogCols").innerHTML = L.colonnes.slice(1).map((c, i) => `<label><input type="checkbox" value="${i + 1}" ${i < 4 ? "checked" : ""}> ${echap(c)}</label>`).join("");
  $$("#dLogCols input").forEach(i => i.onchange = tracerLog); tracerLog();
};
function tracerLog() {
  const L = D.log; if (!L) return;
  const sel = $$("#dLogCols input:checked").map(i => +i.value);
  Plotly.react("dLogGraphe", sel.map((k, i) => ({x:L.donnees[0], y:L.donnees[k], name:L.colonnes[k], yaxis: i ? "y" + (i + 1) : "y", line:{width:2}})),
    {...LAYOUT, title:{...LAYOUT.title, text:$("#dLogs").value}, xaxis:{...LAYOUT.xaxis, title:L.colonnes[0]},
     ...Object.fromEntries(sel.slice(1).map((_, i) => ["yaxis" + (i + 2), {overlaying:"y", visible:false}]))}, CFG);
}

// superposition d'un log sur la carte affichée
$("#ovLog").onchange = async () => {
  if (!$("#ovLog").value || etat.carte == null) return;
  const r = await api(`/api/carte/${etat.carte}/points?log=${encodeURIComponent($("#ovLog").value)}`);
  const o = ['<option value="">—</option>'].concat(r.colonnes.map(c => `<option>${c}</option>`)).join("");
  $("#ovX").innerHTML = o; $("#ovY").innerHTML = o; $("#ovX").value = r.cx; $("#ovY").value = r.cy;
  $("#ovFx").value = r.fx; $("#ovFy").value = r.fy;
};
$("#ovAff").onclick = async () => {
  if (!$("#ovLog").value || etat.carte == null) return toast("Choisis une carte et un log", true);
  const r = await api(`/api/carte/${etat.carte}/points?log=${encodeURIComponent($("#ovLog").value)}&cx=${encodeURIComponent($("#ovX").value)}&cy=${encodeURIComponent($("#ovY").value)}`);
  if (!r.x.length) return toast("Aucun point exploitable (choisis les colonnes X et Y)", true);
  etat.surcouche = {x:r.x.map(v => v * +$("#ovFx").value), y:r.y.map(v => v * +$("#ovFy").value), nom:$("#ovLog").value};
  etat.mode = "valeurs"; $$("#ongletsVue button").forEach(x => x.classList.toggle("actif", x.dataset.m === "valeurs"));
  afficherCarte(etat.carte);
};

// ---- scan des modules ----
const echap = t => String(t ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
function ficheDefaut(d) {
  const liste = (t, l) => l && l.length ? `<b>${t}</b><ul>${l.map(x => `<li>${echap(x)}</li>`).join("")}</ul>` : "";
  const classe = d.causes_classees && d.causes_classees.length
    ? `<b>Causes, de la plus à la moins fréquente</b><ul>${d.causes_classees.map(x => `<li>${echap(x.texte)} <span class="petit">— ${x.proba}</span></li>`).join("")}</ul>` : "";
  const autres = (d.causes || []).filter(x => !(d.causes_classees || []).some(y => y.texte === x));
  const infos = [d.statut, d.source, d.precision && "précision : " + d.precision, d.difficulte && "réparation : " + d.difficulte, d.mode_degrade && "mode dégradé possible"].filter(Boolean).map(echap).join(" · ");
  const niveau = {sure: "", probable: '<span class="petit"> (à confirmer)</span>', inconnu: "", internet: '<span class="petit"> (Internet)</span>'}[d.niveau] ?? "";
  return `<div class="defaut"><h3>${echap(d.code)} — ${echap(d.libelle)}${niveau}</h3>
      <div class="petit">${infos}</div>
      ${d.passe ? (d.passe.genre === "revenu" ? `<div class="alerte danger"><b></b><span>${echap(d.passe.texte)}</span></div>` : `<div class="petit">${echap(d.passe.texte)}</div>`) : ""}
      ${d.portee ? `<div class="petit">${echap(d.portee)}</div>` : ""}
      ${d.avertissement ? `<div class="alerte attention"><b></b><span>${echap(d.avertissement)}</span></div>` : ""}
      ${d.origine ? `<p class="petit">Traduit par MapGab. Texte d'origine : « ${echap(d.origine)} »</p>` : ""}
      ${(d.choix || []).map((c, i) => `<div style="border:1px solid var(--bord,#334);border-radius:10px;padding:10px 12px;margin:10px 0"><h3>${i + 1}. ${echap(c.libelle)}</h3>
        <p class="petit">Selon ${(c.sites || []).map(x => `<a style="color:var(--accent)" href="${echap(x.url)}" target="_blank" rel="noopener noreferrer">${echap(x.site)}</a>`).join(", ")}${c.origine ? ` — texte d'origine : « ${echap(c.origine)} »` : ""}</p>
        ${c.gravite ? `<div class="g">⚠ ${echap(c.gravite)}</div>` : ""}
        ${c.travaux.length ? liste("Contrôles et réparation, dans l'ordre", c.travaux).replace("<ul>", "<ol>").replace("</ul>", "</ol>") : "<p>Contrôler le connecteur, les fils et l'alimentation de l'élément cité.</p>"}
        ${c.causes.length ? liste("Causes possibles", c.causes) : ""}
        <button class="btn" data-avis="juste" data-pour="${echap(d.code)}" data-libelle="${echap(c.libelle)}">C'est celle-ci</button></div>`).join("")}
      ${(d.choix || []).length ? `<p><button class="btn discret" data-avis="faux" data-pour="${echap(d.code)}">${d.choix.length > 2 ? "Aucune des trois" : "Aucune des deux"}</button></p>` : ""}
      ${d.sites && d.sites.length && !(d.choix || []).length ? `<p class="petit">Pages : ${d.sites.map(x => `<a style="color:var(--accent)" href="${echap(x.url)}" target="_blank" rel="noopener noreferrer">${echap(x.site)}</a>`).join(", ")}
        <button class="btn discret" data-avis="juste" data-pour="${echap(d.code)}">C'est bon</button> <button class="btn discret" data-avis="faux" data-pour="${echap(d.code)}">C'est faux</button></p>` : ""}
      ${d.verifiable ? `<p><button class="btn" data-verif="${echap(d.code)}">Vérifier sur Internet</button></p>` : ""}
      ${d.cherchable || d.deja_cherche ? `<p class="petit" data-net="${echap(d.code)}">${d.deja_cherche ? `Cherché sur Internet${d.cherche_le ? " le " + echap(d.cherche_le.replace(/^\d+-(\d+)-(\d+) ?/, "$2/$1 à ")) : ""} : aucune définition fiable pour cette marque.${(d.interroges || []).length ? "<br>Interrogés : " + d.interroges.map(x => echap(x[0] + " (" + x[1] + ")")).join(", ") : ""}` : ""}</p>${d.deja_cherche ? `<button class="btn discret" data-verif="${echap(d.code)}" data-forcer="1">Chercher à nouveau</button>` : ""}` : ""}
      ${d.piste ? `<p><b>Piste générique (${d.piste.fiabilite === "bonne" ? "bonne piste" : "piste large"}, pas la définition du code) :</b> ${echap(d.piste.texte)}</p>` : ""}
      ${d.gravite ? `<div class="g">⚠ ${echap(d.gravite)}</div>` : ""}
      ${d.explication ? `<p>${echap(d.explication)}</p>` : ""}${d.role ? `<p class="petit">${echap(d.role)}</p>` : ""}
      ${d.note_vehicule ? `<p><b>${echap(d.note_nom || "Sur ce moteur")} :</b> ${echap(d.note_vehicule)}</p>` : ""}
      ${d.symptomes && d.symptomes.length ? `<p><b>Ce qu'on remarque :</b> ${d.symptomes.map(echap).join(", ")}</p>` : ""}
      ${d.piste ? liste("Contrôles génériques à faire", d.piste.travaux) : ""}
      ${classe}${liste(d.piste || (d.choix || []).length ? "Pour connaître le sens exact" : "Contrôles et réparation, dans l'ordre", d.travaux).replace("<ul>", "<ol>").replace("</ul>", "</ol>")}
      ${autres.length ? (classe ? `<details><summary class="petit">Autres causes connues sur ce système</summary><ul>${autres.map(x => `<li>${echap(x)}</li>`).join("")}</ul></details>` : liste("Causes possibles", autres)) : ""}
      ${d.lies && d.lies.length ? `<p class="petit">Codes liés : ${d.lies.map(x => `<button class="btn discret" data-code="${x.code}" title="${echap(x.libelle)}">${x.code}</button>`).join(" ")}</p>` : ""}</div>`;
}
$("#dScanTout").onclick = e => scannerModules(e, true);
$("#dScan").onclick = e => scannerModules(e, false);
async function scannerModules(e, complet) {
  if (!D.etat?.connecte) { toast("Lis d'abord les défauts du moteur : ça ouvre la connexion", true); return; }
  if (complet && !confirm("Scanner toutes les adresses en K-line ?\nLe direct est suspendu pendant le scan (environ 1 minute).")) return;
  occupe(e.target, true); $("#dModules").innerHTML = '<p class="petit">Scan en cours… suis la progression à droite.</p>';
  try {
    const l = await api("/api/diag/modules/scanner?complet=" + complet, {json:{}});
    const nd = l.filter(m => m.defauts.length).length;
    $("#dModules").innerHTML = l.length ? (nd > 1 ? `<p><button class="btn" id="dEffTous" style="border-color:var(--danger);color:var(--danger)">Effacer et vérifier les ${nd} modules en défaut</button></p>` : "") + l.map(m => `<div class="carte-panneau"><div class="titre-carte"><h3>0x${m.adresse} — ${m.nom}</h3>
        <button class="btn discret" data-eff="${m.adresse}">Effacer ses défauts</button></div>
        <div class="petit">${Object.entries(m.ident).map(([k, v]) => k + " : " + v).join(" · ") || "identification non lue"}${m.rallonge && m.rallonge !== "aucune" ? " · rallonge " + m.rallonge : ""}</div>
        ${m.defauts.length ? m.defauts.map(ficheDefaut).join("") : '<p>✔ Aucun défaut.</p>'}</div>`).join("")
      : "<p>Aucun module n'a répondu en K-line. Pour l'ABS ou l'airbag de la GT, branche la rallonge indiquée.</p>";
    $$("#dModules [data-eff]").forEach(b => b.onclick = async () => {
      if (!confirm("Effacer les défauts du module 0x" + b.dataset.eff + " ?")) return;
      const r = await api("/api/diag/modules/effacer", {json:{adresse:b.dataset.eff, confirme:true}});
      toast(r.ok ? "Défauts effacés" : "Effacement non confirmé", !r.ok); $("#dScan").click();
    });
    if ($("#dEffTous")) $("#dEffTous").onclick = async e => {
      if (!confirm(`Effacer les défauts de ${nd} modules ?\nMoteur arrêté, contact mis. Les défauts encore présents reviendront.`)) return;
      occupe(e.target, true);
      try {
        const r = await api("/api/diag/modules/effacer_tout", {json: {confirme: true}}), k = r.reduce((a, m) => a + m.restants.length, 0);
        const non = r.filter(m => !m.ok).map(m => m.nom);
        toast(non.length ? "Non effacé : " + non.join(", ") : k ? `Effacé, mais ${k} code(s) reviennent : défaut présent` : "Tous les modules sont effacés", !!non.length);
      } finally { occupe(e.target, false); }
      $("#dScan").click();
    };
  } finally { occupe(e.target, false); }
};

// ---- tirage ----
async function chargerVehicules() {
  const v = await api("/api/diag/vehicules");
  $("#tVeh").innerHTML = Object.entries(v).map(([k, x]) => `<option value="${k}">${x.nom}</option>`).join("");
}
$("#tCalc").onclick = async e => {
  const nom = $("#dLogs").value; if (!nom) return toast("Choisis un log", true);
  occupe(e.target, true);
  try {
    const r = await api(`/api/diag/tirage?log=${encodeURIComponent(nom)}&vehicule=${$("#tVeh").value}&rapport=${$("#tRap").value}`);
    $("#tTuiles").innerHTML = [["Puissance moteur (estim.)", fmt(r.pic.ch_moteur) + " ch", "à " + fmt(r.pic.regime) + " tr/min"],
      ["Puissance roue", fmt(r.pic.ch_roue) + " ch", ""], ["Couple moteur maxi", fmt(r.couple_max) + " Nm", ""],
      ["Tirage", fmt(r.duree_s, 1) + " s", r.rapport_kmh_1000 + " km/h à 1000 tr/min"]]
      .map(([l, v, s]) => `<div class="tuile"><div class="l">${l}</div><div class="v">${v}</div><div class="s">${s}</div></div>`).join("");
    $("#tGraphe").hidden = false;
    const tr = [{x:r.points.map(p => p.regime), y:r.points.map(p => p.ch_moteur), name:"Mesuré sur route (ch moteur)", mode:"lines+markers", line:{color:COUL.accent, width:3}},
                {x:r.points.map(p => p.regime), y:r.points.map(p => p.couple_nm), name:"Couple mesuré (Nm)", yaxis:"y2", line:{color:COUL.info, width:2}}];
    if (r.banc) tr.push({x:r.banc.map(p => p.regime), y:r.banc.map(p => p.ch), name:"Banc virtuel (ch)", line:{color:COUL.avant, dash:"dot", width:2}});
    Plotly.react("tGraphe", tr, {...LAYOUT, title:{...LAYOUT.title, text:"Tirage : mesure route" + (r.banc ? " vs banc virtuel" : "")},
      xaxis:{...LAYOUT.xaxis, title:"tr/min"}, yaxis:{...LAYOUT.yaxis, title:"ch"}, yaxis2:{title:"Nm", overlaying:"y", side:"right", gridcolor:"rgba(0,0,0,0)", tickformat:".0f"}}, CFG);
    toast(r.avertissement);
  } finally { occupe(e.target, false); }
};

// ---- identification des cartes par log ----
$("#iLancer").onclick = async e => {
  const nom = $("#dLogs").value; if (!nom) return toast("Choisis un log", true);
  if (!etat.ouvert) return toast("Ouvre d'abord le fichier du calculateur", true);
  occupe(e.target, true); $("#iRes").innerHTML = '<p class="petit">Comparaison en cours…</p>';
  try {
    const r = await api("/api/identlog?log=" + encodeURIComponent(nom)); etat.ident_log = {nom, r};
    $("#iRes").innerHTML = `<p class="petit">${r.points} points · entrées utilisées : ${r.entrees.join(", ")}</p>` + r.cibles.map((c, ci) =>
      `<div class="carte-panneau"><h3>${c.consigne}</h3>` + (c.candidats.length ? `<table class="simple"><tr><th>Carte</th><th>Taille</th><th>Axe X</th><th>Axe Y</th><th>R²</th><th>Certitude</th><th></th></tr>` +
        c.candidats.map((k, ki) => `<tr><td>${k.carte}</td><td>${k.taille}</td><td>${k.entree_x} ×${k.echelle_x}</td><td>${k.entree_y ? k.entree_y + " ×" + k.echelle_y : "—"}</td>
          <td>${k.r2}</td><td><span class="puce ${k.certitude === "sûre" ? "ok" : k.certitude === "probable" ? "attention" : "vide"}">${k.certitude}</span></td>
          <td><button class="btn discret" data-voir="${ci},${ki}">Voir</button> <button class="btn" data-val="${ci},${ki}">Valider</button></td></tr>`).join("") + "</table>"
        : '<p class="petit">Aucune carte ne reproduit cette consigne (elle est peut-être corrigée par d\'autres cartes, ou la carte n\'est pas détectée).</p>') + "</div>").join("");
    $$("#iRes [data-voir]").forEach(b => b.onclick = async () => {
      const [ci, ki] = b.dataset.voir.split(",").map(Number); const k = etat.ident_log.r.cibles[ci].candidats[ki];
      const P = await api(`/api/carte/${k.offset}/points?log=${encodeURIComponent(etat.ident_log.nom)}&cx=${encodeURIComponent(k.entree_x)}&cy=${encodeURIComponent(k.entree_y)}`);
      $("#chkPhys").checked = false;
      etat.surcouche = {x:P.x.map(v => v * k.echelle_x), y:P.y.map(v => v * (k.echelle_y || 1)), nom:etat.ident_log.nom, carte:k.offset};
      vue("cartes"); afficherCarte(k.offset);
    });
    $$("#iRes [data-val]").forEach(b => b.onclick = async () => {
      const [ci, ki] = b.dataset.val.split(",").map(Number); const c = etat.ident_log.r.cibles[ci], k = c.candidats[ki];
      const nomc = prompt("Nom à donner à la carte :", c.consigne.replace(/\s*\(.*\)$/, "")); if (!nomc) return;
      await api("/api/identlog/valider", {json:{offset:k.offset, role:k.role, nom:nomc}}); toast(k.carte + " validée");
    });
  } catch (_) { $("#iRes").innerHTML = ""; } finally { occupe(e.target, false); }
};

// ---- transfert de définition ----
async function chargerDefsSrc() {
  try {
    const l = await api("/api/definitions");
    $("#defSrc").innerHTML = l.length ? l.map(d => `<option value="${d.chemin.replace(/"/g, "&quot;")}">${d.meme_famille ? "★ " : ""}${d.nom} — ${d.format}, ${d.cartes} cartes (${d.ecu})</option>`).join("")
      : '<option value="">aucune définition apprise (ajoute un dossier avec des A2L / DAMOS dans la Bibliothèque)</option>';
  } catch (_) {}
}
$("#defTransf").onclick = async e => {
  const c = $("#defSrc").value; if (!c) return;
  occupe(e.target, true);
  try { const r = await api("/api/definition/transferer", {json:{chemin:c}}); toast(`${r.places} cartes transférées (${r.taux} %)`); if (etat.ouvert) ouvrirInfos(); }
  finally { occupe(e.target, false); }
};
async function ouvrirInfos() { await rafraichir(); }

// ---- comparaison WinOLS ----
function afficherWinols(r, cible = "#wRes", filtre = "#wFiltre") {
  if (cible === "#wRes") etat.winols = r; else etat.ecm = r;
  const src = r.source || "WinOLS";
  const f = $(filtre).value, rs = Object.fromEntries(Object.entries(r.resume).map(([k, v]) => [k.replace("WinOLS", src.split(" ")[0]), v]));
  const lignes = r.lignes.filter(l => !f || l.etat === f);
  const coul = {commune:"ok", "désaccord":"attention", "WinOLS seul":"danger", "MapGab seul":"vide"};
  $(cible).innerHTML = `<div class="grille4">${Object.entries(rs).map(([k, v]) => `<div class="tuile"><div class="l">${k}</div><div class="v">${v}</div></div>`).join("")}</div>
    <table class="simple"><tr><th>Adresse</th><th>${src}</th><th>MapGab</th><th>Taille</th><th>État</th><th>Avis</th></tr>` +
    lignes.slice(0, 400).map(l => `<tr data-a="${l.carte ?? ""}" style="cursor:pointer"><td>${l.adresse.toString(16).toUpperCase()}</td><td>${l.winols || "—"}</td>
      <td>${l.mapgab || "—"}${l.role ? `<div class="petit">${l.role}</div>` : ""}</td><td>${l.taille || ""}</td>
      <td><span class="puce ${coul[l.etat]}">${l.etat.replace("WinOLS", src.split(" ")[0])}</span></td><td class="petit">${l.avis}</td></tr>`).join("") + "</table>";
  $$(cible + " tr[data-a]").forEach(tr => tr.onclick = () => {
    if (tr.dataset.a === "") return toast(`Carte vue seulement par ${src} : examine-la dans ${src} à cette adresse`);
    vue("cartes"); afficherCarte(+tr.dataset.a);
  });
}
async function chargerCartesSilencieux() { etat.cartes = await api("/api/cartes"); }
$("#wFiltre").onchange = () => etat.winols && afficherWinols(etat.winols);
$("#wLire").onclick = async e => { occupe(e.target, true); try { afficherWinols(await api("/api/winols/lire", {json:{}})); } finally { occupe(e.target, false); } };
$("#wPiloter").onclick = async () => { await api("/api/winols/piloter", {json:{}}); };
const wSauver = () => api("/api/winols/reglages", {json:{auto:$("#wAuto").checked, exe:$("#wExe").value.trim()}});
$("#wAuto").onchange = wSauver; $("#wExe").onchange = wSauver;
if (!window.MAPGAB_MOBILE) api("/api/winols/reglages").then(r => { $("#wAuto").checked = r.auto; $("#wExe").value = r.exe || ""; }).catch(() => {});
$("#wComp").onclick = async () => afficherWinols(await api("/api/winols/comparer"));
$("#eFiltre").onchange = () => etat.ecm && afficherWinols(etat.ecm, "#eRes", "#eFiltre");
$("#eComp").onclick = async () => afficherWinols(await api("/api/ecm/comparer"), "#eRes", "#eFiltre");
$("#eLancer").onclick = async () => { await api("/api/ecm/piloter", {json:{}}); toast("ECM Titanium : analyse lancée (voir « Ce qui se passe »)"); };
const eSauver = () => api("/api/ecm/reglages", {json:{auto:$("#eAuto").checked, vmx:$("#eVmx").value.trim()}});
$("#eAuto").onchange = eSauver; $("#eVmx").onchange = eSauver;
if (!window.MAPGAB_MOBILE) api("/api/ecm/reglages").then(r => { $("#eAuto").checked = r.auto; $("#eVmx").value = r.vmx || ""; }).catch(() => {});

// ---------- chemins de VMware / VirtualBox (onglet Bibliothèque) ----------
const CHEMINS = [["vmrun", "#chVmrun"], ["vmplayer", "#chVmplayer"], ["vboxmanage", "#chVbox"]];
function afficherChemins(r) {
  let manque = 0;
  for (const [cle, sel] of CHEMINS) {
    const c = r[cle] || {};
    if (document.activeElement !== $(sel)) $(sel).value = c.regle || "";
    $(sel + "Etat").textContent = c.probleme ? "⚠ " + c.probleme : (c.trouve ? "✓ " + c.trouve : "introuvable");
    if (!c.trouve && cle !== "vboxmanage") manque++;
  }
  $("#chLecteur").value = r.lecteur_vm || "Z:";
  const p = $("#cheminsEtat");
  p.textContent = manque ? "VMware introuvable" : "OK"; p.className = "puce " + (manque ? "attention" : "ok");
}
const chSauver = async () => afficherChemins(await api("/api/chemins", {json:{
  vmrun:$("#chVmrun").value.trim(), vmplayer:$("#chVmplayer").value.trim(),
  vboxmanage:$("#chVbox").value.trim(), lecteur_vm:$("#chLecteur").value.trim()}}));
for (const s of ["#chVmrun", "#chVmplayer", "#chVbox", "#chLecteur"]) $(s).onchange = chSauver;
if (!window.MAPGAB_MOBILE) api("/api/chemins").then(afficherChemins).catch(() => {});
$("#wColler").onclick = async () => {
  const ta = $("#wTexte");
  if (ta.hidden) { ta.hidden = false; toast("Colle la liste puis reclique sur « Coller une liste »"); return; }
  afficherWinols(await api("/api/winols/coller", {json:{texte:ta.value}})); ta.hidden = true;
};


// ---------- log de reconnaissance ----------
async function afficherPlanLog() {
  let r; try { r = await api("/api/log_reco"); } catch (e) { return; }
  const pl = r.plan, box = $("#planLog");
  box.hidden = !pl;
  if (!pl) return;
  const enreg = D.etat && D.etat.enregistrement;
  const roles = pl.roles.map(x => {
    const ok = !pl.connecte || pl.confirmables.includes(x);
    return `<li>${pl.libelles[x]}${pl.connecte ? (ok ? " ✅" : " <span class='st'>paramètre absent sur cette connexion</span>") : ""}</li>`;
  }).join("");
  const sig = pl.signaux.map(s => `${s.nom}${s.indispensable ? "" : " (utile)"}`).join(" · ");
  $("#plCorps").innerHTML = `<p>MapGab n'a pas pu confirmer ces cartes sur ce fichier :</p><ul>${roles}</ul>
    <p><b>Paramètres à enregistrer :</b> ${sig}</p>
    ${pl.connecte ? `<p><b>${pl.canaux.length} paramètres déjà cochés</b> dans la liste des paramètres.${pl.manquants.length ? " Absents sur cette connexion : " + pl.manquants.join(", ") + " (essaie le mode constructeur s'il existe pour ce calculateur)." : ""}</p>`
                  : "<p><b>Connecte l'interface</b> ci-dessous : les bons paramètres seront cochés automatiquement.</p>"}
    <p><b>Conduite :</b> ${pl.conseil}</p>`;
  $("#plLancer").hidden = !pl.connecte || enreg; $("#plLancer").disabled = !pl.canaux.length;
  $("#plStop").hidden = !enreg;
}
$("#plLancer").onclick = async e => {
  occupe(e.target, true);
  try { const r = await api("/api/log_reco/lancer", {json:{}}); toast("Log de reconnaissance : " + r.fichier);
        afficherEtatDiag(await api("/api/diag/etat")); ongletDiag("tdb"); afficherPlanLog(); }
  finally { occupe(e.target, false); }
};
$("#plStop").onclick = async () => { await api("/api/diag/log/arreter", {json:{}}); toast("Log arrêté : analyse en cours (voir « Ce qui se passe »)");
  afficherEtatDiag(await api("/api/diag/etat")); setTimeout(afficherPlanLog, 4000); };


// ---------- travaux en cours : barre de chargement ----------
const esc = t => String(t ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
let derniersTravaux = [];
const fermes = new Set();           // encarts fermés par la croix : plus jamais réaffichés
async function majTravaux() {
  try { derniersTravaux = await api("/api/progression"); } catch (e) { /* serveur occupé */ }
  const t = derniersTravaux.slice();
  if (!t.length && enAttente > 0) t.push({nom:"Traitement en cours…", etape:"", pourcent:null, type:"analyse", duree:0});
  // mise à jour sur place (aucune fenêtre recréée : seul le texte change et la barre avance, sans clignoter)
  const zone = $("#travaux"), vus = new Set();
  const visibles = t.filter(x => !fermes.has(String(x.id)));
  $("#travauxBloc").hidden = !visibles.length;
  visibles.forEach((x, i) => {
    const cle = String(x.id); vus.add(cle);
    let el = [...zone.children].find(e => e.dataset.cle === cle);
    if (!el) {
      el = document.createElement("div"); el.dataset.cle = cle;
      el.innerHTML = `<button class="t-croix" title="Arrêter ce travail">×</button><div class="tt"><b></b><span></span></div><div class="et e1"></div><div class="et e2"></div><div class="bp"><i></i></div>`;
      el.querySelector(".t-croix").onclick = async ev => {
        ev.stopPropagation();
        if (!x.fini && !confirm(`Arrêter « ${x.nom} » ?`)) return;
        fermes.add(cle); el.remove();
        $("#travauxBloc").hidden = !$("#travaux").children.length;
        try { await api("/api/progression/annuler", {json:{id: +cle}}); } catch (e) { /* déjà fini */ }
      };
      zone.appendChild(el);
    }
    const cls = `travail ${x.type || ""}${x.fini ? " fini" : ""}`;
    if (el.className !== cls) el.className = cls;
    const pct = x.pourcent != null ? (x.total >= 1000 ? (100 * x.fait / x.total).toFixed(1) : x.pourcent) + " %" : (x.duree ? x.duree + " s" : "");
    const maj = (sel, v) => { const n = el.querySelector(sel); if (n.textContent !== v) n.textContent = v; };
    maj(".tt b", x.nom); maj(".tt span", pct);
    maj(".e1", x.fini ? "Terminé" : x.annule ? "Arrêt en cours…" : (x.etape || "en cours…"));
    maj(".e2", x.restant ? `≈ ${x.restant >= 120 ? Math.round(x.restant / 60) + " min" : x.restant + " s"} restantes` : "");
    const bp = el.querySelector(".bp"), ind = x.pourcent == null && !x.fini;
    if (bp.classList.contains("indet") !== ind) bp.classList.toggle("indet", ind);
    const w = ind ? "" : (x.fini ? 100 : 100 * (x.fait || 0) / (x.total || 1)).toFixed(1) + "%";
    if (bp.firstChild.style.width !== w) bp.firstChild.style.width = w;
    if (zone.children[i] !== el) zone.insertBefore(el, zone.children[i] || null);
  });
  [...zone.children].forEach(e => { if (!vus.has(e.dataset.cle)) e.remove(); });
  const bib = t.find(x => x.nom.startsWith("Bibliothèque"));
  $("#bProg").hidden = !bib;
  if (bib) {
    const p = bib.total ? 100 * bib.fait / bib.total : 0;
    $("#bProgPct").textContent = bib.fini ? "100 %" : p.toFixed(1) + " %";
    $("#bProgBarre").style.width = (bib.fini ? 100 : p) + "%";
    $("#bProgEtape").textContent = bib.fini ? "Terminé" : bib.etape;
    $("#bProgReste").textContent = bib.restant ? "≈ " + (bib.restant >= 120 ? Math.round(bib.restant / 60) + " min" : bib.restant + " s") + " restantes" : "";
  }
  const h = $("#barreHaut"), actifs = t.filter(x => !x.fini);
  h.classList.toggle("vu", actifs.length > 0);
  const det = actifs.filter(x => x.pourcent != null);
  h.classList.toggle("indet", actifs.length > 0 && !det.length);
  h.querySelector("i").style.width = det.length ? Math.min(...det.map(x => x.pourcent)) + "%" : "";
}
setInterval(majTravaux, 600);


// ---------- protocole constructeur (OBDb) ----------
async function chargerModeles() {
  D.modelesCharges = true;
  const r = await api("/api/diag/constructeur/modeles");
  $("#dCstModele").innerHTML = `<option value="">générique uniquement</option>` +
    r.modeles.map(m => `<option ${m === r.actuel ? "selected" : ""}>${m}</option>`).join("");
}
$("#dCstModele").onchange = async e => {
  occupe(e.target, true);
  try { afficherEtatDiag(await api("/api/diag/constructeur", {json:{depot:e.target.value}})); afficherPlanLog(); }
  finally { occupe(e.target, false); }
};


// ---------- mot de passe VNC de la VM WinOLS : demandé quand il le faut ----------
let mdpOuvert = false;
if (!window.MAPGAB_MOBILE) setInterval(async () => {
  let d; try { d = await api("/api/vmwinols/demande"); } catch (e) { return; }
  const f = $("#mdpVnc");
  if (d.attente && !mdpOuvert) {
    mdpOuvert = true; f.hidden = false; $("#mdpVncChamp").value = ""; setTimeout(() => $("#mdpVncChamp").focus(), 50);
  } else if (!d.attente && mdpOuvert) { mdpOuvert = false; f.hidden = true; }
}, 2000);
async function envoyerMdpVnc() {
  const v = $("#mdpVncChamp").value; if (!v) return;
  await api("/api/vmwinols/mdp", {json:{mdp: v}});
  $("#mdpVnc").hidden = true; toast("Mot de passe envoyé : MapGab reprend la main sur la VM WinOLS");
}
$("#mdpVncOk").onclick = envoyerMdpVnc;
$("#mdpVncChamp").onkeydown = e => { if (e.key === "Enter") envoyerMdpVnc(); };

// infobulles des onglets (utiles quand la fenêtre est étroite et que seules les icônes restent)
document.querySelectorAll("nav button").forEach(b => { if (!b.title) b.title = b.textContent.replace((b.querySelector("i") || {}).textContent || "", "").trim(); });


// ---------- identification guidée par logs ----------
const mmss = s => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
async function chargerIdent() {
  if (!etat.ouvert) { $("#identEtat").innerHTML = '<p class="petit">Ouvre d\'abord une carto.</p>'; $("#identEtapes").innerHTML = ""; return; }
  let p; try { p = await api("/api/ident/plan"); } catch (e) { return; }
  $("#badgeIdent").hidden = !p.manque.length; $("#badgeIdent").textContent = p.manque.length;
  $("#identEtat").innerHTML = `<div class="carte-panneau"><b>${p.definition ? "Définition chargée : " + p.definition : "Aucune définition chargée"}</b>
    — ${p.nb_reconnues} cartes reconnues par la bibliothèque.<br>
    ${p.manque.length ? `<span class="st">Cartes de stage encore non identifiées : <b>${p.manque.join(", ")}</b>.</span>`
      : `<span class="ok">✅ Toutes les cartes de stage sont identifiées.</span>`}
    <div class="petit">${p.connecte ? "Interface connectée" + (p.lent ? " (K-line : 4 à 5 paramètres par log, c'est normal)" : "") + "."
      : "Interface non connectée : le bouton « Démarrer » s'y connecte tout seul (interface branchée, contact mis)."}
    Fais les étapes dans l'ordre ; chacune ne dure que quelques minutes.</div>${p.note ? `<div class="st">${p.note}</div>` : ""}</div>`;
  const enCours = p.suivi && p.suivi.actif ? p.suivi.numero : null;
  const carteEtape = e => {
    const f = e.fait, cls = !e.a_faire || (f && f.confirmes && f.confirmes.length) ? "faite" : "a-faire";
    let t = 0;
    const phases = e.phases.map(ph => { const deb = t; t += ph.duree;
      return `<li data-deb="${deb}" data-fin="${t}"><span class="d">${mmss(deb)}</span><span>${ph.texte} <span class="petit">(${ph.duree} s)</span></span></li>`; }).join("");
    const params = e.canaux_det.length ? e.canaux_det.map(c => `<label class="ps-param"><input type="checkbox" data-canal="${c.id}" checked> ${c.signal}</label>`).join("")
      : e.signaux.map(x => `<label class="ps-param"><input type="checkbox" checked disabled> ${x}</label>`).join("");
    const inutile = e.groupe === "route" && !e.a_faire;
    const statut = enCours === e.numero ? `<span class="puce attention">● enregistrement</span>`
      : inutile ? `<span class="puce ok">inutile : déjà identifié</span>`
      : f ? `<span class="puce ok">✔ fait le ${f.date}</span>` : e.a_faire ? `<span class="puce attention">à faire</span>` : `<span class="puce ok">déjà connu</span>`;
    return `<details class="carte-panneau id-etape ${cls}" ${e.a_faire && !f ? "open" : ""} data-num="${e.numero}">
      <summary class="titre-carte"><b>${e.code} — ${e.titre}</b> ${statut}</summary>
      <p><b>Identifie :</b> ${e.roles_lib.join(", ")}${e.connus.length ? ` <span class="petit">(déjà connu : ${e.connus.join(", ")})</span>` : ""}</p>
      <p class="petit">${e.pourquoi}</p>
      <p><b>1. Préparation :</b> ${e.preparation}</p>
      <p><b>2. Paramètres enregistrés</b> (présélectionnés) :</p><div class="ps-params">${params}</div>
      ${e.manquants.length ? `<p class="st">Absent sur cette connexion : ${e.manquants.join(", ")}</p>` : ""}
      <p><b>3. Déroulé</b> — environ ${mmss(e.duree_prevue)}, arrêt automatique dès que tout est mesuré (au plus ${mmss(e.duree_max)}) :</p>
      <ol class="id-phases" data-phases="${e.numero}">${phases}</ol>
      <p><b>4. Analyse :</b> automatique à l'arrêt du log ; les cartes reconnues avec certitude passent au niveau « confirmée ».</p>
      ${e.impossible ? `<p class="st">⛔ ${e.impossible}</p>` : ""}
      ${f && f.confirmes && f.confirmes.length ? `<p class="ok">Confirmé : ${f.confirmes.join(", ")}</p>` : ""}
      ${f && f.a_valider && f.a_valider.length ? `<p class="st">À valider à la main : ${f.a_valider.join(" ; ")}</p>` : ""}
      ${enCours === e.numero ? `<button class="btn" data-istop="1">■ Arrêter maintenant et analyser</button>`
        : inutile ? "" : `<button class="btn ${e.a_faire ? "principal" : ""}" data-ilance="${e.numero}" ${e.impossible || enCours ? "disabled" : ""}>▶ Démarrer ${e.code}</button>`}
    </details>`;
  };
  const arret = p.etapes.filter(e => e.groupe === "arret"), route = p.etapes.filter(e => e.groupe === "route");
  $("#identEtapes").innerHTML =
    `<h2 style="margin:18px 0 6px">1. À l'arrêt — sans rouler</h2>
     <p class="petit">À faire en premier, devant le garage. Si ces logs suffisent à identifier une carte avec certitude,
     le log en roulant correspondant disparaît.</p>` + arret.map(carteEtape).join("") +
    `<h2 style="margin:22px 0 6px">2. En roulant — seulement ce qui reste</h2>
     <p class="petit">${p.route_restant ? `Il reste <b>${p.route_restant} log(s)</b> en roulant (≈ ${mmss(p.route_duree)} de conduite au total) :
       les cartes qui n'agissent qu'en charge (limiteurs, turbo) ne se voient pas à l'arrêt. Un banc à rouleaux convient aussi.`
       : "Aucun log en roulant nécessaire : tout est identifié."}
       ${p.arret_faits ? "" : " <b>Fais d'abord les logs à l'arrêt</b> : ils peuvent en supprimer."}</p>` + route.map(carteEtape).join("");
  $$("#identEtapes [data-ilance]").forEach(b => b.onclick = async () => {
    const carte = b.closest(".id-etape");
    const canaux = [...carte.querySelectorAll("[data-canal]")].filter(x => x.checked).map(x => x.dataset.canal);
    occupe(b, true);
    try { await api("/api/ident/lancer", {json:{numero:+b.dataset.ilance, canaux: canaux.length ? canaux : null}});
      toast("Enregistrement lancé : suis les phases, l'arrêt est automatique"); chargerIdent(); suivreIdent(); }
    catch (e) {} finally { occupe(b, false); }
  });
  $$("#identEtapes [data-istop]").forEach(b => b.onclick = async () => { await api("/api/ident/arreter", {json:{}}); setTimeout(chargerIdent, 3000); });
  if (enCours) suivreIdent();
}
let _identTimer = null;
async function suivreIdent() {
  clearTimeout(_identTimer);
  let s; try { s = await api("/api/ident/suivi"); } catch (e) { return; }
  const box = $("#identSuivi");
  if (!s.actif) {
    box.innerHTML = s.fin ? `<div class="carte-panneau"><b>${s.fin === "complet" ? "✅ Log complet, arrêt automatique" : "⏱ Temps maximum atteint"}</b>
      — analyse en cours, le résultat s'affiche dans l'étape ci-dessous et dans « Ce qui se passe ».</div>` : "";
    if (s.fin) setTimeout(chargerIdent, 5000);
    return;
  }
  const crit = (s.criteres || []).map(c => `<div class="${c.ok ? "ok" : "non"}">${c.ok ? "✔" : "…"} ${c.nom} <span class="petit">${c.valeur}</span></div>`).join("");
  box.innerHTML = `<div class="carte-panneau id-live"><div class="ligne-form" style="justify-content:space-between">
      <span><b>${s.code || s.numero} — ${s.titre || ""}</b> — phase ${s.phase + 1}</span><span class="id-grand">${mmss(s.duree || 0)}</span></div>
      <p style="font-size:17px"><b>${s.consigne || ""}</b>${s.reste_phase ? ` <span class="petit">(encore ${s.reste_phase} s)</span>` : ""}</p>
      <div class="id-crit">${crit}</div><p class="petit">Le log s'arrête tout seul quand tous les critères sont ✔.</p></div>`;
  $$(`[data-phases="${s.numero}"] li`).forEach(li => {
    const d = +li.dataset.deb, f = +li.dataset.fin, t = s.duree || 0;
    li.classList.toggle("cours", t >= d && t < f); li.classList.toggle("passe", t >= f);
  });
  _identTimer = setTimeout(suivreIdent, 1000);
}


// ---------- voix des annonces ----------
async function chargerVoix() {
  let r; try { r = await api("/api/voix"); } catch (e) { return; }
  $("#voixChoix").innerHTML = r.voix.map(v => `<option value="${v.cle}" ${v.cle === r.choix ? "selected" : ""}>${v.libelle}${v.installee ? "" : " (à télécharger)"}</option>`).join("");
  $("#voixVitesse").value = r.vitesse; $("#voixVitTxt").textContent = "×" + Number(r.vitesse).toFixed(2);
  $("#voixEtat").textContent = r.installation ? "Téléchargement de la voix en cours…" : r.erreur ? "Téléchargement impossible : voix Windows utilisée" : "";
  if (r.installation) setTimeout(chargerVoix, 4000);
}
async function enregistrerVoix() {
  await api("/api/voix", {json:{voix:$("#voixChoix").value, vitesse:+$("#voixVitesse").value}});
  toast("Voix choisie : elle se présente dès qu'elle est prête"); chargerVoix();
}
$("#voixChoix").onchange = enregistrerVoix;
$("#voixVitesse").oninput = () => $("#voixVitTxt").textContent = "×" + Number($("#voixVitesse").value).toFixed(2);
$("#voixVitesse").onchange = enregistrerVoix;
$("#voixTest").onclick = () => api("/api/voix/test", {json:{}});


// ---------- options : choisir la voix (fenêtre) ----------
async function ouvrirVoix(rafraichir) {
  if (rafraichir === true && $("#modVoix").hidden) return;     // fenêtre fermée entre-temps : on ne la rouvre pas
  let r; try { r = await api("/api/voix"); } catch (e) { return; }
  if (rafraichir === true && $("#modVoix").hidden) return;
  $("#modVoix").hidden = false;
  $("#mvVitesse").value = r.vitesse; $("#mvVitTxt").textContent = "×" + Number(r.vitesse).toFixed(2);
  $("#mvSalut").checked = r.salutation !== false;
  $("#mvSalut").onchange = () => api("/api/voix", {json:{voix:r.choix, salutation:$("#mvSalut").checked}});
  $("#mvListe").innerHTML = r.voix.map(v => `<div class="ligne-form" style="justify-content:space-between;border-bottom:1px solid var(--bord);padding:6px 0">
      <span><b>${v.libelle}</b> ${v.cle === r.choix ? '<span class="puce ok">utilisée</span>' : ""}
      ${v.installee ? "" : '<span class="petit">(téléchargée à la 1re écoute)</span>'}</span>
      <span><button class="btn" data-mvtest="${v.cle}">▶ Écouter</button>
      <button class="btn ${v.cle === r.choix ? "" : "principal"}" data-mvchoix="${v.cle}" ${v.cle === r.choix ? "disabled" : ""}>Garder cette voix</button></span></div>`).join("");
  $("#mvEtat").textContent = r.installation ? "Téléchargement d'une voix en cours…" : (r.erreur ? "Dernier téléchargement impossible : " + r.erreur : "");
  $$("#mvListe [data-mvtest]").forEach(b => b.onclick = async () => {
    const x = await api("/api/voix/test", {json:{voix:b.dataset.mvtest, vitesse:+$("#mvVitesse").value}});
    toast(x.a_telecharger ? "Téléchargement de la voix, écoute dans un instant…" : "Écoute en cours");
    if (x.a_telecharger) setTimeout(() => ouvrirVoix(true), 6000);
  });
  $$("#mvListe [data-mvchoix]").forEach(b => b.onclick = async () => {
    await api("/api/voix", {json:{voix:b.dataset.mvchoix, vitesse:+$("#mvVitesse").value}});
    toast("Voix gardée : MapGab l'utilisera pour toutes les annonces"); ouvrirVoix(true); if (typeof chargerVoix === "function") chargerVoix();
  });
  if (r.installation) setTimeout(() => ouvrirVoix(true), 5000);
}
$("#btnOptVoix").onclick = () => ouvrirVoix();
$("#mvFermer").onclick = () => $("#modVoix").hidden = true;
$("#modVoix").onclick = e => { if (e.target.id === "modVoix") $("#modVoix").hidden = true; };
$("#mvVitesse").oninput = () => $("#mvVitTxt").textContent = "×" + Number($("#mvVitesse").value).toFixed(2);
$("#mvVitesse").onchange = async () => { const r = await api("/api/voix"); await api("/api/voix", {json:{voix:r.choix, vitesse:+$("#mvVitesse").value}}); };

// bonjour à l'ouverture (une seule fois par lancement de MapGab)
window.addEventListener("load", () => setTimeout(() => api_("/api/salut", {json:{}}).catch(() => {}), 1500));


// ---- Véhicule : MapGab le demande quand il ne l'a pas trouvé ; corrigeable à tout moment
async function demanderVehicule(corriger, requis) {
  let v = {};
  try { v = (await api("/api/vehicule")).vehicule || {}; } catch (e) {}
  etat.vehRequis = !!requis;
  $("#mhTexte").textContent = requis
    ? "Avant d'envoyer la carto à WinOLS et ECM Titanium : indique la marque, le modèle et la motorisation (ex. Volkswagen · Golf 6 · 1.6 TDI). Ils servent à leurs recherches par marque et modèle, et à bien ranger la carto pour tout le monde."
    : corriger
    ? "Corrige ou complète : ta saisie passe avant tous les indices et reste gardée pour ce logiciel."
    : "MapGab n'a trouvé ni la marque ni le modèle (fichier, VIN, bibliothèque, Internet). Indique-les : ils seront gardés pour ce logiciel" + (window.MAPGAB_MOBILE ? " et partagés avec ton PC." : " et ECM Titanium relancera sa recherche avec.");
  $("#mhMarque").value = v.marque || ""; $("#mhModele").value = v.modele || "";
  $("#mhMoteur").value = v.moteur || ""; $("#mhPuiss").value = v.puissance || "";
  $("#modVeh").hidden = false;
}
$("#mhFermer").onclick = () => { if (etat.vehRequis) etat.vehReporte = etat.ouvert; $("#modVeh").hidden = true; };
$("#mhValider").onclick = async () => {
  if (etat.vehRequis && !($("#mhMarque").value.trim() && $("#mhModele").value.trim() && $("#mhMoteur").value.trim())) {
    toast("Indique la marque, le modèle et la motorisation"); return;
  }
  try {
    const r = await api("/api/vehicule", {json: {marque: $("#mhMarque").value, modele: $("#mhModele").value,
                                                 moteur: $("#mhMoteur").value, puissance: String($("#mhPuiss").value || "")}});
    $("#modVeh").hidden = true;
    const el = $("#vehId"); if (el) el.textContent = r.texte;
    etat.vehRequis = false;
    toast(r.reprise ? "Véhicule enregistré — WinOLS et ECM Titanium démarrent" :
          r.ecm_relance ? "Véhicule enregistré — ECM Titanium relancé avec ces infos" : "Véhicule enregistré");
  } catch (e) { toast("Indique au moins la marque"); }
};


// WinOLS / ECM attendent marque, modèle et motorisation : la fenêtre s'ouvre toute seule
setInterval(async () => {
  if (!etat.ouvert || !$("#modVeh").hidden || etat.vehReporte === etat.ouvert) return;
  try {
    const v = await api("/api/vehicule");
    if (v.requis) demanderVehicule(false, true);
  } catch (e) {}
}, 3000);


// ---- Miniature en direct de la VM pilotée en arrière-plan (ECM / WinOLS)
const apercu = {t: 0, masque: false};
if (!window.MAPGAB_MOBILE) setInterval(async () => {
  let e;
  try { e = await api("/api/apercu/etat"); } catch (x) { return; }
  const box = $("#apercu");
  if (!e.actif) { box.hidden = true; apercu.masque = false; return; }     // analyse finie : réapparaîtra à la suivante
  if (apercu.masque) return;
  box.hidden = false;
  $("#apSrc").textContent = e.source + " — en direct";
  if (e.t !== apercu.t) { apercu.t = e.t; $("#apImg").src = "/api/apercu.jpg?t=" + e.t; }
}, 1500);
const apGrand = () => $("#apercu").classList.toggle("grand");
$("#apTaille").onclick = apGrand;
$("#apImg").onclick = apGrand;
$("#apMasquer").onclick = () => { apercu.masque = true; $("#apercu").hidden = true; };


// ---- Dictée locale (Whisper) : 🎤 = parler, re-cliquer = fin ; la question est transcrite puis envoyée
const dic = {on: false};
$("#btnMicro").onclick = async () => {
  const b = $("#btnMicro");
  if (!dic.on) {
    let r; try { r = await api("/api/dictee/debut", {json: {}}); } catch (e) { return; }
    if (r.etat === "installation") return toast("Installation de la dictée (une seule fois, quelques minutes) : regarde « Ce qui se passe »");
    dic.on = true; b.textContent = "⏹"; b.classList.add("enregistre"); toast("Je t'écoute… reclique sur ⏹ quand tu as fini");
    return;
  }
  dic.on = false; b.textContent = "⏳"; b.classList.remove("enregistre");
  try {
    const r = await api("/api/dictee/fin", {json: {}});
    if (r.texte) {                       // dans la barre : tu corriges, puis tu envoies toi-même
      const inp = $("#inpChat");
      inp.value = (inp.value.trim() ? inp.value.trimEnd() + " " : "") + r.texte;
      inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length);
      toast("Corrige si besoin, puis Envoyer (ou Entrée)");
    } else toast("Je n'ai rien entendu");
  } catch (e) {}
  b.textContent = "🎤";
};


// ---- Choix du modèle de l'IA du téléphone : 8b (rapide) ou 14b (plus fin)
async function chargerModelesIA() {
  let m; try { m = await api("/api/ia/modele"); } catch (e) { return; }
  const sel = $("#selModeleIA");
  const noms = m.installes.length ? m.installes : [];
  sel.innerHTML = '<option value="auto">automatique (4b ou 8b selon la question)</option>' + noms.map(n => `<option value="${n}">${n}${/14b/.test(n) ? " (trop lourd : fait planter le téléphone)" : /8b/.test(n) ? " (rapide)" : ""}</option>`).join("");
  sel.value = noms.includes(m.choix) ? m.choix : "auto";
  sel.disabled = !m.telephone;
  sel.title = m.telephone ? "Modèle utilisé : " + m.actif : "Téléphone non connecté : l'IA du PC est utilisée";
}
$("#selModeleIA").onchange = async e => {
  try { const m = await api("/api/ia/modele", {json: {nom: e.target.value}}); toast("Modèle : " + m.actif + " — chargement sur le téléphone"); } catch (x) {}
};
chargerModelesIA(); setInterval(chargerModelesIA, 60000);


// ---- Expertise de la carto ouverte
function _esc(t) { return String(t ?? "").replace(/[&<>]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;"}[c])); }
$("#btnExpertise").onclick = async () => {
  if (!etat.ouvert) return toast("Ouvre d'abord une carto");
  const z = $("#expRes"); z.innerHTML = '<p class="petit">Expertise en cours…</p>';
  let r; try { r = await api("/api/expertise"); } catch (e) { z.innerHTML = ""; return; }
  afficherExpertise(r);
};
function afficherExpertise(r) {
  const z = $("#expRes");
  const coul = {danger: "#ff5d6c", attention: "#ffb84d", ok: "#4cd59b", info: "var(--texte2, #9fb0d0)"};
  const ic = {danger: "⛔", attention: "⚠️", ok: "✅", info: "ℹ️"};
  let h = `<p style="font-size:1.1em;color:${coul[r.niveau] || ""}"><b>${ic[r.niveau] || ""} ${_esc(r.verdict)}</b></p>`;
  h += `<p class="petit">Origine : ${_esc(r.origine || "—")} · précédente : ${_esc(r.precedente || "—")}</p>`;
  if (r.integrite && r.integrite.problemes.length) h += `<p style="color:${coul.danger}">${r.integrite.problemes.map(_esc).join("<br>")}</p>`;
  h += (r.vigilance || []).map(p => `<div style="color:${coul[p.niveau]}">${ic[p.niveau]} ${_esc(p.texte)}</div>`).join("");
  if ((r.cartes || []).length) {
    h += '<h4 style="margin-top:12px">Changements par carte</h4>';
    for (const l of r.cartes) {
      const ligne = (nom, v) => v ? `<tr><td>${nom}</td>${v.map(x => `<td>${x}</td>`).join("")}</tr>` : "";
      h += `<details><summary><b>${_esc(l.carte)}</b> ${l.adresse} — ${l.extreme.origine ?? "?"} → ${l.extreme.precedente ?? "?"} → <b>${l.extreme.nouvelle}</b> ${_esc(l.unite)}
            <span class="petit">(${l.cellules_vs_precedente ?? "?"} cellules vs précédente)</span></summary>
            <div style="overflow-x:auto"><table class="petit"><tr><td>axe X</td>${l.axe_x.map(x => `<td><b>${x}</b></td>`).join("")}</tr>
            ${ligne("origine", l.origine)}${ligne("précédente", l.precedente)}${ligne("nouvelle", l.nouvelle)}</table></div></details>`;
    }
  }
  if ((r.autres_zones || []).length)
    h += `<p class="petit">Autres zones modifiées : ${r.autres_zones.map(z => `${z.adresse} (${z.octets} o${z.carte ? ", " + _esc(z.carte) : ""})`).join(", ")}</p>`;
  if ((r.corrections || []).length) {
    h += `<div class="carte-panneau" style="border:1px solid #ffb84d;margin-top:12px"><h4>🔧 MapGab propose de corriger</h4>
          <p class="petit">Seulement ce qui empêche d'écrire, le minimum pour rentrer dans les clous, jamais sous l'origine.
          Appliqué sur la copie de travail : tu vérifies, puis « Enregistrer » et checksum.</p>` +
      r.corrections.map(c => `<label style="display:block;margin:6px 0"><input type="checkbox" class="expCorr" value="${c.id}" ${c.coche ? "checked" : ""}>
          <b>${_esc(c.titre)}</b> ${c.coche ? '<span style="color:#ff5d6c">(bloquant)</span>' : '<span class="petit">(au choix)</span>'}<br>
          <span class="petit">${_esc(c.texte)}</span><span class="petit expRaison" data-id="${c.id}" style="display:block;color:#7fb2ff">${c.raison ? "🤖 " + _esc(c.raison) : ""}</span></label>`).join("") +
      `<button class="btn principal" id="btnExpCorr">Appliquer les corrections cochées</button>
       <button class="btn discret" id="btnExpIA">🤖 Choix automatique par l'IA</button></div>`;
  }
  if ((r.notes || []).length) h += r.notes.map(n => `<div class="petit">ℹ️ ${_esc(n)}</div>`).join("");
  h += `<div class="carte-panneau" style="margin-top:12px"><h4>🚀 Affiner et pousser au maximum avec un log</h4>
        <p class="petit">MapGab te dit quoi enregistrer, puis l'IA règle la carto régime par régime : elle corrige ce qui dépasse
        et monte d'un cran là où il reste de la marge, sans jamais sortir des limites de ton profil moteur. Un log par cran.</p>
        <div id="expLog"><button class="btn principal" id="btnExpPlan">Préparer le log</button></div></div>`;
  if ((r.appliquees || []).length) h = `<p style="color:#4cd59b">✅ Appliqué : ${r.appliquees.map(_esc).join(", ")}. Enregistre, corrige le checksum, écris, puis refais un log pour le cran suivant.</p>` + h;
  if (r.cran && !(r.corrections || []).length) h = `<p style="color:#4cd59b">🏁 Plus de marge trouvée dans ce log : la carto est au maximum de ce que ton profil autorise (ou il manque des mesures, voir les notes).</p>` + h;
  z.innerHTML = h;
  const bi = $("#btnExpIA");
  if (bi) bi.onclick = async () => {
    bi.disabled = true; bi.textContent = "🤖 L'IA réfléchit…";
    try {
      const c = await api("/api/expertise/choix_ia", {json: {}});
      document.querySelectorAll(".expCorr").forEach(x => x.checked = c.ids.includes(x.value));
      document.querySelectorAll(".expRaison").forEach(x => x.textContent = c.raisons[x.dataset.id] ? "🤖 " + c.raisons[x.dataset.id] : "");
      toast("L'IA a coché son choix : vérifie, puis « Appliquer »");
    } catch (e) {}
    bi.disabled = false; bi.textContent = "🤖 Choix automatique par l'IA";
  };
  $("#btnExpPlan").onclick = preparerLogExpertise;
  const b = $("#btnExpCorr");
  if (b) b.onclick = async () => {
    const ids = [...document.querySelectorAll(".expCorr:checked")].map(x => x.value);
    if (!ids.length) return toast("Coche au moins une correction");
    b.disabled = true; b.textContent = "Correction…";
    try { afficherExpertise(await api("/api/expertise/corriger", {json: {ids}})); majApresModif(); }
    catch (e) { b.disabled = false; b.textContent = "Appliquer les corrections cochées"; }
  };
}


async function preparerLogExpertise() {
  const z = $("#expLog");
  let p; try { p = await api("/api/expertise/plan_log"); } catch (e) { return; }
  let h = `<p class="petit"><b>À enregistrer :</b></p><ul class="petit">${p.canaux.map(c => `<li><b>${_esc(c)}</b> : ${_esc(p.pourquoi[c] || "")}</li>`).join("")}</ul><ol class="petit">${p.etapes.map(e => `<li>${_esc(e)}</li>`).join("")}</ol>`;
  if (p.connecte && p.manquants.length) h += `<p class="petit" style="color:#ffb84d">Non disponibles sur ce diag : ${p.manquants.map(_esc).join(" ; ")}</p>`;
  if (p.connecte) h += `<p class="petit">Diag connecté : ${p.trouves.length} canal/canaux sélectionné(s) automatiquement (${p.trouves.map(_esc).join(", ") || "aucun"}).</p>
      <button class="btn principal" id="btnExpLogGo">⏺ Démarrer le log</button> <button class="btn discret" id="btnExpLogStop">⏹ Arrêter</button>`;
  else h += `<p class="petit">Diag non connecté : enregistre avec ton appli (ObdLog, AlfaOBD, MultiECUScan…), puis importe le CSV dans l'onglet Diagnostic.</p>`;
  h += `<div class="ligne-form"><select id="selExpLog">${p.logs.map(l => `<option value="${_esc(l.nom)}">${_esc(l.nom)} (${_esc(l.date)})</option>`).join("")}</select>
        <button class="btn principal" id="btnExpPousser">🚀 Pousser au maximum</button>
        <button class="btn discret" id="btnExpAffiner">Corriger seulement</button></div>`;
  z.innerHTML = h;
  const go = $("#btnExpLogGo");
  if (go) go.onclick = async () => {
    try { if (p.ids.length) await api("/api/diag/canaux", {json: {ids: p.ids}});
          const r = await api("/api/diag/log/demarrer", {json: {nom: "affinage"}}); toast("Log en cours : fais les accélérations"); } catch (e) {}
  };
  const st = $("#btnExpLogStop");
  if (st) st.onclick = async () => { try { await api("/api/diag/log/arreter", {json: {}}); toast("Log arrêté"); preparerLogExpertise(); } catch (e) {} };
  const lancer = async (pousser, b) => {
    const log = $("#selExpLog").value; if (!log) return toast("Aucun log");
    b.disabled = true; b.textContent = pousser ? "🤖 Analyse du log et choix de l'IA…" : "Analyse du log…";
    try { afficherExpertise(await api("/api/expertise/affiner", {json: {log, pousser}})); }
    catch (e) { b.disabled = false; b.textContent = pousser ? "🚀 Pousser au maximum" : "Corriger seulement"; }
  };
  $("#btnExpPousser").onclick = e => lancer(true, e.target);
  $("#btnExpAffiner").onclick = e => lancer(false, e.target);
}


// ---- Empreintes de contenu (bibliothèque)
async function majEmpreintes() {
  try {
    const e = await api("/api/empreintes");
    const t = e.en_cours ? `en cours : ${e.faits} faites, ${e.restants ?? "?"} restantes`
            : e.a_faire ? `${e.faites} faites, ${e.a_faire} à faire (cette nuit)` : `${e.faites} faites, à jour`;
    $("#empEtat").textContent = t; $("#empEtat").className = "puce " + (e.a_faire && !e.en_cours ? "" : "ok");
  } catch (e) {}
}
$("#btnEmpLancer").onclick = async () => { await api("/api/empreintes/lancer", {json: {}}); toast("Calcul des empreintes lancé"); majEmpreintes(); };
$("#btnEmpStop").onclick = async () => { await api("/api/empreintes/arreter", {json: {}}); toast("Arrêt demandé"); setTimeout(majEmpreintes, 1500); };
majEmpreintes(); setInterval(majEmpreintes, 30000);


// ---- Map packs (export WinOLS / TunerPro)
async function exporterPack(format, b) {
  if (!etat.ouvert) return toast("Ouvre d'abord une carto");
  b.disabled = true;
  try {
    const r = await api("/api/mappack", {json: {format}});
    toast(`Map pack créé : ${r.cartes} cartes (${r.nommees} nommées) — ${r.chemin}`);
  } catch (e) {}
  b.disabled = false;
}
// (le map pack .kp est aussi écrit tout seul à chaque expertise automatique)
$("#btnPackKP").onclick = e => exporterPack("kp", e.target);
$("#btnPackXDF").onclick = e => exporterPack("xdf", e.target);


// ---- Automatique : le dernier résultat (expertise, choix de l'IA, log) s'affiche tout seul
etat.autoV = -1;
async function suivreAuto() {
  try {
    const a = await api("/api/auto?version=" + etat.autoV);
    if (a.version !== etat.autoV) {
      etat.autoV = a.version;
      if (a.resultat) {
        afficherExpertise(a.resultat);
        if ((a.resultat.appliquees || []).length) majApresModif();
        const q = {log: "Log analysé", stage: "Stage vérifié", ouverture: "Expertise", reconnaissance: "Expertise mise à jour"}[a.resultat.quoi] || "Expertise";
        toast(`${q} : ${a.resultat.verdict}`);
      }
    }
  } catch (e) {}
}
setInterval(suivreAuto, 4000);


// ---- Catalogue (scan unique de tous les disques)
async function majCatalogue() {
  let r; try { r = await api("/api/catalogue?q=" + encodeURIComponent($("#catRech").value || "")); } catch (e) { return; }
  const sc = r.scan || {};
  $("#catEtat").textContent = sc.en_cours ? `scan en cours : ${sc.phase} — ${sc.vus} fichiers vus`
    : sc.fait ? `${r.total} fichiers classés (scan du ${sc.date})` : "scan prévu au démarrage";
  $("#catEtat").className = "puce " + (sc.fait && !sc.en_cours ? "ok" : "");
  if (sc.fait && sc.trouves) $("#catEtat").title = Object.entries(sc.trouves).map(([k, v]) => `${v} ${k}`).join(", ");
  $("#catArbre").innerHTML = r.arbre.slice(0, 12).map(a => `<span class="puce" style="display:inline-block;margin:3px 2px;cursor:pointer" data-q="${_esc(a.marque + " " + a.modele + " " + a.calculateur)}">${_esc(a.marque)} ${_esc(a.modele)} · ${_esc(a.calculateur)} — ${a.fichiers} (${a.origines} ori)</span>`).join(" ");
  $("#catArbre").querySelectorAll("[data-q]").forEach(x => x.onclick = () => { $("#catRech").value = x.dataset.q; majCatalogue(); });
  $("#catListe").innerHTML = !$("#catRech").value.trim() ? '<p class="petit">Tape un mot ou clique sur une étiquette pour voir les fichiers.</p>' : r.lignes.length ? `<table class="petit"><tr><th>Marque</th><th>Modèle</th><th>Moteur</th><th>Calculateur</th><th>Logiciel</th><th>Rôle</th><th>Fichier</th></tr>` +
    r.lignes.map(l => `<tr title="${_esc(l.dossier)}"><td>${_esc(l.marque)}</td><td>${_esc(l.modele)}</td><td>${_esc(l.moteur)}</td><td>${_esc(l.calculateur)}</td><td>${_esc(l.logiciel)}</td><td>${_esc(l.role)}</td><td>${_esc(l.nom)}</td></tr>`).join("") + "</table>" : '<p class="petit">Rien pour l\'instant.</p>';
}
let _catT; $("#catRech").oninput = () => { clearTimeout(_catT); _catT = setTimeout(majCatalogue, 400); };
majCatalogue(); setInterval(() => { if ($("#v-biblio").classList.contains("actif")) majCatalogue(); }, 15000);


// ---- Formes de cartes (communauté)
async function majFormes() {
  try { const f = await api("/api/formes"); $("#formesEtat").textContent = `${f.locales} apprises ici · ${f.communautaires} de la communauté`; } catch (e) {}
}
$("#btnFormesPartager").onclick = async () => {
  try {
    const r = await api("/api/formes/partager", {json: {}});
    $("#formesLien").innerHTML = r.auto
      ? `${r.formes} formes anonymes envoyées sur GitHub (${_esc(r.chemin)}). <a href="${_esc(r.page)}" target="_blank" rel="noopener">Voir communauté/formes</a>`
      : `${r.formes} formes prêtes : ${_esc(r.chemin)}<br>Glisse ce fichier sur la page GitHub ouverte : `
        + `<a href="${_esc(r.envoyer)}" target="_blank" rel="noopener">Envoyer sur GitHub › communaute/formes</a> (GitHub crée la contribution).`;
  } catch (e) {}
};
majFormes();
// liens GitHub des formes : ouverts dans le navigateur du PC (la fenêtre MapGab n'ouvre pas les liens externes)
document.addEventListener("click", async ev => {
  const a = ev.target.closest && ev.target.closest('a[href*="/communaute/formes"]');
  if (!a) return;
  ev.preventDefault();
  try { await api("/api/formes/ouvrir_github", {json: {url: a.href}}); }
  catch (e) { window.open(a.href, "_blank"); }
});


// ---------- voyants des machines virtuelles (vert = active, orange = veille, rouge = éteinte) ----------
const vmEtat = {liste: [], pilotage: false, enCours: {}};
const VM_TXT = {active: "active", veille: "en veille", eteinte: "éteinte", absente: "introuvable"};
async function majLedsVM() {
  try {
    const r = await (await fetch("/api/vms")).json();
    vmEtat.liste = r.vms || []; vmEtat.pilotage = r.pilotage;
  } catch (e) { return; }
  const court = {winols: "WinOLS", ecm: "ECM"};
  $("#ledsVM").innerHTML = vmEtat.liste.filter(v => v.etat !== "absente").map(v =>
    `<span class="led-vm ${v.etat}${vmEtat.enCours[v.id] || (vmEtat.pilotage && v.etat === "active") ? " travail" : ""}"
       data-vm="${v.id}" title="${v.nom} : ${VM_TXT[v.etat]}${vmEtat.pilotage ? " — pilotée par MapGab en ce moment" : ""}">
       <i></i>${court[v.id] || v.nom}</span>`).join("");
  $$("#ledsVM .led-vm").forEach(l => l.onclick = ev => menuVM(l.dataset.vm, ev));
}
function menuVM(id, ev) {
  const v = vmEtat.liste.find(x => x.id === id); if (!v) return;
  const m = $("#menuVM");
  ev.stopPropagation();
  if (!m.hidden && m.dataset.vm === id) { m.hidden = true; return; }    // re-clic sur le même voyant : fermé
  m.dataset.vm = id;
  const actif = v.etat === "active";
  m.innerHTML = `<b>${v.nom} : ${VM_TXT[v.etat]}</b>` +
    (vmEtat.pilotage ? `<span class="petit">MapGab la pilote en ce moment : attends la fin du relevé.</span>` :
     (actif ? `<button class="btn discret" data-a="veille">🟠 Mettre en veille</button>` : "") +
     (v.etat !== "eteinte" ? `<button class="btn discret" data-a="eteindre">🔴 Éteindre</button>` : "") +
     (v.etat === "eteinte" ? `<span class="petit">Éteinte : MapGab la rallume seul quand il en a besoin.</span>` : "") +
     `<span class="petit">Astuce : VM en veille ou éteintes = toute la mémoire pour l'IA.</span>`);
  const b = ev.currentTarget.getBoundingClientRect();
  m.style.top = (b.bottom + 6) + "px"; m.style.left = Math.max(8, b.left - 60) + "px"; m.hidden = false;
  $$("#menuVM button").forEach(x => x.onclick = async () => {
    m.hidden = true;
    const r = await fetch(`/api/vms/${id}/${x.dataset.a}`, {method: "POST"});
    if (!r.ok) { const j = await r.json().catch(() => ({})); return toast(j.erreur || "Action impossible", true); }
    vmEtat.enCours[id] = true;
    toast(`${v.nom} : ${x.dataset.a === "veille" ? "mise en veille" : "arrêt"} en cours…`);
    const fin = Date.now() + 240000;
    const suivre = async () => {
      await majLedsVM();
      const e = (vmEtat.liste.find(z => z.id === id) || {}).etat;
      if (e && e !== "active" && !vmEtat.pilotage || Date.now() > fin) { delete vmEtat.enCours[id]; majLedsVM(); return; }
      setTimeout(suivre, 4000);
    };
    majLedsVM(); setTimeout(suivre, 4000);
  });
  ev.stopPropagation();
}
document.addEventListener("click", e => { const m = $("#menuVM"); if (m && !m.hidden && !m.contains(e.target)) m.hidden = true; });
document.addEventListener("keydown", e => { if (e.key === "Escape") $("#menuVM").hidden = true; });
if (!window.MAPGAB_MOBILE) { majLedsVM(); setInterval(majLedsVM, 10000); }

fetch("/api/ia/modele").then(r => r.json()).then(m => { const e = $("#modeleIA"); if (e) e.textContent = (m.actif || "?") + (m.telephone ? "" : " (sur le PC)"); }).catch(() => {});
