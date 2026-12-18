"use strict";
// Ben (18.12.2026): Ablage „Vorheriges Audit“ im Audittrail. Ein ganzer Ordner mit den Unterlagen eines früheren Audits
// wird abgelegt; die App fragt nach dem Auditjahr, speichert den Ordner im Auditordner unter „Vorherige Audits/<Jahr>“,
// analysiert alle Unterlagen und arbeitet die Erkenntnisse (und Änderungen von Gesetzen/Normen seitdem) in den Trail ein.

const VJ_PAKET = 6 * 1024 * 1024;   // Bytes je Anfrage (Base64 wächst um ein Drittel)

function vjHtml(D) {
  const a = S.audit;
  const liste = D.vorherige || [];
  const doks = D.dokumente.filter(d => d.phase === "vorheriges");
  const kiT = z => { const k = (D.ki || {})[z] || {}; return k.bereit ? (k.anbieter === "claude" ? "Claude" : "lokale KI") : "ohne KI"; };
  const modusT = m => m === "claude" ? "Claude" : m === "lokal" ? "lokale KI" : m === "katalog" ? "Katalog der App" : m === "stichwort" ? "Stichwortsuche ohne KI" : (m || "");
  return `<h3>Vorherige Audits</h3>
    <div class="dropzone" tabindex="0" id="vj-zone"><input type="file" multiple hidden webkitdirectory>
      <span class="dz-text">📁 Ordner mit allen Unterlagen eines früheren Audits hierher ziehen oder klicken. Die App fragt nach dem Auditjahr,
      legt den Ordner im Auditordner unter „Vorherige Audits/Jahr“ ab und arbeitet die Erkenntnisse sowie Änderungen von Gesetzen und Normen seitdem in den Audittrail ein.</span></div>
    <p class="muted klein" style="margin:4px 0">Unterlagen: ${kiT("audittrail_vorherige")} · Änderungen seitdem: ${kiT("audittrail_aenderungen")} (Auswahl auf der Seite „Prompts“).</p>
    <ul class="at-doks">${liste.length ? liste.map(v => {
      const eigene = doks.filter(d => String(d.jahr) === String(v.jahr));
      return `<li><b>📁 ${esc(v.jahr)}</b>${v.ordner ? ` <span class="muted klein">${esc(v.ordner)}</span>` : ""}
        <span class="badge grau" title="${v.lesbar} davon lesbar und analysiert">${v.dateien} Datei(en)</span>
        ${v.status === "analysiert" ? `<span class="badge ok" title="${esc(v.analysiert_am || "")} · ${esc(modusT(v.modus))} · Änderungen: ${esc(modusT(v.aenderungen_modus))}">analysiert · ${v.befunde || 0} Erkenntnis(se) · ${v.aenderungen || 0} Änderungsfrage(n)</span>`
          : `<span class="badge warn">noch nicht analysiert</span>`}
        <button type="button" class="mini" data-vjanalyse="${esc(v.jahr)}">${v.status === "analysiert" ? "Erneut analysieren" : "Analysieren"}</button>
        <button type="button" class="mini at-weg" data-vjweg="${esc(v.jahr)}" title="Aus dem Audittrail entfernen (die Kopie im Auditordner bleibt)">🗑</button>
        <div class="klein muted">${v.im_auditordner ? `Im Auditordner: ${esc(v.pfad)} (${v.im_auditordner} von ${v.dateien})` : "Wird in den Auditordner kopiert, sobald er angelegt ist."}
          ${(v.fehler || []).length ? `<br><span title="${esc(v.fehler.join("\n"))}">⚠ ${v.fehler.length} Unterlage(n) nicht lesbar (z. B. gescannt ohne Text)</span>` : ""}</div>
        ${eigene.length ? `<details class="klein"><summary>Unterlagen (${eigene.length})</summary><ul>${eigene.map(d => `<li>${esc(d.name.replace(/^\d{4}: /, ""))}
          ${d.status === "ausgewertet" ? `<span class="muted">· ${d.befunde || 0} Erkenntnis(se)</span>` : ""}
          <a href="#" data-vjtext="${d._id}">Ansehen</a> · <a href="/api/audits/${a.id}/audittrail/dokumente/${d._id}/datei" target="_blank">Original</a></li>`).join("")}</ul></details>` : ""}</li>`;
    }).join("") : `<li class="muted klein">Noch keine Unterlagen früherer Audits.</li>`}</ul>`;
}

