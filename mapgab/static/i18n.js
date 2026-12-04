"use strict";
// Traduction de l'interface à l'affichage. MapGab est écrit en français ; en anglais, chaque texte affiché est
// cherché dans static/i18n/en.json (phrases exactes, ou modèles avec {} pour les valeurs). Ce qui n'est pas encore
// traduit reste en français et est noté dans bibliotheque/traductions_manquantes.json pour compléter le dictionnaire.
(function () {
  const I = window.I18N = {langue: "fr", dico: {}, motifs: [], manquants: new Set(), pret: false};
  const ATTRS = ["title", "placeholder", "aria-label"];
  const NOYAU = /^([^\p{L}\d]*)([\s\S]*?)([^\p{L}\d]*)$/u;
  const SAUTER = "script,style,textarea,#fil,#selFichier option:not([value='']),[data-no-i18n],.js-plotly-plot .modebar";
  const norm = s => s.replace(/\s+/g, " ").trim();
  const esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

  function compiler(d) {
    I.dico = {}; I.motifs = [];
    for (const [k, v] of Object.entries(d)) {
      if (!v || k.startsWith("_")) continue;
      if (k.includes("{}")) I.motifs.push([new RegExp("^" + k.split("{}").map(esc).join("([\\s\\S]+?)") + "$", "u"), v, k.length]);
      else I.dico[k] = v;
    }
    I.motifs.sort((a, b) => b[2] - a[2]);
  }
  function remplir(v, vals) {
    let i = 0;
    return v.replace(/\{(\d*)\}/g, (m, n) => { const x = n === "" ? vals[i++] : vals[+n]; return x === undefined ? "" : (cherche(norm(x)) ?? x); });
  }
  function cherche(n) {
    if (Object.prototype.hasOwnProperty.call(I.dico, n)) return I.dico[n];
    for (const [re, v] of I.motifs) { const m = n.match(re); if (m) return remplir(v, m.slice(1)); }
    return null;
  }
  function tr(s) {
    const n = norm(s);
    if (!n) return null;
    let t = cherche(n);
    if (t !== null) return t;
    const m = n.match(NOYAU);
    if (m && m[2] && m[2] !== n) { t = cherche(m[2]); if (t !== null) return m[1] + t + m[3].replace(/^\s+(?=[!?;:])/, ""); }
    return null;
  }
  I.t = s => (I.langue === "fr" || !s) ? s : (tr(String(s)) ?? String(s));

  function noter(s) {
    const n = norm(s);
    if (n.length > 2 && n.length < 600 && /\p{L}{3,}/u.test(n) && !/^[\d\s.,:;%°/+\-×x()A-Z_]+$/.test(n)
        && !/\.(bin|ori|mod|ols|hex|s19|std|dat|org|bat|exe|kp|xdf|a2l|dam|csv|\d{3,4})\b|_|\\|\(\d+ ori\)/i.test(n)) I.manquants.add(n);
  }
  function exclu(el) { return !el || (el.closest && el.closest(SAUTER)); }

  function texte(n) {
    const p = n.parentElement;
    if (exclu(p)) return;
    if (n.nodeValue !== n._en) n._fr = n.nodeValue;          // texte (re)écrit par MapGab : c'est le nouveau français
    const fr = n._fr;
    if (I.langue === "fr") { if (n._en !== undefined && n.nodeValue === n._en) n.nodeValue = fr; n._en = undefined; return; }
    const t = tr(fr);
    if (t === null) { if (norm(fr)) noter(fr); return; }
    if (p.tagName === "OPTION" && !p.hasAttribute("value")) p.setAttribute("value", norm(fr));   // la valeur ne change pas
    const v = fr.match(/^\s*/)[0] + t + fr.match(/\s*$/)[0];
    n._en = v;
    if (n.nodeValue !== v) n.nodeValue = v;
  }
  function attributs(el) {
    if (exclu(el)) return;
    const m = el._i18n || (el._i18n = {});
    for (const a of ATTRS) {
      if (!el.hasAttribute(a)) continue;
      const cur = el.getAttribute(a), e = m[a] || (m[a] = {});
      if (cur !== e.en) e.fr = cur;
      if (I.langue === "fr") { if (e.en !== undefined && cur === e.en) el.setAttribute(a, e.fr); e.en = undefined; continue; }
      const t = tr(e.fr);
      if (t === null) { noter(e.fr); continue; }
      e.en = t;
      if (cur !== t) el.setAttribute(a, t);
    }
  }
  function parcourir(racine) {
    if (!racine) return;
    if (racine.nodeType === 3) return texte(racine);
    if (racine.nodeType !== 1 || exclu(racine)) return;
    attributs(racine);
    const w = document.createTreeWalker(racine, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode: n => (n.nodeType === 1 && n.matches(SAUTER)) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT});
    let n;
    while ((n = w.nextNode())) n.nodeType === 3 ? texte(n) : attributs(n);
  }
  I.appliquer = () => { parcourir(document.body); document.title = I.langue === "en" ? "MapGab — local calibration" : "MapGab"; document.documentElement.lang = I.langue; };

  new MutationObserver(ms => {
    if (!I.pret) return;
    for (const m of ms) {
      if (m.type === "childList") m.addedNodes.forEach(parcourir);
      else if (m.type === "characterData") texte(m.target);
      else if (m.type === "attributes") attributs(m.target);
    }
  }).observe(document.documentElement, {childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS});

  // boîtes de dialogue du navigateur
  for (const f of ["alert", "confirm", "prompt"]) {
    const o = window[f].bind(window);
    window[f] = (msg, ...r) => o(I.t(msg), ...r);
  }

  async function charger() {
    try {
      const r = await (await fetch("/api/langue")).json();
      I.langue = r.langue || "fr";
      if (I.langue !== "fr") compiler(await (await fetch(`/static/i18n/${I.langue}.json`)).json());
    } catch (e) { console.warn("i18n", e); }
    I.pret = true;
    const go = () => { I.appliquer(); const s = document.getElementById("selLangue"); if (s) s.value = I.langue; };
    document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", go) : go();
  }
  I.changer = async l => {
    await fetch("/api/langue", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({langue: l})});
    I.langue = l;
    if (l !== "fr") compiler(await (await fetch(`/static/i18n/${l}.json?x=${Date.now()}`)).json());
    I.appliquer();
  };
  setInterval(() => {
    if (!I.manquants.size) return;
    const p = [...I.manquants]; I.manquants.clear();
    fetch("/api/langue/manquants", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({langue: I.langue, phrases: p})}).catch(() => {});
  }, 30000);
  document.addEventListener("change", e => { if (e.target && e.target.id === "selLangue") I.changer(e.target.value); });
  charger();
})();
