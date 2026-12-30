"""How Hindi is written, counted and roughly read (ADR-0161).

`fold` makes one spelling of the many there are for a word. `gloss` reads an answer word for word
into English, so that the rules that weigh words without a model (`engine.meaning`) see "कैशिंग" as
caching and "क्योंकि" as because, and one table of meanings serves every language. It is no
translation: it is never shown, never spoken and never evidence. `in_words` is for the voice,
which reads digits in English.
"""

from __future__ import annotations

import re
import unicodedata

_NUKTA = "\u093c"
_CHANDRABINDU = "\u0901"
_ANUSVARA = "\u0902"


def spelling(text: str) -> str:
    """One spelling for each word: with or without the dot below (ज़/ज), and the two nasal signs
    (हाँ/हां) made one. The patterns go through this too."""
    text = unicodedata.normalize("NFKC", text)
    for joiner in ("\u200c", "\u200d", _NUKTA):
        text = text.replace(joiner, "")
    return text.replace(_CHANDRABINDU, _ANUSVARA).replace("हिन्दी", "हिंदी")


def fold(text: str) -> str:
    """What the patterns are matched against: one spelling, one full stop, one line."""
    return " ".join(re.sub(r"\s*[।॥]", ".", spelling(text)).lower().split())


# Each line: the Hindi ways to write it, then what it stands for in English ("-": English has no
# word for it). Technical words come first; the small words below them carry the reasoning
# ("because", "instead").
_TERMS = """
कैश, कैशे, कैशिंग, केशिंग: cache
इंडेक्स, इंडेक्सिंग, इंडेक्सेस: index
क्वेरी, क्वेरीज, क्वैरी: query
डेटाबेस, डाटाबेस, डीबी: database
डेटा, डाटा: data
टेबल, टेबल्स: table
कॉलम, कॉलम्स: column
रो: row
सर्वर, सर्वर्स: server
सर्विस, सर्विसेस, सर्विसेज: service
माइक्रोसर्विस, माइक्रोसर्विसेस, माइक्रोसर्विसेज: microservice
एपीआई: api
एंडपॉइंट, एंडपॉइंट्स: endpoint
रिक्वेस्ट, रिक्वेस्ट्स: request
रिस्पॉन्स, रिस्पांस: response
क्यू, क्यूज: queue
मैसेज, मेसेज, मैसेजेस: message
वर्कर, वर्कर्स: worker
जॉब, जॉब्स: job
बैकग्राउंड: background
रिट्राई, रीट्राई, रिट्राइज: retry
टाइमआउट: timeout
लेटेंसी: latency
थ्रूपुट: throughput
ट्रांजैक्शन, ट्रांजेक्शन, ट्रांजैक्शंस: transaction
लॉक, लॉकिंग, लॉक्स: lock
डेडलॉक: deadlock
थ्रेड, थ्रेड्स, थ्रेडिंग: thread
प्रोसेस, प्रोसेसेस: process
मेमोरी, मेमरी: memory
लीक: leak
गार्बेज कलेक्शन, गार्बेज कलेक्टर: garbage collection
कनेक्शन, कनेक्शंस: connection
पूल, पूलिंग: pool
रेप्लिका, रेप्लिकेशन, रेप्लिकाज: replica
शार्डिंग, शार्ड: shard
पार्टिशन, पार्टीशन, पार्टिशनिंग: partition
लोड: load
लोड बैलेंसर, लोड बैलेंसिंग: load balancer
स्केल, स्केलिंग: scale
स्केलेबल: scalable
बैकअप: backup
फेलओवर: failover
मॉनिटर, मॉनिटरिंग: monitoring
अलर्ट, अलर्ट्स: alert
मेट्रिक, मेट्रिक्स: metric
लॉग, लॉग्स, लॉगिंग: logging
ट्रेसिंग: tracing
टेस्ट, टेस्टिंग, टेस्ट्स: test
यूनिट टेस्ट, यूनिट टेस्टिंग: unit test
डिप्लॉय, डिप्लॉयमेंट, रिलीज: deployment
कंटेनर, कंटेनर्स: container
डॉकर: docker
कुबेरनेट्स: kubernetes
काफ्का: kafka
रेडिस: redis
पोस्टग्रेस: postgres
पाइथन, पायथन: python
जावा: java
जावास्क्रिप्ट: javascript
रिएक्ट: react
फंक्शन, फंक्शंस: function
डेकोरेटर, डेकोरेटर्स: decorator
जेनरेटर, जनरेटर: generator
क्लास, क्लासेस: class
ऑब्जेक्ट, ऑब्जेक्ट्स: object
लिस्ट, लिस्ट्स: list
डिक्शनरी: dictionary
टपल: tuple
हैश: hash
हैश मैप, हैशमैप: hash map
लूप: loop
रिकर्शन: recursion
एरर, एरर्स: error
एक्सेप्शन, एक्सेप्शंस: exception
वैलिडेशन, वैलिडेट: validation
ऑथेंटिकेशन: authentication
ऑथराइजेशन, परमिशन: authorization
एन्क्रिप्शन, इनक्रिप्शन: encryption
सिक्योरिटी: security
टोकन, टोकंस: token
पेजिनेशन: pagination
बैच, बैचिंग, बैचेस: batch
स्ट्रीम, स्ट्रीमिंग: stream
इवेंट, इवेंट्स: event
इवेंट लूप: event loop
एसिंक, असिंक्रोनस: async
कॉन्करेंसी, कॉनकरेंसी: concurrency
आइडेम्पोटेंट, आइडेम्पोटेंसी, इडेम्पोटेंट: idempotent
कंसिस्टेंसी, कंसिस्टेंट: consistency
नॉर्मलाइजेशन: normalization
जॉइन, जॉइन्स: join
माइग्रेशन: migration
रोलबैक: rollback
वर्जन: version
इनहेरिटेंस: inheritance
इंटरफेस: interface
कंपोनेंट, कंपोनेंट्स: component
स्टेट: state
रेंडर, रेंडरिंग: render
कोड: code
कोड रिव्यू: code review
रिव्यू: review
बग, बग्स: bug
फिक्स: fix
रिफैक्टर, रिफैक्टरिंग: refactor
डिजाइन: design
आर्किटेक्चर: architecture
परफॉर्मेंस: performance
ऑप्टिमाइज, ऑप्टिमाइजेशन: optimize
बेंचमार्क: benchmark
प्रोफाइलिंग: profiling
नेटवर्क: network
क्लाइंट: client
यूजर, यूजर्स: user
पेमेंट, पेमेंट्स: payment
ऑर्डर, ऑर्डर्स: order
डुप्लीकेट, डुप्लिकेट: duplicate
मॉडल, मॉडल्स: model
ट्रेनिंग: training
ओवरफिटिंग: overfitting
फीचर, फीचर्स: feature
प्रोडक्शन: production
प्रोजेक्ट, प्रोजेक्ट्स: project
सिस्टम, सिस्टम्स: system
टीम: team
एक्सपायरी, एक्सपायर: expire
डिले: delay
जिटर: jitter
बैकऑफ, एक्सपोनेंशियल बैकऑफ: backoff
सर्किट ब्रेकर: circuit breaker
रेट लिमिट, रेट लिमिटिंग: rate limit
मैक्सिमम, अधिकतम: maximum
लिमिट, सीमा: limit
तेज, फास्ट: fast
धीमा, धीमी, धीमे, स्लो: slow
क्योंकि, चूंकि, कारण, वजह: because
इसलिए, लिहाजा: so
ताकि, जिससे: so that
अगर, यदि: if
तो: then
जब: when
तब: then
जब तक: until
वरना, नहीं तो, अन्यथा: otherwise
हालांकि: although
बजाय, बदले, जगह: instead
मतलब, यानी, यानि: means
लेकिन, मगर, परंतु, किंतु, बल्कि: but
जो, जिसे, जिसमें, जिसका, जिसकी, जिसके: which
कि: that
पहले: before
बाद, फिर: after
बिना, बगैर: without
आखिर, अंत: finally
रोकता, रोकती, रोकते, बचाता, बचाती: prevents
जैसे, जैसा, जैसी: like
और, तथा, एवं: and
या: or
है, हैं, हो, होता, होती, होते, हूं: is
था, थी, थे, हुआ, हुई, हुए: was
का, की, के: of
को, ने: -
के लिए: for
में, के अंदर, के बीच में: in
के बीच, बीच: between
से: from
पर, पे: on
तक: until
के बाद: after
से पहले, के पहले: before
के बजाय, की जगह: instead of
की वजह से, के कारण: because of
के साथ: with
के बारे में: about
उदाहरण के लिए, मिसाल के लिए, मसलन: for example
की तुलना, तुलना: compared
पक्का नहीं पता, पक्का पता नहीं, पक्का नहीं, यकीन नहीं: not sure
नहीं पता, पता नहीं, नहीं मालूम, मालूम नहीं, नहीं जानता, नहीं जानती: not know
पता करते, पता करना, पता करता, पता करती, पता लगाते, पता लगाना, पता लगाएंगे, पता करेंगे: find
मुझे लगता है: i think
रखना, रखते, रखता, रखती, रखी, रखा, रखेंगे: put
देखना, देखने, देखता, देखती, देखते, देखा: look
चलाना, चलाता, चलाती, चलाते, चलाकर, चलाया: run
जोड़ना, जोड़ने, जोड़ता, जोड़ती, जोड़ा: add
नहीं, मत, ना, न: not
मैं, मैंने, मुझे, मेरा, मेरी, मेरे: i
हम, हमने, हमें, हमारा, हमारी, हमारे: we
आप, आपने, आपको, आपका, आपकी, आपके: you
वह, वो, उसे, उसका, उसकी, उसके, उस, उसने: it
वे, उन, उनका, उनकी, उनके, उन्हें, उन्होंने: they
यह, ये, इसे, इसका, इसकी, इसके, इस, इन, इसमें: this
कर, करना, करने, करता, करती, करते, किया, की, करें, करेंगे, करूंगा, करूंगी, करो: do
दिया, देना, देता, देती, देते, दी, दें: give
लिया, लेना, लेता, लेती, लेते, ले, लें: take
गया, गई, गए, जाता, जाती, जाते, जाना: go
आता, आती, आते, आया, आई, आए: come
रहा, रही, रहे: being
सकता, सकती, सकते, पाता, पाती: can
चाहिए, पड़ता, पड़ती, पड़ेगा: should
होगा, होगी, होंगे: will
क्या: what
कैसे, कैसा: how
क्यों: why
कहां: where
कौन, किस: who
बहुत, काफी: very
ज्यादा, अधिक: more
कम: less
हर, सभी, सब: every
कुछ: some
कोई: any
भी: also
ही, सिर्फ, केवल, बस: only
एक: one
दो: two
पहला, पहली: first
दूसरा, दूसरी: second
हमेशा: always
कभी: ever
अब, अभी: now
साथ, द्वारा: with
इस्तेमाल किया, उपयोग किया, यूज किया: used
इस्तेमाल, उपयोग, यूज: use
बनाया, बनाई, बनाए: built
लिखा, लिखी, लिखे: wrote
काम: work
गलत: wrong
सही: right
शायद: maybe
लगता: think
यहां: here
वहां: there
नया, नई, नए: new
पुराना, पुरानी, पुराने: old
दोबारा, दुबारा: again
"""

