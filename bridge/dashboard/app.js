"use strict";
const $ = (id) => document.getElementById(id);
const CATS = {vitals:"Santé et endurance", combat:"Combat", movement:"Déplacement", gravity:"Gravité", environment:"Environnement",
  inventory:"Inventaire", economy:"Économie", map:"Carte", buttons:"Manette", status:"États", world:"Monde", restriction:"Restrictions", extreme:"Extrême"};
const RISK = {low:"faible", medium:"moyen", high:"élevé"};
let state = null, offset = 0, sock = null, rows = {}, built = "";

function el(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) k === "class" ? (e.className = v) : (e[k] = v);
  for (const kid of kids) e.append(kid);
  return e;
}
function send(obj) { if (sock && sock.readyState === 1) sock.send(JSON.stringify(obj)); }
function connect() {
  sock = new WebSocket(`ws://${location.host}/ws`);
  sock.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.t === "state") { state = m.d; offset = state.server_time - Date.now() / 1000; render(); }
    else if (m.t === "chat") addChat(m.d);
    else if (m.t === "log") addLog(m.d);
    else if (m.t === "error") addLog({level: "error", msg: m.d, ts: Date.now() / 1000});
  };
  sock.onclose = () => { pill("conn", "Pont déconnecté", "bad"); setTimeout(connect, 1500); };
}
const pills = {};
function pill(key, text, level) {
  if (!pills[key]) { pills[key] = el("span", {class: "pill"}, el("i"), el("span")); $("pills").append(pills[key]); }
  pills[key].className = "pill " + level;
  pills[key].lastChild.textContent = text;
}
function time(ts) { return new Date(ts * 1000).toLocaleTimeString(); }
function addChat(c) {
  const li = el("li"); li.append(el("strong", {textContent: c.user + " "}), document.createTextNode(c.text));
  $("chat").append(li); while ($("chat").children.length > 60) $("chat").firstChild.remove();
  $("chat").scrollTop = 1e9;
}
function addLog(l) {
  const li = el("li", {class: l.level, textContent: `${time(l.ts)}  ${l.msg}`});
  $("log").append(li); while ($("log").children.length > 100) $("log").firstChild.remove();
  $("log").scrollTop = 1e9;
}
function render() {
  const s = state, sw = s.switch, tw = s.twitch;
  pill("conn", "Pont connecté", "ok");
  pill("sw", !sw.connected ? "Console injoignable" : !sw.game_ok ? "Jeu non reconnu" : !sw.build_ok ? "Version du jeu inconnue" : "Console prête",
       s.engine.ready ? "ok" : sw.connected ? "warn" : "bad");
  pill("tw", !tw.enabled ? "Twitch désactivé" : tw.connected ? `Twitch : ${tw.login}` : tw.auth ? "Twitch : autorisation requise" : "Twitch : connexion…",
       tw.connected ? "ok" : tw.enabled ? "warn" : "warn");
  if (s.simulate) pill("sim", "Simulation", "warn");
  $("panic").hidden = s.engine.paused; $("resume").hidden = !s.engine.paused;
  const b = $("banner");
  if (tw.auth) { b.hidden = false; b.replaceChildren("Autorisez Twitch : ouvrez ", el("a", {href: tw.auth.uri, target: "_blank", rel: "noopener", textContent: tw.auth.uri}), " et saisissez le code ", el("strong", {textContent: tw.auth.code})); }
  else if (s.engine.paused) { b.hidden = false; b.textContent = "Récompenses en pause. Rien n'est appliqué au jeu et les récompenses Twitch sont masquées."; }
  else if (sw.connected && !s.engine.ready) { b.hidden = false; b.textContent = `Console connectée, mais ce n'est pas Tears of the Kingdom ${s.game.version} (titre ${sw.title_id}, build ${sw.build_id}).`; }
  else b.hidden = true;
  renderQueue(); buildCatalog(); updateCatalog(); updateCalib();
}
function renderQueue() {
  const q = state.engine.queue;
  $("queue-count").textContent = q.length ? `(${q.length})` : "";
  $("queue").replaceChildren(...q.map((j, i) => el("li", {}, el("span", {class: "n", textContent: i + 1}), el("span", {textContent: `${j.name} — ${j.viewer}`}))));
}
function renderActive() {
  if (!state) return;
  const now = Date.now() / 1000 + offset, list = state.engine.active;
  $("active-empty").hidden = list.length > 0;
  const keep = new Set(list.map((a) => "a" + a.id));
  for (const li of [...$("active").children]) if (!keep.has(li.id)) li.remove();
  for (const a of list) {
    let li = $("a" + a.id);
    if (!li) { li = el("li", {id: "a" + a.id}, el("div", {class: "name", textContent: a.name}), el("div", {class: "who"}), el("div", {class: "bar"}, el("b"))); $("active").append(li); }
    const total = Math.max(0.1, a.ends - a.started), left = Math.max(0, a.ends - now);
    li.querySelector(".who").textContent = `${a.viewer} · ${Math.ceil(left)} s`;
    li.querySelector("b").style.width = (100 * left / total) + "%";
  }
}
function buildCatalog() {
  const sig = state.effects.map((e) => e.id).join();
  if (sig === built) return;
  built = sig; rows = {}; const root = $("catalog"); root.replaceChildren();
  const groups = {};
  for (const e of state.effects) (groups[e.planned ? "planned" : e.category] ||= []).push(e);
  for (const [cat, list] of Object.entries(groups)) {
    const t = el("table"); t.append(el("thead", {}, el("tr", {}, ...["Effet", "Coût", "Risque", "Activé", "Validé", ""].map((h) => el("th", {textContent: h})))));
    const body = el("tbody");
    for (const e of list) {
      const r = {tr: el("tr"), name: el("td", {class: "name"}), cost: el("td", {class: "num", textContent: e.cost}), risk: el("td"),
        en: el("input", {type: "checkbox", disabled: e.planned}), ver: el("input", {type: "checkbox", disabled: e.planned}), test: el("button", {class: "mini", type: "button", textContent: "Tester", disabled: e.planned})};
      r.name.append(document.createTextNode(e.name + " "), el("span", {class: "tag", textContent: e.planned ? "planifié" : e.kind === "buttons" || e.kind === "stick" ? "manette" : e.duration ? e.duration + " s" : "instantané"}), document.createTextNode(" "));
      r.live = el("span", {class: "tag live", hidden: true, textContent: "récompense"}); r.name.append(r.live);
      r.name.title = e.description;
      r.risk.append(el("span", {class: "tag " + e.risk, textContent: RISK[e.risk]}));
      r.en.setAttribute("aria-label", "Activer " + e.name); r.ver.setAttribute("aria-label", "Valider " + e.name);
      r.en.onchange = () => send({cmd: "toggle", effect: e.id, value: r.en.checked});
      r.ver.onchange = () => send({cmd: "verify", effect: e.id, value: r.ver.checked});
      r.test.onclick = () => send({cmd: "trigger", effect: e.id});
      r.tr.append(r.name, r.cost, r.risk, el("td", {}, r.en), el("td", {}, r.ver), el("td", {}, r.test));
      body.append(r.tr); rows[e.id] = r; r.search = (e.name + " " + e.id + " " + e.category).toLowerCase();
    }
    t.append(body); root.append(el("div", {class: "cat"}, el("h3", {textContent: cat === "planned" ? "Planifiés (non implémentés)" : CATS[cat] || cat}), t));
  }
  applyFilter();
}
function updateCatalog() {
  const cd = state.engine.cooldowns;
  for (const e of state.effects) {
    const r = rows[e.id]; if (!r) continue;
    r.en.checked = e.enabled; r.ver.checked = e.verified; r.live.hidden = !e.reward;
    r.tr.className = e.enabled ? "" : "off";
    r.test.disabled = e.planned || !state.engine.ready || state.engine.paused || !!cd[e.id];
    r.test.textContent = cd[e.id] ? Math.ceil(cd[e.id]) + " s" : "Tester";
  }
}
function applyFilter() {
  const q = $("filter").value.trim().toLowerCase();
  for (const r of Object.values(rows)) r.tr.hidden = q && !r.search.includes(q);
}
function updateCalib() {
  const c = state.engine.calibration;
  $("calib-value").textContent = c.value == null ? "–" : c.value.toFixed(2);
  $("calib-toggle").textContent = c.on ? "Arrêter la lecture" : "Démarrer la lecture";
  $("calib-info").textContent = c.on ? (c.error ? "Lecture impossible : " + c.error : "Adresse " + c.addr) : "";
}
$("panic").onclick = () => send({cmd: "panic"});
$("resume").onclick = () => send({cmd: "resume"});
$("sync").onclick = () => send({cmd: "sync_rewards"});
$("restore").onclick = () => send({cmd: "restore_all"});
$("calib-toggle").onclick = () => send({cmd: "calibrate", value: !(state && state.engine.calibration.on)});
$("filter").oninput = applyFilter;
setInterval(renderActive, 250);
fetch("/api/state").then((r) => r.json()).then((s) => { s.chat.forEach(addChat); s.log.forEach(addLog); }).catch(() => {});
connect();
