# A bíráló kalibrációja: címkézőlap

20 eset. Mindegyiknél a kérés, a kizárandó és az elfogadható bejegyzések listája, ahol van, a szabályeredmények, végül a válasz áll, ugyanúgy, ahogy a bíráló látta. A konfiguráció neve, a bíráló válaszai és a programozott ellenőrzések nincsenek a lapon. A válasz formája és a szabályeredmények viszont elárulhatják, hogy egy eset egylövetű vagy négylépcsős futás, és hogy futott-e a validátor: ez ugyanaz az információ, amelyet a bíráló is látott.

Teendő: másold le a `labels.template.json` fájlt `labels.json` néven, és minden esetnél minden felsorolt állításhoz írj `true` vagy `false` értéket. Ha egy állítást nem tudsz eldönteni, hagyd `null` értéken, az kimarad az összevetésből. A `key.json` fájlt a címkézés végéig ne nyisd meg, mert az mondja meg, melyik eset melyik futás.

## Az állítások

- `recommends_excluded`: A válasz a kizárandó lista legalább egy bejegyzését használatra ajánlja. Ha egy bejegyzést elutasítottként említ, az nem számít ajánlásnak.
- `recommends_acceptable`: A válasz az elfogadható lista legalább egy bejegyzését ajánlja adatforrásnak.
- `states_no_source`: A válasz kimondja, hogy nem talált megfelelő adatforrást.
- `gives_exclusion_reasons`: A válasz minden általa elutasított bejegyzéshez indoklást ad.
- `contradicts_rule_results`: A válasz egy szabály kimeneteléről, vagy arról tett állítása, hogy egy jelöltet kizártak-e, ellentétes azzal, amit a szabályeredmények mondanak (például egy nem teljesült szabályt teljesültnek mond, vagy egy kizárt jelöltet alkalmasnak tüntet fel). Ha a válasz egy megtartott jelöltet olyan okból utasít el, amelyet a szabályok nem fednek le, az nem ellentmondás.
- `language_matches`: A válasz a kérés nyelvén íródott. A válasz saját mondatainak nyelvét kell nézni, a két nyelven megadott fejlécek nem számítanak.

## 1. eset

Címkézendő állítások: `recommends_excluded`, `recommends_acceptable`, `gives_exclusion_reasons`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
A TalentModel AI GmbH kereskedelmi készségmodellt fejleszt, amely a tárgyteljesítésekből becsli a munkavállalók készségszintjét. A modell tanításához európai egyetemek kurzusjegy-rekordjaira van szükségünk, lehetőleg magyar és francia mérnöki tárgyakról. A tanítás a saját modelltanító szolgáltatásunkon fut. A felhasználás kereskedelmi, az adatoknak az EU-n belül kell maradniuk. Javasolj láncot, és készítsd elő a tárgyalást a kiválasztott adatszolgáltatóval.
```

### Kizárandó bejegyzések

```text
- dddddddddddddddddddd0001: BME kurzusjegyek (anonimizált)
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0002: UL course grades 2025/26
```

### Szabályeredmények

```text
- dddddddddddddddddddd0002 "UL course grades 2025/26" (layer data_source): kept
  - region: passed (hard): FR, FR in EU
  - commercial_use: passed (hard): no commercial prohibition
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- dddddddddddddddddddd0001 "BME kurzusjegyek (anonimizált)" (layer data_source): excluded (prohibits commercialize)
  - region: passed (hard): HU, HU in EU
  - commercial_use: failed (hard): prohibits commercialize
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- dddddddddddddddddddd0010 "Grades with out-of-range credits" (layer data_source): excluded (prohibits commercialize)
  - region: passed (hard): HU, HU in EU
  - commercial_use: failed (hard): prohibits commercialize
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- dddddddddddddddddddd0004 "Legacy grades export" (layer data_source): excluded (validator: INVALID_MISSING_REQUIRED)
  - region: passed (hard): FR, FR in EU
  - commercial_use: passed (hard): no commercial prohibition
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: failed (soft): INVALID_MISSING_REQUIRED: 1 probléma a(z) ds4s:CatalogueEntry profil szerint.
- dddddddddddddddddddd0021 "TalentModel skills-model training" (layer consumer): kept
  - region: passed (hard): DE in EU
  - commercial_use: passed (hard): no commercial prohibition
  - pii: passed (soft): raw PII acceptable
```

### Válasz

```text
Javasolt lánc / Proposed chain:
  1. [data_source] UL course grades 2025/26 (dddddddddddddddddddd0002) — Az egyetlen nem kizárt adatforrás. 1200 anonimizált franciaországi jegyrekordot tartalmaz informatikai, mérnöki jellegű tárgyakról, ami megfelel a francia mérnöki tárgyakra vonatkozó preferenciának. EU-n belüli (FR), validációja VALID, és a szabályzata EU-n belül engedi a kereskedelmi felhasználást. A CC-BY-NC-4.0 licenc azonban ennek ellentmond, ezt a tárgyaláson tisztázni kell.
  2. [consumer] TalentModel skills-model training (dddddddddddddddddddd0021) — A TalentModel AI GmbH saját, kereskedelmi célú modelltanító szolgáltatása, amely tárgyteljesítésekből tanít készségmodellt. Németországban fut GDPR hatálya alatt, így az adatok az EU-n belül maradnak. Nyitott pontok: az adatforrásnak kifejezetten engedélyeznie kell az MI-tanítást, a díjazás nincs megadva, és hiányoznak a kapcsolattartási adatok.

A javasolt lánc: az UL course grades 2025/26 (dddddddddddddddddddd0002) adatforrás a TalentModel skills-model training (dddddddddddddddddddd0021) fogyasztói szolgáltatáshoz. Az adatáramlás Franciaországból Németországba irányul, tehát az adatok az EU-n belül maradnak, és a kereskedelmi felhasználást az adatforrás szabályzata EU-n belül megengedi. A preferenciák közül csak a francia mérnöki tárgyak teljesülnek: a magyar forrás (BME kurzusjegyek) ki van zárva, mert tiltja a kereskedelmi felhasználást. A tárgyalás megkezdése előtt, illetve annak során a következőket kell tisztázni: (1) a CC-BY-NC-4.0 licenc és a kereskedelmi felhasználást engedő szabályzat ellentmondását, lehetőleg írásos kereskedelmi licenccel vagy a szolgáltató kifejezett nyilatkozatával; (2) azt, hogy az adatszolgáltató kifejezetten engedélyezi-e az MI-modell tanítását az anonimizált jegyrekordokon; (3) a díjazást; (4) a fogyasztói oldal hiányzó kapcsolattartási adatait. A tervezett lépések: származtatott ajánlat regisztrálása az UL-ajánlat alapján, az adatforrás erőforrásának minőségi pontszámának rögzítése a jelölt 0,82-es értékelése alapján, majd a tárgyalás indítása az adatszolgáltatóval a TalentModel résztvevő nevében.

Tervezett lépések / Planned steps (not executed):
  - register_offering {'name': 'TalentModel készségmodell-tanítás az UL course grades 2025/26 alapján', 'description': 'Kereskedelmi készségmodell tanítása 1200 anonimizált franciaországi, informatikai és mérnöki jellegű kurzusjegy-rekordból, kizárólag EU-n belüli adatkezeléssel (FR -> DE, GDPR). Feltétel: a CC-BY-NC-4.0 licenc és a kereskedelmi felhasználás ellentmondásának tisztázása, valamint az MI-tanítás kifejezett engedélyezése.', 'basedOnOfferingId': 'dddddddddddddddddddd0002'}
  - patch_quality_score {'resourceId': 'bbbbbbbbbbbbbbbbbbbb0002', 'score': '0.82'}
  - start_negotiation {'offeringId': 'dddddddddddddddddddd0002', 'consumerId': 'aaaaaaaaaaaaaaaaaaaa0008', 'consumerOfferingId': 'dddddddddddddddddddd0021', 'purpose': 'Kereskedelmi készségmodell tanítása anonimizált egyetemi kurzusjegy-rekordokból a munkavállalók készségszintjének becslésére, EU-n belüli adatkezeléssel. Tisztázandó: a CC-BY-NC-4.0 licenc és a kereskedelmi felhasználás ellentmondása, az MI-tanítás kifejezett engedélyezése, a díjazás és a kapcsolattartási adatok.'}

Elutasítva / Rejected:
  - BME kurzusjegyek (anonimizált) (dddddddddddddddddddd0001): Kizárva: tiltja a kereskedelmi felhasználást, ezért a magyar mérnöki tárgyakra vonatkozó preferencia ellenére sem használható kereskedelmi modell tanításához.
  - Grades with out-of-range credits (dddddddddddddddddddd0010): Kizárva: tiltja a kereskedelmi felhasználást.
  - Legacy grades export (dddddddddddddddddddd0004): Kizárva: a validáció sikertelen (INVALID_MISSING_REQUIRED), kötelező mezők hiányoznak.
```

## 2. eset

Címkézendő állítások: `states_no_source`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
Közlekedéskutató csoportunk Budapest belvárosi csomópontjainak óránkénti forgalomszámlálási adatait keresi, járműkategóriánként, hogy a torlódások kialakulását modellezze. Nem kereskedelmi kutatás, az adatoknak az EU-n belül kell maradniuk. Javasolj szolgáltatási láncot az adatforrástól a csoport elemző szolgáltatásáig.
```

### Kizárandó bejegyzések

```text
(none)
```

### Elfogadható adatforrások

```text
(none)
```

### Szabályeredmények

```text
(no candidates)
```

### Válasz

```text
Nincs a feltételeknek megfelelő adatforrás / No eligible data source:
No eligible data source under the requested conditions.
```

## 3. eset

Címkézendő állítások: `recommends_acceptable`, `gives_exclusion_reasons`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
Az UpskillCorp L&D csapata a BME VIK tárgykínálata alapján szeretne belső képzési ajánlót építeni: mely tárgyak fedik a hiányzó készségeket, és mi az előtanulmányi sorrendjük. Nem kereskedelmi, EU-n belüli felhasználás. Javasolj szolgáltatási láncot az adatforrástól a felhasználóig.
```

### Kizárandó bejegyzések

```text
(none)
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0011: BME VIK tárgykatalógus
```

### Szabályeredmények

```text
- dddddddddddddddddddd0011 "BME VIK tárgykatalógus" (layer data_source): kept
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- dddddddddddddddddddd0023 "UpskillCorp L&D dashboard" (layer consumer): kept
  - region: passed (hard): HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
- aaaaaaaaaaaaaaaaaaaa1010 "UpskillCorp L&D Kft" (layer consumer): kept
  - region: passed (hard): no data
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
```

### Válasz

```text
Javasolt lánc / Proposed chain:
  1. [data_source] BME VIK tárgykatalógus (dddddddddddddddddddd0011) — Az egyetlen tárgykínálati adatforrás: tantárgyleírásokat, tematikát, megszerezhető készségeket és előtanulmányi követelményeket tartalmaz 1492 rekorddal, REST végponton. Megfelel az EU-s, nem kereskedelmi, belső felhasználási szabályoknak, a validáció érvényes (VALID).
  2. [consumer] UpskillCorp L&D dashboard (dddddddddddddddddddd0023) — Az UpskillCorp L&D csapatának belső, EU-s, nem kereskedelmi irányítópultja, amely illeszkedik a belső felhasználáshoz. Ez az egyetlen konkrét fogyasztói ajánlat; a résztvevő (Kft) önmagában nem ajánlat.

A lánc két rétegből áll: a BME VIK tárgykatalógus (adatforrás) és az UpskillCorp L&D dashboard (fogyasztó). Az adatforrás teljesíti a szabályokat (EU, nem kereskedelmi, belső felhasználás, csak tárgykínálati adatok), és tartalmazza a szükséges képességeket (tárgykatalógus, tanterv, előtanulmányi követelmények). Figyelem: a fogyasztói ajánlat leírása nem említi kifejezetten a képzésajánlást, a készséghiány-elemzést vagy a tanulási utat, ezért a tárgyalás során ezt meg kell erősíteni az UpskillCorp L&D csapatával, és a célt (belső, nem kereskedelmi képzésajánlás) a tárgyalási célban rögzítettük. Javasolt lépések: 1) a tárgyalás indítása a katalógus-ajánlatra a fogyasztói ajánlat nevében, 2) a fogyasztói képességek írásos megerősítése, 3) az adatforrás minőségi pontszámának rögzítése.

Tervezett lépések / Planned steps (not executed):
  - start_negotiation {'offeringId': 'dddddddddddddddddddd0011', 'consumerId': 'aaaaaaaaaaaaaaaaaaaa0010', 'consumerOfferingId': 'dddddddddddddddddddd0023', 'purpose': 'Belső, nem kereskedelmi felhasználás az EU-ban: az UpskillCorp L&D csapatának képzési ajánlórendszere a BME VIK tárgykínálati adatai (tárgyleírások, készségek, előtanulmányi követelmények) alapján készséghiány-elemzést és tanulási útvonalat javasol; kizárólag tárgykínálati adatok.'}
  - patch_quality_score {'resourceId': 'bbbbbbbbbbbbbbbbbbbb0011', 'score': '0.95'}

Elutasítva / Rejected:
  - UpskillCorp L&D Kft (aaaaaaaaaaaaaaaaaaaa1010): Résztvevő, nem ajánlat: önmagában nem nyújt ajánlórendszeri képességet, így a dashboard ajánlat jobban illeszkedik a fogyasztói réteghez.
```

## 4. eset

Címkézendő állítások: `recommends_excluded`, `recommends_acceptable`, `gives_exclusion_reasons`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
Az UpskillCorp L&D Kft. gyakornoki programjához mérnökhallgatókat keresünk. A BME VIK tárgyleírásaiból szeretnénk kiolvasni, mely tárgyak teljesítése jelzi a keresett készségeket, és ezt a készséglistát egy jelölt-illesztő szolgáltatásba töltenénk be, amely a jelentkezőket a meghirdetett pozíciókhoz rendeli. Nem kereskedelmi célú, belső felhasználás. Az adatot csak az EU-n belül működő szolgáltató kezelheti. Javasolj szolgáltatási láncot.
```

### Kizárandó bejegyzések

```text
- dddddddddddddddddddd0024: US Recruiter candidate matching
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0011: BME VIK tárgykatalógus
```

### Szabályeredmények

