"""The candidate's own questions (PRD §35; product audit Q57), whenever they ask them: matched to
the organisation's FAQ, the only source of an answer, so the AI never invents a company fact. A
question the FAQ doesn't cover is passed on to the hiring team.

The match is by meaning, with a table rather than a model, because it happens between two spoken
sentences: `job_topics()` says what a question is about (pay, leave, working from home, what
happens next, ...), and an entry about the same thing answers it whatever its wording. Shared
words decide the rest. An entry about something else is never used, however many words it
shares: "is there a bonus on the salary?" isn't answered by the salary.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from hirevion_core.engine import meaning
from hirevion_core.engine.context import FaqEntry

_STOPWORD_TEXT = """
a an and are as at be been being but by can could do does did for from get got had has
have how i if in into is it its just let like may me might more most my no not of on or
our out over please should so some such tell than that the their them then there these
they this those to too us very was we were what when where which while who whom why will
with would you your yours about any also am anything know want wondering question
questions ask
"""
STOPWORDS = frozenset(_STOPWORD_TEXT.split())
MIN_SCORE = 0.5
QUESTION_WORDS = 30
"""A longer turn isn't one question to the company; it is an answer that asks something."""

_TOPICS: dict[str, str] = {
    "pay": r"salar(?:y|ies)|\bctc\b|compensation|\bpay(?:ing)?\b(?!\s+(?:attention|off|back|load))|"
    r"pay\s+(?:scale|range|band|structure)|\bpackage\b(?!\s+(?:manager|version|name))|"
    r"remuneration|\bwages?\b|\blpa\b|stipend|"
    r"how\s+much\s+(?:would|will|do|does|can|could|is|are)\s+(?:i|you|the|this|it)\s+(?:\w+\s+)*?"
    r"(?:earn|offer(?:ing)?|paid|make)",
    "bonus": r"\bbonus(?:es)?\b|variable\s+pay|incentives?\b|commissions?\b",
    "equity": r"\bequity\b|stock\s+options?|\besops?\b|\brsus?\b|company\s+shares",
    "benefits": r"\bbenefits?\b|\bperks?\b|insurance|medical\s+cover|pension|provident\s+fund|"
    r"\bpf\b|gratuity",
    "leave": r"\bleaves?\b(?!\s+(?:the|a|an|it|this)\b)|\bholidays?\b|vacation|\bpto\b|time\s+off|"
    r"days?\s+off|(?:ma|pa)ternity",
    "remote": r"\bremote(?:ly)?\b|work(?:ing)?\s+from\s+(?:home|anywhere)|\bwfh\b|\bhybrid\b|"
    r"\bon-?\s?site\b|(?:in|to|from|at)\s+(?:the\s+|your\s+)?office|office\s+days|"
    r"days\s+(?:a|per|in\s+a)\s+week",
    "hours": r"(?:working|work|office|business)\s+(?:hours|timings?)|\bshifts?\b|\btimings\b|"
    r"\bovertime\b|\bweekends?\b|on-?\s?call|flexible\s+(?:hours|schedule|timings?)|"
    r"\bnine\s+to\s+(?:five|six)\b|\b9\s*(?:to|-)\s*[56]\b|"
    r"hours\s+(?:do|would|will|a\s+(?:day|week)|per\s+(?:day|week))|work[- ]life\s+balance",
    "location": r"where\s+(?:is|are|would|will)\s+(?:the\s+|this\s+|your\s+|i\s+)?(?:be\s+)?"
    r"(?:office|offices|job|role|position|team|company|you|working|based|located)|"
    r"\blocation\b|which\s+(?:city|office)|(?:is|are)\s+(?:the|this|your)\s+\w+\s+(?:based|"
    r"located)",
    "relocation": r"\breloca\w+",
    "visa": r"\bvisas?\b|sponsorship|work\s+permit",
    "start_date": r"start(?:ing)?\s+date|joining|notice\s+period|how\s+soon|"
    r"when\s+(?:would|will|do|does|can|could|should|is)\s+(?:i|the\s+role|the\s+job|the\s+position|"
    r"this\s+role|it)\s+(?:\w+\s+){0,2}(?:start|join|begin)",
    "next_steps": r"next\s+(?:steps?|rounds?|stages?)|what\s+(?:happens|comes|will\s+happen)\s+"
    r"(?:next|after|now)|\bhear\s+(?:back|from)|get\s+back\s+to\s+me|"
    r"(?:when|how)\s+(?:will|do|would|can|should)\s+i\s+(?:\w+\s+){0,2}(?:know|hear|find\s+out|"
    r"get\s+(?:the\s+|a\s+|my\s+)?(?:result|decision|feedback|response|reply))|"
    r"how\s+long\s+(?:until|before|till|does|will|would)\s+(?!this\s+interview)|\bresults?\b|"
    r"\bdecision\b|after\s+(?:this|the)\s+interview|how\s+many\s+(?:more\s+)?(?:rounds|interviews)|"
    r"(?:interview|hiring|selection|recruitment|application)\s+process|\bfeedback\b|\btimeline\b",
    "team": r"team\s+(?:size|structure|like)|"
    r"how\s+(?:big|large|many\s+people)\s+(?:is|are|in|on)\s+(?:the|your|this)\s+team|"
    r"size\s+of\s+the\s+team|report\s+to|\bmy\s+manager\b|"
    r"the\s+(?:hiring\s+)?manager|colleagues|which\s+team|who\s+(?:will|would)\s+i\s+(?:be\s+)?"
    r"(?:work|working|report|reporting)|about\s+(?:the|your)\s+team",
    "role": r"\bdesignation\b|\bmy\s+job\s+title\b|responsibilit\w+|day[- ]to[- ]day|"
    r"typical\s+day|job\s+description|"
    r"what\s+(?:will|would|do|does|is)\s+(?:i|the\s+role|this\s+role|the\s+job|this\s+job)\s+"
    r"(?:be\s+|expected\s+to\s+)?(?:do|doing|work|working|involve|look|require|like)|"
    r"about\s+(?:the|this)\s+(?:role|job|position)|expected\s+of\s+me|"
    r"(?:which|what)\s+projects?|(?:who|what)\s+(?:is|are)\s+the\s+(?:end\s+)?clients?\b",
    "stack": r"tech(?:nology|nical)?\s+stack|(?:which|what)\s+(?:technolog\w+|tools|frameworks?|"
    r"programming\s+languages?)",
    "company": r"what\s+(?:does|do)\s+(?:the|your|this|you)\s*(?:company|organi[sz]ation|firm)?\s+"
    r"(?:do|make|build|sell)\b|about\s+(?:the|your|this)\s+(?:company|organi[sz]ation|firm)|"
    r"(?:company|work|office|team)\s+culture|\bculture\b|work\s+environment|"
    r"how\s+(?:big|old|large)\s+is\s+(?:the|your|this)\s+(?:company|organi[sz]ation|firm)|"
    r"\b(?:clients|customers|competitors)\b",
    "growth": r"\bpromotions?\b|career\s+(?:path|growth|progress\w*)|\bgrowth\b|\bmentor\w*|"
    r"\bappraisals?\b|\bhike\b|training\s+(?:programme|program|budget|for|do|is)|"
    r"learning\s+(?:opportunit\w+|budget)|certifications?",
    "contract": r"\bpermanent\b|full[- ]?\s?time|part[- ]?\s?time|\bprobation\w*|\bbond\b|"
    r"employment\s+type|(?:a|the|fixed[- ]term)\s+contract\b",
    "travel": r"\btravel(?:ling|ing)?\b",
    "equipment": r"\b(?:laptop|equipment)\b",
    "dress": r"dress\s+code",
    "recording": r"(?:my|the|this)\s+(?:interview\s+)?(?:recording|video|data)\b|"
    r"who\s+(?:will|can|would|gets\s+to)\s+(?:see|watch|review|read)|is\s+this\s+(?:being\s+)?"
    r"recorded",
}
_NARROW = frozenset({"bonus", "equity", "benefits", "leave", "relocation", "visa"})
"""Asked beside something wider ("a bonus on top of the salary"), these are what is asked about."""
_COMPILED = {topic: re.compile(pattern, re.IGNORECASE) for topic, pattern in _TOPICS.items()}
# Words that belong to the job in any interview. Everything else needs the job named beside it:
# "what are the results?" and "is the server remote?" are a candidate thinking about a question.
_SURE = re.compile(
    r"\b(?:salary|ctc|compensation|remuneration|bonus|esops?|stock\s+options?|provident\s+fund|"
    r"work(?:ing)?\s+from\s+home|wfh|working\s+hours|work\s+timings?|notice\s+period|joining\s+"
    r"date|start(?:ing)?\s+date|hear\s+back|next\s+(?:rounds?|steps?)|after\s+(?:this|the)\s+"
    r"interview|(?:hiring|interview|selection|recruitment)\s+process|visa|report\s+to|"
    r"dress\s+code|day[- ]to[- ]day|career\s+(?:path|growth)|probation|paid\s+leaves?|"
    r"my\s+(?:designation|job\s+title)|"
    r"how\s+many\s+(?:more\s+)?(?:rounds|interviews)\s+(?:are|will|do|is)|"
    r"(?:when|how)\s+(?:will|do|would)\s+you\s+(?:announce|share|declare|send|tell)\b"
    r"[^?]{0,20}\bresults?|"
    r"(?:is|are|will)\s+there\s+(?:be\s+)?(?:an?\s+|any\s+)?(?:bond|overtime|night\s+shifts?|"
    r"shifts?|"
    r"relocation|insurance|incentives?|service\s+agreement)|how\s+many\s+(?:paid\s+)?(?:leaves|"
    r"holidays)\s+"
    r"(?:do|will|would|can)\s+(?:i|we)|who\s+(?:is|are)\s+the\s+(?:end\s+)?clients?|"
    r"tech(?:nology|nical)?\s+stack\s+(?:do|does|will|would|are)\s+(?:you|we|i|the\s+team)|"
    r"annual\s+leaves?|how\s+much\s+(?:will|would|do)\s+(?:i|you)\s+(?:be\s+)?(?:paid|pay|earn))\b",
    re.IGNORECASE,
)
_SCOPE = re.compile(
    r"^\W*(?:is\s+(?:this|it)\s+(?:an?\s+)?(?:\w+[\s-]+){0,2}?(?:full[- ]?\s?time|"
    r"part[- ]?\s?time|permanent|contract|remote|hybrid|on-?\s?site|work\s+from\s+(?:home|"
    r"office)|wfh)(?:\s+(?:only|job|role|"
    r"position|or\b.*))?|what(?:'s|\s+is)\s+the\s+(?:package|pay|salary|ctc|location|"
    r"notice\s+period))"
    r"\W*$|"
    r"\b(?:(?:this|the|that|your)\s+(?:role|job|position|company|organi[sz]ation|firm|team|office|"
    r"offices|interview|recruiter|hiring\s+(?:team|manager))|do\s+you\s+(?:guys\s+)?(?:offer|"
    r"provide|have\s+(?:a\s+|any\s+)?(?:hybrid|remote|flexible|office|bonus|insurance|dress))|"
    r"employees?|(?:will|would|can|could|do|should)\s+i\s+(?:be\s+)?(?:get|have|need|working|work|"
    r"join|start|expect|know|receive|paid|travel|relocate)|work\s+here|working\s+here|"
    r"work\s+for\s+you)\b",
    re.IGNORECASE,
)
_ASKS = re.compile(
    r"^(?:(?:um+|uh+|so|okay|ok|well|and|also|actually|sorry|yes|yeah|sure|hi|hello|thanks|"
    r"thank\s+you|excuse\s+me|by\s+the\s+way|before\s+(?:that|we\s+go\s+on|i\s+answer(?:\s+that)?)|"
    r"one\s+(?:more\s+)?(?:question|thing)|quick\s+question|i\s+(?:have|had|'ve\s+got)\s+(?:a|one|"
    r"another)\s+(?:quick\s+)?question)[\s,.:!-]+)*"
    r"(?:what|when|where|which|who|whom|how|why|is|are|was|do|does|did|can|could|will|would|should|"
    r"may|has|have|i\s+(?:want(?:ed)?|would\s+like|'?d\s+like|wanna)\s+to\s+(?:know|ask)|"
    r"i'?d\s+like\s+to\s+(?:know|ask)|i(?:'m|\s+am|\s+was)\s+(?:just\s+)?(?:wondering|curious)|"
    r"(?:please\s+)?tell\s+me|let\s+me\s+know|any\s+(?:idea|chance|bonus|benefits)|"
    r"about\s+the|regarding)\b",
    re.IGNORECASE,
)


