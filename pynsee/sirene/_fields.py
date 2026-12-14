import re

# Identification groups already contain status fields. Keep their expansion.
FIELD_GROUPS = {
    "identificationSimplifieeUniteLegale",
    "identificationStandardUniteLegale",
    "identificationSimplifieeEtablissement",
    "identificationStandardEtablissement",
}


def normalize_fields(fields):
    """Validate SIRENE names before constructing a cache key or URL."""
    if isinstance(fields, str):
        fields = fields.split(",")
    if not isinstance(fields, (list, tuple)) or not all(
        isinstance(name, str) for name in fields
    ):
        raise TypeError("fields must be a string, list or tuple of names")

    # Leave endpoint-specific names and group expansion to SIRENE.
    names = tuple(dict.fromkeys(name.strip() for name in fields))
    if not names or not all(
        re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*", name) for name in names
    ):
        raise ValueError("fields must contain non-empty SIRENE names")
    return names
