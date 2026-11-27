# B blokk: a validátor pontossága modell nélkül

Folyamaton belüli futás, `Aggregator(OntologyLoader(), ai=None)`: az AI-réteg ki van kapcsolva, nincs hálózat.

## Kiinduló rekordok (előfeltétel)

Minden profilhoz legalább három érvényes kiinduló rekord. Forrás szerint: a validátor érvényes fixture-jei (fixture), a katalógus-seed VALID mintái és ajánlatai (catalog-seed), a TAD-rekordok (tad), a kézzel írt rekordok (hand-written).

| Profil | Kiinduló rekord | Forrás szerint | conforms | conforms_with_warning | nonconforming | Hiba |
|---|---|---|---|---|---|---|
| edu:CourseGradeRecord | 3 | catalog-seed 2, fixture 1 | 3 | 0 | 0 | 0 |
| edu:EnrollmentRecord | 3 | catalog-seed 1, fixture 1, hand-written 1 | 3 | 0 | 0 | 0 |
| pii:PersonalDataRecord | 3 | catalog-seed 1, fixture 1, hand-written 1 | 3 | 0 | 0 | 0 |
| edu:CourseDescription | 3 | fixture 1, tad 2 | 3 | 0 | 0 | 0 |
| ds4s:CatalogueEntry | 15 | catalog-seed 14, fixture 1 | 11 | 4 | 0 | 0 |
| ds4s:QualityDeclaration | 3 | fixture 1, hand-written 2 | 3 | 0 | 0 | 0 |
| ds4s:UsageConditions | 4 | catalog-seed 3, fixture 1 | 4 | 0 | 0 | 0 |
| ds4s:AgentMandate | 3 | fixture 1, hand-written 2 | 2 | 1 | 0 | 0 |

A semleges operátorok várt kimenete a kiinduló rekord alakzatokból számított kimenete (`record_mutation.seed_outcome`). Ahol ez eltér a validátor válaszától a kiinduló rekordon:

Nincs eltérés.

## B1: hibabevitel a kiinduló rekordokba

Mutánsok: 887, ebből hibával leállt: 0. A várt kimenetet az operátor és a profil alakzata adja, nem a validátor.

### Tévesztési mátrix profilonként

Sorok: a várt kimenet, oszlopok: a validátor kimenete. A pontosság, a felidézés és a specificitás a nonconforming osztályra vonatkozik.

#### edu:CourseGradeRecord

| Várt \ kapott | conforms | conforms_with_warning | nonconforming | Összesen |
|---|---|---|---|---|
| conforms | 9 | 0 | 0 | 9 |
| conforms_with_warning | 0 | 0 | 0 | 0 |
| nonconforming | 0 | 0 | 42 | 42 |
| Összesen | 9 | 0 | 42 | 51 |

nonconforming: pontosság 100,0%, felidézés 100,0%, specificitás 100,0%.

#### edu:EnrollmentRecord

| Várt \ kapott | conforms | conforms_with_warning | nonconforming | Összesen |
|---|---|---|---|---|
| conforms | 6 | 0 | 0 | 6 |
| conforms_with_warning | 0 | 0 | 0 | 0 |
| nonconforming | 0 | 0 | 30 | 30 |
| Összesen | 6 | 0 | 30 | 36 |

nonconforming: pontosság 100,0%, felidézés 100,0%, specificitás 100,0%.

#### pii:PersonalDataRecord

| Várt \ kapott | conforms | conforms_with_warning | nonconforming | Összesen |
|---|---|---|---|---|
| conforms | 12 | 0 | 0 | 12 |
| conforms_with_warning | 0 | 0 | 0 | 0 |
| nonconforming | 0 | 0 | 33 | 33 |
| Összesen | 12 | 0 | 33 | 45 |

nonconforming: pontosság 100,0%, felidézés 100,0%, specificitás 100,0%.

#### edu:CourseDescription

