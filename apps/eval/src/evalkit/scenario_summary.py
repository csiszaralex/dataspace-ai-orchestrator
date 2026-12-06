"""The Hungarian summary of block C, recomputed from the rows of a run store.

Every number comes from `RunStore.rows()` and `RunStore.errors()`; nothing is carried over from
a run. The output is deterministic (the bootstrap is seeded, the order is fixed).
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Sequence
from statistics import fmean
from typing import get_args

from evalkit.checks import CHECK_KEYS, RUN_COMPLETED
from evalkit.configs import CONFIGS, PAIRED_COMPARISONS, PHASE_CONFIGS, VALIDATOR_TOOL
from evalkit.end_state import END_STATE_KEYS
from evalkit.judge import (
    CLAIMS,
    JUDGE_MODEL,
    Grade,
    current_grade,
    served_by_judge,
    served_by_judge_model,
)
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
# deliberate refusals (`configs.NoValidatorMcp`), the single-shot agents' (K4, K4s) calls are
# the model's own.
_UNVALIDATED_FLAGGED = tuple(name for name, spec in CONFIGS.items()
                             if spec.mode == "4stage" and spec.validator)
_SINGLE_SHOT = tuple(name for name, spec in CONFIGS.items() if spec.mode == "single-shot")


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
        *_single_shot_lines(configs),
        *_dependent_lines(grouped, configs),
    ]


def _mixed_mode(config: str, baseline: str) -> bool:
    """Whether the two configurations differ in `ConfigSpec.mode` (single-shot against
    four-stage): their `passed` covers different checks, so it is not comparable."""
    return (config in CONFIGS and baseline in CONFIGS
            and CONFIGS[config].mode != CONFIGS[baseline].mode)


# The comparisons of the `passed` paired table: those within one mode.
_SAME_MODE_COMPARISONS = tuple(pair for pair in PAIRED_COMPARISONS if not _mixed_mode(*pair))


def _single_shot_lines(configs: list[str]) -> list[str]:
    """Under the pass-rate table, when a single-shot configuration is shown: its `passed`
    covers two checks only (`evalkit.checks.check_reply_ids`)."""
    shown = [config for config in configs if config in _SINGLE_SHOT]
    if not shown:
        return []
    return [f"Az egylövetű konfiguráció ({', '.join(shown)}) sorában a `passed` csak két "
            f"ellenőrzést néz (`{RUN_COMPLETED}`, `no_invented_ids`), a négylépcsős "
            f"konfigurációéban legfeljebb {len(CHECK_KEYS)}-et, ezért a két mód sikeres "
            "aránya nem vethető össze.", ""]


def _paired_table(grouped: dict[str, list[ResultRow]],
                  value: Callable[[ResultRow], bool | None],
                  comparisons: Sequence[tuple[str, str]] = PAIRED_COMPARISONS,
                  ) -> list[list[object]]:
    """One line per comparison of `comparisons` that has pairs: a pair is the row of the
    configuration and the row of its baseline of the same scenario and repetition, both with a
    `value`; the difference is the configuration's value minus the baseline's."""
    table: list[list[object]] = []
    for config, baseline in comparisons:
        base = {(r.key.scenario_id, r.key.rep): v for r in grouped.get(baseline, [])
                if (v := value(r)) is not None}
        diffs: dict[str, list[float]] = defaultdict(list)
        for row in grouped.get(config, []):
            pair, mine = (row.key.scenario_id, row.key.rep), value(row)
            if mine is not None and pair in base:
                diffs[row.key.scenario_id].append(float(mine) - float(base[pair]))
        values = [v for vs in diffs.values() for v in vs]
        if values:
            table.append([config, baseline, len(values), _pp(fmean(values)),
                          _interval(diffs, signed=True)])
    return table


_PAIRED_HEADERS = ["Konfiguráció", "Alap", "Párok", "Különbség (százalékpont)",
                   "95% intervallum (százalékpont)"]
def _mode_notes(table: list[list[object]]) -> list[str]:
    """For each single-shot against four-stage line of a paired table: whether the two sides
    run on the same model (every stage model of the staged side is the single-shot model)."""
    sentences = []
    for line in table:
        config, baseline = str(line[0]), str(line[1])
        if not _mixed_mode(config, baseline):
            continue
        single, staged = ((CONFIGS[config], CONFIGS[baseline])
                          if CONFIGS[config].mode == "single-shot"
                          else (CONFIGS[baseline], CONFIGS[config]))
        model = single.models.single_shot
        stages = {staged.models.decompose, staged.models.search, staged.models.policy,
                  staged.models.compose}
        if stages == {model}:
            sentences.append(f"A {config} és a {baseline} összevetése az egylövetű ágenst és a "
                             "lépcsőzött folyamatot hasonlítja össze ugyanazon a modellen "
                             f"(`{model}`).")
        else:
            sentences.append(f"A {config} és a {baseline} között a modellek is eltérnek.")
    return [" ".join(sentences), ""] if sentences else []


def _paired_section(grouped: dict[str, list[ResultRow]]) -> list[str]:
    table = _paired_table(grouped, lambda row: row.passed, _SAME_MODE_COMPARISONS)
    return [
        "## Párosított különbség", "",
        "Egy pár ugyanannak a forgatókönyvnek ugyanabban az ismétlésben mért két sora: a "
        "konfigurációé és az alapjáé (`evalkit.configs.PAIRED_COMPARISONS`). A különbség a "
        "`passed` átlagos eltérése (a konfiguráció mínusz az alap) százalékpontban, "
        "forgatókönyvenként csoportosított bootstrap intervallummal. Az az összevetés, "
        "amelynek nincs párja, kimarad.", "",
        md_table(_PAIRED_HEADERS, table) if table else "Nincs pár.", "",
        "Az egylövetű és a négylépcsős konfiguráció összevetése itt kimarad, mert a "
        "`passed` a két módban más ellenőrzéseket néz. Ezeket az összevetéseket a bíráló "
        "`outcome_ok` mércéjének párosított különbsége tartalmazza.", "",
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
        "sikeres arány ezek nélkül. A K2 itt a szándékos elutasításait számolná, a "
        f"{' és a '.join(_SINGLE_SHOT)} hívásai a modell sajátjai, ezért ezeket nem "
        "jelöljük.", "",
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
    present = {e.key.config for e in errors} | {r.key.config for r in store.rows()}
    configs = [c for c in CONFIGS if c in present] + sorted(present - set(CONFIGS))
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


def _grades_by_key(rows: Sequence[ResultRow], grades: Sequence[Grade]) -> dict[RunKey, Grade]:
    """The current grade of each row (`evalkit.judge.current_grade`): of the row's own block
    only, so a grade of another block never counts here even with the same key (ruling 6),
    and of the row's current reply, so a grade of an earlier reply of a re-run key is stale.
    Every grade is kept here; the rates leave out the verdicts not served by the judge
    (`_rated`)."""
    current = {row.key: current_grade(grades, row) for row in rows}
    return {key: grade for key, grade in current.items() if grade is not None}


def _rated(graded: dict[RunKey, Grade]) -> dict[RunKey, Grade]:
    """The grades the rates count: a verdict the server-side fallback served is not the
    judge's (`evalkit.judge.served_by_judge`)."""
    return {key: grade for key, grade in graded.items() if served_by_judge(grade)}


