"""Web API security and managed-path regression tests."""

from __future__ import annotations

import importlib

from fastapi.testclient import TestClient
from storage.repositories.route import RoutePlanStore
from storage.repositories.saved_route import SavedRouteStore
from storage.repositories.activity import ActivityStore, ActivityStoreBusy, entry_from_fit_summary


def _prepare_api(tmp_path, monkeypatch, *, web_api_token: str = "", llm_configured: bool = True, route_configured: bool = False):
    monkeypatch.chdir(tmp_path)
    fit_dir = tmp_path / "fits"
    fit_dir.mkdir()
    config = {
        "output_dir": str(fit_dir),
        "agent": ({
            "enabled": "auto",
            "base_url": "https://llm.example.test",
            "api_key": "test-key",
            "model": "test-model",
        } if llm_configured else {"enabled": "auto"}),
    }
    if web_api_token:
        config["web_api_token"] = web_api_token
    if route_configured:
        config["google"] = {"api_key": "test-map-key"}
    api = importlib.import_module("app.api")
    monkeypatch.setattr(api, "load_config", lambda: config)
    api.chat_sessions.clear()
    return api, TestClient(api.app), fit_dir


def test_service_root_returns_metadata_instead_of_a_second_web_ui(tmp_path, monkeypatch):
    _, client, _ = _prepare_api(tmp_path, monkeypatch)

    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {"service": "rider-training-backend", "status": "ok"}
    assert client.get("/static/app.js").status_code == 404


def test_health_reports_backend_available_when_llm_is_not_configured(tmp_path, monkeypatch):
    _, client, _ = _prepare_api(tmp_path, monkeypatch, llm_configured=False)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["backend"] == "available"
    assert response.json()["llm"] == "not_configured"
    assert response.json()["capabilities"]["fit_ingestion"] is True
    assert response.json()["capabilities"]["ai_route_planning"] is False


