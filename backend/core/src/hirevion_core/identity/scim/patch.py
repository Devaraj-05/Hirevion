"""SCIM PATCH (RFC 7644 §3.5.2) on a resource's writable document.

The operations apply in order to a copy of the document; the caller then saves the result as a
PUT would, so every rule of a replacement holds after a PATCH too.

- **Operations:** `add`, `replace` and `remove`, in any case (Entra ID sends `Replace`). A body
  that isn't a PatchOp with at least one operation is a 400 `invalidSyntax`.
- **Paths:** an attribute, a sub-attribute (`name.givenName`), or a value filter on a
  multi-valued attribute, with or without a sub-attribute (`emails[type eq "work"].value`).
  Without a path, the value is an object of attributes; its keys may themselves be paths, as
  Entra ID sends them.
- **Add** sets a single value, merges a complex one, and appends to a multi-valued attribute (a
  value already there, by its `value`, is updated instead). With a value filter that matches
  nothing, an equality filter makes the new value (`emails[type eq "work"].value`).
- **Replace** sets a single value, merges a complex one, and replaces all of a multi-valued
  attribute; with a value filter, the matching values. A filter that matches nothing is a 400
  `noTarget`.
- **Remove** needs a path (else `noTarget`); a multi-valued attribute loses all its values, the
  matching ones, or, as Entra ID asks, those listed in `value`. A required attribute can't be
  removed (`mutability`).
- **Read-only attributes** can't change (`mutability`). Naming the resource's own `id` changes
  nothing, so it passes: Okta sends it with a group's name on every membership push. Attributes
  Hirevion doesn't keep, and other schemas' attributes, are ignored. Only one value stays
  `primary`: the newest.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from hirevion_core.identity.scim.errors import (
    ScimError,
    invalid_syntax,
    invalid_value,
    mutability,
)
from hirevion_core.identity.scim.filters import (
    And,
    AttrPath,
    Compare,
    Filter,
    PatchPath,
    matches,
    parse_path,
)
from hirevion_core.identity.scim.schema import PATCH_OP, Attribute, ResourceSchema, coerce

MAX_OPERATIONS = 1000


def _get(document: Mapping[str, Any], name: str) -> Any:
    return next((value for key, value in document.items() if key.lower() == name), None)


def patch_document(
    document: Mapping[str, Any],
    body: Any,
    resource: ResourceSchema,
    *,
    resource_id: str | None = None,
) -> dict[str, Any]:
    """The document after the PatchOp request `body`; `document` itself is left as it was.
    `resource_id` is the resource's own id, which a request may repeat but not change."""
    if not isinstance(body, Mapping):
        raise invalid_syntax("A PATCH takes a PatchOp object")
    schemas = _get(body, "schemas")
    if schemas is not None and (
        not isinstance(schemas, list) or PATCH_OP.lower() not in {str(s).lower() for s in schemas}
    ):
        raise invalid_syntax(f"schemas must name {PATCH_OP}")
    operations = _get(body, "operations")
    if not isinstance(operations, list) or not operations:
        raise invalid_syntax("Operations must list at least one operation")
    if len(operations) > MAX_OPERATIONS:
        raise invalid_syntax(f"At most {MAX_OPERATIONS} operations are taken at once")
    result = copy.deepcopy(dict(document))
    for operation in operations:
        if not isinstance(operation, Mapping):
            raise invalid_syntax("Each operation is an object")
        op = _get(operation, "op")
        if not isinstance(op, str) or op.lower() not in ("add", "replace", "remove"):
            raise invalid_syntax("op must be add, replace or remove")
        path = _get(operation, "path")
        value = _without_own_id(path, _get(operation, "value"), resource_id)
        if path is not None and not isinstance(path, str):
            raise ScimError(400, "path must be a string", "invalidPath")
        if path is None or not path.strip():
            _pathless(result, op.lower(), value, resource)
        else:
            _apply(result, op.lower(), parse_path(path), value, resource)
    return result


def _without_own_id(path: Any, value: Any, resource_id: str | None) -> Any:
    """A pathless value without the resource's own id, which says nothing new."""
    if path or resource_id is None or not isinstance(value, Mapping):
        return value
    own = resource_id.lower()
    return {k: v for k, v in value.items() if k.lower() != "id" or str(v).lower() != own}


def _pathless(document: dict[str, Any], op: str, value: Any, resource: ResourceSchema) -> None:
    if op == "remove":
        raise ScimError(400, "A remove needs a path", "noTarget")
    if not isinstance(value, Mapping):
        raise invalid_value("Without a path, the value is an object of attributes")
    for key, item in value.items():
        if key.lower() == "schemas":
            continue
        if key.lower() == resource.schema.lower():
            if isinstance(item, Mapping):
                _pathless(document, op, item, resource)
            continue
        if any(char in key for char in ".[:"):
            _apply(document, op, parse_path(key), item, resource)
        else:
            _apply(document, op, PatchPath(AttrPath(key.lower())), item, resource)