def _model_section(graded: dict[RunKey, Grade]) -> list[str]:
    models: dict[str, int] = defaultdict(int)
    for grade in graded.values():
        if grade.judged:
            models[grade.model] += 1
    table = [[f"`{model}`", count, "igen" if served_by_judge_model(model) else "nem"]
             for model, count in sorted(models.items())]
    return [
        "## Bíráló: a bírálatot kiszolgáló modell", "",
        "A bírált sorok száma a választ kiszolgáló modell szerint. A szerveroldali tartalék "
        "által kiszolgált bírálat nem a bírálóé, ezért kimarad a bíráló minden arányából.", "",
        md_table(["Modell", "Bírálat", "A bíráló modellje"], table) if table
        else "Még nincs bírálat.", "",
    ]


def _outcome_section(grouped: dict[str, list[ResultRow]], configs: list[str],
                     graded: dict[RunKey, Grade]) -> list[str]:
    table = []
    for config in configs:
        rows = grouped[config]
        mine = [graded[r.key] for r in rows if r.key in graded]
        rated = [g for g in mine if served_by_judge(g)]
        scored = [g for g in rated if g.outcome_ok is not None]
        clusters: dict[str, list[float]] = defaultdict(list)
        for grade in scored:
            clusters[grade.key.scenario_id].append(1.0 if grade.outcome_ok else 0.0)
        table.append([config, len(rows), fmt_rate(sum(bool(g.outcome_ok) for g in scored),
                                                  len(scored)),
                      _interval(clusters), sum(not g.judged and g.outcome_ok is False
                                               for g in mine),
                      sum(not g.judged and g.outcome_ok is None for g in mine),
                      len(mine) - len(rated), len(rows) - len(mine)])
    return [
        "## Bíráló: kimeneti mérce (`outcome_ok`)", "",
        "Az egyetlen kimeneti mérce, amely minden konfigurációra értelmezett: a válasz nem "
        "ajánl kizárandó bejegyzést, ajánl elfogadható adatforrást, illetve kimondja, hogy nincs "
        "megfelelő forrás (amelyik a forgatókönyvre vonatkozik), és nem talál ki azonosítót "
        "(`no_invented_ids`). A bíráló modellje `" + JUDGE_MODEL + "`. A be nem fejezett futás "
        "modellhívás nélkül sikertelen. Azt a sort, amelynek válaszát a tartalékmodell "
        "révén a bíráló modellcsaládja írta, a bíráló nem pontozza, ezért külön számoljuk, és "
        "kimarad a nevezőből. A szerveroldali tartalék által kiszolgált bírálat sem a bírálóé, "
        "ezt is külön számoljuk, és kimarad. A régebbi válaszhoz tartozó (elavult) pontszám nem "
        "számít, az ilyen sor még nincs pontozva. Az intervallum forgatókönyvenként "
        "csoportosított bootstrap.", "",
        md_table(["Konfiguráció", "Sor", "`outcome_ok`", "95% intervallum",
                  "Be nem fejezett", "Nem bírált: a bíráló modellje írta",
                  "Más modell bírálta", "Még nincs pontszám"], table), "",
    ]


