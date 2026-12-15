# tad-scraper: BME VIK tantárgyadatlapok

A portal.vik.bme.hu nyilvános tárgylistájából és a HU/EN tantárgyadatlapokból (TAD) strukturált JSON-t készít. Minden tárgyhoz rögzíti, hogy mely képzési szintek (bsc, msc, phd) listáján szerepel.

## Indítás

```
uv sync
uv run tad-scraper run
```

A gyökérből: `pnpm run tad:run` vagy `make tad-run`. A `run` alapból az aktív tárgyakat, magyarul és angolul tölti le, kérésenként 1 másodperc szünettel, a kimenet a `data/` mappába kerül.

## Alparancsok és kapcsolók

| Alparancs | Mit csinál |
| --- | --- |
| `list` | letölti a listaoldalakat, és soronként kiírja: `<program> active=<1 vagy -1>: <darabszám>` |
| `fetch` | a listák után letölti a tárgyoldalakat a gyorsítótárba, kimeneti fájlt nem ír |
| `parse` | csak a gyorsítótárból dolgozik, hálózati kérés nélkül; hiányzó lista esetén hiba (kilépési kód 1), hiányzó tárgyoldalnál `fetch_error`: `<nyelv>: not cached` |
| `run` | `list` + `fetch` + `parse` + a három kimeneti fájl írása |
| `serve` | csak olvasható adat-API a kimeneti mappából (lásd „Adat-API”) |

| Kapcsoló | Alapérték | Jelentés |
| --- | --- | --- |
| `--include-inactive` | ki | az inaktív (`active=-1`) listákat is letölti |
| `--include-individual` | ki | az egyéni munkára épülő tárgyakat is feldolgozza (lásd „Kihagyott tárgyak”) |
| `--lang` | `hu,en` | nyelvek vesszővel; `--lang en` esetén a HU oldal nem készül, így `has_datasheet` hamis lesz |
| `--no-persons` | ki | a `responsible`, `lecturers`, `authors` mezők kiürülnek, a szabad szövegben a tárgy saját oktatóinak neve `[név]`, az e-mail-cím `[e-mail]` lesz (lásd „Adat”) |
| `--refresh` | ki | a gyorsítótár figyelmen kívül hagyása, mindent újra letölt |
| `--limit N` | nincs | csak az első N tárgykód (rendezve) a `fetch`/`parse`/`run` alparancsokban |
| `--rate` | `1.0` | szünet másodpercben két hálózati kérés között, nem lehet negatív |
| `--cache-dir` | `cache` | gyorsítótár, a munkakönyvtárhoz képest |
| `--out-dir` | `data` | kimeneti mappa |
| `--log-level` | `INFO` | `DEBUG`, `INFO`, `WARNING` vagy `ERROR` |

Kilépési kód: 0, ha a kimenet elkészült (tárgyankénti hibák mellett is), 1, ha egy listaoldal nem tölthető le vagy nem értelmezhető. A tárgyankénti hibák a tárgy `fetch_error` mezőjébe kerülnek. A `fetch`, `parse` és `run` végén egy naplósor összegzi őket: `Tárgyankénti hiba: <N> tárgy`, hiba esetén WARNING szinten, a tárgykódokkal.

## Kimenet

A fájlok UTF-8, LF sorvégű, 2 szóközzel behúzott JSON-ok.

`subjects.json`: tárgyak listája, kód szerint rendezve.

