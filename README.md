# AI-based support for orchestration processes in dataspaces

The source code, the measurements and the text of an MSc thesis written at the Faculty of Electrical
Engineering and Informatics of the Budapest University of Technology and Economics (BME VIK).

The system is a mediator agent for a Prometheus-X data space. It turns a request written in natural
language into a proposed service chain from the offerings of a catalogue, checks every candidate
against hard policy rules and a semantic validator, and explains what it rejected and why. The agent
only proposes: a human approves the planned steps and signs the contract, and only then does the agent
request the data exchange, which runs between two real Prometheus-X Dataspace Connectors.

The thesis is in English. The technical documents under `docs/` and the READMEs of the apps are in
Hungarian, and so are some code comments, the help of the Makefile and `.env.example`.

## Architecture

```
 browser
    │
    ▼
┌─────────┐    ┌──────────────┐    ┌────────────┐    ┌───────────────────────────────┐
│ web-ui  │───▶│ orchestrator │───▶│ mcp-server │───▶│ catalogue                     │
│ :3001   │    │ :8000        │    │ :4000      │    │  live VisionsTrust, read-only │
└─────────┘    └──────┬───────┘    └──┬──────┬──┘    │  or catalog-stub :8200        │
                      │               │      │       └───────────────┬───────────────┘
                      ▼               ▼      │                       │ writes the contract
                  Claude API     validator   │                       ▼
                                  :8100      │               ┌──────────────────┐
                                             ▼               │ contract-manager │
┌─────────┐    ┌──────────────┐    ┌──────────────┐          │ :8888            │
│ tad-api │◀───│ provider-pdc │◀──▶│ consumer-pdc │          └──────────────────┘
│ :8400   │    │ :3333        │    │ :3335        │
└─────────┘    └──────────────┘    └──────┬───────┘
                                          ▼
                                   consumer-inbox :8500
```

- **web-ui** (Next.js) shows the run stage by stage, the proposed chain, the approval form, the
  contract and the results of the exchanges.
- **orchestrator** (Python, FastAPI) runs the four-stage pipeline (decompose, search, policy, compose)
  with the Claude API, executes the approved steps under the mandate of the agent, and signs the
  contract only on the request of the human. A single-shot agent is kept as the baseline.
- **mcp-server** (TypeScript, MCP over Streamable HTTP) offers the catalogue, the validator and the
  data exchange as tools. The writing tools exist only when writing is enabled and the catalogue is the
  stub, so the live catalogue is never written.
- **validator** (Python) validates data samples, catalogue entries, usage policies and the mandate of
  the agent: structure, SHACL shapes for eight profiles, and an optional AI layer.
- **catalog-stub** (Python) is a seeded in-memory catalogue with the writing endpoints and the
  negotiation life cycle. It writes the signed contract into the contract manager.
- **tad-scraper** (Python) holds the course data sheets of BME VIK and serves them as the data API of
  the provider (`tad-api`).
- **consumer-inbox** (Python) is the endpoint where the consumer receives the exchanged data.
- **eval** (Python) is the evaluation harness of the thesis (`thesis-eval`).
- **contract-manager**, **provider-pdc** and **consumer-pdc** are the Prometheus-X Contract Manager
  and Dataspace Connector, built from the unchanged upstream sources at pinned commits. Only one
  dependency of the Contract Manager comes from another source
  ([`infra/pdc/README.md`](infra/pdc/README.md)).

The diagram shows the main calls. Not drawn: the orchestrator calls the catalogue directly for the
signature of the human, the validator calls the catalogue and, in its AI layer, the Claude API, the
mcp-server reads the result from the consumer-inbox, both connectors call the catalogue stub and the
contract manager, and the three Prometheus-X services share one MongoDB instance.

## Repository layout

```
apps/
  orchestrator/     the mediator pipeline and its HTTP API
  mcp-server/       MCP tools over the catalogue, the validator and the consumer connector
  validator/        the semantic validator, its ontology and SHACL shapes
  catalog-stub/     the seeded catalogue for the writing path and the evaluation
  tad-scraper/      the course data of BME VIK: scraper, data and read-only data API
  consumer-inbox/   the receiving endpoint of the consumer
  web-ui/           the web interface
  eval/             the evaluation harness, its inputs and the stored results
packages/
  shared-types/     the TypeScript types of the web-ui, mirroring the models of the orchestrator
infra/pdc/          Dockerfiles of the Prometheus-X components for the `pdc` profile
scripts/            pdc_smoke.py (smoke test of the exchange), ui_shots.mjs (screenshots of the thesis)
docs/               the thesis and the technical documents
docker-compose.yml  the whole stack; docker-compose.eval.yml adds the seed of one evaluation block
```

## Prerequisites