def test_phase_7a_health_and_maps_config_preserve_browser_contract(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    monkeypatch.setattr(api, "load_config", lambda: {
        "google": {"api_key": "server-google-key"},
    })

    health = client.get("/healthz")
    maps = client.get("/api/runtime-config/maps")

    assert health.status_code == 200
    assert health.json() == {"ok": True, "service": "rider-tracker"}
    assert maps.status_code == 200
    assert maps.json() == {
        "ok": True,
        "configured": True,
        "apiKey": "server-google-key",
    }


def test_phase_7a_maps_config_hides_placeholder_key(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    monkeypatch.setattr(api, "load_config", lambda: {
        "google": {"api_key": "replace-with-google-maps-api-key"},
    })

    response = client.get("/api/runtime-config/maps")

    assert response.status_code == 200
    assert response.json() == {"ok": True, "configured": False, "apiKey": ""}


def test_phase_7a_maps_config_preserves_runtime_environment_override(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "runtime-google-key")
    monkeypatch.setattr(api, "load_config", lambda: {
        "google": {"api_key": "yaml-google-key"},
    })

    response = client.get("/api/runtime-config/maps")

    assert response.status_code == 200
    assert response.json()["apiKey"] == "runtime-google-key"


def test_phase_7a_user_profile_alias_adapts_flat_rider_settings(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    saved = []
    monkeypatch.setattr(api, "get_athlete_profile", lambda: {
        "shared": {"weight_kg": 72},
        "cycling": {"ftp_w": 260},
    })
    monkeypatch.setattr(api, "update_athlete_profile", lambda profile: saved.append(profile) or profile)

    current = client.get("/api/user-profile")
    updated = client.put("/api/user-profile", json={
        "mass": 20,
        "ftp": 999,
        "windSpeed": "3.5",
        "unknown": 10,
    })
    invalid = client.put("/api/user-profile", json={"ftp": "not-a-number"})
    empty = client.put("/api/user-profile")

    assert current.status_code == 200
    assert current.json() == {"ok": True, "profile": {"mass": 72.0, "ftp": 260.0}}
    assert updated.status_code == 200
    assert saved == [{"mass": 40.0, "ftp": 450.0, "windSpeed": 3.5}, {}]
    assert updated.json() == {
        "ok": True,
        "profile": {"mass": 40.0, "ftp": 450.0, "windSpeed": 3.5},
    }
    assert invalid.status_code == 400
    assert invalid.json() == {"ok": False, "error": "Invalid user profile field: ftp"}
    assert empty.status_code == 200


def test_web_origin_uses_only_current_public_port(tmp_path, monkeypatch):
    monkeypatch.setenv("PORT", "19087")
    monkeypatch.delenv("APP_BASE_URL", raising=False)
    _, client, _ = _prepare_api(tmp_path, monkeypatch)
    for port, status in [(8000, 403), (8787, 403), (19087, 200)]:
        response = client.get("/api/runtime-config/maps", headers={"origin": f"http://localhost:{port}"})
        assert response.status_code == status


def test_rejects_untrusted_host_and_origin_before_api_handler(tmp_path, monkeypatch):
    monkeypatch.setenv("PORT", "8787")
    _, client, _ = _prepare_api(tmp_path, monkeypatch)

    bad_host = client.get("/api/runtime-config/maps", headers={"host": "attacker.example"})
    bad_origin = client.get(
        "/api/runtime-config/maps",
        headers={"origin": "https://attacker.example"},
    )
    local_origin = client.get(
        "/api/runtime-config/maps",
        headers={"origin": "http://localhost:8787"},
    )

    assert bad_host.status_code == 400
    assert bad_host.json() == {"ok": False, "error": "Invalid local API host."}
    assert bad_origin.status_code == 403
    assert bad_origin.json() == {
        "ok": False,
        "error": "Cross-origin local API access is not allowed.",
    }
    assert local_origin.status_code == 200


def test_phase_7a_valid_api_token_retains_explicit_remote_access(tmp_path, monkeypatch):
    _, client, _ = _prepare_api(tmp_path, monkeypatch, web_api_token="secret")

    response = client.get(
        "/api/runtime-config/maps",
        headers={
            "host": "remote.example",
            "origin": "https://remote.example",
            "X-API-Token": "secret",
        },
    )

    assert response.status_code == 200


def test_llm_endpoints_return_agent_unavailable_without_disabling_backend(tmp_path, monkeypatch):
    _, client, _ = _prepare_api(tmp_path, monkeypatch, llm_configured=False)

    response = client.post("/api/chat", json={
        "session_id": "no-llm", "request_id": "request-1", "message": "分析活动",
    })

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "agent_unavailable"
    assert response.json()["detail"]["capability"] == "chat"


def test_legacy_web_ui_routes_are_not_exposed(tmp_path, monkeypatch):
    _, client, _ = _prepare_api(tmp_path, monkeypatch)

    calls = [
        ("get", "/api/dashboard/status"),
        ("post", "/api/garmin/connect"),
        ("post", "/api/garmin/download"),
        ("get", "/api/fit-files"),
        ("post", "/api/fit-files/analyze"),
        ("get", "/api/summary"),
        ("post", "/api/strava/upload"),
    ]

    for method, path in calls:
        assert getattr(client, method)(path).status_code == 404


def test_current_internal_api_surface_is_explicit(tmp_path, monkeypatch):
    _, client, _ = _prepare_api(tmp_path, monkeypatch)
    paths = {path for path in client.get("/openapi.json").json()["paths"] if path.startswith("/api/")}

    assert paths == {
        "/api/jobs",
        "/api/jobs/capabilities",
        "/api/jobs/{job_id}",
        "/api/jobs/{job_id}/cancel",
        "/api/jobs/{job_id}/report-rebuild",
        "/api/activities",
        "/api/activities/ingest-fit",
        "/api/activities/fit-import",
        "/api/activities/fit-beacon",
        "/api/activities/{activity_id}/fit",
        "/api/activities/rider-session",
        "/api/activities/{activity_id}",
        "/api/activities/{activity_id}/detail",
        "/api/athlete-profile",
        "/api/runtime-config/maps",
        "/api/user-profile",
        "/api/chat",
        "/api/chat-sessions",
        "/api/chat-sessions/{session_id}",
            "/api/route-narrations/photo",
            "/api/route-narrations/prepare",
            "/api/route-narrations/ride-hint",
            "/api/route-narrations/jobs/{job_id}",
        "/api/route-plans/command",
        "/api/route-plans/select",
        "/api/routes",
        "/api/routes/{route_id}",
        "/api/routes/{route_id}/progress",
        "/api/strava/auth-url",
        "/api/strava/config",
        "/api/strava/connection",
        "/api/strava/exchange-code",
        "/api/strava/routes",
        "/api/strava/routes/refresh",
        "/api/strava/routes/{route_id}/gpx",
        "/api/strava/upload-activity",
        "/api/strava/upload-status/{upload_id}",
    }


def test_rider_session_archive_api_preserves_browser_contract(tmp_path, monkeypatch):
    _, client, _ = _prepare_api(tmp_path, monkeypatch)
    session = {
        "id": "ride-api-1",
        "createdAt": "2026-08-31T08:00:00Z",
        "finishedAt": "2026-08-31T08:30:00Z",
        "exportMetadata": {"activityName": "API Ride", "markVirtualActivity": False},
        "summary": {"metrics": {"ride": {"elapsedSeconds": 1800, "distanceKm": 12.5}}},
        "records": [{"positionLat": 35.0, "positionLong": 139.0}],
    }

    archived = client.post("/api/activities/rider-session", json={
        "session": session,
        "sportType": "Ride",
    })
    invalid = client.post("/api/activities/rider-session", json={"session": None})

    assert archived.status_code == 200
    assert archived.json()["activity"]["id"] == "ride-api-1"
    assert archived.json()["activity"]["name"] == "API Ride"
    assert archived.json()["activity"]["rawSession"]["records"] == session["records"]
    assert invalid.status_code == 400


def test_activity_library_api_preserves_browser_crud_contract(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    rider_root = tmp_path / "rider"
    fit_root = rider_root / "data" / "files" / "fit"
    fit_root.mkdir(parents=True)
    fit = fit_root / "ride.fit"
    fit.write_bytes(b"fit-data")
    monkeypatch.setenv("RIDER_PROJECT_ROOT", str(rider_root))
    monkeypatch.setenv("RIDER_DATA_ROOT", str(rider_root / "data"))
    monkeypatch.setenv("FIT_FILE_DIR", str(fit_root))
    database = rider_root / "data" / "rider-tracker.db"
    store = ActivityStore(database)
    entry = entry_from_fit_summary(
        fit,
        {
            "sport_type": "cycling",
            "start_time_local": "2026-08-29T08:00:00",
            "duration_s": 1800,
            "distance_m": 12000,
        },
        source="fit-import",
    )
    store.upsert_activity({**entry, "name": "Morning Ride"})
    monkeypatch.setattr(api, "ActivityStore", lambda: store)

    listed = client.get("/api/activities?limit=10&offset=0&sport_type=cycling&source=fit-import")
    detail = client.get(f"/api/activities/{entry['activity_key']}")
    renamed = client.patch(
        f"/api/activities/{entry['activity_key']}",
        json={"name": "Renamed Ride"},
    )
    invalid = client.patch(f"/api/activities/{entry['activity_key']}", json={})
    invalid_types = [
        client.patch(f"/api/activities/{entry['activity_key']}", json={"name": value})
        for value in (123, True, {"value": "Renamed"})
    ]
    deleted = client.delete(f"/api/activities/{entry['activity_key']}")

    assert listed.status_code == 200
    assert listed.json()["page"] == {"total": 1, "offset": 0, "limit": 10, "hasMore": False}
    assert listed.json()["summary"]["activityCount"] == 1
    assert detail.json()["activity"]["rawSession"]["activity_key"] == entry["activity_key"]
    assert renamed.json()["activity"]["name"] == "Renamed Ride"
    assert invalid.status_code == 400
    assert [response.status_code for response in invalid_types] == [400, 400, 400]
    assert deleted.json()["activity"]["id"] == entry["activity_key"]
    assert not fit.exists()
    assert client.get(f"/api/activities/{entry['activity_key']}").status_code == 404


def test_activity_delete_keeps_files_outside_managed_fit_root(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    rider_root = tmp_path / "rider"
    fit_root = rider_root / "data" / "files" / "fit"
    fit_root.mkdir(parents=True)
    external_fit = tmp_path / "external.fit"
    external_fit.write_bytes(b"external")
    store = ActivityStore(rider_root / "data" / "rider-tracker.db")
    entry = entry_from_fit_summary(
        external_fit,
        {"sport_type": "cycling", "start_time_local": "2026-08-29T09:00:00"},
    )
    store.upsert_activity(entry)
    monkeypatch.setattr(api, "ActivityStore", lambda: store)
    monkeypatch.setenv("RIDER_PROJECT_ROOT", str(rider_root))
    monkeypatch.setenv("RIDER_DATA_ROOT", str(rider_root / "data"))
    monkeypatch.setenv("FIT_FILE_DIR", str(fit_root))

    response = client.delete(f"/api/activities/{entry['activity_key']}")

    assert response.status_code == 200
    assert external_fit.exists()


def test_activity_mutation_reports_retryable_store_contention(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)

    class BusyActivityStore:
        def rename_rider_activity(self, activity_id, name):
            raise ActivityStoreBusy("Activity library is busy. Retry the operation.")

    monkeypatch.setattr(api, "ActivityStore", BusyActivityStore)

    response = client.patch("/api/activities/fit-1", json={"name": "Renamed"})

    assert response.status_code == 503
    assert response.json()["detail"] == {
        "code": "activity_store_busy",
        "message": "Activity library is busy. Retry the operation.",
        "retryable": True,
    }


def test_saved_route_api_preserves_browser_contract(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    database = tmp_path / "routes.db"
    from storage.database import connect_database, initialize_database
    with connect_database(database) as connection:
        initialize_database(connection)
    monkeypatch.setattr(api, "SavedRouteStore", lambda: SavedRouteStore(database))
    route = {
        "source": "gpx",
        "name": "API route",
        "totalDistanceMeters": 1000,
        "totalElevationGainMeters": 50,
        "hasElevationData": True,
        "points": [
            {"latitude": 31.1, "longitude": 121.1, "distanceMeters": 0},
            {"latitude": 31.2, "longitude": 121.2, "distanceMeters": 1000},
        ],
    }

    created = client.post("/api/routes", json={"route": route, "source": "gpx"})
    assert created.status_code == 201
    route_id = created.json()["route"]["id"]
    assert client.get("/api/routes").json()["routes"][0]["id"] == route_id
    assert client.patch(f"/api/routes/{route_id}", json={"name": "Renamed"}).json()["route"]["name"] == "Renamed"
    paused = client.put(
        f"/api/routes/{route_id}/progress",
        json={"resumeDistanceMeters": 400},
    )
    assert paused.json()["route"]["resumeDistanceMeters"] == 400
    completed = client.put(
        f"/api/routes/{route_id}/progress",
        json={"resumeDistanceMeters": 1000, "status": "completed"},
    )
    assert completed.json()["route"]["progressStatus"] == "completed"
    assert completed.json()["route"]["resumeDistanceMeters"] == 1000
    invalid_progress = client.put(
        f"/api/routes/{route_id}/progress",
        json={"resumeDistanceMeters": 100, "status": "invalid"},
    )
    assert invalid_progress.status_code == 400
    assert client.delete(f"/api/routes/{route_id}/progress").status_code == 200
    assert client.delete(f"/api/routes/{route_id}").status_code == 200
    assert client.get(f"/api/routes/{route_id}").status_code == 404

    invalid = client.post("/api/routes", json={"source": "gpx"})
    assert invalid.status_code == 400
    assert invalid.json()["detail"] == "A route with at least two coordinate points is required."


def test_route_narration_endpoint_only_submits_durable_job(tmp_path, monkeypatch):
    _, client, _ = _prepare_api(tmp_path, monkeypatch)
    response = client.post("/api/route-narrations/prepare", json={
        "route_fingerprint": "route_1234abcd",
        "route_name": "测试路线",
        "total_distance_m": 10000,
        "estimated_duration_min": 30,
        "duration_estimation": {
            "method": "route_profile_at_60pct_ftp",
            "target_power_w": 156,
            "ftp_ratio": 0.6,
        },
        "samples": [
            {"sample_id": "sample_1", "route_distance_m": 0, "latitude": 30, "longitude": 120},
            {"sample_id": "sample_2", "route_distance_m": 10000, "latitude": 30.1, "longitude": 120.1},
        ],
    })

    assert response.status_code == 202
    submitted = response.json()
    assert submitted["kind"] == "route_narration_job"
    assert submitted["status"] == "queued"
    assert submitted["route_fingerprint"] == "route_1234abcd"
    detail = client.get(f"/api/route-narrations/jobs/{submitted['job_id']}")
    assert detail.status_code == 200
    assert detail.json()["job_id"] == submitted["job_id"]


def test_route_narration_photo_endpoint_keeps_google_key_server_side(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    calls = []

    class FakePhotos:
        def __init__(self, api_key):
            assert api_key == "server-google-key"

        def get_photo(self, **kwargs):
            calls.append(kwargs)
            return b"jpeg-bytes", "image/jpeg"

    monkeypatch.setattr(api, "load_config", lambda: {"google": {"api_key": "server-google-key"}})
    monkeypatch.setattr(api, "GooglePlacesClient", FakePhotos)

    response = client.get(
        "/api/route-narrations/photo",
        params={"name": "places/place_1/photos/photo_1", "max_width": 640},
    )

    assert response.status_code == 200
    assert response.content == b"jpeg-bytes"
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["cache-control"] == "private, no-store"
    assert calls == [{"photo_name": "places/place_1/photos/photo_1", "max_width": 640}]


def test_ingest_fit_uses_deterministic_managed_file_service(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    rider_root = tmp_path / "rider"
    fit_root = rider_root / "runtime-data" / "imported-fit"
    fit = fit_root / "manual.fit"
    fit.parent.mkdir(parents=True)
    fit.write_bytes(b"fit")
    monkeypatch.setenv("RIDER_PROJECT_ROOT", str(rider_root))
    monkeypatch.setenv("RIDER_DATA_ROOT", str(rider_root / "runtime-data"))
    monkeypatch.setenv("FIT_FILE_DIR", str(fit_root))
    calls = []
    monkeypatch.setattr(
        api,
        "ingest_fit_activity",
        lambda path, **kwargs: calls.append((path, kwargs)) or {
            "schema_version": "fit_ingestion.v1", "status": "completed",
        },
    )

    response = client.post("/api/activities/ingest-fit", json={
        "path": "runtime-data/imported-fit/manual.fit",
        "activity_id": "fit-manual",
        "source": "fit-import",
        "max_points": 500,
        "route_link": {
            "saved_route_id": "route-1",
            "start_distance_meters": 3200,
            "end_distance_meters": 15540,
        },
    })

    assert response.status_code == 200
    assert calls == [(fit, {
        "activity_key": "fit-manual",
        "source": "fit-import",
        "source_activity_id": None,
        "name": None,
        "max_points": 500,
        "route_link": {
            "saved_route_id": "route-1",
            "start_distance_meters": 3200.0,
            "end_distance_meters": 15540.0,
        },
    })]

    outside = tmp_path / "outside.fit"
    outside.write_bytes(b"fit")
    denied = client.post("/api/activities/ingest-fit", json={
        "path": str(outside),
        "activity_id": "outside-fit",
    })
    assert denied.status_code == 403
    assert len(calls) == 1

    def raise_busy(*_args, **_kwargs):
        raise api.ActivityStoreBusy("Activity library is busy. Retry the operation.")

    monkeypatch.setattr(api, "ingest_fit_activity", raise_busy)
    busy = client.post("/api/activities/ingest-fit", json={
        "path": "runtime-data/imported-fit/manual.fit",
        "activity_id": "fit-manual",
    })
    assert busy.status_code == 503
    assert busy.json()["detail"]["code"] == "activity_store_busy"
    assert busy.json()["detail"]["retryable"] is True


def test_activity_detail_endpoint_returns_cached_contract(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    monkeypatch.setattr(
        api, "get_activity_detail",
        lambda key, max_points=700: {
            "schema_version": "activity_detail.v1",
            "activity": {"activity_key": key},
            "series": {"records": [], "sample_count": 0},
        },
    )

    response = client.get("/api/activities/a1/detail?max_points=500")

    assert response.status_code == 200
    assert response.json()["activity"]["activity_key"] == "a1"


def test_athlete_profile_api_returns_and_updates_rider_settings(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    saved = []
    profile = {"cycling": {"ftp_w": 260}, "shared": {"max_heart_rate": 200}}
    monkeypatch.setattr(api, "get_athlete_profile", lambda: profile)
    monkeypatch.setattr(
        api,
        "update_athlete_profile",
        lambda value: saved.append(value) or {
            "cycling": {"ftp_w": value.get("ftp")},
            "shared": {"weight_kg": value.get("mass")},
        },
    )

    current = client.get("/api/athlete-profile")
    updated = client.put("/api/athlete-profile", json={"profile": {"ftp": 275, "mass": 80}})

    assert current.status_code == 200
    assert current.json()["rider_settings"]["ftp"] == 260
    assert updated.status_code == 200
    assert saved == [{"ftp": 275, "mass": 80}]


def test_strava_owner_endpoints_delegate_to_python_sink(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    from storage.repositories.strava_route_catalog import StravaRouteCatalogStore

    cache_path = tmp_path / "cache" / "strava-routes.json"
    monkeypatch.setattr(api, "StravaRouteCatalogStore", lambda: StravaRouteCatalogStore(cache_path))
    monkeypatch.setattr(api, "load_config", lambda: {
        "strava": {"client_id": "123", "client_secret": "secret"}
    })

    class FakeSink:
        def __init__(self, require_access_token=True):
            self.require_access_token = require_access_token

        def connection_status(self):
            return {"connected": True, "configured": True, "expires_at": 123}

        def build_authorize_url(self, **kwargs):
            return f"https://strava.test/auth?state={kwargs['state']}"

        def exchange_authorization_code(self, code):
            return {"access_token": "token", "athlete": {"id": 1}, "expires_at": 456}

        def list_routes(self, *, per_page):
            assert per_page == 100
            return [{
                "id": 123,
                "name": "三都经典线",
                "distance": 51182.9,
                "elevation_gain": 423,
                "estimated_moving_time": 9813,
                "starred": True,
            }]

        def export_route_gpx(self, route_id):
            assert route_id == 123
            return b"<gpx><trk></trk></gpx>"

    monkeypatch.setattr(api, "StravaSink", FakeSink)

    config = client.get("/api/strava/config")
    connection = client.get("/api/strava/connection")
    auth = client.post("/api/strava/auth-url", json={
        "redirect_uri": "http://localhost/callback",
        "state": "state-1",
    })
    exchange = client.post("/api/strava/exchange-code", json={"code": "code-1"})
    empty_cache = client.get("/api/strava/routes")
    refreshed_routes = client.post("/api/strava/routes/refresh")
    routes = client.get("/api/strava/routes")
    route_gpx = client.get("/api/strava/routes/123/gpx")

    assert config.json()["configured"] is True
    assert connection.json()["connected"] is True
    assert auth.json()["auth_url"].endswith("state=state-1")
    assert exchange.json()["athlete"]["id"] == 1
    assert empty_cache.json()["hasCache"] is False
    assert refreshed_routes.json()["hasCache"] is True
    assert routes.json()["routes"][0]["name"] == "三都经典线"
    assert routes.json()["routes"][0]["distanceMeters"] == 51182.9
    assert route_gpx.headers["content-type"].startswith("application/gpx+xml")
    assert route_gpx.content.startswith(b"<gpx")


def test_strava_activity_upload_and_status_delegate_to_owner_service(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    uploads = []
    monkeypatch.setattr(
        api,
        "upload_stored_activity_fit",
        lambda activity_key, **kwargs: uploads.append((activity_key, kwargs)) or {
            "status": "processing", "upload_id": "upload-7",
        },
    )
    monkeypatch.setattr(
        api,
        "get_strava_upload_status",
        lambda upload_id: {"status": "completed", "upload_id": upload_id, "activity_id": "strava-9"},
    )

    uploaded = client.post("/api/strava/upload-activity", json={
        "activity_key": "fit-7",
        "title": "晨骑",
        "trainer": True,
    })
    status = client.get("/api/strava/upload-status/upload-7")

    assert uploaded.status_code == 200
    assert uploaded.json()["upload_id"] == "upload-7"
    assert uploads == [("fit-7", {
        "title": "晨骑",
        "description": None,
        "trainer": True,
        "commute": False,
        "sport_type": None,
    })]
    assert status.json() == {"status": "completed", "upload_id": "upload-7", "activity_id": "strava-9"}


def test_route_candidate_click_persists_preview_without_archiving_chat_turn(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    session = api.chat_sessions.get_or_create("route-session")
    workspace_id = str(session.context.workspace_id)
    stored = RoutePlanStore().save({
        "schema_version": "route_plan.v1",
        "plan_id": "route-click",
        "workspace_id": workspace_id,
        "active_candidate_id": "candidate_1",
        "candidates": [
            {"candidate_id": "candidate_1", "name": "一"},
            {"candidate_id": "candidate_2", "name": "二"},
        ],
    })

    response = client.post("/api/route-plans/select", json={
        "session_id": "route-session",
        "request_id": "select-1",
        "plan_id": stored["plan_id"],
        "candidate_id": "candidate_2",
        "expected_revision": stored["revision"],
    })

    assert response.status_code == 200
    assert response.json()["active_candidate_id"] == "candidate_2"
    assert RoutePlanStore().get("route-click")["active_candidate_id"] == "candidate_2"


def test_route_command_get_and_confirm_return_full_presentations(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    session = api.chat_sessions.get_or_create("route-command")
    stored = RoutePlanStore().save({
        "schema_version": "route_plan.v1",
        "plan_id": "route-command-plan",
        "workspace_id": str(session.context.workspace_id),
        "title": "虚拟路线",
        "schedule_type": "single_day",
        "active_candidate_id": "candidate_1",
        "planning": {"status": "awaiting_selection", "include_elevation": False},
        "candidates": [{
            "candidate_id": "candidate_1",
            "name": "候选一",
            "distance_km": 20,
            "duration_min": 60,
            "provider": "Google",
            "travel_mode": "BICYCLE",
            "geometry": {
                "type": "LineString",
                "coordinates": [[121.0, 31.0], [121.1, 31.1]],
            },
            "waypoints": [],
        }],
    })

    current = client.post("/api/route-plans/command", json={
        "session_id": "route-command",
        "request_id": "route-get-1",
        "plan_id": stored["plan_id"],
        "operation": "get",
    })
    confirmed = client.post("/api/route-plans/command", json={
        "session_id": "route-command",
        "request_id": "route-confirm-1",
        "plan_id": stored["plan_id"],
        "candidate_id": "candidate_1",
        "operation": "confirm",
        "expected_revision": stored["revision"],
        "saved_route": _confirmed_route_payload(
            stored["plan_id"], "candidate_1", "候选一", 20_000,
        ),
    })

    assert current.status_code == 200
    assert {item["type"] for item in current.json()["presentations"]} == {"table", "route_map"}
    assert current.json()["route_plan"]["schema_version"] == "route_plan_view.v1"
    assert current.json()["route_plan"]["plan_id"] == stored["plan_id"]
    assert confirmed.status_code == 200
    assert confirmed.json()["result"]["planning"]["status"] == "confirmed"
    assert confirmed.json()["route_plan"]["planning_status"] == "confirmed"
    assert confirmed.json()["saved_route"]["agentCandidateId"] == "candidate_1"
    assert RoutePlanStore().get(stored["plan_id"])["planning"]["confirmed_candidate_id"] == "candidate_1"
    assert len(api.SavedRouteStore().list_routes()) == 1


def test_route_command_rejects_unsupported_operation(tmp_path, monkeypatch):
    _, client, _ = _prepare_api(tmp_path, monkeypatch)
    response = client.post("/api/route-plans/command", json={
        "session_id": "route-command",
        "request_id": "route-invalid-1",
        "operation": "delete_everything",
    })
    assert response.status_code == 400


def test_route_command_is_idempotent_and_rejects_stale_revision(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    session = api.chat_sessions.get_or_create("route-cas")
    stored = RoutePlanStore().save({
        "plan_id": "route-cas-plan",
        "workspace_id": str(session.context.workspace_id),
        "active_candidate_id": "candidate-1",
        "planning": {"status": "awaiting_selection"},
        "candidates": [_route_candidate("candidate-1", "候选")],
    })
    request = {
        "session_id": "route-cas",
        "request_id": "confirm-once",
        "plan_id": stored["plan_id"],
        "candidate_id": "candidate-1",
        "operation": "confirm",
        "expected_revision": stored["revision"],
        "saved_route": _confirmed_route_payload(
            stored["plan_id"], "candidate-1", "候选", 20_000,
        ),
    }

    first = client.post("/api/route-plans/command", json=request)
    replay = client.post("/api/route-plans/command", json=request)
    stale = client.post("/api/route-plans/command", json={
        **request,
        "request_id": "stale-confirm",
    })

    assert first.status_code == 200
    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert RoutePlanStore().get(stored["plan_id"])["revision"] == stored["revision"] + 1
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "route_revision_conflict"
    assert stale.json()["detail"]["actual_revision"] == stored["revision"] + 1


def test_route_command_targets_an_explicit_plan_without_mutating_another_plan(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    session = api.chat_sessions.get_or_create("route-multiple-plans")
    workspace_id = str(session.context.workspace_id)
    first = RoutePlanStore().save({
        "plan_id": "route-first",
        "workspace_id": workspace_id,
        "active_candidate_id": "candidate-first",
        "planning": {"status": "awaiting_selection"},
        "candidates": [_route_candidate("candidate-first", "第一条")],
    })
    second = RoutePlanStore().save({
        "plan_id": "route-second",
        "workspace_id": workspace_id,
        "active_candidate_id": "candidate-second",
        "planning": {"status": "awaiting_selection"},
        "candidates": [_route_candidate("candidate-second", "第二条")],
    })

    response = client.post("/api/route-plans/command", json={
        "session_id": "route-multiple-plans",
        "request_id": "confirm-first-plan",
        "plan_id": first["plan_id"],
        "candidate_id": "candidate-first",
        "operation": "confirm",
        "expected_revision": first["revision"],
        "saved_route": _confirmed_route_payload(
            first["plan_id"], "candidate-first", "第一条", 20_000,
        ),
    })

    assert response.status_code == 200
    assert response.json()["route_plan"]["plan_id"] == "route-first"
    assert RoutePlanStore().get("route-first")["planning"]["status"] == "confirmed"
    untouched = RoutePlanStore().get("route-second")
    assert untouched["revision"] == second["revision"]
    assert untouched["planning"]["status"] == "awaiting_selection"


def test_route_command_rejects_request_id_reuse_with_different_payload(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    session = api.chat_sessions.get_or_create("route-replay-conflict")
    stored = RoutePlanStore().save({
        "plan_id": "route-replay-plan",
        "workspace_id": str(session.context.workspace_id),
        "active_candidate_id": "candidate-1",
        "planning": {"status": "awaiting_selection"},
        "candidates": [_route_candidate("candidate-1", "候选")],
    })
    base = {
        "session_id": "route-replay-conflict",
        "request_id": "same-request",
        "plan_id": stored["plan_id"],
        "expected_revision": stored["revision"],
    }

    first = client.post("/api/route-plans/command", json={
        **base,
        "operation": "confirm",
        "candidate_id": "candidate-1",
        "saved_route": _confirmed_route_payload(
            stored["plan_id"], "candidate-1", "候选", 20_000,
        ),
    })
    reused = client.post("/api/route-plans/command", json={
        **base, "operation": "reverse", "candidate_id": "candidate-1",
    })

    assert first.status_code == 200
    assert reused.status_code == 400
    assert "different request payload" in reused.json()["detail"]


def test_route_confirm_rolls_back_plan_when_saved_route_distance_is_invalid(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    session = api.chat_sessions.get_or_create("route-atomic-rollback")
    stored = RoutePlanStore().save({
        "plan_id": "route-atomic-plan",
        "workspace_id": str(session.context.workspace_id),
        "active_candidate_id": "candidate-1",
        "planning": {"status": "awaiting_selection"},
        "candidates": [_route_candidate("candidate-1", "候选")],
    })
    invalid = _confirmed_route_payload(stored["plan_id"], "candidate-1", "候选", 20_000)
    invalid["route"]["totalDistanceMeters"] = 10_000

    response = client.post("/api/route-plans/command", json={
        "session_id": "route-atomic-rollback",
        "request_id": "confirm-invalid-route",
        "plan_id": stored["plan_id"],
        "candidate_id": "candidate-1",
        "operation": "confirm",
        "expected_revision": stored["revision"],
        "saved_route": invalid,
    })

    assert response.status_code == 400
    unchanged = RoutePlanStore().get(stored["plan_id"])
    assert unchanged["revision"] == stored["revision"]
    assert unchanged["planning"]["status"] == "awaiting_selection"
    assert api.SavedRouteStore().list_routes() == []


def test_chat_reuses_context_and_deduplicates_request_id(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    calls = []

    def fake_run(message, *, context, execution_policy):
        calls.append((message, context))
        context.messages.append({"role": "user", "content": message})
        return {
            "answer": f"answer:{message}",
            "status": "completed",
            "context": context,
            "intent": "chat",
            "skill_id": None,
            "executions": [],
            "presentations": [],
            "current_fit_file": "/private/activity.fit",
        }

    monkeypatch.setattr(api, "run_tool_loop", fake_run)

    first = client.post("/api/chat", json={
        "session_id": "session-1", "request_id": "request-1", "message": "第一轮",
    })
    duplicate = client.post("/api/chat", json={
        "session_id": "session-1", "request_id": "request-1", "message": "第一轮",
    })
    second = client.post("/api/chat", json={
        "session_id": "session-1", "request_id": "request-2", "message": "第二轮",
    })

    assert first.status_code == duplicate.status_code == second.status_code == 200
    assert duplicate.json() == first.json()
    assert [item[0] for item in calls] == ["第一轮", "第二轮"]
    assert calls[0][1] is calls[1][1]
    assert [item["content"] for item in calls[1][1].messages] == ["第一轮", "第二轮"]
    detail = client.get("/api/chat-sessions/session-1").json()
    assert [turn["message"] for turn in detail["turns"]] == ["第一轮", "第二轮"]
    assert detail["turns"][0]["response"]["answer"] == "answer:第一轮"
    assert "context" not in detail["turns"][0]["response"]
    from app.chat_sessions import ChatSessionStore
    monkeypatch.setattr(api, "chat_sessions", ChatSessionStore())
    assert client.get("/api/chat-sessions/session-1").json()["turns"] == detail["turns"]



def test_chat_rejects_request_id_reuse_with_different_message(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr(api, "run_tool_loop", lambda message, *, context, execution_policy: (
        calls.append(message) or {"answer": "ok", "status": "completed", "intent": "chat"}
    ))

    first = client.post("/api/chat", json={
        "session_id": "session-1", "request_id": "request-1", "message": "第一轮",
    })
    conflict = client.post("/api/chat", json={
        "session_id": "session-1", "request_id": "request-1", "message": "另一条消息",
    })

    assert first.status_code == 200
    assert conflict.status_code == 409
    assert calls == ["第一轮"]


def test_chat_applies_route_options_only_for_current_request(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch, route_configured=True)
    seen = []

    def run(message, *, context, execution_policy):
        seen.append((
            message,
            dict(context.route_request_options),
            execution_policy.request_mode,
            execution_policy.required_tool_name,
        ))
        return {"answer": "ok", "status": "completed", "intent": "route_advice"}

    monkeypatch.setattr(api, "run_tool_loop", run)
    def route_run(task, *, history):
        seen.append((task.message, task.options, "route_plan", "create_route_plan"))
        return {"answer": "ok", "status": "clarification_required"}, []
    monkeypatch.setattr(api, "run_route_agent", route_run)
    first = client.post("/api/chat", json={
        "session_id": "session-1", "request_id": "request-1", "message": "生成虚拟路线",
        "request_mode": "route_plan", "route_action": "create",
        "route_options": {"include_elevation": False},
    })
    second = client.post("/api/chat", json={
        "session_id": "session-1", "request_id": "request-2", "message": "普通聊天",
    })

    assert first.status_code == second.status_code == 200
    assert seen == [
        ("生成虚拟路线", {"include_elevation": False}, "route_plan", "create_route_plan"),
        ("普通聊天", {}, "chat", None),
    ]
    assert api.chat_sessions.get_or_create("session-1").context.route_request_options == {}


def test_chat_refine_route_policy_accepts_create_or_update(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch, route_configured=True)
    seen = []

    def run(message, *, context, execution_policy):
        seen.append(execution_policy.completion_tool_names)
        return {"answer": "ok", "status": "completed", "intent": "route_advice"}

    def route_run(task, *, history):
        from agent.main_agent.execution_policy import TurnExecutionPolicy
        seen.append(TurnExecutionPolicy.route_plan(task.action).completion_tool_names)
        return {"answer": "ok", "status": "clarification_required"}, []
    monkeypatch.setattr(api, "run_route_agent", route_run)
    response = client.post("/api/chat", json={
        "session_id": "session-1", "request_id": "request-refine",
        "message": "把杭州路线改成安纳西路线",
        "request_mode": "route_plan", "route_action": "refine",
    })

    assert response.status_code == 200
    assert seen == [frozenset({"create_route_plan", "update_route_plan"})]


def test_chat_rejects_route_mode_without_an_explicit_action(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch, route_configured=True)
    calls = []
    monkeypatch.setattr(
        api,
        "run_tool_loop",
        lambda message, *, context, execution_policy: calls.append(message),
    )

    response = client.post("/api/chat", json={
        "session_id": "session-1",
        "request_id": "request-1",
        "message": "生成路线",
        "request_mode": "route_plan",
    })

    assert response.status_code == 400
    assert calls == []


def test_chat_idempotency_fingerprint_includes_route_action(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch, route_configured=True)
    monkeypatch.setattr(api, "run_route_agent", lambda task, *, history: ({
        "answer": "ok", "status": "clarification_required",
    }, []))
    monkeypatch.setattr(api, "run_tool_loop", lambda message, *, context, execution_policy: {
        "answer": "ok", "status": "completed", "intent": "route_advice",
    })
    base = {
        "session_id": "session-1",
        "request_id": "request-1",
        "message": "调整路线",
        "request_mode": "route_plan",
    }

    first = client.post("/api/chat", json={**base, "route_action": "create"})
    conflicting = client.post("/api/chat", json={**base, "route_action": "update"})

    assert first.status_code == 200
    assert conflicting.status_code == 409


def test_chat_returns_only_public_execution_and_presentation_fields(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    monkeypatch.setattr(api, "run_tool_loop", lambda message, *, context, execution_policy: {
        "answer": "完成",
        "status": "completed",
        "context": {"secret": True},
        "intent": "training_history",
        "skill_id": "analyze-training-history",
        "executions": [{
            "index": 0,
            "tool": "analyze_training_history",
            "status": "completed",
            "input": {"path": "/private/activity.fit"},
            "result": {"private": "raw"},
            "navigation_before": {"private": True},
        }],
        "presentations": [{
            "schema_version": "presentation.v1",
            "presentation_id": "history-table",
            "type": "table",
            "title": "训练趋势对比",
            "data": {"rows": []},
            "source": {"tool": "analyze_training_history"},
        }],
        "current_fit_file": "/private/activity.fit",
    })

    response = client.post("/api/chat", json={
        "session_id": "session-1", "request_id": "request-1", "message": "最近训练如何",
    })
    body = response.json()

    assert response.status_code == 200
    assert set(body) == {"schema_version", "answer", "status", "intent", "skill_id", "executions", "presentations"}
    assert body["schema_version"] == "agent_turn.v1"
    assert body["executions"] == [{
        "index": 0,
        "tool": "analyze_training_history",
        "status": "completed",
        "message": None,
        "error": None,
    }]
    assert body["presentations"][0]["type"] == "table"
    assert "/private/activity.fit" not in str(body)


def test_chat_exposes_structured_provider_failure_without_raw_tool_data(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch, route_configured=True)
    monkeypatch.setattr(api, "run_route_agent", lambda task, *, history: ({
        "answer": "路线服务暂时不可用，请稍后重试。",
        "status": "provider_error",
        "intent": "route_advice",
        "skill_id": "plan-routes",
        "executions": [{
            "index": 0,
            "tool": "create_route_plan",
            "status": "failed",
            "message": "路线服务暂时不可用，请稍后重试。",
            "error": "provider_unavailable",
            "code": "provider_unavailable",
            "provider": "google_places",
            "stage": "place_search",
            "retryable": True,
            "input": {"api_key": "secret"},
            "result": {"upstream": "raw"},
        }],
    }, []))

    response = client.post("/api/chat", json={
        "session_id": "session-1",
        "request_id": "request-1",
        "message": "生成京都路线",
        "request_mode": "route_plan",
        "route_action": "create",
    })

    assert response.status_code == 200
    assert response.json()["executions"][0] == {
        "index": 0,
        "tool": "create_route_plan",
        "status": "failed",
        "message": "路线服务暂时不可用，请稍后重试。",
        "error": "provider_unavailable",
        "code": "provider_unavailable",
        "provider": "google_places",
        "stage": "place_search",
        "retryable": True,
    }


def test_route_entry_isolated_from_main_chat_and_reference_is_idempotent(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch, route_configured=True)
    parent = api.chat_sessions.get_or_create("session-1").context
    parent.messages = [{"role": "user", "content": "分析活动"}]
    calls = []
    def route_run(task, *, history):
        calls.append((task, history))
        return {"status": "clarification_required", "answer": "哪个城市？", "route_task": {
            "schema_version": "route_task.v1", "status": "clarification_required",
            "request_id": task.request_id, "action": None, "plan_id": None, "revision": None,
        }}, [{"role": "assistant", "content": "哪个城市？"}]
    monkeypatch.setattr(api, "run_route_agent", route_run)
    monkeypatch.setattr(api, "run_tool_loop", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Main Agent called")))
    request = {"session_id": "session-1", "request_id": "request", "message": "规划一圈",
               "request_mode": "route_plan", "route_action": "refine",
               "route_reference": {"plan_id": "plan", "revision": 1}}
    response = client.post("/api/chat", json=request)
    assert response.status_code == 200 and response.json()["route_task"]["status"] == "clarification_required"
    assert client.post("/api/chat", json=request).json() == response.json()
    assert len(calls) == 1 and parent.messages == [{"role": "user", "content": "分析活动"}]
    assert parent.route_messages == [{"role": "assistant", "content": "哪个城市？"}]
    assert client.post("/api/chat", json={**request, "route_reference": {"plan_id": "plan", "revision": 2}}).status_code == 409


def test_chat_uses_existing_api_token_boundary(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch, web_api_token="chat-token")
    monkeypatch.setattr(api, "run_tool_loop", lambda message, *, context, execution_policy: {
        "answer": "ok", "status": "completed", "intent": "chat",
    })
    payload = {"session_id": "session-1", "request_id": "request-1", "message": "hello"}

    assert client.post("/api/chat", json=payload).status_code == 401
    assert client.post(
        "/api/chat", json=payload, headers={"X-API-Token": "chat-token"},
    ).status_code == 200


def _route_candidate(candidate_id: str, name: str, distance_m: float = 20_000) -> dict:
    return {
        "candidate_id": candidate_id,
        "name": name,
        "distance_m": distance_m,
        "provider": "Google",
        "travel_mode": "BICYCLE",
        "geometry": {
            "type": "LineString",
            "coordinates": [[121.0, 31.0], [121.1, 31.1]],
        },
        "waypoints": [],
    }


def _confirmed_route_payload(
    plan_id: str,
    candidate_id: str,
    name: str,
    distance_m: float,
) -> dict:
    route = {
        "source": "agent-planned",
        "name": name,
        "totalDistanceMeters": distance_m,
        "totalElevationGainMeters": 0,
        "hasElevationData": False,
        "isDraft": True,
        "agentPlanId": plan_id,
        "agentCandidateId": candidate_id,
        "mapGeometry": [
            {"lat": 31.0, "lng": 121.0},
            {"lat": 31.1, "lng": 121.1},
        ],
        "points": [
            {"latitude": 31.0, "longitude": 121.0, "distanceMeters": 0},
            {"latitude": 31.1, "longitude": 121.1, "distanceMeters": distance_m},
        ],
    }
    return {
        "route": route,
        "source": "agent",
        "name": name,
        "agentPlanId": plan_id,
        "agentCandidateId": candidate_id,
        "metadata": {},
    }


def test_chat_draft_open_keeps_owner_and_selection_without_replanning(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    owner = api.chat_sessions.get_or_create("main-owner")
    stored = RoutePlanStore().save({
        "plan_id": "cross-entry-plan", "workspace_id": owner.context.workspace_id,
        "active_candidate_id": "candidate-1", "planning": {"status": "awaiting_selection"},
        "candidates": [_route_candidate("candidate-1", "候选")],
    })
    owner.context.route_reference = {"plan_id": "current-B", "revision": 7}
    owner.context.route_messages = [{"role": "user", "content": "继续修改 B"}]
    def forbidden(*args, **kwargs):
        raise AssertionError("opening a draft must not invoke a model")
    monkeypatch.setattr(api, "run_tool_loop", forbidden)
    monkeypatch.setattr(api, "run_route_agent", forbidden)
    request = {"session_id": "main-owner", "request_id": "open-draft", "operation": "get", "plan_id": stored["plan_id"], "expected_revision": stored["revision"]}
    opened = client.post("/api/route-plans/command", json=request)
    assert opened.status_code == 200
    assert opened.json()["route_plan"]["revision"] == stored["revision"]
    assert owner.context.route_reference == {"plan_id": "current-B", "revision": 7}
    foreign = client.post("/api/route-plans/command", json={**request, "session_id": "different-owner"})
    assert foreign.status_code == 400
    assert "does not belong" in foreign.json()["detail"]
    assert RoutePlanStore().get(stored["plan_id"])["revision"] == stored["revision"]

    # Even an accepted get and a replay cannot switch the pending task.
    assert client.post("/api/route-plans/command", json=request).status_code == 200
    newer = RoutePlanStore().save(stored, expected_revision=stored["revision"])
    stale = client.post("/api/route-plans/command", json={**request, "request_id": "stale-open"})
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "route_revision_conflict"
    latest = client.post("/api/route-plans/command", json={**request, "request_id": "latest-read", "expected_revision": newer["revision"]})
    assert latest.status_code == 200
    assert owner.context.route_reference == {"plan_id": "current-B", "revision": 7}
    assert owner.context.route_messages == [{"role": "user", "content": "继续修改 B"}]


def test_chat_does_not_require_activity_analysis_capability(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    monkeypatch.setattr(api, "build_backend_capabilities", lambda _: {
        "llm": "ready", "capabilities": {"activity_analysis": False, "ai_route_planning": True},
    })
    monkeypatch.setattr(api, "run_tool_loop", lambda *args, **kwargs: {"status": "completed", "answer": "可以规划路线"})
    response = client.post("/api/chat", json={"session_id": "route-only", "request_id": "consult", "message": "支持哪些路线功能？"})
    assert response.status_code == 200
    assert response.json()["answer"] == "可以规划路线"


def test_route_page_new_task_failure_does_not_leave_old_task_target(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch, route_configured=True)
    context = api.chat_sessions.get_or_create("new-france").context
    old = RoutePlanStore().save({
        "plan_id": "japan", "workspace_id": context.workspace_id,
        "active_candidate_id": "candidate-1", "planning": {"status": "awaiting_selection"},
        "candidates": [_route_candidate("candidate-1", "日本路线")],
    })
    context.route_reference = {"plan_id": old["plan_id"], "revision": old["revision"]}
    context.route_messages = [{"role": "user", "content": "日本路线"}]
    def fail(task, *, history):
        assert task.plan_id is None and history == []
        return {"status": "provider_error", "answer": "法国地点连接失败",
                "route_task": {"status": "failed", "action": "create"},
                "error": {"code": "provider_connection_failed", "retryable": True}}, [
                    {"role": "user", "content": "另建法国路线"}]
    monkeypatch.setattr(api, "run_route_agent", fail)
    response = client.post("/api/chat", json={
        "session_id": "new-france", "request_id": "create-france", "message": "另建法国路线",
        "request_mode": "route_plan", "route_action": "create",
    })
    assert response.status_code == 200
    assert context.route_reference is None
    assert context.route_messages == [{"role": "user", "content": "另建法国路线"}]
    # Previewing a previous plan remains possible without selecting it as
    # the pending France task's target.
    preview = client.post("/api/route-plans/command", json={
        "session_id": "new-france", "request_id": "preview-old", "operation": "select",
        "plan_id": old["plan_id"], "candidate_id": "candidate-1", "expected_revision": old["revision"],
    })
    assert preview.status_code == 200
    assert context.route_reference is None
    assert context.route_messages == [{"role": "user", "content": "另建法国路线"}]


def test_route_chat_stream_preserves_final_result_and_idempotency(tmp_path, monkeypatch):
    import json
    api, client, _ = _prepare_api(tmp_path, monkeypatch, route_configured=True)
    calls = []
    from integrations.route_providers import amap_throttle
    monkeypatch.setattr(amap_throttle, "sleep", lambda seconds: None)
    def run(task, *, history, on_progress):
        calls.append(task)
        amap_throttle.retry_wait(0)
        on_progress({'stage': 'search_cycling_routes', 'status': 'running'})
        on_progress({'stage': 'search_cycling_routes', 'status': 'completed'})
        return {'status': 'clarification_required', 'answer': '从哪里出发？',
                'route_task': {'status': 'clarification_required'}}, history
    monkeypatch.setattr(api, 'run_route_agent', run)
    body = {'session_id': 'stream', 'request_id': 'turn', 'message': '京都30km',
            'request_mode': 'route_plan', 'route_action': 'create'}
    response = client.post('/api/chat', json=body, headers={'Accept': 'application/x-ndjson'})
    events = [json.loads(line) for line in response.text.splitlines() if line.strip()]
    assert [e['type'] for e in events] == ['progress', 'progress', 'progress', 'progress', 'result']
    assert events[0]['stage'] == 'map_retry'
    assert events[0]['label'] == '地图服务繁忙，正在等待重试'
    assert all(e['schema_version'] == 'route_stream.v1' for e in events)
    assert events[-1]['result']['status'] == 'clarification_required'
    assert client.post('/api/chat', json=body).json() == events[-1]['result']
    assert len(calls) == 1


def test_route_stream_requires_authentication(tmp_path, monkeypatch):
    _, client, _ = _prepare_api(tmp_path, monkeypatch, web_api_token='secret')
    response = client.post('/api/chat', json={'session_id': 's', 'request_id': 'r',
        'message': '京都', 'request_mode': 'route_plan', 'route_action': 'create'},
        headers={'Accept': 'application/x-ndjson'})
    assert response.status_code in (401, 403)


def test_route_stream_error_keeps_progress_and_hides_internal_exception(tmp_path, monkeypatch):
    import json
    api, client, _ = _prepare_api(tmp_path, monkeypatch, route_configured=True)
    def fail(task, *, history, on_progress):
        on_progress({'stage': 'search_cycling_routes', 'status': 'completed'})
        raise RuntimeError('private-provider-details')
    monkeypatch.setattr(api, 'run_route_agent', fail)
    response = client.post('/api/chat', json={'session_id': 's', 'request_id': 'r',
        'message': '京都', 'request_mode': 'route_plan', 'route_action': 'create'},
        headers={'Accept': 'application/x-ndjson'})
    events = [json.loads(line) for line in response.text.splitlines() if line.strip()]
    assert [e['type'] for e in events] == ['progress', 'error']
    assert 'private-provider-details' not in response.text


def test_session_api_restores_transcript_and_deletes_without_llm(tmp_path, monkeypatch):
    api, client, _ = _prepare_api(tmp_path, monkeypatch, llm_configured=False)
    response = client.post("/api/chat-sessions", json={"session_id": "visible", "kind": "route_plan"})
    assert response.status_code == 200
    session = api.chat_sessions.get_or_create("visible")
    session.record_turn("one", "京都环线", {"answer": "已生成", "status": "completed"})
    session.cache_response("one", "payload", {"answer": "已生成"})
    detail = client.get("/api/chat-sessions/visible").json()
    assert detail["schema_version"] == "agent_session.v1"
    assert detail["turns"][0]["message"] == "京都环线"
    assert len(client.get("/api/chat-sessions?kind=route_plan").json()["sessions"]) == 1
    assert client.get("/api/chat-sessions?kind=chat").json()["sessions"] == []
    assert client.delete("/api/chat-sessions/visible").status_code == 200
    assert client.post("/api/chat-sessions", json={"session_id": "visible"}).status_code == 409
    assert client.get("/api/chat-sessions/missing").status_code == 404


def test_session_api_requires_same_auth_as_chat(tmp_path, monkeypatch):
    _, client, _ = _prepare_api(tmp_path, monkeypatch, web_api_token="test-secret")
    for method, path in [("get", "/api/chat-sessions"), ("get", "/api/chat-sessions/one"), ("delete", "/api/chat-sessions/one")]:
        assert getattr(client, method)(path).status_code == 401


def test_main_chat_stream_preserves_final_result_and_idempotency(tmp_path, monkeypatch):
    import json
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    calls = []
    def run(message, *, context, execution_policy, on_progress):
        calls.append(message)
        on_progress({'stage': 'reasoning', 'status': 'running', 'label': '分析需求'})
        return {'status': 'completed', 'answer': '普通回答', 'executions': []}
    monkeypatch.setattr(api, 'run_tool_loop', run)
    body = {'session_id': 'main-stream', 'request_id': 'one', 'message': '你好', 'request_mode': 'chat'}
    response = client.post('/api/chat', json=body, headers={'Accept': 'application/x-ndjson'})
    events = [json.loads(line) for line in response.text.splitlines() if line.strip()]
    assert all(e['schema_version'] == 'agent_stream.v1' for e in events)
    assert [e['type'] for e in events] == ['progress', 'result']
    assert client.post('/api/chat', json=body).json() == events[-1]['result']
    assert len(calls) == 1


def test_daily_itinerary_command_persists_failure_and_rejects_stale_revision(tmp_path,monkeypatch):
    from services.route import daily_itinerary as daily
    from storage.repositories.route import RoutePlanStore
    api,client,_=_prepare_api(tmp_path,monkeypatch,route_configured=True)
    p=daily.draft_itinerary(workspace_id='web-chat:daily',title='两日骑行',country_code='CN',candidates=[{'stages':[
        {'day':1,'waypoints':['A','B']},{'day':2,'waypoints':['B','C']}]}])
    p=RoutePlanStore().save(p)
    def fail(*a,**kw): raise RuntimeError('地图限流预算已耗尽')
    monkeypatch.setattr(daily,'route_candidate',fail)
    body={'session_id':'daily','request_id':'generate1','plan_id':p['plan_id'],
          'operation':'generate_day','candidate_id':'day_1','expected_revision':p['revision']}
    response=client.post('/api/route-plans/command',json=body)
    assert response.status_code==200,response.text
    value=response.json()
    assert value['status']=='failed'
    assert value['error']['code']=='route_day_failed'
    assert value['route_operation']['revision']==value['route_plan']['revision']
    assert value['route_plan']['candidates'][0]['day_status']=='failed'
    assert value['route_plan']['candidates'][1]['day_status']=='pending'
    assert client.post('/api/route-plans/command',json=body).json()==value
    assert client.post('/api/route-plans/command',json={**body,'request_id':'stale'}).status_code==409


def test_strava_refresh_tls_failure_is_bounded_and_does_not_publish(tmp_path, monkeypatch, caplog):
    import requests
    from integrations.strava import StravaSink

    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    calls = []
    def post(url, **kwargs):
        calls.append(url)
        raise requests.exceptions.SSLError('private-refresh-token must never appear')
    monkeypatch.setattr(requests, 'post', post)
    def upload(*args, **kwargs):
        return StravaSink(config={'strava': {
            'client_id': 'test', 'client_secret': 'test-secret',
            'refresh_token': 'test-refresh', 'expires_at': 1,
            'token_store': str(tmp_path / 'isolated-token.json'),
        }}).upload_fit(str(tmp_path / 'unused.fit'))
    monkeypatch.setattr(api, 'upload_stored_activity_fit', upload)

    response = client.post('/api/strava/upload-activity', json={'activity_key': 'test'})

    assert response.status_code == 502
    assert 'HTTPS' in response.json()['detail']
    assert '未确认发布成功' in response.json()['detail']
    assert calls == ['https://www.strava.com/oauth/token']
    assert 'operation=upload error=SSLError' in caplog.text
    assert 'private-refresh-token' not in caplog.text + response.text
    assert all(record.exc_info is None for record in caplog.records)


def test_strava_status_timeout_and_exchange_connection_failure(tmp_path, monkeypatch):
    import requests
    api, client, _ = _prepare_api(tmp_path, monkeypatch)
    def timeout(*args, **kwargs):
        raise requests.exceptions.Timeout('sensitive timeout')
    monkeypatch.setattr(api, 'get_strava_upload_status', timeout)
    response = client.get('/api/strava/upload-status/123')
    assert response.status_code == 504
    assert '超时' in response.json()['detail']
    class Sink:
        def __init__(self, **kwargs): pass
        def exchange_authorization_code(self, code):
            raise requests.exceptions.ConnectionError('secret-code')
    monkeypatch.setattr(api, 'StravaSink', Sink)
    response = client.post('/api/strava/exchange-code', json={'code': 'test-code'})
    assert response.status_code == 502
    assert 'secret-code' not in response.text
