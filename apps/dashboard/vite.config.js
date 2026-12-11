import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fastapiGateway } from './fastapi-proxy.js';

export default defineConfig(({ mode, command }) => {
  const env = { ...loadEnv(mode, process.cwd(), ''), ...process.env };
  const native = env.VITE_DASHBOARD_BACKEND === 'fastapi';
  return {
    plugins: [react(), tailwindcss(), ...(native && command === 'serve' ? [fastapiGateway({
      target: env.DASHBOARD_FASTAPI_URL || 'http://127.0.0.1:8000', token: env.DASHBOARD_OPERATOR_TOKEN,
    })] : [])],
    server: { host: '127.0.0.1', port: 5174 },
  };
});
