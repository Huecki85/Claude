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
  const kopieren = async text => {
    try { await navigator.clipboard.writeText(text); }
    catch (e) { const h = document.createElement("textarea"); h.value = text; document.body.appendChild(h); h.select(); document.execCommand("copy"); h.remove(); }
    toast("Kopiert.");
  };
  const aktiv = f => f.status !== "entfaellt" && f.status !== "na";
  t.innerHTML = `
    <div class="row"><h2 style="margin:0">Bewertung des Managementsystems und seiner Prozesse</h2><span class="spacer"></span>
      <span class="badge" title="KI für diesen Einsatzfall – auf der Seite „Prompts“ änderbar">${esc(kiText(D.ki))}</span>
      <a href="#/prompts" class="klein">Prompt/KI ändern</a></div>
    <p class="muted klein">Ein Feld je Normenpunkt bzw. Thema, jeweils mit 📋 zum Kopieren. Ohne spezifische Angaben im Audit bleibt dein
      Standardtext stehen, sonst wird er mit Angaben aus Notizen, Transkripten und Feststellungen individualisiert. Ändern sich die
      Notizen, werden die Felder nach kurzer Zeit automatisch aktualisiert. Was du in einem Feld selbst änderst, bleibt – eine neue
      automatische Fassung erscheint dann darunter als Vorschlag. Standardtexte: Einstellungen → Textbausteine der Auditzusammenfassung.</p>
    <div class="row" style="margin-bottom:8px"><span id="msb-stand" class="muted klein"></span><span class="spacer"></span>
      <button type="button" class="sekundaer" id="msb-alle" title="Alle Felder mit Normenpunkt als Überschrift kopieren">📋 Alle kopieren</button>
      <button type="button" class="sekundaer" id="msb-std" title="Alle Felder auf die automatische Fassung zurücksetzen">Eigene Änderungen verwerfen</button>
      <button type="button" id="msb-neu">↻ Jetzt aktualisieren</button></div>
    ${D.fehler ? `<div class="hinweis err klein">Letzte Aktualisierung fehlgeschlagen: ${esc(D.fehler)}</div>` : ""}
    <div id="msb-felder"></div>`;
  const stand = () => {
    $("#msb-stand", t).textContent = D.laeuft ? "wird gerade aktualisiert …" : !D.aktuell ? "Aktualisierung steht an …"
      : D.zeit ? `automatisch aktualisiert ${deZeit(D.zeit)}` : "";
  };
  const tm = {}, gespeichert = {};
  const speichern = async (key, ta, info) => {
    clearTimeout(tm[key]); delete tm[key];
    if (ta.value === gespeichert[key]) return;
    try { await api("PUT", `/api/audits/${a.id}/dqs-bewertung`, { key, text: ta.value }); gespeichert[key] = ta.value;
      if (info) info.textContent = `gespeichert ${new Date().toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })}`; }
    catch (e) { if (info) info.textContent = "nicht gespeichert"; toast(e.message, true, 8000); }
  };
  const alleSpeichern = () => Promise.all($$("[data-feld]", t).map(ta => tm[ta.dataset.feld] ? speichern(ta.dataset.feld, ta) : null));
  const felder = () => {
    let gruppe = null;
    $("#msb-felder", t).innerHTML = D.felder.map(f => {
      const [k, l, tip] = MSB_STATUS[f.status] || ["", f.status, ""];
      gespeichert[f.key] = f.text;
      const kopf = f.gruppe && f.gruppe !== gruppe ? `<h3 style="margin:16px 0 6px">${esc(gruppe = f.gruppe)}</h3>` : "";
      return `${kopf}<div class="card msb-feld${aktiv(f) ? "" : " msb-aus"}" id="msb-${esc(f.key)}" style="margin:0 0 10px">
        <div class="row"><b>${esc(f.titel)}</b>
          <span class="badge ${k}" title="${esc(f.status === "entfaellt" ? f.grund : tip)}">${esc(l)}</span><span class="spacer"></span>
          <span class="muted klein" data-info="${esc(f.key)}"></span>
          ${f.status === "entfaellt" ? `<span class="muted klein">${esc(f.grund)}</span><button type="button" class="klein sekundaer" data-mit="${esc(f.key)}">einbeziehen</button>`
            : f.status === "na" ? `<button type="button" class="klein sekundaer" data-na="${esc(f.key)}" data-an="0">n.A. aufheben</button>`
            : `<button type="button" class="klein ghost" data-na="${esc(f.key)}" data-an="1" title="Thema weglassen">n.A.</button>`}
          ${f.erzwungen ? `<button type="button" class="klein ghost" data-mit-aus="${esc(f.key)}" title="wieder nach Bedingung">↺</button>` : ""}
          ${aktiv(f) ? `<button type="button" class="klein" data-kopie="${esc(f.key)}" title="Text dieses Felds kopieren">📋 Kopieren</button>` : ""}</div>
        ${aktiv(f) ? `<textarea data-feld="${esc(f.key)}" rows="${Math.min(14, Math.max(4, Math.ceil((f.text || "").length / 140) + 1))}" style="width:100%;margin-top:6px" placeholder="wird erzeugt …">${esc(f.text)}</textarea>` : ""}
        ${f.vorschlag ? `<div class="hinweis warn klein" style="margin-top:4px"><b>Neue Fassung aus dem Audit:</b><div style="white-space:pre-line">${esc(f.vorschlag)}</div>
          <div class="row" style="margin-top:4px"><span class="spacer"></span><button type="button" class="klein sekundaer" data-vs="${esc(f.key)}" data-ja="0">Verwerfen</button>
          <button type="button" class="klein" data-vs="${esc(f.key)}" data-ja="1">Übernehmen</button></div></div>` : ""}</div>`;
    }).join("") || `<div class="card muted">Keine Standardtexte hinterlegt (Einstellungen → Textbausteine).</div>`;
    $$("[data-feld]", t).forEach(ta => {
      const key = ta.dataset.feld, info = $(`[data-info="${CSS.escape(key)}"]`, t);
      ta.oninput = () => { info.textContent = "wird gespeichert …"; clearTimeout(tm[key]); tm[key] = setTimeout(() => speichern(key, ta, info), 800); };
      ta.onblur = () => { if (tm[key]) speichern(key, ta, info); };
    });
    $$("[data-kopie]", t).forEach(b => (b.onclick = () => kopieren($(`[data-feld="${CSS.escape(b.dataset.kopie)}"]`, t).value)));
    $$("[data-na]", t).forEach(b => (b.onclick = async () => { await alleSpeichern(); await tryApi("PUT", `/api/audits/${a.id}/dqs-bewertung/thema`, { key: b.dataset.na, na: b.dataset.an === "1" }); tabMsBewertung(t); }));
    $$("[data-mit]", t).forEach(b => (b.onclick = async () => { await alleSpeichern(); await tryApi("PUT", `/api/audits/${a.id}/dqs-bewertung/thema`, { key: b.dataset.mit, erzwingen: true }); tabMsBewertung(t); }));
    $$("[data-mit-aus]", t).forEach(b => (b.onclick = async () => { await alleSpeichern(); await tryApi("PUT", `/api/audits/${a.id}/dqs-bewertung/thema`, { key: b.dataset.mitAus, erzwingen: false }); tabMsBewertung(t); }));
    $$("[data-vs]", t).forEach(b => (b.onclick = async () => {
      await alleSpeichern();
      await tryApi("POST", `/api/audits/${a.id}/dqs-bewertung/vorschlag`, { key: b.dataset.vs, uebernehmen: b.dataset.ja === "1" });
      tabMsBewertung(t);
    }));
  };
  stand(); felder();
  $("#msb-alle", t).onclick = () => kopieren(D.felder.filter(aktiv).map(f => {
    const ta = $(`[data-feld="${CSS.escape(f.key)}"]`, t);
    return `${f.titel}\n${ta ? ta.value : f.text}`;
  }).join("\n\n"));
  $("#msb-neu", t).onclick = async () => {
    await alleSpeichern();
    await tryApi("POST", `/api/audits/${a.id}/dqs-bewertung/aktualisieren`, {});
    D.laeuft = true; stand(); warte();
  };
  $("#msb-std", t).onclick = async () => {
    if (!confirm("Alle selbst geänderten Felder durch die automatische Fassung ersetzen?")) return;
    await alleSpeichern();
    await tryApi("POST", `/api/audits/${a.id}/dqs-bewertung/aktualisieren`, { standard: true });
    tabMsBewertung(t);
  };
  // Solange im Hintergrund aktualisiert wird: nachladen (Felder, in denen du gerade tippst, bleiben unberührt)
  let pollT = null;
  const warte = () => {
    clearTimeout(pollT);
    pollT = setTimeout(async () => {
      if (S.tab !== "msbewertung" || !document.body.contains($("#msb-felder", t) || document.createElement("i"))) return;
      let n;
      try { n = await api("GET", `/api/audits/${a.id}/dqs-bewertung`); } catch (e) { return warte(); }
      const fokus = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.feld : null;
      if (!fokus && !Object.keys(tm).length) { D = n; felder(); } else D.laeuft = n.laeuft;
      D.aktuell = n.aktuell; D.zeit = n.zeit; stand();
      if (n.laeuft || !n.aktuell) warte();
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
      aktualisiert sich, sobald sich Notizen oder Feststellungen ändern. Eigene Eingaben (✎) gehen vor und werden nie automatisch überschrieben. Was Sie direkt in der Excel-Datei ändern, übernimmt der Reiter beim Öffnen automatisch.
      Die Bewertungen NC1/nc2/OFI/str kommen ausschließlich aus der validierten Feststellungsliste, je Feststellung genau ein Control (Hauptbezug). Bewertung: checked = auditiert ohne Befund, str = Stärke, OFI = Verbesserungspotenzial, nc2/NC1 = Neben-/Hauptabweichung.</p>
    ${Object.keys(C.abweichungen || {}).length ? `<div class="hinweis warn"><b>In Excel und in der App unterschiedlich geändert</b> (${Object.keys(C.abweichungen).length} Felder: ${esc(Object.keys(C.abweichungen).slice(0, 8).join(", "))}).
      Alle anderen Excel-Änderungen sind schon übernommen. Bis zur Entscheidung schreibt die App nichts in die Datei.
      <div class="row" style="margin-top:6px"><span class="spacer"></span><button type="button" class="sekundaer" id="ck-app">App-Stand schreiben (Excel-Fassung wird gesichert)</button>
      <button type="button" id="ck-excel">Excel-Werte übernehmen</button></div></div>` : ""}
    ${(C.aus_excel && (C.aus_excel.felder || []).length) ? `<div class="hinweis klein">Zuletzt aus Excel übernommen (${esc(C.aus_excel.zeit || "")}): ${esc(C.aus_excel.felder.slice(0, 12).join(", "))}${C.aus_excel.felder.length > 12 ? " …" : ""}. Diese Werte gelten als eigene Eingaben (✎).</div>` : ""}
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
    const fa = C.fs_abgleich || { ok: true, je: [], ohne: [], geteilt: [] };
    const ok = !C.offen.length && fa.ok;
    const je = {};
    C.offen.forEach(o => (je[o.control] = je[o.control] || []).push(o));
    $("#ck-status", t).innerHTML = `
      <div class="row"><span class="ck-lampe ${ok ? "gruen" : "rot"}" title="${ok ? "alle Pflichtfelder gefüllt, passt zur Feststellungsliste" : "noch nicht vollständig"}"></span>
        <h3 style="margin:0">${ok ? "Alles ausgefüllt" : C.offen.length ? `${C.offen.length} Felder offen` : "Feststellungen passen nicht"}</h3><span class="spacer"></span>
        <span class="badge ${!C.offen.length ? "ok" : "err"}">${C.gefuellt} / ${C.gesamt}</span></div>
      <div class="ck-fsabgleich ${fa.ok ? "" : "warn"}">
        <div class="klein"><b>Abgleich mit der validierten Feststellungsliste</b> ${fa.ok ? "✓ passt 1:1" : "✗ passt nicht"}</div>
        <table class="klein"><tr><th></th><th>Feststellungen</th><th>Checkliste</th></tr>
          ${fa.je.map(x => `<tr class="${x.feststellungen === x.checkliste ? "" : "ck-fs-diff"}"><td>${esc(x.label)}</td><td>${x.feststellungen}</td><td>${x.checkliste}</td></tr>`).join("")}</table>
        ${fa.ohne.length ? `<div class="klein">Ohne passendes Annex-A-Control (Hauptbezug ergänzen): ${fa.ohne.map(f => esc(`${f.einstufung} ${f.nr}${f.kriterium ? " (" + f.kriterium + ")" : ""}`)).join(", ")}</div>` : ""}
        ${fa.geteilt.length ? `<div class="klein">Teilen sich ein Control mit einer anderen Feststellung: ${esc(fa.geteilt.join(", "))}</div>` : ""}
        ${(C.ueberstimmt || []).length ? `<div class="klein muted">Von der Feststellungsliste überstimmt: ${esc(C.ueberstimmt.join(", "))}</div>` : ""}
      </div>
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
      if (r.abweichungen) toast("Dieses Feld wurde auch in Excel geändert – bitte oben entscheiden.", true, 8000);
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
