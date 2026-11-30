// Research adapter for a local HTTP fixture. It never discovers credentials or executes tools.
import { stream } from "@earendil-works/pi-ai/api/openai-completions";
import { open, realpath, stat } from "node:fs/promises";
import { relative, resolve, sep, extname } from "node:path";

const emit = (event) => process.stdout.write(JSON.stringify(event) + "\n");
const flags = ["-p", "--mode", "json", "--no-session", "--no-skills", "--no-rules",
  "--no-tools", "--no-title", "--no-extensions", "--no-lsp", "--model", "fixture/inkpad"];
const finalInstruction = "Follow the attached Centaur request. Return only the required JSON.";
const model = {
  id: "inkpad", name: "Local fixture", api: "openai-completions", provider: "fixture",
  reasoning: false, input: ["text", "image"], contextWindow: 65536, maxTokens: 8192,
  cost: {input: 0, output: 0, cacheRead: 0, cacheWrite: 0},
};
let failure = "input";
let timedOut = false;
const control = new AbortController();
const cancel = () => control.abort();
process.on("SIGINT", cancel);
process.on("SIGTERM", cancel);
const deadline = setTimeout(() => {timedOut = true; cancel();}, 90000);

async function attachment(arg, roots) {
  if (!arg.startsWith("@")) throw Error();
  const path = await realpath(arg.slice(1));
  if (!roots.some(root => {const rel = relative(root, path); return rel && rel !== ".." && !rel.startsWith(".." + sep) && !rel.startsWith(sep);})) throw Error();
  const file = await open(path, "r");
  try {
    const stats = await file.stat();
    if (!stats.isFile() || stats.size > 8 * 1024 * 1024) throw Error();
    const bytes = await file.readFile();
    const ext = extname(path).toLowerCase();
    if (ext === ".txt") return {type: "text", text: bytes.toString("utf8")};
    const mimeType = ({".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"})[ext];
    if (!mimeType) throw Error();
    return {type: "image", data: bytes.toString("base64"), mimeType};
  } finally {
    await file.close();
  }
}

try {
  if (process.argv[2] === "--version" && process.argv.length === 3) {
    console.log("centaur-pi-experiment/1");
  } else {
    const args = process.argv.slice(2);
    if (!flags.every((flag, i) => args[i] === flag) || args.at(-1) !== finalInstruction) throw Error();
    const files = args.slice(flags.length, -1);
    if (!files.length || files.length > 6) throw Error();
    const roots = [await realpath(resolve(".centaur"))];
    if (process.env.BENCH_PRIVATE) roots.push(await realpath(process.env.BENCH_PRIVATE));
    // Centaur stages verified raster references in a QTemporaryDir outside the project.
    // The test launcher supplies a dedicated private directory for this process family.
    if (process.env.CENTAUR_FIXTURE_STAGING) {
      const staging = await realpath(process.env.CENTAUR_FIXTURE_STAGING);
      const meta = await stat(staging);
      if (!meta.isDirectory() || meta.uid !== process.getuid() || (meta.mode & 0o077)) throw Error();
      roots.push(staging);
    }
    const content = [];
    for (const file of files) content.push(await attachment(file, roots));
    content.push({type:"text", text:finalInstruction});
    const port = Number(process.env.CENTAUR_FIXTURE_PORT);
    if (!Number.isInteger(port) || port < 1 || port > 65535) throw Error();
    emit({type:"session"});
    failure = "provider";
    const events = stream({...model, baseUrl: "http://127.0.0.1:" + port + "/v1"},
      {messages:[{role:"user", content, timestamp:Date.now()}]}, {
        apiKey:"disposable-fixture", signal:control.signal, maxRetries:0, timeoutMs:85000,
        fetch:async (url, init) => {
          const response = await fetch(url, {...init, redirect:"error"});
          if ([401,403].includes(response.status)) failure = "authentication";
          else if (response.status === 429) failure = "rate_limit";
          else if (response.status >= 500) failure = "provider_unavailable";
          return response;
        },
      });
    let complete = false;
    let answerBytes = 0;
    for await (const e of events) {
      if (["text_start","text_delta","thinking_start","thinking_delta"].includes(e.type)) {
        const update = {type:e.type};
        if (e.type === "text_delta") {
          answerBytes += Buffer.byteLength(e.delta);
          if (answerBytes > 256 * 1024) {cancel(); throw Error();}
          update.delta = e.delta;
        }
        emit({type:"message_update", assistantMessageEvent:update});
      } else if (e.type === "done") {
        if (e.reason !== "stop" || e.message.content.some(c => !["thinking","text"].includes(c.type))) throw Error();
        const text = e.message.content.filter(c => c.type === "text").map(c => ({type:"text",text:c.text}));
        emit({type:"message_end", message:{role:"assistant",provider:model.provider,model:model.id,stopReason:"stop",content:text}});
        emit({type:"agent_end"});
        complete = true;
      } else if (e.type === "error") throw Error();
    }
    if (!complete) throw Error();
  }
} catch {
  const stopReason = control.signal.aborted ? "aborted" : "error";
  const category = timedOut ? "timeout" : control.signal.aborted ? "cancelled" : failure;
  emit({type:"message_end", message:{role:"assistant", stopReason, errorMessage:category, content:[]}});
  process.exitCode = 1;
} finally {
  clearTimeout(deadline);
}
