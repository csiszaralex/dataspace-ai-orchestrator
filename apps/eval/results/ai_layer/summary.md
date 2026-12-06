# B4 blokk: az AI-réteg figyelmeztetési küszöbe

40 kézzel címkézett, SHACL szerint érvényes rekord a négy rekordprofilon, profilonként 5 hihető és 5 nem hihető. Az AI-réteg modellje `claude-sonnet-5-5`, a hívás folyamaton belül történik (`Aggregator(OntologyLoader(), ai=AiLayer(...))`). Figyelmeztetett egy rekord a t küszöbön, ha az értékelés szerint nem tartozik a profilhoz, és a bizonyossága legalább t. A pozitív osztály a nem hihető rekord.

Mért rekord: 40, ebből nem hihető: 20. Csak hibasorral rendelkező rekord: 0, hibasor összesen: 0. A hibasor nem számít sem figyelmeztetettnek, sem nem figyelmeztetettnek. Mérés nélküli rekord: 0. Elavult sor (a rekord azóta megváltozott, ezért nem számít): 0.

## Küszöbsöprés

A pontosság nevezője a figyelmeztetett rekordok száma, a felidézésé a mért nem hihető rekordoké. A szállított küszöb a validátor `WARNING_CONFIDENCE` értéke.

| Küszöb | Figyelmeztetett | Valódi pozitív | Pontosság | Felidézés | Szállított |
|---|---|---|---|---|---|
| 0,60 | 18 | 18 | 18 / 18 (100,0%) | 18 / 20 (90,0%) |  |
| 0,65 | 18 | 18 | 18 / 18 (100,0%) | 18 / 20 (90,0%) |  |
| 0,70 | 18 | 18 | 18 / 18 (100,0%) | 18 / 20 (90,0%) |  |
| 0,75 | 15 | 15 | 15 / 15 (100,0%) | 15 / 20 (75,0%) |  |
| 0,80 | 15 | 15 | 15 / 15 (100,0%) | 15 / 20 (75,0%) | igen |
| 0,85 | 8 | 8 | 8 / 8 (100,0%) | 8 / 20 (40,0%) |  |
| 0,90 | 6 | 6 | 6 / 6 (100,0%) | 6 / 20 (30,0%) |  |

## Figyelmeztetett rekordok profilonként a szállított küszöbön (0,80)

| Profil | Mért | Figyelmeztetett | Ebből nem hihető |
|---|---|---|---|
| edu:CourseGradeRecord | 10 | 4 | 4 |
| edu:EnrollmentRecord | 10 | 4 | 4 |
| pii:PersonalDataRecord | 10 | 3 | 3 |
| edu:CourseDescription | 10 | 4 | 4 |

## Költség

A főkönyv `ai_layer` blokkja: 40 hívás, 0,2159 USD, ebből becsült (hibás hívás) 0,0000 USD.
