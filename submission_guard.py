"""
Process-local duplicate and write-rate guard for one Streamlit app process.

This reduces repeated Sheets reads, serializes final duplicate-check + append,
and spaces writes to stay below the documented 60 writes/minute/user quota.
It is NOT a distributed lock. Multiple app replicas/external writers need a
server-side transaction or a database unique constraint.
"""
import threading
import time


class SubmissionGuard:
    def __init__(self, refresh_seconds=30, min_write_interval=1.25):
        self.refresh_seconds = max(1, int(refresh_seconds))
        self.min_write_interval = max(0.0, float(min_write_interval))
        self._lock = threading.RLock()
        self._register_numbers = set()
        self._loaded = False
        self._loaded_at = 0.0
        self._last_write_at = 0.0

    @staticmethod
    def _normalize(register_number):
        return str(register_number).strip().upper()

    def _refresh_if_needed(self, loader, force=False):
        now = time.monotonic()
        if force or not self._loaded or now - self._loaded_at >= self.refresh_seconds:
            values = loader()
            self._register_numbers = {
                self._normalize(value) for value in values if self._normalize(value)
            }
            self._loaded = True
            self._loaded_at = now

    def contains(self, register_number, loader):
        key = self._normalize(register_number)
        with self._lock:
            self._refresh_if_needed(loader)
            return key in self._register_numbers

    def append_once(self, register_number, append_callback, loader):
        key = self._normalize(register_number)
        if not key:
            raise ValueError("Register number is required.")

        with self._lock:
            self._refresh_if_needed(loader)
            if key in self._register_numbers:
                return False

            # Pace writes: 1.25 seconds ~= 48 writes/minute, leaving headroom
            # under the documented 60 writes/minute/user quota.
            delay = self.min_write_interval - (time.monotonic() - self._last_write_at)
            if self._last_write_at and delay > 0:
                time.sleep(delay)

            try:
                append_callback()
            except Exception:
                # A timeout can occur after Google has accepted a write.
                self._loaded = False
                raise

            self._register_numbers.add(key)
            self._loaded_at = time.monotonic()
            self._last_write_at = self._loaded_at
            return True

    def invalidate(self):
        with self._lock:
            self._loaded = False