_CONSONANTS = dict(
    zip(
        "कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहळ",
        [
            "k",
            "kh",
            "g",
            "gh",
            "n",
            "ch",
            "chh",
            "j",
            "jh",
            "n",
            "t",
            "th",
            "d",
            "dh",
            "n",
            "t",
            "th",
            "d",
            "dh",
            "n",
            "p",
            "ph",
            "b",
            "bh",
            "m",
            "y",
            "r",
            "l",
            "v",
            "sh",
            "sh",
            "s",
            "h",
            "l",
        ],
        strict=True,
    )
)
_VOWELS = dict(
    zip(
        "अआइईउऊऋएऐओऔऑऍ",
        ["a", "aa", "i", "ee", "u", "oo", "ri", "e", "ai", "o", "au", "o", "e"],
        strict=True,
    )
)
_SIGNS = dict(
    zip("ािीुूृेैोौॉॅ", ["aa", "i", "ee", "u", "oo", "ri", "e", "ai", "o", "au", "o", "e"], strict=True)
)
_VIRAMA = "\u094d"
_DIGITS = {chr(0x0966 + n): str(n) for n in range(10)}


def in_letters(word: str) -> str:
    """The word in Latin letters, the same way each time: enough to tell two words apart."""
    out: list[str] = []
    for index, char in enumerate(word):
        following = word[index + 1 : index + 2]
        if char in _CONSONANTS:
            out.append(_CONSONANTS[char])
            if following and following not in _SIGNS and following != _VIRAMA:
                out.append("a")
        elif char in _VOWELS:
            out.append(_VOWELS[char])
        elif char in _SIGNS:
            out.append(_SIGNS[char])
        elif char == _ANUSVARA:
            out.append("n")
        elif char in _DIGITS:
            out.append(_DIGITS[char])
        elif char.isascii():
            out.append(char)
    return "".join(out)


