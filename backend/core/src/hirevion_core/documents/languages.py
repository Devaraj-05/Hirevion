"""Which language a resume is written in, and the words resumes use in each (C9, audit Q105;
ADR-0136): section headings, months, "until today". All of it is read here, offline.

Sixteen languages are known: English, nine Indian ones and six European ones. An Indian language
is told by its script (Hindi and Marathi share one, and are told apart by their small words). The
European ones are told by small words and by the words of a resume, because a resume has few
sentences. Another script is named without being one of the sixteen; when nothing is sure, the
answer is None and the resume is read as before."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass

ENGLISH = "en"
NAMES: dict[str, str] = {
    "en": "English",
    "hi": "Hindi",
    "ta": "Tamil",
    "te": "Telugu",
    "kn": "Kannada",
    "ml": "Malayalam",
    "mr": "Marathi",
    "bn": "Bengali",
    "gu": "Gujarati",
    "pa": "Punjabi",
    "fr": "French",
    "de": "German",
    "es": "Spanish",
    "pt": "Portuguese",
    "it": "Italian",
    "nl": "Dutch",
}
# Read the same way when they turn up, but never tried by us.
OTHERS = {
    "or": "Odia",
    "as": "Assamese",
    "ur": "Urdu",
    "ar": "Arabic",
    "he": "Hebrew",
    "ru": "Russian",
    "el": "Greek",
    "th": "Thai",
    "zh": "Chinese",
    "ja": "Japanese",
    "ko": "Korean",
    "und": "another language",
}
UNKNOWN = "und"
"""Certainly not English, and not one we can name (Polish, Turkish, Indonesian)."""
_SCRIPTS: tuple[tuple[int, int, str], ...] = (
    (0x0900, 0x097F, "hi"),
    (0x0980, 0x09FF, "bn"),
    (0x0A00, 0x0A7F, "pa"),
    (0x0A80, 0x0AFF, "gu"),
    (0x0B00, 0x0B7F, "or"),
    (0x0B80, 0x0BFF, "ta"),
    (0x0C00, 0x0C7F, "te"),
    (0x0C80, 0x0CFF, "kn"),
    (0x0D00, 0x0D7F, "ml"),
    (0x0600, 0x06FF, "ar"),
    (0x0590, 0x05FF, "he"),
    (0x0400, 0x04FF, "ru"),
    (0x0370, 0x03FF, "el"),
    (0x0E00, 0x0E7F, "th"),
    (0x3040, 0x30FF, "ja"),
    (0xAC00, 0xD7AF, "ko"),
    (0x4E00, 0x9FFF, "zh"),
)
FIRST_INDIAN, LAST_INDIAN = 0x0900, 0x0D7F
INDIAN = f"{chr(FIRST_INDIAN)}-{chr(LAST_INDIAN)}"
"""For a character class: the letters and signs of the nine Indian scripts."""
JOINERS = "\u200c\u200d"
"""They tell an Indian script how to join two letters. Anywhere else they are invisible."""

SCRIPT_SHARE = 0.15
"""How much of the letters must be of another script. Someone who writes in Hindi still names
Python and AWS in Latin letters; someone who writes in English has a Hindi word at most."""

# The digits of every script, one for one, so that places in the text stay where they are.
DIGITS = {
    code: str(unicodedata.decimal(chr(code)))
    for code in range(0x0660, 0x0D70)
    if unicodedata.category(chr(code)) == "Nd"
}


def western_digits(text: str) -> str:
    """`text` with the digits of any script written 0 to 9; as long as before."""
    return text.translate(DIGITS)


def plain(text: str) -> str:
    """The form words are looked up in: normalised, lower-case, joiners gone, one space."""
    text = unicodedata.normalize("NFKC", text).lower().replace("\u2019", "'")
    return " ".join(text.replace("\u200c", "").replace("\u200d", "").split())


def _listed(words: str) -> list[str]:
    return words.split("|") if "|" in words else words.split()


# Telling the language

_MARATHI = frozenset(
    _listed(
        "आहे आहेत आणि मध्ये येथे साठी केले केली केला असून होते होता माझे माझा माझी वर्षे वर्षांचा "
        "वर्षांचे कामाचा पासून पर्यंत यांचे असलेले करणे कौशल्ये कौशल्य शिक्षण प्रकल्प अभियंता"
    )
)
_HINDI = frozenset(
    _listed(
        "है हैं और में का की के को से पर ने किया किए गया थे था एवं तथा लिए वर्ष साल कार्य मेरा मेरे "
        "कौशल शिक्षा परियोजनाएँ परियोजनाएं अभियंता साथ द्वारा"
    )
)
# Small words, and the words a resume is made of (these count twice).
_SMALL: dict[str, str] = {
    "en": "the and of to for with on at by from as is was were are that this using which "
    "their our my i have has been in a an",
    "fr": "le la les des du et de en pour avec dans sur par une un au aux est sont depuis chez "
    "d'une ainsi que mise",
    "de": "der die das und mit für von zur zum im in den dem des ein eine einer bei auf als sowie "
    "nach seit bis über wurde",
    "es": "el la los las y de del en para con por una un al como que desde hasta su sus se más",
    "pt": "o os as e de do da dos das em no na nos nas para com por uma um ao como que desde até "
    "não mais",
    "it": "il lo la gli le e di del della dei delle in nel nella per con da dal un una al alla "
    "che come presso è sono",
    "nl": "de het een en van in op met voor bij aan als naar door tot sinds uit over te zijn "
    "werd waarbij",
}
_RESUME: dict[str, str] = {
    "en": "experience skills education summary developed managed led built designed worked team "
    "years engineer developer responsibilities projects university bachelor master languages",
    "fr": "expérience expériences compétences formation professionnelle développement développé "
    "ingénieur ingénieure équipe gestion langues diplôme licence université stage années "
    "conception entreprise réalisation projets logiciel anglais français",
    "de": "berufserfahrung kenntnisse ausbildung entwicklung entwickelt entwickler entwicklerin "
    "ingenieur leitung sprachen studium universität hochschule praktikum jahre abschluss projekte "
    "deutsch englisch verantwortlich zusammenarbeit fähigkeiten",
    "es": "experiencia habilidades formación educación desarrollo desarrollé desarrollador "
    "desarrolladora ingeniero ingeniera equipo gestión idiomas licenciatura universidad prácticas "
    "años proyectos empresa inglés español conocimientos laboral",
    "pt": "experiência competências habilidades formação desenvolvimento desenvolvi desenvolvedor "
    "desenvolvedora engenheiro engenheira equipe equipa gestão idiomas licenciatura bacharelado "
    "universidade estágio anos projetos empresa inglês português conhecimentos",
    "it": "esperienza competenze formazione istruzione sviluppo sviluppato sviluppatore "
    "sviluppatrice ingegnere gruppo gestione lingue laurea università tirocinio anni progetti "
    "azienda inglese italiano conoscenze lavorativa",
    "nl": "werkervaring vaardigheden opleiding ontwikkeling ontwikkeld ontwikkelaar ingenieur "
    "leiding talen studie universiteit hogeschool jaar projecten bedrijf engels nederlands "
    "verantwoordelijk samenwerking kennis",
}


def _weights() -> dict[str, dict[str, float]]:
    """What each word says for each language: less when several share it ("de", "in", "un")."""
    listed = {
        code: {**dict.fromkeys(words.split(), 1.0), **dict.fromkeys(_RESUME[code].split(), 2.0)}
        for code, words in _SMALL.items()
    }
    shared = Counter(word for words in listed.values() for word in words)
    return {
        code: {word: worth / shared[word] ** 2 for word, worth in words.items()}
        for code, words in listed.items()
    }


_WEIGHTS = _weights()
_LATIN_WORD = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)?")
ENOUGH = 3.0
"""The least a language has to gather; below it a text is too short to say."""
CLEARLY = 1.4
"""How far it has to be ahead of the next one."""
LONG_ENOUGH = 40
ACCENTED = 0.015
_EVERYDAY = frozenset({"and", "of", "the", "with", "for", "to", "from", "by", "on", "as"})


@dataclass(frozen=True, slots=True)
class Language:
    code: str
    share: float
    """How much of the text says so, from 0 to 1."""

    @property
    def name(self) -> str:
        return NAMES.get(self.code) or OTHERS.get(self.code) or self.code

    @property
    def known(self) -> bool:
        """One of the sixteen."""
        return self.code in NAMES


def _script(char: str) -> str | None:
    code = ord(char)
    if code < 0x0370:
        return "latin" if char.isalpha() else None
    for first, last, name in _SCRIPTS:
        if first <= code <= last:
            # Vowel signs count: they are letters to a reader.
            return name if unicodedata.category(char)[0] in "LM" else None
    return None


def _latin(text: str) -> Language | None:
    words = _LATIN_WORD.findall(plain(text))
    if not words:
        return None
    counted = Counter(words)
    points = {
        code: sum(worth * min(counted[word], 5) for word, worth in weights.items())
        for code, weights in _WEIGHTS.items()
    }
    (first, most), (_, next_) = sorted(points.items(), key=lambda item: -item[1])[:2]
    if most < ENOUGH or most < CLEARLY * next_:
        return None
    return Language(first, round(most / sum(points.values()), 2))


def detect_language(text: str) -> Language | None:
    """The language most of `text` is written in, or None when it can't be told."""
    counted: Counter[str] = Counter()
    for char in text:
        if (script := _script(char)) is not None:
            counted[script] += 1
    letters = sum(counted.values())
    latin = counted.pop("latin", 0)
    if not letters:
        return None
    if counted:
        script, most = counted.most_common(1)[0]
        if most / letters >= SCRIPT_SHARE:
            return Language(_within(script, text), round(most / letters, 2))
    return (_latin(text) or _unknown(text)) if latin else None


