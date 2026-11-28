"""The Hungarian summary of block C, recomputed from the rows of a run store.

Every number comes from `RunStore.rows()` and `RunStore.errors()`; nothing is carried over from
a run. The output is deterministic (the bootstrap is seeded, the order is fixed).
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from statistics import fmean
from typing import get_args

from evalkit.checks import CHECK_KEYS, RUN_COMPLETED
from evalkit.configs import CONFIGS, VALIDATOR_TOOL
from evalkit.end_state import END_STATE_KEYS
from evalkit.prices import Prices, call_cost_usd, load_prices
from evalkit.report import fmt_num, fmt_rate, fmt_usd, md_table
from evalkit.rows import FailureClass, ResultRow, RunKey, RunStore
from evalkit.scenario_eval import (
    CANCELLED_DETAIL,
    END_STATE_CONFIG,
    END_STATE_ERROR_PREFIX,
    NO_FORK_PREFIX,
    no_fork_detail,
)
from evalkit.scenarios import Scenario
from evalkit.stats import NO_VALUE, bootstrap_ci, format_rate

UNJUDGED = "n. é."   # nem értelmezhető: a check that is None for the run
NOT_FLAGGED = "nem jelölt"
_STAGE_ORDER = ("decompose", "search", "policy", "compose", "single_shot")
# The configurations whose `validate_offering` calls the code makes (four-stage with the
# validator): a tool error there means the run went partly unvalidated. K2's errors are its
# deliberate refusals (`configs.NoValidatorMcp`), K4's calls are the model's own.
_UNVALIDATED_FLAGGED = tuple(name for name, spec in CONFIGS.items()
                             if spec.mode == "4stage" and spec.validator)


def _configs_of(rows: Sequence[ResultRow]) -> list[str]:
    present = {row.key.config for row in rows}
    return [name for name in CONFIGS if name in present] + sorted(present - set(CONFIGS))


def _by_config(rows: Sequence[ResultRow]) -> dict[str, list[ResultRow]]:
    grouped: dict[str, list[ResultRow]] = defaultdict(list)
    for row in rows:
        grouped[row.key.config].append(row)
    return grouped


def _interval(values_by_scenario: dict[str, list[float]], *, signed: bool = False) -> str:
    if not any(values_by_scenario.values()):
        return NO_VALUE
    _, low, high = bootstrap_ci(values_by_scenario)
    if signed:
        return f"[{_pp(low)}; {_pp(high)}]"
    return f"[{format_rate(low)}; {format_rate(high)}]"


def _pp(x: float) -> str:
    """A difference of two rates in percentage points, with its sign."""
    return f"{100 * x:+.1f}".replace(".", ",")


def _half_width_pp(n: int) -> str:
    """The noise floor: the largest half-width of the 95% interval of a rate from n
    measurements, 1/sqrt(n) (normal approximation at p = 0.5 with z of about 2)."""
    return fmt_num(100 / math.sqrt(n)) if n else NO_VALUE


def _dependent_lines(grouped: dict[str, list[ResultRow]], configs: list[str]) -> list[str]:
    """For each configuration forked from another (K2 from K1): its rows exist only for the
    scenarios and repetitions whose source run finished, with the counts."""
    lines = []
    for config in configs:
        source = CONFIGS[config].fork_of if config in CONFIGS else None
        if source is None:
            continue
        sources = grouped.get(source, [])
        finished = sum(r.checks.get(RUN_COMPLETED) is not False for r in sources)
        lines += [
            f"A {config} csak ott fut, ahol ugyanannak a forgatókönyvnek ugyanabban az "
            f"ismétlésben futott {source} futása befejeződött, mert onnan ágazik el. A "
            f"{len(sources)} {source} sorból {finished} fejeződött be, a {config} sorainak "
            f"száma {len(grouped[config])}. A {config} sora így a befejezett {source} "
            f"futásokra feltételes, a {source} és a {config} összevetésére a párosított "
            "különbség a helyes mérce.", ""]
    return lines


def _pass_section(grouped: dict[str, list[ResultRow]], configs: list[str]) -> list[str]:
    table = []
    for config in configs:
        rows = grouped[config]
        clusters: dict[str, list[float]] = defaultdict(list)
        for row in rows:
            clusters[row.key.scenario_id].append(1.0 if row.passed else 0.0)
        table.append([config, fmt_rate(sum(r.passed for r in rows), len(rows)),
                      _interval(clusters), _half_width_pp(len(rows))])
    return [
        "## Sikeres futások aránya", "",
        "A fő mutató: a futás minden megítélt kemény ellenőrzése teljesült (`passed`). Az "
        "intervallum 95%-os bootstrap intervallum, forgatókönyvenként csoportosítva, így egy "
        "forgatókönyv ismétlései együtt maradnak (`evalkit.stats.bootstrap_ci`).", "",
        md_table(["Konfiguráció", "Sikeres", "95% intervallum", "Zajszint (± százalékpont)"],
                 table), "",
        "A zajszint egy arány 95%-os intervallumának legnagyobb félszélessége a konfiguráció "
        "n mérésénél: 1/√n, a normális közelítésből p = 0,5 és z ≈ 2 mellett. A dolgozat két "
        "konfiguráció között csak az ennél nagyobb eltérést nevezi különbségnek.", "",
        *_dependent_lines(grouped, configs),
    ]


def _paired_section(grouped: dict[str, list[ResultRow]], configs: list[str]) -> list[str]:
    base = {(r.key.scenario_id, r.key.rep): r.passed for r in grouped.get("K1", [])}
    table = []
    for config in configs:
        if config == "K1":
            continue
        diffs: dict[str, list[float]] = defaultdict(list)
        for row in grouped[config]:
            pair = (row.key.scenario_id, row.key.rep)
            if pair in base:
                diffs[row.key.scenario_id].append(float(row.passed) - float(base[pair]))
        values = [v for vs in diffs.values() for v in vs]
        table.append([config, len(values), _pp(fmean(values)) if values else NO_VALUE,
                      _interval(diffs, signed=True)])
    return [
        "## Párosított különbség a K1-hez képest", "",
        "Egy pár ugyanannak a forgatókönyvnek ugyanabban az ismétlésben mért K1 és másik sora. "
        "A különbség a `passed` átlagos eltérése (a másik konfiguráció mínusz K1) "
        "százalékpontban, forgatókönyvenként csoportosított bootstrap intervallummal.", "",
        md_table(["Konfiguráció", "Párok", "Különbség (százalékpont)",
                  "95% intervallum (százalékpont)"], table), "",
    ]


def _check_section(grouped: dict[str, list[ResultRow]], configs: list[str]) -> list[str]:
    seen = {key for rows in grouped.values() for row in rows for key in row.checks}
    keys = [k for k in CHECK_KEYS if k in seen] + sorted(seen - set(CHECK_KEYS))
    table = []
    for key in keys:
        cells: list[object] = [key]
        for config in configs:
            values = [row.checks.get(key) for row in grouped[config]]
            judged = [v for v in values if v is not None]
            cells.append(f"{fmt_rate(sum(judged), len(judged))}, {UNJUDGED}: "
                         f"{len(values) - len(judged)}")
        table.append(cells)
    return [
        "## Ellenőrzésenként", "",
        f"Cellánként a teljesült és a megítélt sorok száma. A nem értelmezhető (`None`, "
        f"{UNJUDGED}) értékek kimaradnak a nevezőből, a számuk külön áll.", "",
        md_table(["Ellenőrzés", *configs], table), "",
    ]


def _side_section(grouped: dict[str, list[ResultRow]], configs: list[str]) -> list[str]:
    table = []
    for config in configs:
        rows = grouped[config]
        cells: list[object] = [
            config, len(rows), sum(r.checks.get(RUN_COMPLETED) is False for r in rows),
            sum(r.status == "truncated" for r in rows), sum(r.fallback_used for r in rows)]
        if config in _UNVALIDATED_FLAGGED:
            clean = [r for r in rows if not r.tool_errors.get(VALIDATOR_TOOL)]
            cells += [len(rows) - len(clean), fmt_rate(sum(r.passed for r in clean), len(clean))]
        else:
            cells += [NOT_FLAGGED, NOT_FLAGGED]
        table.append(cells)
    flagged = " és ".join(_UNVALIDATED_FLAGGED)
    return [
        "## Kísérő számok", "",
        "Be nem fejezett futás: a mért rendszer nem fejezte be a futást (egy lépcső elvetette a "
        "saját modellkimenetét, vagy az egylövetű ágens kifogyott a körökből). Ez pontozott, "
        "sikertelen sor, nem hibasor.", "",
        f"`{VALIDATOR_TOOL}` hibával: {flagged} esetén a validátort a kód hívja, így a hibás "
        "válasz azt jelenti, hogy a futás részben validálatlan maradt. Az utolsó oszlop a "
        "sikeres arány ezek nélkül. A K2 itt a szándékos elutasításait számolná, a K4 "
        "hívásai a modell sajátjai, ezért ezeket nem jelöljük.", "",
        md_table(["Konfiguráció", "Sor", "Be nem fejezett", "Levágott válasz",
                  "Tartalékmodell", f"`{VALIDATOR_TOOL}` hibával",
                  "Sikeres e sorok nélkül"], table), "",
    ]


def _token_section(grouped: dict[str, list[ResultRow]], configs: list[str],
                   prices: Prices) -> list[str]:
    table = []
    for config in configs:
        # Per stage, one list of sums per run: input, output, cache read, cache write tokens,
        # model call time (ms) and the recomputed cost (USD).
        per_stage: dict[str, list[list[float]]] = defaultdict(list)
        for row in grouped[config]:
            sums: dict[str, list[float]] = {}
            for call in row.calls:
                call_cost, _ = call_cost_usd(
                    prices, call.model, input_tokens=call.input_tokens,
                    output_tokens=call.output_tokens, cache_read=call.cache_read_input_tokens,
                    cache_write=call.cache_creation_input_tokens)
                total = sums.setdefault(call.stage, [0.0] * 6)
                for i, value in enumerate((call.input_tokens, call.output_tokens,
                                           call.cache_read_input_tokens,
                                           call.cache_creation_input_tokens, call.duration_ms,
                                           call_cost)):
                    total[i] += value
            for stage, total in sums.items():
                per_stage[stage].append(total)
        stages = [s for s in _STAGE_ORDER if s in per_stage] + sorted(
            set(per_stage) - set(_STAGE_ORDER))
        for stage in stages:
            runs = per_stage[stage]
            table.append([config, stage, len(runs),
                          *(fmt_num(fmean(run[i] for run in runs)) for i in range(5)),
                          fmt_usd(fmean(run[5] for run in runs))])
    cost = [[config, len(grouped[config]),
             fmt_usd(fmean(r.cost_usd for r in grouped[config])),
             fmt_usd(sum(r.cost_usd for r in grouped[config])),
             fmt_num(fmean(r.duration_ms for r in grouped[config]) / 1000)]
            for config in configs]
    return [
        "## Tokenek lépcsőnként", "",
        "Futásonkénti átlag azokon az eredménysorokon, amelyekben a lépcsőnek volt "
        "modellhívása. A gyorsítótár-oszlopok a gyorsítótárból olvasott és az oda írt "
        "bemeneti tokenek. Az idő a lépcső modellhívásainak összideje, nem a lépcső "
        "futásideje: az eszközhívások ideje nincs benne, a lépcsők teljes ideje csak a "
        "nyomkövetésben van. A költséget a tárolt hívásokból számoljuk újra, a napló "
        "árazásával (`evalkit.prices.call_cost_usd`). A hibával végződött hívás a sorban "
        "nulla tokennel áll, a napló viszont becsült áron könyveli, ezért a lépcsők "
        "összege ennyivel kevesebb lehet a napló szerinti költségnél.", "",
        md_table(["Konfiguráció", "Lépcső", "Futás", "Bemenet", "Kimenet",
                  "Gyorsítótár olvasás", "Gyorsítótár írás", "Modellhívások ideje (ms)",
                  "Átlagos költség"], table), "",
        "## Költség és időtartam", "",
        "A költség a költségnapló ára (`evalkit.ledger.CostLedger`), az időtartam a futás "
        "teljes ideje.", "",
        md_table(["Konfiguráció", "Futás", "Átlagos költség", "Összes költség",
                  "Átlagos időtartam (s)"], cost), "",
    ]


def _error_section(store: RunStore) -> list[str]:
    errors = store.errors()
    classes: tuple[FailureClass, ...] = get_args(FailureClass)
    configs = list(CONFIGS) + sorted({e.key.config for e in errors} - set(CONFIGS))
    table = []
    for failure in classes:
        counts = [sum(e.failure_class == failure and e.key.config == c for e in errors)
                  for c in configs]
        table.append([failure, *counts, sum(counts)])
    end_state = sum(e.detail.startswith(END_STATE_ERROR_PREFIX) for e in errors)
    no_fork = sum(e.detail.startswith(NO_FORK_PREFIX) for e in errors)
    cancelled = sum(e.detail == CANCELLED_DETAIL for e in errors)
    return [
        "## Hibasorok", "",
        "A hibasor nem pontszám. A legtöbb hibasor olyan kísérlet, amely pontozható kimenet "
        "nélkül ért véget (időtúllépés, API-hiba, elutasítás, a futtató hibája, eltérő "
        "válaszadó modell, elérhetetlen eszköz), és egy kulcsnak több ilyen sora is lehet, ha "
        "később újra lefutott. Két fajta `harness_error` sor nem ilyen kísérlet. A "
        f"`{END_STATE_ERROR_PREFIX}` kezdetű sor egy pontozott {END_STATE_CONFIG} sorhoz "
        f"tartozik, a végállapot-ellenőrzés hibáját jelzi ({end_state} sor). A "
        f"`{NO_FORK_PREFIX}` kezdetű sor mögött nincs futás, az elágaztatott futás el sem "
        f"indult, mert nem volt elágazási pontja ({no_fork} sor). A félbeszakított futás "
        f"(`{CANCELLED_DETAIL}`) valódi kísérlet ({cancelled} sor). A hibasorok költsége "
        f"összesen {fmt_usd(sum(e.cost_usd for e in errors))}.", "",
        md_table(["Hibaosztály", *configs, "Összesen"], table), "",
    ]


def _missing_fork_section(store: RunStore) -> list[str]:
    done = store.done()
    dependents = [(name, spec.fork_of) for name, spec in CONFIGS.items()
                  if spec.fork_of is not None]
    reps = sorted({r.key.rep for r in store.rows()} | {e.key.rep for e in store.errors()})
    table = []
    for config, source in dependents:
        assert source is not None
        missing: set[RunKey] = {e.key for e in store.errors()
                                if e.key.config == config and e.detail == no_fork_detail(source)
                                and e.key not in done}
        table += [[config, rep, sum(k.rep == rep for k in missing)] for rep in reps]
    return [
        "## Elmaradt elágaztatott futások", "",
        "Ismétlésenként azoknak az elágaztatott futásoknak a száma, amelyeknek nincs "
        "eredménysora, mert a forrásfutásuk nem adott elágazási pontot (hibasor, vagy a mért "
        "rendszer nem fejezte be).", "",
        md_table(["Konfiguráció", "Ismétlés", "Elmaradt"], table) if table
        else "Nincs ismétlés.", "",
    ]


def _verdict(value: bool | None) -> str:
    return UNJUDGED if value is None else "igen" if value else "nem"


def _end_state_section(rows: Sequence[ResultRow], scenarios: Sequence[Scenario]) -> list[str]:
    order = {s.id: i for i, s in enumerate(scenarios)}
    checked = sorted((r for r in rows if r.end_state),
                     key=lambda r: (order.get(r.key.scenario_id, len(order)),
                                    r.key.scenario_id, r.key.rep))
    lines = [
        f"## Végállapot ({END_STATE_CONFIG}, 1. ismétlés)", "",
        "A terv végrehajtása a stubon a mérési mandátummal, majd a rekordok visszaolvasása "
        "(`evalkit.end_state.execute_and_read_back`). Ezek nem ellenőrzések: a `passed` "
        "értékébe nem számítanak.", "",
    ]
    if not checked:
        return [*lines, "Nincs ilyen sor.", ""]
    table: list[list[object]] = [[r.key.scenario_id, *(_verdict(r.end_state.get(k))
                                                       for k in END_STATE_KEYS)]
                                 for r in checked]
    totals: list[object] = ["Összesen"]
    for key in END_STATE_KEYS:
        judged = [v for r in checked if (v := r.end_state.get(key)) is not None]
        totals.append(fmt_rate(sum(judged), len(judged)))
    table.append(totals)
    return [*lines, md_table(["Forgatókönyv", *END_STATE_KEYS], table), ""]


def scenario_summary(store: RunStore, scenarios: Sequence[Scenario],
                     prices: Prices | None = None) -> str:
    """`prices` (default: prices.json) prices the stored calls per stage."""
    prices = prices if prices is not None else load_prices()
    rows = store.rows()
    lines = [
        "# C blokk: forgatókönyvek", "",
        f"{len(scenarios)} forgatókönyv, {len(rows)} eredménysor és {len(store.errors())} "
        "hibasor. Minden szám a `results.jsonl` és az `errors.jsonl` soraiból készül.", "",
    ]
    if not rows:
        lines += ["Még nincs eredménysor.", ""]
    else:
        grouped, configs = _by_config(rows), _configs_of(rows)
        lines += _pass_section(grouped, configs)
        lines += _paired_section(grouped, configs)
        lines += _check_section(grouped, configs)
        lines += _side_section(grouped, configs)
        lines += _token_section(grouped, configs, prices)
    lines += _error_section(store)
    lines += _missing_fork_section(store)
    lines += _end_state_section(rows, scenarios)
    return "\n".join(lines)
