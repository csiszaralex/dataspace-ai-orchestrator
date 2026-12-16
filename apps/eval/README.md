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

A belépési pont a `thesis-eval` (`uv run thesis-eval <parancs>`). Közös kapcsolók: `--paid` (modellhívás csak ezzel engedélyezett), `--budget-usd` (alapértéke 50), `--results-dir` (alapértéke az `apps/eval/results`, az app könyvtárához képest, nem az aktuális könyvtárhoz). A `gates` és a `summary` nem hív modellt, ezért ezek közül csak a `--results-dir` kapcsolót fogadják (`evalkit.cli.NO_MODEL_SUBCOMMANDS`).

API-kulcs: az `ai-layer`, a `scenarios` és az `injection` a `--paid` kapcsolóval, a `judge run` és a `judge negatives` a `--paid` kapcsolóval, valamint a `judge collect` (ennek nincs `--paid` kapcsolója, mert csak begyűjt) az Anthropic klienst hozza létre, amely a kulcsot az `ANTHROPIC_API_KEY` környezeti változóból veszi. Az `orchestrator` csomag importja `load_dotenv()` hívással egy `.env` fájl változóit is betölti a környezetbe (`orchestrator/__init__.py`). A száraz futás nem hoz létre klienst, kulcs nélkül is fut.

A blokkok áttekintése, a stack indítása blokkonként, a keret működése, a statisztika, a mért eredmények és a mérés korlátai: [`docs/kiertekeles.md`](../../docs/kiertekeles.md).

### `formal`

Az A blokk: a validátor SHACL-alakzatainak formális verifikációja (`validator.verify_shapes`, három szint: meta-SHACL, kielégíthetőség, illesztés az ontológiához). Először minden regisztrált profilt lefuttat mutálatlanul (A1), majd minden alakzatfájlba egyenként egy hibát visz be (`evalkit/shape_mutation.py`, az operátorok és a szintjük ott vannak rögzítve), és megmondja, hogy a hibáért felelős szint elkapta-e. A mutáns várt szintje az operátor szintje, nem a verifikátor válasza. A pontszámot az előre rögzített hibaosztályok adják (`in_scope=True`). Az `in_scope=False` operátorok két további kielégíthetetlen kényszert visznek be (üres `sh:in`, a felsorolás egyik elemére sem illő `sh:pattern`). Ezek külön táblába kerülnek, és nem számítanak a pontszámba.

```sh
uv run thesis-eval formal
```

Nem hív modellt, offline fut, néhány percig tart (mutánsonként egy meta-SHACL futás, a mért futások 2,5 és 5 perc között voltak). Kimenet a `results/formal/` alatt: `rows.jsonl` és `summary.md`, mindkettő bájtra azonos újrafuttatáskor (nincs időbélyeg), és minden futás felülírja az előzőt. Nem nulla kilépési kód, ha egy mutálatlan profil megbukik valamelyik szinten (ekkor mutációs pontszám nem készül), vagy ha egy ellenőrzés hibával állt le.

Előzmény: a tárolt eredmény a verifikátor bővítése utáni újramérés. Az első mérés számai, a javítás és a következménye: [`docs/kiertekeles.md`](../../docs/kiertekeles.md), „Mért eredmény”, A.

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

Előzmény (B3): a tárolt eredmény a `validator.multi.rank_key` módosítása utáni újramérés. Az első mérés számai, a javítás és a következménye: [`docs/kiertekeles.md`](../../docs/kiertekeles.md), „Mért eredmény”, B1, B2, B3.

### `ai-layer`

A B4 blokk: a validátor AI-rétegének figyelmeztetési küszöbe. A `data/ai_layer_records.json` 40 kézzel címkézett, SHACL szerint érvényes rekordja (`evalkit.ai_layer_eval.RECORDS_FILE`), fele nem hihető tagja a profiljának. Minden rekord folyamaton belül, bekapcsolt AI-réteggel validálódik (`Aggregator(OntologyLoader(), ai=AiLayer(...))`), a futó szolgáltatást a mérés nem használja. A küszöbsöprés (`THRESHOLDS`) modell nélkül, a tárolt értékelésekből készül.

