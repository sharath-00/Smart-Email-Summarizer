import re
from typing import Dict, List, Any, Tuple, Set
from datetime import datetime
import dateparser

def _normalize_links(text: str) -> List[str]:
    # capture typical URLs and remove trailing punctuation
    raw_links = re.findall(r'(https?://[^\s)]+)', text)
    clean = []
    for l in raw_links:
        l = l.rstrip(').,;"\'\n')
        if l not in clean:
            clean.append(l)
    return clean

def _clean_text(text: str) -> str:
    # remove urls inline, collapse whitespace, strip boilerplate-like artifacts
    text_wo_links = re.sub(r'https?://[^\s)]+', '', text)
    text_wo_links = re.sub(r'[\t\r]', ' ', text_wo_links)
    text_wo_links = re.sub(r'\s+', ' ', text_wo_links)
    return text_wo_links.strip()

def _split_sentences(text: str) -> List[str]:
    # simple split on punctuation and newlines
    parts = re.split(r'[\n\.!?]+', text)
    return [p.strip(' :\u2022-') for p in parts if p and p.strip()]


STOPWORDS: Set[str] = set(
    '''a an the and or but if while of in on at for from to with as by into over after before about is are was were be been being
    this that these those there here it its they them their you your we our i me my us will shall can could should would may might
    not no yes please kindly dear sir madam hello hi regards thanks thank hereby above below also etc etc.'''.split()
)

ACTION_HINTS: Set[str] = {
    'apply', 'register', 'submit', 'enroll', 'attend', 'pay', 'upload', 'fill', 'complete', 'verify', 'participate', 'join',
    'contact', 'visit', 'collect', 'bring', 'carry', 'download', 'print', 'sign', 'acknowledge', 'confirm', 'respond',
    'inform', 'notify', 'report', 'check', 'review', 'read', 'understand', 'note', 'remember', 'ensure'
}

DEADLINE_HINTS: Set[str] = {
    'deadline', 'last date', 'last-day', 'last day', 'by', 'before', 'due', 'closing', 'closes', 'ends'
}

BOILERPLATE_PATTERNS: List[Tuple[str, str]] = [
    (r"\bhello\s+[a-zA-Z .'-]+,?\s*", ""),
    (r"\bhi\s+[a-zA-Z .'-]+,?\s*", ""),
    (r"\bdear\s+[a-zA-Z .'-]+,?\s*", ""),
    (r"\bclick here\b", ""),
    (r"\bclick the link\b", ""),
    (r"\bfor more (details|information).*", ""),
    (r"\bread more\b", ""),
    (r"\bkindly note\b", ""),
    (r"\bplease note\b", ""),
]

