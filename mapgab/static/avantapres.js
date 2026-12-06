"use strict";
// Onglet Stage : « Avant / après » — ce que le stage (ou toute modification) a changé : puissance et couple au banc,
// puis chaque carte modifiée (profil pleine charge avant / après et écart en % cellule par cellule).
(function () {
  const bloc = document.getElementById("avantApresBloc"), liste = document.getElementById("avantApresListe"),
        resume = document.getElementById("avantApresResume");
  if (!bloc || typeof Plotly === "undefined") return;
  const C = (typeof COUL !== "undefined") ? COUL : {texte: "#ddd", bord: "#345"};
  const L = (typeof LAYOUT !== "undefined") ? LAYOUT : {};
  const CF = (typeof CFG !== "undefined") ? CFG : {displaylogo: false, responsive: true};
  const t = s => (window.I18N ? I18N.t(s) : s);
  let signature = "";

  function graphe(id, traces, titre, xt, yt) {
    Plotly.react(id, traces, {...L, height: 260, margin: {l: 52, r: 16, t: 34, b: 44},
      title: {...(L.title || {}), text: t(titre)}, xaxis: {...(L.xaxis || {}), title: t(xt)},
      yaxis: {...(L.yaxis || {}), title: t(yt)}, legend: {orientation: "h", y: -0.28, x: 0}}, CF);
  }

  function carte(c, i) {
    const d = document.createElement("div");
    d.className = "carte-panneau";
    const h = document.createElement("div");
    h.className = "titre-carte";
    const titre = document.createElement("h3");
    titre.textContent = c.role || c.nom;
    const puce = document.createElement("span");
    puce.className = "puce";
    puce.textContent = `${c.cellules} cellules · ${c.ecart_moyen_pct > 0 ? "+" : ""}${c.ecart_moyen_pct} % en moyenne`;
    h.append(titre, puce);
    const sous = document.createElement("div");
    sous.className = "petit";
    sous.dataset.noI18n = "";
    sous.textContent = `${c.nom} · ${c.offset}${c.unite ? " · " + c.unite : ""}`;
    const g = document.createElement("div");
    g.className = "grille2";
    const g1 = document.createElement("div"), g2 = document.createElement("div");
    g1.id = `aa_p${i}`; g2.id = `aa_d${i}`;
    g.append(g1, g2);
    d.append(h, sous, g);
    liste.append(d);
    const x = c.axe_x.length === c.profil_avant.length ? c.axe_x : c.profil_avant.map((_, k) => k);
    graphe(g1.id, [
      {x, y: c.profil_avant, name: "Avant (origine)", mode: "lines+markers", line: {color: "#8a94a6"}},
      {x, y: c.profil_apres, name: "Après", mode: "lines+markers", line: {color: "#4fc3f7", width: 3}}],
      c.avant.length > 1 ? "Pleine charge, le long de l'axe X" : "Courbe", "Axe X", c.unite || "Valeur");
    if (c.avant.length > 1) {
      const bascule = document.createElement("button");
      bascule.className = "btn discret";
      bascule.textContent = "Vue 2D";
      h.append(bascule);
      let vue3d = true;
      const dessiner = () => {
        const commun = {...L, height: 320, margin: {l: 0, r: 0, t: 34, b: 0},
                        title: {...(L.title || {}), text: t("Écart cellule par cellule (%)")}};
        const echelle = [[0, "#2e7dd7"], [0.5, "#d9dee8"], [1, "#ff7043"]];
        const lim = Math.max(1, ...c.ecart_pct.flat().map(Math.abs));
        if (vue3d) {
          Plotly.react(g2.id, [{type: "surface", z: c.ecart_pct, x: c.axe_x, y: c.axe_y, colorscale: echelle,
            cmin: -lim, cmax: lim, colorbar: {title: "%", thickness: 10, len: 0.7},
            contours: {z: {show: true, usecolormap: true, project: {z: true}, width: 1}},
            hovertemplate: "X %{x}<br>Y %{y}<br>%{z:+.1f} %<extra></extra>"}],
            {...commun, scene: {xaxis: {title: t("Axe X"), color: C.texte, gridcolor: C.bord},
                                yaxis: {title: t("Axe Y"), color: C.texte, gridcolor: C.bord},
                                zaxis: {title: "%", color: C.texte, gridcolor: C.bord},
                                camera: {eye: {x: 1.55, y: -1.55, z: 0.95}}, aspectmode: "manual",
                                aspectratio: {x: 1.25, y: 1, z: 0.6}}}, CF);
        } else {
          Plotly.react(g2.id, [{type: "heatmap", z: c.ecart_pct, x: c.axe_x.map(String), y: c.axe_y.map(String),
            colorscale: echelle, zmin: -lim, zmax: lim, colorbar: {title: "%", thickness: 10},
            hovertemplate: "%{z:+.1f} %<extra></extra>"}],
            {...commun, margin: {l: 52, r: 16, t: 34, b: 44},
             xaxis: {...(L.xaxis || {}), type: "category", title: t("Axe X")},
             yaxis: {...(L.yaxis || {}), type: "category", title: t("Axe Y")}}, CF);
        }
        bascule.textContent = vue3d ? "Vue 2D" : "Vue 3D";
      };
      bascule.onclick = () => { vue3d = !vue3d; Plotly.purge(g2.id); dessiner(); };
      dessiner();
    } else {
      graphe(g2.id, [{x, y: c.ecart_pct[0], type: "bar", name: "Écart %", marker: {color: "#ff7043"}}],
        "Écart point par point (%)", "Axe X", "%");
    }
  }

  async function maj(force) {
    if (!bloc.closest(".vue")?.classList.contains("actif") && !force) return;
    let r;
    try { r = await (await fetch("/api/avant_apres")).json(); } catch (e) { return; }
    const sig = JSON.stringify([r.total, (r.cartes || []).map(c => [c.offset, c.cellules, c.ecart_moyen_pct])]);
    if (sig === signature && !force) return;
    signature = sig;
    liste.innerHTML = ""; resume.innerHTML = "";
    bloc.hidden = !(r.cartes || []).length;
    if (bloc.hidden) return;
    const b = r.banc;
    if (b && b.avant && b.apres) {
      const p = document.createElement("div");
      p.className = "grille2";
      const txt = document.createElement("div");
      const dch = Math.round(b.apres.puissance_ch - b.avant.puissance_ch), dnm = Math.round(b.apres.couple_nm - b.avant.couple_nm);
      txt.innerHTML = "";
      for (const [lib, av, ap, d, u] of [["Puissance", b.avant.puissance_ch, b.apres.puissance_ch, dch, "ch"],
                                         ["Couple", b.avant.couple_nm, b.apres.couple_nm, dnm, "Nm"]]) {
        const l = document.createElement("div");
        l.className = "stat";
        l.textContent = `${t(lib)} : ${Math.round(av)} → ${Math.round(ap)} ${u} (${d >= 0 ? "+" : ""}${d})`;
        txt.append(l);
      }
      const n = document.createElement("div");
      n.className = "petit";
      n.textContent = `${r.total} carte(s) modifiée(s)` + (r.total > r.cartes.length ? `, les ${r.cartes.length} principales ci-dessous` : "");
      txt.append(n);
      const gb = document.createElement("div");
      gb.id = "aa_banc";
      p.append(txt, gb);
      resume.append(p);
      const xa = b.courbe_avant.map(q => q.regime), xb = b.courbe_apres.map(q => q.regime);
      graphe("aa_banc", [
        {x: xa, y: b.courbe_avant.map(q => q.ch), name: "Puissance avant", line: {color: "#8a94a6"}},
        {x: xb, y: b.courbe_apres.map(q => q.ch), name: "Puissance après", line: {color: "#4fc3f7", width: 3}},
        {x: xa, y: b.courbe_avant.map(q => q.nm), name: "Couple avant", yaxis: "y2", line: {color: "#8a94a6", dash: "dot"}},
        {x: xb, y: b.courbe_apres.map(q => q.nm), name: "Couple après", yaxis: "y2", line: {color: "#ffb74d", width: 3, dash: "dot"}}],
        "Banc virtuel : avant / après", "Régime (tr/min)", "ch");
      Plotly.relayout("aa_banc", {yaxis2: {overlaying: "y", side: "right", title: "Nm", gridcolor: "rgba(0,0,0,0)"}});
    }
    r.cartes.forEach(carte);
  }
  document.getElementById("btnAvantApres").onclick = () => maj(true);
  document.addEventListener("click", e => { if (e.target.closest && e.target.closest('nav button[data-vue="stage"]')) setTimeout(() => maj(true), 300); });
  setInterval(() => maj(false), 8000);
})();
