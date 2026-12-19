export function splitCheckpoint(snapshot) {
    const { route, records, ...session } = snapshot.session;
    return { route, records, header: { ...snapshot, session, count: records.length } };
}

export function joinCheckpoint(header, parts) {
    if (header?.version !== 2) return header ?? null;
    const [route, ...batches] = parts;
    const records = batches.flat();
    if (!route || records.length !== header.count) throw new Error("Incomplete ride checkpoint");
    return { ...header, session: { ...header.session, route, records } };
}

// One transaction per checkpoint. IndexedDB preserves typed arrays and leaves
// the previous checkpoint intact on quota or write failure.
export function createRideRecoveryStore() {
    let connection;
    const held = new Map();

    // Web Locks are released by the browser even if the tab crashes.
    function claim(startedAt) {
        if (!navigator.locks || held.has(startedAt)) return Promise.resolve(true);
        return new Promise((resolve, reject) => {
            navigator.locks.request(`rider-ride:${startedAt}`, { ifAvailable: true }, lock => {
                resolve(!!lock);
                if (lock) return new Promise(release => held.set(startedAt, release));
            }).catch(reject);
        });
    }
    function release(startedAt) {
        held.get(startedAt)?.();
        held.delete(startedAt);
        saved.delete(startedAt);
    }
    async function transact(mode, operation) {
        connection ??= new Promise((resolve, reject) => {
            const open = indexedDB.open("rider-ride-recovery", 2);
            open.onupgradeneeded = event => {
                if (event.oldVersion < 1) open.result.createObjectStore("rides");
                open.result.createObjectStore("parts");
            };
            open.onsuccess = () => resolve(open.result);
            open.onerror = () => reject(open.error);
        });
        const db = await connection;
        return new Promise((resolve, reject) => {
            const tx = db.transaction(["rides", "parts"], mode);
            tx.onabort = () => reject(tx.error);
            try {
                const result = operation(tx.objectStore("rides"), tx.objectStore("parts"));
                tx.oncomplete = () => resolve(result?.());
            } catch (error) {
                tx.abort();
                reject(error);
            }
        });
    }
    const range = key => IDBKeyRange.bound([key, 0], [key, Infinity]);
    const saved = new Map();
    return {
        claim,
        release,
        async latest() {
            const { header, parts } = await transact("readonly", (rides, chunks) => {
                const cursor = rides.openCursor(null, "prev");
                let header, request;
                cursor.onsuccess = () => {
                    header = cursor.result?.value;
                    if (header?.version === 2) request = chunks.getAll(range(cursor.result.key));
                };
                return () => ({ header, parts: request?.result });
            });
            return joinCheckpoint(header, parts);
        },
        async save(snapshot) {
            const { route, records, header } = splitCheckpoint(snapshot);
            const { startedAt } = header.session;
            const { count } = header;
            await transact("readwrite", (rides, parts) => {
                const prior = saved.get(startedAt);
                const offset = prior?.records === records ? prior.count : 0;
                if (!offset) parts.delete(range(startedAt));
                if (prior?.route !== route || !offset) parts.put(route, [startedAt, 0]);
                if (count > offset) parts.put(records.slice(offset, count), [startedAt, offset + 1]);
                rides.put(header, startedAt);
                return () => saved.set(startedAt, { records, route, count });
            });
        },
        async remove(startedAt) {
            await transact("readwrite", (rides, parts) => {
                rides.delete(startedAt);
                parts.delete(range(startedAt));
                return () => saved.delete(startedAt);
            });
        }
    };
}
