"""CLI smoke tests."""

from __future__ import annotations

from tg.cli.main import main


def test_data_init_and_audit(tmp_path, capsys):
    db = str(tmp_path / "cli.duckdb")
    assert main(["--db", db, "data", "init"]) == 0
    assert main(["--db", db, "data", "audit"]) == 0
    output = capsys.readouterr().out
    assert "industry_price_daily" in output


def test_subcommand_help():
    from tg.cli.main import build_parser

    parser = build_parser()
    for command in ("data", "eval", "evolve", "agent", "schedule"):
        try:
            parser.parse_args([command, "--help"])
        except SystemExit as exc:
            assert exc.code == 0
