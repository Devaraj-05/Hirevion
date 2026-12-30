"""The interview in Hindi (ADR-0161): short spoken sentences with आप, everyday words, and technical
terms in English, as engineers in India talk about their work.

Hindi verbs show whether the speaker and the listener are a man or a woman. The interviewer knows
neither about the candidate, and assumes nothing: every sentence here is put so that it needs no such
form ("बताइए", "ठीक रहेगा", not "आप बता सकते हैं"), also about the interviewer. `tests/languages` checks it.

A native speaker reads all of it before the first real interview; the sheet is
`docs/languages/hindi-review.md`.
"""

# ruff: noqa: E501 -- counted by width, and the vowel signs count too: the lines are not long.
from __future__ import annotations

from hirevion_core.interview_languages.hi_hearing import CLOSED_QUESTION, HEARING
from hirevion_core.interview_languages.hi_meaning import gloss, in_words, number
from hirevion_core.interview_languages.pack import LanguagePack, Phrases, Prompts, Speech

_COVERED = "लगता है आपका कैमरा ढका हुआ है। कृपया देख लीजिए कि आपका चेहरा दिख रहा हो।"
_MISSING = "कैमरे में आपका चेहरा नहीं दिख रहा है। कृपया कैमरे के सामने रहिए।"
_SOMEONE = "लगता है आपके साथ कोई और भी है। कृपया इंटरव्यू अकेले दीजिए।"
_FOCUS = "कृपया इंटरव्यू वाली ऐप को ही सामने खुला रखिए।"
_DISPLAY = "कृपया इस इंटरव्यू के लिए एक ही स्क्रीन रखिए।"
_DEVICE = "लगता है आपका कैमरा या माइक्रोफ़ोन अलग हो गया है। कृपया उसे फिर से जोड़िए।"
_OWN_DEVICES = "कृपया अपने कंप्यूटर का ही कैमरा और माइक्रोफ़ोन इस्तेमाल कीजिए।"
_SHARING = "आपकी स्क्रीन अब शेयर नहीं हो रही है। कृपया उसे फिर से चालू कीजिए।"
_OTHER_APP = "कृपया दूसरी चल रही ऐप को बंद कर दीजिए।"

