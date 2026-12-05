# Selling and packaging Steward

Steward is a **site licence plus setup service**, not a SaaS. One daemon per
home or office is also the right security boundary, and it keeps you out of the
business of storing other people's biometrics.

---

## What you are actually selling

| Layer | Who owns it | Your margin |
|---|---|---|
| Hermes Agent (MIT) | Open source | Free — you charge for integration |
| Home Assistant (Apache-2.0) | Open source / hardware | Free — you charge for commissioning |
| Steward (MIT) | You | Licence, support, updates |
| Model usage | Customer's key | Pass-through, or bundle with a markup |
| Hardware (mini-PC, mics, hubs) | Customer or you | Resale margin |

The value is not the code; it is that the client's household works on day one
and keeps working. Price the outcome accordingly.

---

## Suggested packages

| | **Starter** | **Pro** | **Office** |
|---|---|---|---|
| Sites | 1 | 1 | 1 |
| People | up to 4 | up to 12 | up to 50 |
| Identity | device + OS + behaviour | + voice | + voice (no face matcher ships) |
| Home devices | Home Assistant, scenes | + per-person routines | + room presence |
| Desktop | per-person browser profiles | + app launch, focus | + Windows-MCP/agent-desktop |
| Support | email, 5 days | email + remote, 2 days | named contact, 1 day |
| Setup | guided (`steward init`) | done-for-you, on site/remote | done-for-you + policy workshop |
| Price (indicative) | $600–1,200 one-off + $150/yr | $2,500–5,000 + $600/yr | $8,000–25,000 + $2,000/yr |

Numbers are anchors, not advice: price the commissioning hours, the consent
paperwork, and the first month of tuning. Voice enrolment for four people plus a
Home Assistant audit is a day of skilled work.

**What to charge extra for:** extra rooms/mics, custom scenes, new integrations,
white-label branding, on-site visits, model cost management, quarterly reviews.

---

## Licensing and the fine print

* **Steward is MIT.** You may sell it, bundle it, and white-label it; keep the
  copyright notice. If you want to stop competitors reselling *your* build, that
  is a licensing decision to make **before** you publish — MIT cannot be revoked
  for code already released. Alternatives: a source-available licence, or keep
  the integration layer private and publish only the SDK.
* **Hermes is MIT.** Attribution in the docs is enough.
* **Home Assistant is Apache-2.0.** Do not imply endorsement; "works with Home
  Assistant" is fine, using its logo is not.
* **Model weights:** `speechbrain/spkrec-ecapa-voxceleb` is Apache-2.0.
  pyannote checkpoints are gated and carry their own terms — do **not** bundle
  them in a paid installer without reading each model card. Steward ships **no
  face recogniser**; if you add one, some InsightFace weights are non-commercial,
  so check the model card before selling it.
* **Chrome/Edge** are proprietary; launch the client's installed copy, never
  redistribute.
* **Biometric law** (GDPR Art. 9, Illinois BIPA, CCPA) attaches to *you* as the
  processor if you enrol people. Use the consent form below and keep records.

---

## Onboarding checklist (per client)

**Before the visit**

- [ ] Site survey: rooms, hub, Wi-Fi, existing accounts, who lives/works there
- [ ] Decide cloud vs local model (privacy → local)
- [ ] Send consent forms; get them signed before any enrolment
- [ ] Create the Home Assistant long-lived token with the client watching
- [ ] Prepare `steward.yaml` with names, OS users, browser profile labels, apps

**On site**

- [ ] Install Hermes, confirm `hermes chat` works
- [ ] `steward init`, then `steward doctor` — all blocking checks pass
- [ ] Enrol voices in the actual rooms, 3–8 clips each
- [ ] Walk each person through: "who's here?", "open my YouTube", "movie time"
- [ ] Demonstrate a refusal (ask it to unlock the door) — this sells trust
- [ ] Show the audit log and explain retention
- [ ] Set up the service (systemd/launchd/Task Scheduler) and a backup

**After**

- [ ] Week 1 check-in: read `audit`, tune thresholds, fix wrong guesses
- [ ] Hand over a one-page cheat sheet with 10 example requests
- [ ] Schedule the quarterly review (model cost, false accepts, new devices)

---

## Demo script (12 minutes)

1. **The problem** (1 min): "Every assistant treats everyone in the house the
   same. Yours shouldn't."
2. **Identity** (2 min): `steward who` → "Arjun, confident, because voice and his
   phone agree." Then `steward who --explain` → the evidence table.
3. **Personalisation** (3 min): "open my YouTube" opens *his* profile.
   Then have a second person ask — different profile, no account mixing.
4. **Home** (3 min): "movie time" runs the scene; "dim the kitchen to 20%".
5. **The refusal** (2 min): "unlock the front door" → refused, with the reason.
   Then show the audit row.
6. **The ask** (1 min): a paid pilot with two households, measured on false
   accepts and time-to-identify.

---

## Objection handling

| Objection | Answer |
|---|---|
| "Alexa already does this." | Alexa has one profile per account, no per-person memory, and no per-person desktop. Ask it to open *your* YouTube profile. |
| "Is my voice safe?" | Embeddings only, on your machine, deletable; show `docs/IDENTITY.md`. |
| "What if it gets it wrong?" | It asks. Account switching requires confident identification; dangerous actions are refused outright. |
| "What if the internet is down?" | Local model + Home Assistant keep working on the LAN; only cloud model calls stop. |
| "Can it run my whole office?" | Up to ~50 people per site; above that we split the audit store. |
| "What about ChatGPT/Claude?" | They can use it too — Steward's tools are MCP, so any MCP client can call them. |

---

## Biometric consent form (template — have counsel review)

> **Consent to voice identification**
>
> I, ______________________, agree that **<company>** may record short voice
> samples from me and compute a numerical voice embedding so that the assistant
> at **<site>** can recognise me and personalise its responses.
>
> I understand that:
> 1. The embedding is stored on the local device at the site, not in any cloud
>    service, and no audio recordings are kept after enrolment.
> 2. It is used only for personalisation and for deciding which profile to use —
>    not for access control to locks, alarms, payments or accounts.
> 3. I can withdraw consent at any time by asking **<company>** or the site
>    owner, and my embedding will be deleted within 7 days.
> 4. Records are retained for the duration of the service and deleted on
>    termination, subject to the site's audit-retention policy.
>
> Signature: ____________________  Date: __________
> Guardian (if under 18): ____________________

Keep signed copies. In Illinois, BIPA also requires a **written retention and
destruction policy** — the paragraph above plus the audit retention setting is
the starting point, not a substitute for legal review.

---

## White-label and franchising

1. Fork the repo, change `site.name` defaults, the README title, and the
   installer URLs (`STEWARD_REPO`).
2. Keep the MIT notice in `LICENSE`; add your own `NOTICE` file.
3. Ship a private PyPI index or a signed wheel so clients get updates from you.
4. Charge for the update channel — that is the recurring revenue, not the model
   key.
5. Never let two clients share a daemon, a token, or a model key.

---

## Support boundaries to state up front

* Supported: the shipped actions in this README, Home Assistant entities the
  client exposes, the browsers/apps listed in their config.
* Best effort: third-party MCP servers, custom scenes, unusual hubs.
* Not supported: unlocking/alarm/payments (by design), arbitrary GUI automation
  without a computer-use MCP server, multi-tenant hosting.
