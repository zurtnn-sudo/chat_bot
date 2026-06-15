import React, { useEffect, useMemo, useRef, useState } from "react";
import { makeApi } from "./api.js";
import { currentTheme, toggleTheme } from "./theme.js";
import CodeBlock from "./CodeBlock.jsx";

const MODES = [
  { key: "grammar", emoji: "📝", label: "Grammar", title: "Grammar Correction", hint: "Write a sentence and I'll correct it, explain the fix, and give you a practice task.", ph: "Write an English sentence to correct…" },
  { key: "free", emoji: "💬", label: "Free Practice", title: "Free Practice", hint: "Chat with me in English about everyday life — hobbies, work, travel, food. Just talk with me naturally.", ph: "Chat with the tutor in English…" },
  { key: "vocab", emoji: "📚", label: "Vocabulary", title: "Vocabulary Practice", hint: "Type a theme (like food or travel), or just press Send to learn new words.", ph: "Type a theme (e.g. food), or just press Send…" },
  { key: "tech", emoji: "💻", label: "Code", title: "Coding in English", hint: "Learn to code in English. Ask about a concept (e.g. \"how do I use a for loop?\") or paste your code and I'll explain or fix it — with a runnable example.", ph: "Ask a coding question, or paste code…" },
];
const MODE_BY_KEY = Object.fromEntries(MODES.map((m) => [m.key, m]));

// Split a tutor reply into labelled "Heading:\nbody" sections; null if none match,
// so the caller can fall back to rendering plain conversational text.
function parseSections(text) {
  const chunks = text.split(/\n\n+/);
  const secs = [];
  let matched = false;
  for (const ch of chunks) {
    const m = ch.match(/^([^\n:]{1,42}):\n([\s\S]*)$/);
    if (m) { secs.push({ label: m[1], body: m[2] }); matched = true; }
    else secs.push({ label: null, body: ch });
  }
  return matched ? secs : null;
}

// One labelled block of a reply; `primary` highlights the key section (e.g. the correction).
function Section({ label, body, primary }) {
  return (
    <div className={"sec" + (primary ? " is-primary" : "")}>
      {label && <div className="sec-label">{label}</div>}
      <div className="sec-text">{body}</div>
    </div>
  );
}

// Code-learning reply: explanation + highlighted code + walkthrough + next step.
function CodeLesson({ r }) {
  return (
    <>
      {r.explanation && <Section label="Explanation" body={r.explanation} />}
      {r.code && (
        <div className="sec">
          <div className="sec-label">Code</div>
          <CodeBlock code={r.code} language={r.language} />
        </div>
      )}
      {r.code_explanation && <Section label="How it works" body={r.code_explanation} />}
      {r.next_step && <Section label="Try next" body={r.next_step} />}
    </>
  );
}

// One chat message (user, tutor, or blocked); picks how to render the body and shows a play button.
function Bubble({ msg, onSpeak, speaking, canSpeak }) {
  // A structured code lesson (has a `code` field) renders with a real code block;
  // everything else renders as labelled sections or plain conversational text.
  const lesson = msg.kind === "tutor" && msg.result && typeof msg.result.code === "string" ? msg.result : null;
  const sections = !lesson && msg.kind === "tutor" ? parseSections(msg.text) : null;
  const showPlay = canSpeak && !msg.pending && (msg.kind === "tutor" || msg.kind === "block") && (msg.speech || msg.text);
  return (
    <div className={"msg " + msg.kind}>
      {(msg.kind === "tutor" || msg.kind === "block") && <div className="avatar">🦉</div>}
      <div className="bubble">
        {msg.pending ? (
          <div className="typing" aria-label="Thinking"><span /><span /><span /></div>
        ) : lesson ? (
          <CodeLesson r={lesson} />
        ) : sections ? (
          sections.map((s, i) => (
            <Section key={i} label={s.label} body={s.body} primary={s.label && /correct|feedback/i.test(s.label)} />
          ))
        ) : (
          <div className="plain">{msg.text}</div>
        )}
        {showPlay && (
          <button className={"play-btn" + (speaking ? " playing" : "")} title="Listen"
                  onClick={() => onSpeak(msg)}>{speaking ? "⏸" : "🔊"}</button>
        )}
      </div>
    </div>
  );
}

