"""Wi-Fi diagnosis from a TP-Link Deco mesh, via the TP-Link Deco integration.

The TP-Link Deco integration (Marketplace: amosyuen/ha-tplink-deco) talks to the
main Deco on the local network. It creates a device tracker for every Deco node
and every client, and can download the Deco's own system log. This module turns
that into a report Alfred can reason about: the state of each Deco, when devices
dropped off the Wi-Fi (grouped into incidents when many drop together), when the
integration itself had no data (a Home Assistant restart or the Deco not
answering), and the relevant lines of the Deco's system log.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
import contextlib
from datetime import datetime, timedelta
from functools import partial
import os
import re
from statistics import median
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_HOME, STATE_NOT_HOME
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import LOGGER

DECO_DOMAIN = "tplink_deco"
TUYA_LOCAL = "tuya_local"
LOG_FILENAME = "alfred-wifi-report.log"

# Drops less than this far apart belong to the same incident.
INCIDENT_GAP = timedelta(minutes=2)
# After Home Assistant starts, the Deco integration shows every client as not
# home until the Deco next reports it, and a second burst follows about six
# minutes later, so drops this soon after a start are the restart, not the
# Wi-Fi.
RESTART_WINDOW = timedelta(minutes=10)
# A client away for longer than this probably left the house (a phone).
LONG_ABSENCE = timedelta(minutes=30)

MAX_INCIDENTS = 30
MAX_DEVICES_LISTED = 15
MAX_LOG_LINES_SCANNED = 5000
MAX_LOG_MATCHES = 120
MAX_LOG_TAIL = 30
MAX_LOG_LINE = 300

# Deco log lines worth showing when diagnosing drop-outs.
LOG_KEYWORDS = re.compile(
    r"disconnect|deauth|disassoc|reboot|restart|reset|offline|online|lost|"
    r"timeout|fail|error|radar|dfs|channel|backhaul|wan|pppoe|dhcp|"
    r"internet|link (?:up|down)|kick|roam|upgrade|firmware|overheat|memory",
    re.IGNORECASE,
)

NOT_CONNECTED = {
    "deco_connected": False,
    "how_to_connect": (
        "The TP-Link Deco integration is not set up. To connect it: install "
        "'TP-Link Deco' (amosyuen/ha-tplink-deco) from the Marketplace with "
        "download_hacs_repository, restart Home Assistant, then add the "
        "integration in Settings > Devices & services with the main Deco's "
        "address (for example http://192.168.68.1), username 'admin' and the "
        "Deco OWNER password (a manager account does not work). Logging in as "
        "owner logs the Deco app out, so the Deco app should use a separate "
        "manager account. Then enable its CPU and memory sensors if wanted."
    ),
}


def _iso(when: datetime) -> str:
    return dt_util.as_local(when).isoformat(timespec="seconds")


def _minutes(delta: timedelta) -> float:
    return round(delta.total_seconds() / 60, 1)


def _most_common(values: Iterable[Any]) -> str:
    return Counter(str(value) for value in values).most_common(1)[0][0]


def _deco_entities(hass: HomeAssistant) -> list[er.RegistryEntry]:
    return [
        entry
        for entry in er.async_get(hass).entities.values()
        if entry.platform == DECO_DOMAIN and not entry.disabled_by
    ]


def tuya_names_by_ip(hass: HomeAssistant) -> dict[str, str]:
    """Map each Tuya Local device's IP address to its name.

    Gateway sub-devices share their gateway's address, and an address claimed
    by two devices can't name either, so both are left out.
    """
    names: dict[str, set[str]] = {}
    for entry in hass.config_entries.async_entries(TUYA_LOCAL):
        config = {**entry.data, **entry.options}
        if (host := config.get("host")) and not config.get("device_cid"):
            names.setdefault(str(host), set()).add(entry.title)
    return {ip: next(iter(titles)) for ip, titles in names.items() if len(titles) == 1}


def client_labels(hass: HomeAssistant, trackers: Iterable[str]) -> dict[str, str]:
    """Name Deco clients the Deco only knows as lwip0, wlan0 and the like.

    Tuya devices report a generic host name to the router, so a client tracker
    nobody has named is labelled with the Tuya Local device at the same IP
    address. Trackers renamed in Home Assistant keep their name.
    """
    if not (tuya := tuya_names_by_ip(hass)):
        return {}
    registry = er.async_get(hass)
    labels = {}
    for entity_id in trackers:
        entry = registry.async_get(entity_id)
        state = hass.states.get(entity_id)
        if (
            entry is not None
            and not entry.name
            and state is not None
            and state.attributes.get("device_type") != "deco"
            and (name := tuya.get(str(state.attributes.get("ip"))))
        ):
            labels[entity_id] = f"{name} Wi-Fi"
    return labels


def _node_report(
    hass: HomeAssistant, tracker: State, entities: Iterable[er.RegistryEntry]
) -> dict[str, Any]:
    """Describe one Deco node: online state, backhaul and its sensors."""
    attrs = tracker.attributes
    entry = er.async_get(hass).async_get(tracker.entity_id)
    sensors = {}
    for sensor in entities:
        if (
            sensor.domain == "sensor"
            and entry is not None
            and sensor.device_id == entry.device_id
            and (state := hass.states.get(sensor.entity_id))
            and state.state not in ("unavailable", "unknown")
        ):
            unit = state.attributes.get("unit_of_measurement")
            sensors[sensor.original_name or state.name] = (
                f"{state.state} {unit}" if unit else state.state
            )
    report = {
        "name": tracker.name,
        "online": tracker.state == STATE_HOME,
        "state_since": _iso(tracker.last_changed),
        "main_deco": attrs.get("master"),
        "internet_online": attrs.get("internet_online"),
        "connection_type": attrs.get("connection_type"),
        "connected_to": attrs.get("deco_device"),
        "signal_band2_4": attrs.get("signal_band2_4"),
        "signal_band5": attrs.get("signal_band5"),
        "model": attrs.get("device_model"),
        "firmware": attrs.get("sw_version"),
        "sensors": sensors,
    }
    return {key: value for key, value in report.items() if value is not None}


def analyse_history(
    history: dict[str, list[State]],
    now: datetime,
    labels: dict[str, str] | None = None,
    restarts: Iterable[datetime] = (),
) -> dict[str, Any]:
    """Find Wi-Fi drops and integration gaps in Deco device tracker history.

    A drop is a tracker going from home to not_home: the Deco itself reported
    the device gone. Unavailable or unknown means the integration had no data
    (Home Assistant restarting, or the Deco not answering) and is reported
    separately so it isn't mistaken for a Wi-Fi drop. `labels` replaces the
    names of trackers by entity id (see client_labels). Drops within
    RESTART_WINDOW after one of `restarts` (Home Assistant starting) are only
    counted, not analysed.
    """
    labels = labels or {}
    restarts = sorted(restarts)

    def after_restart(when: datetime) -> bool:
        return any(start <= when <= start + RESTART_WINDOW for start in restarts)

    restart_drops = 0
    drops: list[dict[str, Any]] = []
    gaps: list[datetime] = []
    for entity_id, states in history.items():
        previous: State | None = None
        for index, state in enumerate(states):
            if state.state in ("unavailable", "unknown"):
                if previous is not None and previous.state not in (
                    "unavailable",
                    "unknown",
                ):
                    gaps.append(state.last_changed)
            elif (
                previous is not None
                and previous.state == STATE_HOME
                and state.state == STATE_NOT_HOME
                and after_restart(state.last_changed)
            ):
                restart_drops += 1
            elif (
                previous is not None
                and previous.state == STATE_HOME
                and state.state == STATE_NOT_HOME
            ):
                back = next(
                    (
                        later.last_changed
                        for later in states[index + 1 :]
                        if later.state == STATE_HOME
                    ),
                    None,
                )
                drops.append(
                    {
                        "entity_id": entity_id,
                        # Recorder states (LazyState) can't give .name.
                        "name": labels.get(entity_id)
                        or state.attributes.get("friendly_name")
                        or entity_id,
                        "kind": state.attributes.get("device_type", "client"),
                        "time": state.last_changed,
                        "back": back,
                        "away": (back or now) - state.last_changed,
                        "deco": state.attributes.get("deco_device")
                        or previous.attributes.get("deco_device"),
                        "band": state.attributes.get("connection_type")
                        or previous.attributes.get("connection_type"),
                    }
                )
            previous = state

    drops.sort(key=lambda drop: drop["time"])
    incidents: list[list[dict[str, Any]]] = []
    for drop in drops:
        if incidents and drop["time"] - incidents[-1][-1]["time"] <= INCIDENT_GAP:
            incidents[-1].append(drop)
        else:
            incidents.append([drop])

    def describe(incident: list[dict[str, Any]]) -> dict[str, Any]:
        returned = [drop["away"] for drop in incident if drop["back"]]
        names = sorted({drop["name"] for drop in incident})
        return {
            "start": _iso(incident[0]["time"]),
            "devices_dropped": len(names),
            "deco_nodes_dropped": sorted(
                {drop["name"] for drop in incident if drop["kind"] == "deco"}
            ),
            "devices": names[:MAX_DEVICES_LISTED],
            "by_deco": dict(Counter(str(drop["deco"]) for drop in incident)),
            "by_band": dict(Counter(str(drop["band"]) for drop in incident)),
            "typical_minutes_offline": (
                _minutes(median(returned)) if returned else None
            ),
            "still_offline": sorted(
                {drop["name"] for drop in incident if not drop["back"]}
            )[:MAX_DEVICES_LISTED],
        }

    # Many devices dropping together points at the Wi-Fi; one at a time is
    # usually that device (or a phone leaving the house).
    mass = [incident for incident in incidents if len(incident) >= 3]
    per_device: dict[str, list[dict[str, Any]]] = {}
    for drop in drops:
        per_device.setdefault(drop["name"], []).append(drop)
    flaky = sorted(
        (
            {
                "name": name,
                "drops": len(items),
                "short_drops": sum(1 for d in items if d["away"] < LONG_ABSENCE),
                "usual_deco": _most_common(d["deco"] for d in items),
                "usual_band": _most_common(d["band"] for d in items),
                "last_drop": _iso(items[-1]["time"]),
            }
            for name, items in per_device.items()
        ),
        key=lambda item: (-item["short_drops"], -item["drops"]),
    )

    gaps.sort()
    gap_groups: list[list[datetime]] = []
    for when in gaps:
        if gap_groups and when - gap_groups[-1][-1] <= INCIDENT_GAP:
            gap_groups[-1].append(when)
        else:
            gap_groups.append([when])

    return {
        "total_drops": len(drops),
        "home_assistant_starts": [_iso(start) for start in restarts][-MAX_INCIDENTS:],
        "drops_ignored_after_home_assistant_start": restart_drops,
        "mass_drop_incidents": [describe(i) for i in mass][-MAX_INCIDENTS:],
        "devices_with_most_short_drops": [
            item for item in flaky if item["short_drops"]
        ][:MAX_DEVICES_LISTED],
        "integration_gaps": [
            {"time": _iso(group[0]), "trackers": len(group)} for group in gap_groups
        ][-MAX_INCIDENTS:],
    }


async def _async_history(
    hass: HomeAssistant, entity_ids: list[str], start: datetime
) -> dict[str, list[State]]:
    from homeassistant.components.recorder import get_instance, history

    if "recorder" not in hass.config.components:
        raise HomeAssistantError("The recorder is not running, so there is no history")
    return await get_instance(hass).async_add_executor_job(
        partial(
            history.get_significant_states,
            hass,
            start,
            None,
            entity_ids,
            significant_changes_only=False,
        )
    )


def _restart_times(hass: HomeAssistant, start: datetime) -> list[datetime]:
    """Return when Home Assistant started since `start`, from the recorder runs."""
    from homeassistant.components.recorder.db_schema import RecorderRuns
    from homeassistant.components.recorder.models import process_timestamp
    from homeassistant.helpers.recorder import session_scope

    with session_scope(hass=hass, read_only=True) as session:
        rows = session.query(RecorderRuns.start).filter(RecorderRuns.start >= start)
        return [process_timestamp(row.start) for row in rows]


async def _async_restarts(hass: HomeAssistant, start: datetime) -> list[datetime]:
    from homeassistant.components.recorder import get_instance

    try:
        return await get_instance(hass).async_add_executor_job(
            _restart_times, hass, start
        )
    except Exception as err:  # noqa: BLE001 - the report works without these
        LOGGER.debug("Could not read Home Assistant start times: %s", err)
        return []


def _read_log(path: str) -> dict[str, Any]:
    """Return the Deco log lines that matter for drop-outs, then delete the file."""
    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            lines = file.read().splitlines()[-MAX_LOG_LINES_SCANNED:]
    finally:
        # The log holds device names and addresses; don't leave copies around.
        with contextlib.suppress(FileNotFoundError):
            os.remove(path)
    lines = [line[:MAX_LOG_LINE] for line in lines if line.strip()]
    return {
        "lines_read": len(lines),
        "relevant_lines": [line for line in lines if LOG_KEYWORDS.search(line)][
            -MAX_LOG_MATCHES:
        ],
        "last_lines": lines[-MAX_LOG_TAIL:],
    }


async def _async_system_log(hass: HomeAssistant, entry_id: str) -> dict[str, Any]:
    if not hass.services.has_service(DECO_DOMAIN, "download_system_log"):
        return {
            "error": "This version of the TP-Link Deco integration can't download "
            "the Deco system log; update it from the Marketplace."
        }
    try:
        response = await hass.services.async_call(
            DECO_DOMAIN,
            "download_system_log",
            {"config_entry_id": entry_id, "filename": LOG_FILENAME},
            blocking=True,
            return_response=True,
        )
    except HomeAssistantError as err:
        return {"error": str(err)}
    path = (response or {}).get("path") or hass.config.path(
        "tplink_deco_logs", LOG_FILENAME
    )
    try:
        return await hass.async_add_executor_job(_read_log, path)
    except OSError as err:
        return {"error": f"Could not read the Deco log: {err}"}


async def async_wifi_report(
    hass: HomeAssistant, hours: int, include_system_log: bool
) -> dict[str, Any]:
    """Build the Wi-Fi report for the last `hours` hours."""
    entries = [
        entry
        for entry in hass.config_entries.async_entries(DECO_DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]
    if not entries:
        if hass.config_entries.async_entries(DECO_DOMAIN):
            return {
                "deco_connected": False,
                "problem": "The TP-Link Deco integration is set up but not "
                "loaded; check its status in Settings > Devices & services.",
            }
        return NOT_CONNECTED

    entities = _deco_entities(hass)
    trackers = [e.entity_id for e in entities if e.domain == "device_tracker"]
    nodes = []
    clients_online = clients_offline = 0
    for entity_id in trackers:
        if (state := hass.states.get(entity_id)) is None:
            continue
        if state.attributes.get("device_type") == "deco":
            nodes.append(_node_report(hass, state, entities))
        elif state.state == STATE_HOME:
            clients_online += 1
        else:
            clients_offline += 1

    labels = client_labels(hass, trackers)
    now = dt_util.utcnow()
    report: dict[str, Any] = {
        "deco_connected": True,
        "hours": hours,
        "deco_nodes": nodes,
        "clients_online_now": clients_online,
        "clients_offline_now": clients_offline,
        "clients_named_from_tuya_local": len(labels),
    }
    try:
        start = now - timedelta(hours=hours)
        history = await _async_history(hass, trackers, start)
        restarts = await _async_restarts(hass, start)
        report.update(analyse_history(history, now, labels, restarts))
    except HomeAssistantError as err:
        report["history_error"] = str(err)

    if include_system_log:
        report["deco_system_log"] = await _async_system_log(hass, entries[0].entry_id)
    return report
