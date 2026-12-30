/* Dependency-free, mocked-DOM card behavior tests. No real HA or BLE calls. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {execFileSync} = require("node:child_process");
const integration = path.join(__dirname, "../custom_components/j_paean");
const presets = JSON.parse(execFileSync("python3", ["-c",
  "import sys,types,json; p=types.ModuleType('j_paean'); p.__path__=[sys.argv[1]]; sys.modules['j_paean']=p; from j_paean.programs import PRESETS; print(json.dumps(PRESETS))",
  integration]).toString());

class Element {
  constructor() {
    this.children = []; this.attrs = {}; this.value = "0";
    this.style = { setProperty: (name, value) => { this.style[name] = value; } };
    this.parentElement = {}; this.disabled = false; this.hidden = false;
  }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  removeAttribute(name) { delete this.attrs[name]; }
  replaceChildren() { this.children = []; }
  append(element) { this.children.push(element); }
}
class Shadow {
  set innerHTML(html) {
    this.elements = Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(m => [m[1],new Element()]));
  }
  getElementById(id) { return this.elements[id]; }
}
class HTMLElement {
  attachShadow() { this.shadowRoot = new Shadow(); }
}
let Card;
const context = {
  HTMLElement, customElements:{ get:()=>undefined, define:(name, cls)=>{Card=cls;} },
  window:{}, document:{createElement:()=>new Element(),createElementNS:()=>new Element()}, setInterval, clearInterval,
  console, Date,
};
vm.runInNewContext(fs.readFileSync(path.join(integration,"www/j-paean-card.js"),"utf8"),context);
assert.ok(Card);
const calls = [];
const hass = {
  states: {
    "sensor.j_paean_program": {state:"idle", attributes:{presets,connected:false,connection_state:"disconnected",ready:false}},
    "button.j_paean_connect": {state:"unknown",attributes:{}},
    "button.j_paean_disconnect": {state:"unavailable",attributes:{}},
    "button.j_paean_stop_all": {state:"unavailable",attributes:{}},
  },
  callService: async (...args) => { calls.push(args); },
};
for (let i=1;i<=3;i++) hass.states["number.j_paean_channel_"+i]={state:"unavailable",attributes:{}};
function connection(state) {
  const ready = state === "connected";
  const connected = ready || state === "stopping";
  hass.states["sensor.j_paean_program"].attributes = {
    ...hass.states["sensor.j_paean_program"].attributes,
    connection_state:state,connected,ready,
  };
  hass.states["button.j_paean_connect"].state = state === "disconnected" ? "unknown" : "unavailable";
  hass.states["button.j_paean_disconnect"].state = ["connecting","connected","stopping","error"].includes(state) ? "unknown" : "unavailable";
  hass.states["button.j_paean_stop_all"].state = ready ? "unknown" : "unavailable";
  for (let i=1;i<=3;i++) hass.states["number.j_paean_channel_"+i].state=ready?"0":"unavailable";
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  const card=new Card();
  card.setConfig({});
  card.hass=hass;
  assert.equal(card.$("connect").disabled,false);
  assert.equal(card.$("disconnect").disabled,true);
  assert.equal(card.$("stop").disabled,true);
  assert.equal(card.$("slider0").disabled,true);
  assert.equal(card.$("programTab").disabled,true);
  assert.equal(card.$("start").disabled,true);
  await card._manual(0,42);
  await card._start();
  assert.equal(calls.length,0,"Disconnected commands must not be sent");
  await card.$("connect").onclick();
  assert.equal(calls[0][2].entity_id,"button.j_paean_connect");
  assert.equal(card.$("slider0").disabled,true,"Connect request alone does not establish readiness");
  connection("connecting");
  card.hass=hass;
  assert.equal(card.$("disconnect").disabled,false);
  assert.equal(card.$("slider0").disabled,true);
  connection("connected");
  card.hass=hass;
  assert.equal(card.$("stop").disabled,false,"An unpressed button must remain usable");
  assert.equal(card.$("connect").disabled,true);
  assert.equal(card.$("disconnect").disabled,false);
  assert.equal(card.$("slider0").disabled,false);
  assert.equal(card.$("slider0").value,"0");
  calls.length=0;
  card.$("slider0").value="42";
  card.$("slider0").oninput();
  assert.equal(calls.length,0,"Manual drag must not send until release");
  card.$("slider0").onchange();
  await tick();
  assert.equal(calls[0][0],"number");
  assert.equal(calls[0][2].value,42);
  assert.equal(calls[0][2].entity_id,"number.j_paean_channel_1");
  card.$("programTab").onclick();
  assert.equal(card.$("start").disabled,true,"Zero limits cannot start");
  assert.ok(card.$("curve0").attrs.d.startsWith("M"));
  card.$("slider0").value="12";
  card.$("slider0").oninput(); card.$("slider0").onchange();
  card.$("slider2").value="20";
  card.$("slider2").oninput(); card.$("slider2").onchange();
  assert.equal(calls.length,1,"Editing program limits must not actuate the device");
  assert.equal(card.$("start").disabled,false);
  await card.$("start").onclick();
  assert.equal(calls.length,2);
  assert.equal(calls[1][0],"j_paean");
  assert.equal(calls[1][1],"start_program");
  assert.equal(calls[1][2].internal_limit,12);
  assert.equal(calls[1][2].external_limit,0);
  assert.equal(calls[1][2].thrusting_limit,20);
  assert.equal(calls[1][2].duration_seconds,300);
  assert.equal(calls[1][3].entity_id,"sensor.j_paean_program");
  hass.states["sensor.j_paean_program"]={state:"running",attributes:{
    presets,connected:true,connection_state:"connected",ready:true,preset:"rolling",limits:[12,0,20],duration_seconds:300,
    started_at:Date.now()/1000-1,ends_at:Date.now()/1000+299,
  }};
  hass.states["number.j_paean_channel_1"].state="6";
  card.hass=hass;
  assert.equal(card.$("current0").textContent,"Now 6%");
  assert.equal(card.$("slider0").disabled,true);
  assert.equal(card.$("start").disabled,true);
  assert.equal(card.$("stop").disabled,false);
  assert.ok(card.$("remaining").textContent.includes("remaining"));
  card.$("manualTab").onclick();
  assert.equal(card.$("slider0").disabled,true);
  await card.$("stop").onclick();
  assert.equal(calls[2][0],"button");
  assert.equal(calls[2][1],"press");
  assert.equal(calls[2][2].entity_id,"button.j_paean_stop_all");
  hass.states["sensor.j_paean_program"].state="idle";
  connection("connected");
  card.hass=hass;
  assert.equal(card.$("disconnect").disabled,false);
  assert.equal(card.$("slider0").disabled,false,"A normal Stop must leave the connection usable");
  await card.$("disconnect").onclick();
  assert.equal(calls[3][2].entity_id,"button.j_paean_disconnect");
  connection("disconnected");
  card.hass=hass;
  assert.equal(card.$("connect").disabled,false);
  assert.equal(card.$("disconnect").disabled,true);
  assert.equal(card.$("slider0").disabled,true);
  assert.equal(card.$("start").disabled,true);
  assert.equal(card.$("stop").disabled,true);
  assert.equal(card.$("manualTab").disabled,true);
  assert.equal(card.$("programTab").disabled,true);
  await card._manual(0,75);
  assert.equal(calls.length,4,"No implicit connection from manual controls");

  // Connect pending: keep level controls locked, allow explicit Disconnect.
  let finishConnect;
  hass.callService=async (...args)=>{
    calls.push(args);
    if (args[2]?.entity_id==="button.j_paean_connect")
      await new Promise(resolve=>{finishConnect=resolve;});
  };
  const pending=card.$("connect").onclick();
  await tick();
  connection("connecting");
  card.hass=hass;
  assert.equal(card.$("disconnect").disabled,false);
  assert.equal(card.$("slider0").disabled,true);
  await card.$("disconnect").onclick();
  connection("disconnected");
  card.hass=hass;
  finishConnect();
  await pending;
  assert.equal(card.$("slider0").disabled,true);
  assert.equal(card.$("connect").disabled,false);
  // Library edits and preview are available offline, but cannot start BLE.
  const attrs=hass.states["sensor.j_paean_program"].attributes;
  Object.assign(attrs,{custom_programs:{},custom_program_limits:{max_programs:24,max_frames:49,max_cycle_seconds:120}});
  hass.callService=async (...args)=>calls.push(args);
  card.hass=hass;
  const initialCalls=calls.length;
  card.$("libraryToggle").onclick();
  assert.equal(card.$("libraryPanel").hidden,false);
  card.$("draftName").value="Test wave";
  card.$("pointLevel0").value="25";
  card.$("pointLevel0").onchange();
  card.$("addPoint").onclick();
  assert.equal(card._draft.frames.length,4);
  card.$("previewDraft").onclick();
  assert.equal(Object.hasOwn(card.$("previewCursor").attrs,"hidden"),false);
  assert.equal(calls.length,initialCalls);
  card.$("exportPattern").onclick();
  const exported=JSON.parse(card.$("programJson").value);
  assert.equal(exported.program.name,"Test wave");
  assert.equal(exported.version,1);
  card.$("programJson").value=JSON.stringify({...exported,program:{...exported.program,frames:[[0,101,0,0],[8,101,0,0]]}});
  card.$("importPattern").onclick();
  assert.ok(card.$("editorStatus").textContent.includes("Points"));
  assert.equal(card._draft.frames.length,4);
  card.$("programJson").value=JSON.stringify(exported);
  card.$("importPattern").onclick();
  assert.equal(card._draftId,null);
  await card.$("draftSave").onclick();
  assert.equal(calls.length,initialCalls+1);
  assert.equal(calls.at(-1)[1],"save_program");
  assert.equal(calls.at(-1)[2].definition.name,"Test wave");
  assert.equal(calls.at(-1)[3].entity_id,"sensor.j_paean_program");
  assert.equal(card.$("start").disabled,true);
  const customId="custom_"+"f".repeat(32);
  attrs.custom_programs[customId]={...exported.program,revision:1};
  connection("connected");
  hass.states["sensor.j_paean_program"].attributes.idle_disconnect_at=Date.now()/1000+60;
  card.hass=hass;
  assert.equal(card.$("idleCountdown").hidden,false);
  assert.ok(card.$("idleCountdown").textContent.includes("1:00"));
  card.$("programTab").onclick();
  card.$("preset").onchange({target:{value:customId}});
  card.$("slider0").value="10";card.$("slider0").oninput();
  await card.$("start").onclick();
  assert.equal(calls.at(-1)[1],"start_program");
  assert.equal(calls.at(-1)[2].preset,customId);
  console.log("Card behavior tests passed");
})().catch(e=>{ console.error(e);process.exitCode=1; });