PHRASES = Phrases(
    greeting_text=(
        "नमस्ते {name}। {company} में {title} की भूमिका के इस इंटरव्यू में आपका स्वागत है। आपसे बात करने वाला "
        "इंटरव्यूअर एक AI है। यह इंटरव्यू लगभग {minutes} मिनट का है।{covers} {warning} सवाल दोबारा सुनना हो, "
        "या थोड़ा समय चाहिए हो, तो कभी भी बता दीजिए।"
    ),
    covers=" हम {skills} पर बात करेंगे।",
    warning=(
        "कृपया ध्यान दीजिए: इस इंटरव्यू की निगरानी और रिकॉर्डिंग हो रही है, जैसा आपकी मानी हुई शर्तों में लिखा है। "
        "बाहर की कोई मदद, कोई दूसरा डिवाइस या AI टूल दिखा, तो हायरिंग टीम को बताया जाएगा।"
    ),
    introduction="शुरुआत में, अपने बारे में और अपने हाल के काम के बारे में थोड़ा बताइए, ठीक है?",
    invitation="यह इंटरव्यू हिंदी में होगा। तकनीकी शब्द अंग्रेज़ी में बोलना ठीक है।",
    nameless="जी",
    acks=(
        "धन्यवाद।",
        "ठीक है, धन्यवाद।",
        "जी, शुक्रिया।",
        "शुक्रिया।",
        "जी, समझ में आया।",
        "अच्छा, धन्यवाद।",
        "ठीक है, शुक्रिया।",
    ),
    acknowledgements=("धन्यवाद।", "ठीक है, धन्यवाद।", "शुक्रिया।", "जी, ठीक है।"),
    generated={
        "easy": (
            "अपने शब्दों में बताइए, {skill} क्या है, और इसे कब चुनना ठीक रहता है?",
            "जो {skill} में नया हो, उसे सबसे पहले कौन सी बातें समझनी चाहिए?",
            "{skill} से कौन सी समस्या अच्छे से हल होती है, और कहाँ इससे काम नहीं चलता?",
        ),
        "medium": (
            "किसी असली समस्या में {skill} का इस्तेमाल आपने कैसे किया, थोड़ा विस्तार से बताइए। किन trade-offs पर "
            "सोचना पड़ा?",
            "अगर {skill} पर एक छोटी production service बनानी हो, तो उसका ढाँचा कैसा रखना चाहिए? किन बातों का "
            "ध्यान रखना होगा?",
            "{skill} से जुड़ी किसी ऐसी गड़बड़ी के बारे में बताइए, जिसकी वजह आपको ढूँढनी पड़ी। वजह कैसे मिली?",
        ),
        "hard": (
            "{skill} के साथ बड़े scale पर हल की गई किसी मुश्किल समस्या के बारे में बताइए। सबसे पहले क्या टूटा, और "
            "उसे कैसे ठीक किया गया?",
            "अगर {skill} पर बने सिस्टम पर load दस गुना हो जाए, तो क्या बदलना पड़ेगा, और क्यों?",
            "{skill} में कौन सी छिपी हुई गड़बड़ियाँ ज़्यादातर लोगों से छूट जाती हैं, और उनसे कैसे बचा जाए?",
        ),
    },
    resume={
        "projects": "आपके रिज़्यूमे में {label} नाम का प्रोजेक्ट है: “{quote}”। उसमें {skill} का क्या काम था, और उसे "
        "फिर से बनाना हो, तो क्या अलग करना ठीक रहेगा?",
        "positions": "आपके रिज़्यूमे में {label} के बारे में लिखा है: “{quote}”। उस काम में {skill} का इस्तेमाल कैसे हुआ?",
        "achievements": "आपके रिज़्यूमे में लिखा है: “{quote}”। इसमें {skill} से क्या मदद मिली, और सबसे मुश्किल हिस्सा "
        "क्या था?",
        "skills": "आपके रिज़्यूमे में {skill} के बारे में लिखा है: “{quote}”। इससे बनाई हुई सबसे बड़ी चीज़ कौन सी है?",
    },
    resume_label="आपके काम",
    resume_follow_ups={
        "strong": "आज इसे फिर से बनाना हो, तो क्या अलग करना ठीक रहेगा?",
        "partial": "उसमें आपका अपना काम कौन सा हिस्सा था, और वह कैसे हुआ?",
        "weak": "उसका कोई एक हिस्सा लीजिए, जो आपको अच्छे से याद हो: वहाँ आपका काम क्या था?",
    },
    partial=(
        "इसमें एक हिस्सा आ गया। अब {concepts} के बारे में थोड़ा और बताइए?",
        "ठीक है। आपकी इस बात में {concepts} कहाँ आता है?",
    ),
    partial_mentioned=(
        "आपने {term} का ज़िक्र किया। साथ में {concepts} के बारे में भी थोड़ा बताइए?",
        "आपने {term} की बात की। इसमें {concepts} कहाँ आता है?",
    ),
    partial_no_concepts="इस पर थोड़ा और गहराई से बताइए, हो सके तो किसी असली उदाहरण के साथ?",
    narrower=(
        "चलिए, इसे थोड़ा छोटा करते हैं: {concept} के बारे में आपको क्या पता है?",
        "चलिए, इसका एक हिस्सा लेते हैं: {concept} को अपने शब्दों में कैसे समझाया जाए?",
    ),
    deeper_mentioned={
        "why": (
            "आपने {term} का ज़िक्र किया। किसी और तरीके की जगह यही क्यों?",
            "{term} पर ही थोड़ा और रुकते हैं। दूसरे विकल्पों की जगह इसे चुनने की वजह क्या थी?",
        ),
        "trade_off": (
            "आपने {term} का ज़िक्र किया। इस तरीके में क्या छोड़ना पड़ता है?",
            "{term} पर ही थोड़ा और रुकते हैं। कब यह करना फ़ायदे का नहीं होगा?",
        ),
        "failure": (
            "आपने {term} का ज़िक्र किया। इसमें क्या गड़बड़ हो सकती है, और उसका पता कैसे चलेगा?",
            "{term} पर ही थोड़ा और रुकते हैं। इसमें सबसे बुरा क्या हो सकता है?",
        ),
        "scale": (
            "आपने {term} का ज़िक्र किया। अगर load सौ गुना हो जाए, तो क्या बदलना पड़ेगा?",
            "{term} पर ही थोड़ा और रुकते हैं। इसकी सीमा सबसे पहले कहाँ आएगी?",
        ),
    },
    deeper_open={
        "why": "इसे करने के और भी तरीके थे, तो यही तरीका क्यों चुना गया?",
        "trade_off": "इस तरीके में क्या छोड़ना पड़ता है?",
        "failure": "इसमें क्या गड़बड़ हो सकती है, और उसका पता कैसे चलेगा?",
        "scale": "अगर यह सौ गुना बड़ा हो जाए, तो क्या बदलना पड़ेगा?",
    },
    first=("चलिए, {skill} से शुरू करते हैं।", "सबसे पहले {skill} पर बात करते हैं।"),
    switch=(
        "अब {skill} पर चलते हैं।",
        "अब बात करते हैं {skill} की।",
        "इसके बाद {skill} पर थोड़ी बात करते हैं।",
        "चलिए, अब {skill} की तरफ़ बढ़ते हैं।",
    ),
    switch_mentioned=(
        "आपने {term} का ज़िक्र किया। अब उसी पर चलते हैं।",
        "आपने {term} की बात की, तो अब {skill} पर बात करते हैं।",
        "{term} की बात आई है, तो चलिए {skill} पर चलते हैं।",
    ),
    pick_up=(
        "आपने {term} का ज़िक्र किया। उसी को थोड़ा देखते हैं।",
        "{term} की बात को आगे बढ़ाते हैं।",
        "आपने {term} की बात की, तो एक सवाल उसी पर।",
        "थोड़ी देर {term} पर ही रुकते हैं।",
    ),
    same=(
        "",
        "{skill} पर एक और सवाल।",
        "",
        "अभी {skill} पर ही रहते हैं।",
        "",
        "चलिए, आगे बढ़ते हैं।",
    ),
    easier=(
        "{skill} पर एक अलग सवाल लेते हैं।",
        "{skill} को एक और तरफ़ से देखते हैं।",
        "{skill} पर अब दूसरी तरह से बात करते हैं।",
    ),
    leaving=(
        "इस विषय को यहीं छोड़ते हैं।",
        "इसे अभी यहीं रहने देते हैं।",
        "इस विषय पर अभी के लिए इतना ही।",
    ),
    coming_back=(
        "थोड़ी देर के लिए {skill} पर वापस चलते हैं।",
        "एक बार फिर {skill} पर थोड़ी बात करते हैं।",
    ),
    repeat_text="जी, ज़रूर। {question}",
    clarify_text="जी, सवाल एक बार फिर सुनिए। {question}",
    once_more_text="सवाल एक बार फिर सुनिए। {question}",
    moment="जी, आराम से सोचिए। तैयार होने पर बस बोलना शुरू कर दीजिए।",
    dont_know="कोई बात नहीं, आगे बढ़ते हैं।",
    dont_know_leaving="कोई बात नहीं।",
    skipped="ठीक है, आगे बढ़ते हैं।",
    skipped_leaving="ठीक है।",
    no_answer="इसका जवाब सुनाई नहीं दिया। चलिए, आगे बढ़ते हैं।",
    hearing_you=(
        "जी, आपकी आवाज़ आ रही है। तैयार होने पर बोलिए।",
        "जी हाँ, आपकी आवाज़ साफ़ सुनाई दे रही है।",
    ),
    identity=(
        "यह इंटरव्यू एक AI ले रहा है। बाद में हायरिंग टीम के लोग इसे पढ़ते हैं, और फ़ैसला वही करते हैं। तैयार होने पर "
        "बोलिए।"
    ),
    hints=(
        "कोई जल्दी नहीं है। बोलते-बोलते सोचिए, या किसी छोटे उदाहरण से शुरू कीजिए। सवाल यह था: {question}",
        "कोई संकेत तो नहीं दिया जा सकता, पर इसके किसी भी हिस्से से शुरू करना ठीक है। सवाल एक बार फिर सुनिए। {question}",
        "जो भी पहले मन में आए, वही बताइए। या कह दीजिए कि इसे छोड़ दें, तो हम आगे बढ़ेंगे।",
    ),
    scope="जो आपको ठीक लगे, वही चुनिए। बस यह बता दीजिए कि आपने क्या माना है।",
    complaint="आपकी बात समझ में आई, और इसके लिए माफ़ी चाहते हैं। तैयार होने पर हम आगे बढ़ेंगे।",
    abuse="चलिए, बातचीत में एक-दूसरे का सम्मान बनाए रखते हैं। तैयार होने पर हम सवाल पर आगे बढ़ेंगे।",
    back_to_question="अब वापस सवाल पर आते हैं। {question}",
    noted="धन्यवाद, यह बात दर्ज हो गई है।",
    go_ahead="जी, बोलिए।",
    off_topic="कृपया सवाल पर ही रहते हैं।",
    feedback=(
        "इंटरव्यू के दौरान यह नहीं बताया जा सकता कि इंटरव्यू कैसा जा रहा है। बाद में हायरिंग टीम के लोग पूरी बातचीत पढ़ते हैं, और "
        "फ़ैसला वही करते हैं।"
    ),
    manipulation=(
        "इंटरव्यू के दौरान अंक या जवाब नहीं बताए जा सकते, और यह भी नहीं कि इंटरव्यू कैसा जा रहा है। हम सवालों पर ही "
        "रहेंगे। चलिए, आगे बढ़ते हैं।"
    ),
    language_names={
        "en": "अंग्रेज़ी",
        "hi": "हिंदी",
        "ta": "तमिल",
        "te": "तेलुगु",
        "kn": "कन्नड़",
        "ml": "मलयालम",
        "mr": "मराठी",
        "bn": "बांग्ला",
        "gu": "गुजराती",
        "pa": "पंजाबी",
        "es": "स्पैनिश",
        "fr": "फ़्रेंच",
        "de": "जर्मन",
    },
    language_set=(
        "यह इंटरव्यू {language} में है, तो हम {language} में ही बात करेंगे। बीच में अंग्रेज़ी के शब्द आ जाएँ, तो कोई बात "
        "नहीं। आसान शब्द ठीक हैं, और कोई जल्दी नहीं है।"
    ),
    language_asked=(
        "आपकी बात समझ में आई। यह इंटरव्यू {language} में रखा गया है, और इसे यहाँ से {asked} में नहीं बदला जा सकता। "
        "आसान शब्द ठीक हैं, बीच में अंग्रेज़ी के शब्द भी ठीक हैं, और कोई जल्दी नहीं है। अगर {asked} में इंटरव्यू देना हो, "
        "तो कृपया हायरिंग टीम को बताइए।"
    ),
    nearly_over="अब हम लगभग आख़िर में हैं।",
    minutes_left="अभी लगभग {minutes} मिनट बाकी हैं।",
    stop_confirm="ठीक है। बस पक्का करने के लिए: क्या इंटरव्यू यहीं बंद कर दें?",
    unwell_confirm=(
        "यह सुनकर अफ़सोस हुआ कि आपको ठीक नहीं लग रहा। हम यहीं रुक सकते हैं, और टीम किसी और समय के लिए आपसे बात करेगी। "
        "क्या इंटरव्यू यहीं बंद कर दें?"
    ),
    stop_ask_again="क्या यहीं बंद कर दें? बंद करने के लिए हाँ कहिए, और आगे बढ़ने के लिए नहीं।",
    carry_on="ठीक है, आगे बढ़ते हैं। {question}",
    silence_nudge="आराम से सोचिए। क्या सवाल एक बार फिर सुनना है?",
    silence_repeat="सवाल एक बार फिर सुनिए। {question}",
    silence_microphone=(
        "अभी आपकी आवाज़ नहीं आ रही है। कृपया देख लीजिए कि आपका माइक्रोफ़ोन चालू है और म्यूट नहीं है।"
    ),
    silence_lost="इस सवाल का जवाब सुनाई नहीं दिया, तो आगे बढ़ते हैं।",
    silence_pause=(
        "अब भी आपकी आवाज़ नहीं आ रही है, इसलिए एक मिनट यहीं इंतज़ार करते हैं। कृपया अपना माइक्रोफ़ोन देख लीजिए, और तैयार "
        "होने पर हेलो बोलिए।"
    ),
    silence_back="धन्यवाद, अब आपकी आवाज़ आ रही है। {question}",
    silence_final="आराम से सोचिए। क्या आपको कुछ पूछना है?",
    microphone_notice="आपकी आवाज़ नहीं आ रही है। देख लीजिए कि माइक्रोफ़ोन चालू है और म्यूट नहीं है।",
    timed_out="इस सवाल का समय पूरा हो गया है, तो आगे बढ़ते हैं।",
    coding_intro_text=(
        "अब एक कोडिंग का सवाल है। वह आपकी स्क्रीन पर है: अपना जवाब कोड वाली जगह में लिखिए, और लिखते हुए अपनी सोच "
        "बोलकर बताते रहिए। पूरा होने पर Submit code दबाइए। इसके लिए आपके पास {minutes} मिनट हैं। इंटरव्यू के बाद "
        "आपका कोड पढ़ा जाएगा, और उसे टेस्ट पर चलाकर भी देखा जा सकता है।"
    ),
    coding_received="धन्यवाद, आपका कोड मिल गया है।",
    more_time="अभी थोड़ा समय बाकी है, तो कुछ और सवाल लेते हैं।",
    final_questions="मेरे सवाल यहीं पूरे हुए। क्या आपको इस भूमिका या आगे की प्रक्रिया के बारे में कुछ पूछना है?",
    faq_more_text="क्या आपको कुछ और पूछना है?",
    faq_more_again=(
        "और कोई बात, जो आपको जाननी हो?",
        "क्या कोई और सवाल है?",
    ),
    faq_unknown=(
        "यह जानकारी अभी यहाँ नहीं है, लेकिन आपका सवाल रिक्रूटिंग टीम तक पहुँचा दिया जाएगा, ताकि वे आपको जवाब दे सकें।"
    ),
    faq_lead="इसका जवाब टीम ने अंग्रेज़ी में लिखा है, वही सुनिए।",
    resumed="आपका फिर से स्वागत है। जहाँ रुके थे, वहीं से आगे बढ़ते हैं।",
    recap_topic="हम {topic} पर बात कर रहे थे।",
    recovered="माफ़ कीजिए, हमारी तरफ़ से थोड़ी रुकावट आ गई थी।",
    missed="लगता है बीच में कनेक्शन टूट गया था, तो वह बात एक बार फिर सुनिए।",
    go_on="बीच में कनेक्शन टूट गया था। वहाँ तक आपकी बात मिल गई है, कृपया आगे बताइए।",
    voice_cut="माफ़ कीजिए, बीच में मेरी आवाज़ कट गई थी। वह बात एक बार फिर सुनिए।",
    waiting_for_help=(
        "जी, ज़रूर। इंटरव्यू रोक दिया गया है और घड़ी भी रुकी हुई है, आप आराम से मदद लीजिए। जितना समय चाहिए, लीजिए। तैयार "
        "होने पर यहीं से आगे बढ़ेंगे।"
    ),
    help_carry_on="आपका फिर से स्वागत है। जहाँ रुके थे, वहीं से आगे बढ़ते हैं।",
    help_time_up="इंतज़ार का समय पूरा हो गया है, तो जहाँ रुके थे, वहीं से आगे बढ़ते हैं।",
    closings={
        "candidate_ended": (
            "ठीक है, हम यहीं रुकते हैं। आपके समय के लिए धन्यवाद, {name}। {company} की टीम आपसे संपर्क करेगी।"
        ),
        "candidate_unwell": (
            "हम यहीं रुकते हैं। अपना ध्यान रखिए, {name}। {company} की टीम किसी और समय के लिए आपसे संपर्क करेगी। "
            "जल्दी ठीक हो जाइए।"
        ),
        "technical": (
            "{name}, आपकी आवाज़ नहीं आ रही है, इसलिए इंटरव्यू यहीं रोकना पड़ रहा है। ऐसा हो जाता है, और टीम को बताया जाएगा कि "
            "यह आवाज़ की दिक्कत थी। आगे क्या करना है, इसके लिए {company} की टीम आपसे संपर्क करेगी।"
        ),
        "time_up": (
            "हमारा समय पूरा हो गया है। आपके समय के लिए धन्यवाद, {name}। {company} की टीम इसे देखेगी और आपसे संपर्क "
            "करेगी।"
        ),
        "finished": (
            "इंटरव्यू यहीं पूरा होता है। आपके समय के लिए धन्यवाद, {name}। {company} की टीम इसे देखेगी और आपसे संपर्क "
            "करेगी।"
        ),
    },
    reminders={
        "camera_covered": _COVERED,
        "camera_obstructed": _COVERED,
        "face_missing": _MISSING,
        "face_absent": _MISSING,
        "multiple_faces": _SOMEONE,
        "unexpected_person_detected": _SOMEONE,
        "focus_lost": _FOCUS,
        "application_focus_change": _FOCUS,
        "unexpected_window": _FOCUS,
        "editor_focus_change": _FOCUS,
        "window_minimized": "कृपया इंटरव्यू वाली विंडो को खुला रखिए।",
        "phone_detected": "कृपया फ़ोन और दूसरे डिवाइस दूर रख दीजिए।",
        "blocked_application": _OTHER_APP,
        "blocked_process_detected": _OTHER_APP,
        "second_display": _DISPLAY,
        "secondary_screen_detected": _DISPLAY,
        "external_display_change": _DISPLAY,
        "screen_share_stopped": _SHARING,
        "screen_capture_stopped": _SHARING,
        "device_disconnected": _DEVICE,
        "camera_disconnected": _DEVICE,
        "mic_disconnected": _DEVICE,
        "device_change": _OWN_DEVICES,
        "virtual_device_detected": _OWN_DEVICES,
        "third_eye_disconnected": "आपके फ़ोन का कैमरा अलग हो गया है। कृपया उसे फिर से जोड़िए।",
        "candidate_left_view": "कृपया अपनी मेज़ पर, फ़ोन के कैमरे के सामने रहिए।",
        "face_too_far": "कृपया कैमरे के थोड़ा पास आ जाइए।",
        "face_too_close": "कृपया कैमरे से थोड़ा दूर हो जाइए।",
        "capture_excluded_window": (
            "आपकी स्क्रीन पर एक विंडो रिकॉर्डिंग में नहीं दिख रही है। कृपया उसे बंद कर दीजिए।"
        ),
        "remote_session_detected": (
            "लगता है यह कंप्यूटर कहीं दूर से चलाया जा रहा है। कृपया ऐसा हर रिमोट सेशन बंद कर दीजिए।"
        ),
        "client_integrity_warning": (
            "इंटरव्यू ऐप ने इस कंप्यूटर में एक दिक्कत बताई है। कृपया सिर्फ़ इंटरव्यू वाली ऐप खुली रखिए।"
        ),
    },
    reminder_other="कृपया इंटरव्यू के नियमों का ध्यान रखिए।",
    pair="{first} और {last}",
    number=number,
    bare_terms=True,
)