let _id = 0;
// Monotonic id generator for chat messages (stable React keys, msg patching).
const nextId = () => ++_id;

// Main app screen: tabbed tutor chat with streaming replies, voice in/out, and a progress panel.
export default function Tutor({ serverUrl, token, name, onLogout }) {
  const api = useMemo(() => makeApi(serverUrl, token), [serverUrl, token]);
  const [mode, setMode] = useState("grammar");
  const [histories, setHistories] = useState({});   // per-mode conversation, independent across tabs
  const [input, setInput] = useState("");
  const [ready, setReady] = useState(true);
  const [status, setStatus] = useState({ text: "Connecting…", cls: "warn" });
  const [level, setLevel] = useState("B2");
  const [streak, setStreak] = useState(0);
  const [xp, setXp] = useState(0);
  const [themeIcon, setThemeIcon] = useState(currentTheme() === "dark" ? "☀️" : "🌙");
  const [progressOpen, setProgressOpen] = useState(false);
  // ---- voice ----
  const [voice, setVoice] = useState({ stt: false, tts: false });  // server capabilities
  const [handsFree, setHandsFree] = useState(false);
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [speakingId, setSpeakingId] = useState(null);
  const handsFreeRef = useRef(false);
  const recorderRef = useRef(null);
  const chunksRef = useRef([]);
  const streamRef = useRef(null);
  const audioCtxRef = useRef(null);
  const silenceRafRef = useRef(null);
  const stopTimerRef = useRef(null);
  const playingRef = useRef(null);        // currently playing HTMLAudioElement

  const sessionsRef = useRef({});                    // per-mode session ids
  const chatRef = useRef(null);
  const messages = histories[mode] || [];            // the active tab's history

  // On mount: probe server runtime (model + voice availability), load settings/stats,
  // and clean up any audio/recording when the component unmounts.
  useEffect(() => {
    (async () => {
      try {
        const rt = await api.runtime();
        setStatus(rt.available ? { text: "Ready", cls: "ok" } : { text: "Model not ready", cls: "warn" });
        setVoice({ stt: !!(rt.stt && rt.stt.available), tts: !!(rt.tts && rt.tts.available) });
        const s = await api.getSettings();
        setLevel(s.english_level || "B2");
        await refreshStats();
      } catch (e) {
        if (String(e.message) === "unauthorized") return onLogout();
        setStatus({ text: "Offline", cls: "err" });
      }
    })();
    return () => { stopAudio(); cleanupRecording(); };
  }, []);

  // Keep the chat scrolled to the newest message as it streams or the tab changes.
  useEffect(() => {
    if (chatRef.current) chatRef.current.scrollTop = chatRef.current.scrollHeight;
  }, [histories, mode]);

  // Pull the latest streak/XP from the server (best-effort; ignore failures).
  async function refreshStats() {
    try { const st = await api.getStats(); setStreak(st.streak_days ?? 0); setXp(st.xp ?? 0); } catch (_) {}
  }

  // Switch the active tutor tab (Grammar/Free/Vocab/Code).
  function changeMode(k) {
    setMode(k);   // each tab keeps its own history + session; we just switch which one is shown
  }

  // Merge a partial update into one message of a tab's history (used during streaming).
  function patchMsg(forMode, id, patch) {
    setHistories((h) => ({ ...h, [forMode]: (h[forMode] || []).map((x) => (x.id === id ? { ...x, ...patch } : x)) }));
  }

  // ---- send (typed text, or voice-transcribed text) ----
  // Append the user message + a pending tutor bubble, then stream the reply into it;
  // optionally speak the final reply (hands-free mode).
  async function sendText(raw, { speak: speakReply = false } = {}) {
    if (!ready) return;
    const sendMode = mode;   // capture: the reply belongs to this tab even if the user switches away
    let text = (raw || "").trim();
    if (!text) {
      if (sendMode === "review") text = "I want to review my mistakes.";
      else if (sendMode === "vocab") text = "Please teach me some useful words.";
      else return;
    }
    const botId = nextId();
    setHistories((h) => ({
      ...h,
      [sendMode]: [
        ...(h[sendMode] || []),
        { id: nextId(), kind: "user", text },
        { id: botId, kind: "tutor", text: "", pending: true },
      ],
    }));
    setInput("");
    setReady(false);
    let finalSpeech = "";
    try {
      // Stream SSE events into the pending bubble; each event type patches its text/kind,
      // and the terminal event captures the text to speak.
      await api.chatStream({ mode: sendMode, text, session_id: sessionsRef.current[sendMode] ?? null }, (ev) => {
        if (ev.session_id) sessionsRef.current[sendMode] = ev.session_id;
        if (ev.type === "queued") patchMsg(sendMode, botId, { text: "Waiting for a free tutor…", pending: false });
        else if (ev.type === "progress")
          patchMsg(sendMode, botId, { text: ev.display_text, kind: "tutor", pending: false });
        else if (ev.type === "done" || ev.type === "info")
          patchMsg(sendMode, botId, { text: ev.display_text, kind: "tutor", pending: false, speech: ev.speech_text, result: ev.result || null });
        else if (ev.type === "blocked" || ev.type === "replaced")
          patchMsg(sendMode, botId, { text: ev.display_text, kind: "block", pending: false, speech: ev.speech_text, result: null });
        if (ev.type === "done" || ev.type === "info" || ev.type === "replaced" || ev.type === "blocked")
          finalSpeech = ev.speech_text || ev.display_text || "";
      });
      if (speakReply && voice.tts && finalSpeech) speak(finalSpeech, botId);
    } catch (err) {
      if (String(err.message) === "unauthorized") return onLogout();
      patchMsg(sendMode, botId, { text: "Sorry, something went wrong reaching the tutor. Please try again.", kind: "block", pending: false });
    } finally {
      setReady(true);
      refreshStats();
    }
  }

  // Form submit handler: send whatever is in the input box.
  function send(e) { e.preventDefault(); sendText(input); }

  // ---- text-to-speech playback ----
  // Stop and discard any currently playing TTS audio.
  function stopAudio() {
    if (playingRef.current) { try { playingRef.current.pause(); } catch (_) {} playingRef.current = null; }
    setSpeakingId(null);
  }
  // Synthesize `text` via the server and play it, tracking which message (`id`) is speaking.
  async function speak(text, id) {
    if (!text) return;
    if (speakingId === id) { stopAudio(); return; }   // tap again to stop the one that's playing
    stopAudio();
    setSpeakingId(id);   // immediate feedback (also shows ⏸ while the audio is synthesized)
    try {
      const blob = await api.tts(text);
      const url = URL.createObjectURL(blob);
      const audio = new Audio();
      playingRef.current = audio;
      audio.onended = () => { URL.revokeObjectURL(url); if (playingRef.current === audio) playingRef.current = null; setSpeakingId(null); };
      audio.onerror = () => {
        console.error("TTS audio element error:", audio.error);
        setStatus({ text: "Audio decode error", cls: "err" });
        URL.revokeObjectURL(url); setSpeakingId(null);
      };
      audio.src = url;
      await audio.play();
    } catch (e) {
      if (String(e.message) === "unauthorized") return onLogout();
      console.error("TTS playback failed:", e);
      setStatus({ text: "Can't play voice: " + ((e && (e.name || e.message)) || "error"), cls: "err" });
      setSpeakingId(null);
    }
  }
  // Play button handler: speak a message's spoken text (falling back to its display text).
  function handleSpeak(msg) { speak(msg.speech || msg.text, msg.id); }

  // ---- microphone recording (speech-to-text) ----
  // Tear down all recording resources (timers, analyser, audio context, mic stream).
  function cleanupRecording() {
    if (stopTimerRef.current) { clearTimeout(stopTimerRef.current); stopTimerRef.current = null; }
    if (silenceRafRef.current) { cancelAnimationFrame(silenceRafRef.current); silenceRafRef.current = null; }
    if (audioCtxRef.current) { audioCtxRef.current.close().catch(() => {}); audioCtxRef.current = null; }
    if (streamRef.current) { streamRef.current.getTracks().forEach((t) => t.stop()); streamRef.current = null; }
  }

  // Watch mic input and auto-stop recording once the user stops talking, so
  // hands-free mode needs no manual "stop". Best-effort; tap-to-stop still works.
  function startSilenceDetection(stream) {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      const ctx = new Ctx();
      audioCtxRef.current = ctx;
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 2048;
      ctx.createMediaStreamSource(stream).connect(analyser);
      const data = new Uint8Array(analyser.fftSize);
      let sawSpeech = false;
      let silenceStart = null;
      // Per-frame: compute RMS volume; once speech has been heard, a long enough
      // quiet stretch triggers stopRecording().
      const tick = () => {
        if (!audioCtxRef.current) return;
        analyser.getByteTimeDomainData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i++) { const v = (data[i] - 128) / 128; sum += v * v; }
        const rms = Math.sqrt(sum / data.length);
        const now = performance.now();
        if (rms > 0.045) { sawSpeech = true; silenceStart = null; }
        else if (sawSpeech) {
          if (silenceStart == null) silenceStart = now;
          else if (now - silenceStart > 1500) { stopRecording(); return; }   // auto-stop ~1.5s after speech ends
        }
        silenceRafRef.current = requestAnimationFrame(tick);
      };
      silenceRafRef.current = requestAnimationFrame(tick);
    } catch (_) { /* silence auto-stop is optional; tap-to-stop still works */ }
  }

  // Begin capturing mic audio: open the stream, start the recorder + silence detection,
  // and arm a 30s hard cap.
  async function startRecording() {
    if (recording || !voice.stt) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const mr = new MediaRecorder(stream);
      recorderRef.current = mr;
      chunksRef.current = [];
      mr.ondataavailable = (e) => { if (e.data && e.data.size) chunksRef.current.push(e.data); };
      mr.onstop = onRecordingStop;
      mr.start();
      setRecording(true);
      startSilenceDetection(stream);
      stopTimerRef.current = setTimeout(() => stopRecording(), 30000);   // hard cap 30s
    } catch (e) {
      setStatus({ text: "Mic blocked", cls: "err" });
    }
  }

  // Stop the recorder (cancelling timers/analyser); MediaRecorder.onstop then transcribes.
  function stopRecording() {
    if (stopTimerRef.current) { clearTimeout(stopTimerRef.current); stopTimerRef.current = null; }
    if (silenceRafRef.current) { cancelAnimationFrame(silenceRafRef.current); silenceRafRef.current = null; }
    if (audioCtxRef.current) { audioCtxRef.current.close().catch(() => {}); audioCtxRef.current = null; }
    const mr = recorderRef.current;
    if (mr && mr.state !== "inactive") mr.stop();
    setRecording(false);
  }

  // Fires when recording stops: bundle the chunks, send to STT, then auto-send
  // (hands-free) or dictate the transcript into the input box.
  async function onRecordingStop() {
    if (streamRef.current) { streamRef.current.getTracks().forEach((t) => t.stop()); streamRef.current = null; }
    const chunks = chunksRef.current;
    chunksRef.current = [];
    if (!chunks.length) return;
    const blob = new Blob(chunks, { type: recorderRef.current?.mimeType || "audio/webm" });
    setTranscribing(true);
    try {
      const text = await api.stt(blob);
      setTranscribing(false);
      if (!text) return;
      if (handsFreeRef.current) sendText(text, { speak: true });    // auto-send + speak the reply
      else setInput((prev) => (prev ? prev + " " : "") + text);      // dictate into the box to review
    } catch (e) {
      setTranscribing(false);
      if (String(e.message) === "unauthorized") return onLogout();
      setStatus({ text: "Couldn't transcribe", cls: "err" });
    }
  }

  // Mic button: toggle recording (stop any TTS first so we don't record it).
  function onMic() {
    if (recording) stopRecording();
    else { stopAudio(); startRecording(); }
  }
  // Toggle hands-free mode; mirror it into a ref so async callbacks read the live value.
  function onHandsFree() {
    const next = !handsFree;
    setHandsFree(next);
    handsFreeRef.current = next;
  }

  // Change CEFR level and persist it to the server (best-effort).
  function onLevel(v) { setLevel(v); api.putSettings({ english_level: v }).catch(() => {}); }
  // Toggle light/dark theme and update the icon.
  function onTheme() { toggleTheme(); setThemeIcon(currentTheme() === "dark" ? "☀️" : "🌙"); }
  // Send on Enter; Shift+Enter inserts a newline.
  function onKeyDown(e) { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(e); } }

  const info = MODE_BY_KEY[mode];
  const micTitle = !voice.stt ? "Speech-to-text not available" : recording ? "Stop recording" : "Speak";

  return (
    <>
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">🦉</span>
          <span className="brand-name">English&nbsp;Tutor</span>
          <span className="pill pill-offline">offline</span>
        </div>
        <div className="top-actions">
          <div className="chip" id="chip-streak" title="Day streak"><span>🔥</span><b>{streak}</b></div>
          <div className="chip" id="chip-xp" title="Experience points"><span>⭐</span><b>{xp}</b></div>
          <label className="level-pick"><span>Level</span>
            <select value={level} onChange={(e) => onLevel(e.target.value)}>
              <option>A1</option><option>A2</option><option>B1</option><option>B2</option>
            </select>
          </label>
          {voice.stt && (
            <button className={"icon-btn" + (handsFree ? " on" : "")} title="Hands-free conversation: speak and the tutor speaks back"
                    onClick={onHandsFree}>🎧</button>
          )}
          <button className="icon-btn" title="Toggle theme" onClick={onTheme}>{themeIcon}</button>
          <button className="btn-soft" onClick={() => setProgressOpen(true)}>My Progress</button>
          <button className="btn-soft" onClick={onLogout} title={name ? `Logged in as ${name}` : ""}>Log out</button>
          <span className={"status " + status.cls}><span className="dot" />{status.text}</span>
        </div>
      </header>

      <div className="workspace">
        <nav className="sidebar">
          {MODES.map((m) => (
            <button key={m.key} className={"side-item" + (m.key === mode ? " active" : "")}
                    onClick={() => changeMode(m.key)} title={m.hint}>
              <span className="side-emoji">{m.emoji}</span>
              <span className="side-label">{m.label}</span>
            </button>
          ))}
        </nav>

        <div className="main-col">
          <main className="chat" ref={chatRef}>
            {messages.length === 0 ? (
              <div className="welcome">
                <div className="welcome-emoji">{info.emoji}</div>
                <div className="welcome-title">{info.title}</div>
                <div className="welcome-hint">{info.hint}</div>
                {handsFree && voice.stt && <div className="welcome-hint" style={{ marginTop: 8 }}>🎧 Hands-free is on — tap 🎤 and just talk.</div>}
              </div>
            ) : messages.map((m) => (
              <Bubble key={m.id} msg={m} onSpeak={handleSpeak} speaking={speakingId === m.id} canSpeak={voice.tts} />
            ))}
          </main>

          <form className="composer" onSubmit={send}>
            {voice.stt && (
              <button type="button" className={"mic-btn" + (recording ? " recording" : "")} title={micTitle}
                      disabled={transcribing} onClick={onMic}>
                {transcribing ? "…" : recording ? "⏹" : "🎤"}
              </button>
            )}
            <textarea rows="1" placeholder={recording ? "Listening…" : transcribing ? "Transcribing…" : info.ph}
                      value={input} disabled={!ready}
                      onChange={(e) => setInput(e.target.value)} onKeyDown={onKeyDown} />
            <button id="send" type="submit" disabled={!ready}>Send</button>
          </form>
        </div>
      </div>

      {progressOpen && <ProgressDrawer api={api} onClose={() => setProgressOpen(false)} />}
    </>
  );
}