// Ordner aus dem Drag & Drop rekursiv lesen: [{file, rel}]
async function vjEintraege(dt) {
  const out = [];
  const items = [...(dt.items || [])].map(i => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
  if (!items.length) return [...(dt.files || [])].map(f => ({ file: f, rel: f.name }));
  const lesen = r => new Promise((res, rej) => r.readEntries(res, rej));
  const gehen = async (e, pfad) => {
    if (e.isFile) { out.push({ file: await new Promise((res, rej) => e.file(res, rej)), rel: pfad + e.name }); return; }
    if (!e.isDirectory) return;
    const r = e.createReader();
    for (;;) { const teil = await lesen(r); if (!teil.length) break; for (const x of teil) await gehen(x, pfad + e.name + "/"); }
  };
  for (const e of items) await gehen(e, "");
  return out;
}

function vjJahrVorschlag(eintraege) {
  const re = /(?:^|[^\d])((?:19|20)\d\d)(?!\d)/;
  for (const tiefe of [1, 2, 3]) for (const x of eintraege) {   // erst der abgelegte Ordner, dann seine Unterordner
    const m = re.exec(x.rel.split("/").slice(0, tiefe).join("/")); if (m && x.rel.split("/").length > tiefe - 1) return m[1];
  }
  const von = ((S.audit || {}).stammdaten || {}).Von || "";
  const j = /^(\d{4})/.exec(von);
  return String((j ? +j[1] : new Date().getFullYear()) - 1);
}

function vjJahrFragen(eintraege) {
  return new Promise(res => {
    const dlg = $("#modal"), form = $("#modal-form");
    const ordner = [...new Set(eintraege.map(x => x.rel.includes("/") ? x.rel.split("/")[0] : ""))].filter(Boolean);
    form.innerHTML = `<h2>Vorheriges Audit ablegen</h2>
      <p>${eintraege.length} Datei(en)${ordner.length ? ` aus dem Ordner „${esc(ordner.join("“, „"))}“` : ""}.</p>
      <label>Aus welchem Jahr ist das Audit?<br><input id="vj-jahr" type="number" min="1990" max="2100" step="1" value="${esc(vjJahrVorschlag(eintraege))}" style="width:8em" required></label>
      <p class="muted klein">Der Ordner wird im Auditordner unter „Vorherige Audits/Jahr“ gespeichert. Danach werden alle Unterlagen analysiert.</p>
      <div class="row" style="gap:8px;justify-content:flex-end"><button value="abbrechen" class="sekundaer" formnovalidate>Abbrechen</button><button value="ok">Ablegen und analysieren</button></div>`;
    dlg.returnValue = "";
    dlg.onclose = () => {
      dlg.onclose = null;
      const j = ($("#vj-jahr", form) || {}).value || "";
      res(dlg.returnValue === "ok" && /^(19|20)\d\d$/.test(j) ? j : null);
    };
    dlg.showModal();
    setTimeout(() => { const i = $("#vj-jahr", form); if (i) { i.focus(); i.select(); } }, 30);
  });
}

async function vjAblegen(eintraege, neu) {
  const a = S.audit;
  eintraege = eintraege.filter(x => !x.rel.split("/").some(t => t.startsWith(".") || t.startsWith("~$")));
  if (!eintraege.length) return toast("Keine Dateien gefunden.", true);
  const jahr = await vjJahrFragen(eintraege);
  if (!jahr) return;
  const zone = $("#vj-zone"); if (zone) zone.classList.add("laeuft");
  const ordner = [...new Set(eintraege.map(x => x.rel.includes("/") ? x.rel.split("/")[0] : ""))].filter(Boolean).join(" · ");
  let neuN = 0, doppelt = 0, i = 0;
  try {
    while (i < eintraege.length) {
      const paket = []; let groesse = 0;
      while (i < eintraege.length && (!paket.length || groesse + eintraege[i].file.size <= VJ_PAKET)) { paket.push(eintraege[i]); groesse += eintraege[i].file.size; i++; }
      toast(`Audit ${jahr}: Dateien werden abgelegt (${i} von ${eintraege.length}) …`, false, 60000);
      const b64 = await dateienAlsBase64(paket.map(x => x.file));
      const r = await api("POST", `/api/audits/${a.id}/audittrail/vorherige/${jahr}/dateien`,
        { ordner, dateien: b64.map((d, k) => ({ rel: paket[k].rel, daten: d.daten })) });
      neuN += r.neu.length; doppelt += r.doppelt.length;
    }
  } catch (e) { toast(e.message, true, 10000); if (zone) zone.classList.remove("laeuft"); return neu(); }
  toast(`Audit ${jahr}: ${neuN} Datei(en) abgelegt${doppelt ? `, ${doppelt} schon vorhanden` : ""}. Analyse läuft …`, false, 8000);
  await neu();
  await vjAnalysieren(jahr, neu);
}

async function vjAnalysieren(jahr, neu) {
  const a = S.audit;
  try {
    const r = await apiJob("POST", `/api/audits/${a.id}/audittrail/vorherige/${jahr}/analysieren`, {}, `Audittrail: vorheriges Audit ${jahr}`, `atvj-${a.id}-${jahr}`);
    toast(`Audit ${jahr}: ${r.dokumente} Unterlage(n) analysiert, ${r.befunde} Erkenntnis(se) im Trail, ${r.aenderungen} Frage(n) zu Änderungen seit ${jahr}`
      + `${r.nicht_lesbar ? `; ${r.nicht_lesbar} Datei(en) nur abgelegt (Format nicht lesbar)` : ""}${r.fehler.length ? `; ${r.fehler.length} ohne Text` : ""}.${r.hinweis ? " " + r.hinweis : ""}`, !!r.fehler.length, 12000);
  } catch (e) { toast(e.message, true, 10000); }
  neu();
}

function vjBinden(t, D, neu) {
  const zone = $("#vj-zone", t);
  if (!zone) return;
  const inp = $("input[type=file]", zone);
  zone.onclick = e => { if (e.target === zone || e.target.classList.contains("dz-text")) inp.click(); };
  inp.onchange = () => { const l = [...inp.files].map(f => ({ file: f, rel: f.webkitRelativePath || f.name })); inp.value = ""; if (l.length) vjAblegen(l, neu); };
  let tiefe = 0;
  zone.ondragenter = e => { e.preventDefault(); tiefe++; zone.classList.add("aktiv"); };
  zone.ondragover = e => { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; };
  zone.ondragleave = () => { if (--tiefe <= 0) { tiefe = 0; zone.classList.remove("aktiv"); } };
  zone.ondrop = async e => {
    e.preventDefault(); tiefe = 0; zone.classList.remove("aktiv");
    let l;
    try { l = await vjEintraege(e.dataTransfer); } catch (er) { return toast(er.message, true); }
    vjAblegen(l, neu);
  };
  $$("[data-vjtext]", t).forEach(l => l.onclick = e => { e.preventDefault(); atDokument(D.dokumente.find(x => String(x._id) === l.dataset.vjtext), null, null); });
  $$("[data-vjanalyse]", t).forEach(b => b.onclick = async () => { b.disabled = true; b.textContent = "läuft …"; await vjAnalysieren(b.dataset.vjanalyse, neu); });
  $$("[data-vjweg]", t).forEach(b => b.onclick = async () => {
    const j = b.dataset.vjweg;
    if (!confirm(`Unterlagen des Audits ${j} aus dem Audittrail entfernen? Offene, unbearbeitete Erkenntnisse und Änderungsfragen aus ${j} entfallen. Die Kopie im Auditordner („Vorherige Audits/${j}“) bleibt.`)) return;
    if (await tryApi("DELETE", `/api/audits/${S.audit.id}/audittrail/vorherige/${j}`)) neu();
  });
}
