/* SPDX-License-Identifier: Apache-2.0 */
const CHANNELS = [
  { label: "Internal vibration", short: "Internal", color: "#219eaa", icon: "mdi:vibrate" },
  { label: "External vibration", short: "External", color: "#7985d8", icon: "mdi:vibrate" },
  { label: "Thrusting", short: "Thrusting", color: "#df943b", icon: "mdi:swap-vertical" },
];
const DEFAULTS = {
  internal: "number.j_paean_channel_1",
  external: "number.j_paean_channel_2",
  thrusting: "number.j_paean_channel_3",
  connect: "button.j_paean_connect",
  disconnect: "button.j_paean_disconnect",
  stop: "button.j_paean_stop_all",
  program: "sensor.j_paean_program",
};
const KEYS = ["internal", "external", "thrusting"];
const clamp = (x) => Math.max(0, Math.min(100, Math.round(Number(x) || 0)));
const activeState = (s) => s === "starting" || s === "running" || s === "stopping";
const usable = (s) => !!s && s.state !== "unavailable" && s.state !== "unknown";
const clock = (s) => {
  const n = Math.max(0, Math.ceil(s));
  return Math.floor(n / 60) + ":" + String(n % 60).padStart(2, "0");
};

class JPaeanControlCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._mode = "manual";
    this._limits = [0, 0, 0];
    this._editing = new Set();
    this._pending = new Map();
    this._serial = 0;
    this._preset = "";
    this._duration = 300;
    this._starting = false;
    this._connectingRequest = false;
    this._disconnectingRequest = false;
    this._stopping = false;
    this._stopRequested = false;
    this._error = "";
    this._render();
  }

  static getStubConfig() {
    return { ...DEFAULTS };
  }

  setConfig(config) {
    this._config = { ...DEFAULTS, ...config };
    for (const key of [...KEYS, "connect", "disconnect", "stop", "program"]) {
      if (typeof this._config[key] !== "string" || !this._config[key].includes(".")) {
        throw new Error("Configure the J-Paean " + key + " entity");
      }
    }
    this._update();
  }

  getCardSize() { return 6; }
  getGridOptions() { return { rows: "auto", columns: 12, min_columns: 9 }; }

  set hass(value) {
    this._hass = value;
    this._update();
  }

  connectedCallback() {
    if (!this._ticker) this._ticker = setInterval(() => this._updateProgress(), 250);
  }
  disconnectedCallback() {
    clearInterval(this._ticker);
    this._ticker = null;
  }

  _render() {
    const root = this.shadowRoot;
    root.innerHTML = `
      <style>
        :host { display:block; color:var(--primary-text-color); --track:var(--divider-color,#d5dbe2); }
        * { box-sizing:border-box; }
        ha-card { overflow:hidden; padding:18px; }
        h2 { margin:0; font-size:20px; font-weight:600; letter-spacing:-.45px; }
        .heading { display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:14px; }
        .status { display:flex; align-items:center; gap:6px; font-size:12px; color:var(--secondary-text-color,#66717e); }
        .status i { display:block; width:8px; height:8px; border-radius:50%; background:var(--secondary-text-color,#88939e); }
        .status.connected i { background:#219eaa; }
        .status.error i { background:var(--error-color,#bd3838); }
        .connection-controls { display:flex; gap:10px; margin-bottom:14px; }
        .connection-controls button { border-radius:10px; padding:10px 12px; flex:1; font-size:14px; font-weight:600; display:flex; align-items:center; justify-content:center; gap:7px; }
        .connect-btn { background:var(--primary-color,#039be5); color:var(--text-primary-color,#fff); }
        .disconnect-btn { border:1px solid var(--divider-color,#d5dbe2); background:transparent; }
        .tabs { display:flex; background:var(--secondary-background-color,#edf0f4); border-radius:12px; padding:3px; gap:3px; }
        button, select, input { font:inherit; }
        button { cursor:pointer; color:var(--primary-text-color); border:0; }
        button:disabled, input:disabled, select:disabled { opacity:.52; cursor:not-allowed; }
        button:focus-visible, input:focus-visible, select:focus-visible { outline:3px solid var(--primary-color,#039be5); outline-offset:3px; }
        .tab { flex:1; border-radius:9px; background:transparent; padding:10px 8px; font-size:14px; font-weight:600; }
        .tab[aria-selected="true"] { background:var(--card-background-color,#fff); box-shadow:0 1px 5px #00000020; }
        .section { display:grid; gap:14px; margin-top:15px; }
        .controls { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); align-items:start; gap:8px; }
        .channel { display:flex; flex-direction:column; align-items:center; gap:9px; min-width:0; }
        .channel .value { font-size:28px; font-weight:600; line-height:1; font-variant-numeric:tabular-nums; }
        .channel .value small { font-size:13px; margin-left:2px; color:var(--secondary-text-color); }
        .channel .current { font-size:11px; color:var(--secondary-text-color); font-variant-numeric:tabular-nums; }
        .channel label { font-size:13px; font-weight:500; text-align:center; min-height:36px; display:flex; align-items:center; line-height:1.2; }
        .channel .scale { height:176px; position:relative; display:flex; align-items:center; justify-content:center; }
        .channel input[type=range] {
          appearance:none; -webkit-appearance:none; writing-mode:vertical-lr; direction:rtl;
          inline-size:176px; block-size:56px; width:56px; height:176px; margin:0; border-radius:17px;
          background:linear-gradient(to top,var(--channel) 0%,var(--channel) var(--fill,0%),var(--track) var(--fill,0%),var(--track) 100%);
          cursor:pointer; touch-action:none;
        }
        .channel input::-webkit-slider-runnable-track { width:100%; height:100%; background:transparent; border:none; }
        .channel input::-webkit-slider-thumb { appearance:none; -webkit-appearance:none; width:46px; height:16px; border-radius:7px; border:1px solid #0002; background:#fff; box-shadow:0 1px 4px #0004; }
        .channel input::-moz-range-track { background:transparent; border:0; }
        .channel input::-moz-range-thumb { width:46px; height:16px; border-radius:7px; border:1px solid #0002; background:#fff; box-shadow:0 1px 4px #0004; }
        .note { color:var(--secondary-text-color,#66717e); font-size:12px; line-height:1.4; margin:0; }
        .panel { border:1px solid var(--divider-color,#d5dbe2); border-radius:13px; padding:12px; display:grid; gap:10px; }
        .fields { display:grid; grid-template-columns:1fr 1fr; gap:10px; }
        .field { display:grid; gap:5px; min-width:0; }
        .field label { font-size:12px; font-weight:600; color:var(--secondary-text-color); }
        select { width:100%; min-width:0; font-size:14px; padding:10px 8px; border-radius:8px; border:1px solid var(--divider-color,#d5dbe2); background:var(--card-background-color,#fff); color:var(--primary-text-color); }
        .graph { width:100%; height:auto; display:block; overflow:visible; }
        .graph text { fill:var(--secondary-text-color,#66717e); font:10px sans-serif; }
        .graph .grid { stroke:var(--divider-color,#d5dbe2); stroke-width:1; stroke-dasharray:3 3; }
        .graph .curve { fill:none; stroke-width:2.5; stroke-linejoin:round; stroke-linecap:round; }
        .graph .playhead { stroke:var(--primary-text-color); stroke-width:1.5; stroke-dasharray:4 2; }
        .legend { display:flex; justify-content:center; flex-wrap:wrap; gap:10px; font-size:11px; color:var(--secondary-text-color); }
        .legend span { display:flex; align-items:center; gap:4px; }
        .legend i { width:10px; height:4px; border-radius:2px; background:var(--channel); }
        .program-head { display:flex; justify-content:space-between; align-items:center; font-size:13px; font-weight:600; }
        .program-head .time { font-variant-numeric:tabular-nums; color:var(--secondary-text-color); }
        .actions { display:flex; gap:10px; margin-top:15px; }
        .action { border-radius:11px; padding:13px 10px; font-size:14px; font-weight:600; display:flex; align-items:center; justify-content:center; gap:8px; flex:1; min-width:0; }
        .primary { background:var(--primary-color,#039be5); color:var(--text-primary-color,#fff); }
        .stop { color:var(--error-color,#b3261e); border:1.5px solid var(--error-color,#b3261e); background:transparent; }
        .error-text { color:var(--error-color,#b3261e); font-size:13px; margin-top:10px; line-height:1.4; overflow-wrap:anywhere; }
        [hidden] { display:none !important; }
        @media (max-width:330px) { ha-card { padding:12px; } .fields { grid-template-columns:1fr; } .channel input[type=range] { width:48px; block-size:48px; } .channel .value { font-size:24px; } }
      </style>
      <ha-card>
        <div class="heading"><h2>J-Paean</h2><div class="status"><i></i><span id="status">Loading</span></div></div>
        <div class="connection-controls">
          <button class="connect-btn" id="connect"><ha-icon icon="mdi:bluetooth-connect"></ha-icon>Connect</button>
          <button class="disconnect-btn" id="disconnect"><ha-icon icon="mdi:bluetooth-off"></ha-icon>Disconnect</button>
        </div>
        <div class="tabs" role="tablist" aria-label="Control mode">
          <button class="tab" id="manualTab" role="tab" aria-selected="true">Manual</button>
          <button class="tab" id="programTab" role="tab" aria-selected="false">Programs</button>
        </div>
        <div class="section">
          <div class="panel" id="programPanel" hidden>
            <div class="fields">
              <div class="field"><label for="preset">Pattern</label><select id="preset"></select></div>
              <div class="field"><label for="duration">Maximum duration</label><select id="duration">
                <option value="15">15 seconds</option><option value="30">30 seconds</option><option value="60">1 minute</option><option value="120">2 minutes</option>
                <option value="300" selected>5 minutes</option><option value="600">10 minutes</option><option value="900">15 minutes</option>
              </select></div>
            </div>
            <div class="program-head"><span>One cycle</span><span class="time" id="remaining"></span></div>
            <svg class="graph" viewBox="0 0 320 112" role="img" aria-label="Relative power pattern over one cycle">
              <line class="grid" x1="29" y1="10" x2="312" y2="10"/>
              <line class="grid" x1="29" y1="50" x2="312" y2="50"/>
              <line class="grid" x1="29" y1="90" x2="312" y2="90"/>
              <text x="0" y="13">100%</text><text x="10" y="93">0%</text>
              <text x="29" y="106">0s</text><text id="cycleEnd" x="312" y="106" text-anchor="end"></text>
              <path class="curve" id="curve0" stroke="${CHANNELS[0].color}"/>
              <path class="curve" id="curve1" stroke="${CHANNELS[1].color}"/>
              <path class="curve" id="curve2" stroke="${CHANNELS[2].color}"/>
              <line class="playhead" id="playhead" y1="10" y2="90" hidden/>
            </svg>
            <div class="legend">${CHANNELS.map(c=>`<span><i style="--channel:${c.color}"></i>${c.short}</span>`).join("")}</div>
            <p class="note">Curves show a percentage of each selected channel limit.</p>
          </div>
          <div class="controls">
            ${CHANNELS.map((c,i)=>`<div class="channel" style="--channel:${c.color}">
              <div class="value"><span id="value${i}">—</span><small>%</small></div>
              <div class="scale"><input type="range" id="slider${i}" min="0" max="100" step="1" value="0" aria-label="${c.label}"></div>
              <label for="slider${i}">${c.label}</label>
              <span class="current" id="current${i}" hidden></span>
            </div>`).join("")}
          </div>
          <p class="note" id="hint">Release a slider to apply its level.</p>
        </div>
        <div class="actions">
          <button id="start" class="action primary" hidden><ha-icon icon="mdi:play"></ha-icon>Start program</button>
          <button id="stop" class="action stop"><ha-icon icon="mdi:stop-circle-outline"></ha-icon>Stop all</button>
        </div>
        <div class="error-text" id="error" role="alert" hidden></div>
      </ha-card>`;
    this.$ = (id) => this.shadowRoot.getElementById(id);
    this.$("manualTab").onclick = () => this._switchMode("manual");
    this.$("programTab").onclick = () => this._switchMode("program");
    this.$("preset").onchange = (e) => { this._preset = e.target.value; this._update(); };
    this.$("duration").onchange = (e) => { this._duration = Number(e.target.value); this._update(); };
    this.$("start").onclick = () => this._start();
    this.$("stop").onclick = () => this._stop();
    this.$("connect").onclick = () => this._connectDevice();
    this.$("disconnect").onclick = () => this._disconnectDevice();
    KEYS.forEach((_, i) => {
      const slider = this.$("slider" + i);
      slider.oninput = () => {
        const n = clamp(slider.value);
        if (this._mode === "program") {
          this._limits[i] = n;
          this._update();
        } else {
          this._editing.add(i);
          this._slider(i, n);
        }
      };
      slider.onchange = () => {
        this._editing.delete(i);
        if (this._mode === "manual") this._manual(i, clamp(slider.value));
      };
      slider.onpointercancel = () => { this._editing.delete(i); this._update(); };
    });
  }

  _state(key) { return this._hass?.states?.[this._config?.[key]]; }
  _connection() {
    const attrs = this._state("program")?.attributes || {};
    return attrs.connection_state || "disconnected";
  }
  _ready() {
    return this._connection() === "connected" &&
      this._state("program")?.attributes?.ready === true &&
      !this._connectingRequest && !this._disconnectingRequest && !this._stopping;
  }
  _buttonReady(key) {
    const state = this._state(key);
    return !!state && state.state !== "unavailable";
  }
  _switchMode(mode) {
    if (!this._ready()) return;
    this._mode = mode;
    this._editing.clear();
    this._update();
  }

  _slider(index, value) {
    const slider = this.$("slider" + index);
    slider.value = String(clamp(value));
    slider.style.setProperty("--fill", clamp(value) + "%");
    slider.setAttribute("aria-valuetext", value === null ? "Unavailable" : clamp(value) + "%");
    this.$("value" + index).textContent = value === null ? "—" : String(clamp(value));
  }

  _update() {
    if (!this._config || !this._hass) return;
    const program = this._state("program");
    const attrs = program?.attributes || {};
    const active = activeState(program?.state);
    const connection = this._connection();
    const connectedReady = this._ready();
    const ready = connectedReady && KEYS.every(key => usable(this._state(key)));
    const levels = KEYS.map(key=>ready && usable(this._state(key)) ? clamp(this._state(key).state) : null);
    if (!connectedReady) {
      this._editing.clear();
      this._pending.clear();
    }
    const allZero = levels.every(n => n === 0);
    const patterns = attrs.presets || {};
    const hasPatterns = Object.keys(patterns).length > 0;
    if (active && !this._wasActive) this._mode = "program";
    this._wasActive = active;
    const inProgram = this._mode === "program";
    const status = this._disconnectingRequest || connection === "disconnecting" ? "Disconnecting" :
      this._connectingRequest || connection === "connecting" ? "Connecting" :
      connection === "stopping" || this._stopping ? "Stopping" :
      connection === "error" ? "Check device" :
      connectedReady && active ? "Program running" :
      connectedReady ? "Connected" : "Disconnected";
    this.$("status").textContent = status;
    this.$("status").parentElement.className = "status" +
      (connection === "error" || program?.state === "error" ? " error" : connectedReady ? " connected" : "");
    this.$("connect").disabled = this._connectingRequest || this._disconnectingRequest ||
      connection !== "disconnected" || !this._buttonReady("connect");
    this.$("disconnect").disabled = this._disconnectingRequest ||
      (!this._connectingRequest && !["connecting","connected","stopping","error"].includes(connection)) ||
      (!this._connectingRequest && !this._buttonReady("disconnect"));
    this.$("manualTab").disabled = !connectedReady;
    this.$("programTab").disabled = !connectedReady;
    this.$("manualTab").setAttribute("aria-selected", String(!inProgram));
    this.$("programTab").setAttribute("aria-selected", String(inProgram));
    this.$("programPanel").hidden = !inProgram;
    this.$("start").hidden = !inProgram;
    this.$("stop").disabled = !connectedReady || !this._buttonReady("stop");
    const locked = !connectedReady || active || this._starting || this._stopping;
    const choice = this.$("preset");
    const signature = JSON.stringify(Object.keys(patterns));
    if (signature !== this._patternSignature) {
      choice.replaceChildren();
      for (const [key, pattern] of Object.entries(patterns)) {
        const option = document.createElement("option");
        option.value = key;
        option.textContent = pattern.name;
        choice.append(option);
      }
      this._patternSignature = signature;
    }
    if (!(this._preset in patterns)) this._preset = Object.keys(patterns)[0] || "";
    const displayedPreset = active && attrs.preset ? attrs.preset : this._preset;
    choice.value = displayedPreset;
    choice.disabled = locked || !hasPatterns;
    this.$("duration").value = String(active && attrs.duration_seconds ? attrs.duration_seconds : this._duration);
    this.$("duration").disabled = locked;
    KEYS.forEach((_, i) => {
      const slider = this.$("slider"+i);
      slider.setAttribute("aria-label", CHANNELS[i].label + (inProgram ? " limit" : " level"));
      slider.disabled = inProgram ? locked || !hasPatterns : locked || !ready;
      if (inProgram) this._slider(i, active ? (attrs.limits?.[i] ?? 0) : this._limits[i]);
      else if (!this._editing.has(i) && !this._pending.has(i)) this._slider(i, levels[i]);
      this.$("current"+i).hidden = !(inProgram && active);
      this.$("current"+i).textContent = levels[i] === null ? "Now —" : "Now " + levels[i] + "%";
    });
    this.$("start").disabled = locked || !ready || !allZero || !hasPatterns ||
      !this._limits.some(n => n > 0) || this._pending.size > 0;
    this.$("start").textContent = this._starting ? "Starting…" : active ? "Program active" : "Start program";
    if (inProgram) {
      this.$("hint").textContent = active ? "Program limits are locked while running." :
        !allZero ? "Return manual levels to zero or press Stop all before starting." :
        "Set each channel's maximum level, then press Start program.";
      this._draw(patterns[displayedPreset]);
    } else {
      this.$("hint").textContent = active ? "Press Stop all before manual control." : "Release a slider to apply its level.";
    }
    if (!connectedReady) {
      this.$("hint").textContent = connection === "connecting" || this._connectingRequest ?
        "Connecting. Disconnect cancels the request." : connection === "disconnecting" || this._disconnectingRequest ?
        "Closing Bluetooth connection." : connection === "stopping" || this._stopping ?
        "Stopping output; the connection remains open." : connection === "error" ?
        "Use Disconnect and check the device physically." : "Press Connect to enable controls.";
    }
    const error = this._error || attrs.error || (!hasPatterns && inProgram ? "Program sensor missing; check the card configuration." : "");
    this.$("error").hidden = !error;
    this.$("error").textContent = error;
    this._updateProgress();
  }

  _draw(pattern) {
    if (!pattern?.cycle_seconds || !Array.isArray(pattern.frames)) {
      CHANNELS.forEach((_, i) => this.$("curve"+i).removeAttribute("d"));
      this.$("cycleEnd").textContent = "";
      return;
    }
    const duration = Number(pattern.cycle_seconds);
    if (!(duration > 0)) return;
    CHANNELS.forEach((_, i) => {
      const path = pattern.frames.map((r,j) => {
        const x = 29 + 283 * Math.max(0, Math.min(1, Number(r[0]) / duration));
        const y = 90 - 0.8 * clamp(r[i+1]);
        return (j ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1);
      }).join(" ");
      this.$("curve"+i).setAttribute("d", path);
    });
    this.$("cycleEnd").textContent = duration + "s";
  }

  _updateProgress() {
    if (!this._config || !this._hass) return;
    const program = this._state("program");
    const attrs = program?.attributes || {};
    const playhead = this.$("playhead");
    if (program?.state === "running" && attrs.started_at && attrs.ends_at) {
      const now = Date.now() / 1000;
      this.$("remaining").textContent = clock(attrs.ends_at - now) + " remaining";
      const seconds = attrs.presets?.[attrs.preset]?.cycle_seconds;
      if (seconds > 0) {
        const phase = Math.max(0, now - attrs.started_at) % seconds;
        const x = 29 + 283 * phase / seconds;
        playhead.setAttribute("x1", x);
        playhead.setAttribute("x2", x);
        playhead.removeAttribute("hidden");
      }
    } else {
      this.$("remaining").textContent = program?.state === "starting" ? "Connecting…" : "";
      playhead.setAttribute("hidden", "");
    }
  }

  async _manual(index, value) {
    if (!this._config || !this._ready() || this._starting || activeState(this._state("program")?.state)) {
      this._update(); return;
    }
    const token = ++this._serial;
    this._pending.set(index, token);
    this._error = "";
    try {
      await this._hass.callService("number", "set_value", {
        entity_id: this._config[KEYS[index]], value,
      });
    } catch (err) {
      if (this._pending.get(index) === token) this._error = err?.message || "Command failed";
    } finally {
      if (this._pending.get(index) === token) this._pending.delete(index);
      this._update();
    }
  }

  async _start() {
    if (this.$("start").disabled || !this._ready() || this._starting) return;
    this._starting = true;
    this._stopRequested = false;
    this._error = "";
    this._update();
    try {
      await this._hass.callService("j_paean", "start_program", {
        preset: this._preset, duration_seconds: this._duration,
        internal_limit: this._limits[0], external_limit: this._limits[1], thrusting_limit: this._limits[2],
      }, { entity_id: this._config.program });
      // Stop may have been pressed while the start request was being accepted.
      if (this._stopRequested && this._ready() && !this._disconnectingRequest) await this._pressStop();
    } catch (err) {
      this._error = err?.message || "Program could not start";
    } finally {
      this._starting = false;
      this._update();
    }
  }

  async _connectDevice() {
    if (!this._config || !this._hass || this.$("connect").disabled) return;
    this._connectingRequest = true;
    this._error = "";
    this._update();
    try {
      await this._hass.callService("button", "press", { entity_id: this._config.connect });
    } catch (err) {
      if (!this._disconnectingRequest) this._error = err?.message || "Connect failed";
    } finally {
      this._connectingRequest = false;
      this._update();
    }
  }

  async _disconnectDevice() {
    if (!this._config || !this._hass || this.$("disconnect").disabled) return;
    this._disconnectingRequest = true;
    this._stopRequested = true;
    this._error = "";
    this._editing.clear();
    this._pending.clear();
    this._update();
    try {
      await this._hass.callService("button", "press", { entity_id: this._config.disconnect });
    } catch (err) {
      this._error = err?.message || "Disconnect failed; check the device physically";
    } finally {
      this._disconnectingRequest = false;
      this._update();
    }
  }

  _pressStop() {
    return this._hass.callService("button", "press", { entity_id: this._config.stop });
  }

  async _stop() {
    if (this._stopping || !this._config || !this._hass || !this._ready()) return;
    this._stopRequested = true;
    this._stopping = true;
    this._error = "";
    this._editing.clear();
    this._pending.clear();
    this._update();
    try {
      await this._pressStop();
    } catch (err) {
      this._error = err?.message || "Stop failed; switch off physically if needed";
    } finally {
      this._stopping = false;
      this._update();
    }
  }
}

if (!customElements.get("j-paean-control-card")) {
  customElements.define("j-paean-control-card", JPaeanControlCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "j-paean-control-card",
    name: "J-Paean Control",
    description: "Manual vertical controls and time-limited preset patterns.",
  });
}