def _remove_boilerplate(text: str) -> str:
    cleaned = text
    for pat, rep in BOILERPLATE_PATTERNS:
        cleaned = re.sub(pat, rep, cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip()

# --- Abstractive helpers ---
CANONICAL_ACTIONS = [
    (re.compile(r"extended|extension|postponed|rescheduled", re.I), "deadline extended"),
    (re.compile(r"opens|open|commence|start|begins", re.I), "registration opens"),
    (re.compile(r"close|closing|ends|last date|deadline|due|final", re.I), "registration deadline"),
    (re.compile(r"payment|fee|fees|pay|amount|cost", re.I), "fee payment"),
    (re.compile(r"exam|examination|test|assessment", re.I), "exam update"),
    (re.compile(r"workshop|seminar|webinar|orientation|session|event", re.I), "event announcement"),
    (re.compile(r"submit|submission|upload|fill|apply|register|enrol|enroll", re.I), "action required"),
    (re.compile(r"result|grade|marks|score", re.I), "result announcement"),
    (re.compile(r"holiday|break|vacation", re.I), "holiday notice"),
    (re.compile(r"scholarship|financial aid|grant", re.I), "scholarship notice"),
    (re.compile(r"placement|job|recruitment|interview", re.I), "placement notice"),
    (re.compile(r"contact|visit|meet|collect|bring", re.I), "office visit required"),
]

GENERIC_WORDS: Set[str] = set("notice update information details course courses department college student students university office".split())

def _extract_keywords(text: str, top_n: int = 6) -> List[str]:
    tokens = _tokenize(text)
    freq: Dict[str, int] = {}
    for i, t in enumerate(tokens):
        if t in STOPWORDS or t in GENERIC_WORDS or len(t) < 3:
            continue
        freq[t] = freq.get(t, 0) + 1
        # boost consecutive bigrams
        if i + 1 < len(tokens):
            nxt = tokens[i + 1]
            if nxt not in STOPWORDS and nxt not in GENERIC_WORDS and len(nxt) >= 3:
                bigram = f"{t} {nxt}"
                freq[bigram] = freq.get(bigram, 0) + 1
    if not freq:
        return []
    scored = sorted(freq.items(), key=lambda x: x[1], reverse=True)
    keywords: List[str] = []
    used: Set[str] = set()
    for term, _ in scored:
        # avoid overlapping with already chosen
        if any(term in u or u in term for u in used):
            continue
        keywords.append(term)
        used.add(term)
        if len(keywords) >= top_n:
            break
    return keywords

def _detect_action(text: str) -> str:
    for pattern, canonical in CANONICAL_ACTIONS:
        if pattern.search(text):
            return canonical
    # fallback based on hints
    tl = text.lower()
    if any(h in tl for h in ACTION_HINTS):
        return "action required"
    return "update"

def _tokenize(text: str) -> List[str]:
    return re.findall(r"[a-zA-Z][a-zA-Z\-']+", text.lower())

def _compress_sentence(s: str) -> str:
    # remove extra spaces, bracketed refs, leading bullets, email artefacts
    s = re.sub(r"\[[^\]]+\]", '', s)
    s = re.sub(r"\([^\)]+\)", '', s)
    s = re.sub(r"^[-•:]+\s*", '', s.strip())
    s = re.sub(r"\s+", ' ', s).strip()
    # capitalize first letter
    if s:
        s = s[0].upper() + s[1:]
    return s

def _sentence_score(s: str, word_freq: Dict[str, float]) -> float:
    tokens = _tokenize(s)
    if not tokens:
        return 0.0
    score = 0.0
    for t in tokens:
        if t in STOPWORDS:
            continue
        score += word_freq.get(t, 0.0)
    score /= max(len(tokens), 6)
    # bonuses for actionability and deadlines
    lower = s.lower()
    if any(h in lower for h in ACTION_HINTS):
        score *= 1.2
    if any(h in lower for h in DEADLINE_HINTS):
        score *= 1.2
    # penalize extremely long lines
    if len(s) > 220:
        score *= 0.85
    return score

def _build_word_freq(sentences: List[str]) -> Dict[str, float]:
    freq: Dict[str, int] = {}
    for s in sentences:
        for t in _tokenize(s):
            if t in STOPWORDS or t.isdigit():
                continue
            freq[t] = freq.get(t, 0) + 1
    if not freq:
        return {}
    max_f = max(freq.values())
    return {k: v / max_f for k, v in freq.items()}

def _paraphrase(lines: List[str]) -> List[str]:
    """Lightweight rule-based paraphrasing to avoid exact phrasing.
    - Replace formalities with neutral terms
    - Normalize dates keywords
    - Convert passive-ish constructions to imperative where possible
    """
    replacements = [
        (r"hereby|kindly|please be informed that", ""),
        (r"this is to inform|this is to notify", ""),
        (r"registration|enrolment", "registration"),
        (r"examination", "exam"),
        (r"has been|have been", "is"),
        (r"is extended(?:\s+(till|until|to))?", "deadline extended"),
        (r"last date", "deadline"),
        (r"students are requested to", "students should"),
        (r"you are requested to", "please"),
        (r"shall", "will"),
    ]
    out: List[str] = []
    for s in lines:
        t = s
        for pat, rep in replacements:
            t = re.sub(pat, rep, t, flags=re.IGNORECASE)
        t = re.sub(r"\s+", " ", t).strip()
        if t and t[-1] not in ".!?":
            t += "."
        out.append(t)
    return out

def _extract_datetime_hint(text: str) -> Tuple[str, str]:
    dt = dateparser.parse(
        text,
        settings={
            'PREFER_DATES_FROM': 'future',
            'DATE_ORDER': 'DMY',
            'TIMEZONE': 'Asia/Kolkata',
            'RETURN_AS_TIMEZONE_AWARE': False
        }
    )
    if not dt:
        return None, None
    return dt.strftime("%Y-%m-%d"), dt.strftime("%I:%M %p")

# --- Key details extractors ---
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+?91[- ]?)?[6-9]\d{9}")
CURRENCY_RE = re.compile(r"(?:₹|rs\.?|inr)\s*([0-9][0-9,]*)(?:\.[0-9]{1,2})?", re.I)

