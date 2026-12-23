"""What a list leaves out. A vector, a parsed profile or a resume's text is many times the size of
the row a page shows, and a page has up to a hundred (ADR-0132). Reading one of them from a row
loaded this way is an error, not a silent second query."""

from __future__ import annotations

from sqlalchemy.orm import defer

from hirevion_core.models.candidate import Candidate
from hirevion_core.models.document import Document
from hirevion_core.models.job import Job

LISTED_CANDIDATE = (
    defer(Candidate.embedding, raiseload=True),
    defer(Candidate.profile, raiseload=True),
)
LISTED_DOCUMENT = (
    defer(Document.embedding, raiseload=True),
    defer(Document.extraction, raiseload=True),
    defer(Document.reading, raiseload=True),
    defer(Document.text, raiseload=True),
)
LISTED_JOB = (defer(Job.embedding, raiseload=True),)
