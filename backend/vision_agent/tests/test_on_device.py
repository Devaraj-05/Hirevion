"""MediaPipe reports to Google how it is used. Nothing of that leaves the vision agent."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from hirevion_vision_agent import detector, pose
from hirevion_vision_agent.on_device import on_device


def test_the_library_gets_no_certificates_to_report_with() -> None:
    options = on_device(pose.MODEL).to_ctypes()
    # A field MediaPipe reads: setting one it doesn't have would do nothing, and say nothing.
    assert "ca_bundle_path" in {name for name, *_ in type(options)._fields_}
    assert not Path(options.ca_bundle_path.decode()).exists()
    assert options.model_asset_path == str(pose.MODEL).encode()


@pytest.mark.parametrize(
    ("module", "model"),
    [(pose, pose.MediaPipePose), (detector, detector.MediaPipeDetector)],
    ids=["pose", "detector"],
)
def test_every_model_is_loaded_that_way(
    monkeypatch: pytest.MonkeyPatch, module: Any, model: Any
) -> None:
    asked: list[Path] = []

    def spy(path: Path) -> Any:
        asked.append(path)
        return on_device(path)

    monkeypatch.setattr(module, "on_device", spy)
    model().close()
    assert asked == [module.MODEL]
