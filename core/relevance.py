
import re
import math

STOP_WORDS = {
    "the", "a", "an", "is", "are", "was", "were",
    "i", "you", "we", "they", "it", "this", "that",
    "to", "of", "in", "on", "for", "and", "or",
    "but", "with", "what", "when", "where", "why",
    "how", "should", "could", "would", "can", "do",
    "does", "did", "my", "your", "our", "me", "us",
    "tell", "about", "please", "explain"
}

RECENT_WEIGHT = 0.15
MIN_RELEVANCE = 0.06

RECENT_WORDS = {
    "recently", "recent", "latest", "earlier",
    "yesterday", "previously", "before"
}

CODE_START = re.compile(
    r"^\s*(cd|ls|pwd|python|pip|git|import|from|"
    r"def|class|print|nano|cat|sed)\b",
    re.IGNORECASE
)


def get_keywords(text):
    words = set(re.findall(r"[a-z0-9_]{2,}", text.lower()))
    return words - STOP_WORDS


def is_code_like(text):
    lines = text.strip().splitlines()

    if not lines:
        return False

    code_lines = sum(
        1 for line in lines
        if CODE_START.search(line)
    )

    return code_lines / len(lines) >= 0.5


def relevance_score(exchange, keywords):
    if not keywords:
        return 0

    user_text = " ".join(
        m["content"] for m in exchange
        if m["role"] == "user"
    )

    assistant_text = " ".join(
        m["content"] for m in exchange
        if m["role"] == "assistant"
    )

    user_words = get_keywords(user_text)
    assistant_words = get_keywords(assistant_text)

    user_overlap = len(user_words & keywords)
    assistant_overlap = len(assistant_words & keywords)

    user_score = user_overlap / math.sqrt(
        max(len(user_words), 1) * len(keywords)
    )

    assistant_score = assistant_overlap / math.sqrt(
        max(len(assistant_words), 1) * len(keywords)
    )

    score = (1.4 * user_score) + (0.35 * assistant_score)

    # Reward exchanges containing the complete topic.
    if keywords.issubset(user_words):
        score += 0.45

    # Reduce the influence of terminal commands and code fragments.
    if is_code_like(user_text):
        score *= 0.2

    return score


def build_exchanges(messages):
    exchanges = []
    current = []

    for message in messages:
        if message["role"] == "user":
            if current:
                exchanges.append(current)

            current = [message]

        elif message["role"] == "assistant":
            if current:
                current.append(message)
                exchanges.append(current)
                current = []

    if current:
        exchanges.append(current)

    return exchanges


def select_relevant_history(
    messages,
    question,
    max_messages=8,
    recent_pairs=None
):
    if not isinstance(messages, list):
        return []

    clean = [
        message for message in messages
        if isinstance(message, dict)
        and message.get("role") in ("user", "assistant")
        and isinstance(message.get("content"), str)
        and message["content"].strip()
    ]

    exchanges = build_exchanges(clean)

    if not exchanges:
        return []

    pair_limit = max(1, max_messages // 2)
    keywords = get_keywords(question)

    # Keep recent exchanges for recent-history questions.
    if recent_pairs is None:
        question_words = set(
            re.findall(r"[a-z0-9_]{2,}", question.lower())
        )

        if question_words & RECENT_WORDS:
            recent_count = 2
        elif len(keywords) <= 1:
            recent_count = 1
        else:
            recent_count = 0
    else:
        recent_count = max(0, recent_pairs)

    recent_count = min(
        recent_count, pair_limit, len(exchanges)
    )

    recent = exchanges[-recent_count:] if recent_count else []
    older = exchanges[:-recent_count] if recent_count else exchanges

    ranked = []
    total = max(len(older), 1)

    for index, exchange in enumerate(older):
        score = relevance_score(exchange, keywords)

        recency = (index + 1) / total

        final_score = score * (
            (1 - RECENT_WEIGHT) + RECENT_WEIGHT * recency
        )

        if final_score >= MIN_RELEVANCE:
            ranked.append((final_score, index, exchange))

    ranked.sort(key=lambda item: item[0], reverse=True)

    available = max(0, pair_limit - recent_count)

    selected_older = [
        item[2] for item in ranked[:available]
    ]

    selected = selected_older + recent

    # If nothing matched, retain the latest exchange as a fallback.
    if not selected:
        selected = exchanges[-1:]

    # Relevance ranking is not chronological: restore conversation order
    # before the history is shown to the model.
    positions = {id(exchange): index for index, exchange in enumerate(exchanges)}
    selected.sort(key=lambda exchange: positions[id(exchange)])

    # Trim whole exchanges from the oldest end so a user turn is never
    # separated from its reply, then drop any leading orphan reply.
    budgeted = []
    used = 0
    for exchange in reversed(selected):
        if used + len(exchange) > max_messages:
            break
        budgeted = [message.copy() for message in exchange] + budgeted
        used += len(exchange)

    if not budgeted:
        # A single exchange larger than the budget: keep its user turn.
        budgeted = [selected[-1][0].copy()]

    while budgeted and budgeted[0]["role"] != "user":
        budgeted.pop(0)

    return budgeted
