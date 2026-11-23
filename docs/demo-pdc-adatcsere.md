# Demó: PDC-vezérelt adatcsere a jóváhagyás után

**Cél:** a weboldalon megmutatni, hogy a jóváhagyott javaslatból valódi szerződés és valódi, policy által
kapuzott adatcsere lesz két Prometheus-X PDC között, majd hogy lejárt szerződés mellett a szolgáltató PDC
elutasítja a cserét.
**Katalógus:** a helyi `catalog-stub`. Az élő VisionsTrust katalógust a demó nem érinti.
**Háttér:** mi valódi és mi szimulált: [`docs/pdc-adatcsere.md`](pdc-adatcsere.md) („Mi valódi és mi
szimulált”).

## 1. Indítás

A stack a `stub` és a `pdc` profillal indul: `make dev-pdc`, vagy PowerShellből a hat változóval. A
parancsok helye: [`infra/pdc/README.md`](../infra/pdc/README.md), „Indítás, füstteszt, leállítás”. Előtte
a `ptx-docker` sandbox álljon le (azonos portok).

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

A kérés a tárgykatalógus fő bemutatójáé ([`docs/demo-2026-11-12.md`](demo-2026-11-12.md), 3.1), bejelölt
„végrehajtás engedélyezése” mellett:

> Az UpskillCorp L&D csapata a BME VIK tárgykínálata alapján szeretne belső képzési ajánlót építeni: mely tárgyak fedik a hiányzó készségeket, és mi az előtanulmányi sorrendjük. Nem kereskedelmi, EU-n belüli felhasználás. Javasolj szolgáltatási láncot az adatforrástól a felhasználóig.

A bal oldalon a futás azonosítója látszik: `job <azonosító>`. Ez kell majd a 4. lépés parancsához.

A „Javasolt lánc” panel „Végrehajtás” részében pipáld ki a `start_negotiation` lépést, majd
„Jóváhagyott lépések végrehajtása”. Ha a lépés nem a BME VIK tárgykatalógusra (`dddddddddddddddddddd0011`)
szól, vagy hiányzik, a modell mást tervezett: a csere ezzel az ajánlattal mért.

## 3. A jóváhagyástól a cseréig

### 3.1 Szerződés aláírásra készen

Az idővonalon megjelenik az „5. Végrehajtás” kártya: a `start_negotiation` lépés `done`. Az eszközhívások
között a `get_negotiation {"negotiationId": "..."}` sor a tárgyalás azonosítóját is mutatja.

Alatta a „Szerződés” panel, `SignatureReady` jelvénnyel:
- Szolgáltató: BME VIK (BME VIK tárgykatalógus); Fogyasztó: UpskillCorp L&D Kft (UpskillCorp L&D dashboard).
- Érvényes: „… és … között” (a létrehozástól 30 nap, szimulált szolgáltatói feltétel).
- Engedett: `use`; Tiltott: `commercialize`, `trainAIModel`.
- „Szolgáltatói válasz: elfogadva (szimulált)”: a szolgáltató döntését a stub szimulálja.
- „Aláíró: …” a mandátum `humanApprover` értékével, és a figyelmeztetés: „Az ágens nem írhat alá: az
  aláírás emberi művelet, a mandátum a sign_contract műveletet tiltja.”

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
  ellenőrzése), `request_data_exchange`, `get_exchange_result`.
- Megjelenik az „Adatcsere” panel egy sorral: „átadva” jelvény, a rekordszám (a füstteszt mérésében 1492
  rekord), a méret, „PDC: IMPORT_SUCCESS”, az indok („… record(s) arrived in the consumer inbox”) és három
  mintasor (tárgykód · tárgynév).
- Ha a jelvény „folyamatban”: „Frissítés” gomb, amely újra lekérdezi az eredményt.

Mit érdemes elmondani: az adat a két PDC között ment, a közvetítő csak a darabszámot, a méretet és három
rekord kódját és nevét látja. A PDC `IMPORT_SUCCESS` állapota önmagában nem döntene: elutasított csere is
ilyen lesz.

## 4. A szerződés lejáratása és az elutasított csere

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

Utána újra „Adatcsere kérése”:

- Új „Adatcsere (PDC)” kártya és új sor az „Adatcsere” panelen: „elutasítva (szolgáltató PDC)” jelvény,
  „PDC: IMPORT_SUCCESS”, az indok „the policies of the contract do not permit this exchange”, rekordszám
  és minta nélkül. A kiírt méret (51 B) a rekordok helyett érkező csonké.
- A „Szerződés” panel „Érvényes” sora a régi időablakot mutatja: a panel csak a végrehajtáskor és az
  aláíráskor töltődik, a lejáratás a stubon és a szerződéskezelőben történt.

Mit érdemes elmondani: ezt a döntést a szolgáltató PDC hozta a szerződés policyja alapján, nem a
közvetítő. A „megtagadva (mandátum)” jelvény mást jelentene: azt, hogy az ágens saját mandátuma tagadta
meg a kérést, és a PDC-hez el sem ment.

## 5. Alaphelyzet

A stub és az inbox memóriában tárol, ez a két parancs visszaállítja őket:

```powershell
Invoke-RestMethod -Method Post http://localhost:8200/_reset
Invoke-RestMethod -Method Post http://localhost:8500/_reset
```

A szerződéskezelő és a két PDC adatbázisa ettől megmarad. Lejárt szerződés mellett ugyanarra az ügyletre
új tárgyalás indul, ezért a demó reset nélkül is megismételhető. A teljes törlés (adatbázissal együtt):
[`infra/pdc/README.md`](../infra/pdc/README.md), „Indítás, füstteszt, leállítás”.

## 6. Ha valami nem megy

| Jelenség | Teendő |
|---|---|
| a „Szerződés” panel `Requested` állapotú, „Ez az ügylet nem cserélhető: …” | a tárgyalás nem a BME VIK tárgykatalógusra és az UpskillCorp dashboardra szól; az ok a szövegben áll |
| az aláírás hibát ad | a szerződéskezelő nem érhető el, vagy a stub `CONTRACT_MANAGER_URL` nélkül indult: `make dev-pdc` |
| az „Adatcsere (PDC)” kártya: `request_data_exchange is unavailable` | az MCP-szerver a PDC-változók nélkül indult: `make dev-pdc` |
| a füstteszt elbukik | a hibaüzenet alatt az érintett szolgáltatások naplójának vége áll |
