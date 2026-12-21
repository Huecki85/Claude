"use strict";
// Ben (20.12.2026): Reiter „Veto-Prozess“ für alle Auditfälle. Rückmeldungen der Veto-Prüfer hochladen; die App zerlegt sie
// in einzelne Punkte, ordnet sie Dokument/Feld/Arbeitsblatt zu und zeigt sie dort rot an, damit Ben korrigieren kann.

const VETO_STATUS = { offen: ["warn", "offen"], korrigiert: ["ok", "✓ korrigiert"], abgelehnt: ["grau", "nicht geändert"] };
const VETO_MODUS = { kommentare: "Kommentare im Dokument", lokal: "ohne KI (Aufzählungen/Absätze)", claude: "Claude", lokal_ki: "lokale KI", leer: "kein Text" };

function vetoNorm(t) { return String(t || "").toLowerCase().replace(/[^0-9a-zäöüß]+/g, ""); }

async function vetoPunktSetzen(aid, pid, body, meldung) {
  try { await api("PUT", `/api/audits/${aid}/veto/punkte/${pid}`, body); if (meldung) toast(meldung); return true; }
  catch (e) { toast(e.message, true, 7000); return false; }
}

// Ablehnen nur mit Stellungnahme (die geht in die Antwortliste an den Veto-Prüfer)
function vetoStellungnahme(p) {
  return new Promise(res => {
    const dlg = $("#modal"), form = $("#modal-form");
    form.innerHTML = `<h2 style="margin-top:0">Punkt nicht ändern</h2>
      <p class="klein">${esc(p.beanstandung || "")}</p>
      <label>Stellungnahme an den Veto-Prüfer (warum bleibt es so?)<br><textarea id="veto-stn" rows="4" style="width:100%">${esc(p.stellungnahme || "")}</textarea></label>
      <div class="row" style="gap:8px;justify-content:flex-end"><button value="abbrechen" class="sekundaer" formnovalidate>Abbrechen</button><button value="ok">Speichern</button></div>`;
    dlg.returnValue = "";
    dlg.onclose = () => { dlg.onclose = null; res(dlg.returnValue === "ok" ? ($("#veto-stn", form) || {}).value || "" : null); };
    dlg.showModal();
    setTimeout(() => { const x = $("#veto-stn", form); if (x) x.focus(); }, 30);
  });
}

async function vetoStatusKnopf(aid, p, status, nachher) {
  const body = { status };
  if (status === "abgelehnt") {
    const s = await vetoStellungnahme(p);
    if (s === null) return;
    body.stellungnahme = s;
  }
  if (await vetoPunktSetzen(aid, p.id, body, status === "korrigiert" ? "Als korrigiert abgehakt – daraus wird eine Lehre für künftige Audits." : status === "abgelehnt" ? "Als „nicht geändert“ vermerkt." : "Wieder offen.")) {
    vetoAbzeichen(aid);
    if (nachher) nachher();
  }
}

function vetoZielLink(aid, p) {
  if (p.doc_id) return `#/audit/${aid}/dok-${p.doc_id}`;
  if (p.ziel === "transfer") return `#/transfer/${aid}`;
  if (p.ziel && p.ziel !== "allgemein") return `#/audit/${aid}/${p.ziel}`;
  return "";
}

