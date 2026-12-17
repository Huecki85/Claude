/* Bestehende Auditdokumente einlesen (Ben, 17.12.2026) – Reiter „Stammdaten“, TNC und DQS.
   Ablagefeld → Analyse je Datei → Übersicht, bearbeitbarer Entwurf, Planung → „Eindeutige Daten übernehmen“.
   Rechte Seitenleiste „Klärungsbedarf“: Zur Quelle / Zum Ziel / Entscheidungen, Filter, Tastatur (J/K, N, Esc). */
"use strict";

// Inhalte eines Uploads: Hauptziel und weitere Zieldokumente (PDF mit mehreren Formularen)
const impZiele = ih => ih ? [ih, ...(ih.weitere || [])] : [];
const impFelder = x => impZiele(x.inhalt).flatMap(ih => ih.felder || []);
const impKey = (x, f) => `${x.sha.slice(0, 20)}:${f.kname || f.name}`;
const IMP = { daten: null, filter: "offen", fokus: 0, leiste: true, planModus: "", inhaltWahl: {} };
const IMP_STATUS = {
  gelesen: ["✓", "ok", "gelesen"], ohne_werte: ["○", "", "keine Werte"], leer: ["○", "warn", "leer"], fehler: ["✗", "err", "nicht lesbar"],
};
const IMP_ART = { zielkonflikt: "⇄", unklare_zuordnung: "?", inkonsistenz: "≠", fehlende_angabe: "∅", technisch: "⚙", hinweis: "ℹ" };
const IMP_FELD_STATUS = { neu: ["＋", "info", "neu"], identisch: ["＝", "ok", "bereits identisch"], konflikt: ["⇄", "err", "Konflikt"],
  entschieden: ["✓", "ok", "entschieden"], ausgeschlossen: ["–", "", "ausgeschlossen"] };
const IMP_OPT = { diesem_audit: "Doch diesem Audit zuordnen", zertifiziererwechsel: "Zertifiziererwechsel", vorjahr: "Als Vorjahresunterlage (Historie)",
  aktuelles_audit: "Gehört zum aktuellen Audit", ausschliessen: "Ausschließen" };

function importKarteHtml() {
  return `<div class="card imp" id="imp">
    <div class="imp-kopf"><h3 style="margin:0">Bestehende Auditdokumente einlesen</h3><span id="imp-kontext" class="imp-kontext"></span></div>
    <div class="muted klein">Unterlagen gesammelt ablegen – ohne Umbenennen, Sortieren oder Typ wählen. Erkannt werden Typ, Aussteller, Auditbezug und Stand;
      eindeutige Angaben landen im Entwurf, Widersprüche rechts unter „Klärungsbedarf“. Nichts wird still überschrieben, alles bleibt lokal.</div>
    <div class="dropzone imp-drop" id="imp-drop" tabindex="0" role="button" aria-label="Auditdokumente hierher ziehen oder Dateien auswählen">
      <div class="dz-icon">⇣</div><div><b>Dateien hierher ziehen</b> – auch gemischte Stapel und später weitere</div>
      <div class="muted klein">oder <u>Dateien auswählen</u> · Word, Excel, PDF (auch Scans), Bilder, CSV, Text, RTF, OpenDocument</div>
      <input type="file" id="imp-datei" multiple hidden></div>
    <div id="imp-inhalt"></div></div>`;
}

async function importEinrichten() {
  const dz = $("#imp-drop"), inp = $("#imp-datei");
  if (!dz) return;
  const los = async files => {
    files = [...files];
    if (!files.length) return;
    $("#imp-inhalt").insertAdjacentHTML("afterbegin", `<div class="hinweis" id="imp-laeuft">⏳ ${files.length} Datei(en) werden analysiert …</div>`);
    try {
      const d = await apiJob("POST", `/api/audits/${S.audit.id}/import/analysieren`, { dateien: await dateienAlsBase64(files) },
        `Auditdokumente einlesen (${files.length})`, `imp-${S.audit.id}`);
      IMP.daten = d; importZeigen();
    } catch (e) { toast(e.message, true, 8000); const x = $("#imp-laeuft"); if (x) x.remove(); }
  };
  dz.onclick = () => inp.click();
  dz.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); inp.click(); } };
  inp.onchange = e => { los(e.target.files); inp.value = ""; };
  let tiefe = 0;
  dz.ondragenter = e => { e.preventDefault(); tiefe++; dz.classList.add("aktiv"); };
  dz.ondragover = e => { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; };
  dz.ondragleave = () => { if (--tiefe <= 0) { tiefe = 0; dz.classList.remove("aktiv"); } };
  dz.ondrop = e => { e.preventDefault(); tiefe = 0; dz.classList.remove("aktiv"); los(e.dataTransfer.files); };
  try { IMP.daten = await api("GET", `/api/audits/${S.audit.id}/import`); } catch (e) { return; }
  importZeigen();
}

function impDe(iso) { return iso ? (typeof deDatum === "function" ? deDatum(String(iso).slice(0, 10)) : iso) : ""; }
function impWert(v, typ) { return typ === "datum" ? impDe(v) : String(v ?? ""); }

