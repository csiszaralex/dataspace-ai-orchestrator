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
             szerződés visszaolvasásával ellenőrzi.

A portokat és a helyi fejlesztői kulcsokat a `docker compose ... config --format json` kimenetéből
olvassa, a `.env` fájlt nem nyitja meg. A kulcsokat soha nem írja ki: sem a kimenetbe, sem
hibaüzenetbe.
Csak a standard könyvtárat használja.

Futtatás (a repó gyökeréből, futó stack mellett): python scripts/pdc_smoke.py gate|lifecycle
"""

from __future__ import annotations

import argparse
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
# A csere még folyamatban van, amíg ezek egyikében áll. A PENDING és az EXPORT_SUCCESS a connector
# DataExchangeStatusEnum értéke (src/utils/enums/dataExchangeStatusEnum.ts); az IMPORT_PENDING ott
# nem szerepel, a terv kérésére védelemként áll itt. A sikeres végállapot az IMPORT_SUCCESS, de a
# sikert nem ez dönti el: elutasított csere is IMPORT_SUCCESS lesz, csak `error` mezővel (spec M6).
IN_PROGRESS = {"PENDING", "EXPORT_SUCCESS", "IMPORT_PENDING"}
LOG_TAIL = 40

POLICY_DESCRIPTION = "CAN use data without any restrictions"
# Az elutasított csere ismertetőjele a PDC csererekordjában (spec M6).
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
    missing = [s for s in PROBE_PATHS if s not in services]
    if missing:
        raise StepError(f"services missing from the compose config: {', '.join(missing)}")

    ports: dict[str, int] = {}
    for name in PROBE_PATHS:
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


def wait_for_services(stack: Stack, timeout: float) -> None:
    pending = dict(PROBE_PATHS)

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
    """A spec 6.3 szerinti szerződéstörzs; a szolgáltatói policy feltétel nélküli `use` engedély."""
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


class Timer:
    def __init__(self) -> None:
        self.steps: list[tuple[str, float]] = []

    def run(self, label: str, fn: Callable[[], Any]) -> Any:
        start = time.monotonic()
        try:
            return fn()
        finally:
            self.steps.append((label, time.monotonic() - start))
            print(f"  {label}: {self.steps[-1][1]:.1f} s", flush=True)

    def report(self) -> None:
        print("durations: " + ", ".join(f"{label} {sec:.1f} s" for label, sec in self.steps))


def run_gate(args: argparse.Namespace) -> None:
    t = Timer()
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


def expect_denial(exchange_id: str, record: dict[str, Any], summary: dict[str, Any] | None) -> None:
    """Elutasított csere (M6): a státusz ugyanúgy IMPORT_SUCCESS, a különbség az `error.message`
    és az, hogy az inbox csak csonkot kap, rekordszám nélkül."""
    error = record.get("error")
    message = error.get("message") if isinstance(error, dict) else None
    if message != POLICY_DENIAL:
        raise StepError(
            f"exchange {exchange_id} after _expire: expected error.message {POLICY_DENIAL!r}, "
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


def run_lifecycle(args: argparse.Namespace) -> None:
    t = Timer()
    stack = t.run("1 read compose config", read_stack)
    t.run("1 services answer", lambda: wait_for_services(stack, args.wait))
    t.run("2 reset stub", lambda: stub_call(stack, "POST", "/_reset"))

    neg = t.run("3 negotiate", lambda: stub_call(stack, "POST", "/v1/negotiation", LIFECYCLE_BODY))
    print(f"  negotiation: {neg.get('_id')} {neg.get('negotiationStatus')}")
    if neg.get("negotiationStatus") != "SignatureReady":
        raise StepError(
            f"negotiation is {neg.get('negotiationStatus')}, expected SignatureReady: "
            f"{neg.get('notExchangeableReason')}",
            ["catalog-stub"],
        )
    neg_id = str(neg["_id"])

    signed = t.run("4 sign", lambda: stub_call(
        stack, "PUT", f"/v1/negotiation/{neg_id}/sign",
        {"party": "consumer", "signer": "pdc_smoke"},
    ))
    if signed.get("negotiationStatus") != "Signed" or not signed.get("exchange"):
        raise StepError(f"sign answered {short(signed)}", ["catalog-stub"])
    contract_id = contract_id_of(signed)
    print(f"  contract: {signed.get('contract')}")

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
    expect_denial(second_id, record, summary)
    print(f"  denied exchange: status={record.get('status')} error.message={POLICY_DENIAL!r} "
          "recordCount=None")
    print(f"PASS lifecycle: allowed recordCount={count}, denied after _expire; "
          "the stub changed the contract with PUT /contracts/{id}")
    t.report()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pdc_smoke", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    commands = (
        ("gate", "egy csere kézzel írt szerződéssel, az eredmény az inboxban", run_gate),
        ("lifecycle", "tárgyalás, aláírás, csere, lejáratás, elutasított csere", run_lifecycle),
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
