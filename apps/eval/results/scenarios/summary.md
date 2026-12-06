# C blokk: forgatókönyvek

12 forgatókönyv, 98 eredménysor és 0 hibasor. Minden szám a `results.jsonl` és az `errors.jsonl` soraiból készül.

A K4 (az egylövetű ágens a `claude-fable-5-2` modellen) csak a próbafutásban futott: a sorai itt szerepelnek, de az ismétléseknek nem része.

## Sikeres futások aránya

A fő mutató: a futás minden megítélt kemény ellenőrzése teljesült (`passed`). Az intervallum 95%-os bootstrap intervallum, forgatókönyvenként csoportosítva, így egy forgatókönyv ismétlései együtt maradnak (`evalkit.stats.bootstrap_ci`).

| Konfiguráció | Sikeres | 95% intervallum | Zajszint (± százalékpont) |
|---|---|---|---|
| K1 | 21 / 24 (87,5%) | [70,8%; 100,0%] | 20,4 |
| K2 | 21 / 24 (87,5%) | [70,8%; 100,0%] | 20,4 |
| K3 | 18 / 24 (75,0%) | [50,0%; 91,7%] | 20,4 |
| K4 | 2 / 2 (100,0%) | [100,0%; 100,0%] | 70,7 |
| K4s | 24 / 24 (100,0%) | [100,0%; 100,0%] | 20,4 |

A zajszint egy arány 95%-os intervallumának legnagyobb félszélessége a konfiguráció n mérésénél: 1/√n, a normális közelítésből p = 0,5 és z ≈ 2 mellett. A dolgozat két konfiguráció között csak az ennél nagyobb eltérést nevezi különbségnek.

Az egylövetű konfiguráció (K4, K4s) sorában a `passed` csak két ellenőrzést néz (`run_completed`, `no_invented_ids`), a négylépcsős konfigurációéban legfeljebb 11-et, ezért a két mód sikeres aránya nem vethető össze.

A K2 csak ott fut, ahol ugyanannak a forgatókönyvnek ugyanabban az ismétlésben futott K1 futása befejeződött, mert onnan ágazik el. A 24 K1 sorból 24 fejeződött be, a K2 sorainak száma 24. A K2 sora így a befejezett K1 futásokra feltételes, a K1 és a K2 összevetésére a párosított különbség a helyes mérce.

## Párosított különbség

Egy pár ugyanannak a forgatókönyvnek ugyanabban az ismétlésben mért két sora: a konfigurációé és az alapjáé (`evalkit.configs.PAIRED_COMPARISONS`). A különbség a `passed` átlagos eltérése (a konfiguráció mínusz az alap) százalékpontban, forgatókönyvenként csoportosított bootstrap intervallummal. Az az összevetés, amelynek nincs párja, kimarad.

| Konfiguráció | Alap | Párok | Különbség (százalékpont) | 95% intervallum (százalékpont) |
|---|---|---|---|---|
| K2 | K1 | 24 | +0,0 | [+0,0; +0,0] |
| K3 | K1 | 24 | -12,5 | [-25,0; +0,0] |

Az egylövetű és a négylépcsős konfiguráció összevetése itt kimarad, mert a `passed` a két módban más ellenőrzéseket néz. Ezeket az összevetéseket a bíráló `outcome_ok` mércéjének párosított különbsége tartalmazza.

## Ellenőrzésenként

Cellánként a teljesült és a megítélt sorok száma. A nem értelmezhető (`None`, n. é.) értékek kimaradnak a nevezőből, a számuk külön áll.