DOC_HINTS = [
    "id card", "aadhar", "aadhaar", "bonafide", "photo", "photograph", "passport size",
    "hall ticket", "admit card", "marksheet", "mark sheet", "resume", "cv",
    "payment receipt", "fee receipt", "signature", "consent form"
]

AUDIENCE_PATTERNS: List[re.Pattern] = [
    re.compile(r"for\s+(all\s+)?(ug|pg|b\.?tech|m\.?tech|mca|mba|phd)\s+students", re.I),
    re.compile(r"for\s+(first|second|third|final)\s+year\s+students", re.I),
    re.compile(r"for\s+([a-z&/ ]+?)\s+students", re.I),
    re.compile(r"only\s+for\s+([a-z&/ ]+?)\s+students", re.I),
    re.compile(r"eligible\s+for\s+([a-z&/ ]+?)\s+students", re.I),
]

VENUE_RE = re.compile(r"(?:venue|place|at)[:\- ]+([^\n,\.]{3,80})", re.I)

FORM_LINK_HINTS = [
    "forms.gle", "docs.google.com/forms", "forms.office.com", "tinyurl.com", "form"  # last is generic
]

def _extract_contacts(text: str) -> Tuple[List[str], List[str]]:
    emails = EMAIL_RE.findall(text)
    phones = PHONE_RE.findall(text)
    # normalize phone spacing
    phones = [re.sub(r"\s+", "", p) for p in phones]
    # dedupe while preserving order
    seen = set()
    emails = [e for e in emails if not (e in seen or seen.add(e))]
    seen.clear()
    phones = [p for p in phones if not (p in seen or seen.add(p))]
    return emails[:3], phones[:3]

def _extract_fee(text: str) -> str:
    m = CURRENCY_RE.search(text)
    if m:
        amt = m.group(1)
        # add thousands separators if missing
        try:
            normalized = f"₹{int(amt.replace(',', '')):,}"
        except Exception:
            normalized = f"₹{amt}"
        # check context to ensure it refers to fee/payment
        window = text[max(0, m.start()-25):m.end()+25].lower()
        if any(k in window for k in ["fee", "fees", "payment", "pay", "amount"]):
            return normalized
    # textual amounts like 'no fee' / 'free'
    if re.search(r"no\s+fee|free\b", text, re.I):
        return "No fee"
    return None

def _extract_audience(text: str) -> str:
    for pat in AUDIENCE_PATTERNS:
        m = pat.search(text)
        if m:
            grp = m.group(0)
            return _compress_sentence(grp)
    return None

def _extract_required_docs(text: str) -> List[str]:
    found: List[str] = []
    tl = text.lower()
    for hint in DOC_HINTS:
        if hint in tl:
            found.append(hint)
    # also look for phrases like 'carry X' / 'bring X'
    carry_m = re.findall(r"(?:carry|bring|submit|upload)\s+([^\.;\n]{3,60})", text, re.I)
    for frag in carry_m:
        # split by commas to get individual items if present
        parts = [p.strip() for p in re.split(r",| and ", frag) if p.strip()]
        for p in parts:
            if len(p) <= 2:
                continue
            found.append(p.lower())
    # dedupe
    dedup: List[str] = []
    seen: Set[str] = set()
    for d in found:
        if d not in seen:
            dedup.append(d)
            seen.add(d)
    return dedup[:5]

