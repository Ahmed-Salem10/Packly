"""Step 6A.4, T1: the builders' subquery contract, as mypy enforces it.

``eligibility.active_invitations`` and ``conflicted_organizations`` take
``list[UUID] | ProfileOrganizationIds``. A ``Select[UUID]`` parameter could
not enforce its own type: under an expected-type context mypy resolves an
inline ``select(<any column>)`` to SQLAlchemy's untyped overload
(``Select[*tuple[Any, ...]]``), so ``select(Organizations.name)`` passed.
The wrapper closes that: it takes no argument and is the only subquery
accepted.

The tests run mypy, with the project's configuration, on a fixed probe
program plus the module it imports, and compare the exact set of
(probe line, error code) with the expected rejections: a rejection that
disappears, or an error on an accepted line, or an error anywhere else
(for example ``eligibility.py`` no longer type-checking against ``in_()``)
fails. Two simulated regressions, run on modified copies of the module, show
that the comparison catches:

* the hole reopening (a builder accepting a ``Select`` again);
* the internal ``InElementRole`` no longer applying (the wrapper stops being
  what SQLAlchemy's ``in_()`` annotation accepts).

Inherent limit, kept in the probe on purpose: a value typed ``Any`` is
accepted. Static typing cannot reject it.

The guarantee was verified with the locked SQLAlchemy and mypy; the last
test fails when either changes, so an upgrade re-verifies it deliberately.
"""

import importlib.metadata
import re
import tomllib
from pathlib import Path

import pytest
from mypy import api
from sqlalchemy.sql.roles import InElementRole

from packly.modules.sourcing import eligibility

PROJECT = Path(__file__).resolve().parents[2]
MODULE = Path(eligibility.__file__)
REAL_IMPORT = "from packly.modules.sourcing import eligibility as e"

# Each line marked "# reject: <code>" must fail with exactly that error code;
# every other line must type-check.
PROBE = f"""\
import uuid
from typing import Any

from sqlalchemy import Select, select

from packly.modules.catalog.models import Capability, Factory
from packly.modules.identity.models import Memberships, Organizations
{REAL_IMPORT}

R = uuid.uuid4()

# Accepted: the wrapper and lists of UUIDs.
e.active_invitations(R, e.ProfileOrganizationIds())
e.conflicted_organizations(R, e.ProfileOrganizationIds())
e.active_invitations(R, [uuid.uuid4()])
e.conflicted_organizations(R, [])

# The original hole: an inline Select of a non-UUID column.
e.active_invitations(R, select(Organizations.name))  # reject: arg-type
e.conflicted_organizations(R, select(Organizations.name))  # reject: arg-type

# Raw Select values, inline or typed, of any column.
e.active_invitations(R, select(Organizations.id))  # reject: arg-type
e.active_invitations(R, select(Memberships.user_id))  # reject: arg-type
e.conflicted_organizations(R, select(Organizations.id).join(Factory))  # reject: arg-type
uuids: Select[uuid.UUID] = select(Capability.id)
e.active_invitations(R, uuids)  # reject: arg-type
names: Select[str] = select(Organizations.name)
e.conflicted_organizations(R, names)  # reject: arg-type

# Arbitrary UUID columns, directly or through the wrapper.
e.active_invitations(R, Memberships.user_id)  # reject: arg-type
e.ProfileOrganizationIds(Memberships.user_id)  # reject: call-arg
e.ProfileOrganizationIds(Organizations.id)  # reject: call-arg
e.ProfileOrganizationIds(select(Organizations.id))  # reject: call-arg

# Wrong list contents.
e.active_invitations(R, ["x"])  # reject: list-item


# The wrapper cannot be altered or extended.
def reassign(wrapper: e.ProfileOrganizationIds) -> None:
    wrapper._statement = select(Memberships.user_id)  # reject: misc


class Widened(e.ProfileOrganizationIds):  # reject: misc
    pass


# Inherent limit: Any is accepted.
def untyped(value: Any) -> None:
    e.active_invitations(R, value)
"""

# The lines of the original hole: an inline select(Organizations.name).
ORIGINAL_HOLE = {
    (number, "arg-type")
    for number, line in enumerate(PROBE.splitlines(), start=1)
    if "(R, select(Organizations.name))" in line
}

