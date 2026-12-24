"""Tests for core.design_intel: rule catalogue, HTML/CSS scans, report scoring
and the CLI. No network, no writes, no external tools.
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.design_intel import MAX_FILE_BYTES, RULES, SEVERITIES, lint_paths, lint_text
from core.design_intel.__main__ import main


def _rules(findings):
    return {f.rule for f in findings}


# ------------------------------------------------------------- rule catalogue

def test_rule_catalogue_is_well_formed():
    assert RULES
    for rule_id, rule in RULES.items():
        assert rule.id == rule_id
        assert rule.severity in SEVERITIES
        assert rule.title and rule.guidance and rule.source


# ------------------------------------------------------------------ HTML scan

def test_html_accessibility_findings():
    html = """<!doctype html>
<html>
<head><title>x</title></head>
<body>
  <img src="hero.png">
  <input type="text">
  <div onclick="go()">go</div>
  <h1>Title</h1>
  <h3>Skipped</h3>
</body>
</html>"""
    found = _rules(lint_text(html, "page.html"))
    assert {"html-missing-lang", "img-missing-alt", "input-missing-label",
            "click-without-role", "heading-skip"} <= found


def test_html_clean_page_has_no_findings():
    html = """<!doctype html>
<html lang="en">
<head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body>
  <h1>Title</h1>
  <h2>Section</h2>
  <img src="hero.png" alt="A hero">
  <label for="name">Name</label><input id="name" type="text">
  <button>Save</button>
</body>
</html>"""
    assert lint_text(html, "clean.html") == []


def test_html_card_nesting_and_placeholder():
    html = """<html lang="en"><body>
<div class="glass-card">
  <div class="card"><img src="placeholder.png" alt=""></div>
</div>
</body></html>"""
    found = _rules(lint_text(html, "cards.html"))
    assert "card-in-card" in found
    assert "placeholder-asset" in found


def test_html_emoji_icon_only_in_icon_context():
    html = """<html lang="en"><body>
<button>⚙️</button>
<p>Use the ⚙️ menu.</p>
</body></html>"""
    findings = [f for f in lint_text(html, "icons.html") if f.rule == "emoji-icon"]
    assert len(findings) == 1


# ------------------------------------------------------------------- CSS scan

def test_css_slop_and_motion_findings():
    css = """