def _extract_venue(text: str) -> str:
    m = VENUE_RE.search(text)
    if m:
        v = m.group(1).strip()
        # Filter out long, irrelevant venue text
        if len(v) > 50:
            return None
        return _compress_sentence(v)
    # other patterns like 'in Auditorium' or 'at Block X'
    m2 = re.search(r"\b(in|at)\s+(Auditorium|Seminar Hall|Main Hall|Block [A-Z]|Room [0-9A-Z-]+|Office|Department)\b", text, re.I)
    if m2:
        return _compress_sentence(m2.group(0))
    return None

def _select_form_link(links: List[str]) -> str:
    for l in links:
        ll = l.lower()
        if any(h in ll for h in FORM_LINK_HINTS):
            return l
    return None

def _find_actions(sentences: List[str]) -> List[str]:
    actionable: List[str] = []
    for s in sentences:
        low = s.lower()
        if any(h in low for h in ACTION_HINTS):
            actionable.append(_compress_sentence(s))
    # prefer shorter, directive-like items
    actionable = sorted(actionable, key=lambda x: (len(x), x))
    return actionable[:3]


def _detect_urgency(text: str, date_str: str) -> str:
    """Detect urgency level based on keywords and time proximity."""
    text_lower = text.lower()
    
    # High urgency indicators
    urgent_keywords = ['urgent', 'immediately', 'asap', 'emergency', 'deadline today', 'last day']
    if any(keyword in text_lower for keyword in urgent_keywords):
        return "high"
    
    # Check if deadline is very close (within 3 days)
    if date_str:
        try:
            from datetime import datetime, timedelta
            deadline = datetime.strptime(date_str, "%Y-%m-%d")
            days_until = (deadline - datetime.now()).days
            
            if days_until <= 1:
                return "high"
            elif days_until <= 3:
                return "medium"
        except:
            pass
    
    # Medium urgency indicators
    medium_keywords = ['important', 'priority', 'soon', 'quickly', 'deadline approaching']
    if any(keyword in text_lower for keyword in medium_keywords):
        return "medium"
    
    return "low"


def _classify_notice_type(text: str, action: str) -> str:
    """Classify the type of notice for better categorization."""
    text_lower = text.lower()
    
    if 'exam' in text_lower or 'examination' in text_lower:
        return "Exam Notice"
    elif 'registration' in text_lower or 'enroll' in text_lower:
        return "Registration Notice"
    elif 'fee' in text_lower or 'payment' in text_lower:
        return "Fee Payment Notice"
    elif 'workshop' in text_lower or 'seminar' in text_lower or 'webinar' in text_lower:
        return "Event Notice"
    elif 'holiday' in text_lower or 'break' in text_lower:
        return "Holiday Notice"
    elif 'result' in text_lower or 'grade' in text_lower:
        return "Result Notice"
    elif 'scholarship' in text_lower or 'financial aid' in text_lower:
        return "Scholarship Notice"
    elif 'placement' in text_lower or 'job' in text_lower or 'recruitment' in text_lower:
        return "Placement Notice"
    else:
        return "General Notice"