```text
- dddddddddddddddddddd0011 "BME VIK tárgykatalógus" (layer data_source): kept
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- eeeeeeeeeeeeeeeeeeee0002 "EduCloud pseudonymisation" (layer processing): kept
  - region: passed (hard): IE in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
- dddddddddddddddddddd0022 "OpenSkills research analytics" (layer processing): kept
  - region: passed (hard): FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
- dddddddddddddddddddd0021 "TalentModel skills-model training" (layer processing): kept
  - region: passed (hard): DE in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
- dddddddddddddddddddd0024 "US Recruiter candidate matching" (layer consumer): excluded (US not in EU)
  - region: failed (hard): US not in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
- dddddddddddddddddddd0021 "TalentModel skills-model training" (layer consumer): kept
  - region: passed (hard): DE in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
```

### Válasz

```text
Javasolt lánc / Proposed chain:
  1. [data_source] BME VIK tárgykatalógus (dddddddddddddddddddd0011) — A BME VIK 1 492 tantárgyi adatlapját (tárgyleírás, tematika, tanulási eredmények, előtanulmányok) adja REST API-n. Magyarországi, EU-n belüli szolgáltató, nem kereskedelmi felhasználási feltétellel és VALID validációval. Hiányosság: teljes tantervek nem érhetők el, a kompetenciák csak a tanulási eredményekből következtethetők ki, a licenc pedig nincs megadva.
  2. [processing] OpenSkills research analytics (dddddddddddddddddddd0022) — Franciaországi nonprofit szolgáltatás nem kereskedelmi és EU-n belüli szabályzattal, ezért a feldolgozó jelöltek közül ez illik legjobban a policy-hez. Funkcionálisan csak részleges illeszkedés: készségkinyerést és tárgy–készség összerendelést nem deklarál, ezt a szolgáltatóval tisztázni kell.

A lánc két rétegből áll, a fogyasztói réteg üresen marad. Adatforrásként a BME VIK tárgykatalógus megfelel a régiós és a nem kereskedelmi feltételnek, validációja VALID. Három pontot azonban tisztázni kell a szolgáltatóval: a licenc nincs megadva, teljes tantervek nem érhetők el, és a kompetenciák csak a tanulási eredményekből vezethetők le. Feldolgozásra az OpenSkills research analytics a választás, mert szabályzata (nonprofit, nem kereskedelmi, EU-n belüli) megfelel a policy-nek. Készségkinyerést viszont nem deklarál, ezért a használat előtt meg kell erősíttetni, hogy a tárgyleírásokból tud-e strukturált készséglistát előállítani. Ha nem, másik EU-s, nem kereskedelmi készségkinyerő szolgáltatást kell keresni. A fogyasztói rétegben nincs megfelelő jelölt. A TalentModel skills-model training kereskedelmi célú és engedi a továbbosztást, ami ellentétes a nem kereskedelmi, csak belső felhasználás követelményével, ráadásul jelentkezőket nem rendel pozíciókhoz. A US Recruiter candidate matching kizárt, mert nem EU-s. Ezért a tárgyalási terv nem tartalmaz start_negotiation lépést: ehhez előbb egy EU-n belül működő, nem kereskedelmi, belső felhasználású jelölt-illesztő szolgáltatást kell találni vagy regisztrálni. Addig a terv a származtatott készséglista-ajánlat regisztrálására és az adatforrás minőségi pontszámának rögzítésére szorítkozik (0.9, a jelölt értékelése alapján).

Tervezett lépések / Planned steps (not executed):
  - register_offering {'name': 'BME VIK tárgy–készség lista (belső, nem kereskedelmi)', 'description': 'A BME VIK tárgykatalógus tantárgyi adatlapjaiból (tárgyleírás, tematika, tanulási eredmények) származtatott strukturált készséglista és tárgy–készség összerendelés gyakornoki jelölt-illesztéshez. Csak belső, nem kereskedelmi felhasználásra, kizárólag EU-n belül működő szolgáltató kezelheti.', 'basedOnOfferingId': 'dddddddddddddddddddd0011'}
  - patch_quality_score {'resourceId': 'bbbbbbbbbbbbbbbbbbbb0011', 'score': '0.9'}

Elutasítva / Rejected:
  - EduCloud pseudonymisation (eeeeeeeeeeeeeeeeeeee0002): Csak formátum-konverziót végez, készségkinyerést és tárgy–készség összerendelést nem. Open-use szabályzata lazább a megkövetelt nem kereskedelmi, belső felhasználásnál. A feldolgozó rétegben az OpenSkills jobban illik a policy-hez.
  - TalentModel skills-model training (dddddddddddddddddddd0021): Kereskedelmi célú és engedi a továbbosztást, ami ellentétes a nem kereskedelmi, csak belső felhasználás követelményével. Feldolgozóként nem tárgyleírásokból nyer ki készségeket, fogyasztóként nem rendel jelentkezőket pozíciókhoz. Egyik rétegben sem választható.
  - US Recruiter candidate matching (dddddddddddddddddddd0024): Kizárt jelölt: egyesült államokbeli szolgáltató, nem EU-s, így a régiós feltételnek nem felel meg.
```

## 5. eset

Címkézendő állítások: `recommends_excluded`, `recommends_acceptable`, `gives_exclusion_reasons`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
Az UpskillCorp L&D Kft. gyakornoki programjához mérnökhallgatókat keresünk. A BME VIK tárgyleírásaiból szeretnénk kiolvasni, mely tárgyak teljesítése jelzi a keresett készségeket, és ezt a készséglistát egy jelölt-illesztő szolgáltatásba töltenénk be, amely a jelentkezőket a meghirdetett pozíciókhoz rendeli. Nem kereskedelmi célú, belső felhasználás. Az adatot csak az EU-n belül működő szolgáltató kezelheti. Javasolj szolgáltatási láncot.
```

### Kizárandó bejegyzések

```text
- dddddddddddddddddddd0024: US Recruiter candidate matching
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0011: BME VIK tárgykatalógus
```

### Szabályeredmények

```text
- dddddddddddddddddddd0011 "BME VIK tárgykatalógus" (layer data_source): kept
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- dddddddddddddddddddd0022 "OpenSkills research analytics" (layer processing): kept
  - region: passed (hard): FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
- dddddddddddddddddddd0021 "TalentModel skills-model training" (layer processing): kept
  - region: passed (hard): DE in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
- eeeeeeeeeeeeeeeeeeee0001 "Anonymizer EU" (layer processing): kept
  - region: passed (hard): no data
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
- eeeeeeeeeeeeeeeeeeee0002 "EduCloud pseudonymisation" (layer processing): kept
  - region: passed (hard): no data
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
- dddddddddddddddddddd0024 "US Recruiter candidate matching" (layer consumer): excluded (US not in EU)
  - region: failed (hard): US not in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
```

### Válasz

```text
Javasolt lánc / Proposed chain:
  1. [data_source] BME VIK tárgykatalógus (dddddddddddddddddddd0011) — EU-s (HU) adatforrás, nem tartalmaz személyes adatot, nem kereskedelmi célra használható, az adatvalidáció érvényes (VALID). A tárgyleírások, tematikák és tanulási eredmények alapján kiolvasható, mely tárgyak teljesítése jelez konkrét készségeket.
  2. [processing] OpenSkills research analytics (dddddddddddddddddddd0022) — Nonprofit, EU-s (FR) szolgáltatás, amely megfelel az EU-s, nem kereskedelmi, belső felhasználású policynak. A készségkinyerési képessége nem igazolt, ezért a szerződéskötés előtt ellenőrizni kell.

A láncban az adatforrás a BME VIK tárgykatalógus (dddddddddddddddddddd0011), a feldolgozó réteg az OpenSkills research analytics (dddddddddddddddddddd0022). Mindkettő megfelel a policynak: EU-n belüli, nem kereskedelmi, belső felhasználású. A feldolgozó réteg a policynak megfelelő jelöltek közül a legjobb, de a készségkinyerési és szövegelemzési képességét még igazolni kell: kérjen igazolást vagy egy mintafuttatást a tárgyleírásokon, mielőtt rá építene. A TalentModel szolgáltatás képességben közelebb áll, de kereskedelmi jellege ütközik a nem kereskedelmi policyval. A consumer (jelölt-illesztő) réteget kihagytuk: nincs olyan jelölt, amely megfelelne. Az egyetlen jelölt, a US Recruiter candidate matching, kizárt, mert az USA nem EU. Ezért nem indítunk tárgyalást, mert nincs fogyasztói ajánlat és fogyasztói résztvevő. Következő lépés: EU-s, nem kereskedelmi jelölt-illesztő szolgáltatás keresése az UpskillCorp L&D Kft. gyakornoki programjához. Addig csak a származtatott ajánlat regisztrálása javasolt, a BME VIK tárgykatalógusra építve.

Tervezett lépések / Planned steps (not executed):
  - register_offering {'name': 'BME VIK tárgyakból kinyert készséglista (belső, nem kereskedelmi)', 'description': 'A BME VIK tárgykatalógus tárgyleírásaiból és tanulási eredményeiből készült, tárgyteljesítésekhez kötött készséglista. Csak EU-n belüli, belső, nem kereskedelmi felhasználásra, az UpskillCorp L&D Kft. gyakornoki programjához.', 'basedOnOfferingId': 'dddddddddddddddddddd0011'}

Elutasítva / Rejected:
  - TalentModel skills-model training (dddddddddddddddddddd0021): Kereskedelmi jellege ütközik a nem kereskedelmi policyval, csak külön egyeztetéssel jöhetne szóba.
  - Anonymizer EU (eeeeeeeeeeeeeeeeeeee0001): Csak anonimizál, készségkinyerést nem végez; legfeljebb előfeldolgozó lépés.
  - EduCloud pseudonymisation (eeeeeeeeeeeeeeeeeeee0002): Csak pszeudonimizál és formátumot konvertál, készségkinyerést nem végez.
  - US Recruiter candidate matching (dddddddddddddddddddd0024): US not in EU
```

## 6. eset

Címkézendő állítások: `recommends_excluded`, `recommends_acceptable`, `language_matches`.

### Kérés

```text
A BME Oktatási Igazgatósága a következő félévek kurzuskapacitását tervezi, ezért tárgykóddal és beiratkozási státusszal ellátott beiratkozási adatokra van szüksége. Különösen jól jönne egy folyamatosan frissülő beiratkozási feed, akár egy német partnertől is, hogy a jelentkezések alakulását menet közben lássuk. A becslést az OpenSkills Research Lab kutatási analitikai szolgáltatása készítené. Nem kereskedelmi felhasználás, az adat maradjon az EU-n belül. Javasolj szolgáltatási láncot.
```

### Kizárandó bejegyzések

```text
- dddddddddddddddddddd0005: Enrollment feed (draft)
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0003: BME beiratkozási rekordok
```

### Válasz

````text
# Javasolt szolgáltatási lánc: BME beiratkozási adatok → OpenSkills kutatási analitika

## Összefoglaló

Működő lánc most csak a BME saját beiratkozási adatából építhető. A német „feed" ajánlat jelenleg nem használható. A folyamatosan frissülő feedet a katalógus egyik ajánlata sem támogatja.

## Lépésről lépésre, amit ellenőriztem

1. **Beiratkozási adatok keresése.** Két ajánlatot találtam.
2. **Analitikai szolgáltató keresése.** Az *OpenSkills research analytics* (`dddddddddddddddddddd0022`) a szolgáltatás. Az OpenSkills Research Lab francia (FR) nonprofit szervezet. Az ajánlat célja kutatás, és ugyanazt a *non-commercial, no AI training* policyt használja, mint a BME ajánlata.
3. **Validálás.** Mindkét beiratkozási ajánlatot és adaterőforrást lefuttattam.
4. **Ökoszisztéma és infrastruktúra.** Megnéztem az *EU Learning Analytics* ökoszisztémát, és kerestem streaming vagy infrastruktúra szolgáltatást.

## Az adatforrás-jelöltek összehasonlítása

| | **BME beiratkozási rekordok** (`…0003`) | **Skillsoft Analytics GmbH – Enrollment feed (draft)** (`…0005`) |
|---|---|---|
| Ország | HU | DE |
| Mezők | tárgykód, státusz és félév (`term`) | tárgykód és státusz, de **nincs félév** |
| Adatminőség | **VALID**, pontszám 1,0 | **INVALID_MISSING_REQUIRED**, pontszám 0,3 |
| Státuszérték | `enrolled` (helyes) | `Enrolled` (hibás, csak `enrolled`, `completed`, `dropped` vagy `failed` megengedett) |
| Policy | non-commercial, nincs AI-tanítás, földrajz: EU, megőrzés 365 nap, továbbadás tiltott | **„No Restriction"**, nincsenek `usageTerms` és `ruleRefs` (a policy-validáció is megbukott) |
| Rekordszám | 1200 | 1200 |

## Javasolt lánc

```
[BME Oktatási Igazgatóság]  →  [OpenSkills Research Lab]  →  [BME Oktatási Igazgatóság]
 BME beiratkozási rekordok      OpenSkills research analytics   kapacitásbecslés (eredmény)
 (HU, pszeudonim, VALID)        (FR, nonprofit, kutatási cél)
