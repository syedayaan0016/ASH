"""Tests for the reusable skill library (load-on-demand)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.skills import VALID_CLIENTS, load_index, match_skills


def test_skills_index_loads():
    skills = load_index()
    assert skills
    assert "code-review" in skills
    assert "security-audit" in skills
    assert "tdd" in skills
    assert "context7-docs" in skills
    assert "web-research" in skills
    assert "anti-ia-detection" in skills
    assert "git-flow" in skills
    assert "design-taste" in skills
    assert "design-direction" in skills
    assert "design-critique" in skills
    assert "design-unslop" in skills
    assert "design-canvas" in skills


def test_skill_fields_secret_free():
    skills = load_index()
    for skill in skills.values():
        text = str(skill.to_dict())
        assert "sk-" not in text
        assert "API_KEY" not in text
        assert "${" not in text
        assert skill.load_on_demand is True
        assert skill.license


def test_skill_compatibility_clients():
    skills = load_index()
    for skill in skills.values():
        for client in skill.compatibility:
            assert client in VALID_CLIENTS


def test_match_skills_ranks_security_review():
    ids = [skill.id for skill in match_skills(
        "review my code for security vulnerabilities", limit=3)]
    assert "security-audit" in ids


def test_match_skills_design_query():
    ids = [skill.id for skill in match_skills(
        "design a landing page with better typography and layout")]
    assert any(skill_id.startswith("design-") for skill_id in ids)


def test_match_skills_no_overlap_returns_empty():
    assert match_skills("zzz qqq") == []


def test_match_skills_is_deterministic_and_limited():
    query = "test driven development for a backend api"
    first = [skill.id for skill in match_skills(query, limit=2)]
    second = [skill.id for skill in match_skills(query, limit=2)]
    assert first == second
    assert 0 < len(first) <= 2
    assert match_skills(query, limit=0) == []


def test_skills_cli_prints_ranked_matches(capsys):
    from shared.skills.__main__ import main
    assert main(["security", "audit", "--limit", "2"]) == 0
    out = capsys.readouterr().out
    assert "security-audit" in out
    assert main(["zzz", "qqq"]) == 0
    assert "no matching skill" in capsys.readouterr().out


def test_skills_cli_json(capsys):
    import json
    from shared.skills.__main__ import main
    assert main(["design", "typography", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert isinstance(payload, list) and payload
    assert {"id", "name", "license"} <= set(payload[0])
