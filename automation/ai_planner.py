import os
import requests
from dotenv import load_dotenv

from automation.safety import PROJECT_ROOT

load_dotenv(PROJECT_ROOT / ".env")

API_KEY = os.getenv("GROQ_API_KEY")
MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
API_URL = "https://api.groq.com/openai/v1/chat/completions"


def ask_groq(prompt):
    if not API_KEY:
        raise RuntimeError("GROQ_API_KEY is not configured.")

    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Prompt cannot be empty.")

    response = requests.post(
        API_URL,
        headers={
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are ASH's software development planner. "
                        "Be accurate, concise and security-conscious. "
                        "Never claim code was tested unless it was."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
        },
        timeout=30,
    )

    if response.status_code != 200:
        raise RuntimeError(
            f"Groq request failed with HTTP {response.status_code}."
        )

    data = response.json()
    content = data["choices"][0]["message"]["content"]

    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Groq returned an empty response.")

    return content.strip()


def normalize_code(content):
    """Convert AI output into clean Python source."""
    if not isinstance(content, str):
        raise TypeError("AI response must be text.")

    content = content.strip()

    # Convert escaped line breaks into real line breaks.
    if "\\n" in content and "\n" not in content:
        content = content.replace("\\r\\n", "\n")
        content = content.replace("\\n", "\n")

    lines = content.splitlines()

    # Remove Markdown code fences.
    if lines and lines[0].strip().startswith("```"):
        lines = lines[1:]

    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]

    return "\n".join(lines).strip()


def draft_code(task_title, task_description):
    prompt = (
        "Draft a Python code proposal for this task.\\n"
        f"Task: {task_title}\\n"
        f"Description: {task_description}\\n\\n"
        "Return Python source code only. Do not execute it. "
        "Do not access credentials, environment files, or personal data."
    )

    return normalize_code(ask_groq(prompt))
