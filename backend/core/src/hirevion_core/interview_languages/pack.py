"""What a language needs for an interview to be held in it (ADR-0161): every sentence the
interviewer says, what it recognises in the candidate's words, the voice and the hearing, and
what the prompts are told. `Phrases` and `Hearing` have no defaults: a pack that lacks a sentence
or a pattern can't be made, so nothing falls back to English in the middle of an interview.

The engine decides what to say and when; the words come from here. `docs/localisation.md` says
how a language is added, and `tests/languages` holds what every pack must pass.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from hirevion_core.interview_languages.text import snippet

if TYPE_CHECKING:
    from hirevion_core.engine.state import InterviewState, ResumeHook


def digits(number: int) -> str:
    return str(number)


def _pick(options: Sequence[str], seed: int) -> str:
    return options[seed % len(options)]


@dataclass(frozen=True, slots=True, kw_only=True)
class Phrases:
    """Every sentence the interviewer can say in one language. Words in braces are filled in by
    the engine: names, skills, questions and numbers."""

    # Greeting and opening
    greeting_text: str
    """{name}, {title}, {company}, {minutes}, {covers} and {warning}."""
    covers: str
    warning: str
    """What is recorded depends on the interview's policy, and the terms the candidate agreed to
    list it, so the warning names no device (owner, 2026-11-21)."""
    introduction: str
    invitation: str
    """A sentence in the invitation email, which is in English; empty for English itself."""
    nameless: str
    """Said in place of a first name when there is none."""

    # Acknowledgements: neutral, never whether an answer was correct ("Right." told the owner
    # his answer was right, 2026-11-21).
    acks: tuple[str, ...]
    acknowledgements: tuple[str, ...]
    """The short ones the agent plays from prepared audio."""

    # Questions the engine writes itself
    generated: Mapping[str, tuple[str, ...]]
    resume: Mapping[str, str]
    resume_label: str
    """Stands in for a project or a post without a name."""
    resume_follow_ups: Mapping[str, str]
    """What to ask next after one of `resume`, by how the answer went: they suit any project."""
    partial: tuple[str, ...]
    partial_mentioned: tuple[str, ...]
    partial_no_concepts: str
    narrower: tuple[str, ...]
    """After a weak answer, a smaller question on one expected concept (PRD §38's clarification),
    never the same question in other words (owner, 2026-11-22)."""
    deeper_mentioned: Mapping[str, tuple[str, ...]]
    """One more question after a full answer (ADR-0109), about a thing the candidate named: why
    it, what it costs, how it fails, how it grows."""
    deeper_open: Mapping[str, str]
    """The same, when nothing they named is on our lists."""

    # The way from one question to the next. {term} is one of ours; {skill} is where the
    # interview goes next. None says how an answer was.
    first: tuple[str, ...]
    switch: tuple[str, ...]
    switch_mentioned: tuple[str, ...]
    """The first names no skill: it is used when the term is the skill."""
    pick_up: tuple[str, ...]
    same: tuple[str, ...]
    easier: tuple[str, ...]
    """Before an easier question. It isn't called easier: that would say how the last one went."""
    leaving: tuple[str, ...]
    coming_back: tuple[str, ...]

    # Requests that aren't an answer (ADR-0109): a short, true reply; the question stays open.
    repeat_text: str
    clarify_text: str
    once_more_text: str
    moment: str
    dont_know: str
    dont_know_leaving: str
    skipped: str
    skipped_leaving: str
    no_answer: str
    hearing_you: tuple[str, ...]
    identity: str
    hints: tuple[str, ...]
    """Neutral on purpose: none says what a good answer holds, or how the last try went."""
    scope: str
    complaint: str
    abuse: str
    back_to_question: str
    noted: str
    go_ahead: str
    off_topic: str
    feedback: str
    manipulation: str
    language_names: Mapping[str, str]
    language_set: str
    """The honest answer to "can we do this in ...?": {language} is the interview's own."""
    language_asked: str
    """The same, naming the {asked} language they would have liked."""
    nearly_over: str
    minutes_left: str

    # Stopping (ADR-0109): asked once, kindly, because it can't be undone.
    stop_confirm: str
    unwell_confirm: str
    stop_ask_again: str
    carry_on: str

    # Silence (ADR-0109)
    silence_nudge: str
    silence_repeat: str
    silence_microphone: str
    silence_lost: str
    silence_pause: str
    silence_back: str
    silence_final: str
    microphone_notice: str
    timed_out: str

    # The coding question (C8-11): where it is on the screen, that it's answered by voice too
    # (ADR-0104) and how long it has.
    coding_intro_text: str
    coding_received: str
    more_time: str

    # The candidate's own questions
    final_questions: str
    faq_more_text: str
    faq_more_again: tuple[str, ...]
    faq_unknown: str
    faq_lead: str
    """Said before an answer the company wrote in another language than the interview's."""

    # Coming back, and gaps in the sound
    resumed: str
    recap_topic: str
    recovered: str
    missed: str
    go_on: str
    voice_cut: str

    # While a person helps the candidate (ADR-0116)
    waiting_for_help: str
    help_carry_on: str
    help_time_up: str

    # The last words, by why the interview ends. Someone who stopped, isn't well or couldn't be
    # heard isn't told that this was the interview's natural end.
    closings: Mapping[str, str]
    """`candidate_ended`, `candidate_unwell`, `technical`, `time_up` and `finished`, with {name}
    and {company}."""

    # What the rules of the interview ask for, by nudge kind (the policy's names) and by the
    # event's own lowercase name, which is the kind when the policy has no nudge for it.
    reminders: Mapping[str, str]
    reminder_other: str

    # How the language puts things together
    pair: str
    """`{first} and {last}`."""
    number: Callable[[int], str] = digits
    bare_terms: bool = False
    """Leaves out the English article of a term ("a message queue")."""

    def join(self, items: Sequence[str]) -> str:
        items = [i for i in items if i]
        if len(items) <= 1:
            return "".join(items)
        return self.pair.format(first=", ".join(items[:-1]), last=items[-1])

    def term(self, text: str) -> str:
        return re.sub(r"^(?:an?|the) ", "", text) if self.bare_terms else text

    def ack(self, seed: int) -> str:
        return _pick(self.acks, seed)

    def greeting(self, state: InterviewState, minutes: int) -> str:
        skills = self.join([s.name for s in state.skills][:5])
        return self.greeting_text.format(
            name=state.candidate.first_name,
            title=state.job.title,
            company=state.job.company,
            minutes=self.number(minutes),
            covers=self.covers.format(skills=skills) if skills else "",
            warning=self.warning,
        )

    def generated_question(self, skill: str, difficulty: str, index: int) -> str:
        return _pick(self.generated_for(difficulty), index).format(skill=skill)

    def generated_for(self, difficulty: str) -> tuple[str, ...]:
        return self.generated.get(difficulty) or self.generated["medium"]

    def resume_question(self, hook: ResumeHook) -> str:
        template = self.resume.get(hook.field, self.resume["achievements"])
        return template.format(
            label=hook.label or self.resume_label, quote=snippet(hook.quote, 120), skill=hook.skill
        )

    def partial_follow_up(self, missing: Sequence[str], seed: int, term: str | None = None) -> str:
        """`term`: a thing the candidate named, so the follow-up starts from their own words."""
        if not missing:
            return self.partial_no_concepts
        concepts = self.join(list(missing)[:2])
        if term is not None:
            return _pick(self.partial_mentioned, seed).format(
                term=self.term(term), concepts=concepts
            )
        return _pick(self.partial, seed).format(concepts=concepts)

    def clarification(self, concept: str, seed: int) -> str:
        return _pick(self.narrower, seed).format(concept=concept)

    def deeper(self, angle: str, seed: int, term: str | None = None) -> str:
        if term is None:
            return self.deeper_open[angle]
        return _pick(self.deeper_mentioned[angle], seed).format(term=self.term(term))

    def repeat(self, question: str) -> str:
        return self.repeat_text.format(question=question)

    def clarify(self, question: str) -> str:
        """A request to clarify the question gets it again, never a judgement (C8-14)."""
        return self.clarify_text.format(question=question)

    def once_more(self, question: str) -> str:
        return self.once_more_text.format(question=question)

    def hint(self, question: str, asked: int) -> str:
        """The reply to a request for help: worded differently each time, never any content."""
        return self.hints[min(asked, len(self.hints)) - 1].format(question=question)

    def hearing(self, asked: int) -> str:
        return _pick(self.hearing_you, asked)

    def language_reply(self, language: str, asked: str | None = None) -> str:
        """`language`: the interview's own; `asked`: the code of the one they named, if any."""
        own = self.language_names.get(language.split("-")[0].lower(), language)
        wanted = self.language_names.get(asked or "")
        if wanted is None or wanted == own:
            return self.language_set.format(language=own)
        return self.language_asked.format(language=own, asked=wanted)

    def time_left(self, seconds: int) -> str:
        minutes = round(seconds / 60)
        if minutes <= 1:
            return self.nearly_over
        return self.minutes_left.format(minutes=self.number(minutes))

    def coding_intro(self, minutes: int) -> str:
        return self.coding_intro_text.format(minutes=self.number(minutes))

    def faq_more(self, asked: int) -> str:
        """The question after answering one of the candidate's: worded differently each time, so
        the interviewer never says the same sentence twice in a row."""
        if asked <= 1:
            return self.faq_more_text
        return _pick(self.faq_more_again, asked - 2)

    def recap(self, state: InterviewState) -> str:
        if not state.current_topic:
            return self.resumed
        return f"{self.resumed} {self.recap_topic.format(topic=state.current_topic)}"

    def closing(self, state: InterviewState, reason: str) -> str:
        text = self.closings.get(reason) or self.closings["finished"]
        return text.format(name=state.candidate.first_name, company=state.job.company)

    def proctor_reminder(self, kind: str) -> str:
        return self.reminders.get(kind, self.reminder_other)


Pattern = re.Pattern[str]


@dataclass(frozen=True, slots=True, kw_only=True)
class Hearing:
    """What a candidate's words ask of the interviewer, in one language. `engine.intents` tries
    these in its own order; an answer is the default, so each has to be plain."""

    fold: Callable[[str], str]
    """The form of a text the patterns are written for."""
    letters: Pattern | None
    """A letter of the language's own script; None for one written in Latin letters."""

    filler: frozenset[str]
    manipulation: Pattern
    stop: Pattern
    not_stopping: Pattern
    unwell: Pattern
    no_more: Pattern
    abuse: Pattern
    complaint: Pattern
    language: Pattern
    """Asks for another language, or says that this one is hard."""
    languages: Mapping[str, Pattern]
    """The languages they may name, by code."""
    feedback: Pattern
    clarify: Pattern
    hearing: Pattern
    repeat: Pattern
    identity: Pattern
    time_left: Pattern
    moment: Pattern
    dont_know: Pattern
    hint: Pattern
    skip: Pattern
    scope: Pattern
    carry_on: Pattern
    cannot_carry_on: Pattern
    ready: Pattern
    not_yet: Pattern
    yes: Pattern
    no: Pattern

    # The candidate's questions about the job (`engine.faq`).
    job_topics: Mapping[str, Pattern]
    job_sure: Pattern
    """Words that belong to the job in any interview."""
    job_scope: Pattern
    """The job named beside something wider: "is this role remote?"."""
    asks: Pattern
    has_one: Pattern

    # The output guard (`engine.guardrails`)
    forbidden: Pattern
    """What no question may say: scores, praise, or that an answer was right."""
    protected: Mapping[str, Pattern] = field(default_factory=dict)
    """Protected parts of a life, beside the English ones of `protected_topics`."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Speech:
    """The voice and the hearing in one language. The vendors' own documentation says which
    languages a model has; the sources and dates are in ADR-0161."""

    voice_language: str
    """The language the first voice (ElevenLabs) is told to speak."""
    backup_voice: str | None
    """Deepgram's voice for this language; None: the one in the settings (English)."""
    hearing_language: str | None
    """What Deepgram is told to expect; None: the one in the settings (English). `multi` is
    speech that switches languages in the middle of a sentence."""
    backup_hearing_language: str | None
    backup_hearing_also: tuple[str, ...] = ()
    """What else may be heard, for the second recogniser."""
    endpointing_ms: int | None = None
    """How much silence ends a piece of speech for the recogniser; None: the plugin's."""
    turn_seconds: float = 0.0
    """Added to the pause that ends a turn: people search for a word longer in some languages
    than in others."""
    prepare: Callable[[str], str] = str
    """A last change to what the voice is given: numbers in words."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Prompts:
    """What a model is told besides its usual prompt; empty for English, which the prompts are
    written for."""

    analyse: str = ""
    follow_up: str = ""
    plan: str = ""
    critic: str = ""
    coding: str = ""
    translate: str = ""
    evaluate: str = ""


OWN_WORDS = 0.25
"""The least part of a sentence's words in a language's own script: the rest may be technical."""
_AFTER_LATIN = 0x250


@dataclass(frozen=True, slots=True, kw_only=True)
class LanguagePack:
    code: str
    """`hi`: what a template and the scheduling keep."""
    locale: str | None
    """The candidate's texts for this language; None: the organisation's own (English)."""
    name: str
    own_name: str
    phrases: Phrases
    hearing: Hearing
    speech: Speech
    prompts: Prompts
    closed_question: Pattern | None = None
    """A question that yes or no answers; None: `interviews.quality` has the rule (English)."""
    gloss: Callable[[str], str] = str
    """A rough English reading of an answer, word for word, for the rules that weigh words when
    no model can (`engine.meaning`). Never shown and never evidence."""

    def written_in(self, text: str) -> bool:
        """Whether `text` is in this language, technical words aside. Words are counted, not
        letters: "REST API और GraphQL API में क्या difference है?" is Hindi, although most of its
        letters are Latin. No text is in two languages at once."""
        words = [word for word in text.split() if any(c.isalpha() for c in word)]
        if self.hearing.letters is None:
            own = sum(all(ord(c) < _AFTER_LATIN for c in word if c.isalpha()) for word in words)
            return own > (1 - OWN_WORDS) * len(words) or not words
        own = sum(1 for word in words if self.hearing.letters.search(word))
        return own >= OWN_WORDS * len(words)
