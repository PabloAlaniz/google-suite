"""Main CLI entry point using Typer."""

import os
import re

import typer
from rich.console import Console
from rich.table import Table

from gsuite_cli import (
    analytics,
    auth,
    calendar,
    contacts,
    drive,
    gmail,
    searchconsole,
    sheets,
    slides,
    tagmanager,
    tasks,
)
from gsuite_core import get_settings
from gsuite_core.config import ACCOUNT_PATTERN

console = Console()
app = typer.Typer(
    name="gsuite",
    help=(
        "Google Suite CLI - Unified access to Gmail, Calendar, Drive, Sheets, Slides, "
        "Tasks, Contacts"
    ),
    no_args_is_help=True,
)


@app.callback()
def _root(
    account: str | None = typer.Option(
        None,
        "--account",
        "-a",
        help=(
            "Which stored login to use (see `gsuite auth list`); "
            "default: GSUITE_ACCOUNT, or 'default'"
        ),
    ),
) -> None:
    """Options that apply to every command."""
    if account is None:
        return
    if not re.match(ACCOUNT_PATTERN, account):
        console.print(
            f"[red]Invalid account name: {account!r}.[/red] "
            "Use letters, digits and . _ @ + - (e.g. work, ana@example.com)"
        )
        raise typer.Exit(1)
    # Every command builds its own GoogleAuth(), which reads the account from settings
    os.environ["GSUITE_ACCOUNT"] = account
    get_settings.cache_clear()


# Register sub-commands
app.add_typer(auth.app, name="auth", help="Authentication management")
app.add_typer(gmail.app, name="gmail", help="Gmail operations")
app.add_typer(calendar.app, name="calendar", help="Calendar operations")
app.add_typer(drive.app, name="drive", help="Drive operations")
app.add_typer(sheets.app, name="sheets", help="Sheets operations")
app.add_typer(slides.app, name="slides", help="Slides operations")
app.add_typer(tasks.app, name="tasks", help="Tasks operations")
app.add_typer(contacts.app, name="contacts", help="Contacts operations")
app.add_typer(searchconsole.app, name="searchconsole", help="Search Console (read-only)")
app.add_typer(analytics.app, name="analytics", help="Google Analytics 4 (read-only)")
app.add_typer(tagmanager.app, name="tagmanager", help="Tag Manager (read-only)")


@app.command()
def status() -> None:
    """Show overall status of Google Suite CLI."""
    from gsuite_core import GoogleAuth, __version__, get_settings

    settings = get_settings()
    auth = GoogleAuth()

    table = Table(title="Google Suite Status")
    table.add_column("Setting", style="cyan")
    table.add_column("Value", style="green")

    table.add_row("Version", __version__)
    table.add_row("Credentials File", settings.credentials_file)
    table.add_row("Token Storage", settings.token_storage)
    table.add_row("Account", auth.user_id)
    table.add_row("Authenticated", "✓ Yes" if auth.is_authenticated() else "✗ No")

    if auth.is_authenticated():
        email = auth.get_user_email()
        if email:
            table.add_row("User", email)

    console.print(table)


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Host to bind (0.0.0.0 exposes it to your network)"),
    port: int = typer.Option(8080, help="Port to bind"),
    reload: bool = typer.Option(False, help="Enable auto-reload"),
) -> None:
    """Start the unified API server."""
    import uvicorn

    console.print(f"[green]Starting Google Suite API on {host}:{port}[/green]")
    console.print(f"[dim]Docs: http://{host}:{port}/docs[/dim]")

    uvicorn.run(
        "gsuite_api.main:app",
        host=host,
        port=port,
        reload=reload,
    )


def main() -> None:
    """Console entry point: SDK errors become a message and exit code 1, not a traceback."""
    from gsuite_core.exceptions import GSuiteError

    try:
        app()
    except GSuiteError as e:
        console.print(f"[red]Error:[/red] {e.message}")
        raise SystemExit(1) from e


if __name__ == "__main__":
    main()