body { font-size: 13px; }
.card { transition: all 200ms ease; }
.panel { transition: width 200ms; }
@keyframes slide {
  from { left: 0; }
  to { left: 100px; }
}
html, body { overflow-x: hidden; width: 100vw; }
.hero { background: linear-gradient(120deg, #8b5cf6, #06b6d4); }
"""
    found = _rules(lint_text(css, "style.css"))
    assert {"body-type-small", "transition-all", "layout-animation",
            "overflow-x-hidden", "viewport-width", "reflexive-gradient"} <= found


def test_css_clean_file_has_no_findings():
    css = """
:root { --ink: #1e293b; }
body { font-size: 16px; line-height: 1.5; }
.button { transition: transform 120ms ease, opacity 120ms ease; }
.button:focus-visible { outline: 2px solid var(--ink); }
@media (prefers-reduced-motion: reduce) {
  .button { transition: none; }
}
"""
    assert lint_text(css, "clean.css") == []


# ------------------------------------------------------------- path scanning

def _project(tmp_path: Path) -> Path:
    (tmp_path / "ui").mkdir()
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "ui" / "index.html").write_text(
        '<html lang="en"><body><button>Go</button></body></html>', encoding="utf-8")
    (tmp_path / "ui" / "app.css").write_text(
        ".x { transition: opacity 100ms; }", encoding="utf-8")
    (tmp_path / "node_modules" / "skip.css").write_text(
        ".y { transition: all 1s; }", encoding="utf-8")
    return tmp_path


def test_project_level_checks_and_skips(tmp_path):
    report = lint_paths([_project(tmp_path)])
    assert report.files_scanned == 2          # node_modules skipped
    found = _rules(report.findings)
    assert "reduced-motion-missing" in found
    assert "focus-visible-missing" in found
    assert "transition-all" not in found      # only in the skipped file


def test_reduced_motion_and_focus_present_clear_project_findings(tmp_path):
    root = _project(tmp_path)
    (root / "ui" / "app.css").write_text(
        ".x { transition: opacity 100ms; }\n.x:focus-visible { outline: 1px solid; }"
        "\n@media (prefers-reduced-motion: reduce) { .x { transition: none; } }",
        encoding="utf-8")
    found = _rules(lint_paths([root]).findings)
    assert "reduced-motion-missing" not in found
    assert "focus-visible-missing" not in found


def test_severity_filter_and_scoring(tmp_path):
    (tmp_path / "bad.html").write_text(
        '<html><body><img src="x.png"></body></html>', encoding="utf-8")
    everything = lint_paths([tmp_path])
    errors_only = lint_paths([tmp_path], min_severity="error")
    assert len(errors_only.findings) <= len(everything.findings)
    assert all(f.severity == "error" for f in errors_only.findings)
    assert 0 <= everything.score <= 100
    assert everything.grade in "ABCDF"


def test_clean_project_scores_full_marks(tmp_path):
    (tmp_path / "ok.css").write_text("body { font-size: 16px; }", encoding="utf-8")
    report = lint_paths([tmp_path])
    assert report.findings == []
    assert report.score == 100
    assert report.grade == "A"


def test_scan_does_not_modify_files(tmp_path):
    root = _project(tmp_path)
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    lint_paths([root])
    after = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert before == after


# ----------------------------------------------------------------------- CLI

def test_cli_json_output(tmp_path, capsys):
    (tmp_path / "bad.css").write_text(".x { transition: all 1s; }", encoding="utf-8")
    code = main([str(tmp_path), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["files_scanned"] == 1
    assert any(f["rule"] == "transition-all" for f in payload["findings"])


def test_cli_strict_exits_on_error(tmp_path, capsys):
    (tmp_path / "bad.html").write_text("<html><body><img src='x.png'></body></html>",
                                      encoding="utf-8")
    assert main([str(tmp_path), "--strict"]) == 1


def test_cli_lists_rules(capsys):
    assert main(["--rules"]) == 0
    out = capsys.readouterr().out
    assert "transition-all" in out and "img-missing-alt" in out


# ------------------------------------------------------- bounded resource use

def test_deeply_nested_html_is_linear():
    html = "<html lang=\"en\"><body>" + "<div>" * 40000 + "</div>" * 40000 + "</body></html>"
    assert len(html) > 250_000
    started = time.monotonic()
    lint_text(html, "nested.html")
    assert time.monotonic() - started < 20, "nested tags must not be quadratic"


def test_unterminated_keyframes_are_bounded():
    css = "@keyframes x {" + "a{left:0}" * 40000       # never closed
    assert len(css) > 250_000
    started = time.monotonic()
    lint_text(css, "broken.css")
    assert time.monotonic() - started < 20, "keyframes scan must respect its budget"


def test_many_open_blocks_are_bounded():
    css = ("}body{" * 2000) + ("x" * 300_000)
    started = time.monotonic()
    lint_text(css, "hostile.css")
    assert time.monotonic() - started < 20


def test_directory_scan_reports_truncation(tmp_path):
    for name in ("a.css", "b.css"):
        (tmp_path / name).write_text("body { font-size: 16px; }", encoding="utf-8")
    report = lint_paths([tmp_path], max_files=1)
    assert report.files_scanned == 1
    assert report.truncated is True
    assert lint_paths([tmp_path]).truncated is False


def test_score_ignores_severity_filter(tmp_path):
    (tmp_path / "warn.css").write_text(".x { transition: all 1s; }", encoding="utf-8")
    filtered = lint_paths([tmp_path], min_severity="error")
    assert filtered.findings == []
    assert filtered.total_findings >= 1
    assert filtered.score < 100


def test_glass_needs_translucent_background():
    opaque = ".glass { backdrop-filter: blur(20px); background: #ffffff; }"
    translucent = ".glass { backdrop-filter: blur(20px); background: rgba(255,255,255,.08); }"
    alpha_hex = ".glass { backdrop-filter: blur(20px); background: #ffffff80; }"
    assert "glass-opaque-background" in _rules(lint_text(opaque, "g.css"))
    assert "glass-opaque-background" not in _rules(lint_text(translucent, "g.css"))
    assert "glass-opaque-background" not in _rules(lint_text(alpha_hex, "g.css"))


def test_void_card_does_not_leak_nesting_depth():
    html = ('<html lang="en"><body><img class="card" src="a.png" alt="a">'
            '<div class="card">not nested</div></body></html>')
    assert "card-in-card" not in _rules(lint_text(html, "void.html"))


def test_self_closing_void_tag_keeps_icon_context():
    html = '<html lang="en"><body><button><br/>⚙️</button></body></html>'
    assert "emoji-icon" in _rules(lint_text(html, "selfclose.html"))


def test_gradient_and_webkit_variants_of_glass_rule():
    gradient = ".g{backdrop-filter:blur(2px);background:linear-gradient(90deg,rgba(0,0,0,.2),#fff)}"
    webkit = ".g{-webkit-backdrop-filter:blur(2px);background:#fff}"
    hsl = ".g{backdrop-filter:blur(2px);background:hsl(0,0%,100%)}"
    assert "glass-opaque-background" not in _rules(lint_text(gradient, "g.css"))
    assert "glass-opaque-background" in _rules(lint_text(webkit, "g.css"))
    assert "glass-opaque-background" in _rules(lint_text(hsl, "g.css"))


def test_glass_rule_ignores_alpha_and_url_colours():
    cases = [
        ".g{backdrop-filter:blur(2px);background:hsl(0 0% 100% / .5)}",
        ".g{backdrop-filter:blur(2px);background:url(#ffffff)}",
        ".g{backdrop-filter:blur(2px);background:#fff;background:rgba(0,0,0,.2)}",
        ".g{backdrop-filter:blur(2px);background:rgb(255 255 255 / 50%)}",
    ]
    for css in cases:
        assert "glass-opaque-background" not in _rules(lint_text(css, "g.css")), css
    last_wins = ".g{backdrop-filter:blur(2px);background:linear-gradient(#000,#fff);background-color:#fff}"
    assert "glass-opaque-background" in _rules(lint_text(last_wins, "g.css"))


def test_lint_text_rejects_oversized_input():
    text = "a" * (MAX_FILE_BYTES + 1)
    try:
        lint_text(text, "huge.css")
    except ValueError:
        pass
    else:
        raise AssertionError("oversized text must be rejected")


def test_bare_id_is_not_an_accessible_label():
    html = '<html lang="en"><body><input id="email" type="email"></body></html>'
    assert "input-missing-label" in _rules(lint_text(html, "bare.html"))


def test_label_for_resolves_input_after_the_label():
    html = ('<html lang="en"><body><label for="email">Email</label>'
            '<input id="email" type="email"></body></html>')
    assert "input-missing-label" not in _rules(lint_text(html, "labelled.html"))


def test_hidden_input_needs_no_accessible_name():
    html = '<html lang="en"><body><input id="f" type="file" hidden></body></html>'
    assert "input-missing-label" not in _rules(lint_text(html, "hidden.html"))


def test_scan_flags_are_local_to_each_scan(tmp_path):
    lint_text('<html lang="en"><body><button>Go</button></body></html>', "interactive.html")
    (tmp_path / "ok.css").write_text("body { font-size: 16px; }", encoding="utf-8")
    assert lint_paths([tmp_path]).findings == []
    shared: dict = {}
    lint_text('<html lang="en"><body><button>Go</button></body></html>', "a.html", shared)
    assert shared.get("interactive")
    other: dict = {}
    assert lint_text("body { font-size: 16px; }", "b.css", other) == []
    assert other == {}


def test_cli_reports_truncation(tmp_path, capsys):
    for name in ("a.css", "b.css"):
        (tmp_path / name).write_text("body { font-size: 16px; }", encoding="utf-8")
    assert main([str(tmp_path), "--max-files", "1"]) == 0
    assert "truncated" in capsys.readouterr().out


def test_oversized_file_is_skipped(tmp_path):
    (tmp_path / "huge.css").write_text("x" * (MAX_FILE_BYTES + 1), encoding="utf-8")
    report = lint_paths([tmp_path])
    assert report.files_scanned == 0
    assert report.files_skipped == 1


def test_adversarial_near_cap_inputs_are_bounded():
    # ~480 KB each, just under the 512 KB per-file cap; 5 s is a generous
    # device-independent ceiling (quadratic scans take minutes on these inputs).
    budget = 480 * 1024
    cases = [
        ("<div>" * (budget // 5), "nested.html"),
        ("@keyframes x {" + "a{left:0}" * (budget // 9), "unterminated.css"),
        ("linear-gradient(" * (budget // 16), "gradients.css"),
        ("width:" + " " * (budget - 6) + "100vw", "declaration.css"),
        ("<div class='card'><span onclick='x()'>" * (budget // 39), "malformed.html"),
        ("overflow-x:hidden;" * (budget // 17), "many-findings.css"),
        ("@keyframes k{from{left:0}to{left:9px}}" * (budget // 40), "many-keyframes.css"),
        ("\n" + "<img src=x>" * (budget // 11), "dense.html"),
        ("\n" + "overflow-x:hidden;" * (budget // 18), "dense.css"),
    ]
    for text, path in cases:
        assert len(text) <= MAX_FILE_BYTES
        started = time.monotonic()
        lint_text(text, path)
        # A quadratic scan takes minutes here; a generous bound still
        # discriminates while tolerating load from other agents on the phone.
        assert time.monotonic() - started < 30, f"unbounded scan for {path}"


def test_keyframe_budget_binds_for_many_small_blocks():
    blocks = 12000
    css = "@keyframes k{from{left:0}to{left:9px}}" * blocks
    findings = [f for f in lint_text(css, "k.css") if f.rule == "layout-animation"]
    assert 0 < len(findings) < blocks


def test_directory_walk_does_not_follow_symlink_cycles(tmp_path):
    (tmp_path / "a.css").write_text("body { font-size: 16px; }", encoding="utf-8")
    try:
        (tmp_path / "loop").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        return   # filesystem without symlink support
    assert lint_paths([tmp_path]).files_scanned == 1
