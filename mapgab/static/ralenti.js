"use strict";
// Onglet Stage : réglage du ralenti (consigne de régime de ralenti, identifiée par nom, forme ou log).
(function () {
  const etat = document.getElementById("ralentiEtat"), btn = document.getElementById("btnRalenti"),
        res = document.getElementById("ralentiRes");
  if (!btn) return;
  async function maj() {
    try {
      const e = await (await fetch("/api/ralenti")).json();
      etat.textContent = e.carte ? "carte identifiée" : "carte à identifier";
      btn.disabled = !e.carte;
    } catch (x) {}
  }
  btn.onclick = async () => {
    res.textContent = "";
    const r = await fetch("/api/ralenti", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({delta: +document.getElementById("ralentiDelta").value,
                            chaud: document.getElementById("ralentiChaud").checked})});
    const j = await r.json();
    if (!r.ok) { res.textContent = j.detail || "Refusé"; return; }
    res.textContent = j.journal.map(x => `${x.carte} : ralenti chaud ${x.ralenti_chaud_avant ?? "?"} → ${x.ralenti_chaud_apres ?? "?"} tr/min`).join(" · ");
  };
  maj(); setInterval(maj, 15000);
})();
