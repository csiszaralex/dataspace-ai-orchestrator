# Prometheus-X contract manager (szerződéskezelő).
# Minta: ptx-docker images/contract/dockerfile (helyben javított változat).

# node:22 és nem node:lts, a connector-képpel egyezően (a mért sandbox-változat).
FROM node:22

# Rögzített pnpm: a rögzítetlen (legújabb) pnpm-mel a build elbukik (sandbox-mérés).
RUN npm install -g pnpm@9.15.9

WORKDIR /usr/src/app

# Rögzített upstream commit: ezen a változaton készültek a mérések (contract-manager 2.4.0).
RUN git clone https://github.com/Prometheus-X-association/contract-manager.git . \
    && git checkout fe4b4a2a77c3dac349c578bfb870eec7e3047e70

# A contract-agent függőség eredeti gazdája (gitpkg) megszűnt, ezért a contract-consent-agent repó
# v1.0.0 címkéjéből csomagoljuk, és a package.json erre a helyi tgz-re mutat.
RUN git clone --depth 1 --branch v1.0.0 https://github.com/Prometheus-X-association/contract-consent-agent.git /opt/cca \
    && cd /opt/cca/contract-agent && npm pack --pack-destination /opt \
    && cd /usr/src/app && npm pkg set dependencies.contract-agent=file:/opt/contract-agent-1.0.0.tgz

RUN npm install --unsafe-perm

# A build a képben fut, nem induláskor (a sandbox induláskor futtatja): a fordítás nem függ a
# környezeti változóktól, a beállításokat a src/config/config.ts futáskor olvassa.
RUN pnpm run build

CMD ["pnpm", "run", "start"]
