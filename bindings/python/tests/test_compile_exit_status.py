# SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors
# SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later
"""What `pyds.compile` and `pyds.compile_file` raise for each of `dsc`'s exit statuses.

[RCLI.3.1]: 1 is a refused program, 2 a refused command, 3 a compiler that
stopped before it finished. A stand-in `dsc`, named by `DS_MERCURY_DSC`,
answers with the status under test, so no real compiler has to fail.
"""

from __future__ import annotations

import pickle
import stat

import pytest

import pyds

_SRC = "use default\n\nschema S scope logical:\n    k: Int key\n"


@pytest.fixture
def dsc(tmp_path, monkeypatch):
    """Make the stand-in `dsc` that writes ``out`` and ``err`` and exits ``status``."""

    def standin(status: int, *, out: str = "", err: str = "") -> None:
        path = tmp_path / "standin" / "dsc"
        path.parent.mkdir(exist_ok=True)
        path.write_text(
            f"#!/bin/sh\nprintf '%s' '{out}'\nprintf '%s\\n' '{err}' >&2\nexit {status}\n",
            encoding="utf-8",
        )
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        monkeypatch.setenv("DS_MERCURY_DSC", str(path))

    return standin


@pytest.fixture(params=["compile", "compile_file"])
def compile_one(request, tmp_path):
    """Compile ``_SRC``, named ``s.ds``, through one of the two entry points."""

    def go() -> None:
        if request.param == "compile":
            pyds.compile(_SRC, file="s.ds")
            return
        path = tmp_path / "s.ds"
        path.write_text(_SRC, encoding="utf-8")
        pyds.compile_file(path)

    return go


def test_exit_3_is_an_internal_compiler_error(dsc, compile_one):
    dsc(3, out="half an artefact", err="heap exhausted")
    with pytest.raises(pyds.InternalCompilerError) as info:
        compile_one()
    e = info.value
    assert e.file.endswith("s.ds")
    assert e.reason == "heap exhausted"
    assert e.status is None
    assert str(e) == f"{e.file}: dsc stopped before it finished (exit 3)\nheap exhausted"


def test_an_internal_compiler_error_is_no_refusal(dsc, compile_one):
    """A `3` reached no verdict on the program, so nothing that catches a refusal catches it."""
    dsc(3, err="heap exhausted")
    with pytest.raises(pyds.Error) as info:
        compile_one()
    assert not isinstance(info.value, pyds.CompileRefusedError)
    assert not hasattr(info.value, "diagnostics")


def test_exit_1_is_still_a_refusal(dsc, compile_one):
    dsc(1, err="DS_PARSE at 1:1")
    with pytest.raises(pyds.CompileRefusedError) as info:
        compile_one()
    assert info.value.diagnostics == "DS_PARSE at 1:1"


def test_exit_2_is_still_a_runtime_error(dsc, compile_one):
    """A usage error is the call's, not the compiler's: neither a refusal nor a `3`."""
    dsc(2, err="no bundled library")
    with pytest.raises(RuntimeError, match=r"dsc exited 2 on .*s\.ds:\nno bundled library"):
        compile_one()


def test_an_internal_compiler_error_with_no_reason_says_only_that_it_stopped():
    e = pyds.InternalCompilerError("s.ds", "")
    assert str(e) == "s.ds: dsc stopped before it finished (exit 3)"


def test_an_internal_compiler_error_survives_pickling():
    e = pickle.loads(pickle.dumps(pyds.InternalCompilerError("s.ds", "heap exhausted")))
    assert type(e) is pyds.InternalCompilerError
    assert (e.file, e.reason, e.status) == ("s.ds", "heap exhausted", None)
