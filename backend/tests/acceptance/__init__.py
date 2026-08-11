"""Acceptance suite for the brain-context-contract plan (section 8).

Each test file in this package is intentionally lightweight — none of
them require Postgres, Redis, Brain, or the live FastAPI app. They run
as pure-Python unit tests that exercise the wiring contracts that the
brain-context-contract plan promised. The parent ``backend/tests``
conftest spins up Testcontainers Postgres which is too heavy for an
"is the wiring in place" check; acceptance suites should be runnable
in an offline sandbox.

Run with::

    cd backend
    pytest tests/acceptance/ --confcutdir=tests/acceptance -p no:cacheprovider -q

The ``--confcutdir`` flag tells pytest to ignore the parent
``backend/tests/conftest.py`` (which assumes Postgres is reachable).
"""
