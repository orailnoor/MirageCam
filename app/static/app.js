const $ = id => document.getElementById(id);
const COMMON = ["person", "car", "motorcycle", "bicycle", "dog", "cat", "backpack", "cell phone"];
const screen_ = $("screen"), ctx = screen_.getContext("2d"), video = $("video");
let cams = [], labels = [], current = null, state = null, own = null, stream = null, facing = "environment";
let picture = null, seen = null, seenUntil = 0, drawing = null, drag = null, lastEvent = null, smooth = {}, run = 0;

async function api(path, body, raw) {
  const r = await fetch(path, body === undefined ? {} : { method: "POST", body: raw ? body : JSON.stringify(body) });
  const data = await r.json().catch(() => ({ error: "Unexpected answer from MirageCam" }));
  if (!r.ok) throw new Error(data.error || "Something went wrong");
  return data;
}
const at = (path, cam = current) => `${path}?cam=${encodeURIComponent(cam)}`;
const wait = ms => new Promise(r => setTimeout(r, ms));
function el(tag, text, cls) { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; }

function say(text, confirm) {
  const box = $("reply"); box.replaceChildren(el("span", text)); box.hidden = false;
  if (confirm) {
    const yes = el("button", "Yes, do it", "main");
    yes.onclick = () => act(() => api(at("/api/act"), confirm));
    box.append(yes);
  }
}
async function act(call) {
  say("Working…");
  try {
    const r = await call();
    say((r.heard ? `“${r.heard}” ` : "") + (r.reply || r.summary), r.confirm);
    const look = r.look || (r.result && r);
    if (look) { seen = look.result; seenUntil = Date.now() + 12000; }
    if (r.search != null) { $("search").value = r.search; }
    await events(); await refresh();
  } catch (e) { say(e.message); }
}

