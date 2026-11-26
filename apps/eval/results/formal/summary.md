# A blokk: formális verifikáció, hibabevitellel az alakzatokba

## A1: a mutálatlan profilok

| Profil | meta-shacl | satisfiability | alignment |
|---|---|---|---|
| edu:CourseGradeRecord | OK | OK | OK |
| edu:EnrollmentRecord | OK | OK | OK |
| pii:PersonalDataRecord | OK | OK | OK |
| edu:CourseDescription | OK | OK | OK |
| ds4s:CatalogueEntry | OK | OK | OK |
| ds4s:QualityDeclaration | OK | OK | OK |
| ds4s:UsageConditions | OK | OK | OK |
| ds4s:AgentMandate | OK | OK | OK |

## A2: mutációs pontszám (az előre rögzített hibaosztályok)

| Alakzatfájl | Szint | Generált | Elkapott | Pontszám |
|---|---|---|---|---|
| ds4s-shapes.ttl | meta-shacl | 154 | 154 | 100,0% |
| ds4s-shapes.ttl | satisfiability | 41 | 41 | 100,0% |
| ds4s-shapes.ttl | alignment | 62 | 62 | 100,0% |
| education-shapes.ttl | meta-shacl | 61 | 61 | 100,0% |
| education-shapes.ttl | satisfiability | 13 | 13 | 100,0% |
| education-shapes.ttl | alignment | 28 | 28 | 100,0% |
| pii-shapes.ttl | meta-shacl | 12 | 12 | 100,0% |
| pii-shapes.ttl | satisfiability | 1 | 1 | 100,0% |
| pii-shapes.ttl | alignment | 6 | 6 | 100,0% |

A pontszám nevezője a szinthez tartozó, előre rögzített hibaosztályokból generált mutánsok száma. Ahol nincs mutáns, ott nincs pontszám.

## A3: túlélő mutánsok (az előre rögzített hibaosztályokból)

Nincs túlélő mutáns.

## A4: a verifikátor korlátai (a pontszámon kívüli operátorok)

Ezek is kielégíthetetlen kényszerek: üres `sh:in` lista, illetve olyan `sh:pattern`, amelyre a felsorolás egyik eleme sem illik. A kielégíthetőségi szint leírása minden ilyen kényszerre szól, a megvalósítása viszont csak a minimum és maximum párokat és az adattípusok ütközését vizsgálja. A pontszámba azért nem számítanak bele, mert nem szerepelnek az előre rögzített hibaosztályok között.

| Operátor | Szint | Generált | Elkapott |
|---|---|---|---|
| empty_in_list | satisfiability | 9 | 0 |
| pattern_never_matches_enum | satisfiability | 9 | 0 |

Ezekkel együtt a satisfiability szint 73 mutánsból 55 darabot fogott meg (75,3%).

## Generált mutánsok operátoronként

| Operátor | Generált |
|---|---|
| mincount_not_integer | 69 |
| datatype_is_literal | 70 |
| path_is_literal | 88 |
| min_over_max_count | 41 |
| min_over_max_inclusive | 4 |
| equal_exclusive_bounds | 10 |
| unknown_path | 88 |
| unknown_target_class | 8 |
| empty_in_list | 9 |
| pattern_never_matches_enum | 9 |

## Hibával leállt ellenőrzések

Nem volt ilyen.
