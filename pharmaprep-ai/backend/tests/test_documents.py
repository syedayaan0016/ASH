"""Uploads, extraction, editing, cross-user isolation, PDF export, progress."""
import base64

from app.services import extraction

from conftest import call


def upload(text_file, token):
    status, data = call("POST", "/api/documents", token, text_file)
    assert status == 201, data
    return data["document"]["id"]


def test_upload_validation(student, text_file):
    bad_b64 = {**text_file, "content_base64": "!!!not-base64!!!"}
    assert call("POST", "/api/documents", student["token"], bad_b64)[0] == 400
    wrong_magic = {**text_file, "filename": "fake.pdf", "mime": "application/pdf"}
    assert call("POST", "/api/documents", student["token"], wrong_magic)[0] == 400
    empty = {**text_file, "content_base64": ""}
    assert call("POST", "/api/documents", student["token"], empty)[0] == 400
    huge = {**text_file, "content_base64": base64.b64encode(b"x" * (11 * 1024 * 1024)).decode()}
    status, data = call("POST", "/api/documents", student["token"], huge)
    assert status == 400 and "limit" in data["error"]


def test_extraction_unit():
    text = ("1. Define acetylcholine. [2 marks]\n"
            "2. Explain the mechanism of atropine. [5 marks]\n"
            "3. Differentiate between adrenaline and noradrenaline. [10 marks]\n"
            "4. Fill in the blank: ___ is a precursor.\n"
            "5. Which is a beta blocker? (a) Propranolol (b) Atropine\n")
    items, warnings = extraction.split_questions(text)
    assert [i["number"] for i in items] == [1, 2, 3, 4, 5]
    assert [i["marks"] for i in items] == [2, 5, 10, 2.0, 2.0]
    assert [i["qtype"] for i in items] == ["definition", "explanatory", "difference", "fill_blank", "mcq"]
    assert items[0]["readable"] is True
    unreadable, _ = extraction.split_questions("1. ???\n")
    assert unreadable[0]["readable"] is False
    assert unreadable[0]["confidence"] < 0.5


def test_process_edit_export_and_isolation(student, other_student, text_file):
    doc_id = upload(text_file, student["token"])
    assert call("GET", f"/api/documents/{doc_id}", other_student["token"])[0] == 404
    assert call("POST", f"/api/documents/{doc_id}/process", other_student["token"])[0] == 404
    status, result = call("POST", f"/api/documents/{doc_id}/process", student["token"])
    assert status == 200, result
    assert result["question_count"] == 5
    assert result["status"] == "ready"
    assert result["provider"] == "offline"

    status, data = call("GET", f"/api/documents/{doc_id}", student["token"])
    questions = data["questions"]
    assert [q["position"] for q in questions] == [1, 2, 3, 4, 5]
    assert questions[0]["marks"] == 2 and questions[2]["marks"] == 10
    assert all(q["answer_uncertain"] for q in questions)
    assert "draft outline" in questions[0]["answer_text"].lower()

    qid = questions[0]["id"]
    assert call("PATCH", f"/api/questions/{qid}", other_student["token"],
                {"answer_text": "stolen"})[0] == 404
    status, data = call("PATCH", f"/api/questions/{qid}", student["token"],
                        {"answer_text": "Acetylcholine is a neurotransmitter.", "answer_uncertain": False})
    assert status == 200 and data["question"]["answer_text"].startswith("Acetylcholine")

    status, data = call("POST", f"/api/documents/{doc_id}/export", student["token"])
    assert status == 201, data
    export_id = data["export"]["id"]
    status, pdf = call("GET", f"/api/exports/{export_id}", student["token"])
    assert status == 200 and pdf.startswith(b"%PDF")
    assert call("GET", f"/api/exports/{export_id}", other_student["token"])[0] == 404
    assert call("GET", f"/api/exports/{export_id}")[0] == 401

    assert call("DELETE", f"/api/documents/{doc_id}", other_student["token"])[0] == 404
    assert call("DELETE", f"/api/documents/{doc_id}", student["token"])[0] == 200
    assert call("GET", f"/api/documents/{doc_id}", student["token"])[0] == 404
    assert call("GET", f"/api/exports/{export_id}", student["token"])[0] == 404


def test_progress_reflects_real_activity(student, text_file):
    status, before = call("GET", "/api/progress", student["token"])
    assert before["total_questions"] == 0
    doc_id = upload(text_file, student["token"])
    call("POST", f"/api/documents/{doc_id}/process", student["token"])
    status, after = call("GET", "/api/progress", student["token"])
    assert status == 200
    assert after["total_questions"] == 5
    assert after["streak"] >= 1
    assert after["subjects"][0]["subject"] == "Pharmacology"
    assert all("earned" in a for a in after["achievements"])
    assert any(a["id"] == "streak_3" and not a["earned"] for a in after["achievements"])