| Várt \ kapott | conforms | conforms_with_warning | nonconforming | Összesen |
|---|---|---|---|---|
| conforms | 24 | 0 | 0 | 24 |
| conforms_with_warning | 0 | 6 | 0 | 6 |
| nonconforming | 0 | 0 | 114 | 114 |
| Összesen | 24 | 6 | 114 | 144 |

nonconforming: pontosság 100,0%, felidézés 100,0%, specificitás 100,0%.

#### ds4s:CatalogueEntry

| Várt \ kapott | conforms | conforms_with_warning | nonconforming | Összesen |
|---|---|---|---|---|
| conforms | 44 | 0 | 0 | 44 |
| conforms_with_warning | 0 | 42 | 0 | 42 |
| nonconforming | 0 | 0 | 225 | 225 |
| Összesen | 44 | 42 | 225 | 311 |

nonconforming: pontosság 100,0%, felidézés 100,0%, specificitás 100,0%.

#### ds4s:QualityDeclaration

| Várt \ kapott | conforms | conforms_with_warning | nonconforming | Összesen |
|---|---|---|---|---|
| conforms | 8 | 0 | 0 | 8 |
| conforms_with_warning | 0 | 0 | 0 | 0 |
| nonconforming | 0 | 0 | 95 | 95 |
| Összesen | 8 | 0 | 95 | 103 |

nonconforming: pontosság 100,0%, felidézés 100,0%, specificitás 100,0%.

#### ds4s:UsageConditions

| Várt \ kapott | conforms | conforms_with_warning | nonconforming | Összesen |
|---|---|---|---|---|
| conforms | 12 | 0 | 0 | 12 |
| conforms_with_warning | 0 | 8 | 0 | 8 |
| nonconforming | 0 | 0 | 40 | 40 |
| Összesen | 12 | 8 | 40 | 60 |

nonconforming: pontosság 100,0%, felidézés 100,0%, specificitás 100,0%.

#### ds4s:AgentMandate

| Várt \ kapott | conforms | conforms_with_warning | nonconforming | Összesen |
|---|---|---|---|---|
| conforms | 5 | 0 | 0 | 5 |
| conforms_with_warning | 0 | 7 | 0 | 7 |
| nonconforming | 0 | 0 | 125 | 125 |
| Összesen | 5 | 7 | 125 | 137 |

nonconforming: pontosság 100,0%, felidézés 100,0%, specificitás 100,0%.

### Megfogott hibák operátoronként

Megfogott: a validátor kimenete a várt kimenet (a drop_warning_level operátornál conforms_with_warning, a többinél nonconforming). A saját útvonalán: a megfogott mutánsok közül azok, amelyeknél a validátor a mutált útvonalat jelzi (drop_three_required esetén mindhárom útvonalat, drop_warning_level esetén figyelmeztetésként).

| Operátor | Generált | Megfogott | A saját útvonalán | Arány | Hiba |
|---|---|---|---|---|---|
| drop_required | 223 | 223 | 223 | 100,0% | 0 |
| drop_three_required | 12 | 12 | 12 | 100,0% | 0 |
| wrong_datatype | 225 | 225 | 225 | 100,0% | 0 |
| break_pattern | 15 | 15 | 15 | 100,0% | 0 |
| value_outside_in | 21 | 21 | 21 | 100,0% | 0 |
| below_min | 26 | 26 | 26 | 100,0% | 0 |
| above_max | 17 | 17 | 17 | 100,0% | 0 |
| too_short | 61 | 61 | 61 | 100,0% | 0 |
| repeat_single_valued | 104 | 104 | 104 | 100,0% | 0 |
| drop_warning_level | 44 | 44 | 44 | 100,0% | 0 |

Megfogott mutánsok, amelyeket a validátor nem a saját útvonalukon jelez:

Nincs ilyen mutáns.

### Semleges operátorok

A semleges mutáns várt kimenete a kiinduló rekord saját kimenete.

