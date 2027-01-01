"""Read settings from the TP-Link Deco mesh and reboot a Deco.

Uses the logged-in session of the TP-Link Deco integration (amosyuen/ha-tplink-deco),
so Alfred needs no password of its own. Reading only ever sends the Deco's
"read" operation, so it can't change a setting. Which pages a Deco answers
depends on its model and firmware; a page it refuses is reported as refused
instead of failing the whole request.
"""

from __future__ import annotations

import base64
import binascii
import re
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr

from .const import LOGGER

DECO_DOMAIN = "tplink_deco"

# The pages read by default: (path under /admin, form, what it holds).
DEFAULT_PAGES: tuple[tuple[str, str, str], ...] = (
    ("device", "device_list", "each Deco: role, backhaul, signal, firmware, status"),
    ("wireless", "wlan", "Wi-Fi networks per band (main, guest, IoT)"),
    ("network", "performance", "CPU and memory of the main Deco"),
    ("network", "wan_ipv4", "internet connection (WAN) settings"),
    ("network", "lan_ip", "local network address"),
    ("wireless", "power", "transmit power"),
    ("wireless", "channel", "Wi-Fi channels"),
    ("admin", "mode", "router or access point mode"),
    ("firmware", "upgrade", "firmware and automatic update"),
)

PAGE_PART = re.compile(r"^[a-z0-9_]{1,40}$")
# Keys whose values are secrets; their values are never returned.
SECRET_KEY = re.compile(r"pass|psk|secret|token|key$|^key|cookie|stok", re.IGNORECASE)
# Keys the Deco base64-encodes.
ENCODED_KEY = re.compile(r"ssid|nickname|name", re.IGNORECASE)
MAX_TEXT = 300
MAX_ITEMS = 60


