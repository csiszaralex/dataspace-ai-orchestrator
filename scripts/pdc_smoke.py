"""PDC-adatcsere füstteszt a `stub` és `pdc` compose-profil ellen (infra/pdc/README.md).

Alparancsok:
  gate       kézzel írt szerződés a szerződéskezelőben, csere a fogyasztói PDC-n, az eredmény a
             consumer-inboxban. Akkor sikeres, ha a cserén nincs `error`, és legalább egy rekord
             megérkezett.
  lifecycle  a catalog-stub tárgyalási életciklusa: tárgyalás, aláírás (a stub írja a
             szerződést), a szerződés visszaolvasása, csere a tárgyalás `exchange` mezőjének
             három URL-jével (rekordok várhatók), `POST /_expire`, majd újabb csere, amelyet a
             szolgáltató PDC a lejárt időablak miatt elutasít. A lejáratáskor a stub a
             közvetlenül írt szerződést `PUT /contracts/{id}` hívással módosítja; a script ezt a
             szerződés visszaolvasásával ellenőrzi. Utána a lekérésszám-korlát: új tárgyalás
             ugyanarra az ügyletre, aláírás, majd a tárgyalás `terms.maxAccess` értékének
             megfelelő számú csere (mind rekordokkal), és még egy, amelyet a szolgáltató PDC
             elutasít. Ha a `maxAccess` null, ez a rész kimarad, és a kimenet ezt jelzi.
  full       előbb `gate`, majd `lifecycle`, utána ugyanez a folyamat az MCP-szerveren át
             (`POST /mcp`): `start_negotiation`, aláírás a stub útvonalán (ahogy az orchestrator
             emberi művelete teszi, nem MCP-eszközzel), `get_negotiation`,
             `request_data_exchange`, `get_exchange_result` (`delivered`, a rekordszám annyi,
             amennyit a `tad-api` kiszolgál), `POST /_expire`, újabb csere (`denied`). A végén
             összesítő tábla a három szakasz minden lépésével, idővel és eredménnyel.

A portokat és a helyi fejlesztői kulcsokat a `docker compose ... config --format json` kimenetéből
olvassa, a `.env` fájlt nem nyitja meg. A kulcsokat soha nem írja ki: sem a kimenetbe, sem
hibaüzenetbe.
Csak a standard könyvtárat használja.

Futtatás (a repó gyökeréből, futó stack mellett): python scripts/pdc_smoke.py gate|lifecycle|full
"""

from __future__ import annotations

import argparse
import itertools
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ["docker", "compose", "--profile", "stub", "--profile", "pdc"]

# Azonosítók a catalog-stub seedjéből (apps/catalog-stub/seed/build_seed.py).
PROVIDER_PARTICIPANT = "aaaaaaaaaaaaaaaaaaaa0013"
PROVIDER_OFFERING = "dddddddddddddddddddd0011"
CONSUMER_PARTICIPANT = "aaaaaaaaaaaaaaaaaaaa0010"
CONSUMER_OFFERING = "dddddddddddddddddddd0023"
ECOSYSTEM = "ffffffffffffffffffff0001"
ECOSYSTEM_ORCHESTRATOR = "aaaaaaaaaaaaaaaaaaaa0001"

# Szolgáltatásonként a hoszt felől hívott útvonal, amely futó szolgáltatásnál választ ad.
PROBE_PATHS = {
    "catalog-stub": "/health",
    "tad-api": "/health",
    "consumer-inbox": "/health",
    "contract-manager": "/ping",
    "provider-pdc": "/",
    "consumer-pdc": "/",
}
# Az MCP-szerver (`full` alparancs). Profil nélküli szolgáltatás, ezért a compose-konfigban mindig
# szerepel; a `gate` és a `lifecycle` csak a portját olvassa ki, nem várja meg.
MCP_PROBE = {"mcp-server": "/health"}
# A `full` MCP-szakaszának eszközei. A `request_data_exchange` és a `get_exchange_result` csak akkor
# regisztrálódik, ha az MCP-szerver a PDC beállításaival indult (apps/mcp-server/src/server.ts,
# registerAllTools), ezt a `make dev-pdc` adja meg.
MCP_TOOLS = ("start_negotiation", "get_negotiation", "request_data_exchange", "get_exchange_result")
# A Streamable HTTP szállítás mindkét választípust elfogadó Accept fejlécet vár.
MCP_ACCEPT = "application/json, text/event-stream"
# A `get_exchange_result` egy hívásban legfeljebb ennyit vár (az eszköz felső korlátja 60 s).
MCP_WAIT_SECONDS = 20
# A csere még folyamatban van, amíg ezek egyikében áll: a connector DataExchangeStatusEnum értékei
# (src/utils/enums/dataExchangeStatusEnum.ts), ugyanazok, mint a PENDING_STATUSES halmaz
# az apps/mcp-server/src/pdc-client.ts fájlban. A sikeres végállapot az IMPORT_SUCCESS, de a sikert
# nem ez dönti el: elutasított csere is IMPORT_SUCCESS lesz, csak `error` mezővel
# (mérve: docs/pdc-adatcsere.md, M6).
IN_PROGRESS = {"PENDING", "EXPORT_SUCCESS"}
LOG_TAIL = 40

POLICY_DESCRIPTION = "CAN use data without any restrictions"
# Az elutasított csere ismertetőjele a PDC csererekordjában (mérve: docs/pdc-adatcsere.md, M6).
POLICY_DENIAL = "The policies can't be verified"


class StepError(Exception):
    """Elbukott elvárás: az üzenet mellett azok a szolgáltatások, amelyek naplója számít."""

    def __init__(self, message: str, services: list[str] | None = None, detail: Any = None) -> None:
        super().__init__(message)
        self.services = services or []
        self.detail = detail


