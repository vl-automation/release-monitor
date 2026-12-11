from __future__ import annotations


def main(argv: list[str] | None = None) -> int:
    """Package entry point delegating to CLI."""
    from release_monitor.cli import main as cli_main

    return cli_main(argv)


__all__ = ["main"]
