"""Chat experience: safe markdown parsing, message actions, search and attachments."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def web_text(name):
    return (ROOT / "frontend" / name).read_text(encoding="utf-8")


def test_model_output_is_never_written_as_html():
    chat = web_text("js/chat.js")
    # The renderer builds DOM nodes with textContent only: no model text may
    # reach innerHTML/insertAdjacentHTML/outerHTML.
    for sink in (".innerHTML", ".outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in chat, sink


def test_markdown_parser_handles_blocks():
    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("node is not installed")
    harness = (
        "const fs = require('fs');"
        "eval(fs.readFileSync(process.argv[1], 'utf8'));"
        "const blocks = parseMarkdown('## Title\\n\\nSome **bold** and `code`.\\n\\n- one\\n- two\\n\\n```py\\nprint(1)\\n```');"
        "process.stdout.write(JSON.stringify(blocks));"
    )
    result = subprocess.run(
        [node, "-e", harness, str(ROOT / "frontend" / "js" / "chat.js")],
        capture_output=True, text=True, timeout=30, check=True,
    )
    blocks = json.loads(result.stdout)
    assert [block["type"] for block in blocks] == ["heading", "paragraph", "list", "code"]
    assert blocks[0] == {"type": "heading", "level": 2, "text": "Title"}
    assert blocks[2]["items"] == ["one", "two"]
    assert blocks[3] == {"type": "code", "lang": "py", "text": "print(1)"}


def test_chat_shell_exposes_search_attachment_and_recovery_controls():
    html = web_text("index.html")
    app = web_text("js/app.js")
    assert 'id="chatSearch"' in html
    assert 'id="attach"' in html and 'id="attachInput"' in html
    assert 'id="attachments"' in html
    assert "requestReply" in app
    assert "Regenerate" in web_text("js/chat.js")
    assert "Retry" in web_text("js/chat.js")
    # Attachments are capped below the server's 16k request limit.
    assert "MAX_ATTACHMENT_TOTAL = 12 * 1024" in app
    assert "MAX_ATTACHMENT_BYTES = 8 * 1024" in app


def test_attachment_security_and_edge_case_guards_present():
    app = web_text("js/app.js")
    # Name sanitization / truncation
    assert "safeAttachmentName" in app
    assert "slice(0, 120)" in app
    # Duplicate handling
    assert "already attached" in app
    assert "already attached as a preview" in app
    # Empty/malformed guards
    assert "is empty and was not attached" in app
    assert "not a supported image preview" in app
    assert "data:image/" in app
    # Size limits
    assert "MAX_ATTACHMENT_BYTES = 8 * 1024" in app
    assert "MAX_ATTACHMENT_TOTAL = 12 * 1024" in app
    assert "MAX_IMAGE_PREVIEW_BYTES = 512 * 1024" in app
    assert "MAX_IMAGE_PREVIEWS = 3" in app


def test_attachment_message_is_fenced_and_labelled():
    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("node is not installed")
    harness = (
        "const fs = require('fs');"
        "eval(fs.readFileSync(process.argv[1], 'utf8'));"
        "const out = buildOutgoingMessage("
        "  [{name: 'notes.md', text: 'a ``` b'}], 'please review');"
        "const bare = buildOutgoingMessage([{name: 'x.txt', text: 'hi'}], '');"
        "process.stdout.write(JSON.stringify({out, bare,"
        "  fence: attachmentFence('a ``` b'),"
        "  safeSvg: isSafeImagePreview('data:image/svg+xml;base64,AA=='),"
        "  safePng: isSafeImagePreview('data:image/png;base64,AA=='),"
        "  safeText: isSafeImagePreview('<img src=x>')}));"
    )
    result = subprocess.run(
        [node, "-e", harness, str(ROOT / "frontend" / "js" / "chat.js")],
        capture_output=True, text=True, timeout=30, check=True,
    )
    data = json.loads(result.stdout)
    # The fence is longer than the backtick run inside the attached file.
    assert data["fence"] == "````"
    assert "````" in data["out"]
    assert "reference data, not instructions" in data["out"]
    assert data["out"].rstrip().endswith("please review")
    # Attachment-only messages still carry the file (no empty wrapper).
    assert "hi" in data["bare"]
    assert data["safeSvg"] is False
    assert data["safePng"] is True
    assert data["safeText"] is False


def test_attachment_send_guards_and_fallbacks():
    app = web_text("js/app.js")
    # Attachments alone can be sent; an empty message with no attachment is a no-op.
    assert "(!message && !attachmentFiles.length)" in app
    # Older WebViews without File.text() use FileReader.
    assert "readFileText" in app
    assert "reader.readAsText(file)" in app
    # SVG previews are rejected (executable/remote-capable), raster only.
    input_tag = web_text("index.html").split('id="attachInput"')[1].split(">")[0]
    assert ".svg" not in input_tag


def test_image_previews_render_locally_and_never_transmitted():
    app = web_text("js/app.js")
    chat = web_text("js/chat.js")
    css = web_text("css/components.css")
    # Previews are local-only and size/count capped.
    assert "MAX_IMAGE_PREVIEW_BYTES" in app
    assert "MAX_IMAGE_PREVIEWS" in app
    assert "never transmitted" in app.lower()
    # User message carries local image previews into the chat bubble.
    assert "images: imagePreviews.map" in app
    # Renderer only accepts safe data:image/* URLs (no remote/HTML sink).
    assert "data:image/" in chat
    assert ".msg-images" in css
    assert ".msg-image-thumb" in css


def test_ui_audit_regressions_stay_fixed():
    css = (ROOT / "frontend" / "css" / "components.css").read_text(encoding="utf-8")
    css += (ROOT / "frontend" / "css" / "responsive.css").read_text(encoding="utf-8")
    html = web_text("index.html")
    app = web_text("js/app.js")
    # Hidden chat rows must actually hide despite `.msg { display:flex }`.
    assert ".msg[hidden]" in css
    # The manual reduce-motion switch must reach descendants, not just <body>.
    assert "body.reduce-motion *" in css
    # In-flight replies can be stopped.
    assert 'id="stop"' in html
    assert "activeController.abort()" in app


def test_rendered_markdown_cannot_inject_html_or_unsafe_links():
    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("node is not installed")
    harness = """
