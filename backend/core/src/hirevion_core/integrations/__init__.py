"""ATS integrations (D6-2 SP-20; PRD §76; ADR-0064).

- `model`: the provider-neutral records (jobs, candidates with their applications, results).
- `adapter`: the one interface every provider implements.
- `adapters/`: the providers. **Provider-specific code lives only there**;
  `tests/test_adapter_boundary.py` fails the build otherwise.
- `sync`: pulls jobs and candidates, and pushes interview results, idempotently through
  `integration_links` (external id to local id).
- `service`: creating, changing and removing integrations (audited); credentials sealed with
  AES-GCM (`crypto`).
"""
