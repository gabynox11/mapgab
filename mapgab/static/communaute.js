"use strict";
// Onglet Stage : tendances des mappeurs pour la famille du calculateur ouvert (savoir partagé de la communauté).
(function () {
  const bloc = document.getElementById("tendancesBloc"), liste = document.getElementById("tendancesListe"),
        fam = document.getElementById("tendancesFam");
  if (!bloc) return;
  let derniere = "";
  async function maj() {
    try {
      const r = await (await fetch("/api/communaute/tendances")).json();
      const cle = JSON.stringify(r);
      if (cle === derniere) return;
      derniere = cle;
      const roles = Object.entries(r.roles || {});
      bloc.hidden = !roles.length;
      if (!roles.length) return;
      fam.textContent = r.famille || "";
      liste.innerHTML = "";
      roles.sort((a, b) => b[1].cartos - a[1].cartos).forEach(([role, t]) => {
        const d = document.createElement("div");
        const sg = x => (x > 0 ? "+" : "") + x;
        d.textContent = `${r.noms[role] || role} : ${sg(t.gain_median_pct)} % (entre ${sg(t.gain_q1_pct)} et ${sg(t.gain_q3_pct)} %), ${t.cartos} cartos`;
        liste.append(d);
      });
    } catch (e) {}
  }
  maj(); setInterval(maj, 20000);
})();
