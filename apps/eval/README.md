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

A `formal`, a `validator`, az `inputs` és a `scenarios` kivételével egyik parancs sincs még megvalósítva, ezek a `not implemented` üzenettel és 2-es kilépési kóddal állnak le:

- `ai-layer`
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

### `scenarios`

A C blokk: a négy konfiguráció (`evalkit.configs.CONFIGS`) futásai a forgatókönyveken, valódi, fizetős modellhívásokkal. Egy futás mérése az `evalkit.runner.run_one`, egy fázis vezérlése az `evalkit.scenario_eval.run_phase`, az összefoglaló az `evalkit.scenario_summary.scenario_summary`.

- `--phase pilot`: a próbafutás. Az első `happy` és az első `invalid-sample` címkéjű forgatókönyv mind a négy konfigurációban, az 1. ismétlés részeként. A sorai az 1. ismétlés sorai, így a `--phase rep --rep 1` ezeket már késznek veszi.
- `--phase rep --rep N`: minden forgatókönyv mind a négy konfigurációban, az N. ismétlésként.

A próbafutás sorai csak akkor számítanak az 1. ismétlésbe, ha a próbafutás után sem a futtató (`apps/eval`), sem a mért rendszer kódja vagy promptjai (például `apps/orchestrator`, `apps/mcp-server`) nem változnak. Ha változnak (például a prompt-gyorsítótár bekapcsolása után), a próbafutás sorait el kell dobni: a `results/scenarios/` könyvtárat (benne a `results.jsonl`, az `errors.jsonl`, a `traces/` és a `summary.md`) át kell nevezni vagy el kell mozgatni, mielőtt a próbafutás vagy az 1. ismétlés újra indul. A `results/ledger.jsonl` fájlt soha nem szabad szerkeszteni vagy törölni: a próbafutás költése elköltött pénz, a keret továbbra is számol vele.

```sh
uv run thesis-eval scenarios --phase pilot
uv run thesis-eval scenarios --phase rep --rep 1 --paid
```

Száraz futás: `--paid` nélkül a parancs kiírja a fázis futásait (melyik kész már), a kész futások számát, a becsült költséget, a napló eddigi költését és a még elkölthető összeget, majd 0-val kilép. Nem hoz létre modellklienst, nem kapcsolódik az MCP-szerverhez, és nem ír fájlt. További kapcsolók: `--hold-usd` (a becslésen felül szabadon tartott összeg a későbbi blokkoknak), `--concurrency` (egyszerre futó futások), `--timeout-s` (egy futás kemény időkorlátja), `--mcp-url`, `--stub-url` és `--validator-url` (a helyi stack). Az alapértékeket a `uv run thesis-eval scenarios --help` mutatja.

A K1 futásai az 1. ismétlésben végállapot-ellenőrzést is kapnak (`evalkit.end_state.execute_and_read_back`): a terv végrehajtását a stubon, a rekordok visszaolvasását, majd a `POST /_reset` hívást. Az eredménye a sor `end_state` mezőjébe kerül, nem az ellenőrzések közé, így a `passed` értékét nem befolyásolja. Amíg ez fut, más futás nem fut: egy ilyen fázisban előbb a K1 futások mennek az ellenőrzésükkel egymás után, utána a többi futás a `--concurrency` szerint. A K2 ugyanannak a forgatókönyvnek ugyanabban az ismétlésben futott K1 futásából ágazik el. Ha az hibasorral vagy be nem fejezett futással ért véget, a K2 helyére modellhívás nélkül egy `harness_error` hibasor kerül (`no fork point: K1 failed`).

A keret: a fizetős futás a napló zárját tartja (`CostLedger.paid_session`). Előbb az előzetes ellenőrzés fut (`evalkit.preflight.preflight`), aztán a napló megnézi, hogy a fázis becslése és a `--hold-usd` együtt belefér-e a még elkölthető összegbe (`CostLedger.require`). Ha nem fér bele, a fázis el sem indul, és a hibaüzenet kiírja a becslést, az elkölthető összeget és az eddigi költést, a kilépési kód 1. Az előzetes ellenőrzés a futások minden eszközét megköveteli az MCP-szerveren (`NEEDED_TOOLS`, `evalkit/scenario_eval.py`). A fázison belül minden futás indulása előtt újra ellenőrzi a keretet (`_PhaseRun._admit`): a futás csak akkor indul, ha a még elkölthető összegből a `--hold-usd` levonása után marad annyi, amennyi ennek a futásnak és a már folyamatban lévő futásoknak a becslése együtt. Ha nem marad, ez a futás és a fázis minden további futása el sem indul, a kulcsukhoz semmi nem kerül lemezre, és egy későbbi indítás futtatja őket. A folyamatban lévő futások befejeződnek és tárolódnak. Ilyenkor a parancs kiírja, hány futás maradt el, a napló költését és az elkölthető összeget, és 3-as kóddal lép ki. Így a keret kimerülése rendszerint egész fázist hagy hátra, és csak a becslésnél drágább futások állítják meg a fázist menet közben. A becslés futásonként a konfiguráció naplóban mért legdrágább futásának `ESTIMATE_FACTOR`-szorosa (`evalkit/scenario_eval.py`), mért futás híján a kezdeti becslésé (`INITIAL_RUN_ESTIMATE_USD`, `evalkit/configs.py`). A keretet és a tartalékot lásd lent.

