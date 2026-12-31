# ADR-0173: No library reports home

- **Status:** Accepted
- **Date:** 2026-12-31
- **Sub-project:** Audit completion (the final gate)

## Context

- **How it was found:** the interview agent's container printed a warning about a "telemetry device ID" when it started. A look at what the containers connect to showed two libraries that report to their makers.
- **ONNX Runtime** runs the voice detector in the interview agent. Its official builds report to Microsoft unless `ORT_DISABLE_TELEMETRY=1` is set before it loads.
- **MediaPipe** finds faces, hands and phones: in the vision agent on the server, and in the candidate's app. It reports to Google (`play.googleapis.com/log` from Python, `odml.pa.googleapis.com/v1/log` from JavaScript).
  - **What it sends from Python,** read from a stand-in for Google's address: which model runs, how often, how fast, and the versions of MediaPipe and Python. No picture, and nothing that names a person. Google sees the address of the computer that sends.
  - **No switch:** its maintainers have said there won't be one, and that blocking the address is a way out ([issue 6291](https://github.com/google-ai-edge/mediapipe/issues/6291)).
  - **Whose duty:** [Google's notice](https://developers.google.com/edge/mediapipe/solutions/privacy) makes the product responsible for asking its users first, where the law requires it. Our consent page doesn't mention Google.

## Decision

- **Nothing is reported, so nobody has to be asked.**
- **Interview agent:** its package sets `ORT_DISABLE_TELEMETRY` before anything else loads (`hirevion_interview_agent/__init__.py`).
- **Candidate's app and browser interview:** a worker that looks at pictures reaches only the place it was loaded from (`ai-interviewer-desktop/src/vision/own-network.ts`). The page's content security policy isn't enough, because a worker follows the policy its own file came with.
- **Vision agent:** MediaPipe gets a list of trusted certificates that doesn't exist, so it trusts no connection and sends nothing (`hirevion_vision_agent/on_device.py`). In the cluster the address leads nowhere as well (`hostAliases` in `infra/k8s/base/agents.yaml`).
- **The web app's image** already switched off Next.js' reports (`NEXT_TELEMETRY_DISABLED`).

## Proof

- `ai-interviewer-desktop/e2e/pages/own-network.spec.ts` runs both workers in a browser and fails when one asks for an outside address. It failed before the change.
- `backend/interview_agent/tests/test_no_telemetry.py`, `backend/vision_agent/tests/test_on_device.py` and `infra/tests/test_policies.py` hold the rest.
- By hand, in the containers: the interview agent opened a connection to the outside before the change and none after it. The vision agent sent two reports to the stand-in before, and none after.

## Consequences

- **A new version can bring a new address.** Look again when MediaPipe, ONNX Runtime or another library with a model in it is updated: start the image and list its connections.
- **Outside the cluster** the vision agent may still open a connection that ends before anything is sent.
- **Alternative not taken:** an older MediaPipe without reports (0.10.21). It would get no more fixes.
