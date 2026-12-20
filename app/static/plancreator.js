"use strict";
// Ben (19.12.2026): Auditplan Creator in der Auditplanung. Voreinstellungen, die Ben anpasst:
// - Tagesbeginn und Tagesende je Audittag,
// - Auditzeit je Standort, aufgeteilt nach Standard (aus der Standortliste der Stammdaten bzw. der Kalkulation),
//   auf halbe Stunden gerundet – die Gesamtauditzeit je Standard bleibt wie in der Beauftragung,
// - was übrig bleibt, steht als Restsumme da und wird per Drag & Drop auf einen oder mehrere Standorte gezogen
//   (Fenster fragt die Stunden ab).
// Der Plan beginnt immer am Hauptstandort; die weiteren Standorte folgen nach Nähe (Postleitzahl), änderbar mit ↑/↓.

function pcDialoge() {
  if (!$("#pc-dlg")) {
    const d = document.createElement("dialog");
    d.id = "pc-dlg"; d.className = "pc-dlg";
    d.innerHTML = `<div class="pc-inhalt"></div>`;
    document.body.appendChild(d);
    const m = document.createElement("dialog");
    m.id = "pc-menge"; m.className = "pc-menge";
    m.innerHTML = `<form method="dialog"><div class="pc-menge-text"></div>
      <label class="klein">Stunden <input id="pc-menge-wert" inputmode="decimal" style="width:90px"></label>
      <p class="muted klein pc-menge-hinweis"></p>
      <div class="row"><span class="spacer"></span><button value="abbrechen" class="sekundaer" formnovalidate>Abbrechen</button>
      <button value="ok">Übernehmen</button></div></form>`;
    document.body.appendChild(m);
  }
  return [$("#pc-dlg"), $("#pc-menge")];
}

const pcZahl = v => { let s = String(v ?? "").trim(); if (!s) return null; if (s.includes(",")) s = s.replace(/\./g, "").replace(",", "."); const n = parseFloat(s); return isNaN(n) ? null : n; };
const pcH = h => (Math.round((h || 0) * 100) / 100).toLocaleString("de-DE", { maximumFractionDigits: 2 });
const pcMin = s => { const m = /^(\d{1,2}):(\d{2})/.exec(s || ""); return m ? +m[1] * 60 + +m[2] : null; };
const pcWT = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"];