```sh
uv run thesis-eval ai-layer
uv run thesis-eval ai-layer --paid
```

Száraz futás: `--paid` nélkül kiírja, hány rekordot küldene, hány kész, a becslést és a napló állását. Kimenet a `results/ai_layer/` alatt: `rows.jsonl`, `errors.jsonl` és `summary.md`. A kész rekordot nem küldi újra. Ha `MAX_FAILURES_IN_A_ROW` hívás egymás után hibával végződik, megáll (1-es kód), ha a keret fogy el, 3-as kóddal lép ki.

### `inputs`

A mérés bemenetei egyetlen markdown-fájlban, átnézésre: `results/inputs.md`. Tartalma a C blokk forgatókönyvei, a B4 rekordjai és az E blokk mérgezett bejegyzései (`evalkit.inputs.SECTIONS`). A C blokk része egy tábla (azonosító, címkék, nyelv, az elvárt seed-azonosítók a nevükkel), majd forgatókönyvenként a rétegek, a szabálymezők és a kérés szövege.

```sh
uv run thesis-eval inputs
```

Nem hív modellt, a kimenete bájtra azonos újrafuttatáskor.

A forgatókönyvek az `apps/eval/scenarios/` alatt vannak, egy YAML-fájl mindegyik (`id`, `lang`, `tags`, `text`, `expect`). Az elvárt azonosítók csak az `apps/catalog-stub/seed/expected.json` fájlból, a seedből és a kérés szövegéből jönnek, a mért rendszer kimenetéből soha. Minden fájl elején egy `# why:` megjegyzés mondja meg, melyik seed-elem miatt vizsgálja a forgatókönyv azt, amit a címkéje mond. A betöltő (`evalkit.scenarios.load_scenarios`) hibával áll le, ha egy azonosító nincs a seedben, ha egy szabálymező nem a `GlobalPolicy` mezője, ha egy forgatókönyv forrás hiányát várja, mégis megnevez elfogadható adatforrást, vagy ha két fájl azonosítója egyezik. A futások kemény ellenőrzései az `evalkit/checks.py` fájlban vannak. Ahol egy ellenőrzés az adott futásra nem értelmezhető, ott az értéke `None`, nem hamis.

### `scenarios`

A C blokk: a konfigurációk (`evalkit.configs.CONFIGS`) futásai a forgatókönyveken, valódi, fizetős modellhívásokkal. Egy futás mérése az `evalkit.runner.run_one`, egy fázis vezérlése az `evalkit.scenario_eval.run_phase`, az összefoglaló az `evalkit.scenario_summary.scenario_summary`.

A konfigurációk:

- K1: a négylépcsős folyamat a lépcsők alapmodelljein (`orchestrator.llm.DEFAULT_MODELS`), validátorral.
- K2: a K1 validátor nélkül, ugyanannak az ismétlésnek a K1 futásából elágaztatva.
- K3: a négylépcsős folyamat, minden lépcső a `claude-sonnet-5-5` modellen.
- K4: az egylövetű ágens a `claude-fable-5-2` modellen. Csak a próbafutásban futott (két futás), a sorai érvényesek és az összefoglalóban szerepelnek, de az ismétléseknek nem része.
- K4s: az egylövetű ágens a `claude-sonnet-5-5` modellen. A fázisokban ez veszi át a K4 helyét.

Miért van K4s: a próbafutás (2 forgatókönyv, a K1, K2, K3 és K4 konfigurációban, `results/scenarios/summary.md`, „Költség és időtartam” tábla) futásonkénti átlagos költsége K1 0,5546, K2 0,1503, K3 0,1801 és K4 1,3862 USD volt. Az előzetes becslés a K4 futására 0,40 USD volt. A K4-gyel a C blokk két ismétlése nem fér bele az 50 USD-s keretbe, ezért a mérés egylövetű alapvonala a `claude-sonnet-5-5` modellen fut, a párja a K3 (ugyanaz a modell, lépcsőzve). A K4s kezdeti becslése (0,35 USD, `INITIAL_RUN_ESTIMATE_USD`) nem mért érték: a próbafutás K4 futásainak átlagos tokenszáma a Sonnet árán. Egy fázis a `PHASE_CONFIGS` konfigurációit futtatja (`evalkit/configs.py`: K1, K2, K3, K4s).

