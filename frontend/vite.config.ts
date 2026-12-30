import http from "node:http";
import https from "node:https";
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

function makeProxyAgent(origin: string, timeoutMs: number) {
  const isHttps = origin.startsWith("https:");
  return isHttps
    ? new https.Agent({ family: 4, keepAlive: false, timeout: timeoutMs })
    : new http.Agent({ family: 4, keepAlive: false, timeout: timeoutMs });
}

export default defineConfig(({ mode }) => {
  const cwd = process.cwd();
  const baseEnv = loadEnv(mode, cwd, "VITE_");
  const useLocalAgent = (baseEnv.VITE_USE_MOCK ?? "true") !== "false";

  const proxy: Record<string, object> = {};
  let hasHealth = false;
  let hasApi = false;
  let modelName = "";
  let timeoutMs = 90_000;
  let temperature = 0;

  // Chỉ đọc LOCAL_MODEL_* từ .env và mở proxy khi VITE_USE_MOCK=true.
  // Khi VITE_USE_MOCK=false (nối backend thật), hoàn toàn không gắn proxy cục bộ.
  if (useLocalAgent) {
    const localEnv = loadEnv(mode, cwd, "LOCAL_MODEL_");
    const healthUrl = localEnv.LOCAL_MODEL_HEALTH_URL?.trim();
    const apiUrl = localEnv.LOCAL_MODEL_API_URL?.trim();
    const apiKey = localEnv.LOCAL_MODEL_API_KEY?.trim();

    // Chỉ gắn Authorization header ở tầng Vite dev proxy (Node.js) để key không bao giờ lọt vào trình duyệt / bundle.
    const authHeaders: Record<string, string> = apiKey
      ? { Authorization: `Bearer ${apiKey}` }
      : {};

    if (localEnv.LOCAL_MODEL_NAME?.trim()) {
      modelName = localEnv.LOCAL_MODEL_NAME.trim();
    }
    if (localEnv.LOCAL_MODEL_TIMEOUT_MS) {
      const n = Number(localEnv.LOCAL_MODEL_TIMEOUT_MS);
      if (Number.isFinite(n) && n > 0) timeoutMs = n;
    }
    if (localEnv.LOCAL_MODEL_TEMPERATURE !== undefined && localEnv.LOCAL_MODEL_TEMPERATURE !== "") {
      const t = Number(localEnv.LOCAL_MODEL_TEMPERATURE);
      if (Number.isFinite(t)) temperature = t;
    }

    let derivedOrigin = "";
    if (healthUrl) {
      const parsed = new URL(healthUrl);
      derivedOrigin = parsed.origin;
      const cleanPath = parsed.pathname.replace(/\/{2,}/g, "/");
      proxy["/__local_model_health"] = {
        target: parsed.origin,
        changeOrigin: true,
        headers: authHeaders,
        agent: makeProxyAgent(parsed.origin, timeoutMs),
        timeout: timeoutMs,
        proxyTimeout: timeoutMs,
        rewrite: () => `${cleanPath}${parsed.search}`,
      };
      hasHealth = true;
    }

    const apiOrigin = apiUrl ? new URL(apiUrl).origin : derivedOrigin;
    if (apiOrigin) {
      proxy["/__local_model_api"] = {
        target: apiOrigin,
        changeOrigin: true,
        headers: authHeaders,
        agent: makeProxyAgent(apiOrigin, timeoutMs),
        timeout: timeoutMs,
        proxyTimeout: timeoutMs,
        rewrite: (p: string) => p.replace(/^\/__local_model_api/, ""),
      };
      hasApi = true;
    }
  }

  return {
    plugins: [react(), tailwindcss()],
    define: {
      __HAS_LOCAL_MODEL_HEALTH__: JSON.stringify(hasHealth),
      __HAS_LOCAL_MODEL_API__: JSON.stringify(hasApi),
      __LOCAL_MODEL_NAME__: JSON.stringify(modelName),
      __LOCAL_MODEL_TIMEOUT_MS__: JSON.stringify(timeoutMs),
      __LOCAL_MODEL_TEMPERATURE__: JSON.stringify(temperature),
    },
    server: {
      port: 5173,
      strictPort: false,
      proxy,
    },
  };
});
