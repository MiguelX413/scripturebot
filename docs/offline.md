# Offline texts

Place extracted texts under `offline/` and restart the bot. Loaded versions
appear in `/setdefault`. Local files take precedence over remote providers.
The directory and source books are gitignored.

## DBL bundles

Extract a DBL bundle into any immediate subdirectory of `offline/`. The loader
reads `metadata.xml` and its USX resources directly, using the local abbreviation
as the version code. Folder names can be descriptive. ZIPs must be extracted.

## JSON books

```text
offline/<VERSION>/version.json
offline/<VERSION>/books/<book>.json
```

The directory name must match the uppercased version code. `version.json`
declares `code`, `name`, `language`, `system`, and optional `aliases`.
Book files declare `title`, `slug`, `aliases`, optional `display_title` and
`source_url`, and either `chapters` or `passages`.

## Import tools

Import a source EPUB into `offline/`:

```sh
uv run python -m tools.import_1_enoch_epub <input.epub> offline
uv run python -m tools.import_nets_epub <input.epub> offline
```

The Hermeneia importer creates `HERM`; the NETS importer creates `NETS`. Both
write `version.json` and one JSON file per book. The Hermeneia importer removes
footnote markers.

### Samaritan Pentateuch

Download and import the latest
[Text-Fabric dataset](https://doi.org/10.5281/zenodo.7734632):

```sh
uv run python -m tools.import_samaritan_pentateuch offline
```

Or supply a downloaded directory or ZIP:

```sh
uv run python -m tools.import_samaritan_pentateuch <dataset-directory-or-zip> offline
```

This creates `SP` for Samaritan script and `SPSQUARE` (alias `SPSQ`) for Square
script:

```text
/get Genesis 1:1 SP
/get Genesis 1:1 SPSQ
```

Downloaded imports link to the DOI of the exact dataset version. Explicit
directory or ZIP imports use the concept DOI. The source is licensed under
CC BY-NC 4.0; retain attribution and follow its noncommercial-use terms when
distributing generated files.
