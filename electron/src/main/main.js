"use strict";
// Thin client: loads the built React SPA (electron/dist) and connects to a
// user-configured server URL over the LAN. No Python sidecar is spawned here —
// the model + DB run on the central server (see docs/MIGRATION_LAN.md).
const { app, BrowserWindow, session } = require("electron");
const path = require("path");

let mainWindow = null;

// Create the single app window and load the built SPA from disk.
function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1000,
    height: 780,
    title: "English Tutor",
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      // Let the tutor speak its replies: TTS audio is fetched (async) before
      // playing, which drops the click's user-gesture window, so allow audio to
      // play without one. This is a local app, so there's no autoplay-spam risk.
      autoplayPolicy: "no-user-gesture-required",
    },
  });
  mainWindow.removeMenu();
  // dist is at electron/dist; this file is electron/src/main/main.js
  mainWindow.loadFile(path.join(__dirname, "..", "..", "dist", "index.html"));
}

app.whenReady().then(() => {
  // Allow the renderer to use the microphone for voice input. The app is local
  // (loads from file://) so we grant 'media' without an external prompt; all
  // other permissions are denied.
  session.defaultSession.setPermissionRequestHandler((_wc, permission, callback) => {
    callback(permission === "media");
  });
  createWindow();
  // macOS: re-open a window when the dock icon is clicked and none are open.
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

// Quit when every window is closed, except on macOS (apps stay alive there).
app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});
