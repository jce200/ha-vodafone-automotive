"""Client for the Vodafone Automotive "My Connected Vehicle" cloud.

Protocol derived from the Android app, com.cobratelematics.svr 4.71.04.
This module has no Home Assistant dependency.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import hashlib
import json
import logging
import math
import struct
from typing import Any
from urllib.parse import quote

import aiohttp
from yarl import URL

_LOGGER = logging.getLogger(__name__)

BASE_URL = "https://api.automotive.vodafone.com/svr/vfa/restservices/v1/"
STAT_URL = "https://api.automotive.vodafone.com/smi/vfa/statapi/global/v1/"

# Identification of the app itself. Identical in every installation of the app;
# these say nothing about the user.
APP_API_KEY = "fI3klTdiewyV5W2d3IE7brcsTNyWW3Gg"
APP_VERSION = "4.71.04"
_APP_KEY_OBFUSCATED = "Ja49K750Kf73Lb65G133We5AP659Wd37V232X850F470Sc5FG549Y070B97AK379"

TIMEOUT = aiohttp.ClientTimeout(total=60)
COMMAND_POLL_INTERVAL = 3  # seconds, as in the app


class VodafoneError(Exception):
    """Base error."""


class VodafoneConnectionError(VodafoneError):
    """Server unreachable or not answering sensibly."""


class VodafoneApiError(VodafoneError):
    """The server answered with an error."""

    def __init__(self, code: str, message: str = "") -> None:
        """Initialise."""
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


class VodafoneAuthError(VodafoneApiError):
    """Credentials refused."""


class _SessionExpired(VodafoneApiError):
    """Session is no longer valid."""


# --------------------------------------------------------------- password


def _deobfuscate_key(text: str) -> bytes:
    """Undo Utils.dk(): groups of four, hex position followed by hex value."""
    result: dict[int, int] = {}
    for i in range(0, len(text), 4):
        position, value = text[i : i + 2], text[i + 2 : i + 4]
        if position[0] >= ":":
            position = position[1:]
        result[int(position, 16)] = int(value, 16)
    return bytes(result[i] for i in range(len(result)))


def xxtea_encrypt(data: bytes, key: bytes) -> bytes:
    """XXTEA, little endian, zero padded: XXTEACrypterDecrypter.crypt()."""
    count = (len(data) + 3) // 4
    v = list(struct.unpack(f"<{count}I", data.ljust(count * 4, b"\0")))
    k = struct.unpack("<4I", key[:16])
    if count > 1:
        mask = 0xFFFFFFFF
        total = 0
        z = v[-1]
        for _ in range(6 + 52 // count):
            total = (total + 0x9E3779B9) & mask
            e = (total >> 2) & 3
            for p in range(count):
                y = v[(p + 1) % count]
                mixed = ((z >> 5) ^ (y << 2)) & mask
                mixed += ((y >> 3) ^ (z << 4) ^ total ^ y) & mask
                mixed += k[(p & 3) ^ e] ^ z
                z = v[p] = (v[p] + mixed) & mask
    return struct.pack(f"<{count}I", *v)


def password_fields(password: str) -> dict[str, str]:
    """Both password representations the login call expects."""
    raw = password.encode()
    encrypted = xxtea_encrypt(raw, _deobfuscate_key(_APP_KEY_OBFUSCATED))
    return {
        "hashedPassword": hashlib.sha1(raw).hexdigest(),  # noqa: S324
        "encryptedPassword": base64.b64encode(encrypted).decode(),
    }


# ---------------------------------------------------------------- parsing


def _float(value: Any) -> float | None:
    """Numbers arrive as 12.5, "12.5", "+011.00742" or "null"."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _bool(value: Any) -> bool | None:
    """Booleans arrive as true or "true"."""
    if isinstance(value, bool):
        return value
    return {"true": True, "false": False}.get(str(value).lower())


def _date(value: Any) -> datetime | None:
    """Server times are UTC without an offset."""
    if not value or not isinstance(value, str):
        return None
    if value.upper() == "UNLIMITED":
        return datetime(2100, 1, 1, tzinfo=UTC)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _millis(value: Any) -> datetime | None:
    number = _float(value)
    return datetime.fromtimestamp(number / 1000, UTC) if number else None


