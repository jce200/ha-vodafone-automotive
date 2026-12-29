"""Runs the integration against an imitation of the server.

Payload shapes follow the demo data in the app; all values are invented.
"""

from base64 import b64encode
from datetime import UTC, datetime, timedelta

from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.vodafone_automotive import api
from custom_components.vodafone_automotive.const import DOMAIN
from custom_components.vodafone_automotive.diagnostics import (
    async_get_config_entry_diagnostics,
)

LOGIN = {"username": "Tester", "password": "geheim-wachtwoord"}


def millis(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


class FakeCloud:
    """Behaves like the server as far as the app shows it."""

    def __init__(self) -> None:
        self.password = LOGIN["password"]
        self.sessions: set[str] = set()
        self.logins = 0
        self.calls: list[tuple[str, dict]] = []
        self.command_answers: list[dict] = []
        self.theft_error = False
        self.html = False
        self.properties_error = False
        self.login_extra: dict = {}
        self.stat_auth: list[str] = []
        self.extra_trip_end: datetime | None = None
        self.property_date = "2026-12-01T15:00:00"
        self.stat_status = 200
        self.device = {
            "isUnderTheft": "false",
            "specialMode": "GARAGE=N|TRANSPORT=N|FORCED_UNSET=N",
            "backupBatteryValue": "4.138",
            "vehicleBatteryValue": "12.56",
            "engineLock": "0",
            "engineStatus": "OFF",
            "GPSDate": "2026-12-01T07:12:23",
            "GPSLatitude": "+50.10000",
            "GPSLongitude": "+004.20000",
            "GPSSpeed": "0.0",
            "GSMSignalLevel": "23",
            "deviceStatus": "SET",
            "deviceDataDate": "2026-12-01T14:58:54",
        }
        self.events = [
            {
                "id": "1",
                "reason": "zou",
                "creationDate": "2026-12-01T09:57:54",
                "GPSLatitude": "+51.00000",
                "GPSLongitude": "+004.00000",
                "GPSSpeed": 27.0,
            }
        ]
        self.privileges = [
            "MOB_TRIP_REPORT",
            "MOB_SPECIAL_MODES",
            "MOB_FIND_MY_CAR_ACCESS",
        ]

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_route("*", "/svr/{path:.*}", self.handle)
        app.router.add_get("/stat/lastPosition", self.last_position)
        return app

    @staticmethod
    def error(code: str) -> web.Response:
        return web.json_response({"error": {"code": code, "message": "x"}})

    async def last_position(self, request: web.Request) -> web.Response:
        self.stat_auth.append(request.headers["Authorization"])
        assert request.headers["apikey"] == api.APP_API_KEY
        assert request.query["ccn"] == "0000002222"
        if self.stat_status != 200:
            return web.Response(status=self.stat_status)
        if request.headers["Authorization"].startswith("Basic "):
            assert request.headers["customerAuth"] == "true"
            assert "X_MOBILE_OS" not in request.headers
            assert "sessionId" not in request.cookies
        else:
            assert request.headers["Authorization"] == "Bearer tok"
        return web.json_response(
            {
                "latitude": 53.5,
                "longitude": 6.5,
                "heading": 90,
                "systemDate": "2026-12-02T10:00:00.000Z",
            }
        )

    async def handle(self, request: web.Request) -> web.Response:
        path = request.match_info["path"]
        form = dict(await request.post())
        self.calls.append((path, form))
        assert request.headers["apikey"] == api.APP_API_KEY
        if self.html:
            return web.Response(text="<html>blocked</html>", content_type="text/html")
        if path == "session/SSO":
            expected = api.password_fields(self.password)
            if form["login"] != "Tester" or any(
                form[key] != value for key, value in expected.items()
            ):
                return self.error("error.login.failed")
            self.logins += 1
            session = f"session{self.logins}"
            self.sessions = {session}
            return web.json_response(
                {
                    "user": "1",
                    "sessionId": session,
                    "smiAccount": False,
                    **self.login_extra,
                }
            )
        if request.cookies.get("sessionId") not in self.sessions:
            return self.error("error.session.invalid")
        if path == "contract/list":
            return web.json_response(
                {
                    "contract": [
                        {
                            "contractId": 2222,
                            "deviceId": 3,
                            "contractNumber": "0000002222",
                            "isUnderTheft": False,
                            "asset": {
                                "maker": "BMW",
                                "model": "1 SERIES",
                                "plateNumber": "PLATE-SECRET",
                                "vin": "VIN-SECRET",
                            },
                            "privilegeList": {"privilege": self.privileges},
                        }
                    ]
                }
            )
        if path == "device/3/data":
            if self.theft_error:
                return self.error("error.theft.in.progress")
            return web.json_response(self.device)
        if path == "device/3/properties":
            if self.properties_error:
                return web.Response(status=403)
            return web.json_response(
                {
                    "property": [
                        {"key": "GPSLatitude", "value": "+52.25"},
                        {"key": "GPSLongitude", "value": "+005.50"},
                        {"key": "GPSSpeed", "value": "31"},
                        {"key": "GPSDirection", "value": "180"},
                        {"key": "D_GPS_DATE", "updateDate": self.property_date},
                        {"address": {"city": "X"}},
                    ]
                }
            )
        if path.startswith("device/3/events/20"):
            assert request.query["type"] == "CONNECTED_CAR"
            return web.json_response({"event": self.events})
        if path == "device/3/trips/summary/v2":
            start = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
            trips = {
                "tripIds": [1, 2, 3],
                "departureGPSDates": [
                    millis(start),
                    millis(start + timedelta(hours=5)),
                    millis(start + timedelta(hours=9)),
                ],
                "arrivalGPSDates": [
                    millis(start + timedelta(minutes=10)),
                    millis(start + timedelta(hours=5, minutes=23)),
                    millis(start + timedelta(hours=9, minutes=1)),
                ],
                "distances": [17.0, 264.0, 0.2],
                "runningTimes": [207, 0, 60],
                "maxSpeeds": [64, 107, 5],
            }
            if end := self.extra_trip_end:
                trips["tripIds"].append(4)
                trips["departureGPSDates"].append(millis(end - timedelta(minutes=21)))
                trips["arrivalGPSDates"].append(millis(end))
                trips["distances"].append(23.8)
                trips["runningTimes"].append(1260)
                trips["maxSpeeds"].append(90)
            return web.json_response([trips])
        if path.startswith("command/"):
            return web.json_response({"commandStatus": self.command_answers.pop(0)})
        return web.Response(status=404)

    def commands(self) -> list[tuple[str, dict]]:
        return [call for call in self.calls if call[0].startswith("command/")]


@pytest.fixture
async def cloud(monkeypatch, enable_custom_integrations, socket_enabled):
    fake = FakeCloud()
    server = TestServer(fake.app())
    await server.start_server()
    monkeypatch.setattr(api, "BASE_URL", str(server.make_url("/svr/")))
    monkeypatch.setattr(api, "STAT_URL", str(server.make_url("/stat/")))
    monkeypatch.setattr(api, "COMMAND_POLL_INTERVAL", 0)
    # The test server lives on 127.0.0.1; by default cookies skip IP addresses.
    monkeypatch.setattr(
        "custom_components.vodafone_automotive.CookieJar",
        lambda: __import__("aiohttp").CookieJar(unsafe=True),
    )
    yield fake
    await server.close()


async def start(hass, **options) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, data=LOGIN, options=options, unique_id="tester"
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def state(hass, entity_id):
    found = hass.states.get(entity_id)
    assert found, f"{entity_id} missing from {sorted(hass.states.async_entity_ids())}"
    return found.state


async def test_entities(hass, cloud):
    entry = await start(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert state(hass, "sensor.bmw_1_series_vehicle_battery") == "12.56"
    assert state(hass, "sensor.bmw_1_series_protection") == "set"
    assert state(hass, "sensor.bmw_1_series_last_alert") == "geofence_left"
    # 264 hundreds of metres; the 20 m trip is ignored
    assert state(hass, "sensor.bmw_1_series_last_trip_distance") == "26.4"
    assert float(state(hass, "sensor.bmw_1_series_last_trip_duration")) == 23
    assert state(hass, "binary_sensor.bmw_1_series_engine") == "off"
    assert state(hass, "binary_sensor.bmw_1_series_theft") == "off"
    tracker = hass.states.get("device_tracker.bmw_1_series")
    assert (tracker.attributes["latitude"], tracker.attributes["longitude"]) == (
        52.25,
        5.5,
    )
    assert not cloud.commands()
    assert not hass.states.async_entity_ids("switch")
    assert not hass.states.async_entity_ids("button")
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_position_sources(hass, cloud):
    cloud.properties_error = True
    entry = await start(hass)
    tracker = hass.states.get("device_tracker.bmw_1_series")
    assert tracker.attributes["latitude"] == 50.1  # from device data
    cloud.login_extra = {"smiAccount": "true", "access_token": "tok"}
    cloud.sessions.clear()
    await entry.runtime_data.async_refresh()
    await entry.runtime_data.async_refresh()
    tracker = hass.states.get("device_tracker.bmw_1_series")
    assert tracker.attributes["latitude"] == 53.5
    assert cloud.stat_auth[-1] == "Bearer tok"


async def test_last_position_with_account(hass, cloud):
    """This build of the app: no token, the account itself as Basic auth."""
    cloud.login_extra = {"smiAccount": True}
    entry = await start(hass)
    tracker = hass.states.get("device_tracker.bmw_1_series")
    assert tracker.attributes["latitude"] == 53.5
    account = f"{LOGIN['username']}:{LOGIN['password']}".encode()
    expected = "Basic " + b64encode(account).decode()
    assert cloud.stat_auth == [expected]
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["smi_account"] is True
    assert diagnostics["vehicles"][0]["position_source"] == "last_position"
    assert LOGIN["password"] not in str(diagnostics)


async def test_last_position_not_for_other_accounts(hass, cloud):
    await start(hass)
    assert cloud.stat_auth == []
    assert (
        hass.states.get("device_tracker.bmw_1_series").attributes["latitude"] == 52.25
    )


@pytest.mark.parametrize("status", [401, 403])
async def test_last_position_refused_is_not_repeated(hass, cloud, status, caplog):
    cloud.login_extra = {"smiAccount": True}
    cloud.stat_status = status
    entry = await start(hass)
    await entry.runtime_data.async_refresh()
    await entry.runtime_data.async_refresh()
    assert len(cloud.stat_auth) == 1  # asked once, then left alone
    assert cloud.logins == 1  # and it did not disturb the session
    assert entry.state is ConfigEntryState.LOADED
    assert (
        hass.states.get("device_tracker.bmw_1_series").attributes["latitude"] == 52.25
    )
    assert LOGIN["password"] not in caplog.text
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["last_position_refused"] is True


async def test_last_position_outage_is_retried(hass, cloud):
    cloud.login_extra = {"smiAccount": True}
    cloud.stat_status = 503
    entry = await start(hass)
    cloud.stat_status = 200
    await entry.runtime_data.async_refresh()
    assert len(cloud.stat_auth) == 2
    assert hass.states.get("device_tracker.bmw_1_series").attributes["latitude"] == 53.5


async def test_newest_position_wins(hass, cloud):
    """Device data carries a later fix than the properties."""
    cloud.device["GPSDate"] = "2026-12-01T16:30:00"
    entry = await start(hass)
    tracker = hass.states.get("device_tracker.bmw_1_series")
    assert tracker.attributes["latitude"] == 50.1
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["vehicles"][0]["position_source"] == "device_data"
    cloud.device["GPSDate"] = "2026-12-01T07:12:23"
    await entry.runtime_data.async_refresh()
    tracker = hass.states.get("device_tracker.bmw_1_series")
    assert tracker.attributes["latitude"] == 52.25


def server_time(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S")


def reported_running(cloud, ago: timedelta) -> datetime:
    """The last report of the car says the engine runs."""
    moment = datetime.now(UTC).replace(microsecond=0) - ago
    cloud.device |= {
        "engineStatus": "ON",
        "engineStatusUpdateDate": server_time(moment),
        "deviceDataDate": server_time(moment),
        "vehicleBatteryValue": "14.56",
    }
    return moment


ENGINE = "binary_sensor.bmw_1_series_engine"


async def test_engine_running_when_just_reported(hass, cloud):
    reported_running(cloud, timedelta(minutes=4))
    await start(hass)
    assert state(hass, ENGINE) == "on"


async def test_engine_off_when_a_trip_ended_after_the_report(hass, cloud):
    """Parked since yesterday, but the last report still says running."""
    moment = reported_running(cloud, timedelta(hours=18))
    cloud.extra_trip_end = moment + timedelta(seconds=40)
    entry = await start(hass)
    assert state(hass, ENGINE) == "off"
    attributes = hass.states.get(ENGINE).attributes
    assert attributes["reported"] == "on"
    assert attributes["reported_at"] == moment
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    vehicle = diagnostics["vehicles"][0]
    assert vehicle["engine_on"] is False
    assert vehicle["engine_reported"] is True
    assert vehicle["status_reported"]["engineStatus"] == "ON"
    assert vehicle["last_trip_times"][1] == cloud.extra_trip_end


async def test_engine_unknown_when_report_is_old_and_nothing_settles_it(hass, cloud):
    reported_running(cloud, timedelta(hours=18))
    await start(hass)
    assert state(hass, ENGINE) == "unknown"


async def test_engine_running_on_a_new_trip(hass, cloud):
    """An earlier trip does not switch a newer report off."""
    moment = reported_running(cloud, timedelta(minutes=20))
    cloud.extra_trip_end = moment - timedelta(hours=3)
    await start(hass)
    assert state(hass, ENGINE) == "on"


async def test_trips_are_read_sooner_while_engine_looks_on(hass, cloud, monkeypatch):
    moment = reported_running(cloud, timedelta(minutes=30))
    entry = await start(hass)
    assert state(hass, ENGINE) == "on"
    cloud.extra_trip_end = moment + timedelta(minutes=1)
    await entry.runtime_data.async_refresh()
    assert state(hass, ENGINE) == "on"  # trips are not read on every poll
    clock = __import__("time").monotonic()
    monkeypatch.setattr(
        "custom_components.vodafone_automotive.coordinator.monotonic",
        lambda: clock + 601,
    )
    await entry.runtime_data.async_refresh()
    assert state(hass, ENGINE) == "off"


async def test_properties_newer_than_last_position(hass, cloud):
    """After a refresh in the app the properties hold the newer fix."""
    cloud.login_extra = {"smiAccount": True}
    cloud.property_date = "2026-12-03T06:47:00"
    entry = await start(hass)
    tracker = hass.states.get("device_tracker.bmw_1_series")
    assert tracker.attributes["latitude"] == 52.25
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    vehicle = diagnostics["vehicles"][0]
    assert vehicle["position_source"] == "properties"
    assert [p["source"] for p in vehicle["positions"]] == [
        "last_position",
        "properties",
        "device_data",
    ]
    assert vehicle["property_dates"]["D_GPS_DATE"] == "2026-12-03T06:47:00"
    assert "52.25" not in str(diagnostics) and "53.5" not in str(diagnostics)


async def test_expired_session(hass, cloud):
    entry = await start(hass)
    cloud.sessions.clear()
    await entry.runtime_data.async_refresh()
    assert entry.runtime_data.last_update_success
    assert cloud.logins == 2


async def test_new_alert_fires_once(hass, cloud):
    entry = await start(hass)
    event = "event.bmw_1_series_alert"
    assert state(hass, event) == "unknown"  # old alert is not replayed
    cloud.events = [
        {"id": "3", "reason": "tha", "creationDate": "2026-12-01T11:00:00"},
        {"id": "2", "reason": "mo1", "creationDate": "2026-12-01T10:00:00"},
        *cloud.events,
    ]
    fired = []

    @callback
    def record(changed):
        if changed.data["entity_id"] == event:
            fired.append(changed.data["new_state"].attributes.get("event_type"))

    unsubscribe = hass.bus.async_listen("state_changed", record)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert fired == ["unauthorised_movement", "theft_alert"]
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert len(fired) == 2
    unsubscribe()


async def test_theft_keeps_sensor(hass, cloud):
    entry = await start(hass)
    cloud.theft_error = True
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert state(hass, "binary_sensor.bmw_1_series_theft") == "on"


async def test_blocked_by_firewall(hass, cloud):
    entry = await start(hass)
    cloud.html = True
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert state(hass, "sensor.bmw_1_series_vehicle_battery") == "unavailable"


async def test_changed_password_starts_reauth(hass, cloud):
    entry = await start(hass)
    cloud.password = "nieuw"
    cloud.sessions.clear()
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert [flow["context"]["source"] for flow in flows] == ["reauth"]
    result = await hass.config_entries.flow.async_configure(
        flows[0]["flow_id"], {"password": "nieuw"}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.state is ConfigEntryState.LOADED


async def test_config_flow(hass, cloud):
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {**LOGIN, "password": "fout"}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], LOGIN)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == LOGIN


async def test_options_enable_controls(hass, cloud):
    entry = await start(hass)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        flow["flow_id"],
        {
            "scan_interval": 10,
            "enable_controls": True,
            "mode_duration": 90,
            "pictures": {},
        },
    )
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert len(hass.states.async_entity_ids("switch")) == 2
    assert entry.runtime_data.update_interval == timedelta(minutes=10)


async def set_options(hass, entry, **pictures):
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        {
            "scan_interval": 5,
            "enable_controls": False,
            "mode_duration": 60,
            "pictures": pictures,
        },
    )
    await hass.async_block_till_done()
    return result