@dataclass(frozen=True)
class Stack:
    """A futó stack hoszt felőli címei és a compose-ból kiolvasott helyi fejlesztői kulcsok.

    A kulcsmezők `repr=False`: egy véletlen kiírás sem mutatja meg őket.
    """

    ports: dict[str, int]
    catalog_uri: str  # a PDC-k hálón belüli catalogUri értéke, perjellel a végén
    contract_uri: str  # a PDC-k hálón belüli contractUri értéke, perjellel a végén
    consumer_service_key: str = field(repr=False)
    consumer_secret_key: str = field(repr=False)
    catalog_key: str = field(repr=False)

    def local(self, service: str, path: str) -> str:
        # 127.0.0.1 és nem localhost: Windowson a localhost az IPv6 és az IPv4 címet is
        # végigpróbálja, és mindkét elutasított kapcsolat kb. 2 s. Mérve, hat leállított
        # szolgáltatásra egy kör: localhost 24,5 s, 127.0.0.1 12,2 s.
        return f"http://127.0.0.1:{self.ports[service]}{path}"

    def catalog_url(self, kind: str, id: str) -> str:
        # ugyanaz az alak, mint a stub sd_url függvényéé
        # (apps/catalog-stub/src/catalog_stub/self_description.py)
        return f"{self.catalog_uri}catalog/{kind}/{id}"

    def contract_url(self, contract_id: str) -> str:
        return f"{self.contract_uri}contracts/{contract_id}"


# --- compose és HTTP segédek -----------------------------------------------------------------


def _with_slash(url: str) -> str:
    return url if url.endswith("/") else url + "/"


