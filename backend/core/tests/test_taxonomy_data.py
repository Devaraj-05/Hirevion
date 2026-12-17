"""The curated taxonomy's files (C8-36, ADR-0094): every spelling names one skill, every relation
and ambiguous term names a known skill, and the competitors the owner named are never related."""

from hirevion_core.jobs.taxonomy_data import (
    RELATION_KINDS,
    ambiguous_terms,
    curated_relations,
    curated_skills,
    fold,
)

# Owner, 2026-12-10: "Java must not automatically match JavaScript. React must not automatically
# match Angular. PostgreSQL must not automatically match MongoDB. AWS must not automatically match
# Azure."
FALSE_FRIENDS = [
    ("Java", "JavaScript"),
    ("React", "Angular"),
    ("PostgreSQL", "MongoDB"),
    ("Amazon Web Services", "Microsoft Azure"),
]


def spellings() -> dict[str, str]:
    owners: dict[str, str] = {}
    for skill in curated_skills():
        for spelling in (skill.name, *skill.aliases):
            owners.setdefault(fold(spelling), skill.name)
    return owners


def test_the_list_has_grown_and_each_spelling_names_one_skill() -> None:
    skills = curated_skills()
    assert len(skills) >= 600
    seen: dict[str, str] = {}
    for skill in skills:
        for spelling in (skill.name, *skill.aliases):
            key = fold(spelling)
            assert seen.setdefault(key, skill.name) == skill.name, (spelling, seen[key])


def test_the_owners_spellings_are_normalised() -> None:
    owners = spellings()
    assert owners["postgres"] == "PostgreSQL"
    assert owners["amazon web services"] == "Amazon Web Services"
    assert owners["restful web services"] == "REST"
    assert owners["spring boot rest"] == "Spring Boot"
    # "Spring" is the framework, not Spring Boot (C8-36).
    assert owners["spring"] == "Spring Framework"
    # A resume that says "container orchestration" doesn't say Kubernetes.
    assert owners["container orchestration"] == "Container orchestration"


def test_relations_name_known_skills_and_never_join_competitors() -> None:
    names = {skill.name for skill in curated_skills()}
    relations = curated_relations()
    assert relations
    for relation in relations:
        assert relation.kind in RELATION_KINDS
        assert relation.source in names, relation
        assert relation.target in names, relation
        assert relation.source != relation.target
    joined = {frozenset((r.source, r.target)) for r in relations}
    for pair in FALSE_FRIENDS:
        assert frozenset(pair) not in joined, pair
    kinds = {(r.source, r.target): r.kind for r in relations}
    assert kinds[("Next.js", "React")] == "implies"
    assert kinds[("Kubernetes", "Container orchestration")] == "broader"
    assert kinds[("MySQL", "MariaDB")] == "related"


def test_ambiguous_terms_are_spellings_of_known_skills() -> None:
    owners = spellings()
    terms = ambiguous_terms()
    assert terms["Go"] == "letter" and terms["C"] == "letter"
    assert terms["REST"] == "case"
    assert terms["Spring"] == "word" and terms["Excel"] == "word"
    for term in terms:
        assert fold(term) in owners, term


def test_the_lists_are_written_once() -> None:
    names = [skill.name for skill in curated_skills()]
    assert len(names) == len(set(names))
    relations = [(r.kind, r.source, r.target) for r in curated_relations()]
    assert len(relations) == len(set(relations))
