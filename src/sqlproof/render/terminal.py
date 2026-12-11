"""Rich terminal rendering for questions, comparisons and results."""

from __future__ import annotations

from rich import box
from rich.console import Console, Group, RenderableType
from rich.padding import Padding
from rich.panel import Panel
from rich.rule import Rule
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from ..database import Database, Value
from ..engine import Query, Result
from ..plan import Option
from ..session import Question, Session

ACCENT = "#c6f432"  # lime
BLUE = "#6ea8ff"
GOLD = "#fde68a"
RED = "#fb7185"
DIM = "#8b93a7"


def _cell(value: Value) -> Text:
    if value is None:
        return Text("NULL", style=f"italic {DIM}")
    if isinstance(value, (int, float)):
        return Text(str(value), style=GOLD, justify="right")
    return Text(str(value), style="#e6edf3")


def database_table(
    name: str, rows: list[dict[str, Value]], columns: list[str] | None = None
) -> RenderableType:
    cols = columns or (list(rows[0]) if rows else [])
    table = Table(
        title=Text(name, style=f"bold {BLUE}"),
        title_justify="left",
        box=box.SIMPLE_HEAD,
        header_style=f"bold {DIM}",
        pad_edge=False,
        show_edge=False,
    )
    if not rows:
        return Group(Text(name, style=f"bold {BLUE}"), Text("(no rows)", style=f"italic {DIM}"))
    for c in cols:
        table.add_column(c)
    for row in rows:
        table.add_row(*[_cell(row.get(c)) for c in cols])
    return table


def render_database(db: Database, console: Console, *, columns: dict[str, list[str]] | None = None) -> None:
    tables = [database_table(n, rows, (columns or {}).get(n)) for n, rows in db.tables.items() if rows]
    empty = [n for n, rows in db.tables.items() if not rows]
    grid = Table.grid(padding=(0, 4))
    for _ in tables:
        grid.add_column()
    if tables:
        grid.add_row(*tables)
    console.print(Padding(grid, (0, 2)))
    if empty:
        console.print(Padding(Text("empty: " + ", ".join(empty), style=f"italic {DIM}"), (0, 2)))


def result_table(result: Result) -> RenderableType:
    if not result.rows:
        return Text("(no rows)", style=f"italic {DIM}")
    table = Table(box=box.SIMPLE_HEAD, header_style=f"bold {DIM}", pad_edge=False, show_edge=False)
    for name in result.columns:
        table.add_column(name)
    for row in result.rows:
        table.add_row(*[_cell(v) for v in row])
    return table


def sql(query: Query) -> Syntax:
    return Syntax(query.pretty(), "sql", theme="monokai", background_color="default", word_wrap=True)


def _option_panel(session: Session, option: Option) -> Panel:
    queries = session.queries_for(option)
    members = [i for c in option.classes for i in session.classes[c]]
    parts: list[RenderableType] = [result_table(option.result), Text(), sql(queries[0])]
    if len(members) > 1:
        parts.append(Text(f"+ {len(members) - 1} other candidate(s) behave the same", style=f"italic {DIM}"))
    title = Text.assemble(
        (f" {option.label} ", f"bold #0b1220 on {ACCENT}"), (f"  {len(members)} candidate(s)", DIM)
    )
    return Panel(Group(*parts), title=title, title_align="left", border_style="#5b7a12", padding=(0, 1))


def render_question(session: Session, question: Question, number: int, console: Console) -> None:
    header = Text()
    header.append(question.prompt, style="bold white")
    sub = Text(
        f"{question.remaining} interpretations still possible · counterexample has {question.db.size} row(s)",
        style=DIM,
    )
    console.print(
        Panel(
            Group(header, sub),
            title=Text.assemble(
                ("sql", f"bold {ACCENT}"), ("proof", "bold white"), (f" · question {number}", DIM)
            ),
            title_align="left",
            border_style=ACCENT,
            padding=(1, 2),
        )
    )
    console.print(
        Padding(Text("On this database, your candidate queries disagree:", style=DIM), (1, 2, 0, 2))
    )
    columns = {t.name: [c.name for c in t.columns] for t in session.engine.schema.tables.values()}
    render_database(question.db, console, columns=columns)
    console.print()
    panels = [_option_panel(session, o) for o in question.options]
    grid = Table.grid(expand=True, padding=(0, 1))
    for _ in panels:
        grid.add_column(ratio=1)
    grid.add_row(*panels)
    console.print(grid)
    if question.differences:
        console.print(
            Padding(
                Text("why they differ: " + question.differences[0].detail, style=f"italic {DIM}"),
                (1, 2, 0, 2),
            )
        )


