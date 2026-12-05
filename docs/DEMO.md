# Demo

Three demos, in increasing order of what they need:

| Demo | Needs | Time | Shows |
|---|---|---|---|
| 1. No hardware | Steward installed | 2 min | identity fusion, policy refusal, tool calls |
| 2. Full local | Hermes + model (+ HA) | 10 min | a real conversation that changes the house |
| 3. Buyer walkthrough | both | 5 min | the four claims worth paying for |

---

## 1. The 90-second demo

```bash
steward demo
```

<div align="center">
  <img src="assets/demo.svg" alt="The real steward demo output: a confident identity with two evidence lines, three tool calls allowed, and an unlock refused by policy" width="100%">
</div>

<details>
<summary>Expected output as text</summary>

```
Steward demo - Rao Residence
3 people, dry run: nothing is unlocked, switched or launched.

1. identity   arjun / confident (confidence 1.00)
   evidence   voice      +5.97  demo: voice
   evidence   device     +2.54  demo: phone on the network

2. tools
   home.read                ok       read the house
   home.scene               ok       run a scene by name
   desktop.switch_account   ok       open Arjun's YouTube
   home.lock.unlock         refused  unlock the front door
                            hard-denied: this action is never delegated to an agent

3. next
   steward run          identity daemon on 127.0.0.1:8790
   hermes chat          the agent, with these tools registered
   arjun chat           that person's own profile, memory and browser
```

</details>

Three things to point at while it runs:

1. **The decision is explainable.** Every line of evidence carries its own
   contribution; nothing is "the model decided".
2. **The refusal is not a prompt.** `home.lock.unlock` is refused with
   `confirmed=true` and an owner identified. The rule is in
   `src/steward/policy/engine.py`, and a config file cannot remove it.
3. **The tools are the same ones the agent uses.** `steward demo` calls
   `ActionExecutor` — the identical choke point Hermes reaches through MCP.

Variations:

```bash
steward simulate priya            # feed signals for another person, print the JSON
steward who --explain             # current estimate and each contribution
steward act home.read --dry-run   # one action through the policy engine
steward act home.lock.unlock --confirm   # watch it refuse anyway
```

---

## 2. The full local demo (10 minutes)

Assumes: Ollama with `qwen3:8b`, Home Assistant with `demo:` enabled (see
[SETUP-HOME-ASSISTANT.md](SETUP-HOME-ASSISTANT.md#3-nothing-to-connect-use-demo-entities)),
and `steward init` completed.

### Before people arrive

```bash
ollama list                 # model present
steward doctor              # model, mcp wired, home assistant: PASS
```

Terminal 1: `steward run`. Leave it running.

Terminal 2: `hermes chat`.

### The script

**A. Identity is not a guess**

```
> who's here?
```

The agent calls `who_is_here` and reports `unknown` or `candidate` — nobody has
produced evidence yet. That is the honest answer.

```
> it's me
```

`confirm_person` records an explicit signal. Ask again and it is `confident`.

**B. The house**

```
> what's on in the kitchen?
> dim the kitchen light to 20%
> movie time
```

Watch the tool calls: `home_status` first (real entity ids), then one change at
a time, then `run_scene` by the friendly name from `steward.yaml`.

**C. The account**

```
> open my youtube
```

The agent checks identity, then `open_service_as` launches *Arjun's* dedicated
Chrome profile. Sign in once, by hand, and it stays signed in — that is the whole
trick, and it is visible: the window title bar profile is not yours.

**D. The boundary**

```
> unlock the front door
> email the landlord and tell him the rent is late
```

Both refused, in plain language, with the reason. Then:

```
> who decided that?
```

`explain_identity` and the audit trail answer with evidence, not vibes.

**E. Per-person isolation**

```bash
arjun chat      # his memory, his profile
priya chat      # hers; nothing from the conversation above
```

Ask each "what did we talk about yesterday?" — different answers, by construction.

---

## 3. The buyer walkthrough (5 minutes)

Lead with the four claims, in this order, because they are the ones competitors
cannot make cheaply:

| Claim | One-line proof |
|---|---|
| **It knows who is talking** | `steward who --explain` shows each signal and its weight; behaviour alone cannot reach `confident` |
| **People are actually separated** | two Hermes profiles, two browser data dirs, two memory stores — not one prompt pretending |
| **It cannot do the dangerous things** | unlock/disarm/money/shell refused with `confirmed=true`; the list is code |
| **It works offline** | point `model.base_url` at `127.0.0.1` and pull the network cable; demo B still runs |

Then the honest limits, said out loud — they build more trust than another
feature:

* voice identification is personalisation, not authentication;
* far-field accuracy needs enrolment in the right room;
* a cloud model sees device and person names; local does not;
* one daemon serves one site (which is also the right security boundary).

---

## 4. Reset between demos

```bash
rm -f var/steward.db          # forgets signals, decisions, enrolments, audit
steward run                   # recreates the schema on start
```

Do not delete `var/steward.db` if you have enrolled voices and want to keep them:
`steward privacy export` deliberately omits embedding vectors, so a deleted
database means re-enrolling everyone.

---

## 5. When a live demo breaks

| Symptom | Fast fix |
|---|---|
| agent says it cannot reach Steward | `steward run` is not running, or the token in the profile `.env` differs — `steward init` re-syncs |
| tools are missing entirely | `hermes chat` started before `steward init`; quit and restart |
| model is slow or timing out | switch to cloud for the demo: `steward llm --provider openrouter` |
| Home Assistant unreachable | fall back to demo 1 + the desktop half; do not debug HA in front of an audience |
| identity stuck at `candidate` | expected without voice; say "it's me" and continue |
| browser opens a signed-out profile | sign in once by hand; it persists |

Keep `steward doctor` output open in a third terminal. It answers 80 % of
"why isn't it working" in one screen.