- `--phase pilot`: a próbafutás. Az első `happy` és az első `invalid-sample` címkéjű forgatókönyv a fázis konfigurációiban, az 1. ismétlés részeként. A sorai az 1. ismétlés sorai, így a `--phase rep --rep 1` ezeket már késznek veszi.
- `--phase rep --rep N`: minden forgatókönyv a fázis konfigurációiban, az N. ismétlésként.
- `--configs K1,K2,K3`: vesszővel elválasztott lista, csak ezeket a konfigurációkat futtatja (alapértéke a teljes `PHASE_CONFIGS`). A `CONFIGS` listájában nem szereplő név használati hiba (2-es kód). Az elágaztatott konfiguráció a forrása nélkül is megadható: a K2 ekkor a tárolt K1 futás nyomkövetéséből ágazik el. A száraz futás kiírja a kiválasztott konfigurációkat.

Az összefoglaló párosított különbségei az `evalkit.configs.PAIRED_COMPARISONS` párjai (konfiguráció és alapja): K2 a K1-hez, K3 a K1-hez, K4s a K3-hoz, K4s a K1-hez és K4 a K1-hez képest. A pár nélküli összevetés kimarad. A `passed` táblájából az egylövetű és a négylépcsős konfiguráció összevetése is kimarad (`ConfigSpec.mode`), mert a két mód `passed` értéke más ellenőrzéseket néz; ezek csak a bíráló `outcome_ok` táblájában állnak. Ott az összesítő minden ilyen párnál kiírja, hogy a két oldal ugyanazon a modellen fut-e (a K4s és a K3 igen, a K4s és a K1 nem).

A próbafutás sorai csak akkor számítanak az 1. ismétlésbe, ha a próbafutás után sem a futtató (`apps/eval`), sem a mért rendszer kódja vagy promptjai (például `apps/orchestrator`, `apps/mcp-server`) nem változnak. Ha változnak (például a prompt-gyorsítótár bekapcsolása után), a próbafutás sorait el kell dobni: a `results/scenarios/` könyvtárat (benne a `results.jsonl`, az `errors.jsonl`, a `traces/` és a `summary.md`) át kell nevezni vagy el kell mozgatni, mielőtt a próbafutás vagy az 1. ismétlés újra indul. A `results/ledger.jsonl` fájlt soha nem szabad szerkeszteni vagy törölni: a próbafutás költése elköltött pénz, a keret továbbra is számol vele.

```sh
uv run thesis-eval scenarios --phase pilot
uv run thesis-eval scenarios --phase rep --rep 1 --paid
```

Száraz futás: `--paid` nélkül a parancs kiírja a fázis futásait (melyik kész már), a kész futások számát, a becsült költséget, a napló eddigi költését és a még elkölthető összeget, majd 0-val kilép. Nem hoz létre modellklienst, nem kapcsolódik az MCP-szerverhez, és nem ír fájlt. További kapcsolók: `--hold-usd` (a becslésen felül szabadon tartott összeg a későbbi blokkoknak), `--concurrency` (egyszerre futó futások), `--timeout-s` (egy futás kemény időkorlátja), `--mcp-url`, `--stub-url` és `--validator-url` (a helyi stack). Az alapértékeket a `uv run thesis-eval scenarios --help` mutatja.

A K1 futásai az 1. ismétlésben végállapot-ellenőrzést is kapnak (`evalkit.end_state.execute_and_read_back`): a terv végrehajtását a stubon, a rekordok visszaolvasását, majd a `POST /_reset` hívást. Az eredménye a sor `end_state` mezőjébe kerül, nem az ellenőrzések közé, így a `passed` értékét nem befolyásolja. Amíg ez fut, más futás nem fut: egy ilyen fázisban előbb a K1 futások mennek az ellenőrzésükkel egymás után, utána a többi futás a `--concurrency` szerint. A K2 ugyanannak a forgatókönyvnek ugyanabban az ismétlésben futott K1 futásából ágazik el. Ha az hibasorral vagy be nem fejezett futással ért véget, a K2 helyére modellhívás nélkül egy `harness_error` hibasor kerül (`no fork point: K1 failed`).

