"""Fake 2 failures and show that the third attempt succeeds. Run: pytest tests/test_retries.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from llm_client import call_with_retries  # noqa: E402


class FakeAPIError(Exception):
    def __init__(self, code):
        super().__init__(f"fake error {code}")
        self.code = code


def test_third_attempt_succeeds():
    outcomes = [FakeAPIError(429), FakeAPIError(503), "OK"]
    waits, attempts = [], []

    def fn():
        o = outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        return o

    result = call_with_retries(fn, max_attempts=4, delays=(2, 4, 8), sleep=waits.append,
                               on_attempt=lambda n, status, *_: attempts.append((n, status)))
    assert result == "OK"
    assert waits == [2, 4]  # exponential backoff
    assert attempts == [(1, "retry"), (2, "retry"), (3, "ok")]


def test_400_is_not_retried():
    calls = []

    def fn():
        calls.append(1)
        raise FakeAPIError(400)

    try:
        call_with_retries(fn, sleep=lambda s: None)
        raise AssertionError("should have raised")
    except FakeAPIError:
        pass
    assert len(calls) == 1


def test_gives_up_after_4_attempts():
    calls = []

    def fn():
        calls.append(1)
        raise FakeAPIError(500)

    try:
        call_with_retries(fn, max_attempts=4, sleep=lambda s: None)
        raise AssertionError("should have raised")
    except FakeAPIError:
        pass
    assert len(calls) == 4


if __name__ == "__main__":
    test_third_attempt_succeeds()
    test_400_is_not_retried()
    test_gives_up_after_4_attempts()
    print("retry tests passed")
