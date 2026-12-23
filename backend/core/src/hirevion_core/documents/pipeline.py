"""The document pipeline (PRD §12, §13 and §14; master plan §6.6), run by the `documents` consumer:

    uploaded → scanning → extracting → (ocr) → parsing → parsed      (or quarantined / failed)

- **Job descriptions:** text, sections, then the JD extraction and the job's embedding.
- **Resumes:** text (OCR for images and pages without a text layer), safety flags, PII masking,
  the resume parse, then the candidate and its application. Exact copies of a resume already
  parsed reuse it, with no AI call.
- **Archives (ZIP):** opened with size and ratio limits, then each entry becomes a resume
  document of its own, scanned before it is read.

Each step saves its status in its own transaction, so the processing view shows progress. An
outage (scanner or AI) leaves the document where it stopped and re-raises, so the consumer tries
again later; a bad file ends `failed` with a reason, and an infected one `quarantined`.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, replace
from typing import Any
from uuid import UUID
from weakref import WeakValueDictionary

from sqlalchemy import func, select

from hirevion_core.ai import AiServices
from hirevion_core.ai.types import (
    AiBudgetExceeded,
    AiContext,
    AiError,
    AiOutputInvalid,
    AiRequestError,
)
from hirevion_core.ai.vectors import StoredVector, keep, stored
from hirevion_core.candidates import dedupe, intelligence, profiles, search
from hirevion_core.candidates.resumes import resume_profile
from hirevion_core.db.session import Database
from hirevion_core.documents import archive, hidden, ocr, pii
from hirevion_core.documents.files import DocumentRejected, sniff
from hirevion_core.documents.intake import CONTENT_TYPES, BlobStore, queue
from hirevion_core.documents.jd import extract_jd
from hirevion_core.documents.languages import detect_language
from hirevion_core.documents.originals import english_text
from hirevion_core.documents.resume import ResumeResult, parse_resume
from hirevion_core.documents.scan import Scanner
from hirevion_core.documents.sections import detect, normalise
from hirevion_core.documents.text import ExtractedText, extract, needs_ocr
from hirevion_core.ids import uuid7
from hirevion_core.jobs import jobs
from hirevion_core.jobs.taxonomy import resolve_skills
from hirevion_core.models import Candidate, Document, Job, JobSkill
from hirevion_core.observability import signals
from hirevion_core.screening import passages
from hirevion_core.storage.paths import BlobPath

log = logging.getLogger(__name__)

# How much of a document's text is embedded (the start says the most).
EMBED_CHARACTERS = 8_000
IMAGE_KINDS = ("png", "jpeg", "tiff")


@dataclass(frozen=True, slots=True)
class DocumentServices:
    db: Database
    blobs: BlobStore
    scanner: Scanner
    ai: AiServices
    scan: bool = True
    # Whether an archive's entries are queued for the consumer; the evaluation, which runs the
    # pipeline itself, turns it off.
    queue_entries: bool = True


@dataclass(frozen=True, slots=True)
class _Claimed:
    """What the pipeline needs of a document, read when it starts on it."""

    id: UUID
    kind: str
    job_id: UUID | None
    blob_path: str | None
    sha256: str | None
    pasted: str | None
    created_by: UUID | None
    flags: dict[str, Any]
    reading: dict[str, Any] | None


async def _set(
    services: DocumentServices, organization_id: UUID, document_id: UUID, **values: Any
) -> None:
    async with services.db.tenant(organization_id) as session:
        document = await session.get_one(Document, document_id)
        for name, value in values.items():
            setattr(document, name, value)


async def _fail(
    services: DocumentServices, organization_id: UUID, document_id: UUID, code: str
) -> None:
    await _set(
        services, organization_id, document_id, status="failed", error_code=code, reading=None
    )


async def _embed(
    services: DocumentServices, organization_id: UUID, purpose: str, text: str, ref: str
) -> StoredVector:
    context = AiContext(organization_id=organization_id, purpose=purpose, input_refs={"ref": ref})
    result = await services.ai.embeddings.embed(context, [text[:EMBED_CHARACTERS]])
    return StoredVector(result.vectors[0], result.model)


async def _claim(
    services: DocumentServices, organization_id: UUID, document_id: UUID
) -> _Claimed | None:
    async with services.db.tenant(organization_id) as session:
        document = await session.get(Document, document_id)
        if document is None or document.status in ("parsed", "quarantined"):
            return None
        document.attempts += 1
        document.status = "scanning" if document.blob_path else "extracting"
        return _Claimed(
            document.id,
            document.kind,
            document.job_id,
            document.blob_path,
            document.sha256,
            document.text,
            document.created_by,
            dict(document.flags),
            document.reading,
        )


async def _scanned(
    services: DocumentServices, organization_id: UUID, claimed: _Claimed, blob_path: str
) -> bytes | None:
    """The file, once it's known to be clean; None when it was quarantined instead."""
    path = BlobPath(organization_id, blob_path)
    data = await services.blobs.get(path)
    # An archive isn't scanned whole: each entry becomes a document, scanned before it's read,
    # so one infected file doesn't sink the rest of a batch.
    if services.scan and claimed.kind != "archive":
        verdict = await services.scanner.scan(data)  # ScanUnavailable: retried later
        if not verdict.clean:
            quarantine = f"quarantine/{blob_path.rsplit('/', 1)[-1]}"
            await services.blobs.put(
                BlobPath(organization_id, quarantine), data, "application/octet-stream"
            )
            # The row moves to the quarantined copy before the original goes, so a crash in
            # between leaves a document that can still be found, not one pointing at nothing.
            await _set(
                services,
                organization_id,
                claimed.id,
                status="quarantined",
                blob_path=quarantine,
                flags={"signature": verdict.signature},
            )
            await services.blobs.delete(path)
            return None
    return data


