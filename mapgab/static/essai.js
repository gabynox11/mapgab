"use strict";
// Diagnostic > « Tester ma carto » : essais courts, zones gardées en mémoire, verdict en couleur.
(function () {
  const $id = i => document.getElementById(i), corps = $id("esCorps");
  if (!corps) return;
  const COUL = {vert: "#3fbf7f", orange: "#e8a33d", rouge: "#e5534b", gris: "#5b6680"};
  let minuteur = null, dernier = "";
  const appel = async (u, corpsJson) => {
    const r = await fetch(u, corpsJson ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(corpsJson)} : {});
    const j = await r.json();
    if (!r.ok) { toast(j.detail || "Refusé", true); throw new Error(j.detail); }
    return j;
  };
  const esc = t => String(t).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const zone = (x, u) => {
    const c = x.etat === "ok" ? COUL[x.niveau || "vert"] : x.etat === "a_refaire" ? "transparent" : "transparent";
    const t = x.etat === "ok" ? (x.cons !== undefined ? `demandé ${x.cons}, mesuré ${x.mes} ${u}` : `${Math.round(x.valeur)} ${u}` + (x.banc ? ` (banc ${x.banc})` : ""))
      : x.etat === "a_refaire" ? "mal lue : à refaire" : "pas encore mesurée";
    return `<div title="${x.de}–${x.a} tr/min : ${t}" style="flex:1;min-width:52px;text-align:center;font-size:11px">
      <div style="height:14px;border-radius:4px;background:${c};border:1px ${x.etat === "ok" ? "solid" : "dashed"} ${x.etat === "ok" ? c : COUL.gris}"></div>
      ${x.de}<br><b>${x.etat === "ok" ? (x.cons !== undefined ? (x.valeur > 0 ? "+" : "") + Math.round(x.valeur) : Math.round(x.valeur)) : "—"}</b></div>`;
  };
  function ailettes(e, r) {
    const a = e.ailettes;
    if (!a || !e.passages) return "";
    if (a.etat === "attente") return `<p class="petit">${esc(a.texte)}</p>`;
    if (a.etat !== "pret") return `<div class="alerte ${a.etat === "bon" ? "ok" : "attention"}"><b></b><span>${esc(a.texte)}</span></div>`;
    if (a.fait) return `<div class="alerte ok"><b></b><span><b>Ailettes réglées, nouvelle carto enregistrée dans « modifiées ».</b> À toi : contrôle et corrige le checksum, écris-la dans la voiture,
      ouvre-la ici, puis refais seulement l'essai Turbo.</span></div>`;
    return `<div class="alerte ok" style="align-items:center"><b></b><span style="flex:1">${esc(a.texte)}</span>
      <button class="btn principal" data-ailettes="1" ${r.actif ? "disabled" : ""}>Régler les ailettes et enregistrer<br><small>(checksum à faire par toi)</small></button></div>`;
  }
  function carte(e, r) {
    const ok = e.tranches.filter(x => x.etat === "ok").length, n = e.tranches.length, v = e.verdict, enCours = r.actif && r.test === e.test;
    const comp = e.comparaison.map(c => `<tr><td>${esc(c.carto)}</td>${e.tranches.map(x => {
      const y = c.tranches.find(z => z.de <= x.de && x.de < z.a); return `<td>${y ? Math.round(y.mes ?? y.valeur) : "—"}</td>`; }).join("")}</tr>`).join("");
    return `<div class="carte-panneau"${enCours ? ' style="border-color:var(--accent)"' : ""}>
      <div class="titre-carte"><h3>${e.titre} <span class="petit">${e.question}</span></h3>
        <span><button class="btn" data-essai="${e.test}" ${r.actif ? "disabled" : ""}>${ok === n ? "Mesuré ✔" : ok ? "Compléter" : "Lancer"}</button>
        ${e.passages ? `<button class="btn discret" data-oublier="${e.test}" ${r.actif ? "disabled" : ""}>Tout refaire</button>` : ""}</span></div>
      <div style="display:flex;gap:4px;margin:8px 0">${e.tranches.map(x => zone(x, e.unite)).join("")}</div>
      <p class="petit">${ok} zones sur ${n} gardées, ${e.passages} accélération(s)${e.cadence_s ? `, une mesure toutes les ${String(e.cadence_s).replace(".", ",")} s` : ""}.
        ${e.unite === "ch" ? "" : `Les nombres sont l'écart mesuré − demandé, en ${e.unite}.`}</p>
      ${v.phrases.map(p => `<div class="alerte ${{rouge: "danger", orange: "attention", vert: "ok"}[p.niveau] || ""}"><b></b><span>${p.texte}</span></div>`).join("")}
      ${ailettes(e, r)}
      ${ok && ok < n ? `<p class="petit">${e.reste}</p>` : ""}
      ${comp ? `<div style="overflow-x:auto"><table class="petit"><tr><th>Mesuré (${e.unite})</th>${e.tranches.map(x => `<th>${x.de}</th>`).join("")}</tr>
        <tr><td><b>Carto ouverte</b></td>${e.tranches.map(x => `<td><b>${x.etat === "ok" ? Math.round(x.mes ?? x.valeur) : "—"}</b></td>`).join("")}</tr>${comp}</table></div>` : ""}</div>`;
  }
  async function maj() {
    let r; try { r = await (await fetch("/api/essai")).json(); } catch (x) { return; }
    clearTimeout(minuteur);
    if (!r.ouvert) { corps.innerHTML = "<p>Ouvre d'abord la carto qui est dans la voiture.</p>"; dernier = ""; return; }
    $id("esSecu").innerHTML = `<b>${r.securite}</b> Ouvre la carto qui est vraiment dans la voiture : <b>${esc(r.carto)}</b>. Démarre l'essai à l'arrêt.
      Ensuite, pied au plancher : MapGab enregistre tout seul, garde ce qui est bien lu et ne redemande que le reste.`;
    const voir = (i, o) => { $id(i).style.display = o ? "" : "none"; };
    voir("esTout", !r.actif); voir("esStop", r.actif); voir("esMessage", r.actif);
    $id("esCadence").textContent = r.actif && r.cadence ? `${String(r.cadence).replace(".", ",")} mesures par seconde` : "";
    const m = $id("esMessage"); 
    m.className = "alerte " + (r.perdu ? "danger" : r.etat === "passage" ? "ok" : "attention");
    m.lastElementChild.textContent = r.perdu ? "Plus de mesure reçue : vérifie l'interface. Rien n'est perdu." : r.etat === "passage" ? "Enregistrement en cours…" : r.message;
    const h = r.essais.map(e => carte(e, r)).join("");
    if (h !== dernier) {
      dernier = corps.innerHTML = h; dernier = h;
      corps.querySelectorAll("[data-essai]").forEach(b => b.onclick = () => lancer(b.dataset.essai, b));
      corps.querySelectorAll("[data-ailettes]").forEach(b => b.onclick = async () => {
        b.disabled = true;
        try { const x = await appel("/api/essai/ailettes", {}); toast("Ailettes réglées, carto enregistrée : " + x.fichier); majApresModif(); }
        catch (x) {} finally { b.disabled = false; maj(); }
      });
      corps.querySelectorAll("[data-oublier]").forEach(b => b.onclick = async () => {
        if (!confirm("Oublier les mesures gardées de cet essai ?")) return;
        await appel("/api/essai/effacer", {test: b.dataset.oublier}); maj();
      });
    }
    if (r.actif) minuteur = setTimeout(maj, 1500);
  }
  async function lancer(test, b) {
    b.disabled = true;
    try { await appel("/api/essai/lancer", {test, rapport: +$id("esRapport").value}); toast("Essai prêt : MapGab te parle"); }
    catch (x) {} finally { b.disabled = false; maj(); }
  }
  $id("esTout").onclick = e => lancer("tout", e.target);
  $id("esStop").onclick = async () => { await appel("/api/essai/arreter", {}); setTimeout(maj, 600); };
  document.querySelector('#ongletsDiag [data-d="essai"]').addEventListener("click", maj);
  $id("btnBancEssai").onclick = () => { vue("diag"); ongletDiag("essai"); maj(); };
})();