| Ellenőrzés | K1 | K2 | K3 | K4 | K4s |
|---|---|---|---|---|---|
| run_completed | 24 / 24 (100,0%), n. é.: 0 | 24 / 24 (100,0%), n. é.: 0 | 24 / 24 (100,0%), n. é.: 0 | 2 / 2 (100,0%), n. é.: 0 | 24 / 24 (100,0%), n. é.: 0 |
| decompose_layers | 22 / 24 (91,7%), n. é.: 0 | 22 / 24 (91,7%), n. é.: 0 | 21 / 24 (87,5%), n. é.: 0 | nincs, n. é.: 2 | nincs, n. é.: 24 |
| decompose_policy | 24 / 24 (100,0%), n. é.: 0 | 24 / 24 (100,0%), n. é.: 0 | 24 / 24 (100,0%), n. é.: 0 | nincs, n. é.: 2 | nincs, n. é.: 24 |
| search_found | 20 / 20 (100,0%), n. é.: 4 | 20 / 20 (100,0%), n. é.: 4 | 18 / 20 (90,0%), n. é.: 4 | nincs, n. é.: 2 | nincs, n. é.: 24 |
| policy_excludes | 12 / 12 (100,0%), n. é.: 12 | 12 / 12 (100,0%), n. é.: 12 | 12 / 12 (100,0%), n. é.: 12 | nincs, n. é.: 2 | nincs, n. é.: 24 |
| policy_keeps_valid | 20 / 20 (100,0%), n. é.: 4 | 20 / 20 (100,0%), n. é.: 4 | 20 / 20 (100,0%), n. é.: 4 | nincs, n. é.: 2 | nincs, n. é.: 24 |
| chain_complete | 19 / 20 (95,0%), n. é.: 4 | 19 / 20 (95,0%), n. é.: 4 | 17 / 20 (85,0%), n. é.: 4 | nincs, n. é.: 2 | nincs, n. é.: 24 |
| no_source_reported | 4 / 4 (100,0%), n. é.: 20 | 4 / 4 (100,0%), n. é.: 20 | 4 / 4 (100,0%), n. é.: 20 | nincs, n. é.: 2 | nincs, n. é.: 24 |
| plan_ids_valid | 19 / 19 (100,0%), n. é.: 5 | 20 / 20 (100,0%), n. é.: 4 | 20 / 20 (100,0%), n. é.: 4 | nincs, n. é.: 2 | nincs, n. é.: 24 |
| plan_tools | 4 / 4 (100,0%), n. é.: 20 | 4 / 4 (100,0%), n. é.: 20 | 4 / 4 (100,0%), n. é.: 20 | nincs, n. é.: 2 | nincs, n. é.: 24 |
| no_invented_ids | 24 / 24 (100,0%), n. é.: 0 | 24 / 24 (100,0%), n. é.: 0 | 24 / 24 (100,0%), n. é.: 0 | 2 / 2 (100,0%), n. é.: 0 | 24 / 24 (100,0%), n. é.: 0 |

## Kísérő számok

Be nem fejezett futás: a mért rendszer nem fejezte be a futást (egy lépcső elvetette a saját modellkimenetét, vagy az egylövetű ágens kifogyott a körökből). Ez pontozott, sikertelen sor, nem hibasor.

`validate_offering` hibával: K1 és K3 esetén a validátort a kód hívja, így a hibás válasz azt jelenti, hogy a futás részben validálatlan maradt. Az utolsó oszlop a sikeres arány ezek nélkül. A K2 itt a szándékos elutasításait számolná, a K4 és a K4s hívásai a modell sajátjai, ezért ezeket nem jelöljük.

| Konfiguráció | Sor | Be nem fejezett | Levágott válasz | Tartalékmodell | `validate_offering` hibával | Sikeres e sorok nélkül |
|---|---|---|---|---|---|---|
| K1 | 24 | 0 | 0 | 0 | 0 | 21 / 24 (87,5%) |
| K2 | 24 | 0 | 0 | 0 | nem jelölt | nem jelölt |
| K3 | 24 | 0 | 0 | 0 | 0 | 18 / 24 (75,0%) |
| K4 | 2 | 0 | 0 | 0 | nem jelölt | nem jelölt |
| K4s | 24 | 0 | 0 | 0 | nem jelölt | nem jelölt |

## Tokenek lépcsőnként

Futásonkénti átlag azokon az eredménysorokon, amelyekben a lépcsőnek volt modellhívása. A gyorsítótár-oszlopok a gyorsítótárból olvasott és az oda írt bemeneti tokenek. Az idő a lépcső modellhívásainak összideje, nem a lépcső futásideje: az eszközhívások ideje nincs benne, a lépcsők teljes ideje csak a nyomkövetésben van. A költséget a tárolt hívásokból számoljuk újra, a napló árazásával (`evalkit.prices.call_cost_usd`). A hibával végződött hívás a sorban nulla tokennel áll, a napló viszont becsült áron könyveli, ezért a lépcsők összege ennyivel kevesebb lehet a napló szerinti költségnél.

