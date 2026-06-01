import logging
from pathlib import Path


def configure_logging(
    level: str = "INFO",
    log_file: Path | None = None,
    extra_handler: logging.Handler | None = None,
) -> logging.Logger:
    logger = logging.getLogger("research_agent")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.handlers.clear()
    logger.propagate = False

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s - %(message)s")

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    if extra_handler:
        extra_handler.setFormatter(formatter)
        logger.addHandler(extra_handler)

    return logger


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"research_agent.{name}")
