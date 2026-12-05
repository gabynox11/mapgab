"use strict";
// Bouton « Signaler un problème » : prépare un ticket GitHub anonymisé avec le bilan de santé de l'installation.
(function () {
  const droite = document.querySelector("header .droite");
  if (!droite) return;
  const b = document.createElement("button");
  b.className = "btn discret"; b.id = "btnSignaler"; b.textContent = "🐞"; b.title = "Signaler un problème";
  droite.insertBefore(b, droite.firstChild.nextSibling);

  const m = document.createElement("div");
  m.id = "modSignaler"; m.className = "modale-mdp"; m.hidden = true;
  m.innerHTML = `<div class="carte-panneau" style="width:min(720px,96vw);max-height:92vh;overflow:auto">
    <div class="ligne-form" style="justify-content:space-between"><h3 style="margin:0">🐞 Signaler un problème</h3>
      <button class="btn discret" id="sgFermer">Fermer</button></div>
    <p class="petit">Décris ce qui ne va pas. MapGab ajoute un bilan de santé de ton installation et la fin du journal,
    sans fichier, nom de fichier, chemin, numéro de châssis ni donnée personnelle. Tu relis tout, puis GitHub s'ouvre
    avec le ticket prêt : il ne reste qu'à cliquer sur « Create » (compte GitHub gratuit).</p>
    <label>Que s'est-il passé ? <textarea id="sgQuoi" rows="3" style="width:100%" placeholder="ex. le banc affiche 0 ch quand j'ouvre ma carto EDC16C34"></textarea></label>
    <div class="ligne-form"><button class="btn" id="sgPreparer">Préparer le rapport</button></div>
    <div id="sgRes" hidden>
      <p class="petit" id="sgAlerte"></p>
      <textarea id="sgTexte" rows="14" style="width:100%;font-family:monospace;font-size:12px" readonly data-no-i18n></textarea>
      <div class="ligne-form" style="justify-content:flex-end">
        <button class="btn discret" id="sgCopier">Copier le rapport</button>
        <button class="btn" id="sgEnvoyer">Ouvrir le ticket sur GitHub</button></div>
    </div></div>`;
  document.body.appendChild(m);
  const $s = s => m.querySelector(s);
  let rapport = null;

  function ongletActif() {
    const v = document.querySelector(".vue.actif");
    return v ? v.id.replace(/^v-/, "") : "";
  }
  b.onclick = () => { m.hidden = false; $s("#sgRes").hidden = true; rapport = null; $s("#sgQuoi").focus(); };
  $s("#sgFermer").onclick = () => { m.hidden = true; };
  $s("#sgPreparer").onclick = async () => {
    const quoi = $s("#sgQuoi").value.trim();
    if (!quoi) return toast("Décris d'abord le problème en une phrase");
    $s("#sgPreparer").disabled = true;
    try {
      rapport = await api("/api/signaler", {json: {onglet: ongletActif(), description: quoi}});
      $s("#sgTexte").value = rapport.texte;
      $s("#sgAlerte").textContent = rapport.alertes.length
        ? "⚠️ Le bilan a trouvé un souci : " + rapport.alertes.join(", ") + ". C'est peut-être la cause."
        : "Bilan de santé : rien d'anormal dans l'installation.";
      $s("#sgRes").hidden = false;
    } catch (e) { toast("Rapport impossible : " + e.message, true); }
    $s("#sgPreparer").disabled = false;
  };
  async function copier() {
    try { await navigator.clipboard.writeText(rapport.texte); }
    catch (e) { $s("#sgTexte").select(); document.execCommand("copy"); }
  }
  $s("#sgCopier").onclick = async () => { if (rapport) { await copier(); toast("Rapport copié"); } };
  $s("#sgEnvoyer").onclick = async () => {
    if (!rapport) return;
    await copier();
    try {
      await api("/api/signaler/ouvrir", {json: {url: rapport.url}});
      toast(rapport.tronque ? "GitHub s'ouvre. Le journal était long : colle le rapport copié dans le ticket." : "GitHub s'ouvre dans ton navigateur");
    } catch (e) { toast("Impossible d'ouvrir GitHub : " + e.message, true); }
  };
})();
