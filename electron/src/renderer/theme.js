// Light/dark theme with OS default; persisted in localStorage.
const KEY = "tutor-theme";

// Turn a stored preference into a concrete "light"/"dark"; "auto" follows the OS.
function resolve(mode) {
  if (mode === "light" || mode === "dark") return mode;
  const dark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  return dark ? "dark" : "light";
}

// Write the resolved theme onto <html data-theme> so the CSS variables switch.
export function applyTheme() {
  document.documentElement.setAttribute("data-theme", resolve(localStorage.getItem(KEY) || "auto"));
}

// The theme currently in effect (used to pick the sun/moon icon).
export function currentTheme() {
  return resolve(localStorage.getItem(KEY) || "auto");
}

// Flip between light and dark, persist the choice, and apply it immediately.
export function toggleTheme() {
  const next = currentTheme() === "dark" ? "light" : "dark";
  localStorage.setItem(KEY, next);
  document.documentElement.setAttribute("data-theme", next);
  return next;
}