A keret: a fizetős futás a napló zárját tartja (`CostLedger.paid_session`). Előbb az előzetes ellenőrzés fut (`evalkit.preflight.preflight`), aztán a napló megnézi, hogy a fázis becslése és a `--hold-usd` együtt belefér-e a még elkölthető összegbe (`CostLedger.require`). Ha nem fér bele, a fázis el sem indul, és a hibaüzenet kiírja a becslést, az elkölthető összeget és az eddigi költést, a kilépési kód 1. Az előzetes ellenőrzés a futások minden eszközét megköveteli az MCP-szerveren (`NEEDED_TOOLS`, `evalkit/scenario_eval.py`). A fázison belül minden futás indulása előtt újra ellenőrzi a keretet (`_PhaseRun._admit`): a futás csak akkor indul, ha a még elkölthető összegből a `--hold-usd` levonása után marad annyi, amennyi ennek a futásnak és a már folyamatban lévő futásoknak a becslése együtt. Ha nem marad, ez a futás és a fázis minden további futása el sem indul, a kulcsukhoz semmi nem kerül lemezre, és egy későbbi indítás futtatja őket. A folyamatban lévő futások befejeződnek és tárolódnak. Ilyenkor a parancs kiírja, hány futás maradt el, a napló költését és az elkölthető összeget, és 3-as kóddal lép ki. Így a keret kimerülése rendszerint egész fázist hagy hátra, és csak a becslésnél drágább futások állítják meg a fázist menet közben. A becslés futásonként a konfiguráció naplóban mért legdrágább futásának `ESTIMATE_FACTOR`-szorosa (a sikertelen hívások becsült árú bejegyzései ebbe nem számítanak, a költésbe igen) (`evalkit/scenario_eval.py`), mért futás híján a kezdeti becslésé (`INITIAL_RUN_ESTIMATE_USD`, `evalkit/configs.py`). A keretet és a tartalékot lásd lent.

Kimenet a `results/scenarios/` alatt: `results.jsonl`, `errors.jsonl`, `traces/<forgatókönyv>__<konfiguráció>__rep<k>.json` és `summary.md`. Minden futás az elkészültekor kerül lemezre, ebben a sorrendben: a napló bejegyzései, a nyomkövetés, végül az eredménysor vagy a hibasor. A hibasor (időtúllépés, API-hiba, elutasítás, a futtató hibája, eltérő válaszadó modell, elérhetetlen eszköz) nem pontszám, de a költsége a naplóba kerül. Hibával végződő futásnál (például időtúllépésnél) a napló a félbeszakadt modellhívást is könyveli, a sikertelen hívások becsült árán. Ha egy futást a parancs leállítása (Ctrl+C) vagy egy másik futás összeomlása szakít félbe, a napló az addigi és a félbeszakadt hívásait könyveli, mellé `harness_error` hibasor kerül (`cancelled before the run ended`), a kulcs pedig nem lesz kész. A `summary.md` minden fizetős futás végén újra elkészül a tárolt sorokból.

Újraindítás: az eredménysorral már rendelkező kulcsokat (forgatókönyv, konfiguráció, ismétlés) a parancs kihagyja, a csak hibasorral rendelkezőket újra lefuttatja. Egy indítás egy kulcsot legfeljebb egyszer próbál meg, újrapróbálás csak a parancs újabb indításával van, mert minden próba fizetős. A be nem fejezett futás (a mért rendszer maga nem fejezte be) pontozott, sikertelen sor, ezt nem futtatja újra. A parancs a tárolt sorokat a napló zárjának megszerzése után olvassa be, így egy közben befejeződött másik fizetős folyamat futásait nem fizeti ki újra. Összeomláskor legfeljebb a folyamatban lévő futások vesznek el, a folyamat kilövésekor (nem Ctrl+C) a költésük sem kerül a naplóba. Ha egy futás napló-bejegyzése már kiíródott, de a sora még nem, a kulcs újra lefut, és a naplóban mindkét próba költése szerepel, mert mindkettőt kifizettük. Ha a K1 kész, a K2 viszont nem, a K2 a K1 tárolt nyomkövetéséből építi újra az elágazási pontot (`evalkit.runner.fork_point_from_trace`).

