"""The EU AI Act file (audit Q150, ADR-0145) is only worth its links, and one thing it says must
stay true of the code: nothing here infers what somebody feels. Article 5(1)(f) of Regulation (EU)
2024/1689 prohibits that at work, and hiring counts as work."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from hirevion_core.interviews.templates import RUBRIC_DIMENSIONS
from hirevion_core.proctoring.catalogue import EVENTS

ROOT = Path(__file__).resolve().parents[3]
FILE = ROOT / "docs" / "legal" / "eu-ai-act"
PAGES = sorted(FILE.glob("*.md"))
LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
TEST = re.compile(r"`(test_\w+)`")

# Everything that ships. The API client is generated from the API, so it can't add anything.
CODE = (
    "backend/api/src",
    "backend/core/src",
    "backend/interview_agent/src",
    "backend/vision_agent/src",
    "ai-interviewer-desktop/src",
    "ai-interviewer-desktop/src-tauri/src",
    "third-eye/src",
    "recruitment-platform/src",
    "packages/ui/src",
)
READ = {".py", ".ts", ".tsx", ".rs", ".md", ".yaml", ".json", ".j2"}

FEELINGS = re.compile(
    r"\b(emotion\w*|sentiment\w*|moods?|facial[ _-]?expressions?|micro[ _-]?expressions?"
    r"|affective|arousal|valence|nervous\w*|anxi(?:ous|ety)|stress[ _-]?(?:level|detect\w*)"
    r"|enthusias\w*|personality|temperament|charisma|truthful\w*|deceptive\w*|decepti?on"
    r"|lie[ _-]?detect\w*|honesty)\b",
    re.IGNORECASE,
)
# Where such a word may stand, and why. An entry that no longer matches has to go.
ALLOWED = {
    "ai-interviewer-desktop/src/interview/speech.ts": "a comment on why the app shows whose turn "
    "it is",
    "backend/core/src/hirevion_core/interview_languages/": "a candidate may say they are nervous; "
    "the interviewer answers kindly and nothing is stored about it",
    "backend/core/src/hirevion_core/protected_topics.py": "health questions that are refused",
    "backend/core/src/hirevion_core/reports/proctoring.py": "the report says it has no score for "
    "honesty",
}

# What MediaPipe's face model offers about an expression. Only the eyes' direction and whether
# they are closed are read, to tell where somebody looks.
EXPRESSION = re.compile(
    r"\b(?:brow(?:Down|InnerUp|OuterUp)|cheek(?:Puff|Squint)|jaw(?:Forward|Left|Open|Right)"
    r"|mouth(?:Close|Dimple|Frown|Funnel|Left|Lower|Press|Pucker|Right|Roll|Shrug|Smile|Stretch"
    r"|Upper)|noseSneer|eyeSquint|eyeWide|tongueOut)\w*"
)
EYES = {f"eye{what}{side}" for what in ("Blink", "LookIn", "LookOut", "LookUp", "LookDown")
        for side in ("Left", "Right")}  # fmt: skip

MODELS = {
    "ai-interviewer-desktop/public/models/blaze_face_short_range.tflite",
    "ai-interviewer-desktop/public/models/efficientdet_lite2.tflite",
    "ai-interviewer-desktop/public/models/face_landmarker.task",
    "backend/vision_agent/src/hirevion_vision_agent/models/efficientdet_lite2.tflite",
    "backend/vision_agent/src/hirevion_vision_agent/models/pose_landmarker_lite.task",
}


def shipped() -> list[Path]:
    found = []
    for folder in CODE:
        for path in (ROOT / folder).rglob("*"):
            if path.suffix in READ and "test" not in path.name and path.is_file():
                found.append(path)
    return found


def name_of(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def test_no_code_or_prompt_speaks_of_somebodys_feelings() -> None:
    files = shipped()
    assert len(files) > 500, "the folders moved: this test reads nothing"
    found = {
        name_of(path): sorted({match.lower() for match in FEELINGS.findall(text)})
        for path in files
        if FEELINGS.search(text := path.read_text(encoding="utf-8"))
    }
    new = {name: words for name, words in found.items() if not name.startswith(tuple(ALLOWED))}
    assert not new, (
        "Inferring emotions from a face or a voice is prohibited in hiring (EU AI Act, Article "
        f"5(1)(f)). If these words do no such thing, say why in ALLOWED: {new}"
    )
    stale = {name for name in ALLOWED if not any(hit.startswith(name) for hit in found)}
    assert not stale, f"take these out of ALLOWED: {stale}"


def test_only_the_eyes_direction_is_read_from_a_face() -> None:
    reads = {
        name_of(path): sorted(set(EXPRESSION.findall(text)))
        for path in shipped()
        if EXPRESSION.search(text := path.read_text(encoding="utf-8"))
    }
    assert not reads, f"a facial expression is read here: {reads}"
    gaze = (ROOT / "ai-interviewer-desktop/src/vision/gaze.ts").read_text(encoding="utf-8")
    assert set(re.findall(r'score\(blendshapes, "(\w+)"\)', gaze)) == EYES


def test_every_model_that_sees_or_hears_a_candidate_is_known() -> None:
    kept = {".tflite", ".task", ".onnx", ".pt", ".safetensors"}
    folders = ("ai-interviewer-desktop/public", *CODE)
    found = {
        name_of(path)
        for folder in folders
        for path in (ROOT / folder).rglob("*")
        if path.suffix in kept
    }
    assert found == MODELS, "describe the new model in technical-documentation.md first"
    listed = (FILE / "technical-documentation.md").read_text(encoding="utf-8")
    for model in MODELS:
        assert Path(model).name in listed, model


def test_what_is_noticed_from_cameras_and_sound_is_listed_in_the_file() -> None:
    page = (FILE / "technical-documentation.md").read_text(encoding="utf-8")
    listed = set(re.findall(r"`([A-Z][A-Z_]+)`", page))
    noticed = {
        event.name for event in EVENTS.values() if event.source in ("camera", "third_eye", "audio")
    }
    assert noticed <= listed, f"add to the table in technical-documentation.md: {noticed - listed}"


def test_an_answer_is_scored_on_what_was_said() -> None:
    page = (FILE / "technical-documentation.md").read_text(encoding="utf-8")
    for dimension in RUBRIC_DIMENSIONS:
        assert not FEELINGS.search(dimension.replace("_", " "))
        assert f"`{dimension}`" in page, f"describe {dimension} in technical-documentation.md"


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.name)
def test_every_link_leads_somewhere(page: Path) -> None:
    text = page.read_text(encoding="utf-8")
    broken = []
    for label, target in LINK.findall(text):
        if target.startswith(("https://", "mailto:")):
            continue
        place, _, anchor = target.partition("#")
        path = (page.parent / place).resolve() if place else page
        if not path.exists():
            broken.append(target)
            continue
        if anchor and path.suffix == ".md":
            headings = re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.MULTILINE)
            slugs = {
                re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-") for heading in headings
            }
            if anchor not in slugs:
                broken.append(target)
        # A link named after a test must lead to the file that has it.
        for test in TEST.findall(label):
            if f"def {test}(" not in path.read_text(encoding="utf-8"):
                broken.append(f"{test} in {place}")
    assert not broken, f"{page.name}: {broken}"


def test_every_risk_has_a_control_and_a_test_that_proves_it() -> None:
    text = (FILE / "risk-register.md").read_text(encoding="utf-8")
    risks = re.split(r"^### ", text, flags=re.MULTILINE)[1:]
    assert len(risks) >= 15
    for risk in risks:
        title = risk.splitlines()[0]
        assert re.match(r"R\d+\. ", title), title
        for part in ("**Harm:**", "**Controls:**", "**Proof:**", "**What is left:**"):
            assert part in risk, f"{title}: {part}"
        proof = risk.split("**Proof:**")[1].split("**What is left:**")[0]
        assert TEST.search(proof) or ".test.ts" in proof, f"{title}: no test proves its controls"


def test_no_page_claims_that_the_system_complies() -> None:
    claims = re.compile(
        r"\b(?:is|are|fully) (?:compliant|certified)\b|\bcomplies with the AI Act\b", re.IGNORECASE
    )
    for page in PAGES:
        assert not claims.search(page.read_text(encoding="utf-8")), page.name
