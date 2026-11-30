// Static frontend export for the Tauri WebView.
//
// Next.js 16 no longer accepts `next build --config`; it discovers
// `next.config.ts` from the build root instead. We build from a temporary root
// inside the (gitignored) frontend cache that copies the sources and installs
// the desktop config there. `frontend/next.config.ts` is never modified.

import { execFileSync } from "node:child_process";
import { copyFileSync, cpSync, existsSync, mkdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const frontendDir = join(repoRoot, "frontend");
const workDir = join(frontendDir, ".desktop-export");
const outputDir = join(frontendDir, "out");

rmSync(workDir, { recursive: true, force: true });
mkdirSync(workDir, { recursive: true });

try {
  for (const name of ["app", "components", "lib", "public"]) {
    cpSync(join(frontendDir, name), join(workDir, name), { recursive: true });
  }
  for (const name of ["tsconfig.json", "next-env.d.ts"]) {
    const source = join(frontendDir, name);
    if (existsSync(source)) copyFileSync(source, join(workDir, name));
  }
  symlinkSync(join(frontendDir, "node_modules"), join(workDir, "node_modules"), "junction");

  const desktopConfig = readFileSync(join(frontendDir, "next.desktop.config.ts"), "utf8").replace(
    /from\s+["']\.\/next\.config["']/g,
    'from "../next.config"',
  );
  writeFileSync(join(workDir, "next.config.ts"), desktopConfig);

  execFileSync(process.execPath, [join(frontendDir, "node_modules", "next", "dist", "bin", "next"), "build"], {
    cwd: workDir,
    env: { ...process.env, NEXT_PUBLIC_API_URL: "http://127.0.0.1:8123/api/v1" },
    stdio: "inherit",
  });

  rmSync(outputDir, { recursive: true, force: true });
  cpSync(join(workDir, "out"), outputDir, { recursive: true });
  console.log(`[desktop] static export written to ${outputDir}`);
} finally {
  rmSync(workDir, { recursive: true, force: true });
}
