/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_USE_MOCK?: string;
  readonly VITE_API_BASE_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}

declare const __HAS_LOCAL_MODEL_HEALTH__: boolean;
declare const __HAS_LOCAL_MODEL_API__: boolean;
declare const __LOCAL_MODEL_NAME__: string;
declare const __LOCAL_MODEL_TIMEOUT_MS__: number;
declare const __LOCAL_MODEL_TEMPERATURE__: number;
