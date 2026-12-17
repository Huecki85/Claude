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
  const sa = r.standorte_abgleich || [], hs = r.hauptstandort;
  const jahre = (d.jahre || []).map(x => x.jahr);
  const stds = [1, 2, 3, 4].map(i => [i, (S.audit.stammdaten || {})["Standard" + i]]).filter(x => x[1]);
  const stKonf = sa.filter(s => s.status === "abweichend").length, stNeu = sa.filter(s => s.status === "neu").length;
  const wert = v => v.typ === "datum" ? deDatum(v.wert) : String(v.wert);
  const tage = x => `${kalkH(x * 8)} h <span class="muted klein">(${kalkH(x)} PT)</span>`;
  const h = x => `${kalkH(x)} h`;
  box.innerHTML = `
  <div class="card"><div class="row"><b>📄 ${esc(k.datei)}</b><span class="muted klein">eingelesen ${esc(deDatum(k.gelesen_am))}${d.revision ? ` · ACE-Revision ${esc(d.revision)}` : ""}${r.jahr ? ` · Auditjahr ${r.jahr}` : ""}</span>
    <span class="spacer"></span>${ab.length + stKonf ? `<span class="badge warn">${ab.length + stKonf} Konflikt(e) mit den Stammdaten</span>` : `<span class="badge ok">keine Konflikte</span>`}</div></div>

  ${kalkGegenueber(r.gegenueberstellung, h)}

  <div class="card"><h3 style="margin-top:0">Kundendaten, Zertifikate und Auditzeiten – Abgleich mit den Stammdaten</h3>
    <div class="muted klein">${ab.length} Konflikt(e), ${neu.length} Angabe(n) neu, ${vg.length - neu.length - ab.length} gleich.
      Übernommen werden nur leere Felder; Konflikte kommen ins Stammdatenblatt zur Auswahl, nichts wird still überschrieben.</div>
    <table class="kompakt"><thead><tr><th>Abgleich</th><th>Feld</th><th>Kalkulation</th><th>Stammdaten</th><th>Fundstelle</th></tr></thead><tbody>
    ${vg.map(v => `<tr class="${v.status === "abweichend" ? "imp-treffer" : ""}"><td>${kalkStatus(v.status)}</td>
      <td>${esc(v.label)}<div class="muted klein">${esc(v.gruppe)}</div></td><td>${esc(wert(v))}</td><td>${esc(v.typ === "datum" ? deDatum(v.aktuell) : v.aktuell) || `<span class="muted">leer</span>`}</td>
      <td class="klein muted">${esc(v.fundstelle)}</td></tr>`).join("")}</tbody></table>
    <div class="row" style="margin-top:8px"><button type="button" id="kalk-sd">✓ Kundendaten und Standorte in die Stammdaten übernehmen</button>
      <span class="muted klein">übernimmt auch die Standorte mit Haken und Stunden aus der Tabelle „Standorte“ unten</span></div></div>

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

  <div class="card" id="kalk-standorte"><h3 style="margin-top:0">Standorte und geplante Auditzeiten${r.jahr ? ` – Auditjahr ${r.jahr}` : ""}</h3>
    ${hs && hs.konflikt ? `<div class="hinweis warn" id="kalk-haupt"><b>⚠ Hauptstandort weicht von der Unternehmensanschrift ab.</b><br>
      Kalkulation: <b>${esc(hs.name)}</b>, ${esc(hs.anschrift)}<br>Stammdaten: ${esc(hs.unternehmen) || "leer"}<br>
      <span class="klein">${hs.abweichungen.map(x => `${esc(x.label)}: Kalkulation „${esc(x.kalkulation)}“, Stammdaten „${esc(x.stammdaten) || "leer"}“`).join(" · ")}</span>
      <div class="row" style="margin-top:6px"><label><input type="radio" name="kalk-haupt" value="anpassen"> Unternehmensanschrift anpassen (Stammdaten des Unternehmens ändern)</label>
        <label><input type="radio" name="kalk-haupt" value="standort"> Als zusätzlichen Standort anlegen</label></div></div>`
      : hs && hs.als_standort ? `<div class="klein muted">ℹ Der Hauptstandort der Kalkulation (${esc(hs.anschrift)}) ist als zusätzlicher Standort angelegt; die Unternehmensanschrift bleibt ${esc(hs.unternehmen)}.</div>`
      : hs ? `<div class="klein muted">✓ Hauptstandort (${esc(hs.name)}, ${esc(hs.anschrift)}) passt zur Unternehmensanschrift der Stammdaten.</div>` : ""}
    <div class="muted klein">Haken = Standort wird ${r.jahr || "dieses Jahr"} auditiert (vorbelegt: nicht angehakt). Die Stunden des Auditjahres sind aus der Kalkulation vorbelegt und änderbar;
      sie kommen bei jedem Standort in die Standortliste, dazu Auditzeit und V/N aller Jahre. Auditzeit = vor Ort (onsite), V/N = Vor- und Nachbereitung (offsite). Gelb markiert: das Auditjahr.</div>
    <div style="overflow-x:auto"><table class="kompakt kalk-st"><thead>
      <tr><th rowspan="2" title="dieses Jahr auditiert">${r.jahr || ""} auditiert</th><th rowspan="2">Standort</th><th rowspan="2">Personen</th><th rowspan="2">Standard</th>
        ${jahre.map(y => `<th colspan="2" class="mitte ${y === r.jahr ? "imp-treffer" : ""}">${y}</th>`).join("")}
        <th rowspan="2">Auditzeit ${r.jahr || ""}<div class="muted klein">änderbar, h</div></th><th rowspan="2">Abgleich Standortliste</th></tr>
      <tr>${jahre.map(y => `<th class="zahl ${y === r.jahr ? "imp-treffer" : ""}">Auditzeit</th><th class="zahl ${y === r.jahr ? "imp-treffer" : ""}">V/N</th>`).join("")}</tr></thead>
    ${sa.map(s => {
      const geplant = s.vor_ort_h > 0;
      // Zeilen je Standort: „Gesamt“ und je Standard (über alle Jahre), Auditzeit und V/N getrennt
      const namen = [...new Set(s.jahre.flatMap(y => y.je_standard.map(w => w.name)))];
      // Ben (17.12.2026): Summenzeile je Standort unter den Standards
      const zeilen = [...namen.map(n => ({ name: n })), { name: "Summe", gesamt: true }];
      const wert = (y, z) => z.gesamt ? { a: y.vor_ort_h, v: y.off_h } : (w => w ? { a: w.vor_ort_h, v: w.off_h } : null)(y.je_standard.find(w => w.name === z.name));
      const feld = z => z.gesamt ? "dauer" : ((s.jahre.flatMap(y => y.je_standard).find(w => w.name === z.name) || {}).feld || "");
      const zahl = x => x ? h(x) : `<span class="muted">–</span>`;
      return `<tbody class="kalk-standort ${s.status === "abweichend" ? "imp-treffer" : ""}" data-nr="${esc(s.nr)}">${zeilen.map((z, i) => `<tr class="${z.gesamt ? "kalk-gesamt" : "klein"}">
        ${i === 0 ? `<td rowspan="${zeilen.length}" class="mitte"><input type="checkbox" data-k="auditiert" ${s.auditiert ? "checked" : ""} aria-label="${esc(s.name)} ${r.jahr || ""} auditiert"></td>
          <td rowspan="${zeilen.length}">${(np => s.hauptstandort ? `<b>${esc(s.nr)}. ${esc(s.name)}</b>`
            : `<b>${esc(s.nr)}.</b> <input data-k="name" value="${esc(np.name)}" style="width:15em" aria-label="Unternehmensname Standort ${esc(s.nr)}"
                title="Vollständiger Unternehmensname für die Standortliste">
              ${np.geaendert ? `<div class="muted klein">Kalkulation: „${esc(np.kalkulation)}“</div>` : ""}
              ${np.hinweis ? `<div class="klein" style="color:var(--rot,#b42318)">⚠ ${esc(np.hinweis)}</div>` : ""}`)(s.name_pruefung || { name: s.name })}
            ${s.hauptstandort ? `<span class="badge">Hauptstandort</span>` : ""}${geplant ? ` <span class="badge info">geplant ${r.jahr}</span>` : ""}
            <div class="muted klein">${esc(s.anschrift)}</div></td>
          <td rowspan="${zeilen.length}"><input data-k="personen" value="${esc(s.vorschlag.personen)}" style="width:4.5em" aria-label="Personen ${esc(s.name)}"></td>` : ""}
        <td>${z.gesamt ? `<b>Summe Standort ${esc(s.nr)}</b>` : esc(z.name)}</td>
        ${s.jahre.map(y => { const w = wert(y, z), c = y.jahr === r.jahr ? "imp-treffer" : "";
          return `<td class="zahl ${c}">${w ? zahl(w.a) : `<span class="muted">–</span>`}</td><td class="zahl ${c}">${w ? zahl(w.v) : `<span class="muted">–</span>`}</td>`; }).join("")}
        <td>${(f => f ? `<input data-k="${f}" ${f === "dauer" ? `data-fix="${(s.jahre.find(y => y.jahr === r.jahr) || { je_standard: [] }).je_standard.filter(w => !w.feld).reduce((a, w) => a + (w.vor_ort_h || 0), 0)}"` : ""} value="${esc(s.vorschlag[f] || "")}" style="width:4.5em" aria-label="Auditzeit ${r.jahr || ""} ${esc(z.name)} ${esc(s.name)}">` : `<span class="muted klein" title="Standard nicht in den Stammdaten">–</span>`)(feld(z))}</td>
        ${i === 0 ? `<td rowspan="${zeilen.length}" class="klein kalk-abgleich">${kalkStatus(s.status)} ${s.status === "neu" ? `<span class="muted">wird neu angelegt</span>` : esc(s.stammdaten)}
          ${s.abweichungen.map(x => `<div>≠ ${esc(x.label)}: Kalkulation <b>${esc(x.kalkulation)}</b>, Stammdaten <b>${esc(x.stammdaten) || "leer"}</b></div>`).join("")}</td>` : ""}</tr>`).join("")}</tbody>`; }).join("")}
    ${kalkSummen(sa, jahre, r.jahr, h)}</table></div>
    <div class="row" style="margin-top:8px"><button type="button" id="kalk-st">✓ Kundendaten und Standorte in die Stammdaten übernehmen</button>
      <span class="muted klein">Standorte der Liste, die nicht in der Kalkulation stehen, bleiben unverändert. „↶ Rückgängig“ nimmt die Übernahme zurück.</span></div></div>

  ${(d.bnetza || []).length ? `<div class="card"><h3 style="margin-top:0">BNetzA – Betriebsstätten</h3>
    <div class="muted klein">Nur zur Ansicht: Die Stammdaten haben dafür kein Feld, daher gibt es keinen Abgleich.</div>
    <table class="kompakt"><thead><tr><th>Typ</th><th>Art / Name / Gruppe</th><th style="text-align:right">Anzahl</th><th style="text-align:right">Stichprobe</th><th>Kritikalität</th><th>Adresse</th></tr></thead><tbody>
    ${d.bnetza.map(b => `<tr><td>${esc(b.typ)}</td><td>${esc(b.name)}</td><td style="text-align:right">${esc(b.anzahl)}</td><td style="text-align:right">${esc(b.stichprobe)}</td><td>${esc(b.kritikalitaet)}</td><td>${esc(b.adresse)}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
  const summenNeu = () => {
    const n = v => parseFloat(String(v || "").replace(",", ".")) || 0;
    box.querySelectorAll("#kalk-standorte [data-summe]").forEach(td => {
      const k = td.dataset.summe;
      const sum = [...box.querySelectorAll(`#kalk-standorte tbody [data-k="${k}"]`)].reduce((a, el) => a + n(el.value), 0);
      td.textContent = sum ? String(Math.round(sum * 100) / 100).replace(".", ",") + " h" : "–";
    });
  };
  // Stunden eines Standards geändert → Summe des Standorts (Standards ohne Stammdatenfeld wie SzA zählen fest mit)
  box.querySelectorAll("#kalk-standorte tbody input[data-k]").forEach(el => el.addEventListener("input", () => {
    if (/^dauer\d$/.test(el.dataset.k)) {
      const tb = el.closest("tbody"), ges = tb.querySelector('input[data-k="dauer"]');
      const n = v => parseFloat(String(v || "").replace(",", ".")) || 0;
      if (ges) {
        const sum = [...tb.querySelectorAll("input[data-k]")].filter(x => /^dauer\d$/.test(x.dataset.k)).reduce((a, x) => a + n(x.value), 0) + n(ges.dataset.fix);
        ges.value = sum ? String(Math.round(sum * 100) / 100).replace(".", ",") : "";
      }
    }
    summenNeu();
  }));
  summenNeu();
  const alles = async () => {
    const wahl = $("input[name=kalk-haupt]:checked", box);

    const zeilen = [...box.querySelectorAll("#kalk-standorte [data-nr]")].map(tb => {
      const z = { nr: tb.dataset.nr };
      tb.querySelectorAll("[data-k]").forEach(el => { z[el.dataset.k] = el.type === "checkbox" ? el.checked : el.value.trim(); });
      return z;
    });
    try {
      const x = await api("POST", `/api/audits/${S.audit.id}/kalkulation/standorte`, { zeilen, haupt: wahl ? wahl.value : "", kundendaten: true });
      S.audit = x.audit;
      if (x.haupt_offen) toast("Der Hauptstandort wurde noch nicht übernommen: bitte beim Hinweis oben „Unternehmensanschrift anpassen“ oder „Als zusätzlichen Standort anlegen“ wählen und erneut übernehmen.", true, 12000);
      else toast(`${x.uebernommen.length} Angabe(n) übernommen${x.konflikte.length ? `, ${x.konflikte.length} Konflikt(e) im Stammdatenblatt zur Auswahl` : ""}. Standortliste: ${x.neu} neu, ${x.aktualisiert} aktualisiert${x.anschrift_angepasst.length ? `; Unternehmensanschrift angepasst (${x.anschrift_angepasst.join(", ")})` : ""}.`, false, 8000);
      kalkZeigen(x);
    } catch (e) { toast(e.message, true, 8000); }
  };
  $("#kalk-sd", box).onclick = alles;
  $("#kalk-st", box).onclick = alles;
}