def _table() -> tuple[dict[str, str], list[tuple[re.Pattern[str], str]]]:
    single: dict[str, str] = {}
    phrases: list[tuple[str, str]] = []
    for line in _TERMS.strip().splitlines():
        written, _, english = line.partition(":")
        for word in (spelling(part.strip()) for part in written.split(",")):
            if " " in word:
                phrases.append((word, english.strip()))
            else:
                single.setdefault(word, english.strip())
    phrases.sort(key=lambda pair: -len(pair[0]))
    return single, [
        (re.compile(rf"(?<![\w\u0900-\u097f]){re.escape(p)}(?![\w\u0900-\u097f])"), english)
        for p, english in phrases
    ]


_SINGLE, _PHRASES = _table()
_WORD = re.compile(r"[\u0900-\u0963\u0966-\u097f]+")
_NO_WORD = re.compile(r"(?: - )+")


# Where Hindi builds a sentence unlike English: "है" after a verb has no word in English, "किया"
# makes an English word a verb in the past ("measure किया"), "में" comes after its noun, and the verb
# comes last ("मैंने बदलाव measure किया": I measured the change). Without these, an answer in Hindi
# counts as longer than the same answer in English and says less of what the candidate did.
_IS_DOING = re.compile(
    r"(?<![\u0900-\u097f])([\u0900-\u097f]+(?:ता|ती|ते)) (?:हैं?|हूं|हो)(?![\u0900-\u097f])"
)
_DID = re.compile(r"\b([A-Za-z]{3,}?)e? (?:किया|किए)(?: (?:है|हैं|था|थी|थे))?(?![\u0900-\u097f])")
_INSIDE = re.compile(r"\b([A-Za-z]+) में(?![\u0900-\u097f])")
_I_DID = re.compile(r"\b(i|we) ([^.,?!]{1,80}?) ([a-z]+ed|built|wrote)\b(?! by)", re.IGNORECASE)


