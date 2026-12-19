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

Choose the model in Hermes, not here. On the Hermes machine, run `hermes model` and pick your server:

| Model server | Pick | Address | Context setting |
|--------------|------|---------|-----------------|
| Ollama | **Custom endpoint**, no key | `http://localhost:11434/v1` | `OLLAMA_CONTEXT_LENGTH=64000 ollama serve` |
| LM Studio | **LM Studio** | `http://localhost:1234/v1` | Context Length in the model settings |
| llama.cpp | **Custom endpoint**, no key | `http://localhost:8080/v1` | `-c 64000 --jinja` |
| vLLM | **Custom endpoint** | `http://localhost:8000/v1` | `--max-model-len 65536 --enable-auto-tool-choice --tool-call-parser <parser>` |

- `localhost` here means the Hermes machine. If the model server runs on another machine, use that machine's address instead.
- If Hermes runs in Docker, `localhost` means the container. Use `http://host.docker.internal:<port>/v1` on macOS and Windows, or run the container with `--network host` on Linux.
- On Windows with WSL2, `localhost` may not reach a model server that runs on Windows itself. The provider guide below covers this.
- Hermes needs a context window (how much text the model can hold at once) of at least 64,000 tokens, and refuses to start with less. Ollama often defaults to much less, so stop it and start it with the setting above, or set the variable in its service.
- Pick a model that supports tool calling. For vLLM, `<parser>` depends on the model.

Details for each server are in the [Hermes provider guide](https://hermes-agent.nousresearch.com/docs/integrations/providers).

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

   [Configuration](#configuration) explains every field.
5. To talk to it, choose **Hermes** (or the name you entered) as the conversation agent in **Settings → Voice assistants**

### Option B — Git (keep up to date)

If `custom_components/hermes_assistant` already exists from an earlier install, delete that folder first. Your settings are stored elsewhere and are kept.

`HA_CONFIG` is the folder that contains your `configuration.yaml`, usually `/config`:

```bash
HA_CONFIG=/config
cd "$HA_CONFIG"
git clone https://github.com/TopherMayor/hermes-home-assistant.git
mkdir -p custom_components
ln -s ../hermes-home-assistant/custom_components/hermes_assistant custom_components/hermes_assistant
```

Restart HA. To update later, run `git pull` in `$HA_CONFIG/hermes-home-assistant` and restart HA again.

---

## Configuration

There are two places to configure, and they share one password:

1. **Hermes** has the API server settings, in `~/.hermes/.env` on the machine that runs Hermes.
2. **Home Assistant** has the Hermes address and the same password, in the setup dialog.

The AI model is a third, separate choice that you make in Hermes. See [using a local model](#using-a-local-model).

### Hermes settings

Put these in `~/.hermes/.env` (in the Hermes Docker image, `/opt/data/.env`). Restart the gateway after every change.

| Variable | Required | Default | What it does |
|----------|----------|---------|--------------|
| `API_SERVER_ENABLED` | Yes | `false` | `true` turns on the API server that this integration talks to |
| `API_SERVER_KEY` | Yes | none | The password you make up, at least 16 characters. Home Assistant sends it with every request |
| `API_SERVER_HOST` | Only for some setups | `127.0.0.1` | Which network addresses Hermes listens on. `127.0.0.1` accepts only programs on the same machine. `0.0.0.0` accepts other machines too |
| `API_SERVER_PORT` | No | `8642` | The port Hermes listens on. If you change it, use the same port in the Gateway URL |
| `API_SERVER_MODEL_NAME` | No | `hermes-agent`, or your Hermes profile name | The name Hermes shows in its model list. It does not choose the AI model |
| `API_SERVER_CORS_ORIGINS` | No | none | Web pages allowed to call Hermes straight from a browser. Not needed for Home Assistant |

Hermes can also read these from `config.yaml`. The [Hermes API server guide](https://hermes-agent.nousresearch.com/docs/user-guide/features/api-server) lists every option.

### Home Assistant fields

| Field | Required | Default | What to enter |
|-------|----------|---------|---------------|
| **Name** | No | `Hermes` | A label for this connection |
| **Gateway URL** | Yes | `http://localhost:8642` | The address of Hermes, not of your model server. No path at the end. See the table below |
| **API key** | Yes | empty | The exact value of `API_SERVER_KEY` |
| **Update interval (seconds)** | No | `30` | How often the sensors refresh |

These fields cannot be edited later. To change one, delete the Hermes entry in **Settings → Devices & Services** and add it again.

### Which address to use

| Where Hermes runs | `API_SERVER_HOST` | Gateway URL |
|-------------------|-------------------|-------------|
| Same machine as Home Assistant, no containers | leave it out | `http://localhost:8642` |
| Same machine, Home Assistant in a container **with** host networking (the official container install) | leave it out | `http://localhost:8642` |
| Same machine, Home Assistant in a container **without** host networking | `0.0.0.0` | `http://<that machine's LAN IP>:8642` |
| A different machine or virtual machine | `0.0.0.0` | `http://<hermes-host>:8642` |
| In Docker | `0.0.0.0`, and publish the port with `-p 8642:8642` | As above, by where that Docker machine is |

With `0.0.0.0`, allow port 8642 only from your Home Assistant machine. The key gives full access to Hermes.

### Optional: environment variables for Home Assistant

You do not need these. They are read from the environment of the Home Assistant process, so they mostly suit container installs.

| Variable | What it does |
|----------|--------------|
| `HERMES_GATEWAY_URL` | Fills in the Gateway URL field |
| `API_SERVER_KEY` | Fills in the API key field, and is used when that field is left empty |
| `HERMES_API_KEY` | The old name for the same thing. Used only when `API_SERVER_KEY` is not set |
| `HERMES_SSL_NO_VERIFY` | `1` skips the certificate check for `https://` addresses with a self-signed certificate. The gateway event entity and the Health Check button still check it |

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