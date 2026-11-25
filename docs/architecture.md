# AstroVault architecture and scope

## Domain model

| Entity | Meaning | Current implementation |
| --- | --- | --- |
| Asset / frame | Physical original image or derived product | Indexed physical path + image index, raw header JSON and normalized fields |
| Target | Intended astronomical object or field | Exact OBJECT name; aliases/coordinates next |
| Observing night | Local-date bucket using a configurable boundary | Derived from UTC acquisition time and IANA timezone |
| Target session | Target + observing night + optical configuration | Computed view; multiple targets/trains can coexist in a night |
| Campaign | Related acquisition of a target across nights | Group consecutive target nights; configurable maximum gap |
| Optical train | Specific complete equipment configuration | Explicit, named immutable-in-practice snapshot assigned to assets |
| Calibration asset | Raw dark, flat, bias, dark-flat or recognized master | Reusable across sessions; metadata candidate matching |
| Relationship | Calibrated with or derived from | Explicit directed many-to-many graph, cycle protected |

Example: M 31 imaged before and after midnight on October 30/31 belongs to the October 30 observing night. M 31 captured the following evening belongs to a second night/session and can join the same campaign. A master dark acquired weeks earlier can link to both sessions' individual lights. A processing output can derive from inputs across both nights. None of these relationships implies exclusive ownership of a calibration file.

## Implementation choices

The initial Python 3.11+ application uses SQLite and a same-origin browser UI with NumPy/Pillow, Astropy, the XISF decoder, tifffile and imagecodecs for display previews. `start.sh` installs these into a local virtual environment; header scanning itself remains independent of these decoder imports. It is a functional starter, not a claim that a standard-library HTTP server and full-catalog JSON response are the final large-archive architecture.

- `astrovault/targets.py`: processed-image association and cover preference; inference is display-only.
- `astrovault/monthly.py`: complete 12-month exposure/activity aggregation by UTC acquisition start, with per-target cells and explicit unknown/undated counts.
- `astrovault/quality.py`: metric aliases/validation/units, CSV/JSON import and conservative per-frame enrichment. Reader revisions invalidate cached metadata after importer changes.
- `astrovault/metadata.py`: bounded header parsers and normalization; image pixels are not loaded.
- `astrovault/thumbnails.py`: on-demand cached display previews; sampled scientific mappings, temporary TIFF decode mappings, JPEG decoder reduction and estimated allocation guards for full decoders. Linear/auto-stretched display remains separate from source data.
- `astrovault/catalog.py`: SQLite schema and transactional v0.1 migration, two-phase scan progress, configuration, optical trains, calibration matching, provenance and derived aggregates.
- `astrovault/__main__.py`: local web server and asynchronous scan trigger.
- `astrovault/static/`: responsive UI with real backend data, no invented archive records. `explorer.js` implements processed target cards, the persistent cover chooser, compact session/campaign selectors and session-set analysis; `session-model.js` defines stable browser selection identities; `charts.js` contains pure aggregation helpers and SVG plots. `monthly.js` builds the compact month matrix; `dashboard.js` handles year/search/selection state.
- `tests/`: synthetic scientific-data and HTTP regression tests.

Planned production evolution: FastAPI API, SQLAlchemy/Alembic migrations, full FITS support beyond the primary HDU, wider XISF-native property mapping, a persisted worker/job queue and a component-based frontend (React/TypeScript is a candidate). SQLite remains a reasonable single-user starting database; PostgreSQL is an option if measured archive scale or concurrent use calls for it. These are design proposals beyond version 0.5; Astropy and the XISF decoder are already used for previews.

## Measurement semantics

Integration is Σ exposure of available, successfully indexed RAW LIGHT records. Master exposure keywords and processed integrations never contribute to this acquisition sum. At present distinct file copies count separately; content-based deduplication is a required production improvement.

Unknown exposure does not acquire an invented value; the aggregate sums known exposure values. Missing dates remain visible and cannot form sessions or annual buckets. The overall total may therefore exceed the sum of dated yearly totals. UTC acquisition year defines yearly buckets, whereas local observing-night rules define nightly grouping.

Session count means target sessions, not a count of unique nights. Simultaneous equipment can accumulate more integration than elapsed wall time. Frame-start timestamps cannot establish complete session utilization. Add log-driven elapsed, acquisition, overhead and weather-loss measures separately.

