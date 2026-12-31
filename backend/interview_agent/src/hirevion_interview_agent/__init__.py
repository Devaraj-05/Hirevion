"""Hirevion's AI interviewer, running as a LiveKit Agents worker."""

import os

__version__ = "0.1.0"

# ONNX Runtime runs the voice detector, and its official builds report how they are used to
# Microsoft. It reads this when it loads, and every module of this package loads after this one.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
