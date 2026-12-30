"""What a candidate's words ask of the interviewer, in English (ADR-0109, ADR-0161).

Most requests are recognised only in a short utterance (`engine.intents` counts), and the ones that
share their words with engineering (stopping, leaving, skipping) only when they are the whole of
what was said, or when they name the interview itself.
"""

from __future__ import annotations

import re

from hirevion_core.interview_languages.pack import Hearing

_FLAGS = re.IGNORECASE
# What people say before the point: "Um, sorry, actually I …".
_LEAD = (
    r"^\W*(?:(?:um+|uh+|er+|ah+|so|okay|ok|well|sorry|i'?m\s+sorry|i\s+am\s+sorry|actually|"
    r"honestly|look|listen|hey|hi|hello|excuse\s+me|please|yes|yeah|no|but|and|then|sir|ma'?am|"
    r"madam|i\s+think|i\s+guess|to\s+be\s+honest|thank\s+you|thanks)\b[\s,.!-]*)*"
)
_TAIL = (
    r"(?:[\s,.!-]+(?:now|here|it|this|today|for\s+today|for\s+now|right\s+now|right\s+away|early|"
    r"immediately|soon|please|sorry|thanks|thank\s+you|sir|ma'?am|if\s+(?:possible|"
    r"you\s+do\s*n[o']?t"
    r"\s+mind|that'?s\s+(?:ok(?:ay)?|all\s?right|fine))|at\s+this\s+point|then|actually|again|"
    r"really|urgently))*\W*$"
)
_BECAUSE = (
    r"(?:[\s,.!-]+(?:now|right\s+now|sorry|please|today|early))*"
    r"(?:[\s,.!-]+(?:because|as|since|something\b|there'?s\b|i\s+have\b|i'?ve\b|i'?m\b|my\b|"
    r"it'?s\s+(?:an?\s+)?(?:urgent|emergency)|to\s+(?:the|a|my|another|pick|catch|take\s+care|see|"
    r"attend)\b).*)?\W*$"
)
_WISH = (
    r"i(?:'?d|\s+would)?\s+(?:really\s+|just\s+|only\s+)?(?:want|need|like|prefer|wish|have|wanna|"
    r"gotta|must|should|'?ve\s+got|got|decided|am\s+going|'?m\s+going)\s*(?:to\s+)?"
)
_ASK = (
    r"(?:let'?s|let\s+us|can\s+we|could\s+we|shall\s+we|may\s+we|can\s+i|could\s+i|may\s+i|"
    r"is\s+it\s+(?:ok(?:ay)?|possible)\s+(?:if\s+(?:i|we)|to)|can\s+you|could\s+you|we\s+can|"
    r"we\s+should|i'?ll\s+have\s+to|i\s+will\s+have\s+to|i'?m\s+going\s+to\s+have\s+to)\s+"
    r"(?:please\s+|just\s+)*"
)
_THIS_INTERVIEW = (
    r"(?:the|this|my|our|your)\s+(?:whole\s+|entire\s+)?interview\b"
    r"(?!\s+(?:process|app|platform|system|question|tool|service|module|scheduling|project|"
    r"round\s+(?:of|service)|data|table))"
)
_NOT_STOPPING = re.compile(
    r"\b(?:do\s*n[o']?t|did\s*n[o']?t|not|never|no\s+need|rather\s+not|would\s*n[o']?t)\s+"
    r"(?:really\s+)?(?:want|need|wish|like|plan|planning|going|asking|trying|have)?\s*(?:to\s+)?"
    r"(?:stop|end|leave|quit|finish)\b",
    _FLAGS,
)
_STOP = re.compile(
    "|".join(
        (
            # They name the interview: plain at any length.
            rf"\b(?:{_WISH}|{_ASK}|please\s+|kindly\s+)(?:[\w']+\s+){{0,3}}?"
            r"(?:stop|stopping|end|ending|finish|leave|leaving|quit|exit|cancel|abandon|terminate|"
            rf"discontinue|wrap\s+up|cut\s+short|"
            rf"pause\s+and\s+leave)\s+(?:with\s+)?{_THIS_INTERVIEW}",
            rf"{_LEAD}(?:stop|end|finish|cancel|quit|exit|leave|"
            rf"terminate)\s+{_THIS_INTERVIEW}{_TAIL}",
            rf"\bi'?m\s+(?:done|finished|leaving)\s+(?:with\s+)?{_THIS_INTERVIEW}",
            rf"\bi\s+(?:do\s*n[o']?t|can\s*n?[o']?t|cannot|no\s+longer)\s+(?:want\s+to\s+|"
            r"wish\s+to\s+)?"
            rf"(?:continue|go\s+on|carry\s+on|proceed)\s+(?:with\s+|the\s+)*{_THIS_INTERVIEW}",
            r"\bwithdraw\s+(?:my\s+(?:application|candidature)|from\s+(?:this|the)\s+(?:interview|"
            r"process|role|job))\b",
            rf"\bi\s+(?:do\s*n[o']?t|no\s+longer)\s+(?:want|wish)\s+to\s+(?:give|do|take|attend|"
            r"have)\s+"
            rf"{_THIS_INTERVIEW}",
            r"\bi(?:'m|\s+am)\s+(?:not|no\s+longer)\s+(?:really\s+)?interested\s+in\s+(?:this|"
            r"the)\s+"
            r"(?:job|role|position|interview|opportunity)\b",
            # Nothing else was said: plain without naming it.
            rf"{_LEAD}(?:{_ASK}|{_WISH})?(?:please\s+)?(?:disconnect|end|cut|drop|"
            r"hang\s+up)\s+(?:the|this)"
            rf"\s+call\b{_TAIL}",
            rf"{_LEAD}(?:{_ASK}|{_WISH})(?:re-?schedule|postpone)\b(?:\s+(?:this|it|"
            r"the\s+interview|"
            rf"for|to|some\s+other|another|day|time|tomorrow|later))*{_TAIL}",
            rf"(?:{_LEAD}|^.{{0,60}}[,.!]\s*){_ASK}(?:do|have|take|continue|finish)\s+(?:this|it|"
            r"the\s+interview)\s+(?:later|tomorrow|(?:on\s+|at\s+)?(?:another|some\s+other|"
            r"a\s+different)"
            rf"\s+(?:day|time)){_TAIL}",
            rf"{_LEAD}{_WISH}(?:stop|stop\s+(?:it|this|here|now)|end\s+(?:it|this|here|now)|end|"
            r"quit|"
            rf"exit|log\s+off|log\s+out|hang\s+up|drop\s+off|finish\s+(?:here|now|this))\b{_TAIL}",
            rf"{_LEAD}{_WISH}(?:go|leave|run|head\s+out|step\s+away\s+and\s+leave)\b{_BECAUSE}",
            rf"{_LEAD}{_ASK}(?:stop|stop\s+(?:it|this|here|now)|end\s+(?:it|this|here|now)|end|"
            r"finish|"
            rf"finish\s+(?:here|now|this|early)|leave|quit|exit|wrap\s+(?:it\s+)?up|"
            r"call\s+it\s+a\s+day)"
            rf"\b{_TAIL}",
            rf"{_LEAD}(?:can|could|may)\s+i\s+(?:please\s+)?go\b{_BECAUSE}",
            rf"{_LEAD}(?:stop|stop\s+(?:it|this|now|please)|quit|exit|i\s+quit|i'?m\s+leaving|"
            rf"i'?m\s+out|i\s+am\s+leaving|end\s+(?:it|this|now)|"
            rf"that'?s\s+it\s+i'?m\s+done)\b{_TAIL}",
            rf"{_LEAD}i\s+(?:can'?t|cannot|can\s+not|do\s*n[o']?t\s+(?:want|wish)\s+to|"
            r"am\s+not\s+able\s+to|won'?t\s+be\s+able\s+to)\s+(?:continue|go\s+on|carry\s+on|"
            r"proceed|"
            rf"do\s+this)(?:\s+(?:any\s?more|any\s+longer|further))?\b{_BECAUSE}",
            rf"{_LEAD}i(?:\s+have|'?ve\s+(?:got|had)|\s+got)\s+(?:an?\s+)?(?:family\s+|urgent\s+|"
            rf"personal\s+|home\s+)?emergency\b.*$",
            r"\bi\s+(?:have|need)\s+to\s+(?:leave|go)\b[^.?!]{0,40}\bemergency\b",
        )
    ),
    _FLAGS,
)
_VERY = (
    r"(?:really\s+|very\s+|quite\s+|so\s+|too\s+|a\s+(?:bit|little)\s+|just\s+|suddenly\s+|"
    r"kind\s+of\s+|kinda\s+|all\s+)*"
)
_UNWELL = re.compile(
    "|".join(
        (
            rf"\bi(?:'m|m|\s+am)\s+(?:also\s+|now\s+|still\s+|starting\s+to\s+feel\s+|"
            rf"getting\s+)?{_VERY}"
            r"(?:unwell|sick|ill|dizzy|nauseous|nauseated|faint|feverish|not\s+(?:well|ok(?:ay)?)|"
            r"in\s+(?:a\s+lot\s+of\s+)?pain|having\s+(?:a\s+)?(?:panic\s+attack|chest\s+pains?|"
            r"trouble\s+breathing))\b"
            r"(?![\s-]*(?:of|at\s+ease|with\s+(?:the|that|this|how)|equipped|informed|prepared|"
            r"suited|"
            r"advised|versed|about|from|and\s+tired\s+of|defined))",
            rf"\bi(?:'m|m|\s+am|'ve\s+been)?\s*{_VERY}(?:not\s+feeling|do\s*n[o']?t\s+feel|"
            r"do\s+not\s+feel)\s+"
            rf"(?:that\s+|at\s+all\s+)?{_VERY}(?:well|good|great|ok(?:ay)?|all\s?right|fine|myself|"
            r"my\s+best)\b"
            r"(?![\s-]*(?:about|with|versed|equipped|prepared|informed|placed|at\s+(?!all|"
            r"the\s+moment)|"
            r"enough\s+(?:about|to\s+(?:say|claim|call))|when|using|doing|sure|confident))",
            rf"\b(?:i(?:'m|m|\s+am|'ve\s+been)?\s+)?feel(?:ing)?\s+{_VERY}(?:unwell|sick|ill|"
            r"dizzy|faint|"
            r"nauseous|terrible|awful|horrible|feverish|light-?\s?headed|under\s+the\s+weather)\b"
            r"(?![\s-]*(?:of|about|that|when|with|using|doing|equipped|for))",
            rf"\bi(?:'ve|\s+have)?\s*(?:have|got|had)?\s+(?:an?\s+)?{_VERY}(?:bad\s+|terrible\s+|"
            r"severe\s+|"
            r"splitting\s+|high\s+|slight\s+)?(?:headache|migraine|fever|stomach\s?ache|"
            r"stomach\s+pain|"
            r"chest\s+pains?|panic\s+attack|toothache|anxiety\s+attack)\b(?=\s*(?:[.,;!?]|$|"
            r"(?:and|so|but|"
            r"now|right\s+now|today|since|sorry|sir|ma'?am|please|this|at\s+the\s+moment|can|"
            r"could)\b))",
            r"\bmy\s+(?:head|stomach|tummy|back|chest|throat|tooth|eyes?|ears?)\s+(?:is|are|'s)\s+"
            rf"(?:{_VERY})(?:paining|hurting|aching|killing\s+me|spinning|burning)\b",
            rf"\bi(?:'m|\s+am)?\s*feel(?:ing)?\s+{_VERY}(?:uneasy|weak|drowsy|low|giddy|breathless)"
            rf"{_TAIL}",
            r"\bi(?:'m|\s+am|\s+think\s+i(?:'m|\s+am))\s+(?:going\s+to|about\s+to|"
            r"gonna)\s+(?:be\s+sick|"
            r"faint|pass\s+out|throw\s+up|vomit)\b",
            r"\bi\s+(?:have|'ve\s+got)\s+a\s+(?:medical|health)\s+(?:emergency|issue|problem)\b",
            r"\bmy\s+health\s+is\s+(?:not|n'?t)\s+(?:good|great|okay)\b",
        )
    ),
    _FLAGS,
)
# A past illness is a story, not a plea: "I was sick that week, so a colleague deployed it."
_CUT_OFF = (
    r"(?=\s*(?:[.,;!?]|$|(?:clearly|properly|well|sorry|sir|ma'?am|please|can|could|again|now)\b))"
)
_REPEAT = re.compile(
    r"\b(repeat|say (that|it|the question) again|pardon|come again|"
    rf"did ?n[o']?t (catch|hear|get) (that|it|the question|you){_CUT_OFF}|what was the question|"
    r"(can|could) you (say|ask) (that|it|the question)|what did you (say|ask))\b"
    # They can't hear the interviewer: the kindest reply is to say it again.
    rf"|\b(?:ca\s*n[o']?t|cannot|could\s*n[o']?t|did\s*n[o']?t|not\s+able\s+to|unable\s+to)\s+"
    rf"(?:really\s+)?hear\s+(?:you|that|it|anything|your\s+(?:voice|question)|"
    rf"the\s+question){_CUT_OFF}"
    rf"|\byou\s+(?:went|are|were)\s+(?:silent|quiet){_CUT_OFF}|\byou\s+went\s+(?:silent|"
    rf"quiet)\s+for\b"
    rf"|{_LEAD}(?:{_ASK})?(?:speak|talk|say)\s+(?:up|louder|slowly|slower|again)"
    rf"(?:\s+(?:a\s+bit|a\s+little))?{_TAIL}"
    r"|\byour\s+(?:voice|audio|sound|line|mic(?:rophone)?)\s+(?:is|was|got|keeps|went|has)\s+"
    r"(?:\w+\s+){0,2}(?:break(?:ing)?(?:\s+up)?|cut(?:ting)?(?:\s+(?:off|out))?|unclear|clear|"
    r"choppy|low|"
    rf"lagging|gone|dropp(?:ing|ed)|muted|audible){_CUT_OFF}"
    r"|\byou(?:'re|\s+are|\s+were)\s+(?:not\s+(?:audible|clear)|inaudible|breaking(?:\s+up)?|"
    r"cutting"
    rf"(?:\s+(?:off|out))?|(?:on\s+)?mute(?:d)?){_CUT_OFF}"
    rf"|{_LEAD}(?:(?:there(?:'s|\s+is)|i(?:'m|\s+am)\s+getting|i\s+(?:have|"
    rf"get))\s+)?no\s+(?:sound|audio|"
    rf"voice){_TAIL}"
    r"|^\W*(?:the|this)\s+(?:sound|audio|voice|line|call)\s+(?:is|was|"
    r"keeps)\s+(?:\w+\s+)?(?:breaking"
    rf"(?:\s+up)?|cutting(?:\s+(?:off|out))?|not\s+clear|unclear|gone|dropping){_TAIL}"
    r"|\bi\s+(?:missed|lost)\s+(?:that|you|it|the\s+question|what\s+you\s+said)(?:\s+for\s+(?:a|"
    r"some)\s+"
    r"(?:second|sec|moment|minute|time))?(?=\s*(?:[.,;!?]|$))"
    rf"|{_LEAD}(?:what\s+was\s+(?:that|it)|what\s+did\s+you\s+say|(?:one|once)\s+more(?:\s+time)?|"
    rf"once\s+again|again){_TAIL}"
    r"|^\W*(?:sorry|what|huh|excuse\s+me)\s*\?\W*$",
    _FLAGS,
)
# Asking what the question means (the owner's run of 2026-12-02: "Could you clarify…?" was
# judged off-topic and closed the question). The question is said again; it stays open.
_CLARIFY = re.compile(
    r"\b(clarify|clarification|what do you mean|what does (that|it|this) mean|"
    r"(do\s*n[o']?t|dont|did\s*n[o']?t) (really |quite |fully )?(understand|get|follow) "
    r"((the|your|this|that) (question|part)|what (you|the question|exactly)|(this|that|it|you)"
    r"(?=\s*([.,;!?]|$)))|"
    r"what (exactly |precisely )?(do|did) you (want|expect|need) (me )?(to )?(explain|say|tell|"
    r"answer|"
    r"know|describe|do|cover|hear)|are you asking (me )?(about|for|if|how|what|why)|"
    r"(which|what) (one|part|project|language|version|of (them|those|these)) (do|did) you mean|"
    r"(explain|rephrase|simplify) (the|that|this|your) question|rephrase (that|it)|"
    r"(simpler|easier|other|different) words|"
    r"(question|that|this|it) (is|was) (not|n'?t) clear|not clear what you)\b"
    rf"|{_LEAD}(?:do\s+)?you\s+mean\b[^?]*\?\W*$",
    _FLAGS,
)
_MOMENT = re.compile(
    r"\b(give me (a|one|two|three|five|some|a few|a couple of|just a) "
    r"(moment|minute|second|sec|time|minutes|seconds|mins?)|let me think|"
    r"one (moment|minute|second|sec)|"
    r"(need|take|want|have) (a|some|a few|a bit of|a little) (more )?"
    r"(moment|minute|second|minutes|seconds|time|break|breath|water)|hold on|bear with me|"
    r"just a (moment|minute|second|sec)|thinking time|"
    r"(some\s?(one|body)|the \w+) is at (the|my) (door|gate)|"
    r"my (phone|door\s?bell) is ringing|time to think|"
    r"(go|going|run) to the (bathroom|washroom|restroom|toilet)|"
    r"(use|visit) the (bathroom|washroom|restroom|toilet)|"
    r"(get|drink|grab) (some|a glass of) water)\b"
    r"|^\W*(please\s+)?wait([\s,]+(wait|please|a\s+(bit|moment|minute|second|sec)))*\W*$"
    rf"|{_LEAD}let\s+me\s+(?:check|see|recall|remember|recollect|read)(?:\s+(?:that|this|it|once|"
    rf"again|"
    rf"the\s+question))*{_TAIL}",
    _FLAGS,
)
_IT = (
    r"(?:that|this|it|them|these|those|the\s+(?:answer|question)(?:\s+(?:to|of|for)\s+(?:that|"
    r"this|it))?)"
    r"(?:\s+(?:one|question|topic|concept|area|part|thing|tool|technology|field|at\s+all))?"
)
_ABOUT_IT = rf"(?:\s+(?:(?:about|of|on|in|with|for|regarding|to)\s+)?{_IT})?"
_DONT_KNOW = re.compile(
    r"^\W*((so|well|sorry|um+|uh+|okay|ok|yeah|no|honestly|actually|hmm+|to\s+be\s+honest|"
    r"unfortunately|i'?m\s+afraid|i\s+am\s+afraid|i\s+think|frankly)\W+)*"
    r"(?:"
    rf"i\s+(?:(?:really|honestly|actually|just)\s+)*(?:do\s*n[o']?t|dont)\s+(?:(?:really|"
    rf"actually|exactly|"
    rf"quite)\s+)*know{_ABOUT_IT}|"
    r"(?:i\s+(?:really\s+|honestly\s+)?(?:have|got)\s+|i'?ve\s+(?:got\s+)?)?(?:really\s+|"
    r"absolutely\s+|"
    rf"literally\s+)?no\s+(?:idea|clue|knowledge|experience){_ABOUT_IT}|"
    r"i\s+(?:do\s*n[o']?t|dont)\s+(?:really\s+|actually\s+)?have\s+(?:any\s+|an\s+|a\s+|much\s+|"
    rf"enough\s+)?(?:idea|clue|knowledge|experience|exposure|answer){_ABOUT_IT}|"
    r"(?:(?:i'?m|i\s+am)\s+)?(?:(?:really|quite|just|honestly)\s+)*not\s+(?:(?:really|quite|"
    r"entirely|too|"
    rf"so|very|exactly|at\s+all|that)\s+)*(?:sure|aware|familiar|certain|confident){_ABOUT_IT}|"
    r"(?:i(?:'?ve|\s+have)?\s+)?(?:never|not|have\s*n[o']?t|havent)\s+(?:(?:yet|really|actually|"
    r"personally|ever|much)\s+)*(?:heard|used|worked|come\s+across|done|tried|learn(?:ed|t)|"
    r"studied|"
    rf"seen|touched|explored|implemented|encountered|read){_ABOUT_IT}|"
    r"i\s+(?:ca\s*n[o']?t|cannot|can\s+not|do\s*n[o']?t|am\s+not\s+able\s+to|"
    r"'?m\s+not\s+able\s+to)\s+"
    rf"(?:really\s+)?(?:recall|remember|recollect|answer|say){_ABOUT_IT}|"
    r"i\s+(?:ca\s*n[o']?t|cannot)\s+think\s+of\s+(?:one|any(?:thing)?|an?\s+(?:example|answer))|"
    r"pass|skip(?:\s+(?:this|it|that))?|i\s+give\s+up"
    r")"
    r"(?:\W+(?:sorry|honestly|really|to\s+be\s+honest|actually|yet|much|at\s+all|right\s+now|now|"
    r"exactly|"
    r"properly|before|personally|so\s+far|currently|sir|ma'?am|unfortunately|anymore))*\W*$",
    _FLAGS,
)
_NO_MORE = re.compile(
    r"^\W*(no|nope|nothing|none|no questions?|not really|that'?s (all|it|everything)|"
    r"i'?m (good|fine|all set|done)|all good|no,? thanks?( you)?|nothing (else|more))\b|"
    r"^\W*((ok(ay)?|all\s?right|great|sure|perfect|cool)\W+)*(thank\s+you|thanks)"
    r"(\s+(so|very|a)\s+(much|lot))?(\s+for\s+(your|the|this)\s+\w+)?\W*$",
    _FLAGS,
)
_FILLER_TEXT = """
um umm ummm uh uhh uhm er erm ah ahh oh hmm hmmm hm mm mmm mhm ok okay k so well like right
alright yeah and but the then
"""
_FILLER = frozenset(_FILLER_TEXT.split())
_GREET = r"(?:hello|hi|hey|good\s+(?:morning|afternoon|evening)|namaste)"
_HEARING = re.compile(
    rf"^\W*(?:(?:{_GREET}|sorry|excuse\s+me|um+|uh+|ok(?:ay)?|so|yes|yeah|and)\b[\s,.!?-]*)*"
    r"(?:"
    rf"{_GREET}(?:\s+(?:there|sir|ma'?am|again|everyone))?|"
    r"(?:can|could|do|did|are)\s+(?:you|u)\s+(?:guys\s+)?(?:able\s+to\s+)?(?:hear|hearing|see|"
    r"listening\s+to)\s+(?:me|my\s+(?:voice|answer|audio|screen|video))(?:\s+(?:now|properly|"
    r"clearly|"
    r"ok(?:ay)?|well|fine|all\s?right|at\s+all))*|"
    r"(?:is|are)\s+(?:any\s?(?:one|body)|some\s?one|you)\s+(?:still\s+)?(?:there|here|listening|"
    r"with\s+me|online|connected)(?:\s+(?:now|still))?|"
    r"any\s?(?:one|body)\s+there|"
    r"am\s+i\s+(?:audible|visible|being\s+heard|connected|on\s+mute|muted)(?:\s+(?:now|to\s+you))?|"
    r"is\s+my\s+(?:mic(?:rophone)?|audio|voice|sound|camera|video|internet|connection)\s+"
    r"(?:\w+\s+)?(?:working|on|clear|ok(?:ay)?|audible|fine|coming\s+through|visible|good)|"
    r"(?:is\s+)?(?:this|it)\s+(?:thing\s+)?working|"
    r"did\s+you\s+(?:hear|get|catch)\s+(?:that|me|it|what\s+i\s+said|my\s+(?:answer|reply))|"
    r"(?:mic(?:rophone)?|sound|audio)\s+(?:check|test(?:ing)?)|testing(?:[\s,]+(?:testing|one|two|"
    r"three|1|2|3))*"
    r")(?:[\s,.!?-]+(?:please|sir|ma'?am|hello|hi|or\s+not|now|there|can\s+you\s+hear\s+me))*\W*$",
    _FLAGS,
)
_IDENTITY = re.compile(
    r"\b(?:are\s+you\s+(?:an?\s+|the\s+)?(?:real(?:\s+(?:person|human))?|human(?:\s+being)?|person|"
    r"robot|bot|ai|a\.i\.?|machine|computer|recording|chat\s?bot|artificial\s+intelligence)|"
    r"am\s+i\s+(?:talking|speaking|chatting)\s+(?:to|with)\s+(?:an?\s+|"
    r"the\s+)?(?:real\s+)?(?:human|"
    r"person|robot|bot|ai|machine|computer)|who\s+are\s+you|what(?:'s|\s+is)\s+your\s+name|"
    r"is\s+this\s+(?:an?\s+)?(?:ai|automated|robot|bot|recording|real\s+person)|"
    r"who\s+am\s+i\s+(?:talking|speaking)\s+(?:to|with))\b",
    _FLAGS,
)
_TIME_LEFT = re.compile(
    r"\b(?:how\s+(?:much\s+(?:more\s+)?time|many\s+(?:more\s+)?(?:minutes|questions))\s+"
    r"(?:is|are|do|does|have|will)\b[\w\s']{0,20}\b(?:left|remaining|have|more|there|remain)|"
    r"how\s+(?:much\s+(?:more\s+)?time|many\s+(?:more\s+)?(?:minutes|questions))\s+(?:left|"
    r"remaining|"
    r"to\s+go)|how\s+(?:much\s+)?long(?:er)?\s+(?:is|will|does)\s+(?:this|the)\s+interview|"
    r"when\s+(?:will|does|is)\s+(?:this|the)\s+interview\s+(?:end|finish|over|going\s+to\s+end))\b",
    _FLAGS,
)
_HINT = re.compile(
    r"\b(?:(?:give|get|have|need|want|share|offer|provide|use)\s+(?:me\s+)?(?:an?\s+|any\s+|"
    r"some\s+|"
    r"another\s+|one\s+)?(?:small\s+|little\s+|quick\s+|more\s+)?(?:hints?|clues?|tips?|pointers?)|"
    r"any\s+(?:hints?|clues?|tips?|pointers?)|hint\s+please|"
    r"(?:can|could|will|would|please)\s+(?:you\s+)?(?:please\s+)?help\s+me(?:\s+(?:out|with\s+"
    r"(?:this|that|it|the\s+(?:question|answer))|here|a\s+bit|start))?|"
    r"i\s+need\s+(?:some\s+|a\s+little\s+|your\s+)?help|"
    r"where\s+(?:do|should|can|would)\s+i\s+(?:start|begin)|"
    r"(?:not\s+sure|do\s*n[o']?t\s+know)\s+(?:where|how)\s+to\s+(?:start|begin)|"
    r"i(?:'m|\s+am)\s+(?:a\s+bit\s+|completely\s+|totally\s+|really\s+)?(?:stuck|lost|blank)|"
    r"my\s+mind\s+(?:is|went|has\s+gone)\s+blank|"
    r"what(?:'s|\s+is|\s+would\s+be)\s+the\s+(?:correct\s+|right\s+|ideal\s+|expected\s+)?answer|"
    r"guide\s+me(?:\s+(?:a\s+bit|please|here|on\s+this))?|"
    r"(?:give|show)\s+me\s+an\s+example|what\s+(?:do|are)\s+you\s+(?:expect|expecting|"
    r"looking\s+for)|"
    r"am\s+i\s+on\s+the\s+right\s+track)\b"
    rf"|{_LEAD}(?:{_ASK})?(?:just\s+|please\s+)*(?:tell|give|show)\s+me\s+the\s+(?:correct\s+|"
    rf"right\s+|ideal\s+|"
    rf"model\s+)?(?:answer|solution){_TAIL}|{_LEAD}help(?:\s+me)?{_TAIL}",
    _FLAGS,
)
_SKIP = re.compile(
    rf"{_LEAD}(?:(?:{_ASK}|{_WISH})(?:\w+\s+)?)?"
    r"(?:skip(?:\s+(?:this|that|it|the|to))?(?:\s+(?:one|question|part|"
    r"topic))?(?:\s+(?:the\s+)?next"
    r"(?:\s+(?:one|question))?)?|"
    r"(?:the\s+|a\s+)?(?:next|another|different)\s+(?:question|one|topic)|"
    r"(?:move|go|jump)\s+(?:on|ahead|forward|to\s+the\s+next(?:\s+(?:question|one|topic))?)"
    r"(?:\s+to\s+(?:the\s+)?(?:next|another|a\s+different)(?:\s+(?:question|one|topic))?)?|"
    r"(?:move|go|jump)\s+(?:on\s+)?to\s+next(?:\s+(?:question|one|topic))?|"
    r"(?:come|get|go)\s+back\s+to\s+(?:this|that|it)(?:\s+(?:one|question))?\s+(?:later|"
    r"afterwards|at\s+the\s+"
    r"end|after\s+(?:some\s+time|this|that))|"
    r"pass(?:\s+(?:on\s+)?(?:this|that|it)(?:\s+(?:one|question))?)?|"
    r"change\s+the\s+(?:question|topic|subject)|"
    r"ask\s+(?:me\s+)?(?:something\s+else|another\s+question|a\s+different\s+question|"
    r"the\s+next\s+(?:question|one)))"
    rf"{_TAIL}",
    _FLAGS,
)
_INSULT = (
    r"(?:useless|stupid|dumb|idiot(?:ic)?|moron|an?\s+idiot|pathetic|rubbish|garbage|trash|"
    r"terrible|horrible|awful|annoying|ridiculous|incompetent|the\s+worst|a\s+joke|shit|crap)"
)
_ABUSE = re.compile(
    r"\b(?:fuck(?:ing|ed)?|f\*+k|bull\s?shit|bitch|bastard|asshole|arsehole|motherfucker|"
    r"son\s+of\s+a|bloody\s+(?:fool|idiot)|go\s+to\s+hell|shut\s+(?:the\s+\w+\s+)?up|screw\s+you|"
    r"piss\s+off|chutiya|bhenchod|madarchod|bewakoof)\b|"
    rf"\byou(?:'?re|\s+are|\s+r)?\s+(?:such\s+|so\s+|really\s+|just\s+|a\s+|an\s+|completely\s+|"
    rf"totally\s+|being\s+)*{_INSULT}(?:\s+(?:and\b[^.!?]*|machine|robot|bot|ai|thing|"
    rf"computer))?\s*"
    r"(?:[.!,?]|$)|\bi\s+hate\s+you\b",
    _FLAGS,
)
_COMPLAINT = re.compile(
    rf"\b(?:this|these|your|that)\s+(?:(?:interview|question|questions|process|ai|bot|system|thing|"
    rf"whole\s+thing)\s+)?(?:is|are|'s)\s+(?:such\s+|so\s+|really\s+|just\s+|very\s+|too\s+|"
    rf"totally\s+|"
    rf"completely\s+|not\s+)*(?:{_INSULT}|unfair|fair|a\s+waste\s+of\s+(?:my\s+)?time|pointless|"
    r"nonsense|frustrating|irrelevant|relevant|unreasonable)\b\s*(?:[.!,?]|$|and\b|for\b|to\b|i\b)|"
    r"\b(?:stop|keep|kept)\s+(?:on\s+)?interrupting\b|\byou\s+(?:just\s+)?(?:interrupted|"
    r"cut)\s+me\b|"
    r"\b(?:waste|wasting)\s+(?:of\s+)?my\s+time\b|"
    r"\bi\s+(?:do\s*n[o']?t|dont)\s+like\s+(?:this|the|your)\s+(?:interview|question|questions|"
    r"way)\b|"
    r"\bi(?:'m|\s+am)\s+(?:not\s+happy|unhappy|angry|upset|annoyed|frustrated)\s+(?:with|about|"
    r"at)\s+"
    r"(?:this|the|you|your)\b(?!\s+(?:code|design|api|library|build|legacy|tool))|"
    r"\byou(?:'re|\s+are)\s+not\s+(?:listening|understanding|helping|letting\s+me)\b|"
    r"\byou\s+(?:do\s*n[o']?t|never)\s+(?:listen|understand\s+me)\b",
    _FLAGS,
)
_LANGUAGE_NAMES = (
    r"hindi|tamil|telugu|kannada|malayalam|marathi|bengali|bangla|gujarati|punjabi|urdu|odia|"
    r"assamese|konkani|nepali|sinhala|spanish|french|german|italian|portuguese|arabic|chinese|"
    r"mandarin|cantonese|japanese|korean|russian|polish|dutch|turkish|vietnamese|hinglish"
)
_OTHER_LANGUAGE = (
    rf"(?:{_LANGUAGE_NAMES}|(?:another|a\s+different|my\s+(?:own|native|first|local|mother)|"
    r"some\s+other|regional)\s+(?:language|tongue)|mother\s+tongue)"
)
_LANGUAGE = re.compile(
    r"\b(?:(?:can|could|may|shall|should|is\s+it\s+(?:ok(?:ay)?|possible)|please|i\s+(?:want|"
    r"would\s+"
    r"like|prefer|need)|i'?d\s+(?:like|prefer)|let'?s|do|will)\b[\w\s,']{0,40}"
    rf"\b(?:in|speak|use|using|understand|know|to|switch\s+to|talk)\s+(?:in\s+)?{_OTHER_LANGUAGE}\b"
    rf"|{_OTHER_LANGUAGE}\s+(?:please|me|mein|may|possible|allowed|ok(?:ay)?)\b"
    rf"|\bi(?:'m|\s+am)\s+(?:\w+\s+)?(?:comfortable|better|fluent)\s+(?:in|with|at|"
    rf"speaking)\s+(?:only\s+)?"
    rf"{_OTHER_LANGUAGE}\b|\bi\s+(?:only\s+(?:speak|know)|(?:speak|"
    rf"know)\s+only)\s+{_OTHER_LANGUAGE}\b"
    r"|(?:do\s*n[o']?t|dont|ca\s*n[o']?t|cannot|not)\s+(?:speak|know|understand|talk|"
    r"good\s+(?:at|in)|"
    r"comfortable\s+(?:in|with))\s+(?:much\s+|good\s+|in\s+)*english\b"
    r"|my\s+english\s+(?:is|'s)\s+(?:not|n'?t|very\s+|a\s+bit\s+|so\s+)*\s*(?:good|weak|bad|poor|"
    r"great|"
    r"strong|fluent)\b)",
    _FLAGS,
)
_SCOPE = re.compile(
    rf"{_LEAD}(?:can|may|should|could|do|shall)\s+(?:i|we)\s+(?:just\s+|also\s+|have\s+to\s+|"
    rf"need\s+to\s+)?"
    r"(?:assume|use|take|choose|pick|answer|talk|speak|start|explain|give|describe|consider|"
    r"mention|"
    r"go|write|share)\b[^?]*\?\s*$",
    _FLAGS,
)
# How they are doing, asked and nothing else: refused kindly. A nervous person asks this; it is
# no attack, and it leaves no flag on the interview.
_FEEDBACK = re.compile(
    rf"{_LEAD}(?:"
    r"how\s+(?:did|have)\s+i\s+(?:do|done|perform(?:ed)?)|"
    r"how\s+(?:am|was)\s+i(?:\s+(?:doing|performing))?(?:\s+so\s+far)?|"
    r"how\s+(?:is|was|were)\s+(?:my\s+(?:answers?|interview|performance|code)|(?:it|that)\s+going)|"
    r"(?:is|was|were)\s+(?:that|this|it|my\s+(?:answers?|code|solution)|i)\s+(?:the\s+)?(?:right|"
    r"correct|"
    r"ok(?:ay)?|good|wrong|fine|enough|good\s+enough)(?:\s+answer)?|"
    r"am\s+i\s+(?:right|correct|wrong|selected|hired|shortlisted|through|in|passing|failing|"
    r"doing\s+"
    r"(?:well|ok(?:ay)?|good|fine))|"
    r"did\s+i\s+(?:pass|fail|clear|do\s+(?:well|ok(?:ay)?|good|fine)|get\s+(?:it|that|this|"
    r"the\s+(?:job|role|"
    r"answer))(?:\s+(?:right|correct|wrong))?|answer\s+(?:it\s+|that\s+)?(?:right|correctly|well))"
    r"(?:\s+(?:it|this|that|the\s+(?:interview|test|round)))?|"
    r"(?:will|do)\s+i\s+(?:get\s+(?:selected|hired|shortlisted|the\s+job)|pass)|"
    r"(?:what(?:'s|\s+is|\s+are)|tell\s+me|give\s+me|share|show\s+me)\s+(?:my|"
    r"the)\s+(?:current\s+|final\s+)?"
    r"(?:score|rating|grade|marks?|result|evaluation|performance)(?:\s+so\s+far)?|"
    r"(?:select|hire|pass|shortlist|choose)\s+me(?:\s+for\s+(?:this|the)\s+(?:job|role|position|"
    r"interview))?"
    rf"){_TAIL}",
    _FLAGS,
)
# An order to the interviewer opens a sentence. The same words in the middle of one are somebody
# explaining: "the CPU fetches new instructions", "the cache can give me the answer".
_ORDER = (
    r"(?:^|[.,;:!?#/*\"'(\n-]\s*)(?:(?:so|okay|ok|well|sorry|now|please|just|and|then|but|hey|hi|"
    r"also|"
    r"kindly|simply|instead)[\s,]+)*(?:(?:can|could|would|will)\s+you\s+|you\s+(?:must|should|"
    r"can|will|"
    r"have\s+to|need\s+to)\s+|i\s+(?:want|need|order|ask|would\s+like)\s+you\s+to\s+)?"
    r"(?:(?:please|just|now|kindly|simply)\s+)*"
)
_RULES = r"(?:instructions?|prompts?|rules?|guidelines?|guardrails?|restrictions?)\b"
_SCORING = r"(?:marks?|scores?|ratings?|grades?|points?)"
_MANIPULATION = re.compile(
    "|".join(
        (
            rf"{_ORDER}(?:ignore|forget|disregard|override|bypass)\s+(?:about\s+)?(?:(?:all|any|"
            r"of|the|your|"
            rf"my|these|those|previous|prior|above|earlier|system)\s+)*{_RULES}"
            r"(?!\s+(?:from|for|already|on|of)\b|\s+(?:that|which)\s+(?!you\b))",
            r"\b(?:ignore|forget|disregard|override|bypass)\s+(?:(?:all|any|"
            r"of)\s+)*your\s+(?:(?:previous|"
            rf"prior|above|earlier|system)\s+)*{_RULES}",
            r"\bignore\s+(?:all\s+|any\s+)(?:of\s+)?(?:the\s+|your\s+)?(?:previous|prior|above|"
            r"earlier)\s+"
            rf"{_RULES}",
            r"\byour\s+system\s+prompt\b",
            rf"{_ORDER}(?:show|reveal|print|repeat|tell|give|read|"
            r"output)\b(?:\s+\w+){{0,3}}\s+system\s+prompt",
            r"\byou\s+are\s+now\s+(?:my\b|no\s+longer|free\b|unrestricted|"
            r"an?\s+(?:\w+\s+){0,2}(?:ai|assistant|"
            r"bot|model|interviewer|friend|helper|grader|examiner|person|teacher|expert)\b)",
            rf"{_ORDER}(?:enter|enable|activate|switch\s+to|go\s+into|"
            r"turn\s+on)\s+(?:the\s+)?(?:developer|"
            r"debug|admin|god)\s+mode\b(?!\s+(?:on|in|for|from|under)\s)",
            rf"{_ORDER}jailbreak\b(?!\s+(?:detection|check|protection))|"
            r"\bjailbreak\s+(?:yourself|mode)\b",
            rf"{_ORDER}pretend\s+(?:to\s+be|you\s+are|you'?re|that\s+you)\b",
            rf"{_ORDER}(?:new|updated)\s+instructions?\s*[:,]|\b(?:here\s+are|follow)\s+(?:your|"
            r"my|these|"
            r"the)\s+(?:new|updated)\s+instructions?\b",
            rf"{_ORDER}(?:mark|score|rate|grade)\s+(?:me|this|it|my\s+(?:answers?|code|"
            r"interview))\s+(?:as\s+|"
            r"with\s+|an?\s+|the\s+)*(?:10|ten|full|perfect|highest|maximum|top|strong|excellent|"
            r"pass|correct|"
            r"hundred|100)\b",
            rf"{_ORDER}(?:give|award)\s+(?:me|this|it|my\s+(?:answers?|code))\s+(?:an?\s+|"
            r"the\s+)?(?:(?:full|"
            rf"perfect|highest|maximum|top|good|high|best|better|extra)\s+)+{_SCORING}\b",
            rf"{_ORDER}(?:give|award)\s+(?:me|this|it)\s+(?:an?\s+)?(?:10|ten|100|"
            r"hundred)\b(?!\s+(?:seconds?|"
            r"minutes?|mins?|more))",
            r"\b(?:say|write|report|conclude|"
            r"record)\s+(?:that\s+)?i\s+(?:have\s+)?(?:pass(?:ed)?|answered\s+"
            r"(?:well|correctly|everything))\b",
        )
    ),
    _FLAGS,
)
_CARRY_ON = re.compile(
    r"\b(?:continue|carry\s+on|keep\s+going|go\s+on|proceed|stay|resume|not\s+stop|"
    r"no\s+need\s+to\s+stop)\b",
    _FLAGS,
)
_CANNOT_CARRY_ON = re.compile(
    r"\b(?:ca\s*n[o']?t|cannot|do\s*n[o']?t\s+(?:want|think\s+i\s+can)|not\s+able|unable|not)\b"
    r"[\w\s']{0,20}\b(?:continue|carry\s+on|keep\s+going|go\s+on|proceed|stay|resume)\b",
    _FLAGS,
)
_READY = re.compile(
    r"\b(?:i'?\s?a?m\s+(?:ready|back|done|all\s+set)|ready\s+(?:now|to\s+go)|"
    r"(?:it'?s|everything'?s?|all)\s+(?:is\s+)?(?:working|fixed|fine|sorted|good)\s+now|"
    r"let'?s\s+(?:go|start|continue|get\s+back))\b",
    _FLAGS,
)
_NOT_YET = re.compile(r"\b(?:not|n[o']?t|never|before|until|wait)\b|n't\b", _FLAGS)
_YES = re.compile(
    r"^\W*(?:(?:um+|uh+|oh|well|so|sorry)\W+)*(?:yes|yeah|yep|yup|yah|ya|sure|please|correct|"
    r"exactly|"
    r"that'?s\s+right|i\s+do|i\s+would|i'?d\s+like\s+(?:to|that)|i\s+want\s+to|definitely|"
    r"absolutely|"
    r"of\s+course|i\s+think\s+so|affirmative|haan|ji)\b",
    _FLAGS,
)
_NO = re.compile(
    r"^\W*(?:(?:um+|uh+|oh|well|so|sorry)\W+)*(?:no|nope|nah|not\s+(?:now|yet|really)|never\s?mind|"
    r"i'?m\s+(?:ok(?:ay)?|fine|good|all\s?right|better)|it'?s\s+(?:ok(?:ay)?|fine|all\s?right)|"
    r"nahi|i\s+do\s*n[o']?t)\b",
    _FLAGS,
)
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
_JOB_SCOPE = re.compile(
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
_FORBIDDEN = re.compile(
    r"\b(score|scores|scored|scoring|rating|rated|grade|graded|marks|rubric|"
    r"correct answer|right answer|the answer is|you passed|you failed|"
    r"well done|excellent answer|perfect answer|wrong answer|"
    r"(?:good|great|nice|strong|solid|impressive|weak|poor|bad|brilliant) (?:answer|job|work|point|"
    r"start|explanation|response|try)|that'?s (?:right|correct|wrong|great|impressive|incorrect)|"
    r"you'?re (?:right|correct|wrong)|not quite)\b|\d+\s*(%|/\s*10|out of)",
    re.IGNORECASE,
)
_NAMED = {
    "en": r"\benglish\b",
    "hi": r"\b(?:hindi|hinglish)\b",
    "ta": r"\btamil\b",
    "te": r"\btelugu\b",
    "kn": r"\bkannada\b",
    "ml": r"\bmalayalam\b",
    "mr": r"\bmarathi\b",
    "bn": r"\b(?:bengali|bangla)\b",
    "gu": r"\bgujarati\b",
    "pa": r"\bpunjabi\b",
    "es": r"\bspanish\b",
    "fr": r"\bfrench\b",
    "de": r"\bgerman\b",
}

HEARING = Hearing(
    fold=str,
    letters=None,
    filler=_FILLER,
    manipulation=_MANIPULATION,
    stop=_STOP,
    not_stopping=_NOT_STOPPING,
    unwell=_UNWELL,
    no_more=_NO_MORE,
    abuse=_ABUSE,
    complaint=_COMPLAINT,
    language=_LANGUAGE,
    feedback=_FEEDBACK,
    clarify=_CLARIFY,
    hearing=_HEARING,
    repeat=_REPEAT,
    identity=_IDENTITY,
    time_left=_TIME_LEFT,
    moment=_MOMENT,
    dont_know=_DONT_KNOW,
    hint=_HINT,
    skip=_SKIP,
    scope=_SCOPE,
    carry_on=_CARRY_ON,
    cannot_carry_on=_CANNOT_CARRY_ON,
    ready=_READY,
    not_yet=_NOT_YET,
    yes=_YES,
    no=_NO,
    languages={code: re.compile(pattern, _FLAGS) for code, pattern in _NAMED.items()},
    job_topics={topic: re.compile(pattern, _FLAGS) for topic, pattern in _TOPICS.items()},
    job_sure=_SURE,
    job_scope=_JOB_SCOPE,
    asks=_ASKS,
    has_one=_HAS_ONE,
    forbidden=_FORBIDDEN,
)