_HAS_ONE = re.compile(
    r"^(?:(?:um+|uh+|so|ok(?:ay)?|yes|yeah|yep|sure|actually|please)[\s,.!-]+)*"
    r"i(?:\s+do)?(?:\s+have|'ve\s+got|\s+had|'?d\s+like\s+to\s+ask|\s+want(?:ed)?\s+to\s+ask)\s+"
    r"(?:just\s+)?(?:a|one|two|three|some|a\s+few|a\s+couple\s+of|another|something|you)"
    r"(?:\s+(?:more|quick|small))?(?:\s+(?:questions?|things?|something))?"
    r"(?:\s+(?:to\s+ask|for\s+you|about\s+(?:it|that|this)))?\W*$",
    re.IGNORECASE,
)


def has_a_question(text: str) -> bool:
    """ "Yes, I have a question": they have one, and haven't asked it yet."""
    return bool(_HAS_ONE.match(meaning.plain(text)))


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def terms(text: str) -> set[str]:
    return {
        _stem(word)
        for word in re.findall(r"[a-z0-9]+", text.lower())
        if word not in STOPWORDS and len(word) > 1
    }


def job_topics(text: str) -> frozenset[str]:
    """What a question about the job is about: `{"pay"}`, `{"remote", "hours"}`, ..."""
    flat = meaning.plain(text)
    return frozenset(topic for topic, pattern in _COMPILED.items() if pattern.search(flat))


