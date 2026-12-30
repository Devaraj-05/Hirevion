"""Running candidates' code (ADR-0141): a runner of its own takes jobs from a queue and runs each
one in a disposable, locked-down container. Nothing else in the product starts a container."""