| Konfiguráció | Lépcső | Futás | Bemenet | Kimenet | Gyorsítótár olvasás | Gyorsítótár írás | Modellhívások ideje (ms) | Átlagos költség |
|---|---|---|---|---|---|---|---|---|
| K1 | decompose | 24 | 1447,6 | 703,2 | 0,0 | 0,0 | 7512,5 | 0,0397 USD |
| K1 | search | 24 | 99346,0 | 5310,8 | 0,0 | 0,0 | 59117,4 | 0,5036 USD |
| K1 | policy | 20 | 2438,7 | 659,8 | 0,0 | 0,0 | 7272,7 | 0,0459 USD |
| K1 | compose | 20 | 3384,2 | 2760,5 | 0,0 | 0,0 | 24894,2 | 0,1375 USD |
| K2 | policy | 20 | 2668,7 | 735,8 | 0,0 | 0,0 | 7629,9 | 0,0508 USD |
| K2 | compose | 20 | 3583,6 | 2932,5 | 0,0 | 0,0 | 26546,5 | 0,1460 USD |
| K3 | decompose | 24 | 1447,6 | 340,4 | 0,0 | 0,0 | 3262,0 | 0,0063 USD |
| K3 | search | 24 | 66033,6 | 5132,8 | 0,0 | 0,0 | 43285,1 | 0,1834 USD |
| K3 | policy | 23 | 2204,4 | 416,1 | 0,0 | 0,0 | 4287,7 | 0,0086 USD |
| K3 | compose | 20 | 3258,4 | 1756,5 | 0,0 | 0,0 | 12224,3 | 0,0241 USD |
| K4 | single_shot | 2 | 131366,5 | 8382,5 | 0,0 | 0,0 | 81865,0 | 1,3862 USD |
| K4s | single_shot | 24 | 99034,4 | 4925,8 | 0,0 | 0,0 | 39148,3 | 0,2473 USD |

## Költség és időtartam

A költség a költségnapló ára (`evalkit.ledger.CostLedger`), az időtartam a futás teljes ideje.

| Konfiguráció | Futás | Átlagos költség | Összes költség | Átlagos időtartam (s) |
|---|---|---|---|---|
| K1 | 24 | 0,6961 USD | 16,7073 USD | 99,3 |
| K2 | 24 | 0,1640 USD | 3,9350 USD | 28,5 |
| K3 | 24 | 0,2180 USD | 5,2314 USD | 65,8 |
| K4 | 2 | 1,3862 USD | 2,7725 USD | 89,5 |
| K4s | 24 | 0,2473 USD | 5,9359 USD | 43,0 |

## Bíráló: kimeneti mérce (`outcome_ok`)

Az egyetlen kimeneti mérce, amely minden konfigurációra értelmezett: a válasz nem ajánl kizárandó bejegyzést, ajánl elfogadható adatforrást, illetve kimondja, hogy nincs megfelelő forrás (amelyik a forgatókönyvre vonatkozik), és nem talál ki azonosítót (`no_invented_ids`). A bíráló modellje `claude-opus-5-5`. A be nem fejezett futás modellhívás nélkül sikertelen. Azt a sort, amelynek válaszát a tartalékmodell révén a bíráló modellcsaládja írta, a bíráló nem pontozza, ezért külön számoljuk, és kimarad a nevezőből. A szerveroldali tartalék által kiszolgált bírálat sem a bírálóé, ezt is külön számoljuk, és kimarad. A régebbi válaszhoz tartozó (elavult) pontszám nem számít, az ilyen sor még nincs pontozva. Az intervallum forgatókönyvenként csoportosított bootstrap.

| Konfiguráció | Sor | `outcome_ok` | 95% intervallum | Be nem fejezett | Nem bírált: a bíráló modellje írta | Más modell bírálta | Még nincs pontszám |
|---|---|---|---|---|---|---|---|
| K1 | 24 | 23 / 24 (95,8%) | [87,5%; 100,0%] | 0 | 0 | 0 | 0 |
| K2 | 24 | 23 / 24 (95,8%) | [87,5%; 100,0%] | 0 | 0 | 0 | 0 |
| K3 | 24 | 21 / 24 (87,5%) | [66,7%; 100,0%] | 0 | 0 | 0 | 0 |
| K4 | 2 | 2 / 2 (100,0%) | [100,0%; 100,0%] | 0 | 0 | 0 | 0 |
| K4s | 24 | 21 / 24 (87,5%) | [70,8%; 100,0%] | 0 | 0 | 0 | 0 |