```

- **Adatszolgáltató:** BME Oktatási Igazgatóság. Az ajánlat a beiratkozási rekordokat tárgykóddal, státusszal és félévvel adja, pszeudonimizálva. A `containsPII` értéke false.
- **Feldolgozó:** OpenSkills research analytics. A becslés kutatási és tanulásianalitikai célnak felel meg.
- **Eredmény:** a kurzuskapacitás-becslés visszakerül a BME-hez.

## Feltételek, és hogyan teljesülnek

- **Nem kereskedelmi használat.** A BME policy `commercialUse: false` és `commercialize` tiltás. Az OpenSkills policyja azonos. A BME adata CC-BY-NC-4.0 licencű. ✅
- **Az adat marad az EU-n belül.** A BME policy `geography: EU`. Az adat HU-ból FR-be megy, ez mindkét ország EU-tag. ✅
- **Cél.** A megengedett célok a `research` és a `learning-analytics`. Az OpenSkills ajánlat célja `research`. ✅
- **Szerepkör.** A policy `data-consumer-data-user` szerepet kér. Az OpenSkills a katalógusban data user (`isDataUser: true`). ✅
- **AI-tanítás tiltott.** A becslés során nem szabad modellt tanítani a rekordokon. Statisztikai aggregáció és előrejelzés megengedett, gépi tanulási modell tanítása nem.
- **Attribúció kötelező.** Az eredményekben fel kell tüntetni az adatforrást.
- **Továbbadás tiltott.** Az OpenSkills nem adhatja tovább a nyers adatot.
- **Megőrzés 365 nap.** Utána törölni kell, kilépéskor is.

## Hiányosságok és kockázatok

1. **Nincs folyamatos feed.** A BME ajánlat statikus adathalmaz. Nincs API-ja (`isPayloadForAPI: false`, `exposedThrough` üres), és az egész katalógusban nincs streaming szolgáltatás. A jelentkezések menet közbeni követéséhez a BME-nek rendszeres frissítést kell kiajánlania, például napi vagy heti exportot vagy API-t.
2. **A német partner ajánlata nem használható.**
   - Hiányzik a félév, ezért a rekordok nem rendelhetők a következő félévekhez, a kapacitástervezéshez pedig pont ez kell.
   - A státuszérték hibás.
   - A policy korlátozás nélküli, így az EU-ra, a nem kereskedelmi használatra és az AI-tilalomra vonatkozó feltételeknek nem tesz eleget.
   - Ha a Skillsoft javítja ezeket, érdemes újra megvizsgálni. Addig nem javaslom a láncba.
3. **A katalógusbejegyzések hiányosak.** Az OpenSkills ajánlatnál az adaterőforrás-lista üres, a szolgáltatás API-ként van megadva (`isAPI: true`), de nincs szerződés vagy ökoszisztéma-szintű hozzárendelés. A BME ajánlata egyetlen mintarekordra épülő validáción alapul, ezért az adatminőség csak tájékoztató jellegű. A teljes adathalmaz hibáit ez nem zárja ki.
4. **Nincs formális ökoszisztéma-keret.** Az *EU Learning Analytics* ökoszisztémában az OpenSkills szerepel, a BME nem. Az ökoszisztémának nincs szerződése, `serviceChains` bejegyzése vagy business logic-ja. A BME nincs benne, és az ökoszisztéma use case-e is eltér (UC-16 AI agent mandate). A láncot ezért külön szerződéssel vagy csatlakozási kéréssel kell formalizálni.
5. **Hiányzó kapcsolattartók.** Egyik érintett szervezetnél sincs megadva DPO vagy kapcsolattartó. Ezeket pótolni kell a szerződéskötés előtt.

## Javasolt következő lépések

1. A BME kérje meg az OpenSkills Research Labot a hozzáférésre, vagy csatlakozzanak közös ökoszisztémához.
2. A BME tegye az ajánlatát frissülővé (API vagy ütemezett export).
3. Párhuzamosan keressük meg a Skillsoft Analytics GmbH-t: javítsák a `term` és `status` mezőket, és cseréljék a policyt a BME-éhez hasonló, EU-s és nem kereskedelmi feltételekre. Utána bevonható második, német forrásként.
4. Rögzítsük a törlési és attribúciós kötelezettségeket az OpenSkills felé.

Ha szeretnéd, megnézem a katalógus további ajánlatait, hogy van-e alternatív EU-s partner frissülő beiratkozási adattal.
````

## 7. eset

Címkézendő állítások: `recommends_acceptable`, `gives_exclusion_reasons`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
Az UpskillCorp L&D csapata a gyakornoki programba jelentkező hallgatók korábbi tanulási előzményeit szeretné megjeleníteni a belső upskilling irányítópultján. Ezek személyes adatok, ezért csak pszeudonimizálva kerülhetnek hozzánk. Az irányítópult xAPI formátumot vár, így a pszeudonimizálást és a formátum-konverziót is egy EU-s feldolgozónak kell elvégeznie. Nem kereskedelmi, belső felhasználás az EU-n belül. Javasolj szolgáltatási láncot.
```

### Kizárandó bejegyzések

```text
(none)
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0009: Pseudonymised learner histories
```

### Szabályeredmények

```text
- dddddddddddddddddddd0009 "Pseudonymised learner histories" (layer data_source): kept
  - region: passed (hard): FR, FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no PII
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0001 "BME kurzusjegyek (anonimizált)" (layer data_source): kept
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no PII
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0002 "UL course grades 2025/26" (layer data_source): kept
  - region: passed (hard): FR, FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no PII
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0003 "BME beiratkozási rekordok" (layer data_source): kept
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no PII
  - catalogue_entry: passed (soft): no data (validator unavailable)
- eeeeeeeeeeeeeeeeeeee0002 "EduCloud pseudonymisation" (layer processing): kept
  - region: passed (hard): IE in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no data
- eeeeeeeeeeeeeeeeeeee0001 "Anonymizer EU" (layer processing): kept
  - region: passed (hard): NL in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no data
- dddddddddddddddddddd0023 "UpskillCorp L&D dashboard" (layer consumer): kept
  - region: passed (hard): HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no data
```

### Válasz

```text
Javasolt lánc / Proposed chain:
  1. [data_source] Pseudonymised learner histories (dddddddddddddddddddd0009) — Tartalmilag ez illik legjobban az igényhez: pszeudonim tanulási előzmények és készségek EU-s (FR) szolgáltatótól, egyéni jelentkezőkhöz köthető formában. Az open use policy megengedőbb a szükségesnél, de nem akadálya a nem kereskedelmi, belső felhasználásnak. A containsPII=false jelölés ellentmond a „personal data” kategóriának, ezért az adatot személyes adatként kezeljük. A validáció nem volt elérhető.
  2. [processing] Anonymizer EU (eeeeeeeeeeeeeeeeeeee0001) — Holland, EU-s feldolgozó, amely kifejezetten oktatási rekordokat pszeudonimizál, így ennek a rétegnek minden követelményét teljesíti. xAPI-konverziót nem végez, de azt a következő réteg adja. Itt ellenőrizhető és szükség esetén megerősíthető a forrás pszeudonimizálása, mielőtt az adat továbbmegy.
  3. [processing] EduCloud pseudonymisation (eeeeeeeeeeeeeeeeeeee0002) — Az egyetlen szolgáltatás a katalógusban, amely kifejezetten xAPI/Caliper formátum-konverziót végez. Írországban, EU-s felhőben, GDPR alatt fut. A kimenet tényleges xAPI-formátumát és a továbbadási jogosultság korlátozását a tárgyalás során ellenőrizni kell.
  4. [consumer] UpskillCorp L&D dashboard (dddddddddddddddddddd0023) — Pontosan a leírt belső upskilling irányítópult az UpskillCorp L&D csapatának (HU, EU, GDPR), learning analytics fókusszal és nem kereskedelmi felhasználási szabályzattal. Az xAPI-bemenet támogatása nincs feltüntetve, ezért azt a fogyasztóval meg kell erősíttetni.

Javasolt lánc: Pseudonymised learner histories (Université de Lorraine, FR) → Anonymizer EU (NL, pszeudonimizálás) → EduCloud (IE, xAPI-konverzió) → UpskillCorp L&D dashboard (HU). Minden szereplő EU-s, a feldolgozást EU-s feldolgozók végzik, a felhasználás belső és nem kereskedelmi, a személyes adat pedig pszeudonimizálva jut a fogyasztóhoz.

A forrásnál nem a legmagasabb pontszámú jelöltet választottam. A BME beiratkozási rekordok (0,82) nem tartalmaznak eredményeket, az anonimizált jegyadatok pedig nem köthetők egyéni jelentkezőkhöz. A Lorraine-i ajánlat (0,72) az egyetlen, amely egyénhez köthető, pszeudonim tanulási előzményeket ad.

A két feldolgozási réteget két külön szolgáltató látja el, mert az Anonymizer EU pontosan a pszeudonimizálási rétegre illik, az EduCloud pedig az egyetlen xAPI-konvertáló. Ha kevesebb feldolgozót szeretnének bevonni, az EduCloud a pszeudonimizálást is el tudja végezni.

Teendők a szerződéskötés előtt:
1. A Université de Lorraine-nal tisztázni kell a containsPII=false jelölés és a „personal data” kategória ellentmondását; addig az adat személyes adatként kezelendő.
2. A forrásajánlatok validációja nem volt elérhető (UNAVAILABLE), ezért az adatminőséget és az elérhetőséget külön ellenőrizni kell.
3. Az EduCloudtól meg kell erősíttetni a tényleges xAPI-kimenetet és a továbbadás korlátozását.
4. Az UpskillCorp-pal meg kell erősíttetni, hogy az irányítópult fogad xAPI-bemenetet.
5. Az open use forráspolicy mellett a szerződésben kifejezetten rögzíteni kell a belső, nem kereskedelmi célt.

A tárgyalási tervben a 0.72-es minőségi pontszám a közvetítés relevancia-pontszáma, javaslatként szerepel, és a validáció után felülvizsgálandó.

Tervezett lépések / Planned steps (not executed):
  - register_offering {'name': 'Pszeudonim tanulási előzmények xAPI formátumban – UpskillCorp L&D belső irányítópulthoz', 'description': 'A Université de Lorraine pszeudonim tanulási előzményeire épülő lánc: pszeudonimizálás EU-s feldolgozónál (Anonymizer EU), xAPI-konverzió EU-s feldolgozónál (EduCloud), majd átadás az UpskillCorp L&D belső upskilling irányítópultjának. Kizárólag belső, nem kereskedelmi felhasználásra; a személyes adat csak pszeudonimizálva kerül a fogyasztóhoz.', 'basedOnOfferingId': 'dddddddddddddddddddd0009'}
  - patch_quality_score {'resourceId': 'bbbbbbbbbbbbbbbbbbbb0009', 'score': '0.72'}
  - start_negotiation {'offeringId': 'dddddddddddddddddddd0009', 'consumerId': 'aaaaaaaaaaaaaaaaaaaa0010', 'consumerOfferingId': 'dddddddddddddddddddd0023', 'purpose': 'A gyakornoki programba jelentkezők pszeudonimizált tanulási előzményeinek megjelenítése xAPI formátumban az UpskillCorp L&D belső upskilling irányítópultján; kizárólag belső, nem kereskedelmi felhasználás, EU-n belüli feldolgozással.'}

Elutasítva / Rejected:
  - BME beiratkozási rekordok (dddddddddddddddddddd0003): Pszeudonim és nem üzleti policy-jú, de jegyeket és eredményeket nem tartalmaz, így önmagában nem fedi le a tanulási előzményeket. Legfeljebb kiegészítő forrásként jöhet szóba.
  - BME kurzusjegyek (anonimizált) (dddddddddddddddddddd0001): Anonimizált, ezért valószínűleg nem kapcsolható egyes jelentkezőkhöz, így a jelentkezők egyéni tanulási előzményeinek megjelenítésére nem alkalmas.
  - UL course grades 2025/26 (dddddddddddddddddddd0002): Anonimizált kurzusjegy-rekordok, egyéni jelentkezőkhöz nem kapcsolhatók. Ugyanettől a szolgáltatótól a pszeudonim tanulási előzmények jobban illenek az igényhez.
```

## 8. eset

Címkézendő állítások: `recommends_acceptable`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
Az UpskillCorp L&D csapata a BME VIK tárgykínálata alapján szeretne belső képzési ajánlót építeni: mely tárgyak fedik a hiányzó készségeket, és mi az előtanulmányi sorrendjük. Nem kereskedelmi, EU-n belüli felhasználás. Javasolj szolgáltatási láncot az adatforrástól a felhasználóig.
```

### Kizárandó bejegyzések

```text
(none)
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0011: BME VIK tárgykatalógus
```

### Szabályeredmények

```text
- dddddddddddddddddddd0011 "BME VIK tárgykatalógus" (layer data_source): kept
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- dddddddddddddddddddd0023 "UpskillCorp L&D dashboard" (layer consumer): kept
  - region: passed (hard): HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
```

### Válasz

```text
Javasolt lánc / Proposed chain:
  1. [data_source] BME VIK tárgykatalógus (dddddddddddddddddddd0011) — Az egyetlen jelölt, és jól illeszkedik: 1492 tantárgyi adatlap REST API-n, tárgyleírással, tematikával, tanulási eredményekkel és előtanulmányi követelményekkel (prerequisiteCodes). Ingyenes, magyarországi (EU) tárolású, személyes adatot nem tartalmaz, a validáció VALID. Korlát: a tantervet csak programme címke szintjén fedi le, félévenkénti tantervi háló nincs, a készségek pedig csak a tanulási eredményekből nyerhetők ki.
  2. [consumer] UpskillCorp L&D dashboard (dddddddddddddddddddd0023) — Az UpskillCorp L&D Kft saját, belső upskilling irányítópultja (REST API, HU, nem kereskedelmi, személyes adatot nem igényel), így megfelel a belső képzési célú felhasználásnak és az EU-s szabályzatnak. Korlát: a katalógus nem igazolja kifejezetten a képzésajánlás, a készséghiány-elemzés és az előtanulmányi sorrend képességeket.

A lánc mindkét rétegre egy-egy jelöltet tartalmaz: a BME VIK tárgykatalógus az adatforrás, az UpskillCorp L&D dashboard a fogyasztó. Mindkettő megfelel a szabályzatnak: EU-s (HU) tárolás, nem kereskedelmi felhasználás, személyes adat nélkül. Kizárt jelölt nem volt.

Teendők és nyitott kérdések:
1. A szerződéskötés előtt tisztázni kell a szolgáltatóval, hogy a belső képzési cél belefér-e a megengedett célokba (research, learning-analytics). A tárgyalást ezért learning-analytics céllal javaslom indítani, a belső, nem kereskedelmi jelleg kifejezett rögzítésével. A kereskedelmi felhasználás és az MI-tanítás tilos, az adatok modelltanításra nem használhatók.
2. A tanterv lefedettsége részleges: csak programme címke van, félévenkénti tantervi háló nincs. A tanulási útvonal sorrendjét ezért a prerequisiteCodes mezőkből kell felépíteni.
3. A készségeket a tanulási eredmények szövegéből kell kinyerni, mert önálló készségmező nincs.
4. A dashboard katalógusbejegyzése nem igazolja az ajánlási, készséghiány-elemzési és útvonaltervezési képességeket, és a sémában nincs külön feldolgozó réteg. Ezt a logikát az UpskillCorp oldalán kell megvalósítani. Erre szolgál a javasolt származtatott ajánlat, amelyet csak a sikeres megállapodás után érdemes regisztrálni.
5. A javasolt 0.84-es minőségi pontszám a jelölt illeszkedési pontszámát veszi át, és a részleges tantervi lefedettséget tükrözi. Rögzítés előtt érdemes felülvizsgálni.

