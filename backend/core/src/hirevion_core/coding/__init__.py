"""Coding answers (SP-16; PRD §45, §47, §48; ADR-0033).

The candidate answers a coding question in a plain text console on the desktop: they type the
code, choose its language from the question's languages and submit it. `sandbox` is the only place
where code is run (ADR-0141); `kits` holds each question's tests and accepted approaches,
`testing` runs an answer on them and `verdict` says correct, partially correct or incorrect
(ADR-0142). `console` serves the question to the desktop, keeps the last saved text when a
question ends without a submission, and stores the console's integrity events; `signals` turns
those events into what a reviewer sees. The code is reviewed after the interview by the evaluator
(`hirevion_core.evaluation.coding`).
"""