// A single stat in the progress grid (emoji + number + label).
function StatTile({ emoji, num, label }) {
  return (
    <div className="stat"><div className="stat-emoji">{emoji}</div>
      <div><div className="stat-num">{num ?? 0}</div><div className="stat-label">{label}</div></div>
    </div>
  );
}

// Slide-over panel showing stats plus tabbed lists of mistakes / words / lessons.
function ProgressDrawer({ api, onClose }) {
  const [stats, setStats] = useState({});
  const [tab, setTab] = useState("mistakes");
  const [items, setItems] = useState(null);

  // Load the headline stats once when the drawer opens.
  useEffect(() => { api.getStats().then(setStats).catch(() => setStats({})); }, []);
  // (Re)load the list for the active tab whenever it changes.
  useEffect(() => {
    setItems(null);
    const load = tab === "mistakes" ? api.getMistakes() : tab === "vocabulary" ? api.getVocabulary() : api.getLessons();
    load.then(setItems).catch(() => setItems([]));
  }, [tab]);

  return (
    <>
      <div className="overlay" onClick={onClose} />
      <aside className="panel">
        <div className="panel-head"><h2>My Progress</h2><button className="icon-btn" onClick={onClose}>✕</button></div>
        <div className="stats-grid">
          <StatTile emoji="🔥" num={stats.streak_days} label="Day streak" />
          <StatTile emoji="⭐" num={stats.xp} label="XP" />
          <StatTile emoji="📚" num={stats.words_learned} label="Words" />
          <StatTile emoji="📝" num={stats.mistakes} label="Mistakes" />
          <StatTile emoji="🔁" num={stats.due_reviews} label="To review" />
          <StatTile emoji="💬" num={stats.sessions} label="Sessions" />
        </div>
        <nav className="panel-tabs">
          {["mistakes", "vocabulary", "lessons"].map((t) => (
            <button key={t} className={"tab" + (t === tab ? " active" : "")} onClick={() => setTab(t)}>
              {t === "mistakes" ? "Mistakes" : t === "vocabulary" ? "Words" : "Lessons"}
            </button>
          ))}
        </nav>
        <div className="panel-body">
          {items === null ? <p className="empty">Loading…</p> : <ProgressItems tab={tab} items={items} />}
        </div>
      </aside>
    </>
  );
}

