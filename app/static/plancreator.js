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

// ctx: { a, sd, pi, piSpeichern, stufen, gewaehlteTage, sollStufe, stdZeilen, noetig, istDqs, stufenName, fertig }
async function planCreator(ctx) {
  const { a, sd, noetig } = ctx;
  const tageListe = ctx.stufen.flatMap(st => ctx.gewaehlteTage(st).map(d => ({ datum: d, stufe: st })))
    .sort((x, y) => x.datum.localeCompare(y.datum));
  if (!tageListe.length) return toast("Bitte zuerst die Tage anhaken, an denen auditiert wird.", true);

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
  const nurStufe1 = tageListe.every(x => noetig && x.stufe === "stufe1");

  let basis;
  try { basis = await api("POST", `/api/audits/${a.id}/planung/creator/basis`, { spalten }); }
  catch (e) { return toast(e.message, true, 9000); }

  const gem = (ctx.pi && ctx.pi.creator) || {};
  const keys = basis.standorte.map(o => o.key);
  const passt = gem.werte && Object.keys(gem.werte).length === keys.length && keys.every(k => gem.werte[k]);
  const P = {
    tage: Object.fromEntries(tageListe.map(t => [t.datum, { beginn: (gem.tage || {})[t.datum]?.beginn || (ctx.pi && ctx.pi.vorschlag_beginn) || "09:00",
      ende: (gem.tage || {})[t.datum]?.ende || "17:30" }])),
    werte: passt ? JSON.parse(JSON.stringify(gem.werte)) : Object.fromEntries(basis.standorte.map(o => [o.key, { ...o.gerundet }])),
    folge: passt && Array.isArray(gem.folge) && gem.folge.length === keys.length && gem.folge.every(k => keys.includes(k)) ? [...gem.folge] : keys,
    fahrzeit: gem.fahrzeit ?? 30,
  };
  const ort = k => basis.standorte.find(o => o.key === k);
  // Hauptstandort immer vorn
  const haupt = basis.standorte.find(o => o.haupt);
  if (haupt) P.folge = [haupt.key, ...P.folge.filter(k => k !== haupt.key)];

  const lanes = [...new Set(["Auditleiter", 1, 2, 3, 4, 5, 6].map(k => String(sd[typeof k === "number" ? "Auditor" + k : k] || "").trim()).filter(v => v && v !== "---"))].length || 1;
  const summeOrt = k => spalten.reduce((s, sp) => s + (pcZahl(P.werte[k][sp.key]) || 0), 0);
  const summeSp = sp => P.folge.reduce((s, k) => s + (pcZahl(P.werte[k][sp.key]) || 0), 0);
  const rest = sp => sp.soll == null ? 0 : Math.round((sp.soll - summeSp(sp)) * 100) / 100;
  const fenster = d => { const t = P.tage[d], b = pcMin(t.beginn), e = pcMin(t.ende); if (b == null || e == null || e <= b) return 0;
    return (e - b - (e - b > 360 ? 30 : 0)) / 60; };
  const speichern = () => ctx.piSpeichern({ creator: { tage: P.tage, werte: P.werte, folge: P.folge, fahrzeit: P.fahrzeit } });

  const [dlg, mengeDlg] = pcDialoge();
  const box = $(".pc-inhalt", dlg);

  function render() {
    const tageS2 = tageListe.filter(t => !(noetig && t.stufe === "stufe1"));
    const s1Tage = tageListe.filter(t => noetig && t.stufe === "stufe1");
    const benoetigt = P.folge.reduce((s, k) => s + summeOrt(k), 0) / lanes;
    const verfuegbar = tageS2.reduce((s, t) => s + fenster(t.datum), 0)
      - Math.max(P.folge.filter(k => summeOrt(k) > 0).length - 1, 0) * (pcZahl(P.fahrzeit) || 0) / 60;
    const reste = spalten.filter(sp => Math.abs(rest(sp)) >= 0.01);
    box.innerHTML = `<div class="row"><h2 style="margin:0">🧭 Auditplan Creator</h2><span class="spacer"></span>
        <button type="button" class="ghost klein" data-pc="schliessen">✕</button></div>
      <p class="muted klein">Voreinstellungen aus Stammdaten, Kalkulation und Beauftragung – alles änderbar. Das Audit beginnt immer am Hauptstandort.</p>

      <h3>Audittage</h3>
      <div class="tabelle-scroll"><table class="zeiten pc-tage"><thead><tr><th>Tag</th>${noetig ? "<th>Stufe</th>" : ""}<th>Tagesbeginn</th><th>Tagesende</th>
        <th title="Tagesende − Tagesbeginn, bei mehr als 6 Stunden abzüglich 30 Minuten Mittagspause">Zeitfenster</th></tr></thead><tbody>
        ${tageListe.map(t => { const dt = new Date(t.datum + "T12:00:00");
          return `<tr><td>${pcWT[dt.getDay()]} ${esc(deDatum(t.datum))}</td>${noetig ? `<td>${esc(ctx.stufenName[t.stufe] || "")}</td>` : ""}
          <td><input type="time" data-pcb="${t.datum}" value="${esc(P.tage[t.datum].beginn)}"></td>
          <td><input type="time" data-pce="${t.datum}" value="${esc(P.tage[t.datum].ende)}"></td>
          <td>${pcH(fenster(t.datum))} h</td></tr>`; }).join("")}
        </tbody></table></div>
      <div class="row klein">Für alle Tage: <input type="time" id="pc-alle-b" value="${esc(P.tage[tageListe[0].datum].beginn)}"> –
        <input type="time" id="pc-alle-e" value="${esc(P.tage[tageListe[0].datum].ende)}">
        <button type="button" class="klein sekundaer" data-pc="alle">übernehmen</button>
        <span class="spacer"></span><label>Fahrzeit zwischen Standorten <input id="pc-fahrzeit" inputmode="numeric" style="width:60px" value="${esc(String(P.fahrzeit))}"> min</label></div>
      ${s1Tage.length ? `<p class="muted klein">${esc(ctx.stufenName.stufe1 || "Stufe 1")}: ${pcH(ctx.sollStufe("stufe1") || 0)} h, komplett am Hauptstandort.</p>` : ""}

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
      <p class="klein">Benötigt je Auditor: <b>${pcH(benoetigt)} h</b> (${lanes} Auditor${lanes > 1 ? "en parallel" : ""}) · Zeitfenster der Tage abzüglich Fahrten: <b>${pcH(verfuegbar)} h</b>
        ${verfuegbar + 0.01 < benoetigt ? `<span class="badge err">reicht nicht – Tagesende verlängern oder Tag dazunehmen</span>`
          : `<span class="badge ok">passt</span>`}
        <span class="muted">(Abstimmung, Eröffnung und Abschluss zählen mit zur Auditzeit)</span></p>`}

      <div class="row" style="margin-top:10px"><button type="button" class="sekundaer klein" data-pc="reset">↺ Zurück auf Kalkulation</button>
        <span class="spacer"></span><button type="button" class="sekundaer" data-pc="schliessen">Abbrechen</button>
        <button type="button" data-pc="erstellen">🗓 Auditplan erstellen</button></div>`;
    binden();
  }

  function binden() {
    $$("[data-pc=schliessen]", box).forEach(b => b.onclick = () => dlg.close());
    $$("[data-pcb],[data-pce]", box).forEach(inp => inp.onchange = () => {
      const d = inp.dataset.pcb || inp.dataset.pce; P.tage[d][inp.dataset.pcb ? "beginn" : "ende"] = inp.value; speichern(); render(); });
    const alle = $("[data-pc=alle]", box);
    if (alle) alle.onclick = () => { const b = $("#pc-alle-b", box).value, e = $("#pc-alle-e", box).value;
      Object.values(P.tage).forEach(t => { if (b) t.beginn = b; if (e) t.ende = e; }); speichern(); render(); };
    $("#pc-fahrzeit", box).onchange = e => { P.fahrzeit = Math.max(0, parseInt(e.target.value, 10) || 0); speichern(); render(); };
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
    const offen = nurStufe1 ? [] : spalten.filter(sp => Math.abs(rest(sp)) >= 0.01);
    if (offen.length && !confirm(`Die Gesamtauditzeit passt noch nicht zur Beauftragung:\n\n${offen.map(sp => `• ${sp.name}: ${rest(sp) > 0 ? "Rest" : "zu viel"} ${pcH(Math.abs(rest(sp)))} h`).join("\n")}\n\nTrotzdem den Plan erstellen?`)) return;
    const body = {
      tage: tageListe.map(t => ({ datum: t.datum, stufe: t.stufe, beginn: P.tage[t.datum].beginn, ende: P.tage[t.datum].ende })),
      standorte: P.folge.map(k => ({ name: ort(k).name, haupt: ort(k).haupt, stunden: summeOrt(k) })),
      soll_s1: noetig ? ctx.sollStufe("stufe1") : null, fahrzeit: P.fahrzeit,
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
}