def render_search(session: Session, console: Console, *, detail: bool = False) -> None:
    n = len(session.queries)
    found = session.result
    console.print(
        Text.assemble(
            ("● ", ACCENT),
            ("compared ", "bold"),
            (f"{n} candidates", f"bold {ACCENT}"),
            (
                f" on {found.tries:,} generated database{'' if found.tries == 1 else 's'}"
                f" in {found.elapsed * 1000:.0f} ms",
                DIM,
            ),
        )
    )
    k = len(session.classes)
    if k == 1:
        console.print(
            Text.assemble(
                ("✓ ", "bold #4ade80"),
                (
                    f"no counterexample found: all {n} candidates behave identically on every database tried",
                    "#4ade80",
                ),
            )
        )
        console.print(
            Text(
                "  (empirical equivalence within the search budget: evidence, not a proof)",
                style=f"italic {DIM}",
            )
        )
        return
    console.print(
        Text.assemble(
            ("≠ ", f"bold {RED}"),
            (f"{k} distinct behaviours", f"bold {RED}"),
            (f" among {n} candidates", DIM),
        )
    )
    if not detail:
        return
    console.print()
    for members in session.classes:
        label = ", ".join(f"Q{i + 1}" for i in members)
        rep = session.queries[session.representatives[session.classes.index(members)]]
        line = Text.assemble(
            (f"  {label:<8}", f"bold {BLUE}"), (rep.oneline(max(console.width - 14, 40)), DIM)
        )
        line.no_wrap = True
        console.print(line)


def render_matrix(session: Session, console: Console) -> None:
    n = len(session.queries)
    table = Table(
        box=box.SIMPLE_HEAD, header_style=f"bold {BLUE}", title=Text("pairwise", style=f"bold {DIM}")
    )
    table.add_column("")
    for j in range(n):
        table.add_column(f"Q{j + 1}", justify="center")
    for i in range(n):
        cells: list[RenderableType] = [Text(f"Q{i + 1}", style=f"bold {BLUE}")]
        for j in range(n):
            if i == j:
                cells.append(Text("·", style=DIM))
                continue
            small = session.separating_db(i, j)
            cells.append(Text(f"≠ {small.size}", style=RED) if small else Text("≡", style="#4ade80"))
        table.add_row(*cells)
    console.print(Padding(table, (0, 2)))
    console.print(
        Padding(
            Text(
                "≠ N: smallest counterexample found has N rows · ≡ no counterexample found",
                style=f"italic {DIM}",
            ),
            (0, 2),
        )
    )


def render_resolved(session: Session, console: Console, *, test_path: str | None = None) -> None:
    chosen = session.resolved
    if chosen is None:
        return
    console.print(Rule(Text(" resolved ", style=f"bold {ACCENT}"), style="#5b7a12"))
    console.print(
        Text.assemble(
            ("✓ ", "bold #4ade80"),
            (f"settled in {len(session.history)} question(s)", "bold"),
            (f" · {len(session.queries)} candidates → 1 behaviour", DIM),
        )
    )
    console.print(Padding(sql(chosen), (1, 2)))
    for other in session.equivalents:
        console.print(
            Text("  same behaviour: ", style=DIM) + Text(" ".join(other.sql.split())[:90], style=DIM)
        )
    if test_path:
        console.print(
            Text.assemble(("  regression test written to ", DIM), (test_path, f"underline {ACCENT}"))
        )
