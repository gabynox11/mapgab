"use strict";
// Onglet Éthanol : part d'E85 choisie, carburant nécessaire, cartes trouvées, application.
(function () {
  const $id = i => document.getElementById(i), bloc = $id("v-ethanol");
  if (!bloc) return;
  const esc = t => String(t).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const nb = i => { const v = $id(i).value.trim().replace(",", "."); return v === "" || isNaN(+v) ? null : +v; };
  const virg = (v, d = 0) => (+v).toFixed(d).replace(".", ",");
  let tour = 0, minuteur = null;
  const demande = () => ({part: +$id("ethPart").value, saison: $id("ethSaison").value, essence: +$id("ethEssence").value,
    mesure: nb("ethMesure"), froid: $id("ethFroid").value, ms: nb("ethMs"), regime: nb("ethRegime"),
    part_actuelle: nb("ethActuel") || 0, essence_confirmee: $id("ethSur").checked});
  async function envoi(u, d) {
    const r = await fetch(u, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(d)});
    const j = await r.json();
    if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "Valeur refusée");
    return j;
  }
  const conseils = l => l.map(t => `<div class="alerte attention"><b></b><span>${esc(t)}</span></div>`).join("");
  async function maj() {
    const n = ++tour;
    $id("ethPartTxt").textContent = `${$id("ethPart").value} % d'E85`;
    let r;
    try { r = await envoi("/api/ethanol/calcul", demande()); }
    catch (e) { if (n === tour) $id("ethCalcul").innerHTML = conseils([e.message]); return; }
    if (n !== tour) return;
    const i = r.injecteurs;
    $id("ethCalcul").innerHTML = `<p><b>${virg(r.taux_reel)} % d'éthanol réel</b> · carburant nécessaire : <b>${r.carburant_pct >= 0 ? "+" : ""}${virg(r.carburant_pct)} %</b>
      par rapport à l'E10</p><p class="petit">Moteur chaud, la sonde devrait rattraper un plein contenant de ${r.melange_min} à ${r.melange_max} % d'E85.</p>`
      + conseils(r.conseils);
    $id("ethInj").innerHTML = i ? `<div class="alerte ${{bon: "ok", juste: "attention", "trop petits": "danger"}[i.etat]}"><b></b><span>Injecteurs : ${i.avant} % d'ouverture aujourd'hui, environ ${i.apres} % avec ce mélange — ${
        {bon: "ils suffisent.", juste: "c'est juste, à surveiller au log.", "trop petits": "trop petits : baisse la part d'E85 ou monte plus gros."}[i.etat]}</span></div>` : "";
    const diesel = r.carburant === "diesel";
    $id("ethEtat").textContent = !r.ouvert ? "calcul seul (aucun fichier)" : diesel ? "diesel : impossible" : r.applique ? `appliqué : ${r.applique}` : r.pret ? "cartes trouvées" : "cartes à identifier";
    $id("btnEthanol").disabled = !r.ouvert || diesel || !r.pret;
    $id("ethSurBloc").hidden = r.carburant !== "inconnu";
    $id("ethCartes").innerHTML = !r.ouvert || diesel ? "" : `<p class="petit">${esc(r.flex.texte)}</p><table class="petit"><tbody>${r.cartes.map(c =>
      `<tr><td>${esc(c.titre)}</td><td>${c.trouvees.length ? c.trouvees.map(x => `${esc(x.nom)} (${x.adresse}, ${x.taille})`).join("<br>") : "non trouvée"}</td></tr>`).join("")}</tbody></table>`;
    $id("ethMain").hidden = !r.ouvert || diesel;
  }
  const bientot = () => { clearTimeout(minuteur); minuteur = setTimeout(maj, 200); };
  ["ethPart", "ethSaison", "ethEssence", "ethMesure", "ethMs", "ethRegime", "ethActuel"].forEach(i => { $id(i).oninput = bientot; });
  bloc.querySelectorAll("[data-eth]").forEach(b => { b.onclick = () => { $id("ethPart").value = b.dataset.eth; maj(); }; });
  $id("btnEthanol").onclick = async () => {
    const b = $id("btnEthanol"); b.disabled = true;
    try {
      const r = await envoi("/api/ethanol", demande());
      $id("ethRes").innerHTML = `<div class="alerte ok"><b></b><span>Réglage écrit dans la copie de travail (${r.journal.length} carte(s)) : ${
        r.journal.map(x => `${esc(x.carte)} ${esc(x.detail)}`).join(" · ")}. Enregistre-la, puis contrôle le checksum avant d'écrire.</span></div>` + conseils(r.conseils.filter(t => !$id("ethCalcul").textContent.includes(t)));
      if (typeof majApresModif === "function") majApresModif();
    } catch (e) { $id("ethRes").innerHTML = conseils([e.message]); }
    maj();
  };
  $id("btnEthCarte").onclick = async () => {
    try {
      await envoi("/api/ethanol/carte", {role: $id("ethRole").value, adresse: $id("ethAdr").value, type: $id("ethType").value});
      $id("ethRes").innerHTML = "";
    } catch (e) { $id("ethRes").innerHTML = conseils([e.message]); }
    maj();
  };
  maj(); setInterval(() => { if (document.getElementById("v-ethanol").classList.contains("actif")) maj(); }, 15000);
})();
