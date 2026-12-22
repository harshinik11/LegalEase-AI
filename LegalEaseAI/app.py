"""LegalEase AI – Legal Document Simplifier (Flask Web Application)."""

import json
import os
import re
import secrets
import uuid
from functools import wraps

from docx import Document as DocxDocument
from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from pypdf import PdfReader
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

import database
from ai_service import (
    AIServiceError,
    analyze_legal_document,
    answer_document_question,
    get_ai_mode,
    is_gemini_configured,
)
from legal_terms import LEGAL_TERMS, find_terms_in_text
from rag_engine import chunk_document

# Load environment variables from .env if present
load_dotenv()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# Use writable temporary storage on Vercel
if os.environ.get("VERCEL"):
    RUNTIME_DIR = "/tmp/legalease"
else:
    RUNTIME_DIR = BASE_DIR

UPLOAD_DIR = os.path.join(RUNTIME_DIR, "uploads")
INSTANCE_DIR = os.path.join(RUNTIME_DIR, "instance")
SECRET_KEY_FILE = os.path.join(INSTANCE_DIR, ".secret_key")

ALLOWED_EXTENSIONS = {"pdf", "docx", "txt"}
MAX_UPLOAD_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
def _get_or_create_secret_key():
    """Return SECRET_KEY from environment or a persistent local dev key file."""
    env_key = os.environ.get("SECRET_KEY", "").strip()
    if env_key and "replace_with" not in env_key.lower():
        return env_key
    os.makedirs(INSTANCE_DIR, exist_ok=True)
    if os.path.exists(SECRET_KEY_FILE):
        try:
            with open(SECRET_KEY_FILE, "r", encoding="utf-8") as fh:
                saved = fh.read().strip()
                if saved:
                    return saved
        except OSError:
            pass
    generated = secrets.token_hex(32)
    try:
        with open(SECRET_KEY_FILE, "w", encoding="utf-8") as fh:
            fh.write(generated)
    except OSError:
        pass
    return generated


app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "..", "templates"),
    static_folder=os.path.join(BASE_DIR, "..", "templates", "static")
)
app.config["SECRET_KEY"] = _get_or_create_secret_key()
app.config["UPLOAD_FOLDER"] = UPLOAD_DIR
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_SIZE_BYTES
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# Ensure required folders and SQLite tables exist at startup
os.makedirs(UPLOAD_DIR, exist_ok=True)
database.init_db()


# --- Helper functions ---