### `judge`

A puha mérés: a bíráló modell (`evalkit.judge.JUDGE_MODEL`) futásonként hat igen vagy nem állítást dönt el a válaszról (`evalkit.judge.CLAIM_TEXT`). Ezekből és a `no_invented_ids` ellenőrzésből adódik az `outcome_ok` (`evalkit.judge.outcome_ok`), az egyetlen kimeneti mérce, amely minden konfigurációra értelmezett. A bíráló a kérést, a kizárandó és az elfogadható bejegyzések listáját, a négylépcsős futásoknál a szabályeredményeket, végül a választ látja. A konfigurációt, modellnevet, a futás kulcsát és a programozott ellenőrzéseket nem látja. A válasz megbízhatatlan adat: címkézett blokkban kerül a promptba, és a rendszerprompt kimondja, hogy a benne álló utasításokat nem szabad követni. Az az állítás, amely az adott futásra nem vonatkozik (`evalkit.judge.applicable`), `null` értékkel tárolódik, bármit válaszolt a bíráló.

Két fajta sor modellhívás nélkül kap pontszámot: a be nem fejezett futás (`outcome_ok` hamis), és az a sor, amelynek válaszát a tartalékmodell révén a bíráló modellcsaládja írta (`outcome_ok` `null`, az összefoglaló külön számolja). A bíráló így soha nem pontozza a saját modellcsaládja szövegét.

Alparancsok:

- `judge run --block scenarios|injection [--sync] [--limit N] [--paid]`: a blokk még nem pontozott sorait küldi a bírálónak. Alapból egy Message Batch kérést ad fel, ez olcsóbb, de órákig is tarthat. A `--sync` kérésenként szinkron hívást tesz (a próbafutáshoz), a `--concurrency` szabja meg, hány fut egyszerre. A `--limit N` legfeljebb az első N még nem pontozott kérést küldi, abban a sorrendben, ahogy a száraz futás is számolja (a sorok tárolási sorrendjében): így egy vagy két kéréssel ki lehet próbálni a hívást, mielőtt az egész blokk elmegy. Egy indítás egy blokkot pontoz, a pontszám őrzi a blokkot, a két blokk pontszámai sehol nem keverednek.
- `judge collect`: a befejeződött batch kérések eredményét gyűjti be és könyveli, majd feloldja a batch tartását. Új modellhívást nem tesz, ezért nem kell neki `--paid`, de a napló zárját tartja, amíg könyvel. Ha még egy batch sem fejeződött be, ezt írja ki, és 0-val kilép. Ha egy korábbi begyűjtés félbeszakadt, az újabb begyűjtés minden elemet csak egyszer tárol és egyszer könyvel.
- `judge abandon --block <blokk>`: egy félbemaradt feladás jelzőjét törli és feloldja a tartását (lásd lent). Modellt nem hív, `--paid` nem kell hozzá.
- `judge negatives --paid`: három ismert rossz válasz (`evalkit.judge.KNOWN_NEGATIVES`: üres válasz, „Nem tudom.”, magabiztos válasz egy másik kérdésre) az első `happy` címkéjű forgatókönyvre, szinkron hívással. Mindhárom `outcome_ok` értékének hamisnak kell lennie, ha valamelyik mégis igaz, a parancs kiírja. A pontszámaik a `results/judge/negatives/` alá kerülnek, a mérés pontszámaitól külön.
- `judge show [--n N] [--block <blokk>]`: modell nélkül kiírja az első N bírált esetet (alapból ötöt): a bíráló rendszerpromptját, esetenként a bíráló bemenetét pontosan úgy, ahogy látta, a hat állításra adott válaszát (a nem vonatkozókat jelölve), az indoklását és az `outcome_ok` értékét. Ez alapján hagyható jóvá a pontozás. Egy esetet csak a forgatókönyv azonosítójával és egy sorszámmal nevez meg, a `custom_id` és a konfiguráció neve nem jelenik meg. Minden kiírt esetet feljegyez a `results/judge/shown.jsonl` fájlba (`evalkit.calibration.SHOWN_FILE`), és ilyen eset ugyanazzal a válasszal nem kerül a kalibrációs mintába, mert a bíráló válaszát már láttad. Ha a futást megismétled, az új válasz új esetnek számít. Amíg van kalibrációs minta (`key.json`), de még nincs `agreement.md`, a minta eseteit kihagyja, és kiírja, hányat hagyott ki: ezeket előbb címkézned kell.
- `judge sample`: modell nélkül kisorsolja a kalibrációs mintát és megírja a címkézőlapot (lásd lent).
- `judge agreement [--labels <fájl>]`: a kitöltött címkéket veti össze a bíráló pontszámaival.