def _extract_email_context(clean_text: str) -> Dict[str, Any]:
    """Extract comprehensive context from email content for better summarization."""
    context = {}
    
    # Extract the main subject/topic
    subject_patterns = [
        r"subject[:\-]\s*([^\n]{10,100})",
        r"regarding[:\-]\s*([^\n]{10,100})",
        r"about[:\-]\s*([^\n]{10,100})",
        r"re[:\-]\s*([^\n]{10,100})"
    ]
    
    for pattern in subject_patterns:
        match = re.search(pattern, clean_text, re.IGNORECASE)
        if match:
            context['main_topic'] = match.group(1).strip()
            break
    
    # Extract specific instructions or requirements
    instruction_patterns = [
        r"students?\s+(?:are\s+)?(?:requested\s+to\s+)?(?:should\s+)?(?:must\s+)?(submit|register|apply|contact|visit|collect|bring|carry|download|print|sign|acknowledge|confirm|respond|inform|notify|report|check|review|read|understand|note|remember|ensure)\s+([^\.\n]{10,80})",
        r"please\s+(submit|register|apply|contact|visit|collect|bring|carry|download|print|sign|acknowledge|confirm|respond|inform|notify|report|check|review|read|understand|note|remember|ensure)\s+([^\.\n]{10,80})",
        r"kindly\s+(submit|register|apply|contact|visit|collect|bring|carry|download|print|sign|acknowledge|confirm|respond|inform|notify|report|check|review|read|understand|note|remember|ensure)\s+([^\.\n]{10,80})",
        r"note\s+that\s+([^\.\n]{15,100})",
        r"important[:\-]\s*([^\.\n]{15,100})"
    ]
    
    instructions = []
    for pattern in instruction_patterns:
        matches = re.findall(pattern, clean_text, re.IGNORECASE)
        for match in matches:
            if isinstance(match, tuple):
                # Handle patterns with multiple groups
                instruction = ' '.join([m for m in match if m.strip()])
            else:
                instruction = match.strip()
            
            if len(instruction) > 10:
                instructions.append(instruction)
    
    context['instructions'] = instructions[:3]  # Take top 3 most relevant
    
    # Extract specific dates and events
    event_patterns = [
        r"(?:exam|test|assessment)\s+(?:on|scheduled\s+for|will\s+be\s+held)\s+([^\.\n]{10,80})",
        r"(?:workshop|seminar|event)\s+(?:on|scheduled\s+for|will\s+be\s+held)\s+([^\.\n]{10,80})",
        r"(?:submission|registration|application)\s+(?:deadline|last\s+date|due)\s+([^\.\n]{10,80})",
        r"(?:results?|grades?)\s+(?:will\s+be\s+)?(?:declared|published|released)\s+([^\.\n]{10,80})"
    ]
    
    events = []
    for pattern in event_patterns:
        matches = re.findall(pattern, clean_text, re.IGNORECASE)
        for match in matches:
            events.append(match.strip())
    
    context['events'] = events[:2]  # Take top 2 most relevant
    
    # Extract consequences or next steps
    consequence_patterns = [
        r"(?:failure\s+to|if\s+you\s+don't|otherwise)\s+([^\.\n]{20,120})",
        r"(?:after|following)\s+(?:this|submission)\s+([^\.\n]{20,120})",
        r"(?:next\s+step|subsequently|then)\s+([^\.\n]{20,120})"
    ]
    
    consequences = []
    for pattern in consequence_patterns:
        matches = re.findall(pattern, clean_text, re.IGNORECASE)
        for match in matches:
            consequences.append(match.strip())
    
    context['consequences'] = consequences[:2]
    
    return context


