"""ONNX Runtime, which runs the voice detector, reports its use to Microsoft unless told not to."""

import subprocess
import sys


def test_the_runtime_is_told_before_it_loads_that_nothing_is_reported() -> None:
    # In a Python of its own: here something else may have loaded the runtime already.
    code = (
        "import os, sys; os.environ.pop('ORT_DISABLE_TELEMETRY', None); "
        "import hirevion_interview_agent; "
        "print(os.environ.get('ORT_DISABLE_TELEMETRY'), 'onnxruntime' in sys.modules)"
    )
    said = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert said.stdout.split() == ["1", "False"]
