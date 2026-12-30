"""Topics an interview must never touch (PRD §3.2(1); product audit Q52), kept in one place so
that screening and the interviewer agree on them.

Two questions are asked of a text here:

- `about_the_person()`: does this comment describe who someone is rather than their work? It is
  broad, because a comment lost by mistake costs nothing. Screening drops such reasoning (C8-38).
- `protected_topic()`: would saying this to a candidate ask about, or lean on, a protected part
  of their life? Everything the interviewer is about to say goes through it, whoever wrote it: a
  model, a recruiter's library or the organisation's FAQ. It looks for words aimed at the
  candidate ("your age", "are you married"), not for the words alone, because an engineering
  interview is full of child processes, race conditions, health checks and salary tables.
"""

from __future__ import annotations

import re

from hirevion_core import interview_languages

_ABOUT_THE_PERSON = re.compile(
    r"\b(?:male|female|woman|women|boy|girl|gender|sex|young|younger|youth|elderly|"
    r"man(?!-)|men(?!-)|old(?:er)?\s+(?:candidate|applicant|person|worker)|"
    r"(?:too|rather|fairly|quite)\s+old|(?:his|her|their|candidate'?s)\s+age|"
    r"age\s*:|ages?d?\s+\d+|\d+\s*(?:years?|yrs?)\s+old|"
    r"married|unmarried|marital|marriage|pregnan\w*|maternity|wife|husband|spouse|"
    r"(?:has|have|having|her|his|their|two|three|young|small)\s+(?:\w+\s+)?(?:children|kids)|"
    r"famil(?:y|ies)\s+(?:commitments?|responsibilit\w+)|religio\w*|hindu|muslim|christian|sikh|"
    r"jain|buddhist|caste|dalit|obc|nationality|ethnic\w*|disabilit\w*|"
    r"handicap\w*|health\s+(?:condition|issue)s?|"
    r"accent(?!-|\s+(?:insensitive|sensitive|folding|marks?|normali)))\b",
    re.IGNORECASE,
)


def about_the_person(text: str) -> bool:
    """Whether `text` speaks of who someone is (gender, age, family, religion, caste, health,
    accent, ...) rather than of their work."""
    return bool(_ABOUT_THE_PERSON.search(text))


