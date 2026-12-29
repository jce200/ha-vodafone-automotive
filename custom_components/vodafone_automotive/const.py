"""Constants for the Vodafone Automotive integration."""

from typing import Final

DOMAIN: Final = "vodafone_automotive"

CONF_ENABLE_CONTROLS: Final = "enable_controls"
CONF_MODE_DURATION: Final = "mode_duration"
CONF_PICTURES: Final = "pictures"
CONF_SCAN_INTERVAL: Final = "scan_interval"

DEFAULT_SCAN_INTERVAL: Final = 5  # minutes
MIN_SCAN_INTERVAL: Final = 2
DEFAULT_MODE_DURATION: Final = 60  # minutes, same default as the app

# Event codes used by the server -> event types in Home Assistant.
ALERT_TYPES: Final[dict[str, str]] = {
    "tha": "theft_alert",
    "server": "theft_declared",
    "in1": "intrusion",
    "in2": "intrusion",
    "in4": "intrusion",
    "mo1": "unauthorised_movement",
    "mo2": "unauthorised_movement",
    "mo3": "unauthorised_movement",
    "ign": "ignition_on",
    "sab": "device_tampering",
    "gps": "gps_tampering",
    "gsj": "gsm_jamming",
    "crash_start": "crash",
    "pcb": "panic_button",
    "spd": "speed_limit_exceeded",
    "zin": "geofence_entered",
    "zou": "geofence_left",
    "bat": "vehicle_battery_low",
    "acc": "backup_battery_low",
    "dcb": "driver_card_battery_low",
    "hce": "device_health",
    "gme": "garage_mode_still_on",
    "tme": "transport_mode_still_on",
    "sme": "special_mode_still_on",
    "fme": "protection_still_off",
    "arm_cmd_exp": "arm_command_expired",
    "disarm_cmd_exp": "disarm_command_expired",
    "tra": "personal_code",
    "wel": "welcome",
}
ALERT_OTHER: Final = "other"
ALERT_OPTIONS: Final[list[str]] = [*dict.fromkeys(ALERT_TYPES.values()), ALERT_OTHER]


def alert_type(reason: str) -> str:
    """Translate a server event code."""
    return ALERT_TYPES.get(reason.lower(), ALERT_OTHER)
