"""Alfred's watchdog: find integrations whose entities went unavailable and repair them.

Every few minutes the watchdog looks for entities that have been unavailable for
a while, groups them by the integration entry that provides them and tries to
bring that entry back:

- Tuya Local devices first get Alfred's IP and local key follow (admin.py), and
  are only reloaded when the device still announces itself on the network (a
  bulb that announces nothing has no power, so reloading it can't help).
- Bulbs that are switched off at the wall are unavailable too. The watchdog
  learns which switch powers which bulb (a bulb that drops out right after a
  switch turns off, and comes back right after it turns on, twice) and leaves a
  bulb alone while its switch is off. It can also be told.
- A Tuya Local bulb that stays off the network while its wall switch is on has
  probably fallen back into pairing mode. When Alfred has the Tuya and Wi-Fi
  settings, the watchdog re-adds it (pairing.py), at most twice per outage.
- An Android Debug Bridge TV that can't be reached is pointed at the address its
  Android TV Remote twin (the same TV, in the same area) now uses: a TV that moves
  from its cable to Wi-Fi, or gets a new address, otherwise stays blind for good.
- Everything else is reloaded, with a growing pause between attempts.

The watchdog remembers what it did. When an entry comes back after a repair the
repair is counted as a fix for that integration; an integration that has had
several repairs and never come back from one is no longer repaired automatically
and only reported. After a few failed attempts Alfred raises a notification in
Home Assistant saying what is down, what it tried and the most likely cause, and
can send the same to a phone (night-time messages wait for the morning). One
outage gets a limited number of reloads; after that the watchdog only waits for
the device to come back.

Entities left over from devices an integration no longer provides (Home
Assistant shows them as restored while their integration runs fine) are not
outages: they are listed so they can be removed, and never reloaded.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, time, timedelta
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    ATTR_RESTORED,
    EVENT_STATE_CHANGED,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er, storage
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import DOMAIN, LOGGER

WATCHDOG_INTERVAL = timedelta(minutes=5)
# How long an entity must have been unavailable before the watchdog acts.
GRACE_PERIOD = timedelta(minutes=10)
# Pause after each attempt on the same entry; the last one repeats.
BACKOFF = (
    timedelta(minutes=10),
    timedelta(minutes=30),
    timedelta(hours=2),
    timedelta(hours=6),
)
NOTIFY_AFTER_ATTEMPTS = 3
# An integration that has been repaired this often without ever coming back
# from a repair is only reported from then on.
GIVE_UP_AFTER_TRIES = 6
HISTORY_LENGTH = 50
# A bulb that goes unavailable this soon after a switch turns off (or comes
# back this soon after it turns on) is probably powered by that switch.
FEED_WINDOW = timedelta(minutes=3)
# How often that has to be seen before the watchdog relies on it.
FEED_MIN_SEEN = 2
TAUGHT = 100
# Spread reloads out when a lot goes down at once (a Wi-Fi or power outage).
MAX_RELOADS_PER_CHECK = 5
# Reloads for one outage; after that the watchdog waits for the device.
MAX_RELOADS_PER_OUTAGE = 6
# Phone notifications raised in this window are sent when it ends.
QUIET_START = time(22, 0)
QUIET_END = time(6, 30)

# Bluetooth integrations: a device drops out when it is out of range of every
# Bluetooth adapter and proxy, or its battery is flat.
BLUETOOTH_DOMAINS = frozenset(
    {
        "bluemaestro",
        "bthome",
        "govee_ble",
        "ibeacon",
        "inkbird",
        "led_ble",
        "mopeka",
        "oralb",
        "qingping",
        "sensirion_ble",
        "sensorpush",
        "switchbot",
        "thermobeacon",
        "thermopro",
        "xiaomi_ble",
        "yalexs_ble",
    }
)
AUTH_WORDS = ("auth", "credential", "password", "token", "login", "sign in")

# Devices from these integrations are unavailable whenever they are switched
# off or away from home (TVs in standby, phones), which is normal.
DEFAULT_IGNORED_DOMAINS = frozenset(
    {
        DOMAIN,
        "androidtv",
        "androidtv_remote",
        "braviatv",
        "cast",
        "dlna_dmr",
        "mobile_app",
        "samsungtv",
        "webostv",
    }
)

# Helpers that combine other entities (light groups, templates...) are
# unavailable whenever their members are; repairing the members is what helps.
DERIVED_DOMAINS = frozenset(
    {
        "derivative",
        "filter",
        "group",
        "integration",
        "min_max",
        "statistics",
        "switch_as_x",
        "template",
        "threshold",
        "trend",
        "utility_meter",
    }
)
SKIPPED_DOMAINS = DEFAULT_IGNORED_DOMAINS | DERIVED_DOMAINS

TUYA_LOCAL = "tuya_local"
ANDROID_TV = "androidtv"
ANDROID_TV_REMOTE = "androidtv_remote"
ACTION_FOLLOW = "follow address"
ACTION_RELOAD = "reload"
ACTION_PAIR = "re-pair"
# Re-pairing a device in pairing mode: how long to send, how often to try.
PAIR_SECONDS = 180
MAX_PAIR_ATTEMPTS = 2
PAIR_COOLDOWN = timedelta(hours=6)
PAIR_NOTIFICATION_ID = f"{DOMAIN}_watchdog_pairing"

STORAGE_KEY = f"{DOMAIN}.watchdog"
STORAGE_VERSION = 1


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _parse(value: str | None) -> datetime | None:
    return dt_util.parse_datetime(value) if value else None


class Watchdog:
    """Keeps track of unavailable integrations and repairs them."""

    def __init__(self, hass: HomeAssistant, notify_service: str | None = None) -> None:
        """Initialize the watchdog."""
        self.hass = hass
        # notify action (without "notify.") that also gets the notifications.
        self.notify_service = (notify_service or "").strip().removeprefix(
            "notify."
        ) or None
        # Phone notifications waiting for the end of quiet hours.
        self.pending_notices: list[dict[str, str]] = []
        # entry_id -> leftover entities the running integration no longer has.
        self.orphans: dict[str, list[str]] = {}
        self._store: storage.Store[dict[str, Any]] = storage.Store(
            hass, STORAGE_VERSION, STORAGE_KEY
        )
        self._lock = asyncio.Lock()
        self.ignored: set[str] = set()
        # entry_id -> tracking info for entries that are currently down.
        self.issues: dict[str, dict[str, Any]] = {}
        self.history: list[dict[str, Any]] = []
        # integration domain -> {"tries": int, "fixes": int}
        self.learned: dict[str, dict[str, int]] = {}
        # entity_id -> {switch entity_id: times seen}: which switch powers it.
        self.feeds: dict[str, dict[str, int]] = {}
        self.last_pairing: str | None = None
        # switch entity_id -> (state it changed to, when), for recent changes.
        self._recent: dict[str, tuple[str, datetime]] = {}

    async def async_load(self) -> None:
        """Load what the watchdog remembered from before a restart."""
        data = await self._store.async_load() or {}
        self.ignored = set(data.get("ignored", []))
        self.issues = {
            entry_id: issue
            for entry_id, issue in data.get("issues", {}).items()
            if issue.get("integration") not in SKIPPED_DOMAINS
        }
        for entry_id in set(data.get("issues", {})) - set(self.issues):
            persistent_notification.async_dismiss(self.hass, _notification_id(entry_id))
        self.history = data.get("history", [])
        self.learned = {
            domain: stats
            for domain, stats in data.get("learned", {}).items()
            if domain not in SKIPPED_DOMAINS
        }
        self.feeds = {
            entity_id: counts
            for entity_id, counts in data.get("feeds", {}).items()
            if entity_id.startswith("light.")
        }
        self.last_pairing = data.get("last_pairing")
        self.pending_notices = data.get("pending_notices", [])

    def _data(self) -> dict[str, Any]:
        return {
            "ignored": sorted(self.ignored),
            "issues": self.issues,
            "history": self.history[-HISTORY_LENGTH:],
            "learned": self.learned,
            "feeds": self.feeds,
            "last_pairing": self.last_pairing,
            "pending_notices": self.pending_notices,
        }

    def _save(self) -> None:
        self._store.async_delay_save(self._data, 5)

    def _log(self, entry: Any, action: str, outcome: str) -> None:
        self.history.append(
            {
                "time": _iso(dt_util.utcnow()),
                "entry_id": entry.entry_id,
                "name": entry.title,
                "integration": entry.domain,
                "action": action,
                "outcome": outcome,
            }
        )
        del self.history[:-HISTORY_LENGTH]

    def _learned(self, domain: str) -> dict[str, int]:
        return self.learned.setdefault(domain, {"tries": 0, "fixes": 0})

    def repairs_help(self, domain: str) -> bool:
        """Whether reloading has a chance of fixing this integration."""
        stats = self.learned.get(domain)
        return not (
            stats and stats["fixes"] == 0 and stats["tries"] >= GIVE_UP_AFTER_TRIES
        )

    def set_ignored(self, target: str, ignored: bool) -> None:
        """Ignore an entity id or an integration entry id, or stop ignoring it."""
        if ignored:
            self.ignored.add(target)
            self.issues.pop(target, None)
            persistent_notification.async_dismiss(self.hass, _notification_id(target))
        else:
            self.ignored.discard(target)
        self._save()

    @callback
    def async_state_changed(self, event: Event[EventStateChangedData]) -> None:
        """Learn which switch powers which bulb from the order things happen in."""
        entity_id = event.data["entity_id"]
        old, new = event.data["old_state"], event.data["new_state"]
        if old is None or new is None or old.state == new.state:
            return
        now = new.last_changed
        if (
            entity_id.split(".", 1)[0] in ("switch", "light")
            and old.state in (STATE_ON, STATE_OFF)
            and new.state in (STATE_ON, STATE_OFF)
        ):
            self._recent[entity_id] = (new.state, now)
            return
        if not entity_id.startswith("light."):
            # Only bulbs are powered by a wall switch.
            return
        if new.state == STATE_UNAVAILABLE:
            expected = STATE_OFF
        elif old.state == STATE_UNAVAILABLE:
            expected = STATE_ON
        else:
            return
        seen = False
        for switch, (state, when) in list(self._recent.items()):
            if now - when > FEED_WINDOW:
                del self._recent[switch]
            elif state == expected and switch != entity_id:
                counts = self.feeds.setdefault(entity_id, {})
                counts[switch] = counts.get(switch, 0) + 1
                seen = True
        if seen:
            self._save()

    def feed_of(self, entity_id: str) -> str | None:
        """The switch the watchdog has learned powers this entity."""
        counts = self.feeds.get(entity_id)
        if not counts:
            return None
        switch, seen = max(counts.items(), key=lambda item: item[1])
        return switch if seen >= FEED_MIN_SEEN else None

    def teach_feed(self, switch: str, entity_ids: list[str]) -> None:
        """Record that a switch powers these entities."""
        for entity_id in entity_ids:
            self.feeds[entity_id] = {switch: TAUGHT}
        self._save()

    def _powered_off(self, entity: er.RegistryEntry, device_feeds: dict) -> bool:
        switch = self.feed_of(entity.entity_id) or device_feeds.get(entity.device_id)
        if switch is None:
            return False
        state = self.hass.states.get(switch)
        return state is not None and state.state == STATE_OFF

    def _device_feeds(self) -> dict[str, str]:
        """Switch per device: a bulb's other entities share its power supply."""
        entities = er.async_get(self.hass)
        device_feeds: dict[str, str] = {}
        for entity_id in self.feeds:
            entity = entities.async_get(entity_id)
            if entity and entity.device_id and (switch := self.feed_of(entity_id)):
                device_feeds[entity.device_id] = switch
        return device_feeds

    def powered_on(self, entity_ids: list[str]) -> bool:
        """Whether a known wall switch has been powering these entities a while."""
        entities = er.async_get(self.hass)
        device_feeds = self._device_feeds()
        now = dt_util.utcnow()
        for entity_id in entity_ids:
            entity = entities.async_get(entity_id)
            switch = self.feed_of(entity_id) or (
                device_feeds.get(entity.device_id) if entity else None
            )
            state = self.hass.states.get(switch) if switch else None
            if (
                state is not None
                and state.state == STATE_ON
                and now - state.last_changed >= GRACE_PERIOD
            ):
                return True
        return False

    def unavailable_by_entry(
        self, grace: timedelta = GRACE_PERIOD
    ) -> dict[str, list[str]]:
        """Entities unavailable for longer than `grace`, by config entry.

        Leftover entities (restored while their integration is loaded) are
        collected in `orphans` instead.
        """
        now = dt_util.utcnow()
        entities = er.async_get(self.hass)
        found: dict[str, list[str]] = {}
        orphans: dict[str, list[str]] = {}
        loaded: dict[str, bool] = {}
        device_feeds = self._device_feeds()
        for entity in entities.entities.values():
            if (
                entity.disabled_by is not None
                or entity.config_entry_id is None
                or entity.platform in SKIPPED_DOMAINS
                or entity.entity_id in self.ignored
                or entity.config_entry_id in self.ignored
            ):
                continue
            state = self.hass.states.get(entity.entity_id)
            if state is None or state.state != STATE_UNAVAILABLE:
                continue
            entry_id = entity.config_entry_id
            if state.attributes.get(ATTR_RESTORED):
                if entry_id not in loaded:
                    entry = self.hass.config_entries.async_get_entry(entry_id)
                    loaded[entry_id] = (
                        entry is not None and entry.state is ConfigEntryState.LOADED
                    )
                if loaded[entry_id]:
                    # The integration runs but no longer provides this entity.
                    orphans.setdefault(entry_id, []).append(entity.entity_id)
                    continue
            if now - state.last_changed < grace or self._powered_off(
                entity, device_feeds
            ):
                continue
            found.setdefault(entry_id, []).append(entity.entity_id)
        self.orphans = orphans
        return found

    async def async_check(self) -> None:
        """Run one round: note recoveries, then repair what is still down."""
        if self._lock.locked():
            return
        async with self._lock:
            await self._async_check()

    async def _async_check(self) -> None:
        # Let the Tuya Local IP and key follow run first: it fixes the most
        # common causes and its scan tells which devices have power.
        from .admin import (
            _tuya_local_connected,
            async_follow_tuya_local_ips,
            async_scan_tuya_local,
        )

        self._follow_android_tvs()
        found: dict[str, Any] = {}
        if any(
            not _tuya_local_connected(self.hass, entry)
            for entry in self.hass.config_entries.async_entries(TUYA_LOCAL)
        ):
            found = await async_scan_tuya_local(self.hass)
            await async_follow_tuya_local_ips(self.hass, found)
        # Recovered means nothing of the entry is unavailable any more. Right
        # after a restart every entity looks freshly unavailable (inside the
        # grace period), which must not count as a recovery.
        still_down = self.unavailable_by_entry(timedelta(0))
        down = self.unavailable_by_entry()
        now = dt_util.utcnow()
        changed = False

        for entry_id in list(self.issues):
            if entry_id in down or entry_id in still_down:
                continue
            issue = self.issues.pop(entry_id)
            changed = True
            persistent_notification.async_dismiss(self.hass, _notification_id(entry_id))
            self._drop_pending_notice(entry_id)
            entry = self.hass.config_entries.async_get_entry(entry_id)
            if entry is None:
                continue
            if issue.get("last_action") == ACTION_PAIR:
                self._log(entry, ACTION_PAIR, "fixed")
                LOGGER.info("Watchdog: %s is back after re-pairing", entry.title)
            elif issue.get("last_action"):
                self._learned(entry.domain)["fixes"] += 1
                self._log(entry, issue["last_action"], "fixed")
                LOGGER.info("Watchdog: %s is back after a reload", entry.title)
            else:
                self._log(entry, "none", "recovered on its own")
        if self._flush_pending_notices(now):
            changed = True

        reloads = 0
        to_pair: list[tuple[Any, dict[str, Any]]] = []
        for entry_id, entity_ids in down.items():
            entry = self.hass.config_entries.async_get_entry(entry_id)
            if (
                entry is None
                or entry.disabled_by is not None
                or entry.domain in SKIPPED_DOMAINS
            ):
                continue
            issue = self.issues.get(entry_id)
            if issue is None:
                issue = self.issues[entry_id] = {
                    "name": entry.title,
                    "integration": entry.domain,
                    "down_since": _iso(now),
                    "attempts": 0,
                    "next_attempt": _iso(now),
                    "last_action": None,
                    "notified": False,
                }
                changed = True
            issue["entities"] = sorted(entity_ids)

            next_attempt = _parse(issue.get("next_attempt"))
            if next_attempt and now < next_attempt:
                continue
            if not self.repairs_help(entry.domain):
                issue["skipped"] = "reloading never fixed this integration"
                if issue["attempts"]:
                    self._notify(entry, issue)
                changed = True
                continue
            if entry.domain == TUYA_LOCAL:
                config = {**entry.data, **entry.options}
                if config.get("device_id") not in found:
                    # No power (wall switch off) or off the network: a reload
                    # can't help, so wait without counting an attempt.
                    issue["skipped"] = "the device is not on the network"
                    changed = True
                    if self.powered_on(entity_ids):
                        # Powered but silent: probably in pairing mode.
                        if issue.get("pair_attempts", 0) < MAX_PAIR_ATTEMPTS:
                            to_pair.append((entry, issue))
                        else:
                            self._notify(entry, issue)
                    continue
            if issue["attempts"] >= MAX_RELOADS_PER_OUTAGE:
                skipped = (
                    f"reloaded {issue['attempts']} times in this outage without "
                    "success, so the watchdog is waiting for it to come back"
                )
                if issue.get("skipped") != skipped:
                    issue["skipped"] = skipped
                    issue.pop("next_attempt", None)
                    changed = True
                self._notify(entry, issue)
                continue
            if reloads >= MAX_RELOADS_PER_CHECK:
                continue
            issue.pop("skipped", None)
            reloads += 1
            await self._async_reload(entry, issue, now)
            changed = True
            if issue["attempts"] >= NOTIFY_AFTER_ATTEMPTS:
                self._notify(entry, issue)

        if to_pair and await self._async_pair(to_pair, now):
            changed = True
        if changed:
            self._save()

    def _follow_android_tvs(self) -> None:
        """Point unreachable ADB TVs at the address their remote twin uses now."""
        for entry, host in android_tv_moves(self.hass):
            old = entry.data.get("host")
            LOGGER.info("Watchdog: %s moved from %s to %s", entry.title, old, host)
            title = host if entry.title == old else entry.title
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, "host": host}, title=title
            )
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
            self._log(entry, ACTION_FOLLOW, f"moved from {old} to {host}")
            self._save()

    async def _async_pair(
        self, to_pair: list[tuple[Any, dict[str, Any]]], now: datetime
    ) -> bool:
        """Re-add devices that look stuck in pairing mode; True when started."""
        from .pairing import async_start_pairing, pairing_run, pairing_settings

        last = _parse(self.last_pairing)
        if (last and now - last < PAIR_COOLDOWN) or pairing_run(self.hass).running:
            return False
        try:
            pairing_settings(self.hass)
        except HomeAssistantError:
            return False  # Not set up: the user re-adds devices themselves.
        names = [entry.title for entry, _ in to_pair]

        @callback
        def _done(run: Any) -> None:
            joined = [d.get("name") or d.get("id") for d in run.paired]
            if run.error:
                result = f"Re-pairing failed: {run.error}"
            elif joined:
                result = f"Re-added: {', '.join(joined)}."
            else:
                result = (
                    "No device joined. A bulb that is dark (not flashing) while "
                    "its switch is on may have failed or lost power."
                )
            persistent_notification.async_create(
                self.hass,
                f"{', '.join(names)} stayed off the network while the wall switch "
                f"was on, so Alfred tried re-adding them. {result}",
                title="Alfred watchdog",
                notification_id=PAIR_NOTIFICATION_ID,
            )

        try:
            await async_start_pairing(self.hass, PAIR_SECONDS, None, _done)
        except HomeAssistantError as err:
            LOGGER.warning("Watchdog could not start re-pairing: %s", err)
            return False
        self.last_pairing = _iso(now)
        LOGGER.info("Watchdog: re-pairing %s", ", ".join(names))
        for entry, issue in to_pair:
            issue["pair_attempts"] = issue.get("pair_attempts", 0) + 1
            issue["last_action"] = ACTION_PAIR
            issue["last_attempt"] = _iso(now)
            self._log(entry, ACTION_PAIR, "started")
        return True

    async def _async_reload(
        self, entry: Any, issue: dict[str, Any], now: datetime
    ) -> None:
        LOGGER.info(
            "Watchdog: reloading %s (%s), unavailable: %s",
            entry.title,
            entry.domain,
            ", ".join(issue["entities"]),
        )
        try:
            await self.hass.config_entries.async_reload(entry.entry_id)
        except (HomeAssistantError, ValueError) as err:
            LOGGER.debug("Watchdog could not reload %s: %s", entry.title, err)
            outcome = f"reload failed: {err}"
        else:
            outcome = (
                "reloaded"
                if entry.state is ConfigEntryState.LOADED
                else f"reloaded, now {entry.state.value}"
            )
        issue["attempts"] += 1
        issue["last_action"] = ACTION_RELOAD
        issue["last_attempt"] = _iso(now)
        pause = BACKOFF[min(issue["attempts"], len(BACKOFF)) - 1]
        issue["next_attempt"] = _iso(now + pause)
        self._learned(entry.domain)["tries"] += 1
        self._log(entry, ACTION_RELOAD, outcome)

    def _notify(self, entry: Any, issue: dict[str, Any]) -> None:
        if issue.get("notified"):
            return
        issue["notified"] = True
        if issue.get("pair_attempts"):
            tried = (
                f"Alfred tried re-adding it {issue['pair_attempts']} times while "
                "its wall switch was on, without success. It may have failed or "
                "lost power"
            )
        elif issue["attempts"]:
            tried = f"Alfred reloaded it {issue['attempts']} times without success"
        else:
            tried = "Alfred stopped reloading it because that has never helped"
        cause = self.likely_cause(entry, issue)
        message = (
            f"{entry.title} ({entry.domain}) has been unavailable since "
            f"{_local(issue['down_since'])}. {tried}. {cause} Unavailable: "
            f"{', '.join(issue['entities'])}. Ask Alfred to ignore it if "
            "this is expected."
        )
        persistent_notification.async_create(
            self.hass,
            message,
            title="Alfred watchdog",
            notification_id=_notification_id(entry.entry_id),
        )
        if self.notify_service:
            notice = {
                "entry_id": entry.entry_id,
                "title": f"Alfred: {entry.title} is down",
                "message": f"{tried}. {cause}",
            }
            if _quiet_hours(dt_util.utcnow()):
                self._drop_pending_notice(entry.entry_id)
                self.pending_notices.append(notice)
            else:
                self._send(notice)

    def likely_cause(self, entry: Any, issue: dict[str, Any]) -> str:
        """The most likely reason this entry is down, in one sentence."""
        reason = (entry.reason or "").lower()
        if entry.state is ConfigEntryState.SETUP_ERROR or any(
            word in reason for word in AUTH_WORDS
        ):
            return (
                "Its sign-in or setup has failed, so it most likely needs to be "
                "reconfigured in Settings > Devices & services."
            )
        if entry.domain == TUYA_LOCAL and issue.get("skipped") == (
            "the device is not on the network"
        ):
            if issue.get("pair_attempts"):
                return (
                    "It stays silent while its wall switch is on, so it may have "
                    "failed or be stuck in pairing mode."
                )
            return (
                "It is not announcing itself on the network, so it most likely "
                "has no power (its switch or plug is off) or its Wi-Fi has "
                "frozen; switching it off and on at the wall usually helps."
            )
        if entry.domain in BLUETOOTH_DOMAINS:
            return (
                "No Bluetooth adapter or proxy can hear it, so it is most likely "
                "out of range or its battery is flat."
            )
        if entry.state is not ConfigEntryState.LOADED:
            return (
                "Home Assistant can't reach it, so it is most likely switched off "
                "or unplugged, or has a new network address."
            )
        return (
            "Its integration is running but reports the device offline, so check "
            "the device itself, its power and its own app."
        )

    def _send(self, notice: dict[str, str]) -> None:
        """Send a notification to the configured phone."""
        service = self.notify_service
        if not service or not self.hass.services.has_service("notify", service):
            LOGGER.warning("Watchdog: notify.%s does not exist", service)
            return

        async def _async_send() -> None:
            try:
                await self.hass.services.async_call(
                    "notify",
                    service,
                    {"title": notice["title"], "message": notice["message"]},
                    blocking=True,
                )
            except (HomeAssistantError, ValueError) as err:
                LOGGER.warning("Watchdog could not notify %s: %s", service, err)

        self.hass.async_create_task(_async_send(), "Alfred watchdog notify")

    def _drop_pending_notice(self, entry_id: str) -> None:
        self.pending_notices = [
            notice
            for notice in self.pending_notices
            if notice.get("entry_id") != entry_id
        ]

    def _flush_pending_notices(self, now: datetime) -> bool:
        """Send the notices held back overnight; True when there were any."""
        if not self.pending_notices or _quiet_hours(now):
            return False
        for notice in self.pending_notices:
            # Only what is still down: the rest sorted itself out overnight.
            if notice.get("entry_id") in self.issues:
                self._send(notice)
        self.pending_notices = []
        return True

    def status(self) -> dict[str, Any]:
        """What the watchdog is tracking, has done and has learned."""
        issues = []
        for entry_id, issue in self.issues.items():
            entry = self.hass.config_entries.async_get_entry(entry_id)
            cause = self.likely_cause(entry, issue) if entry else None
            issues.append({"entry_id": entry_id, **issue, "likely_cause": cause})
        return {
            "issues": issues,
            "history": list(reversed(self.history[-20:])),
            "learned": self.learned,
            "ignored": sorted(self.ignored),
            "powered_by": {
                entity_id: switch
                for entity_id in sorted(self.feeds)
                if (switch := self.feed_of(entity_id))
            },
            "ignored_integrations": sorted(SKIPPED_DOMAINS - {DOMAIN}),
            "leftover_entities": {
                entry_id: sorted(entity_ids)
                for entry_id, entity_ids in self.orphans.items()
            },
            "phone_notifications": self.notify_service,
            "held_until_morning": len(self.pending_notices),
        }


