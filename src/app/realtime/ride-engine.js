import { advanceLiveRideSession, stripLiveRideSessionHistory } from "../../domain/ride/live-ride-session.js";
import { buildGradeSimulationState } from "../../domain/workout/grade-sim-mode.js";
import { buildErgControlState } from "../../domain/workout/erg-mode.js";
import { buildResistanceControlState } from "../../domain/workout/resistance-mode.js";
import {
    buildWorkoutTargetRuntime,
    enrichRuntimeWithWorkoutTarget,
    resolveWorkoutTargetAtElapsed
} from "../../domain/workout/custom-workout-target.js";
import { resolveTrainerControlModeForWorkoutMode, TRAINER_CONTROL_MODES } from "../../domain/workout/trainer-command.js";
import { formatDuration, formatNumber } from "../../shared/format.js";

export function buildNextRideSessionState({
    state,
    sampledSensors,
    motion = null,
    dt = 1
}) {
    const currentSession = state.liveRide.session;
    const currentRecords = state.liveRide.records ?? currentSession?.records ?? [];
    const currentSummary = state.liveRide.summary ?? currentSession?.summary;
    const trainerControlMode = currentSession?.trainerControlMode
        ?? resolveTrainerControlModeForWorkoutMode(state.workout.mode);
    const customWorkoutTargetPlan = resolveWorkoutTargetPlanForControlMode(
        trainerControlMode,
        currentSession?.customWorkoutTargetPlan ?? state.workout.customWorkoutTarget
    );
    const nextCommandSequence = (currentSession?.commandSequence ?? 0) + 1;
    const rideId = currentSession.startedAt;
    const nextElapsedSeconds = (currentSummary?.metrics?.ride?.elapsedSeconds ?? 0) + dt;
    const nextErgElapsedSeconds = (currentSession?.ergElapsedSeconds ?? 0)
        + (trainerControlMode === TRAINER_CONTROL_MODES.ERG ? dt : 0);
    const resolvedWorkoutTarget = resolveWorkoutTargetAtElapsed({
        target: customWorkoutTargetPlan,
        elapsedSeconds: nextErgElapsedSeconds,
        ftp: state.settings.ftp
    });

    const nextSession = advanceLiveRideSession({
        session: currentSession,
        records: currentRecords,
        summary: currentSummary,
        power: sampledSensors.power ?? 0,
        heartRate: sampledSensors.heartRate,
        cadence: sampledSensors.cadence,
        workoutTarget: resolvedWorkoutTarget,
        motion,
        dt
    });
    nextSession.ergElapsedSeconds = nextErgElapsedSeconds;

    const workoutTargetRuntime = buildWorkoutTargetRuntime({
        target: customWorkoutTargetPlan,
        elapsedSeconds: nextErgElapsedSeconds,
        ftp: state.settings.ftp
    });
    const forceTrainerCommand = (state.liveRide?.trainerConnectionEpoch ?? 0)
        > (state.liveRide?.appliedTrainerConnectionEpoch ?? 0);

    const workoutRuntime = trainerControlMode === TRAINER_CONTROL_MODES.SIM
        ? enrichRuntimeWithWorkoutTarget(buildGradeSimulationState({
            route: nextSession.route,
            distanceMeters: nextSession.physicsState.distanceMeters,
            previousTargetGradePercent: state.liveRide.commandDispatch?.lastSentGradePercent
                ?? state.workout.runtime.targetTrainerGradePercent
                ?? 0,
            config: state.workout.gradeSimulation,
            active: true,
            forceCommand: forceTrainerCommand,
            rideId,
            commandSequence: nextCommandSequence
        }), workoutTargetRuntime)
        : buildRuntimeByControlMode({
            trainerControlMode,
            state,
            session: currentSession,
            active: true,
            rideId,
            commandSequence: nextCommandSequence,
            customWorkoutTargetPlan,
            elapsedSeconds: nextErgElapsedSeconds
        });

    return buildRideSessionState({
        sampledSensors,
        trainerControlMode,
        customWorkoutTargetPlan,
        nextCommandSequence,
        nextSession,
        workoutRuntime
    });
}

export function buildInitialRideSessionState({
    session,
    sampledSensors,
    trainerControlMode,
    customWorkoutTargetPlan,
    workoutRuntime,
    statusMeta = ""
}) {
    return buildRideSessionState({
        sampledSensors,
        trainerControlMode,
        customWorkoutTargetPlan,
        nextCommandSequence: 0,
        nextSession: session,
        workoutRuntime,
        statusMetaOverride: statusMeta
    });
}

