import { spawnSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const result = spawnSync(join(root, ".venv/bin/python"), ["-m", "unittest", "discover", "-s", "tests"], { cwd: root, stdio: "inherit" });
process.exit(result.status ?? 1);