def _entry_areas(hass: HomeAssistant, entry_id: str) -> set[str]:
    return {
        device.area_id
        for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry_id)
        if device.area_id
    }


def android_tv_moves(hass: HomeAssistant) -> list[tuple[Any, str]]:
    """ADB TV entries that can't connect, with the address to try instead.

    The Android TV Remote integration finds its TV by name on the network and
    keeps its address up to date; the Android Debug Bridge one does not. So an
    ADB TV that can't connect, with exactly one connected Android TV Remote in
    the same area at another address, is that TV at its new address.
    """
    remotes = [
        entry
        for entry in hass.config_entries.async_entries(ANDROID_TV_REMOTE)
        if entry.state is ConfigEntryState.LOADED and entry.data.get("host")
    ]
    tvs = hass.config_entries.async_entries(ANDROID_TV)
    in_use = {
        entry.data.get("host")
        for entry in tvs
        if entry.state is ConfigEntryState.LOADED
    }
    moves = []
    for entry in tvs:
        if entry.disabled_by is not None or entry.state not in (
            ConfigEntryState.SETUP_RETRY,
            ConfigEntryState.SETUP_ERROR,
        ):
            continue
        areas = _entry_areas(hass, entry.entry_id)
        if not areas:
            continue
        hosts = {
            remote.data["host"]
            for remote in remotes
            if _entry_areas(hass, remote.entry_id) & areas
        }
        if len(hosts) != 1:
            continue
        host = hosts.pop()
        if host != entry.data.get("host") and host not in in_use:
            moves.append((entry, host))
    return moves