def gloss(text: str) -> str:
    flat = re.sub(r"[।॥]", ".", spelling(text))
    flat = _IS_DOING.sub(r"\1", flat)
    for pattern, english in _PHRASES:
        flat = pattern.sub(english, flat)
    flat = _DID.sub(r"\1ed", flat)
    flat = _INSIDE.sub(r"in \1", flat)
    read = _WORD.sub(lambda m: _SINGLE.get(m[0]) or in_letters(m[0]) or " ", flat)
    return _I_DID.sub(r"\1 \3 \2", _NO_WORD.sub(" ", read))


# From nought to a hundred every number in Hindi has a word of its own.
_NUMBERS = [
    "शून्य",
    "एक",
    "दो",
    "तीन",
    "चार",
    "पाँच",
    "छह",
    "सात",
    "आठ",
    "नौ",
    "दस",
    "ग्यारह",
    "बारह",
    "तेरह",
    "चौदह",
    "पंद्रह",
    "सोलह",
    "सत्रह",
    "अठारह",
    "उन्नीस",
    "बीस",
    "इक्कीस",
    "बाईस",
    "तेईस",
    "चौबीस",
    "पच्चीस",
    "छब्बीस",
    "सत्ताईस",
    "अट्ठाईस",
    "उनतीस",
    "तीस",
    "इकतीस",
    "बत्तीस",
    "तैंतीस",
    "चौंतीस",
    "पैंतीस",
    "छत्तीस",
    "सैंतीस",
    "अड़तीस",
    "उनतालीस",
    "चालीस",
    "इकतालीस",
    "बयालीस",
    "तैंतालीस",
    "चवालीस",
    "पैंतालीस",
    "छियालीस",
    "सैंतालीस",
    "अड़तालीस",
    "उनचास",
    "पचास",
    "इक्यावन",
    "बावन",
    "तिरपन",
    "चौवन",
    "पचपन",
    "छप्पन",
    "सत्तावन",
    "अट्ठावन",
    "उनसठ",
    "साठ",
    "इकसठ",
    "बासठ",
    "तिरसठ",
    "चौंसठ",
    "पैंसठ",
    "छियासठ",
    "सड़सठ",
    "अड़सठ",
    "उनहत्तर",
    "सत्तर",
    "इकहत्तर",
    "बहत्तर",
    "तिहत्तर",
    "चौहत्तर",
    "पचहत्तर",
    "छिहत्तर",
    "सतहत्तर",
    "अठहत्तर",
    "उनासी",
    "अस्सी",
    "इक्यासी",
    "बयासी",
    "तिरासी",
    "चौरासी",
    "पचासी",
    "छियासी",
    "सत्तासी",
    "अट्ठासी",
    "नवासी",
    "नब्बे",
    "इक्यानवे",
    "बानवे",
    "तिरानवे",
    "चौरानवे",
    "पचानवे",
    "छियानवे",
    "सत्तानवे",
    "अट्ठानवे",
    "निन्यानवे",
]
_LARGE = ((10_000_000, "करोड़"), (100_000, "लाख"), (1000, "हज़ार"), (100, "सौ"))
_LARGEST = 999_999_999