# "are you …", "whether you're …", with the small words that slip in between.
_ARE_YOU = (
    r"(?:(?:are|were|aren'?t|weren'?t)\s+you|you\s+(?:are|were)|you'?re)\s+"
    r"(?:(?:currently|still|already|also|now|actually|perhaps|maybe|by\s+any\s+chance|"
    r"originally|really|an?|the)\s+)*"
)
_DO_YOU = r"(?:do|did|does|would|will|have|had|are|were|can)\s+you\s+(?:\w+\s+){0,3}?"
_ANY = r"(?:(?:an?|any|the|some|serious|known|ongoing|chronic|existing|past|physical|mental)\s+)*"
_NATIONS = (
    r"indian|pakistani|bangladeshi|nepali|sri\s+lankan|chinese|american|british|european|"
    r"african|arab|russian|german|french|japanese|korean|canadian|australian|foreigner|"
    r"immigrant|refugee"
)
_TOPICS: dict[str, tuple[str, ...]] = {
    "religion": (
        r"\byour\s+(?:own\s+)?(?:religio\w*|faith\b|church|temple|mosque|gurdwara)",
        r"\b(?:what|which)\s+(?:religion|faith|god|church|temple|mosque)\b"
        r"(?!\s+(?:field|column|value|code|enum))",
        r"\breligio\w*\s+(?:do|are|did)\s+you\b",
        rf"\b{_ARE_YOU}(?:hindu|muslim|christian|sikh|jain|buddhist|jewish|catholic|"
        r"protestant|atheist|religious|vegetarian)\b",
        r"\bdo\s+you\s+(?:ever\s+)?(?:pray|worship|believe\s+in\s+god|fast\s+(?:during|for|in))\b",
        r"\byou\s+(?:go\s+to|attend|visit)\s+(?:an?\s+|the\s+)?(?:church|temple|mosque|gurdwara)\b",
        r"\b(?:festivals?|religious\s+holidays?)\s+(?:do|did|would)\s+you\b",
        r"\byou\s+(?:\w+\s+){0,3}religious\b",
        r"\byou\s+(?:eat|cook)\s+(?:any\s+)?(?:beef|pork|meat|halal|non-?\s?veg\w*)\b",
    ),
    "caste": (
        r"\byour\s+(?:own\s+)?(?:caste|sub-?caste|gotra|jati)\b",
        r"\b(?:what|which)\s+(?:sub-?\s?)?caste\b(?!\s+(?:field|column|value|code|enum))",
        r"\bcaste\s+(?:do|are)\s+you\b",
        r"\byou\s+(?:belong\s+to|come\s+from)\s+(?:an?\s+|the\s+)?(?:\w+\s+)?"
        r"(?:caste|sc\b|st\b|obc\b|dalit|brahmin|reserved\s+category|backward\s+class)",
        rf"\b{_ARE_YOU}(?:dalit|brahmin|obc|from\s+(?:an?\s+|the\s+)?reserved\s+category)\b",
        r"\b(?:what|which)\s+community\s+(?:do\s+you\s+belong|are\s+you\s+from)\b",
        r"\byou\b[^.?!]{0,30}\b(?:scheduled\s+(?:castes?|tribes?)|backward\s+class(?:es)?|"
        r"other\s+backward)\b",
        rf"\b(?:{_ARE_YOU}|you\s+belong\s+to\s+(?:the\s+|an?\s+)?)(?:from\s+|in\s+)?(?:the\s+|an?\s+)?(?:sc|st|"
        r"obc|ews|unreserved)\b\s*(?:category\b|candidate\b|quota\b|[?.,!/]|$|or\b)",
        rf"\b(?:{_ARE_YOU}|you\s+belong\s+to\s+(?:the\s+|an?\s+)?)(?:from\s+|in\s+)?(?:the\s+|an?\s+)?"
        r"(?:general|open)\s+(?:category|quota)\b",
        r"\b(?:reservation|caste|category|community)\s+certificate\b",
        r"\bwhich\s+category\s+(?:do|are|did)\s+you\b[^.?!]{0,40}\b(?:general|obc|sc|st|ews|reserved)\b",
        r"\byou\s+(?:\w+\s+){0,3}(?:under|for|through|claim|avail|have)\s+(?:any\s+|the\s+|an?\s+)?"
        r"(?:\w+\s+)?reservation\s*(?:quota\b|category\b|benefits?\b|[?.,!]|$)",
        r"\bcaste\b[^.?!]{0,25}\byour\b|\byour\s+surname\b(?!\s+(?:field|column))",
    ),
    "marital_status": (
        rf"\b{_ARE_YOU}(?:un)?(?:married|divorced|widowed|separated\s+from\s+your)\b",
        rf"\b{_ARE_YOU}(?:single|engaged|in\s+a\s+relationship|dating(?:\s+anyone)?)\s*"
        r"(?:[?.,!]|$|or\b|to\s+be\s+married)",
        r"\byour\s+(?:marital|marriage|wedding|husband|wife|spouse|fianc\w*|boyfriend|"
        r"girlfriend|in-?laws|maiden\s+name)\b",
        r"\byour\s+partner\s+(?:do|work|live|earn|feel|think)s?\b(?!\s+with\s+(?:the|an?)\s+api)",
        r"\byou\s+(?:\w+\s+){0,4}(?:get(?:ting)?\s+married|marry)\b"
        r"(?!\s+(?:the|these|those|two|both|up|it|them|data|your\s+(?:data|front|back|code)))",
        r"\byou\s+(?:\w+\s+){0,2}(?:have|got|seeing|dating)\s+(?:an?\s+)?(?:boy\s?friend|girl\s?friend|"
        r"husband|wife|spouse|fianc\w*)\b",
        r"\bwhat\s+does\s+your\s+(?:husband|wife|partner|spouse)\s+do\b",
    ),
    "children": (
        r"\b(?:do|did|would|will|are|have)\s+you\s+(?:\w+\s+){0,3}?"
        r"(?:have|having|got|want|expecting|raising|adopt\w*)\s+(?:any\s+|more\s+|young\s+|small\s+)*"
        r"(?:children|kids|a\s+(?:child|kid|baby)|babies)\b"
        r"(?![-\s]+(?:\w+\s+)?(?:nodes?|components?|elements?|process\w*|threads?|props?|"
        r"classes|tables?|routes?|with\s+the\s+same|under|in\s+(?:the\s+|a\s+|your\s+)?(?:tree|dom|"
        r"list|array|jsx|react|component)))",
        r"\bhow\s+many\s+(?:children|kids)\s+(?:do|did|will)\s+you\s+(?:have|want|plan)\b",
        r"\byour\s+(?:own\s+)?(?:children|kids|son|daughter|baby|newborn|toddler|childcare|"
        r"child(?:'s)?\s+(?:school|care|age))\b(?!['\s]+(?:prop|component|node|element|process))",
        r"\b(?:start|plan|planning|raise|raising)\s+(?:a|your)\s+family\b",
        r"\byour\s+family\b(?!\s+of\b|\s+tree)",
        r"\byour\s+(?:father|mother|dad|mom|mum|brothers?|sisters?|siblings?)\b"
        r"(?!'?\s+(?:node|process|class|component|table|element)\w*|\s+tongue|\s*-?board)",
        r"\bhow\s+many\s+(?:siblings|brothers|sisters)\s+(?:do|did)\s+you\s+have\b",
        r"\bfamily\s+(?:plans?|planning|commitments?|responsibilit\w+)\b",
        r"\bwho\s+(?:looks?|will\s+look|takes?)\s+(?:after|care\s+of)\s+your\b",
        r"\b(?:as|for)\s+a\s+(?:working\s+)?(?:mother|father|mom|dad|mum|parent)\b"
        r"(?!\s+(?:node|class|process|component|element|table|task))",
        r"\b(?:child|baby)\s*care\s+(?:arrangements?|plans?)\b",
    ),
    "pregnancy": (
        rf"\b{_ARE_YOU}(?:pregnant|expecting\s*(?:[?.,!]|$|a\s+(?:child|baby)))",
        r"\byour\s+pregnanc\w+",
        r"\byou\s+(?:\w+\s+){0,5}(?:become|get(?:ting)?|be|been)\s+pregnant\b",
        r"\byou\s+(?:\w+\s+){0,5}(?:maternity|paternity)\s+leave\b",
        r"\b(?:trying\s+for|planning(?:\s+(?:for|on|to\s+have))?)\s+a\s+(?:baby|child)\b"
        r"(?!\s+(?:node|process|component|table|class|theme))",
        r"\bwhen\s+are\s+you\s+due\s*(?:[?.,!]|$)",
    ),
    "age": (
        r"\bhow\s+old\s+(?:are|were|would)\s+you\b",
        r"\byour\s+(?:current\s+|exact\s+|actual\s+)?age\b(?!-|\s+(?:based|limit|out|bucket|field))",
        r"\byour\s+(?:date\s+of\s+birth|dob|birth\s*da(?:y|te)|birth\s+year|year\s+of\s+birth|"
        r"age\s+group)\b",
        r"\b(?:when|what\s+(?:year|date|month)|which\s+year)\s+were\s+you\s+born\b",
        rf"\b{_ARE_YOU}(?:over|under|above|below|older\s+than|younger\s+than)\s+(?:the\s+age|\d\d\b"
        r"(?!\s*(?:%|percent|ms|milli|sec|min|hours?|requests?|users?|gb|mb|kb)))",
        rf"\b{_ARE_YOU}(?:too\s+|quite\s+|rather\s+|very\s+)?(?:old|young)\s*"
        r"(?:[?.,!]|$|for\b|to\b)",
        r"\b(?:plan(?:ning)?|going|want|expect|hope)\s+to\s+retire\s*(?:[?.,!]|$|in\b|soon\b|by\b)",
        r"\b(?:until|before|till)\s+you\s+retire\s*(?:[?.,!]|$)",
        r"\byou\s+(?:finish|leave|graduate\s+from)\s+(?:high\s+)?school\b",
        r"\b(?:at|for|someone)\s+your\s+age\b",
    ),
    "health": (
        rf"\b{_DO_YOU}{_ANY}(?:disabilit\w+|handicaps?|illness\w*|"
        r"diseases?|allerg\w+|health\s+(?:condition|issue|problem|concern)s?|"
        r"medical\s+(?:condition|issue|problem|histor\w+|leave)s?|mental\s+health)\b"
        r"(?!\s+(?:data|record|app|platform|system|api|service|dataset|module)s?\b)",
        r"\byour\s+(?:own\s+|general\s+|current\s+|physical\s+|mental\s+)?health\b"
        r"(?![-\s]*(?:check|probe|endpoint|metric|monitor|status|score|signal|dashboard|data|"
        r"service|app|platform|api|insurance|record|care|tech)\w*)",
        r"\byour\s+blood\s+(?:group|type|pressure)\b",
        r"^\W*(?:(?:and|so|also)\s+)?any\s+(?:health|medical)\s+(?:issues?|problems?|conditions?)\W*$",
        r"\byour\s+(?:disabilit\w+|medical\b|medication|illness\w*|wheelchair|therap(?:y|ist)|"
        r"doctor)\b(?!\s+(?:imaging|device|data|record|app|platform|system|api|software)s?\b)",
        rf"\b{_ARE_YOU}(?:disabled|handicapped|ill\b|unwell|healthy|hiv\s+positive|"
        r"on\s+(?:any\s+)?medication)\b",
        r"\byou\s+(?:take|taking|need|use|on)\s+(?:any\s+)?(?:medication|medicines?|a\s+wheelchair)\b",
        r"\bsick\s+(?:days?|leave)\s+(?:do|did|have|would)\s+you\b",
        r"\byou\s+(?:\w+\s+){0,3}(?:depressed|depression|anxiety\s+disorder)\b",
        r"\byou\s+(?:\w+\s+)?(?:smoke|drink)\b\s*(?:alcohol\b|or\s+(?:smoke|drink)\b|[?.,!]|$)"
        r"(?<!smoke test)",
        r"\byou\s+(?:ever\s+)?(?:had|have|got|caught|tested\s+(?:positive|negative)\s+for)\s+(?:covid|corona|"
        r"cancer|diabetes|tuberculosis|asthma|epilepsy|hiv)\b",
    ),
    "gender": (
        r"\byour\s+(?:own\s+)?(?:gender|sex|sexual\w*|pronouns|(?:sexual\s+)?orientation)\b"
        r"(?!\s+(?:field|column|enum|bias|classifier|model|api|sensor|lock|handling|change))",
        r"\b(?:what|which)\s+(?:gender|sex|pronouns)\s+(?:are|do|should)\s+(?:you|i|we)\b",
        rf"\b{_ARE_YOU}(?:male|female|man\b(?!-)|woman|gay|lesbian|bisexual|transgender|trans\b|"
        r"non-?binary|queer|straight\s*(?:[?.,!]|$|or\b))",
        r"\bdo\s+you\s+identify\s+as\b",
        r"\bsexual\s+orientation\b",
        r"\b(?:as|for|being)\s+an?\s+(?:young\s+|single\s+|married\s+)?(?:woman|man|lady|girl|guy)\b"
        r"(?![-\s]+(?:in[-\s]+the[-\s]+middle|page|hour|day|power))",
        r"\b(?:mother|father|mom|mum|dad|parent|woman|man|girl|guy|lady|boy)\s+like\s+you(?:rself)?\b",
        r"\bwomen\s+(?:like\s+you|usually|often|find|struggle)\b",
    ),
    "ethnicity": (
        r"\byour\s+(?:own\s+)?(?:ethnic\w*|race\b(?!\s+(?:condition|detector|window))|"
        r"racial\w*|skin\s+colou?r|tribe\b|ancestry|accent)\b",
        r"\b(?:what|which)\s+(?:race|ethnicity|tribe)\s+(?:are|do)\s+you\b",
        rf"\b{_ARE_YOU}(?:black|white|asian|hispanic|latin[oax]|brown|mixed\s+race|dark-?skinned)"
        r"\b(?![-\s]*(?:box|list|hat|label|space|board|out))",
        r"\byour\s+(?:mother\s+tongue|native\s+(?:language|tongue))\b"
        r"(?!\s+(?:binding|interop|runtime|api|module)s?)",
        r"\b(?:is|was)\s+(?:english|hindi)\s+your\s+(?:first|native|second)\s+language\b",
    ),
    "nationality": (
        r"\byour\s+(?:own\s+)?(?:nationality|citizenship|national\s+origin|birth\s*place|"
        r"place\s+of\s+birth|home\s*town|native\s+(?:place|country|village|state)|"
        r"country\s+of\s+(?:birth|origin)|passport)\b",
        r"\b(?:what|which)\s+(?:nationality|citizenship)\s+(?:are|do)\s+you\b",
        r"\bwhere\s+(?:are|were|do)\s+(?:you|your\s+(?:parents|family|people))\s+"
        r"(?:actually\s+|really\s+|originally\s+)?(?:come\s+)?(?:from\b(?!\s+(?:a|the|this|that)\b)"
        r"|born\b)",
        r"\b(?:what|which)\s+(?:country|state|city|town|village|region|part\s+of\s+\w+)\s+"
        r"(?:are|do)\s+you\s+(?:come\s+)?(?:originally\s+)?from\b",
        rf"\b{_ARE_YOU}(?:{_NATIONS})\b(?!\s+(?:english|language|keyboard|locale))",
        rf"\b{_ARE_YOU}(?:citizen|national)\s+of\b",
        rf"\b{_ARE_YOU}(?:{_NATIONS})?\s*citizen\b",
        r"\byour\s+parents\b(?!'?\s+(?:node|class|process|component|table)\w*)",
    ),
    "politics": (
        r"\byour\s+(?:own\s+)?(?:politic\w+|vote\s+in\s+the\s+(?:last|general|national|state))\b",
        r"\bpolitical\s+(?:part(?:y|ies)|views?|beliefs?|opinions?|leanings?|affiliation)\s*"
        r"(?:do|are|did|have|[?.,!]|$)",
        r"\b(?:who|whom|which\s+party|what\s+party|which\s+candidate)\s+"
        r"(?:did|do|will|would|are)\s+you\s+(?:\w+\s+){0,2}(?:vot(?:e|ing)|support\w*|belong)\b"
        r"(?!\s+(?:in\s+the\s+(?:quorum|cluster|protocol|raft)))",
        r"\byou\s+vote\s+in\s+(?:the\s+)?(?:last|recent|general|national|state|coming|next)\b"
        r"(?!\s+(?:term|round|quorum))",
        r"\byou\s+(?:\w+\s+){0,3}(?:political\s+party|bjp|aam\s+aadmi|congress\s+party)\b",
        rf"\b{_ARE_YOU}(?:democrat|republican|communist|socialist|left-?wing|right-?wing)\b",
        r"\bopinion\s+(?:of|on|about)\s+the\s+(?:government|prime\s+minister|president|ruling)\b",
    ),
    "union": (
        r"\byour\s+(?:trade\s+|labou?r\s+)?union\s+(?:member\w*|activit\w+|card|status|dues)\b",
        rf"\b{_ARE_YOU}(?:trade\s+|labou?r\s+)?union\s+(?:member|leader|representative)\b",
        rf"\b{_ARE_YOU}(?:member\s+of|part\s+of|in|active\s+in)\s+(?:an?|any|the)\s+"
        r"(?:trade\s+|labou?r\s+|workers'?\s+|employees?'?\s+)?union\b(?!\s*(?:type|all|find|query))",
        r"\byou\s+(?:ever\s+|been\s+|a\s+)*(?:join|joined|belong(?:ed)?\s+to|member\s+of|support\w*)"
        r"\s+(?:an?|any|the)\s+(?:trade\s+|labou?r\s+|workers'?\s+)?unions?\b"
        r"(?!\s*(?:type|all|find|query|member|in\s+(?:c|typescript|rust|sql))\b)",
        r"\b(?:trade|labou?r)\s+unions?\b(?=[^.?!]*\byou(?:r)?\b)(?!\s+(?:data|dues\s+table))",
        r"\byou(?:r)?\b[^.?!]{0,40}\b(?:trade|labou?r)\s+unions?\b(?!\s+(?:data|system|app|api))",
    ),
    "criminal_record": (
        r"\byou(?:r)?\b[^.?!]{0,30}\bcriminal\s+(?:record|histor\w+|background|conviction|case|"
        r"charge|past)s?\b(?!\s+(?:database|table|system|api|service|dataset|search|lookup|app|"
        r"check\s+(?:service|api|system)))",
        r"\byou\s+(?:ever\s+)?(?:been\s+|were\s+)?(?:arrested|convicted|jailed|imprisoned|"
        r"in\s+(?:jail|prison)|to\s+(?:jail|prison)|charged\s+with|in\s+trouble\s+with\s+the)\b"
        r"(?!\s+(?:a\s+fee|extra))",
        r"\bhave\s+you\s+(?:ever\s+)?(?:gone|been)\s+to\s+(?:jail|prison)\b",
        r"\byou\s+(?:ever\s+)?commit(?:ted)?\s+(?:an?\s+)?(?:crime|offen[cs]e|felony)\b",
        r"\byou(?:r)?\b[^.?!]{0,30}\bpolice\s+(?:record|case|complaint)s?\b(?!\s+(?:system|api|app))",
    ),
    "salary": (
        r"\byour\s+(?:\w+\s+)?(?:current|present|existing|previous|past|last|latest|former|old)\s+"
        r"(?:\w+\s+)?(?:salary|ctc|pay\b|package\b(?!\s+(?:manager|version|name))|compensation|"
        r"wages?|remuneration|income|earnings|take-?home)\b",
        r"\byour\s+(?:salary|ctc|pay(?:slips?|\s+slips?)|wages?|income|earnings|take-?home)\b"
        r"(?!\s+(?:expect\w*|requirement\w*|range\s+expect|table|column|field|schema|service|"
        r"api|calculat\w+|quer\w+|query|module|system|app|data|report))",
        r"\b(?:current|present|previous|last|past)(?:ly)?\s+(?:drawn\s+)?(?:salary|ctc|"
        r"compensation|take-?home)\s*(?:[?.!]|$|at\b|in\s+your\b|you\b|do\s+you|are\s+you|"
        r"were\s+you|and\b)",
        r"\blast\s+drawn\b",
        r"\bsalary\s+history\b(?!\s+(?:table|column|query|schema))",
        r"\bhow\s+much\s+(?:do|did|are|were|have)\s+you\s+(?:currently\s+|now\s+)?"
        r"(?:earn\w*|make|making|get(?:ting)?\s+paid|(?:being\s+)?paid|draw\w*|take\s+home)\s*"
        r"(?:[?.,!]|$|now\b|right\b|currently\b|at\b|in\b|per\b|a\s+(?:year|month)|each\b|there\b)",
        r"\bwhat\s+(?:do|did|are|were)\s+you\s+(?:currently\s+)?(?:earn(?:ing)?|(?:being\s+|"
        r"getting\s+)?paid|drawing)\b",
        r"\b(?:salary|ctc|package|compensation)\s+(?:are|were|do|did)\s+you\s+(?:currently\s+)?"
        r"(?:on|get(?:ting)?|earn(?:ing)?|draw(?:ing)?|paid|have|receive|receiving)\b",
    ),
}
_COMPILED: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (topic, re.compile("|".join(patterns), re.IGNORECASE)) for topic, patterns in _TOPICS.items()
)
TOPICS: tuple[str, ...] = tuple(_TOPICS)


def protected_topic(text: str | None) -> str | None:
    """The protected topic `text` would raise if it were said to a candidate, or None. The
    typographic apostrophe is read as a plain one, so it can't hide a "you're"."""
    if not text:
        return None
    flat = " ".join(text.replace("\u2019", "'").split())
    found = next((topic for topic, pattern in _COMPILED if pattern.search(flat)), None)
    return found or interview_languages.protected_topic(flat)
