---
name: personal-accounts
description: Open a URL, service or desktop app in the right person's own browser profile and accounts, and never in someone else's.
version: 1.0.0
metadata:
  hermes:
    tags: [browser, accounts, youtube, spotify, desktop]
    category: media
---

# Personal accounts

Each person has their own browser profile, their own Google and YouTube logins
and their own app list. "Open my YouTube" means *their* YouTube, in *their*
window — not a second tab in whatever profile happens to be open.

## The order that matters

1. `who_is_here` first. Opening an account as the wrong person is the one
   mistake that is awkward to undo, so it is also the one place where Steward
   insists on a confident identity.
2. If `decision` is not `confident`, stop and ask ("it's me" → `confirm_person`).
   Never pick the most likely person and continue.
3. `list_accounts` when the person asks "which account is this?" — it returns
   labels and emails only, never tokens or cookies.
4. Then open it:

| Ask | Tool | Notes |
|---|---|---|
| "open my YouTube" | `open_url_as` | uses that person's profile; needs a confident identity |
| "open Priya's Spotify" | `open_service_as` | medium risk: allowed, but it is logged with the target person |
| "launch Figma" | `open_app` | the app must be in that person's `apps` list |

## Hard rules

* Never read a password, cookie, token or session file. `list_accounts` is the
  only account tool, and it returns labels.
* Never open a service *as someone else* unless the request named that person
  ("open Priya's Spotify" is fine; "open Spotify" is the current person).
* Never send a message, post, comment or purchase as anyone — `accounts.send`
  and payments are hard-denied. Explain the refusal and point at the person's own
  browser.
* A guest has no accounts: `open_service_as` for a guest is a refusal by design.
* One browser profile per person is what makes this safe. Do not open a URL in
  the default profile to "save time" — that is how one person's session leaks
  into another's.

## Desktop apps

`open_app` only launches apps listed for that person (`apps:` in
`steward.yaml`). If the app is not listed, say which apps are, and let the
person add it — do not launch an arbitrary binary, and never a shell.
