"""End-to-end automated tests for LegalEase AI."""

import io
import json
import os
import sys
from unittest.mock import MagicMock, patch

import pytest
from docx import Document as DocxDocument

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import app as legalease_app
import database
from ai_service import analyze_legal_document, answer_document_question
from legal_terms import find_terms_in_text, simplify_legalese
from rag_engine import chunk_document, retrieve_relevant_chunks

SAMPLE_LEASE_TEXT = """RESIDENTIAL LEASE AGREEMENT

1. Parties and Effective Date
This Lease Agreement is entered into effective January 1, 2026 between Oakwood Properties LLC (hereinafter referred to as the "Lessor") and Alex Johnson (hereinafter referred to as the "Lessee").

2. Rent and Late Fees
The Lessee shall remit monthly rent of $1,800 no later than the fifth calendar day of each month. Failing which, a late fee of $75 shall apply after a 5-day grace period. The Lessee shall also provide a refundable security deposit of $1,800 prior to move-in.

3. Maintenance and Rights
The Lessee has the right to quiet enjoyment of the apartment and may request essential repairs in writing. The Lessor shall maintain structural systems, heating, and plumbing in safe working order.

4. Termination and Notice Period
Either party may terminate this agreement prior to expiration by providing at least 30 days' written notice. Early termination by the Lessee without proper notice shall incur liquidated damages equal to one month's rent.

5. Confidentiality and Governing Law
Both parties agree to keep personal financial records confidential and shall not disclose them without written consent. This agreement shall be governed by the laws of the State of California. Any dispute shall be settled through binding arbitration.
"""


def _build_valid_pdf_bytes(pages_lines):
    """Build a valid multi-page PDF with exact byte-offset xref table."""
    objects = []

    def add_obj(body):
        objects.append(body)
        return len(objects)

    catalog_id = add_obj("")  # placeholder
    pages_id = add_obj("")  # placeholder
    font_id = add_obj("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    page_ids = []
    for lines in pages_lines:
        escaped_cmds = ["BT", "/F1 11 Tf", "50 750 Td", "15 TL"]
        for line in lines:
            safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            escaped_cmds.append(f"({safe}) Tj T*")
        escaped_cmds.append("ET")
        stream_data = "\n".join(escaped_cmds).encode("latin-1")
        content_id = add_obj(
            f"<< /Length {len(stream_data)} >>\nstream\n".encode("latin-1")
            + stream_data
            + b"\nendstream"
        )
        pid = add_obj(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>"
        )
        page_ids.append(pid)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>"
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>"

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("latin-1"))
        if isinstance(obj, bytes):
            out.extend(obj)
        else:
            out.extend(obj.encode("latin-1"))
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))

    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)


