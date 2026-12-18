/* DQS (Ben, 18.12.2026): Reiter „Auditierte Themen“ – je Thema aus dem Audit (doppelte nur einmal) die Felder des
   DQS-Formulars „Eintrag bearbeiten“, jedes mit 📋 zum Kopieren. Referenzdokumente nur mit Version und Datum,
   Auditdetails als ein neutraler, individueller Absatz. Aktualisiert sich mit den Notizen; eigene Änderungen bleiben,
   eine neue automatische Fassung erscheint als Vorschlag. */

async function tabMsThemen(t) {
  const a = S.audit;
  let D;
  try { D = await api("GET", `/api/audits/${a.id}/dqs-themen`); }
  catch (e) { t.innerHTML = `<div class="hinweis err">${esc(e.message)}</div>`; return; }
  const kiText = k => k.wahl === "aus" ? "keine KI – Auditdetails aus den Notizen" : k.wahl === "claude" ? "Claude (Cloud)" : `lokale KI${k.modell ? " (" + k.modell + ")" : ""}${k.bereit ? "" : " – nicht bereit, Auditdetails aus den Notizen"}`;
  const kopieren = async text => {
    try { await navigator.clipboard.writeText(text); }
    catch (e) { const h = document.createElement("textarea"); h.value = text; document.body.appendChild(h); h.select(); document.execCommand("copy"); h.remove(); }
    toast("Kopiert.");
  };
  const nurOffen = () => localStorage.getItem("dtNurOffen") === "1";
  t.innerHTML = `
    <div class="row"><h2 style="margin:0">Auditierte Themen</h2><span class="spacer"></span>
      <span class="badge" title="KI für diesen Einsatzfall – auf der Seite „Prompts“ änderbar">${esc(kiText(D.ki))}</span>
      <a href="#/prompts" class="klein">Prompt/KI ändern</a></div>
    <p class="muted klein">Je Prozess aus „Managementsystem und seine Prozesse“ (K01–K04, P01–P14 und Sonderprozesse) ein Kasten mit
      eigenem Text – nur aus den Sessions der Stufe 2, zugeordnet über den Normbezug. Alle Felder des DQS-Formulars „Eintrag bearbeiten“ – jedes Feld mit 📋 zum Kopieren. Referenzdokumente nur mit Versionsstand und Datum.
      Eigentümer, Referenzdokumente und Anforderungen ergänzen sich aus „Managementsystem und seine Prozesse“. Ändern sich die Notizen, werden die
      Felder automatisch aktualisiert; was du selbst änderst, bleibt – eine neue Fassung erscheint dann als Vorschlag.</p>
    <div class="row" style="margin-bottom:8px"><span id="dt-stand" class="muted klein"></span><span class="spacer"></span>
      <label class="klein"><input type="checkbox" id="dt-offen" ${nurOffen() ? "checked" : ""}> nur unvollständige</label>
      <button type="button" id="dt-neu">↻ Jetzt aktualisieren</button></div>
    ${D.fehler ? `<div class="hinweis err klein">Letzte Aktualisierung fehlgeschlagen: ${esc(D.fehler)}</div>` : ""}
    <div id="dt-themen"></div>`;
  const stand = () => {
    const n = D.themen.length, voll = D.themen.filter(x => x.vollstaendig).length;
    $("#dt-stand", t).textContent = `${n} Prozesse, ${voll} vollständig · ` + (D.laeuft ? "wird gerade aktualisiert …" : !D.aktuell ? "Aktualisierung steht an …"
      : D.zeit ? `automatisch aktualisiert ${deZeit(D.zeit)}` : "aktuell");
  };
  const tm = {}, gespeichert = {};
  const id = (k, f) => `${k}:${f}`;
  const speichern = async (ta, info) => {
    const k = ta.dataset.key, f = ta.dataset.feld, i = id(k, f);
    clearTimeout(tm[i]); delete tm[i];
    if (ta.value === gespeichert[i]) return;
    try { await api("PUT", `/api/audits/${a.id}/dqs-themen`, { key: k, feld: f, text: ta.value }); gespeichert[i] = ta.value;
      if (info) info.textContent = `gespeichert ${new Date().toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })}`; }
    catch (e) { if (info) info.textContent = "nicht gespeichert"; toast(e.message, true, 8000); }
  };
  const alleSpeichern = () => Promise.all($$("[data-feld]", t).map(ta => tm[id(ta.dataset.key, ta.dataset.feld)] ? speichern(ta) : null));
  const feldHtml = (th, f) => {
    gespeichert[id(th.key, f.feld)] = f.text;
    const zeilen = f.feld === "details" ? Math.min(12, Math.max(4, Math.ceil((f.text || "").length / 120) + 1))
      : f.feld === "refdok" || f.feld === "anforderungen" ? Math.min(8, Math.max(2, (f.text || "").split("\n").length + 1)) : 1;
    const attr = `data-key="${esc(th.key)}" data-feld="${esc(f.feld)}"`;
    const eingabe = f.feld === "auditiert"
      ? `<select ${attr} style="width:auto">${["", "Ja", "Nein"].map(w => `<option ${w === f.text ? "selected" : ""}>${w}</option>`).join("")}</select>`
      : zeilen === 1 ? `<input ${attr} value="${esc(f.text)}" style="width:100%">`
      : `<textarea ${attr} rows="${zeilen}" style="width:100%">${esc(f.text)}</textarea>`;
    return `<div class="dt-feld${f.leer ? " dt-leer" : ""}" style="margin:6px 0">
      <div class="row"><span class="klein"><b>${esc(f.label)}</b></span>
        ${f.status === "eigen" ? `<span class="badge info" title="Dein Text – wird nicht automatisch überschrieben">selbst geändert</span>` : ""}
        ${f.leer ? `<span class="badge err">fehlt</span>` : ""}<span class="spacer"></span>
        <span class="muted klein" data-info="${esc(id(th.key, f.feld))}"></span>
        <button type="button" class="klein" data-kopie="${esc(id(th.key, f.feld))}" title="Feld kopieren">📋</button></div>
      ${eingabe}
      ${f.feld === "refdok" && f.leer ? `<div class="muted klein">Kein Dokument mit Versionsstand und Datum in den Notizen gefunden – z. B. „ISMS-Leitlinie, Version 2.1, 12.03.2026“ in den eingesehenen Dokumenten der Session ergänzen.</div>` : ""}
      ${f.vorschlag ? `<div class="hinweis warn klein" style="margin-top:4px"><b>Neue Fassung aus den Notizen:</b><div style="white-space:pre-line">${esc(f.vorschlag)}</div>
        <div class="row" style="margin-top:4px"><span class="spacer"></span><button type="button" class="klein sekundaer" data-vs="${esc(th.key)}" data-vf="${esc(f.feld)}" data-ja="0">Verwerfen</button>
        <button type="button" class="klein" data-vs="${esc(th.key)}" data-vf="${esc(f.feld)}" data-ja="1">Übernehmen</button></div></div>` : ""}</div>`;
  };
  const zeichnen = () => {
    const liste = D.themen.filter(th => !nurOffen() || !th.vollstaendig);
    $("#dt-themen", t).innerHTML = liste.map(th => `
      <details class="card" style="margin:0 0 10px" ${th.vollstaendig && D.themen.length > 6 ? "" : "open"} data-thema="${esc(th.key)}">
        <summary class="row" style="cursor:pointer"><b>${th.nr ? esc(th.nr) + " " : ""}${esc(th.titel)}</b>
          ${th.vollstaendig ? `<span class="badge ok">vollständig</span>` : `<span class="badge err" title="${esc("fehlt: " + th.fehlen.join(", "))}">${th.fehlen.length} offen</span>`}
          ${th.auditiert ? "" : `<span class="badge warn" title="Zu diesem Prozess steht noch nichts in den Notizen der Stufe 2">noch keine Notizen</span>`}
          <span class="muted klein">${th.sessions.length ? "Sessions " + esc([...new Set(th.sessions.map(s => s.nr))].join(", ")) : "keine Stufe-2-Session"}</span><span class="spacer"></span>
          <button type="button" class="klein sekundaer" data-alle="${esc(th.key)}" title="Alle Felder dieses Themas kopieren">📋 Alle Felder</button></summary>
        ${th.felder.map(f => feldHtml(th, f)).join("")}
      </details>`).join("") || `<div class="card muted">${D.themen.length ? "Alle Prozesse sind vollständig." : "Keine Prozesse – bitte „Managementsystem und seine Prozesse“ prüfen."}</div>`;
    $$("[data-feld]", t).forEach(ta => {
      const i = id(ta.dataset.key, ta.dataset.feld), info = $(`[data-info="${CSS.escape(i)}"]`, t);
      const los = () => { info.textContent = "wird gespeichert …"; clearTimeout(tm[i]); tm[i] = setTimeout(() => speichern(ta, info), 800); };
      ta.oninput = los; ta.onchange = () => speichern(ta, info);
      ta.onblur = () => { if (tm[i]) speichern(ta, info); };
    });
    $$("[data-kopie]", t).forEach(b => (b.onclick = e => { e.preventDefault(); const [k, f] = b.dataset.kopie.split(":"); kopieren($(`[data-key="${CSS.escape(k)}"][data-feld="${CSS.escape(f)}"]`, t).value); }));
    $$("[data-alle]", t).forEach(b => (b.onclick = e => {
      e.preventDefault();
      const th = D.themen.find(x => x.key === b.dataset.alle);
      kopieren(th.felder.map(f => `${f.label}:\n${$(`[data-key="${CSS.escape(th.key)}"][data-feld="${CSS.escape(f.feld)}"]`, t).value}`).join("\n\n"));
    }));
    $$("[data-vs]", t).forEach(b => (b.onclick = async () => {
      await alleSpeichern();
      await tryApi("POST", `/api/audits/${a.id}/dqs-themen/vorschlag`, { key: b.dataset.vs, feld: b.dataset.vf, uebernehmen: b.dataset.ja === "1" });
      tabMsThemen(t);
    }));
  };
  stand(); zeichnen();
  $("#dt-offen", t).onchange = e => { localStorage.setItem("dtNurOffen", e.target.checked ? "1" : "0"); zeichnen(); };
  $("#dt-neu", t).onclick = async () => {
    await alleSpeichern();
    await tryApi("POST", `/api/audits/${a.id}/dqs-themen/aktualisieren`, {});
    D.laeuft = true; stand(); warte();
  };
  // Solange im Hintergrund aktualisiert wird: nachladen (nicht während du tippst)
  let pollT = null;
  const warte = () => {
    clearTimeout(pollT);
    pollT = setTimeout(async () => {
      if (S.tab !== "msthemen" || !document.body.contains($("#dt-themen", t) || document.createElement("i"))) return;
      let n;
      try { n = await api("GET", `/api/audits/${a.id}/dqs-themen`); } catch (e) { return warte(); }
      const fokus = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.feld : null;
      if (!fokus && !Object.keys(tm).length) { D = n; zeichnen(); } else D.laeuft = n.laeuft;
      D.aktuell = n.aktuell; D.zeit = n.zeit; stand();
      if (n.laeuft || !n.aktuell) warte();
    }, 5000);
  };
  if (D.laeuft || !D.aktuell) warte();
}
