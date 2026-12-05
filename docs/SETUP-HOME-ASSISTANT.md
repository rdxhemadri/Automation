# Set up Home Assistant

Home Assistant (HA) is the device plane: lights, plugs, thermostats, covers,
media players, scenes. Steward talks to it over its REST API with a long-lived
token, so it works with any HA install, local or remote.

**You do not need this to demo Steward.** The 90-second demo uses a fake hub, and
the desktop/account half works without HA. Add it when you want the house.

---

## 1. Pick an install

| Your machine | Recommended | Why |
|---|---|---|
| Mini-PC, NUC, Raspberry Pi 5, old laptop | **Home Assistant OS** (bare metal) | add-ons, one-click updates, backups, the "it just works" path |
| Windows or macOS desktop | **HA OS in a VM** (VirtualBox/UTM/Hyper-V) | containers on Docker Desktop cannot use host networking properly |
| Linux server or NAS with Docker | **HA Container** (compose below) | no Supervisor/add-ons, but fine for devices you already own |
| You already run HA | use it | skip to [§4](#4-create-a-long-lived-token) |

Official installation index: <https://www.home-assistant.io/installation/>

### HA OS in a VM (Windows/macOS)

1. Download the `.vdi`/`.vhdx`/`.qcow2` image for your hypervisor from the HA
   installation page.
2. Create a VM (2 GB RAM, 32 GB disk is enough to start), attach the image.
3. Network: **bridged**, so HA gets its own LAN address.
4. Boot it. After a few minutes open <http://homeassistant.local:8123>.

### HA Container (Linux, compose)

```yaml
# ~/homeassistant/compose.yaml
services:
  homeassistant:
    container_name: homeassistant
    image: ghcr.io/home-assistant/home-assistant:stable
    volumes:
      - ./config:/config
      - /etc/localtime:/etc/localtime:ro
      - /run/dbus:/run/dbus:ro
    environment:
      - TZ=Etc/UTC          # your timezone, e.g. Europe/Berlin
    restart: unless-stopped
    privileged: true        # official example; needed for USB radios/discovery
    network_mode: host      # required for mDNS/UPnP discovery
    stop_grace_period: 60s
```

```bash
cd ~/homeassistant
docker compose up -d
docker compose logs -f --tail 20
```

`network_mode: host` means HA binds `0.0.0.0:8123` on the host. That is what you
want on a trusted LAN — and the reason not to port-forward 8123 from the
internet. Use a VPN (Tailscale/WireGuard) or HA Cloud for remote access.

`privileged: true` is the official example but broad. If you do not use a USB
Zigbee/Z-Wave stick, you can try removing it; if you do, pass only the device:

```yaml
    devices:
      - /dev/ttyUSB0:/dev/ttyUSB0
```

---

## 2. Onboard

Open <http://localhost:8123> (or `http://<host-ip>:8123`):

1. **Create my smart home** → name, username, password.
2. Location and timezone (matters: Steward's quiet hours are local time).
3. Accept the discovered devices you recognise; skip the rest.

Add devices through **Settings → Devices & services → Add integration**
(Hue, Shelly, Tasmota, Matter, MQTT, ESPHome, …). Anything HA can see, Steward can
control — Steward adds identity and policy on top, not another device driver.

---

## 3. Nothing to connect? Use demo entities

For a demo or a first install, HA can generate a full fake house. Add one line to
`configuration.yaml` (via **Settings → Add-ons → File editor**, or
`config/configuration.yaml` in the container) and restart HA:

```yaml
demo:
```

You get lights, covers, climate, media players, locks, sensors and people. Enough
to show "dim the kitchen light" and "movie time" without owning hardware.

Copy of the snippet: [`examples/home-assistant/demo-configuration.yaml`](../examples/home-assistant/demo-configuration.yaml)

---

## 4. Create a long-lived token

1. Click your user (bottom left) → **Security**.
2. **Long-lived access tokens → Create token**.
3. Name it `steward`, copy the value — it is shown once.

Verify:

```bash
curl -H "Authorization: Bearer <TOKEN>" http://localhost:8123/api/states
```

A JSON array means the token and URL are right. Put both in Steward's `.env`:

```bash
HA_URL=http://localhost:8123
HA_TOKEN=eyJhbGciOi...
```

Use an IP or hostname that the *Steward machine* can resolve. `localhost` only
works when HA and Steward are on the same host.

> A token is a full API credential for that user. Create a dedicated HA user
> (`Settings → People → Add person`, admin, local access only) if this install
> will be touched by other people, and issue the token from that user.

---

## 5. Tell Steward about your scenes

Devices are discovered live; scenes and friendly names are worth mapping by hand
because the model should say `movie`, not `scene.turn_on_scene_2`.

```yaml
# steward.yaml
home_assistant:
  enabled: true
  scenes:
    good_morning: scene.good_morning
    movie: scene.movie
    away: scene.away
    good_night: scene.good_night
```

Create the scenes in HA (**Settings → Automations & scenes → Scenes → Create
scene**), then copy the entity id from the scene's page.

Scripts work the same way if you prefer them — point the entry at
`script.movie_night`; Steward calls `scene.turn_on`, which HA also accepts for
scripts it exposes as scenes. If you only have a script, wrap it in a scene.

Then restart the daemon and check:

```bash
steward doctor
```

`home assistant` should now be `PASS` with an entity count.

---

## 6. Optional: give Hermes raw HA tools too

Steward's `steward-home` MCP server is the *policy-checked* path and the one to
use. Some people also want the model to see the whole house directly — dashboards,
history, automations, template rendering.

Home Assistant has shipped an MCP server since 2025.2 (with a one-click card in
2026.10+): **Settings → System → AI → Model Context Protocol → enable**, then
copy the URL (`/api/mcp`). Home Assistant documents OAuth sign-in for MCP
clients; a long-lived token in a header works only for clients that support it.
Add it to Hermes as an HTTP MCP server:

```yaml
mcp_servers:
  home-assistant:
    url: "http://homeassistant.local:8123/api/mcp"
    headers:
      Authorization: "Bearer ${HA_TOKEN}"
```

Keep `HA_TOKEN` in that profile's `.env`. Understand the trade-off before adding
it: tools registered this way **bypass Steward's policy engine**, because Hermes
calls HA directly. If you add it, add Hermes' own tool filter too:

```yaml
    tools:
      exclude: ["call_service", "fire_event"]
```

For older HA versions, the community [HA-MCP](https://github.com/homeassistant-ai/ha-mcp)
custom component provides a different, configuration-oriented toolset.

---

## 7. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `401 Unauthorized` | token revoked, or copied with a newline | create a new token, paste without spaces |
| `Cannot connect to host` | wrong host from *Steward's* machine | try the LAN IP, not `localhost`, when Steward runs elsewhere |
| `home assistant` FAIL but `curl` works | daemon has stale env | restart `steward run`; it reads `.env` at start |
| Entity ids change after renaming | HA keeps ids unless you rename the entity itself | update `scenes:` in `steward.yaml` |
| Scenes do nothing | scene has no state snapshot | re-create the scene after setting the devices the way you want |
| Device missing from `home_status` | entity disabled or hidden | **Settings → Entities**, enable it |
| HA on Windows in Docker Desktop: discovery broken | host networking limitation | use HA OS in a VM instead |
| `homeassistant.local` does not resolve | mDNS blocked | use the IP address |

Security recap: HA holds the house. Bind it to the LAN, do not port-forward 8123,
keep the token in `.env` only, and rotate it by deleting the token in HA and
updating `.env`. Steward never sends the token anywhere except HA.
