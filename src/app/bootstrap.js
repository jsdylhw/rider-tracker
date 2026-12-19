import { createStore } from "./store/app-store.js";
import { createInitialState } from "./store/initial-state.js";
import { loadPipPreferences } from "../adapters/storage/session-storage.js";
import { createMainView } from "../ui/renderers/main-view.js";
import { createPipController } from "../ui/pip/pip-controller.js";
import { buildPipViewModel } from "./view-models/live-ride-view-model.js";
import { ensureLeaflet } from "../ui/map/leaflet-loader.js";

import { createUserService } from "./services/user-service.js";
import { createRouteService } from "./services/route-service.js";
import { createRideService } from "./services/ride-service.js";
import { createRideRecoveryStore } from "../adapters/storage/ride-recovery.js";
import { isRideCheckpoint } from "../domain/ride/ride-recovery.js";
import { showRideRecovery } from "../ui/ride-recovery.js";
import { createDeviceService } from "./services/device-service.js";
import { createExportService } from "./services/export-service.js";
import { createGoogleMapsConfigService } from "./services/google-maps-config-service.js";
import { createUiService } from "./services/ui-service.js";
import { createWorkoutService } from "./services/workout-service.js";
import { createAgentFloatingWindow } from "../ui/agent/agent-floating-window.js";
import { createAgentCapabilityService } from "./services/agent-capability-service.js";

// Leaflet is loaded from CDN with fallbacks. Do not prevent non-map features
// from starting if every external source is unavailable.
await ensureLeaflet();

// 1. 初始化状态与 Store
const pipPreferences = loadPipPreferences();
const store = createStore(createInitialState({ pipPreferences }));
const inferredInitialUiMode = inferInitialUiMode();

if (inferredInitialUiMode !== store.getState().uiMode) {
    store.setState((state) => ({
        ...state,
        uiMode: inferredInitialUiMode
    }));
}

// 2. 创建业务服务 (Services)
const googleMapsConfig = createGoogleMapsConfigService();
await googleMapsConfig.loadRuntimeConfig();
const userService = createUserService({ store });
const routeService = createRouteService({ store, googleMapsConfig });
const deviceService = createDeviceService({ store });
const exportService = createExportService({ store });
const recovery = createRideRecoveryStore();
const rideService = createRideService({ store, deviceService, exportService, routeService, recovery });
const uiService = createUiService({ store });
const workoutService = createWorkoutService({ store, deviceService });
const agentFloatingWindow = createAgentFloatingWindow({
    onOpenRoute: async (reference) => {
        const draft = await routeService.openAgentRoute(reference);
        if (draft) uiService.enterLiveMode();
        return draft;
    }
});
const agentCapabilityService = createAgentCapabilityService({ store });
const stopAgentVisibilitySync = store.subscribe((state, previousState) => {
    if (previousState === undefined || state.uiMode !== previousState.uiMode) {
        agentFloatingWindow.setVisible(state.uiMode === "home");
    }
    if (previousState === undefined || state.agentCapabilities !== previousState.agentCapabilities) {
        agentFloatingWindow.setCapabilities(state.agentCapabilities);
    }
});
const stopAgentCapabilityChecks = agentCapabilityService.start();

// 3. 创建控制器与视图
const pipController = createPipController({
    button: document.getElementById("pipBtn"),
    template: document.getElementById("pip-template"),
    getData: () => buildPipViewModel(store.getState())
});