function vetoPunktHtml(D, aid, p) {
  const [cls, txt] = VETO_STATUS[p.status] || VETO_STATUS.offen;
  const doks = D.dokumente || [];
  const link = vetoZielLink(aid, p);
  const meta = [p.pruefer && `Prüfer: ${esc(p.pruefer)}`, p.datei && `aus ${esc(p.datei)}`, p.stelle && esc(p.stelle),
    p.herkunft === "kommentar" ? "Kommentar" : p.herkunft === "aenderung" ? "Überarbeitungsmodus" : p.herkunft === "muendlich" ? "mündlich" : p.herkunft === "hand" ? "von Hand" : ""].filter(Boolean).join(" · ");
  return `<li class="veto-punkt st-${esc(p.status || "offen")}" data-vp="${p.id}">
    <div class="row" style="gap:8px;align-items:flex-start"><span class="badge ${cls}">${txt}</span>
      <div style="flex:1"><div class="veto-text">${esc(p.beanstandung || "")}</div>
        ${p.korrektur ? `<div class="klein">→ ${esc(p.korrektur)}</div>` : ""}
        ${p.zitat ? `<blockquote class="veto-zitat">„${esc(p.zitat)}“</blockquote>` : ""}
        ${meta ? `<div class="muted klein">${meta}</div>` : ""}
        ${p.stellungnahme ? `<div class="klein"><b>Stellungnahme:</b> ${esc(p.stellungnahme)}</div>` : ""}
        ${p.lehre_id ? `<div class="klein"><span class="badge info" title="Aus diesem Fehler wurde eine Lehre für alle Audits (siehe „Lehren“ unten)">📚 Lehre gespeichert</span></div>` : ""}
        ${D.transfer ? "" : `<div class="row klein veto-zuordnung" style="gap:8px;margin-top:4px">
          <label class="row" style="gap:4px">Dokument <select data-vpdok style="width:auto;max-width:260px"><option value="">— keins —</option>
            ${doks.map(d => `<option value="${d.id}" ${d.id === p.doc_id ? "selected" : ""}>${esc(kurzName(d.datei))}</option>`).join("")}</select></label>
          <label class="row" style="gap:4px">Arbeitsblatt <select data-vpziel style="width:auto">
            ${D.ziele.filter(([k]) => k !== "transfer").map(([k, l]) => `<option value="${k}" ${k === (p.ziel || "allgemein") ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></label>
          ${p.feld ? `<span class="muted">Feld: ${esc(p.feld)}</span>` : ""}</div>`}
      </div>
      <div class="veto-knoepfe">
        ${link ? `<a class="mini knopf" href="${link}" data-vpzeige="${p.id}" title="Stelle in der Auditdoku zeigen">↗ zeigen</a>` : ""}
        ${p.status !== "korrigiert" ? `<button type="button" class="mini" data-vpst="korrigiert">✓ korrigiert</button>` : ""}
        ${p.status !== "abgelehnt" ? `<button type="button" class="mini sekundaer" data-vpst="abgelehnt" title="Nicht ändern – mit Stellungnahme an den Veto-Prüfer">✗ nicht ändern</button>` : ""}
        ${p.status !== "offen" ? `<button type="button" class="mini ghost" data-vpst="offen">↺ offen</button>` : ""}
        ${p.herkunft === "hand" ? `<button type="button" class="mini ghost" data-vpweg title="Punkt löschen">🗑</button>` : ""}
      </div></div></li>`;
}

async function vetoBereich(box, aid) {
  box.innerHTML = `<div class="muted">Veto-Prozess wird geladen …</div>`;
  let D;
  try { D = await api("GET", `/api/audits/${aid}/veto`); } catch (e) { box.innerHTML = `<div class="card">${esc(e.message)}</div>`; return; }
  const neu = () => vetoBereich(box, aid);
  const alle = localStorage.getItem("vetoAlle") === "1";
  const ki = D.ki || {};
  const sicht = D.punkte.filter(p => alle || (p.status || "offen") === "offen");
  const gruppen = [];
  for (const p of sicht) {
    const name = p.dokument_datei ? kurzName(p.dokument_datei) : (p.ziel_label || "Allgemein");
    let g = gruppen.find(x => x.name === name);
    if (!g) gruppen.push(g = { name, dok: !!p.dokument_datei, punkte: [] });
    g.punkte.push(p);
  }
  gruppen.sort((x, y) => (y.dok - x.dok) || x.name.localeCompare(y.name, "de"));
  const runden = [...new Set(D.dateien.map(d => d.runde || 1))];
  box.innerHTML = `<div class="card">
      <div class="row"><h2 style="margin:0">Veto-Prozess</h2><span class="spacer"></span>
        <span class="badge ${D.offen ? "err" : "ok"}">${D.offen ? `${D.offen} offen` : "alles erledigt"}</span></div>
      <p class="muted klein">Rückmeldungen der Veto-Prüfer hier ablegen: E-Mail (.eml, Anhänge werden mit gelesen), PDF oder Word – auch die kommentierte
        Auditdoku selbst (Word-Kommentare, Überarbeitungsmodus, PDF-Kommentare). Die App macht daraus einzelne Punkte und zeigt sie im betroffenen
        Dokument rot markiert (oben als Liste, am Feld bzw. Absatz) und im Arbeitsblatt als Hinweis. Die Auditdoku selbst ändert die App nicht.</p>
      <div class="dropzone" tabindex="0" id="veto-zone"><input type="file" multiple hidden>
        <span class="dz-text">📥 Rückmeldungen hierher ziehen oder klicken (.eml, .pdf, .docx, .txt …)</span></div>
      <details class="veto-muendlich" ${localStorage.getItem("vetoMuendlich") === "1" ? "open" : ""}><summary><b>🗣 Mündliche Rückmeldung</b>
        <span class="muted klein">– Telefonat oder Gespräch: Punkte eintippen oder ein Transkript einfügen</span></summary>
        <div class="row" style="gap:10px;margin-top:6px;flex-wrap:wrap">
          <label class="klein">Veto-Prüfer <input id="veto-m-pruefer" style="width:16em" placeholder="Name (optional)"></label>
          <label class="klein">Datum <input id="veto-m-datum" type="date" value="${new Date().toISOString().slice(0, 10)}" style="width:auto"></label></div>
        <textarea id="veto-m-text" rows="6" style="width:100%;margin-top:6px" placeholder="z. B.&#10;- Im Auditbericht fehlt der Standort Hamburg im Geltungsbereich&#10;- NC 2: Datum der Korrektur fehlt&#10;… oder das Transkript des Telefonats"></textarea>
        <div class="row" style="margin-top:6px"><span class="muted klein">Wird wie eine abgelegte Rückmeldung ausgewertet (Textdatei im Auditordner unter „Veto-Prozess/“). Bei einem Transkript nimmt die KI nur die Beanstandungen des Prüfers.</span>
          <span class="spacer"></span><button type="button" id="veto-m-ok">Übernehmen und auswerten</button></div></details>
      <p class="muted klein" style="margin:4px 0">Auswertung von Text: ${ki.bereit ? (ki.anbieter === "claude" ? "Claude" : "lokale KI") : "ohne KI (Aufzählungen/Absätze)"}
        · Ablage im Auditordner unter „${esc(D.ordner)}“.</p>
      ${D.dateien.length ? `<table class="kompakt veto-dateien"><tbody>${D.dateien.map(d => `<tr>
        <td>${runden.length > 1 ? `<span class="badge grau">Runde ${d.runde || 1}</span> ` : ""}<a href="/api/audits/${aid}/veto/dateien/${d.id}/datei" target="_blank">${esc(d.name)}</a>
          ${d.aus ? `<span class="muted klein">(Anhang von ${esc(d.aus)})</span>` : ""}${d.muendlich ? ` <span class="badge info">🗣 mündlich</span>` : ""}
          ${d.hinweis ? `<div class="klein warn-text">⚠ ${esc(d.hinweis)}</div>` : ""}</td>
        <td class="klein">${d.status === "ausgewertet" ? `<span class="badge ok">${d.punkte || 0} Punkt(e)</span> <span class="muted">${esc(VETO_MODUS[d.modus] || d.modus || "")}</span>` : `<span class="badge warn">noch nicht ausgewertet</span>`}</td>
        <td class="nowrap"><button type="button" class="mini" data-vdaus="${d.id}">${d.status === "ausgewertet" ? "↻ Erneut auswerten" : "Auswerten"}</button>
          <button type="button" class="mini ghost" data-vdweg="${d.id}" title="Aus der App entfernen (die Kopie im Auditordner bleibt)">🗑</button></td></tr>`).join("")}</tbody></table>` : ""}
    </div>
    <div class="card">
      <div class="row" style="gap:10px"><h3 style="margin:0">Punkte</h3><span class="spacer"></span>
        <label class="row klein" style="gap:6px"><input type="checkbox" id="veto-alle" ${alle ? "checked" : ""}> erledigte einblenden</label>
        ${D.transfer ? "" : `<button type="button" class="mini ghost" id="veto-zuordnen" title="Zuordnung zu Dokumenten/Feldern neu berechnen (von Hand gesetzte bleiben)">↻ Zuordnung neu</button>`}
        <button type="button" class="mini ghost" id="veto-neu">＋ Punkt</button>
        <button type="button" class="mini ghost" id="veto-antwort" title="Liste aller Punkte mit Status und Stellungnahme in die Zwischenablage – zum Zurückschicken">📋 Antwortliste</button></div>
      ${gruppen.length ? gruppen.map(g => `<h4 class="veto-gruppe">${g.dok ? "📄" : "🗂"} ${esc(g.name)} <span class="badge">${g.punkte.length}</span></h4>
        <ul class="veto-liste">${g.punkte.map(p => vetoPunktHtml(D, aid, p)).join("")}</ul>`).join("")
        : `<p class="muted">${D.punkte.length ? "Alle Punkte sind erledigt." : "Noch keine Punkte – Rückmeldung oben ablegen."}</p>`}
    </div>
    <div class="card" id="veto-lehren">${vetoLehrenHtml(D)}</div>`;

  ablageEinrichten($("#veto-zone", box), async files => {
    const zone = $("#veto-zone .dz-text", box), vorher = zone.textContent;
    zone.textContent = `⏳ ${files.length} Datei(en) werden abgelegt …`;
    const r = await tryApi("POST", `/api/audits/${aid}/veto/dateien`, { dateien: await dateienAlsBase64(files) });
    zone.textContent = vorher;
    if (!r) return;
    if (r.fehler.length) toast(r.fehler.join("\n"), true, 10000);
    if (r.doppelt.length && !r.neu.length) { toast(`Schon abgelegt: ${r.doppelt.join(", ")}`, true, 6000); return; }
    if (r.neu.length) await vetoAuswerten(aid, {});
    neu();
  });
  const md = $(".veto-muendlich", box);
  md.ontoggle = () => localStorage.setItem("vetoMuendlich", md.open ? "1" : "0");
  $("#veto-m-ok", box).onclick = async () => {
    const b = $("#veto-m-ok", box), text = $("#veto-m-text", box).value.trim();
    if (!text) { toast("Bitte die Rückmeldung eintragen.", true); return; }
    b.disabled = true; b.textContent = "⏳ wird übernommen …";
    const r = await tryApi("POST", `/api/audits/${aid}/veto/muendlich`, { text, pruefer: $("#veto-m-pruefer", box).value, datum: $("#veto-m-datum", box).value });
    if (r) { await vetoAuswerten(aid, {}); neu(); return; }
    b.disabled = false; b.textContent = "Übernehmen und auswerten";
  };
  $$("[data-vdaus]", box).forEach(b => b.onclick = async () => {
    b.disabled = true; b.textContent = "⏳ …";
    try {
      const r = await apiJob("POST", `/api/audits/${aid}/veto/dateien/${b.dataset.vdaus}/auswerten`, {}, "Veto-Rückmeldung auswerten", `veto-${b.dataset.vdaus}`);
      toast(`${r.punkte} Punkt(e) erkannt${r.behalten ? `, ${r.behalten} bearbeitete behalten` : ""}.${r.hinweis ? " " + r.hinweis : ""}`, !!r.hinweis, 7000);
    } catch (e) { toast(e.message, true, 8000); }
    vetoAbzeichen(aid); neu();
  });
  $$("[data-vdweg]", box).forEach(b => b.onclick = async () => {
    if (!confirm("Rückmeldung aus der App entfernen? Unbearbeitete Punkte daraus verschwinden; die Datei im Auditordner bleibt.")) return;
    if (await tryApi("DELETE", `/api/audits/${aid}/veto/dateien/${b.dataset.vdweg}`, undefined, "Entfernt.")) { vetoAbzeichen(aid); neu(); }
  });
  $("#veto-alle", box).onchange = e => { localStorage.setItem("vetoAlle", e.target.checked ? "1" : "0"); neu(); };
  if ($("#veto-zuordnen", box)) $("#veto-zuordnen", box).onclick = async () => {
    const r = await tryApi("POST", `/api/audits/${aid}/veto/zuordnen`, {});
    if (r) { toast(`${r.geaendert} Zuordnung(en) geändert.`); vetoAbzeichen(aid); neu(); }
  };
  $("#veto-neu", box).onclick = async () => {
    const t = prompt("Neuer Punkt – was beanstandet der Veto-Prüfer?");
    if (t && t.trim() && await tryApi("POST", `/api/audits/${aid}/veto/punkte`, { beanstandung: t.trim() }, "Punkt angelegt.")) { vetoAbzeichen(aid); neu(); }
  };
  $("#veto-antwort", box).onclick = async () => {
    const r = await tryApi("GET", `/api/audits/${aid}/veto/antwort`);
    if (!r) return;
    try { await navigator.clipboard.writeText(r.text); toast("Antwortliste in die Zwischenablage kopiert."); }
    catch (e) { const dlg = $("#info"), f = $("#info-form"); f.innerHTML = `<h2>Antwortliste</h2><textarea rows="16" style="width:100%">${esc(r.text)}</textarea><div class="row"><span class="spacer"></span><button>Schließen</button></div>`; dlg.showModal(); }
  };
  vetoLehrenEreignisse($("#veto-lehren", box), neu);
  $$("[data-vp]", box).forEach(li => {
    const p = D.punkte.find(x => x.id === +li.dataset.vp);
    $$("[data-vpst]", li).forEach(b => b.onclick = () => vetoStatusKnopf(aid, p, b.dataset.vpst, () => setTimeout(neu, 300)));
    const sd = $("[data-vpdok]", li), sz = $("[data-vpziel]", li);
    if (sd) sd.onchange = async () => { if (await vetoPunktSetzen(aid, p.id, { doc_id: sd.value ? +sd.value : null }, "Zuordnung geändert.")) { vetoAbzeichen(aid); neu(); } };
    if (sz) sz.onchange = async () => { if (await vetoPunktSetzen(aid, p.id, { ziel: sz.value }, "Zuordnung geändert.")) { vetoAbzeichen(aid); neu(); } };
    const z = $("[data-vpzeige]", li); if (z) z.onclick = ev => {
      sessionStorage.setItem("vetoZiel", String(p.id));
      if (z.getAttribute("href") === location.hash) {   // gleiche Seite (Transferaudit): direkt zur Stelle
        ev.preventDefault(); sessionStorage.removeItem("vetoZiel");
        const el = document.querySelector(`.veto-mark[data-veto~="${p.id}"]`);
        if (el) { el.scrollIntoView({ block: "center", behavior: "smooth" }); el.classList.add("veto-blink"); setTimeout(() => el.classList.remove("veto-blink"), 2200); }
        else toast("Die Stelle wurde nicht automatisch gefunden – bitte anhand der Beschreibung suchen.", true, 6000);
      }
    };
    const w = $("[data-vpweg]", li); if (w) w.onclick = async () => { if (confirm("Punkt löschen?") && await tryApi("DELETE", `/api/audits/${aid}/veto/punkte/${p.id}`, undefined, "Gelöscht.")) { vetoAbzeichen(aid); neu(); } };
  });
}

async function vetoAuswerten(aid, body) {
  try {
    const r = await apiJob("POST", `/api/audits/${aid}/veto/auswerten`, body, "Veto-Rückmeldungen auswerten", "veto-alle");
    const teile = [`${r.punkte} Punkt(e) aus ${r.dateien} Rückmeldung(en)`];
    if (r.fehler.length) teile.push(`nicht lesbar: ${r.fehler.join("; ")}`);
    if (r.hinweise.length) teile.push(r.hinweise.join(" "));
    toast(teile.join(" – "), !!(r.fehler.length || r.hinweise.length), 9000);
  } catch (e) { toast(e.message, true, 8000); }
  vetoAbzeichen(aid);
}

function tabVeto(t) { return vetoBereich(t, S.audit.id); }

/* ---------------------------------------------------------------- Abzeichen an den Reitern */
async function vetoAbzeichen(aid) {
  let z;
  try { z = await api("GET", `/api/audits/${aid}/veto/zaehler`); } catch (e) { return; }
  if (!S.audit || S.audit.id !== aid) return;
  const r = document.querySelector(`#reiter a[href$="/veto"]`);
  if (r) {
    r.querySelectorAll(".veto-badge").forEach(x => x.remove());
    if (z.offen) r.insertAdjacentHTML("beforeend", `<span class="badge err veto-badge" title="offene Punkte der Veto-Prüfer">${z.offen}</span>`);
  }
  $$("#reiter a").forEach(x => {
    const k = (x.getAttribute("href") || "").split("/").pop();
    x.querySelectorAll(".veto-mini").forEach(y => y.remove());
    if (k !== "veto" && z.ziel[k]) x.insertAdjacentHTML("beforeend", `<span class="veto-mini" title="${z.ziel[k]} offene(r) Veto-Punkt(e)">⚑${z.ziel[k]}</span>`);
  });
  $$("#doktabs a").forEach(x => {
    const m = /\/dok-(\d+)$/.exec(x.getAttribute("href") || "");
    x.querySelectorAll(".veto-mini").forEach(y => y.remove());
    if (m && z.dok[m[1]]) x.insertAdjacentHTML("beforeend", `<span class="veto-mini" title="${z.dok[m[1]]} offene(r) Veto-Punkt(e) in diesem Dokument">⚑${z.dok[m[1]]}</span>`);
  });
}

/* ---------------------------------------------------------------- Hinweis im Arbeitsblatt */
async function vetoHinweis(aid, tab) {
  const box = $("#veto-hinweis");
  if (!box) return;
  box.innerHTML = "";
  if (!tab || tab === "veto" || tab.startsWith("dok-") || tab.startsWith("erz-")) return;
  let ps, ls = [];
  try { [ps, ls] = await Promise.all([api("GET", `/api/audits/${aid}/veto/ziel/${tab}`), api("GET", `/api/veto/lehren?ziel=${encodeURIComponent(tab)}`).catch(() => [])]); }
  catch (e) { return; }
  if (!S.audit || S.audit.id !== aid || S.tab !== tab) return;
  box.innerHTML = ls.length ? vetoLehrenHinweis(ls) : "";
  if (!ps.length) return;
  // Punkte, die zu einem Dokument gehören, stehen dort; hier nur die übrigen ausführlich
  box.insertAdjacentHTML("afterbegin", `<div class="card veto-banner"><b>⚑ ${ps.length} offene(r) Punkt(e) der Veto-Prüfer zu diesem Arbeitsblatt</b>
    <a class="klein" href="#/audit/${aid}/veto" style="margin-left:8px">Veto-Prozess öffnen</a>
    <ul class="veto-kurz">${ps.map(p => `<li data-vp="${p.id}">${esc(p.beanstandung || "")}${p.korrektur ? ` <span class="muted">→ ${esc(p.korrektur)}</span>` : ""}
      ${p.dokument_datei ? ` <a class="klein" href="#/audit/${aid}/dok-${p.doc_id}" data-vpzeige="${p.id}">(${esc(kurzName(p.dokument_datei))})</a>` : ""}
      <button type="button" class="mini" data-vpst="korrigiert">✓ korrigiert</button></li>`).join("")}</ul></div>`);
  $$("[data-vp]", box).forEach(li => {
    const p = ps.find(x => x.id === +li.dataset.vp);
    $("[data-vpst]", li).onclick = () => vetoStatusKnopf(aid, p, "korrigiert", () => vetoHinweis(aid, tab));
    const z = $("[data-vpzeige]", li); if (z) z.onclick = () => sessionStorage.setItem("vetoZiel", String(p.id));
  });
}

/* ---------------------------------------------------------------- Anzeige im Dokument */
// Liste oben im Dokumentreiter
function vetoKopf(v, kopf, aid, neuLaden) {
  const ps = v.veto || [];
  kopf.querySelectorAll(".veto-banner, .veto-lehren-hinweis").forEach(x => x.remove());
  if ((v.veto_lehren || []).length) kopf.insertAdjacentHTML("beforeend", vetoLehrenHinweis(v.veto_lehren));
  if (!ps.length) return;
  kopf.insertAdjacentHTML("beforeend", `<div class="card veto-banner"><b>⚑ ${ps.length} offene(r) Punkt(e) der Veto-Prüfer</b>
    <span class="muted klein">– im Dokument rot markiert; nach dem Korrigieren abhaken.</span>
    <a class="klein" href="#/audit/${aid}/veto" style="margin-left:8px">Veto-Prozess öffnen</a>
    <ol class="veto-kurz">${ps.map(p => `<li data-vp="${p.id}"><a href="#" data-vpspring="${p.id}">${esc(p.beanstandung || "")}</a>
      ${p.korrektur ? `<div class="klein">→ ${esc(p.korrektur)}</div>` : ""}
      ${p.zitat ? `<div class="klein muted">Stelle: „${esc(p.zitat.length > 160 ? p.zitat.slice(0, 160) + " …" : p.zitat)}“</div>` : ""}
      <div class="row" style="gap:6px;margin-top:2px"><button type="button" class="mini" data-vpst="korrigiert">✓ korrigiert</button>
        <button type="button" class="mini sekundaer" data-vpst="abgelehnt">✗ nicht ändern</button>
        <span class="muted klein">${p.pruefer ? esc(p.pruefer) : ""}</span><span class="klein warn-text" data-vpnf="${p.id}"></span></div></li>`).join("")}</ol></div>`);
  const b = kopf.querySelector(".veto-banner");
  $$("[data-vp]", b).forEach(li => {
    const p = ps.find(x => x.id === +li.dataset.vp);
    $$("[data-vpst]", li).forEach(k => k.onclick = () => vetoStatusKnopf(aid, p, k.dataset.vpst, neuLaden));
    $("[data-vpspring]", li).onclick = ev => { ev.preventDefault(); vetoSpringen(p.id, true); };
  });
}

function vetoSpringen(pid, blinken) {
  const el = document.querySelector(`#dok-vorschau [data-veto~="${pid}"], #dok-felder [data-veto~="${pid}"]`);
  if (!el) { toast("Die Stelle wurde im Dokument nicht gefunden – bitte anhand der Beschreibung suchen.", true, 6000); return false; }
  el.scrollIntoView({ block: "center", behavior: "smooth" });
  if (blinken) { el.classList.add("veto-blink"); setTimeout(() => el.classList.remove("veto-blink"), 2200); }
  return true;
}

// Felder und Absätze in Vorschau und Feldliste rot markieren
function vetoMarkieren(v, vs) {
  const ps = v.veto || [];
  if (!ps.length) return;
  const setze = (el, p) => {
    el.classList.add("veto-mark");
    const ids = new Set((el.dataset.veto || "").split(" ").filter(Boolean)); ids.add(String(p.id));
    el.dataset.veto = [...ids].join(" ");
    el.title = (el.title ? el.title + "\n" : "") + "⚑ Veto: " + (p.beanstandung || "");
  };
  for (const p of ps) {
    let gefunden = false;
    if (p.feld) {
      $$(`.ff[data-n="${CSS.escape(p.feld)}"]`, vs).forEach(el => { setze(el, p); gefunden = true; });
      $$(`#dok-felder .feld[data-feld="${CSS.escape(p.feld)}"]`).forEach(el => { setze(el, p); gefunden = true; });
    }
    const z = vetoNorm(p.zitat);
    if (!gefunden && z.length >= 6) {
      const kern = z.slice(0, 80);
      const kandidaten = $$(".vs-body p, .vs-body td", vs).filter(el => !el.querySelector("p, td"));
      const treffer = kandidaten.filter(el => { const t = vetoNorm(el.textContent); return t.length >= 4 && (t.includes(kern) || (t.length >= 12 && z.includes(t))); });
      treffer.slice(0, 3).forEach(el => { setze(el, p); gefunden = true; });
    }
    const nf = document.querySelector(`#dok-kopf [data-vpnf="${p.id}"]`);
    if (nf && vs.querySelector(".vs-body")) nf.textContent = gefunden ? "" : "Stelle nicht automatisch gefunden – bitte anhand der Beschreibung suchen";
    if (gefunden) {
      const erstes = vs.querySelector(`[data-veto~="${p.id}"]`);
      if (erstes && !erstes.querySelector(".veto-fahne")) erstes.insertAdjacentHTML("afterbegin", `<span class="veto-fahne" title="${esc(p.beanstandung || "")}">⚑</span>`);
    }
  }
  const ziel = sessionStorage.getItem("vetoZiel");
  if (ziel && ps.some(p => String(p.id) === ziel)) { sessionStorage.removeItem("vetoZiel"); setTimeout(() => vetoSpringen(+ziel, true), 150); }
}

/* ---------------------------------------------------------------- Transferaudit */
async function vetoTransferMarken(aid) {
  let ps;
  try { ps = await api("GET", `/api/audits/${aid}/veto/ziel/transfer`); } catch (e) { return; }
  $$(".veto-mark[data-veto]").forEach(el => { el.classList.remove("veto-mark"); delete el.dataset.veto; });
  for (const p of ps) {
    if (!p.feld) continue;
    const k = CSS.escape(p.feld);
    $$(`[data-tr="${k}"], [data-trf="${k}"], .ff[data-n="TR:${k}"], .ff[data-n^="TR:${k}="]${p.feld === "begruendung" ? ", [data-trbegr]" : ""}`).forEach(el => {
      const ziel = el.closest(".tr-feld") || el;
      ziel.classList.add("veto-mark");
      ziel.dataset.veto = String(p.id);
      ziel.title = "⚑ Veto: " + (p.beanstandung || "");
    });
  }
}

/* ---------------------------------------------------------------- Lehren (Ben, 21.12.2026: „aus den Fehlern lernen“) */
function vetoLehrenHinweis(ls) {
  const offen = ls.length <= 5 || localStorage.getItem("vetoLehrenOffen") === "1";
  return `<details class="card veto-lehren-hinweis" ${offen ? "open" : ""}><summary><b>💡 ${ls.length} Hinweis(e) aus früheren Veto-Prüfungen</b>
    <span class="muted klein">– diese Fehler kamen schon vor; bitte hier vermeiden</span></summary>
    <ul class="veto-kurz">${ls.map(l => `<li>${esc(l.regel)}${l.anzahl > 1 ? ` <span class="badge warn" title="so oft beanstandet">${l.anzahl}×</span>` : ""}</li>`).join("")}</ul></details>`;
}

function vetoLehrenHtml(D) {
  const ls = D.lehren || [];
  const k = D.ki_lehre || {};
  return `<div class="row"><h3 style="margin:0">📚 Lehren für alle Audits</h3><span class="badge">${ls.filter(l => l.aktiv !== false).length} aktiv</span><span class="spacer"></span>
      <button type="button" class="mini ghost" id="veto-lehre-neu">＋ Lehre</button></div>
    <p class="muted klein">Jeder Punkt, den du als „✓ korrigiert“ abhakst, wird zu einer allgemeinen Regel ohne Kundennamen (${k.bereit ? (k.anbieter === "claude" ? "formuliert von Claude" : "formuliert von der lokalen KI") : "ohne KI: die Beanstandung selbst"}).
      Aktive Lehren gehen in jede KI-Anfrage aller offenen und neuen Audits ein (Feststellungen, Formulierungen, Zusammenfassungen, Validieren)
      und stehen als Hinweis oben im passenden Dokument bzw. Arbeitsblatt. Text und Bereich kannst du hier ändern.</p>
    ${ls.length ? `<table class="kompakt veto-lehren"><thead><tr><th>Aktiv</th><th>Lehre</th><th>Bereich / Dokument</th><th>Herkunft</th><th></th></tr></thead><tbody>
      ${ls.map(l => `<tr data-vl="${esc(l.id)}" class="${l.aktiv === false ? "aus" : ""}">
        <td><input type="checkbox" data-vlaktiv ${l.aktiv === false ? "" : "checked"} title="In KI-Anfragen und Hinweisen verwenden"></td>
        <td><textarea data-vlregel rows="2" style="width:100%">${esc(l.regel)}</textarea></td>
        <td><input data-vlbereich value="${esc(l.bereich || "")}" placeholder="allgemein" style="width:14em"></td>
        <td class="klein muted" title="${esc((l.quellen || []).map(q => `${q.datum} ${q.organisation}: ${q.text}`).join("\n"))}">${l.anzahl > 1 ? `<span class="badge warn">${l.anzahl}× beanstandet</span><br>` : ""}${esc((l.quellen || []).slice(-1).map(q => `${deDatum(q.datum)} · ${q.organisation}`).join("") || (l.von_hand ? "von Hand" : ""))}</td>
        <td><button type="button" class="mini ghost" data-vlweg title="Lehre löschen">🗑</button></td></tr>`).join("")}</tbody></table>`
      : `<p class="muted">Noch keine Lehren. Sie entstehen, sobald du Veto-Punkte als korrigiert abhakst.</p>`}`;
}

function vetoLehrenEreignisse(box, neu) {
  if (!box) return;
  const setze = async (id, body, msg) => { try { await api("PUT", `/api/veto/lehren/${id}`, body); if (msg) toast(msg); } catch (e) { toast(e.message, true, 6000); } };
  $$("[data-vl]", box).forEach(tr => {
    const id = tr.dataset.vl;
    $("[data-vlaktiv]", tr).onchange = e => { tr.classList.toggle("aus", !e.target.checked); setze(id, { aktiv: e.target.checked }, e.target.checked ? "Lehre aktiv." : "Lehre ausgeschaltet."); };
    $("[data-vlregel]", tr).onchange = e => setze(id, { regel: e.target.value }, "Lehre gespeichert.");
    $("[data-vlbereich]", tr).onchange = e => setze(id, { bereich: e.target.value }, "Bereich gespeichert.");
    $("[data-vlweg]", tr).onclick = async () => { if (confirm("Lehre löschen? Sie gilt dann für kein Audit mehr.") && await tryApi("DELETE", `/api/veto/lehren/${id}`, undefined, "Gelöscht.")) neu(); };
  });
  $("#veto-lehre-neu", box).onclick = async () => {
    const r = prompt("Neue Lehre für alle Audits (allgemein formuliert, ohne Kundennamen):");
    if (!r || !r.trim()) return;
    const b = prompt("Bereich bzw. Dokument (z. B. Auditbericht, Auditplan, A00F261) – leer = allgemein:", "") || "";
    if (await tryApi("POST", "/api/veto/lehren", { regel: r.trim(), bereich: b.trim() }, "Lehre angelegt.")) neu();
  };
}
