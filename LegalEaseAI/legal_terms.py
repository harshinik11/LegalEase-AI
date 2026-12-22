"""Legal dictionary and plain-language interpretation helpers for LegalEase AI."""

import re

# Built-in Legal Dictionary (plain-English definitions)
LEGAL_TERMS = [
    {
        "term": "Agreement",
        "category": "Contracts",
        "definition": "A mutual understanding between two or more people or organizations about their rights and duties.",
    },
    {
        "term": "Amendment",
        "category": "Contracts",
        "definition": "A formal written change, addition, or update made to an existing contract or legal document.",
    },
    {
        "term": "Arbitration",
        "category": "Legal Process",
        "definition": "A private way to settle a dispute outside of court, where a neutral person (arbitrator) makes a decision.",
    },
    {
        "term": "Auto-Renewal",
        "category": "Contracts",
        "definition": "A rule that automatically extends a contract for another term unless you cancel before a deadline.",
    },
    {
        "term": "Binding",
        "category": "Contracts",
        "definition": "Legally enforceable — meaning both sides must follow the promise or face legal consequences.",
    },
    {
        "term": "Breach of Contract",
        "category": "Contracts",
        "definition": "When one side fails to keep a promise or follow a rule written in a contract.",
    },
    {
        "term": "Clause",
        "category": "Contracts",
        "definition": "A separate section or paragraph in a legal document that covers a specific rule, right, or topic.",
    },
    {
        "term": "Confidentiality (NDA)",
        "category": "Privacy & IP",
        "definition": "A promise not to share private or secret information with others without permission.",
        "aliases": ["confidential", "confidentiality", "non-disclosure", "nda"],
    },
    {
        "term": "Consideration",
        "category": "Contracts",
        "definition": "Something of value (like money, goods, or services) exchanged by each side to make a contract valid.",
    },
    {
        "term": "Copyright",
        "category": "Privacy & IP",
        "definition": "Legal protection that gives creators control over how their original work (text, music, code, art) is copied or used.",
    },
    {
        "term": "Cure Period",
        "category": "Contracts",
        "definition": "A set number of days given to fix a mistake or breach before the other side can cancel or penalize you.",
    },
    {
        "term": "Damages",
        "category": "Liability",
        "definition": "Money paid to compensate someone for a loss, injury, or broken promise.",
    },
    {
        "term": "Default",
        "category": "Finance",
        "definition": "Failing to fulfill a legal obligation, most commonly failing to make a required payment on time.",
    },
    {
        "term": "Effective Date",
        "category": "Contracts",
        "definition": "The exact date when a contract or policy officially starts and becomes active.",
    },
    {
        "term": "Escrow",
        "category": "Finance",
        "definition": "Money or property held safely by a neutral third party until both sides meet agreed conditions.",
    },
    {
        "term": "Force Majeure",
        "category": "Liability",
        "definition": "A clause that excuses a side from fulfilling duties because of extreme unexpected events like natural disasters or wars.",
    },
    {
        "term": "Governing Law",
        "category": "Legal Process",
        "definition": "The country or state laws that will be used to interpret and enforce the contract.",
    },
    {
        "term": "Grace Period",
        "category": "Finance",
        "definition": "Extra time allowed after a deadline to pay or act before a penalty or late fee applies.",
    },
    {
        "term": "Hereinafter",
        "category": "Legal Jargon",
        "definition": "Formal legal word meaning 'from this point forward in the document'.",
    },
    {
        "term": "Indemnify / Indemnity",
        "category": "Liability",
        "definition": "A promise to protect another party from financial loss, usually by paying for legal costs or damages.",
        "aliases": ["indemnify", "indemnity", "indemnification", "hold harmless"],
    },
    {
        "term": "Intellectual Property (IP)",
        "category": "Privacy & IP",
        "definition": "Creations of the mind such as inventions, brand names, logos, software, and written content protected by law.",
        "aliases": ["intellectual property", "trademark", "patent", "trade secret"],
    },
    {
        "term": "Jurisdiction",
        "category": "Legal Process",
        "definition": "The official area or specific court that has the legal power to decide a dispute.",
    },
    {
        "term": "Lease",
        "category": "Rental & Property",
        "definition": "A written agreement allowing a tenant to rent property (like an apartment or office) for a set period.",
    },
    {
        "term": "Lessee / Tenant",
        "category": "Rental & Property",
        "definition": "The person or business renting a property from the owner.",
        "aliases": ["lessee", "tenant"],
    },
    {
        "term": "Lessor / Landlord",
        "category": "Rental & Property",
        "definition": "The property owner who rents out a home, office, or asset to a tenant.",
        "aliases": ["lessor", "landlord"],
    },
    {
        "term": "Liability",
        "category": "Liability",
        "definition": "Being legally responsible for something, especially paying money for harm, debt, or damage.",
        "aliases": ["liability", "liable"],
    },
    {
        "term": "Liquidated Damages",
        "category": "Liability",
        "definition": "A pre-agreed fixed amount of money one side must pay if they break a specific contract rule.",
    },
    {
        "term": "Non-Compete",
        "category": "Employment",
        "definition": "A rule limiting an employee or contractor from working for a competitor for a certain time after leaving.",
    },
    {
        "term": "Non-Solicitation",
        "category": "Employment",
        "definition": "A rule preventing someone from recruiting a company's employees or clients after leaving.",
    },
    {
        "term": "Notice Period",
        "category": "Employment",
        "definition": "The amount of advance warning one side must give before ending a contract, job, or lease.",
        "aliases": ["notice period", "written notice", "days' notice", "days notice"],
    },
    {
        "term": "Notwithstanding",
        "category": "Legal Jargon",
        "definition": "Formal legal word meaning 'in spite of' or 'even if another rule says otherwise'.",
    },
    {
        "term": "Obligation",
        "category": "Contracts",
        "definition": "A duty or task that you are legally required to perform under an agreement.",
    },
    {
        "term": "Party",
        "category": "Contracts",
        "definition": "Any person, company, or organization signing or involved in a legal agreement.",
        "aliases": ["party", "parties"],
    },
    {
        "term": "Penalty / Late Fee",
        "category": "Finance",
        "definition": "An extra charge applied if someone breaks a rule or misses a payment deadline.",
        "aliases": ["penalty", "penalties", "late fee", "late charge"],
    },
    {
        "term": "Pursuant To",
        "category": "Legal Jargon",
        "definition": "Formal legal phrase meaning 'according to' or 'following the rules of'.",
    },
    {
        "term": "Renewal",
        "category": "Contracts",
        "definition": "Extending a contract for another period when the current term ends, sometimes automatically.",
    },
    {
        "term": "Security Deposit",
        "category": "Rental & Property",
        "definition": "Upfront money held by a landlord or service provider to cover potential damage or unpaid bills.",
    },
    {
        "term": "Severability",
        "category": "Contracts",
        "definition": "A rule saying that if one part of a contract is invalid, the rest of the contract still stays in effect.",
    },
    {
        "term": "Sublease",
        "category": "Rental & Property",
        "definition": "When a tenant rents out part or all of their leased property to someone else.",
        "aliases": ["sublease", "sublet"],
    },
    {
        "term": "Termination",
        "category": "Contracts",
        "definition": "Officially ending a contract, lease, or employment relationship before or at its scheduled end date.",
        "aliases": ["termination", "terminate"],
    },
    {
        "term": "Waiver",
        "category": "Legal Process",
        "definition": "Voluntarily giving up a legal right or choosing not to enforce a specific rule.",
    },
    {
        "term": "Warranty",
        "category": "Liability",
        "definition": "A promise or guarantee that something meets a certain standard of quality or is true as stated.",
        "aliases": ["warranty", "warranties", "warrants"],
    },
]