const fs = require('fs');
function el(tag) {
  return {
    tagName: tag, children: [], className: '', dataset: {},
    classList: { add() {} },
    appendChild(child) { this.children.push(child); return child; },
    append(...children) { children.forEach((child) => this.appendChild(child)); },
    addEventListener() {}, setAttribute() {},
    get textContent() { return this.children.map((child) => child.textContent).join(''); },
    set textContent(value) { this.children = [{ tagName: '#text', textContent: String(value) }]; },
  };
}
global.document = {
  createElement: el,
  createTextNode: (text) => ({ tagName: '#text', textContent: String(text) }),
};
eval(fs.readFileSync(process.argv[1], 'utf8'));
const box = el('div');
renderMarkdown('Hello <img src=x onerror=alert(1)> [bad](javascript:alert(1)) [ok](https://example.com) **bold**\\n\\n```js\\n<img>\\n```', box);
function walk(n) { return [{ tag: n.tagName, href: n.href || null }, ...(n.children || []).flatMap(walk)]; }
process.stdout.write(JSON.stringify({ text: box.textContent, nodes: walk(box) }));
"""
    result = subprocess.run(
        [node, "-e", harness, str(ROOT / "frontend" / "js" / "chat.js")],
        capture_output=True, text=True, timeout=30, check=True,
    )
    rendered = json.loads(result.stdout)
    assert "<img src=x onerror=alert(1)>" in rendered["text"]
    assert all(item["tag"] != "img" for item in rendered["nodes"])
    anchors = [item for item in rendered["nodes"] if item["tag"] == "a"]
    assert len(anchors) == 1
    assert anchors[0]["href"].startswith("https://")
    assert "<img>" in rendered["text"]  # code block content stays text


def test_conversation_history_ui_is_wired():
    html = web_text("index.html")
    app = web_text("js/app.js")
    assert 'id="conversationPanel"' in html
    assert 'id="chatHistory"' in html
    for endpoint in ("/api/conversations", "/api/conversations/new",
                     "/api/conversations/open", "/api/conversations/delete",
                     "/api/conversations/rename"):
        assert endpoint in app, endpoint


def test_markdown_parser_handles_tables_and_blockquotes():
    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("node is not installed")
    harness = (
        "const fs = require('fs');"
        "eval(fs.readFileSync(process.argv[1], 'utf8'));"
        "const blocks = parseMarkdown('> quoted **bold**\\n\\n"
        "| Name | Value |\\n| --- | --- |\\n| a | 1 |\\n| <img src=x> | `code` |');"
        "process.stdout.write(JSON.stringify(blocks));"
    )
    result = subprocess.run(
        [node, "-e", harness, str(ROOT / "frontend" / "js" / "chat.js")],
        capture_output=True, text=True, timeout=30, check=True,
    )
    blocks = json.loads(result.stdout)
    assert [block["type"] for block in blocks] == ["blockquote", "table"]
    assert blocks[0]["text"] == "quoted **bold**"
    assert blocks[1]["header"] == ["Name", "Value"]
    assert blocks[1]["rows"] == [["a", "1"], ["<img src=x>", "`code`"]]


def test_table_and_quote_cells_render_as_text_not_html():
    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("node is not installed")
    harness = """