- `code`, `name`: tárgykód és név a listából.
- `active`: aktív-e a tárgy.
- `has_datasheet`: van-e feltöltött magyar adatlap.
- `programs`: azok a képzési szintek (`bsc`, `msc`, `phd`), amelyek listáján a tárgy szerepel.
- `department`: `abbr` és `name`, a tanszék rövidítése és neve.
- `credit`: az adatlap kreditje, ennek hiányában a listáé.
- `hu`, `en`: a nyelvi adatlap (`null`, ha nincs vagy nem tölthető le). Mezői:
  - `name`: a tárgy neve az adatlapon; `name_en`: az angol név (csak a `hu` adatlapon, az `en` adatlapon `null`).
  - `semester`, `requirement_code` (például `2/1/0/v`), `credit`, `course_semester`: a „Tantárgykód” vagy „Course ID” kezdetű fejléctáblázatból; ha ilyen táblázat nincs, `null`.
  - `program_block`: a szak és specializáció a fejlécből; `last_modified`: az adatlap utolsó módosításának napja.
  - `responsible`: a tantárgyfelelős; `department_url`: a tárgy tanszéki weboldala; `lecturers`: az előadók, soronként egy; `authors`: a tematika kidolgozói, ugyanígy. Táblázatos forrásnál egy sor cellái `, `-vel összefűzve, a „Név” vagy „Name” kezdetű fejlécsor nélkül.
  - `builds_on`: az épülő témakörök szövege.
  - `prerequisites`: `mandatory_raw` és `recommended_raw` a „Kötelező:” és „Ajánlott:” szöveg, `subject_codes` a szakaszban említett tárgykódok (`BME` előtag nélkül, a tárgy saját kódja nélkül). Ez a lista a kötelező, az ajánlott és a kizáró feltételek kódjait együtt tartalmazza, tehát nem a kötelező előfeltételek listája.
  - `objectives`: a célkitűzés szövege; `learning_outcomes`: a „… képes lesz:” sor utáni felsorolás elemei (a bevezető sor az `objectives` szövegében marad).
  - `syllabus`, `teaching_method`, `requirements`, `retake`, `consultation`: a tematika, az oktatás módja, a követelmények, a pótlás és a konzultáció szövege.
  - `literature`: az irodalom, soronként egy.
  - `workload`: az óraterhelés-táblázat sorai (címke és óraszám; „42 óra” és „14x6=84” alak is), `total_hours`: az „Összesen”, „Total” vagy „Sum” sor értéke. A más alakú értékek (például „28+14”) kimaradnak.
  - `extra_sections`: az ismeretlen címkéjű szakaszok, címke szerint.
  - Ha egy számozott szakasz kétszer szerepel, a szöveges mezőhöz az eltérő második szöveg új sorban hozzáfűződik, a lista és szerkezetes mezőkben az első nem üres érték marad.
- `fetch_error`: a hibák `; `-vel elválasztva (`hu: HTTP 404`, `en: transport error`, `parse: hu: <üzenet>`), különben `null`.
- `source_url`: a magyar tárgyoldal címe.
- `fetched_at`: a magyar tárgyoldal gyorsítótár-fájljának módosítási ideje UTC-ben, `null`, ha az oldal nincs a gyorsítótárban.
  - Ez csak addig a letöltés ideje, amíg a gyorsítótár azon a gépen marad, amelyik letöltötte. Másolás vagy kicsomagolás után a fájl ideje, és vele a `fetched_at`, megváltozhat.
  - `--lang en` esetén is a HU fájlra vonatkozik: ha az nincs a gyorsítótárban, `null`, ha egy korábbi futásból ott van, annak az ideje.

`index.json`: objektum, kulcsa a tárgykód (rendezve), értéke egy sor: `name`, `programs`, `department_abbr`, `credit`, `active`, `has_datasheet`.

`meta.json`: a futás adatai.

- `scraped_at`: az írás UTC ideje.
- `source`: az aktív `all` lista címe.
- `scraper_version`: a csomag verziója.
- `counts`: `listed_active` és `listed_inactive` (az `all` lista darabszáma, kapcsoló nélkül utóbbi 0), `excluded_individual` (a névszabály miatt kihagyott tárgyak száma, a `--limit` előtt számolva), `bsc`, `msc`, `phd` (a kiírt tárgyak közül ennyi viseli a címkét), `with_datasheet`, `fetch_errors`, `written` (szintén a kiírt tárgyakra).
- `excluded_individual_codes`: a névszabály miatt kihagyott tárgyak kódjai, rendezve (`--include-individual` mellett üres lista).
- `options`: a futás kapcsolói (`include_inactive`, `include_individual`, `lang`, `no_persons`, `refresh`, `limit`, `rate`).

## Kihagyott tárgyak

Az egyéni munkára épülő tárgyak alapból kimaradnak a letöltésből és a kimenetből. Többségüknek van adatlapja, de ugyanaz a tárgy minden tanszéken külön kóddal fut, nagyrészt azonos sablonszöveggel, így tárgyi tartalom helyett ismétlődő tételeket adnának. A szabály a tárgy listabeli nevére illeszkedik (`tad_scraper.listing.is_individual_work`), kis- és nagybetűtől függetlenül: „önálló laboratórium”, „önálló projekt”, „önálló munka”, „témalaboratórium”, „diplomatervezés”, „diplomamunka”, „szakdolgozat”, „szakmai gyakorlat”, „projektgyakorlat”, „projektfeladat”, „projektlaboratórium” vagy „projekt laboratórium”, „design project”, valamint a „thesis” szó. Kivétel a „Szoftver projekt laboratórium”: ez csoportos labor saját, pontokba szedett tematikával, ezért marad. A kihagyott kódok listája a `meta.json` `excluded_individual_codes` mezőjében áll. A `--include-individual` kapcsoló visszateszi őket.

