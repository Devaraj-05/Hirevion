"""SCIM 2.0 provisioning (D4-4 SP-19; ADR-0101; RFC 7643 and RFC 7644) at `/api/v1/scim/v2`.

- **Authentication:** the organisation's SCIM token, `Authorization: Bearer hv_…`: an API key
  with the `scim` scope (`hirevion_core.identity.scim.token`). Without a live one the answer is
  401 with `WWW-Authenticate`; another API key is 403. Never a session, so CSRF can't apply.
- **Rate limit:** `SCIM_RATE` per token, with the `RateLimit` headers; 429 past it.
- **Answers** are `application/scim+json`. Every error, from a bad filter to a rate limit or the
  last-admin rule, is a SCIM error (`urn:ietf:params:scim:api:messages:2.0:Error`). Bodies are
  read as JSON whatever their content type, up to `MAX_BODY` (413 past it); a body that isn't
  JSON is a 400 `invalidSyntax`.
- **Routes:** the ServiceProviderConfig, the resource types and the schemas; `Users` and
  `Groups` with list, `.search`, create, get, replace, patch and delete. A root `.search` is
  501, an unknown path 404 and another method on a known one 405. The routes stay out of the
  OpenAPI document: RFC 7644 and `/Schemas` describe them.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse

from hirevion_api.deps import client_ip, get_db
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import enforce
from hirevion_api.routing import API_PREFIX, api_router
from hirevion_core.access.errors import AccessError
from hirevion_core.api_keys import authenticate
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.identity.scim import groups, users
from hirevion_core.identity.scim.context import ScimContext
from hirevion_core.identity.scim.errors import ScimError, invalid_syntax, invalid_value
from hirevion_core.identity.scim.filters import AttrPath, parse_attribute_list
from hirevion_core.identity.scim.schema import (
    MAX_RESULTS,
    RESOURCES,
    list_response,
    resource_type,
    schema_document,
    service_provider_config,
)
from hirevion_core.identity.scim.token import SCIM_SCOPE
from hirevion_core.ratelimit import RateRule

SCIM_PATH = "/scim/v2"
MEDIA_TYPE = "application/scim+json"
MAX_BODY = 1024 * 1024
SCIM_RATE = RateRule("scim", limit=3000, period_seconds=60)
ENDPOINTS = {
    "serviceproviderconfig": ("GET",),
    "resourcetypes": ("GET",),
    "schemas": ("GET",),
    "users": ("GET", "POST"),
    "groups": ("GET", "POST"),
}
ITEM_METHODS = ("GET", "PUT", "PATCH", "DELETE")

router = api_router(tags=["scim"], include_in_schema=False)


def scim_response(
    content: Any, status_code: int = 200, headers: Mapping[str, str] | None = None
) -> JSONResponse:
    return JSONResponse(content, status_code=status_code, media_type=MEDIA_TYPE, headers=headers)


def scim_error_response(error: ScimError, request: Request | None = None) -> JSONResponse:
    headers = {**_rate_headers(request), **error.headers} if request else error.headers
    return scim_response(error.body(), error.status, headers)


def _rate_headers(request: Request | None) -> dict[str, str]:
    return dict(getattr(request.state, "rate_headers", {})) if request is not None else {}


def _base(request: Request) -> str:
    return f"{request.app.state.identity.web_origin.rstrip('/')}{API_PREFIX}{SCIM_PATH}"


async def scim_context(request: Request, response: Response) -> ScimContext:
    """The calling token's organisation, if the token is live and holds the `scim` scope."""
    header = request.headers.get("authorization", "")
    presented = header[7:].strip() if header[:7].lower() == "bearer " else ""
    principal = None
    if presented:
        async with get_db(request).tenant(PLATFORM_ORGANIZATION_ID) as session:
            principal = await authenticate(session, presented)
    if principal is None or principal.organization_id == PLATFORM_ORGANIZATION_ID:
        raise ScimError(
            401,
            "Send the organisation's SCIM token as `Authorization: Bearer hv_…`.",
            headers={"WWW-Authenticate": 'Bearer realm="hirevion-scim"'},
        )
    try:
        await enforce(request, response, SCIM_RATE, f"key:{principal.key_id}")
    except ProblemError as error:
        raise ScimError(
            error.status, error.detail or error.title, headers=getattr(error, "headers", None)
        ) from error
    request.state.rate_headers = {
        key: value for key, value in response.headers.items() if key.lower().startswith("ratelimit")
    }
    if SCIM_SCOPE not in principal.scopes:
        raise ScimError(403, "This API key isn't the organisation's SCIM token.")
    return ScimContext(
        organization_id=principal.organization_id,
        key_id=principal.key_id,
        base=_base(request),
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )


Context = Depends(scim_context)


async def _body(request: Request) -> Any:
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise ScimError(413, f"The body is larger than {MAX_BODY} bytes")
    try:
        return json.loads(raw)
    except ValueError as error:
        raise invalid_syntax("The body isn't valid JSON") from error


