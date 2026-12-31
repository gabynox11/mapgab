"use strict";
// Lien PC ↔ téléphone, et adaptation de l'écran quand MapGab tourne dans le téléphone.
(async function () {
  const q = s => document.querySelector(s), ech = t => String(t).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const lire = async (u, corps) => {
    const r = await fetch(u, corps === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(corps)});
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || "MapGab ne répond pas");
    return j;
  };
  let e;
  try { e = await lire("/api/mobile"); } catch (x) { return; }
  const tel = e.role === "telephone";

  // ---------- bouton du haut ----------
  const b = document.createElement("button");
  b.className = "btn discret"; b.id = "btnMobile";
  q(".droite").prepend(b);
  const bouton = () => {
    const p = e.associes.find(a => a.present);
    b.innerHTML = `<span class="mob-pastille ${p ? "oui" : ""}"></span>${tel ? "PC" : "📱 Téléphone"}${!tel && e.voiture ? " · voiture en direct" : ""}`;
    if (tel && e.avis) b.innerHTML += ` <span class="badge">mise à jour</span>`;
    if (!tel && e.a_preparer) b.innerHTML += ` <span class="badge">${ech(e.a_preparer)} à préparer</span>`;
    b.title = p ? `${p.nom} : relié, les échanges se font tout seuls` : tel ? "Lien avec MapGab PC" : "Lien avec MapGab mobile";
  };
  bouton();

  // ---------- fenêtre ----------
  let f = null;
  const fermer = () => { if (f) f.remove(); f = null; if (!tel) { lire("/api/mobile/qr/fermer", {}).catch(() => {}); lire("/api/mobile/apk/fermer", {}).catch(() => {}); } };
  const feuille = html => {
    if (!f) { f = document.createElement("div"); f.className = "mob-feuille"; f.onclick = x => { if (x.target === f) fermer(); }; document.body.appendChild(f); }
    f.innerHTML = `<div>${html}<div class="ligne-form" style="justify-content:flex-end;margin:16px 0 0"><button class="btn discret" data-fermer>Fermer</button></div></div>`;
    f.querySelector("[data-fermer]").onclick = fermer;
    return f.firstElementChild;
  };
  const liste = () => e.associes.map(a => `<div class="ligne-form" style="justify-content:space-between;margin:6px 0">
      <span><span class="mob-pastille ${a.present ? "oui" : ""}"></span><b>${ech(a.nom)}</b> <span class="petit">${a.present ? "relié" : "absent du réseau"} · associé le ${ech(a.date)}</span></span>
      <button class="btn discret" data-oublier="${ech(a.id)}">Oublier</button></div>`).join("");
  const brancherOubli = d => d.querySelectorAll("[data-oublier]").forEach(x => x.onclick = async () => {
    if (x.dataset.sur !== "1") { x.dataset.sur = "1"; x.textContent = "Confirmer"; return; }
    e = await lire("/api/mobile/oublier", {id: x.dataset.oublier}); bouton(); ouvrir();
  });
  const qr = texte => { const k = qrcode(0, "M"); k.addData(texte); k.make(); return k.createSvgTag({cellSize: 5, margin: 14, scalable: true}); };
  let saisie = false;                                       // téléphone sans caméra : code à taper
  function ouvrir() {
    if (tel) {
      const d = feuille(`<h3>Lien avec le PC</h3>${liste()}
        ${e.scanne ? `<p><b>QR code lu.</b> Le PC se relie, quelques secondes…</p>` : `
        <p class="petit">Sur le PC, ouvre MapGab et clique sur « 📱 Téléphone » : un QR code s'affiche. Une seule fois suffit, ensuite les deux
        se retrouvent tout seuls dès qu'ils sont sur le même réseau.</p>
        <button class="btn principal" id="mobScan" style="width:100%;margin-top:6px;padding:12px">Scanner le QR code du PC</button>
        <p class="petit" id="mobScanMsg"></p>`}
        ${e.code && !e.scanne ? `<p class="petit">Sur le PC, touche « Sans caméra » et tape ce code :</p><div class="mob-code" data-no-i18n>${ech(e.code)}</div>`
        : e.scanne ? "" : `<button class="btn discret" id="mobCode">Sans caméra : utiliser un code</button>`}
        ${e.avis ? `<div class="alerte attention" style="margin-top:12px"><b></b><span>Une mise à jour attend ton accord. Rien ne se lance sans toi. <button class="btn principal" id="mobVoirMaj">Voir</button></span></div>` : ""}
        ${e.maj && e.maj.erreur ? `<p class="petit" style="color:var(--attention)">${ech(e.maj.erreur)}</p>` : ""}
        <div id="mobMemEtat" style="margin-top:14px"></div>
        <div id="mobDroits" style="margin-top:14px">${e.droits && e.droits.notifications === false ? `<div class="alerte attention"><b></b><span>Les notifications de MapGab sont coupées :
          tu ne sauras pas quand une mise à jour est finie. <button class="btn principal" data-aller="notifications">Les autoriser</button></span></div>` : ""}
        ${e.droits && e.droits.rouvrir === false ? `<div class="alerte"><b></b><span>MapGab peut se rouvrir tout seul après une mise à jour, si tu l'autorises à « s'afficher par-dessus
          les autres applis ». Il ne s'en sert que pour ça. <button class="btn" data-aller="rouvrir">Autoriser</button></span></div>` : ""}</div>
        <p class="petit" style="margin-top:16px">Logs et cartos passent directement de l'un à l'autre, chiffrés, sans Internet. MapGab mobile ${ech(e.version || "")}${e.code_date ? `, code du ${ech(e.code_date.slice(8, 10) + "/" + e.code_date.slice(5, 7) + " à " + e.code_date.slice(11, 16))}` : ""}</p>`);
      const c = d.querySelector("#mobCode"), z = d.querySelector("#mobScan");
      if (c) c.onclick = async () => { e = await lire("/api/mobile/code", {}); ouvrir(); };
      if (z) z.onclick = () => { location.href = "mapgab:scanner"; };
      const mm = d.querySelector("#mobMemEtat");
      const dire = () => {
        const h = memoireLigne(); if (mm._h === h) return;
        mm.innerHTML = mm._h = h;
        const o = mm.querySelector("#mobMemOui"), n = mm.querySelector("#mobMemNon");
        if (o) o.onclick = async () => { o.disabled = true; const r = await memoireGeste("recevoir"); if (r) mm.querySelector("p").textContent = r; else dire(); };
        if (n) n.onclick = async () => { if (!confirm("Effacer du téléphone ce que ton PC a appris ? Tes cartos, logs et profils restent.")) return;
          n.disabled = true; n.textContent = "Effacement…"; await memoireGeste("effacer"); dire(); };
      };
      dire();
      const suiviMem = setInterval(() => mm.isConnected ? dire() : clearInterval(suiviMem), 1000);
      const v = d.querySelector("#mobVoirMaj");
      if (v) v.onclick = () => { fermer(); e.avis.plus_tard = false; avis(true); forcer = e.avis.id; };
      d.querySelectorAll("[data-aller]").forEach(x => x.onclick = () => { location.href = "mapgab:" + x.dataset.aller; });
      brancherOubli(d);
    } else {
      const d = feuille(`<h3>MapGab sur ton téléphone</h3>${liste()}
        ${e.travail ? `<p class="petit">Échange en cours : ${ech(e.travail)}</p>` : e.derniere ? `<p class="petit">Dernier échange : ${ech(e.derniere)}</p>` : ""}
        <div class="onglets mob-onglets"><button data-etape="1">1. Installer</button><button data-etape="2">2. Relier</button></div>
        <div class="mob-etapes">
          <div data-bloc="1"><h4>Installer MapGab sur le téléphone</h4><div id="mobApk" class="petit">…</div></div>
          <div data-bloc="2"><h4>Relier le téléphone à ce PC</h4><div class="mob-qr" id="mobQr" data-no-i18n></div>
            <p class="petit">Ouvre MapGab sur le téléphone, touche « Scanner le QR code du PC » (bouton « PC » en haut) et vise ce code. Une seule fois suffit.</p></div>
        </div>
        <p class="petit" id="mobMsg" style="font-weight:600"></p>
        <div id="mobSans">${saisie ? `<div class="ligne-form"><input id="mobSaisie" data-no-i18n placeholder="XXXX-XXXX-XXXX" maxlength="16" autocomplete="off" spellcheck="false"
          style="text-transform:uppercase;letter-spacing:2px;width:200px"><button class="btn principal" id="mobAssocier">Relier</button></div>`
          : `<button class="btn discret" id="mobTaper">Sans caméra : taper un code</button>`}</div>`);
      // un seul QR code visible à la fois : le téléphone ne peut pas lire le mauvais
      const etape = n => { d.querySelectorAll("[data-bloc]").forEach(x => x.hidden = x.dataset.bloc !== String(n));
        d.querySelectorAll("[data-etape]").forEach(x => x.classList.toggle("actif", x.dataset.etape === String(n))); d.querySelector("#mobSans").hidden = n === 1; };
      d.querySelectorAll("[data-etape]").forEach(x => x.onclick = () => etape(+x.dataset.etape));
      etape(saisie || e.associes.length ? 2 : 1);
      const lien = () => lire("/api/mobile/qr", {}).then(r => { const z = d.querySelector("#mobQr"); if (z) z.innerHTML = qr(r.texte); }).catch(() => {});
      lien();
      const neuf = setInterval(() => d.isConnected && d.querySelector("#mobQr") ? lien() : clearInterval(neuf), 540000);      // valable 10 min : renouvelé avant
      const taper = d.querySelector("#mobTaper"), z = d.querySelector("#mobAssocier");
      if (taper) taper.onclick = () => { saisie = true; ouvrir(); saisie = false; };
      if (z) {
        const go = async () => {
          const m = d.querySelector("#mobMsg");
          z.disabled = true; m.textContent = "Recherche du téléphone sur le réseau…";
          try { await lire("/api/mobile/associer", {code: d.querySelector("#mobSaisie").value}); e = await lire("/api/mobile"); bouton(); relie(); }
          catch (x) { m.textContent = x.message; z.disabled = false; }
        };
        z.onclick = go;
        d.querySelector("#mobSaisie").onkeydown = x => { if (x.key === "Enter") go(); };
      }
      lire("/api/mobile/apk").then(r => {
        const a = d.querySelector("#mobApk");
        if (r.a_signer) {
          a.innerHTML = `<p>La version ${ech(r.a_signer)} est prête. Il reste à la signer, une fois, sur ce PC.</p>
            <button class="btn principal" id="mobPrep">Préparer MapGab mobile</button><p id="mobPrepMsg"></p>`;
          a.querySelector("#mobPrep").onclick = async x => {
            const m = a.querySelector("#mobPrepMsg"); x.target.disabled = true; m.textContent = "Signature en cours, une dizaine de secondes…";
            try { await lire("/api/mobile/apk/preparer", {}); ouvrir(); } catch (y) { m.textContent = y.message; x.target.disabled = false; }
          };
          return;
        }
        if (r.local) {
          a.innerHTML = `<div class="mob-qr" id="mobDon" data-no-i18n></div>
            <p>Téléphone sur le même réseau que ce PC : scanne avec l'appareil photo, le téléchargement démarre.</p><p id="mobDonMsg" style="font-weight:600"></p>`;
          const m = a.querySelector("#mobDonMsg");
          lire("/api/mobile/apk/donner", {}).then(k => {
            a.querySelector("#mobDon").innerHTML = qr(k.adresse);
            m.textContent = "Si Windows demande d'autoriser Python sur le réseau, accepte.";
            const suivi = setInterval(async () => {
              if (!document.body.contains(m)) { clearInterval(suivi); return; }
              const t = {ouvert: "Téléphone trouvé…", envoi: "Envoi de l'appli au téléphone…", recu: "✔ Appli reçue. Installe-la."};
              try {
                const v = await lire("/api/mobile/apk"); if (t[v.etape]) m.textContent = t[v.etape];
                if (v.etape === "recu") { clearInterval(suivi); setTimeout(() => { if (document.body.contains(m)) { etape(2); d.querySelector("#mobMsg").textContent = "✔ Appli reçue : installe-la, ouvre-la, puis scanne ce code avec elle."; } }, 1500); }
              } catch (y) {}
            }, 1000);
          }).catch(y => { m.textContent = y.message; });
          return;
        }
        if (!r.version) { a.textContent = "MapGab mobile n'est pas encore publié : le QR code de téléchargement apparaîtra ici."; return; }
        a.innerHTML = `<div class="mob-qr"><img src="/static/mobile_qr.svg" alt="QR code de téléchargement"></div>
          <p>Scanne avec l'appareil photo du téléphone : le téléchargement démarre, puis ouvre le fichier.</p>
          <button class="btn discret" id="mobTel">Télécharger sur ce PC (${ech(r.version)})</button><p id="mobTelMsg" style="margin:8px 0 0"></p>`;
        a.querySelector("#mobTel").onclick = async x => {
          const m = a.querySelector("#mobTelMsg"); x.target.disabled = true; m.textContent = "Téléchargement et contrôle…";
          try { const k = await lire("/api/mobile/apk", {}); m.textContent = `${k.fichier} est dans Téléchargements, contrôlée.`; }
          catch (y) { m.textContent = y.message; }
          x.target.disabled = false;
        };
      }).catch(() => {});
      brancherOubli(d);
    }
  }
  // liaison réussie : dit clairement, puis la fenêtre se ferme toute seule
  function relie() {
    const n = e.associes[e.associes.length - 1];
    feuille(`<div style="text-align:center;padding:14px 0"><div style="font-size:46px;color:var(--ok);line-height:1.2">✔</div><h3>${ech(n ? n.nom : "")} est relié</h3>
      <p class="petit">Cartos, logs et historique se partagent maintenant tout seuls, dès que les deux sont ouverts sur le même réseau.</p></div>`);
    const moi = f;
    setTimeout(() => { if (f === moi) fermer(); }, 5000);
  }
  window.mobileScan = async texte => {
    if (!texte) return;                                     // scan annulé
    try { e = await lire("/api/mobile/scan", {texte}); ouvrir(); }
    catch (x) { ouvrir(); const m = f.querySelector("#mobScanMsg"); if (m) m.textContent = x.message; }
  };

  // ---------- mise à jour prête : prévenir, puis attendre l'accord ----------
  // ---------- bibliothèque du PC : proposer, puis attendre l'accord ----------
  const go = n => (n / 1e9).toFixed(1).replace(".", ",") + " Go";
  const memoireVaut = () => e.memoire && e.memoire.octets;
  async function memoireGeste(g) {
    try { await lire("/api/mobile/memoire/" + g, {}); e = await lire("/api/mobile"); return ""; } catch (x) { return x.message; }
  }
  function memoire() {
    const m = e.memoire, z = q("#mobMem");
    if (!memoireVaut() || m.accord !== null || m.plus_tard || (e.avis && !e.avis.plus_tard) || f) { if (z) z.remove(); return; }
    if (z) return;
    const d = document.createElement("div"); d.id = "mobMem"; d.className = "mob-carte";
    d.innerHTML = `<div><b>Recevoir la bibliothèque de ton PC ?</b><br><span>MapGab mobile connaîtra tout ce que ton PC a appris, même sans lui.
      Place prise sur le téléphone : environ ${go(m.octets)} (${go(m.libre)} libres). L'envoi passe par ton réseau et dure quelques minutes.</span></div>
      <div class="mob-avis-btn"><button class="btn principal" data-oui>Recevoir</button><button class="btn discret" data-non>Plus tard</button></div>`;
    d.querySelector("[data-oui]").onclick = async x => { x.target.disabled = true; const r = await memoireGeste("recevoir");
      if (r) { d.querySelector("span").textContent = r; x.target.disabled = false; } else d.remove(); };
    d.querySelector("[data-non]").onclick = async () => { e.memoire.plus_tard = true; d.remove(); await memoireGeste("plus_tard"); };
    document.body.appendChild(d);
  }
  function memoireLigne() {
    const m = e.memoire; if (!memoireVaut()) return "";
    const pc = m.total ? Math.floor(m.fait / m.total * 100) : 0;
    const t = m.erreur ? ech(m.erreur) : m.en_cours ? `Réception : ${pc} %. Tu peux continuer à utiliser MapGab.`
      : m.complet ? `${m.fichiers.toLocaleString("fr-FR")} fichiers appris par ton PC, à jour au ${ech(m.date)}.`
      : m.accord ? "En attente du PC : la réception reprendra où elle s'était arrêtée." : `Pas sur ce téléphone (environ ${go(m.octets)}, ${go(m.libre)} libres).`;
    return `<b>Bibliothèque du PC</b><p class="petit" style="margin:4px 0 8px">${t}</p>` + (m.en_cours ? `<div class="bp grande"><i style="width:${pc}%"></i></div>` : "")
      + (m.accord ? (m.en_cours ? "" : `<button class="btn discret" id="mobMemNon">Effacer pour rendre la place</button>`) : `<button class="btn principal" id="mobMemOui">Recevoir</button>`);
  }

  const garde = () => e.maj.garde ? `<p class="petit">✔ Ton travail est enregistré : ${ech(e.maj.garde)}</p>` : "";
  let forcer = "";                                         // « Voir » touché après un « Plus tard »
  function avis(force) {
    let z = q("#mobAvis");
    const a = e.avis;
    if (!a || e.maj.etape || (a.plus_tard && !force && forcer !== a.id)) { if (z) z.remove(); return; }
    const cle = JSON.stringify([a.id, a.modifs, a.log, a.voiture, a.travail]);
    if (z && z.dataset.cle === cle) return;
    if (z) z.remove();
    z = document.createElement("div"); z.id = "mobAvis"; z.dataset.cle = cle;
    const avant = [a.log ? "le log en cours sera arrêté et gardé" : "", a.modifs ? "ta carto modifiée sera enregistrée" : "", a.voiture ? "la voiture sera déconnectée" : ""].filter(Boolean);
    z.innerHTML = `<div><b>Mise à jour de MapGab prête</b><br><span>${a.genre === "appli" ? `Nouvelle version ${ech(a.version)}.` : `Version du ${ech(a.version)}. MapGab redémarre en quelques secondes.`}
      ${a.travail ? `Attends la fin de « ${ech(a.travail)} ».` : avant.length ? "Avant : " + avant.join(", ") + "." : ""}</span></div>
      <div class="mob-avis-btn"><button class="btn principal" data-oui ${a.travail ? "disabled" : ""}>${a.modifs ? "Enregistrer et mettre à jour" : a.log ? "Arrêter le log et mettre à jour" : "Mettre à jour"}</button>
      <button class="btn discret" data-non>Plus tard</button></div>`;
    z.querySelector("[data-oui]").onclick = async x => {
      x.target.disabled = true;
      try { await lire("/api/mobile/maj/lancer", {}); e = await lire("/api/mobile"); z.remove(); fermer(); }
      catch (y) { z.querySelector("span").textContent = y.message; x.target.disabled = false; }
    };
    z.querySelector("[data-non]").onclick = async () => { z.remove(); forcer = ""; e.avis.plus_tard = true; await lire("/api/mobile/maj/plus_tard", {}); bouton(); };
    document.body.appendChild(z);
  }

  // ---------- l'autre appareil travaille sur une carto : l'ouvrir ici aussi ----------
  let refusee = "";
  const proposer = async () => {
    let z = q("#mobCarto");
    const c = e.carto_autre;
    if (!c || c === refusee) { if (z) z.remove(); return; }
    let l; try { l = await lire("/api/etat"); } catch (x) { return; }
    if (l.ouvert === c || !l.fichiers.includes(c)) { if (z) z.remove(); return; }
    if (z && z.dataset.c === c) return;
    if (z) z.remove();
    z = document.createElement("div"); z.id = "mobCarto"; z.className = "alerte"; z.dataset.c = c;
    z.innerHTML = `<b></b><span>Ouverte sur ${tel ? "le PC" : "le téléphone"} : <b data-no-i18n>${ech(c)}</b>
      <button class="btn principal">Ouvrir ici</button> <button class="btn discret">Non merci</button></span>`;
    const [o, n] = z.querySelectorAll("button");
    o.onclick = () => { z.remove(); if (l.modifs && !confirm("Des modifications ne sont pas enregistrées ici. Ouvrir quand même ?")) { refusee = c; return; } ouvrirCarto(c); };
    n.onclick = () => { refusee = c; z.remove(); };
    q("#v-accueil").prepend(z);
  };
  const ouvrirCarto = c => { const s = q("#selFichier"); if (![...s.options].some(o => o.value === c)) s.add(new Option(c, c)); s.value = c; s.dispatchEvent(new Event("change")); };

  b.onclick = ouvrir;
  if (tel) avis();                                         // une mise à jour attend depuis la dernière fois
  setInterval(async () => {
    if (document.hidden) return;
    const avant = JSON.stringify([e.associes.map(a => [a.id, a.present]), e.code, e.scanne, e.droits]), n = e.associes.length, voiture = e.voiture;
    try { e = await lire("/api/mobile"); } catch (x) { return; }
    bouton();
    if (tel) { avis(); memoire(); }
    if (tel && e.maj && e.maj.etape === "installation" && !q("#mobMajEcran")) {
      feuille(`<div id="mobMajEcran" style="text-align:center;padding:14px 0"><h3>Mise à jour ${ech(e.maj.version)}</h3>
        <p>Android va s'ouvrir : touche « <b>Mettre à jour</b> », puis « <b>Ouvrir</b> » quand c'est fini.</p>${garde()}</div>`);
      return;
    }
    if (tel && e.maj && e.maj.etape === "redemarrage" && !q("#mobMajEcran")) {
      feuille(`<div id="mobMajEcran" style="text-align:center;padding:14px 0"><h3>Mise à jour en cours</h3><p>MapGab redémarre, quelques secondes…</p>${garde()}</div>`);
      return;
    }
    if (f && e.associes.length > n) relie();
    else if (f && tel && JSON.stringify([e.associes.map(a => [a.id, a.present]), e.code, e.scanne, e.droits]) !== avant && !f.querySelector("[data-sur]")) ouvrir();
    if (!tel && e.voiture !== voiture && window.rafraichirDiag) window.rafraichirDiag();     // le téléphone vient de se relier à la voiture
    proposer();
  }, 1500);
  if (!tel) return;

  let vu = false; try { vu = !!sessionStorage.mapgab_lien; sessionStorage.mapgab_lien = 1; } catch (x) {}
  if (!e.associes.length && !vu) ouvrir();                   // à l'ouverture, une fois : proposer tout de suite de relier le PC

  // ---------- écran du téléphone ----------
  document.body.classList.add("mobile");
  const nav = q("nav"), principaux = ["accueil", "diag", "stage", "ethanol"];
  nav.querySelectorAll("button[data-vue]").forEach(x => { if (!principaux.includes(x.dataset.vue)) x.classList.add("mob-cache"); });
  nav.querySelector('[data-vue="ia"]').remove();              // la discussion avec l'assistant est sur le PC ; l'IA qui règle les cartos reste ici
  const plus = document.createElement("button");
  plus.innerHTML = "<i>⋯</i>Plus"; plus.className = "mob-plus";
  plus.onclick = ev => { ev.stopPropagation(); nav.classList.toggle("plus"); };
  nav.querySelector('[data-vue="diag"]').after(nav.querySelector('[data-vue="stage"]'), nav.querySelector('[data-vue="ethanol"]'), plus);
  nav.addEventListener("click", x => { if (x.target.closest("button[data-vue]")) nav.classList.remove("plus"); });
  document.addEventListener("click", x => { if (!x.target.closest("nav")) nav.classList.remove("plus"); });
  window.mobileRetour = () => {
    if (f) { fermer(); return true; }
    if (document.body.classList.contains("mob-journal")) { document.body.classList.remove("mob-journal"); return true; }
    if (nav.classList.contains("plus")) { nav.classList.remove("plus"); return true; }
    if (!nav.querySelector('[data-vue="accueil"]').classList.contains("actif")) { nav.querySelector('[data-vue="accueil"]').click(); return true; }
    return false;
  };
  q("#zoneDepot").textContent = "Touche ici pour choisir un fichier calculateur (.bin, .ori, .hex, .s19…) ou une définition";
  q("#zoneDepot").onclick = () => q("#inpImport").click();
  document.querySelectorAll('input[type="file"]').forEach(x => x.removeAttribute("accept"));      // Android ne connaît pas ces types de fichiers

  // journal de MapGab, en plein écran
  const jr = document.createElement("button");
  jr.innerHTML = "<i>☰</i>Journal"; jr.className = "mob-cache";
  jr.onclick = ev => { ev.stopPropagation(); nav.classList.remove("plus"); document.body.classList.toggle("mob-journal"); };
  nav.appendChild(jr);
  nav.addEventListener("click", x => { if (x.target.closest("button[data-vue]")) document.body.classList.remove("mob-journal"); });

  // ---------- adaptateur OBD ----------
  q("#dPort").closest("label").classList.add("mob-port"); q("#dRafr").classList.add("mob-port");       // remplacés par la liste ci-dessous
  const aide = q("#d-connexion .aide");
  aide.innerHTML = `Branche l'adaptateur sur la prise OBD, contact mis, puis touche « Chercher mon adaptateur ». MapGab accepte le Bluetooth, le Bluetooth
    basse consommation, le Wi-Fi et les câbles USB. Ferme les autres applis de diagnostic. MapGab est en <b>lecture seule</b> :
    il ne peut que lire et effacer les défauts, jamais écrire dans le calculateur.`;
  const ch = document.createElement("div");
  ch.className = "mob-liste";
  ch.innerHTML = `<div class="btn principal" role="button" id="mobChercher" style="text-align:center;padding:12px">Chercher mon adaptateur</div><p class="petit" id="mobChMsg"></p><div id="mobTrouves"></div>`;
  aide.after(ch);
  const montrer = l => {
    q("#mobTrouves").innerHTML = l.map((p, i) => { const [n, t] = p.description.split(" — "); return `<button data-i="${i}"><b>${ech(n)}</b><span>${ech(t || "")}${p.derniere ? "<br>dernier utilisé" : ""}</span></button>`; }).join("");
    q("#mobTrouves").querySelectorAll("button").forEach(x => x.onclick = () => {
      const p = l[+x.dataset.i], s = q("#dPort");
      if (![...s.options].some(o => o.value === p.port)) s.add(new Option(p.description, p.port));
      s.value = p.port; s.dispatchEvent(new Event("change")); q("#dConnecter").click();
      q("#mobChMsg").textContent = `Connexion à ${p.description.split(" — ")[0]}…`;
    });
  };
  let cherche = false;
  q("#mobChercher").onclick = async () => {
    if (cherche) return;
    cherche = true; q("#mobChMsg").textContent = "Recherche… 8 secondes";
    try {
      const r = await lire("/api/mobile/adaptateurs", {});
      montrer(r.ports);
      q("#mobChMsg").textContent = r.probleme || (r.ports.length ? "Touche ton adaptateur :" : "Aucun adaptateur trouvé. Vérifie qu'il est allumé (contact mis). En Wi-Fi, relie d'abord le téléphone au réseau de l'adaptateur ; en câble, branche-le au téléphone.");
    } catch (x) { q("#mobChMsg").textContent = x.message; }
    cherche = false;
  };
  try { const r = await lire("/api/diag/ports"); montrer(r.ports); } catch (x) {}
})();
