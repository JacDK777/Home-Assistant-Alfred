"""Tests for reading TP-Link Deco settings and rebooting a Deco."""

import asyncio
import base64
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr

from .test_admin import _api, _call
from custom_components.alfred.deco import sanitize


class RefusedError(Exception):
    """What the Deco integration raises for an error_code."""


class FakeDecoApi:
    """The parts of the TP-Link Deco integration's API client Alfred uses."""

    _host = "http://192.168.68.1"
    _stok = "abc"

    def __init__(self, pages: dict[str, Any]) -> None:
        self.pages = pages
        self.requests: list[tuple[str, dict, Any]] = []
        self._operation_lock = asyncio.Lock()

    async def async_login_if_needed(self) -> None:
        return None

    def _encode_payload(self, payload: dict) -> dict:
        return payload

    async def _async_post(self, context: str, url: str, params: dict, data: Any):
        self.requests.append((url, params, data))
        page = f"{url.rsplit('/admin/', 1)[1]}/{params['form']}"
        if page not in self.pages:
            return {"data": {"error_code": -40101}}
        return {"data": {"error_code": 0, "result": self.pages[page]}}

    def _decrypt_data(self, context: str, data: Any) -> Any:
        return data

    def _check_authenticated_data_error_code(self, context: str, data: dict) -> None:
        if data.get("error_code"):
            raise RefusedError(f"{context} error_code={data['error_code']}")

    async def _async_call_with_retry(self, func, *args):
        return await func(*args)


class FakeCoordinator:
    def __init__(self, api: FakeDecoApi) -> None:
        self.api = api


def _b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


@pytest.fixture
def deco_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain="tplink_deco", state=ConfigEntryState.LOADED)
    entry.add_to_hass(hass)
    return entry


def test_sanitize_hides_secrets_and_decodes_names() -> None:
    """Passwords never leave Alfred, and base64 names are readable."""
    assert sanitize(
        {
            "band2_4": {
                "host": {"ssid": _b64("Home"), "password": "secret", "enable": True},
                "guest": {"ssid": "not base64!", "psk_key": "x"},
            },
            "device_list": [{"nickname": _b64("Garage"), "signal_level": {"band5": 1}}],
        }
    ) == {
        "band2_4": {
            "host": {"ssid": "Home", "password": "(hidden)", "enable": True},
            "guest": {"ssid": "not base64!", "psk_key": "(hidden)"},
        },
        "device_list": [{"nickname": "Garage", "signal_level": {"band5": 1}}],
    }


async def test_get_deco_settings(
    hass: HomeAssistant,
    setup_alfred,
    hass_admin_user: MockUser,
    deco_entry: MockConfigEntry,
) -> None:
    """Pages the Deco answers are returned; refused ones are listed, not fatal."""
    api = FakeDecoApi(
        {
            "device/device_list": {"device_list": [{"nickname": _b64("Garage")}]},
            "wireless/wlan": {
                "band5": {"host": {"ssid": _b64("Home"), "password": "p"}}
            },
        }
    )
    hass.data["tplink_deco"] = {deco_entry.entry_id: {"decos": FakeCoordinator(api)}}

    result = await _call(await _api(hass, hass_admin_user), "get_deco_settings")
    assert result["answered"] == {
        "device/device_list": {"device_list": [{"nickname": "Garage"}]},
        "wireless/wlan": {"band5": {"host": {"ssid": "Home", "password": "(hidden)"}}},
    }
    assert "network/performance" in result["refused"]
    assert "-40101" in result["refused"]["network/performance"]
    # Only the read operation is ever sent.
    assert {str(data) for _, _, data in api.requests} == {"{'operation': 'read'}"}

    api.requests.clear()
    result = await _call(
        await _api(hass, hass_admin_user), "get_deco_settings", pages=["wireless/wlan"]
    )
    assert list(result["answered"]) == ["wireless/wlan"]
    assert len(api.requests) == 1

    with pytest.raises(HomeAssistantError, match="not a page"):
        await _call(
            await _api(hass, hass_admin_user), "get_deco_settings", pages=["../x/y"]
        )


async def test_get_deco_settings_without_integration(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser
) -> None:
    """Without the Deco integration the tool says so."""
    with pytest.raises(HomeAssistantError, match="not loaded"):
        await _call(await _api(hass, hass_admin_user), "get_deco_settings")


async def test_reboot_deco(
    hass: HomeAssistant,
    setup_alfred,
    hass_admin_user: MockUser,
    deco_entry: MockConfigEntry,
) -> None:
    """A Deco is rebooted by name through the integration's action."""
    registry = dr.async_get(hass)
    garage = registry.async_get_or_create(
        config_entry_id=deco_entry.entry_id,
        identifiers={("tplink_deco", "aa")},
        name="Garage Deco",
        manufacturer="TP-Link Deco",
        model="S7",
    )
    registry.async_get_or_create(
        config_entry_id=deco_entry.entry_id,
        identifiers={("tplink_deco", "bb")},
        name="Living Room Deco",
        manufacturer="TP-Link Deco",
        model="S7",
    )
    calls: list[ServiceCall] = []

    async def reboot(call: ServiceCall) -> None:
        calls.append(call)

    api = await _api(hass, hass_admin_user)
    with pytest.raises(HomeAssistantError, match="can't reboot"):
        await _call(api, "reboot_deco", name="Garage")

    hass.services.async_register("tplink_deco", "reboot_deco", reboot)
    result = await _call(api, "reboot_deco", name="garage")
    assert result["rebooted"] == "Garage Deco"
    assert calls[0].data["device_id"] == [garage.id]

    with pytest.raises(HomeAssistantError, match="garage deco, living room deco"):
        await _call(api, "reboot_deco", name="Deco")
    assert len(calls) == 1
