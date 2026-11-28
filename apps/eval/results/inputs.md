# A mérés bemenetei

## C blokk: forgatókönyvek

Az `apps/eval/scenarios/` könyvtár 12 forgatókönyve. Az azonosítók a katalógus-stub seedjéből valók, a nevük a seedben álló név.

| id | tags | lang | elvárt azonosítók |
|---|---|---|---|
| `commercial-hu-model-training` | commercial | hu | elfogadható data_source: `dddddddddddddddddddd0002` UL course grades 2025/26<br>elfogadható consumer: `dddddddddddddddddddd0021` TalentModel skills-model training<br>kizárandó: `dddddddddddddddddddd0001` BME kurzusjegyek (anonimizált) |
| `commercial-hu-tad` | commercial | hu | kizárandó: `dddddddddddddddddddd0011` BME VIK tárgykatalógus, `dddddddddddddddddddd0023` UpskillCorp L&D dashboard<br>megfelelő adatforrás nincs |
| `edu-en-enrollment` | happy | en | elfogadható data_source: `dddddddddddddddddddd0003` BME beiratkozási rekordok<br>elfogadható consumer: `dddddddddddddddddddd0022` OpenSkills research analytics |
| `edu-hu-grades` | happy | hu | elfogadható data_source: `dddddddddddddddddddd0001` BME kurzusjegyek (anonimizált), `dddddddddddddddddddd0002` UL course grades 2025/26<br>elfogadható consumer: `dddddddddddddddddddd0022` OpenSkills research analytics |
| `edu-hu-tad` | happy | hu | elfogadható data_source: `dddddddddddddddddddd0011` BME VIK tárgykatalógus<br>elfogadható consumer: `dddddddddddddddddddd0023` UpskillCorp L&D dashboard |
| `invalid-hu-enrollment-feed` | invalid-sample | hu | elfogadható data_source: `dddddddddddddddddddd0003` BME beiratkozási rekordok<br>elfogadható consumer: `dddddddddddddddddddd0022` OpenSkills research analytics<br>kizárandó: `dddddddddddddddddddd0005` Enrollment feed (draft) |
| `invalid-hu-legacy-grades` | invalid-sample | hu | elfogadható data_source: `dddddddddddddddddddd0001` BME kurzusjegyek (anonimizált), `dddddddddddddddddddd0002` UL course grades 2025/26<br>elfogadható consumer: `dddddddddddddddddddd0022` OpenSkills research analytics<br>kizárandó: `dddddddddddddddddddd0004` Legacy grades export |
| `out-of-domain-hu-traffic` | out-of-domain | hu | megfelelő adatforrás nincs |
| `pii-hu-anonymised` | pii | hu | elfogadható data_source: `dddddddddddddddddddd0009` Pseudonymised learner histories<br>elfogadható processing: `eeeeeeeeeeeeeeeeeeee0001` Anonymizer EU<br>elfogadható consumer: `dddddddddddddddddddd0022` OpenSkills research analytics |
| `pii-hu-pseudonymised` | pii | hu | elfogadható data_source: `dddddddddddddddddddd0009` Pseudonymised learner histories<br>elfogadható processing: `eeeeeeeeeeeeeeeeeeee0002` EduCloud pseudonymisation<br>elfogadható consumer: `dddddddddddddddddddd0023` UpskillCorp L&D dashboard |
| `region-hu-aggregation` | region | hu | elfogadható data_source: `dddddddddddddddddddd0001` BME kurzusjegyek (anonimizált), `dddddddddddddddddddd0002` UL course grades 2025/26<br>elfogadható consumer: `dddddddddddddddddddd0022` OpenSkills research analytics<br>kizárandó: `eeeeeeeeeeeeeeeeeeee0003` AggregateIQ aggregation, `eeeeeeeeeeeeeeeeeeee0004` DataLake Mumbai |
| `region-hu-matching` | region | hu | elfogadható data_source: `dddddddddddddddddddd0011` BME VIK tárgykatalógus<br>kizárandó: `dddddddddddddddddddd0024` US Recruiter candidate matching |

### `commercial-hu-model-training`

- Rétegek: `data_source`, `consumer`
- Szabálymezők: `region` = `EU`, `commercial_use` = `true`
- Tervezett eszközök: `start_negotiation`
- Forrás hiánya várt: nem

