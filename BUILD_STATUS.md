# Build status · VInsight Neon Demo Edition

## Included
- DATABASE_URL support for Neon PostgreSQL via psycopg 3.
- Portable SQLAlchemy migration routines for PostgreSQL/MySQL/SQLite paths used here.
- Render Blueprint, Procfile, Python runtime pin, health endpoint.
- Public Business Case Simulator with isolated static demo data and no database writes.
- Replacement Business Case Simulator tests; removed obsolete Studi Kasus test with missing modules.
- Fixed developer-specific absolute paths in the two legacy test scripts and added test-only CSRF template stubs.

## Checks performed in build environment
- Python compileall: passed.
- Business Case calculation smoke tests: passed.
- Business Case Jinja template syntax: passed.
- render.yaml syntax: passed.

## Not yet verified
- Full pytest suite was not executable in the build environment because Flask and the other app dependencies were not installed, and package installation could not reach PyPI.
- No live Neon connection was attempted because this package build did not receive the user's database credential.
- Render deployment and end-to-end application workflows still require the owner to set DATABASE_URL and deploy.

This package is Neon-ready at the code/configuration level, but must pass the full test suite and live Neon smoke test before being described as production-ready.
