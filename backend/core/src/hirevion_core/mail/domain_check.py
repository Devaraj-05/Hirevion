"""Is the domain our emails come from protected (Q114; ADR-0154)?

Reads the public DNS records of the domain in `HV_MAIL_FROM` and of the one failed emails go back
to, as the servers that receive our emails do: SPF (RFC 7208), DKIM (RFC 6376), DMARC (RFC 7489),
MX and, for a mail server of one's own, reverse DNS. Every finding says in plain words what it
means and, where a record is missing, the record to add for the provider in use.

It only reads, and only DNS: no email is sent and nothing is changed."""

from __future__ import annotations

import asyncio
import base64
import binascii
import ipaddress
import re
import time
from collections.abc import Awaitable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parseaddr
from typing import Literal, Protocol

from hirevion_core.mail.settings import MailSettings

RecordType = Literal["TXT", "MX", "A", "AAAA", "PTR"]
Part = Literal["from", "spf", "dkim", "dmarc", "alignment", "mx", "reverse_dns"]
Status = Literal["good", "warning", "problem", "unknown"]

DNS_SECONDS = 5.0
SPF_LOOKUPS, SPF_EMPTY, SPF_DEPTH = 10, 2, 10
"""RFC 7208, section 4.6.4: more look-ups than this, or more empty ones, and SPF fails."""
RSA_REFUSED, RSA_WANTED = 1024, 2048
"""Gmail refuses keys shorter than the first and recommends the second."""