function importZeigen() {
  const d = IMP.daten, box = $("#imp-inhalt");
  if (!d || !box) return;
  const k = d.kontext || {};
  $("#imp-kontext").innerHTML = `<span class="badge" title="Aktiver Kunde">🏢 ${esc(k.kunde || "Kunde noch offen")}</span>
    ${k.auditkennung ? `<span class="badge" title="Auditkennung">${esc(k.auditkennung)}</span>` : ""}
    <span class="badge info" title="Profil der Zertifizierungsstelle">Profil ${esc(k.profil || "")}</span>`;
  const l = d.lauf;
  const klaer = [...((l && l.klaerungen) || []).map(x => ({ ...x, lauf: l.id })), ...(d.fruehere_klaerungen || [])];
  if (!l && !klaer.length) { box.innerHTML = importVerlauf(d); return; }
  const u = (l && l.uebersicht) || {};
  const kach = (zahl, text, cls = "", sym = "") => `<div class="imp-kachel ${cls}"><b>${sym ? sym + " " : ""}${zahl ?? 0}</b><span>${text}</span></div>`;
  box.innerHTML = `<div class="imp-layout ${IMP.leiste ? "" : "ohne-leiste"}">
    <div class="imp-haupt">
      ${l ? `<div class="imp-uebersicht">
        ${kach(`${u.erkannt}/${u.dateien}`, "Dokumente erkannt", u.fehler ? "warn" : "ok", "📄")}
        ${kach(u.neu, "Felder neu", "info", "＋")}${kach(u.identisch, "bereits identisch", "ok", "＝")}
        ${kach(u.konflikte, "Stammdatenkonflikte", u.konflikte ? "err" : "", "⇄")}
        ${kach(u.sessions, "Sessions", "", "🗓")}${kach(u.zuordnungen, "Zuordnungen", "", "🔗")}
        ${kach(u.offen, "Klärungen offen", u.offen ? "err" : "ok", "⚑")}${kach(u.ausgeschlossen, "zurückgestellt/ausgeschlossen", "", "⊘")}
      </div>
      ${importDateien(l, d)}
      ${importFelder(l)}
      ${importInhalte(l)}
      ${importPlan(l)}
      ${importAktionen(l)}` : `<div class="hinweis">Kein offener Import. Neue Dateien einfach oben ablegen.</div>`}
      ${importVerlauf(d)}
    </div>
    <aside class="imp-leiste" id="imp-leiste" aria-label="Klärungsbedarf">${importLeiste(klaer)}</aside>
  </div>
  <button type="button" class="klein sekundaer imp-leiste-knopf" id="imp-leiste-knopf" aria-expanded="${IMP.leiste}">⚑ Klärungsbedarf (${klaer.filter(x => x.status === "offen" && x.art !== "hinweis").length})</button>`;
  importBinden(l, klaer);
}

function importDateien(l, d) {
  const fam = d.familien || [];
  return `<details class="imp-block" open><summary><b>Dateien (${l.dateien.length})</b></summary>
  <div class="imp-tabelle-wrap"><table class="kompakt imp-dateien"><thead><tr><th>Datei</th><th>Erkannter Typ</th><th>Aussteller</th><th>Auditbezug</th>
    <th>Stand</th><th>Status</th><th style="text-align:right">Werte</th><th>Probleme</th><th></th></tr></thead><tbody>
  ${l.dateien.map(x => {
    const st = IMP_STATUS[x.status] || ["•", "", x.status];
    const ab = x.auditbezug || {};
    const bezug = x.ausgeschlossen ? `<span class="badge">⊘ ausgeschlossen</span>` : ab.passt === false && !x.zuordnung_bestaetigt
      ? `<span class="badge err" title="${esc((ab.gruende || []).join("; "))}">⚠ zurückgestellt</span>`
      : (ab.profil_abweichung || ab.historisch) && !x.zweck ? `<span class="badge warn" title="${esc((ab.gruende || []).join("; "))}">? Zweck wählen</span>`
      : x.zweck ? `<span class="badge info">${esc(IMP_OPT[x.zweck] || x.zweck)}</span>` : `<span class="badge ok">✓ ${esc(ab.kunde || "passt")}</span>`;
    const ihn = impFelder(x).length;
    const werte = x.plan ? `${x.plan.sessions || 0} Sess.` : ihn ? `${ihn} Inhalt(e)` : (x.werte || []).length
      + (x.kopf_ignoriert ? `<div class="muted klein" title="Stammdaten kommen nur aus Beauftragung, Kalkulation und Kundeninfo">Kopf nicht übernommen</div>` : "");
    return `<tr data-sha="${esc(x.sha)}"><td><b>${esc(x.name)}</b><div class="muted klein">${esc((x.format || "?").toUpperCase())}${x.weg && x.weg !== "direkt" ? " · " + esc(x.weg) : ""}
      ${x.unterstuetzung ? ` <span title="${esc(x.unterstuetzung)}">ⓘ</span>` : ""}</div></td>
      <td><select data-imp-typ aria-label="Dokumenttyp ändern" ${x.status === "fehler" ? "disabled" : ""}>
        ${fam.map(f => `<option value="${esc(f.id)}" ${f.id === x.familie ? "selected" : ""}>${esc(f.name)}${f.profil !== "neutral" ? " · " + f.profil : ""}</option>`).join("")}</select>
        <div class="muted klein">${x.sicher === false ? "⚠ unsicher: " : ""}${esc(x.erkennung || "")}${x.version ? " · " + esc(x.version) : ""}</div></td>
      <td>${esc(x.aussteller || "–")}</td><td>${bezug}</td><td>${esc(impDe(x.stand) || "–")}</td>
      <td><span class="badge ${st[1]}">${st[0]} ${esc(st[2])}</span></td><td style="text-align:right">${werte}</td>
      <td class="klein">${(x.probleme || []).map(p => `<div>⚠ ${esc(p)}</div>`).join("")}${x.naechster_schritt ? `<div class="muted">→ ${esc(x.naechster_schritt)}</div>` : ""}</td>
      <td style="white-space:nowrap">${x.kopie ? `<button type="button" class="klein ghost" data-imp-quelle="${esc(x.sha)}" title="Vorschau">👁</button>` : ""}
        <button type="button" class="klein ghost" data-imp-aus title="${x.ausgeschlossen ? "Wieder einbeziehen" : "Ausschließen"}">${x.ausgeschlossen ? "↺" : "⊘"}</button>
        <button type="button" class="klein ghost" data-imp-weg title="Aus dem Import nehmen">✕</button></td></tr>`;
  }).join("")}</tbody></table></div></details>`;
}

