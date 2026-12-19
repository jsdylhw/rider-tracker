import { assert, assertEqual } from "../helpers/test-harness.js";
import { createLiveRideSession, advanceLiveRideSession } from "../../src/domain/ride/live-ride-session.js";
import { simulateRide } from "../../src/domain/ride/simulator.js";
import { getRouteDistanceAtPosition, createStreetViewController } from "../../src/ui/map/street-view-controller.js";

const settings = { mass: 78, crr: .004, cda: .32, windSpeed: 0, power: 220, ftp: 250 };
function ride(seq, route = { points: [], segments: [], totalDistanceMeters: 0 }) {
    let session = createLiveRideSession({ settings, route });
    for (const [n, power, dt] of seq) {
        for (let i = 0; i < n; i++) session = advanceLiveRideSession({ session, power, dt });
    }
    return session;
}

function withStreetView(test, mode) {
    const original = globalThis.window;
    const clock = Date.now;
    let time = 10000;
    const requests = [], switches = [];
    class Panorama {
        getPano() { return this.pano; }
        getStatus() { return "OK"; }
        setPov() {}
        setPano(id) { switches.push(id); this.pano = id; }
        getPosition() { return this.pano ? { lat: 0, lng: 0 } : null; }
        getLinks() { return [{ pano: "B", heading: 90 }]; }
    }
    const maps = {
        StreetViewService: class { getPanorama(query, callback) { requests.push({ query, callback }); } },
        StreetViewStatus: { OK: "OK" }, StreetViewPanorama: Panorama, LatLng: class {},
        event: { addListener() {}, removeListener() {} }
    };
    globalThis.window = { google: { maps }, setTimeout, clearTimeout };
    Date.now = () => time;
    const controller = createStreetViewController({
        mode, container1: { style: {}, addEventListener() {}, removeEventListener() {} }
    });
    const route = { points: [0, 1000].map(distanceMeters => ({ distanceMeters, latitude: 0, longitude: distanceMeters / 111320 })) };
    try {
        test({ requests, switches, controller, update(ms, meters) {
            time += ms;
            controller.update({ latitude: 0, longitude: meters / 111320, heading: 90, distanceMeters: meters, route });
        } });
    } finally {
        controller.destroy();
        Date.now = clock;
        if (original === undefined) delete globalThis.window;
        else globalThis.window = original;
    }
}

export const suite = {
    name: "ride timing",
    tests: [
        { name: "a slow GPS result remains usable and a stuck native link permits GPS correction", run() {
            withStreetView(({ requests, switches, update }) => {
                update(0, 0);
                update(1500, 15);
                assertEqual(requests.length, 1);
                requests[0].callback({ location: { pano: "A" } }, "OK");
                assertEqual(switches[0], "A");
                update(500, 20);
                assertEqual(requests[1].query.pano, "B");
                update(1500, 35);
                assertEqual(requests[2].query.radius, 50);
            });
        } },
        { name: "stable mode permits a slow initial lookup to finish", run() {
            withStreetView(({ requests, switches, update }) => {
                update(0, 0);
                update(1500, 15);
                assertEqual(requests.length, 1);
                requests[0].callback({ location: { pano: "A" } }, "OK");
                assertEqual(switches[0], "A");
            }, "stable");
        } },
        { name: "destroy invalidates outstanding GPS callbacks", run() {
            withStreetView(({ requests, switches, update, controller }) => {
                update(0, 0);
                controller.destroy();
                requests[0].callback({ location: { pano: "late" } }, "OK");
                assertEqual(switches.length, 0);
            });
        } },
        { name: "standing start respects energy and is independent of sample rate", run() {
            const one = ride([[1, 600, 1]]).physicsState;
            assert(.5 * settings.mass * one.speed ** 2 <= 582.001);
            for (const hz of [2, 4, 5]) {
                const many = ride([[hz, 600, 1 / hz]]).physicsState;
                assert(Math.abs(many.distanceMeters - one.distanceMeters) < .001);
            }
        } },
        { name: "live and offline descents use the same braking policy", run() {
            const route = { totalDistanceMeters: 5000, source: "gpx", hasElevationData: true,
                elevationSource: "gpx_embedded", segments: [], points: [0, 5000].map(distanceMeters => ({
                    latitude: 0, longitude: distanceMeters / 111320, distanceMeters,
                    elevationMeters: 500 - distanceMeters / 10, gradePercent: -10
                })) };
            const live = ride([[480, 220, .25]], route);
            const offline = simulateRide({ route, settings });
            assertEqual(live.records.at(-1).speedKph, offline.records[119].speedKph);
            assert(live.records.at(-1).speedKph < 36);
        } },
        { name: "power is weighted by elapsed seconds", run() {
            const result = ride([[40, 100, .25], [10, 300, 1]]);
            assertEqual(result.summary.metrics.power.averageWatts, 200);
        } },
        { name: "return leg stays on the return segment", run() {
            const points = [0, 1000, 0].map((x, i) => ({ latitude: 0, longitude: x / 111320, distanceMeters: i * 1000 }));
            assertEqual(Math.round(getRouteDistanceAtPosition({ points }, { lat: 0, lng: 250 / 111320 }, 1750)), 1750);
        } }
    ]
};
