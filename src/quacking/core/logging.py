"""
Structured logging configuration for Quacking.

Uses structlog for structured, context-rich logging with support for
both console output and file logging.
"""

import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import structlog
from structlog.typing import Processor


def configure_logging(
    log_dir: Path | None = None,
    level: str = "INFO",
    json_logs: bool = False,
) -> None:
    """
    Configure structlog for the application.

    Args:
        log_dir: Directory to write log files. If None, logs only to console.
        level: Log level (DEBUG, INFO, WARNING, ERROR)
        json_logs: If True, output JSON formatted logs (useful for log aggregation)
    """
    # Set up timestamper
    timestamper = structlog.processors.TimeStamper(fmt="%Y-%m-%d %H:%M:%S")

    # Shared processors for all outputs
    shared_processors: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.PositionalArgumentsFormatter(),
        timestamper,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.UnicodeDecoder(),
    ]

    renderer: Any
    if json_logs:
        # JSON output for production/log aggregation
        renderer = structlog.processors.JSONRenderer()
    else:
        # Pretty console output for development
        renderer = structlog.dev.ConsoleRenderer(
            colors=True,
            exception_formatter=structlog.dev.plain_traceback,
        )

    # Configure structlog
    structlog.configure(
        processors=shared_processors
        + [
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    # Set up stdlib logging
    log_level = getattr(logging, level.upper(), logging.INFO)

    # Create formatter using structlog
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)

    # Root logger configuration
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(console_handler)
    root_logger.setLevel(log_level)

    # File handler if log_dir specified
    if log_dir:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / f"quacking_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

        # File handler with JSON format for structured logs
        file_formatter = structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=shared_processors,
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                structlog.processors.JSONRenderer(),
            ],
        )

        file_handler = logging.FileHandler(log_file)
        file_handler.setFormatter(file_formatter)
        file_handler.setLevel(log_level)
        root_logger.addHandler(file_handler)

        # Log that we're writing to file
        get_logger("quacking.logging").info(
            "logging_configured",
            log_file=str(log_file),
            level=level,
        )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """
    Get a logger instance for the given name.

    Args:
        name: Logger name (typically __name__ or module path)

    Returns:
        Configured structlog logger
    """
    logger: structlog.stdlib.BoundLogger = structlog.get_logger(name)
    return logger


# Convenience function to add context to all subsequent log calls
def bind_context(**kwargs: Any) -> None:
    """
    Bind context variables that will be included in all subsequent log calls.

    Example:
        bind_context(step_id="BE-001", phase="analyze")
        logger.info("processing")  # Will include step_id and phase
    """
    structlog.contextvars.bind_contextvars(**kwargs)


def clear_context() -> None:
    """Clear all bound context variables."""
    structlog.contextvars.clear_contextvars()
