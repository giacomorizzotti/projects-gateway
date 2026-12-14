"""Bring the dev database up to the code's migrations, quietly when there's nothing to do.

    ../venv/bin/python manage.py migrate_dev_db

./dev.sh start runs it first, so a migration added since the dev database was last migrated
can't break the dev server: a table it doesn't have yet is a 500 on every page that reads it.
Production's containers migrate at their own start. The same guards as seed_dev_data: it
refuses without DEBUG and when the settings point at the live database (data/gateway.sqlite3).
"""
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connections
from django.db.migrations.executor import MigrationExecutor

from catalog.management.commands.refresh_dev_db import check_dev_database


class Command(BaseCommand):
    help = 'Apply the migrations the dev database is missing (refuses the live database).'

    def handle(self, *args, **options):
        target = check_dev_database()
        executor = MigrationExecutor(connections['default'])
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
        if not plan:
            return
        call_command('migrate', interactive=False, verbosity=0)
        self.stdout.write(f'Migrated the dev database ({target}): '
                          + ', '.join(f'{m.app_label}.{m.name}' for m, _ in plan))
