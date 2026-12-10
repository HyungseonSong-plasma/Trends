# Trends

Product modules live directly at the repository root: collection, core, document, reader, storage. The nested research_app package was removed. The code_quality directory contains temporary independent verification tools; its historical target paths need migration before reuse. It is excluded from product installation.

## Run

```sh
python -m pip install .
python -m cli --help
python -B -m unittest discover -s tests -v
```

The installed command remains research-app. Imports under research_app.* and python -m research_app are no longer supported. This repository import is partial: additional tests, verification sources and historical records have not yet been uploaded. Original PDFs and generated databases are excluded. No commercial readiness or full quality gate is asserted.
