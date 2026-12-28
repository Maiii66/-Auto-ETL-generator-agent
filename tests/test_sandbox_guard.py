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
