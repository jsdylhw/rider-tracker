import { splitCheckpoint, joinCheckpoint } from "../../src/adapters/storage/ride-recovery.js";
import { createStore } from "../../src/app/store/app-store.js";
import { createRideService } from "../../src/app/services/ride-service.js";
import { WORKOUT_MODES } from "../../src/domain/workout/workout-mode.js";
import { assertEqual, assertGreaterThan } from "../helpers/test-harness.js";

function createState(overrides = {}) {
    const state = {
        uiMode: "live",
        route: {
            totalDistanceMeters: 1000,
            source: "gpx",
            hasElevationData: true,
            elevationSource: "gpx_embedded",
            name: "虚拟骑行测试路线",
            points: [
                { latitude: 31.1, longitude: 121.1, distanceMeters: 0, gradePercent: 3, elevationMeters: 10 },
                { latitude: 31.2, longitude: 121.2, distanceMeters: 1000, gradePercent: 4, elevationMeters: 50 }
            ],
            segments: []
        },
        settings: {
            power: 220,
            mass: 75,
            ftp: 250,
            restingHr: 58,
            maxHr: 182,
            cda: 0.32,
            crr: 0.004,
            windSpeed: 0
        },
        rideInput: {
            powerSource: "device",
            virtualPowerWatts: 220,
            virtualCadenceRpm: 85
        },
        workout: {
            mode: WORKOUT_MODES.GRADE_SIM,
            gradeSimulation: {
                difficultyPercent: 100,
                lookaheadMeters: 120,
                maxUphillPercent: 20,
                maxDownhillPercent: 0,
                smoothingFactor: 0.7
            },
            runtime: {
                trainerControlMode: "sim",
                targetTrainerGradePercent: 0
            }
        },
        liveRide: {
            isActive: false,
            canStart: false,
            dashboardOpen: false,
            session: null,
            records: [],
            summary: null,
            commandDispatch: {
                lastSentAtMs: null,
                lastAttemptedAtMs: null,
                lastSentControlMode: null,
                lastSentGradePercent: 0,
                lastSentPowerWatts: null,
                lastSentResistanceLevel: null,
                inFlightCommandKey: null
            },
            lastCompletedAt: null,
            statusMeta: "准备开始"
        },
        ble: {
            sampling: {
                heartRate: { value: null, timestamp: null },
                power: { value: null, timestamp: null, sourceType: "none" },
                cadence: { value: null, timestamp: null, sourceType: "none" },
                lastUpdated: null
            },
            heartRate: { value: null },
            powerMeter: { power: null, cadence: null, sourceType: "none" },
            trainer: { isConnected: false }
        },
        exportMetadata: {},
        session: null,
        statusText: ""
    };

    return {
        ...state,
        ...overrides,
        rideInput: { ...state.rideInput, ...(overrides.rideInput ?? {}) },
        workout: { ...state.workout, ...(overrides.workout ?? {}) },
        liveRide: { ...state.liveRide, ...(overrides.liveRide ?? {}) },
        ble: { ...state.ble, ...(overrides.ble ?? {}) }
    };
}

function installWindow({ debugEnabled }) {
    const originalWindow = globalThis.window;
    const timerCallbacks = [];
    globalThis.window = {
        ...(originalWindow ?? {}),
        location: { search: debugEnabled ? "?debugStreetView=1" : "" },
        localStorage: { getItem() { return null; } },
        setInterval(callback) {
            timerCallbacks.push(callback);
            return timerCallbacks.length;
        },
        clearInterval() {}
    };

    return {
        timerCallbacks,
        restore() {
            if (originalWindow === undefined) delete globalThis.window;
            else globalThis.window = originalWindow;
        }
    };
}

function createDeviceService(commandCalls) {
    return {
        async setTrainerGrade(value) { commandCalls.grade.push(value); },
        async setTrainerPower(value) { commandCalls.power.push(value); },
        async setTrainerResistance(value) { commandCalls.resistance.push(value); }
    };
}