def asks(text: str) -> bool:
    """Whether `text` is put as a question or a request to know. Speech-to-text often leaves the
    question mark out, so how it starts counts as much."""
    flat = meaning.plain(text)
    return flat.endswith("?") or bool(_ASKS.match(flat))


def about_the_job(text: str) -> bool:
    """Whether, in the middle of the interview, the candidate is asking about the company, the
    role, the process or the pay rather than answering (product audit Q57). Strict: an answer
    taken for a question would be lost."""
    flat = meaning.plain(text)
    if len(flat.split()) > QUESTION_WORDS or not asks(flat):
        return False
    if len(flat.rpartition("?")[2].split()) > 3 and "?" in flat:
        return False  # they asked it to answer it: "What happens to the salary? We index it."
    return bool(job_topics(flat)) and bool(_SURE.search(flat) or _SCOPE.search(flat))


def match(question: str, faq: Sequence[FaqEntry]) -> FaqEntry | None:
    """The FAQ entry that answers the candidate's question, or None. One about the same topic
    does, and one that shares at least half its question's words (two of them, or one for a
    one-word entry), unless the two are plainly about different things."""
    asked_terms, asked_topics = terms(question), job_topics(question)
    asked_meaning = meaning.concepts(question)
    best: tuple[float, int, FaqEntry] | None = None
    for index, entry in enumerate(faq):
        wanted, topics = terms(entry.question), job_topics(entry.question)
        shared_topics = asked_topics & topics
        if asked_topics and topics and not shared_topics:
            continue
        if asked_topics & _NARROW and not shared_topics & _NARROW:
            continue
        score = 0.0
        if wanted and asked_terms:
            shared = len(asked_terms & wanted)
            if shared >= min(2, len(wanted)) and shared / len(wanted) >= MIN_SCORE:
                score = shared / len(wanted)
            entry_meaning = meaning.concepts(entry.question)
            alike = len(asked_meaning & entry_meaning)
            if (
                alike >= min(2, len(entry_meaning))
                and alike / max(1, len(entry_meaning)) >= MIN_SCORE
            ):
                score = max(score, alike / len(entry_meaning))
        if shared_topics:
            # The same subject in other words; closer the fewer other subjects either one has.
            score += len(shared_topics) / len(asked_topics | topics)
        if score <= 0:
            continue
        candidate = (score, -index, entry)
        if best is None or candidate[:2] > best[:2]:
            best = candidate
    return best[2] if best else None
