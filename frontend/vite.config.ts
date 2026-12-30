import fs from "node:fs";
import http from "node:http";
import https from "node:https";
import path from "node:path";
import { defineConfig, loadEnv, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

/** Lưu trace/run/request của chế độ mock xuống ổ đĩa tại `frontend/.local-store/session-state.json` (chỉ dev server). */
function localStorePlugin(cwd: string): Plugin {
  const dir = path.join(cwd, ".local-store");
  const filePath = path.join(dir, "session-state.json");
  const tmpPath = `${filePath}.tmp`;

  return {
    name: "local-mock-disk-store",
    apply: "serve",
    configureServer(server) {
      server.middlewares.use("/__local_store", (req, res) => {
        res.setHeader("Content-Type", "application/json; charset=utf-8");

        if (req.method === "GET") {
          try {
            if (!fs.existsSync(filePath)) {
              res.statusCode = 200;
              res.end(JSON.stringify({ traces: [], runs: {}, requests: {}, idSeq: 1 }));
              return;
            }
            const raw = fs.readFileSync(filePath, "utf-8");
            res.statusCode = 200;
            res.end(raw);
          } catch {
            res.statusCode = 500;
            res.end(JSON.stringify({ error: "STORE_READ_FAILED" }));
          }
          return;
        }

        if (req.method === "PUT") {
          const chunks: Buffer[] = [];
          req.on("data", (c: Buffer) => chunks.push(c));
          req.on("end", () => {
            try {
              const raw = Buffer.concat(chunks).toString("utf-8");
              const parsed = JSON.parse(raw);
              if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
                res.statusCode = 400;
                res.end(JSON.stringify({ error: "STORE_INVALID_PAYLOAD" }));
                return;
              }
              fs.mkdirSync(dir, { recursive: true });
              fs.writeFileSync(tmpPath, raw, "utf-8");
              fs.renameSync(tmpPath, filePath);
              res.statusCode = 200;
              res.end(JSON.stringify({ ok: true }));
            } catch {
              res.statusCode = 500;
              res.end(JSON.stringify({ error: "STORE_WRITE_FAILED" }));
            }
          });
          return;
        }

        if (req.method === "DELETE") {
          try {
            if (fs.existsSync(filePath)) fs.unlinkSync(filePath);
            res.statusCode = 200;
            res.end(JSON.stringify({ ok: true }));
          } catch {
            res.statusCode = 500;
            res.end(JSON.stringify({ error: "STORE_DELETE_FAILED" }));
          }
          return;
        }

        res.statusCode = 405;
        res.end(JSON.stringify({ error: "METHOD_NOT_ALLOWED" }));
      });
    },
  };
}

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
    plugins: useLocalAgent ? [react(), tailwindcss(), localStorePlugin(cwd)] : [react(), tailwindcss()],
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
