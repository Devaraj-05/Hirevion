"""What words mean, as far as a table can say (ADR-0109): different forms of a word and common
synonyms count as the same, so "we memoised it" covers *caching* and "work from home" is asked of
the *remote work* FAQ. No model and no network: the live interview can't wait for either.

It also tells an explanation from a list of keywords (`structure`): the fallback judge must not
be won over by an answer that only names things (product audit Q62).

An answer in another language is first read word for word into English (`gloss`, ADR-0161), so one
table of meanings serves them all.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache

from hirevion_core.interview_languages import gloss

# Each line is one meaning; its first word stands for all. A phrase (more than one word) is
# looked for before the text is split into words.
_GROUPS = """
cache: caching, memoize, memoise, memoization, memoisation, memo
latency: response time, slowness, delay, lag
throughput: requests per second, rps, qps, transactions per second
index: indices, indexing
replica: replication, replicate, standby, follower
shard: sharding, partition, partitioning
queue: message broker, broker, message bus
retry: retries, try again, tries again, trying again, tried again, reattempt
timeout: time out, time limit, deadline
maximum: max, upper limit, upper bound, ceiling, at most, no more than
idempotent: idempotency, idempotence, same result twice
transaction: atomic, atomicity
isolation: read committed, repeatable read, serializable, serialisable
deadlock: lock ordering, waiting on each other
lock: locking, mutex, semaphore
concurrency: concurrent, parallel, parallelism, multithreading, multi-threaded, simultaneous
thread: threading, threads
async: asynchronous, non-blocking, event loop, coroutine
pool: pooling, connection pool
monitor: monitoring, observability, metric, dashboard, alert, telemetry
log: logging, logs
trace: tracing, distributed tracing
test: testing, unit test, integration test, regression test
deploy: deployment, release, rollout, ship
container: docker, containerize, containerise
orchestration: kubernetes, k8s
scale: scaling, scalable, scalability, horizontal, autoscaling, grow
load balancer: load balancing, balance the load, reverse proxy
failover: fail over, high availability, redundancy, redundant
backup: restore, recovery, snapshot
encrypt: encryption, encrypted, tls, ssl
auth: authentication, authenticate, login, sign in, oauth, jwt
permission: authorization, authorisation, access control, rbac, role based
validate: validation, sanitize, sanitise, sanitization, input check
injection: sql injection, parameterized, parameterised, prepared statement
exception: error handling, try except, try catch, raise, throw
garbage: garbage collection, garbage collector, gc, free memory
memory: ram, footprint
leak: memory leak
complexity: big o, time complexity, runtime cost
hash: hashing, hash map, hash table, dictionary, dict, hashmap
list: array, arraylist
immutable: immutability, cannot change, can't be changed, can't change
mutable: mutability, can change, modify in place
inherit: inheritance, subclass, extends
interface: abstraction, protocol class
inject: dependency injection, inversion of control
decouple: decoupling, loose coupling, loosely coupled
consistent: consistency, eventual consistency, in sync
stale: staleness, outdated, out of date
expire: expiry, expiration, ttl, time to live
evict: eviction, lru, least recently used
invalidate: invalidation, bust the cache
normalize: normalization, normalise, normalisation, normal form
denormalize: denormalization, denormalise, duplicate data
join: joins, inner join, left join
query plan: explain analyze, explain plan, execution plan
backoff: back off, exponential backoff, wait longer
jitter: randomize, randomise, random delay
circuit breaker: breaker, stop calling
rate limit: rate limiting, throttle, throttling
batch: batching, bulk, in groups
stream: streaming, streams
page: pagination, paginate, cursor, offset
version: versioning, versions
migrate: migration, migrations
rollback: roll back, revert, undo
branch: branching
review: code review, pull request, merge request
refactor: refactoring, clean up the code, restructure
measure: profile, profiling, benchmark, benchmarking
decorator: wrapper, wraps
generator: yield, lazy, lazily
closure: enclosing scope, captured variable
render: rendering, re-render
state: useState, store
accessible: accessibility, a11y, screen reader
component: components
virtual: virtualization, virtualisation, vm
network: networking
dns: name resolution
firewall: security group
secret: secrets, vault, credentials
backlog: queue depth, consumer lag
duplicate: duplicates, dedupe, deduplicate, deduplication
overfit: overfitting, memorise the training data, memorize the training data
regularize: regularization, regularisation, dropout, weight decay
"""

_STOPWORD_TEXT = """
a an and are as at be been being but by can could do does did for from get got had has have how
i if in into is it its just let like may me might more most my no not of on or our out over
please should so some such tell than that the their them then there these they this those to too
us very was we were what when where which while who whom why will with would you your yours about
any also am anything know want wondering question questions ask because he she his her him up
down off again only own same both each few other here again under once during before after above
below between through until than now well really quite actually basically yeah yes okay ok um uh
"""
STOPWORDS = frozenset(_STOPWORD_TEXT.split())
_IRREGULAR = {
    "indices": "index",
    "indexes": "index",
    "matrices": "matrix",
    "queries": "query",
    "ran": "run",
    "running": "run",
    "written": "write",
    "wrote": "write",
    "built": "build",
    "sent": "send",
    "kept": "keep",
    "chose": "choose",
    "chosen": "choose",
    "broke": "break",
    "broken": "break",
    "data": "data",
    "process": "process",
    "processes": "process",
    "access": "access",
    "class": "class",
    "classes": "class",
    "redis": "redis",
    "kubernetes": "kubernetes",
    "postgres": "postgresql",
    "js": "javascript",
    "ts": "typescript",
}
_WORD = re.compile(r"[a-z0-9][a-z0-9+#]*(?:\.[a-z]+)?")
# "it'll" and "don't" are one spoken word each, and never a term.
_CONTRACTION = re.compile(r"\b(\w+)'(?:s|re|ll|ve|d|m|t)\b")


def plain(text: str) -> str:
    """`text` on one line, with a typographic apostrophe read as a plain one."""
    return " ".join(text.replace("\u2019", "'").split())


def root(word: str) -> str:
    """The word without its ending: caching, cached and caches are all `cach`."""
    word = word.lower()
    if word in _IRREGULAR:
        return _IRREGULAR[word]
    for suffix, back in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", ""), ("ly", "")):
        if word.endswith(suffix) and len(word) - len(suffix) + len(back) > 2:
            if suffix == "s" and word.endswith("ss"):
                break
            word = word[: len(word) - len(suffix)] + back
            break
    if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "aeiouls":
        word = word[:-1]
    if len(word) > 3 and word.endswith("e"):
        word = word[:-1]
    return word


def _table() -> tuple[dict[str, str], list[tuple[re.Pattern[str], str]]]:
    single: dict[str, str] = {}
    phrases: list[tuple[str, str]] = []
    for line in _GROUPS.strip().splitlines():
        head, _, rest = line.partition(":")
        name = head.strip()
        canon = name.replace(" ", "_")
        for word in [name, *(part.strip() for part in rest.split(","))]:
            if " " in word or "-" in word or "'" in word:
                phrases.append((word.lower(), canon))
            elif word:
                single.setdefault(root(word), canon)
    phrases.sort(key=lambda pair: -len(pair[0]))
    return single, [
        (re.compile(rf"\b{re.escape(p).replace('-', '[- ]?')}s?\b"), canon) for p, canon in phrases
    ]


_SINGLE, _PHRASES = _table()


@lru_cache(maxsize=4096)
def concepts(text: str) -> frozenset[str]:
    """The meanings in `text`: its words without their endings, synonyms made one, small words
    left out."""
    folded = plain(gloss(text)).lower()
    found: set[str] = set()
    for pattern, canon in _PHRASES:
        if pattern.search(folded):
            found.add(canon)
            folded = pattern.sub(" ", folded)
    folded = _CONTRACTION.sub(" ", folded)
    for word in _WORD.findall(folded):
        if word in STOPWORDS or (len(word) < 2 and not word.isdigit()):
            continue
        stem = root(word)
        found.add(_SINGLE.get(stem, stem))
    return frozenset(found)


def covers(text: str, concept: str) -> bool:
    """Whether `text` speaks of `concept`: at least half of the concept's meanings are in it."""
    wanted = concepts(concept)
    if not wanted:
        return concept.casefold().strip() in gloss(text).casefold()
    return len(wanted & concepts(text)) >= max(1, (len(wanted) + 1) // 2)


def overlap(text: str, others: Iterable[str]) -> frozenset[str]:
    """The meanings `text` shares with any of `others`."""
    wanted: set[str] = set()
    for other in others:
        wanted |= concepts(other)
    return frozenset(concepts(text) & wanted)


# An explanation or a list?

_FUNCTION_TEXT = """
use used using make makes made need needs keep keeps want wants take takes put go goes come
comes give gives see look start stop means mean one two first second next always never often
usually sometimes maybe think guess believe say said every all many much less little new old
then than still even though although however instead else rather since unless whether without
within against across around per via it's don't doesn't didn't can't won't i'm i'd we'd i've
we've that's there's you'd you'll they're wasn't isn't
"""
_FUNCTION_WORDS = STOPWORDS | frozenset(_FUNCTION_TEXT.split())
_RELATION_TEXT = """
because since so therefore then if when while until unless although though however instead
rather otherwise means mean causes cause makes make lets prevents avoids ensures leads depends
than whereas which that after before without by first finally
"""
RELATIONS = frozenset(_RELATION_TEXT.split())
PROSE_FUNCTION_SHARE = 0.25
"""Everyday speech is 40 to 55 % small words; a list of terms has next to none."""
PROSE_UNIQUE_SHARE = 0.35
STRUCTURE_WORDS = 8
"""Fewer words than this say too little to tell."""


@dataclass(frozen=True, slots=True)
class Structure:
    words: int
    function_share: float
    relations: int
    unique_share: float

    @property
    def prose(self) -> bool:
        """Whether the text reads as sentences rather than as a pile of keywords."""
        if self.words < STRUCTURE_WORDS:
            return True
        return (
            self.function_share >= PROSE_FUNCTION_SHARE
            and self.relations >= 1
            and self.unique_share >= PROSE_UNIQUE_SHARE
        )


def structure(text: str) -> Structure:
    found = re.findall(r"[\w'+#.-]*\w[\w'+#-]*", plain(gloss(text)).lower())
    count = len(found)
    if not count:
        return Structure(0, 0.0, 0, 0.0)
    return Structure(
        words=count,
        function_share=sum(1 for w in found if w in _FUNCTION_WORDS) / count,
        relations=sum(1 for w in found if w in RELATIONS),
        # A long answer naturally repeats itself, so only its first stretch is looked at.
        unique_share=len(set(found[:120])) / min(count, 120),
    )


def nearest(text: str, choices: Sequence[Sequence[str]]) -> tuple[int, frozenset[str]] | None:
    """Which of `choices` (each a group of texts) `text` is closest to in meaning, with what they
    share; None when nothing is shared. The first wins a tie, so the result never wavers."""
    best: tuple[int, frozenset[str]] | None = None
    for index, group in enumerate(choices):
        shared = overlap(text, group)
        if shared and (best is None or len(shared) > len(best[1])):
            best = (index, shared)
    return best
