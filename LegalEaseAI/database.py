"""SQLite database helpers for LegalEase AI."""

import json
import os
import sqlite3

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# Use writable temporary storage on Vercel
if os.environ.get("VERCEL"):
    RUNTIME_DIR = "/tmp/legalease"
else:
    RUNTIME_DIR = BASE_DIR

INSTANCE_DIR = os.path.join(RUNTIME_DIR, "instance")
DB_PATH = os.path.join(INSTANCE_DIR, "legalease.db")

def get_connection(db_path=None):
    """Open a SQLite connection with row access by column name."""
    target = db_path or DB_PATH
    os.makedirs(os.path.dirname(target), exist_ok=True)
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _ensure_column(conn, table_name, column_name, column_def):
    """Safely add a column to an existing SQLite table if missing."""
    existing = {
        row["name"]
        for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    }
    if column_name not in existing:
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def}")


def init_db(db_path=None):
    """Create database tables and safely migrate existing schemas."""
    conn = get_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                file_type TEXT NOT NULL,
                original_text TEXT NOT NULL,
                simplified_text TEXT NOT NULL,
                summary TEXT NOT NULL,
                clauses_json TEXT NOT NULL DEFAULT '[]',
                rights_json TEXT NOT NULL DEFAULT '[]',
                obligations_json TEXT NOT NULL DEFAULT '[]',
                deadlines_json TEXT NOT NULL DEFAULT '[]',
                terms_json TEXT NOT NULL DEFAULT '[]',
                analysis_mode TEXT NOT NULL DEFAULT 'local',
                word_count INTEGER NOT NULL DEFAULT 0,
                page_count INTEGER,
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS document_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id INTEGER NOT NULL,
                chunk_index INTEGER NOT NULL,
                section_title TEXT NOT NULL DEFAULT 'General Provisions',
                content TEXT NOT NULL,
                word_count INTEGER NOT NULL DEFAULT 0,
                page_number INTEGER,
                FOREIGN KEY (document_id) REFERENCES documents (id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_chunks_document_id
                ON document_chunks (document_id, chunk_index);

            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                message TEXT NOT NULL,
                sources_json TEXT NOT NULL DEFAULT '[]',
                mode TEXT NOT NULL DEFAULT 'local',
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (document_id) REFERENCES documents (id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
            );
            """
        )

        # Safe migrations for pre-existing databases created with the earlier schema
        _ensure_column(conn, "documents", "terms_json", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "documents", "analysis_mode", "TEXT NOT NULL DEFAULT 'local'")
        _ensure_column(conn, "documents", "word_count", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "documents", "page_count", "INTEGER")
        _ensure_column(conn, "chat_messages", "sources_json", "TEXT NOT NULL DEFAULT '[]'")
        _ensure_column(conn, "chat_messages", "mode", "TEXT NOT NULL DEFAULT 'local'")

        conn.commit()
    finally:
        conn.close()


def create_user(full_name, email, password_hash, db_path=None):
    """Insert a new user and return the new user ID."""
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "INSERT INTO users (full_name, email, password_hash) VALUES (?, ?, ?)",
            (full_name.strip(), email.strip().lower(), password_hash),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def get_user_by_email(email, db_path=None):
    """Fetch a user row by email address."""
    conn = get_connection(db_path)
    try:
        return conn.execute(
            "SELECT * FROM users WHERE email = ?",
            (email.strip().lower(),),
        ).fetchone()
    finally:
        conn.close()


def save_document(
    user_id,
    original_filename,
    stored_filename,
    file_type,
    original_text,
    analysis,
    chunks=None,
    page_count=None,
    db_path=None,
):
    """Save an analyzed document and its RAG chunks, returning the new document ID."""
    word_count = len((original_text or "").split())
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            """
            INSERT INTO documents (
                user_id,
                original_filename,
                stored_filename,
                file_type,
                original_text,
                simplified_text,
                summary,
                clauses_json,
                rights_json,
                obligations_json,
                deadlines_json,
                terms_json,
                analysis_mode,
                word_count,
                page_count
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                original_filename,
                stored_filename,
                file_type,
                original_text,
                analysis["simplified_text"],
                analysis["summary"],
                json.dumps(analysis.get("clauses", [])),
                json.dumps(analysis.get("rights", [])),
                json.dumps(analysis.get("obligations", [])),
                json.dumps(analysis.get("deadlines", [])),
                json.dumps(analysis.get("terms", [])),
                analysis.get("analysis_mode", "local"),
                word_count,
                page_count,
            ),
        )
        doc_id = cursor.lastrowid

        if chunks:
            conn.executemany(
                """
                INSERT INTO document_chunks (
                    document_id, chunk_index, section_title, content, word_count, page_number
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        doc_id,
                        ch["chunk_index"],
                        ch.get("section_title", "General Provisions"),
                        ch["content"],
                        ch.get("word_count", len(ch["content"].split())),
                        ch.get("page_number"),
                    )
                    for ch in chunks
                ],
            )

        conn.commit()
        return doc_id
    finally:
        conn.close()


def update_document_analysis(doc_id, user_id, analysis, db_path=None):
    """Update the AI analysis fields for an existing document owned by the user."""
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            """
            UPDATE documents
            SET simplified_text = ?,
                summary = ?,
                clauses_json = ?,
                rights_json = ?,
                obligations_json = ?,
                deadlines_json = ?,
                terms_json = ?,
                analysis_mode = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                analysis["simplified_text"],
                analysis["summary"],
                json.dumps(analysis.get("clauses", [])),
                json.dumps(analysis.get("rights", [])),
                json.dumps(analysis.get("obligations", [])),
                json.dumps(analysis.get("deadlines", [])),
                json.dumps(analysis.get("terms", [])),
                analysis.get("analysis_mode", "local"),
                doc_id,
                user_id,
            ),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def save_document_chunks(document_id, chunks, db_path=None):
    """Replace all RAG chunks stored for a document."""
    conn = get_connection(db_path)
    try:
        conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (document_id,))
        if chunks:
            conn.executemany(
                """
                INSERT INTO document_chunks (
                    document_id, chunk_index, section_title, content, word_count, page_number
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        document_id,
                        ch["chunk_index"],
                        ch.get("section_title", "General Provisions"),
                        ch["content"],
                        ch.get("word_count", len(ch["content"].split())),
                        ch.get("page_number"),
                    )
                    for ch in chunks
                ],
            )
        conn.commit()
    finally:
        conn.close()


def get_document_chunks(document_id, db_path=None):
    """Return ordered RAG chunks for a document."""
    conn = get_connection(db_path)
    try:
        return conn.execute(
            """
            SELECT chunk_index, section_title, content, word_count, page_number
            FROM document_chunks
            WHERE document_id = ?
            ORDER BY chunk_index ASC
            """,
            (document_id,),
        ).fetchall()
    finally:
        conn.close()


def get_user_documents(user_id, db_path=None):
    """List all documents belonging to a user, newest first."""
    conn = get_connection(db_path)
    try:
        return conn.execute(
            """
            SELECT id, original_filename, file_type, summary, analysis_mode, word_count, created_at
            FROM documents
            WHERE user_id = ?
            ORDER BY id DESC
            """,
            (user_id,),
        ).fetchall()
    finally:
        conn.close()


def get_document_by_id(doc_id, user_id, db_path=None):
    """Fetch a single document owned by the given user."""
    conn = get_connection(db_path)
    try:
        return conn.execute(
            "SELECT * FROM documents WHERE id = ? AND user_id = ?",
            (doc_id, user_id),
        ).fetchone()
    finally:
        conn.close()


def delete_document_by_id(doc_id, user_id, db_path=None):
    """Delete a user's document (and cascaded chunks/chats) and return its stored filename."""
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT stored_filename FROM documents WHERE id = ? AND user_id = ?",
            (doc_id, user_id),
        ).fetchone()
        if not row:
            return None
        conn.execute(
            "DELETE FROM documents WHERE id = ? AND user_id = ?",
            (doc_id, user_id),
        )
        conn.commit()
        return row["stored_filename"]
    finally:
        conn.close()