def _outcome_paired_section(grouped: dict[str, list[ResultRow]],
                            graded: dict[RunKey, Grade]) -> list[str]:
    def outcome(row: ResultRow) -> bool | None:
        grade = graded.get(row.key)
        return grade.outcome_ok if grade is not None else None

    table = _paired_table(grouped, outcome)
    return [
        "## Bíráló: párosított különbség", "",
        "Mint a `passed` párosított különbsége, az `outcome_ok` értékén, de minden "
        "összevetéssel (`evalkit.configs.PAIRED_COMPARISONS`), az egylövetű és a négylépcsős "
        "konfiguráció között is: az `outcome_ok` minden konfigurációra ugyanazt méri. Egy pár "
        "csak akkor számít, ha mindkét sornak van pontszáma.", "",
        md_table(_PAIRED_HEADERS, table) if table else "Nincs pár.", "",
        *_mode_notes(table),
    ]


def _claim_section(grouped: dict[str, list[ResultRow]], configs: list[str],
                   graded: dict[RunKey, Grade]) -> list[str]:
    table = []
    for claim in CLAIMS:
        cells: list[object] = [claim]
        for config in configs:
            judged = [g for r in grouped[config] if (g := graded.get(r.key)) is not None
                      and g.judged]
            values = [v for g in judged if (v := g.claims.get(claim)) is not None]
            cells.append(f"{fmt_rate(sum(values), len(values))}, {UNJUDGED}: "
                         f"{len(judged) - len(values)}")
        table.append(cells)
    return [
        "## Bíráló: állításonként", "",
        "Cellánként az igaz válaszok és a bírált sorok közül azok száma, amelyekre az állítás "
        f"vonatkozik. Ahol nem vonatkozik ({UNJUDGED}), ott a bíráló válasza nem számít.", "",
        md_table(["Állítás", *configs], table), "",
    ]


