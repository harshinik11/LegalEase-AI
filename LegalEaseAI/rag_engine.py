"""Lightweight, dependency-free RAG chunking, indexing, and retrieval engine for LegalEase AI."""

import math
import re
from collections import Counter

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "then", "else", "when", "at", "by", "for",
    "with", "about", "against", "between", "into", "through", "during", "before", "after",
    "above", "below", "to", "from", "up", "down", "in", "out", "on", "off", "over", "under",
    "again", "further", "once", "here", "there", "where", "why", "how", "all", "any", "both",
    "each", "few", "more", "most", "other", "some", "such", "no", "nor", "not", "only", "own",
    "same", "so", "than", "too", "very", "s", "t", "can", "will", "just", "don", "should",
    "now", "is", "are", "was", "were", "be", "been", "being", "have", "has", "had", "do",
    "does", "did", "what", "which", "who", "whom", "this", "that", "these", "those", "am",
    "it", "its", "of", "as", "i", "me", "my", "you", "your", "we", "our", "they", "their",
    "them", "he", "she", "him", "her", "his", "would", "could", "may", "might", "also",
    "please", "tell", "explain", "document", "contract", "agreement", "section", "clause",
}

# Legal domain synonym groups for query expansion during retrieval
SYNONYM_GROUPS = [
    {"cancel", "cancellation", "terminate", "termination", "end", "quit", "exit", "break", "withdraw"},
    {"fee", "fees", "cost", "costs", "price", "charge", "charges", "penalty", "penalties", "fine", "late", "payment", "pay", "rent", "remit", "compensation", "salary"},
    {"deadline", "deadlines", "date", "dates", "due", "when", "time", "period", "days", "month", "months", "year", "notice", "schedule", "expire", "expiry", "expiration", "grace"},
    {"risk", "risks", "danger", "liability", "liable", "damages", "indemnify", "indemnity", "breach", "default", "lawsuit", "claim", "claims", "penalty", "loss"},
    {"right", "rights", "entitled", "allowed", "permit", "permitted", "permission", "protection", "protect", "receive", "refund"},
    {"obligation", "obligations", "duty", "duties", "must", "shall", "required", "require", "responsible", "responsibility", "comply"},
    {"secret", "private", "privacy", "confidential", "confidentiality", "nda", "disclose", "disclosure", "share"},
    {"dispute", "disputes", "court", "sue", "arbitration", "mediation", "jurisdiction", "governing", "law", "venue"},
    {"deposit", "bond", "escrow", "security", "refund", "refundable"},
    {"renew", "renewal", "extend", "extension", "auto", "automatic"},
    {"tenant", "lessee", "renter", "occupant"},
    {"landlord", "lessor", "owner"},
    {"employee", "contractor", "worker", "consultant"},
    {"employer", "company", "client", "organization"},
    {"repair", "repairs", "maintain", "maintenance", "damage", "damages"},
    {"ip", "intellectual", "copyright", "trademark", "patent", "ownership"},
]

_SYNONYM_MAP = {}
for _group in SYNONYM_GROUPS:
    for _word in _group:
        _SYNONYM_MAP[_word] = _group - {_word}

_HEADING_RE = re.compile(
    r"^(?:(?:ARTICLE|SECTION|CLAUSE)\s+[IVXLC\d]+[\.:;\s-]*.*|\d+(?:\.\d+)*[\.\)]\s+[A-Z][^\n]{2,80}|[A-Z][A-Z\s,&/\-]{3,60}:?)$"
)


def _normalize_token(word):
    """Apply lightweight stemming so inflected legal words match cleanly."""
    w = word.lower().strip()
    if len(w) <= 3:
        return w
    for suffix, min_len in (
        ("ization", 4), ("ation", 4), ("ition", 4), ("ement", 4),
        ("ment", 4), ("ness", 4), ("able", 4), ("ible", 4),
        ("ingly", 4), ("edly", 4), ("ions", 4), ("ing", 4),
        ("ies", 3), ("ied", 3), ("ion", 4), ("ers", 4),
        ("ed", 4), ("es", 4), ("ly", 4), ("s", 4),
    ):
        if w.endswith(suffix) and len(w) - len(suffix) >= min_len:
            if suffix in ("ies", "ied"):
                return w[:-3] + "y"
            return w[:-len(suffix)]
    return w