// Ben (17.12.2026): Inhalte hochgeladener Auditdokumente → passendes Dokument im Auditordner; Kopf (Stammdaten) kommt
// aus den Vorlagen. Bei Konflikten entscheidet Ben, was maßgeblich ist.
function importInhalte(l) {
  const ds = l.dateien.filter(x => x.inhalt && !x.ausgeschlossen);
  if (!ds.length) return "";
  const wert = (v, typ) => typ === "checkbox" ? (v ? "☒" : "☐")
    : typ === "textarea" ? `<div style="white-space:pre-wrap;max-height:9em;overflow:auto">${esc(String(v ?? ""))}</div>` : esc(String(v ?? ""));
  const key = impKey;
  const nKonf = ds.reduce((a, x) => a + impFelder(x).filter(f => f.status === "konflikt").length, 0);
  return `<details class="imp-block" id="imp-inhalte" open><summary><b>Inhalte für die Auditdoku</b>${nKonf ? ` – <span class="badge err">${nKonf} Konflikt(e): bitte entscheiden</span>` : ""}</summary>
    ${nKonf ? `<div class="hinweis warn"><b>Erst entscheiden, dann übernehmen:</b> Bei ${nKonf} Angabe(n) weicht der Upload von der Auditdoku ab.
      Wähle je Zeile „Upload“ oder „Auditdoku bleibt“ – oder für alle auf einmal:
      <button type="button" class="klein" data-ih-alle="upload">Alle: Upload</button>
      <button type="button" class="klein sekundaer" data-ih-alle="auditdoku">Alle: Auditdoku bleibt</button>
      Ohne Entscheidung wird nichts aus diesem Import übernommen.</div>` : ""}
    <div class="muted klein">Stammdaten kommen nur aus Beauftragung, Kalkulation und Kundeninfo. Aus anderen Dokumenten wird nur der Inhalt
      (ausgefüllte Felder, Tabellen und freier Text) in das passende Dokument im Auditordner übernommen – der Kopf bleibt wie in der Auditdoku. Leere Felder werden gefüllt,
      bei abweichendem Inhalt entscheidest du.</div>
    ${ds.flatMap(x => impZiele(x.inhalt).map(ih => {
      return `<div style="margin-top:8px"><b>${esc(x.name)}</b> → ${ih.datei ? `<span class="badge">${esc(ih.datei)}</span>` : `<span class="muted">kein Zieldokument</span>`}
        ${ih.hinweis ? `<span class="muted klein"> ${esc(ih.hinweis)}</span>` : ""}
        ${(ih.felder || []).length ? `<table class="kompakt"><thead><tr><th>Feld</th><th>Upload</th><th>Auditdoku</th><th>Maßgeblich</th></tr></thead><tbody>
          ${ih.felder.map(f => `<tr class="${f.status === "konflikt" && !IMP.inhaltWahl[key(x, f)] ? "imp-treffer" : ""}"><td>${esc(f.label)}<div class="muted klein">${esc(f.abschnitt || "")}</div></td>
            <td>${wert(f.wert, f.typ)}</td><td>${f.status === "neu" ? `<span class="muted">leer</span>` : wert(f.aktuell, f.typ)}</td>
            <td>${f.status === "neu" ? `<span class="badge info">＋ wird übernommen</span>`
              : `<label class="klein"><input type="radio" name="ih-${esc(key(x, f))}" data-ih="${esc(key(x, f))}" value="upload" ${IMP.inhaltWahl[key(x, f)] === "upload" ? "checked" : ""}> Upload</label>
                 <label class="klein"><input type="radio" name="ih-${esc(key(x, f))}" data-ih="${esc(key(x, f))}" value="auditdoku" ${IMP.inhaltWahl[key(x, f)] === "auditdoku" ? "checked" : ""}> Auditdoku bleibt</label>`}</td></tr>`).join("")}
          </tbody></table>` : ""}</div>`; })).join("")}
  </details>`;
}

function importFelder(l) {
  const neu = l.felder.filter(z => z.status === "neu"), gleich = l.felder.filter(z => z.status === "identisch" || z.status === "entschieden");
  const konf = l.felder.filter(z => z.status === "konflikt");
  const quelle = (q, w) => `<button type="button" class="link klein" data-imp-quelle="${esc(q.sha || "")}" data-ort="${esc(q.fundstelle || "")}" data-wert="${esc(w ?? "")}"
      title="Zur Quelle">${esc(q.datei)}${q.fundstelle ? ", " + esc(q.fundstelle) : ""}</button>${q.genauigkeit === "ocr" ? ` <span class="badge warn" title="Texterkennung – bitte prüfen">OCR</span>` : ""}`;
  const ziele = z => (z.ziele || []).length ? z.ziele.map(x => `<span class="badge" title="${esc(x.status || "")}">${esc(x.datei)}${x.kopfzeile ? " · Kopfzeile" : ""}</span>`).join(" ")
    : `<span class="muted klein">Zieldokument noch nicht ausgewählt – Wert bleibt im Audit</span>`;
  const ent = l.entwurf || {};
  return `<details class="imp-block" open><summary><b>Vorschau der Änderungen</b> – ${neu.length} neu, ${gleich.length} identisch${konf.length ? `, ${konf.length} im Klärungsbedarf` : ""}</summary>
    ${neu.length ? `<table class="kompakt imp-felder"><thead><tr><th>Feld</th><th>Neuer Wert (bearbeitbar)</th><th>Quelle</th><th>Ziele</th></tr></thead><tbody>
      ${neu.map(z => { const w = z.werte[0]; const v = impWert(ent[z.feld] ?? w.wert, z.typ);
        return `<tr><td><span class="badge info">${z.ersetzt ? "↻" : "＋"}</span> ${esc(z.label)}<div class="muted klein">${esc(z.gruppe)}</div>
            ${z.ersetzt ? `<div class="klein">ersetzt „${esc(impWert(z.aktuell, z.typ))}“ – maßgeblich ist die ${esc(z.ersetzt)}</div>` : ""}</td>
          <td>${z.typ === "textarea" ? `<textarea data-imp-entwurf="${esc(z.feld)}" rows="2">${esc(v)}</textarea>` : `<input data-imp-entwurf="${esc(z.feld)}" value="${esc(v)}">`}
            ${ent[z.feld] !== undefined ? `<div class="muted klein">✎ geändert (Quelle: ${esc(impWert(w.wert, z.typ))})</div>` : ""}</td>
          <td class="klein">${w.quellen.map(q => quelle(q, w.wert)).join("<br>")}</td><td class="klein">${ziele(z)}</td></tr>`; }).join("")}</tbody></table>`
      : `<div class="muted">Keine neuen eindeutigen Angaben.</div>`}
    ${gleich.length ? `<details><summary class="muted">${gleich.length} Angabe(n) bereits identisch oder früher entschieden</summary>
      <ul class="klein">${gleich.map(z => `<li>＝ ${esc(z.label)}: „${esc(impWert(z.werte[0].wert, z.typ))}“ – ${z.werte.map(g => g.quellen.map(q => quelle(q, g.wert)).join(", ")).join("; ")}</li>`).join("")}</ul></details>` : ""}
  </details>`;
}