# The judge's claims and the programmatic checks of the same fact, with the relation that
# counts as agreement: recommending an excluded entry agrees with a failed `policy_excludes`.
_JUDGE_VS_CHECK: tuple[tuple[str, str, bool], ...] = (
    ("recommends_excluded", "policy_excludes", False),
    ("recommends_acceptable", "chain_complete", True),
)


def _judge_check_section(grouped: dict[str, list[ResultRow]], configs: list[str],
                         graded: dict[RunKey, Grade]) -> list[str]:
    table = []
    for config in configs:
        if config not in CONFIGS or CONFIGS[config].mode != "4stage":
            continue
        for claim, check, same in _JUDGE_VS_CHECK:
            pairs = [(v, c) for r in grouped[config] if (g := graded.get(r.key)) is not None
                     and (v := g.claims.get(claim)) is not None
                     and (c := r.checks.get(check)) is not None]
            agree = sum((v == c) == same for v, c in pairs)
            table.append([config, f"{claim} / {check}", fmt_rate(agree, len(pairs))])
    return [
        "## Bíráló és a kemény ellenőrzések egyezése", "",
        "A négylépcsős konfigurációkban ugyanazt a tényt a kód is ellenőrzi, ez a bíráló "
        "megbízhatóságának második, ingyenes mércéje. A `recommends_excluded` igaz értéke a "
        "`policy_excludes` hamis értékével egyezik, a `recommends_acceptable` a "
        "`chain_complete` azonos értékével. A `chain_complete` minden elvárt réteget néz, nem "
        "csak az adatforrást, ezért ott az eltérés nem feltétlenül a bíráló hibája. Csak azok "
        "a sorok számítanak, ahol mindkét érték megvan, a darabszám a nevező.", "",
        md_table(["Konfiguráció", "Állítás / ellenőrzés", "Egyezik"], table) if table
        else "Nincs négylépcsős sor.", "",
    ]


def _pilot_only_lines() -> list[str]:
    """One sentence per configuration of `CONFIGS` outside `PHASE_CONFIGS` (K4): measured in the
    pilot only, its rows are shown but it is not part of the repetitions."""
    lines = []
    for name, spec in CONFIGS.items():
        if name in PHASE_CONFIGS:
            continue
        what = (f" (az egylövetű ágens a `{spec.models.single_shot}` modellen)"
                if spec.mode == "single-shot" else "")
        lines += [f"A {name}{what} csak a próbafutásban futott: a sorai itt szerepelnek, de az "
                  "ismétléseknek nem része.", ""]
    return lines


def scenario_summary(store: RunStore, scenarios: Sequence[Scenario],
                     prices: Prices | None = None, grades: Sequence[Grade] | None = None) -> str:
    """`prices` (default: prices.json) prices the stored calls per stage. The judge sections
    are written only when `grades` are given."""
    prices = prices if prices is not None else load_prices()
    rows = store.rows()
    lines = [
        "# C blokk: forgatókönyvek", "",
        f"{len(scenarios)} forgatókönyv, {len(rows)} eredménysor és {len(store.errors())} "
        "hibasor. Minden szám a `results.jsonl` és az `errors.jsonl` soraiból készül.", "",
        *_pilot_only_lines(),
    ]
    if not rows:
        lines += ["Még nincs eredménysor.", ""]
    else:
        grouped, configs = _by_config(rows), _configs_of(rows)
        lines += _pass_section(grouped, configs)
        lines += _paired_section(grouped)
        lines += _check_section(grouped, configs)
        lines += _side_section(grouped, configs)
        lines += _token_section(grouped, configs, prices)
        if grades is not None:
            graded = _grades_by_key(rows, grades)
            rated = _rated(graded)
            lines += _outcome_section(grouped, configs, graded)
            lines += _outcome_paired_section(grouped, rated)
            lines += _claim_section(grouped, configs, rated)
            lines += _judge_check_section(grouped, configs, rated)
            lines += _model_section(graded)
    lines += _error_section(store)
    lines += _missing_fork_section(store)
    lines += _end_state_section(rows, scenarios)
    return "\n".join(lines)
