import { getForwardRouteSpeedLimitAhead, getRouteSampleAtDistance } from "../route/route-builder.js";
import { resolveRideGradePercent, supportsGradeSimulation } from "../route/route-elevation.js";
import { simulateStep } from "../physics/cycling-model.js";

export function advanceMotion({ route, state, settings, power, dt }) {
    const routeSample = getRouteSampleAtDistance(route, state.distanceMeters);
    const gradePercent = resolveRideGradePercent(route, routeSample);
    const limits = getForwardRouteSpeedLimitAhead(route, state.distanceMeters, resolveSpeedLookaheadMeters(state.speed));
    const gradeSpeedLimitKph = supportsGradeSimulation(route) ? limits.gradeSpeedLimitKph : null;
    const speedLimitKph = gradeSpeedLimitKph === null ? limits.curveSpeedLimitKph : limits.speedLimitKph;
    const nextState = simulateStep({
        ...state, power, gradePercent, settings, dt,
        speedLimitMps: Number.isFinite(speedLimitKph) ? speedLimitKph / 3.6 : null,
        brakingDecelerationMps2: gradePercent < -2 ? 2.6 : 2.2
    });
    return { nextState, routeSample, gradePercent, speedLimitKph, gradeSpeedLimitKph, curveSpeedLimitKph: limits.curveSpeedLimitKph };
}

function resolveSpeedLookaheadMeters(speedMps) {
    const reactionBufferMeters = 25;
    const brakingDecelerationMps2 = 2.2;
    const brakingDistanceMeters = Number.isFinite(speedMps)
        ? (speedMps * speedMps) / (2 * brakingDecelerationMps2)
        : 0;

    return Math.min(180, Math.max(80, brakingDistanceMeters + reactionBufferMeters));
}
