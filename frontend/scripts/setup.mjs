import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync } from "node:fs";
import { dirname, join, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const tools = join(root, ".tools");
const lock = JSON.parse(readFileSync(join(root, "package-lock.json"), "utf8"));
mkdirSync(tools, { recursive: true });

function fetch(url, file) {
  execFileSync("curl", ["-fLsS", "--retry", "2", url, "-o", file], { stdio: "inherit" });
}

function installPackage(url, destination, version, integrity) {
  const descriptor = join(destination, "package.json");
  if (existsSync(descriptor)) {
    if (JSON.parse(readFileSync(descriptor, "utf8")).version === version) return;
    throw new Error(`Existing dependency version differs at ${destination}`);
  }
  mkdirSync(dirname(destination), { recursive: true });
  const staging = mkdtempSync(join(dirname(destination), ".nova-install-"));
  try {
    const tarball = join(staging, "dependency.tgz");
    const directory = join(staging, "unpacked");
    fetch(url, tarball);
    if (integrity) {
      const [algorithm, expected] = integrity.split("-");
      const found = createHash(algorithm).update(readFileSync(tarball)).digest("base64");
      if (found !== expected) throw new Error(`Integrity mismatch for ${destination}`);
    }
    mkdirSync(directory);
    execFileSync("tar", ["-xzf", tarball, "--strip-components=1", "-C", directory]);
    if (JSON.parse(readFileSync(join(directory, "package.json"), "utf8")).version !== version) {
      throw new Error(`Downloaded dependency version differs for ${destination}`);
    }
    renameSync(directory, destination);
  } finally { rmSync(staging, { recursive: true, force: true }); }
}

const libc = process.platform === "linux" && !process.report.getReport().header.glibcVersionRuntime ? "musl" : "glibc";
for (const [location, detail] of Object.entries(lock.packages)) {
  if (!location) continue;
  if (detail.os && !detail.os.includes(process.platform)) continue;
  if (detail.cpu && !detail.cpu.includes(process.arch)) continue;
  if (detail.libc && !detail.libc.includes(libc)) continue;
  const destination = resolve(root, location);
  if (!destination.startsWith(join(root, "node_modules") + sep) ||
      !detail.resolved?.startsWith("https://registry.npmjs.org/") || !detail.integrity) {
    throw new Error(`Unsupported locked dependency: ${location}`);
  }
  installPackage(detail.resolved, destination, detail.version, detail.integrity);
}

const cli = join(tools, "tailwindcss");
if (!process.env.NOVA_TAILWIND && !existsSync(cli)) {
  const platform = { darwin: "macos", linux: "linux" }[process.platform];
  if (!platform || !["arm64", "x64"].includes(process.arch)) throw new Error("Provide the Tailwind 3.4.17 standalone CLI with NOVA_TAILWIND.");
  const temporary = mkdtempSync(join(tools, ".nova-tailwind-"));
  const file = join(temporary, "tailwindcss");
  try {
    fetch(`https://github.com/tailwindlabs/tailwindcss/releases/download/v3.4.17/tailwindcss-${platform}-${process.arch}`, file);
    chmodSync(file, 0o755);
    renameSync(file, cli);
  } finally { rmSync(temporary, { recursive: true, force: true }); }
}
if (process.argv.includes("--test-tools")) {
  for (const [name, version] of [["playwright-core", "1.55.1"], ["axe-core", "4.10.3"]]) {
    installPackage(`https://registry.npmjs.org/${name}/-/${name}-${version}.tgz`, join(tools, name), version);
  }
}
