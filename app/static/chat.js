/* Chatfenster zum geöffneten Audit (Ben, 17.12.2026)
   Knopf „💬 Chat“ oben rechts öffnet ein einklappbares Fenster unten rechts. Fragen gehen mit den Daten des Audits an
   die KI, die auf der Seite Prompts für „Chat zum Audit“ gewählt ist. Der Chat ändert nichts; Vorschläge zu
   Stammdatenfeldern werden erst mit „Übernehmen“ gespeichert (normale Stammdaten-Anfrage, also mit ↶ Rückgängig).
   Der Verlauf bleibt lokal im Browser (je Audit). */
(function () {
  const CHAT = { offen: localStorage.getItem("chatOffen") === "1", laeuft: false, pending: new Set(), nachTm: null };
  const lokalZeit = t => Date.parse(String(t || "").replace(" ", "T")) || 0;   // Serverzeit „JJJJ-MM-TT hh:mm:ss“ (lokal)
  const chatAudit = () => (location.hash.match(/^#\/audit\/(\w+)/) || [])[1] || "";
  const schluessel = aid => `chatVerlauf_${aid}`;
  const laden = aid => { try { return JSON.parse(localStorage.getItem(schluessel(aid)) || "[]"); } catch (e) { return []; } };
  const sichern = (aid, v) => localStorage.setItem(schluessel(aid), JSON.stringify(v.slice(-60)));
  const VORSCHLAEGE = [
    "Prüfe die Auditdaten auf Inkonsistenzen.",
    "Passen Kalkulation, Stammdaten und Auditplanung zusammen?",
    "Was fehlt noch für die Auditdokumentation?",
    "Trage in jede Session Bereich/Abteilung und Teilnehmer ein, außer in Pausen und Auditorenzeit: …",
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
        offene Klärungen und gekürzte Notizen dieses Audits. Befehle wie „Trage in jede Session … ein“ oder „Übernimm die
        Dokumente in Managementsystem und Prozesse“ zeigt sie als Vorschau; geändert wird erst mit „Ausführen“.</div></div>`;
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
          ${(b.befehle || []).map((x, j) => befehlKarte(x, i, j)).join("")}
          ${b.gekuerzt && b.gekuerzt.length ? `<div class="klein chat-hinweis">Gekürzt an die KI: ${esc(b.gekuerzt.join(", "))}</div>` : ""}
        </div>`).join("") + (CHAT.laeuft ? `<div class="chat-b ki"><div class="chat-text chat-denkt">Die KI liest das Audit …</div></div>` : "");
    }
    verlaufEl.scrollTop = verlaufEl.scrollHeight;
    nachladen(aid, v);
    verlaufEl.querySelectorAll(".chat-vorschlag").forEach(b => b.onclick = () => {
      const t = b.textContent.trim();
      if (!t.endsWith("…")) return senden(t);
      eingabe.value = t.slice(0, -1); eingabe.focus();   // Vorlage zum Ergänzen
    });
    verlaufEl.querySelectorAll("[data-bfaus]").forEach(b => b.onclick = () => befehlAusfuehren(b.dataset.bfaus, true));
    verlaufEl.querySelectorAll("[data-bfweg]").forEach(b => b.onclick = () => befehlAusfuehren(b.dataset.bfweg, false));
    verlaufEl.querySelectorAll("[data-bfneu]").forEach(b => b.onclick = () => befehlVorschau(aid, ...b.dataset.bfneu.split(":").map(Number)));
    verlaufEl.querySelectorAll("[data-uebern]").forEach(b => b.onclick = () => uebernehmen(b.dataset.uebern, true));
    verlaufEl.querySelectorAll("[data-verwerf]").forEach(b => b.onclick = () => uebernehmen(b.dataset.verwerf, false));
  }

  /* Befehle (Ben, 18.12.2026): Vorschau berechnen, „Ausführen“ schreibt (mit ↶ Rückgängig) */
  const BEFEHL_NAME = { sessions_setzen: "Auditplanung befüllen", prozesse_dokumente: "Dokumente den Prozessen zuordnen",
    stammdaten_setzen: "Stammdaten ändern" };
  const zeilenText = t => esc(t || "").replace(/\n/g, "<br>");
  function befehlKarte(x, i, j) {
    const v = x.vorschau || {};
    const kopf = `<div><b>⚡ ${esc(v.titel || BEFEHL_NAME[x.befehl] || x.befehl)}</b></div>`;
    if (x.status === "laeuft") return `<div class="chat-befehl">${kopf}<div class="klein chat-denkt">Vorschau wird erstellt … ${x.befehl === "prozesse_dokumente" ? "(liest jedes Dokument, jeden Screenshot und die Notizen – das kann dauern; der Fortschritt steht unten links)" : ""}</div></div>`;
    if (x.status === "fehler") return `<div class="chat-befehl fehler">${kopf}<div class="klein">${esc(x.fehler)}</div>
      <button type="button" class="mini sekundaer" data-bfneu="${i}:${j}">Erneut versuchen</button></div>`;
    const a = v.aenderungen || [];
    const MAX = 40;
    let liste = "";
    if (x.befehl === "sessions_setzen") {
      liste = a.slice(0, MAX).map(z => `<li>${esc(z.label)}: ${esc(z.feldname)} ${z.alt ? `<s>${esc(z.alt)}</s> → ` : ""}<b>${esc(z.neu) || "(leer)"}</b></li>`).join("");
    } else if (x.befehl === "prozesse_dokumente") {
      liste = a.slice(0, MAX).map(z => `<li><b>${esc(z.nr)} ${esc(z.prozess)}</b>
        ${z.eigner_neu !== z.eigner_alt ? `<div class="klein">Eigner: <b>${esc(z.eigner_neu)}</b>${z.eigner_grund ? ` <span class="chat-hinweis">(${esc(z.eigner_grund)})</span>` : ""}</div>` : ""}
        ${(z.neu || []).length ? `<div class="klein">Neu/aktualisiert: ${z.neu.map(esc).join("; ")}</div>` : ""}
        ${z.hinweis ? `<div class="klein chat-status">${esc(z.hinweis)}</div>` : ""}</li>`).join("");
    } else {
      liste = a.slice(0, MAX).map(z => `<li>${esc(z.label)}: ${z.alt ? `<s>${wert(z.alt)}</s> → ` : ""}<b>${wert(z.wert) || "(leer)"}</b></li>`).join("");
    }
    const mehr = a.length > MAX ? `<li class="klein">… und ${a.length - MAX} weitere</li>` : "";
    const extra = [
      (v.ausgelassen || []).length ? `Ausgelassen: ${v.ausgelassen.map(esc).join("; ")}` : "",
      (v.ohne_prozess || []).length ? `Keinem Prozess zugeordnet (nicht eingetragen): ${v.ohne_prozess.map(esc).join("; ")}` : "",
      (v.ohne_dokument || []).length ? `Ohne passendes Dokument mit Version/Freigabe: ${v.ohne_dokument.map(esc).join("; ")}` : "",
      (v.ohne_version || []).length ? `Ohne Version/Freigabedatum (nicht eingetragen): ${v.ohne_version.map(esc).join("; ")}` : "",
      (v.fehler || []).length ? `Nicht gelesen: ${v.fehler.map(esc).join("; ")}` : "",
    ].filter(Boolean).map(t => `<div class="klein chat-hinweis">${t}</div>`).join("");
    const fuss = x.status === "ausgefuehrt" ? `<div class="klein chat-status">✓ ${zeilenText(x.ergebnis)}</div>`
      : x.status === "verworfen" ? `<div class="klein chat-status">verworfen</div>`
      : a.length ? `<button type="button" class="mini" data-bfaus="${i}:${j}">Ausführen</button>
         <button type="button" class="mini sekundaer" data-bfweg="${i}:${j}">Verwerfen</button>` : "";
    const neu = x.befehl === "prozesse_dokumente" && !["ausgefuehrt", "laeuft"].includes(x.status)
      ? `<button type="button" class="mini sekundaer" data-bfneu="${i}:${j}" title="Material neu einlesen (dauert einige Minuten)">↻ Neu einlesen</button>` : "";
    const zeit = v.erstellt ? `<div class="klein chat-hinweis">Ausgewertet am ${esc(String(v.erstellt).replace(/^(\d{4})-(\d\d)-(\d\d)[ T](\d\d:\d\d).*/, "$3.$2.$1 $4"))}${v.gelesen != null ? `, ${v.gelesen} Quellen gelesen` : ""}</div>` : "";
    return `<div class="chat-befehl">${kopf}<ul class="chat-liste">${liste}${mehr}</ul>${extra}${zeit}${fuss}${neu}</div>`;
  }

  async function befehlVorschau(aid, i, j) {
    let v = laden(aid);
    const x = v[i] && (v[i].befehle || [])[j];
    if (!x) return;
    x.status = "laeuft"; x.gestartet = Date.now(); delete x.fehler; sichern(aid, v);
    const key = `${aid}:${i}:${j}`; CHAT.pending.add(key);
    if (chatAudit() === aid) zeichnen();
    const body = { befehl: { befehl: x.befehl, felder: x.felder, ausser: x.ausser, nur: x.nur, modus: x.modus } };
    try {
      const r = x.befehl === "prozesse_dokumente"
        ? await apiJob("POST", `/api/audits/${aid}/chat/vorschau`, body, "Chat: Dokumente den Prozessen zuordnen", `chat-${aid}`)
        : await api("POST", `/api/audits/${aid}/chat/vorschau`, body);
      v = laden(aid); const y = v[i] && v[i].befehle[j]; if (!y) return;
      y.vorschau = r; y.status = "vorschau";
    } catch (e) {
      v = laden(aid); const y = v[i] && v[i].befehle[j]; if (!y) return;
      y.status = "fehler"; y.fehler = e.message;
    } finally { CHAT.pending.delete(key); }
    sichern(aid, v);
    if (chatAudit() === aid) zeichnen();
  }

  // Läuft eine lange Auswertung nicht mehr in dieser Seite (Neuladen, Reiterwechsel), holt der Chat das Ergebnis vom Server
  function nachladen(aid, v) {
    clearTimeout(CHAT.nachTm);
    const offen = [];
    v.forEach((b, i) => (b.befehle || []).forEach((x, j) => {
      if (x.status === "laeuft" && x.befehl === "prozesse_dokumente" && !CHAT.pending.has(`${aid}:${i}:${j}`)) offen.push([i, j, x]);
    }));
    if (!offen.length) return;
    CHAT.nachTm = setTimeout(async () => {
      let g = {};
      try { g = await api("GET", `/api/audits/${aid}/chat/vorschau?befehl=prozesse_dokumente`); } catch (e) { g = {}; }
      const w = laden(aid);
      let geaendert = false;
      for (const [i, j] of offen) {
        const y = w[i] && (w[i].befehle || [])[j];
        if (!y || y.status !== "laeuft") continue;
        if (g.erstellt && lokalZeit(g.erstellt) >= (y.gestartet || 0) - 5000) {
          if (g.abbruch) { y.status = "fehler"; y.fehler = g.abbruch; } else { y.vorschau = g; y.status = "vorschau"; }
          geaendert = true;
        }
        else if (typeof jobLaeuft === "function" && !jobLaeuft(`chat-${aid}`) && Date.now() - (y.gestartet || 0) > 30000) {
          y.status = "fehler"; y.fehler = "Die Auswertung wurde abgebrochen (z. B. App neu gestartet). Bitte erneut versuchen."; geaendert = true;
        }
      }
      if (geaendert) sichern(aid, w);
      if (chatAudit() === aid && !fenster.hidden) zeichnen();
    }, 5000);
  }

  async function befehlAusfuehren(pos, ja) {
    const aid = chatAudit();
    const [i, j] = pos.split(":").map(Number);
    const v = laden(aid);
    const x = v[i] && (v[i].befehle || [])[j];
    if (!x) return;
    if (!ja) { x.status = "verworfen"; sichern(aid, v); return zeichnen(); }
    try {
      const r = await api("POST", `/api/audits/${aid}/chat/ausfuehren`, { vorschau: x.vorschau });
      x.status = "ausgefuehrt";
      x.ergebnis = r.text + ((r.hinweise || []).length ? "\n" + r.hinweise.join("\n") : "") + "\n(↶ Rückgängig möglich)";
      toast(r.text, !!(r.hinweise || []).length, 6000);
      if (r.auswirkung && typeof zeigeEintragAuswirkung === "function" && ((r.auswirkung.dokumente || []).length || (r.auswirkung.neu || []).length))
        zeigeEintragAuswirkung("Chat-Befehl", r.auswirkung);
      if (typeof route === "function") route();
    } catch (e) { return toast(e.message, true, 6000); }
    sichern(aid, v);
    zeichnen();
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
      w.push({ rolle: "ki", text: r.antwort, aenderungen: r.aenderungen || [], gekuerzt: r.gekuerzt || [], am: new Date().toISOString(),
        befehle: (r.befehle || []).map(b => ({ ...b, status: "laeuft" })) });
      sichern(aid, w);
      const i = w.length - 1;
      (r.befehle || []).forEach((_, j) => setTimeout(() => befehlVorschau(aid, i, j), 0));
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

  // Befehl direkt aus einem Reiter starten (z. B. Knopf im Reiter „Managementsystem und seine Prozesse“)
  window.chatBefehl = async (befehl, text) => {
    const aid = chatAudit();
    if (!aid) return;
    CHAT.offen = true; localStorage.setItem("chatOffen", "1"); sichtbar();
    let g = {};
    try { g = await api("GET", `/api/audits/${aid}/chat/vorschau?befehl=${encodeURIComponent(befehl)}`); } catch (e) { g = {}; }
    if (g.erstellt && !g.abbruch && !g.ausgefuehrt && Date.now() - lokalZeit(g.erstellt) < 7 * 86400000) {
      const w = laden(aid);
      w.push({ rolle: "ki", text: "Hier ist die letzte Auswertung. „Ausführen“ trägt sie ein, „↻ Neu einlesen“ liest das Material erneut.",
        am: new Date().toISOString(), befehle: [{ befehl, felder: [], ausser: [], nur: [], modus: "", status: "vorschau", vorschau: g }] });
      sichern(aid, w); return zeichnen();
    }
    const v = laden(aid);
    v.push({ rolle: "ki", text: text || "Befehl gestartet.", am: new Date().toISOString(),
      befehle: [{ befehl, felder: [], ausser: [], nur: [], modus: "", status: "laeuft" }] });
    sichern(aid, v); zeichnen();
    befehlVorschau(aid, v.length - 1, 0);
  };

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
