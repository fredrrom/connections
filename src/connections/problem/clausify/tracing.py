"""A trace of clausification, at a level below DEBUG.

The translation and the file reader log each step they take to
``clausification_trace_logger`` at ``TRACE_LEVEL``, so that a clausification
can be compared step by step with leanCoP's when the two differ.
"""

from __future__ import annotations

import logging
from typing import Any

TRACE_LEVEL = 5
CLAUSIFICATION_TRACE_LOGGER_NAME = "connections.problem.clausify_trace"


def trace(
    logger: logging.Logger, message: object, *args: object, **kwargs: Any
) -> None:
    logger.log(TRACE_LEVEL, message, *args, **kwargs)


logging.addLevelName(TRACE_LEVEL, "TRACE")
clausification_trace_logger = logging.getLogger(CLAUSIFICATION_TRACE_LOGGER_NAME)

__all__ = [
    "CLAUSIFICATION_TRACE_LOGGER_NAME",
    "TRACE_LEVEL",
    "clausification_trace_logger",
    "trace",
]
