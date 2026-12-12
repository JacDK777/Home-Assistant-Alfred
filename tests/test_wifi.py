"""Tests for Alfred's Wi-Fi report from a TP-Link Deco mesh."""

from datetime import datetime, timedelta
import os
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, State, SupportsResponse
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util

from .test_admin import _api, _call
from custom_components.alfred.wifi import (
    _async_history,
    _async_restarts,
    analyse_history,
    client_labels,
)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    recorder_db_url: str, enable_custom_integrations: None
) -> None:
    """Load custom_components/, preparing the recorder database before hass."""


NOW = datetime(2026, 12, 5, 18, 0, tzinfo=dt_util.UTC)


def _state(entity_id: str, state: str, minutes_ago: float, **attributes: Any) -> State:
    when = NOW - timedelta(minutes=minutes_ago)
    return State(
        entity_id,
        state,
        {
            "friendly_name": entity_id.split(".")[1].replace("_", " ").title(),
            **attributes,
        },
        last_changed=when,
        last_updated=when,
    )


def _client_drop(
    entity_id: str, at: float, back_after: float | None, deco: str, band: str
) -> list[State]:
    attrs = {"device_type": "client", "deco_device": deco, "connection_type": band}
    states = [
        _state(entity_id, "home", 600, **attrs),
        _state(entity_id, "not_home", at, **attrs),
    ]
    if back_after is not None:
        states.append(_state(entity_id, "home", at - back_after, **attrs))
    return states


def test_analyse_history() -> None:
    """Simultaneous drops become one incident; phones and restarts are told apart."""
    history = {
        # Three switches and a bulb on the downstairs Deco drop within a minute.
        **{
            f"device_tracker.switch_{n}": _client_drop(
                f"device_tracker.switch_{n}", 120 - n * 0.2, 5, "Downstairs", "band2_4"
            )
            for n in range(3)
        },
        "device_tracker.bulb": _client_drop(
            "device_tracker.bulb", 119, None, "Downstairs", "band2_4"
        ),
        # A phone leaves the house for three hours on its own.
        "device_tracker.phone": _client_drop(
            "device_tracker.phone", 400, 180, "Lounge", "band5"
        ),
        # Home Assistant restarting: the tracker goes unavailable, not not_home.
        "device_tracker.tv": [
            _state("device_tracker.tv", "home", 600, device_type="client"),
            _state("device_tracker.tv", "unavailable", 60),
            _state("device_tracker.tv", "home", 58, device_type="client"),
        ],
    }

    report = analyse_history(history, NOW)

    assert report["total_drops"] == 5
    (incident,) = report["mass_drop_incidents"]
    assert incident["devices_dropped"] == 4
    assert incident["by_deco"] == {"Downstairs": 4}
    assert incident["by_band"] == {"band2_4": 4}
    assert incident["typical_minutes_offline"] == 5.0
    assert incident["still_offline"] == ["Bulb"]
    assert "Phone" not in incident["devices"]
    # The phone was away for hours, so it isn't counted as a short drop.
    assert "Phone" not in [d["name"] for d in report["devices_with_most_short_drops"]]
    assert len(report["integration_gaps"]) == 1
    assert report["integration_gaps"][0]["trackers"] == 1


async def test_wifi_report_without_deco(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser
) -> None:
    """Without the Deco integration, the tool explains how to connect it."""
    result = await _call(await _api(hass, hass_admin_user), "get_wifi_report")

    assert result["deco_connected"] is False
    assert "ha-tplink-deco" in result["how_to_connect"]
    assert "owner" in result["how_to_connect"].lower()


