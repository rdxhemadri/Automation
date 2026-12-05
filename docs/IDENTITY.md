# Identity: signals, maths, thresholds, privacy

## The claim, stated honestly

Steward answers **"who is most likely here right now, and how sure are we?"** —
not "who is authenticated". Those are different products. Authentication needs
liveness detection, anti-replay and a security certification; personalisation
needs to be right most of the time and to fail safe. Steward does the second,
and refuses dangerous actions outright so the first never becomes necessary.

Three rules follow from that and are enforced in code:

1. A **single** signal never decides anything.
2. **Behaviour alone can never be `confident`** (`WEAK_EVIDENCE_CAP`).
3. Account/profile switching requires a **strong** signal
   (`voice`, `explicit`, or a `face` signal posted by a sensor you add), not a
   plausible one.

<img src="assets/fusion.svg" alt="Evidence decays by half every 90 seconds; confidence rises with the margin over the runner-up" width="880">

---

## Signals

| Kind | Source | Weight | Strength | Typical score |
|---|---|---|---|---|
| `explicit` | Person says "it's me" / UI button | 3.2 | strong | 0.99 |
| `voice` | ECAPA-TDNN embedding vs enrolled centroid | 2.4 | strong | 0.6–0.97 |
| `face` | **No built-in matcher** — a custom sensor may post one | 2.2 | strong (reserved) | — |
| `os_session` | Active console login (`quser`, `/dev/console`, `loginctl`) | 1.7 | medium | 0.95 |
| `device` | Phone/watch/BLE token reported by a presence sensor | 1.2 | medium | 0.8–0.95 |
| `app_usage` | Laplace-smoothed (person, app, hour) history | 0.7 | weak | 0.2–0.8 |
| `calendar` | "This meeting is yours" | 0.4 | weak | 0.5–0.9 |

Weights are **not** probabilities: they are multipliers on log-odds. They live
in `steward.yaml → identity.weights` because a client with a noisy microphone
may want voice worth less than a client with a good array mic.

---

## Fusion

For each person `p` and signal kind `k`:

```
s_p     = clamp(score of p for kind k, 0.02, 0.98)
rival   = max( max(score of every other person), 1 - s_p, 0.02 )
Δ_p,k   = w_k · ln(s_p / rival) · 0.5^(age / half_life)
L_p     = Σ_k Δ_p,k          (capped at 1.6 if p has no strong kind)
```

Then:

```
evidence   = sigmoid(max_p L_p)
margin     = max_p L_p − second_best L_p
confidence = sigmoid(max_p L_p) · sigmoid(margin)
```

Why each piece exists:

* **`ln(s/rival)`** makes two plausible people cancel. A model that says "80 %
  Arjun, 78 % Priya" should produce *no* answer, and it does.
* **`1 − s_p` as a rival** stops a single unopposed signal from claiming
  certainty. Saying "90 % Arjun" also says "10 % someone else", and that 10 %
  is what the ratio divides by.
* **`0.5^(age/half_life)`** means evidence from two half-lives ago counts 25 %.
  With the default 90 s, a voice print from five minutes ago contributes almost
  nothing.
* **`WEAK_EVIDENCE_CAP`** is the safety property: habits rank, they do not
  decide.

### Decision thresholds

| Condition | Decision |
|---|---|
| `max L < candidate_floor (1.0)` | `unknown` |
| `L ≥ 2.0` **and** `margin ≥ 1.5` **and** a strong kind is present | `confident` |
| `margin < 0.8` but `L ≥ 1.0` | `ambiguous` (no person returned) |
| otherwise | `candidate` |

`candidate` is useful for *suggesting* ("shall I put on Arjun's playlist?") and
useless for switching accounts — `ActionExecutor.IDENTITY_GATED` refuses that
until the decision is `confident`.

### Worked example

Arjun speaks (voice 0.93) and his phone is on the network (device 0.90), both 5 s
old. Priya is enrolled but produced nothing.