_reading: WeakValueDictionary[tuple[UUID, str], asyncio.Lock] = WeakValueDictionary()


@asynccontextmanager
async def _alone(organization_id: UUID, claimed: _Claimed) -> AsyncIterator[None]:
    """One copy of a resume at a time. An agency's ZIP holds the same file twice, and since
    several are read at once (ADR-0132) both would be paid for; the second waits and takes the
    first one's result."""
    if claimed.kind != "resume" or not claimed.sha256:
        yield
        return
    key = (organization_id, claimed.sha256)
    lock = _reading.get(key)
    if lock is None:
        lock = _reading[key] = asyncio.Lock()
    async with lock:
        yield


async def process_document(
    services: DocumentServices, organization_id: UUID, document_id: UUID
) -> None:
    claimed = await _claim(services, organization_id, document_id)
    if claimed is None:
        return
    async with _alone(organization_id, claimed):
        await _process(services, organization_id, claimed)


async def _process(services: DocumentServices, organization_id: UUID, claimed: _Claimed) -> None:
    if (
        claimed.kind == "resume"
        and claimed.sha256
        and await _reuse_copy(services, organization_id, claimed, claimed.sha256)
    ):
        return
    if claimed.kind == "resume" and claimed.reading and claimed.pasted:
        # A try before this one got as far as the text: it isn't scanned, read or paid for again.
        await _parse_resume(
            services, organization_id, claimed, claimed.pasted, claimed.flags, claimed.reading
        )
        return

    if claimed.blob_path is None:
        extracted = ExtractedText(claimed.pasted or "", 1, (claimed.pasted or "",))
    else:
        data = await _scanned(services, organization_id, claimed, claimed.blob_path)
        if data is None:
            return
        if claimed.kind == "archive":
            await _expand(services, organization_id, claimed, data)
            return
        await _set(services, organization_id, claimed.id, status="extracting")
        try:
            extracted, ocr_confidence = await _read(services, organization_id, claimed, data)
        except DocumentRejected as error:
            await _fail(services, organization_id, claimed.id, error.code)
            signals().upload_failed("document", error.code)  # the file itself was refused
            return
        except (AiOutputInvalid, AiRequestError):
            await _fail(services, organization_id, claimed.id, "ocr-failed")
            return
        except AiBudgetExceeded:
            await _fail(services, organization_id, claimed.id, "budget-exceeded")
            return
        if claimed.kind == "resume" and ocr_confidence is not None:
            extracted = _with_confidence(extracted, ocr_confidence)

    if claimed.kind == "jd":
        await _process_jd(services, organization_id, claimed, extracted)
    else:
        await _process_resume(services, organization_id, claimed, extracted)


