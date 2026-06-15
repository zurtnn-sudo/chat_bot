import React, { useState } from "react";
import { authenticate } from "./api.js";

// Login/register form: collects server + credentials and reports success via onAuth.
export default function Login({ defaultServer, onAuth }) {
  const [server, setServer] = useState(defaultServer);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [mode, setMode] = useState("login"); // "login" | "register"
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Authenticate against the server; on success hand the token + cleaned URL up to onAuth.
  async function submit(e) {
    e.preventDefault();
    if (!username.trim() || !password) return;
    setBusy(true);
    setError("");
    try {
      const data = await authenticate(server, mode, username.trim(), password);
      onAuth(data, server.replace(/\/+$/, ""));
    } catch (err) {
      setError(err.message || "Could not connect to the server.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-wrap">
      <form className="login-card" onSubmit={submit}>
        <div className="login-brand"><span aria-hidden="true">🦉</span> English Tutor</div>
        <p className="login-sub">{mode === "login" ? "Sign in to practice" : "Create your account"}</p>

        <label className="field">
          <span>Server</span>
          <input value={server} onChange={(e) => setServer(e.target.value)} placeholder="http://127.0.0.1:8765" />
        </label>
        <label className="field">
          <span>Username</span>
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoFocus />
        </label>
        <label className="field">
          <span>Password</span>
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>

        {error && <div className="login-error">{error}</div>}

        <button className="btn-primary" type="submit" disabled={busy}>
          {busy ? "Please wait…" : mode === "login" ? "Log in" : "Create account"}
        </button>
        <button type="button" className="link-btn" onClick={() => { setMode(mode === "login" ? "register" : "login"); setError(""); }}>
          {mode === "login" ? "Need an account? Register" : "Have an account? Log in"}
        </button>
      </form>
    </div>
  );
}
