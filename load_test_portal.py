"""
Local concurrency/load test for the exact SubmissionGuard used by the app.

This test does NOT contact Streamlit Community Cloud, Google Sheets, Drive,
or Apps Script. It validates the in-process duplicate guard under simulated
concurrent requests. A separate live staging test is still required.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from time import perf_counter
from submission_guard import SubmissionGuard


def run_test(total_unique=1800, workers=100, duplicate_attempts=100):
    rows = set()
    rows_lock = Lock()
    write_count = 0

    def loader():
        with rows_lock:
            return set(rows)

    guard = SubmissionGuard(refresh_seconds=3600, min_write_interval=0)

    def append_one(reg_no):
        nonlocal write_count
        def write():
            nonlocal write_count
            with rows_lock:
                if reg_no in rows:
                    raise AssertionError("Duplicate reached fake sheet")
                rows.add(reg_no)
                write_count += 1
        return guard.append_once(reg_no, write, loader)

    start = perf_counter()
    accepted = 0
    rejected = 0

    # Submit unique register numbers concurrently.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(append_one, f"TEST{n:05d}")
            for n in range(total_unique)
        ]
        for future in as_completed(futures):
            if future.result():
                accepted += 1
            else:
                rejected += 1

    # Race the same register number from many concurrent sessions.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(append_one, "DUPLICATE-REG")
            for _ in range(duplicate_attempts)
        ]
        duplicate_results = [f.result() for f in as_completed(futures)]

    elapsed = perf_counter() - start
    duplicate_accepted = sum(bool(x) for x in duplicate_results)
    duplicate_rejected = len(duplicate_results) - duplicate_accepted

    assert accepted == total_unique, (accepted, total_unique)
    assert len(rows) == total_unique + 1, len(rows)
    assert duplicate_accepted == 1, duplicate_accepted
    assert duplicate_rejected == duplicate_attempts - 1
    assert write_count == total_unique + 1

    print("PASS: simulated local concurrency test")
    print(f"Unique submissions accepted: {accepted}/{total_unique}")
    print(f"Concurrent duplicate accepted: {duplicate_accepted}")
    print(f"Concurrent duplicate rejected: {duplicate_rejected}")
    print(f"Fake-sheet writes: {write_count}")
    print(f"Workers: {workers}")
    print(f"Elapsed test time: {elapsed:.3f} seconds")
    print("NOTE: fake in-memory sheet only; no real Google/Cloud load was generated.")


if __name__ == "__main__":
    run_test()