SPEECH = Speech(
    voice_language="hi",
    # Aura, the English backup, has no Hindi voice; Flux does. A woman's voice, as the first is.
    backup_voice="flux-divya-hi",
    # Not `hi`: people answer in Hindi with English words all through, and `multi` takes both.
    hearing_language="multi",
    backup_hearing_language="hi",
    backup_hearing_also=("en",),
    endpointing_ms=100,
    turn_seconds=0.2,
    prepare=in_words,
)

_WORDING = """
Write in Hindi, in Devanagari, the way one engineer in India talks to another: short spoken sentences, आप, everyday words, and technical terms in English
in Latin letters. Don't translate technical terms. Hindi verbs show whether someone is a man or a
woman: put it so that no such form is needed for the candidate ("बताइए", not "आप बता सकते हैं"). A
question is as hard as it would be in English.
"""
_FOLLOW_UP = f"""
This interview is held in Hindi. Write the question in Hindi, not in English.
{_WORDING}"""
PROMPTS = Prompts(
    analyse="""
This interview is held in Hindi, and the answer may be in Hindi, in English or in both within one
sentence. Judge the content exactly as you would the same answer in English. Mixing languages,
grammar and the spelling of technical words in Devanagari say nothing about it. Write
`missing_concepts` in the wording you were given, and anything else in English.
""",
    follow_up=_FOLLOW_UP,
    plan=f"""
The interview is held in Hindi
{_WORDING}
Write `text` and every `follow_ups` entry in Hindi. Write `concept` and `expected_concepts` in English:
the hiring team reads them, and answers in any language are compared with them. Copy `resume_quote`
as it stands in the resume. 8 to 45 words, technical terms included.
""",
    critic="""
These questions are asked in Hindi, with technical terms in English. Judge them as you would the same
questions in English; mixing the two languages is how engineers in India speak, and is no fault.
Write `reason` in English.
""",
    coding=f"""
The interview is held in Hindi
{_WORDING}
Write `text` in Hindi; the candidate reads it on the screen. Names of functions, parameters, tables and
fields, code, numbers and the example stay as they are in any programming language. Write `concept` and
`expected_concepts` in English.
""",
    translate=_WORDING,
    evaluate="""
The interview was held in Hindi: the answers are in Hindi, in English, or in both within one sentence.
- Judge what was said by the same anchors as an answer in English. Which language a thought was said in,
  mixing the two, grammar, and technical words written in Devanagari ("कैशिंग" is caching) earn nothing
  and cost nothing, also under communication: ask there only whether the thought is clear and in order.
- Quote the candidate's own words exactly as they stand in the transcript, in their script. Never quote a
  translation.
- For each quote that isn't in English, give its plain English meaning in `translations`, in the same order as
  `quotes`: only what the words say, neither better nor worse than they were put.
- Write every rationale, summary and other text of your own in English.
""",
)

HINDI = LanguagePack(
    code="hi",
    locale="hi-IN",
    name="Hindi",
    own_name="हिंदी",
    phrases=PHRASES,
    hearing=HEARING,
    speech=SPEECH,
    prompts=PROMPTS,
    gloss=gloss,
    closed_question=CLOSED_QUESTION,
)