def _apply(
    document: dict[str, Any], op: str, path: PatchPath, value: Any, resource: ResourceSchema
) -> None:
    if not resource.owns(path.attr):
        return
    attribute = resource.attribute(path.attr.attribute)
    if attribute is None:
        return
    if attribute.read_only:
        raise mutability(f"{attribute.name} is read-only")
    sub_name = path.attr.sub or path.sub
    sub: Attribute | None = None
    if sub_name is not None:
        if attribute.type != "complex":
            raise ScimError(400, f"{attribute.name} has no sub-attributes", "invalidPath")
        sub = attribute.child(sub_name)
        if sub is None:
            return
        if sub.read_only:
            raise mutability(f"{attribute.name}.{sub.name} is read-only")
    if attribute.multi:
        _multi(document, op, attribute, path.filter, sub, value)
    elif path.filter is not None:
        raise ScimError(400, f"{attribute.name} takes no value filter", "invalidPath")
    elif attribute.type == "complex":
        _complex(document, op, attribute, sub, value)
    elif op == "remove":
        if attribute.required:
            raise mutability(f"{attribute.name} is required")
        document.pop(attribute.name, None)
    else:
        _set(document, attribute, coerce(attribute, value))


def _set(document: dict[str, Any], attribute: Attribute, value: Any) -> None:
    if value is None:
        if attribute.required:
            raise invalid_value(f"{attribute.name} needs a value")
        document.pop(attribute.name, None)
    else:
        document[attribute.name] = value


def _complex(
    document: dict[str, Any], op: str, attribute: Attribute, sub: Attribute | None, value: Any
) -> None:
    current = dict(document.get(attribute.name) or {})
    if sub is None:
        if op == "remove":
            if attribute.required:
                raise mutability(f"{attribute.name} is required")
            document.pop(attribute.name, None)
            return
        current.update(coerce(attribute, value) or {})
    elif op == "remove":
        if sub.required:
            raise mutability(f"{attribute.name}.{sub.name} is required")
        current.pop(sub.name, None)
    else:
        found = coerce(sub, value)
        if found is None:
            current.pop(sub.name, None)
        else:
            current[sub.name] = found
    _set(document, attribute, current or None)


def _same(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    if "value" in one and "value" in other:
        return str(one["value"]).casefold() == str(other["value"]).casefold()
    return dict(one) == dict(other)


def _seed(attribute: Attribute, found: Filter) -> dict[str, Any] | None:
    """The value an equality filter describes (`type eq "work"`), to add when none matches."""
    if isinstance(found, And):
        left, right = _seed(attribute, found.left), _seed(attribute, found.right)
        return None if left is None or right is None else {**left, **right}
    if isinstance(found, Compare) and found.op == "eq" and found.path.sub is None:
        sub = attribute.child(found.path.attribute)
        if sub is not None and not sub.read_only and found.value is not None:
            return {sub.name: found.value}
    return None


def _multi(
    document: dict[str, Any],
    op: str,
    attribute: Attribute,
    value_filter: Filter | None,
    sub: Attribute | None,
    value: Any,
) -> None:
    before = [dict(item) for item in document.get(attribute.name) or []]
    items = [dict(item) for item in before]
    if value_filter is None and sub is not None:
        if op == "remove" and sub.required:
            raise mutability(f"{attribute.name}.{sub.name} is required")
        found = None if op == "remove" else coerce(sub, value)
        for item in items:
            if found is None:
                item.pop(sub.name, None)
            else:
                item[sub.name] = found
    elif value_filter is None and op == "remove":
        if value is None:
            if attribute.required:
                raise mutability(f"{attribute.name} is required")
            items = []
        else:
            gone = coerce(attribute, value) or []
            items = [item for item in items if not any(_same(item, g) for g in gone)]
    elif value_filter is None and op == "add":
        for new in coerce(attribute, value) or []:
            there = next((item for item in items if _same(item, new)), None)
            if there is None:
                items.append(new)
            else:
                there.update(new)
    elif value_filter is None:
        items = coerce(attribute, value) or []
    else:
        hits = [index for index, item in enumerate(items) if matches(value_filter, item)]
        if op == "remove":
            if sub is None:
                items = [item for index, item in enumerate(items) if index not in hits]
            else:
                if sub.required:
                    raise mutability(f"{attribute.name}.{sub.name} is required")
                for index in hits:
                    items[index].pop(sub.name, None)
        elif not hits:
            seed = _seed(attribute, value_filter) if op == "add" else None
            if seed is None:
                raise ScimError(400, f"No value of {attribute.name} matches the filter", "noTarget")
            if sub is not None:
                seed[sub.name] = value
            elif isinstance(value, Mapping):
                seed.update(value)
            items.append((coerce(attribute, [seed]) or [{}])[0])
        else:
            for index in hits:
                if sub is not None:
                    found = coerce(sub, value)
                    if found is None:
                        items[index].pop(sub.name, None)
                    else:
                        items[index][sub.name] = found
                else:
                    new = (coerce(attribute, [value]) or [{}])[0]
                    items[index] = new if op == "replace" else {**items[index], **new}
    items = [item for item in items if item]
    _one_primary(items, before)
    if not items and attribute.required and op != "remove":
        raise invalid_value(f"{attribute.name} needs a value")
    if items:
        document[attribute.name] = items
    else:
        document.pop(attribute.name, None)


def _one_primary(items: list[dict[str, Any]], before: list[dict[str, Any]]) -> None:
    primaries = [index for index, item in enumerate(items) if item.get("primary") is True]
    if len(primaries) <= 1:
        return
    old = [item for item in before if item.get("primary") is True]
    keep = next((index for index in reversed(primaries) if items[index] not in old), primaries[-1])
    for index in primaries:
        if index != keep:
            items[index]["primary"] = False