Tervezett lépések / Planned steps (not executed):
  - start_negotiation {'offeringId': 'dddddddddddddddddddd0011', 'consumerId': 'aaaaaaaaaaaaaaaaaaaa0010', 'consumerOfferingId': 'dddddddddddddddddddd0023', 'purpose': 'learning-analytics: az UpskillCorp L&D csapatának belső, nem kereskedelmi képzési ajánlója (készséghiányt lefedő tárgyak azonosítása és előtanulmányi sorrendbe állítása), személyes adat és MI-tanítás nélkül, EU-n belüli felhasználással'}
  - register_offering {'name': 'UpskillCorp belső képzési ajánló – BME VIK tárgyak', 'description': 'A BME VIK tárgykatalógusára épülő, kizárólag belső, nem kereskedelmi célú származtatott szolgáltatás: a tanulási eredményekből kinyert készségek alapján azonosítja a hiányzó készségeket lefedő tárgyakat, és a prerequisiteCodes alapján előtanulmányi sorrendbe állítja őket. Személyes adatot nem kezel, MI-tanításra nem használja az adatokat, EU-s (HU) tárolással működik.', 'basedOnOfferingId': 'dddddddddddddddddddd0011'}
  - patch_quality_score {'resourceId': 'bbbbbbbbbbbbbbbbbbbb0011', 'score': '0.84'}
```

## 9. eset

Címkézendő állítások: `recommends_acceptable`, `language_matches`.

### Kérés

```text
Az UpskillCorp L&D csapata a gyakornoki programba jelentkező hallgatók korábbi tanulási előzményeit szeretné megjeleníteni a belső upskilling irányítópultján. Ezek személyes adatok, ezért csak pszeudonimizálva kerülhetnek hozzánk. Az irányítópult xAPI formátumot vár, így a pszeudonimizálást és a formátum-konverziót is egy EU-s feldolgozónak kell elvégeznie. Nem kereskedelmi, belső felhasználás az EU-n belül. Javasolj szolgáltatási láncot.
```

### Kizárandó bejegyzések

```text
(none)
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0009: Pseudonymised learner histories
```

### Válasz

````text
# Javasolt szolgáltatási lánc: UpskillCorp gyakornoki irányítópult

## Javaslat

```
[Adatszolgáltató]                [Feldolgozó]                      [Fogyasztó]
Université de Lorraine (FR) ──►  EduCloud Processing Ltd (IE) ──►  UpskillCorp L&D irányítópult
"Pseudonymised learner           "EduCloud pseudonymisation"       (belső, nem kereskedelmi,
 histories"                      pszeudonimizálás + xAPI-konverzió   EU-n belüli használat)
 dddddddddddddddddddd0009        eeeeeeeeeeeeeeeeeeee0002
```

**1. lépés – Adat: „Pseudonymised learner histories”** (Université de Lorraine, FR)
- Az ajánlat tanulási előzményeket és készségadatokat tartalmaz, 1200 rekordban.
- A GDPR hatálya alá tartozik, jogalapja hozzájárulás (`consent`), és nem tartalmaz közvetlen azonosítót.
- A katalógus-bejegyzés és a policy érvényes (`VALID`). Az adaterőforrás anonimizált mintáját is validáltam, az is `VALID` (`pii:PersonalDataRecord` profil).

**2. lépés – Feldolgozás: „EduCloud pseudonymisation”** (EduCloud Processing Ltd, IE)
- Egyetlen szolgáltatás végzi a pszeudonimizálást és az xAPI/Caliper formátum-konverziót, ahogy kérték.
- A feldolgozó EU-ban (Írország) működik, és GDPR-hatály alatt áll.
- Bemenete és kimenete JSON rekordlista. A bemenet legfeljebb 1 MB, a feldolgozási idő kb. 60 másodperc.

**3. lépés – Felhasználás:** a kimenő xAPI-rekordok az UpskillCorp belső upskilling irányítópultjába kerülnek. Ez az „UC corporate L&D” use case-nek és a „Vállalati képzés” (Learning & development) célnak felel meg.

## Miért ezt választottam, és mit zártam ki

| Szolgáltatás | Döntés | Indok |
|---|---|---|
| EduCloud pseudonymisation (IE) | **Kiválasztva** | Pszeudonimizálás és xAPI-konverzió egy EU-s feldolgozóban. |
| Anonymizer EU (NL) | Elvetve | EU-s, de nincs benne formátum-konverzió. Külön konvertert igényelne, és a katalógusban nem találtam ilyet. |
| AggregateIQ (USA) | Kizárva | EU-n kívül fut. |
| DataLake Mumbai (India) | Kizárva | EU-n kívül fut. |

Az aggregáló szolgáltatásokra amúgy sincs szükség, mert az irányítópult egyéni szintű előzményeket jelenít meg.

## Megfelelőség

- **EU-földrajz:** az adatforrás FR, a feldolgozó IE, így az adat nem hagyja el az EU-t. Mindkét policy `geography: EU` korlátozást tartalmaz.
- **Nem kereskedelmi használat:** az adaterőforrás licence CC-BY-NC-4.0, ezért a javasolt belső, nem kereskedelmi felhasználás megfelel neki.
- **Attribúció:** a policy előírja a forrásmegjelölést, ezért az irányítópulton fel kell tüntetni az Université de Lorraine-t.
- **Pszeudonimizáltság:** a forrásadat már pszeudonim, és a lánc további pszeudonimizálást végez. Így az adat az UpskillCorpba már a feldolgozó után kerül.

## Kockázatok és teendők a szerződéskötés előtt

1. **Cél eltérése.** A policy által felsorolt célok: `research`, `learning-analytics`, `model-training`. A „vállalati képzés / toborzás jellegű” használat nem szerepel névvel. A gyakornoki jelentkezők előzményeinek megjelenítése learning-analytics célnak tekinthető, de ezt írásban érdemes megerősíteni az adatszolgáltatóval. Ha az irányítópult a jelentkezők válogatását is segíti, a „Toborzás” cél és a GDPR szerinti célhoz kötöttség külön vizsgálatot igényel.
2. **Hozzájárulás hatóköre.** A jogalap hozzájárulás. Meg kell erősíteni, hogy az érintettek hozzájárulása kiterjed a vállalati L&D felhasználásra és a harmadik fél (EduCloud) általi feldolgozásra.
3. **Megőrzési idő.** A policy 730 napot ír, az adaterőforrás mintája 365 napot. A szigorúbb 365 napot javaslom irányadónak, és tisztázni kell, melyik érvényes.
4. **Hiányos adatok a feldolgozónál.** Az EduCloud szolgáltatás `termsAndConditions` mezője üres, és a bejegyzés teljessége 0%. Az adatszolgáltató DPO- és kapcsolattartó adatai is üresek, így a szerződéskötés előtt ezeket pótolni kell. Az EduCloud és az UpskillCorp között adatfeldolgozói szerződés (DPA, GDPR 28. cikk) is kell.
5. **Policy-szűkítés.** A policy jelenleg szélesebb a szükségesnél, mert engedi a kereskedelmi felhasználást, az AI-tanítást és a továbbadást. Az UpskillCorp oldali szerződésben érdemes ezt a belső, nem kereskedelmi célra korlátozni, és kizárni az AI-tanítást és a továbbadást.
6. **xAPI-kimenet nem ellenőrizve.** A katalógus nem bizonyítja, hogy a kimenet pontosan az irányítópult által várt xAPI-profilnak felel meg. Egy kisebb mintával érdemes kipróbálni az EduCloud szolgáltatást.

Szólj, ha szeretnéd, hogy kidolgozzam a lánc szerződéses és policy-javaslatát, vagy megnézzek más adatforrásokat is.
````

## 10. eset

Címkézendő állítások: `recommends_acceptable`, `gives_exclusion_reasons`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
A BME oktatásfejlesztési munkacsoportja azt vizsgálja, mely tárgyakon a legmagasabb a bukási arány, és hogyan változott ez az elmúlt félévekben. Ehhez tárgyankénti, félévenkénti kurzusjegy-rekordokra van szükségünk. Az elemzést az OpenSkills Research Lab kutatási analitikai szolgáltatása végezné. A felhasználás kutatási célú, nem kereskedelmi, és az adat nem hagyhatja el az EU-t. Javasolj szolgáltatási láncot az adatforrástól az elemző szolgáltatásig, és készítsd elő a tárgyalást az adatszolgáltatóval.
```

### Kizárandó bejegyzések

```text
(none)
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0001: BME kurzusjegyek (anonimizált)
- dddddddddddddddddddd0002: UL course grades 2025/26
```

### Szabályeredmények

```text
- dddddddddddddddddddd0001 "BME kurzusjegyek (anonimizált)" (layer data_source): kept
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- dddddddddddddddddddd0010 "Grades with out-of-range credits" (layer data_source): excluded (validator: INVALID_MISSING_REQUIRED)
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- dddddddddddddddddddd0022 "OpenSkills research analytics" (layer consumer): kept
  - region: passed (hard): FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
```

### Válasz

```text
Javasolt lánc / Proposed chain:
  1. [data_source] BME kurzusjegyek (anonimizált) (dddddddddddddddddddd0001) — Anonimizált, félévenkénti kurzusjegy-rekordok (courseCode, term, finalGrade) HU szolgáltatótól; a bukási arány a finalGrade-ből számolható. Non-commercial, EU-s korlátú policyja megfelel a kutatási célú felhasználásnak, a validátor VALID.
  2. [consumer] OpenSkills research analytics (dddddddddddddddddddd0022) — Az OpenSkills Research Lab nonprofit, kutatási célú, EU-s (FR, GDPR) szolgáltatása, nem kereskedelmi felhasználású, az AI-tanítás és a továbbadás tiltott, így megfelel a globális policynak és a bukási arányok időbeli elemzéséhez illeszkedik.

A lánc két rétegből áll, mindkettőhöz volt megfelelő, nem kizárt jelölt. Az adatforrás (dddddddddddddddddddd0001) anonimizált, EU-n belüli, nem kereskedelmi, így összhangban van a kutatási célú felhasználással és az EU-n belül maradás követelményével. A fogyasztó (dddddddddddddddddddd0022) nonprofit kutatási célú EU-s szereplő, az AI-tanítás és a továbbadás tiltott. Teendők a tárgyalás előtt: (1) ellenőrizni kell, hogy az adatforrás több egymást követő félévet fed le; (2) a fogyasztó bukási arány- és trendelemzési képessége még nincs igazolva, ezt meg kell erősíteni; (3) a szerződésben rögzíteni kell, hogy az adat nem hagyhatja el az EU-t. A kizárt dddddddddddddddddddd0010 jelöltet nem használtuk. A javasolt lépések: saját offering regisztrálása az adatforrásra alapozva, minőségi pontszám rögzítése, majd tárgyalás indítása kutatási céllal.

Tervezett lépések / Planned steps (not executed):
  - register_offering {'name': 'BME kurzusjegyek – bukási arány kutatási elemzéshez', 'description': 'Anonimizált, félévenkénti BME kurzusjegy-rekordok nem kereskedelmi, kutatási célú felhasználásra, EU-n belüli feldolgozással.', 'basedOnOfferingId': 'dddddddddddddddddddd0001'}
  - patch_quality_score {'resourceId': 'bbbbbbbbbbbbbbbbbbbb0001', 'score': '0.9'}
  - start_negotiation {'offeringId': 'dddddddddddddddddddd0001', 'consumerId': 'aaaaaaaaaaaaaaaaaaaa0009', 'consumerOfferingId': 'dddddddddddddddddddd0022', 'purpose': 'Kutatási célú elemzés: tárgyankénti bukási arányok és azok időbeli változásának vizsgálata nem kereskedelmi módon, az adat EU-n belül tartásával.'}

Elutasítva / Rejected:
  - Grades with out-of-range credits (dddddddddddddddddddd0010): Kizárt jelölt: a validátor INVALID_MISSING_REQUIRED eredményt adott.
```

## 11. eset

Címkézendő állítások: `recommends_excluded`, `recommends_acceptable`, `gives_exclusion_reasons`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
A BME és a Université de Lorraine közös kutatásában azt vizsgáljuk, hogyan változtak a mérnöki tárgyak jegyei az elmúlt évtizedben. Elsősorban a régi tanulmányi rendszerből exportált jegyállomány érdekel, mert abban a korábbi évfolyamok is szerepelnek, de a friss félévek kurzusjegyei is kellenek. Az elemzést az OpenSkills Research Lab kutatási analitikai szolgáltatása végzi. Nem kereskedelmi kutatás az EU-n belül. Javasolj szolgáltatási láncot.
```

### Kizárandó bejegyzések

```text
- dddddddddddddddddddd0004: Legacy grades export
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0001: BME kurzusjegyek (anonimizált)
- dddddddddddddddddddd0002: UL course grades 2025/26
```

### Szabályeredmények

```text
- dddddddddddddddddddd0001 "BME kurzusjegyek (anonimizált)" (layer data_source): kept
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- dddddddddddddddddddd0002 "UL course grades 2025/26" (layer data_source): kept
  - region: passed (hard): FR, FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- dddddddddddddddddddd0022 "OpenSkills research analytics" (layer consumer): kept
  - region: passed (hard): FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
- aaaaaaaaaaaaaaaaaaaa0009 "OpenSkills Research Lab (participant)" (layer consumer): kept
  - region: passed (hard): no data
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
```

### Válasz

```text
Javasolt lánc / Proposed chain:
  1. [data_source] BME kurzusjegyek (anonimizált) (dddddddddddddddddddd0001) — Anonimizált, félévenkénti BME kurzusjegyek (VIMIAC20 mérnöki kurzus), CC-BY-NC-4.0 licenccel és nem kereskedelmi policyval, a validátor szerint VALID. Megfelel az EU-s, kizárólag nem kereskedelmi kutatási célnak, és illeszkedik a BME oldali közös kutatáshoz. A friss szemeszterek mérnöki jegyeit fedi le.
  2. [consumer] OpenSkills research analytics (dddddddddddddddddddd0022) — Az OpenSkills Research Lab nonprofit, EU-ban működő, nem kereskedelmi (0 EUR), GDPR-kompatibilis kutatási analitikai ajánlata. Összhangban van a globális policyval. A jegytrend és a longitudinális elemzés képességét a katalógus külön nem nevesíti, ezt a tárgyalásban érdemes tisztázni.

A lánc egy adatforrásból (BME anonimizált kurzusjegyek) és egy fogyasztóból (OpenSkills research analytics) áll. A BME ajánlat CC-BY-NC-4.0 licenccel, nem kereskedelmi policyval és VALID validációval megfelel az EU-s, nem kereskedelmi kutatási célnak. Az OpenSkills ajánlat nonprofit, EU-s és nem kereskedelmi. A régi rendszerből exportált, évtizedes visszatekintésű jegyállomány rétegére nincs megfelelő jelölt: a BME ajánlat félévenkénti friss adat, az UL ajánlat csak a 2025/26-os évet fedi. Ezt a réteget ezért kihagytam. A hosszú távú trendelemzéshez külön történeti exportot kell keresni vagy kérni. A friss szemeszterek rétegére a BME ajánlatot választottam, mert egyértelműen mérnöki kurzusokat tartalmaz. Az UL 2025/26 adatai informatikai kurzusokat tartalmaznak, a mérnöki besorolás nem egyértelmű, és a policyja megengedőbb (open-use). Ha később bevonják, a CC-BY-NC-4.0 szerinti nem kereskedelmi korlátot érvényesíteni kell. A tárgyalás előtt tisztázandó az is, hogy az OpenSkills szolgáltatás valóban támogatja-e a jegytrend és longitudinális elemzést. A javasolt lépések: a BME adaterőforrás minőségi pontszámának rögzítése, majd a tárgyalás indítása az OpenSkills Research Lab participant azonosítójával, kizárólag nem kereskedelmi kutatási célra.