function importPlan(l) {
  const plaene = l.dateien.filter(x => x.plan);
  if (!plaene.length) return "";
  const best = l.plan_bestand || {};
  const dauer = m => m == null ? "–" : `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`;
  const h = m => String(Math.round(m / 6) / 10).replace(".", ",");
  const modusZeigen = best.tage && (!l.plan_uebernommen || IMP.planNeu);
  return `<details class="imp-block" open><summary><b>Auditplan</b> → Reiter Auditplanung</summary>
  ${modusZeigen ? `<div class="hinweis warn"><b>Es gibt schon eine Planung</b> (${best.tage} Tag(e), ${best.sessions} Session(s)). Wie soll übernommen werden?
    <div class="row imp-modus" role="radiogroup">
      ${[["ergaenzen", "Ergänzen", "nur neue Sessions hinzufügen"], ["abgleichen", "Änderungen abgleichen", "geänderte Sessions aktualisieren, Notizen bleiben; Entfallenes nur als Vorschlag"],
         ["ersetzen", "Plan ersetzen", "bisherige Planung wird gesichert und ersetzt"]].map(([k, t, e]) =>
        `<label title="${esc(e)}"><input type="radio" name="imp-modus" value="${k}" ${IMP.planModus === k ? "checked" : ""}> ${t}</label>`).join("")}</div>
    <div class="row" style="margin-top:6px"><button type="button" id="imp-plan-ok" ${IMP.planModus ? "" : "disabled"}>✓ OK – ${IMP.planModus ? esc({ ergaenzen: "ergänzen", abgleichen: "abgleichen", ersetzen: "Plan ersetzen" }[IMP.planModus]) : "Auswahl übernehmen"}</button>
      ${l.plan_uebernommen ? `<button type="button" class="sekundaer" id="imp-plan-abbrechen">Abbrechen</button>` : ""}
      <span class="muted klein">Führt die Auswahl aus und legt den Plan im Reiter Auditplanung an.</span></div></div>` : ""}
  ${plaene.map(x => { const p = x.plan, g = (p.summen && p.summen.gesamt) || {};
    const tage = p.art === "excel" ? (p.tage || []).length : (p.tage_n || 0);
    return `<div class="klein">📅 <b>${esc(x.name)}</b>: ${p.vorlage_leer ? "leere Vorlage – keine Sessions" : `${p.sessions || 0} Session(s)${tage ? ` an ${tage} Tag(en)` : ""}`}${p.art === "excel" && !p.vorlage_leer ? ` · Auditzeit ${h(g.session_min || 0)} h` : ""}${(p.ohne_datum || []).length ? ` · ${p.ohne_datum.length} Zeile(n) ohne Datum werden nicht terminiert` : ""}</div>`; }).join("")}
  <div class="row" style="margin-top:6px">
    ${l.plan_uebernommen ? `<span class="badge ok">✓ in der Auditplanung</span>${IMP.planNeu ? "" : ` <button type="button" class="sekundaer" id="imp-plan-erneut">↻ Erneut übernehmen …</button>`}` : modusZeigen ? "" : `<button type="button" id="imp-plan-jetzt">📅 In die Auditplanung übernehmen</button>`}
    <button type="button" class="sekundaer" id="imp-zur-planung">Zur Auditplanung →</button>
    <span class="muted klein">Der Plan wird vollständig im Reiter Auditplanung angelegt (Tage, Sessions, Themen mit Normbezug und Inhalt, Auditoren, Gesprächspartner, remote) und dort bearbeitet.</span></div>
  </details>`;
}

function importAktionen(l) {
  const n = l.felder.filter(z => z.status === "neu").length + l.dateien.reduce((a, x) => a + impFelder(x).length, 0) + (l.dateien.some(x => x.plan && !x.plan.vorlage_leer) && !l.plan_uebernommen ? 1 : 0)
    + (l.dateien.some(x => x.dqs_datensatz || x.kalk_datensatz) ? 1 : 0);
  const ub = l.status === "uebernommen";
  return `<div class="row imp-aktionen">
    ${ub ? `<span class="badge ok">✓ übernommen am ${esc(impDe(l.uebernommen_am))}</span>${l.plan_offen ? `<button type="button" id="imp-plan">Planung mit gewähltem Modus übernehmen</button>` : ""}`
      : `<button type="button" id="imp-uebernehmen">${n ? "✓ Übernehmen" : "✓ Import abschließen"}</button>
         <button type="button" class="sekundaer" id="imp-verwerfen">Import verwerfen</button>
         <span class="muted klein">Ungeklärte Punkte bleiben zurückgestellt und können später übernommen werden.</span>`}
    ${l.status === "abgebrochen" ? `<div class="hinweis err">Letzte Übernahme abgebrochen: ${esc(l.abbruch || "")}. Bereits geschriebene Schritte lassen sich mit „↶ Rückgängig“ zurücknehmen; die Übernahme kann wiederholt werden.</div>` : ""}
  </div>`;
}

