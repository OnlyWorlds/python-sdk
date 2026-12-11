"""Which keys of an element body are fields of the world: the standard's rule (schema-dist serial 153, the
dist's README under "Reading schema.json"; its cases are fixtures/folder-reader/own-fields.cases.json)."""

from __future__ import annotations

from ._schema import DERIVED, EXTENSION_PREFIXES, FIELD_KINDS, MARKS, SENT_BACK, SERVER_FIELDS

_LISTED: frozenset[str] = frozenset((*SERVER_FIELDS, *MARKS, *SENT_BACK, *DERIVED))


def is_own_field(element_type: object, key: object) -> bool:
    """Whether ``key`` is one of the own fields of an element of type ``element_type``.

    A field the schema lists for that type (``FIELD_KINDS``, and ``id``), or a key that starts with one of
    ``EXTENSION_PREFIXES`` exactly as written, and in either case not a key the standard lists as the
    server's, as a mark, as a key a tool sends back or as one a door derives (``SERVER_FIELDS``; ``hidden``,
    ``known_of``, ``x_served_trimmed``; ``left_out_seal``; ``date_labels``). Any other key in a body is not a
    field of the world, whoever put it there: a reader that shows or words an element's fields leaves it out.
    ``world`` is a field of no element. A type the schema does not know has only its prefixed keys. Never
    raises: a non-string is ``False``. The npm SDK's ``isOwnField`` is its twin.
    """
    if not isinstance(element_type, str) or not isinstance(key, str) or key in _LISTED:
        return False
    if key.startswith(EXTENSION_PREFIXES):
        return True
    fields = FIELD_KINDS.get(element_type)
    # FIELD_KINDS holds schema.json's base fields but ``id`` (and ``world``, a field of no element)
    return fields is not None and (key == "id" or key in fields)