// Ben (17.12.2026): Summen über alle Standorte – je Standard und gesamt, je Jahr Auditzeit und V/N getrennt;
// in der Spalte „änderbar“ die Summe der eingetragenen Stunden (rechnet beim Tippen mit)
function kalkSummen(sa, jahre, auditjahr, h) {
  if (!sa.length) return "";
  const namen = [...new Set(sa.flatMap(s => s.jahre.flatMap(y => y.je_standard.map(w => w.name))))];
  const feldVon = n => (sa.flatMap(s => s.jahre.flatMap(y => y.je_standard)).find(w => w.name === n && w.feld) || {}).feld || "";
  const summe = (jahr, f) => sa.reduce((a, s) => { const y = s.jahre.find(x => x.jahr === jahr); return a + (y ? f(y) : 0); }, 0);
  const zahl = x => x ? h(x) : `<span class="muted">–</span>`;
  const zeile = (titel, fA, fV, feld, cls) => `<tr class="${cls}"><td colspan="4">${titel}</td>
    ${jahre.map(j => { const c = j === auditjahr ? "imp-treffer" : ""; return `<td class="zahl ${c}">${zahl(summe(j, fA))}</td><td class="zahl ${c}">${zahl(summe(j, fV))}</td>`; }).join("")}
    <td class="zahl" ${feld ? `data-summe="${feld}"` : ""}>${feld ? "" : `<span class="muted">–</span>`}</td><td></td></tr>`;
  return `<tfoot class="kalk-summen">
    ${namen.map(n => zeile(`Summe ${esc(n)}`,
      y => (y.je_standard.find(w => w.name === n) || {}).vor_ort_h || 0,
      y => (y.je_standard.find(w => w.name === n) || {}).off_h || 0, feldVon(n), "klein")).join("")}
    ${zeile("<b>Gesamt alle Standorte</b>", y => y.vor_ort_h || 0, y => y.off_h || 0, "dauer", "kalk-gesamt kalk-total")}</tfoot>`;
}


