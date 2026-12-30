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

const quarter = n => Math.round(n*4)/4;
const curvePath = (pattern,index,height=80) => pattern.frames.map((row,j)=>
  (j?"L":"M")+(29+283*row[0]/pattern.cycle_seconds).toFixed(2)+" "+(10+height-height*row[index+1]/100).toFixed(2)).join(" ");
function validateDefinition(p) {
  const validNumber=(n,min,max,step=1)=>typeof n==="number"&&Number.isFinite(n)&&n>=min&&n<=max&&Math.round(n/step)*step===n;
  if (!p || typeof p!=="object" || Object.keys(p).sort().join(",")!=="cycle_seconds,frames,name" ||
      typeof p.name!=="string" || p.name.trim().length<1 || [...p.name.trim()].length>60 || /[\x00-\x1f\x7f]/.test(p.name) ||
      !validNumber(p.cycle_seconds,1,120,.25) || !Array.isArray(p.frames) || p.frames.length<2 || p.frames.length>49)
    throw new Error("Invalid program name, duration or points.");
  const frames=p.frames.map((r,i)=>{
    if (!Array.isArray(r)||r.length!==4||!validNumber(r[0],0,p.cycle_seconds,.25)||
        !r.slice(1).every(n=>validNumber(n,0,100))||(i>0&&r[0]<=p.frames[i-1][0]))
      throw new Error("Points must use increasing quarter-second times and integer levels from 0 to 100.");
    return [...r];
  });
  if (frames[0][0]!==0||frames.at(-1)[0]!==p.cycle_seconds||frames[0].slice(1).some((n,i)=>n!==frames.at(-1)[i+1]))
    throw new Error("Start and end points must match and span the whole cycle.");
  return {name:p.name.trim(),cycle_seconds:p.cycle_seconds,frames};
}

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
    this._editorOpen = false;
    this._libraryBusy = false;
    this._libraryMessage = "";
    this._previewStart = null;
    this._draft = null;
    this._dragPointer = null;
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
        .brand { display:flex;align-items:center;gap:9px; }
        .brand img { width:30px;height:30px;border-radius:8px; }
        .idle-countdown { margin:-5px 0 12px; text-align:right; font-variant-numeric:tabular-nums; }
        .progress { width:100%;height:6px;accent-color:var(--primary-color,#039be5); }
        .library-toggle { background:transparent; border:1px solid var(--divider-color,#d5dbe2); border-radius:10px; padding:10px; width:100%; margin-top:12px; display:flex; justify-content:center; align-items:center; gap:8px; font-weight:600; }
        .editor { margin-top:12px; }
        .editor-actions { display:flex; gap:8px; flex-wrap:wrap; }
        .secondary { flex:1; padding:9px 8px; border-radius:8px; border:1px solid var(--divider-color,#d5dbe2); background:var(--card-background-color,#fff); font-size:13px; }
        .compact { flex:none; }
        .editor input:not([type=file]), .editor textarea { min-width:0; width:100%; color:var(--primary-text-color); border:1px solid var(--divider-color,#d5dbe2); background:var(--card-background-color,#fff); border-radius:8px; padding:8px; font:inherit; }
        .editor .field { font-size:12px; color:var(--secondary-text-color); font-weight:600; }
        .point-fields { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:6px; }
        .point-label { color:var(--channel); }
        .edit-graph { touch-action:none; }
        .transfer { display:grid;gap:10px;margin-top:10px; }
        .editor-status:not(:empty) { margin-top:8px; }
        details summary { cursor:pointer; font-weight:600; font-size:13px; }
        @media (max-width:400px) { .point-fields { grid-template-columns:repeat(2,minmax(0,1fr)); } }
        .error-text { color:var(--error-color,#b3261e); font-size:13px; margin-top:10px; line-height:1.4; overflow-wrap:anywhere; }
        [hidden] { display:none !important; }
        @media (max-width:330px) { ha-card { padding:12px; } .fields { grid-template-columns:1fr; } .channel input[type=range] { width:48px; block-size:48px; } .channel .value { font-size:24px; } }
      </style>
      <ha-card>
        <div class="heading"><div class="brand"><img src="/j_paean/icon.png?v=0.5.0" alt=""><h2>J-Paean</h2></div><div class="status"><i></i><span id="status">Loading</span></div></div>
        <div class="connection-controls">
          <button class="connect-btn" id="connect"><ha-icon icon="mdi:bluetooth-connect"></ha-icon>Connect</button>
          <button class="disconnect-btn" id="disconnect"><ha-icon icon="mdi:bluetooth-off"></ha-icon>Disconnect</button>
        </div>
        <p id="idleCountdown" class="note idle-countdown" hidden></p>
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
            <progress class="progress" id="runProgress" max="100" value="0" aria-label="Program progress" hidden></progress>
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
        <button class="library-toggle" id="libraryToggle"><ha-icon icon="mdi:playlist-edit"></ha-icon> Manage programs</button>
        <div class="panel editor" id="libraryPanel" hidden>
          <div class="program-head"><span>Program library</span><span class="note">Offline editor</span></div>
          <label class="field">Saved and built-in programs<select id="libraryChoice"></select></label>
          <div class="editor-actions">
            <button id="newPattern" class="secondary">New</button><button id="openPattern" class="secondary">Edit saved</button><button id="copyPattern" class="secondary">Duplicate</button>
          </div>
          <div class="fields">
            <label class="field">Program name<input id="draftName" type="text" maxlength="60" autocomplete="off"></label>
            <label class="field">Cycle duration (s)<input id="draftCycle" type="number" min="1" max="120" step=".25"></label>
          </div>
          <div class="program-head"><span>Intensity timeline</span><button class="secondary compact" id="previewDraft">Preview cycle</button></div>
          <svg class="graph edit-graph" id="editGraph" viewBox="0 0 320 196" role="img" aria-label="Editable intensity timeline. Use point controls below for keyboard editing.">
            <line class="grid" x1="29" y1="10" x2="312" y2="10"/>
            <line class="grid" x1="29" y1="90" x2="312" y2="90"/>
            <line class="grid" x1="29" y1="170" x2="312" y2="170"/>
            <text x="0" y="13">100%</text><text x="5" y="93">50%</text><text x="10" y="173">0%</text><text x="29" y="188">0s</text><text id="editEnd" x="312" y="188" text-anchor="end"></text>
            ${CHANNELS.map((c,i)=>`<path class="curve" id="editCurve${i}" stroke="${c.color}"/>`).join("")}
            <g id="editMarkers"></g>
            <line id="previewCursor" class="playhead" y1="10" y2="170" hidden/>
          </svg>
          <div class="legend">${CHANNELS.map(c=>`<span><i style="--channel:${c.color}"></i>${c.short}</span>`).join("")}</div>
          <p class="note">Drag points on the selected curve or edit their values below. The three curves share time points; start and end levels match for smooth loops. Preview never sends commands.</p>
          <div class="fields">
            <label class="field">Curve to drag<select id="draftChannel">${CHANNELS.map((c,i)=>`<option value="${i}">${c.label}</option>`).join("")}</select></label>
            <label class="field">Time point<select id="pointChoice"></select></label>
          </div>
          <div class="point-fields">
            <label class="field">Time (s)<input id="pointTime" type="number" min="0" max="120" step=".25"></label>
            ${CHANNELS.map((c,i)=>`<label class="field" style="--channel:${c.color}"><span class="point-label">${c.short} %</span><input id="pointLevel${i}" type="number" min="0" max="100" step="1"></label>`).join("")}
          </div>
          <div class="editor-actions"><button id="addPoint" class="secondary">Add time point</button><button id="removePoint" class="secondary">Remove point</button></div>
          <div class="editor-actions"><button class="action primary" id="draftSave">Save program</button><button class="action stop" id="draftDelete">Delete saved</button></div>
          <details>
            <summary>Import / export</summary>
            <div class="transfer">
              <label class="field">Program JSON<textarea id="programJson" rows="5" spellcheck="false" placeholder="Paste an exported program"></textarea></label>
              <label class="field">Or choose a JSON file<input type="file" id="importFile" accept=".json,application/json"></label>
              <div class="editor-actions"><button id="importPattern" class="secondary">Import draft</button><button id="exportPattern" class="secondary">Export JSON</button><button id="downloadPattern" class="secondary">Download</button></div>
              <p class="note">Imports become new drafts; nothing runs or overwrites a saved program until you save.</p>
            </div>
          </details>
        </div>
        <div id="editorStatus" class="note editor-status" role="status"></div>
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
    this.$("libraryToggle").onclick=()=>this._toggleEditor();
    this.$("libraryChoice").onchange=()=>this._update();
    this.$("newPattern").onclick=()=>this._newDraft();
    this.$("openPattern").onclick=()=>this._openDraft(false);
    this.$("copyPattern").onclick=()=>this._openDraft(true);
    this.$("draftCycle").onchange=()=>this._changeCycle();
    this.$("draftChannel").onchange=e=>{this._draftChannel=Number(e.target.value);this._renderDraft();};
    this.$("pointChoice").onchange=e=>{this._draftPoint=Number(e.target.value);this._renderDraft();};
    this.$("pointTime").onchange=()=>this._changePoint();
    CHANNELS.forEach((_,i)=>this.$("pointLevel"+i).onchange=()=>this._changePoint());
    this.$("addPoint").onclick=()=>this._addPoint();
    this.$("removePoint").onclick=()=>this._removePoint();
    this.$("editGraph").onpointerdown=e=>this._dragStart(e);
    this.$("editGraph").onpointermove=e=>this._dragMove(e);
    this.$("editGraph").onpointerup=this.$("editGraph").onpointercancel=this.$("editGraph").onlostpointercapture=()=>{this._dragPointer=null;};
    this.$("previewDraft").onclick=()=>{this._previewStart=this._previewStart===null?Date.now()/1000:null;this._renderDraft();this._updateProgress();};
    this.$("draftSave").onclick=()=>this._saveDraft();
    this.$("draftDelete").onclick=()=>this._deleteDraft();
    this.$("exportPattern").onclick=()=>this._exportDraft();
    this.$("downloadPattern").onclick=()=>this._exportDraft(true);
    this.$("importPattern").onclick=()=>this._importDraft();
    this.$("importFile").onchange=e=>this._readImportFile(e);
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
    const patterns = {...(attrs.presets || {}), ...(attrs.custom_programs || {})};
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
    const signature = JSON.stringify(Object.entries(patterns).map(([key,p])=>[key,p.name]));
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
    if (!Object.hasOwn(patterns,this._preset)) this._preset = Object.keys(patterns)[0] || "";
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
      this._draw(active && attrs.running_pattern ? attrs.running_pattern : patterns[displayedPreset]);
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
    this._updateLibrary(attrs,active);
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
    const now=Date.now()/1000;
    const idle=this.$("idleCountdown");
    idle.hidden=!(this._connection()==="connected" && attrs.idle_disconnect_at && !activeState(program?.state));
    idle.textContent=idle.hidden?"":"Idle · disconnect in "+clock(attrs.idle_disconnect_at-now);
    const preview=this.$("previewCursor");
    if (this._editorOpen && this._draft && this._previewStart!==null) {
      const phase=Math.max(0,now-this._previewStart)%this._draft.cycle_seconds;
      const x=29+283*phase/this._draft.cycle_seconds;
      preview.setAttribute("x1",x);preview.setAttribute("x2",x);preview.removeAttribute("hidden");
    } else preview.setAttribute("hidden","");
    if (program?.state === "running" && attrs.started_at && attrs.ends_at) {
      const elapsed=Math.max(0,Math.min(attrs.ends_at-attrs.started_at,now-attrs.started_at));
      this.$("remaining").textContent = clock(elapsed) + " elapsed · " + clock(attrs.ends_at - now) + " remaining";
      this.$("runProgress").hidden=false;
      this.$("runProgress").value=100*elapsed/(attrs.ends_at-attrs.started_at);
      const seconds = (attrs.running_pattern || attrs.custom_programs?.[attrs.preset] || attrs.presets?.[attrs.preset])?.cycle_seconds;
      if (seconds > 0) {
        const phase = Math.max(0, now - attrs.started_at) % seconds;
        const x = 29 + 283 * phase / seconds;
        playhead.setAttribute("x1", x);
        playhead.setAttribute("x2", x);
        playhead.removeAttribute("hidden");
      }
    } else {
      this.$("runProgress").hidden=true;
      this.$("remaining").textContent = program?.state === "starting" ? "Starting…" : "";
      playhead.setAttribute("hidden", "");
    }
  }

  _updateLibrary(attrs, active) {
    const saved = attrs.custom_programs || {};
    const patterns = {...(attrs.presets || {}), ...saved};
    const choice = this.$("libraryChoice");
    const signature = JSON.stringify(Object.entries(patterns).map(([id,p])=>[id,p.name]));
    if (signature !== this._librarySignature) {
      const previous = choice.value;
      choice.replaceChildren();
      for (const [id,pattern] of Object.entries(patterns)) {
        const option = document.createElement("option");
        option.value = id;
        option.textContent = saved[id] ? pattern.name : pattern.name + " (built-in)";
        choice.append(option);
      }
      choice.value = Object.hasOwn(patterns, previous) ? previous : Object.keys(patterns)[0] || "";
      this._librarySignature = signature;
    }
    const available = usable(this._state("program")) && !!attrs.custom_program_limits;
    this.$("libraryToggle").disabled = !available || active || this._starting;
    if (active) { this._editorOpen = false; this._previewStart = null; }
    this.$("libraryPanel").hidden = !this._editorOpen;
    const locked = !available || active || this._libraryBusy;
    this.$("libraryChoice").disabled = locked;
    this.$("openPattern").disabled = locked || !Object.hasOwn(saved, choice.value);
    this.$("copyPattern").disabled = locked || !Object.hasOwn(patterns, choice.value);
    this.$("newPattern").disabled = locked;
    this.$("draftSave").disabled = locked || !this._draft || (!this._draftId && Object.keys(saved).length >= (attrs.custom_program_limits?.max_programs || 24));
    this.$("draftDelete").disabled = locked || !this._draftId;
    this.$("importPattern").disabled = locked;
    this.$("importFile").disabled = locked;
    this.$("editorStatus").textContent = this._libraryMessage || (this._draftId && saved[this._draftId]?.revision !== this._draftRevision ?
      "This saved program changed elsewhere. Reopen it before saving." : "");
  }

  _toggleEditor() {
    if (this.$("libraryToggle").disabled) return;
    this._editorOpen = !this._editorOpen;
    if (this._editorOpen && !this._draft) this._newDraft();
    if (!this._editorOpen) this._previewStart = null;
    this._update();
    this._renderDraft();
  }

  _newDraft() {
    this._setDraft({name:"Untitled", cycle_seconds:8, frames:[[0,0,0,0],[4,0,0,0],[8,0,0,0]]});
  }

  _setDraft(pattern, id=null, revision=null) {
    this._draft = validateDefinition({name:pattern.name, cycle_seconds:pattern.cycle_seconds, frames:pattern.frames});
    this._draftId = id;
    this._draftRevision = revision;
    this._draftPoint = Math.min(1,this._draft.frames.length-1);
    this._draftChannel = 0;
    this._previewStart = null;
    this._libraryMessage = "";
    this.$("draftName").value = this._draft.name;
    this.$("draftCycle").value = String(this._draft.cycle_seconds);
    this.$("draftChannel").value = "0";
    this._renderDraft();
    this._update();
  }

  _openDraft(copy) {
    const attrs = this._state("program")?.attributes || {};
    const id = this.$("libraryChoice").value;
    const saved = attrs.custom_programs?.[id];
    const pattern = saved || attrs.presets?.[id];
    if (!pattern || (!copy && !saved)) return;
    try {
      this._setDraft({...pattern,name:copy ? pattern.name.slice(0,55)+" copy" : pattern.name},
        copy ? null : id, copy ? null : saved.revision);
    } catch (err) { this._editorError(err); }
  }

  _editorError(error) {
    this._libraryMessage = error?.message || String(error);
    this._update();
  }

  _changeCycle() {
    if (!this._draft) return;
    const duration = Number(this.$("draftCycle").value);
    try {
      const old = this._draft;
      const frames = old.frames.map((r,i)=>[i===0?0:i===old.frames.length-1?duration:quarter(r[0]*duration/old.cycle_seconds),...r.slice(1)]);
      this._draft = validateDefinition({...old,cycle_seconds:duration,frames});
      this._libraryMessage = "";
      this._previewStart = null;
    } catch (err) {
      this.$("draftCycle").value = String(this._draft.cycle_seconds);
      this._editorError(err);
    }
    this._renderDraft();
  }

  _setPoint(index, second, levels) {
    const frames = this._draft.frames;
    if (index < 0 || index >= frames.length) return;
    const last = frames.length-1;
    const time = index===0?0:index===last?this._draft.cycle_seconds:
      Math.max(frames[index-1][0]+.25, Math.min(frames[index+1][0]-.25, quarter(second)));
    const checked = levels.map(clamp);
    frames[index] = [time,...checked];
    if (index===0 || index===last) {
      const other = index===0?last:0;
      frames[other] = [frames[other][0],...checked];
    }
    this._previewStart = null;
    this._renderDraft();
  }

  _changePoint() {
    if (!this._draft) return;
    const second = Number(this.$("pointTime").value);
    const levels = CHANNELS.map((_,i)=>Number(this.$("pointLevel"+i).value));
    if (!Number.isFinite(second) || !levels.every(Number.isFinite)) { this._renderDraft(); return; }
    this._setPoint(this._draftPoint,second,levels);
  }

  _addPoint() {
    if (!this._draft || this._draft.frames.length>=49) return;
    const rows=this._draft.frames;
    let i=Math.min(this._draftPoint,rows.length-2);
    // If the selected interval has no room, use the widest interval.
    if (rows[i+1][0]-rows[i][0]<.5) i=rows.slice(0,-1).reduce((best,r,j)=>rows[j+1][0]-r[0]>rows[best+1][0]-rows[best][0]?j:best,0);
    const a=rows[i], b=rows[i+1], t=quarter((a[0]+b[0])/2);
    if (t<=a[0] || t>=b[0]) return;
    const f=(t-a[0])/(b[0]-a[0]);
    rows.splice(i+1,0,[t,...a.slice(1).map((v,k)=>clamp(v+(b[k+1]-v)*f))]);
    this._draftPoint=i+1;
    this._previewStart=null;
    this._renderDraft();
  }

  _removePoint() {
    if (!this._draft || this._draftPoint<=0 || this._draftPoint>=this._draft.frames.length-1) return;
    this._draft.frames.splice(this._draftPoint,1);
    this._draftPoint=Math.min(this._draftPoint,this._draft.frames.length-1);
    this._previewStart=null;
    this._renderDraft();
  }

  _renderDraft() {
    if (!this._draft) return;
    const {frames,cycle_seconds:duration}=this._draft;
    const points=this.$("pointChoice");
    points.replaceChildren();
    frames.forEach((r,i)=>{
      const opt=document.createElement("option");opt.value=String(i);opt.textContent=r[0]+"s"+(i===0?" (start)":i===frames.length-1?" (end)":"");points.append(opt);
    });
    points.value=String(this._draftPoint);
    const row=frames[this._draftPoint];
    const time=this.$("pointTime");
    time.value=String(row[0]);time.disabled=this._draftPoint===0||this._draftPoint===frames.length-1;
    time.min=String(this._draftPoint>0?frames[this._draftPoint-1][0]+.25:0);
    time.max=String(this._draftPoint<frames.length-1?frames[this._draftPoint+1][0]-.25:duration);
    CHANNELS.forEach((_,i)=>{
      this.$("pointLevel"+i).value=String(row[i+1]);
      this.$("editCurve"+i).setAttribute("d",curvePath(this._draft,i,160));
    });
    this.$("editEnd").textContent=duration+"s";
    this.$("removePoint").disabled=time.disabled;
    this.$("addPoint").disabled=frames.length>=49||!frames.some((r,i)=>i>0&&r[0]-frames[i-1][0]>=.5);
    const markers=this.$("editMarkers");
    markers.replaceChildren();
    frames.forEach((r,i)=>{
      const point=document.createElementNS("http://www.w3.org/2000/svg","circle");
      point.setAttribute("cx",29+283*r[0]/duration);
      point.setAttribute("cy",170-1.6*r[this._draftChannel+1]);
      point.setAttribute("r",i===this._draftPoint?5.5:4);
      point.setAttribute("fill",CHANNELS[this._draftChannel].color);
      point.setAttribute("stroke",i===this._draftPoint?"var(--primary-text-color)":"var(--card-background-color)");
      point.setAttribute("stroke-width","2");
      point.setAttribute("data-point",String(i));
      point.style.cursor="grab";
      markers.append(point);
    });
    this.$("previewDraft").textContent=this._previewStart===null?"Preview cycle":"Stop preview";
    if (this._previewStart===null) this.$("previewCursor").setAttribute("hidden","");
    else this.$("previewCursor").removeAttribute("hidden");
  }

  _dragStart(event) {
    const point=event.target?.getAttribute("data-point");
    if (!this._editorOpen || point===null || point===undefined) return;
    this._draftPoint=Number(point);
    this._dragPointer=event.pointerId;
    this.$("editGraph").setPointerCapture(event.pointerId);
    event.preventDefault();
    this._renderDraft();
  }

  _dragMove(event) {
    if (this._dragPointer!==event.pointerId || !this._draft) return;
    const svg=this.$("editGraph"), point=svg.createSVGPoint();
    point.x=event.clientX;point.y=event.clientY;
    const {x,y}=point.matrixTransform(svg.getScreenCTM().inverse());
    const levels=this._draft.frames[this._draftPoint].slice(1);
    levels[this._draftChannel]=clamp((170-y)/1.6);
    this._setPoint(this._draftPoint,(x-29)/283*this._draft.cycle_seconds,levels);
  }

  _draftDefinition() {
    return validateDefinition({...this._draft,name:this.$("draftName").value});
  }

  async _saveDraft() {
    if (this.$("draftSave").disabled || this._libraryBusy) return;
    try {
      const definition=this._draftDefinition();
      const payload={definition};
      if (this._draftId) Object.assign(payload,{program_id:this._draftId,expected_revision:this._draftRevision});
      this._libraryBusy=true;this._update();
      await this._hass.callService("j_paean","save_program",payload,{entity_id:this._config.program});
      this._editorOpen=false;this._draft=null;this._previewStart=null;
      this._libraryMessage="Program saved. Select it in Programs.";
    } catch (err) { this._editorError(err); }
    finally { this._libraryBusy=false;this._update(); }
  }

  async _deleteDraft() {
    if (this.$("draftDelete").disabled || this._libraryBusy || !this._draftId) return;
    if (!window.confirm("Delete this saved program?")) return;
    this._libraryBusy=true;this._update();
    try {
      await this._hass.callService("j_paean","delete_program",{program_id:this._draftId,expected_revision:this._draftRevision},{entity_id:this._config.program});
      this._newDraft();
      this._libraryMessage="Program deleted.";
    } catch (err) { this._editorError(err); }
    finally { this._libraryBusy=false;this._update(); }
  }

  _exportDraft(download=false) {
    try {
      const definition=this._draftDefinition();
      const json=JSON.stringify({format:"j-paean-program",version:1,program:definition},null,2);
      this.$("programJson").value=json;
      if (download) {
        const url=URL.createObjectURL(new Blob([json],{type:"application/json"}));
        const a=document.createElement("a");a.href=url;a.download="j-paean-program.json";a.click();
        setTimeout(()=>URL.revokeObjectURL(url),1000);
      }
      this._libraryMessage="Exported definition only; no device settings or limits.";
      this._update();
    } catch (err) { this._editorError(err); }
  }

  _importDraft() {
    try {
      const json=this.$("programJson").value;
      if (json.length>16000) throw new Error("Program file is too large");
      const data=JSON.parse(json);
      if (data?.format!=="j-paean-program" || data.version!==1 || Object.keys(data).length!==3) throw new Error("Unsupported J-Paean program file");
      this._setDraft(validateDefinition(data.program));
      this._libraryMessage="Imported as a new draft. Review it and save to add it to your library.";
      this._update();
    } catch (err) { this._editorError(err); }
  }

  async _readImportFile(event) {
    const file=event.target.files?.[0];
    if (!file) return;
    try {
      if (file.size>16000) throw new Error("Program file is too large");
      this.$("programJson").value=await file.text();
      this._libraryMessage="File loaded. Press Import draft to review it.";
      this._update();
    } catch (err) { this._editorError(err); }
    finally { event.target.value=""; }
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
    description: "Manual controls, time-limited programs and a graphical program editor.",
  });
}
