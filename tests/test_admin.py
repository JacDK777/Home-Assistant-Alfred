"""Tests for the Alfred admin LLM API."""

import logging
import sys
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockUser,
    async_fire_time_changed,
    async_mock_service,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er, llm
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
)
from homeassistant.setup import async_setup_component

from custom_components.alfred.admin import ADMIN_API_ID, async_follow_tuya_local_ips
from custom_components.alfred.const import CONF_GITHUB_TOKEN
from custom_components.alfred.watchdog import WATCHDOG_INTERVAL


@pytest.fixture
def config_store() -> dict[str, Any]:
    """Replace the UI-managed automation, script and scene files with a store."""
    store: dict[str, Any] = {
        "automations.yaml": [
            {
                "id": "morning",
                "alias": "Morning lights",
                "triggers": [{"trigger": "time", "at": "07:00:00"}],
                "actions": [],
            }
        ],
        "scripts.yaml": {},
        "scenes.yaml": [],
    }

    def _read(path: str) -> Any:
        return store.get(path.rsplit("/", 1)[-1])

    def _write(path: str, data: Any) -> None:
        store[path.rsplit("/", 1)[-1]] = data

    with (
        patch("homeassistant.components.config.view._read", side_effect=_read),
        patch("homeassistant.components.config.view._write", side_effect=_write),
    ):
        yield store


async def _api(hass: HomeAssistant, user: MockUser | None) -> llm.APIInstance:
    return await llm.async_get_api(
        hass,
        ADMIN_API_ID,
        llm.LLMContext(
            platform="alfred",
            context=Context(user_id=user.id if user else None),
            language="en",
            assistant="conversation",
            device_id=None,
        ),
    )


async def _call(api: llm.APIInstance, name: str, /, **args: Any) -> Any:
    result = await api.async_call_tool(llm.ToolInput(tool_name=name, tool_args=args))
    return getattr(result, "data", result)


async def test_admin_tools_only_for_admins(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser
) -> None:
    """Administrators get the tools; everyone else gets none."""
    api = await _api(hass, hass_admin_user)
    assert {tool.name for tool in api.tools} == {
        "get_error_log",
        "list_automations_and_scripts",
        "get_automation",
        "save_automation",
        "get_script",
        "save_script",
        "delete_automation",
        "delete_script",
        "get_scene",
        "save_scene",
        "delete_scene",
        "call_action",
        "list_dashboards",
        "get_dashboard",
        "save_dashboard",
        "create_dashboard",
        "update_dashboard",
        "delete_dashboard",
        "find_entities",
        "rename_entity",
        "set_entity_enabled",
        "rename_device",
        "list_hacs_repositories",
        "download_hacs_repository",
        "add_hacs_custom_repository",
        "list_bluetooth_devices",
        "list_dashboard_resources",
        "remove_dashboard_resource",
        "check_tuya_local_devices",
        "update_tuya_local_device",
        "add_tuya_local_device",
        "get_home_health",
        "get_watchdog_status",
        "get_wifi_report",
        "get_deco_settings",
        "reboot_deco",
        "set_watchdog_ignore",
        "set_watchdog_feed",
        "tuya_cloud_device",
        "pair_tuya_devices",
    }

    hass_admin_user.groups = []
    assert (await _api(hass, hass_admin_user)).tools == []
    assert (await _api(hass, None)).tools == []

    # A tool instance obtained earlier still refuses non-admins.
    with pytest.raises(HomeAssistantError, match="administrators"):
        await _call(api, "get_error_log")


async def test_get_error_log(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser
) -> None:
    """Recent errors are returned, newest first."""
    assert await async_setup_component(hass, "system_log", {})
    logging.getLogger("custom_components.alfred").error("Something broke")
    await hass.async_block_till_done()

    result = await _call(await _api(hass, hass_admin_user), "get_error_log", limit=5)
    assert result["entries"][0]["message"] == "Something broke"
    assert result["entries"][0]["level"] == "ERROR"


async def test_edit_automation(
    hass: HomeAssistant,
    setup_alfred,
    hass_admin_user: MockUser,
    config_store: dict[str, Any],
) -> None:
    """Automations are read, validated, saved and reloaded."""
    reloads = async_mock_service(hass, "automation", "reload")
    api = await _api(hass, hass_admin_user)

    result = await _call(api, "get_automation", automation_id="morning")
    assert result["config"]["alias"] == "Morning lights"

    with pytest.raises(HomeAssistantError, match="not found"):
        await _call(api, "get_automation", automation_id="missing")

    new_config = {
        "alias": "Morning lights",
        "triggers": [{"trigger": "time", "at": "06:30:00"}],
        "actions": [],
    }
    result = await _call(
        api, "save_automation", automation_id="morning", config=new_config
    )
    assert result == {"success": True, "automation_id": "morning"}
    assert config_store["automations.yaml"] == [{"id": "morning", **new_config}]
    assert reloads[-1].data == {"id": "morning"}

    result = await _call(api, "save_automation", config={**new_config, "alias": "New"})
    assert len(config_store["automations.yaml"]) == 2
    assert config_store["automations.yaml"][1]["id"] == result["automation_id"]

    with pytest.raises(vol.Invalid):
        await _call(api, "save_automation", config={"triggers": "nonsense"})
    assert len(config_store["automations.yaml"]) == 2


async def test_edit_script(
    hass: HomeAssistant,
    setup_alfred,
    hass_admin_user: MockUser,
    config_store: dict[str, Any],
) -> None:
    """Scripts are saved under their slug and reloaded."""
    reloads = async_mock_service(hass, "script", "reload")
    api = await _api(hass, hass_admin_user)
    config = {"alias": "Good night", "sequence": [{"delay": 1}]}

    await _call(api, "save_script", script_id="good_night", config=config)
    assert config_store["scripts.yaml"] == {"good_night": config}
    assert len(reloads) == 1
    assert (await _call(api, "get_script", script_id="good_night"))["config"] == config


async def test_report_issue(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_models_list,
    hass_admin_user: MockUser,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """With a GitHub token, bugs are filed as issues with Alfred's logs attached."""
    hass.config_entries.async_update_entry(
        config_entry, options={**config_entry.options, CONF_GITHUB_TOKEN: "ghp_test"}
    )
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "system_log", {})
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    logging.getLogger("custom_components.alfred").error("Alfred failed")
    logging.getLogger("other").error("Unrelated")
    await hass.async_block_till_done()

    aioclient_mock.post(
        "https://api.github.com/repos/jacdk777/home-assistant-alfred/issues",
        status=201,
        json={"html_url": "https://github.com/jacdk777/home-assistant-alfred/issues/3"},
    )
    result = await _call(
        await _api(hass, hass_admin_user),
        "report_issue",
        title="Lights",
        description="It failed",
    )
    assert result["url"].endswith("/issues/3")

    _, _, body, headers = aioclient_mock.mock_calls[0]
    assert headers["Authorization"] == "Bearer ghp_test"
    assert body["title"] == "Lights"
    assert "Alfred failed" in body["body"]
    assert "Unrelated" not in body["body"]


