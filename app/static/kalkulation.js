/* Reiter „Kalkulation“ (TNC, Ben 17.12.2026): ACE-Kalkulation (.xlsm) ablegen; die App zeigt, was für die
   Durchführung des Audits relevant ist, gleicht die Stammdaten ab und schlägt Standorte samt Zeiten vor. */
"use strict";

function kalkH(x) { return String(Math.round((+x || 0) * 100) / 100).replace(".", ","); }

async function tabKalkulation(t) {
  const aid = S.audit.id;
  t.innerHTML = `<div class="card"><h3 style="margin-top:0">Kalkulation (ACE-Tool)</h3>
    <div class="muted klein">Die Kalkulation von TÜV NORD CERT (.xlsm) hier ablegen. Gelesen werden nur gespeicherte Werte – Makros werden nie ausgeführt.
      Übernommen werden Kundendaten, Zertifikate, Standorte, Auditzeiten, Auditprogramm und BNetzA-Betriebsstätten; Preise, Bemerkungen und Rechentabellen bleiben außen vor. Eine neue Fassung ersetzt die bisherige Auswertung.</div>
    <div class="dropzone" id="kalk-zone" tabindex="0" role="button" aria-label="Kalkulation hierher ziehen oder auswählen">
      <div class="dz-icon">⇣</div><div class="dz-text"><b>Kalkulation hierher ziehen</b> oder klicken zum Auswählen (.xlsm, .xlsx)</div>
      <input type="file" hidden accept=".xlsm,.xlsx"></div></div>
    <div id="kalk-inhalt"><div class="leer">Wird geladen …</div></div>`;
  ablageEinrichten($("#kalk-zone", t), async files => {
    const f = files.find(x => /\.xls[mx]$/i.test(x.name)) || files[0];
    $("#kalk-inhalt").innerHTML = `<div class="hinweis">⏳ ${esc(f.name)} wird gelesen …</div>`;
    try {
      const r = await apiJob("POST", `/api/audits/${aid}/kalkulation`, { datei: (await dateienAlsBase64([f]))[0] }, "Kalkulation einlesen", `kalk-${aid}`);
      kalkZeigen(r);
    } catch (e) { toast(e.message, true, 9000); kalkLaden(); }
  });
  kalkLaden();
}

async function kalkLaden() {
  try { kalkZeigen(await api("GET", `/api/audits/${S.audit.id}/kalkulation`)); }
  catch (e) { const b = $("#kalk-inhalt"); if (b) b.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; }
}

function kalkStatus(st) {
  return st === "neu" ? `<span class="badge info">＋ neu</span>` : st === "abweichend" ? `<span class="badge warn">≠ Konflikt</span>` : `<span class="badge ok">＝ gleich</span>`;
}

/* Ben (17.12.2026): übernommen werden Kundendaten (EAC, Mitarbeiter, Zertifikatsnummern, ZE), Standorte, Auditzeiten
   des Auditjahres, Auditprogramm, Zeiten je Standort (vor Ort = Auditzeit, off-site = V/N) und BNetzA-Betriebsstätten.
   Alles wird mit den Stammdaten abgeglichen, Konflikte stehen oben. */