| Operátor | Generált | A kiinduló rekord kimenetét megtartotta | Elutasított | Arány | Hiba |
|---|---|---|---|---|---|
| add_unknown_key | 37 | 37 | 0 | 100,0% | 0 |
| reorder_keys | 37 | 37 | 0 | 100,0% | 0 |
| drop_optional | 65 | 65 | 0 | 100,0% | 0 |

### Profilonként és operátoronként

Az összesített arány mögött a mutánsok nem egyenletesen oszlanak meg a profilok között.

A cella: a várt kimenetű mutánsok száma / a generált mutánsok száma (a semleges operátornál a kiinduló rekord kimenetét megtartók). A hibával leállt validálások egyik számban sincsenek benne. Üres a cella, ahol az operátornak a profil egyik kiinduló rekordjában sincs helye.

| Profil | drop_required | drop_three_required | wrong_datatype | break_pattern | value_outside_in | below_min | above_max | too_short | repeat_single_valued | drop_warning_level | add_unknown_key | reorder_keys | drop_optional |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| edu:CourseGradeRecord | 12/12 | 3/3 | 15/15 |  |  | 6/6 | 6/6 |  |  |  | 3/3 | 3/3 | 3/3 |
| edu:EnrollmentRecord | 12/12 | 3/3 | 9/9 | 3/3 | 3/3 |  |  |  |  |  | 3/3 | 3/3 |  |
| pii:PersonalDataRecord | 9/9 | 3/3 | 12/12 | 3/3 | 3/3 | 3/3 |  |  |  |  | 3/3 | 3/3 | 6/6 |
| edu:CourseDescription | 18/18 | 3/3 | 30/30 | 6/6 | 6/6 | 6/6 | 3/3 | 9/9 | 33/33 | 6/6 | 3/3 | 3/3 | 18/18 |
| ds4s:CatalogueEntry | 90/90 |  | 90/90 |  |  |  |  | 45/45 |  | 26/26 | 15/15 | 15/15 | 30/30 |
| ds4s:QualityDeclaration | 27/27 |  | 26/26 |  | 3/3 | 8/8 | 5/5 |  | 26/26 |  | 3/3 | 3/3 | 2/2 |
| ds4s:UsageConditions | 16/16 |  | 8/8 |  |  |  |  | 4/4 | 12/12 | 8/8 | 4/4 | 4/4 | 4/4 |
| ds4s:AgentMandate | 39/39 |  | 35/35 | 3/3 | 6/6 | 3/3 | 3/3 | 3/3 | 33/33 | 4/4 | 3/3 | 3/3 | 2/2 |

### A várttól eltérő mutánsok

Minden mutáns, amelynél a validátor kimenete nem a várt: a 100% alatti operátorok és az elutasított semleges mutánsok esetei.

Nincs ilyen mutáns.

### Pontos státusz

Az operátorok, amelyekhez a státusz-taxonómia rögzített státuszt ad:

| Operátor | Várt státusz | Összevetett | Egyező | Arány |
|---|---|---|---|---|
| drop_required | INVALID_MISSING_REQUIRED | 223 | 223 | 100,0% |
| drop_three_required | INVALID_SEMANTIC_MISMATCH | 12 | 12 | 100,0% |
| drop_warning_level | VALID | 44 | 44 | 100,0% |
| add_unknown_key | VALID | 37 | 37 | 100,0% |
| reorder_keys | VALID | 37 | 37 | 100,0% |
| drop_optional | VALID | 65 | 65 | 100,0% |

A többi operátornál a taxonómia nem rögzít státuszt, ezért a kapott státuszok eloszlása:

