# Contributing

Thanks for helping. Bug reports, provider set-up notes and new targets are all
welcome.

## Getting started

```bash
git clone https://github.com/GregorMaxwell/Praxagentic-calander-consolidator
cd Praxagentic-calander-consolidator
pip install -e ".[all,dev]"
pytest
```

## Ground rules

- **Never weaken the safety guarantees** in `calsync/engine.py`: touch only
  events calsync created, keep copies when a source fails, respect
  `safety.max_deletes`, never copy attendees. Changes to these need tests.
- **No real calendar data in issues, tests or fixtures.** Use made-up events.
  Never paste a secret iCal link: it gives access to your calendar.
- Keep dependencies optional where possible (see the extras in
  `pyproject.toml`).

## Adding a target

1. Add `calsync/targets/<name>_target.py` implementing `Target` from
   `calsync/targets/base.py`: `list_managed`, `create`, `update`, `delete`,
   and optionally `close`.
2. Store the sync id, source name and content hash on each event so
   `list_managed` can return only calsync's own events.
3. Register it in `calsync/targets/__init__.py`, `TARGET_TYPES` in
   `calsync/config.py`, and `TARGET_CHOICES` in `calsync/setup_wizard.py`.
4. Document set-up in `references/providers.md` and keys in
   `references/config-reference.md`.

## Pull requests

Keep them focused, add or update tests, and describe how you tested against a
real provider if your change touches one.
