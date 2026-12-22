"""How the interviewer gets from one question to the next (ADR-0109; product audit Q3, Q5): short,
varied and neutral, and able to pick up a thing the candidate named.

What they said is never echoed as it is. A term is only ever repeated from a list we own: the
interview's skills, its questions' concepts and the everyday vocabulary of engineering below. So
nothing personal, rude or mis-heard can come back out of the interviewer's mouth, and "You
mentioned caching" is a fact, not a judgement.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

from hirevion_core.engine.meaning import plain
from hirevion_core.engine.state import InterviewState
from hirevion_core.protected_topics import about_the_person, protected_topic

TERM_WORDS = 4
TERM_LENGTH = 40

# Terms by what may be asked of them: a system part can grow or fail; an idea in code can go
# wrong. "a|b" says the first when either is heard.
_SYSTEM = """
caching|cache|caches|cached
load balancing|load balancer
a message queue|message queue|message queues|message broker
Kafka
RabbitMQ
Redis
PostgreSQL|postgres
MySQL
MongoDB
Elasticsearch
Kubernetes|k8s
microservices|microservice
connection pooling|connection pool|connection pools
replication|read replica|read replicas|replicas
sharding|shard|shards
partitioning|partitions
rate limiting|rate limit|rate limiter
webhooks|webhook
background jobs|background job|cron job|cron jobs
autoscaling|auto scaling|horizontal scaling
a CDN|cdn
an API gateway|api gateway
WebSockets|websocket|websockets
event sourcing
streaming
batching|batches
data warehousing|data warehouse
serverless|lambda functions
"""
_CODE = """
retries|retry|retrying
timeouts|timeout
a circuit breaker|circuit breaker|circuit breakers
idempotency|idempotent
pagination|paginate
GraphQL
gRPC
Terraform
Docker
monitoring|observability
alerting|alerts
logging|logs
tracing|distributed tracing
blue-green deployment|blue green deployment
canary releases|canary release|canary deployment
feature flags|feature flag
continuous integration|ci pipeline|ci cd
backups|backup
failover
eventual consistency|eventually consistent
transactions|transaction
indexing|index|indexes|indices
the query plan|query plan|explain analyze
locking|locks|row lock|row locks
deadlocks|deadlock
migrations|migration
recursion|recursive
memoization|memoise|memoize|memoized
hash maps|hash map|hashmap|hash table
binary search
dynamic programming
decorators|decorator
generators|generator
context managers|context manager
type hints|type hint
closures|closure
concurrency
threads|threading|multithreading
async code|asyncio|async await|asynchronous
the event loop|event loop
garbage collection|garbage collector
memory leaks|memory leak
race conditions|race condition
immutability|immutable
inheritance
composition
dependency injection
design patterns|design pattern
the repository pattern|repository pattern
unit tests|unit test|unit testing
integration tests|integration test
mocking|mocks
code reviews|code review
refactoring|refactor
error handling|exception handling
input validation|validation
prepared statements|prepared statement|parameterized queries
authentication
authorization
OAuth
JWTs|jwt|jwt tokens
encryption
state management
server-side rendering|server side rendering
lazy loading
virtual DOM|virtual dom
accessibility
responsive layouts|responsive layout|responsive design
normalization|normalised|normalized
window functions|window function
joins
feature engineering
cross-validation|cross validation
regularization|regularisation
overfitting
profiling|profiler
benchmarks|benchmark|benchmarking
"""


@dataclass(frozen=True, slots=True)
class Term:
    """Something the candidate named, as the interviewer may say it."""

    text: str
    system: bool = False
    """A part of a running system, which can grow and hit a limit; otherwise a way of working."""


def _vocabulary() -> list[tuple[str, Term]]:
    found: list[tuple[str, Term]] = []
    for block, system in ((_SYSTEM, True), (_CODE, False)):
        for line in block.strip().splitlines():
            name, *others = line.split("|")
            term = Term(name, system)
            heard = {name.casefold(), *(o.casefold() for o in others)}
            heard |= {name.casefold().removeprefix("a ").removeprefix("an ").removeprefix("the ")}
            found += [(h, term) for h in heard]
    return sorted(found, key=lambda pair: (-len(pair[0]), pair[0]))


_VOCABULARY = _vocabulary()


@lru_cache(maxsize=2048)
def _whole(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w+#.]){re.escape(term)}(?![\w+#])", re.IGNORECASE)


def _sayable(text: str) -> bool:
    return (
        2 <= len(text) <= TERM_LENGTH
        and len(text.split()) <= TERM_WORDS
        and re.fullmatch(r"[\w .+#/-]+", text) is not None
        and protected_topic(text) is None
        and not about_the_person(text)
    )


def mentioned(state: InterviewState, text: str) -> list[Term]:
    """The terms from our own lists that `text` names, in the order they were said."""
    flat = plain(text)
    skills = [(s.name.casefold(), Term(s.name, True)) for s in state.skills]
    concepts = [(q.concept.casefold(), Term(q.concept)) for q in state.pool if q.concept]
    found: list[tuple[int, int, Term]] = []
    for heard, term in [*skills, *_VOCABULARY, *concepts]:
        match = _whole(heard).search(flat)
        if match is not None and _sayable(term.text):
            found.append((match.start(), match.end(), term))
    # The longest at a place wins: "read replica", not "replica".
    found.sort(key=lambda hit: (hit[0], -(hit[1] - hit[0])))
    chosen: list[Term] = []
    end = -1
    names: set[str] = set()
    for start, stop, term in found:
        if start < end or term.text.casefold() in names:
            continue
        chosen.append(term)
        names.add(term.text.casefold())
        end = stop
    return chosen


# {term} is one of ours; {skill} is where the interview goes next. None says how an answer was.
FIRST = ("Let's begin with {skill}.", "Let's start with {skill}.")
SWITCH = (
    "Now let's move on to {skill}.",
    "Let's turn to {skill}.",
    "Next, I'd like to talk about {skill}.",
    "Let's go to {skill} now.",
)
SWITCH_MENTIONED = (
    "You mentioned {term}. Let's go there next.",
    "You brought up {term}, so let's talk about {skill}.",
    "Since you mentioned {term}, let's turn to {skill}.",
)
PICK_UP = (
    "You mentioned {term}. Let's look at that.",
    "Picking up on {term}.",
    "You brought up {term}, so here's a question on it.",
    "Let's stay with {term} for a moment.",
)
SAME = ("", "Here's another one on {skill}.", "", "Staying with {skill}.", "", "Let's keep going.")
EASIER = (
    "Let's try a different one on {skill}.",
    "Here's another way into {skill}.",
    "Let's look at {skill} from another side.",
)
"""Before an easier question. It isn't called easier: that would say how the last one went."""
LEAVING = (
    "Let's leave that topic there.",
    "We'll leave that one there.",
    "That's enough on that topic for now.",
)
COMING_BACK = (
    "Let's come back to {skill} for a moment.",
    "I'd like to go back to {skill} briefly.",
)


