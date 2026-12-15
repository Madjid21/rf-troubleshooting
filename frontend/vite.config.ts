import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://localhost:8000" } },
  // ECharts / echarts-gl are large but loaded on demand, only when a timing-advance chart is opened
  build: { chunkSizeWarningLimit: 700 },
});