async def _run(
    request: Request,
    context: ScimContext,
    work: Callable[[Any], Awaitable[Any]],
) -> Any:
    """Runs `work` in the token's organisation; the rules' refusals become SCIM errors."""
    try:
        async with get_db(request).tenant(context.organization_id) as session:
            return await work(session)
    except AccessError as error:
        status = 400 if error.status == 422 else error.status
        detail = error.title if not error.detail else f"{error.title}. {error.detail}"
        raise ScimError(status, detail, "invalidValue" if status == 400 else None) from error


def _count(value: Any) -> int:
    if value is None or value == "":
        return MAX_RESULTS
    try:
        return max(0, min(int(value), MAX_RESULTS))
    except (TypeError, ValueError) as error:
        raise invalid_value("count is a number") from error


def _start(value: Any) -> int:
    if value is None or value == "":
        return 1
    try:
        return max(1, int(value))
    except (TypeError, ValueError) as error:
        raise invalid_value("startIndex is a number") from error


def _names(value: Any) -> list[AttrPath]:
    if isinstance(value, list):
        value = ",".join(str(item) for item in value)
    return parse_attribute_list(value if isinstance(value, str) else None)


def _parameters(source: Mapping[str, Any]) -> dict[str, Any]:
    def get(name: str) -> Any:
        return next((v for k, v in source.items() if k.lower() == name.lower()), None)

    filter_text = get("filter")
    if filter_text is not None and not isinstance(filter_text, str):
        raise invalid_value("filter is a string")
    return {
        "filter_text": filter_text or None,
        "start": _start(get("startIndex")),
        "count": _count(get("count")),
        "attributes": _names(get("attributes")),
        "excluded": _names(get("excludedAttributes")),
    }


def _projection(request: Request) -> dict[str, list[AttrPath]]:
    return {
        "attributes": _names(request.query_params.get("attributes")),
        "excluded": _names(request.query_params.get("excludedAttributes")),
    }


def _created(document: dict[str, Any], request: Request) -> JSONResponse:
    headers = {**_rate_headers(request), "Location": document["meta"]["location"]}
    return scim_response(document, 201, headers)


def _ok(document: Any, request: Request) -> JSONResponse:
    return scim_response(document, 200, _rate_headers(request))


# Discovery


@router.get(f"{SCIM_PATH}/ServiceProviderConfig")
async def scim_service_provider_config(
    request: Request, context: ScimContext = Context
) -> JSONResponse:
    return _ok(service_provider_config(context.base), request)


@router.get(f"{SCIM_PATH}/ResourceTypes")
async def scim_resource_types(request: Request, context: ScimContext = Context) -> JSONResponse:
    found = [resource_type(resource, context.base) for resource in RESOURCES]
    return _ok(list_response(found, total=len(found), start=1), request)


@router.get(f"{SCIM_PATH}/ResourceTypes/{{name}}")
async def scim_resource_type(
    name: str, request: Request, context: ScimContext = Context
) -> JSONResponse:
    for resource in RESOURCES:
        if resource.name == name:
            return _ok(resource_type(resource, context.base), request)
    raise ScimError(404, f"No resource type {name}")


@router.get(f"{SCIM_PATH}/Schemas")
async def scim_schemas(request: Request, context: ScimContext = Context) -> JSONResponse:
    found = [schema_document(resource, context.base) for resource in RESOURCES]
    return _ok(list_response(found, total=len(found), start=1), request)


@router.get(f"{SCIM_PATH}/Schemas/{{urn}}")
async def scim_schema(urn: str, request: Request, context: ScimContext = Context) -> JSONResponse:
    for resource in RESOURCES:
        if resource.schema == urn:
            return _ok(schema_document(resource, context.base), request)
    raise ScimError(404, f"No schema {urn}")


@router.post(f"{SCIM_PATH}/.search")
async def scim_search_everything(context: ScimContext = Context) -> JSONResponse:
    raise ScimError(501, "Search Users or Groups instead (POST /Users/.search).")


# Users


@router.get(f"{SCIM_PATH}/Users")
async def scim_list_users(request: Request, context: ScimContext = Context) -> JSONResponse:
    parameters = _parameters(request.query_params)
    found = await _run(request, context, lambda s: users.list_users(s, context, **parameters))
    return _ok(found, request)


@router.post(f"{SCIM_PATH}/Users/.search")
async def scim_search_users(request: Request, context: ScimContext = Context) -> JSONResponse:
    body = await _body(request)
    if not isinstance(body, Mapping):
        raise invalid_syntax("A search takes a SearchRequest object")
    parameters = _parameters(body)
    found = await _run(request, context, lambda s: users.list_users(s, context, **parameters))
    return _ok(found, request)


@router.post(f"{SCIM_PATH}/Users")
async def scim_create_user(request: Request, context: ScimContext = Context) -> JSONResponse:
    body = await _body(request)
    created = await _run(request, context, lambda s: users.create_user(s, context, body))
    return _created(created, request)


