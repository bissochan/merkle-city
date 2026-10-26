import { copyFileSync, mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig, loadEnv, type Plugin } from 'vite';

const here = dirname(fileURLToPath(import.meta.url));

/** Self-host three's Draco decoder: the city glb is Draco-compressed, and no CDN is used. */
function draco(): Plugin {
  return {
    name: 'merkle-city-draco',
    buildStart() {
      const from = resolve(here, 'node_modules/three/examples/jsm/libs/draco/gltf');
      const to = resolve(here, 'public/draco');
      mkdirSync(to, { recursive: true });
      for (const file of ['draco_decoder.js', 'draco_decoder.wasm', 'draco_wasm_wrapper.js']) {
        copyFileSync(resolve(from, file), resolve(to, file));
      }
    },
  };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  return {
    // `/merkle-city/` on GitHub Pages, `/` when the Python server serves the site.
    base: env.VITE_BASE_PATH || '/',
    plugins: [draco()],
    // model-viewer with three.js is one ~1 MB chunk, loaded only when a city is shown.
    build: { chunkSizeWarningLimit: 1100 },
    server: {
      // In development, the API runs on `merkle-city-web` (port 7860).
      proxy: { '/api': 'http://localhost:7860' },
    },
    test: { environment: 'node' },
  };
});
