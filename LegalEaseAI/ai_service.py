"""Google Gemini AI and Local NLP/RAG integration for LegalEase AI."""

import json
import math
import os
import re
from collections import Counter

from google import genai
from google.genai import types

from legal_terms import find_terms_in_text, simplify_legalese
from rag_engine import (
    STOPWORDS,
    answer_from_chunks_local,
    build_rag_context,
    chunk_document,
    retrieve_relevant_chunks,
    tokenize,
)

DEFAULT_MODEL = "gemini-3.8-flash"
MAX_DOCUMENT_CHARS = 60000

_CLAUSE_KEYWORDS = re.compile(
    r"\b(termination|confidential|non-disclosure|nda|indemnif|liability|warranty|payment|rent|fee|"
    r"penalty|late fee|security deposit|arbitration|jurisdiction|governing law|force majeure|"
    r"severability|renewal|auto-renewal|amendment|waiver|intellectual property|copyright|non-compete|"
    r"non-solicitation|sublease|notice|breach|default|dispute|assignment|escrow|grace period)\b",
    re.IGNORECASE,
)
_RIGHTS_RE = re.compile(
    r"\b(entitled to|has the right|have the right|rights? of|may\s+(?:request|terminate|cancel|receive|use|access|inspect|withhold|cure)|"
    r"permitted to|allowed to|shall receive|will receive|refund(?:able|ed)?|protected|right to|at (?:its|their|his|her|your) option)\b",
    re.IGNORECASE,
)
_OBLIGATIONS_RE = re.compile(
    r"\b(shall not|must not|shall\s+\w+|must\s+\w+|is required to|are required to|agrees? to|"
    r"responsible for|obligated to|obligation to|duty to|undertakes? to|will pay|shall pay|shall remit|"
    r"shall maintain|shall keep|shall comply|shall provide|shall return|shall indemnify)\b",
    re.IGNORECASE,
)
_DEADLINES_RE = re.compile(
    r"(\b\d+\s*(?:calendar\s+|business\s+|working\s+)?(?:day|days|week|weeks|month|months|year|years|hour|hours)\b|"
    r"\b(?:first|second|third|fourth|fifth|tenth|fifteenth|last)\s+(?:calendar\s+|business\s+)?day\b|"
    r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2}(?:,?\s+\d{4})?\b|"
    r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|"
    r"\b(?:no later than|within|prior to|notice period|grace period|effective date|expir(?:es?|ation|y)|due (?:on|by)|deadline|monthly|quarterly|annually)\b)",
    re.IGNORECASE,
)


class AIServiceError(Exception):
    """Raised when Gemini AI cannot be called or returns an unusable response."""


def is_gemini_configured():
    """Return True if a non-empty, non-placeholder GEMINI_API_KEY is available."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return False
    lower = key.lower()
    if "your_" in lower or "placeholder" in lower or "replace_with" in lower:
        return False
    return True


def get_ai_mode():
    """Return the active AI engine mode: 'gemini' or 'local'."""
    return "gemini" if is_gemini_configured() else "local"


def _get_client():
    """Initialize and return a Google GenAI client using GEMINI_API_KEY."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise AIServiceError(
            "GEMINI_API_KEY is not set. Please add your Gemini API key to the .env file "
            "or environment variables and restart the server."
        )
    return genai.Client(api_key=api_key)