def _unknown(text: str) -> Language | None:
    """A longer text in Latin letters that is in none of the languages known here: it has letters
    English has not, or none of the words no English text is without. Read as English, its
    lines would show nothing, and nobody would be told."""
    words = _LATIN_WORD.findall(text.lower())
    if len(words) < LONG_ENOUGH:
        return None
    letters = "".join(words)
    accented = sum(not char.isascii() for char in letters) / len(letters)
    if accented >= ACCENTED or not _EVERYDAY.intersection(words):
        return Language(UNKNOWN, 0.0)
    return None


def foreign(text: str) -> bool:
    """Whether a quote is certainly not English: it has letters of another script, or enough
    words of another language."""
    if any(_script(char) not in (None, "latin") for char in text):
        return True
    language = _latin(text)
    return language is not None and language.code != ENGLISH


def _within(script: str, text: str) -> str:
    """The language, where one script has several."""
    if script == "hi":
        words = Counter(re.findall(f"[{INDIAN}]+", plain(text)))
        marathi = sum(words[word] for word in _MARATHI) + 2 * text.count("\u0933")
        hindi = sum(words[word] for word in _HINDI)
        return "mr" if marathi > hindi else "hi"
    if script == "bn" and re.search("[\u09f0\u09f1]", text):
        return "as"
    if script == "ar" and re.search("[\u0679\u0688\u0691\u06ba\u06be\u06c1\u06d2]", text):
        return "ur"
    if script == "zh" and re.search("[\u3040-\u30ff]", text):
        return "ja"
    return script


