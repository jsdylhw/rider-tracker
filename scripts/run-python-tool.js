import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { loadPythonRuntime, validatePython } from "./python-runtime.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const runtime = validatePython(loadPythonRuntime(root), root);
const result = spawnSync(runtime.executable, ["scripts/run-tool.py", ...process.argv.slice(2)], {
    cwd: root, env: runtime.env, stdio: "inherit"
});
if (result.error) throw result.error;
process.exitCode = result.status ?? 1;