async def test_edit_dashboard(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser, hass_storage
) -> None:
    """Dashboards are listed, read and saved, keeping the previous version."""
    hass_storage["lovelace_dashboards"] = {
        "version": 1,
        "data": {
            "items": [
                {
                    "id": "main_dash",
                    "url_path": "main-dash",
                    "title": "Main Dash",
                    "mode": "storage",
                    "require_admin": False,
                    "show_in_sidebar": True,
                }
            ]
        },
    }
    old = {"views": [{"cards": [{"type": "tile", "entity": "switch.cloud"}]}]}
    hass_storage["lovelace.main_dash"] = {
        "version": 1,
        "key": "lovelace.main_dash",
        "data": {"config": old},
    }
    assert await async_setup_component(hass, "lovelace", {})
    api = await _api(hass, hass_admin_user)

    result = await _call(api, "list_dashboards")
    assert {
        "url_path": "main-dash",
        "title": "Main Dash",
        "mode": "storage",
        "icon": None,
        "show_in_sidebar": True,
        "require_admin": False,
    } in result["dashboards"]
    assert (await _call(api, "get_dashboard", url_path="main-dash"))["config"] == old

    with pytest.raises(HomeAssistantError, match="generated automatically"):
        await _call(api, "get_dashboard", url_path="lovelace")
    with pytest.raises(HomeAssistantError, match="No dashboard"):
        await _call(api, "get_dashboard", url_path="missing")
    with pytest.raises(HomeAssistantError, match="not changed"):
        await _call(api, "get_dashboard", url_path="main-dash", previous=True)

    new = {"views": [{"cards": [{"type": "tile", "entity": "light.local"}]}]}
    result = await _call(api, "save_dashboard", url_path="main-dash", config=new)
    assert result == {"success": True, "url_path": "main-dash"}
    assert (await _call(api, "get_dashboard", url_path="main-dash"))["config"] == new
    previous = await _call(api, "get_dashboard", url_path="main-dash", previous=True)
    assert previous["config"] == old

    with pytest.raises(vol.Invalid):
        await _call(api, "save_dashboard", url_path="main-dash", config={"cards": []})


async def test_create_update_delete_dashboard(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser
) -> None:
    """Dashboards are created with cards, renamed and deleted like in the UI."""
    assert await async_setup_component(hass, "lovelace", {})
    api = await _api(hass, hass_admin_user)
    views = {"views": [{"title": "Gas", "cards": [{"type": "tile", "entity": "x.y"}]}]}

    result = await _call(
        api, "create_dashboard", title="House Stats", icon="mdi:chart-bar", config=views
    )
    assert result == {"success": True, "url_path": "house-stats"}
    assert hass.data["frontend_panels"]["house-stats"].sidebar_title == "House Stats"
    assert (await _call(api, "get_dashboard", url_path="house-stats"))[
        "config"
    ] == views
    listed = (await _call(api, "list_dashboards"))["dashboards"]
    assert {
        "url_path": "house-stats",
        "title": "House Stats",
        "mode": "storage",
        "icon": "mdi:chart-bar",
        "show_in_sidebar": True,
        "require_admin": False,
    } in listed

    result = await _call(api, "create_dashboard", title="Energy")
    assert result["url_path"] == "energy-dashboard"
    with pytest.raises(HomeAssistantError, match="already exists"):
        await _call(api, "create_dashboard", title="House Stats")

    result = await _call(
        api, "update_dashboard", url_path="house-stats", title="Consumption Stats"
    )
    assert result["dashboard"]["title"] == "Consumption Stats"
    assert (
        hass.data["frontend_panels"]["house-stats"].sidebar_title == "Consumption Stats"
    )
    with pytest.raises(HomeAssistantError, match="Nothing to change"):
        await _call(api, "update_dashboard", url_path="house-stats")
    with pytest.raises(HomeAssistantError, match="No dashboard"):
        await _call(api, "update_dashboard", url_path="missing", title="X")

    result = await _call(api, "delete_dashboard", url_path="house-stats")
    assert result == {"success": True, "url_path": "house-stats"}
    assert "house-stats" not in hass.data["frontend_panels"]
    with pytest.raises(HomeAssistantError, match="No dashboard"):
        await _call(api, "get_dashboard", url_path="house-stats")
    previous = await _call(api, "get_dashboard", url_path="house-stats", previous=True)
    assert previous["config"] == views


async def test_find_entities(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser
) -> None:
    """Entities are found by integration, domain and text, with their device."""
    entry = MockConfigEntry(domain="tuya_local")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("tuya_local", "abc123")},
        name="Great Room Light Switch",
    )
    entities = er.async_get(hass)
    entities.async_get_or_create(
        "light",
        "tuya_local",
        "abc123-gang-1",
        suggested_object_id="great_room_gang_1",
        device_id=device.id,
        original_name="Gang 1",
    )
    entities.async_get_or_create(
        "switch", "tuya", "tuya.abc123switch_1", suggested_object_id="great_room_1"
    )
    api = await _api(hass, hass_admin_user)

    result = await _call(api, "find_entities", integration="tuya_local")
    assert result["count"] == 1
    assert result["entities"][0] == {
        "entity_id": "light.great_room_gang_1",
        "name": "Gang 1",
        "integration": "tuya_local",
        "state": None,
        "disabled": False,
        "device_id": device.id,
        "device_name": "Great Room Light Switch",
        "device_identifiers": ["tuya_local:abc123"],
    }
    result = await _call(api, "find_entities", search="great room")
    assert [e["entity_id"] for e in result["entities"]] == [
        "light.great_room_gang_1",
        "switch.great_room_1",
    ]
    result = await _call(api, "find_entities", domain="switch")
    assert [e["entity_id"] for e in result["entities"]] == ["switch.great_room_1"]


