// Noms des cartes : résumé court, définition glissée, map packs partagés
(function () {
  const z = $("#bilanCartes");
  const ETATS = {
    correspond: d => ["ok", `« ${d.nom} » correspond à ta carto : ${d.cartes} cartes nommées.`],
    proche: d => ["attention", `« ${d.nom} » vient d'une version proche : seules les ${d.cartes} cartes qui tombent juste sont gardées, à prendre comme probables.`],
    inverifiable: d => ["attention", `« ${d.nom} » est appliquée (${d.cartes} cartes), mais trop peu de repères pour la vérifier : à prendre comme probables.`],
    non: d => ["danger", `« ${d.nom} » ne correspond pas à cette carto : rien n'est appliqué.`],
  };
  function afficher(b, def) {
    if (!b) { z.hidden = true; return; }
    const [cl, t] = def ? (ETATS[def.etat] || ETATS.non)(def) : ["", ""];
    z.hidden = false;
    const n = b.manque.length + b.doute.length; $("#badgeIdent").hidden = !n; $("#badgeIdent").textContent = n;
    z.innerHTML = (t ? `<p><span class="puce ${cl}">${cl === "ok" ? "Elle correspond" : cl === "danger" ? "Ne correspond pas" : "À vérifier"}</span> ${echap(t)}</p>` : "")
      + `<p>${echap(b.texte)}</p>`
      + (b.log.length ? `<button class="btn principal" id="btnBilanLog">${b.manque.length ? "Trouver ce qui manque avec un log" : "Confirmer avec un log"}</button>
         <p class="petit">MapGab choisit les paramètres et s'arrête tout seul.</p>` : "");
    const l = $("#btnBilanLog"); if (l) l.onclick = () => vue("ident");
  }
  let derniere = null;                                  // dernière définition glissée, tant que la même carto est ouverte
  window.chargerBilan = async () => {
    if (!etat.ouvert) return afficher(null);
    try { afficher(await api("/api/reconnaissance"), derniere && derniere.sur === etat.ouvert ? derniere : null); } catch (e) { afficher(null); }
  };
  window.definitionImportee = async r => {
    derniere = {...r, sur: etat.ouvert};
    vue("cartes");
  };
  // stage : averti si des cartes ne sont que probables, l'utilisateur décide
  window.stageAccepte = async stage => {
    let f = []; try { f = (await api("/api/stage/avis?stage=" + encodeURIComponent(stage))).faibles; } catch (e) {}
    return !f.length ? {} : confirm("Ces cartes ne sont que probables :\n\n" + f.join("\n") + "\n\nUn log guidé (onglet Identification) les confirmerait. Continuer quand même ?") ? {accepte: true} : null;
  };
  // ---- map packs partagés
  const enc = $("#packsPartages"), rech = $("#packRech"), liste = $("#packListe");
  let packs = null;
  function filtrer() {
    const q = rech.value.trim().toLowerCase(), l = packs.packs.filter(p => q ? (p.logiciel + " " + p.famille + " " + p.vehicule).toLowerCase().includes(q) : p.logiciel === packs.ouvert);
    liste.innerHTML = l.slice(0, 30).map(p => `<div class="ligne-form"><span style="flex:1"><b>${echap(p.vehicule || p.famille)}</b> · logiciel ${echap(p.logiciel)}
        <span class="petit">${p.cartes} cartes, dont ${p.sures} sûres${p.logiciel === packs.ouvert ? " · ta carto ouverte" : ""}</span></span>
        ${packs.kp ? `<button class="btn" data-pk="${echap(p.logiciel)}" data-f="kp">WinOLS (.kp)</button>` : ""}
        <button class="btn" data-pk="${echap(p.logiciel)}" data-f="xdf">TunerPro (.xdf)</button></div>`).join("")
      || `<p class="petit">${q ? "Aucun pack pour cette recherche." : packs.ouvert ? "Pas encore de pack pour la carto ouverte. Cherche par véhicule, calculateur ou numéro de logiciel." : "Cherche par véhicule, calculateur ou numéro de logiciel."}</p>`;
    liste.querySelectorAll("[data-pk]").forEach(b => b.onclick = async () => {
      occupe(b, true);
      try { const r = await api("/api/packs/telecharger", {json: {logiciel: b.dataset.pk, format: b.dataset.f}}); toast("Map pack enregistré : " + r.chemin); } catch (e) {}
      finally { occupe(b, false); }
    });
  }
  enc.ontoggle = async () => { if (enc.open) { packs = await api("/api/packs"); filtrer(); } };
  rech.oninput = () => packs && filtrer();
})();
