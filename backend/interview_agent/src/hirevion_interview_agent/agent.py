"""The AI interviewer (SP-09): a LiveKit Agents worker, dispatched explicitly per interview.

The voice pipeline is Deepgram speech-to-text and ElevenLabs text-to-speech through the LiveKit
plugins, each with the other vendor behind it (PRD §41, §42; `speech.py`, ADR-0113); the interview
engine decides every turn (no "one giant prompt", §34). Each
final transcript goes to the `Conductor`; the agent says what comes back and stops the
pipeline's own reply (`StopResponse`). The desktop sees `hv.state` (voice state, the question,
the time left) and sends `hv.control` (repeat, need a moment, done answering, and a gap in the
sound: `gaps.py`).

One agent per interview holds its Valkey lock; a replacement after a crash waits for the lock,
then resumes from the checkpoint with an apology and the open question again. When the
candidate drops out the agent stays in the room; when they come back it recaps. When they go quiet
it prompts them, step by step (`quiet.py`, ADR-0109).

Run it (with `uv run hv up --media` already running):
    uv run python -m hirevion_interview_agent.agent download-files   # once
    uv run python -m hirevion_interview_agent.agent dev
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from collections.abc import AsyncIterable, AsyncIterator, Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import UUID

from livekit import rtc
from livekit.agents import (
    NOT_GIVEN,
    Agent,
    AgentServer,
    AgentSession,
    CloseEvent,
    JobContext,
    MetricsCollectedEvent,
    ModelSettings,
    StopResponse,
    cli,
    llm,
    room_io,
    stt,
)
from livekit.agents.metrics import EOUMetrics, LLMMetrics, TTSMetrics
from livekit.agents.voice.events import (
    AgentStateChangedEvent,
    UserInputTranscribedEvent,
    UserStateChangedEvent,
)
from livekit.agents.voice.speech_handle import SpeechHandle
from redis.asyncio import Redis

from hirevion_core.ai import build_ai
from hirevion_core.ai.prices import PriceBook
from hirevion_core.ai.recorder import Recorder
from hirevion_core.ai.settings import load_ai_settings
from hirevion_core.db.session import create_database
from hirevion_core.engine.integrity import pace_of
from hirevion_core.engine.pace import SILENCE_SECONDS
from hirevion_core.engine.phrasing import keyterms
from hirevion_core.engine.pronunciation import Pronouncer
from hirevion_core.interview_languages import pack_for
from hirevion_core.interview_session.conductor import Conductor
from hirevion_core.interview_session.media import candidate_identity
from hirevion_core.observability import signals
from hirevion_core.proctoring.service import ProctorEngine
from hirevion_core.settings import load_core_settings

from .acks import Acknowledgements, acknowledges
from .bridge import (
    AUDIO_GAP,
    CONTROL_TOPIC,
    CONTROLS,
    HELP,
    STATE_TOPIC,
    InterviewBridge,
    Spoken,
    relay_nudges,
    state_message,
)
from .gaps import GapWatch
from .heard import Asked
from .late import TranscriptWatch
from .latency import LatencyCollector, TurnLatency
from .load import DRAIN_SECONDS, LOAD_THRESHOLD, session_load
from .lock import AgentLock
from .priority import favour_live_audio
from .quiet import SilenceWatch
from .settings import AgentSettings
from .speech import CONNECT, SpeechMeter, SpeechWatch, build_hearing, build_voice
from .turns import AudioTimeline, Said, SpeechLog, SpeechWindow, join, split
from .voices import Heard, VoiceWatch
from .warm import IDLE_RUNNERS, INITIALIZE_TIMEOUT_SECONDS, prewarm, start_telemetry

logger = logging.getLogger("hirevion.interview_agent")

TICK_SECONDS = 5.0
CODING_TICK_SECONDS = 1.0
QUIET_TICK_SECONDS = 1.0
VOICE_STATES = {"listening": "listening", "thinking": "thinking", "speaking": "speaking"}


def repo_env_file() -> Path | None:
    for parent in Path(__file__).resolve().parents:
        if (parent / "MASTER_IMPLEMENTATION_PLAN.md").exists():
            env = parent / ".env"
            return env if env.exists() else None
    return None


def load_settings() -> AgentSettings:
    # pydantic-settings fills the fields from the environment and _env_file; mypy only
    # sees the field-based __init__ that pydantic's dataclass transform declares.
    return AgentSettings(_env_file=repo_env_file())  # type: ignore[call-arg]


def build_turn_detection(settings: AgentSettings) -> Any:
    if settings.hv_turn_detection == "multilingual":
        from livekit.plugins.turn_detector.multilingual import MultilingualModel

        return MultilingualModel()
    if settings.hv_turn_detection == "inference":
        from livekit.agents import inference

        return inference.TurnDetector()
    return "vad"


def write_turn(path: Path | None, turn: TurnLatency) -> None:
    row = {
        "speech_id": turn.speech_id,
        "eou": turn.eou,
        "llm_ttft": turn.llm_ttft,
        "tts_ttfb": turn.tts_ttfb,
        "total": turn.total,
    }
    logger.info("turn latency %s", json.dumps(row))
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row) + "\n")


def job_ids(metadata: str) -> tuple[UUID, UUID]:
    """The interview and organisation the dispatch names (set by the API, never the client)."""
    data = json.loads(metadata or "{}")
    return UUID(str(data["interview_id"])), UUID(str(data["organization_id"]))


class Interviewer(Agent):
    """Hands every finished candidate turn to the engine, and never lets a model reply."""

    def __init__(
        self,
        bridge: InterviewBridge,
        speaker: Speaker,
        names: Sequence[str] = (),
        prepare: Callable[[str], str] = str,
    ) -> None:
        super().__init__(
            instructions="You are Hirevion's interviewer. The engine writes every reply."
        )
        self._bridge = bridge
        self._speaker = speaker
        self._names = names
        self._prepare = prepare

    async def on_user_turn_completed(
        self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage
    ) -> None:
        text = (new_message.text_content or "").strip()
        if text:
            await self._speaker.answered(text, new_message.transcript_confidence)
        else:
            self._speaker.no_words()
        raise StopResponse()

    async def stt_node(
        self, audio: AsyncIterable[rtc.AudioFrame], model_settings: ModelSettings
    ) -> AsyncIterator[stt.SpeechEvent]:
        """The pipeline's own recogniser; each transcript's time is noted on the way (Q60)."""
        timeline = AudioTimeline()
        events = Agent.default.stt_node(self, timeline.follow(audio), model_settings)
        async for event in events:
            passed, late = self._speaker.transcripts.passes(event)
            if passed is None:
                continue
            said = self._speaker.recognised(passed, timeline, late=late)
            if late:
                # Handed on, it would cut off the question that is being asked.
                if said is not None:
                    self._speaker.background(self._speaker.more(said))
                continue
            yield passed

    async def tts_node(
        self, text: AsyncIterable[str], model_settings: ModelSettings
    ) -> AsyncIterator[rtc.AudioFrame]:
        """Technical terms are respelled for the voice; captions keep the written text. A voice
        that breaks off after it has begun leaves the rest unsaid: the other vendor speaks only
        from the next thing on, so the question is asked again."""

        async def spoken() -> AsyncIterable[str]:
            voice = Pronouncer(self._names)
            async for chunk in text:
                if said := voice.feed(chunk):
                    yield self._prepare(said)
            if rest := voice.finish():
                yield self._prepare(rest)

        watch = self._speaker.watch
        failures: int | None = None
        async with contextlib.aclosing(
            Agent.default.tts_node(self, spoken(), model_settings)
        ) as frames:
            async for frame in frames:
                if failures is None and watch is not None:
                    failures = watch.voice_failures
                yield frame
        if watch is not None and failures is not None and watch.voice_failures > failures:
            self._speaker.background(self._speaker.voice_cut())


class Speaker:
    """Says the engine's turns in the room and keeps the desktop's `hv.state` current."""

    def __init__(
        self,
        ctx: JobContext,
        session: AgentSession[None],
        bridge: InterviewBridge,
        acks: Acknowledgements,
        watch: SpeechWatch | None = None,
    ) -> None:
        self._ctx = ctx
        self.watch = watch
        self.gaps = GapWatch()
        # The words heard so far are the answer when its final transcript is late.
        self.transcripts = TranscriptWatch(
            lambda: session.commit_user_turn(transcript_timeout=0.0, stt_flush_duration=0.0)
        )
        # The words whose final transcript is still on its way.
        self._saying: Said | None = None
        # When the candidate last stopped, until the interviewer makes a sound.
        self._silent_since: float | None = None
        self._session = session
        self._bridge = bridge
        self._acks = acks
        self._speech = SpeechWindow()
        self._said = SpeechLog()
        self.quiet = SilenceWatch(bridge)
        # The open question as it was asked, to know whether the candidate heard it.
        self._asked: Asked | None = None
        self._last: SpeechHandle | None = None
        self._turn = 0
        # One answer at a time: the next one may end while the last is still being worked on.
        self._answering = asyncio.Lock()
        # Their answer is being worked on; and it would be their turn, were it not for that.
        self._working = self._turn_waits = False
        # What waits to be said until the interviewer has finished what it is saying now.
        self._waiting: list[SpeechHandle] = []
        self._leaving = False  # the goodbye is being said, and nothing comes after it
        self._tasks: set[asyncio.Task[None]] = set()
        self.completed = asyncio.Event()

    def background(self, work: Any) -> None:
        """Runs `work` (a coroutine) without blocking the room's event callbacks."""
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def publish(self, state: dict[str, Any] | None) -> None:
        if state is None:
            return
        with contextlib.suppress(Exception):
            await self._ctx.room.local_participant.publish_data(
                json.dumps(state), reliable=True, topic=STATE_TOPIC
            )

    async def say(
        self, spoken: Spoken | None, *, to_silence: bool = False, at_once: bool = False
    ) -> None:
        """`at_once`: what is still being said is over. It ends only when this is ready to be
        said, or the candidate would have the turn for a moment."""
        if spoken is None:
            return
        before = self._last
        self.quiet.said(to_silence=to_silence)
        await self.publish(spoken.state)
        self._leaving = spoken.completed
        if spoken.text:
            handle = self._session.say(spoken.text, allow_interruptions=not spoken.completed)
            self._last = handle
            self._waits(handle)
            if at_once:
                self._stop(before)
            self._asking(spoken, handle)
            if spoken.completed:
                await handle.wait_for_playout()
        if spoken.completed:
            await self.publish({**spoken.state, "voice": "ended"})
            self.completed.set()

    def _waits(self, handle: SpeechHandle) -> None:
        """Notes that `handle` is still to be said, until it begins or is given up."""

        def over(_: SpeechHandle) -> None:
            if handle in self._waiting:
                self._waiting.remove(handle)
                self.background(self._their_turn_after_all())

        self._waiting.append(handle)
        handle.add_done_callback(over)

    async def _their_turn_after_all(self) -> None:
        """What kept the turn from the candidate is gone, and nothing was said."""
        if self._turn_waits and not self._working and not self._waiting:
            self._turn_waits = False
            await self.voice("listening")

    def _asking(self, spoken: Spoken, handle: SpeechHandle) -> None:
        """Notes the question `spoken` asks, unless it was heard before."""
        question = spoken.state.get("question")
        if question is None or question["text"] not in spoken.text:
            return
        known = self._asked if self._asked and self._asked.id == question["id"] else None
        if known is None or not known.done:
            shown_at = known.shown_at if known else datetime.now(UTC)
            self._asked = Asked(question["id"], question["text"], spoken.text, handle, shown_at)

    def user_state(self, event: UserStateChangedEvent) -> None:
        now = datetime.now(UTC)
        if event.new_state == "speaking":
            self._speech.speaking(now)
            self._silent_since = None
            self.quiet.candidate(True)
            self.gaps.candidate(True)
            self.transcripts.speaking(True)
            self.background(self._bridge.warm())
            self.background(self._bridge.candidate_speaking(True))
        elif event.old_state == "speaking":
            self._speech.stopped(now)
            self._silent_since = perf_counter() - SILENCE_SECONDS
            self.quiet.candidate(False)
            self.gaps.candidate(False)
            self.transcripts.speaking(False)
            self.background(self._bridge.candidate_speaking(False))

    def recognised(
        self, event: stt.SpeechEvent, timeline: AudioTimeline, *, late: bool = False
    ) -> Said | None:
        """Notes what the recogniser heard and when it was spoken. It must never stop the
        recogniser, so a transcript whose times can't be read simply has none. `late`: it adds to
        an answer already taken, so it isn't part of the next turn."""
        if event.type not in (
            stt.SpeechEventType.INTERIM_TRANSCRIPT,
            stt.SpeechEventType.FINAL_TRANSCRIPT,
        ):
            return None
        heard = event.alternatives[0] if event.alternatives else None
        if heard is None or not heard.text.strip():
            return None
        self.quiet.words()
        said = Said(heard.text, confidence=heard.confidence)
        try:
            if heard.end_time > 0:
                timeline.heard(heard.end_time)
                starts = [getattr(word, "start_time", None) for word in heard.words or ()]
                said = Said(
                    heard.text,
                    timeline.at(heard.start_time),
                    timeline.at(heard.end_time),
                    heard.confidence,
                    tuple(s for s in starts if isinstance(s, int | float)),
                )
        except Exception:
            logger.warning("A transcript's times couldn't be read", exc_info=True)
        if not late:
            final = event.type == stt.SpeechEventType.FINAL_TRANSCRIPT
            self._saying = None if final else said
            if final:
                self._said.heard(said, datetime.now(UTC))
        return said

    async def more(self, said: Said) -> None:
        """The words a late final transcript adds to the answer already taken."""
        async with self._answering:
            since = self._bridge.answers_since
            if said.started_at is None or since is None or said.started_at >= since:
                return  # it can't be told which question they are about
            await self._hear(said, timed=True, late=True)

    def no_words(self) -> None:
        """A turn the recogniser heard no words in: its sound starts no answer."""
        self._speech.clear()

    def agent_state(self, event: AgentStateChangedEvent) -> None:
        if event.new_state == "speaking":
            if self._silent_since is not None:
                signals().voice("first_sound", perf_counter() - self._silent_since)
                self._silent_since = None
            # Sound heard before the interviewer speaks again isn't the next answer's start.
            self._speech.clear()
            self._waiting = [one for one in self._waiting if one != self._session.current_speech]
        self.quiet.interviewer(event.new_state == "speaking")
        self.gaps.interviewer(event.new_state == "speaking")
        voice = VOICE_STATES.get(event.new_state)
        self._turn_waits = voice == "listening" and (self._working or bool(self._waiting))
        if self._turn_waits:
            # Only the acknowledgement was said, or something else before the next question. Told
            # that it's their turn, they would talk over the question.
            voice = "thinking"
        elif voice == "listening" and self._leaving:
            return  # the goodbye was said: it is nobody's turn, and "ended" is on its way
        if voice is not None:
            self.background(self.voice(voice))

    async def voice(self, voice: str) -> None:
        await self.publish(await self._bridge.voice(voice))  # type: ignore[arg-type]

    async def answered(self, text: str, confidence: float | None) -> None:
        rest, saying = self.transcripts.outstanding(), self._saying
        if rest and saying is not None and saying.text == rest:
            # The pipeline waits for the first of an answer's transcripts, not for its last.
            text = f"{text} {rest}"
            self._said.heard(saying, datetime.now(UTC))
        self._saying = None
        # From the answer's first speech to its last; speech from here on is the next answer's.
        started_at, ended_at = self._speech.take(datetime.now(UTC))
        parts = self._said.take(text)
        # One answer at a time: the next one may end while the last is still being worked on.
        async with self._answering:
            await self._answer(Said(text, started_at, ended_at, confidence), parts)

    async def _answer(self, whole: Said, parts: list[Said]) -> None:
        if not parts or any(part.started_at is None for part in parts):
            # Nobody knows when each word was spoken: it is all about the open question.
            starts = join(parts).starts if parts else ()
            await self._hear(replace(whole, starts=starts), timed=False)
            return
        before, after = split(parts, self._bridge.answers_since)
        if before is not None:
            # The last words of the answer before, slow to arrive: they join it, unthanked, and
            # the question they talked over is asked again.
            cut_off = after is None and self._asked is not None and self._asked.cut_off()
            await self._hear(before, timed=True, late=True, unheard=cut_off)
        if after is not None and not self.completed.is_set():
            await self._hear(after, timed=True)

    def _over_the_question(self, said: Said) -> bool:
        """Whether an answer was said over the open question before that was heard: it is more of
        the answer before. Only an answer: a request, or a wish to stop, is meant for us now. A
        coding question stays on the screen, and is answered while they think aloud."""
        asked, view = self._asked, self._bridge.last_view
        if asked is None or self._bridge.coding is not None or self._bridge.confirming:
            return False
        if view is None or view.question is None or view.question.id != asked.id:
            return False
        if not acknowledges(said.text) or asked.heard(lambda: datetime.now(UTC), said.started_at):
            return False
        if not asked.handle.interrupted:
            asked.handle.interrupt()  # what is left of it is asked again
        return True

    async def _hear(
        self, said: Said, *, timed: bool, late: bool = False, unheard: bool = False
    ) -> None:
        if not late and self._over_the_question(said):
            late = unheard = True
        # A short acknowledgement covers an answer's analysis (master plan §6.8's latency path).
        # Someone thinking aloud while they code is left to it (ADR-0104).
        acknowledged = (
            not late
            and self._bridge.coding is None
            and not self._bridge.confirming
            and not self._bridge.helped
            and acknowledges(said.text)
        )
        if acknowledged:
            self._turn += 1
            phrase = self._acks.pick(self._turn)
            audio = self._acks.audio(phrase)
            self._waits(
                self._session.say(
                    phrase, audio=NOT_GIVEN if audio is None else audio, add_to_chat_ctx=False
                )
            )
        self.quiet.working(True)
        self._working = True
        began = perf_counter()
        spoken: Spoken | None = None
        try:
            spoken = await self._bridge.heard(
                said.text,
                started_at=said.started_at,
                ended_at=said.ended_at,
                confidence=said.confidence,
                acknowledged=acknowledged,
                pace=pace_of(said.starts),
                timed=timed,
                unheard=unheard,
            )
        finally:
            self.quiet.working(False)
            self._working = False
            if spoken is None or not spoken.text:
                await self._their_turn_after_all()
        signals().voice("thinking", perf_counter() - began)
        await self.say(spoken)

    async def ended_elsewhere(self) -> None:
        view = self._bridge.last_view
        if view is not None:
            await self.publish({**state_message(view), "voice": "ended"})
        self.completed.set()

    async def recap(self) -> None:
        self.gaps.answered()
        self._asked = None  # it is asked again
        await self.say(await self._bridge.recap())

    async def gap(self, seconds: float) -> None:
        """The connection was gone for `seconds` and is back, without anyone leaving the room."""
        if self.completed.is_set() or self._answering.locked():
            return  # a reply is on its way, and says what comes next
        answer = self.gaps.over(seconds)
        if answer is None or (answer == "go_on" and self._bridge.coding is not None):
            return  # code is written, not spoken: nothing of it was lost
        if answer == "missed":
            self._start_again()
        await self.say(await self._bridge.again(answer, seconds))

    async def voice_cut(self) -> None:
        """The voice broke off in the middle of something: the other vendor asks again."""
        if self.completed.is_set() or self._answering.locked():
            return
        self._start_again()
        await self.say(await self._bridge.again("voice_cut"))

    def _start_again(self) -> None:
        """What is being said, or was just said, didn't reach the candidate."""
        self._asked = None
        self._stop(self._last)

    def _stop(self, handle: SpeechHandle | None) -> None:
        if handle is not None and not handle.done() and handle.allow_interruptions:
            handle.interrupt()

    async def moved_on(self) -> None:
        """They submitted their code: what is still being said about it is over."""
        await self.say(await self._bridge.moved_on(), at_once=True)

    async def silence(self) -> None:
        await self.say(await self.quiet.check(), to_silence=True)

    async def control(self, action: str) -> None:
        if action == "done_answering":
            self._session.commit_user_turn()
            return
        if action == HELP:
            await self.say(await self._bridge.tick())
            return
        await self.say(await self._bridge.control(action))


