"""Bench measurement of the dispatch->ACK->advance loop (R2-1).

In-process device twin (edge/device_sim, frozen ACK envelopes, memory transport)
against the real platform handler and a real PostgreSQL scratch ledger.
No physical robot, no network broker: this is a bench loopback, not a sea trial.
Twin envelope generation and scratch-DB construction reuse the WP-14E test
module verbatim; DB helpers are inlined so the whole bench runs in one event
loop with pooled sessions (as production does).
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(ROOT / "edge"))

spec = importlib.util.spec_from_file_location(
    "twin_test", BACKEND / "tests" / "test_ack_twin_loopback.py"
)
twin_test = importlib.util.module_from_spec(spec)
spec.loader.exec_module(twin_test)

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession, async_sessionmaker, create_async_engine,
)

from app.models.task import Task  # noqa: E402
from app.models.task_ack import TaskAck  # noqa: E402
from app.mqtt.ack import AckResult, AckTracker  # noqa: E402
from app.mqtt.handlers import handle_robot_ack  # noqa: E402
from app.repositories import TaskAckRepository  # noqa: E402

N = 200
WARMUP = 10


def pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


async def seed(factory, task_id: str) -> None:
    async with factory() as session:
        session.add(Task(
            task_id=task_id,
            target_location="SRID=4326;POINT(119.6 26.3)",
            status="assigned",
            robot_id=twin_test.TWIN_DEVICE,
            township="马鼻镇",
        ))
        await session.commit()


async def status(factory, task_id: str) -> str | None:
    async with factory() as session:
        task = (await session.execute(
            select(Task).where(Task.task_id == task_id)
        )).scalar_one_or_none()
        return task.status if task is not None else None


async def ledger(factory, command_id: str) -> TaskAck | None:
    async with factory() as session:
        return (await session.execute(
            select(TaskAck).where(TaskAck.command_id == command_id)
        )).scalar_one_or_none()


async def main() -> dict:
    params = twin_test._db_params()
    if not twin_test._db_reachable(params):
        raise SystemExit("no reachable PostgreSQL; bench not run")
    admin = twin_test._scratch_admin(params)
    scratch = f"seasight_bench_{os.getpid()}"
    twin_test._create_scratch(admin, scratch)
    schema = (BACKEND / "db" / "init" / "01_schema.sql").read_text(encoding="utf-8")
    twin_test._execute_sql({**params, "dbname": scratch}, schema)

    url = (
        f"postgresql+asyncpg://{params['user']}:{params['password']}"
        f"@{params['host']}:{params['port']}/{scratch}"
    )
    engine = create_async_engine(url)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession,
                                 expire_on_commit=False, autoflush=False)
    gen_ms, consume_ms = [], []
    try:
        for i in range(N + WARMUP):
            task_id = f"tsk_bench_{i:04d}"
            cmd_id = f"cmd_{task_id}"
            await seed(factory, task_id)
            t0 = time.perf_counter()
            payload, topic = twin_test.twin_ack(
                twin_test.TWIN_DEVICE, cmd_id, seq=1, task_id=task_id
            )
            t1 = time.perf_counter()
            tracker = AckTracker()
            res = await handle_robot_ack(
                topic, payload, tracker=tracker, session_factory=lambda: factory
            )
            t2 = time.perf_counter()
            assert res == AckResult.NEW, f"iteration {i}: expected NEW, got {res}"
            assert await status(factory, task_id) == "navigating"
            row = await ledger(factory, cmd_id)
            assert row is not None and row.outcome == "new" and row.duplicate_count == 0
            if i >= WARMUP:
                gen_ms.append((t1 - t0) * 1000)
                consume_ms.append((t2 - t1) * 1000)

        restarted = AckTracker()
        t0 = time.perf_counter()
        async with factory() as session:
            n_rebuilt = await TaskAckRepository(session).rebuild_ack_tracker(restarted)
        rebuild_ms = (time.perf_counter() - t0) * 1000
        assert n_rebuilt == N + WARMUP

        payload, topic = twin_test.twin_ack(
            twin_test.TWIN_DEVICE, "cmd_tsk_bench_0000", seq=1, task_id="tsk_bench_0000"
        )
        t0 = time.perf_counter()
        replay = await handle_robot_ack(
            topic, payload, tracker=restarted, session_factory=lambda: factory
        )
        replay_ms = (time.perf_counter() - t0) * 1000
        assert replay == AckResult.DUPLICATE
        assert await status(factory, "tsk_bench_0000") == "navigating"
        row = await ledger(factory, "cmd_tsk_bench_0000")
        assert row is not None and row.duplicate_count == 1

        import psycopg2
        conn = psycopg2.connect(**{**params, "dbname": scratch}, connect_timeout=5)
        cur = conn.cursor()
        cur.execute("SELECT version()")
        pg_version = cur.fetchone()[0]
        conn.close()
    finally:
        await engine.dispose()
        twin_test._drop_scratch(admin, scratch)

    return {
        "kind": "in_process_twin_loopback_real_postgres",
        "boundary": "no physical robot, no network broker; bench only; "
                    "single event loop, pooled sessions",
        "n_measured": N,
        "warmup": WARMUP,
        "postgres": pg_version,
        "command_to_ack_ms": {
            "median": round(statistics.median(gen_ms), 3),
            "p95": round(pct(gen_ms, 0.95), 3),
        },
        "ack_consume_advance_commit_ms": {
            "median": round(statistics.median(consume_ms), 3),
            "p95": round(pct(consume_ms, 0.95), 3),
        },
        "tracker_rebuild_from_ledger_ms": round(rebuild_ms, 3),
        "replay_dedup_ms": round(replay_ms, 3),
        "correctness": "all NEW+navigating+ledger new; replay DUPLICATE, no double advance",
    }


if __name__ == "__main__":
    out = asyncio.run(main())
    dest = ROOT / "artifacts" / "bench" / "twin_loopback_latency.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=2, ensure_ascii=False))