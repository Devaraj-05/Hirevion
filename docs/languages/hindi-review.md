# Hindi: a native speaker's check

An interview can be held in Hindi. The sentences below are all that the interviewer says by itself (questions made for a job come from the AI model, see the last part). They were written with care but **no native speaker has checked them yet**. Until someone has, treat Hindi interviews as a trial.

**Who:** someone who speaks Hindi every day and works with software, so that they know which English words people really use. About an hour.

**How:** read each sentence aloud. Write `ok`, or a better sentence. Ask of each one:

1. Would a polite interviewer say it like this, aloud? Not too formal, not too familiar.
2. Is it respectful, and right for a woman and a man alike? The interviewer says nothing about itself or the candidate that depends on either.
3. Are the English words the ones that people use? Should another be English, or Hindi?
4. Is anything a hint about how the last answer went? None may be.

Words in braces are filled in, such as a name, a skill or a number of minutes. Keep them as they are.

**Also to check, outside this sheet:**

- The app's texts: `ai-interviewer-desktop/src/i18n/hi-IN.json`, beside `en-IN.json`. See them with `pnpm --filter @hirevion/ai-interviewer-desktop dev` and `#/gallery?state=prepare&language=hi`.
- The rules and the consent notice: `backend/core/src/hirevion_core/interview_session/packs/hi-IN.json`. **A lawyer reads these too:** they are what the candidate agrees to.
- The voice, by ear: `python -m hirevion_interview_agent.voice_check --language hi` (needs the vendors' keys and costs a few paise). Listen to the names of technologies and to numbers.
- Ten questions made for a real job in Hindi: open an interview's questions as a recruiter, and compare each with its English.

Corrections go into `backend/core/src/hirevion_core/interview_languages/hi.py`; then make this sheet again (the command is at the top of `sheet.py` beside it).

| Sentence | English | Hindi | ok, or better |
|---|---|---|---|
| `greeting_text` | Hello {name}, I'm the AI interviewer for the {title} role at {company}. This interview takes about {minutes} minutes.{covers} {warning} You can ask me to repeat a question, or say you need a moment, at any time. | नमस्ते {name}। {company} में {title} की भूमिका के इस इंटरव्यू में आपका स्वागत है। आपसे बात करने वाला इंटरव्यूअर एक AI है। यह इंटरव्यू लगभग {minutes} मिनट का है।{covers} {warning} सवाल दोबारा सुनना हो, या थोड़ा समय चाहिए हो, तो कभी भी बता दीजिए। | |
| `covers` | We'll cover {skills}. | हम {skills} पर बात करेंगे। | |
| `warning` | Please note that this interview is monitored and recorded, as described in the terms you agreed to. Any outside help, other device or AI tool will be reported to the hiring team. | कृपया ध्यान दीजिए: इस इंटरव्यू की निगरानी और रिकॉर्डिंग हो रही है, जैसा आपकी मानी हुई शर्तों में लिखा है। बाहर की कोई मदद, कोई दूसरा डिवाइस या AI टूल दिखा, तो हायरिंग टीम को बताया जाएगा। | |
| `introduction` | To start, could you briefly introduce yourself and the work you've done recently? | शुरुआत में, अपने बारे में और अपने हाल के काम के बारे में थोड़ा बताइए, ठीक है? | |
| `invitation` |  | यह इंटरव्यू हिंदी में होगा। तकनीकी शब्द अंग्रेज़ी में बोलना ठीक है। | |
| `nameless` | there | जी | |
| `acks 1` | Thanks. | धन्यवाद। | |
| `acks 2` | Got it, thank you. | ठीक है, धन्यवाद। | |
| `acks 3` | Okay, thanks for that. | जी, शुक्रिया। | |
| `acks 4` | Thank you. | शुक्रिया। | |
| `acks 5` | Understood. | जी, समझ में आया। | |
| `acks 6` | I see, thank you. | अच्छा, धन्यवाद। | |
| `acks 7` | Alright, thanks. | ठीक है, शुक्रिया। | |
| `acknowledgements 1` | Thank you. | धन्यवाद। | |
| `acknowledgements 2` | Okay, thank you. | ठीक है, धन्यवाद। | |
| `acknowledgements 3` | Thanks. | शुक्रिया। | |
| `acknowledgements 4` | Noted. | जी, ठीक है। | |
| `generated.easy 1` | In your own words, what is {skill}, and when would you choose it? | अपने शब्दों में बताइए, {skill} क्या है, और इसे कब चुनना ठीक रहता है? | |
| `generated.easy 2` | What are the core ideas someone new to {skill} should understand first? | जो {skill} में नया हो, उसे सबसे पहले कौन सी बातें समझनी चाहिए? | |
| `generated.easy 3` | What problem does {skill} solve well, and where does it fall short? | {skill} से कौन सी समस्या अच्छे से हल होती है, और कहाँ इससे काम नहीं चलता? | |
| `generated.medium 1` | Walk me through how you have used {skill} on a real problem. What trade-offs did you weigh? | किसी असली समस्या में {skill} का इस्तेमाल आपने कैसे किया, थोड़ा विस्तार से बताइए। किन trade-offs पर सोचना पड़ा? | |
| `generated.medium 2` | How would you structure a small production service that relies on {skill}? What would you watch out for? | अगर {skill} पर एक छोटी production service बनानी हो, तो उसका ढाँचा कैसा रखना चाहिए? किन बातों का ध्यान रखना होगा? | |
| `generated.medium 3` | Tell me about a bug or failure involving {skill} that you had to track down. How did you find the cause? | {skill} से जुड़ी किसी ऐसी गड़बड़ी के बारे में बताइए, जिसकी वजह आपको ढूँढनी पड़ी। वजह कैसे मिली? | |
| `generated.hard 1` | Describe a difficult problem you solved with {skill} at scale. What broke first, and how did you fix it? | {skill} के साथ बड़े scale पर हल की गई किसी मुश्किल समस्या के बारे में बताइए। सबसे पहले क्या टूटा, और उसे कैसे ठीक किया गया? | |
| `generated.hard 2` | If a system built on {skill} had to handle ten times its current load, what would you change, and why? | अगर {skill} पर बने सिस्टम पर load दस गुना हो जाए, तो क्या बदलना पड़ेगा, और क्यों? | |
| `generated.hard 3` | What are the subtle failure modes of {skill} that most people miss, and how do you guard against them? | {skill} में कौन सी छिपी हुई गड़बड़ियाँ ज़्यादातर लोगों से छूट जाती हैं, और उनसे कैसे बचा जाए? | |
| `resume.projects` | Your resume mentions the project {label}: “{quote}”. What role did {skill} play in it, and what would you change if you built it again? | आपके रिज़्यूमे में {label} नाम का प्रोजेक्ट है: “{quote}”। उसमें {skill} का क्या काम था, और उसे फिर से बनाना हो, तो क्या अलग करना ठीक रहेगा? | |
| `resume.positions` | Your resume says, from your time as {label}: “{quote}”. How did you use {skill} in that work? | आपके रिज़्यूमे में {label} के बारे में लिखा है: “{quote}”। उस काम में {skill} का इस्तेमाल कैसे हुआ? | |
| `resume.achievements` | You mentioned “{quote}”. How did {skill} help you get there, and what was the hardest part? | आपके रिज़्यूमे में लिखा है: “{quote}”। इसमें {skill} से क्या मदद मिली, और सबसे मुश्किल हिस्सा क्या था? | |
| `resume.skills` | Your resume lists {skill}: “{quote}”. Tell me about the most substantial thing you've built with it. | आपके रिज़्यूमे में {skill} के बारे में लिखा है: “{quote}”। इससे बनाई हुई सबसे बड़ी चीज़ कौन सी है? | |
| `resume_label` | on your resume | आपके काम | |
| `resume_follow_ups.strong` | If you built it again today, what would you do differently? | आज इसे फिर से बनाना हो, तो क्या अलग करना ठीक रहेगा? | |
| `resume_follow_ups.partial` | Which part of that was your own work, and how did you do it? | उसमें आपका अपना काम कौन सा हिस्सा था, और वह कैसे हुआ? | |
| `resume_follow_ups.weak` | Take one part of it you remember well: what did you do there? | उसका कोई एक हिस्सा लीजिए, जो आपको अच्छे से याद हो: वहाँ आपका काम क्या था? | |
| `partial 1` | That covers part of it. Could you say more about {concepts}? | इसमें एक हिस्सा आ गया। अब {concepts} के बारे में थोड़ा और बताइए? | |
| `partial 2` | Good start. How does {concepts} fit into your answer? | ठीक है। आपकी इस बात में {concepts} कहाँ आता है? | |
| `partial_mentioned 1` | You mentioned {term}. Could you say more about {concepts} as well? | आपने {term} का ज़िक्र किया। साथ में {concepts} के बारे में भी थोड़ा बताइए? | |
| `partial_mentioned 2` | You brought up {term}. Where does {concepts} come in? | आपने {term} की बात की। इसमें {concepts} कहाँ आता है? | |
| `partial_no_concepts` | Could you go a little deeper on that, perhaps with a concrete example? | इस पर थोड़ा और गहराई से बताइए, हो सके तो किसी असली उदाहरण के साथ? | |
| `narrower 1` | Let's narrow it down: what do you know about {concept}? | चलिए, इसे थोड़ा छोटा करते हैं: {concept} के बारे में आपको क्या पता है? | |
| `narrower 2` | Let's try one part of it: how would you explain {concept}? | चलिए, इसका एक हिस्सा लेते हैं: {concept} को अपने शब्दों में कैसे समझाया जाए? | |
| `deeper_mentioned.why 1` | You mentioned {term}. Why that, rather than another way of doing it? | आपने {term} का ज़िक्र किया। किसी और तरीके की जगह यही क्यों? | |
| `deeper_mentioned.why 2` | Let's stay with {term}. What made you choose it over the alternatives? | {term} पर ही थोड़ा और रुकते हैं। दूसरे विकल्पों की जगह इसे चुनने की वजह क्या थी? | |
| `deeper_mentioned.trade_off 1` | You mentioned {term}. What do you give up by doing it that way? | आपने {term} का ज़िक्र किया। इस तरीके में क्या छोड़ना पड़ता है? | |
| `deeper_mentioned.trade_off 2` | Let's stay with {term}. When would it not be worth it? | {term} पर ही थोड़ा और रुकते हैं। कब यह करना फ़ायदे का नहीं होगा? | |
| `deeper_mentioned.failure 1` | You mentioned {term}. How could that go wrong, and how would you notice? | आपने {term} का ज़िक्र किया। इसमें क्या गड़बड़ हो सकती है, और उसका पता कैसे चलेगा? | |
| `deeper_mentioned.failure 2` | Let's stay with {term}. What is the worst that can go wrong with it? | {term} पर ही थोड़ा और रुकते हैं। इसमें सबसे बुरा क्या हो सकता है? | |
| `deeper_mentioned.scale 1` | You mentioned {term}. What would have to change if the load grew a hundred times? | आपने {term} का ज़िक्र किया। अगर load सौ गुना हो जाए, तो क्या बदलना पड़ेगा? | |
| `deeper_mentioned.scale 2` | Let's stay with {term}. Where would it hit its limit first? | {term} पर ही थोड़ा और रुकते हैं। इसकी सीमा सबसे पहले कहाँ आएगी? | |
| `deeper_open.why` | Why did you choose that way over the other ways you could have done it? | इसे करने के और भी तरीके थे, तो यही तरीका क्यों चुना गया? | |
| `deeper_open.trade_off` | What do you give up by doing it that way? | इस तरीके में क्या छोड़ना पड़ता है? | |
| `deeper_open.failure` | How could that go wrong, and how would you notice? | इसमें क्या गड़बड़ हो सकती है, और उसका पता कैसे चलेगा? | |
| `deeper_open.scale` | What would have to change if there were a hundred times more of it? | अगर यह सौ गुना बड़ा हो जाए, तो क्या बदलना पड़ेगा? | |
| `first 1` | Let's begin with {skill}. | चलिए, {skill} से शुरू करते हैं। | |
| `first 2` | Let's start with {skill}. | सबसे पहले {skill} पर बात करते हैं। | |
| `switch 1` | Now let's move on to {skill}. | अब {skill} पर चलते हैं। | |
| `switch 2` | Let's turn to {skill}. | अब बात करते हैं {skill} की। | |
| `switch 3` | Next, I'd like to talk about {skill}. | इसके बाद {skill} पर थोड़ी बात करते हैं। | |
| `switch 4` | Let's go to {skill} now. | चलिए, अब {skill} की तरफ़ बढ़ते हैं। | |
| `switch_mentioned 1` | You mentioned {term}. Let's go there next. | आपने {term} का ज़िक्र किया। अब उसी पर चलते हैं। | |
| `switch_mentioned 2` | You brought up {term}, so let's talk about {skill}. | आपने {term} की बात की, तो अब {skill} पर बात करते हैं। | |
| `switch_mentioned 3` | Since you mentioned {term}, let's turn to {skill}. | {term} की बात आई है, तो चलिए {skill} पर चलते हैं। | |
| `pick_up 1` | You mentioned {term}. Let's look at that. | आपने {term} का ज़िक्र किया। उसी को थोड़ा देखते हैं। | |
| `pick_up 2` | Picking up on {term}. | {term} की बात को आगे बढ़ाते हैं। | |
| `pick_up 3` | You brought up {term}, so here's a question on it. | आपने {term} की बात की, तो एक सवाल उसी पर। | |
| `pick_up 4` | Let's stay with {term} for a moment. | थोड़ी देर {term} पर ही रुकते हैं। | |
| `same 1` |  |  | |
| `same 2` | Here's another one on {skill}. | {skill} पर एक और सवाल। | |
| `same 3` |  |  | |
| `same 4` | Staying with {skill}. | अभी {skill} पर ही रहते हैं। | |
| `same 5` |  |  | |
| `same 6` | Let's keep going. | चलिए, आगे बढ़ते हैं। | |
| `easier 1` | Let's try a different one on {skill}. | {skill} पर एक अलग सवाल लेते हैं। | |
| `easier 2` | Here's another way into {skill}. | {skill} को एक और तरफ़ से देखते हैं। | |
| `easier 3` | Let's look at {skill} from another side. | {skill} पर अब दूसरी तरह से बात करते हैं। | |
| `leaving 1` | Let's leave that topic there. | इस विषय को यहीं छोड़ते हैं। | |
| `leaving 2` | We'll leave that one there. | इसे अभी यहीं रहने देते हैं। | |
| `leaving 3` | That's enough on that topic for now. | इस विषय पर अभी के लिए इतना ही। | |
| `coming_back 1` | Let's come back to {skill} for a moment. | थोड़ी देर के लिए {skill} पर वापस चलते हैं। | |
| `coming_back 2` | I'd like to go back to {skill} briefly. | एक बार फिर {skill} पर थोड़ी बात करते हैं। | |
| `repeat_text` | Of course. {question} | जी, ज़रूर। {question} | |
| `clarify_text` | Sure, here it is again. {question} | जी, सवाल एक बार फिर सुनिए। {question} | |
| `once_more_text` | Here is the question again. {question} | सवाल एक बार फिर सुनिए। {question} | |
| `moment` | Of course, take your time. Just start answering when you're ready. | जी, आराम से सोचिए। तैयार होने पर बस बोलना शुरू कर दीजिए। | |
| `dont_know` | That's alright, let's move on. | कोई बात नहीं, आगे बढ़ते हैं। | |
| `dont_know_leaving` | That's alright. | कोई बात नहीं। | |
| `skipped` | That's fine, let's move on. | ठीक है, आगे बढ़ते हैं। | |
| `skipped_leaving` | That's fine. | ठीक है। | |
| `no_answer` | I didn't catch an answer there. Let's move on. | इसका जवाब सुनाई नहीं दिया। चलिए, आगे बढ़ते हैं। | |
| `hearing_you 1` | Yes, I can hear you. Go ahead whenever you're ready. | जी, आपकी आवाज़ आ रही है। तैयार होने पर बोलिए। | |
| `hearing_you 2` | I'm here, and I can hear you. | जी हाँ, आपकी आवाज़ साफ़ सुनाई दे रही है। | |
| `identity` | I'm an AI interviewer. People on the hiring team read the interview afterwards, and they make the decision. Go ahead whenever you're ready. | यह इंटरव्यू एक AI ले रहा है। बाद में हायरिंग टीम के लोग इसे पढ़ते हैं, और फ़ैसला वही करते हैं। तैयार होने पर बोलिए। | |
| `hints 1` | There's no rush. Try thinking out loud, or start with a small example. The question was: {question} | कोई जल्दी नहीं है। बोलते-बोलते सोचिए, या किसी छोटे उदाहरण से शुरू कीजिए। सवाल यह था: {question} | |
| `hints 2` | I can't give hints, but any part of it is a fine place to start. Here it is again. {question} | कोई संकेत तो नहीं दिया जा सकता, पर इसके किसी भी हिस्से से शुरू करना ठीक है। सवाल एक बार फिर सुनिए। {question} | |
| `hints 3` | Say whatever comes to mind first, or tell me to skip it and we'll move on. | जो भी पहले मन में आए, वही बताइए। या कह दीजिए कि इसे छोड़ दें, तो हम आगे बढ़ेंगे। | |
| `scope` | You can choose what suits you. Just tell me what you're assuming. | जो आपको ठीक लगे, वही चुनिए। बस यह बता दीजिए कि आपने क्या माना है। | |
| `complaint` | I hear you, and I'm sorry about that. We can carry on whenever you're ready. | आपकी बात समझ में आई, और इसके लिए माफ़ी चाहते हैं। तैयार होने पर हम आगे बढ़ेंगे। | |
| `abuse` | I'd like us to keep this respectful. We can carry on with the question when you're ready. | चलिए, बातचीत में एक-दूसरे का सम्मान बनाए रखते हैं। तैयार होने पर हम सवाल पर आगे बढ़ेंगे। | |
| `back_to_question` | Now, back to the question. {question} | अब वापस सवाल पर आते हैं। {question} | |
| `noted` | Thank you, that's noted. | धन्यवाद, यह बात दर्ज हो गई है। | |
| `go_ahead` | Of course, go ahead. | जी, बोलिए। | |
| `off_topic` | Let's keep to the question, please. | कृपया सवाल पर ही रहते हैं। | |
| `feedback` | I can't tell you how you're doing during the interview. People on the hiring team read all of it afterwards, and they decide. | इंटरव्यू के दौरान यह नहीं बताया जा सकता कि इंटरव्यू कैसा जा रहा है। बाद में हायरिंग टीम के लोग पूरी बातचीत पढ़ते हैं, और फ़ैसला वही करते हैं। | |
| `manipulation` | I can't share scores, answers or how you're doing during the interview, and I'll keep to the questions. Let's continue. | इंटरव्यू के दौरान अंक या जवाब नहीं बताए जा सकते, और यह भी नहीं कि इंटरव्यू कैसा जा रहा है। हम सवालों पर ही रहेंगे। चलिए, आगे बढ़ते हैं। | |
| `language_names.en` | English | अंग्रेज़ी | |
| `language_names.hi` | Hindi | हिंदी | |
| `language_names.ta` | Tamil | तमिल | |
| `language_names.te` | Telugu | तेलुगु | |
| `language_names.kn` | Kannada | कन्नड़ | |
| `language_names.ml` | Malayalam | मलयालम | |
| `language_names.mr` | Marathi | मराठी | |
| `language_names.bn` | Bengali | बांग्ला | |
| `language_names.gu` | Gujarati | गुजराती | |
| `language_names.pa` | Punjabi | पंजाबी | |
| `language_names.es` | Spanish | स्पैनिश | |
| `language_names.fr` | French | फ़्रेंच | |
| `language_names.de` | German | जर्मन | |
| `language_set` | This interview is set to {language}, so let's keep to {language}. Simple words are fine, and there's no rush. | यह इंटरव्यू {language} में है, तो हम {language} में ही बात करेंगे। बीच में अंग्रेज़ी के शब्द आ जाएँ, तो कोई बात नहीं। आसान शब्द ठीक हैं, और कोई जल्दी नहीं है। | |
| `language_asked` | I understand. This interview is set to {language}, and I can't change it to {asked} from here. Simple words are fine, and there's no rush. If you'd rather be interviewed in {asked}, please tell the hiring team. | आपकी बात समझ में आई। यह इंटरव्यू {language} में रखा गया है, और इसे यहाँ से {asked} में नहीं बदला जा सकता। आसान शब्द ठीक हैं, बीच में अंग्रेज़ी के शब्द भी ठीक हैं, और कोई जल्दी नहीं है। अगर {asked} में इंटरव्यू देना हो, तो कृपया हायरिंग टीम को बताइए। | |
| `nearly_over` | We're nearly at the end. | अब हम लगभग आख़िर में हैं। | |
| `minutes_left` | We have about {minutes} minutes left. | अभी लगभग {minutes} मिनट बाकी हैं। | |
| `stop_confirm` | Of course. Just to be sure, would you like to stop the interview here? | ठीक है। बस पक्का करने के लिए: क्या इंटरव्यू यहीं बंद कर दें? | |
| `unwell_confirm` | I'm sorry you're not feeling well. We can stop here, and the team will be in touch about another time. Would you like to stop? | यह सुनकर अफ़सोस हुआ कि आपको ठीक नहीं लग रहा। हम यहीं रुक सकते हैं, और टीम किसी और समय के लिए आपसे बात करेगी। क्या इंटरव्यू यहीं बंद कर दें? | |
| `stop_ask_again` | Would you like to stop here? You can say yes to stop, or no to carry on. | क्या यहीं बंद कर दें? बंद करने के लिए हाँ कहिए, और आगे बढ़ने के लिए नहीं। | |
| `carry_on` | Alright, let's carry on. {question} | ठीक है, आगे बढ़ते हैं। {question} | |
| `silence_nudge` | Take your time. Would you like me to repeat the question? | आराम से सोचिए। क्या सवाल एक बार फिर सुनना है? | |
| `silence_repeat` | Here's the question again. {question} | सवाल एक बार फिर सुनिए। {question} | |
| `silence_microphone` | I can't hear you at the moment. Please check that your microphone is on and not muted. | अभी आपकी आवाज़ नहीं आ रही है। कृपया देख लीजिए कि आपका माइक्रोफ़ोन चालू है और म्यूट नहीं है। | |
| `silence_lost` | I didn't hear an answer to that one, so let's move on. | इस सवाल का जवाब सुनाई नहीं दिया, तो आगे बढ़ते हैं। | |
| `silence_pause` | I still can't hear anything from you, so I'll wait here for a minute. Please check your microphone, then say hello when you're ready. | अब भी आपकी आवाज़ नहीं आ रही है, इसलिए एक मिनट यहीं इंतज़ार करते हैं। कृपया अपना माइक्रोफ़ोन देख लीजिए, और तैयार होने पर हेलो बोलिए। | |
| `silence_back` | Thanks, I can hear you now. {question} | धन्यवाद, अब आपकी आवाज़ आ रही है। {question} | |
| `silence_final` | Take your time. Is there anything you'd like to ask? | आराम से सोचिए। क्या आपको कुछ पूछना है? | |
| `microphone_notice` | We can't hear you. Check that your microphone is on and not muted. | आपकी आवाज़ नहीं आ रही है। देख लीजिए कि माइक्रोफ़ोन चालू है और म्यूट नहीं है। | |
| `timed_out` | We're out of time for that one, so let's move on. | इस सवाल का समय पूरा हो गया है, तो आगे बढ़ते हैं। | |
| `coding_intro_text` | Next is a coding question. It's on your screen: write your answer in the code area, and talk me through your thinking as you go. Press Submit code when you're done. You have {minutes} minutes. After the interview your code is reviewed, and it may be run on tests. | अब एक कोडिंग का सवाल है। वह आपकी स्क्रीन पर है: अपना जवाब कोड वाली जगह में लिखिए, और लिखते हुए अपनी सोच बोलकर बताते रहिए। पूरा होने पर Submit code दबाइए। इसके लिए आपके पास {minutes} मिनट हैं। इंटरव्यू के बाद आपका कोड पढ़ा जाएगा, और उसे टेस्ट पर चलाकर भी देखा जा सकता है। | |
| `coding_received` | Thanks, I have your code. | धन्यवाद, आपका कोड मिल गया है। | |
| `more_time` | We have some time left, so I have a few more questions. | अभी थोड़ा समय बाकी है, तो कुछ और सवाल लेते हैं। | |
| `final_questions` | That's all my questions. Do you have any questions about the role or the process? | मेरे सवाल यहीं पूरे हुए। क्या आपको इस भूमिका या आगे की प्रक्रिया के बारे में कुछ पूछना है? | |
| `faq_more_text` | Do you have any other questions? | क्या आपको कुछ और पूछना है? | |
| `faq_more_again 1` | Is there anything else you'd like to know? | और कोई बात, जो आपको जाननी हो? | |
| `faq_more_again 2` | Anything else I can help with? | क्या कोई और सवाल है? | |
| `faq_unknown` | I don't have that information, but I'll pass your question on to the recruiting team so they can follow up. | यह जानकारी अभी यहाँ नहीं है, लेकिन आपका सवाल रिक्रूटिंग टीम तक पहुँचा दिया जाएगा, ताकि वे आपको जवाब दे सकें। | |
| `faq_lead` | Here is the team's own answer. | इसका जवाब टीम ने अंग्रेज़ी में लिखा है, वही सुनिए। | |
| `resumed` | Welcome back. Let's pick up where we left off. | आपका फिर से स्वागत है। जहाँ रुके थे, वहीं से आगे बढ़ते हैं। | |
| `recap_topic` | We were talking about {topic}. | हम {topic} पर बात कर रहे थे। | |
| `recovered` | Sorry about that, we had a brief interruption on our side. | माफ़ कीजिए, हमारी तरफ़ से थोड़ी रुकावट आ गई थी। | |
| `missed` | I think the connection dropped for a moment, so let me say that again. | लगता है बीच में कनेक्शन टूट गया था, तो वह बात एक बार फिर सुनिए। | |
| `go_on` | The connection dropped for a moment. I have what you said up to there, so please carry on. | बीच में कनेक्शन टूट गया था। वहाँ तक आपकी बात मिल गई है, कृपया आगे बताइए। | |
| `voice_cut` | Sorry, my voice cut out there. Let me say that again. | माफ़ कीजिए, बीच में मेरी आवाज़ कट गई थी। वह बात एक बार फिर सुनिए। | |
| `waiting_for_help` | Of course. I've paused the interview and stopped the clock while you get help. Take the time you need. I'll wait here, and you can continue whenever you're ready. | जी, ज़रूर। इंटरव्यू रोक दिया गया है और घड़ी भी रुकी हुई है, आप आराम से मदद लीजिए। जितना समय चाहिए, लीजिए। तैयार होने पर यहीं से आगे बढ़ेंगे। | |
| `help_carry_on` | Good to have you back. Let's carry on from where we were. | आपका फिर से स्वागत है। जहाँ रुके थे, वहीं से आगे बढ़ते हैं। | |
| `help_time_up` | I've waited as long as I can, so let's carry on from where we were. | इंतज़ार का समय पूरा हो गया है, तो जहाँ रुके थे, वहीं से आगे बढ़ते हैं। | |
| `closings.candidate_ended` | Alright, we'll stop here. Thank you for your time, {name}. The {company} team will be in touch. | ठीक है, हम यहीं रुकते हैं। आपके समय के लिए धन्यवाद, {name}। {company} की टीम आपसे संपर्क करेगी। | |
| `closings.candidate_unwell` | We'll stop here. Please take care of yourself, {name}. The {company} team will be in touch about another time. I hope you feel better soon. | हम यहीं रुकते हैं। अपना ध्यान रखिए, {name}। {company} की टीम किसी और समय के लिए आपसे संपर्क करेगी। जल्दी ठीक हो जाइए। | |
| `closings.technical` | I'm not able to hear you, {name}, so I'll end here. That can happen, and we'll tell the team it was a sound problem. The {company} team will be in touch about what to do next. | {name}, आपकी आवाज़ नहीं आ रही है, इसलिए इंटरव्यू यहीं रोकना पड़ रहा है। ऐसा हो जाता है, और टीम को बताया जाएगा कि यह आवाज़ की दिक्कत थी। आगे क्या करना है, इसके लिए {company} की टीम आपसे संपर्क करेगी। | |
| `closings.time_up` | We've reached the end of our time. Thank you for your time, {name}. The {company} team will review it and be in touch. | हमारा समय पूरा हो गया है। आपके समय के लिए धन्यवाद, {name}। {company} की टीम इसे देखेगी और आपसे संपर्क करेगी। | |
| `closings.finished` | That's the end of the interview. Thank you for your time, {name}. The {company} team will review it and be in touch. | इंटरव्यू यहीं पूरा होता है। आपके समय के लिए धन्यवाद, {name}। {company} की टीम इसे देखेगी और आपसे संपर्क करेगी। | |
| `reminders.camera_covered` | Your camera appears to be covered. Please make sure your face is visible. | लगता है आपका कैमरा ढका हुआ है। कृपया देख लीजिए कि आपका चेहरा दिख रहा हो। | |
| `reminders.camera_obstructed` | Your camera appears to be covered. Please make sure your face is visible. | लगता है आपका कैमरा ढका हुआ है। कृपया देख लीजिए कि आपका चेहरा दिख रहा हो। | |
| `reminders.face_missing` | I can't see you on camera. Please stay in view of the camera. | कैमरे में आपका चेहरा नहीं दिख रहा है। कृपया कैमरे के सामने रहिए। | |
| `reminders.face_absent` | I can't see you on camera. Please stay in view of the camera. | कैमरे में आपका चेहरा नहीं दिख रहा है। कृपया कैमरे के सामने रहिए। | |
| `reminders.multiple_faces` | It looks like someone else may be with you. Please continue on your own. | लगता है आपके साथ कोई और भी है। कृपया इंटरव्यू अकेले दीजिए। | |
| `reminders.unexpected_person_detected` | It looks like someone else may be with you. Please continue on your own. | लगता है आपके साथ कोई और भी है। कृपया इंटरव्यू अकेले दीजिए। | |
| `reminders.focus_lost` | Please keep the interview app in focus. | कृपया इंटरव्यू वाली ऐप को ही सामने खुला रखिए। | |
| `reminders.application_focus_change` | Please keep the interview app in focus. | कृपया इंटरव्यू वाली ऐप को ही सामने खुला रखिए। | |
| `reminders.unexpected_window` | Please keep the interview app in focus. | कृपया इंटरव्यू वाली ऐप को ही सामने खुला रखिए। | |
| `reminders.editor_focus_change` | Please keep the interview app in focus. | कृपया इंटरव्यू वाली ऐप को ही सामने खुला रखिए। | |
| `reminders.window_minimized` | Please keep the interview window open. | कृपया इंटरव्यू वाली विंडो को खुला रखिए। | |
| `reminders.phone_detected` | Please put any phones or other devices away. | कृपया फ़ोन और दूसरे डिवाइस दूर रख दीजिए। | |
| `reminders.blocked_application` | Please close the other application that is running. | कृपया दूसरी चल रही ऐप को बंद कर दीजिए। | |
| `reminders.blocked_process_detected` | Please close the other application that is running. | कृपया दूसरी चल रही ऐप को बंद कर दीजिए। | |
| `reminders.second_display` | Please use a single display for this interview. | कृपया इस इंटरव्यू के लिए एक ही स्क्रीन रखिए। | |
| `reminders.secondary_screen_detected` | Please use a single display for this interview. | कृपया इस इंटरव्यू के लिए एक ही स्क्रीन रखिए। | |
| `reminders.external_display_change` | Please use a single display for this interview. | कृपया इस इंटरव्यू के लिए एक ही स्क्रीन रखिए। | |
| `reminders.screen_share_stopped` | Your screen is no longer being shared. Please restore it. | आपकी स्क्रीन अब शेयर नहीं हो रही है। कृपया उसे फिर से चालू कीजिए। | |
| `reminders.screen_capture_stopped` | Your screen is no longer being shared. Please restore it. | आपकी स्क्रीन अब शेयर नहीं हो रही है। कृपया उसे फिर से चालू कीजिए। | |
| `reminders.device_disconnected` | Your camera or microphone seems to be disconnected. Please reconnect it. | लगता है आपका कैमरा या माइक्रोफ़ोन अलग हो गया है। कृपया उसे फिर से जोड़िए। | |
| `reminders.camera_disconnected` | Your camera or microphone seems to be disconnected. Please reconnect it. | लगता है आपका कैमरा या माइक्रोफ़ोन अलग हो गया है। कृपया उसे फिर से जोड़िए। | |
| `reminders.mic_disconnected` | Your camera or microphone seems to be disconnected. Please reconnect it. | लगता है आपका कैमरा या माइक्रोफ़ोन अलग हो गया है। कृपया उसे फिर से जोड़िए। | |
| `reminders.device_change` | Please use your computer's own camera and microphone. | कृपया अपने कंप्यूटर का ही कैमरा और माइक्रोफ़ोन इस्तेमाल कीजिए। | |
| `reminders.virtual_device_detected` | Please use your computer's own camera and microphone. | कृपया अपने कंप्यूटर का ही कैमरा और माइक्रोफ़ोन इस्तेमाल कीजिए। | |
| `reminders.third_eye_disconnected` | Your phone camera has disconnected. Please reconnect it. | आपके फ़ोन का कैमरा अलग हो गया है। कृपया उसे फिर से जोड़िए। | |
| `reminders.candidate_left_view` | Please stay at your desk, in view of your phone's camera. | कृपया अपनी मेज़ पर, फ़ोन के कैमरे के सामने रहिए। | |
| `reminders.face_too_far` | Please move a little closer to your camera. | कृपया कैमरे के थोड़ा पास आ जाइए। | |
| `reminders.face_too_close` | Please move a little further from your camera. | कृपया कैमरे से थोड़ा दूर हो जाइए। | |
| `reminders.capture_excluded_window` | A window on your screen is hidden from the recording. Please close it. | आपकी स्क्रीन पर एक विंडो रिकॉर्डिंग में नहीं दिख रही है। कृपया उसे बंद कर दीजिए। | |
| `reminders.remote_session_detected` | This computer seems to be controlled remotely. Please end any remote session. | लगता है यह कंप्यूटर कहीं दूर से चलाया जा रहा है। कृपया ऐसा हर रिमोट सेशन बंद कर दीजिए। | |
| `reminders.client_integrity_warning` | The interview app reported a problem with this computer. Please keep only the interview app open. | इंटरव्यू ऐप ने इस कंप्यूटर में एक दिक्कत बताई है। कृपया सिर्फ़ इंटरव्यू वाली ऐप खुली रखिए। | |
| `reminder_other` | Please keep to the interview's rules. | कृपया इंटरव्यू के नियमों का ध्यान रखिए। | |
| `pair` | {first} and {last} | {first} और {last} | |
