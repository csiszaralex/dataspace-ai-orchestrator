# validator — szemantikus domain-validátor

A `thesis/` monorepo része. Három réteg: strukturális (JSON-LD → RDF), SHACL (pySHACL), AI (Claude Sonnet 5, opcionális). Profilok az `ontology/profiles.json` regiszterből: `edu:CourseGradeRecord`, `edu:EnrollmentRecord`, `pii:PersonalDataRecord`.

## Indítás
```
uv sync
uv run uvicorn validator.main:app --reload --port 8100
```

## Végpontok
- `GET /health` → `{status, ai_enabled}` · `GET /profiles`
- `POST /validate` `{dataResource, domainProfile, resourceId?}` → `ValidationResult` (`overallStatus`: VALID | VALID_WITH_WARNING | INVALID_MISSING_REQUIRED | INVALID_SEMANTIC_MISMATCH | INVALID_UNKNOWN_PROFILE | INVALID_STRUCTURE; `shaclViolations[].constraint`; `aiAssessment`/`aiError`; `feedback` {summary, items[{path, problem, howToFix}], aiSuggestions})
- `POST /validate/multi` `{dataResource, profiles: [...] | "all", mode: "best-match" | "all"}` → `{results, bestMatch, mode, overallStatus}`
- `POST /validate/{resourceId}?profile=` — lekéri a katalógus DataResource-át (`GET {CATALOG_API_URL}/catalog/dataresources/{id}`), az `anonymized_extract` mintát validálja (profil nélkül best-match); minta nélkül `NO_SAMPLE` (`payloadSource: "none"`); `qualityScore` (1.0 / 0.7 / 0.3 / 0.0) és `catalogUpdated` (PATCH csak `CATALOG_WRITE_ENABLED=true` + stub-URL mellett). 404 `resource-not-found`, 422 `unknown profile`, 502 `catalog-unavailable`, 500 `shapes-error`. `NO_SAMPLE` esetén a `structurallyValid`/`shaclConforms` értéke `false`, mert semmi sem lett kiértékelve (a jelölő: `payloadSource: "none"`).

## Env
`VALIDATOR_AI_ENABLED` (alap false), `VALIDATOR_AI_MODEL` (alap claude-sonnet-5), `ANTHROPIC_API_KEY`, `CATALOG_API_URL`, `CATALOG_API_TOKEN`, `CATALOG_WRITE_ENABLED` (alap false), `LOG_LEVEL`.

## Tesztek és verifikáció
```
uv run pytest -v            # unit (AI mockolva, katalógus MockTransport)
uv run verify-shapes        # meta-SHACL + kielégíthetőség + illeszkedés/lefedettség, mind a 3 profil
E2E=1 uv run pytest -m e2e -v   # élő katalógus (read-only) + valós Sonnet 5 (ANTHROPIC_API_KEY)
```
