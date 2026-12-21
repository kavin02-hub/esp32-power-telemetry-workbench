function drawDualChart(canvasId, s1, s2, c1, c2, min1, max1, min2, max2) {
  const canvas = document.getElementById(canvasId);
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  const padL = 42, padR = 42, padT = 16, padB = 20;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;

  ctx.clearRect(0, 0, w, h);
  ctx.strokeStyle = "#1e293b";
  ctx.lineWidth = 1;
  ctx.font = "11px system-ui, sans-serif";

  for (let i = 0; i <= 4; i++) {
    const y = padT + (plotH * i) / 4;
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(w - padR, y);
    ctx.stroke();

    const v1 = max1 - ((max1 - min1) * i) / 4;
    const v2 = max2 - ((max2 - min2) * i) / 4;
    ctx.fillStyle = c1;
    ctx.textAlign = "right";
    ctx.fillText(v1.toFixed(1), padL - 6, y + 4);
    ctx.fillStyle = c2;
    ctx.textAlign = "left";
    ctx.fillText(v2.toFixed(1), w - padR + 6, y + 4);
  }

  const plotLine = (data, color, lo, hi) => {
    if (data.length < 2) return;
    ctx.strokeStyle = color;
    ctx.lineWidth = 2.2;
    ctx.beginPath();
    data.forEach((val, idx) => {
      const x = padL + (idx / (data.length - 1)) * plotW;
      const frac = Math.max(0, Math.min(1, (val - lo) / (hi - lo || 1)));
      const y = padT + plotH * (1 - frac);
      if (idx === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  };

  plotLine(s1, c1, min1, max1);
  plotLine(s2, c2, min2, max2);
}

function updateBadges(latest) {
  const stateEl = document.getElementById("stateBadge");
  const relayEl = document.getElementById("relayBadge");
  const st = latest.state || "NORMAL";
  stateEl.textContent = st;
  stateEl.className = "badge " + (
    st === "TRIPPED_FAULT" ? "badge-fault" : st === "WARNING" ? "badge-warning" : "badge-normal"
  );
  relayEl.textContent = latest.relay_on ? "RELAY ON" : "RELAY OFF";
  relayEl.className = "badge " + (latest.relay_on ? "badge-relay" : "badge-relay-off");
}

function renderEvents(events) {
  const body = document.getElementById("eventsBody");
  if (!events.length) {
    body.innerHTML = '<tr><td colspan="4" class="empty">No events logged yet.</td></tr>';
    return;
  }
  body.innerHTML = events.map((ev) => (
    `<tr>` +
    `<td>${ev.ts_utc}</td>` +
    `<td class="lvl-${ev.level}">${ev.level}</td>` +
    `<td>${ev.source}</td>` +
    `<td>${ev.message}</td>` +
    `</tr>`
  )).join("");
}

async function sendCommand(command) {
  const statusEl = document.getElementById("cmdStatus");
  statusEl.textContent = `Sending ${command}...`;
  try {
    const resp = await fetch("/api/command", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ command }),
    });
    const res = await resp.json();
    statusEl.textContent = res.ok ? `${command}: ${res.reply}` : `Error: ${res.error}`;
    await refresh();
  } catch (err) {
    statusEl.textContent = "Command failed";
  }
}

async function refresh() {
  try {
    const [latest, history, stats, events] = await Promise.all([
      fetch("/api/latest").then((r) => r.json()),
      fetch("/api/history?limit=60").then((r) => r.json()),
      fetch("/api/stats").then((r) => r.json()),
      fetch("/api/events?limit=20").then((r) => r.json()),
    ]);

    if (latest && latest.bus_v !== undefined) {
      document.getElementById("kpiV").textContent = `${latest.bus_v.toFixed(2)} V`;
      document.getElementById("kpiMa").textContent = `${latest.current_ma.toFixed(1)} mA`;
      document.getElementById("kpiW").textContent = `${latest.power_w.toFixed(2)} W`;
      document.getElementById("kpiWh").textContent = `${latest.energy_mwh.toFixed(2)} mWh`;
      document.getElementById("kpiTemp").textContent = `${latest.temp_c.toFixed(1)} °C`;
      document.getElementById("subHum").textContent = `Humidity ${latest.humidity_pct.toFixed(1)} %`;
      document.getElementById("subFault").textContent = `Active: ${latest.fault}`;
      document.getElementById("lastUpdated").textContent = `Last sample: ${latest.ts_utc}`;
      updateBadges(latest);
    }

    document.getElementById("subV").textContent = `Avg ${stats.avg_v.toFixed(2)} V`;
    document.getElementById("subMa").textContent = `Peak ${stats.peak_ma.toFixed(1)} mA`;
    document.getElementById("subW").textContent = `Peak ${stats.peak_w.toFixed(2)} W`;
    document.getElementById("subSamples").textContent = `${stats.samples} samples`;
    document.getElementById("kpiFaults").textContent = `${stats.fault_count}`;

    const powerArr = history.map((d) => d.power_w);
    const currArr = history.map((d) => d.current_ma / 1000.0);
    const voltArr = history.map((d) => d.bus_v);
    const tempArr = history.map((d) => d.temp_c);

    drawDualChart("powerChart", powerArr, currArr, "#38bdf8", "#f59e0b", 0, 24, 0, 2.0);
    drawDualChart("thermalChart", voltArr, tempArr, "#22c55e", "#ef4444", 9, 13, 20, 55);
    renderEvents(events);
  } catch (err) {
    document.getElementById("lastUpdated").textContent = "Disconnected — retrying...";
  }
}

document.getElementById("btnLoadOn").addEventListener("click", () => sendCommand("LOAD_ON"));
document.getElementById("btnLoadOff").addEventListener("click", () => sendCommand("LOAD_OFF"));
document.getElementById("btnReset").addEventListener("click", () => sendCommand("RESET"));
document.getElementById("btnSpike").addEventListener("click", () => sendCommand("INJECT_SPIKE"));

refresh();
setInterval(refresh, 1000);
