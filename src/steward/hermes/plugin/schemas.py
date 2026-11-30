"""Tool schemas shown to the model by the native Hermes plugin."""

STEWARD_WHO = {
    "name": "steward_who",
    "description": (
        "Ask the Steward identity service who is present right now. Returns "
        "decision (confident/candidate/ambiguous/unknown), confidence and the "
        "person's profile, apps and account labels. Call this before any "
        "personalised action."
    ),
    "parameters": {"type": "object", "properties": {}, "required": []},
}

STEWARD_PERSON = {
    "name": "steward_person",
    "description": "Look up one person's configured profile (apps, accounts, browser profiles).",
    "parameters": {
        "type": "object",
        "properties": {
            "person_id": {"type": "string", "description": "Person id; omit for the current person."}
        },
        "required": [],
    },
}

STEWARD_ACT = {
    "name": "steward_act",
    "description": (
        "Ask Steward to perform an authorised action (home.control, home.read, "
        "home.scene, desktop.open_url, desktop.switch_account, desktop.open_app, "
        "accounts.list, identity.confirm). Steward applies policy and auditing; "
        "it may refuse or ask for human confirmation."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "Action name, e.g. home.control"},
            "args": {
                "type": "object",
                "description": "Action arguments, e.g. {\"entity_id\": \"light.kitchen\", \"state\": \"off\"}",
                "additionalProperties": True,
            },
        },
        "required": ["action"],
    },
}

ALL = [STEWARD_WHO, STEWARD_PERSON, STEWARD_ACT]