async def entrypoint(ctx: JobContext) -> None:
    settings = load_settings()
    core = load_core_settings()
    interview_id, organization_id = job_ids(ctx.job.metadata)
    db = create_database(core, "app")
    redis = Redis.from_url(core.valkey_url())
    ai = build_ai(load_ai_settings(), db)
    lock = AgentLock(redis, interview_id, owner=ctx.job.id)
    conductor = Conductor(
        db, redis, llm=ai.llm, origin=f"agent:{ctx.job.id}", silence=settings.silence()
    )
    bridge = InterviewBridge(
        conductor, organization_id, interview_id, job_id=ctx.job.id, warm=ai.warm
    )

    metering: list[SpeechMeter] = []

    async def cleanup() -> None:
        await lock.release()
        for meter in metering:
            await meter.write()
        await ai.aclose()
        await redis.aclose()
        await db.dispose()

    ctx.add_shutdown_callback(cleanup)
    # The interview's last voice latencies, before the job's process may stop (ADR-0069).
    ctx.add_shutdown_callback(lambda: asyncio.to_thread(start_telemetry().flush))
    if not await lock.acquire():
        ctx.shutdown(reason="another agent holds this interview")
        return
    state = await conductor.load_state(organization_id, interview_id)
    if state is None or state.ended:
        ctx.shutdown(reason="the interview isn't running")
        return

    await ctx.connect()
    # What it speaks and expects to hear, by the language the interview is held in (ADR-0161).
    pack = pack_for(state.language)
    voice = build_voice(settings, pack=pack)
    hearing = build_hearing(settings, keyterms(state), pack=pack)
    watch = SpeechWatch(voice, hearing)
    ai_settings = load_ai_settings()
    meter = SpeechMeter(
        Recorder(db, PriceBook.of(ai_settings), ai_settings),
        organization_id,
        interview_id,
        voice,
        hearing,
        pack,
    )
    metering.append(meter)
    session: AgentSession[None] = AgentSession(
        vad=ctx.proc.userdata["vad"],
        stt=hearing,
        tts=voice,
        conn_options=CONNECT,
        turn_handling={
            "turn_detection": build_turn_detection(settings),
            "endpointing": {
                "min_delay": settings.hv_endpointing_min_delay + pack.speech.turn_seconds
            },
            # "adaptive" interruption sends audio to LiveKit Cloud; keep interview audio local.
            "interruption": {"mode": "vad"},
        },
    )
    acks = Acknowledgements(pack.phrases.acknowledgements)
    speaker = Speaker(ctx, session, bridge, acks, watch)
    # Made while the greeting plays, so the first answer's acknowledgement is ready, and with a
    # voice of its own, whose failures can't close the session.
    spare = build_voice(settings, pack=pack)
    spare.on("metrics_collected", meter.spoke)
    speaker.background(acks.prepare(spare))
    collector = LatencyCollector()
    written: set[str] = set()
    metrics_file = Path(settings.hv_metrics_file) if settings.hv_metrics_file else None

    @session.on("metrics_collected")
    def on_metrics(event: MetricsCollectedEvent) -> None:
        metric = event.metrics
        if isinstance(metric, EOUMetrics) and metric.speech_id:
            collector.record(metric.speech_id, "eou", metric.end_of_utterance_delay)
            signals().voice("eou", metric.end_of_utterance_delay)
            signals().voice("stt", metric.transcription_delay)  # the transcript's lag (PRD §96)
        elif isinstance(metric, LLMMetrics) and metric.speech_id:
            collector.record(metric.speech_id, "llm_ttft", metric.ttft)
            signals().voice("llm_ttft", metric.ttft)
        elif isinstance(metric, TTSMetrics) and metric.speech_id:
            collector.record(metric.speech_id, "tts_ttfb", metric.ttfb)
            signals().voice("tts_ttfb", metric.ttfb)
        for turn in collector.completed():
            if turn.speech_id not in written:
                written.add(turn.speech_id)
                write_turn(metrics_file, turn)

    voices = VoiceWatch()
    proctor = ProctorEngine(db, redis)

    async def another_voice(heard: Heard) -> None:
        try:
            await proctor.detected(
                organization_id,
                interview_id,
                event="ADDITIONAL_SPEAKER_DETECTED",
                started_at=datetime.fromtimestamp(heard.at, UTC),
                duration_ms=0,
                details={"speakers": heard.speakers, "words": heard.words},
                snapshot=None,
                source="audio",
                ongoing=False,
            )
        except Exception:
            logger.exception("Another voice in interview %s couldn't be recorded", interview_id)

    @session.on("user_input_transcribed")
    def on_transcribed(event: UserInputTranscribedEvent) -> None:
        if not event.is_final:
            return
        heard = voices.heard(event.speaker_id, event.transcript, at=event.created_at)
        if heard is not None:
            speaker.background(another_voice(heard))

    session.on("user_state_changed", speaker.user_state)
    session.on("agent_state_changed", speaker.agent_state)

    @session.on("error")
    def on_error(event: Any) -> None:
        # §33's Error: speech recognition or synthesis failed; the plugins retry and fall back.
        logger.warning("Voice pipeline error in interview %s: %s", interview_id, event)
        speaker.background(speaker.voice("error"))

    @session.on("close")
    def on_close(event: CloseEvent) -> None:
        ctx.shutdown(reason=f"session closed: {event.reason}")

    returning = {"away": False}

    @ctx.room.on("data_received")
    def on_data(packet: rtc.DataPacket) -> None:
        if packet.topic != CONTROL_TOPIC:
            return
        try:
            message = json.loads(packet.data.decode("utf-8"))
            action = str(message.get("action"))
        except (ValueError, UnicodeDecodeError, AttributeError):
            return
        if action in (*CONTROLS, HELP):
            speaker.background(speaker.control(action))
        elif action == AUDIO_GAP and isinstance(message.get("seconds"), int | float):
            speaker.background(speaker.gap(float(message["seconds"])))

    @ctx.room.on("connection_quality_changed")
    def on_quality(participant: rtc.Participant, quality: Any) -> None:
        if participant.identity != candidate_identity(UUID(state.candidate.id)):
            return
        seconds = speaker.gaps.quality(lost=quality == rtc.ConnectionQuality.QUALITY_LOST)
        if seconds is not None and not returning["away"]:
            speaker.background(speaker.gap(seconds))

    @ctx.room.on("participant_disconnected")
    def on_left(participant: rtc.RemoteParticipant) -> None:
        if participant.identity == candidate_identity(UUID(state.candidate.id)):
            returning["away"] = True
            speaker.quiet.present(False)

    @ctx.room.on("participant_connected")
    def on_joined(participant: rtc.RemoteParticipant) -> None:
        if (
            participant.identity == candidate_identity(UUID(state.candidate.id))
            and returning["away"]
        ):
            returning["away"] = False
            speaker.quiet.present(True)
            speaker.background(speaker.recap())

    await session.start(
        agent=Interviewer(
            bridge,
            speaker,
            names=[state.candidate.first_name],
            prepare=pack.speech.prepare,
        ),
        room=ctx.room,
        room_options=room_io.RoomOptions(
            participant_identity=candidate_identity(UUID(state.candidate.id)),
            # Stay through an interruption: the candidate may come back under the resume policy.
            close_on_disconnect=False,
            # Answers come only from speech here and from the API; no chat input.
            text_input=False,
        ),
    )
    await speaker.say(await bridge.begin())

    async def clock() -> None:
        # Time limits, the end of the interview's time, and endings decided elsewhere (the
        # desktop's "end interview", the scheduler, a recruiter). One failed tick isn't fatal.
        while not speaker.completed.is_set():
            # Submitted code is answered at once, not at the next tick.
            await asyncio.sleep(CODING_TICK_SECONDS if bridge.coding else TICK_SECONDS)
            if lock.lost.is_set():
                speaker.completed.set()
                return
            try:
                await speaker.moved_on()
                await speaker.say(await bridge.tick())
                if not speaker.completed.is_set() and await bridge.ended():
                    await speaker.ended_elsewhere()
            except Exception:
                logger.exception("Interview %s: the clock's tick failed", interview_id)

    async def quiet() -> None:
        # Prompts someone who has gone quiet, and moves on (ADR-0109). It asks the engine only
        # when something is due, so a second's look costs nothing.
        while not speaker.completed.is_set():
            await asyncio.sleep(QUIET_TICK_SECONDS)
            try:
                await speaker.silence()
            except Exception:
                logger.exception("Interview %s: a prompt to silence failed", interview_id)

    ticking = asyncio.create_task(clock())
    prompting = asyncio.create_task(quiet())
    recording_use = asyncio.create_task(meter.keep_writing())
    # Proctoring nudges (SP-14) reach the desktop as `hv.state` notices, from this agent.
    nudging = asyncio.create_task(relay_nudges(redis, bridge, speaker.publish, speaker.completed))
    await speaker.completed.wait()
    ticking.cancel()
    prompting.cancel()
    speaker.transcripts.close()
    nudging.cancel()
    recording_use.cancel()
    ctx.shutdown(reason="interview complete" if not lock.lost.is_set() else "lock lost")


def main() -> None:
    # The worker runs jobs in threads in development: live audio runs before background work.
    favour_live_audio()
    start_telemetry()
    settings = load_settings()
    if settings.hv_turn_detection == "multilingual":
        # The model runs in an inference process that the worker only starts for plugins
        # imported before it starts.
        import livekit.plugins.turn_detector.multilingual  # noqa: F401
    # Explicit dispatch only: the API sends this agent to an interview's room by name.
    os.environ.setdefault("LIVEKIT_AGENT_NAME", settings.hv_agent_name)
    server = AgentServer(
        ws_url=settings.livekit_url,
        api_key=settings.livekit_api_key,
        api_secret=settings.livekit_api_secret.get_secret_value(),
        setup_fnc=prewarm,
        num_idle_processes=IDLE_RUNNERS,
        initialize_process_timeout=INITIALIZE_TIMEOUT_SECONDS,
        load_fnc=session_load(settings.hv_agent_max_sessions),
        load_threshold=LOAD_THRESHOLD,
        drain_timeout=DRAIN_SECONDS,
    )
    server.rtc_session(entrypoint)
    cli.run_app(server)


if __name__ == "__main__":
    main()