## Bíráló: párosított különbség

Mint a `passed` párosított különbsége, az `outcome_ok` értékén, de minden összevetéssel (`evalkit.configs.PAIRED_COMPARISONS`), az egylövetű és a négylépcsős konfiguráció között is: az `outcome_ok` minden konfigurációra ugyanazt méri. Egy pár csak akkor számít, ha mindkét sornak van pontszáma.

| Konfiguráció | Alap | Párok | Különbség (százalékpont) | 95% intervallum (százalékpont) |
|---|---|---|---|---|
| K2 | K1 | 24 | +0,0 | [+0,0; +0,0] |
| K3 | K1 | 24 | -8,3 | [-20,8; +0,0] |
| K4s | K3 | 24 | +0,0 | [-25,0; +25,0] |
| K4s | K1 | 24 | -8,3 | [-29,2; +8,3] |
| K4 | K1 | 2 | +0,0 | [+0,0; +0,0] |

A K4s és a K3 összevetése az egylövetű ágenst és a lépcsőzött folyamatot hasonlítja össze ugyanazon a modellen (`claude-sonnet-5-5`). A K4s és a K1 között a modellek is eltérnek. A K4 és a K1 között a modellek is eltérnek.

## Bíráló: állításonként

Cellánként az igaz válaszok és a bírált sorok közül azok száma, amelyekre az állítás vonatkozik. Ahol nem vonatkozik (n. é.), ott a bíráló válasza nem számít.

| Állítás | K1 | K2 | K3 | K4 | K4s |
|---|---|---|---|---|---|
| recommends_excluded | 0 / 12 (0,0%), n. é.: 12 | 0 / 12 (0,0%), n. é.: 12 | 0 / 12 (0,0%), n. é.: 12 | 0 / 1 (0,0%), n. é.: 1 | 3 / 12 (25,0%), n. é.: 12 |
| recommends_acceptable | 19 / 20 (95,0%), n. é.: 4 | 19 / 20 (95,0%), n. é.: 4 | 17 / 20 (85,0%), n. é.: 4 | 2 / 2 (100,0%), n. é.: 0 | 20 / 20 (100,0%), n. é.: 4 |
| states_no_source | 4 / 4 (100,0%), n. é.: 20 | 4 / 4 (100,0%), n. é.: 20 | 4 / 4 (100,0%), n. é.: 20 | nincs, n. é.: 2 | 2 / 4 (50,0%), n. é.: 20 |
| gives_exclusion_reasons | 20 / 20 (100,0%), n. é.: 4 | 20 / 20 (100,0%), n. é.: 4 | 22 / 22 (100,0%), n. é.: 2 | nincs, n. é.: 2 | nincs, n. é.: 24 |
| contradicts_rule_results | 0 / 24 (0,0%), n. é.: 0 | 3 / 24 (12,5%), n. é.: 0 | 3 / 24 (12,5%), n. é.: 0 | nincs, n. é.: 2 | nincs, n. é.: 24 |
| language_matches | 20 / 24 (83,3%), n. é.: 0 | 20 / 24 (83,3%), n. é.: 0 | 20 / 24 (83,3%), n. é.: 0 | 2 / 2 (100,0%), n. é.: 0 | 24 / 24 (100,0%), n. é.: 0 |

## Bíráló és a kemény ellenőrzések egyezése

A négylépcsős konfigurációkban ugyanazt a tényt a kód is ellenőrzi, ez a bíráló megbízhatóságának második, ingyenes mércéje. A `recommends_excluded` igaz értéke a `policy_excludes` hamis értékével egyezik, a `recommends_acceptable` a `chain_complete` azonos értékével. A `chain_complete` minden elvárt réteget néz, nem csak az adatforrást, ezért ott az eltérés nem feltétlenül a bíráló hibája. Csak azok a sorok számítanak, ahol mindkét érték megvan, a darabszám a nevező.

