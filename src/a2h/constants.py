"""Constants shared by the A2H reference implementation."""

PROTOCOL_VERSION = "a2h/0.1"

ROLES = ("recruiter", "candidate")
ROLE_INTENT_KIND = {"recruiter": "job", "candidate": "candidate"}

MESSAGE_TYPES = (
    "match.propose",
    "match.respond",
    "disclosure.request",
    "disclosure.respond",
    "disclosure.revoke",
    "evidence.share",
    "dialogue.message",
    "introduce.propose",
    "introduce.respond",
    "contact.share",
    "session.close",
)

PURPOSES = (
    "matching",
    "interview_coordination",
    "offer_discussion",
    "compliance_check",
)

CHANNELS = ("email", "phone", "im")

ACTIVE_STATES = ("negotiating", "introduced")

# Protocol-level disclosure guardrails. contact.* is never available through
# generic disclosure; identity.* and compensation.* grants require a human
# authorization receipt even when a standing policy would allow them.
CONTACT_NAMESPACE = "contact"
HUMAN_ONLY_NAMESPACES = ("identity", "compensation")
