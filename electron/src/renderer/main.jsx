import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import "./styles.css";

// Renderer entry point: mount the React app into the #root element.
createRoot(document.getElementById("root")).render(<App />);
