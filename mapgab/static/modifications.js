"use strict";
// En-tête : un clic sur « N modifications » ouvre le détail : chaque carte modifiée, son rôle, d'où vient la
// modification (stage, expertise, ralenti, à la main, assistant, bibliothèque), avant / après et pourquoi.
(function () {
  const puce = document.getElementById("puceModifs");
  if (!puce) return;
  puce.style.cursor = "pointer";
  puce.title = "Voir le détail des modifications";

  const m = document.createElement("div");
  m.className = "modale-mdp"; m.hidden = true;
  m.innerHTML = `<div class="carte-panneau" style="width:min(820px,96vw);max-height:90vh;overflow:auto">
    <div class="titre-carte"><h3>Modifications en cours</h3><button class="btn discret" id="mdFermer">Fermer</button></div>
    <p class="petit" id="mdResume"></p>
    <div id="mdListe"></div>
    <p class="petit">Rien n'est écrit dans le fichier tant que tu n'as pas cliqué sur « Enregistrer ». « Annuler tout » revient à l'origine.</p>
  </div>`;
  document.body.appendChild(m);
  const $m = s => m.querySelector(s);
  $m("#mdFermer").onclick = () => { m.hidden = true; };
  m.addEventListener("click", e => { if (e.target === m) m.hidden = true; });

  function ligne(x, i) {
    const d = document.createElement("div");
    d.className = "carte-panneau";
    d.style.marginTop = "8px";
    const h = document.createElement("div");
    h.className = "titre-carte";
    const t = document.createElement("h3");
    t.textContent = `${i + 1}. ${x.role || x.carte}`;
    const p = document.createElement("span");
    p.className = "puce";
    p.textContent = x.source;
    h.append(t, p);
    const nom = document.createElement("div");
    nom.className = "petit";
    nom.dataset.noI18n = "";
    nom.textContent = x.carte + (x.detail ? ` · ${x.detail}` : "");
    const ch = document.createElement("div");
    ch.className = "petit";
    ch.textContent = `Valeur maxi ${x.avant ?? "?"} → ${x.apres ?? "?"} · ${x.cellules ?? "?"} cellule(s) modifiée(s)`;
    d.append(h, nom, ch);
    if (x.pourquoi) {
      const w = document.createElement("div");
      w.textContent = "Pourquoi : " + x.pourquoi;
      d.append(w);
    }
    return d;
  }

  puce.addEventListener("click", async () => {
    let r;
    try { r = await (await fetch("/api/modifications")).json(); } catch (e) { return; }
    const l = r.modifications || [];
    $m("#mdListe").innerHTML = "";
    $m("#mdResume").textContent = l.length
      ? `${l.length} modification(s)` + (r.stage ? ` — ${r.stage}` : "")
      : "Aucune modification : la copie de travail est identique au fichier d'origine.";
    l.forEach((x, i) => $m("#mdListe").append(ligne(x, i)));
    m.hidden = false;
  });
})();