def _local(value: str) -> str:
    when = _parse(value)
    return dt_util.as_local(when).strftime("%-d %b %H:%M") if when else value


def _quiet_hours(now: datetime) -> bool:
    local = dt_util.as_local(now).time()
    return local >= QUIET_START or local < QUIET_END


def _notification_id(entry_id: str) -> str:
    return f"{DOMAIN}_watchdog_{entry_id}"


def async_get_watchdog(hass: HomeAssistant) -> Watchdog | None:
    """The running watchdog, if Alfred is set up."""
    return hass.data.get(STORAGE_KEY)


async def async_start_watchdog(
    hass: HomeAssistant, notify_service: str | None = None
) -> Callable[[], None]:
    """Start the watchdog; return a stop callback."""
    watchdog = Watchdog(hass, notify_service)
    await watchdog.async_load()
    hass.data[STORAGE_KEY] = watchdog

    async def _async_tick(now: datetime) -> None:
        await watchdog.async_check()

    stop = async_track_time_interval(
        hass, _async_tick, WATCHDOG_INTERVAL, name="Alfred watchdog"
    )
    stop_listening = hass.bus.async_listen(
        EVENT_STATE_CHANGED, watchdog.async_state_changed
    )

    def _stop() -> None:
        stop()
        stop_listening()
        hass.data.pop(STORAGE_KEY, None)

    return _stop
