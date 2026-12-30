"""The API of `hv load-interviews` (audit Q154): the real one, which also writes down what it
uses and ends with the run.

    python -m hirevion_devcli.load_api PORT"""

from __future__ import annotations

import sys

import uvicorn

from hirevion_interview_simulator.child import Notes

if __name__ == "__main__":
    Notes.of_this_process("api")
    uvicorn.run("hirevion_api.main:app", host="127.0.0.1", port=int(sys.argv[1]), access_log=False)