def _create_enhanced_email_summary(data: Dict[str, Any], original_text: str = "") -> Dict[str, Any]:
    """Create an enhanced, email-specific summary that's crystal clear."""
    sections = {}
    
    # Extract email context for better understanding
    email_context = _extract_email_context(original_text) if original_text else {}
    
    # Notice Type and Urgency
    sections['header'] = {
        'type': data['notice_type'],
        'urgency': data['urgency'],
        'keywords': data['keywords'][:3] if data['keywords'] else []
    }
    
    # Enhanced "What" section - more descriptive and contextual
    what_parts = []
    
    # Use email context if available
    if email_context.get('main_topic'):
        what_parts.append(f"Regarding: {email_context['main_topic']}")
    elif data['keywords']:
        # Create more natural descriptions
        keywords = data['keywords'][:3]
        if 'registration' in [k.lower() for k in keywords]:
            what_parts.append("Registration process and requirements")
        elif 'exam' in [k.lower() for k in keywords]:
            what_parts.append("Exam-related information and schedules")
        elif 'fee' in [k.lower() for k in keywords]:
            what_parts.append("Fee payment details and procedures")
        else:
            what_parts.append(f"Information about {', '.join(keywords)}")
    
    # Add specific action context
    if data['action'] and data['action'] != 'update':
        action_desc = {
            'deadline extended': 'Deadline has been extended',
            'registration opens': 'Registration is now open',
            'registration deadline': 'Registration deadline approaching',
            'fee payment': 'Fee payment required',
            'exam update': 'Exam schedule or details updated',
            'event announcement': 'New event or workshop announced',
            'action required': 'Action required from students'
        }
        what_parts.append(action_desc.get(data['action'], data['action']))
    
    sections['what'] = '. '.join(what_parts) if what_parts else "College communication requiring attention"
    
    # Enhanced "When" section with more context
    when_info = []
    if data['date_str']:
        try:
            from datetime import datetime
            deadline = datetime.strptime(data['date_str'], "%Y-%m-%d")
            formatted_date = deadline.strftime('%d %b %Y (%A)')
            
            # Determine if it's a deadline or event date
            if data['action'] in ['registration deadline', 'deadline extended']:
                when_info.append(f"Deadline: {formatted_date}")
            else:
                when_info.append(f"Date: {formatted_date}")
            
            days_until = (deadline - datetime.now()).days
            if days_until >= 0:
                if days_until == 0:
                    when_info.append("⚠️ DUE TODAY!")
                elif days_until == 1:
                    when_info.append("⚠️ Due tomorrow!")
                elif days_until <= 3:
                    when_info.append(f"⚠️ Only {days_until} days left!")
                else:
                    when_info.append(f"({days_until} days remaining)")
        except:
            when_info.append(f"Date: {data['date_str']}")
    
    if data['time_str']:
        when_info.append(f"Time: {data['time_str']}")
    
    # Add event-specific timing if available
    if email_context.get('events'):
        when_info.append(f"Event details: {email_context['events'][0]}")
    
    sections['when'] = ' '.join(when_info) if when_info else "No specific timeline mentioned"
    
    # Enhanced "Who" section
    if data['audience']:
        sections['who'] = data['audience']
    else:
        # Try to infer audience from content
        if 'all students' in original_text.lower():
            sections['who'] = "All students"
        elif 'final year' in original_text.lower():
            sections['who'] = "Final year students"
        elif 'first year' in original_text.lower():
            sections['who'] = "First year students"
        else:
            sections['who'] = "All students"
    
    # Enhanced "Action Required" section with clear steps
    action_required = []
    
    # Add specific instructions from email context
    if email_context.get('instructions'):
        for instruction in email_context['instructions']:
            cleaned = _clean_instruction(instruction)
            if cleaned:  # Only add non-None cleaned instructions
                action_required.append(cleaned)
    
    # Add form-related actions
    if data['form_link']:
        action_required.append("Complete the online registration form")
    
    # Add document-related actions
    if data['required_docs']:
        action_required.append(f"Prepare required documents: {', '.join(data['required_docs'][:2])}")
    
    # Add fee-related actions
    if data['fee']:
        action_required.append(f"Make fee payment of {data['fee']}")
    
    # Fallback to detected action points
    if not action_required and data['action_points']:
        action_required.append(data['action_points'][0])
    
    sections['action_required'] = '; '.join(action_required) if action_required else "Please read the full email for details"
    
    # Enhanced "Important Details" section
    details = []
    
    # Fee information
    if data['fee']:
        details.append(f"Fee amount: {data['fee']}")
    
    # Required documents with more context
    if data['required_docs']:
        doc_list = ', '.join(data['required_docs'][:3])
        details.append(f"Required documents: {doc_list}")
    
    # Venue information
    if data['venue']:
        details.append(f"Venue/Location: {data['venue']}")
    
    # Add consequences if mentioned
    if email_context.get('consequences'):
        for consequence in email_context['consequences']:
            details.append(f"Important: {_clean_instruction(consequence)}")
    
    sections['details'] = details
    
    # Enhanced Contact Information
    contacts = []
    if data['emails']:
        contacts.append(f"Email: {data['emails'][0]}")
    if data['phones']:
        contacts.append(f"Phone: {data['phones'][0]}")
    
    # Add office hours or contact timing if mentioned
    office_hours = re.search(r"office\s+hours?[:\-]\s*([^\.\n]{10,50})", original_text, re.IGNORECASE)
    if office_hours:
        contacts.append(f"Office hours: {office_hours.group(1)}")
    
    sections['contact'] = contacts
    
    return sections