# Regex substitutions for converting dense legalese into plain English
PLAIN_ENGLISH_REPLACEMENTS = [
    (r"\bhereinafter\s+referred\s+to\s+as\b", "called"),
    (r"\bhereinafter\b", "from now on"),
    (r"\bhereby\s+agrees?\s+to\b", "agrees to"),
    (r"\bhereby\b", "by this agreement"),
    (r"\bpursuant\s+to\b", "under"),
    (r"\bnotwithstanding\s+anything\s+to\s+the\s+contrary\b", "even if anything else says otherwise"),
    (r"\bnotwithstanding\b", "despite"),
    (r"\bin\s+the\s+event\s+(?:that|of)\b", "if"),
    (r"\bprior\s+to\b", "before"),
    (r"\bsubsequent\s+to\b", "after"),
    (r"\bshall\s+remit\b", "must pay"),
    (r"\bshall\s+not\b", "must not"),
    (r"\bshall\b", "must"),
    (r"\bcommence(?:s|d)?\b", "start"),
    (r"\bterminate(?:s|d)?\b", "end"),
    (r"\bremuneration\b", "payment"),
    (r"\bconsideration\b", "payment or value exchanged"),
    (r"\bfailing\s+which\b", "if not"),
    (r"\bat\s+its\s+sole\s+discretion\b", "if it chooses"),
    (r"\bfor\s+the\s+avoidance\s+of\s+doubt\b", "to be clear"),
    (r"\bwith\s+respect\s+to\b", "about"),
    (r"\bin\s+accordance\s+with\b", "following"),
    (r"\bindemnify\s+and\s+hold\s+harmless\b", "protect from losses and legal claims"),
    (r"\bwritten\s+consent\b", "written permission"),
    (r"\bforthwith\b", "right away"),
    (r"\bthereof\b", "of it"),
    (r"\bherein\b", "in this document"),
    (r"\bwhereas\b", "because"),
]


