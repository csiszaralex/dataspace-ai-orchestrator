# Demó: PDC-vezérelt adatcsere a jóváhagyás után

**Cél:** a weboldalon megmutatni, hogy a jóváhagyott javaslatból valódi szerződés és valódi, policy által
kapuzott adatcsere lesz két Prometheus-X PDC között, és hogy a sikeres úton kívül hol és ki mond nemet:
a közvetítő (nincs megfelelő adatforrás), az ember (nem írja alá), a szolgáltató PDC (a szerződés nem
engedi) és az ágens mandátuma (az írási korlát).
**Katalógus:** a helyi `catalog-stub`. Az élő VisionsTrust katalógust a demó nem érinti.
**Háttér:** mi valódi és mi szimulált: [`docs/pdc-adatcsere.md`](pdc-adatcsere.md) („Mi valódi és mi
szimulált”).

## 1. Indítás

A stack a `stub` és a `pdc` profillal indul: `make dev-pdc`, vagy PowerShellből a hat változóval. A
parancsok helye: [`infra/pdc/README.md`](../infra/pdc/README.md), „Indítás, füstteszt, leállítás”. Előtte
a `ptx-docker` sandbox álljon le, ha fut (azonos portok).

Ellenőrzés indulás után, PowerShellből:

```powershell
Invoke-RestMethod http://localhost:8200/health
Invoke-RestMethod http://localhost:8000/health
```

A weboldal: http://localhost:3001. A fejlécben: „orchestrator: elérhető”, „végrehajtás: engedélyezett”,
„mandátum: active”.

Ha van idő a demó előtt, a `python scripts/pdc_smoke.py full` modell nélkül végigviszi ugyanezt az utat
([`docs/pdc-adatcsere.md`](pdc-adatcsere.md), „Indítás”).

## 2. A kérés és a jóváhagyás

A kérés a tárgykatalógus referencia-forgatókönyvének 1. kérése
([`docs/tad-provider-forgatokonyv.md`](tad-provider-forgatokonyv.md)), bejelölt „végrehajtás engedélyezése”
mellett:

> Az UpskillCorp L&D csapata a BME VIK tárgykínálata alapján szeretne belső képzési ajánlót építeni: mely tárgyak fedik a hiányzó készségeket, és mi az előtanulmányi sorrendjük. Nem kereskedelmi, EU-n belüli felhasználás. Javasolj szolgáltatási láncot az adatforrástól a felhasználóig.

A bal oldalon a futás azonosítója látszik: `job <azonosító>`. Ez kell majd a 4. lépés parancsához.

A „Javasolt lánc” panel „Végrehajtás” részében pipáld ki a `start_negotiation` lépést, majd
„Jóváhagyott lépések végrehajtása”. Ha a lépés nem a BME VIK tárgykatalógusra (`dddddddddddddddddddd0011`)
szól, vagy hiányzik, a modell mást tervezett: a csere ezzel az ajánlattal mért.

A többi tervezett lépést is jóváhagyhatod. Ez csak annyit változtat, hogy a mandátum írási korlátja
(futásonként 6 írás) hamarabb telik be, lásd a 4. lépést.

## 3. A jóváhagyástól a cseréig

### 3.1 Szerződés aláírásra készen

Az idővonalon megjelenik az „5. Végrehajtás” kártya: a `start_negotiation` lépés `done`. Az eszközhívások
között a `get_negotiation {"negotiationId": "..."}` sor a tárgyalás azonosítóját is mutatja.

Alatta a „Szerződés” panel, `SignatureReady` jelvénnyel:
- Szolgáltató: BME VIK (BME VIK tárgykatalógus); Fogyasztó: UpskillCorp L&D Kft (UpskillCorp L&D dashboard).
- Érvényes: „… és … között” (a létrehozástól 30 nap, szimulált szolgáltatói feltétel).
- Lekérések: legfeljebb 2 (szimulált szolgáltatói feltétel).
- Engedett: `use`; Tiltott: `commercialize`, `trainAIModel`.
- „Szolgáltatói válasz: elfogadva (szimulált)”: a szolgáltató döntését a stub szimulálja.
- „Aláíró: …” a mandátum `humanApprover` értékével, és a figyelmeztetés: „Az ágens nem írhat alá: az
  aláírás emberi művelet, a mandátum a sign_contract műveletet tiltja.”
- Két gomb: „Szerződés aláírása” és „Nem írom alá” (a megtagadás: 5. lépés).

Mit érdemes elmondani: idáig a szerződés még nincs a szerződéskezelőben, csak a stub tárgyalási rekordja.