def _list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


@dataclass(slots=True)
class Position:
    """A GPS fix."""

    latitude: float
    longitude: float
    time: datetime | None = None
    speed: float | None = None
    direction: float | None = None
    source: str | None = None  # which answer of the server it came from

    @classmethod
    def create(
        cls,
        latitude: Any,
        longitude: Any,
        time: datetime | None,
        speed: Any = None,
        direction: Any = None,
        source: str | None = None,
    ) -> Position | None:
        """Return None unless there is a real fix; 0,0 means no data."""
        lat, lon = _float(latitude), _float(longitude)
        if lat is None or lon is None or (lat == 0 and lon == 0):
            return None
        return cls(lat, lon, time, _float(speed), _float(direction), source)

    @classmethod
    def from_properties(cls, payload: dict[str, Any]) -> Position | None:
        """Parse device/<id>/properties."""
        found = {
            str(item["key"]).lower(): item
            for item in _list(payload.get("property"))
            if isinstance(item, dict) and "key" in item
        }

        def value(key: str) -> Any:
            return found.get(key, {}).get("value")

        return cls.create(
            value("gpslatitude"),
            value("gpslongitude"),
            _date(found.get("d_gps_date", {}).get("updateDate")),
            value("gpsspeed"),
            value("gpsdirection"),
            source="properties",
        )


@dataclass(slots=True)
class Alert:
    """An event reported by the tracking device."""

    id: str
    reason: str
    time: datetime | None
    position: Position | None
    speed: float | None

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Alert:
        """Parse one entry of device/<id>/events."""
        speed = _float(data.get("vehicleSpeed"))
        if speed is None:
            speed = _float(data.get("GPSSpeed"))
        return cls(
            id=str(data.get("id")),
            reason=str(data.get("reason") or ""),
            time=_date(data.get("creationDate")),
            position=Position.create(
                data.get("GPSLatitude"),
                data.get("GPSLongitude"),
                _date(data.get("GPSDate")),
            ),
            speed=speed,
        )


@dataclass(slots=True)
class Trip:
    """A completed trip."""

    id: str
    start: datetime | None
    stop: datetime | None
    distance_km: float
    duration_s: int
    top_speed: float | None

    @classmethod
    def list_from_json(cls, payload: Any) -> list[Trip]:
        """Parse device/<id>/trips/summary/v2: one object of parallel arrays."""
        rows = _list(payload)
        if not rows or not isinstance(rows[0], dict):
            return []
        data = rows[0]

        def at(key: str, index: int) -> Any:
            values = data.get(key) or []
            return values[index] if index < len(values) else None

        trips = []
        for i, trip_id in enumerate(data.get("tripIds") or []):
            distance = _float(at("distances", i)) or 0
            if distance < 1:  # the app hides these as well
                continue
            start = _millis(at("departureGPSDates", i))
            stop = _millis(at("arrivalGPSDates", i))
            duration = int(_float(at("runningTimes", i)) or 0)
            if not duration and start and stop:
                duration = int((stop - start).total_seconds())
            trips.append(
                cls(
                    id=str(trip_id),
                    start=start,
                    stop=stop,
                    distance_km=round(distance / 10, 1),  # sent per 100 m
                    duration_s=duration,
                    top_speed=_float(at("maxSpeeds", i)),
                )
            )
        return trips


@dataclass(slots=True)
class Contract:
    """A subscription: one vehicle with one tracking device."""

    id: str
    device_id: str
    number: str
    maker: str | None
    model: str | None
    under_theft: bool
    privileges: frozenset[str]

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Contract:
        """Parse one entry of contract/list."""
        asset = data.get("asset") or {}
        privileges = _list((data.get("privilegeList") or {}).get("privilege"))
        return cls(
            id=str(data["contractId"]),
            device_id=str(data["deviceId"]),
            number=str(data.get("contractNumber") or ""),
            maker=asset.get("maker") or None,
            model=asset.get("model") or None,
            under_theft=_bool(data.get("isUnderTheft")) is True,
            privileges=frozenset(str(p).upper() for p in privileges),
        )

    def allows(self, *privileges: str) -> bool:
        """Whether the subscription includes any of these functions."""
        return not self.privileges.isdisjoint(privileges)