function kalkZeigen(r) {
  const box = $("#kalk-inhalt");
  if (!box) return;
  if (!r.kalkulation) { box.innerHTML = `<div class="leer">Noch keine Kalkulation eingelesen.</div>`; return; }
  const k = r.kalkulation, d = k.daten;
  const j = (d.jahre || []).find(x => x.jahr === r.jahr);
  const rang = { abweichend: 0, neu: 1, identisch: 2 };
  const vg = [...r.vergleich].sort((a, b) => rang[a.status] - rang[b.status]);
  const neu = vg.filter(v => v.status === "neu"), ab = vg.filter(v => v.status === "abweichend");
  const sa = r.standorte_abgleich || [];
  const stKonf = sa.filter(s => s.status === "abweichend").length, stNeu = sa.filter(s => s.status === "neu").length;
  const wert = v => v.typ === "datum" ? deDatum(v.wert) : String(v.wert);
  const tage = x => `${kalkH(x * 8)} h <span class="muted klein">(${kalkH(x)} PT)</span>`;
  const h = x => `${kalkH(x)} h`;
  box.innerHTML = `
  <div class="card"><div class="row"><b>📄 ${esc(k.datei)}</b><span class="muted klein">eingelesen ${esc(deDatum(k.gelesen_am))}${d.revision ? ` · ACE-Revision ${esc(d.revision)}` : ""}${r.jahr ? ` · Auditjahr ${r.jahr}` : ""}</span>
    <span class="spacer"></span>${ab.length + stKonf ? `<span class="badge warn">${ab.length + stKonf} Konflikt(e) mit den Stammdaten</span>` : `<span class="badge ok">keine Konflikte</span>`}</div></div>

  <div class="card"><h3 style="margin-top:0">Kundendaten, Zertifikate und Auditzeiten – Abgleich mit den Stammdaten</h3>
    <div class="muted klein">${ab.length} Konflikt(e), ${neu.length} Angabe(n) neu, ${vg.length - neu.length - ab.length} gleich.
      Übernommen werden nur leere Felder; Konflikte kommen ins Stammdatenblatt zur Auswahl, nichts wird still überschrieben.</div>
    <table class="kompakt"><thead><tr><th>Abgleich</th><th>Feld</th><th>Kalkulation</th><th>Stammdaten</th><th>Fundstelle</th></tr></thead><tbody>
    ${vg.map(v => `<tr class="${v.status === "abweichend" ? "imp-treffer" : ""}"><td>${kalkStatus(v.status)}</td>
      <td>${esc(v.label)}<div class="muted klein">${esc(v.gruppe)}</div></td><td>${esc(wert(v))}</td><td>${esc(v.typ === "datum" ? deDatum(v.aktuell) : v.aktuell) || `<span class="muted">leer</span>`}</td>
      <td class="klein muted">${esc(v.fundstelle)}</td></tr>`).join("")}</tbody></table>
    <div class="row" style="margin-top:8px"><button type="button" id="kalk-sd" ${neu.length || ab.length ? "" : "disabled"}>✓ In die Stammdaten übernehmen</button></div></div>

  ${j ? `<div class="card"><h3 style="margin-top:0">Auditzeiten ${j.jahr}</h3>
    <div class="muted klein">Vor Ort = Auditzeit, off-site = Vor- und Nachbereitung (V/N). 1 PT = 8 h. Abgleich mit „Beauftragte Auditzeit“ und „V/N“ steht oben.</div>
    <table class="kompakt"><thead><tr><th>Standard</th><th>Auditart</th><th>Auditzeit (vor Ort)</th><th>V/N (off-site)</th><th>Standorte</th></tr></thead><tbody>
    ${j.standards.map(s => `<tr><td>${esc(s.name)}</td><td>${esc(s.auditart)}</td><td>${tage(s.vor_ort_tage)}</td><td>${tage(s.off_tage)}</td><td>${s.standorte}</td></tr>`).join("")}
    ${j.gesamt.vor_ort_h !== undefined ? `<tr><th>Gesamt</th><th></th><th>${tage(j.gesamt.vor_ort_tage)}</th><th>${tage(j.gesamt.off_tage)}</th><th>${j.gesamt.standorte}</th></tr>` : ""}</tbody></table></div>` : ""}

  ${(d.programm || []).length ? `<div class="card"><h3 style="margin-top:0">Auditprogramm</h3>
    <table class="kompakt"><thead><tr><th>Standard</th>${d.programm[0].jahre.map(x => `<th>${x.jahr}</th>`).join("")}</tr></thead><tbody>
    ${d.programm.map(p => `<tr><td>${esc(p.name)}</td>${p.jahre.map(x => `<td class="${x.jahr === r.jahr ? "imp-treffer" : ""}">${esc(x.auditart)}</td>`).join("")}</tr>`).join("")}</tbody></table>
    ${(d.jahre || []).filter(x => x.gesamt.vor_ort_h).map(x => `<div class="klein muted">${x.jahr}: ${h(x.gesamt.vor_ort_h)} Auditzeit, ${h(x.gesamt.off_h)} V/N</div>`).join("")}
    <div class="muted klein">Die Auditart des Auditjahres wird oben mit „Auditart“ je Standard abgeglichen.</div></div>` : ""}

  <div class="card"><h3 style="margin-top:0">Standorte und Zeiten je Standort${r.jahr ? ` (${r.jahr})` : ""}</h3>
    <div class="muted klein">${sa.length} Standort(e) in der Kalkulation: ${stKonf} mit Konflikt, ${stNeu} nicht in der Standortliste. Vor Ort = Auditzeit, off-site = V/N.
      Die Standortliste kennt keine V/N-Zeit je Standort, die steht nur hier.</div>
    <table class="kompakt"><thead><tr><th>Abgleich</th><th>Nr.</th><th>Standort</th><th style="text-align:right">Personen</th><th>Auditzeit</th><th>V/N</th><th>je Standard (Auditzeit / V/N)</th><th>Stammdaten</th></tr></thead><tbody>
    ${sa.map(s => `<tr class="${s.status === "abweichend" ? "imp-treffer" : ""}"><td>${kalkStatus(s.status)}</td><td>${esc(s.nr)}${s.nr === "0" ? ` <span class="badge">Zentrale</span>` : ""}</td>
      <td>${esc(s.name)}<div class="muted klein">${esc(s.anschrift)}</div></td><td style="text-align:right">${s.personen}</td><td>${h(s.vor_ort_h)}</td><td>${h(s.off_h)}</td>
      <td class="klein">${s.je_standard.map(w => `${esc(w.name)}: ${h(w.vor_ort_h)} / ${h(w.off_h)}`).join("<br>")}</td>
      <td class="klein">${s.status === "neu" ? `<span class="muted">nicht in der Standortliste</span>` : esc(s.stammdaten)}
        ${s.abweichungen.map(a => `<div>≠ ${esc(a.label)}: Kalkulation <b>${esc(a.kalkulation)}</b>, Stammdaten <b>${esc(a.stammdaten) || "leer"}</b></div>`).join("")}</td></tr>`).join("")}</tbody></table>
    <div class="row" style="margin-top:8px"><button type="button" class="sekundaer" id="kalk-st">Als Vorschlag in die Standortliste …</button>
      <span class="muted klein">Öffnet das Stammdatenblatt mit dem Vorschlag (Personen und Auditzeit je Standort); übernommen wird erst nach deiner Auswahl.</span></div></div>

  ${(d.bnetza || []).length ? `<div class="card"><h3 style="margin-top:0">BNetzA – Betriebsstätten</h3>
    <div class="muted klein">Nur zur Ansicht: Die Stammdaten haben dafür kein Feld, daher gibt es keinen Abgleich.</div>
    <table class="kompakt"><thead><tr><th>Typ</th><th>Art / Name / Gruppe</th><th style="text-align:right">Anzahl</th><th style="text-align:right">Stichprobe</th><th>Kritikalität</th><th>Adresse</th></tr></thead><tbody>
    ${d.bnetza.map(b => `<tr><td>${esc(b.typ)}</td><td>${esc(b.name)}</td><td style="text-align:right">${esc(b.anzahl)}</td><td style="text-align:right">${esc(b.stichprobe)}</td><td>${esc(b.kritikalitaet)}</td><td>${esc(b.adresse)}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
  $("#kalk-sd", box).onclick = async () => {
    try {
      const x = await api("POST", `/api/audits/${S.audit.id}/kalkulation/stammdaten`, {});
      S.audit = x.audit;
      toast(`${x.uebernommen.length} Angabe(n) übernommen${x.konflikte.length ? `, ${x.konflikte.length} abweichend – im Stammdatenblatt zur Auswahl` : ""}.`, !!x.konflikte.length, 8000);
      kalkZeigen(x);
    } catch (e) { toast(e.message, true, 8000); }
  };
  $("#kalk-st", box).onclick = () => {
    S.stVorschlag = S.stVorschlag || {};
    S.stVorschlag[S.audit.id] = r.standorte_vorschlag;
    location.hash = `#/audit/${S.audit.id}/stammdaten`;
    setTimeout(() => { const el = document.getElementById("wrap_Standorte"); if (el) { const g = el.closest("details"); if (g) g.open = true; el.scrollIntoView({ block: "start" }); } }, 500);
  };
}
