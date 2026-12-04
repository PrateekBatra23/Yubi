"""Smoke test for the CLI entry point."""

from typer.testing import CliRunner

from callguard.cli import app


def test_help() -> None:
    """`callguard --help` succeeds and lists the demo command."""
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "demo" in result.output
