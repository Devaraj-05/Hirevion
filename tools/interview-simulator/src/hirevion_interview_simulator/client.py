"""What the desktop app does on the wire (`candidate-auth.md`, `interview-session.md`): one
P-256 device key, a fresh DPoP proof per request (RFC 9449), access and interview-session
tokens bound to it."""

from __future__ import annotations

import base64
import hashlib
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec

USER_AGENT = "HirevionInterview/{version} (Windows 26200; x64)"
APP = {"channel": "stable", "os": "Windows 11 26200", "arch": "x64"}
CodeSource = Callable[[str], Awaitable[str]]


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class SimulatorError(Exception):
    def __init__(self, response: httpx.Response) -> None:
        super().__init__(
            f"{response.request.method} {response.request.url.path}: "
            f"{response.status_code} {response.text[:300]}"
        )
        self.response = response
        self.status = response.status_code
        try:
            self.code = str(response.json().get("code"))
        except ValueError:
            self.code = ""


class DesktopClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        base_url: str,
        app_version: str = "1.4.0",
        device_name: str = "SIM-DESKTOP",
    ) -> None:
        self.http = http
        self.base_url = base_url.rstrip("/")
        self.app_version = app_version
        self.device_name = device_name
        # As the desktop app's device key: DPoP's ES256 is P-256.
        # nosemgrep: python.cryptography.security.insufficient-ec-key-size.insufficient-ec-key-size
        self.key = ec.generate_private_key(ec.SECP256R1())
        numbers = self.key.public_key().public_numbers()
        self.jwk = {
            "kty": "EC",
            "crv": "P-256",
            "x": b64url(numbers.x.to_bytes(32, "big")),
            "y": b64url(numbers.y.to_bytes(32, "big")),
        }
        self.access: str | None = None
        self.refresh: str | None = None
        self.session_tokens: dict[str, str] = {}

    def proof(self, method: str, path: str, token: str | None = None) -> str:
        claims: dict[str, Any] = {
            "jti": str(uuid.uuid4()),
            "htm": method,
            "htu": f"{self.base_url}/api/v1{path}",
            "iat": int(time.time()),
        }
        if token is not None:
            claims["ath"] = b64url(hashlib.sha256(token.encode()).digest())
        return jwt.encode(
            claims, self.key, algorithm="ES256", headers={"typ": "dpop+jwt", "jwk": self.jwk}
        )

    def app_statement(self, interview_id: str, nonce: str, **says: Any) -> str:
        """What the app says it is, for the server's app check (ADR-0115). Simulated: the program
        file is this client's version text."""
        claims = {
            "nonce": nonce,
            "interview_id": interview_id,
            "version": self.app_version,
            "channel": APP["channel"],
            "arch": "x86_64",
            "executable_sha256": hashlib.sha256(self.app_version.encode()).hexdigest(),
            "signature": "none",
            "debugger": False,
            "environment": [],
            "iat": time.time(),
            "clock": time.time(),
            **says,
        }
        return jwt.encode(
            claims,
            self.key,
            algorithm="ES256",
            headers={"typ": "hv-app-check+jwt", "jwk": self.jwk},
        )

    async def call(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        token: str | None = None,
    ) -> httpx.Response:
        headers = {
            "DPoP": self.proof(method, path, token),
            "User-Agent": USER_AGENT.format(version=self.app_version),
        }
        if token is not None:
            headers["Authorization"] = f"DPoP {token}"
        return await self.http.request(
            method, f"{self.base_url}/api/v1{path}", json=json, headers=headers
        )

    async def _ok(self, response: httpx.Response) -> Any:
        if response.status_code >= 400:
            raise SimulatorError(response)
        return response.json() if response.content else None

    async def login(self, email: str, password: str, *, code: CodeSource | None = None) -> Any:
        body = {
            "email": email,
            "password": password,
            "app": {"version": self.app_version, **APP},
            "device": {"name": self.device_name},
        }
        answer = await self._ok(await self.call("POST", "/candidate-auth/login", json=body))
        if answer.get("status") == "otp_required":
            if code is None:
                raise RuntimeError("this device needs an emailed code; pass `code`")
            answer = await self._ok(
                await self.call(
                    "POST",
                    "/candidate-auth/otp/verify",
                    json={
                        "challenge_id": answer["challenge_id"],
                        "code": await code(answer["challenge_id"]),
                    },
                )
            )
        self.access, self.refresh = answer["access_token"], answer["refresh_token"]
        return answer

    async def session_token(self, interview_id: str) -> str:
        path = f"/candidate-auth/interviews/{interview_id}/session-token"
        answer = await self._ok(await self.call("POST", path, token=self.access))
        self.session_tokens[interview_id] = answer["session_token"]
        return str(answer["session_token"])

    async def interview(
        self, method: str, interview_id: str, action: str, json: dict[str, Any] | None = None
    ) -> httpx.Response:
        token = self.session_tokens.get(interview_id) or await self.session_token(interview_id)
        return await self.call(
            method, f"/interviews/{interview_id}/{action}", json=json, token=token
        )

    async def briefing(self, interview_id: str) -> Any:
        return await self._ok(await self.interview("GET", interview_id, "briefing"))

    async def system_check(self, interview_id: str, checks: list[str]) -> Any:
        names = set(checks) | {"cpu", "memory", "disk", "webview2"}
        results = [
            {"check": name, "status": "pass", "value": "simulated"} for name in sorted(names)
        ]
        body = {"app_version": self.app_version, "os": APP["os"], "results": results}
        return await self._ok(await self.interview("POST", interview_id, "system-checks", body))

    async def consent(
        self, interview_id: str, notice: dict[str, Any], *, accept: bool = True
    ) -> Any:
        body = {
            "notice_version": notice["version"],
            "items": [{"purpose": item["purpose"], "accepted": accept} for item in notice["items"]],
        }
        return await self._ok(await self.interview("POST", interview_id, "consents", body))

    async def identity_photo(
        self, interview_id: str, kind: str, picture: bytes, **about: Any
    ) -> httpx.Response:
        """A photo of the candidate, of their ID, or a still (Q124)."""
        body = {"kind": kind, "image": base64.b64encode(picture).decode(), **about}
        return await self.interview("POST", interview_id, "identity-photos", body)

    async def app_check(self, interview_id: str, nonce: str | None = None, **says: Any) -> Any:
        """Answers the server's question what this app is; asks for a number first unless a
        heartbeat brought one."""
        path = f"/interviews/{interview_id}/app-check"
        if nonce is None:
            asked = await self._ok(
                await self.session_call("POST", interview_id, f"{path}/challenge")
            )
            nonce = str(asked["nonce"])
        body = {"statement": self.app_statement(interview_id, nonce, **says)}
        return await self._ok(await self.session_call("POST", interview_id, path, body))

    async def request_accommodation(self, interview_id: str, kinds: list[str], note: str) -> Any:
        body = {"kinds": kinds, "note": note}
        return await self._ok(await self.interview("POST", interview_id, "accommodations", body))

    async def ask_for_help(self, interview_id: str, reason: str, note: str | None = None) -> Any:
        body = {"reason": reason, "note": note}
        return await self._ok(await self.interview("POST", interview_id, "help", body))

    async def help(self, interview_id: str, step: str = "", text: str | None = None) -> Any:
        """The request as it stands, or one more step of it (`messages`, `close`, `continue`)."""
        if not step:
            return await self._ok(await self.interview("GET", interview_id, "help"))
        body = {"text": text} if text is not None else None
        return await self._ok(await self.interview("POST", interview_id, f"help/{step}", body))

    async def report_problem(self, interview_id: str, note: str, log: str, **says: Any) -> Any:
        """Sends a technical problem, with the app's log, as the candidate agreed to."""
        body = {
            "agreed_to": "1",
            "client": "app",
            "app_version": "1.0.0",
            "os": "Windows 11",
            "note": note,
            "log": log,
            **says,
        }
        return await self._ok(await self.interview("POST", interview_id, "problem-reports", body))

    async def start(self, interview_id: str, system_check_id: str, consent_id: str) -> Any:
        body = {"system_check_id": system_check_id, "consent_id": consent_id}
        return await self._ok(await self.interview("POST", interview_id, "start", body))

    async def state(self, interview_id: str) -> Any:
        return (await self._ok(await self.interview("GET", interview_id, "session")))["state"]

    async def workspace(
        self, interview_id: str, question_id: str, content: str, language: str = "python"
    ) -> httpx.Response:
        body = {
            "question_id": question_id,
            "kind": "code",
            "language": language,
            "content": content,
        }
        return await self.interview("POST", interview_id, "workspace", body)

    async def coding_question(self, interview_id: str) -> Any:
        return (await self._ok(await self.interview("GET", interview_id, "coding")))["question"]

    async def coding_telemetry(
        self, interview_id: str, question_id: str, events: list[dict[str, Any]]
    ) -> httpx.Response:
        body = {"question_id": question_id, "events": events}
        return await self.interview("POST", interview_id, "coding/telemetry", body)

    async def submit_code(
        self, interview_id: str, question_id: str, language: str, code: str
    ) -> httpx.Response:
        body = {"question_id": question_id, "language": language, "code": code}
        return await self.interview("POST", interview_id, "coding/submissions", body)

    async def session_call(
        self, method: str, interview_id: str, path: str, json: dict[str, Any] | None = None
    ) -> httpx.Response:
        """A call outside `/interviews/{id}/...` (proctoring, recordings) with the interview's
        session token, as the desktop makes them."""
        token = self.session_tokens.get(interview_id) or await self.session_token(interview_id)
        return await self.call(method, path, json=json, token=token)

    async def open_proctor_session(self, interview_id: str, app_version: str | None = None) -> Any:
        body = {"interview_id": interview_id, "app_version": app_version or self.app_version}
        return await self._ok(
            await self.session_call("POST", interview_id, "/proctoring/session", body)
        )

    async def proctor_events(
        self, interview_id: str, proctor_session_id: str, events: list[dict[str, Any]]
    ) -> Any:
        body = {"proctor_session_id": proctor_session_id, "events": events}
        return await self._ok(
            await self.session_call("POST", interview_id, "/proctoring/events", body)
        )

    async def proctor_heartbeat(
        self, interview_id: str, proctor_session_id: str, **changes: Any
    ) -> Any:
        body = {
            "proctor_session_id": proctor_session_id,
            "seq_high": 0,
            "camera": "on",
            "mic": "on",
            "screen": "capturing",
            "third_eye": "not_required",
            "displays": 1,
            **changes,
        }
        return await self._ok(
            await self.session_call("POST", interview_id, "/proctoring/heartbeat", body)
        )

    async def ask_segment_upload(self, interview_id: str, body: dict[str, Any]) -> Any:
        return await self._ok(
            await self.session_call("POST", interview_id, "/recordings/segments", body)
        )

    async def acknowledge_segment(self, interview_id: str, segment_id: str, sha256: str) -> Any:
        path = f"/recordings/segments/{segment_id}/ack"
        return await self._ok(
            await self.session_call("POST", interview_id, path, {"sha256": sha256})
        )

    async def complete(self, interview_id: str, reason: str = "finished") -> Any:
        body = {"reason": reason}
        return await self._ok(await self.interview("POST", interview_id, "complete", body))