export const suite = {
    name: "virtual-ride-debug-flow",
    tests: [
        {
            name: "模拟主线程延迟时按单调时钟推进，长时间挂起不补算",
            run() {
                const harness = installWindow({ debugEnabled: true });
                try {
                    let now = 0;
                    window.performance = { now: () => now };
                    const store = createStore(createState());
                    const service = createRideService({ store });
                    service.startVirtualRide();
                    now = 750;
                    harness.timerCallbacks.at(-1)();
                    assertEqual(store.getState().liveRide.summary.metrics.ride.elapsedSeconds, .75);
                    now += 60000;
                    harness.timerCallbacks.at(-1)();
                    assertEqual(store.getState().liveRide.summary.metrics.ride.elapsedSeconds, .75);
                    service.finalizeRideSync();
                } finally { harness.restore(); }
            }
        },
        {
            name: "刷新后恢复同一次模拟骑行，等待手动开始，归档成功才清理快照",
            async run() {
                const harness = installWindow({ debugEnabled: true });
                try {
                    let snapshot;
                    const recovery = {
                        async save(value) {
                            const { header, route, records } = structuredClone(splitCheckpoint(value));
                            snapshot = joinCheckpoint(header, [route, records.slice(0, 1), records.slice(1)]);
                        },
                        async remove(key) {
                            if (key === snapshot.session.startedAt) snapshot = null;
                        }
                    };
                    const original = createRideService({ store: createStore(createState()), recovery });
                    original.startVirtualRide();
                    harness.timerCallbacks.at(-1)();
                    harness.timerCallbacks.at(-1)();
                    original.suspendRide();
                    const { id, records, physicsState } = snapshot.session;
                    assertEqual(records.length, 2);
                    assertEqual(snapshot.session.pendingTrainerCommand, undefined);
                    assertEqual(snapshot.session.sampledSensors, undefined);
                    const store = createStore(createState());
                    let archived;
                    const service = createRideService({ store, recovery, exportService: {
                        async archiveSessionAsFitActivity(session) {
                            archived = session;
                            return { id: session.id };
                        }
                    } });
                    service.prepareRecovery({ ...snapshot, version: 999 });
                    assertEqual(store.getState().rideInput.powerSource, "device");
                    service.prepareRecovery(structuredClone(snapshot));
                    assertEqual(store.getState().liveRide.isActive, false);
                    service.startRide();
                    harness.timerCallbacks.at(-1)();
                    assertGreaterThan(store.getState().liveRide.session.physicsState.distanceMeters, physicsState.distanceMeters);
                    service.stopRide();
                    assertEqual(snapshot.session.id, id);
                    assertEqual(archived.id, id);
                    assertEqual(archived.records.length, 3);
                    await new Promise(resolve => setTimeout(resolve, 0));
                    assertEqual(snapshot, null);
                } finally {
                    harness.restore();
                }
            }
        },
        {
            name: "debug 模式的虚拟功率输入可直接启动实时骑行",
            run() {
                const windowHarness = installWindow({ debugEnabled: true });
                try {
                    const store = createStore(createState());
                    const service = createRideService({
                        store,
                        deviceService: createDeviceService({ grade: [], power: [], resistance: [] }),
                        exportService: {}
                    });

                    service.updateRideInput({
                        powerSource: "virtual",
                        virtualPowerWatts: 287,
                        virtualCadenceRpm: 93
                    });
                    service.startRide();

                    const state = store.getState();
                    assertEqual(state.liveRide.isActive, true);
                    assertEqual(state.liveRide.session.sampledSensors.powerSourceType, "virtual");
                    assertEqual(state.liveRide.session.sampledSensors.power, 287);
                    assertEqual(state.liveRide.session.sampledSensors.cadence, 93);
                    assertGreaterThan(windowHarness.timerCallbacks.length, 0);
                } finally {
                    windowHarness.restore();
                }
            }
        },
        {
            name: "debug 模拟功率不能让无海拔探索路线进入坡度模拟",
            run() {
                const windowHarness = installWindow({ debugEnabled: true });
                try {
                    const store = createStore(createState({
                        route: {
                            totalDistanceMeters: 1800,
                            source: "osm-exploration",
                            name: "地图选点路线",
                            hasElevationData: false,
                            points: [
                                { latitude: 31.1, longitude: 121.1, distanceMeters: 0, gradePercent: 0 },
                                { latitude: 31.11, longitude: 121.11, distanceMeters: 1800, gradePercent: 0 }
                            ],
                            segments: []
                        },
                        rideInput: {
                            powerSource: "virtual",
                            virtualPowerWatts: 240,
                            virtualCadenceRpm: 88
                        }
                    }));
                    const service = createRideService({
                        store,
                        deviceService: createDeviceService({ grade: [], power: [], resistance: [] }),
                        exportService: {},
                        routeService: { ensureExplorationRouteAhead() {} }
                    });

                    service.startRide();

                    assertEqual(store.getState().liveRide.isActive, false);
                    assertEqual(windowHarness.timerCallbacks.length, 0);
                    assertEqual(store.getState().liveRide.statusMeta.includes("GPX 或 Strava"), true);
                } finally {
                    windowHarness.restore();
                }
            }
        },
        {
            name: "debug 模拟功率可在 ERG 中展示各类已完成路线",
            run() {
                const sources = ["manual", "gpx", "map-drawn", "osm-exploration", "agent-planned"];
                for (const source of sources) {
                    const windowHarness = installWindow({ debugEnabled: true });
                    try {
                        const store = createStore(createState({
                            route: {
                                totalDistanceMeters: 5000,
                                source,
                                name: `${source} 测试路线`,
                                hasElevationData: source === "gpx",
                                isDraft: false,
                                isLoading: false,
                                points: [
                                    { latitude: 31.1, longitude: 121.1, distanceMeters: 0, gradePercent: 0 },
                                    { latitude: 31.2, longitude: 121.2, distanceMeters: 5000, gradePercent: 0 }
                                ],
                                segments: []
                            },
                            rideInput: {
                                powerSource: "virtual",
                                virtualPowerWatts: 230,
                                virtualCadenceRpm: 86
                            },
                            workout: { mode: WORKOUT_MODES.FIXED_POWER }
                        }));
                        const service = createRideService({
                            store,
                            deviceService: createDeviceService({ grade: [], power: [], resistance: [] }),
                            exportService: {},
                            routeService: { ensureExplorationRouteAhead() {} }
                        });

                        service.startRide();

                        assertEqual(store.getState().liveRide.isActive, true, `${source} 应允许 debug 模拟功率启动`);
                    } finally {
                        windowHarness.restore();
                    }
                }
            }
        },
        {
            name: "非 debug 模式会拒绝虚拟功率输入并保持设备启动门槛",
            run() {
                const windowHarness = installWindow({ debugEnabled: false });
                try {
                    const store = createStore(createState());
                    const service = createRideService({
                        store,
                        deviceService: createDeviceService({ grade: [], power: [], resistance: [] }),
                        exportService: {}
                    });

                    service.updateRideInput({
                        powerSource: "virtual",
                        virtualPowerWatts: 287,
                        virtualCadenceRpm: 93
                    });
                    service.startRide();

                    const state = store.getState();
                    assertEqual(state.rideInput.powerSource, "device");
                    assertEqual(state.liveRide.isActive, false);
                    assertEqual(windowHarness.timerCallbacks.length, 0);
                } finally {
                    windowHarness.restore();
                }
            }
        },
        {
            name: "虚拟功率骑行不会向未连接骑行台下发控制命令",
            run() {
                const windowHarness = installWindow({ debugEnabled: true });
                const commandCalls = { grade: [], power: [], resistance: [] };
                try {
                    const store = createStore(createState({
                        rideInput: {
                            powerSource: "virtual",
                            virtualPowerWatts: 260,
                            virtualCadenceRpm: 90
                        }
                    }));
                    const service = createRideService({
                        store,
                        deviceService: createDeviceService(commandCalls),
                        exportService: {}
                    });

                    service.startRide();
                    windowHarness.timerCallbacks[0]();

                    const state = store.getState();
                    assertGreaterThan(state.liveRide.records.length, 0);
                    assertEqual(commandCalls.grade.length, 0);
                    assertEqual(commandCalls.power.length, 0);
                    assertEqual(commandCalls.resistance.length, 0);
                } finally {
                    windowHarness.restore();
                }
            }
        },
        {
            name: "探索路线在开始和骑行过程中持续请求前方缓冲",
            run() {
                const windowHarness = installWindow({ debugEnabled: true });
                const requestedDistances = [];
                try {
                    const store = createStore(createState({
                        route: {
                            ...createState().route,
                            source: "osm-exploration"
                        },
                        workout: { mode: WORKOUT_MODES.FIXED_POWER }
                    }));
                    const service = createRideService({
                        store,
                        deviceService: createDeviceService({ grade: [], power: [], resistance: [] }),
                        exportService: {},
                        routeService: {
                            ensureExplorationRouteAhead({ distanceMeters }) {
                                requestedDistances.push(distanceMeters);
                            }
                        }
                    });

                    service.updateRideInput({
                        powerSource: "virtual",
                        virtualPowerWatts: 260,
                        virtualCadenceRpm: 90
                    });
                    service.startRide();
                    windowHarness.timerCallbacks[0]();

                    assertEqual(requestedDistances[0], 0);
                    assertGreaterThan(requestedDistances.length, 1);
                } finally {
                    windowHarness.restore();
                }
            }
        }
    ]
};
