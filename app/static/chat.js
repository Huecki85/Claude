/* Chatfenster zum geöffneten Audit (Ben, 17.12.2026)
   Knopf „💬 Chat“ oben rechts öffnet ein einklappbares Fenster unten rechts. Fragen gehen mit den Daten des Audits an
   die KI, die auf der Seite Prompts für „Chat zum Audit“ gewählt ist. Der Chat ändert nichts; Vorschläge zu
   Stammdatenfeldern werden erst mit „Übernehmen“ gespeichert (normale Stammdaten-Anfrage, also mit ↶ Rückgängig).
   Der Verlauf bleibt lokal im Browser (je Audit). */
(function () {
  const CHAT = { offen: localStorage.getItem("chatOffen") === "1", laeuft: false };
  const chatAudit = () => (location.hash.match(/^#\/audit\/(\w+)/) || [])[1] || "";
  const schluessel = aid => `chatVerlauf_${aid}`;
  const laden = aid => { try { return JSON.parse(localStorage.getItem(schluessel(aid)) || "[]"); } catch (e) { return []; } };
  const sichern = (aid, v) => localStorage.setItem(schluessel(aid), JSON.stringify(v.slice(-60)));
  const VORSCHLAEGE = [
    "Prüfe die Auditdaten auf Inkonsistenzen.",
    "Passen Kalkulation, Stammdaten und Auditplanung zusammen?",
    "Was fehlt noch für die Auditdokumentation?",
  ];

  const knopf = document.createElement("button");
  knopf.id = "btn-chat"; knopf.className = "ghost"; knopf.hidden = true; knopf.textContent = "💬 Chat";
  knopf.title = "Fragen zum geöffneten Audit stellen und Inkonsistenzen prüfen";
  const undo = document.getElementById("btn-undo");
  (undo ? undo.parentNode : document.querySelector(".topbar-right")).insertBefore(knopf, undo ? undo.nextSibling : null);

  const fenster = document.createElement("aside");
  fenster.id = "chat"; fenster.className = "chat"; fenster.hidden = true;
  fenster.innerHTML = `
    <div class="chat-kopf"><b>💬 Chat zum Audit</b>
      <span class="chat-knoepfe">
        <a class="klein" href="#/prompts/audit_chat" title="Prompt und KI-Wahl für den Chat">⚙ Prompt</a>
        <button type="button" class="mini sekundaer" data-c="leeren" title="Verlauf dieses Audits löschen">Leeren</button>
        <button type="button" class="mini sekundaer" data-c="gross" title="Größer/kleiner">⤢</button>
        <button type="button" class="mini sekundaer" data-c="zu" title="Schließen">✕</button></span></div>
    <div class="chat-verlauf"></div>
    <form class="chat-eingabe">
      <textarea rows="2" placeholder="Frage zum Audit … (Enter senden, Shift+Enter neue Zeile)"></textarea>
      <button type="submit">Senden</button>
    </form>`;
  document.body.appendChild(fenster);
  const verlaufEl = fenster.querySelector(".chat-verlauf");
  const eingabe = fenster.querySelector("textarea");

  const absatz = t => esc(t).replace(/\n/g, "<br>");
  const wert = v => esc(String(v || "").replace(/^(\d{4})-(\d\d)-(\d\d)$/, "$3.$2.$1"));

  function zeichnen() {
    const aid = chatAudit();
    const v = laden(aid);
    if (!v.length) {
      verlaufEl.innerHTML = `<div class="chat-leer klein">Frag etwas zu diesem Audit, z. B.:
        ${VORSCHLAEGE.map(f => `<button type="button" class="mini sekundaer chat-vorschlag">${esc(f)}</button>`).join("")}
        <div class="chat-hinweis">Die KI bekommt Stammdaten, Prüfung, Kalkulation, Planung, Teilnehmer, Feststellungen,
        offene Klärungen und gekürzte Notizen dieses Audits. Sie ändert nichts von selbst.</div></div>`;
    } else {
      verlaufEl.innerHTML = v.map((b, i) => `
        <div class="chat-b ${b.rolle === "ich" ? "ich" : "ki"} ${b.fehler ? "fehler" : ""}">
          <div class="chat-text">${absatz(b.text)}</div>
          ${(b.aenderungen || []).map((x, j) => `
            <div class="chat-vorschlag-aend">
              <div><b>${esc(x.label)}</b>: ${x.alt ? `<s>${wert(x.alt)}</s> → ` : ""}<b>${wert(x.wert) || "(leer)"}</b></div>
              ${x.begruendung ? `<div class="klein">${esc(x.begruendung)}</div>` : ""}
              ${x.status ? `<div class="klein chat-status">${esc(x.status)}</div>` :
                `<button type="button" class="mini" data-uebern="${i}:${j}">Übernehmen</button>
                 <button type="button" class="mini sekundaer" data-verwerf="${i}:${j}">Verwerfen</button>`}
            </div>`).join("")}
          ${b.gekuerzt && b.gekuerzt.length ? `<div class="klein chat-hinweis">Gekürzt an die KI: ${esc(b.gekuerzt.join(", "))}</div>` : ""}
        </div>`).join("") + (CHAT.laeuft ? `<div class="chat-b ki"><div class="chat-text chat-denkt">Die KI liest das Audit …</div></div>` : "");
    }
    verlaufEl.scrollTop = verlaufEl.scrollHeight;
    verlaufEl.querySelectorAll(".chat-vorschlag").forEach(b => b.onclick = () => senden(b.textContent));
    verlaufEl.querySelectorAll("[data-uebern]").forEach(b => b.onclick = () => uebernehmen(b.dataset.uebern, true));
    verlaufEl.querySelectorAll("[data-verwerf]").forEach(b => b.onclick = () => uebernehmen(b.dataset.verwerf, false));
  }

  async function uebernehmen(pos, ja) {
    const aid = chatAudit();
    const [i, j] = pos.split(":").map(Number);
    const v = laden(aid);
    const x = v[i] && (v[i].aenderungen || [])[j];
    if (!x) return;
    if (ja) {
      try {
        const neu = await api("PUT", `/api/audits/${aid}/stammdaten`, { werte: { [x.feld]: x.wert } });
        if (typeof S !== "undefined" && S.audit && S.audit.id === aid) S.audit = neu;
        x.status = "✓ übernommen (↶ Rückgängig möglich)";
        toast(`${x.label} geändert.`);
        if (neu.auswirkung && typeof zeigeEintragAuswirkung === "function" && (neu.auswirkung.dokumente || []).length)
          zeigeEintragAuswirkung("Chat-Vorschlag", neu.auswirkung);
        if (typeof route === "function") route();
      } catch (e) { return toast(e.message, true, 6000); }
    } else {
      x.status = "verworfen";
    }
    sichern(aid, v);
    zeichnen();
  }

  async function senden(text) {
    const aid = chatAudit();
    text = String(text || "").trim();
    if (!aid || !text || CHAT.laeuft) return;
    const v = laden(aid);
    const verlauf = v.filter(b => !b.fehler).map(b => ({ rolle: b.rolle, text: b.text }));
    v.push({ rolle: "ich", text, am: new Date().toISOString() });
    sichern(aid, v);
    CHAT.laeuft = true; eingabe.value = ""; zeichnen();
    try {
      const r = await api("POST", `/api/audits/${aid}/chat`, { frage: text, verlauf });
      const w = laden(aid);
      w.push({ rolle: "ki", text: r.antwort, aenderungen: r.aenderungen || [], gekuerzt: r.gekuerzt || [], am: new Date().toISOString() });
      sichern(aid, w);
    } catch (e) {
      const w = laden(aid);
      w.push({ rolle: "ki", text: e.message, fehler: true, am: new Date().toISOString() });
      sichern(aid, w);
    } finally {
      CHAT.laeuft = false;
      if (chatAudit() === aid) zeichnen();
    }
  }

  function sichtbar() {
    const aid = chatAudit();
    knopf.hidden = !aid;
    fenster.hidden = !(aid && CHAT.offen);
    knopf.classList.toggle("aktiv", !fenster.hidden);
    if (!fenster.hidden) zeichnen();
  }

  knopf.onclick = () => {
    CHAT.offen = fenster.hidden; localStorage.setItem("chatOffen", CHAT.offen ? "1" : "0"); sichtbar();
    if (CHAT.offen) eingabe.focus();
  };
  fenster.querySelector("[data-c=zu]").onclick = () => { CHAT.offen = false; localStorage.setItem("chatOffen", "0"); sichtbar(); };
  fenster.querySelector("[data-c=gross]").onclick = () => fenster.classList.toggle("gross");
  fenster.querySelector("[data-c=leeren]").onclick = () => {
    const aid = chatAudit();
    if (!aid || !confirm("Chatverlauf dieses Audits löschen?")) return;
    localStorage.removeItem(schluessel(aid)); zeichnen();
  };
  fenster.querySelector("form").onsubmit = e => { e.preventDefault(); senden(eingabe.value); };
  eingabe.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); senden(eingabe.value); }
  });
  window.addEventListener("hashchange", sichtbar);
  sichtbar();
})();
