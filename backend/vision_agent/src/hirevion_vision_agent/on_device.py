"""MediaPipe's options for a model of ours, without its reports.

MediaPipe reports to Google how it is used: which model, how often, how fast, and the versions of
Python and MediaPipe, never a picture. It has no switch for that, and Google leaves it to the
product to ask people first (developers.google.com/edge/mediapipe/solutions/privacy). We don't
ask, so nothing is sent. The reports go out over TLS with a list of trusted certificates that
the options name. Without the list no connection is trusted, and MediaPipe gives up quietly.

In the cluster the address itself leads nowhere (infra/k8s/base/agents.yaml).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

# Nothing is there, on purpose.
NO_CERTIFICATES = "/no-certificates-so-no-reports"


def on_device(model: Path) -> Any:
    from mediapipe.tasks.python import BaseOptions

    class OnDevice(BaseOptions):  # type: ignore[misc]
        def to_ctypes(self) -> Any:
            options = super().to_ctypes()
            options.ca_bundle_path = NO_CERTIFICATES.encode()
            return options

    return OnDevice(model_asset_path=str(model))
