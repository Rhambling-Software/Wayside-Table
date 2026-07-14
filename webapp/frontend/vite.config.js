import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react({ jsxRuntime: "automatic" })],
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/test/setup.js",
  },
  server: {
    port: 5173,
    allowedHosts: process.env.VITE_ALLOWED_HOSTS
      ? process.env.VITE_ALLOWED_HOSTS.split(",").map((h) => h.trim())
      : [],
    proxy: {
      // Proxy API requests and concrete backend auth endpoints in development.
      // Keep frontend routes like /auth-error in the SPA instead of sending
      // them to FastAPI.
      "/api": {
        target: "http://backend:8000",
        changeOrigin: true,
      },
      "/public": {
        target: "http://backend:8000",
        changeOrigin: true,
      },
      "^/auth/(login|callback|logout|link)": {
        target: "http://backend:8000",
        changeOrigin: true,
      },
    },
  },
});
