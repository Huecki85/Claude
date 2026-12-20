/* ================================================================ Startmaske (Ben, 18.12.2026)
   Dashboard und Übersicht der Unternehmen je Zertifizierungsstelle. Unternehmen anklicken → neues Audit anlegen
   oder bestehendes ansehen. Im Unternehmen/Audit oben eine Reiterleiste mit den Jahren; ganz links das aktuelle Jahr.
   Ein Unternehmen = alle Audits mit gleichem Organisationsnamen bei derselben Zertifizierungsstelle (app/unternehmen.py). */

const firmaLink = (stelle, key, jahr) => `#/unternehmen/${stelle}/${encodeURIComponent(key)}${jahr ? "/" + jahr : ""}`;
const auditLink = (x, tab) => x.art === "transfer" ? `#/transfer/${x.id}` : `#/audit/${x.id}${tab ? "/" + tab : ""}`;
// Ben (20.12.2026): „Transfer“ ist die Art des Audits, kein Status – Transferaudits haben dieselben Status wie alle Audits
const statusBadge = x => {
  const ok = x.art === "transfer" ? !["", "Entwurf", "Stammdaten bestätigt"].includes(x.status || "") : x.phase === "angelegt";
  return `<span class="badge ${ok ? "ok" : "warn"}">${esc(x.status || "Entwurf")}</span>`;
};
const artStatus = x => (x.art === "transfer" ? `<span class="muted klein" title="Art des Audits">Transfer</span> ` : "") + statusBadge(x);
const zeitraumText = x => x.von ? (x.bis && x.bis !== x.von ? `${deDatum(x.von)} – ${deDatum(x.bis)}` : deDatum(x.von)) : "";