# Reading files


@dataclass(frozen=True, slots=True)
class _OcrExtracted(ExtractedText):
    ocr_confidence: float | None = None


def _with_confidence(extracted: ExtractedText, confidence: float) -> ExtractedText:
    return _OcrExtracted(
        extracted.text,
        extracted.pages,
        extracted.page_texts,
        extracted.hidden,
        extracted.metadata,
        confidence,
    )


async def _read(
    services: DocumentServices, organization_id: UUID, claimed: _Claimed, data: bytes
) -> tuple[ExtractedText, float | None]:
    """The file's text, with OCR for images and for pages without a text layer (resumes and,
    since C8-23, job descriptions)."""
    kind = sniff(data) or "unknown"
    purpose = ocr.JD_PURPOSE if claimed.kind == "jd" else ocr.PURPOSE
    if kind in IMAGE_KINDS:
        await _set(services, organization_id, claimed.id, status="ocr")
        read = await ocr.read(
            services.ai, organization_id, data, kind, document_id=claimed.id, purpose=purpose
        )
        pages = tuple(read.page_texts[number] for number in sorted(read.page_texts))
        return ExtractedText("\f".join(pages), len(pages), pages), read.confidence
    extracted = await asyncio.to_thread(extract, data, kind)
    missing = needs_ocr(extracted.page_texts) if kind == "pdf" else []
    if not missing:
        return extracted, None
    await _set(services, organization_id, claimed.id, status="ocr")
    read = await ocr.read(
        services.ai, organization_id, data, "pdf", missing, document_id=claimed.id, purpose=purpose
    )
    pages = tuple(
        read.page_texts.get(number, text)
        for number, text in enumerate(extracted.page_texts, start=1)
    )
    filled = ExtractedText(
        "\f".join(pages), extracted.pages, pages, extracted.hidden, extracted.metadata
    )
    return filled, read.confidence


# Job descriptions


async def _process_jd(
    services: DocumentServices, organization_id: UUID, claimed: _Claimed, raw: ExtractedText
) -> None:
    text, zero_width = normalise(raw.text)
    if not text:
        await _fail(services, organization_id, claimed.id, "no-text")
        return
    sections = [section.name for section in detect(text)]
    await _set(
        services,
        organization_id,
        claimed.id,
        status="parsing",
        text=text,
        pages=raw.pages,
        flags={"hidden_characters": zero_width},
    )
    try:
        result = await extract_jd(services.ai.llm, organization_id, text, document_id=claimed.id)
        vector = await _embed(services, organization_id, "jd.embed", text, str(claimed.id))
    except (AiOutputInvalid, AiRequestError):
        await _fail(services, organization_id, claimed.id, "ai-failed")
        return
    except AiBudgetExceeded:
        await _fail(services, organization_id, claimed.id, "budget-exceeded")
        return

    extraction = result.extraction
    async with services.db.tenant(organization_id) as session:
        required = await resolve_skills(session, [s.name for s in extraction.required_skills])
        preferred = await resolve_skills(session, [s.name for s in extraction.preferred_skills])
        soft = await resolve_skills(session, [s.name for s in extraction.soft_skills])

        def skills(items: list[Any], resolved: list[Any]) -> list[dict[str, Any]]:
            """The taxonomy's spelling of each skill, once, with its quote and whether it's a
            gate (and, for soft skills, its importance)."""
            out: list[dict[str, Any]] = []
            seen: set[str] = set()
            for item, skill in zip(items, resolved, strict=True):
                if skill is None or skill.name.lower() in seen:
                    continue
                seen.add(skill.name.lower())
                entry = {
                    "name": skill.name,
                    "skill_id": str(skill.skill_id) if skill.skill_id else None,
                    "quote": item.quote,
                    "mandatory": item.mandatory,
                }
                if hasattr(item, "importance"):
                    entry["importance"] = item.importance
                out.append(entry)
            return out

        document = await session.get_one(Document, claimed.id)
        document.status = "parsed"
        document.error_code = None
        document.extraction = {
            **extraction.model_dump(mode="json"),
            "required_skills": skills(extraction.required_skills, required),
            "preferred_skills": skills(extraction.preferred_skills, preferred),
            "soft_skills": skills(extraction.soft_skills, soft),
            "dropped": result.dropped,
            "truncated": result.truncated,
            "sections": sections,
            "model": result.model,
        }
        job = await session.get(Job, document.job_id) if document.job_id else None
        if job is not None and job.embedding is None:
            keep(job, vector)
        # A job made from this file fills itself in (C8-23); any other waits for review.
        await jobs.fill_imported_job(session, document)


