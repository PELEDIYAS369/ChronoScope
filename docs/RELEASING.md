# Making a release

1. On a branch: set `version` in `pyproject.toml`; add a section to [CHANGELOG.md](../CHANGELOG.md) with today's date, what
   changed, and what to do before updating; put the new `vX.Y.Z` in the install lines of `README.md`,
   `docs/PILOT_QUICKSTART.md` and `docs/OPERATIONS.md`. `tests/unit/test_release.py` checks that they agree.
2. Merge it when every check has passed, and publish at once: the install lines on main point to the new tag.
   Publish a GitHub release `vX.Y.Z` on that merge commit, with the section from the changelog as its text.
3. Install from the published address in a fresh environment, and check `chronoscope --version`.

Never move or reuse a published tag: repair with a new last number.