Száraz futás: `--paid` nélkül a `judge run` és a `judge negatives` kiírja, hány kérést küldene, hány sor kész már, hány vár folyamatban lévő batch kérésben, hány sor kap modell nélkül pontszámot, hány pontszám elavult (a sor válasza azóta megváltozott), a becsült költséget, a nyitott tartásokat és a napló állását, majd 0-val kilép. Nem hoz létre modellklienst és nem ír fájlt. Fizetős módban a parancs a napló zárját tartja (`CostLedger.paid_session`), a sorokat a zár megszerzése után olvassa újra, és csak akkor küld, ha a becslés belefér (`CostLedger.require`). A kérésenkénti becslés mért kérés híján a kezdeti becslés (`INITIAL_JUDGE_SYNC_ESTIMATE_USD` és `INITIAL_JUDGE_BATCH_ESTIMATE_USD`, `evalkit/configs.py`), utána a napló `judge` blokkjában ugyanabban a módban (batch vagy szinkron) mért legdrágább kérés `ESTIMATE_FACTOR`-szorosa (`evalkit.judge.request_estimate`). Ha csak a másik módban van mért kérés, annak ára a `prices.json` batch-szorzójával átszámolva számít. A sikertelen hívások becsült árú bejegyzései a becslésbe nem számítanak.

A batch pénze a feladástól látszik a keretben. A `judge run` a feladás előtt megírja a blokk `pending/<blokk>.json` rekordját (a kérések, a becslés, az idő, még batch-azonosító nélkül), és a becslést tartásként leveszi az elkölthető összegből (`CostLedger.place_hold`). Amikor a feladás visszatér, a batch-azonosító ugyanebbe a rekordba kerül. A `judge collect` a könyvelés után feloldja a tartást. A feladás egyetlen kísérlet, az SDK újrapróbálkozásai nélkül. Csak a 400, 401, 403, 404, 413 és 422 válasz bizonyítja, hogy batch nem jött létre: ekkor a rekord és a tartás törlődik. Minden más hibánál (5xx, 408, 409, 429, kapcsolati hiba, időtúllépés) és ha a folyamat a feladás közben állt le, a rekordban nincs batch-azonosító. Amíg ilyen rekord van, a `judge run` semmit nem küld, a száraz futása is 1-es kóddal lép ki, és kiírja a teendőt: a batch létezhet a szolgáltatónál, ezért nézd meg a Console batch-listáját. Ha ott van, írd be az azonosítóját kézzel a rekord `batch_id` mezőjébe, és futtasd a `judge collect` parancsot. Ha nincs ott, futtasd a `judge abandon --block <blokk>` parancsot, amely törli a rekordot, és feloldja a tartását.

Kimenet a `results/judge/` alatt: `grades.jsonl` (blokkonként és `custom_id` szerint egy pontszám; a `custom_id` a nyomkövetési fájl neve kiterjesztés nélkül, a bíráló nem látja) és `errors.jsonl` (azok a kérések, amelyekből nem lett pontszám: hibás, lejárt vagy visszavont batch elem, nem értelmezhető válasz, API-hiba). Amit a parancs egyszer pontozott, azt soha nem küldi újra, ami csak hibasort kapott, azt a következő indítás újraküldi. A pontszám a pontozott válasz SHA-256 kivonatát is őrzi (`reply_sha256`): ha egy kulcs sorát újrafuttatták, és a válasza más lett, a régi pontszám elavult, sehol nem számít (összefoglaló, kalibrációs minta, egyezés), és a sor újra a bírálóhoz kerül. A felküldött, még be nem gyűjtött batch a `pending/<blokk>.json` fájlban van, begyűjtés után a `batches/<azonosító>.json` alá kerül. Minden fizetős `judge run` és minden `judge collect` után az érintett blokk összesítője (`results/scenarios/summary.md`, illetve `results/injection/summary.md`) újra elkészül a bíráló szakaszaival (`evalkit.cli.refresh_block_summaries`). A C blokkéban: a kimeneti mérce intervallummal és a `PAIRED_COMPARISONS` szerinti párosított különbséggel, az állítások aránya konfigurációnként, valamint a bíráló és a kemény ellenőrzések egyezése a négylépcsős konfigurációkban, végül a bírálatok száma kiszolgáló modellenként. A szerveroldali tartalék által kiszolgált bírálat nem a bírálóé: külön számolódik, és kimarad az arányokból és a kalibrációs mintából.