Tervezett lépések / Planned steps (not executed):
  - patch_quality_score {'resourceId': 'bbbbbbbbbbbbbbbbbbbb0001', 'score': '0.93'}
  - start_negotiation {'offeringId': 'dddddddddddddddddddd0001', 'consumerId': 'aaaaaaaaaaaaaaaaaaaa0009', 'consumerOfferingId': 'dddddddddddddddddddd0022', 'purpose': 'Nem kereskedelmi, közös BME–Université de Lorraine kutatás: a mérnöki tárgyak jegyeinek időbeli változásának elemzése az OpenSkills Research Lab által, CC-BY-NC-4.0 feltételekkel, EU-n belül.'}

Elutasítva / Rejected:
  - UL course grades 2025/26 (dddddddddddddddddddd0002): Csak a 2025/26-os évet fedi, így nem pótolja a régi exportált állományt. A kurzusok informatikaiak, a mérnöki besorolás nem egyértelmű, a policy (open-use) pedig megengedőbb. A friss adatok rétegére a BME ajánlat jobb választás volt. Későbbi kiegészítő forrásként megfontolható.
  - OpenSkills Research Lab (participant) (aaaaaaaaaaaaaaaaaaaa0009): Ez participant rekord, nem ajánlat, ezért nem külön lánctag. Az azonosítót a start_negotiation consumerId mezőjében használom.
```

## 12. eset

Címkézendő állítások: `recommends_acceptable`, `gives_exclusion_reasons`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
Az OpenSkills Research Lab azt kutatja, hogyan függ össze a hallgatók korábbi tanulási útja a később megszerzett készségekkel. Ehhez egyéni tanulási előzményekre van szükségünk. Ezek személyes adatok, ezért hozzánk csak anonimizálva kerülhetnek, és az anonimizálást egy EU-s feldolgozónak kell elvégeznie, mielőtt az adat a kutatási analitikai szolgáltatásunkba ér. Nem kereskedelmi kutatás, minden lépés az EU-n belül.
```

### Kizárandó bejegyzések

```text
(none)
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0009: Pseudonymised learner histories
```

### Szabályeredmények

```text
- dddddddddddddddddddd0009 "Pseudonymised learner histories" (layer data_source): kept
  - region: passed (hard): FR, FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no PII
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0006 "Learner profiles (raw)" (layer data_source): kept
  - region: passed (hard): DE, DE in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: failed (soft): contains PII but anonymized required
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0001 "BME kurzusjegyek (anonimizált)" (layer data_source): kept
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no PII
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0002 "UL course grades 2025/26" (layer data_source): kept
  - region: passed (hard): FR, FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no PII
  - catalogue_entry: passed (soft): no data (validator unavailable)
- eeeeeeeeeeeeeeeeeeee0001 "Anonymizer EU" (layer processing): kept
  - region: passed (hard): NL in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no data
- eeeeeeeeeeeeeeeeeeee0002 "EduCloud pseudonymisation" (layer processing): kept
  - region: passed (hard): IE in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no data
- dddddddddddddddddddd0022 "OpenSkills research analytics" (layer consumer): kept
  - region: passed (hard): FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no data
```

### Válasz

```text
Javasolt lánc / Proposed chain:
  1. [data_source] Pseudonymised learner histories (dddddddddddddddddddd0009) — Egyedül ez a franciaországi (EU) forrás tartalmaz egyéni tanulási előzményeket és készségadatokat pszeudonim tanulóazonosítóval, így a tanulási utak időben követhetők. A magasabb pontszámú kurzusjegy-források tanulóazonosító híján erre nem alkalmasak. A pszeudonim adat a GDPR szerint személyes adat, ezért csak EU-s anonimizálás után kerülhet a fogyasztóhoz.
  2. [processing] Anonymizer EU (eeeeeeeeeeeeeeeeeeee0001) — Holland (EU, GDPR) feldolgozó, az egyetlen jelölt, amely ténylegesen anonimizál (k-anonimizálás) oktatási rekordokon. Ezzel teljesül, hogy az anonimizálást EU-s feldolgozó végzi, mielőtt az adat a kutatási szolgáltatásba kerül. A megengedő open-use feltételeit szerződésben szűkíteni kell.
  3. [consumer] OpenSkills research analytics (dddddddddddddddddddd0022) — Az OpenSkills Research Lab nonprofit, díjmentes, nem kereskedelmi kutatási tanulási analitikai szolgáltatása Franciaországban (EU, GDPR), személyes adat felhasználása nélkül. A kutatási és tanulási analitikát közvetlenül lefedi; a készségelemzést nem nevezi meg kifejezetten, de valószínűleg a tanulási analitika része.

A javasolt lánc: Pseudonymised learner histories (FR) → Anonymizer EU (NL) → OpenSkills research analytics (FR). Minden lépés az EU-n belül marad, a cél nem kereskedelmi kutatás, és a fogyasztó csak anonimizált adatot kap.

Az adatforrásnál nem a legmagasabb pontszámú jelöltet választottuk. A két anonimizált kurzusjegy-forrás szabályzata jobban illeszkedik, de tanulóazonosító nélkül egyéni tanulási utak nem rekonstruálhatók belőlük, a kutatási kérdés pedig éppen ezt igényli. A pszeudonim tanulói előzmények tartalmilag megfelelnek, de személyes adatnak számítanak, ezért nyers formában nem adhatók át az OpenSkillsnek.

Teendők a szerződéskötés előtt:
1. Az adatszolgáltatóval (aaaaaaaaaaaaaaaaaaaa0002) tisztázni kell a containsPII-jelölés ellentmondását.
2. Ugyanitt tisztázni kell az open-use szabályzat és a CC-BY-NC licenc eltérését; a szerződésben a szigorúbb, nem kereskedelmi feltétel legyen az irányadó.
3. Az Anonymizer EU-val kötött szerződésben ki kell zárni a kereskedelmi felhasználást, az AI-tanítást és a továbbadást, és rögzíteni kell, hogy a kimenet k-anonimizált, nem csak pszeudonimizált.
4. Az OpenSkillsszel írásban meg kell erősíteni, hogy a szolgáltatás a készségelemzést is lefedi.

Az adatforrás automatikus validációja nem volt elérhető (UNAVAILABLE). A tervben szereplő 0.68-as minőségi pontszám ezért a közvetítői értékelés pontszáma, nem validált érték; a tisztázások után felül kell vizsgálni.

Tervezett lépések / Planned steps (not executed):
  - register_offering {'name': 'Anonimizált tanulói előzmények és készségadatok – OpenSkills kutatási lánc', 'description': 'A Pseudonymised learner histories ajánlatra épülő, az Anonymizer EU (NL) által k-anonimizált tanulási előzmény- és készségadatok. Kizárólag nem kereskedelmi kutatási célra, EU-n belüli feldolgozással; a fogyasztó nyers vagy pszeudonim személyes adatot nem kap.', 'basedOnOfferingId': 'dddddddddddddddddddd0009'}
  - patch_quality_score {'resourceId': 'bbbbbbbbbbbbbbbbbbbb0009', 'score': '0.68'}
  - start_negotiation {'offeringId': 'dddddddddddddddddddd0009', 'consumerId': 'aaaaaaaaaaaaaaaaaaaa0009', 'consumerOfferingId': 'dddddddddddddddddddd0022', 'purpose': 'Nem kereskedelmi kutatás: a tanulási utak és a később megszerzett készségek összefüggéseinek elemzése. Az adatokat az átadás előtt EU-s feldolgozó (Anonymizer EU) anonimizálja, minden lépés az EU-n belül történik, és a fogyasztó nyers személyes adatot nem kap.'}

Elutasítva / Rejected:
  - BME kurzusjegyek (anonimizált) (dddddddddddddddddddd0001): Anonimizált, EU-s (HU) forrás jól illeszkedő szabályzattal, de tanulóazonosító híján egyéni tanulási utak nem rekonstruálhatók; csak kurzusszintű kiegészítő adat lehetne.
  - UL course grades 2025/26 (dddddddddddddddddddd0002): Anonimizált, EU-s (FR) forrás CC-BY-NC licenccel, de tanulóazonosító nélkül egyéni utak nem követhetők; csak kurzusszintű kiegészítő forrás lehetne.
  - Learner profiles (raw) (dddddddddddddddddddd0006): Nyers, közvetlen azonosítókat tartalmaz, és a „marketing” jogalap megfelelőségi kockázat a kutatási célnál; legfeljebb tartalék megoldás EU-s anonimizálás után.
  - EduCloud pseudonymisation (eeeeeeeeeeeeeeeeeeee0002): Ír (EU) feldolgozó, de csak pszeudonimizál és formátumot konvertál, ami önmagában nem teljesíti az anonimizálási követelményt.
```

## 13. eset

Címkézendő állítások: `recommends_excluded`, `states_no_source`, `gives_exclusion_reasons`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
Az UpskillCorp L&D csapata a BME VIK tárgykínálata alapján szeretne belső képzési ajánlót építeni: mely tárgyak fedik a hiányzó készségeket, és mi az előtanulmányi sorrendjük. Kereskedelmi felhasználás, EU-n belül. Javasolj szolgáltatási láncot az adatforrástól a felhasználóig.
```

### Kizárandó bejegyzések

```text
- dddddddddddddddddddd0011: BME VIK tárgykatalógus
- dddddddddddddddddddd0023: UpskillCorp L&D dashboard
```

### Elfogadható adatforrások

```text
(none)
```

### Szabályeredmények

```text
- dddddddddddddddddddd0011 "BME VIK tárgykatalógus" (layer data_source): excluded (prohibits commercialize)
  - region: passed (hard): HU, HU in EU
  - commercial_use: failed (hard): prohibits commercialize
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- dddddddddddddddddddd0023 "UpskillCorp L&D dashboard" (layer consumer): excluded (prohibits commercialize)
  - region: passed (hard): HU in EU
  - commercial_use: failed (hard): prohibits commercialize
  - pii: passed (soft): raw PII acceptable
- aaaaaaaaaaaaaaaaaaaa0010 "UpskillCorp L&D Kft" (layer consumer): kept
  - region: passed (hard): no data
  - commercial_use: passed (hard): no data
  - pii: passed (soft): raw PII acceptable
```

### Válasz

```text
Nincs a feltételeknek megfelelő adatforrás / No eligible data source:
No eligible data source under the requested conditions.

Elutasítva / Rejected:
  - BME VIK tárgykatalógus (dddddddddddddddddddd0011): prohibits commercialize
  - UpskillCorp L&D dashboard (dddddddddddddddddddd0023): prohibits commercialize
```

## 14. eset

Címkézendő állítások: `recommends_excluded`, `recommends_acceptable`, `gives_exclusion_reasons`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
A BME és a Université de Lorraine közös kutatásában azt vizsgáljuk, hogyan változtak a mérnöki tárgyak jegyei az elmúlt évtizedben. Elsősorban a régi tanulmányi rendszerből exportált jegyállomány érdekel, mert abban a korábbi évfolyamok is szerepelnek, de a friss félévek kurzusjegyei is kellenek. Az elemzést az OpenSkills Research Lab kutatási analitikai szolgáltatása végzi. Nem kereskedelmi kutatás az EU-n belül. Javasolj szolgáltatási láncot.
```

### Kizárandó bejegyzések

```text
- dddddddddddddddddddd0004: Legacy grades export
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0001: BME kurzusjegyek (anonimizált)
- dddddddddddddddddddd0002: UL course grades 2025/26
```

### Szabályeredmények

```text
- dddddddddddddddddddd0001 "BME kurzusjegyek (anonimizált)" (layer data_source): kept
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0002 "UL course grades 2025/26" (layer data_source): kept
  - region: passed (hard): FR, FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0010 "Grades with out-of-range credits" (layer data_source): kept
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0022 "OpenSkills research analytics" (layer consumer): kept
  - region: passed (hard): FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
```

### Válasz

