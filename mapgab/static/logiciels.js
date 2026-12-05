"use strict";
// Onglet Bibliothèque : WinOLS et ECM Titanium trouvés sur le PC ou en machine virtuelle.
(function () {
  const liste = document.getElementById("logicielsListe"), btn = document.getElementById("btnLogiciels");
  if (!liste) return;
  const ligne = (icone, texte, detail) => {
    const d = document.createElement("div");
    d.textContent = `${icone} ${texte}`;
    if (detail) { const s = document.createElement("span"); s.className = "petit"; s.style.opacity = ".7"; s.dataset.noI18n = ""; s.textContent = " — " + detail; d.append(s); }
    return d;
  };
  function afficher(r) {
    liste.innerHTML = "";
    (r.winols || []).forEach(w => liste.append(ligne("🟢", `WinOLS ${w.edition} sur ce PC`, w.exe)));
    (r.ecm || []).forEach(e => liste.append(ligne("🟢", "ECM Titanium sur ce PC (pilotage automatique : seulement en VM pour l'instant)", e.exe)));
    (r.vms || []).filter(v => v.role).forEach(v => liste.append(ligne("🖥️",
      `VM ${v.role === "winols" ? "WinOLS" : "ECM Titanium"} « ${v.nom || "?"} » (${v.type === "vmware" ? "VMware" : "VirtualBox"})`, v.fichier)));
    const autres = (r.vms || []).filter(v => !v.role).length;
    if (autres) liste.append(ligne("·", `${autres} autre(s) machine(s) virtuelle(s) sans WinOLS ni ECM dans le nom`));
    if (!liste.children.length) liste.append(ligne("—", "Ni WinOLS ni ECM Titanium trouvés pour l'instant"));
    (r.reglages || []).forEach(t => liste.append(ligne("✔", "Réglé tout seul : " + t)));
    if (r.date) liste.append(ligne("🕑", "Dernière recherche : " + r.date));
  }
  fetch("/api/logiciels").then(x => x.json()).then(afficher).catch(() => {});
  btn.onclick = async () => {
    btn.disabled = true; liste.textContent = "Recherche…";
    try { afficher(await (await fetch("/api/logiciels/chercher", {method: "POST"})).json()); } catch (e) { liste.textContent = "Recherche impossible"; }
    btn.disabled = false;
  };
})();
