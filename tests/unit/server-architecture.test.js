import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { assertEqual } from "../helpers/test-harness.js";

const PROJECT_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");

export const suite = {
    name: "server-architecture",
    tests: [
        {
            name: "npm starts Python Web without a JavaScript HTTP server",
            run() {
                const manifest = JSON.parse(fs.readFileSync(path.join(PROJECT_ROOT, "package.json"), "utf8"));
                assertEqual(manifest.scripts.start, "node scripts/start-python.js");
                assertEqual(manifest.scripts["start:legacy"], undefined);
                const wrapper = fs.readFileSync(path.join(PROJECT_ROOT, "scripts/start-python.js"), "utf8");
                assertEqual(wrapper.includes("scripts/start-rider.py"), true);
                assertEqual(wrapper.includes("node:http"), false);
                assertEqual(wrapper.includes("node:sqlite"), false);
            }
        }
    ]
};