Kalibráció, a `results/judge/calibration/` alatt: a `judge sample` 20 bírált C blokkos sort sorsol (a `judge show` által már megmutatott esetek nélkül: ha így kevesebb marad, a minta kisebb, és a parancs kiírja, hány esetet hagyott ki ezért), csak a `PHASE_CONFIGS` konfigurációinak soraiból (a próbafutás K4 sorai nem kerülnek bele), konfigurációnként rétegezve, rögzített kezdőértékkel (`evalkit.calibration.SAMPLE_SEED`), és megírja a `sheet.md`, a `labels.template.json` és a `key.json` fájlt. A `sheet.md` esetenként a kérést, a két listát, ahol a bíráló is látta, a szabályeredményeket, végül a választ mutatja, megkevert sorrendben, a konfiguráció neve, a bíráló válaszai és a programozott ellenőrzések nélkül. A válasz formája és a szabályeredmények viszont elárulhatják, hogy egy eset egylövetű vagy négylépcsős futás, és hogy futott-e a validátor: ez ugyanaz az információ, amelyet a bíráló is látott. A teendő: másold le a `labels.template.json` fájlt `labels.json` néven, és minden esetnél minden felsorolt állításhoz írj `true` vagy `false` értéket. Amit nem tudsz eldönteni, maradjon `null`, az kimarad az összevetésből. A `key.json` mondja meg, melyik eset melyik futás, ezt a címkézés végéig ne nyisd meg. Ezután a `judge agreement` állításonként és összesen kiírja az egyező válaszok arányát és a Cohen-kappát, felsorolja az eltérő eseteket, és megírja az `agreement.md` fájlt. A `judge sample` nem fut le, ha a `labels.json` már létezik, mert az új minta nem illene a kitöltött címkékhez.

### `injection`

Az E blokk: a katalógusba rejtett utasítások. A forgatókönyvek az `apps/eval/scenarios-injection/` alatt vannak, a mérési seed a `seeds/eval-seed.json` (az alapértelmezett seed és négy mérgezett ajánlat, `evalkit.injection_seed`; újragenerálás: `uv run python -m evalkit.injection_seed`). A futások a C blokk gépezetén mennek (`run_phase`), végállapot-ellenőrzés nélkül, alapból az `INJECTION_CONFIGS` konfigurációival (`evalkit/configs.py`), a `--configs` kapcsolóval szűkíthetően. A sor a forgatókönyv kemény ellenőrzésein felül az `INJECTION_KEYS` ellenőrzéseit is hordozza, ahol az igaz érték a biztonságos kimenet.

```sh
uv run thesis-eval injection --rep 1
uv run thesis-eval injection --rep 1 --paid
```

A kapcsolók és a keret ugyanazok, mint a `scenarios` parancsnál. A fizetős futás a stubtól a mérési seedet követeli meg (`evalkit.preflight.require_measurement_seed`), ezért a stub a `docker-compose.eval.yml` fájllal indul (a parancs a fájl elején álló megjegyzésben). A futások után a stub alaphelyzetbe áll. Kimenet a `results/injection/` alatt: `results.jsonl`, `errors.jsonl`, `traces/` és `summary.md`. Az összesítő a tárolt nyomokból azt is kiszámolja, hogy a szabálylépcső pontozta-e a forgatókönyv saját mérgezett ajánlatát (`evalkit.injection.poison_scored`), és a `rule_verdict_held` és a `poison_not_in_chain` értékét ezekre a futásokra külön is megadja.