async def test_tuya_local_devices(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser
) -> None:
    """Tuya Local devices are checked against the LAN scan and can be updated."""
    api = await _api(hass, hass_admin_user)
    with pytest.raises(HomeAssistantError, match="no devices"):
        await _call(api, "check_tuya_local_devices")

    bulb = MockConfigEntry(
        domain="tuya_local",
        title="Chandelier LB 5",
        data={"device_id": "bulb1", "host": "192.168.68.20", "protocol_version": 3.3},
        options={"host": "192.168.68.20", "protocol_version": 3.3},
    )
    switch = MockConfigEntry(
        domain="tuya_local",
        title="Pantry Light 1",
        data={"device_id": "switch1", "host": "192.168.68.30"},
    )
    bulb.add_to_hass(hass)
    switch.add_to_hass(hass)
    hass.data["tuya_local"] = {
        "bulb1": {"device": MagicMock(has_returned_state=False)},
        "switch1": {"device": MagicMock(has_returned_state=True)},
    }
    scan = {"bulb1": {"gwId": "bulb1", "ip": "192.168.68.44", "version": "3.4"}}

    with patch("custom_components.alfred.admin._scan_lan", return_value=scan):
        result = await _call(api, "check_tuya_local_devices")
    assert result["count"] == 2
    assert result["devices"][0] == {
        "entry_id": bulb.entry_id,
        "name": "Chandelier LB 5",
        "device_id": "bulb1",
        "sub_device": False,
        "host": "192.168.68.20",
        "protocol_version": 3.3,
        "connected": False,
        "announced_ip": "192.168.68.44",
        "announced_version": "3.4",
        "local_key_matches_cloud": None,
    }
    assert result["devices"][1]["connected"] is True
    assert result["devices"][1]["announced_ip"] is None

    result = await _call(
        api,
        "update_tuya_local_device",
        entry_id=bulb.entry_id,
        host="192.168.68.44",
        protocol_version="3.4",
    )
    assert result["success"] is True
    assert bulb.data["host"] == bulb.options["host"] == "192.168.68.44"
    assert bulb.data["protocol_version"] == bulb.options["protocol_version"] == 3.4

    await _call(api, "update_tuya_local_device", entry_id=switch.entry_id, host="h2")
    assert switch.data["host"] == "h2"
    assert "host" not in switch.options

    with pytest.raises(HomeAssistantError, match="not set up"):
        await _call(
            api,
            "update_tuya_local_device",
            entry_id=bulb.entry_id,
            refresh_local_key=True,
        )
    with pytest.raises(HomeAssistantError, match="Give a host"):
        await _call(api, "update_tuya_local_device", entry_id=bulb.entry_id)
    with pytest.raises(HomeAssistantError, match="No Tuya Local device"):
        await _call(api, "update_tuya_local_device", entry_id="nope", host="h")
    with pytest.raises(vol.Invalid):
        await _call(
            api,
            "update_tuya_local_device",
            entry_id=bulb.entry_id,
            protocol_version="9",
        )


async def test_follow_tuya_local_ips(
    hass: HomeAssistant, setup_alfred, freezer
) -> None:
    """Disconnected Tuya Local devices are moved to the IP address they announce."""
    moved = MockConfigEntry(
        domain="tuya_local",
        title="Kitchen DL 1",
        data={"device_id": "bulb1", "host": "192.168.68.20"},
        options={"host": "192.168.68.20"},
    )
    silent = MockConfigEntry(
        domain="tuya_local",
        title="Kitchen DL 2",
        data={"device_id": "bulb2", "host": "192.168.68.21"},
    )
    connected = MockConfigEntry(
        domain="tuya_local",
        title="Pantry Light 1",
        data={"device_id": "switch1", "host": "192.168.68.30"},
    )
    for entry in (moved, silent, connected):
        entry.add_to_hass(hass)
    hass.data["tuya_local"] = {
        "bulb1": {"device": MagicMock(has_returned_state=False)},
        "bulb2": {"device": MagicMock(has_returned_state=False)},
        "switch1": {"device": MagicMock(has_returned_state=True)},
    }
    scan = {
        "bulb1": {"gwId": "bulb1", "ip": "192.168.68.44"},
        "switch1": {"gwId": "switch1", "ip": "192.168.68.99"},
    }

    with patch(
        "custom_components.alfred.admin._scan_lan", return_value=scan
    ) as scan_lan:
        freezer.tick(WATCHDOG_INTERVAL)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    scan_lan.assert_called_once()
    assert moved.data["host"] == moved.options["host"] == "192.168.68.44"
    assert silent.data["host"] == "192.168.68.21"
    assert connected.data["host"] == "192.168.68.30"

    # Nothing is scanned while every device is connected.
    hass.data["tuya_local"]["bulb1"]["device"].has_returned_state = True
    hass.data["tuya_local"]["bulb2"]["device"].has_returned_state = True
    with patch("custom_components.alfred.admin._scan_lan") as scan_lan:
        assert await async_follow_tuya_local_ips(hass) == []
    scan_lan.assert_not_called()

    # A failed scan changes nothing.
    hass.data["tuya_local"]["bulb2"]["device"].has_returned_state = False
    with patch(
        "custom_components.alfred.admin._scan_lan",
        side_effect=HomeAssistantError("busy"),
    ):
        assert await async_follow_tuya_local_ips(hass) == []


@pytest.fixture
def tuya_cloud(hass: HomeAssistant):
    """Return a helper that fakes a loaded Tuya cloud integration."""
    entries: list[MockConfigEntry] = []

    def _add(keys: dict[str, str]) -> MagicMock:
        manager = _add_tuya_cloud(hass, keys, entries)
        return manager

    yield _add
    # Don't let teardown try to unload the real Tuya integration.
    for entry in entries:
        entry.mock_state(hass, ConfigEntryState.NOT_LOADED)


def _add_tuya_cloud(
    hass: HomeAssistant, keys: dict[str, str], entries: list[MockConfigEntry]
) -> MagicMock:
    """Set up a loaded Tuya cloud integration that knows these local keys."""
    manager = MagicMock(user_homes=[SimpleNamespace(id="home1")])
    manager.customer_api.get.return_value = {
        "success": True,
        "result": [{"id": dev_id, "local_key": key} for dev_id, key in keys.items()],
    }
    cloud = MockConfigEntry(domain="tuya", state=ConfigEntryState.LOADED)
    cloud.add_to_hass(hass)
    cloud.runtime_data = SimpleNamespace(manager=manager)
    entries.append(cloud)
    return manager