function importVerlauf(d) {
  const v = (d.verlauf || []).filter(x => x.status === "uebernommen");
  if (!v.length) return "";
  return `<details class="imp-block"><summary class="muted">Frühere Importe (${v.length})</summary><ul class="klein">
    ${v.map(x => `<li>${esc(impDe(x.uebernommen_am))}: ${esc(x.dateien.join(", "))} – ${x.protokoll} protokollierte Änderung(en)</li>`).join("")}</ul></details>`;
}

function importLeiste(klaer) {
  const filter = { offen: x => x.status === "offen" && x.art !== "hinweis", blockierend: x => x.status === "offen" && x.blockierend,
    hinweise: x => x.status === "offen" && x.art === "hinweis", zurueckgestellt: x => x.status === "zurueckgestellt",
    erledigt: x => x.status === "erledigt" || x.status === "ausgeschlossen", alle: () => true };
  const f = filter[IMP.filter] || filter.offen;
  const liste = klaer.filter(f);
  const zahl = k => klaer.filter(filter[k]).length;
  return `<div class="imp-leiste-kopf"><h3 style="margin:0">⚑ Klärungsbedarf</h3>
    <div class="imp-filter" role="tablist">${[["offen", "Offen"], ["blockierend", "Blockierend"], ["hinweise", "Hinweise"], ["zurueckgestellt", "Zurückgestellt"], ["erledigt", "Erledigt"], ["alle", "Alle"]]
      .map(([k, t]) => `<button type="button" role="tab" class="klein ${IMP.filter === k ? "" : "sekundaer"}" data-imp-filter="${k}" aria-selected="${IMP.filter === k}">${t} ${zahl(k)}</button>`).join("")}</div>
    <div class="row"><button type="button" class="klein" id="imp-naechster" title="Taste N">Nächster offener Punkt ↓</button>
      <span class="muted klein">Tasten: J/K blättern, N nächster, Esc schließen</span></div></div>
    <div class="imp-karten">${liste.length ? liste.map((k, i) => importKarte(k, i)).join("") : `<div class="muted">Keine Punkte in dieser Ansicht.</div>`}</div>`;
}

function importKarte(k, i) {
  const fm = typeof feldMap === "function" ? feldMap() : {};
  const typ = (fm[k.feld] || {}).typ;
  const quelle = (q, w) => `<button type="button" class="link klein" data-imp-quelle="${esc(q.sha || k.sha || "")}" data-ort="${esc(q.fundstelle || "")}" data-wert="${esc(w ?? "")}">↗ ${esc(q.datei)}${q.fundstelle ? ", " + esc(q.fundstelle) : ""}</button>`;
  const fs = k.fundstelle && k.fundstelle.blatt ? `Blatt „${k.fundstelle.blatt}“, Zelle ${k.fundstelle.zelle || ""}` : "";
  const offen = k.status === "offen" || k.status === "zurueckgestellt";
  const feldK = !!k.feld && (k.werte || []).length && k.art === "zielkonflikt" && k.label !== "Auditzeit (Soll/Plan)";
  return `<div class="imp-karte ${k.blockierend ? "block" : ""} st-${k.status}" tabindex="0" data-kid="${esc(k.id)}" data-lauf="${esc(k.lauf)}" data-i="${i}">
    <div class="row"><span class="badge ${k.art === "hinweis" ? "info" : k.blockierend ? "err" : "warn"}">${IMP_ART[k.art] || "•"} ${esc(k.art_text || k.art)}${k.blockierend ? " · blockierend" : ""}</span>
      <span class="spacer"></span><span class="badge ${k.status === "offen" ? "" : "ok"}">${{ offen: "offen", erledigt: "✓ entschieden", zurueckgestellt: "⏸ zurückgestellt", ausgeschlossen: "⊘ ausgeschlossen" }[k.status] || k.status}</span></div>
    <div><b>${esc(k.label || k.datei || "")}</b>${k.kunde ? ` <span class="muted klein">· Kunde: ${esc(k.kunde)}</span>` : ""}${k.datei && k.label !== k.datei ? `<div class="muted klein">${esc(k.datei)}</div>` : ""}</div>
    ${feldK ? `<div class="imp-werte"><div class="imp-wert vorhanden"><span class="muted klein">Vorhanden</span><b>${esc(impWert(k.vorhanden, typ) || "– leer –")}</b></div>
      ${k.werte.map((g, gi) => `<div class="imp-wert"><span class="muted klein">Quelle ${gi + 1}</span><b>${esc(impWert(g.wert, typ))}</b>${g.quellen.map(q => quelle(q, g.wert)).join("")}
        ${offen ? `<button type="button" class="klein" data-imp-aktion="quelle" data-wert="${esc(g.wert)}">Diesen übernehmen</button>` : ""}</div>`).join("")}</div>`
      : (k.werte || []).length ? `<div class="klein">${k.werte.map(g => `${esc(String(g.wert))} (${esc(g.quellen.map(q => q.datei).join(", "))})`).join(" ↔ ")}</div>` : ""}
    <div class="klein">${esc(k.erklaerung || "")}</div>
    ${k.naechster_schritt ? `<div class="klein muted">→ ${esc(k.naechster_schritt)}</div>` : ""}
    ${k.empfehlung ? `<div class="klein imp-empf">💡 Empfehlung: „${esc(impWert(k.empfehlung.wert, typ))}“ – ${esc(k.empfehlung.grund)}</div>` : ""}
    <div class="imp-nav">${k.sha ? `<button type="button" class="link klein" data-imp-quelle="${esc(k.sha)}" data-ort="${esc(fs)}">↗ Zur Quelle${fs ? ` (${esc(fs)})` : ""}</button>` : ""}
      ${k.ziel ? `<button type="button" class="link klein" data-imp-ziel='${esc(JSON.stringify({ ...k.ziel, zeile: ((k.fundstelle && k.fundstelle.zelle) || "").replace(/^[A-Z]+/, "") }))}'>→ Zum Ziel</button>` : ""}</div>
    <div class="imp-knoepfe">
      ${offen && feldK ? `<button type="button" class="klein sekundaer" data-imp-aktion="behalten">Bestehenden Wert behalten</button>
        <button type="button" class="klein sekundaer" data-imp-aktion="manuell">Manuell korrigieren …</button>
        <button type="button" class="klein sekundaer" data-imp-aktion="zuordnung">Zuordnung ändern …</button>
        ${typ === "textarea" ? `<button type="button" class="klein sekundaer" data-imp-aktion="zusammenfuehren">Zusammenführen</button>` : ""}` : ""}
      ${offen ? (k.optionen || []).map(o => `<button type="button" class="klein sekundaer" data-imp-aktion="${o}">${esc(IMP_OPT[o] || o)}</button>`).join("") : ""}
      ${k.status === "offen" ? `<button type="button" class="klein ghost" data-imp-aktion="zurueckstellen">⏸ Zurückstellen</button>` : ""}
      ${offen && !(k.optionen || []).includes("ausschliessen") ? `<button type="button" class="klein ghost" data-imp-aktion="ausschliessen">⊘ Ausschließen</button>` : ""}
      ${offen ? `<button type="button" class="klein ghost" data-imp-aktion="erledigt" title="Punkt ist bereits erledigt – aus der Liste nehmen, ohne etwas zu ändern">✓ ${k.art === "hinweis" ? "Gesehen" : "Schon erledigt"}</button>` : ""}
      ${k.entscheidung ? `<button type="button" class="klein ghost" data-imp-aktion="rueckgaengig">↶ Rückgängig</button>` : ""}
    </div></div>`;
}