// Ben (17.12.2026): Gegenüberstellung Beauftragung → Kalkulation → tatsächlich geplant (Auditplanung), je Standard
// Auditzeit und V/N; Abweichungen rot
function kalkGegenueber(g, h) {
  if (!g) return "";
  const z = x => x == null ? `<span class="muted">–</span>` : h(x);
  const diff = (a, b) => a == null || b == null ? "" : Math.abs(a - b) < 0.01 ? `<span class="badge ok">✓</span>` : `<span class="badge err">${b > a ? "+" : ""}${kalkH(b - a)} h</span>`;
  const s = g.summe || {};
  return `<div class="card" id="kalk-gegenueber"><h3 style="margin-top:0">Beauftragung → Kalkulation → Auditplanung${g.jahr ? ` (${g.jahr})` : ""}</h3>
    <div class="muted klein">Auditzeit = vor Ort, V/N = Vor- und Nachbereitung, jeweils Stunden des Auditorenteams. Beauftragung = Stammdaten (aus der Beauftragung),
      Kalkulation = Auditjahr der Kalkulation, Auditplanung = geplante Sessions je Auditor und verteilte V/N (Reiter Auditplanung → Gesamtübersicht).</div>
    ${(g.hinweise || []).map(x => `<div class="hinweis err">${esc(x)}</div>`).join("")}
    <table class="kompakt kalk-gg"><thead>
      <tr><th rowspan="2">Standard</th><th colspan="3" class="mitte">Auditzeit (h)</th><th colspan="3" class="mitte">V/N (h)</th></tr>
      <tr><th class="zahl">Beauftragung</th><th class="zahl">Kalkulation</th><th>Abweichung</th><th class="zahl">Beauftragung</th><th class="zahl">Kalkulation</th><th>Abweichung</th></tr></thead><tbody>
      ${g.zeilen.map(x => `<tr class="${x.ok ? "" : "imp-treffer"}"><td>${esc(x.name)}${x.feld ? "" : ` <span class="muted klein">(kein Standard in den Stammdaten)</span>`}</td>
        <td class="zahl">${z(x.b_audit)}</td><td class="zahl">${z(x.k_audit)}</td><td>${diff(x.b_audit, x.k_audit)}</td>
        <td class="zahl">${z(x.b_vn)}</td><td class="zahl">${z(x.k_vn)}</td><td>${diff(x.b_vn, x.k_vn)}</td></tr>`).join("")}
      <tr class="kalk-gesamt"><td><b>Gesamt</b></td><td class="zahl">${z(s.b_audit)}</td><td class="zahl">${z(s.k_audit)}</td><td>${diff(s.b_audit, s.k_audit)}</td>
        <td class="zahl">${z(s.b_vn)}</td><td class="zahl">${z(s.k_vn)}</td><td>${diff(s.b_vn, s.k_vn)}</td></tr>
      <tr class="kalk-gesamt"><td><b>Tatsächlich geplant</b> <span class="muted klein">(Auditplanung)</span></td>
        <td class="zahl" colspan="2">${z(s.p_audit)}</td><td>${diff(s.b_audit, s.p_audit)}</td>
        <td class="zahl" colspan="2">${s.p_vn ? z(s.p_vn) : `<span class="muted">noch nicht verteilt</span>`}</td><td>${s.p_vn ? diff(s.b_vn, s.p_vn) : ""}</td></tr>
    </tbody></table></div>`;
}
