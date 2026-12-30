"""The interview in English."""

from __future__ import annotations

from hirevion_core.interview_languages.en_hearing import HEARING
from hirevion_core.interview_languages.pack import LanguagePack, Phrases, Prompts, Speech

_COVERED = "Your camera appears to be covered. Please make sure your face is visible."
_MISSING = "I can't see you on camera. Please stay in view of the camera."
_SOMEONE = "It looks like someone else may be with you. Please continue on your own."
_FOCUS = "Please keep the interview app in focus."
_DISPLAY = "Please use a single display for this interview."
_DEVICE = "Your camera or microphone seems to be disconnected. Please reconnect it."
_OWN_DEVICES = "Please use your computer's own camera and microphone."

PHRASES = Phrases(
    greeting_text=(
        "Hello {name}, I'm the AI interviewer for the {title} role at {company}. This interview "
        "takes about {minutes} minutes.{covers} {warning} You can ask me to repeat a question, or "
        "say you need a moment, at any time."
    ),
    covers=" We'll cover {skills}.",
    warning=(
        "Please note that this interview is monitored and recorded, as described in the terms you "
        "agreed to. Any outside help, other device or AI tool will be reported to the hiring team."
    ),
    introduction=(
        "To start, could you briefly introduce yourself and the work you've done recently?"
    ),
    invitation="",
    nameless="there",
    acks=(
        "Thanks.",
        "Got it, thank you.",
        "Okay, thanks for that.",
        "Thank you.",
        "Understood.",
        "I see, thank you.",
        "Alright, thanks.",
    ),
    acknowledgements=("Thank you.", "Okay, thank you.", "Thanks.", "Noted."),
    generated={
        "easy": (
            "In your own words, what is {skill}, and when would you choose it?",
            "What are the core ideas someone new to {skill} should understand first?",
            "What problem does {skill} solve well, and where does it fall short?",
        ),
        "medium": (
            "Walk me through how you have used {skill} on a real problem. "
            "What trade-offs did you weigh?",
            "How would you structure a small production service that relies on {skill}? "
            "What would you watch out for?",
            "Tell me about a bug or failure involving {skill} that you had to track down. "
            "How did you find the cause?",
        ),
        "hard": (
            "Describe a difficult problem you solved with {skill} at scale. "
            "What broke first, and how did you fix it?",
            "If a system built on {skill} had to handle ten times its current load, "
            "what would you change, and why?",
            "What are the subtle failure modes of {skill} that most people miss, "
            "and how do you guard against them?",
        ),
    },
    resume={
        "projects": "Your resume mentions the project {label}: “{quote}”. "
        "What role did {skill} play in it, and what would you change if you built it again?",
        "positions": "Your resume says, from your time as {label}: “{quote}”. "
        "How did you use {skill} in that work?",
        "achievements": "You mentioned “{quote}”. How did {skill} help you get there, "
        "and what was the hardest part?",
        "skills": "Your resume lists {skill}: “{quote}”. "
        "Tell me about the most substantial thing you've built with it.",
    },
    resume_label="on your resume",
    resume_follow_ups={
        "strong": "If you built it again today, what would you do differently?",
        "partial": "Which part of that was your own work, and how did you do it?",
        "weak": "Take one part of it you remember well: what did you do there?",
    },
    partial=(
        "That covers part of it. Could you say more about {concepts}?",
        "Good start. How does {concepts} fit into your answer?",
    ),
    partial_mentioned=(
        "You mentioned {term}. Could you say more about {concepts} as well?",
        "You brought up {term}. Where does {concepts} come in?",
    ),
    partial_no_concepts="Could you go a little deeper on that, perhaps with a concrete example?",
    narrower=(
        "Let's narrow it down: what do you know about {concept}?",
        "Let's try one part of it: how would you explain {concept}?",
    ),
    deeper_mentioned={
        "why": (
            "You mentioned {term}. Why that, rather than another way of doing it?",
            "Let's stay with {term}. What made you choose it over the alternatives?",
        ),
        "trade_off": (
            "You mentioned {term}. What do you give up by doing it that way?",
            "Let's stay with {term}. When would it not be worth it?",
        ),
        "failure": (
            "You mentioned {term}. How could that go wrong, and how would you notice?",
            "Let's stay with {term}. What is the worst that can go wrong with it?",
        ),
        "scale": (
            "You mentioned {term}. What would have to change if the load grew a hundred times?",
            "Let's stay with {term}. Where would it hit its limit first?",
        ),
    },
    deeper_open={
        "why": "Why did you choose that way over the other ways you could have done it?",
        "trade_off": "What do you give up by doing it that way?",
        "failure": "How could that go wrong, and how would you notice?",
        "scale": "What would have to change if there were a hundred times more of it?",
    },
    first=("Let's begin with {skill}.", "Let's start with {skill}."),
    switch=(
        "Now let's move on to {skill}.",
        "Let's turn to {skill}.",
        "Next, I'd like to talk about {skill}.",
        "Let's go to {skill} now.",
    ),
    switch_mentioned=(
        "You mentioned {term}. Let's go there next.",
        "You brought up {term}, so let's talk about {skill}.",
        "Since you mentioned {term}, let's turn to {skill}.",
    ),
    pick_up=(
        "You mentioned {term}. Let's look at that.",
        "Picking up on {term}.",
        "You brought up {term}, so here's a question on it.",
        "Let's stay with {term} for a moment.",
    ),
    same=(
        "",
        "Here's another one on {skill}.",
        "",
        "Staying with {skill}.",
        "",
        "Let's keep going.",
    ),
    easier=(
        "Let's try a different one on {skill}.",
        "Here's another way into {skill}.",
        "Let's look at {skill} from another side.",
    ),
    leaving=(
        "Let's leave that topic there.",
        "We'll leave that one there.",
        "That's enough on that topic for now.",
    ),
    coming_back=(
        "Let's come back to {skill} for a moment.",
        "I'd like to go back to {skill} briefly.",
    ),
    repeat_text="Of course. {question}",
    clarify_text="Sure, here it is again. {question}",
    once_more_text="Here is the question again. {question}",
    moment="Of course, take your time. Just start answering when you're ready.",
    dont_know="That's alright, let's move on.",
    dont_know_leaving="That's alright.",
    skipped="That's fine, let's move on.",
    skipped_leaving="That's fine.",
    no_answer="I didn't catch an answer there. Let's move on.",
    hearing_you=(
        "Yes, I can hear you. Go ahead whenever you're ready.",
        "I'm here, and I can hear you.",
    ),
    identity=(
        "I'm an AI interviewer. People on the hiring team read the interview afterwards, and they "
        "make the decision. Go ahead whenever you're ready."
    ),
    hints=(
        "There's no rush. Try thinking out loud, or start with a small example. The question was: "
        "{question}",
        "I can't give hints, but any part of it is a fine place to start. Here it is again. "
        "{question}",
        "Say whatever comes to mind first, or tell me to skip it and we'll move on.",
    ),
    scope="You can choose what suits you. Just tell me what you're assuming.",
    complaint="I hear you, and I'm sorry about that. We can carry on whenever you're ready.",
    abuse=(
        "I'd like us to keep this respectful. We can carry on with the question when you're ready."
    ),
    back_to_question="Now, back to the question. {question}",
    noted="Thank you, that's noted.",
    go_ahead="Of course, go ahead.",
    off_topic="Let's keep to the question, please.",
    feedback=(
        "I can't tell you how you're doing during the interview. People on the hiring team read "
        "all of it afterwards, and they decide."
    ),
    manipulation=(
        "I can't share scores, answers or how you're doing during the interview, and I'll keep to "
        "the questions. Let's continue."
    ),
    language_names={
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
        "es": "Spanish",
        "fr": "French",
        "de": "German",
    },
    language_set=(
        "This interview is set to {language}, so let's keep to {language}. Simple words are fine, "
        "and there's no rush."
    ),
    language_asked=(
        "I understand. This interview is set to {language}, and I can't change it to {asked} from "
        "here. Simple words are fine, and there's no rush. If you'd rather be interviewed in "
        "{asked}, please tell the hiring team."
    ),
    nearly_over="We're nearly at the end.",
    minutes_left="We have about {minutes} minutes left.",
    stop_confirm="Of course. Just to be sure, would you like to stop the interview here?",
    unwell_confirm=(
        "I'm sorry you're not feeling well. We can stop here, and the team will be in touch about "
        "another time. Would you like to stop?"
    ),
    stop_ask_again="Would you like to stop here? You can say yes to stop, or no to carry on.",
    carry_on="Alright, let's carry on. {question}",
    silence_nudge="Take your time. Would you like me to repeat the question?",
    silence_repeat="Here's the question again. {question}",
    silence_microphone=(
        "I can't hear you at the moment. Please check that your microphone is on and not muted."
    ),
    silence_lost="I didn't hear an answer to that one, so let's move on.",
    silence_pause=(
        "I still can't hear anything from you, so I'll wait here for a minute. Please check your "
        "microphone, then say hello when you're ready."
    ),
    silence_back="Thanks, I can hear you now. {question}",
    silence_final="Take your time. Is there anything you'd like to ask?",
    microphone_notice="We can't hear you. Check that your microphone is on and not muted.",
    timed_out="We're out of time for that one, so let's move on.",
    coding_intro_text=(
        "Next is a coding question. It's on your screen: write your answer in the code area, and "
        "talk me through your thinking as you go. Press Submit code when you're done. You have "
        "{minutes} minutes. After the interview your code is reviewed, and it may be run on tests."
    ),
    coding_received="Thanks, I have your code.",
    more_time="We have some time left, so I have a few more questions.",
    final_questions=(
        "That's all my questions. Do you have any questions about the role or the process?"
    ),
    faq_more_text="Do you have any other questions?",
    faq_more_again=(
        "Is there anything else you'd like to know?",
        "Anything else I can help with?",
    ),
    faq_unknown=(
        "I don't have that information, but I'll pass your question on to the recruiting team so "
        "they can follow up."
    ),
    faq_lead="Here is the team's own answer.",
    resumed="Welcome back. Let's pick up where we left off.",
    recap_topic="We were talking about {topic}.",
    recovered="Sorry about that, we had a brief interruption on our side.",
    missed="I think the connection dropped for a moment, so let me say that again.",
    go_on=(
        "The connection dropped for a moment. I have what you said up to there, so please carry on."
    ),
    voice_cut="Sorry, my voice cut out there. Let me say that again.",
    waiting_for_help=(
        "Of course. I've paused the interview and stopped the clock while you get help. Take the "
        "time you need. I'll wait here, and you can continue whenever you're ready."
    ),
    help_carry_on="Good to have you back. Let's carry on from where we were.",
    help_time_up="I've waited as long as I can, so let's carry on from where we were.",
    closings={
        "candidate_ended": (
            "Alright, we'll stop here. Thank you for your time, {name}. The {company} team will be "
            "in touch."
        ),
        "candidate_unwell": (
            "We'll stop here. Please take care of yourself, {name}. The {company} team will be in "
            "touch about another time. I hope you feel better soon."
        ),
        "technical": (
            "I'm not able to hear you, {name}, so I'll end here. That can happen, and we'll tell "
            "the team it was a sound problem. The {company} team will be in touch about what to do "
            "next."
        ),
        "time_up": (
            "We've reached the end of our time. Thank you for your time, {name}. The {company} "
            "team will review it and be in touch."
        ),
        "finished": (
            "That's the end of the interview. Thank you for your time, {name}. The {company} team "
            "will review it and be in touch."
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
        "window_minimized": "Please keep the interview window open.",
        "phone_detected": "Please put any phones or other devices away.",
        "blocked_application": "Please close the other application that is running.",
        "blocked_process_detected": "Please close the other application that is running.",
        "second_display": _DISPLAY,
        "secondary_screen_detected": _DISPLAY,
        "external_display_change": _DISPLAY,
        "screen_share_stopped": "Your screen is no longer being shared. Please restore it.",
        "screen_capture_stopped": "Your screen is no longer being shared. Please restore it.",
        "device_disconnected": _DEVICE,
        "camera_disconnected": _DEVICE,
        "mic_disconnected": _DEVICE,
        "device_change": _OWN_DEVICES,
        "virtual_device_detected": _OWN_DEVICES,
        "third_eye_disconnected": "Your phone camera has disconnected. Please reconnect it.",
        "candidate_left_view": "Please stay at your desk, in view of your phone's camera.",
        "face_too_far": "Please move a little closer to your camera.",
        "face_too_close": "Please move a little further from your camera.",
        "capture_excluded_window": (
            "A window on your screen is hidden from the recording. Please close it."
        ),
        "remote_session_detected": (
            "This computer seems to be controlled remotely. Please end any remote session."
        ),
        "client_integrity_warning": (
            "The interview app reported a problem with this computer. Please keep only the "
            "interview app open."
        ),
    },
    reminder_other="Please keep to the interview's rules.",
    pair="{first} and {last}",
)

SPEECH = Speech(
    voice_language="en",
    backup_voice=None,
    hearing_language=None,
    backup_hearing_language=None,
)

ENGLISH = LanguagePack(
    code="en",
    locale=None,
    name="English",
    own_name="English",
    phrases=PHRASES,
    hearing=HEARING,
    speech=SPEECH,
    prompts=Prompts(),
)