# Resumes


def profile_text(profile: dict[str, Any]) -> str:
    """What a candidate's embedding is computed from: their work, never their name or contact."""
    lines: list[str] = []
    summary = profile.get("summary")
    if isinstance(summary, dict):
        lines.append(str(summary.get("value") or ""))
    lines.append("Skills: " + ", ".join(str(s.get("name")) for s in profile.get("skills") or []))
    for position in profile.get("positions") or []:
        lines.append(" ".join(str(position.get(key) or "") for key in ("title", "company")))
    for item in profile.get("projects") or []:
        lines.append(" ".join(str(item.get(key) or "") for key in ("name", "description")))
    for item in profile.get("education") or []:
        lines.append(" ".join(str(item.get(key) or "") for key in ("degree", "field")))
    return "\n".join(line.strip() for line in lines if line.strip())


def _masked_pages(pages: tuple[str, ...]) -> list[str]:
    """Each page as the AI will read it: normalised, instructions taken out, identity masked."""
    return [pii.mask(hidden.redact(normalise(page)[0])[0]).text for page in pages]


async def _process_resume(
    services: DocumentServices, organization_id: UUID, claimed: _Claimed, raw: ExtractedText
) -> None:
    text, zero_width = normalise(raw.text)
    if not text:
        await _fail(services, organization_id, claimed.id, "no-text")
        return
    # The flags describe what the AI would read, so they are found in the normalised text: an
    # instruction split by a zero-width character is still an instruction.
    flags = hidden.inspect(replace(raw, text=text), zero_width=zero_width)
    confidence = raw.ocr_confidence if isinstance(raw, _OcrExtracted) else None
    if confidence is not None and confidence < ocr.LOW_CONFIDENCE:
        flags["low_ocr_confidence"] = round(confidence, 2)
    text, removed = hidden.redact(text)
    if removed:
        flags["injection_removed"] = removed
    masked = await asyncio.to_thread(pii.mask, text)
    page_texts = await asyncio.to_thread(_masked_pages, raw.page_texts) or [masked.text]
    flags = {**flags, "pii": masked.counts}
    reading = {"pages": page_texts}
    language = detect_language(masked.text)
    await _set(
        services,
        organization_id,
        claimed.id,
        text=masked.text,
        pages=raw.pages,
        language=language.code if language else None,
        flags=flags,
        reading=reading,
    )
    await _parse_resume(services, organization_id, claimed, masked.text, flags, reading)