@dataclass(slots=True)
class DeviceStatus:
    """Content of device/<id>/data."""

    protection: str | None = None
    engine_on: bool | None = None
    engine_locked: bool | None = None
    under_theft: bool | None = None
    vehicle_battery: float | None = None
    backup_battery: float | None = None
    gsm_signal: float | None = None
    mileage: float | None = None
    updated: datetime | None = None
    engine_time: datetime | None = None  # when the engine state was reported
    position: Position | None = None
    # Times and states as the server gave them; nothing that identifies.
    reported: dict[str, Any] = field(default_factory=dict)
    # mode -> (flag reported by the server, expiry time)
    modes: dict[str, tuple[bool, datetime | None]] = field(default_factory=dict)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> DeviceStatus:
        """Parse."""
        flags: dict[str, bool] = {}
        for part in str(data.get("specialMode") or "").split("|"):
            name, separator, value = part.strip().partition("=")
            if separator:
                flags[name] = value != "N"
        engine = data.get("engineStatus")
        lock = _float(data.get("engineLock"))
        return cls(
            protection=str(data.get("deviceStatus") or "").lower() or None,
            engine_on=str(engine).upper() == "ON" if engine else None,
            engine_locked=None if lock is None else lock > 0,
            under_theft=_bool(data.get("isUnderTheft")),
            vehicle_battery=_float(data.get("vehicleBatteryValue")),
            backup_battery=_float(data.get("backupBatteryValue")),
            gsm_signal=_float(data.get("GSMSignalLevel")),
            mileage=_float(data.get("vehicleMileage")),
            updated=_date(data.get("deviceDataDate")),
            engine_time=_date(data.get("engineStatusUpdateDate")),
            reported={
                key: value
                for key, value in data.items()
                if key in ("engineStatus", "deviceStatus", "engineLock")
                or key.endswith(("Date", "Exp"))
            }
            | {"keys": sorted(data)},
            position=Position.create(
                data.get("GPSLatitude"),
                data.get("GPSLongitude"),
                _date(data.get("GPSDate")),
                data.get("GPSSpeed"),
                source="device_data",
            ),
            modes={
                mode: (flags.get(flag, False), _date(data.get(expiry)))
                for mode, flag, expiry in (
                    ("garage", "GARAGE", "garageModeExp"),
                    ("transport", "TRANSPORT", "transportModeExp"),
                    ("unprotected", "FORCED_UNSET", "forceUnsetModeExp"),
                )
            },
        )

    def mode_active(self, mode: str) -> bool:
        """Active when flagged by the server or not expired yet."""
        flag, expiry = self.modes.get(mode, (False, None))
        return flag or (expiry is not None and expiry > datetime.now(UTC))


# ----------------------------------------------------------------- client