| Operátor | Státusz | Darab |
|---|---|---|
| wrong_datatype | INVALID_MISSING_REQUIRED | 225 |
| break_pattern | INVALID_MISSING_REQUIRED | 15 |
| value_outside_in | INVALID_MISSING_REQUIRED | 21 |
| below_min | INVALID_MISSING_REQUIRED | 26 |
| above_max | INVALID_MISSING_REQUIRED | 17 |
| too_short | INVALID_MISSING_REQUIRED | 61 |
| repeat_single_valued | INVALID_MISSING_REQUIRED | 104 |

### Elutasító réteg

A nonconforming kimenetű mutánsok: a szerkezeti réteg (a JSON-LD nem emelhető gráffá) vagy a SHACL-réteg utasította el.

| Operátor | Szerkezeti réteg | SHACL-réteg |
|---|---|---|
| drop_required | 0 | 223 |
| drop_three_required | 0 | 12 |
| wrong_datatype | 0 | 225 |
| break_pattern | 0 | 15 |
| value_outside_in | 0 | 21 |
| below_min | 0 | 26 |
| above_max | 0 | 17 |
| too_short | 0 | 61 |
| repeat_single_valued | 0 | 104 |

## Nem gyakorolt kényszerek

A profilok 233 kényszeréből 56 darabot egyetlen mutáns sem sért. Ennek okai: a `sh:node` alatti kényszereket nem mutáljuk, és egyes kényszerekre nincs operátor.

| Profil | Útvonal | Kényszer | Súlyosság | Ok |
|---|---|---|---|---|
| pii:PersonalDataRecord | pii:containsDirectIdentifiers | hasValue | Violation | nincs rá operátor |
| edu:CourseDescription | edu:objectives | datatype | Warning | nincs rá operátor |
| edu:CourseDescription | edu:syllabus | datatype | Warning | nincs rá operátor |
| ds4s:CatalogueEntry | ds4s:containsPII | datatype | Warning | nincs rá operátor |
| ds4s:CatalogueEntry | ds4s:keywords | datatype | Warning | nincs rá operátor |
| ds4s:CatalogueEntry | ds4s:termsAndConditions | datatype | Warning | nincs rá operátor |
| ds4s:CatalogueEntry | ds4s:termsAndConditions | minLength | Warning | nincs rá operátor |
| ds4s:UsageConditions | ds4s:policy | node | Violation | nincs rá operátor |
| ds4s:UsageConditions | ds4s:ruleRefs | datatype | Warning | nincs rá operátor |
| ds4s:UsageConditions | ds4s:usageTerms | node | Violation | nincs rá operátor |
| ds4s:UsageConditions | ds4s:version | datatype | Warning | nincs rá operátor |
| ds4s:UsageConditions | ds4s:version | maxCount | Warning | nincs rá operátor |
| ds4s:UsageConditions | ds4s:action | datatype | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:action | maxCount | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:action | minCount | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:aiTraining | in | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:aiTraining | maxCount | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:aiTraining | minCount | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:attribution | datatype | Warning | sh:node alatt |
| ds4s:UsageConditions | ds4s:attribution | maxCount | Warning | sh:node alatt |
| ds4s:UsageConditions | ds4s:attribution | minCount | Warning | sh:node alatt |
| ds4s:UsageConditions | ds4s:auditability | datatype | Warning | sh:node alatt |
| ds4s:UsageConditions | ds4s:auditability | maxCount | Warning | sh:node alatt |
| ds4s:UsageConditions | ds4s:auditability | minCount | Warning | sh:node alatt |
| ds4s:UsageConditions | ds4s:commercialUse | datatype | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:commercialUse | maxCount | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:commercialUse | minCount | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:deletionOnExit | datatype | Warning | sh:node alatt |
| ds4s:UsageConditions | ds4s:deletionOnExit | maxCount | Warning | sh:node alatt |
| ds4s:UsageConditions | ds4s:deletionOnExit | minCount | Warning | sh:node alatt |
| ds4s:UsageConditions | ds4s:geography | datatype | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:geography | maxCount | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:geography | minCount | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:geography | minLength | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:obligation | node | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:onwardSharing | in | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:onwardSharing | maxCount | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:onwardSharing | minCount | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:permission | node | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:permittedRoles | datatype | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:permittedRoles | minCount | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:policy | or | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:prohibition | node | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:purpose | datatype | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:purpose | minCount | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:retentionDays | datatype | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:retentionDays | maxCount | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:retentionDays | minCount | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:retentionDays | minInclusive | Violation | sh:node alatt |
| ds4s:UsageConditions | ds4s:revocation | datatype | Warning | sh:node alatt |
| ds4s:UsageConditions | ds4s:revocation | maxCount | Warning | sh:node alatt |
| ds4s:UsageConditions | ds4s:revocation | minCount | Warning | sh:node alatt |
| ds4s:AgentMandate | ds4s:legalBasisReference | datatype | Warning | nincs rá operátor |
| ds4s:AgentMandate | ds4s:legalBasisReference | maxCount | Warning | nincs rá operátor |
| ds4s:AgentMandate | ds4s:loggingDuty | datatype | Warning | nincs rá operátor |
| ds4s:AgentMandate | ds4s:loggingDuty | maxCount | Warning | nincs rá operátor |

