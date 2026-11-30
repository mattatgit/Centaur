import {build} from "esbuild";
import {gzipSync} from "node:zlib";

const apis = [
  "openai-responses", "openai-codex-responses", "openai-completions",
  "anthropic-messages", "google-generative-ai",
];
const entries = {
  oneTransport: 'export {stream} from "@earendil-works/pi-ai/api/openai-completions";',
  settingsTransports: apis.map((name, index) =>
    `export {stream as s${index}} from "@earendil-works/pi-ai/api/${name}";`).join("\n"),
  catalogsAndAuth: 'export {builtinModels,builtinProviders} from "@earendil-works/pi-ai/providers/all"; export {registerLazyOAuthFlows} from "@earendil-works/pi-ai/lazy-oauth";',
};

for (const [name, contents] of Object.entries(entries)) {
  const result = await build({
    stdin: {contents, resolveDir: process.cwd()},
    platform: "node", target: "node22", bundle: true, minify: true, format: "esm", write: false,
  });
  const bytes = result.outputFiles[0].contents;
  console.log(JSON.stringify({name, bytes: bytes.length, gzipBytes: gzipSync(bytes).length}));
}