export function buildRuntimeByControlMode({
    trainerControlMode,
    state,
    session = state.liveRide?.session,
    active,
    rideId = null,
    commandSequence = 0,
    customWorkoutTargetPlan = null,
    elapsedSeconds = 0
}) {
    const workoutTargetRuntime = buildWorkoutTargetRuntime({
        target: resolveWorkoutTargetPlanForControlMode(
            trainerControlMode,
            customWorkoutTargetPlan ?? state.workout.customWorkoutTarget
        ),
        elapsedSeconds,
        ftp: state.settings.ftp
    });

    if (trainerControlMode === TRAINER_CONTROL_MODES.ERG) {
        return enrichRuntimeWithWorkoutTarget(buildErgControlState({
            targetPowerWatts: workoutTargetRuntime.customWorkoutTargetPowerWatts ?? state.settings.power,
            previousTargetPowerWatts: state.liveRide.commandDispatch?.lastSentPowerWatts ?? null,
            confirmationRequired: state.workout.erg?.confirmationRequired === true,
            active,
            forceCommand: (state.liveRide?.trainerConnectionEpoch ?? 0)
                > (state.liveRide?.appliedTrainerConnectionEpoch ?? 0),
            rideId,
            commandSequence
        }), workoutTargetRuntime);
    }

    if (trainerControlMode === TRAINER_CONTROL_MODES.RESISTANCE) {
        return enrichRuntimeWithWorkoutTarget(buildResistanceControlState({
            resistanceLevel: state.workout.resistance?.level,
            previousResistanceLevel: state.liveRide.commandDispatch?.lastSentResistanceLevel ?? null,
            active,
            forceCommand: (state.liveRide?.trainerConnectionEpoch ?? 0)
                > (state.liveRide?.appliedTrainerConnectionEpoch ?? 0),
            rideId,
            commandSequence
        }), workoutTargetRuntime);
    }

    return enrichRuntimeWithWorkoutTarget({
        ...(session?.workoutRuntime ?? state.workout.runtime),
        pendingTrainerCommand: null
    }, workoutTargetRuntime);
}

function resolveWorkoutTargetPlanForControlMode(trainerControlMode, customWorkoutTargetPlan) {
    if (trainerControlMode === TRAINER_CONTROL_MODES.ERG) {
        return customWorkoutTargetPlan;
    }

    return {
        ...customWorkoutTargetPlan,
        enabled: false
    };
}

export function buildRideLogMessage(rideState) {
    const sampledSensors = rideState.session?.sampledSensors ?? {};
    const power = sampledSensors.power ?? 0;
    const cadence = sampledSensors.cadence ?? 0;
    const summary = rideState.summary.metrics;

    if (rideState.session.pendingTrainerCommand) {
        const cmd = rideState.session.pendingTrainerCommand;
        return `[Ride Log] Distance: ${rideState.session.physicsState.distanceMeters.toFixed(1)}m | Current Grade: ${summary.grade.currentPercent.toFixed(1)}% | Power: ${power}W | Cadence: ${cadence}rpm | Speed: ${summary.speed.currentKph.toFixed(1)}km/h | Next Command: ${formatTrainerCommand(cmd)}`;
    }

    return `[Ride Log] Distance: ${rideState.session.physicsState.distanceMeters.toFixed(1)}m | Current Grade: ${summary.grade.currentPercent.toFixed(1)}% | Target Grade: ${rideState.session.workoutRuntime.targetTrainerGradePercent?.toFixed(2)}% | Power: ${power}W | Cadence: ${cadence}rpm | Speed: ${summary.speed.currentKph.toFixed(1)}km/h`;
}

function formatTrainerCommand(command) {
    const controlMode = command.controlMode ?? command.mode;

    if (controlMode === TRAINER_CONTROL_MODES.ERG) {
        const targetPowerWatts = command.targetPowerWatts ?? command.payload?.targetPowerWatts;
        return `ERG ${Number(targetPowerWatts ?? 0).toFixed(0)}W`;
    }

    if (controlMode === TRAINER_CONTROL_MODES.RESISTANCE) {
        const targetResistanceLevel = command.targetResistanceLevel ?? command.payload?.resistanceLevel;
        return `RESISTANCE ${Number(targetResistanceLevel ?? 0).toFixed(0)}%`;
    }

    const targetGradePercent = command.targetGradePercent ?? command.payload?.gradePercent;
    return `SIM ${Number(targetGradePercent ?? 0).toFixed(2)}%`;
}

function buildRideSessionState({
    sampledSensors,
    trainerControlMode,
    customWorkoutTargetPlan,
    nextCommandSequence,
    nextSession,
    workoutRuntime,
    statusMetaOverride = null
}) {
    const currentRecord = nextSession.records.at(-1) ?? null;
    const summary = nextSession.summary;
    const session = {
        ...stripLiveRideSessionHistory(nextSession),
        sampledSensors,
        trainerControlMode,
        customWorkoutTargetPlan,
        commandSequence: nextCommandSequence,
        currentRecord,
        workoutRuntime,
        pendingTrainerCommand: workoutRuntime.pendingTrainerCommand ?? null,
        statusMeta: statusMetaOverride ?? buildRideStatusMeta({
            trainerControlMode,
            workoutRuntime,
            summary
        })
    };

    return {
        session,
        records: nextSession.records,
        summary
    };
}

function buildRideStatusMeta({ trainerControlMode, workoutRuntime, summary }) {
    return trainerControlMode === TRAINER_CONTROL_MODES.SIM
        ? `${workoutRuntime.controlStatus} 当前速度 ${formatNumber(summary.metrics.speed.currentKph, 1)} km/h`
        : `已骑行 ${formatDuration(summary.metrics.ride.elapsedSeconds)}，当前速度 ${formatNumber(summary.metrics.speed.currentKph, 1)} km/h`;
}