async def test_wifi_report(
    hass: HomeAssistant, setup_alfred, hass_admin_user: MockUser, tmp_path
) -> None:
    """Deco nodes, history and the filtered system log are reported."""
    hass.config.config_dir = str(tmp_path)
    entry = MockConfigEntry(domain="tplink_deco", state=ConfigEntryState.LOADED)
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("tplink_deco", "aa:bb")}
    )
    registry = er.async_get(hass)
    node = registry.async_get_or_create(
        "device_tracker",
        "tplink_deco",
        "aa:bb",
        suggested_object_id="downstairs_deco",
        config_entry=entry,
        device_id=device.id,
    )
    cpu = registry.async_get_or_create(
        "sensor",
        "tplink_deco",
        "aa:bb_cpu_usage",
        suggested_object_id="downstairs_deco_cpu_usage",
        config_entry=entry,
        device_id=device.id,
        original_name="CPU usage",
    )
    client = registry.async_get_or_create(
        "device_tracker",
        "tplink_deco",
        "cc:dd",
        suggested_object_id="kitchen_switch",
        config_entry=entry,
    )
    hass.states.async_set(
        node.entity_id,
        "home",
        {
            "friendly_name": "Downstairs Deco",
            "device_type": "deco",
            "master": False,
            "connection_type": "band5",
            "internet_online": True,
            "signal_band5": 2,
            "sw_version": "1.1.0",
        },
    )
    hass.states.async_set(cpu.entity_id, "37", {"unit_of_measurement": "%"})
    hass.states.async_set(
        client.entity_id, "home", {"device_type": "client", "ip": "192.168.68.150"}
    )
    MockConfigEntry(
        domain="tuya_local", title="Kitchen Switch 1", data={"host": "192.168.68.150"}
    ).add_to_hass(hass)

    log_lines = [
        "2026-12-05 17:00:01 INFO hostapd: cc:dd associated",
        "2026-12-05 17:52:10 WARNING wifi: radar detected, switching channel",
        "2026-12-05 17:52:11 INFO hostapd: cc:dd deauthenticated",
        "2026-12-05 17:53:00 INFO ntp: time synced",
    ]
    written: list[str] = []

    async def download(call: ServiceCall) -> dict[str, Any]:
        path = hass.config.path("tplink_deco_logs", call.data["filename"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as file:
            file.write("\n".join(log_lines))
        written.append(path)
        assert call.data["config_entry_id"] == entry.entry_id
        return {"path": path, "line_count": len(log_lines)}

    hass.services.async_register(
        "tplink_deco",
        "download_system_log",
        download,
        supports_response=SupportsResponse.OPTIONAL,
    )

    history = {
        client.entity_id: _client_drop(
            client.entity_id, 10, 2, "Downstairs Deco", "band2_4"
        )
    }
    with patch(
        "custom_components.alfred.wifi._async_history", return_value=history
    ) as get_history:
        result = await _call(
            await _api(hass, hass_admin_user), "get_wifi_report", hours=48
        )

    assert get_history.call_args.args[1] == [node.entity_id, client.entity_id]
    assert result["deco_connected"] is True
    (deco,) = result["deco_nodes"]
    assert deco["name"] == "Downstairs Deco"
    assert deco["online"] is True
    assert deco["connection_type"] == "band5"
    assert deco["sensors"] == {"CPU usage": "37 %"}
    assert result["clients_online_now"] == 1
    assert result["total_drops"] == 1
    assert result["clients_named_from_tuya_local"] == 1
    (flaky,) = result["devices_with_most_short_drops"]
    assert flaky["name"] == "Kitchen Switch 1 Wi-Fi"
    log = result["deco_system_log"]
    assert log["relevant_lines"] == log_lines[1:3]
    assert log["last_lines"] == log_lines
    # The downloaded log is deleted after reading.
    assert written and not os.path.exists(written[0])


async def test_client_labels(hass: HomeAssistant) -> None:
    """Unnamed clients take the name of the Tuya Local device at their address."""
    registry = er.async_get(hass)
    trackers = {}
    for key, ip, attrs in (
        ("lwip0", "192.168.68.10", {}),
        ("wlan0", "192.168.68.11", {}),
        ("named", "192.168.68.10", {}),
        ("gateway", "192.168.68.12", {}),
        ("shared", "192.168.68.13", {}),
        ("phone", "192.168.68.99", {}),
        ("deco", "192.168.68.1", {"device_type": "deco"}),
    ):
        entry = registry.async_get_or_create(
            "device_tracker", "tplink_deco", key, suggested_object_id=key
        )
        trackers[key] = entry.entity_id
        hass.states.async_set(
            entry.entity_id, "home", {"device_type": "client", "ip": ip, **attrs}
        )
    registry.async_update_entity(trackers["named"], name="My name")
    for title, data in (
        ("Bulb 1", {"host": "192.168.68.10"}),
        ("Switch 1", {"host": "192.168.68.11"}),
        ("Gateway", {"host": "192.168.68.12"}),
        ("Gateway sensor", {"host": "192.168.68.12", "device_cid": "abc"}),
        ("Plug A", {"host": "192.168.68.13"}),
        ("Plug B", {"host": "192.168.68.13"}),
        ("Router", {"host": "192.168.68.1"}),
    ):
        MockConfigEntry(domain="tuya_local", title=title, data=data).add_to_hass(hass)

    assert client_labels(hass, trackers.values()) == {
        trackers["lwip0"]: "Bulb 1 Wi-Fi",
        trackers["wlan0"]: "Switch 1 Wi-Fi",
        trackers["gateway"]: "Gateway Wi-Fi",
    }


async def test_analyse_recorded_history(
    recorder_mock: Any, hass: HomeAssistant
) -> None:
    """History read back from the recorder (LazyState objects) can be analysed."""
    from pytest_homeassistant_custom_component.components.recorder.common import (
        async_wait_recording_done,
    )

    start = dt_util.utcnow() - timedelta(minutes=1)
    entity_id = "device_tracker.lwip0"
    attrs = {"device_type": "client", "friendly_name": "lwip0"}
    for state in ("home", "not_home", "home"):
        hass.states.async_set(entity_id, state, attrs)
        await hass.async_block_till_done()
    await async_wait_recording_done(hass)

    history = await _async_history(hass, [entity_id], start)
    result = analyse_history(history, dt_util.utcnow(), {})
    assert result["total_drops"] == 1
    assert result["devices_with_most_short_drops"][0]["name"] == "lwip0"

    # The recorder started with this test, so the drop is Home Assistant starting.
    restarts = await _async_restarts(hass, start)
    assert len(restarts) == 1
    result = analyse_history(history, dt_util.utcnow(), {}, restarts)
    assert result["total_drops"] == 0
    assert result["drops_ignored_after_home_assistant_start"] == 1


def test_drops_after_restart_ignored() -> None:
    """Drops just after Home Assistant starts are the restart, not the Wi-Fi."""
    restart = NOW - timedelta(minutes=60)
    history = {
        f"device_tracker.after_{n}": _client_drop(
            f"device_tracker.after_{n}", 54, 1, "Garage", "band2_4"
        )
        for n in range(5)
    }
    history["device_tracker.later"] = _client_drop(
        "device_tracker.later", 45, 1, "Garage", "band2_4"
    )
    result = analyse_history(history, NOW, None, [restart])
    assert result["drops_ignored_after_home_assistant_start"] == 5
    assert result["total_drops"] == 1
    assert result["mass_drop_incidents"] == []
    assert result["home_assistant_starts"] == [
        dt_util.as_local(restart).isoformat(timespec="seconds")
    ]