// Ben (19.12.2026, 22:11): der Creator steht auf den Seiten Stufe 1 und Stufe 2 (nicht in der Gesamtübersicht) und plant
// nur die Tage dieser Stufe; die Audittage werden im Fenster angehakt.
// ctx: { a, sd, pi, piSpeichern, stufe, zeitraumTage, gewaehlteTage, sollStufe, stdZeilen, noetig, istDqs, stufenName, fertig }
async function planCreator(ctx) {
  const { a, sd, noetig } = ctx;
  const stufe = noetig && ctx.stufe === "stufe1" ? "stufe1" : "audit";
  const alleTage = ctx.zeitraumTage(stufe);
  if (!alleTage.length) return toast(`Im Stammdatenblatt fehlt der Zeitraum${stufe === "stufe1" ? " für Stufe 1" : ""}.`, true, 8000);
  const gewaehlt = new Set(ctx.gewaehlteTage(stufe));
  const tageListe = () => alleTage.filter(d => gewaehlt.has(d)).map(d => ({ datum: d, stufe }));

  // Spalten = Standards mit beauftragter Auditzeit (Stufe 2 bzw. Audit), sonst eine Spalte „Auditzeit“
  const sollAudit = ctx.sollStufe("audit");
  let spalten = [];
  if (!ctx.istDqs) {
    spalten = ctx.stdZeilen().filter(x => x.name && x.audit != null)
      .map(x => ({ key: String(x.i), name: x.name, soll: Math.round((x.audit - (noetig ? (x.s1 || 0) : 0)) * 100) / 100, s1: noetig ? (x.s1 || 0) : 0 }));
    const sonst = sollAudit != null ? sollAudit - spalten.reduce((s, x) => s + x.soll, 0) : 0;
    if (spalten.length && sonst > 0.01) spalten.push({ key: "sonst", name: "Positionen ohne Standard", soll: Math.round(sonst * 100) / 100 });
  }
  if (!spalten.length) spalten = [{ key: "gesamt", name: "Auditzeit", soll: sollAudit }];
  const nurStufe1 = stufe === "stufe1";

  let basis;
  try { basis = await api("POST", `/api/audits/${a.id}/planung/creator/basis`, { spalten }); }
  catch (e) { return toast(e.message, true, 9000); }

  const gem = (ctx.pi && ctx.pi.creator) || {};
  const keys = basis.standorte.map(o => o.key);
  const passt = gem.werte && Object.keys(gem.werte).length === keys.length && keys.every(k => gem.werte[k]);
  const P = {
    tage: Object.fromEntries(alleTage.map(d => ({ datum: d })).map(t => [t.datum, { beginn: (gem.tage || {})[t.datum]?.beginn || (ctx.pi && ctx.pi.vorschlag_beginn) || "09:00",
      ende: (gem.tage || {})[t.datum]?.ende || "17:30" }])),
    werte: passt ? JSON.parse(JSON.stringify(gem.werte)) : Object.fromEntries(basis.standorte.map(o => [o.key, { ...o.gerundet }])),
    folge: passt && Array.isArray(gem.folge) && gem.folge.length === keys.length && gem.folge.every(k => keys.includes(k)) ? [...gem.folge] : keys,
    fahrzeit: gem.fahrzeit ?? 30,
    s1aus: Array.isArray(gem.s1aus) ? gem.s1aus : [],
    verf: Object.fromEntries(alleTage.map(d => [d, Array.isArray((gem.verf || {})[d]) ? gem.verf[d] : null])),
    remote: Object.fromEntries(alleTage.map(d => [d, !!(gem.remote || {})[d]])),   // Ben (20.12.2026): Remote je Audittag
    dok: Object.fromEntries(alleTage.map(d => [d, !!(gem.dok || {})[d]])),   // Ben (20.12.2026): Dokumentenprüfung je Tag
  };
  const ort = k => basis.standorte.find(o => o.key === k);
  // Hauptstandort immer vorn
  const haupt = basis.standorte.find(o => o.haupt);
  if (haupt) P.folge = [haupt.key, ...P.folge.filter(k => k !== haupt.key)];

  // Ben (19.12.2026, 22:19): je Audittag wählen, welcher Auditor verfügbar ist (Vorgabe: alle)
  const team = ctx.team || [];
  const laneNamen = new Set(["Auditleiter", 1, 2, 3, 4, 5, 6].map(k => String(sd[typeof k === "number" ? "Auditor" + k : k] || "").trim()).filter(v => v && v !== "---"));
  const laneK = team.filter(p => laneNamen.has(p.name)).map(p => p.kuerzel);
  const lanesAm = d => { const v = P.verf[d]; const l = laneK.filter(k => !v || v.includes(k)); return l.length || 1; };
  const lanes = laneK.length || 1;
  const summeOrt = k => spalten.reduce((s, sp) => s + (pcZahl(P.werte[k][sp.key]) || 0), 0);
  const summeSp = sp => P.folge.reduce((s, k) => s + (pcZahl(P.werte[k][sp.key]) || 0), 0);
  const rest = sp => sp.soll == null ? 0 : Math.round((sp.soll - summeSp(sp)) * 100) / 100;
  const fenster = d => { const t = P.tage[d], b = pcMin(t.beginn), e = pcMin(t.ende); if (b == null || e == null || e <= b) return 0;
    return (e - b - (e - b > 360 ? 30 : 0)) / 60; };
  const speichern = () => ctx.piSpeichern({ creator: { ...(((ctx.pi && ctx.pi.creator) || {})), tage: { ...(((ctx.pi && ctx.pi.creator) || {}).tage || {}), ...P.tage },
    verf: { ...(((ctx.pi && ctx.pi.creator) || {}).verf || {}), ...P.verf }, werte: P.werte, folge: P.folge, fahrzeit: P.fahrzeit, s1aus: P.s1aus,
    remote: { ...(((ctx.pi && ctx.pi.creator) || {}).remote || {}), ...P.remote },
    dok: { ...(((ctx.pi && ctx.pi.creator) || {}).dok || {}), ...P.dok } } });
  const auswahlSpeichern = () => ctx.piSpeichern({ vorschlag_tage: { ...((ctx.pi && ctx.pi.vorschlag_tage) || {}), [stufe]: [...gewaehlt].sort() } });

  const [dlg, mengeDlg] = pcDialoge();

  // Ben (20.12.2026): Stufe 1 = Pflichtpunkte nach ISO/IEC 17021-1 (9.3.1.2.2) + ISO/IEC 27006-1, dazu ergänzende Themen
  // aus dem Unternehmensprofil. Fehlt die Recherche zum Unternehmen im Audittrail, startet sie automatisch.
  let S1 = null, s1Status = "";
  if (nurStufe1) {
    try { S1 = await api("GET", `/api/audits/${a.id}/planung/creator/stufe1`); } catch (e) { toast(e.message, true); }
  }
  const s1Laden = async () => { try { S1 = await api("GET", `/api/audits/${a.id}/planung/creator/stufe1`); } catch (e) { /* bleibt */ } };
  async function s1Vorschlaege() {
    s1Status = "vorschlaege"; if (dlg.open) render();
    try { S1 = await apiJob("POST", `/api/audits/${a.id}/planung/creator/stufe1`, {}, "Stufe 1: ergänzende Themen vorschlagen", `s1v-${a.id}`); }
    catch (e) { toast(e.message, true, 9000); }
    s1Status = ""; if (dlg.open) render();
  }
  async function s1Auto() {
    if (!S1) return;
    if (!S1.recherche.vorhanden && S1.ki.recherche) {
      s1Status = "recherche"; if (dlg.open) render();
      try {
        if (typeof jobLaeuft === "function" && jobLaeuft(`atr-${a.id}`)) {
          for (let i = 0; i < 200 && !S1.recherche.vorhanden; i++) { await new Promise(r => setTimeout(r, 3000)); await s1Laden(); }
        } else await apiJob("POST", `/api/audits/${a.id}/audittrail/recherche`, {}, "Recherche zum Unternehmen", `atr-${a.id}`);
        await s1Laden();
      } catch (e) { toast("Recherche zum Unternehmen: " + e.message, true, 9000); }
      return s1Vorschlaege();
    }
    if (!S1.vorschlaege_am || (S1.recherche.vorhanden && !S1.mit_profil)) return s1Vorschlaege();
  }
  const s1Html = () => !S1 ? "" : `<h3>Themen für Stufe 1</h3>
      <p class="muted klein">Pflichtpunkte nach ${esc(S1.quelle)} und ISO/IEC 27006-1 – werden immer eingeplant:</p>
      <ul class="pc-s1">${S1.pflicht.map(p => `<li title="${esc((p.inhalt || []).join("\n"))}"><span class="badge ok">✓ Pflicht</span> <b>${esc(p.prozess.replace(/^Stufe 1: /, ""))}</b>
        <span class="muted klein">${esc(p.norm)}</span><div class="klein muted">${esc((p.inhalt || []).join(" · "))}</div></li>`).join("")}</ul>
      <div class="row"><b class="klein">Ergänzungen für dieses Unternehmen</b>
        <span class="muted klein">${s1Status === "recherche" ? "⏳ Recherche zum Unternehmen läuft (Audittrail) …"
          : s1Status === "vorschlaege" ? "⏳ Vorschläge werden erstellt …"
          : S1.recherche.vorhanden ? `Unternehmensprofil aus der Recherche vom ${esc(deDatum(String(S1.recherche.am).slice(0, 10)))}`
          : S1.ki.recherche ? "noch keine Recherche" : "keine KI für die Recherche gewählt (Seite „Prompts“) – Vorschläge aus den Stammdaten"}</span>
        <span class="spacer"></span><button type="button" class="klein sekundaer" data-pc="s1neu" ${s1Status ? "disabled" : ""}>↻ Neu vorschlagen</button></div>
      ${S1.recherche.profil ? `<details class="klein"><summary>Unternehmensprofil</summary><p>${esc(S1.recherche.profil)}</p></details>` : ""}
      <ul class="pc-s1">${(S1.vorschlaege || []).map(v => `<li><label><input type="checkbox" data-s1="${esc(v.thema)}" ${P.s1aus.includes(v.thema) ? "" : "checked"}>
        <b>${esc(v.thema)}</b></label> <span class="muted klein">${esc(v.norm || "")}</span><div class="klein muted">${esc(v.begruendung || "")}</div></li>`).join("")
        || (s1Status ? "" : `<li class="muted klein">Keine Ergänzungen.</li>`)}</ul>`;
  const box = $(".pc-inhalt", dlg);

  // Ben (20.12.2026): Übersicht „Auditzeit je Auditor“ – Tage und in Klammern die Stunden
  const pt = h => `${pcH(h / 8)} PT (${pcH(h)} h)`;
  function sollAuditor(p) {
    const je = ((ctx.dqsSoll || {}).je_auditor || []).find(x => x.kuerzel === p.kuerzel || x.name === p.name);
    if (!je) return null;
    const s1 = Number(je.s1_pt) || 0, au = Number(je.audit_pt) || 0;
    return 8 * (nurStufe1 ? s1 : (noetig ? au : s1 + au));
  }
  function auditorTabelle(tl) {
    if (!team.length) return "";
    const zeilen = team.map(p => {
      const tage = tl.filter(t => !P.verf[t.datum] || P.verf[t.datum].includes(p.kuerzel));
      const h = tage.reduce((s, t) => s + fenster(t.datum), 0);
      const dok = tage.filter(t => P.dok[t.datum] && !nurStufe1);
      const hDok = dok.reduce((s, t) => s + fenster(t.datum), 0);
      const soll = sollAuditor(p);
      const diff = soll == null ? null : Math.round((h - soll) * 100) / 100;
      return { p, tage, h, dok, hDok, soll, diff };
    });
    const sum = k => zeilen.reduce((s, z) => s + (z[k] || 0), 0);
    const hatSoll = zeilen.some(z => z.soll != null);
    return `<h3>Auditzeit je Auditor <span class="muted klein">(Tage und in Klammern die Stunden; verfügbar = Zeitfenster der angehakten Tage ohne Mittagspause)</span></h3>
      <div class="tabelle-scroll"><table class="zeiten pc-auditoren"><thead><tr><th>Auditor</th>${hatSoll ? "<th>Beauftragt</th>" : ""}
        <th>Audittage</th><th>Verfügbar</th>${nurStufe1 ? "" : "<th>davon Dokumentenprüfung</th>"}${hatSoll ? "<th></th>" : ""}</tr></thead><tbody>
        ${zeilen.map(z => `<tr><td>${esc(z.p.name)} <span class="muted klein">(${esc(z.p.kuerzel)})</span></td>
          ${hatSoll ? `<td>${z.soll == null ? "–" : pt(z.soll)}</td>` : ""}
          <td>${z.tage.length} ${z.tage.length === 1 ? "Tag" : "Tage"}</td><td>${pt(z.h)}</td>
          ${nurStufe1 ? "" : `<td>${z.dok.length ? `${z.dok.length} ${z.dok.length === 1 ? "Tag" : "Tage"} (${pcH(z.hDok)} h)` : "–"}</td>`}
          ${hatSoll ? `<td>${z.diff == null ? "" : Math.abs(z.diff) < 0.01 ? `<span class="badge ok">passt</span>`
            : z.diff < 0 ? `<span class="badge err">${pcH(-z.diff)} h zu wenig</span>` : `<span class="badge warn">${pcH(z.diff)} h mehr Fenster</span>`}</td>` : ""}</tr>`).join("")}
        <tr class="summe"><td>Summe</td>${hatSoll ? `<td>${pt(sum("soll"))}</td>` : ""}<td>${zeilen.reduce((s, z) => s + z.tage.length, 0)} Auditorentage</td>
          <td>${pt(sum("h"))}</td>${nurStufe1 ? "" : `<td>${pcH(sum("hDok"))} h</td>`}${hatSoll ? "<td></td>" : ""}</tr>
        </tbody></table></div>`;
  }
  // Ben (20.12.2026): „Die Prüfungen zum Auditplan müssen bitte berücksichtigt werden“ – was sich schon vor dem Erstellen
  // sagen lässt (Rest prüft der Server und meldet es als Hinweis; Lampen in der Gesamtübersicht)
  function vorabPruefung(tl) {
    if (!tl.length) return "";
    const k = [];
    const erst = tl[0].datum, letzt = tl[tl.length - 1].datum;
    k.push({ ok: erst === alleTage[0] && letzt === alleTage[alleTage.length - 1], text: "Erster bis letzter Audittag = Auditzeitraum im Stammdatenblatt",
      info: `angehakt ${deDatum(erst)} – ${deDatum(letzt)}, Stammdaten ${deDatum(alleTage[0])} – ${deDatum(alleTage[alleTage.length - 1])}` });
    const lang = tl.filter(t => fenster(t.datum) > 10);
    k.push({ ok: !lang.length, text: "Höchstens 10 h Auditzeit je Auditor und Tag",
      info: lang.length ? lang.map(t => `${deDatum(t.datum)}: ${pcH(fenster(t.datum))} h – wird auf 10 h begrenzt`).join("; ") : "" });
    k.push({ ok: null, text: "Gesamtzeit = beauftragt, höchstens 50 % gemeinsam, Auditorenabstimmung ≤ 10 % je Tag, Pause/Fahrt nicht anrechenbar",
      info: "berücksichtigt der Creator beim Erstellen" });
    return `<h3>Prüfung Auditplan <span class="muted klein">(Kriterien des DQS-Prüfprotokolls, wie die Lampen in der Gesamtübersicht)</span></h3>
      <ul class="pc-pruefung klein">${k.map(x => `<li><span class="lampe ${x.ok === true ? "gruen" : x.ok === false ? "rot" : "grau"}"></span> ${esc(x.text)}
        ${x.info ? `<span class="muted">– ${esc(x.info)}</span>` : ""}</li>`).join("")}</ul>`;
  }
  function render() {
    const tl = tageListe();
    const benoetigt = P.folge.reduce((s, k) => s + summeOrt(k), 0);
    const verfuegbar = tl.reduce((s, t) => s + fenster(t.datum) * lanesAm(t.datum), 0)
      - Math.max(P.folge.filter(k => summeOrt(k) > 0).length - 1, 0) * (pcZahl(P.fahrzeit) || 0) / 60 * lanes;
    const reste = spalten.filter(sp => Math.abs(rest(sp)) >= 0.01);
    box.innerHTML = `<div class="row"><h2 style="margin:0">🧭 Auditplan Creator – ${esc(noetig ? ctx.stufenName[stufe] : "Auditplan")}</h2><span class="spacer"></span>
        <button type="button" class="ghost klein" data-pc="schliessen">✕</button></div>
      <p class="muted klein">Voreinstellungen aus Stammdaten, Kalkulation und Beauftragung – alles änderbar. Das Audit beginnt immer am Hauptstandort.</p>

      <h3>Audittage <span class="muted klein">(anhaken, an welchen Tagen auditiert wird)</span></h3>
      <div class="tabelle-scroll"><table class="zeiten pc-tage"><thead><tr><th></th><th>Tag</th><th>Tagesbeginn</th><th>Tagesende</th>
        ${team.length > 1 ? `<th title="Welcher Auditor ist an diesem Tag verfügbar?">Verfügbar</th>` : ""}
        <th title="Remote auditiert: alle Sessions des Tages remote, keine Fahrten zwischen Standorten">Remote</th>
        ${nurStufe1 ? "" : `<th title="Dokumentenprüfung: Der Kunde schickt Dokumente, die geprüft werden – Themen mit dokumentierter Information, Asset- und Risikomanagement; diese Themen kommen an den Tagen vor Ort nicht noch einmal vor">Dokumentenprüfung</th>`}
        <th title="Tagesende − Tagesbeginn, bei mehr als 6 Stunden abzüglich 30 Minuten Mittagspause">Zeitfenster</th></tr></thead><tbody>
        ${alleTage.map(d => { const dt = new Date(d + "T12:00:00"), an = gewaehlt.has(d);
          return `<tr class="${an ? "" : "pc-aus"} ${[0, 6].includes(dt.getDay()) ? "pc-we" : ""}"><td><input type="checkbox" data-pctag="${d}" ${an ? "checked" : ""} aria-label="auditiert"></td>
          <td>${pcWT[dt.getDay()]} ${esc(deDatum(d))}</td>
          <td><input type="time" data-pcb="${d}" value="${esc(P.tage[d].beginn)}" ${an ? "" : "disabled"}></td>
          <td><input type="time" data-pce="${d}" value="${esc(P.tage[d].ende)}" ${an ? "" : "disabled"}></td>
          ${team.length > 1 ? `<td class="pc-verf">${team.map(p => `<label title="${esc(p.name)}"><input type="checkbox" data-pcverf="${d}|${esc(p.kuerzel)}"
            ${!P.verf[d] || P.verf[d].includes(p.kuerzel) ? "checked" : ""} ${an ? "" : "disabled"}> ${esc(p.kuerzel)}</label>`).join("")}</td>` : ""}
          <td class="mitte"><label class="pc-remote"><input type="checkbox" data-pcremote="${d}" ${P.remote[d] ? "checked" : ""} ${an ? "" : "disabled"}
            aria-label="remote"> ${P.remote[d] ? "ja" : "nein"}</label></td>
          ${nurStufe1 ? "" : `<td class="mitte"><label class="pc-remote"><input type="checkbox" data-pcdok="${d}" ${P.dok[d] ? "checked" : ""} ${an ? "" : "disabled"}
            aria-label="Dokumentenprüfung"> ${P.dok[d] ? "ja" : "nein"}</label></td>`}
          <td>${an ? pcH(fenster(d)) + " h" : "–"}</td></tr>`; }).join("")}
        </tbody></table></div>
      <div class="row klein">Für alle Tage: <input type="time" id="pc-alle-b" value="${esc(P.tage[(tl[0] || { datum: alleTage[0] }).datum].beginn)}"> –
        <input type="time" id="pc-alle-e" value="${esc(P.tage[(tl[0] || { datum: alleTage[0] }).datum].ende)}">
        <button type="button" class="klein sekundaer" data-pc="alle">übernehmen</button>
        <span class="spacer"></span>${nurStufe1 ? "" : `<label>Fahrzeit zwischen Standorten <input id="pc-fahrzeit" inputmode="numeric" style="width:60px" value="${esc(String(P.fahrzeit))}"> min</label>`}</div>
      ${auditorTabelle(tl)}
      ${vorabPruefung(tl)}
      ${nurStufe1 ? `<p class="klein">Beauftragte Auditzeit Stufe 1: <b>${ctx.sollStufe("stufe1") == null ? "–" : pcH(ctx.sollStufe("stufe1")) + " h"}</b>, komplett am Hauptstandort
        (${esc((haupt || {}).name || "Hauptstandort")}). Zeitfenster der gewählten Tage: <b>${pcH(tl.reduce((s, t) => s + fenster(t.datum), 0))} h</b> je Auditor.</p>` : ""}

      ${nurStufe1 ? s1Html() : ""}
      ${nurStufe1 ? "" : `<h3>Auditzeit je Standort <span class="muted klein">(Stunden, auf halbe Stunden gerundet; grau = Kalkulation)</span></h3>
      <div class="tabelle-scroll"><table class="zeiten pc-orte"><thead><tr><th></th><th>Standort</th>
        ${spalten.map(sp => `<th>${esc(sp.name)}</th>`).join("")}<th>Summe</th></tr></thead><tbody>
        ${P.folge.map((k, i) => { const o = ort(k);
          return `<tr class="pc-ziel" data-pcort="${esc(k)}"><td class="pc-nr">${i + 1}.
            ${o.haupt ? "" : `<button type="button" class="mini ghost" data-pcauf="${i}" ${i <= 1 ? "disabled" : ""} title="früher">↑</button><button type="button" class="mini ghost" data-pcab="${i}" ${i >= P.folge.length - 1 ? "disabled" : ""} title="später">↓</button>`}</td>
            <td><b>${esc(o.name)}</b> ${o.haupt ? `<span class="badge ok">Hauptstandort</span>` : ""}<div class="muted klein">${esc(o.ort || "")}</div></td>
            ${spalten.map(sp => `<td><input data-pcw="${esc(k)}|${esc(sp.key)}" inputmode="decimal" style="width:70px" value="${esc(pcH(pcZahl(P.werte[k][sp.key]) || 0))}">
              <div class="muted klein" title="Kalkulation">${o.kalk[sp.key] ? pcH(o.kalk[sp.key]) : "–"}</div></td>`).join("")}
            <td><b>${pcH(summeOrt(k))} h</b></td></tr>`; }).join("")}
        <tr class="summe"><td></td><td>Summe</td>${spalten.map(sp => `<td>${pcH(summeSp(sp))} h</td>`).join("")}<td>${pcH(spalten.reduce((s, sp) => s + summeSp(sp), 0))} h</td></tr>
        <tr><td></td><td>Beauftragt</td>${spalten.map(sp => `<td>${sp.soll == null ? "–" : pcH(sp.soll) + " h"}</td>`).join("")}<td>${sollAudit == null ? "–" : pcH(sollAudit) + " h"}</td></tr>
        </tbody></table></div>
      <div class="pc-reste">${reste.length ? `<span class="klein"><b>Restsumme</b> – mit dem Anfasser auf einen Standort ziehen:</span>
        ${reste.map(sp => { const r = rest(sp); return `<span class="pc-rest ${r < 0 ? "minus" : ""}" draggable="true" data-pcrest="${esc(sp.key)}"
          title="${r < 0 ? "Zu viel verteilt – auf einen Standort ziehen, um dort zu kürzen" : "Auf einen Standort ziehen"}">⠿ ${esc(sp.name)}: ${r < 0 ? "zu viel " : ""}${pcH(Math.abs(r))} h</span>`; }).join("")}`
        : `<span class="badge ok">Gesamtauditzeit vollständig verteilt</span>`}</div>
      ${(basis.hinweise || []).length ? `<ul class="klein muted">${basis.hinweise.map(h => `<li>${esc(h)}</li>`).join("")}</ul>` : ""}
      <p class="klein">Benötigt: <b>${pcH(benoetigt)} Auditorenstunden</b> · Zeitfenster der Tage × verfügbare Auditoren, abzüglich Fahrten: <b>${pcH(verfuegbar)} h</b>
        ${verfuegbar + 0.01 < benoetigt ? `<span class="badge err">reicht nicht – Tagesende verlängern oder Tag dazunehmen</span>`
          : `<span class="badge ok">passt</span>`}
        <span class="muted">(Abstimmung, Eröffnung und Abschluss zählen mit zur Auditzeit)</span></p>`}

      <div class="row" style="margin-top:10px">${nurStufe1 ? "" : `<button type="button" class="sekundaer klein" data-pc="reset">↺ Zurück auf Kalkulation</button>`}
        <span class="spacer"></span><button type="button" class="sekundaer" data-pc="schliessen">Abbrechen</button>
        <button type="button" data-pc="erstellen">🗓 Auditplan erstellen</button></div>`;
    binden();
  }

  function binden() {
    $$("[data-s1]", box).forEach(cb => cb.onchange = () => { const k = cb.dataset.s1;
      P.s1aus = cb.checked ? P.s1aus.filter(x => x !== k) : [...new Set([...P.s1aus, k])]; speichern(); });
    if ($("[data-pc=s1neu]", box)) $("[data-pc=s1neu]", box).onclick = () => s1Vorschlaege();
    $$("[data-pc=schliessen]", box).forEach(b => b.onclick = () => dlg.close());
    $$("[data-pctag]", box).forEach(cb => cb.onchange = () => {
      if (cb.checked) gewaehlt.add(cb.dataset.pctag); else gewaehlt.delete(cb.dataset.pctag); auswahlSpeichern(); render(); });
    $$("[data-pcverf]", box).forEach(cb => cb.onchange = () => {
      const [d, k] = cb.dataset.pcverf.split("|");
      const aktuell = P.verf[d] || team.map(p => p.kuerzel);
      const neu = cb.checked ? [...new Set([...aktuell, k])] : aktuell.filter(x => x !== k);
      if (!neu.some(x => laneK.includes(x)) && laneK.length) { toast("Mindestens ein Auditor muss an diesem Tag verfügbar sein.", true); return render(); }
      P.verf[d] = neu.length === team.length ? null : neu; speichern(); render(); });
    $$("[data-pcremote]", box).forEach(cb => cb.onchange = () => { P.remote[cb.dataset.pcremote] = cb.checked; speichern(); render(); });
    $$("[data-pcdok]", box).forEach(cb => cb.onchange = () => { P.dok[cb.dataset.pcdok] = cb.checked; speichern(); render(); });
    $$("[data-pcb],[data-pce]", box).forEach(inp => inp.onchange = () => {
      const d = inp.dataset.pcb || inp.dataset.pce; P.tage[d][inp.dataset.pcb ? "beginn" : "ende"] = inp.value; speichern(); render(); });
    const alle = $("[data-pc=alle]", box);
    if (alle) alle.onclick = () => { const b = $("#pc-alle-b", box).value, e = $("#pc-alle-e", box).value;
      tageListe().forEach(x => { const t = P.tage[x.datum]; if (b) t.beginn = b; if (e) t.ende = e; }); speichern(); render(); };
    if ($("#pc-fahrzeit", box)) $("#pc-fahrzeit", box).onchange = e => { P.fahrzeit = Math.max(0, parseInt(e.target.value, 10) || 0); speichern(); render(); };
    $$("[data-pcw]", box).forEach(inp => inp.onchange = () => {
      const [k, sp] = inp.dataset.pcw.split("|"), v = pcZahl(inp.value);
      if (v == null || v < 0) { toast("Bitte eine Zahl ≥ 0 eintragen.", true); return render(); }
      if (Math.abs(v * 2 - Math.round(v * 2)) > 1e-6) toast("Hinweis: kein Vielfaches einer halben Stunde.", true, 5000);
      P.werte[k][sp] = v; speichern(); render(); });
    $$("[data-pcauf]", box).forEach(b => b.onclick = () => { const i = +b.dataset.pcauf; [P.folge[i - 1], P.folge[i]] = [P.folge[i], P.folge[i - 1]]; speichern(); render(); });
    $$("[data-pcab]", box).forEach(b => b.onclick = () => { const i = +b.dataset.pcab; [P.folge[i + 1], P.folge[i]] = [P.folge[i], P.folge[i + 1]]; speichern(); render(); });
    const reset = $("[data-pc=reset]", box);
    if (reset) reset.onclick = () => { P.werte = Object.fromEntries(basis.standorte.map(o => [o.key, { ...o.gerundet }]));
      P.folge = basis.standorte.map(o => o.key); speichern(); render(); };
    // Drag & Drop der Restsumme
    $$("[data-pcrest]", box).forEach(ch => ch.ondragstart = e => { e.dataTransfer.setData("text/plain", "pcrest:" + ch.dataset.pcrest); e.dataTransfer.effectAllowed = "move"; });
    $$(".pc-ziel", box).forEach(row => {
      row.ondragover = e => { e.preventDefault(); row.classList.add("drueber"); };
      row.ondragleave = () => row.classList.remove("drueber");
      row.ondrop = e => { e.preventDefault(); row.classList.remove("drueber");
        const d = e.dataTransfer.getData("text/plain"); if (!d.startsWith("pcrest:")) return;
        mengeFragen(row.dataset.pcort, d.slice(7)); };
    });
    $("[data-pc=erstellen]", box).onclick = erstellen;
  }

  function mengeFragen(k, spKey) {
    const sp = spalten.find(x => x.key === spKey), r = rest(sp), o = ort(k);
    if (!sp || Math.abs(r) < 0.01) return;
    const minus = r < 0, max = Math.abs(r);
    $(".pc-menge-text", mengeDlg).innerHTML = `<b>${esc(sp.name)}</b> – ${minus ? "zu viel verteilt" : "Restsumme"}: <b>${pcH(max)} h</b><br>
      Wie viele Stunden ${minus ? "bei" : "auf"} <b>${esc(o.name)}</b> ${minus ? "kürzen" : "verteilen"}?`;
    const inp = $("#pc-menge-wert", mengeDlg);
    inp.value = pcH(max);
    $(".pc-menge-hinweis", mengeDlg).textContent = `Höchstens ${pcH(max)} h. Für weitere Standorte die Restsumme erneut ziehen.`;
    mengeDlg.returnValue = "";
    mengeDlg.onclose = () => {
      if (mengeDlg.returnValue !== "ok") return;
      let v = pcZahl(inp.value);
      if (v == null || v <= 0) return;
      v = Math.min(v, max);
      const alt = pcZahl(P.werte[k][spKey]) || 0;
      P.werte[k][spKey] = Math.max(0, Math.round((alt + (minus ? -v : v)) * 100) / 100);
      speichern(); render();
    };
    mengeDlg.showModal();
    inp.select();
  }

  async function erstellen() {
    const tl = tageListe();
    if (!tl.length) return toast("Bitte die Tage anhaken, an denen auditiert wird.", true);
    const offen = nurStufe1 ? [] : spalten.filter(sp => Math.abs(rest(sp)) >= 0.01);
    if (offen.length && !confirm(`Die Gesamtauditzeit passt noch nicht zur Beauftragung:\n\n${offen.map(sp => `• ${sp.name}: ${rest(sp) > 0 ? "Rest" : "zu viel"} ${pcH(Math.abs(rest(sp)))} h`).join("\n")}\n\nTrotzdem den Plan erstellen?`)) return;
    const body = {
      tage: tl.map(t => ({ datum: t.datum, stufe: t.stufe, beginn: P.tage[t.datum].beginn, ende: P.tage[t.datum].ende,
        ...(P.verf[t.datum] ? { auditoren: P.verf[t.datum] } : {}), ...(P.remote[t.datum] ? { remote: true } : {}),
        ...(!nurStufe1 && P.dok[t.datum] ? { dokpruefung: true } : {}) })),
      standorte: P.folge.map(k => ({ name: ort(k).name, haupt: ort(k).haupt, adresse: ort(k).adresse || "", stunden: summeOrt(k) })),
      soll_s1: nurStufe1 ? ctx.sollStufe("stufe1") : null, fahrzeit: P.fahrzeit,
      stufe1_themen: nurStufe1 && S1 ? (S1.vorschlaege || []).filter(v => !P.s1aus.includes(v.thema)).map(v => ({ prozess: v.thema, norm: v.norm })) : [],
    };
    let r;
    try {
      r = await api("POST", `/api/audits/${a.id}/planung/creator`, body);
      if (r.rueckfrage) { if (!confirm(r.rueckfrage)) return; r = await api("POST", `/api/audits/${a.id}/planung/creator`, { ...body, ersetzen: true }); }
    } catch (e) { return toast(e.message, true, 12000); }
    await speichern();
    dlg.close();
    toast(`Auditplan erstellt: ${r.tage} Audittag(e), ${r.zeilen} Zeile(n)` + (r.ersetzt ? `, ${r.ersetzt} bisherige(r) Tag(e) ersetzt (aufbewahrt)` : "") + "."
      + ((r.je_standort || []).length ? " Je Standort: " + r.je_standort.map(x => `${x.name} ${pcH(x.geplant_h)} h`).join(", ") + "." : "")
      + (r.hinweise.length ? " Bitte prüfen: " + r.hinweise.join(" ") : ""), !!r.hinweise.length, 15000);
    ctx.fertig();
  }

  render();
  if (!dlg.open) dlg.showModal();
  if (nurStufe1) s1Auto();
}