## B2: a magyar TAD-rekordok az edu:CourseDescription profil ellen

A blokk pontosan azokat a magyar rekordokat validálja, amelyeket a scraper adat-API-ja betölt (`tad_scraper.api._load_records`).

| Kiválasztás | Darab |
|---|---|
| a `subjects.json` tárgyai | 1591 |
| ebből magyar rekord lett | 1492 |
| kimaradt: nincs magyar adatlap | 99 |
| kimaradt: sem a tárgynak, sem az adatlapnak nincs kreditje | 0 |
| validált rekord | 1492 |

A kredit nélküli tárgyból nem készül rekord (`tad_scraper.record.to_course_record`), ezért a hiányzó kredit a megfelelési arányban sosem jelenik meg sértésként: az arány csak a felépített rekordokra vonatkozik.

| Kimenet | Rekord | Arány |
|---|---|---|
| conforms | 1468 | 98,4% |
| conforms_with_warning | 24 | 1,6% |
| nonconforming | 0 | 0,0% |
| hiba | 0 | |

Megfelelési arány (conforms vagy conforms_with_warning): 1492 / 1492, 100,0%.

### Sértett útvonalak

| Útvonal | Súlyosság | Rekord |
|---|---|---|
| edu:syllabus | Warning | 18 |
| edu:objectives | Warning | 9 |

A kézi átnézésre szánt minta a `tad_sample.md` fájlban: 20 rekord a 24 legalább egy SHACL-eredményt (Violation vagy Warning) jelző rekordból, rögzített kezdőértékű véletlen mintavétellel (`TAD_SAMPLE_SEED` = 20261126).

## B3: profilfelismerés

`validate_multi(..., "all", "best-match", None)` a négy rekordprofilon. A bemenetek: a négy rekordprofil érvényes kiinduló rekordjai, azok egyhibás mutánsai (a drop_warning_level mutánsokkal együtt, a drop_three_required és a semleges operátorok mutánsai nélkül), valamint az idegen rekordok. A jósolt osztály a legjobb találat profilja, vagy `none`, ha a legjobb találat státusza INVALID_SEMANTIC_MISMATCH vagy INVALID_UNKNOWN_PROFILE. A várt osztály a kiinduló rekord profilja, idegen rekordnál `none`.

| Bemenet | Darab | Helyes | Arány | Hiba |
|---|---|---|---|---|
| seed | 12 | 12 | 100,0% | 0 |
| mutant | 213 | 198 | 93,0% | 0 |
| foreign | 5 | 5 | 100,0% | 0 |
| összesen | 230 | 215 | 93,5% | 0 |

### Tévesztési mátrix

Sorok: a várt osztály, oszlopok: a jósolt osztály.