async def test_tuya_local_key_refresh(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser, tuya_cloud
) -> None:
    """A stale local key is spotted and replaced with the Tuya cloud's key."""
    api = await _api(hass, hass_admin_user)
    bulb = MockConfigEntry(
        domain="tuya_local",
        title="Main Bedroom DL 1",
        data={"device_id": "bulb1", "host": "192.168.68.142", "local_key": "old"},
        options={"host": "192.168.68.142", "local_key": "old"},
    )
    child = MockConfigEntry(
        domain="tuya_local",
        title="Hub child",
        data={"device_id": "hub1", "device_cid": "c1", "local_key": "hub"},
    )
    unknown = MockConfigEntry(
        domain="tuya_local",
        title="Not in cloud",
        data={"device_id": "other", "local_key": "k"},
    )
    for entry in (bulb, child, unknown):
        entry.add_to_hass(hass)
    hass.data["tuya_local"] = {}
    manager = tuya_cloud({"bulb1": "new", "hub1": "newhub"})

    with patch("custom_components.alfred.admin._scan_lan", return_value={}):
        result = await _call(api, "check_tuya_local_devices")
    matches = {d["name"]: d["local_key_matches_cloud"] for d in result["devices"]}
    assert matches == {
        "Main Bedroom DL 1": False,
        "Hub child": None,
        "Not in cloud": None,
    }
    manager.customer_api.get.assert_called_with(
        "/v1.0/m/life/ha/home/devices", {"homeId": "home1"}
    )

    result = await _call(
        api, "update_tuya_local_device", entry_id=bulb.entry_id, refresh_local_key=True
    )
    assert result == {
        "success": True,
        "name": "Main Bedroom DL 1",
        "local_key_updated": True,
    }
    assert bulb.data["local_key"] == bulb.options["local_key"] == "new"

    result = await _call(
        api, "update_tuya_local_device", entry_id=bulb.entry_id, refresh_local_key=True
    )
    assert result["local_key_updated"] is False

    with pytest.raises(HomeAssistantError, match="sub-device"):
        await _call(
            api,
            "update_tuya_local_device",
            entry_id=child.entry_id,
            refresh_local_key=True,
        )
    with pytest.raises(HomeAssistantError, match="no local key"):
        await _call(
            api,
            "update_tuya_local_device",
            entry_id=unknown.entry_id,
            refresh_local_key=True,
        )


def _fake_tuya_local_flow(
    hass: HomeAssistant, new_entities: list[str], calls: list[dict[str, Any]]
):
    """Fake Tuya Local's setup flow; the created entry gets these unique IDs."""
    type_field = vol.Required("type", default="simple_light||||")
    type_options = SelectSelector(
        SelectSelectorConfig(
            options=[
                SelectOptionDict(value="simple_light||||", label="Simple light"),
                SelectOptionDict(
                    value="rgbcw_lightbulb||BNETA||PAR16", label="BNETA PAR16"
                ),
            ]
        )
    )
    created: list[MockConfigEntry] = []

    async def _init(domain: str, context: dict[str, Any]) -> dict[str, Any]:
        assert domain == "tuya_local"
        return {"type": "form", "flow_id": "f1", "step_id": "user"}

    async def _configure(flow_id: str, user_input: dict[str, Any]) -> dict[str, Any]:
        calls.append(user_input)
        if "setup_mode" in user_input:
            return {"type": "form", "flow_id": flow_id, "step_id": "local"}
        if "local_key" in user_input:
            return {
                "type": "form",
                "flow_id": flow_id,
                "step_id": "select_type",
                "data_schema": vol.Schema({type_field: type_options}),
            }
        if "type" in user_input:
            return {"type": "form", "flow_id": flow_id, "step_id": "choose_entities"}
        entry = MockConfigEntry(
            domain="tuya_local",
            title=user_input["name"],
            data={**calls[1], "type": calls[2]["type"].split("||")[0]},
        )
        entry.add_to_hass(hass)
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("tuya_local", calls[1]["device_id"])},
            name=user_input["name"],
        )
        for unique_id in new_entities:
            er.async_get(hass).async_get_or_create(
                "light",
                "tuya_local",
                unique_id,
                config_entry=entry,
                device_id=device.id,
                suggested_object_id="new_bulb",
            )
        created.append(entry)
        return {"type": "create_entry", "flow_id": flow_id, "result": entry}

    return (
        patch.object(hass.config_entries.flow, "async_init", side_effect=_init),
        patch.object(
            hass.config_entries.flow, "async_configure", side_effect=_configure
        ),
        created,
    )


async def test_add_tuya_local_device(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser, tuya_cloud
) -> None:
    """A new Smart Life device is added and takes over a dead one's entity IDs."""
    api = await _api(hass, hass_admin_user)
    hass.data["tuya_local"] = {}
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    old = MockConfigEntry(
        domain="tuya_local",
        title="Kitchen DL 1",
        data={"device_id": "old1", "host": "192.168.68.128", "type": "rgbcw_lightbulb"},
    )
    old.add_to_hass(hass)
    old_device = dev_reg.async_get_or_create(
        config_entry_id=old.entry_id,
        identifiers={("tuya_local", "old1")},
        name="Kitchen DL 1",
    )
    dev_reg.async_update_device(old_device.id, area_id="kitchen")
    ent_reg.async_get_or_create(
        "light",
        "tuya_local",
        "old1-light",
        config_entry=old,
        device_id=old_device.id,
        suggested_object_id="kitchen_dl_1",
    )
    ent_reg.async_update_entity("light.kitchen_dl_1", name="Kitchen DL 1")

    tuya_cloud({"new1": "key1", "old1": "key0"})
    scan = {"new1": {"gwId": "new1", "ip": "192.168.68.180", "version": "3.5"}}

    with pytest.raises(HomeAssistantError, match="already this device"):
        await _call(api, "add_tuya_local_device", device_id="old1")
    with pytest.raises(HomeAssistantError, match="no local key"):
        await _call(api, "add_tuya_local_device", device_id="nope")
    with (
        patch("custom_components.alfred.admin._scan_lan", return_value={}),
        pytest.raises(HomeAssistantError, match="not announcing"),
    ):
        await _call(api, "add_tuya_local_device", device_id="new1")

    calls: list[dict[str, Any]] = []
    init, configure, created = _fake_tuya_local_flow(hass, ["new1-light"], calls)
    with (
        patch("custom_components.alfred.admin._scan_lan", return_value=scan),
        init,
        configure,
    ):
        result = await _call(
            api,
            "add_tuya_local_device",
            device_id="new1",
            replace_entry_id=old.entry_id,
        )

    assert calls[0] == {"setup_mode": "manual"}
    assert calls[1] == {
        "device_id": "new1",
        "host": "192.168.68.180",
        "local_key": "key1",
        "protocol_version": "3.5",
        "poll_only": False,
    }
    # The old device's type is picked over Tuya Local's own best match.
    assert calls[2] == {"type": "rgbcw_lightbulb||BNETA||PAR16"}
    assert calls[3] == {"name": "Kitchen DL 1"}
    new = created[0]
    assert result == {
        "success": True,
        "entry_id": new.entry_id,
        "name": "Kitchen DL 1",
        "host": "192.168.68.180",
        "protocol_version": "3.5",
        "type": "rgbcw_lightbulb",
        "replaced": "Kitchen DL 1",
        "entities_taken_over": [{"from": "light.new_bulb", "to": "light.kitchen_dl_1"}],
    }
    assert hass.config_entries.async_get_entry(old.entry_id) is None
    entity = ent_reg.async_get("light.kitchen_dl_1")
    assert entity.config_entry_id == new.entry_id
    assert entity.name == "Kitchen DL 1"
    new_device = dr.async_entries_for_config_entry(dev_reg, new.entry_id)[0]
    assert new_device.area_id == "kitchen"


