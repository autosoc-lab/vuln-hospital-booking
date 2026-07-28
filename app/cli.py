import click
from flask import current_app
from flask.cli import with_appcontext

from app.db import db
from app.request_logging import format_apache_combined_log_line


def register_cli_commands(app):
    app.cli.add_command(init_db)
    app.cli.add_command(seed_db)


@click.command("init-db")
@with_appcontext
def init_db():
    from app import models  # noqa: F401

    db.create_all()
    current_app.logger.info(
        format_apache_combined_log_line(method="FLASK", url="/cli/init-db")
    )
    click.echo("Database tables initialized.")


@click.command("seed-db")
@with_appcontext
def seed_db():
    from app import models  # noqa: F401
    from app.seed import seed_database

    db.create_all()
    created = seed_database()
    if created:
        current_app.logger.info(
            format_apache_combined_log_line(method="FLASK", url="/cli/seed-db")
        )
        click.echo("Database seed data inserted.")
        return

    click.echo("Database already has seed data; skipped.")