ERROR = re.compile(r"^(?P<file>.+?):(?P<line>\d+): error: .*\[(?P<code>[a-z-]+)\]$")


def expected_rejections(probe: str) -> set[tuple[int, str]]:
    return {
        (number, match[1])
        for number, line in enumerate(probe.splitlines(), start=1)
        if (match := re.search(r"# reject: ([a-z-]+)$", line))
    }


def run_mypy(
    tmp_path: Path, module_source: str | None = None
) -> tuple[set[tuple[int, str]], list[str], str]:
    """mypy on the probe; with ``module_source``, against that copy of the
    module instead of the real one. Returns the probe's (line, code) errors,
    the error lines elsewhere, and the whole output."""
    probe_source, files = PROBE, [MODULE]
    if module_source is not None:
        copy = tmp_path / "eligibility_copy.py"
        copy.write_text(module_source, encoding="utf-8")
        probe_source = PROBE.replace(REAL_IMPORT, "import eligibility_copy as e")
        files = [copy]
    # Line numbers must stay those of PROBE.
    assert len(probe_source.splitlines()) == len(PROBE.splitlines())
    probe = tmp_path / "probe.py"
    probe.write_text(probe_source, encoding="utf-8")
    out, err, _ = api.run(
        [
            "--config-file",
            str(PROJECT / "pyproject.toml"),
            "--cache-dir",
            str(tmp_path / ".mypy_cache"),
            "--show-error-codes",
            "--no-error-summary",
            str(probe),
            *(str(f) for f in files),
        ]
    )
    in_probe: set[tuple[int, str]] = set()
    elsewhere: list[str] = []
    for line in out.splitlines():
        if (match := ERROR.match(line)) is None:
            continue
        if Path(match["file"]).name == "probe.py":
            in_probe.add((int(match["line"]), match["code"]))
        else:
            elsewhere.append(line)
    return in_probe, elsewhere, out + err


def test_mypy_accepts_the_wrapper_and_lists_and_rejects_everything_else(
    tmp_path: Path,
) -> None:
    expected = expected_rejections(PROBE)
    assert len(expected) == 14
    assert len(ORIGINAL_HOLE) == 2
    in_probe, elsewhere, output = run_mypy(tmp_path)
    assert elsewhere == [], output
    assert in_probe == expected, output


@pytest.mark.parametrize(
    ("regression", "before", "after"),
    [
        (
            "hole-reopened",
            "list[uuid.UUID] | ProfileOrganizationIds",
            "list[uuid.UUID] | ProfileOrganizationIds | Select[uuid.UUID]",
        ),
        (
            "role-dropped",
            "class ProfileOrganizationIds(InElementRole):",
            "class ProfileOrganizationIds:",
        ),
    ],
)
def test_the_check_detects_a_simulated_regression(
    tmp_path: Path, regression: str, before: str, after: str
) -> None:
    source = MODULE.read_text(encoding="utf-8")
    assert before in source
    in_probe, elsewhere, output = run_mypy(tmp_path, source.replace(before, after))
    expected = expected_rejections(PROBE)
    # The comparison the first test makes would fail.
    assert (in_probe, elsewhere) != (expected, []), output
    if regression == "hole-reopened":
        # The original hole reopens, and with it every Select[UUID] form.
        lost = expected - in_probe
        assert ORIGINAL_HOLE <= lost, output
        assert all(code == "arg-type" for _, code in lost), output
        assert elsewhere == [], output
    else:
        # The module no longer type-checks where it passes the wrapper to in_().
        assert len(elsewhere) == 2, output
        assert all('"in_"' in line for line in elsewhere), output


def test_the_wrapper_is_the_role_in_accepts_and_adds_no_runtime_state() -> None:
    assert issubclass(eligibility.ProfileOrganizationIds, InElementRole)
    assert eligibility.ProfileOrganizationIds.__slots__ == ("_statement",)
    with pytest.raises(TypeError):
        eligibility.ProfileOrganizationIds(object())  # type: ignore[call-arg]


def test_installed_sqlalchemy_and_mypy_are_the_locked_versions() -> None:
    lock = tomllib.loads((PROJECT / "uv.lock").read_text(encoding="utf-8"))
    locked = {p["name"]: p["version"] for p in lock["package"]}
    for name in ("sqlalchemy", "mypy"):
        assert importlib.metadata.version(name) == locked[name], name