def _build_valid_docx_bytes():
    """Build a valid DOCX containing paragraphs and a fee schedule table."""
    doc = DocxDocument()
    doc.add_heading("FREELANCE SERVICE AGREEMENT", level=1)
    doc.add_paragraph(
        "1. Confidentiality: Pursuant to this agreement, the Contractor shall keep all client "
        "trade secrets strictly confidential and shall not disclose them to third parties."
    )
    doc.add_paragraph(
        "2. Termination: Either party may terminate this contract upon 14 days' written notice. "
        "Upon termination, the Contractor shall return all client property forthwith."
    )
    doc.add_paragraph(
        "3. Indemnification and Liability: The Contractor agrees to indemnify and hold harmless "
        "the Client against damages caused by breach of warranty."
    )
    table = doc.add_table(rows=3, cols=2)
    table.rows[0].cells[0].text = "Milestone"
    table.rows[0].cells[1].text = "Payment Due"
    table.rows[1].cells[0].text = "Initial Deposit"
    table.rows[1].cells[1].text = "$1,200 within 5 business days"
    table.rows[2].cells[0].text = "Final Delivery"
    table.rows[2].cells[1].text = "$2,800 within 15 days of invoice"

    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Provide an isolated Flask test client with a temp SQLite database and upload dir."""
    test_db = str(tmp_path / "test_legalease.db")
    test_uploads = str(tmp_path / "uploads")
    os.makedirs(test_uploads, exist_ok=True)

    monkeypatch.setattr(database, "DB_PATH", test_db)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    legalease_app.app.config.update(
        TESTING=True,
        UPLOAD_FOLDER=test_uploads,
    )
    database.init_db(test_db)

    with legalease_app.app.test_client() as test_client:
        yield test_client


def _register_and_login(client, name="Test User", email="test@example.com", password="password123"):
    return client.post(
        "/register",
        data={
            "full_name": name,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
        follow_redirects=True,
    )


def _extract_doc_id_from_redirect(response):
    location = response.headers.get("Location", "")
    assert "/document/" in location, f"Expected redirect to /document/<id>, got {location!r}"
    return int(location.rstrip("/").split("/")[-1])


def test_health_and_public_pages(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    data = health.get_json()
    assert data["status"] == "ok"
    assert data["rag_enabled"] is True
    assert set(data["supported_formats"]) == {"pdf", "docx", "txt"}

    assert client.get("/").status_code == 200
    assert client.get("/dictionary").status_code == 200
    assert client.get("/login").status_code == 200
    assert client.get("/register").status_code == 200


def test_auth_flows_and_api_401(client):
    # Unauthenticated API call returns 401 JSON (not HTML redirect)
    res = client.post("/api/chat/1", json={"question": "Hello"})
    assert res.status_code == 401
    assert "error" in res.get_json()

    # Validation errors on register
    bad = client.post(
        "/register",
        data={"full_name": "A", "email": "bad", "password": "123", "confirm_password": "456"},
    )
    assert bad.status_code == 400

    # Successful register
    ok = _register_and_login(client)
    assert ok.status_code == 200
    assert b"Welcome, Test User" in ok.data

    # Logout and bad login
    assert client.get("/logout", follow_redirects=True).status_code == 200
    bad_login = client.post("/login", data={"email": "test@example.com", "password": "wrong"})
    assert bad_login.status_code == 401

    # Duplicate register
    dup = client.post(
        "/register",
        data={
            "full_name": "Test User",
            "email": "test@example.com",
            "password": "password123",
            "confirm_password": "password123",
        },
    )
    assert dup.status_code == 409

    # Valid login
    good_login = client.post(
        "/login",
        data={"email": "test@example.com", "password": "password123"},
        follow_redirects=True,
    )
    assert good_login.status_code == 200
    assert b"Document History" in good_login.data


def test_txt_upload_rag_export_reanalyze_delete(client):
    _register_and_login(client)

    upload_res = client.post(
        "/upload",
        data={"document": (io.BytesIO(SAMPLE_LEASE_TEXT.encode("utf-8")), "lease.txt")},
        content_type="multipart/form-data",
    )
    assert upload_res.status_code == 302
    doc_id = _extract_doc_id_from_redirect(upload_res)

    page = client.get(f"/document/{doc_id}")
    assert page.status_code == 200
    html = page.data.decode("utf-8")
    assert "lease.txt" in html
    assert "Local Mode" in html
    assert "RAG chunk" in html
    assert "Plain Terms" in html
    assert "late fee" in html.lower() or "Late Fee" in html

    # RAG Q&A — grounded answer with sources
    chat_res = client.post(
        f"/api/chat/{doc_id}",
        json={"question": "What is the late fee and when is rent due?"},
    )
    assert chat_res.status_code == 200
    chat_data = chat_res.get_json()
    assert "$1,800" in chat_data["answer"] or "$75" in chat_data["answer"]
    assert len(chat_data["sources"]) >= 1
    assert chat_data["mode"] == "local"

    # Out-of-scope question returns honest not-found message
    miss_res = client.post(
        f"/api/chat/{doc_id}",
        json={"question": "What is the recipe for chocolate lava cake?"},
    )
    assert miss_res.status_code == 200
    assert "could not find that information" in miss_res.get_json()["answer"].lower()

    # Persisted chat history shows sources on page reload
    reloaded = client.get(f"/document/{doc_id}").data.decode("utf-8")
    assert "source citation" in reloaded

    # Export report
    export_res = client.get(f"/document/{doc_id}/export")
    assert export_res.status_code == 200
    assert b"LEGALEASE AI" in export_res.data
    assert b"SUMMARY" in export_res.data

    # Re-analyze
    re_res = client.post(f"/document/{doc_id}/reanalyze", follow_redirects=True)
    assert re_res.status_code == 200
    assert b"re-analyzed successfully" in re_res.data

    # Clear chat
    clear_res = client.post(f"/api/chat/{doc_id}/clear")
    assert clear_res.status_code == 200
    assert clear_res.get_json()["cleared"] >= 2

    # Delete removes DB row, chunks, and uploaded file
    doc_row = database.get_document_by_id(doc_id, 1)
    stored_path = os.path.join(legalease_app.app.config["UPLOAD_FOLDER"], doc_row["stored_filename"])
    assert os.path.exists(stored_path)

    del_res = client.post(f"/document/{doc_id}/delete", follow_redirects=True)
    assert del_res.status_code == 200
    assert not os.path.exists(stored_path)
    assert database.get_document_chunks(doc_id) == []


def test_pdf_and_docx_uploads_with_page_and_table_extraction(client):
    _register_and_login(client)

    # Multi-page PDF upload
    pdf_bytes = _build_valid_pdf_bytes(
        [
            [
                "1. Lease Terms and Rent",
                "The Lessee shall remit monthly rent of $2,100 no later than the fifth day.",
                "A late fee of $100 applies if payment is overdue beyond the grace period.",
            ],
            [
                "2. Termination Notice",
                "Either party may terminate this lease with 60 days written notice.",
                "The security deposit shall be refunded within 30 days after move-out.",
            ],
        ]
    )
    pdf_res = client.post(
        "/upload",
        data={"document": (io.BytesIO(pdf_bytes), "apartment_lease.pdf")},
        content_type="multipart/form-data",
    )
    assert pdf_res.status_code == 302
    pdf_id = _extract_doc_id_from_redirect(pdf_res)

    pdf_chunks = database.get_document_chunks(pdf_id)
    assert len(pdf_chunks) >= 2
    pages_seen = {c["page_number"] for c in pdf_chunks}
    assert 1 in pages_seen and 2 in pages_seen

    pdf_chat = client.post(
        f"/api/chat/{pdf_id}",
        json={"question": "How many days notice to terminate?"},
    ).get_json()
    assert "60 days" in pdf_chat["answer"]
    assert any(s.get("page_number") == 2 for s in pdf_chat["sources"])

    # DOCX upload with table
    docx_bytes = _build_valid_docx_bytes()
    docx_res = client.post(
        "/upload",
        data={"document": (io.BytesIO(docx_bytes), "freelance_contract.docx")},
        content_type="multipart/form-data",
    )
    assert docx_res.status_code == 302
    docx_id = _extract_doc_id_from_redirect(docx_res)

    docx_doc = database.get_document_by_id(docx_id, 1)
    assert docx_doc["file_type"] == "DOCX"
    assert "$1,200" in docx_doc["original_text"]  # Extracted from DOCX table!
    assert "$2,800" in docx_doc["original_text"]

    docx_chat = client.post(
        f"/api/chat/{docx_id}",
        json={"question": "How much is the initial deposit payment?"},
    ).get_json()
    assert "$1,200" in docx_chat["answer"]

    # Dashboard shows PDF and DOCX counts accurately
    dash = client.get("/dashboard").data.decode("utf-8")
    assert "PDF Files" in dash and "DOCX Files" in dash
    assert "apartment_lease.pdf" in dash
    assert "freelance_contract.docx" in dash


def test_non_ascii_filename_and_invalid_uploads(client):
    _register_and_login(client)

    # Non-ASCII filename must NOT crash secure_filename extension parsing
    uni_res = client.post(
        "/upload",
        data={"document": (io.BytesIO(SAMPLE_LEASE_TEXT.encode("utf-8")), "계약서.txt")},
        content_type="multipart/form-data",
    )
    assert uni_res.status_code == 302
    doc_id = _extract_doc_id_from_redirect(uni_res)
    doc = database.get_document_by_id(doc_id, 1)
    assert doc["original_filename"].endswith(".txt")

    # Unsupported extension
    bad_ext = client.post(
        "/upload",
        data={"document": (io.BytesIO(b"hello"), "script.exe")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Unsupported file type" in bad_ext.data

    # Empty TXT
    empty_txt = client.post(
        "/upload",
        data={"document": (io.BytesIO(b"   "), "empty.txt")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"empty" in empty_txt.data.lower()


def test_cross_user_isolation(client):
    _register_and_login(client, name="Alice", email="alice@example.com")
    up = client.post(
        "/upload",
        data={"document": (io.BytesIO(SAMPLE_LEASE_TEXT.encode("utf-8")), "alice.txt")},
        content_type="multipart/form-data",
    )
    alice_doc_id = _extract_doc_id_from_redirect(up)
    client.get("/logout")

    _register_and_login(client, name="Bob", email="bob@example.com")
    assert client.post(f"/api/chat/{alice_doc_id}", json={"question": "Rent?"}).status_code == 404
    assert client.post(f"/api/chat/{alice_doc_id}/clear").status_code == 404
    view = client.get(f"/document/{alice_doc_id}", follow_redirects=True)
    assert b"Document not found" in view.data


def test_gemini_mode_with_mocked_client(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "sk-test-real-looking-key-123456")

    fake_response = MagicMock()
    fake_response.text = json.dumps(
        {
            "summary": "Simple lease summary from Gemini.",
            "simplified_text": "You pay rent every month on the 5th.",
            "clauses": ["Rent payment clause"],
            "rights": ["Quiet enjoyment"],
            "obligations": ["Pay $1,800 monthly"],
            "deadlines": ["5th calendar day"],
        }
    )
    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = fake_response

    with patch("ai_service.genai.Client", return_value=fake_client):
        result = analyze_legal_document(SAMPLE_LEASE_TEXT)
        assert result["analysis_mode"] == "gemini"
        assert result["summary"] == "Simple lease summary from Gemini."
        assert result["rights"] == ["Quiet enjoyment"]

        fake_chat_resp = MagicMock()
        fake_chat_resp.text = "Rent is due by the 5th day [Source 1]."
        fake_client.models.generate_content.return_value = fake_chat_resp
        chunks = chunk_document(SAMPLE_LEASE_TEXT)
        rag_answer = answer_document_question(SAMPLE_LEASE_TEXT, "When is rent due?", chunks=chunks)
        assert rag_answer["mode"] == "gemini"
        assert "5th day" in rag_answer["answer"]
        assert len(rag_answer["sources"]) >= 1


def test_plain_language_and_rag_helpers():
    plain = simplify_legalese("Hereinafter, the Lessee shall remit payment pursuant to this agreement.")
    assert "from now on" in plain.lower()
    assert "must pay" in plain.lower()
    assert "under" in plain.lower()

    terms = find_terms_in_text(SAMPLE_LEASE_TEXT)
    term_names = {t["term"] for t in terms}
    assert "Termination" in term_names
    assert "Arbitration" in term_names

    chunks = chunk_document(SAMPLE_LEASE_TEXT)
    top = retrieve_relevant_chunks("cancel lease notice", chunks, top_k=2)
    assert len(top) >= 1
    assert any("notice" in c["content"].lower() or "terminate" in c["content"].lower() for c in top)