async def _parse_resume(
    services: DocumentServices,
    organization_id: UUID,
    claimed: _Claimed,
    text: str,
    flags: dict[str, Any],
    reading: dict[str, Any],
) -> None:
    """From the masked text to the person's record. Each answer of the AI is kept as it comes:
    a vendor that refuses the next call, or a worker that dies, doesn't cost it again."""
    await _set(services, organization_id, claimed.id, status="parsing")
    try:
        if parsed := reading.get("parsed"):
            result = ResumeResult(parsed["profile"], parsed["dropped"], parsed["model"])
        else:
            result = await parse_resume(
                services.ai.llm, organization_id, text, reading["pages"], document_id=claimed.id
            )
            await _set(
                services, organization_id, claimed.id, reading={**reading, "parsed": asdict(result)}
            )
        vector = await _embed(
            services,
            organization_id,
            "resume.embed",
            profile_text(result.profile) or text,
            str(claimed.id),
        )
    except (AiOutputInvalid, AiRequestError):
        await _fail(services, organization_id, claimed.id, "ai-failed")
        return
    except AiBudgetExceeded:
        await _fail(services, organization_id, claimed.id, "budget-exceeded")
        return
    about = {name: value for name, value in flags.items() if name != "pii"}
    await _save_resume(services, organization_id, claimed.id, result, about, vector, text)
    await _keep_passages(services, organization_id, claimed.id, result.profile)


async def _keep_passages(
    services: DocumentServices, organization_id: UUID, document_id: UUID, profile: dict[str, Any]
) -> None:
    """The resume's passages for semantic retrieval (C8-38, ADR-0096), embedded once, after the
    parse is saved. A failure leaves the parse as it is: matching embeds them when it needs them."""
    cut = passages.resume_passages(profile)
    if not cut:
        return
    try:
        made = await passages.embed_resume(services.ai, organization_id, cut, document_id)
    except AiError as error:
        log.warning("resume passages not embedded for %s: %s", document_id, type(error).__name__)
        return
    async with services.db.tenant(organization_id) as session:
        await passages.save(session, organization_id, cut, made, document_id=document_id)


async def _save_resume(
    services: DocumentServices,
    organization_id: UUID,
    document_id: UUID,
    result: ResumeResult,
    flags: dict[str, Any],
    vector: StoredVector,
    text: str,
) -> None:
    async with services.db.tenant(organization_id) as session:
        document = await session.get_one(Document, document_id)
        # Worked out once, as of the upload, for every job to read (C8-36, ADR-0094).
        worked_out = await intelligence.build(
            session, result.profile, as_of=document.created_at.date()
        )
        # Before the profile, which puts what the resume says into the search.
        document.extraction = {
            **result.profile,
            "dropped": result.dropped,
            "sections": [section.name for section in detect(text)],
            "model": result.model,
            "intelligence": worked_out,
        }
        if english := english_text(result.profile):
            document.extraction = {**document.extraction, "english": english}
        await profiles.build(session, document, result, flags=flags, embedding=vector)
        document.status = "parsed"
        document.error_code = None
        document.reading = None
        # The resume keeps its own embedding: a job ranks on the resume uploaded to it (C8-23).
        keep(document, vector)


async def _reuse_copy(
    services: DocumentServices, organization_id: UUID, claimed: _Claimed, sha256: str
) -> bool:
    """An exact copy of a resume already parsed takes its result; True when there was one."""
    async with services.db.tenant(organization_id) as session:
        copy = await dedupe.parsed_copy(session, sha256)
        if copy is None or copy.id == claimed.id or copy.candidate_id is None:
            return False
        document = await session.get_one(Document, claimed.id)
        if document.candidate_id not in (None, copy.candidate_id):
            # The same file sent in by somebody else (ADR-0151) is read again, for their record.
            return False
        candidate = await session.get_one(Candidate, copy.candidate_id)
        extraction = dict(copy.extraction or {})
        # Worked out again: "present" means this copy's upload, not the first one's.
        extraction["intelligence"] = await intelligence.build(
            session, resume_profile(copy) or {}, as_of=document.created_at.date()
        )
        document.text, document.pages, document.extraction = copy.text, copy.pages, extraction
        document.language = copy.language
        keep(document, stored(copy))
        document.flags = {**copy.flags, "duplicate_of": str(copy.id)}
        await profiles.one_at_a_time(session, organization_id)
        await profiles.ensure_application(session, document, candidate)
        document.status, document.error_code, document.reading = "parsed", None, None
        # The same words, so the same passages: no AI call (C8-38).
        await passages.copy(session, source=copy.id, target=document.id)
        await session.flush()
        await search.refresh(session, candidate.id)
    return True


