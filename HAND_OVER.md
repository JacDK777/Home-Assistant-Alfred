# Home Assistant hand-over

Everything someone (a person or Claude) needs to pick up managing this Home Assistant setup.
The same file lives in both GitHub repositories and in the Claude project's shared files at
`handover/HAND_OVER.md`. A daily scheduled task refreshes it when something has changed.

**Last updated:** 2027-01-02 (04:55)

> **Passwords and tokens are not in this file.** They are kept only in the Claude project's
> shared files at `handover/credentials.md`, which is never committed to git. This file only
> says where each credential lives.

---

## 1. The setup at a glance

| Item | Value |
| --- | --- |
| Owner | Jacques De Kock (GitHub `JacDK777`) |
| Home Assistant version | 2026.12.2 (seen 2026-12-16) |
| Config folder in the Terminal & SSH add-on | `/homeassistant` (not `/config` on this version) |
| Network | TP-Link Deco mesh (Deco app; login in credentials). LAN `192.168.68.x`; HA at `192.168.68.148:8123`; NAS at `192.168.0.153` |
| Remote access | Home Assistant Cloud (Nabu Casa); URL in credentials |
| Claude project | "Alfred and Home Assistant" on claude.ai |
| Phone | Samsung S22 Ultra; side button → Digital assistant → Home Assistant Assist (Alfred) |

## 2. Repositories

### `JacDK777/home-assistant-config`: the live HA config
- Default branch: `main`. This repo **is** the `/homeassistant` folder on the HA box.
- Synced into HA by the **Git pull** add-on:
  - Repository: `https://github.com/JacDK777/home-assistant-config.git` (no token in the URL)
  - Deployment user: `JacDK777`; Deployment password: the fine-grained GitHub token (see credentials)
  - Branch `main`, remote `origin`, Git command `pull`, Auto restart **on**, Polling **on**, interval **300 s**
  - Healthy log ends with "Already up to date".
- The HA box's own git remote was set with
  `git remote set-url origin https://github.com/JacDK777/home-assistant-config.git` (token removed).
- `.gitignore` keeps out: `secrets.yaml`, `.storage/`, `*.db*`, `*.log*`, `.cloud/`, `deps/`, `tts/`,
  `backups/`, `custom_components`, `ip_bans.yaml`, `automations.yaml`, `scripts.yaml`, `scenes.yaml`,
  `.cache/`, `.ha_run.lock`.
  - Automations, scripts and scenes are deliberately **not** in git: they are UI-managed and edited
    through the HA connector, so tracking them would make Git pull conflict.
  - Dashboards (e.g. Main Dash) live in `.storage/` and are therefore **not** in git either.
