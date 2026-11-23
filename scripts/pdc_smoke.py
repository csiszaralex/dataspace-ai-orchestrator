"""PDC-adatcsere füstteszt a `stub` és `pdc` compose-profil ellen (infra/pdc/README.md).

Alparancsok:
  gate  kézzel írt szerződés a szerződéskezelőben, csere a fogyasztói PDC-n, az eredmény a
        consumer-inboxban. Akkor sikeres, ha a cserén nincs `error`, és legalább egy rekord
        megérkezett.

A portokat és a helyi fejlesztői kulcsokat a `docker compose ... config --format json` kimenetéből
olvassa, a `.env` fájlt nem nyitja meg. A kulcsokat soha nem írja ki: sem a kimenetbe, sem
hibaüzenetbe.
Csak a standard könyvtárat használja.

Futtatás (a repó gyökeréből, futó stack mellett): python scripts/pdc_smoke.py gate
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


# --- lépések (a későbbi `lifecycle` és `full` alparancs is ezeket hívja) ---------------------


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
    """A csere indítása; a PDC legfeljebb az EXCHANGE_TIMEOUT idejéig (alapérték 30 s) blokkol,
    és sikertelen cserénél is 200-zal válaszol, ezért itt csak a csere azonosítóját várjuk."""
    body = {
        "contract": stack.contract_url(contract_id),
        "purposeId": stack.catalog_url("serviceofferings", CONSUMER_OFFERING),
        "resourceId": stack.catalog_url("serviceofferings", PROVIDER_OFFERING),
    }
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
    print(f"PASS recordCount={count} byteSize={summary.get('byteSize')}")
    print(f"  sample: {short(summary.get('sample'), 300)}")
    t.report()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pdc_smoke", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    gate = sub.add_parser("gate", help="egy csere kézzel írt szerződéssel, az eredmény az inboxban")
    gate.add_argument("--wait", type=float, default=180, help="várakozás a szolgáltatásokra (s)")
    gate.add_argument(
        "--exchange-timeout", type=float, default=90, help="várakozás a csere végére (s)"
    )
    gate.add_argument(
        "--inbox-timeout", type=float, default=10, help="várakozás az inbox-bejegyzésre (s)"
    )
    gate.set_defaults(func=run_gate)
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
