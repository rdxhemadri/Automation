# Home Assistant Assist, wired to Steward

Adoption is decided by where people already speak. This directory makes the
kitchen satellite and the HA app first-class ways into Steward, instead of
`hermes chat` in a terminal.

Two pieces, in order:

1. **`steward assist`** — the bridge. It is shipped, tested and needs nothing
   from HA: `POST /api/conversation/process` takes `{text}` and answers with an
   HA-shaped conversation response.
2. **`custom_components/steward_conversation/`** — a reference integration that
   registers the bridge as an Assist conversation agent. Copy it into HA's
   `config/custom_components/`, restart, then **Settings → Devices & services →
   Add integration → Steward**.

The bridge forwards everything to `ActionExecutor`, so the same policy, the same
hard denies and the same audit rows apply. A satellite cannot unlock a door by
asking nicely.

## 1. Start the bridge

On the machine that runs the Steward daemon:

```bash
steward assist --port 8791
```

Check it before involving Home Assistant:

```bash
TOKEN=$(sed -n 's/^STEWARD_TOKEN=//p' var/.env)
curl -s -X POST http://127.0.0.1:8791/api/conversation/process \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"text": "who is home"}' | python -m json.tool
```

Expected: `response.speech.plain.speech` names a person, or says it cannot tell.

## 2. Install the conversation agent

```bash
cp -r examples/home-assistant/custom_components/steward_conversation \
      /path/to/homeassistant/config/custom_components/
```

Restart Home Assistant, then add the integration with:

| Field | Value |
|---|---|
| Bridge URL | `http://127.0.0.1:8791` if HA runs on the same machine |
| Daemon token | `STEWARD_TOKEN` from the Steward install |

Finally, in the Assist dialog, pick **Steward** as the agent. Ask "who is home",
"run movie", "turn off the kitchen light". The refusal for "unlock the front
door" is the feature.

## If Home Assistant is not on the same machine

The bridge binds loopback by default, for the same reason the daemon does: it
holds the daemon token and can act on the house. Do **not** publish `8791` on
`0.0.0.0`.

Pick one:

* **HA OS add-on / supervised**: run the bridge on the HA host itself, beside HA,
  so the URL stays `127.0.0.1`.
* **Separate boxes**: keep the bridge on loopback on the Steward box and put an
  authenticating proxy in front (Caddy/nginx with TLS and a client certificate),
  or reach it through an SSH tunnel from the HA host.

## Automations, without Assist

If you only want a script or automation to ask Steward, `assist.yaml` has a
`rest_command` that calls the bridge. It is fire-and-forget: the spoken answer
belongs to Assist, not to a REST call.

## What is not covered here

Steward's CI cannot import Home Assistant, so the custom component is verified
by hand: the HTTP contract it depends on (`/api/conversation/process`) is tested
in `tests/test_assist.py`, and the component itself is ~90 lines with no logic
beyond forwarding.
