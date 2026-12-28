import pytest

from src.watcher.pg_watcher import _qualified_source_table


@pytest.mark.parametrize(
    ("table_name", "qualified_name"),
    [
        ("applications", 'public."applications"'),
        ("employees", 'public."employees"'),
        ("assignments", 'public."assignments"'),
    ],
)
def test_qualified_source_table_accepts_only_configured_tables(table_name, qualified_name):
    assert _qualified_source_table(table_name) == qualified_name


def test_qualified_source_table_rejects_unconfigured_identifier():
    with pytest.raises(ValueError, match="Unsupported source table"):
        _qualified_source_table('applications"; DROP TABLE public.employees;--')
