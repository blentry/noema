"""Replay the English catalog microbenchmark, without a model or a service."""
import json
import math
import platform
import random
import sqlite3
import statistics
import time
from pathlib import Path

import numpy as np


DOMAINS = (
    "motor control", "power supply", "feedback sensing", "motion controller",
    "mechanical assembly", "embedded firmware", "mesh conversion", "data fitting",
)
SEED = 20261123
COUNT = 100_000


def timings(operation, samples, warmups):
    for _ in range(warmups):
        operation()
    elapsed = []
    for _ in range(samples):
        start = time.perf_counter_ns()
        operation()
        elapsed.append((time.perf_counter_ns() - start) / 1_000_000)
    return {
        "samples": samples, "p50_ms": round(statistics.median(elapsed), 5),
        "p95_ms": round(sorted(elapsed)[math.ceil(samples * 0.95) - 1], 5),
    }


def benchmark():
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE component(id INTEGER PRIMARY KEY, output TEXT, subject TEXT);
        CREATE INDEX producer ON component(output, subject, id);
        CREATE VIRTUAL TABLE card USING fts5(title, aliases, description,
            tokenize='porter unicode61');
    """)
    rng = random.Random(SEED)
    start = time.perf_counter()
    for row_id in range(1, COUNT + 1):
        domain = rng.choice(DOMAINS)
        series, family = rng.randrange(1003), rng.randrange(211)
        db.execute("INSERT INTO component VALUES (?, ?, ?)", (row_id, domain, f"subject{family % 8}"))
        db.execute("INSERT INTO card(rowid,title,aliases,description) VALUES (?,?,?,?)",
                   (row_id, f"{domain} series{series}", f"family{family}",
                    f"Generate a checked {domain} artifact."))
    db.execute("INSERT INTO card(card) VALUES ('optimize')")
    db.commit()
    build_s = round(time.perf_counter() - start, 3)
    queries = {
        "selective_fts": ('SELECT rowid FROM card WHERE card MATCH ? ORDER BY rank LIMIT 10',
                          ('"motion controller" AND series200',)),
        "common_fts": ('SELECT rowid FROM card WHERE card MATCH ? ORDER BY rank LIMIT 10',
                       ('"motion controller"',)),
        "output_index": ("SELECT id FROM component WHERE output=? AND subject=? ORDER BY id LIMIT 10",
                         ("motion controller", "subject3")),
    }
    measurements = {}
    for name, (statement, args) in queries.items():
        if not db.execute(statement, args).fetchone():
            raise RuntimeError(f"Empty benchmark query: {name}")
        measurements[name] = timings(lambda: db.execute(statement, args).fetchall(), 200, 8)

    # The first ten providers share a missing material. Provider eleven has a
    # two-step witness. Keep the distractors in the same output index.
    db.execute("CREATE TABLE consumes(id INTEGER PRIMARY KEY, required TEXT)")
    for index in range(11):
        row_id = COUNT + 1 + index
        db.execute("INSERT INTO component VALUES (?, ?, ?)", (row_id, "wheel command", "rover"))
        required = "unavailable signal" if index < 10 else "lateral error"
        db.execute("INSERT INTO consumes VALUES (?, ?)", (row_id, required))
    db.execute("INSERT INTO component VALUES (?, ?, ?)", (COUNT + 12, "lateral error", "rover"))
    db.execute("INSERT INTO consumes VALUES (?, ?)", (COUNT + 12, "sensor array"))

    def witness(output, limit):
        if output == "sensor array":
            return []
        rows = db.execute(
            "SELECT component.id, required FROM component JOIN consumes USING(id) "
            "WHERE output=? AND subject='rover' ORDER BY component.id LIMIT ?", (output, limit))
        for row_id, required in rows:
            upstream = witness(required, limit)
            if upstream is not None:
                return [*upstream, row_id]
        return None

    limited, complete = witness("wheel command", 10), witness("wheel command", -1)
    if limited is not None or complete != [COUNT + 12, COUNT + 11]:
        raise RuntimeError("The rank-eleven fixture did not produce its expected witness")
    db.close()

    generator = np.random.default_rng(SEED)
    vectors = generator.standard_normal((COUNT, 384), dtype=np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    query = generator.standard_normal(384, dtype=np.float32)
    query /= np.linalg.norm(query)
    measurements["dense_scan"] = timings(lambda: np.argpartition(vectors @ query, -10)[-10:], 80, 5)
    cpuinfo = Path("/proc/cpuinfo")
    cpu = platform.machine()
    if cpuinfo.exists():
        for line in cpuinfo.read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    return {"cpu": cpu, "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
            "numpy": np.__version__, "platform": platform.machine(), "seed": SEED,
            "components": COUNT, "index_build_seconds": build_s,
            "measurements": measurements, "vector_bytes": vectors.nbytes,
            "top_ten_witness": limited, "finite_fixture_witness": complete}


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2))