### 3.2 Aláírás

Gomb: „Szerződés aláírása”.

- Az idővonalon új kártya: „Aláírás (ember)”, `ok`. A kimenete: `actor: "human"`, az aláíró neve, a
  `negotiation_id` és a `status: "Signed"`. Maga az aláírás közvetlen HTTP-hívás a stubhoz, nem
  eszközhívás és nem modellhívás. A kártyán csak a szerződés újraolvasásának olvasó eszközei látszanak
  (`get_negotiation`, `get_participant`, `get_service_offering`).
- A „Szerződés” panel `Signed` jelvényt kap, és kiírja: „Szerződés: `http://contract-manager:8888/contracts/<id>`”.
  Ez a valódi szerződéskezelőben tárolt szerződés címe.

### 3.3 Adatcsere kérése

Gomb: „Adatcsere kérése”.

- Az idővonalon új kártya: „Adatcsere (PDC)”. Az eszközhívások: `validate_offering` (a mandátum formális
  ellenőrzése), `request_data_exchange`, `get_exchange_result`. Az orchestrator itt sem hív modellt. A
  `validate_offering` a validátoron fut, amelynek AI-rétege a demó beállításában ki van kapcsolva
  (`VALIDATOR_AI_ENABLED=false`); bekapcsolva a mandátum minden formális ellenőrzésénél modellnek küldené a mandátumot.
- Megjelenik az „Adatcsere” panel egy sorral: „átadva” jelvény, a rekordszám (a füstteszt mérésében 1492
  rekord), a méret, „PDC: IMPORT_SUCCESS”, az indok („… record(s) arrived in the consumer inbox”) és három
  mintasor (tárgykód · tárgynév).
- Ha a jelvény „folyamatban”: „Frissítés” gomb, amely újra lekérdezi az eredményt.

Mit érdemes elmondani: az adat a két PDC között ment, a közvetítő csak a darabszámot, a méretet és három
rekord kódját és nevét látja. A PDC `IMPORT_SUCCESS` állapota önmagában nem döntene: elutasított csere is
ilyen lesz.

## 4. Három kimenet ugyanazzal a gombbal

Az „Adatcsere kérése” gomb újabb megnyomásai, parancs nélkül:

| Kattintás | Jelvény | Ki döntött |
|---|---|---|
| 1. és 2. | „átadva” | a szolgáltató PDC kiadta az adatot |
| 3. | „elutasítva (szolgáltató PDC)” | a szolgáltató PDC: a szerződés legfeljebb 2 lekérést enged |
| amikor a futás írásai elérik a 6-ot | „megtagadva (mandátum)” | az ágens mandátuma: a kérés a PDC-hez el sem megy |

- Az elutasított sor: „PDC: IMPORT_SUCCESS”, az indok „the policies of the contract do not permit this
  exchange”, rekordszám és minta nélkül. A kiírt méret (51 B) a rekordok helyett érkező csonké.
- A mandátum korlátjába a végrehajtott lépések és az elküldött cserekérések együtt számítanak, az
  elutasított kérés is. Ha csak a `start_negotiation` lépést hagytad jóvá, a hatodik kattintás lesz
  „megtagadva (mandátum)”. Ha mindhárom tervezett lépést, akkor a negyedik. Az indok ilyenkor:
  `maxWritesPerRun=6 reached`.
- A megtagadott kérésnél az idővonal „Adatcsere (PDC)” kártyáján nincs `request_data_exchange` hívás.

Mit érdemes elmondani: az elutasítást a szolgáltató PDC hozta a szerződés policyja alapján, nem a
közvetítő. A megtagadást az ágens saját mandátuma, még a kérés elküldése előtt. A kettő más szint, és a
jelvény megnevezi, melyik.

### 4.1 Lejáratás tesztkapcsolóval (ha az időablakot akarod megmutatni)

A lejáratás tesztkapcsoló a stubon, a weboldalon nincs hozzá gomb. PowerShellből, a 2. lépésben látott
`job` azonosítóval:

```powershell
$job = Invoke-RestMethod http://localhost:8000/jobs/<job-azonosító>
$neg = $job.response.contract.negotiation_id
Invoke-RestMethod -Method Post "http://localhost:8200/_expire/$neg"
```

A tárgyalás azonosítója a weboldalon is olvasható (az „Aláírás (ember)” kártya `negotiation_id` mezője),
ilyenkor a `$neg` helyére közvetlenül beírható. A válasz a tárgyalás rekordja, a `terms.validUntil` egy
órával a parancs előtti időpont. A stub a szerződéskezelőben lévő szerződés időablakát is így írja át.

