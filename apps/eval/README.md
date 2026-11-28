# eval (`evalkit`)

A dolgozat kiértékelő harnessa. Folyamaton belül importálja az orchestratort, a validátort és a TAD scrapert, és belőlük méri a dolgozat kiértékelő fejezetének blokkjait. Minden modellhívás egy közös költségnaplóba kerül, amely nem indít el olyan munkát, amelyre a keret már nem elég.

## Tesztek

```sh
cd apps/eval
uv sync
uv run pytest -q
uv run ruff check .
uv run mypy .
```

A repó gyökeréből: `pnpm run test:eval` és `pnpm run lint:eval`. A tesztek nem hívnak modellt és nem használnak hálózatot.

## Parancsok

A belépési pont a `thesis-eval` (`uv run thesis-eval <parancs>`). Közös kapcsolók: `--paid` (modellhívás csak ezzel engedélyezett), `--budget-usd` (alapértéke 50), `--results-dir` (alapértéke az `apps/eval/results`, az app könyvtárához képest, nem az aktuális könyvtárhoz).

A `formal`, a `validator` és az `inputs` kivételével egyik parancs sincs még megvalósítva, ezek a `not implemented` üzenettel és 2-es kilépési kóddal állnak le:

- `ai-layer`
- `scenarios`
- `judge`
- `gates`
- `injection`
- `summary`

### `formal`

Az A blokk: a validátor SHACL-alakzatainak formális verifikációja (`validator.verify_shapes`, három szint: meta-SHACL, kielégíthetőség, illesztés az ontológiához). Először minden regisztrált profilt lefuttat mutálatlanul (A1), majd minden alakzatfájlba egyenként egy hibát visz be (`evalkit/shape_mutation.py`, az operátorok és a szintjük ott vannak rögzítve), és megmondja, hogy a hibáért felelős szint elkapta-e. A mutáns várt szintje az operátor szintje, nem a verifikátor válasza. A pontszámot az előre rögzített hibaosztályok adják (`in_scope=True`). Az `in_scope=False` operátorok két további kielégíthetetlen kényszert visznek be (üres `sh:in`, a felsorolás egyik elemére sem illő `sh:pattern`). Ezek külön táblába kerülnek, és nem számítanak a pontszámba.

```sh
uv run thesis-eval formal
```

Nem hív modellt, offline fut, néhány percig tart (mutánsonként egy meta-SHACL futás, a mért futások 2,5 és 5 perc között voltak). Kimenet a `results/formal/` alatt: `rows.jsonl` és `summary.md`, mindkettő bájtra azonos újrafuttatáskor (nincs időbélyeg), és minden futás felülírja az előzőt. Nem nulla kilépési kód, ha egy mutálatlan profil megbukik valamelyik szinten (ekkor mutációs pontszám nem készül), vagy ha egy ellenőrzés hibával állt le.

Előzmény: az első mérésben (a `chore(eval): record the results of the formal verification block` commit eredményfájljai) a kielégíthetőségi szint a két pontszámon kívüli operátor 18 mutánsából egyet sem fogott meg, így a szint összesen 73 mutánsból 55 darabot jelzett (75,3%). Ez vezetett a `validator.verify_shapes.check_satisfiability` felsorolás-ellenőrzéséhez. Az újramérésben a szint mind a 18 mutánst megfogja (73-ból 73). A bővítés a két operátor ismeretében készült, ezért az utólagos arány a hiány megszűnését mutatja, nem független mérés.

### `validator`

A B blokk: a szemantikus validátor pontossága modell nélkül. Folyamaton belül fut (`Aggregator(OntologyLoader(), ai=None)`): az AI-réteg ki van kapcsolva, nincs HTTP, nincs hálózat.

- Kiinduló rekordok: profilonként legalább három érvényes rekord, ebben a sorrendben: a validátor érvényes fixture-jei, a katalógus-seed (`apps/catalog-stub/seed`) azon adatforrás-mintái és ajánlatai (bejegyzés és usage-feltételek), amelyeket az `expected.json` VALID-nak jelöl, az `edu:CourseDescription` profilhoz azok a TAD-rekordok, amelyekben az alakzat minden felső szintű útvonalához van kulcs, végül a kézzel írt rekordok a `data/valid_records/<profil>/` alatt (ahol a többi forrás kevesebb mint hármat ad). A tartalmilag azonos rekord csak egyszer számít. Ha egy kiinduló rekord nonconforming, az előfeltétel sérül, és más nem mérődik.
- B1, hibabevitel: az `evalkit/record_mutation.py` minden kiinduló rekordba (forrásuk az `evalkit/record_sources.py`) egyenként egy hibát visz be a profil felső szintű tulajdonság-alakzatai alapján (kötelező kulcs törlése, három kötelező kulcs törlése, rossz adattípus, mintára nem illő érték, felsoroláson kívüli érték, határon kívüli szám, túl rövid szöveg, egyértékű tulajdonság ismétlése, figyelmeztető szintű kulcs törlése), és három semleges változtatást is (ismeretlen kulcs, fordított kulcssorrend, opcionális kulcs törlése). A várt kimenetet és státuszt az operátor és az alakzat adja, a semleges mutánsnál a kiinduló rekord alakzatokból számított kimenete (`seed_outcome`), sosem a validátor. A validátor válasza a mért érték.
- B2: pontosan azok a magyar TAD-rekordok, amelyeket a scraper adat-API-ja betölt (`tad_scraper.api._load_records`, szerver nélkül), az `edu:CourseDescription` profil ellen. Az összefoglaló megadja, hány tárgy van a `subjects.json` fájlban, hányból lett magyar rekord, és hány maradt ki azért, mert nincs magyar adatlapja, illetve mert sem a tárgynak, sem az adatlapnak nincs kreditje (`tad_scraper.record.to_course_record`). A kredit nélküli tárgy tehát sértésként sosem jelenik meg. A `tad_sample.md` legfeljebb 20, legalább egy SHACL-eredményt (Violation vagy Warning) jelző rekordot mutat kézi átnézésre, rögzített kezdőértékű véletlen mintavétellel (`TAD_SAMPLE_SEED`), a tárgykóddal, az útvonallal és az alakzat üzenetével.
- B3, profilfelismerés: `validate_multi(..., "all", "best-match", None)` a négy rekordprofil kiinduló rekordjain, azok egyhibás mutánsain (a drop_warning_level mutánsokkal együtt, a drop_three_required és a semleges operátorok mutánsai nélkül) és a `data/foreign_records/` idegen rekordjain. A jósolt osztály a legjobb találat profilja, vagy `none`, ha annak státusza INVALID_SEMANTIC_MISMATCH vagy INVALID_UNKNOWN_PROFILE.

