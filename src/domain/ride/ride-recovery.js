export function createRideCheckpoint({ liveRide, workout, rideInput }) {
    const { session, records, summary } = liveRide;
    if (!liveRide.isActive || !session || !records.length) return null;
    const { startedAt, createdAt, id, route, settings, physicsState, npState,
        ergElapsedSeconds, exportMetadata } = session;
    const { mode, gradeSimulation, resistance, customWorkoutTarget } = workout;
    return {
        version: 2,
        savedAt: new Date().toISOString(),
        session: { startedAt, createdAt, id, route, settings, physicsState, npState,
            ergElapsedSeconds, exportMetadata, records, summary },
        workout: { mode, gradeSimulation, resistance, customWorkoutTarget },
        rideInput
    };
}

export function isRideCheckpoint(value) {
    const session = value?.session;
    return [1, 2].includes(value?.version) && Number.isFinite(Date.parse(session?.startedAt))
        && session.id === `ride-${Date.parse(session.startedAt)}`
        && Array.isArray(session.records) && session.records.length > 0
        && Array.isArray(session.route?.points) && Array.isArray(session.route?.segments)
        && Number.isFinite(session.physicsState?.distanceMeters)
        && Number.isFinite(session.summary?.metrics?.ride?.elapsedSeconds)
        && Number.isFinite(session.summary.metrics.ride.distanceKm)
        && !!session.settings && !!session.npState && !!value.workout?.mode && !!value.rideInput;
}