| Várt \ kapott | edu:CourseGradeRecord | edu:EnrollmentRecord | pii:PersonalDataRecord | edu:CourseDescription | none | Összesen |
|---|---|---|---|---|---|---|
| edu:CourseGradeRecord | 36 | 6 | 0 | 0 | 0 | 42 |
| edu:EnrollmentRecord | 0 | 30 | 0 | 0 | 0 | 30 |
| pii:PersonalDataRecord | 0 | 0 | 33 | 0 | 0 | 33 |
| edu:CourseDescription | 9 | 0 | 0 | 111 | 0 | 120 |
| none | 0 | 0 | 0 | 0 | 5 | 5 |
| Összesen | 45 | 36 | 33 | 111 | 5 | 230 |

### Téves felismerések

| Bemenet | Kiinduló rekord | Operátor | Útvonal | Várt | Jósolt | Státusz |
|---|---|---|---|---|---|---|
| mutant | fixture:valid_course_grade.json | wrong_datatype | edu:credits | edu:CourseGradeRecord | edu:EnrollmentRecord | INVALID_MISSING_REQUIRED |
| mutant | fixture:valid_course_grade.json | wrong_datatype | edu:finalGrade | edu:CourseGradeRecord | edu:EnrollmentRecord | INVALID_MISSING_REQUIRED |
| mutant | seed:bbbbbbbbbbbbbbbbbbbb0001 | wrong_datatype | edu:credits | edu:CourseGradeRecord | edu:EnrollmentRecord | INVALID_MISSING_REQUIRED |
| mutant | seed:bbbbbbbbbbbbbbbbbbbb0001 | wrong_datatype | edu:finalGrade | edu:CourseGradeRecord | edu:EnrollmentRecord | INVALID_MISSING_REQUIRED |
| mutant | seed:bbbbbbbbbbbbbbbbbbbb0002 | wrong_datatype | edu:credits | edu:CourseGradeRecord | edu:EnrollmentRecord | INVALID_MISSING_REQUIRED |
| mutant | seed:bbbbbbbbbbbbbbbbbbbb0002 | wrong_datatype | edu:finalGrade | edu:CourseGradeRecord | edu:EnrollmentRecord | INVALID_MISSING_REQUIRED |
| mutant | fixture:course_description_valid.json | wrong_datatype | edu:lastModified | edu:CourseDescription | edu:CourseGradeRecord | INVALID_MISSING_REQUIRED |
| mutant | fixture:course_description_valid.json | wrong_datatype | edu:sourceUrl | edu:CourseDescription | edu:CourseGradeRecord | INVALID_MISSING_REQUIRED |
| mutant | fixture:course_description_valid.json | wrong_datatype | edu:totalHours | edu:CourseDescription | edu:CourseGradeRecord | INVALID_MISSING_REQUIRED |
| mutant | tad:VIHIAC02 | wrong_datatype | edu:lastModified | edu:CourseDescription | edu:CourseGradeRecord | INVALID_MISSING_REQUIRED |
| mutant | tad:VIHIAC02 | wrong_datatype | edu:sourceUrl | edu:CourseDescription | edu:CourseGradeRecord | INVALID_MISSING_REQUIRED |
| mutant | tad:VIHIAC02 | wrong_datatype | edu:totalHours | edu:CourseDescription | edu:CourseGradeRecord | INVALID_MISSING_REQUIRED |
| mutant | tad:VISZAA04 | wrong_datatype | edu:lastModified | edu:CourseDescription | edu:CourseGradeRecord | INVALID_MISSING_REQUIRED |
| mutant | tad:VISZAA04 | wrong_datatype | edu:sourceUrl | edu:CourseDescription | edu:CourseGradeRecord | INVALID_MISSING_REQUIRED |
| mutant | tad:VISZAA04 | wrong_datatype | edu:totalHours | edu:CourseDescription | edu:CourseGradeRecord | INVALID_MISSING_REQUIRED |

## Hibával leállt validálások

Nem volt ilyen.