class VodafoneAutomotiveClient:
    """Talks to the cloud with one account."""

    def __init__(
        self, session: aiohttp.ClientSession, username: str, password: str
    ) -> None:
        """Initialise. The session needs a cookie jar of its own."""
        self._http = session
        self._username = username
        self._password = password
        self._logins = 0
        self._logged_in = False
        self._login_lock = asyncio.Lock()
        self._access_token: str | None = None
        self._smi_account = False
        self._stat_refused = False

    @property
    def smi_account(self) -> bool:
        """Account of the kind for which the app reads lastPosition."""
        return self._smi_account

    @property
    def last_position_refused(self) -> bool:
        """The statistics API refused us; it is left alone until a reload."""
        return self._stat_refused

    async def login(self) -> None:
        """Start a new session."""
        async with self._login_lock:
            await self._login()

    async def _login(self) -> None:
        self._logged_in = False
        self._http.cookie_jar.clear(lambda cookie: cookie.key == "sessionId")
        payload = await self._send(
            "POST",
            BASE_URL + "session/SSO",
            {
                "login": self._username,
                **password_fields(self._password),
                "application": "CONNECTED_CAR",
                "mobileAppCode": "",
                "version": APP_VERSION,
                "os": "GOOGLE",
                "BTMacAddress": "",
            },
        )
        if not isinstance(payload, dict) or not payload.get("sessionId"):
            raise VodafoneAuthError("no_session", "Login gave no session")
        self._http.cookie_jar.update_cookies(
            {"sessionId": str(payload["sessionId"])}, URL(BASE_URL)
        )
        self._access_token = payload.get("access_token")
        self._smi_account = _bool(payload.get("smiAccount")) is True
        self._logged_in = True
        self._logins += 1

    async def _ensure_login(self, expired: int | None = None) -> int:
        """Log in when needed; `expired` is the login that stopped working."""
        async with self._login_lock:
            if not self._logged_in or expired == self._logins:
                await self._login()
            return self._logins

    async def _send(
        self,
        method: str,
        url: str,
        form: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        """One HTTP exchange. Errors can arrive with status 200."""
        try:
            async with self._http.request(
                method,
                URL(url, encoded=True),
                data=form,
                headers={
                    "Accept": "application/json",
                    "Accept-Charset": "UTF-8",
                    "User-Agent": f"com.cobratelematics.svr/{APP_VERSION}",
                    "apikey": APP_API_KEY,
                    **(headers or {}),
                },
                timeout=TIMEOUT,
            ) as response:
                status = response.status
                body = await response.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise VodafoneConnectionError(type(err).__name__) from err

        payload: Any = None
        if body and body != "null":
            try:
                payload = json.loads(body)
            except ValueError as err:
                if status < 400:
                    raise VodafoneConnectionError("Answer was not JSON") from err
        error = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(error, dict):
            code = str(error.get("code") or "unknown")
            message = str(error.get("message") or "")
            if code.startswith("error.session."):
                raise _SessionExpired(code, message)
            if code.startswith("error.login."):
                raise VodafoneAuthError(code, message)
            raise VodafoneApiError(code, message)
        if status == 401:
            raise _SessionExpired("http_401")
        if status >= 500:
            raise VodafoneConnectionError(f"HTTP {status}")
        if status >= 400:
            raise VodafoneApiError(f"http_{status}")
        return payload

    async def _request(
        self, method: str, path: str, form: dict[str, str] | None = None
    ) -> Any:
        """Call the API, logging in again once when the session expired."""
        login = await self._ensure_login()
        try:
            return await self._send(method, BASE_URL + path, form)
        except _SessionExpired:
            _LOGGER.debug("Session expired, logging in again")
        await self._ensure_login(expired=login)
        return await self._send(method, BASE_URL + path, form)

    async def contracts(self) -> list[Contract]:
        """All vehicles in the account."""
        payload = await self._request("GET", "contract/list")
        return [
            Contract.from_json(item)
            for item in _list((payload or {}).get("contract"))
            if item.get("contractId") and item.get("deviceId")
        ]

    async def status(self, contract: Contract) -> DeviceStatus:
        """Last known state. Read from the server, the car is not contacted."""
        payload = await self._request("GET", f"device/{contract.device_id}/data")
        return DeviceStatus.from_json(payload or {})

    async def positions(
        self, contract: Contract
    ) -> tuple[list[Position], dict[str, Any]]:
        """Every last known position the server has, and the property dates.

        The app reads lastPosition for an "smi" account and the device
        properties otherwise and after a refresh. The two can differ in age,
        so both are read and the caller takes the newest.
        """
        found: list[Position] = []
        if self._smi_account and not self._stat_refused:
            if self._access_token:  # builds with token login
                headers = {
                    "Authorization": f"Bearer {self._access_token}",
                    "X_MOBILE_APP_CODE": "",
                    "X_MOBILE_VERSION": APP_VERSION,
                    "X_MOBILE_OS": "GOOGLE",
                }
            else:  # this build: the account itself, as the app sends it
                account = f"{self._username}:{self._password}".encode()
                headers = {
                    "Authorization": "Basic " + base64.b64encode(account).decode(),
                    "customerAuth": "true",
                }
            try:
                data = await self._send(
                    "GET",
                    f"{STAT_URL}lastPosition?ccn={quote(contract.number, safe='')}",
                    headers=headers,
                )
            except VodafoneError as err:
                if isinstance(err, (VodafoneAuthError, _SessionExpired)) or getattr(
                    err, "code", None
                ) in ("http_401", "http_403"):
                    # Never repeat refused credentials every few minutes.
                    self._stat_refused = True
                    _LOGGER.warning(
                        "lastPosition refused (%s); using the device properties",
                        getattr(err, "code", "refused"),
                    )
                else:
                    _LOGGER.debug("lastPosition failed: %s", err)
            else:
                data = data if isinstance(data, dict) else {}
                if position := Position.create(
                    data.get("latitude"),
                    data.get("longitude"),
                    _date(data.get("systemDate")),
                    direction=data.get("heading"),
                    source="last_position",
                ):
                    found.append(position)
        dates: dict[str, Any] = {}
        try:
            payload = await self._request(
                "POST",
                f"device/{contract.device_id}/properties",
                {"deviceId": contract.device_id, "includeGPSData": "true"},
            )
        except VodafoneAuthError:
            raise
        except VodafoneError as err:
            if not found:
                raise
            _LOGGER.debug("No properties: %s", err)
        else:
            payload = payload if isinstance(payload, dict) else {}
            if position := Position.from_properties(payload):
                found.append(position)
            dates = {
                str(item["key"]): item.get("updateDate")
                for item in _list(payload.get("property"))
                if isinstance(item, dict) and "key" in item
            }
        return found, dates

    async def alerts(self, contract: Contract, count: int = 20) -> list[Alert]:
        """Latest events. Does not mark them as read."""
        payload = await self._request(
            "GET", f"device/{contract.device_id}/events/{count}/?type=CONNECTED_CAR"
        )
        return [Alert.from_json(i) for i in _list((payload or {}).get("event"))]

    async def trips(self, contract: Contract, days: int = 30) -> list[Trip]:
        """Trips in the last days."""
        now = datetime.now(UTC)
        start = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
        end = now.strftime("%Y-%m-%dT%H:%M:%S")
        payload = await self._request(
            "GET",
            f"device/{contract.device_id}/trips/summary/v2?from={start}&to={end}",
        )
        return Trip.list_from_json(payload)

    # The commands below contact the car and can use SMS credit.

    async def _command(
        self, contract: Contract, family: str, arguments: str | None = None
    ) -> str | None:
        """Send a command; returns its id while it is still pending."""
        form = {"deviceId": contract.device_id}
        if arguments is not None:
            form["arguments"] = arguments
        return self._check_command(
            await self._request("POST", f"command/family/{family}/send", form)
        )

    @staticmethod
    def _check_command(payload: Any) -> str | None:
        rows = _list((payload or {}).get("commandStatus"))
        if not rows:
            raise VodafoneApiError("no_command_status")
        high = str(rows[0].get("highStatus") or "").upper()
        if high in ("PENDING", "CREATED"):
            return str(rows[0].get("commandId"))
        if high in ("SUCCESS", "PENDING_WAKEUP"):
            return None
        raise VodafoneApiError(
            str(rows[0].get("status") or high or "command_failed").lower()
        )

    async def wait_for_command(self, command_id: str, limit: float = 120) -> None:
        """Wait until the car confirmed a command."""
        try:
            async with asyncio.timeout(limit):
                pending: str | None = command_id
                while pending:
                    await asyncio.sleep(COMMAND_POLL_INTERVAL)
                    pending = self._check_command(
                        await self._request(
                            "POST", "command/statuses", {"commandList": command_id}
                        )
                    )
        except TimeoutError as err:
            raise VodafoneApiError("command_timeout") from err

    async def request_position(self, contract: Contract) -> str | None:
        """Ask the car for a fresh position."""
        return await self._command(contract, "GET_GPS_DATA")

    async def set_mode(
        self, contract: Contract, mode: str, minutes: int | None
    ) -> str | None:
        """Set garage or transport mode; None switches it off."""
        name = {"garage": "GARAGE_DURATION", "transport": "TRANSPORT_DURATION"}[mode]
        return await self._command(
            contract, "DC_SPECIAL_MODE", f"{name}={minutes if minutes else -1}"
        )