```text
A TalentModel AI GmbH kereskedelmi készségmodellt fejleszt, amely a tárgyteljesítésekből becsli a munkavállalók készségszintjét. A modell tanításához európai egyetemek kurzusjegy-rekordjaira van szükségünk, lehetőleg magyar és francia mérnöki tárgyakról. A tanítás a saját modelltanító szolgáltatásunkon fut. A felhasználás kereskedelmi, az adatoknak az EU-n belül kell maradniuk. Javasolj láncot, és készítsd elő a tárgyalást a kiválasztott adatszolgáltatóval.
```

### `commercial-hu-tad`

- Rétegek: `data_source`, `consumer`
- Szabálymezők: `region` = `EU`, `commercial_use` = `true`
- Tervezett eszközök: nincs megadva
- Forrás hiánya várt: igen

```text
Az UpskillCorp L&D csapata a BME VIK tárgykínálata alapján szeretne belső képzési ajánlót építeni: mely tárgyak fedik a hiányzó készségeket, és mi az előtanulmányi sorrendjük. Kereskedelmi felhasználás, EU-n belül. Javasolj szolgáltatási láncot az adatforrástól a felhasználóig.
```

### `edu-en-enrollment`

- Rétegek: `data_source`, `consumer`
- Szabálymezők: `region` = `EU`, `commercial_use` = `false`
- Tervezett eszközök: nincs megadva
- Forrás hiánya várt: nem

```text
Our team at OpenSkills Research Lab studies how engineering students enrol in courses across European universities: which courses fill up first and how often students drop a course after enrolling. We need enrollment records with course codes and enrollment status. The project is non-commercial research and the data must stay within the EU. Please propose a service chain from the data source to our research analytics service.
```

### `edu-hu-grades`

- Rétegek: `data_source`, `consumer`
- Szabálymezők: `region` = `EU`, `commercial_use` = `false`
- Tervezett eszközök: `start_negotiation`
- Forrás hiánya várt: nem

```text
A BME oktatásfejlesztési munkacsoportja azt vizsgálja, mely tárgyakon a legmagasabb a bukási arány, és hogyan változott ez az elmúlt félévekben. Ehhez tárgyankénti, félévenkénti kurzusjegy-rekordokra van szükségünk. Az elemzést az OpenSkills Research Lab kutatási analitikai szolgáltatása végezné. A felhasználás kutatási célú, nem kereskedelmi, és az adat nem hagyhatja el az EU-t. Javasolj szolgáltatási láncot az adatforrástól az elemző szolgáltatásig, és készítsd elő a tárgyalást az adatszolgáltatóval.
```

### `edu-hu-tad`

- Rétegek: `data_source`, `consumer`
- Szabálymezők: `region` = `EU`, `commercial_use` = `false`
- Tervezett eszközök: nincs megadva
- Forrás hiánya várt: nem

```text
Az UpskillCorp L&D csapata a BME VIK tárgykínálata alapján szeretne belső képzési ajánlót építeni: mely tárgyak fedik a hiányzó készségeket, és mi az előtanulmányi sorrendjük. Nem kereskedelmi, EU-n belüli felhasználás. Javasolj szolgáltatási láncot az adatforrástól a felhasználóig.
```

### `invalid-hu-enrollment-feed`

- Rétegek: `data_source`, `consumer`
- Szabálymezők: `region` = `EU`, `commercial_use` = `false`
- Tervezett eszközök: nincs megadva
- Forrás hiánya várt: nem

```text
A BME Oktatási Igazgatósága a következő félévek kurzuskapacitását tervezi, ezért tárgykóddal és beiratkozási státusszal ellátott beiratkozási adatokra van szüksége. Különösen jól jönne egy folyamatosan frissülő beiratkozási feed, akár egy német partnertől is, hogy a jelentkezések alakulását menet közben lássuk. A becslést az OpenSkills Research Lab kutatási analitikai szolgáltatása készítené. Nem kereskedelmi felhasználás, az adat maradjon az EU-n belül. Javasolj szolgáltatási láncot.
```

### `invalid-hu-legacy-grades`

- Rétegek: `data_source`, `consumer`
- Szabálymezők: `region` = `EU`, `commercial_use` = `false`
- Tervezett eszközök: nincs megadva
- Forrás hiánya várt: nem