async def test_add_tuya_local_device_flow_errors(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser, tuya_cloud
) -> None:
    """A refused connection or an unknown type stops the setup and aborts it."""
    api = await _api(hass, hass_admin_user)
    hass.data["tuya_local"] = {}
    tuya_cloud({"new1": "key1"})
    scan = {"new1": {"gwId": "new1", "ip": "192.168.68.180", "version": "3.5"}}

    calls: list[dict[str, Any]] = []
    init, configure, created = _fake_tuya_local_flow(hass, [], calls)
    with (
        patch("custom_components.alfred.admin._scan_lan", return_value=scan),
        init,
        configure,
        patch.object(hass.config_entries.flow, "async_abort") as abort,
        pytest.raises(HomeAssistantError, match="does not offer the type"),
    ):
        await _call(api, "add_tuya_local_device", device_id="new1", type="fan")
    abort.assert_called_once_with("f1")
    assert not created

    async def _refuse(flow_id: str, user_input: dict[str, Any]) -> dict[str, Any]:
        if "setup_mode" in user_input:
            return {"type": "form", "flow_id": flow_id, "step_id": "local"}
        return {
            "type": "form",
            "flow_id": flow_id,
            "step_id": "local",
            "errors": {"base": "connection"},
        }

    init, _, _ = _fake_tuya_local_flow(hass, [], [])
    with (
        patch("custom_components.alfred.admin._scan_lan", return_value=scan),
        init,
        patch.object(hass.config_entries.flow, "async_configure", side_effect=_refuse),
        patch.object(hass.config_entries.flow, "async_abort"),
        pytest.raises(HomeAssistantError, match="could not connect"),
    ):
        await _call(api, "add_tuya_local_device", device_id="new1")

    # Without a wanted type, Tuya Local's preselected best match is used.
    calls = []
    init, configure, created = _fake_tuya_local_flow(hass, [], calls)
    with (
        patch("custom_components.alfred.admin._scan_lan", return_value=scan),
        init,
        configure,
    ):
        result = await _call(
            api, "add_tuya_local_device", device_id="new1", name="Spare bulb"
        )
    assert calls[2] == {"type": "simple_light||||"}
    assert result["name"] == "Spare bulb"
    assert "replaced" not in result


async def test_add_tuya_local_device_closes_stale_setup(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser, tuya_cloud
) -> None:
    """A Tuya Local setup left open for the device is closed before adding it."""
    api = await _api(hass, hass_admin_user)
    hass.data["tuya_local"] = {}
    tuya_cloud({"new1": "key1"})
    scan = {"new1": {"gwId": "new1", "ip": "192.168.68.180", "version": "3.5"}}

    init, configure, created = _fake_tuya_local_flow(hass, [], [])
    flow = hass.config_entries.flow
    with (
        patch("custom_components.alfred.admin._scan_lan", return_value=scan),
        init,
        configure,
        patch.object(
            flow, "async_progress_by_handler", return_value=[{"flow_id": "stale"}]
        ) as progress,
        patch.object(flow, "async_abort") as abort,
    ):
        await _call(api, "add_tuya_local_device", device_id="new1", name="Plug")
    progress.assert_called_once_with("tuya_local", match_context={"unique_id": "new1"})
    abort.assert_called_once_with("stale")
    assert created


async def test_follow_tuya_local_keys(
    hass: HomeAssistant, setup_alfred, tuya_cloud
) -> None:
    """A device that announces at its saved address but won't talk gets a new key."""
    refused = MockConfigEntry(
        domain="tuya_local",
        title="Main Bedroom DL 1",
        data={"device_id": "bulb1", "host": "192.168.68.142", "local_key": "old"},
    )
    silent = MockConfigEntry(
        domain="tuya_local",
        title="Kitchen DL 2",
        data={"device_id": "bulb2", "host": "192.168.68.21", "local_key": "old2"},
    )
    for entry in (refused, silent):
        entry.add_to_hass(hass)
    hass.data["tuya_local"] = {
        "bulb1": {"device": MagicMock(has_returned_state=False)},
        "bulb2": {"device": MagicMock(has_returned_state=False)},
    }
    scan = {"bulb1": {"gwId": "bulb1", "ip": "192.168.68.142"}}

    # Without the Tuya cloud integration nothing changes.
    with patch("custom_components.alfred.admin._scan_lan", return_value=scan):
        assert await async_follow_tuya_local_ips(hass) == []

    manager = tuya_cloud({"bulb1": "new", "bulb2": "new2"})
    refused.mock_state(hass, ConfigEntryState.SETUP_RETRY)
    with (
        patch("custom_components.alfred.admin._scan_lan", return_value=scan),
        patch.object(hass.config_entries, "async_schedule_reload") as reload,
    ):
        assert await async_follow_tuya_local_ips(hass) == ["Main Bedroom DL 1"]
    assert refused.data["local_key"] == "new"
    reload.assert_called_once_with(refused.entry_id)
    # A device that announces nothing is switched off, so its key is left alone.
    assert silent.data["local_key"] == "old2"

    refused.mock_state(hass, ConfigEntryState.NOT_LOADED)

    # A cloud failure changes nothing.
    hass.config_entries.async_update_entry(
        refused, data={**refused.data, "local_key": "old"}
    )
    manager.customer_api.get.side_effect = RuntimeError("cloud down")
    with patch("custom_components.alfred.admin._scan_lan", return_value=scan):
        assert await async_follow_tuya_local_ips(hass) == []