function importBinden(l, klaer) {
  const box = $("#imp-inhalt");
  const neu = async (pfad, body) => {
    try { IMP.daten = await api("POST", `/api/audits/${S.audit.id}/import/${pfad}`, body); importZeigen(); }
    catch (e) { toast(e.message, true, 7000); }
  };
  $$("[data-imp-typ]", box).forEach(s => s.onchange = () => neu(`${l.id}/datei/${s.closest("tr").dataset.sha}`, { familie: s.value }));
  $$("[data-imp-aus]", box).forEach(b => b.onclick = () => { const sha = b.closest("tr").dataset.sha, x = l.dateien.find(y => y.sha === sha);
    neu(`${l.id}/datei/${sha}`, { ausschliessen: !x.ausgeschlossen }); });
  $$("[data-imp-weg]", box).forEach(b => b.onclick = () => neu(`${l.id}/datei/${b.closest("tr").dataset.sha}`, { entfernen: true }));
  $$("[data-imp-entwurf]", box).forEach(el => el.onchange = async () => {
    const z = l.felder.find(x => x.feld === el.dataset.impEntwurf) || {};
    let wert = el.value;
    if (z.typ === "datum") { const iso = isoAusDe(wert); if (iso === null) { toast("Bitte Datum als TT.MM.JJJJ eingeben.", true); el.focus(); return; } wert = iso; }
    try { await api("POST", `/api/audits/${S.audit.id}/import/${l.id}/entwurf`, { feld: el.dataset.impEntwurf, wert }); l.entwurf = { ...(l.entwurf || {}), [el.dataset.impEntwurf]: wert }; }
    catch (e) { toast(e.message, true); }
  });
  $$("[data-ih]", box).forEach(r => r.onchange = () => { IMP.inhaltWahl[r.dataset.ih] = r.value; r.closest("tr").classList.remove("imp-treffer"); });
  $$("[data-ih-alle]", box).forEach(b => b.onclick = () => {
    $$(`input[data-ih][value=${b.dataset.ihAlle}]`, box).forEach(r => { r.checked = true; IMP.inhaltWahl[r.dataset.ih] = r.value; r.closest("tr").classList.remove("imp-treffer"); });
    toast(b.dataset.ihAlle === "upload" ? "Für alle Konflikte gilt der Upload." : "Für alle Konflikte bleibt die Auditdoku.");
  });
  $$("[name=imp-modus]", box).forEach(r => r.onchange = () => {
    IMP.planModus = r.value;
    const ok = $("#imp-plan-ok", box);
    if (ok) { ok.disabled = false; ok.textContent = "✓ OK – " + ({ ergaenzen: "ergänzen", abgleichen: "abgleichen", ersetzen: "Plan ersetzen" }[r.value]); }
  });
  const ueb = async (body, titel) => {
    if (IMP.planModus === "ersetzen" && !confirm("Bisherige Planung wirklich ersetzen? Sie wird vorher gesichert und lässt sich mit „↶ Rückgängig“ wiederherstellen.")) return;
    try {
      const r = await apiJob("POST", `/api/audits/${S.audit.id}/import/${l.id}/uebernehmen`, body, titel, `imp-${S.audit.id}`);
      IMP.daten = r; S.audit = r.audit; IMP.inhaltWahl = {}; renderAudit();
      const e = r.ergebnis || {};
      const teile = [`${(e.felder || []).length} Feld(er) übernommen`];
      if (e.plan) teile.push(`Planung: ${e.plan.sessions} Session(s)`);
      if ((e.inhalte || []).length) teile.push(`${e.inhalte.length} Inhalt(e) in die Auditdoku`);
      if ((e.dqs || []).length) teile.push(`gespeichert: ${e.dqs.join(", ")}`);
      toast(teile.join(" · ") + ".", false, 8000);
      const warn = [...(e.nicht_aktualisiert || []).map(x => "Nicht aktualisiert: " + x), ...(e.hinweise || []), ...((e.plan && e.plan.hinweise) || [])];
      if (warn.length) setTimeout(() => toast(warn.join(" · "), true, 14000), 400);
    } catch (e) { toast(e.message, true, 10000); importZeigen(); }
  };
  const ub = $("#imp-uebernehmen", box);
  if (ub) ub.onclick = () => {
    const erwartet = {};
    l.felder.filter(z => z.status === "neu").forEach(z => { erwartet[z.feld] = z.aktuell || ""; });
    const offen = l.dateien.filter(x => x.inhalt && !x.ausgeschlossen).flatMap(x => impFelder(x)
      .filter(f => f.status === "konflikt" && !IMP.inhaltWahl[impKey(x, f)]).map(f => f.label));
    if (offen.length) {
      const blk = $("#imp-inhalte", box);
      if (blk) { blk.open = true; (blk.querySelector("tr.imp-treffer") || blk).scrollIntoView({ behavior: "smooth", block: "center" }); }
      return toast(`Noch nichts übernommen: Bitte zuerst bei ${offen.length} Konflikt(en) „Upload“ oder „Auditdoku bleibt“ wählen (gelb markiert).`, true, 12000);
    }
    ub.disabled = true; ub.textContent = "Wird übernommen …";
    ueb({ plan_modus: IMP.planModus, erwartet, inhalt_wahl: IMP.inhaltWahl }, "Eindeutige Daten übernehmen");
  };
  const pe = $("#imp-plan-erneut", box);
  if (pe) pe.onclick = () => { IMP.planNeu = true; IMP.planModus = ""; importZeigen(); };
  const pa = $("#imp-plan-abbrechen", box);
  if (pa) pa.onclick = () => { IMP.planNeu = false; IMP.planModus = ""; importZeigen(); };
  const pj = $("#imp-plan-jetzt", box) || $("#imp-plan-ok", box);
  if (pj) pj.onclick = async () => {
    const best = (IMP.daten && IMP.daten.lauf && IMP.daten.lauf.plan_bestand) || {};
    if (best.tage && !IMP.planModus) return toast("Es gibt schon eine Planung: bitte zuerst „Ergänzen“, „Änderungen abgleichen“ oder „Plan ersetzen“ wählen.", true, 8000);
    if (IMP.planModus === "ersetzen" && !confirm("Bisherige Planung wirklich ersetzen? Sie wird vorher gesichert und lässt sich mit „↶ Rückgängig“ wiederherstellen.")) return;
    try {
      const r = await api("POST", `/api/audits/${S.audit.id}/import/${l.id}/plan`, { plan_modus: IMP.planModus });
      S.audit = r.audit;
      const p = r.ergebnis.plan || {};
      IMP.daten = r; IMP.planNeu = false;
      if (p.offen) { toast((p.hinweise || []).join(" ") || "Planung nicht übernommen.", true, 9000); importZeigen(); return; }
      toast(`Auditplanung: ${p.sessions} Session(s), ${p.tage} neue(r) Tag(e)${(p.hinweise || []).length ? ". " + p.hinweise.join(" ") : ""}`, false, 8000);
      location.hash = `#/audit/${S.audit.id}/planung`;
    } catch (e) { toast(e.message, true, 8000); }
  };
  const zp = $("#imp-zur-planung", box);
  if (zp) zp.onclick = () => { location.hash = `#/audit/${S.audit.id}/planung`; };
  const pk = $("#imp-plan", box);
  if (pk) pk.onclick = () => { if (!IMP.planModus) return toast("Bitte zuerst „Ergänzen“, „Änderungen abgleichen“ oder „Plan ersetzen“ wählen.", true); ueb({ plan_modus: IMP.planModus }, "Planung übernehmen"); };
  const vw = $("#imp-verwerfen", box);
  if (vw) vw.onclick = () => { if (confirm("Import verwerfen? Stammdaten und Planung bleiben unverändert.")) neu(`${l.id}/verwerfen`, {}); };
  // Seitenleiste
  $$("[data-imp-filter]", box).forEach(b => b.onclick = () => { IMP.filter = b.dataset.impFilter; IMP.fokus = 0; importZeigen(); });
  const knopf = $("#imp-leiste-knopf");
  if (knopf) knopf.onclick = () => { IMP.leiste = !IMP.leiste; importZeigen(); };
  const karten = () => $$(".imp-karte", box);
  const fokus = i => { const k = karten(); if (!k.length) return; IMP.fokus = (i + k.length) % k.length; k[IMP.fokus].focus(); k[IMP.fokus].scrollIntoView({ block: "nearest" }); };
  const naechster = () => { const k = karten(); const i = k.findIndex((x, j) => j > IMP.fokus - 1 && x.classList.contains("st-offen") && !x.matches(":focus"));
    fokus(i >= 0 ? i : k.findIndex(x => x.classList.contains("st-offen"))); };
  const nb = $("#imp-naechster", box);
  if (nb) nb.onclick = naechster;
  const leiste = $("#imp-leiste", box);
  if (leiste) leiste.onkeydown = e => {
    if (e.target.matches("input, textarea, select")) return;
    if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); fokus(IMP.fokus + 1); }
    else if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); fokus(IMP.fokus - 1); }
    else if (e.key === "n") { e.preventDefault(); naechster(); }
    else if (e.key === "Escape" && window.innerWidth < 1100) { IMP.leiste = false; importZeigen(); }
  };
  $$("[data-imp-aktion]", box).forEach(b => b.onclick = async () => {
    const karte = b.closest(".imp-karte"), kid = karte.dataset.kid, lid = karte.dataset.lauf, aktion = b.dataset.impAktion;
    const k = klaer.find(x => x.id === kid) || {};
    let wert = b.dataset.wert, feld = "";
    if (aktion === "manuell") { wert = prompt(`Wert für „${k.label}“:`, String(k.vorhanden || (k.werte && k.werte[0] && k.werte[0].wert) || "")); if (wert === null) return; }
    if (aktion === "zuordnung") {
      const fm = feldMap();
      feld = prompt("Zielfeld (Feldname, z. B. „Auditbeauftragter“ oder „EMailAuditleiter“):\n" + Object.keys(fm).slice(0, 40).join(", ") + " …", "");
      if (!feld) return;
      if (!fm[feld]) { const t = Object.values(fm).find(f => (f.label || "").toLowerCase() === feld.toLowerCase()); if (!t) return toast("Feld nicht gefunden.", true); feld = t.key; }
      wert = "0";
    }
    try {
      const r = await api("POST", `/api/audits/${S.audit.id}/import/${lid}/klaerung/${kid}`, { aktion, wert, feld });
      IMP.daten = r;
      if (r.audit) { S.audit = r.audit; const sy = window.scrollY; renderAudit(); window.scrollTo(0, sy); } else importZeigen();
    } catch (e) { toast(e.message, true, 7000); }
  });
  $$("[data-imp-quelle]", box).forEach(b => b.onclick = e => { e.preventDefault(); importQuelle(b.dataset.impQuelle, b.dataset.ort || "", b.dataset.wert || ""); });
  $$("[data-imp-ziel]", box).forEach(b => b.onclick = () => importZiel(JSON.parse(b.dataset.impZiel)));
}

