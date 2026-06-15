import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Builds the renderer SPA to electron/dist; base "./" so Electron can load the
// bundle over file:// with relative asset paths.
export default defineConfig({
  base: "./",
  build: { outDir: "dist", emptyOutDir: true },
  plugins: [react()],
});
