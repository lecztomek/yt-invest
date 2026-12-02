import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// base "./" => dziala zarowno na GitHub Pages (/yt-invest/) jak i lokalnie
export default defineConfig({
  plugins: [react()],
  base: "./",
});
