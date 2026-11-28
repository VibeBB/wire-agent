import pytest
from scripts import check_drawio_export


@pytest.mark.parametrize("missing", ["drawio", "xvfb-run"])
def test_release_smoke_requires_both_tools(
    missing: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def which(name: str) -> str | None:
        return None if name == missing else name

    monkeypatch.setattr(check_drawio_export.shutil, "which", which)
    assert check_drawio_export.main([]) == 0
    assert "SKIP:" in capsys.readouterr().out
    assert check_drawio_export.main(["--require-tools"]) == 1
    assert "FAIL:" in capsys.readouterr().out
