"""Run finite Locust scenarios against a private Django server and discard its PostgreSQL database."""
import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from decimal import Decimal, ROUND_DOWN
from itertools import chain
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
CLOSED_ERROR = "Ставки на этот вопрос закрыты."
STARTING_BALANCE = 1000
AMOUNT = 10


def batches(total, users):
    quotient, remainder = divmod(total, users)
    return [quotient + (index < remainder) for index in range(users)]


def options():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--users", type=int, default=100)
    parser.add_argument("--purchases", type=int, default=1000)
    parser.add_argument("--feed-requests", type=int, default=1000)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if not 2 <= args.users <= 200 or args.purchases < args.users or args.feed_requests < args.users:
        parser.error("Нужно от 2 до 200 пользователей и хотя бы один запрос каждого типа на пользователя.")
    if max(batches(args.purchases, args.users)) * AMOUNT > 500:
        parser.error("Покупки одного участника превысят лимит рынка.")
    return args


def local_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def seed(users):
    from market import services
    from market.models import Trader

    accounts = []
    for index in range(users):
        user = Trader.objects.create(
            name=f"Load {index + 1}", pseudonym=f"load-{index + 1}",
            telegram_chat_id=900000000 + index, balance=0,
        )
        services.grant_starter_pack(user)
        accounts.append(user)
    markets = [services.create_question(title=f"Load market {index + 1}?", resolution_criteria="Test only")
               for index in range(30)]
    return accounts, markets[:3]


def headers(user):
    from django.conf import settings
    from market.miniapp_auth import sign_init_data

    fields = {
        "auth_date": str(int(time.time())),
        "user": json.dumps({"id": user.telegram_chat_id, "first_name": user.name}),
    }
    return {"Authorization": f"tma {sign_init_data(fields, settings.TELEGRAM_BOT_TOKEN)}"}


def wait_for_server(process, base, user, market):
    import requests

    deadline = time.monotonic() + 20
    while process.poll() is None and time.monotonic() < deadline:
        try:
            response = requests.get(f"{base}/api/markets/{market.pk}", headers=headers(user),
                                    timeout=1, allow_redirects=False)
            if response.status_code == 200 and response.json().get("id") == market.pk:
                return
        except (requests.RequestException, ValueError):
            pass
        time.sleep(0.1)
    raise RuntimeError("Тестовый Django-сервер не запустился или не принял тестовую авторизацию.")


def session(base, events):
    from locust.contrib.fasthttp import FastHttpSession

    return FastHttpSession(base, events.request, None, insecure=False,
                           connection_timeout=10, network_timeout=30, max_retries=0)


def phase(name, jobs, base):
    from gevent import joinall, spawn
    from locust.env import Environment

    env = Environment()
    def record(request_type, name, response_time, response_length, exception, **kwargs):
        env.stats.log_request(request_type, name, response_time, response_length)
        if exception:
            env.stats.log_error(request_type, name, exception)

    env.events.request.add_listener(record)
    started = time.monotonic()
    greenlets = [spawn(job, session(base, env.events)) for job in jobs]
    joinall(greenlets)
    values = [greenlet.get() for greenlet in greenlets]
    elapsed = time.monotonic() - started
    total = env.stats.total
    result = {
        "name": name, "requests": total.num_requests, "errors": total.num_failures,
        "rps": round(total.num_requests / elapsed, 2),
        "p95_ms": total.get_response_time_percentile(0.95),
        "p99_ms": total.get_response_time_percentile(0.99),
        "by_request": {
            name: {"requests": row.num_requests, "errors": row.num_failures,
                   "p95_ms": row.get_response_time_percentile(0.95),
                   "p99_ms": row.get_response_time_percentile(0.99)}
            for (name, _method), row in env.stats.entries.items()
        },
        "failures": [str(error.to_dict()) for error in env.stats.errors.values()],
    }
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return result, values