# Archives


async def _expand(
    services: DocumentServices, organization_id: UUID, claimed: _Claimed, data: bytes
) -> None:
    """Each resume in the ZIP becomes a document of its own, queued in turn."""
    try:
        contents = await asyncio.to_thread(archive.entries, data)
    except DocumentRejected as error:
        await _fail(services, organization_id, claimed.id, error.code)
        signals().upload_failed("document", error.code)  # the file itself was refused
        return
    async with services.db.tenant(organization_id) as session:
        done = await session.scalar(
            select(func.count()).select_from(Document).where(Document.parent_id == claimed.id)
        )
    if not done:  # a retry after a crash doesn't expand twice
        children = []
        for entry in contents.entries:
            child_id = uuid7()
            key = f"jobs/{claimed.job_id}/resumes/{child_id}.{entry.kind}"
            await services.blobs.put(
                BlobPath(organization_id, key), entry.data, CONTENT_TYPES[entry.kind]
            )
            children.append((child_id, key, entry))
        async with services.db.tenant(organization_id) as session:
            for child_id, key, entry in children:
                child = Document(
                    id=child_id,
                    organization_id=organization_id,
                    kind="resume",
                    job_id=claimed.job_id,
                    parent_id=claimed.id,
                    filename=entry.name[:255],
                    content_type=CONTENT_TYPES[entry.kind],
                    size=len(entry.data),
                    sha256=hashlib.sha256(entry.data).hexdigest(),
                    blob_path=key,
                    status="uploaded",
                    created_by=claimed.created_by,
                )
                session.add(child)
                await session.flush()
                if services.queue_entries:
                    await queue(session, child)
    await _set(
        services,
        organization_id,
        claimed.id,
        status="parsed",
        error_code=None,
        flags={"entries": len(contents.entries), "skipped": contents.skipped},
    )


# Jobs' embeddings


def job_profile_text(job: Job, skills: list[JobSkill]) -> str:
    """What a job's embedding is computed from once its profile is applied."""
    lines = [
        job.title,
        "Skills: " + ", ".join(skill.name for skill in skills),
        *job.responsibilities,
        *job.qualifications,
        *job.domain,
        job.description,
    ]
    return "\n".join(line for line in lines if line)


async def embed_job(services: DocumentServices, organization_id: UUID, job_id: UUID) -> None:
    async with services.db.tenant(organization_id) as session:
        job = await session.get(Job, job_id)
        if job is None:
            return
        skills = list(
            (
                await session.scalars(
                    select(JobSkill).where(JobSkill.job_id == job_id).order_by(JobSkill.position)
                )
            ).all()
        )
        text = job_profile_text(job, skills)
    vector = await _embed(services, organization_id, "job.embed", text, str(job_id))
    async with services.db.tenant(organization_id) as session:
        job = await session.get(Job, job_id)
        if job is not None:
            keep(job, vector)


async def handle_event(
    services: DocumentServices, organization_id: UUID, payload: dict[str, Any]
) -> None:
    """One `documents` stream event: process a document, or re-embed a job."""
    action = payload.get("action", "process")
    if action == "process":
        await process_document(services, organization_id, UUID(payload["document_id"]))
    elif action == "embed-job":
        await embed_job(services, organization_id, UUID(payload["job_id"]))


async def give_up(
    services: DocumentServices, organization_id: UUID, payload: dict[str, Any]
) -> None:
    """After the last retry: the document is marked failed, so it can be retried by hand."""
    if payload.get("action", "process") == "process":
        async with services.db.tenant(organization_id) as session:
            document = await session.get(Document, UUID(payload["document_id"]))
            if document is not None and document.status not in ("parsed", "quarantined"):
                document.status, document.error_code = "failed", "retries-exhausted"
