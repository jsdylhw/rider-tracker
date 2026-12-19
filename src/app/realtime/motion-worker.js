import { advanceMotion } from "../../domain/ride/ride-motion.js";

let route;
self.onmessage = ({ data }) => {
    if (data.version !== 1) throw new Error("Unsupported ride motion message");
    if (data.route) route = data.route;
    self.postMessage({ version: 1, motion: advanceMotion({ ...data.input, route }) });
};
