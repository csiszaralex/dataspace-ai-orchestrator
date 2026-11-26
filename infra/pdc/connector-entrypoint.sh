#!/bin/sh
# A connector konfigurációját (config.production.json) környezeti változókból írja, aztán elindítja.
# A connector a fájlt futáskor a dist/src mappából olvassa (src/libs/loaders/configuration.ts,
# getConfigFile; src/config/environment.ts, setupEnvironment), ezért oda kerül.
# Kötelező mezők a getConfigFile szerint: endpoint, serviceKey, secretKey, catalogUri, contractUri, consentUri.
set -eu

: "${PDC_ENDPOINT:?PDC_ENDPOINT is required}"
: "${PDC_SERVICE_KEY:?PDC_SERVICE_KEY is required}"
: "${PDC_SECRET_KEY:?PDC_SECRET_KEY is required}"
: "${PDC_CATALOG_URI:?PDC_CATALOG_URI is required}"
: "${PDC_CONTRACT_URI:?PDC_CONTRACT_URI is required}"
: "${PDC_CONSENT_URI:?PDC_CONSENT_URI is required}"

CONFIG_FILE=/usr/src/app/dist/src/config.production.json

# JSON.stringify végzi az escape-elést, így a kulcsokban álló idézőjel sem rontja el a fájlt.
node -e '
const e = process.env;
const conf = {
    endpoint: e.PDC_ENDPOINT,
    serviceKey: e.PDC_SERVICE_KEY,
    secretKey: e.PDC_SECRET_KEY,
    catalogUri: e.PDC_CATALOG_URI,
    contractUri: e.PDC_CONTRACT_URI,
    consentUri: e.PDC_CONSENT_URI,
    expressLimitSize: e.PDC_EXPRESS_LIMIT_SIZE || "25mb",
};
require("fs").writeFileSync(process.argv[1], JSON.stringify(conf, null, 4) + "\n");
' "$CONFIG_FILE"
echo "connector-entrypoint: wrote $CONFIG_FILE (endpoint $PDC_ENDPOINT, catalogUri $PDC_CATALOG_URI)"

# Induláskor a connector POST {catalogUri}/participants/check hívást küld, és a hibát csak naplózza
# (registerSelfDescription). Ezért megvárjuk, hogy a katalógus válaszoljon (bármilyen HTTP-válasz elég).
i=0
until curl -s -o /dev/null --max-time 2 "$PDC_CATALOG_URI"; do
    i=$((i + 1))
    if [ "$i" -ge 60 ]; then
        echo "connector-entrypoint: catalogue $PDC_CATALOG_URI not reachable after 60 s, starting anyway"
        break
    fi
    sleep 1
done

# A package.json "start" szkriptje: node dist/src/index.js --production
exec npm run start