def _get_search_phrases(item):
    """Return lowercase phrases that indicate a dictionary term appears in text."""
    if item.get("aliases"):
        return [a.lower() for a in item["aliases"]]
    base = re.sub(r"\s*\([^)]*\)", "", item["term"]).strip().lower()
    if "/" in base:
        return [part.strip() for part in base.split("/") if part.strip()]
    return [base]


def find_terms_in_text(document_text, max_terms=30):
    """
    Detect legal terms and jargon present in the document text and return
    plain-English explanations along with a short excerpt showing usage.
    """
    if not document_text:
        return []

    matches = []
    seen_terms = set()

    for item in LEGAL_TERMS:
        phrases = _get_search_phrases(item)
        found_excerpt = ""
        found_phrase = ""

        for phrase in phrases:
            pattern = re.compile(r"\b" + re.escape(phrase) + r"\b", re.IGNORECASE)
            match = pattern.search(document_text)
            if match:
                found_phrase = match.group(0)
                start = max(0, match.start() - 60)
                end = min(len(document_text), match.end() + 90)
                excerpt = document_text[start:end].replace("\n", " ").strip()
                excerpt = re.sub(r"\s+", " ", excerpt)
                if start > 0:
                    excerpt = "..." + excerpt
                if end < len(document_text):
                    excerpt = excerpt + "..."
                found_excerpt = excerpt
                break

        if found_phrase and item["term"] not in seen_terms:
            seen_terms.add(item["term"])
            matches.append(
                {
                    "term": item["term"],
                    "category": item["category"],
                    "definition": item["definition"],
                    "matched_text": found_phrase,
                    "excerpt": found_excerpt,
                }
            )
            if len(matches) >= max_terms:
                break

    return matches


def simplify_legalese(text):
    """Replace common archaic legal phrases with clearer plain-English wording."""
    if not text:
        return ""
    simplified = text
    for pattern, replacement in PLAIN_ENGLISH_REPLACEMENTS:
        def _match_case(m, rep=replacement):
            original = m.group(0)
            if original.isupper():
                return rep.upper()
            if original[0].isupper():
                return rep[0].upper() + rep[1:]
            return rep

        simplified = re.sub(pattern, _match_case, simplified, flags=re.IGNORECASE)

    # Collapse redundant spaces while preserving paragraph breaks
    simplified = re.sub(r"[ \t]{2,}", " ", simplified)
    simplified = re.sub(r"\n{3,}", "\n\n", simplified)
    return simplified.strip()
