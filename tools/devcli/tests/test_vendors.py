import httpx
import pytest
import respx

from hirevion_devcli.vendors import (
    DEEPGRAM_PROJECTS_URL,
    ELEVENLABS_VOICE,
    ELEVENLABS_VOICE_URL,
    GEMINI_MODELS_URL,
    NEMOTRON_CHAT_URL,
    OPENAI_MODELS_URL,
    OPENROUTER_KEY_URL,
    check_deepgram,
    check_elevenlabs,
    check_gemini,
    check_nemotron,
    check_openai,
    check_openrouter,
)

KEY = "test-" + "k" * 40


@respx.mock
def test_openai_valid_key_returns_models() -> None:
    route = respx.get(OPENAI_MODELS_URL).mock(
        return_value=httpx.Response(200, json={"data": [{"id": "model-b"}, {"id": "model-a"}]})
    )
    with httpx.Client() as client:
        result, models = check_openai(KEY, client)
    assert result.status == "ok"
    assert models == ["model-a", "model-b"]
    assert route.calls.last.request.headers["Authorization"] == f"Bearer {KEY}"


@respx.mock
def test_openai_rejected_key_fails_without_leaking_it() -> None:
    respx.get(OPENAI_MODELS_URL).mock(return_value=httpx.Response(401, json={"error": {}}))
    with httpx.Client() as client:
        result, models = check_openai(KEY, client)
    assert result.status == "fail"
    assert KEY not in result.detail
    assert models == []


@respx.mock
def test_openai_network_error_fails() -> None:
    respx.get(OPENAI_MODELS_URL).mock(side_effect=httpx.ConnectError("down"))
    with httpx.Client() as client:
        result, _ = check_openai(KEY, client)
    assert result.status == "fail"
    assert "network" in result.detail


@respx.mock
def test_gemini_valid_key_returns_models() -> None:
    route = respx.get(GEMINI_MODELS_URL).mock(
        return_value=httpx.Response(
            200, json={"models": [{"name": "models/gemini-b"}, {"name": "models/gemini-a"}]}
        )
    )
    with httpx.Client() as client:
        result, models = check_gemini(KEY, client)
    assert result.status == "ok"
    assert models == ["gemini-a", "gemini-b"]
    assert route.calls.last.request.headers["x-goog-api-key"] == KEY
    assert KEY not in str(route.calls.last.request.url)


@respx.mock
def test_gemini_rejected_key_fails_without_leaking_it() -> None:
    respx.get(GEMINI_MODELS_URL).mock(return_value=httpx.Response(400, json={"error": {}}))
    with httpx.Client() as client:
        result, models = check_gemini(KEY, client)
    assert result.status == "fail"
    assert KEY not in result.detail
    assert models == []


@respx.mock
def test_gemini_network_error_fails() -> None:
    respx.get(GEMINI_MODELS_URL).mock(side_effect=httpx.ConnectError("down"))
    with httpx.Client() as client:
        result, _ = check_gemini(KEY, client)
    assert result.status == "fail"
    assert "network" in result.detail


@respx.mock
def test_deepgram_valid_key() -> None:
    route = respx.get(DEEPGRAM_PROJECTS_URL).mock(
        return_value=httpx.Response(200, json={"projects": [{"project_id": "p1"}]})
    )
    with httpx.Client() as client:
        result = check_deepgram(KEY, client)
    assert result.status == "ok"
    assert route.calls.last.request.headers["Authorization"] == f"Token {KEY}"


@respx.mock
def test_deepgram_rejected_key_fails() -> None:
    respx.get(DEEPGRAM_PROJECTS_URL).mock(return_value=httpx.Response(401))
    with httpx.Client() as client:
        result = check_deepgram(KEY, client)
    assert result.status == "fail"
    assert KEY not in result.detail


@respx.mock
def test_deepgram_key_without_project_scope_warns() -> None:
    respx.get(DEEPGRAM_PROJECTS_URL).mock(return_value=httpx.Response(403))
    with httpx.Client() as client:
        result = check_deepgram(KEY, client)
    assert result.status == "warn"


@respx.mock
def test_openrouter_valid_key_reports_its_credit_without_the_key() -> None:
    route = respx.get(OPENROUTER_KEY_URL).mock(
        return_value=httpx.Response(
            200, json={"data": {"label": "sk-or-v1-abc...", "usage": 0.25, "limit": 10}}
        )
    )
    with httpx.Client() as client:
        result = check_openrouter(KEY, client)
    assert result.status == "ok"
    assert "sk-or" not in result.detail and KEY not in result.detail
    assert route.calls.last.request.headers["Authorization"] == f"Bearer {KEY}"


@respx.mock
def test_openrouter_rejected_key_fails() -> None:
    respx.get(OPENROUTER_KEY_URL).mock(return_value=httpx.Response(401, json={"error": {}}))
    with httpx.Client() as client:
        result = check_openrouter(KEY, client)
    assert result.status == "fail" and "401" in result.detail


@respx.mock
def test_nemotron_key_and_model_answer_one_token() -> None:
    route = respx.post(NEMOTRON_CHAT_URL).mock(
        return_value=httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
    )
    with httpx.Client() as client:
        result = check_nemotron(KEY, "nvidia/test-model", client)
    assert result.status == "ok" and "nvidia/test-model" in result.detail
    sent = route.calls.last.request
    assert sent.headers["Authorization"] == f"Bearer {KEY}"
    body = __import__("json").loads(sent.content)
    assert body["model"] == "nvidia/test-model" and body["max_tokens"] == 1


@respx.mock
def test_nemotron_names_a_rejected_key_or_an_unknown_model() -> None:
    respx.post(NEMOTRON_CHAT_URL).mock(
        side_effect=[httpx.Response(401, json={}), httpx.Response(404, json={})]
    )
    with httpx.Client() as client:
        rejected = check_nemotron(KEY, "nvidia/test-model", client)
        unknown = check_nemotron(KEY, "nvidia/test-model", client)
    assert rejected.status == "fail" and "key rejected" in rejected.detail
    assert unknown.status == "fail" and "nvidia/test-model" in unknown.detail
    assert KEY not in rejected.detail + unknown.detail


@respx.mock
@pytest.mark.parametrize(
    ("status", "body", "expected", "says"),
    [
        (200, {"name": "Monika Sogam"}, "ok", "Monika Sogam"),
        (401, {"detail": {"status": "invalid_api_key"}}, "fail", "key rejected"),
        (401, {"detail": {"status": "missing_permissions"}}, "warn", "can't read voices"),
        (404, {"detail": {"status": "voice_not_found"}}, "fail", "voice wasn't found"),
        (400, {"detail": "bad"}, "fail", "voice wasn't found"),
        (500, None, "fail", "HTTP 500"),
    ],
)
def test_elevenlabs_answers_for_its_key_and_the_interviewers_voice(
    status: int, body: object, expected: str, says: str
) -> None:
    route = respx.get(f"{ELEVENLABS_VOICE_URL}{ELEVENLABS_VOICE}").mock(
        return_value=httpx.Response(status, json=body)
    )
    with httpx.Client() as client:
        result = check_elevenlabs(KEY, client)
    assert result.status == expected and says in result.detail
    assert KEY not in result.detail
    assert route.calls.last.request.headers["xi-api-key"] == KEY


def test_the_doctor_checks_the_voice_the_interviewer_uses() -> None:
    from hirevion_interview_agent.settings import AgentSettings

    assert AgentSettings.model_fields["hv_elevenlabs_voice"].default == ELEVENLABS_VOICE
