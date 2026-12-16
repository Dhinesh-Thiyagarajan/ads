"""A small load test: many signed-in clients opening their workspace at once.

    python scripts/loadtest.py --email demo@example.test --password-file .local/demo-login.txt --users 25 --seconds 30

It signs in once (sign-in is rate limited) and shares the session; each simulated user keeps loading the workspace snapshot, the approval queue page
and the calendar's post list, as the dashboard does. It prints requests per second, error count and
latency percentiles. Run it against a test or staging server, never against clients' live workspace.
"""

import argparse
import statistics
import threading
import time
from pathlib import Path

import httpx


def worker(base, cookies, path, until, results, errors, lock):
    headers = {"Origin": base, "X-Postroom": "1"}
    with httpx.Client(base_url=base, headers=headers, cookies=cookies, timeout=30, trust_env=False) as client:
        targets = [path, path + "/posts?limit=50", path + "/media?kind=library"]
        index = 0
        while time.time() < until:
            started = time.perf_counter()
            try:
                reply = client.get(targets[index % len(targets)])
                ok = reply.status_code < 400
            except httpx.HTTPError as exc:
                ok, reply = False, exc
            elapsed = (time.perf_counter() - started) * 1000
            with lock:
                results.append(elapsed)
                if not ok:
                    errors.append(str(getattr(reply, "status_code", reply)))
            index += 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", default="http://127.0.0.1:4173")
    parser.add_argument("--email", required=True)
    parser.add_argument("--password-file", required=True, help="A file whose last line is the password")
    parser.add_argument("--users", type=int, default=20)
    parser.add_argument("--seconds", type=int, default=30)
    args = parser.parse_args()
    password = Path(args.password_file).read_text(encoding="utf-8").strip().splitlines()[-1].split()[-1]
    with httpx.Client(base_url=args.base, headers={"Origin": args.base, "X-Postroom": "1"}, trust_env=False) as client:
        signed = client.post("/api/auth/login", json={"email": args.email, "password": password})
        if signed.status_code != 200:
            raise SystemExit(f"Sign-in failed: {signed.status_code} {signed.text[:200]}")
        businesses = client.get("/api/me").json()["businesses"]
        if not businesses:
            raise SystemExit("This account has no workspace.")
        cookies = dict(client.cookies)
    path = f"/api/businesses/{businesses[0]['id']}"
    results, errors, lock = [], [], threading.Lock()
    until = time.time() + args.seconds
    threads = [threading.Thread(target=worker, args=(args.base, cookies, path, until, results, errors, lock))
               for _ in range(args.users)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if not results:
        print("No requests completed.", *errors[:5])
        return
    ordered = sorted(results)

    def percentile(share):
        return ordered[min(len(ordered) - 1, int(len(ordered) * share))]
    print(f"{len(results)} requests in {args.seconds}s from {args.users} users: {len(results) / args.seconds:.1f} per second")
    print(f"errors: {len(errors)}" + (f" (for example {', '.join(errors[:3])})" if errors else ""))
    print(f"latency ms: median {statistics.median(ordered):.0f}, p95 {percentile(.95):.0f}, p99 {percentile(.99):.0f}, max {ordered[-1]:.0f}")


if __name__ == "__main__":
    main()