Kimenet a `results/scenarios/` alatt: `results.jsonl`, `errors.jsonl`, `traces/<forgatókönyv>__<konfiguráció>__rep<k>.json` és `summary.md`. Minden futás az elkészültekor kerül lemezre, ebben a sorrendben: a napló bejegyzései, a nyomkövetés, végül az eredménysor vagy a hibasor. A hibasor (időtúllépés, API-hiba, elutasítás, a futtató hibája, eltérő válaszadó modell, elérhetetlen eszköz) nem pontszám, de a költsége a naplóba kerül. Hibával végződő futásnál (például időtúllépésnél) a napló a félbeszakadt modellhívást is könyveli, a sikertelen hívások becsült árán. Ha egy futást a parancs leállítása (Ctrl+C) vagy egy másik futás összeomlása szakít félbe, a napló az addigi és a félbeszakadt hívásait könyveli, mellé `harness_error` hibasor kerül (`cancelled before the run ended`), a kulcs pedig nem lesz kész. A `summary.md` minden fizetős futás végén újra elkészül a tárolt sorokból.

Újraindítás: az eredménysorral már rendelkező kulcsokat (forgatókönyv, konfiguráció, ismétlés) a parancs kihagyja, a csak hibasorral rendelkezőket újra lefuttatja. Egy indítás egy kulcsot legfeljebb egyszer próbál meg, újrapróbálás csak a parancs újabb indításával van, mert minden próba fizetős. A be nem fejezett futás (a mért rendszer maga nem fejezte be) pontozott, sikertelen sor, ezt nem futtatja újra. A parancs a tárolt sorokat a napló zárjának megszerzése után olvassa be, így egy közben befejeződött másik fizetős folyamat futásait nem fizeti ki újra. Összeomláskor legfeljebb a folyamatban lévő futások vesznek el, a folyamat kilövésekor (nem Ctrl+C) a költésük sem kerül a naplóba. Ha egy futás napló-bejegyzése már kiíródott, de a sora még nem, a kulcs újra lefut, és a naplóban mindkét próba költése szerepel, mert mindkettőt kifizettük. Ha a K1 kész, a K2 viszont nem, a K2 a K1 tárolt nyomkövetéséből építi újra az elágazási pontot (`evalkit.runner.fork_point_from_trace`).

## Árak és költségnapló

Az árak egyetlen helyen vannak: `apps/eval/prices.json` (USD millió tokenenként, az `as_of` és a `source` mező mondja meg, honnan és mikori). A költségnapló (`evalkit.ledger.CostLedger`) csak hozzáfűzött JSON-sorokból álló fájl. A fizetős parancsok a `results/ledger.jsonl` fájlt használják (`LEDGER_FILE`). A napló mindig a fájlban lévő összegből számol, így újraindítás után is onnan folytatja. A keret és a tartalék alapértéke a `DEFAULT_BUDGET_USD` és a `DEFAULT_RESERVE_USD` konstans az `evalkit/ledger.py` fájlban. Fizetős munka csak akkor indul, ha a becsült költsége belefér a keret, a tartalék és az eddigi költés különbségébe.

Egy naplóra egyszerre csak egy fizetős folyamat futhat. A fizetős munka a `CostLedger.paid_session()` blokkban fut, amely kizárólagos zárfájlt tart (`<napló>.lock`, benne a folyamat azonosítója és az indulás ideje), és a blokk végén, hiba esetén is törli. Ha egy összeomlott folyamat után a zárfájl ott maradt, kézzel kell törölni, de csak miután meggyőződtél róla, hogy egyetlen fizetős parancs sem fut.