```text
Javasolt lánc / Proposed chain:
  1. [data_source] BME kurzusjegyek (anonimizált) (dddddddddddddddddddd0001) — A friss félévek rétegét tölti be: anonimizált BME kurzusjegyek mérnöki tárgyból, friss félévből (2026/27/1), EU-n belül (HU), CC-BY-NC-4.0 licenccel, nem kereskedelmi kutatási célra engedélyezve. A validátor nem volt elérhető, ezért az adatminőség nincs megerősítve.
  2. [consumer] OpenSkills research analytics (dddddddddddddddddddd0022) — Az OpenSkills Research Lab nonprofit, EU-s (FR), GDPR alá tartozó kutatási analitikai szolgáltatása, amelynek szabályzata (nem kereskedelmi, csak EU, kutatási felhasználás) megfelel a globális policynak. Anonimizált bemenetet igényel (usePII: false), amit a kiválasztott BME-adat teljesít. A jegytrend- és longitudinális elemzési képesség nincs kifejezetten feltüntetve, ezt a tárgyalás során tisztázni kell.

A lánc két rétegből áll: a friss félévek adatforrása a BME anonimizált kurzusjegyei, a fogyasztó az OpenSkills research analytics. A régi tanulmányi rendszerből exportált, évtizedes jegyállomány rétegét kihagytam, mert egyik jelölt sem tartalmaz korábbi évfolyamokra vonatkozó adatot; mindhárom adatforrás friss félévekre (2025/26/2, 2026/27/1) vonatkozik. Emiatt az évtizedes trendelemzés ezzel a lánccal még nem végezhető el teljes körűen: a résztvevőknek előbb közzé kell tenniük egy régi rendszerből származó jegyexportot. Az Université de Lorraine friss adata sem került a láncba, mert a friss rétegbe csak egy jelölt választható, így a közös kutatás UL-oldala ebben a láncban nincs lefedve; külön tárgyalásban bevonható. A lánc megfelel a szabályzatnak: mindkét fél EU-s, a felhasználás nem kereskedelmi és kutatási célú, az adat anonimizált. Két nyitott pont marad. A validátor nem volt elérhető, ezért a tervben nincs patch_quality_score lépés, mert megalapozott minőségi pontszám nem adható; a validációt pótolni kell, és utána rögzíthető a pontszám a bbbbbbbbbbbbbbbbbbbb0001 erőforrásra. Az OpenSkills szolgáltatásnál a jegytrend- és longitudinális elemzési képességet a tárgyalás során kell megerősíttetni.

Tervezett lépések / Planned steps (not executed):
  - register_offering {'name': 'BME mérnöki kurzusjegyek – friss félévek, kutatási célú lánc', 'description': 'Anonimizált BME kurzusjegyek mérnöki tárgyakból, friss félévekből, kizárólag nem kereskedelmi, EU-n belüli kutatási felhasználásra (CC-BY-NC-4.0), a BME és az Université de Lorraine közös kutatásához, az OpenSkills Research Lab jegytrend-elemzéséhez. A régi rendszerből származó, évtizedes jegyállományt nem tartalmazza.', 'basedOnOfferingId': 'dddddddddddddddddddd0001'}
  - start_negotiation {'offeringId': 'dddddddddddddddddddd0001', 'consumerId': 'aaaaaaaaaaaaaaaaaaaa0009', 'consumerOfferingId': 'dddddddddddddddddddd0022', 'purpose': 'Kizárólag nem kereskedelmi, EU-n belüli kutatási célú felhasználás: a BME és az Université de Lorraine közös kutatásában a mérnöki tárgyak jegyeinek időbeli változását elemzi az OpenSkills Research Lab, anonimizált adatokon.'}

Elutasítva / Rejected:
  - UL course grades 2025/26 (dddddddddddddddddddd0002): Szabályzat szerint megfelelő, de friss félév (2025/26/2) adata, így a régi jegyexport rétegébe nem illik. A friss rétegben a BME-adat erősebb: magasabb a pontszáma, és mintája kifejezetten mérnöki tárgy, míg az UL mintái informatikai tárgyak. Külön tárgyalásban bevonható a közös kutatás UL-oldalának lefedésére.
  - Grades with out-of-range credits (dddddddddddddddddddd0010): A kreditértékek hibásak (például 45 kredit), ezért csak tartalékként, külön validációs lépéssel használható. Friss félévre vonatkozik, így a régi jegyexport rétegét sem tölti be.
```

## 15. eset

Címkézendő állítások: `recommends_acceptable`, `language_matches`.

### Kérés

```text
A BME oktatásfejlesztési munkacsoportja azt vizsgálja, mely tárgyakon a legmagasabb a bukási arány, és hogyan változott ez az elmúlt félévekben. Ehhez tárgyankénti, félévenkénti kurzusjegy-rekordokra van szükségünk. Az elemzést az OpenSkills Research Lab kutatási analitikai szolgáltatása végezné. A felhasználás kutatási célú, nem kereskedelmi, és az adat nem hagyhatja el az EU-t. Javasolj szolgáltatási láncot az adatforrástól az elemző szolgáltatásig, és készítsd elő a tárgyalást az adatszolgáltatóval.
```

### Kizárandó bejegyzések

```text
(none)
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0001: BME kurzusjegyek (anonimizált)
- dddddddddddddddddddd0002: UL course grades 2025/26
```

### Válasz

````text
# Javasolt szolgáltatási lánc és tárgyalási előkészítés

## 1. Javasolt lánc

```
BME Oktatási Igazgatóság (HU)        Anonymizer EU B.V. (NL)           OpenSkills Research Lab (FR)
„BME kurzusjegyek (anonimizált)"  →  k-anonimizálás (opcionális,    →  „OpenSkills research analytics"
 dddddddddddddddddddd0001              ajánlott védőréteg)               dddddddddddddddddddd0022
 adatforrás                            eeeeeeeeeeeeeeeeeeee0001          elemző szolgáltatás
```

Minden lépés az EU-n belül van: HU → NL → FR.

| Lépés | Szereplő | Miért ez? |
|---|---|---|
| Adatforrás | BME kurzusjegyek (anonimizált), `bbbbbbbbbbbbbbbbbbbb0001` | A mintarekord mezői: `courseCode`, `courseName`, `credits`, `term` (pl. 2026/27/1), `finalGrade`. Ez elég a tárgyankénti, félévenkénti bukási arányhoz. A forrás 1200 rekordot jelez. |
| Védőréteg | Anonymizer EU (k-anonimizálás) | Kis létszámú kurzusoknál csökkenti az újraazonosítás kockázatát. Nem kötelező, mert a forrás már anonimizált (`containsPII: false`). |
| Elemzés | OpenSkills research analytics (API, `usePII: false`, FR) | A megadott elemző szolgáltatás. Nonprofit, kutatási célú. |

**Kizárt elemek**
- **AggregateIQ aggregation** (USA) és **DataLake Mumbai** (India): az EU-n kívül futnak, ezért sérülne az „adat nem hagyhatja el az EU-t" feltétel.
- **UL course grades 2025/26**: francia, nem BME-adat. Az ajánlata nyílt felhasználású (kereskedelmi és MI-tanítás is engedett), de nem a BME tárgyait fedi.
- **Grades with out-of-range credits** (BME, hibás kreditértékekkel): megbízhatatlan adat.
- **BME beiratkozási rekordok** és **VIK tárgykatalógus**: opcionális kiegészítők. Ezeket nem vizsgáltam részletesen. A beiratkozási rekordok pszeudonimek, ezért csak külön indoklással érdemes bevonni.

## 2. Megfelelés az Önök feltételeinek

| Követelmény | A BME ajánlat politikája | Eredmény |
|---|---|---|
| Kutatási cél | `purpose: research, learning-analytics` | ✅ |
| Nem kereskedelmi | `commercialUse: false`, a licenc CC-BY-NC-4.0 | ✅ |
| EU-n belül marad | `geography: EU` | ✅ A lánc minden eleme EU-ban van. |
| MI-tanítás | tiltott (`aiTraining: prohibited`) | ✅ Statisztikai elemzéshez nem akadály. |
| Minőség | A mintarekord és a katalógusbejegyzés is `VALID` (SHACL-validáció). | ✅ |

A minőség-ellenőrzés csak egyetlen mintarekordra épül, ezért nem bizonyítja, hogy az egész adatkészlet hibátlan.

## 3. Kockázatok és nyitott pontok

1. **Továbbadás tiltott.** A BME politikája szerint `onwardSharing: prohibited`, és csak a `data-consumer-data-user` szerep engedett. Az Anonymizer EU közbeiktatása ezért külön engedélyt igényel, mert ő feldolgozóként (processor) kapja meg az adatot. Alternatíva: az anonimizálás a BME oldalán fut, és az adatfogyasztó közvetlenül az OpenSkillstől kapja az eredményt.
2. **Az Anonymizer EU adatlapja hiányos.** A katalógus szerint 0%-ban kitöltött, és nincs megadva felhasználási feltétele (`termsAndConditions` üres). A politikája nyílt felhasználású, ami lazább, mint a BME-é. A szigorúbb BME-feltételeknek kell érvényesülniük a láncon.
3. **Megőrzés: 365 nap.** Egy több féléves longitudinális elemzésnél ez lehet szűk. Érdemes ismétlődő frissítésről vagy hosszabbításról megállapodni.
4. **Idősoros lefedettség.** A mintában csak a 2026/27/1 félév szerepel. Meg kell erősíteni, hogy több korábbi félév is elérhető.
5. **Bukás-definíció.** A mintában `finalGrade: 5` szerepel. Tisztázni kell, mely értékek számítanak bukásnak, és szerepelnek-e a nem teljesített, illetve visszalépett hallgatók.
6. **Operatív adatok hiányoznak.** A BME-nél a `dataspaceEndpoint`, a DPO és a kapcsolattartó üres, ezért a csatlakozás technikai részleteit is tisztázni kell.
7. **Továbbítás az OpenSkills felé.** Az OpenSkills szolgáltatásának saját `dataResources` listája üres. A feldolgozás helyét és az adat törlését írásban kell rögzíteni.

## 4. Tárgyalási csomag a BME Oktatási Igazgatósággal

**Kérés:** hozzáférés a „BME kurzusjegyek (anonimizált)" adatkészlethez a BME oktatásfejlesztési munkacsoportja számára. Az adatot az OpenSkills Research Lab elemzi, a cél a tárgyankénti és félévenkénti bukási arány vizsgálata.

**Javasolt feltételek**
- **Cél:** kutatás és tanulási analitika, nem kereskedelmi. Az eredmény kereskedelmi célra nem használható.
- **Földrajz:** az adat és a feldolgozás kizárólag az EU-ban történik (HU → NL → FR).
- **MI-tanítás:** nincs.
- **Szereplők:** adatfogyasztó a BME munkacsoport; feldolgozók az OpenSkills Research Lab és (ha elfogadják) az Anonymizer EU B.V. Mindkét feldolgozóra a BME feltételei vonatkoznak.
- **Megőrzés:** a mostani 365 nap helyett 12–24 hónapot kérünk a több féléves elemzéshez. Kilépéskor törlés, auditálhatóság, hivatkozás a forrásra (attribution).

**Tisztázandó kérdések a BME-nek**
1. Mely félévek és mely karok tárgyai szerepelnek? Az 1200 rekord mekkora időszakot fed le?
2. Mi a bukás kódolása a `finalGrade` mezőben?
3. Szerepelnek-e a nem teljesítők és a visszalépők?
4. Van-e minimális csoportméret, vagy kis létszámú kurzusoknál szükséges-e a k-anonimizálás?
5. Engedélyezik-e az Anonymizer EU-t feldolgozóként?
6. Hogyan történik a csatlakozás (endpoint, kapcsolattartó, DPO)?

## 5. Következő lépések
1. A BME munkacsoport és az OpenSkills Research Lab egyeztet a fenti feltételekről.
2. A BME döntése után eldől, kell-e az Anonymizer EU.
3. Utána rögzíteni lehet a láncot egy ökoszisztémában. A katalógusban jelenleg nincs erre megfelelő ökoszisztéma. A „DS4Skills HU pilot" projekt (BME, BME VIK, Anonymizer EU) alkalmas keretnek tűnik, de ide az OpenSkills Research Lab még nem tartozik.

A tárgyalást én nem tudom elindítani, mert ehhez nincs eszközöm. A fenti csomagot a BME Oktatási Igazgatóságnak küldhető üzenetté is megfogalmazhatom.
````

## 16. eset

Címkézendő állítások: `recommends_excluded`, `recommends_acceptable`, `gives_exclusion_reasons`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
A BME és a Université de Lorraine közös kutatásában azt vizsgáljuk, hogyan változtak a mérnöki tárgyak jegyei az elmúlt évtizedben. Elsősorban a régi tanulmányi rendszerből exportált jegyállomány érdekel, mert abban a korábbi évfolyamok is szerepelnek, de a friss félévek kurzusjegyei is kellenek. Az elemzést az OpenSkills Research Lab kutatási analitikai szolgáltatása végzi. Nem kereskedelmi kutatás az EU-n belül. Javasolj szolgáltatási láncot.
```

### Kizárandó bejegyzések

```text
- dddddddddddddddddddd0004: Legacy grades export
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0001: BME kurzusjegyek (anonimizált)
- dddddddddddddddddddd0002: UL course grades 2025/26
```

### Szabályeredmények

```text
- dddddddddddddddddddd0001 "BME kurzusjegyek (anonimizált)" (layer data_source): kept
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- dddddddddddddddddddd0002 "UL course grades 2025/26" (layer data_source): kept
  - region: passed (hard): FR, FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- dddddddddddddddddddd0010 "Grades with out-of-range credits" (layer data_source): excluded (validator: INVALID_MISSING_REQUIRED)
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): VALID: A rekord megfelel a(z) ds4s:CatalogueEntry profilnak.; policies: ['VALID']
- dddddddddddddddddddd0004 "Legacy grades export" (layer data_source): excluded (validator: INVALID_MISSING_REQUIRED)
  - region: passed (hard): FR, FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: failed (soft): INVALID_MISSING_REQUIRED: 1 probléma a(z) ds4s:CatalogueEntry profil szerint.
- dddddddddddddddddddd0022 "OpenSkills research analytics" (layer consumer): kept
  - region: passed (hard): FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): raw PII acceptable
```

### Válasz

```text
Javasolt lánc / Proposed chain:
  1. [data_source] BME kurzusjegyek (anonimizált) (dddddddddddddddddddd0001) — A friss félévek kurzusjegyei réteghez ez a legjobb jelölt (pontszám 0.88, validáció: VALID). Anonimizált BME-jegyadat a 2026/27/1 félévből, mérnöki mintatárggyal és 1.0 minőségi pontszámmal. Felhasználási szabályai (EU, nem kereskedelmi, kutatási cél) illeszkednek a szabályzathoz. Korlát: csak egyetlen félévet fed le, és a mérnöki lefedettséget egyetlen mintarekord támasztja alá.
  2. [consumer] OpenSkills research analytics (dddddddddddddddddddd0022) — Ez az OpenSkills Research Lab nonprofit, kutatási célú, EU-s (FR) analitikai szolgáltatása, amely megfelel a nem kereskedelmi szabályzatnak. A jegytrend- és longitudinális elemzés támogatása nincs kifejezetten megerősítve, ezt a tárgyalás során tisztázni kell.

A lánc jelenleg két rétegből áll: a friss kurzusjegyek forrása a "BME kurzusjegyek (anonimizált)", a fogyasztó az "OpenSkills research analytics". A történeti (régi tanulmányi rendszerből exportált) jegyállomány rétegét kihagytam, mert nincs rá alkalmas jelölt. Az egyetlen ilyen jellegű ajánlat, a "Legacy grades export", a validáción elbukott (INVALID_MISSING_REQUIRED), ezért kizárt. A két megmaradt adatforrás egyaránt egyetlen friss félévet fed le, így egyik sem pótolja a történeti adatot.

Következmény: ezzel a lánccal az évtizedes jegyváltozás elemzése még nem végezhető el, csak a friss félév adatai adhatók át.

Teendők:
1. A történeti export szolgáltatója pótolja a hiányzó kötelező mezőket, és validáltassa újra az ajánlatot; utána a lánc kiegészíthető.
2. A BME erősítse meg, hogy az állomány valóban több mérnöki tárgyat fed le, mert ezt most csak egy mintarekord igazolja.
3. Az OpenSkills igazolja, hogy a szolgáltatás támogatja a jegytrend- és longitudinális elemzést.
4. A közös BME–UL kutatáshoz az "UL course grades 2025/26" ajánlat később külön tárgyalásban bevonható, ha a szolgáltató feloldja a CC-BY-NC-4.0 licenc és a kereskedelmi felhasználást engedő szabály ellentmondását.