def _get_model_name():
    """Return the configured Gemini model name."""
    return os.environ.get("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def _clean_json_text(raw_text):
    """Strip optional markdown code fences around a JSON response."""
    text = (raw_text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _ensure_string_list(value):
    """Convert a JSON field safely into a clean list of non-empty strings."""
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _split_document_sentences(text):
    """Split legal text into clean, readable sentences preserving order."""
    sentences = []
    for raw_line in re.split(r"\n+", text or ""):
        cleaned = re.sub(r"\s+", " ", raw_line).strip()
        if not cleaned:
            continue
        for part in re.split(r"(?<=[.!?])\s+", cleaned):
            s = part.strip()
            if len(s.split()) >= 5:
                sentences.append(s)
    return sentences


def _dedupe_items(items, limit=12):
    """Remove near-duplicate extracted sentences/clauses while keeping order."""
    seen = set()
    unique = []
    for item in items:
        clean = re.sub(r"\s+", " ", (item or "")).strip()
        if len(clean) < 12:
            continue
        key = re.sub(r"[^a-z0-9]", "", clean.lower())[:90]
        if key in seen:
            continue
        seen.add(key)
        if len(clean) > 260:
            clean = clean[:257].rsplit(" ", 1)[0] + "..."
        unique.append(clean)
        if len(unique) >= limit:
            break
    return unique


def _extractive_summary(sentences, max_sentences=4):
    """Produce a deterministic TF-IDF extractive summary preserving reading order."""
    if not sentences:
        return "This document does not contain enough sentences to summarize."
    if len(sentences) <= max_sentences:
        return " ".join(simplify_legalese(s) for s in sentences)

    tokenized = [tokenize(s) for s in sentences]
    df = Counter()
    for toks in tokenized:
        for t in set(toks):
            df[t] += 1
    n = len(sentences)
    idf = {t: math.log((1.0 + n) / (1.0 + count)) + 1.0 for t, count in df.items()}

    scored = []
    for idx, (sent, toks) in enumerate(zip(sentences, tokenized)):
        if not toks:
            continue
        tf = Counter(toks)
        # TF-IDF density normalized slightly for sentence length
        length_norm = max(4.0, math.sqrt(len(toks)))
        score = sum((1.0 + math.log(c)) * idf.get(t, 1.0) for t, c in tf.items()) / length_norm

        # Slight boost for intro/overview sentences and core legal signals
        if idx < 2:
            score *= 1.25
        if _CLAUSE_KEYWORDS.search(sent):
            score *= 1.15
        if _DEADLINES_RE.search(sent):
            score *= 1.1
        if re.search(r"\$\s?\d|\d+%", sent):
            score *= 1.15

        scored.append((score, idx, sent))

    scored.sort(key=lambda x: x[0], reverse=True)
    chosen = sorted(scored[:max_sentences], key=lambda x: x[1])
    return " ".join(simplify_legalese(sent) for _, _, sent in chosen)


def _extract_clauses_local(text, sentences):
    """Extract notable titled clauses or topic-bearing legal provisions."""
    clauses = []
    heading_re = re.compile(
        r"^(?:(?:ARTICLE|SECTION|CLAUSE)\s+[IVXLC\d]+[\.:;\s-]*.*|\d+(?:\.\d+)*[\.\)]\s+[A-Z][^\n]{2,80})$"
    )
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if heading_re.match(line) and len(line) <= 100:
            clauses.append(line)

    for sent in sentences:
        if _CLAUSE_KEYWORDS.search(sent):
            clauses.append(simplify_legalese(sent))
        if len(clauses) >= 18:
            break

    return _dedupe_items(clauses, limit=12)


def analyze_legal_document_local(document_text):
    """
    Analyze a legal document locally (no external API required) using real
    extractive summarization, regex-based legal clause/rights/obligations/deadline
    detection, and plain-language legalese simplification.
    """
    text = (document_text or "").strip()
    sentences = _split_document_sentences(text)

    summary = _extractive_summary(sentences, max_sentences=4)

    # Simplify paragraph by paragraph for readability
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]
    simplified_paragraphs = [simplify_legalese(p) for p in paragraphs]
    simplified_text = "\n\n".join(simplified_paragraphs)
    if not simplified_text:
        simplified_text = summary

    clauses = _extract_clauses_local(text, sentences)
    rights = _dedupe_items(
        [simplify_legalese(s) for s in sentences if _RIGHTS_RE.search(s)],
        limit=10,
    )
    obligations = _dedupe_items(
        [simplify_legalese(s) for s in sentences if _OBLIGATIONS_RE.search(s)],
        limit=10,
    )
    deadlines = _dedupe_items(
        [simplify_legalese(s) for s in sentences if _DEADLINES_RE.search(s)],
        limit=10,
    )
    glossary_terms = find_terms_in_text(text, max_terms=30)

    return {
        "summary": summary,
        "simplified_text": simplified_text,
        "clauses": clauses,
        "rights": rights,
        "obligations": obligations,
        "deadlines": deadlines,
        "terms": glossary_terms,
        "analysis_mode": "local",
    }


def analyze_legal_document(document_text, force_mode=None):
    """
    Analyze a legal document using Gemini AI when configured, or automatically
    use Local Mode (extractive NLP + plain-language mapping) when no API key is set.
    """
    mode = force_mode or get_ai_mode()
    if mode == "local":
        return analyze_legal_document_local(document_text)

    client = _get_client()
    model = _get_model_name()

    trimmed_text = document_text[:MAX_DOCUMENT_CHARS]
    truncation_note = ""
    if len(document_text) > MAX_DOCUMENT_CHARS:
        truncation_note = (
            f"\n(Note: Only the first {MAX_DOCUMENT_CHARS:,} characters of this document were analyzed.)\n"
        )

    prompt = f"""
You are a helpful legal document simplifier. Read the document below and explain it in clear,
beginner-friendly English. Do NOT invent facts that are not in the document.

Return ONLY a valid JSON object with exactly these keys:
{{
  "summary": "A concise 3-5 sentence summary of what this document is about and the main takeaway.",
  "simplified_text": "A clear, plain-English explanation of the entire document broken into readable paragraphs.",
  "clauses": ["Short plain-English description of each important clause"],
  "rights": ["Rights or protections granted to the parties"],
  "obligations": ["Duties, payments, rules, or responsibilities required"],
  "deadlines": ["Specific dates, durations, notice periods, or time limits"]
}}

If a category has no items in the document, return an empty list [].
{truncation_note}
DOCUMENT TEXT:
\"\"\"
{trimmed_text}
\"\"\"
"""

    try:
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.2,
            ),
        )
    except Exception as exc:
        raise AIServiceError(f"Gemini API request failed: {exc}") from exc

    raw_output = _clean_json_text(getattr(response, "text", ""))
    if not raw_output:
        raise AIServiceError("Gemini AI returned an empty response. Please try again.")

    try:
        data = json.loads(raw_output)
    except json.JSONDecodeError as exc:
        raise AIServiceError(
            "Gemini AI returned a response in an unexpected format. Please try uploading again."
        ) from exc

    if not isinstance(data, dict):
        raise AIServiceError("Gemini AI did not return a valid structured analysis.")

    summary = str(data.get("summary", "")).strip()
    simplified_text = str(data.get("simplified_text", "")).strip()
    if not summary and not simplified_text:
        raise AIServiceError("Gemini AI returned incomplete analysis results. Please try again.")

    if truncation_note and simplified_text:
        simplified_text = f"{simplified_text}\n\n{truncation_note.strip()}"

    return {
        "summary": summary or "Summary not available.",
        "simplified_text": simplified_text or summary,
        "clauses": _ensure_string_list(data.get("clauses")),
        "rights": _ensure_string_list(data.get("rights")),
        "obligations": _ensure_string_list(data.get("obligations")),
        "deadlines": _ensure_string_list(data.get("deadlines")),
        "terms": find_terms_in_text(document_text, max_terms=30),
        "analysis_mode": "gemini",
    }


