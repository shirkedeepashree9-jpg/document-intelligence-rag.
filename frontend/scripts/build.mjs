import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const cwd = fileURLToPath(new URL("../", import.meta.url));
const css = process.env.NOVA_TAILWIND || "./.tools/tailwindcss";
const development = process.argv.includes("--dev");

function run(command, args) {
  const result = spawnSync(command, args, { cwd, stdio: "inherit" });
  if (result.error) {
    console.error(result.error.message);
    process.exit(1);
  }
  if (result.status !== 0) process.exit(result.status ?? 1);
}

run(css, ["-c", "tailwind.config.cjs", "-i", "./src/styles.css", "-o", "./src/tailwind.generated.css", ...(development ? [] : ["--minify"])]);
if (development) {
  run(process.execPath, ["node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--strictPort"]);
} else {
  run(process.execPath, ["node_modules/typescript/bin/tsc", "--noEmit"]);
  run(process.execPath, ["node_modules/vite/bin/vite.js", "build"]);
}