# Text that came out of a file broken

_SIGN = re.compile(f"[{INDIAN}]")
_NO_LETTER = re.compile(r"\(cid:\d+\)|\ufffd")
BROKEN_SHARE = 0.05


def broken(text: str) -> bool:
    """Whether `text` came out of a file damaged: letters its font has no name for, or Indian
    letters in the wrong order. A vowel sign always follows a letter; a PDF that keeps the drawn
    order puts some before theirs ("\u093f\u0939" for "\u0939\u093f"), or alone. Such a page is
    read from its picture."""
    unnamed = len(_NO_LETTER.findall(text))
    if unnamed >= 10 and unnamed / max(1, len("".join(text.split()))) >= BROKEN_SHARE / 5:
        return True
    signs = stray = 0
    before = ""
    for char in text:
        if _SIGN.match(char) and unicodedata.category(char)[0] == "M":
            signs += 1
            joined = before and (_SIGN.match(before) or before in JOINERS)
            if not joined or unicodedata.category(before) in ("Nd", "Po"):
                stray += 1
        before = char
    return signs >= 10 and stray / signs >= BROKEN_SHARE


# Headings

_HEADINGS: dict[str, dict[str, str]] = {
    "hi": {
        "summary": "सारांश|परिचय|प्रोफ़ाइल|प्रोफाइल|उद्देश्य|करियर उद्देश्य|व्यावसायिक सारांश|पेशेवर सारांश",
        "skills": "कौशल|तकनीकी कौशल|मुख्य कौशल|दक्षताएँ|दक्षता",
        "experience": "अनुभव|कार्य अनुभव|कार्यानुभव|पेशेवर अनुभव|व्यावसायिक अनुभव|रोजगार इतिहास",
        "qualifications": "शिक्षा|शैक्षिक योग्यता|शैक्षणिक योग्यता|योग्यता",
        "projects": "परियोजनाएँ|परियोजनाएं|परियोजना|प्रोजेक्ट",
        "internships": "इंटर्नशिप|प्रशिक्षुता",
        "certifications": "प्रमाणपत्र|प्रमाण पत्र|प्रमाणन",
        "languages": "भाषाएँ|भाषाएं|भाषा ज्ञान|भाषा",
        "personal": "व्यक्तिगत विवरण|व्यक्तिगत जानकारी|निजी जानकारी",
    },
    "mr": {
        "summary": "सारांश|परिचय|उद्दिष्ट|करिअर उद्दिष्ट|व्यावसायिक सारांश",
        "skills": "कौशल्ये|कौशल्य|तांत्रिक कौशल्ये|तांत्रिक कौशल्य",
        "experience": "अनुभव|कामाचा अनुभव|कार्यानुभव|व्यावसायिक अनुभव",
        "qualifications": "शिक्षण|शैक्षणिक पात्रता|शैक्षणिक अर्हता",
        "projects": "प्रकल्प",
        "internships": "इंटर्नशिप",
        "certifications": "प्रमाणपत्रे|प्रमाणपत्र",
        "languages": "भाषा|अवगत भाषा",
        "personal": "वैयक्तिक माहिती|वैयक्तिक तपशील",
    },
    "ta": {
        "summary": "சுருக்கம்|தொழில்முறை சுருக்கம்|குறிக்கோள்|சுயவிவரம்",
        "skills": "திறன்கள்|தொழில்நுட்பத் திறன்கள்|தொழில்நுட்ப திறன்கள்|திறமைகள்",
        "experience": "அனுபவம்|பணி அனுபவம்|வேலை அனுபவம்|தொழில்முறை அனுபவம்",
        "qualifications": "கல்வி|கல்வித் தகுதி|கல்வி தகுதி|கல்வித் தகுதிகள்",
        "projects": "திட்டங்கள்",
        "internships": "பயிற்சி|உள்ளகப் பயிற்சி",
        "certifications": "சான்றிதழ்கள்",
        "languages": "மொழிகள்|அறிந்த மொழிகள்",
        "personal": "தனிப்பட்ட விவரங்கள்|தனிப்பட்ட தகவல்கள்|சுய விவரங்கள்",
    },
    "te": {
        "summary": "సారాంశం|వృత్తిపరమైన సారాంశం|లక్ష్యం|పరిచయం",
        "skills": "నైపుణ్యాలు|సాంకేతిక నైపుణ్యాలు",
        "experience": "అనుభవం|పని అనుభవం|ఉద్యోగ అనుభవం|వృత్తి అనుభవం",
        "qualifications": "విద్య|విద్యార్హతలు|విద్యా అర్హతలు",
        "projects": "ప్రాజెక్టులు|ప్రాజెక్ట్‌లు",
        "internships": "ఇంటర్న్‌షిప్|ఇంటర్న్షిప్",
        "certifications": "ధృవపత్రాలు|ధ్రువపత్రాలు|సర్టిఫికేషన్లు",
        "languages": "భాషలు|తెలిసిన భాషలు",
        "personal": "వ్యక్తిగత వివరాలు|వ్యక్తిగత సమాచారం",
    },
    "kn": {
        "summary": "ಸಾರಾಂಶ|ವೃತ್ತಿಪರ ಸಾರಾಂಶ|ಉದ್ದೇಶ|ಪರಿಚಯ",
        "skills": "ಕೌಶಲ್ಯಗಳು|ಕೌಶಲಗಳು|ತಾಂತ್ರಿಕ ಕೌಶಲ್ಯಗಳು",
        "experience": "ಅನುಭವ|ಕೆಲಸದ ಅನುಭವ|ವೃತ್ತಿ ಅನುಭವ|ವೃತ್ತಿಪರ ಅನುಭವ",
        "qualifications": "ಶಿಕ್ಷಣ|ಶೈಕ್ಷಣಿಕ ಅರ್ಹತೆ|ವಿದ್ಯಾರ್ಹತೆ",
        "projects": "ಯೋಜನೆಗಳು",
        "internships": "ಇಂಟರ್ನ್‌ಶಿಪ್",
        "certifications": "ಪ್ರಮಾಣಪತ್ರಗಳು",
        "languages": "ಭಾಷೆಗಳು|ತಿಳಿದಿರುವ ಭಾಷೆಗಳು",
        "personal": "ವೈಯಕ್ತಿಕ ವಿವರಗಳು|ವೈಯಕ್ತಿಕ ಮಾಹಿತಿ",
    },
    "ml": {
        "summary": "സംഗ്രഹം|ലക്ഷ്യം|ആമുഖം",
        "skills": "കഴിവുകൾ|സാങ്കേതിക കഴിവുകൾ|നൈപുണ്യങ്ങൾ|വൈദഗ്ധ്യം",
        "experience": "പ്രവൃത്തിപരിചയം|പ്രവൃത്തി പരിചയം|തൊഴിൽ പരിചയം|അനുഭവം",
        "qualifications": "വിദ്യാഭ്യാസം|വിദ്യാഭ്യാസ യോഗ്യത|വിദ്യാഭ്യാസ യോഗ്യതകൾ",
        "projects": "പദ്ധതികൾ|പ്രോജക്ടുകൾ",
        "internships": "ഇന്റേൺഷിപ്പ്",
        "certifications": "സർട്ടിഫിക്കറ്റുകൾ|സാക്ഷ്യപത്രങ്ങൾ",
        "languages": "ഭാഷകൾ|അറിയാവുന്ന ഭാഷകൾ",
        "personal": "വ്യക്തിഗത വിവരങ്ങൾ",
    },
    "bn": {
        "summary": "সারাংশ|সারসংক্ষেপ|উদ্দেশ্য|পেশাগত লক্ষ্য|পরিচিতি",
        "skills": "দক্ষতা|কারিগরি দক্ষতা|প্রযুক্তিগত দক্ষতা",
        "experience": "অভিজ্ঞতা|কাজের অভিজ্ঞতা|কর্ম অভিজ্ঞতা|পেশাগত অভিজ্ঞতা",
        "qualifications": "শিক্ষা|শিক্ষাগত যোগ্যতা",
        "projects": "প্রকল্প|প্রকল্পসমূহ|প্রজেক্ট",
        "internships": "ইন্টার্নশিপ",
        "certifications": "সার্টিফিকেট|সনদপত্র|প্রশংসাপত্র",
        "languages": "ভাষা|ভাষাসমূহ|ভাষাগত দক্ষতা",
        "personal": "ব্যক্তিগত তথ্য|ব্যক্তিগত বিবরণ",
    },
    "gu": {
        "summary": "સારાંશ|ઉદ્દેશ્ય|પરિચય",
        "skills": "કૌશલ્ય|કૌશલ્યો|તકનીકી કૌશલ્ય|ટેકનિકલ કૌશલ્ય",
        "experience": "અનુભવ|કાર્ય અનુભવ|કામનો અનુભવ|વ્યાવસાયિક અનુભવ",
        "qualifications": "શિક્ષણ|શૈક્ષણિક લાયકાત|શૈક્ષણિક યોગ્યતા",
        "projects": "પ્રોજેક્ટ|પ્રોજેક્ટ્સ|પરિયોજનાઓ",
        "internships": "ઇન્ટર્નશિપ",
        "certifications": "પ્રમાણપત્રો|પ્રમાણપત્ર",
        "languages": "ભાષાઓ|ભાષા",
        "personal": "વ્યક્તિગત વિગતો|વ્યક્તિગત માહિતી|અંગત વિગતો",
    },
    "pa": {
        "summary": "ਸਾਰ|ਸੰਖੇਪ|ਉਦੇਸ਼|ਜਾਣ-ਪਛਾਣ",
        "skills": "ਹੁਨਰ|ਤਕਨੀਕੀ ਹੁਨਰ|ਮੁਹਾਰਤ",
        "experience": "ਤਜਰਬਾ|ਤਜ਼ਰਬਾ|ਕੰਮ ਦਾ ਤਜਰਬਾ|ਪੇਸ਼ੇਵਰ ਤਜਰਬਾ",
        "qualifications": "ਸਿੱਖਿਆ|ਵਿਦਿਅਕ ਯੋਗਤਾ|ਵਿੱਦਿਅਕ ਯੋਗਤਾ",
        "projects": "ਪ੍ਰੋਜੈਕਟ",
        "internships": "ਇੰਟਰਨਸ਼ਿਪ",
        "certifications": "ਸਰਟੀਫਿਕੇਟ|ਪ੍ਰਮਾਣ ਪੱਤਰ",
        "languages": "ਭਾਸ਼ਾਵਾਂ",
        "personal": "ਨਿੱਜੀ ਜਾਣਕਾਰੀ|ਨਿੱਜੀ ਵੇਰਵੇ",
    },
    "fr": {
        "summary": "profil|profil professionnel|résumé|objectif|à propos|à propos de moi",
        "skills": "compétences|compétences techniques|compétences clés|savoir-faire",
        "experience": "expérience|expériences|expérience professionnelle"
        "|expériences professionnelles|parcours professionnel",
        "qualifications": "formation|formations|éducation|diplômes|études|formation académique",
        "projects": "projets|projets personnels|projets académiques",
        "internships": "stages|stage",
        "certifications": "certifications|certificats",
        "languages": "langues|langues parlées",
        "personal": "informations personnelles|état civil|données personnelles",
    },
    "de": {
        "summary": "profil|zusammenfassung|kurzprofil|über mich|berufsziel",
        "skills": "kenntnisse|fähigkeiten|kenntnisse und fähigkeiten|it-kenntnisse"
        "|technische kenntnisse|fachkenntnisse|kompetenzen",
        "experience": "berufserfahrung|beruflicher werdegang|berufspraxis|arbeitserfahrung",
        "qualifications": "ausbildung|bildung|studium|bildungsweg|schulbildung"
        "|akademischer werdegang",
        "projects": "projekte",
        "internships": "praktika|praktikum",
        "certifications": "zertifikate|zertifizierungen|weiterbildung|weiterbildungen",
        "languages": "sprachen|sprachkenntnisse",
        "personal": "persönliche daten|persönliche angaben|angaben zur person",
    },
    "es": {
        "summary": "perfil|perfil profesional|resumen|resumen profesional|objetivo|sobre mí",
        "skills": "habilidades|habilidades técnicas|competencias|aptitudes|conocimientos"
        "|conocimientos técnicos",
        "experience": "experiencia|experiencia laboral|experiencia profesional",
        "qualifications": "educación|formación|formación académica|estudios",
        "projects": "proyectos|proyectos personales",
        "internships": "prácticas|pasantías|prácticas profesionales",
        "certifications": "certificaciones|certificados|cursos y certificaciones",
        "languages": "idiomas",
        "personal": "datos personales|información personal",
    },
    "pt": {
        "summary": "perfil|perfil profissional|resumo|resumo profissional|objetivo|sobre mim",
        "skills": "competências|habilidades|competências técnicas|conhecimentos|aptidões",
        "experience": "experiência|experiência profissional|experiência de trabalho"
        "|histórico profissional",
        "qualifications": "formação|formação acadêmica|formação académica|educação|escolaridade",
        "projects": "projetos|projectos",
        "internships": "estágios|estágio",
        "certifications": "certificações|certificados|cursos",
        "languages": "idiomas|línguas",
        "personal": "dados pessoais|informações pessoais",
    },
    "it": {
        "summary": "profilo|profilo professionale|sommario|obiettivo|obiettivo professionale"
        "|chi sono",
        "skills": "competenze|competenze tecniche|capacità|abilità|conoscenze",
        "experience": "esperienza|esperienze|esperienza lavorativa|esperienza professionale"
        "|esperienze professionali|esperienze lavorative",
        "qualifications": "istruzione|formazione|istruzione e formazione|titoli di studio",
        "projects": "progetti",
        "internships": "tirocini|tirocinio|stage",
        "certifications": "certificazioni|certificati",
        "languages": "lingue|competenze linguistiche",
        "personal": "dati personali|informazioni personali",
    },
    "nl": {
        "summary": "profiel|samenvatting|over mij|doelstelling|persoonlijk profiel",
        "skills": "vaardigheden|technische vaardigheden|competenties|kennis",
        "experience": "werkervaring|ervaring|professionele ervaring|loopbaan",
        "qualifications": "opleiding|opleidingen|onderwijs|opleiding en cursussen",
        "projects": "projecten",
        "internships": "stages|stage",
        "certifications": "certificaten|certificeringen|cursussen",
        "languages": "talen|talenkennis",
        "personal": "persoonlijke gegevens|personalia",
    },
}


