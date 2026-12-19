# validator — szemantikus domain-validátor

A monorepo része. Három réteg: strukturális (JSON-LD → RDF), SHACL (pySHACL), AI (Claude Sonnet 5.5, opcionális). Profilok az `ontology/profiles.json` regiszterből: `edu:CourseGradeRecord`, `edu:EnrollmentRecord`, `edu:CourseDescription`, `pii:PersonalDataRecord`. Dokumentum-profilok (`kind: document`, a DS4Skills Rulebook v0.4 szabályaiból; mind a `ds4s:RulebookDocument` alá tartozik):
  - `ds4s:CatalogueEntry` — katalógus-bejegyzés (PTX ServiceOffering): tulajdonos, leírás, földrajz, kategória, személyesadat-jelző, csatolt policy (CAT-02, CAT-04, CAT-11);
  - `ds4s:UsageConditions` — egy ajánlathoz csatolt policy-boríték: `uid`, `version`, ODRL-szabályok (`policy.permission/prohibition/obligation[].action`), a CAT-03 minimum `usageTerms` (cél, szerepek, megőrzés, továbbadás, AI-tanítás, kereskedelmi használat, földrajz, attribúció, visszavonás, törlés, auditálhatóság) és `ruleRefs` (CAT-03, CAT-11, POL-02, POL-13);
  - `ds4s:QualityDeclaration` — a validátor minőség-deklarációja: pontszám, státusz, módszer, mintaméret, korlátok, advisory-jelző (CAT-05, CAT-06, CAT-07);
  - `ds4s:AgentMandate` — adattéri AI-ágens verziózott mandátuma: megbízó, ágens, cél, engedélyezett/tiltott akciók, írható katalógus-hostok, `maxWritesPerRun` (1–50), emberi jóváhagyó, érvényesség, státusz (UC-16).
  A dokumentum-profilok figyelmen kívül hagyják a szolgáltató `@context`/`@id`/`@type` kulcsait (a profil saját kontextusa érvényes), a rekord-profilok a dict `@context`-et tiszteletben tartják.
  A `/profiles` a `kinds` térképben jelzi a fajtát, a `/validate/{id}` best-match és a `/validate/multi` `"all"` csak rekord-profilokon fut. A `sh:severity sh:Warning` shape a `shaclViolations`-ben `severity: "Warning"`-ként jelenik meg, a státuszt nem rontja; a summary jelzi a számát. A `ds4s` prefix a dolgozat névtere (`https://thesis.example.org/ds4s#`), a DS4Skills Rulebook v0.4 szabályaira `rdfs:seeAlso` hivatkozik.

## Indítás
```
uv sync
uv run uvicorn validator.main:app --reload --port 8100
```

## Végpontok
- `GET /health` → `{status, ai_enabled}` · `GET /profiles`
- `POST /validate` `{dataResource, domainProfile, resourceId?}` → `ValidationResult` (`overallStatus`: VALID | VALID_WITH_WARNING | INVALID_MISSING_REQUIRED | INVALID_SEMANTIC_MISMATCH | INVALID_UNKNOWN_PROFILE | INVALID_STRUCTURE; `shaclViolations[].constraint`; `aiAssessment`/`aiError`; `feedback` {summary, items[{path, problem, howToFix}], aiSuggestions})
- `POST /validate/multi` `{dataResource, profiles: [...] | "all", mode: "best-match" | "all"}` (`"all"` = csak a rekord-profilok; a dokumentum-profilok, pl. `ds4s:*`, csak névvel, explicit listában futnak) → `{results, bestMatch, mode, overallStatus}`
- `POST /validate/{resourceId}?profile=` — lekéri a katalógus DataResource-át (`GET {CATALOG_API_URL}/catalog/dataresources/{id}`), az `anonymized_extract` mintát validálja (profil nélkül best-match); minta nélkül `NO_SAMPLE` (`payloadSource: "none"`); `qualityScore` (1.0 / 0.7 / 0.3 / 0.0) és `catalogUpdated` (PATCH csak `CATALOG_WRITE_ENABLED=true` + stub-URL mellett). 404 `resource-not-found`, 422 `unknown profile`, 502 `catalog-unavailable`, 500 `shapes-error`. `NO_SAMPLE` esetén a `structurallyValid`/`shaclConforms` értéke `false`, mert semmi sem lett kiértékelve (a jelölő: `payloadSource: "none"`).
- `POST /validate/offering/{offeringId}` — lekéri a populált ajánlatot (`GET {CATALOG_API_URL}/serviceofferings/{id}?populated=true`), a `@context`/`@id`/`@type` kulcsok eltávolítása után a bejegyzést `ds4s:CatalogueEntry` profilon, a `policy[]` minden elemét `ds4s:UsageConditions` profilon (`resourceId: "{id}#policy-{i}"`) ellenőrzi. Válasz: `{offeringId, entry, policies[], overallStatus}` (`overallStatus` a legrosszabb státusz; policy nélkül `policies: []`). 404 `resource-not-found`, 502 `catalog-unavailable`.
- Visszaírás (`/validate/{resourceId}`, csak `CATALOG_WRITE_ENABLED=true` + stub-URL): `PATCH {base}/dataresources/{id}` törzse `{qualityScore, validatedAt, qualityDeclaration}`; a `qualityDeclaration` a `ds4s:QualityDeclaration` alakja (`score`, `status`, `profile`, `validatedAt`, `validator`, `method`, `sampleSize`, `limitations[]`, `advisory`, `confidence?`).

## Env
`VALIDATOR_AI_ENABLED` (alap false), `VALIDATOR_AI_MODEL` (alap claude-sonnet-5-5), `ANTHROPIC_API_KEY`, `CATALOG_API_URL`, `CATALOG_API_TOKEN`, `CATALOG_WRITE_ENABLED` (alap false), `LOG_LEVEL`.

## Tesztek és verifikáció
```
uv run pytest -v            # unit (AI mockolva, katalógus MockTransport)
uv run verify-shapes        # meta-SHACL + kielégíthetőség + illeszkedés/lefedettség, minden regisztrált profil
E2E=1 uv run pytest -m e2e -v   # élő katalógus (read-only) + valós Sonnet 5.5 (ANTHROPIC_API_KEY)
E2E=1 E2E_CATALOG_MODE=stub uv run pytest -m e2e -v   # stub-mód (--profile stub): seed-verdiktek, qualityDeclaration
```

Dokumentum-profilok (`kind: document`, pl. `ds4s:CatalogueEntry`) nem-megfelelés esetén sosem adnak `INVALID_SEMANTIC_MISMATCH`-et, csak `INVALID_MISSING_REQUIRED`-et (az idegen-domain heurisztika csak rekord best-match esetén értelmes).
