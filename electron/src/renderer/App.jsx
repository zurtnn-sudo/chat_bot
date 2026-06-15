import React, { useEffect, useState } from "react";
import Login from "./Login.jsx";
import Tutor from "./Tutor.jsx";
import { applyTheme } from "./theme.js";

const SERVER_KEY = "tutor-server";
const TOKEN_KEY = "tutor-token";
const NAME_KEY = "tutor-name";
const DEFAULT_SERVER = "http://127.0.0.1:8765";

// Root component: holds the server/token/name session in localStorage and shows
// the Login screen until authenticated, then the Tutor.
export default function App() {
  const [serverUrl, setServerUrl] = useState(localStorage.getItem(SERVER_KEY) || DEFAULT_SERVER);
  const [token, setToken] = useState(localStorage.getItem(TOKEN_KEY) || "");
  const [name, setName] = useState(localStorage.getItem(NAME_KEY) || "");

  // Apply the saved (or OS-default) theme once on mount.
  useEffect(() => { applyTheme(); }, []);

  // Persist the successful login (token + server + display name) and enter the app.
  function onAuth(data, server) {
    localStorage.setItem(SERVER_KEY, server);
    localStorage.setItem(TOKEN_KEY, data.token);
    localStorage.setItem(NAME_KEY, data.display_name || "");
    setServerUrl(server);
    setName(data.display_name || "");
    setToken(data.token);
  }

  // Clear the token (keep server/name) so the Login screen reappears.
  function logout() {
    localStorage.removeItem(TOKEN_KEY);
    setToken("");
  }

  if (!token) return <Login defaultServer={serverUrl} onAuth={onAuth} />;
  return <Tutor serverUrl={serverUrl} token={token} name={name} onLogout={logout} />;
}
