"""The resources Hirevion serves over SCIM, and what the protocol says about them (RFC 7643 §2,
§4, §7; RFC 7644 §3.4.2.5, §4).

- **Users** carry `userName`, `name` (formatted, given and family names), `displayName`,
  `active`, `emails` and the read-only `groups`; **groups** carry `displayName` and `members`.
  Both have the common `id`, `externalId` and `meta`. Other attributes (titles, addresses, the
  enterprise extension, passwords) are not kept: a request's are dropped, never refused.
- **`writable`** turns a POST or PUT body into the attributes a client may set, under their
  own names: names match without regard to case, `true`/`false` strings become booleans (as
  Entra ID sends them), and empty values are unassigned. A value of the wrong type is a 400
  `invalidValue`.
- **`project`** applies `attributes` or `excludedAttributes` to a rendered resource; `id` and
  `schemas` always stay.
- **Discovery:** the ServiceProviderConfig (PATCH and filters; no bulk, sorting, ETags or
  password changes; bearer tokens), the resource types and the schemas.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from hirevion_core.identity.scim.errors import invalid_value
from hirevion_core.identity.scim.filters import AttrPath

USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
GROUP_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Group"
LIST_RESPONSE = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
PATCH_OP = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
SEARCH_REQUEST = "urn:ietf:params:scim:api:messages:2.0:SearchRequest"
SPC_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"
RESOURCE_TYPE_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:ResourceType"
SCHEMA_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Schema"
MAX_RESULTS = 200
ALWAYS = ("schemas", "id")


@dataclass(frozen=True, slots=True)
class Attribute:
    name: str
    type: str = "string"
    multi: bool = False
    required: bool = False
    case_exact: bool = False
    mutability: str = "readWrite"
    returned: str = "default"
    uniqueness: str = "none"
    sub: tuple[Attribute, ...] = ()
    canonical: tuple[str, ...] = ()
    references: tuple[str, ...] = ()
    max_length: int = 1024
    description: str = ""

    def child(self, name: str) -> Attribute | None:
        wanted = name.lower()
        return next((sub for sub in self.sub if sub.name.lower() == wanted), None)

    @property
    def read_only(self) -> bool:
        return self.mutability == "readOnly"


@dataclass(frozen=True, slots=True)
class ResourceSchema:
    name: str
    endpoint: str
    schema: str
    description: str
    attributes: tuple[Attribute, ...]

    def attribute(self, name: str) -> Attribute | None:
        wanted = name.lower()
        return next(
            (item for item in (*COMMON, *self.attributes) if item.name.lower() == wanted), None
        )

    def owns(self, path: AttrPath) -> bool:
        return path.schema is None or path.schema == self.schema.lower()


COMMON = (
    Attribute(
        "id",
        case_exact=True,
        mutability="readOnly",
        returned="always",
        uniqueness="server",
        description="The resource's id, set by Hirevion.",
    ),
    Attribute("externalId", case_exact=True, description="The provider's id for the resource."),
    Attribute(
        "meta",
        "complex",
        mutability="readOnly",
        sub=(
            Attribute("resourceType", mutability="readOnly", case_exact=True),
            Attribute("created", "dateTime", mutability="readOnly"),
            Attribute("lastModified", "dateTime", mutability="readOnly"),
            Attribute("location", "reference", mutability="readOnly", case_exact=True),
        ),
    ),
)

USER = ResourceSchema(
    name="User",
    endpoint="/Users",
    schema=USER_SCHEMA,
    description="A Hirevion account of the organisation",
    attributes=(
        Attribute(
            "userName",
            required=True,
            uniqueness="server",
            max_length=256,
            description="The account's unique name in the provider, often its email address.",
        ),
        Attribute(
            "name",
            "complex",
            sub=(
                Attribute("formatted", max_length=200, description="The full name."),
                Attribute("familyName", max_length=200, description="The family name."),
                Attribute("givenName", max_length=200, description="The given name."),
            ),
            description="The person's name.",
        ),
        Attribute("displayName", max_length=200, description="The name shown in Hirevion."),
        Attribute("active", "boolean", description="Whether the account may sign in."),
        Attribute(
            "emails",
            "complex",
            multi=True,
            required=True,
            sub=(
                Attribute("value", required=True, max_length=254, description="The address."),
                Attribute(
                    "type",
                    max_length=64,
                    canonical=("work", "home", "other"),
                    description="What kind of address it is.",
                ),
                Attribute("primary", "boolean", description="The account's own address."),
            ),
            description=(
                "Email addresses. The primary one (else the work one, else the first) is the "
                "account's; without any, a userName that is an email address is."
            ),
        ),
        Attribute(
            "groups",
            "complex",
            multi=True,
            mutability="readOnly",
            sub=(
                Attribute("value", mutability="readOnly", case_exact=True),
                Attribute("$ref", "reference", mutability="readOnly", references=("Group",)),
                Attribute("display", mutability="readOnly"),
                Attribute("type", mutability="readOnly", canonical=("direct",)),
            ),
            description="The groups the account is in, changed through the groups.",
        ),
    ),
)

GROUP = ResourceSchema(
    name="Group",
    endpoint="/Groups",
    schema=GROUP_SCHEMA,
    description="A group of the organisation's accounts; mapped groups give roles",
    attributes=(
        Attribute(
            "displayName",
            required=True,
            uniqueness="server",
            max_length=256,
            description="The group's name, unique in the organisation.",
        ),
        Attribute(
            "members",
            "complex",
            multi=True,
            sub=(
                Attribute(
                    "value",
                    required=True,
                    mutability="immutable",
                    case_exact=True,
                    description="The member's id.",
                ),
                Attribute("$ref", "reference", mutability="immutable", references=("User",)),
                Attribute("display", mutability="readOnly"),
                Attribute("type", mutability="immutable", canonical=("User",)),
            ),
            description="The group's members: accounts only.",
        ),
    ),
)

RESOURCES = (USER, GROUP)


# Request bodies


def _strip_urn(key: str, resource: ResourceSchema) -> str | None:
    """A body key without our schema's URN; None for another schema's attribute."""
    if ":" not in key:
        return key
    prefix, _, rest = key.rpartition(":")
    return rest if prefix.lower() == resource.schema.lower() and rest else None


def writable(resource: ResourceSchema, body: Mapping[str, Any]) -> dict[str, Any]:
    """A POST or PUT body's attributes a client may set, checked, under their own names."""
    kept: dict[str, Any] = {}
    for key, value in body.items():
        if key.lower() == "schemas":
            continue
        if key.lower() == resource.schema.lower():
            if isinstance(value, Mapping):
                kept.update(writable(resource, value))
            continue
        name = _strip_urn(key, resource)
        attribute = resource.attribute(name) if name else None
        if attribute is None or attribute.read_only:
            continue
        coerced = coerce(attribute, value)
        if coerced is not None:
            kept[attribute.name] = coerced
    return kept


