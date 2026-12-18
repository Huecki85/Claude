/* DQS (Ben, 18.12.2026):
   - Reiter „Bewertung des Managementsystems“: ein Textfeld, je Thema ein Absatz (Standardtext, aus dem Audit individualisiert),
     wächst mit den Notizen; eigene Änderungen bleiben, neue automatische Fassung kommt als Vorschlag.
   - Reiter „ISO 27001-Checkliste“ bei den Dokumenten: Excel-Checkliste ISMS_F003 mit Grün/Rot-Status und Liste der offenen
     Felder (Klick springt zum Feld). */

const MSB_STATUS = {
  individuell: ["ok", "individualisiert", "Standardtext mit Angaben aus dem Audit ergänzt"],
  standard: ["", "Standardtext", "Zu diesem Thema gibt es (noch) nichts Spezifisches in Notizen/Feststellungen"],
  eigen: ["info", "selbst geändert", "Dein Text – wird nicht automatisch überschrieben"],
  offen: ["warn", "wird erzeugt", "Noch nicht erzeugt"],
  na: ["", "n.A.", "Von dir auf nicht anwendbar gesetzt"],
  entfaellt: ["", "entfällt", ""],
};

async function tabMsBewertung(t) {
  const a = S.audit;
  let D;
  try { D = await api("GET", `/api/audits/${a.id}/dqs-bewertung`); }
  catch (e) { t.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  const kiText = k => k.wahl === "aus" ? "keine KI – Standardtexte" : k.wahl === "claude" ? "Claude (Cloud)" : `lokale KI${k.modell ? " (" + k.modell + ")" : ""}${k.bereit ? "" : " – nicht bereit, Standardtexte"}`;
  t.innerHTML = `
    <div class="row"><h2 style="margin:0">Bewertung des Managementsystems und seiner Prozesse</h2><span class="spacer"></span>
      <span class="badge" title="KI für diesen Einsatzfall – auf der Seite „Prompts“ änderbar">${esc(kiText(D.ki))}</span>
      <a href="#/prompts" class="klein">Prompt/KI ändern</a></div>
    <p class="muted klein">Je Thema ein Absatz. Ohne spezifische Angaben im Audit bleibt dein Standardtext stehen, sonst wird er mit
      Angaben aus Notizen, Transkripten und Feststellungen individualisiert. Ändern sich die Notizen, wird der Text nach kurzer Zeit
      automatisch aktualisiert. Was du hier selbst änderst, bleibt – eine neue automatische Fassung erscheint rechts als Vorschlag.
      Die Standardtexte bearbeitest du unter Einstellungen (Textbausteine der Auditzusammenfassung).</p>
    <div class="zf-layout">
      <div class="card">
        <div class="row"><span id="msb-stand" class="muted klein"></span><span class="spacer"></span>
          <button type="button" class="sekundaer" id="msb-kopieren">📋 Kopieren</button>
          <button type="button" class="sekundaer" id="msb-std" title="Alle Absätze auf die automatische Fassung zurücksetzen (eigene Änderungen gehen verloren)">Eigene Änderungen verwerfen</button>
          <button type="button" id="msb-neu">↻ Jetzt aktualisieren</button></div>
        ${D.fehler ? `<div class="hinweis err klein">Letzte Aktualisierung fehlgeschlagen: ${esc(D.fehler)}</div>` : ""}
        ${D.frei ? `<div class="hinweis warn klein">Du hast die Absätze zusammengelegt oder ergänzt – der Text wird deshalb nicht mehr automatisch geändert; neue Fassungen erscheinen rechts als Vorschlag.</div>` : ""}
        <textarea id="msb-text" rows="34" style="width:100%" placeholder="Wird erzeugt …">${esc(D.text)}</textarea>
        <div class="row"><span class="spacer"></span><span id="msb-info" class="muted klein"></span></div>
      </div>
      <aside class="zf-seite"><div class="card"><h3 style="margin:0 0 6px">Themen</h3><div id="msb-themen"></div></div></aside>
    </div>`;
  const ta = $("#msb-text", t), info = $("#msb-info", t);
  const stand = () => {
    $("#msb-stand", t).textContent = D.laeuft ? "wird gerade aktualisiert …" : !D.aktuell ? "Aktualisierung steht an …"
      : D.zeit ? `automatisch aktualisiert ${deZeit(D.zeit)}` : "";
  };
  stand();
  let tm = null, gespeichert = D.text;
  const speichern = async () => {
    clearTimeout(tm); tm = null;
    if (ta.value === gespeichert) return;
    try { await api("PUT", `/api/audits/${a.id}/dqs-bewertung`, { text: ta.value }); gespeichert = ta.value;
      info.textContent = `gespeichert ${new Date().toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })}`; }
    catch (e) { info.textContent = "nicht gespeichert"; toast(e.message, true, 8000); }
  };
  ta.oninput = () => { info.textContent = "wird gespeichert …"; clearTimeout(tm); tm = setTimeout(speichern, 800); };
  ta.onblur = () => { if (tm) speichern(); };
  $("#msb-kopieren", t).onclick = async () => {
    try { await navigator.clipboard.writeText(ta.value); toast("Text kopiert."); }
    catch (e) { ta.select(); document.execCommand("copy"); toast("Text kopiert."); }
  };
  $("#msb-neu", t).onclick = async () => {
    await speichern();
    await tryApi("POST", `/api/audits/${a.id}/dqs-bewertung/aktualisieren`, {});
    D.laeuft = true; stand(); warte();
  };
  $("#msb-std", t).onclick = async () => {
    if (!confirm("Alle selbst geänderten Absätze durch die automatische Fassung ersetzen?")) return;
    await speichern();
    await tryApi("POST", `/api/audits/${a.id}/dqs-bewertung/aktualisieren`, { standard: true });
    tabMsBewertung(t);
  };
  const themen = () => {
    let gruppe = null;
    $("#msb-themen", t).innerHTML = D.themen.map(x => {
      const [k, l, tip] = MSB_STATUS[x.status] || ["", x.status, ""];
      const kopf = x.gruppe && x.gruppe !== gruppe ? `<div class="klein" style="margin:10px 0 4px;font-weight:600">${esc(gruppe = x.gruppe)}</div>` : "";
      return `${kopf}<div class="msb-thema" style="padding:5px 0;border-top:1px solid #e5e5e5">
        <div class="row"><span class="klein" title="${esc(x.vorgabe)}">${esc(x.titel || x.kurz)}</span><span class="spacer"></span>
          <span class="badge ${k}" title="${esc(x.status === "entfaellt" ? x.grund : tip)}">${esc(l)}</span>
          ${x.status === "entfaellt" ? `<button type="button" class="klein sekundaer" data-mit="${esc(x.id)}" title="${esc(x.grund)}">einbeziehen</button>`
            : x.status === "na" ? `<button type="button" class="klein sekundaer" data-na="${esc(x.id)}" data-an="0">n.A. aufheben</button>`
            : `<button type="button" class="klein ghost" data-na="${esc(x.id)}" data-an="1" title="Thema weglassen">n.A.</button>`}
          ${x.erzwungen ? `<button type="button" class="klein ghost" data-mit-aus="${esc(x.id)}" title="wieder nach Bedingung">↺</button>` : ""}</div>
        ${x.vorschlag ? `<div class="hinweis warn klein" style="margin-top:4px"><b>Neue Fassung aus dem Audit:</b> ${esc(x.vorschlag)}
          <div class="row" style="margin-top:4px"><span class="spacer"></span><button type="button" class="klein sekundaer" data-vs="${x.nr}" data-ja="0">Verwerfen</button>
          <button type="button" class="klein" data-vs="${x.nr}" data-ja="1">Übernehmen</button></div></div>` : ""}</div>`;
    }).join("") || `<div class="muted klein">Keine Standardtexte hinterlegt (Einstellungen → Textbausteine).</div>`;
    $$("[data-na]", t).forEach(b => (b.onclick = async () => { await tryApi("PUT", `/api/audits/${a.id}/dqs-bewertung/thema`, { id: b.dataset.na, na: b.dataset.an === "1" }); tabMsBewertung(t); }));
    $$("[data-mit]", t).forEach(b => (b.onclick = async () => { await tryApi("PUT", `/api/audits/${a.id}/dqs-bewertung/thema`, { id: b.dataset.mit, erzwingen: true }); tabMsBewertung(t); }));
    $$("[data-mit-aus]", t).forEach(b => (b.onclick = async () => { await tryApi("PUT", `/api/audits/${a.id}/dqs-bewertung/thema`, { id: b.dataset.mitAus, erzwingen: false }); tabMsBewertung(t); }));
    $$("[data-vs]", t).forEach(b => (b.onclick = async () => {
      await speichern();
      await tryApi("POST", `/api/audits/${a.id}/dqs-bewertung/vorschlag`, { nr: +b.dataset.vs, uebernehmen: b.dataset.ja === "1" });
      tabMsBewertung(t);
    }));
  };
  themen();
  // Solange im Hintergrund aktualisiert wird: nachladen (nur wenn du gerade nicht tippst)
  let pollT = null;
  const warte = () => {
    clearTimeout(pollT);
    pollT = setTimeout(async () => {
      if (S.tab !== "msbewertung" || !document.body.contains(ta)) return;
      let n;
      try { n = await api("GET", `/api/audits/${a.id}/dqs-bewertung`); } catch (e) { return warte(); }
      const tippt = document.activeElement === ta || tm;
      if (!tippt && n.text !== gespeichert) { ta.value = n.text; gespeichert = n.text; }
      D = n; stand(); themen();
      if (D.laeuft || !D.aktuell) warte();
    }, 5000);
  };
  if (D.laeuft || !D.aktuell) warte();
}

/* ---------------------------------------------------------------- ISO-27001-Checkliste (Excel) */

async function tabIsoCheckliste(t) {
  const a = S.audit;
  let C;
  try { C = await api("GET", `/api/audits/${a.id}/iso-checkliste`); }
  catch (e) { t.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  if (!C.datei) {
    t.innerHTML = `<div class="card"><p>${esc(C.hinweis || "Die Checkliste liegt noch nicht im Auditordner.")}</p>
      ${C.vorlage ? `<div class="row"><span class="spacer"></span><button id="ck-anlegen">Checkliste anlegen</button></div>` : ""}</div>`;
    if ($("#ck-anlegen")) $("#ck-anlegen").onclick = async () => { await tryApi("POST", `/api/audits/${a.id}/iso-checkliste/aktualisieren`, {}); setTimeout(() => { ladeDokReiter(); tabIsoCheckliste(t); }, 1500); };
    return;
  }
  const nurOffen = localStorage.getItem("ckNurOffen") === "1";
  const offenSet = () => new Set(C.offen.map(o => o.ref));
  const spalten = [C.spalte].concat(C.stufe1 && C.spalte !== "F" ? ["F"] : []);
  const feld = (f, art, z) => {
    const offen = offenSet().has(f.ref);
    const eig = f.eigen ? `<button type="button" class="klein ghost ck-auto" data-auto="${f.ref}" title="Eigener Wert – zurück zum automatischen Wert${f.auto ? ": „" + esc(String(f.auto).slice(0, 200)) + "“" : " (leer)"}">✎↺</button>` : "";
    if (art === "wahl") return `<div class="ck-feld${offen ? " ck-offen" : ""}"><select data-ref="${f.ref}" class="klein">
      <option value="">–</option>${C.werte_liste.map(w => `<option ${w === f.wert ? "selected" : ""}>${esc(w)}</option>`).join("")}</select>${eig}</div>`;
    return `<div class="ck-feld${offen ? " ck-offen" : ""}"><textarea data-ref="${f.ref}" rows="${art === "E" ? 3 : 2}" placeholder="${z.plan[C.spalte] === "O" ? "optional" : ""}">${esc(f.wert == null ? "" : f.wert)}</textarea>${eig}</div>`;
  };
  t.innerHTML = `
    <div class="row"><h2 style="margin:0">ISO 27001-Checkliste</h2><span class="muted klein">${esc(C.datei)}</span><span class="spacer"></span>
      <label class="klein">Bewertung in Spalte <select id="ck-spalte" class="klein" style="width:auto">
        <option value="">automatisch (${esc(C.spalten[C.spalte])})</option>
        ${Object.entries(C.spalten).map(([k, l]) => `<option value="${k}" ${C.spalte_manuell === k ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></label>
      <label class="klein"><input type="checkbox" id="ck-nuroffen" ${nurOffen ? "checked" : ""}> nur offene Controls</label>
      <button type="button" id="ck-neu">↻ Aus dem Audit aktualisieren</button></div>
    <p class="muted klein">Gefüllt aus den Notizen der Sessions (Normbezug der Auditplanung), den eingesehenen Dokumenten und den Feststellungen;
      aktualisiert sich, sobald sich Notizen oder Feststellungen ändern. Eigene Eingaben (✎) gehen vor und werden nie automatisch überschrieben.
      Bewertung: checked = auditiert ohne Befund, str = Stärke, OFI = Verbesserungspotenzial, nc2/NC1 = Neben-/Hauptabweichung.</p>
    ${Object.keys(C.abweichungen || {}).length ? `<div class="hinweis warn"><b>Die Datei wurde außerhalb der App geändert</b> (${Object.keys(C.abweichungen).length} Felder, z. B. ${esc(Object.keys(C.abweichungen).slice(0, 6).join(", "))}).
      Bis zur Entscheidung schreibt die App nichts in die Datei.
      <div class="row" style="margin-top:6px"><span class="spacer"></span><button type="button" class="sekundaer" id="ck-app">App-Stand schreiben (Excel-Fassung wird gesichert)</button>
      <button type="button" id="ck-excel">Excel-Werte übernehmen</button></div></div>` : ""}
    ${C.gesperrt ? `<div class="hinweis warn klein">Die Checkliste ist in Excel geöffnet – Änderungen werden geschrieben, sobald sie geschlossen ist.</div>` : ""}
    ${C.laeuft ? `<div class="hinweis klein">Wird gerade aus dem Audit aktualisiert …</div>` : ""}
    <div class="zf-layout">
      <div>
        <div class="card"><h3 style="margin:0 0 6px">Kopf</h3><div class="ck-kopf">
          ${C.kopf.map(k => `<label class="klein"><span>${esc(k.label)}${k.pflicht ? "" : " (optional)"}</span>
            <div class="ck-feld${C.offen.some(o => o.ref === k.ref) ? " ck-offen" : ""}">${k.ref === "D7"
              ? `<select data-ref="D7">${["Deutsch", "English"].map(x => `<option ${x === k.wert ? "selected" : ""}>${x}</option>`).join("")}</select>`
              : `<input data-ref="${k.ref}" value="${esc(k.wert == null ? "" : String(k.wert))}">`}${k.eigen ? `<button type="button" class="klein ghost ck-auto" data-auto="${k.ref}" title="zurück zum Wert aus den Stammdaten">✎↺</button>` : ""}</div></label>`).join("")}
        </div></div>
        <div class="card" id="ck-tabelle" style="overflow-x:auto"><table class="ck-tab"><thead><tr><th>Control</th><th>Referenz Dokumente</th><th>Audit Nachweise</th>
          ${spalten.map(s => `<th>${esc(C.spalten[s])}</th>`).join("")}<th>Verbesserungen/Maßnahmen, n.a.</th></tr></thead><tbody>
          ${C.zeilen.map(z => `<tr data-zeile="${z.zeile}" class="${z.plan[C.spalte] === "O" ? "ck-optional" : ""}">
            <td class="klein"><b>${esc(z.control)}</b> ${esc(z.titel)}<div class="muted">${esc(z.prozess)} · ${z.plan[C.spalte] === "O" ? "optional" : "Pflicht"}</div></td>
            <td>${feld(z.felder.D, "D", z)}</td><td>${feld(z.felder.E, "E", z)}</td>
            ${spalten.map(s => `<td>${feld(z.felder[s], "wahl", z)}</td>`).join("")}
            <td>${feld(z.felder.J, "J", z)}</td></tr>`).join("")}
        </tbody></table></div>
      </div>
      <aside class="zf-seite"><div class="card" id="ck-status"></div></aside>
    </div>`;
  const zeigeStatus = () => {
    const ok = !C.offen.length;
    const je = {};
    C.offen.forEach(o => (je[o.control] = je[o.control] || []).push(o));
    $("#ck-status", t).innerHTML = `
      <div class="row"><span class="ck-lampe ${ok ? "gruen" : "rot"}" title="${ok ? "alle Pflichtfelder gefüllt" : "Pflichtfelder offen"}"></span>
        <h3 style="margin:0">${ok ? "Alles ausgefüllt" : `${C.offen.length} Felder offen`}</h3><span class="spacer"></span>
        <span class="badge ${ok ? "ok" : "err"}">${C.gefuellt} / ${C.gesamt}</span></div>
      <div class="muted klein" style="margin:4px 0 8px">Pflicht laut Prüfplan für ${esc(C.spalten[C.spalte])}. Klick springt zum Feld.</div>
      ${Object.entries(je).map(([c, l]) => `<div class="ck-offen-eintrag"><b class="klein">${esc(c)}</b> <span class="muted klein">${esc(l[0].titel || "")}</span>
        ${l.map(o => `<a href="#" class="klein ck-sprung" data-sprung="${o.ref}">${esc(o.label)}</a>`).join(" · ")}</div>`).join("")}
      ${C.optional && C.optional.length ? `<details class="klein" style="margin-top:8px"><summary>${C.optional.length} optionale Felder leer</summary>
        ${C.optional.map(o => `<a href="#" class="ck-sprung" data-sprung="${o.ref}">${esc(o.control)} ${esc(o.label)}</a>`).join("<br>")}</details>` : ""}`;
    $$("[data-sprung]", t).forEach(x => (x.onclick = e => { e.preventDefault(); springe(x.dataset.sprung); }));
    $$("[data-ref]", t).forEach(el => el.closest(".ck-feld") && el.closest(".ck-feld").classList.toggle("ck-offen", offenSet().has(el.dataset.ref)));
    filtern();
  };
  const filtern = () => {
    const an = $("#ck-nuroffen", t).checked, os = offenSet();
    $$("tr[data-zeile]", t).forEach(tr => { tr.hidden = an && ![...$$("[data-ref]", tr)].some(el => os.has(el.dataset.ref)); });
  };
  const springe = ref => {
    const el = $(`[data-ref="${ref}"]`, t);
    if (!el) return;
    const tr = el.closest("tr"); if (tr) tr.hidden = false;
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    el.focus({ preventScroll: true });
    const f = el.closest(".ck-feld"); if (f) { f.classList.add("ck-blink"); setTimeout(() => f.classList.remove("ck-blink"), 1600); }
  };
  const neuLaden = async () => {
    try { const n = await api("GET", `/api/audits/${a.id}/iso-checkliste`); C.offen = n.offen; C.optional = n.optional; C.gefuellt = n.gefuellt; C.gesamt = n.gesamt; }
    catch (e) { /* Anzeige bleibt */ }
    zeigeStatus(); ladeDokReiter();
  };
  const setzen = async (ref, wert) => {
    try {
      const r = await api("PUT", `/api/audits/${a.id}/iso-checkliste`, { ref, wert });
      if (r.abweichungen) toast("Die Datei wurde außerhalb der App geändert – bitte oben entscheiden.", true, 8000);
      else if (r.gesperrt) toast("In Excel geöffnet – wird nach dem Schließen geschrieben.", false, 6000);
      else zeigeGespeichert && zeigeGespeichert();
    } catch (e) { toast(e.message, true, 8000); }
  };
  $$("[data-ref]", t).forEach(el => {
    el.onchange = async () => { await setzen(el.dataset.ref, el.value); tabIsoCheckliste.markEigen(el); neuLaden(); };
  });
  $$("[data-auto]", t).forEach(b => (b.onclick = async () => { await setzen(b.dataset.auto, null); tabIsoCheckliste(t); }));
  $("#ck-nuroffen", t).onchange = e => { localStorage.setItem("ckNurOffen", e.target.checked ? "1" : "0"); filtern(); };
  $("#ck-spalte", t).onchange = async e => { await tryApi("PUT", `/api/audits/${a.id}/iso-checkliste/spalte`, { spalte: e.target.value }); tabIsoCheckliste(t); };
  $("#ck-neu", t).onclick = async () => { await tryApi("POST", `/api/audits/${a.id}/iso-checkliste/aktualisieren`, {}); toast("Checkliste wird aus dem Audit aktualisiert …"); setTimeout(() => tabIsoCheckliste(t), 4000); };
  if ($("#ck-app", t)) $("#ck-app", t).onclick = async () => { await tryApi("POST", `/api/audits/${a.id}/iso-checkliste/excel`, { uebernehmen: false }); tabIsoCheckliste(t); };
  if ($("#ck-excel", t)) $("#ck-excel", t).onclick = async () => { await tryApi("POST", `/api/audits/${a.id}/iso-checkliste/excel`, { uebernehmen: true }); tabIsoCheckliste(t); };
  zeigeStatus();
  if (C.laeuft) setTimeout(() => { if (S.tab === "iso27001" && document.body.contains($("#ck-status", t) || document.createElement("i"))) tabIsoCheckliste(t); }, 6000);
}
tabIsoCheckliste.markEigen = el => {
  const f = el.closest(".ck-feld");
  if (f && !$(".ck-auto", f)) f.insertAdjacentHTML("beforeend", `<span class="klein muted" title="eigener Wert">✎</span>`);
};