// Zur Quelle: eigene schreibgeschützte Vorschau mit markierter Fundstelle und Kontext; Filter/Scroll/Konflikt bleiben erhalten
async function importQuelle(sha, ort, wert = "") {
  if (!sha) return toast("Keine Quelldatei hinterlegt.", true);
  let v;
  try { v = await api("GET", `/api/audits/${S.audit.id}/import/quelle/${sha}?ort=${encodeURIComponent(ort)}&wert=${encodeURIComponent(wert)}`); } catch (e) { return toast(e.message, true); }
  const dlg = document.createElement("dialog");
  dlg.className = "imp-vorschau";
  const ex = v.excel;
  dlg.innerHTML = `<form method="dialog"><div class="row"><h3 style="margin:0">📄 ${esc(v.name)}</h3><span class="spacer"></span>
      <span class="badge ${v.genauigkeit === "grob" ? "warn" : "ok"}">${v.genauigkeit === "grob" ? "Fundstelle nur ungefähr" : "Fundstelle markiert"}</span>
      <button class="sekundaer klein" value="x">Schließen</button></div>
    <div class="muted klein">${esc(ort || "")}${v.weg ? " · " + esc(v.weg) : ""} · schreibgeschützte Vorschau</div>
    ${v.fehler ? `<div class="hinweis err">${esc(v.fehler)}</div>` : ""}
    ${ex ? `<div class="imp-excel"><b>Blatt „${esc(ex.blatt)}“, Zelle ${esc(ex.zelle)}</b><table class="kompakt"><thead><tr><th></th>${ex.spalten.map(c => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>
      ${ex.zeilen.map(z => `<tr><th>${z.nr}</th>${z.zellen.map(c => `<td class="${c.treffer ? "imp-treffer" : ""}" title="${esc(c.ref)}">${esc(c.wert)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : ""}
    <div class="imp-abschnitte">${v.abschnitte.map(a => `<div class="imp-abschnitt ${a.treffer ? "imp-treffer" : ""}" ${a.treffer ? 'id="imp-ziel"' : ""}>
      <span class="muted klein">${esc(a.ort)}${a.ocr ? " · OCR" : ""}</span><div>${esc(a.text)}</div></div>`).join("")}</div></form>`;
  document.body.appendChild(dlg);
  dlg.addEventListener("close", () => dlg.remove());
  dlg.showModal();
  const z = dlg.querySelector("#imp-ziel");
  if (z) z.scrollIntoView({ block: "center" });
}

// Zum Ziel: Stammdatenfeld, Planungssession oder Dokument
async function importZiel(ziel) {
  if (ziel.art === "stammdaten" && ziel.feld) {
    if (S.tab !== "stammdaten") { location.hash = `#/audit/${S.audit.id}/stammdaten`; await new Promise(r => setTimeout(r, 400)); }
    const el = document.getElementById(`wrap_${ziel.feld}`);
    if (!el) return toast("Feld ist in diesem Profil nicht sichtbar.", true);
    const g = el.closest("details"); if (g) g.open = true;
    el.scrollIntoView({ block: "center" }); el.classList.add("imp-ziel-blink"); setTimeout(() => el.classList.remove("imp-ziel-blink"), 2500);
    const inp = el.querySelector("input, select, textarea"); if (inp) inp.focus({ preventScroll: true });
    return;
  }
  if (ziel.art === "planung") {
    let z = {};
    try { z = await api("GET", `/api/audits/${S.audit.id}/import/planziel?datei=${encodeURIComponent(ziel.datei || "")}&session=${encodeURIComponent(ziel.session || "")}&zeile=${encodeURIComponent(ziel.zeile || "")}`); } catch (e) { /* noch nicht übernommen */ }
    if (!z.tag) return toast("Die Session ist noch nicht in der Planung – erst nach „Eindeutige Daten übernehmen“ erreichbar.", true, 7000);
    S.planStufe = z.stufe1 ? "stufe1" : "audit";
    location.hash = `#/audit/${S.audit.id}/planung`;
    for (let i = 0; i < 30; i++) {
      await new Promise(r => setTimeout(r, 150));
      const tr = document.querySelector(`tr[data-tag="${z.tag}"][data-i="${z.i}"]`);
      if (tr) { tr.scrollIntoView({ block: "center" }); tr.classList.add("imp-ziel-blink"); setTimeout(() => tr.classList.remove("imp-ziel-blink"), 3000); return; }
    }
  }
}
