"use strict";
/* Auditmanager – Bedienoberfläche (ohne externe Bibliotheken). */

const S = { cfg: null, audit: null, tab: "stammdaten", syncTimer: null, letzteSync: null, auditListe: [] };
const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const app = () => $("#app");

function esc(v) {
  return String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function deDatum(iso) {
  if (!iso) return "";
  const m = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})/);
  return m ? `${m[3]}.${m[2]}.${m[1]}` : String(iso);
}
/* Deutsches Datum (TT.MM.JJJJ) -> ISO; null bei ungültiger Eingabe, "" bei leerer Eingabe */
function isoAusDe(s) {
  s = String(s || "").trim();
  if (!s) return "";
  let m = s.match(/^(\d{1,2})\.(\d{1,2})\.(\d{2}|\d{4})$/);
  if (m) {
    let j = +m[3]; if (j < 100) j += 2000;
    const d = new Date(j, +m[2] - 1, +m[1]);
    if (d.getMonth() !== +m[2] - 1) return null;
    return `${j}-${String(+m[2]).padStart(2, "0")}-${String(+m[1]).padStart(2, "0")}`;
  }
  m = s.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  return m ? s : null;
}
function datumInput(attr, v) {
  return `<input ${attr} data-datum="1" value="${esc(deDatum(v))}" placeholder="TT.MM.JJJJ" inputmode="numeric" autocomplete="off">`;
}

/* Kleiner Kalender für alle Datumsfelder TT.MM.JJJJ (Ben, 14.12.2026): öffnet beim Anklicken/Fokus,
   Tippen bleibt möglich. Auswahl setzt das Feld und löst „input“ + „change“ aus – gespeichert wird wie beim Tippen. */
const KAL = { el: null, input: null, jahr: 0, monat: 0 };
const KAL_MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];
function kalIso(j, m, t) { return `${j}-${String(m + 1).padStart(2, "0")}-${String(t).padStart(2, "0")}`; }
function kalenderZu() {
  if (KAL.el) KAL.el.remove();
  KAL.el = null; KAL.input = null;
}
function kalenderSetzen(iso) {
  const i = KAL.input;
  if (!i) return;
  i.value = iso ? deDatum(iso) : "";
  i.dispatchEvent(new Event("input", { bubbles: true }));
  i.dispatchEvent(new Event("change", { bubbles: true }));
  kalenderZu();
  i.focus({ preventScroll: true });
  KAL.unterdruecken = i;   // Fokus zurück: nicht sofort wieder öffnen
}
function kalenderLage() {
  if (!KAL.el || !KAL.input) return;
  const r = KAL.input.getBoundingClientRect(), h = KAL.el.offsetHeight, w = KAL.el.offsetWidth;
  if (r.bottom < 0 || r.top > innerHeight) return kalenderZu();
  const oben = r.bottom + h + 6 > innerHeight && r.top - h - 6 > 0;
  KAL.el.style.top = `${oben ? r.top - h - 4 : r.bottom + 4}px`;
  KAL.el.style.left = `${Math.max(4, Math.min(r.left, innerWidth - w - 8))}px`;
}
function kalenderMalen() {
  const k = KAL.el;
  if (!k) return;
  const gewaehlt = isoAusDe(KAL.input.value) || "";
  const h = new Date(), heute = kalIso(h.getFullYear(), h.getMonth(), h.getDate());
  const erster = new Date(KAL.jahr, KAL.monat, 1), tage = new Date(KAL.jahr, KAL.monat + 1, 0).getDate();
  const vorne = (erster.getDay() + 6) % 7;   // Montag zuerst
  let zellen = "";
  for (let i = 0; i < vorne; i++) zellen += "<span></span>";
  for (let t = 1; t <= tage; t++) {
    const iso = kalIso(KAL.jahr, KAL.monat, t), wt = (vorne + t - 1) % 7;
    zellen += `<button type="button" data-kaltag="${iso}" class="${iso === gewaehlt ? "gewaehlt" : ""} ${iso === heute ? "heute" : ""} ${wt >= 5 ? "we" : ""}">${t}</button>`;
  }
  k.innerHTML = `<div class="kal-kopf"><button type="button" data-kalschritt="-1" title="Vormonat">‹</button>
      <b>${KAL_MONATE[KAL.monat]} ${KAL.jahr}</b><button type="button" data-kalschritt="1" title="Nächster Monat">›</button></div>
    <div class="kal-wt"><span>Mo</span><span>Di</span><span>Mi</span><span>Do</span><span>Fr</span><span>Sa</span><span>So</span></div>
    <div class="kal-tage">${zellen}</div>
    <div class="kal-fuss"><button type="button" data-kalheute>Heute</button><button type="button" data-kalleer>Leeren</button></div>`;
  kalenderLage();
}
function kalenderZeigen(input) {
  if (KAL.input === input && KAL.el) return;
  kalenderZu();
  const iso = isoAusDe(input.value), d = iso ? new Date(iso + "T12:00") : new Date();
  KAL.input = input; KAL.jahr = d.getFullYear(); KAL.monat = d.getMonth();
  const k = KAL.el = document.createElement("div");
  k.className = "kalender";
  k.addEventListener("mousedown", e => e.preventDefault());   // Fokus bleibt im Feld
  k.addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.kaltag) kalenderSetzen(b.dataset.kaltag);
    else if (b.dataset.kalschritt) {
      KAL.monat += +b.dataset.kalschritt;
      if (KAL.monat < 0) { KAL.monat = 11; KAL.jahr--; } else if (KAL.monat > 11) { KAL.monat = 0; KAL.jahr++; }
      kalenderMalen();
    } else if (b.hasAttribute("data-kalheute")) { const h = new Date(); kalenderSetzen(kalIso(h.getFullYear(), h.getMonth(), h.getDate())); }
    else if (b.hasAttribute("data-kalleer")) kalenderSetzen("");
  });
  (input.closest("dialog") || document.body).appendChild(k);   // im offenen Dialog bleibt er sichtbar und klickbar
  kalenderMalen();
}
const kalFeld = el => el && el.matches && el.matches('input[data-datum="1"]') && !el.disabled && !el.readOnly;
document.addEventListener("focusin", e => {
  if (kalFeld(e.target)) {
    if (KAL.unterdruecken === e.target) { KAL.unterdruecken = null; return; }
    kalenderZeigen(e.target);
  } else if (KAL.el && !KAL.el.contains(e.target)) kalenderZu();
});
document.addEventListener("mousedown", e => {
  if (kalFeld(e.target)) { KAL.unterdruecken = null; if (!KAL.el || KAL.input !== e.target) setTimeout(() => kalenderZeigen(e.target)); return; }
  if (KAL.el && !KAL.el.contains(e.target)) kalenderZu();
});
document.addEventListener("input", e => {   // getipptes Datum: Kalender springt mit
  if (!KAL.el || e.target !== KAL.input) return;
  const iso = isoAusDe(e.target.value);
  if (iso) { const d = new Date(iso + "T12:00"); KAL.jahr = d.getFullYear(); KAL.monat = d.getMonth(); }
  kalenderMalen();
});
document.addEventListener("keydown", e => {
  if (!KAL.el) return;
  if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); kalenderZu(); }   // schließt nur den Kalender, nicht den Dialog
  else if (e.key === "Tab" || e.key === "Enter") kalenderZu();
}, true);
addEventListener("scroll", () => kalenderLage(), true);
addEventListener("resize", () => kalenderLage());
function deZeit(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleString("de-DE", { dateStyle: "medium", timeStyle: "short" });
}
function toast(msg, err = false, ms = 3500) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast" + (err ? " err" : ""); t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => (t.hidden = true), ms);
}

async function api(method, url, body) {
  const opt = { method, headers: { "X-Auditmanager": "1" } };
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(url, opt);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const e = new Error(data.fehler || `Fehler ${r.status}`);
    e.details = data.details; e.status = r.status;
    throw e;
  }
  if (method === "POST" && ERZEUGT_RX.test(url.split("?")[0])) dokReiterNachladen();
  return data;
}
// Ben (20.12.2026): Was ein Knopf in einem Arbeitsblatt erzeugt, erscheint danach unten in der Reihe „Dokumente“.
const ERZEUGT_RX = /\/(dqs-teilnehmerliste|planung\/dqs-export|dqs-prozesse\/export|abrechnung\/excel|workflow-doku|unterschriften\/erzeugen|iso-checkliste\/excel|nk-formulare)$/;
let _dokReiterT = null;
function dokReiterNachladen() {
  clearTimeout(_dokReiterT);
  _dokReiterT = setTimeout(() => { if (S.audit && $("#doktabs")) ladeDokReiter(); }, 400);
}

/* Hintergrundaufgaben (Ben, 14.12.2026): lange Aktionen laufen auf dem Server weiter, auch wenn du den Reiter
   wechselst oder die Seite neu lädst. Unten links zeigt eine Leiste, was läuft, und meldet, wenn etwas fertig ist. */
const JOBS = { warter: {}, tm: null, bekannt: {} };
async function apiJob(method, url, body, titel, schluessel = "") {
  const sep = url.includes("?") ? "&" : "?";
  const r = await api(method, `${url}${sep}job=${encodeURIComponent(titel)}&ziel=${encodeURIComponent(location.hash)}&schluessel=${encodeURIComponent(schluessel)}`, body);
  const p = new Promise((res, rej) => { JOBS.warter[r.job] = { res, rej }; });
  jobsPruefen();
  return p;
}
function jobLaeuft(schluessel) {
  return Object.values(JOBS.bekannt).some(j => j.status === "laeuft" && j.schluessel === schluessel);
}
async function jobsPruefen() {
  clearTimeout(JOBS.tm);
  let liste;
  try { liste = await api("GET", "/api/jobs"); } catch (e) { JOBS.tm = setTimeout(jobsPruefen, 4000); return; }
  for (const j of liste) {
    const vorher = JOBS.bekannt[j.id];
    JOBS.bekannt[j.id] = j;
    if (j.status === "laeuft") continue;
    if (vorher && vorher.status === "laeuft") dokReiterNachladen();   // z. B. Workflow-Doku fertig → Reiter unten
    if (vorher && vorher.status !== "laeuft" && vorher.gemeldet) { j.gemeldet = true; continue; }
    // fertig: Ergebnis an den Wartenden geben und melden
    const w = JOBS.warter[j.id];
    let voll = null;
    try { voll = await api("GET", `/api/jobs/${j.id}`); } catch (e) { voll = j; }
    if (w) {
      delete JOBS.warter[j.id];
      if (voll.status === "fertig") w.res(voll.ergebnis);
      else { const e = new Error(voll.fehler || "Fehler"); e.details = voll.details; e.status = voll.code; w.rej(e); }
    }
    j.gemeldet = true; j.fertigSeit = Date.now();
    if (location.hash !== j.ziel || !w) toast(`${voll.status === "fertig" ? "✓ Fertig" : "✗ Fehler"}: ${j.titel}${voll.status !== "fertig" ? " – " + voll.fehler : ""}`, voll.status !== "fertig", 8000);
    api("POST", `/api/jobs/${j.id}/gesehen`, {}).catch(() => {});
  }
  for (const id of Object.keys(JOBS.bekannt)) {   // vom Server entfernte und lange fertige ausblenden
    const j = JOBS.bekannt[id];
    if (j.status !== "laeuft" && Date.now() - (j.fertigSeit || 0) > 20000) delete JOBS.bekannt[id];
    else if (j.status === "laeuft" && !liste.some(x => x.id === id)) delete JOBS.bekannt[id];
  }
  jobsZeigen();
  if (Object.values(JOBS.bekannt).some(j => j.status === "laeuft") || Object.keys(JOBS.warter).length) JOBS.tm = setTimeout(jobsPruefen, 1500);
  else if (Object.keys(JOBS.bekannt).length) JOBS.tm = setTimeout(jobsPruefen, 5000);
}
function restzeit(s) {
  if (s == null) return "";
  if (s < 60) return "noch < 1 Min.";
  const m = Math.round(s / 60);
  return m < 60 ? `noch ca. ${m} Min.` : `noch ca. ${Math.floor(m / 60)} Std. ${m % 60} Min.`;
}
// Prozentbalken mit Prozentzahl und Restzeit (Ben, 14.12.2026); ohne bekannten Anteil ein laufender Balken
function jobBalken(j) {
  if (j.anteil == null) return `<span class="jobs-balken unbestimmt"><span></span></span>`;
  const p = Math.round(j.anteil * 100);
  return `<span class="jobs-balken"><span style="width:${p}%"></span></span><span class="jobs-prozent">${p} %${j.rest_s != null ? " · " + restzeit(j.rest_s) : ""}</span>`;
}
function jobsZeigen() {
  let el = $("#jobs");
  if (!el) { el = document.createElement("div"); el.id = "jobs"; document.body.appendChild(el); }
  const l = Object.values(JOBS.bekannt).sort((a, b) => String(a.start).localeCompare(String(b.start)));
  el.hidden = !l.length;
  const n = l.filter(j => j.status === "laeuft").length;
  el.innerHTML = `<div class="jobs-kopf">${n ? `<span class="jobs-spinner"></span> ${n} Aufgabe${n > 1 ? "n laufen" : " läuft"} im Hintergrund` : "Aufgaben erledigt"}</div>
    ${l.map(j => `<a href="${esc(j.ziel || "#")}" class="jobs-eintrag ${j.status}" title="${esc(j.fehler || "Zum Bereich wechseln")}">
      <span class="jobs-sym">${j.status === "laeuft" ? "⏳" : j.status === "fertig" ? "✓" : "✗"}</span><span>${esc(j.titel)}${j.status === "laeuft" && j.fortschritt ? `<br><span class="muted klein">${esc(j.fortschritt)}</span>` : ""}${j.status === "laeuft" ? jobBalken(j) : ""}</span></a>`).join("")}`;
}
setTimeout(jobsPruefen, 500);   // nach dem Laden: noch laufende Aufgaben (z. B. nach Neuladen) anzeigen

async function tryApi(method, url, body, okMsg) {
  try {
    const r = await api(method, url, body);
    if (okMsg) toast(okMsg);
    return r;
  } catch (e) {
    toast(e.message, true, 6000);
    throw e;
  }
}

// Stammdatenfelder je Zertifizierungsstelle: DQS-Audits zeigen nur die Felder aus dqs_stammdaten_felder,
// TNC-Audits keine reinen DQS-Felder (Ben, 15.12.2026)
const zertstelle = () => (S.audit && S.audit.zertstelle) || "TNC";
const felder = () => {
  const z = zertstelle(), alle = S.cfg.felder;
  if (z === "DQS" && S.cfg.dqs_stammdaten_felder) {
    const w = new Set(["Auditname", ...S.cfg.dqs_stammdaten_felder]);
    return alle.filter(f => w.has(f.key) || (f.stellen || []).includes("DQS"));
  }
  return alle.filter(f => !(f.stellen || []).length || f.stellen.includes(z));
};
const feldMap = () => Object.fromEntries(felder().map(f => [f.key, f]));
const istKritis = () => !!(S.audit && S.audit.art === "kritis");
const istPflicht = k => (istKritis() && S.cfg.pflichtfelder_kritis ? S.cfg.pflichtfelder_kritis : S.cfg.pflichtfelder).includes(k);
const KRITIS_UMFAENGE = { kritis: "KRITIS", sza: "SzA", kritis_sza: "KRITIS + SzA" };

/* ================================================================ Routing */
window.addEventListener("hashchange", () => { if (!/\/planung$/.test(location.hash)) document.body.classList.toggle("planvoll", false); });
window.addEventListener("hashchange", route);
$("#btn-overview").onclick = () => (location.hash = "#/");

// Rückgängig (Ben, 16.12.2026): letzte Schritte im geöffneten Audit zurücknehmen, z. B. versehentlich Gelöschtes
const undoAudit = () => (location.hash.match(/^#\/(?:audit|transfer)\/(\w+)/) || [])[1] || "";
const undoKnopf = () => { $("#btn-undo").hidden = !undoAudit(); };
window.addEventListener("hashchange", undoKnopf);
undoKnopf();
async function rueckgaengigDialog() {
  const aid = undoAudit();
  if (!aid) return;
  let L;
  try { L = await api("GET", `/api/audits/${aid}/rueckgaengig`); } catch (e) { return toast(e.message, true); }
  if (!L.schritte.length) return toast("Es gibt in diesem Audit nichts rückgängig zu machen.");
  const dlg = $("#modal"), form = $("#modal-form");
  const zeit = am => String(am || "").replace(/^(\d{4})-(\d\d)-(\d\d)[ T](\d\d:\d\d).*/, "$3.$2. $4");
  form.innerHTML = `<h2 style="margin-top:0">Rückgängig</h2>
    <p class="muted klein">Die letzten Schritte in diesem Audit, der neueste oben. „Bis hier“ nimmt den gewählten Schritt und alle neueren zurück.</p>
    <ol class="undo-liste">${L.schritte.map((x, i) => `<li><span class="muted klein">${esc(zeit(x.am))}</span> ${esc(x.beschreibung)}
      <button type="button" class="mini ${i ? "sekundaer" : ""}" data-undo="${x.gruppe}" data-n="${i + 1}">${i ? `Bis hier (${i + 1} Schritte)` : "Rückgängig"}</button></li>`).join("")}</ol>
    <div class="row"><span class="spacer"></span><button value="zu" class="sekundaer">Schließen</button></div>`;
  $$("[data-undo]", form).forEach(b => b.onclick = async () => {
    b.disabled = true;
    try {
      const r = await api("POST", `/api/audits/${aid}/rueckgaengig`, { bis: b.dataset.undo });
      dlg.close();
      toast(`Rückgängig gemacht: ${r.zurueckgenommen.join("; ")}${r.hinweise.length ? " – " + r.hinweise.join("; ") : ""}`, !!r.hinweise.length, 9000);
      if (r.auswirkung && typeof zeigeEintragAuswirkung === "function" && (r.auswirkung.dokumente || []).length) zeigeEintragAuswirkung("Rückgängig", r.auswirkung);
      route();
    } catch (e) { toast(e.message, true, 8000); b.disabled = false; }
  });
  dlg.returnValue = ""; dlg.onclose = null;
  if (!dlg.open) dlg.showModal();
}
$("#btn-undo").onclick = rueckgaengigDialog;
document.addEventListener("keydown", e => {
  if ((e.metaKey || e.ctrlKey) && !e.shiftKey && e.key.toLowerCase() === "z" && undoAudit() && !$("#modal").open
      && !e.target.closest("input, textarea, select, [contenteditable]")) { e.preventDefault(); rueckgaengigDialog(); }
});
$("#btn-settings").onclick = () => einstellungen();
$("#audit-switch").onchange = e => { if (e.target.value) location.hash = `#/audit/${e.target.value}/${S.tab || "stammdaten"}`; };

async function start() {
  S.cfg = await api("GET", "/api/config");
  route();
}

// Offenes Audit melden: macOS-Screenshots (⌘⇧3/4/5) werden diesem Audit zugeordnet (app/screenshots.py)
async function aktivMelden() {
  if (!S.audit) return;
  try {
    const r = await api("POST", `/api/audits/${S.audit.id}/aktiv`, { session: S.tab === "meinenotizen" ? (S.mnSession || "") : "" });
    if (r.uebernommen) {
      toast(`${r.uebernommen} Screenshot(s) übernommen – in „Meine Notizen“ und im Auditordner unter „Screenshots“`, false, 6000);
      if (S.tab === "meinenotizen") renderAudit();
    }
  } catch (e) { /* still: nächster Versuch in 10 s */ }
}
setInterval(aktivMelden, 10000);

async function route() {
  stopSync();
  const h = location.hash.replace(/^#\/?/, "").split("/");
  await ladeAuditListe();
  if (h[0] === "audit" && h[1]) {
    try {
      S.audit = await api("GET", `/api/audits/${h[1]}`);
    } catch (e) { toast(e.message, true); location.hash = "#/"; return; }
    localStorage.setItem("letztesAudit", S.audit.id);
    S.tab = h[2] || "stammdaten";
    zeigeAktiv();
    renderAudit();
    aktivMelden();
    if (S.audit.phase === "angelegt") startSync();
  } else {
    S.audit = null;
    zeigeAktiv();
    if (h[0] === "transfer") {
      if (h[1]) await renderTransfer(h[1]); else { location.hash = "#/"; return; }  // Transferaudits stehen in der Auditübersicht (Ben, 15.12.2026)
    } else if (h[0] === "unternehmen" && h[1] && h[2]) {
      await renderFirma(h[1], decodeURIComponent(h[2]), h[3] || "");   // Startmaske (Ben, 18.12.2026), startmaske.js
    } else if (h[0] === "einstellungen") {
      renderEinstellungen();
    } else if (h[0] === "changelog") {
      await renderChangelog();
    } else if (h[0] === "prompts") {
      await renderPrompts();
      if (h[1]) promptMarkieren(decodeURIComponent(h[1]));
    } else renderUebersicht();
  }
}

async function ladeAuditListe() {
  S.auditListe = await api("GET", "/api/audits");
  const sel = $("#audit-switch");
  sel.innerHTML = `<option value="">Audit wechseln …</option>` + S.auditListe.map(a =>
    `<option value="${a.id}">${esc(a.organisation || "(ohne Organisation)")} – ${esc(a.auditname || "Entwurf")}</option>`).join("");
}

/* Status direkt dort umstellen, wo er steht (Ben, 15.12.2026); vor dem Anlegen des Auditordners nur Anzeige */
function statusAuswahl(a) {
  const liste = (S.cfg && S.cfg.listen && S.cfg.listen.auditstatus) || [];
  const cls = a.phase === "angelegt" ? "ok" : "warn";
  if (a.phase !== "angelegt" || !liste.length)
    return `<span class="badge ${cls}" title="Der Status lässt sich erst nach dem Anlegen des Auditordners umstellen.">${esc(a.status)}</span>`;
  const opts = liste.includes(a.status) ? liste : [a.status, ...liste];
  return `<select class="status-wahl badge ${cls}" data-status-id="${a.id}" title="Status umstellen">${opts.map(x =>
    `<option ${x === a.status ? "selected" : ""}>${esc(x)}</option>`).join("")}</select>`;
}

function statusAuswahlVerbinden(root, nachher) {
  $$("[data-status-id]", root).forEach(sel => {
    sel.onclick = ev => ev.stopPropagation();
    sel.onchange = async ev => {
      ev.stopPropagation();
      const r = await tryApi("POST", `/api/audits/${sel.dataset.statusId}/status`, { status: sel.value }, `Status: ${sel.value}`);
      if (r && S.audit && S.audit.id === r.id) { S.audit = r; zeigeAktiv(); }
      if (nachher) nachher(r);
    };
  });
}

function zeigeAktiv() {
  const el = $("#active-audit");
  const sel = $("#audit-switch");
  if (!S.audit) { el.hidden = true; sel.value = ""; return; }
  const sd = S.audit.stammdaten;
  el.hidden = false;
  el.innerHTML = `Aktives Audit: <b>${esc(sd.Organisation || "(ohne Organisation)")}</b> · ${esc(sd.Auditname || "Entwurf")}`
    + (sd.Von ? ` · ${deDatum(sd.Von)}–${deDatum(sd.Bis)}` : "") + ` · ${statusAuswahl(S.audit)}`;
  statusAuswahlVerbinden(el);
  sel.value = S.audit.id;
  document.title = `${sd.Organisation || "Entwurf"} – Auditmanager`;
}

/* ================================================================ Übersicht */
async function renderUebersicht(filter = {}) {
  document.title = "Auditmanager";
  const status = S.cfg.listen.auditstatus;
  app().innerHTML = `
  <h1>Auditmanager</h1>
  ${startReiter("audits")}
  <!-- Ben (18.12.2026): Startmaske mit Dashboard und Unternehmen je Zertifizierungsstelle (startmaske.js) -->
  <div class="row" style="margin-bottom:10px"><span class="spacer"></span>
    ${localStorage.getItem("letztesAudit") && S.auditListe.find(a => a.id === localStorage.getItem("letztesAudit"))
      ? `<button class="sekundaer" id="zuletzt">Zuletzt bearbeitetes Audit öffnen</button>` : ""}
    <button id="neu">+ Neues Unternehmen / Audit</button></div>
  <div id="dashboard"><div class="muted">Dashboard wird geladen …</div></div>
  <details class="card alle-audits" id="alle-audits" ${localStorage.getItem("alleAuditsOffen") === "1" ? "open" : ""}>
  <summary><b>Alle Audits als Liste</b> <span class="muted klein">(Suche, Status, Archiv, Zert.-Stelle umstellen, löschen)</span></summary>
    <div class="row" style="margin-top:10px">
      <input id="suche" placeholder="Suchen: Organisation, Auditname, Standard, Auditnummer …" style="flex:2" value="${esc(filter.suche || "")}">
      <select id="status" style="flex:1"><option value="">Alle Status</option>${status.map(s => `<option ${filter.status === s ? "selected" : ""}>${esc(s)}</option>`).join("")}</select>
      <label class="row" style="gap:6px;flex:0 0 auto"><input type="checkbox" id="archiv" ${filter.archiv ? "checked" : ""}> Archiv</label>
    </div>
    <div id="liste" style="margin-top:12px"></div>
  </details>`;
  $("#alle-audits").ontoggle = () => localStorage.setItem("alleAuditsOffen", $("#alle-audits").open ? "1" : "0");
  renderDashboard($("#dashboard"));
  // Ben (15.12.2026): zuerst die Zertifizierungsstelle wählen. Alles Bisherige gilt für TNC; der DQS-Teil kommt später.
  $("#neu").onclick = () => neuesAuditWaehlen();
  if ($("#zuletzt")) $("#zuletzt").onclick = () => (location.hash = `#/audit/${localStorage.getItem("letztesAudit")}`);
  const lade = async () => {
    const q = new URLSearchParams({ suche: $("#suche").value, status: $("#status").value, archiv: $("#archiv").checked ? "1" : "0" });
    const [liste, trAlle] = await Promise.all([api("GET", "/api/audits?" + q), api("GET", "/api/transfer").catch(() => [])]);
    // Ben (15.12.2026): kein eigener Reiter „Transferaudits“ mehr – sie stehen hier mit, gekennzeichnet als TNC-Transferaudit
    const such = $("#suche").value.trim().toLowerCase();
    const trListe = $("#archiv").checked ? [] : trAlle.filter(x => (!$("#status").value || (x.status || "Entwurf") === $("#status").value)
      && (!such || `${x.organisation || ""} ${x.standards || ""} transferaudit`.toLowerCase().includes(such)));
    const trZeilen = trListe.map(x => `<tr class="klickbar" data-tr="${x.id}">
        <td><b>${esc(x.organisation || "(noch ohne Organisation)")}</b></td><td>Transferaudit</td><td></td><td>${esc(x.standards || "")}</td><td></td>
        <td><span class="badge" title="Transferaudits gehören zu TNC">TNC · Transfer</span></td>
        <td><span class="badge">${esc(x.status || "Entwurf")}</span> <span class="badge ${x.vollstaendig === x.pflicht ? "ok" : "warn"}" title="Pflichtdokumente">${x.vollstaendig} von ${x.pflicht} Pflichtdok.</span></td>
        <td class="muted">${deZeit(x.updated_at)}</td>
        <td class="loesch-zelle"><button type="button" class="ghost klein loesch-x" data-tr-loeschen="${x.id}" title="Transferaudit löschen (mit Rückfrage)">✕</button></td></tr>`).join("");
    $("#liste").innerHTML = liste.length || trListe.length ? `<table><thead><tr><th>Organisation</th><th>Auditname</th><th>Zeitraum</th>
      <th>Standard</th><th>Auditnr. (ZA)</th><th>Zert.-Stelle</th><th>Status</th><th>Zuletzt bearbeitet</th><th></th></tr></thead><tbody>
      ${liste.map(a => `<tr class="klickbar" data-id="${a.id}">
        <td><b>${esc(a.organisation || "(noch ohne Organisation)")}</b></td><td>${esc(a.auditname)}</td>
        <td>${a.von ? deDatum(a.von) + " – " + deDatum(a.bis) : ""}</td><td>${esc(a.standard === "---" ? "" : a.standard)}</td>
        <td>${esc(a.za)}</td>
        <td>${a.art === "kritis" ? `<span class="badge" title="KRITIS-Audits gehören zu TNC">TNC · KRITIS${a.variante && a.variante !== "kritis" ? " (" + esc(KRITIS_UMFAENGE[a.variante] || "") + ")" : ""}</span>`
          : `<select class="badge" data-zs-id="${a.id}" title="Zertifizierungsstelle umstellen">${["TNC", "DQS"].map(x =>
          `<option ${x === (a.zertstelle || "TNC") ? "selected" : ""}>${x}</option>`).join("")}</select>`}</td>
        <td>${statusAuswahl(a)}
          ${a.offene_pruefungen ? `<span class="badge err" title="Abweichungen zwischen Word und App">${a.offene_pruefungen} prüfen</span>` : ""}</td>
        <td class="muted">${deZeit(a.updated_at)}</td>
        <td class="loesch-zelle"><button type="button" class="ghost klein loesch-x" data-loeschen="${a.id}" title="Audit löschen (mit Rückfrage)">✕</button></td></tr>`).join("")}${trZeilen}</tbody></table>`
      : `<div class="leer">Keine Audits gefunden.</div>`;
    $$("#liste tr[data-tr]").forEach(tr => (tr.onclick = () => (location.hash = `#/transfer/${tr.dataset.tr}`)));
    $$("#liste [data-tr-loeschen]").forEach(b => b.onclick = async ev => {
      ev.stopPropagation();
      const x = trListe.find(y => y.id === b.dataset.trLoeschen);
      if (await auditLoeschen(x.id, x.organisation, "Transferaudit", x.folder)) lade();
    });
    $$("#liste tr[data-id]").forEach(tr => (tr.onclick = () => (location.hash = `#/audit/${tr.dataset.id}`)));
    statusAuswahlVerbinden($("#liste"), () => ladeAuditListe());
    $$("[data-zs-id]", $("#liste")).forEach(sel => {
      sel.onclick = ev => ev.stopPropagation();
      sel.onchange = async ev => {
        ev.stopPropagation();
        const r = await tryApi("POST", `/api/audits/${sel.dataset.zsId}/zertstelle`, { zertstelle: sel.value }, `Zertifizierungsstelle: ${sel.value}`);
        if (r && S.audit && S.audit.id === r.id) S.audit = r;
      };
    });
    $$("#liste [data-loeschen]").forEach(b => b.onclick = async ev => {
      ev.stopPropagation();
      const a = liste.find(x => x.id === b.dataset.loeschen);
      if (await auditLoeschen(a.id, a.organisation, a.auditname, a.folder)) { await ladeAuditListe(); lade(); }
    });
  };
  let t;
  $("#suche").oninput = () => { clearTimeout(t); t = setTimeout(lade, 200); };
  $("#status").onchange = lade; $("#archiv").onchange = lade;
  lade();
}

// Neues Audit für ein neues Unternehmen: zuerst die Zertifizierungsstelle (Ben, 15.12.2026); mit stelle direkt deren Auswahl
function neuesAuditWaehlen(stelle) {
  const dlg = $("#modal"), form = $("#modal-form");
  form.innerHTML = `<h2 style="margin-top:0">Neues Audit – für welche Zertifizierungsstelle?</h2>
    <div class="row" style="gap:12px;margin:16px 0">
      <button type="button" id="stelle-tnc" style="flex:1;padding:18px;font-size:1.1em">TNC</button>
      <button type="button" id="stelle-dqs" class="sekundaer" style="flex:1;padding:18px;font-size:1.1em">DQS</button></div>
    <div id="stelle-hinweis"></div>
    <div class="row"><span class="spacer"></span><button value="abbrechen" class="sekundaer">Abbrechen</button></div>`;
  // Ben (15.12.2026): unter TNC zweite Ebene – Audit oder Transferaudit
  $("#stelle-tnc", form).onclick = () => {
    form.innerHTML = `<h2 style="margin-top:0">TNC – was möchtest du anlegen?</h2>
      <div class="row" style="gap:12px;margin:16px 0">
        <button type="button" id="art-audit" style="flex:1;padding:18px;font-size:1.1em">Audit</button>
        <button type="button" id="art-transfer" style="flex:1;padding:18px;font-size:1.1em">Transferaudit</button>
        <button type="button" id="art-kritis" style="flex:1;padding:18px;font-size:1.1em">KRITIS-Audit</button></div>
      <div class="row"><button type="button" class="sekundaer" id="art-zurueck">← Zurück</button><span class="spacer"></span>
        <button value="abbrechen" class="sekundaer">Abbrechen</button></div>`;
    $("#art-audit", form).onclick = async () => {
      dlg.close();
      const a = await tryApi("POST", "/api/audits", { zertstelle: "TNC" });
      if (a) location.hash = `#/audit/${a.id}/stammdaten`;
    };
    $("#art-transfer", form).onclick = async () => {
      dlg.close();
      const a = await tryApi("POST", "/api/transfer");
      if (a) location.hash = `#/transfer/${a.id}`;
    };
    $("#art-zurueck", form).onclick = () => { dlg.close(); neuesAuditWaehlen(); };
    // Ben (18.12.2026): KRITIS-Audit (§ 8a BSIG) als dritte TNC-Auditart; SzA kann separat oder zusammen geprüft werden
    $("#art-kritis", form).onclick = () => {
      form.innerHTML = `<h2 style="margin-top:0">KRITIS-Audit – welcher Prüfumfang?</h2>
        <div class="row" style="gap:12px;margin:16px 0">${Object.entries(KRITIS_UMFAENGE).map(([k, l]) =>
          `<button type="button" data-umfang="${k}" style="flex:1;padding:18px;font-size:1.1em">${l}</button>`).join("")}</div>
        <p class="muted klein">Beim Anlegen entstehen im Auditordner „Dokumente BSI“ und „Dokumente TNC“; die Vorlagen aus
          „TNC/KRITIS“ werden passend vorausgewählt und zugeordnet. Der Umfang lässt sich im Stammdatenblatt noch ändern.</p>
        <div class="row"><button type="button" class="sekundaer" id="kr-zurueck">← Zurück</button><span class="spacer"></span>
          <button value="abbrechen" class="sekundaer">Abbrechen</button></div>`;
      $$("[data-umfang]", form).forEach(b => b.onclick = async () => {
        dlg.close();
        const a = await tryApi("POST", "/api/audits", { zertstelle: "TNC", art: "kritis", variante: b.dataset.umfang });
        if (a) location.hash = `#/audit/${a.id}/stammdaten`;
      });
      $("#kr-zurueck", form).onclick = () => { dlg.close(); neuesAuditWaehlen("TNC"); };
    };
  };
  // Ben (15.12.2026): DQS-Audit – Stammdatenblatt, Dokumentenübersicht und Dokumente (zuerst CF33 Remote-Audit)
  $("#stelle-dqs", form).onclick = async () => {
    dlg.close();
    const a = await tryApi("POST", "/api/audits", { zertstelle: "DQS" });
    if (a) location.hash = `#/audit/${a.id}/stammdaten`;
  };
  dlg.returnValue = ""; dlg.onclose = null;
  if (!dlg.open) dlg.showModal();
  if (stelle === "TNC") $("#stelle-tnc", form).click();
  else if (stelle === "DQS") $("#stelle-dqs", form).click();
}

/* ================================================================ Startseite: Reiter „Prompts“ (gilt für alle Audits) */
const startReiter = aktiv => `<nav class="tabs" style="margin-bottom:14px"><a href="#/" class="${aktiv === "audits" ? "aktiv" : ""}">Start</a>
  <a href="#/prompts" class="${aktiv === "prompts" ? "aktiv" : ""}">Prompts</a>
  <a href="#/einstellungen" class="${aktiv === "einstellungen" ? "aktiv" : ""}">Einstellungen</a>
  <a href="#/changelog" class="${aktiv === "changelog" ? "aktiv" : ""}">Change Log</a></nav>`;

/* ================================================================ Startseite: Reiter „Change Log“ (Ben, 16.12.2026)
   Alle Änderungen seit Projektbeginn (aus der Git-Historie erzeugt), je Eintrag der zugehörige Code. */
async function renderChangelog() {
  const m = app();
  document.title = "Change Log – Auditmanager";
  let D;
  try { D = await api("GET", "/api/changelog"); } catch (e) { m.innerHTML = `<h1>Change Log</h1>` + startReiter("changelog") + `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  const F = S.cl || (S.cl = { suche: "" });
  const tage = {};
  D.eintraege.forEach(e => (tage[e.datum.slice(0, 10)] = tage[e.datum.slice(0, 10)] || []).push(e));
  const worte = F.suche.toLowerCase().split(/\s+/).filter(Boolean);
  const passt = e => !worte.length || worte.every(w => [e.titel, e.text, e.hash, ...e.dateien.map(d => d.pfad)].join(" ").toLowerCase().includes(w));
  const zeile = e => `<li class="cl-eintrag">
      <div class="row" style="gap:8px;align-items:baseline"><span class="cl-zeit">${esc(e.datum.slice(11, 16))}</span>
        <b style="flex:1">${esc(e.titel)}</b>
        <button type="button" class="mini sekundaer" data-clcode="${esc(e.hash)}" title="Zugehörigen Code anzeigen">‹/› Code anzeigen</button></div>
      ${e.text ? `<div class="klein cl-text">${esc(e.text)}</div>` : ""}
      <div class="klein muted">${e.dateien.length} Datei(en): ${e.dateien.slice(0, 6).map(d => `${esc(d.pfad)} <span class="cl-plus">+${d.plus}</span> <span class="cl-minus">−${d.minus}</span>`).join(" · ")}${e.dateien.length > 6 ? " …" : ""} · ${esc(e.hash)}</div></li>`;
  const tagListe = Object.keys(tage).sort().reverse().map(tg => {
    const l = tage[tg].filter(passt);
    return l.length ? `<div class="card"><h3 style="margin-top:0">${esc(deDatum(tg))} <span class="badge grau">${l.length}</span></h3><ul class="cl-liste">${l.map(zeile).join("")}</ul></div>` : "";
  }).join("");
  m.innerHTML = `<h1>Change Log</h1>` + startReiter("changelog") + `
    <div class="card"><div class="row" style="gap:10px">
      <span class="muted klein">${D.eintraege.length} Änderungen seit Projektbeginn${D.stand ? ` · Stand ${esc(deDatum(D.stand.slice(0, 10)))} ${esc(D.stand.slice(11, 16))}` : ""}</span><span class="spacer"></span>
      <input type="search" id="cl-suche" placeholder="🔍 Suchen (z. B. Audittrail, abrechnung.py)" value="${esc(F.suche)}" style="max-width:340px"></div>
      <p class="muted klein" style="margin:6px 0 0">Jede Änderung an der App mit Datum und Uhrzeit. „Code anzeigen“ zeigt, was sich im Programm geändert hat (grün hinzugefügt, rot entfernt).</p></div>
    ${tagListe || `<p class="muted">Keine Einträge.</p>`}`;
  const su = $("#cl-suche"); let tmr;
  su.oninput = () => { clearTimeout(tmr); tmr = setTimeout(() => { F.suche = su.value; renderChangelog().then(() => { const x = $("#cl-suche"); if (x) { x.focus(); x.setSelectionRange(x.value.length, x.value.length); } }); }, 250); };
  $$("[data-clcode]", m).forEach(b => b.onclick = () => codeZeigen(D.eintraege.find(e => e.hash === b.dataset.clcode)));
}

async function codeZeigen(e) {
  let r;
  try { r = await api("GET", `/api/changelog/${e.hash}/code`); } catch (err) { return toast(err.message, true); }
  // Diff je Datei aufklappbar, Zeilen eingefärbt
  const dateien = [];
  let akt = null;
  r.code.split("\n").forEach(z => {
    if (z.startsWith("diff --git ")) { akt = { kopf: z.replace(/^diff --git a\/(.*?) b\/.*$/, "$1"), zeilen: [] }; dateien.push(akt); return; }
    if (!akt || /^(index |--- |\+\+\+ |new file mode|deleted file mode|similarity index|rename (from|to))/.test(z)) return;
    akt.zeilen.push(z);
  });
  const MAX = 4000;
  const html = d => d.zeilen.slice(0, MAX).map(z => `<span class="${z.startsWith("+") ? "cl-add" : z.startsWith("-") ? "cl-del" : z.startsWith("@@") ? "cl-hunk" : ""}">${esc(z)}</span>`).join("\n")
    + (d.zeilen.length > MAX ? `\n<span class="cl-hunk">… ${d.zeilen.length - MAX} weitere Zeilen</span>` : "");
  const dlg = document.createElement("dialog");
  dlg.className = "cl-dialog";
  dlg.innerHTML = `<div class="row" style="gap:8px;align-items:baseline"><h3 style="margin:0;flex:1">${esc(e.titel)}</h3>
      <span class="muted klein">${esc(deDatum(e.datum.slice(0, 10)))} ${esc(e.datum.slice(11, 16))} · ${esc(e.hash)}</span>
      <button type="button" class="sekundaer" data-zu>Schließen</button></div>
    <div class="cl-code">${dateien.map((d, i) => `<details ${dateien.length <= 3 || i === 0 ? "open" : ""}><summary><b>${esc(d.kopf)}</b> <span class="cl-plus">+${d.zeilen.filter(z => z.startsWith("+")).length}</span> <span class="cl-minus">−${d.zeilen.filter(z => z.startsWith("-")).length}</span></summary><pre>${html(d)}</pre></details>`).join("") || `<p class="muted">Keine Codeänderung.</p>`}</div>`;
  document.body.appendChild(dlg);
  const zu = () => { dlg.close(); dlg.remove(); };
  $("[data-zu]", dlg).onclick = zu;
  dlg.addEventListener("cancel", zu);
  dlg.showModal();
}

/* ================================================================ Startseite: Reiter „Einstellungen“ (Ben, 14.12.2026)
   Zuerst: Reihenfolge der Reiter im Audit (obere Reihe „Arbeitsblätter“), gilt für alle Audits (config reiter_reihenfolge). */
function tabsSortiert() {
  const ord = (S.cfg && S.cfg.reiter_reihenfolge) || [];
  /* Neue Reiter, die in der gespeicherten Reihenfolge fehlen, stehen hinter ihrem Vorgänger aus der Standardreihenfolge
     (Ben 17.12.2026: „Kalkulation“ hinter die Stammdaten), nicht am Ende. */
  const pos = k => {
    const i = ord.indexOf(k);
    if (i >= 0 || !ord.length) return i >= 0 ? i : TABS.findIndex(t => t[0] === k);
    const t = TABS.findIndex(x => x[0] === k);
    for (let j = t - 1; j >= 0; j--) { const v = ord.indexOf(TABS[j][0]); if (v >= 0) return v + (t - j) / 100; }
    return -1 + t / 100;
  };
  return [...TABS].sort((a, b) => pos(a[0]) - pos(b[0]));
}

// Ben (15.12.2026): Unterreiter „Allgemein“ | „Auditplanung“ – Themen, Standards/Prüfgrundlagen und Pflichtthemen gelten für alle Audits
const einstReiter = aktiv => `<nav class="tabs unterreiter" style="margin-bottom:14px">
  <a href="#" data-einst="allgemein" class="${aktiv === "allgemein" ? "aktiv" : ""}">Allgemein</a>
  <a href="#" data-einst="planung" class="${aktiv === "planung" ? "aktiv" : ""}">Auditplanung</a>
  <a href="#" data-einst="ablageorte" class="${aktiv === "ablageorte" ? "aktiv" : ""}">Ablageorte</a></nav>`;
document.addEventListener("click", e => { if (e.target.closest && e.target.closest("[data-einst-link], #th-einst")) S.einstTab = "planung"; });
function einstReiterBinden() {
  $$("[data-einst]").forEach(a => a.onclick = e => { e.preventDefault(); S.einstTab = a.dataset.einst; renderEinstellungen(); });
}

async function renderEinstPlanung() {
  document.title = "Einstellungen: Auditplanung – Auditmanager";
  let info;
  try { info = await api("GET", "/api/planung/einstellungen"); } catch (e) { return toast(e.message, true); }
  const neuLaden = () => renderEinstPlanung();
  const pflicht = new Set(info.pflicht || []);
  const zeile = x => `<li draggable="true" data-thema="${esc(x.thema)}" class="einst-thema"><span class="griff" title="Ziehen zum Verschieben">⠿</span>
      <span class="ro-name" title="${esc((x.inhalt || []).join("\n"))}"><b>${esc(x.thema)}</b>${x.norm_text ? `<br><span class="muted klein">${esc(x.norm_text)}</span>` : ""}</span>
      <span class="muted klein" style="white-space:nowrap">${esc(dauerText(x.dauer))} h</span>
      ${x.art === "ablauf" ? "" : `<label class="klein" style="white-space:nowrap" title="Pflichtthema im Überwachungsaudit (ISO/IEC 17021-1): wird in der Auditplanung gesondert angezeigt und geprüft">
        <input type="checkbox" data-pflicht ${pflicht.has(x.thema) ? "checked" : ""}> Pflicht Überwachung</label>`}
      <button type="button" class="klein ghost" data-th-edit title="Thema bearbeiten (Inhalte, Dauer, Normverknüpfungen) oder löschen">✎</button></li>`;
  const gruppe = (titel, l) => `<div class="reihe-titel" style="margin-top:10px">${titel} <span class="muted klein">(${l.length})</span></div>
    <ol class="reiter-ordnung einst-themen">${l.map(zeile).join("") || `<li class="muted klein">keine</li>`}</ol>`;
  const ablauf = info.themen.filter(x => x.art === "ablauf"), fach = info.themen.filter(x => x.art !== "ablauf");
  app().innerHTML = `<h1>Einstellungen</h1>${startReiter("einstellungen")}${einstReiter("planung")}
    <div class="card"><div class="row"><h2 style="margin:0">Themen der Auditplanung</h2><span class="spacer"></span>
        <button type="button" class="klein" id="th-neu">＋ Neues Thema</button></div>
      <p class="muted klein">Gilt für alle Audits (TNC und DQS). Die Themen erscheinen rechts in der Auditplanung und werden von dort in die Audittage gezogen;
        Dauer und Normverknüpfungen kommen von hier. Reihenfolge per Drag &amp; Drop, ✎ zum Bearbeiten oder Löschen.</p>
      ${gruppe("Ablauf (Eröffnung, Pause, Abschluss …)", ablauf)}
      ${gruppe("Fachliche Themen", fach)}
      ${pflicht.size ? `<p class="klein" style="margin-top:8px">Pflichtthemen im Überwachungsaudit: ${esc([...pflicht].join(", "))}</p>` : ""}</div>
    <div class="card"><h2 style="margin-top:0">Standards und Prüfgrundlagen (Normspalten)</h2>
      <p class="muted klein">Jede Norm bzw. Prüfgrundlage ist eine Spalte der Normverknüpfungen in den Themen. In der Auditplanung sind die Spalten der auditierten Standards vorausgewählt.</p>
      <p class="klein">${info.spalten_alle.map(sp => `<span class="badge ${sp.eigen ? "ok" : ""}" title="${sp.eigen ? "selbst aufgenommen" : "fest"}">${esc(sp.name)}</span>`).join(" ")}</p>
      ${(info.pruefgrundlagen || []).length ? `<ul class="pg-liste">${info.pruefgrundlagen.map(p => `<li><span title="${esc(p.name)}">${esc(p.kuerzel)} – ${esc(p.name)} <span class="muted">${p.anzahl} Anforderungen, ${p.eigene} eigene Controls</span></span>
        <button type="button" class="klein sekundaer" data-pg-weg="${esc(p.kuerzel)}" title="Prüfgrundlage entfernen">✕</button></li>`).join("")}</ul>` : ""}
      <div class="dropzone pg-zone" tabindex="0" id="pg-zone"><input type="file" accept=".pdf,.docx,.xlsx,.txt,.md,.csv" multiple hidden>
        <div class="dz-text">Neuen Standard bzw. neue Prüfgrundlage (Norm, B3S, BSI-Dokument …) hierher ziehen oder klicken. Die KI ordnet die Anforderungen den ISO-27001-Controls zu; nicht Zuordenbares wird ein eigenes Control. Du prüfst vor dem Übernehmen.</div>
        <div class="klein"><a href="#/prompts">KI dafür wählen</a></div></div></div>
    <div class="card"><div class="row"><h2 style="margin:0">Textvorlagen Eröffnungs- und Abschlussgespräch</h2><span class="spacer"></span><span class="muted klein" id="nv-gespeichert"></span></div>
      <p class="muted klein">Stehen in jedem Audit (TNC und DQS) bei der Session „Eröffnungsgespräch/-besprechung“ bzw. „Abschlussgespräch/-besprechung“ im Notizen-Dokument – auch in den Exemplaren der Co-Auditoren.
        Sie weisen die Pflichtpunkte nach ISO/IEC 17021-1 (9.4.2 Eröffnung, 9.4.7 Abschluss) bzw. der Checklisten A00F281/A00F282 nach. Eigene Notizen zur Session kommen dahinter.
        Für die übrigen Ablauf-Themen (Pause, Vorgespräch, Transfer …) sind keine Notizen nötig.
        Platzhalter: ${info.notiz_platzhalter.map(p => `<code>{${esc(p)}}</code>`).join(" ")}. Zeilen mit „- “ werden fortlaufend nummeriert;
        <code>[DQS]</code> bzw. <code>[TNC]</code> am Zeilenanfang = Zeile nur bei dieser Zertifizierungsstelle, <code>[DQS: …]</code> im Satz = Einschub nur bei DQS
        (DQS-Punkte aus der Präsentation K5_T001).</p>
      ${["eroeffnung", "abschluss"].map(k => `<label>${k === "eroeffnung" ? "Eröffnungsgespräch" : "Abschlussgespräch"}
        <textarea data-nv="${k}" rows="14">${esc(info.notiz_vorlagen[k])}</textarea></label>
        <div class="row klein" style="margin:-4px 0 10px"><button type="button" class="ghost klein" data-nv-standard="${k}">Standardtext wiederherstellen</button></div>`).join("")}</div>`;
  einstReiterBinden();
  const nvSpeichern = async () => {
    const v = Object.fromEntries($$("[data-nv]").map(x => [x.dataset.nv, x.value.trim() === info.notiz_standard[x.dataset.nv].trim() ? "" : x.value]));
    try { await api("PUT", "/api/config", { notiz_vorlagen: v }); const g = $("#nv-gespeichert"); g.textContent = "gespeichert"; setTimeout(() => (g.textContent = ""), 1500); }
    catch (e) { toast(e.message, true); }
  };
  $$("[data-nv]").forEach(x => x.onchange = nvSpeichern);
  $$("[data-nv-standard]").forEach(b => b.onclick = () => {
    if (!confirm("Standardtext wiederherstellen? Deine Änderungen an dieser Vorlage gehen verloren.")) return;
    $(`[data-nv="${b.dataset.nvStandard}"]`).value = info.notiz_standard[b.dataset.nvStandard]; nvSpeichern();
  });
  $("#th-neu").onclick = () => themaDialog(info, null, neuLaden);
  ablageEinrichten($("#pg-zone"), files => pruefgrundlageAnalysieren(files, info, $("#pg-zone"), neuLaden));
  $$("[data-pg-weg]").forEach(b => b.onclick = async () => {
    if (!confirm(`Prüfgrundlage „${b.dataset.pgWeg}“ entfernen? Die Normspalte und ihre Verknüpfungen in den Themen werden gelöscht.`)) return;
    try { await api("POST", "/api/planung/pruefgrundlagen/entfernen", { kuerzel: b.dataset.pgWeg }); neuLaden(); } catch (e) { toast(e.message, true); }
  });
  const kat = Object.fromEntries(info.themen.map(x => [x.thema, x]));
  let zieh = null;
  $$("li[data-thema]").forEach(li => {
    $("[data-th-edit]", li).onclick = () => themaDialog(info, kat[li.dataset.thema], neuLaden);
    const cb = $("[data-pflicht]", li);
    if (cb) cb.onchange = async () => {
      const neu = info.themen.map(x => x.thema).filter(n => n === li.dataset.thema ? cb.checked : pflicht.has(n));
      try { await api("PUT", "/api/config", { planung_pflicht_ueberwachung: neu }); S.cfg.planung_pflicht_ueberwachung = neu; neuLaden(); } catch (e) { toast(e.message, true); }
    };
    li.ondragstart = e => { zieh = li.dataset.thema; li.classList.add("zieht"); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", zieh); };
    li.ondragend = () => li.classList.remove("zieht");
    li.ondragover = e => { if (zieh && zieh !== li.dataset.thema) { e.preventDefault(); li.classList.add("drueber"); } };
    li.ondragleave = () => li.classList.remove("drueber");
    li.ondrop = async e => {
      e.preventDefault(); li.classList.remove("drueber");
      if (!zieh || zieh === li.dataset.thema) return;
      const quelle = kat[zieh], ziel = kat[li.dataset.thema], namen = info.themen.map(x => x.thema).filter(n => n !== zieh);
      namen.splice(namen.indexOf(li.dataset.thema), 0, zieh);
      zieh = null;
      try {
        const art = ziel.art === "ablauf" ? "ablauf" : "thema";
        if ((quelle.art === "ablauf" ? "ablauf" : "thema") !== art
            && confirm(`„${quelle.thema}“ zu ${art === "ablauf" ? "„Ablauf“" : "„Fachliche Themen“"} verschieben?`))
          await api("PUT", "/api/planung/themen", { alt: quelle.thema, thema: { ...quelle, art, norm_text: undefined } });
        await api("PUT", "/api/planung/themen/reihenfolge", { namen }); neuLaden();
      } catch (err) { toast(err.message, true); }
    };
  });
}

function renderEinstellungen() {
  if (S.einstTab === "planung") return renderEinstPlanung();
  if (S.einstTab === "ablageorte") return renderEinstAblageorte();
  document.title = "Einstellungen – Auditmanager";
  let liste = tabsSortiert();
  app().innerHTML = `<h1>Einstellungen</h1>${startReiter("einstellungen")}${einstReiter("allgemein")}
    <div class="card"><h2 style="margin-top:0">Reiter im Audit</h2>
      <p class="muted klein" style="margin-top:0">Reihenfolge der Arbeitsblätter oben im Audit. Mit ⠿ ziehen oder mit ↑/↓ verschieben – gilt für alle Audits und wird sofort gespeichert.</p>
      <ol class="reiter-ordnung" id="ro-liste"></ol>
      <div class="zeile" style="gap:10px;margin-top:10px"><button type="button" class="ghost klein" id="ro-standard">Standardreihenfolge</button><span class="muted klein" id="gespeichert"></span></div>
    </div>
    <div class="card" id="tb-karte"><div class="row"><h2 style="margin:0">Textbausteine Auditzusammenfassung</h2><span class="spacer"></span>
        <span class="muted klein" id="tb-gespeichert"></span><button type="button" class="ghost klein" id="tb-neu">＋ Baustein</button></div>
      <p class="muted klein">Je Baustein entsteht ein Absatz in der Zusammenfassung: der Vorgabetext, von der KI mit deinen Notizen und Transkripten individualisiert. Gibt das Material wenig her, bleibt der Vorgabetext stehen. „Bedingung“ legt fest, wann ein Baustein verwendet wird (im Audit einzeln änderbar).</p>
      <div id="tb-liste"></div></div>
    <div class="card"><h2 style="margin-top:0">Weitere Einstellungen</h2>
      <p class="muted klein" style="margin-top:0">Ordner, Vorlagen, KI und Abgleich.</p>
      <button type="button" class="klein" id="ro-mehr">Allgemeine Einstellungen öffnen</button></div>`;
  const el = $("#ro-liste");
  const speichern = async () => {
    const ord = liste.map(t => t[0]);
    try { await api("PUT", "/api/config", { reiter_reihenfolge: ord }); S.cfg.reiter_reihenfolge = ord; const g = $("#gespeichert"); g.textContent = "gespeichert"; setTimeout(() => (g.textContent = ""), 1500); }
    catch (e) { toast(e.message, true); }
  };
  const zeichnen = () => {
    el.innerHTML = liste.map(([k, l], i) => `<li draggable="true" data-k="${k}"><span class="griff" title="Ziehen zum Verschieben">⠿</span>
      <span class="ro-name">${esc(l)}</span>
      <button type="button" class="klein ghost" data-hoch="${i}" ${i ? "" : "disabled"} title="nach oben">↑</button>
      <button type="button" class="klein ghost" data-runter="${i}" ${i < liste.length - 1 ? "" : "disabled"} title="nach unten">↓</button></li>`).join("");
    const schieben = (von, nach) => { const [x] = liste.splice(von, 1); liste.splice(nach, 0, x); zeichnen(); speichern(); };
    $$("[data-hoch]", el).forEach(b => b.onclick = () => schieben(+b.dataset.hoch, +b.dataset.hoch - 1));
    $$("[data-runter]", el).forEach(b => b.onclick = () => schieben(+b.dataset.runter, +b.dataset.runter + 1));
    let zieh = null;
    $$("li", el).forEach((li, i) => {
      li.ondragstart = e => { zieh = i; li.classList.add("zieht"); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", li.dataset.k); };
      li.ondragend = () => li.classList.remove("zieht");
      li.ondragover = e => { e.preventDefault(); li.classList.add("drueber"); };
      li.ondragleave = () => li.classList.remove("drueber");
      li.ondrop = e => { e.preventDefault(); li.classList.remove("drueber"); if (zieh != null && zieh !== i) schieben(zieh, i); zieh = null; };
    });
  };
  zeichnen();
  $("#ro-standard").onclick = () => { liste = [...TABS]; zeichnen(); speichern(); };
  $("#ro-mehr").onclick = () => einstellungen();
  einstReiterBinden();
  bausteineEditor();
}

const TB_BEDINGUNGEN = { immer: "immer", ueber8h: "Audittag über 8 h", itsikat: "IT-Sicherheitskatalog", isms: "ISO 27001 / IT-SiKat",
  remote: "Remote-Anteil > 0 %", multisite: "mehrere Standorte", schicht: "Schichtbetrieb / Schichtwechsel" };
function bausteineEditor() {
  const el = $("#tb-liste");
  let liste = JSON.parse(JSON.stringify((S.cfg && S.cfg.zf_bausteine) || []));
  let tm = null;
  const speichern = (sofort) => {
    clearTimeout(tm);
    tm = setTimeout(async () => {
      try { await api("PUT", "/api/config", { zf_bausteine: liste }); S.cfg.zf_bausteine = JSON.parse(JSON.stringify(liste));
        const g = $("#tb-gespeichert"); g.textContent = "gespeichert"; setTimeout(() => (g.textContent = ""), 1500); }
      catch (e) { toast(e.message, true); }
    }, sofort ? 0 : 600);
  };
  const bedSel = (wert, attr) => `<select ${attr}>${Object.entries(TB_BEDINGUNGEN).map(([k, l]) => `<option value="${k}" ${k === (wert || "immer") ? "selected" : ""}>${l}</option>`).join("")}</select>`;
  const zeichnen = () => {
    let g = null;
    el.innerHTML = liste.map((b, i) => {
      const kopf = (b.gruppe || "") !== g ? `<h3 class="tb-gruppe">${esc((g = b.gruppe || "") || "(ohne Abschnitt)")}</h3>` : "";
      return kopf + `<div class="tb-baustein" data-i="${i}">
        <div class="tb-kopf"><input data-f="ueberschrift" placeholder="Überschrift (leer = keine)" value="${esc(b.ueberschrift || "")}">
          <input data-f="gruppe" placeholder="Abschnitt" value="${esc(b.gruppe || "")}">
          <label class="klein">Bedingung ${bedSel(b.bedingung, 'data-f="bedingung"')}</label>
          <button type="button" class="klein ghost" data-hoch ${i ? "" : "disabled"}>↑</button><button type="button" class="klein ghost" data-runter ${i < liste.length - 1 ? "" : "disabled"}>↓</button>
          <button type="button" class="klein ghost" data-weg title="Baustein löschen">✕</button></div>
        <textarea data-f="text" rows="5">${esc(b.text || "")}</textarea>
        ${b.zusatz != null ? `<div class="tb-zusatz"><label class="klein">Zusatz nur bei ${bedSel(b.zusatz_bedingung, 'data-f="zusatz_bedingung"')}</label><textarea data-f="zusatz" rows="2">${esc(b.zusatz || "")}</textarea></div>` : ""}
      </div>`;
    }).join("") || `<p class="muted">Keine Bausteine – die Zusammenfassung folgt dann den Ausfüllhinweisen der Vorlage.</p>`;
    $$(".tb-baustein", el).forEach(box => {
      const i = +box.dataset.i;
      $$("[data-f]", box).forEach(f => {
        f.oninput = () => { liste[i][f.dataset.f] = f.value; speichern(); };
        f.onchange = () => { liste[i][f.dataset.f] = f.value; speichern(true); if (f.dataset.f === "gruppe") zeichnen(); };
      });
      $("[data-hoch]", box).onclick = () => { [liste[i - 1], liste[i]] = [liste[i], liste[i - 1]]; zeichnen(); speichern(true); };
      $("[data-runter]", box).onclick = () => { [liste[i + 1], liste[i]] = [liste[i], liste[i + 1]]; zeichnen(); speichern(true); };
      $("[data-weg]", box).onclick = () => { if (!confirm("Baustein löschen?")) return; liste.splice(i, 1); zeichnen(); speichern(true); };
    });
  };
  $("#tb-neu").onclick = () => { const letzte = liste[liste.length - 1] || {};
    liste.push({ id: "b" + Date.now().toString(36), gruppe: letzte.gruppe || "", ueberschrift: "", bedingung: "immer", text: "" }); zeichnen();
    const t = $$(".tb-baustein textarea", el).pop(); if (t) t.focus(); };
  zeichnen();
}

/* ---------------------------------------------------------------- Einstellungen → Ablageorte (Ben, 19.12.2026) */
// Alle Ordnerpfade an einer Stelle: „Ordner wählen …“ öffnet den Finder-Dialog, der Pfad bleibt auch von Hand änderbar.
async function renderEinstAblageorte(D) {
  document.title = "Einstellungen: Ablageorte – Auditmanager";
  if (!D) { try { D = await api("GET", "/api/ablageorte"); } catch (e) { return toast(e.message, true); } }
  const neu = async r => { if (!r) return; S.cfg = await api("GET", "/api/config"); renderEinstAblageorte(r); };
  app().innerHTML = `<h1>Einstellungen</h1>${startReiter("einstellungen")}${einstReiter("ablageorte")}
    <div class="card"><h2 style="margin-top:0">Ablageorte</h2>
      <p class="muted klein" style="margin-top:0">Alle Ordner, die die App benutzt. „Ordner wählen …“ öffnet den Finder-Dialog; der Pfad lässt sich auch direkt ändern (Enter oder Feld verlassen speichert). Beim Ändern werden keine Dateien verschoben.</p>
      <div class="abl-liste">${D.orte.map(o => `<div class="abl-ort" data-key="${o.key}">
        <div class="abl-kopf"><b>${esc(o.name)}</b>
          ${o.fest ? "" : o.wert ? (o.vorhanden ? `<span class="badge ok">vorhanden</span>` : `<span class="badge err">nicht erreichbar</span>`) : `<span class="badge">${esc(o.leer || "Voreinstellung")}</span>`}
          ${o.icloud ? `<span class="badge">iCloud</span>` : ""}</div>
        <div class="muted klein">${esc(o.info)}</div>
        <div class="row abl-zeile">
          <input class="abl-pfad" value="${esc(o.wert)}" ${o.fest ? "readonly" : ""} placeholder="${esc(o.leer || o.standard || "")}" spellcheck="false">
          ${o.fest ? "" : `<button type="button" class="klein" data-ablwahl ${D.mac ? "" : "disabled title=\"nur auf dem Mac\""}>Ordner wählen …</button>`}
          <button type="button" class="klein ghost" data-ablfinder ${o.vorhanden ? "" : "disabled"}>Im Finder</button>
          ${!o.fest && o.wert && (o.leer || o.wert !== o.standard) ? `<button type="button" class="klein ghost" data-ablleer title="${o.leer ? esc(o.leer) : "Voreinstellung: " + esc(o.standard)}">${o.leer ? "Leeren" : "Voreinstellung"}</button>` : ""}
        </div>
        ${!o.fest && !o.wert && o.pfad ? `<div class="klein muted">zurzeit: ${esc(o.pfad)}</div>` : ""}</div>`).join("")}</div></div>`;
  einstReiterBinden();
  $$(".abl-ort").forEach(box => {
    const key = box.dataset.key, inp = $(".abl-pfad", box);
    if (!inp.readOnly) {
      inp.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); inp.blur(); } };
      inp.onchange = async () => neu(await tryApi("PUT", `/api/ablageorte/${key}`, { wert: inp.value }, "Ablageort gespeichert."));
    }
    const w = $("[data-ablwahl]", box);
    if (w) w.onclick = async () => { w.disabled = true; toast("Der Finder-Dialog ist geöffnet …");
      const r = await tryApi("POST", `/api/ablageorte/${key}/waehlen`); w.disabled = false;
      if (r && !r.abgebrochen) toast("Ablageort gespeichert."); neu(r); };
    const f = $("[data-ablfinder]", box);
    if (f) f.onclick = () => tryApi("POST", `/api/ablageorte/${key}/finder`);
    const l = $("[data-ablleer]", box);
    if (l) l.onclick = async () => neu(await tryApi("PUT", `/api/ablageorte/${key}`, { wert: "" }, "Ablageort zurückgesetzt."));
  });
}

/* ---------------------------------------------------------------- Sprung Prompt <-> Verwendung (Ben, 14.12.2026) */
// Einsatzfall -> [Reiter, CSS-Auswahl der Stelle, Beschreibung, falls die Stelle erst in einem Dialog erscheint]
const PROMPT_ORTE = {
  standorte_auslesen: ["stammdaten", "#st-sc-auf"],
  feststellungen_abgleich: ["feststellung", "#fs-validieren"],
  screenshot_benennen: ["meinenotizen", "[data-dki]", "Die Stelle ist das ✨ an einem Screenshot in der Bildleiste rechts."],
  notiz_formulieren: ["meinenotizen", "#mn-ki-notiz"],
  notizen_transkript: ["meinenotizen", "#mn-alle-auswerten, [data-analyse]", "Die Stelle erscheint, sobald ein Transkript abgelegt ist."],
  notizen_konsolidieren: ["meinenotizen", "#mn-konsolidieren"],
  vorschlaege_konsolidieren: ["meinenotizen", "#mn-fs-zusammen"],
  vorjahr_auswerten: ["vorjahr", "[data-vjaus]", "Die Stelle erscheint, sobald ein Vorjahresbericht abgelegt ist."],
  notizen_uebernahme: ["meinenotizen", "#mn-ue-zone", ""],
  conotizen_auswerten: ["coauditoren", "[data-coaus]", "Die Stelle erscheint, sobald Notizen eines Co-Auditors abgelegt sind."],
  bnetza_zuordnung: ["bnetza", "[data-pruefen]"],
  bnetza_27019: ["bnetza", "[data-pruefen]"],
  zusammenfassung_firmenprofil: ["zusammenfassung", "[data-ki]"],
  belege_auslesen: ["abrechnung", "#ab-zone"],
  reise_berechnen: ["abrechnung", "#ab-reise-neu"],
  transfer_begruendung: ["@transfer", "#tr-begr"],
  transfer_auslesen: ["@transfer", "#tr-unterlagen"],
  zusammenfassung_audit: ["zusammenfassung", "[data-ki]"],
  planung_pruefgrundlage: ["@einstellungen", "#pg-zone"],
  planung_stufe1: ["planung", "#plan-creator", "Die Stelle ist der Knopf „🧭 Auditplan Creator“ auf der Seite Stufe 1 der Auditplanung."],
  audittrail_fragen: ["audittrail", "#at-erstellen"],
  audittrail_recherche: ["audittrail", "#at-recherche"],
  audittrail_dokumente: ["audittrail", "#at-zone"],
  veto_auswerten: ["veto", "#veto-zone"],
  veto_lehre: ["veto", "#veto-lehren"],
  audittrail_vorherige: ["audittrail", "#vj-zone"],
  audittrail_aenderungen: ["audittrail", "#vj-zone"],
  normbezug_bestimmen: ["feststellung", "#nb-bestimmen", "Die Stelle ist „⚖ Normbezug bestimmen“ im Dialog einer Feststellung. Läuft außerdem automatisch im Hintergrund."],
  dqs_bewertung: ["msbewertung", "#msb-text"],
  dqs_checkliste: ["iso27001", "#ck-tabelle"],
  dqs_themen: ["msthemen", "#dt-themen"],
  audit_chat: ["stammdaten", "#btn-chat", "Die Stelle ist der Knopf „💬 Chat“ oben rechts in jedem geöffneten Audit."],
  chat_prozessdokumente: ["msprozesse", "#btn-chat", "Die Stelle ist der Chat (Knopf „💬 Chat“ oben rechts), z. B. „Übernimm die Dokumente in Managementsystem und Prozesse“."],
  chat_prozesse_abgleich: ["msprozesse", "#mp-doks", "Läuft im selben Befehl nach dem Lesen der Dokumente: Eigner und Dokumente für jeden Prozess."],
  feststellung: ["feststellung", "#ki-form", "Die Stelle ist „✨ Mit KI formulieren“ im Dialog einer Feststellung (Feststellung öffnen oder „Neuer Eintrag“)."],
};
const promptOrt = k => PROMPT_ORTE[k] || (k.startsWith("feststellung_") ? PROMPT_ORTE.feststellung : null);

function zurVerwendung(k) {
  const o = promptOrt(k);
  if (o && o[0] === "@einstellungen") { S.einstTab = "planung"; location.hash = "#/einstellungen"; if (location.hash === "#/einstellungen") renderEinstellungen(); return; }
  if (o && o[0] === "@transfer") {
    const tid = localStorage.getItem("letzterTransfer");
    if (!tid) return toast("Bitte zuerst ein Transferaudit öffnen – die Stelle liegt im Transferaudit.", true);
    S.sprung = { sel: o[1], hinweis: o[2] || "", bis: Date.now() + 4000 };
    location.hash = `#/transfer/${tid}`;
    return;
  }
  const aid = (S.audit && S.audit.id) || localStorage.getItem("letztesAudit");
  if (!o) return;
  if (!aid) return toast("Bitte zuerst ein Audit öffnen – die Stelle liegt in einem Audit.", true);
  S.sprung = { sel: o[0] === "feststellung" && k.startsWith("feststellung_") ? o[1] : o[1], hinweis: o[2] || "", bis: Date.now() + 4000 };
  location.hash = `#/audit/${aid}/${o[0]}`;
}

function promptMarkieren(k) {
  const el = document.getElementById(`prompt-${k}`) || (k.startsWith("feststellung_") && $$("[id^='prompt-feststellung_']")[0]);
  if (!el) return;
  el.scrollIntoView({ block: "center" });
  el.classList.add("sprung-ziel"); setTimeout(() => el.classList.remove("sprung-ziel"), 2500);
  const ta = $("textarea", el); if (ta) ta.focus({ preventScroll: true });
}

// Rückweg: an jeder KI-Stelle ein „⚙ Prompt“-Link; nach einem Sprung die Stelle hervorheben
function promptStellenVerknuepfen() {
  const imTransfer = /^#\/transfer\/\w+/.test(location.hash);
  if (!S.audit && !imTransfer) return;
  const erledigt = new Set();
  for (const [k, [tab, sel]] of Object.entries(PROMPT_ORTE)) {
    if ((imTransfer ? !["@transfer", "abrechnung"].includes(tab) : tab !== S.tab) || erledigt.has(sel)) continue;
    erledigt.add(sel);
    const el = document.querySelector(sel);
    if (!el || (el.nextElementSibling && el.nextElementSibling.classList.contains("prompt-link"))) continue;
    let ziel = k;
    if (k === "feststellung") {
      const e = document.querySelector("#modal-form select[name=einstufung], #modal-form [data-k=einstufung], #modal-form select");
      ziel = `feststellung_${(e && e.value) || ""}`;
    }
    const a = document.createElement("a");
    a.className = "prompt-link klein"; a.href = `#/prompts/${encodeURIComponent(ziel)}`; a.textContent = "⚙ Prompt";
    a.title = "Den Prompt für diese KI-Aktion ansehen bzw. bearbeiten";
    if (k === "feststellung") a.onclick = () => {
      const e = document.querySelector("#modal-form [name=einstufung]");
      a.href = `#/prompts/${encodeURIComponent("feststellung_" + ((e && e.value) || ""))}`;
      const d = $("#modal"); if (d && d.open) d.close();
    };
    el.insertAdjacentElement("afterend", a);
  }
  const sp = S.sprung;
  if (sp) {
    const el = document.querySelector(sp.sel);
    if (el) {
      S.sprung = null;
      el.scrollIntoView({ block: "center" });
      el.classList.add("sprung-ziel"); setTimeout(() => el.classList.remove("sprung-ziel"), 2500);
    } else if (Date.now() > sp.bis) {
      S.sprung = null;
      toast(sp.hinweis || "Die Stelle ist in diesem Audit gerade nicht sichtbar.", false, 8000);
    }
  }
}
let _pvTimer;
new MutationObserver(() => { clearTimeout(_pvTimer); _pvTimer = setTimeout(promptStellenVerknuepfen, 120); })
  .observe(document.body, { childList: true, subtree: true });
setInterval(() => { if (S.sprung) promptStellenVerknuepfen(); }, 1000);

async function renderPrompts() {
  document.title = "Prompts – Auditmanager";
  const c = S.cfg = await api("GET", "/api/config");
  let KI = null;
  try { KI = await api("GET", "/api/ki"); } catch (e) { KI = null; }
  const p = c.ki_prompts || {};
  const wahl = c.ki_auswahl || {};
  const einst = (c.listen && c.listen.einstufung) || [];
  const gruppen = [
    ["Allgemein", [["allgemein", "Grundhaltung für alle KI-Anfragen", "Rolle, Stil und Grenzen – wird jeder Anfrage vorangestellt.", false]]],
    ["Feststellungen (je Einstufung)", einst.map(e => [`feststellung_${e}`, e, `Knopf „✨ Mit KI formulieren“ bei einer Feststellung mit Einstufung „${e}“.`, true])],
    ["Stammdaten", [["standorte_auslesen", "Standorte aus einem Screenshot der Kalkulation lesen", "Stammdatenblatt → Standorte: „📷 Screenshot aus der Kalkulation“ (oder Bild ablegen/⌘V). Die App erkennt den Text lokal; der Text – und nur wenn keiner erkannt wurde, das Bild – geht an die gewählte KI. Ergebnis ist ein Vorschlag je Standort, übernommen wird erst nach „✓ Übernehmen“.", true]]],
    ["Feststellungen abgleichen", [["feststellungen_abgleich", "Doppelte Feststellungen finden und zusammenführen", "Knopf „✓ Validieren“ auf der Seite Feststellungen: alle Feststellungen gegeneinander abgleichen. Die Texte werden zusätzlich mit dem Prompt ihrer Einstufung geprüft (KI der jeweiligen Einstufung).", true]]],
    ["Normbezug", [["normbezug_bestimmen", "Normbezug einer Feststellung bestimmen (Abgleich mit ISO 27002)", "Automatisch im Hintergrund für jede Feststellung und Knopf „⚖ Normbezug bestimmen“ im Dialog: Hauptbezug (bei technischen Sachverhalten ein A.8-Control) und weitere betroffene Controls/Kapitel mit Begründung. Ein von dir geänderter Hauptbezug bleibt.", true]]],
    ["Notizen", [["screenshot_benennen", "Screenshot sprechend benennen", "Jeder neue Screenshot unter „Meine Notizen“ (⌘V, 📷, macOS-Übernahme) ohne eigenes Thema bekommt automatisch einen Namen; ✨ am Screenshot benennt ihn neu. Das Bild geht an die gewählte KI – lokal braucht es ein Ollama-Modell, das Bilder versteht.", true],
      ["notiz_formulieren", "Eigene Auditnotiz neutral formulieren", "Knopf „✨ Neutral formulieren“ unter „Meine Notizen“ (Stichpunkte → Auditnotiz).", true],
      ["notizen_transkript", "Transkript auswerten", "„Auswerten“ bzw. „Alle auswerten“ bei Transkripten: Zuordnung zu Sessions, Auditnotiz, mögliche Feststellungen.", true],
      ["notizen_uebernahme", "Notizen aus verbundenem Audit übernehmen", "Ablagefeld „Aus verbundenem Audit übernehmen“ unter „Meine Notizen“ und bei den Co-Auditoren: Inhalte den Sessions dieses Audits zuordnen und inhaltsgleich umformulieren (Inhalt und Wesen bleiben, Sätze werden umgestellt).", true],
      ["notizen_konsolidieren", "Konsolidieren", "Knopf „Konsolidieren“: Notizen umsortieren, doppelte Feststellungen zusammenfassen.", true],
      ["vorschlaege_konsolidieren", "Mögliche Feststellungen zusammenführen", "„Meine Notizen“ → Mögliche Feststellungen, Knopf „⇄ Zusammenführen“: nur die noch nicht validierten Feststellungen werden gegeneinander abgeglichen und überlappende zusammengeführt (über alle Sessions). Übernommen wird erst nach deiner Bestätigung.", true],
      ["vorjahr_auswerten", "Auditbericht des Vorjahres lesen", "Reiter „Vorjahresfeststellungen“: nur wenn im Bericht-PDF keine Feststellungstabellen erkannt werden – die KI listet VP, Anmerkungen und NC im Wortlaut.", true],
      ["conotizen_auswerten", "Co-Auditoren-Notizen auswerten", "Reiter „Co-Auditoren-Notizen“: Absätze den Sessions des Co-Auditors zuordnen (der Wortlaut bleibt unverändert), mögliche Feststellungen erkennen und mit deinen abgleichen. Die KI-Fassung der Feststellungen nutzt den Prompt der Einstufung.", true]]],
    ["BNetzA-Dokumente", [["bnetza_zuordnung", "Zuordnung alt → neu (Assets 1b, Betriebsstätten 1b, 27019-Liste)", "„Prüfen“/„Übertragen“: Inhalte des Vorjahresdokuments, die nicht eindeutig zu Tabellen, Abschnitten oder Spalten der neuen Vorlage passen, ordnet die KI zu. Die Inhalte des Vorjahresdokuments gehen an die gewählte KI.", true],
      ["bnetza_27019", "27019-Fragebogen einer älteren Fassung auf ISO/IEC 27019:2024 abbilden", "Wird genutzt, wenn der alte Fragebogen eine ältere Nummerierung hat (z. B. A.9.2.1): Die Maßnahmen werden inhaltlich auf die neue Liste abgebildet.", true]]],
    ["Auditzusammenfassung", [["zusammenfassung_firmenprofil", "Firmenprofil (Unternehmensprofil)", "Reiter „Auditzusammenfassung“, Knopf „✨ Mit KI formulieren“ bei Textstellen zum Firmen-/Unternehmensprofil (z. B. im Auditbericht). Grundlage: Stammdaten, Notizen, deine Stichpunkte.", true],
      ["zusammenfassung_audit", "Zusammenfassung des Audits", "Reiter „Auditzusammenfassung“, Knopf „✨ Mit KI formulieren“ bei der Zusammenfassung (und weiteren Freitextstellen). Grundlage: Stammdaten, Feststellungen, Notizen je Session, deine Stichpunkte.", true]]],
    ["Auditabrechnung", [["belege_auslesen", "Belege und Abrechnungen auslesen (Kategorie, Netto, MwSt, Brutto)", "Reiter „Auditabrechnung“ (und Auditabrechnung im Transferaudit): Die App liest jeden abgelegten Beleg zuerst selbst (PDF-Text bzw. Texterkennung). Hotelrechnungen: Ergeben die erkannten Positionen genau den Rechnungsbetrag, rechnet die App das Frühstück selbst heraus (je Position mit ihrem Steuersatz); sonst geht der Text an die gewählte KI, und die App prüft deren Positionen nach. Andere Belege gehen nur an die KI, wenn kein Nettobetrag sicher erkannt wird. Auch für Abrechnungen der Co-Auditoren als PDF. Alle Werte sind danach von Hand änderbar.", true],
      ["reise_berechnen", "Reise berechnen (Verkehrslage und Aufschläge)", "Reiter „Auditabrechnung“ → „＋ Reise eingeben“: Entfernung und Fahrzeit kommen vom gewählten Routenplaner (Apple Karten oder OpenStreetMap, Auswahl im Fenster). Die KI bewertet nur die übliche Verkehrslage und schlägt die Aufschläge auf Strecke und Zeit vor. Nur bei „nur KI-Schätzung“ schätzt sie auch die Entfernung (ungenau).", true]]],
    ["Veto-Prozess", [["veto_auswerten", "Rückmeldungen der Veto-Prüfer auswerten", "Reiter „Veto-Prozess“ (alle Auditfälle, im Transferaudit unten): Text aus E-Mails, Briefen oder dem Freigabeprotokoll wird in einzelne Punkte zerlegt (Beanstandung, Korrektur, Dokument, Stelle, Zitat). Kommentare und Änderungen in Word/PDF liest die App selbst, ohne KI. Ohne KI werden Aufzählungen bzw. Absätze zu Punkten.", true], ["veto_lehre", "Lehre aus einem korrigierten Veto-Punkt formulieren", "Reiter „Veto-Prozess“: Sobald du einen Punkt als „✓ korrigiert“ abhakst, formuliert die KI daraus eine allgemeine Regel ohne Kundennamen. Die Lehren gelten für alle Audits: Sie gehen in jede KI-Anfrage ein und stehen als Hinweise im passenden Dokument bzw. Arbeitsblatt. Ohne KI wird die Beanstandung selbst zur Lehre (bearbeitbar).", true]]],
    ["Transferaudit", [["transfer_auslesen", "Transferunterlagen auslesen (A00F500)", "Transferaudit → „2. Transferunterlagen“: Beim Ablegen liest die gewählte KI Zertifikate, Auditberichte und NC-Berichte aus. Übernommen wird nur, was wörtlich im Dokument steht (jede Angabe wird gegen den Dokumenttext geprüft). Leere Felder werden gefüllt; weicht eine Angabe von einem vorhandenen Wert ab, erscheint ein Konflikt zur Bestätigung.", true], ["transfer_begruendung", "Begründung des Antrages auf Transfer (A00F500)", "Transferaudit → Checkliste A00F500, Feld „Begründung des Antrages“ (KI-Feld): Sobald du das Feld verlässt, formuliert die gewählte KI deine Eingabe neutral, fachgerecht und normkonform. Deine Eingabe bleibt gespeichert und lässt sich wiederherstellen.", true]]],
    ["Zweisprachige Dokumente", [["uebersetzen", "Texte ins Englische übersetzen", "Haken „Dokumente zweisprachig (Deutsch/Englisch)“ im Stammdatenblatt (Auditprofil): Feststellungen, Zusammenfassung, Unternehmensprofil und der Geltungsbereich (Zertifikatsbestellung) werden im Hintergrund übersetzt und im Auditbericht, in den NK-Dokumenten und in der Zertifikatsbestellung nach dem deutschen Text eingefügt.", true]]],
    ["Audittrail", [["audittrail_fragen", "Fragen je Session erstellen", "Reiter „Audittrail“, Knopf „✨ Audittrail erstellen“ bzw. ↻ an einer Session: Thema, Inhalte, Normbezug, Dauer, Stammdaten und Recherche gehen an die gewählte KI; etwa eine Frage je 6 Minuten. Ohne KI entstehen Fragen aus den Inhalten des Themas und den Titeln der Controls.", true],
      ["audittrail_recherche", "Recherche zum Unternehmen", "Reiter „Audittrail“, Knopf „🔎 Recherche“ (läuft auch bei „Audittrail erstellen“): Unternehmensprofil und Anlässe (Vorfälle, Übernahmen, neue Dienstleistungen …) werden zu Fragen in der passenden Session. Eine echte Internetrecherche gibt es nur mit Claude und Haken 🌐; dabei gehen Organisation, Anschrift und Geltungsbereich an Claude.", true],
      ["audittrail_dokumente", "Dokumente der Organisation prüfen", "Reiter „Audittrail“, Ablagefeld im Dashboard: Das Dokument wird mit nummerierten Absätzen an die gewählte KI gegeben; sie nennt Feststellungen, Inkonsistenzen und offene Prüfpunkte mit Fundstelle und wörtlichem Zitat (die App prüft das Zitat nach). Ohne KI: Stichwortsuche (in Bearbeitung, TBD, abgelaufene Prüftermine, abweichende Versionen).", true],
      ["audittrail_vorherige", "Unterlagen vorheriger Audits auswerten", "Reiter „Audittrail“, Ablage „Vorherige Audits“ im Dashboard: Je Unterlage (Auditbericht, NK, Notizen …) mit nummerierten Absätzen an die gewählte KI; sie nennt offene Prüfpunkte (NC verifizieren, VP/Empfehlungen, angekündigte Maßnahmen, Veränderungen) und Inkonsistenzen zu den aktuellen Stammdaten mit Fundstelle. Sie kommen in die passende Session. Ohne KI: Textstellen zu Nichtkonformitäten, Verbesserungspotenzialen und Empfehlungen.", true],
      ["audittrail_aenderungen", "Änderungen von Gesetzen und Normen seit dem vorherigen Audit", "Reiter „Audittrail“, läuft nach der Auswertung eines vorherigen Audits: gesetzliche, normative und sonstige Änderungen seit dem Auditjahr werden zu Fragen in der passenden Session (Kennzeichen §). Eine aktuelle Recherche gibt es nur mit Claude und Haken 🌐. Ohne KI: Katalog der App (ergänzbar in der Konfiguration unter regelwerk_aenderungen).", true]]],
    ["Auditplanung", [["planung_pruefgrundlage", "Neue Prüfgrundlage den ISO-27001-Controls zuordnen", "Ablagefeld „Neue Prüfgrundlage“ unter Einstellungen → Auditplanung: Die KI liest die Anforderungen (z. B. B3S, BSI-Dokument) und ordnet sie den ISO-27001-Controls und Themen zu. Der Text der Prüfgrundlage geht an die gewählte KI.", true],
      ["planung_stufe1", "Ergänzende Themen für das Stufe-1-Audit", "Auditplanung → Stufe 1 → „🧭 Auditplan Creator“: Die Pflichtpunkte nach ISO/IEC 17021-1 (9.3.1.2.2) und ISO/IEC 27006-1 plant die App immer ein. Für Ergänzungen gehen Stammdaten, Standorte und das Unternehmensprofil aus der Recherche im Audittrail an die gewählte KI; die Recherche startet dabei automatisch, wenn sie noch fehlt. Ohne KI: Regeln aus den Stammdaten (mehrere Standorte, IT-Sicherheitskatalog, KRITIS, Outsourcing, Konzern).", true]]],
    ["DQS: Bewertung und ISO-27001-Checkliste", [["dqs_bewertung", "Bewertung des Managementsystems und seiner Prozesse", "DQS-Reiter „Bewertung des Managementsystems“: Je Thema (deine Standardtexte, wie in der Auditzusammenfassung) ein Absatz, mit Notizen, Transkripten und Feststellungen individualisiert; ohne Spezifisches bleibt der Standardtext. Läuft automatisch, sobald sich Notizen oder Feststellungen ändern.", true],
      ["dqs_checkliste", "ISO-27001-Checkliste: Audit Nachweise je Control", "DQS-Reiter „ISO 27001-Checkliste“ bei den Dokumenten: Aus den Notizen der Sessions, die ein Control im Normbezug haben, entsteht die Spalte „Audit Nachweise“. Ohne KI stehen dort die passenden Sätze der Notizen.", true],
      ["dqs_themen", "Auditierte Themen: Auditdetails je Thema", "DQS-Reiter „Auditierte Themen“: Je Thema aus dem Audit ein neutraler, individueller Absatz für „Auditdetails“; dazu Referenzdokumente (nur mit Version und Datum) und genannte gesetzliche/vertragliche Anforderungen aus den Notizen. Läuft automatisch, sobald sich die Notizen ändern; ohne KI werden die Auditdetails aus den Notizen zusammengesetzt.", true]]],
    ["Chat zum Audit", [["audit_chat", "Fragen zum geöffneten Audit beantworten und Inkonsistenzen prüfen", "Knopf „💬 Chat“ oben rechts im geöffneten Audit: Die KI bekommt die Daten dieses Audits (Stammdaten, Prüfung, Kalkulation, Planung, Teilnehmer, Feststellungen, offene Klärungen, gekürzte Notizen) und den bisherigen Chatverlauf. Sie ändert nichts; Korrekturen an Stammdatenfeldern schlägt sie nur vor, übernommen wird erst per Klick (mit ↶ Rückgängig). Befehle wie „Trage in jede Session … ein“ zeigt er als Vorschau, ausgeführt wird per Klick.", true],
      ["chat_prozessdokumente", "Chat-Befehl: Dokumente den DQS-Prozessen zuordnen", "Befehl im Chat, z. B. „Übernimm die Dokumente in Managementsystem und Prozesse“ (nur DQS): Jedes Dokument im Audittrail, jeder Screenshot (Texterkennung) und die Notizen gehen einzeln an die KI; sie nennt Dokumente mit Version, Freigabedatum, Eigner und Prozess. Eingetragen werden nur Dokumente mit Version oder Freigabedatum, als „Name (Version …, Freigabe …)“; erst nach Klick auf „Ausführen“.", true],
      ["chat_prozesse_abgleich", "Chat-Befehl: Eigner und Dokumente für jeden DQS-Prozess", "Zweiter Schritt desselben Befehls: Die KI bekommt alle gefundenen Dokumente, die Teilnehmer mit Funktion und die Audit-Sessions und schlägt für jeden Prozess ohne Eigner einen Verantwortlichen vor und ordnet passende Dokumente zu. Ohne Treffer greift die App auf Session-Teilnehmer und Fachgebiets-Stichworte zurück.", true]]],
  ];
  const optWahl = k => {
    const w = ["lokal", "claude", "aus"].includes(wahl[k]) ? wahl[k] : "lokal";
    return `<select data-wahl="${esc(k)}" class="klein" style="width:auto">
      <option value="lokal" ${w === "lokal" ? "selected" : ""}>Lokale KI (Ollama, nichts verlässt den Mac)</option>
      <option value="claude" ${w === "claude" ? "selected" : ""}>Claude (Cloud)</option>
      <option value="aus" ${w === "aus" ? "selected" : ""}>Keine KI</option></select>`;
  };
  const netz = c.ki_internet || {};
  const optNetz = k => ["screenshot_benennen", "standorte_auslesen", "feststellungen_abgleich"].includes(k) ? "" : `<label class="klein row" style="gap:4px;margin:0" title="Nur mit Claude: Die KI darf für diesen Einsatzfall im Internet recherchieren (Websuche, Webseiten abrufen). Die lokale KI hat kein Internet – sie schreibt dann nur aus dem Material der App.">
      <input type="checkbox" data-netz="${esc(k)}" ${netz[k] ? "checked" : ""}> 🌐 Internetrecherche</label>`;
  const k = c.ki || {};
  app().innerHTML = `
  <h1>Auditübersicht</h1>
  ${startReiter("prompts")}
  <div class="card"><h2 style="margin-top:0">KI-Einstellungen</h2>
    <div class="klein">Lokal: ${KI ? `<span class="badge ${KI.lokal.bereit ? "ok" : "err"}">${esc(KI.lokal.text)}</span>` : "–"}</div>
    <div class="klein" style="margin-top:4px">Claude: ${KI ? `<span class="badge ${KI.claude.bereit ? "ok" : "info"}">${KI.claude.bereit ? "bereit – " + esc(KI.claude.weg === "api" ? "Anthropic-API (Schlüssel)" : "über dein Claude-Abo") : esc(KI.claude.text)}</span>` : "–"}</div>
    <div class="row" style="margin-top:10px;gap:16px;align-items:flex-end">
      <label style="flex:1">Lokales Modell (Ollama)<input id="ki-mod" value="${esc((k.stand >= 2 && k.ollama_modell) || "gemma4:26b")}" list="ki-modelle" placeholder="gemma4:26b"></label>
      <label style="flex:1" title="Für das Benennen von Screenshots. Leer: das lokale Modell, falls es Bilder versteht, sonst ein installiertes Bildmodell.">Bildmodell (Screenshots)<input id="ki-bildmod" value="${esc(k.ollama_bildmodell || "")}" list="ki-modelle" placeholder="automatisch"></label>
      <label style="flex:1">Claude nutzen über
        <select id="ki-weg"><option value="abo" ${k.claude_weg !== "api" ? "selected" : ""}>mein Claude-Abo (Claude Code, keine Zusatzkosten)</option>
          <option value="api" ${k.claude_weg === "api" ? "selected" : ""}>API-Schlüssel (separat abgerechnet)</option></select></label>
      <label style="flex:1" id="ki-key-feld" ${k.claude_weg === "api" ? "" : "hidden"}>Claude-API-Schlüssel ${KI && KI.schluessel ? `<span class="badge ok">hinterlegt</span>` : `<span class="badge info">nicht hinterlegt</span>`}
        <input id="ki-key" type="password" autocomplete="off" placeholder="${KI && KI.schluessel ? "unverändert lassen" : "sk-ant-…"}"></label>
      <button class="sekundaer" id="ki-speichern">Speichern</button>
    </div>
    <datalist id="ki-modelle">${((KI && KI.lokal.modelle) || []).map(m => `<option value="${esc(m)}">`).join("")}</datalist>
    <p class="muted klein">Ollama: von ollama.com installieren, dann im Terminal <span class="pfad">ollama pull gemma4:26b</span>.<br>
      Claude-Abo: Claude Code einmal installieren – im Terminal <span class="pfad">curl -fsSL https://claude.ai/install.sh | bash</span> –, dann <span class="pfad">claude</span> starten und mit deinem Claude-Konto (Pro/Max) anmelden.
      Die Anfragen zählen dann auf das Nutzungskontingent deines Abos. Der API-Schlüssel (nur bei „API-Schlüssel“) wird nur im Datenordner der App gespeichert und nie angezeigt.
      <button type="button" class="klein ghost" id="ki-neu-pruefen">Status neu prüfen</button></p>
  </div>
  <div class="card"><div class="row"><h2 style="margin:0">Prompts für die KI</h2><span class="muted klein" id="gespeichert"></span></div>
    <p class="muted klein">Gelten für alle Audits. Hier steht nur die fachliche Anweisung – Datenformat und Inhalte ergänzt die App selbst. Je Prompt wählst du,
      welche KI ihn ausführt. Bei „Claude“ werden die Inhalte dieses Einsatzfalls an Anthropic übertragen. Ein leeres Textfeld setzt die Voreinstellung wieder ein.</p>
    ${gruppen.map(([titel, felder]) => `<h3>${esc(titel)}</h3>${felder.map(([k, label, hilfe, mitWahl]) => `<div class="feld breit" style="margin-bottom:12px" id="prompt-${esc(k)}">
      <div class="row" style="gap:8px"><label style="margin:0">${esc(label)}</label>${promptOrt(k) ? `<button type="button" class="ghost klein" data-sprung="${esc(k)}" title="Zur Stelle in der App springen, an der dieser Prompt verwendet wird (im zuletzt geöffneten Audit)">↗ Zur Verwendung</button>` : ""}<span class="spacer"></span>${mitWahl ? optNetz(k) + optWahl(k) : `<span class="muted klein">gilt für alle</span>`}</div>
      <textarea data-prompt="${esc(k)}" rows="4">${esc(p[k] || "")}</textarea>
      <div class="muted klein">${esc(hilfe)}</div></div>`).join("")}`).join("")}
  </div>`;
  $$("[data-sprung]").forEach(b => b.onclick = () => zurVerwendung(b.dataset.sprung));
  let tm;
  $$("textarea[data-prompt]").forEach(ta => ta.oninput = () => {
    clearTimeout(tm);
    tm = setTimeout(async () => {
      const neu = {}; $$("textarea[data-prompt]").forEach(x => neu[x.dataset.prompt] = x.value);
      try { await api("PUT", "/api/config", { ki_prompts: neu }); S.cfg.ki_prompts = neu; const g = $("#gespeichert"); if (g) g.textContent = "gespeichert"; }
      catch (e) { toast(e.message, true); }
    }, 600);
  });
  $$("input[data-netz]").forEach(cb => cb.onchange = async () => {
    const neu = { ...(S.cfg.ki_internet || {}), [cb.dataset.netz]: cb.checked };
    try { await api("PUT", "/api/config", { ki_internet: neu }); S.cfg.ki_internet = neu; const g = $("#gespeichert"); if (g) g.textContent = "gespeichert"; }
    catch (e) { toast(e.message, true); cb.checked = !cb.checked; }
  });
  $$("select[data-wahl]").forEach(sel => sel.onchange = async () => {
    if (sel.value === "claude" && !confirm("Für diesen Einsatzfall Claude verwenden?\n\nDie Inhalte dieses Einsatzfalls (z. B. Transkripte, Notizen oder Vorjahresdokumente) werden dann an Anthropic übertragen.")) {
      sel.value = wahl[sel.dataset.wahl] || "lokal"; return;
    }
    const neu = {}; $$("select[data-wahl]").forEach(x => neu[x.dataset.wahl] = x.value);
    try { await api("PUT", "/api/config", { ki_auswahl: neu }); Object.assign(wahl, neu); const g = $("#gespeichert"); if (g) g.textContent = "gespeichert"; }
    catch (e) { toast(e.message, true); }
  });
  $("#ki-weg").onchange = () => { $("#ki-key-feld").hidden = $("#ki-weg").value !== "api"; };
  $("#ki-neu-pruefen").onclick = async () => { await tryApi("PUT", "/api/ki", { neu_pruefen: true }); renderPrompts(); };
  $("#ki-speichern").onclick = async () => {
    const cc = await api("GET", "/api/config");
    await tryApi("PUT", "/api/config", { ki: { ...(cc.ki || {}), anbieter: "ollama", ollama_modell: $("#ki-mod").value.trim() || "gemma4:26b", ollama_bildmodell: $("#ki-bildmod").value.trim(), stand: 2, claude_weg: $("#ki-weg").value } });
    await tryApi("PUT", "/api/ki", { neu_pruefen: true });
    if ($("#ki-key").value.trim()) await tryApi("PUT", "/api/ki", { schluessel: $("#ki-key").value.trim() });
    toast("Gespeichert."); renderPrompts();
  };
}

/* ================================================================ Auditansicht */
// Reiterleiste: Stammdatenblatt, dann je Dokument ein Reiter, dann Feststellungen und Verwaltung.
// Ansprechpartner, Notizen, Checkliste, Nachweise, Maßnahmen, Bericht und Protokoll haben keinen eigenen
// Reiter mehr (Daten bleiben erhalten; das Änderungsprotokoll ist über „Dokumente verwalten“ erreichbar).
// Obere Reihe: Arbeitsblätter (Planung und Aufzeichnungen, fließen in die Dokumente); untere Reihe: Dokumente
const TABS = [
  ["stammdaten", "Stammdatenblatt"], ["kritis", "KRITIS-Freigabe"], ["kalkulation", "Kalkulation"], ["planung", "Auditplanung"], ["teilnehmer", "Teilnehmer"],
  ["meinenotizen", "Meine Notizen"], ["coauditoren", "Co-Auditoren-Notizen"], ["audittrail", "Audittrail"], ["msprozesse", "Managementsystem und seine Prozesse"], ["msbewertung", "Bewertung des Managementsystems"], ["msthemen", "Auditierte Themen"], ["vorjahr", "Vorjahresfeststellungen"], ["feststellung", "Feststellungen"], ["zusammenfassung", "Auditzusammenfassung"], ["unterschriften", "Digitale Unterschriften"], ["abrechnung", "Auditabrechnung"], ["bnetza", "BNetzA-Dokumente"], ["veto", "Veto-Prozess"], ["dokumente", "⚙ Dokumente verwalten"],
];

// DQS-Audits: bisher nur Stammdatenblatt und Dokumentenübersicht (Ben, 15.12.2026)
const DQS_REITER = { stammdaten: "Stammdatenblatt", planung: "Auditplanung", teilnehmer: "Teilnehmer", meinenotizen: "Meine Notizen", audittrail: "Audittrail", msprozesse: "Managementsystem und seine Prozesse", msbewertung: "Bewertung des Managementsystems", msthemen: "Auditierte Themen", feststellung: "Feststellungen", abrechnung: "Auditabrechnung", veto: "Veto-Prozess", dokumente: "📄 Dokumentenübersicht" };
function reiterHtml(liste) {
  const a = S.audit;
  if (zertstelle() === "DQS") liste = liste.filter(([k]) => DQS_REITER[k]).map(([k]) => [k, DQS_REITER[k]]);
  else liste = liste.filter(([k]) => k !== "msprozesse" && k !== "msbewertung" && k !== "msthemen");   // nur DQS
  // KRITIS-Audit (Ben, 18.12.2026): Reiter „KRITIS-Freigabe“; BNetzA, Auditzusammenfassung und Vorjahr gehören zum Zertifizierungsaudit
  liste = istKritis() ? liste.filter(([k]) => !["bnetza", "zusammenfassung", "vorjahr"].includes(k)) : liste.filter(([k]) => k !== "kritis");
  return liste.map(([k, l]) => {
    const badge = k === "dokumente" && a.offene_pruefungen ? `<span class="badge err" title="Abweichungen zwischen Word und App prüfen">${a.offene_pruefungen}</span>` : "";
    return `<a href="#/audit/${a.id}/${k}" class="${S.tab === k ? "aktiv" : ""}${k === "dokumente" ? " verwaltung" : ""}">${l}${badge}</a>`;
  }).join("");
}

function renderAudit() {
  const a = S.audit;
  const angelegt = a.phase === "angelegt";
  const p = a.pruefung;
  const steps = [
    ["1. Stammdaten erfassen", p.vollstaendig || a.phase !== "entwurf"],
    ["2. Dokumente auswählen", a.phase !== "entwurf" || !p.warnungen.some(w => w.text.includes("keine Dokumente"))],
    ["3. Prüfen & bestätigen", a.phase !== "entwurf"],
    ["4. Auditordner anlegen", angelegt],
  ];
  const cur = steps.findIndex(s => !s[1]);
  app().innerHTML = `
    <nav class="tabs jahre" id="jahresleiste" hidden></nav>
    ${zertstelle() === "DQS" ? `<div class="stelle-kopf"><span class="badge">DQS</span></div>` : ""}
    ${istKritis() ? `<div class="stelle-kopf" style="display:flex;align-items:center;gap:8px"><span class="badge">TNC · KRITIS-Audit</span>
      <label class="klein" style="display:inline-flex;align-items:center;gap:6px;margin:0">Prüfumfang <select id="kritis-umfang" style="width:auto">${Object.entries(KRITIS_UMFAENGE).map(([k, l]) =>
        `<option value="${k}" ${k === (a.variante || "kritis") ? "selected" : ""}>${l}</option>`).join("")}</select></label></div>` : ""}
    ${!angelegt ? `<div class="steps">${steps.map((s, i) => `<div class="step ${s[1] ? "done" : i === cur ? "current" : ""}">${s[1] ? "✓ " : ""}${s[0]}</div>`).join("")}</div>` : ""}
    <nav class="tabs blaetter" id="reiter"><span class="reihe-titel">Arbeitsblätter</span>${reiterHtml(tabsSortiert().filter(([k]) => angelegt || (k !== "dokumente" && k !== "bnetza" && k !== "zusammenfassung" && k !== "vorjahr" && k !== "unterschriften" && k !== "veto")))}</nav>
    ${angelegt ? `<nav class="tabs dokreihe"><span class="reihe-titel">Dokumente</span><span id="doktabs" class="doktabs"><span class="muted klein">Dokumente werden geladen …</span></span></nav>` : ""}
    <div id="syncleiste" class="syncleiste"></div>
    <div id="veto-hinweis"></div>
    <div id="tab"></div>`;
  const t = $("#tab");
  ladeJahresleiste($("#jahresleiste"));   // Ben (18.12.2026): Jahresreiter über der ersten Reiterreihe (startmaske.js)
  if (angelegt) { ladeDokReiter(); vetoHinweis(a.id, S.tab); }   // Veto-Prozess (Ben, 20.12.2026)
  if ($("#kritis-umfang")) $("#kritis-umfang").onchange = async ev => {
    const r = await tryApi("POST", `/api/audits/${a.id}/kritis/umfang`, { umfang: ev.target.value },
      angelegt ? "Prüfumfang geändert – die Dokumente im Auditordner bleiben unverändert." : "Prüfumfang geändert – Vorauswahl der Dokumente angepasst.");
    if (r) { S.audit = r; renderAudit(); }
  };
  if (S.tab.startsWith("dok-")) tabDokument(t, +S.tab.slice(4));
  else if (S.tab.startsWith("erz-")) tabErzeugt(t, S.tab.slice(4));
  else ({ stammdaten: tabStammdaten, kritis: tabKritis, kalkulation: tabKalkulation, planung: tabPlanung, teilnehmer: tabTeilnehmer, meinenotizen: tabMeineNotizen, coauditoren: tabCoAuditoren, audittrail: tabAudittrail, msprozesse: tabMsProzesse, msbewertung: tabMsBewertung, msthemen: tabMsThemen, iso27001: tabIsoCheckliste, vorjahr: tabVorjahr, zusammenfassung: tabZusammenfassung, unterschriften: tabUnterschriften, abrechnung: tabAbrechnung, bnetza: tabBnetza, veto: tabVeto, dokumente: tabDokumente, ergebnis: tabErgebnis, protokoll: tabProtokoll }[S.tab]
    || (() => tabEintraege(S.tab)))(t);
  zeigeSyncLeiste();
}

/* ---------------------------------------------------------------- Arbeitsblätter Auditplanung / Teilnehmer */
const WT = ["Sonntag", "Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag"];
const naechsterTag = iso => { const d = new Date(iso + "T12:00:00"); d.setDate(d.getDate() + 1); return d.toISOString().slice(0, 10); };
// Ablaufpunkte (Pause, Gespräche, Ende …) bekommen keine Zusammenfassung (Ben, 20.12.2026)
const istAblaufZeile = p => /^\s*(pause|mittag|ende des audittages|abstimmung des audittages|eröffnungs|abschluss|tagesabschluss|auditorenzeit|auditorenabstimmung|vorgespräch|fahrt|anreise|abreise|reise|ankunft)/i.test(String(p || ""));
// ISO-Kalenderwoche eines Datums „JJJJ-MM-TT“ (Ben, 20.12.2026: Audittag-Reiter nach KW)
function kalenderwoche(iso) {
  const d = new Date(String(iso).slice(0, 10) + "T12:00:00");
  if (isNaN(d)) return "ohne Datum";
  const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  const wt = t.getUTCDay() || 7;
  t.setUTCDate(t.getUTCDate() + 4 - wt);
  const j = new Date(Date.UTC(t.getUTCFullYear(), 0, 1));
  return Math.ceil(((t - j) / 86400000 + 1) / 7);
}
const wochentag = iso => iso ? WT[new Date(iso + "T12:00:00").getDay()] : "";
// Speichern mit kurzer Verzögerung; danach werden die Dokumente im Hintergrund abgeglichen
const _speicherTimer = {};
function speichereEintrag(id, daten, sofort) {
  clearTimeout(_speicherTimer[id]);
  const los = async () => {
    try {
      const r = await api("PUT", `/api/audits/${S.audit.id}/eintraege/${id}`, { daten }); zeigeGespeichert(); planSync();
      const hw = (r && r.auswirkung && r.auswirkung.hinweise) || [];   // z. B. CF33 angelegt/entfernt (DQS, Remote-Zeit)
      if (hw.length) toast(hw.join(" "), false, 8000);
    }
    catch (e) { toast(e.message, true); }
  };
  if (sofort) return los();
  _speicherTimer[id] = setTimeout(los, 700);
}
let _planSyncT;
function planSync() {
  clearTimeout(_planSyncT);
  _planSyncT = setTimeout(() => { if (S.audit && S.audit.phase === "angelegt") syncJetzt(true).then(ladeDokReiter); }, 1500);
}
function zeigeGespeichert() { const el = $("#gespeichert"); if (el) { el.textContent = "Gespeichert"; setTimeout(() => el.textContent = "", 1500); } }

// Ben (17.12.2026): zuerst zeigen, was heute dran ist – Stufe nach dem heutigen Datum, abgelaufene Sessions ausblenden
// (Haken „Alle Sessions einblenden“, gemerkt in localStorage alleSessions).
const heuteIso = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
function sessionVorbei(s) {
  if (!s || !s.datum || s.id === "allgemein") return false;
  const h = heuteIso();
  if (s.datum !== h) return s.datum < h;
  const z = String(s.zeit || "").match(/(\d{1,2})[:.](\d{2})/g);
  if (!z) return false;
  const [hh, mm] = z[z.length - 1].split(/[:.]/).map(Number), n = new Date();
  return hh * 60 + mm < n.getHours() * 60 + n.getMinutes();
}
// liste: [[stufe, datum], …] → Stufe mit Datum heute, sonst die nächste kommende, sonst die zuletzt gelaufene
function stufeFuerHeute(liste, vorgabe) {
  const h = heuteIso(), l = liste.filter(([, d]) => d).sort((x, y) => x[1].localeCompare(y[1]));
  if (!l.length) return vorgabe;
  const heute = l.find(([, d]) => d === h);
  if (heute) return heute[0];
  const kommend = l.find(([, d]) => d > h);
  return kommend ? kommend[0] : l[l.length - 1][0];
}
const alleSessionsAn = () => localStorage.getItem("alleSessions") === "1";
const alleSessionsHaken = id => `<label class="klein row" style="gap:4px;margin:0" title="Ohne Haken sind Sessions ausgeblendet, deren Zeit vorbei ist"><input type="checkbox" id="${id}" ${alleSessionsAn() ? "checked" : ""}> Alle Sessions einblenden</label>`;
function alleSessionsBinden(t, id, neu) {
  const cb = $("#" + id, t);
  if (cb) cb.onchange = () => { localStorage.setItem("alleSessions", cb.checked ? "1" : "0"); neu(); };
}

const STUFEN_NAME = { stufe1: "Stufe 1", audit: "Stufe 2" };
const minuten = s => { const m = /^\s*(\d{1,2})[:.](\d{2})/.exec(s || ""); return m ? +m[1] * 60 + +m[2] : null; };
const hhmm = m => `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const dauerText = m => m == null || isNaN(m) ? "" : `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`;
// „1:30“ = 1 h 30 min, „1,5“ = 1,5 h, „90“ = 90 min
function dauerLesen(s) {
  s = String(s || "").trim().replace(",", ".");
  if (!s) return null;
  const m = /^(\d+):(\d{1,2})$/.exec(s);
  if (m) return +m[1] * 60 + +m[2];
  const n = parseFloat(s);
  if (isNaN(n) || n < 0) return null;
  return n <= 12 ? Math.round(n * 60) : Math.round(n);
}
function zeilenDauer(z) {
  if (z.dauer !== undefined && z.dauer !== null && z.dauer !== "") return +z.dauer;
  const v = minuten(z.von), b = minuten(z.bis);
  return v != null && b != null && b >= v ? b - v : null;
}
// wie in der Excel-Planung: Beginn = Ende der Vorzeile, Ende = Beginn + Dauer
function planZeiten(tag) {
  const zeilen = tag.zeilen || [];
  let cur = minuten(tag.beginn);
  if (cur == null) cur = zeilen.map(z => minuten(z.von)).find(v => v != null) ?? 9 * 60;
  let basis = null, basisR = null;
  return zeilen.map((z, i) => {
    // Parallelsession: Zeiten der Session davor 1:1 übernehmen, die Uhr läuft nicht weiter
    if (z.parallel && i > 0 && basisR) { z.dauer = zeilenDauer(basis); delete z.von; delete z.bis; return basisR; }
    if (z.dauer === undefined && minuten(z.von) != null) cur = minuten(z.von); // ältere Zeile mit fester Uhrzeit
    const d = zeilenDauer(z);
    basis = z;
    if (d == null) return (basisR = [hhmm(cur), ""]);
    const r = [hhmm(cur), hhmm(cur + d)]; cur += d; return (basisR = r);
  });
}
// zusammenhängende angehakte Zeilen (Auditblock) um Zeile i
function blockLauf(zeilen, i) {
  let a = i; while (a > 0 && zeilen[a - 1].block) a--;
  let e = i; while (e + 1 < zeilen.length && zeilen[e + 1].block) e++;
  return [a, e];
}
// Textfelder wachsen mit dem Inhalt (Thema komplett lesbar)
// Ben (20.12.2026): Felder in (noch) verborgenen Audittagen haben keine Höhe – sie werden gemessen, sobald sie sichtbar werden
const autoHochBeob = typeof ResizeObserver === "function" ? new ResizeObserver(eintraege => eintraege.forEach(e => {
  const ta = e.target; if (ta.offsetParent !== null && ta._hochF) ta._hochF();
})) : null;
function autoHoch(root) {
  $$("textarea.auto-hoch", root).forEach(ta => {
    const f = () => {
      if (ta.offsetParent === null) return;   // verborgen: später messen
      const alt = ta.style.height; ta.style.height = "auto";
      const h = ta.scrollHeight + 2 + "px"; ta.style.height = h;
      if (alt === h) return;
    };
    ta._hochF = f;
    ta.rows = Math.max(1, String(ta.value || "").split("\n").length);   // ohne Messung wenigstens alle Zeilen
    f(); ta.addEventListener("input", f);
    if (autoHochBeob) autoHochBeob.observe(ta);
  });
}
// Gruppe paralleler Sessions um Zeile i (Basiszeile + direkt folgende Parallelzeilen)
function parallelGruppe(zeilen, i) {
  let a = i; while (a > 0 && zeilen[a].parallel) a--;
  let e = a; while (e + 1 < zeilen.length && zeilen[e + 1].parallel) e++;
  return [a, e];
}
const istTeam = s => /^(team|alle)$/i.test(s.trim());

async function tabPlanung(t) {
  const a = S.audit, sd = a.stammdaten;
  const [alleTage, tn, info, pinfo] = await Promise.all([api("GET", `/api/audits/${a.id}/eintraege?art=audittag`),
    api("GET", `/api/audits/${a.id}/eintraege?art=teilnehmer`), api("GET", `/api/audits/${a.id}/planung`),
    api("GET", `/api/audits/${a.id}/eintraege?art=planungsinfo`)]);
  let pi = pinfo[0] || null;
  const noetig = info.stufe1.noetig;
  // Ben (15.12.2026): oben Reiter je Stufe – eine Maske für Stufe 1, eine für Stufe 2 (Gesamtübersicht als eigener Reiter)
  if (S.planStufeAudit !== S.audit.id) {   // beim Öffnen: Stufe, die heute dran ist (Ben, 17.12.2026)
    S.planStufeAudit = S.audit.id;
    S.planStufe = noetig ? stufeFuerHeute(alleTage.map(x => [x.stufe1 ? "stufe1" : "audit", x.datum]), "stufe1") : "audit";
  }
  if (!["uebersicht", "stufe1", "audit"].includes(S.planStufe) || (!noetig && S.planStufe === "stufe1")) S.planStufe = noetig ? "stufe1" : "audit";
  const kat = Object.fromEntries(info.themen.map(x => [x.thema, x]));
  const team = info.team;
  const orte = (sd.Standorte || []).map(x => x.name).filter(Boolean);
  const adrs = info.standort_adressen || [], adrHaupt = (adrs[0] || {}).adresse || "";
  const tagStufe = tag => noetig && tag.stufe1 ? "stufe1" : "audit";
  const sortiert = l => l.sort((x, y) => String(x.datum || "9999").localeCompare(String(y.datum || "9999")) || x._id - y._id);
  const daten = tag => { const d = { ...tag }; delete d._id; return d; };
  const speichern = (tag, sofort) => { planZeiten(tag); return speichereEintrag(tag._id, daten(tag), sofort); }; // gleicht Parallelsessions ab
  let aktiverTag = null;

  const tagHinweise = tag => {
    const st = tagStufe(tag), [von, bis] = info.zeitraum[st], h = [];
    if (tag.stufe1 && !noetig) return h;
    if (!tag.datum) h.push("Noch kein Datum.");
    else if (von && bis && (tag.datum < von || tag.datum > bis))
      h.push(`Liegt außerhalb des Auditzeitraums ${deDatum(von)} – ${deDatum(bis)} laut Stammdatenblatt.`);
    if (tag.datum && alleTage.filter(x => tagStufe(x) === st && !(x.stufe1 && !noetig) && x.datum === tag.datum).length > 1) h.push("Datum ist doppelt geplant.");
    return h;
  };
  const kuerzelVon = tok => { tok = tok.trim().toLowerCase(); const m = team.find(p => p.kuerzel.toLowerCase() === tok || p.name.toLowerCase() === tok); return m ? m.kuerzel : null; };
  const kuerzelDer = z => { const toks = String(z.auditor || "").split(/[,;/+&]/).map(x => x.trim()).filter(Boolean);
    return toks.some(istTeam) ? new Set(team.map(p => p.kuerzel)) : new Set(toks.map(kuerzelVon).filter(Boolean)); };
  // Kürzel, die in einer parallel laufenden Session derselben Gruppe schon auditieren -> {Kürzel: Nr.}
  const belegtIn = (tag, i) => { const zl = tag.zeilen || [], [a, e] = parallelGruppe(zl, i), out = {};
    for (let j = a; j <= e; j++) if (j !== i) kuerzelDer(zl[j]).forEach(k => { out[k] = out[k] || j + 1; });
    return out; };
  const zahlDe = v => { let s = String(v ?? "").trim(); if (!s) return null; if (s.includes(",")) s = s.replace(/\./g, "").replace(",", "."); const n = parseFloat(s); return isNaN(n) ? null : n; };
  const hDe = min => (Math.round(min / 60 * 100) / 100).toLocaleString("de-DE", { maximumFractionDigits: 2 });
  const proz = (x, y) => y ? `${Math.round(x / y * 100)} %` : "–";
  // wie „Auditaufteilung“: je Zeile zählt die Dauer für jedes Kürzel in der Spalte Auditor („Team“ = alle)
  const auswertung = tage => {
    const ks = team.map(p => p.kuerzel), ist = {}, remote = {}, allein = {}, getrennt = {}, unbekannt = new Set();
    ks.forEach(x => { ist[x] = 0; remote[x] = 0; allein[x] = 0; getrennt[x] = Object.fromEntries(ks.map(y => [y, 0])); });
    tage.forEach(tag => (tag.zeilen || []).forEach(z => {
      const d = zeilenDauer(z) || 0, toks = String(z.auditor || "").split(/[,;/+&]|\s+und\s+/).map(x => x.trim()).filter(Boolean);
      if (!d || !toks.length || z.anrechenbar === false) return;   // DQS: „Anrechenbar: Nein“ zählt nicht zur Auditzeit
      const da = new Set();
      if (toks.some(istTeam)) ks.forEach(x => da.add(x));
      else toks.forEach(tok => { const x = kuerzelVon(tok); if (x) da.add(x); else unbekannt.add(tok); });
      da.forEach(x => {
        ist[x] += d; if (z.remote) remote[x] += d; if (da.size === 1) allein[x] += d;
        ks.forEach(y => { if (y !== x && !da.has(y)) getrennt[x][y] += d; });
      });
    }));
    const summe = Object.values(ist).reduce((x, y) => x + y, 0), remoteSumme = Object.values(remote).reduce((x, y) => x + y, 0);
    return { ist, remote, allein, getrennt, summe, remoteSumme, unbekannt: [...unbekannt] };
  };
  // Zeiten je Standard aus der Beauftragung (Standard 1–4); Summe = Summe je Standard, sonst die Gesamtfelder
  const stdZeilen = () => [1, 2, 3, 4].map(i => ({ i, name: (() => { const v = String(sd["Standard" + i] || "").trim();
      return !v || /^[-–—.\s]*$/.test(v) ? "" : /^sonstig/i.test(v) ? (String(sd["Stand" + i] || "").split(":")[0].trim() || v) : v; })(),
    audit: zahlDe(sd["Beauftragt_Audit" + i]), s1: zahlDe(sd["Beauftragt_S1" + i]), vn: zahlDe(sd["Beauftragt_VN" + i]), gruppe: String(sd["Beauftragt_Gruppe" + i] || "") }))
    .filter(x => x.name);
  const summeVon = (l, k) => l.some(x => x[k] != null) ? l.reduce((a, x) => a + (x[k] || 0), 0) : null;
  const dqsS = info.dqs_soll;   // DQS: Auditzeit laut Bestellung (Ben, 15.12.2026)
  // Ben (15.12.2026): DQS-Auditplanung mit den Spalten des DQS-Auditzeitplans (Excel-Export/-Import des DQS Audit-Managers)
  const istDqs = !!dqsS, dqsOrte = info.dqs_standorte || [];
  const soll = () => { if (dqsS) return { audit: dqsS.bestellung ? dqsS.audit : null, s1: dqsS.bestellung ? dqsS.s1 : null, vn: null,
    remoteMax: zahlDe(sd.RemoteAnteilMax) ?? 30 };
    // Ben (17.12.2026, Iberdrola): Positionen ohne Standard (z. B. BSI-KritisV 3 h + 1 h V/N) stehen nur in der
    // Gesamtsumme der Beauftragung – ist sie größer als die Summe je Standard, gilt sie
    const groesser = (a, b) => a == null ? b : b == null ? a : Math.max(a, b);
    const l = stdZeilen(); return { audit: groesser(summeVon(l, "audit"), zahlDe(sd.Beauftragt_Auditzeit)), s1: summeVon(l, "s1") ?? zahlDe(sd.Beauftragt_AuditzeitS1),
    vn: groesser(summeVon(l, "vn"), zahlDe(sd.Beauftragt_VN)), remoteMax: zahlDe(sd.RemoteAnteilMax) ?? 30 }; };
  const _sollAlt = () => ({ audit: zahlDe(sd.Beauftragt_Auditzeit), s1: zahlDe(sd.Beauftragt_AuditzeitS1), vn: zahlDe(sd.Beauftragt_VN),
    remoteMax: zahlDe(sd.RemoteAnteilMax) ?? 30 });
  const sollStufe = st => { const s = soll(); if (!noetig) return s.audit; if (st === "stufe1") return s.s1; return s.audit != null ? s.audit - (s.s1 || 0) : null; };
  const diffBadge = (istMin, sollH, text) => sollH == null ? "" : (() => { const d = Math.round(istMin - sollH * 60);
    return `<span class="badge ${Math.abs(d) < 1 ? "ok" : d > 0 ? "warn" : "err"}">${esc(text || "Ist – Soll")}: ${d < 0 ? "−" : "+"}${esc(hDe(Math.abs(d)))} h</span>`; })();
  // Ben (18.12.2026): jeden Auditplan gegen die Kriterien des DQS-Prüfprotokolls „Auditplan“ prüfen;
  // Ergebnis als grüne/rote Lampe in der Gesamtübersicht. ok: true = grün, false = rot, null = nicht prüfbar (grau)
  const RX_ABSTIMMUNG = /auditorenabstimmung|auditorenzeit|auditorenbesprechung|teambesprechung|interne\s+abstimmung|abstimmung\s+(im|des)\s+auditteam/i;
  const RX_ABSCHLUSS_VORB = /vorbereitung\s+(der|des|zur|zum)?\s*abschluss/i;
  const RX_PAUSE_REISE = /pause|mittag|reise|fahrt|transfer/i;
  const planPruefung = st => {
    const tage = alleTage.filter(x => tagStufe(x) === st && !(x.stufe1 && !noetig)), ks = team.map(p => p.kuerzel);
    const da = z => { const toks = String(z.auditor || "").split(/[,;/+&]|\s+und\s+/).map(x => x.trim()).filter(Boolean);
      const s = new Set(); if (toks.some(istTeam)) ks.forEach(x => s.add(x)); else toks.forEach(tok => { const x = kuerzelVon(tok); if (x) s.add(x); }); return s; };
    const zaehlt = z => (zeilenDauer(z) || 0) > 0 && z.anrechenbar !== false && da(z).size > 0;
    const ausw = auswertung(tage), summe = ausw.summe, sollH = sollStufe(st), out = [];
    const tagName = tag => tag.datum ? deDatum(tag.datum) : "Tag ohne Datum";
    // 1. Gesamtzeit im Plan = beauftragte Zeit (PT × 8 h)
    out.push({ text: "Die im Auditplan dokumentierte Gesamtzeit muss der Anzahl der PT in der Auditplanung entsprechen",
      ok: sollH == null || !tage.length ? null : Math.abs(summe - sollH * 60) < 1,
      info: sollH == null ? "Keine beauftragte Auditzeit hinterlegt." : `Plan ${hDe(summe)} h (${(summe / 480).toLocaleString("de-DE", { maximumFractionDigits: 2 })} PT), beauftragt ${hDe(sollH * 60)} h (${(sollH / 8).toLocaleString("de-DE", { maximumFractionDigits: 2 })} PT).` });
    // 2. höchstens 10 h Auditzeit je Auditor und Tag
    const zuviel = [];
    tage.forEach(tag => { const m = {}; (tag.zeilen || []).forEach(z => { if (zaehlt(z)) da(z).forEach(k => m[k] = (m[k] || 0) + zeilenDauer(z)); });
      Object.entries(m).forEach(([k, v]) => { if (v > 600) zuviel.push(`${k} am ${tagName(tag)}: ${hDe(v)} h`); }); });
    out.push({ text: "Die Auditzeit pro Auditor darf nicht größer als 10 h pro Tag sein.", ok: tage.length ? !zuviel.length : null,
      info: zuviel.length ? zuviel.join("; ") : "" });
    // 3. mehrere Auditoren: höchstens 50 % der Auditzeit gemeinsam
    let gemeinsam = 0;
    tage.forEach(tag => (tag.zeilen || []).forEach(z => { if (zaehlt(z)) { const n = da(z).size; if (n > 1) gemeinsam += zeilenDauer(z) * n; } }));
    const mehrere = new Set(tage.flatMap(tag => (tag.zeilen || []).filter(zaehlt).flatMap(z => [...da(z)]))).size > 1 || team.length > 1;
    out.push({ text: "Wenn es mehr als einen Auditor gibt, darf das Auditteam in Summe nur max. 50 % der gesamten Auditzeit gemeinsam auditieren.",
      ok: !mehrere ? true : summe ? gemeinsam <= summe / 2 + 0.5 : null,
      info: !mehrere ? "Nur ein Auditor." : summe ? `Gemeinsam auditiert: ${hDe(gemeinsam)} h von ${hDe(summe)} h = ${proz(gemeinsam, summe)}.` : "" });
    // 4. erster bis letzter Audittag = Zeitraum in der Auditplanung (Stammdatenblatt)
    const [von, bis] = info.zeitraum[st] || ["", ""], daten = tage.map(x => x.datum).filter(Boolean).sort();
    const ohne = tage.length - daten.length, erst = daten[0], letzt = daten[daten.length - 1];
    out.push({ text: "Die Zeitspanne über alle im Auditplan aufgeführten Audittage muss deckungsgleich mit der in der Auditplanung erfassten Zeitspanne (erster bis letzter Audittag) sein.",
      ok: !von || !tage.length ? null : !ohne && erst === von && letzt === (bis || von),
      info: !von ? "Im Stammdatenblatt fehlt der Auditzeitraum." : `Plan: ${erst ? deDatum(erst) + " – " + deDatum(letzt) : "–"}${ohne ? ` (${ohne} Tag(e) ohne Datum)` : ""}, Auditplanung: ${deDatum(von)} – ${deDatum(bis || von)}.` });
    // 5. „Auditorenabstimmung“ höchstens 10 % der Zeit des Tages
    const abst = [];
    tage.forEach(tag => { let ges = 0, ab = 0;
      (tag.zeilen || []).forEach(z => { const n = da(z).size || 1, d = zeilenDauer(z) || 0;
        if (zaehlt(z)) ges += d * n; if (RX_ABSTIMMUNG.test(z.prozess || "")) ab += d * n; });
      if (ab && ab > ges * 0.1 + 0.5) abst.push(`${tagName(tag)}: ${hDe(ab)} h von ${hDe(ges)} h = ${proz(ab, ges)}`); });
    out.push({ text: "Die Aktivität „Auditorenabstimmung“ darf max. 10 % der für den Tag geplanten Zeit ausmachen.", ok: tage.length ? !abst.length : null,
      info: abst.join("; ") });
    // 6. „Vorbereitung der Abschlussbesprechung“ höchstens 10 % der gesamten Auditzeit
    let vorb = 0;
    tage.forEach(tag => (tag.zeilen || []).forEach(z => { if (RX_ABSCHLUSS_VORB.test(z.prozess || "")) vorb += (zeilenDauer(z) || 0) * (da(z).size || 1); }));
    out.push({ text: "Die Aktivität „Vorbereitung der Abschlussbesprechung“ darf max. 10 % der gesamten Auditzeit ausmachen.",
      ok: !vorb ? (tage.length ? true : null) : summe ? vorb <= summe * 0.1 + 0.5 : false,
      info: vorb ? `${hDe(vorb)} h von ${hDe(summe)} h = ${proz(vorb, summe)}.` : "" });
    // 7. Mittagspause und Reisen nicht anrechenbar
    const anr = [];
    tage.forEach(tag => (tag.zeilen || []).forEach(z => { if (RX_PAUSE_REISE.test(z.prozess || "") && zaehlt(z)) anr.push(`${tagName(tag)}: ${z.prozess}`); }));
    out.push({ text: "Die Aktivitäten „Mittagspause“ und „Reisen“ dürfen nicht als anrechenbar für die Auditzeit gekennzeichnet sein.",
      ok: tage.length ? !anr.length : null, info: anr.length ? anr.join("; ") + (istDqs ? " – Haken „Anrechenbar“ entfernen." : " – Auditor entfernen, sonst zählt die Zeile zur Auditzeit.") : "" });
    return { st, tage: tage.length, kriterien: out, ok: !tage.length ? null : out.some(x => x.ok === false) ? false : out.every(x => x.ok === true) ? true : null };
  };
  const lampe = ok => `<span class="lampe ${ok === true ? "gruen" : ok === false ? "rot" : "grau"}" title="${ok === true ? "erfüllt" : ok === false ? "nicht erfüllt" : "nicht prüfbar"}"></span>`;
  const piSpeichern = async d => {
    d = { ...(pi || {}), ...d }; delete d._id;
    if (pi) { await api("PUT", `/api/audits/${a.id}/eintraege/${pi._id}`, { daten: d }); pi = { ...d, _id: pi._id }; }
    else { const r = await api("POST", `/api/audits/${a.id}/eintraege`, { art: "planungsinfo", daten: d }); pi = { ...d, _id: r.id }; }
    zeigeGespeichert();
  };

  // Ben (15.12.2026): „Auditplanung abgeschlossen“ setzt den Status auf „Angelegt“
  function planAbschlussKnopf() {
    const rang = ["Entwurf", "Stammdaten bestätigt", "Angelegt", "In Durchführung", "Bericht in Arbeit", "Abgeschlossen"].indexOf(S.audit.status);
    if (S.audit.phase !== "angelegt") return "";
    if (rang >= 2) return `<span class="badge ok" title="Status: ${esc(S.audit.status)}">✓ Auditplanung abgeschlossen</span>`;
    return `<button type="button" class="klein" id="plan-abschluss" title="Setzt den Status auf „Angelegt“. Ab dem ersten Audittag wechselt er automatisch auf „In Durchführung“.">✓ Auditplanung abgeschlossen</button>`;
  }
  function planKnoepfe() {
    if ($("#plan-ue-zone", t)) ablageEinrichten($("#plan-ue-zone", t), async files => {
      const dateien = await dateienAlsBase64(files);
      let r;
      try {
        r = await api("POST", `/api/audits/${a.id}/planung/uebernehmen`, { dateien });
        if (r.rueckfrage) {
          if (!confirm(r.rueckfrage)) return;
          r = await api("POST", `/api/audits/${a.id}/planung/uebernehmen`, { dateien, ersetzen: true });
        }
      } catch (e) { return toast(e.message, true, 9000); }
      if (r.vorlage) { toast(`DQS-Auditzeitplan gemerkt (noch ohne Zeilen): ${r.standorte.length} Standort(e), Auditoren ${r.auditoren.join(", ") || "–"}. Der Export füllt genau diese Datei aus.`, false, 9000); return tabPlanung(t); }
      toast(`${r.dqs ? "DQS-Auditplan eingelesen" : "Auditplan übernommen"}: ${r.tage} Audittag(e), ${r.sitzungen} Zeile(n)${r.ersetzt ? `, ${r.ersetzt} bisherige(r) Tag(e) ersetzt (aufbewahrt)` : ""}.`
        + (r.umsetzung.length ? ` Daten in den Auditzeitraum gelegt: ${r.umsetzung.join(", ")}.` : "")
        + ((r.hinweise || []).length ? " Bitte prüfen: " + r.hinweise.join(" ") : ""), !!(r.hinweise || []).length, 12000);
      planSync(); tabPlanung(t);
    });
    if ($("#plan-abschluss", t)) $("#plan-abschluss", t).onclick = async () => {
      const rot = (noetig ? ["stufe1", "audit"] : ["audit"]).map(planPruefung).flatMap(x => x.kriterien.filter(k => k.ok === false).map(k => (noetig ? STUFEN_NAME[x.st] + ": " : "") + k.text));
      if (rot.length && !confirm(`Die Prüfung des Auditplans ist nicht bestanden:\n\n• ${rot.join("\n• ")}\n\nTrotzdem abschließen?`)) return;
      const r = await tryApi("POST", `/api/audits/${a.id}/planung-abgeschlossen`, {}, "Auditplanung abgeschlossen – Status: Angelegt");
      if (r) { S.audit = { ...S.audit, ...r }; zeigeAktiv(); render(); }
    };
    if ($("#dqs-export", t)) $("#dqs-export", t).onclick = async () => {
      try {
        const r = await api("POST", `/api/audits/${a.id}/planung/dqs-export`, {});
        toast(`${r.datei}: ${r.zeilen} Zeile(n)${r.aus_vorlage ? " in die abgelegte DQS-Datei eingetragen" : ""}.`
          + (r.hinweise.length ? " " + r.hinweise.join(" ") : ""), !!r.hinweise.length, 12000);
      } catch (e) { toast(e.message, true); }
    };
    if ($("#vollbild", t)) $("#vollbild", t).onclick = () => { document.body.classList.toggle("planvoll"); render(); };
    if ($("#themen-umschalten", t)) $("#themen-umschalten", t).onclick = () => { S.planThemenAus = !S.planThemenAus; render(); };
  }
  if (!S._planEsc) {
    S._planEsc = true;
    document.addEventListener("keydown", e => {
      if (e.key !== "Escape" || !document.body.classList.contains("planvoll")) return;
      document.body.classList.toggle("planvoll", false);
      const b = $("#vollbild"); if (b) b.textContent = "⛶ Vollbild";
    });
  }
  const ueZone = () => `
    <div class="dropzone" id="plan-ue-zone" tabindex="0"><input type="file" accept="${dqsS ? ".docx,.pdf,.xlsx" : ".docx,.pdf"}" multiple hidden>
      <span class="dz-text">${dqsS ? "DQS-Auditzeitplan (Excel aus dem DQS Audit-Manager) oder DQS-Auditplan (PDF, Stufe 1 und/oder Stufe 2) hierher ziehen oder klicken – Audittage, Zeiten, Themen, Normkapitel, Teilnehmer, Auditoren und Remote werden ausgelesen, die Datei wird im Auditordner abgelegt. Ein neuer Plan derselben Stufe ersetzt die bisherige Planung (wird aufbewahrt)."
        : "Aus verbundenem Audit übernehmen: ausgefüllten Auditplan (Word oder PDF) hierher ziehen oder klicken – Sessions, Zeiten, Themen, Personen und Normforderungen werden 1:1 übernommen, die Audittage auf den Auditzeitraum dieses Audits gelegt."}</span></div>`;
  // Ben (18.12.2026): in der Gesamtübersicht jeden Tag des Auditzeitraums anhaken, dann „Auditplanung erstellen“ –
  // Vorschlag mit Abstimmung des Audittages, fachlichen Sessions, Auditorenzeit (ab 2 Auditoren), Tagesabschlussgespräch
  // und „Ende des Audittages“. DQS: Sessions aus dem abgelegten Auditzyklusplan (Prozesse, die dieses Jahr dran sind).
  const WT = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"];
  const zeitraumTage = st => { const [von, bis] = info.zeitraum[st] || ["", ""]; const out = [];
    if (!von) return out; let d = von; while (d <= (bis || von) && out.length < 62) { out.push(d); d = naechsterTag(d); } return out; };
  const wtNr = iso => new Date(iso + "T12:00:00").getDay();
  const gewaehlteTage = st => { const gem = ((pi && pi.vorschlag_tage) || {})[st];
    const liste = zeitraumTage(st);
    if (Array.isArray(gem)) return gem.filter(d => liste.includes(d));
    const geplant = alleTage.filter(x => tagStufe(x) === st && !(x.stufe1 && !noetig)).map(x => x.datum).filter(d => liste.includes(d));
    return geplant.length ? geplant : liste.filter(d => ![0, 6].includes(wtNr(d))); };
  function vorschlagKarte(stufen) {
    const z = info.dqs_zyklus;
    return `<div class="card planvorschlag"><div class="row"><b>Audittage auswählen und Auditplanung erstellen</b>
      <span class="muted klein">Tage anhaken, an denen auditiert wird – der Auditmanager erstellt daraus einen Auditplanvorschlag</span></div>
      ${stufen.map(st => { const l = zeitraumTage(st), gew = gewaehlteTage(st);
        return `<div class="vorschlag-stufe"><div class="klein"><b>${noetig ? STUFEN_NAME[st] : "Auditzeitraum"}</b>
          ${l.length ? `<span class="muted">${esc(deDatum(l[0]))} – ${esc(deDatum(l[l.length - 1]))}, ${gew.length} von ${l.length} Tag(en) gewählt</span>` : ""}</div>
          ${l.length ? `<div class="vorschlag-tage">${l.map(d => `<label class="vorschlag-tag ${[0, 6].includes(wtNr(d)) ? "we" : ""}">
            <input type="checkbox" data-vtag="${st}" value="${d}" ${gew.includes(d) ? "checked" : ""}> ${WT[wtNr(d)]} ${esc(deDatum(d).slice(0, 6))}</label>`).join("")}</div>`
          : `<p class="hinweis warn klein">Im Stammdatenblatt fehlt der Zeitraum${noetig && st === "stufe1" ? " für Stufe 1" : ""}.</p>`}</div>`; }).join("")}
      ${istDqs ? `<div class="vorschlag-zyklus">
        <div class="dropzone klein" id="zyklus-zone" tabindex="0"><input type="file" accept=".xlsx,.xlsm,.docx,.pdf,.csv" hidden>
          <span class="dz-text">${z ? `Auditzyklusplan: <b>${esc(z.datei)}</b> – zum Ersetzen neue Datei hierher ziehen oder klicken`
            : "DQS-Auditzyklusplan hierher ziehen oder klicken (Excel, Word, PDF) – geplant werden die Prozesse, die im Zyklusplan für dieses Jahr dran sind"}</span></div>
        ${z ? `<div class="row klein">Spalte für dieses Audit: <select id="zyklus-spalte"><option value="">– bitte wählen –</option>
            ${z.spalten.map(x => `<option ${x === z.spalte ? "selected" : ""}>${esc(x)}</option>`).join("")}</select>
            <span class="muted">${z.spalte ? `${z.faellig.length} von ${z.prozesse} Prozess(en) fällig${z.spalte_fest ? "" : " (automatisch nach Jahr/Auditart gewählt)"}` : "keine Spalte erkannt"}</span></div>
          ${z.faellig.length ? `<div class="klein muted">${z.faellig.map(p => esc(p.name)).join(" · ")}</div>` : ""}`
          : `<p class="muted klein">Ohne Zyklusplan werden alle Prozesse aus „Managementsystem und seine Prozesse“ eingeplant.</p>`}</div>` : ""}
      <div class="row" style="margin-top:8px"><label class="klein">Beginn <input type="time" id="vorschlag-beginn" value="${esc((pi && pi.vorschlag_beginn) || "09:00")}"></label>
        <span class="spacer"></span><button type="button" id="vorschlag-erstellen">🗓 Auditplanung erstellen</button></div>
      <p class="muted klein">Jeder Tag beginnt mit „Abstimmung des Audittages“ (am ersten Tag danach das Eröffnungsgespräch) und endet mit
        ${team.length > 1 ? "30 Minuten Auditorenzeit, " : ""}dem Tagesabschlussgespräch (am letzten Tag dem Abschlussgespräch) und „Ende des Audittages“.
        Dazwischen die fachlichen Sessions${team.length > 1 ? " – parallel je Auditor" : ""}, verteilt auf die beauftragte Auditzeit; gegen 12 Uhr eine Mittagspause.
        Eine vorhandene Planung wird nur nach Rückfrage ersetzt und aufbewahrt.</p></div>`;
  }
  function vorschlagBinden(stufen) {
    $$("[data-vtag]", t).forEach(cb => cb.onchange = async () => {
      const st = cb.dataset.vtag, gew = $$(`[data-vtag="${st}"]`, t).filter(x => x.checked).map(x => x.value);
      await piSpeichern({ vorschlag_tage: { ...((pi && pi.vorschlag_tage) || {}), [st]: gew } }); render();
    });
    if ($("#vorschlag-beginn", t)) $("#vorschlag-beginn", t).onchange = e => piSpeichern({ vorschlag_beginn: e.target.value });
    if ($("#zyklus-zone", t)) ablageEinrichten($("#zyklus-zone", t), async files => {
      try {
        const r = await api("POST", `/api/audits/${a.id}/planung/zyklusplan`, { dateien: await dateienAlsBase64(files) });
        info.dqs_zyklus = r;
        toast(`Auditzyklusplan eingelesen: ${r.prozesse} Prozess(e)` + (r.spalte ? `, Spalte „${r.spalte}“: ${r.faellig.length} fällig.` : " – bitte die Spalte für dieses Audit wählen."), !r.spalte, 9000);
        render();
      } catch (e) { toast(e.message, true, 12000); }
    });
    if ($("#zyklus-spalte", t)) $("#zyklus-spalte", t).onchange = async e => {
      try { info.dqs_zyklus = await api("PUT", `/api/audits/${a.id}/planung/zyklusplan`, { spalte: e.target.value }); render(); }
      catch (err) { toast(err.message, true); }
    };
    if ($("#vorschlag-erstellen", t)) $("#vorschlag-erstellen", t).onclick = async () => {
      const auswahl = {}, sollH = {};
      stufen.forEach(st => { const g = gewaehlteTage(st); if (g.length) { auswahl[st] = g; sollH[st] = sollStufe(st); } });
      if (!Object.keys(auswahl).length) return toast("Bitte zuerst die Tage anhaken, an denen auditiert wird.", true);
      const body = { stufen: auswahl, soll: sollH, beginn: ($("#vorschlag-beginn", t) || {}).value || "09:00" };
      let r;
      try {
        r = await api("POST", `/api/audits/${a.id}/planung/vorschlag`, body);
        if (r.rueckfrage) { if (!confirm(r.rueckfrage)) return; r = await api("POST", `/api/audits/${a.id}/planung/vorschlag`, { ...body, ersetzen: true }); }
      } catch (e) { return toast(e.message, true, 12000); }
      toast(`Auditplanvorschlag erstellt: ${r.tage} Audittag(e), ${r.zeilen} Zeile(n); Sessions aus ${r.herkunft}`
        + (r.ersetzt ? `, ${r.ersetzt} bisherige(r) Tag(e) ersetzt (aufbewahrt)` : "") + "."
        + (r.hinweise.length ? " Bitte prüfen: " + r.hinweise.join(" ") : ""), !!r.hinweise.length, 15000);
      planSync(); tabPlanung(t);
    };
  }
  function renderUebersicht(navHtml, probleme) {
    const tageVon = st => alleTage.filter(x => tagStufe(x) === st && !(x.stufe1 && !noetig));
    const stufen = noetig ? ["stufe1", "audit"] : ["audit"];
    const A = { gesamt: auswertung(stufen.flatMap(tageVon)) };
    stufen.forEach(st => A[st] = auswertung(tageVon(st)));
    const s = soll(), vn = (pi && pi.vn) || {}, stdl = stdZeilen();
    const vnMin = k => Math.round((zahlDe(vn[k]) || 0) * 60);
    const vnSumme = team.reduce((x, p) => x + vnMin(p.kuerzel), 0);
    const g = A.gesamt, remoteMaxMin = s.audit != null ? s.audit * 60 * s.remoteMax / 100 : null;
    const ansicht = S.planMatrix && A[S.planMatrix] ? S.planMatrix : "gesamt";
    const M = A[ansicht];
    const kachel = (titel, wert, unter, badge) => `<div class="kachel"><div class="muted klein">${titel}</div><div class="kachel-wert">${wert}</div>
      <div class="klein">${unter || ""} ${badge || ""}</div></div>`;
    const sollFeld = (k, label, hilfe) => `<label class="klein">${esc(label)}<input data-soll="${k}" inputmode="decimal" value="${esc(sd[k] || "")}" placeholder="${esc(hilfe || "")}"></label>`;
    const zelle = (k, ph) => `<td><input data-soll="${k}" inputmode="decimal" value="${esc(sd[k] || "")}" placeholder="${esc(ph || "")}" style="width:80px"></td>`;
    const rm = h => h == null ? "–" : hDe(h * 60 * s.remoteMax / 100) + " h";
    const enthalten = x => x.audit == null && x.vn == null && x.gruppe ? stdl.find(y => y !== x && y.gruppe === x.gruppe && (y.audit != null || y.vn != null)) : null;
    const tageInfo = st => { const l = tageVon(st); return `${l.length} Tag(e)${l.length ? ": " + l.map(x => esc(deDatum(x.datum) || "ohne Datum")).join(", ") : ""}`; };
    t.innerHTML = `
    <div class="row"><h2 style="margin:0">Auditplanung</h2><span class="muted klein" id="gespeichert"></span>
      <span class="spacer"></span>
      ${false ? `<button type="button" class="klein sekundaer" id="themen-umschalten">${S.planThemenAus ? "Themenleiste einblenden" : "Themenleiste ausblenden"}</button>` : ""}
      ${planAbschlussKnopf()}
      <button type="button" class="klein sekundaer" id="vollbild">${document.body.classList.contains("planvoll") ? "Vollbild beenden" : "⛶ Vollbild"}</button></div>
    <p class="muted klein">${esc(info.stufe1.grund)}. Übersicht über Stufe 1 und Stufe 2 zusammen: Zeiten aus der Beauftragung, geplante Auditzeit je Auditor,
      Remote-Anteil, Verteilung der Vor- und Nachbereitung und wie viel jeder Auditor getrennt von den anderen auditiert.</p>
    ${navHtml}
    ${ueZone()}
    ${vorschlagKarte(stufen)}
    ${probleme.length ? `<div class="hinweis err"><b>⚠ Auditplan passt nicht zum Stammdatenblatt</b><ul>${probleme.map(p => `<li>${esc(p)}</li>`).join("")}</ul></div>` : ""}
    ${(() => { const P = stufen.map(planPruefung), gesamt = P.some(x => x.ok === false) ? false : P.every(x => x.ok === true) ? true : null;
      return `<div class="card planpruefung"><div class="row">${lampe(gesamt)}<b>Prüfung Auditplan</b>
        <span class="muted klein">Kriterien des Prüfprotokolls „Auditplan“; wird bei jeder Änderung neu geprüft</span><span class="spacer"></span>
        <span class="badge ${gesamt === true ? "ok" : gesamt === false ? "err" : ""}">Gesamtbewertung: ${gesamt === true ? "bestanden" : gesamt === false ? "nicht bestanden" : "noch nicht vollständig prüfbar"}</span></div>
        <div class="tabelle-scroll"><table class="zeiten"><thead><tr><th>Prüfung</th>${P.map(x => `<th class="mitte">${noetig ? STUFEN_NAME[x.st] : "Ergebnis"}</th>`).join("")}</tr></thead><tbody>
        ${P[0].kriterien.map((k, i) => `<tr><td>${esc(k.text)}${P.map(x => x.kriterien[i].ok === false && x.kriterien[i].info || x.kriterien[i].ok === null && x.kriterien[i].info
            ? `<div class="klein ${x.kriterien[i].ok === false ? "rot-text" : "muted"}">${noetig ? esc(STUFEN_NAME[x.st]) + ": " : ""}${esc(x.kriterien[i].info)}</div>` : "").join("")}</td>
          ${P.map(x => `<td class="mitte" title="${esc(x.kriterien[i].info || "")}">${lampe(x.kriterien[i].ok)}</td>`).join("")}</tr>`).join("")}
        </tbody></table></div>
        ${P.some(x => !x.tage) ? `<p class="muted klein">${P.filter(x => !x.tage).map(x => noetig ? STUFEN_NAME[x.st] : "Auditplan").join(", ")}: noch keine Audittage geplant.</p>` : ""}</div>`; })()}
    <div class="kacheln">
      ${kachel("Auditzeit (geplant / beauftragt)", `${hDe(g.summe)} h <span class="muted">/ ${s.audit != null ? hDe(s.audit * 60) + " h" : "–"}</span>`,
        noetig ? `Stufe 1: ${hDe(A.stufe1.summe)} h · Stufe 2: ${hDe(A.audit.summe)} h` : `${(g.summe / 480).toLocaleString("de-DE", { maximumFractionDigits: 2 })} Tage à 8 h`, diffBadge(g.summe, s.audit))}
      ${kachel("Vor- und Nachbereitung (verteilt / beauftragt)", `${hDe(vnSumme)} h <span class="muted">/ ${s.vn != null ? hDe(s.vn * 60) + " h" : "–"}</span>`,
        s.vn != null ? (Math.abs(vnSumme - s.vn * 60) < 1 ? "vollständig verteilt" : `noch ${hDe(Math.max(0, s.vn * 60 - vnSumme))} h zu verteilen`) : "", diffBadge(vnSumme, s.vn, "Verteilt – Soll"))}
      ${kachel("Gesamtzeit (Audit + V/N)", `${hDe(g.summe + vnSumme)} h <span class="muted">/ ${s.audit != null || s.vn != null ? hDe(((s.audit || 0) + (s.vn || 0)) * 60) + " h" : "–"}</span>`,
        "", s.audit != null || s.vn != null ? diffBadge(g.summe + vnSumme, (s.audit || 0) + (s.vn || 0)) : "")}
      ${kachel("Remote-Anteil", `${hDe(g.remoteSumme)} h <span class="muted">= ${proz(g.remoteSumme, g.summe)}</span>`,
        remoteMaxMin != null ? `max. ${s.remoteMax} % der beauftragten Auditzeit = ${hDe(remoteMaxMin)} h` : `max. ${s.remoteMax} %`,
        remoteMaxMin != null && g.remoteSumme > remoteMaxMin ? `<span class="badge err">überschritten um ${hDe(g.remoteSumme - remoteMaxMin)} h</span>` : g.remoteSumme ? `<span class="badge ok">im Rahmen</span>` : "")}
      ${kachel("Audittage", stufen.map(st => tageVon(st).length).reduce((x, y) => x + y, 0),
        stufen.map(st => `${noetig ? STUFEN_NAME[st] + " " : ""}(${esc(info.zeitraum[st][0] ? deDatum(info.zeitraum[st][0]) + " – " + deDatum(info.zeitraum[st][1]) : "Zeitraum fehlt")}): ${tageInfo(st)}`).join("<br>"),
        probleme.length ? `<span class="badge err">⚠ ${probleme.length} Hinweis(e)</span>` : `<span class="badge ok">passt zum Stammdatenblatt</span>`)}
    </div>
    ${dqsS ? `<div class="card"><div class="row"><b>Zeiten lt. DQS-Bestellung</b><span class="muted klein">Personentage × 8 h, Stufe 1 = Systemanalyse</span></div>
      ${dqsS.bestellung ? `<table class="zeiten"><thead><tr><th>Bestellung</th>${noetig ? "<th>Stufe 1</th>" : ""}<th>Audit</th><th>Summe</th><th>Remote max. (${esc(String(s.remoteMax).replace(".", ","))} %)</th></tr></thead><tbody>
        <tr><td>${esc(dqsS.nr)}</td>${noetig ? `<td>${esc(String(dqsS.s1_pt).replace(".", ","))} PT = ${hDe(dqsS.s1 * 60)} h</td>` : ""}<td>${esc(String(dqsS.audit_pt).replace(".", ","))} PT = ${hDe((dqsS.audit - dqsS.s1) * 60)} h</td>
        <td>${hDe(dqsS.audit * 60)} h</td><td>${rm(dqsS.audit)}</td></tr></tbody></table>
        ${(dqsS.je_auditor || []).length ? `<table class="zeiten" style="margin-top:8px"><thead><tr><th>Auditor lt. Bestellung</th><th>Rolle</th>${noetig ? "<th>Stufe 1</th>" : ""}<th>Audit</th><th>Beauftragt</th><th>Geplant</th><th></th></tr></thead><tbody>
          ${dqsS.je_auditor.map(x => { const k = team.find(p => p.kuerzel === x.kuerzel || p.name === x.name), ist = k ? (g.ist[k.kuerzel] || 0) : null;
            return `<tr><td>${esc(x.name)}${k ? ` <span class="muted klein">(${esc(k.kuerzel)})</span>` : ` <span class="muted klein" title="Nicht im Auditteam des Stammdatenblatts">nicht im Auditteam</span>`}</td><td>${esc(DQS_ROLLE[x.rolle] || "")}</td>
              ${noetig ? `<td>${esc(String(x.s1_pt).replace(".", ","))} PT</td>` : ""}<td>${esc(String(x.audit_pt).replace(".", ","))} PT</td><td>${hDe(x.h * 60)} h</td>
              <td>${ist == null ? "–" : hDe(ist) + " h"}</td><td>${ist == null ? "" : diffBadge(ist, x.h)}</td></tr>`; }).join("")}</tbody></table>` : ""}`
        : `<p class="hinweis warn klein">Noch keine DQS-Bestellung eingelesen. Lege sie im Stammdatenblatt ab – dann steht hier die beauftragte Auditzeit.</p>`}
      <div class="soll-felder" style="max-width:420px">${sollFeld("RemoteAnteilMax", "Max. Remote-Anteil (%)", "30")}</div></div>` : `<div class="card"><div class="row"><b>Zeiten lt. Beauftragung</b><span class="muted klein">je Standard aus den Positionen der Beauftragung (beim Einlesen übernommen, hier oder im Stammdatenblatt änderbar)</span>
        <span class="spacer"></span><label class="sekundaer klein knopf">Beauftragung einlesen …<input type="file" id="bf-datei" accept=".pdf,.docx" multiple hidden></label></div>
      <div class="tabelle-scroll"><table class="zeiten"><thead><tr><th>Standard</th><th>Auditzeit (h)</th>${noetig ? "<th>davon Stufe 1 (h)</th>" : ""}<th>V/N (h)</th>
        <th>Remote max. (${esc(String(s.remoteMax).replace(".", ","))} % der Auditzeit)</th><th></th></tr></thead><tbody>
        ${stdl.map(x => { const e = enthalten(x); return `<tr><td>${esc(x.name)}</td>
          ${e ? `<td colspan="${noetig ? 3 : 2}" class="muted klein">in der Position „${esc(x.gruppe)}“ enthalten (Stunden bei ${esc(e.name)})</td><td></td>`
            : `${zelle("Beauftragt_Audit" + x.i)}${noetig ? zelle("Beauftragt_S1" + x.i) : ""}${zelle("Beauftragt_VN" + x.i)}<td>${rm(x.audit)}</td>`}
          <td class="muted klein">${x.gruppe && !e ? "gemeinsam: " + esc(x.gruppe) : ""}</td></tr>`; }).join("")}
        ${(() => { const ra = (s.audit || 0) - (summeVon(stdl, "audit") || 0), rv = (s.vn || 0) - (summeVon(stdl, "vn") || 0);
          return summeVon(stdl, "audit") != null && (ra > 0.01 || rv > 0.01) ? `<tr><td>Positionen ohne Standard <span class="muted klein">(z. B. BSI-KritisV / SzA)</span></td>
            <td>${hDe(Math.max(ra, 0) * 60)} h</td>${noetig ? "<td></td>" : ""}<td>${hDe(Math.max(rv, 0) * 60)} h</td><td>${rm(Math.max(ra, 0))}</td><td class="muted klein">nur in der Gesamtsumme der Beauftragung</td></tr>` : ""; })()}
        <tr class="summe"><td>Summe</td><td>${s.audit != null ? hDe(s.audit * 60) + " h" : "–"}</td>${noetig ? `<td>${s.s1 != null ? hDe(s.s1 * 60) + " h" : "–"}</td>` : ""}
          <td>${s.vn != null ? hDe(s.vn * 60) + " h" : "–"}</td><td>${rm(s.audit)}</td><td></td></tr></tbody></table></div>
      <div class="soll-felder" style="max-width:420px">${sollFeld("RemoteAnteilMax", "Max. Remote-Anteil (%)", "30")}</div>
      ${s.audit == null && s.vn == null ? `<p class="hinweis warn klein">Noch keine Zeiten aus der Beauftragung. Lege die Beauftragung (PDF) über „Beauftragung einlesen …“ oder im Stammdatenblatt ein – die Stunden je Position werden dann übernommen.</p>` : ""}
    </div>`}
    <div class="card"><b>Zeiten je Auditor</b> <span class="muted klein">(Stufe 1 und Stufe 2 gemeinsam; V/N-Stunden hier eintragen)</span>
      ${team.length ? `<div class="tabelle-scroll"><table class="zeiten"><thead><tr><th>Auditor</th><th>Kürzel</th>${noetig ? "<th>Stufe 1</th><th>Stufe 2</th>" : ""}
        <th>Auditzeit</th><th>Anteil</th><th>davon remote</th><th>V/N (h)</th><th title="Auditzeit laut Plan + V/N">Stundenaufteilung (gesamt)</th></tr></thead><tbody>
        ${team.map(p => { const k = p.kuerzel, ges = g.ist[k] + vnMin(k); return `<tr><td>${esc(p.name)}</td><td>${esc(k)}</td>
          ${noetig ? `<td>${hDe(A.stufe1.ist[k])} h</td><td>${hDe(A.audit.ist[k])} h</td>` : ""}
          <td>${hDe(g.ist[k])} h</td><td>${proz(g.ist[k], g.summe)}</td><td>${hDe(g.remote[k])} h${g.remote[k] ? ` <span class="muted">(${proz(g.remote[k], g.ist[k])})</span>` : ""}</td>
          <td><input data-vn="${esc(k)}" inputmode="decimal" value="${esc(vn[k] ?? "")}" style="width:70px"></td><td>${hDe(ges)} h</td>
</tr>`; }).join("")}
        <tr class="summe"><td colspan="2">Summe</td>${noetig ? `<td>${hDe(A.stufe1.summe)} h</td><td>${hDe(A.audit.summe)} h</td>` : ""}<td>${hDe(g.summe)} h</td><td></td>
          <td>${hDe(g.remoteSumme)} h${g.remoteSumme ? ` <span class="muted">(${proz(g.remoteSumme, g.summe)})</span>` : ""}</td><td>${hDe(vnSumme)} h</td><td>${hDe(g.summe + vnSumme)} h</td></tr>
        </tbody></table></div>
        <div class="row klein" style="margin-top:6px">V/N verteilen:
          <button type="button" class="klein sekundaer" data-verteilen="anteil" ${s.vn == null ? "disabled" : ""}>nach Anteil an der Auditzeit</button>
          <button type="button" class="klein sekundaer" data-verteilen="gleich" ${s.vn == null ? "disabled" : ""}>gleichmäßig</button>
          ${s.vn == null ? `<span class="muted">(erst die V/N-Zeit aus der Beauftragung übernehmen)</span>` : ""}</div>
        ${g.unbekannt.length ? `<p class="klein" style="color:var(--rot)">Unbekannte Kürzel in der Spalte Auditor: ${esc(g.unbekannt.join(", "))} – sie zählen nicht mit.</p>` : ""}`
        : `<p class="muted klein">Im Stammdatenblatt ist noch kein Auditteam eingetragen.</p>`}
    </div>
    ${team.length > 1 ? `<div class="card"><div class="row"><b>Getrennt auditiert</b>
        ${noetig ? `<span class="spacer"></span>${["gesamt", "stufe1", "audit"].map(k => `<button type="button" class="klein ${k === ansicht ? "" : "ghost"}" data-matrix="${k}">${k === "gesamt" ? "Gesamt" : STUFEN_NAME[k]}</button>`).join("")}` : ""}</div>
      <p class="muted klein">Anteil der Auditzeit des Auditors in der Zeile, in der der Auditor in der Spalte nicht dabei ist. „Allein“ = ohne jeden anderen Auditor.</p>
      <div class="tabelle-scroll"><table class="zeiten matrix"><thead><tr><th></th><th>Auditzeit</th>${team.map(p => `<th>ohne ${esc(p.kuerzel)}</th>`).join("")}<th>allein</th></tr></thead><tbody>
      ${team.map(p => `<tr><td><b>${esc(p.kuerzel)}</b> <span class="muted klein">${esc(p.name)}</span></td><td>${hDe(M.ist[p.kuerzel])} h</td>
        ${team.map(q => q.kuerzel === p.kuerzel ? `<td class="muted">–</td>` : `<td title="${hDe(M.getrennt[p.kuerzel][q.kuerzel])} h">${proz(M.getrennt[p.kuerzel][q.kuerzel], M.ist[p.kuerzel])}</td>`).join("")}
        <td title="${hDe(M.allein[p.kuerzel])} h">${proz(M.allein[p.kuerzel], M.ist[p.kuerzel])}</td></tr>`).join("")}
      </tbody></table></div></div>` : ""}`;
    $$("[data-stufe]", t).forEach(el => el.onclick = e => { e.preventDefault(); S.planStufe = el.dataset.stufe; render(); });
    planKnoepfe();
    vorschlagBinden(stufen);
    $$("[data-matrix]", t).forEach(el => el.onclick = () => { S.planMatrix = el.dataset.matrix; render(); });
    $$("[data-soll]", t).forEach(inp => inp.onchange = async () => {
      try {
        const neu = await api("PUT", `/api/audits/${a.id}/stammdaten`, { werte: { [inp.dataset.soll]: inp.value.trim() } });
        S.audit = neu; Object.assign(sd, neu.stammdaten); zeigeGespeichert(); render();
      } catch (e) { toast(e.message, true); }
    });
    if ($("#bf-datei", t)) $("#bf-datei", t).onchange = async e => {
      const files = [...e.target.files]; if (!files.length) return;
      try { await quellenEinlesen(files); } catch (err) { toast(err.message, true); }
    };
    $$("[data-vn]", t).forEach(inp => inp.onchange = async () => {
      if (inp.value.trim() && zahlDe(inp.value) == null) { toast("Bitte Stunden als Zahl eingeben, z. B. 2,5.", true); return; }
      await piSpeichern({ vn: { ...vn, [inp.dataset.vn]: inp.value.trim() } }); render();
    });
    $$("[data-verteilen]", t).forEach(b => b.onclick = async () => {
      const art = b.dataset.verteilen, neu = {}, ziel = (s.vn || 0) * 60;
      const min = {}, q = m => Math.round(m / 15) * 15; // auf Viertelstunden
      if (art === "anteil" && g.summe) team.forEach(p => min[p.kuerzel] = q(ziel * g.ist[p.kuerzel] / g.summe));
      else team.forEach(p => min[p.kuerzel] = q(ziel / team.length));
      // Rundungsrest beim Auditteamleiter (erster im Team), damit die Summe der Beauftragung entspricht
      if (team.length) min[team[0].kuerzel] = Math.max(0, min[team[0].kuerzel] + ziel - Object.values(min).reduce((x, y) => x + y, 0));
      Object.entries(min).forEach(([k, m]) => neu[k] = (Math.round(m) / 60).toLocaleString("de-DE", { maximumFractionDigits: 2 }));
      if (Object.values(vn).some(v => String(v).trim()) && !confirm("Die bisher eingetragenen V/N-Stunden werden ersetzt. Fortfahren?")) return;
      await piSpeichern({ vn: neu }); render();
    });
  }

  function render() {
    const stufe = S.planStufe, s1 = stufe === "stufe1";
    const tage = sortiert(alleTage.filter(x => tagStufe(x) === stufe && !(x.stufe1 && !noetig)));
    // Ben (17.12.2026): je Audittag ein Reiter; gezeigt wird der zuletzt bearbeitete, sonst der Tag, der heute dran ist
    if (!tage.some(x => String(x._id) === String(aktiverTag))) aktiverTag = tage.length ? stufeFuerHeute(tage.map(x => [x._id, x.datum]), tage[0]._id) : null;
    const zeigeTag = aktiverTag;
    const fremd = alleTage.filter(x => x.stufe1 && !noetig);
    const [von, bis] = info.zeitraum[stufe] || ["", ""];
    const probleme = sortiert([...alleTage]).flatMap(tag => tagHinweise(tag).map(h => `${noetig ? STUFEN_NAME[tagStufe(tag)] + ", " : ""}${tag.datum ? deDatum(tag.datum) : "Tag ohne Datum"}: ${h}`));
    const nProb = st => alleTage.filter(x => tagStufe(x) === st && tagHinweise(x).length).length;
    const zr = st => { const [v, b] = info.zeitraum[st]; return v ? (v === b ? deDatum(v) : `${deDatum(v)} – ${deDatum(b)}`) : "Zeitraum fehlt"; };
    const genutzt = {};
    tage.forEach(tag => (tag.zeilen || []).forEach(z => { if (z.prozess) genutzt[z.prozess] = (genutzt[z.prozess] || 0) + 1; }));
    // Ben (17.12.2026): Gesamtübersicht zuerst, alle Reiter direkt nebeneinander
    const navHtml = `<nav class="tabs unterreiter stufenreiter">
      <a href="#" data-stufe="uebersicht" class="gesamt ${stufe === "uebersicht" ? "aktiv" : ""}">${(() => { const P = (noetig ? ["stufe1", "audit"] : ["audit"]).map(planPruefung);
        return lampe(P.some(x => x.ok === false) ? false : P.every(x => x.ok === true) ? true : null); })()} Gesamtübersicht${noetig ? " (Stufe 1 + 2)" : ""}</a>
      ${(noetig ? ["stufe1", "audit"] : ["audit"]).map(k => `<a href="#" data-stufe="${k}" class="${k === stufe ? "aktiv" : ""}">${noetig ? STUFEN_NAME[k] : "Auditplan"}
      <span class="muted klein">${esc(zr(k))}</span>${nProb(k) ? ` <span class="badge err">⚠ ${nProb(k)}</span>` : ""}</a>`).join("")}</nav>`;
    if (stufe === "uebersicht") return renderUebersicht(navHtml, probleme);
    const { ist, unbekannt, summe: istSumme, remoteSumme } = auswertung(tage);
    const sollH = sollStufe(stufe);
    const spAlle = info.spalten_alle, spAus = Array.isArray(pi && pi.spalten) ? spAlle.map(x => x.key).filter(k => pi.spalten.includes(k)) : info.spalten_standard;
    const spName = k => (spAlle.find(x => x.key === k) || {}).name || k;
    const autoNorm = (z, sp) => ((kat[z.prozess] || {}).norm || {})[sp] ? kat[z.prozess].norm[sp].join(", ") : "";
    const auditorWahl = (z, belegt = {}) => { const toks = String(z.auditor || "").split(/[,;/+&]/).map(x => x.trim()).filter(Boolean);
      const alle = toks.some(istTeam), sel = new Set(toks.map(kuerzelVon).filter(Boolean));
      return `<div class="aud-wahl">${team.map(p => { const b = belegt[p.kuerzel] && !(alle || sel.has(p.kuerzel));
        return `<button type="button" class="aud ${alle || sel.has(p.kuerzel) ? "an" : ""} ${b ? "belegt" : ""}" data-aud="${esc(p.kuerzel)}" ${b ? "disabled" : ""}
          title="${esc(p.name)}${b ? ` – auditiert parallel in Session ${belegt[p.kuerzel]}` : ""}">${esc(p.kuerzel)}</button>`; }).join("")}
        ${toks.filter(x => !istTeam(x) && !kuerzelVon(x)).map(x => `<span class="badge err" title="unbekanntes Kürzel">${esc(x)}</span>`).join("")}</div>`; };
    // Ben (20.12.2026): In der Spalte „Standort“ steht die Anschrift, umbrochen auf 20 Zeichen (Liste der Standorte zum Einsetzen)
    const ortFeld = (k, v, titel) => `<textarea data-k="${k}" rows="1" class="auto-hoch standort-adr" aria-label="Standort" title="${esc(titel)}">${esc(v || "")}</textarea>${adrs.length
      ? `<select class="adr-wahl" data-adr="${k}" title="Anschrift eines Standorts einsetzen" aria-label="Standort wählen"><option value="">▾ Standort einsetzen</option>${adrs.map((a, j) =>
        `<option value="${j}">${esc((a.zentrale ? "★ " : "") + (a.name || a.adresse.split("\n")[0]))}</option>`).join("")}</select>` : ""}`;
    const zeileDqs = (tag, z, i, [b, e]) => {
      const auto = dqsRegelwerke({ ...z, norm_dqs: "" }), eigen = !!String(z.norm_dqs || "").trim();
      const par = !!(z.parallel && i > 0), nein = z.anrechenbar === false;
      return `<tr data-tag="${tag._id}" data-i="${i}" class="${par ? "parallel" : ""} ${nein ? "nicht-anrechenbar" : ""}">
      <td class="griff" draggable="true" title="Ziehen zum Verschieben">⠿</td>
      <td class="loeschen"><button type="button" class="klein ghost" data-zweg title="Zeile löschen">✕</button></td>
      <td class="mitte"><input type="checkbox" data-parallel ${par ? "checked" : ""} ${i === 0 ? "disabled" : ""} aria-label="Parallelsession"
        title="${i === 0 ? "Die erste Zeile kann nicht parallel laufen" : "Parallel: läuft zur selben Zeit wie die Zeile davor"}"></td>
      <td class="muted" style="white-space:nowrap">${par ? "∥ " : ""}${i + 1}.</td>
      <td class="zeit">${esc(b)}</td><td class="zeit">${esc(e)}</td>
      <td><input data-k="dauer" class="dauer" value="${esc(dauerText(zeilenDauer(z)))}" placeholder="h:mm" aria-label="Dauer" ${par ? "disabled" : ""}
        title="${par ? "Parallel: Dauer wie die Zeile davor" : "Dauer, z. B. 1:30 oder 90"}"></td>
      <td>${ortFeld("standort", z.standort, "Standort (Anschrift) – beim Excel-Export wird daraus „AZ-Ort“ des DQS Audit-Managers")}</td>
      <td>${(() => {   // Ben (20.12.2026): Zusammenfassung vorn, darunter Prozesse – mit ＋ weitere hinzufügen
        const zus = z.oberthema || (z.zusammenfassen && !istAblaufZeile(z.prozess));
        if (!zus) return `<textarea data-k="prozess" rows="1" class="auto-hoch" aria-label="Thema/Prozess" title="${esc((kat[z.prozess]?.inhalt || []).join("\n"))}">${esc(z.prozess || "")}</textarea>
          ${istAblaufZeile(z.prozess) ? "" : `<button type="button" class="mini ghost" data-zusammen title="Themen zusammenfassen: Zusammenfassung vorn (z. B. „Begehung Standort …“), darunter mehrere Prozesse">＋ Zusammenfassung</button>`}`;
        const linien = String(z.prozess || "").split("\n");
        return `<textarea data-k="oberthema" rows="1" class="auto-hoch oberthema" aria-label="Zusammenfassung"
          placeholder="Zusammenfassung, z. B. Begehung Standort …" title="Zusammenfassung: steht im Auditplan vorn, die Prozesse darunter">${esc(z.oberthema || "")}</textarea>
          ${linien.map((x, li) => `<div class="pz-linie"><input data-pline="${li}" list="dl-prozess" value="${esc(x)}" placeholder="Prozess" aria-label="Prozess ${li + 1}">
            <button type="button" class="mini ghost" data-plweg="${li}" title="Prozess entfernen">✕</button></div>`).join("")}
          <button type="button" class="mini ghost" data-plneu title="Weiteren Prozess zur Zusammenfassung hinzufügen">＋ Prozess</button>`; })()}</td>
      <td><textarea data-k="norm_dqs" rows="1" class="auto-hoch norm ${eigen ? "" : "auto"}" aria-label="Regelwerke und Referenzen"
        title="${eigen ? "Eigene Fassung – leeren, um wieder die gewählten Standards zu übernehmen" : "Aus den gewählten Standards (je Regelwerk ein Absatz); überschreibbar"}">${esc(eigen ? z.norm_dqs : auto)}</textarea></td>
      <td><input data-k="ort" value="${esc(z.ort || "")}" aria-label="Bereich/Abteilung"></td>
      <td><input data-k="partner" value="${esc(z.partner || "")}" list="dl-partner" aria-label="Teilnehmer"></td>
      <td>${auditorWahl(z, belegtIn(tag, i))}</td>
      <td class="mitte"><input type="checkbox" data-anrechenbar ${nein ? "" : "checked"} aria-label="anrechenbar" title="Anrechenbar (zählt zur Auditzeit); Pausen, Ankunft u. Ä. nicht"></td>
      <td class="mitte"><input type="checkbox" data-remote ${z.remote ? "checked" : ""} aria-label="remote" title="remote auditiert"></td>
</tr>`;
    };
    const zeile = (tag, z, i, zt) => istDqs ? zeileDqs(tag, z, i, zt) : zeileTnc(tag, z, i, zt);
    // wie planung.dqs_regelwerke: je gewähltem Standard eine Zeile „<Regelwerk> <Controls>“
    const ABGEL = { "ITSiKat 1a": ["ISO 27001", "ISO 27019"], "ITSiKat 1b": ["ISO 27001", "ISO 27019"] };
    const ctrlKey = c => { const an = /^A\./i.test(c), t = (an ? c.slice(2) : c).match(/\d+|[A-Za-z]+/g) || [];
      return [an ? 1 : 0, ...t.map(x => /^\d+$/.test(x) ? Number(x) : 1e6)]; };
    const ctrlSort = (a, b) => { const x = ctrlKey(a), y = ctrlKey(b); for (let i = 0; i < Math.max(x.length, y.length); i++) { const d = (x[i] ?? -1) - (y[i] ?? -1); if (d) return d; } return 0; };
    const normLesen = text => { const out = {}; let akt = null;
      String(text || "").split(/[;\n]/).map(x => x.trim()).filter(Boolean).forEach(teil => {
        const m = teil.match(/^(ISO(?:\/IEC)?\s*(\d{4,5})(?:-\d+)?)(?::\d{4})?\s*(.*)$/i);
        if (m) { akt = "ISO " + m[2]; out[akt] = out[akt] || []; teil = m[3].trim(); }
        if (akt && teil) teil.split(/\s*,\s*/).forEach(c => { c = c.trim().replace(/\b0+(\d)/g, "$1"); if (c && !out[akt].includes(c)) out[akt].push(c); });
      }); return out; };
    const dqsRegelwerke = z => {
      if (String(z.norm_dqs || "").trim()) return String(z.norm_dqs).trim();
      let th = kat[z.prozess] || {};
      const linien = String(z.prozess || "").split("\n").map(x => x.trim()).filter(Boolean);
      if (!kat[z.prozess] && linien.length > 1) {   // mehrere Prozesse (Zusammenfassung): Normbezüge vereinigen
        const norm = {};
        linien.forEach(x => Object.entries((kat[x] || {}).norm || {}).forEach(([k, v]) => { norm[k] = norm[k] || []; (v || []).forEach(c => { if (!norm[k].includes(c)) norm[k].push(c); }); }));
        th = Object.keys(norm).length ? { norm } : {};
      }
      let basis = th.norm && Object.keys(th.norm).length ? Object.fromEntries(Object.entries(th.norm).filter(([, v]) => v && v.length)) : normLesen(z.norm);
      const genannt = new Set(Object.keys(basis));
      Object.entries(ABGEL).forEach(([sp, q]) => {
        if (q.some(x => genannt.has(x))) genannt.add(sp);
        if (!(basis[sp] || []).length) { const w = []; q.forEach(x => (basis[x] || []).forEach(c => { if (!w.includes(c)) w.push(c); })); if (w.length) basis = { ...basis, [sp]: w.sort(ctrlSort) }; }
      });
      const zeilen = String(th.norm_allgemein || "").trim() ? [String(th.norm_allgemein).trim()] : [];
      spAus.forEach(sp => { const n = (spAlle.find(x => x.key === sp) || {}).dqs_name || spName(sp);
        if ((basis[sp] || []).length) zeilen.push(`${n} ${basis[sp].join(", ")}`); else if (genannt.has(sp)) zeilen.push(n); });
      return zeilen.join("\n");
    };
    const zeileTnc = (tag, z, i, [b, e]) => {
      if (z.norm && !z.norm_sp && spAus.length) z.norm_sp = { [spAus[0]]: z.norm }; // frühere Einzelspalte
      const auto = kat[z.prozess] ? kat[z.prozess].norm_text : "";
      const par = !!(z.parallel && i > 0);
      return `<tr data-tag="${tag._id}" data-i="${i}" class="${par ? "parallel" : ""} ${z.block ? "block" : ""}">
      <td class="griff" draggable="true" title="Ziehen zum Verschieben">⠿</td>
      <td class="loeschen"><button type="button" class="klein ghost" data-zweg title="Session löschen">✕</button></td>
      <td class="mitte"><input type="checkbox" data-parallel ${par ? "checked" : ""} ${i === 0 ? "disabled" : ""} aria-label="Parallelsession"
        title="${i === 0 ? "Die erste Session kann nicht parallel laufen" : "Parallelsession: läuft zur selben Zeit wie die Session davor"}"></td>
      <td class="muted" style="white-space:nowrap">${par ? "∥ " : ""}${i + 1}.</td>
      <td class="zeit">${esc(b)}</td><td class="zeit">${esc(e)}</td>
      <td><input data-k="dauer" class="dauer" value="${esc(dauerText(zeilenDauer(z)))}" placeholder="h:mm" aria-label="Dauer" ${par ? "disabled" : ""}
        title="${par ? "Parallelsession: Dauer wie die Session davor" : "Dauer, z. B. 1:30 oder 90"}"></td>
      <td><textarea data-k="oberthema" rows="1" class="auto-hoch" aria-label="Übergeordnetes Thema" placeholder="${z.block ? "Thema des Auditblocks" : ""}"
        title="Übergeordnetes Thema; bei angehakten Zeilen gilt es für den ganzen Auditblock">${esc(z.oberthema || "")}</textarea></td>
      <td class="mitte"><input type="checkbox" data-block ${z.block ? "checked" : ""} aria-label="zum Auditblock"
        title="Zum Auditblock: übernimmt das übergeordnete Thema der angehakten Nachbarzeilen; das Thema dieser Zeile wird Unterthema"></td>
      <td class="${z.block ? "unterthema" : ""}"><textarea data-k="prozess" rows="1" class="auto-hoch" aria-label="Prozess / Thema" title="${esc(z.inhalt || (kat[z.prozess]?.inhalt || []).join("\n"))}">${esc(z.prozess || "")}</textarea>
        ${z.inhalt ? `<details class="klein muted"><summary>Inhalt lt. Excel</summary><div style="white-space:pre-wrap">${esc(z.inhalt)}</div></details>` : ""}
        ${z.bemerkung ? `<div class="klein muted" title="Bemerkung aus dem Excel-Auditplan">📝 ${esc(z.bemerkung)}</div>` : ""}</td>
      <td>${ortFeld("ort", z.ort, "Standort (Anschrift) / Schicht / Org.-Einheit")}</td>
      <td class="mitte"><input type="checkbox" data-remote ${z.remote ? "checked" : ""} aria-label="remote" title="remote auditiert"></td>
      <td>${auditorWahl(z, belegtIn(tag, i))}</td>
      <td><input data-k="partner" value="${esc(z.partner || "")}" list="dl-partner" aria-label="Gesprächspartner"></td>
      ${spAus.map(sp => { const eig = z.norm_sp && sp in z.norm_sp, v = eig ? z.norm_sp[sp] : "", a2 = autoNorm(z, sp);
        return `<td><input data-sp="${esc(sp)}" value="${esc(v)}" placeholder="${esc(a2)}" title="${esc(eig ? v : a2)}" aria-label="${esc(spName(sp))}" class="norm ${eig ? "" : "auto"}"></td>`; }).join("")}
</tr>`;
    };
    const chip = (x, pflicht) => `<div class="thema-chip ${x.art === "ablauf" ? "ablauf" : ""} ${pflicht ? "pflicht" : ""}" draggable="true" data-thema="${esc(x.thema)}"
        title="${esc([...(x.inhalt || []), x.norm_text ? "Normbezug: " + x.norm_text : ""].filter(Boolean).join("\n"))}">
        <span class="th-griff" title="Ziehen: in einen Audittag einplanen">⠿</span><span class="th-name">${esc(x.thema)}</span>
<span class="muted klein">${esc(dauerText(x.dauer))}</span>${genutzt[x.thema] ? `<span class="badge ok">${genutzt[x.thema]}×</span>` : ""}</div>`;
    const fe = document.activeElement, ftr = fe && t.contains(fe) ? fe.closest("tr[data-i]") : null;
    const fokus = ftr && fe.dataset.k ? `tr[data-tag="${ftr.dataset.tag}"][data-i="${ftr.dataset.i}"] [data-k="${fe.dataset.k}"]` : null;
    t.innerHTML = `
    <div class="row"><h2 style="margin:0">Auditplanung</h2><span class="muted klein" id="gespeichert"></span>
      <span class="spacer"></span>
      <button type="button" class="klein" id="plan-creator" title="Audittage und Tageszeiten wählen, Auditzeit je Standort und Standard (halbe Stunden), Restsumme per Drag &amp; Drop verteilen – der Plan beginnt am Hauptstandort">🧭 Auditplan Creator</button>
      ${true ? `<button type="button" class="klein sekundaer" id="themen-umschalten">${S.planThemenAus ? "Themenleiste einblenden" : "Themenleiste ausblenden"}</button>` : ""}
      <button type="button" class="klein sekundaer" id="vollbild">${document.body.classList.contains("planvoll") ? "Vollbild beenden" : "⛶ Vollbild"}</button></div>
    ${navHtml}
    ${ueZone()}
    <details class="muted klein planinfo"><summary>${esc(info.stufe1.grund)} – Hinweise zur Planung</summary>${noetig ? " Deshalb gibt es je einen Plan für Stufe 1 und Stufe 2." : ""}
      Themen aus der rechten Leiste in die Audittage ziehen. Beginn und Ende rechnen sich wie in deiner Excel aus der Dauer; die Normforderungen
      kommen aus der Themenliste (nur für die auditierten Standards: ${esc(info.standards.join(", ") || "–")}) und lassen sich überschreiben.
      Alles wird sofort in die Auditpläne übertragen.</details>
    ${!von ? `<div class="hinweis warn">Im Stammdatenblatt ist für ${noetig ? STUFEN_NAME[stufe] : "das Audit"} noch kein Zeitraum eingetragen
      (${s1 ? "„Termin Stufe 1 von/bis“" : "„Audit von/bis“"}). Ohne Zeitraum kann nicht geprüft werden, ob die Audittage passen.</div>` : ""}
    ${probleme.length ? `<div class="hinweis err"><b>⚠ Auditplan passt nicht zum Stammdatenblatt</b><ul>${probleme.map(p => `<li>${esc(p)}</li>`).join("")}</ul></div>` : ""}
    ${fremd.length ? `<div class="hinweis warn">Laut Stammdatenblatt ist kein Stufe-1-Audit vorgesehen, es sind aber ${fremd.length} Tag(e) als Stufe 1 geplant
      (${fremd.map(x => esc(deDatum(x.datum) || "ohne Datum")).join(", ")}). <button type="button" class="klein sekundaer" id="fremd-ueber">Als normale Audittage übernehmen</button></div>` : ""}
    <datalist id="dl-auditor">${team.map(p => `<option value="${esc(p.kuerzel)}">${esc(p.name)}</option>`).join("")}${team.length > 1 ? `<option value="${esc(team.map(p => p.kuerzel).join(", "))}">alle</option>` : ""}</datalist>
    <datalist id="dl-partner">${tn.filter(x => x.name).map(x => `<option value="${esc(x.name)}">${esc(x.funktion || "")}</option>`).join("")}</datalist>
    <datalist id="dl-standort">${dqsOrte.map(x => `<option value="${esc(x)}">`).join("")}</datalist>
    <datalist id="dl-ort">${orte.map(x => `<option value="${esc(x)}">`).join("")}</datalist>
    <datalist id="dl-thema">${info.themen.map(x => `<option value="${esc(x.thema)}">`).join("")}</datalist>
    <datalist id="dl-prozess">${[...new Set([...(info.dqs_prozesse || []), ...info.themen.map(x => x.thema)])].map(x => `<option value="${esc(x)}">`).join("")}</datalist>
    ${istDqs ? `<div class="card row klein"><b>DQS-Auditzeitplan (Excel)</b>
      <span class="muted">${info.dqs_zeitplan ? `Vorlage: ${esc(info.dqs_zeitplan)} · ` : "Tipp: den Excel-Export aus dem DQS Audit-Manager oben ablegen, dann kommen Standorte und Auditorenliste genau von dort. "}${dqsOrte.length ? `Standorte: ${esc(dqsOrte.join(", "))}` : ""}</span>
      <span class="spacer"></span><button type="button" class="klein" id="dqs-export" title="Excel im Format des DQS Audit-Managers (Stufe 1 und Stufe 2) in den Auditordner legen">⬇ Excel für den DQS Audit-Manager</button></div>` : ""}
    <div class="spaltenwahl card"><b class="klein">${istDqs ? "Standards (Regelwerke und Referenzen):" : "Normspalten:"}</b>
      ${spAlle.map(x => `<label class="klein" title="${esc(x.titel || x.name)}"><input type="checkbox" data-spalte="${esc(x.key)}" ${spAus.includes(x.key) ? "checked" : ""}> ${esc(x.name)}</label>`).join("")}
      <span class="muted klein">(vorausgewählt nach den auditierten Standards; ${istDqs ? "daraus entsteht je Zeile „Regelwerke und Referenzen“, IT-SiKat 1a/1b = Controls der ISO 27001:2022 und ISO 27019:2024" : "im Auditplan werden die gewählten Spalten je Zeile zusammengefasst"})</span></div>
    <div class="plan-layout ${S.planThemenAus ? "ohne-themen" : ""}">
      <div class="plan-tage">
      ${tage.length ? (() => {   // Ben (20.12.2026): Reiter nach Kalenderwoche – „KW 9“ und dahinter die Tage dieser Woche
        const reiter = (tag, n) => `<a href="#" data-tagwahl="${tag._id}" class="${String(tag._id) === String(zeigeTag) ? "aktiv" : ""} ${tagHinweise(tag).length ? "fehler" : ""}"
        title="Zum Verschieben eine Zeile oder ein Thema auf diesen Reiter ziehen">${n + 1}. Audittag <span class="muted klein">${esc(tag.datum ? `${wochentag(tag.datum).slice(0, 2)} ${deDatum(tag.datum)}` : "ohne Datum")}</span>${tagHinweise(tag).length ? " ⚠" : ""}</a>`;
        const gruppen = [];
        tage.forEach((tag, n) => { const kw = tag.datum ? kalenderwoche(tag.datum) : "ohne Datum";
          const g = gruppen.find(x => x.kw === kw); if (g) g.html.push(reiter(tag, n)); else gruppen.push({ kw, html: [reiter(tag, n)] }); });
        return `<nav class="tagreiter-kw">${gruppen.map((g, i) => `<div class="tabs tagreiter"><span class="kw-label">${esc(typeof g.kw === "number" ? "KW " + g.kw : g.kw)}</span>${g.html.join("")}
          ${i === gruppen.length - 1 ? `<a href="#" id="tag-neu-reiter" class="tag-neu" title="Neuen Audittag anlegen">+ Audittag</a>` : ""}</div>`).join("")}</nav>`; })() : ""}
      ${tage.map((tag, n) => {
        const zt = planZeiten(tag), h = tagHinweise(tag), summe = (tag.zeilen || []).reduce((s, z, i) => s + (z.parallel && i > 0 ? 0 : zeilenDauer(z) || 0), 0);
        const ende = zt.length ? zt[zt.length - 1][1] || zt[zt.length - 1][0] : "";
        return `<div class="card plantag ${h.length ? "fehler" : ""}" data-tag="${tag._id}" ${String(tag._id) === String(zeigeTag) ? "" : "hidden"}>
        <div class="row"><b>${n + 1}. Audittag</b>
          <input type="date" data-datum value="${esc(tag.datum || "")}" ${von ? `min="${von}"` : ""} ${bis ? `max="${bis}"` : ""} style="width:auto">
          <span class="muted">${esc(wochentag(tag.datum))}</span>
          <label class="row klein" style="gap:4px">Beginn <input type="time" step="300" data-beginn value="${esc(tag.beginn || zt[0]?.[0] || "09:00")}" style="width:auto"></label>
          <span class="muted klein">${zt.length ? `bis ${esc(ende)} · ${esc(dauerText(summe))} h` : ""}</span>
          <span class="spacer"></span><button type="button" class="klein ghost" data-tagweg>Audittag löschen</button></div>
        ${h.map(x => `<div class="tag-hinweis">⚠ ${esc(x)}</div>`).join("")}
        <div class="tabelle-scroll"><table class="plan"><thead>${istDqs ? `<tr><th></th><th></th><th title="Parallel: gleiche Zeit wie die Zeile davor">Par.</th><th>Nr.</th><th>Von</th><th>Bis</th><th>Dauer</th>
          <th>Standort</th><th>Thema/Prozess</th><th title="Im DQS Audit-Manager schreibgeschützt; er setzt sie aus dem Prozess">Regelwerke und Referenzen</th><th>Bereich/Abteilung</th><th>Teilnehmer</th><th>Auditoren</th><th>Anrechenbar</th><th>Remote</th></tr>` : `<tr><th></th><th></th><th title="Parallelsession: gleiche Zeit wie die Session davor">Par.</th><th>Nr.</th><th>Beginn</th><th>Ende</th><th>Dauer</th><th title="Übergeordnetes Thema (Auditblock)">Übergeordnetes Thema</th><th title="Zum Auditblock (übergeordnetes Thema übernehmen)">Block</th><th>Prozess / Thema</th>
          <th title="Standort / Schicht / Organisationseinheit">Standort / OE</th><th title="remote auditiert">Remote</th><th>Auditor</th><th>${info.dqs_soll ? "Teilnehmer" : "Gesprächspartner"}</th>${spAus.map(sp => `<th class="normkopf">${esc(spName(sp))}</th>`).join("")}</tr>`}</thead>
          <tbody class="ablage">${(tag.zeilen || []).map((z, i) => zeile(tag, z, i, zt[i])).join("")
            || `<tr class="leer-zeile"><td colspan="${istDqs ? 15 : 14 + spAus.length}">Themen hierher ziehen</td></tr>`}</tbody></table></div>
      </div>`; }).join("") || `<div class="card leer">Noch keine Audittage${noetig ? " für " + STUFEN_NAME[stufe] : ""}. ${von ? "„+ Audittag“ legt den ersten Tag mit dem ersten Datum des Auditzeitraums an." : ""}</div>`}
      ${tage.length ? "" : `<div class="row" style="margin-top:10px"><button class="sekundaer" id="tag-neu">+ Audittag</button></div>`}
      <div class="card" style="margin-top:14px"><b>Auditzeit${noetig ? " " + STUFEN_NAME[stufe] : ""}</b> <span class="muted klein">(wie „Auditaufteilung“: Dauer je Zeile für jedes Kürzel in der Spalte Auditor; „Team“ zählt für alle)</span>
        ${team.length ? `<table class="zeiten"><thead><tr><th>Auditor</th><th>Kürzel</th><th>Auditzeit</th><th>Tage (8 h)</th></tr></thead><tbody>
          ${team.map(p => `<tr><td>${esc(p.name)}</td><td>${esc(p.kuerzel)}</td><td>${esc(dauerText(ist[p.kuerzel]))} h</td><td>${(ist[p.kuerzel] / 480).toLocaleString("de-DE", { maximumFractionDigits: 2 })}</td></tr>`).join("")}
          <tr class="summe"><td colspan="2">Summe (Ist)</td><td>${esc(dauerText(istSumme))} h</td><td>${(istSumme / 480).toLocaleString("de-DE", { maximumFractionDigits: 2 })}</td></tr></tbody></table>`
          : `<p class="muted klein">Im Stammdatenblatt ist noch kein Auditteam eingetragen.</p>`}
        <div class="row klein" style="margin-top:6px">Beauftragt${noetig ? " für " + STUFEN_NAME[stufe] : ""}: ${sollH != null ? hDe(sollH * 60) + " h" : "–"}
          ${diffBadge(istSumme, sollH)} ${remoteSumme ? `<span class="muted">davon remote ${hDe(remoteSumme)} h (${proz(remoteSumme, istSumme)})</span>` : ""}
          <a href="#" data-stufe="uebersicht">Vorgaben und V/N-Verteilung in der Übersicht</a></div>
        ${unbekannt.length ? `<p class="klein" style="color:var(--rot)">Unbekannte Kürzel in der Spalte Auditor: ${esc(unbekannt.join(", "))} – sie zählen nicht mit.</p>` : ""}
      </div>
      </div>
      <aside class="plan-themen card" ${S.planThemenAus ? "hidden" : ""}>
        <div class="th-kopf"><b>Themen</b><a href="#/einstellungen" class="klein" id="th-einst" title="Themen, Standards und Prüfgrundlagen gelten für alle Audits">bearbeiten in Einstellungen → Auditplanung</a></div>
        <input id="th-suche" placeholder="Thema suchen …" style="margin:6px 0">
        <div class="muted klein">In den gezeigten Audittag ziehen (oder auf einen Tagesreiter) – oder anklicken, dann kommt es ans Ende des gezeigten Tages.</div>
        ${(info.pflicht || []).length ? `<div class="reihe-titel pflicht" style="margin-top:8px" title="Pflicht in Überwachungsaudits (ISO/IEC 17021-1)">Pflichtthemen Überwachungsaudit (ISO/IEC 17021-1)</div>
        ${info.pflicht.map(n => info.themen.find(x => x.thema === n) || { thema: n, art: "fachlich", dauer: 90 }).map(x => chip(x, true)).join("")}
        ${info.ueberwachung && info.pflicht.some(n => !genutzt[n]) ? `<div class="klein" style="color:#c2410c;margin:2px 0 4px">⚠ Überwachungsaudit: noch nicht eingeplant – ${esc(info.pflicht.filter(n => !genutzt[n]).join(", "))}</div>` : ""}` : ""}
        <div class="reihe-titel" style="margin-top:8px">Ablauf</div>
        ${info.themen.filter(x => x.art === "ablauf").map(x => chip(x)).join("")}
        <div class="reihe-titel" style="margin-top:8px">Fachliche Themen</div>
        ${info.themen.filter(x => x.art !== "ablauf" && !(info.pflicht || []).includes(x.thema)).map(x => chip(x)).join("")}
        <p class="muted klein" style="margin-top:8px">Neue Themen, Reihenfolge, Normverknüpfungen, Pflichtthemen und neue Standards/Prüfgrundlagen: <a href="#/einstellungen" data-einst-link>Einstellungen → Auditplanung</a> (gilt für alle Audits).</p>
      </aside>
    </div>`;
    binden(tage, stufe, von, bis);
    autoHoch(t);
    if (fokus && $(fokus, t)) $(fokus, t).focus();
  }

  const neueZeile = name => {
    const x = kat[name] || {};
    const alle = team.map(p => p.kuerzel).join(", ");
    const z = { uid: Math.random().toString(16).slice(2, 12), prozess: name, dauer: x.dauer ?? 30, auditor: x.art === "ablauf" ? (/pause|ende|transfer/i.test(name) ? "" : alle) : (team.length === 1 ? team[0].kuerzel : "") };
    if (adrHaupt) z[istDqs ? "standort" : "ort"] = adrHaupt;   // Anschrift des Hauptstandorts (Ben, 20.12.2026)
    if (istDqs) { if (/pause|ankunft|anreise|abreise/i.test(name)) z.anrechenbar = false; }
    return z;
  };
  const tagVon = id => alleTage.find(x => String(x._id) === String(id));

  function einfuegen(tag, idx, zeile) { tag.zeilen = tag.zeilen || []; tag.zeilen.splice(idx, 0, zeile); aktiverTag = tag._id; speichern(tag, true); render(); }

  function binden(tage, stufe, von, bis) {
    $$("[data-stufe]", t).forEach(el => el.onclick = e => { e.preventDefault(); S.planStufe = el.dataset.stufe; render(); });
    planKnoepfe();
    // Ben (19.12.2026): Auditplan Creator je Stufe (plancreator.js) – plant nur die Tage dieser Stufe
    if ($("#plan-creator", t)) $("#plan-creator", t).onclick = () => planCreator({ a, sd, pi, piSpeichern, stufe, team, zeitraumTage, gewaehlteTage,
      sollStufe, stdZeilen, noetig, istDqs, dqsSoll: dqsS, stufenName: STUFEN_NAME, fertig: () => { planSync(); tabPlanung(t); } });
    $$("[data-spalte]", t).forEach(cb => cb.onchange = async () => {
      await piSpeichern({ spalten: $$("[data-spalte]", t).filter(x => x.checked).map(x => x.dataset.spalte) }); planSync(); render();
    });
    if ($("#fremd-ueber", t)) $("#fremd-ueber", t).onclick = async () => {
      for (const x of alleTage.filter(x => x.stufe1)) { x.stufe1 = false; await speichern(x, true); }
      render();
    };
    const tagZeigen = id => {
      aktiverTag = tagVon(id)?._id ?? aktiverTag;
      $$(".plantag", t).forEach(c => c.hidden = String(c.dataset.tag) !== String(aktiverTag));
      $$("[data-tagwahl]", t).forEach(r => r.classList.toggle("aktiv", String(r.dataset.tagwahl) === String(aktiverTag)));
    };
    $$("[data-tagwahl]", t).forEach(r => {
      r.onclick = e => { e.preventDefault(); tagZeigen(r.dataset.tagwahl); };
      // beim Ziehen einer Zeile oder eines Themas auf den Reiter wechselt der Tag
      r.ondragover = e => { if ([...e.dataTransfer.types].some(x => x === "text/x-thema" || x === "text/x-zeile")) { e.preventDefault(); if (String(aktiverTag) !== r.dataset.tagwahl) tagZeigen(r.dataset.tagwahl); } };
    });
    $$("#tag-neu, #tag-neu-reiter", t).forEach(b => b.onclick = async e => {
      e.preventDefault();
      const letzte = tage.map(x => x.datum).filter(Boolean).sort().pop();
      let datum = letzte ? naechsterTag(letzte) : (von || "");
      if (letzte && bis && datum > bis) { datum = ""; toast("Der Auditzeitraum laut Stammdatenblatt ist bereits verplant – bitte Datum prüfen.", true); }
      const erster = !tage.length;
      const d = { datum, stufe1: stufe === "stufe1", beginn: "09:00", zeilen: [neueZeile(erster ? "Eröffnungsgespräch" : "Abstimmung des Audittages")] };
      const r = await api("POST", `/api/audits/${a.id}/eintraege`, { art: "audittag", daten: d });
      alleTage.push({ ...d, _id: r.id }); aktiverTag = r.id; planSync(); render();
    });
    $("#th-suche", t).oninput = e => { const q = e.target.value.toLowerCase(); $$(".thema-chip", t).forEach(c => c.style.display = c.dataset.thema.toLowerCase().includes(q) ? "" : "none"); };
    $$("#th-einst, [data-einst-link]", t).forEach(l => l.onclick = () => { S.einstTab = "planung"; });
    let ziehThema = null;
    const zielMarke = (c, e) => { const b = c.getBoundingClientRect(); return e.clientY > b.top + b.height / 2 ? "unten" : "oben"; };
    $$(".thema-chip", t).forEach(c => {
      c.ondragstart = e => { ziehThema = c.dataset.thema; e.dataTransfer.setData("text/x-thema", c.dataset.thema); e.dataTransfer.effectAllowed = "copyMove"; };
      c.ondragend = () => { ziehThema = null; $$(".thema-chip", t).forEach(x => x.classList.remove("ziel-oben", "ziel-unten")); };
      c.onclick = () => {
        const tag = tagVon(aktiverTag) && tage.includes(tagVon(aktiverTag)) ? tagVon(aktiverTag) : tage[tage.length - 1];
        if (!tag) { toast("Bitte zuerst einen Audittag anlegen.", true); return; }
        const z = tag.zeilen || [];
        const idx = z.length && /abschluss|ende des audittages/i.test(z[z.length - 1].prozess || z[z.length - 1].ort || "") ? z.length - 1 : z.length;
        einfuegen(tag, idx, neueZeile(c.dataset.thema));
      };
    });
    $$(".plantag", t).forEach(card => {
      const tag = tagVon(card.dataset.tag);
      card.addEventListener("focusin", () => aktiverTag = tag._id);
      $("[data-datum]", card).onchange = e => { tag.datum = e.target.value; speichern(tag, true); render(); };
      $("[data-beginn]", card).onchange = e => { tag.beginn = e.target.value; speichern(tag, true); render(); };
      $("[data-tagweg]", card).onclick = async () => {
        if (!confirm("Diesen Audittag mit allen Zeilen löschen?")) return;
        await tryApi("DELETE", `/api/audits/${a.id}/eintraege/${tag._id}`);
        alleTage.splice(alleTage.indexOf(tag), 1); if (aktiverTag === tag._id) aktiverTag = null; planSync(); render();
      };
      const tbody = $("tbody.ablage", card);
      const zielIndex = e => {
        const rows = $$("tr[data-i]", tbody);
        const r = rows.find(tr => { const b = tr.getBoundingClientRect(); return e.clientY < b.top + b.height / 2; });
        return r ? +r.dataset.i : rows.length;
      };
      const markieren = e => {
        $$(".drop-vor", t).forEach(x => x.classList.remove("drop-vor")); tbody.classList.remove("drop-ende");
        $$(".drop-in", t).forEach(x => x.classList.remove("drop-in"));
        const zZelle = e.target.closest && e.target.closest("td");
        if (zZelle && $("[data-plneu]", zZelle) && [...e.dataTransfer.types].includes("text/x-thema")) { zZelle.classList.add("drop-in"); return; }
        const i = zielIndex(e), r = $(`tr[data-i="${i}"]`, tbody);
        if (r) r.classList.add("drop-vor"); else tbody.classList.add("drop-ende");
      };
      tbody.ondragover = e => {
        if (![...e.dataTransfer.types].some(x => x === "text/x-thema" || x === "text/x-zeile")) return;
        e.preventDefault(); markieren(e);
      };
      tbody.ondragleave = e => { if (!tbody.contains(e.relatedTarget)) { $$(".drop-vor, .drop-in", tbody).forEach(x => x.classList.remove("drop-vor", "drop-in")); tbody.classList.remove("drop-ende"); } };
      tbody.ondrop = e => {
        e.preventDefault();
        let idx = zielIndex(e);
        const thema = e.dataTransfer.getData("text/x-thema");
        // Ben (20.12.2026): Thema von der Seite in eine Zusammenfassung ziehen → weiterer Prozess dieser Zeile
        const zZelle = e.target.closest && e.target.closest("td");
        if (thema && zZelle && $("[data-plneu]", zZelle)) {
          const zz = tag.zeilen[+zZelle.closest("tr").dataset.i];
          const l = String(zz.prozess || "").split("\n").map(x => x.trim()).filter(Boolean);
          if (!l.includes(thema)) l.push(thema);
          zz.prozess = l.join("\n"); aktiverTag = tag._id; speichern(tag, true); return render();
        }
        if (thema) return einfuegen(tag, idx, neueZeile(thema));
        const quelle = JSON.parse(e.dataTransfer.getData("text/x-zeile") || "null");
        if (!quelle) return;
        const qtag = tagVon(quelle.tag);
        if (!qtag) return;
        const [z] = qtag.zeilen.splice(quelle.i, 1);
        if (qtag === tag && quelle.i < idx) idx--;
        if (qtag !== tag) speichern(qtag, true);
        einfuegen(tag, idx, z);
      };
      $$("tr[data-i]", tbody).forEach(tr => {
        const i = +tr.dataset.i, z = tag.zeilen[i];
        $(".griff", tr).ondragstart = e => {
          e.dataTransfer.setData("text/x-zeile", JSON.stringify({ tag: tag._id, i })); e.dataTransfer.effectAllowed = "move";
          e.dataTransfer.setDragImage(tr, 10, 10);
        };
        $$("[data-k]", tr).forEach(inp => {
          const k = inp.dataset.k;
          if (k === "dauer") inp.onchange = () => {
            const d = dauerLesen(inp.value);
            if (d == null && inp.value.trim()) { toast("Dauer bitte als h:mm (z. B. 1:30) oder in Minuten angeben.", true); return; }
            z.dauer = d ?? 0;
            if (i === 0 && z.von && !tag.beginn) tag.beginn = z.von;
            delete z.von; delete z.bis;
            speichern(tag, true); render();
          };
          else if (k === "oberthema") inp.oninput = () => {
            z.oberthema = inp.value;
            if (z.block) { const [a, e] = blockLauf(tag.zeilen, i); for (let j = a; j <= e; j++) tag.zeilen[j].oberthema = inp.value; }
            speichern(tag);
          };
          else if (k === "prozess") inp.onchange = () => {
            const neu = !z.prozess && kat[inp.value];
            z.prozess = inp.value;
            if (neu && z.dauer === undefined && !z.von) z.dauer = kat[inp.value].dauer;
            speichern(tag, true); render();
          };
          else if (k === "norm_dqs") {
            inp.oninput = () => { z.norm_dqs = inp.value; inp.classList.toggle("auto", !inp.value.trim()); speichern(tag); };
            inp.onchange = () => { if (!inp.value.trim()) { delete z.norm_dqs; speichern(tag, true); render(); } };
          }
          else inp.oninput = () => { z[k] = inp.value; if (k === "norm") inp.classList.toggle("auto", !inp.value); speichern(tag); };
        });
        $$("[data-aud]", tr).forEach(btn => btn.onclick = () => {
          const toks = String(z.auditor || "").split(/[,;/+&]/).map(x => x.trim()).filter(Boolean);
          const sel = new Set(toks.some(istTeam) ? team.map(p => p.kuerzel) : toks.map(kuerzelVon).filter(Boolean));
          if (sel.has(btn.dataset.aud)) sel.delete(btn.dataset.aud); else sel.add(btn.dataset.aud);
          z.auditor = team.map(p => p.kuerzel).filter(k => sel.has(k)).join(", ");
          aktiverTag = tag._id; speichern(tag, true); render();
        });
        $$("input[data-sp]", tr).forEach(inp => inp.oninput = () => {
          z.norm_sp = z.norm_sp || {};
          if (inp.value.trim()) z.norm_sp[inp.dataset.sp] = inp.value; else delete z.norm_sp[inp.dataset.sp];
          delete z.norm; inp.classList.toggle("auto", !inp.value.trim()); speichern(tag);
        });
        $$("[data-adr]", tr).forEach(sel => sel.onchange = () => {
          if (sel.value === "") return;
          z[sel.dataset.adr] = adrs[+sel.value].adresse; speichern(tag, true); render();
        });
        $("[data-remote]", tr).onchange = e => { z.remote = e.target.checked; speichern(tag, true); render(); };
        if ($("[data-anrechenbar]", tr)) $("[data-anrechenbar]", tr).onchange = e => {
          if (e.target.checked) delete z.anrechenbar; else z.anrechenbar = false;
          speichern(tag, true); render();
        };
        if ($("[data-zusammen]", tr)) $("[data-zusammen]", tr).onclick = () => { z.zusammenfassen = true; aktiverTag = tag._id; render(); };
        const plSetzen = linien => { z.prozess = linien.join("\n"); };
        $$("[data-pline]", tr).forEach(inp => inp.onchange = () => {
          const l = String(z.prozess || "").split("\n"); l[+inp.dataset.pline] = inp.value.trim(); plSetzen(l); speichern(tag, true); render(); });
        $$("[data-plweg]", tr).forEach(b => b.onclick = () => {
          const l = String(z.prozess || "").split("\n"); l.splice(+b.dataset.plweg, 1); plSetzen(l.length ? l : [""]);
          aktiverTag = tag._id; speichern(tag, true); render(); });
        if ($("[data-plneu]", tr)) $("[data-plneu]", tr).onclick = () => {
          z.prozess = String(z.prozess || "").replace(/\n+$/, "") + "\n"; aktiverTag = tag._id; render();
          const f = $$(`tr[data-tag="${tag._id}"][data-i="${i}"] [data-pline]`, t).pop(); if (f) f.focus(); };
        if ($("[data-block]", tr)) $("[data-block]", tr).onchange = e => {
          z.block = e.target.checked;
          if (z.block) {
            // übergeordnetes Thema des Auditblocks (angehakte Nachbarzeilen) übernehmen bzw. an den Block weitergeben
            const [a, e2] = blockLauf(tag.zeilen, i);
            const ot = [z.oberthema, ...tag.zeilen.slice(a, e2 + 1).map(x => x.oberthema)].map(x => String(x || "").trim()).find(Boolean) || "";
            for (let j = a; j <= e2; j++) tag.zeilen[j].oberthema = ot;
          }
          aktiverTag = tag._id; speichern(tag, true); render();
        };
        $("[data-parallel]", tr).onchange = e => {
          z.parallel = e.target.checked;
          if (z.parallel) {
            // Auditoren, die schon in der parallelen Session auditieren, hier abwählen
            const belegt = belegtIn(tag, i), eig = kuerzelDer(z), frei = team.map(p => p.kuerzel).filter(k => eig.has(k) && !belegt[k]);
            if (frei.length < eig.size) { z.auditor = frei.join(", "); toast("Auditoren der parallelen Session wurden hier abgewählt."); }
          }
          aktiverTag = tag._id; speichern(tag, true); render();
        };
        $("[data-zweg]", tr).onclick = () => { tag.zeilen.splice(i, 1); speichern(tag, true); render(); };
      });
    });
  }
  render();
}

async function tabTeilnehmer(t) {
  const a = S.audit;
  const liste = await api("GET", `/api/audits/${a.id}/eintraege?art=teilnehmer`);
  const sd = a.stammdaten || {}, gesehen = new Set(), team = [];
  ["Auditleiter", ...[1, 2, 3, 4, 5, 6].map(i => `Auditor${i}`), ...[1, 2, 3, 4, 5, 6].map(i => `Experte${i}`)].map(k => [k, "Auditor"]).forEach(([k, f]) => {
    const v = String(sd[k] || "").trim();
    if (v && v !== "---" && !gesehen.has(v)) { gesehen.add(v); team.push([v, f]); }
  });
  t.innerHTML = `
    <div class="row"><h2 style="margin:0">Teilnehmer</h2><span class="muted klein" id="gespeichert"></span><span class="spacer"></span>
      ${zertstelle() === "DQS" ? `<button type="button" id="tn-cf151" title="Unternehmensname, AZ, Datum und alle Teilnehmer in die DQS-Teilnehmerliste (CF151) im Auditordner schreiben – danach steht sie unten unter „Dokumente“">📄 Teilnehmerliste CF151 erzeugen</button>` : ""}
      <button class="sekundaer" id="tn-neu">+ Teilnehmer</button></div>
    <p class="muted klein">Gesprächspartner und Teilnehmer der Eröffnungs- und Abschlussbesprechung. Name und Funktion werden in die Teilnehmerliste übernommen
      (die Unterschriftsspalten bleiben leer) und stehen in der Auditplanung als Gesprächspartner zur Auswahl.</p>
    <div class="dropzone" id="tn-ue-zone" tabindex="0"><input type="file" accept=".docx,.pdf" multiple hidden>
      <span class="dz-text">Aus verbundenem Audit übernehmen: ausgefüllte Teilnehmerliste (Word oder PDF) hierher ziehen oder klicken – Name und Funktion werden 1:1 übernommen, die Stammdaten bleiben die dieses Audits.</span></div>
    ${team.length ? `<div class="card"><h3 style="margin-top:0">Auditteam <span class="muted klein">aus dem Stammdatenblatt – wird automatisch in die Teilnehmerliste übernommen</span></h3>
      <table><thead><tr><th>Name</th><th>Funktion</th></tr></thead><tbody>
      ${team.map(([n, f]) => `<tr><td>${esc(n)}</td><td>${esc(f)}</td></tr>`).join("")}</tbody></table></div>` : ""}
    <div class="card">${liste.length ? `<table><thead><tr><th>Name</th><th>Abteilung / Bereich bzw. Funktion</th><th></th></tr></thead><tbody>
      ${liste.map(x => `<tr data-id="${x._id}"><td><input data-k="name" value="${esc(x.name || "")}">${x.aus_verbundenem_audit ? `<span class="muted klein" title="aus ${esc(x.aus_verbundenem_audit)}">aus verbundenem Audit</span>` : ""}</td>
        <td><input data-k="funktion" value="${esc(x.funktion || "")}"></td>
        <td><button type="button" class="klein ghost" data-weg="${x._id}" title="Löschen">✕</button></td></tr>`).join("")}</tbody></table>`
      : `<div class="leer">Noch keine Teilnehmer erfasst.</div>`}</div>`;
  ablageEinrichten($("#tn-ue-zone"), async files => {
    let r;
    try { r = await api("POST", `/api/audits/${a.id}/teilnehmer/uebernehmen`, { dateien: await dateienAlsBase64(files) }); }
    catch (e) { return toast(e.message, true, 9000); }
    toast(`${r.neu} Teilnehmer übernommen` + (r.uebersprungen.length ? ` · übersprungen: ${r.uebersprungen.join(", ")}` : "") + ".", false, 9000);
    planSync(); cf151Nachziehen(); tabTeilnehmer(t);
  });
  if ($("#tn-cf151")) {
    // Liegt die Liste schon im Auditordner, führt der Knopf zum Reiter unten (dort wird sie ausgefüllt)
    api("GET", `/api/audits/${a.id}/dqs-teilnehmerliste`).then(A => {
      const b = $("#tn-cf151"); if (!b || !A.datei) return;
      b.textContent = "📄 Teilnehmerliste CF151 öffnen"; b.title = "Die Teilnehmerliste steht unten unter „Dokumente“";
    }).catch(() => {});
    $("#tn-cf151").onclick = async e => {
      const btn = e.target; btn.disabled = true;
      try {
        let r = await api("POST", `/api/audits/${a.id}/dqs-teilnehmerliste`, {});
        if (r.geaendert) {
          if (confirm(`${r.hinweise.join(" ")}\n\nTrotzdem neu ausfüllen? Die jetzige Fassung wird vorher gesichert (.auditmanager/sicherungen).`))
            r = await api("POST", `/api/audits/${a.id}/dqs-teilnehmerliste`, { ersetzen: true });
        } else if (!r.unveraendert) toast(`„${r.datei}“ ausgefüllt: ${r.teilnehmer} Teilnehmer.${r.hinweise.length ? " " + r.hinweise.join(" ") : ""}`, !!r.hinweise.length, 9000);
        location.hash = `#/audit/${a.id}/erz-cf151`;
      } catch (err) { toast(err.message, true, 9000); }
      finally { btn.disabled = false; }
    };
  }
  $("#tn-neu").onclick = async () => {
    await api("POST", `/api/audits/${a.id}/eintraege`, { art: "teilnehmer", daten: { name: "", funktion: "" } });
    await tabTeilnehmer(t);
    const l = $$("input[data-k=name]", t).pop(); if (l) l.focus();
  };
  $$("tr[data-id]", t).forEach(tr => {
    const x = liste.find(y => String(y._id) === tr.dataset.id);
    $$("input", tr).forEach(inp => inp.oninput = () => { x[inp.dataset.k] = inp.value; const d = { ...x }; delete d._id; speichereEintrag(x._id, d); cf151Nachziehen(); });
    $("[data-weg]", tr).onclick = async () => { await tryApi("DELETE", `/api/audits/${a.id}/eintraege/${x._id}`); planSync(); cf151Nachziehen(); tabTeilnehmer(t); };
  });
}

// DQS (Ben, 20.12.2026): Die Teilnehmerliste CF151 ist ein Dokument und steht unten in der Reihe „Dokumente“, sobald sie
// erzeugt ist. Links die Felder im Aufbau des Dokuments, rechts die ausgefüllte Liste; jede Änderung schreibt sie neu.
let _cf151N = null;
function cf151Nachziehen() {   // Änderungen im Arbeitsblatt Teilnehmer in eine schon erzeugte Liste übernehmen
  if (zertstelle() !== "DQS" || !S.audit) return;
  const aid = S.audit.id;
  clearTimeout(_cf151N);
  _cf151N = setTimeout(() => api("POST", `/api/audits/${aid}/dqs-teilnehmerliste`, { nur_vorhanden: true }).catch(() => {}), 1800);
}
let _cf151T = null;
async function tabCf151(t) {
  const a = S.audit;
  let A;
  try { A = await api("GET", `/api/audits/${a.id}/dqs-teilnehmerliste`); }
  catch (e) { t.innerHTML = `<div class="leer">${esc(e.message)}</div>`; return; }
  const KOPF = [["firma", "Company name / Unternehmensname"], ["az", "Ref. No. / AZ"], ["datum", "Date / Datum"]];
  const FUSS = [["plan", "Auditplan (Version/Datum)", "z. B. V1 / 01.03.2027 – die Lücke in der Vorlage ist kurz"], ["person", "Berechtigte Person", ""], ["bemerkung", "Bemerkung", ""]];
  const zeilen = A.zeilen, n = Math.max(A.plaetze || 13, zeilen.length + 1);
  const inp = (k, label, hint) => `<label class="cf-feld"><span>${esc(label)}</span><input data-kopf="${k}" value="${esc(A.kopf[k] || "")}" placeholder="${esc(A.kopf_auto[k] || hint || "")}"></label>`;
  const zeile = (z, i) => {
    const ueber = A.plaetze && i >= A.plaetze;
    if (!z) return `<tr class="cf-leer"><td class="muted">${i + 1}</td><td><input data-neu="name" placeholder="Name"></td><td><input data-neu="funktion" placeholder="Position / Funktion"></td><td></td><td></td><td></td></tr>`;
    const box = f => `<td class="mitte"><input type="checkbox" data-haken="${f}" ${z[f] ? "checked" : ""} aria-label="${f === "eroeffnung" ? "Eröffnungsgespräch" : "Abschlussgespräch"}"></td>`;
    return `<tr data-zeile="${i}" class="${ueber ? "cf-ueber" : ""}"><td class="muted">${i + 1}</td>
      ${z.team ? `<td>${esc(z.name)} <span class="muted klein" title="aus dem Stammdatenblatt">Auditteam</span></td><td>${esc(z.funktion)}</td>`
        : `<td><input data-k="name" value="${esc(z.name)}"></td><td><input data-k="funktion" value="${esc(z.funktion)}"></td>`}
      ${box("eroeffnung")}${box("abschluss")}
      <td>${z.team ? "" : `<button type="button" class="klein ghost" data-weg title="Löschen">✕</button>`}</td></tr>`;
  };
  t.innerHTML = `
    <div class="row"><h2 style="margin:0">Teilnehmerliste CF151</h2><span class="muted klein" id="gespeichert"></span><span class="spacer"></span>
      <a href="#/audit/${a.id}/teilnehmer" class="klein">zum Arbeitsblatt Teilnehmer</a>
      ${A.vorlage && A.ordner ? erzKnopf("cf151", !!A.datei) : ""}
      ${A.datei ? `<button type="button" class="sekundaer" id="cf-oeffnen" title="Im Auditordner öffnen (z. B. zum Unterschreiben)">Öffnen</button>` : ""}</div>
    ${!A.vorlage ? `<div class="hinweis warn">Im DQS-Vorlagenordner liegt keine Teilnehmerliste (PDF „CF151 … Teilnehmerliste“). Bitte dort ablegen.</div>` : `
    <p class="muted klein">DQS-Teilnehmerliste <b>${esc(A.vorlage)}</b>. Leere Kopffelder kommen aus dem Stammdatenblatt (grau vorgeschlagen).
      Das Auditteam steht automatisch oben. Die Unterschriften bleiben leer. ${A.ordner ? "Jede Änderung wird sofort in die Liste im Auditordner geschrieben." : "Die Liste wird im Auditordner abgelegt, sobald er angelegt ist."}</p>
    <div id="cf-warn">${A.geaendert ? cf151Warnung() : ""}</div>
    <div class="cf151">
      <div class="card cf-form">
        <h3 style="margin-top:0">List of Participants / Teilnehmerliste</h3>
        <div class="cf-kopf">${KOPF.map(([k, l]) => inp(k, l)).join("")}</div>
        <table class="cf-tab"><thead><tr><th>#</th><th>Name, Titel</th><th>Position</th><th title="Einführungsgespräch">Eröffnung</th><th title="Abschlussgespräch">Abschluss</th><th></th></tr></thead>
          <tbody>${Array.from({ length: n }, (_, i) => zeile(zeilen[i], i)).join("")}</tbody></table>
        ${zeilen.length > (A.plaetze || 99) ? `<p class="klein" style="color:var(--rot)">Die Vorlage hat ${A.plaetze} Zeilen – die rot markierten Teilnehmer passen nicht mehr hinein.</p>` : ""}
        <h4>Bestätigung des Kunden</h4>
        <div class="cf-kopf">${FUSS.map(([k, l, h]) => inp(k, l, h)).join("")}</div>
      </div>
      <div class="card cf-pdf"><iframe id="cf-pdf" title="Teilnehmerliste" src="/api/audits/${a.id}/dqs-teilnehmerliste/pdf?t=${Date.now()}"></iframe></div>
    </div>`}`;
  if (!A.vorlage) return;
  const neuLaden = () => { const f = $("#cf-pdf"); if (f) f.src = `/api/audits/${a.id}/dqs-teilnehmerliste/pdf?t=${Date.now()}`; };
  const aktualisieren = (sofort) => {
    clearTimeout(_cf151T);
    _cf151T = setTimeout(async () => {
      if (A.ordner) {
        try {
          const r = await api("POST", `/api/audits/${a.id}/dqs-teilnehmerliste`, {});
          $("#cf-warn").innerHTML = r.geaendert ? cf151Warnung() : "";
          if (r.geaendert) cf151WarnungKnopf(a, neuLaden);
          else if (r.hinweise && r.hinweise.length) toast(r.hinweise.join(" "), true, 8000);
        } catch (e) { toast(e.message, true, 8000); }
      }
      neuLaden();
    }, sofort ? 0 : 1500);
  };
  if (A.geaendert) cf151WarnungKnopf(a, neuLaden);
  else if (A.ordner) aktualisieren(true);   // Liste im Auditordner auf den aktuellen Stand bringen
  if ($("#cf-oeffnen")) $("#cf-oeffnen").onclick = () => tryApi("POST", `/api/audits/${a.id}/dqs-teilnehmerliste/oeffnen`);
  if ($("[data-erzneu]", t)) $("[data-erzneu]", t).onclick = async e => { if (await erzErzeugen(a, "cf151", e.target)) { ladeDokReiter(); tabCf151(t); } };
  let kopfT = null;
  $$("input[data-kopf]", t).forEach(i => i.oninput = () => {
    clearTimeout(kopfT);
    const kopf = {}; $$("input[data-kopf]", t).forEach(x => kopf[x.dataset.kopf] = x.value);   // Stand beim Tippen
    kopfT = setTimeout(async () => {
      await tryApi("PUT", `/api/audits/${a.id}/dqs-teilnehmerliste/kopf`, { kopf }); zeigeGespeichert(); aktualisieren();
    }, 600);
  });
  $$("tr[data-zeile]", t).forEach(tr => {
    const z = zeilen[+tr.dataset.zeile];
    const eintrag = () => { const d = { ...(S._tnEintraege || {})[z.id] || {}, name: z.name, funktion: z.funktion, eroeffnung: z.eroeffnung, abschluss: z.abschluss }; return d; };
    $$("input[data-k]", tr).forEach(i => i.oninput = () => { z[i.dataset.k] = i.value; speichereEintrag(z.id, eintrag()); aktualisieren(); });
    $$("input[data-haken]", tr).forEach(i => i.onchange = async () => {
      z[i.dataset.haken] = i.checked;
      if (z.team) await tryApi("PUT", `/api/audits/${a.id}/dqs-teilnehmerliste/team`, { name: z.name, feld: i.dataset.haken, wert: i.checked });
      else await speichereEintrag(z.id, eintrag(), true);
      zeigeGespeichert(); aktualisieren();
    });
    const weg = $("[data-weg]", tr);
    if (weg) weg.onclick = async () => { await tryApi("DELETE", `/api/audits/${a.id}/eintraege/${z.id}`); planSync(); tabCf151(t); };
  });
  $$("tr.cf-leer input[data-neu]", t).forEach(i => i.onchange = async () => {
    if (!i.value.trim()) return;
    const tr = i.closest("tr"), d = { name: "", funktion: "" };
    $$("input[data-neu]", tr).forEach(x => d[x.dataset.neu] = x.value.trim());
    await tryApi("POST", `/api/audits/${a.id}/eintraege`, { art: "teilnehmer", daten: d });
    planSync(); await tabCf151(t);
    const nxt = $$("tr.cf-leer input[data-neu=name]", t)[0]; if (nxt && d.name) nxt.focus();
  });
  // weitere Felder der Einträge (z. B. aus verbundenem Audit) beim Speichern erhalten
  api("GET", `/api/audits/${a.id}/eintraege?art=teilnehmer`).then(l => { S._tnEintraege = Object.fromEntries(l.map(x => { const d = { ...x }; delete d._id; return [x._id, d]; })); }).catch(() => {});
}
// Erzeugte Dokumente in der unteren Reihe (Ben, 20.12.2026): Teilnehmerliste und Auditabrechnung mit eigener Ansicht
// zum Bearbeiten, Excel-Exporte als Tabelle, PDFs als Vorschau (bei mehreren mit Auswahl).
// Erzeugen direkt im Dokumentreiter (Ben, 20.12.2026: „in den Dokumentenreitern immer die Buttons für die Dokumenterzeugung“)
const ERZ_KNOPF = {
  cf151: ["dqs-teilnehmerliste", "Teilnehmerliste erzeugen", "Teilnehmerliste neu erzeugen"],
  dqszeitplan: ["planung/dqs-export", "DQS-Auditzeitplan exportieren", "DQS-Auditzeitplan neu exportieren"],
  dqsprozesse: ["dqs-prozesse/export", "DQS-Prozesse exportieren", "DQS-Prozesse neu exportieren"],
  abrechnung: ["abrechnung/excel", "Auditabrechnung ausfüllen", "Auditabrechnung neu ausfüllen"],
};
async function erzErzeugen(a, key, btn) {
  const k = ERZ_KNOPF[key]; if (!k) return null;
  if (btn) btn.disabled = true;
  try {
    let r = await api("POST", `/api/audits/${a.id}/${k[0]}`, {});
    if (key === "cf151" && r.geaendert) {
      if (!confirm(`${r.hinweise.join(" ")}\n\nTrotzdem neu ausfüllen? Die jetzige Fassung wird vorher gesichert (.auditmanager/sicherungen).`)) return null;
      r = await api("POST", `/api/audits/${a.id}/${k[0]}`, { ersetzen: true });
    }
    const hw = (r && r.hinweise) || [];
    toast(`„${r.name || r.datei || "Dokument"}“ ${r.unveraendert ? "ist schon aktuell" : "erzeugt"}.${hw.length ? " " + hw.join(" ") : ""}`, !!hw.length, 9000);
    return r;
  } catch (e) { toast(e.message, true, 9000); return null; }
  finally { if (btn) btn.disabled = false; }
}
function erzKnopf(key, da) {
  const k = ERZ_KNOPF[key];
  return k ? `<button type="button" data-erzneu>${da ? "↻ " + esc(k[2]) : "📄 " + esc(k[1])}</button>` : "";
}
async function tabErzeugt(t, key) {
  const a = S.audit;
  let L;
  try { L = await api("GET", `/api/audits/${a.id}/erzeugt`); } catch (e) { t.innerHTML = `<div class="leer">${esc(e.message)}</div>`; return; }
  const x = L.find(y => y.key === key);
  if (!x) { t.innerHTML = `<div class="leer">Dieses Dokument wurde noch nicht erzeugt (oder liegt nicht mehr im Auditordner).</div>`; return; }
  const blattName = (tabsSortiert().find(([k]) => k === x.blatt) || [x.blatt, x.blatt])[1];
  const nachErzeugen = r => { if (r) { ladeDokReiter(); tabErzeugt(t, key); } };
  if (!x.anzahl) {
    t.innerHTML = `<div class="row"><h2 style="margin:0">${esc(x.titel)}</h2><span class="spacer"></span>
        <a href="#/audit/${a.id}/${esc(x.blatt)}" class="klein">zum Arbeitsblatt ${esc(blattName)}</a></div>
      <div class="card"><p>Das Dokument liegt noch nicht im Auditordner.</p>${erzKnopf(key, false)}</div>`;
    const b = $("[data-erzneu]", t); if (b) b.onclick = async () => nachErzeugen(await erzErzeugen(a, key, b));
    return;
  }
  if (key === "cf151") return tabCf151(t);
  const kopf = `<div class="row"><h2 style="margin:0">${esc(x.titel)}</h2><span class="muted klein" id="gespeichert"></span><span class="spacer"></span>
      <a href="#/audit/${a.id}/${esc(x.blatt)}" class="klein">zum Arbeitsblatt ${esc(blattName)}</a>
      ${ERZ_KNOPF[key] ? erzKnopf(key, true) : `<a class="klein" href="#/audit/${a.id}/${esc(x.blatt)}">neu erzeugen im Arbeitsblatt</a>`}
      <button type="button" class="sekundaer" data-erzoffen>Öffnen</button><button type="button" class="sekundaer" data-erzoffen data-finder>Im Finder</button></div>`;
  let wahl = x.dateien[0].name;
  const knoepfe = () => {
    $$("[data-erzoffen]", t).forEach(b => b.onclick = () =>
      tryApi("POST", `/api/audits/${a.id}/erzeugt/${key}/oeffnen`, { name: wahl, finder: b.hasAttribute("data-finder") }));
    const b = $("[data-erzneu]", t); if (b) b.onclick = async () => nachErzeugen(await erzErzeugen(a, key, b));
  };
  if (key === "abrechnung") {
    t.innerHTML = `${kopf}<p class="muted klein">${esc(wahl)} – Änderungen gehen sofort in die Auditabrechnung. Blau = Eingabefeld. Hellgrün = von der App gefüllt,
      gelb = von dir überschrieben (↺ nimmt wieder den App-Wert). Formeln (ƒx) rechnet Excel beim Öffnen. Belege und Reisen im Arbeitsblatt Auditabrechnung.</p>
      <div class="card"><div id="ab-blatt" class="ab-blatt">wird geladen …</div></div>`;
    knoepfe();
    return abBlattLaden($("#ab-blatt", t), a.id, () => true);
  }
  const url = n => `/api/audits/${a.id}/erzeugt/${key}/datei?name=${encodeURIComponent(n)}&t=${Date.now()}`;
  const auswahl = x.dateien.length > 1 ? `<div class="erz-liste">${x.dateien.map(d => `<button type="button" class="klein ${d.name === wahl ? "" : "ghost"}" data-erzwahl="${esc(d.name)}">${esc(d.name)}</button>`).join("")}</div>` : "";
  const zeigen = async () => {
    const box = $("#erz-inhalt", t);
    $$("[data-erzwahl]", t).forEach(b => b.className = "klein" + (b.dataset.erzwahl === wahl ? "" : " ghost"));
    if (/\.pdf$/i.test(wahl)) { box.innerHTML = `<div class="erz-pdf"><iframe title="${esc(wahl)}" src="${url(wahl)}"></iframe></div>`; return; }
    if (/\.xlsx$/i.test(wahl)) {
      box.innerHTML = `<div class="muted">wird geladen …</div>`;
      try {
        const E = await api("GET", `/api/audits/${a.id}/erzeugt/${key}/excel?name=${encodeURIComponent(wahl)}`);
        box.innerHTML = E.blaetter.map(b => `<h3>${esc(b.name)}</h3>${b.zeilen.length ? `<div class="erz-xl"><table class="xl"><tbody>${b.zeilen.map((z, i) =>
          `<tr>${z.map(c => i === 0 ? `<th>${esc(c)}</th>` : `<td>${esc(c).replace(/\n/g, "<br>")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : `<p class="muted">leer</p>`}
          ${b.gekuerzt ? `<p class="muted klein">Nur die ersten Zeilen – vollständig in Excel („Öffnen“).</p>` : ""}`).join("");
      } catch (e) { box.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; }
      return;
    }
    box.innerHTML = `<p class="muted">Keine Vorschau für dieses Format – bitte „Öffnen“.</p>`;
  };
  t.innerHTML = `${kopf}<p class="muted klein">Ansicht der Datei im Auditordner (erzeugt hier oder im Arbeitsblatt ${esc(blattName)}).</p>
    ${auswahl}<div class="card" id="erz-inhalt"></div>`;
  knoepfe();
  $$("[data-erzwahl]", t).forEach(b => b.onclick = () => { wahl = b.dataset.erzwahl; zeigen(); });
  zeigen();
}
function cf151Warnung() {
  return `<div class="hinweis warn">Die Teilnehmerliste im Auditordner wurde außerhalb der App geändert (z. B. unterschrieben). Änderungen hier werden deshalb nicht hineingeschrieben.
    <button type="button" id="cf-ersetzen" class="klein">Trotzdem neu ausfüllen</button> <span class="muted klein">(die jetzige Fassung wird vorher gesichert)</span></div>`;
}
function cf151WarnungKnopf(a, neuLaden) {
  const b = $("#cf-ersetzen"); if (!b) return;
  b.onclick = async () => {
    if (!confirm("Die Teilnehmerliste neu ausfüllen? Die jetzige Fassung wird vorher gesichert (.auditmanager/sicherungen).")) return;
    const r = await tryApi("POST", `/api/audits/${a.id}/dqs-teilnehmerliste`, { ersetzen: true });
    if (r) { $("#cf-warn").innerHTML = ""; toast(`„${r.datei}“ neu ausgefüllt.`); neuLaden(); }
  };
}

/* ---------------------------------------------------------------- Arbeitsblatt BNetzA-Dokumente */
// Je BNetzA-Dokument (Assets 1b, Betriebsstätten 1b, 27019-Liste) ein Ablagefeld für Vorjahresdokumente.
// „Prüfen“ spielt die Übertragung durch, ohne zu schreiben; „Übertragen“ sichert das neue Dokument und schreibt.
function bnBericht(b) {
  if (!b) return "";
  const s = b.summe || {};
  const liste = (arr, f) => arr && arr.length ? `<ul class="bn-liste">${arr.map(f).join("")}</ul>` : `<div class="muted klein">–</div>`;
  const nichtPl = (b.tabellen || []).flatMap(t => (t.nicht_platziert || []).map(x => `Tabelle ${t.tabelle}: ${x}`));
  return `<div class="bn-bericht ${b.modus === "uebernommen" ? "ok" : ""}">
    <div><b>${b.modus === "uebernommen" ? `✓ Übertragen am ${esc(deZeit(b.uebernommen))}` : `Prüfergebnis (${esc(deZeit(b.geprueft))}) – noch nichts geschrieben`}</b></div>
    <div class="klein">${s.zellen || 0} Zellen, ${s.felder || 0} Formularfelder, ${s.bilder || 0} Bilder übernommen · ${s.zeilen_ergaenzt || 0} Zeilen ergänzt
      · ${s.abweichungen || 0} Abweichungen (neue Vorlage behalten)${b.bewertungen ? " · Bewertungen übernommen" : ""}${b.ki ? ` · davon ${b.ki.eintraege} per ${esc(b.ki.anbieter)} zugeordnet` : ""}</div>
    ${b.sicherung ? `<div class="klein muted">Sicherung des vorherigen Stands: ${esc(b.sicherung)}</div>` : ""}
    ${(b.hinweise || []).length ? `<div class="hinweis warn"><b>Bitte prüfen</b><ul>${b.hinweise.map(h => `<li>${esc(h)}</li>`).join("")}</ul></div>` : ""}
    ${(b.aktualisiert || []).length ? `<div class="klein"><b>Aktualisiert:</b> ${b.aktualisiert.map(esc).join(" · ")}</div>` : ""}
    <details><summary>Tabellen (${(b.tabellen || []).length})</summary>
      <table class="klein"><thead><tr><th>Nr.</th><th>Tabelle</th><th>Zuordnung</th><th>Zeilen gefüllt</th><th>ergänzt</th></tr></thead><tbody>
      ${(b.tabellen || []).map(t => `<tr><td>${t.tabelle}</td><td>${esc(t.titel)}</td><td>${t.zugeordnet ? (t.ki ? "✓ (auch KI)" : "✓") : "<span class='muted'>keine im alten Dokument</span>"}</td>
        <td>${t.zeilen_gefuellt ?? ""}</td><td>${t.zeilen_ergaenzt ?? ""}</td></tr>`).join("")}</tbody></table></details>
    <details><summary>Übernommene Inhalte (${s.aenderungen || 0})</summary>${liste(b.aenderungen, x => `<li>${x.ort.startsWith("KI ·") ? `<span class="badge warn">KI</span> ` : ""}<span class="muted">${esc(x.ort.replace(/^KI · /, ""))}:</span> ${esc(x.text)}</li>`)}</details>
    <details ${s.abweichungen ? "" : ""}><summary>Abweichungen – neue Vorlage behalten (${s.abweichungen || 0})</summary>${liste(b.abweichungen, x => `<li><span class="muted">${esc(x.ort)}:</span> neu „${esc(x.neu)}“ · alt „${esc(x.alt)}“</li>`)}</details>
    ${nichtPl.length ? `<details open><summary>Nicht zugeordnete Zeilen (${nichtPl.length})</summary>${liste(nichtPl, x => `<li>${esc(x)}</li>`)}</details>` : ""}
  </div>`;
}
function deZeit(iso) {
  if (!iso) return "";
  const m = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/);
  return m ? `${m[3]}.${m[2]}.${m[1]} ${m[4]}:${m[5]}` : deDatum(iso);
}
async function tabBnetza(t) {
  const a = S.audit;
  let D;
  try { D = await api("GET", `/api/audits/${a.id}/bnetza`); } catch (e) { t.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  let KI = null;
  try { KI = await api("GET", "/api/ki"); } catch (e) { KI = null; }
  const kiZeile = zweck => {
    const z = KI && KI.zwecke[zweck];
    if (!z) return "";
    const name = z.wahl === "claude" ? "Claude (Cloud)" : z.wahl === "aus" ? "keine KI" : `lokale KI${z.modell ? " (" + z.modell + ")" : ""}`;
    return `<span class="badge ${z.wahl === "aus" ? "info" : z.bereit ? (z.wahl === "claude" ? "warn" : "ok") : "err"}" title="${esc(z.text || "")}">KI für nicht passende Inhalte: ${esc(name)}${z.wahl !== "aus" && !z.bereit ? " – nicht bereit" : ""}</span>
      <a href="#/prompts" class="klein">ändern</a>`;
  };
  S.bnWahl = S.bnWahl || {};
  t.innerHTML = `
    <div class="row"><h2 style="margin:0">BNetzA-Dokumente</h2></div>
    <p class="muted klein">Alte Dokumente (z. B. aus dem Vorjahr) je Dokument ablegen. „Prüfen“ gleicht die Tabellen mit der neuen Vorlage ab und zeigt,
      was übernommen wird – ohne etwas zu schreiben. „In neues Dokument übertragen“ sichert das neue Dokument und überträgt dann Inhalte, Zeilen und Bilder.
      Das alte Dokument bleibt unverändert. Bearbeitung (Datum, Bearbeiter) wird auf heute bzw. den Auditleiter gesetzt.</p>
    ${D.dokumente.length ? "" : `<div class="leer">In diesem Audit gibt es keine BNetzA-Dokumente (Assets 1b, Betriebsstätten 1b, 27019-Liste). Bitte unter „⚙ Dokumente verwalten“ auswählen.</div>`}
    ${D.dokumente.map(d => {
      const alte = d.alte;
      const wahl = alte.find(x => x._id === S.bnWahl[d.id]) || alte[alte.length - 1];
      return `<div class="card bn-dok" data-dok="${d.id}">
        <div class="row"><h3 style="margin:0">${esc(d.titel)}</h3><span class="muted klein">${esc(d.datei)}</span><span class="spacer"></span>
          ${d.zuruecksetzbar ? `<button class="ghost klein" data-zurueck title="Stellt das neue Dokument so her, wie es vor der ersten Übertragung war (der aktuelle Stand wird vorher gesichert)">Auf Stand vor der Übertragung zurücksetzen</button>` : ""}
          <button class="ghost klein" data-oeffnen>In Word öffnen</button></div>
        ${d.altes_format ? `<div class="hinweis warn">Das neue Dokument ist im alten Word-Format (.doc) gespeichert, obwohl es auf .docx endet – so kann nichts übertragen werden.
          <button class="klein" data-umwandeln>In .docx umwandeln</button></div>` : ""}
        ${d.bearbeitbar ? "" : `<div class="hinweis warn">Das neue Dokument ist kein .docx – bitte in Word öffnen, als .docx speichern und unter „⚙ Dokumente verwalten“ neu einlesen.</div>`}
        <div class="dropzone mn-zone" tabindex="0"><input type="file" accept=".docx,.doc,.docm,.rtf,.odt,.pdf" multiple hidden>
          <span class="dz-text">Altes Dokument hierher ziehen oder klicken (Word oder PDF)</span></div>
        ${alte.length ? `<table class="bn-alte"><tbody>${alte.map(x => `<tr>
          <td><input type="radio" name="bn-${d.id}" value="${x._id}" ${wahl && wahl._id === x._id ? "checked" : ""}></td>
          <td><a href="/api/audits/${a.id}/bnetza/alt/${x._id}/datei" download="${esc(x.name)}">${esc(x.name)}</a>
            ${x.umgewandelt ? `<span class="muted klein"> · ${x.pdf_info ? `PDF ausgewertet: ${x.pdf_info.tabellen} Tabellen, ${x.pdf_info.bilder} Bilder` : `umgewandelt mit ${esc(x.umgewandelt)}`}</span>` : ""}
            ${x.fehler ? `<div class="klein fehlertext">${esc(x.fehler)}</div>` : ""}
            ${x.falsch ? `<div class="hinweis warn klein" style="margin:4px 0 0">⚠ ${esc(x.falsch)}
              ${x.ziel ? `<button class="sekundaer klein" data-verschieben="${x._id}" data-ziel="${x.ziel.id}">Zu „${esc(x.ziel.titel)}“ verschieben</button>` : ""}</div>` : ""}</td>
          <td class="muted klein">abgelegt ${esc(deZeit(x.abgelegt))}${x.uebernommen ? `<br>übertragen ${esc(deZeit(x.uebernommen))}` : ""}</td>
          <td><button class="ghost klein" data-weg="${x._id}" title="Aus der Ablage nehmen">✕</button></td></tr>`).join("")}</tbody></table>` : ""}
        ${alte.length ? `<div class="row">
          ${d.typ === "a27019" ? `<label class="klein"><input type="checkbox" data-bew> Bewertungen (B*) aus dem alten Dokument übernehmen</label>` : ""}
          ${kiZeile(d.typ === "a27019" ? "bnetza_27019" : "bnetza_zuordnung")}
          <span class="spacer"></span>
          <button class="sekundaer" data-pruefen ${d.bearbeitbar ? "" : "disabled"}>Prüfen</button>
          <button data-uebertragen ${d.bearbeitbar ? "" : "disabled"}>In neues Dokument übertragen</button></div>
          <div data-bericht>${wahl && wahl.hat_bericht ? `<div class="muted klein">Bericht wird geladen …</div>` : ""}</div>` : ""}
      </div>`;
    }).join("")}`;
  const neu = () => tabBnetza(t);
  $$(".bn-dok", t).forEach(card => {
    const did = +card.dataset.dok, d = D.dokumente.find(x => x.id === did);
    const altId = () => { const r = $(`input[name=bn-${did}]:checked`, card); return r ? +r.value : 0; };
    const bew = () => !!($("[data-bew]", card) || {}).checked;
    ablageEinrichten($(".dropzone", card), async files => {
      toast(`${files.length} Datei(en) werden abgelegt …`);
      const r = await tryApi("POST", `/api/audits/${a.id}/bnetza/${did}/alt`, { dateien: await dateienAlsBase64(files) });
      if (r && r.abgelehnt.length) toast(`Ignoriert: ${r.abgelehnt.map(x => x.name).join(", ")} (nur Word- oder PDF-Dokumente)`, true, 6000);
      if (r && r.umgewandelt) { toast(r.umgewandelt, false, 8000); ladeDokReiter(); }
      if (r && r.neu.length) S.bnWahl[did] = r.neu[r.neu.length - 1];
      neu();
    });
    $("[data-oeffnen]", card).onclick = () => tryApi("POST", `/api/audits/${a.id}/dokumente/${did}/oeffnen`);
    if ($("[data-zurueck]", card)) $("[data-zurueck]", card).onclick = async () => {
      if (!confirm(`„${d.datei}“ auf den Stand vor der ersten Übertragung zurücksetzen?\n\nAlles, was seitdem übertragen oder in Word geändert wurde, ist dann nur noch in der Sicherung. Der aktuelle Stand wird vorher gesichert.`)) return;
      const r = await tryApi("POST", `/api/audits/${a.id}/bnetza/${did}/zuruecksetzen`);
      if (r) { toast(`Zurückgesetzt. Bisheriger Stand gesichert: ${r.sicherung}`, false, 7000); neu(); ladeDokReiter(); }
    };
    if ($("[data-umwandeln]", card)) $("[data-umwandeln]", card).onclick = () => inDocxUmwandeln(a.id, did, $("[data-umwandeln]", card), neu);
    $$("input[type=radio]", card).forEach(r => r.onchange = () => { S.bnWahl[did] = +r.value; neu(); });
    $$("[data-weg]", card).forEach(b => b.onclick = async () => {
      if (!confirm("Altes Dokument aus der Ablage nehmen? (Die Datei wird in den Ordner „entfernt“ verschoben.)")) return;
      await tryApi("POST", `/api/audits/${a.id}/bnetza/alt/${b.dataset.weg}/entfernen`); neu();
    });
    $$("[data-verschieben]", card).forEach(b => b.onclick = async () => {
      const r = await tryApi("POST", `/api/audits/${a.id}/bnetza/alt/${b.dataset.verschieben}/verschieben`, { dok: +b.dataset.ziel });
      if (r) { S.bnWahl[+b.dataset.ziel] = +b.dataset.verschieben; toast("Verschoben."); neu(); }
    });
    const ziel = $("[data-bericht]", card);
    const zeige = b => { if (ziel) ziel.innerHTML = bnBericht(b); };
    const p = $("[data-pruefen]", card), u = $("[data-uebertragen]", card);
    const gewaehlt = () => d.alte.find(x => x._id === altId()) || {};
    // falsch abgelegt: erst nachfragen, dann mit „trotzdem“ senden
    const trotzdem = () => { const w = gewaehlt(); return !w.falsch || confirm(`${w.falsch}\n\nTrotzdem fortfahren?`); };
    const kiHinweis = () => { const z = KI && KI.zwecke[d.typ === "a27019" ? "bnetza_27019" : "bnetza_zuordnung"]; return z && z.bereit ? `<div class="muted klein">Prüfe … (die KI kann bei großen Dokumenten einige Minuten brauchen)</div>` : `<div class="muted klein">Prüfe …</div>`; };
    if (p) p.onclick = async () => {
      if (!trotzdem()) return;
      p.disabled = true; ziel.innerHTML = kiHinweis();
      try { zeige(await apiJob("POST", `/api/audits/${a.id}/bnetza/${did}/pruefen`, { alt: altId(), bewertungen: bew(), trotzdem: true }, `BNetzA prüfen: ${reiterName(d.datei)}`, `bnetza-${did}`)); }
      catch (e) { ziel.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; }
      finally { p.disabled = false; }
    };
    if (u) u.onclick = async () => {
      if (!trotzdem()) return;
      if (!confirm(`Inhalte aus dem alten Dokument in „${d.datei}“ übertragen?\n\nDas neue Dokument wird vorher gesichert. Bitte das Dokument in Word schließen.`)) return;
      u.disabled = true; ziel.innerHTML = kiHinweis().replace("Prüfe", "Übertrage");
      try {
        const b = await apiJob("POST", `/api/audits/${a.id}/bnetza/${did}/uebernehmen`, { alt: altId(), bewertungen: bew(), trotzdem: true }, `BNetzA übertragen: ${reiterName(d.datei)}`, `bnetza-${did}`);
        zeige(b); toast("Übertragen – bitte das Dokument in Word prüfen."); ladeDokReiter();
      } catch (e) { ziel.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; }
      finally { u.disabled = false; }
    };
    // letzten Bericht des gewählten alten Dokuments anzeigen
    const w = d.alte.find(x => x._id === altId());
    if (w && w.hat_bericht) api("GET", `/api/audits/${a.id}/bnetza/alt/${w._id}/bericht`).then(zeige).catch(() => { if (ziel) ziel.innerHTML = ""; });
  });
}

/* ---------------------------------------------------------------- Arbeitsblatt Meine Notizen */
// Eigene Auditnotizen je Session, eingesehene Dokumente, Screenshots und Transkripte; mögliche Feststellungen rechts.
// Alles bleibt lokal (Datenordner der App). KI-Auswertung nur, wenn in den Einstellungen ein Anbieter gewählt ist.
/* ---------------------------------------------------------------- Arbeitsblatt Auditzusammenfassung */
// Freitextstellen der Dokumente (Firmenprofil, Zusammenfassung …) mit KI-Entwurf, offene Stellen, Workflow-Doku (PDF).
async function tabZusammenfassung(t) {
  const a = S.audit;
  let D, KI = null;
  try { D = await api("GET", `/api/audits/${a.id}/zusammenfassung`); } catch (e) { t.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  try { KI = await api("GET", "/api/ki"); } catch (e) { KI = null; }
  const kiName = z => { const s = KI && KI.zwecke && KI.zwecke[z]; if (!s) return ""; if (s.wahl === "aus") return "keine KI gewählt";
    return s.wahl === "claude" ? "Claude (Cloud)" : `lokale KI${s.modell ? " (" + s.modell + ")" : ""}${s.bereit ? "" : " – nicht bereit"}`; };
  const wf = D.workflow;
  t.innerHTML = `
    <div class="row"><h2 style="margin:0">Auditzusammenfassung</h2><span class="spacer"></span>
      <button type="button" id="wf-start">Workflow-Doku erzeugen</button></div>
    <p class="muted klein">Workflow-Doku: alle ${wf.dokumente.length} Dokumente als PDF in den Ordner <b>${esc(wf.ordner)}</b> im Auditordner
      – ohne Freigabeprotokolle${wf.ausgelassen.length ? ` (${esc(wf.ausgelassen.map(x => kurzName(x)).join(", "))})` : ""}.
      ${wf.uebernahme ? `<b>${wf.uebernahme}</b> davon liegen schon als PDF in „${esc(wf.unterschrieben_ordner)}“ und werden unverändert übernommen (keine neue PDF, Unterschriften bleiben erhalten).` : ""}</p>
    <div id="wf-status"></div>
    <div class="zf-layout">
      <div>
        ${D.stellen.length ? D.stellen.map((s, i) => `
        <div class="card zf-stelle" data-i="${i}">
          <div class="row"><b>${esc(s.titel)}</b><span class="muted klein">${esc(kurzName(s.datei))}</span><span class="spacer"></span>
            <span data-badge>${s.leer ? `<span class="badge warn">noch leer</span>` : `<span class="badge ok">ausgefüllt</span>`}</span></div>
          ${s.hinweis ? `<details class="muted klein"><summary>Ausfüllhinweise der Vorlage</summary><div style="white-space:pre-line">${esc(s.hinweis)}</div></details>` : ""}
          ${s.komplex ? `<div class="hinweis warn klein">In dieser Stelle stehen Tabellen oder Bilder – Bearbeiten bitte direkt in Word. Der Text unten ist nur zur Ansicht.</div>` : ""}
          <div data-vorschlag></div>
          <textarea rows="9" data-text ${s.komplex ? "readonly" : ""} placeholder="Stichpunkte oder fertigen Text eingeben – „✨ Mit KI formulieren“ macht daraus einen Entwurf.">${esc(s.text)}</textarea>
          <div class="row" style="margin-top:6px">
            <button type="button" class="sekundaer" data-ki ${s.komplex ? "disabled" : ""}>✨ Mit KI formulieren</button>
            <span class="badge" title="KI für diesen Einsatzfall – auf der Seite „Prompts“ änderbar">${esc(kiName(s.zweck))}</span>
            <a href="#/prompts" class="klein">Prompt/KI ändern</a><span class="spacer"></span>
            <span class="muted klein" data-info></span>
            <button type="button" class="sekundaer" data-speichern ${s.komplex ? "disabled" : ""} title="Wird auch automatisch übernommen">Jetzt übernehmen</button></div>
        </div>`).join("") : `<div class="card muted">In den Dokumenten dieses Audits wurden keine Stellen für Zusammenfassungen gefunden
          (gesucht werden freie Textbereiche mit Ausfüllhinweisen, z. B. „Firmenprofil“ und „Zusammenfassung“ im Auditbericht).</div>`}
      </div>
      <aside class="zf-seite"><div class="card zf-dash" id="zf-dash"><h3 style="margin:0">Abdeckung der Punkte</h3><div class="muted klein">wird ermittelt …</div></div>
      <div class="card zf-offen"><div class="zf-offen-kopf"><h3>Offene Stellen</h3><span class="badge" id="zf-offen-zahl">…</span></div>
        <div id="zf-offen" class="muted">wird ermittelt …</div></div></aside>
    </div>`;
  $$(".zf-stelle", t).forEach(card => {
    const s = D.stellen[+card.dataset.i], ta = $("[data-text]", card), info = $("[data-info]", card);
    // Ben (14.12.2026): Text fließt automatisch ins Dokument (kurz nach dem Tippen bzw. sofort nach dem KI-Entwurf).
    // Die erste Speicherung je Seitenaufruf legt eine Sicherung an; geändert wird nur, wenn der Stand im Dokument noch passt.
    let tm = null, kette = Promise.resolve(), gesichert = false;
    const uebernehmen = () => (kette = kette.then(async () => {
      clearTimeout(tm); tm = null;
      if (s.komplex || ta.value.trim() === s.text.trim()) return;
      info.textContent = "wird ins Dokument übernommen …";
      try {
        const r = await api("PUT", `/api/audits/${a.id}/zusammenfassung/${s.dok}/${s.nr}`, { text: ta.value, stand: s.stand, sicherung: !gesichert });
        gesichert = gesichert || !!r.sicherung;
        s.text = ta.value.trim(); s.stand = r.stand; s.leer = !s.text;
        $("[data-badge]", card).innerHTML = s.leer ? `<span class="badge warn">noch leer</span>` : `<span class="badge ok">im Dokument</span>`;
        info.textContent = ta.value.trim() === s.text ? `im Dokument gespeichert ${new Date().toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })}` : "nicht übernommen";
        ladeOffen(); ladeDash();
      } catch (err) { info.textContent = "nicht übernommen"; toast(err.message, true, 10000); }
    }));
    card._uebernehmen = () => (tm || ta.value.trim() !== s.text.trim()) ? uebernehmen() : Promise.resolve();
    let etm = null;
    const entwurfSichern = () => { clearTimeout(etm); etm = setTimeout(() =>
      api("PUT", `/api/audits/${a.id}/zusammenfassung/${s.dok}/${s.nr}/entwurf`, { text: ta.value }).catch(e => toast("Entwurf nicht gesichert: " + e.message, true, 8000)), 400); };
    if (s.entwurf) {   // gesicherter Text, der noch nicht im Dokument steht → wieder anzeigen und übernehmen
      ta.value = s.entwurf;
      info.textContent = `gesicherter Entwurf vom ${deZeit(s.entwurf_zeit)} – wird ins Dokument übernommen …`;
      setTimeout(uebernehmen, 300);
    }
    ta.oninput = () => {
      info.textContent = ta.value.trim() !== s.text.trim() ? "wird gleich übernommen …" : "";
      entwurfSichern();
      clearTimeout(tm); tm = setTimeout(uebernehmen, 1500);
    };
    ta.onblur = () => { if (tm) uebernehmen(); };
    $("[data-ki]", card).onclick = async e => {
      const b = e.target, alt = b.textContent;
      b.disabled = true; b.textContent = "KI schreibt … (kann etwas dauern)";
      try {
        const r = await apiJob("POST", `/api/audits/${a.id}/zusammenfassung/${s.dok}/${s.nr}/ki`, { text: ta.value }, `${s.titel} mit KI formulieren`, `zf-ki-${s.dok}-${s.nr}`);
        ta.value = r.text;
        await uebernehmen();
        if (ta.value.trim() === s.text) info.textContent = "KI-Entwurf im Dokument – bitte prüfen, Änderungen werden übernommen";
      } catch (err) { toast(err.message, true, 9000); }
      finally { b.disabled = false; b.textContent = alt; }
    };
    $("[data-speichern]", card).onclick = async e => {
      const b = e.target;
      b.disabled = true;
      try { await uebernehmen(); } finally { b.disabled = false; }
    };
  });
  async function ladeOffen() {
    const box = $("#zf-offen", t);
    if (!box) return;
    let o;
    try { o = await api("GET", `/api/audits/${a.id}/zusammenfassung/offen`); } catch (e) { box.textContent = e.message; return; }
    const teile = [];
    const summe = o.texte.length + o.dokumente.reduce((n, d) => n + (d.gesamt - d.gefuellt), 0) + (o.pruefungen || 0);
    const zahl = $("#zf-offen-zahl", t);
    if (zahl) { zahl.textContent = summe ? `${summe} offen` : "fertig"; zahl.className = "badge " + (summe ? "warn" : "ok"); }
    if (o.pruefungen) teile.push(`<div class="hinweis warn">${o.pruefungen} Abweichung(en) zwischen Word und App warten auf Entscheidung – <a href="#/audit/${a.id}/dokumente">prüfen</a></div>`);
    if (o.texte.length) teile.push(`<div class="zf-offen-titel">Texte</div>${o.texte.map(x => `<a href="#" class="zf-offen-text" data-zfziel="${esc(x.titel)}">
        <span>✎ ${esc(x.titel)}</span><span class="muted klein">${esc(kurzName(x.datei))}</span></a>`).join("")}`);
    if (o.dokumente.length) teile.push(`<div class="zf-offen-titel">Leere Felder je Dokument</div>` + o.dokumente.map(d => {
      const proz = d.gesamt ? Math.round(100 * d.gefuellt / d.gesamt) : 100;
      return `<details class="zf-offen-dok"><summary><a href="#/audit/${a.id}/dok-${d.id}">${esc(reiterName(d.datei))}</a>
          <span class="badge warn">${d.gesamt - d.gefuellt}</span>
          <span class="zf-balken" title="${d.gefuellt} von ${d.gesamt} Feldern ausgefüllt"><i style="width:${proz}%"></i></span></summary>
        <ul>${d.leer.slice(0, 40).map(f => `<li>${esc(f.label)}${f.abschnitt ? ` <span class="muted">– ${esc(f.abschnitt)}</span>` : ""}</li>`).join("")}${d.leer.length > 40 ? `<li class="muted">… und ${d.leer.length - 40} weitere</li>` : ""}</ul></details>`;
    }).join(""));
    box.classList.remove("muted");
    box.innerHTML = teile.length ? teile.join("") : `<span class="badge ok">Alles ausgefüllt</span>`;
    $$("[data-zfziel]", box).forEach(l => l.onclick = e => {
      e.preventDefault();
      const ziel = [...$$(".zf-stelle", t)].find(el => ($(".row b", el) || {}).textContent === l.dataset.zfziel);
      if (ziel) { ziel.scrollIntoView({ behavior: "smooth", block: "start" }); const ta = $("textarea", ziel); if (ta) ta.focus({ preventScroll: true }); }
    });
  }
  // Dashboard: Abdeckung der Punkte aus den Ausfüllhinweisen; Zusammenfassung wächst mit den Notizen (Ben, 14.12.2026)
  let dashTm = null;
  async function ladeDash() {
    const box = $("#zf-dash", t);
    if (!box || !document.body.contains(box)) return;
    let d;
    try { d = await api("GET", `/api/audits/${a.id}/zusammenfassung/dashboard`); } catch (e) { return; }
    const sym = { ok: ["✓", "ok", "im Text"], erkannt: ["≈", "ok", "im Text erkannt (Stichworte)"], fehlt: ["✗", "err", "fehlt noch"],
      na: ["n.A.", "", "von dir auf n.A. gesetzt"], entfaellt: ["–", "", "entfällt"], optional: ["○", "", "nur bei Bedarf"],
      vorgabe: ["◐", "ok", "Vorgabetext – im Material steht dazu (noch) wenig"] };
    const pktKnopf = p => p.status === "entfaellt"
      ? (p.id ? `<button type="button" class="klein ghost" data-zferzw="${p.nr}" data-an="1" title="Baustein trotzdem verwenden">einbeziehen</button>` : "")
      : p.erzwungen ? `<button type="button" class="klein ghost" data-zferzw="${p.nr}" data-an="0" title="wieder automatisch entscheiden">↺</button>`
      : `<button type="button" class="klein ghost" data-zfna="${p.nr}" data-na="${p.status === "na" ? 0 : 1}" title="${p.status === "na" ? "wieder berücksichtigen" : "trifft nicht zu (n.A.)"}">${p.status === "na" ? "↺" : "n.A."}</button>`;
    const pktListe = pk => { let g = null; return pk.map(p => { const [z, c, t2] = sym[p.status] || ["?", "", ""];
      const kopf = p.gruppe && p.gruppe !== g ? `<li class="zf-gruppe">${esc(g = p.gruppe)}</li>` : "";
      return kopf + `<li class="st-${p.status}" title="${esc(t2 + (p.grund ? " – " + p.grund : ""))}"><span class="zf-sym ${c}">${z}</span><span class="zf-ptext">${esc(p.punkt)}</span>${pktKnopf(p)}</li>`; }).join(""); };
    box.innerHTML = `<div class="row"><h3 style="margin:0">Abdeckung der Punkte</h3><span class="spacer"></span>
        <button type="button" class="klein sekundaer" id="zf-akt" ${d.laeuft ? "disabled" : ""} title="Zusammenfassung jetzt aus Notizen, Transkripten und Feststellungen neu erzeugen">${d.laeuft ? "aktualisiert …" : "↻ Aktualisieren"}</button></div>
      ${d.stellen.filter(x => x.punkte.length).map(x => `<div class="zf-dash-stelle" data-dok="${x.dok}" data-nr="${x.nr}">
        <div class="row" style="gap:6px;margin-top:8px"><b>${esc(x.titel)}</b><span class="spacer"></span>
          <span class="badge ${x.offen ? "err" : "ok"}">${x.offen ? x.offen + " fehlt" : "vollständig"}</span></div>
        ${x.wachsend ? `<div class="muted klein">wächst mit deinen Notizen${x.zeit ? ` · zuletzt ${esc(deZeit(x.zeit))}` : ""}${x.aktuell ? "" : " · neue Notizen – wird aktualisiert"}</div>` : ""}
        ${x.fehler ? `<div class="hinweis warn klein">${esc(x.fehler)}</div>` : ""}
        ${x.punkte.some(p => p.id) ? `<div class="muted klein">Je Textbaustein ein Absatz · ✓ individualisiert · ◐ Vorgabetext · <a href="#/einstellungen">Bausteine bearbeiten</a></div>` : ""}
        <ul class="zf-punkte">${pktListe(x.punkte)}</ul></div>`).join("")
        || `<p class="muted klein">Die Textstellen haben keine Ausfüllhinweise mit Punkten.</p>`}`;
    $$("[data-zferzw]", box).forEach(b => b.onclick = async () => {
      const st = b.closest(".zf-dash-stelle");
      await tryApi("PUT", `/api/audits/${a.id}/zusammenfassung/${st.dataset.dok}/${st.dataset.nr}/na`, { punkt: +b.dataset.zferzw, erzwingen: b.dataset.an === "1" });
      ladeDash();
    });
    $$("[data-zfna]", box).forEach(b => b.onclick = async () => {
      const st = b.closest(".zf-dash-stelle");
      await tryApi("PUT", `/api/audits/${a.id}/zusammenfassung/${st.dataset.dok}/${st.dataset.nr}/na`, { punkt: +b.dataset.zfna, na: b.dataset.na === "1" });
      ladeDash();
    });
    const akt = $("#zf-akt", box);
    if (akt) akt.onclick = async () => { akt.disabled = true; await tryApi("POST", `/api/audits/${a.id}/zusammenfassung/aktualisieren`, {}); setTimeout(ladeDash, 800); };
    // Vorschlag (neue Fassung, weil du den Text geändert hast) in der Textstelle anzeigen
    d.stellen.forEach(x => {
      const card = $$(".zf-stelle", t).find(c => { const s0 = D.stellen[+c.dataset.i]; return s0.dok === x.dok && s0.nr === x.nr; });
      const v = card && $("[data-vorschlag]", card);
      if (!v) return;
      v.innerHTML = x.vorschlag ? `<div class="hinweis info klein zf-vorschlag"><b>Neue Fassung aus deinen Notizen</b> – du hattest den Text selbst geändert, deshalb nicht automatisch übernommen.
          <details><summary>ansehen</summary><div style="white-space:pre-line;margin-top:4px">${esc(x.vorschlag)}</div></details>
          <div class="row" style="margin-top:4px"><button type="button" class="klein" data-vuebern="1">Übernehmen</button><button type="button" class="klein ghost" data-vuebern="0">Verwerfen</button></div></div>` : "";
      $$("[data-vuebern]", v).forEach(b => b.onclick = async () => {
        const r = await tryApi("POST", `/api/audits/${a.id}/zusammenfassung/${x.dok}/${x.nr}/vorschlag`, { uebernehmen: b.dataset.vuebern === "1" });
        if (r) tabZusammenfassung(t);
      });
    });
    clearTimeout(dashTm);
    if (d.laeuft) dashTm = setTimeout(async () => {
      if (!document.body.contains(box)) return;
      const st = await api("GET", `/api/audits/${a.id}/zusammenfassung/dashboard`).catch(() => null);
      if (st && !st.laeuft) tabZusammenfassung(t); else ladeDash();
    }, 4000);
  }
  ladeOffen(); ladeDash();
  $("#wf-start", t).onclick = () => workflowStarten(a.id, "", $("#wf-start", t), $("#wf-status", t));
}

/* ---------------------------------------------------------------- Digitale Unterschriften (Ben, 14.12.2026) */
// Je Dokument eine eigene PDF in „unterschriebene Dokumente“; vorhandene PDFs (evtl. unterschrieben) werden nie ungefragt ersetzt.
const DSIG_FARBE = { grau: "grau", gruen: "ok", orange: "orange", rot: "err" };
async function tabUnterschriften(t) {
  const a = S.audit, aid = a.id, schl = `dsig-${aid}`;
  let D;
  try { D = await api("GET", `/api/audits/${aid}/unterschriften`); } catch (e) { t.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  const zeit = x => x ? new Date(x).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" }) : "–";
  const u = D.uebersicht;
  t.innerHTML = `<div class="row"><h2 style="margin:0">Digitale Unterschriften</h2><span class="spacer"></span>
      <button class="ghost" id="ds-ordner" title="Ordner „${esc(D.ordner)}“ im Auditordner öffnen (wird bei Bedarf angelegt)">📂 Ordner „${esc(D.ordner)}“ öffnen</button>
      <button class="sekundaer" id="ds-neu">↻ Dokumentenliste aktualisieren</button></div>
    <p class="muted klein">Je ausgewähltem Dokument entsteht eine eigene PDF im Ordner <b>${esc(D.ordner)}</b> im Auditordner (gleicher Dateiname, Endung .pdf). Dort kannst du sie digital unterschreiben (lassen).
      Vorhandene PDFs werden nie ungefragt ersetzt und bei der Workflow-Doku unverändert übernommen. Der Status richtet sich nach dem tatsächlichen Ordnerinhalt.</p>
    <div class="ds-kacheln"><div><b>${u.gesamt}</b><span>Dokumente insgesamt</span></div><div><b id="ds-n-ausw">${u.ausgewaehlt}</b><span>ausgewählt</span></div>
      <div><b>${u.vorhanden}</b><span>PDF-Dateien vorhanden</span></div><div><b>${u.fehlend}</b><span>noch zu erzeugen</span></div></div>
    <div class="row" style="gap:8px;margin:10px 0"><button id="ds-erzeugen">Ausgewählte PDFs erzeugen</button>
      <button class="ghost" id="ds-alle">Alle auswählen</button><button class="ghost" id="ds-keine">Auswahl aufheben</button>
      <span class="spacer"></span><span class="muted klein">${D.dienst.verbunden ? `Adobe Acrobat Sign verbunden (${esc(D.dienst.konto)})` : "Adobe Acrobat Sign nicht verbunden"}</span></div>
    <div id="ds-adobe"></div>
    <div id="ds-fortschritt"></div>
    <div class="card"><table class="ds-tab"><thead><tr><th></th><th>Dokument</th><th>Dateiname</th><th>Format</th><th>PDF-Status</th><th>Letzte Änderung</th><th>Aktionen</th></tr></thead><tbody>
      ${D.dokumente.map(d => `<tr data-ds="${esc(d.datei)}"><td><input type="checkbox" data-dsw ${d.ausgewaehlt ? "checked" : ""}></td>
        <td>${esc(d.bezeichnung)}${d.workflow ? "" : ` <span class="muted klein" title="Nicht Teil der Workflow-Doku">(PDF im Auditordner)</span>`}</td>
        <td class="klein">${esc(d.datei)}</td><td>${esc(d.format)}</td>
        <td><span class="badge ${DSIG_FARBE[d.status]}" title="${esc(d.hinweis || d.status_text)}">● ${esc(d.status_text)}</span>
          ${d.pdf_datei ? `<div class="muted klein">${esc(d.pdf_datei)} · ${zeit(d.pdf_geaendert)}${d.signatur ? ` · <span title="In der Datei steht ein Signaturfeld mit signierten Bytebereichen. Die Gültigkeit der Signatur wurde nicht geprüft.">Signatur enthalten (Gültigkeit nicht geprüft)</span>` : ""}</div>` : ""}
          ${d.status === "rot" && d.hinweis ? `<div class="klein" style="color:var(--rot)">${esc(d.hinweis)}</div>` : ""}
          ${d.adobe ? adobeZeile(d.adobe, zeit) : ""}</td>
        <td class="klein">${zeit(d.geaendert)}</td>
        <td style="white-space:nowrap"><button class="klein ghost" data-dsoff="0">Dokument öffnen</button>${d.pdf_datei ? `<button class="klein ghost" data-dsoff="1">PDF öffnen</button>` : ""}
          ${d.adobe && !d.adobe.abgeschlossen ? `<br><button class="klein ghost" data-dsad="erinnern" title="Adobe Sign erinnert alle, die gerade unterschreiben müssen">🔔 Erinnern</button><button class="klein ghost" data-dsad="abbrechen">Abbrechen</button>` : ""}</td></tr>`).join("")
      || `<tr><td colspan="7" class="muted">Keine Dokumente im Auditordner.</td></tr>`}</tbody></table></div>`;
  const auswahl = () => $$("tr[data-ds]", t).filter(tr => $("[data-dsw]", tr).checked).map(tr => tr.dataset.ds);
  const merken = async () => { $("#ds-n-ausw", t).textContent = auswahl().length; await tryApi("PUT", `/api/audits/${aid}/unterschriften/auswahl`, { auswahl: auswahl() }); };
  $$("[data-dsw]", t).forEach(c => c.onchange = merken);
  $("#ds-alle", t).onclick = () => { $$("[data-dsw]", t).forEach(c => c.checked = true); merken(); };
  $("#ds-keine", t).onclick = () => { $$("[data-dsw]", t).forEach(c => c.checked = false); merken(); };
  $("#ds-neu", t).onclick = () => tabUnterschriften(t);
  $("#ds-ordner", t).onclick = () => tryApi("POST", `/api/audits/${aid}/unterschriften/ordner-oeffnen`);
  $$("[data-dsoff]", t).forEach(b => b.onclick = () => tryApi("POST", `/api/audits/${aid}/unterschriften/oeffnen`, { datei: b.closest("tr").dataset.ds, pdf: b.dataset.dsoff === "1" }));
  // Fortschritt im Reiter (Hintergrundaufgabe läuft weiter, auch wenn der Reiter verlassen wird)
  const fbox = $("#ds-fortschritt", t);
  const zeigeFortschritt = async () => {
    if (!document.body.contains(fbox)) return;
    const j = Object.values(JOBS.bekannt).find(x => x.schluessel === schl && x.status === "laeuft");
    if (!j) { fbox.innerHTML = ""; return; }
    let l; try { l = await api("GET", "/api/jobs"); } catch (e) { l = []; }
    const x = l.find(y => y.id === j.id) || j;
    fbox.innerHTML = `<div class="card klein"><b>PDFs werden erzeugt …</b> <span class="muted">${esc(x.fortschritt || "")}</span>
      <div class="fortschritt"><div style="width:${Math.round(100 * (x.anteil || 0))}%"></div></div></div>`;
    setTimeout(zeigeFortschritt, 1000);
  };
  zeigeFortschritt();
  const frage = (v, rest) => new Promise(res => {
    const dlg = $("#modal"), form = $("#modal-form");
    form.innerHTML = `<h2 style="margin-top:0">PDF bereits vorhanden: ${esc(v.pdf)}</h2>
      <p class="muted klein">${esc(v.datei)}${v.signatur ? " – enthält ein Signaturfeld (Gültigkeit nicht geprüft)" : ""}</p>
      <p>Für dieses Dokument existiert bereits eine PDF-Datei. Diese kann bereits digitale Unterschriften enthalten. Bei einer erneuten Erstellung gehen vorhandene Unterschriften verloren. Möchten Sie die Datei wirklich ersetzen?</p>
      ${rest ? `<label class="row klein" style="gap:6px"><input type="checkbox" id="ds-fuer-alle"> für die übrigen ${rest} vorhandenen PDF(s) genauso entscheiden</label>` : ""}
      <p class="muted klein">Beim Ersetzen wird die bisherige Datei vorher unter .auditmanager/sicherungen gesichert.</p>
      <div class="row" style="gap:8px"><span class="spacer"></span><button value="abbrechen" class="ghost">Abbrechen</button>
        <button value="neu" class="sekundaer">PDF neu erzeugen</button><button value="behalten" autofocus>Vorhandene Datei beibehalten</button></div>`;
    dlg.returnValue = "";
    dlg.onclose = () => res({ wahl: dlg.returnValue || "abbrechen", alle: !!(form.querySelector("#ds-fuer-alle") || {}).checked });
    dlg.showModal();
  });
  $("#ds-erzeugen", t).onclick = async () => {
    const aw = auswahl();
    if (!aw.length) return toast("Bitte zuerst Dokumente auswählen.", true);
    if (jobLaeuft(schl)) return toast("Die PDFs werden bereits erzeugt.");
    const p = await tryApi("POST", `/api/audits/${aid}/unterschriften/pruefen`, { auswahl: aw });
    if (!p) return;
    const ersetzen = [];
    for (let i = 0; i < p.vorhanden.length; i++) {
      const f = await frage(p.vorhanden[i], p.vorhanden.length - i - 1);
      if (f.wahl === "abbrechen") return toast("Abgebrochen – nichts erzeugt.");
      const neu = f.wahl === "neu";
      if (neu) ersetzen.push(p.vorhanden[i].datei);
      if (f.alle) { if (neu) p.vorhanden.slice(i + 1).forEach(x => ersetzen.push(x.datei)); break; }
    }
    const b = $("#ds-erzeugen", t); b.disabled = true;
    const lauf = apiJob("POST", `/api/audits/${aid}/unterschriften/erzeugen`, { auswahl: aw, ersetzen }, "PDFs für digitale Unterschriften", schl);
    setTimeout(zeigeFortschritt, 300);
    try {
      const r = await lauf;
      const neu = r.erzeugt.length + r.kopiert.length;
      toast(`PDFs: ${neu} neu${r.ersetzt.length ? `, ${r.ersetzt.length} ersetzt` : ""}${r.beibehalten.length ? `, ${r.beibehalten.length} vorhandene beibehalten` : ""}${r.fehler.length ? `, ${r.fehler.length} Fehler: ${r.fehler.map(f => kurzName(f.datei)).join(", ")}` : ""}.`, !!r.fehler.length, 9000);
    } catch (e) { toast(e.message, true, 9000); }
    if (S.audit && S.audit.id === aid && S.tab === "unterschriften") tabUnterschriften($("#tab"));
  };
  adobeBereich(t, D, aid, auswahl, zeigeFortschritt);
}

function adobeZeile(x, zeit) {
  const pers = (x.personen || []).map(p => `${esc(p.email)}: ${esc(ADOBE_PERSON[p.status] || (p.status || "").toLowerCase().replace(/_/g, " "))}`).join(" · ");
  return `<div class="klein" style="margin-top:3px"><span class="badge ${x.unterschrieben ? "ok" : x.abgeschlossen ? "grau" : "info"}">Adobe Sign: ${esc(x.text || x.status)}</span>
    <span class="muted">gesendet ${zeit(x.gesendet)}${x.geladen ? ` · unterschriebene PDF abgelegt ${zeit(x.geladen)}` : ""}${x.erinnert ? ` · erinnert ${zeit(x.erinnert)}` : ""}</span>
    ${pers ? `<div class="muted">${pers}</div>` : ""}${x.fehler ? `<div style="color:var(--rot)">${esc(x.fehler)}</div>` : ""}</div>`;
}
const ADOBE_ABGEFRAGT = {};
const ADOBE_PERSON = { WAITING_FOR_MY_SIGNATURE: "muss unterschreiben", WAITING_FOR_MY_APPROVAL: "muss genehmigen", COMPLETED: "unterschrieben",
  NOT_YET_VISIBLE: "noch nicht an der Reihe", WAITING_FOR_OTHERS: "wartet auf andere", CANCELLED: "abgebrochen", EXPIRED: "abgelaufen" };

async function adobeBereich(t, D, aid, auswahl, zeigeFortschritt) {
  const box = $("#ds-adobe", t);
  if (!box) return;
  let A;
  try { A = await api("GET", `/api/audits/${aid}/unterschriften/adobe`); } catch (e) { box.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  const neuLaden = () => { if (S.audit && S.audit.id === aid && S.tab === "unterschriften") tabUnterschriften($("#tab")); };
  if (!A.verbunden) {
    box.innerHTML = `<details class="card klein"><summary><b>Adobe Acrobat Sign verbinden</b> <span class="muted">– Versand zur Unterschrift, Status, Erinnerungen und Ablage der unterschriebenen PDFs direkt aus der App</span></summary>
      <p>Benötigt wird ein Acrobat-Sign-Konto <b>mit API-Zugang</b> (Acrobat Sign Solutions/Enterprise oder ein kostenloses Entwicklerkonto zum Testen).
        Acrobat Pro allein enthält in der Regel keinen API-Zugang – die Verbindungsprüfung zeigt das sofort.</p>
      <ol><li>In Acrobat Sign anmelden → <i>Konto</i> → <i>Acrobat Sign API</i> → <i>API-Informationen</i> → <i>Integrationsschlüssel</i>.</li>
        <li>Neuen Schlüssel „Auditmanager“ mit den Berechtigungen <code>user_read</code>, <code>agreement_read</code>, <code>agreement_write</code>, <code>agreement_send</code> anlegen, kopieren.</li>
        <li>Hier einfügen. Der Schlüssel bleibt nur auf diesem Mac (Datenordner, nur für dich lesbar).</li></ol>
      <div class="row" style="gap:8px"><input type="password" id="ds-key" placeholder="Integrationsschlüssel" style="flex:1" autocomplete="off"><button id="ds-verbinden">Verbinden und prüfen</button></div></details>`;
    $("#ds-verbinden", box).onclick = async () => {
      const k = $("#ds-key", box).value.trim();
      if (!k) return toast("Bitte den Integrationsschlüssel einfügen.", true);
      const r = await tryApi("PUT", "/api/adobe-sign", { schluessel: k });
      if (r && r.verbunden) { toast(`Adobe Acrobat Sign verbunden: ${r.konto}`); neuLaden(); }
    };
    return;
  }
  const empf = (A.empfaenger || []).map(e => ({ ...e }));
  const zeichne = () => {
    box.innerHTML = `<div class="card klein"><div class="row"><b>Adobe Acrobat Sign</b> <span class="muted">verbunden als ${esc(A.name || "")} ${esc(A.konto)}</span><span class="spacer"></span>
        <button class="ghost klein" id="ds-status">↻ Status abrufen</button><button class="ghost klein" id="ds-trennen">Verbindung trennen</button></div>
      <table style="margin-top:6px"><thead><tr><th>Reihenfolge</th><th>Name</th><th>E-Mail</th><th>Rolle</th><th></th></tr></thead><tbody>
        ${empf.map((e, i) => `<tr data-em="${i}"><td>${i + 1}</td><td><input data-ef="name" value="${esc(e.name || "")}"></td><td><input data-ef="email" type="email" value="${esc(e.email || "")}"></td>
          <td><input data-ef="rolle" value="${esc(e.rolle || "")}"></td><td style="white-space:nowrap">${i ? `<button class="ghost klein" data-eauf="${i}" title="nach oben">↑</button>` : ""}<button class="ghost klein" data-eweg="${i}">✕</button></td></tr>`).join("")
          || `<tr><td colspan="5" class="muted">Keine Empfänger.</td></tr>`}</tbody></table>
      <div class="row" style="gap:8px;margin-top:6px"><button class="ghost klein" id="ds-eplus">+ Empfänger</button><button class="ghost klein" id="ds-evorschlag" title="Ansprechpartner und Auditteam aus den Stammdaten">Aus Stammdaten übernehmen</button>
        <label class="row" style="gap:4px"><input type="checkbox" id="ds-nacheinander" ${A.nacheinander !== false ? "checked" : ""}> nacheinander unterschreiben (Reihenfolge wie oben)</label></div>
      <label style="display:block;margin-top:6px">Nachricht an die Empfänger (optional)<textarea id="ds-nachricht" rows="2">${esc(A.nachricht || "")}</textarea></label>
      <div class="row" style="margin-top:6px"><button id="ds-senden">✍ Ausgewählte zur Unterschrift senden</button>
        <span class="muted" style="margin-left:8px">Fehlende PDFs werden vorher erzeugt. Unterschriebene PDFs legt die App automatisch in „${esc(D.ordner)}“ ab (Abfrage alle 10 Minuten und beim Öffnen dieses Reiters).</span></div></div>`;
    $$("[data-em]", box).forEach(tr => $$("[data-ef]", tr).forEach(inp => inp.oninput = () => { empf[+tr.dataset.em][inp.dataset.ef] = inp.value; }));
    $$("[data-eweg]", box).forEach(b => b.onclick = () => { empf.splice(+b.dataset.eweg, 1); zeichne(); });
    $$("[data-eauf]", box).forEach(b => b.onclick = () => { const i = +b.dataset.eauf; [empf[i - 1], empf[i]] = [empf[i], empf[i - 1]]; zeichne(); });
    $("#ds-eplus", box).onclick = () => { empf.push({ name: "", email: "", rolle: "" }); zeichne(); };
    $("#ds-evorschlag", box).onclick = () => { empf.splice(0, empf.length, ...(A.vorschlag || []).map(e => ({ ...e }))); zeichne(); };
    $("#ds-trennen", box).onclick = async () => { if (await tryApi("PUT", "/api/adobe-sign", { trennen: true })) { toast("Verbindung zu Adobe Sign getrennt."); neuLaden(); } };
    $("#ds-status", box).onclick = () => aktualisieren(true);
    $("#ds-senden", box).onclick = senden;
  };
  const aktualisieren = async (laut) => {
    if (jobLaeuft(`dsa-${aid}`)) return;
    try {
      const r = await apiJob("POST", `/api/audits/${aid}/unterschriften/aktualisieren`, {}, "Adobe Sign: Status abrufen", `dsa-${aid}`);
      if (r.geladen.length) toast(`Unterschrieben und abgelegt: ${r.geladen.map(x => x.pdf).join(", ")}`, false, 9000);
      else if (laut) toast(`Status abgerufen (${r.aktualisiert} Vorgang/Vorgänge)${r.fehler.length ? ` – ${r.fehler.length} Fehler` : ""}.`, !!r.fehler.length);
      if (r.aktualisiert || laut) neuLaden();
    } catch (e) { if (laut) toast(e.message, true, 8000); }
  };
  const senden = async () => {
    const aw = auswahl();
    if (!aw.length) return toast("Bitte zuerst Dokumente auswählen.", true);
    const liste = empf.filter(e => (e.email || "").trim());
    if (!liste.length) return toast("Bitte mindestens einen Empfänger mit E-Mail-Adresse eintragen.", true);
    const nacheinander = $("#ds-nacheinander", box).checked, nachricht = $("#ds-nachricht", box).value;
    const laufend = D.dokumente.filter(d => aw.includes(d.datei) && d.adobe && !d.adobe.abgeschlossen).map(d => d.bezeichnung);
    const dlg = $("#modal"), form = $("#modal-form");
    form.innerHTML = `<h2 style="margin-top:0">Zur Unterschrift an Adobe Acrobat Sign senden?</h2>
      <p>${aw.length} Dokument(e) werden als PDF zu Adobe hochgeladen und an folgende Empfänger zur Unterschrift geschickt${nacheinander ? " (nacheinander)" : " (gleichzeitig)"}:</p>
      <ul>${liste.map(e => `<li>${esc(e.name || "")} &lt;${esc(e.email)}&gt;${e.rolle ? ` – ${esc(e.rolle)}` : ""}</li>`).join("")}</ul>
      <p class="klein muted">Dokumente: ${esc(aw.map(kurzName).join(", "))}</p>
      ${laufend.length ? `<p class="hinweis warn klein">Bereits laufend und werden übersprungen: ${esc(laufend.join(", "))}</p>` : ""}
      <div class="row" style="gap:8px"><span class="spacer"></span><button value="nein" class="ghost">Abbrechen</button><button value="ja">Senden</button></div>`;
    dlg.returnValue = "";
    dlg.onclose = async () => {
      if (dlg.returnValue !== "ja") return;
      const lauf = apiJob("POST", `/api/audits/${aid}/unterschriften/senden`, { auswahl: aw, empfaenger: liste, nachricht, nacheinander },
        "Adobe Sign: zur Unterschrift senden", `dsig-${aid}`);
      setTimeout(zeigeFortschritt, 300);
      try {
        const r = await lauf;
        toast(`Adobe Sign: ${r.gesendet.length} gesendet${r.uebersprungen.length ? `, ${r.uebersprungen.length} übersprungen` : ""}${r.fehler.length ? `, ${r.fehler.length} Fehler: ${r.fehler.map(f => `${kurzName(f.datei)} (${f.fehler})`).join("; ")}` : ""}.`, !!r.fehler.length, 12000);
      } catch (e) { toast(e.message, true, 9000); }
      neuLaden();
    };
    dlg.showModal();
  };
  zeichne();
  $$("[data-dsad]", t).forEach(b => b.onclick = async () => {
    const datei = b.closest("tr").dataset.ds;
    if (b.dataset.dsad === "erinnern") {
      const r = await tryApi("POST", `/api/audits/${aid}/unterschriften/erinnern`, { datei });
      if (r) { toast(`Erinnerung an ${r.erinnert} Person(en) gesendet.`); neuLaden(); }
    } else {
      const grund = prompt("Vorgang bei Adobe Sign abbrechen? Die Empfänger werden benachrichtigt. Grund (optional):", "");
      if (grund === null) return;
      if (await tryApi("POST", `/api/audits/${aid}/unterschriften/abbrechen`, { datei, grund })) { toast("Vorgang abgebrochen."); neuLaden(); }
    }
  });
  if (D.dokumente.some(d => d.adobe && (!d.adobe.abgeschlossen || (d.adobe.unterschrieben && !d.adobe.geladen))) && Date.now() - (ADOBE_ABGEFRAGT[aid] || 0) > 60000) {
    ADOBE_ABGEFRAGT[aid] = Date.now();
    aktualisieren(false);
  }
}

async function workflowStarten(aid, modus, knopf, box) {
  let r;
  knopf.disabled = true;
  try { r = await api("POST", `/api/audits/${aid}/workflow-doku`, { modus }); }
  catch (e) { toast(e.message, true, 8000); knopf.disabled = false; return; }
  if (r.nachfragen) {
    knopf.disabled = false;
    const dlg = $("#modal"), form = $("#modal-form");
    form.innerHTML = `<h2 style="margin-top:0">PDFs existieren bereits</h2>
      <p>Im Ordner <b>${esc(r.ordner)}</b> liegen schon ${r.vorhanden.length} PDF(s) mit denselben Namen:</p>
      <p class="klein muted">${esc(r.vorhanden.join(", "))}</p>
      <p class="muted klein">„Überschreiben“ sichert die alten PDFs vorher unter .auditmanager/sicherungen. „Beide behalten“ legt die neuen als „Name (2).pdf“ ab.</p>
      <div class="row"><span class="spacer"></span><button value="abbrechen" class="sekundaer">Abbrechen</button>
        <button value="beide" class="sekundaer">Beide behalten</button><button value="ueberschreiben">Überschreiben</button></div>`;
    dlg.returnValue = "";
    dlg.onclose = () => { if (["beide", "ueberschreiben"].includes(dlg.returnValue)) workflowStarten(aid, dlg.returnValue, knopf, box); };
    dlg.showModal();
    return;
  }
  const alt = knopf.textContent;
  knopf.textContent = "Workflow-Doku wird erzeugt …";
  const tick = async () => {
    let s;
    try { s = await api("GET", `/api/audits/${aid}/workflow-doku/${r.job}`); } catch (e) { box.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; knopf.disabled = false; knopf.textContent = alt; return; }
    const pz = s.gesamt ? Math.round(100 * s.erledigt / s.gesamt) : 100;
    box.innerHTML = `<div class="card klein"><div class="row"><b>${s.fertig ? "Workflow-Doku fertig" : "Erzeuge PDFs …"}</b>
        <span class="muted">${s.erledigt} von ${s.gesamt}${s.aktuell ? " – " + esc(kurzName(s.aktuell)) : ""}</span></div>
      <div class="fortschritt"><div style="width:${pz}%"></div></div>
      ${s.fertig ? `<div><b>${s.fehler.length ? "Workflowdokumentation mit Fehlern erstellt" : "Workflowdokumentation erfolgreich erstellt"}</b> – Ordner <b>${esc(s.ordner)}</b> im Auditordner
        <ul style="margin:4px 0"><li>${s.gesamt} Dokumente insgesamt</li><li>${s.uebernommen || 0} vorhandene PDF-Dateien übernommen</li>
          <li>${s.neu ?? s.ergebnisse.length} PDF-Dateien neu erzeugt</li><li>${s.fehler.length} Fehler</li></ul></div>` : ""}
      ${(s.warnungen || []).length ? `<div class="hinweis warn"><b>Hinweis:</b><ul>${s.warnungen.map(w => `<li>${esc(kurzName(w.datei))}: ${esc(w.text)} (${esc(w.pdf)})</li>`).join("")}</ul></div>` : ""}
      ${s.fehler.length ? `<div class="hinweis err"><b>Nicht erzeugt:</b><ul>${s.fehler.map(f => `<li>${esc(kurzName(f.datei))}: ${esc(f.fehler)}</li>`).join("")}</ul></div>` : ""}</div>`;
    if (s.fertig && s.status_abgeschlossen) { try { const r = await api("GET", `/api/audits/${aid}`); if (S.audit && S.audit.id === aid) { S.audit = r; zeigeAktiv(); } } catch (e) { /* Anzeige folgt beim nächsten Laden */ } }
    if (s.fertig) { knopf.disabled = false; knopf.textContent = alt; toast(`Workflow-Doku: ${s.uebernommen || 0} übernommen, ${s.neu ?? s.ergebnisse.length} neu erzeugt, ${s.fehler.length} Fehler.`, !!s.fehler.length, 8000); }
    else setTimeout(tick, 1500);
  };
  tick();
}

/* ---------------------------------------------------------------- Themenleiste: Themen pflegen, Prüfgrundlagen */
// Gilt für alle Audits (config planung_themen / pruefgrundlagen). fertig() lädt die Auditplanung neu.
function themaDialog(info, x, fertig) {
  const neu = !x;
  x = x || { thema: "", art: "thema", dauer: 60, inhalt: [], norm: {} };
  const norm = x.norm || {};
  const dlg = $("#modal"), form = $("#modal-form");
  form.innerHTML = `<h2 style="margin-top:0">${neu ? "Neues Thema" : "Thema bearbeiten"}</h2>
    <div class="grid2">
      <label>Thema<input id="thd-name" value="${esc(x.thema)}" required></label>
      <label>Art<select id="thd-art"><option value="thema" ${x.art !== "ablauf" ? "selected" : ""}>Fachliches Thema</option>
        <option value="ablauf" ${x.art === "ablauf" ? "selected" : ""}>Ablauf (Eröffnung, Pause, Abschluss …)</option></select></label>
      <label>Dauer (Minuten)<input id="thd-dauer" type="number" min="0" step="15" value="${esc(x.dauer ?? 60)}"></label>
      <label>Allgemeiner Normbezug <span class="muted klein">(steht vor den Normspalten)</span><input id="thd-allg" value="${esc(x.norm_allgemein || "")}"></label>
    </div>
    <label>Unterpunkte / Inhalte <span class="muted klein">(eine Zeile je Punkt – erscheinen als Hinweis und in der Themenzelle)</span>
      <textarea id="thd-inhalt" rows="4">${esc((x.inhalt || []).join("\n"))}</textarea></label>
    <div class="reihe-titel" style="margin-top:8px">Normverknüpfungen <span class="muted klein">(je Norm durch Komma getrennt, z. B. „A.5.1, A.5.2“)</span></div>
    <div class="grid2">${info.spalten_alle.map(sp => sp.abgeleitet ? `<label title="${esc(sp.titel || "")}">${esc(sp.name)}<input value="automatisch: ${esc(sp.abgeleitet)}" disabled></label>`
      : `<label title="${esc(sp.titel || "")}">${esc(sp.name)}<input data-thd-sp="${esc(sp.key)}" value="${esc((norm[sp.key] || []).join(", "))}"></label>`).join("")}</div>
    <p class="muted klein">Neue Normen, B3S oder andere Prüfgrundlagen nimmst du unter Einstellungen → Auditplanung über das Ablagefeld „Neue Prüfgrundlage“ auf – sie erscheinen dann hier als eigene Spalte.</p>
    <div class="row">${neu ? "" : `<button value="loeschen" class="sekundaer gefahr">Thema löschen</button>`}<span class="spacer"></span>
      <button value="abbrechen" class="sekundaer" formnovalidate>Abbrechen</button><button value="speichern">Speichern</button></div>`;
  dlg.returnValue = "";
  dlg.onclose = async () => {
    const w = dlg.returnValue;
    if (w === "loeschen") {
      if (!confirm(`Thema „${x.thema}“ aus der Themenleiste löschen? Bereits geplante Zeilen bleiben erhalten.`)) return;
      try { await api("POST", "/api/planung/themen/loeschen", { thema: x.thema }); toast("Thema gelöscht."); fertig(); }
      catch (e) { toast(e.message, true, 8000); }
      return;
    }
    if (w !== "speichern") return;
    const daten = {
      thema: $("#thd-name", form).value.trim(), art: $("#thd-art", form).value, dauer: +$("#thd-dauer", form).value || 0,
      norm_allgemein: $("#thd-allg", form).value.trim(), inhalt: $("#thd-inhalt", form).value.split("\n").map(s => s.trim()).filter(Boolean),
      norm: Object.fromEntries($$("[data-thd-sp]", form).map(i => [i.dataset.thdSp, i.value.split(/[,;\n]/).map(s => s.trim()).filter(Boolean)]).filter(([, v]) => v.length)),
    };
    try { await api("PUT", "/api/planung/themen", { alt: neu ? "" : x.thema, thema: daten }); toast(neu ? "Thema angelegt." : "Thema gespeichert."); fertig(); }
    catch (e) { toast(e.message, true, 8000); themaDialog(info, { ...x, ...daten }, fertig); }
  };
  dlg.showModal();
}

async function pruefgrundlageAnalysieren(files, info, zone, fertig) {
  const alt = zone.querySelector(".dz-text").innerHTML;
  zone.querySelector(".dz-text").textContent = "Die KI liest die Prüfgrundlage und ordnet sie den ISO-27001-Controls zu … (kann einige Minuten dauern)";
  zone.classList.add("laeuft");
  let r;
  try { r = await apiJob("POST", "/api/planung/pruefgrundlagen/analysieren", { dateien: await dateienAlsBase64(files) }, `Prüfgrundlage analysieren: ${files[0] ? files[0].name : ""}`); }
  catch (e) { toast(e.message, true, 10000); return; }
  finally { zone.querySelector(".dz-text").innerHTML = alt; zone.classList.remove("laeuft"); }
  pruefgrundlageVorschau(r, info, fertig);
}

function pruefgrundlageVorschau(r, info, fertig) {
  const themen = info.themen.filter(x => x.art !== "ablauf").map(x => x.thema);
  const dlg = $("#modal"), form = $("#modal-form");
  const zeile = (x, i) => `<tr data-pg="${i}">
      <td><input type="checkbox" data-pg-an checked aria-label="übernehmen"></td>
      <td><input data-pg-k="id" value="${esc(x.id)}" style="width:7em"></td>
      <td><input data-pg-k="titel" value="${esc(x.titel)}"></td>
      <td><input data-pg-k="iso27001" value="${esc((x.iso27001 || []).join(", "))}" placeholder="eigenes Control" style="width:11em"></td>
      <td><select data-pg-k="thema"><option value="">${x.iso27001 && x.iso27001.length ? "(über ISO 27001)" : "(neues Thema)"}</option>
        ${themen.map(n => `<option ${n === x.thema ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></td></tr>`;
  const eigene = r.anforderungen.filter(x => !(x.iso27001 || []).length).length;
  form.innerHTML = `<div class="pg-vorschau"><h2 style="margin-top:0">Neue Prüfgrundlage prüfen</h2>
    <p class="klein">${esc(r.dateien.join(", "))} – ${r.anforderungen.length} Anforderungen erkannt (${r.anbieter === "claude" ? "Claude" : "lokale KI"}),
      ${r.anforderungen.length - eigene} davon ISO-27001-Controls zugeordnet, ${eigene} ohne Entsprechung (werden eigene Controls).</p>
    <div class="grid2"><label>Kürzel (Name der Normspalte)<input id="pg-kz" value="${esc(r.kuerzel)}" required></label>
      <label>Bezeichnung<input id="pg-name" value="${esc(r.name)}"></label></div>
    <p class="muted klein">Bitte prüfen: Die Themen der Auditplanung erhalten die Anforderungen über gemeinsame ISO-27001-Controls.
      Anforderungen ohne ISO-27001-Entsprechung kommen in das gewählte Thema, sonst in ein neues Thema „Kürzel – weitere Anforderungen“.</p>
    <div style="max-height:50vh;overflow:auto"><table class="tabelle klein"><thead><tr><th></th><th>ID</th><th>Anforderung</th><th>ISO 27001</th><th>Thema (nur ohne ISO-27001-Bezug)</th></tr></thead>
      <tbody>${r.anforderungen.map(zeile).join("")}</tbody></table></div>
    <div class="row" style="margin-top:10px"><span class="spacer"></span><button value="abbrechen" class="sekundaer" formnovalidate>Abbrechen</button><button value="ok">Übernehmen</button></div></div>`;
  dlg.returnValue = "";
  dlg.onclose = async () => {
    if (dlg.returnValue !== "ok") return;
    const anf = $$("tr[data-pg]", form).filter(tr => $("[data-pg-an]", tr).checked).map(tr => ({
      id: $("[data-pg-k=id]", tr).value.trim(), titel: $("[data-pg-k=titel]", tr).value.trim(),
      iso27001: $("[data-pg-k=iso27001]", tr).value.split(/[,;]/).map(s => s.trim()).filter(Boolean), thema: $("[data-pg-k=thema]", tr).value }));
    const daten = { kuerzel: $("#pg-kz", form).value.trim(), name: $("#pg-name", form).value.trim(), dateien: r.dateien, anforderungen: anf };
    try {
      const e = await api("POST", "/api/planung/pruefgrundlagen", daten);
      toast(`„${e.kuerzel}“ übernommen: ${e.themen} Themen verknüpft, ${e.eigene} eigene Controls${e.neues_thema ? ` (neues Thema „${e.neues_thema}“)` : ""}. Spalte in der Auditplanung per Haken einblenden.`, false, 9000);
      fertig();
    } catch (err) { toast(err.message, true, 8000); pruefgrundlageVorschau({ ...r, kuerzel: daten.kuerzel, name: daten.name, anforderungen: anf }, info, fertig); }
  };
  dlg.showModal();
}

async function dateienAlsBase64(files) {
  const out = [];
  for (const f of files) {
    const bytes = new Uint8Array(await f.arrayBuffer());
    let bin = "";
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    out.push({ name: f.name || "screenshot.png", daten: btoa(bin) });
  }
  return out;
}

function ablageEinrichten(zone, onFiles) {
  const inp = zone.querySelector("input[type=file]");
  zone.onclick = e => { if (e.target === zone || e.target.classList.contains("dz-text")) inp.click(); };
  inp.onchange = () => { if (inp.files.length) onFiles([...inp.files]); inp.value = ""; };
  let tiefe = 0;
  zone.ondragenter = e => { e.preventDefault(); tiefe++; zone.classList.add("aktiv"); };
  zone.ondragover = e => { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; };
  zone.ondragleave = () => { if (--tiefe <= 0) { tiefe = 0; zone.classList.toggle("aktiv", false); } };
  zone.ondrop = e => { e.preventDefault(); tiefe = 0; zone.classList.toggle("aktiv", false); if (e.dataTransfer.files.length) onFiles([...e.dataTransfer.files]); };
}

let _mnPaste = null, _mnBenennTimer = null;
async function tabMeineNotizen(t) {
  const a = S.audit;
  let D;
  try { D = await api("GET", `/api/audits/${a.id}/eigene`); } catch (e) { t.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  const ich = D.team.find(p => p.name === D.ich) || D.team[0] || null;
  const meinKz = ich ? ich.kuerzel : "";
  if (S.mnNurMeine === undefined) S.mnNurMeine = false;
  const sessions = D.sessions;
  const laeuft = (D.benennung && D.benennung.laeuft) || 0;
  if (S.mnSessionAudit !== a.id || !S.mnSession || !sessions.some(s => s.id === S.mnSession)) {
    // Ben (17.12.2026): zuerst die nächste noch nicht abgelaufene eigene Session (heute dran)
    S.mnSessionAudit = a.id;
    const echte = sessions.filter(s => s.id !== "allgemein");
    const mein = s => !meinKz || s.kuerzel.includes(meinKz);
    S.mnSession = (echte.find(s => mein(s) && !sessionVorbei(s)) || echte.find(s => !sessionVorbei(s)) || echte.find(mein) || sessions[0]).id;
  }
  // Ben (15.12.2026): Reiter Stufe 1 / Stufe 2 wie in der Auditplanung; „Allgemein“ steht in beiden
  const mitS1 = sessions.some(s => s.stufe1);
  const stufeVon = s => s.id === "allgemein" ? null : (s.stufe1 ? "stufe1" : "audit");
  const curS = sessions.find(s => s.id === S.mnSession);
  if (!mitS1) S.mnStufe = "audit";
  else if (!["stufe1", "audit"].includes(S.mnStufe)) S.mnStufe = (curS && stufeVon(curS)) || "stufe1";
  if (mitS1 && curS && stufeVon(curS) && stufeVon(curS) !== S.mnStufe) S.mnStufe = stufeVon(curS);   // gewählte Session bestimmt den Reiter
  const inStufe = s => s.id === "allgemein" || stufeVon(s) === S.mnStufe;
  const stufeZeitraum = st => { const l = sessions.filter(s => stufeVon(s) === st && s.datum).map(s => s.datum).sort();
    return l.length ? (l[0] === l[l.length - 1] ? deDatum(l[0]) : `${deDatum(l[0])} – ${deDatum(l[l.length - 1])}`) : ""; };
  const notizVon = sid => D.notizen.find(n => n.session === sid) || { notiz: "", dokumente: "" };
  // Screenshots können mehreren Sessions zugeordnet sein (Ben, 14.12.): erste = Haupt-Session
  const scSess = d => { const l = (d.sessionen || []).filter(Boolean); if (d.session && !l.includes(d.session)) l.unshift(d.session); return l.length ? l : ["allgemein"]; };
  // Screenshots: neueste oben (Ben, 14.12.2026)
  const scZeit = d => d.zeit || d.abgelegt || "";
  const dateienVon = (sid, art) => D.dateien.filter(d => d.art === art && (art === "screenshot" ? scSess(d).includes(sid) : (d.session || "allgemein") === sid))
    .sort((x, y) => art === "screenshot" ? scZeit(y).localeCompare(scZeit(x)) : 0);
  const neuesteIn = sid => dateienVon(sid, "screenshot").reduce((m, d) => scZeit(d) > m ? scZeit(d) : m, "");
  const offenBenennen = D.dateien.filter(d => d.art === "screenshot" && ((!(d.thema || "").trim() && !d.thema_manuell) || (!d.ki_geprueft && d.session_quelle !== "hand") || !("stichworte" in d))).length;
  // Feststellungen ohne (gültige) Session erscheinen unter „Allgemein“
  const vorschlaegeVon = sid => D.vorschlaege.filter(v => (v.session && !v.session_verwaist ? v.session : "allgemein") === sid);
  const sLabel = sid => (sessions.find(s => s.id === sid) || {}).label || "nicht zugeordnet";
  const zaehler = s => {
    const n = notizVon(s.id), sc = dateienVon(s.id, "screenshot").length, tr = (n.aus_transkripten || []).length;
    const vo = vorschlaegeVon(s.id).filter(v => v.status === "offen").length;
    return [s.vorlage ? `<span class="badge ok" title="Textvorlage nach ISO/IEC 17021-1 (Einstellungen → Auditplanung)">Vorlage</span>` : s.ablauf && !n.notiz.trim() ? `<span class="muted" title="Ablauf-Thema – keine Auditnotizen nötig">Ablauf</span>` : "",
      n.notiz.trim() ? "✎" : "", sc ? `🖼 ${sc}` : "", tr ? `🎙 ${tr}` : "", vo ? `<span class="badge warn">${vo}</span>` : ""].filter(Boolean).join(" ");
  };
  const sessOptions = sel => sessions.map(s => `<option value="${esc(s.id)}" ${s.id === (sel || "allgemein") ? "selected" : ""}>${esc(s.label)}</option>`).join("");
  // abgelaufene Sessions ausblenden (außer der gewählten); ist in der Stufe alles vorbei, bleibt alles sichtbar
  const mnVorbeiAus = !alleSessionsAn() && sessions.some(s => inStufe(s) && s.id !== "allgemein" && !sessionVorbei(s));
  const mnAusgeblendet = mnVorbeiAus ? sessions.filter(s => inStufe(s) && sessionVorbei(s) && s.id !== S.mnSession).length : 0;
  const sichtbar = sessions.filter(s => inStufe(s) && (!S.mnNurMeine || s.id === "allgemein" || !meinKz || s.kuerzel.includes(meinKz))
    && !(mnVorbeiAus && sessionVorbei(s) && s.id !== S.mnSession));
  const cur = sessions.find(s => s.id === S.mnSession);
  const n = notizVon(cur.id);
  const offen = D.vorschlaege.filter(v => v.status === "offen");
  const transkripte = D.dateien.filter(d => d.art === "transkript");
  const uebernahmen = D.dateien.filter(d => d.art === "uebernahme");
  if (S.mnOhneValidierte === undefined) S.mnOhneValidierte = localStorage.getItem("mnOhneValidierte") !== "0";   // Ben (17.12.): standardmäßig an
  const fsListe = (S.mnAlleVorschlaege ? D.vorschlaege : vorschlaegeVon(cur.id)).filter(v => !(S.mnOhneValidierte && v.status === "validiert"));
  const offenHier = (S.mnAlleVorschlaege ? D.vorschlaege : vorschlaegeVon(cur.id)).filter(v => v.status === "offen").length;
  const einstOpt = sel => D.einstufungen.map(e => `<option ${e === sel ? "selected" : ""}>${esc(e)}</option>`).join("");

  t.innerHTML = `
    <div class="row"><h2 style="margin:0">Meine Notizen</h2><span class="muted klein" id="gespeichert"></span><span class="spacer"></span>
      <label class="klein muted">Ich bin <select id="mn-ich">${D.team.map(p => `<option value="${esc(p.name)}" ${ich && p.name === ich.name ? "selected" : ""}>${esc(p.name)} (${esc(p.kuerzel)})</option>`).join("") || "<option>–</option>"}</select></label>
      <span class="badge ${D.ki.claude ? "warn" : D.ki.bereit ? "ok" : "info"}" title="${esc(D.ki.text)}">KI (Transkripte): ${D.ki.claude ? (D.ki.bereit ? "Claude (Cloud)" : "Claude – nicht bereit") : D.ki.anbieter === "aus" ? "aus" : D.ki.bereit ? "lokal bereit" : "lokal nicht bereit"}</span>
      <a href="#/prompts" class="klein" title="KI je Einsatzfall auf der Seite „Prompts“ wählen">KI wählen</a>
      <button type="button" id="mn-konsolidieren" title="Feststellungen zusammenfassen und Notizen den passenden Sessions zuordnen">⇄ Konsolidieren</button>
      <button type="button" class="sekundaer" id="mn-at-panel" title="Den ganzen Audittrail rechts neben den Notizen ein- oder ausblenden (bleibt beim Session-Wechsel offen)">🧭 Audittrail</button></div>
    <p class="muted klein">Deine eigenen Aufzeichnungen je Session des Auditplans. Sie bleiben in der App auf diesem Mac; in die Auditdokumente fließen
      nur Feststellungen, die du mit „✓ Validieren“ übernimmst.${D.ki.claude ? " <b>Für die Transkript-Auswertung ist Claude gewählt: Transkripte werden dabei an Anthropic übertragen.</b>" : ""}${D.ki.anbieter === "aus" ? " Ohne KI werden mögliche Feststellungen per Stichwortsuche vorgeschlagen; eine neutrale Notiz entsteht erst mit KI." : ""}</p>
    <div class="card mn-transkripte">
      <div class="row"><h3 style="margin:0">Transkripte</h3><span class="muted klein">allgemeine Ablage – beim Auswerten werden die Inhalte thematisch den Sessions zugeordnet</span>
        <span class="spacer"></span>${transkripte.length ? `<button type="button" id="mn-alle-auswerten">Alle auswerten (${transkripte.length})</button>` : ""}</div>
      <div class="dropzone mn-zone" id="mn-tr-zone" tabindex="0"><input type="file" accept=".txt,.md,.vtt,.srt,.docx,.pdf,.json" multiple hidden>
        <span class="dz-text">Transkripte hierher ziehen oder klicken (mehrere möglich: .txt, .docx, .pdf, .vtt, .srt, .json)</span></div>
      ${transkripte.length ? `<table class="mn-tr"><tbody>${transkripte.map(d => `<tr data-datei="${d._id}">
          <td style="width:32px"><button type="button" class="klein ghost" data-dweg="${d._id}" title="Transkript löschen (wird in den Papierkorb der App verschoben; seine Auswertungen in den Sessions werden entfernt)">✕</button></td>
          <td><a href="/api/audits/${a.id}/eigene/datei/${d._id}" target="_blank">${esc(d.name)}</a><br>
            <span class="muted klein">${d.fehler ? esc(d.fehler) : (d.text || "").length < 1000 ? (d.text || "").length + " Zeichen" : Math.round((d.text || "").length / 1000) + " Tsd. Zeichen"}${d.analysiert_am ? ` · ausgewertet ${esc(deDatum(d.analysiert_am))}${d.modus === "stichwort" ? " (Stichwortsuche)" : d.modus === "claude" ? " (Claude)" : " (lokale KI)"}` : ""}</span></td>
          <td class="klein">${(d.sessions || []).length ? "zugeordnet: " + d.sessions.map(sid => esc((sessions.find(s => s.id === sid) || {}).nr || "allgemein")).join(", ") : ""}</td>
          <td style="text-align:right;white-space:nowrap">${d.auswertung ? `<button type="button" class="klein sekundaer" data-ergebnis="${d._id}" title="Ausgewerteten Text ansehen">📄 Ergebnis</button> ` : ""}<button type="button" class="klein" data-analyse="${d._id}">${d.analysiert_am ? "Erneut auswerten" : "Auswerten"}</button></td></tr>`).join("")}</tbody></table>`
        : ""}
    </div>
    <div class="card mn-transkripte">
      <div class="row"><h3 style="margin:0">Aus verbundenem Audit übernehmen</h3><span class="muted klein">Notizen eines formal getrennten, gemeinsam auditierten Unternehmens – Stammdaten bleiben die dieses Audits</span></div>
      <div class="dropzone mn-zone" id="mn-ue-zone" tabindex="0"><input type="file" accept=".docx,.pdf" multiple hidden>
        <span class="dz-text">Ausgefülltes Notizen-Dokument (Word oder PDF) hierher ziehen oder klicken – die KI ordnet die Inhalte den Sessions dieses Audits zu und formuliert sie inhaltsgleich um</span></div>
      ${uebernahmen.length ? `<table class="mn-tr"><tbody>${uebernahmen.map(d => `<tr data-datei="${d._id}">
          <td style="width:32px"><button type="button" class="klein ghost" data-dweg="${d._id}" title="Datei löschen (Papierkorb der App; unveränderte übernommene Texte werden aus den Sessions entfernt)">✕</button></td>
          <td><a href="/api/audits/${a.id}/eigene/datei/${d._id}" target="_blank">${esc(d.name)}</a><br>
            <span class="muted klein">${d.fehler ? esc(d.fehler) : (d.text || "").length + " Zeichen"}${d.analysiert_am ? ` · übernommen ${esc(deDatum(d.analysiert_am))}${d.modus === "claude" ? " (Claude)" : " (lokale KI)"}` : ""}</span></td>
          <td class="klein">${(d.sessions || []).length ? "zugeordnet: " + d.sessions.map(sid => esc((sessions.find(s => s.id === sid) || {}).nr || "allgemein")).join(", ") : ""}</td>
          <td style="text-align:right"><button type="button" class="klein" data-uebern="${d._id}">${d.analysiert_am ? "Erneut übernehmen" : "Übernehmen"}</button></td></tr>`).join("")}</tbody></table>` : ""}
    </div>
    ${mitS1 ? `<nav class="tabs unterreiter stufenreiter">${["stufe1", "audit"].map(k => `<a href="#" data-mnstufe="${k}" class="${k === S.mnStufe ? "aktiv" : ""}">${STUFEN_NAME[k]}
      <span class="muted klein">${esc(stufeZeitraum(k))}</span></a>`).join("")}</nav>` : ""}
    <div class="mn-layout">
      <aside class="card mn-sessions">
        <label class="row klein" style="gap:6px"><input type="checkbox" id="mn-nurmeine" ${S.mnNurMeine ? "checked" : ""}> nur meine Sessions${meinKz ? ` (${esc(meinKz)})` : ""}</label>
        <div class="row" style="gap:6px;flex-wrap:wrap">${alleSessionsHaken("mn-allesessions")}${mnAusgeblendet ? `<span class="muted klein">(${mnAusgeblendet} abgelaufene ausgeblendet)</span>` : ""}</div>
        <ul>${sichtbar.map(s => `<li><a href="#" data-sess="${esc(s.id)}" class="${s.id === cur.id ? "aktiv" : ""} ${meinKz && s.kuerzel.includes(meinKz) ? "mein" : ""}">
            <span class="mn-snr">${esc(s.nr || "–")}</span><span class="mn-sthema">${esc(s.id === "allgemein" ? s.label : s.thema || "–")}<br>
            <span class="muted klein">${esc(s.datum ? deDatum(s.datum) + " " + s.zeit : "")} ${esc(s.kuerzel.join(", "))}</span></span>
            <span class="mn-zahl">${zaehler(s)}</span></a></li>`).join("")}</ul>
        ${sessions.length === 1 ? `<p class="muted klein">Noch keine Sessions: im Arbeitsblatt <a href="#/audit/${a.id}/planung">Auditplanung</a> Sessions mit Auditor anlegen.</p>` : ""}
      </aside>
      <section class="mn-haupt">
        <div class="card">
          <h3 style="margin-top:0">${esc(cur.id === "allgemein" ? cur.label : `Session ${cur.nr}: ${cur.thema || "–"}`)}</h3>
          ${cur.id !== "allgemein" ? `<p class="muted klein">${esc(deDatum(cur.datum))} ${esc(cur.zeit)}${cur.ort ? " · " + esc(cur.ort) : ""} · ${esc(cur.kuerzel.join(", "))}${cur.partner ? " · Gesprächspartner: " + esc(cur.partner) : ""}</p>` : ""}
          ${cur.vorlage ? `<div class="hinweis"><b>Textvorlage ${cur.vorlage === "eroeffnung" ? "Eröffnungsgespräch" : "Abschlussgespräch"}</b> <span class="muted klein">(steht in jedem Audit im Notizen-Dokument; ändern unter <a href="#/einstellungen" data-einst-link>Einstellungen → Auditplanung</a>; was du unten ergänzt, kommt dahinter)</span>
            <div class="klein" style="white-space:pre-wrap;margin-top:6px">${esc(cur.vorlage_text || "")}</div></div>`
            : cur.ablauf ? `<p class="muted klein">Ablauf-Thema – hierfür sind keine Auditnotizen nötig.</p>` : ""}
          <div id="mn-at"></div>
          <label>Auditnotizen <span class="muted klein">(Auswertungen der Transkripte landen hier und können bearbeitet werden; fließen mit Dokumenten und Screenshots in die Session-Tabelle deines Notizen-Dokuments)</span><textarea id="mn-notiz" rows="16" placeholder="Freitext: Was wurde besprochen, welche Regelungen bestehen, was wurde gezeigt …">${esc(n.notiz)}</textarea></label>
          <div class="row klein" style="gap:8px;margin:-2px 0 8px"><button type="button" class="klein sekundaer" id="mn-ki-notiz">✨ Neutral formulieren</button>
            <span class="muted" id="mn-ki-info">Stichpunkte → neutrale Auditnotiz (Prompt „Notizen“ auf der Startseite)</span></div>
          ${(n.aus_transkripten || []).filter(tt => !tt.in_notiz).map(tt => `<div class="mn-teil"><div class="row"><span class="muted klein">aus Transkript „${esc(tt.name)}“</span><span class="spacer"></span>
              <button type="button" class="klein ghost" data-teilweg="${tt.quelle}" title="Diese Auswertung aus der Session entfernen">✕</button></div>${esc(tt.text)}</div>`).join("")}
          <label>Eingesehene Dokumente <span class="muted klein">(eins je Zeile mit konkretem Datum, z. B. „ISMS-Leitlinie in der Version 3.1 vom 12.02.2026“; ohne Datum ergänzt die App „(Tagesaktuelle Einsicht während des Audits)“)</span><textarea id="mn-doks" rows="4">${esc(n.dokumente)}</textarea></label>
        </div>
      </section>
      <aside class="card mn-bildleiste" id="mn-bildleiste">
        <div class="row"><h3 style="margin:0">Screenshots</h3><span class="spacer"></span><span class="badge info">${D.dateien.filter(d => d.art === "screenshot").length}</span></div>
        ${laeuft ? `<div class="muted klein" style="margin-top:4px">✨ KI benennt ${laeuft} Screenshot(s) und ordnet sie den passenden Sessions zu …</div>` : ""}
        <button type="button" id="mn-sc-aufnehmen" style="width:100%;margin-top:6px" title="Bereich auswählen wie mit ⌘⇧4 (Esc bricht ab). Das Bild landet direkt hier und im Auditordner unter „Screenshots“, nicht auf dem Schreibtisch.">📷 Screenshot aufnehmen</button>
        <div class="dropzone mn-zone" id="mn-sc-zone" tabindex="0" title="Mit macOS (⌘⇧4) gemachte Screenshots übernimmt die App automatisch, solange das Audit geöffnet ist. Kopie im Auditordner unter „Screenshots“ (JJJJ_MM_TT_Thema). Bei „Alle auswerten“ werden sie nach Aufnahmezeit den Sessions zugeordnet.">
          <input type="file" accept="image/*" multiple hidden><span class="dz-text">Ziehen, klicken oder ⌘V – die KI benennt und ordnet den passenden Sessions zu</span></div>
        ${sessions.filter(s => inStufe(s) && dateienVon(s.id, "screenshot").length).sort((x, y) => neuesteIn(y.id).localeCompare(neuesteIn(x.id))).map(s => `<div class="mn-bgruppe ${s.id === cur.id ? "aktiv" : ""}" data-bgruppe="${esc(s.id)}">
          <a href="#" class="mn-bkopf" data-sess="${esc(s.id)}">${esc(s.id === "allgemein" ? "Nicht zugeordnet" : `${s.nr} ${s.thema || ""}`)}</a>
          ${dateienVon(s.id, "screenshot").map(d => `<figure data-datei="${d._id}">
            <a href="/api/audits/${a.id}/eigene/datei/${d._id}" target="_blank" title="${esc(d.name)} – in voller Größe öffnen"><img src="/api/audits/${a.id}/eigene/datei/${d._id}" alt="${esc(d.thema || d.name)}" loading="lazy"></a>
            <figcaption><input data-dk="thema" value="${esc(d.thema || "")}" placeholder="${laeuft ? "KI vergibt Namen …" : "Thema"}" title="${d.thema_ki ? "Name von der KI – überschreiben, wenn er nicht passt" : "Thema / Name"}">
              ${D.ki_benennen !== "aus" ? `<button type="button" class="klein ghost" data-dki="${d._id}" title="Namen von der KI vergeben lassen (${D.ki_benennen === "claude" ? "Claude" : "lokale KI"})">✨</button>` : ""}
              <button type="button" class="klein ghost" data-dweg="${d._id}" title="Screenshot löschen (wird in den Papierkorb der App verschoben)">✕</button>
              <select data-dk="session" title="Haupt-Session${d.session_quelle === "hand" ? " (von dir gewählt)" : d.session_quelle === "ki" ? " (von der KI nach Inhalt)" : " (vorläufig nach Aufnahmezeit)"}">${sessOptions(d.session)}</select>
              <div class="sc-weitere">${scSess(d).slice(1).map(x => `<span class="badge info">${esc((sessions.find(z => z.id === x) || {}).nr || x)}
                <a href="#" data-scweg="${d._id}" data-sid="${esc(x)}" title="Aus dieser Session entfernen">✕</a></span>`).join(" ")}
                <select data-scplus="${d._id}" class="klein" title="Screenshot zusätzlich einer weiteren Session zuordnen"><option value="">+ weitere Session</option>
                  ${sessions.filter(z => z.id !== "allgemein" && !scSess(d).includes(z.id)).map(z => `<option value="${esc(z.id)}">${esc(z.label)}</option>`).join("")}</select></div></figcaption></figure>`).join("")}</div>`).join("")
          || `<p class="muted klein">Noch keine Screenshots.</p>`}
      </aside>
      <aside class="card mn-fs ${S.mnFsMax ? "max" : ""}">
        <div class="row"><h3 style="margin:0">Mögliche Feststellungen</h3><span class="spacer"></span>
          <button type="button" class="ghost klein" id="mn-fs-max" title="${S.mnFsMax ? "Wieder verkleinern (Esc)" : "Fenster maximieren – besser lesbar"}">${S.mnFsMax ? "⤡ Verkleinern" : "⤢"}</button></div>
        <div class="row" style="gap:6px;flex-wrap:wrap"><span class="badge ${offenHier ? "warn" : "ok"}" title="Noch nicht validierte, nicht zusammengeführte Feststellungen${S.mnAlleVorschlaege ? " aller Sessions" : " dieser Session"}">${offenHier} offen${S.mnAlleVorschlaege ? "" : " hier"}</span>
          ${!S.mnAlleVorschlaege && offen.length !== offenHier ? `<span class="muted klein">${offen.length} offen insgesamt</span>` : ""}
          <span class="spacer"></span>
          <button type="button" class="klein" id="mn-fs-zusammen" ${offen.length < 2 ? "disabled" : ""} title="Nicht validierte Feststellungen aller Sessions abgleichen und überlappende zusammenführen (Prompt „Mögliche Feststellungen zusammenführen“)">⇄ Zusammenführen</button></div>
        <div class="row klein" style="gap:14px;margin:6px 0"><label class="row" style="gap:6px"><input type="checkbox" id="mn-alle" ${S.mnAlleVorschlaege ? "checked" : ""}> alle Sessions anzeigen</label>
          <label class="row" style="gap:6px" title="Bereits als Feststellung übernommene ausblenden"><input type="checkbox" id="mn-ohne-val" ${S.mnOhneValidierte ? "checked" : ""}> validierte ausblenden</label></div>
        ${fsListe.length ? fsListe.map(v => `<div class="mn-vor ${v.status === "validiert" ? "validiert" : ""}" data-vor="${v._id}">
            <div class="row" style="gap:6px"><button type="button" class="klein ghost" data-vweg="${v._id}" title="Vorschlag löschen">✕</button>
              <select data-vk="einstufung" ${v.status === "validiert" ? "disabled" : ""}>${einstOpt(v.einstufung)}</select><span class="spacer"></span>
              ${v.konsolidiert_aus && v.konsolidiert_aus.length > 1 ? `<span class="badge info" title="Aus mehreren möglichen Feststellungen zusammengeführt">⇄ zusammengeführt (${v.konsolidiert_aus.length})</span>` : ""}
              ${v.status === "validiert" ? `<span class="badge ok">✓ übernommen</span>` : `<button type="button" class="klein" data-validieren="${v._id}" title="Als Feststellung übernehmen – fließt in die Auditdokumente">✓ Validieren</button>`}</div>
            <textarea data-vk="sachverhalt" rows="3" ${v.status === "validiert" ? "disabled" : ""}>${esc(v.sachverhalt || "")}</textarea>
            <input data-vk="normbezug" value="${esc(v.normbezug || "")}" placeholder="Normbezug, z. B. ISO 27001 A.5.15" ${v.status === "validiert" ? "disabled" : ""}>
            <textarea data-vk="nachweis" rows="2" placeholder="Objektiver Nachweis (neutral, ohne Zitate/Zeitstempel)" ${v.status === "validiert" ? "disabled" : ""}>${esc(v.nachweis || "")}</textarea>
            <select data-vk="session" title="Session" class="mn-vor-sess" ${v.status === "validiert" ? "disabled" : ""}>${sessOptions(v.session)}</select>
            <div class="muted klein">${v.quelle_name ? "aus " + esc(v.quelle_name) : ""}
              ${v.beleg && v.beleg !== v.sachverhalt ? `<details><summary title="Nur zur Kontrolle in der App – geht nicht in die Dokumente">Textstelle (nur intern)</summary>${esc(v.beleg)}</details>` : ""}</div></div>`).join("")
          : offen.length && !S.mnAlleVorschlaege ? `<p class="muted klein">In dieser Session keine – ${offen.length} offene in anderen Sessions. <a href="#" id="mn-fs-alle-zeigen">Alle Sessions anzeigen</a></p>`
          : `<p class="muted klein">Noch keine. Transkript ablegen und „Auswerten“ klicken – oder selbst eine mögliche Feststellung notieren.</p>`}
        <button type="button" class="sekundaer klein" id="mn-vor-neu" style="margin-top:8px">+ Mögliche Feststellung</button>
        ${(D.zusammengefuehrt || []).length ? `<details class="klein" style="margin-top:10px"><summary>${D.zusammengefuehrt.length} zusammengeführte Einzel-Feststellung(en) – nicht mehr offen</summary>
          ${D.zusammengefuehrt.map(z => `<div class="mn-vor zusammen"><span class="badge grau">${z.doppelt_zu ? `= ${esc(z.doppelt_zu)}` : "⇄ zusammengeführt"}</span> <b>${esc(z.einstufung)}</b><p style="margin:4px 0">${esc(z.sachverhalt)}</p></div>`).join("")}</details>` : ""}
      </aside>
    </div>`;

  const neu = () => (S.tab === "meinenotizen" && S.audit && S.audit.id === a.id) ? tabMeineNotizen(t) : Promise.resolve();
  if (D.benennung && D.benennung.fehler) toast("Screenshot nicht benannt: " + D.benennung.fehler, true, 8000);
  clearTimeout(_mnBenennTimer);
  if (laeuft) {   // Hintergrund-Benennung: Namen nachladen, sobald fertig (laufende Eingaben werden nicht unterbrochen)
    const pruefe = async () => {
      if (S.tab !== "meinenotizen" || !$("#mn-bildleiste")) return;
      const st = await api("GET", `/api/audits/${a.id}/eigene/benennung`).catch(() => null);
      if (!st) return;
      if (st.fehler) toast("Screenshot nicht benannt: " + st.fehler, true, 8000);
      const aktiv = document.activeElement;
      const tippt = aktiv && aktiv.closest && aktiv.closest(".mn-layout") && /INPUT|TEXTAREA/.test(aktiv.tagName);
      if (!st.laeuft && !tippt) neu();
      else _mnBenennTimer = setTimeout(pruefe, 2500);
    };
    _mnBenennTimer = setTimeout(pruefe, 2500);
  }
  // Ben (14.12.): Benennen/Zuordnen per KI automatisch – auch für ältere Screenshots, ohne Knopfdruck
  if (offenBenennen && !laeuft && D.ki_benennen !== "aus" && S.mnBenennt !== a.id) {
    S.mnBenennt = a.id;
    api("POST", `/api/audits/${a.id}/eigene/screenshots-benennen`, {}).then(r => { if (r && r.gestartet) setTimeout(neu, 800); }).catch(() => {});
  }
  const scSetzen = async (id, liste) => { await tryApi("PUT", `/api/audits/${a.id}/eigene/datei/${id}`, { sessionen: liste }); neu(); planSync(); };
  $$("[data-scplus]", t).forEach(sel => sel.onchange = () => {
    const d = D.dateien.find(x => String(x._id) === sel.dataset.scplus);
    if (d && sel.value) scSetzen(d._id, scSess(d).filter(x => x !== "allgemein").concat(sel.value));
  });
  $$("[data-scweg]", t).forEach(l => l.onclick = e => {
    e.preventDefault();
    const d = D.dateien.find(x => String(x._id) === l.dataset.scweg);
    if (d) scSetzen(d._id, scSess(d).filter(x => x !== l.dataset.sid && x !== "allgemein"));
  });
  $$("[data-dki]", t).forEach(b => b.onclick = async () => {
    b.disabled = true; b.textContent = "…";
    try { const r = await api("POST", `/api/audits/${a.id}/eigene/screenshots-benennen`, { id: b.dataset.dki }); toast(`Benannt: ${r.name}`); neu(); planSync(); }
    catch (e) { toast(e.message, true, 8000); b.disabled = false; b.textContent = "✨"; }
  });
  $$("[data-sess]", t).forEach(el => el.onclick = e => { e.preventDefault(); S.mnSession = el.dataset.sess; neu(); aktivMelden(); });
  $$("[data-mnstufe]", t).forEach(el => el.onclick = e => { e.preventDefault(); S.mnStufe = el.dataset.mnstufe;
    const erste = sessions.find(s => stufeVon(s) === S.mnStufe && (!meinKz || s.kuerzel.includes(meinKz))) || sessions.find(s => stufeVon(s) === S.mnStufe);
    S.mnSession = erste ? erste.id : "allgemein"; neu(); });
  $("#mn-nurmeine").onchange = e => { S.mnNurMeine = e.target.checked; neu(); };
  alleSessionsBinden(document, "mn-allesessions", neu);
  $("#mn-alle").onchange = e => { S.mnAlleVorschlaege = e.target.checked; neu(); };
  if ($("#mn-fs-alle-zeigen")) $("#mn-fs-alle-zeigen").onclick = e => { e.preventDefault(); S.mnAlleVorschlaege = true; neu(); };
  $("#mn-fs-max").onclick = () => { S.mnFsMax = !S.mnFsMax; $(".mn-fs", t).classList.toggle("max", S.mnFsMax); document.body.classList.toggle("mn-fs-offen", S.mnFsMax);
    $("#mn-fs-max").textContent = S.mnFsMax ? "⤡ Verkleinern" : "⤢"; };
  document.body.classList.toggle("mn-fs-offen", !!S.mnFsMax);
  if (!window._mnFsEsc) { window._mnFsEsc = true; document.addEventListener("keydown", e => {
    if (e.key === "Escape" && S.mnFsMax && !($("#modal") || {}).open) { const b = $("#mn-fs-max"); if (b) b.click(); } }); }
  $("#mn-ohne-val").onchange = e => { S.mnOhneValidierte = e.target.checked; localStorage.setItem("mnOhneValidierte", e.target.checked ? "1" : "0"); neu(); };
  $("#mn-ich").onchange = async e => { await tryApi("PUT", "/api/config", { ich: e.target.value }); neu(); };
  // Notiz speichern (verzögert)
  let tm;
  const notizSpeichern = () => { clearTimeout(tm); tm = setTimeout(async () => {
    try { await api("PUT", `/api/audits/${a.id}/eigene/notiz`, { session: cur.id, notiz: $("#mn-notiz").value, dokumente: $("#mn-doks").value }); zeigeGespeichert(); planSync(); }
    catch (err) { toast(err.message, true); } }, 600); };
  $("#mn-notiz").oninput = notizSpeichern; $("#mn-doks").oninput = notizSpeichern;
  // Ben (15.12.2026): jeder Nachweis mit konkretem Datum – beim Verlassen des Felds ergänzt die App „(Tagesaktuelle Einsicht …)“
  $("#mn-doks").onblur = async () => {
    const ta = $("#mn-doks"), sid = cur.id;
    const r = await tryApi("PUT", `/api/audits/${a.id}/eigene/notiz`, { session: sid, notiz: $("#mn-notiz").value, dokumente: ta.value, normieren: true });
    if (!r) return;
    const n = (await api("GET", `/api/audits/${a.id}/eigene`)).notizen.find(x => x.session === sid);
    if (n && document.body.contains(ta) && document.activeElement !== ta && cur.id === sid) ta.value = n.dokumente || "";
  };
  // Ben (16.12.2026): Punkte aus dem Audittrail dieser Session in den Auditnotizen zeigen und dort abhaken
  // Ben (18.12.2026): Haken „erledigte ausblenden“ (standardmäßig an)
  if (S.mnAtErlAus === undefined) S.mnAtErlAus = localStorage.getItem("mnAtErledigteAus") !== "0";
  let mnAtLeisteNeu = () => {};
  const mnAtZeichnen = async () => {
    const box = $("#mn-at");
    if (!box || cur.id === "allgemein") return;
    let A;
    try { A = await api("GET", `/api/audits/${a.id}/audittrail`); } catch (e) { return; }
    if (S.mnSession !== cur.id || !document.body.contains(box)) return;
    const bef = (A.befunde || []).filter(b => b.session === cur.id && b.status !== "geloescht");
    const fr = (A.fragen || []).filter(f => f.session === cur.id && f.status !== "geloescht");
    if (!bef.length && !fr.length) { box.innerHTML = ""; return; }
    const artTxt = { offen: "Offener Prüfpunkt", inkonsistenz: "Inkonsistenz", feststellung: "Mögliche Feststellung" };
    const offenN = () => [...bef, ...fr].filter(x => x.status === "offen").length;
    const erlN = () => [...bef, ...fr].filter(x => x.status !== "offen").length;
    const aus = x => S.mnAtErlAus && x.status !== "offen";
    const zeile = (art, x, text, extra) => `<li class="${x.status !== "offen" ? "erledigt" : ""}" ${aus(x) ? "hidden" : ""}>
        <input type="checkbox" data-mnat="${art},${x._id}" ${x.status !== "offen" ? "checked" : ""} ${x.status === "feststellung" ? "disabled" : ""} title="Besprochen">
        <span>${text}${extra ? ` <span class="muted klein">${extra}</span>` : ""}</span></li>`;
    const offen = S.mnAtOffen !== false;
    const hinweisAus = () => S.mnAtErlAus && erlN() ? `${erlN()} erledigte ausgeblendet${offenN() ? "" : " – alle Punkte dieser Session sind erledigt"}` : "";
    box.innerHTML = `<details class="mn-at" ${offen ? "open" : ""}><summary><b>Audittrail dieser Session</b> <span class="badge ${offenN() ? "warn" : "ok"}" id="mn-at-zahl">${offenN()} offen</span>
        <span class="muted klein">· abhaken, während du schreibst (wirkt auch im Reiter „Audittrail“)</span></summary>
      <div class="row klein mn-at-kopf"><label class="row" style="gap:6px;margin:0" title="Abgehakte und in Feststellungen umgewandelte Punkte ausblenden"><input type="checkbox" id="mn-at-erl" ${S.mnAtErlAus ? "checked" : ""}> erledigte ausblenden</label>
        <span class="muted" id="mn-at-aus">${hinweisAus()}</span></div>
      ${bef.length ? `<ul class="mn-at-liste">${bef.map(b => zeile("befund", b, `<span class="badge ${b.art === "offen" ? "warn" : b.art === "inkonsistenz" ? "orange" : "err"}">${artTxt[b.art] || b.art}</span> <b>${esc(b.titel)}</b>${b.frage ? `<br><span class="klein">❓ ${esc(b.frage)}</span>` : ""}${b.notiz ? `<br><span class="klein">✎ ${esc(b.notiz)}</span>` : ""}`, esc(b.normbezug || ""))).join("")}</ul>` : ""}
      ${fr.length ? `<ol class="mn-at-liste">${fr.map(f => zeile("frage", f, esc(f.frage), esc(f.bezug || ""))).join("")}</ol>` : ""}</details>`;
    $("details", box).ontoggle = e => { S.mnAtOffen = e.target.open; };
    $("#mn-at-erl", box).onchange = e => { S.mnAtErlAus = e.target.checked; localStorage.setItem("mnAtErledigteAus", e.target.checked ? "1" : "0"); mnAtZeichnen(); };
    $$("[data-mnat]", box).forEach(cb => cb.onchange = async () => {
      const [art, id] = cb.dataset.mnat.split(",");
      const status = cb.checked ? "besprochen" : "offen";
      try { await api("PUT", `/api/audits/${a.id}/audittrail/${art}/${id}`, { status }); } catch (e) { toast(e.message, true); cb.checked = !cb.checked; return; }
      const x = (art === "befund" ? bef : fr).find(y => String(y._id) === id);
      if (x) x.status = status;
      const li = cb.closest("li");
      li.classList.toggle("erledigt", cb.checked);
      if (cb.checked && S.mnAtErlAus) { li.classList.add("verschwindet"); setTimeout(() => { if (cb.checked) li.hidden = true; li.classList.remove("verschwindet"); }, 700); }
      const z = $("#mn-at-zahl", box); z.textContent = `${offenN()} offen`; z.className = `badge ${offenN() ? "warn" : "ok"}`;
      $("#mn-at-aus", box).textContent = hinweisAus();
      mnAtLeisteNeu();
    });
  };
  // Ben (18.12.2026): der ganze Audittrail als Leiste rechts in „Meine Notizen“ – kein Hin- und Herspringen zwischen den Reitern
  const mnAtLeiste = async () => {
    let p = $("#mn-atpanel");
    if (!S.mnAtPanel) { if (p) p.parentNode.removeChild(p); return; }
    const knopf = $("#mn-at-panel"); if (knopf) knopf.classList.add("an");
    if (!p) {
      p = document.createElement("aside");
      p.id = "mn-atpanel"; p.className = "mn-atpanel card";
      p.innerHTML = `<div class="mn-atp-griff" title="Breite ziehen"></div>
        <div class="row mn-atp-kopf"><h3 style="margin:0">Audittrail</h3><span class="muted klein">alle Sessions · wirkt sofort auch im Reiter „Audittrail“ und im gelben Kasten</span><span class="spacer"></span>
          <button type="button" class="mini sekundaer" id="mn-atp-hier" title="Zur gewählten Session springen">↧ diese Session</button>
          <button type="button" class="mini ghost" id="mn-atp-zu" title="Audittrail-Leiste schließen">✕</button></div>
        <div class="mn-atp-inhalt" id="mn-atp-inhalt"><p class="muted klein">Audittrail wird geladen …</p></div>`;
      $("#tab").parentNode.appendChild(p);
      $("#mn-atp-zu", p).onclick = () => { S.mnAtPanel = false; localStorage.setItem("mnAtPanel", "0"); const k = $("#mn-at-panel"); if (k) k.classList.remove("an"); mnAtLeiste(); };
      // Breite mit der Maus ziehen (wird gemerkt)
      $(".mn-atp-griff", p).onmousedown = e => {
        e.preventDefault();
        const bewegen = ev => { const w = Math.min(Math.max(window.innerWidth - ev.clientX, 380), window.innerWidth - 300); p.style.width = w + "px"; localStorage.setItem("mnAtPanelBreite", w); };
        const los = () => { document.removeEventListener("mousemove", bewegen); document.removeEventListener("mouseup", los); };
        document.addEventListener("mousemove", bewegen); document.addEventListener("mouseup", los);
      };
      p.style.width = Math.min(Math.max(+localStorage.getItem("mnAtPanelBreite") || 640, 380), Math.max(window.innerWidth - 300, 380)) + "px";
      p.dataset.zuerst = "1";
    }
    const inhalt = $("#mn-atp-inhalt", p);
    const zurSession = () => { const ziel = $(`[data-atsess="${CSS.escape(S.mnSession || "")}"]`, inhalt);
      if (ziel) inhalt.scrollTop = ziel.offsetTop - inhalt.offsetTop - 6; };
    $("#mn-atp-hier", p).onclick = zurSession;
    const pos = inhalt.scrollTop;
    await tabAudittrail(inhalt, { danach: () => { if (S.tab === "meinenotizen") mnAtZeichnen(); } });
    if (p.dataset.zuerst || p.dataset.sess !== S.mnSession) { zurSession(); delete p.dataset.zuerst; } else inhalt.scrollTop = pos;
    p.dataset.sess = S.mnSession;
  };
  mnAtLeisteNeu = () => { if (S.mnAtPanel && $("#mn-atpanel")) mnAtLeiste(); };
  if (S.mnAtPanel === undefined) S.mnAtPanel = localStorage.getItem("mnAtPanel") === "1";
  $("#mn-at-panel").onclick = () => { S.mnAtPanel = !S.mnAtPanel; localStorage.setItem("mnAtPanel", S.mnAtPanel ? "1" : "0"); $("#mn-at-panel").classList.toggle("an", S.mnAtPanel); mnAtLeiste(); };
  mnAtZeichnen();
  mnAtLeiste();
  $("#mn-ki-notiz").onclick = async () => {
    const ta = $("#mn-notiz"), info = $("#mn-ki-info"), btn = $("#mn-ki-notiz");
    if (!ta.value.trim()) return toast("Bitte zuerst Stichpunkte notieren.", true);
    btn.disabled = true; info.textContent = "KI formuliert …";
    try {
      const r = await apiJob("POST", `/api/audits/${a.id}/ki/formulieren`, { art: "notiz", text: ta.value,
        kontext: { session: cur.id === "allgemein" ? "allgemein" : `Session ${cur.nr}: ${cur.thema || ""}` } },
        `Notiz neutral formulieren${cur.id === "allgemein" ? "" : " – Session " + cur.nr}`, `formulieren-${cur.id}`);
      if (!confirm(`Notiz${cur.id === "allgemein" ? "" : " (Session " + cur.nr + ")"} durch die neutrale Fassung ersetzen?\n\n` + r.text.slice(0, 900))) { info.textContent = ""; return; }
      if (document.body.contains(ta)) { ta.value = r.text; notizSpeichern(); info.textContent = `ersetzt (${r.anbieter || "KI"}) – bitte prüfen`; }
      else {   // inzwischen anderer Reiter/andere Session: direkt speichern
        await api("PUT", `/api/audits/${a.id}/eigene/notiz`, { session: cur.id, notiz: r.text });
        toast("Neutrale Fassung gespeichert – bitte in „Meine Notizen“ prüfen."); planSync();
      }
    } catch (e) { toast(e.message, true, 7000); info.textContent = ""; }
    finally { btn.disabled = false; }
  };
  // Ablage
  const ablegen = async (art, files) => {
    if (!files.length) return;
    toast(`${files.length} Datei(en) werden abgelegt …`);
    const r = await tryApi("POST", `/api/audits/${a.id}/eigene/dateien`, { art, session: art === "screenshot" && cur.id !== "allgemein" ? cur.id : "", dateien: await dateienAlsBase64(files) });
    if (r && r.abgelehnt.length) toast(`Nicht unterstütztes Format, ignoriert: ${r.abgelehnt.join(", ")}`, true, 6000);
    if (r && r.doppelt && r.doppelt.length) toast(`Schon vorhanden, nicht erneut abgelegt: ${r.doppelt.join(", ")}`, false, 6000);
    neu();
  };
  ablageEinrichten($("#mn-sc-zone"), f => ablegen("screenshot", f));
  $("#mn-sc-aufnehmen").onclick = async () => {
    const b = $("#mn-sc-aufnehmen"); b.disabled = true; b.textContent = "Bereich auswählen … (Esc = abbrechen)";
    try {
      const r = await api("POST", `/api/audits/${a.id}/eigene/screenshot-aufnehmen`, { session: cur.id });
      if (r.abgebrochen) toast(r.hinweis, false, 9000); else { toast("Screenshot abgelegt."); neu(); planSync(); return; }
    } catch (e) { toast(e.message, true, 8000); }
    b.disabled = false; b.textContent = "📷 Screenshot aufnehmen";
  };
  { const g = $(".mn-bgruppe.aktiv"), l = $("#mn-bildleiste"); if (g && l) l.scrollTop = g.offsetTop - l.offsetTop - 8; }
  ablageEinrichten($("#mn-tr-zone"), f => ablegen("transkript", f));
  const uebernehmen = (id, name) => apiJob("POST", `/api/audits/${a.id}/eigene/uebernahme/${id}/auswerten`, {}, `Notizen übernehmen: ${name}`, `uebernahme-${id}`)
    .then(r => { toast(`Notizen aus verbundenem Audit übernommen: ${r.sessions} Session(s)${r.allgemein ? " und Allgemein" : ""}. ${(r.hinweise || []).join(" ")}`, false, 9000); neu(); planSync(); })
    .catch(e => { toast(e.message, true, 10000); neu(); });
  ablageEinrichten($("#mn-ue-zone"), async files => {
    let r;
    try { r = await api("POST", `/api/audits/${a.id}/eigene/dateien`, { art: "uebernahme", dateien: await dateienAlsBase64(files) }); }
    catch (e) { return toast(e.message, true, 8000); }
    if (r.abgelehnt.length) toast(`Bitte Word (.docx) oder PDF – ignoriert: ${r.abgelehnt.join(", ")}`, true, 8000);
    r.neu.forEach(id => uebernehmen(id, files.length === 1 ? files[0].name : "Notizen"));
    setTimeout(neu, 300);
  });
  $$("[data-uebern]", t).forEach(b => {
    if (jobLaeuft(`uebernahme-${b.dataset.uebern}`)) { b.disabled = true; b.textContent = "Wird übernommen …"; }
    b.onclick = () => { b.disabled = true; b.textContent = "Wird übernommen …";
      uebernehmen(b.dataset.uebern, (D.dateien.find(d => String(d._id) === b.dataset.uebern) || {}).name || "Notizen"); };
  });
  if (_mnPaste) document.removeEventListener("paste", _mnPaste);
  _mnPaste = e => {
    if (S.tab !== "meinenotizen" || !$("#mn-sc-zone")) return;
    if (e.defaultPrevented || (e.target && e.target.closest && e.target.closest("#mn-atpanel"))) return;   // Einfügen in der Audittrail-Leiste gehört dem Prüfpunkt
    const bilder = [...(e.clipboardData?.files || [])].filter(f => f.type.startsWith("image/"));
    if (!bilder.length) return;
    e.preventDefault();
    const j = new Date(), z = x => String(x).padStart(2, "0");   // Ortszeit (für die Zuordnung zur Session)
    const st = `${j.getFullYear()}-${z(j.getMonth() + 1)}-${z(j.getDate())}-${z(j.getHours())}-${z(j.getMinutes())}-${z(j.getSeconds())}`;
    ablegen("screenshot", bilder.map((f, i) => new File([f], `Screenshot ${st}${i ? "-" + i : ""}.${(f.type.split("/")[1] || "png").replace("jpeg", "jpg")}`, { type: f.type })));
  };
  document.addEventListener("paste", _mnPaste);
  // Dateien: Thema/Session ändern, löschen, auswerten
  $$("[data-datei]", t).forEach(el => {
    const id = el.dataset.datei;
    $$("[data-dk]", el).forEach(inp => {
      const evt = inp.tagName === "SELECT" ? "onchange" : "oninput";
      let tt;
      inp[evt] = () => { clearTimeout(tt); tt = setTimeout(async () => {
        await tryApi("PUT", `/api/audits/${a.id}/eigene/datei/${id}`, { [inp.dataset.dk]: inp.value }); zeigeGespeichert();
        if (inp.dataset.dk === "session") neu(); }, inp.tagName === "SELECT" ? 0 : 600); };
    });
  });
  $$("[data-teilweg]", t).forEach(b => b.onclick = async () => {
    await tryApi("POST", `/api/audits/${a.id}/eigene/transkriptteil-entfernen`, { session: cur.id, quelle: +b.dataset.teilweg }); neu(); planSync();
  });
  $$("[data-dweg]", t).forEach(b => b.onclick = async () => {
    const r = await tryApi("POST", `/api/audits/${a.id}/eigene/${b.dataset.dweg}/loeschen`);
    if (r) toast("Gelöscht. Die Datei liegt im Papierkorb der App (Datenordner/eigene/…/entfernt)."); neu(); planSync();
  });
  if ($("#mn-alle-auswerten")) {
    const b = $("#mn-alle-auswerten");
    if (jobLaeuft(`alle-auswerten-${a.id}`)) { b.disabled = true; b.textContent = "Wird im Hintergrund ausgewertet …"; }
    b.onclick = async () => {
      b.disabled = true; b.textContent = "Wird im Hintergrund ausgewertet …";
      $$("[data-analyse]", t).forEach(x => x.disabled = true);
      let r;
      try { r = await apiJob("POST", `/api/audits/${a.id}/eigene/transkripte/alle-auswerten`, {}, `Alle Transkripte auswerten (${transkripte.length})`, `alle-auswerten-${a.id}`); }
      catch (e) { toast(e.message, true, 10000); neu(); return; }
      toast(`${r.ok} von ${r.gesamt} Transkript(en) ausgewertet und in die Auditnotizen geschrieben, ${r.vorschlaege} mögliche Feststellung(en)${r.modus === "stichwort" ? " (Stichwortsuche, ohne KI)" : ""}, ${r.screenshots} Screenshot(s) Sessions zugeordnet.`
        + (r.hinweise.length ? " " + r.hinweise.join(" ") : "") + (r.fehler.length ? " Fehler: " + r.fehler.join("; ") : ""), !!r.fehler.length, 12000);
      neu(); planSync();
    };
  }
  // Ben (15.12.2026): ausgewerteten Text im Pop-up zeigen
  $$("[data-ergebnis]", t).forEach(b => b.onclick = () => {
    const d = D.dateien.find(x => String(x._id) === b.dataset.ergebnis) || {}, e = d.auswertung || {};
    const dlg = $("#modal"), form = $("#modal-form");
    const ses = (e.sessions || []).slice().sort((x, y) => String(x.nr || "~").localeCompare(String(y.nr || "~"), "de", { numeric: true }));
    form.innerHTML = `<h2 style="margin-top:0">Auswertung: ${esc(d.name || "Transkript")}</h2>
      <p class="muted klein">${d.analysiert_am ? "ausgewertet " + esc(deDatum(d.analysiert_am)) + (d.modus === "claude" ? " (Claude)" : d.modus === "stichwort" ? " (Stichwortsuche)" : " (lokale KI)") : ""}
        · So hat die KI den Text geliefert; in den Sessions kannst du ihn weiter bearbeiten.</p>
      ${(e.privat_ausgelassen || []).length ? `<div class="hinweis info klein">Private Gesprächsteile ohne Auditbezug wurden nicht übernommen: ${(e.privat_ausgelassen).map(esc).join(", ")}</div>` : ""}
      <div style="max-height:60vh;overflow:auto">
      ${ses.length ? ses.map(x => `<h3 style="margin:12px 0 4px">${esc(x.nr ? "Session " + x.nr : "Allgemein")}${x.thema && x.nr ? ": " + esc(x.thema) : ""}</h3>
        <div style="white-space:pre-wrap">${esc(x.notiz || "–")}</div>
        ${(x.dokumente || []).length ? `<div class="klein muted" style="margin-top:4px">Eingesehene Dokumente:<ul>${x.dokumente.map(y => `<li>${esc(y)}</li>`).join("")}</ul></div>` : ""}`).join("")
        : `<p class="muted">Keine Notizen (ohne KI werden nur mögliche Feststellungen vorgeschlagen).</p>`}
      ${(e.feststellungen || []).length ? `<h3 style="margin:16px 0 4px">Mögliche Feststellungen</h3><ul>${e.feststellungen.map(f => `<li><b>${esc(f.einstufung || "")}</b>${f.session ? ` <span class="muted klein">(Session ${esc(f.session)})</span>` : ""}: ${esc(f.sachverhalt)}</li>`).join("")}</ul>` : ""}
      </div>
      <div class="row" style="margin-top:12px"><button type="button" class="sekundaer" id="erg-kopieren">Text kopieren</button><span class="spacer"></span><button value="ok">Schließen</button></div>`;
    $("#erg-kopieren", form).onclick = async () => {
      const txt = ses.map(x => `${x.nr ? "Session " + x.nr + (x.thema ? ": " + x.thema : "") : "Allgemein"}\n${x.notiz || ""}`
        + ((x.dokumente || []).length ? "\nEingesehene Dokumente:\n" + x.dokumente.map(y => "- " + y).join("\n") : "")).join("\n\n");
      try { await navigator.clipboard.writeText(txt); toast("Kopiert."); } catch (_) { toast("Kopieren nicht möglich.", true); }
    };
    dlg.onclose = null;
    dlg.returnValue = "";
    dlg.showModal();
  });
  $$("[data-analyse]", t).forEach(b => {
    if (jobLaeuft(`analyse-${b.dataset.analyse}`)) { b.disabled = true; b.textContent = "Wird ausgewertet …"; }
  });
  $$("[data-analyse]", t).forEach(b => b.onclick = async () => {
    b.disabled = true; b.textContent = "Wird ausgewertet …";
    const name = (D.dateien.find(d => String(d._id) === b.dataset.analyse) || {}).name || "Transkript";
    let r = null;
    try { r = await apiJob("POST", `/api/audits/${a.id}/eigene/transkripte/${b.dataset.analyse}/analysieren`, {}, `Transkript auswerten: ${name}`, `analyse-${b.dataset.analyse}`); }
    catch (e) { toast(e.message, true, 10000); }
    if (r) toast(r.modus !== "stichwort" ? `Inhalte ${r.sessions} Session(s) zugeordnet und in die Auditnotizen geschrieben, ${r.vorschlaege} mögliche Feststellung(en), ${r.screenshots || 0} Screenshot(s) zugeordnet. ${(r.hinweise || []).join(" ")}`
      : `${r.vorschlaege} mögliche Feststellung(en) erzeugt. ${r.hinweise[0] || ""}`, false, 9000);
    neu(); planSync();
  });
  // Vorschläge
  $$("[data-vor]", t).forEach(el => {
    const id = el.dataset.vor;
    $$("[data-vk]", el).forEach(inp => {
      let tt;
      inp[inp.tagName === "SELECT" ? "onchange" : "oninput"] = () => { clearTimeout(tt); tt = setTimeout(async () => {
        await tryApi("PUT", `/api/audits/${a.id}/eigene/vorschlaege/${id}`, { [inp.dataset.vk]: inp.value === "allgemein" && inp.dataset.vk === "session" ? "" : inp.value }); zeigeGespeichert();
        if (inp.dataset.vk === "session") neu();
        // Einstufung gewechselt (z. B. NC → VP): Text mit dem Prompt der neuen Einstufung neu formulieren, Normbezug bleibt (Ben, 14.12.2026)
        if (inp.dataset.vk === "einstufung") {
          const ta = $('[data-vk="sachverhalt"]', el), nb = $('[data-vk="normbezug"]', el), nw = $('[data-vk="nachweis"]', el);
          if (!ta || !ta.value.trim()) return;
          ta.disabled = true; const alt = ta.value; ta.value = "✨ wird für die neue Einstufung neu formuliert …";
          try {
            const r = await api("POST", `/api/audits/${a.id}/ki/formulieren`, { art: "feststellung", text: alt,
              kontext: { einstufung: inp.value, normbezug: nb ? nb.value : "", nachweis: nw ? nw.value : "" } });
            ta.value = r.text;
            await tryApi("PUT", `/api/audits/${a.id}/eigene/vorschlaege/${id}`, { sachverhalt: r.text }); zeigeGespeichert();
          } catch (e) { ta.value = alt; toast(`Neu formulieren nicht möglich: ${e.message}`, true, 7000); }
          ta.disabled = false;
        } }, inp.tagName === "SELECT" ? 0 : 600); };
    });
  });
  $$("[data-vweg]", t).forEach(b => b.onclick = async () => { await tryApi("POST", `/api/audits/${a.id}/eigene/${b.dataset.vweg}/loeschen`); neu(); });
  $$("[data-validieren]", t).forEach(b => b.onclick = async () => {
    b.disabled = true;
    const r = await tryApi("POST", `/api/audits/${a.id}/eigene/vorschlaege/${b.dataset.validieren}/validieren`);
    if (!r) { b.disabled = false; return; }
    await neu();
    if (S.audit && S.audit.phase === "angelegt") ladeDokReiter();
    if (r.zusammengefuehrt_mit) toast(`Inhaltlich schon erfasst: mit Feststellung ${r.zusammengefuehrt_mit} zusammengeführt (Normbezug/Nachweis ergänzt).`, false, 7000);
    else if (r.auswirkung) zeigeEintragAuswirkung("Feststellung übernommen", r.auswirkung); else toast("Als Feststellung übernommen.");
  });
  $("#mn-vor-neu").onclick = async () => {
    await tryApi("POST", `/api/audits/${a.id}/eintraege`, { art: "vorschlag", daten: { sachverhalt: "", einstufung: "Anmerkung", normbezug: "", session: cur.id === "allgemein" ? "" : cur.id, status: "offen", quelle_name: "eigene Eingabe" } });
    await neu(); const l = $$(".mn-vor textarea", t).pop(); if (l) l.focus();
  };
  $("#mn-fs-zusammen").onclick = async () => {
    const b = $("#mn-fs-zusammen"); b.disabled = true; b.textContent = "Wird zusammengeführt …";
    let r = null;
    try { r = await apiJob("POST", `/api/audits/${a.id}/eigene/konsolidieren`, { nur_feststellungen: true }, "Mögliche Feststellungen zusammenführen", `fs-zusammen-${a.id}`); }
    catch (e) { toast(e.message, true, 10000); }
    b.disabled = false; b.textContent = "⇄ Zusammenführen";
    if (r) konsolidierungZeigen(r, D, neu);
  };
  $("#mn-konsolidieren").onclick = async () => {
    const b = $("#mn-konsolidieren"); b.disabled = true; b.textContent = "Wird konsolidiert …";
    let r = null;
    try { r = await apiJob("POST", `/api/audits/${a.id}/eigene/konsolidieren`, {}, "Notizen konsolidieren", `konsolidieren-${a.id}`); }
    catch (e) { toast(e.message, true, 10000); }
    b.disabled = false; b.textContent = "⇄ Konsolidieren";
    if (r) konsolidierungZeigen(r, D, neu);
  };
}

function konsolidierungZeigen(r, D, fertig) {
  const dlg = $("#modal"), form = $("#modal-form");
  const vText = id => (D.vorschlaege.find(v => v._id === id) || {}).sachverhalt || "";
  if (!r.sessions.length && !r.feststellungen.length) {
    toast(r.modus !== "stichwort" ? "Nichts zu konsolidieren." : "Keine doppelten Feststellungen gefunden. " + (r.hinweis || ""), false, 7000);
    return;
  }
  form.innerHTML = `<h2 style="margin-top:0">Konsolidierung prüfen</h2>
    ${r.hinweis ? `<p class="muted klein">${esc(r.hinweis)}</p>` : ""}
    <p class="klein">Nur angehakte Vorschläge werden übernommen. Die bisherigen Fassungen bleiben gespeichert.</p>
    ${r.sessions.length ? `<h3>Auditnotizen (${r.sessions.length})</h3>${r.sessions.map((s, i) => `<div class="mn-kons"><label class="row" style="gap:6px"><input type="checkbox" data-ks="${i}" checked><b>${esc(s.label)}</b></label>
      <div class="mn-vergleich"><div><span class="muted klein">bisher</span><pre>${esc(s.alt || "–")}</pre></div><div><span class="muted klein">neu</span><pre>${esc(s.neu)}</pre></div></div></div>`).join("")}` : ""}
    ${r.feststellungen.length ? `<h3>Feststellungen (${r.feststellungen.length})</h3>${r.feststellungen.map((f, i) => `<div class="mn-kons"><label class="row" style="gap:6px"><input type="checkbox" data-kf="${i}" checked>
      <b>${esc(f.einstufung)}</b> ${esc(f.normbezug || "")}</label><p>${esc(f.sachverhalt)}</p>
      ${f.ids.length > 1 ? `<p class="muted klein">fasst ${f.ids.length} Vorschläge zusammen:</p><ul class="klein muted">${f.ids.map(id => `<li>${esc(vText(id).slice(0, 160))}</li>`).join("")}</ul>` : ""}</div>`).join("")}` : ""}
    <div class="row" style="margin-top:12px"><span class="spacer"></span><button value="abbrechen" class="sekundaer">Abbrechen</button><button value="ok">Übernehmen</button></div>`;
  dlg.onclose = async () => {
    if (dlg.returnValue !== "ok") return;
    const sessions = r.sessions.filter((_, i) => $(`[data-ks="${i}"]`, form).checked);
    const feststellungen = r.feststellungen.filter((_, i) => $(`[data-kf="${i}"]`, form).checked);
    const res = await tryApi("POST", `/api/audits/${S.audit.id}/eigene/konsolidieren/uebernehmen`, { sessions, feststellungen });
    if (res) toast(`Übernommen: ${res.sessions} Notiz(en), ${res.feststellungen} Feststellung(en).`);
    fertig();
  };
  dlg.returnValue = "";
  dlg.showModal();
}

/* ---------------------------------------------------------------- altes Word-Format (.doc mit Endung .docx) umwandeln */
async function inDocxUmwandeln(aid, did, knopf, fertig) {
  if (!confirm("Datei in ein echtes .docx umwandeln?\n\nDas Original wird vorher unter .auditmanager/sicherungen gesichert. Bitte das Dokument in Word schließen.")) return;
  const text = knopf ? knopf.textContent : "";
  if (knopf) { knopf.disabled = true; knopf.textContent = "Wird umgewandelt … (bis zu 2 Min.)"; }
  try {
    const r = await api("POST", `/api/audits/${aid}/dokumente/${did}/in-docx`);
    toast(r.unveraendert ? "Die Datei ist bereits ein .docx." : `Umgewandelt (mit ${r.mit}). Original gesichert: ${r.sicherung}${r.hinweis ? " " + r.hinweis : ""}`, false, 10000);
    if (fertig) fertig();
    ladeDokReiter();
  } catch (e) { toast(e.message, true, 8000); }
  finally { if (knopf) { knopf.disabled = false; knopf.textContent = text; } }
}

/* ---------------------------------------------------------------- PDF aus Word erzeugen */
async function pdfErzeugen(aid, did, knopf, modus = "") {
  const text = knopf ? knopf.textContent : "";
  if (knopf) { knopf.disabled = true; knopf.textContent = "PDF wird erzeugt …"; }
  let r;
  try { r = await apiJob("POST", `/api/audits/${aid}/dokumente/${did}/pdf`, { modus }, "PDF erzeugen", `pdf-${did}`); }
  catch (e) { toast(e.message, true, 8000); return; }
  finally { if (knopf) { knopf.disabled = false; knopf.textContent = text; } }
  if (r.existiert) {  // immer nachfragen: überschreiben oder beide behalten
    const dlg = $("#modal"), form = $("#modal-form");
    form.innerHTML = `<h2 style="margin-top:0">PDF existiert bereits</h2>
      <p>Im Dokumentordner liegt schon <b>${esc(r.name)}</b>.</p>
      <p class="muted klein">„Überschreiben“ sichert die alte PDF vorher unter .auditmanager/sicherungen. „Beide behalten“ legt die neue PDF als <b>${esc(r.neuer_name)}</b> ab.</p>
      <div class="row"><span class="spacer"></span><button value="abbrechen" class="sekundaer">Abbrechen</button>
        <button value="beide" class="sekundaer">Beide behalten</button><button value="ueberschreiben">Überschreiben</button></div>`;
    dlg.onclose = () => { if (["beide", "ueberschreiben"].includes(dlg.returnValue)) pdfErzeugen(aid, did, knopf, dlg.returnValue); };
    dlg.returnValue = "";
    dlg.showModal();
    return;
  }
  toast(`PDF erzeugt: ${r.name} (mit ${r.mit})${r.sicherung ? " – alte PDF gesichert" : ""}${r.hinweis ? ". " + r.hinweis : ""}`, false, 7000);
}

/* ---------------------------------------------------------------- Dokument-Reiter */
const kurzName = d => d.replace(/\.docx$/i, "").replace(/^.*\//, "");
const reiterName = d => { const k = kurzName(d), m = k.match(/^(\S+)\s+-\s+(.+)$/); return m ? m[2] : k; };
const prozent = (g, t) => t ? Math.round(100 * g / t) : 100;

async function ladeDokReiter() {
  const a = S.audit;
  let liste;
  try { liste = await api("GET", `/api/audits/${a.id}/fuellstand`); } catch (e) { return; }
  const nav = $("#doktabs");
  if (!nav || !S.audit || S.audit.id !== a.id) return;
  nav.innerHTML = (liste.length ? liste.map(d => {
    const pz = prozent(d.gefuellt, d.gesamt);
    return `<a href="#/audit/${a.id}/dok-${d.id}" class="${S.tab === "dok-" + d.id ? "aktiv" : ""}" title="${esc(d.datei)}: ${d.gefuellt} von ${d.gesamt} Feldern ausgefüllt">
      ${esc(reiterName(d.datei))}<span class="badge ${pz === 100 ? "ok" : pz >= 60 ? "warn" : "err"}">${pz} %</span></a>`;
  }).join("") : `<span class="muted klein">Keine bearbeitbaren Word-Dokumente im Auditordner.</span>`);
  // Ben (18.12.2026): ISO-27001-Checkliste (Excel) als Reiter neben den Dokumenten (CF33 …), nur DQS
  if (zertstelle() === "DQS") {
    let ck = null;
    try { ck = await api("GET", `/api/audits/${a.id}/iso-checkliste/stand`); } catch (e) { ck = null; }
    if (ck && ck.datei && $("#doktabs") && S.audit && S.audit.id === a.id) {
      const pz = prozent(ck.gefuellt, ck.gesamt);
      const leer = $(".muted.klein", nav); if (leer && !liste.length) leer.remove();
      nav.insertAdjacentHTML("beforeend", `<a href="#/audit/${a.id}/iso27001" class="${S.tab === "iso27001" ? "aktiv" : ""}" title="${esc(ck.datei)}: ${ck.gefuellt} von ${ck.gesamt} Pflichtfeldern ausgefüllt">
        ISO 27001-Checkliste<span class="badge ${pz === 100 ? "ok" : pz >= 60 ? "warn" : "err"}">${pz} %</span></a>`);
    } else if ($("#doktabs") && S.audit && S.audit.id === a.id) {   // Ben (20.12.2026): bei DQS immer da, Erzeugen im Reiter
      const leer = $(".muted.klein", nav); if (leer && !liste.length) leer.remove();
      nav.insertAdjacentHTML("beforeend", `<a href="#/audit/${a.id}/iso27001" class="erz-offen ${S.tab === "iso27001" ? "aktiv" : ""}" title="Noch nicht erzeugt – im Reiter anlegen">ISO 27001-Checkliste</a>`);
    }
  }
  let erz = [];
  try { erz = await api("GET", `/api/audits/${a.id}/erzeugt`); } catch (e) { erz = []; }
  if (erz.length && $("#doktabs") && S.audit && S.audit.id === a.id) {
    const leer = $(".muted.klein", nav); if (leer) leer.remove();
    nav.querySelectorAll("a[data-erz]").forEach(x => x.remove());
    nav.insertAdjacentHTML("beforeend", erz.map(x => `<a data-erz="${esc(x.key)}" href="#/audit/${a.id}/erz-${esc(x.key)}" class="${x.anzahl ? "" : "erz-offen "}${S.tab === "erz-" + x.key ? "aktiv" : ""}"
      title="${x.anzahl ? esc(x.dateien.map(d => d.name).join(", ")) : "Noch nicht erzeugt – im Reiter erzeugen"}">${esc(x.titel)}${x.anzahl > 1 ? `<span class="badge">${x.anzahl}</span>` : ""}</a>`).join(""));
  }
  if (S.audit && S.audit.id === a.id) vetoAbzeichen(a.id);   // offene Veto-Punkte je Reiter (Ben, 20.12.2026)
}

const QUELLE = {
  stammdaten: ["info", "Stammdatenblatt", "Gilt für alle Dokumente des Audits"],
  abgeleitet: ["", "vorausgefüllt", "Aus dem Stammdatenblatt vorausgefüllt – eine Änderung hier gilt nur für dieses Dokument"],
  feststellungen: ["", "aus Feststellungen", "Wird aus den Feststellungen berechnet"],
  standorte: ["info", "Standorte", "Aus der Standortliste im Stammdatenblatt"],
  auditplanung: ["info", "Auditplanung", "Aus der Auditplanung berechnet (Remote-Anteil) – eine Änderung hier gilt nur für dieses Dokument"],
  dokument: ["", "", ""],
};

/* „n.A.“ (nicht anwendbar): Feld bleibt leer, gilt aber als bearbeitet */
const einzelwahlGruppe = n => { const m = /^(CF33_[KZ]\d)_[0-3]$/.exec(n) || /^(CF33_S2_(?:Gruende|MS|Plan))(?:Ja|Nein)$/.exec(n); return m ? m[1] : null; };
const naErlaubt = f => !f.nur_lesen && f.typ !== "checkbox" && f.quelle !== "feststellungen" && f.quelle !== "standorte";
const naKnopf = (name, an, aus) => aus ? "" :
  `<button type="button" class="na-btn${an ? " an" : ""}" data-na="${esc(name)}" title="${an ? "n.A. aufheben" : "Nicht anwendbar: Feld bleibt leer, gilt aber als bearbeitet"}">n.A.</button>`;

// Ben (17.12.2026): Zielkonflikte aus dem Dokumentenimport im Dokument entscheiden – A = Auditdoku bleibt, B = Upload
function ikWert(w, typ) {
  if (typ === "checkbox" || typeof w === "boolean") return w ? "☒ ja" : "☐ nein";
  if (typ === "reihenfolge") return String(w ?? "").split(" → ").map((x, i) => `${i + 1}. ${x}`).join("   ");
  const t = String(w ?? "").trim();
  if (!t) return "(leer)";
  return t.length > 140 ? t.slice(0, 140) + " …" : t;
}
function ikKnoepfe(k, typ) {
  return `<span class="ik-wahl" data-ik="${k.id}"><span class="badge warn" title="Zielkonflikt aus dem Import${k.quelle ? ": " + esc(k.quelle) : ""}">⇄ Zielkonflikt</span>
    <button type="button" class="klein sekundaer${typ === "reihenfolge" ? " lang" : ""}" data-ik-wahl="a" title="Auditdoku bleibt">A Auditdoku: „${esc(ikWert(k.a, typ))}“</button>
    <button type="button" class="klein${typ === "reihenfolge" ? " lang" : ""}" data-ik-wahl="b" title="Wert aus dem Upload${k.quelle ? " (" + esc(k.quelle) + ")" : ""} übernehmen">B Upload: „${esc(ikWert(k.b, typ))}“</button></span>`;
}

function dokFeldHtml(f) {
  const id = `df_${f.name}`;
  const attr = `id="${id}" data-n="${esc(f.name)}" ${f.nur_lesen ? "disabled" : ""}`;
  const v = f.wert ?? "";
  let input;
  if (f.typ === "checkbox") {
    input = `<label class="row" style="gap:6px;color:var(--text);font-size:14px"><input type="checkbox" ${attr} ${v ? "checked" : ""}> ja</label>`;
  } else if (f.typ === "auswahl") {
    const opts = f.optionen || [];
    input = `<select ${attr}>${opts.includes(v) ? "" : `<option selected>${esc(v)}</option>`}${opts.map(o => `<option ${o === v ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
  } else if (f.typ === "datum") {
    input = datumInput(attr, v);
  } else if (String(v).length > 60 || String(v).includes("\n") || /bemerkung|sachverhalt|kommentar|ergänzung|vereinbarung|besonderheit|nachweis/i.test(f.name + f.label)) {
    input = `<textarea ${attr} rows="3">${esc(v)}</textarea>`;
  } else {
    input = `<input ${attr} value="${esc(v)}" ${f.typ === "zahl" ? 'inputmode="decimal"' : ""}>`;
  }
  const [cls, txt, tip] = QUELLE[f.quelle] || QUELLE.dokument;
  const badge = txt ? ` <span class="badge ${cls}" title="${esc(tip)}">${txt}</span>` : "";
  const pr = f.pruefung ? ` <span class="badge err" title="Word und App weichen ab – Reiter „Dokumente & Synchronisierung“">prüfen</span>` : "";
  const breit = input.startsWith("<textarea") ? " breit" : "";
  if (f.na) input = input.replace(/^<(input|textarea)/, '<$1 placeholder="n.A."');
  return `<div class="feld${f.leer ? " unausgefuellt" : ""}${f.na ? " na" : ""}${f.importkonflikt ? " ik" : ""}${breit}" data-feld="${esc(f.name)}">
    <label for="${id}" title="Feldname in Word: ${esc(f.name)}">${esc(f.label)}${badge}${pr}${naKnopf(f.name, f.na, !naErlaubt(f))}</label>${input}
    ${f.hilfe ? `<div class="muted klein">${esc(f.hilfe)}</div>` : ""}
    ${f.importkonflikt ? `<div class="ik-feld">${ikKnoepfe(f.importkonflikt, f.typ)}</div>` : ""}</div>`;
}

function vsControl(f) {
  /* Eingabefeld direkt in der Dokumentvorschau */
  const v = f.wert ?? "";
  let el;
  if (f.typ === "checkbox") {
    el = document.createElement("input"); el.type = "checkbox"; el.checked = !!v;
  } else if (f.typ === "auswahl") {
    el = document.createElement("select");
    const opts = f.optionen || [];
    el.innerHTML = (opts.includes(v) ? "" : `<option selected>${esc(v)}</option>`) + opts.map(o => `<option ${o === v ? "selected" : ""}>${esc(o)}</option>`).join("");
  } else if (f.typ === "datum") {
    el = document.createElement("input"); el.value = deDatum(v); el.placeholder = "TT.MM.JJJJ"; el.dataset.datum = "1"; el.size = 10;
  } else if (String(v).length > 50 || String(v).includes("\n")) {
    el = document.createElement("textarea"); el.value = v; el.rows = Math.min(8, Math.max(2, String(v).split("\n").length + Math.floor(String(v).length / 70)));
  } else {
    el = document.createElement("input"); el.value = v; el.size = Math.max(6, Math.min(60, String(v).length + 2));
    el.oninput = () => (el.size = Math.max(6, Math.min(60, el.value.length + 2)));
  }
  el.className = "vs-in" + (f.na ? " ist-na" : "");
  if (f.na && el.tagName !== "SELECT" && el.type !== "checkbox") el.placeholder = "n.A.";
  el.dataset.n = f.name;
  el.title = f.label + (f.quelle === "stammdaten" ? " – Stammdatenblatt, gilt für alle Dokumente" : "");
  if (f.karte && f.hilfe) el.title = f.label + " – " + f.hilfe;
  if (f.nur_lesen) { el.disabled = true; el.title = f.label + " – " + (f.hilfe || "wird aus den Feststellungen berechnet"); }
  return el;
}

async function tabDokument(t, did) {
  const a = S.audit;
  t.innerHTML = `<div class="muted">Dokument wird gelesen …</div>`;
  let v;
  try { v = await api("GET", `/api/audits/${a.id}/dokumente/${did}/felder`); }
  catch (e) {
    t.innerHTML = `<div class="card">${esc(e.message)}${e.details && e.details.umwandeln ? `<div class="row" style="margin-top:10px"><span class="spacer"></span><button id="dok-umwandeln">In .docx umwandeln</button></div>` : ""}</div>`;
    if ($("#dok-umwandeln")) $("#dok-umwandeln").onclick = () => inDocxUmwandeln(a.id, did, $("#dok-umwandeln"), () => tabDokument(t, did));
    return;
  }
  const opt = { nurLeer: localStorage.getItem("nurLeer") === "1", alle: localStorage.getItem("alleStandards") === "1",
    ansicht: localStorage.getItem("dokAnsicht") || "dokument" };
  t.innerHTML = `<div id="dok-kopf"></div><div id="dok-logo"></div><div class="dok-split"><div id="dok-felder"></div>
    <div class="vorschau-rahmen"><div class="vorschau-titel">Dokument <span class="muted klein">– Felder direkt hier ausfüllen; Änderungen gehen sofort in die Word-Datei</span></div>
    <div id="dok-vorschau" class="vorschau"><div class="muted">Dokument wird aufgebaut …</div></div></div></div>`;
  if (zertstelle() !== "DQS" && /A00F261/i.test(v.datei || "")) logoAblage($("#dok-logo", t));   // Zertifikatsbestellung (Ben, 15.12.2026)
  const vs = $("#dok-vorschau");
  const split = $(".dok-split", t);
  const setzeAnsicht = () => {
    split.classList.toggle("nur-dokument", opt.ansicht === "dokument");
    split.classList.toggle("ohne", opt.ansicht === "liste");
  };
  setzeAnsicht();
  const markiere = (n, scroll) => {
    $$(".ff.aktiv", vs).forEach(x => x.classList.remove("aktiv"));
    const hits = $$(`.ff[data-n="${CSS.escape(n)}"]`, vs);
    hits.forEach(x => x.classList.add("aktiv"));
    if (scroll && hits[0] && opt.ansicht === "beides") {
      const top = hits[0].getBoundingClientRect().top - vs.getBoundingClientRect().top + vs.scrollTop;
      vs.scrollTo({ top: top - vs.clientHeight / 3, behavior: "smooth" });
    }
  };
  let aktivFeld = null;

  // Fokus über ein Neuzeichnen hinweg merken (Feldname + Vorkommen + Bereich)
  const merkeFokus = () => {
    const el = document.activeElement;
    if (!el || !el.dataset || !el.dataset.n) return null;
    const imDok = vs.contains(el);
    const alle = $$(`${imDok ? "#dok-vorschau" : "#dok-felder"} [data-n="${CSS.escape(el.dataset.n)}"]`);
    return { n: el.dataset.n, i: alle.indexOf(el), imDok };
  };
  const setzeFokus = f => {
    if (!f) return;
    const alle = $$(`${f.imDok ? "#dok-vorschau" : "#dok-felder"} [data-n="${CSS.escape(f.n)}"]`);
    const el = alle[f.i] || alle[0];
    if (el) el.focus({ preventScroll: true });
  };

  const speichere = async (name, el) => {
    let wert = el.type === "checkbox" ? el.checked : el.value;
    if (el.dataset.datum) {
      const iso = isoAusDe(el.value);
      if (iso === null) return toast(`Ungültiges Datum „${el.value}“ – bitte TT.MM.JJJJ.`, true, 6000);
      wert = iso;
    }
    if (!S.audit || S.audit.id !== a.id) return toast("Audit wurde gewechselt – nicht gespeichert.", true);
    const alt = v.felder.find(f => f.name === name);
    if (alt && (alt.typ === "checkbox" ? !!alt.wert === wert : String(alt.wert ?? "") === String(wert))) return;
    const werte = { [name]: wert };
    // Einzelwahl in Kästchengruppen (DQS CF33: Bewertung 0–3, Ja/Nein): andere Kästchen der Gruppe abhaken
    const gruppe = einzelwahlGruppe(name);
    if (wert === true && gruppe) v.felder.filter(f => f.name !== name && f.wert && einzelwahlGruppe(f.name) === gruppe).forEach(f => werte[f.name] = false);
    await sende({ werte });
  };
  const setzeNA = async (name) => {
    const f = v.felder.find(x => x.name === name);
    await sende({ na: { [name]: !(f && f.na) } });
  };
  const sende = async (body) => {
    try {
      const r = await api("PUT", `/api/audits/${a.id}/dokumente/${did}/felder`, body);
      v = r.ansicht;
      const s_ = r.sync;
      if (s_ && s_.status && s_.status.startsWith("wartet")) toast("Dokument ist in Word geöffnet – wird nach dem Schließen geschrieben.", false, 5000);
      else toast("Gespeichert und ins Dokument geschrieben.");
      const fokus = merkeFokus();
      zeichne();
      await ladeVorschau();
      setzeFokus(fokus);
      ladeDokReiter();
      if (r.auswirkung) { S.audit = await api("GET", `/api/audits/${a.id}`); zeigeAuswirkung(r.auswirkung); }
    } catch (e) { toast(e.message, true, 6000); }
  };

  const entscheide = async (id, wahl) => {
    try {
      const r = await api("POST", `/api/audits/${a.id}/importkonflikte/${id}`, { wahl });
      v = await api("GET", `/api/audits/${a.id}/dokumente/${did}/felder`);
      toast((wahl === "a" ? "Auditdoku bleibt." : "Upload übernommen und ins Dokument geschrieben.")
        + (r.offen ? ` Noch ${r.offen} Zielkonflikt(e) offen.` : " Alle Zielkonflikte entschieden."));
      zeichne();
      await ladeVorschau();
      ladeDokReiter();
    } catch (e) { toast(e.message, true, 8000); }
  };

  const ladeVorschau = async () => {
    if (opt.ansicht === "liste") return;
    try {
      const r = await api("GET", `/api/audits/${a.id}/dokumente/${did}/vorschau`);
      const st = vs.scrollTop, wy = window.scrollY;
      vs.innerHTML = r.html;
      const fm = Object.fromEntries(v.felder.map(f => [f.name, f]));
      $$(".vs-body .ff[data-n]", vs).forEach(sp => {
        const f = fm[sp.dataset.n];
        if (!f) { sp.classList.remove("leer"); sp.classList.add("fremd"); return; }   // z. B. Felder des Veto-Prüfers
        const el = vsControl(f);
        sp.textContent = "";
        sp.appendChild(el);
        if (naErlaubt(f)) {
          sp.insertAdjacentHTML("beforeend", naKnopf(f.name, f.na, false));
          sp.lastElementChild.onclick = ev => { ev.preventDefault(); setzeNA(f.name); };
        }
        sp.classList.toggle("ist-na", !!f.na);
        sp.classList.add("edit");
        if (f.leer && f.relevant) sp.classList.add("leer"); else sp.classList.remove("leer");
        el.onfocus = () => { aktivFeld = f.name; markiere(f.name, false); };
        el.onchange = () => speichere(f.name, el);
        sp.classList.toggle("ik", !!f.importkonflikt);
        if (f.importkonflikt && !sp.dataset.ikDa) {
          sp.dataset.ikDa = "1";
          sp.insertAdjacentHTML("beforeend", ikKnoepfe(f.importkonflikt, f.typ));
        }
      });
      $$("[data-ik-wahl]", vs).forEach(b => b.onclick = ev => { ev.preventDefault(); entscheide(+b.closest("[data-ik]").dataset.ik, b.dataset.ikWahl); });
      vs.scrollTop = st; window.scrollTo(0, wy);
      if (aktivFeld) markiere(aktivFeld, false);
      vetoMarkieren(v, vs);   // Punkte der Veto-Prüfer rot markieren (Ben, 20.12.2026)
    } catch (e) { vs.innerHTML = `<div class="muted">${esc(e.message)}</div>`; }
  };

  const zeichne = () => {
    const pz = prozent(v.gefuellt, v.gesamt);
    const sichtbar = v.felder.filter(f => (opt.alle || f.relevant) && (!opt.nurLeer || f.leer));
    const gruppen = [];
    for (const f of sichtbar) {
      let g = gruppen.find(x => x.name === f.abschnitt);
      if (!g) gruppen.push(g = { name: f.abschnitt, felder: [] });
      g.felder.push(f);
    }
    const scroll = window.scrollY;
    // Reiter-Badge dieses Dokuments sofort an den aktuellen Füllstand angleichen
    const badge = document.querySelector(`#doktabs a[href$="/dok-${did}"] .badge`);
    if (badge) { badge.textContent = `${pz} %`; badge.className = `badge ${pz === 100 ? "ok" : pz >= 60 ? "warn" : "err"}`; }
    $("#dok-kopf").innerHTML = `<div class="card">
        <div class="row"><h3 style="margin:0">${esc(kurzName(v.datei))}</h3><span class="spacer"></span>
          <label class="row klein" style="gap:6px">Ansicht <select id="opt-ansicht" style="width:auto">
            <option value="dokument" ${opt.ansicht === "dokument" ? "selected" : ""}>Im Dokument bearbeiten</option>
            <option value="beides" ${opt.ansicht === "beides" ? "selected" : ""}>Feldliste + Dokument</option>
            <option value="liste" ${opt.ansicht === "liste" ? "selected" : ""}>Nur Feldliste</option></select></label>
          <button id="dok-pdf" title="PDF aus der Word-Datei erzeugen und neben dem Word-Dokument im Auditordner ablegen">📄 PDF erzeugen</button>
          <button class="ghost" id="dok-oeffnen">In Word öffnen</button></div>
        <div class="fuell"><div class="fuell-balken"><div style="width:${pz}%"></div></div>
          <b>${v.gefuellt} von ${v.gesamt}</b> Feldern ausgefüllt (${pz} %)${v.gefuellt < v.gesamt ? ` · <a href="#" id="naechstes-leer">zum nächsten leeren Feld</a>` : " ✓"}</div>
        <div class="row klein" style="gap:16px;margin-top:8px">
          ${opt.ansicht !== "dokument" ? `<label class="row" style="gap:6px"><input type="checkbox" id="opt-leer" ${opt.nurLeer ? "checked" : ""}> nur leere Felder</label>
          <label class="row" style="gap:6px"><input type="checkbox" id="opt-alle" ${opt.alle ? "checked" : ""}> auch Felder nicht gewählter Standards</label>` : ""}
          <span class="muted">Gelb = noch leer. Kontrollkästchen zählen nicht zum Füllstand. Felder aus dem Stammdatenblatt gelten für alle Dokumente. Vor jeder Änderung wird gesichert.</span></div>
        ${v.status && v.status !== "aktuell" ? `<div class="muted klein" style="margin-top:6px">Stand: ${esc(v.status)} – ${esc(v.meldung || "")}</div>` : ""}
      </div>
      ${(v.importkonflikte || []).length ? `<div class="card ik-banner"><b>⇄ ${v.importkonflikte.length} Zielkonflikt(e) aus dem Dokumentenimport</b>
        <span class="muted klein">– je Stelle wählen: <b>A</b> = Auditdoku bleibt, <b>B</b> = Wert aus dem Upload. Bis zur Wahl bleibt die Auditdoku unverändert. Im Dokument rot markiert.</span>
        <table class="kompakt" style="margin-top:6px"><tbody>${v.importkonflikte.map(k => `<tr><td>${k.feldname ? `<a href="#" data-ik-zeige="${esc(k.feldname)}">${esc(k.label || k.feld)}</a>` : esc(k.label || k.feld)}
            <div class="muted klein">${esc(k.abschnitt || "")}${k.quelle ? ` · aus ${esc(k.quelle)}` : ""}</div></td>
          <td>${ikKnoepfe(k, k.typ)}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
    $("#dok-felder").innerHTML = opt.ansicht === "dokument" ? "" : gruppen.length ? gruppen.map(g => {
        const leer = g.felder.filter(f => f.leer).length;
        const nurBerechnet = g.felder.every(f => f.quelle === "feststellungen");
        const inner = `<div class="grid">${g.felder.map(dokFeldHtml).join("")}</div>`;
        const kopf = `${esc(g.name)} ${leer ? `<span class="badge warn">${leer} leer</span>` : `<span class="badge ok">vollständig</span>`}`;
        return nurBerechnet ? `<details class="card"><summary><b>${kopf}</b> <span class="muted klein">(aus Feststellungen)</span></summary>${inner}</details>`
          : `<div class="card"><h3 style="margin-top:0">${kopf}</h3>${inner}</div>`;
      }).join("") : `<div class="card leer">${opt.nurLeer ? "Alle Felder sind ausgefüllt." : "Dieses Dokument enthält keine ausfüllbaren Felder."}</div>`;
    window.scrollTo(0, scroll);
    vetoKopf(v, $("#dok-kopf"), a.id, () => tabDokument(t, did));   // Punkte der Veto-Prüfer (Ben, 20.12.2026)
    if (opt.ansicht === "liste") vetoMarkieren(v, vs);
    if ($("#opt-leer")) $("#opt-leer").onchange = e => { opt.nurLeer = e.target.checked; localStorage.setItem("nurLeer", opt.nurLeer ? "1" : "0"); zeichne(); };
    if ($("#opt-alle")) $("#opt-alle").onchange = e => { opt.alle = e.target.checked; localStorage.setItem("alleStandards", opt.alle ? "1" : "0"); zeichne(); };
    $("#opt-ansicht").onchange = e => {
      opt.ansicht = e.target.value; localStorage.setItem("dokAnsicht", opt.ansicht);
      setzeAnsicht(); zeichne(); ladeVorschau();
    };
    $("#dok-oeffnen").onclick = () => tryApi("POST", `/api/audits/${a.id}/dokumente/${did}/oeffnen`);
    $("#dok-pdf").onclick = () => pdfErzeugen(a.id, did, $("#dok-pdf"));
    if ($("#naechstes-leer")) $("#naechstes-leer").onclick = e => {
      e.preventDefault();
      const el = opt.ansicht === "dokument" ? $(".ff.leer .vs-in:not([disabled])", vs)
        : $(".feld.unausgefuellt input, .feld.unausgefuellt select, .feld.unausgefuellt textarea", t);
      if (el) { el.scrollIntoView({ block: "center" }); el.focus(); } else toast("Keine leeren Felder sichtbar.");
    };
    $$("#dok-felder [data-n]").forEach(el => {
      el.onfocus = () => { aktivFeld = el.dataset.n; markiere(aktivFeld, true); };
      el.onchange = () => speichere(el.dataset.n, el);
    });
    $$("#dok-felder [data-na]").forEach(b => b.onclick = ev => { ev.preventDefault(); setzeNA(b.dataset.na); });
    $$("#dok-kopf [data-ik-wahl], #dok-felder [data-ik-wahl]").forEach(b => b.onclick = ev => { ev.preventDefault(); entscheide(+b.closest("[data-ik]").dataset.ik, b.dataset.ikWahl); });
    $$("#dok-kopf [data-ik-zeige]").forEach(x => x.onclick = ev => {
      ev.preventDefault();
      const ziel = $(`.ff[data-n="${CSS.escape(x.dataset.ikZeige)}"]`, vs) || $(`#dok-felder [data-feld="${CSS.escape(x.dataset.ikZeige)}"]`);
      if (ziel) { ziel.scrollIntoView({ behavior: "smooth", block: "center" }); markiere(x.dataset.ikZeige, false); }
    });
  };
  zeichne();
  ladeVorschau();
}

/* ---------------------------------------------------------------- Stammdatenblatt */
const ST_SPALTEN_BASIS = [["name", "Bezeichnung / Firmierung", 18], ["strasse", "Straße", 16], ["plz", "PLZ", 6], ["ort", "Ort", 12],
  ["land", "Land", 9], ["von", "Von", 9, "datum"], ["bis", "Bis", 9, "datum"], ["personen", "Personen", 6]];
const zahlDe = v => { const t = String(v ?? "").trim(); if (!t) return null; const n = parseFloat(t.includes(",") ? t.replace(/\./g, "").replace(",", ".") : t); return isNaN(n) ? null : n; };
const fmtH = n => (Math.round(n * 100) / 100).toLocaleString("de-DE", { maximumFractionDigits: 2 });
function stdAktiv(sd) {
  const out = [];
  for (let i = 1; i <= 4; i++) {
    let v = String(sd[`Standard${i}`] || "").trim();
    if (!v || /^[-–—.\s]*$/.test(v)) continue;
    if (/^sonstig/i.test(v)) v = String(sd[`Stand${i}`] || "").split(":")[0].trim() || v;
    out.push([i, v]);
  }
  return out;
}
// Ben (17.12.2026): Standort für Standard k relevant? Eigene Haken, sonst Stunden (ohne Stunden: alle) – wie standorte.relevant_fuer
function stRelevant(s, k) {
  if (s.zentrale) return true;
  if (s.standards_hand) return (s.standards || []).map(Number).includes(+k);
  const h = [1, 2, 3, 4].map(i => zahlDe(s[`dauer${i}`]) || 0);
  return h.some(x => x > 0) ? h[k - 1] > 0 : true;
}
function stSpalten(sd) {
  // DQS (Ben, 19.12.2026): AZ je Standort aus der DQS-Bestellung
  if (zertstelle() === "DQS") return [["az", "AZ", 8]].concat(ST_SPALTEN_BASIS, stdAktiv(sd).map(([i, n]) => [`dauer${i}`, `${n} (h)`, 6, "zahl"]));
  return ST_SPALTEN_BASIS.concat(stdAktiv(sd).map(([i, n]) => [`dauer${i}`, `${n} (h)`, 6, "zahl"]));
}
// Plausibilität: verteilte Auditzeit je Standard gegen die Beauftragung (ohne Stufe 1), Personen, Datum
function standortPruefung(sd, liste) {
  const stds = stdAktiv(sd);
  const zeilen = stds.map(([i, n]) => {
    const soll = zahlDe(sd[`Beauftragt_Audit${i}`]);
    const ist = liste.reduce((a, s) => a + (zahlDe(s[`dauer${i}`]) || 0), 0);
    const ok = soll == null ? null : Math.abs(ist - soll) < 0.01;
    return `<tr><td>${esc(n)}</td><td class="zahl">${soll == null ? "–" : fmtH(soll)}</td><td class="zahl">${fmtH(ist)}</td>
      <td>${ok == null ? `<span class="badge info">keine Beauftragung</span>` : ok ? `<span class="badge ok">✓</span>` : `<span class="badge err">${ist > soll ? "+" : ""}${fmtH(ist - soll)} h</span>`}</td></tr>`;
  });
  const sumSoll = stds.reduce((a, [i]) => a + (zahlDe(sd[`Beauftragt_Audit${i}`]) || 0), 0);
  const sumIst = liste.reduce((a, s) => a + stds.reduce((b, [i]) => b + (zahlDe(s[`dauer${i}`]) || 0), 0), 0);
  const hinweise = [];
  const pers = liste.reduce((a, s) => a + (zahlDe(s.personen) || 0), 0), ma = zahlDe(sd.Mitarbeiter);
  if (ma != null && pers && Math.abs(pers - ma) > 0.01) hinweise.push(`Personen an den Standorten (${fmtH(pers)}) ≠ Mitarbeiter im Geltungsbereich (${fmtH(ma)})`);
  liste.forEach((s, k) => {
    const h = stds.reduce((b, [i]) => b + (zahlDe(s[`dauer${i}`]) || 0), 0);
    const nm = s.zentrale ? "Sitz der Organisation" : `Standort ${k}`;
    if (!h) hinweise.push(`${nm} (${s.name || s.ort || "?"}): keine Auditzeit verteilt`);
    if (s.von && sd.Von && s.von < sd.Von) hinweise.push(`${nm}: Von liegt vor dem Auditbeginn`);
    if (s.bis && sd.Bis && s.bis > sd.Bis) hinweise.push(`${nm}: Bis liegt nach dem Auditende`);
  });
  return `<div class="card st-plausi"><h3 style="margin-top:0">Plausibilität Auditzeit je Standort</h3>
    <table><thead><tr><th>Standard</th><th>Beauftragt (h)</th><th>Verteilt (h)</th><th></th></tr></thead><tbody>${zeilen.join("")}
    <tr class="summe"><td><b>Gesamt</b></td><td class="zahl"><b>${fmtH(sumSoll)}</b></td><td class="zahl"><b>${fmtH(sumIst)}</b></td>
      <td>${Math.abs(sumIst - sumSoll) < 0.01 ? `<span class="badge ok">✓</span>` : `<span class="badge err">${sumIst > sumSoll ? "+" : ""}${fmtH(sumIst - sumSoll)} h</span>`}</td></tr></tbody></table>
    <p class="muted klein">Auditzeit ohne Stufe 1 lt. Beauftragung. Bei zusammengefassten Positionen stehen die Stunden beim ersten Standard.
      Im Stammdatenblatt-Dokument stehen unten immer die Gesamtsummen (Audit + Vor-/Nachbereitung).</p>
    ${hinweise.length ? `<ul class="klein warnliste">${hinweise.map(h => `<li>${esc(h)}</li>`).join("")}</ul>` : `<p class="klein ok-text">Keine Auffälligkeiten.</p>`}</div>`;
}

// Angaben je Standort für die Zertifikatsbestellung (A00F261, Karteikarten „Standort-Nr.“) – Ben, 14.12.2026
const ST_SPRACHE_VORGABE = { 1: "Deutsch", 2: "Englisch", 3: "" };
function standortZusatzHtml(s, i, kartenNr, spalten) {
  const v = k => esc(s[k] || "");
  const sprache = k => `<div class="st-spr"><div class="row" style="gap:10px;flex-wrap:wrap">
      <label>Sprache ${k}<input data-sa="sprache${k}" value="${v(`sprache${k}`)}" placeholder="${ST_SPRACHE_VORGABE[k] || "z. B. Französisch"}"></label>
      <label>PDF<select data-sa="pdf${k}"><option value=""></option>${["Ja", "Nein"].map(o => `<option ${s[`pdf${k}`] === o ? "selected" : ""}>${o}</option>`).join("")}</select></label>
      <label>Papier A3 (Anzahl)<input data-sa="a3_${k}" value="${v(`a3_${k}`)}" inputmode="numeric" class="zahl"></label>
      <label>Papier A4 (Anzahl)<input data-sa="a4_${k}" value="${v(`a4_${k}`)}" inputmode="numeric" class="zahl"></label></div>
    <label>Geltungsbereich (Sprache ${k})<textarea data-sa="scope${k}" rows="2">${v(`scope${k}`)}</textarea></label>
    <button class="ghost klein" data-st-gb="${i}:${k}">Geltungsbereich aus den Stammdaten einsetzen</button></div>`;
  return `<tr class="st-x" data-st-x="${i}" ${S.stOffen && S.stOffen.has(i) ? "" : "hidden"}><td></td><td colspan="${spalten}">
    <div class="st-x-kopf"><b>Zertifikatsbestellung – Karteikarte ${kartenNr}</b> <span class="muted klein">Leere Felder lassen den Eintrag im Dokument unverändert (z. B. „Deutsch“ aus der Vorlage). Sind unter „Details zu Standard …“ individuelle Geltungsbereiche je Standort gewählt, gelten dort erfasste Sprachen und Geltungsbereiche.</span></div>
    <label>Zertifikat-Registriernummer<input data-sa="zertnr" value="${v("zertnr")}"></label>
    ${[1, 2, 3].map(sprache).join("")}</td></tr>`;
}

function standorteHtml(f, sd) {
  // Ben, 14.12.2026: Liste = zusätzliche Standorte; der Sitz der Organisation steht fest vorn (Firmierung und Anschrift
  // aus „Stammdaten der Organisation“), nur Zeiten/Personen sind dort einzutragen. Zusätzliche Standorte per ⠿ umsortieren.
  const liste = Array.isArray(sd[f.key]) ? sd[f.key] : [];
  const ST_SPALTEN = stSpalten(sd);
  const nSp = ST_SPALTEN.length + 4 + stdAktiv(sd).length + 2 * [...new Set(liste.flatMap(s => (s.kalk_jahre || []).map(y => y.jahr)))].length;
  const ADR = ["name", "strasse", "plz", "ort", "land"];
  let karte = 0;
  // Ben (17.12.2026): Auditzeit und V/N je Jahr aus der TNC-Kalkulation (nur Ansicht)
  const kJahre = [...new Set(liste.flatMap(s => (s.kalk_jahre || []).map(y => y.jahr)))].sort();
  const aJahr = String(sd.Von || sd.Vorgabe_RelevDat || new Date().getFullYear()).slice(0, 4);
  const kZellen = s => kJahre.map(j => { const y = (s.kalk_jahre || []).find(x => x.jahr === j), c = j === aJahr ? "zahl kalk-jahr" : "zahl";
    return `<td class="${c}">${y && y.audit_h ? fmtH(y.audit_h) : "–"}</td><td class="${c}">${y && y.vn_h ? fmtH(y.vn_h) : "–"}</td>`; }).join("");
  const zelle = (s, c) => {
    const sitz = s.zentrale && ADR.includes(c[0]);
    if (c[3] === "datum") return datumInput(`data-sa="${c[0]}"`, s[c[0]] || "");
    return `<input data-sa="${c[0]}" value="${esc(s[c[0]] || "")}" ${c[3] === "zahl" ? 'inputmode="decimal" class="zahl"' : ""}
      ${sitz ? 'readonly class="st-sitzfeld" title="Kommt aus „Stammdaten der Organisation“ – dort ändern"' : ""}>`;
  };
  return `<div class="feld breit" id="wrap_${f.key}"><label>${esc(f.label)}</label>
    <div class="muted klein">Oben steht immer der Sitz der Organisation (aus „Stammdaten der Organisation“). Darunter die zusätzlichen Standorte – mit ⠿ ziehen, um die Reihenfolge zu ändern (bestimmt auch die Reihenfolge der Karteikarten in der Zertifikatsbestellung).</div>
    <div class="st-layout"><div class="st-tabelle"><table><thead><tr><th></th><th>#</th>${ST_SPALTEN.map(c => `<th>${c[1]}</th>`).join("")}<th>Summe (h)</th>${stdAktiv(sd).map(([k, nm]) => `<th class="st-rel" title="Standort ist für ${esc(nm)} relevant (Karteikarte in dessen Zertifikatsbestellung, Anzahl Standorte). Ohne eigenen Haken: angehakt, wenn Stunden für ${esc(nm)} eingetragen sind.">Für ${esc(nm)}</th>`).join("")}<th title="Wurde der Standort in diesem Jahr auditiert?">In diesem Jahr auditiert</th>${kJahre.map(j => `<th class="zahl ${j === aJahr ? "kalk-jahr" : ""}" title="lt. TNC-Kalkulation (Onsite)">${j} Auditzeit (h)</th><th class="zahl ${j === aJahr ? "kalk-jahr" : ""}" title="lt. TNC-Kalkulation (Offsite = Vor- und Nachbereitung)">${j} V/N (h)</th>`).join("")}<th></th></tr></thead>
    <tbody>${liste.map((s, i) => `<tr data-st="${i}" ${s.zentrale ? 'data-sitz="1" class="st-sitz"' : ""}>
      <td>${s.zentrale ? "" : `<span class="st-griff" draggable="true" title="Ziehen zum Umsortieren">⠿</span>`}</td>
      <td class="muted">${s.zentrale ? `<span title="Sitz der Organisation">Sitz</span>` : i}</td>
      ${ST_SPALTEN.map(c => `<td>${zelle(s, c)}</td>`).join("")}
      <td class="zahl">${fmtH(stdAktiv(sd).reduce((b, [k]) => b + (zahlDe(s[`dauer${k}`]) || 0), 0))}</td>
      ${stdAktiv(sd).map(([k]) => `<td style="text-align:center">${s.zentrale ? `<span class="muted klein" title="Der Sitz gilt für alle Standards">immer</span>`
        : `<input type="checkbox" data-sstd="${k}" ${stRelevant(s, k) ? "checked" : ""} ${s.standards_hand ? "" : 'class="st-auto" title="Vorbelegt aus den Stunden – Klick legt es fest"'}>`}</td>`).join("")}
      <td style="text-align:center">${s.zentrale ? "" : `<input type="checkbox" data-sa="auditiert" ${s.auditiert ? "checked" : ""}>`}</td>
      ${kZellen(s)}
      <td style="white-space:nowrap">${s.zentrale ? "" : `${zertstelle() === "DQS" ? "" : `<button class="ghost klein" data-st-auf="${i}" title="Angaben für die Zertifikatsbestellung (Registriernummer, Sprachen, PDF/Papier, Geltungsbereich)">${S.stOffen && S.stOffen.has(i) ? "▾" : "▸"} Zertifikat</button>`}
        <button class="ghost klein" data-st-del="${i}" title="Standort entfernen">✕</button>`}</td></tr>
      ${s.zentrale || zertstelle() === "DQS" ? "" : standortZusatzHtml(s, i, ++karte, nSp)}`).join("")
      || `<tr><td colspan="16" class="muted">Noch keine zusätzlichen Standorte erfasst.</td></tr>`}</tbody></table></div>
    ${zertstelle() !== "DQS" && (liste.length > 1 || liste.some(x => stdAktiv(sd).some(([k]) => zahlDe(x[`dauer${k}`]) != null))) ? standortPruefung(sd, liste) : ""}</div>
    ${zertstelle() === "DQS" ? `<div class="muted klein">DQS: Standorte, AZ, Termin und Auditzeit je Standort (alle Auditoren, PT × 8 h, ohne Stufe 1) kommen aus der Aufstellung unten in der DQS-Bestellung; vorhandene Angaben werden dabei nicht überschrieben.</div>` : ""}
    <div class="row" style="margin-top:6px;flex-wrap:wrap;gap:8px"><button class="sekundaer" id="st-neu">+ Zusätzlichen Standort hinzufügen</button>
      ${zertstelle() === "DQS" ? "" : `<button class="sekundaer" id="st-sc-auf" title="Bereich auswählen wie ⌘⇧4 – z. B. die Standorttabelle der Kalkulation. Das Bild wird nur gelesen, nicht abgelegt.">📷 Screenshot aus der Kalkulation</button>
      <div class="dropzone st-sc-zone" id="st-sc-zone" tabindex="0" title="Screenshot der Kalkulation hierher ziehen, klicken oder mit ⌘V einfügen"><span class="dz-text">… oder Bild hierher ziehen / ⌘V</span><input type="file" accept="image/*" hidden></div>`}</div>
    <div id="st-vorschlag">${standortVorschlagHtml(liste)}</div>
    ${f.hilfe ? `<div class="muted klein">${esc(f.hilfe)}</div>` : ""}</div>`;
}

const stNorm = t => String(t || "").toLowerCase().replace(/str(\.|asse|aße)/g, "str").replace(/[^a-z0-9äöüß]/g, "");
function standortTreffer(liste, n) {
  return liste.findIndex(s => (stNorm(n.name) && stNorm(s.name) === stNorm(n.name))
    || (stNorm(n.strasse) && stNorm(s.strasse) === stNorm(n.strasse) && stNorm(s.plz || s.ort) === stNorm(n.plz || n.ort)));
}
function standortVorschlagHtml(liste) {
  const V = S.stVorschlag && S.audit && S.stVorschlag[S.audit.id];
  if (!V) return jobLaeuft(`st-${S.audit && S.audit.id}`) ? `<div class="hinweis">⏳ Standorte werden aus dem Screenshot gelesen …</div>` : "";
  const sd = S.audit.stammdaten;
  const std = stdAktiv(sd);
  return `<div class="st-vorschlag hinweis"><b>${V.quelle ? `Aus der ${esc(V.quelle)} gelesen` : "Aus dem Screenshot gelesen"}: ${V.standorte.length} Standort(e)</b> <span class="muted klein">(Auditzeit in ${esc(V.einheit)}) – bitte prüfen. Ausgewählte Zeilen werden übernommen: bekannte Standorte (gleiche Firmierung oder Anschrift) werden aktualisiert, die übrigen neu angelegt.</span>
    <table class="st-vtab"><thead><tr><th></th><th>Firmierung</th><th>Straße</th><th>PLZ</th><th>Ort</th><th>Land</th><th>Personen</th><th>Dauer (h)</th>${std.map(([k, n]) => `<th>${esc(n)} (h)</th>`).join("")}<th>Sitz</th><th></th></tr></thead>
    <tbody>${V.standorte.map((n, j) => { const t = standortTreffer(liste, n); return `<tr><td><input type="checkbox" data-stv="${j}" checked></td>
      ${["name", "strasse", "plz", "ort", "land", "personen", "dauer"].map(k => `<td>${esc(n[k] || "")}</td>`).join("")}
      ${std.map(([k]) => `<td>${esc(n[`dauer${k}`] || "")}</td>`).join("")}
      <td>${n.zentrale ? "✓" : ""}</td><td class="muted klein">${n.zentrale || (t >= 0 && liste[t].zentrale) ? "Sitz der Organisation: Zeiten/Personen" : t >= 0 ? `aktualisiert Standort ${t}` : "neu"}</td></tr>`; }).join("")}</tbody></table>
    <div class="row" style="gap:8px;margin-top:6px"><button id="st-v-ok">✓ Übernehmen</button><button class="ghost" id="st-v-weg">Verwerfen</button></div></div>`;
}

let _stPaste = null;
function standorteBinden(t) {
  const box = $("#wrap_Standorte", t);
  if (!box) return;
  S.stOffen = S.stOffen || new Set();
  const aid = S.audit.id;
  const lies = () => $$("tr[data-st]", box).map(tr => {
    const alt = (S.audit.stammdaten.Standorte || [])[+tr.dataset.st] || {};
    const o = { zentrale: tr.dataset.sitz === "1", ...(alt.kalk_jahre ? { kalk_jahre: alt.kalk_jahre } : {}) };
    if (alt.standards_hand || tr.dataset.sstdHand === "1") {   // Haken je Standard festgelegt
      o.standards_hand = true;
      const sichtbar = $$("[data-sstd]", tr).map(cb => +cb.dataset.sstd);
      o.standards = [...(alt.standards || []).map(Number).filter(k => !sichtbar.includes(k)), ...$$("[data-sstd]", tr).filter(cb => cb.checked).map(cb => +cb.dataset.sstd)];
    }
    const x = $(`tr[data-st-x="${tr.dataset.st}"]`, box);
    [...$$("[data-sa]", tr), ...(x ? $$("[data-sa]", x) : [])].forEach(el => {
      if (el.type === "checkbox") o[el.dataset.sa] = el.checked;
      else if (el.dataset.datum) o[el.dataset.sa] = isoAusDe(el.value) ?? el.value;
      else o[el.dataset.sa] = el.value.trim();
    });
    return o;
  });
  const neuZeichnen = () => {
    const b = $("#wrap_Standorte", t);
    if (!b) return;
    const f = felder().find(x => x.key === "Standorte");
    b.outerHTML = standorteHtml(f, S.audit.stammdaten);
    standorteBinden(t);
  };
  const speichern = async liste => {
    await speichereFelder({ Standorte: liste });
    neuZeichnen();
  };
  $$("[data-sstd]", box).forEach(cb => cb.addEventListener("change", () => { cb.closest("tr").dataset.sstdHand = "1"; speichern(lies()); }));
  $$("[data-sa]", box).forEach(el => el.addEventListener("change", () => {
    if (el.dataset.datum && isoAusDe(el.value) === null) return toast("Bitte Datum als TT.MM.JJJJ eingeben.", true);
    speichern(lies());
  }));
  $$("[data-st-auf]", box).forEach(b => b.onclick = e => {
    e.preventDefault();
    const i = +b.dataset.stAuf;
    S.stOffen.has(i) ? S.stOffen.delete(i) : S.stOffen.add(i);
    const x = $(`tr[data-st-x="${i}"]`, box);
    if (x) x.hidden = !S.stOffen.has(i);
    b.textContent = `${S.stOffen.has(i) ? "▾" : "▸"} Zertifikat`;
  });
  $$("[data-st-gb]", box).forEach(b => b.onclick = e => {
    e.preventDefault();
    const [i, k] = b.dataset.stGb.split(":").map(Number);
    const sd = S.audit.stammdaten;
    const gb = (k === 1 ? sd.Vorgabe_Geltungsbereich || sd.Geltungsbereich1 : "") || "";
    if (!gb) return toast(k === 1 ? "Im Stammdatenblatt ist kein Geltungsbereich eingetragen." : "Für weitere Sprachen bitte den übersetzten Geltungsbereich eintragen.", true);
    const liste = lies();
    liste[i][`scope${k}`] = gb;
    speichern(liste);
  });
  $$("[data-st-del]", box).forEach(b => b.onclick = e => {
    e.preventDefault();
    const liste = lies(), i = +b.dataset.stDel;
    if (!confirm(`Standort ${i} „${liste[i].name || liste[i].ort || ""}“ entfernen? Seine Zeile bzw. Karteikarte in den Dokumenten wird ebenfalls entfernt bzw. geleert (vorher wird gesichert).`)) return;
    liste.splice(i, 1);
    S.stOffen.clear();
    speichern(liste);
  });
  $("#st-neu", box).onclick = e => {
    e.preventDefault();
    const liste = lies();
    liste.push({ name: "", strasse: "", plz: "", ort: "", land: S.audit.stammdaten.Land || "Deutschland", von: "", bis: "", personen: "", dauer: "", zentrale: false });
    speichern(liste);
  };
  // Umsortieren per Ziehen (nur zusätzliche Standorte; der Sitz bleibt oben)
  let vonIdx = null;
  $$(".st-griff", box).forEach(g => {
    g.ondragstart = e => { vonIdx = +g.closest("tr").dataset.st; e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", "st"); g.closest("tr").classList.add("st-zieht"); };
    g.ondragend = () => { vonIdx = null; $$("tr.st-zieht, tr.st-ziel", box).forEach(r => r.classList.remove("st-zieht", "st-ziel")); };
  });
  $$("tr[data-st]:not([data-sitz])", box).forEach(tr => {
    tr.ondragover = e => { if (vonIdx == null) return; e.preventDefault(); e.dataTransfer.dropEffect = "move";
      $$("tr.st-ziel", box).forEach(r => r !== tr && r.classList.remove("st-ziel")); tr.classList.add("st-ziel"); };
    tr.ondrop = e => {
      if (vonIdx == null) return;
      e.preventDefault();
      const nach = +tr.dataset.st;
      if (nach === vonIdx) return;
      const liste = lies();
      const [x] = liste.splice(vonIdx, 1);
      liste.splice(nach, 0, x);
      vonIdx = null;
      S.stOffen.clear();
      speichern(liste);
    };
  });
  // Screenshot der Kalkulation → Vorschlag je Standort eine Zeile (Ben, 14.12.2026)
  const lesen = async body => {
    if (jobLaeuft(`st-${aid}`)) return toast("Es wird bereits ein Screenshot gelesen.");
    S.stVorschlag = S.stVorschlag || {};
    delete S.stVorschlag[aid];
    const v = $("#st-vorschlag", box);
    if (v) v.innerHTML = `<div class="hinweis">⏳ ${body.aufnehmen ? "Bereich auswählen (Esc = abbrechen) …" : "Standorte werden aus dem Screenshot gelesen …"}</div>`;
    try {
      const r = await apiJob("POST", `/api/audits/${aid}/standorte/auslesen`, body, "Standorte aus Screenshot lesen", `st-${aid}`);
      if (r.abgebrochen) toast(r.hinweis, false, 9000);
      else S.stVorschlag[aid] = r;
    } catch (e) { toast(e.message, true, 9000); }
    if (S.audit && S.audit.id === aid && S.tab === "stammdaten") neuZeichnen();
  };
  const zone = $("#st-sc-zone", box);
  if (zone) {   // DQS: kein Screenshot aus der TNC-Kalkulation (Ben, 19.12.2026)
  $("#st-sc-auf", box).onclick = e => { e.preventDefault(); lesen({ aufnehmen: true }); };
  ablageEinrichten(zone, async files => {
    const bild = files.find(f => f.type.startsWith("image/"));
    if (!bild) return toast("Bitte ein Bild (Screenshot) ablegen.", true);
    lesen({ daten: (await dateienAlsBase64([bild]))[0].daten });
  });
  }
  if (_stPaste) document.removeEventListener("paste", _stPaste);
  _stPaste = async e => {
    if (S.tab !== "stammdaten" || !$("#st-sc-zone")) return;
    const bild = [...(e.clipboardData?.files || [])].find(f => f.type.startsWith("image/"));
    if (!bild) return;
    e.preventDefault();
    lesen({ daten: (await dateienAlsBase64([bild]))[0].daten });
  };
  document.addEventListener("paste", _stPaste);
  if ($("#st-v-weg", box)) $("#st-v-weg", box).onclick = e => { e.preventDefault(); delete S.stVorschlag[aid]; neuZeichnen(); };
  if ($("#st-v-ok", box)) $("#st-v-ok", box).onclick = e => {
    e.preventDefault();
    const V = S.stVorschlag[aid];
    const gewaehlt = $$("[data-stv]", box).filter(c => c.checked).map(c => V.standorte[+c.dataset.stv]);
    if (!gewaehlt.length) return toast("Keine Zeile ausgewählt.", true);
    const liste = lies().filter(s => s.zentrale || s.name || s.strasse || s.ort);
    const sd = S.audit.stammdaten;
    const sitzAdr = { name: sd.Organisation, strasse: sd.Strasse, plz: sd.PLZ, ort: sd.Ort };
    let neu = 0, akt = 0;
    for (const n of gewaehlt) {
      const werte = Object.fromEntries(Object.entries(n).filter(([k, w]) => k !== "zentrale" && String(w || "").trim()));
      // Sitz der Organisation: nur Zeiten/Personen übernehmen (Firmierung/Anschrift kommen aus den Stammdaten)
      if (n.zentrale || standortTreffer([sitzAdr], n) === 0) {
        for (const k of ["name", "strasse", "plz", "ort", "land"]) delete werte[k];
        let s0 = liste.find(s => s.zentrale);
        if (!s0) { s0 = { zentrale: true }; liste.unshift(s0); }
        Object.assign(s0, werte); akt++;
        continue;
      }
      const i = standortTreffer(liste.filter(s => !s.zentrale), n);
      const ziel = i >= 0 ? liste.filter(s => !s.zentrale)[i] : null;
      if (ziel) { Object.assign(ziel, werte); akt++; }
      else { liste.push({ ...werte, zentrale: false }); neu++; }
    }
    delete S.stVorschlag[aid];
    speichern(liste).then(() => toast(`Standorte übernommen: ${neu} neu, ${akt} aktualisiert. Die Dokumente (u. a. Zertifikatsbestellung) werden beim nächsten Abgleich angepasst.`, false, 8000));
  };
}

// Geltungsbereich in weiteren Sprachen und je Standort (Ben, 17.12.2026). Feld „Geltungsbereich<i>_Sprachen“:
// „+“ legt eine Sprache an (beim ersten Mal Englisch), der Text wird aus dem deutschen Geltungsbereich übersetzt.
// Von Hand geänderte Übersetzungen bleiben (manuell). Ja/Nein „individuelle Geltungsbereiche je Standort“.
const GB_SPRACHEN = ["Englisch", "Französisch", "Spanisch", "Italienisch", "Niederländisch", "Polnisch", "Tschechisch", "Dänisch",
  "Schwedisch", "Norwegisch", "Finnisch", "Portugiesisch", "Griechisch", "Ungarisch", "Rumänisch", "Bulgarisch", "Kroatisch",
  "Slowakisch", "Slowenisch", "Estnisch", "Lettisch", "Litauisch", "Türkisch", "Russisch", "Ukrainisch", "Arabisch", "Chinesisch",
  "Japanisch", "Koreanisch"];
const GB_MAX = { h: 4, s: 2 };   // Hauptstandort: 4 weitere Sprachen, Karteikarte: 2 weitere
const gbSchluessel = s => `${stNorm(s.name)}|${stNorm(s.plz || s.ort)}`;
const gbNr = key => +(key.match(/^Geltungsbereich(\d)_Sprachen$/) || [0, 1])[1];
function gbWert(sd, key) {
  const v = sd[key] && typeof sd[key] === "object" ? sd[key] : {};
  return { sprachen: Array.isArray(v.sprachen) ? v.sprachen.map(x => ({ ...x })) : [], je_standort: !!v.je_standort,
    standorte: JSON.parse(JSON.stringify(v.standorte || {})) };
}
function gbStandorte(sd) {
  const st = Array.isArray(sd.Standorte) ? sd.Standorte : [];
  return st.filter(s => !s.zentrale && [s.name, s.strasse, s.plz, s.ort].some(x => String(x || "").trim()));
}
function gbBlockHtml(pfad, de, sprachen, max) {
  return `${sprachen.map((e, n) => {
    const veraltet = !e.manuell && e.quelle && de && e.quelle !== de.trim();
    const lauf = S.gbLauf && S.gbLauf.has(`${pfad}:${n}`);
    const andere = sprachen.filter((x, j) => j !== n).map(x => x.sprache);
    return `<div class="gb-zeile">
      <select data-gb-sp="${pfad}:${n}" title="Sprache">${GB_SPRACHEN.concat(GB_SPRACHEN.includes(e.sprache) ? [] : [e.sprache])
        .filter(o => !andere.includes(o)).map(o => `<option ${o === e.sprache ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>
      <div class="gb-text"><textarea rows="2" data-gb-tx="${pfad}:${n}" placeholder="${lauf ? "⏳ wird übersetzt …" : "Geltungsbereich in dieser Sprache"}">${esc(e.text || "")}</textarea>
        <div class="muted klein">${lauf ? "⏳ wird aus dem Deutschen übersetzt …" : e.manuell ? "von dir geändert – bleibt stehen" : veraltet ? "⚠ deutscher Text geändert – wird neu übersetzt" : e.text ? "automatisch übersetzt" : ""}</div></div>
      <div class="gb-knoepfe"><button class="ghost klein" data-gb-neu="${pfad}:${n}" title="Neu aus dem Deutschen übersetzen (ersetzt den Text)">↻</button>
        <button class="ghost klein" data-gb-del="${pfad}:${n}" title="Sprache entfernen">✕</button></div></div>`;
  }).join("")}
  ${sprachen.length < max ? `<button class="sekundaer klein" data-gb-plus="${pfad}" title="Weitere Sprache für den Geltungsbereich">+ Sprache</button>` : `<span class="muted klein">Mehr Sprachen sieht die Zertifikatsbestellung hier nicht vor.</span>`}`;
}
function gbHtml(f, sd) {
  const i = gbNr(f.key), V = gbWert(sd, f.key), de = String(sd[`Geltungsbereich${i}`] || "");
  const st = gbStandorte(sd);
  return `<div class="feld breit gb-spr" id="wrap_${f.key}" data-gb="${f.key}">
    <label>Geltungsbereich in weiteren Sprachen</label>
    <div class="muted klein">Links die Sprache, rechts der aus dem deutschen Geltungsbereich übersetzte Text (änderbar). Geht in die Zertifikatsbestellung: Hauptstandort, Zeilen „Weitere Sprache“.</div>
    ${gbBlockHtml("h", de, V.sprachen, GB_MAX.h)}
    <div class="row gb-js" style="gap:8px;margin-top:10px"><b>Individuelle Geltungsbereiche je Standort?</b>
      <select data-gb-js><option ${V.je_standort ? "" : "selected"}>Nein</option><option ${V.je_standort ? "selected" : ""}>Ja</option></select></div>
    ${V.je_standort ? (st.length ? st.map((s, k) => {
      const e = V.standorte[gbSchluessel(s)] || { text: "", sprachen: [] };
      return `<div class="gb-standort"><div class="gb-st-kopf">Standort ${k + 1} (Karteikarte ${k + 1}): <b>${esc(s.name || "")}</b> <span class="muted">${esc([s.plz, s.ort].filter(Boolean).join(" "))}</span></div>
        <label class="klein">Geltungsbereich (Deutsch)</label><textarea rows="2" data-gb-st-de="${esc(gbSchluessel(s))}">${esc(e.text || "")}</textarea>
        ${gbBlockHtml("s:" + gbSchluessel(s), e.text || "", e.sprachen || [], GB_MAX.s)}</div>`;
    }).join("") : `<div class="muted klein">Noch keine zusätzlichen Standorte erfasst (Abschnitt „Standorte“).</div>`) : ""}
  </div>`;
}
function gbBinden(t) {
  S.gbLauf = S.gbLauf || new Set();
  S.gbFehler = S.gbFehler || new Set();   // fehlgeschlagene automatische Übersetzungen nicht endlos wiederholen
  $$("[data-gb]", t).forEach(box => {
    const key = box.dataset.gb, i = gbNr(key);
    const V = () => gbWert(S.audit.stammdaten, key);
    const deVon = (v, pfad) => pfad === "h" ? String(S.audit.stammdaten[`Geltungsbereich${i}`] || "").trim()
      : String((v.standorte[pfad.slice(2)] || {}).text || "").trim();
    const liste = (v, pfad) => {
      if (pfad === "h") return v.sprachen;
      const k = pfad.slice(2);
      v.standorte[k] = v.standorte[k] || { text: "", sprachen: [] };
      v.standorte[k].sprachen = v.standorte[k].sprachen || [];
      return v.standorte[k].sprachen;
    };
    const neuZeichnen = () => {
      const b = $(`[data-gb="${key}"]`, t);
      if (!b) return;
      b.outerHTML = gbHtml(felder().find(x => x.key === key), S.audit.stammdaten);
      gbBinden(t);
    };
    const speichern = async v => { await speichereFelder({ [key]: v }); neuZeichnen(); };
    const teil = a => { const j = a.lastIndexOf(":"); return [a.slice(0, j), +a.slice(j + 1)]; };
    const uebersetzen = async (pfad, n) => {
      const v0 = V(), de = deVon(v0, pfad), e0 = liste(v0, pfad)[n];
      if (!e0) return;
      if (!de) return toast(pfad === "h" ? `Bitte zuerst den deutschen Geltungsbereich (Standard ${i}) eintragen.` : "Bitte zuerst den deutschen Geltungsbereich dieses Standorts eintragen.", true);
      const id = `${key}|${pfad}:${n}`;
      if (S.gbLauf.has(id)) return;
      S.gbLauf.add(id); S.gbLauf.add(`${pfad}:${n}`); neuZeichnen();
      try {
        const r = await api("POST", `/api/audits/${S.audit.id}/geltungsbereich/uebersetzen`, { text: de, sprache: e0.sprache });
        const v = V(), e = liste(v, pfad)[n];
        if (e && e.sprache === e0.sprache && !e.manuell) { e.text = r.text; e.quelle = de; e.manuell = false; await speichereFelder({ [key]: v }); }
      } catch (err) { S.gbFehler.add(`${id}|${de}`); toast(err.message || String(err), true, 9000); }
      finally { S.gbLauf.delete(id); S.gbLauf.delete(`${pfad}:${n}`); neuZeichnen(); }
    };
    $$("[data-gb-plus]", box).forEach(b => b.onclick = async ev => {
      ev.preventDefault();
      const v = V(), pfad = b.dataset.gbPlus, l = liste(v, pfad);
      const sp = GB_SPRACHEN.find(x => !l.some(y => y.sprache === x));   // beim ersten Mal Englisch
      l.push({ sprache: sp, text: "", manuell: false, quelle: "" });
      await speichern(v);
      uebersetzen(pfad, l.length - 1);
    });
    $$("[data-gb-sp]", box).forEach(el => el.onchange = async () => {
      const [pfad, n] = teil(el.dataset.gbSp), v = V(), e = liste(v, pfad)[n];
      Object.assign(e, { sprache: el.value, text: "", manuell: false, quelle: "" });
      await speichern(v);
      uebersetzen(pfad, n);
    });
    $$("[data-gb-tx]", box).forEach(el => el.onchange = async () => {
      const [pfad, n] = teil(el.dataset.gbTx), v = V(), e = liste(v, pfad)[n];
      e.text = el.value.trim(); e.manuell = !!e.text; e.quelle = deVon(v, pfad);
      await speichern(v);
    });
    $$("[data-gb-neu]", box).forEach(b => b.onclick = async ev => {
      ev.preventDefault();
      const [pfad, n] = teil(b.dataset.gbNeu), v = V(), e = liste(v, pfad)[n];
      if (e.manuell && e.text && !confirm("Deine eigene Fassung durch eine neue Übersetzung ersetzen?")) return;
      e.manuell = false;
      await speichern(v);
      uebersetzen(pfad, n);
    });
    $$("[data-gb-del]", box).forEach(b => b.onclick = async ev => {
      ev.preventDefault();
      const [pfad, n] = teil(b.dataset.gbDel), v = V(), l = liste(v, pfad);
      if (!confirm(`„${l[n].sprache}“ entfernen? In der Zertifikatsbestellung wird die Zeile geleert (vorher wird gesichert).`)) return;
      l.splice(n, 1);
      await speichern(v);
    });
    const js = $("[data-gb-js]", box);
    if (js) js.onchange = async () => {
      const v = V();
      v.je_standort = js.value === "Ja";
      if (v.je_standort) {   // Vorbelegung: Geltungsbereich und Sprachen des Hauptstandorts (änderbar)
        const de = deVon(v, "h");
        gbStandorte(S.audit.stammdaten).forEach(s => {
          const k = gbSchluessel(s);
          if (!v.standorte[k]) v.standorte[k] = { text: de, sprachen: v.sprachen.slice(0, GB_MAX.s).map(x => ({ ...x })) };
        });
      }
      await speichern(v);
    };
    $$("[data-gb-st-de]", box).forEach(el => el.onchange = async () => {
      const v = V(), k = el.dataset.gbStDe;
      v.standorte[k] = v.standorte[k] || { text: "", sprachen: [] };
      v.standorte[k].text = el.value.trim();
      await speichern(v);
    });
    // Deutscher Text geändert: nicht von Hand geänderte Übersetzungen neu holen
    const v = V();
    const auto = (pfad, l) => l.forEach((e, n) => {
      const de = deVon(v, pfad);
      if (de && !e.manuell && e.quelle !== de && !S.gbLauf.has(`${key}|${pfad}:${n}`) && !S.gbFehler.has(`${key}|${pfad}:${n}|${de}`)) uebersetzen(pfad, n);
    });
    auto("h", v.sprachen);
    if (v.je_standort) Object.entries(v.standorte).forEach(([k, e]) => auto("s:" + k, e.sprachen || []));
  });
}

function feldHtml(f, sd, quellen, pruefung) {
  const v = sd[f.key] ?? "";
  const fehlt = pruefung.fehlend.some(x => x.feld === f.key) || pruefung.fehler.some(x => x.feld === f.key && !x.text.includes("widersprüchlich"));
  const q = quellen[f.key];
  const cls = ["feld", istPflicht(f.key) ? "pflicht" : "", fehlt ? "fehlt" : "", q && q.konflikt ? "konflikt" : "",
    f.typ === "textarea" ? "breit" : ""].join(" ");
  let input;
  const id = `f_${f.key}`;
  if (f.typ === "standortliste") return standorteHtml(f, sd);
  if (f.typ === "geltungsbereich_sprachen") return gbHtml(f, sd);
  if (f.typ === "auswahl" || f.typ === "optionsgruppe") {
    const opts = f.optionen || [];
    const frei = f.frei && v && !opts.includes(v);
    input = `<select id="${id}" data-k="${f.key}"><option value=""></option>${opts.map(o => `<option ${o === v ? "selected" : ""}>${esc(o)}</option>`).join("")}
      ${frei ? `<option selected>${esc(v)}</option>` : ""}${f.frei ? `<option value="__frei">Anderer Wert …</option>` : ""}</select>`;
  } else if (f.typ === "checkbox") {
    input = `<label class="row" style="gap:6px;color:var(--text);font-size:14px"><input type="checkbox" id="${id}" data-k="${f.key}" ${v ? "checked" : ""}> ja</label>`;
  } else if (f.typ === "datum") {
    input = datumInput(`id="${id}" data-k="${f.key}"`, v);
  } else if (f.typ === "textarea") {
    input = `<textarea id="${id}" data-k="${f.key}">${esc(v)}</textarea>`;
  } else {
    input = `<input id="${id}" data-k="${f.key}" value="${esc(v)}" ${f.typ === "zahl" ? 'inputmode="decimal"' : ""} ${f.nur_lesen ? "readonly tabindex=\"-1\" style=\"background:#f1f3f5\"" : ""}>`;
  }
  let qh = "";
  if (q && !q.konflikt && q.datei) {
    qh = q.manuell ? `<div class="quelle manuell">manuell geändert (ursprünglich aus ${esc(q.datei)})</div>`
      : `<div class="quelle">übernommen aus <b>${esc(q.datei)}</b>${q.fundstelle ? ", " + esc(q.fundstelle) : ""}</div>`;
  }
  if (q && q.konflikt) {
    qh = `<div class="konfliktbox"><b>Widersprüchliche Angaben – bitte gültigen Wert wählen:</b>
      ${(q.alternativen || []).map((c, i) => `<label><input type="radio" name="k_${f.key}" data-wahl="${f.key}" data-i="${i}">
        „${esc(f.typ === "datum" ? deDatum(c.wert) : c.wert)}“ <span class="muted">– ${esc(c.datei)}${c.fundstelle ? ", " + esc(c.fundstelle) : ""}</span></label>`).join("")}
      <div class="muted">oder oben einen anderen Wert eintragen.</div></div>`;
  }
  const hilfe = f.hilfe ? `<div class="muted klein">${esc(f.hilfe)}</div>` : "";
  const istNA = (S.audit.na || []).includes(f.key);
  const naOk = !f.nur_lesen && !["checkbox", "optionsgruppe", "standortliste", "geltungsbereich_sprachen"].includes(f.typ);
  if (istNA) input = input.replace(/^<(input|textarea)/, '<$1 placeholder="n.A."');
  return `<div class="${cls}${istNA ? " na" : ""}" id="wrap_${f.key}"><label for="${id}">${esc(f.label)}${naKnopf(f.key, istNA, !naOk)}</label>${input}${hilfe}${qh}</div>`;
}

// Ben (17.12.2026): Alles zu einem Standard in einer Reihe (Standard n, Ausgabe/Stand, Auditart, Umstellungsaudit);
// die übrigen Felder der Gruppe stehen getrennt darüber.
const STD_REIHE = ["Standard", "Stand", "Auditart", "Migration"];
function gruppeFelderHtml(fs, sd, quellen, p) {
  const nr = f => { const m = /^(Standard|Stand|Auditart|Migration)([1-4])$/.exec(f.key); return m ? +m[2] : 0; };
  if (!fs.some(f => /^Standard[1-4]$/.test(f.key))) return `<div class="grid">${fs.map(f => feldHtml(f, sd, quellen, p)).join("")}</div>`;
  const rest = fs.filter(f => !nr(f));
  const reihen = [1, 2, 3, 4].map(n => fs.filter(f => nr(f) === n)
    .sort((x, y) => STD_REIHE.indexOf(x.key.slice(0, -1)) - STD_REIHE.indexOf(y.key.slice(0, -1)))).filter(r => r.length);
  return `${rest.length ? `<div class="grid">${rest.map(f => feldHtml(f, sd, quellen, p)).join("")}</div>` : ""}
    ${reihen.map(r => `<div class="grid std-reihe" style="grid-template-columns:repeat(${r.length},minmax(0,1fr))">${r.map(f => feldHtml(f, sd, quellen, p)).join("")}</div>`).join("")}`;
}

function tabStammdaten(t) {
  const a = S.audit, sd = a.stammdaten, p = a.pruefung, angelegt = a.phase === "angelegt";
  const gruppen = {};
  felder().forEach(f => (gruppen[f.gruppe] ||= []).push(f));
  const offen = g => !/Standard [234]$/.test(g) || felder().some(f => f.gruppe === g && sd[f.key] && !String(sd[f.key]).match(/^(---)?$/));
  t.innerHTML = `
    ${angelegt ? `<div class="hinweis">Das Audit ist angelegt. Änderungen an den Stammdaten werden gespeichert und in die zugehörigen Word-Dokumente übernommen (vorher wird jeweils eine Sicherung angelegt).</div>` : ""}
    ${importKarteHtml()}
    ${zertstelle() === "DQS" ? `<div id="dqs-best"></div>` : ""}
    ${Object.entries(gruppen).map(([g, fs]) => `<details class="gruppe" ${offen(g) ? "open" : ""}><summary>${esc(g)}
       ${fs.some(f => p.fehlend.some(x => x.feld === f.key)) ? `<span class="badge err">fehlt</span>` : ""}</summary>
       ${gruppeFelderHtml(fs, sd, a.quellen, p)}</details>`).join("")}
    ${!angelegt ? `<h2>Dokumente für dieses Audit auswählen</h2><div class="card" id="vorlagen"><div class="leer">Vorlagen werden gelesen …</div></div>` : ""}
    <h2>Vollständigkeit</h2><div class="card" id="pruefung"></div>
    <div class="sticky-aktionen" id="aktionen"></div>`;
  // Eingaben speichern (sofort beim Verlassen des Feldes)
  $$("[data-k]", t).forEach(el => {
    el.addEventListener("change", async () => {
      let v = el.type === "checkbox" ? el.checked : el.value;
      if (el.dataset.datum) {
        const iso = isoAusDe(v);
        if (iso === null) { toast("Bitte Datum als TT.MM.JJJJ eingeben.", true); el.focus(); return; }
        v = iso; el.value = deDatum(iso);
      }
      if (v === "__frei") {
        v = prompt("Wert eingeben:") || "";
        if (!v) { el.value = sd[el.dataset.k] || ""; return; }
      }
      await speichereFelder({ [el.dataset.k]: v });
      const m = /^Geltungsbereich(\d)$/.exec(el.dataset.k);
      const gb = m && $(`[data-gb="Geltungsbereich${m[1]}_Sprachen"]`, t);
      if (gb) { gb.outerHTML = gbHtml(felder().find(x => x.key === gb.dataset.gb), S.audit.stammdaten); gbBinden(t); }
    });
  });
  $$("[data-wahl]", t).forEach(el => el.addEventListener("change", async () => {
    const k = el.dataset.wahl, c = a.quellen[k].alternativen[+el.dataset.i];
    const r = await tryApi("POST", `/api/audits/${a.id}/quelle-waehlen`, { feld: k, wert: c.wert, datei: c.datei, fundstelle: c.fundstelle });
    S.audit = r;
    renderAudit();
    if (r.auswirkung) zeigeAuswirkung(r.auswirkung);
  }));
  $$("[data-na]", t).forEach(b => b.onclick = async ev => {
    ev.preventDefault();
    const k = b.dataset.na, an = !(S.audit.na || []).includes(k);
    await speichereFelder({}, { [k]: an });
    renderAudit();
  });
  if ($("#dropzone")) dropzoneEinrichten();
  importEinrichten();
  if ($("#dqs-best")) zeigeDqsBestellungen($("#dqs-best"));
  standorteBinden(t);
  gbBinden(t);
  if (!angelegt) ladeVorlagen($("#vorlagen"), false);
  renderPruefung();
}

// DQS-Bestellung (Ben, 15.12.2026): alle ausgewerteten Angaben anzeigen – sie werden später noch gebraucht
async function zeigeDqsBestellungen(box) {
  let u_;
  try { u_ = await api("GET", `/api/audits/${S.audit.id}/dqs-unterlagen`); } catch (e) { return; }
  if (u_.neu_ausgewertet && u_.neu_ausgewertet.audit) {   // ältere Bestellung: Auditteam und Standorte nachgezogen
    const r = u_.neu_ausgewertet, k = (r.konflikte || []).length;
    S.audit = r.audit;
    toast(`DQS-Bestellung neu ausgewertet – Auditteam ergänzt${k ? ` (${k} Abweichung(en) zur Klärung)` : ""}; Standortliste: ${r.standorte.neu} neu, ${r.standorte.ergaenzt} ergänzt.`, false, 8000);
    renderAudit();
    return;
  }
  const liste = u_.bestellungen, jats = u_.jat, az = u_.auditzeit;
  if (!liste.length && !jats.length) { box.innerHTML = ""; return; }
  const pt = v => v == null ? "–" : String(Math.round(v * 100) / 100).replace(".", ",") + " PT";
  // Dashboard (Ben, 15.12.2026): passt die Auditzeit der JAT zur Gesamtauditzeit der Bestellung?
  const dash = `<div class="card dqs-dash" style="border-left:6px solid ${az.status === "ok" ? "var(--ok, #2e7d32)" : az.status === "abweichung" ? "var(--err, #c62828)" : "#999"}">
    <h3 style="margin-top:0">Auditzeit: JAT ↔ Bestellung
      <span class="badge ${az.status === "ok" ? "ok" : az.status === "abweichung" ? "err" : ""}">${az.status === "ok" ? "passt" : az.status === "abweichung" ? "weicht ab" : "noch nicht prüfbar"}</span></h3>
    ${az.zeilen.length ? `<div class="muted klein">${esc(az.zyklus_name || "")}${az.auftragsart ? ` (Bestellung: ${esc(az.auftragsart)})` : ""}</div>
    <table class="kompakt"><thead><tr><th></th><th style="text-align:right">JAT</th><th style="text-align:right">Bestellung</th><th style="text-align:right">Differenz</th><th></th></tr></thead><tbody>
    ${az.zeilen.map(z => `<tr${z.name === "Gesamtauditzeit" ? ' style="font-weight:bold"' : ""}><td>${esc(z.name)}</td><td style="text-align:right">${pt(z.jat)}</td>
      <td style="text-align:right">${pt(z.bestellung)}</td><td style="text-align:right">${z.differenz ? (z.differenz > 0 ? "+" : "") + pt(z.differenz) : "–"}</td>
      <td>${z.ok ? "✓" : "⚠"}</td></tr>`).join("")}</tbody></table>` : ""}
    ${az.hinweise.map(h => `<div class="muted klein">${esc(h)}</div>`).join("")}</div>`;
  const jatHtml = jats.map(j => {
    const zeilen = [
      ["Calc-No. / Version", [j.calc_nr, j.version].filter(Boolean).join(" / ")],
      ["Erstellt / geprüft", [j.erstellt, j.geprueft].filter(Boolean).join(" · ")],
      ["Ref. No. / Name / Ort", [j.ref_nr, j.name, j.ort].filter(Boolean).join(" · ")],
      ["Geltungsbereich (laut JAT)", j.geltungsbereich], ["Branche", [j.branche, j.weitere_branchen].filter(Boolean).join("; ")],
      ["Standards", (j.standards || []).map(x => `${x.standard}: ${x.mitarbeiter} MA (effektiv ${x.mitarbeiter_effektiv}), Risiko/Komplexität ${x.risiko_komplexitaet}, ${x.akkreditierung}, ${x.akkreditierte_stelle}`).join("; ")],
      ["Faktoren", (j.faktoren || []).map(x => `${x.standard}: ${x.zu_abschlag_prozent ?? "–"} %, kombiniert ${x.kombiniert_prozent ?? "–"} %, Corporate scheme ${x.corporate_scheme || "–"}${x.aat_pt ? ", AAT " + pt(x.aat_pt) : ""}`).join("; ")],
      ["Berechnete Dauer", (j.dauer || []).map(x => `${x.art === "iaf_100" ? "IAF 100 %" : "Berechnet"} ${x.standard}: Erst ${x.erst}${x.erst_offsite != null ? ` (off-site ${x.erst_offsite} %)` : ""}, Überwachung ${x.ueberwachung}, Rezert. ${x.rezert}`).join("; ")],
      ["Kommentare", [j.kommentar_anpassung, j.erklaerung_mitarbeiter, j.erklaerung_risiko].filter(Boolean).join(" · ")],
      ["Weitere Angaben", [j.akkreditiert ? "DQS akkreditiert: " + j.akkreditiert : "", j.auditoren_verfuegbar ? "Auditoren verfügbar: " + j.auditoren_verfuegbar : "", j.integriertes_ms ? "Integriertes MS: " + j.integriertes_ms : "", j.umstellungsaudit ? "Umstellungsaudit: " + j.umstellungsaudit : "", j.transferaudit ? "Transferaudit: " + j.transferaudit : "", j.auditrhythmus ? "Rhythmus: " + j.auditrhythmus : ""].filter(Boolean).join(" · ")],
      ["Ablage", j.abgelegt === "auditordner" ? "Auditordner: " + j.ablage : "wird beim Anlegen in den Auditordner gelegt"],
    ].filter(([, v]) => v);
    return `<details class="gruppe"><summary>JAT ${esc(j.calc_nr || j.datei || "")}</summary><div class="card" style="margin:0">
      <table class="kompakt"><tbody>${zeilen.map(([k, v]) => `<tr><th style="width:200px;text-align:left">${esc(k)}</th><td>${esc(v)}</td></tr>`).join("")}</tbody></table>
      <h4>Auditzeit je Zyklus</h4><table class="kompakt"><thead><tr><th>Standard</th><th>Bereich</th><th>Jahr</th><th>Zyklus</th><th style="text-align:right">IAF 100 %</th><th style="text-align:right">PT</th><th style="text-align:right">Off-site</th></tr></thead><tbody>
      ${(j.zyklus || []).map(z => `<tr><td>${esc(z.standard)}</td><td>${esc(z.bereich)}</td><td>${esc(z.jahr)}</td><td>${esc(z.zyklus)}</td>
        <td style="text-align:right">${pt(z.iaf_pt)}</td><td style="text-align:right">${pt(z.pt)}</td><td style="text-align:right">${z.offsite_prozent != null ? z.offsite_prozent + " %" : ""}</td></tr>`).join("")}
      </tbody></table></div></details>`;
  }).join("");
  const eur = v => v == null ? "" : v.toLocaleString("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " €";
  const zahl = v => v == null ? "" : String(v).replace(".", ",");
  box.innerHTML = liste.map(b => {
    const u = b.unternehmen || {}, ap = b.ansprechpartner || {};
    const zeilen = [
      ["Bestellung", `${b.bestellnummer || ""}${b.bestelldatum ? " vom " + deDatum(b.bestelldatum) : ""}`],
      ["Auftragsnummer", b.auftragsnummer], ["Kreditorennummer", b.kreditorennummer], ["AZ Standort", b.az_standort],
      ["Unternehmen", [u.name, u.strasse, [u.plz, u.ort].filter(Boolean).join(" ")].filter(Boolean).join(", ")],
      ["Regelwerk(e)", (b.regelwerke || []).join(", ")],
      ["Ansprechpartner Kunde", [ap.name, ap.email, ap.telefon].filter(Boolean).join(" · ")],
      ["Auditleiter", [b.auditleiter, b.auditoren_nr ? "Auditoren-Nr. " + b.auditoren_nr : "", b.auditor_telefon, b.auditor_email].filter(Boolean).join(" · ")],
      ["Basisdaten", [b.mitarbeiter != null ? b.mitarbeiter + " Mitarbeiter" : "", b.stand_basisdaten ? "Stand " + deDatum(b.stand_basisdaten) : "", b.eac ? "EAC " + b.eac : ""].filter(Boolean).join(", ")],
      ["Auditsprache", b.auditsprache], ["Zertifizierungsstelle", b.zertifizierungsstelle],
      ["DQS-Ansprechpartner", [b.dqs_zeichen, b.dqs_telefon, b.dqs_email].filter(Boolean).join(" · ")],
      ["Kenntnisse des Audit-Teams", (b.auditteam || []).map(x => `${x.name} (${x.regelwerk_code}, ${x.codegruppe} ${x.akkreditierung}: ${x.branchen})`).join("; ")],
      ["Ablage", b.abgelegt === "auditordner" ? "Auditordner: " + b.ablage : "wird beim Anlegen in den Auditordner gelegt"],
    ].filter(([, v]) => v);
    return `<details class="gruppe" open><summary>DQS-Bestellung ${esc(b.bestellnummer || b.datei || "")}</summary>
      <div class="card" style="margin:0">
      <table class="kompakt"><tbody>${zeilen.map(([k, v]) => `<tr><th style="width:200px;text-align:left">${esc(k)}</th><td>${esc(v)}</td></tr>`).join("")}</tbody></table>
      <h4>Positionen</h4>
      <table class="kompakt"><thead><tr><th>Pos.</th><th>Beschreibung</th><th>Auftragsart</th><th>Termin</th><th>Menge</th><th>Betrag</th><th>Weitere Angaben</th></tr></thead><tbody>
      ${(b.positionen || []).map(x => `<tr><td>${esc(x.pos)}</td><td>${esc(x.beschreibung)} <span class="muted klein">${esc(x.regelwerk_code || "")}</span></td>
        <td>${esc(x.auftragsart || "")}</td><td>${esc(x.termin || "")}</td><td>${esc(zahl(x.menge))} ${esc(x.einheit || "")}</td>
        <td style="text-align:right;white-space:nowrap">${eur(x.betrag_eur)}</td>
        <td class="klein">${esc([x.lieferdatum ? "Lieferung: " + x.lieferdatum : "", x.berichtssprache ? "Berichtssprache: " + x.berichtssprache : ""].filter(Boolean).join(" · "))}</td></tr>`).join("")}
      ${b.positionssumme_eur != null ? `<tr><td></td><td colspan="4"><b>Positionssumme</b></td><td style="text-align:right"><b>${eur(b.positionssumme_eur)}</b></td><td></td></tr>` : ""}
      </tbody></table>
      ${dqsTeamStandorteHtml(b)}</div></details>`;
  }).join("") + jatHtml;
  box.insertAdjacentHTML("afterbegin", dash);
  $$("[data-dqs-neu]", box).forEach(b => b.onclick = async e => {
    e.preventDefault(); b.disabled = true;
    try {
      const r = await api("POST", `/api/audits/${S.audit.id}/dqs-bestellung/neu-auswerten`, {});
      S.audit = r.audit;
      const k = (r.konflikte || []).length;
      toast(`Auditteam: ${(r.uebernommen || []).length} Feld(er) übernommen${k ? `, ${k} Abweichung(en) zur Klärung` : ""}. Standortliste: ${r.standorte.neu} neu, ${r.standorte.ergaenzt} ergänzt.`, false, 7000);
      renderAudit();
    } catch (err) { toast(err.message, true, 6000); b.disabled = false; }
  });
}

// Ben (19.12.2026): Auditteam mit beauftragter Zeit je Auditor und Standorte aus der DQS-Bestellung
const DQS_ROLLE = { auditleiter: "Auditleiter", coauditor: "Co-Auditor", experte: "Fachexperte", beobachter: "Beobachter" };
function dqsTeamStandorteHtml(b) {
  const z = v => v ? String(Math.round(v * 100) / 100).replace(".", ",") : "–";
  const team = b.auditoren_stunden, orte = b.standorte;
  if (!team && !orte) return `<p class="hinweis klein">Diese Bestellung wurde vor der Auswertung von Auditteam und Standorten eingelesen.
    <button class="sekundaer klein" data-dqs-neu>↻ Auditteam und Standorte auslesen</button></p>`;
  const sm = k => (team || []).reduce((a, e) => a + (e[k] || 0), 0);
  return `<h4>Auditteam lt. Bestellung</h4>
    <table class="kompakt"><thead><tr><th>Name</th><th>Rolle</th><th style="text-align:right">Stufe 1 (PT)</th><th style="text-align:right">Audit (PT)</th>
      <th style="text-align:right">Auditzeit (h)</th><th style="text-align:right">Bericht (PT)</th><th>Kontakt</th></tr></thead><tbody>
    ${(team || []).map(e => `<tr><td>${esc(e.name)}${e.geteilt ? ` <span class="muted klein" title="Position nennt mehrere Personen – gleichmäßig aufgeteilt">geteilt</span>` : ""}</td>
      <td>${esc(DQS_ROLLE[e.rolle] || e.rolle || "")}</td><td style="text-align:right">${z(e.stufe1_pt)}</td><td style="text-align:right">${z(e.audit_pt)}</td>
      <td style="text-align:right"><b>${z(e.stunden)}</b></td><td style="text-align:right">${z(e.bericht_pt)}</td>
      <td class="klein">${esc([e.auditoren_nr ? "Nr. " + e.auditoren_nr : "", e.email, e.telefon].filter(Boolean).join(" · "))}</td></tr>`).join("")}
    ${(team || []).length > 1 ? `<tr class="summe"><td colspan="2"><b>Summe</b></td><td style="text-align:right">${z(sm("stufe1_pt"))}</td><td style="text-align:right">${z(sm("audit_pt"))}</td>
      <td style="text-align:right"><b>${z(sm("stunden"))}</b></td><td style="text-align:right">${z(sm("bericht_pt"))}</td><td></td></tr>` : ""}</tbody></table>
    <p class="muted klein">Auditzeit = (Stufe 1 + Audit) × 8 h. Grundlage ist die Aufstellung unten in der Bestellung („Termin/Anzahl Tage“ je Auditor und Standort); die Phase kommt von der passenden Position. Co-Auditoren und Experten stehen im Stammdatenblatt unter Auditteam.</p>
    <h4>Standorte lt. Bestellung</h4>
    <table class="kompakt"><thead><tr><th>AZ</th><th>Firmierung</th><th>Anschrift</th><th style="text-align:right">Stufe 1 (PT)</th><th style="text-align:right">Audit (PT)</th><th style="text-align:right" title="lt. Basisdaten; beim Sitz die Mitarbeiter des ganzen Unternehmens">Mitarbeiter</th><th>Termin Audit</th><th>Auditoren</th></tr></thead><tbody>
    ${(orte || []).map(s => `<tr><td>${esc(s.az || "")}</td><td>${esc(s.name || "")}${s.sitz ? ` <span class="badge">Sitz</span>` : ""}</td>
      <td>${esc([s.strasse, [s.plz, s.ort].filter(Boolean).join(" "), s.land].filter(Boolean).join(", "))}</td>
      <td style="text-align:right">${z(s.stufe1_pt)}</td><td style="text-align:right">${z(s.audit_pt)}</td><td style="text-align:right">${esc(s.mitarbeiter || "")}</td>
      <td>${s.von ? esc(deDatum(s.von) + (s.bis && s.bis !== s.von ? " – " + deDatum(s.bis) : "")) : ""}</td><td class="klein">${esc((s.auditoren || []).join(", "))}</td></tr>`).join("")
      || `<tr><td colspan="8" class="muted">Keine Standortangaben in den Positionen gefunden.</td></tr>`}</tbody></table>
    <div class="row" style="gap:8px;margin-top:6px"><span class="muted klein">Die Standorte stehen in der Standortliste des Stammdatenblatts.</span><span class="spacer"></span>
      <button class="sekundaer klein" data-dqs-neu title="Bestellung erneut auswerten: leere Felder des Auditteams füllen, Standortliste ergänzen (nichts wird überschrieben)">↻ Erneut auswerten und übernehmen</button></div>`;
}

async function speichereFelder(werte, na) {
  const a = S.audit;
  try {
    const neu = await api("PUT", `/api/audits/${a.id}/stammdaten`, na ? { werte, na } : { werte });
    const vorher = a.phase;
    S.audit = neu;
    zeigeAktiv();
    if (neu.sync) S.letzteSync = neu.sync.zeit;
    if (neu.geaendert && neu.geaendert.length) {
      if (!auswirkungAn() && neu.sync) {
        const n = neu.sync.dokumente.filter(d => d.aenderungen && d.aenderungen.length).length;
        const zw = neu.geaendert.includes("Zweisprachig")
          ? (neu.stammdaten && neu.stammdaten.Zweisprachig
            ? " Die englischen Texte werden jetzt im Hintergrund übersetzt und danach eingefügt (siehe Hintergrundaufgaben)."
            : " Die englischen Texte werden im Hintergrund wieder entfernt.") : "";
        toast(`Gespeichert. ${n} Dokument(e) aktualisiert.${zw}`, false, zw ? 9000 : undefined);
      } else if (!auswirkungAn()) toast("Gespeichert.", false, 1500);
      if (neu.geaendert.includes("Organisation")) ladeAuditListe().then(() => ($("#audit-switch").value = neu.id));
    }
    if (neu.auswirkung) zeigeAuswirkung(neu.auswirkung);
    if (vorher === "bestaetigt" && neu.phase === "entwurf") toast("Stammdaten geändert – Bestätigung aufgehoben. Bitte erneut prüfen und bestätigen.", false, 6000);
    // Markierungen aktualisieren, ohne die Seite neu aufzubauen (Fokus bleibt erhalten)
    felder().forEach(f => {
      const w = $(`#wrap_${f.key}`); if (!w) return;
      const fehlt = neu.pruefung.fehlend.some(x => x.feld === f.key) || neu.pruefung.fehler.some(x => x.feld === f.key && !x.text.includes("widersprüchlich"));
      w.classList.toggle("fehlt", fehlt);
      const na = (neu.na || []).includes(f.key);
      w.classList.toggle("na", na);
      const nb = $(".na-btn", w); if (nb) nb.classList.toggle("an", na);
    });
    // Automatisch gesetzte/vorausgefüllte Werte anzeigen (nicht das Feld, in dem gerade getippt wird)
    felder().forEach(f => {
      const el = $(`#f_${f.key}`);
      if (!el || el === document.activeElement) return;
      const v = neu.stammdaten[f.key] ?? "";
      if (f.typ === "checkbox") el.checked = !!v;
      else if (f.typ === "datum") el.value = deDatum(v);
      else if (el.tagName === "SELECT") {
        if (v && ![...el.options].some(o => o.value === v)) el.add(new Option(v, v, true, true));
        el.value = v;
      } else el.value = v;
    });
    renderPruefung();
    zeigeSyncLeiste();
  } catch (e) {
    toast(e.message, true, 6000);
    renderAudit();
  }
}

const QUELL_ENDUNGEN = [".docx", ".docm", ".xlsx", ".xlsm", ".pdf", ".txt", ".csv"];
S.quellDateien = [];
// Dateien, die neben die Ablagefläche fallen, nicht im Browser öffnen
window.addEventListener("dragover", e => e.preventDefault());
window.addEventListener("drop", e => e.preventDefault());

function dropzoneEinrichten() {
  const dz = $("#dropzone"), inp = $("#quellen");
  S.quellDateien = [];
  const hinzu = files => {
    const abgelehnt = [];
    for (const f of files) {
      const ok = QUELL_ENDUNGEN.some(x => f.name.toLowerCase().endsWith(x));
      if (!ok) { abgelehnt.push(f.name); continue; }
      if (!S.quellDateien.some(g => g.name === f.name && g.size === f.size)) S.quellDateien.push(f);
    }
    if (abgelehnt.length) toast(`Nicht unterstütztes Format, ignoriert: ${abgelehnt.join(", ")}`, true, 6000);
    zeigeListe();
  };
  const zeigeListe = () => {
    const l = $("#dz-liste");
    if (!S.quellDateien.length) { l.innerHTML = ""; return; }
    l.innerHTML = `<ul class="dz-dateien">${S.quellDateien.map((f, i) => `<li><span>${esc(f.name)}</span>
        <span class="muted klein">${Math.max(1, Math.round(f.size / 1024))} KB</span>
        <button type="button" class="klein sekundaer" data-dzweg="${i}" title="Aus der Liste nehmen">✕</button></li>`).join("")}</ul>
      <div class="row"><span class="spacer"></span><button type="button" class="sekundaer" id="dz-leeren">Liste leeren</button>
        <button type="button" id="dz-einlesen">${S.quellDateien.length} Datei(en) einlesen</button></div>`;
    $$("[data-dzweg]", l).forEach(b => b.onclick = () => { S.quellDateien.splice(+b.dataset.dzweg, 1); zeigeListe(); });
    $("#dz-leeren").onclick = () => { S.quellDateien = []; zeigeListe(); };
    $("#dz-einlesen").onclick = async () => {
      const b = $("#dz-einlesen"); b.disabled = true; b.textContent = "Wird eingelesen …";
      try { await quellenEinlesen(S.quellDateien); S.quellDateien = []; }
      catch (e) { b.disabled = false; b.textContent = `${S.quellDateien.length} Datei(en) einlesen`; }
    };
  };
  dz.onclick = () => inp.click();
  dz.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); inp.click(); } };
  inp.onchange = e => { hinzu(e.target.files); inp.value = ""; };
  let tiefe = 0;
  dz.ondragenter = e => { e.preventDefault(); tiefe++; dz.classList.add("aktiv"); };
  dz.ondragover = e => { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; };
  dz.ondragleave = () => { if (--tiefe <= 0) { tiefe = 0; dz.classList.remove("aktiv"); } };
  dz.ondrop = e => { e.preventDefault(); tiefe = 0; dz.classList.remove("aktiv"); hinzu(e.dataTransfer.files); };
}

async function quellenEinlesen(files) {
  const dateien = [];
  for (const f of files) {
    const buf = await f.arrayBuffer();
    let bin = ""; const bytes = new Uint8Array(buf);
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    dateien.push({ name: f.name, daten: btoa(bin) });
  }
  const r = await tryApi("POST", `/api/audits/${S.audit.id}/quellen`, { dateien });
  // Ben (15.12.2026): ein Auditplan liefert nur die Auditsessions (vorhandene Planung erst nach Rückfrage ersetzen)
  if (r.plan) {
    let p = r.plan;
    if (p.rueckfrage && confirm(p.rueckfrage)) {
      const plaene = dateien.filter(d => r.hinweise.some(h => h.startsWith(d.name + ": Auditplan")));
      p = await tryApi("POST", `/api/audits/${S.audit.id}/planung/uebernehmen`, { dateien: plaene, ersetzen: true });
    }
    if (p && !p.rueckfrage) toast(`Auditplan: nur die Auditsessions übernommen – ${p.tage} Audittag(e), ${p.sitzungen} Zeile(n)`
      + (p.umsetzung && p.umsetzung.length ? `, Daten in den Auditzeitraum gelegt: ${p.umsetzung.join(", ")}` : "") + ".", false, 10000);
  }
  S.audit = r.audit;
  renderAudit();
  if (r.auswirkung) zeigeAuswirkung(r.auswirkung);
  const fm = feldMap();
  if (!$("#quellen-ergebnis")) {
    toast(`${r.uebernommen.length} Angabe(n) aus den Quelldokumenten übernommen${r.konflikte.length ? `, ${r.konflikte.length} widersprüchlich – bitte im Stammdatenblatt prüfen` : ""}.`, !!r.konflikte.length, 7000);
    return;
  }
  $("#quellen-ergebnis").innerHTML = `<div class="hinweis ${r.konflikte.length ? "warn" : "ok"}">
    ${r.uebernommen.length} Angabe(n) übernommen${r.uebernommen.length ? ": " + r.uebernommen.map(k => esc(fm[k]?.label || k)).join(", ") : ""}.
    ${r.konflikte.length ? `<br><b>${r.konflikte.length} widersprüchliche Angabe(n)</b> – bitte bei den markierten Feldern den gültigen Wert wählen: ${r.konflikte.map(k => esc(fm[k]?.label || k)).join(", ")}` : ""}
    ${r.hinweise.length ? `<ul>${r.hinweise.map(h => `<li>${esc(h)}</li>`).join("")}</ul>` : ""}</div>`;
}

function renderPruefung() {
  const a = S.audit, p = a.pruefung, el = $("#pruefung"), akt = $("#aktionen");
  if (!el) return;
  const fm = feldMap();
  el.innerHTML = `
    ${p.vollstaendig ? `<div class="hinweis ok">Alle Pflichtangaben sind vorhanden und es gibt keine widersprüchlichen Angaben.</div>` : ""}
    ${p.fehlend.length ? `<div class="hinweis err"><b>Fehlende Pflichtangaben (${p.fehlend.length}):</b>
       <ul>${p.fehlend.map(f => `<li><a href="#" data-goto="${f.feld}">${esc(f.label)}</a> <span class="muted">(${esc(f.gruppe)})</span></li>`).join("")}</ul></div>` : ""}
    ${p.fehler.length ? `<div class="hinweis err"><b>Zu klären:</b><ul>${p.fehler.map(f => `<li><a href="#" data-goto="${f.feld}">${esc(f.text)}</a></li>`).join("")}</ul></div>` : ""}
    ${p.warnungen.length ? `<div class="hinweis warn"><b>Hinweise:</b><ul>${p.warnungen.map(f => `<li>${esc(f.text)}</li>`).join("")}</ul></div>` : ""}
    <details class="klein muted"><summary>Warum sind diese Felder Pflicht?</summary><p>${esc(p.pflichtfelder_begruendung)}</p>
      <p>Pflichtfelder: ${S.cfg.pflichtfelder.map(k => esc(fm[k]?.label || k)).join(", ")}. Anpassbar unter „Einstellungen“.</p></details>`;
  $$("[data-goto]", el).forEach(x => x.onclick = ev => {
    ev.preventDefault();
    const w = $(`#wrap_${x.dataset.goto}`);
    if (w) { w.closest("details").open = true; w.scrollIntoView({ block: "center" }); $("input,select,textarea", w)?.focus(); }
  });
  if (a.phase === "angelegt") {
    akt.innerHTML = `<span class="muted">Auditordner: <span class="pfad">${esc(a.folder)}</span></span><span class="spacer"></span>
      <button class="sekundaer" id="ordner">Ordner im Finder öffnen</button>`;
    $("#ordner").onclick = () => tryApi("POST", `/api/audits/${a.id}/ordner-oeffnen`);
    return;
  }
  const bestaetigt = a.phase === "bestaetigt";
  akt.innerHTML = `
    <span>${bestaetigt ? `<span class="badge ok">Stammdaten bestätigt am ${deZeit(a.confirmed_at)}</span>` :
      p.vollstaendig ? `<span class="badge info">Bereit zur Bestätigung</span>` : `<span class="badge err">Noch nicht vollständig</span>`}</span>
    <span class="spacer"></span>
    <button class="ghost" id="loeschen" title="Entwurf verwerfen">Entwurf löschen</button>
    ${bestaetigt ? `<button class="sekundaer" id="aufheben">Bestätigung aufheben</button>
      <button id="anlegen">Audit anlegen – Ordner erstellen und Dokumente kopieren</button>`
      : `<button id="bestaetigen" ${p.vollstaendig ? "" : "disabled"}>Stammdaten geprüft – bestätigen</button>`}`;
  $("#loeschen").onclick = async () => {
    if (!confirm("Diesen Entwurf wirklich löschen? Es wurden noch keine Dateien angelegt.")) return;
    await tryApi("DELETE", `/api/audits/${a.id}`, undefined, "Entwurf gelöscht.");
    location.hash = "#/";
  };
  if ($("#bestaetigen")) $("#bestaetigen").onclick = async () => {
    S.audit = await tryApi("POST", `/api/audits/${a.id}/bestaetigen`, {}, "Stammdaten bestätigt.");
    renderAudit(); zeigeAktiv();
  };
  if ($("#aufheben")) $("#aufheben").onclick = async () => {
    S.audit = await tryApi("POST", `/api/audits/${a.id}/bestaetigung-aufheben`, {});
    renderAudit(); zeigeAktiv();
  };
  if ($("#anlegen")) $("#anlegen").onclick = async () => {
    const v = await api("GET", `/api/audits/${a.id}/vorlagen`);
    const n = v.vorlagen.filter(x => x.ausgewaehlt).length;
    if (!confirm(`Audit jetzt anlegen?\n\nDer Auditordner wird erstellt und ${n} ausgewählte(s) Dokument(e) werden kopiert und mit den Stammdaten befüllt. Die Vorlagen bleiben unverändert.`)) return;
    const r = await tryApi("POST", `/api/audits/${a.id}/anlegen`, {});
    let msg = `Audit angelegt:\n${r.ordner}\n${r.kopiert.length} Dokument(e) kopiert.`;
    if (r.konflikte.length) msg += `\n${r.konflikte.length} Konflikt(e) – siehe „Dokumente“.`;
    toast(msg, false, 8000);
    location.hash = `#/audit/${a.id}/dokumente`;
  };
}

/* ---------------------------------------------------------------- Vorlagenliste */
async function ladeVorlagen(el, nachtrag) {
  const a = S.audit;
  let v;
  try { v = await api("GET", `/api/audits/${a.id}/vorlagen`); } catch (e) { el.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  const statusBadge = x => {
    if (x.status === "übernommen") return `<span class="badge ok">übernommen ${x.kopiert_am ? deZeit(x.kopiert_am) : ""}</span>${x.neuere_fassung ? ` <span class="badge warn" title="Die Vorlage wurde nach der Übernahme geändert">neuere Vorlagenfassung</span>` : ""}`;
    if (x.status === "konflikt") return `<span class="badge err" title="${esc(x.meldung || "")}">Konflikt</span>`;
    if (x.status === "übersprungen") return `<span class="badge">übersprungen</span>`;
    if (x.ausgewaehlt) return `<span class="badge info">${nachtrag ? "ausgewählt" : "wird beim Anlegen übernommen"}</span>`;
    return `<span class="muted klein">nicht ausgewählt</span>`;
  };
  el.innerHTML = `
    <div class="row"><div class="muted klein">Vorlagenordner: <span class="pfad">${esc(v.ordner)}</span>
      ${S.cfg.vorlagen_unterordner_durchsuchen ? "(inkl. Unterordner)" : ""}</div><span class="spacer"></span>
      <button class="sekundaer klein" id="vl-neu">Liste aktualisieren</button></div>
    ${v.fehler ? `<div class="hinweis err">${esc(v.fehler)}</div>` : ""}
    ${!nachtrag ? `<p class="muted klein">Kreuze jedes benötigte Dokument einzeln an. Die Auswahl kopiert noch nichts – kopiert wird erst beim Anlegen des Audits.</p>`
      : `<p class="muted klein">Haken setzen übernimmt das Dokument sofort in den Auditordner. Haken entfernen nimmt es nach Rückfrage wieder heraus –
        die Datei wird nicht endgültig gelöscht, sondern nach „.auditmanager/entfernt“ im Auditordner verschoben.
        ${(S.cfg.je_standard_vorlagen || []).length ? `Dokumente mit „${esc(S.cfg.je_standard_vorlagen.join("“, „"))}“ im Namen werden je Standard einmal angelegt (z. B. „A00F251 - Freigabeprotokoll_ISO 9001.docx“).` : ""}
        ${(S.cfg.je_auditor_vorlagen || []).length ? `Dokumente mit „${esc(S.cfg.je_auditor_vorlagen.join("“, „"))}“ im Namen werden je Auditor einmal angelegt, mit den Initialen am Ende (z. B. „A00F212 - Notizen_el_BH.docx“).` : ""}</p>`}
    ${istKritis() ? `<p class="muted klein">KRITIS-Audit (${esc(KRITIS_UMFAENGE[a.variante] || "KRITIS")}): vorausgewählt nach dem Prüfumfang. Spalte „Ziel“ zeigt, ob das Dokument in „Dokumente BSI“ (Paket für den Betreiber/das BSI) oder „Dokumente TNC“ (Workflow) kommt.</p>` : ""}
    ${v.vorlagen.length ? `<table><thead><tr><th style="width:34px"></th><th>Dateiname</th><th>${istKritis() ? "Ziel" : "Speicherort"}</th><th>Typ</th><th>Befüllung</th><th>Übernahmestatus</th></tr></thead><tbody>
      ${v.vorlagen.map(x => {
        const fix = x.status === "übernommen";
        const checked = nachtrag ? (fix || x.status === "konflikt") : x.ausgewaehlt;
        return `<tr>
        <td><input type="checkbox" data-rel="${esc(x.rel_path)}" data-name="${esc(x.name)}" data-fix="${fix ? 1 : ""}" ${checked ? "checked" : ""}></td>
        <td>${esc(x.name)}${x.kritis_titel ? `<div class="muted klein">${esc(x.kritis_titel)}</div>` : ""}</td>
        <td class="muted">${x.kritis_ordner ? `<span class="badge ${x.kritis_gruppe === "BSI" ? "info" : ""}">${esc(x.kritis_ordner)}</span>` : esc(x.ordner || "–")}</td><td>${esc(x.typ)}</td>
        <td class="klein">${esc(x.unterstuetzung)}${x.felder ? ` <span class="muted">(${x.felder} ${zertstelle() === "DQS" ? "Felder" : "Stammdatenfelder"} erkannt)</span>` : x.felder === 0 ? ` <span class="muted">(nur Kopfzeile)</span>` : ""}</td>
        <td>${statusBadge(x)}${x.status === "konflikt" && nachtrag ? `<div class="klein" style="margin-top:4px">
          <button type="button" class="klein sekundaer" data-konf="${esc(x.rel_path)}" data-akt="ueberspringen">Vorhandene behalten</button>
          <button type="button" class="klein sekundaer" data-konf="${esc(x.rel_path)}" data-akt="neue_fassung">Zusätzlich als neue Fassung</button></div>` : ""}
          ${fix && x.neuere_fassung && nachtrag ? `<div style="margin-top:4px"><button type="button" class="klein sekundaer" data-konf="${esc(x.rel_path)}" data-akt="neue_fassung">Neue Fassung zusätzlich übernehmen</button></div>` : ""}</td></tr>`;
      }).join("")}</tbody></table>` : `<div class="leer">Keine Dokumente im Vorlagenordner gefunden.</div>`}
    ${v.nicht_mehr_vorhanden.length ? `<div class="hinweis warn">Nicht mehr im Vorlagenordner: ${v.nicht_mehr_vorhanden.map(x => esc(x.name)).join(", ")}</div>` : ""}
`;
  $("#vl-neu", el).onclick = () => ladeVorlagen(el, nachtrag);
  if (!nachtrag) {
    $$("input[data-rel]", el).forEach(cb => cb.onchange = async () => {
      await tryApi("PUT", `/api/audits/${a.id}/auswahl`, { rel_path: cb.dataset.rel, ausgewaehlt: cb.checked });
      S.audit = await api("GET", `/api/audits/${a.id}`);
      ladeVorlagen(el, nachtrag); renderPruefung();
    });
  } else {
    $$("input[data-rel]", el).forEach(cb => cb.onchange = async () => {
      if (!cb.checked && cb.dataset.fix) {
        const ok = confirm(`„${cb.dataset.name}“ aus dem Audit entfernen?\n\nDie daraus erstellte(n) Datei(en) werden aus dem Auditordner genommen. ` +
          `Sie werden nicht endgültig gelöscht, sondern in den Unterordner „.auditmanager/entfernt“ des Auditordners verschoben und können von dort zurückgeholt werden.`);
        if (!ok) { cb.checked = true; return; }
      }
      let r;
      try { r = await api("PUT", `/api/audits/${a.id}/auswahl`, { rel_path: cb.dataset.rel, ausgewaehlt: cb.checked }); }
      catch (e) { toast(e.message, true, 9000); cb.checked = !cb.checked; return; }
      const e = r.ergebnis;
      if (e && e.entfernt) toast(e.entfernt.length ? `Entfernt: ${e.entfernt.map(x => x.datei).join(", ")}\nWiederherstellbar unter ${e.ordner}` : "Haken entfernt.", false, 9000);
      else if (e && e.kopiert) zeigeKopierErgebnis(e);
      renderAudit();
    });
    $$("[data-konf]", el).forEach(b => b.onclick = async () => {
      const r = await tryApi("POST", `/api/audits/${a.id}/dokumente-hinzufuegen`,
        { rel_paths: [b.dataset.konf], konflikt_aktionen: { [b.dataset.konf]: b.dataset.akt } });
      zeigeKopierErgebnis(r);
      tabDokumente($("#tab"));
    });
  }
}

function zeigeKopierErgebnis(r) {
  let m = `${r.kopiert.length} Dokument(e) übernommen und mit Stammdaten ergänzt.`;
  if (r.uebersprungen.length) m += `\nÜbersprungen: ` + r.uebersprungen.map(u => `${u.rel_path} (${u.grund})`).join("; ");
  if (r.konflikte.length) m += `\nKonflikte: ` + r.konflikte.map(k => k.text).join("; ") + "\nNichts wurde überschrieben – bitte in der Liste entscheiden.";
  toast(m, r.konflikte.length > 0, 9000);
}

/* ---------------------------------------------------------------- KRITIS-Freigabe (Ben, 18.12.2026) */
// Pflichtdokumente aus dem Freigabeprotokoll der A501-F-202, getrennt nach „Dokumente BSI“ und „Dokumente TNC“
async function tabKritis(t) {
  const a = S.audit;
  let F;
  try { F = await api("GET", `/api/audits/${a.id}/kritis/freigabe`); } catch (e) { t.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  const lampe = { ok: ["🟢", "ok"], vorlage: ["🟡", "warn"], fehlt: ["🔴", "err"], optional: ["⚪", ""], entfaellt: ["⚪", ""] };
  const gruppe = g => `<div class="card kritis-gruppe">
    <div class="row"><h2 style="margin:0">${esc(F.ordner[g])}</h2><span class="muted klein" style="margin-left:8px">${g === "BSI" ? "Paket für den Betreiber (doppeltes ZIP, reicht er beim BSI ein)" : "für den TNC-Workflow"}</span>
      <span class="spacer"></span>${F.angelegt ? `<button type="button" class="sekundaer klein" data-kr-oeffnen="${g}">Im Finder öffnen</button>` : ""}</div>
    <table style="table-layout:fixed;width:100%"><tbody>${F.gruppen[g].map(e => `<tr class="${e.gilt ? "" : "muted"}"><td style="width:28px">${lampe[e.status][0]}</td>
      <td style="overflow-wrap:anywhere">${esc(e.titel)}${e.dateien.length ? `<div class="muted klein">${e.dateien.map(x => esc(x.split("/").pop())).join("<br>")}</div>` : ""}</td>
      <td style="width:150px"><span class="badge ${lampe[e.status][1]}" style="white-space:normal">${esc(e.text)}</span></td></tr>`).join("")}</tbody></table>
    ${F.angelegt ? `<div class="dropzone" tabindex="0" data-kr-zone="${g}" style="margin-top:10px"><input type="file" multiple hidden>
      <div class="dz-text">Dateien für „${esc(F.ordner[g])}“ hierher ziehen oder klicken (z. B. ${g === "BSI" ? "PD.A vom Kunden, unterschriebenes Nachweisdokument KI" : "Beauftragung, Kalkulation, Eigenbewertung des Betreibers"}). Vorhandenes wird nie überschrieben.</div></div>` : ""}
  </div>`;
  t.innerHTML = `<div class="card"><div class="row"><b>KRITIS-Freigabe – ${esc(F.umfang_text)}</b><span class="spacer"></span>
      ${F.angelegt ? `<span class="badge ${F.vollstaendig === F.pflicht ? "ok" : "warn"}">${F.vollstaendig} von ${F.pflicht} Pflichtdokumenten vorhanden</span>` : ""}</div>
    <p class="muted klein">Checkliste aus dem Freigabeprotokoll der A501-F-202. 🟢 vorhanden · 🟡 nur die leere Vorlage liegt da · 🔴 fehlt · ⚪ optional bzw. entfällt beim gewählten Prüfumfang.
      Prüfbericht, PD.C, PD.B und PE.A erzeugen bisher die Makros der F202 bzw. du selbst; das übernimmt die App in einer späteren Stufe.</p>
    ${F.angelegt ? "" : `<div class="hinweis">Die Ordner „${esc(F.ordner.BSI)}“ und „${esc(F.ordner.TNC)}“ entstehen beim Anlegen des Audits.</div>`}</div>
    <div class="kritis-spalten" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:12px">${gruppe("BSI")}${gruppe("TNC")}</div>`;
  $$("[data-kr-oeffnen]", t).forEach(b => b.onclick = () => tryApi("POST", `/api/audits/${a.id}/kritis/ordner-oeffnen`, { gruppe: b.dataset.krOeffnen }));
  $$("[data-kr-zone]", t).forEach(z => ablageEinrichten(z, async files => {
    for (const d of await dateienAlsBase64(files)) {
      const r = await tryApi("POST", `/api/audits/${a.id}/kritis/ablegen`, { gruppe: z.dataset.krZone, datei: d }, `Abgelegt: ${d.name}`);
      if (!r) break;
    }
    tabKritis(t);
  }));
}

/* ---------------------------------------------------------------- Dokumente & Sync */
const SYNC_BADGE = { "aktuell": "ok", "Prüfung erforderlich": "err", "nicht verwaltet": "", "nicht unterstützt": "warn", "abgelegt": "", "eingelesen": "ok", "fehlt": "err", "Fehler": "err", "neu": "info" };

async function tabDokumente(t) {
  const a = S.audit;
  const d = await api("GET", `/api/audits/${a.id}/dokumente`);
  const origin = { vorlage: "aus Vorlage", extern: "im Ordner abgelegt", nachweis: "Nachweis", arbeitsfassung: "Arbeitsfassung", bericht: "Auditdokumentation", "nk-formular": "NK-Formular", quelle: "Quelldokument (eingelesen)" };
  t.innerHTML = `
    <div class="card"><div class="row"><div>Auditordner: <span class="pfad">${esc(d.ordner)}</span></div><span class="spacer"></span>
      <a href="#/audit/${a.id}/protokoll" class="klein">Änderungsprotokoll</a>
      <button class="sekundaer" id="ordner">Im Finder öffnen</button><button id="sync">Jetzt synchronisieren</button></div></div>
    ${d.pruefungen.length ? `<h2>Abweichungen zwischen Word und App prüfen (${d.pruefungen.length})</h2>
    <div class="card"><p class="muted klein">Diese Werte wurden in Word geändert oder gleichzeitig in App und Word verändert. Nichts wurde überschrieben.
      Entscheide je Feld; vor jedem Schreiben in Word wird eine Sicherung angelegt.</p>
      <table><thead><tr><th>Feld</th><th>Dokument</th><th>Wert in Word</th><th>Wert in der App</th><th>Art</th><th></th></tr></thead><tbody>
      ${d.pruefungen.map(p => {
        const f = x => typeof x === "boolean" ? (x ? "angekreuzt" : "nicht angekreuzt") : (p.typ === "datum" ? deDatum(x) : (x ?? ""));
        return `<tr><td><b>${esc(p.label)}</b></td><td class="klein">${esc(p.rel_path)}</td><td>${esc(f(p.doc_value)) || '<span class="muted">(leer)</span>'}</td>
        <td>${esc(f(p.app_value)) || '<span class="muted">(leer)</span>'}</td>
        <td>${p.kind === "konflikt" ? `<span class="badge err">beidseitig geändert</span>` : `<span class="badge warn">in Word geändert</span>`}</td>
        <td><button class="klein" data-p="${p.id}" data-a="word">Word-Wert übernehmen</button>
            <button class="klein sekundaer" data-p="${p.id}" data-a="app">App-Wert behalten</button></td></tr>`;
      }).join("")}</tbody></table></div>` : ""}
    <h2>Dokumente im Auditordner</h2>
    <div class="card">${d.dokumente.length ? `<table><thead><tr><th>Datei</th><th>Herkunft</th><th>Synchronisierung</th><th>Letzte Synchronisierung</th><th></th></tr></thead><tbody>
      ${d.dokumente.map(x => `<tr><td>${esc(x.rel_path)}</td><td class="klein">${esc(origin[x.origin] || x.origin)}</td>
        <td><span class="badge ${SYNC_BADGE[x.sync_status] ?? "warn"}">${esc(x.sync_status)}</span>
          ${x.sync_message ? `<div class="muted klein">${esc(x.sync_message)}</div>` : ""}</td>
        <td class="klein">${deZeit(x.last_sync)}</td>
        <td style="white-space:nowrap">${x.bearbeitbar || /\.(doc|pdf|xlsx?)$/i.test(x.rel_path) ? `<button class="klein sekundaer" data-open="${x.id}">Öffnen</button>` : ""}
          ${x.origin === "vorlage" ? `<button class="klein sekundaer" data-entf="${x.id}" data-name="${esc(x.rel_path)}" title="Datei wird nach .auditmanager/entfernt verschoben (wiederherstellbar)">Entfernen</button>` : ""}
          ${!x.managed && x.bearbeitbar ? `<button class="klein" data-manage="${x.id}" title="${x.origin === "nachweis" ? "Original bleibt unverändert; es entsteht eine gekennzeichnete Arbeitsfassung" : "Original wird vorher gesichert"}">Kopfzeile/Stammdaten ergänzen</button>` : ""}</td></tr>`).join("")}
      </tbody></table>` : `<div class="leer">Noch keine Dokumente.</div>`}
      <p class="muted klein">Dateien, die du selbst in den Auditordner legst, erscheinen hier automatisch. Word-Dokumente werden erst nach „Kopfzeile/Stammdaten ergänzen“ von der App verändert.
      Nachweise im Ordner „${esc(S.cfg.nachweis_unterordner)}“ bleiben immer unverändert. Alte .doc-Dateien bitte in Word als .docx speichern.</p></div>
    <h2>Weitere Dokumente aus dem Vorlagenordner hinzufügen</h2>
    <div class="card" id="nachtrag"><div class="leer">Vorlagen werden gelesen …</div></div>`;
  $("#ordner").onclick = () => tryApi("POST", `/api/audits/${a.id}/ordner-oeffnen`);
  $("#sync").onclick = async () => { await syncJetzt(false); tabDokumente(t); };
  $$("[data-open]", t).forEach(b => b.onclick = () => tryApi("POST", `/api/audits/${a.id}/dokumente/${b.dataset.open}/oeffnen`));
  $$("[data-entf]", t).forEach(b => b.onclick = async () => {
    if (!confirm(`„${b.dataset.name}“ aus dem Audit entfernen?\n\nDie Datei wird nicht endgültig gelöscht, sondern nach „.auditmanager/entfernt“ im Auditordner verschoben.`)) return;
    const r = await tryApi("POST", `/api/audits/${a.id}/dokumente/${b.dataset.entf}/entfernen`, {});
    toast(`Entfernt: ${r.datei}${r.verschoben_nach ? `\nWiederherstellbar unter ${r.verschoben_nach}` : ""}`, false, 9000);
    renderAudit();
  });
  $$("[data-manage]", t).forEach(b => b.onclick = async () => {
    const r = await tryApi("POST", `/api/audits/${a.id}/dokumente/${b.dataset.manage}/verwalten`, {});
    toast(`${r.datei}: ${r.meldung || r.status}`);
    tabDokumente(t);
  });
  $$("[data-p]", t).forEach(b => b.onclick = async () => {
    const r = await tryApi("POST", `/api/audits/${a.id}/pruefungen/${b.dataset.p}`, { aktion: b.dataset.a },
      b.dataset.a === "word" ? "Wert aus Word übernommen; andere Dokumente werden aktualisiert." : "App-Wert in Word geschrieben (Sicherung angelegt).");
    S.audit = r.audit; zeigeAktiv(); S.letzteSync = r.zeit;
    renderAudit();
  });
  ladeVorlagen($("#nachtrag"), true);
}

/* ---------------------------------------------------------------- Synchronisierung im Hintergrund */
function startSync() {
  stopSync();
  const sek = Math.max(10, +S.cfg.sync_intervall_sekunden || 30);
  S.syncTimer = setInterval(() => syncJetzt(true), sek * 1000);
  syncJetzt(true);
}
function stopSync() { if (S.syncTimer) clearInterval(S.syncTimer); S.syncTimer = null; }

async function syncJetzt(still) {
  if (!S.audit || S.audit.phase !== "angelegt") return;
  const id = S.audit.id;
  try {
    const r = await api("POST", `/api/audits/${id}/sync`, {});
    if (!S.audit || S.audit.id !== id) return; // inzwischen gewechselt
    S.letzteSync = r.zeit;
    const vorher = S.audit.offene_pruefungen;
    S.audit.offene_pruefungen = r.pruefungen.length;
    S.syncDocs = r.dokumente_liste;
    zeigeSyncLeiste();
    if (r.entfernt && r.entfernt.length) {
      toast(`NC-Dokument ohne zugehörige Feststellung entfernt (wiederherstellbar unter .auditmanager/entfernt): ${r.entfernt.join(", ")}`, false, 9000);
      if (typeof ladeDokReiter === "function") ladeDokReiter();
    }
    if (r.neu_angelegt && r.neu_angelegt.length) {
      toast(`Für den neuen Standard angelegt: ${r.neu_angelegt.join(", ")}`, false, 8000);
      if (typeof ladeDokReiter === "function") ladeDokReiter();
    }
    const geaendert = r.dokumente.filter(d => d.aenderungen && d.aenderungen.length);
    if (!still) toast(`Synchronisiert. ${geaendert.length} Dokument(e) aktualisiert, ${r.pruefungen.length} Abweichung(en) offen.`);
    else if (r.pruefungen.length > vorher) toast(`In Word wurden Änderungen erkannt – bitte unter „Dokumente“ prüfen.`, false, 6000);
    if (r.pruefungen.length !== vorher && S.tab !== "stammdaten") {
      const nav = $$(".tabs a").find(x => x.href.endsWith("/dokumente"));
      if (nav) nav.innerHTML = "Dokumente & Synchronisierung" + (r.pruefungen.length ? `<span class="badge err">${r.pruefungen.length}</span>` : "");
    }
  } catch (e) { if (!still) toast(e.message, true); }
}

function zeigeSyncLeiste() {
  const el = $("#syncleiste");
  if (!el || !S.audit) return;
  if (S.audit.phase !== "angelegt") { el.innerHTML = `Entwurf – noch kein Auditordner. Gespeichert werden nur Stammdaten, Dokumentauswahl und Einträge in der App.`; return; }
  const docs = S.syncDocs || [];
  const ok = docs.filter(d => d.sync_status === "aktuell").length;
  el.innerHTML = `Synchronisierung: ${S.letzteSync ? "zuletzt " + deZeit(S.letzteSync) : "läuft …"}
    ${docs.length ? ` · ${ok} von ${docs.filter(d => d.managed && !["nicht unterstützt", "abgelegt"].includes(d.sync_status)).length} verwalteten Dokumenten aktuell` : ""}
    ${S.audit.offene_pruefungen ? ` · <a href="#/audit/${S.audit.id}/dokumente"><b>${S.audit.offene_pruefungen} Abweichung(en) prüfen</b></a>` : ""}
    ${docs.some(d => d.sync_status.startsWith("wartet")) ? " · Dokument in Word geöffnet – Aktualisierung folgt nach dem Schließen" : ""}`;
}

/* ---------------------------------------------------------------- Arbeitsblatt Vorjahresfeststellungen */
// Auditbericht + NC-Dokumente des vorangegangenen Audits (PDF) → Listen VP / Anmerkungen (abhaken) und NC
// (Abschnitt 3 ausfüllen → „… – verifiziert.pdf“ mit Unterschrift im Ordner „Nichtkonformitäten aus vorangegangenem Audit“).
async function tabVorjahr(t) {
  const a = S.audit;
  let d, sig;
  try { [d, sig] = await Promise.all([api("GET", `/api/audits/${a.id}/vorjahr`), api("GET", "/api/unterschrift")]); }
  catch (e) { t.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  if (S.tab !== "vorjahr" || !S.audit || S.audit.id !== a.id) return;
  const neu = () => (S.tab === "vorjahr" && S.audit && S.audit.id === a.id) ? tabVorjahr(t) : Promise.resolve();
  const offen = S.vjOffen = S.vjOffen || {};
  const typ = k => d.punkte.filter(p => p.typ === k);
  const vp = typ("VP"), anm = typ("Anm"), nc = typ("NC");
  const zaehler = l => `${l.filter(p => p.besprochen).length}/${l.length} besprochen`;
  // Ben (14.12.): Abgearbeitetes ausblenden, oben ein Haken „Abgearbeitete einblenden“
  const alle = localStorage.getItem("vjAlle") === "1";
  const sichtbar = l => alle ? l : l.filter(p => !(p.typ === "NC" ? p.ausgabe : p.besprochen));
  const liste = (l0, leer) => { const l = sichtbar(l0); return l.length ? `<ul class="vj-liste">${l.map(p => `<li class="${p.besprochen ? "erledigt" : ""}">
      <label class="vj-haken"><input type="checkbox" data-bespr="${p._id}" ${p.besprochen ? "checked" : ""}></label>
      <div><div>${p.nr ? `<b>${esc(p.nr)}.</b> ` : ""}${esc(p.text)}</div>
        <div class="muted klein">${[p.bereich, p.norm].filter(Boolean).map(esc).join(" · ")}${p.besprochen_am ? ` · besprochen ${esc(deDatum(String(p.besprochen_am).slice(0, 10)))}` : ""}</div></div></li>`).join("")}</ul>`
    : `<div class="muted klein">${l0.length ? "Alle besprochen ✓" : leer}</div>`; };
  const ncKarte = p => {
    const w = p.abschnitt3 || {}, n = p.nc || {};
    const auf = !!offen[p._id];
    return `<div class="card vj-nc ${p.ausgabe ? "fertig" : ""}" data-nc="${p._id}">
      <div class="vj-nc-kopf" data-auf="${p._id}"><span class="vj-pfeil">${auf ? "▾" : "▸"}</span>
        <div style="flex:1"><b>${p.nr ? "NC " + esc(p.nr) : esc(p.quelle_name || "NC")}${n.einstufung ? ` · ${esc(n.einstufung)}` : ""}</b> ${p.bereich ? `<span class="muted">– ${esc(p.bereich)}</span>` : ""}
          <div class="klein">${esc((p.text || "").slice(0, 220))}${(p.text || "").length > 220 ? " …" : ""}</div></div>
        ${p.ausgabe ? `<span class="badge ok" title="${esc(p.ausgabe)}">✓ Abschnitt 3 im PDF</span>` : p.nur_bericht ? `<span class="badge warn">nur im Bericht</span>` : `<span class="badge err">Abschnitt 3 offen</span>`}</div>
      ${auf ? (p.nur_bericht ? `<p class="muted klein">Diese NC steht nur im Auditbericht. Lege das NC-Dokument (PDF) oben ab, um Abschnitt 3 auszufüllen.</p>` : `
      <div class="vj-nc-info klein">${n.anforderungen ? `<div><b>Anforderung:</b> ${esc(n.anforderungen)}</div>` : ""}${n.norm ? `<div><b>Norm:</b> ${esc(n.norm)}</div>` : ""}
        ${n.nachweis ? `<div><b>Objektiver Nachweis:</b> ${esc(n.nachweis)}</div>` : ""}<div class="muted">Dokument: ${esc(p.quelle_name || "")}</div></div>
      <h4 style="margin:10px 0 6px">Abschnitt 3: Verifizierung der Umsetzung</h4>
      <div class="vj-form">
        <label>Art Verifizierung<select data-a3="art">${d.arten.map(x => `<option ${x === w.art ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></label>
        <label>Datum Verifizierung${datumInput('data-a3="datum_verif"', w.datum_verif)}</label>
        <label>Es gibt Konsens über das Ergebnis der Verifizierung<span class="row" style="gap:14px">
          <label class="row klein" style="gap:4px"><input type="radio" name="k${p._id}" data-a3r="konsens" value="ja" ${w.konsens !== "n.z." ? "checked" : ""}> ja</label>
          <label class="row klein" style="gap:4px"><input type="radio" name="k${p._id}" data-a3r="konsens" value="n.z." ${w.konsens === "n.z." ? "checked" : ""}> n.z.</label></span></label>
        <label class="breit">Ergebnis<span>
          <label class="row klein" style="gap:6px"><input type="radio" name="e${p._id}" data-a3r="ergebnis" value="verifiziert" ${w.ergebnis !== "zurueckgewiesen" ? "checked" : ""}> Die wirksame Umsetzung der vereinbarten Maßnahmen ist abschließend verifiziert.</label>
          <label class="row klein" style="gap:6px"><input type="radio" name="e${p._id}" data-a3r="ergebnis" value="zurueckgewiesen" ${w.ergebnis === "zurueckgewiesen" ? "checked" : ""}> Die Behandlung der Nichtkonformität wird endgültig zurückgewiesen.</label></span></label>
        <label class="breit">Kommentare/Hinweise/Bemerkungen/Auflagen zum Ergebnis der Verifizierung<textarea data-a3="kommentar" rows="4">${esc(w.kommentar || "")}</textarea></label>
        <label>Datum${datumInput('data-a3="schlussdatum"', w.schlussdatum)}</label>
        <label>Zuständiger Auditleiter<input data-a3="auditleiter" value="${esc(w.auditleiter || "")}"></label>
        <label class="row klein breit" style="gap:6px"><input type="checkbox" data-a3c="unterschrift" ${w.unterschrift !== false ? "checked" : ""} ${sig.vorhanden ? "" : "disabled"}>
          Unterschrift darunter setzen ${sig.vorhanden ? "" : `<span class="muted">(noch keine Unterschrift hinterlegt – rechts ablegen)</span>`}</label>
      </div>
      <div class="row" style="margin-top:8px"><button data-ncschreiben>${p.ausgabe ? "Erneut ins NC-Dokument übernehmen" : "In NC-Dokument übernehmen (PDF)"}</button>
        ${p.ausgabe ? `<button class="sekundaer" data-ncoeffnen>PDF öffnen</button><span class="muted klein">${esc(p.ausgabe)}${p.ausgabe_weg ? ` · ${esc(p.ausgabe_weg)}` : ""}</span>` : ""}</div>`) : ""}
    </div>`;
  };
  t.innerHTML = `<div class="zf-layout">
    <div>
      <div class="row"><h2 style="margin:0">Validierung der Feststellungen aus dem vorangegangenen Audit</h2><span class="spacer"></span>
        <label class="row klein" style="gap:6px"><input type="checkbox" data-vjalle ${alle ? "checked" : ""}> Abgearbeitete einblenden</label></div>
      <div class="dropzone vj-zone" tabindex="0" style="margin:10px 0"><input type="file" accept=".pdf,application/pdf" multiple hidden>
        <span class="dz-text">Auditbericht und NC-Dokumente des Vorjahres hierher ziehen oder klicken (PDF). NC-Dokumente werden im Auditordner unter „${esc(d.ordner)}“ abgelegt.</span></div>
      ${d.dateien.length ? `<ul class="co-dateien">${d.dateien.map(f => `<li><span>📄 ${esc(f.name)}</span>
        <select class="klein vj-art" data-vjart="${f._id}" title="Typ von Hand ändern">
          <option value="nc" ${f.art === "nc" ? "selected" : ""}>NC-Dokument</option>
          <option value="bericht" ${f.art !== "nc" ? "selected" : ""}>Auditbericht</option></select>
        <span class="muted klein">${f.fehler ? esc(f.fehler) : f.ausgewertet ? `${f.anzahl || 0} Eintrag/Einträge` : jobLaeuft("vj-" + f._id) ? "wird ausgewertet …" : "noch nicht ausgewertet"}</span><span class="spacer"></span>
        <button class="klein sekundaer" data-vjaus="${f._id}" ${jobLaeuft("vj-" + f._id) ? "disabled" : ""}>Neu auswerten</button>
        <button class="klein ghost" data-vjdel="${f._id}" title="Aus der Liste entfernen (Datei bleibt erhalten)">✕</button></li>`).join("")}</ul>` : ""}
      <h3 class="vj-titel">Nichtkonformitäten <span class="muted klein">${nc.filter(p => p.ausgabe).length}/${nc.length} mit Abschnitt 3</span></h3>
      ${sichtbar(nc).length ? sichtbar(nc).map(ncKarte).join("") : `<div class="muted klein">${nc.length ? "Alle NC abgearbeitet ✓" : "Noch keine NC – NC-Dokumente (PDF) oben ablegen."}</div>`}
      <div class="vj-zwei">
        <div class="card"><h3 style="margin-top:0">Verbesserungspotenziale <span class="muted klein">${zaehler(vp)}</span></h3>${liste(vp, "Keine VP im Auditbericht gefunden.")}</div>
        <div class="card"><h3 style="margin-top:0">Anmerkungen <span class="muted klein">${zaehler(anm)}</span></h3>${liste(anm, "Keine Anmerkungen im Auditbericht gefunden.")}</div>
      </div>
    </div>
    <aside class="zf-seite">
      <div class="card"><h3 style="margin:0 0 6px">Stand</h3>
        <ul class="co-ampel">
          <li><span class="ampel ${nc.length && nc.every(p => p.ausgabe || p.nur_bericht) ? "gruen" : nc.length ? "rot" : ""}"></span><span>NC: ${nc.filter(p => p.ausgabe).length} von ${nc.length} verifiziert</span></li>
          <li><span class="ampel ${vp.length && vp.every(p => p.besprochen) ? "gruen" : vp.length ? "rot" : ""}"></span><span>VP: ${zaehler(vp)}</span></li>
          <li><span class="ampel ${anm.length && anm.every(p => p.besprochen) ? "gruen" : anm.length ? "rot" : ""}"></span><span>Anmerkungen: ${zaehler(anm)}</span></li></ul></div>
      <div class="card"><h3 style="margin:0 0 6px">Meine Unterschrift</h3>
        ${sig.vorhanden ? `<img src="${sig.bild}" alt="Unterschrift" class="vj-sig"><div class="row"><span class="spacer"></span><button class="klein ghost" data-sigdel>Entfernen</button></div>` : ""}
        <div class="dropzone sig-zone" tabindex="0"><input type="file" accept="image/png,image/jpeg" hidden>
          <span class="dz-text">${sig.vorhanden ? "Andere Unterschrift ablegen" : "Bild der Unterschrift hierher ziehen (PNG/JPG)"}</span></div>
        <div class="muted klein">Gilt für alle Audits, liegt nur im Datenordner der App. Weiß wird transparent.</div></div>
    </aside></div>`;
  ablageEinrichten($(".vj-zone", t), async files => {
    let r;
    try { r = await api("POST", `/api/audits/${a.id}/vorjahr/dateien`, { dateien: await dateienAlsBase64(files) }); }
    catch (e) { return toast(e.message, true, 9000); }
    if (r.abgelehnt.length) toast(`Bitte nur PDF-Dateien: ${r.abgelehnt.join(", ")}`, true, 8000);
    r.neu.forEach(id => auswerten(id));
    neu();
  });
  const auswerten = id => apiJob("POST", `/api/audits/${a.id}/vorjahr/dateien/${id}/auswerten`, {}, "Vorjahresdokument auswerten", `vj-${id}`)
    .then(() => neu()).catch(e => { toast(e.message, true, 9000); neu(); });
  $$("[data-vjaus]", t).forEach(b => b.onclick = () => { auswerten(b.dataset.vjaus); setTimeout(neu, 300); });
  const alleBox = $("[data-vjalle]", t);
  if (alleBox) alleBox.onchange = () => { localStorage.setItem("vjAlle", alleBox.checked ? "1" : "0"); neu(); };
  $$("[data-vjart]", t).forEach(s => s.onchange = async () => {
    try { await api("PUT", `/api/audits/${a.id}/vorjahr/dateien/${s.dataset.vjart}`, { art: s.value }); }
    catch (e) { toast(e.message, true, 9000); return neu(); }
    if (s.value === "nc") toast(`Als NC-Dokument eingeordnet – Kopie im Auditordner unter „${d.ordner}“.`, false, 7000);
    auswerten(s.dataset.vjart); setTimeout(neu, 300);
  });
  $$("[data-vjdel]", t).forEach(b => b.onclick = async () => {
    if (!confirm("Aus der Liste entfernen? Die abgeleiteten Einträge verschwinden; die PDF-Datei selbst bleibt erhalten.")) return;
    const r = await tryApi("DELETE", `/api/audits/${a.id}/vorjahr/dateien/${b.dataset.vjdel}`, undefined, "Entfernt.");
    if (r && r.hinweis) toast(r.hinweis, false, 7000);
    neu();
  });
  $$("[data-bespr]", t).forEach(c => c.onchange = async () => { await tryApi("PUT", `/api/audits/${a.id}/vorjahr/punkte/${c.dataset.bespr}`, { besprochen: c.checked }); neu(); });
  $$("[data-auf]", t).forEach(k => k.onclick = () => { offen[k.dataset.auf] = !offen[k.dataset.auf]; neu(); });
  $$(".vj-nc", t).forEach(k => {
    const werte = () => {
      const w = {};
      $$("[data-a3]", k).forEach(x => { w[x.dataset.a3] = x.dataset.datum ? (isoAusDe(x.value) || "") : x.value; });
      $$("[data-a3r]:checked", k).forEach(x => { w[x.dataset.a3r] = x.value; });
      $$("[data-a3c]", k).forEach(x => { w[x.dataset.a3c] = x.checked; });
      return w;
    };
    const speichern = () => api("PUT", `/api/audits/${a.id}/vorjahr/punkte/${k.dataset.nc}`, { abschnitt3: werte() }).catch(e => toast(e.message, true));
    $$("[data-a3], [data-a3r], [data-a3c]", k).forEach(x => x.onchange = speichern);
    const b = $("[data-ncschreiben]", k);
    if (b) b.onclick = async () => {
      b.disabled = true;
      try {
        const r = await api("POST", `/api/audits/${a.id}/vorjahr/punkte/${k.dataset.nc}/nc`, { abschnitt3: werte() });
        toast(`Abschnitt 3 geschrieben: ${r.datei}${r.unterschrift ? " (mit Unterschrift)" : ""}${r.weg.includes("Nachtrag") ? " – Kommentar auf Nachtragsseite" : ""}${r.sicherung ? " – frühere Fassung gesichert" : ""}${r.original_entfernt ? " – abgelegtes Original aus dem Ordner genommen (gesichert unter .auditmanager/entfernt)" : ""}`, false, 9000);
        neu();
      } catch (e) { toast(e.message, true, 9000); b.disabled = false; }
    };
    const o = $("[data-ncoeffnen]", k);
    if (o) o.onclick = () => tryApi("POST", `/api/audits/${a.id}/vorjahr/punkte/${k.dataset.nc}/oeffnen`, {});
  });
  ablageEinrichten($(".sig-zone", t), async files => {
    try { await api("POST", "/api/unterschrift", { daten: (await dateienAlsBase64(files.slice(0, 1)))[0].daten }); toast("Unterschrift gespeichert."); }
    catch (e) { toast(e.message, true, 8000); }
    neu();
  });
  const sd = $("[data-sigdel]", t);
  if (sd) sd.onclick = async () => { if (confirm("Unterschrift entfernen?")) { await tryApi("DELETE", "/api/unterschrift"); neu(); } };
}

/* ---------------------------------------------------------------- Arbeitsblatt Co-Auditoren-Notizen */
// Je Co-Auditor eine Ablage für seine Notizen (beliebige Formate). Inhalte gehen im Wortlaut in die Sessions seines
// Notizen-Exemplars; rechts Ampel je Session. Mögliche Feststellungen erscheinen im Reiter „Feststellungen“.
async function tabCoAuditoren(t) {
  const a = S.audit;
  let d;
  try { d = await api("GET", `/api/audits/${a.id}/co`); } catch (e) { t.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  if ((d.neu_zugeordnet || []).length) toast(`Neu den Sessions zugeordnet: ${d.neu_zugeordnet.join(", ")}`, false, 7000);
  if (S.tab !== "coauditoren" || !S.audit || S.audit.id !== a.id) return;
  const neu = () => (S.tab === "coauditoren" && S.audit && S.audit.id === a.id) ? tabCoAuditoren(t) : Promise.resolve();
  const sOpt = (liste, wert) => `<option value="allgemein" ${wert === "allgemein" ? "selected" : ""}>Allgemein / nicht zugeordnet</option>` +
    d.sessions.filter(s => s.id !== "allgemein").map(s => `<option value="${esc(s.id)}" ${s.id === wert ? "selected" : ""}>${esc(s.label)}</option>`).join("");
  const kiTxt = d.ki && d.ki.bereit ? `Zuordnung mit ${d.ki.anbieter === "claude" ? "Claude" : "lokaler KI"} (Einsatzfall „Co-Auditoren-Notizen auswerten“ auf der Prompts-Seite)`
    : "Ohne KI: Zuordnung über Session-Nummern (z. B. „1.2“) und Themen-Überschriften in den Notizen";
  if (!d.coauditoren.length) {
    t.innerHTML = `<div class="card"><h2 style="margin-top:0">Co-Auditoren-Notizen</h2><p>${esc(d.hinweis)}</p>
      <p class="muted">Trage die Co-Auditoren im <a href="#/audit/${a.id}/stammdaten">Stammdatenblatt</a> unter „Auditteam“ ein (mit E-Mail-Adresse).</p></div>`;
    return;
  }
  // Ben (15.12.2026): Reiter Stufe 1 / Stufe 2 auch bei den Notizen
  const coS1 = s => /^S1-/.test(String(s.nr || ""));
  const coMitS1 = d.sessions.some(coS1);
  if (S.coStufeAudit !== a.id && coMitS1) {   // Ben (17.12.2026): Stufe, die heute dran ist
    S.coStufeAudit = a.id;
    S.coStufe = stufeFuerHeute(d.sessions.filter(s => s.id !== "allgemein").map(s => [coS1(s) ? "stufe1" : "audit", s.datum]), "stufe1");
  }
  if (!coMitS1) S.coStufe = "audit"; else if (!["stufe1", "audit"].includes(S.coStufe)) S.coStufe = "stufe1";
  const coIn = s => !coMitS1 || (S.coStufe === "stufe1") === coS1(s);
  const coSessStufe = Object.fromEntries(d.sessions.filter(s => s.id !== "allgemein").map(s => [s.id, coIn(s)]));
  const karte = c => {
    const jeSession = {};
    c.notizen.filter(n => coSessStufe[n.session] !== false).forEach(n => (jeSession[n.session] = jeSession[n.session] || []).push(n));
    const reihenfolge = ["allgemein", ...d.sessions.filter(s => s.id !== "allgemein").map(s => s.id)];
    const verwaist = Object.keys(jeSession).filter(k => !reihenfolge.includes(k));
    const vs = c.vorschlaege;
    return `<div class="card co-karte" id="co-${esc(c.kuerzel)}">
      <div class="row"><h3 style="margin:0">${esc(c.name)} <span class="badge">${esc(c.kuerzel)}</span></h3><span class="spacer"></span>
        ${c.email ? `<a class="klein" href="mailto:${esc(c.email)}">✉ ${esc(c.email)}</a>` : `<span class="muted klein">keine E-Mail im Stammdatenblatt</span>`}</div>
      <div class="dropzone co-zone" tabindex="0" data-co="${esc(c.name)}"><input type="file" multiple hidden>
        <span class="dz-text">Notizen von ${esc(c.kuerzel)} hierher ziehen oder klicken – Word, PDF, Text, RTF, Excel … (auch sein ausgefülltes Notizen-Exemplar)</span></div>
      <div class="dropzone co-zone" tabindex="0" data-co="${esc(c.name)}" data-verbunden="1"><input type="file" accept=".docx,.pdf,.doc,.rtf,.txt" multiple hidden>
        <span class="dz-text">Aus verbundenem Audit übernehmen: Notizen von ${esc(c.kuerzel)} aus dem Audit des verbundenen Unternehmens (Word oder PDF) – Zuordnung zu den Sessions dieses Audits, Inhalt bleibt, Sätze werden umgestellt</span></div>
      ${c.dateien.length ? `<ul class="co-dateien">${c.dateien.map(f => `<li><span>📄 ${esc(f.name)}</span>${f.verbunden ? `<span class="badge info" title="Aus dem Audit eines verbundenen Unternehmens – wird beim Auswerten inhaltsgleich umformuliert">verbundenes Audit</span>` : ""}
        <span class="muted klein">${f.analysiert_am ? `ausgewertet ${esc(deDatum(String(f.analysiert_am).slice(0, 10)))} · ${(f.sessions || []).length} Session(s)` : "noch nicht ausgewertet"}</span>
        <span class="spacer"></span><button class="klein sekundaer" data-coaus="${f._id}" ${jobLaeuft("co-" + f._id) ? "disabled" : ""}>${jobLaeuft("co-" + f._id) ? "läuft …" : f.analysiert_am ? "Neu auswerten" : "Auswerten"}</button>
        <button class="klein ghost" data-codel="${f._id}" title="Datei entfernen (wiederherstellbar)">✕</button></li>`).join("")}</ul>` : ""}
      ${vs.offen + vs.doppelt + vs.uebernommen ? `<div class="klein">Mögliche Feststellungen: <b>${vs.offen}</b> neu · ${vs.doppelt} schon in deinen · ${vs.uebernommen} übernommen –
        <a href="#/audit/${a.id}/feststellung">zum Reiter Feststellungen</a></div>` : ""}
      ${c.notizen.length ? `<h4>Notizen im Wortlaut (gehen in „Notizen ${esc(c.kuerzel)}“)</h4>
        ${[...reihenfolge, ...verwaist].filter(k => jeSession[k]).map(k => jeSession[k].map(n => `<div class="co-notiz">
          <div class="row klein"><select data-cosess="${n._id}" class="klein" style="width:auto;max-width:70%">${sOpt(d.sessions, n.session)}</select>
            <span class="muted">aus ${esc(n.quelle_name || "")}</span><span class="spacer"></span><button class="klein ghost" data-conotdel="${n._id}" title="Diesen Abschnitt entfernen">✕</button></div>
          <div class="co-text">${esc(n.text)}</div></div>`).join("")).join("")}` : ""}
    </div>`;
  };
  const dash = c => {
    c = { ...c, sessions: c.sessions.filter(coIn) };
    const mit = c.sessions.filter(s => s.notizen).length;
    return `<div class="co-dash-block"><div class="row"><b>${esc(c.kuerzel)}</b> <span class="muted klein">${esc(c.name)}</span><span class="spacer"></span>
      <span class="badge ${mit === c.sessions.length && mit ? "ok" : mit ? "warn" : "err"}">${mit}/${c.sessions.length}</span></div>
      ${c.sessions.length ? `<ul class="co-ampel">${c.sessions.map(s => `<li title="${s.vorlage ? "Textvorlage (ISO/IEC 17021-1)" : s.notizen ? "Notizen liegen vor" : s.ablauf ? "Ablauf-Thema – keine Notizen nötig" : "Noch keine Notizen"}">
        <span class="ampel ${s.notizen ? "gruen" : s.ablauf ? "grau" : "rot"}"></span><span><b>${esc(s.nr)}</b> ${esc(s.thema || "–")}<br><span class="muted klein">${esc(deDatum(s.datum))} ${esc(s.zeit || "")}</span></span></li>`).join("")}</ul>`
        : `<div class="muted klein">Keine Sessions mit ${esc(c.kuerzel)} im Auditplan.</div>`}</div>`;
  };
  t.innerHTML = `<div class="zf-layout">
    <div><div class="row"><h2 style="margin:0">Co-Auditoren-Notizen</h2><span class="spacer"></span><span class="muted klein">${esc(kiTxt)}</span></div>
      <p class="muted klein" style="margin:4px 0 12px">Der Text der Co-Auditoren wird nicht umformuliert (außer bei Notizen aus einem verbundenen Audit): Er steht wörtlich in der Spalte „Beschreibung“ ihres Notizen-Dokuments bei der passenden Session. Die Zuordnung kannst du unten je Abschnitt ändern.</p>
      ${coMitS1 ? `<nav class="tabs unterreiter stufenreiter">${["stufe1", "audit"].map(k => `<a href="#" data-costufe="${k}" class="${k === S.coStufe ? "aktiv" : ""}">${STUFEN_NAME[k]}</a>`).join("")}</nav>` : ""}
      ${d.coauditoren.map(karte).join("")}</div>
    <aside class="zf-seite"><div class="card co-dash"><h3 style="margin:0 0 6px">Sessions laut Auditplan</h3>${d.coauditoren.map(dash).join("")}</div></aside></div>`;
  $$("[data-costufe]", t).forEach(el => el.onclick = e => { e.preventDefault(); S.coStufe = el.dataset.costufe; neu(); });
  $$(".co-zone", t).forEach(zone => ablageEinrichten(zone, async files => {
    const name = zone.dataset.co;
    let r;
    try { r = await api("POST", `/api/audits/${a.id}/co/dateien`, { auditor: name, verbunden: !!zone.dataset.verbunden, dateien: await dateienAlsBase64(files) }); }
    catch (e) { return toast(e.message, true, 8000); }
    if (r.abgelehnt.length) toast(`Nicht unterstütztes Format: ${r.abgelehnt.join(", ")}`, true, 8000);
    r.neu.forEach(id => auswerten(id, files.length === 1 ? files[0].name : "Notizen"));
    neu();
  }));
  const auswerten = (id, name) => {
    apiJob("POST", `/api/audits/${a.id}/co/dateien/${id}/auswerten`, {}, `Co-Notizen auswerten: ${name}`, `co-${id}`)
      .then(r => { toast(`Ausgewertet: ${r.sessions} Session(s) zugeordnet, ${r.vorschlaege} mögliche Feststellung(en)${r.ohne_notizen ? `, ${r.ohne_notizen} Session(s) noch ohne Notizen` : ""}. ${(r.hinweise || []).filter(h => !h.startsWith("Ohne KI")).join(" ")}`, false, 9000); neu(); })
      .catch(e => { toast(e.message, true, 10000); neu(); });
    setTimeout(neu, 300);
  };
  $$("[data-coaus]", t).forEach(b => b.onclick = () => auswerten(b.dataset.coaus, b.closest("li").querySelector("span").textContent.replace("📄 ", "")));
  $$("[data-codel]", t).forEach(b => b.onclick = async () => {
    if (!confirm("Datei entfernen? Die daraus übernommenen Notizen verschwinden aus dem Notizen-Dokument; bereits übernommene Feststellungen bleiben. Die Datei wird im Datenordner unter „entfernt“ aufbewahrt.")) return;
    await tryApi("DELETE", `/api/audits/${a.id}/co/dateien/${b.dataset.codel}`, undefined, "Entfernt."); neu();
  });
  $$("[data-cosess]", t).forEach(sel => sel.onchange = async () => { await tryApi("PUT", `/api/audits/${a.id}/co/notizen/${sel.dataset.cosess}`, { session: sel.value }, "Zuordnung geändert."); neu(); });
  $$("[data-conotdel]", t).forEach(b => b.onclick = async () => {
    if (!confirm("Diesen Abschnitt aus den Notizen des Co-Auditors entfernen? (Die Originaldatei bleibt; „Neu auswerten“ holt ihn zurück.)")) return;
    await tryApi("DELETE", `/api/audits/${a.id}/co/notizen/${b.dataset.conotdel}`, undefined, "Entfernt."); neu();
  });
}

/* Reiter Feststellungen: je Co-Auditor ein Abschnitt (Text des Co-Auditors, KI-Fassung, Übernahme per Haken) */
async function coFeststellungen(box) {
  const a = S.audit;
  let d;
  try { d = await api("GET", `/api/audits/${a.id}/co/vorschlaege`); } catch (e) { return; }
  if (!box.isConnected) return;
  const mit = d.coauditoren.filter(c => c.vorschlaege.length);
  if (!mit.length) { box.innerHTML = ""; return; }
  const einst = d.einstufungen;
  const karte = v => `<div class="card co-fs" data-cov="${v._id}">
    <div class="row klein"><select data-f="einstufung" class="klein" style="width:auto">${einst.map(e => `<option ${e === v.einstufung ? "selected" : ""}>${esc(e)}</option>`).join("")}</select>
      <span class="muted">${esc(v.session_label || "ohne Session")} · aus ${esc(v.quelle_name || "")}</span><span class="spacer"></span>
      <button class="klein ghost" data-verwerfen title="Nicht übernehmen">Verwerfen</button></div>
    <div class="co-fs-felder">
      <div class="feld"><label>Text des Co-Auditors (Wortlaut)</label><textarea data-f="rohtext" rows="3">${esc(v.rohtext)}</textarea></div>
      <div class="feld"><label>KI-überarbeitet gemäß Prompt (geht in die Auditdokumente) <button type="button" class="klein sekundaer" data-ki>✨ Mit KI formulieren</button></label>
        <textarea data-f="sachverhalt" rows="3" placeholder="leer = Text des Co-Auditors">${esc(v.sachverhalt || "")}</textarea></div>
    </div>
    <div class="row"><label class="klein" style="flex:1">Normbezug <input data-f="normbezug" value="${esc(v.normbezug || "")}" placeholder="z. B. ISO 27001 A.7.2"></label>
      <button data-uebernehmen>✓ Übernahme in Feststellungen</button></div>
    ${v.fehler ? `<div class="muted klein">KI: ${esc(v.fehler)}</div>` : ""}</div>`;
  box.innerHTML = mit.map(c => {
    const offen = c.vorschlaege.filter(v => v.status === "offen"), dop = c.vorschlaege.filter(v => v.status === "doppelt"),
      ueb = c.vorschlaege.filter(v => v.status === "uebernommen"), verw = c.vorschlaege.filter(v => v.status === "verworfen");
    return `<div class="co-abschnitt"><div class="row"><h3 style="margin:0">Feststellungen von ${esc(c.name)} ${c.kuerzel ? `<span class="badge">${esc(c.kuerzel)}</span>` : ""}</h3>
      <span class="spacer"></span><span class="muted klein">${offen.length} neu · ${dop.length} schon bei dir · ${ueb.length} übernommen</span></div>
      ${offen.length ? offen.map(karte).join("") : `<div class="muted klein" style="margin:6px 0">Keine neuen möglichen Feststellungen.</div>`}
      ${dop.length ? `<details class="co-dop"><summary>${dop.length} mögliche Feststellung(en) sind schon in deinen Feststellungen enthalten</summary>
        ${dop.map(v => `<div class="co-dop-zeile" data-cov="${v._id}"><div><b>${esc(c.kuerzel)}:</b> ${esc(v.rohtext)}</div>
          <div class="muted klein">entspricht ${esc(v.gleich)}${v.gleich_text ? `: „${esc(v.gleich_text.slice(0, 160))}${v.gleich_text.length > 160 ? " …" : ""}“` : ""}</div>
          <button class="klein sekundaer" data-dochneu>Doch als eigene Feststellung prüfen</button></div>`).join("")}</details>` : ""}
      ${ueb.length ? `<div class="muted klein">Übernommen: ${ueb.map(v => `Nr. ${esc(v.feststellung_nr || "?")}`).join(", ")}</div>` : ""}
      ${verw.length ? `<details class="co-dop"><summary>${verw.length} verworfen</summary>${verw.map(v => `<div class="co-dop-zeile" data-cov="${v._id}"><div>${esc(v.rohtext)}</div><button class="klein sekundaer" data-dochneu>Wiederherstellen</button></div>`).join("")}</details>` : ""}
    </div>`;
  }).join("");
  const werte = k => Object.fromEntries([...k.querySelectorAll("[data-f]")].map(x => [x.dataset.f, x.value]));
  const speichern = (k, extra = {}) => api("PUT", `/api/audits/${a.id}/co/vorschlaege/${k.dataset.cov}`, { ...werte(k), ...extra });
  $$(".co-fs", box).forEach(k => {
    $$("[data-f]", k).forEach(x => x.onchange = () => speichern(k).catch(e => toast(e.message, true)));
    $("[data-verwerfen]", k).onclick = async () => { await speichern(k, { status: "verworfen" }); coFeststellungen(box); };
    $("[data-ki]", k).onclick = async e => {
      const b = e.target, roh = $('[data-f="rohtext"]', k), ziel = $('[data-f="sachverhalt"]', k);
      if (ziel.value.trim() && !confirm("Den vorhandenen KI-Text ersetzen?")) return;
      b.disabled = true; b.textContent = "KI formuliert …";
      try {
        const r = await apiJob("POST", `/api/audits/${a.id}/ki/formulieren`, { art: "feststellung", text: roh.value,
          kontext: { einstufung: $('[data-f="einstufung"]', k).value, normbezug: $('[data-f="normbezug"]', k).value } }, "Feststellung (Co-Auditor) formulieren", `cofs-${k.dataset.cov}`);
        await api("PUT", `/api/audits/${a.id}/co/vorschlaege/${k.dataset.cov}`, { sachverhalt: r.text });
        if (k.isConnected) ziel.value = r.text;
      } catch (err) { toast(err.message, true, 8000); }
      finally { b.disabled = false; b.textContent = "✨ Mit KI formulieren"; }
    };
    $("[data-uebernehmen]", k).onclick = async e => {
      e.target.disabled = true;
      try {
        await speichern(k);
        const r = await api("POST", `/api/audits/${a.id}/co/vorschlaege/${k.dataset.cov}/uebernehmen`, {});
        toast("In die Feststellungen übernommen – Bericht und Dokumente werden aktualisiert.");
        if (r && r.auswirkung) zeigeEintragAuswirkung("Feststellung übernommen", r.auswirkung);
        if (S.audit.phase === "angelegt") ladeDokReiter();
        tabEintraege("feststellung");
      } catch (err) { toast(err.message, true, 8000); e.target.disabled = false; }
    };
  });
  $$("[data-dochneu]", box).forEach(b => b.onclick = async () => {
    await api("PUT", `/api/audits/${a.id}/co/vorschlaege/${b.closest("[data-cov]").dataset.cov}`, { status: "offen", gleich_ignorieren: true });
    coFeststellungen(box);
  });
}

/* ---------------------------------------------------------------- Einträge (Notizen, Feststellungen …) */
function schema(kind) {
  const L = S.cfg.listen;
  const sd = S.audit.stammdaten;
  const standards = [1, 2, 3, 4].map(i => sd["Standard" + i]).filter(s => s && s !== "---");
  return {
    kontakt: { titel: "Ansprechpartner", felder: [["name", "Name"], ["funktion", "Funktion / Rolle", "auswahl", L.rolle, true], ["email", "E-Mail"], ["telefon", "Telefon"], ["bemerkung", "Bemerkung", "textarea"]], liste: ["name", "funktion", "email", "telefon"] },
    notiz: { titel: "Notizen und Gesprächsprotokolle", felder: [["typ", "Art", "auswahl", L.notiztyp], ["datum", "Datum", "datum"], ["bereich", "Bereich / Prozess"], ["beteiligte", "Beteiligte"], ["text", "Notiz / Protokoll", "textarea"]], liste: ["typ", "datum", "bereich", "beteiligte", "text"] },
    pruefbereich: { titel: "Prüfbereiche, Kriterien und Checkliste", felder: [["bereich", "Bereich / Prozess"], ["standard", "Standard", "auswahl", standards, true], ["kriterium", "Kriterium / Normkapitel"], ["frage", "Anforderung / Prüffrage", "textarea"], ["status", "Ergebnis", "auswahl", L.pruefstatus], ["nachweis", "Nachweis / Dokumentverweis"], ["bemerkung", "Bemerkung", "textarea"]], liste: ["bereich", "standard", "kriterium", "frage", "status"] },
    nachweis: { titel: "Nachweise und Dokumentverweise", felder: [["titel", "Nachweis / Dokument"], ["kriterium", "Bezug zum Kriterium"], ["datei", "Datei / Verweis (Pfad oder Bezeichnung)"], ["bemerkung", "Bemerkung", "textarea"]], liste: ["titel", "kriterium", "datei", "bemerkung"] },
    feststellung: { titel: "Feststellungen", felder: [["nr", "Nr."], ["einstufung", "Einstufung", "auswahl", S.audit.einstufungen || L.einstufung], ["standard", "Standard", "versteckt"], ["kriterium", "Hauptbezug", "versteckt"], ["kriterium_weitere", "Weitere betroffene Kapitel / Controls"], ["bereich", "Bereich / Prozess"], ["rohtext", "Mein Text (eigene Formulierung)", "textarea"], ["sachverhalt", "Sachverhalt – KI-angepasst (geht in die Auditdokumente)", "textarea"], ["sachverhalt_vorher", "", "versteckt"], ["nachweis", "Objektiver Nachweis", "textarea"]], liste: ["nr", "einstufung", "kriterium", "kriterium_weitere", "bereich", "sachverhalt"] },
    massnahme: { titel: "Maßnahmen", felder: [["feststellung", "Zu Feststellung", "feststellung"], ["massnahme", "Maßnahme", "textarea"], ["verantwortlich", "Verantwortlich"], ["frist", "Frist", "datum"], ["status", "Status", "auswahl", L.massnahmenstatus]], liste: ["feststellung", "massnahme", "verantwortlich", "frist", "status"] },
  }[kind];
}

// „✓ Validieren“ auf der Seite Feststellungen (Ben, 14.12.2026)
function fsValidierungHtml() {
  const aid = S.audit.id, R = (S.fsVal || {})[aid];
  if (!R) return jobLaeuft(`fsval-${aid}`) ? `<div class="hinweis" style="margin-top:10px">⏳ Feststellungen werden validiert …</div>` : "";
  return `<div class="card hinweis" style="margin-top:12px"><div class="row"><b>Validierung: ${R.geprueft} Feststellung(en) geprüft</b><span class="spacer"></span><button class="ghost klein" id="fs-val-zu">Schließen</button></div>
    <div class="klein">${R.neu_formuliert.length ? `Neu formuliert, weil der Text nicht zum Prompt der Einstufung passte: ${R.neu_formuliert.map(x => `Nr. ${esc(x.nr)}${x.grund ? ` <span class="muted">(${esc(x.grund)})</span>` : ""}`).join(", ")}. Der vorige Text steht im Dialog der Feststellung („Vorigen Text wiederherstellen“).` : R.text_geprueft ? `Die geprüften Texte (${R.text_geprueft}) passen zum Prompt ihrer Einstufung.` : ""}</div>
    ${(R.hinweise || []).map(h => `<div class="muted klein">${esc(h)}</div>`).join("")}
    ${R.gruppen.length ? `<h3 style="margin:10px 0 4px">Doppelte Feststellungen (${R.gruppen.length})</h3>` + R.gruppen.map((g, j) => `<div class="fs-gruppe" data-g="${j}">
      <div class="klein"><b>Nr. ${g.nrn.map(esc).join(" + ")}</b> ${g.texte.map(x => `<div class="muted">Nr. ${esc(x.nr)} (${esc(x.einstufung)}): ${esc(x.sachverhalt.slice(0, 220))}</div>`).join("")}</div>
      <label class="klein">Zusammengeführt (Einstufung ${esc(g.daten.einstufung)}; Normbezug: ${esc(g.daten.kriterium || "–")})</label>
      <textarea data-gtext="${j}" rows="3">${esc(g.daten.sachverhalt)}</textarea>
      <div class="row" style="gap:8px"><button class="klein" data-gok="${j}">Zusammenführen</button><button class="klein ghost" data-gweg="${j}">Nicht zusammenführen</button>
        <span class="muted klein">Nr. ${esc(g.nrn[g.ids.indexOf(g.behalten)])} bleibt, die übrigen werden gelöscht${g.texte.some(x => /^NC/i.test(x.einstufung)) ? " (NC-Dokumente wiederherstellbar entfernt)" : ""}.</span></div></div>`).join("")
      : `<div class="klein" style="margin-top:6px">Keine doppelten Feststellungen gefunden.</div>`}</div>`;
}
function fsValidierungBinden(t) {
  const aid = S.audit.id, box = $("#fs-val-box", t);
  S.fsVal = S.fsVal || {};
  $("#fs-validieren", t).onclick = async () => {
    if (jobLaeuft(`fsval-${aid}`)) return toast("Die Validierung läuft bereits.");
    delete S.fsVal[aid]; box.innerHTML = fsValidierungHtml() || `<div class="hinweis" style="margin-top:10px">⏳ Feststellungen werden validiert …</div>`;
    try {
      S.fsVal[aid] = await apiJob("POST", `/api/audits/${aid}/feststellungen/validieren`, {}, "Feststellungen validieren", `fsval-${aid}`);
    } catch (e) { toast(e.message, true, 9000); }
    if (S.audit && S.audit.id === aid && S.tab === "feststellung") tabEintraege("feststellung");
  };
  if (!box) return;
  const R = S.fsVal[aid];
  if ($("#fs-val-zu", box)) $("#fs-val-zu", box).onclick = () => { delete S.fsVal[aid]; box.innerHTML = ""; };
  $$("[data-gweg]", box).forEach(b => b.onclick = () => { R.gruppen.splice(+b.dataset.gweg, 1); box.innerHTML = fsValidierungHtml(); fsValidierungBinden(t); });
  $$("[data-gok]", box).forEach(b => b.onclick = async () => {
    const g = R.gruppen[+b.dataset.gok];
    g.daten.sachverhalt = $(`[data-gtext="${b.dataset.gok}"]`, box).value;
    if (!confirm(`Feststellungen Nr. ${g.nrn.join(", ")} zusammenführen? Die übrigen Einträge werden gelöscht.`)) return;
    b.disabled = true;
    const r = await tryApi("POST", `/api/audits/${aid}/feststellungen/zusammenfuehren`, { ids: g.ids, behalten: g.behalten, daten: g.daten }, "Zusammengeführt.");
    if (!r) { b.disabled = false; return; }
    R.gruppen.splice(+b.dataset.gok, 1);
    if (S.audit.phase === "angelegt") ladeDokReiter();
    tabEintraege("feststellung");
  });
}

// Ben (18.12.2026): Feststellungen nach Schwere gruppieren – Hauptabweichung, Nebenabweichung, VP, Anmerkung, positiver Aspekt
// (IS des Stufe-1-Verfahrens nach VP; innerhalb einer Gruppe nach Nr.)
const FS_GRUPPEN = [
  [/^\s*(nc\s*a|major|haupt)/i, "Hauptabweichungen (NC A)", "#c0392b"],
  [/^\s*(nc\s*b|minor|neben|nc\b)/i, "Nebenabweichungen (NC B)", "#e67e22"],
  [/^\s*(verbesserung|vp\b)/i, "Verbesserungspotenziale (VP)", "#d4ac0d"],
  [/^\s*identifizierte/i, "Identifizierte Schwachstellen (IS)", "#8e7cc3"],
  [/^\s*(anmerkung|hinweis|anm\b)/i, "Anmerkungen", "#2e86c1"],
  [/^\s*(positiv|pa\b|stärke)/i, "Positive Aspekte", "#27ae60"],
];
function fsRang(einst) {
  const i = FS_GRUPPEN.findIndex(g => g[0].test(String(einst || "")));
  return i < 0 ? FS_GRUPPEN.length : i;
}
// Gruppenüberschrift vor der ersten sichtbaren Karte einer Gruppe (DQS-Karten „1. Finding“, Ben 18.12.2026)
function fsGruppenKopf(liste, i, sichtbar) {
  const r = fsRang(liste[i].einstufung);
  const davor = liste.slice(0, i).some(y => sichtbar(y) && fsRang(y.einstufung) === r);
  if (davor) return "";
  const [, titel, farbe] = FS_GRUPPEN[r] || [null, "Ohne Einstufung", "#888"];
  const n = liste.filter(y => sichtbar(y) && fsRang(y.einstufung) === r).length;
  return `<div class="fs-gruppe" style="margin:16px 0 8px;background:${farbe}1a;border-left:4px solid ${farbe};font-weight:600;padding:6px 10px;border-radius:4px">${esc(titel)} <span class="muted" style="font-weight:normal">(${n})</span></div>`;
}
function fsGruppiert(liste, spalten) {
  const nr = x => parseInt(String(x.nr || "").replace(/\D/g, ""), 10) || 9999;
  const sortiert = liste.slice().sort((a, b) => fsRang(a.einstufung) - fsRang(b.einstufung) || nr(a) - nr(b));
  const out = [];
  let vorher = -1;
  sortiert.forEach(x => {
    const r = fsRang(x.einstufung);
    if (r !== vorher) {
      const [, titel, farbe] = FS_GRUPPEN[r] || [null, "Ohne Einstufung", "#888"];
      const n = sortiert.filter(y => fsRang(y.einstufung) === r).length;
      out.push({ kopf: `<tr class="fs-gruppe"><td colspan="${spalten}" style="background:${farbe}1a;border-left:4px solid ${farbe};font-weight:600;padding:6px 8px">${esc(titel)} <span class="muted" style="font-weight:normal">(${n})</span></td></tr>` });
      vorher = r;
    }
    out.push({ x });
  });
  return out;
}

async function tabEintraege(kind, t = $("#tab")) {
  const a = S.audit, sc = schema(kind);
  let liste = await api("GET", `/api/audits/${a.id}/eintraege?art=${kind}`);
  const fs = kind === "massnahme" ? await api("GET", `/api/audits/${a.id}/eintraege?art=feststellung`) : [];
  const fsName = id => { const f = fs.find(x => String(x._id) === String(id)); return f ? `${f.nr || ""} ${f.einstufung || ""} – ${(f.sachverhalt || "").slice(0, 40)}` : ""; };
  const anzeige = (k, v, typ) => typ === "datum" ? deDatum(v) : k === "feststellung" ? fsName(v) : String(v ?? "").slice(0, 160);
  // Ben (16.12.2026): Normbezug wird im Hintergrund (neu) bestimmt → ⏳ an der Zeile, bis es fertig ist
  const NORM_V = 3, nbOffen = x => kind === "feststellung" && !x.kriterium_manuell && (x.rohtext || x.sachverhalt)
    && /27001|27019|sikat/i.test(Object.values(a.stammdaten || {}).join(" ")) && (!x.normbezug_v || x.normbezug_v.v !== NORM_V);
  const typen = Object.fromEntries(sc.felder.map(f => [f[0], f[2]]));
  // Ben (17.12.2026): in der Übersicht standardmäßig ausblenden, was schon im DQS Audit-Manager steht
  // (Feststellung abgehakt und seitdem unverändert; Anmerkungen, wenn das Textfeld übernommen und unverändert ist)
  const fsDqs = kind === "feststellung" && zertstelle() === "DQS";
  // Ben (17.12.2026): zwei getrennte Haken – übertragene Feststellungen / ins DQS-Textfeld übertragene Anmerkungen
  const ohneUe = fsDqs && localStorage.getItem("fsOhneUebertragene") !== "0";
  const ohneAnm = fsDqs && localStorage.getItem("fsOhneAnmTextfeld") !== "0";
  let ueIds = new Set(), anmIds = new Set(), nAus = 0, nAnmAus = 0;
  if (fsDqs) {
    const r = await api("GET", `/api/audits/${a.id}/dqs/feststellungen`).catch(() => null);
    if (r) {
      (r.feststellungen || []).forEach(f => { if (f.uebertragen && !f.geaendert_seit) ueIds.add(String(f.id)); });
      ((r.anmerkungen || {}).im_textfeld_ids || []).forEach(i => anmIds.add(String(i)));
    }
  }
  const alleListe = liste;
  if (ohneUe) { nAus = liste.filter(x => ueIds.has(String(x._id))).length; liste = liste.filter(x => !ueIds.has(String(x._id))); }
  if (ohneAnm) { nAnmAus = liste.filter(x => anmIds.has(String(x._id))).length; liste = liste.filter(x => !anmIds.has(String(x._id))); }
  t.innerHTML = `<div class="row"><h2 style="margin:0">${esc(sc.titel)}</h2>
    ${fsDqs ? `<label class="klein" style="margin-left:14px" title="Feststellungen, die im DQS Audit-Manager als übernommen abgehakt und seitdem unverändert sind"><input type="checkbox" id="fs-ohne-ue"${ohneUe ? " checked" : ""}> In den DQS Audit-Manager übertragene Feststellungen ausblenden${nAus ? ` <span class="muted">(${nAus} ausgeblendet)</span>` : ""}</label>
      <label class="klein" style="margin-left:14px" title="Anmerkungen, die schon im Textfeld „Für den DQS Audit-Manager – Anmerkungen“ stehen"><input type="checkbox" id="fs-ohne-anm"${ohneAnm ? " checked" : ""}> Ins DQS-Textfeld übertragene Anmerkungen ausblenden${nAnmAus ? ` <span class="muted">(${nAnmAus} ausgeblendet)</span>` : ""}</label>` : ""}
    <span class="spacer"></span>
    ${kind === "feststellung" ? `<button class="sekundaer" id="fs-validieren" title="Alle Feststellungen gegeneinander abgleichen (Doppelte zusammenführen) und jeden Text gegen den Prompt seiner Einstufung prüfen">✓ Validieren</button>` : ""}
    <button id="neu">Neuer Eintrag</button></div>
    ${kind === "feststellung" ? `<div id="fs-val-box">${fsValidierungHtml()}</div>` : ""}
    <div class="card" style="margin-top:12px">${liste.length ? `<table><thead><tr>${sc.liste.map(k => `<th>${esc(sc.felder.find(f => f[0] === k)[1])}</th>`).join("")}<th></th></tr></thead><tbody>
    ${(kind === "feststellung" ? fsGruppiert(liste, sc.liste.length + 1) : liste.map(x => ({ x }))).map(({ x, kopf }) => kopf ? kopf : `<tr class="klickbar" data-id="${x._id}">${sc.liste.map(k => `<td>${esc(anzeige(k, x[k], typen[k]))}${k === "kriterium" && nbOffen(x) ? ` <span title="Normbezug wird im Hintergrund bestimmt">⏳</span>` : ""}</td>`).join("")}
      <td><button class="klein ghost" data-del="${x._id}" title="Eintrag löschen">Löschen</button></td></tr>`).join("")}</tbody></table>`
      : `<div class="leer">${alleListe.length ? "Alle Einträge sind in den DQS Audit-Manager übertragen und ausgeblendet." : "Noch keine Einträge."}</div>`}</div>
    ${kind === "feststellung" && zertstelle() === "DQS" ? `<div id="dqs-fs-box"></div>` : ""}
    ${kind === "feststellung" ? `<div id="co-fs-box"></div>` : ""}`;
  if (kind === "feststellung") { coFeststellungen($("#co-fs-box", t)); fsValidierungBinden(t); fsKiBeobachten(t); }
  if (kind === "feststellung" && zertstelle() === "DQS") dqsFeststellungen($("#dqs-fs-box", t));
  if (fsDqs) $("#fs-ohne-ue", t).onchange = e => { localStorage.setItem("fsOhneUebertragene", e.target.checked ? "1" : "0"); tabEintraege(kind, t); };
  if (fsDqs) $("#fs-ohne-anm", t).onchange = e => { localStorage.setItem("fsOhneAnmTextfeld", e.target.checked ? "1" : "0"); tabEintraege(kind, t); };
  $("#neu").onclick = () => eintragDialog(kind, {}, fs);
  $$("tr[data-id]", t).forEach(tr => tr.onclick = ev => {
    if (ev.target.dataset.del) return;
    eintragDialog(kind, liste.find(x => String(x._id) === tr.dataset.id), fs);
  });
  $$("[data-del]", t).forEach(b => b.onclick = async () => {
    const x = liste.find(y => String(y._id) === b.dataset.del) || {};
    const zus = x.nk_datei ? `\n\nDas zugehörige NC-Dokument „${x.nk_datei}“ wird ebenfalls aus dem Auditordner entfernt (in „.auditmanager/entfernt“ wiederherstellbar), sein Reiter verschwindet. Bericht, Ergebnistabelle und NC-Anzahl werden aktualisiert.` : "";
    if (!confirm("Eintrag wirklich löschen?" + zus)) return;
    const res = await tryApi("DELETE", `/api/audits/${a.id}/eintraege/${b.dataset.del}`, undefined, "Gelöscht.");
    if (res && res.auswirkung) zeigeEintragAuswirkung(kind === "feststellung" ? "Feststellung gelöscht" : "Eintrag gelöscht", res.auswirkung);
    if (S.audit.phase === "angelegt") ladeDokReiter();
    tabEintraege(kind);
  });
}

/* Ben (16.12.2026): Der KI-Sachverhalt entsteht automatisch im Hintergrund. Solange das läuft, steht ein Hinweis
   über der Tabelle; danach wird die Liste neu geladen (nicht, solange ein Dialog offen ist). */
async function fsKiBeobachten(t) {
  const a = S.audit;
  let st; try { st = await api("GET", `/api/audits/${a.id}/feststellungen/ki-status`); } catch (e) { return; }
  if (!st.laeuft) return;
  const h = document.createElement("div");
  h.className = "hinweis klein"; h.id = "fs-ki-laeuft"; h.style.marginTop = "8px";
  h.innerHTML = `<span class="jobs-spinner"></span> KI formuliert die Sachverhalte im Hintergrund (Prompt der jeweiligen Einstufung). Die Liste aktualisiert sich danach von selbst.`;
  const card = t.querySelector(".card"); if (card) card.before(h);
  if (typeof jobsPruefen === "function") jobsPruefen();
  const warte = async () => {
    if (!S.audit || S.audit.id !== a.id || S.tab !== "feststellung" || !document.body.contains(h)) return;
    try { st = await api("GET", `/api/audits/${a.id}/feststellungen/ki-status`); } catch (e) { st = { laeuft: true }; }
    if (st.laeuft || $("#modal").open) { setTimeout(warte, 4000); return; }
    tabEintraege("feststellung", t);
  };
  setTimeout(warte, 4000);
}

/* DQS (Ben, 17.12.2026): Anmerkungen kommen nicht als Eintrag, sondern in ein Textfeld des DQS Audit-Managers.
   „✓ Validieren“ erzeugt den Freitext (ein Absatz je Anmerkung); Bens Änderungen bleiben, Neues kommt dann als Vorschlag. */
function dqsAnmerkungenHtml(A) {
  return `<div class="card dqs-fs dqs-anm" style="margin-top:12px"><div class="row" style="gap:8px;flex-wrap:wrap"><h3 style="margin:0">Für den DQS Audit-Manager – Anmerkungen (Textfeld)</h3>
      <span class="badge">${A.anzahl} Anmerkung(en)</span>
      ${A.uebertragen ? `<span class="badge ok">✓ übertragen ${esc(deDatum(A.uebertragen.slice(0, 10)))}</span>` : ""}
      ${A.geaendert_seit ? `<span class="badge warn" title="Der Text hat sich seit der Übertragung geändert – bitte im DQS Audit-Manager nachziehen">seit Übertragung geändert</span>` : ""}
      <span class="spacer"></span><button type="button" class="mini sekundaer" id="dqs-anm-kopie" ${A.text ? "" : "disabled"} title="In die Zwischenablage kopieren">📋 Kopieren</button></div>
    <p class="muted klein">Anmerkungen stehen bei der DQS nicht als eigener Eintrag, sondern im Textfeld. „✓ Validieren“ oben schreibt alle Anmerkungen als Freitext hierher, eine je Absatz${A.erzeugt_am ? ` (zuletzt ${esc(deDatum(A.erzeugt_am.slice(0, 10)))} ${esc(A.erzeugt_am.slice(11, 16))})` : ""}. Du kannst den Text ändern; er wird beim Verlassen gespeichert.</p>
    ${A.vorschlag ? `<div class="hinweis" style="margin-bottom:6px"><b>Neu erzeugt beim Validieren</b> – dein geänderter Text bleibt, bis du übernimmst:
      <div class="dqs-wert" style="white-space:pre-wrap;margin:6px 0">${esc(A.vorschlag)}</div>
      <button type="button" class="mini" id="dqs-anm-ja">Übernehmen</button> <button type="button" class="mini ghost" id="dqs-anm-nein">Verwerfen</button></div>` : ""}
    <textarea id="dqs-anm-text" rows="${Math.min(18, Math.max(5, (A.text.match(/\n/g) || []).length + 3))}" placeholder="Noch kein Text – „✓ Validieren“ erzeugt ihn aus den Anmerkungen.">${esc(A.text)}</textarea>
    ${A.vorher && !A.vorschlag ? `<div class="klein"><a href="#" id="dqs-anm-zurueck">Vorigen Text wiederherstellen</a></div>` : ""}
    <label class="row dqs-ue" style="gap:6px;margin:8px 0 0"><input type="checkbox" id="dqs-anm-ue" ${A.uebertragen && !A.geaendert_seit ? "checked" : ""} ${A.text ? "" : "disabled"}>
      ${A.geaendert_seit ? "Änderung in den DQS Audit-Manager übernommen" : "In den DQS Audit-Manager übernommen"}</label></div>`;
}
function dqsAnmerkungenBinden(box, A) {
  const aid = S.audit.id, neu = () => dqsFeststellungen(box);
  const ta = $("#dqs-anm-text", box);
  if (!ta) return;
  ta.onchange = async () => { try { await api("PUT", `/api/audits/${aid}/dqs/anmerkungen`, { text: ta.value }); neu(); } catch (e) { toast(e.message, true); } };
  $("#dqs-anm-ue", box).onchange = async e => {
    try { if (ta.value !== A.text) await api("PUT", `/api/audits/${aid}/dqs/anmerkungen`, { text: ta.value });
      await api("POST", `/api/audits/${aid}/dqs/anmerkungen/uebertragen`, { ja: e.target.checked }); neu(); }
    catch (err) { toast(err.message, true); e.target.checked = !e.target.checked; }
  };
  const vs = annehmen => async ev => { ev.preventDefault(); try { await api("POST", `/api/audits/${aid}/dqs/anmerkungen/vorschlag`, { annehmen }); neu(); } catch (e) { toast(e.message, true); } };
  if ($("#dqs-anm-ja", box)) $("#dqs-anm-ja", box).onclick = vs(true);
  if ($("#dqs-anm-nein", box)) $("#dqs-anm-nein", box).onclick = vs(false);
  if ($("#dqs-anm-zurueck", box)) $("#dqs-anm-zurueck", box).onclick = vs(false);
  $("#dqs-anm-kopie", box).onclick = async ev => {
    const b = ev.currentTarget;
    try { await navigator.clipboard.writeText(ta.value); b.textContent = "✓ Kopiert"; setTimeout(() => b.textContent = "📋 Kopieren", 1200); }
    catch (e) { toast("Kopieren nicht möglich: " + e.message, true); }
  };
}

/* DQS (Ben, 16.12.2026): je Feststellung die blauen Felder („Vom Auditor einzugeben“) des Formulars „Neuen Eintrag
   erstellen“ im DQS Audit-Manager – zunächst Abschnitt 1 „Finding“ –, jedes Feld mit Knopf zum Kopieren. */
async function dqsFeststellungen(box) {
  const a = S.audit;
  let D;
  try { D = await api("GET", `/api/audits/${a.id}/dqs/feststellungen`); } catch (e) { box.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  // Ben (18.12.2026): auch hier von schwer nach leicht, innerhalb der Gruppe nach Nr.
  const fsNr = f => parseInt(String(f.nr || "").replace(/\D/g, ""), 10) || 9999;
  const fs = (D.feststellungen || []).slice().sort((x, y) => fsRang(x.einstufung) - fsRang(y.einstufung) || fsNr(x) - fsNr(y));
  // Ben (17.12.2026): Haken „in den DQS Audit-Manager übernommen“ je Feststellung + Auswahl, Übertragene auszublenden
  const ohneUe = localStorage.getItem("dqsOhneUebertragene") !== "0";   // Ben (17.12.): standardmäßig an
  const nUe = fs.filter(f => f.uebertragen).length;
  box.innerHTML = `<div class="card dqs-fs" style="margin-top:12px"><div class="row" style="gap:8px;flex-wrap:wrap"><h3 style="margin:0">Für den DQS Audit-Manager – 1. Finding</h3>
      <span class="badge ${nUe === fs.length && fs.length ? "ok" : ""}">${nUe} von ${fs.length} übertragen</span><span class="spacer"></span>
      <label class="klein row" style="gap:4px;margin:0"><input type="checkbox" id="dqs-ohne-ue" ${ohneUe ? "checked" : ""}> Übertragene ausblenden</label></div>
    <p class="muted klein">Die blauen Felder aus „Neuen Eintrag erstellen“ je Feststellung. 📋 kopiert ein Feld, danach im DQS-Formular einfügen. Ist die Feststellung im DQS Audit-Manager angelegt, unten abhaken. Ändern geht über die Feststellung oben (Zeile anklicken).</p>
    ${fs.length ? fs.map((f, i) => ohneUe && f.uebertragen && !f.geaendert_seit ? "" : `${fsGruppenKopf(fs, i, g => !(ohneUe && g.uebertragen && !g.geaendert_seit))}<div class="dqs-eintrag ${f.uebertragen ? "dqs-erledigt" : ""}">
      <div class="row" style="gap:6px"><b>Feststellung ${esc(f.nr || i + 1)}</b>${f.einstufung ? `<span class="badge">${esc(f.einstufung)}</span>` : ""}
        ${f.uebertragen ? `<span class="badge ok">✓ übertragen ${esc(deDatum(f.uebertragen.slice(0, 10)))}</span>` : ""}
        ${f.geaendert_seit ? `<span class="badge warn" title="Die Felder haben sich seit der Übertragung geändert – bitte im DQS Audit-Manager nachziehen">seit Übertragung geändert</span>` : ""}
        ${f.fehlt.length ? `<span class="badge warn" title="Pflichtfeld im DQS-Formular">fehlt: ${f.fehlt.map(esc).join(", ")}</span>` : ""}</div>
      ${f.felder.map(x => `<div class="dqs-feld"><div class="dqs-label">${x.pflicht ? `<span class="pflicht">*</span> ` : ""}${esc(x.label)}:</div>
        <div class="dqs-wert ${x.wert ? "" : "muted"}">${x.wert ? esc(x.wert) : "–"}${x.key === "thema" && f.thema_bisher ? `<div class="klein muted" title="Bisherige Bezeichnung – im DQS Audit-Manager gilt nur der Prozessname aus der Auswahlliste">${esc(f.thema_bisher)}</div>` : ""}</div>
        <button type="button" class="mini sekundaer" data-dqskopie="${i},${x.key}" ${x.wert ? "" : "disabled"} title="In die Zwischenablage kopieren">📋</button></div>`).join("")}
      <label class="row dqs-ue" style="gap:6px;margin:8px 0 0"><input type="checkbox" data-dqsue="${f.id}" ${f.uebertragen && !f.geaendert_seit ? "checked" : ""}>
        ${f.geaendert_seit ? "Änderung in den DQS Audit-Manager übernommen" : "In den DQS Audit-Manager übernommen"}</label>
    </div>`).join("") : `<div class="leer">Noch keine Feststellungen${D.anmerkungen.anzahl ? " außer Anmerkungen" : ""}.</div>`}</div>
    ${dqsAnmerkungenHtml(D.anmerkungen)}`;
  dqsAnmerkungenBinden(box, D.anmerkungen);
  $("#dqs-ohne-ue", box).onchange = e => { localStorage.setItem("dqsOhneUebertragene", e.target.checked ? "1" : "0"); dqsFeststellungen(box); };
  $$("[data-dqsue]", box).forEach(c => c.onchange = async () => {
    try { await api("POST", `/api/audits/${a.id}/dqs/feststellungen/${c.dataset.dqsue}/uebertragen`, { ja: c.checked }); dqsFeststellungen(box); }
    catch (e) { toast(e.message, true); c.checked = !c.checked; }
  });
  $$("[data-dqskopie]", box).forEach(b => b.onclick = async () => {
    const [i, k] = b.dataset.dqskopie.split(",");
    const w = fs[+i].felder.find(x => x.key === k).wert;
    try { await navigator.clipboard.writeText(w); b.textContent = "✓"; setTimeout(() => b.textContent = "📋", 1200); }
    catch (e) { toast("Kopieren nicht möglich: " + e.message, true); }
  });
}

/* Feststellung: je auditiertem Standard ein Feld „betroffen“ + Normbezug (Ben, 14.12.2026).
   Gespeichert wird wie bisher in „kriterium“ („ISO 27001 A.5.15; ITSiKat 1b ENR 5.15“) und „standard“ (erster betroffener). */
function normFelder(form) {
  const sd = S.audit.stammdaten;
  const stds = [1, 2, 3, 4].map(i => { const v = sd["Standard" + i]; return v && v !== "---" ? (/^sonstiges$/i.test(v) && sd["Stand" + i] ? sd["Stand" + i] : v) : null; }).filter(Boolean);
  const hk = form.querySelector('[name="kriterium"]'), hs = form.querySelector('[name="standard"]');
  if (!hk || !stds.length) return;
  const box = document.createElement("div");
  box.className = "feld breit nb-felder";
  box.innerHTML = `<label>Hauptbezug: Standard und Normbezug <span class="muted klein">(je auditiertem Standard prüfen, ob die Feststellung ihn betrifft; weitere Kapitel/Controls im Feld darunter)</span></label>
    ${stds.map((st, i) => `<div class="nb-feld"><label class="nb-std-wahl"><input type="checkbox" data-nbstd="${i}"> ${esc(st)}</label>
      <input data-nbwert="${i}" placeholder="Kapitel / Control, z. B. A.5.15 – leer lassen, wenn nicht betroffen"></div>`).join("")}`;
  const nach = form.querySelector('[name="einstufung"]').closest(".feld");
  nach.after(box);
  const norm = x => String(x || "").toLowerCase().replace(/[\s\-_:]/g, "");
  const setzen = text => {
    $$("[data-nbstd]", box).forEach(c => c.checked = false); $$("[data-nbwert]", box).forEach(w => w.value = "");
    String(text || "").split(";").map(t => t.trim()).filter(Boolean).forEach(teil => {
      let i = stds.findIndex(st => norm(teil).startsWith(norm(st)));
      let rest = teil;
      if (i >= 0) rest = teil.slice(teil.toLowerCase().indexOf(st0(stds[i])) + stds[i].length).trim();
      else i = Math.max(0, stds.indexOf(hs.value));
      $(`[data-nbstd="${i}"]`, box).checked = true;
      const w = $(`[data-nbwert="${i}"]`, box); w.value = [w.value, rest].filter(Boolean).join(", ");
    });
  };
  const st0 = st => st.toLowerCase();
  const zusammen = () => {
    const teile = stds.map((st, i) => $(`[data-nbstd="${i}"]`, box).checked ? `${st} ${$(`[data-nbwert="${i}"]`, box).value.trim()}`.trim() : null).filter(Boolean);
    hk.value = teile.join("; ");
    hs.value = stds.find((st, i) => $(`[data-nbstd="${i}"]`, box).checked) || "";
  };
  setzen(hk.value);
  if (!hk.value && hs.value) { const i = stds.indexOf(hs.value); if (i >= 0) $(`[data-nbstd="${i}"]`, box).checked = true; }
  zusammen();
  $$("[data-nbwert]", box).forEach(w => w.addEventListener("input", () => {
    $(`[data-nbstd="${w.dataset.nbwert}"]`, box).checked = !!w.value.trim() || $(`[data-nbstd="${w.dataset.nbwert}"]`, box).checked;
    zusammen(); hk.dispatchEvent(new Event("input"));
  }));
  $$("[data-nbstd]", box).forEach(c => c.addEventListener("change", () => { zusammen(); hk.dispatchEvent(new Event("input")); }));
  form._nbSetzen = text => { setzen(text); zusammen(); box.classList.add("vorgeschlagen"); setTimeout(() => box.classList.remove("vorgeschlagen"), 1200); };
}

/* Ben (16.12.2026): Normbezug fachlich bestimmen (Abgleich mit ISO 27002): Hauptbezug + weitere Controls/Kapitel,
   je mit Begründung. Läuft für neue/geänderte Feststellungen auch automatisch im Hintergrund. */
function normBestimmenKnopf(form, auditId, daten) {
  const box = form.querySelector(".nb-felder"), hw = form.querySelector('[name="kriterium_weitere"]');
  if (!box) return;
  const leiste = document.createElement("div");
  leiste.className = "row klein"; leiste.style.cssText = "gap:8px;margin-top:4px;flex-wrap:wrap";
  leiste.innerHTML = `<button type="button" class="klein sekundaer" id="nb-bestimmen" title="Hauptbezug und weitere betroffene Controls/Kapitel anhand des Sachverhalts bestimmen (Abgleich mit ISO 27002)">⚖ Normbezug bestimmen</button><span class="muted" id="nb-info"></span>`;
  box.appendChild(leiste);
  const gruendeBox = document.createElement("div");
  gruendeBox.className = "klein muted nb-gruende";
  box.appendChild(gruendeBox);
  const zeigen = (g, verworfen) => {
    const e = Object.entries(g || {}).filter(([, t]) => t);
    const v = (verworfen || []).filter(Boolean);
    gruendeBox.innerHTML = e.length || v.length ? `<details><summary>Begründung der Normbezüge (${e.length})</summary><ul>${e.map(([k, t]) => `<li><b>${esc(k)}</b>: ${esc(t)}</li>`).join("")}</ul>
      ${v.length ? `<div>Verworfen (kein Bezug zum Sachverhalt): ${v.map(esc).join(", ")}</div>` : ""}</details>` : "";
  };
  form._nbGruende = zeigen;
  zeigen(daten && daten.norm_gruende, daten && daten.norm_verworfen);
  if (daten && daten._id && !daten.kriterium_manuell && (!daten.normbezug_v || daten.normbezug_v.v !== 3))
    $("#nb-info", leiste).textContent = "⏳ wird gerade im Hintergrund neu bestimmt – oder jetzt mit ⚖ bestimmen";
  $("#nb-bestimmen", leiste).onclick = async () => {
    const wert = n => (form.querySelector(`[name="${n}"]`) || {}).value || "";
    const b = $("#nb-bestimmen", leiste), info = $("#nb-info", leiste);
    b.disabled = true; info.textContent = "bestimme Normbezug … (lokal kann das etwas dauern)";
    try {
      const r = await api("POST", `/api/audits/${auditId}/feststellungen/normbezug`, { rohtext: wert("rohtext"), sachverhalt: wert("sachverhalt"),
        einstufung: wert("einstufung"), kriterium: wert("kriterium"), weitere: wert("kriterium_weitere") });
      if (form._nbSetzen) form._nbSetzen(r.kriterium); else form.querySelector('[name="kriterium"]').value = r.kriterium;
      if (hw) { hw.value = r.weitere; hw.classList.add("vorgeschlagen"); setTimeout(() => hw.classList.remove("vorgeschlagen"), 1200); }
      zeigen(r.gruende, r.verworfen);
      info.textContent = (r.modus === "ki" ? "bestimmt (KI) – bitte prüfen" : "bestimmt (lokal, Stichworte) – bitte prüfen") + (r.hinweis ? ` · ${r.hinweis}` : "");
    } catch (e) { toast(e.message, true, 7000); info.textContent = ""; }
    finally { b.disabled = false; }
  };
}

/* Feststellung: Bereich und Normbezug aus dem Text vorschlagen (lokal, Stichwortkatalog) */
function normVorschlag(form, auditId) {
  const grid = $(".grid", form);
  const box = document.createElement("div");
  box.className = "vorschlag"; box.id = "nb-vorschlag";
  grid.after(box);
  const fKrit = form.querySelector('[name="kriterium"]'), fBer = form.querySelector('[name="bereich"]');
  const auto = { kriterium: fKrit.value ? null : "", bereich: fBer.value ? null : "" };  // null = von Hand ausgefüllt
  fKrit.addEventListener("input", () => auto.kriterium = fKrit.value ? null : "");
  fBer.addEventListener("input", () => auto.bereich = fBer.value ? null : "");
  let timer;
  const setze = (feld, el, wert) => {
    el.value = wert; auto[feld] = wert;
    if (feld === "kriterium" && form._nbSetzen) form._nbSetzen(wert);
    el.classList.add("vorgeschlagen"); setTimeout(() => el.classList.toggle("vorgeschlagen", false), 1200);
  };
  // Ben (17.12.2026): Der Stichwort-Vorschlag (z. B. „7.1 Ressourcen“ wegen „Infrastruktur“) widersprach dem fachlich
  // bestimmten Normbezug. Für ISO 27001/27019/IT-SiKat kommt der Normbezug nur noch aus „⚖ Normbezug bestimmen“.
  const isms = st => /27001|27019|sikat|sicherheitskatalog/i.test(st || "");
  const zeige = v0 => {
    const v = { ...v0, je_standard: (v0.je_standard || []).filter(x => !isms(x.standard)) };
    v.normbezug = v.je_standard.map(x => `${x.standard} ${x.kapitel}`).join("; ");
    if (!v.je_standard.length && !v.bereich.length) {
      box.innerHTML = ""; box.hidden = true; return;
    }
    box.hidden = false;
    box.innerHTML = `<div class="row" style="gap:6px"><b>Vorschlag${v.je_standard.length ? "" : " Bereich"}</b><span class="muted klein">aus den Stichworten der Feststellung – bitte prüfen${v0.je_standard.some(x => isms(x.standard)) ? "; den ISO-27001-Normbezug bestimmt „⚖ Normbezug bestimmen“" : ""}</span></div>
      ${v.je_standard.map((x, i) => `<div class="nb-zeile"><span class="nb-std">${esc(x.standard)}</span>
        <select data-nb="${i}">${[{ kapitel: x.kapitel, titel: x.titel }, ...x.alternativen].map(k => `<option value="${esc(k.kapitel)}">${esc(k.kapitel)} – ${esc(k.titel)}</option>`).join("")}
          <option value="">nicht betroffen</option></select>
        <span class="muted klein" title="Gefundene Stichworte">${esc((x.stichworte || []).slice(0, 4).join(", "))}</span></div>`).join("")}
      ${v.bereich.length ? `<div class="nb-zeile"><span class="nb-std">Bereich</span>${v.bereich.map(b => `<button type="button" class="klein sekundaer" data-ber="${esc(b)}">${esc(b)}</button>`).join(" ")}</div>` : ""}
      ${v.je_standard.length ? `<div class="row" style="margin-top:6px"><span class="spacer"></span><button type="button" class="klein" id="nb-ueb">Normbezug übernehmen</button></div>` : ""}`;
    const text = () => v.je_standard.map((x, i) => [x.standard, $(`[data-nb="${i}"]`, box).value]).filter(p => p[1]).map(p => p.join(" ")).join("; ");
    if ($("#nb-ueb", box)) $("#nb-ueb", box).onclick = () => setze("kriterium", fKrit, text());
    $$("[data-nb]", box).forEach(sel => sel.onchange = () => { if (auto.kriterium !== null) setze("kriterium", fKrit, text()); });
    $$("[data-ber]", box).forEach(b => b.onclick = () => setze("bereich", fBer, b.dataset.ber));
    // Leere oder bisher automatisch gefüllte Felder gleich vorbelegen
    if (auto.kriterium !== null && v.normbezug && fKrit.value !== v.normbezug) setze("kriterium", fKrit, v.normbezug);
    if (auto.bereich !== null && v.bereich[0] && fBer.value !== v.bereich[0]) setze("bereich", fBer, v.bereich[0]);
  };
  const frage = () => {
    const t = ["sachverhalt", "nachweis"].map(n => (form.querySelector(`[name="${n}"]`) || {}).value || "").join("\n");
    api("POST", `/api/audits/${auditId}/normbezug`, { text: t }).then(zeige).catch(() => {});
  };
  ["sachverhalt", "nachweis"].forEach(n => {
    const el = form.querySelector(`[name="${n}"]`);
    if (el) el.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(frage, 450); });
  });
  frage();
}

/* Feststellung: eigenen Text mit dem Prompt der Einstufung umformulieren (Reiter „Prompts“ auf der Startseite) */
function kiFormulierenKnopf(form, auditId, daten = {}) {
  const roh = form.querySelector('[name="rohtext"]'), ziel = form.querySelector('[name="sachverhalt"]');
  if (!roh || !ziel) return;
  const hk0 = (form.querySelector('[name="kriterium"]') || {}).value || "";
  const leiste = document.createElement("div");
  leiste.className = "row klein"; leiste.style.cssText = "gap:8px;margin:-4px 0 4px";
  leiste.innerHTML = `<button type="button" class="klein sekundaer" id="ki-form">✨ Mit KI formulieren</button>
    <span class="muted" id="ki-form-info">nutzt den Prompt der Einstufung (Startseite → Prompts) und die KI-Einstellung dieses Audits</span>`;
  roh.closest(".feld").appendChild(leiste);
  const formulieren = async (automatisch = false) => {
    const wert = n => (form.querySelector(`[name="${n}"]`) || {}).value || "";
    const quelle = roh.value.trim() || ziel.value.trim();
    if (!quelle) { if (!automatisch) toast("Bitte zuerst „Mein Text“ ausfüllen.", true); return; }
    if (!automatisch && roh.value.trim() && ziel.value.trim() && ziel.value.trim() !== roh.value.trim() && !confirm("Den vorhandenen KI-Text ersetzen?")) return;
    const btn = $("#ki-form", leiste), info = $("#ki-form-info", leiste);
    btn.disabled = true; info.textContent = automatisch ? `Einstufung geändert – KI formuliert für „${wert("einstufung")}“ neu … (Normbezug bleibt)` : "KI formuliert … (lokal kann das etwas dauern)";
    try {
      const r = await api("POST", `/api/audits/${auditId}/ki/formulieren`, { art: "feststellung", text: quelle, weitere: wert("kriterium_weitere"),
        norm_bestimmen: !daten.kriterium_manuell && wert("kriterium") === hk0,
        kontext: { einstufung: wert("einstufung"), normbezug: wert("kriterium"), bereich: wert("bereich"), nachweis: wert("nachweis") } });
      ziel.value = r.text; ziel.dispatchEvent(new Event("input"));
      // Ben (16.12.2026): im KI-Text genannte Kapitel/Controls übernehmen – Hauptbezug (falls leer) + weitere
      if (r.norm) {
        const hk = form.querySelector('[name="kriterium"]'), hw = form.querySelector('[name="kriterium_weitere"]');
        if (hk && r.norm.kriterium && r.norm.kriterium !== hk.value) { if (form._nbSetzen) form._nbSetzen(r.norm.kriterium); else hk.value = r.norm.kriterium; }
        if (hw && r.norm.weitere !== hw.value) { hw.value = r.norm.weitere; hw.classList.add("vorgeschlagen"); setTimeout(() => hw.classList.remove("vorgeschlagen"), 1200); }
        if (r.norm.gruende && form._nbGruende) form._nbGruende(r.norm.gruende, r.norm.verworfen);
      }
      info.textContent = `formuliert (${r.anbieter || "KI"}) – bitte prüfen`;
    } catch (e) { toast(e.message, true, 7000); info.textContent = ""; }
    finally { btn.disabled = false; }
  };
  $("#ki-form", leiste).onclick = () => formulieren(false);
  // Ben, 14.12.2026: Wechsel der Einstufung (z. B. NC → VP) formuliert automatisch neu; Normbezug bleibt (änderbar)
  const einst = form.querySelector('[name="einstufung"]');
  if (einst) { let vorher = einst.value; einst.addEventListener("change", () => { if (einst.value && einst.value !== vorher) { vorher = einst.value; formulieren(true); } }); }
  // Nach „Validieren“ neu formuliert: vorigen Text wiederherstellen
  const alt = form.querySelector('[name="sachverhalt_vorher"]');
  if (alt && alt.value) {
    const b = document.createElement("button"); b.type = "button"; b.className = "klein ghost"; b.textContent = "Vorigen Text wiederherstellen";
    b.title = alt.value; b.onclick = () => { ziel.value = alt.value; ziel.dispatchEvent(new Event("input")); };
    ziel.closest(".feld").appendChild(b);
  }
}

function eintragDialog(kind, daten, fs) {
  const sc = schema(kind), a = S.audit;
  const dlg = $("#modal"), form = $("#modal-form");
  const feld = ([k, label, typ, opts, frei]) => {
    const v = daten[k] ?? "";
    if (typ === "versteckt") return `<input type="hidden" name="${k}" value="${esc(v)}">`;
    let input;
    if (typ === "auswahl") {
      const o = (opts || []).slice(); if (v && !o.includes(v)) o.push(v);
      input = `<select name="${k}"><option value=""></option>${o.map(x => `<option ${x === v ? "selected" : ""}>${esc(x)}</option>`).join("")}</select>`;
      if (frei) input = `<input name="${k}" list="dl_${k}" value="${esc(v)}"><datalist id="dl_${k}">${o.map(x => `<option value="${esc(x)}">`).join("")}</datalist>`;
    } else if (typ === "feststellung") {
      input = `<select name="${k}"><option value=""></option>${fs.map(f => `<option value="${f._id}" ${String(f._id) === String(v) ? "selected" : ""}>${esc((f.nr || "") + " " + (f.einstufung || "") + " – " + (f.sachverhalt || "").slice(0, 50))}</option>`).join("")}</select>`;
    } else if (typ === "datum") input = datumInput(`name="${k}"`, v);
    else if (typ === "textarea") input = `<textarea name="${k}" rows="5">${esc(v)}</textarea>`;
    else input = `<input name="${k}" value="${esc(v)}">`;
    return `<div class="feld ${typ === "textarea" ? "breit" : ""}"><label>${esc(label)}</label>${input}</div>`;
  };
  form.innerHTML = `<h2 style="margin-top:0">${esc(sc.titel)} – ${daten._id ? "bearbeiten" : "neu"}</h2>
    <p class="muted klein">Audit: ${esc(a.stammdaten.Organisation || "")} · ${esc(a.stammdaten.Auditname || "")}</p>
    <div class="grid">${sc.felder.map(feld).join("")}</div>
    <div class="row" style="margin-top:16px"><span class="spacer"></span><button value="abbrechen" class="ghost" formnovalidate>Abbrechen</button><button value="ok" id="dlg-ok">Speichern</button></div>`;
  if (kind === "feststellung") { normFelder(form); normBestimmenKnopf(form, a.id, daten); normVorschlag(form, a.id); kiFormulierenKnopf(form, a.id); }
  if (kind === "feststellung" && !daten._id) {
    const nr = form.querySelector('[name="nr"]'); api("GET", `/api/audits/${a.id}/eintraege?art=feststellung`).then(l => nr.value = String(l.length + 1));
  }
  const auditId = a.id;
  dlg.onclose = async () => {
    if (dlg.returnValue !== "ok") return;
    if (!S.audit || S.audit.id !== auditId) return toast("Audit wurde gewechselt – Eintrag nicht gespeichert.", true);
    const d = Object.fromEntries(new FormData(form).entries());
    if (kind === "feststellung" && !String(d.sachverhalt || "").trim() && String(d.rohtext || "").trim()) d.sachverhalt = d.rohtext; // ohne KI-Text gilt der eigene Text
    for (const el of $$("[data-datum]", form)) {
      const iso = isoAusDe(el.value);
      if (iso === null) { toast(`Ungültiges Datum „${el.value}“ – bitte TT.MM.JJJJ. Eintrag nicht gespeichert.`, true, 6000); return; }
      d[el.name] = iso;
    }
    const res = daten._id ? await tryApi("PUT", `/api/audits/${auditId}/eintraege/${daten._id}`, { daten: d }, "Gespeichert.")
      : await tryApi("POST", `/api/audits/${auditId}/eintraege`, { art: kind, daten: d }, "Eintrag angelegt.");
    tabEintraege(kind);
    if (S.audit && S.audit.phase === "angelegt") ladeDokReiter();
    if (res && res.auswirkung) zeigeEintragAuswirkung(sc.titel, res.auswirkung);
    else infoFenster(`Auswirkung der Änderung: ${esc(sc.titel)}`,
      `<p>Dieser Eintrag wird in der App gespeichert (Kopie in <span class="pfad">.auditmanager/audit.json</span> im Auditordner)
       und fließt in die nächste <b>Auditdokumentation</b> („Ergebnis &amp; Bericht“) ein. Word-Dokumente werden dadurch nicht verändert.</p>`);
  };
  dlg.returnValue = "";
  dlg.showModal();
}

/* ---------------------------------------------------------------- Ergebnis & Bericht */
async function tabErgebnis(t) {
  const a = S.audit;
  const [fs, ms, pb] = await Promise.all(["feststellung", "massnahme", "pruefbereich"].map(k => api("GET", `/api/audits/${a.id}/eintraege?art=${k}`)));
  const zaehle = (arr, k) => arr.reduce((m, x) => (m[x[k] || "ohne Angabe"] = (m[x[k] || "ohne Angabe"] || 0) + 1, m), {});
  const tab = o => Object.keys(o).length ? `<table>${Object.entries(o).map(([k, v]) => `<tr><td>${esc(k)}</td><td style="width:60px"><b>${v}</b></td></tr>`).join("")}</table>` : `<div class="muted">–</div>`;
  const angelegt = a.phase === "angelegt";
  t.innerHTML = `<div class="grid">
      <div class="card"><h3 style="margin-top:0">Feststellungen</h3>${tab(zaehle(fs, "einstufung"))}</div>
      <div class="card"><h3 style="margin-top:0">Checkliste</h3>${tab(zaehle(pb, "status"))}</div>
      <div class="card"><h3 style="margin-top:0">Maßnahmen</h3>${tab(zaehle(ms, "status"))}</div></div>
    <div class="card"><h3 style="margin-top:0">Bearbeitungsstatus</h3><div class="row">
      <select id="status" style="max-width:280px">${S.cfg.listen.auditstatus.map(s => `<option ${s === a.status ? "selected" : ""}>${esc(s)}</option>`).join("")}</select>
      <button class="sekundaer" id="status-ok" ${angelegt ? "" : "disabled"}>Status setzen</button>
      <span class="spacer"></span><button class="ghost" id="archiv">${a.archived ? "Aus dem Archiv holen" : "Audit archivieren"}</button></div>
      ${angelegt ? "" : `<p class="muted klein">Der Status kann nach dem Anlegen des Audits gesetzt werden.</p>`}</div>
    <div class="card"><h3 style="margin-top:0">Auditdokumentation erstellen</h3>
      <p class="muted">Führt Stammdaten, Ansprechpartner, Checkliste, Nachweise, Feststellungen, Maßnahmen und Notizen in einem neuen Word-Dokument im Auditordner zusammen.
      Vorhandene Fassungen werden nicht überschrieben – jede Erstellung erzeugt eine neue Datei.</p>
      <button id="bericht" ${angelegt ? "" : "disabled"}>Auditdokumentation erstellen</button>
      <h3>NK-Formulare</h3><p class="muted">Erstellt je Feststellung mit Einstufung NC A oder NC B eine befüllte Kopie des NK-Formulars (Vorlage A00F241) im Auditordner. Bereits vorhandene Formulare werden nicht überschrieben.</p>
      <button class="sekundaer" id="nk" ${angelegt ? "" : "disabled"}>NK-Formulare erstellen</button>
      <div id="erg"></div></div>`;
  $("#status-ok").onclick = async () => { S.audit = await tryApi("POST", `/api/audits/${a.id}/status`, { status: $("#status").value }, "Status gesetzt."); zeigeAktiv(); };
  $("#archiv").onclick = async () => { S.audit = await tryApi("POST", `/api/audits/${a.id}/archiv`, { archiviert: !a.archived }, a.archived ? "Aus dem Archiv geholt." : "Archiviert. Der Auditordner bleibt unverändert."); renderAudit(); };
  $("#bericht").onclick = async () => {
    const r = await tryApi("POST", `/api/audits/${a.id}/bericht`, {});
    $("#erg").innerHTML = `<div class="hinweis ok">Erstellt: <span class="pfad">${esc(r.datei)}</span> (unter „Dokumente“ zu öffnen)</div>`;
  };
  $("#nk").onclick = async () => {
    const r = await tryApi("POST", `/api/audits/${a.id}/nk-formulare`, {});
    $("#erg").innerHTML = `<div class="hinweis ok">Vorlage ${esc(r.vorlage)}:<ul>${r.formulare.map(f => `<li>${esc(f.datei)} – ${esc(f.status)}</li>`).join("")}</ul></div>`;
  };
}

async function tabProtokoll(t) {
  const l = await api("GET", `/api/audits/${S.audit.id}/protokoll`);
  t.innerHTML = `<div class="card"><table><thead><tr><th style="width:170px">Zeitpunkt</th><th>Aktion</th><th>Details</th></tr></thead><tbody>
    ${l.map(x => `<tr><td class="klein">${deZeit(x.ts)}</td><td>${esc(x.action)}</td><td class="klein muted">${esc(x.detail || "")}</td></tr>`).join("")}</tbody></table></div>`;
}

/* ================================================================ Auswirkungsfenster */
const auswirkungAn = () => localStorage.getItem("auswirkungAus") !== "1";

function infoFenster(titel, html) {
  if (!auswirkungAn()) return;
  const dlg = $("#info"), form = $("#info-form");
  form.innerHTML = `<h2 style="margin-top:0">${titel}</h2>${html}
    <div class="row" style="margin-top:16px"><label class="row klein muted" style="gap:6px"><input type="checkbox" id="info-aus"> Dieses Fenster nicht mehr anzeigen (in den Einstellungen wieder einschaltbar)</label>
    <span class="spacer"></span><button value="ok">OK</button></div>`;
  dlg.onclose = () => { if ($("#info-aus").checked) localStorage.setItem("auswirkungAus", "1"); };
  if (dlg.open) dlg.close();
  dlg.showModal();
}

function zeigeAuswirkung(w) {
  const docs = w.dokumente;
  const statusBadge = d => {
    if (w.modus !== "angelegt") return `<span class="badge info">wird beim Anlegen befüllt</span>`;
    if (d.status && d.status.startsWith("wartet")) return `<span class="badge warn">in Word geöffnet – wird nach dem Schließen aktualisiert</span>`;
    if (d.status === "Prüfung erforderlich") return `<span class="badge err">Abweichung prüfen</span>`;
    if (d.aktualisiert) return `<span class="badge ok">aktualisiert (Sicherung angelegt)</span>`;
    if (d.status === "aktuell") return `<span class="badge ok">aktuell</span>`;
    return `<span class="badge">${esc(d.status || "")}</span>`;
  };
  const html = docs.length ? `
    <p>${w.modus === "angelegt" ? "Diese Eingabe wirkt sich auf folgende Dokumente im Auditordner aus:" : "Diese Eingabe wird beim Anlegen des Audits in folgende ausgewählte Dokumente übernommen:"}</p>
    <table><thead><tr><th>Dokument</th><th>Betroffene Angaben</th><th>Stand</th></tr></thead><tbody>
    ${docs.map(d => `<tr><td>${esc(d.datei)}</td><td class="klein">${esc(d.felder.join(", "))}${d.kopfzeile ? ' <span class="muted">(auch Kopfzeile)</span>' : ""}</td><td>${statusBadge(d)}</td></tr>`).join("")}
    </tbody></table>
    ${w.nicht_betroffen ? `<p class="muted klein">${w.nicht_betroffen} weitere Dokument(e) enthalten diese Angabe nicht und bleiben unverändert.</p>` : ""}`
    : `<p>Diese Angabe kommt in ${w.modus === "angelegt" ? "keinem Dokument des Auditordners" : "keinem der ausgewählten Dokumente"} vor. Es wird nur der Wert in der App gespeichert.</p>`;
  infoFenster(`Auswirkung der Änderung: ${esc(w.felder.join(", "))}`, html);
}

function zeigeEintragAuswirkung(titel, w) {
  const neu = new Set(w.neu || []);
  const badge = d => {
    if (neu.has(d.datei)) return `<span class="badge ok">neu erstellt</span>`;
    if (d.status && d.status.startsWith("wartet")) return `<span class="badge warn">in Word geöffnet – wird nach dem Schließen aktualisiert</span>`;
    if (d.status === "Prüfung erforderlich") return `<span class="badge err">Abweichung prüfen (Reiter Dokumente)</span>`;
    if ((d.aenderungen || []).length) return `<span class="badge ok">aktualisiert (Sicherung angelegt)</span>`;
    return `<span class="badge">${esc(d.status || "")}</span>`;
  };
  let html = "";
  if (w.modus !== "angelegt") html = `<p>${esc(w.hinweise.join(" "))}</p>`;
  else if (!w.dokumente.length) html = `<p>Kein Dokument im Auditordner musste geändert werden.</p>`;
  else html = `<p>Die Änderung wurde direkt in diese Dokumente übertragen:</p>
    <table><thead><tr><th>Dokument</th><th>Was</th><th>Stand</th></tr></thead><tbody>
    ${w.dokumente.map(d => `<tr><td>${esc(d.datei)}</td><td class="klein">${esc([...(d.aenderungen || []), ...(d.hinweise || []).slice(0, 3)].join("; ") || d.meldung || "")}</td><td>${badge(d)}</td></tr>`).join("")}
    </tbody></table>`;
  if (w.modus === "angelegt" && w.hinweise.length) html += `<p class="klein">${w.hinweise.map(esc).join("<br>")}</p>`;
  infoFenster(`Auswirkung: ${esc(titel)}`, html);
}

/* ================================================================ Einstellungen */
function einstellungen() {
  const c = S.cfg, dlg = $("#modal"), form = $("#modal-form");
  const fm = feldMap();
  form.innerHTML = `<h2 style="margin-top:0">Einstellungen</h2>
    <div class="grid">
      <div class="feld breit"><label>Ordner (Vorlagen, Audit-Ablage, Belege, Screenshots)</label>
        <div class="muted klein">Stehen jetzt unter Einstellungen → <a href="#/einstellungen" id="set-ablageorte">Ablageorte</a> (mit Finder-Dialog).</div></div>
      <div class="feld"><label>Unterordner durchsuchen</label><select name="vorlagen_unterordner_durchsuchen"><option value="1" ${c.vorlagen_unterordner_durchsuchen ? "selected" : ""}>ja</option><option value="0" ${c.vorlagen_unterordner_durchsuchen ? "" : "selected"}>nein</option></select></div>
      <div class="feld"><label>Unterordner für Nachweise (werden nie verändert)</label><input name="nachweis_unterordner" value="${esc(c.nachweis_unterordner)}"></div>
      <div class="feld"><label>Programm für Word-Dokumente</label><input name="word_app" value="${esc(c.word_app)}"></div>
      <div class="feld"><label>Synchronisierung alle … Sekunden</label><input name="sync_intervall_sekunden" type="number" min="10" value="${esc(c.sync_intervall_sekunden)}"></div>
    </div>
    <h3>Pflichtfelder</h3><p class="muted klein">${esc(c._pflichtfelder_begruendung)}</p>
    <div class="grid" style="max-height:220px;overflow:auto;border:1px solid var(--rand);padding:8px;border-radius:6px">
      ${c.felder.filter(f => f.typ !== "checkbox").map(f => `<label class="row klein" style="gap:6px"><input type="checkbox" name="pf" value="${f.key}" ${c.pflichtfelder.includes(f.key) ? "checked" : ""}> ${esc(f.label)} <span class="muted">(${esc(f.gruppe)})</span></label>`).join("")}</div>
    <h3>Auswahllisten</h3><div class="grid">
      ${Object.entries(c.listen).map(([k, v]) => `<div class="feld"><label>${esc(k)} (eine Zeile je Eintrag)</label><textarea name="liste_${k}" rows="5">${esc(v.join("\n"))}</textarea></div>`).join("")}</div>
    <label class="row" style="gap:6px;margin-top:12px"><input type="checkbox" id="set-auswirkung" ${auswirkungAn() ? "checked" : ""}> Nach jeder Änderung anzeigen, welche Dokumente betroffen sind</label>
    <p class="muted klein">Datenordner (Datenbank, Sicherungen): <span class="pfad">${esc(c.datenordner)}</span></p>
    <div class="row" style="margin-top:16px"><span class="spacer"></span><button value="abbrechen" class="ghost" formnovalidate>Abbrechen</button><button value="ok">Speichern</button></div>`;
  dlg.onclose = async () => {
    if (dlg.returnValue !== "ok") return;
    const fd = new FormData(form);
    localStorage.setItem("auswirkungAus", $("#set-auswirkung").checked ? "0" : "1");
    const listen = {};
    Object.keys(c.listen).forEach(k => listen[k] = fd.get("liste_" + k).split("\n").map(s => s.trim()).filter(Boolean));
    await tryApi("PUT", "/api/config", {
      vorlagen_unterordner_durchsuchen: fd.get("vorlagen_unterordner_durchsuchen") === "1",
      nachweis_unterordner: fd.get("nachweis_unterordner"), word_app: fd.get("word_app"),
      sync_intervall_sekunden: +fd.get("sync_intervall_sekunden") || 30, pflichtfelder: fd.getAll("pf"), listen,
    }, "Einstellungen gespeichert.");
    S.cfg = await api("GET", "/api/config");
    route();
  };
  const al = $("#set-ablageorte", form);
  if (al) al.onclick = () => { S.einstTab = "ablageorte"; dlg.close(); if (location.hash === "#/einstellungen") renderEinstellungen(); };
  dlg.returnValue = "";
  dlg.showModal();
}

start();

/* ================================================================ Auditabrechnung (Ben, 14.12.2026) */
// Ben (14.12.2026): km auf volle Kilometer, Reisezeit auf volle halbe Stunden aufrunden
const kmAuf = x => Math.ceil(Number(x || 0) - 1e-6);
const hAuf = x => Math.ceil(Number(x || 0) * 2 - 1e-6) / 2;
const euro = v => (typeof v === "number" ? v.toLocaleString("de-DE", { style: "currency", currency: "EUR" }) : "–");
const betragEin = v => (typeof v === "number" ? v.toFixed(2).replace(".", ",") : "");

async function tabAbrechnung(t) { await abrechnungBereich(t, S.audit.id, { dokReiter: true }); }

function abBlattZeichnen(box, B, aid, hatAusgabe) {
  const spalten = B.breiten.map(w => `<col style="width:${Math.max(30, w)}px">`).join("");
  box.innerHTML = `<table class="xl"><colgroup>${spalten}</colgroup><tbody>${B.zeilen.map(z => `<tr>${z.zellen.map(c => {
    const at = (c.rows > 1 ? ` rowspan="${c.rows}"` : "") + (c.cols > 1 ? ` colspan="${c.cols}"` : "");
    const dunkel = c.fill && (() => { const n = parseInt(c.fill, 16); return (0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) < 110; })();
    const st = c.fill ? ` style="background:#${esc(c.fill)}${dunkel ? ";color:#fff" : ""}"` : "";
    const kl = [c.fett ? "fett" : "", c.formel ? "formel" : "", c.quelle ? "q-" + c.quelle : ""].join(" ");
    if (c.formel) return `<td${at}${st} class="${kl}" title="${esc(c.ref)}: Formel – Excel rechnet beim Öffnen">ƒx</td>`;
    if (!c.edit) return `<td${at}${st} class="${kl}">${esc(c.text).replace(/\n/g, "<br>")}</td>`;
    const lang = c.text.length > 40 || c.text.includes("\n") || c.cols > 3;
    return `<td${at} class="${kl} ein" title="${esc(c.ref)}">${lang ? `<textarea data-xl="${c.ref}" rows="${Math.min(6, Math.max(2, c.rows || 1))}">${esc(c.text)}</textarea>`
      : `<input data-xl="${c.ref}" value="${esc(c.text)}">`}${c.quelle === "eigen" ? `<button type="button" class="xl-zurueck" data-xlzurueck="${c.ref}" title="Eigenen Wert verwerfen">↺</button>` : ""}</td>`;
  }).join("")}</tr>`).join("")}</tbody></table>`;
  const senden = async (ref, body) => {
    const r = await tryApi("PUT", `/api/audits/${aid}/abrechnung/zelle`, { ref, ...body });
    if (!r) return;
    if (r.hinweis) toast(r.hinweis, true, 7000); else toast(hatAusgabe() ? "In die Auditabrechnung geschrieben." : "Gespeichert.");
    abBlattZeichnen(box, r.ansicht, aid, hatAusgabe);
  };
  $$("[data-xl]", box).forEach(i => i.onchange = () => senden(i.dataset.xl, { wert: i.value }));
  $$("[data-xlzurueck]", box).forEach(b => b.onclick = () => senden(b.dataset.xlzurueck, { zuruecksetzen: true }));
}
let _abBlattNr = 0;
async function abBlattLaden(box, aid, hatAusgabe) {
  if (!box) return;
  const nr = ++_abBlattNr;
  try {
    const B = await api("GET", `/api/audits/${aid}/abrechnung/ansicht`);
    if (nr === _abBlattNr && document.body.contains(box)) abBlattZeichnen(box, B, aid, hatAusgabe);
  } catch (e) { box.innerHTML = `<div class="muted">${esc(e.message)}</div>`; }
}

async function abrechnungBereich(el, aid, opts = {}) {
  let D;
  try { D = await api("GET", `/api/audits/${aid}/abrechnung`); } catch (e) { el.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  const sd = (S.audit && S.audit.id === aid) ? S.audit.stammdaten : null;
  const neu = r => { if (r && r.belege) { D = r; zeichnen(); zuordnenFragen(); } };
  // Auditabrechnung direkt im Dokument (Ben, 14.12.2026): Hauptblatt als Raster, Eingabefelder wie in Excel
  const blattLaden = () => abBlattLaden($("#ab-blatt", el), aid, () => !!(D.ausgabe && D.ausgabe.name));
  const h = v => (typeof v === "number" ? v.toLocaleString("de-DE", { maximumFractionDigits: 2 }) : "–");
  const audSel = (attr, wert, leer) => `<select ${attr}>${leer ? `<option value="">– bitte wählen –</option>` : ""}${D.auditoren.map(n => `<option ${n === wert ? "selected" : ""}>${esc(n)}</option>`).join("")}</select>`;
  // Hotelrechnung: Originalbeträge, herausgerechnetes Frühstück, Prüfstatus, Frühstücksanteil von Hand (Ben, 14.12.2026)
  const hotelZeile = b => {
    if (b.kategorie !== "Hotel") return "";
    const fb = b.abzug_brutto != null ? b.abzug_brutto : "";
    const satz = b.fruehstueck_satz || ((b.abzug || [])[0] || {}).satz || 19;
    const felder = `<label class="klein nowrap ab-fr">Frühstück brutto <input data-fr="betrag" inputmode="decimal" value="${betragEin(fb)}" placeholder="0,00"></label>
      <label class="klein nowrap ab-fr">USt <select data-fr="satz">${[7, 19, 0].map(x => `<option value="${x}" ${Number(satz) === x ? "selected" : ""}>${x} %</option>`).join("")}</select></label>`;
    const abziehen = b.fruehstueck_abziehen !== false;
    const offen = abziehen && (b.pruefen || !(b.abzug || []).length || b.status === "Frühstück von Hand geprüft");
    // Schalter Frühstück abziehen Ja/Nein (Ben, 21.12.2026)
    const schalter = `<span class="ab-fr-schalter" role="group" aria-label="Frühstück abziehen"><span class="klein">Frühstück abziehen</span>
      <button type="button" class="klein ${abziehen ? "aktiv" : "ghost"}" data-frab="ja">Ja</button><button type="button" class="klein ${abziehen ? "ghost" : "aktiv"}" data-frab="nein">Nein</button></span>`;
    return `<tr class="ab-hotel${b.pruefen && abziehen ? " ab-pruefen" : ""}" data-beleg="${b.id}"><td colspan="10">
      <div>${schalter} ${b.pruefen && abziehen ? `<span class="badge err">Manuelle Prüfung erforderlich</span>` : b.status ? `<span class="badge ok">${esc(b.status)}</span>` : ""}
      ${b.original_brutto != null ? `<span class="klein">Originalrechnung: ${euro(b.original_netto)} netto · ${euro(b.original_mwst)} USt · ${euro(b.original_brutto)} brutto</span>` : ""}
      ${(b.abzug || []).length ? `<span class="klein${abziehen ? "" : " muted"}"> · ${abziehen ? "nicht abrechenbar" : "Frühstück (wird mit abgerechnet)"}: ${(b.abzug || []).map(x => `${esc(x.bezeichnung)} ${euro(x.brutto)} (${String(x.satz).replace(".", ",")} %, netto ${euro(x.netto)})`).join(", ")}</span>` : ""}</div>
      ${b.hinweis ? `<div class="klein fehlertext">${esc(b.hinweis)}</div>` : ""}
      ${!abziehen ? `<div class="klein muted">abgerechnet wird die Originalrechnung (mit Frühstück)</div>`
        : offen ? `<div class="ab-fr-zeile">${felder}<span class="klein muted">abgerechnet werden Netto/Brutto oben (ohne Frühstück)</span></div>`
        : `<details class="ab-fr-hand"><summary class="klein">Frühstück von Hand ändern</summary><div class="ab-fr-zeile">${felder}</div></details>`}</td></tr>`;
  };
  const zeichnen = () => {
    const je = D.je_auditor, g = D.gesamt;
    el.innerHTML = `<div class="ab-grid">
      <div class="ab-links">
        <div class="card"><h2 style="margin-top:0">Vorlage und Auditorenteam</h2>
          ${D.vorlage ? `<div class="ab-vorlage-info row"><span>📄 Vorlage: <b>${esc(D.vorlage.split("/").pop())}</b>
              ${D.vorlage_dauerhaft ? `<span class="badge ok" title="Auch in der App gespeichert – fehlt sie im Auditordner, wird sie von dort wiederhergestellt">dauerhaft hinterlegt</span>` : ""}
              ${D.vorlage_zeit ? `<span class="klein muted">abgelegt ${deZeit(D.vorlage_zeit)}</span>` : ""}</span><span class="spacer"></span>
              <button type="button" class="klein ghost" data-aboffen="vorlage">Öffnen</button><button type="button" class="klein ghost" data-aboffen="vorlage" data-finder>Im Finder</button></div>` : ""}
          <div class="dropzone" id="ab-vorlage" tabindex="0"><input type="file" accept=".xlsx,.xlsm" hidden><span class="dz-text">${D.vorlage
            ? "Zum Ersetzen eine andere Vorlage hier ablegen oder klicken"
            : "Excel-Vorlage der Auditabrechnung hierher ziehen oder klicken"} – sie wird im Auditordner abgelegt und dauerhaft in der App hinterlegt${D.auditordner ? "" : " (erst nach dem Anlegen des Auditordners)"}.</span></div>
          ${D.auditoren.length ? `<table class="ab-tab ab-team"><thead><tr><th>Auditor</th><th>Kürzel</th><th>Keine Reisekosten angefallen</th></tr></thead><tbody>
            ${D.auditoren.map(n => { const an = Object.prototype.hasOwnProperty.call(D.ohne_kosten || {}, n); return `<tr data-team="${esc(n)}"><td>${esc(n)}</td><td>${esc((D.kuerzel || {})[n] || "")}</td>
              <td><label class="nowrap"><input type="checkbox" data-ohne ${an ? "checked" : ""}> keine Reisekosten</label>
              ${an ? `<input data-ohnekomm class="ab-ohne-komm" placeholder="Kommentar für die Bemerkung, z. B. Anreise mit Firmenwagen" value="${esc(D.ohne_kosten[n] || "")}">` : ""}</td></tr>`; }).join("")}</tbody></table>
            <p class="klein muted">Angekreuzt: Für diesen Auditor gehen keine Kosten in die Excel-Abrechnung, nur „Kürzel: Kommentar“ ins Bemerkungsfeld.</p>` : ""}
        </div>
        <div class="card"><h2 style="margin-top:0">Eigene Belege</h2>
          <div class="dropzone" id="ab-zone" tabindex="0"><input type="file" accept=".pdf,image/*" multiple hidden>
            <span class="dz-text">Belege hierher ziehen oder klicken (PDF oder Foto). Die App liest Kategorie, Datum und Beträge aus${D.ki !== "aus" ? " – nur wenn kein Nettobetrag erkannt wird, hilft die KI" : ""}. Sie werden ${esc(D.ich || "dir")} zugeordnet.</span></div>
          <div class="klein muted ab-zusatz-info">${D.zusatzordner
            ? `📁 Zusätzlich als Kopie in: <span class="pfad">${esc(D.zusatz_ziel)}</span> <a href="#" data-ablageorte>ändern</a>
               ${D.zusatz_offen ? `<div class="hinweis warn klein">${D.zusatz_offen} eigene(r) Beleg(e) liegen dort noch nicht. <button type="button" class="klein" id="ab-zusatz-nach">Jetzt kopieren</button></div>` : ""}`
            : `Zusätzliche Ablage für Belege (z. B. iCloud): <a href="#" data-ablageorte>unter Einstellungen → Ablageorte festlegen</a>`}</div>
        </div>
        <div class="card"><div class="row"><h2 style="margin:0">Reisen</h2><span class="spacer"></span><button type="button" id="ab-reise-neu">＋ Reise eingeben</button></div>
          ${D.reisen.length ? `<table class="ab-tab"><thead><tr><th>Datum</th><th>Auditor</th><th>Start → Ziel</th><th class="zahl">km inkl. Aufschlag</th><th class="zahl">Reisezeit inkl. Aufschlag</th><th>Hin/Rück</th><th></th></tr></thead><tbody>
            ${D.reisen.map(r => { const f = r.hin_rueck === false ? 1 : 2; return `<tr class="klickbar" data-reise="${r.id}"><td>${r.datum ? deDatum(r.datum) : ""}</td><td>${esc(r.auditor || "")}</td>
              <td>${esc(r.start)} → ${esc(r.ziel)}${r.verkehr ? `<div class="klein muted">${esc(r.verkehr)}${r.aufschlag_km_prozent ? ` · Strecke +${r.aufschlag_km_prozent} %` : ""}${r.aufschlag_prozent ? ` · Zeit +${r.aufschlag_prozent} %` : ""}</div>` : ""}</td>
              <td class="zahl">${h(kmAuf(r.strecke_km ?? r.km ?? 0) * f)}</td><td class="zahl">${h(hAuf(r.reisezeit_h || 0) * f)} h</td><td>${f === 2 ? "✓" : r.richtung === "hin" ? "Hinweg" : r.richtung === "rueck" ? "Rückweg" : ""}</td>
              <td><button type="button" class="klein ghost" data-reiseweg="${r.id}" title="Reise löschen">✕</button></td></tr>`; }).join("")}</tbody>
            <tfoot><tr><th colspan="3">Summe</th><th class="zahl">${h(D.reise_km)} km</th><th class="zahl">${h(D.reise_h)} h</th><th colspan="2"></th></tr></tfoot></table>`
            : `<p class="muted">Noch keine Reise. „＋ Reise eingeben“: Start und Ziel – der Routenplaner ermittelt Entfernung und Fahrzeit, die KI schlägt die Aufschläge für die übliche Verkehrslage vor.</p>`}
        </div>
        <div class="card"><h2 style="margin-top:0">Gesamtübersicht</h2>
          ${D.auditoren.length ? `<table class="ab-tab"><thead><tr><th>Auditor</th><th class="zahl">Reisestrecke</th><th class="zahl">Reisezeit</th><th class="zahl">Übernachtung</th><th class="zahl">Tickets</th><th class="zahl">Sonstige</th><th class="zahl">Summe netto</th></tr></thead><tbody>
            ${D.auditoren.map(n => { const x = je[n]; return `<tr><td>${esc(n)}${x.quelle !== "app" ? `<div class="klein muted">${esc(x.quelle)}</div>` : ""}<div class="klein muted">${x.belege} Beleg(e)</div></td>
              <td class="zahl">${h(x.strecke)} km</td><td class="zahl">${h(x.zeit)} h</td><td class="zahl">${euro(x.uebernachtung)}<div class="klein muted">${x.naechte} Nacht/Nächte</div></td>
              <td class="zahl">${euro(x.ticket)}</td><td class="zahl">${euro(x.sonstige)}</td><td class="zahl"><b>${euro(x.netto)}</b></td></tr>`; }).join("")}</tbody>
            <tfoot><tr><th>Gesamt</th><th class="zahl">${h(g.strecke)} km</th><th class="zahl">${h(g.zeit)} h</th><th class="zahl">${euro(g.uebernachtung)}<div class="klein">${g.naechte} Nächte</div></th><th class="zahl">${euro(g.ticket)}</th><th class="zahl">${euro(g.sonstige)}</th><th class="zahl">${euro(g.netto)}</th></tr></tfoot></table>
            <p class="klein muted">Verpflegung wird nicht in die Abrechnung übernommen. Hat ein Co-Auditor eine eigene Abrechnung geschickt, gelten für ihn deren Kosten; seine Belege werden nur abgelegt.</p>`
            : `<p class="muted">Im Stammdatenblatt ist noch kein Auditteam eingetragen.</p>`}
          <label class="tr-feld" style="grid-template-columns:1fr"><span><b>Bemerkung</b> (${D.stelle === "DQS" ? "Feld „Weitere Kommentare und Anmerkungen“ der Reisekostenaufstellung – sie gilt nur für deine eigenen Kosten" : "Feld „6. Bemerkungen“ der Auditabrechnung"})</span>
            <textarea id="ab-bemerkung" rows="3">${esc(D.bemerkung || "")}</textarea></label>
          ${D.ohne_kosten_bemerkung ? `<div class="klein muted">Wird in der Excel-Abrechnung angehängt:<pre class="ab-zusatz">${esc(D.ohne_kosten_bemerkung)}</pre></div>` : ""}
          ${D.bemerkung !== D.bemerkung_vorschlag ? `<button type="button" class="klein sekundaer" id="ab-bem-vorschlag" title="${esc(D.bemerkung_vorschlag)}">Aufteilung der Auditzeit neu übernehmen</button>` : ""}
          <div class="row" style="margin-top:12px"><button type="button" id="ab-excel">📊 ${D.stelle === "DQS" ? "Reisekostenaufstellung (S5_F050)" : "Auditabrechnung (Excel)"} ausfüllen</button>
            ${D.ausgabe && D.ausgabe.name ? `<span class="klein muted">zuletzt: ${esc(D.ausgabe.name)} · ${deZeit(D.ausgabe.zeit)}</span>` : ""}</div>
          ${D.ausgabe && D.ausgabe.name ? `<div class="row ab-ausgabe"><span>📊 <a href="#" data-aboffen="ausgabe" title="${esc(D.ausgabe.datei || "")}">${esc(D.ausgabe.name)}</a> – zum nachträglichen Anpassen in Excel öffnen</span>
            <span class="spacer"></span><button type="button" class="klein ghost" data-aboffen="ausgabe" data-finder>Im Finder zeigen</button></div>` : ""}
          ${D.vorlage ? `<p class="klein muted">Vorlage: ${esc(D.vorlage)}</p>` : `<p class="klein fehlertext">Keine Excel-Vorlage gefunden – bitte oben unter „Vorlage und Auditorenteam“ ablegen.</p>`}
        </div>
        <div class="card"><h2 style="margin-top:0">Co-Auditoren</h2>
          <div class="ab-co-zonen">
            <div class="dropzone" id="ab-co-zone" tabindex="0"><input type="file" accept=".xlsx,.xlsm,.pdf" multiple hidden>
              <span class="dz-text">Auditabrechnungen der Co-Auditoren (Excel im selben Format oder PDF)</span></div>
            <div class="dropzone" id="ab-cobel-zone" tabindex="0"><input type="file" accept=".pdf,image/*" multiple hidden>
              <span class="dz-text">Belege der Co-Auditoren – die App ordnet sie dem Auditor zu, sonst fragt sie nach</span></div></div>
          ${D.coabrechnungen.length ? `<table class="ab-tab"><thead><tr><th>Abrechnung</th><th>Auditor</th><th class="zahl">km</th><th class="zahl">h</th><th class="zahl">Übern. €</th><th class="zahl">Nächte</th><th class="zahl">Tickets €</th><th class="zahl">Sonst. €</th><th></th></tr></thead><tbody>
            ${D.coabrechnungen.map(c => { const w = c.werte || {}; return `<tr data-co="${c.id}"><td><a href="#" data-cooeffnen="${c.id}">${esc(c.name)}</a></td>
              <td>${audSel('data-cof="auditor"', c.auditor, !c.auditor)}</td>
              ${["strecke", "zeit", "uebernachtung", "naechte", "ticket", "sonstige"].map(k => `<td class="zahl"><input data-cof="${k}" inputmode="decimal" value="${w[k] != null ? String(w[k]).replace(".", ",") : ""}"></td>`).join("")}
              <td><button type="button" class="klein ghost" data-coweg="${c.id}" title="Aus der Abrechnung nehmen">✕</button></td></tr>`; }).join("")}</tbody></table>` : ""}
        </div>
        <div class="card"><h2 style="margin-top:0">Belege (${D.belege.length})</h2>
        ${D.belege.length ? `<table class="ab-tab"><thead><tr><th>Beleg</th><th>Auditor</th><th>Datum</th><th>Kategorie</th><th class="zahl">Netto</th><th class="zahl">MwSt</th><th class="zahl">Brutto</th><th>Beschreibung</th><th title="Beleg angesehen">✓</th><th></th></tr></thead><tbody>
          ${D.belege.map(b => `<tr data-beleg="${b.id}" class="${b.netto == null || !b.auditor ? "ab-offen" : ""}">
            <td><a href="#" data-aboeffnen="${b.id}" title="Beleg öffnen">${esc(b.name)}</a>${b.zusatz_pfad ? ` <span class="klein" title="Kopie: ${esc(b.zusatz_pfad)}">📁</span>` : ""}${b.fehler ? `<div class="klein fehlertext">${esc(b.fehler)}</div>` : ""}${b.zusatz_fehler ? `<div class="klein fehlertext">${esc(b.zusatz_fehler)}</div>` : ""}
              <div class="klein muted">${b.quelle === "ki" ? "von der KI gelesen" : b.quelle === "hand" ? "von Hand" : "lokal gelesen"}</div></td>
            <td>${audSel('data-f="auditor"', b.auditor, !b.auditor)}</td>
            <td><input type="date" data-f="datum" value="${esc(b.datum || "")}"></td>
            <td><select data-f="kategorie">${D.kategorien.map(k => `<option ${k === b.kategorie ? "selected" : ""}>${esc(k)}</option>`).join("")}</select>
              ${b.kategorie === "Hotel" ? `<label class="klein nowrap"><input data-f="naechte" type="number" min="1" style="width:52px" value="${b.naechte || 1}"> Nächte</label>` : ""}</td>
            <td class="zahl"><input data-f="netto" inputmode="decimal" placeholder="fehlt" value="${betragEin(b.netto)}"></td>
            <td class="zahl"><input data-f="mwst" inputmode="decimal" value="${betragEin(b.mwst)}"></td>
            <td class="zahl"><input data-f="brutto" inputmode="decimal" value="${betragEin(b.brutto)}"></td>
            <td><input data-f="beschreibung" value="${esc(b.beschreibung || "")}"></td>
            <td><input type="checkbox" data-f="geprueft" ${b.geprueft ? "checked" : ""}></td>
            <td class="nowrap"><button type="button" class="klein ghost" data-abneu="${b.id}" title="Neu auslesen">↻</button>
              <button type="button" class="klein ghost" data-abweg="${b.id}" title="Aus der Abrechnung nehmen (Datei wird nach „entfernt“ verschoben)">✕</button></td></tr>${hotelZeile(b)}`).join("")}
          </tbody></table>` : `<div class="leer">Noch keine Belege.</div>`}
        <p class="muted klein">Ablage: ${esc(D.ablage)} (je Auditor ein Unterordner)</p></div>
      </div>
      <div class="card ab-dash">
        <h2 style="margin-top:0">Übersicht netto</h2>
        ${D.dashboard.length ? `<table><thead><tr><th>Kategorie</th><th class="zahl">Belege</th><th class="zahl">Netto</th></tr></thead><tbody>${D.dashboard.map(x => `<tr><td>${esc(x.kategorie)}</td><td class="zahl">${x.anzahl}</td><td class="zahl">${euro(x.netto)}</td></tr>`).join("")}</tbody>
          <tfoot><tr><th>Gesamt netto</th><th class="zahl">${D.belege.length}</th><th class="zahl">${euro(D.gesamt_netto)}</th></tr></tfoot></table>` : `<p class="muted">Noch keine Belege.</p>`}
        <table style="margin-top:10px"><tbody>
          <tr><td>Übernachtungen</td><td class="zahl"><b>${D.naechte}</b></td></tr>
          <tr><td>Reisestrecke</td><td class="zahl">${h(D.reise_km)} km</td></tr>
          <tr><td>Reisezeit</td><td class="zahl">${h(D.reise_h)} h</td></tr></tbody></table>
        ${D.ohne_betrag ? `<div class="hinweis warn klein">${D.ohne_betrag} Beleg(e) ohne Nettobetrag – bitte in der Liste ergänzen.</div>` : ""}
        ${D.offen_zuordnen.length ? `<div class="hinweis warn klein">${D.offen_zuordnen.length} Datei(en) noch keinem Auditor zugeordnet. <a href="#" id="ab-zuordnen">Jetzt zuordnen</a></div>` : ""}
      </div></div>
        ${opts.dokReiter && D.ausgabe && D.ausgabe.name ? `<div class="card" id="ab-blatt-karte"><h2 style="margin-top:0">Im Dokument bearbeiten</h2>
          <p>Die ausgefüllte Auditabrechnung <b>${esc(D.ausgabe.name)}</b> steht unten unter „Dokumente“: <a href="#/audit/${aid}/erz-abrechnung">Auditabrechnung öffnen</a>.</p></div>` : `
        <div class="card" id="ab-blatt-karte"><div class="row"><h2 style="margin:0">Im Dokument bearbeiten</h2><span class="spacer"></span>
          <span class="klein muted">${D.ausgabe && D.ausgabe.name ? "Änderungen gehen sofort in die Auditabrechnung" : "Änderungen werden beim Ausfüllen übernommen"}</span></div>
          <p class="klein muted">Blau = Eingabefeld. Hellgrün = von der App gefüllt, gelb = von dir überschrieben (↺ nimmt wieder den App-Wert). Formeln (ƒx) rechnet Excel beim Öffnen.</p>
          <div id="ab-blatt" class="ab-blatt">wird geladen …</div></div>`}
`;
    ablageEinrichten($("#ab-zone", el), async files => {
      toast(`${files.length} Beleg(e) werden ausgelesen …`);
      neu(await tryApi("POST", `/api/audits/${aid}/abrechnung/belege`, { dateien: await dateienAlsBase64(files) }));
    });
    ablageEinrichten($("#ab-cobel-zone", el), async files => {
      toast(`${files.length} Beleg(e) werden ausgelesen …`);
      neu(await tryApi("POST", `/api/audits/${aid}/abrechnung/belege`, { dateien: await dateienAlsBase64(files), co: true }));
    });
    ablageEinrichten($("#ab-co-zone", el), async files => {
      toast(`${files.length} Abrechnung(en) werden gelesen …`);
      const r = await tryApi("POST", `/api/audits/${aid}/abrechnung/co`, { dateien: await dateienAlsBase64(files) });
      if (r && r.hinweise && r.hinweise.length) toast(r.hinweise.join(" · "), true, 9000);
      neu(r);
    });
    if ($("#ab-vorlage", el)) ablageEinrichten($("#ab-vorlage", el), async files => {
      const r = await tryApi("POST", `/api/audits/${aid}/abrechnung/vorlage`, { dateien: await dateienAlsBase64(files.slice(0, 1)) }, "Vorlage im Auditordner abgelegt.");
      if (r) neu(r);
    });
    $$("tr[data-beleg] [data-f]", el).forEach(inp => inp.onchange = async () => {
      const iid = inp.closest("tr").dataset.beleg, f = inp.dataset.f;
      neu(await tryApi("PUT", `/api/audits/${aid}/abrechnung/belege/${iid}`, { [f]: inp.type === "checkbox" ? inp.checked : inp.value }));
    });
    $$("tr.ab-hotel [data-fr]", el).forEach(inp => inp.onchange = async () => {
      const tr = inp.closest("tr");
      neu(await tryApi("PUT", `/api/audits/${aid}/abrechnung/belege/${tr.dataset.beleg}`,
        { fruehstueck_brutto: $("[data-fr=betrag]", tr).value, fruehstueck_satz: $("[data-fr=satz]", tr).value }));
    });
    $$("tr.ab-hotel [data-frab]", el).forEach(btn => btn.onclick = async () => {
      neu(await tryApi("PUT", `/api/audits/${aid}/abrechnung/belege/${btn.closest("tr").dataset.beleg}`,
        { fruehstueck_abziehen: btn.dataset.frab === "ja" }));
    });
    $$("tr[data-co] [data-cof]", el).forEach(inp => inp.onchange = async () => {
      neu(await tryApi("PUT", `/api/audits/${aid}/abrechnung/co/${inp.closest("tr").dataset.co}`, { [inp.dataset.cof]: inp.value }));
    });
    $$("[data-ablageorte]", el).forEach(x => x.onclick = e => { e.preventDefault(); S.einstTab = "ablageorte"; location.hash = "#/einstellungen"; });
    if ($("#ab-zusatz-nach", el)) $("#ab-zusatz-nach", el).onclick = async () => { const r = await tryApi("POST", `/api/audits/${aid}/abrechnung/zusatz-nachholen`); if (r) { toast(`${r.kopiert} Beleg(e) kopiert.`); neu(r); } };
    $$("[data-aboeffnen]", el).forEach(x => x.onclick = e => { e.preventDefault(); tryApi("POST", `/api/audits/${aid}/abrechnung/belege/${x.dataset.aboeffnen}/oeffnen`); });
    $$("[data-cooeffnen]", el).forEach(x => x.onclick = e => { e.preventDefault(); tryApi("POST", `/api/audits/${aid}/abrechnung/co/${x.dataset.cooeffnen}/oeffnen`); });
    $$("[data-abneu]", el).forEach(x => x.onclick = async () => neu(await tryApi("POST", `/api/audits/${aid}/abrechnung/belege/${x.dataset.abneu}/auslesen`)));
    $$("[data-abweg]", el).forEach(x => x.onclick = async () => {
      if (!confirm("Beleg aus der Abrechnung nehmen? Die Datei wird in den Ordner „entfernt“ verschoben.")) return;
      neu(await tryApi("POST", `/api/audits/${aid}/abrechnung/belege/${x.dataset.abweg}/entfernen`));
    });
    $$("[data-coweg]", el).forEach(x => x.onclick = async () => {
      if (!confirm("Abrechnung aus der Auditabrechnung nehmen? Die Datei wird in den Ordner „entfernt“ verschoben.")) return;
      neu(await tryApi("POST", `/api/audits/${aid}/abrechnung/co/${x.dataset.coweg}/entfernen`));
    });
    $$("[data-reiseweg]", el).forEach(x => x.onclick = async e => {
      e.stopPropagation();
      if (confirm("Reise löschen?")) neu(await tryApi("POST", `/api/audits/${aid}/abrechnung/reisen/${x.dataset.reiseweg}/entfernen`));
    });
    $$("tr[data-reise]", el).forEach(tr => tr.onclick = () => reiseDialog(D.reisen.find(r => String(r.id) === tr.dataset.reise)));
    $("#ab-reise-neu", el).onclick = () => reiseDialog(null);
    $$("tr[data-team]", el).forEach(tr => {
      const senden = async () => {
        const k = $("[data-ohnekomm]", tr);
        const r = await tryApi("PUT", `/api/audits/${aid}/abrechnung/ohne-kosten`, { auditor: tr.dataset.team, aktiv: $("[data-ohne]", tr).checked, kommentar: k ? k.value : "" });
        if (r) { neu(r); const f = $(`tr[data-team="${CSS.escape(tr.dataset.team)}"] [data-ohnekomm]`, el); if (f && !f.value) f.focus(); }
      };
      $("[data-ohne]", tr).onchange = senden;
      const k = $("[data-ohnekomm]", tr);
      if (k) k.onchange = senden;
    });
    $("#ab-bemerkung", el).onchange = async e => neu(await tryApi("PUT", `/api/audits/${aid}/abrechnung/bemerkung`, { text: e.target.value }));
    if ($("#ab-bem-vorschlag", el)) $("#ab-bem-vorschlag", el).onclick = async () => neu(await tryApi("PUT", `/api/audits/${aid}/abrechnung/bemerkung`, { text: null }));
    if ($("#ab-zuordnen", el)) $("#ab-zuordnen", el).onclick = e => { e.preventDefault(); zuordnenFragen(true); };
    $$("[data-aboffen]", el).forEach(b => b.onclick = async ev => {
      ev.preventDefault();
      await tryApi("POST", `/api/audits/${aid}/abrechnung/oeffnen`, { was: b.dataset.aboffen, finder: b.hasAttribute("data-finder") });
    });
    blattLaden();
    $("#ab-excel", el).onclick = async () => {
      const b = $("#ab-excel", el); b.disabled = true;
      const r = await tryApi("POST", `/api/audits/${aid}/abrechnung/excel`);
      b.disabled = false;
      if (r) { toast(`✓ ${r.name} ausgefüllt (${D.stelle === "DQS" ? "im Auditordner" : "Ordner „Abrechnung“"})${(r.hinweise || []).length ? " · " + r.hinweise.join(" ") : ""}`, !!(r.hinweise || []).length, 9000); neu(r); }
    };
  };
  // Pop-up: Datei ohne Auditor mit Vorschau und Auswahl der Auditoren (Ben, 14.12.2026)
  let fragtGerade = false;
  const zuordnenFragen = (immer = false) => {
    if (fragtGerade || !D.offen_zuordnen.length || !D.auditoren.length) return;
    const x = D.offen_zuordnen[0];
    const url = `/api/audits/${aid}/abrechnung/${x.art === "beleg" ? "belege" : "co"}/${x.id}/datei`;
    const bild = /\.(png|jpe?g|gif|webp)$/i.test(x.name), pdf = /\.pdf$/i.test(x.name);
    const dlg = document.createElement("dialog");
    dlg.className = "ab-zuordnen";
    dlg.innerHTML = `<h3 style="margin-top:0">Wem gehört ${x.art === "beleg" ? "dieser Beleg" : "diese Abrechnung"}?</h3>
      <p class="klein muted">${esc(x.name)}${D.offen_zuordnen.length > 1 ? ` · noch ${D.offen_zuordnen.length - 1} weitere` : ""}</p>
      <div class="ab-vorschau">${bild ? `<img src="${url}" alt="">` : pdf ? `<iframe src="${url}"></iframe>` : `<p class="muted">Keine Vorschau für dieses Format.</p>`}</div>
      <div class="row" style="flex-wrap:wrap;margin-top:10px">${D.auditoren.map(n => `<button type="button" data-wem="${esc(n)}">${esc(n)}</button>`).join("")}
        <span class="spacer"></span><button type="button" class="sekundaer" data-spaeter>Später</button></div>`;
    document.body.appendChild(dlg);
    fragtGerade = true;
    const zu = () => { dlg.close(); dlg.remove(); fragtGerade = false; };
    $$("[data-wem]", dlg).forEach(b => b.onclick = async () => {
      zu();
      neu(await tryApi("PUT", `/api/audits/${aid}/abrechnung/${x.art === "beleg" ? "belege" : "co"}/${x.id}`, { auditor: b.dataset.wem }));
    });
    $("[data-spaeter]", dlg).onclick = zu;
    dlg.addEventListener("cancel", zu);
    dlg.showModal();
  };
  // Fenster „Reise eingeben“: Start/Ziel → Routendienst (Apple Karten/OpenStreetMap) für Strecke und Fahrzeit,
  // KI für Verkehrslage und Aufschläge; am Ende das Ergebnis inkl. Aufschlag (so geht es in die Auditabrechnung)
  const DIENSTE = { apple: "Apple Karten", osm: "OpenStreetMap", ki: "nur KI-Schätzung" };
  const reiseDialog = r => {
    const ziel = sd ? [sd.Strasse, [sd.PLZ, sd.Ort].filter(Boolean).join(" ")].filter(Boolean).join(", ") : "";
    // Ben (14.12.2026): Hin- und Rückfahrt standardmäßig aus; neuer Eintrag startet am Ziel der letzten Reise (erste: Start leer)
    const letzte = [...D.reisen].sort((a, b) => b.id - a.id)[0];
    const v = r || { datum: (sd && sd.Von) || "", start: letzte ? letzte.ziel || "" : "", ziel: letzte ? "" : ziel, auditor: D.ich, hin_rueck: false };
    const dez = x => (x == null || x === "" ? "" : String(x).replace(".", ","));
    const dlg = document.createElement("dialog");
    dlg.className = "ab-reise";
    dlg.innerHTML = `<h3 style="margin-top:0">${r ? "Reise bearbeiten" : "Reise eingeben"}</h3>
      <div class="ab-reise-form">
        <label>Datum<input type="date" name="datum" value="${esc(v.datum || "")}"></label>
        <label>Auditor${audSel('name="auditor"', v.auditor || D.ich, false)}</label>
        <label>Start<input name="start" placeholder="z. B. Musterstraße 1, 20095 Hamburg" value="${esc(v.start || "")}"></label>
        <div class="rd-tausch"><button type="button" class="klein ghost" id="rd-tausch" title="Start und Ziel tauschen">⇅ tauschen</button></div>
        <label>Ziel<input name="ziel" value="${esc(v.ziel || "")}"></label>
        <label class="rd-haken"><input type="checkbox" name="hin_rueck" ${v.hin_rueck !== false ? "checked" : ""}> Hin- und Rückfahrt (als zwei Fahrten eintragen: Hinweg und Rückweg)</label>
        <div class="row" style="flex-wrap:wrap;gap:8px"><button type="button" id="rd-rechnen">🗺 Entfernung und Reisezeit berechnen</button>
          <span class="klein muted" id="rd-dienst"></span></div>
        <div class="klein muted" id="rd-status"></div>
        <div id="rd-wahl"></div>
        <div class="rd-zwei">
          <label>Entfernung einfach (km)<input name="km" inputmode="decimal" value="${dez(v.km)}"></label>
          <label>Aufschlag Strecke (%)<input name="aufschlag_km_prozent" inputmode="decimal" value="${v.aufschlag_km_prozent ?? ""}"></label>
          <label>Fahrzeit ohne Verkehr (min)<input name="fahrzeit_min" inputmode="decimal" value="${v.fahrzeit_min ?? ""}"></label>
          <label>Aufschlag Verkehrslage (%)<input name="aufschlag_prozent" inputmode="decimal" value="${v.aufschlag_prozent ?? ""}"></label>
        </div>
        <label>Übliche Verkehrslage<input name="verkehr" value="${esc(v.verkehr || "")}"></label>
        <fieldset class="rd-ergebnis"><legend>Ergebnis (inkl. Aufschlag) – geht so in die Auditabrechnung</legend>
          <div class="rd-zwei">
            <label>Reisestrecke einfach (km)<input name="strecke_km" inputmode="decimal" value="${dez(v.strecke_km ?? (v.km != null ? v.km : ""))}"></label>
            <label>Reisezeit einfach (h)<input name="reisezeit_h" inputmode="decimal" value="${dez(v.reisezeit_h)}"></label>
          </div>
          <div id="rd-summe" class="rd-summe"></div></fieldset>
      </div>
      <div class="row" style="margin-top:12px"><span class="spacer"></span><button type="button" class="sekundaer" data-abbruch>Abbrechen</button><button type="button" data-ok>Übernehmen</button></div>`;
    document.body.appendChild(dlg);
    const f = n => dlg.querySelector(`[name=${n}]`);
    const zahl = s_ => parseFloat(String(s_ || "").replace(",", "."));
    const fmt = (x, st) => (isNaN(x) ? "–" : x.toLocaleString("de-DE", { maximumFractionDigits: st }));
    const summe = () => {
      const k = kmAuf(zahl(f("strecke_km").value)), h_ = hAuf(zahl(f("reisezeit_h").value)), x = f("hin_rueck").checked ? 2 : 1;
      $("#rd-summe", dlg).innerHTML = `<b>${fmt(k * x, 1)} km</b> Reisestrecke · <b>${fmt(h_ * x, 2)} h</b> Reisezeit${x === 2 ? " <span class=\"muted\">(hin und zurück)</span>" : ""}`;
    };
    const neuRechnen = () => {
      const km = zahl(f("km").value), ak = zahl(f("aufschlag_km_prozent").value) || 0;
      const fz = zahl(f("fahrzeit_min").value), a_ = zahl(f("aufschlag_prozent").value) || 0;
      if (!isNaN(km)) f("strecke_km").value = dez(kmAuf(km * (1 + ak / 100)));
      if (!isNaN(fz)) f("reisezeit_h").value = dez(hAuf(fz * (1 + a_ / 100) / 60));
      summe();
    };
    ["km", "aufschlag_km_prozent", "fahrzeit_min", "aufschlag_prozent"].forEach(n => (f(n).oninput = neuRechnen));
    $("#rd-tausch", dlg).onclick = () => { const a = f("start").value; f("start").value = f("ziel").value; f("ziel").value = a; };
    f("strecke_km").onchange = () => { const v = zahl(f("strecke_km").value); if (!isNaN(v)) f("strecke_km").value = dez(kmAuf(v)); summe(); };
    f("reisezeit_h").onchange = () => { const v = zahl(f("reisezeit_h").value); if (!isNaN(v)) f("reisezeit_h").value = dez(hAuf(v)); summe(); };
    f("strecke_km").oninput = summe; f("reisezeit_h").oninput = summe; f("hin_rueck").onchange = summe;
    const dienstZeigen = () => {
      $("#rd-dienst", dlg).innerHTML = D.routendienst ? `Routenplaner: ${esc(DIENSTE[D.routendienst])} · <a href="#" data-rdwechsel>ändern</a>` : "";
      if ($("[data-rdwechsel]", dlg)) $("[data-rdwechsel]", dlg).onclick = e => { e.preventDefault(); wahlZeigen(); };
    };
    const wahlZeigen = (apple = true) => {
      $("#rd-wahl", dlg).innerHTML = `<div class="hinweis klein"><b>Womit soll die Route berechnet werden?</b> Einmal wählen, gilt für alle Reisen (änderbar).
        <div class="rd-dienste">
          <button type="button" data-rdd="apple" ${apple ? "" : "disabled"}>Apple Karten</button><span>genaue Route, findet auch Hotels und Firmen. Start und Ziel gehen an Apple.</span>
          <button type="button" class="sekundaer" data-rdd="osm">OpenStreetMap</button><span>genaue Route über die freien OSM-Dienste (Nominatim, OSRM). Start und Ziel gehen an diese Dienste.</span>
          <button type="button" class="sekundaer" data-rdd="ki">Nur KI-Schätzung</button><span>nichts geht an einen Kartendienst; die Entfernung ist nur geschätzt und oft falsch.</span>
        </div></div>`;
      $$("[data-rdd]", dlg).forEach(b_ => b_.onclick = async () => {
        if (!(await tryApi("POST", "/api/abrechnung/routendienst", { dienst: b_.dataset.rdd }))) return;
        D.routendienst = b_.dataset.rdd; $("#rd-wahl", dlg).innerHTML = ""; dienstZeigen(); rechnen();
      });
    };
    const rechnen = async (neuBerechnen = false) => {
      const st = $("#rd-status", dlg); st.textContent = "⏳ Route wird berechnet …";
      try {
        const e = await api("POST", "/api/abrechnung/reise-berechnen", { start: f("start").value, ziel: f("ziel").value, datum: f("datum").value, neu: neuBerechnen === true });
        if (e.waehlen) { st.textContent = ""; return wahlZeigen(e.apple); }
        f("km").value = dez(e.km); f("fahrzeit_min").value = e.fahrzeit_min;
        f("aufschlag_prozent").value = e.aufschlag_prozent; f("aufschlag_km_prozent").value = e.aufschlag_km_prozent;
        f("verkehr").value = e.verkehr;
        neuRechnen();
        if (e.gemerkt) {   // Ben (16.12.2026): gleiche Strecke = gleiches Ergebnis
          f("strecke_km").value = dez(e.strecke_km); f("reisezeit_h").value = dez(e.reisezeit_h); summe();
          st.innerHTML = `${esc(e.quelle)}: ${dez(e.strecke_km)} km, ${dez(e.reisezeit_h)} h inkl. Aufschlag – gleiche Strecke wie bisher (auch in Gegenrichtung). <a href="#" id="rd-neu">Neu berechnen</a>`;
          $("#rd-neu", dlg).onclick = ev => { ev.preventDefault(); rechnen(true); };
          dlg.dataset.quelle = e.quelle; dlg.dataset.begruendung = e.begruendung || "";
          return;
        }
        st.textContent = `${e.quelle}${e.gefunden ? ` (${e.gefunden})` : ""}: ${dez(e.km)} km, ${e.fahrzeit_min} min.`
          + (e.dienst !== "ki" ? (e.ki_aufschlag ? ` Aufschläge und Verkehrslage von der KI${e.begruendung ? ": " + e.begruendung : ""}.` : " Keine KI für die Aufschläge bereit – bitte selbst eintragen.") : "")
          + " Bitte prüfen.";
        dlg.dataset.quelle = e.quelle; dlg.dataset.begruendung = [e.gefunden, e.begruendung].filter(Boolean).join(" – ");
      } catch (err) { st.textContent = err.message; }
    };
    $("#rd-rechnen", dlg).onclick = () => rechnen(false);
    dienstZeigen(); summe();
    const zu = () => { dlg.close(); dlg.remove(); };
    $("[data-abbruch]", dlg).onclick = zu;
    dlg.addEventListener("cancel", zu);
    $("[data-ok]", dlg).onclick = async () => {
      const body = { datum: f("datum").value, auditor: f("auditor").value, start: f("start").value.trim(), ziel: f("ziel").value.trim(),
        hin_rueck: f("hin_rueck").checked, km: f("km").value, fahrzeit_min: f("fahrzeit_min").value, aufschlag_prozent: f("aufschlag_prozent").value,
        aufschlag_km_prozent: f("aufschlag_km_prozent").value, strecke_km: f("strecke_km").value, reisezeit_h: f("reisezeit_h").value, verkehr: f("verkehr").value };
      if (dlg.dataset.quelle) { body.quelle = dlg.dataset.quelle; body.begruendung = dlg.dataset.begruendung; }
      const res = await tryApi(r ? "PUT" : "POST", `/api/audits/${aid}/abrechnung/reisen${r ? "/" + r.id : ""}`, body);
      if (res) { zu(); neu(res); }
    };
    dlg.showModal();
  };
  zeichnen();
  zuordnenFragen();
}

/* ================================================================ Transferaudit (Ben, 14.12.2026) */
async function renderTransferListe() {
  document.title = "Transferaudits – Auditmanager";
  const liste = await api("GET", "/api/transfer");
  app().innerHTML = `<h1>Transferaudits</h1>${startReiter("transfer")}
    <div class="start-aktionen"><div class="card"><h2>Neues Transferaudit</h2>
      <p class="muted">Für Kunden, die von einer anderen Zertifizierungsstelle wechseln: Beauftragung ablegen, Transferunterlagen sammeln,
      Checkliste A00F500 ausfüllen und als PDF ausgeben.</p><button id="tr-neu">Neues Transferaudit anlegen</button></div></div>
    <div class="card">${liste.length ? `<table><thead><tr><th>Organisation</th><th>Standards</th><th>Pflichtdokumente</th><th>Zuletzt bearbeitet</th><th></th></tr></thead><tbody>
      ${liste.map(x => `<tr class="klickbar" data-tr="${x.id}"><td><b>${esc(x.organisation || "(noch ohne Organisation)")}</b></td><td>${esc(x.standards)}</td>
        <td><span class="badge ${x.vollstaendig === x.pflicht ? "ok" : "warn"}">${x.vollstaendig} von ${x.pflicht}</span></td><td class="muted">${deZeit(x.updated_at)}</td>
        <td class="loesch-zelle"><button type="button" class="ghost klein loesch-x" data-loeschen="${x.id}" title="Transferaudit löschen (mit Rückfrage)">✕</button></td></tr>`).join("")}</tbody></table>`
      : `<div class="leer">Noch keine Transferaudits.</div>`}</div>`;
  $("#tr-neu").onclick = async () => { const a = await tryApi("POST", "/api/transfer"); location.hash = `#/transfer/${a.id}`; };
  $$("tr[data-tr]").forEach(tr => tr.onclick = () => (location.hash = `#/transfer/${tr.dataset.tr}`));
  $$("[data-loeschen]").forEach(b => b.onclick = async ev => {
    ev.stopPropagation();
    const x = liste.find(y => y.id === b.dataset.loeschen);
    if (await auditLoeschen(x.id, x.organisation, "Transferaudit", x.folder)) renderTransferListe();
  });
}

/* ✕ in den Übersichtslisten: Audit samt dem dafür angelegten Ordner löschen – nur nach Rückfrage (Ben, 14.12.2026) */
function auditLoeschen(id, organisation, art, ordner) {
  return new Promise(res => {
    const dlg = $("#modal"), form = $("#modal-form");
    const was = art === "Transferaudit" ? "Transferaudit" : "Audit";
    form.innerHTML = `<h2 style="margin-top:0">${was} wirklich löschen?</h2>
      <p><b>${esc(organisation || "(ohne Organisation)")}</b>${art ? ` – ${esc(art)}` : ""}</p>
      <p>Das ${was} wird aus der Liste gelöscht${ordner ? ", und der dafür angelegte Ordner wird entfernt:" : "."}</p>
      ${ordner ? `<p class="klein mono" style="word-break:break-all">${esc(ordner)}</p>
      <p class="muted klein">Der Ordner kommt mit allen Dateien in den Papierkorb und lässt sich dort wiederherstellen, solange du ihn nicht leerst.
      Ein Ordner, den die App nicht selbst für dieses Audit angelegt hat, bleibt unberührt.</p>` : `<p class="muted klein">Für dieses ${was} wurde noch kein Ordner angelegt.</p>`}
      <p class="muted klein">Die Eingaben in der App (Stammdaten, Notizen, Feststellungen …) lassen sich danach nicht wiederherstellen.</p>
      <div class="row" style="gap:8px"><span class="spacer"></span><button value="nein" class="ghost" autofocus>Abbrechen</button>
        <button value="ja" class="gefahr">Endgültig löschen</button></div>`;
    dlg.returnValue = "";
    dlg.onclose = async () => {
      dlg.onclose = null;
      if (dlg.returnValue !== "ja") return res(false);
      const r = await tryApi("DELETE", `/api/audits/${id}`);
      if (!r) return res(false);
      if (localStorage.getItem("letztesAudit") === id) localStorage.setItem("letztesAudit", "");
      toast(`Gelöscht.${r.ordner ? ` Ordner ${r.ordner === "Papierkorb" ? "liegt im Papierkorb" : "verschoben nach " + r.ordner}.` : ""}${r.behalten ? ` Der Ordner ${r.behalten} wurde nicht von der App für dieses Audit angelegt und bleibt erhalten.` : ""}`, false, 8000);
      res(true);
    };
    dlg.showModal();
  });
}

async function renderTransfer(aid) {
  let D;
  try { D = await api("GET", `/api/transfer/${aid}`); } catch (e) { toast(e.message, true); location.hash = "#/"; return; }
  const titel = () => D.werte.firma || D.audit.stammdaten.Organisation || "Neues Transferaudit";
  document.title = `${titel()} – Transferaudit`;
  const abschnitte = [...new Set(D.felder.map(f => f.abschnitt))];
  localStorage.setItem("letzterTransfer", aid);
  let ansicht = D.vorlage ? (localStorage.getItem("trAnsicht") || "dokument") : "felder";
  const feld = f => {
    const v = D.werte[f.key];
    const vb = D.vorbelegung[f.key] && D.vorbelegung[f.key] === v ? ` title="aus den Stammdaten übernommen"` : "";
    if (f.typ === "jn") return `<div class="tr-feld tr-jn"><span>${esc(f.label)}</span><span class="nowrap">
        ${["ja", "nein", ""].map(w => `<label><input type="radio" name="tr-${f.key}" data-tr="${f.key}" value="${w}" ${(v || "") === w ? "checked" : ""}> ${w ? (w === "ja" ? "Ja" : "Nein") : "offen"}</label>`).join(" ")}</span></div>`;
    if (f.typ === "haken") return `<label class="tr-feld tr-haken"><input type="checkbox" data-tr="${f.key}" ${v ? "checked" : ""}> ${esc(f.label)}</label>`;
    if (f.key === "begruendung") return `<label class="tr-feld"><span>${esc(f.label)} <span class="badge info klein">✨ KI-Feld</span></span><textarea data-trbegr rows="4">${esc(v || "")}</textarea></label>`;
    if (f.typ === "textarea") return `<label class="tr-feld"><span>${esc(f.label)}</span><textarea data-tr="${f.key}" rows="3"${vb}>${esc(v || "")}</textarea></label>`;
    return `<label class="tr-feld"><span>${esc(f.label)}</span><input ${f.typ === "datum" ? 'type="date"' : ""} data-tr="${f.key}" value="${esc(v || "")}"${vb}></label>`;
  };
  const dashboard = () => `<h2 style="margin-top:0">Pflichtdokumente</h2><ul class="tr-dash">${D.dashboard.map(x => `<li class="${x.ok ? "ok" : x.entfaellt ? "entfaellt" : "fehlt"}">
      <span class="tr-symbol">${x.ok ? "✓" : x.entfaellt ? "–" : "○"}</span><div><b>${esc(x.label)}</b>
      ${x.dateien.length ? `<div class="klein muted">${x.dateien.map(esc).join("<br>")}</div>` : x.entfaellt ? `<div class="klein muted">entfällt (kein Besuch beim Kunden)</div>` : `<div class="klein muted">fehlt noch</div>`}</div></li>`).join("")}</ul>
      <p class="klein muted">${D.dashboard.filter(x => x.ok || x.entfaellt).length} von ${D.dashboard.length} erledigt</p>`;
  const dateiListe = () => D.dateien.length ? `<table class="tr-dateien"><tbody>${D.dateien.map(d => `<tr>
      <td><a href="#" data-troeffnen="${d.id}">${esc(d.name)}</a>${d.erzeugt ? ` <span class="badge ok klein">erzeugt</span>` : ""}</td>
      <td><select data-trkat="${d.id}">${Object.entries(D.kategorien).map(([k, l]) => `<option value="${k}" ${k === d.kategorie ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></td>
      <td><button type="button" class="klein ghost" data-trweg="${d.id}" title="Aus der Liste nehmen (Datei wird nach .auditmanager/entfernt verschoben)">✕</button></td></tr>`).join("")}</tbody></table>`
    : `<p class="muted klein">Noch keine Unterlagen abgelegt.</p>`;
  app().innerHTML = `
  <div class="tr-kopf"><div><a href="#/" class="klein">← Auditübersicht</a><h1 style="margin:4px 0 0">Transferaudit: <span id="tr-titel">${esc(titel())}</span></h1></div>
    <span class="spacer"></span>
    <label class="row klein" style="gap:6px" title="Bearbeitungsstatus – dieselben Status wie bei allen Audits">Status
      <select id="tr-status" style="width:auto">${S.cfg.listen.auditstatus.map(s => `<option ${s === (D.audit.status || "Entwurf") ? "selected" : ""}>${esc(s)}</option>`).join("")}</select></label>
    ${D.audit.folder ? `<button type="button" class="sekundaer" id="tr-ordner">📂 Ordner öffnen</button>` : ""}
    <button type="button" id="tr-pdf" title="A00F500 aus den Eingaben ausfüllen und als PDF in den Transferordner legen">📄 PDF erzeugen</button></div>
  ${D.vorlage ? `<p class="klein muted" title="${esc(D.vorlage)}">📄 Vorlage: ${esc(D.vorlage.split("/").slice(-2).join("/"))}</p>` : `<div class="hinweis warn">Die Vorlage A00F500 wurde im Vorlagenordner nicht gefunden.
      <div class="dropzone" id="tr-vorlage" tabindex="0"><input type="file" accept=".docx,.dotx" hidden><span class="dz-text">Vorlage A00F500 (.docx) hierher ziehen oder klicken – sie wird nur gelesen, nie verändert.</span></div></div>`}
  <div class="tr-grid">
    <div class="tr-links">
      <div class="card"><h2 style="margin-top:0">1. Beauftragung</h2>
        <div class="dropzone" id="tr-beauf" tabindex="0"><input type="file" accept=".pdf,.docx,.xlsx,.txt" hidden>
          <span class="dz-text">Beauftragung hierher ziehen oder klicken – die Stammdaten werden ausgelesen und in die Checkliste übernommen.</span></div>
        <div id="tr-beauf-info"></div></div>
      <div class="card"><h2 style="margin-top:0">2. Transferunterlagen</h2>
        <div class="dropzone" id="tr-unterlagen" tabindex="0"><input type="file" multiple hidden>
          <span class="dz-text">Zertifikate, Auditberichte, NC-Berichte, Kalkulation … hierher ziehen oder klicken. Die App ordnet sie den Pflichtdokumenten zu; die Zuordnung kannst du ändern.</span></div>
        <div id="tr-dateiliste">${dateiListe()}</div>
        <div id="tr-auslesen"></div></div>
      <div class="card"><div class="row"><h2 style="margin:0">3. Checkliste A00F500</h2><span class="spacer"></span>
          <label class="row klein" style="gap:6px">Ansicht <select id="tr-ansicht" style="width:auto">
            <option value="dokument" ${ansicht === "dokument" ? "selected" : ""} ${D.vorlage ? "" : "disabled"}>Im Dokument bearbeiten</option>
            <option value="felder" ${ansicht === "felder" ? "selected" : ""}>Eingabefelder</option></select></label></div>
        <div id="tr-checkliste" style="margin-top:10px"></div>
        <p class="muted klein">Eingaben werden automatisch gespeichert. „Begründung des Antrages“ ist ein KI-Feld: beim Verlassen des Felds formuliert die KI deine Eingabe neutral und fachgerecht. „📄 PDF erzeugen“ füllt eine Kopie der Vorlage und legt Word und PDF in den Transferordner.</p></div>
      <div class="card"><h2 style="margin-top:0">4. Auditabrechnung</h2><div id="tr-abrechnung"></div></div>
      <div id="tr-veto"></div>
    </div>
    <div class="card tr-rechts" id="tr-dash">${dashboard()}</div>
  </div>`;
  // Angaben aus den Unterlagen: Konflikte bestätigen (Ben, 20.12.2026)
  const wertText = (k, v) => v === true ? "angehakt" : v === false ? "nicht angehakt" : D.felder.some(f => f.key === k && f.typ === "datum") && /^\d{4}-\d{2}-\d{2}$/.test(v || "") ? v.split("-").reverse().join(".") : String(v || "–");
  const auslesenBox = () => {
    const K = D.konflikte || [];
    const box = $("#tr-auslesen");
    if (!box) return;
    box.innerHTML = `${K.length ? `<div class="hinweis warn" style="margin-top:10px"><b>${K.length} Konflikt${K.length === 1 ? "" : "e"} – bitte bestätigen</b>
        <p class="klein muted" style="margin:4px 0">Die Unterlage nennt einen anderen Wert als die Checkliste. Nichts wird überschrieben, bis du entscheidest.</p>
        <table class="tr-konflikte"><tbody>${K.map(c => `<tr><td><b>${esc(c.label)}</b></td>
          <td><div class="klein muted">bisher (${esc(c.alt_quelle || "")}):</div>${esc(wertText(c.feld, c.alt))}</td>
          <td><div class="klein muted">laut ${esc(c.quelle || "Unterlage")}:</div><b>${esc(wertText(c.feld, c.neu))}</b>${c.beleg ? `<div class="klein muted" title="Fundstelle im Dokument">„${esc(c.beleg)}“</div>` : ""}</td>
          <td class="nowrap"><button type="button" class="klein" data-trk="${esc(c.id)}" data-aktion="uebernehmen">Übernehmen</button>
            <button type="button" class="klein ghost" data-trk="${esc(c.id)}" data-aktion="behalten">Behalten</button></td></tr>`).join("")}</tbody></table></div>` : ""}
      ${D.dateien.length ? `<p class="klein muted" style="margin-top:8px">Beim Ablegen werden Zertifikate, Auditberichte und NC-Berichte ausgelesen; übernommen wird nur, was wörtlich im Dokument steht. <a href="#" id="tr-neu-auslesen">↻ Alle Unterlagen erneut auslesen</a></p>` : ""}`;
    $$("[data-trk]", box).forEach(b => b.onclick = async () => {
      const r = await tryApi("POST", `/api/transfer/${aid}/konflikte/${b.dataset.trk}`, { aktion: b.dataset.aktion });
      if (r) { D = { ...D, ...r }; auslesenBox(); checkliste(); }
    });
    if ($("#tr-neu-auslesen")) $("#tr-neu-auslesen").onclick = async e => {
      e.preventDefault();
      e.target.textContent = "⏳ Unterlagen werden ausgelesen …";
      const r = await tryApi("POST", `/api/transfer/${aid}/auslesen`);
      if (r) { auffrischen(r); checkliste(); meldeAuslesen(r.auslesen); } else auslesenBox();
    };
  };
  const meldeAuslesen = e => {
    if (!e) return;
    const teile = [];
    if (e.uebernommen.length) teile.push(`${e.uebernommen.length} Angabe(n) in die Checkliste übernommen (${[...new Set(e.uebernommen.map(x => x.label))].join(", ")})`);
    if (e.konflikte.length) teile.push(`${e.konflikte.length} Konflikt(e) zur Bestätigung`);
    if (!teile.length) teile.push("Keine neuen Angaben in den Unterlagen gefunden");
    toast(teile.join(" · ") + "." + (e.hinweise.length ? " " + e.hinweise.join(" ") : ""), false, 10000);
  };
  const auffrischen = r => {
    if (r && r.dashboard) D = { ...D, ...r };
    $("#tr-dash").innerHTML = dashboard();
    $("#tr-dateiliste").innerHTML = dateiListe();
    $("#tr-titel").textContent = titel();
    dateiEreignisse();
    auslesenBox();
  };
  const dateiEreignisse = () => {
    $$("[data-trkat]").forEach(s => s.onchange = async () => { const r = await tryApi("PUT", `/api/transfer/${aid}/dateien/${s.dataset.trkat}`, { kategorie: s.value }); if (r) { auffrischen(r); checkliste(); meldeAuslesen(r.auslesen); } });
    $$("[data-trweg]").forEach(b => b.onclick = async () => auffrischen(await tryApi("POST", `/api/transfer/${aid}/dateien/${b.dataset.trweg}/entfernen`)));
    $$("[data-troeffnen]").forEach(x => x.onclick = e => { e.preventDefault(); tryApi("POST", `/api/transfer/${aid}/dateien/${x.dataset.troeffnen}/oeffnen`); });
  };
  dateiEreignisse();
  auslesenBox();
  let offen = {}, timer = null;
  const speichern = async () => {
    clearTimeout(timer); timer = null;
    if (!Object.keys(offen).length) return;
    const w = offen; offen = {};
    const r = await tryApi("PUT", `/api/transfer/${aid}`, { werte: w });
    if (r) { D.werte = r.werte; D.dashboard = r.dashboard; $("#tr-dash").innerHTML = dashboard(); $("#tr-titel").textContent = titel(); }
  };
  const fm = Object.fromEntries(D.felder.map(f => [f.key, f]));
  const kiStatus = el => {
    let st = el.parentElement.querySelector(":scope > .tr-ki-status");
    if (!st) { st = document.createElement("div"); st.className = "tr-ki-status klein muted"; el.insertAdjacentElement("afterend", st); }
    st.innerHTML = `✨ KI-Feld – beim Verlassen des Felds formuliert die KI deine Eingabe neutral, fachgerecht und normkonform.
      <a href="#" data-trneu>✨ neu formulieren</a>${D.begruendung_eingabe ? ` · <a href="#" data-trzurueck title="${esc(D.begruendung_eingabe)}">↶ meine Eingabe wiederherstellen</a>` : ""}`;
    $("[data-trneu]", st).onclick = e => { e.preventDefault(); formulieren(el, true); };
    if ($("[data-trzurueck]", st)) $("[data-trzurueck]", st).onclick = async e => {
      e.preventDefault();
      const r = await tryApi("PUT", `/api/transfer/${aid}`, { werte: { begruendung: D.begruendung_eingabe } }, "Deine Eingabe ist wiederhergestellt.");
      if (r) { D.werte = r.werte; el.value = D.werte.begruendung || ""; if (ansicht === "dokument") ladeDok(); }
    };
  };
  const formulieren = async (el, immer) => {
    const text = el.value.trim();
    if (!text || (!immer && text === String(D.werte.begruendung || "").trim())) return;
    el.disabled = true;
    const st = el.parentElement.querySelector(":scope > .tr-ki-status");
    if (st) st.innerHTML = "⏳ ✨ Die KI formuliert die Begründung …";
    try {
      const r = await api("POST", `/api/transfer/${aid}/begruendung`, { text });
      D.werte = r.werte; D.begruendung_eingabe = r.eingabe;
      el.value = r.text;
      toast("✨ Begründung neutral formuliert – deine Eingabe ist gespeichert und lässt sich wiederherstellen.", false, 6000);
    } catch (e) {
      toast(`${e.message} – deine Eingabe wurde unverändert gespeichert.`, true, 8000);
      const r = await tryApi("PUT", `/api/transfer/${aid}`, { werte: { begruendung: el.value } });
      if (r) D.werte = r.werte;
    } finally { el.disabled = false; kiStatus(el); }
  };
  const kiFeld = el => {
    el.id = "tr-begr";
    el.placeholder = "Gründe in eigenen Worten oder Stichpunkten – die KI formuliert daraus den Text";
    el.onchange = () => formulieren(el, false);
    kiStatus(el);
  };
  const felderEreignisse = () => {
    $$("[data-tr]").forEach(inp => {
      const ev = () => {
        const k = inp.dataset.tr;
        if (inp.type === "radio" && !inp.checked) return;
        offen[k] = inp.type === "checkbox" ? inp.checked : inp.value;
        clearTimeout(timer); timer = setTimeout(speichern, 600);
      };
      inp.oninput = ev; inp.onchange = ev;
    });
    if ($("[data-trbegr]")) kiFeld($("[data-trbegr]"));
  };
  // Arbeiten direkt in der Dokumentvorschau (wie beim normalen Audit)
  const trCtrl = (f, v) => {
    v = v || "";
    let el;
    if (f.typ === "textarea" || v.length > 50 || v.includes("\n")) {
      el = document.createElement("textarea"); el.value = v;
      el.rows = Math.min(8, Math.max(2, v.split("\n").length + Math.floor(v.length / 70)));
    } else if (f.typ === "datum") {
      el = document.createElement("input"); el.type = "date"; el.value = v;
    } else {
      el = document.createElement("input"); el.value = v; el.size = Math.max(8, Math.min(60, v.length + 2));
      el.oninput = () => (el.size = Math.max(8, Math.min(60, el.value.length + 2)));
    }
    el.className = "vs-in"; el.dataset.trv = f.key; el.title = f.label;
    return el;
  };
  const sofort = async w => {
    const r = await tryApi("PUT", `/api/transfer/${aid}`, { werte: w });
    if (!r) return;
    D.werte = r.werte; D.dashboard = r.dashboard;
    $("#tr-dash").innerHTML = dashboard(); $("#tr-titel").textContent = titel();
    await ladeDok();
  };
  const ladeDok = async () => {
    const vs = $("#tr-vorschau");
    if (!vs) return;
    const fokus = document.activeElement && vs.contains(document.activeElement) ? (document.activeElement.dataset.trv || document.activeElement.dataset.trcb) : null;
    let r;
    try { r = await api("GET", `/api/transfer/${aid}/vorschau`); }
    catch (e) { vs.innerHTML = `<div class="muted">${esc(e.message)}</div>`; return; }
    const st = vs.scrollTop, wy = window.scrollY;
    vs.innerHTML = r.html;
    D.werte = r.werte;
    $$("[data-trf]", vs).forEach(sp => {
      const f = fm[sp.dataset.trf];
      if (!f) return;
      const el = trCtrl(f, D.werte[f.key]);
      sp.textContent = ""; sp.appendChild(el); sp.classList.add("edit");
      sp.classList.toggle("leer", !D.werte[f.key]);
      if (f.key === "begruendung") { kiFeld(el); el.rows = Math.max(el.rows, 3); }
      else el.onchange = () => sofort({ [f.key]: el.value });
    });
    $$('.ff[data-n^="TR:"]', vs).forEach(sp => {
      const [k, w] = sp.dataset.n.slice(3).split("=");
      const f = fm[k];
      if (!f) return;
      const cb = document.createElement("input");
      cb.type = "checkbox"; cb.className = "vs-in"; cb.dataset.trcb = sp.dataset.n;
      cb.checked = w ? D.werte[k] === w : !!D.werte[k];
      cb.title = f.label + (w ? ` – ${w === "ja" ? "Ja" : "Nein"}` : "");
      sp.textContent = ""; sp.appendChild(cb); sp.classList.add("edit");
      cb.onchange = () => sofort({ [k]: w ? (cb.checked ? w : "") : cb.checked });
    });
    vs.scrollTop = st; window.scrollTo(0, wy);
    if (fokus) { const el = $(`[data-trv="${CSS.escape(fokus)}"], [data-trcb="${CSS.escape(fokus)}"]`, vs); if (el) el.focus({ preventScroll: true }); }
  };
  const checkliste = async () => {
    await speichern();
    const box = $("#tr-checkliste");
    if (ansicht === "dokument") {
      box.innerHTML = `<div class="vorschau-rahmen tr-vorschau-rahmen"><div class="vorschau-titel">Dokument <span class="muted klein">– Felder und Kästchen direkt hier ausfüllen; gespeichert wird sofort, ins Word/PDF geht es mit „📄 PDF erzeugen“</span></div>
        <div id="tr-vorschau" class="vorschau"><div class="muted">Dokument wird aufgebaut …</div></div></div>`;
      await ladeDok();
    } else {
      box.innerHTML = abschnitte.map(a => `<fieldset class="tr-abschnitt"><legend>${esc(a)}</legend>${D.felder.filter(f => f.abschnitt === a).map(feld).join("")}</fieldset>`).join("");
      felderEreignisse();
    }
  };
  $("#tr-ansicht").onchange = e => { ansicht = e.target.value; localStorage.setItem("trAnsicht", ansicht); checkliste().then(() => vetoTransferMarken(aid)); };
  checkliste().then(() => vetoTransferMarken(aid));
  vetoBereich($("#tr-veto"), aid);   // Veto-Prozess auch im Transferaudit (Ben, 20.12.2026)
  ablageEinrichten($("#tr-beauf"), async files => {
    await speichern();
    const r = await tryApi("POST", `/api/transfer/${aid}/beauftragung`, { dateien: await dateienAlsBase64(files.slice(0, 1)) });
    if (!r) return;
    toast(`Beauftragung abgelegt – ${r.uebernommen.length} Stammdaten übernommen.`, false, 6000);
    await renderTransfer(aid);
    if (r.hinweise && r.hinweise.length) $("#tr-beauf-info").innerHTML = `<div class="hinweis klein">${r.hinweise.map(esc).join("<br>")}</div>`;
  });
  ablageEinrichten($("#tr-unterlagen"), async files => {
    await speichern();
    const zone = $("#tr-unterlagen .dz-text"), vorher = zone.textContent;
    zone.textContent = `⏳ ${files.length} Unterlage(n) werden abgelegt und ausgelesen …`;
    const r = await tryApi("POST", `/api/transfer/${aid}/dateien`, { dateien: await dateienAlsBase64(files) });
    zone.textContent = vorher;
    if (!r) return;
    meldeAuslesen(r.auslesen);
    if (!$("#tr-ordner")) return renderTransfer(aid);
    auffrischen(r); checkliste();
  });
  if ($("#tr-vorlage")) ablageEinrichten($("#tr-vorlage"), async files => {
    if (await tryApi("POST", "/api/transfer/vorlage", { dateien: await dateienAlsBase64(files.slice(0, 1)) }, "Vorlage übernommen.")) renderTransfer(aid);
  });
  if ($("#tr-ordner")) $("#tr-ordner").onclick = () => tryApi("POST", `/api/audits/${aid}/ordner-oeffnen`);
  $("#tr-status").onchange = async e => {
    const r = await tryApi("POST", `/api/audits/${aid}/status`, { status: e.target.value }, "Status gesetzt.");
    if (r) D.audit.status = r.status; else e.target.value = D.audit.status || "Entwurf";
  };
  const pdf = async modus => {
    await speichern();
    const b = $("#tr-pdf"); b.disabled = true; b.textContent = "⏳ PDF wird erzeugt …";
    try {
      const r = await api("POST", `/api/transfer/${aid}/pdf`, { modus });
      if (r.geaendert) {
        if (confirm(`${r.name} wurde seit dem letzten Erzeugen in Word geändert. Trotzdem neu aus den Eingaben erzeugen? Die geänderte Fassung wird vorher gesichert.`)) return pdf("ersetzen");
        return;
      }
      if (r.hinweis) toast(r.hinweis, true, 9000);
      else toast(`✓ ${r.pdf} erzeugt (Word: ${r.docx})`, false, 7000);
      if (r.nicht_gefunden && r.nicht_gefunden.length) toast(`Nicht gefunden in der Vorlage: ${r.nicht_gefunden.join(", ")}`, true, 9000);
      await renderTransfer(aid);
      if (r.pdf) tryApi("POST", `/api/audits/${aid}/ordner-oeffnen`);
    } catch (e) { toast(e.message, true, 9000); }
    finally { if ($("#tr-pdf")) { $("#tr-pdf").disabled = false; $("#tr-pdf").textContent = "📄 PDF erzeugen"; } }
  };
  $("#tr-pdf").onclick = () => pdf("");
  abrechnungBereich($("#tr-abrechnung"), aid).then(() => {
    // Belege zählen als Auditabrechnung im Dashboard
    const z = $("#tr-abrechnung");
    new MutationObserver(async () => { const r = await api("GET", `/api/transfer/${aid}`); D.dashboard = r.dashboard; $("#tr-dash").innerHTML = dashboard(); })
      .observe(z, { childList: true });
  });
  window.addEventListener("hashchange", speichern, { once: true });
}

/* ================================================================ Audittrail (Ben, 15.12.2026) */
// Links der Trail je Session (Fragen passend zur Dauer, offene Prüfpunkte hervorgehoben), rechts das Dashboard
// (maximierbar) mit Dokumentprüfung, Recherche und Befunden. Jeder Eintrag: abhaken, löschen, in Feststellung umwandeln.
const AT_ART = { feststellung: "Feststellung", inkonsistenz: "Inkonsistenz", offen: "Offener Prüfpunkt" };
// opt.danach: wird nach jeder Änderung aufgerufen (Audittrail-Leiste in „Meine Notizen“, Ben 18.12.2026)
async function tabAudittrail(t, opt = {}) {
  const a = S.audit;
  let D;
  try { D = await api("GET", `/api/audits/${a.id}/audittrail`); } catch (e) { t.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  const neu = async () => { await tabAudittrail(t, opt); if (opt.danach) opt.danach(); };
  const F = S.at || (S.at = { meine: false, stufe: "", erledigte: localStorage.getItem("atErledigteZeigen") === "1", max: false, kat: "" });   // Ben (17.12.): Ausblenden standardmäßig an
  const hatS1 = D.sessions.some(s => s.stufe1);
  if (hatS1 && (!F.stufe || F.stufeAudit !== a.id)) {   // Ben (17.12.2026): Stufe, die heute dran ist
    F.stufe = stufeFuerHeute(D.sessions.map(s => [s.stufe1 ? "s1" : "s2", s.datum]), "s1");
  }
  F.stufeAudit = a.id;
  const sicht0 = D.sessions.filter(s => (!F.meine || s.abschluss || (s.kuerzel || []).includes(D.mein)) && (!hatS1 || F.stufe === "alle" || (F.stufe === "s1") === !!s.stufe1));
  // abgelaufene Sessions ausblenden; ist alles vorbei (Audit beendet), bleibt alles sichtbar
  const atVorbeiAus = !alleSessionsAn() && sicht0.some(s => !s.abschluss && !sessionVorbei(s));
  const sicht = sicht0.filter(s => !(atVorbeiAus && sessionVorbei(s) && !s.abschluss));
  const atAusgeblendet = sicht0.length - sicht.length;
  const istAbschluss = sid => !!(D.sessions.find(x => x.id === sid) || {}).abschluss;
  const fragen = D.fragen, befunde = D.befunde;
  const sessText = sid => { const s = D.sessions.find(x => x.id === sid); return s ? `${s.nr} ${s.thema}` : "Allgemein"; };
  const kiTxt = z => { const k = D.ki[z] || {}; return k.bereit ? (k.anbieter === "claude" ? "Claude" : "lokale KI") : "ohne KI"; };
  const sprung = b => b.nr ? `<a href="#" class="at-sprung" data-atsprung="${b.dokument},${b.nr},${b.seite || ""}" title="Zur Textstelle im Dokument springen">📄 ${esc(b.dokument_name)} · ${esc(b.ort || "")}</a>` : `<span class="muted klein">📄 ${esc(b.dokument_name)}</span>`;
  // Ben (17.12.2026): Abhaken als Knopf neben ⚑ und 🗑 statt kleinem Haken oben links
  const aktionen = (art, x) => x.status === "feststellung" ? `<span class="badge ok" title="In eine Feststellung umgewandelt">⚑ Feststellung</span>` : `
      <button type="button" class="mini at-ok ${x.status === "besprochen" ? "an" : ""}" data-athaken="${art},${x._id}" data-an="${x.status === "besprochen" ? 1 : 0}"
        title="${x.status === "besprochen" ? "Erledigt – klicken, um wieder zu öffnen" : "Als erledigt (besprochen) abhaken"}">${x.status === "besprochen" ? "✓ Erledigt" : "✓ Abhaken"}</button>
      <button type="button" class="mini sekundaer" data-atfs="${art},${x._id}" title="In eine Feststellung umwandeln">⚑</button>
      <button type="button" class="mini at-weg" data-atweg="${art},${x._id}" title="Löschen (kommt beim Neuerstellen nicht wieder)">🗑</button>`;
  const befundHtml = (b, kurz) => `<div class="at-befund at-${b.art} ${b.status !== "offen" ? "erledigt" : ""}">
      <div class="row" style="gap:6px;align-items:flex-start">
        <div style="flex:1"><span class="badge ${b.art === "offen" ? "warn" : b.art === "inkonsistenz" ? "orange" : "err"}">${AT_ART[b.art]}${b.einstufung ? " · " + esc(b.einstufung) : ""}</span>
          ${b.quelle === "vorheriges" ? `<span class="badge grau" title="Erkenntnis aus den Unterlagen des Audits ${esc(b.jahr)}">📁 Audit ${esc(b.jahr)}</span>` : ""}
          ${b.zu_validieren && b.status === "offen" ? `<span class="badge info" title="Laut neuerem Bericht berücksichtigt bzw. umgesetzt – im Audit bestätigen und abhaken">zu validieren</span>` : ""}
          <b>${esc(b.titel)}</b>
          ${b.beschreibung ? `<div class="klein">${esc(b.beschreibung)}</div>` : ""}
          ${b.zitat ? `<div class="at-zitat klein">„${esc(b.zitat)}“${b.zitat_belegt === false ? ` <span class="muted" title="Das Zitat wurde im Text nicht wörtlich gefunden">(nicht wörtlich gefunden)</span>` : ""}</div>` : ""}
          ${b.frage ? `<div class="klein">❓ ${esc(b.frage)}</div>` : ""}
          ${(b.zugehoerig || []).length ? `<div class="klein at-link" title="Wird dieser Prüfpunkt abgehakt, werden diese mit geschlossen">⇄ dazu gehören: ${b.zugehoerig.map(id => { const x = befunde.find(y => y._id === id); return x ? `${AT_ART[x.art]} „${esc(x.titel)}“${x.status !== "offen" ? " ✓" : ""}` : ""; }).filter(Boolean).join("; ")}</div>` : ""}
          ${b.gehoert_zu ? (x => x ? `<div class="klein at-link">⇄ gehört zu offenem Prüfpunkt „${esc(x.titel)}“${b.geschlossen_mit ? " (mit ihm geschlossen)" : ""}</div>` : "")(befunde.find(y => y._id === b.gehoert_zu)) : ""}
          ${b.zu_validieren ? (z => `<div class="klein at-zv">✓? Im neueren Bericht berücksichtigt: ${sprung(z)}${z.begruendung ? ` – ${esc(z.begruendung)}` : ""}
            <div class="at-zitat">„${esc(z.text.length > 220 ? z.text.slice(0, 220) + " …" : z.text)}“</div>
            <a href="#" class="muted" data-atzvweg="${b._id}" title="Hinweis verwerfen; für dieses Dokument kommt er nicht wieder">Hinweis verwerfen</a></div>`)(b.zu_validieren) : ""}
          ${b.session_vorher && b.session_vorher !== b.session ? `<div class="klein muted" title="Automatisch verschoben (Normbezug bzw. Zeitslot vorbei)">↪ verschoben aus ${esc(sessText(b.session_vorher))}</div>` : ""}
          <div class="klein">${sprung(b)}${kurz ? "" : ` · ${esc(sessText(b.session))}`}${b.normbezug ? ` · <span title="${b.normbezug_auto ? "Normpunkt von der App ermittelt (am besten zutreffend)" : "Normbezug aus der Prüfung"}">${esc(b.normbezug)}${b.normbezug_auto ? " (ermittelt)" : ""}</span>` : ""}${(b.auch_in || []).length ? ` · <span class="muted">auch in: ${b.auch_in.map(esc).join(", ")}</span>` : ""}</div>
          <div class="row at-vermerk" style="gap:6px;align-items:flex-start" data-atbild="${b._id}">
            <textarea class="klein at-notiz" rows="1" data-atnotiz="${b._id}" placeholder="✎ Vermerk zur Abarbeitung … (Bild hierher ziehen oder mit ⌘V einfügen)" title="Vermerk zur Abarbeitung (wird beim Verlassen des Felds gespeichert)">${esc(b.notiz || "")}</textarea>
            <button type="button" class="mini sekundaer" data-atsc="${b._id}" title="Screenshot aufnehmen wie mit ⌘⇧4 (Esc bricht ab). Er kommt mit Sachverhalt und Vermerk in die Notizen dieser Session und in den Auditordner unter „Screenshots“.">📷</button></div>
          ${(b.screenshots || []).length ? `<div class="at-bilder">${b.screenshots.map(id => `<a href="/api/audits/${a.id}/eigene/datei/${id}" target="_blank" title="In voller Größe öffnen"><img src="/api/audits/${a.id}/eigene/datei/${id}" alt="Screenshot"></a>`).join("")}</div>` : ""}</div>
        <div class="at-akt">${aktionen("befund", b)}</div></div></div>`;
  const frageHtml = f => `<li class="at-frage ${f.status !== "offen" ? "erledigt" : ""}" data-fid="${f._id}">
      <span class="at-text" data-atedit="${f._id}" title="Klicken zum Bearbeiten">${esc(f.frage)}</span>
      ${f.quelle === "recherche" ? `<span class="badge info" title="${esc(f.hinweis || "")}">🔎 Recherche</span>` : ""}${f.quelle === "eigen" ? `<span class="badge grau">eigene</span>` : ""}${f.quelle === "aenderung" ? `<span class="badge info" title="${esc(f.hinweis || "")}">§ Änderung seit ${esc(f.jahr)}</span>` : ""}
      ${f.bezug ? `<span class="muted klein">${esc(f.bezug)}</span>` : ""}
      ${f.hinweis && (f.quelle === "recherche" || f.quelle === "aenderung") ? `<div class="klein muted">${esc(f.hinweis)}</div>` : ""}
      <span class="at-akt">${aktionen("frage", f)}</span></li>`;
  // Schlagwortsuche (Ben, 16.12.2026): alle Wörter müssen vorkommen, Groß-/Kleinschreibung egal
  const worte = String(F.suche || "").toLowerCase().split(/\s+/).filter(Boolean);
  const passt = x => !worte.length || worte.every(w => [x.titel, x.beschreibung, x.zitat, x.frage, x.bezug, x.hinweis, x.normbezug, x.einstufung, x.notiz,
    x.dokument_name, x.ort, AT_ART[x.art], sessText(x.session), x.zu_validieren ? "zu validieren " + x.zu_validieren.dokument_name : ""].filter(Boolean).join(" ").toLowerCase().includes(w));
  const sichtbar = x => (F.erledigte || x.status === "offen") && passt(x);
  const sessBlock = (sid, kopf, meta) => {
    // Kategorie-Filter (Klick auf die Kacheln): nur Fragen oder nur Befunde einer Art, Sessions ohne Treffer entfallen
    // ohne Filter alle Befunde (offene Prüfpunkte, Inkonsistenzen, mögliche Feststellungen) – Ben, 16.12.2026
    const fr = !F.kat || F.kat === "fragen" ? fragen.filter(f => f.session === sid && sichtbar(f)) : [];
    const rang = { offen: 0, inkonsistenz: 1, feststellung: 2 };
    const op = F.kat === "fragen" ? [] : befunde.filter(b => (!F.kat || b.art === F.kat) && b.session === sid && sichtbar(b))
      .sort((x, y) => (rang[x.art] ?? 3) - (rang[y.art] ?? 3));
    const alle = fragen.filter(f => f.session === sid);
    if ((sid === "allgemein" || istAbschluss(sid) || F.kat || worte.length) && !fr.length && !op.length) return "";
    return `<div class="card at-session" data-atsess="${esc(sid)}"><div class="row" style="align-items:baseline"><h3 style="margin:0">${kopf}</h3><span class="spacer"></span>
        <span class="muted klein">${alle.filter(f => f.status !== "offen").length}/${alle.length} besprochen</span>
        ${sid !== "allgemein" && !istAbschluss(sid) ? `<button type="button" class="mini sekundaer" data-atneu="${sid}" title="Fragen dieser Session neu erstellen (abgehakte, eigene und bearbeitete bleiben)">↻</button>` : ""}</div>
      ${meta || ""}
      ${op.map(b => befundHtml(b, true)).join("")}
      ${fr.length ? `<ol class="at-fragen">${fr.map(frageHtml).join("")}</ol>` : ""}
      ${!F.kat || F.kat === "fragen" ? `<div class="row" style="gap:6px"><input class="klein" data-ateigen="${sid}" placeholder="Eigene Frage ergänzen und Enter drücken"></div>` : ""}</div>`;
  };
  const zaehl = (l, art) => l.filter(x => !art || x.art === art);
  const offenN = l => l.filter(x => x.status === "offen").length;
  const rech = D.recherche;
  const orgDoks = D.dokumente.filter(d => d.phase !== "vorheriges");   // Unterlagen früherer Audits stehen unter „Vorherige Audits“
  const doks = orgDoks.map(d => `<li><a href="/api/audits/${a.id}/audittrail/dokumente/${d._id}/datei" target="_blank">${esc(d.name)}</a>
      <span class="badge grau">${d.phase === "audit" ? "während des Audits" : "vorab"}</span>
      ${d.status === "geprueft" ? `<span class="badge ok" title="${esc(d.geprueft_am || "")}">geprüft · ${d.befunde || 0} Befund(e)</span>` : `<span class="badge warn">noch nicht geprüft</span>`}
      <button type="button" class="mini" data-atpruef="${d._id}">${d.status === "geprueft" ? "Erneut prüfen" : "Prüfen"}</button>
      <button type="button" class="mini sekundaer" data-attext="${d._id}">Ansehen</button>
      <button type="button" class="mini at-weg" data-atdokweg="${d._id}" title="Dokument entfernen (wiederherstellbar)">🗑</button></li>`).join("");
  const gruppe = art => {
    const l = befunde.filter(b => b.art === art && sichtbar(b));
    return `<h3>${{ offen: "Offene Prüfpunkte", inkonsistenz: "Inkonsistenzen", feststellung: "Mögliche Feststellungen" }[art]} <span class="badge ${offenN(zaehl(befunde, art)) ? "warn" : "grau"}">${offenN(zaehl(befunde, art))} offen</span></h3>
      ${l.length ? l.map(b => befundHtml(b, false)).join("") : `<p class="muted klein">Keine.</p>`}`;
  };
  t.innerHTML = `
  <div class="at-layout ${F.max ? "at-dash-max" : ""}">
    <div class="at-trail">
      <div class="card"><div class="row" style="gap:8px;flex-wrap:wrap">
        <button type="button" id="at-erstellen">✨ Audittrail ${fragen.length ? "neu erstellen" : "erstellen"}</button>
        <button type="button" class="sekundaer" id="at-recherche">🔎 Recherche zum Unternehmen</button>
        <span class="spacer"></span>
        ${hatS1 ? `<span class="row" style="gap:4px">${[["s1", "Stufe 1"], ["s2", "Stufe 2"], ["alle", "Alle"]].map(([k, l]) => `<button type="button" class="mini ${F.stufe === k ? "" : "sekundaer"}" data-atstufe="${k}">${l}</button>`).join("")}</span>` : ""}
        <label class="klein row" style="gap:4px;margin:0"><input type="checkbox" id="at-meine" ${F.meine ? "checked" : ""}> nur meine Sessions</label>
        ${alleSessionsHaken("at-alle")}${atAusgeblendet ? `<span class="muted klein">(${atAusgeblendet} abgelaufene ausgeblendet)</span>` : ""}
        <label class="klein row" style="gap:4px;margin:0"><input type="checkbox" id="at-erl" ${F.erledigte ? "" : "checked"} title="Blendet abgehakte (auch mit einem Prüfpunkt geschlossene) und in Feststellungen umgewandelte Einträge aus – in Trail und Dashboard"> Abgeschlossene und Feststellungen ausblenden</label></div>
        <p class="muted klein" style="margin:8px 0 0">Fragen: ${kiTxt("audittrail_fragen")} · Recherche: ${kiTxt("audittrail_recherche")}${D.ki.audittrail_recherche && D.ki.audittrail_recherche.anbieter === "claude" && D.internet ? " mit Internet" : " ohne Internet"} · Dokumente: ${kiTxt("audittrail_dokumente")} (Auswahl auf der Seite „Prompts“). Etwa eine Frage je ${6} Minuten Sessiondauer. Abgehakte, eigene und bearbeitete Fragen bleiben beim Neuerstellen erhalten.</p></div>
      ${!D.sessions.length ? `<div class="hinweis">Im Auditplan gibt es noch keine fachlichen Sessions mit Auditor. Bitte zuerst die Auditplanung füllen.</div>` : ""}
      ${worte.length && !F.kat ? `<div class="hinweis klein at-filter">Suche „${esc(F.suche)}“: ${befunde.filter(sichtbar).length} Befund(e), ${fragen.filter(sichtbar).length} Frage(n). <a href="#" id="at-suche-weg">Suche löschen</a></div>` : ""}
      ${F.kat ? `<div class="hinweis klein at-filter">Gefiltert: nur ${{ fragen: "Fragen", offen: "offene Prüfpunkte", inkonsistenz: "Inkonsistenzen", feststellung: "mögliche Feststellungen" }[F.kat]}${F.erledigte ? "" : " (ohne besprochene)"}. <a href="#" data-atkat="">Alle zeigen</a></div>` : ""}
      ${sessBlock("allgemein", "Allgemein / ohne Session")}
      ${sicht.map(s => sessBlock(s.id, `${esc(s.nr)} · ${esc(s.thema || "–")}`,
        `<div class="muted klein">${esc(s.datum ? s.datum.split("-").reverse().join(".") : "")} ${esc(s.zeit || "")} · ${s.dauer || "?"} min · ${(s.kuerzel || []).map(esc).join(", ")}${s.partner ? " · " + esc(s.partner) : ""}${s.norm ? `<br>${esc(s.norm)}` : ""}${s.abschluss ? `<br>Offene Punkte, für die keine passende Session mehr kommt.` : ""}</div>`)).join("")}
    </div>
    <aside class="at-dash card" id="at-dash">
      <div class="row"><h2 style="margin:0">Dashboard</h2><span class="spacer"></span>
        <button type="button" class="mini sekundaer" id="at-max" title="${F.max ? "Verkleinern" : "Maximieren"}">${F.max ? "⤡ Verkleinern" : "⤢ Maximieren"}</button></div>
      <div class="at-kpi ${F.kat ? "gefiltert" : ""}">
        <div data-atkat="fragen" class="${F.kat === "fragen" ? "aktiv" : ""}" title="Nur Fragen zeigen"><b>${fragen.filter(f => f.status !== "offen").length}/${fragen.length}</b><span>Fragen besprochen</span></div>
        <div data-atkat="offen" class="${offenN(zaehl(befunde, "offen")) ? "warn" : ""} ${F.kat === "offen" ? "aktiv" : ""}" title="Nur offene Prüfpunkte zeigen"><b>${offenN(zaehl(befunde, "offen"))}</b><span>offene Prüfpunkte</span></div>
        <div data-atkat="inkonsistenz" class="${offenN(zaehl(befunde, "inkonsistenz")) ? "warn" : ""} ${F.kat === "inkonsistenz" ? "aktiv" : ""}" title="Nur Inkonsistenzen zeigen"><b>${offenN(zaehl(befunde, "inkonsistenz"))}</b><span>Inkonsistenzen</span></div>
        <div data-atkat="feststellung" class="${offenN(zaehl(befunde, "feststellung")) ? "err" : ""} ${F.kat === "feststellung" ? "aktiv" : ""}" title="Nur mögliche Feststellungen zeigen"><b>${offenN(zaehl(befunde, "feststellung"))}</b><span>mögliche Feststellungen</span></div></div>
      <div class="row at-suche"><input type="search" id="at-suche" placeholder="🔍 Schlagwortsuche in offenen Punkten, Befunden und Fragen" value="${esc(F.suche || "")}">
        ${worte.length ? `<span class="klein muted">${befunde.filter(sichtbar).length} Befund(e), ${fragen.filter(sichtbar).length} Frage(n)</span>` : ""}</div>
      ${F.kat ? `<div class="row klein at-filter">Filter: <b>${{ fragen: "Fragen", offen: "Offene Prüfpunkte", inkonsistenz: "Inkonsistenzen", feststellung: "Mögliche Feststellungen" }[F.kat]}</b> (links im Trail und hier)<span class="spacer"></span><button type="button" class="mini sekundaer" data-atkat="">✕ Alle zeigen</button></div>` : `<p class="muted klein" style="margin:0 0 6px">Klick auf eine Kachel filtert Trail und Dashboard nach dieser Kategorie.</p>`}
      <h3>Dokumente der Organisation</h3>
      <div class="row klein" style="gap:8px">Ablage für: <label class="row" style="gap:3px;margin:0"><input type="radio" name="at-phase" value="vorab" ${(F.phase || "vorab") === "vorab" ? "checked" : ""}> vor dem Audit</label>
        <label class="row" style="gap:3px;margin:0"><input type="radio" name="at-phase" value="audit" ${F.phase === "audit" ? "checked" : ""}> während des Audits</label></div>
      <div class="dropzone" tabindex="0" id="at-zone"><input type="file" multiple hidden accept=".pdf,.docx,.xlsx,.txt,.md,.csv,.rtf,.odt,.pages,.doc,.html,.htm">
        <span class="dz-text">Dokumente (PDF, Word, Excel …) hierher ziehen oder klicken – sie werden auf Feststellungen, Inkonsistenzen und offene Prüfpunkte geprüft, jeweils mit Fundstelle.</span></div>
      ${orgDoks.length ? `<div class="row" style="gap:6px;margin-top:8px"><button type="button" class="mini" id="at-alle-pruefen">Alle Dokumente prüfen</button>
        <button type="button" class="mini sekundaer" id="at-alle-validieren" title="Fundstellen und Zitate erneut gegen die Dokumente prüfen, doppelte Befunde (auch über Dokumente hinweg) zusammenführen">✓ Alle validieren</button></div>` : ""}
      <ul class="at-doks">${doks || `<li class="muted klein">Noch keine Dokumente.</li>`}</ul>
      ${typeof vjHtml === "function" ? vjHtml(D) : ""}
      ${rech ? `<details class="at-rech"><summary><b>🔎 Recherche</b> <span class="muted klein">(${esc(rech.am || "")}, ${rech.modus === "claude" ? "Claude" : "lokale KI"}${rech.internet ? ", mit Internet" : ", ohne Internet"}) – ${(rech.anlaesse || []).length} Anlass/Anlässe</span></summary>
        <p class="klein">${esc(rech.profil || "")}</p>
        <ul class="klein">${(rech.anlaesse || []).map(x => `<li><b>${esc(x.thema)}</b>: ${esc(x.sachverhalt)}${x.quelle ? ` <span class="muted">(${esc(x.quelle)})</span>` : ""} → ${esc(sessText(x.session))}</li>`).join("")}</ul></details>` : ""}
      ${["offen", "inkonsistenz", "feststellung"].filter(k => !F.kat || F.kat === k).map(gruppe).join("")}
    </aside>
  </div>`;
  // Bedienung
  const put = async (art, id, daten) => { try { await api("PUT", `/api/audits/${a.id}/audittrail/${art}/${id}`, daten); } catch (e) { toast(e.message, true); } };
  // Ben (16.12.2026): Screenshot zum Prüfpunkt – aufnehmen, Bild ablegen oder einfügen (wie in „Meine Notizen“)
  const atBildAblegen = async (id, files) => {
    const bilder = [...files].filter(f => /^image\//.test(f.type) || /\.(png|jpe?g|gif|webp|heic)$/i.test(f.name || ""));
    if (!bilder.length) return false;
    try {
      const r = await api("POST", `/api/audits/${a.id}/audittrail/befund/${id}/screenshot`, { dateien: await dateienAlsBase64(bilder) });
      toast(r.neu && r.neu.length ? "Screenshot zum Prüfpunkt abgelegt." : "Dieser Screenshot ist schon abgelegt."); neu();
    } catch (e) { toast(e.message, true, 8000); }
    return true;
  };
  $$("[data-atzvweg]", t).forEach(l => l.onclick = async e => {
    e.preventDefault();
    try { await api("POST", `/api/audits/${a.id}/audittrail/befund/${l.dataset.atzvweg}/zv-verwerfen`, {}); neu(); } catch (er) { toast(er.message, true); }
  });
  $$("[data-atsc]", t).forEach(b_ => b_.onclick = async () => {
    b_.disabled = true; b_.textContent = "…";
    try {
      const r = await api("POST", `/api/audits/${a.id}/audittrail/befund/${b_.dataset.atsc}/screenshot`, {});
      if (r.abgebrochen) toast(r.hinweis, false, 9000); else { toast("Screenshot zum Prüfpunkt abgelegt."); return neu(); }
    } catch (e) { toast(e.message, true, 8000); }
    b_.disabled = false; b_.textContent = "📷";
  });
  $$("[data-atbild]", t).forEach(z => {
    z.ondragover = e => { e.preventDefault(); z.classList.add("ziel"); };
    z.ondragleave = () => z.classList.remove("ziel");
    z.ondrop = e => { e.preventDefault(); z.classList.remove("ziel"); atBildAblegen(z.dataset.atbild, e.dataTransfer.files); };
  });
  $$("[data-atnotiz]", t).forEach(ta => ta.addEventListener("paste", async e => {
    const files = [...(e.clipboardData || {}).items || []].filter(i => i.kind === "file").map(i => i.getAsFile()).filter(Boolean);
    if (files.length && files.some(f => /^image\//.test(f.type))) { e.preventDefault(); await atBildAblegen(ta.dataset.atnotiz, files); }
  }));
  // Ben (16.12.2026): Vermerk zur Abarbeitung je Prüfpunkt, gespeichert beim Verlassen des Felds
  $$("[data-atnotiz]", t).forEach(ta => {
    const hoch = () => { ta.style.height = "auto"; ta.style.height = ta.scrollHeight + 2 + "px"; };
    if (ta.value) hoch();
    ta.oninput = hoch;
    ta.onchange = async () => {
      const b = befunde.find(x => String(x._id) === ta.dataset.atnotiz);
      await put("befund", ta.dataset.atnotiz, { notiz: ta.value });
      if (b) b.notiz = ta.value;
      $$(`[data-atnotiz="${ta.dataset.atnotiz}"]`, t).forEach(x => { if (x !== ta) { x.value = ta.value; } });
      toast("Vermerk gespeichert.");
    };
  });
  $$("[data-athaken]", t).forEach(cb => cb.onclick = async () => {
    const [art, id] = cb.dataset.athaken.split(","), zu = cb.dataset.an !== "1";
    try {
      const r = await api("PUT", `/api/audits/${a.id}/audittrail/${art}/${id}`, { status: zu ? "besprochen" : "offen" });
      if (r && r.mitgeschlossen) toast(`${r.mitgeschlossen} zugehörige(r) Befund(e) ${zu ? "mit geschlossen" : "wieder geöffnet"}.`);
    } catch (e) { toast(e.message, true); }
    neu();
  });
  $$("[data-atweg]", t).forEach(b => b.onclick = async () => { const [art, id] = b.dataset.atweg.split(","); await put(art, id, { status: "geloescht" }); toast("Gelöscht."); neu(); });
  $$("[data-atfs]", t).forEach(b => b.onclick = () => {
    const [art, id] = b.dataset.atfs.split(",");
    const x = (art === "frage" ? fragen : befunde).find(y => String(y._id) === id);
    atFeststellungDialog(art, x, D, neu);
  });
  $$("[data-atedit]", t).forEach(sp => sp.onclick = () => {
    const f = fragen.find(y => String(y._id) === sp.dataset.atedit);
    const inp = document.createElement("textarea"); inp.value = f.frage; inp.rows = 2; inp.className = "klein"; inp.style.width = "100%";
    sp.replaceWith(inp); inp.focus();
    inp.onblur = async () => { if (inp.value.trim() && inp.value.trim() !== f.frage) await put("frage", f._id, { frage: inp.value.trim() }); neu(); };
    inp.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); inp.blur(); } if (e.key === "Escape") neu(); };
  });
  $$("[data-ateigen]", t).forEach(inp => inp.onkeydown = async e => {
    if (e.key !== "Enter" || !inp.value.trim()) return;
    if (await tryApi("POST", `/api/audits/${a.id}/audittrail/fragen`, { session: inp.dataset.ateigen, frage: inp.value.trim() })) neu();
  });
  $$("[data-atstufe]", t).forEach(b => b.onclick = () => { F.stufe = b.dataset.atstufe; neu(); });
  alleSessionsBinden(t, "at-alle", neu);
  $("#at-meine", t).onchange = e => { F.meine = e.target.checked; neu(); };
  $("#at-erl", t).onchange = e => { F.erledigte = !e.target.checked; localStorage.setItem("atErledigteZeigen", F.erledigte ? "1" : "0"); neu(); };
  $("#at-max", t).onclick = () => { F.max = !F.max; neu(); };
  const such = $("#at-suche", t);
  let suchTimer;
  such.oninput = () => {
    clearTimeout(suchTimer);
    suchTimer = setTimeout(async () => {
      const pos = such.selectionStart; F.suche = such.value; await neu();
      const n = $("#at-suche", t); if (n) { n.focus(); n.setSelectionRange(pos, pos); }
    }, 250);
  };
  if ($("#at-suche-weg", t)) $("#at-suche-weg", t).onclick = e => { e.preventDefault(); F.suche = ""; neu(); };
  $$("[data-atkat]", t).forEach(k => k.onclick = e => { e.preventDefault(); const w = k.dataset.atkat; F.kat = w && F.kat !== w ? w : ""; neu(); });
  $$("input[name=at-phase]", t).forEach(r => r.onchange = () => { F.phase = r.value; });
  const lauf = async (btn, fn) => { btn.disabled = true; const alt = btn.textContent; btn.textContent = "läuft …"; try { await fn(); } catch (e) { toast(e.message, true, 10000); } finally { btn.disabled = false; btn.textContent = alt; } neu(); };
  $("#at-erstellen", t).onclick = e => lauf(e.target, async () => {
    const r = await apiJob("POST", `/api/audits/${a.id}/audittrail/erstellen`, {}, "Audittrail erstellen", `at-${a.id}`);
    toast(`${r.fragen} Fragen für ${r.sessions} Sessions erstellt (${r.modus === "claude" ? "Claude" : r.modus === "lokal" ? "lokale KI" : "ohne KI"}). ${(r.hinweise || []).join(" ")}`, false, 10000);
  });
  $("#at-recherche", t).onclick = e => lauf(e.target, async () => {
    const r = await apiJob("POST", `/api/audits/${a.id}/audittrail/recherche`, {}, "Recherche zum Unternehmen", `atr-${a.id}`);
    toast(`Recherche fertig: ${r.anlaesse} Anlass/Anlässe${r.internet ? "" : " (ohne Internet – für eine echte Recherche auf der Seite „Prompts“ Claude mit 🌐 wählen)"}.`, false, 9000);
  });
  $$("[data-atneu]", t).forEach(b => b.onclick = () => lauf(b, async () => {
    const r = await apiJob("POST", `/api/audits/${a.id}/audittrail/erstellen`, { sessions: [b.dataset.atneu], recherche: false }, "Audittrail: Session neu", `at-${a.id}`);
    toast(`${r.fragen} Fragen neu erstellt.`);
  }));
  $$("[data-atpruef]", t).forEach(b => b.onclick = () => lauf(b, async () => {
    const r = await apiJob("POST", `/api/audits/${a.id}/audittrail/dokumente/${b.dataset.atpruef}/pruefen`, {}, "Dokument prüfen", `atd-${b.dataset.atpruef}`);
    toast(`${r.befunde} Befund(e) gefunden (${r.modus === "claude" ? "Claude" : r.modus === "lokal" ? "lokale KI" : "Stichwortsuche ohne KI"}).`, false, 7000);
  }));
  if ($("#at-alle-pruefen", t)) $("#at-alle-pruefen", t).onclick = e => lauf(e.target, async () => {
    const r = await apiJob("POST", `/api/audits/${a.id}/audittrail/alle-pruefen`, {}, "Audittrail: alle Dokumente prüfen", `atda-${a.id}`);
    toast(`${r.dokumente} Dokument(e) geprüft, ${r.befunde} Befund(e)${r.zu_validieren ? `, ${r.zu_validieren} ältere(r) Punkt(e) laut neuerem Bericht umgesetzt (zu validieren)` : ""}.${r.fehler.length ? " Nicht geprüft: " + r.fehler.join("; ") : ""}`, !!r.fehler.length, 9000);
  });
  if ($("#at-alle-validieren", t)) $("#at-alle-validieren", t).onclick = e => lauf(e.target, async () => {
    const r = await apiJob("POST", `/api/audits/${a.id}/audittrail/alle-validieren`, {}, "Audittrail: alle validieren", `atv-${a.id}`);
    toast(`${r.geprueft} Befund(e) validiert: ${r.doppelt} doppelte zusammengeführt, ${r.umgehaengt || 0} anhand des Normbezugs einer anderen Session zugeordnet, ${r.nicht_belegt} Zitat(e) nicht wörtlich im Dokument gefunden${r.zu_validieren ? `, ${r.zu_validieren} ältere(r) Punkt(e) laut neuerem Bericht umgesetzt (zu validieren)` : ""}.`, false, 9000);
  });
  $$("[data-atdokweg]", t).forEach(b => b.onclick = async () => {
    if (!confirm("Dokument aus dem Audittrail entfernen? Die Datei wird in den Ordner „entfernt“ verschoben (wiederherstellbar); offene Befunde dieses Dokuments entfallen.")) return;
    if (await tryApi("DELETE", `/api/audits/${a.id}/audittrail/dokumente/${b.dataset.atdokweg}`)) neu();
  });
  $$("[data-attext]", t).forEach(b => b.onclick = () => { const d = D.dokumente.find(x => String(x._id) === b.dataset.attext); atDokument(d, null, null); });
  $$("[data-atsprung]", t).forEach(l => l.onclick = e => {
    e.preventDefault();
    const [id, nr, seite] = l.dataset.atsprung.split(",");
    atDokument(D.dokumente.find(x => String(x._id) === id) || { _id: id, name: "" }, +nr, seite ? +seite : null);
  });
  if (typeof vjBinden === "function") vjBinden(t, D, neu);
  ablageEinrichten($("#at-zone", t), async files => {
    const zone = $("#at-zone", t); zone.classList.add("laeuft");
    let r;
    try { r = await api("POST", `/api/audits/${a.id}/audittrail/dokumente`, { phase: F.phase || "vorab", dateien: await dateienAlsBase64(files) }); }
    catch (e) { toast(e.message, true); zone.classList.remove("laeuft"); return; }
    if (r.abgelehnt.length) toast(`Nicht unterstützt: ${r.abgelehnt.join(", ")}`, true, 7000);
    if ((r.doppelt || []).length) toast(`Schon abgelegt (gleiche Datei), nicht noch einmal geprüft: ${r.doppelt.join(", ")}`, true, 8000);
    neu();
    for (const id of r.neu) {   // gleich prüfen
      try { const p = await apiJob("POST", `/api/audits/${a.id}/audittrail/dokumente/${id}/pruefen`, {}, "Dokument prüfen", `atd-${id}`); toast(`${p.befunde} Befund(e) gefunden.`); }
      catch (e) { toast(e.message, true, 10000); }
      neu();
    }
  });
}

// Dokument an der Fundstelle öffnen: Textansicht (alle Formate) mit markierter Stelle, bei PDF auch die Seite mit Markierung
async function atDokument(d, nr, seite) {
  const a = S.audit;
  const dlg = $("#modal"), form = $("#modal-form");
  let st;
  try { st = (await api("GET", `/api/audits/${a.id}/audittrail/dokumente/${d._id}/text`)).stellen; } catch (e) { return toast(e.message, true); }
  const pdf = /\.pdf$/i.test(d.name || "") || st.some(s => s.seite);
  let ansicht = pdf && seite ? "seite" : "text", akt = seite || (st[0] && st[0].seite) || 1;
  const maxSeite = Math.max(1, ...st.map(s => s.seite || 1));
  let zoom = +localStorage.atZoom || 1, lupe = !!localStorage.atLupe, lupeStark = 2.5;
  const zeichnen = () => {
    form.innerHTML = `<div class="at-viewer"><div class="row"><h2 style="margin:0">${esc(d.name)}</h2><span class="spacer"></span>
      ${pdf ? `<button type="button" class="mini ${ansicht === "text" ? "" : "sekundaer"}" data-av="text">Text</button><button type="button" class="mini ${ansicht === "seite" ? "" : "sekundaer"}" data-av="seite">Seite</button>` : ""}
      <a class="btn mini sekundaer" href="/api/audits/${a.id}/audittrail/dokumente/${d._id}/datei${pdf ? "#page=" + akt : ""}" target="_blank">Original öffnen</a>
      <button value="zu" class="mini">Schließen</button></div>
      ${ansicht === "seite" ? `<div class="row" style="margin:6px 0;gap:6px"><button type="button" class="mini sekundaer" data-as="-1" ${akt <= 1 ? "disabled" : ""}>◀</button>
          <span class="klein">Seite ${akt} von ${maxSeite}</span><button type="button" class="mini sekundaer" data-as="1" ${akt >= maxSeite ? "disabled" : ""}>▶</button>
          <span class="spacer"></span>
          <button type="button" class="mini sekundaer" data-az="-1" title="Verkleinern (⌘ + Mausrad)">−</button>
          <button type="button" class="mini sekundaer" data-az="0" title="An die Fensterbreite anpassen">${zoom === 1 ? "Breite" : Math.round(zoom * 100) + " %"}</button>
          <button type="button" class="mini sekundaer" data-az="1" title="Vergrößern (⌘ + Mausrad)">+</button>
          <button type="button" class="mini ${lupe ? "" : "sekundaer"}" data-alupe title="Lupe: vergrößert die Stelle unter dem Mauszeiger (⌥ + Mausrad ändert die Stärke)">🔍 Lupe</button></div>
        <div class="at-seite"><div class="at-lupe" hidden></div><img style="${zoom === 1 ? "" : `width:${zoom * 100}%;max-width:none`}" src="/api/audits/${a.id}/audittrail/dokumente/${d._id}/seite/${akt}${nr && (st.find(s => s.nr === nr) || {}).seite === akt ? "?nr=" + nr : ""}" alt="Seite ${akt}"></div>`
      : `<div class="at-text-ansicht">${st.map(s => `<p id="at-st-${s.nr}" class="${s.nr === nr ? "treffer" : ""}"><span class="muted klein">${esc(s.ort)}</span> ${esc(s.text)}</p>`).join("")}</div>`}</div>`;
    $$("[data-av]", form).forEach(b => b.onclick = () => { ansicht = b.dataset.av; zeichnen(); });
    $$("[data-as]", form).forEach(b => b.onclick = () => { akt += +b.dataset.as; zeichnen(); });
    // Ben (16.12.2026): Seite vergrößern – Zoom-Knöpfe, ⌘/Strg + Mausrad und eine Lupe unter dem Mauszeiger
    const box = $(".at-seite", form), img = box && $("img", box), lp = box && $(".at-lupe", box);
    const zoomen = z => {
      const alt = zoom; zoom = Math.min(5, Math.max(1, Math.round(z * 4) / 4));
      if (zoom === alt) return;
      const mx = (box.scrollLeft + box.clientWidth / 2) / box.scrollWidth, my = (box.scrollTop + box.clientHeight / 2) / box.scrollHeight;
      localStorage.atZoom = zoom; zeichnen();
      const nb = $(".at-seite", form);
      const nachLaden = () => { nb.scrollLeft = mx * nb.scrollWidth - nb.clientWidth / 2; nb.scrollTop = my * nb.scrollHeight - nb.clientHeight / 2; };
      const ni = $("img", nb); if (ni.complete) nachLaden(); else ni.onload = nachLaden;
    };
    $$("[data-az]", form).forEach(b => b.onclick = () => zoomen(+b.dataset.az === 0 ? 1 : zoom + (+b.dataset.az) * 0.5));
    $$("[data-alupe]", form).forEach(b => b.onclick = () => { lupe = !lupe; localStorage.atLupe = lupe ? "1" : ""; zeichnen(); });
    if (box) {
      box.onwheel = e => {
        if (e.ctrlKey || e.metaKey) { e.preventDefault(); zoomen(zoom * (e.deltaY < 0 ? 1.25 : 0.8)); }
        else if (lupe && e.altKey && !lp.hidden) { e.preventDefault(); lupeStark = Math.min(6, Math.max(1.5, lupeStark + (e.deltaY < 0 ? 0.5 : -0.5))); zeigen(e); }
      };
      const zeigen = e => {
        const r = img.getBoundingClientRect();
        const x = e.clientX - r.left, y = e.clientY - r.top;
        if (!lupe || x < 0 || y < 0 || x > r.width || y > r.height) { lp.hidden = true; return; }
        const br = box.getBoundingClientRect(), g = 260;
        lp.hidden = false;
        lp.style.cssText = `width:${g}px;height:${g}px;left:${e.clientX - br.left + box.scrollLeft - g / 2}px;top:${e.clientY - br.top + box.scrollTop - g / 2}px;`
          + `background-image:url("${img.src}");background-size:${r.width * lupeStark}px ${r.height * lupeStark}px;`
          + `background-position:${-(x * lupeStark - g / 2)}px ${-(y * lupeStark - g / 2)}px`;
      };
      box.onmousemove = zeigen;
      box.onmouseleave = () => { lp.hidden = true; };
    }
    if (ansicht === "text" && nr) { const p = $(`#at-st-${nr}`, form); if (p) setTimeout(() => p.scrollIntoView({ block: "center" }), 30); }
  };
  zeichnen();
  dlg.returnValue = ""; dlg.onclose = null;
  if (!dlg.open) dlg.showModal();
}

function atFeststellungDialog(art, x, D, fertig) {
  const a = S.audit;
  const dlg = $("#modal"), form = $("#modal-form");
  const einst = D.einstufungen || [];
  const vor = x.einstufung || einst.find(e => /verbesser/i.test(e)) || einst[0] || "";
  // Ben (16.12.2026): Objektiver Nachweis gleich mit der Fundstelle (Dokument, Seite/Absatz, weitere Fundstellen)
  const nw = art === "befund" && x.dokument_name ? `Eingesehen: ${x.dokument_name}${x.ort ? ", " + x.ort : ""}` : "";
  const sv = art === "befund" ? [x.beschreibung || x.titel, x.zitat ? `Im Dokument „${x.dokument_name}“ (${x.ort}): „${x.zitat}“` : ""].filter(Boolean).join("\n") : x.frage;
  form.innerHTML = `<h2 style="margin-top:0">In eine Feststellung umwandeln</h2>
    <label>Einstufung<select id="atf-e">${einst.map(e => `<option ${e === vor ? "selected" : ""}>${esc(e)}</option>`).join("")}</select></label>
    <label>Sachverhalt<textarea id="atf-sv" rows="6">${esc(sv)}</textarea></label>
    <label>Normbezug<input id="atf-nb" value="${esc(x.normbezug || x.bezug || "")}"></label>
    <label>Objektiver Nachweis <span class="muted klein">(vorbelegt mit der Fundstelle, änderbar)</span><input id="atf-nw" value="${esc(nw)}"></label>
    <div class="row"><span class="spacer"></span><button value="abbrechen" class="sekundaer" formnovalidate>Abbrechen</button><button value="ok">Als Feststellung übernehmen</button></div>`;
  dlg.returnValue = "";
  dlg.onclose = async () => {
    if (dlg.returnValue !== "ok") return;
    const daten = { einstufung: $("#atf-e", form).value, sachverhalt: $("#atf-sv", form).value.trim(), normbezug: $("#atf-nb", form).value.trim(), nachweis: $("#atf-nw", form).value.trim() };
    try { await apiJob("POST", `/api/audits/${a.id}/audittrail/${art}/${x._id}/feststellung`, daten, "In Feststellung umwandeln (KI formuliert)", `atfs-${x._id}`); toast("Als Feststellung übernommen (Reiter Feststellungen): eigener Text und KI-Fassung."); planSync(); fertig(); }
    catch (e) { toast(e.message, true, 8000); }
  };
  dlg.showModal();
}

/* ================================================================ DQS: Managementsystem und seine Prozesse (Ben, 15.12.2026) */
async function tabMsProzesse(t) {
  const a = S.audit;
  let D;
  try { D = await api("GET", `/api/audits/${a.id}/dqs-prozesse`); } catch (e) { t.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  const neu = () => tabMsProzesse(t);
  const HK = [["iso27001", "ISO/IEC 27001:2022"], ["1a", "§ 11 Abs. 1a EnWG (IT-Sicherheitskatalog 08/2015)"], ["1b", "§ 11 Abs. 1b EnWG (IT-Sicherheitskatalog 12/2018)"]];
  const sikat = D.haken["1a"] || D.haken["1b"];
  const fehl = D.fehlend || {};
  const abd = (k, l) => D.abdeckung[k] ? `<span class="badge ${(fehl[k] || []).length ? "err" : "ok"}" title="${esc((fehl[k] || []).join(", "))}">${l}: ${D.abdeckung[k] - (fehl[k] || []).length}/${D.abdeckung[k]}</span>` : "";
  const herkunft = { datei: "", themen: "aus Themenliste", modell: "DQS-Prozessmodell", ergaenzt: "ergänzt (Themenliste)", weitere: "ergänzt", eigen: "eigener" };
  t.innerHTML = `
  <div class="card"><h2 style="margin-top:0">Managementsystem und seine Prozesse</h2>
    <div class="row" style="gap:18px;flex-wrap:wrap">${HK.map(([k, l]) => `<label class="row" style="gap:5px;margin:0"><input type="checkbox" data-mph="${k}" ${D.haken[k] ? "checked" : ""}> ${esc(l)}</label>`).join("")}</div>
    <p class="klein" style="margin-bottom:4px">Standard in der Tabelle: <b>${esc(D.standard)}</b>. Abdeckung: ${abd("iso27001", "ISO 27001 Kapitel 4–10 + Anhang A")} ${abd("iso27019", "ISO 27019")} ${abd("itsikat", "IT-Sicherheitskatalog")}${D.ergaenzt ? ` <span class="muted">· ${D.ergaenzt} Anforderung(en) über die Themenliste ergänzt</span>` : ""}</p>
    <p class="muted klein">Jeder Prozess steht nur einmal in der Tabelle. Referenz wie in der Auditplanung: 1. Zeile Controls ISO 27001:2022${sikat ? ", 2. Zeile zugehörige ISO 27019-Controls, 3. Zeile Punkte des IT-Sicherheitskatalogs" : ""} (je Zeile mit „;“ getrennt). Eine eigene Referenz überschreibt die automatische; leeren schaltet zurück.</p>
    <div class="dropzone" tabindex="0" id="mp-zone"><input type="file" multiple hidden accept=".xlsx">
      <span class="dz-text">Prozess-Tabellen (Export/Import aus dem DQS Audit-Manager, z. B. „Prozesse_…xlsx“, auch je Standard eine) hierher ziehen oder klicken – die Prozesse werden konsolidiert, die Datei im Auditordner abgelegt.</span></div>
    ${D.dateien.length ? `<p class="klein">Abgelegt: ${D.dateien.map(d => `${esc(d.datei)} (${d.prozesse} Prozesse)`).join(", ")}</p>` : `<p class="muted klein">Noch keine Prozess-Tabelle abgelegt – die Prozesse folgen dem DQS-Prozessmodell (Whitepaper „Prozessorientierung in ISO/IEC 27001:2022“: K01–K04 Managementprozesse, P01–P14 Betriebsprozesse).</p>`}
    <div class="row" style="gap:8px"><button type="button" id="mp-export">⬇ Excel für den DQS Audit-Manager im Auditordner speichern</button>
      <button type="button" class="sekundaer" id="mp-doks" title="Liest Dokumente im Audittrail, Screenshots und Notizen; Vorschau im Chat, eingetragen wird erst mit „Ausführen“">✨ Dokumente aus Dokumenten, Screenshots und Notizen übernehmen</button><span class="spacer"></span>
      <button type="button" class="sekundaer mini" id="mp-wieder">Entfernte Prozesse wiederherstellen</button></div>
    <p class="muted klein" style="margin:6px 0 0">✨ liest die Dokumente im Audittrail, Screenshots und Notizen (mit der lokalen KI einige Minuten). Die Vorschau erscheint im Chat rechts; in die Tabelle kommt sie erst mit „Ausführen“.</p></div>
  <div class="card" style="overflow:auto"><table class="tabelle klein mp-tab"><thead><tr><th>Nr.</th><th>Prozess</th><th>Neu</th><th>Referenz</th><th>Eigner/Verantwortlicher</th><th>Referenzdokumente</th><th>Relevante Anforderungen</th><th></th></tr></thead>
    <tbody>${D.prozesse.map((p, i) => `<tr data-mp="${i}"><td>${esc(p.nr)}</td><td><b>${esc(p.prozess)}</b>${p.bezeichnung_alt ? `<br><span class="klein muted" title="Bezeichnung wie im DQS Audit-Manager; bisher">${esc(p.prozess)} – ${esc(p.bezeichnung_alt)}</span>` : ""}${herkunft[p.quelle] ? `<br><span class="badge grau">${herkunft[p.quelle]}</span>` : ""}</td>
      <td><select data-mpf="neu"><option ${p.neu !== "Ja" ? "selected" : ""}>Nein</option><option ${p.neu === "Ja" ? "selected" : ""}>Ja</option></select></td>
      <td><textarea data-mpf="referenz_eigen" rows="3" class="${p.referenz_eigen ? "" : "auto"}">${esc(p.referenz_eigen || p.referenz)}</textarea></td>
      <td><textarea data-mpf="eigner" rows="2">${esc(p.eigner || "")}</textarea></td><td><textarea data-mpf="refdok" rows="2">${esc(p.refdok || "")}</textarea></td>
      <td><textarea data-mpf="anforderungen" rows="2">${esc(p.anforderungen || "")}</textarea></td>
      <td><button type="button" class="mini at-weg" data-mpweg="${i}" title="Prozess aus der Tabelle nehmen (wiederherstellbar)">🗑</button></td></tr>`).join("")}</tbody></table>
    <div class="row" style="gap:6px;margin-top:8px"><input id="mp-neu" placeholder="Neuer Prozess (Name) und Enter" style="max-width:360px"></div></div>`;
  const put = async daten => { try { await api("PUT", `/api/audits/${a.id}/dqs-prozesse`, daten); zeigeGespeichert(); return true; } catch (e) { toast(e.message, true); return false; } };
  $$("[data-mph]", t).forEach(cb => cb.onchange = async () => { const h = Object.fromEntries($$("[data-mph]", t).map(x => [x.dataset.mph, x.checked])); if (await put({ haken: h })) neu(); });
  $$("[data-mpf]", t).forEach(el => el.onchange = async () => {
    const p = D.prozesse[+el.closest("tr").dataset.mp];
    let v = el.value;
    if (el.dataset.mpf === "referenz_eigen" && !p.referenz_eigen && v.trim() === p.referenz.trim()) v = "";
    await put({ prozess: { prozess: p.prozess, [el.dataset.mpf]: v } });
    if (el.dataset.mpf === "referenz_eigen") neu();
  });
  $$("[data-mpweg]", t).forEach(b => b.onclick = async () => { if (await put({ entfernen: D.prozesse[+b.dataset.mpweg].prozess })) neu(); });
  $("#mp-doks", t).onclick = () => window.chatBefehl && window.chatBefehl("prozesse_dokumente",
    "Ich lese die Dokumente im Audittrail, die Screenshots und die Notizen und ordne die Dokumente den Prozessen zu.");
  $("#mp-wieder", t).onclick = async () => { if (await put({ wiederherstellen: true })) neu(); };
  $("#mp-neu", t).onkeydown = async e => { if (e.key === "Enter" && e.target.value.trim() && await put({ neu: e.target.value.trim() })) neu(); };
  $("#mp-export", t).onclick = async e => {
    e.target.disabled = true;
    try { const r = await api("POST", `/api/audits/${a.id}/dqs-prozesse/export`, {}); toast(`${r.datei} gespeichert (${r.prozesse} Prozesse${r.aus_vorlage ? ", in der abgelegten DQS-Datei" : ""}). ${(r.hinweise || []).join(" ")}`, false, 9000); }
    catch (err) { toast(err.message, true, 9000); } finally { e.target.disabled = false; }
  };
  ablageEinrichten($("#mp-zone", t), async files => {
    let r;
    try { r = await api("POST", `/api/audits/${a.id}/dqs-prozesse/dateien`, { dateien: await dateienAlsBase64(files) }); } catch (e) { return toast(e.message, true); }
    if (r.abgelehnt.length) toast(`Keine Prozess-Tabelle des DQS Audit-Managers: ${r.abgelehnt.join(", ")}`, true, 8000);
    if (r.neu.length) toast(`${r.neu.map(x => `${x.datei}: ${x.prozesse} Prozesse`).join("; ")} eingelesen und konsolidiert.`);
    neu();
  });
}

/* Logo der Organisation für die TNC-Zertifikatsbestellung (Ben, 15.12.2026): Datei landet im Auditordner */
async function logoAblage(el) {
  const a = S.audit;
  let L = [];
  try { L = (await api("GET", `/api/audits/${a.id}/logo`)).logos; } catch (e) { L = []; }
  const bild = n => /\.(png|jpe?g|gif|svg|webp|bmp)$/i.test(n);
  el.innerHTML = `<div class="card logo-karte"><div class="row" style="gap:12px;align-items:center;flex-wrap:wrap">
      <b>Logo der Organisation</b><span class="muted klein">für die Zertifikatsbestellung – die Datei wird unverändert im Auditordner abgelegt</span></div>
    <div class="row" style="gap:12px;align-items:stretch;flex-wrap:wrap;margin-top:8px">
      <div class="dropzone" tabindex="0" id="logo-zone" style="flex:1;margin-top:0;min-width:260px"><input type="file" multiple hidden accept=".png,.jpg,.jpeg,.gif,.svg,.pdf,.eps,.ai,.tif,.tiff,.bmp,.webp">
        <span class="dz-text">Logo (PNG, JPG, SVG, PDF, EPS …) hierher ziehen oder klicken</span></div>
      ${L.map(x => `<div class="logo-datei">${bild(x.name) ? `<img src="/api/audits/${a.id}/logo/${encodeURIComponent(x.name)}" alt="">` : `<div class="logo-symbol">📄</div>`}
        <div class="klein">${esc(x.name)}</div></div>`).join("")}</div></div>`;
  ablageEinrichten($("#logo-zone", el), async files => {
    let r;
    try { r = await api("POST", `/api/audits/${a.id}/logo`, { dateien: await dateienAlsBase64(files) }); } catch (e) { return toast(e.message, true, 8000); }
    if (r.abgelehnt.length) toast(`Kein Logo-Format: ${r.abgelehnt.join(", ")}`, true, 7000);
    if (r.neu.length) toast(`Im Auditordner abgelegt: ${r.neu.join(", ")}`);
    logoAblage(el);
  });
}