def headings() -> dict[str, str]:
    """Every heading of the fifteen languages, as `plain` writes it, and the section it opens."""
    return {
        plain(heading): section
        for sections in _HEADINGS.values()
        for section, listed in sections.items()
        for heading in listed.split("|")
    }


# Months, and "until today"

_MONTHS: tuple[str, ...] = (
    "janvier janv januar jänner janeiro enero ene gennaio gen januari "
    "जनवरी जानेवारी ஜனவரி జనవరి ಜನವರಿ ജനുവരി জানুয়ারি জানুয়ারী જાન્યુઆરી ਜਨਵਰੀ",
    "février fevrier févr fév februar fevereiro fev febrero febbraio februari "
    "फ़रवरी फरवरी फेब्रुवारी பிப்ரவரி ఫిబ్రవరి ಫೆಬ್ರವರಿ ഫെബ്രുവരി ফেব্রুয়ারি ফেব্রুয়ারী ફેબ્રુઆરી ਫ਼ਰਵਰੀ ਫਰਵਰੀ",
    "mars märz maerz mär mrz março marco marzo maart mrt मार्च மார்ச் మార్చి ಮಾರ್ಚ್ മാർച്ച് মার্চ માર્ચ ਮਾਰਚ",
    "avril avr abril abr aprile अप्रैल एप्रिल ஏப்ரல் ఏప్రిల్ ಏಪ್ರಿಲ್ ഏപ്രിൽ এপ্রিল એપ્રિલ ਅਪ੍ਰੈਲ",
    "mai maio mayo maggio mag mei मई मे மே మే ಮೇ മേയ് മെയ് মে મે ਮਈ",
    "juin juni junho junio giugno giu जून ஜூன் జూన్ ಜೂನ್ ജൂൺ জুন જૂન ਜੂਨ",
    "juillet juil juli julho julio luglio lug जुलाई जुलै ஜூலை జూలై జులై ಜುಲೈ ജൂലൈ জুলাই જુલાઈ ਜੁਲਾਈ",
    "août aout agosto ago augustus अगस्त ऑगस्ट ஆகஸ்ட் ఆగస్టు ఆగస్ట్ ಆಗಸ್ಟ್ ഓഗസ്റ്റ് আগস্ট ઑગસ્ટ ઓગસ્ટ ਅਗਸਤ",
    "septembre septiembre setiembre setembro set settembre sett "
    "सितंबर सितम्बर सप्टेंबर செப்டம்பர் సెప్టెంబర్ సెప్టెంబరు ಸೆಪ್ಟೆಂಬರ್ സെപ്റ്റംബർ സെപ്തംബർ সেপ্টেম্বর સપ્ટેમ્બર ਸਤੰਬਰ",
    "octobre oktober okt octubre outubro out ottobre ott "
    "अक्टूबर अक्तूबर ऑक्टोबर அக்டோபர் అక్టోబర్ అక్టోబరు ಅಕ್ಟೋಬರ್ ഒക്ടോബർ অক্টোবর ઑક્ટોબર ઓક્ટોબર ਅਕਤੂਬਰ",
    "novembre noviembre novembro "
    "नवंबर नवम्बर नोव्हेंबर நவம்பர் నవంబర్ నవంబరు ನವೆಂಬರ್ നവംബർ নভেম্বর નવેમ્બર ਨਵੰਬਰ",
    "décembre decembre déc dezember dez diciembre dic dezembro dicembre "
    "दिसंबर दिसम्बर डिसेंबर டிசம்பர் డిసెంబర్ డిసెంబరు ಡಿಸೆಂಬರ್ ഡിസംബർ ডিসেম্বর ડિસેમ્બર ਦਸੰਬਰ",
)
MONTHS: Mapping[str, int] = {
    plain(name): number for number, names in enumerate(_MONTHS, start=1) for name in names.split()
}
NOW: frozenset[str] = frozenset(
    plain(words)
    for words in _listed(
        "présent|aujourd'hui|à ce jour|actuel|actuellement|en cours|jusqu'à aujourd'hui"
        "|heute|aktuell|derzeit|bis heute|laufend|gegenwärtig"
        "|actualidad|la actualidad|actual|presente|hoy|actualmente|hasta la fecha"
        "|atual|atualmente|até o momento|hoje|o momento"
        "|oggi|attuale|attualmente|in corso|ad oggi"
        "|heden|nu|huidig|tot heden|momenteel"
        "|वर्तमान|वर्तमान में|अब तक|अभी तक|आज तक|आजपर्यंत|आतापर्यंत|सध्या"
        "|தற்போது|இன்று வரை|தற்போது வரை|நடப்பு"
        "|ప్రస్తుతం|ఇప్పటి వరకు|నేటి వరకు"
        "|ಪ್ರಸ್ತುತ|ಇಂದಿನವರೆಗೆ|ಇಲ್ಲಿಯವರೆಗೆ"
        "|നിലവിൽ|ഇപ്പോൾ|ഇന്നുവരെ|ഇതുവരെ"
        "|বর্তমান|বর্তমানে|এখন পর্যন্ত|আজ পর্যন্ত"
        "|હાલ|હાલમાં|વર્તમાન|અત્યાર સુધી"
        "|ਮੌਜੂਦਾ|ਹੁਣ ਤੱਕ|ਵਰਤਮਾਨ"
    )
)


