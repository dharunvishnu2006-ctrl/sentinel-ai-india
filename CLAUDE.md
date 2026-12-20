## Project
Sentinel AI India: multi-agent command centre for CloudShield X and
AutoPilot ML X. Current version: v2. May use roadmap steps 1-210:
SQLite, PostgreSQL, SQLAlchemy Core + ORM, Alembic, NumPy, matplotlib;
scipy only for the t-test. NOT allowed: scikit-learn or any ML library,
FastAPI, Docker, PyTorch, LangChain, LangGraph.

## Hand-written files - never create or edit
src/vectors.py src/matrix.py src/balance.py src/pca.py src/calculus.py
src/optimiser.py src/losses.py src/probability.py src/arrivals.py
src/anomaly.py src/experiments.py src/information.py tests/test_maths.py
You may import and call them. If one needs a change, say so and stop.

## Rules
- Keep every v1/v1.1 module, the Flask API and all existing tests.
- Every SQL query lives in db/queries/*.sql. Never SQL in an f-string.
- Data is synthetic only. Secrets come from the environment (.env).
- Fixed seeds. Every measured number goes in docs/design.md.

## Each batch
- Before planning, explain in 5 plain lines what the batch builds
  and why the command centre needs it.
- Ask before installing a package, deleting a file or touching
  anything outside this folder. Never git commit or push.

## Checks
pytest -q
pre-commit run --all-files

## Kept from the home page polish
- Every number on a page comes from a function, a file or the database.
- No HTML in the app: no unsafe_allow_html, no st.html.
- Do not edit README.md, docs/build_log.md, docs/feature_notes.md,
  docs/debugging_log.md, docs/specs/ or docs/problems/.
- Code layout: comments 4-6 words, verb first; max 76 characters a line.