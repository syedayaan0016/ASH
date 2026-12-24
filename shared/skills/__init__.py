"""Reusable skill library for ASH's shared multi-agent ecosystem.

Skills are load-on-demand: nothing is activated unless a task matches its
description. Each skill is a secret-free, client-agnostic definition with a
native-format hint per client (OpenCode skill markdown, Codex/Claude via the
shared prompt form). No skill executes code or calls a model by itself.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parent
INDEX_PATH = SKILLS_DIR / "skills_index.json"

VALID_CLIENTS = frozenset({"opencode", "codex", "claude_code", "ash"})


class SkillError(ValueError):
    """Invalid skill definition."""


@dataclass(frozen=True)
class Skill:
    id: str
    name: str
    description: str
    license: str
    compatibility: dict       # client -> suitability note
    source: str               # repository / origin
    source_ref: str           # exact file or path
    native_format: dict       # client -> native skill artifact hint
    load_on_demand: bool = True
    version: str = "0.1.0"

    def to_dict(self):
        return {
            "id": self.id, "name": self.name, "description": self.description,
            "license": self.license, "compatibility": self.compatibility,
            "source": self.source, "source_ref": self.source_ref,
            "native_format": self.native_format,
            "load_on_demand": self.load_on_demand, "version": self.version,
        }


def load_index():
    try:
        data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SkillError(f"cannot load skills index {INDEX_PATH.name}: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("skills"), list):
        raise SkillError("skills index must be an object with a skills list")
    skills = []
    for item in data["skills"]:
        if not isinstance(item, dict):
            continue
        skills.append(Skill(
            id=str(item.get("id", "")),
            name=str(item.get("name", "")),
            description=str(item.get("description", "")),
            license=str(item.get("license", "")),
            compatibility=item.get("compatibility") or {},
            source=str(item.get("source", "")),
            source_ref=str(item.get("source_ref", "")),
            native_format=item.get("native_format") or {},
            load_on_demand=bool(item.get("load_on_demand", True)),
            version=str(item.get("version", "0.1.0")),
        ))
    return {s.id: s for s in skills if s.id}


_WORD = re.compile(r"[a-z0-9][a-z0-9+#.-]*")
_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "for", "to", "of", "in", "on", "with",
    "without", "when", "use", "using", "it", "its", "this", "that", "is",
    "are", "be", "by", "as", "from", "at", "into", "not", "never", "no",
    "every", "any", "all", "so", "then", "than", "but", "if", "only",
    "also", "can", "cannot", "may", "must", "should", "will", "would",
    "each", "one", "per", "via", "your", "you", "my", "me", "we", "our",
})


def _terms(text: str) -> set[str]:
    return {word for word in _WORD.findall(text.lower())
            if len(word) > 1 and word not in _STOPWORDS}


def match_skills(query: str, skills: dict | None = None, limit: int = 5) -> list:
    """Rank load-on-demand skills against a task description.

    Model-free and deterministic: token overlap with the skill id, name and
    description, with id/name hits weighted above description hits. Skills with
    no overlap are never returned, so an unrelated task selects nothing.
    """
    if limit < 1:
        return []
    catalogue = load_index() if skills is None else skills
    wanted = _terms(query)
    if not wanted:
        return []
    ranked = []
    for skill in catalogue.values():
        identity = _terms(f"{skill.id} {skill.name}")
        description = _terms(skill.description)
        overlap = wanted & (identity | description)
        if not overlap:
            continue
        score = len(overlap) + 2 * len(wanted & identity)
        ranked.append((score, skill.id, skill))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [skill for _, _, skill in ranked[:limit]]


__all__ = ["INDEX_PATH", "SKILLS_DIR", "VALID_CLIENTS", "Skill", "SkillError",
           "load_index", "match_skills"]
