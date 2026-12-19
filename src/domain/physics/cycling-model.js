const GRAVITY = 9.80665;
const AIR_DENSITY = 1.226;
const DRIVETRAIN_LOSS = 0.03;

export function resolveSpeedTarget({ power, gradePercent, mass, crr, cda, windSpeed }) {
    const effectivePower = Math.max(0, power) * (1 - DRIVETRAIN_LOSS);
    const slopeRatio = gradePercent / 100;
    const cosBeta = 1 / Math.sqrt(slopeRatio * slopeRatio + 1);
    const sinBeta = slopeRatio * cosBeta;

    let low = 0;
    let high = 35;

    for (let index = 0; index < 60; index += 1) {
        const mid = (low + high) / 2;
        const resistivePower = calculateResistivePower({
            speed: mid,
            mass,
            crr,
            cda,
            windSpeed,
            cosBeta,
            sinBeta
        });

        if (resistivePower > effectivePower) {
            high = mid;
        } else {
            low = mid;
        }
    }

    return (low + high) / 2;
}

export function simulateStep({
    speed,
    distanceMeters,
    elevationMeters,
    ascentMeters,
    power,
    gradePercent,
    settings,
    speedLimitMps = null,
    brakingDecelerationMps2 = 2.2,
    dt
}) {
    const mass = settings.mass;
    const crr = settings.crr;
    const cda = settings.cda;
    const windSpeed = settings.windSpeed;
    const effectivePower = Math.max(0, power) * (1 - DRIVETRAIN_LOSS);

    // 计算当前速度下的各种阻力
    const slopeRatio = gradePercent / 100;
    const cosBeta = 1 / Math.sqrt(slopeRatio * slopeRatio + 1);
    const sinBeta = slopeRatio * cosBeta;

    const gravityForce = mass * GRAVITY * sinBeta;
    const rollingForce = mass * GRAVITY * crr * cosBeta;
    // Implicit midpoint integration: drive force times distance cannot
    // exceed the mechanical energy supplied during this substep.
    let nextSpeed = speed;
    let nextDistanceMeters = distanceMeters;
    const steps = Math.max(1, Math.ceil(dt / 0.05));
    const h = dt / steps;
    for (let step = 0; step < steps; step++) {
        const initial = nextSpeed;
        let low = 0, high = 33.3;
        for (let i = 0; i < 30; i++) {
            const candidate = (low + high) / 2;
            const mid = (initial + candidate) / 2;
            const drive = effectivePower / Math.max(1, mid);
            const resistance = gravityForce + rollingForce + calculateAirForce(mid + windSpeed, cda);
            if (candidate > initial + h * (drive - resistance) / mass) high = candidate;
            else low = candidate;
        }
        nextSpeed = low;
        if (Number.isFinite(speedLimitMps) && speedLimitMps >= 0) {
            nextSpeed = Math.min(nextSpeed, Math.max(speedLimitMps, initial - brakingDecelerationMps2 * h));
        }
        nextDistanceMeters += (initial + nextSpeed) * .5 * h;
    }
    const elevationDelta = (nextDistanceMeters - distanceMeters) * sinBeta;
    const nextElevationMeters = elevationMeters + elevationDelta;
    const nextAscentMeters = ascentMeters + Math.max(0, elevationDelta);

    return {
        speed: nextSpeed,
        distanceMeters: nextDistanceMeters,
        elevationMeters: nextElevationMeters,
        ascentMeters: nextAscentMeters
    };
}

function calculateResistivePower({ speed, mass, crr, cda, windSpeed, cosBeta, sinBeta }) {
    const gravityForce = mass * GRAVITY * sinBeta;
    const rollingForce = mass * GRAVITY * crr * cosBeta;
    const relativeWind = speed + windSpeed;
    const airForce = calculateAirForce(relativeWind, cda);
    const totalForce = gravityForce + rollingForce + airForce;
    return Math.max(0, totalForce * speed);
}

function calculateAirForce(relativeWind, cda) {
    return 0.5 * AIR_DENSITY * cda * relativeWind * Math.abs(relativeWind);
}
