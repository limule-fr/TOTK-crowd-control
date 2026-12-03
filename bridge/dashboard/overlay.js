"use strict";
let state = null, offset = 0;
function mk(tag, text, cls) { const e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e; }
function draw() {
  if (!state) return;
  const now = Date.now() / 1000 + offset, items = [];
  for (const a of state.engine.active) {
    const li = mk("li"), left = Math.max(0, a.ends - now), total = Math.max(0.1, a.ends - a.started);
    li.append(mk("span", a.name), mk("small", `${a.viewer} · ${Math.ceil(left)} s`));
    const bar = mk("div", "", "bar"), fill = mk("b"); fill.style.width = (100 * left / total) + "%"; bar.append(fill); li.append(bar); items.push(li);
  }
  for (const j of state.engine.queue.slice(0, 3)) { const li = mk("li", `${j.name} — ${j.viewer}`, "q"); items.push(li); }
  document.getElementById("list").replaceChildren(...items);
}
function connect() {
  const ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.t === "state") { state = m.d; offset = state.server_time - Date.now() / 1000; } };
  ws.onclose = () => setTimeout(connect, 1500);
}
setInterval(draw, 250); connect();
