"""Run a recursive computation on a deep stack.

Parsing and clausification recurse along the formula, and a TPTP problem
with thousands of axioms nests that deep: its axioms form one long
conjunction. Python's default limit of 1000 frames then stops a computation
that needs neither much time nor much memory. ``call_with_deep_stack`` runs
it in a thread with a large stack and a high recursion limit, so that only
time and memory limit it.
"""

from __future__ import annotations

import sys
import threading
from typing import Any, Callable, TypeVar

T = TypeVar("T")

STACK_BYTES = 512 * 1024 * 1024
RECURSION_LIMIT = 1_000_000

_lock = threading.Lock()


def call_with_deep_stack(function: Callable[..., T], /, *args: Any, **kwargs: Any) -> T:
    """``function(*args, **kwargs)`` in a thread with a deep stack.

    Exceptions are raised in the caller. The caller keeps receiving signals
    while it waits, so an alarm set around the call still interrupts it.
    """

    outcome: dict[str, Any] = {}

    def target() -> None:
        try:
            outcome["value"] = function(*args, **kwargs)
        except BaseException as error:  # handed to the caller
            outcome["error"] = error

    # The recursion limit is the interpreter's, not the thread's: it is raised
    # for the duration of the call and restored afterwards, and calls are
    # serialised so that one call cannot lower it under another.
    with _lock:
        previous_limit = sys.getrecursionlimit()
        sys.setrecursionlimit(max(previous_limit, RECURSION_LIMIT))
        previous_stack = threading.stack_size(STACK_BYTES)
        try:
            thread = threading.Thread(target=target, daemon=True)
            thread.start()
            threading.stack_size(previous_stack)
            while thread.is_alive():
                thread.join(0.05)
        finally:
            threading.stack_size(previous_stack)
            sys.setrecursionlimit(previous_limit)
    if "error" in outcome:
        raise outcome["error"]
    return outcome["value"]


__all__ = ["call_with_deep_stack"]