Metric source/key/unit provenance is stored in `metric_meta` as of v0.4.1. Recording detailed analysis algorithms remains a future extension. HFR in pixels is not equivalent to FWHM, nor directly comparable across focal lengths, sampling, filters or star-detection algorithms. Camera sensor temperature, cooler set point, focuser temperature and ambient temperature must remain separate fields.

Target-cover preferences are stored in the additive `target_covers` table, keyed by target name and referring to an indexed processed frame. A cover is eligible only while it remains a valid processed asset associated with that target. Invalid/missing preferences are retained but temporarily fall back to automatic selection. Browser statistics sets use `(target, observing night, train key)` to remain stable across row reordering; membership is reconciled on catalog refresh and is not persisted between browser reloads.

## Data integrity

Automatic suggestions and explicit relationships have different status. Missing compatibility metadata never establishes a verified match. Gain/read-mode strings require source-specific normalization before broad matching. Optical train identity is explicit because headers usually describe only a subset of the setup. Flats need confirmation of unchanged dust, focus/geometry and rotation; timestamps alone do not establish validity. Dark-flat matching must use flat exposure, not light exposure.

Imported masters should ultimately connect to constituent calibration frames and the exact processing parameters. A derived image should connect to original exposures through calibrated, registered and integrated intermediate products when those records exist. A target name or directory proximity alone cannot reconstruct this lineage reliably.

## Delivery stages

1. **Foundation — delivered:** local app, header index, nightly/campaign views, target explorer, explicit optical trains, calibration suggestions/links and basic measured statistics. Version 0.2 adds a thumbnail gallery/viewer, multi-image XISF records and live scan progress. Version 0.3 adds processed-only target cards and scoped scientific plots with measurement coverage. Version 0.4 adds persistent target-cover preferences and a compact session-set builder. Version 0.4.1 expands quality ingestion and adds unit-aware summaries/charts plus reader-cache invalidation. Version 0.4.2 removes the fixed preview pixel limit and adds mapped/sampled scientific previews, disk-backed TIFF decoding and configurable decode estimates. Version 0.5 adds the observing-year dashboard with monthly totals and target activity/exposure cells.
2. **Real-data ingestion:** validate actual folder conventions; adapters for N.I.N.A. logs, session metadata and image-history exports; source provenance/unit mapping; aliases; missing-header reconciliation; full FITS handling.
3. **Archive integrity and scale:** content fingerprints, duplication policy, persistent jobs, SQL pagination, migrations, watched folders and catalog backup/restore. The initial per-image migration already backs up populated v0.1 catalogs.
4. **Calibration and processing:** validity periods, reviewed bulk matches, master-to-input and output-to-session provenance, dark-flat handling and processing-history import where available.
5. **Scientific explorer:** session/campaign/custom-set time-series and distributions, per-filter/night integration and train/filter selection are implemented in v0.3. Next: metric provenance/units, frame rejection, saved queries and exports.
6. **Deployment and polish:** installation package, systemd, configurable UI, localization, optional authenticated LAN access and documented upgrade procedure.

## Next useful user data

A representative folder tree and a small anonymized sample of FITS/XISF headers, one N.I.N.A. metadata/log export if available, master-frame headers and a processed image's metadata will establish reliable adapter mappings. Full raw image transfers are unnecessary for the metadata-design phase.

## Primary references

- N.I.N.A. manual: https://nighttime-imaging.eu/docs/master/site/pdf/Manual.pdf
- N.I.N.A. Session Metadata plugin, maintained source/readme: https://github.com/tcpalmer/nina.plugin.sessionmetadata

The optional plugin documents acquisition details, per-image metrics and weather output. Version 0.4.1 has a dedicated per-image quality CSV/JSON adapter; the AstroVault-specific adjacent sidecar reader remains a separate format. Acquisition/weather reconstruction is not implemented.

## Verified source schemas for quality ingestion

- N.I.N.A. image-history CSV map: https://github.com/isbeorn/nina/blob/develop/NINA.WPF.Base/Model/ImageHistoryPoint.cs
- Per-image Session Metadata records: https://github.com/tcpalmer/nina.plugin.sessionmetadata/blob/main/NINA.Plugin.SessionMetaData/NINA.Plugin.SessionMetaData/SessionMetaDataWatcher.cs
- N.I.N.A. FITS writer (STARFWHM is weather data): https://github.com/isbeorn/nina/blob/develop/NINA.Image/FileFormat/FITS/CFitsioFITS.cs

