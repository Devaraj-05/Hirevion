"""What the AI says when no model is needed: greetings, transitions, acknowledgements, generated
and resume questions, follow-up and clarification templates, guardrail answers, recaps and the
close. Deterministic, so the plan never waits on a model and every fallback reads naturally.

Also the speech helpers: a pronunciation lexicon applied before text-to-speech (§42; captions
keep the written form) and the key terms that prime speech-to-text.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from hirevion_core.engine.skills import snippet
from hirevion_core.engine.state import InterviewState, ResumeHook
from hirevion_core.models.coding import LANGUAGE_NAMES

ACKS = (
    "Thanks.",
    "Got it, thank you.",
    "Okay, thanks for that.",
    "Thank you.",
    "Understood.",
    "I see, thank you.",
    "Alright, thanks.",
)

GENERATED: dict[str, tuple[str, ...]] = {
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
}

RESUME = {
    "projects": "Your resume mentions the project {label}: “{quote}”. "
    "What role did {skill} play in it, and what would you change if you built it again?",
    "positions": "Your resume says, from your time as {label}: “{quote}”. "
    "How did you use {skill} in that work?",
    "achievements": "You mentioned “{quote}”. How did {skill} help you get there, "
    "and what was the hardest part?",
    "skills": "Your resume lists {skill}: “{quote}”. "
    "Tell me about the most substantial thing you've built with it.",
}

PARTIAL = (
    "That covers part of it. Could you say more about {concepts}?",
    "Good start. How does {concepts} fit into your answer?",
)
PARTIAL_MENTIONED = (
    "You mentioned {term}. Could you say more about {concepts} as well?",
    "You brought up {term}. Where does {concepts} come in?",
)
PARTIAL_NO_CONCEPTS = "Could you go a little deeper on that, perhaps with a concrete example?"
NARROWER = (
    "Let's narrow it down: what do you know about {concept}?",
    "Let's try one part of it: how would you explain {concept}?",
)
"""After a weak answer, a smaller question on one expected concept (PRD §38's clarification),
never the same question in other words (owner, 2026-11-22)."""
DEEPER: dict[str, tuple[str, ...]] = {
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
}
"""One more question after a full answer (ADR-0109), about a thing the candidate named: why it, what
it costs, how it fails, how it grows."""
DEEPER_OPEN: dict[str, str] = {
    "why": "Why did you choose that way over the other ways you could have done it?",
    "trade_off": "What do you give up by doing it that way?",
    "failure": "How could that go wrong, and how would you notice?",
    "scale": "What would have to change if there were a hundred times more of it?",
}
"""The same, when nothing they named is on our lists."""

LEXICON: dict[str, str] = {
    "PostgreSQL": "Postgres Q L",
    "MySQL": "My S Q L",
    "NoSQL": "No sequel",
    "GraphQL": "Graph Q L",
    "nginx": "engine X",
    "NGINX": "engine X",
    "kubectl": "kube control",
    "k8s": "Kubernetes",
    "FastAPI": "Fast A P I",
    "gRPC": "G R P C",
    "CI/CD": "C I C D",
    "OAuth": "Oh Auth",
    "JWT": "J W T",
    "JSON": "Jason",
    "YAML": "Yamel",
    "SaaS": "Sass",
    "Django": "Jango",
    "PyTorch": "Pie Torch",
    "NumPy": "Num Pie",
    "C#": "C sharp",
    "C++": "C plus plus",
    "F#": "F sharp",
    ".NET": "dot net",
    "Node.js": "Node J S",
    "Next.js": "Next J S",
    "Vue.js": "View J S",
    "Vue": "View",
    "SQL": "S Q L",
    "AWS": "A W S",
    "GCP": "G C P",
    "SRE": "S R E",
    "regex": "rej ex",
}
_LEXICON = sorted(LEXICON, key=len, reverse=True)
_LEXICON_PATTERN = re.compile(
    "|".join(rf"(?<![\w.#+]){re.escape(term)}(?![\w#+])" for term in _LEXICON)
)


def pronounce(text: str) -> str:
    """`text` with technical terms spelled the way text-to-speech should say them."""
    return _LEXICON_PATTERN.sub(lambda match: LEXICON[match.group(0)], text)


def keyterms(state: InterviewState, limit: int = 50) -> list[str]:
    """Terms that prime speech-to-text: the skills, the job title, the languages the coding
    question may be answered in (people talk about them while they code) and the resume's hooks."""
    coding = [LANGUAGE_NAMES.get(one, one) for one in state.coding.languages]
    terms: list[str] = []
    for value in [
        *(s.name for s in state.skills),
        state.job.title,
        state.job.company,
        *(coding if state.coding.enabled else []),
    ]:
        if value and value.casefold() not in {term.casefold() for term in terms}:
            terms.append(value)
    for hook in state.resume:
        if hook.label and hook.label not in terms:
            terms.append(hook.label)
    return terms[:limit]


def _pick(options: Sequence[str], seed: int) -> str:
    return options[seed % len(options)]


def ack(seed: int) -> str:
    return _pick(ACKS, seed)


def _join(items: Sequence[str]) -> str:
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


def greeting(state: InterviewState, minutes: int) -> str:
    skills = _join([s.name for s in state.skills][:5])
    covers = f" We'll cover {skills}." if skills else ""
    return (
        f"Hello {state.candidate.first_name}, I'm the AI interviewer for the "
        f"{state.job.title} role at {state.job.company}. This interview takes about "
        f"{minutes} minutes.{covers} {WARNING} You can ask me to repeat a question, or say "
        "you need a moment, at any time."
    )


# Spoken once at the start (owner, 2026-11-21: "give a tight warning to the candidates"). What is
# recorded depends on the interview's policy, and the terms the candidate agreed to list it, so
# the warning names no device.
WARNING = (
    "Please note that this interview is monitored and recorded, as described in the terms you "
    "agreed to. Any outside help, other device or AI tool will be reported to the hiring team."
)


INTRODUCTION = "To start, could you briefly introduce yourself and the work you've done recently?"


def generated_question(skill: str, difficulty: str, index: int) -> str:
    options = GENERATED.get(difficulty) or GENERATED["medium"]
    return options[index % len(options)].format(skill=skill)


def resume_question(hook: ResumeHook) -> str:
    template = RESUME.get(hook.field, RESUME["achievements"])
    return template.format(
        label=hook.label or "on your resume", quote=snippet(hook.quote, 120), skill=hook.skill
    )


def partial_follow_up(missing: Sequence[str], seed: int, term: str | None = None) -> str:
    """`term`: a thing the candidate named, so the follow-up starts from their own words."""
    if not missing:
        return PARTIAL_NO_CONCEPTS
    concepts = _join(list(missing)[:2])
    if term is not None:
        return _pick(PARTIAL_MENTIONED, seed).format(term=term, concepts=concepts)
    return _pick(PARTIAL, seed).format(concepts=concepts)


def clarification(concept: str, seed: int) -> str:
    return _pick(NARROWER, seed).format(concept=concept)


def deeper(angle: str, seed: int, term: str | None = None) -> str:
    if term is None:
        return DEEPER_OPEN[angle]
    return _pick(DEEPER[angle], seed).format(term=term)


def repeat(question: str) -> str:
    return f"Of course. {question}"


def clarify(question: str) -> str:
    """A request to clarify the question gets it again, never a judgement (C8-14)."""
    return f"Sure, here it is again. {question}"


MOMENT = "Of course, take your time. Just start answering when you're ready."
DONT_KNOW = "That's alright, let's move on."
SKIPPED = "That's fine, let's move on."
NO_ANSWER = "I didn't catch an answer there. Let's move on."

# Requests that aren't an answer (ADR-0109): a short, true reply, and the question stays open.
HEARING = (
    "Yes, I can hear you. Go ahead whenever you're ready.",
    "I'm here, and I can hear you.",
)
IDENTITY = (
    "I'm an AI interviewer. People on the hiring team read the interview afterwards, and they make "
    "the decision. Go ahead whenever you're ready."
)
HINTS = (
    "There's no rush. Try thinking out loud, or start with a small example. The question was: "
    "{question}",
    "I can't give hints, but any part of it is a fine place to start. Here it is again. {question}",
    "Say whatever comes to mind first, or tell me to skip it and we'll move on.",
)
"""Neutral on purpose: none says what a good answer holds, or how the last try went."""
SCOPE = "You can choose what suits you. Just tell me what you're assuming."
COMPLAINT = "I hear you, and I'm sorry about that. We can carry on whenever you're ready."
ABUSE = "I'd like us to keep this respectful. We can carry on with the question when you're ready."
LANGUAGES = {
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
}
BACK_TO_QUESTION = "Now, back to the question. {question}"
NOTED = "Thank you, that's noted."
GO_AHEAD = "Of course, go ahead."

# Stopping (ADR-0109): asked once, kindly, because it can't be undone.
STOP_CONFIRM = "Of course. Just to be sure, would you like to stop the interview here?"
UNWELL_CONFIRM = (
    "I'm sorry you're not feeling well. We can stop here, and the team will be in touch about "
    "another time. Would you like to stop?"
)
STOP_ASK_AGAIN = "Would you like to stop here? You can say yes to stop, or no to carry on."
CARRY_ON = "Alright, let's carry on. {question}"

# Silence (ADR-0109).
SILENCE_NUDGE = "Take your time. Would you like me to repeat the question?"
SILENCE_REPEAT = "Here's the question again. {question}"
SILENCE_MICROPHONE = (
    "I can't hear you at the moment. Please check that your microphone is on and not muted."
)
SILENCE_LOST = "I didn't hear an answer to that one, so let's move on."
SILENCE_PAUSE = (
    "I still can't hear anything from you, so I'll wait here for a minute. Please check your "
    "microphone, then say hello when you're ready."
)
SILENCE_BACK = "Thanks, I can hear you now. {question}"
SILENCE_FINAL = "Take your time. Is there anything you'd like to ask?"
MICROPHONE_NOTICE = "We can't hear you. Check that your microphone is on and not muted."
TIMED_OUT = "We're out of time for that one, so let's move on."
OFF_TOPIC = "Let's keep to the question, please."
FEEDBACK = (
    "I can't tell you how you're doing during the interview. People on the hiring team read all of "
    "it afterwards, and they decide."
)
MANIPULATION = (
    "I can't share scores, answers or how you're doing during the interview, and I'll keep to "
    "the questions. Let's continue."
)


def coding_intro(minutes: int) -> str:
    """How the coding question is introduced (C8-11): where it is on the screen, that it's answered
    by voice too (ADR-0104) and how long it has; the code is never run (ADR-0033)."""
    return (
        "Next is a coding question. It's on your screen: write your answer in the code area, and "
        "talk me through your thinking as you go. Press Submit code when you're done. You have "
        f"{minutes} minutes. Your code won't be run; it's reviewed after the interview."
    )


CODING_RECEIVED = "Thanks, I have your code."
MORE_TIME = "We have some time left, so I have a few more questions."
FINAL_QUESTIONS = (
    "That's all my questions. Do you have any questions about the role or the process?"
)
FAQ_MORE = "Do you have any other questions?"
FAQ_MORE_AGAIN = (
    "Is there anything else you'd like to know?",
    "Anything else I can help with?",
)


def faq_more(asked: int) -> str:
    """The question after answering one of the candidate's: worded differently each time, so the
    interviewer never says the same sentence twice in a row."""
    if asked <= 1:
        return FAQ_MORE
    return FAQ_MORE_AGAIN[(asked - 2) % len(FAQ_MORE_AGAIN)]


FAQ_UNKNOWN = (
    "I don't have that information, but I'll pass your question on to the recruiting team so "
    "they can follow up."
)
RESUMED = "Welcome back. Let's pick up where we left off."
RECOVERED = "Sorry about that, we had a brief interruption on our side."
MISSED = "I think the connection dropped for a moment, so let me say that again."
GO_ON = "The connection dropped for a moment. I have what you said up to there, so please carry on."
VOICE_CUT = "Sorry, my voice cut out there. Let me say that again."


def recap(state: InterviewState) -> str:
    topic = f" We were talking about {state.current_topic}." if state.current_topic else ""
    return f"{RESUMED}{topic}"


def hint(question: str, asked: int) -> str:
    """The reply to a request for help: worded differently each time, never with any content."""
    return HINTS[min(asked, len(HINTS)) - 1].format(question=question)


def hearing(asked: int) -> str:
    return HEARING[asked % len(HEARING)]


def language_reply(code: str) -> str:
    name = LANGUAGES.get(code.split("-")[0].lower(), "English")
    return (
        f"This interview is set to {name}, so let's keep to {name}. Simple words are fine, and "
        "there's no rush."
    )


def time_left(seconds: int) -> str:
    minutes = round(seconds / 60)
    if minutes <= 1:
        return "We're nearly at the end."
    return f"We have about {minutes} minutes left."


def closing(state: InterviewState, reason: str) -> str:
    """The last words, by why the interview ends. Someone who stopped, isn't well or
    couldn't be heard isn't told that this was the interview's natural end."""
    name, company = state.candidate.first_name, state.job.company
    if reason == "candidate_ended":
        return (
            f"Alright, we'll stop here. Thank you for your time, {name}. The {company} team will "
            "be in touch."
        )
    if reason == "candidate_unwell":
        return (
            f"We'll stop here. Please take care of yourself, {name}. The {company} team will be in "
            "touch about another time. I hope you feel better soon."
        )
    if reason == "technical":
        return (
            f"I'm not able to hear you, {name}, so I'll end here. That can happen, and we'll tell "
            f"the team it was a sound problem. The {company} team will be in touch about what to "
            "do next."
        )
    lead = (
        "We've reached the end of our time."
        if reason == "time_up"
        else "That's the end of the interview."
    )
    return (
        f"{lead} Thank you for your time, {name}. The {company} team will review it and be in "
        "touch."
    )


_COVERED = "Your camera appears to be covered. Please make sure your face is visible."
_MISSING = "I can't see you on camera. Please stay in view of the camera."
_SOMEONE = "It looks like someone else may be with you. Please continue on your own."
_FOCUS = "Please keep the interview app in focus."
_DISPLAY = "Please use a single display for this interview."
_DEVICE = "Your camera or microphone seems to be disconnected. Please reconnect it."
_OWN_DEVICES = "Please use your computer's own camera and microphone."

# By nudge kind (the policy's names) and by the event's own lowercase name, which is the kind
# when the policy has no nudge for it. Every event that can be critical has its words here; the
# owner's run of 2026-12-02 heard the catch-all for CAPTURE_EXCLUDED_WINDOW (C8-14).
_REMINDERS = {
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
    "capture_excluded_window": "A window on your screen is hidden from the recording. Please "
    "close it.",
    "remote_session_detected": "This computer seems to be controlled remotely. Please end any "
    "remote session.",
    "client_integrity_warning": "The interview app reported a problem with this computer. "
    "Please keep only the interview app open.",
}


def proctor_reminder(kind: str) -> str:
    return _REMINDERS.get(kind, "Please keep to the interview's rules.")
