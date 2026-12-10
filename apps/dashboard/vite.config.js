import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import { fastapiGateway } from "./fastapi-proxy.js";

export default defineConfig(({ mode, command }) => {
  const env = { ...loadEnv(mode, process.cwd(), ""), ...process.env };
  const fastapi = env.VITE_DASHBOARD_BACKEND === "fastapi";
  return {
    plugins: [react(), ...(fastapi && command === "serve" ? [fastapiGateway({
      target: env.DASHBOARD_FASTAPI_URL || "http://127.0.0.1:8000",
      token: env.DASHBOARD_OPERATOR_TOKEN,
    })] : [])],
    server: {
      host: fastapi ? "127.0.0.1" : "0.0.0.0",
      port: 5174,
      proxy: fastapi ? {} : {
        "/api": {
          target: "http://server:4000",
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/api/, ""),
        },
      },
    },
  };
});