/* cameras */
async function refresh() {
  const data = await api("/api/cams");
  cams = data.cams; labels = data.labels;
  if (data.last_clip !== lastClip) { lastClip = data.last_clip; clips(); }
  if (!cams.some(c => c.cam === current) && current !== own) current = null;
  if (!current && cams.length) select((cams.find(c => c.live) || cams[0]).cam);
  $("cams").replaceChildren(...cams.map(c => {
    const b = el("button"); b.append(el("span", null, "dot" + (c.live ? " live" : "")), c.cam);
    b.setAttribute("aria-current", c.cam === current); b.title = c.live ? "Live" : "Offline";
    b.onclick = () => { select(c.cam); refresh(); };
    return b;
  }));
  $("empty").hidden = !!current;
}
function select(name) {
  if (name === current) return;
  current = name; state = null; picture = null; seen = null; lastEvent = null; smooth = {};
  drawing = null; $("hint").hidden = true; screen_.classList.remove("drawing");
}
function apply(s) {
  if (s.cam !== current) return;
  state = s;
  $("status").textContent = s.error || (s.live ? `Live · ${s.fps} fps · ${s.tracks.length} tracked · ${s.ms} ms` : "Camera is offline");
  const v = s.settings;
  $("armed").checked = v.armed; $("linealert").checked = v.line_alert; $("describe").checked = v.describe;
  if (document.activeElement !== $("conf")) $("conf").value = v.conf;
  $("confout").textContent = Math.round(v.conf * 100) + "%";
  $("zone").textContent = v.zone ? "Clear zone" : "Draw zone";
  $("line").textContent = v.line ? "Clear line" : "Draw counting line";
  $("count").hidden = !v.line;
  $("count").textContent = `Crossed the line: ${s.counts.in} one way, ${s.counts.out} the other`;
  $("log").checked = v.log; fill("stay", v.stay);
  if (![...$("stay").options].some(o => +o.value === v.stay)) { const o = el("option", `after it stays ${v.stay} seconds`); o.value = v.stay; $("stay").append(o); $("stay").value = v.stay; }
  if (!schedOpen) { $("sched").checked = !!v.schedule; $("times").hidden = !v.schedule; }
  if (v.schedule) { fill("son", v.schedule[0]); fill("soff", v.schedule[1]); }
  $("clocknote").hidden = $("times").hidden;
  $("clocknote").textContent = `Camera clock: ${s.clock}. The switch above still works until the next change.`;
  power(s.phone, v);
  chips("watch", "watch", v.watch); chips("clipchips", "clips", v.clips);
  $("rec").hidden = !s.recording;
  if (lastEvent !== null && s.last_event > lastEvent) { if ($("sound").checked) beep(); computerNote(s.cam).catch(() => { }); events(); setTimeout(events, 6000); }
  lastEvent = s.last_event;
}
let schedOpen = false;
function fill(id, value) { if (document.activeElement !== $(id)) $(id).value = value; }
const desktopNotes = "Notification" in window && !/Android|iPhone|iPad/.test(navigator.userAgent);
function power(p, v) {
  const b = p.battery, phone = p.link !== "none";
  $("power").textContent = [b && `Battery ${b.percent}%, ${b.heat} °C`, p.pace && `Saver on, ${Math.round(1 / p.pace)} fps`].filter(Boolean).join(" · ");
  $("power").className = p.pace ? "slow" : "";
  fill("saver", p.saver);
  $("notifyrow").hidden = !phone && !desktopNotes;
  $("notifytext").textContent = phone ? "Phone notifications" : "Notifications on this computer";
  $("notify").checked = phone ? v.notify : localStorage.notes === "on" && Notification.permission === "granted";
  $("phonenote").hidden = p.link !== "waiting";
  $("phonenote").textContent = "Waiting for the phone. If this stays, install the Termux:API app from F-Droid, open it once and allow notifications.";
}
async function computerNote(cam) {
  if (!state || state.phone.link !== "none" || !desktopNotes || localStorage.notes !== "on" || Notification.permission !== "granted") return;
  const e = (await api("/api/events")).events.find(x => x.cam === cam);
  if (e) new Notification(eventTitle(e), { body: `${new Date(e.time * 1000).toLocaleTimeString([], { timeStyle: "short" })}, ${e.cam}`, icon: `/events/${e.id}.jpg`, tag: "miragecam" + e.id }).onclick = () => window.focus();
}
function eventTitle(e) {
  const t = `${e.label} ${{ line: "crossed the line", stayed: "stayed" }[e.kind] || "seen"}`;
  return t[0].toUpperCase() + t.slice(1);
}
function chips(id, name, chosen) {
  const box = $(id), all = [...new Set([...COMMON, ...chosen])], key = JSON.stringify([current, all, chosen, labels.length]);
  if (box.dataset.key === key || box.contains(document.activeElement) && document.activeElement.tagName === "SELECT") return;
  box.dataset.key = key;
  const more = el("select"); more.setAttribute("aria-label", "Add another object");
  more.append(el("option", "More…"), ...labels.filter(l => !all.includes(l)).map(l => el("option", l)));
  more.onchange = () => { const w = more.value; more.blur(); set({ [name]: [...chosen, w] }); };
  box.replaceChildren(...all.map(w => {
    const b = el("button", w); b.setAttribute("aria-pressed", chosen.includes(w));
    b.onclick = () => set({ [name]: chosen.includes(w) ? chosen.filter(x => x !== w) : [...chosen, w] });
    return b;
  }), more);
}
async function set(change) { if (current) try { apply(await api(at("/api/settings"), change)); } catch (e) { say(e.message); } }

let audio;
function beep() {
  audio = audio || new AudioContext(); audio.resume();
  [0, .22].forEach(t => {
    const o = audio.createOscillator(), g = audio.createGain(), n = audio.currentTime + t;
    o.frequency.value = 880; g.gain.setValueAtTime(.25, n); g.gain.exponentialRampToValueAtTime(.001, n + .18);
    o.connect(g).connect(audio.destination); o.start(n); o.stop(n + .2);
  });
}

