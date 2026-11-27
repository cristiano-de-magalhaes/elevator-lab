import { defineConfig } from "vite";

export default defineConfig({
  base: "./",                    // works on GitHub Pages under /<repo>/
  worker: { format: "es" },
  build: { target: "es2022" },
});