def number(value: int) -> str:
    """The number as it is said, in the Indian way: 2,50,000 is दो लाख पचास हज़ार."""
    if not 0 <= value <= _LARGEST:
        return str(value)
    if value < 100:
        return _NUMBERS[value]
    said: list[str] = []
    for size, name in _LARGE:
        count, value = divmod(value, size)
        if count:
            said += [number(count), name]
    if value:
        said.append(_NUMBERS[value])
    return " ".join(said)


_FIGURE = re.compile(
    r"(?<![\w.\u0900-\u097f-])(?P<whole>\d{1,3}(?:,\d{2,3})+|\d{1,9})(?:\.(?P<part>\d{1,4}))?"
    r"(?P<percent>\s?%)?(?![\w\u0900-\u097f]|\.\d)"
)


def in_words(text: str) -> str:
    """`text` with its figures in words: neither of the voices is sure to read them in Hindi. A
    figure inside a name (`HTTP2`, `3.12.1`) is left alone."""

    def said(match: re.Match[str]) -> str:
        words = number(int(match["whole"].replace(",", "")))
        if match["part"]:
            words += " दशमलव " + " ".join(_NUMBERS[int(digit)] for digit in match["part"])
        return f"{words} प्रतिशत" if match["percent"] else words

    return _FIGURE.sub(said, text)