/* this device's camera */
async function startCamera(name) {
  if (!navigator.mediaDevices) return say("The browser only allows the camera on localhost or HTTPS. Use the “Use its camera” link from the terminal.");
  try {
    if (stream) stream.getTracks().forEach(t => t.stop());
    stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: facing, width: { ideal: 1280 }, height: { ideal: 720 } } });
  } catch (e) { stream = null; return say(e.name === "NotAllowedError" ? "Camera permission was refused. Allow it in the browser's site settings." : "Could not open the camera: " + e.message); }
  video.srcObject = stream; await video.play();
  select(name); own = name; $("empty").hidden = true;
  $("flip").hidden = $("stop").hidden = false;
  const track = stream.getVideoTracks()[0];
  $("torch").hidden = !(track.getCapabilities && track.getCapabilities().torch);
  awake(); send(++run); 
}
function stopCamera() {
  run++; own = null; if (stream) stream.getTracks().forEach(t => t.stop()); stream = null;
  $("flip").hidden = $("stop").hidden = $("torch").hidden = true;
}
async function send(id) {
  const small = document.createElement("canvas");
  let first = true;
  while (id === run && stream) {
    const began = performance.now();
    if (video.videoWidth) {
      const k = Math.min(1, 800 / Math.max(video.videoWidth, video.videoHeight));
      small.width = video.videoWidth * k; small.height = video.videoHeight * k;
      small.getContext("2d").drawImage(video, 0, 0, small.width, small.height);
      // toDataURL on purpose: toBlob drops to 1 fps when another window covers the page.
      const blob = Uint8Array.from(atob(small.toDataURL("image/jpeg", .8).split(",")[1]), c => c.charCodeAt(0));
      try {
        const s = await api(at("/api/frame", own), blob, true);
        if (id !== run) return;
        apply(s); if (first) { first = false; refresh(); }
      } catch (e) { $("status").textContent = "Lost contact with MirageCam: " + e.message; await wait(1500); }
    }
    const pace = state && state.phone ? state.phone.pace * 1000 : 0;       // slower while the battery saver is on
    await wait(Math.max(5, Math.max(80, pace) - (performance.now() - began)));
  }
}
let lock;
async function awake() { try { lock = await navigator.wakeLock.request("screen"); } catch { } }
document.addEventListener("visibilitychange", () => { if (!document.hidden && stream) awake(); });

/* watching a camera that belongs to another device */
async function watch() {
  for (;;) {
    if (current && current !== own && !document.hidden) {
      const name = current;
      try {
        const [s, r] = await Promise.all([api(at("/api/state")), fetch(at("/api/snap"))]);
        if (name === current) {
          apply(s);
          if (r.ok) { const p = await createImageBitmap(await r.blob()); if (picture) picture.close(); picture = p; }
        }
      } catch (e) { $("status").textContent = e.message; await wait(1000); }
    }
    await wait(120);
  }
}