def response_data(response):
    try:
        data = response.json()
    except (ValueError, AttributeError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def feed(client, user, count):
    auth = headers(user)
    for _ in range(count):
        with client.get("/api/markets?sort=new", headers=auth, name="feed", catch_response=True,
                        allow_redirects=False) as response:
            if response.status_code != 200:
                response.failure(f"HTTP {response.status_code}")
            elif not isinstance(response_data(response).get("items"), list):
                response.failure("В ленте отсутствует items")


def buy(client, user, market, key, *, name="buy", accept_closed=False):
    with client.post(f"/api/markets/{market.pk}/buy", headers=headers(user), name=name, catch_response=True,
                     json={"side": "yes", "amount": AMOUNT, "request_key": str(key)},
                     allow_redirects=False) as response:
        if response.status_code == 200 and isinstance(response_data(response).get("trade"), dict):
            return True
        if accept_closed and response.status_code == 400 and response_data(response).get("error") == CLOSED_ERROR:
            response.success()
            return False
        response.failure(f"HTTP {response.status_code}")
        return False


def buy_many(client, user, market, keys):
    return [key for key in keys if buy(client, user, market, key)]


def settle(market):
    from django.db import connections
    from market import services

    try:
        services.resolve(market, "yes")
    finally:
        connections.close_all()


def run_scenarios(base, accounts, markets, args, reports):
    from gevent import get_hub
    from gevent.event import Event

    hot, repeated, racing = markets

    def measure(name, jobs):
        report, results = phase(name, jobs, base)
        reports.append(report)
        return results

    measure("feed", [lambda client, user=user, count=count: feed(client, user, count)
                     for user, count in zip(accounts, batches(args.feed_requests, args.users))])

    orders = [(user, [uuid4() for _ in range(count)])
              for user, count in zip(accounts, batches(args.purchases, args.users))]
    bought = measure("hot_market", [lambda client, user=user, keys=keys: buy_many(client, user, hot, keys)
                                    for user, keys in orders])
    expected_hot = {key: user.pk for user, keys in orders for key in keys}
    if set(chain.from_iterable(bought)) != expected_hot.keys():
        raise RuntimeError("Не все покупки общего рынка подтверждены API.")

    repeat_key = uuid4()
    repeated_results = measure("retry", [
        lambda client: buy(client, accounts[0], repeated, repeat_key, name="same_request_key")
        for _ in accounts
    ])
    if not all(repeated_results):
        raise RuntimeError("Повтор одного request_key не вернул успешный ответ.")

    # A guaranteed winner makes the payout check meaningful even if the resolver wins every race.
    warmup_key = uuid4()
    [accepted] = measure("race_setup", [lambda client: buy(client, accounts[0], racing, warmup_key)])
    if not accepted:
        raise RuntimeError("Не удалось подготовить позицию для гонки.")

    race_orders = [(user, uuid4()) for user in accounts]

    def race_buy(client, user, key):
        start.wait()
        return buy(client, user, racing, key, name="buy_while_settling", accept_closed=True)

    def race_settle(_client):
        start.set()
        started = time.monotonic()
        get_hub().threadpool.apply(settle, (racing,))
        return round((time.monotonic() - started) * 1000, 2)

    start = Event()
    *outcomes, settlement_ms = measure("settlement_race", [
        *(lambda client, user=user, key=key: race_buy(client, user, key) for user, key in race_orders),
        race_settle,
    ])
    expected_race = {key: user.pk for (user, key), won in zip(race_orders, outcomes) if won}
    closed = args.users - len(expected_race) - reports[-1]["errors"]
    reports[-1].update(accepted=len(expected_race), closed=closed, settlement_ms=settlement_ms)
    print(f"Гонка: принято {len(expected_race)}, рынок закрыт для {closed}, расчёт {settlement_ms} мс.", flush=True)
    expected_race[warmup_key] = accounts[0].pk
    return {hot.pk: expected_hot, repeated.pk: {repeat_key: accounts[0].pk}, racing.pk: expected_race}


def verify(accounts, racing, expected):
    from django.core.management import call_command

    from market.models import LedgerEntry, Payout, Question, Trade, Trader

    spent = {}
    winning_shares = {}
    for market_id, orders in expected.items():
        trades = list(Trade.objects.filter(question_id=market_id))
        actual = {trade.request_key: trade.trader_id for trade in trades}
        if len(trades) != len(orders) or actual != orders:
            raise RuntimeError(f"Рынок {market_id}: сделки расходятся с подтверждёнными ключами API.")
        for trade in trades:
            if trade.requested_amount != AMOUNT or trade.side != Trade.Side.YES:
                raise RuntimeError(f"Сделка {trade.pk}: данные покупки расходятся с запросом.")
            spent[trade.trader_id] = spent.get(trade.trader_id, 0) + trade.cost
            if market_id == racing.pk:
                winning_shares[trade.trader_id] = winning_shares.get(trade.trader_id, 0) + trade.shares

    racing.refresh_from_db()
    if racing.status != Question.Status.RESOLVED or racing.outcome != "yes":
        raise RuntimeError("Рынок для проверки гонки не рассчитан с исходом ДА.")
    expected_payouts = {trader_id: shares.quantize(Decimal("0.01"), rounding=ROUND_DOWN) for trader_id, shares in winning_shares.items()}
    payouts = list(Payout.objects.values_list("trader_id", "question_id", "kind", "amount"))
    wanted = [(trader_id, racing.pk, Payout.Kind.PAYOUT, value)
              for trader_id, value in expected_payouts.items() if value > 0]
    if sorted(payouts) != sorted(wanted):
        raise RuntimeError("Выплаты расходятся с акциями, купленными до завершения.")

    for user in Trader.objects.filter(pk__in=[account.pk for account in accounts]):
        bonuses = user.ledger.filter(kind=LedgerEntry.Kind.FORECAST).values_list("amount", flat=True)
        balance = STARTING_BALANCE - spent.get(user.pk, 0) + expected_payouts.get(user.pk, 0) + sum(bonuses)
        if user.balance != balance:
            raise RuntimeError(f"Пользователь {user.pk}: ожидаемый баланс {balance}, найдено {user.balance}.")
    call_command("audit_economy")


def configure():
    sys.path.insert(0, str(ROOT))
    os.environ.update({
        "DJANGO_SETTINGS_MODULE": "config.loadtest_settings",
        "DJANGO_DEBUG": "1",
        "PM_LOADTEST_DATABASE": f"pm_loadtest_{uuid4().hex}",
        "PM_LOADTEST_TOKEN": secrets.token_hex(32),
    })
    import django
    from django.conf import settings

    django.setup()
    return settings.DATABASES["default"]


def main():
    if os.name == "nt":
        raise SystemExit("Для запуска стенда с Gunicorn используйте Linux или WSL.")
    args = options()
    import psycopg
    from psycopg import sql

    # Import before creating the database, and keep the monkey patch away from Django/PostgreSQL.
    os.environ["LOCUST_SKIP_MONKEY_PATCH"] = "1"
    import locust  # noqa: F401

    from django.core.management import call_command
    from django.db import connections

    database = configure()
    name = sql.Identifier(database["NAME"])
    with psycopg.connect(dbname="postgres", host=database["HOST"], port=database["PORT"],
                         user=database["USER"], password=database["PASSWORD"],
                         connect_timeout=5, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(name))
        try:
            call_command("migrate", interactive=False, verbosity=0)
            accounts, markets = seed(args.users)
            port = local_port()
            base = f"http://127.0.0.1:{port}"
            with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as server_log:
                process = subprocess.Popen(
                    [sys.executable, "-m", "gunicorn", "config.wsgi:application",
                     "--bind", f"127.0.0.1:{port}", "--workers", "2", "--threads", "8",
                     "--access-logfile", "-", "--timeout", "45"],
                    cwd=ROOT, stdout=server_log, stderr=subprocess.STDOUT,
                )
                reports = []
                passed = False
                try:
                    wait_for_server(process, base, accounts[0], markets[0])
                    expected = run_scenarios(base, accounts, markets, args, reports)
                    verify(accounts, markets[2], expected)
                    passed = all(row["errors"] == 0 for row in reports)
                    return 0 if passed else 1
                except Exception:
                    server_log.seek(0)
                    print("".join(server_log.readlines()[-35:]), file=sys.stderr)
                    raise
                finally:
                    if process.poll() is None:
                        process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    if args.report:
                        args.report.write_text(json.dumps({"passed": passed, "scenarios": reports},
                                                          ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        finally:
            connections.close_all()
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(name))


if __name__ == "__main__":
    sys.exit(main())
