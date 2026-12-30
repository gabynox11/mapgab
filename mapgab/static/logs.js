// Importer un log : n'importe quel logiciel de diag (VCDS, Delphi, MultiECUScan, Car Scanner, Torque…). Un bouton en haut,
// le même dans Diagnostic > Mes logs, et le glisser-déposer. Le log est affiché ; la carto ouverte n'est jamais réglée d'office.
const LOG_SEUL = /\.(msl|mlg|xlsx|gz|xrk|daq|llg|hpl|brc|xdl|emuprolog)$/i, LOG_PEUT_ETRE = /\.(csv|txt|tsv|log)$/i;

async function importerLogs(fichiers) {
  let dernier = null;
  for (const f of fichiers) {
    toast("Lecture du log " + f.name + "…");
    const fd = new FormData(); fd.append("f", f);
    try { dernier = await api("/api/diag/log/importer", {method: "POST", body: fd}); } catch (_) { bilanLog(null, _.message, f.name); }
  }
  if (dernier) await montrerLog(dernier);
}

async function montrerLog(r) {
  vue("diag"); ongletDiag("logs"); await chargerLogs();
  $("#dLogs").value = r.nom; bilanLog(r);
  await $("#dOuvrirLog").onclick();
}

function bilanLog(r, erreur, nom) {
  const z = $("#logBilan"); z.hidden = false;
  if (!r) {
    vue("diag"); ongletDiag("logs");
    z.innerHTML = `<div class="alerte danger"><b></b><span>${echap(nom)} : ${echap(erreur)}</span></div>`;
    return;
  }
  const duree = r.duree_s ? ` · ${fmt(r.duree_s)} s · une mesure toutes les ${fmt(r.cadence_s, 2)} s` : "";
  z.innerHTML = `<h3>Log lu : ${echap(r.source)}</h3>
    <p class="petit">${fmt(r.mesures)} mesures${duree}</p>
    <div class="alerte ${r.reconnus.length ? "ok" : "attention"}"><b></b><span>${r.reconnus.length} paramètre(s) reconnu(s)${r.reconnus.length ? " : " + r.reconnus.slice(0, 16).map(x => echap(x[0])).join(", ") : ". Les courbes s'affichent, mais MapGab ne peut pas s'en servir pour analyser."}</span></div>
    ${r.inconnus.length ? `<div class="alerte attention"><b></b><span>${r.inconnus.length} autre(s), affiché(s) avec leur nom d'origine : ${r.inconnus.slice(0, 10).map(x => echap(x[0])).join(", ")}${r.inconnus.length > 10 ? "…" : ""}</span></div>` : ""}
    ${r.remarques.map(x => `<div class="alerte attention"><b></b><span>${echap(x)}</span></div>`).join("")}
    ${r.carto ? `<p class="petit">Ce log vient de la voiture de la carto ouverte (${echap(r.carto)}) ? MapGab peut l'analyser et régler la copie de travail. Rien n'est enregistré.</p>
      <button class="btn" id="btnLogAnalyser">Oui, analyser avec cette carto</button>` : ""}`;
  const b = $("#btnLogAnalyser");
  if (b) b.onclick = async () => { b.disabled = true; await api("/api/diag/log/analyser", {json: {nom: r.nom}}); toast("Analyse du log lancée : résultat dans l'onglet Fichier"); };
}

$("#inpLog").onchange = $("#dImpLog").onchange = e => { const l = [...e.target.files]; e.target.value = ""; if (l.length) importerLogs(l); };

// fichier glissé : un log est reconnu à son contenu, sinon l'import habituel continue
const importerFichier = importer;
importer = async function (f) {
  if (LOG_SEUL.test(f.name)) { await importerLogs([f]); return "log"; }
  if (LOG_PEUT_ETRE.test(f.name)) {
    const fd = new FormData(); fd.append("f", f);
    const r = await fetch("/api/diag/log/importer?strict=true", {method: "POST", body: fd});
    if (r.ok) { await montrerLog(await r.json()); return "log"; }
  }
  return importerFichier(f);
};