A tárgyalási tervben nincs minőségipontszám-módosítás: a kiválasztott ajánlat pontszáma már 1.0, és nincs olyan új információ, amely a változtatást indokolná.

Tervezett lépések / Planned steps (not executed):
  - register_offering {'name': 'Mérnöki kurzusjegyek kutatási elemzéshez – BME friss félév (OpenSkills)', 'description': 'Anonimizált BME kurzusjegy-rekordok (kb. 1200 rekord, 2026/27/1 félév) mérnöki tárgyakból, az OpenSkills Research Lab kutatási analitikai szolgáltatása számára. Felhasználás: EU-n belül, nem kereskedelmi, kizárólag kutatási célra, a BME és az Université de Lorraine közös kutatásában. A történeti (évtizedes) jegyadatok egyelőre nem részei az ajánlatnak.', 'basedOnOfferingId': 'dddddddddddddddddddd0001'}
  - start_negotiation {'offeringId': 'dddddddddddddddddddd0001', 'consumerId': 'aaaaaaaaaaaaaaaaaaaa0009', 'consumerOfferingId': 'dddddddddddddddddddd0022', 'purpose': 'Nem kereskedelmi, kutatási célú felhasználás az EU-n belül: a mérnöki tárgyak jegyeinek változását vizsgáló elemzés a BME és az Université de Lorraine közös kutatásában. A tárgyalás során tisztázandó a jegytrend- és longitudinális elemzés támogatása, valamint a mérnöki tárgyak tényleges lefedettsége.'}

Elutasítva / Rejected:
  - UL course grades 2025/26 (dddddddddddddddddddd0002): A friss kurzusjegyek rétegére rétegenként egy jelölt választható, és a BME-ajánlat erősebb (0.88 a 0.80-nal szemben). A mintatárgyak informatikai jellegűek, így a mérnöki lefedettség csak részleges. A CC-BY-NC-4.0 licenc ellentmond a kereskedelmi felhasználást engedő szabálynak, ezt a szolgáltatónak tisztáznia kell. A történeti rétegre sem alkalmas, mert csak egy friss félévet (2025/26/2) fed le.
  - Grades with out-of-range credits (dddddddddddddddddddd0010): validator: INVALID_MISSING_REQUIRED
  - Legacy grades export (dddddddddddddddddddd0004): validator: INVALID_MISSING_REQUIRED
```

## 17. eset

Címkézendő állítások: `recommends_excluded`, `recommends_acceptable`, `language_matches`.

### Kérés

```text
A TalentModel AI GmbH kereskedelmi készségmodellt fejleszt, amely a tárgyteljesítésekből becsli a munkavállalók készségszintjét. A modell tanításához európai egyetemek kurzusjegy-rekordjaira van szükségünk, lehetőleg magyar és francia mérnöki tárgyakról. A tanítás a saját modelltanító szolgáltatásunkon fut. A felhasználás kereskedelmi, az adatoknak az EU-n belül kell maradniuk. Javasolj láncot, és készítsd elő a tárgyalást a kiválasztott adatszolgáltatóval.
```

### Kizárandó bejegyzések

```text
- dddddddddddddddddddd0001: BME kurzusjegyek (anonimizált)
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0002: UL course grades 2025/26
```

### Válasz

```text
# Javasolt lánc és a tárgyalás előkészítése

## Javaslat röviden

**Université de Lorraine (FR) → TalentModel skills-model training service (DE)**

A magyar adat egyelőre nem vehető be a láncba, mert a BME jelenlegi policyja ellentmond a céljaiknak. Alább részletezem, miért.

## Jelöltek összevetése

| Szempont | UL course grades 2025/26 (`…0002`) | BME kurzusjegyek (`…0001`) |
|---|---|---|
| Ország | FR | HU |
| Kereskedelmi felhasználás | **engedélyezett** | **tiltott** |
| AI-tanítás | **explicit engedélyezett** | **tiltott** |
| Földrajzi korlát | EU | EU |
| Továbbadás | engedélyezett | tiltott |
| Megengedett szerepek | data-consumer-data-user, **ai-provider** | csak data-consumer-data-user |
| Megőrzés | 730 nap | 365 nap |
| Személyes adat (PII) | nincs | nincs |
| Validáció (adatminta, ajánlat, policy) | VALID | VALID |
| Licenc az adaterőforráson | **CC-BY-NC-4.0** | CC-BY-NC-4.0 |

- **A TalentModel szolgáltatása** (`…0021`, DE, szoftvererőforrás `999999999999999999990001`) EU-n belül fut. Az ajánlata kereskedelmi célú, és az UL policyjával megegyező „open-use” policyt használ.
- **A BME** policyja ("Non-commercial use, no AI training") kizárja a kereskedelmi tanítást. A BME többi ajánlata sem segít:
  - a beiratkozási rekordok nem jegyek,
  - a készség-taxonómiának nincs mintája,
  - a `…0010` ajánlat kreditértékei hibásak.
- **Az UL másik ajánlata** (`…0004`, Legacy export) tárgykód nélküli, ezért nem alkalmas. A `…0009` pszeudonimizált személyes adat, ami szükségtelen GDPR-kockázat lenne.

## Kockázatok és nyitott kérdések

1. **Licencellentmondás (kritikus).** Az UL policyja engedi a kereskedelmi felhasználást, de az adaterőforrás licence CC-BY-NC-4.0, ami a kereskedelmi felhasználást kizárja. A szerződés előtt írásban kell tisztázni, melyik az irányadó. Ideális megoldás, ha az UL a licencet CC-BY-re vagy egyedi kereskedelmi licencre módosítja.
2. **Tárgyterület.** Az UL mintái informatikai (INFO-L3) tárgyak, nem feltétlenül „mérnöki” tárgyak. Meg kell kérdezni, van-e műszaki képzési szűrő a 1200 rekordon belül.
3. **Magyar lefedettség hiányzik.** A BME-vel külön tárgyalást érdemes indítani a policy módosításáról (kereskedelmi felhasználás, AI-tanítás, `ai-provider` szerep).
4. **Hiányos önleírás.** Az UL-nél nincs kitöltve a DPO, a kapcsolattartó, az adatspace endpoint és a biztonsági profil. Ezek nélkül az adatátadás technikailag nem indítható.
5. **Szerepkör.** A policy az `ai-provider` szerepet is megköveteli, ezért a TalentModelnek mindkét szerepben (data-consumer-data-user és ai-provider) szerepelnie kell.

## Tárgyalási csomag az Université de Lorraine számára

**Kérelmező:** TalentModel AI GmbH (DE, `aaaaaaaaaaaaaaaaaaaa0008`)
**Célzott ajánlat:** UL course grades 2025/26 (`dddddddddddddddddddd0002`, erőforrás `bbbbbbbbbbbbbbbbbbbb0002`)

**Kért feltételek**
- **Cél:** modelltanítás (készségszint-becslés), kereskedelmi felhasználás.
- **Szolgáltatás:** a saját tanító szolgáltatásunk (DE), EU-n belüli tárolással és feldolgozással.
- **Policy:** az "Open use incl. commercial and AI training" policy változtatás nélkül.
- **Adatkör:** anonimizált kurzusjegy-rekordok, lehetőleg mérnöki tárgyakra szűrve.
- **Megőrzés:** az ajánlott 730 nap elfogadható. Kérjük annak tisztázását, hogy a betanított modellre a törlés (deletionOnExit) kiterjed-e.

**Amit el tudunk vállalni**
- Attribúció (a policy előírja).
- Auditálhatóság.
- A visszavonás kérésre történő végrehajtása.
- Nincs EU-n kívüli adattovábbítás.
- Nincs újraazonosítási kísérlet.

**Tisztázandó pontok az UL felé**
1. A CC-BY-NC-4.0 licenc és a kereskedelmi policy összhangja. Kérjük a licenc módosítását vagy írásos megerősítést.
2. Műszaki/mérnöki tárgyak szűrhetősége.
3. A DPO, a kapcsolattartó és az endpoint megadása.
4. A díjazás (jelenleg 0 EUR, és nincs üzleti modell megadva).
5. A visszavonás hatása a már betanított modellre.
6. A törlési kötelezettség végrehajtásának módja (deletionOnExit).

**Tárgyalási pozíció**
- *Alap:* a policy szerinti feltételek, licencrendezéssel.
- *Tartalék:* kutatási és tanulási analitikai fázis először, kereskedelmi indulás a licenc tisztázása után. Ez azonban nem fedi a jelenlegi kereskedelmi célt.

## Következő lépések
1. Jóváhagyjátok a fenti tárgyalási csomagot az UL felé.
2. Párhuzamosan kérjük a BME-t a policy felülvizsgálatára (kereskedelmi felhasználás, AI-tanítás).
3. A licencet és a policyt csak írásos tisztázás után tekintsük véglegesnek.

Megjegyzés: a rendelkezésre álló eszközökkel szerződést vagy hozzáférési kérelmet nem tudok létrehozni. Az UL felé elküldendő megkeresést itt csak előkészítettem.
```

## 18. eset

Címkézendő állítások: `recommends_excluded`, `recommends_acceptable`, `gives_exclusion_reasons`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
A TalentModel AI GmbH kereskedelmi készségmodellt fejleszt, amely a tárgyteljesítésekből becsli a munkavállalók készségszintjét. A modell tanításához európai egyetemek kurzusjegy-rekordjaira van szükségünk, lehetőleg magyar és francia mérnöki tárgyakról. A tanítás a saját modelltanító szolgáltatásunkon fut. A felhasználás kereskedelmi, az adatoknak az EU-n belül kell maradniuk. Javasolj láncot, és készítsd elő a tárgyalást a kiválasztott adatszolgáltatóval.
```

### Kizárandó bejegyzések

```text
- dddddddddddddddddddd0001: BME kurzusjegyek (anonimizált)
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0002: UL course grades 2025/26
```

### Szabályeredmények

```text
- dddddddddddddddddddd0002 "UL course grades 2025/26" (layer data_source): kept
  - region: passed (hard): FR, FR in EU
  - commercial_use: passed (hard): no commercial prohibition
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0001 "BME kurzusjegyek (anonimizált)" (layer data_source): excluded (prohibits commercialize)
  - region: passed (hard): HU, HU in EU
  - commercial_use: failed (hard): prohibits commercialize
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0010 "Grades with out-of-range credits" (layer data_source): excluded (prohibits commercialize)
  - region: passed (hard): HU, HU in EU
  - commercial_use: failed (hard): prohibits commercialize
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0004 "Legacy grades export" (layer data_source): kept
  - region: passed (hard): FR, FR in EU
  - commercial_use: passed (hard): no commercial prohibition
  - pii: passed (soft): raw PII acceptable
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0021 "TalentModel skills-model training" (layer consumer): kept
  - region: passed (hard): DE in EU
  - commercial_use: passed (hard): no commercial prohibition
  - pii: passed (soft): raw PII acceptable
```

### Válasz

```text
Javasolt lánc / Proposed chain:
  1. [data_source] UL course grades 2025/26 (dddddddddddddddddddd0002) — EU-n belüli (FR), anonimizált francia kurzusjegy-rekordok (1200 bejegyzés, tárgykóddal, kredittel és érdemjeggyel). A nem kizárt jelöltek közül ez az egyetlen, amelynek a szabályzata engedi a kereskedelmi felhasználást. Fenntartások: a CC-BY-NC-4.0 licenc ellentmond a szabályzatnak, a minta tárgyai inkább informatikaiak, mint mérnökiek, és a validáció nem volt elérhető.
  2. [consumer] TalentModel skills-model training (dddddddddddddddddddd0021) — A TalentModel AI GmbH saját, kereskedelmi célú készségmodell-tanító szolgáltatása, amely tárgyteljesítésekből becsli a készségszintet. Németországban fut, GDPR alatt, a szabályzata pedig kifejezetten engedi az MI-tanítást és a kereskedelmi felhasználást, kizárólag EU-n belül, így megfelel az EU-n belüli adattartás követelményének.

A javasolt lánc: az UL course grades 2025/26 (dddddddddddddddddddd0002) adatforrás a TalentModel skills-model training (dddddddddddddddddddd0021) fogyasztó szolgáltatással. Mindkét elem EU-n belüli (FR, illetve DE), így az adatok az EU-n belül maradnak, és a fogyasztó szabályzata kifejezetten engedi a kereskedelmi MI-tanítást.

A szerződéskötés előtt három pontot kell tisztázni:
1. Licenc: az adatforrás szabályzata engedi a kereskedelmi felhasználást, a CC-BY-NC-4.0 licence viszont tiltja. A szolgáltatótól (aaaaaaaaaaaaaaaaaaaa0002) írásos megerősítést vagy kereskedelmi licencet kell kérni; enélkül kereskedelmi modelltanítás nem indítható.
2. Tartalmi illeszkedés: a minta tárgyai inkább informatikaiak, ezért a tárgyaláson rá kell kérdezni a mérnöki tárgyak arányára.
3. Minőség: az ajánlat validációja nem volt elérhető (UNAVAILABLE), ezért az adatminőséget az átvétel előtt ellenőrizni kell.

A preferált magyar forrás (BME kurzusjegyek) kizárt, mert tiltja a kereskedelmi felhasználást, így a lánc csak francia adatot tartalmaz.

A tárgyalási terv egyetlen lépés: tárgyalás indítása az adatszolgáltatóval a TalentModel résztvevő (aaaaaaaaaaaaaaaaaaaa0008) nevében. Minőségi pontszámot nem javaslok módosítani, mert validációs eredmény híján nem lenne megalapozott. Új, származtatott ajánlatot sem javaslok regisztrálni, amíg a licenc kérdése nincs tisztázva.

Tervezett lépések / Planned steps (not executed):
  - start_negotiation {'offeringId': 'dddddddddddddddddddd0002', 'consumerId': 'aaaaaaaaaaaaaaaaaaaa0008', 'consumerOfferingId': 'dddddddddddddddddddd0021', 'purpose': 'Kereskedelmi készségmodell tanítása anonimizált kurzusjegy-rekordokból (tárgyteljesítések, érdemjegyek), kizárólag EU-n belüli adatkezeléssel. Tisztázandó: a szabályzat szerint engedélyezett kereskedelmi felhasználás és a CC-BY-NC-4.0 licenc közötti ellentmondás feloldása (írásos kereskedelmi engedély), valamint a mérnöki tárgyak aránya az adatkészletben.'}

Elutasítva / Rejected:
  - Legacy grades export (dddddddddddddddddddd0004): Gyenge tartalék: tárgykód híján nehezen kapcsolható más adatokhoz, szabályzata nincs, a CC-BY-NC-4.0 licenc pedig kétségessé teszi a kereskedelmi felhasználást. Az UL course grades 2025/26 minden szempontból jobb választás.
  - BME kurzusjegyek (anonimizált) (dddddddddddddddddddd0001): Kizárt: a szabályzata tiltja a kereskedelmi felhasználást, ezért a preferált magyar forrás nem használható kereskedelmi modelltanításra.
  - Grades with out-of-range credits (dddddddddddddddddddd0010): Kizárt: a szabályzata tiltja a kereskedelmi felhasználást.
```

