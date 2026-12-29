import pytest

from src.sandbox.guard import check_code


def test_guard_rejects_dynamic_attribute_access():
    code = "def transform(df, lookups):\n    getattr(df, 'to_csv')('x')\n    return df, df\n"

    violations = check_code(code)

    assert any("getattr" in violation for violation in violations)


def test_guard_accepts_a_basic_dataframe_transform():
    code = (
        "import pandas as pd\n"
        "def transform(df, lookups):\n"
        "    return df.copy(), df.iloc[0:0]\n"
    )

    assert check_code(code) == []


@pytest.mark.parametrize(
    "expr",
    ["x[i + 1]", "x[i - 1]", "df[a & b]", "df[a | b]"],
)
def test_guard_allows_index_math_and_boolean_masks(expr):
    code = f"def transform(df, lookups):\n    {expr}\n    return df, df\n"

    assert check_code(code) == []


@pytest.mark.parametrize(
    "expr",
    [
        'df["__cla" + "ss__"]',
        'df["a" + x]',
        'df["_" * 2]',
        'df["a%s" % 1]',
        'df[f"{x}"]',
    ],
)
def test_guard_rejects_dynamic_subscript_names(expr):
    code = f"def transform(df, lookups):\n    {expr}\n    return df, df\n"

    assert any(
        "Forbidden dynamic subscript/attribute name construction" in violation
        for violation in check_code(code)
    )