def answer_document_question(document_text, question, chat_history=None, chunks=None):
    """
    Answer a user's question using RAG (chunk retrieval + grounded generation).

    Uses Google Gemini AI grounded in the top retrieved chunks when GEMINI_API_KEY
    is configured; otherwise uses Local RAG extractive plain-English answering.

    Returns a dict: {"answer": str, "sources": list[dict], "mode": "gemini" | "local"}.
    """
    if not chunks:
        chunks = chunk_document(document_text)

    retrieved = retrieve_relevant_chunks(question, chunks, top_k=4, min_score=0.05)

    if not is_gemini_configured():
        answer, cited_sources = answer_from_chunks_local(
            question,
            retrieved,
            simplify_fn=simplify_legalese,
        )
        return {
            "answer": answer,
            "sources": _format_sources_for_api(cited_sources),
            "mode": "local",
        }

    client = _get_client()
    model = _get_model_name()

    # Use retrieved RAG context; if retrieval returned nothing, fall back to trimmed excerpt
    if retrieved:
        rag_context = build_rag_context(retrieved)
    else:
        rag_context = document_text[:12000]

    history_lines = []
    for item in (chat_history or [])[-6:]:
        role_label = "User" if item["role"] == "user" else "Assistant"
        history_lines.append(f"{role_label}: {item['message']}")
    history_block = "\n".join(history_lines) if history_lines else "No previous messages."

    prompt = f"""
You are LegalEase AI, a friendly assistant that explains uploaded legal documents in plain English.
Answer the user's question using ONLY the retrieved document excerpts below.
- Cite relevant source numbers (e.g., [Source 1]) when referring to specific clauses.
- If the answer is not in the retrieved excerpts, clearly say: "I could not find that information in this document."
- Keep your answer clear, concise, and easy to understand.
- Remind the user if appropriate that you provide informational help, not professional legal advice.

RETRIEVED DOCUMENT EXCERPTS:
\"\"\"
{rag_context}
\"\"\"

RECENT CONVERSATION:
{history_block}

USER QUESTION:
{question.strip()}
"""

    try:
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.2),
        )
    except Exception as exc:
        raise AIServiceError(f"Gemini API request failed: {exc}") from exc

    answer = (getattr(response, "text", "") or "").strip()
    if not answer:
        raise AIServiceError("Gemini AI returned an empty answer. Please try again.")

    return {
        "answer": answer,
        "sources": _format_sources_for_api(retrieved),
        "mode": "gemini",
    }


def _format_sources_for_api(sources):
    """Strip full chunk content to lightweight citation dicts for UI and DB storage."""
    formatted = []
    for ch in sources or []:
        formatted.append(
            {
                "chunk_index": ch.get("chunk_index", 0),
                "section_title": ch.get("section_title") or "General Provisions",
                "page_number": ch.get("page_number"),
                "score": ch.get("score", 0.0),
                "snippet": ch.get("snippet", ""),
            }
        )
    return formatted
