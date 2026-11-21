# Listening packs

Each `phase-NN/` folder holds audio samples generated at the end of a build phase,
plus a `README.md` explaining what to listen for and a `report.json` with automated QA numbers.
Audio files are gitignored; regenerate with `uv run python scripts/listening-pack.py --phase NN`.
