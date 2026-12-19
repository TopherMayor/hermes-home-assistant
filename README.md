# Hermes Assistant for Home Assistant

[![CI](https://github.com/TopherMayor/hermes-home-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/TopherMayor/hermes-home-assistant/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

Talk to your own [Hermes Agent](https://github.com/NousResearch/hermes-agent) from Home Assistant. This integration adds Hermes as an **Assist / Voice PE** conversation agent, plus health sensors, run events, buttons and actions for automations.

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
- [Actions](#actions)
- [Events](#events)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing)
- [Roadmap](./ROADMAP.md)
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

### 📡 Events
Hermes events that automations can react to. See [Events](#events) for the data each one carries.

| HA event | When it fires |
|----------|---------------|
| `hermes_assistant_run_started` | A background run starts |
| `hermes_assistant_run_approval_required` | A run waits for approval in Hermes |
| `hermes_assistant_run_completed` | A run finishes |
| `hermes_assistant_run_failed` | A run fails, the gateway crashes during it, or Hermes no longer knows it |
| `hermes_assistant_run_cancelled` | A run is stopped, also by a normal gateway restart |
| `hermes_assistant_gateway_healthy` | The gateway becomes healthy again |
| `hermes_assistant_gateway_unhealthy` | The gateway reports a problem or cannot be reached |
| `hermes_assistant_health_check_completed` | The Health Check button got an answer |
| `hermes_assistant_health_check_failed` | The Health Check button got no answer |

Run events are sent for runs started with `hermes_trigger_run`. The gateway events also appear in the **Hermes Gateway Events** entity.

### 📊 Diagnostic sensors (12 entities)

| Sensor | What it shows |
|--------|---------------|
| Hermes Model | Model used by the latest session, or `hermes-agent` before the first one |
| Hermes Version | Version of the gateway |
| Last Session Tokens | Tokens used by the latest session |
| Tokens Today, Tokens Yesterday | Tokens of sessions started that day, in Home Assistant's time zone |
| Token Trend | Change from yesterday to today, in % |
| Cost Today, Cost Yesterday | Cost in USD as estimated by Hermes, `0` when it has no price for the model |
| Cost Trend | Change from yesterday to today, in % |
| Active Threads | Agents working right now |
| Active Sessions | Sessions used in the last 5 minutes |
| Error Count | Hermes platforms that are not connected |

Token and cost totals cover the 200 most recent sessions. The sensors are unavailable while the gateway cannot be reached. Two binary sensors, **Hermes Online** and **Hermes Connection Quality**, keep reporting.

### 🔘 Control Buttons
Available on the device page or as buttons on a dashboard:

| Button | Action |
|--------|--------|
| **Refresh Sensors** | Force an immediate coordinator refresh |
| **Health Check** | Ask the gateway for its status and fire a `health_check_completed` or `health_check_failed` event |
| **Clear Conversation History** | Make the Assist agent start fresh. Hermes keeps the old sessions |
| **Restart Gateway** *(optional)* | SSH to the Hermes host and run `hermes gateway restart` |

### 🔌 Actions
Three actions for scripts and automations:

| Action | Description |
|--------|-------------|
| `hermes_assistant.hermes_conversation` | Send a message and wait for the answer |
| `hermes_assistant.hermes_send_message` | The same through the Hermes Responses API |
| `hermes_assistant.hermes_trigger_run` | Start a background run. An event reports the result |

---

## Architecture

```mermaid
flowchart LR
  subgraph HA[Home Assistant]
    C[conversation.py<br/>Assist agent]
    A[__init__.py<br/>3 actions, status polling]
    R[runs.py<br/>background run events]
    E[sensor, binary_sensor,<br/>button, event]
    API[api.py<br/>HermesApiClient]
    C --> API
    A --> API
    R --> API
    E --> A
  end
  API -- "HTTP :8642, Bearer token" --> G
  subgraph H[Hermes machine]
    G[API server] --> AG[Hermes Agent<br/>model and tools]
  end
```

| Used for | Hermes endpoint |
|----------|-----------------|
| Assist and `hermes_conversation` | `POST /v1/chat/completions` |
| `hermes_send_message` | `POST /v1/responses` |
| `hermes_trigger_run` | `POST /v1/runs`, then `GET /v1/runs/{id}` every 5 seconds |
| Sensors and gateway events | `GET /health/detailed`, `GET /api/sessions`, `GET /v1/capabilities` |
| Setup | `GET /health`, `GET /v1/models` |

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
| `HERMES_SSL_NO_VERIFY` | `1` skips the certificate check for `https://` addresses with a self-signed certificate. |

### Optional: SSH for Restart Button
If you want the **Restart Gateway** button to work, add these to the integration config:

| Field | Value |
|-------|-------|
| `ssh_host` | IP or hostname of the machine running Hermes (e.g. `192.168.1.<lan-ip>`) |
| `ssh_user` | SSH username. Set this to a dedicated non-root user; if it is left empty, the button connects as `root` |
| `ssh_key_path` | Path to the private SSH key used by Home Assistant |

The SSH key must be authorized on the Hermes host, and the host must be in the `known_hosts` file of the user that runs Home Assistant.

**Use a non-root account.** The button only needs to run `hermes gateway restart`. Create a dedicated user on the Hermes host that can run that command and nothing else. For example, add a `command="hermes gateway restart"` restriction to its entry in `authorized_keys`. The `root` fallback is kept so existing setups keep working, and may change in a future major version.

These fields are not in the setup dialog. The Restart Gateway button appears only on config entries that already contain `ssh_host`.

---

## Platforms

| Platform | Entities Created | Config Entry |
|----------|-----------------|--------------|
| `conversation` | 1 Assist agent | ✅ |
| `sensor` | 12 diagnostic sensors | ✅ |
| `binary_sensor` | Online/offline + connection quality | ✅ |
| `button` | 3 buttons, plus Restart Gateway with SSH set up | ✅ |
| `event` | 1 entity with the latest gateway event | ✅ |

---

## Actions

All three are in **Developer tools → Actions**, under `hermes_assistant`. To use the answer in a later step, add `response_variable`. If Hermes cannot be reached or returns an error, the action fails and the script stops.

### `hermes_conversation`

Sends a message and waits for the answer.

```yaml
- action: hermes_assistant.hermes_conversation
  data:
    message: "Which lights are still on?"
    system_prompt: "Answer in one sentence."
    conversation_id: "evening-check"
  response_variable: hermes
- action: notify.persistent_notification
  data:
    message: "{{ hermes.response }}"
```

| Field | Required | What it does |
|-------|----------|--------------|
| `message` | Yes | The text to send |
| `system_prompt` | No | Extra instructions for this message |
| `conversation_id` | No | A name you choose, such as `evening-check`. Calls with the same name share one conversation |
| `agent_id` | No | The name of a model route set up in Hermes. Leave it out to use the model chosen there |

### `hermes_send_message`

The same through the Responses API. It takes `message` and an optional `session_id`, which works like `conversation_id` above. The answer is in `response`.

### `hermes_trigger_run`

Starts a background run and continues at once. It takes `goal` and an optional `agent_id`, and returns `run_id` and `status`.

```yaml
- action: hermes_assistant.hermes_trigger_run
  data:
    goal: "Summarize today's error log"
  response_variable: run
```

---

## Events

This automation shows the result of every background run:

```yaml
triggers:
  - trigger: event
    event_type: hermes_assistant_run_completed
actions:
  - action: notify.persistent_notification
    data:
      title: "Hermes run finished"
      message: "{{ trigger.event.data.output }}"
```

| Events | Data |
|--------|------|
| `run_*` | `run_id`, `gateway_url`, `status`. Finished runs add `output`, and `error` if they failed. Approval requests add `approval` with the `command` and its `description` |
| `gateway_*` | `gateway_url`, `status`, `error` |
| `health_check_completed` | `gateway_url`, `status`, `version`, `gateway_state`, `active_agents` |
| `health_check_failed` | `gateway_url`, `error` |
| `history_cleared` | `entry_id` |
| `restart_initiated`, `restart_failed` | `entry_id`, `ssh_host`, and `error` if it failed |

All names start with `hermes_assistant_`. Gateway events follow the update interval from the setup dialog. Runs are checked every 5 seconds, also across a gateway restart. Restarting Home Assistant or reloading the integration ends that watch, so a run still going at that moment sends no more events. Approve or deny a waiting run in Hermes.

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

### Sensors are unavailable
The gateway cannot be reached. **Hermes Online** has the reason in its `last_error` attribute. The sensors recover on the next update after Hermes is back, or at once with **Refresh Sensors**.

### "Hermes took too long to answer"
Home Assistant waits up to 5 minutes for an answer. For longer jobs, use [`hermes_trigger_run`](#hermes_trigger_run).

### Restart button not appearing
- Requires `ssh_host` configured in the integration config
- Ensure the SSH key is authorized on the Hermes host:
  ```bash
  # From the HA machine:
  ssh -i /path/to/key.pem ssh_user@hermes_host "echo ok"
  ```
  If you limited the key to the restart command as suggested [above](#optional-ssh-for-restart-button), this test restarts Hermes instead.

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