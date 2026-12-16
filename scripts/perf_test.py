#!/usr/bin/env python3
"""Load test for the real-time AI endpoints and document saving.

Simulates concurrent writers: each virtual user repeatedly asks for grammar analysis of a paragraph,
next-word / sentence predictions and saves the document, like the editor does while someone types.

    pip install httpx            # already installed in the backend image
    python scripts/perf_test.py --url http://localhost --username demo_user --password 'Demo-Passw0rd!' \
        --users 20 --duration 60

Runs entirely against your own server; it makes no other network connections.
"""
from __future__ import annotations

import argparse
import asyncio
import random
import statistics
import time
from collections import defaultdict

import httpx

PARAGRAPHS = [
    "I am going to the ofice tommorow to submit the the report.",
    "All departments are requested to submit their respective reports before the stipulated deadline.",
    "She dont know weather the meeting will be conducted on Monday or Tuesday.",
    "We are planning to implement an AI-based document management system for improving operational efficiency.",
    "There is many reasons for the delay in the project and we needs more time to complete the work.",
]
PREFIXES = ["Please find", "The meeting will be conducted on", "All departments are requested to submit",
            "We are planning to implement an AI-based", "Kindly", "I would like to"]


class Stats:
    def __init__(self) -> None:
        self.latencies: dict[str, list[float]] = defaultdict(list)
        self.errors: dict[str, int] = defaultdict(int)

    def add(self, name: str, seconds: float, ok: bool) -> None:
        if ok:
            self.latencies[name].append(seconds * 1000)
        else:
            self.errors[name] += 1

    def report(self, elapsed: float) -> None:
        print(f"\n{'endpoint':<10}{'requests':>10}{'errors':>8}{'req/s':>8}{'p50 ms':>9}{'p95 ms':>9}{'max ms':>9}")
        for name in sorted(set(self.latencies) | set(self.errors)):
            values = sorted(self.latencies.get(name, []))
            n = len(values)
            p50 = statistics.median(values) if values else 0
            p95 = values[min(n - 1, int(n * 0.95))] if values else 0
            print(f"{name:<10}{n:>10}{self.errors.get(name, 0):>8}{n / elapsed:>8.1f}{p50:>9.0f}{p95:>9.0f}{(values[-1] if values else 0):>9.0f}")


async def login(client: httpx.AsyncClient, username: str, password: str) -> None:
    await client.get("/api/auth/csrf/")
    token = client.cookies.get("csrftoken", "")
    response = await client.post("/api/auth/login/", json={"username": username, "password": password},
                                 headers={"X-CSRFToken": token})
    response.raise_for_status()
    client.headers["X-CSRFToken"] = client.cookies.get("csrftoken", token)


async def timed(stats: Stats, name: str, coro) -> httpx.Response | None:
    start = time.perf_counter()
    try:
        response = await coro
        stats.add(name, time.perf_counter() - start, response.status_code < 400)
        return response
    except httpx.HTTPError:
        stats.add(name, time.perf_counter() - start, False)
        return None


async def virtual_user(base: str, args, stats: Stats, stop_at: float) -> None:
    async with httpx.AsyncClient(base_url=base, timeout=60) as client:
        await login(client, args.username, args.password)
        created = await client.post("/api/documents/", json={"name": f"Load test {random.randint(0, 99999)}"})
        created.raise_for_status()
        doc = created.json()
        revision = doc["revision"]
        body: list[str] = []
        while time.perf_counter() < stop_at:
            paragraph = random.choice(PARAGRAPHS)
            blocks = [{"id": f"b{i}", "text": text, "kind": "paragraph", "complete": True} for i, text in enumerate(body[-3:] + [paragraph])]
            await timed(stats, "analyze", client.post("/api/ai/analyze/", json={"blocks": blocks, "document_id": doc["id"]}))
            await timed(stats, "predict", client.post("/api/ai/predict/", json={"before": random.choice(PREFIXES), "document_id": doc["id"]}))
            body.append(paragraph)
            if len(body) % 3 == 0:
                html = "".join(f"<p>{p}</p>" for p in body)
                response = await timed(stats, "save", client.put(f"/api/documents/{doc['id']}/content/",
                                                                  json={"html": html, "base_revision": revision}))
                if response is not None and response.status_code == 200:
                    revision = response.json()["revision"]
            await asyncio.sleep(args.think)
        await client.delete(f"/api/documents/{doc['id']}/", params={"permanent": 1})


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost")
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--users", type=int, default=10)
    parser.add_argument("--duration", type=int, default=30, help="seconds")
    parser.add_argument("--think", type=float, default=0.3, help="pause between keystroke bursts (seconds)")
    args = parser.parse_args()

    stats = Stats()
    start = time.perf_counter()
    stop_at = start + args.duration
    print(f"Running {args.users} virtual users for {args.duration}s against {args.url} ...")
    await asyncio.gather(*(virtual_user(args.url.rstrip("/"), args, stats, stop_at) for _ in range(args.users)))
    stats.report(time.perf_counter() - start)


if __name__ == "__main__":
    asyncio.run(main())
