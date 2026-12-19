import { readFileSync } from "node:fs";
import path from "node:path";
import { parse } from "yaml";

export function loadUnifiedConfig(projectRoot, env = process.env) {
    const configPath = path.resolve(env.RIDER_CONFIG_PATH || path.join(projectRoot, "config.yaml"));
    let raw;
    try {
        raw = readFileSync(configPath, "utf8");
    } catch (error) {
        if (error?.code === "ENOENT") return { configPath, values: {} };
        throw error;
    }
    const values = parse(raw) ?? {};
    if (!isObject(values)) throw new Error(`配置文件必须是 YAML object: ${configPath}`);
    return { configPath, values };
}

function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}