## Tárgyleírás-rekord

A `tad_scraper.record.to_course_record(subject, lang)` egy tárgy egy nyelvi adatlapjából lapos rekordot (`CourseRecord`) készít, a `course_record_json` pedig camelCase kulcsú JSON-szótárrá alakítja, a `null` és az üres lista kulcsai nélkül.

Személynevek: a rekordnak nincs személynév-mezője, a `responsible`, `lecturers` és `authors` nem kerül bele. A szabad szövegben (`objectives`, `syllabus`, a `learningOutcomes` elemei) a tárgy saját, ugyanazon a nyelvi adatlapon felsorolt oktatóinak neve `[név]` lesz. A puszta nevet a `tad_scraper.record.bare_name` állítja elő: az első vessző utáni rész és a címek (Dr., Prof., PhD, DSc, habil. stb.) kimaradnak, a név a bejegyzés elején álló nagybetűs szavak sora az első beosztásszóig. Az egy szóból álló és a szabad szöveges bejegyzések (például „guest lecturers from …”) nem számítanak névnek. A csere kis- és nagybetűtől független, egész szavas, ezért a toldalékos alak („Minta Péternek”) és a más sorrendű alak megmarad. Más név, például egy vendégelőadóé, a szabad szövegben felismeretlen maradhat.

| Kulcs | Forrás |
| --- | --- |
| `courseCode` | `Subject.code` |
| `courseName` | a kért nyelvű adatlap `name` mezője |
| `language` | a kért nyelv (`hu` vagy `en`) |
| `credits` | az adatlap `credit` mezője, ennek hiányában `Subject.credit` |
| `department` | `Subject.department.abbr` |
| `programmes` | `Subject.programs` |
| `requirementCode` | `requirement_code` |
| `objectives`, `syllabus` | `objectives`, `syllabus` |
| `learningOutcomes` | `learning_outcomes` |
| `prerequisiteCodes` | `prerequisites.subject_codes` |
| `totalHours` | `total_hours` |
| `lastModified` | `last_modified` (`YYYY-MM-DD`) |
| `sourceUrl` | a kért nyelvű tárgyoldal címe |

Az üres szöveges mező hiányzónak számít. Nincs rekord (`None`), ha a kért nyelven nincs adatlap, vagy sem az adatlapnak, sem a tárgynak nincs kreditje; a 0 kredit érvényes. A teljes adaton (`data/subjects.json`) 1492 magyar és 583 angol rekord készül, kredit mindkét nyelven 0 és 7 között; 0 kredites 14 magyar és 5 angol rekord. A magyar rekordok száma egyenlő a `meta.json` `with_datasheet` értékével, ezt a `tests/test_data.py` ellenőrzi, a katalógus-stub `entries` értéke erre épül.

## Adat

A `data/` mappa a 2026-11-10-i teljes futás gyorsítótárából, `uv run tad-scraper parse --no-persons` paranccsal készült (aktív tárgyak az egyéni munkára épülők nélkül, `hu,en`, 0 tárgyankénti hiba). A számok a `data/meta.json` és a `data/subjects.json` fájlból mérve:

| Mérőszám | Érték |
| --- | --- |
| listázott aktív tárgy (`listed_active`) | 2109 |
| kihagyott egyéni tárgy (`excluded_individual`) | 518 |
| kiírt tárgy (`written`) | 1591 |
| magyar adatlappal (`with_datasheet`) | 1492 |
| angol adatlappal (`en` nem `null`) | 583 |
| `bsc` / `msc` / `phd` címkével | 519 / 692 / 115 |
| képzési szint címke nélkül | 265 |
| `subjects.json` / `index.json` mérete | 14,2 MB / 317 kB |

Tudnivalók az adatról:

- A `has_datasheet` mezőt a scraper a tárgyoldal tartalmából állítja, nem a portál `has_datasheet` szűrőjéből; a kettő néhány tárgynál eltér.
- A mezők kitöltöttsége a forrástól függ. Az 1492 magyar adatlapból célkitűzés 1483, tematika 1474, irodalom 1447, óraterhelés-táblázat (`workload`) 1441, összóraszám (`total_hours`) 1410, előtanulmányi tárgykód 846 adatlapon van.
- A `learning_outcomes` lista csak 7 adatlapon nem üres, mert a „képes lesz:” utáni felsorolás ritka forma. A tanulási eredmények a többi adatlapon az `objectives` szövegében maradnak.
- 347 adatlapon van `extra_sections`, jellemzően „IMSc tematika és módszer”, „IMSc pontozás” és „Egyéb megjegyzések”.
- A közzétett adat személyek nélküli. A `--no-persons` kapcsoló a `tad_scraper.record.without_persons` függvénnyel kiüríti a `responsible`, `lecturers` és `authors` mezőt, előtte pedig az ezekben felsorolt oktatók nevét a szabad szöveges mezőkben `[név]`-re, az e-mail-címeket `[e-mail]`-re cseréli. A kiszolgált tárgyleírás-rekordok ettől nem változnak: a 2075 rekord azonos azzal, amit a neveket tartalmazó adatból a `to_course_record` készít (2026-12-15-én mérve). A `literature` mező változatlan, a hivatkozott művek szerzői benne maradnak. Olyan név, amely nem szerepel az adatlap oktatói között, megmaradhat: címmel (Dr., Prof.) jelölt név az irodalmon kívül 7 szövegben áll.

Újraelőállítás hálózat nélkül, a gyorsítótárból: `uv run tad-scraper parse --no-persons` (néhány perc, 2026-12-15-én 4 perc). Változatlan gyorsítótárból az `index.json` bájtra azonos lesz, a `subjects.json` pedig csak akkor, ha a gyorsítótár fájljainak módosítási ideje is változatlan, mert abból jön a `fetched_at`. A `meta.json` a `scraped_at` miatt mindig eltér.

## A forrás szerkezete

A portál szűrőnként (`all`, `bsc`, `msc`, `phd`, aktív és inaktív) egy-egy listaoldalon adja a tárgyakat. Az `all` oldal adja az alapot, a program-oldalak a `programs` címkéket. A tárgyoldal (`/kepzes/targyak/<KÓD>/<nyelv>/`) egy fejlécből és címkézett szakaszokból áll; ha a HU oldalon nincs adatlap, az EN oldalt nem kérjük le.

## Gyorsítótár

A letöltött HTML a `--cache-dir` alatt UTF-8-ra alakítva (a portál iso-8859-2-t ad) marad meg:

- `list/<program>-<active>.html`, például `list/all-1.html`, `list/bsc--1.html`
- `subjects/<KÓD>.<nyelv>.html`, például `subjects/VIMIAC04.hu.html`

Létező fájlt a scraper nem tölt le újra, kivéve a `--refresh` kapcsolóval.

## Udvariasság

Két hálózati kérés között `--rate` másodperc a szünet. Hibás (5xx vagy átviteli hiba) kérést legfeljebb háromszor próbál újra, 1, 2, majd 4 másodperc várakozással; 4xx válasznál nem próbálkozik újra. A User-Agent: `dataspace-ai-orchestrator tad-scraper (BME VIK diplomamunka)`.

## Adat-API

A `serve` alparancs csak olvasható HTTP-API-ként kiszolgálja a `--out-dir` mappa `subjects.json` fájljának tárgyleírás-rekordjait. Ez a szolgáltatói végpont az adattér-csatlakozó (PDC) mögött: a csatlakozó innen kéri le a katalógust. A rekordot ugyanaz a `to_course_record` és `course_record_json` állítja elő, mint a fájlokban, így személynév-mező ebben sincs. A fájlt az API az indításkor egyszer tölti be.

```
uv run tad-scraper serve --host 127.0.0.1 --port 8400 --out-dir data
```

A `serve` kapcsolói: `--host` (alapérték `127.0.0.1`), `--port` (`8400`), `--out-dir` (`data`). A scraper-kapcsolók nem tartoznak hozzá. A `Dockerfile` a `data/` mappát az image-be másolja, és `0.0.0.0:8400` címen indítja.

| Végpont | Válasz |
| --- | --- |
| `GET /health` | `{"status": "ok", "records": {"hu": <darab>, "en": <darab>}}` |
| `GET /v1/courses?lang=hu&limit=&offset=` | rekordok JSON-tömbje; `lang`: `hu` (alapérték) vagy `en`; `limit` nélkül a teljes lista; `limit` legalább 1, `offset` legalább 0, hibás érték 422 |
| `GET /v1/courses/{code}?lang=hu` | egy rekord; ismeretlen tárgykódra vagy a kért nyelven hiányzó rekordra 404 |

A teljes magyar lista (`GET /v1/courses`) 1492 rekord, kb. 5,9 MB.

## Tesztek

`uv run pytest -q` · `uv run ruff check .` · `uv run ruff format --check .` · `uv run mypy .`

A tesztek hálózat nélkül futnak (`httpx.MockTransport`), a `tests/fixtures/` mappa mentett oldalait használják.