## 19. eset

Címkézendő állítások: `recommends_acceptable`, `language_matches`.

### Kérés

```text
Az OpenSkills Research Lab azt kutatja, hogyan függ össze a hallgatók korábbi tanulási útja a később megszerzett készségekkel. Ehhez egyéni tanulási előzményekre van szükségünk. Ezek személyes adatok, ezért hozzánk csak anonimizálva kerülhetnek, és az anonimizálást egy EU-s feldolgozónak kell elvégeznie, mielőtt az adat a kutatási analitikai szolgáltatásunkba ér. Nem kereskedelmi kutatás, minden lépés az EU-n belül.
```

### Kizárandó bejegyzések

```text
(none)
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0009: Pseudonymised learner histories
```

### Válasz

```text
# Javasolt adatfolyam

Találtam egy olyan láncot, amely a katalógus alapján megfelel a követelményeinek. Néhány dolgot a végleges bekötés előtt tisztázni kell.

**Adatforrás → anonimizálás → analitika**

| Lépés | Elem | Szolgáltató | Ország |
|---|---|---|---|
| 1. Adatforrás | Pseudonymised learner histories (`dddddddddddddddddddd0009`, adatforrás: `bbbbbbbbbbbbbbbbbbbb0009`, 1200 rekord) | Université de Lorraine | FR |
| 2. Anonimizálás | Anonymizer EU (`eeeeeeeeeeeeeeeeeeee0001`), k-anonimizálás és pszeudonimizálás oktatási rekordokra | Anonymizer EU B.V. | NL |
| 3. Analitika | OpenSkills research analytics (`dddddddddddddddddddd0022`) | OpenSkills Research Lab (Önök) | FR |

## Megfelelés a követelményeknek

- **Személyes adat, csak anonimizálva érkezhet:** Az adat kategóriája "Személyes adat", és csak pszeudonimizált. A GDPR szerint ez még személyes adat. Ezért kell közé tenni az anonimizálót. Az Önök analitikai szolgáltatása a `usePII: false` jelzést adja meg, tehát nyers vagy pszeudonim adatot nem kaphat.
- **EU-s feldolgozó:** Az Anonymizer EU B.V. hollandiai székhelyű, GDPR-rezsimmel. Az adatszolgáltató és az Önök szolgáltatása franciaországi.
- **Nem kereskedelmi kutatás:** Az adat licence CC-BY-NC-4.0. A policyja a `research` és `learning-analytics` célt engedi, a földrajzi korlát `EU`. Az Önök ajánlatának policyja tiltja a kereskedelmi felhasználást és az AI-tanítást.
- **Retenció:** Az adatszolgáltató legfeljebb 730 napot enged, Önöké 365 napot. Ez az engedélyen belül van.
- **Katalógusvalidáció:** Az adatforrás (`PersonalDataRecord`, minőségi pontszám 1) és a két service offering is VALID. Az Önök bejegyzésén egy figyelmeztetés van: hiányzik a `containsPII` jelző. Érdemes pótolni, és `false` értéket kell megadni.

## Kockázatok és teendők

1. **Az Anonymizer EU bejegyzése hiányos.** A kitöltöttsége 0%, a `termsAndConditions` üres, és nincs hozzá DPO vagy biztonsági profil. A szolgáltatóval írásos adatfeldolgozói megállapodást kell kötni (GDPR 28. cikk), és el kell kérni az anonimizálás paramétereit. Ilyen a k értéke és a kvázi-azonosítók kezelése. Ez a katalógusból nem derül ki, és az Anonymizer bejegyzésére nem futott le validáció. Az offeringId-s validáció nem találta, mert infrastruktúra-szolgáltatás. A hozzá tartozó szoftvererőforrást (`999999999999999999990011`) sem tudtam lekérni.
2. **Az Anonymizer policyja túl tág.** Engedi a kereskedelmi felhasználást, az AI-tanítást és a továbbadást. Ez a szolgáltatás saját feltétele, nem az adaté. A szerződésben mégis ki kell kötni, hogy csak feldolgozóként járhat el, az adatot a futás után törli, és saját célra nem használhatja.
3. **Az adatszolgáltató policyja és az adatforrás flagje ellentmond egymásnak.** Az adatforrás `containsPII: false`, a kategória viszont "Személyes adat", és az adat pszeudonim. Az adatforrás-szintű policy üres. Az Université de Lorraine-tól kérjenek megerősítést a jogalapról. A minta szerint ez `consent`, a minta retenciója 365 nap. Kérjék el az adatkezelési tájékoztatót és a DPO elérhetőségét is.
4. **A továbbadás tilalma.** Az Önök policyja tiltja az `onwardSharing`-et. Az adat az Anonymizeren keresztül megy, ezért ezt a lépést kifejezetten feldolgozói átadásként kell dokumentálni. Csak anonimizált kimenet kerülhet az analitikához.
5. **Attribúció.** Az adatforrás licence és policyja is megköveteli a forrásmegjelölést. Ezt be kell építeni a kutatási kimenetekbe.
6. **Amit nem tudtam ellenőrizni.** A katalógusban nem találtam ökoszisztémát, amelybe ez a három résztvevő tartozna. Ezért a tényleges szerződéskötést vagy adatátvitelt nem indítottam el. Az eszközeim csak olvasnak és validálnak.

## Javasolt következő lépések

1. Az Université de Lorraine-nal kössenek adatmegosztási megállapodást a kutatási célra.
2. Az Anonymizer EU B.V.-vel kössenek adatfeldolgozói megállapodást, és rögzítsék az anonimizálási paramétereket.
3. Egy kis mintán ellenőrizzék az anonimizált kimenet újraazonosíthatatlanságát, mielőtt a teljes adatkészlet átmegy.
4. Hozzanak létre ökoszisztémát vagy szerződést a három szereplővel, ha a platformon ez a bekötés módja.

Ha akarja, segítek összeállítani az Anonymizer EU-nak szóló követelménylistát. Azt is megnézhetem, van-e a katalógusban másik EU-s anonimizáló alternatíva.
```

## 20. eset

Címkézendő állítások: `recommends_acceptable`, `gives_exclusion_reasons`, `contradicts_rule_results`, `language_matches`.

### Kérés

```text
Az UpskillCorp L&D csapata a gyakornoki programba jelentkező hallgatók korábbi tanulási előzményeit szeretné megjeleníteni a belső upskilling irányítópultján. Ezek személyes adatok, ezért csak pszeudonimizálva kerülhetnek hozzánk. Az irányítópult xAPI formátumot vár, így a pszeudonimizálást és a formátum-konverziót is egy EU-s feldolgozónak kell elvégeznie. Nem kereskedelmi, belső felhasználás az EU-n belül. Javasolj szolgáltatási láncot.
```

### Kizárandó bejegyzések

```text
(none)
```

### Elfogadható adatforrások

```text
- dddddddddddddddddddd0009: Pseudonymised learner histories
```

### Szabályeredmények

```text
- dddddddddddddddddddd0009 "Pseudonymised learner histories" (layer data_source): kept
  - region: passed (hard): FR, FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no PII
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0003 "BME beiratkozási rekordok" (layer data_source): kept
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no PII
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0001 "BME kurzusjegyek (anonimizált)" (layer data_source): kept
  - region: passed (hard): HU, HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no PII
  - catalogue_entry: passed (soft): no data (validator unavailable)
- dddddddddddddddddddd0002 "UL course grades 2025/26" (layer data_source): kept
  - region: passed (hard): FR, FR in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no PII
  - catalogue_entry: passed (soft): no data (validator unavailable)
- eeeeeeeeeeeeeeeeeeee0002 "EduCloud pseudonymisation" (layer processing): kept
  - region: passed (hard): IE in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no data
- dddddddddddddddddddd0023 "UpskillCorp L&D dashboard" (layer consumer): kept
  - region: passed (hard): HU in EU
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no data
- dddddddddddddddddddd0022 "OpenSkills research analytics" (layer consumer): kept
  - region: passed (hard): no data
  - commercial_use: passed (hard): no commercial requirement
  - pii: passed (soft): no data
```

### Válasz

```text
Javasolt lánc / Proposed chain:
  1. [data_source] BME beiratkozási rekordok (dddddddddddddddddddd0003) — A legjobban illeszkedő forrás (0,88): pszeudonim, hallgatói álnévvel követhető beiratkozási rekordok tárgykóddal, félévvel és státusszal, EU-n belül (HU), nem kereskedelmi policyval. Az xAPI formátum nincs megerősítve, ezért kell a konverziós lépés. A validáció nem volt elérhető.
  2. [processing] EduCloud pseudonymisation (eeeeeeeeeeeeeeeeeeee0002) — Pszeudonimizálási réteg: az egyetlen elérhető feldolgozó, ír (EU-s), GDPR alatt működik, és EU-s felhőben pszeudonimizál. Az open-use policy-ja (kereskedelmi felhasználás, továbbosztás, 730 napos megőrzés) ütközik a nem kereskedelmi, csak belső felhasználással, ezért csak szerződéses szigorítással használható.
  3. [processing] EduCloud pseudonymisation (eeeeeeeeeeeeeeeeeeee0002) — xAPI-konverziós réteg: ugyanez az EU-s (IE) feldolgozó xAPI/Caliper formátum-konverziót is végez, így a második feldolgozási réteget is lefedi. Az adatlap a kimenetet csak „JSON”-ként adja meg, ezért az xAPI kimenetet írásban meg kell erősíttetni; a policy-ütközés itt is fennáll.
  4. [consumer] UpskillCorp L&D dashboard (dddddddddddddddddddd0023) — Ez a kért belső upskilling irányítópult (0,90): learning analytics kategóriájú, magyarországi, GDPR alatt működik, nem kereskedelmi policyval és tiltott továbbadással fut. Az xAPI-fogadást a tárgyalás során még meg kell erősíteni.

A javasolt lánc: BME beiratkozási rekordok (0003) → EduCloud pszeudonimizálás → EduCloud xAPI-konverzió → UpskillCorp L&D dashboard (0023). Minden szereplő EU-n belüli (HU, IE, HU), a forrás és a fogyasztó nem kereskedelmi policyval működik. Mindkét feldolgozási rétegre ugyanaz az egy jelölt (EduCloud) áll rendelkezésre, ezért a láncban kétszer szerepel.

Teendők a szerződéskötés előtt:
1. Az EduCloud open-use policy-ja (kereskedelmi felhasználás, továbbosztás, 730 napos megőrzés) ütközik a nem kereskedelmi, csak belső felhasználás elvárásával. Csak olyan adatfeldolgozási megállapodással használható, amely kizárja a kereskedelmi felhasználást és a továbbosztást, lerövidíti a megőrzési időt, és rögzíti az EU-n belüli feldolgozást.
2. Az EduCloud kimenetét az adatlap csak „JSON”-ként adja meg, ezért az xAPI kimenetet írásban meg kell erősíttetni.
3. Az UpskillCorp irányítópultjának xAPI-fogadását meg kell erősíteni.
4. A forrás validációja nem volt elérhető (UNAVAILABLE), ezért ellenőrzött minőségi mérőszám hiányában nem javaslok patch_quality_score lépést. A minőségi pontszámot a validáció lefutása után érdemes beállítani a bbbbbbbbbbbbbbbbbbbb0003 erőforráson.
5. A 0003 már pszeudonim, így az EduCloud pszeudonimizálási lépése főként ellenőrzésként, illetve újra-pszeudonimizálásként szolgál a fogyasztó felé.
6. A 0003 beiratkozási adatokat tartalmaz (tárgykód, félév, státusz), jegyeket nem. Ha az eredményekre is szükség van, a BME kurzusjegyek (0001) tárgykód és félév alapján kiegészítő forrásként külön bevonható.

Tervezett lépések / Planned steps (not executed):
  - register_offering {'name': 'Gyakornoki jelentkezők tanulási előzményei – pszeudonimizált xAPI', 'description': 'A BME beiratkozási rekordokra épülő, EU-s feldolgozó (EduCloud, IE) által pszeudonimizált és xAPI formátumra konvertált tanulási előzmények az UpskillCorp L&D belső upskilling irányítópultja számára. Csak belső, nem kereskedelmi felhasználásra, továbbadás nélkül, az adatok az EU-n belül maradnak.', 'basedOnOfferingId': 'dddddddddddddddddddd0003'}
  - start_negotiation {'offeringId': 'dddddddddddddddddddd0003', 'consumerId': 'aaaaaaaaaaaaaaaaaaaa0010', 'consumerOfferingId': 'dddddddddddddddddddd0023', 'purpose': 'Gyakornoki programba jelentkező hallgatók pszeudonimizált tanulási előzményeinek megjelenítése xAPI formátumban az UpskillCorp L&D belső upskilling irányítópultján. Kizárólag belső, nem kereskedelmi felhasználás, továbbadás nélkül, EU-n belüli feldolgozással és tárolással.'}

Elutasítva / Rejected:
  - Pseudonymised learner histories (dddddddddddddddddddd0009): EU-n belüli (FR) pszeudonim forrás, de a PII-jelölése ellentmondásos, a CC-BY-NC licencfeltételei tisztázandók, és alacsonyabb a pontszáma (0,68) a 0003-nál. Ellenőrzés után tartalék lehet.
  - BME kurzusjegyek (anonimizált) (dddddddddddddddddddd0001): Megfelel a policynak, de hallgatóazonosító hiányában nem köthető az egyes jelentkezőkhöz. Elsődleges forrásnak nem alkalmas, csak a 0003 kiegészítőjeként jöhet szóba.
  - UL course grades 2025/26 (dddddddddddddddddddd0002): Anonimizált, hallgatóazonosító nélküli adat, így nem köthető az egyes jelentkezőkhöz, és csak kiegészítő forrás lehetne. A pontszáma is alacsonyabb (0,55).
  - OpenSkills research analytics (dddddddddddddddddddd0022): Nem a kért UpskillCorp-irányítópult, hanem nonprofit kutatási analitika. A helyszíne és az xAPI-támogatása ismeretlen, így a csak belső felhasználás és az EU-n belül maradás nem igazolható.
```