def save_chat_message(document_id, user_id, role, message, sources=None, mode="local", db_path=None):
    """Persist a single chatbot message along with optional RAG citation sources."""
    conn = get_connection(db_path)
    try:
        conn.execute(
            """
            INSERT INTO chat_messages (document_id, user_id, role, message, sources_json, mode)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                document_id,
                user_id,
                role,
                message,
                json.dumps(sources or []),
                mode or "local",
            ),
        )
        conn.commit()
    finally:
        conn.close()


def get_chat_history(document_id, user_id, db_path=None):
    """Return ordered chat history for a document owned by the user."""
    conn = get_connection(db_path)
    try:
        return conn.execute(
            """
            SELECT role, message, sources_json, mode, created_at
            FROM chat_messages
            WHERE document_id = ? AND user_id = ?
            ORDER BY id ASC
            """,
            (document_id, user_id),
        ).fetchall()
    finally:
        conn.close()


def clear_chat_history(document_id, user_id, db_path=None):
    """Delete all chat messages for a document owned by the user."""
    conn = get_connection(db_path)
    try:
        cursor = conn.execute(
            "DELETE FROM chat_messages WHERE document_id = ? AND user_id = ?",
            (document_id, user_id),
        )
        conn.commit()
        return cursor.rowcount
    finally:
        conn.close()


def get_user_stats(user_id, db_path=None):
    """Return summary counts for the user dashboard."""
    conn = get_connection(db_path)
    try:
        doc_stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total_docs,
                SUM(CASE WHEN file_type = 'PDF' THEN 1 ELSE 0 END) AS pdf_count,
                SUM(CASE WHEN file_type = 'DOCX' THEN 1 ELSE 0 END) AS docx_count,
                SUM(CASE WHEN file_type = 'TXT' THEN 1 ELSE 0 END) AS txt_count
            FROM documents
            WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()
        chat_stats = conn.execute(
            """
            SELECT COUNT(*) AS total_chats
            FROM chat_messages
            WHERE user_id = ? AND role = 'user'
            """,
            (user_id,),
        ).fetchone()
        return {
            "total_docs": doc_stats["total_docs"] or 0,
            "pdf_count": doc_stats["pdf_count"] or 0,
            "docx_count": doc_stats["docx_count"] or 0,
            "txt_count": doc_stats["txt_count"] or 0,
            "total_chats": chat_stats["total_chats"] or 0,
        }
    finally:
        conn.close()