async def test_picture_per_vehicle(hass, cloud):
    entry = await start(hass)
    tracker = "device_tracker.bmw_1_series"
    assert "entity_picture" not in hass.states.get(tracker).attributes
    (contract_id,) = entry.runtime_data.data

    flow = await hass.config_entries.options.async_init(entry.entry_id)
    fields = flow["data_schema"].schema["pictures"].schema.schema
    assert [str(field) for field in fields] == ["BMW 1 SERIES"]
    await hass.config_entries.options.async_configure(
        flow["flow_id"],
        {
            "scan_interval": 5,
            "enable_controls": False,
            "mode_duration": 60,
            "pictures": {"BMW 1 SERIES": " /local/bmw.png "},
        },
    )
    await hass.async_block_till_done()
    assert entry.options["pictures"] == {contract_id: "/local/bmw.png"}
    assert hass.states.get(tracker).attributes["entity_picture"] == "/local/bmw.png"

    # the stored picture is offered again, and an empty field removes it
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    (field,) = flow["data_schema"].schema["pictures"].schema.schema
    assert field.description == {"suggested_value": "/local/bmw.png"}
    hass.config_entries.options.async_abort(flow["flow_id"])
    await set_options(hass, entry)
    assert entry.options["pictures"] == {}
    assert "entity_picture" not in hass.states.get(tracker).attributes


