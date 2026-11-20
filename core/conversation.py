import re


REFERENCE_PATTERNS = [
    r"\bit\b",
    r"\bthat\b",
    r"\bthis\b",
    r"\bthey\b",
    r"\bthem\b",
    r"\bthose\b",
    r"\bthese\b",
    r"\bhe\b",
    r"\bshe\b",
    r"\bthe same\b",
    r"\bthe other\b",
    r"\bthe first\b",
    r"\bthe second\b",
    r"\bwhat about\b",
    r"\bhow about\b",
    r"\bcontinue\b",
    r"\bgo on\b",
    r"\bexplain more\b",
    r"\btell me more\b",
    r"\band then\b",
]

REFERENCE_REGEX = re.compile(
    "|".join(REFERENCE_PATTERNS),
    re.IGNORECASE
)


def get_last_user_message(messages):
    if not isinstance(messages, list):
        return ""

    for message in reversed(messages):
        if (
            isinstance(message, dict)
            and message.get("role") == "user"
            and isinstance(message.get("content"), str)
        ):
            return message["content"].strip()

    return ""


def is_likely_follow_up(question, messages):
    if not isinstance(question, str):
        return False

    question = question.strip()

    if not question:
        return False

    previous_message = get_last_user_message(messages)

    if not previous_message:
        return False

    if REFERENCE_REGEX.search(question):
        return True

    words = re.findall(r"[a-z0-9']+", question.lower())

    if len(words) == 1 and words[0] in ("why", "how"):
        return True

    continuation_starters = (
        "and", "but", "also", "so", "then"
    )

    if (
        len(words) <= 5
        and words
        and words[0] in continuation_starters
    ):
        return True

    return False
