---
name: house-devices
description: Read and change Home Assistant lights, scenes, climate and media players through Steward's MCP tools, one safe step at a time.
version: 1.0.0
metadata:
  hermes:
    tags: [home-assistant, devices, scenes, lights]
    category: house
---

# House devices

Every device lives in Home Assistant. Steward never keeps its own device list:
`home_status` reads the hub and `set_device` writes one entity. That means the
entity ids are always the real ones, and a device that does not exist produces an
error instead of a silent no-op.

## Look before you touch

1. `home_status` — the hub is reachable, what is on, the entities that matter.
   If it reports that Home Assistant is not configured, say so and stop; do not
   invent an entity id.
2. `home_status` again for the specific area when the first call was a summary.
3. Only then `set_device` or `run_scene`.

## Changing one thing

`set_device` takes the exact `entity_id` returned by `home_status` and one
change at a time:

| Ask | Entity service | Payload |
|---|---|---|
| "dim the living room to 30 %" | `light.turn_on` | `{"brightness_pct": 30}` |
| "turn the kitchen light off" | `light.turn_off` | `{}` |
| "set the study to 21 degrees" | `climate.set_temperature` | `{"temperature": 21}` |
| "pause the music" | `media_player.media_pause` | `{}` |
| "movie time" | `run_scene` | `{"scene": "movie"}` |

Rules that keep this from being surprising:

* One device per call. "Turn everything off" is a scene, not a loop of writes.
* Never guess `area_id`, `entity_id` or a scene name. If it is not in
  `home_status` or in `steward.yaml` `home_assistant.scenes`, ask.
* Prefer a scene over five writes: it is one audit row and it is what the family
  expects from "good night".
* After a write, read `home_status` again when the change is visible (lights,
  climate). Do not claim a device changed without the read-back.
* "Are you sure?" is not a reason to retry a refused write. Locks, alarms,
  cameras, payments and shell commands are refused at any confidence — explain
  the refusal and offer the safe alternative (the person can tap it in the Home
  Assistant app).

## When Home Assistant is down

`home_status` failing is a hub problem, not a permission problem. Say which URL
failed (it comes from `HA_URL`), do not retry in a loop, and use the desktop and
identity tools instead if the request allows it.
