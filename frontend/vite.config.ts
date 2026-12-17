import { defineConfig, loadEnv, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

function basename(fileName: string): string {
  return fileName.slice(fileName.lastIndexOf("/") + 1);
}

function legacyAssetAliases(): Plugin {
  return {
    name: "itam-legacy-asset-aliases",
    apply: "build",
    generateBundle(_options, bundle) {
      const entries = Object.values(bundle).filter((item) => item.type === "chunk");
      const main = entries.find((item) => item.isEntry && item.name === "index");
      const admin = entries.find((item) => !item.isEntry && item.name === "AdminView");
      const stylesheet = Object.values(bundle).find(
        (item) =>
          item.type === "asset" &&
          item.fileName.startsWith("assets/index-") &&
          item.fileName.endsWith(".css")
      );

      if (main) {
        this.emitFile({
          type: "asset",
          fileName: "assets/index.js",
          source: `import "./${basename(main.fileName)}";\n`
        });
      }
      if (admin) {
        this.emitFile({
          type: "asset",
          fileName: "assets/AdminView.js",
          source: `export { AdminView } from "./${basename(admin.fileName)}";\n`
        });
      }
      if (stylesheet) {
        this.emitFile({
          type: "asset",
          fileName: "assets/index.css",
          source: `@import "./${basename(stylesheet.fileName)}";\n`
        });
      }
    }
  };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "");
  return {
    base: env.VITE_BASE_PATH || "/app/",
    plugins: [react(), legacyAssetAliases()],
    server: {
      host: "0.0.0.0",
      port: 5173,
      strictPort: true,
      proxy: {
        "/api": env.VITE_DEV_API_TARGET || "http://127.0.0.1:8000",
        "/health": "http://127.0.0.1:8000"
      }
    },
    build: {
      outDir: "dist",
      sourcemap: false,
      rolldownOptions: { input: { index: 'index.html', credit: 'credit.html' } }
    }
  };
});
