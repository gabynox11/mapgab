"use strict";
// Onglet Bibliothèque : WinOLS et ECM Titanium trouvés sur le PC ou en machine virtuelle, rôle de chaque VM.
(function () {
  if (window.MAPGAB_MOBILE) return;                         // ces logiciels n'existent que sur un PC
  const liste = document.getElementById("logicielsListe"), btn = document.getElementById("btnLogiciels");
  if (!liste) return;
  const ligne = (icone, texte, detail) => {
    const d = document.createElement("div");
    d.textContent = `${icone} ${texte}`;
    if (detail) { const s = document.createElement("span"); s.className = "petit"; s.style.opacity = ".7"; s.dataset.noI18n = ""; s.textContent = " — " + detail; d.append(s); }
    return d;
  };
  const ROLES = [["", "rôle d'après son nom"], ["winols", "VM WinOLS"], ["ecm", "VM ECM Titanium"], ["aucun", "ni l'un ni l'autre"]];
  function ligneVm(v) {
    const d = document.createElement("div");
    d.style.margin = "4px 0";
    const t = document.createElement("span");
    t.textContent = `🖥️ « ${v.nom || "?"} » (${v.type === "vmware" ? "VMware" : "VirtualBox"}${v.os ? ", " + v.os : ""}) `;
    const sel = document.createElement("select");
    ROLES.forEach(([val, lib]) => { const o = document.createElement("option"); o.value = val; o.textContent = lib; sel.append(o); });
    sel.value = v.choix || "";
    if (!v.choix && v.role) sel.options[0].textContent = `rôle d'après son nom : ${v.role === "winols" ? "WinOLS" : "ECM Titanium"}`;
    sel.onchange = async () => {
      sel.disabled = true;
      try {
        const r = await fetch("/api/logiciels/role", {method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({fichier: v.fichier || v.id, role: sel.value})});
        afficher(await r.json());
      } catch (e) { sel.disabled = false; }
    };
    d.append(t, sel);
    if (v.pilotage) {
      const p = document.createElement("div");
      p.className = "petit"; p.style.marginLeft = "1.6em";
      p.textContent = v.pilotage === "automatique" ? "✔ pilotage automatique prêt (démarrage, dossier partagé, mise en veille)" : "⚠ " + v.pilotage;
      d.append(p);
    }
    if (v.type === "virtualbox" && v.role && v.pilotage === "automatique") {
      const b = document.createElement("button"), res = document.createElement("div");
      b.className = "btn discret"; b.textContent = "Tester le pilotage"; b.style.marginLeft = "1.6em";
      res.className = "petit"; res.style.marginLeft = "1.6em";
      b.onclick = async () => {
        b.disabled = true; res.textContent = "Démarrage de la VM sans fenêtre et essai (1 à 2 min)…";
        try {
          const r = await (await fetch("/api/logiciels/tester", {method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({fichier: v.fichier || v.id})})).json();
          res.textContent = (r.ok ? "✔ " : "⚠ ") + (r.message || "");
          if (r.image) { const im = document.createElement("img"); im.src = "data:image/png;base64," + r.image; im.style.cssText = "display:block;max-width:100%;margin-top:4px;border:1px solid var(--bord,#444)"; res.append(im); }
        } catch (e) { res.textContent = "Test impossible"; }
        b.disabled = false;
      };
      d.append(b, res);
    }
    const f = document.createElement("div");
    f.className = "petit"; f.style.opacity = ".6"; f.style.marginLeft = "1.6em"; f.dataset.noI18n = ""; f.textContent = v.fichier || "";
    d.append(f);
    return d;
  }
  function afficher(r) {
    liste.innerHTML = "";
    (r.winols || []).forEach(w => liste.append(ligne("🟢", `WinOLS ${w.edition} sur ce PC`, w.exe)));
    (r.ecm || []).forEach(e => liste.append(ligne("🟢", "ECM Titanium sur ce PC (pilotage automatique : seulement en VM pour l'instant)", e.exe)));
    const vms = (r.vms || []).slice().sort((a, b) => (b.role ? 1 : 0) - (a.role ? 1 : 0));
    vms.forEach(v => liste.append(ligneVm(v)));
    if (!liste.children.length) liste.append(ligne("—", "Ni WinOLS ni ECM Titanium trouvés pour l'instant"));
    (r.reglages || []).forEach(t => liste.append(ligne("✔", "Réglé tout seul : " + t)));
    if (r.date) liste.append(ligne("🕑", "Dernière recherche : " + r.date));
  }
  fetch("/api/logiciels").then(x => x.json()).then(afficher).catch(() => {});
  btn.onclick = async () => {
    btn.disabled = true; liste.textContent = "Recherche sur tous les disques (jusqu'à 30 s)…";
    try { afficher(await (await fetch("/api/logiciels/chercher", {method: "POST"})).json()); } catch (e) { liste.textContent = "Recherche impossible"; }
    btn.disabled = false;
  };
})();
