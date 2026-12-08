import { defineConfig } from "vite";

const backend = process.env.NOVA_WEB_API_URL || "http://127.0.0.1:8000";
const proxy = { "/health": backend, "/api": backend };

export default defineConfig({ server: { proxy }, preview: { proxy } });