def choose(state: InterviewState, kind: str, options: Sequence[str]) -> str:
    """One of `options`, never the one used last time for the same kind of phrase. It follows
    from the state alone, so a restored interview says the same."""
    index = (state.seed + state.position) % len(options)
    last = state.last_words.get(kind)
    if last is not None and len(options) > 1 and (index == last or options[index] == options[last]):
        index = next(
            (
                (index + step) % len(options)
                for step in range(1, len(options))
                if options[(index + step) % len(options)] != options[last]
            ),
            index,
        )
    state.last_words[kind] = index
    return options[index]


def lead_in(
    state: InterviewState,
    skill: str,
    *,
    first: bool,
    switching: bool,
    term: Term | None = None,
    easier: bool = False,
    coming_back: bool = False,
) -> str:
    """The sentence before the next main question; empty when none is needed."""
    if first:
        text = choose(state, "first", FIRST)
    elif coming_back:
        text = choose(state, "coming_back", COMING_BACK)
    elif easier and not switching:
        text = choose(state, "easier", EASIER)
    elif switching and term is not None:
        text = choose(state, "switch_mentioned", SWITCH_MENTIONED)
        if term.text.casefold() == skill.casefold():
            text = SWITCH_MENTIONED[0]
    elif switching:
        text = choose(state, "switch", SWITCH)
    elif term is not None:
        text = choose(state, "pick_up", PICK_UP)
    else:
        text = choose(state, "same", SAME)
    said = text.format(skill=skill, term=term.text if term else skill)
    return said if protected_topic(said) is None else ""