// Renders the active progress tab's list, with a distinct layout per tab.
function ProgressItems({ tab, items }) {
  if (!items.length) return <p className="empty">Nothing here yet — keep practicing!</p>;
  if (tab === "mistakes")
    return items.map((m, i) => (
      <div className="item" key={i}>
        <div className="item-bad">✗ {m.original_sentence}</div>
        <div className="item-good">✓ {m.corrected_sentence}</div>
        {m.explanation && <div className="item-note">{m.explanation}</div>}
        <div className="item-meta">{m.mistake_type || "other"} · level {m.student_level} · reviewed {m.review_count}×</div>
      </div>
    ));
  if (tab === "vocabulary")
    return items.map((w, i) => (
      <div className="item" key={i}>
        <div className="item-good"><strong>{w.word}</strong><span className="badge">{w.level}</span></div>
        {w.definition && <div className="item-note">{w.definition}</div>}
        {w.example && <div className="item-meta">e.g. {w.example}</div>}
      </div>
    ));
  return items.map((l, i) => (
    <div className="item" key={i}>
      <div className="item-good">{l.topic}{l.level ? `  (${l.level})` : ""}</div>
      {(l.rules || []).map((r, j) => (
        <div key={j}><div className="item-note">• {r.rule}</div>{r.example && <div className="item-meta">   {r.example}</div>}</div>
      ))}
    </div>
  ));
}
