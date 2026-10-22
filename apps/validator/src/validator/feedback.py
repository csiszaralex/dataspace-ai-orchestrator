"""Provider-facing feedback: deterministic Hungarian templates per SHACL constraint component,
plus the AI layer's suggestions appended verbatim."""

from __future__ import annotations

from collections.abc import Iterable

from .models import FeedbackItem, OverallStatus, ProviderFeedback, ShaclViolation

_RANGE = {
    "MinInclusiveConstraintComponent", "MaxInclusiveConstraintComponent",
    "MinExclusiveConstraintComponent", "MaxExclusiveConstraintComponent",
}
_LENGTH = {"MinLengthConstraintComponent", "MaxLengthConstraintComponent"}


def _item(v: ShaclViolation) -> FeedbackItem:
    c = v.constraint or ""
    val = f" (kapott érték: {v.value})" if v.value is not None else ""
    if c == "MinCountConstraintComponent":
        return FeedbackItem(
            path=v.path,
            problem=f"Hiányzik a kötelező {v.path} mező.",
            how_to_fix=f"Add meg a(z) {v.path} mezőt minden rekordban. {v.message}".strip(),
        )
    if c in _RANGE:
        return FeedbackItem(
            path=v.path,
            problem=f"A(z) {v.path} értéke a megengedett tartományon kívül esik{val}.",
            how_to_fix=v.message or f"Igazítsd a(z) {v.path} értékét a profil tartományához.",
        )
    if c in _LENGTH:
        return FeedbackItem(
            path=v.path,
            problem=f"A(z) {v.path} hossza nem megfelelő{val}.",
            how_to_fix=v.message or f"Igazítsd a(z) {v.path} hosszát.",
        )
    if c == "DatatypeConstraintComponent":
        return FeedbackItem(
            path=v.path,
            problem=f"A(z) {v.path} típusa nem megfelelő{val}.",
            how_to_fix=v.message or f"Add meg a(z) {v.path} mezőt a profil szerinti típussal.",
        )
    if c == "InConstraintComponent":
        return FeedbackItem(
            path=v.path,
            problem=f"A(z) {v.path} értéke nem szerepel a felsorolásban{val}.",
            how_to_fix=f"Használd a megengedett értékek egyikét. {v.message}".strip(),
        )
    if c == "PatternConstraintComponent":
        return FeedbackItem(
            path=v.path,
            problem=f"A(z) {v.path} nem követi az előírt minta formátumát{val}.",
            how_to_fix=v.message or f"Alakítsd a(z) {v.path} értékét az előírt mintára.",
        )
    if c == "HasValueConstraintComponent":
        return FeedbackItem(
            path=v.path,
            problem=f"A(z) {v.path} értéke nem a kötelező érték{val}.",
            how_to_fix=v.message or f"Állítsd a(z) {v.path} mezőt az előírt értékre.",
        )
    return FeedbackItem(
        path=v.path,
        problem=v.message or f"A(z) {v.path} megsérti a profil egy kötöttségét ({c}).",
        how_to_fix=f"Ellenőrizd a(z) {v.path} mezőt a profil leírása alapján.",
    )


def build_feedback(
    profile: str,
    status: OverallStatus,
    violations: list[ShaclViolation],
    ai_suggestions: Iterable[str] = (),
) -> ProviderFeedback:
    items = [_item(v) for v in violations]
    suggestions = [s for s in ai_suggestions if s]
    if status == OverallStatus.VALID:
        warnings = sum(1 for v in violations if v.severity != "Violation")
        summary = (f"A rekord megfelel a(z) {profile} profilnak"
                   + (f" ({warnings} figyelmeztetéssel)." if warnings else "."))
    elif status == OverallStatus.VALID_WITH_WARNING:
        summary = (f"A rekord formailag megfelel a(z) {profile} profilnak, de az AI-réteg "
                   "tartalmi eltérést jelez — lásd a javaslatokat.")
    elif status == OverallStatus.INVALID_UNKNOWN_PROFILE:
        summary = f"Ismeretlen profil: {profile}."
    elif status == OverallStatus.INVALID_STRUCTURE:
        summary = "A rekord nem alakítható RDF-gráffá (hibás JSON-LD szerkezet)."
    else:
        summary = f"{len(items)} probléma a(z) {profile} profil szerint."
    return ProviderFeedback(summary=summary, items=items, ai_suggestions=suggestions)


def no_sample_feedback(resource_id: str) -> ProviderFeedback:
    return ProviderFeedback(
        summary=(f"A(z) {resource_id} erőforráshoz nincs anonimizált minta a katalógusban "
                 "(anonymized_extract üres), ezért a tartalmi validálás nem végezhető el."),
        items=[FeedbackItem(
            path="anonymized_extract",
            problem="A DataResource nem tartalmaz validálható mintarekordot.",
            how_to_fix="Töltsd ki az anonymized_extract mezőt egy anonimizált JSON-rekorddal "
                       "(vagy rekordlistával), amely a profil mezőit tartalmazza.",
        )],
    )