Export matching is conservative and never infers PSF measurements from another quantity. Source units are retained and separated in plots/aggregates. Actual user-file validation remains outstanding.

## Monthly calendar semantics

Monthly totals and target cells share the same eligible RAW LIGHT population and known exposure values. Every calendar year has 12 explicit buckets. Each frame belongs to its UTC start month (no prorating at month boundaries); local observing-night grouping remains a separate view. Missing timestamps are counted outside the calendar; missing/invalid exposures preserve activity but do not contribute invented integration. Month selection is a UI filter over target rows only; all-target top bars and annual totals remain stable. Gaps in the matrix explicitly mean no indexed acquisitions, rather than continuous Gantt spans.


As of v0.6, additive `calibration_meta` stores master-classification source and inference status. A reader revision forces one metadata rescan without replacing frame IDs or links. The underlying catalog retains all stages; as of v0.9 the calibration view is strictly limited to calibration masters. Inference does not establish processing lineage.

HTTP binding is configured at startup with `--host`/`--bind` or ASTROVAULT_HOST (default `0.0.0.0`, all IPv4 interfaces; `127.0.0.1` restricts to loopback). Host validation accepts local destination addresses, machine names and explicit `--allowed-host` aliases at the actual listening port; same-origin JSON mutation checks remain enabled. IPv6 uses an AF_INET6 server. LAN operation has no authentication and assumes trusted clients.


As of v0.6.1, `static/target-model.js` filters targets by actual present/error-free RAW LIGHT frame UTC dates. Inclusive bounds and equipment matching operate on the same acquisition subset. Period summaries are view-local and preserve catalog totals and cover preferences. The browser needs no new API or metadata rescan.


As of v0.7, `equipment.py` extracts reported component choices and groups raw acquisition signatures. An additive `train_defaults` table maps exact equipment signatures to saved immutable train profiles. Defaults affect only unassigned raw lights and are applied at scan completion; existing IDs, assignments and relationships are retained. Missing metadata is part of the signature, so the same reported telescope/camera cannot automatically distinguish unreported physical differences.

`coverage.py` provides an offline numbered-entry view via GET `/api/coverage`, with bundled identifier aliases, numeric ordering, global denominator/numerator and server pagination. It uses only valid target aggregates from the existing snapshot and processed-only covers, without altering acquisition totals. Identity matches are designation-based and do not imply a verified sky footprint. Reference mappings are cached; per-archive matches remain current. The browser ignores stale asynchronous coverage responses.


As of v0.8, `archive.py` provides scoped registered-file listings and folder counts via GET `/api/files`, without filesystem traversal. Ancestors and derived descendants are walked separately to prevent unrelated sessions entering through a shared calibration node. File records paginate by 100.

`tasks.py` derives current suggestions from a snapshot, quality preferences and processing provenance. Additive `todo_state` and `todo_preferences` tables preserve decisions, notes and manual tasks. GET `/api/todos`, POST `/api/todos` (create/update/verify), and POST `/api/todo-settings` expose the review workflow. Hash verification reads registered candidate files with before/after change checks; it never deletes data. Metadata/size candidate grouping is not itself proof of duplication. Verification is version-scoped and matching raw calibration timestamps avoids grouping every independent flat or bias exposure as a copy.

`archive-model.js` derives slideshow metadata from confirmed processing ancestry when present, or explicitly labeled per-target acquisition history otherwise. `slideshow.js` owns a modal presentation and an optional user-gesture native fullscreen request, image preloading, timers, keyboard controls and corner overlays. Rejected fullscreen requests fall back to viewport display. Source files and processing metadata remain unchanged.


As of v0.9, `assets.py` provides strict calibration-master and processed-format inventories via GET `/api/assets`. Session associations traverse recorded ancestry from actual session light members. `duplicates.py` centralizes candidate batching for both Todo and master review; version-matched saved SHA-256 evidence separates suspected, confirmed and byte-different groups. Physical XISF containers are compared once while session lineage stays image-member-specific. `asset-model.js` repeats the page eligibility rules before filtering; `assets.js` renders distinct inventories with actual preview thumbnails and restricts viewer navigation to the eligible inventory. The gallery remains the broad visual acquisition browser. No schema migration or reader revision is needed.

