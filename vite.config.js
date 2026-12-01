import { defineConfig, searchForWorkspaceRoot } from "vite";

export default defineConfig({
  clearScreen: false,
  base: "./",
  server: {
    port: 1420,
    strictPort: true,
    fs: {
      // DEV ONLY: allow serving the autopilot real-pipeline assets
      // via /public_assets/* (junction to experiments/autopilot)
      allow: [
        searchForWorkspaceRoot(process.cwd()),
        "../experiments",
      ],
    },
  },
  build: {
    target: "esnext",
    outDir: "dist",
  },
});