const mainView = createMainView({
    store,
    pipController,
    actions: {
        navigation: {
            setUiMode: uiService.setUiMode,
            openActivityDetail: uiService.openActivityDetail,
            enterLiveMode: uiService.enterLiveMode
        },
        user: { updateSettings: userService.updateSettings },
        googleMaps: googleMapsConfig,
        route: {
            addSegment: routeService.addSegment,
            resetRoute: routeService.resetRoute,
            importGpx: routeService.importGpx,
            listStravaRoutes: routeService.listStravaRoutes,
            refreshStravaRoutes: routeService.refreshStravaRoutes,
            importStravaRoute: routeService.importStravaRoute,
            listSavedRoutes: routeService.listSavedRoutes,
            loadSavedRoute: routeService.loadSavedRoute,
            continueSavedRoute: routeService.continueSavedRoute,
            saveCurrentRoute: routeService.saveCurrentRoute,
            exportCurrentRouteGpx: routeService.exportCurrentRouteGpx,
            deleteSavedRoute: routeService.deleteSavedRoute,
            createMapDrawRoute: routeService.createMapDrawRoute,
            agentSessionClient: routeService.agentSessionClient,
            restoreAgentRouteSession: routeService.restoreAgentRouteSession,
            planAgentRoutes: routeService.planAgentRoutes,
            previewAgentRoute: routeService.previewAgentRoute,
            confirmAgentRoute: routeService.confirmAgentRoute,
            exploreAgentRouteSegments: routeService.exploreAgentRouteSegments,
            composeAgentRouteSegments: routeService.composeAgentRouteSegments,
            reverseAgentRoute: routeService.reverseAgentRoute,
            undoAgentRoute: routeService.undoAgentRoute,
            invalidatePendingMapRoute: routeService.invalidatePendingMapRoute,
            planMapRoute: routeService.planMapRoute,
            queueExplorationTurn: routeService.queueExplorationTurn,
            requestCurrentRouteElevation: routeService.requestCurrentRouteElevation,
            updateSegment: routeService.updateRouteSegment,
            removeSegment: routeService.removeRouteSegment
        },
        ride: {
            openRideDashboard: rideService.openRideDashboard,
            closeRideDashboard: rideService.closeRideDashboard,
            startRide: rideService.startRide,
            stopRide: rideService.stopRide,
            updateRideInput: rideService.updateRideInput
        },
        device: {
            toggleHeartRate: deviceService.toggleHeartRate,
            togglePowerMeter: deviceService.togglePowerMeter,
            toggleTrainer: deviceService.toggleTrainer
        },
        workout: {
            updateMode: workoutService.updateWorkoutMode,
            updateGradeSimulationConfig: workoutService.updateGradeSimulationConfig,
            updateErgTargetPower: workoutService.updateErgTargetPower,
            updateErgConfirmationMode: workoutService.updateErgConfirmationMode,
            updateResistanceLevel: workoutService.updateResistanceLevel,
            updateCustomTargetEnabled: workoutService.updateCustomWorkoutTargetEnabled,
            addCustomTargetStep: workoutService.addCustomWorkoutTargetStep,
            editCustomTarget: workoutService.editCustomWorkoutTarget,
            applyCustomTargetPreset: workoutService.applyCustomWorkoutTargetPreset,
            updateCustomTargetStep: workoutService.updateCustomWorkoutTargetStep,
            removeCustomTargetStep: workoutService.removeCustomWorkoutTargetStep
        },
        export: {
            downloadSession: exportService.downloadSession,
            downloadFit: exportService.downloadFit,
            importFit: exportService.importFit,
            connectStrava: exportService.connectStrava,
            uploadFit: exportService.uploadFit,
            uploadActivityFit: exportService.uploadActivityFit,
            downloadActivitySession: exportService.downloadActivitySession,
            downloadActivityFit: exportService.downloadActivityFit,
            updateExportMetadata: exportService.updateExportMetadata
        },
        pip: {
            updateConfig: uiService.updatePipConfig,
            updateChartConfig: uiService.updatePipChartConfig,
            updateLayout: uiService.updatePipLayout
        }
    }
});

// 4. 页面隐藏时尽早写入快照，关闭时释放设备。
document.addEventListener("visibilitychange", () => {
    if (document.hidden) rideService.checkpoint();
});
window.addEventListener("beforeunload", () => {
    mainView.destroy();
    stopAgentVisibilitySync();
    stopAgentCapabilityChecks();
    agentFloatingWindow.destroy();
    if (store.getState().liveRide.isActive) {
        rideService.suspendRide();
    }
});

// 5. 启动初始化流程
userService.loadUserProfile();
recovery.latest().then(async snapshot => {
    if (!isRideCheckpoint(snapshot) || store.getState().liveRide.isActive) return;
    const key = snapshot.session.startedAt;
    if (!await recovery.claim(key)) return;
    try {
        if (store.getState().liveRide.isActive) return;
        const choice = await showRideRecovery(snapshot);
        if (choice === "resume") rideService.prepareRecovery(snapshot);
        if (choice === "discard") await recovery.remove(key);
    } finally {
        if (!store.getState().liveRide.recoveryStartedAt) recovery.release(key);
    }
}).catch(() => {
    store.setState(state => ({ ...state, statusText: "无法读取或清除本机骑行快照。" }));
});

function inferInitialUiMode() {
    const hasHomeView = Boolean(document.getElementById("view-home"));
    const hasLiveView = Boolean(document.getElementById("view-live"));

    // For standalone pages like live.html, auto-enter corresponding mode.
    if (!hasHomeView && hasLiveView) {
        return "live";
    }

    return "home";
}