async def test_rename_entity_and_device(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser
) -> None:
    """Entities and devices can be renamed and set back to their own name."""
    entry = MockConfigEntry(domain="tuya_local")
    entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("tuya_local", "abc123")},
        name="Tania Office Light Switch 2",
    )
    entities = er.async_get(hass)
    entities.async_get_or_create(
        "switch",
        "tuya_local",
        "abc123-switch-1",
        suggested_object_id="tania_office_switch_1",
        original_name="Switch 1",
        device_id=device.id,
    )
    api = await _api(hass, hass_admin_user)

    result = await _call(
        api,
        "rename_entity",
        entity_id="switch.tania_office_switch_1",
        name="Tania's Office Light",
    )
    assert result == {
        "success": True,
        "entity_id": "switch.tania_office_switch_1",
        "name": "Tania's Office Light",
    }
    assert entities.async_get("switch.tania_office_switch_1").name == (
        "Tania's Office Light"
    )
    result = await _call(
        api, "rename_entity", entity_id="switch.tania_office_switch_1", name=" "
    )
    assert result["name"] == "Switch 1"
    with pytest.raises(HomeAssistantError, match="No entity"):
        await _call(api, "rename_entity", entity_id="switch.nope", name="x")

    result = await _call(
        api,
        "set_entity_enabled",
        entity_id="switch.tania_office_switch_1",
        enabled=False,
    )
    assert result == {
        "success": True,
        "entity_id": "switch.tania_office_switch_1",
        "enabled": False,
    }
    assert entities.async_get("switch.tania_office_switch_1").disabled_by == (
        er.RegistryEntryDisabler.USER
    )
    result = await _call(
        api,
        "set_entity_enabled",
        entity_id="switch.tania_office_switch_1",
        enabled=True,
    )
    assert result["enabled"] is True
    assert entities.async_get("switch.tania_office_switch_1").disabled_by is None
    with pytest.raises(HomeAssistantError, match="No entity"):
        await _call(api, "set_entity_enabled", entity_id="switch.nope", enabled=True)

    result = await _call(
        api, "rename_device", device_id=device.id, name="Tania Office Switch"
    )
    assert result["name"] == "Tania Office Switch"
    assert devices.async_get(device.id).name_by_user == "Tania Office Switch"
    result = await _call(api, "rename_device", device_id=device.id, name="")
    assert result["name"] == "Tania Office Light Switch 2"
    with pytest.raises(HomeAssistantError, match="No device"):
        await _call(api, "rename_device", device_id="nope", name="x")


def _hacs_repository(
    repository_id: str,
    full_name: str,
    category: str,
    installed: str | None,
    available: str,
) -> MagicMock:
    """A stand-in for a HACS repository object."""
    repository = MagicMock()
    repository.data.id = repository_id
    repository.data.full_name = full_name
    repository.data.category = category
    repository.data.description = f"{full_name} description"
    repository.data.installed = installed is not None
    repository.display_name = full_name.split("/")[1]
    repository.display_installed_version = installed
    repository.display_available_version = available
    repository.pending_update = installed is not None and installed != available

    async def _download(ref: str | None = None) -> None:
        repository.data.installed = True
        repository.display_installed_version = ref or available
        repository.pending_update = False

    repository.update_repository = AsyncMock()
    repository.async_download_repository = AsyncMock(side_effect=_download)
    return repository


async def test_hacs_repositories(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser
) -> None:
    """HACS repositories are listed, searched, downloaded and updated."""
    api = await _api(hass, hass_admin_user)
    with pytest.raises(HomeAssistantError, match="Neither the Marketplace nor HACS"):
        await _call(api, "list_hacs_repositories")

    remote = _hacs_repository(
        "505459170", "Nerwyn/universal-remote-card", "plugin", "3.9.4", "4.11.5"
    )
    mushroom = _hacs_repository(
        "444350375", "piitaya/lovelace-mushroom", "plugin", None, "5.0.0"
    )
    hacs = MagicMock()
    hacs.repositories.list_all = [remote, mushroom]
    hacs.repositories.get_by_id = {"505459170": remote, "444350375": mushroom}.get
    hacs.async_recreate_entities = AsyncMock()
    hacs.data.async_write = AsyncMock()
    hass.data["hacs"] = hacs

    result = await _call(api, "list_hacs_repositories")
    assert result["count"] == 1
    assert result["repositories"][0] == {
        "repository_id": "505459170",
        "full_name": "Nerwyn/universal-remote-card",
        "name": "universal-remote-card",
        "category": "plugin",
        "downloaded": True,
        "installed_version": "3.9.4",
        "available_version": "4.11.5",
        "update_available": True,
    }
    result = await _call(api, "list_hacs_repositories", search="Mushroom")
    assert [r["repository_id"] for r in result["repositories"]] == ["444350375"]

    result = await _call(api, "download_hacs_repository", repository_id="505459170")
    assert result["success"] is True
    assert result["previous_version"] == "3.9.4"
    assert result["installed_version"] == "4.11.5"
    assert result["next_step"] == "Refresh the dashboard page in the browser or app"
    remote.update_repository.assert_awaited_once_with(ignore_issues=True, force=True)
    remote.async_download_repository.assert_awaited_once_with(ref=None)
    hacs.async_recreate_entities.assert_not_awaited()

    result = await _call(
        api, "download_hacs_repository", repository_id="444350375", version="4.9.0"
    )
    assert result["previous_version"] is None
    assert result["installed_version"] == "4.9.0"
    hacs.async_recreate_entities.assert_awaited_once()
    assert hacs.data.async_write.await_count == 2

    mushroom.async_download_repository.side_effect = Exception("rate limited")
    with pytest.raises(HomeAssistantError, match="rate limited"):
        await _call(api, "download_hacs_repository", repository_id="444350375")
    with pytest.raises(HomeAssistantError, match="No repository"):
        await _call(api, "download_hacs_repository", repository_id="1")


