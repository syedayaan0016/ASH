import re

try:
    from core.relevance import get_keywords as _get_keywords
except Exception:  # noqa: BLE001
    def _get_keywords(text):
        return set(re.findall(r"[a-z0-9_]{2,}", (text or "").lower()))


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
    r"\bthe last one\b",
    r"\bthe previous\b",
    r"\bwhat about\b",
    r"\bhow about\b",
    r"\bcontinue\b",
    r"\bgo on\b",
    r"\bexplain more\b",
    r"\btell me more\b",
    r"\band then\b",
    r"\bwhy so\b",
    r"\bhow so\b",
    r"\bwhat do you mean\b",
    r"\byou mean\b",
    r"\bmore detail\b",
    r"\belaborate\b",
    r"\bexpand on\b",
    r"\bsummar(?:y|ise|ize)\b",
    r"\brepeat\b",
    r"\bmentioned\b",
    r"\bcompare\b",
]

# Question openers that are follow-ups only when the rest of the question
# carries little new content (see is_likely_follow_up).
_ELLIPTICAL_STARTERS = {"why", "how", "which", "what", "really"}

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


def _last_content(messages, role):
    if not isinstance(messages, list):
        return ""

    for message in reversed(messages):
        if (
            isinstance(message, dict)
            and message.get("role") == role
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

    # Elliptical question ("why?", "which one?", "how come?"): a question
    # opener plus at most one content word adds little new topic of its own,
    # so it most likely refers to what was just discussed.
    content_words = [w for w in words if w not in _STOP and w not in _ELLIPTICAL_STARTERS]
    if (
        words
        and words[0] in _ELLIPTICAL_STARTERS
        and len(words) <= 3
        and len(content_words) <= 1
    ):
        return True

    # Heuristic: short question with strong keyword overlap to the previous
    # user message or the assistant's last reply is likely a follow-up.
    if len(words) <= 6 and len(words) > 0:
        question_keywords = _get_keywords(question)
        previous_keywords = _get_keywords(previous_message)
        reply_keywords = _get_keywords(_last_content(messages, "assistant"))

        overlap = len(question_keywords & (previous_keywords | reply_keywords))
        if overlap >= 2:
            return True
        if overlap >= 1 and any(w in {"it", "that", "this", "they", "them"} for w in words):
            return True

    return False


_DECISION_MARKERS = (
    "we decided",
    "we'll use",
    "we will use",
    "let's use",
    "lets use",
    "going with",
    "prefer",
    "chose",
    "chosen",
)

_STOP = {
    "the", "a", "an", "is", "are", "was", "were", "i", "you", "we", "they",
    "it", "this", "that", "to", "of", "in", "on", "for", "and", "or", "but",
    "with", "what", "when", "where", "why", "how", "should", "could", "would",
    "can", "do", "does", "did", "my", "your", "our", "me", "us", "tell",
    "about", "please", "explain",
}


def _words(text):
    return re.findall(r"[a-z0-9_]{2,}", (text or "").lower())


def sanitize_context_text(text, limit=80):
    """Normalise user-derived context text before prompt injection.

    Removes control characters and collapses whitespace so extracted
    decisions cannot inject newlines or terminal escape sequences into the
    system prompt. The result is always bounded by ``limit``.
    """
    if not isinstance(text, str):
        return ""

    cleaned = "".join(
        char for char in text
        if char in "\t\n\r" or ord(char) >= 32
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:limit].strip()


def extract_topic_keywords(messages, limit=5):
    """Return up to ``limit`` topic keywords from the last few user messages."""
    if not isinstance(messages, list):
        return []
    user_texts = [
        m.get("content", "")
        for m in messages
        if isinstance(m, dict) and m.get("role") == "user"
        and isinstance(m.get("content"), str)
    ][-3:]
    freq = {}
    for text in user_texts:
        for kw in _get_keywords(text):
            if kw in _STOP:
                continue
            freq[kw] = freq.get(kw, 0) + 1
    ranked = sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))
    return [kw for kw, _ in ranked[:limit]]


def extract_decisions(messages, limit=3):
    """Extract short decision phrases from user messages (conservative)."""
    if not isinstance(messages, list):
        return []
    results = []
    seen = set()
    for m in messages:
        if not (isinstance(m, dict) and m.get("role") == "user"
                and isinstance(m.get("content"), str)):
            continue
        text = m["content"]
        lower = text.lower()
        for marker in _DECISION_MARKERS:
            idx = lower.find(marker)
            if idx == -1:
                continue
            start = idx + len(marker)
            tail = text[start:].strip(" :,-")
            # take up to first sentence boundary
            for sep in (".", "!", "?", "\n"):
                pos = tail.find(sep)
                if pos != -1:
                    tail = tail[:pos]
            tail = tail.strip(" :,-")
            if not tail:
                continue
            tokens = [t for t in _words(tail) if t not in _STOP]
            if not tokens:
                continue
            phrase = sanitize_context_text(tail, limit=80)
            key = phrase.lower()
            if key in seen:
                continue
            seen.add(key)
            results.append(phrase)
            if len(results) >= limit:
                return results
    return results


def _keyword_overlap(a, b):
    return len(_get_keywords(a) & _get_keywords(b))