def login_required(view_func):
    """Redirect unauthenticated visitors to login, or return 401 JSON for API routes."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Your session has expired. Please log in again."}), 401
            flash("Please log in to access this page.", "warning")
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)

    return wrapped


def get_file_extension(filename):
    """Extract lowercase extension without leading dot, or empty string."""
    if not filename or "." not in filename:
        return ""
    return filename.rsplit(".", 1)[1].strip().lower()


def is_allowed_file(filename):
    """Check if the filename has an allowed extension (PDF, DOCX, or TXT)."""
    return get_file_extension(filename) in ALLOWED_EXTENSIONS


def sanitize_upload_filename(raw_filename, extension):
    """Build a safe display filename that always preserves its validated extension."""
    cleaned = secure_filename(raw_filename or "")
    if not cleaned or "." not in cleaned or get_file_extension(cleaned) != extension:
        base = os.path.splitext(cleaned)[0] if cleaned and cleaned.lower() != extension else "document"
        base = re.sub(r"[^A-Za-z0-9_-]+", "_", base).strip("_") or "document"
        return f"{base}.{extension}"
    return cleaned


def is_valid_email(email):
    """Basic email format validation."""
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email or ""))


def extract_text_from_file(filepath, extension):
    """
    Extract plain text (and optional per-page list) from a PDF, DOCX, or TXT file.

    Returns a tuple: (full_text: str, page_texts: list[str] | None, page_count: int | None).
    """
    if extension == "pdf":
        try:
            reader = PdfReader(filepath)
        except Exception as exc:
            raise ValueError(
                f"Could not read the PDF file. It may be corrupted or invalid ({exc})."
            ) from exc

        if reader.is_encrypted:
            raise ValueError("This PDF is password-protected. Please upload an unlocked PDF.")

        page_texts = []
        for page in reader.pages:
            page_content = (page.extract_text() or "").strip()
            page_texts.append(page_content)

        non_empty = [p for p in page_texts if p]
        text = "\n\n".join(non_empty).strip()
        if not text:
            raise ValueError(
                "No readable text was found in this PDF. It may be a scanned image PDF."
            )
        return text, page_texts, len(reader.pages)

    if extension == "docx":
        try:
            doc = DocxDocument(filepath)
        except Exception as exc:
            raise ValueError(
                f"Could not read the DOCX file. It may be corrupted or not a valid Word document ({exc})."
            ) from exc

        blocks = []
        for para in doc.paragraphs:
            content = (para.text or "").strip()
            if content:
                blocks.append(content)

        # Also extract text from tables (common in contracts and fee schedules)
        for table in doc.tables:
            for row in table.rows:
                row_cells = [cell.text.strip().replace("\n", " ") for cell in row.cells if cell.text.strip()]
                if row_cells:
                    # Deduplicate merged adjacent cells while preserving order
                    deduped = []
                    for cell_text in row_cells:
                        if not deduped or deduped[-1] != cell_text:
                            deduped.append(cell_text)
                    blocks.append(" | ".join(deduped))

        text = "\n\n".join(blocks).strip()
        if not text:
            raise ValueError("No readable text was found in this DOCX file.")
        return text, None, None

    # Plain text file
    for encoding in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            with open(filepath, "r", encoding=encoding) as f:
                text = f.read().strip()
            if not text:
                raise ValueError("The uploaded TXT file is empty.")
            return text, None, None
        except UnicodeDecodeError:
            continue

    raise ValueError("Could not decode the text file. Please upload a UTF-8 TXT file.")


def safe_load_json_list(raw_json):
    """Safely deserialize a JSON array stored in SQLite."""
    try:
        data = json.loads(raw_json or "[]")
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


def remove_uploaded_file(stored_filename):
    """Delete an uploaded file from disk if it exists."""
    if not stored_filename:
        return
    file_path = os.path.join(app.config["UPLOAD_FOLDER"], os.path.basename(stored_filename))
    if os.path.exists(file_path):
        try:
            os.remove(file_path)
        except OSError:
            pass


# --- Error handlers ---


@app.errorhandler(413)
def file_too_large(_error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "File is too large. Maximum allowed size is 10 MB."}), 413
    flash("File is too large. Please upload a PDF, DOCX, or TXT file under 10 MB.", "danger")
    return redirect(url_for("dashboard"))


@app.errorhandler(404)
def page_not_found(_error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "API endpoint not found."}), 404
    flash("The page you requested could not be found.", "warning")
    return redirect(url_for("index"))


# --- Routes ---


@app.route("/api/health")
def api_health():
    """Health and capability check endpoint."""
    return jsonify(
        {
            "status": "ok",
            "ai_mode": get_ai_mode(),
            "gemini_configured": is_gemini_configured(),
            "rag_enabled": True,
            "supported_formats": sorted(ALLOWED_EXTENSIONS),
        }
    )


@app.route("/")
def index():
    """Modern homepage."""
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    """User registration page."""
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if len(full_name) < 2:
            flash("Please enter your full name (at least 2 characters).", "danger")
            return render_template("register.html", full_name=full_name, email=email), 400

        if not is_valid_email(email):
            flash("Please enter a valid email address.", "danger")
            return render_template("register.html", full_name=full_name, email=email), 400

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "danger")
            return render_template("register.html", full_name=full_name, email=email), 400

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("register.html", full_name=full_name, email=email), 400

        if database.get_user_by_email(email):
            flash("An account with this email already exists. Please log in.", "warning")
            return render_template("register.html", full_name=full_name, email=email), 409

        password_hash = generate_password_hash(password)
        user_id = database.create_user(full_name, email, password_hash)

        session["user_id"] = user_id
        session["user_name"] = full_name
        session["user_email"] = email

        flash("Account created successfully! Welcome to LegalEase AI.", "success")
        return redirect(url_for("dashboard"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    """User login page."""
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not is_valid_email(email) or not password:
            flash("Please enter both a valid email address and password.", "danger")
            return render_template("login.html", email=email), 400

        user = database.get_user_by_email(email)
        if not user or not check_password_hash(user["password_hash"], password):
            flash("Invalid email or password. Please try again.", "danger")
            return render_template("login.html", email=email), 401

        session["user_id"] = user["id"]
        session["user_name"] = user["full_name"]
        session["user_email"] = user["email"]

        flash(f"Welcome back, {user['full_name']}!", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html")


@app.route("/logout", methods=["GET", "POST"])
def logout():
    """Clear user session and redirect to homepage."""
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


@app.route("/dashboard")
@login_required
def dashboard():
    """User dashboard showing upload card and document history."""
    user_id = session["user_id"]
    documents = database.get_user_documents(user_id)
    stats = database.get_user_stats(user_id)
    return render_template(
        "dashboard.html",
        documents=documents,
        stats=stats,
        gemini_configured=is_gemini_configured(),
        ai_mode=get_ai_mode(),
    )


@app.route("/upload", methods=["POST"])
@login_required
def upload_document():
    """Handle PDF/DOCX/TXT upload, text extraction, RAG chunking, AI analysis, and SQLite storage."""
    if "document" not in request.files:
        flash("No file was selected. Please choose a PDF, DOCX, or TXT document.", "danger")
        return redirect(url_for("dashboard"))

    file = request.files["document"]
    if not file or not file.filename:
        flash("No file was selected. Please choose a PDF, DOCX, or TXT document.", "danger")
        return redirect(url_for("dashboard"))

    if not is_allowed_file(file.filename):
        flash("Unsupported file type. Please upload only PDF, DOCX, or TXT files.", "danger")
        return redirect(url_for("dashboard"))

    extension = get_file_extension(file.filename)
    original_filename = sanitize_upload_filename(file.filename, extension)
    stored_filename = f"{uuid.uuid4().hex}_{original_filename}"
    save_path = os.path.join(app.config["UPLOAD_FOLDER"], stored_filename)

    try:
        file.save(save_path)
    except OSError as exc:
        flash(f"Failed to save the uploaded file: {exc}", "danger")
        return redirect(url_for("dashboard"))

    try:
        extracted_text, page_texts, page_count = extract_text_from_file(save_path, extension)
        chunks = chunk_document(extracted_text, page_texts=page_texts)
        analysis = analyze_legal_document(extracted_text)
    except ValueError as exc:
        remove_uploaded_file(stored_filename)
        flash(str(exc), "danger")
        return redirect(url_for("dashboard"))
    except AIServiceError as exc:
        remove_uploaded_file(stored_filename)
        flash(str(exc), "danger")
        return redirect(url_for("dashboard"))
    except Exception as exc:
        remove_uploaded_file(stored_filename)
        flash(f"Unexpected error while processing document: {exc}", "danger")
        return redirect(url_for("dashboard"))

    doc_id = database.save_document(
        user_id=session["user_id"],
        original_filename=original_filename,
        stored_filename=stored_filename,
        file_type=extension.upper(),
        original_text=extracted_text,
        analysis=analysis,
        chunks=chunks,
        page_count=page_count,
    )

    mode_label = "Gemini AI" if analysis.get("analysis_mode") == "gemini" else "Local Mode (RAG + NLP)"
    flash(f'"{original_filename}" was analyzed ({mode_label}) and indexed for RAG chat!', "success")
    return redirect(url_for("view_document", doc_id=doc_id))


@app.route("/document/<int:doc_id>")
@login_required
def view_document(doc_id):
    """Display simplified analysis, extracted insights, terms glossary, and RAG chatbot."""
    user_id = session["user_id"]
    doc = database.get_document_by_id(doc_id, user_id)
    if not doc:
        flash("Document not found.", "warning")
        return redirect(url_for("dashboard"))

    # Lazily index RAG chunks for any document uploaded before chunking was introduced
    chunks = database.get_document_chunks(doc_id)
    if not chunks and doc["original_text"]:
        new_chunks = chunk_document(doc["original_text"])
        database.save_document_chunks(doc_id, new_chunks)
        chunks = new_chunks

    raw_terms = safe_load_json_list(doc["terms_json"]) if "terms_json" in doc.keys() else []
    if not raw_terms and doc["original_text"]:
        raw_terms = find_terms_in_text(doc["original_text"], max_terms=30)

    raw_history = database.get_chat_history(doc_id, user_id)
    chat_history = []
    for msg in raw_history:
        sources = safe_load_json_list(msg["sources_json"]) if "sources_json" in msg.keys() else []
        chat_history.append(
            {
                "role": msg["role"],
                "message": msg["message"],
                "sources": sources,
                "mode": msg["mode"] if "mode" in msg.keys() else "local",
                "created_at": msg["created_at"],
            }
        )

    return render_template(
        "document.html",
        document=doc,
        clauses=safe_load_json_list(doc["clauses_json"]),
        rights=safe_load_json_list(doc["rights_json"]),
        obligations=safe_load_json_list(doc["obligations_json"]),
        deadlines=safe_load_json_list(doc["deadlines_json"]),
        terms=raw_terms,
        chunk_count=len(chunks),
        chat_history=chat_history,
        ai_mode=get_ai_mode(),
        gemini_configured=is_gemini_configured(),
    )


@app.route("/document/<int:doc_id>/reanalyze", methods=["POST"])
@login_required
def reanalyze_document(doc_id):
    """Re-run document analysis using the currently configured AI engine (Gemini or Local)."""
    user_id = session["user_id"]
    doc = database.get_document_by_id(doc_id, user_id)
    if not doc:
        flash("Document not found.", "warning")
        return redirect(url_for("dashboard"))

    try:
        analysis = analyze_legal_document(doc["original_text"])
    except AIServiceError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("view_document", doc_id=doc_id))

    database.update_document_analysis(doc_id, user_id, analysis)
    if not database.get_document_chunks(doc_id):
        database.save_document_chunks(doc_id, chunk_document(doc["original_text"]))

    mode_label = "Gemini AI" if analysis.get("analysis_mode") == "gemini" else "Local Mode"
    flash(f"Document re-analyzed successfully using {mode_label}.", "success")
    return redirect(url_for("view_document", doc_id=doc_id))


@app.route("/document/<int:doc_id>/export")
@login_required
def export_document(doc_id):
    """Download a plain-text analysis report for the document."""
    user_id = session["user_id"]
    doc = database.get_document_by_id(doc_id, user_id)
    if not doc:
        flash("Document not found.", "warning")
        return redirect(url_for("dashboard"))

    clauses = safe_load_json_list(doc["clauses_json"])
    rights = safe_load_json_list(doc["rights_json"])
    obligations = safe_load_json_list(doc["obligations_json"])
    deadlines = safe_load_json_list(doc["deadlines_json"])
    terms = safe_load_json_list(doc["terms_json"]) if "terms_json" in doc.keys() else []
    mode_val = doc["analysis_mode"] if "analysis_mode" in doc.keys() else "local"

    def fmt_list(items, fallback):
        return "\n".join(f"  - {item}" for item in items) if items else f"  {fallback}"

    terms_block = (
        "\n".join(f"  - {t.get('term')}: {t.get('definition')}" for t in terms)
        if terms
        else "  No dictionary terms matched."
    )

    report = (
        f"LEGALEASE AI — DOCUMENT ANALYSIS REPORT\n"
        f"{'=' * 52}\n"
        f"Document: {doc['original_filename']}\n"
        f"File Type: {doc['file_type']}\n"
        f"Analysis Mode: {'Gemini AI' if mode_val == 'gemini' else 'Local Mode (Extractive NLP + RAG)'}\n"
        f"Analyzed On: {doc['created_at']}\n\n"
        f"SUMMARY\n{'-' * 52}\n{doc['summary']}\n\n"
        f"PLAIN-ENGLISH EXPLANATION\n{'-' * 52}\n{doc['simplified_text']}\n\n"
        f"KEY CLAUSES ({len(clauses)})\n{'-' * 52}\n{fmt_list(clauses, 'None identified.')}\n\n"
        f"RIGHTS ({len(rights)})\n{'-' * 52}\n{fmt_list(rights, 'None identified.')}\n\n"
        f"OBLIGATIONS ({len(obligations)})\n{'-' * 52}\n{fmt_list(obligations, 'None identified.')}\n\n"
        f"DEADLINES & TIME LIMITS ({len(deadlines)})\n{'-' * 52}\n{fmt_list(deadlines, 'None identified.')}\n\n"
        f"PLAIN-LANGUAGE LEGAL TERMS ({len(terms)})\n{'-' * 52}\n{terms_block}\n\n"
        f"Disclaimer: LegalEase AI provides informational assistance only and does not replace professional legal advice.\n"
    )

    base_name = os.path.splitext(doc["original_filename"])[0]
    download_name = f"{secure_filename(base_name) or 'document'}_legalease_report.txt"
    return Response(
        report,
        mimetype="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{download_name}"'},
    )


@app.route("/document/<int:doc_id>/delete", methods=["POST"])
@login_required
def delete_document(doc_id):
    """Delete an analyzed document, its RAG chunks, chat history, and uploaded file."""
    stored_filename = database.delete_document_by_id(doc_id, session["user_id"])
    if stored_filename is None:
        flash("Document not found.", "warning")
        return redirect(url_for("dashboard"))

    remove_uploaded_file(stored_filename)
    flash("Document deleted from your history.", "info")
    return redirect(url_for("dashboard"))


@app.route("/api/chat/<int:doc_id>", methods=["POST"])
@login_required
def chat_with_document(doc_id):
    """API endpoint for the RAG-based document chatbot."""
    user_id = session["user_id"]
    doc = database.get_document_by_id(doc_id, user_id)
    if not doc:
        return jsonify({"error": "Document not found."}), 404

    payload = request.get_json(silent=True) or {}
    question = str(payload.get("question", "")).strip()

    if not question:
        return jsonify({"error": "Please enter a question."}), 400
    if len(question) > 1000:
        return jsonify({"error": "Question is too long (maximum 1000 characters)."}), 400

    history = database.get_chat_history(doc_id, user_id)
    chunks = database.get_document_chunks(doc_id)
    if not chunks and doc["original_text"]:
        chunks = chunk_document(doc["original_text"])
        database.save_document_chunks(doc_id, chunks)

    try:
        result = answer_document_question(
            doc["original_text"],
            question,
            chat_history=history,
            chunks=chunks,
        )
    except AIServiceError as exc:
        return jsonify({"error": str(exc)}), 502

    answer = result["answer"]
    sources = result.get("sources", [])
    mode = result.get("mode", get_ai_mode())

    database.save_chat_message(doc_id, user_id, "user", question, sources=[], mode=mode)
    database.save_chat_message(doc_id, user_id, "assistant", answer, sources=sources, mode=mode)

    return jsonify({"answer": answer, "sources": sources, "mode": mode})


@app.route("/api/chat/<int:doc_id>/clear", methods=["POST"])
@login_required
def clear_document_chat(doc_id):
    """Clear all saved chat messages for a document."""
    user_id = session["user_id"]
    doc = database.get_document_by_id(doc_id, user_id)
    if not doc:
        return jsonify({"error": "Document not found."}), 404

    deleted = database.clear_chat_history(doc_id, user_id)
    return jsonify({"cleared": deleted})


@app.route("/dictionary")
def dictionary():
    """Simple searchable legal dictionary page."""
    categories = sorted({item["category"] for item in LEGAL_TERMS})
    sorted_terms = sorted(LEGAL_TERMS, key=lambda x: x["term"].lower())
    return render_template("dictionary.html", terms=sorted_terms, categories=categories)


if __name__ == "__main__":
    app.run(debug=True, port=5000)
