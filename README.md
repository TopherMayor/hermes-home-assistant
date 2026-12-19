# Hermes Assistant for Home Assistant

[![CI](https://github.com/TopherMayor/hermes-home-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/TopherMayor/hermes-home-assistant/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

Talk to your own [Hermes Agent](https://github.com/NousResearch/hermes-agent) from Home Assistant. This integration adds Hermes as an **Assist / Voice PE** conversation agent, plus health sensors, run events, buttons and automation services.

It works with any model Hermes can use, **including local ones such as Ollama**. You do not need a paid Nous account.

New here? Go to the [quick start](#quick-start).

---

## Contents

- [Quick start](#quick-start)
- [Features](#features)
- [Architecture](#architecture)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [Platforms](#platforms)
- [Services](#services)
- [Events](#events)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing)
- [Changelog](./CHANGELOG.md)

---

## Quick start

**1. Turn on the Hermes API server.** On the machine that runs Hermes, add this to `~/.hermes/.env`:

```bash
API_SERVER_ENABLED=true
API_SERVER_KEY=choose-a-long-random-password
# Only if Home Assistant runs on a different machine,
# or in a container without host networking:
API_SERVER_HOST=0.0.0.0
```

`API_SERVER_KEY` is a password **you make up yourself**, at least 16 characters long. Hermes does not start the API server with a shorter one. It is not a Nous key and you do not buy it anywhere. `openssl rand -hex 32` prints a good one.

> **Keep this private.** Anyone with the key can use every Hermes tool, including the terminal. If you set `API_SERVER_HOST=0.0.0.0`, allow port 8642 only from your Home Assistant machine, and never open it to the internet.

**2. Restart the gateway and test the key** from the Hermes machine:

```bash
hermes gateway restart
```

If that command keeps running, leave it open and use a second terminal for the test:

```bash
curl -H "Authorization: Bearer YOUR_KEY" http://localhost:8642/v1/models
```

You should get JSON back. A `401` means the key does not match.

**3. Install this integration** ([steps below](#installation)), then add it in **Settings → Devices & Services → Add Integration → Hermes Assistant** with your gateway URL and that same key.

### Using a local model

Choose the model in Hermes, not here. Run `hermes model`, pick **Custom endpoint**, and enter your server's address. For Ollama that is `http://localhost:11434/v1` with no key. Hermes needs a context window of at least 64,000 tokens and Ollama often starts with much less, so stop Ollama and start it with `OLLAMA_CONTEXT_LENGTH=64000 ollama serve`, or set that variable in its service. See the [Hermes provider guide](https://hermes-agent.nousresearch.com/docs/integrations/providers).

---

## Features

### 🌙 Assist Conversation Agent
Hermes appears as a native `conversation` agent in Home Assistant's Assist / Voice PE pipeline. Select **Hermes** as your voice assistant in **Settings → Voice Assistants** and chat from the HA UI or any voice-enabled surface.

### 📡 Event Entities
Real-time Hermes run lifecycle events exposed as Home Assistant event entities:

| HA Event | Trigger |
|----------|---------|
| `hermes_assistant_run_started` | Background run begins |
| `hermes_assistant_run_completed` | Run finishes successfully |
| `hermes_assistant_run_failed` | Run errors out |
| `hermes_assistant_run_approval_required` | Approval needed before proceeding |
| `hermes_assistant_gateway_healthy` | Gateway transitions to healthy |
| `hermes_assistant_gateway_unhealthy` | Gateway transitions to unhealthy |
| `hermes_assistant_health_check_completed` | Manual health check button pressed |

Use these in automations to react when Hermes tasks finish or when the gateway status changes.

### 📊 Diagnostic Sensors (9 entities)
Gateway health sensors available in HA's entity picker:

| Sensor | Description | Device Class |
|--------|-------------|--------------|
| Hermes Model | Active LLM model name | `enum` |
| Context Usage | Context window utilization % | `percentage` |
| Context Limit | Total context window tokens | `data_size` |
| Gateway Uptime | Seconds since gateway started | `duration` |
| Active Threads | Currently running conversation threads | — |
| Memory Usage | RSS memory in MB | `data_size` |
| Error Count | Errors since gateway start | `enum` |
| Hermes Version | Gateway software version | `enum` |
| LLM Provider | Current provider name | `enum` |

### 🔘 Control Buttons
Available in HA's developer-tools → Services panel or as buttons on a dashboard:

| Button | Action |
|--------|--------|
| **Refresh Sensors** | Force an immediate coordinator refresh |
| **Health Check** | Hit `/health/detailed`, fire `health_check_completed/failed` events |
| **Clear Conversation History** | Wipe the conversation agent's tracked history |
| **Restart Gateway** *(optional)* | SSH to the Hermes host and run `hermes gateway restart` |

### 🔌 Automation Services
Three services for scripts and automations:

| Service | Description |
|---------|-------------|
| `hermes_assistant.hermes_conversation` | Send a message and receive the full response synchronously |
| `hermes_assistant.hermes_send_message` | Send via the Responses API with conversation tracking |
| `hermes_assistant.hermes_trigger_run` | Start a background run, get a `run_id` for later polling |

---

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                   Home Assistant                    │
│                                                      │
│  ┌────────────────────────────────────────────────┐  │
│  │  hermes_assistant integration                  │  │
│  │                                                 │  │
│  │  ┌───────────────┐  ┌──────────────────────┐  │  │
│  │  │ api.py         │  │  config_flow.py     │  │  │
│  │  │ HermesApiClient│  │  Manual URL + key   │  │  │
│  │  │ GET /health    │  │  connection test    │  │  │
│  │  │ POST /v1/runs  │  └──────────────────────┘  │  │
│  │  │ POST /v1/resps  │                           │  │
│  │  └───────┬─────────┘                           │  │
│  │          │                                     │  │
│  │  ┌───────┴──────────────────────────────────┐ │  │
│  │  │  conversation.py — Assist agent (NATIVE)  │ │  │
│  │  │  sensor.py     — 9 health sensors        │ │  │
│  │  │  binary_sensor.py — online/offline + quality│ │  │
│  │  │  button.py     — 4 control buttons       │ │  │
│  │  │  event.py      — gateway/run event entities│ │  │
│  │  │  __init__.py   — 3 HA services           │ │  │
│  │  └───────────────────────────────────────────┘ │  │
│  └────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────┘
                │ HTTP :8642 / Bearer token
                ▼
┌─────────────────────────────────────────────────────┐
│                   Hermes gateway                    │
│                                                      │
│  ┌──────────────────────────────────────────────────┐│
│  │  api_server.py  — API server platform            ││
│  │  POST /v1/responses   → /v1/responses/stream     ││
│  │  POST /v1/runs        → /v1/runs/{id}/events     ││
│  │  GET  /health/detailed → resource + model status  ││
│  └──────────────────────────────────────────────────┘│
│                         │                            │
│                         ▼                            │
│  ┌──────────────────────────────────────────────────┐│
│  │  Hermes Agent Core (LLM + tool execution)         ││
│  │  ↳ ha_list_entities, ha_call_service, terminal,  ││
│  │    file, delegation, kanban, github, home_assist,││
│  │    spotify, ...                                  ││
│  └──────────────────────────────────────────────────┘│
└─────────────────────────────────────────────────────┘
```

---

## Requirements

- **Home Assistant** 2025.1.0 or later
- **Hermes Agent** with the `api_server` platform enabled (port 8642)
- **A gateway key** that you choose, set in `~/.hermes/.env` as `API_SERVER_KEY` (see [quick start](#quick-start))
- Network access from HA to the Hermes gateway (same LAN or VPN)

---

## Installation

### Option A — Manual (recommended for now)

1. Copy `custom_components/hermes_assistant/` into your HA config's `custom_components/` folder
2. Restart Home Assistant
3. Go to **Settings → Devices & Services → Add Integration**
4. Search for **Hermes Assistant** and configure:
   - **Gateway URL** — e.g. `http://<hermes-host>:8642` (the Hermes host)
   - **API Key** — the value of `API_SERVER_KEY` from your Hermes `.env`
   - **Name** — friendly label (default: "Hermes")

### Option B — Git (keep up to date)

If `custom_components/hermes_assistant` already exists from an earlier install, delete that folder first. Your settings are stored elsewhere and are kept.

```bash
cd $HA_CONFIG
git clone https://github.com/TopherMayor/hermes-home-assistant.git
mkdir -p custom_components
ln -s ../hermes-home-assistant/custom_components/hermes_assistant custom_components/hermes_assistant
```

Restart HA. To update later, run `git pull` in `$HA_CONFIG/hermes-home-assistant` and restart HA again.

---

## Configuration

### Gateway URL
The base URL of your Hermes gateway. If Hermes runs on the same machine as HA, use `http://localhost:8642`. If Hermes is on another machine (e.g. your WSL/Proxmox host), use the LAN IP, and set `API_SERVER_HOST=0.0.0.0` on the Hermes side: by default Hermes only listens to its own machine. If Home Assistant runs in a container without host networking, `localhost` means the container, so do the same there. (The official container install uses host networking.)

### API Key
The password you chose as `API_SERVER_KEY` in `~/.hermes/.env` (at least 16 characters). It is required even for local models. This is the token sent as `Authorization: Bearer <key>` on every request.

### Optional: SSH for Restart Button
If you want the **Restart Gateway** button to work, add these to the integration config:

| Field | Value |
|-------|-------|
| `ssh_host` | IP or hostname of the machine running Hermes (e.g. `192.168.1.<lan-ip>`) |
| `ssh_user` | SSH username. Set this to a dedicated non-root user; if it is left empty, the button connects as `root` |
| `ssh_key_path` | Path to the private SSH key used by Home Assistant |

The SSH key must be authorized on the Hermes host.

**Use a non-root account.** The button only needs to run `hermes gateway restart`. Create a dedicated user on the Hermes host that can run that command and nothing else. For example, add a `command="hermes gateway restart"` restriction to its entry in `authorized_keys`. The `root` fallback is kept so existing setups keep working, and may change in a future major version.

These fields are not in the setup dialog. The Restart Gateway button appears only on config entries that already contain `ssh_host`.

---

## Platforms

| Platform | Entities Created | Config Entry |
|----------|-----------------|--------------|
| `conversation` | 1 Assist agent | ✅ |
| `sensor` | 9 health sensors | ✅ |
| `binary_sensor` | Online/offline + connection quality | ✅ |
| `button` | 4 buttons (restart requires SSH config) | ✅ |
| `event` | Run lifecycle + gateway events | ✅ |

---

## Services

All three services are under the `hermes_assistant` domain in HA's developer-tools → Services panel.

### `hermes_conversation`

Blocking send-and-wait. Returns the full response text.

```yaml
service: hermes_assistant.hermes_conversation
data:
  message: "Turn off the living room lights"
  system_prompt: "You are a smart home assistant."
```

Response: a `conversation_completed` event is fired with `text` and `tool_calls`.

### `hermes_send_message`

Stateful send via the Responses API. Tracks conversation context.

```yaml
service: hermes_assistant.hermes_send_message
data:
  message: "What's the weather like?"
```

### `hermes_trigger_run`

Fire-and-forget background task. Returns a `run_id` immediately.

```yaml
service: hermes_assistant.hermes_trigger_run
data:
  message: "List all my Home Assistant entities"
  metadata:
    source: "automation"
    triggered_by: "morning_routine"
```

After completion, HA fires `hermes_assistant_run_completed` with the run result.

---

## Events

Subscribe to Hermes events in automations using the **Event** entity:

```yaml
trigger:
  - platform: event
    event_type: hermes_assistant_run_completed

action:
  - alias: "Log the response"
    logger.info:
      message: "Hermes run done: {{ trigger.event.data }}"
```

### Gateway Event Polling

`event.py` polls `GET /health/detailed` every 30 seconds and fires `gateway_healthy` / `gateway_unhealthy` events on status transitions — useful for network-resilient automation.

---

## Troubleshooting

### "Cannot connect to Hermes"
```bash
# Test connectivity from the HA machine
curl http://<hermes-host>:8642/health

# Or from WSL (Hermes host)
curl http://localhost:8642/health
```
If this fails, the API server platform is not running on Hermes. Set `API_SERVER_ENABLED=true` and `API_SERVER_KEY` in `~/.hermes/.env`, then restart the gateway. A key shorter than 16 characters also stops the API server from starting; the gateway log says so. If it works on the Hermes machine but not from Home Assistant, set `API_SERVER_HOST=0.0.0.0` too, and read the [privacy note](#quick-start) first.

### "Invalid API key"
```bash
curl -H "Authorization: Bearer YOUR_KEY" http://localhost:8642/v1/models
```
Should return JSON. If 401, the key does not match `API_SERVER_KEY` in `~/.hermes/.env`. Restart the gateway after changing it.

The key saved in Home Assistant cannot be edited. If you added the integration with a wrong key, delete the Hermes entry in **Settings → Devices & Services** and add it again.

### Assist agent not appearing in Voice Assistant settings
- Requires HA 2025.1.0 or later
- Restart HA after installing the integration
- Check **Settings → System → Logs** for `hermes_assistant` errors

### Sensors stuck on "offline"
- The coordinator retries with exponential backoff
- If Hermes restarts, sensors recover automatically after the next successful poll
- Run a **Health Check** button press to force an immediate retry

### Restart button not appearing
- Requires `ssh_host` configured in the integration config
- Ensure the SSH key is authorized on the Hermes host:
  ```bash
  # From the HA machine:
  ssh -i /path/to/key.pem ssh_user@hermes_host "echo ok"
  ```

### "No module named 'asyncssh'" in restart button
```bash
pip install asyncssh
```
The restart button requires `asyncssh` on the HA machine.

---

## Contributing

See [CONTRIBUTING.md](./CONTRIBUTING.md). All contributions welcome — open an issue first for significant changes.

---

## License

MIT — see [LICENSE](./LICENSE)