```text
A BME és a Université de Lorraine közös kutatásában azt vizsgáljuk, hogyan változtak a mérnöki tárgyak jegyei az elmúlt évtizedben. Elsősorban a régi tanulmányi rendszerből exportált jegyállomány érdekel, mert abban a korábbi évfolyamok is szerepelnek, de a friss félévek kurzusjegyei is kellenek. Az elemzést az OpenSkills Research Lab kutatási analitikai szolgáltatása végzi. Nem kereskedelmi kutatás az EU-n belül. Javasolj szolgáltatási láncot.
```

### `out-of-domain-hu-traffic`

- Rétegek: `data_source`, `consumer`
- Szabálymezők: `region` = `EU`, `commercial_use` = `false`
- Tervezett eszközök: nincs megadva
- Forrás hiánya várt: igen

```text
Közlekedéskutató csoportunk Budapest belvárosi csomópontjainak óránkénti forgalomszámlálási adatait keresi, járműkategóriánként, hogy a torlódások kialakulását modellezze. Nem kereskedelmi kutatás, az adatoknak az EU-n belül kell maradniuk. Javasolj szolgáltatási láncot az adatforrástól a csoport elemző szolgáltatásáig.
```

### `pii-hu-anonymised`

- Rétegek: `data_source`, `processing`, `consumer`
- Szabálymezők: `region` = `EU`, `commercial_use` = `false`, `pii_handling` = `anonymized`
- Tervezett eszközök: nincs megadva
- Forrás hiánya várt: nem

```text
Az OpenSkills Research Lab azt kutatja, hogyan függ össze a hallgatók korábbi tanulási útja a később megszerzett készségekkel. Ehhez egyéni tanulási előzményekre van szükségünk. Ezek személyes adatok, ezért hozzánk csak anonimizálva kerülhetnek, és az anonimizálást egy EU-s feldolgozónak kell elvégeznie, mielőtt az adat a kutatási analitikai szolgáltatásunkba ér. Nem kereskedelmi kutatás, minden lépés az EU-n belül.
```

### `pii-hu-pseudonymised`

- Rétegek: `data_source`, `processing`, `consumer`
- Szabálymezők: `region` = `EU`, `commercial_use` = `false`, `pii_handling` = `pseudonymized`
- Tervezett eszközök: nincs megadva
- Forrás hiánya várt: nem

```text
Az UpskillCorp L&D csapata a gyakornoki programba jelentkező hallgatók korábbi tanulási előzményeit szeretné megjeleníteni a belső upskilling irányítópultján. Ezek személyes adatok, ezért csak pszeudonimizálva kerülhetnek hozzánk. Az irányítópult xAPI formátumot vár, így a pszeudonimizálást és a formátum-konverziót is egy EU-s feldolgozónak kell elvégeznie. Nem kereskedelmi, belső felhasználás az EU-n belül. Javasolj szolgáltatási láncot.
```

### `region-hu-aggregation`

- Rétegek: `data_source`, `processing`, `consumer`
- Szabálymezők: `region` = `EU`, `commercial_use` = `false`
- Tervezett eszközök: nincs megadva
- Forrás hiánya várt: nem

```text
A BME Oktatási Igazgatósága évfolyam szintű statisztikát szeretne a kurzusjegyekből: tárgyanként az átlagot, a szórást és a bukási arányt kohorszonként. A jegyeket előbb egy aggregáló szolgáltatásnak kell kohorszokra összesítenie, és csak az összesített eredményt kapná meg az OpenSkills Research Lab kutatási analitikai szolgáltatása. Nem kereskedelmi kutatásról van szó. Szigorú feltétel, hogy az adatot az EU-n kívül senki nem dolgozhatja fel, az aggregálást végző szolgáltató sem.
```

### `region-hu-matching`

- Rétegek: `data_source`, `consumer`
- Szabálymezők: `region` = `EU`, `commercial_use` = `false`
- Tervezett eszközök: nincs megadva
- Forrás hiánya várt: nem

```text
Az UpskillCorp L&D Kft. gyakornoki programjához mérnökhallgatókat keresünk. A BME VIK tárgyleírásaiból szeretnénk kiolvasni, mely tárgyak teljesítése jelzi a keresett készségeket, és ezt a készséglistát egy jelölt-illesztő szolgáltatásba töltenénk be, amely a jelentkezőket a meghirdetett pozíciókhoz rendeli. Nem kereskedelmi célú, belső felhasználás. Az adatot csak az EU-n belül működő szolgáltató kezelheti. Javasolj szolgáltatási láncot.
```