def read_stack() -> Stack:
    """A compose-konfigból csak a portokat és a három szükséges kulcsot veszi ki."""
    proc = subprocess.run(
        [*COMPOSE, "config", "--format", "json"],
        cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        # A kimenet a renderelt konfigot tartalmazhatja, ezért nem idézzük.
        raise StepError(
            f"docker compose config failed (exit {proc.returncode}); "
            f"run `{' '.join(COMPOSE)} config --quiet` to see why"
        )
    services = json.loads(proc.stdout)["services"]
    wanted = {**PROBE_PATHS, **MCP_PROBE}
    missing = [s for s in wanted if s not in services]
    if missing:
        raise StepError(f"services missing from the compose config: {', '.join(missing)}")

    ports: dict[str, int] = {}
    for name in wanted:
        ports_of = services[name].get("ports", [])
        published = [p.get("published") for p in ports_of if p.get("published")]
        if not published:
            raise StepError(f"service {name} publishes no port")
        ports[name] = int(published[0])

    consumer_env = services["consumer-pdc"].get("environment") or {}
    contract_env = services["contract-manager"].get("environment") or {}
    needed = {
        "consumer-pdc": (
            "PDC_SERVICE_KEY", "PDC_SECRET_KEY", "PDC_CATALOG_URI", "PDC_CONTRACT_URI",
        ),
        "contract-manager": ("CATALOG_AUTHORIZATION_KEY",),
    }
    for name, keys in needed.items():
        env = consumer_env if name == "consumer-pdc" else contract_env
        absent = [k for k in keys if not env.get(k)]
        if absent:
            raise StepError(f"service {name} has no value for: {', '.join(absent)}")

    return Stack(
        ports=ports,
        catalog_uri=_with_slash(consumer_env["PDC_CATALOG_URI"]),
        contract_uri=_with_slash(consumer_env["PDC_CONTRACT_URI"]),
        consumer_service_key=consumer_env["PDC_SERVICE_KEY"],
        consumer_secret_key=consumer_env["PDC_SECRET_KEY"],
        catalog_key=contract_env["CATALOG_AUTHORIZATION_KEY"],
    )


def http_json(
    method: str,
    url: str,
    body: Any = None,
    *,
    token: str | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30,
) -> tuple[int, Any]:
    """JSON-kérés. Visszaad: (HTTP-státusz, értelmezett törzs vagy szöveg); 0, ha nincs kapcsolat.

    A kérés fejléceit (token, kulcs) semmilyen ágon nem adja vissza.
    """
    # A szerződéskezelő pontosan "application/json" Content-Type-ot vár (charset nélkül).
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    if headers:
        h.update(headers)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, _parse(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, _parse(e.read())
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        reason = getattr(e, "reason", e)
        return 0, f"no response: {reason}"


def _parse(raw: bytes) -> Any:
    try:
        return json.loads(raw or b"null")
    except ValueError:
        return raw.decode("utf-8", errors="replace")


def short(value: Any, limit: int = 600) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + "..."


def content(body: Any) -> Any:
    """A PDC válaszai {timestamp, code, content} burokban jönnek."""
    return body.get("content") if isinstance(body, dict) else None


def compose_logs(services: list[str], tail: int = LOG_TAIL) -> str:
    proc = subprocess.run(
        [*COMPOSE, "logs", "--no-color", "--tail", str(tail), *services],
        cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return proc.stdout + (proc.stderr if proc.returncode != 0 else "")


def poll(check: Callable[[], Any], timeout: float, interval: float = 2.0) -> Any:
    """`check` addig fut, amíg nem ad nem-None értéket, legfeljebb `timeout` másodpercig."""
    deadline = time.monotonic() + timeout
    while True:
        result = check()
        if result is not None or time.monotonic() >= deadline:
            return result
        time.sleep(interval)


# --- lépések (a `lifecycle` és a későbbi `full` alparancs is ezeket hívja) -------------------


def wait_for_services(stack: Stack, timeout: float, paths: dict[str, str] = PROBE_PATHS) -> None:
    pending = dict(paths)

    def check() -> bool | None:
        for name, path in list(pending.items()):
            status, _ = http_json("GET", stack.local(name, path), timeout=5)
            if 0 < status < 500:
                del pending[name]
        return True if not pending else None

    if poll(check, timeout) is None:
        names = sorted(pending)
        raise StepError(f"no answer within {timeout:.0f} s from: {', '.join(names)}", names)


def contract_body(stack: Stack) -> dict[str, Any]:
    """A kézzel írt szerződés törzse a mért alakban (docs/pdc-adatcsere.md, M3), a stub
    contract_body függvényével (apps/catalog-stub/src/catalog_stub/negotiation.py) azonos
    szerkezetben. A szolgáltatói policy itt feltétel nélküli `use` engedély."""
    provider_offering = stack.catalog_url("serviceofferings", PROVIDER_OFFERING)
    consumer_offering = stack.catalog_url("serviceofferings", CONSUMER_OFFERING)

    def use_policy(target: str) -> dict[str, Any]:
        return {
            "description": POLICY_DESCRIPTION,
            "permission": [{"action": "use", "target": target, "constraint": []}],
        }

    return {"contract": {
        "ecosystem": stack.catalog_url("ecosystems", ECOSYSTEM),
        "orchestrator": stack.catalog_url("participants", ECOSYSTEM_ORCHESTRATOR),
        "serviceOfferings": [
            {"participant": stack.catalog_url("participants", PROVIDER_PARTICIPANT),
             "serviceOffering": provider_offering,
             "policies": [use_policy(provider_offering)]},
            {"participant": stack.catalog_url("participants", CONSUMER_PARTICIPANT),
             "serviceOffering": consumer_offering,
             "policies": [use_policy(consumer_offering)]},
        ],
    }}


def create_contract(stack: Stack, body: dict[str, Any]) -> str:
    status, resp = http_json(
        "POST", stack.local("contract-manager", "/contracts"), body,
        headers={"x-ptx-catalog-key": stack.catalog_key},
    )
    contract_id = resp.get("_id") if isinstance(resp, dict) else None
    if status not in (200, 201) or not contract_id:
        raise StepError(
            f"contract manager POST /contracts answered {status}: {short(resp)}",
            ["contract-manager"],
        )
    return str(contract_id)


def login(stack: Stack) -> str:
    status, resp = http_json(
        "POST", stack.local("consumer-pdc", "/login"),
        {"serviceKey": stack.consumer_service_key, "secretKey": stack.consumer_secret_key},
    )
    payload = content(resp)
    token = payload.get("token") if isinstance(payload, dict) else None
    if status != 200 or not token:
        # A válasz törzsét nem idézzük: a PDC a belépésnél tokent ad vissza.
        raise StepError(
            f"consumer PDC POST /login answered {status} without a token", ["consumer-pdc"]
        )
    return str(token)


def trigger_exchange(stack: Stack, token: str, contract_id: str) -> str:
    """A kapu cseréje: a három URL-t a kézzel írt szerződéshez itt állítjuk össze."""
    return trigger_exchange_with(stack, token, {
        "contract": stack.contract_url(contract_id),
        "purposeId": stack.catalog_url("serviceofferings", CONSUMER_OFFERING),
        "resourceId": stack.catalog_url("serviceofferings", PROVIDER_OFFERING),
    })


def trigger_exchange_with(stack: Stack, token: str, body: dict[str, Any]) -> str:
    """A csere indítása `{contract, purposeId, resourceId}` törzzsel. A PDC legfeljebb az
    EXCHANGE_TIMEOUT idejéig (alapérték 30 s) blokkol, és sikertelen cserénél is 200-zal válaszol,
    ezért itt csak a csere azonosítóját várjuk."""
    status, resp = http_json(
        "POST", stack.local("consumer-pdc", "/consumer/exchange"), body, token=token, timeout=120,
    )
    payload = content(resp)
    exchange = payload.get("dataExchange") if isinstance(payload, dict) else None
    exchange_id = exchange.get("_id") if isinstance(exchange, dict) else None
    if status != 200 or not exchange_id:
        raise StepError(
            f"consumer PDC POST /consumer/exchange answered {status}: {short(resp)}",
            ["consumer-pdc", "provider-pdc", "contract-manager", "catalog-stub"],
        )
    return str(exchange_id)


def find_exchange(stack: Stack, exchange_id: str) -> dict[str, Any] | None:
    status, resp = http_json("GET", stack.local("consumer-pdc", "/dataexchanges"))
    items = content(resp) if status == 200 else None
    if not isinstance(items, list):
        return None
    return next((x for x in items if isinstance(x, dict) and x.get("_id") == exchange_id), None)


def wait_for_exchange(stack: Stack, exchange_id: str, timeout: float) -> dict[str, Any]:
    last: dict[str, Any] = {}

    def check() -> dict[str, Any] | None:
        record = find_exchange(stack, exchange_id)
        if record is not None:
            last.update(record)
            if record.get("status") not in IN_PROGRESS:
                return record
        return None

    record = poll(check, timeout)
    if record is None:
        raise StepError(
            f"exchange {exchange_id} still {last.get('status', 'not listed')} "
            f"after {timeout:.0f} s",
            ["consumer-pdc", "provider-pdc"], detail=last.get("error"),
        )
    return record


def read_inbox(stack: Stack, exchange_id: str, timeout: float) -> dict[str, Any] | None:
    def check() -> dict[str, Any] | None:
        status, resp = http_json("GET", stack.local("consumer-inbox", f"/inbox/{exchange_id}"))
        return resp if status == 200 and isinstance(resp, dict) else None

    return poll(check, timeout, interval=1.0)


# --- alparancsok ------------------------------------------------------------------------------


@dataclass
class Step:
    phase: str
    label: str
    seconds: float
    result: str  # "ok", a `describe` által adott rövid szöveg, vagy "FAIL"


class Timer:
    """Egy szakasz (alparancs) lépései: időtartam és eredmény lépésenként."""

    def __init__(self, phase: str = "") -> None:
        self.phase = phase
        self.steps: list[Step] = []

    def run(
        self, label: str, fn: Callable[[], Any], describe: Callable[[Any], str] | None = None
    ) -> Any:
        start = time.monotonic()
        result = "FAIL"
        try:
            value = fn()
            result = describe(value) if describe else "ok"
            return value
        finally:
            self.steps.append(Step(self.phase, label, time.monotonic() - start, result))
            print(f"  {label}: {self.steps[-1].seconds:.1f} s", flush=True)

    def report(self) -> None:
        print("durations: " + ", ".join(f"{s.label} {s.seconds:.1f} s" for s in self.steps))


def run_gate(args: argparse.Namespace, t: Timer | None = None) -> None:
    t = t or Timer("gate")
    stack = t.run("1 read compose config", read_stack)
    t.run("1 services answer", lambda: wait_for_services(stack, args.wait))
    contract_id = t.run("2 write contract", lambda: create_contract(stack, contract_body(stack)))
    print(f"  contract: {stack.contract_url(contract_id)}")
    token = t.run("3 consumer PDC login", lambda: login(stack))
    exchange_id = t.run("3 trigger exchange", lambda: trigger_exchange(stack, token, contract_id))
    print(f"  dataExchangeId: {exchange_id}")
    record = t.run(
        "4 exchange settles", lambda: wait_for_exchange(stack, exchange_id, args.exchange_timeout)
    )
    print(f"  exchange status: {record.get('status')}")
    summary = t.run("5 read inbox", lambda: read_inbox(stack, exchange_id, args.inbox_timeout))
    received = expect_records(exchange_id, record, summary)
    print(f"PASS recordCount={received['recordCount']} byteSize={received.get('byteSize')}")
    print(f"  sample: {short(received.get('sample'), 300)}")
    t.report()


def expect_records(
    exchange_id: str, record: dict[str, Any], summary: dict[str, Any] | None
) -> dict[str, Any]:
    """Sikeres csere: nincs `error`, és az inboxba legalább egy rekord érkezett (nem a státusz).

    Visszaadja az inbox-összegzést.
    """
    error = record.get("error")
    if error:
        raise StepError(
            f"exchange {exchange_id} ended {record.get('status')} with an error",
            ["consumer-pdc", "provider-pdc", "tad-api", "consumer-inbox"], detail=error,
        )
    if summary is None:
        raise StepError(
            f"consumer-inbox has no entry for {exchange_id}",
            ["consumer-pdc", "provider-pdc", "consumer-inbox"],
        )
    count = summary.get("recordCount")
    if not isinstance(count, int) or count < 1:
        raise StepError(
            f"consumer-inbox entry for {exchange_id} has recordCount {count!r}",
            ["consumer-pdc", "provider-pdc", "tad-api", "consumer-inbox"], detail=summary,
        )
    return summary


def expect_denial(
    exchange_id: str, record: dict[str, Any], summary: dict[str, Any] | None, cause: str
) -> None:
    """Elutasított csere (docs/pdc-adatcsere.md, M6): a státusz ugyanúgy IMPORT_SUCCESS, a
    különbség az `error.message` és az, hogy az inbox csak csonkot kap, rekordszám nélkül.
    A `cause` csak a hibaüzenetbe kerül (például "after _expire")."""
    error = record.get("error")
    message = error.get("message") if isinstance(error, dict) else None
    if message != POLICY_DENIAL:
        raise StepError(
            f"exchange {exchange_id} {cause}: expected error.message {POLICY_DENIAL!r}, "
            f"got {message!r} (status {record.get('status')})",
            ["consumer-pdc", "provider-pdc", "contract-manager"], detail=error,
        )
    if summary is None:
        raise StepError(
            f"consumer-inbox has no entry for the denied exchange {exchange_id}",
            ["consumer-pdc", "consumer-inbox"],
        )
    if summary.get("recordCount") is not None:
        raise StepError(
            f"consumer-inbox entry for the denied exchange {exchange_id} has recordCount "
            f"{summary.get('recordCount')!r}, expected null",
            ["consumer-pdc", "provider-pdc", "consumer-inbox"], detail=summary,
        )


# --- a lifecycle alparancs lépései: a tárgyalás a catalog-stubon át -----------------------------

LIFECYCLE_BODY = {
    "provider": PROVIDER_PARTICIPANT,
    "consumer": CONSUMER_PARTICIPANT,
    "providerServiceOffering": PROVIDER_OFFERING,
    "consumerServiceOffering": CONSUMER_OFFERING,
    "purpose": "L&D",
}


def stub_call(stack: Stack, method: str, path: str, body: Any = None) -> dict[str, Any]:
    status, resp = http_json(method, stack.local("catalog-stub", path), body)
    if status != 200 or not isinstance(resp, dict):
        raise StepError(
            f"catalog-stub {method} {path} answered {status}: {short(resp)}",
            ["catalog-stub", "contract-manager"],
        )
    return resp


def contract_id_of(negotiation: dict[str, Any]) -> str:
    """A szerződés azonosítója a tárgyalás `contract` URL-jének utolsó szakasza."""
    return str(negotiation.get("contract") or "").rstrip("/").rsplit("/", 1)[-1]


def read_contract(stack: Stack, contract_id: str) -> dict[str, Any]:
    status, resp = http_json(
        "GET", stack.local("contract-manager", f"/contracts/{contract_id}"),
        headers={"x-ptx-catalog-key": stack.catalog_key},
    )
    if status != 200 or not isinstance(resp, dict):
        raise StepError(
            f"contract manager GET /contracts/{contract_id} answered {status}: {short(resp)}",
            ["contract-manager"],
        )
    # A visszaolvasás alakját nem mértük: burkolt (`contract`) és csupasz választ is elfogadunk.
    inner = resp.get("contract")
    return inner if isinstance(inner, dict) else resp


def window_of(contract: dict[str, Any]) -> tuple[str | None, str | None]:
    """A szolgáltatói ajánlat első `use` engedélyének `gt` és `lt` `dateTime` megkötése."""
    offerings = contract.get("serviceOfferings") or [{}]
    for policy in offerings[0].get("policies") or []:
        for permission in policy.get("permission") or []:
            if permission.get("action") != "use":
                continue
            bounds = {c.get("operator"): c.get("rightOperand")
                      for c in permission.get("constraint") or []
                      if c.get("leftOperand") == "dateTime"}
            return bounds.get("gt"), bounds.get("lt")
    return None, None


def count_limit_of(contract: dict[str, Any]) -> Any:
    """A szolgáltatói ajánlat első `use` engedélyének `count` megkötése (`lt` jobb oldala), vagy
    None. Az alak a stub count_constraint függvényéé
    (apps/catalog-stub/src/catalog_stub/negotiation.py)."""
    offerings = contract.get("serviceOfferings") or [{}]
    for policy in offerings[0].get("policies") or []:
        for permission in policy.get("permission") or []:
            if permission.get("action") != "use":
                continue
            limits = [c.get("rightOperand") for c in permission.get("constraint") or []
                      if c.get("leftOperand") == "count" and c.get("operator") == "lt"]
            return limits[0] if limits else None
    return None


def _without_ids(value: Any) -> Any:
    """Másolat a `_id` kulcsok nélkül: a szerződéskezelő tárolás közben adhat ilyet az elemeknek."""
    if isinstance(value, dict):
        return {k: _without_ids(v) for k, v in value.items() if k != "_id"}
    if isinstance(value, list):
        return [_without_ids(v) for v in value]
    return value


def prohibitions_of(policies: list[dict[str, Any]]) -> list[Any]:
    """Policynként a `prohibition` lista, `_id` kulcsok nélkül."""
    return [_without_ids(p.get("prohibition") or []) for p in policies]


def check_contract(contract: dict[str, Any], negotiation: dict[str, Any]) -> None:
    exchange = negotiation["exchange"]
    offerings = [so.get("serviceOffering") for so in contract.get("serviceOfferings") or []]
    expected = [exchange["resourceId"], exchange["purposeId"]]
    if offerings != expected:
        raise StepError(
            f"contract serviceOfferings are {offerings}, expected {expected}", ["contract-manager"]
        )
    terms = negotiation["terms"]
    window = window_of(contract)
    if window != (terms["validFrom"], terms["validUntil"]):
        raise StepError(
            f"contract dateTime window is {window}, expected "
            f"{(terms['validFrom'], terms['validUntil'])}",
            ["contract-manager", "catalog-stub"], detail=contract.get("serviceOfferings"),
        )
    limit = count_limit_of(contract)
    if limit != terms.get("maxAccess"):
        raise StepError(
            f"contract count limit is {limit!r}, expected {terms.get('maxAccess')!r}",
            ["contract-manager", "catalog-stub"], detail=contract.get("serviceOfferings"),
        )
    # docs/pdc-adatcsere.md, M7: a szolgáltatói ajánlat tiltásai változatlanul a szerződésben.
    expected_prohibitions = prohibitions_of(terms["policies"])
    if not any(expected_prohibitions):
        raise StepError("the negotiated terms carry no prohibition, M7 cannot be checked",
                        ["catalog-stub"], detail=terms["policies"])
    stored_policies = ((contract.get("serviceOfferings") or [{}])[0].get("policies")) or []
    stored_prohibitions = prohibitions_of(stored_policies)
    if stored_prohibitions != expected_prohibitions:
        raise StepError(
            f"contract prohibitions are {short(stored_prohibitions)}, expected "
            f"{short(expected_prohibitions)}",
            ["contract-manager", "catalog-stub"], detail=contract.get("serviceOfferings"),
        )


def run_exchange(
    stack: Stack, t: Timer, label: str, token: str, exchange: dict[str, Any],
    args: argparse.Namespace,
) -> tuple[str, dict[str, Any], dict[str, Any] | None]:
    exchange_id = t.run(f"{label} trigger exchange",
                        lambda: trigger_exchange_with(stack, token, exchange))
    print(f"  dataExchangeId: {exchange_id}")
    record = t.run(f"{label} exchange settles",
                   lambda: wait_for_exchange(stack, exchange_id, args.exchange_timeout))
    print(f"  exchange status: {record.get('status')}")
    summary = t.run(f"{label} read inbox",
                    lambda: read_inbox(stack, exchange_id, args.inbox_timeout))
    return exchange_id, record, summary


def negotiate_and_sign(stack: Stack, t: Timer, negotiate: str, sign: str) -> dict[str, Any]:
    """Tárgyalás a stubon és aláírás; a `negotiate` és a `sign` a két lépés címkéje."""
    neg = t.run(negotiate, lambda: stub_call(stack, "POST", "/v1/negotiation", LIFECYCLE_BODY))
    print(f"  negotiation: {neg.get('_id')} {neg.get('negotiationStatus')}")
    if neg.get("negotiationStatus") != "SignatureReady":
        raise StepError(
            f"negotiation is {neg.get('negotiationStatus')}, expected SignatureReady: "
            f"{neg.get('notExchangeableReason')}",
            ["catalog-stub"],
        )
    neg_id = str(neg["_id"])

    signed = t.run(sign, lambda: stub_call(
        stack, "PUT", f"/v1/negotiation/{neg_id}/sign",
        {"party": "consumer", "signer": "pdc_smoke"},
    ))
    if signed.get("negotiationStatus") != "Signed" or not signed.get("exchange"):
        raise StepError(f"sign answered {short(signed)}", ["catalog-stub"])
    print(f"  contract: {signed.get('contract')}")
    return signed


def run_count_limit(
    stack: Stack, t: Timer, token: str, args: argparse.Namespace
) -> int | None:
    """A lekérésszám-korlát: új tárgyalás és szerződés, `maxAccess` sikeres csere, majd egy
    elutasított. Visszaadja a korlátot, vagy None-t, ha a tárgyalásban nincs korlát."""
    signed = negotiate_and_sign(stack, t, "9 negotiate again", "9 sign")
    contract = t.run("9 read contract", lambda: read_contract(stack, contract_id_of(signed)))
    check_contract(contract, signed)
    limit = signed["terms"].get("maxAccess")
    print(f"  contract count limit: {count_limit_of(contract)!r}")
    if limit is None:
        print("  SKIP count limit: terms.maxAccess is null (STUB_CONTRACT_MAX_ACCESS empty or 0)")
        return None
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise StepError(f"terms.maxAccess is {limit!r}, expected a positive integer or null",
                        ["catalog-stub"])

    for n in range(1, limit + 1):
        exchange_id, record, summary = run_exchange(
            stack, t, f"10.{n}", token, signed["exchange"], args)
        count = expect_records(exchange_id, record, summary)["recordCount"]
        print(f"  allowed exchange {n} of {limit}: recordCount={count}")

    over_id, record, summary = run_exchange(stack, t, "11", token, signed["exchange"], args)
    expect_denial(over_id, record, summary, f"after {limit} exchanges (maxAccess {limit})")
    print(f"  denied exchange {limit + 1}: status={record.get('status')} "
          f"error.message={POLICY_DENIAL!r} recordCount=None")
    return limit


def run_lifecycle(args: argparse.Namespace, t: Timer | None = None) -> None:
    t = t or Timer("lifecycle")
    stack = t.run("1 read compose config", read_stack)
    t.run("1 services answer", lambda: wait_for_services(stack, args.wait))
    t.run("2 reset stub", lambda: stub_call(stack, "POST", "/_reset"))

    signed = negotiate_and_sign(stack, t, "3 negotiate", "4 sign")
    neg_id = str(signed["_id"])
    contract_id = contract_id_of(signed)

    contract = t.run("5 read contract", lambda: read_contract(stack, contract_id))
    check_contract(contract, signed)
    print(f"  contract window: {window_of(contract)}")

    token = t.run("6 consumer PDC login", lambda: login(stack))
    first_id, record, summary = run_exchange(stack, t, "6", token, signed["exchange"], args)
    count = expect_records(first_id, record, summary)["recordCount"]
    print(f"  allowed exchange: recordCount={count}")

    expired = t.run("7 expire", lambda: stub_call(stack, "POST", f"/_expire/{neg_id}"))
    contract = t.run("7 read contract", lambda: read_contract(stack, contract_id_of(expired)))
    check_contract(contract, expired)
    print(f"  contract window after _expire: {window_of(contract)}")

    second_id, record, summary = run_exchange(stack, t, "8", token, expired["exchange"], args)
    expect_denial(second_id, record, summary, "after _expire")
    print(f"  denied exchange: status={record.get('status')} error.message={POLICY_DENIAL!r} "
          "recordCount=None")

    # A lejárt szerződés nem blokkolja az új tárgyalást (apps/catalog-stub/README.md,
    # „A tárgyalás életciklusa”), így a korlát friss szerződésen mérhető.
    limit = run_count_limit(stack, t, token, args)
    count_text = (f"{limit} allowed then denied by the count limit" if limit is not None
                  else "count limit skipped (maxAccess null)")
    print(f"PASS lifecycle: allowed recordCount={count}, denied after _expire; "
          f"the stub changed the contract with PUT /contracts/{{id}}; {count_text}")
    t.report()


# --- a full alparancs: ugyanez a folyamat az MCP-szerveren át -----------------------------------

_rpc_ids = itertools.count(1)
MCP_SERVICES = ["mcp-server", "catalog-stub", "consumer-pdc", "consumer-inbox"]


def _rpc_message(raw: bytes, content_type: str) -> Any:
    """A JSON-RPC válasz: sima JSON, vagy SSE-folyam, amelynek egy `data:` sora hordozza."""
    if "text/event-stream" not in content_type:
        return _parse(raw)
    for line in raw.decode("utf-8", errors="replace").splitlines():
        if not line.startswith("data:"):
            continue
        message = _parse(line[len("data:"):].strip().encode("utf-8"))
        if isinstance(message, dict) and ("result" in message or "error" in message):
            return message
    return None


def mcp_rpc(stack: Stack, method: str, params: dict[str, Any], timeout: float = 60) -> Any:
    """Egy JSON-RPC kérés az MCP-szerver `POST /mcp` végpontjára; a `result` mezőt adja vissza.

    A szerver állapotmentes (apps/mcp-server/src/index.ts: `sessionIdGenerator: undefined`,
    kérésenként új szerver), ezért munkamenet és `initialize` nélkül is hívható.
    """
    body = {"jsonrpc": "2.0", "id": next(_rpc_ids), "method": method, "params": params}
    req = urllib.request.Request(
        stack.local("mcp-server", "/mcp"), data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "Accept": MCP_ACCEPT},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            message = _rpc_message(resp.read(), resp.headers.get("Content-Type", ""))
    except urllib.error.HTTPError as e:
        raise StepError(
            f"mcp-server {method} answered HTTP {e.code}: {short(_parse(e.read()))}", MCP_SERVICES
        ) from None
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        reason = getattr(e, "reason", e)
        raise StepError(f"mcp-server {method}: no response: {reason}", MCP_SERVICES) from None
    if not isinstance(message, dict):
        raise StepError(f"mcp-server {method} answered no JSON-RPC message", MCP_SERVICES)
    if "error" in message:
        raise StepError(f"mcp-server {method} answered {short(message['error'])}", MCP_SERVICES)
    return message.get("result")


def mcp_tool(stack: Stack, name: str, arguments: dict[str, Any], timeout: float = 60) -> Any:
    """Eszközhívás (`tools/call`). Az eredmény a `content[0].text` JSON-szövege; `isError` esetén
    StepError az eszköz hibaüzenetével."""
    result = mcp_rpc(stack, "tools/call", {"name": name, "arguments": arguments}, timeout)
    items = result.get("content") if isinstance(result, dict) else None
    first = items[0] if isinstance(items, list) and items else None
    text = first.get("text") if isinstance(first, dict) else None
    if not isinstance(text, str):
        raise StepError(f"MCP tool {name} answered without text content: {short(result)}",
                        MCP_SERVICES)
    if result.get("isError"):
        raise StepError(f"MCP tool {name} answered an error: {short(text)}", MCP_SERVICES)
    return _parse(text.encode("utf-8"))


def check_mcp_tools(stack: Stack) -> list[str]:
    result = mcp_rpc(stack, "tools/list", {})
    tools = result.get("tools") if isinstance(result, dict) else None
    names = [str(x.get("name")) for x in tools or [] if isinstance(x, dict)]
    absent = [n for n in MCP_TOOLS if n not in names]
    if absent:
        raise StepError(
            f"the MCP server does not offer {', '.join(absent)}. Start the stack with "
            "`make dev-pdc`: it sets CATALOG_API_URL, CATALOG_WRITE_ENABLED, "
            "PIPELINE_EXECUTE_ALLOWED, CONTRACT_MANAGER_URL, CONSUMER_PDC_URL and "
            "CONSUMER_INBOX_URL (infra/pdc/README.md)",
            ["mcp-server"],
        )
    return names


def provider_record_count(stack: Stack) -> int:
    """Ennyi rekordot ad a szolgáltató adat-API-ja azon a címen, amelyet a seed a TAD
    adaterőforrás `representation` mezőjébe ír (TAD_REPRESENTATION_URL,
    apps/catalog-stub/seed/build_seed.py): ez a sikeres csere elvárt rekordszáma."""
    status, resp = http_json("GET", stack.local("tad-api", "/v1/courses?lang=hu"), timeout=60)
    if status != 200 or not isinstance(resp, list):
        raise StepError(f"tad-api GET /v1/courses?lang=hu answered {status}: {short(resp)}",
                        ["tad-api"])
    return len(resp)


def expect_status(negotiation: Any, expected: str, source: str) -> dict[str, Any]:
    status = negotiation.get("negotiationStatus") if isinstance(negotiation, dict) else None
    if status != expected:
        reason = negotiation.get("notExchangeableReason") if isinstance(negotiation, dict) else None
        raise StepError(f"{source}: negotiation is {status}, expected {expected} ({reason})",
                        MCP_SERVICES, detail=negotiation)
    return negotiation


def request_exchange(stack: Stack, negotiation_id: str) -> str:
    # A PDC a cserét a saját időkorlátjáig blokkolhatja, az MCP-szerver PDC_TIMEOUT_MS-ig vár.
    answer = mcp_tool(stack, "request_data_exchange", {"negotiationId": negotiation_id},
                      timeout=120)
    exchange_id = answer.get("dataExchangeId") if isinstance(answer, dict) else None
    if not exchange_id:
        raise StepError(f"request_data_exchange answered {short(answer)}", MCP_SERVICES)
    return str(exchange_id)


def exchange_result(stack: Stack, exchange_id: str, timeout: float) -> dict[str, Any]:
    """`get_exchange_result`, amíg a verdikt `pending`, legfeljebb `timeout` másodpercig."""
    deadline = time.monotonic() + timeout
    while True:
        wait = max(0, min(MCP_WAIT_SECONDS, int(deadline - time.monotonic())))
        result = mcp_tool(stack, "get_exchange_result",
                          {"dataExchangeId": exchange_id, "waitSeconds": wait}, timeout=wait + 60)
        if not isinstance(result, dict):
            raise StepError(f"get_exchange_result answered {short(result)}", MCP_SERVICES)
        if result.get("verdict") != "pending" or time.monotonic() >= deadline:
            return result


def expect_verdict(
    result: dict[str, Any], verdict: str, record_count: int | None
) -> dict[str, Any]:
    if result.get("verdict") != verdict or result.get("recordCount") != record_count:
        raise StepError(
            f"get_exchange_result: verdict {result.get('verdict')!r} with recordCount "
            f"{result.get('recordCount')!r}, expected {verdict!r} with {record_count!r}",
            MCP_SERVICES + ["provider-pdc", "tad-api"], detail=result,
        )
    return result


def verdict_text(result: dict[str, Any]) -> str:
    return f"{result.get('verdict')} recordCount={result.get('recordCount')}"


def run_mcp(args: argparse.Namespace, t: Timer | None = None) -> None:
    t = t or Timer("mcp")
    stack = t.run("1 read compose config", read_stack)
    t.run("1 MCP server answers", lambda: wait_for_services(stack, args.wait, MCP_PROBE))
    t.run("2 MCP tools", lambda: check_mcp_tools(stack), lambda names: f"{len(names)} tools")
    t.run("2 reset stub", lambda: stub_call(stack, "POST", "/_reset"))
    expected = t.run("2 provider records", lambda: provider_record_count(stack), str)
    print(f"  tad-api serves {expected} records")

    neg = t.run("3 start_negotiation", lambda: expect_status(mcp_tool(stack, "start_negotiation", {
        "offeringId": PROVIDER_OFFERING,
        "consumerId": CONSUMER_PARTICIPANT,
        "purpose": "L&D",
        "consumerOfferingId": CONSUMER_OFFERING,
    }), "SignatureReady", "start_negotiation"), lambda n: n["negotiationStatus"])
    neg_id = str(neg["_id"])
    print(f"  negotiation: {neg_id} reused={bool(neg.get('reused'))}")

    # Az aláírás emberi művelet, nem MCP-eszköz: az orchestrator POST /jobs/{id}/sign végpontja
    # (human_actions.sign_negotiation) pontosan ezt a stub-útvonalat hívja ezzel a törzzsel.
    t.run("4 sign (stub route, not MCP)", lambda: expect_status(stub_call(
        stack, "PUT", f"/v1/negotiation/{neg_id}/sign",
        {"party": "consumer", "signer": "pdc_smoke full"},
    ), "Signed", "sign"), lambda n: n["negotiationStatus"])

    signed = t.run("5 get_negotiation", lambda: expect_status(
        mcp_tool(stack, "get_negotiation", {"negotiationId": neg_id}), "Signed", "get_negotiation",
    ), lambda n: n["negotiationStatus"])
    print(f"  contract: {signed.get('contract')}")

    first_id = t.run("6 request_data_exchange", lambda: request_exchange(stack, neg_id))
    print(f"  dataExchangeId: {first_id}")
    delivered = t.run("6 get_exchange_result", lambda: expect_verdict(
        exchange_result(stack, first_id, args.exchange_timeout), "delivered", expected,
    ), verdict_text)
    print(f"  delivered: recordCount={delivered.get('recordCount')} "
          f"byteSize={delivered.get('byteSize')} pdcStatus={delivered.get('pdcStatus')}")
    print(f"  sample: {short(delivered.get('sample'), 300)}")

    t.run("7 expire", lambda: stub_call(stack, "POST", f"/_expire/{neg_id}"),
          lambda n: f"validUntil={(n.get('terms') or {}).get('validUntil')}")

    second_id = t.run("8 request_data_exchange", lambda: request_exchange(stack, neg_id))
    print(f"  dataExchangeId: {second_id}")
    # A `denied` verdiktet az MCP-szerver csak a PDC policy-elutasító üzenetére adja (verdictOf,
    # apps/mcp-server/src/pdc-client.ts), ezért az üzenetet itt nem kell újra összevetni.
    denied = t.run("8 get_exchange_result", lambda: expect_verdict(
        exchange_result(stack, second_id, args.exchange_timeout), "denied", None,
    ), verdict_text)
    print(f"  denied: pdcStatus={denied.get('pdcStatus')} reason={denied.get('reason')!r}")
    print(f"PASS mcp: delivered recordCount={delivered.get('recordCount')} (tad-api serves "
          f"{expected}), denied after _expire")
    t.report()


def print_summary(timers: list[Timer]) -> None:
    steps = [s for t in timers for s in t.steps]
    if not steps:
        return
    phase_w = max(len("phase"), *(len(s.phase) for s in steps))
    label_w = max(len("step"), *(len(s.label) for s in steps))
    print("summary")
    print(f"  {'phase':<{phase_w}}  {'step':<{label_w}}  {'seconds':>7}  result")
    for s in steps:
        print(f"  {s.phase:<{phase_w}}  {s.label:<{label_w}}  {s.seconds:>7.1f}  {s.result}")


def run_full(args: argparse.Namespace) -> None:
    timers: list[Timer] = []
    try:
        for phase, func in (("gate", run_gate), ("lifecycle", run_lifecycle), ("mcp", run_mcp)):
            print(f"== {phase}", flush=True)
            timers.append(Timer(phase))
            func(args, timers[-1])
    except StepError:
        # Egy lépés utáni ellenőrzés bukott el (nem maga a lépés): ez is kerüljön a táblába.
        last = timers[-1]
        if not last.steps or last.steps[-1].result != "FAIL":
            last.steps.append(Step(last.phase, "check after the last step", 0.0, "FAIL"))
        raise
    finally:
        print_summary(timers)
    print("PASS full: gate, lifecycle and the MCP flow")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pdc_smoke", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    commands = (
        ("gate", "egy csere kézzel írt szerződéssel, az eredmény az inboxban", run_gate),
        ("lifecycle", "tárgyalás, aláírás, csere, lejáratás, elutasított csere, majd a "
         "lekérésszám-korlát", run_lifecycle),
        ("full", "gate, lifecycle, majd ugyanez az MCP-szerveren át, összesítő táblával", run_full),
    )
    for name, help_text, func in commands:
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--wait", type=float, default=180, help="várakozás a szolgáltatásokra (s)")
        cmd.add_argument(
            "--exchange-timeout", type=float, default=90, help="várakozás a csere végére (s)"
        )
        cmd.add_argument(
            "--inbox-timeout", type=float, default=10, help="várakozás az inbox-bejegyzésre (s)"
        )
        cmd.set_defaults(func=func)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except StepError as failure:
        print(f"FAIL {failure}", file=sys.stderr)
        if failure.detail is not None:
            print(f"  detail: {short(failure.detail, 2000)}", file=sys.stderr)
        if failure.services:
            names = ", ".join(failure.services)
            print(f"--- last {LOG_TAIL} log lines of: {names}", file=sys.stderr)
            print(compose_logs(failure.services), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