def _decode(value: str) -> str:
    """Decode a base64 name the Deco sends, or return it as it is."""
    try:
        decoded = base64.b64decode(value, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return value
    return decoded if decoded.isprintable() else value


def sanitize(value: Any, key: str = "") -> Any:
    """Drop secrets, decode names and keep the answer small."""
    if key and SECRET_KEY.search(key):
        return "(hidden)"
    if isinstance(value, dict):
        return {str(k): sanitize(v, str(k)) for k, v in list(value.items())[:MAX_ITEMS]}
    if isinstance(value, list):
        return [sanitize(item, key) for item in value[:MAX_ITEMS]]
    if isinstance(value, str):
        if key and ENCODED_KEY.search(key) and value:
            value = _decode(value)
        return value[:MAX_TEXT]
    return value


def _loaded_entries(hass: HomeAssistant) -> list[Any]:
    return [
        entry
        for entry in hass.config_entries.async_entries(DECO_DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]


def _deco_api(hass: HomeAssistant) -> Any:
    """Return the API client of the loaded TP-Link Deco integration."""
    entries = _loaded_entries(hass)
    if not entries:
        raise HomeAssistantError(
            "The TP-Link Deco integration is not loaded; see get_wifi_report"
        )
    data = hass.data.get(DECO_DOMAIN, {}).get(entries[0].entry_id) or {}
    for coordinator in data.values() if isinstance(data, dict) else ():
        if (api := getattr(coordinator, "api", None)) is not None:
            return api
    raise HomeAssistantError(
        "This version of the TP-Link Deco integration doesn't share its "
        "connection; update it from the Marketplace"
    )


async def _async_read_page(api: Any, path: str, form: str) -> Any:
    """Send the read operation for one page, on the integration's session."""
    needed = (
        "async_login_if_needed",
        "_async_post",
        "_encode_payload",
        "_decrypt_data",
        "_check_authenticated_data_error_code",
        "_async_call_with_retry",
        "_operation_lock",
    )
    if missing := [name for name in needed if not hasattr(api, name)]:
        raise HomeAssistantError(
            f"This version of the TP-Link Deco integration can't be read "
            f"({', '.join(missing)} missing)"
        )

    async def read() -> Any:
        await api.async_login_if_needed()
        context = f"Alfred read {path}/{form}"
        response = await api._async_post(  # noqa: SLF001
            context,
            f"{api._host}/cgi-bin/luci/;stok={api._stok}/admin/{path}",  # noqa: SLF001
            params={"form": form},
            data=api._encode_payload({"operation": "read"}),  # noqa: SLF001
        )
        data = api._decrypt_data(context, response["data"])  # noqa: SLF001
        api._check_authenticated_data_error_code(context, data)  # noqa: SLF001
        return data.get("result", data) if isinstance(data, dict) else data

    # Share the integration's lock so Alfred never interleaves with its polling.
    async with api._operation_lock:  # noqa: SLF001
        return await api._async_call_with_retry(read)  # noqa: SLF001


async def async_read_deco_settings(
    hass: HomeAssistant, pages: list[str] | None = None
) -> dict[str, Any]:
    """Read Deco pages ("path/form"); report each as answered or refused."""
    api = _deco_api(hass)
    if pages:
        wanted = []
        for page in pages:
            path, _, form = page.partition("/")
            if not (PAGE_PART.match(path) and PAGE_PART.match(form)):
                raise HomeAssistantError(
                    f"'{page}' is not a page; use path/form, like wireless/wlan"
                )
            wanted.append((path, form, ""))
    else:
        wanted = list(DEFAULT_PAGES)

    answered: dict[str, Any] = {}
    refused: dict[str, str] = {}
    for path, form, _about in wanted:
        page = f"{path}/{form}"
        try:
            answered[page] = sanitize(await _async_read_page(api, path, form))
        except Exception as err:  # noqa: BLE001 - firmwares refuse pages in many ways
            LOGGER.debug("Deco page %s refused: %s", page, err)
            refused[page] = f"{type(err).__name__}: {err}"[:MAX_TEXT]
    return {
        "answered": answered,
        "refused": refused,
        "pages_read_by_default": {f"{p}/{f}": about for p, f, about in DEFAULT_PAGES},
        "note": (
            "Read only: nothing on the Deco was changed. Pages this firmware "
            "refuses can only be seen in the Deco app."
        ),
    }


def _deco_devices(hass: HomeAssistant) -> dict[str, dr.DeviceEntry]:
    """Deco nodes by lower-case name."""
    entry_ids = {entry.entry_id for entry in _loaded_entries(hass)}
    devices = {}
    for device in dr.async_get(hass).devices.values():
        if (
            device.config_entries & entry_ids
            and device.manufacturer == "TP-Link Deco"
            and device.model
            and (name := device.name_by_user or device.name)
        ):
            devices[name.lower()] = device
    return devices


async def async_reboot_deco(hass: HomeAssistant, name: str) -> dict[str, Any]:
    """Reboot one Deco node by name through the integration's reboot action."""
    if not _loaded_entries(hass):
        raise HomeAssistantError("The TP-Link Deco integration is not loaded")
    if not hass.services.has_service(DECO_DOMAIN, "reboot_deco"):
        raise HomeAssistantError(
            "This version of the TP-Link Deco integration can't reboot a Deco"
        )
    devices = _deco_devices(hass)
    key = name.strip().lower()
    matches = [d for n, d in devices.items() if n == key] or [
        d for n, d in devices.items() if key in n
    ]
    if len(matches) != 1:
        raise HomeAssistantError(
            f"Say which Deco to reboot: {', '.join(sorted(devices)) or 'none found'}"
        )
    device = matches[0]
    await hass.services.async_call(
        DECO_DOMAIN, "reboot_deco", {"device_id": [device.id]}, blocking=True
    )
    return {
        "rebooted": device.name_by_user or device.name,
        "note": (
            "The Deco takes about 2 to 3 minutes to come back. Devices on it lose "
            "Wi-Fi until then; Tuya wall switches may need their power cycled."
        ),
    }
