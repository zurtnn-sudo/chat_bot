// Thin-client API: talks to a configurable server URL with a bearer token.

// Log in or register against the server; resolves to { token, user_id, display_name }.
export async function authenticate(serverUrl, mode, username, password) {
  // mode = "login" | "register"
  const base = serverUrl.replace(/\/+$/, "");
  const res = await fetch(`${base}/auth/${mode}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Server error ${res.status}`);
  return data; // { token, user_id, display_name }
}

// Build an API client bound to one server + bearer token; returns the endpoint methods.
export function makeApi(serverUrl, token) {
  const base = serverUrl.replace(/\/+$/, "");
  const auth = token ? { Authorization: `Bearer ${token}` } : {};

  // Authenticated GET helper; surfaces 401 as "unauthorized" so callers can log out.
  async function jget(path) {
    const res = await fetch(`${base}${path}`, { headers: auth });
    if (res.status === 401) throw new Error("unauthorized");
    if (!res.ok) throw new Error(`Server error ${res.status}`);
    return res.json();
  }

  return {
    base,
    runtime: () => jget("/runtime"),
    getSettings: () => jget("/settings"),
    putSettings: (s) =>
      fetch(`${base}/settings`, {
        method: "PUT",
        headers: { ...auth, "Content-Type": "application/json" },
        body: JSON.stringify(s),
      }).then((r) => r.json()),
    getStats: () => jget("/stats"),
    getMistakes: () => jget("/mistakes"),
    getVocabulary: () => jget("/vocabulary"),
    getLessons: () => jget("/lessons"),

    // Voice: send a recorded audio blob, get back the transcribed English text.
    async stt(blob) {
      const fd = new FormData();
      fd.append("file", blob, "speech.webm"); // browser sets multipart Content-Type + boundary
      const res = await fetch(`${base}/stt`, { method: "POST", headers: auth, body: fd });
      if (res.status === 401) throw new Error("unauthorized");
      if (!res.ok) throw new Error(`STT error ${res.status}`);
      const data = await res.json();
      return data.text || "";
    },

    // Voice: synthesize spoken audio for some text; returns a playable Blob.
    async tts(text) {
      const res = await fetch(`${base}/tts`, {
        method: "POST",
        headers: { ...auth, "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      if (res.status === 401) throw new Error("unauthorized");
      if (!res.ok) throw new Error(`TTS error ${res.status}`);
      return res.blob();
    },

    // Streaming chat over SSE. Calls onEvent(ev) per event.
    async chatStream(payload, onEvent) {
      const res = await fetch(`${base}/chat/stream`, {
        method: "POST",
        headers: { ...auth, "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.status === 401) throw new Error("unauthorized");
      if (!res.ok || !res.body) throw new Error(`Server error ${res.status}`);
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      // Read the byte stream and split it into "\n\n"-delimited SSE frames,
      // buffering partial frames across chunk boundaries.
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let sep;
        while ((sep = buffer.indexOf("\n\n")) >= 0) {
          const frame = buffer.slice(0, sep);
          buffer = buffer.slice(sep + 2);
          if (frame.startsWith("data: ")) onEvent(JSON.parse(frame.slice(6)));
        }
      }
    },
  };
}
