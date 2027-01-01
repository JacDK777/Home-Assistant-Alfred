<p align="center"><img src="assets/alfred-icon.svg" alt="Alfred" width="160"></p>

# Alfred

A Claude-powered butler for Home Assistant. Alfred is a **conversation agent** that plugs into
Assist, so the same agent answers you whether you type in the Assist dialog, talk to a voice
satellite (Home Assistant Voice PE, ESPHome, Wyoming), or use the companion app.

- **Answers questions about your home:** "Is the back door locked?", "How warm is the nursery?",
  "Which lights are still on downstairs?"
- **Controls your devices:** "Turn off everything in the kitchen", "Set the heating to 20 degrees",
  "Start the robot vacuum".
- **Built for voice:** short, plain spoken replies with no markdown. Responses stream to
  text-to-speech as they are generated so Alfred starts talking sooner. Alfred only ends with a
  question when it needs an answer, because a question keeps the microphone open.
- **Optional web search** for general questions such as news or opening hours.
- **Any language** that your speech-to-text and text-to-speech engines support.

Alfred uses Home Assistant's built-in Assist API for device access, so it can only see and control
the entities you have **exposed to Assist**.

## Requirements

- Home Assistant 2025.8 or newer (tested against 2026.2 and 2026.10)
- An Anthropic API key from <https://platform.claude.com/settings/keys>

## Installation

### HACS (recommended)

1. In HACS, open the menu → **Custom repositories**.
2. Add `https://github.com/jacdk777/home-assistant-alfred` with the category **Integration**.
3. Install **Alfred**, then restart Home Assistant.

### Manual

Copy `custom_components/alfred` into your Home Assistant `config/custom_components/` folder and
restart.

## Setup

1. **Settings → Devices & services → Add integration → Alfred**, then paste your API key.
2. **Settings → Voice assistants → Add assistant** (or edit an existing one):
   - **Conversation agent:** Alfred
   - **Speech-to-text:** for example Home Assistant Cloud, Whisper, or Speech-to-Phrase
   - **Text-to-speech:** for example Home Assistant Cloud or Piper
   - Optional: turn on **Prefer handling commands locally** so simple commands like "turn on the
     lights" run instantly on Home Assistant's built-in agent and only everything else goes to
     Alfred.
3. **Settings → Voice assistants → Expose** and pick the entities Alfred may see and control.
4. Make it your preferred assistant, or assign it to a voice satellite.

## Options

Open **Settings → Devices & services → Alfred → Configure**:

| Option | Default | What it does |
| --- | --- | --- |
| Instructions | Butler persona | Alfred's personality and rules. Supports templates, e.g. `{{ states('sensor.outdoor_temperature') }}`. |
| Control Home Assistant | Assist | Which Home Assistant LLM APIs Alfred may use. Clear it for a chat-only assistant. |
| Model | `claude-haiku-5-5` | Haiku is the fastest and cheapest, and handles everyday home control well. Switch to `claude-sonnet-5-5` or `claude-opus-5-5` for more complex reasoning. |
| Effort | Low | How hard Claude thinks before replying. Low keeps voice responses snappy; raise it for complex requests. |
| Maximum response tokens | 16000 | Upper bound on a single reply. |
| Allow web search | Off | Lets Alfred search the web. Each search is billed by Anthropic. |

For Opus 5.5, Sonnet 5.5 and Fable 5.1 (not Haiku), Alfred turns on Anthropic's server-side
`fallbacks: "default"` setting. If a request is declined by a safety classifier, the API retries it
on Anthropic's recommended fallback model instead of failing. If the request is still declined,
Alfred replies with a short apology.

## Admin tools

Alfred can also help look after Home Assistant itself. In **Configure → Control Home
Assistant**, also select **Alfred admin**. Alfred can then:

- read recent warnings and errors from the log ("Are there any errors in the log?")
- list, read, create, edit and delete automations, scripts and scenes that were made
  in the UI ("Make the porch light turn on at sunset", "Make a movie night scene with
  the great room lights dimmed")
- run any Home Assistant action that the everyday Assist tools can't, such as setting
  a helper, playing media or fetching a weather forecast. Alfred asks first before
  anything risky, like locks, the garage door or a restart.
- create, rename and delete dashboards, change their icon and sidebar settings, and
  read and edit their views and cards, just like Settings > Dashboards ("Make a House
  Stats dashboard with the gas level", "Put the kitchen lights on the Main Dash"). The
  version before each change is kept, so Alfred can undo it.
- look up entities with the integration and device they come from ("Which entities
  come from Tuya Local?")
- rename entities and devices without changing their entity ids, so automations and
  dashboards keep working ("Call switch 2 of Tania's office switch Tania's Office
  Bathroom Light")
- install and update dashboard cards and integrations from the Marketplace (Home
  Assistant 2026.11 and newer; HACS on older versions), and clean up old dashboard
  resources that make a custom card show a configuration error ("Update the remote card").
  This downloads code from GitHub, so Alfred names the repository and version and waits
  for your yes first. Integrations need a restart afterwards. The Marketplace's
  community-code warning has to be accepted once in Settings > Marketplace. Alfred can
  also add a repository that isn't in the Marketplace's default list (a "custom
  repository"), again only after your yes.
- list the Bluetooth devices Home Assistant hears through its adapters and ESPHome
  Bluetooth proxies, with signal strength and any integration waiting to be set up for
  them ("Can Home Assistant see my Bluetooth LED strip?")
- check which Tuya Local devices can't connect, compare the IP address saved for each
  one with the address it announces on your network, and update the IP address or
  protocol version ("Why are my Tuya Local bulbs unavailable?")
- add a device from your Smart Life account to Tuya Local, optionally in place of a
  dead one so the new device keeps the old one's entity IDs, names and area ("I
  replaced Kitchen DL 1, add the new bulb in its place")
- diagnose Wi-Fi drop-outs on a TP-Link Deco mesh ("Why did the Wi-Fi drop last
  night?"). This needs the [TP-Link Deco](https://github.com/amosyuen/ha-tplink-deco)
  integration from the Marketplace, signed in with the Deco **owner** account (give the
  Deco app a separate manager account, because the owner login logs the app out).
- read the Deco's own settings (backhaul, Wi-Fi networks, channels, firmware, as far
  as the firmware allows; read only, passwords hidden) and reboot one Deco after you
  confirm ("Restart the Garage Deco")
  Alfred then sees each Deco's status, backhaul and signal, groups devices that dropped
  off together, tells real drops apart from Home Assistant restarting, and reads the
  relevant lines of the Deco's own system log. The log copy is deleted after reading.
  Devices the Deco only knows as lwip0 or wlan0 (Tuya devices) are named after the
  Tuya Local device at the same IP address, unless you renamed them yourself.
- report bugs in Alfred as GitHub issues, with Alfred's recent log entries attached,
  if you add a GitHub token in the options. Use a fine-grained token limited to this
  repository with **Issues: read and write**. Issues are public.

These tools only work for Home Assistant **administrators**. Requests from other users,
or from voice satellites and automations that are not tied to a signed-in user, get no
admin tools. Alfred is told to describe every change and wait for your yes before
saving or deleting it, and Home Assistant validates each automation, script and scene
before it is written.

### Tuya Local devices that change IP address

Tuya Local connects to each device at a fixed IP address, so a device that gets a new
address from the router (for example after a power cut) stays unavailable. Every five
minutes, if any Tuya Local device is disconnected, Alfred listens for the devices
announcing themselves on your network and points each disconnected one at the address
it now announces. Each change is written to the Home Assistant log. This runs whether or
not the admin tools are selected. Reserving each device's address in your router stops
the addresses changing in the first place.

## Huckleberry medication, temperature and activity timers

The [Huckleberry](https://github.com/Woyken/huckleberry-homeassistant) integration logs sleep,
feeds, nappies, growth, pumping, finished activities and solids, but has no action for medicine,
temperature or live activity timers. When it is set up, Alfred adds these actions, which use its
signed-in connection:

| Action | What it does |
| --- | --- |
| `alfred.huckleberry_log_medication` | Logs a dose of a medicine saved in Huckleberry (`medication`, optional `amount` and `units`: ml, oz, tsp or drops; `minutes_ago`; `notes`). Names are matched loosely, so "vitamin d" finds "Vitamin D drops". An unknown medicine is refused with the list of known ones, unless `add_new: true`. |
| `alfred.huckleberry_list_medications` | Returns the medicines saved in Huckleberry with their usual dose. |
| `alfred.huckleberry_log_temperature` | Logs a body temperature (`temperature`, `units` C or F, `minutes_ago`, `notes`). |
| `alfred.huckleberry_activity_timer` | Starts, pauses, resumes, stops (saves) or cancels a live timer for an activity such as `bath` or `tummyTime`, like the timers in the Huckleberry app. Only one activity timer runs at a time; starting another is refused until the first is stopped. |

`device_id` is the child's Huckleberry device and can be left out when there is only one child.
To use them by voice, wrap them in a script, expose the script to Assist and describe its
fields so Alfred knows what to ask for.

## See and drive an Android TV

`alfred.tv` lets an assistant (the Alfred phone app) use a TV the way a person with the
remote does: it presses keys, types, or opens an app or link, waits for the screen to
settle, then returns a **fresh** screenshot (a 1280-wide JPEG, base64) and the text on
screen with the item that has focus. Home Assistant's own TV screenshot is only renewed
every few minutes, so this is what lets Alfred check each step before the next one.

It needs Home Assistant's **Android Debug Bridge** integration for the TV and reuses its
connection. Call it with `return_response`:

```yaml
action: alfred.tv
data:
  entity_id: media_player.living_room_android_tv_192_168_68_173
  keys: ["down*2", "select"]   # or: text, open (com.netflix.ninja or a link), wait
```

The answer has `awake`, `app`, `focused`, `on_screen` (text with its position) and
`picture`. The screen text comes from `uiautomator dump`, which some apps and playing
videos don't give; the picture still comes back then.

It also needs the TV's address to stay right. When the TV moves (from its cable to
Wi-Fi, or gets a new address from the router), Alfred's watchdog points the Android
Debug Bridge entry at the address the TV's **Android TV Remote** entry in the same area
now uses, and reloads it. A fixed address for the TV in the router avoids the move.

## Cost

Alfred uses prompt caching. Your exposed-device list, the tool definitions and the conversation so
far are cached for 5 minutes, and Anthropic bills cached input at about a tenth of the normal price.
Commands and state questions take two calls to Claude (choose the tool, then reply), and the second
call reads almost everything from cache.

With the default Haiku 5.5 model, a home with about 50 exposed entities costs roughly a tenth of a
cent per request, so 20 requests a day comes to well under $1 a month. Sonnet 5.5 costs about 20
times as much and Opus 5.5 about 40 times as much. Exposing fewer entities and turning on **Prefer
handling commands locally** lowers the cost further.

To see real token usage, enable debug logging for `custom_components.alfred`. Each call then logs
its input, cache-read, cache-write and output tokens.

## Using Alfred from automations

```yaml
action: conversation.process
data:
  agent_id: conversation.alfred
  text: "Give me a one sentence summary of the house before I leave."
response_variable: alfred
```

Then speak the reply with `{{ alfred.response.speech.plain.speech }}` on a media player via
`tts.speak`.

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest
```

The tests use `pytest-homeassistant-custom-component` and mock the Anthropic API, so they need no
API key.