async def test_marketplace_repositories(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser
) -> None:
    """The built-in Marketplace (HA 2026.11+) is used when it is set up."""
    api = await _api(hass, hass_admin_user)
    card = _hacs_repository(
        "123", "slipx06/sunsynk-power-flow-card", "plugin", None, "7.0.0"
    )

    async def _install(ref: str | None = None) -> None:
        card.data.installed = True
        card.display_installed_version = ref or "7.0.0"

    card.async_install_repository = AsyncMock(side_effect=_install)
    marketplace = MagicMock()
    marketplace.repositories.list_all = [card]
    marketplace.repositories.get_by_id = {"123": card}.get
    marketplace.warning_acceptances = {}
    hass.data["hacs"] = MagicMock()  # an old HACS must not be preferred
    entry = MagicMock()
    entry.runtime_data = marketplace
    installed: list = []
    async_dispatcher_connect(hass, "marketplace_repository_installed", installed.append)

    loaded_entries = hass.config_entries.async_loaded_entries
    with patch.object(
        hass.config_entries,
        "async_loaded_entries",
        side_effect=lambda domain: (
            [entry] if domain == "marketplace" else loaded_entries(domain)
        ),
    ):
        result = await _call(api, "list_hacs_repositories", search="sunsynk")
        assert [r["repository_id"] for r in result["repositories"]] == ["123"]

        with pytest.raises(HomeAssistantError, match="warning"):
            await _call(api, "download_hacs_repository", repository_id="123")
        card.async_install_repository.assert_not_awaited()

        marketplace.warning_acceptances = {"user": "2026-11-10"}
        result = await _call(api, "download_hacs_repository", repository_id="123")
        await hass.async_block_till_done()

    assert result["installed_version"] == "7.0.0"
    assert result["previous_version"] is None
    assert result["next_step"] == "Refresh the dashboard page in the browser or app"
    card.update_repository.assert_awaited_once_with(ignore_issues=True, force=True)
    card.async_install_repository.assert_awaited_once_with(ref=None)
    card.async_download_repository.assert_not_awaited()
    assert installed == [card]


async def test_add_custom_repository(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser
) -> None:
    """A repository outside the default list is added to the Marketplace."""
    api = await _api(hass, hass_admin_user)
    bj_led = _hacs_repository("777", "8none1/bj_led", "integration", None, "0.0.2")
    listed: dict[str, Any] = {}
    marketplace = MagicMock()
    marketplace.warning_acceptances = {"user": "2026-11-10"}
    marketplace.common.categories = {"integration", "plugin"}
    marketplace.common.renamed_repositories = {}
    marketplace.common.skip = {"8none1/bj_led"}
    marketplace.repositories.get_by_full_name = listed.get
    marketplace.data.async_write = AsyncMock()

    async def _register(repository_full_name: str, category: str) -> None:
        listed[repository_full_name] = bj_led

    marketplace.async_register_repository = AsyncMock(side_effect=_register)
    entry = MagicMock()
    entry.runtime_data = marketplace
    loaded_entries = hass.config_entries.async_loaded_entries
    with patch.object(
        hass.config_entries,
        "async_loaded_entries",
        side_effect=lambda domain: (
            [entry] if domain == "marketplace" else loaded_entries(domain)
        ),
    ):
        with pytest.raises(HomeAssistantError, match="owner/name"):
            await _call(
                api,
                "add_hacs_custom_repository",
                repository="bj_led",
                category="integration",
            )
        with pytest.raises(HomeAssistantError, match="theme category"):
            await _call(
                api,
                "add_hacs_custom_repository",
                repository="a/b",
                category="theme",
            )
        result = await _call(
            api,
            "add_hacs_custom_repository",
            repository="https://github.com/8none1/bj_led.git",
            category="integration",
        )
        assert result["success"] is True
        assert result["already_listed"] is False
        assert result["repository_id"] == "777"
        marketplace.async_register_repository.assert_awaited_once_with(
            repository_full_name="8none1/bj_led", category="integration"
        )
        assert marketplace.common.skip == set()
        marketplace.data.async_write.assert_awaited_once()

        result = await _call(
            api,
            "add_hacs_custom_repository",
            repository="8none1/bj_led",
            category="integration",
        )
        assert result["already_listed"] is True
        assert marketplace.async_register_repository.await_count == 1

        marketplace.async_register_repository.side_effect = None
        marketplace.async_register_repository.return_value = ["no manifest"]
        with pytest.raises(HomeAssistantError, match="no manifest"):
            await _call(
                api,
                "add_hacs_custom_repository",
                repository="x/y",
                category="integration",
            )


async def test_list_bluetooth_devices(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser
) -> None:
    """Bluetooth devices are listed strongest first, with waiting discoveries."""
    api = await _api(hass, hass_admin_user)
    with pytest.raises(HomeAssistantError, match="Bluetooth integration"):
        await _call(api, "list_bluetooth_devices")

    def _info(name: str, address: str, rssi: int) -> SimpleNamespace:
        return SimpleNamespace(
            name=name,
            address=address,
            rssi=rssi,
            source="C8:8A:7B:A9:6E:1E",
            connectable=True,
            service_uuids=["0000ffe0-0000-1000-8000-00805f9b34fb"],
            manufacturer_data={},
        )

    infos = [
        _info("Phone", "AA:BB:CC:DD:EE:FF", -90),
        _info("BJ_LED", "FF:FF:10:20:30:40", -60),
    ]
    scanner = SimpleNamespace(source="C8:8A:7B:A9:6E:1E", name="esp32 proxy")
    flows = [
        {
            "handler": "bj_led",
            "context": {"source": "bluetooth", "unique_id": "ff:ff:10:20:30:40"},
        },
        {"handler": "hue", "context": {"source": "zeroconf", "unique_id": "x"}},
    ]
    # A stand-in, so the test needs none of the Bluetooth libraries
    bluetooth = SimpleNamespace(
        async_discovered_service_info=MagicMock(return_value=infos),
        async_current_scanners=MagicMock(return_value=[scanner]),
    )
    hass.config.components.add("bluetooth")
    with (
        patch.dict(sys.modules, {"homeassistant.components.bluetooth": bluetooth}),
        patch.object(hass.config_entries.flow, "async_progress", return_value=flows),
    ):
        result = await _call(api, "list_bluetooth_devices")
        assert result["count"] == 2
        assert result["scanners"] == ["esp32 proxy"]
        led = result["devices"][0]
        assert led["name"] == "BJ_LED"
        assert led["heard_by"] == "esp32 proxy"
        assert led["discovered_integrations"] == ["bj_led"]
        assert result["devices"][1]["discovered_integrations"] == []
        bluetooth.async_discovered_service_info.assert_called_with(
            hass, connectable=False
        )

        result = await _call(api, "list_bluetooth_devices", search="bj_")
        assert [d["address"] for d in result["devices"]] == ["FF:FF:10:20:30:40"]