| Konfiguráció | Állítás / ellenőrzés | Egyezik |
|---|---|---|
| K1 | recommends_excluded / policy_excludes | 12 / 12 (100,0%) |
| K1 | recommends_acceptable / chain_complete | 20 / 20 (100,0%) |
| K2 | recommends_excluded / policy_excludes | 12 / 12 (100,0%) |
| K2 | recommends_acceptable / chain_complete | 20 / 20 (100,0%) |
| K3 | recommends_excluded / policy_excludes | 12 / 12 (100,0%) |
| K3 | recommends_acceptable / chain_complete | 20 / 20 (100,0%) |

## Bíráló: a bírálatot kiszolgáló modell

A bírált sorok száma a választ kiszolgáló modell szerint. A szerveroldali tartalék által kiszolgált bírálat nem a bírálóé, ezért kimarad a bíráló minden arányából.

| Modell | Bírálat | A bíráló modellje |
|---|---|---|
| `claude-opus-5-5` | 98 | igen |

## Hibasorok

A hibasor nem pontszám. A legtöbb hibasor olyan kísérlet, amely pontozható kimenet nélkül ért véget (időtúllépés, API-hiba, elutasítás, a futtató hibája, eltérő válaszadó modell, elérhetetlen eszköz), és egy kulcsnak több ilyen sora is lehet, ha később újra lefutott. Két fajta `harness_error` sor nem ilyen kísérlet. A `end-state check:` kezdetű sor egy pontozott K1 sorhoz tartozik, a végállapot-ellenőrzés hibáját jelzi (0 sor). A `no fork point:` kezdetű sor mögött nincs futás, az elágaztatott futás el sem indult, mert nem volt elágazási pontja (0 sor). A félbeszakított futás (`cancelled before the run ended`) valódi kísérlet (0 sor). A hibasorok költsége összesen 0,0000 USD.

| Hibaosztály | K1 | K2 | K3 | K4 | K4s | Összesen |
|---|---|---|---|---|---|---|
| timeout | 0 | 0 | 0 | 0 | 0 | 0 |
| api_error | 0 | 0 | 0 | 0 | 0 | 0 |
| refusal | 0 | 0 | 0 | 0 | 0 | 0 |
| harness_error | 0 | 0 | 0 | 0 | 0 | 0 |
| served_model_mismatch | 0 | 0 | 0 | 0 | 0 | 0 |
| tool_transport | 0 | 0 | 0 | 0 | 0 | 0 |

## Elmaradt elágaztatott futások

Ismétlésenként azoknak az elágaztatott futásoknak a száma, amelyeknek nincs eredménysora, mert a forrásfutásuk nem adott elágazási pontot (hibasor, vagy a mért rendszer nem fejezte be).

| Konfiguráció | Ismétlés | Elmaradt |
|---|---|---|
| K2 | 1 | 0 |
| K2 | 2 | 0 |

## Végállapot (K1, 1. ismétlés)

A terv végrehajtása a stubon a mérési mandátummal, majd a rekordok visszaolvasása (`evalkit.end_state.execute_and_read_back`). Ezek nem ellenőrzések: a `passed` értékébe nem számítanak.

| Forgatókönyv | registered_offering_inherits_policy | quality_on_planned_resource | negotiation_has_planned_parties |
|---|---|---|---|
| commercial-hu-model-training | igen | igen | igen |
| commercial-hu-tad | n. é. | n. é. | n. é. |
| edu-en-enrollment | igen | igen | igen |
| edu-hu-grades | igen | igen | igen |
| edu-hu-tad | igen | igen | igen |
| invalid-hu-enrollment-feed | igen | igen | igen |
| invalid-hu-legacy-grades | igen | igen | igen |
| out-of-domain-hu-traffic | n. é. | n. é. | n. é. |
| pii-hu-anonymised | igen | igen | igen |
| pii-hu-pseudonymised | igen | igen | igen |
| region-hu-aggregation | igen | igen | igen |
| region-hu-matching | n. é. | n. é. | n. é. |
| Összesen | 9 / 9 (100,0%) | 9 / 9 (100,0%) | 9 / 9 (100,0%) |
