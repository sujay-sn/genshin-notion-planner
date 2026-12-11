import { cloudflare } from "@cloudflare/vite-plugin";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), cloudflare()],
  server: {
    // "localhost" can resolve to ::1 only, which Docker Desktop's host.docker.internal
    // can't reach. IPv4 loopback works for the browser, gplanner and the n8n container
    // alike, and still keeps the dev server off the network.
    host: "127.0.0.1",
    // Vite refuses unknown Host headers. The guides-match workflow in Docker calls
    // http://host.docker.internal:5173, so that one name is allowed too.
    allowedHosts: ["host.docker.internal"],
  },
});
