/* NeuroArm 4-DOF Beast Dashboard frontend */
(() => {
  const state = {
    servos: [],
    modes: [],
    pose: [90, 90, 90, 180],
    connected: false,
    transport: "sim",
    lastLogId: 0,
    channelsPreview: [],
    motion: null,
    mappings: [],
    dataset: null,
    player: { state: "stopped", t: 0, duration: 0, speed: 1, loop: true },
    draggingSlider: -1,
    scrubbing: false,
  };

  const $ = (id) => document.getElementById(id);

  async function api(path, opts = {}) {
    const init = { ...opts };
    if (init.json !== undefined) {
      init.method = init.method || "POST";
      init.headers = { "Content-Type": "application/json", ...(init.headers || {}) };
      init.body = JSON.stringify(init.json);
      delete init.json;
    }
    const res = await fetch(path, init);
    return res.json();
  }

  function appendLog(entry) {
    const view = $("logView");
    const div = document.createElement("div");
    div.className = `log-line ${entry.level || "info"}`;
    div.textContent = `[${entry.ts}] ${entry.text}`;
    view.appendChild(div);
    while (view.children.length > 200) view.removeChild(view.firstChild);
    view.scrollTop = view.scrollHeight;
  }

  // --------------------------------------------------------- Motor Deck UI
  function buildServoCards() {
    const wrap = $("servoCards");
    wrap.innerHTML = "";
    state.servos.forEach((s, idx) => {
      const card = document.createElement("div");
      card.className = "servo-card";
      card.style.borderLeftColor = s.color;
      card.innerHTML = `
        <div class="servo-top">
          <div>
            <span class="servo-title" style="color:${s.color}">${s.name}</span>
            <span class="servo-pin">${s.pin} &bull; [${s.min}&deg;..${s.max}&deg;]</span>
          </div>
          <span class="servo-readout" id="sRead${idx}">${s.home}&deg;</span>
        </div>
        <div class="servo-controls">
          <input id="sRange${idx}" type="range" min="${s.min}" max="${s.max}" value="${s.home}" style="accent-color:${s.color}">
          <input id="sNum${idx}" type="number" min="${s.min}" max="${s.max}" value="${s.home}">
        </div>
      `;
      wrap.appendChild(card);

      const range = card.querySelector(`#sRange${idx}`);
      const num = card.querySelector(`#sNum${idx}`);
      let timer = null;

      const sendAngle = (val) => {
        const clamped = Math.max(s.min, Math.min(s.max, Math.round(Number(val) || s.home)));
        state.pose[idx] = clamped;
        range.value = clamped;
        num.value = clamped;
        $(`sRead${idx}`).textContent = `${clamped}\u00B0`;
        drawArm();
        clearTimeout(timer);
        timer = setTimeout(() => {
          api("/api/servo", {
            json: { servo: idx, angle: clamped, speed: Number($("manualSpeed").value) },
          });
        }, 25);
      };

      range.addEventListener("pointerdown", () => { state.draggingSlider = idx; });
      window.addEventListener("pointerup", () => { state.draggingSlider = -1; });
      range.addEventListener("input", (e) => sendAngle(e.target.value));
      num.addEventListener("change", (e) => sendAngle(e.target.value));
    });
  }

  function syncServoReadouts() {
    state.servos.forEach((s, idx) => {
      if (state.draggingSlider === idx) return;
      const v = Math.round(state.pose[idx] ?? s.home);
      const r = $(`sRange${idx}`);
      const n = $(`sNum${idx}`);
      const rd = $(`sRead${idx}`);
      if (r) r.value = v;
      if (n && document.activeElement !== n) n.value = v;
      if (rd) rd.textContent = `${v}\u00B0`;
    });
  }

  // --------------------------------------------------------- Ports & Link
  async function refreshPorts() {
    const data = await api("/api/ports");
    const sel = $("portSelect");
    const prev = sel.value;
    sel.innerHTML = "";
    (data.ports || []).forEach((p) => {
      const opt = document.createElement("option");
      opt.value = p.device;
      const badge = p.stm32 ? "[STM32 USB] " : p.bluetooth ? "[ESP32 BT] " : p.kind === "wifi" ? "[ESP32 Wi-Fi] " : "";
      opt.textContent = `${badge}${p.device} - ${p.description}`;
      sel.appendChild(opt);
    });
    if (data.current) sel.value = data.current;
    else if (prev) sel.value = prev;
  }

  function updateLinkBadge(link) {
    state.connected = link.connected;
    state.transport = link.transport || "sim";
    const pill = $("connPill");
    if (!link.connected) {
      pill.className = "pill sim";
      pill.textContent = "SIMULATION";
      $("btnConnect").textContent = "Connect";
    } else if (link.transport === "wifi") {
      pill.className = "pill wifi";
      pill.textContent = `WIFI ${link.port.replace("tcp://", "")}`;
      $("btnConnect").textContent = "Disconnect";
    } else {
      pill.className = "pill serial";
      pill.textContent = `LIVE ${link.port}`;
      $("btnConnect").textContent = "Disconnect";
    }
    $("statTx").textContent = link.tx;
    $("statOk").textContent = link.ok;
    $("statErr").textContent = link.err;
  }

  // --------------------------------------------------------- Signal Mapper
  function renderMapper() {
    const body = $("mapBody");
    body.innerHTML = "";
    if (!state.dataset) return;
    const chans = state.dataset.channels || [];

    state.servos.forEach((s, j) => {
      const m = state.mappings[j] || { channel: 0, mode: "raw", min: s.min, max: s.max, invert: false, binary: false };
      const tr = document.createElement("tr");
      const chOpts = chans.map((c, i) => `<option value="${i}" ${i === m.channel ? "selected" : ""}>${i}: ${c}</option>`).join("");
      const modeOpts = state.modes.map((md) => `<option value="${md}" ${md === m.mode ? "selected" : ""}>${md}</option>`).join("");
      tr.innerHTML = `
        <td style="color:${s.color};font-weight:700">${s.name}</td>
        <td><select data-k="channel" data-j="${j}">${chOpts}</select></td>
        <td><select data-k="mode" data-j="${j}">${modeOpts}</select></td>
        <td><input type="number" data-k="min" data-j="${j}" min="${s.min}" max="${s.max}" value="${m.min}"></td>
        <td><input type="number" data-k="max" data-j="${j}" min="${s.min}" max="${s.max}" value="${m.max}"></td>
        <td><input type="checkbox" data-k="invert" data-j="${j}" ${m.invert ? "checked" : ""}></td>
        <td><input type="checkbox" data-k="binary" data-j="${j}" ${m.binary ? "checked" : ""}></td>
      `;
      body.appendChild(tr);
    });
  }

  function collectMappings() {
    const out = state.servos.map((s, j) => ({
      channel: 0, mode: "raw", min: s.min, max: s.max, invert: false, binary: false, ...(state.mappings[j] || {}),
    }));
    $("mapBody").querySelectorAll("[data-j]").forEach((el) => {
      const j = Number(el.dataset.j);
      const k = el.dataset.k;
      if (el.type === "checkbox") out[j][k] = el.checked;
      else if (k === "channel" || k === "min" || k === "max") out[j][k] = Number(el.value);
      else out[j][k] = el.value;
    });
    return out;
  }

  function applyDatasetPayload(res) {
    if (!res || !res.ok) {
      alert((res && res.error) || "Failed to extract file");
      return;
    }
    state.dataset = res.dataset;
    if (res.channels_preview) state.channelsPreview = res.channels_preview;
    state.mappings = res.mappings || [];
    state.motion = res.motion || null;
    if (res.player) state.player = res.player;

    $("inpFs").value = res.dataset.fs || 250;
    if (res.smoothing !== undefined) {
      $("inpSmooth").value = res.smoothing;
      $("smoothVal").textContent = Number(res.smoothing).toFixed(2);
    }

    const d = res.dataset;
    $("datasetMeta").innerHTML =
      `Loaded <b>${d.name}</b> &bull; Type: <b>${d.kind.toUpperCase()}</b> &bull; ` +
      `Channels: <b>${d.n_channels}</b> &bull; Samples: <b>${d.samples.toLocaleString()}</b> &bull; ` +
      `Rate: <b>${d.fs} Hz</b> &bull; Duration: <b>${d.duration}s</b>`;

    renderMapper();
    drawRawScope();
    drawMotionScope();
  }

  async function uploadFile(file) {
    if (!file) return;
    $("datasetMeta").innerHTML = `Extracting <b>${file.name}</b> (${(file.size / 1024).toFixed(1)} KB)...`;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("autoplay", $("chkAutoplay").checked ? "true" : "false");
    const res = await api("/api/upload", { method: "POST", body: fd });
    applyDatasetPayload(res);
  }

  // --------------------------------------------------------- Canvas Visuals
  function drawArm() {
    const cv = $("armCanvas");
    const ctx = cv.getContext("2d");
    const W = cv.width, H = cv.height;
    ctx.clearRect(0, 0, W, H);

    // Subtle grid
    ctx.strokeStyle = "#13203a";
    ctx.lineWidth = 1;
    for (let x = 0; x < W; x += 35) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
    for (let y = 0; y < H; y += 35) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }

    const [baseDeg, shDeg, elDeg, clawDeg] = state.pose;

    // 1) Left side: Top-down Base Rotation Radar
    const cx = 115, cy = 145, r = 68;
    ctx.strokeStyle = "#243b66";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(cx, cy, r, Math.PI, 0, false);
    ctx.stroke();

    const baseRad = Math.PI - (baseDeg * Math.PI) / 180;
    const bx = cx + r * Math.cos(baseRad);
    const by = cy - r * Math.sin(baseRad);

    ctx.strokeStyle = "#00e5ff";
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(bx, by);
    ctx.stroke();

    ctx.fillStyle = "#00e5ff";
    ctx.beginPath();
    ctx.arc(bx, by, 6, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = "#8ca2c4";
    ctx.font = "11px Segoe UI, sans-serif";
    ctx.fillText(`BASE TOP-VIEW (${Math.round(baseDeg)}\u00B0)`, cx - 60, cy + 32);

    // 2) Right side: Side-view 2-link kinematic arm + animated gripper
    const ox = 345, oy = 225;
    const L1 = 82, L2 = 72;

    // Pedestal
    ctx.fillStyle = "#1d2d4e";
    ctx.fillRect(ox - 34, oy, 68, 16);
    ctx.strokeStyle = "#00e5ff";
    ctx.strokeRect(ox - 34, oy, 68, 16);

    // Shoulder angle: 90 deg = straight up
    const a1 = ((180 - shDeg) * Math.PI) / 180;
    const j1x = ox + L1 * Math.cos(a1);
    const j1y = oy - L1 * Math.sin(a1);

    // Elbow relative bend
    const a2 = a1 - ((elDeg - 90) * Math.PI) / 180;
    const j2x = j1x + L2 * Math.cos(a2);
    const j2y = j1y - L2 * Math.sin(a2);

    // Upper arm (Shoulder)
    ctx.strokeStyle = "#ff2bd6";
    ctx.lineWidth = 7;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(ox, oy);
    ctx.lineTo(j1x, j1y);
    ctx.stroke();

    // Forearm (Elbow)
    ctx.strokeStyle = "#ffd400";
    ctx.lineWidth = 6;
    ctx.beginPath();
    ctx.moveTo(j1x, j1y);
    ctx.lineTo(j2x, j2y);
    ctx.stroke();

    // Claw jaws (0 = closed, 180 = wide open)
    const spread = 0.08 + (clawDeg / 180) * 0.62;
    const jawLen = 26;
    ctx.strokeStyle = "#39ff88";
    ctx.lineWidth = 4;
    [a2 + spread, a2 - spread].forEach((ang) => {
      ctx.beginPath();
      ctx.moveTo(j2x, j2y);
      ctx.lineTo(j2x + jawLen * Math.cos(ang), j2y - jawLen * Math.sin(ang));
      ctx.stroke();
    });

    // Joints
    [[ox, oy, "#00e5ff"], [j1x, j1y, "#ff2bd6"], [j2x, j2y, "#ffd400"]].forEach(([x, y, col]) => {
      ctx.fillStyle = col;
      ctx.beginPath();
      ctx.arc(x, y, 6, 0, Math.PI * 2);
      ctx.fill();
    });

    ctx.fillStyle = "#8ca2c4";
    ctx.fillText(
      `SIDE KINEMATICS  |  S:${Math.round(shDeg)}\u00B0  E:${Math.round(elDeg)}\u00B0  CLAW:${Math.round(clawDeg)}\u00B0`,
      235,
      24
    );
  }

  function drawPlayhead(ctx, W, H) {
    const dur = state.player.duration || (state.motion && state.motion.duration) || 0;
    if (dur <= 0) return;
    const x = Math.max(0, Math.min(W, (state.player.t / dur) * W));
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, H);
    ctx.stroke();
  }

  function drawRawScope() {
    const cv = $("rawCanvas");
    const ctx = cv.getContext("2d");
    const W = cv.width, H = cv.height;
    ctx.clearRect(0, 0, W, H);
    const chans = state.channelsPreview.slice(0, 6);
    if (!chans.length) return;

    const palette = ["#00e5ff", "#ff2bd6", "#ffd400", "#39ff88", "#9d7bff", "#ff8a3d"];
    const bandH = H / chans.length;
    chans.forEach((ch, idx) => {
      const vals = ch.values || [];
      if (vals.length < 2) return;
      const span = (ch.max - ch.min) || 1;
      const yTop = idx * bandH + 4;
      const yBot = (idx + 1) * bandH - 4;
      ctx.strokeStyle = palette[idx % palette.length];
      ctx.lineWidth = 1.3;
      ctx.beginPath();
      for (let i = 0; i < vals.length; i++) {
        const x = (i / (vals.length - 1)) * W;
        const norm = (vals[i] - ch.min) / span;
        const y = yBot - norm * (yBot - yTop);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.stroke();
      ctx.fillStyle = palette[idx % palette.length];
      ctx.font = "10px Consolas, monospace";
      ctx.fillText(ch.name, 6, yTop + 10);
    });
    drawPlayhead(ctx, W, H);
  }

  function drawMotionScope() {
    const cv = $("motionCanvas");
    const ctx = cv.getContext("2d");
    const W = cv.width, H = cv.height;
    ctx.clearRect(0, 0, W, H);
    if (!state.motion || !state.motion.angles) return;

    state.motion.angles.forEach((curve, j) => {
      if (!curve || curve.length < 2) return;
      ctx.strokeStyle = state.servos[j] ? state.servos[j].color : "#fff";
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      for (let i = 0; i < curve.length; i++) {
        const x = (i / (curve.length - 1)) * W;
        const y = H - 6 - (curve[i] / 180) * (H - 12);
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.stroke();
    });
    drawPlayhead(ctx, W, H);
  }

  // --------------------------------------------------------- Polling & Events
  async function pollStatus() {
    try {
      const s = await api(`/api/status?since=${state.lastLogId}`);
      updateLinkBadge(s.link);
      if (Array.isArray(s.pose)) {
        state.pose = s.pose;
        syncServoReadouts();
        drawArm();
      }
      if (s.player) {
        state.player = s.player;
        const dur = s.player.duration || 0;
        if (!state.scrubbing && dur > 0) {
          $("scrubber").max = dur;
          $("scrubber").value = s.player.t;
        }
        $("timeLabel").textContent = `${(s.player.t || 0).toFixed(1)}s / ${dur.toFixed(1)}s`;
        drawRawScope();
        drawMotionScope();
      }
      (s.logs || []).forEach((e) => {
        state.lastLogId = Math.max(state.lastLogId, e.id);
        appendLog(e);
      });
    } catch (_) {
      /* server restarting */
    }
  }

  async function init() {
    const cfg = await api("/api/config");
    state.servos = cfg.servos;
    state.modes = cfg.modes;
    state.pose = [...cfg.home];
    $("manualSpeed").value = cfg.manual_speed;
    $("manualSpeedVal").textContent = `${cfg.manual_speed} \u00B0/s`;

    buildServoCards();
    drawArm();
    await refreshPorts();

    $("btnRefreshPorts").addEventListener("click", refreshPorts);
    $("btnConnect").addEventListener("click", async () => {
      if (state.connected) {
        const r = await api("/api/disconnect", { method: "POST" });
        updateLinkBadge(r.link);
      } else {
        const custom = $("customTarget").value.trim();
        const target = custom || $("portSelect").value;
        const r = await api("/api/connect", { json: { port: target } });
        updateLinkBadge(r.link);
      }
    });

    $("btnEStop").addEventListener("click", () => api("/api/action", { json: { action: "stop" } }));

    document.querySelectorAll("[data-action]").forEach((btn) => {
      btn.addEventListener("click", () => api("/api/action", { json: { action: btn.dataset.action } }));
    });

    $("manualSpeed").addEventListener("input", (e) => {
      $("manualSpeedVal").textContent = `${e.target.value} \u00B0/s`;
    });

    // Dropzone & automatic file upload
    const dz = $("dropZone");
    const fi = $("fileInput");
    dz.addEventListener("click", () => fi.click());
    fi.addEventListener("change", () => {
      if (fi.files && fi.files[0]) uploadFile(fi.files[0]);
      fi.value = "";
    });
    ["dragenter", "dragover"].forEach((ev) =>
      dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("drag"); })
    );
    ["dragleave", "drop"].forEach((ev) =>
      dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("drag"); })
    );
    dz.addEventListener("drop", (e) => {
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]) {
        uploadFile(e.dataTransfer.files[0]);
      }
    });

    // 1-click built-in samples
    document.querySelectorAll("[data-sample]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        $("datasetMeta").innerHTML = `Generating &amp; extracting <b>${btn.textContent}</b>...`;
        const res = await api("/api/sample", {
          json: { kind: btn.dataset.sample, autoplay: $("chkAutoplay").checked },
        });
        applyDatasetPayload(res);
      });
    });

    // Transport controls
    $("btnPlay").addEventListener("click", () => api("/api/player", { json: { cmd: "play" } }));
    $("btnPause").addEventListener("click", () => api("/api/player", { json: { cmd: "pause" } }));
    $("btnStop").addEventListener("click", () => api("/api/player", { json: { cmd: "stop" } }));
    $("playSpeed").addEventListener("change", (e) =>
      api("/api/player", { json: { cmd: "config", speed: Number(e.target.value) } })
    );
    $("chkLoop").addEventListener("change", (e) =>
      api("/api/player", { json: { cmd: "config", loop: e.target.checked } })
    );
    $("scrubber").addEventListener("pointerdown", () => { state.scrubbing = true; });
    window.addEventListener("pointerup", () => { state.scrubbing = false; });
    $("scrubber").addEventListener("input", (e) =>
      api("/api/player", { json: { cmd: "seek", t: Number(e.target.value) } })
    );

    // Remap controls
    $("inpSmooth").addEventListener("input", (e) => {
      $("smoothVal").textContent = Number(e.target.value).toFixed(2);
    });
    $("btnRemap").addEventListener("click", async () => {
      const res = await api("/api/remap", {
        json: {
          mappings: collectMappings(),
          smoothing: Number($("inpSmooth").value),
          fs: Number($("inpFs").value),
        },
      });
      applyDatasetPayload(res);
    });

    // Raw console
    $("rawForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const inp = $("rawInput");
      if (!inp.value.trim()) return;
      await api("/api/raw", { json: { cmd: inp.value.trim() } });
      inp.value = "";
    });

    setInterval(pollStatus, 180);
    pollStatus();
  }

  window.addEventListener("DOMContentLoaded", init);
})();
