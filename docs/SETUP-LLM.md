# Set up the model: local or cloud

Hermes talks to any OpenAI-compatible endpoint. That means one setting decides
everything, and it lives in `~/.hermes/config.yaml`:

```yaml
model:
  provider: custom            # a provider name, or "custom" for any /v1/chat/completions server
  default: qwen3:8b           # the model id, exactly as the server reports it
  base_url: http://127.0.0.1:11434/v1
  context_length: 64000       # total window; must match the server
```

Cloud providers need the same block minus `base_url`, plus a key in
`~/.hermes/.env`.

**You do not have to edit this by hand.** `steward init` writes it into every
profile, and `steward llm` changes it everywhere later. This page explains what
those commands are doing, and what to do when the model misbehaves.

---

## 1. Choose

| | Local | Cloud |
|---|---|---|
| Cost | hardware + electricity | per token (Gemini has a free tier) |
| Privacy | prompts, room names and person names stay on the machine | they reach the provider |
| Offline | works with no internet | needs internet |
| Setup | install a runtime, download 5–20 GB | paste a key |
| Hardware | 8 GB VRAM minimum, 16–24 GB comfortable | none |
| Best at | routine commands, privacy-sensitive clients | hard multi-step reasoning |
| Worst at | long tool chains on small models | nothing, except privacy and cost |

**Recommendation for a first install:** local `qwen3:8b` if you have a discrete
GPU or an M-series Mac; cloud OpenRouter if you do not. Both take one command to
switch away from later — this is not a permanent decision.

---

## 2. Cloud providers

| Provider | Env var | `model.provider` | Example `default` | Where to get the key |
|---|---|---|---|---|
| OpenRouter | `OPENROUTER_API_KEY` | `openrouter` | `anthropic/claude-sonnet-4.5` | <https://openrouter.ai/keys> |
| OpenAI | `OPENAI_API_KEY` | `openai` | `gpt-4o-mini` | <https://platform.openai.com/api-keys> |
| Anthropic | `ANTHROPIC_API_KEY` | `anthropic` | `claude-sonnet-4-5` | <https://console.anthropic.com/settings/keys> |
| Google Gemini | `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) | `gemini` | `gemini-2.5-flash` | <https://aistudio.google.com/apikey> |
| Nous Portal | `NOUS_API_KEY`, or OAuth | `nous-api` / `nous` | `hermes-4-405b` | <https://portal.nousresearch.com> |

Two ways to configure one:

```bash
hermes model          # wizard: pick provider, paste key, pick model from a list
```

or by hand — key in `~/.hermes/.env`:

```bash
OPENROUTER_API_KEY=sk-or-...
```

and in `~/.hermes/config.yaml`:

```yaml
model:
  provider: openrouter
  default: anthropic/claude-sonnet-4.5
```

Then, with Steward installed:

```bash
steward llm --provider openrouter --model anthropic/claude-sonnet-4.5
```

which writes the same block into the default profile *and* every person's
profile, and copies the key into each profile's `.env` (a profile is a separate
`HERMES_HOME`; it cannot see `~/.hermes/.env` of another profile).

**Model ids drift.** `steward init` ships conservative defaults; if a provider has
renamed something, run `hermes model` once and pick from the live list. A 404
"model not found" is always this.

---

## 3. Local: Ollama (recommended)

### Install

| OS | Command |
|---|---|
| Windows | installer from <https://ollama.com/download>, or `winget install Ollama.Ollama` |
| macOS | the app from the same page, or `brew install ollama` |
| Linux | `curl -fsSL https://ollama.com/install.sh \| sh` |

It runs as a background service on `127.0.0.1:11434`.

### Pull a model

```bash
ollama pull qwen3:8b       # ~5.2 GB, tools + thinking
ollama list                # exact ids, tag included
```

