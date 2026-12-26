const $ = (id) => document.getElementById(id);
const esc = (str) =>
  String(str ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const paths = {
  up: "M12 16V3m-6 6 6-6 6 6M4 14v6h16v-6",
  down: "M12 3v13m-6-6 6 6 6-6M4 15v6h16v-6",
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  check: "m4 12 5 5L20 6",
  right: "m9 6 6 6-6 6",
  left: "m15 6-6 6 6 6",
  close: "M5 5l14 14M5 19 19 5",
  flag: "M5 21V4c6-4 8 4 15 0v11c-6 4-10-4-15 0",
  scan: "M3 9V4h5m8 0h5v5M3 15v5h5m8 0h5v-5M2 12h20",
  chart: "M4 3v17h17M8 14l4-5 3 3 6-8",
  expand: "M9 4H4v5M15 4h5v5M4 15v5h5m6 0h5v-5",
  stack: "m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5",
  list: "M4 6h1m4 0h12M4 12h1m4 0h12M4 18h1m4 0h12",
  search: "M16 16l5 5M18 10.5a7.5 7.5 0 1 0-15 0 7.5 7.5 0 0 0 15 0",
  trash: "M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7",
  info: "M12 11v5m0-9v.4M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0",
  plus: "M12 4v16M4 12h16",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  star: "m10 3 2.5 7L20 13l-7.5 2L10 22l-2-7-6-2 6-3zM19 2v5m-2.5-2.5h5",
  back: "M4 10a8 8 0 1 1 1 7M4 4v6h6",
  next: "m5 5 10 7L5 19zM19 5v14",
  prev: "M19 5 9 12l10 7zM5 5v14",
  edit: "m15 5 4 4M4 20l5-1L21 7l-4-4L5 15z",
  sound: "M3 9v6h4l5 4V5L7 9zM16 8q4 4 0 8m3-11q7 7 0 14",
  mute: "M3 9v6h4l5 4V5L7 9zM16 9l6 6m-6 0 6-6",
  folder: "M2 5h8l2 3h10v12H2z",
  play: "M6 4v16l14-8z",
  pause: "M6 5h4v14H6zM14 5h4v14h-4z",
  clock: "M12 6v6l4 2m6-2a10 10 0 1 1-20 0 10 10 0 0 1 20 0",
  clip: "m7 8 13 10M7 16 20 5M8 6a3 3 0 1 0-6 0 3 3 0 0 0 6 0m0 12a3 3 0 1 0-6 0 3 3 0 0 0 6 0",
  chev: "m6 9 6 6 6-6",
};
const icon = (name, size = 16) =>
  `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="${["play", "pause"].includes(name) ? "currentColor" : "none"}" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
document
  .querySelectorAll("[data-i]")
  .forEach((x) => (x.innerHTML = icon(x.dataset.i) + x.innerHTML));
let timer;
function toast(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => ($("toast").hidden = true), 4000);
}
async function api(url, opts = {}) {
  const res = await fetch("/api/" + url, opts);
  if (!res.ok) {
    const reply = await res.json().catch(() => ({}));
    throw Error(
      typeof reply.detail === "string"
        ? reply.detail
        : "Request failed. Check your input and try again.",
    );
  }
  return opts.binary ? res.blob() : res.json();
}
const json = (payload, method = "POST") => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(payload),
});
window.addEventListener("unhandledrejection", (e) => {
  toast(e.reason?.message || "Unable to complete that action.");
});
document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-close]");
  if (el) el.closest("dialog").close();
});
const video = $("video"),
  dlg = $("dialog"),
  wave = $("wave"),
  fmt = (t) =>
    Math.floor(t / 60)
      .toString()
      .padStart(2, "0") +
    ":" +
    Math.floor(t % 60)
      .toString()
      .padStart(2, "0"),
  cap = (v, a, b) => Math.max(a, Math.min(b, v)),
  n2 = (t) => Math.round(t * 100) / 100;
let project,
  clip,
  A = 0,
  B = 0,
  edits = {},
  style = "signal",
  groups = [],
  editing = false,
  cid = 0,
  queryVersion = 0,
  pollVersion = 0,
  drag = null,
  frameRequest = 0,
  visibleWords = [],
  prevIndex = -2,
  selected = -1;
function modal(title, html) {
  $("dt").textContent = title;
  $("content").innerHTML = html;
  if (!dlg.open) dlg.showModal();
}
const key = () => "cutline:v1:" + project.id;
function save() {
  try {
    localStorage.setItem(key(), JSON.stringify(edits));
  } catch {
    toast("Local storage unavailable. Edits apply to this session.");
  }
}
// Optional editorial layer on this one excerpt, separate from ASR and ranking.
// See NASA Apollo Lunar Surface Journal, MET 102:45:47 to 102:46:23.
const radio = {
  131: "",
  132: "413",
  134: "in.",
  135: "We",
  137: "you",
  139: "Eagle.",
  140: "Houston,",
  141: "",
  142: "Tranquility",
  143: "Base",
  144: "here.",
  145: "The",
  148: "landed.",
  149: "Roger,",
  150: "Twan…",
  151: "Tranquility.",
  152: "",
  153: "",
  154: "",
  155: "We",
  156: "copy you",
  159: "ground.",
  160: "You",
  169: "blue.",
  170: "We're",
  172: "again.",
  173: "Thanks",
  183: "we're",
  184: "going",
  185: "to",
  186: "be",
  187: "busy for",
  189: "minute.",
};
let corrected = true;
const defaults = () => (project.id === "demo" && corrected ? radio : {});
const wordText = (w, i) => edits[i] ?? defaults()[i] ?? w.text;
const payload = () => ({
  start: A,
  end: B,
  aspect: $("aspect").value,
  style,
  edits: { ...defaults(), ...edits },
});
async function load(id) {
  video.pause();
  const p = await api("project/" + id);
  project = p;
  editing = false;
  queryVersion++;
  $("form").reset();
  $("play").innerHTML = icon("play");
  try {
    edits = JSON.parse(localStorage.getItem(key()) || "{}") || {};
  } catch {
    edits = {};
  }
  $("project").textContent = p.name;
  $("load").hidden = true;
  $("studio").hidden = false;
  $("export").disabled = false;
  video.src = p.media;
  video.playbackRate = +$("speed").value;
  const clips = p.clips.length
    ? p.clips
    : [
        {
          start: 0,
          end: Math.min(30, p.duration),
          title: "Manual selection",
          reasons: ["No ranked suggestions. Set your own trim points."],
        },
      ];
  project.clips = clips;
  showCards(clips);
  choose(0, clips[0], false);
  resize();
}
function showCards(items, searching = false) {
  $("count").textContent = items.length;
  $("label").textContent = searching ? "Search results" : "Suggested clips";
  $("clearSearch").hidden = !searching;
  $("cards").innerHTML =
    items
      .map(
        (
          c,
          i,
        ) => `<button data-index="${i}" class="${c === clip ? "active" : ""}"><div class="thumb">${project.id === "demo" && !searching ? `<img alt="" src="/web/t${i % 4}.jpg">` : '<video preload="metadata" muted playsinline></video>'}<span class="mono">${fmt(Math.round(c.end - c.start))}</span></div>
 <div class="cardText"><strong>${esc(c.title || c.text)}</strong><div class="meta"><span>${fmt(c.start)}</span><span class="rank">${searching ? "cos " + c.score.toFixed(2) : Number.isFinite(c.score) ? c.score + " / 100" : "Custom"}</span></div></div></button>`,
      )
      .join("") || '<p class="small">No speech found.</p>';
  $("cards")
    .querySelectorAll("[data-index]")
    .forEach((b, i) => {
      b.onclick = () => choose(i, items[i], true);
      let v = b.querySelector("video");
      if (v) {
        v.preload = "auto";
        v.onloadedmetadata = () => {
          v.currentTime =
            items[i].start + (items[i].end - items[i].start) * 0.5;
        };
        v.src = project.media;
      }
    });
}
function choose(i, c, scroll) {
  selected = i;
  clip = c;
  video.pause();
  A = c.start;
  B = Math.min(c.end, c.start + 180, project.duration);
  $("cards")
    .querySelectorAll("[data-index]")
    .forEach((b, n) => b.classList.toggle("active", i === n));
  $("clipTitle").textContent = c.title || "Search selection";
  $("why").hidden = !c.signals;
  $("reason").textContent =
    c.reasons?.slice(0, 2).join(" · ") ||
    "Semantic match in the original transcript. Adjust the selection to include more context.";
  const at =
    project.id === "demo" && !scroll && A < 117.7 && B > 118 ? 117.87 : A;
  setRange(at);
  if (scroll && matchMedia("(max-width:760px)").matches)
    $("studio").scrollIntoView({ behavior: "smooth" });
}
function updateBar() {
  $("start").value = A.toFixed(2);
  $("end").value = B.toFixed(2);
  $("length").textContent = (B - A).toFixed(1) + "s";
  $("selection").style.left = (A / project.duration) * 100 + "%";
  $("selection").style.width = ((B - A) / project.duration) * 100 + "%";
  $("playhead").max = B - A;
  plot();
}
function setRange(t) {
  updateBar();
  video.currentTime = cap(t, A, B);
  showWords();
  updateCaptions();
  refresh();
}
function showWords() {
  visibleWords = [];
  let last = -Infinity;
  $("words").innerHTML =
    project.words
      .map((w, i) => {
        if (w.end <= A || w.start >= B) return "";
        const timing =
          w.start - last > 7 ? `<span class="mono">${fmt(w.start)}</span>` : "";
        if (timing) last = w.start;
        visibleWords.push(i);
        if (!wordText(w, i) && !editing) return timing;
        return (
          timing +
          `<button data-word="${i}" class="${i in edits ? "changed" : ""}" title="${w.start.toFixed(2)}s · ${editing ? "Edit" : "Seek"}">${esc(wordText(w, i)) || "∅"}</button>`
        );
      })
      .join("") ||
    '<span class="small">No speech within these bounds. Move the selection to include speech.</span>';
  $("words")
    .querySelectorAll("button")
    .forEach(
      (b) =>
        (b.onclick = () => {
          const i = +b.dataset.word;
          video.pause();
          video.currentTime = cap(project.words[i].start + 0.01, A, B);
          if (editing) editWord(i);
        }),
    );
  $("words").classList.toggle("edit", editing);
  const review = project.id === "demo" && A < 137.42 && B > 105.19;
  $("hint").innerHTML = editing
    ? "Choose a word to correct or remove it."
    : review
      ? `${corrected ? "Demo corrections on" : "Whisper draft"} · <button class="link" id="toggleDraft">${corrected ? "Show raw ASR" : "Use corrections"}</button>`
      : "Machine draft · Select a word to seek.";
  if ($("toggleDraft"))
    $("toggleDraft").onclick = () => {
      corrected = !corrected;
      showWords();
      updateCaptions();
    };
  $("edit").classList.toggle("active", editing);
  $("edit").innerHTML =
    icon(editing ? "check" : "edit") + (editing ? "Done" : "Edit words");
  $("revert").disabled = !Object.keys(edits).length;
  prevIndex = -2;
  refresh();
}
function editWord(i) {
  const word = project.words[i];
  modal(
    "Correct caption",
    `<form id="wordform"><label>Original at ${fmt(word.start)} · ${esc(word.text)}<input id="newWord" maxlength="80" value="${esc(wordText(word, i))}" autocomplete="off"></label><p class="small">Leave blank to omit this word. Original timing stays intact. Search still uses the original transcript.</p><div class="between"><button type="button" class="link" id="restore">Use original</button><button class="btn accent">Save word</button></div></form>`,
  );
  $("restore").onclick = () => ($("newWord").value = word.text);
  $("wordform").onsubmit = (e) => {
    e.preventDefault();
    const value = $("newWord").value.trim();
    if (value === (defaults()[i] ?? word.text)) delete edits[i];
    else edits[i] = value;
    save();
    dlg.close();
    showWords();
    updateCaptions();
    toast("Caption saved in this browser.");
  };
  $("newWord").select();
}
async function updateCaptions() {
  let n = ++cid;
  groups = [];
  $("captions").innerHTML = "";
  if (style === "none") return;
  const cues = await api("captions/" + project.id, json(payload()));
  if (n !== cid) return;
  groups = cues;
  refresh();
}
function refresh() {
  if (!project) return;
  const t = video.currentTime,
    local = cap(t - A, 0, B - A);
  $("playhead").value = local;
  $("playhead").style.setProperty("--done", (100 * local) / (B - A) + "%");
  $("time").textContent = fmt(local);
  $("total").textContent = "/ " + fmt(Math.round(B - A));
  $("needle").style.left = (100 * t) / project.duration + "%";
  const group = groups.find((g) => t >= g[0].start && t < g[g.length - 1].end);
  const caption = group
    ? "<span>" +
      group
        .map((w) =>
          t >= w.start && t < w.end
            ? "<em>" + esc(w.text) + "</em>"
            : esc(w.text),
        )
        .join(" ") +
      "</span>"
    : "";
  if ($("captions").innerHTML !== caption) $("captions").innerHTML = caption;
  const current = visibleWords.find(
    (i) => t >= project.words[i].start && t < project.words[i].end,
  );
  if (current !== prevIndex) {
    const w = $("words");
    w.querySelector(".now")?.classList.remove("now");
    const b = w.querySelector('[data-word="' + current + '"]');
    if (b) {
      b.classList.add("now");
      const top = b.getBoundingClientRect().top - w.getBoundingClientRect().top;
      if (top < 0 || top > w.offsetHeight - 30)
        w.scrollTop += top - w.offsetHeight / 2;
    }
    prevIndex = current;
  }
}
function tick() {
  if (video.currentTime >= B && !video.paused) {
    video.pause();
    video.currentTime = B;
  }
  refresh();
  if (!video.paused) frameRequest = requestAnimationFrame(tick);
}
video.onplay = () => {
  $("play").innerHTML = icon("pause");
  $("play").setAttribute("aria-label", "Pause");
  cancelAnimationFrame(frameRequest);
  tick();
};
video.onpause = () => {
  $("play").innerHTML = icon("play");
  $("play").setAttribute("aria-label", "Play");
  cancelAnimationFrame(frameRequest);
  refresh();
};
video.onseeked = refresh;
video.ontimeupdate = () => {
  if (!video.paused && video.currentTime > B) {
    video.pause();
    video.currentTime = B;
  }
  refresh();
};
video.onloadedmetadata = () => {
  video.playbackRate = +$("speed").value;
  resize();
};
video.onerror = () => {
  if (video.getAttribute("src"))
    toast(
      "This browser cannot decode the video. Try Chrome or Edge with MP4 support.",
    );
};
async function play() {
  if (!project) return;
  if (video.paused) {
    if (video.currentTime >= B - 0.04 || video.currentTime < A)
      video.currentTime = A;
    await video.play();
  } else video.pause();
}
$("stage").onclick = play;
$("play").onclick = play;
$("full").onclick = () =>
  document.fullscreenElement
    ? document.exitFullscreen()
    : $("stage").requestFullscreen();
$("sound").onclick = () => {
  video.muted = !video.muted;
  $("sound").innerHTML = icon(video.muted ? "mute" : "sound");
};
$("speed").onchange = () => (video.playbackRate = +$("speed").value);
$("prev").onclick = () =>
  (video.currentTime = cap(video.currentTime - 5, A, B));
$("next").onclick = () =>
  (video.currentTime = cap(video.currentTime + 5, A, B));
$("playhead").oninput = () => {
  video.currentTime = A + +$("playhead").value;
  refresh();
};
document.onkeydown = (e) => {
  if (e.code === "Space" && !dlg.open && e.target === document.body) {
    e.preventDefault();
    play();
  }
};
$("edit").onclick = () => {
  video.pause();
  editing = !editing;
  showWords();
};
$("revert").onclick = () => {
  modal(
    "Reset all corrections?",
    `<p>This removes your word edits for this video in this browser. Demo corrections can be switched separately.</p><button id="yes" class="btn accent">Reset edits</button>`,
  );
  $("yes").onclick = () => {
    edits = {};
    save();
    showWords();
    updateCaptions();
    dlg.close();
  };
};
$("why").onclick = () => {
  modal(
    "Why this clip?",
    `<p>This editing score combines model features and timing rules. It makes no prediction about audience response.</p>${Object.entries(
      clip.signals || {},
    )
      .map(
        ([k, v]) =>
          `<div class="between"><span>${esc(k[0].toUpperCase() + k.slice(1))}</span><b class="mono">${v}</b></div><div class="meter"><span style="width:${v}%"></span></div>`,
      )
      .join(
        "",
      )}<p class="small">Signals describe the suggested clip before manual edits.</p>`,
  );
};
document.querySelectorAll("[data-style]").forEach(
  (b) =>
    (b.onclick = () => {
      style = b.dataset.style;
      $("captions").className = style;
      document
        .querySelectorAll("[data-style]")
        .forEach((x) => x.classList.toggle("active", x === b));
      updateCaptions();
    }),
);
function resize() {
  if (!project) return;
  const stage = $("stage"),
    frame = $("frame"),
    ratio =
      { "9:16": 9 / 16, "1:1": 1, "16:9": 16 / 9 }[$("aspect").value] ||
      project.width / project.height;
  const w = Math.min(stage.clientWidth, stage.clientHeight * ratio);
  frame.style.width = w + "px";
  frame.style.height = w / ratio + "px";
  $("captions").style.bottom = ratio < 1 ? "18%" : "12%";
  plot();
}
new ResizeObserver(resize).observe($("stage"));
$("aspect").onchange = resize;
function plot() {
  const c = $("peaks"),
    width = wave.clientWidth,
    h = wave.clientHeight;
  if (!width) return;
  c.width = width * 2;
  c.height = h * 2;
  const ctx = c.getContext("2d");
  ctx.scale(2, 2);
  const peaks = project.waveform,
    n = Math.floor(width / 3.8);
  for (let i = 0; i < n; i++) {
    const t = (i / n) * project.duration,
      level = peaks[Math.floor((i / n) * peaks.length)] || 0;
    let bar = Math.max(2, Math.pow(level, 0.56) * (h - 12));
    ctx.fillStyle = t >= A && t <= B ? "#cef84c" : "#696d79";
    ctx.fillRect(
      (i * width) / n,
      (h - bar) / 2,
      Math.max(1, width / n - 1.35),
      bar,
    );
  }
  const ticks = width < 530 ? 4 : 10;
  $("ticks").innerHTML = Array.from(
    { length: ticks + 1 },
    (_, i) => `<span>${fmt((i / ticks) * project.duration)}</span>`,
  ).join("");
}
function position(e) {
  return cap(
    ((e.clientX - wave.getBoundingClientRect().left) / wave.clientWidth) *
      project.duration,
    0,
    project.duration,
  );
}
wave.onpointerdown = (e) => {
  if (!project || e.button !== 0) return;
  video.pause();
  wave.setPointerCapture(e.pointerId);
  drag = { t: position(e), a: A, b: B, mode: e.target.id, x: e.clientX };
};
wave.onpointermove = (e) => {
  if (!drag) return;
  const t = position(e),
    d = t - drag.t;
  if (drag.mode === "a")
    A = cap(n2(drag.a + d), Math.max(0, B - 180), B - 0.11);
  else if (drag.mode === "b")
    B = cap(n2(drag.b + d), A + 0.11, Math.min(project.duration, A + 180));
  else if (Math.abs(e.clientX - drag.x) > 3) {
    const duration = drag.b - drag.a;
    A = cap(n2(drag.a + d), 0, project.duration - duration);
    B = A + duration;
  }
  updateBar();
  video.currentTime = drag.mode === "b" ? Math.max(A, B - 0.08) : A;
};
wave.onpointerup = (e) => {
  if (!drag) return;
  const t = position(e),
    moved = Math.abs(e.clientX - drag.x) > 3;
  if (!moved && t >= A && t <= B) setRange(t);
  else if (!moved && drag.mode === "peaks") {
    const length = B - A;
    A = cap(n2(t - length * 0.5), 0, project.duration - length);
    B = A + length;
    setRange(t);
  } else setRange(A);
  drag = null;
};
wave.onpointercancel = () => {
  drag = null;
  setRange(A);
};
function applyTrim() {
  const a = $("start").valueAsNumber,
    b = $("end").valueAsNumber;
  if (
    !Number.isFinite(a + b) ||
    b - a < 0.099999 ||
    b - a > 180.000001 ||
    Math.min(b, project.duration) - a < 0.099999 ||
    b > project.duration + 0.005 ||
    a < 0
  ) {
    toast("Choose between 0.1 and 180 seconds within the video.");
    updateBar();
    return;
  }
  A = a;
  B = Math.min(b, project.duration);
  video.pause();
  setRange(A);
}
$("start").onchange = applyTrim;
$("end").onchange = applyTrim;
$("reset").onclick = () => choose(selected, clip, false);
$("form").onsubmit = async (e) => {
  e.preventDefault();
  const q = $("query").value.trim();
  if (!q) return;
  const token = ++queryVersion;
  $("label").textContent = "Finding related moments…";
  try {
    const rows = await api("search/" + project.id, json({ query: q }));
    if (token !== queryVersion) return;
    showCards(rows, true);
    if (rows.length) choose(0, rows[0], false);
  } catch (err) {
    $("label").textContent = "Try another query";
    toast(err.message);
  }
};
$("clearSearch").onclick = () => {
  queryVersion++;
  $("query").value = "";
  showCards(project.clips);
  choose(0, project.clips[0], false);
};
$("export").onclick = () => {
  video.pause();
  const id = project.id,
    body = payload();
  modal(
    "Export clip",
    `<p><b>${(B - A).toFixed(2)} seconds</b> · ${esc(body.aspect)} · ${style === "none" ? "No" : style} captions</p>
 <p class="small">Preview cropping uses a centered frame. Review the machine transcript before sharing. Subtitle timing begins at zero in the trimmed clip.</p>
 <div class="row wrap"><button class="btn accent" data-format="mp4">${icon("down")}Save MP4</button><button class="btn" data-format="srt">${icon("down")}Save SRT</button></div><p role="status" id="expState"></p>`,
  );
  const state = $("expState"),
    buttons = $("content").querySelectorAll("[data-format]");
  buttons.forEach(
    (b) =>
      (b.onclick = async () => {
        buttons.forEach((x) => (x.disabled = true));
        state.textContent = "Rendering locally. Keep this window open…";
        try {
          let fmt = b.dataset.format;
          const blob = await api("export/" + id, {
            ...json({ ...body, format: fmt }),
            binary: true,
          });
          const url = URL.createObjectURL(blob),
            a = document.createElement("a");
          a.href = url;
          a.download =
            "cutline-" +
            Math.round(body.start * 100) +
            "-" +
            Math.round(body.end * 100) +
            "." +
            fmt;
          document.body.append(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(url), 45000);
          state.textContent =
            "Download started · " + (blob.size / 1024).toFixed(0) + " KB";
        } catch (e) {
          state.textContent = e.message;
        } finally {
          buttons.forEach((x) => (x.disabled = false));
        }
      }),
  );
};
function note() {
  modal(
    "Source & model notes",
    `<p>Cutline runs English Whisper base.en on your CPU. MiniLM compares the meaning of transcript sentences using cosine similarity. Clip ranking combines context, speech pace, duration, pauses and opening cues.</p>
 <p>Machine captions may mishear names and noisy radio. The clip scores are heuristic. Search uses the original transcript. Word corrections stay in this browser and apply to preview, MP4 and SRT.</p>
 <p>The sample combines <a href="https://commons.wikimedia.org/wiki/File:Pouso_da_Apollo_11_na_Lua.ogg" target="_blank" rel="noreferrer">NASA landing audio</a> with an editorial montage of NASA photographs. The pictures are illustrative. The saved analysis comes from this MP4.</p>
 <p>The sample includes an optional correction layer for the first ranked clip based on the <a href="https://www.nasa.gov/wp-content/uploads/static/history/alsj/a11/a11.landing.html" target="_blank" rel="noreferrer">NASA transcript</a>. Toggle it below the transcript. User edits override both views.</p>
 <p class="small">Your uploads stay on this computer. Remove local videos in the project menu.</p>`,
  );
}
$("credits").onclick = note;
$("help").onclick = () =>
  modal(
    "Studio guide",
    `<p><b>1. Find a moment.</b> Select a suggestion, or type a phrase like “moon landing” into search. Results are ranked by meaning.</p><p><b>2. Refine it.</b> Drag the bright selection or its edges, or enter start and end times in seconds. Select a transcript word to jump to it. Use Edit words to correct it.</p><p><b>3. Share.</b> Choose a crop and caption style. Export a rendered video or an SRT subtitle file, up to three minutes per clip.</p><p>To open or remove a previous upload, click the video name in the top bar. Only caption corrections persist between sessions.</p>`,
  );
async function library() {
  const jobs = await api("projects");
  modal(
    "Your videos",
    `<p class="small">Saved on this device</p><div class="entry"><button data-load="demo">${icon("play")} Apollo 11 · Sample</button></div>${jobs.map((j) => `<div class="between entry"><button data-load="${j.id}" ${j.status === "error" ? "disabled" : ""}>${esc(j.name)}</button><small>${esc(j.status)}</small><button aria-label="Delete ${esc(j.name)}" data-remove="${j.id}" ${j.status === "pending" ? "disabled" : ""}>${icon("trash")}</button></div>`).join("")}<p id="libState" class="error"></p>`,
  );
  $("content")
    .querySelectorAll("[data-load]")
    .forEach(
      (b) =>
        (b.onclick = async () => {
          const id = b.dataset.load;
          if (jobs.find((j) => j.id === id)?.status === "pending") {
            monitor(id);
            return;
          }
          try {
            await load(id);
            dlg.close();
          } catch (e) {
            $("libState").textContent = e.message;
          }
        }),
    );
  $("content")
    .querySelectorAll("[data-remove]")
    .forEach(
      (b) =>
        (b.onclick = () => {
          const id = b.dataset.remove;
          modal(
            "Delete local video?",
            `<p>Remove ${esc(jobs.find((j) => j.id === id).name)}, its transcript and saved corrections? This cannot be undone.</p><button id="remove" class="btn">Delete permanently</button><p class="error" id="failed"></p>`,
          );
          $("remove").onclick = async () => {
            try {
              if (project?.id === id) await load("demo");
              await api("project/" + id, { method: "DELETE" });
              localStorage.removeItem("cutline:v1:" + id);
              await library();
            } catch (e) {
              $("failed").textContent = e.message;
            }
          };
        }),
    );
}
$("library").onclick = library;
async function monitor(id) {
  const version = ++pollVersion;
  modal(
    "Analyzing locally",
    `<p id="message">Preparing your video…</p><progress max="100" value="0" id="bar"></progress><p class="small">You can close this and come back using the project menu.</p>`,
  );
  const msg = $("message"),
    bar = $("bar");
  try {
    while (version === pollVersion && bar.isConnected && dlg.open) {
      const state = await api("job/" + id);
      if (!bar.isConnected || !dlg.open) return;
      bar.value = state.progress;
      msg.textContent = state.message;
      if (state.status === "ready") {
        await load(id);
        dlg.close();
        toast("Video ready");
        return;
      }
      if (state.status === "error") {
        bar.hidden = true;
        msg.className = "error";
        return;
      }
      await new Promise((r) => setTimeout(r, 850));
    }
  } catch (e) {
    bar.hidden = true;
    msg.textContent = e.message;
  }
}
$("upload").onclick = () => {
  video.pause();
  modal(
    "Import video",
    `<form id="import"><label>English speech · Up to 20 minutes and 400 MiB<input type="file" id="file" required accept="video/*,.mkv,.mov,.mp4,.avi,.ogv"></label>
 <label>Names and terms to help Whisper (optional)<input id="vocab" maxlength="240" placeholder="Product names, places or acronyms"></label>
 <p class="small">Use a video you have permission to process. This computer keeps a local copy and a transcript until you delete the project.</p>
 <button class="btn accent" id="run">${icon("star")}Find highlights</button><p class="error" role="status" id="error"></p></form>`,
  );
  $("import").onsubmit = async (e) => {
    e.preventDefault();
    const file = $("file").files[0],
      err = $("error"),
      run = $("run");
    if (!file || file.size > 419430400 || !file.size) {
      err.textContent = "Choose a nonempty video up to 400 MiB.";
      return;
    }
    const body = new FormData();
    body.append("file", file);
    body.append("vocabulary", $("vocab").value);
    run.disabled = true;
    run.textContent = "Importing…";
    try {
      const r = await api("upload", { method: "POST", body });
      if (dlg.open && run.isConnected) monitor(r.id);
      else toast("Import started. Check the project menu.");
    } catch (ex) {
      err.textContent = ex.message;
      run.disabled = false;
      run.textContent = "Try again";
    }
  };
};
load("demo").catch((e) => {
  $("load").textContent = e.message + " Check local setup and refresh.";
});