/* drawing */
function paint() {
  requestAnimationFrame(paint);
  const src = current && (current === own ? (video.videoWidth ? video : null) : picture);
  if (!src) return;
  const w = src.videoWidth || src.width, h = src.videoHeight || src.height;
  if (screen_.width !== w || screen_.height !== h) { screen_.width = w; screen_.height = h; }
  ctx.drawImage(src, 0, 0, w, h);
  const u = Math.max(w, h) / 900;
  ctx.lineWidth = 2.5 * u; ctx.font = `600 ${15 * u}px system-ui`; ctx.textBaseline = "top";
  if (!state) return;
  const { zone, line } = state.settings;
  const z = drag && drawing === "zone" ? drag : zone, l = drag && drawing === "line" ? drag : line;
  if (z) { ctx.setLineDash([9 * u, 7 * u]); ctx.strokeStyle = "#5fd0a5"; ctx.strokeRect(z[0] * w, z[1] * h, (z[2] - z[0]) * w, (z[3] - z[1]) * h); ctx.setLineDash([]); }
  if (l) { ctx.strokeStyle = "#ff6b57"; ctx.beginPath(); ctx.moveTo(l[0] * w, l[1] * h); ctx.lineTo(l[2] * w, l[3] * h); ctx.stroke(); }
  const next = {};
  for (const t of state.tracks) {
    const old = smooth[t.id], b = old ? old.map((v, i) => v + (t.box[i] - v) * .35) : t.box;
    next[t.id] = b;
    box(b.map((v, i) => v * (i % 2 ? h : w)), `${t.label} #${t.id}`, t.watched ? "#ffb020" : "#dfe6e6", u);
  }
  smooth = next;
  if (seen && Date.now() < seenUntil) {
    for (const o of seen.objects || []) {
      ctx.fillStyle = "#4db5ff44"; ctx.strokeStyle = "#4db5ff";
      for (const m of (Array.isArray((o.mask || [])[0]) ? o.mask : o.mask ? [o.mask] : [])) {
        ctx.beginPath(); for (let i = 0; i < m.length; i += 2) ctx.lineTo(m[i] / 1000 * w, m[i + 1] / 1000 * h);
        ctx.closePath(); ctx.fill();
      }
      if (o.bbox) box(o.bbox.map((v, i) => v / 1000 * (i % 2 ? h : w)), o.name, "#4db5ff", u);
    }
    for (const t of seen.text || []) if (t.bbox) box(t.bbox.map((v, i) => v / 1000 * (i % 2 ? h : w)), t.string || "text", "#c9a5ff", u);
  }
}
function box([x1, y1, x2, y2], label, colour, u) {
  ctx.strokeStyle = colour; ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
  const tw = ctx.measureText(label).width + 10 * u, y = Math.max(0, y1 - 21 * u);
  ctx.fillStyle = colour; ctx.fillRect(x1, y, tw, 21 * u); ctx.fillStyle = "#14181a"; ctx.fillText(label, x1 + 5 * u, y + 3 * u);
}
function point(e) {
  const r = screen_.getBoundingClientRect(), k = Math.min(r.width / screen_.width, r.height / screen_.height);
  const w = screen_.width * k, h = screen_.height * k, c = v => Math.min(1, Math.max(0, v));
  return [c((e.clientX - r.left - (r.width - w) / 2) / w), c((e.clientY - r.top - (r.height - h) / 2) / h)];
}
function draw(kind) {
  if (!state) return;
  if (state.settings[kind]) return set({ [kind]: null });
  drawing = kind; screen_.classList.add("drawing"); $("hint").hidden = false;
  $("hint").textContent = kind === "zone" ? "Drag across the area to guard" : "Drag a line where people or cars cross";
}
screen_.onpointerdown = e => { if (drawing) { screen_.setPointerCapture(e.pointerId); const p = point(e); drag = [...p, ...p]; } };
screen_.onpointermove = e => { if (drag) drag = [drag[0], drag[1], ...point(e)]; };
screen_.onpointerup = async () => {
  if (!drag) return;
  const d = drag, kind = drawing; drawing = null; screen_.classList.remove("drawing"); $("hint").hidden = true;
  if (Math.hypot(d[2] - d[0], d[3] - d[1]) > .04) await set({ [kind]: d });
  drag = null;
};
screen_.onpointercancel = () => { drag = null; };

