# Prometheus-X Dataspace Connector (PDC). Egy kép, két konténer: provider-pdc és consumer-pdc.
# Minta: ptx-docker images/provider-pdc/dockerfile (helyben javított változat).

# node:22 és nem node:lts: a node:lts (Node 26) alatt a PDC JWT-függősége összeomlik (sandbox-mérés).
FROM node:22

# Rögzített pnpm: a rögzítetlen (legújabb) pnpm-mel a build elbukik (sandbox-mérés).
RUN npm install -g pnpm@9.15.9

WORKDIR /usr/src/app

# Rögzített upstream commit: ezen a változaton készültek a mérések (PDC 1.11.0).
RUN git clone https://github.com/Prometheus-X-association/dataspace-connector.git . \
    && git checkout 639448a1c7bd6b6410721047ef308fae46bb760c

RUN pnpm i

# A TypeScript-build a képben fut, nem induláskor: a fordítás nem olvassa a config.production.json-t
# (a connector futáskor, fs.readFileSync-kel olvassa: src/libs/loaders/configuration.ts, getConfigFile).
# A sandbox ugyanezt a parancsot induláskor futtatja.
RUN npm run build

# A connector induláskor .env vagy .env.production fájlt keres az alkalmazás gyökerében, és ha egyik
# sincs, hibával leáll (src/config/environment.ts, setupEnvironment). Üres fájl elég: a dotenv a
# konténer környezeti változóit nem írja felül, a beállítások a compose-ból jönnek.
RUN touch .env

COPY connector-entrypoint.sh /usr/local/bin/connector-entrypoint.sh
# Védelem Windows-os CRLF sorvég ellen: CRLF-fel a sh nem futtatja a scriptet.
RUN sed -i 's/\r$//' /usr/local/bin/connector-entrypoint.sh && chmod +x /usr/local/bin/connector-entrypoint.sh

ENTRYPOINT ["/usr/local/bin/connector-entrypoint.sh"]