- Docker with Compose v2
- Node.js 20 or newer and pnpm 10.33.2 (`corepack enable` picks the version from `package.json`)
- [uv](https://docs.astral.sh/uv/), which installs Python 3.12 or newer for the Python apps
- an Anthropic API key for everything that calls a model (these calls cost money)
- optional: `make`, and a LaTeX distribution with `latexmk` for the thesis

## Setup

```bash
cp .env.example .env        # then set ANTHROPIC_API_KEY
pnpm run install:all        # or: make install
```

Most tasks exist both as a pnpm script (works on Windows as well) and as a Makefile target.

## Running

The web UI is at <http://localhost:3001>, the health endpoints are at
<http://localhost:8000/health> (orchestrator) and <http://localhost:4000/health> (mcp-server).

### Against the live catalogue (read-only)

```bash
pnpm run dev                # or: make dev; stop with: pnpm run down
```

This is the default: the catalogue is the public VisionsTrust API, and the system only reads it. The
agent proposes a chain, but nothing can be executed.

### With the catalogue stub (writing path)

Change these three keys in `.env` (each is already there with its value for the live catalogue):

```
CATALOG_API_URL=http://catalog-stub:8200/v1
CATALOG_WRITE_ENABLED=true
PIPELINE_EXECUTE_ALLOWED=true
```

Then start the stack with the `stub` profile:

```bash
docker compose --profile stub up --build
curl -s localhost:8200/health            # the record counts of the seed
curl -s -X POST localhost:8200/_reset    # restores the seed
```

In this mode the approved steps of a proposal are executed against the stub.

### With the data exchange (real Prometheus-X components)

```bash
make dev-pdc
```

The `pdc` profile adds the contract manager, the two connectors, the data API of the provider and the
inbox of the consumer to the stub stack. After the approval the process continues with the
negotiation, the signature of the human, and the exchange between the two connectors. The services,
ports, variables and the start from PowerShell are described in
[`infra/pdc/README.md`](infra/pdc/README.md), the steps of the demo in
[`docs/demo-pdc-adatcsere.md`](docs/demo-pdc-adatcsere.md).

### One service at a time

```bash
pnpm run dev:mcp            # mcp-server, port 4000
pnpm run dev:orch           # orchestrator, port 8000
pnpm run dev:web            # web-ui, port 3001
pnpm run dev:val            # validator, port 8100
pnpm run dev:stub           # catalog-stub, port 8200
```

## Tests

```bash
pnpm test                   # every unit test; no network and no model call
pnpm run lint
pnpm run verify:shapes      # formal self-check of the SHACL shapes of the validator
```

The end-to-end tests need the running stack and call a model. Their modes and commands are in
[`apps/orchestrator/README.md`](apps/orchestrator/README.md) and
[`apps/validator/README.md`](apps/validator/README.md). The real connectors are covered by
`scripts/pdc_smoke.py` ([`docs/pdc-adatcsere.md`](docs/pdc-adatcsere.md)).

## Evaluation

The measurements of the evaluation chapter are run block by block with `uv run thesis-eval <command>`
from `apps/eval`. The blocks that call a model need the `--paid` switch and share one cost ledger
with a budget. The stored results are under `apps/eval/results/`, and `thesis-eval summary` rebuilds
the summary from them without a model call. What each block measures, the measured results and the
limits are in [`docs/kiertekeles.md`](docs/kiertekeles.md), the commands in
[`apps/eval/README.md`](apps/eval/README.md).

## Documentation

| Document | Content |
|---|---|
| [`docs/thesis/`](docs/thesis/) | the LaTeX source of the thesis; `docs/thesis/build.ps1` builds it with `latexmk` |
| [`docs/kiertekeles.md`](docs/kiertekeles.md) | the evaluation: blocks, commands, measured results, what was not measured |
| [`docs/kiertekeles-biralo-minta.md`](docs/kiertekeles-biralo-minta.md) | five sample cases graded by the LLM judge of the evaluation |
| [`docs/pdc-adatcsere.md`](docs/pdc-adatcsere.md) | the data exchange: the process, what is real and what is simulated, measured facts |
| [`docs/demo-pdc-adatcsere.md`](docs/demo-pdc-adatcsere.md) | the demo of the data exchange in the web UI, step by step |
| [`docs/tad-provider-forgatokonyv.md`](docs/tad-provider-forgatokonyv.md) | the reference scenario with the course catalogue of BME VIK |
| [`docs/runs/`](docs/runs/) | the stored job records of the two runs that the reference scenario and the thesis describe |
| [`infra/pdc/README.md`](infra/pdc/README.md) | the Prometheus-X components: pinned versions, settings, start and smoke test |

Each app has its own README with its endpoints, variables and tests.

## Data and third parties

- `apps/tad-scraper/data/` holds the course data sheets collected from the public portal of BME VIK.
  The person fields are emptied, and the names of a course's own staff and the e-mail addresses are
  masked in the texts; a few names that the masking does not recognise remain
  ([`apps/tad-scraper/README.md`](apps/tad-scraper/README.md)).
- `apps/catalog-stub/seed/live/` is a snapshot of responses of the live VisionsTrust catalogue. Only
  its structure is used, and its keys and contact data are blanked.
- The Prometheus-X Dataspace Connector and Contract Manager are not part of this repository: the
  images of the `pdc` profile download them from their upstream repositories at build time.
- The validator profiles and the labels of the web UI refer to rule identifiers of the DS4Skills
  Rulebook v0.4, and the policies in the seed of the catalogue stub use the terms of its ODRL profile.

## License

The source code is under the [MIT License](LICENSE). The text and the figures of the thesis under
`docs/thesis` are under [CC BY 4.0](docs/thesis/LICENSE). The third-party materials listed above keep
their own terms, which the [NOTICE](NOTICE) file describes.
