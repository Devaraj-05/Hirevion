"""Protected details in the database (Q95, ADR-0143): kept apart, unreadable to the services' own
role, one organisation's never another's, and gone when the person says so."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.db.session import Database
from hirevion_core.governance import dsr
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.models import AuditLog
from hirevion_core.protected_details import figures, questions, service
from hirevion_core.protected_details.vault import Vault, expire

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
ROLES = ("hirevion_app", "hirevion_relay", "hirevion_auth", "hirevion_scheduler")


@pytest.fixture
async def acme(make_organization: MakeOrganization, make_user) -> Actor:
    organization = await make_organization("Acme")
    user = await make_user(organization, roles=["org_admin"])
    return Actor(user, organization, frozenset(permissions_for(["org_admin"])))


async def switch_on(app_db: Database, actor: Actor, **changes) -> None:
    async with app_db.tenant(actor.organization_id) as session:
        await service.change_settings(
            session,
            actor,
            service.Change(
                **{
                    "enabled": True,
                    "country": "IN",
                    "questions": ["sex", "disability"],
                    "least_group": 5,
                    "keep_days": 365,
                    "advice_taken": True,
                    **changes,
                }
            ),
        )


async def say(app_db: Database, org: UUID, candidate: UUID, **answers: str | None) -> None:
    async with app_db.tenant(org) as session:
        await service.answer(
            session,
            org,
            candidate,
            answers,
            agreed=True,
            notice_version=questions.NOTICE_VERSION,
            locale="en-IN",
        )


async def test_no_role_of_the_product_can_read_the_table(
    app_db: Database, admin_engine: AsyncEngine, acme: Actor, make_hiring
) -> None:
    hiring = await make_hiring(acme.organization_id)
    await switch_on(app_db, acme)
    await say(app_db, acme.organization_id, hiring.candidate_id, sex="female")
    for statement in (
        "SELECT * FROM protected_details.answers",
        "SELECT count(*) FROM protected_details.answers",
        "UPDATE protected_details.answers SET locale = 'x'",
        "DELETE FROM protected_details.answers",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with app_db.tenant(acme.organization_id) as session:
                await session.execute(text(statement))
    async with admin_engine.connect() as conn:
        for role in ROLES:
            for right in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert not await conn.scalar(
                    text("SELECT has_table_privilege(:role, 'protected_details.answers', :right)"),
                    {"role": role, "right": right},
                ), f"{role} may {right}"
        # Nothing joins it to a candidate: no foreign key but none at all, and no candidate's id.
        links = await conn.scalar(
            text(
                "SELECT count(*) FROM pg_constraint WHERE contype = 'f' "
                "AND conrelid = 'protected_details.answers'::regclass"
            )
        )
        columns = set(
            (
                await conn.scalars(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'protected_details' AND table_name = 'answers'"
                    )
                )
            ).all()
        )
        stored = (
            await conn.execute(text("SELECT person, sealed FROM protected_details.answers"))
        ).one()
    assert links == 0
    assert columns == {
        "organization_id",
        "person",
        "sealed",
        "notice_version",
        "locale",
        "answered_on",
        "keep_until",
    }
    assert hiring.candidate_id.bytes not in bytes(stored.person)
    assert b"female" not in bytes(stored.sealed)


async def test_it_needs_confirmed_advice_and_again_for_another_country(
    app_db: Database, acme: Actor
) -> None:
    with pytest.raises(Conflict) as refused:
        await switch_on(app_db, acme, advice_taken=False)
    assert refused.value.code == "legal-advice-required"
    await switch_on(app_db, acme)
    with pytest.raises(Conflict):
        await switch_on(app_db, acme, country="US", questions=["sex"], advice_taken=False)
    await switch_on(app_db, acme, questions=["sex"], advice_taken=False)  # the same country
    async with app_db.tenant(acme.organization_id) as session:
        found = await service.settings_of(session, acme.organization_id)
        assert found.enabled and found.questions == ("sex",)
        assert found.advice_confirmed_by == acme.user_id


async def test_a_person_reads_changes_and_deletes_their_own(
    app_db: Database, acme: Actor, make_hiring
) -> None:
    org = acme.organization_id
    hiring = await make_hiring(org)
    async with app_db.tenant(org) as session:
        assert await service.own_answers(session, org, hiring.candidate_id, "en-IN") is None
    with pytest.raises(NotFound):
        await say(app_db, org, hiring.candidate_id, sex="female")  # not asked: nothing is taken
    await switch_on(app_db, acme)
    with pytest.raises(Invalid):
        async with app_db.tenant(org) as session:
            await service.answer(
                session,
                org,
                hiring.candidate_id,
                {"sex": "female"},
                agreed=False,
                notice_version=questions.NOTICE_VERSION,
                locale="en-IN",
            )
    await say(app_db, org, hiring.candidate_id, sex="female", disability=questions.DECLINED)
    await say(app_db, org, hiring.candidate_id, sex="another", disability=None)
    async with app_db.tenant(org) as session:
        own = await service.own_answers(session, org, hiring.candidate_id, "en-IN")
        assert own is not None and own.kept is not None
        assert own.kept.answers == {"sex": "another"}
        assert own.kept.keep_until == own.kept.answered_on + timedelta(days=365)
        # The audit log says nothing of it: that they answered is nobody's business.
        assert not [
            entry
            for entry in await session.scalars(select(AuditLog))
            if str(hiring.candidate_id) in str(entry.details) + str(entry.resource_id)
        ]
    await switch_on(app_db, acme, enabled=False)
    async with app_db.tenant(org) as session:  # not asked any more, yet still theirs to delete
        own = await service.own_answers(session, org, hiring.candidate_id, "en-IN")
        assert own is not None and own.questions == ()
        assert await service.forget(session, org, hiring.candidate_id) is True
        assert await service.own_answers(session, org, hiring.candidate_id, "en-IN") is None


class NoFiles:
    """An erasure of somebody without any files."""

    async def delete(self, path: str) -> None:
        raise AssertionError(f"nothing to delete at {path}")

    async def delete_prefix(self, organization_id: UUID, prefix: str) -> int:
        return 0


async def test_an_erasure_takes_them_too_and_a_recruiters_copy_never_has_them(
    app_db: Database, acme: Actor, make_hiring
) -> None:
    org = acme.organization_id
    hiring = await make_hiring(org)
    await switch_on(app_db, acme)
    await say(app_db, org, hiring.candidate_id, sex="another")
    async with app_db.tenant(org) as session:
        bundle = await dsr.export_bundle(session, acme, hiring.candidate_id, now=datetime.now(UTC))
    assert "another" not in json.dumps(bundle, default=str)
    # It says where they would be, whether there are any or not.
    assert "protected_details" in bundle["omitted"]
    async with app_db.tenant(org) as session:
        await dsr.erase(session, acme, hiring.candidate_id, blobs=NoFiles())  # type: ignore[arg-type]
    async with app_db.tenant(org) as session:
        own = await service.own_answers(session, org, hiring.candidate_id, "en-IN")
        assert own is not None and own.kept is None


async def test_one_organisation_never_touches_anothers(
    app_db: Database, acme: Actor, make_organization: MakeOrganization, make_hiring
) -> None:
    org, other = acme.organization_id, await make_organization("Globex")
    hiring = await make_hiring(org)
    await switch_on(app_db, acme)
    await say(app_db, org, hiring.candidate_id, sex="male")
    vault, today = Vault(), datetime.now(UTC).date()
    person = vault.person(org, hiring.candidate_id)
    async with app_db.tenant(other) as session:
        # Even with the right key of the person: the functions act for the session's organisation.
        found = await session.execute(
            text("SELECT * FROM protected_details.own(:person)"), {"person": person}
        )
        assert found.first() is None
        assert await vault.for_figures(session, today) == {}
        assert not await session.scalar(
            text("SELECT protected_details.forget(:person)"), {"person": person}
        )
        assert await expire(session, today + timedelta(days=4000)) == 0
    async with app_db.tenant(org) as session:
        assert len(await vault.for_figures(session, today)) == 1


async def test_answers_go_when_their_time_is_over(
    app_db: Database, acme: Actor, make_hiring
) -> None:
    org = acme.organization_id
    hiring = await make_hiring(org)
    await switch_on(app_db, acme, keep_days=30)
    await say(app_db, org, hiring.candidate_id, sex="male")
    today = datetime.now(UTC).date()
    async with app_db.tenant(org) as session:
        assert await expire(session, today + timedelta(days=29)) == 0
        assert await expire(session, today + timedelta(days=31)) == 1
        assert await Vault().own(session, org, hiring.candidate_id) is None


async def test_the_figures_count_the_organisations_applicants(
    app_db: Database, admin_engine: AsyncEngine, acme: Actor, make_hiring
) -> None:
    """Twelve people of each sex, told apart only as groups; figures stand at the month's start."""
    org = acme.organization_id
    await switch_on(app_db, acme)
    first = await make_hiring(org)
    chosen = [first] + [
        await make_hiring(org, recruiter_id=first.recruiter_id, template_id=first.template_id)
        for _ in range(23)
    ]
    for at, hiring in enumerate(chosen):
        await say(app_db, org, hiring.candidate_id, sex="female" if at % 2 else "male")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO screening_results (id, organization_id, application_id, job_id, "
                "candidate_id, cache_key, job_version, config_version, prompt_version, model, "
                "score) SELECT gen_random_uuid(), organization_id, id, job_id, candidate_id, "
                "id::text, 1, 1, 'v', 'm', 60 FROM applications WHERE organization_id = :org"
            ),
            {"org": org},
        )
        await conn.execute(
            text(
                "UPDATE applications a SET screening_result_id = r.id FROM screening_results r "
                "WHERE r.application_id = a.id AND a.organization_id = :org"
            ),
            {"org": org},
        )
        for at, hiring in enumerate(chosen):
            if at % 2 == 0 or at < 12:
                await conn.execute(
                    text(
                        "INSERT INTO application_status_history (id, organization_id, "
                        "application_id, from_status, to_status, source) VALUES "
                        "(gen_random_uuid(), :org, :app, 'under_review', 'shortlisted', 'user')"
                    ),
                    {"org": org, "app": hiring.application_id},
                )
    today = datetime.now(UTC).date()
    async with app_db.tenant(org) as session:
        settings = await service.settings_of(session, org)
        now = await figures.figures(session, org, settings, today.year, today=today)
        following = date(today.year + today.month // 12, today.month % 12 + 1, 1)
        later = await figures.figures(session, org, settings, today.year, today=following)
    assert now.as_of is None  # everything happened this month: nothing is shown yet
    assert (later.as_of, later.people, later.answered) == (following, 24, 24)
    step = {group.group: group for group in later.questions[0].steps[0].groups}
    assert step["male"].people == 12 and step["female"].people == 12
    # All twelve men went on and six of the women: "all but a few" is all that is said of the men.
    assert step["male"].shown == "at_least" and step["male"].went_on is None
