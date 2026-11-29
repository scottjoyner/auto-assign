"""Hermetic contract tests for the pure env normalizers in auto_assign.settings.

`_bool_env` and `_int_env` are private, side-effect-free helpers: each reads a
single env var via ``os.getenv`` and returns a normalized value. No DB, network,
service or live state is touched -- fixtures are purely in-memory env overrides
through pytest's ``monkeypatch``.

Verified contract (from src/auto_assign/settings.py):
  _bool_env: default applies only when the var is UNSET; a set value is
    stripped+lowercased and true only for {"1", "true", "yes", "on"}.
    Any other set value (including the empty string) is False; a set value
    always overrides the default.
  _int_env: default applies when the var is UNSET or blank/whitespace-only, or
    when int() cannot parse it. Otherwise int(value) is returned verbatim
    (Python's int() tolerates surrounding whitespace and +/- signs).
"""

from __future__ import annotations

import pytest

from auto_assign.settings import _bool_env, _int_env

_BOOL_VAR = "R59_ASSIGN_TEST_BOOL"
_INT_VAR = "R59_ASSIGN_TEST_INT"


@pytest.mark.parametrize(
    "raw",
    ["1", "true", "TRUE", "True", " yes ", "YES", "On", "on", "\ton\n"],
)
def test_bool_env_true_tokens(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    """Set truthy tokens (case/whitespace tolerant) normalize to True."""
    monkeypatch.setenv(_BOOL_VAR, raw)
    assert _bool_env(_BOOL_VAR) is True


@pytest.mark.parametrize(
    "raw",
    ["0", "false", "FALSE", "no", "off", "", "  ", "maybe", "2", "trueish"],
)
def test_bool_env_false_tokens(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    """Every non-whitelisted set value -- including blank -- normalizes to False."""
    monkeypatch.setenv(_BOOL_VAR, raw)
    assert _bool_env(_BOOL_VAR) is False


@pytest.mark.parametrize("default", [False, True])
def test_bool_env_unset_returns_default(monkeypatch: pytest.MonkeyPatch, default: bool) -> None:
    """The default is used only when the variable is unset."""
    monkeypatch.delenv(_BOOL_VAR, raising=False)
    assert _bool_env(_BOOL_VAR, default) is default


@pytest.mark.parametrize(
    "raw, default, expected",
    [
        ("false", True, False),
        ("0", True, False),
        ("yes", False, True),
        ("1", False, True),
    ],
)
def test_bool_env_set_value_overrides_default(
    monkeypatch: pytest.MonkeyPatch, raw: str, default: bool, expected: bool
) -> None:
    """A present value wins over the supplied default in either direction."""
    monkeypatch.setenv(_BOOL_VAR, raw)
    assert _bool_env(_BOOL_VAR, default) is expected


@pytest.mark.parametrize("default", [8090, 0, -1, 300])
def test_int_env_unset_returns_default(monkeypatch: pytest.MonkeyPatch, default: int) -> None:
    """An unset variable yields the caller's default."""
    monkeypatch.delenv(_INT_VAR, raising=False)
    assert _int_env(_INT_VAR, default) == default


@pytest.mark.parametrize("raw", ["", " ", "   ", "\t\n"])
def test_int_env_blank_returns_default(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    """Blank / whitespace-only values fall back to the default."""
    monkeypatch.setenv(_INT_VAR, raw)
    assert _int_env(_INT_VAR, 8090) == 8090


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("42", 42),
        (" 42 ", 42),
        ("-5", -5),
        ("+7", 7),
        ("0009", 9),
    ],
)
def test_int_env_valid_values(monkeypatch: pytest.MonkeyPatch, raw: str, expected: int) -> None:
    """Parseable ints are returned via int(), tolerating whitespace and signs."""
    monkeypatch.setenv(_INT_VAR, raw)
    assert _int_env(_INT_VAR, 8090) == expected


@pytest.mark.parametrize("raw", ["abc", "3.5", "1/2", "12x", "1e3"])
def test_int_env_invalid_returns_default(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    """Unparseable values fail back to the default rather than raising."""
    monkeypatch.setenv(_INT_VAR, raw)
    assert _int_env(_INT_VAR, 8090) == 8090
