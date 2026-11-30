from io import StringIO

import pytest
from django.core.management import call_command


@pytest.mark.django_db
def test_no_migration_is_waiting_to_be_written():
    out = StringIO()
    try:
        call_command('makemigrations', '--check', '--dry-run', stdout=out, stderr=out)
    except SystemExit:
        pytest.fail('makemigrations would write:\n' + out.getvalue())