@pytest.mark.parametrize(
    "picture", ["javascript:alert(1)", "bmw.png", "//example.com/bmw.png"]
)
async def test_picture_must_be_a_path_or_web_address(hass, cloud, picture):
    entry = await start(hass, pictures={})
    result = await set_options(hass, entry, **{"BMW 1 SERIES": picture})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_picture"}
    assert entry.options == {"pictures": {}}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "scan_interval": 5,
            "enable_controls": False,
            "mode_duration": 60,
            "pictures": {"BMW 1 SERIES": "https://example.com/bmw.png"},
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert list(entry.options["pictures"].values()) == ["https://example.com/bmw.png"]


async def test_picture_address_stays_out_of_diagnostics(hass, cloud):
    entry = await start(hass, pictures={"1": "https://example.com/SECRET.png"})
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["options"] == {"pictures": 1}
    assert "SECRET" not in str(diagnostics)


async def test_garage_mode(hass, cloud):
    await start(hass, enable_controls=True, mode_duration=90)
    switch = next(s for s in hass.states.async_entity_ids("switch") if "garage" in s)
    cloud.command_answers = [
        {"commandId": "c1", "highStatus": "PENDING"},
        {"commandId": "c1", "highStatus": "PENDING"},
        {"commandId": "c1", "highStatus": "SUCCESS"},
    ]
    cloud.device["specialMode"] = "GARAGE=Y|TRANSPORT=N|FORCED_UNSET=N"
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch}, blocking=True
    )
    assert state(hass, switch) == "on"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert state(hass, switch) == "on"
    assert cloud.commands() == [
        (
            "command/family/DC_SPECIAL_MODE/send",
            {"deviceId": "3", "arguments": "GARAGE_DURATION=90"},
        ),
        ("command/statuses", {"commandList": "c1"}),
        ("command/statuses", {"commandList": "c1"}),
    ]


async def test_locate_when_car_offline(hass, cloud):
    await start(hass, enable_controls=True)
    button = hass.states.async_entity_ids("button")[0]
    cloud.command_answers = [{"highStatus": "FAILURE", "status": "GSM_OFF"}]
    with pytest.raises(HomeAssistantError) as caught:
        await hass.services.async_call(
            "button", "press", {"entity_id": button}, blocking=True
        )
    assert caught.value.translation_key == "car_offline"


async def test_nothing_personal_in_output(hass, cloud, caplog):
    entry = await start(hass)
    diagnostics = str(await async_get_config_entry_diagnostics(hass, entry))
    registry = str(list(er.async_get(hass).entities.values()))
    for text in (diagnostics, registry, caplog.text):
        assert "SECRET" not in text
        assert LOGIN["password"] not in text
    assert "52.25" not in diagnostics