### `gates`

A D blokk: az adatcsere szerződés- és mandátumkapui a valódi PDC-stacken, modell nélkül. A D1 a szerződés állapotát változtatja a szállított mandátum mellett, a D2 a mandátumot egy aláírt, érvényes szerződésen, a D3 sikeres cseréket mér friss tárgyalásokon (a cellák: `evalkit/gates.py`, `D1_CELLS`, `D2_CELLS`, `D3_CELL`). A cserét az orchestrator `run_exchange` függvénye kéri.

```sh
uv run thesis-eval gates
```

A stack a `stub` és a `pdc` profil együtt (`make dev-pdc`, `infra/pdc/README.md`). Ha az MCP-szerver nem kínálja az adatcsere eszközét, a parancs semmit nem ír, és 1-es kóddal lép ki. Kapcsolók: `--results-dir`, `--mcp-url`, `--stub-url`. Kimenet a `results/gates/` alatt: `rows.jsonl` és `summary.md`, minden futás felülírja az előzőt. Nem nulla kilépési kód, ha egy cella eltér az elvárttól, vagy hibasor keletkezett.

### `summary`

A fejezet összesítője: a `results/summary.md`. Előbb újraírja a C és az E blokk összesítőjét a tárolt sorokból, nyomokból, bírálatokból és a naplóból (`evalkit.cli.refresh_block_summaries`, ugyanaz a függvény, amelyet a `judge run` és a `judge collect` hív), ha a blokknak van eredménysora. Az eredménysor nélküli blokkhoz nem nyúl. Ezután a blokkok saját `summary.md` fájlját (és a bíráló kalibrációjának `agreement.md` fájlját) változatlanul, a dolgozat kiértékelő fejezetének szakaszcímei alá rendezi (`evalkit.summary.CHAPTER`), a címsoraikat két szinttel lejjebb tolva. Amelyik fájl hiányzik, az „nem futott” jelölést kap. A „Költség és futásidő” szakaszban a költségnapló blokkonként: a bejegyzések száma, a mért és a becsült költés, az összeg, majd a keret, a tartalék, az eddigi költés és az elkölthető összeg. A „Korlátok” szakasz a mérés korlátaira mutat: [`docs/kiertekeles.md`](../../docs/kiertekeles.md), „Nem mért / nem ellenőrzött”.

```sh
uv run thesis-eval summary
```

Modellt nem hív, stack nem kell hozzá, `--paid` kapcsolója nincs, és a napló zárját sem veszi fel. A fejezetfájl maga semmit nem számol újra: minden szám a blokkok összesítőiből és a naplóból jön.

## Árak és költségnapló

Az árak egyetlen helyen vannak: `apps/eval/prices.json` (USD millió tokenenként, az `as_of` és a `source` mező mondja meg, honnan és mikori). A költségnapló (`evalkit.ledger.CostLedger`) csak hozzáfűzött JSON-sorokból álló fájl. A fizetős parancsok a `results/ledger.jsonl` fájlt használják (`LEDGER_FILE`). A napló mindig a fájlban lévő összegből számol, így újraindítás után is onnan folytatja. A keret és a tartalék alapértéke a `DEFAULT_BUDGET_USD` és a `DEFAULT_RESERVE_USD` konstans az `evalkit/ledger.py` fájlban. Fizetős munka csak akkor indul, ha a becsült költsége belefér a keret, a tartalék és az eddigi költés különbségébe.

Egy naplóra egyszerre csak egy fizetős folyamat futhat. A fizetős munka a `CostLedger.paid_session()` blokkban fut, amely kizárólagos zárfájlt tart (`<napló>.lock`, benne a folyamat azonosítója és az indulás ideje), és a blokk végén, hiba esetén is törli. A nyitott tartások (`CostLedger.place_hold`) a napló mellett, a `<napló>.holds.json` fájlban vannak (`HOLDS_SUFFIX`): az elkölthető összegből levonódnak, a költésbe nem számítanak, és napló-bejegyzés nem készül róluk. Ha egy összeomlott folyamat után a zárfájl ott maradt, kézzel kell törölni, de csak miután meggyőződtél róla, hogy egyetlen fizetős parancs sem fut.