Utána az „Adatcsere kérése” eredménye „elutasítva (szolgáltató PDC)”, akkor is, ha a két lekérés még
nem fogyott el. A „Szerződés” panel „Érvényes” sora a régi időablakot mutatja: a panel csak a
végrehajtáskor és az aláíráskor töltődik, a lejáratás a stubon és a szerződéskezelőben történt.

## 5. Az aláírás megtagadása

Új futás kell hozzá ugyanazzal a kéréssel (előtte alaphelyzet, 7. lépés), mert aláírt szerződést már nem
lehet megtagadni. A 3.1 lépés paneljén a „Nem írom alá” gomb:

- Az idővonalon új kártya: „Aláírás megtagadva (ember)”, `ok`, a kimenetben `actor: "human"` és
  `status: "Declined"`. Ez sem eszközhívás és nem modellhívás.
- A „Szerződés” panel `Declined` jelvényt kap, gombok nélkül, a mondattal: „Az aláírást megtagadtad,
  szerződés nem jött létre.”
- A szerződéskezelőbe semmi nem került. Ugyanarra az ügyletre új futásban új tárgyalás indul.

Mit érdemes elmondani: az ember nem csak jóváhagyhat. A megtagadás ugyanúgy az ő művelete, mint az
aláírás, az ágensnek egyikhez sincs eszköze.

## 6. Kereskedelmi célú kérés: a közvetítő mond nemet

A 2. lépés kérése, de a „Nem kereskedelmi, EU-n belüli felhasználás.” mondat helyén:

> Kereskedelmi felhasználás, EU-n belül.

- A „3. Szabályok és validálás” kártyán a tárgykatalógus kizárva, az indok `prohibits commercialize`.
- A „4. Lánc-javaslat” kártya `ok`, modellhívás nélkül: a lépcső lefut, de mivel nincs választható
  adatforrás, modell nélkül, üres lánccal zárul.
- A „Javasolt lánc” panelen: „Nincs a feltételeknek megfelelő adatforrás.”, alatta a kizárt jelöltek az
  okukkal. Tervezett lépés és végrehajtási űrlap nincs, szerződés nem készül.

Mit érdemes elmondani: ez a cél szerinti elutasítás, a közvetítő szintjén, még a szerződés előtt. A PDC
ilyet nem tud megítélni. A szerződés futás közbeni megkötéseit (időablak, lekérésszám) viszont a PDC
kényszeríti ki, azt a közvetítő nem tudná.

## 7. Alaphelyzet

A stub és az inbox memóriában tárol, ez a két parancs visszaállítja őket:

```powershell
Invoke-RestMethod -Method Post http://localhost:8200/_reset
Invoke-RestMethod -Method Post http://localhost:8500/_reset
```

A szerződéskezelő és a két PDC adatbázisa ettől megmarad. **Ismétlés előtt mindig állítsd vissza a
stubot.** Amíg egy aláírt szerződés érvényes, ugyanarra az ügyletre nem indul új tárgyalás: az új futás a
meglévő, már aláírt tárgyalást kapja vissza, és ha annak a két lekérése elfogyott, minden csere
elutasítás lesz. Megtagadott vagy lejárt tárgyalás után reset nélkül is indul új. A teljes törlés
(adatbázissal együtt):
[`infra/pdc/README.md`](../infra/pdc/README.md), „Indítás, füstteszt, leállítás”.

## 8. Ha valami nem megy

| Jelenség | Teendő |
|---|---|
| a „Szerződés” panel `Requested` állapotú, „Ez az ügylet nem cserélhető: …” | a tárgyalás nem a BME VIK tárgykatalógusra és az UpskillCorp dashboardra szól; az ok a szövegben áll |
| az aláírás hibát ad | a szerződéskezelő nem érhető el, vagy a stub `CONTRACT_MANAGER_URL` nélkül indult: `make dev-pdc` |
| az „Adatcsere (PDC)” kártya: `request_data_exchange is unavailable` | az MCP-szerver a PDC-változók nélkül indult: `make dev-pdc` |
| a „Szerződés” panel rögtön `Signed`, aláírás nélkül, és az első csere is „elutasítva” | egy korábbi futás aláírt szerződését kaptad vissza, a lekérései elfogytak: alaphelyzet (7. lépés), majd új futás |
| a füstteszt elbukik | a hibaüzenet alatt az érintett szolgáltatások naplójának vége áll |