def coerce(attribute: Attribute, value: Any) -> Any:
    """A value checked against its attribute; None when it is unassigned."""
    if value is None:
        return None
    if attribute.multi:
        items = value if isinstance(value, list) else [value]
        kept = [
            found for found in (_single(attribute, item) for item in items) if found is not None
        ]
        return kept or None
    return _single(attribute, value)


def _single(attribute: Attribute, value: Any) -> Any:
    if value is None:
        return None
    if attribute.type == "complex":
        if not isinstance(value, Mapping):
            raise invalid_value(f"{attribute.name} takes an object")
        kept: dict[str, Any] = {}
        for key, item in value.items():
            sub = attribute.child(key)
            if sub is None or sub.read_only:
                continue
            coerced = _single(sub, item)
            if coerced is not None:
                kept[sub.name] = coerced
        if not kept:
            return None
        missing = [sub.name for sub in attribute.sub if sub.required and sub.name not in kept]
        if missing:
            raise invalid_value(f"{attribute.name} needs {', '.join(missing)}")
        return kept
    if attribute.type == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            return value.strip().lower() == "true"
        raise invalid_value(f"{attribute.name} takes true or false")
    if not isinstance(value, str):
        raise invalid_value(f"{attribute.name} takes a string")
    if len(value) > attribute.max_length:
        raise invalid_value(f"{attribute.name} is longer than {attribute.max_length} characters")
    return value if value != "" else None


# Projections


