"""Regenerate the README screenshots from real runs of the examples.

python docs/generate_assets.py
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from rich.console import Console
from rich.terminal_theme import TerminalTheme

from sqlproof import cli

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "docs" / "assets"

THEME = TerminalTheme(
    (8, 17, 44),
    (230, 237, 243),
    [(14, 28, 66), (251, 113, 133), (134, 239, 172), (253, 230, 138), (110, 168, 255),
     (192, 132, 252), (198, 244, 50), (230, 237, 243)],
    [(70, 88, 140), (253, 164, 175), (187, 247, 208), (254, 240, 138), (170, 205, 255),
     (216, 180, 254), (222, 255, 120), (255, 255, 255)],
)  # fmt: skip


def shot(name: str, title: str, prompt: str, argv: list[str], width: int = 100) -> int:
    """Run the real CLI against a recording console and save it as an SVG."""
    recorder = Console(
        record=True, width=width, force_terminal=True, color_system="truecolor", highlight=False
    )
    cli.console = recorder
    recorder.print(f"[dim]$[/] [bold]{prompt}[/]")
    code = cli.main(argv)
    recorder.save_svg(str(ASSETS / name), title=title, theme=THEME)
    print("wrote", name, "exit", code)
    return code


def main() -> None:
    os.chdir(ROOT)
    ASSETS.mkdir(parents=True, exist_ok=True)
    schema, queries = "examples/shop/schema.sql", "examples/shop/big_spenders.sql"

    shot("check.svg", "sqlproof check", f"sqlproof check {schema} {queries}", ["check", schema, queries])
    shot(
        "demo.svg",
        "sqlproof resolve",
        f"sqlproof resolve {schema} {queries}",
        ["resolve", schema, queries, "--answer", "B,A"],
    )
    staff = ROOT / "examples" / "staff"
    here = Path.cwd()
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)  # so the emitted test path in the screenshot is just a file name
        try:
            shot(
                "null-trap.svg",
                "sqlproof: the NOT IN trap",
                "sqlproof resolve schema.sql managers.sql --emit-test test_intent.py",
                ["resolve", str(staff / "schema.sql"), str(staff / "managers.sql"), "--answer", "B",
                 "--emit-test", "test_intent.py"],
            )  # fmt: skip
        finally:
            os.chdir(here)


if __name__ == "__main__":
    main()
