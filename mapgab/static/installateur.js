"use strict";
// Bandeau proposé une fois aux installations faites avec le zip : l'installateur MapGab-Setup.exe règle les
// soucis d'installation (Python, modules). Il ne s'affiche que lorsque l'installateur est publié sur GitHub.
(async function () {
  let e;
  try { e = await (await fetch("/api/installateur")).json(); } catch (x) { return; }
  if (!e || !e.proposer) return;
  const d = document.createElement("div");
  d.id = "bandeauInstallateur";
  d.style.cssText = "position:fixed;left:50%;bottom:18px;transform:translateX(-50%);z-index:50;max-width:min(680px,94vw);" +
    "background:var(--panneau,#16213a);border:1px solid var(--accent,#5bb8ff);border-radius:10px;padding:12px 14px;" +
    "box-shadow:0 6px 24px rgba(0,0,0,.4)";
  d.innerHTML = `<div style="font-weight:600;margin-bottom:4px">📦 Installation complète disponible : MapGab-Setup.exe</div>
    <div class="petit">Un installateur règle tout seul Python et les modules, sans erreur possible. Pour garder tes fichiers,
    profils et bibliothèque, choisis ce dossier pendant l'installation :</div>
    <div class="petit" data-no-i18n style="font-family:monospace;margin:4px 0 8px"></div>
    <div class="ligne-form" style="justify-content:flex-end;margin:0">
      <button class="btn discret" id="biIgnorer">Ne plus afficher</button>
      <button class="btn discret" id="biPlusTard">Plus tard</button>
      <button class="btn" id="biTelecharger">Télécharger</button></div>`;
  d.querySelector("[data-no-i18n]").textContent = e.dossier;
  document.body.appendChild(d);
  d.querySelector("#biPlusTard").onclick = () => d.remove();
  d.querySelector("#biIgnorer").onclick = async () => { await fetch("/api/installateur/ignorer", {method: "POST"}); d.remove(); };
  d.querySelector("#biTelecharger").onclick = async () => {
    await fetch("/api/installateur/telecharger", {method: "POST"});
    d.querySelector(".petit").textContent = "Le téléchargement s'ouvre dans ton navigateur. Ferme MapGab, lance MapGab-Setup.exe et choisis ce dossier :";
  };
})();