```sh
uv run thesis-eval validator
```

Nem hív modellt, offline fut, negyedóra körül tart (validálásonként egy pySHACL futás meta-SHACL ellenőrzéssel, a mért futások 13 és 15 perc között voltak). Kimenet a `results/validator/` alatt: `rows.jsonl` (soronként egy kiinduló rekord, mutáns, TAD-rekord vagy felismerés, a rekord tartalma nélkül), `summary.md` és `tad_sample.md`. Mindhárom bájtra azonos újrafuttatáskor, és minden futás felülírja az előzőt. Nem nulla kilépési kód, ha egy kiinduló rekord nonconforming, vagy ha egy validálás hibával leállt. Az ilyen validálás sem megfogottnak, sem elszalasztottnak nem számít. Az arányok a kilépési kódot nem befolyásolják.

Előzmény (B3): az első mérésben (a `chore(eval): record the results of the validator accuracy block` commit eredményfájljai) a profilfelismerés 230 bemenetből 215-öt talált el (93,5%). Mind a 15 tévesztés rossz adattípusú érték volt: egy ilyen érték ugyanazon az útvonalon több SHACL-eredményt ad, és a rangsor az eredmények darabszámát nézte, így a rekord egy másik profilhoz került, amelyből csak két kötelező kulcs hiányzott. Ez vezetett a `validator.multi.rank_key` módosításához, amely azóta a sértett útvonalakat számolja. Az újramérésben a felismerés 230-ból 230. A B1 és a B2 sorai nem változtak. A módosítás a 15 eset ismeretében készült, ezért az utólagos arány a hiba megszűnését mutatja, nem független mérés.

### `inputs`

A mérés bemenetei egyetlen markdown-fájlban, átnézésre: `results/inputs.md`. Most a C blokk forgatókönyveit tartalmazza: egy táblát (azonosító, címkék, nyelv, az elvárt seed-azonosítók a nevükkel), majd forgatókönyvenként a rétegeket, a szabálymezőket és a kérés szövegét. A többi blokk a saját bemeneteit ugyanebbe a fájlba írja (`evalkit.inputs.SECTIONS`).

```sh
uv run thesis-eval inputs
```

Nem hív modellt, a kimenete bájtra azonos újrafuttatáskor.

A forgatókönyvek az `apps/eval/scenarios/` alatt vannak, egy YAML-fájl mindegyik (`id`, `lang`, `tags`, `text`, `expect`). Az elvárt azonosítók csak az `apps/catalog-stub/seed/expected.json` fájlból, a seedből és a kérés szövegéből jönnek, a mért rendszer kimenetéből soha. Minden fájl elején egy `# why:` megjegyzés mondja meg, melyik seed-elem miatt vizsgálja a forgatókönyv azt, amit a címkéje mond. A betöltő (`evalkit.scenarios.load_scenarios`) hibával áll le, ha egy azonosító nincs a seedben, ha egy szabálymező nem a `GlobalPolicy` mezője, ha egy forgatókönyv forrás hiányát várja, mégis megnevez elfogadható adatforrást, vagy ha két fájl azonosítója egyezik. A futások kemény ellenőrzései az `evalkit/checks.py` fájlban vannak. Ahol egy ellenőrzés az adott futásra nem értelmezhető, ott az értéke `None`, nem hamis.

## Árak és költségnapló

Az árak egyetlen helyen vannak: `apps/eval/prices.json` (USD millió tokenenként, az `as_of` és a `source` mező mondja meg, honnan és mikori). A költségnapló (`evalkit.ledger.CostLedger`) csak hozzáfűzött JSON-sorokból álló fájl. A fizetős parancsok a `results/ledger.jsonl` fájlt fogják használni, ezek még nincsenek kész. A napló mindig a fájlban lévő összegből számol, így újraindítás után is onnan folytatja. A keret és a tartalék alapértéke a `DEFAULT_BUDGET_USD` és a `DEFAULT_RESERVE_USD` konstans az `evalkit/ledger.py` fájlban. Fizetős munka csak akkor indul, ha a becsült költsége belefér a keret, a tartalék és az eddigi költés különbségébe.

Egy naplóra egyszerre csak egy fizetős folyamat futhat. A fizetős munka a `CostLedger.paid_session()` blokkban fut, amely kizárólagos zárfájlt tart (`<napló>.lock`, benne a folyamat azonosítója és az indulás ideje), és a blokk végén, hiba esetén is törli. Ha egy összeomlott folyamat után a zárfájl ott maradt, kézzel kell törölni, de csak miután meggyőződtél róla, hogy egyetlen fizetős parancs sem fut.