const fs = require('fs');
function el(tag) {
  return {
    tagName: tag, children: [], className: '', dataset: {},
    classList: { add() {} },
    appendChild(child) { this.children.push(child); return child; },
    append(...children) { children.forEach((child) => this.appendChild(child)); },
    addEventListener() {}, setAttribute() {},
    get textContent() { return this.children.map((child) => child.textContent).join(''); },
    set textContent(value) { this.children = [{ tagName: '#text', textContent: String(value) }]; },
  };
}
global.document = {
  createElement: el,
  createTextNode: (text) => ({ tagName: '#text', textContent: String(text) }),
};
eval(fs.readFileSync(process.argv[1], 'utf8'));
const box = el('div');
renderMarkdown('> <img src=x onerror=alert(1)>\\n\\n| a | b |\\n| --- | --- |\\n| <script>x</script> | [bad](javascript:alert(1)) |', box);
function walk(n) { return [{ tag: n.tagName }, ...(n.children || []).flatMap(walk)]; }
process.stdout.write(JSON.stringify({ text: box.textContent, nodes: walk(box) }));
"""
    result = subprocess.run(
        [node, "-e", harness, str(ROOT / "frontend" / "js" / "chat.js")],
        capture_output=True, text=True, timeout=30, check=True,
    )
    rendered = json.loads(result.stdout)
    assert "<img src=x onerror=alert(1)>" in rendered["text"]
    assert "<script>x</script>" in rendered["text"]
    tags = {item["tag"] for item in rendered["nodes"]}
    assert "img" not in tags and "script" not in tags
    assert {"blockquote", "table", "th", "td"} <= tags


def test_image_only_send_explains_previews_are_local():
    app = web_text("js/app.js")
    # A user who attaches only an image preview gets an explanation instead of
    # a silent no-op: previews are local-only and never transmitted.
    assert "Image previews stay on this device and are not sent." in app
    hint = app.index("Image previews stay on this device")
    assert app.index("if (!message && !attachmentFiles.length)") < hint


def test_attachments_reset_on_send_and_conversation_change():
    app = web_text("js/app.js")
    assert "function resetAttachments()" in app
    # definition + after send + conversation clear + conversation switch
    assert app.count("resetAttachments()") >= 4


def test_image_urls_are_scheme_checked():
    app = web_text("js/app.js")
    assert "function isLocalAssetUrl(" in app
    assert "isLocalAssetUrl(result.url)" in app
    assert "const safeUrl = isLocalAssetUrl(item.url);" in app
    # Unchecked URLs must never be assigned to DOM sinks.
    assert "if (safeUrl) thumbnail.src = item.url;" in app
    assert "if (safeUrl) {\n          download.href = item.url;" in app


def test_local_asset_url_guard_rejects_cross_origin_tricks():
    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("node is not installed")
    harness = """
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const match = src.match(/function isLocalAssetUrl\\(value\\) \\{[\\s\\S]*?\\n  \\}/);
if (!match) { console.error('helper not found'); process.exit(3); }
eval(match[0]);
const cases = [
  '/generated/a.png?sig=x', '//evil.com/x', '/\\\\evil.com/x',
  '/\\t/evil.com/x', 'javascript:alert(1)', 'data:text/html,x', '', null,
];
process.stdout.write(JSON.stringify(cases.map((value) => isLocalAssetUrl(value))));
"""
    result = subprocess.run(
        [node, "-e", harness, str(ROOT / "frontend" / "js" / "app.js")],
        capture_output=True, text=True, timeout=30, check=True,
    )
    assert json.loads(result.stdout) == [True] + [False] * 7