Archive unregister (v0.9.1) adds an additive `frames.unregistered` flag. Removing roots and updating visibility are transactional; `frames()` and `links()` exclude detached records. Re-registration restores matching physical paths without rebuilding IDs or relationships. Remaining overlapping roots keep their images active. Folder mutation endpoints share the scan-state lock and return 409 during scans. This is reversible catalog detachment, with no filesystem deletion.

Quality selection (v0.10): `selection.py` stores additive `quality_thresholds` and immutable `stacking_sets` manifests. Scopes resolve raw frame membership from catalog sessions/campaigns or validate explicit sets; keying uses stable minimum frame IDs or sorted-membership hashes. `quality-model.js` mirrors strict min/max/equality/unknown semantics for interactive preview; stack creation always re-evaluates persisted server rules. Pointer handlers convert screen coordinates through SVG screen CTMs, update linked markers during capture, and persist on release. SVG timelines and distributions expose accessible slider lines. Exports check active catalog membership, source size and max(source, adjacent JSON sidecar) mtime; multi-member physical files cannot be reduced to plain paths. HTTP mutations share scan locking.

Processing assignment (v0.10.1): `processing.py` validates complete bulk additions, checks the proposed relationship graph for cycles, and commits links plus session completion atomically. `session_processing` stores reviewed IDs separately from actual inputs so rejected LIGHTS are not asserted as contributors. Todo completion accepts available non-calibration MASTER/PROCESSED output ancestry plus reviewed IDs with a confirmed output; target thumbnails alone do not establish session provenance. `frame_classifications` overlays detected stage/kind in `frames()` and survives scans without modifying source metadata. A single-target confirmed ancestry can drive processed-target association.

Appearance (v0.11): `theme.js` applies browser-local Dark/Light/System preference before stylesheet loading. The shared semantic palette in `themes.css` controls both CSS surfaces and SVG series colors. System-media events affect only the System choice; storage events synchronize tabs. Storage failure falls back to in-memory selection. Theme changes require no catalog mutation or rerender, so open dialogs and chart selections remain intact.


Session contents (unreleased): `sessions.py` derives, per snapshot and without persisting anything, which calibration frames, stacked lights, processed images and WBPP logs belong to each session and campaign. Evidence levels are *confirmed* (stored links), *documented* (WBPP log or WBPP intermediate files), *matched* (exactly one best candidate), *ambiguous* (several equally ranked candidates) and *missing*. Calibration candidates must pass the same metadata compatibility check as the single-frame suggestions. Raw calibration frames are grouped into sets (kind, night, filter, exposure, folder) and ranked by shared folder depth below the archive root, then by date distance; a single master at the top rank is preferred over raw sets of equal rank. Flats are evaluated per filter and darks per exposure; bias and dark-flat frames are listed only when found.

`wbpp.py` stores tolerant log extracts in the additive `stack_logs` table (`null` for non-WBPP `.log` files, so they are not re-read). It does not depend on log wording: it records each referenced image path and whether the line reports rejection or exclusion. `PathIndex` resolves paths by longest matching trailing path components, and maps intermediate names (`_c`, `_cc`, `_d`, `_r` …) back to the original acquisition. A stack's inputs are the log's raw lights that agree with the master's filter, binning and exposure (WBPP name tokens first, header fallback) and, for named stacks, its target. Real integration is the sum of the input exposures when the count agrees with `NCOMBINE`. Otherwise it is `NCOMBINE × EXPTIME`, labelled as estimated. Processed images join a session only through stored lineage (directly or via a documented stack); otherwise they are listed as same-target results.

`coordinates.py` reads pointing from XISF `Observation:Center`, WCS `CRVAL1/2`, `RA`/`DEC` and `OBJCTRA`/`OBJCTDEC`, stored in the additive `ra`, `dec` and `coordinate_source` columns. Target centres are robust medians of named light frames. An unnamed light, stacked light or processed image is assigned to a target when one target lies within the configured radius, or when the nearest is at most half as far as the next. Otherwise the candidates are shown. Named lights whose pointing lies outside their own target's radius but within another's are flagged. Coordinate assignment changes only the derived snapshot target, never stored metadata.

New stage `INTERMEDIATE` covers WBPP calibrated/registered/cosmetized lights (folder names or calibrated/registered filename suffix). An explicit `AVSTAGE` always takes precedence.