```
voice : ln(0.93 / 0.07) = 2.59 → × 2.4 × 0.5^(5/90)=0.962 → +5.98
device: ln(0.90 / 0.10) = 2.20 → × 1.2 × 0.962            → +2.54
L_arjun = 8.52      L_priya = 0
evidence = 0.9998   margin = 8.52   confidence ≈ 0.9998  → confident
```

Now the same day with only a behaviour prior of 0.95 for Arjun:

```
app_usage: ln(0.95 / 0.05) = 2.94 → × 0.7                            → +2.06
cap at WEAK_EVIDENCE_CAP                                             → 1.6
decision = candidate   (margin 1.6 ≥ 0.8, but no strong kind)        → never switches
```

---

## Enrolment protocol

Voice quality is determined at enrolment, not at inference.

1. **Where the microphone is.** Enrol in the room where the assistant listens,
   at normal speaking distance. A laptop-mic enrolment will not work on a
   kitchen array.
2. **3–8 clips, 3–10 s each**, read or spontaneous, different sentences,
   including one at a slightly different distance.
3. **Avoid** music, fans, TV, and other voices in the clip.
4. **Verify:** `steward doctor --voice` and the separation printed by
   `VoiceMatcher`; a centroid cosine above ~0.85 between two people means the
   threshold must go up or they are too similar for this microphone.
5. **Re-enrol** after moving the microphone, changing rooms, or when the
   customer reports `ambiguous` decisions.

Thresholds: default `0.72` cosine (close-talk). Far-field: lower it, but verify
with real clips — a lower threshold trades false accepts for fewer retries, and
in a household of three that trade is usually worth it.

Retention: only the centroid embedding is stored (`enrollments` table). Clips
are read, embedded, and discarded. `steward` never records audio in the
background; a separate STT/voice pipeline (Hermes voice mode, Home Assistant
Assist) must send clips to `/v1/signals/voice`.

---

## Failure modes and what the product does

| Situation | Behaviour |
|---|---|
| Nobody enrolled for voice | Voice signals are skipped; behaviour + device + OS session still work, capped at `candidate` |
| Two people sound alike | Low margin → `ambiguous` → the agent asks; accounts never switch |
| Person has a cold | Lower score, same decay → likely `candidate`; explicit confirmation available |
| TV/YouTube playing someone's voice | A stray voice signal can lift that person; mitigated by device/OS evidence and short half-life. Document as a known limitation |
| Shared family login | OS session evidence is one input, not the answer |
| Person without a phone | Device signals absent; voice carries it |
| Guest brings a phone on the network | Device tokens are per-person and configured, never inferred from MACs |

---

## Privacy and the law (not legal advice)

Voice embeddings (and any face embeddings a custom sensor adds) used to single
someone out are **biometric data**:

* **GDPR** treats biometric data processed for unique identification as a
  special category (Art. 9) — it needs explicit consent or another Art. 9 basis,
  plus transparency and a DPIA for employee monitoring in most EU jurisdictions.
* **Illinois BIPA** requires written consent before collection and a **written
  retention/destruction policy**; violations carry statutory damages per
  violation, which is why US offices deserve a lawyer's review before enrolment.
* **CCPA/CPRA** gives California residents deletion and disclosure rights.

What Steward does to make compliance tractable:

1. **Local-only processing.** Embeddings are computed on the customer's machine
   and stored in SQLite. No biometric data is sent to Steward, to a model
   provider, or to any cloud service.
2. **No raw audio retention.** `enroll_voice` reads clips, computes a centroid,
   and stores 192 floats.
3. **Deletion.** `db.delete_embedding(conn, person)` removes a person's vector;
   `identity.forget` is classified HIGH risk and requires confirmation.
4. **Audit.** Every decision and action is timestamped in `audit` with a configurable
   retention (`server.audit_retention_days`, default 90).
5. **Consent capture is the reseller's job.** Ship the consent form in
   `docs/COMMERCIAL.md` and keep a signed copy per person. Do not enrol a
   household member who has not signed.

Never claim "GDPR compliant" as a property of software. Claim the mechanics
(local processing, deletion, retention, audit) and let the client's counsel
conclude.
