# @thesis/web-ui

Next.js felület a diplomaterv orchestratorához: a kérés indítása után az idővonalon
lépcsőnként követhető a futás (lebontás, keresés, szabályok és validálás, lánc-javaslat),
látszanak a jelöltek és a javasolt lánc, a jóváhagyó panelen pedig a javasolt író lépések
kiválaszthatók és végrehajthatók; a végrehajtás eredménye az 5. lépcsőben jelenik meg.
Ha a végrehajtott lépések között `start_negotiation` van, a szerződéspanelen (`ContractPanel`) a
szerződés aláírható vagy megtagadható, aláírás után pedig kérhető az adatcsere. A cserék
eredménye az adatcsere-panelen (`ExchangePanel`) látszik.

## Indítás

A repó gyökeréből: `pnpm run dev:web` (Next.js fejlesztői szerver a 3001-es porton). A felület a
futó orchestratort hívja, a teljes stack indítása a gyökér `README.md` szerint megy.

## Proxy

A böngésző csak a `/api/*` útvonalakat hívja; ezeket a Next route handlerek továbbítják az
orchestratornak (`ORCHESTRATOR_URL`, alapértelmezés `http://localhost:8000`).

## Tesztek

`pnpm --filter @thesis/web-ui test` (vitest + React Testing Library, valódi API nélkül). A teljes stack E2E-je az orchestrator/validator tesztjeiben van (`E2E_CATALOG_MODE=live|stub`); a web-ui a `/api/jobs` proxyn át ugyanezt az utat használja.

## DS4Skills-címkék

- **AI-09** "AI-generált javaslat": a felhasználót tájékoztatni kell, ha AI járult hozzá a kimenethez.
- **AI-10** "Magyarázat": cél, bemenetek, a kimenet jelentése és korlátai követhetők.
- **CAT-07** "Tanácsadó jellegű": bizonytalan / tanácsadó kimenet jelölése.
- **UC-16** "Emberi jóváhagyás szükséges": az ágens javasol, a végrehajtáshoz emberi jóváhagyás kell
  (a mandátum `requiresHumanApproval` mezője alapján).