/* events */
let eventRun = 0, shown = null;
async function events() {
  const id = ++eventRun;
  try {
    const data = await api("/api/events?q=" + encodeURIComponent($("search").value));
    if (id !== eventRun) return;
    $("events").replaceChildren(...data.events.map(e => {
      const li = el("li"), b = el("button"), img = el("img"), d = el("div");
      img.src = `/events/${e.id}.jpg`; img.loading = "lazy"; img.alt = "";
      const title = eventTitle(e);
      const when = new Date(e.time * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
      d.append(el("b", title), el("small", `${when}, ${e.cam}`), el("small", e.text || ""));
      b.append(img, d); li.append(b);
      b.onclick = () => { shown = e.id; $("big").src = img.src; $("big").alt = title; $("bigtext").textContent = `${when}, ${e.cam}. ${e.text || ""}`; $("photo").returnValue = ""; $("photo").showModal(); };
      return li;
    }));
    if (!data.events.length) $("events").append(el("li", $("search").value ? "No matching events." : "Alerts will appear here with a snapshot.", "none"));
  } catch (e) { say(e.message); }
}
$("photo").onclose = async () => {
  if ($("photo").returnValue === "delete") { try { await api("/api/events/delete", { id: shown }); } catch (e) { say(e.message); } events(); }
};

/* saved clips */
let lastClip = null, clipList = [], playing = null;
const files = new Map();        // clips already fetched for sharing
const clipName = c => `${c.label} ${new Date(c.time * 1000).toLocaleString("sv").replace(/:/g, "-")}.mp4`;
const clipWhen = c => `${new Date(c.time * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}, ${c.cam}`;
const upper = t => t[0].toUpperCase() + t.slice(1);
async function clips() {
  try { clipList = (await api("/api/clips")).clips; showClips(); } catch (e) { say(e.message); }
}
function showClips() {
  const pick = $("clipfilter"), kinds = [...new Set(clipList.map(c => c.label))].sort();
  const want = kinds.includes(pick.value) ? pick.value : "";
  const all = el("option", "All clips"); all.value = "";
  pick.replaceChildren(all, ...kinds.map(k => el("option", k))); pick.value = want; pick.hidden = kinds.length < 2;
  $("clips").replaceChildren(...clipList.filter(c => !want || c.label === want).map(c => {
    const li = el("li"), play = el("button", null, "play"), img = el("img"), about = el("div", null, "about"), acts = el("div", null, "acts");
    img.src = `/clips/${c.id}.jpg`; img.alt = ""; img.loading = "lazy";
    play.setAttribute("aria-label", `Play the ${c.label} clip from ${clipWhen(c)}`);
    play.append(img, el("span", `Play, ${Math.round(c.seconds)} s`));
    play.onclick = () => {
      playing = c; $("clip").src = `/clips/${c.id}.mp4`; $("cliptext").textContent = `${upper(c.label)}. ${clipWhen(c)}`;
      $("player").showModal(); $("clip").play().catch(() => { });
    };
    const share = el("button", "Share", "main"), save = el("button", "Download"), del = el("button", "Delete");
    share.onclick = () => shareClip(c, share); save.onclick = () => download(c);
    del.onclick = async () => {
      if (!confirm("Delete this clip? This cannot be undone.")) return;
      try { await api("/api/clips/delete", { id: c.id }); files.delete(c.id); } catch (e) { say(e.message); }
      clips();
    };
    acts.append(share, save, del); about.append(el("b", upper(c.label)), el("small", clipWhen(c)), acts); li.append(play, about);
    return li;
  }));
  if (!clipList.length) $("clips").append(el("li", "No clips yet. Choose what to record under “Save a 10-second clip of”.", "none"));
}
function download(c) { const a = el("a"); a.href = `/clips/${c.id}.mp4`; a.download = clipName(c); a.click(); }
async function shareClip(c, button) {
  if (!navigator.canShare) {    // browsers only offer sharing on localhost or HTTPS
    download(c); return note(button, "Downloaded");
  }
  try {
    if (!files.has(c.id)) {
      const r = await fetch(`/clips/${c.id}.mp4`);
      if (!r.ok) throw new Error("This clip is no longer available");
      files.set(c.id, new File([await r.blob()], clipName(c), { type: "video/mp4" }));
    }
    const data = { files: [files.get(c.id)], title: `${upper(c.label)}, ${clipWhen(c)}` };
    if (!navigator.canShare(data)) { download(c); return note(button, "Downloaded"); }
    await navigator.share(data);
  } catch (e) {
    if (e.name === "NotAllowedError") note(button, "Tap again");
    else if (e.name !== "AbortError") note(button, "Failed");
  }
}
function note(button, text) { button.textContent = text; setTimeout(() => button.textContent = "Share", 2500); }
$("clipfilter").onchange = showClips;
$("clipshare").onclick = () => shareClip(playing, $("clipshare"));
$("player").onclose = () => { $("clip").pause(); $("clip").removeAttribute("src"); $("clip").load(); };

/* voice: records up to 8 seconds, converted to the 16 kHz audio Whistle needs */
let recorder;
$("mic").onclick = async () => {
  if (recorder) return recorder.stop();
  if (!current) return say("Start a camera first.");
  let input;
  try { input = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch { return say("The microphone is not available. You can type the command instead."); }
  const parts = [], rec = recorder = new MediaRecorder(input), limit = setTimeout(() => rec.state !== "inactive" && rec.stop(), 8000);
  rec.ondataavailable = e => parts.push(e.data);
  rec.onstop = async () => {
    clearTimeout(limit); recorder = null; input.getTracks().forEach(t => t.stop());
    $("mic").textContent = "Speak"; $("mic").setAttribute("aria-pressed", false);
    act(async () => {
      const ac = new AudioContext(), sound = await ac.decodeAudioData(await new Blob(parts).arrayBuffer()); ac.close();
      const off = new OfflineAudioContext(1, Math.ceil(sound.duration * 16000), 16000), s = off.createBufferSource();
      s.buffer = sound; s.connect(off.destination); s.start();
      return api(at("/api/hear"), (await off.startRendering()).getChannelData(0), true);
    });
  };
  rec.start(); $("mic").textContent = "Stop"; $("mic").setAttribute("aria-pressed", true); say("Listening…");
};
$("ask").onsubmit = e => {
  e.preventDefault(); const text = $("text").value.trim();
  if (!current) return say("Start a camera first.");
  if (text) { $("text").value = ""; act(() => api(at("/api/ask"), { text })); }
};

$("look").onclick = async () => {
  if (!current) return say("Start a camera first.");
  $("look").disabled = true; await act(() => api(at("/api/look"), {})); $("look").disabled = false;
};
$("zone").onclick = () => draw("zone"); $("line").onclick = () => draw("line");
$("armed").onchange = e => set({ armed: e.target.checked });
$("linealert").onchange = e => set({ line_alert: e.target.checked });
$("describe").onchange = e => set({ describe: e.target.checked });
$("stay").onchange = e => { e.target.blur(); set({ stay: +e.target.value }); };
$("log").onchange = e => set({ log: e.target.checked });
$("sched").onchange = e => {
  schedOpen = e.target.checked; $("times").hidden = $("clocknote").hidden = !schedOpen;
  if (!schedOpen) return set({ schedule: null });
  $("son").value = $("son").value || "22:00"; $("soff").value = $("soff").value || "06:00"; saveTimes();
};
async function saveTimes() {
  if (!$("son").value || !$("soff").value) return;
  if ($("son").value === $("soff").value) return say("Choose two different times for the schedule.");
  await set({ schedule: [$("son").value, $("soff").value] }); schedOpen = false;
}
$("son").onchange = $("soff").onchange = saveTimes;
$("saver").onchange = async e => { e.target.blur(); try { await api("/api/saver", { saver: e.target.value }); } catch (x) { say(x.message); } };
$("notify").onchange = async e => {
  if (state && state.phone.link !== "none") return set({ notify: e.target.checked });
  const on = e.target.checked && await Notification.requestPermission() === "granted";
  if (e.target.checked && !on) say("Notifications are blocked. Allow them in the browser's site settings.");
  localStorage.notes = on ? "on" : "off"; e.target.checked = on;
};
$("conf").onchange = e => { set({ conf: +e.target.value }); e.target.blur(); };
$("search").oninput = events;
$("start").onclick = () => startCamera(/Android|iPhone/.test(navigator.userAgent) ? "Phone" : "PC");
$("stop").onclick = stopCamera;
$("flip").onclick = () => { facing = facing === "user" ? "environment" : "user"; startCamera(own); };
$("torch").onclick = () => { const t = stream.getVideoTracks()[0]; t.applyConstraints({ advanced: [{ torch: !t.getSettings().torch }] }).catch(() => say("The light is not available.")); };
$("full").onclick = () => document.fullscreenElement ? document.exitFullscreen() : $("stage").requestFullscreen();
$("add").onclick = () => { $("adder").returnValue = ""; $("adder").showModal(); };
$("adder").onclose = async () => {
  const how = $("adder").returnValue, name = $("camname").value.trim();
  if (how === "device") return startCamera(name || "Camera");
  if (how !== "url") return;
  try { await api(at("/api/connect", name), { url: $("camurl").value }); select(name); await refresh(); } catch (e) { say(e.message); }
};
$("remove").onclick = async () => {
  if (!current) return;
  const name = current; if (own === name) stopCamera();
  try { await api(at("/api/disconnect", name), {}); current = null; await refresh(); } catch (e) { say(e.message); }
};
refresh().catch(e => say(e.message)); events(); setInterval(() => refresh().catch(() => { }), 4000); watch(); paint();