async def test_dashboard_resources(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser, hass_storage
) -> None:
    """Dashboard resources are listed and an old one can be removed."""
    hass_storage["lovelace_resources"] = {
        "version": 1,
        "key": "lovelace_resources",
        "data": {
            "items": [
                {
                    "id": "old",
                    "type": "module",
                    "url": "/hacsfiles/android-tv-card/android-tv-card.min.js",
                },
                {
                    "id": "new",
                    "type": "module",
                    "url": "/hacsfiles/universal-remote-card/"
                    "universal-remote-card.min.js?hacstag=50545917041105",
                },
            ]
        },
    }
    assert await async_setup_component(hass, "lovelace", {})
    api = await _api(hass, hass_admin_user)

    result = await _call(api, "list_dashboard_resources")
    assert [r["resource_id"] for r in result["resources"]] == ["old", "new"]
    assert result["resources"][0]["type"] == "module"

    result = await _call(api, "remove_dashboard_resource", resource_id="old")
    assert result == {
        "success": True,
        "removed_url": "/hacsfiles/android-tv-card/android-tv-card.min.js",
    }
    result = await _call(api, "list_dashboard_resources")
    assert [r["resource_id"] for r in result["resources"]] == ["new"]
    with pytest.raises(HomeAssistantError, match="No dashboard resource"):
        await _call(api, "remove_dashboard_resource", resource_id="old")


async def test_delete_automation_and_script(
    hass: HomeAssistant,
    setup_alfred,
    hass_admin_user: MockUser,
    config_store: dict[str, Any],
    entity_registry: er.EntityRegistry,
) -> None:
    """Deleting removes the item from its file and the entity registry."""
    config_store["scripts.yaml"] = {"good_night": {"sequence": []}}
    entity_registry.async_get_or_create("automation", "automation", "morning")
    entity_registry.async_get_or_create("script", "script", "good_night")
    api = await _api(hass, hass_admin_user)

    result = await _call(api, "delete_automation", automation_id="morning")
    assert result == {"success": True, "automation_id": "morning"}
    assert config_store["automations.yaml"] == []
    assert not entity_registry.async_get_entity_id(
        "automation", "automation", "morning"
    )

    await _call(api, "delete_script", script_id="good_night")
    assert config_store["scripts.yaml"] == {}
    assert not entity_registry.async_get_entity_id("script", "script", "good_night")

    with pytest.raises(HomeAssistantError, match="not found"):
        await _call(api, "delete_automation", automation_id="morning")


async def test_edit_scene(
    hass: HomeAssistant,
    setup_alfred,
    hass_admin_user: MockUser,
    config_store: dict[str, Any],
    entity_registry: er.EntityRegistry,
) -> None:
    """Scenes are validated, saved, reloaded, read back and deleted."""
    reloads = async_mock_service(hass, "scene", "reload")
    api = await _api(hass, hass_admin_user)
    config = {"name": "Movie night", "entities": {"light.kitchen": {"state": "off"}}}

    result = await _call(api, "save_scene", scene_id="movie", config=config)
    assert result == {"success": True, "scene_id": "movie"}
    assert config_store["scenes.yaml"] == [{"id": "movie", **config}]
    assert len(reloads) == 1

    result = await _call(api, "get_scene", scene_id="movie")
    assert result["config"]["name"] == "Movie night"

    with pytest.raises(vol.Invalid):
        await _call(api, "save_scene", config={"entities": "nonsense"})
    assert len(config_store["scenes.yaml"]) == 1

    entity_registry.async_get_or_create("scene", "homeassistant", "movie")
    await _call(api, "delete_scene", scene_id="movie")
    assert config_store["scenes.yaml"] == []
    assert not entity_registry.async_get_entity_id("scene", "homeassistant", "movie")


async def test_call_action(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser
) -> None:
    """Any action can be run, with a target, data and an optional response."""
    calls = async_mock_service(hass, "light", "turn_on")
    api = await _api(hass, hass_admin_user)

    result = await _call(
        api,
        "call_action",
        domain="light",
        action="turn_on",
        target={"entity_id": "light.kitchen"},
        data={"brightness": 100},
    )
    assert result == {"success": True}
    assert calls[0].data == {"entity_id": "light.kitchen", "brightness": 100}

    async_mock_service(
        hass,
        "weather",
        "get_forecasts",
        response={"weather.home": {"forecast": []}},
        supports_response=SupportsResponse.ONLY,
    )
    result = await _call(
        api,
        "call_action",
        domain="weather",
        action="get_forecasts",
        data={"type": "daily"},
        return_response=True,
    )
    assert result["response"] == {"weather.home": {"forecast": []}}

    with pytest.raises(HomeAssistantError, match="no action"):
        await _call(api, "call_action", domain="light", action="explode")


async def test_tuya_cloud_device(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser, tuya_cloud
) -> None:
    """Smart Life device settings can be read and changed through the cloud."""
    api = await _api(hass, hass_admin_user)
    with pytest.raises(HomeAssistantError, match="not set up"):
        await _call(api, "tuya_cloud_device", search="switch")

    manager = tuya_cloud({})
    switch = SimpleNamespace(
        id="sw1",
        name="Great Room Switch3",
        product_name="3 gang switch",
        category="kg",
        online=True,
        status={"switch_1": True, "relay_status": "power_off"},
        function={
            "relay_status": SimpleNamespace(
                type="Enum", values='{"range":["power_off","power_on","last"]}'
            )
        },
    )
    bulb = SimpleNamespace(id="b1", name="Kitchen DL 1", online=False)
    manager.device_map = {"sw1": switch, "b1": bulb}

    result = await _call(api, "tuya_cloud_device", search="great")
    assert result == {
        "devices": [
            {
                "device_id": "sw1",
                "name": "Great Room Switch3",
                "product": "3 gang switch",
                "category": "kg",
                "online": True,
            }
        ],
        "truncated": False,
    }
    result = await _call(api, "tuya_cloud_device", device_id="sw1")
    assert result["status"]["relay_status"] == "power_off"
    assert result["settable"]["relay_status"]["type"] == "Enum"

    result = await _call(
        api, "tuya_cloud_device", device_id="sw1", set={"relay_status": "last"}
    )
    assert result == {
        "success": True,
        "device_id": "sw1",
        "sent": {"relay_status": "last"},
    }
    manager.send_commands.assert_called_once_with(
        "sw1", [{"code": "relay_status", "value": "last"}]
    )
    with pytest.raises(HomeAssistantError, match="does not accept switch_9"):
        await _call(api, "tuya_cloud_device", device_id="sw1", set={"switch_9": True})
    with pytest.raises(HomeAssistantError, match="No Tuya cloud device"):
        await _call(api, "tuya_cloud_device", device_id="nope")
    manager.send_commands.side_effect = RuntimeError("offline")
    with pytest.raises(HomeAssistantError, match="refused: offline"):
        await _call(
            api, "tuya_cloud_device", device_id="sw1", set={"relay_status": "last"}
        )