# Labels before personal facts

AADHAAR = "आधार|ஆதார்|ఆధార్|ಆಧಾರ್|ആധാർ|আধার|આધાર|ਆਧਾਰ"
BORN = (
    "date de naissance|née? le|geburtsdatum|geboren am|fecha de nacimiento|data de nascimento"
    "|data di nascita|nat[oa] il|geboortedatum"
    "|जन्म\\s?तिथि|जन्म\\s?दिनांक|जन्म\\s?तारीख|பிறந்த தேதி|పుట్టిన తేదీ|జన్మ తేదీ|ಹುಟ್ಟಿದ ದಿನಾಂಕ"
    "|ಜನ್ಮ ದಿನಾಂಕ|ജനന\\s?തീയതി|ജനനത്തീയതി|জন্ম\\s?তারিখ|જન્મ\\s?તારીખ|ਜਨਮ ਮਿਤੀ|ਜਨਮ ਤਾਰੀਖ"
)
PHONE = (
    "phone|mobile|tel|telephone|téléphone|portable|telefon|handy|mobil|teléfono|móvil|telefone"
    "|telemóvel|celular|telefono|cellulare|telefoon|mobiel"
    "|फ़ोन|फोन|मोबाइल|मोबाईल|दूरभाष|தொலைபேசி|கைபேசி|மொபைல்|ఫోన్|మొబైల్|ఫోన్ నంబర్|ಫೋನ್|ಮೊಬೈಲ್|ദೂരവാണി"
    "|ഫോൺ|മൊബൈൽ|ফোন|মোবাইল|ફોન|મોબાઇલ|મોબાઈલ|ਫ਼ੋਨ|ਫੋਨ|ਮੋਬਾਈਲ"
)
