// At most one step in flight. The next clock reading includes any missed ticks.
export function createMotionRunner() {
    let worker, cachedRoute, pending, timeout;
    function close() {
        clearTimeout(timeout);
        worker?.terminate();
        worker = cachedRoute = pending = null;
    }
    function fallback() {
        const apply = pending;
        close();
        apply?.(null);
    }
    if (typeof globalThis.window?.Worker === "function") {
        try {
            worker = new window.Worker(new URL("./motion-worker.js", import.meta.url), { type: "module" });
            worker.onerror = worker.onmessageerror = fallback;
            worker.onmessage = ({ data }) => {
                if (data?.version !== 1 || !data.motion) return fallback();
                clearTimeout(timeout);
                const apply = pending;
                pending = null;
                apply?.(data.motion);
            };
        } catch {
            close();
        }
    }
    return {
        close,
        get busy() { return !!pending; },
        run(route, input, apply) {
            if (!worker) return apply(null);
            pending = apply;
            timeout = setTimeout(fallback, 1500);
            try {
                worker.postMessage({ version: 1, input, route: cachedRoute === route ? undefined : route });
                cachedRoute = route;
            } catch {
                fallback();
            }
        }
    };
}
