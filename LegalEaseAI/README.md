# LegalEase AI – Legal Document Simplifier

**LegalEase AI** is a full-stack web application built with **Python Flask**, **SQLite**, **PyPDF**, **python-docx**, a **local TF-IDF RAG engine**, and optional **Google Gemini AI** integration to turn complex legal documents into easy-to-understand English.

> **Disclaimer:** LegalEase AI provides informational assistance only and does not replace professional legal advice.

---

## Features

- Modern, mobile-friendly **navy blue, white, and light blue** legal-tech UI (Bootstrap 5)
- **Login & Registration** with hashed passwords, password visibility toggles, and session authentication
- **User Dashboard** with document stats (Total, PDF, DOCX, TXT, RAG Questions), drag-and-drop upload, and searchable document history
- **PDF, DOCX & TXT Upload** with automatic text extraction:
  - PDF per-page text extraction using `pypdf` (preserving page numbers for RAG citations)
  - DOCX paragraph and **table** extraction using `python-docx`
  - TXT UTF-8 / Latin-1 decoding
- **Plain-Language Legal Interpretation**:
  - Concise document summary & plain-English simplified text (with Copy buttons)
  - Automatic detection of legal terms/jargon found in the document with plain-English meanings and excerpts
  - Extracted **clauses**, **rights**, **obligations**, and **deadlines**
  - Downloadable plain-text analysis report (**Export Report**)
- **RAG-Based Document Q&A Chatbot**:
  - Splits documents into overlapping, section-aware chunks stored in SQLite (`document_chunks`)
  - Retrieves top relevant chunks using TF-IDF cosine similarity + legal synonym expansion
  - Displays expandable **source citations** (chunk #, page #, section title, relevance %, snippet) persisted in chat history
  - Instant quick-question chips and **Clear Chat** button
- **Dual AI Modes**:
  - **Local Mode (default when `GEMINI_API_KEY` is not set):** Works 100% offline using extractive summarization, plain-language legal mapping, and grounded TF-IDF RAG answering.
  - **Gemini AI Mode (when `GEMINI_API_KEY` is set in `.env`):** Uses Google Gemini (`gemini-3.8-flash` by default) grounded in the retrieved RAG chunks, plus one-click **Re-analyze** for existing documents.
- **Simple Legal Dictionary** (42 common legal terms) with instant search and category filters

---

## Project Structure

```text
LegalEase-AI/
├── app.py              # Main Flask application, upload extractors, and routes
├── database.py         # SQLite setup, safe migrations, chunk & chat storage
├── ai_service.py       # Gemini AI & Local Mode document analysis + RAG Q&A
├── rag_engine.py       # Document chunking, TF-IDF + synonym retrieval, citations
├── legal_terms.py      # Built-in legal dictionary & plain-English simplifier
├── requirements.txt    # Python dependencies
├── .env.example        # Optional Gemini API environment variable template
├── tests/
│   └── test_app.py     # Automated end-to-end pytest suite (PDF, DOCX, TXT, RAG, Auth)
├── static/
│   ├── css/style.css   # Custom navy/white/light-blue theme
│   └── js/main.js      # Upload UX, search, RAG chat citations, copy, dictionary
├── templates/
│   ├── base.html       # Shared layout, navbar, disclaimer, footer
│   ├── index.html      # Homepage
│   ├── login.html      # Login page
│   ├── register.html   # Registration page
│   ├── dashboard.html  # Upload & document history dashboard
│   ├── document.html   # Analysis view, plain terms & RAG AI chatbot
│   └── dictionary.html # Searchable legal dictionary
├── instance/           # Created automatically for legalease.db
└── uploads/            # Created automatically for uploaded files
```

---

## Installation & Setup

### 1. Create a virtual environment and install dependencies

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1   # Windows PowerShell
pip install -r requirements.txt
```

### 2. Optional: Configure Google Gemini AI

By default, LegalEase AI runs immediately in **Local Mode** with no API key required. To enable Gemini AI:

1. Copy `.env.example` to `.env`.
2. Add your API key from [Google AI Studio](https://aistudio.google.com/):
   ```env
   GEMINI_API_KEY=your_actual_gemini_api_key
   GEMINI_MODEL=gemini-3.8-flash
   SECRET_KEY=replace_with_a_long_random_string
   ```

### 3. Run the application

```bash
python app.py
```

Open your browser at: **http://127.0.0.1:5000**

### 4. Run automated tests

```bash
pytest -v
```