LOCAL = (".localhost", ".local", ".test", ".example", ".invalid", ".internal")
FREE_MAIL = frozenset(
    (
        *("gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "ymail.com", "aol.com"),
        *("outlook.com", "hotmail.com", "live.com", "msn.com", "icloud.com", "me.com"),
        *("rediffmail.com", "proton.me", "protonmail.com"),
    )
)
_SHARED = frozenset(
    ("co", "com", "org", "net", "gov", "edu", "ac", "gen", "firm", "ind", "nic", "res")
)
"""What comes before a country's ending without being anybody's own: co.in, com.au, ac.uk."""


class DnsFailed(Exception):
    """DNS didn't answer: nothing can be said about the record."""


class Dns(Protocol):
    async def lookup(self, name: str, kind: RecordType) -> list[str]:
        """The records, none when there are none. MX as "10 host"."""


class SystemDns:
    """The computer's own resolvers."""

    async def lookup(self, name: str, kind: RecordType) -> list[str]:
        import dns.asyncresolver
        import dns.exception
        import dns.resolver
        import dns.reversename

        asked = dns.reversename.from_address(name) if kind == "PTR" else name
        try:
            answer = await dns.asyncresolver.resolve(asked, kind, lifetime=DNS_SECONDS)
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
            return []
        except (dns.exception.DNSException, OSError) as error:
            raise DnsFailed(name) from error
        if kind == "TXT":
            return [b"".join(record.strings).decode("utf-8", "replace") for record in answer]
        # "0 ." is an answer of its own: this domain takes no email (RFC 7505).
        texts = [str(record) for record in answer]
        return [text if text.endswith(" .") else text.removesuffix(".") for text in texts]


@dataclass(frozen=True, slots=True)
class Provider:
    key: str
    name: str
    hosts: re.Pattern[str]
    """The SMTP servers it is known by."""
    spf: str
    """What SPF includes for it."""
    selectors: tuple[str, ...] = ()
    """The DKIM selectors it always uses; none when they are made up for each customer."""
    own_return_path: bool = False
    """It writes Return-Path itself, whatever the email was handed over with."""


PROVIDERS = (
    Provider(
        "ses",
        "Amazon SES",
        re.compile(r"^email-smtp(-fips)?\.[a-z0-9-]+\.amazonaws\.com$"),
        "amazonses.com",
        own_return_path=True,
    ),
    Provider(
        "sendgrid",
        "SendGrid",
        re.compile(r"^smtp\.(eu\.)?sendgrid\.net$"),
        "sendgrid.net",
        ("s1", "s2"),
        own_return_path=True,
    ),
    Provider(
        "google",
        "Google Workspace",
        re.compile(r"^smtp(-relay)?\.gmail\.com$"),
        "_spf.google.com",
        ("google",),
    ),
    Provider(
        "microsoft",
        "Microsoft 365",
        re.compile(r"^(smtp\.office365\.com|.+\.mail\.protection\.outlook\.com)$"),
        "spf.protection.outlook.com",
        ("selector1", "selector2"),
    ),
)


@dataclass(frozen=True, slots=True)
class Record:
    """A DNS record to add (or to change the present one to)."""

    name: str
    type: str
    value: str


@dataclass(frozen=True, slots=True)
class Finding:
    part: Part
    status: Status
    code: str
    says: str
    """In plain words: what was found, what it means, and what to do."""
    found: tuple[str, ...] = ()
    add: tuple[Record, ...] = ()


@dataclass(frozen=True, slots=True)
class DomainReport:
    from_domain: str
    return_path: str | None
    """The domain in Return-Path, or None: the provider uses one of its own."""
    provider: str | None
    development: bool
    """A made-up domain, or a mail server on this computer: there is nothing to protect."""
    findings: tuple[Finding, ...] = field(default=())

    @property
    def protected(self) -> bool | None:
        """What Gmail and Yahoo ask of who sends in bulk: SPF and DKIM, a DMARC record, and a From
        address that matches one of them. None: DNS didn't say enough."""
        if self.development:
            return None
        needed = {f.status for f in self.findings if f.part not in ("mx", "reverse_dns")}
        if "problem" in needed:
            return False
        return None if "unknown" in needed else True


def domain_of(address: str) -> str:
    """The domain of an email address, or of a bare domain, in lower case and ASCII."""
    domain = parseaddr(address)[1].rpartition("@")[2] or address.rpartition("@")[2]
    domain = domain.strip().strip(".").lower()
    try:
        return domain.encode("idna").decode()
    except UnicodeError:
        return domain


def provider_of(smtp_host: str) -> Provider | None:
    host = smtp_host.strip().lower().rstrip(".")
    return next((one for one in PROVIDERS if one.hosts.match(host)), None)


def is_development(from_domain: str, smtp_host: str) -> bool:
    if "." not in from_domain or f".{from_domain}".endswith(LOCAL):
        return True
    try:
        return ipaddress.ip_address(smtp_host).is_loopback
    except ValueError:
        return smtp_host == "localhost" or smtp_host.endswith(".localhost")


# SPF


@dataclass(slots=True)
class _Spf:
    lookups: int = 0
    empty: int = 0
    includes: set[str] = field(default_factory=set)
    ends: str | None = None
    """What the record says of everybody else: "-", "~", "?" or "+" before `all`."""
    broken: str | None = None


async def _spf_records(dns: Dns, domain: str) -> list[str]:
    records = await dns.lookup(domain, "TXT")
    return [r for r in records if r.lower() == "v=spf1" or r.lower().startswith("v=spf1 ")]


async def _walk_spf(dns: Dns, domain: str, record: str, spf: _Spf, depth: int = 0) -> None:
    """Counts what a receiving server must look up to read the record, `include`s and all."""
    redirect = None
    for term in record.split()[1:]:
        lowered = term.lower()
        qualifier = lowered[0] if lowered[0] in "+-~?" else "+"
        name, _, value = lowered.lstrip("+-~?").partition(":")
        name = name.partition("/")[0]
        if lowered.startswith("redirect="):
            redirect = lowered.removeprefix("redirect=")
        elif name == "all":
            if depth == 0:
                spf.ends = qualifier
            return
        elif name == "include":
            spf.includes.add(value.rstrip("."))
            await _follow(dns, value, spf, depth)
        elif name in ("a", "mx", "ptr", "exists"):
            spf.lookups += 1
            if name in ("a", "mx") and "%" not in value:
                asked = value.partition("/")[0] or domain
                if not await dns.lookup(asked, "A" if name == "a" else "MX"):
                    spf.empty += 1
        elif name not in ("ip4", "ip6") and "=" not in name:
            spf.broken = spf.broken or term
    if redirect:
        inner = _Spf(spf.lookups, spf.empty, spf.includes)
        await _follow(dns, redirect, inner, depth, keep_end=depth == 0)
        spf.lookups, spf.empty = inner.lookups, inner.empty
        spf.broken = spf.broken or inner.broken
        if depth == 0:
            spf.ends = inner.ends


async def _follow(dns: Dns, domain: str, spf: _Spf, depth: int, *, keep_end: bool = False) -> None:
    spf.lookups += 1
    if spf.lookups > SPF_LOOKUPS or depth >= SPF_DEPTH or "%" in domain:
        # Past the limit already, or it depends on each email: no need to go on.
        return
    records = await _spf_records(dns, domain)
    if len(records) != 1:
        spf.broken = spf.broken or f"include:{domain}"
        return
    await _walk_spf(dns, domain, records[0], spf, 0 if keep_end else depth + 1)


def _with_include(record: str, include: str) -> str:
    """The record with one more sender, before what it says of everybody else."""
    terms = record.split()
    at = next(
        (i for i, term in enumerate(terms) if term.lower().lstrip("+-~?") == "all"), len(terms)
    )
    return " ".join([*terms[:at], f"include:{include}", *terms[at:]])


def _names_a_sender(record: str) -> bool:
    """Whether it allows anybody: `v=spf1 -all` is the record of a domain that never sends."""
    terms = [term.lower() for term in record.split()[1:]]
    return any(
        term.startswith("redirect=")
        or ("=" not in term and term[0] not in "-~?" and term.lstrip("+") != "all")
        for term in terms
    )


async def _check_spf(dns: Dns, domain: str, provider: Provider | None) -> Finding:
    records = await _spf_records(dns, domain)
    include = provider.spf if provider else None
    if not records:
        value = f"v=spf1 include:{include} ~all" if include else "v=spf1 mx ~all"
        extra = (
            ""
            if include
            else " Name your mail server's address in it (ip4:…) if it isn't the one in MX."
        )
        return Finding(
            "spf",
            "problem",
            "spf_missing",
            f"{domain} has no SPF record, so nobody can tell which servers may send email for it."
            + extra,
            add=(Record(domain, "TXT", value),),
        )
    if len(records) > 1:
        return Finding(
            "spf",
            "problem",
            "spf_several",
            f"{domain} has {len(records)} SPF records. Receiving servers then use none of them: "
            "make one of them all.",
            tuple(records),
        )
    record = records[0]
    spf = _Spf()
    await _walk_spf(dns, domain, record, spf)
    found = (record,)
    if spf.broken:
        return Finding(
            "spf",
            "problem",
            "spf_broken",
            f"The SPF record of {domain} can't be read at \"{spf.broken}\", so it doesn't count.",
            found,
        )
    if spf.lookups > SPF_LOOKUPS:
        return Finding(
            "spf",
            "problem",
            "spf_too_many",
            f"Reading the SPF record of {domain} takes more than {SPF_LOOKUPS} DNS look-ups, "
            "and receiving servers stop there. Take out the services you no longer send with.",
            found,
        )
    if include and include not in spf.includes and provider is not None:
        return Finding(
            "spf",
            "problem",
            "spf_not_provider",
            f"The SPF record of {domain} doesn't allow {provider.name} to send for it.",
            found,
            (Record(domain, "TXT", _with_include(record, include)),),
        )
    if spf.ends in ("-", "~") and not _names_a_sender(record):
        return Finding(
            "spf",
            "problem",
            "spf_nobody",
            f"The SPF record of {domain} says that no server at all may send email for it. Name "
            f"your mail server's address in it (ip4:…) before {spf.ends}all.",
            found,
        )
    if spf.ends in (None, "+", "?"):
        return Finding(
            "spf",
            "problem" if spf.ends == "+" else "warning",
            "spf_open",
            f"The SPF record of {domain} lets everybody send for it. End it with ~all."
            if spf.ends == "+"
            else f"The SPF record of {domain} doesn't say what to do with other senders. "
            "End it with ~all.",
            found,
        )
    if spf.empty > SPF_EMPTY:
        return Finding(
            "spf",
            "warning",
            "spf_empty",
            f"{spf.empty} names in the SPF record of {domain} don't exist any more. Some servers "
            f"stop after {SPF_EMPTY}: take them out.",
            found,
        )
    who = provider.name if provider else "the servers it names"
    return Finding(
        "spf",
        "good",
        "spf_good",
        f"{domain} allows {who} to send for it ({spf.lookups} of {SPF_LOOKUPS} look-ups used).",
        found,
    )


# DKIM


def _tags(record: str) -> dict[str, str]:
    pairs = (part.partition("=") for part in record.split(";"))
    return {name.strip().lower(): value.strip() for name, _, value in pairs if name.strip()}


def key_bits(tags: dict[str, str]) -> int | None:
    """The length of an RSA key; 0 for a key that can't be read; None for Ed25519."""
    from cryptography.exceptions import UnsupportedAlgorithm
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
    from cryptography.hazmat.primitives.serialization import load_der_public_key

    try:
        raw = base64.b64decode(re.sub(r"\s", "", tags.get("p", "")), validate=True)
        if tags.get("k", "rsa").lower() == "ed25519":
            return None if len(raw) == 32 else 0
        key = load_der_public_key(raw)
    except (binascii.Error, ValueError, UnsupportedAlgorithm):
        return 0
    return key.key_size if isinstance(key, RSAPublicKey) else 0


async def _check_dkim(
    dns: Dns, domain: str, provider: Provider | None, selectors: Sequence[str]
) -> Finding:
    asked = list(selectors) or list(provider.selectors if provider else ())
    where = f"{provider.name} shows" if provider else "Your mail server's settings show"
    if not asked:
        return Finding(
            "dkim",
            "unknown",
            "dkim_selector",
            f"DKIM keys are kept under a name of their own. {where} it: set "
            "HV_MAIL_DKIM_SELECTORS to it, and check again.",
        )
    names = {selector: f"{selector}._domainkey.{domain}" for selector in asked}
    found: list[str] = []
    best: tuple[int, Finding] | None = None
    for selector, name in names.items():
        texts = [t for t in await dns.lookup(name, "TXT") if "p=" in t.replace(" ", "")]
        if not texts:
            continue
        text = " ".join(texts[0].split())
        found.append(f"{name}: {text[:120]}{'…' if len(text) > 120 else ''}")
        finding = _dkim_key(name, selector, _tags(texts[0]))
        rank = {"good": 0, "warning": 1, "problem": 2, "unknown": 3}[finding.status]
        if best is None or rank < best[0]:
            best = (rank, finding)
    if best is None:
        return Finding(
            "dkim",
            "problem",
            "dkim_missing",
            f"There is no DKIM key at {' or '.join(names.values())}, so emails aren't signed for "
            f"{domain}. Turn DKIM on at your provider for {domain}. {where} the records to add.",
            add=_dkim_records(domain, provider),
        )
    finding = best[1]
    return Finding(finding.part, finding.status, finding.code, finding.says, tuple(found))


def _dkim_key(name: str, selector: str, tags: dict[str, str]) -> Finding:
    if not tags.get("p"):
        return Finding(
            "dkim", "problem", "dkim_revoked", f"The DKIM key at {name} has been withdrawn."
        )
    bits = key_bits(tags)
    if bits == 0:
        return Finding("dkim", "problem", "dkim_broken", f"The DKIM key at {name} can't be read.")
    if bits is not None and bits < RSA_REFUSED:
        return Finding(
            "dkim",
            "problem",
            "dkim_short",
            f"The DKIM key at {name} has {bits} bits. Gmail and others refuse keys shorter than "
            f"{RSA_REFUSED}: make a new one of {RSA_WANTED}.",
        )
    if "y" in tags.get("t", "").split(":"):
        return Finding(
            "dkim",
            "warning",
            "dkim_testing",
            f"The DKIM key at {name} is marked as a test (t=y), so servers may ignore it. "
            "Take t=y out.",
        )
    if bits is not None and bits < RSA_WANTED:
        return Finding(
            "dkim",
            "warning",
            "dkim_weak",
            f"The DKIM key at {name} has {bits} bits. It works; {RSA_WANTED} is recommended.",
        )
    if bits is None:
        return Finding(
            "dkim",
            "warning",
            "dkim_ed25519",
            f"The DKIM key at {name} is of the kind Ed25519, which some servers can't read. "
            "Sign with an RSA key as well.",
        )
    return Finding(
        "dkim",
        "good",
        "dkim_good",
        f'Emails can be signed with the key "{selector}" ({bits} bits).',
    )


def _dkim_records(domain: str, provider: Provider | None) -> tuple[Record, ...]:
    """What the provider's own page gives, with … where only it knows the value."""
    match provider.key if provider else None:
        case "ses":
            return (Record(f"…._domainkey.{domain}", "CNAME", "….dkim.amazonses.com"),)
        case "sendgrid":
            return tuple(
                Record(f"{s}._domainkey.{domain}", "CNAME", f"{s}.domainkey.….sendgrid.net")
                for s in ("s1", "s2")
            )
        case "google":
            return (Record(f"google._domainkey.{domain}", "TXT", "v=DKIM1; k=rsa; p=…"),)
        case "microsoft":
            dashed = domain.replace(".", "-")
            return tuple(
                Record(
                    f"{s}._domainkey.{domain}",
                    "CNAME",
                    f"{s}-{dashed}._domainkey.….dkim.mail.microsoft",
                )
                for s in ("selector1", "selector2")
            )
    return ()


# DMARC


@dataclass(frozen=True, slots=True)
class _Dmarc:
    domain: str
    """Where the record was found: the domain itself or one above it."""
    records: tuple[str, ...]


def _above(domain: str) -> list[str]:
    """The domain and those above it that somebody can own: not "com" or "co.in"."""
    labels = domain.split(".")
    found = [".".join(labels[at:]) for at in range(len(labels) - 1)]
    if len(labels) > 2 and len(labels[-1]) == 2 and labels[-2] in _SHARED:
        found.pop()
    return found


async def _find_dmarc(dns: Dns, domain: str) -> _Dmarc | None:
    for name in _above(domain):
        texts = await dns.lookup(f"_dmarc.{name}", "TXT")
        records = tuple(t for t in texts if t.lower().replace(" ", "").startswith("v=dmarc1"))
        if records:
            return _Dmarc(name, records)
    return None


def _organisation(domain: str) -> str:
    """The domain somebody registered, as near as it can be told without a list of all endings."""
    return _above(domain)[-1] if _above(domain) else domain


def _check_dmarc(domain: str, dmarc: _Dmarc | None) -> Finding:
    if dmarc is None:
        home = _organisation(domain)
        value = f"v=DMARC1; p=none; rua=mailto:dmarc@{home}"
        return Finding(
            "dmarc",
            "problem",
            "dmarc_missing",
            f"{domain} has no DMARC record. Gmail and Yahoo require one of everybody who sends "
            "many emails. Begin with p=none and read the reports; when all your own email passes, "
            "raise it to p=quarantine. The address in rua has to exist.",
            add=(Record(f"_dmarc.{home}", "TXT", value),),
        )
    if len(dmarc.records) > 1:
        return Finding(
            "dmarc",
            "problem",
            "dmarc_several",
            f"{dmarc.domain} has {len(dmarc.records)} DMARC records, so none of them counts. "
            "Leave one.",
            dmarc.records,
        )
    tags = _tags(dmarc.records[0])
    policy = tags.get("p", "").lower()
    if dmarc.domain != domain:
        policy = tags.get("sp", policy).lower()
    if policy not in ("none", "quarantine", "reject"):
        return Finding(
            "dmarc",
            "problem",
            "dmarc_broken",
            f"The DMARC record of {dmarc.domain} says no valid policy (p=none, quarantine or "
            "reject), so it doesn't count.",
            dmarc.records,
        )
    if not tags.get("rua"):
        return Finding(
            "dmarc",
            "warning",
            "dmarc_no_reports",
            f"The DMARC record of {dmarc.domain} asks for no reports, so nobody would notice "
            "emails that fail. Add rua=mailto: and an address you read.",
            dmarc.records,
        )
    if policy == "none":
        return Finding(
            "dmarc",
            "warning",
            "dmarc_none",
            "The DMARC record is enough for Gmail and Yahoo, but p=none lets others still use "
            "your name. When the reports show that all your own email passes, change it to "
            "p=quarantine.",
            dmarc.records,
        )
    return Finding(
        "dmarc",
        "good",
        "dmarc_good",
        "Servers put emails that only pretend to come from you into spam."
        if policy == "quarantine"
        else "Servers refuse emails that only pretend to come from you.",
        dmarc.records,
    )


def _aligned(first: str, second: str, strict: bool) -> bool:
    return first == second if strict else _organisation(first) == _organisation(second)


def _check_alignment(
    domain: str,
    return_path: str | None,
    provider: Provider | None,
    smtp_host: str,
    dmarc: _Dmarc | None,
    spf: Finding,
    dkim: Finding,
) -> Finding:
    """DMARC needs SPF or DKIM to pass for the domain in From, not for just any domain."""
    tags = _tags(dmarc.records[0]) if dmarc else {}
    spf_strict = tags.get("aspf", "r").lower() == "s"
    works = ("good", "warning")
    by_dkim = dkim.status in works
    by_spf = (
        return_path is not None
        and spf.status in works
        and _aligned(domain, return_path, spf_strict)
    )
    if by_dkim and by_spf:
        return Finding(
            "alignment",
            "good",
            "aligned",
            "Both SPF and DKIM speak for the domain in From, so if one fails the other counts.",
        )
    if by_dkim:
        if return_path is None and provider is not None:
            says = (
                f"{provider.name} writes a return address of its own into every email, so only "
                f"DKIM speaks for {domain}. It is enough. To have both, set up "
                + (
                    "a custom MAIL FROM domain"
                    if provider.key == "ses"
                    else "domain authentication with a return path of your own"
                )
                + " there and set HV_MAIL_RETURN_PATH_DOMAIN to it."
            )
        else:
            says = f"Only DKIM speaks for {domain}: SPF doesn't, or not for that domain."
        add = _mail_from(domain, provider, smtp_host) if return_path is None else ()
        return Finding("alignment", "warning", "aligned_dkim", says, add=add)
    if by_spf:
        return Finding(
            "alignment",
            "warning",
            "aligned_spf",
            f"Only SPF speaks for {domain}, and it stops counting when an email is forwarded. "
            "Set up DKIM as well.",
        )
    status: Status = "unknown" if "unknown" in (dkim.status, spf.status) else "problem"
    return Finding(
        "alignment",
        status,
        "not_aligned",
        f"Neither SPF nor DKIM speaks for {domain} yet, so DMARC fails and Gmail and Yahoo may "
        "refuse the emails.",
    )


def _mail_from(domain: str, provider: Provider | None, smtp_host: str) -> tuple[Record, ...]:
    """Amazon's records for a return address of one's own, in the region emails leave from."""
    if provider is None or provider.key != "ses":
        return ()
    name = f"mail.{domain}"
    return (
        Record(name, "MX", f"10 feedback-smtp.{smtp_host.split('.')[1]}.amazonses.com"),
        Record(name, "TXT", "v=spf1 include:amazonses.com ~all"),
    )


# MX and reverse DNS


async def _check_mx(dns: Dns, name: str) -> Finding:
    records = await dns.lookup(name, "MX")
    refuses = any(record.endswith(" .") for record in records)
    if records and not refuses:
        return Finding(
            "mx", "good", "mx_good", f"Emails to {name} have somewhere to go.", tuple(records)
        )
    if not refuses and await dns.lookup(name, "A"):
        return Finding(
            "mx",
            "warning",
            "mx_address_only",
            f"{name} has no MX record. Some servers don't take email from a domain that can't "
            "receive any.",
        )
    return Finding(
        "mx",
        "warning",
        "mx_missing",
        f"{name} can't receive email: answers and failed deliveries are lost, and some servers "
        "don't take email from such a domain.",
    )


async def _check_reverse(dns: Dns, host: str) -> Finding:
    """Gmail and Yahoo ask that a sending address has a name that leads back to it."""
    try:
        addresses = [str(ipaddress.ip_address(host))]
    except ValueError:
        addresses = [*await dns.lookup(host, "A"), *await dns.lookup(host, "AAAA")]
    if not addresses:
        return Finding(
            "reverse_dns", "problem", "host_unknown", f"The mail server {host} isn't in DNS."
        )
    named: list[str] = []
    for address in addresses:
        for name in await dns.lookup(address, "PTR"):
            kind: RecordType = "AAAA" if ":" in address else "A"
            back = {_address(found) for found in await dns.lookup(name, kind)}
            if _address(address) in back:
                named.append(f"{address}: {name}")
                break
        else:
            return Finding(
                "reverse_dns",
                "warning",
                "reverse_missing",
                f"The address {address} of your mail server has no name that leads back to it. "
                "Gmail refuses email from such servers: ask whoever gave you the address for a "
                "PTR record. If emails leave from another address, check that one.",
                tuple(named),
            )
    return Finding(
        "reverse_dns",
        "good",
        "reverse_good",
        "The address of your mail server has a name, and the name leads back to it.",
        tuple(named),
    )


def _address(text: str) -> str:
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        return text


# All of it


def _silent(part: Part, name: str) -> Finding:
    return Finding(
        part, "unknown", "dns_silent", f"DNS didn't answer about {name}. Check again in a while."
    )


async def check_domain(
    settings: MailSettings,
    dns: Dns,
    *,
    domain: str | None = None,
    selectors: Sequence[str] = (),
) -> DomainReport:
    """What receiving servers find about the domain our emails come from (or another one)."""
    sending = domain_of(domain or settings.mail_from)
    provider = provider_of(settings.smtp_host)
    if domain is None and is_development(sending, settings.smtp_host):
        return DomainReport(sending, None, None, development=True)
    return_path: str | None
    if settings.mail_return_path_domain:
        return_path = domain_of(settings.mail_return_path_domain)
    elif provider is not None and provider.own_return_path:
        return_path = None
    elif settings.mail_bounce_address and domain is None:
        return_path = domain_of(settings.mail_bounce_address)
    else:
        return_path = sending
    name = provider.name if provider else None
    if sending in FREE_MAIL:
        # Their provider's own address through their provider's own server is protected by it.
        own = provider is not None and provider.key == "google" and sending.startswith("g")
        return DomainReport(
            sending,
            return_path,
            name,
            development=False,
            findings=(
                Finding(
                    "from",
                    "warning" if own else "problem",
                    "from_free_mail",
                    f"Emails come from an address at {sending}. That is fine for trying things "
                    "out; Gmail limits how many go out in a day. Use a domain of your own before "
                    "you write to candidates."
                    if own
                    else f"Emails come from an address at {sending}, which isn't sent from there. "
                    "Gmail, Yahoo and others refuse that. Use an address at a domain of your own.",
                ),
            ),
        )
    chosen = tuple(selectors) or tuple(
        part for part in re.split(r"[\s,]+", settings.mail_dkim_selectors) if part
    )

    async def asked(part: Part, about: str, work: Awaitable[Finding]) -> Finding:
        try:
            return await work
        except DnsFailed:
            return _silent(part, about)

    async def found_dmarc() -> _Dmarc | DnsFailed | None:
        try:
            return await _find_dmarc(dns, sending)
        except DnsFailed as error:
            return error

    spf, dkim, mx, dmarc = await asyncio.gather(
        asked("spf", return_path, _check_spf(dns, return_path, provider))
        if return_path
        # A provider that writes its own Return-Path looks after SPF for it.
        else _provider_spf(provider),
        asked("dkim", sending, _check_dkim(dns, sending, provider, chosen)),
        asked("mx", sending, _check_mx(dns, sending)),
        found_dmarc(),
    )
    findings = [spf, dkim]
    if isinstance(dmarc, DnsFailed):
        findings.append(_silent("dmarc", sending))
        dmarc = None
    else:
        findings.append(_check_dmarc(sending, dmarc))
    findings.append(
        _check_alignment(sending, return_path, provider, settings.smtp_host, dmarc, spf, dkim)
    )
    findings.append(mx)
    if return_path and return_path != sending:
        findings.append(await asked("mx", return_path, _check_mx(dns, return_path)))
    if provider is None and domain is None:
        findings.append(
            await asked("reverse_dns", settings.smtp_host, _check_reverse(dns, settings.smtp_host))
        )
    return DomainReport(sending, return_path, name, development=False, findings=tuple(findings))


async def _provider_spf(provider: Provider | None) -> Finding:
    name = provider.name if provider else "Your provider"
    return Finding(
        "spf",
        "good",
        "spf_provider",
        f"{name} sends with a return address of its own, which has its own SPF record.",
    )


class DomainChecker:
    """The report, kept for a while: DNS records change rarely, and pages ask often."""

    KEPT = 3600.0
    AFTER_SILENCE = 60.0

    def __init__(self, settings: MailSettings, dns: Dns) -> None:
        self._settings, self._dns = settings, dns
        self._lock = asyncio.Lock()
        self._report: DomainReport | None = None
        self._looked = 0.0
        self.checked_at: datetime | None = None

    async def report(self, *, fresh: bool = False) -> DomainReport:
        asked = time.monotonic()
        async with self._lock:
            # Whoever waited while somebody else looked takes what they found.
            oldest = asked if fresh else asked - self._kept_for()
            if self._report is None or self._looked <= oldest:
                self._looked = time.monotonic()
                self._report = await check_domain(self._settings, self._dns)
                self.checked_at = datetime.now(UTC)
            return self._report

    def _kept_for(self) -> float:
        silent = self._report and any(f.code == "dns_silent" for f in self._report.findings)
        return self.AFTER_SILENCE if silent else self.KEPT
