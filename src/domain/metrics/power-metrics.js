export const DEFAULT_POWER_WINDOW_SECONDS = [3, 10];

export function normalizePowerWindows(powerWindowSeconds) {
    const source = Array.isArray(powerWindowSeconds) && powerWindowSeconds.length > 0
        ? powerWindowSeconds
        : DEFAULT_POWER_WINDOW_SECONDS;

    return [...new Set(source
        .map((value) => Math.round(Number(value)))
        .filter((value) => Number.isFinite(value) && value > 0))]
        .sort((left, right) => left - right);
}

export function summarizePowerMetrics({
    records = [],
    powerWindowSeconds = DEFAULT_POWER_WINDOW_SECONDS
} = {}) {
    const normalizedWindows = normalizePowerWindows(powerWindowSeconds);

    if (!records.length) {
        return {
            averageWatts: 0,
            maxWatts: 0,
            rolling3sWatts: 0,
            rolling10sWatts: 0,
            windows: Object.fromEntries(normalizedWindows.map((windowSeconds) => [`${windowSeconds}s`, 0])),
            normalizedPowerWatts: 0
        };
    }

    let state = createIncrementalPowerState();
    let joules = 0, elapsed = 0, maxWatts = 0;
    const extra = new Map(normalizedWindows.filter(n => n !== 3 && n !== 10)
        .map(n => [n, { samples: [], head: 0, ringSum: 0 }]));
    for (const record of records) {
        const power = normalizeFiniteNumber(record.power) ?? 0;
        maxWatts = Math.max(maxWatts, power);
        const end = normalizeFiniteNumber(record.elapsedSeconds) ?? elapsed + 1;
        if (end <= elapsed) continue;
        joules += power * (end - elapsed);
        elapsed = end;
        state = advanceIncrementalPowerState(state, { elapsedSeconds: elapsed, power });
        for (const [seconds, window] of extra) {
            extra.set(seconds, advanceSampleWindow(window, elapsed, power, seconds));
        }
    }
    const metrics = readIncrementalPowerMetrics(state);
    const windows = Object.fromEntries(normalizedWindows.map(seconds => {
        const key = seconds + "s";
        return [key, metrics.windows[key] ?? Math.round(windowAverage(extra.get(seconds)))];
    }));
    return {
        averageWatts: elapsed ? Math.round(joules / elapsed) : 0,
        maxWatts, windows,
        rolling3sWatts: windows["3s"] ?? 0,
        rolling10sWatts: windows["10s"] ?? 0,
        normalizedPowerWatts: metrics.normalizedPowerWatts
    };
}

function normalizeFiniteNumber(value) {
    return Number.isFinite(value) ? value : null;
}

/* ---- Incremental power metrics ---- */

export function createIncrementalPowerState() {
    return {
        np: { samples: [], head: 0, ringSum: 0, f4total: 0, sampleCount: 0 },
        rolling3s: { samples: [], head: 0, ringSum: 0 },
        rolling10s: { samples: [], head: 0, ringSum: 0 }
    };
}

export function advanceIncrementalPowerState(powerState, record) {
    const elapsed = normalizeFiniteNumber(record?.elapsedSeconds);
    const power = normalizeFiniteNumber(record?.power) ?? 0;
    if (elapsed === null) return powerState;

    const seconds = elapsed - (powerState.np.samples.at(-1)?.elapsed ?? 0);
    if (seconds <= 0) return powerState;
    const nextWindow30s = advanceSampleWindow(powerState.np, elapsed, power, 30);
    const rolling30sAvg = windowAverage(nextWindow30s);
    const nextNp = {
        ...nextWindow30s,
        f4total: powerState.np.f4total + seconds * rolling30sAvg ** 4,
        sampleCount: powerState.np.sampleCount + seconds
    };

    const next3s = advanceSampleWindow(powerState.rolling3s, elapsed, power, 3);
    const next10s = advanceSampleWindow(powerState.rolling10s, elapsed, power, 10);

    return { np: nextNp, rolling3s: next3s, rolling10s: next10s };
}

export function readIncrementalPowerMetrics(powerState) {
    const { np, rolling3s, rolling10s } = powerState;

    const rolling3sWatts = Math.round(windowAverage(rolling3s));
    const rolling10sWatts = Math.round(windowAverage(rolling10s));
    const normalizedPowerWatts = np.sampleCount > 0
        ? Math.round((np.f4total / np.sampleCount) ** 0.25)
        : 0;

    return {
        rolling3sWatts,
        rolling10sWatts,
        windows: { "3s": rolling3sWatts, "10s": rolling10sWatts },
        normalizedPowerWatts
    };
}

// Live records describe the interval ending at elapsed. Clip the oldest
// interval at the left window edge instead of dropping an entire sample.
function advanceSampleWindow(state, elapsed, power, windowSeconds) {
    const samples = state.samples;
    const start = samples.at(-1)?.elapsed ?? 0;
    samples.push({ start, elapsed, power });
    let head = state.head;
    let ringSum = state.ringSum + power * (elapsed - start);
    const cutoff = elapsed - windowSeconds;
    while (samples[head].elapsed <= cutoff) {
        const oldest = samples[head++];
        ringSum -= oldest.power * (oldest.elapsed - oldest.start);
    }
    const first = samples[head];
    if (first.start < cutoff) {
        ringSum -= first.power * (cutoff - first.start);
        first.start = cutoff;
    }
    if (head > 128 && head > samples.length / 2) {
        samples.splice(0, head);
        head = 0;
    }
    return { samples, head, ringSum };
}

function windowAverage(state) {
    const first = state.samples[state.head];
    if (!first) return 0;
    return state.ringSum / (state.samples.at(-1).elapsed - first.start);
}
