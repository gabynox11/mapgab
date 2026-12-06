"use strict";
// Onglet Bibliothèque : résultats de logs (cartes confirmées, mesures réelles) partagés avec la communauté.
(function () {
  const etat = document.getElementById("contribEtat"), lien = document.getElementById("contribLien"),
        btn = document.getElementById("btnContribPartager");
  if (!etat) return;
  async function maj() {
    try {
      const e = await (await fetch("/api/contributions")).json();
      etat.textContent = `ici : ${e.cartes} carte(s) confirmée(s), ${e.mesures} log(s) · communauté : ${e.commun_logiciels} logiciel(s), ${e.commun_mesures} log(s)`;
    } catch (x) {}
  }
  btn.onclick = async () => {
    try {
      const r = await fetch("/api/contributions/partager", {method: "POST"});
      const j = await r.json();
      if (!r.ok) { lien.textContent = j.detail || "Rien à partager"; return; }
      lien.textContent = "";
      lien.append(`${j.cartes} carte(s) et ${j.mesures} résumé(s) prêts : `, Object.assign(document.createElement("code"), {textContent: j.chemin}));
      lien.append(document.createElement("br"), "Dépose ce fichier sur ", Object.assign(document.createElement("b"), {textContent: j.envoyer}),
                  " (GitHub propose alors une contribution).");
    } catch (x) { lien.textContent = "Préparation impossible"; }
  };
  maj(); setInterval(maj, 30000);
})();
