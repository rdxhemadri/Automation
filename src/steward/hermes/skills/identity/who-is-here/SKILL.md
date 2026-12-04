---
name: who-is-here
description: Decide who is present from voice, device, OS session and habit signals, explain the evidence, and never guess an account switch.
version: 1.0.0
metadata:
  hermes:
    tags: [identity, confidence, privacy, explainability]
    category: identity
---

# Who is here

Identity is a decision with evidence, not a vibe. Steward fuses signals
(voice, device presence, OS login, habit) into three answers:

| decision | meaning | what you may do |
|---|---|---|
| `confident` | one person, clearly ahead | personalised tools, that person's accounts |
| `candidate` | probably one person, not enough evidence | ask a confirming question first |
| `unknown` | no usable evidence, or a tie | read-only tools, ask who it is |

## Reading the answer

`who_is_here` returns `person`, `decision`, `confidence`, `evidence` and the
contributions that produced them. Weights matter: an `explicit` "it's me" is
worth far more than one app launch, and old signals decay (a 90-second
half-life). Behaviour alone can rank people; it can never declare one.

## What to do with each decision

* `confident` — continue. Say who you think it is once ("Arjun"), then act.
* `candidate` — ask one short question: "Priya, or is it Arjun?" or "say a
  sentence so I can hear you". Then `confirm_person` with the answer. Do not
  open accounts, mail, files or messages on a candidate.
* `unknown` — ask who is speaking, then `confirm_person`. Guest mode is
  read-mostly and never switches accounts.

## Explaining it

`explain_identity` returns the same contributions in words. Use it when someone
asks "how do you know?" — name the signals ("your phone was on the network and
you unlocked the laptop 40 seconds ago"), not scores or embeddings.

Never read a voice print, embedding or biometric score aloud; never store a
recording yourself. Retention is the person's: `steward privacy export|delete`
is the answer to "forget me", and deletion removes the prints, the profile's
memory and the audit rows that name them.

## The one rule

If you are not sure, ask. A wrong account is worse than a slow answer, and the
whole point of the three-level decision is that "probably" is never acted on.