def tokenize(text):
    """Tokenize text into normalized content tokens (stopwords removed)."""
    raw_words = re.findall(r"[a-zA-Z0-9]+", (text or "").lower())
    tokens = []
    for word in raw_words:
        if len(word) < 2 or word in STOPWORDS:
            continue
        tokens.append(_normalize_token(word))
    return tokens


def expand_query_tokens(question):
    """Return raw question tokens plus expanded legal synonym tokens."""
    raw_words = [w for w in re.findall(r"[a-zA-Z0-9]+", (question or "").lower()) if len(w) >= 2 and w not in STOPWORDS]
    primary = [_normalize_token(w) for w in raw_words]
    expanded = []
    for word in raw_words:
        for syn in _SYNONYM_MAP.get(word, set()):
            norm_syn = _normalize_token(syn)
            if norm_syn not in primary and norm_syn not in expanded:
                expanded.append(norm_syn)
    return primary, expanded


def _detect_heading(line):
    """Return a clean section title if a line looks like a document heading."""
    stripped = (line or "").strip()
    if not stripped or len(stripped) > 95 or len(stripped) < 3:
        return None
    if _HEADING_RE.match(stripped):
        return stripped.rstrip(":").strip()
    return None


def _split_long_text(text, target_words, overlap_words):
    """Split a long block into overlapping word chunks respecting sentence boundaries."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
    if not sentences:
        return []

    chunks = []
    current_sents = []
    current_count = 0

    for sent in sentences:
        sent_words = len(sent.split())
        if current_sents and current_count + sent_words > target_words:
            chunks.append(" ".join(current_sents))
            # Retain trailing sentences for overlap
            overlap = []
            overlap_count = 0
            for prev in reversed(current_sents):
                pw = len(prev.split())
                if overlap and overlap_count + pw > overlap_words:
                    break
                overlap.insert(0, prev)
                overlap_count += pw
            current_sents = overlap
            current_count = overlap_count

        current_sents.append(sent)
        current_count += sent_words

    if current_sents:
        chunks.append(" ".join(current_sents))

    return chunks


def chunk_document(text, page_texts=None, target_words=170, overlap_words=35):
    """
    Split a legal document into structured, overlapping RAG chunks.

    If `page_texts` is provided (list of strings, one per page), page numbers are
    tracked for accurate PDF citations.
    """
    segments = []
    if page_texts:
        for idx, ptext in enumerate(page_texts, start=1):
            if ptext and ptext.strip():
                segments.append((idx, ptext.strip()))
    else:
        if text and text.strip():
            segments.append((None, text.strip()))

    chunks = []
    chunk_idx = 0
    active_section = "General Provisions"

    for page_num, seg_text in segments:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", seg_text) if p.strip()]
        buffer_lines = []
        buffer_words = 0
        buffer_section = active_section

        def flush_buffer():
            nonlocal chunk_idx, buffer_lines, buffer_words
            if not buffer_lines:
                return
            combined = "\n\n".join(buffer_lines).strip()
            if not combined:
                buffer_lines = []
                buffer_words = 0
                return
            sub_chunks = (
                _split_long_text(combined, target_words, overlap_words)
                if len(combined.split()) > target_words + 40
                else [combined]
            )
            for sc in sub_chunks:
                wc = len(sc.split())
                if wc == 0:
                    continue
                chunks.append(
                    {
                        "chunk_index": chunk_idx,
                        "section_title": buffer_section[:120],
                        "content": sc,
                        "word_count": wc,
                        "page_number": page_num,
                    }
                )
                chunk_idx += 1
            buffer_lines = []
            buffer_words = 0

        for para in paragraphs:
            lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
            first_line = lines[0] if lines else ""
            heading = _detect_heading(first_line)

            if heading and len(lines) == 1:
                if buffer_words >= 40:
                    flush_buffer()
                active_section = heading
                buffer_section = active_section
                buffer_lines.append(para)
                buffer_words += len(para.split())
                continue

            if heading and len(lines) > 1:
                flush_buffer()
                active_section = heading
                buffer_section = active_section

            para_words = len(para.split())
            if buffer_lines and buffer_words + para_words > target_words:
                flush_buffer()
                buffer_section = active_section

            buffer_lines.append(para)
            buffer_words += para_words

        flush_buffer()

    return chunks


def _make_snippet(content, max_chars=220):
    """Create a clean, compact citation snippet from a chunk."""
    clean = re.sub(r"\s+", " ", (content or "")).strip()
    if len(clean) <= max_chars:
        return clean
    return clean[: max_chars - 3].rsplit(" ", 1)[0] + "..."


def _row_to_dict(chunk):
    """Convert sqlite3.Row or dict chunk into a plain dict."""
    if isinstance(chunk, dict):
        return chunk
    return dict(chunk)


def retrieve_relevant_chunks(question, chunks, top_k=4, min_score=0.05):
    """
    Rank stored document chunks against a question using smoothed TF-IDF cosine
    similarity plus legal synonym expansion and heading/phrase boosts.
    """
    chunk_dicts = [_row_to_dict(c) for c in (chunks or [])]
    if not chunk_dicts or not (question or "").strip():
        return []

    primary_tokens, expanded_tokens = expand_query_tokens(question)
    if not primary_tokens and not expanded_tokens:
        return []

    # Build document token lists and DF table
    doc_tokens_list = [tokenize(c["content"] + " " + (c.get("section_title") or "")) for c in chunk_dicts]
    num_docs = len(doc_tokens_list)

    df = Counter()
    for dtoks in doc_tokens_list:
        for tok in set(dtoks):
            df[tok] += 1

    def idf(tok):
        return math.log((1.0 + num_docs) / (1.0 + df.get(tok, 0))) + 1.0

    # Weighted query vector (primary terms weighted higher than synonym expansions)
    q_weights = Counter()
    for tok in primary_tokens:
        q_weights[tok] += 1.0 * idf(tok)
    for tok in expanded_tokens:
        q_weights[tok] += 0.45 * idf(tok)

    q_norm = math.sqrt(sum(v * v for v in q_weights.values())) or 1.0

    # Check meaningful exact query terms (lowercase, unstemmed)
    raw_q_words = [w for w in re.findall(r"[a-zA-Z0-9]+", question.lower()) if len(w) >= 3 and w not in STOPWORDS]

    scored = []
    for chunk, dtoks in zip(chunk_dicts, doc_tokens_list):
        if not dtoks:
            continue
        tf = Counter(dtoks)
        d_weights = {tok: (1.0 + math.log(count)) * idf(tok) for tok, count in tf.items()}
        d_norm = math.sqrt(sum(v * v for v in d_weights.values())) or 1.0

        dot = sum(q_weights[tok] * d_weights[tok] for tok in q_weights if tok in d_weights)
        cosine = dot / (q_norm * d_norm)

        # Lexical boost for exact word hits and section title hits
        lower_content = chunk["content"].lower()
        lower_title = (chunk.get("section_title") or "").lower()
        exact_hits = sum(1 for w in raw_q_words if w in lower_content)
        title_hits = sum(1 for w in raw_q_words if w in lower_title)
        primary_overlap = sum(1 for t in set(primary_tokens) if t in tf)

        lexical_boost = 0.0
        if raw_q_words:
            lexical_boost += 0.12 * (exact_hits / len(raw_q_words))
            lexical_boost += 0.10 * (title_hits / len(raw_q_words))
        if primary_tokens:
            lexical_boost += 0.15 * (primary_overlap / len(set(primary_tokens)))

        # Boost numeric/date queries against chunks containing digits or currency
        if any(k in question.lower() for k in ("when", "date", "deadline", "days", "month", "how much", "fee", "rent", "deposit", "cost", "amount", "penalty")):
            if re.search(r"(\$\s?\d|\d+%|\b\d+\s*(?:day|days|month|months|year|years|calendar|business)\b|\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\b)", lower_content):
                lexical_boost += 0.08

        raw_score = cosine + lexical_boost
        if raw_score >= min_score:
            scored.append((raw_score, chunk))

    scored.sort(key=lambda pair: pair[0], reverse=True)

    results = []
    for raw_score, chunk in scored[:top_k]:
        # Scale nicely into 0.0–1.0 relevance confidence for display
        norm_score = round(min(0.99, raw_score / 0.85), 2)
        results.append(
            {
                "chunk_index": chunk["chunk_index"],
                "section_title": chunk.get("section_title") or "General Provisions",
                "page_number": chunk.get("page_number"),
                "content": chunk["content"],
                "snippet": _make_snippet(chunk["content"]),
                "score": norm_score,
            }
        )
    return results


def build_rag_context(retrieved_chunks):
    """Format retrieved chunks into a cited context block for LLM prompts."""
    if not retrieved_chunks:
        return "No relevant document excerpts retrieved."

    blocks = []
    for idx, ch in enumerate(retrieved_chunks, start=1):
        meta = [f"Source {idx}", f"Chunk #{ch['chunk_index'] + 1}"]
        if ch.get("section_title"):
            meta.append(f"Section: {ch['section_title']}")
        if ch.get("page_number"):
            meta.append(f"Page {ch['page_number']}")
        header = " | ".join(meta)
        blocks.append(f"[{header}]\n{ch['content']}")
    return "\n\n---\n\n".join(blocks)


def _split_sentences(text):
    """Split a chunk into clean sentences."""
    lines = []
    for block in re.split(r"\n+", text or ""):
        block = block.strip()
        if not block:
            continue
        sents = re.split(r"(?<=[.!?])\s+", block)
        for s in sents:
            s = s.strip()
            if len(s.split()) >= 4:
                lines.append(s)
    return lines


def answer_from_chunks_local(question, retrieved_chunks, simplify_fn=None):
    """
    Generate a grounded, extractive plain-English answer strictly from retrieved
    RAG chunks when running in Local Mode (no external Gemini API key).
    """
    if not retrieved_chunks:
        return (
            "I could not find that information in this document.\n\n"
            "Try asking about specific clauses, payments, deadlines, rights, obligations, or termination terms mentioned in the text.",
            [],
        )

    primary_tokens, expanded_tokens = expand_query_tokens(question)
    q_token_set = set(primary_tokens)
    exp_token_set = set(expanded_tokens)
    q_lower = (question or "").lower()

    candidate_sentences = []
    seen = set()

    for rank_idx, ch in enumerate(retrieved_chunks):
        chunk_bonus = max(0.0, 0.35 - rank_idx * 0.08)
        for sent in _split_sentences(ch["content"]):
            norm_key = re.sub(r"\s+", " ", sent.lower())[:120]
            if norm_key in seen:
                continue
            seen.add(norm_key)

            stoks = set(tokenize(sent))
            if not stoks:
                continue
            primary_hits = len(q_token_set & stoks)
            syn_hits = len(exp_token_set & stoks)
            if primary_hits == 0 and syn_hits == 0:
                score = chunk_bonus * 0.5
            else:
                score = primary_hits * 1.4 + syn_hits * 0.6 + chunk_bonus

            # Slight preference for sentences containing specific obligations/amounts/dates
            if re.search(r"(\bshall\b|\bmust\b|\brequired\b|\bmay\b|\bwithin\b|\d+\s*(?:day|month|year)|\$\s?\d|\bpenalty\b|\blate fee\b|\bterminate\b|\bcancel\b)", sent, re.IGNORECASE):
                score += 0.35

            candidate_sentences.append((score, sent, ch))

    if not candidate_sentences:
        return "I could not find that information in this document.", []

    candidate_sentences.sort(key=lambda item: item[0], reverse=True)

    # Check if top score actually has meaningful relevance
    best_score = candidate_sentences[0][0]
    if best_score < 0.6 and not any(k in q_lower for k in ("summary", "summarize", "overview", "about", "what is this", "main point")):
        return (
            "I could not find that information in this document.\n\n"
            "(Local RAG search found no strong match. Rephrase using words from the document or add a GEMINI_API_KEY in .env for deeper semantic reasoning.)",
            retrieved_chunks[:2],
        )

    top_picks = candidate_sentences[:3]
    selected_sources = []
    seen_chunk_ids = set()

    bullets = []
    for _, sent, ch in top_picks:
        plain = simplify_fn(sent) if simplify_fn else sent
        label_parts = [f"Chunk #{ch['chunk_index'] + 1}"]
        if ch.get("page_number"):
            label_parts.append(f"p. {ch['page_number']}")
        label = ", ".join(label_parts)
        bullets.append(f"• {plain} ({label})")

        if ch["chunk_index"] not in seen_chunk_ids:
            seen_chunk_ids.add(ch["chunk_index"])
            selected_sources.append(ch)

    if not selected_sources:
        selected_sources = retrieved_chunks[:2]

    intro = "Based on the most relevant sections of this document:"
    answer = (
        f"{intro}\n\n"
        + "\n".join(bullets)
        + "\n\nNote: Generated in Local Mode using RAG retrieval (no external API). This is informational assistance only, not legal advice."
    )
    return answer, selected_sources