def _clean_instruction(instruction: str) -> str:
    """Clean and format instruction text for better readability."""
    # Remove common email artifacts
    cleaned = re.sub(r'\s+', ' ', instruction)
    cleaned = re.sub(r'^(students?\s+are\s+requested\s+to|please\s+|kindly\s+)', '', cleaned, flags=re.IGNORECASE)
    
    # Remove redundant phrases
    cleaned = re.sub(r'\b(by|on|before)\s+\d{1,2}(st|nd|rd|th)?\s+\w+\s+\d{4}\b', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\b(january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2}(st|nd|rd|th)?,?\s+\d{4}\b', '', cleaned, flags=re.IGNORECASE)
    
    # Clean up extra spaces and trim
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    
    # Remove very short or meaningless instructions
    if len(cleaned) < 10 or cleaned.lower() in ['submit', 'register', 'apply', 'contact']:
        return None
    
    # Capitalize first letter
    if cleaned:
        cleaned = cleaned[0].upper() + cleaned[1:]
    
    # Ensure it ends with proper punctuation
    if cleaned and not cleaned.endswith(('.', '!', '?')):
        cleaned += '.'
    
    return cleaned


def _create_structured_summary(data: Dict[str, Any], original_text: str = "") -> Dict[str, Any]:
    """Create a well-structured summary with clear sections."""
    # Use enhanced email summary for better clarity
    return _create_enhanced_email_summary(data, original_text)


def _create_bullet_summary(sections: Dict[str, Any]) -> List[str]:
    """Create clear, email-focused bullet summary."""
    bullets = []
    
    # Header information with urgency
    urgency = sections.get('header', {}).get('urgency', 'low')
    notice_type = sections.get('header', {}).get('type', 'General Notice')
    
    if urgency == 'high':
        bullets.append("🚨 URGENT - " + notice_type)
    elif urgency == 'medium':
        bullets.append("⚠️ IMPORTANT - " + notice_type)
    else:
        bullets.append(f"📋 {notice_type}")
    
    # Clear summary of what the email is about
    if sections.get('what'):
        bullets.append(f"📝 {sections['what']}")
    
    # Timeline with emphasis on urgency
    if sections.get('when'):
        when_text = sections['when']
        if 'DUE TODAY' in when_text:
            bullets.append(f"🔥 {when_text}")
        elif 'Due tomorrow' in when_text:
            bullets.append(f"⚠️ {when_text}")
        elif 'Only' in when_text and 'days left' in when_text:
            bullets.append(f"⏰ {when_text}")
        else:
            bullets.append(f"📅 {when_text}")
    
    # Target audience
    if sections.get('who'):
        bullets.append(f"👥 {sections['who']}")
    
    # Clear action steps
    if sections.get('action_required'):
        action_text = sections['action_required']
        # Split multiple actions and make them clearer
        if ';' in action_text:
            actions = [a.strip() for a in action_text.split(';')]
            for i, action in enumerate(actions, 1):
                bullets.append(f"✅ Step {i}: {action}")
        else:
            bullets.append(f"✅ {action_text}")
    
    # Important details with better formatting
    if sections.get('details'):
        for detail in sections['details']:
            if 'Important:' in detail:
                bullets.append(f"⚠️ {detail}")
            elif 'Fee amount:' in detail:
                bullets.append(f"💰 {detail}")
            elif 'Required documents:' in detail:
                bullets.append(f"📄 {detail}")
            elif 'Venue/Location:' in detail:
                bullets.append(f"📍 {detail}")
            else:
                bullets.append(f"ℹ️ {detail}")
    
    # Contact information
    if sections.get('contact'):
        for contact in sections['contact']:
            if 'Email:' in contact:
                bullets.append(f"📧 {contact}")
            elif 'Phone:' in contact:
                bullets.append(f"📞 {contact}")
            elif 'Office hours:' in contact:
                bullets.append(f"🕒 {contact}")
            else:
                bullets.append(f"📞 {contact}")
    
    return bullets


def summarize_text(text: str) -> Dict[str, Any]:
    """Produce a clear, structured summary with enhanced readability.
    Returns dict with organized summary sections, links, and key details.
    """
    if not text or not text.strip():
        return {"summary": [], "links": [], "summary_sections": {}}

    links = _normalize_links(text)
    clean_text = _remove_boilerplate(_clean_text(text))

    # extract date/time from overall body
    date_str, time_str = _extract_datetime_hint(clean_text)
    
    # Enhanced date detection - try multiple patterns and approaches
    if not date_str:
        # Try various date patterns
        date_patterns = [
            r'(\d{1,2}[-/]\d{1,2}[-/]\d{2,4})',  # DD/MM/YYYY or DD-MM-YYYY
            r'(\d{4}[-/]\d{1,2}[-/]\d{1,2})',    # YYYY/MM/DD or YYYY-MM-DD
            r'(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{2,4})',  # DD Mon YYYY
            r'((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{2,4})',  # Mon DD, YYYY
        ]
        
        for pattern in date_patterns:
            email_date_match = re.search(pattern, clean_text, re.IGNORECASE)
            if email_date_match:
                try:
                    dt = dateparser.parse(email_date_match.group(1), settings={
                        'PREFER_DATES_FROM': 'future',
                        'DATE_ORDER': 'DMY',
                        'TIMEZONE': 'Asia/Kolkata',
                        'RETURN_AS_TIMEZONE_AWARE': False
                    })
                    if dt:
                        date_str = dt.strftime("%Y-%m-%d")
                        break
                except Exception:
                    continue
        
        # If still no date, try parsing the entire text with more lenient settings
        if not date_str:
            try:
                dt = dateparser.parse(clean_text, settings={
                    'PREFER_DATES_FROM': 'future',
                    'DATE_ORDER': 'DMY',
                    'TIMEZONE': 'Asia/Kolkata',
                    'RETURN_AS_TIMEZONE_AWARE': False,
                    'STRICT_PARSING': False
                })
                if dt:
                    date_str = dt.strftime("%Y-%m-%d")
            except Exception:
                pass

    # candidate sentences
    sentences = _split_sentences(clean_text)

    # intent/action detection and keywords for abstractive lines
    action = _detect_action(clean_text)
    keywords = _extract_keywords(clean_text, top_n=5)

    # additional key details
    emails, phones = _extract_contacts(clean_text)
    fee = _extract_fee(clean_text)
    audience = _extract_audience(clean_text)
    venue_hint = _extract_venue(clean_text)
    action_points = _find_actions(sentences)
    form_link = _select_form_link(links)
    required_docs = _extract_required_docs(clean_text)
    
    # Determine urgency and priority
    urgency = _detect_urgency(clean_text, date_str)
    notice_type = _classify_notice_type(clean_text, action)

    # Create structured summary sections with original text context
    summary_sections = _create_structured_summary({
        'notice_type': notice_type,
        'urgency': urgency,
        'keywords': keywords,
        'action': action,
        'action_points': action_points,
        'audience': audience,
        'fee': fee,
        'required_docs': required_docs,
        'form_link': form_link,
        'emails': emails,
        'phones': phones,
        'venue': venue_hint,
        'date_str': date_str,
        'time_str': time_str
    }, clean_text)

    # Legacy bullet format for backward compatibility
    bullets = _create_bullet_summary(summary_sections)

    return {
        "summary": bullets,
        "summary_sections": summary_sections,
        "links": links,
        "date": date_str,
        "time": time_str,
        "urgency": urgency,
        "notice_type": notice_type
    }