async function renderDashboard(el) {
  let U;
  try { U = await api("GET", "/api/unternehmen"); } catch (e) { el.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  const k = U.kennzahlen;
  const kachel = (titel, wert, zusatz = "") => `<div class="kachel"><div class="muted klein">${titel}</div><div class="kachel-wert">${wert}</div>${zusatz ? `<div class="muted klein">${zusatz}</div>` : ""}</div>`;
  const termine = U.termine.length ? `<table class="klein"><thead><tr><th>Termin</th><th>Unternehmen</th><th>Stelle</th><th>Status</th></tr></thead><tbody>
      ${U.termine.map(x => `<tr class="klickbar" data-href="${auditLink(x)}"><td>${zeitraumText(x)}</td><td><b>${esc(x.organisation)}</b></td>
        <td><span class="badge">${x.stelle}</span></td><td>${statusBadge(x)}</td></tr>`).join("")}</tbody></table>`
    : `<div class="leer">Keine anstehenden Audittermine.</div>`;
  const spalte = stelle => {
    const L = U.stellen[stelle] || [];
    return `<div class="card firmen-spalte" data-stelle="${stelle}">
      <div class="row"><h2 style="margin:0">${stelle} <span class="muted klein">${L.length} Unternehmen</span></h2><span class="spacer"></span>
        <button type="button" class="sekundaer mini" data-neu-stelle="${stelle}">+ Neues Unternehmen</button></div>
      ${L.length ? `<table class="firmen-tabelle"><thead><tr><th>Unternehmen</th><th>Audit ${U.jahr}</th><th>Nächster Termin</th><th>Jahre</th></tr></thead><tbody>
        ${L.map(f => {
          const akt = f.aktuell[0];
          return `<tr class="klickbar" data-href="${firmaLink(f.stelle, f.key)}" data-such="${esc(f.name.toLowerCase())}">
            <td><b>${esc(f.name)}</b>${f.offene_pruefungen ? ` <span class="badge err" title="Abweichungen zwischen Word und App">${f.offene_pruefungen} prüfen</span>` : ""}</td>
            <td>${akt ? artStatus(akt) + (f.aktuell.length > 1 ? ` <span class="muted klein">+${f.aktuell.length - 1}</span>` : "") : `<span class="muted klein">noch keins</span>`}</td>
            <td>${f.naechster_termin ? deDatum(f.naechster_termin) : ""}</td>
            <td class="jahr-chips">${f.jahre.filter(j => f.audits.some(x => x.jahr === j)).map(j => `<span class="chip ${j === U.jahr ? "aktuell" : ""}">${j}</span>`).join("")}</td></tr>`;
        }).join("")}</tbody></table>` : `<div class="leer">Noch keine ${stelle}-Unternehmen.</div>`}
    </div>`;
  };
  el.innerHTML = `
    <div class="kacheln dashboard">
      ${kachel("Unternehmen", k.unternehmen.TNC + k.unternehmen.DQS, `TNC ${k.unternehmen.TNC} · DQS ${k.unternehmen.DQS}`)}
      ${kachel(`Audits ${U.jahr}`, k.audits_jahr)}
      ${kachel("In Vorbereitung", k.in_vorbereitung, "Entwurf, bestätigt, angelegt")}
      ${kachel("In Durchführung", k.in_durchfuehrung)}
      ${kachel("Bericht in Arbeit", k.bericht)}
      ${kachel("Offene Prüfungen", k.offene_pruefungen, "Abweichungen Word ↔ App")}
    </div>
    <div class="card"><h2 style="margin-top:0">Nächste Audittermine</h2>${termine}</div>
    <div class="row" style="margin:4px 0 10px"><input id="firmen-suche" placeholder="Unternehmen suchen …" style="max-width:420px"></div>
    <div class="firmen-raster">${spalte("TNC")}${spalte("DQS")}</div>
    ${U.ohne_organisation.length ? `<div class="card"><h2 style="margin-top:0">Entwürfe ohne Organisation</h2>
      <p class="muted klein">Sobald im Stammdatenblatt die Organisation steht, erscheint das Audit beim Unternehmen.</p>
      <table class="klein"><tbody>${U.ohne_organisation.map(x => `<tr class="klickbar" data-href="${auditLink(x)}">
        <td>${x.art === "transfer" ? "Transferaudit" : "Audit"} · <span class="badge">${x.stelle}</span></td><td>${statusBadge(x)}</td>
        <td class="muted">angelegt für ${x.jahr} · zuletzt ${deZeit(x.updated_at)}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
  $$("[data-href]", el).forEach(tr => tr.onclick = () => (location.hash = tr.dataset.href));
  $$("[data-neu-stelle]", el).forEach(b => b.onclick = () => neuesAuditWaehlen(b.dataset.neuStelle));
  $("#firmen-suche", el).oninput = ev => {
    const q = ev.target.value.trim().toLowerCase();
    $$(".firmen-tabelle tr[data-such]", el).forEach(tr => (tr.hidden = !!q && !tr.dataset.such.includes(q)));
  };
}

/* Jahresreiter: ganz links das aktuelle Jahr (vorausgewählt), dann die früheren Jahre absteigend.
   Ein Jahr mit genau einem Audit führt direkt dorthin (im Audit auf denselben Reiter), sonst zum Unternehmen. */
function jahresleisteHtml(f, aktivJahr, tab) {
  const jahre = f.jahre.map(j => {
    const L = f.audits.filter(x => x.jahr === j);
    const href = L.length === 1 && tab !== undefined ? auditLink(L[0], L[0].art === "transfer" ? "" : tab) : firmaLink(f.stelle, f.key, j);
    const titel = L.length ? `${L.length} Audit${L.length > 1 ? "s" : ""} ${j}` : `${j}: noch kein Audit – hier anlegen`;
    return `<a href="${href}" class="${j === aktivJahr ? "aktiv" : ""} ${L.length ? "" : "leer"}" title="${esc(titel)}">${j}${L.length > 1 ? ` <span class="muted klein">(${L.length})</span>` : ""}</a>`;
  }).join("");
  return `<span class="reihe-titel">Auditjahr</span>${jahre}
    <a href="${firmaLink(f.stelle, f.key, aktivJahr)}" class="firma-link" title="Alle Audits dieses Unternehmens">🏢 ${esc(f.name)} · ${f.stelle}</a>`;
}

async function ladeJahresleiste(el) {
  if (!el || !S.audit || !(S.audit.stammdaten.Organisation || "").trim()) return;
  const aid = S.audit.id;
  let f;
  try { f = await api("GET", `/api/audits/${aid}/unternehmen`); } catch (e) { return; }
  if (!f || !f.jahre || !S.audit || S.audit.id !== aid || !el.isConnected) return;
  el.innerHTML = jahresleisteHtml(f, f.audit_jahr, S.tab || "stammdaten");
  el.hidden = false;
}

async function renderFirma(stelle, key, jahr) {
  let f;
  try { f = await api("GET", `/api/unternehmen/firma?${new URLSearchParams({ stelle, key })}`); }
  catch (e) { toast(e.message, true); location.hash = "#/"; return; }
  jahr = /^\d{4}$/.test(jahr) ? jahr : f.jahr;       // vorausgewählt: aktuelles Jahr
  if (!f.jahre.includes(jahr)) f.jahre.push(jahr);
  document.title = `${f.name} – Auditmanager`;
  const imJahr = f.audits.filter(x => x.jahr === jahr);
  const vorlage = f.audits.find(x => x.art !== "transfer") || f.audits[0];
  const zeile = x => `<tr class="klickbar" data-href="${auditLink(x)}"><td><b>${x.jahr}</b></td>
    <td>${x.art === "transfer" ? "Transferaudit" : esc(x.auditart || "Audit")}</td><td>${zeitraumText(x)}</td><td>${esc(x.standards)}</td>
    <td>${statusBadge(x)}${x.archiviert ? ` <span class="badge">Archiv</span>` : ""}${x.offene_pruefungen ? ` <span class="badge err">${x.offene_pruefungen} prüfen</span>` : ""}</td>
    <td class="muted">${deZeit(x.updated_at)}</td></tr>`;
  app().innerHTML = `
    <div class="row" style="margin-bottom:6px"><a href="#/">← Startseite</a></div>
    <h1 style="margin-bottom:4px">${esc(f.name)} <span class="badge">${f.stelle}</span></h1>
    <nav class="tabs jahre">${jahresleisteHtml(f, jahr)}</nav>
    <div class="card">
      <div class="row"><h2 style="margin:0">Audit ${jahr}</h2><span class="spacer"></span>
        <button type="button" id="firma-neu">${imJahr.length ? `Weiteres Audit für ${jahr} anlegen` : `Neues Audit für ${jahr} anlegen`}</button></div>
      ${imJahr.length ? `<table style="margin-top:10px"><thead><tr><th>Jahr</th><th>Auditart</th><th>Zeitraum</th><th>Standards</th><th>Status</th><th>Zuletzt</th></tr></thead>
        <tbody>${imJahr.map(zeile).join("")}</tbody></table>
        <p class="muted klein">Audit anklicken, um es zu öffnen.</p>`
        : `<p class="muted">Für ${jahr} gibt es noch kein Audit. „Neues Audit für ${jahr} anlegen“ übernimmt Name, Anschrift und Ansprechpartner
          aus dem letzten Audit${vorlage ? ` (${vorlage.jahr})` : ""}; Termine, Standards und Zeiten kommen wie gewohnt aus Beauftragung und Kalkulation.</p>`}
    </div>
    <div class="card"><h2 style="margin-top:0">Alle Audits von ${esc(f.name)}</h2>
      <table><thead><tr><th>Jahr</th><th>Auditart</th><th>Zeitraum</th><th>Standards</th><th>Status</th><th>Zuletzt</th></tr></thead>
      <tbody>${f.audits.map(zeile).join("")}</tbody></table></div>`;
  $$("[data-href]", app()).forEach(tr => tr.onclick = () => (location.hash = tr.dataset.href));
  $("#firma-neu").onclick = async ev => {
    ev.target.disabled = true;
    const a = await tryApi("POST", "/api/audits", { zertstelle: f.stelle, organisation: f.name, jahr, vorlage: vorlage ? vorlage.id : "" },
      `Neues Audit ${jahr} für ${f.name} angelegt`);
    if (a) location.hash = `#/audit/${a.id}/stammdaten`; else ev.target.disabled = false;
  };
}