def _wanted(paths: list[AttrPath], resource: ResourceSchema) -> dict[str, set[str] | None]:
    """Top-level names (lower case) to the sub-attributes named, or None for all of them."""
    wanted: dict[str, set[str] | None] = {}
    for path in paths:
        if not resource.owns(path):
            continue
        if path.sub is None:
            wanted[path.attribute] = None
        elif path.attribute not in wanted or wanted[path.attribute] is not None:
            subs = wanted.get(path.attribute) or set()
            subs.add(path.sub)
            wanted[path.attribute] = subs
    return wanted


def _subset(value: Any, subs: set[str], keep: bool) -> Any:
    def one(item: Any) -> Any:
        if not isinstance(item, Mapping):
            return item
        return {k: v for k, v in item.items() if (k.lower() in subs) == keep}

    if isinstance(value, list):
        items = [one(item) for item in value]
        return [item for item in items if item] or None
    return one(value) or None


def project(
    document: Mapping[str, Any],
    resource: ResourceSchema,
    *,
    attributes: list[AttrPath],
    excluded: list[AttrPath],
) -> dict[str, Any]:
    """A rendered resource with only the attributes asked for, or without those excluded."""
    if attributes:
        wanted = _wanted(attributes, resource)
        kept: dict[str, Any] = {}
        for key, value in document.items():
            name = key.lower()
            if key in ALWAYS:
                kept[key] = value
            elif name in wanted:
                subs = wanted[name]
                trimmed = value if subs is None else _subset(value, subs, keep=True)
                if trimmed is not None:
                    kept[key] = trimmed
        return kept
    if excluded:
        dropped = _wanted(excluded, resource)
        kept = {}
        for key, value in document.items():
            name = key.lower()
            if key in ALWAYS or name not in dropped:
                kept[key] = value
                continue
            subs = dropped[name]
            if subs is not None:
                trimmed = _subset(value, subs, keep=False)
                if trimmed is not None:
                    kept[key] = trimmed
        return kept
    return dict(document)


# Discovery


def _meta(resource_type: str, location: str) -> dict[str, str]:
    return {"resourceType": resource_type, "location": location}


def service_provider_config(base: str) -> dict[str, Any]:
    return {
        "schemas": [SPC_SCHEMA],
        "patch": {"supported": True},
        "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
        "filter": {"supported": True, "maxResults": MAX_RESULTS},
        "changePassword": {"supported": False},
        "sort": {"supported": False},
        "etag": {"supported": False},
        "authenticationSchemes": [
            {
                "type": "oauthbearertoken",
                "name": "Bearer token",
                "description": "The organisation's SCIM token, as `Authorization: Bearer hv_…`.",
                "primary": True,
            }
        ],
        "meta": _meta("ServiceProviderConfig", f"{base}/ServiceProviderConfig"),
    }


def resource_type(resource: ResourceSchema, base: str) -> dict[str, Any]:
    return {
        "schemas": [RESOURCE_TYPE_SCHEMA],
        "id": resource.name,
        "name": resource.name,
        "endpoint": resource.endpoint,
        "description": resource.description,
        "schema": resource.schema,
        "meta": _meta("ResourceType", f"{base}/ResourceTypes/{resource.name}"),
    }


def _attribute_document(attribute: Attribute) -> dict[str, Any]:
    document: dict[str, Any] = {
        "name": attribute.name,
        "type": attribute.type,
        "multiValued": attribute.multi,
        "description": attribute.description,
        "required": attribute.required,
        "caseExact": attribute.case_exact,
        "mutability": attribute.mutability,
        "returned": attribute.returned,
        "uniqueness": attribute.uniqueness,
    }
    if attribute.canonical:
        document["canonicalValues"] = list(attribute.canonical)
    if attribute.references:
        document["referenceTypes"] = list(attribute.references)
    if attribute.sub:
        document["subAttributes"] = [_attribute_document(sub) for sub in attribute.sub]
    return document


def schema_document(resource: ResourceSchema, base: str) -> dict[str, Any]:
    return {
        "schemas": [SCHEMA_SCHEMA],
        "id": resource.schema,
        "name": resource.name,
        "description": resource.description,
        "attributes": [_attribute_document(attribute) for attribute in resource.attributes],
        "meta": _meta("Schema", f"{base}/Schemas/{resource.schema}"),
    }


def list_response(resources: list[dict[str, Any]], *, total: int, start: int) -> dict[str, Any]:
    return {
        "schemas": [LIST_RESPONSE],
        "totalResults": total,
        "startIndex": start,
        "itemsPerPage": len(resources),
        "Resources": resources,
    }
