import logging

from automation.llm_providers import chat as _llm_chat
from automation.llm_providers import extract_json, normalize_code, sanitize_error
from automation.safety import PROJECT_ROOT

logger = logging.getLogger("ash.ai_planner")


def ask_llm(prompt, provider=None):
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Prompt cannot be empty.")

    messages = [
        {
            "role": "system",
            "content": (
                "You are ASH's software development planner. "
                "Be accurate, concise and security-conscious. "
                "Never claim code was tested unless it was."
            ),
        },
        {"role": "user", "content": prompt},
    ]

    try:
        return _llm_chat(messages, provider=provider).strip()
    except Exception as error:  # noqa: BLE001 - preserve legacy contract
        raise RuntimeError(sanitize_error(error)) from error


# Backward-compatible alias: explicitly selects Groq (previous behaviour).
def ask_groq(prompt):
    return ask_llm(prompt, provider="groq")


def plan_task(title, description="", provider=None):
    """Ask the best available provider for a structured development plan.

    Returns a list of step dictionaries: {title, description, filename?}.
    Falls back to a single step when the provider's reply is not JSON.
    """
    prompt = (
        "Plan a small, safe Python change for this task.\n"
        f"Task: {title}\n"
        f"Description: {description}\n\n"
        "Return ONLY a JSON array of steps. Each step is an object with keys "
        '"title", "description" and optional "filename" (a path under '
        'automation/proposals/). Do not include prose or markdown.'
    )

    messages = [
        {
            "role": "system",
            "content": (
                "You are ASH's software development planner. "
                "Be accurate, concise and security-conscious. "
                "Never claim code was tested unless it was."
            ),
        },
        {"role": "user", "content": prompt},
    ]

    try:
        reply = _llm_chat(messages, provider=provider)
    except Exception as error:  # noqa: BLE001
        logger.warning("Planner LLM call failed: %s", sanitize_error(error))
        reply = ""

    plan = extract_json(reply)
    if not isinstance(plan, list) or not plan:
        return [{"title": title, "description": description}]

    steps = []
    for item in plan:
        if not isinstance(item, dict):
            continue
        step_title = str(item.get("title") or title).strip()
        step_description = str(item.get("description") or description).strip()
        step = {"title": step_title, "description": step_description}
        filename = item.get("filename")
        if isinstance(filename, str) and filename.strip():
            step["filename"] = filename.strip()
        steps.append(step)

    return steps or [{"title": title, "description": description}]


def draft_code(task_title, task_description):
    prompt = (
        "Draft a Python code proposal for this task.\n"
        f"Task: {task_title}\n"
        f"Description: {task_description}\n\n"
        "Return Python source code only. Do not execute it. "
        "Do not access credentials, environment files, or personal data."
    )

    return normalize_code(ask_llm(prompt))