Sizes by machine (download size at the default 4-bit quantisation; check the
[Ollama library](https://ollama.com/library) for current tags):

| Memory | Model to pull | Download | Notes |
|---|---|---|---|
| 8 GB VRAM / 16 GB Mac | `qwen3:4b` | ~2.5 GB | smallest current tool-capable model |
| 8–12 GB VRAM | `qwen3:8b` | ~5.2 GB | the default pick |
| 16 GB VRAM | `gpt-oss:20b` | ~14 GB | MoE, strong tool calling, 128k window |
| 24 GB VRAM / 32 GB Mac | a 27–32B model at Q4 (`qwen3.8:27b` or similar, ~18–20 GB) | best quality that still fits |
| 48 GB+ | 70B-class at Q4, or a large MoE | slow but capable |

Two rules that matter more than the leaderboard:

1. **The model must be tagged for tools.** Ollama shows a `tools` badge on the
   model page. A model without it will answer beautifully and never call a tool.
2. **Weights + KV cache must fit in memory.** If they spill to system RAM,
   throughput collapses and the agent feels broken rather than slow.

### Give it a 64k window

Ollama picks the context window from detected VRAM: **4k under 24 GB**, 32k at
24–48 GB, 256k above. Agent prompts — system prompt plus tool schemas plus
history — blow through 4k immediately.

Create a Modelfile:

```dockerfile
FROM qwen3:8b
PARAMETER num_ctx 65536
```

```bash
ollama create steward-qwen3 -f steward-qwen3.Modelfile
ollama run steward-qwen3 "say ok"
```

`num_ctx 65536` costs real memory (roughly 2–4 GB of KV cache at 8B). On an 8 GB
card start at `32768` and accept a shorter memory; Steward's prompts are compact,
but long tool sessions will hit it.

### Point Hermes at it

Either interactively:

```bash
hermes model
# → Custom endpoint (self-hosted / vLLM / etc.)
# API base URL:      http://localhost:11434/v1
# API key:           ollama          (required by the client, ignored by the server)
# Model name:        steward-qwen3
# Context length:    64000
```

or directly:

```yaml
model:
  provider: custom
  default: steward-qwen3
  base_url: http://localhost:11434/v1
  context_length: 64000
```

or, with Steward:

```bash
steward llm --provider ollama --model steward-qwen3
```

### Verify

```bash
curl -s http://127.0.0.1:11434/v1/models
```

must list your model id. `steward doctor` runs exactly this check.

---

## 4. Local: LM Studio

For people who prefer a GUI model manager.

1. Install from <https://lmstudio.ai>, download a tools-capable model.
2. **Developer** tab → **Start server** (default `http://localhost:1234`).
3. Copy the model identifier the server shows — LM Studio's ids are its own, not
   Hugging Face names.

```bash
curl -s http://localhost:1234/v1/models
```

Hermes has a first-class LM Studio provider:

```yaml
model:
  provider: lmstudio
  default: <the id from /v1/models>
  context_length: 65536
```

An API key is optional; if you enable auth in LM Studio, put it in
`~/.hermes/.env` as `LM_API_KEY`. Non-default port → set `LM_BASE_URL`.

In LM Studio itself, raise the context length in the model load settings to at
least 32k, and prefer a model with tool-calling support.

---

## 5. Local: vLLM, llama.cpp, SGLang, LocalAI

Anything that serves `/v1/chat/completions` works. `provider: custom` plus
`base_url`.

```bash
# vLLM (GPU, fast, batching)
vllm serve Qwen/Qwen3-8B --port 8000 --max-model-len 32768

# llama.cpp server (CPU or GPU)
llama-server -m ./qwen3-8b-q4_k_m.gguf --port 8080 -c 65536
```

```yaml
model:
  provider: custom
  default: Qwen/Qwen3-8B
  base_url: http://localhost:8000/v1
  context_length: 32768
```

Notes from the field:

* `--max-model-len` (vLLM) and `-c` (llama.cpp) must be **at least** the
  `context_length` you write in Hermes, or requests fail at the server.
* Some servers advertise a *maximum* window in `/v1/models` that is larger than
  the one they are actually serving. Hermes trusts that number; pin it.
* Tool-call parsing differs per server (vLLM has per-model tool parsers). If the
  model emits tool calls as text, that is a server-side parser setting, not a
  Steward bug.

---

## 6. Switching later

```bash
steward llm --provider openrouter --model anthropic/claude-sonnet-4.5
steward llm --provider ollama --model steward-qwen3
steward doctor
```

Inside a running chat, `/model` switches only between providers already
configured; it cannot add a key. To add a provider, exit and run `hermes model`.

Cloud → local is the privacy switch: once `model.base_url` points at
`127.0.0.1`, no prompt leaves the machine except what Hermes itself sends (none
by default; Steward has no telemetry).

---

## 7. The context-length trap

The single most common "it works but the agent is stupid" cause.

* Ollama defaults to 4k on most machines. Hermes needs a real window to hold its
  system prompt, `SOUL.md`, the MCP tool schemas and your conversation.
* Ollama's `/api/show` reports the model's *maximum* context, not the `num_ctx`
  it is actually serving. So Hermes can believe it has 256k while the server
  silently truncates at 4k.
* Fix both ends: `num_ctx` in the Modelfile **and** `model.context_length` in
  Hermes, same number.

Symptom checklist: the agent forgets the previous turn, ignores tool results, or
answers "I don't have access to that" right after using a tool.

---

## 8. Fallbacks (optional)

When a cloud provider rate-limits you mid-demo, Hermes can switch providers
without losing the conversation:

```yaml
fallback_providers:
  - provider: openrouter
    model: anthropic/claude-sonnet-4.5
  - provider: ollama
    model: steward-qwen3
```

`hermes fallback` manages the list interactively. `fallback_providers` (plural,
a list) is the current key; `fallback_model` is legacy.

For a home install the best fallback is **local last**, so a rate limit or an
outage degrades to a slower model instead of a dead assistant.

---

## 9. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `401` / `invalid api key` | key in the wrong file or profile | `~/.hermes/.env` for the default profile; each profile has its own `.env` |
| `404 model not found` | renamed or misspelled id | `hermes model`, pick from the live list |
| `connection refused` on 11434/1234/8000 | server not running | `ollama serve`, LM Studio "Start server", or your `vllm serve` |
| Works in `hermes chat`, tools fail | model not tool-capable, or 4k context | switch to a `tools`-tagged model; raise `num_ctx` and `context_length` |
| Very slow, disk thrashing | model bigger than VRAM | drop one size tier, or a smaller quantisation |
| `steward doctor` says "model endpoint unreachable" | `base_url` wrong port or `/v1` missing | it must end in `/v1` for Ollama, LM Studio and vLLM |
| Answers truncate | output cap | `model.max_tokens`, or the server's default max tokens |
| Cloud bill surprise | big model on long sessions | set a spending limit at the provider; use local for routine commands |

Privacy note: with a cloud model, device names, room names and person names in
your prompts reach the provider. [SECURITY.md](SECURITY.md) has the data-flow
table; choose local for clients for whom that matters.