- `packages/` (loaded with `!include_dir_named packages`): `water_stats.yaml` (config PRs #7/#8: municipal in, rain in,
  house use, irrigation out per zone, live flow rates, `input_boolean.water_house_supply`) and `solar_stats.yaml`
  (PR #9: solar autarky today sensor), and `gas_stats.yaml` (PR #11: `sensor.gas_level_filtered`, 2-hour median of
  1-minute samples to drop junk readings; PR #12 halves double-echo distances). These feed the **House Stats** dashboard.
  `light_switch_buttons.yaml` (PRs #13/#14): room defaults for the remembered switch scenes after a restart (bedrooms about 1%
  at 4110 K) and Tania's office switch as a button. `irrigation.yaml` (PRs #15/#16): Home Assistant runs all Rain Bird watering
  (see section 5). `irrigation_runs.yaml`: measures the litres of every valve run from the tank probe
  (event `irrigation_run_measured`, logbook "Irrigation run", `sensor.irrigation_<zone>_litres_per_10_min`).
  `powercalc.yaml` (PR #24, needs the Powercalc integration from the Marketplace): estimated watts per room from on/off states
  (`sensor.<room>_estimated_power`; typical values, not measured). `oven_energy.yaml` (PR #25): real oven kWh worked out from
  `sensor.oven_mains_1_power` (the CBI switch's own energy counter undercounts), `sensor.oven_energy_today` / `_month`.
  `irrigation_reminders.yaml` (PR #28, garden project): Sunday irrigation-plan reminder and 6-weekly lawn feeding reminder
  on Jacques's phone. PR #23 (merged 2026-12-01) fixed the run logger's tank sensor id.
  `bedroom_night_mode.yaml` (PR #30, merged 2026-12-10): `input_boolean.main_bedroom_night_mode`. When it's on, the Main Bedroom wall
  switch brings back only DL 5; when it's off (Day), it brings back all five. Toggling it while the lights are on applies straight away.
  The toggle is on Main Dash under the Master Bedroom Lights tile.
  `mika_camera_ptz.yaml` (PR #31, merged 2026-12-12): ONVIF pan/tilt for the Jooan camera (`script.mika_camera_nudge`). The camera
  turned out to be static, so its dashboard buttons were removed. The package does nothing now and could be removed in a small PR.
  `alfred_health.yaml` (PR #34, merged 2026-12-20): `sensor.alfred_open_faults` (every 5 min) lists what is broken. It skips bulbs whose
  wall switch is off, devices marked "Off on purpose", and the travel baby monitor plug while away. It ignores TVs, phones and helpers.
  Jacques's phone gets one alert per new fault with action buttons (reload, turn the feeding switch back on, off on purpose, snooze), a 07:30 digest, and a
  "welcome home" digest. Away = only water, gas, power, Ring, garage, Wi-Fi and HA alert at once; night = only Mika's room, water and gas.
  Master toggle `input_boolean.alfred_proactive_alerts` (on). Faults are remembered for 6 h after clearing, so the 2 AM restart doesn't re-announce them.
- Contents: `configuration.yaml`, `blueprints/`, `esphome/` (empty), `www/community/` (HACS frontend
  cards: button-card, mushroom, template-entity-row, tv-card, flex-horseshoe, atomic-calendar-revive,
  HTML Jinja2 template card).
- **Rule:** all YAML changes go as pull requests for Jacques to approve. Git pull applies them
  within 5 minutes of merge and restarts HA if needed.

### `JacDK777/Home-Assistant-Alfred`: the Alfred custom integration
- Default branch: `claude/amazing-bell-51b2u2` (there is no `main`).
- Alfred = Claude as an Assist conversation agent (HACS custom repository, type Integration).
  Version 0.16.0 (installed 2026-11-11). Default model `claude-haiku-5-5`, requires `anthropic>=0.125.0` (HA's pin).
- Merged PRs: #1 CI fixes + MIT license, #2 `voluptuous-openapi` requirement,
  #3 Alfred admin tools (error log, automations/scripts, GitHub issues), #4 tool-format fix for HA 2026.9+,
  #7 dashboard tools (list/get/save_dashboard) + find_entities, #8 check_tuya_local_devices /
  update_tuya_local_device, #9 auto-reconnect of Tuya Local devices to their new IP every 5 min,
  #10 rename_entity / rename_device, #12 HACS tools (list_hacs_repositories, download_hacs_repository)
  and dashboard resource tools (list/remove_dashboard_resource). Alfred always names the exact version and
  waits for a yes before downloading anything from HACS. #15 (0.8.0) scenes (get/save/delete_scene), delete_automation /
  delete_script and call_action (run any HA action). #16 butler icon. #17 (0.9.0) Huckleberry medication and
  temperature actions, #18 (0.10.0) Huckleberry activity timers (bath, tummy time), #19 (0.10.1) device-registry deprecation fix.
  #20/#21 (0.11.x) fresh Tuya Local keys from the Tuya cloud integration, #22/#23 (0.12.0/0.12.1) watchdog,
  #24 (0.12.2) `set_entity_enabled` and `tuya_cloud_device` (read and change Smart Life device settings, everything but pairing).
  #26 create/update/delete_dashboard, #27 (0.14.0) HACS tools use HA 2026.11's built-in Marketplace,
  #25 + #28 (0.15.0) `pair_tuya_devices` (EZ-mode re-pairing; Tuya IoT and Wi-Fi details in Alfred's options),
  `add_hacs_custom_repository` and `list_bluetooth_devices`.
  #29 (0.16.0) watchdog re-pairs a bulb by itself when it stays offline 10 min with its switch on.
  #31 (0.17.0) `alfred.tv`: presses keys, types, or opens an app or link on an Android TV over the Android Debug Bridge
  integration, then returns a fresh screenshot and the on-screen text (HA's own screenshot only refreshes every few minutes).
  #43 (0.20.0, 2026-12-20, installed `0334938` on 2026-12-21, loads at the 2 AM restart): the watchdog keeps open outages across a restart,
  lists entities left behind by removed devices as `leftover_entities` (never reloaded), caps reloads at 6 per outage, and gives each outage a
  likely cause. There's a new optional **Phone notifications** option (e.g. `notify.mobile_app_sm_s908e`; empty until set; night ones wait until
  06:30). New admin tool `get_home_health` ("what's wrong?").
  #44 (0.21.0, merged 2027-01-01, installed `6ff2086`, loads at the 2 AM restart): admin tools `get_deco_settings` (reads the
  Deco's settings pages) and `reboot_deco` (restarts one Deco).
  0.19.0–0.19.4 (2026-12-05, pushed straight to the base branch, installed as `1a2459f`): Wi-Fi drop-out report from the TP-Link
  Deco mesh (`get_wifi_report`). It needs the **TP-Link Deco** Marketplace integration (installed, signed in with the Deco owner
  account; the Deco app needs a separate manager account because the owner login logs the app out). The report shows each Deco's
  status, backhaul and signal, groups devices that dropped together, leaves out HA restarts (10-min window), reads the Deco's system
  log, and names lwip0/wlan0 clients after the Tuya Local device at that IP.
  0.21.0 (2027-01-01): `get_deco_settings` reads Deco pages (path/form, read operation only, secrets hidden) on the TP-Link
  Deco integration's session and lists the pages the firmware refuses; `reboot_deco` reboots one Deco by name (confirm first).
  The S7 on firmware 1.6.3 refuses the system log. Its local web page (https://192.168.68.1) has a self-signed certificate.
  #36 (0.18.2, 2026-11-22) the watchdog follows an Android Debug Bridge TV to its new IP address.
  #33 (0.18.1, 2026-11-18) closes a Tuya Local setup left open for the device before adding it.
  #32 (0.18.0, 2026-11-16) `add_tuya_local_device`: adds a Smart Life device to Tuya Local by itself (key from the Tuya cloud
  integration, IP from the network) and can replace a dead device, taking over its entity IDs, name and area.
  Alfred can restart HA itself (call_action).
- After updating Alfred (`update.alfred_update` install + restart; see the standing rule below), start a **new Claude thread** to see the new tools.
- **Standing rule (Jacques, 2026-11-06): after Jacques merges an Alfred PR, Claude installs the update itself** (`update.install` on
  `update.alfred_update` with the merge commit, then restart HA) without asking. HA 2026.11 replaced HACS with the built-in
  Marketplace, which blocks installs until its warning is accepted once in the UI.
- **Restart rule (Jacques, 2026-12-17; overrides the restart part above): no restarts during the day.** HA restarts only at
  02:00 SAST (`automation.daily_home_assistant_restart_2_am`). Merges and Alfred installs happen during the day and load at 2 AM.
  If a YAML change must apply sooner, use reload actions instead. Plan tests and calibrations around 02:00–02:10. The Git pull add-on's
  **auto_restart must be off** (Jacques to set in its Configuration, because the tools can't change add-on options); until it is, a config merge still restarts HA.
- **Standing rule (Jacques, 2026-11-07): always give the best possible fix, even an unconventional one.** Before asking Jacques
  to do something by hand (Smart Life app, HA UI), check whether Claude can do it: hidden or disabled entities (for example
  the Tuya cloud `select.*_power_on_behavior`), the Tuya cloud API via HA, or a new Alfred tool in a PR. Offer that first.
- Wall switches: set Power-on behavior / Relay Status to **memory** ("Restart Memory"). Tuya Local `*_initial_state` does not stick on
  most switches, so use the Tuya cloud selects (enable with `set_entity_enabled`, Alfred 0.12.2+).
- `scripts/tuya_swap.py` (merged in #7): swaps Tuya cloud entities
  on a dashboard for their Tuya Local twins by Tuya device ID. Dry run by default, `--apply` backs up
  the dashboard first, then restart HA. Run in the Terminal add-on:
  `curl -sL https://raw.githubusercontent.com/JacDK777/Home-Assistant-Alfred/3e492a6a44986e53616657a7cc435a63ce3d07e6/scripts/tuya_swap.py -o /tmp/tuya_swap.py && python3 /tmp/tuya_swap.py`
  (`apk add python3` if python3 is missing).

#### Alfred: Smart Life control and re-pairing (PRs #24, #25, #29; 2026-11-10/11)
- `tuya_cloud_device`: reads and changes any Smart Life device setting through HA's Tuya integration (for example `relay_status=last`). All 8 wall switches are set to "last state".
- `pair_tuya_devices`: re-adds devices in EZ pairing mode (fast flash) through the Tuya IoT Platform project "HA TuyaLocal" (Central Europe). The credentials and Wi-Fi details are in Alfred's options. The free IoT Core plan needs renewing every few months (error 28841002 means it has expired).
- The watchdog re-pairs a Tuya Local bulb by itself when it stays offline for 10 minutes while its known switch is on. It tries at most twice per outage and at most once every 6 hours.
- Taught feeds: `switch.main_bedroom_light_switch_1` powers Main Bedroom DL1–5. `light.great_room_light_switch_3_gang_1` powers the 23 Great Room bulbs.
- Kitchen DL1: the socket is empty (bulb removed 2026-11-16). `light.kitchen_dl_1` is disabled but keeps its name, group and
  automation places; when a working bulb is fitted, add it in Smart Life and swap it in with `add_tuya_local_device`.
  The leftover Smart Life entries "Kitchen 1" and "PAR16-PA-WIFI-TY-RGBCW 23" can be deleted. Re-pairing hasn't been proven on a real flashing bulb yet.
- In this cloud session, new Alfred tools can be called through `conversation.process` with agent `conversation.alfred` until a new session lists them.

### `JacDK777/Alfred_App`: the standalone Alfred phone app
- Android app (sideloaded on the S22): "Hey Alfred" wake word, Claude (Sonnet by default) plus the HA MCP server,
  so it has the same Assist and Alfred admin tools and asks before changing anything. Admin tools need an admin HA token.
- Installs from the repo's Releases page; since PR #10 it checks GitHub on open and offers a one-tap **Update**
  (also Settings → Updates → Check for Updates). Can be set as the phone's Digital assistant app.
- Voice: the user's own designed Afrikaans "Alfred" voice on ElevenLabs (credit-limited; ran out on 2026-11-05),
  PR #11 added Azure Speech "Willem" (free F0 tier, key pasted in Settings → Free voice, region South Africa North)
  and an offline Afrikaans voice as backup. Keys live in the app's settings, not in this doc.
- Version 0.1.48 on the S22 (2026-11-14). Moving to its own Claude project; its full hand-over is
  `handover/ALFRED_VOICE_APP_HANDOVER.md` in this project's shared files (no secrets).
- Worked on in the "Build standalone Alfred voice app" thread. Not in this hand-over routine's GitHub scope, so no copy of this doc there.

## 3. How Claude reaches Home Assistant

- **HA MCP connector** (claude.ai custom connector at `https://<HA internet URL>/api/mcp`, signed in
  with the HA admin account). Exposes the **Assist** API (devices exposed to Assist) and **Alfred admin**
  (error log, automations/scripts, dashboards, entity lookup and rename, Tuya Local device checks and IP
  updates). It cannot read YAML files.
- **GitHub** for YAML (PRs on `home-assistant-config`) and Alfred code (PRs on `Home-Assistant-Alfred`).
- **Terminal & SSH add-on** for anything else: Jacques runs commands and pastes the output.
  Paste is Ctrl+Shift+V; password prompts show nothing while typing.

## 4. Alfred configuration (Settings → Devices & services → Alfred → Configure)

- Control Home Assistant: **Assist** + **Alfred admin**.
- Web search: can be enabled ("Allow web search"); about US$0.01 per search, max 3 per question.
  Suggested instruction line for general-assistant use is in the Alfred thread.
- Optional GitHub token field (Issues read/write on the Alfred repo) for bug reports; issues are public.
- Admin tools only work for HA admin users.
- Wake word: a phone can't do "Hey Alfred"; S22 uses side-button hold. A real "Hey Alfred" needs a
  Voice PE / Wyoming satellite with a custom openWakeWord or microWakeWord model.

## 5. Devices and integrations

- **Tuya → Tuya Local (make-all, installed via HACS custom repo `https://github.com/make-all/tuya-local`)**.
  Added via Smart Life QR login; each device needs its IP (reserve it in the router).
  - Wall switches: Foyer, Great Room, Outside, Garage, Pantry, Wine Cellar, Guest Bathroom, Guest Bedroom,
    Main Bedroom, En-Suite, JDK Study, Braai. (Since 2026-12-10 the Guest Bedroom area is **Mika's Room**, see below.) 3-gang switches (great room, downstairs) appear as
    `light.*_gang_N` in Tuya Local.
  - Plugs: Oven Mains, Heat Mat socket 1, Grow Domes, Wine Cellar "Open Switch".
  - Lights (BNETA = Tuya): Kitchen, Kitchen Pendants, Dining, Dining Room DL2, Chandelier, Main Bedroom,
    Great Room, Living Room, Braai Room DL1, Tania Office Light LB 1.
  - Tania office switch gangs are named "Tania's Office Light" and "Tania's Office Bathroom Light".
  - 45 Tuya Local devices. "error 901: Unable to Connect" means the bulb is unreachable: either its wall switch is
    off (no power) or its IP changed. On 2026-10-18, 28 bulbs had new IPs; all were reconnected and Alfred now
    follows IP changes automatically. 4 Living Room DLs were re-added with new local keys. Details:
    `/mnt/project-files/tuya-local/bulb-ip-check.md`. Reserving every Tuya device's IP in the Deco is still recommended.
    Known feeds: **Main Bedroom Light Switch 1** → Main Bedroom DL 1–5.
  - Ginny vacuum is on Tuya Local (`vacuum.ginny_2`, `sensor.ginny_battery_2`).
- **Main Dash** (`lovelace` dashboard `new-dash-v1`, UI-managed) uses only Tuya Local entities since 2026-10-18;
  the Grow Domes card uses `switch.plant_fan_1` and the Ginny tiles use the Tuya Local vacuum.
  The water tank cards are on **House Stats → Water** and use the ESPHome probe (`sensor.outside_water_tank_*`) since 2026-11-20.
  - Old cloud **Tuya** integration is kept but most of its entities are disabled. Still enabled: Temp & Humidity
    Sensor (no local copy) and an unnamed A60 bulb.
- **Samsung WindFree aircons (3)** (Living Room 192.168.68.116, Main Bedroom .100, Mika's Room .106): since 2026-12-16 they run
  locally through **LocalThings** (HACS `mbillow/localthings` v0.41.0; no key was needed for the ARA-WW-TP1-22 Wi-Fi boards).
  Samsung ended free SmartThings API access on 2026-12-15 ("Quota exceeded"; the paid Developer Plan isn't offered in South Africa).
  They kept their entity names, rooms and voice names. Room temperature/humidity headers and the Aircon Light tiles use the LocalThings
  sensors and display-light switches. There's no live power reading, and the energy totals read "unknown", so Powercalc estimates stay.
  The SmartThings integration was deleted by 2026-12-18. Reserve .116/.100/.106 in the Deco. The **HW-S800B soundbar** (192.168.68.140) needs a pre-shared key
  that LocalThings can't get, so it isn't in HA (the only route is the unofficial "smortthings" app; skipped). If LocalThings fails,
  the fallback is ESPHome `esphome_samsung_ac` on the F1/F2 terminals (M5Stack ATOM Lite + RS485 base per unit).
- **Comfee (Midea) aircon:** plan (2026-11-22) to control it locally with an ESP32 running ESPHome's Midea component on the
  unit's USB port (ESP32 WROOM DevKit, 4-channel 3.3V↔5V level shifter, USB-A plug; Jacques buys from Micro Robotics or
  ISP Home). Claude sends the wiring and ESPHome config once the parts arrive. As of 2026-11-27 it's a planned purchase: a
  9000 BTU Comfee inverter for the JDK study (13 m², Bedroom 3 on the plan), about R5,499 at Takealot plus install; ESP32 parts
  about R200 (plus Dupont jumpers; soldering needed for the level shifter). Parts (with spares) ordered from Micro Robotics on
  2026-12-01. On 2026-12-08 the **Study Aircon** ESPHome config was created and validated in HA, and a setup guide was published
  ([Study aircon ESP32 setup guide](https://claude.ai/artifact/5vxKhw9mzr8TExkrEXW6GY)). The aircon's TX/RX pins are unconfirmed:
  if HA gets no data, swap the two pins in the config and push it over Wi-Fi (no resoldering).
  **Installed (model Alliance Comfee FCMI-09) but not cooling on 2026-12-16:** the compressor runs and the display shows what is most
  likely **EL 0C** (refrigerant leak). Jacques was told to leave it off and call the installer to check the service valves, flare
  joints, vacuum and charge. Unit warranty goes through Alliance/Comfee SA (livecomfee.co.za). The ESP32 isn't connected yet.
  2026-12-31: the ESP32 board flashes but its Wi-Fi radio can't transmit ("Auth Expired" even next to the Deco, no fallback hotspot),
  so it is faulty. Next: Jacques claims a dead-on-arrival swap from Micro Robotics (bought 2026-12-01) and/or buys the ESP32-S3
  external-antenna board (about R259; config then needs the S3 change). The soldered level converter and USB plug move across;
  the swapped TX/RX pin order is still untested.
- **TCL TVs (3)** via Chromecast/DLNA: Living Room TCL TV at 192.168.68.101, Bedroom TV at 192.168.68.167. Cast can turn
  them off but not on (they drop off Wi-Fi in standby). **Android TV Remote** integration is now added for both
  (`remote.living_room_tcl_tv` / `media_player.living_room_tcl_tv_2`, `remote.bedroom_tv` / `media_player.bedroom_tv`).
  Living Room TV shows as three duplicate entities.
  - **Remotes** dashboard: TV remotes use Universal Remote Card 4.12.1 (HACS); old android-tv-card / tv-card
    resources removed. Keyboard buttons use live typing; scripts `script.living_room_tv_type_text` and
    `script.bedroom_tv_type_text` send text. Live typing needs **Enable IME** on (Android TV Remote → Configure).
- **Huckleberry** (baby tracker, Mika): HACS custom repo `Woyken/huckleberry-homeassistant` (now v0.5.9), added 2026-10-25,
  signed in with the Huckleberry account (unofficial Firebase API). Device "Mika" (`device_id 3445e23e0b7211c4ef1c664f8163cdb5`):
  `sensor.mika_sleep/nursing/bottle/diaper/growth/medication`, `switch.mika_sleep_timer`, `switch.mika_nursing_left/right`,
  `calendar.mika_events`. Actions `huckleberry.log_bottle`, `log_diaper_*`, `log_activity`, `start/complete_sleep` etc.
  **Mika** dashboard (`dashboard-mika`, UI-managed) has status tiles, quick-log buttons (bottles are breast milk) and a history calendar.
  Voice logging via Alfred: scripts `script.mika_log_bottle` (default breast milk), `mika_log_nappy` (wet/dirty/both/dry with pee size, poo size, colour, consistency; refuses and asks if any are missing), `mika_sleep`, `mika_log_activity`,
  `mika_log_solids`, breastfeeding `mika_breastfeed_start` (asks "which side?"), `mika_breastfeed_start_left/right`,
  `mika_breastfeed_stop_left/right` (pause that side, feed stays open), `mika_breastfeed_stop` (save the feed), and
  `mika_nursing` ("breastfeeding extras": switch/pause/resume/cancel). Helper `mika_breastfeed_stop_side` is not exposed.
  Added 2026-11-04: `mika_log_medication` and `mika_log_temperature` (need Alfred 0.9.0, Alfred PR #17, which adds `alfred.huckleberry_log_medication` / `huckleberry_list_medications` / `huckleberry_log_temperature` because the Huckleberry integration has no medicine or temperature action; unknown medicines are refused unless confirmed as new), plus `mika_log_growth` (kg/cm) and `mika_log_pump` (ml + minutes). Live timers `mika_bath` and `mika_tummy_time` (start/stop/pause/resume/cancel) need Alfred 0.10.0 (PR #18, `alfred.huckleberry_activity_timer`); `mika_log_activity` still logs a finished one. Huckleberry is now v0.5.9. Exposed scripts and Mika sensors must be ticked in Settings → Voice assistants → Expose. Mika is mostly breastfed; bottles are breast milk.
- **Rain Bird** (controller at 192.168.68.168, reserved in the Deco). Zones: 1 Municipal Tank Input (fills the 10,000 L tank,
  about 2,000 L/h, measured 2026-11-18), 2 Front Gardens (fynbos and succulents), 3 Front Grass, 4 Back Yard (grass plus tree drippers),
  5 and 6 unused. Since 2026-11-18 the controller has **no programs**: `automation.irrigation_run_zone_schedules` (config PRs #15/#16)
  runs each zone from `input_*.irrigation_<zone>_*` helpers (days, start, minutes, optional second run), with master switch
  `input_boolean.irrigation_ha_schedule`, skipping at 2 mm forecast rain or tank below 15%. If HA is down, nothing waters.
  **Irrigation** dashboard (`irrigation-dashboard`) shows the week and has an edit page per zone. The Tuya water tank sensor
  level now comes from the ESPHome pressure probe `water-tank` (DFRobot KIT0139, 0–5 m, 4–20 mA, installed 2026-11-20):
  `sensor.outside_water_tank_water_level` and `..._water_volume` (litres; about 9,650 L above the probe when full). The old Tuya
  "Water Tenk 1" ultrasonic sensor was removed.
  Since 2026-11-19 irrigation, garden and tank work has moved to Jacques's separate garden and irrigation Claude project
  (handover: "Garden, plants and irrigation handover" Claude doc; builder files copied from `irrigation/` in these project files).
  The weekly re-plan reminders run there now.
- **Ring** camera, **Baby Camera** motion sensor, garage door, ESPHome
  device `eyegas` at 192.168.68.115 (the LPG gas Bluetooth bridge; keep it).
- **Gas (LPG, 19 kg cylinder):** eyeGas meter = Mopeka Pro Check ("Pro Check 8B5E"), read by the built-in Mopeka
  integration; level `sensor.outside_eyegas_bridge_lpg_level` (through an ESP32 Bluetooth proxy, set up 2026-11-10).
  Since 2026-11-22 the gauge, history and alert read only from the ESPHome gas bridge; the separate Bluetooth "Pro Check 8B5E"
  Mopeka entry is unused and Jacques can delete it (Settings → Devices & services → Mopeka).
  Readings fail when the sensor can't see through the cylinder: keep the base clean, sensor centred, cylinder level.
  Raw readings jump around (junk 6%/41%/100% values), so the Gas tab and the alert use `sensor.gas_level_filtered`.
- **Solar:** Sunsynk integration (battery held at 50% overnight for outages, by choice). **House Stats** dashboard
  (`house-stats`, created 2026-11-10): gas gauge and history, Electricity (Sunsynk power flow card in Lite style,
  daily autarky chart), Water tab, appliance power. **Home Energy Plan** dashboard (`home-energy-plan`, 2026-11-18): schematic
  floor plan with live watts per room. Only 5 plugs report power (oven mains, heat mat, plant fan, baby camera plug, Mika baby
  monitor); aircon power sensors read 0 W. Since 2026-11-23 the plan follows Jacques's own pins (architect drawings): Powercalc room
  estimates shown with "~", oven kWh today, chandelier, gas canister and geyser, dishwasher plug, chips that glow when on, an
  "On now" row, and a phone layout (floors stacked).
- **Mika baby monitor** plug (`switch.mika_baby_monitor`, Tuya Local at 192.168.68.150, added 2026-11-18).
- **Mika's Room** (2026-12-10): the Guest Room area was renamed Mika's Room. It holds Mika's aircon, the baby camera, the light,
  the light switch and the baby monitor plug. The device names are now "Mika's Room Light", "Mika's Room Light Switch" and "Mika's Room Aircon".
  Their entity ids are unchanged, so `guest_bedroom` ids still appear in automations. Voice commands also accept "nursery" and "baby room".
  Main Dash has a MIKA'S ROOM section with the light, aircon, "Aircon Light" toggle (turns off the aircon's display light), baby monitor
  and live camera.
  **Camera (since 2026-12-12):** a static Jooan camera (Cam720 app) replaced the Reolink. It's a Generic Camera, `camera.192_168_68_166`
  (RTSP `/live/ch00_0`, IP 192.168.68.166). HA's ONVIF integration fails with ActionNotSupported. The live view uses Advanced Camera Card
  (Marketplace) with digital zoom (pinch or +/- and reset) and a "Listen" button for sound. The camera password lives in a UI helper, not in git.
- **TV Light** (MohuanLED Bluetooth strip, shows as BJ_LED_M): BJ_LED BLE custom integration from the Marketplace
  (2026-11-10). It doesn't report its real state. Only one connection at a time, so close the MohuanLED app.

## 6. Automations (UI-managed, not in git)

All automations point at Tuya Local entities (repointed 2026-10-18).

| Name | Entity | State | Notes |
| --- | --- | --- | --- |
| Wake up call | `automation.wake_up_call` | off | |
| Garage Light Activate | `automation.garage_light_activate` | on | Garage light 05:00–09:00 on weekdays |
| Garage Door Automation Light Swicth | `automation.garage_light_auto` | on | Garage light on for 10 min when the door opens |
| Garage Door Open/Close | `automation.new_automation_2` | on | Switch on opens, switch off closes (no door-state check). Ignores unavailable/unknown (no opening on restarts) and switch changes made by an automation, so the sync below never moves the door. 5-second lockout after each command: wait ~5 s between presses |
| Garage Switch Follows Door | `automation.garage_switch_follows_door` | on | Keeps the garage wall switch (gang 3) in step with the door. Re-checks on door change, HA start, switch or door coming back online, and every 2 minutes; only acts when they disagree and the switch wasn't pressed in the last 90 s (updated 2026-11-08) |
| Water Tank Notification | `automation.water_tank_notification_2` | on | Safety net on the ESPHome probe: alerts if the tank is below 10% for 10 min, or the probe reports a fault for 15 min (2026-11-20) |
| Grow Lights Timer | `automation.grow_lights_timer` | on | Drives `switch.plant_fan_1` (Grow Domes) |
| Great Room bulbs auto power cycle | `automation.great_room_bulbs_auto_power_cycle` | off | Turned off 2026-11-16; see below |
| Main Bedroom bulbs auto power cycle | `automation.main_bedroom_bulbs_auto_power_cycle` | off | Turned off 2026-11-16; see below |
| Guest Bedroom bulb auto power cycle | `automation.guest_bedroom_bulb_auto_power_cycle` | off | Turned off 2026-11-16; see below |
| Tania's Office bulb auto power cycle | `automation.tania_s_office_bulb_auto_power_cycle` | off | Turned off 2026-11-16; see below |
| Bulbs: reconnect when their wall switch turns on | `automation.great_room_bulbs_reconnect_when_switch_turns_on` | on | When Great Room gang 1, Main Bedroom or Guest Bedroom switch turns on, reloads the Tuya Local entry of any of its bulbs still unavailable at 5, 20 and 45 s. Never touches power (added 2026-11-16) |
| Wall switches act as buttons (keep bulbs powered) | `automation.great_room_switch_acts_as_a_button_keep_bulbs_powered` | on | When one of those three switches turns off, turns it straight back on and toggles its bulbs: if any were on, saves them in `scene.last_on_<switch>` and turns all off; if all were off, restores that scene (if none is saved, e.g. after a restart, it uses `scene.great_room_default`). Bulbs blink briefly on each press because the relay cuts power for a moment. Disable to get the old behaviour (added 2026-11-16) |
| Tania's office switch acts as a button (keep bulb powered) | `automation.tania_s_office_switch_acts_as_a_button_keep_bulb_powered` | on | Config package; toggles Tania Office Light LB 1 at once on each press (added 2026-11-18) |
| Light switches: seed remembered state with room defaults | `automation.light_switches_seed_remembered_state_with_room_defaults` | on | Config package; after a restart, fills `scene.last_on_*` with room defaults |
| Daily Home Assistant restart (2 AM) | `automation.daily_home_assistant_restart_2_am` | on | The only planned HA restart, 02:00 daily (2026-12-17) |
| Restart guard: reconnect devices after a restart | `automation.restart_guard_reconnect_devices_after_a_restart` | on | Reloads Tuya Local entries still unconnected 3 and 8 min after HA starts, then leaves a notification (`restart_guard`) listing any still offline at 10 min (2026-12-17) |
| Alfred health alerts (7) | `automation.alfred_tell_jacques_about_a_new_fault`, `alfred_phone_buttons_for_faults`, `alfred_morning_fault_digest`, `alfred_clear_fixed_faults_from_the_phone`, `alfred_clear_snoozed_faults_at_midnight`, `alfred_clear_off_on_purpose_when_a_device_is_back`, `alfred_faults_that_waited_while_you_were_away` | on | Config package `alfred_health.yaml` (PR #34, section 2) |
| Git pull: restart if stopped | `automation.git_pull_restart_if_stopped` | on | Starts the Git pull add-on again when it has been stopped 15 min (it exits when GitHub is unreachable; it was stopped 20 Nov 11:20 to 21 Nov 05:37). Also checks every 30 min (added 2026-11-21) |
| Wi-Fi health: log Tuya dropouts | `automation.wi_fi_health_log_tuya_dropouts` | on | Logbook entry for every Tuya drop; feeds the "Tuya devices offline" sensor (added 2026-12-04) |
| Wi-Fi health: wall switch stuck offline | `automation.wi_fi_health_wall_switch_stuck_offline` | on | Phone alert when a wall switch is offline 5 min (also checked 5 min after an HA restart); clears itself on reconnect (2026-12-04) |
| Wi-Fi health: resync bulbs after a dropout | `automation.wi_fi_health_resync_bulbs_after_a_dropout` | on | Great Room and Main Bedroom bulbs that missed a command are set to match the room when they reconnect (2026-12-04) |
| Irrigation: run zone schedules | `automation.irrigation_run_zone_schedules` | on | Config package; runs the Rain Bird zones (section 5) |
| Irrigation: extra Sunday lawn cycle (temporary, 03/01/2027) | `automation.irrigation_extra_sunday_lawn_cycle_temporary_03_01_2027` | on | UI automation from the garden project; temporary, can be deleted after 2027-01-03 (the Christmas one is gone) |
| Update available - ask to install | `automation.update_available_ask_to_install` | on | Phone notification with Install / Not now; backs up first |
| Water Tank: store reading from probe | `automation.water_tank_store_reading_after_measuring_window` | on | Every 10 min copies the probe level (`sensor.outside_water_tank_water_level`) into `input_number.water_tank_level`; at 05:30, 07:30, 19:30 and 22:30 also fires `water_tank_level_stored` (drives the low-level alert and the water balance). Skips while the probe reports a fault (2026-11-20) |
| Water Tank: low level alert with fill option | `automation.water_tank_low_level_alert_with_fill_option` | on | After each stored reading below 20%, asks on the JDK phone to fill; Yes runs Rain Bird "Municipal Tank Input" for 30 min |
| Jacques onthou: huis toe vir rugby | `automation.jacques_onthou_huis_toe_vir_rugby` | on | One-off reminder made by Alfred: 12:30 on 2026-11-07, phone notification if Jacques isn't home (rugby). Expired; safe to delete |

**Bulb auto power cycle (all four off since 2026-11-16, replaced by the two automations above):** when the room's wall switch turns on, watch its bulbs for up to 5 minutes and stop as
soon as all connect. Only if a bulb is still unavailable after 5 minutes **and the switch stayed on the whole
time** does it notify the JDK phone and power-cycle the switch once (10 s off), then wait 10 minutes. It never
turns on a switch the user turned off (reworked 2026-10-20 after it toggled lights needlessly with a 2-minute check). The Great Room switch feeds 23 bulbs,
including the kitchen pendants. Added after a second outage on 2026-10-18 (~10:15) where bulbs refused
connections (error 901) with no IP change until their power was cycled. Avoid using the Smart Life app on the
home Wi-Fi, which can lock bulbs out of local connections.

**Updates:** Home Assistant does not auto-install Core/OS updates; the notification above asks first.

Scripts: `script.living_room_tv_type_text`, `script.bedroom_tv_type_text` (send text to the TVs); `script.netflix_living_room`,
`script.dstv_stream_living_room`, `script.dstv_sport_living_room` (open those apps on the living room TV, seen 2026-11-07);
`script.dstv_supersport_grandstand_living_room`, `..._cricket_...`, `..._rugby_...` (open those SuperSport channels, seen 2026-11-14);
19 `script.mika_*` Huckleberry voice-logging scripts (section 5).

Added 2026-11-10: **Gas low alert** (`automation.gas_low_alert`, notifies Jacques and Tania when the filtered level stays at
10% or less for 30 minutes, with kg left; changed 2026-11-12 after a false alert)
and **TV Light follows Living Room TV** (`automation.tv_light_follows_living_room_tv`, on/off with the TV, ignores drop-outs).

## 7. Open items

- Config PR #35 (garden project, opened 2026-12-29): irrigation skips a zone when rain of the last 48 hours plus today's forecast reaches 2 mm
  (adds Open-Meteo rain history, `sensor.irrigation_rain_fallen`). Waiting on Jacques to review and merge.
- Gas: double echoes (about 650 mm instead of 325 mm) still happen; config PR #12 (merged 2026-11-17) halves impossible distances,
  so the gauge reads correctly (69%, about 13.1 kg on 2026-11-17; battery 94%). Optional: re-seat the sensor dead centre on a clean spot.
- Gas sensor silent since 2026-11-20: its CR2032 went flat in 6 days (fitted 2026-11-14; the cell before also dropped fast), so
  something drains it. The bridge is fine. Jacques to check for moisture or corrosion inside, fit a name-brand cell and remount dead
  centre; then watch the battery for a day or two. If it falls more than a few percent a day, it's a warranty claim with eyeGas.
- Delete the dead helper `light.kitchen_grow_domes_socket_1` (no longer used).
- TVs can't be turned on from HA (see section 5).
- Garage switch: back online (seen 2026-11-08). On 2026-11-08 a press did nothing because the switch was on while the door was shut;
  the 2-minute re-sync above should stop that. Confirm the next press works (user).
- Alfred app: waiting on the user to create the Azure Speech key and try the Willem and offline voices (2026-11-05).
- Kitchen DL1: no bulb fitted; entity disabled until one is (see section 2).
- Wi-Fi drop-outs: on 2026-11-21 and 2026-11-22 (17:52) many Tuya devices (wall switches, bulbs, Ginny) dropped at once. Both drops
  came right after Home Assistant restarted itself following a config merge (Git pull restarts HA). Bulbs come back after power
  returns, but the wall switches, Ginny and similar devices lock up and need a power cycle. All switches and bulbs were back on
  2026-11-22 20:39. Since 2026-12-17 HA restarts only at 2 AM (restart rule, section 2).
  Another house-wide blip at about 23:11 on 2026-12-03 (all Tuya devices unreachable for about a minute; Great Room bulbs missed
  the off command; Living Room DL 2 stayed offline). Check the Deco logs for a reboot or channel change at that time.
  2026-12-04 diagnosis: each Great Room gang 1 press cuts power to 22 bulbs until HA turns the switch back on, so they all rejoin
  Wi-Fi at once (likely cause of the storms and delinking); the wall switches' own Wi-Fi also freezes (Great Room switch 11:40 on
  2026-12-04). Waiting on Jacques: electrician to wire the bulbs to a permanent live (needs a neutral at the switch), wired Deco
  backhaul, reserve HA's address 192.168.68.148, Deco model (its app has no channel setting). Alfred's Wi-Fi report (0.19.x, section 2) reads the Deco directly now. Wi-Fi health automations added (section 6).
  Jacques closed that thread on 2026-12-11 with these still open. Same day at 18:30 the **Main Bedroom wall switch's Wi-Fi froze**
  (offline in Smart Life too). A press at 20:49 cut power to DL 1–5, and HA couldn't turn it back on. Fix: press the switch once
  (its button works without Wi-Fi) or turn that breaker off for 10 s. It froze again at 22:47 on 2026-12-16 and was back online by 03:36 on 2026-12-18.
  2027-01-01 ("Find why Wi-Fi keeps dropping" thread): the Deco app rates the **Garage Deco's** link Weak. It joins the Living Room Deco
  wirelessly on both bands, no cable, and carries 13 devices (Rain Bird, water tank, garage door, EyeGas, Downstairs switch).
  Fast Roaming and Beamforming are off. The Deco web page has no channel or Wi-Fi settings; those are only in the app (Jacques
  uses a manager login there, so it doesn't clash with HA's owner login). Fix: a network cable between the two Decos, or move the
  Garage Deco closer. An app interference scan was offered and is waiting on Jacques.
- Still offline on 2026-11-22: Ginny (re-dock or power cycle), baby camera and its Camera On/Off plug, Ring (may need signing in again),
  Tuya cloud devices (blinds motor, two cloud bulbs, temperature/humidity sensor; Tuya cloud failing, probably error 1108 below).
- Braai Room DL 2 was deleted by accident with Water Tenk 1 on 2026-11-22 and re-added with its old name and group. Braai Room DL 1 has no bulb.
- Water tank probe is live (2026-11-20, config PR #17); per-zone flow rates re-measured with it (config PRs #20/#21, 2026-11-22).
  The ESPHome `eyegas` entry is the LPG gas bridge: do not delete it.
- Chandelier (Great Room, 6 bulbs): on 2026-12-01 four bulbs stayed dark even at 100% while all six reported on and online.
  Likely failed LEDs or entities linked to bulbs in another fitting. Jacques closed the thread on 2026-12-08 without a fix; raise it again if it recurs.
- DHCP reservations for the bulbs and switches (plus the Mika baby monitor plug at .150): list at `tuya-local/dhcp-reservations.md` in the project files, for Jacques to add in the Deco app.
  The Tuya IoT Core free plan needs renewing every few months (error 28841002 means expired; renewed 2026-11-10). Since about
  2026-11-21 the watchdog's re-pairing fails with error 1108 ("uri path invalid"): renew or check the IoT project.
- Alfred app PR #17 ("look" tool: TV screenshots and camera snapshots) ready to merge; seeing the TV needs the
  Android Debug Bridge integration set up on the living room TV (user step).
- Garage door was seen reporting "open, 100%" while shut on 2026-10-26; if the switch light drifts from the door again, check the door's reported position.
- Bulbs: root cause is wall switches cutting power to smart bulbs. On 2026-11-16 Jacques chose switches-as-buttons for Great Room
  gang 1, Main Bedroom and Guest Bedroom (automations above); power cycling is off. Confirm it behaves well in daily use
  (Tania's Office got the same on 2026-11-18). Alfred app PR #25 (Alfred diagnoses offline bulbs instead of power cycling) is merged (seen 2026-11-22).
  The four power-cycle automations are off, not deleted; delete them if Jacques agrees.
- Main Bedroom wall switch backlight flashed at 23:35 on 2026-11-25/26 although the backlight is set off (locally and in Smart Life).
  HA and Alfred didn't touch it; likely the switch's firmware flashing while it reconnects. Jacques can check for a firmware update
  in Smart Life; note the times if it recurs so a pattern (Wi-Fi drops, router updates) can be checked.
- Remotes: DStv Sport button doesn't open DStv (needs the DStv app ID) and the Keyboard doesn't type yet;
  that thread was closed on 2026-11-08 (DStv Sport now has its own script). Optional restyle of both remotes offered.
- Load Shedding: area "Malmesbury (12)" has a legacy v2 ID and is skipped until re-added.
- `configuration.yaml` still references `samsungtv_tizen` (not installed) with placeholder host/MAC.
- NAS password moved to `secrets.yaml` (config PR #2), but it is still in git history: change the NAS password.
- Ring camera FFmpeg timeout / push client "Incorrect padding" errors.
- Tuya Cloud devices (blinds motor, two cloud bulbs, Camera On/Off) offline since 2026-12-20 12:39.
- Alfred Phone notifications option still empty (set it to `notify.mobile_app_sm_s908e` in Alfred's options if wanted).
- Comfee study aircon not cooling (EL 0C, installer call-out); Samsung aircon IPs to reserve; Git pull auto_restart to switch off.
- Main Bedroom (2026-12-07): after an HA restart at about 18:26 only DL 5 came back on; a switch press then saved that half-on room as
  "last on". Resolved 2026-12-10 with the Night / Day mode toggle (config PR #30, tested). Since then the wall switch also
  ignores a second "off" within 1 second (switch bounce), and a newer press cancels an earlier one that's still running. A bounce had
  left only DL 1 on on 2026-12-10.
- Xiaomi air fryer (2026-12-04): Marketplace "Xiaomi Air Fryer" v2.1.4 installed; QR sign-in failed, so waiting on Jacques to run
  the Xiaomi cloud token extractor and send the fryer's IP and token (token goes in credentials.md only). Thread closed by Jacques
  2026-12-11 without a token; pick it up again if he sends one.
- GitHub token for Git pull expires about **2027-10-17** (1-year fine-grained PAT, Contents read/write,
  only `home-assistant-config`). Renew before then and paste the new one into the Git pull password field.
  Regenerated on 2026-10-17 after it appeared in a screenshot.
- Alfred: no GitHub release yet (HACS shows a commit id); no `main` branch.

## 8. Change log

- 2027-01-02: Alfred 0.21.0 (PR #44: read Deco settings, reboot a Deco; installed, loads at 2 AM); Wi-Fi drops traced to the Garage Deco's weak wireless link.
- 2027-01-01: Study aircon ESP32 board found faulty (radio can't transmit); replacement or swap pending.
- 2026-12-30: Config PR #35 (irrigation counts fallen rain) open; Christmas irrigation automation removed, temporary Sunday lawn cycle (until 2027-01-03) added.
- 2026-12-22: Great Room switch back on (03:25), bulbs back; garden project's temporary Christmas irrigation automation listed; heatwave one removed.
- 2026-12-21: Alfred health checks (config PR #34) and Alfred 0.20.0 (PR #43, installed, loads at 2 AM); Great Room switch off with its bulbs unpowered.
- 2026-12-18: Restart rule (only the 2 AM daily restart) with Restart guard automation; wall-switch retries now stop after a manual change; SmartThings deleted; Main Bedroom switch back online.
- 2026-12-17: Samsung aircons moved from SmartThings (paid-only since 2026-12-15) to LocalThings; soundbar not possible; HA 2026.12.2; Comfee study aircon installed, not cooling (EL 0C).
- 2026-12-12: Alfred 0.19.0–0.19.4 (Deco Wi-Fi report, 2026-12-05) added to the doc; it had been missed.
- 2026-12-12: Mika's Room camera replaced by a Jooan camera (Cam720 app): Generic Camera `camera.192_168_68_166` (RTSP `/live/ch00_0`, IP 192.168.68.166). HA ONVIF setup fails (ActionNotSupported), so pan/tilt is direct SOAP to `:8899/onvif/ptz_service` in `packages/mika_camera_ptz.yaml` (`script.mika_camera_nudge`; profile token and camera password live in UI helpers, not in git). Zoom is digital (Advanced Camera Card).
- 2026-12-12: Main Bedroom wall switch Wi-Fi froze on 2026-12-11 (bulbs unpowered; press the switch or cycle the breaker); Wi-Fi drops and air fryer threads closed by Jacques (items stay open).
- 2026-12-11: Config PR #30 merged (Main Bedroom Night / Day mode on Main Dash); wall switch bounce fix; Guest Room renamed Mika's Room with its own Main Dash section, Aircon Light toggle and camera page.
- 2026-12-10: HA now 2026.12.1; temporary heatwave lawn-run automation (garden project) listed.
- 2026-12-09: Main Bedroom Night / Day mode (config PR #30 open); Study Aircon ESPHome config and setup guide; chandelier thread closed.
- 2026-12-08: Main Bedroom half-on after a restart (fix proposed).
- 2026-12-05: Wi-Fi health automations (alerts, bulb resync, drop log) and drop-out diagnosis; Xiaomi Air Fryer integration installed (setup pending).
- 2026-12-04: Wi-Fi blip on 2026-12-03 23:11 noted under Wi-Fi drop-outs.
- 2026-12-02: Config PRs #23 (irrigation logger fix) and #28 (garden reminders) merged; chandelier bulbs dark (open); ESP32 aircon parts ordered.
- 2026-12-01: Garden reminders (`packages/irrigation_reminders.yaml`): Sunday 17:30 phone reminder to pick the week's irrigation plan, repeating until set (`input_button.irrigation_confirm_week_plan` / "Keep current plan"); lawn fertilise reminder 6 weeks after `input_datetime.lawn_last_fertilised`, repeating every 3 days until logged.
- 2026-12-01: Home Energy Plan thread closed by Jacques (open item removed).
- 2026-11-28: Comfee aircon: 9000 BTU unit chosen for the JDK study; ESP32 parts list given.
- 2026-11-27: Main Bedroom switch backlight flash looked into (switch firmware, not HA).
- 2026-11-25: Gas sensor found silent since 2026-11-20 (battery drained in 6 days; check at the tank, possible warranty claim).
- 2026-11-24: Config PRs #24 (Powercalc room estimates) and #25 (oven kWh) merged; Home Energy Plan reworked ("On now", glowing chips, phone layout); config PR #23 open.
- 2026-11-23: Alfred 0.18.2 (PR #36); Wi-Fi drop-outs traced to HA restarts after merges (3 AM restart proposed); downstairs switches back; Water Tenk 1 removed, Braai Room DL 2 re-added; gas reads from the ESPHome bridge only; Comfee aircon ESP32 plan.
- 2026-11-22: Irrigation run logger (`packages/irrigation_runs.yaml`, config PR #20): each valve run's litres measured from the tank probe, 15 min after the valve closes. Measured per 10-min run: Front Gardens ~525 L, Back Yard ~490 L, Front Grass ~420 L, tank fill ~380 L in. Water stats use the measured flow rates (PR #21, Front Grass 38 L/min).
- 2026-11-22: "Git pull: restart if stopped" automation; Downstairs Light Switch 3 diagnosis (likely the downstairs Deco); Tuya re-pairing error 1108.
- 2026-11-21: Water tank moved from the Tuya ultrasonic sensor ("Water Tenk 1", removed) to the ESPHome pressure probe `water-tank` (config PR #17, merged 2026-11-20). Tank automations, House Stats water cards and the water balance use it; the balance uses probe litres instead of 91.4 L per 1%.
- 2026-11-20: Irrigation work moved to a separate garden and irrigation project (reminders there).
- 2026-11-19: Irrigation moved into HA (config PRs #15/#16, Irrigation dashboard, controller programs deleted); light switch package (PRs #13/#14: bedroom defaults, Tania's office as a button); Alfred 0.18.1 (PR #33); Mika baby monitor plug; Home Energy Plan dashboard.
- 2026-11-18: Config PR #12 merged (gas double-echo fix, gauge correct); Kitchen DL1 socket empty and entity disabled; `scene.great_room_default` fallback for the switch buttons; switch drop-outs raised as a problem.
- 2026-11-17: Alfred 0.18.0 (PR #32, `add_tuya_local_device`); wall switches act as buttons and bulbs reconnect after 5 s (power-cycle automations off); Kitchen DL1 replacement pending; gas battery replaced, double-echo fix in config PR #12; Downstairs Light Switch 3 offline; DHCP reservation list.
- 2026-11-16: Alfred 0.17.0 (PR #31, `alfred.tv` TV control with fresh screenshots); Alfred app PR #20 merged.
- 2026-11-15: Gas bridge back online, sensor battery at 7%; separate Alfred voice app hand-over doc noted.
- 2026-11-14: Three DStv SuperSport channel scripts (Grandstand, Cricket, Rugby) for the living room TV.
- 2026-11-13: Filtered gas level sensor (config PR #11) and 30-minute hold on the gas alert; gas bridge offline and low sensor battery added to open items.
- 2026-11-12: Alfred 0.16.0 (PR #29, watchdog re-pairs bulbs itself, taught switch feeds) installed; Smart Life and re-pairing notes moved into section 2; app PR #20.
- 2026-11-10: Gas level via Mopeka/ESP32 proxy and Gas low alert; House Stats dashboard (solar, water, gas) with config packages `water_stats` and `solar_stats` (PRs #7–#9); TV Light (MohuanLED, BJ_LED) following the TV; Alfred 0.15.0 (dashboards, Marketplace, re-pairing, Bluetooth); Mika voice logging confirmed.
- 2026-11-09: Garage Switch Follows Door now re-syncs every 2 min and on reconnect; garage switch back online; bulb and remote threads closed.
- 2026-11-08: New one-off automation "Jacques onthou: huis toe vir rugby" (7 Nov reminder, now expired) noted.
- 2026-11-07: Alfred 0.12.2 (Smart Life settings tools, watchdog fixes); re-pairing PR #25 and app look tool open; living room TV app scripts; Main Bedroom bulbs fixed (removed from open items); standing rules added.
- 2026-11-06 (later): Alfred 0.12.0 (PR #22) adds a **watchdog**: every 5 min, entities unavailable 10+ min get their integration reloaded (back-off 10m→6h, max 5 per check); Tuya Local devices that don't announce (no power) are skipped; it learns which wall switch powers which bulb and ignores bulbs while their switch is off; notifies after 3 failed tries; stops reloading integrations reloads never fix. Tools: get_watchdog_status, set_watchdog_ignore, set_watchdog_feed. TVs/phones ignored by default. Data in `.storage/alfred.watchdog`.
- 2026-11-06: Main Bedroom DL 1–5 were unavailable since the HA 2026.11.0 update (bulbs refused the saved local key, tinytuya 914). Alfred 0.11.0/0.11.1 (PRs #20, #21) now copies fresh local keys from the Tuya cloud integration into Tuya Local automatically (5-min check) and via `update_tuya_local_device refresh_local_key`. Bedroom bulbs fixed. All Tuya IPs are reserved in the Deco (confirmed by Jacques).
- 2026-11-06: HA 2026.11.0; standalone Alfred app (`JacDK777/Alfred_App`, updater, voices) documented; Main Bedroom bulbs offline added to open items.
- 2026-11-04: Voice logging for medication, temperature, growth and pumping (4 new Mika scripts; Alfred PR #17 for medication/temperature), plus bath and tummy time timers (Alfred PR #18); Alfred 0.10.1 installed (PR #19 fixed device-registry deprecation warnings). Alfred can now restart HA itself via call_action.
- 2026-11-04: Mika voice scripts confirmed exposed to Assist; open item narrowed to sensors and a test log.
- 2026-10-31: Two new water tank automations (stored readings in quiet windows; low-level alert with a 30-minute municipal fill option).
- 2026-10-27: Alfred 0.8.0 (scenes, delete, call_action) and butler icon; garage wall switch offline; standalone Alfred app planned.
- 2026-10-26: Garage fixed after the door closed itself again: switch on opens, off closes, automation-made switch changes are ignored, 5-second lockout, and Switch Follows Door is back on (confirmed working); Mika breastfeeding voice scripts added, bottles are breast milk.
- 2026-10-25: Huckleberry integration (v0.5.5), Mika dashboard and six Mika voice-logging scripts for Alfred added.
- 2026-10-23: Garage Door Open/Close fixed (it sent open then close, so the door stopped partway after the move to Tuya Local).
- 2026-10-21: Bulb power cycle automations reworked (5-minute watch, never re-enable a switch turned off); bulb root-cause options added; scripts listed.
- 2026-10-19: Alfred 0.7.0 (HACS and dashboard resource tools); Universal Remote Card 4.12.1 with live keyboard; Android TV Remote for both TVs; open remote issues and load-shedding area noted.
- 2026-10-18 (11:15): Ginny and all automations on Tuya Local; Tuya cloud mostly disabled; garage switch follows door; 4 bulb auto-power-cycle automations; update-available notification.
- 2026-10-18 (later): Alfred 0.6.0 (dashboard, rename and Tuya Local tools, auto IP follow); Main Dash fully on Tuya Local; 28 bulbs reconnected after IP changes; Tania office names.
- 2026-10-18: Rain Bird IP and fix, TV power-on cause, Grow Lights Timer failing on Tuya cloud, network/remote-access details, GitHub token regenerated.
- 2026-10-17: Hand-over doc created. Credentials collected; NAS mount command moved to secrets.yaml (config PR #2). Garage door no longer opens on HA/Tuya restarts.
