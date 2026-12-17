/* Reiter „Kalkulation“ (TNC, Ben 17.12.2026): ACE-Kalkulation (.xlsm) ablegen; die App zeigt, was für die
   Durchführung des Audits relevant ist, gleicht die Stammdaten ab und schlägt Standorte samt Zeiten vor. */
"use strict";

function kalkH(x) { return String(Math.round((+x || 0) * 100) / 100).replace(".", ","); }

async function tabKalkulation(t) {
  const aid = S.audit.id;
  t.innerHTML = `<div class="card"><h3 style="margin-top:0">Kalkulation (ACE-Tool)</h3>
    <div class="muted klein">Die Kalkulation von TÜV NORD CERT (.xlsm) hier ablegen. Gelesen werden nur gespeicherte Werte – Makros werden nie ausgeführt.
      Preise, Angebot und Rechentabellen bleiben außen vor. Eine neue Fassung ersetzt die bisherige Auswertung.</div>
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

function kalkZeigen(r) {
  const box = $("#kalk-inhalt");
  if (!box) return;
  if (!r.kalkulation) { box.innerHTML = `<div class="leer">Noch keine Kalkulation eingelesen.</div>`; return; }
  const k = r.kalkulation, d = k.daten, ku = d.kunde, hw = d.hinweise;
  const j = (d.jahre || []).find(x => x.jahr === r.jahr);
  const neu = r.vergleich.filter(v => v.status === "neu"), ab = r.vergleich.filter(v => v.status === "abweichend");
  const wert = v => v.typ === "datum" ? deDatum(v.wert) : String(v.wert);
  const tage = x => `${kalkH(x)} PT (${kalkH(x * 8)} h)`;
  box.innerHTML = `
  <div class="card"><div class="row"><b>📄 ${esc(k.datei)}</b><span class="muted klein">eingelesen ${esc(deDatum(k.gelesen_am))}${d.revision ? ` · ACE-Revision ${esc(d.revision)}` : ""}</span>
    <span class="spacer"></span>${hw.freigabe ? `<span class="badge ${/approved/i.test(hw.freigabe) ? "ok" : "warn"}">Freigabe: ${esc(hw.freigabe)}</span>` : ""}</div>
    <div class="klein muted">Kalkuliert von ${esc(hw.kalkulator || "–")}${hw.kalkuliert_am ? ` am ${esc(deDatum(hw.kalkuliert_am))}` : ""}${hw.pruefer ? ` · geprüft von ${esc(hw.pruefer)}${hw.geprueft_am ? ` am ${esc(deDatum(hw.geprueft_am))}` : ""}` : ""}</div></div>

  <div class="card"><h3 style="margin-top:0">Stammdaten abgleichen</h3>
    <div class="muted klein">${neu.length} Angabe(n) neu, ${ab.length} weichen von deinen Stammdaten ab, ${r.vergleich.length - neu.length - ab.length} sind identisch.
      Übernommen werden nur leere Felder; Abweichungen erscheinen im Stammdatenblatt zur Auswahl – nichts wird still überschrieben.</div>
    <table class="kompakt"><thead><tr><th>Feld</th><th>Kalkulation</th><th>Stammdaten</th><th>Fundstelle</th></tr></thead><tbody>
    ${r.vergleich.map(v => `<tr><td>${v.status === "neu" ? `<span class="badge info">＋ neu</span>` : v.status === "abweichend" ? `<span class="badge warn">≠ abweichend</span>` : `<span class="badge ok">＝</span>`}
      ${esc(v.label)}<div class="muted klein">${esc(v.gruppe)}</div></td><td>${esc(wert(v))}</td><td>${esc(v.typ === "datum" ? deDatum(v.aktuell) : v.aktuell)}</td>
      <td class="klein muted">${esc(v.fundstelle)}</td></tr>`).join("")}</tbody></table>
    <div class="row" style="margin-top:8px"><button type="button" id="kalk-sd" ${neu.length || ab.length ? "" : "disabled"}>✓ In die Stammdaten übernehmen</button></div></div>

  ${j ? `<div class="card"><h3 style="margin-top:0">Auditzeit ${j.jahr} lt. Kalkulation</h3>
    <div class="muted klein">„Vor Ort“ ist die Auditzeit beim Kunden, „off-site“ die Vor- und Nachbereitung (wie in der Beauftragung). 1 PT = 8 h.</div>
    <table class="kompakt"><thead><tr><th>Standard</th><th>Auditart</th><th>Vor Ort</th><th>Off-site (V/N)</th><th>Standorte</th></tr></thead><tbody>
    ${j.standards.map(s => `<tr><td>${esc(s.name)}</td><td>${esc(s.auditart)}</td><td>${tage(s.vor_ort_tage)}</td><td>${tage(s.off_tage)}</td><td>${s.standorte}</td></tr>`).join("")}
    ${j.gesamt.vor_ort_h !== undefined ? `<tr><th>Gesamt</th><th></th><th>${tage(j.gesamt.vor_ort_tage)}</th><th>${tage(j.gesamt.off_tage)}</th><th>${j.gesamt.standorte}</th></tr>` : ""}</tbody></table>
    ${j.einsatz && Object.keys(j.einsatz).length ? `<div class="klein" style="margin-top:6px">Einsatz: ${Object.entries(j.einsatz).map(([a, b]) => `${esc(a.replace("# ", "").replace("Min. Team", "Mindestteam").replace("Visits", "Besuche").replace("Traveller", "Reisende").replace("Nights", "Übernachtungen"))} ${b}`).join(" · ")}</div>` : ""}
    ${(j.standorte || []).length ? `<h4>Je Standort</h4><table class="kompakt"><thead><tr><th>Nr.</th><th>Standort</th><th>Kernprozess</th><th>Risiko</th><th style="text-align:right">Personen</th>
      <th>Vor Ort</th><th>Off-site</th><th>je Standard (vor Ort)</th><th>Team / Nächte</th></tr></thead><tbody>
      ${j.standorte.map(s => `<tr><td>${esc(s.nr)}</td><td>${esc(s.name)}<div class="muted klein">${esc(s.ort)}</div></td><td>${esc(s.kernprozess)}</td><td>${esc(s.risiko)}</td>
        <td style="text-align:right">${s.personen}</td><td>${tage(s.vor_ort_tage)}</td><td>${tage(s.off_tage)}</td>
        <td class="klein">${Object.entries(s.je_standard).map(([n, w]) => `${esc(n)} ${kalkH(w.vor_ort_tage * 8)} h`).join("<br>")}</td>
        <td>${s.min_team || "–"} / ${s.naechte || 0}</td></tr>`).join("")}</tbody></table>` : ""}
  </div>` : ""}

  <div class="card"><h3 style="margin-top:0">Standorte (${d.standorte.length})</h3>
    <table class="kompakt"><thead><tr><th>Nr.</th><th>Name</th><th>Kernprozess</th><th>Anschrift</th><th style="text-align:right">Personen</th><th>Risiko</th><th>n. a.</th></tr></thead><tbody>
    ${d.standorte.map(s => `<tr><td>${esc(s.nr)}${s.nr === "0" ? ` <span class="badge">Zentrale</span>` : ""}</td><td>${esc(s.name)}</td><td>${esc(s.kernprozess)}</td>
      <td>${esc([s.strasse, [s.plz, s.ort].filter(Boolean).join(" "), s.land].filter(Boolean).join(", "))}</td><td style="text-align:right">${s.personen}</td>
      <td>${esc(s.risiko)}</td><td class="klein">${esc(s.nicht_anwendbar)}</td></tr>`).join("")}</tbody></table>
    <div class="row" style="margin-top:8px"><button type="button" class="sekundaer" id="kalk-st">Als Vorschlag in die Standortliste …</button>
      <span class="muted klein">Öffnet das Stammdatenblatt mit dem Vorschlag (inkl. Stunden vor Ort ${r.jahr || ""}); übernommen wird erst nach deiner Auswahl.</span></div></div>

  ${(d.bnetza || []).length ? `<div class="card"><h3 style="margin-top:0">BNetzA – Betriebsstätten und Stichprobe</h3>
    <table class="kompakt"><thead><tr><th>Typ</th><th>Art / Name / Gruppe</th><th style="text-align:right">Anzahl</th><th style="text-align:right">Stichprobe</th><th>Kritikalität</th><th>Adresse</th></tr></thead><tbody>
    ${d.bnetza.map(b => `<tr><td>${esc(b.typ)}</td><td>${esc(b.name)}</td><td style="text-align:right">${esc(b.anzahl)}</td><td style="text-align:right">${esc(b.stichprobe)}</td><td>${esc(b.kritikalitaet)}</td><td>${esc(b.adresse)}</td></tr>`).join("")}</tbody></table></div>` : ""}

  <div class="card"><h3 style="margin-top:0">Hinweise für die Auditvorbereitung</h3>
    <div class="grid">
      <div><b>Geltungsbereich (ISMS)</b><div style="white-space:pre-wrap">${esc(ku.geltungsbereich || "–")}</div></div>
      <div><b>Organisation</b><div class="klein">${esc(ku.umfang)}${ku.teilorganisation ? `: ${esc(ku.teilorganisation)}` : ""}<br>
        Zyklus: ${esc(ku.zyklus || "–")} · Audittyp: ${esc(ku.audittyp || "–")} · kombiniert: ${ku.kombiniert ? "ja" : "nein"}<br>
        EAC: ${ku.eac.map(e => `${esc(e.nr)} ${esc(e.text)} (Risiko ${esc(e.risiko)})`).join("; ") || "–"}<br>
        Schichtbetrieb: ${ku.schicht ? "ja – im Auditplan berücksichtigen" : ku.schicht === false ? "nein" : "–"}<br>
        Vertrauliche Unterlagen, die nicht eingesehen werden können: ${hw.vertraulich ? "ja" : hw.vertraulich === false ? "nein" : "–"}${hw.vertraulich_begruendung ? ` (${esc(hw.vertraulich_begruendung)})` : ""}<br>
        ${hw.zusatzbestaetigung ? `Zusätzliche Bestätigung: <b>${esc(hw.zusatzbestaetigung)}</b><br>` : ""}
        Ansprechpartner: ${esc([ku.kontakt, ku.telefon, ku.email].filter(Boolean).join(" · ") || "–")}</div></div>
      <div><b>Zertifikate</b><div class="klein">${d.zertifikate.map(z => `${esc(z.name)}: ${esc(z.tp || "–")}${z.gueltig ? `, gültig bis ${esc(deDatum(z.gueltig))}` : ""}${z.ze ? `, ZE ${esc(z.ze)}` : ""}`).join("<br>") || "–"}</div></div>
      <div><b>Auditteam je Standard</b><div class="klein">${(d.team || []).map(x => `${esc(x.standard)}: ${esc(x.auditoren.join(", "))}`).join("<br>") || "–"}</div></div>
    </div>
    ${hw.bemerkungen ? `<h4>Bemerkungen der Kalkulation</h4><div class="klein" style="white-space:pre-wrap">${esc(hw.bemerkungen)}</div>` : ""}
    ${(d.programm || []).length ? `<h4>Auditprogramm</h4><table class="kompakt"><thead><tr><th>Standard</th>${d.programm[0].jahre.map(x => `<th>${x.jahr}</th>`).join("")}</tr></thead><tbody>
      ${d.programm.map(p => `<tr><td>${esc(p.name)}</td>${p.jahre.map(x => `<td class="${x.jahr === r.jahr ? "imp-treffer" : ""}">${esc(x.auditart)}</td>`).join("")}</tr>`).join("")}</tbody></table>
      ${(d.jahre || []).filter(x => x.jahr !== r.jahr && x.gesamt.vor_ort_h).map(x => `<div class="klein muted">${x.jahr}: ${tage(x.gesamt.vor_ort_tage)} vor Ort, ${tage(x.gesamt.off_tage)} off-site</div>`).join("")}` : ""}
    ${(d.komplexitaet || []).length ? `<details><summary><b>Komplexitätsfaktoren ISO 27001</b></summary><table class="kompakt"><tbody>
      ${d.komplexitaet.map(c => `<tr><td>${esc(c.faktor)}</td><td><span class="badge">${esc(c.wert)}</span></td></tr>`).join("")}</tbody></table></details>` : ""}
  </div>`;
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