@router.get(f"{SCIM_PATH}/Users/{{user_id}}")
async def scim_get_user(
    user_id: str, request: Request, context: ScimContext = Context
) -> JSONResponse:
    projection = _projection(request)
    found = await _run(
        request, context, lambda s: users.get_user(s, context, user_id, **projection)
    )
    return _ok(found, request)


@router.put(f"{SCIM_PATH}/Users/{{user_id}}")
async def scim_replace_user(
    user_id: str, request: Request, context: ScimContext = Context
) -> JSONResponse:
    body = await _body(request)
    found = await _run(request, context, lambda s: users.replace_user(s, context, user_id, body))
    return _ok(found, request)


@router.patch(f"{SCIM_PATH}/Users/{{user_id}}")
async def scim_patch_user(
    user_id: str, request: Request, context: ScimContext = Context
) -> JSONResponse:
    body = await _body(request)
    found = await _run(request, context, lambda s: users.patch_user(s, context, user_id, body))
    return _ok(found, request)


@router.delete(f"{SCIM_PATH}/Users/{{user_id}}", status_code=204)
async def scim_delete_user(
    user_id: str, request: Request, context: ScimContext = Context
) -> Response:
    await _run(request, context, lambda s: users.delete_user(s, context, user_id))
    return Response(status_code=204, headers=_rate_headers(request))


# Groups


@router.get(f"{SCIM_PATH}/Groups")
async def scim_list_groups(request: Request, context: ScimContext = Context) -> JSONResponse:
    parameters = _parameters(request.query_params)
    found = await _run(request, context, lambda s: groups.list_groups(s, context, **parameters))
    return _ok(found, request)


@router.post(f"{SCIM_PATH}/Groups/.search")
async def scim_search_groups(request: Request, context: ScimContext = Context) -> JSONResponse:
    body = await _body(request)
    if not isinstance(body, Mapping):
        raise invalid_syntax("A search takes a SearchRequest object")
    parameters = _parameters(body)
    found = await _run(request, context, lambda s: groups.list_groups(s, context, **parameters))
    return _ok(found, request)


@router.post(f"{SCIM_PATH}/Groups")
async def scim_create_group(request: Request, context: ScimContext = Context) -> JSONResponse:
    body = await _body(request)
    created = await _run(request, context, lambda s: groups.create_group(s, context, body))
    return _created(created, request)


@router.get(f"{SCIM_PATH}/Groups/{{group_id}}")
async def scim_get_group(
    group_id: str, request: Request, context: ScimContext = Context
) -> JSONResponse:
    projection = _projection(request)
    found = await _run(
        request, context, lambda s: groups.get_group(s, context, group_id, **projection)
    )
    return _ok(found, request)


@router.put(f"{SCIM_PATH}/Groups/{{group_id}}")
async def scim_replace_group(
    group_id: str, request: Request, context: ScimContext = Context
) -> JSONResponse:
    body = await _body(request)
    found = await _run(request, context, lambda s: groups.replace_group(s, context, group_id, body))
    return _ok(found, request)


@router.patch(f"{SCIM_PATH}/Groups/{{group_id}}")
async def scim_patch_group(
    group_id: str, request: Request, context: ScimContext = Context
) -> JSONResponse:
    body = await _body(request)
    found = await _run(request, context, lambda s: groups.patch_group(s, context, group_id, body))
    return _ok(found, request)


@router.delete(f"{SCIM_PATH}/Groups/{{group_id}}", status_code=204)
async def scim_delete_group(
    group_id: str, request: Request, context: ScimContext = Context
) -> Response:
    await _run(request, context, lambda s: groups.delete_group(s, context, group_id))
    return Response(status_code=204, headers=_rate_headers(request))


# Everything else under the service: 404, or 405 for another method on a known path.


@router.api_route(f"{SCIM_PATH}/{{rest:path}}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def scim_elsewhere(rest: str, request: Request, context: ScimContext = Context) -> None:
    parts = [part for part in rest.split("/") if part]
    endpoint = parts[0].lower() if parts else ""
    allowed: tuple[str, ...] | None = None
    if endpoint in ENDPOINTS and len(parts) == 1:
        allowed = ENDPOINTS[endpoint]
    elif endpoint in ("users", "groups") and len(parts) == 2:
        allowed = ITEM_METHODS
    elif endpoint in ("schemas", "resourcetypes") and len(parts) == 2:
        allowed = ("GET",)
    if allowed is not None and request.method not in allowed:
        methods = ", ".join(allowed)
        raise ScimError(405, f"This path takes {methods}", headers={"Allow": methods})
    raise ScimError(404, f"Nothing at {SCIM_PATH}/{rest}")


def install_scim_handlers(app: Any) -> None:
    async def handle(request: Request, error: Exception) -> JSONResponse:
        scim = error if isinstance(error, ScimError) else ScimError(500, "Something went wrong")
        return scim_error_response(scim, request)

    app.add_exception_handler(ScimError, handle)
