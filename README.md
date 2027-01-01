# AstroVault

A local web application that runs on Linux, Windows and macOS, for cataloging astrophotography acquisitions, calibration assets and processed images. Version **0.22.0** says **what a named asteroid or comet is**, with links to read more, and fixes the search for moving objects, which could use up all memory. Version 0.21.0 adds **installers** for Linux, Windows and macOS; Windows and macOS are in beta. Version 0.20.2 puts AstroVault under the GPL-3.0. Version 0.20.1 fixes scans that stopped at disks you may not read. Version 0.20.0 adds **movies of moving objects**, reports far fewer false ones, lets **Sky** hide single images and fill the screen, and follows archive disks that are mounted under another name. Version 0.19.0 adds **Objects in images**, which finds and outlines the galaxies, nebulae and clusters in your stacks, **Moving objects**, which finds asteroids and comets in the lights of a session, **Sky**, which shows all stacked images at their place among the stars, and an export of Best stack selections to PixInsight's WBPP. Version 0.18.0 adds **Frame series**, a plot type that numbers the lights in order of time instead of showing the gaps between sessions, and starts new quality limits in the useful direction. Version 0.17.0 adds **Stacking status**, a list of the sessions that still need stacking, with a Todo list that follows the same rules, marks meridian flips in the charts and lets Ask AI use a newer local model and count observing nights. Version 0.16.0 adds **Best stack**, a game to find the best selection of lights for a session with predicted and measured quality scores and test stacks made by PixInsight, finds satellite and airplane trails, measures lights in the background, reads the guide scope from PHD2 guide logs, gives filters their own chart colors and makes the left menu configurable. Version 0.15.0 adds **Equipment review**, where duplicate device names are merged, devices are described and mounts, capture software and processing software get their own categories, lets saved optical trains be removed, and shows in **Catalog coverage** how many objects can be reached from your home position. Version 0.14.0 makes each optical train either monochrome or color, with filters kept per frame instead of per train, renames the image pages to **Browse images** and **Processed outputs** and links them both ways, and lets Ask AI answer what belongs to a session. Version 0.13.0 adds **Ask AI**, a chat with a local vision model (Ollama) that answers questions about your archive and images and remembers the conversation, proposes which raw lights to exclude from stacking based on each session's statistics, and loads pages much faster. Version 0.12.1 attributes WBPP crop and drizzle stack variants to their sessions. Version 0.12.0 shows what belongs to each session and campaign (calibration, stacked and processed images, WBPP logs) with clear evidence levels, reads PixInsight WBPP logs to report the real integration time of stacked images, assigns unnamed lights to targets by coordinates and scans much faster with visible progress. Version 0.11.1 listens on all IPv4 interfaces by default so the UI is reachable on your LAN. Version 0.11.0 adds interactive session/campaign quality thresholds, linked rejected-frame charts and saved LIGHT selections for stacking. Browse images, Processed outputs, Calibration library, multi-folder import, Todo, slideshow and archive statistics are retained.

Original images are indexed in place and never moved, renamed, deleted or written by AstroVault.

Project resources: [website](https://henryleinen.github.io/AstroVault/), [changelog](CHANGELOG.md), [contributing](CONTRIBUTING.md), [architecture](docs/architecture.md), [licensing](docs/licensing.md).

AstroVault is free software under the [GPL-3.0](LICENSE).

**Do you use AstroVault? Please tell us:** [say hello on GitHub](https://github.com/HenryLeinen/AstroVault/discussions/2), and mention your telescope and camera if you like. AstroVault sends nothing by itself, so this is the only way we learn about it.

## Screenshots

AstroVault has a dark and a light appearance. You choose it in the settings, or let it follow your system.

| Dark | Light |
|---|---|
| ![Target explorer in dark mode: covers, integration time, sessions and filters of six targets](docs/screenshots/targets-dark.webp) | ![The same page in light mode](docs/screenshots/targets-light.webp) |

**Targets** shows your processed image, integration time, sessions and filters for each object.

![Markarian's Chain with 27 galaxies outlined and named](docs/screenshots/objects.webp)

**Objects in images** finds the galaxies, nebulae and clusters in your stacks and outlines them.

| | |
|---|---|
| ![Stacked images at their place in the sky, with an equatorial grid](docs/screenshots/sky.webp) | ![The asteroid (5692) Shirao, with its type, size, orbit, links and movie](docs/screenshots/moving-objects.webp) |
| **Sky**: all stacked images at their true place, size and orientation. | **Moving objects**: asteroids and comets in the lights of a night, what is known about them, and a movie. |
| ![Charts of single lights beside the predicted quality of the selection](docs/screenshots/best-stack.webp) | ![Charts of HFR, guiding, temperature and FWHM, colored by filter](docs/screenshots/statistics.webp) |
| **Best stack**: which lights should go into the stack, with the predicted quality. | **Statistics**: measurements of every light, colored by filter. |
| ![Session with its calibration frames and the evidence for each](docs/screenshots/session-contents.webp) | ![Overview with total integration, targets, sessions and quality](docs/screenshots/overview.webp) |
| **Session contents**: calibration frames and stacks of a night, and how certain each link is. | **Overview**: the whole archive in numbers. |

The screenshots show the archive of Henry Leinen. All astrophotographs in them © Henry Leinen.

## Install

One command installs AstroVault for you alone, without administrator rights. It brings its own Python and changes nothing in the one you may have.

**Linux and macOS** – open a terminal and enter:

```bash
curl -LsSf https://raw.githubusercontent.com/HenryLeinen/AstroVault/main/astrovault/installer/install.sh | sh
```

**Windows** – open PowerShell or the command prompt and enter:

```powershell
powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/HenryLeinen/AstroVault/main/astrovault/installer/install.ps1 | iex"
```

Then start **AstroVault** from the application menu (Linux), the Start menu (Windows) or the Applications folder in your home folder (macOS). It opens in your browser. In **Settings & import**, add your image folder and select **Scan archive**.

- **Reachable from this computer only.** To open it from other devices, start it by hand as described below.
- **Quit** at the top of the Settings page ends AstroVault. Closing the browser page does not.
- **Update:** enter the same command again. The catalog is kept.
- **Remove:** `sh ~/.local/lib/astrovault/uninstall.sh` on Linux and macOS, **Settings > Apps** on Windows. The catalog and your images stay.

**Windows and macOS are in beta.** All automatic tests run on both, but nobody has used them with a real archive yet, and the functions that use PixInsight (test stacks, finding the sky position) are untested there. Please [report what does not work](https://github.com/HenryLeinen/AstroVault/issues). macOS 14 or newer and 64-bit Windows 10 or newer are needed.

The installers are short scripts that you can read first: [install.sh](astrovault/installer/install.sh), [install.ps1](astrovault/installer/install.ps1).

## Start by hand on Linux

This way needs Python **3.11 or newer** and suits a server or development. The launcher installs dependencies into an isolated virtual environment. Clone this repository or extract a source download, then open a terminal in the `AstroVault` directory:

```bash
python3 --version
bash start.sh
```

The first launch downloads NumPy, Pillow, Astropy, the XISF decoder (with LZ4/Zstandard support), tifffile and imagecodecs. The launcher also installs new requirements when upgrading an existing environment. If Linux reports missing venv support, run `sudo apt install python3-venv` and retry. No administrator rights are used by the launcher itself. Later launches reuse the environment.

Open **http://127.0.0.1:8787** in a browser on that computer, or **http://<server-LAN-IP>:8787** from another computer on your network. In **Settings & import**, register an image directory, then select **Scan archive**. Create optical trains, assign them to processed/master images in **Processed outputs**, and assign raw-light sessions in **Sessions & campaigns**. Source paths are paths on the server, not browser upload paths.

The default listen address is `0.0.0.0`, so the UI is reachable from other computers on your LAN. To restrict it to this computer or to one interface:

```bash
# This computer only (loopback):
bash start.sh --host 127.0.0.1 --port 8787
# Or bind to one interface only:
bash start.sh --host 192.168.1.20 --port 8787
# Environment alternative:
ASTROVAULT_HOST=127.0.0.1 bash start.sh
```

Use `http://<server-LAN-IP>:8787` in the client browser. `--bind` is an alias for `--host`; command-line values override the environment. IPv6 addresses are supported, for example `--host ::1` and browser URL `http://[::1]:8787`. `--host ::` listens on IPv6 interfaces (IPv4 availability depends on Linux configuration). The chosen bind address applies after restarting the server.

The local destination IP, localhost and the machine hostname are accepted HTTP hosts. For a custom DNS alias, add `--allowed-host astro.example` (repeatable, hostname only). Unknown HTTP hosts and cross-origin writes remain rejected. There is no authentication: expose the app only to trusted networks. An SSH tunnel remains an alternative when available.

### Database and rescanning

Default database: `$XDG_DATA_HOME/astrovault/catalog.sqlite3`, or `~/.local/share/astrovault/catalog.sqlite3` if the variable is unset. On Windows it is `%LOCALAPPDATA%\AstroVault\catalog.sqlite3`, on macOS `~/Library/Application Support/AstroVault/catalog.sqlite3`. Preferences, registered roots, optical trains, assignments and relationships are stored there.

```bash
bash start.sh --port 8787 --db /path/to/catalog.sqlite3
bash start.sh --scan
```

The second command scans registered roots once and exits. Avoid starting it while a web scan is in progress. Back up the database with SQLite's backup API, or stop the application before copying the database and its WAL files. Cached metadata can be rebuilt, but equipment assignments, manual relationships and cover preferences need the database backup.

## Upgrade from earlier versions

With the installer: enter the install command again. If you started AstroVault by hand so far, you can switch to the installer; it uses the same catalog. By hand:

1. Stop the running AstroVault process with Ctrl+C.
2. Extract this update into a **new directory**, keeping the old application directory as a fallback.
3. Run `bash start.sh` from the new `AstroVault` directory. The default database location is unchanged, so registered roots, optical trains and relationships are retained. If you previously used `--db`, pass exactly the same path again.
4. Select **Scan archive** once to reindex XISF containers and retry files that failed previously.

**Upgrades to 0.12.0:** run **Scan archive** once. A reader revision change reclassifies WBPP intermediate frames (no longer counted as raw lights) and processed XISF files, records coordinates and indexes GIF images and WBPP logs. Existing assignments, links and cover choices are retained.

**All upgrades to 0.6.0:** run **Scan archive** once to recognize previously cached stacked calibration files. Existing records, cover choices, equipment assignments and manual links are retained. The new reader revision automatically schedules unchanged images for metadata re-reading on that first scan. Further scans are incremental.

When upgrading from version 0.1, the first launch migrates the per-file catalog to `(physical path, image index)`. Existing frame IDs become index 0 and retain their equipment assignments and links. Before migrating a populated database, AstroVault saves `catalog.sqlite3.pre-v0.2.sqlite3` beside it (or your custom database filename plus that suffix). The upgrade is transactional. Newly discovered additional images need their own train assignments. A file whose image order changes is identified by index; content-based identity/reconciliation is not implemented.

## Implemented

- A compact observing-year dashboard: 12 monthly integration bars aligned with a target-by-month exposure matrix, year selector, target search, month filtering and exact exposure/frame-count details.
- Responsive dark web UI with overview, targets, sessions/campaigns, image browser, processed outputs, calibration library, optical trains and preferences.
- Recursive, background, incremental metadata scans of registered roots. FITS (`.fits`, `.fit`, `.fts`) primary headers and multi-image XISF FITS keywords are read without decoding image pixels.
- Persistent per-target cover preferences with a visual chooser and an automatic-selection option. Choices survive rescans and restarts, are used on target cards and session target thumbnails, and never point to raw/calibration frames.
- Compact target/session/campaign combo boxes with Add session, Add campaign sessions, removable session chips and Clear set. Campaign additions deduplicate existing sessions; selection uses target/night/train identities instead of transient row indices.
- Processed-only target cards and target-specific processed galleries. Raster PNG/JPG/JPEG/GIF/TIF/TIFF assets are preferred over explicitly processed FITS/XISF assets. Targets without a processed match show a placeholder; raw/calibration frames never act as fallback covers. Explicit processed-only objects are listed even without raw acquisitions.
- A searchable, paginated thumbnail gallery, configurable tile sizes, a larger image viewer with keyboard navigation, and metadata links. FITS/XISF previews have auto-stretched and linear display modes.
- On-demand JPEG previews cached outside the source directories. FITS primary images, gray/RGB XISF images (including compressed/shuffled data), TIFF, PNG and JPEG are supported.
- Live progress: indeterminate folder discovery followed by file counts/percentage, current path, elapsed time, indexed/unchanged/error counts and an expandable error report. Scan totals count physical files; a multi-image file can produce several records.
- TIFF, PNG, JPEG and GIF file cataloging as processed assets; adjacent JSON metadata sidecars supply target and provenance details.
- Frame types: light, dark, flat, bias and dark-flat; stages: raw, master, processed. Original header fields are retained.
- Nightly target sessions grouped by observing night and equipment. Early-morning exposures default to the previous night using the configurable local noon boundary. UTC acquisition times are retained.
- Consecutive-night target campaigns, including different optical trains. Target names must currently agree exactly.
- Target name/train search and sorting by integration, name, recency or session count. Session search and date ranges. Frame search, frame/stage filters and sorting.
- Equipment review: confirm the equipment names reported in headers, merge duplicates such as `(USB2.0)` variants, and collect specifications from headers and the local AI model.
- Complete named optical configurations: telescope, mount, camera, sensor type (monochrome or color), filter wheel, guide scope/camera, focuser, rotator and notes. Filters are recorded per frame, not per train. Batch assignment to frames; create a new configuration when equipment changes.
- Calibration candidates with explicit matching reasons and unknown fields. Masters rank ahead of individual calibration frames. No automatic confirmation.
- Manual many-to-many calibration and processing provenance links, including masters to their source frames. Cycles are rejected.
- Total raw-light integration, annual integration, unique nights, target-session count, per-session integration and available quality/temperature ranges.
- Quality enrichment from N.I.N.A. image-history CSV and per-image Session Metadata CSV/JSON, with filename matching, source/unit provenance and conflict diagnostics.
- Overview summaries now include FWHM, star count and eccentricity alongside the other metrics.
- Time-series and frame-series scatter plots and histograms for HFR, FWHM, guiding RMS, sensor temperature, eccentricity and detected stars. Graph individual sessions, whole campaigns or custom session sets built with compact selectors; filter by optical train and filter. Graphs include min/median/max and measurement coverage, plus integration bars by filter and observing night. Hover over time-series dots for frame details. No graphing CDN or additional runtime dependency is needed.
- Import error reporting, missing-file flags and offline-root retention. A rescan does not erase relationships or equipment assignments.
- Archive disks that are mounted under another name (`/run/media/you/Photos` instead of `/run/media/you/Photos1`) are recognized while AstroVault runs and at every scan. The paths in the catalog follow only when at least 90 % of a sample of files from all missing folders have the same place, size and time on the mounted disk. If two mounted disks match equally well, or the catalog already has entries for the new place, nothing is changed and the reason is printed. Network folders are not searched.

## Monthly observing-year dashboard

The **Overview → Your observing year** section combines monthly totals with a compact Gantt-style target matrix:

- Choose a year; the newest acquisition year is selected initially.
- The 12 top bars show known raw-light integration for each month across **all targets**. Empty months remain visible.
- Each target has a row. A colored cell means it was imaged that month; brighter cells indicate more integration, and the cell label gives its duration. Months without acquisitions remain empty—there is no implied continuous observation between active months.
- Select a month bar to narrow the rows to targets active in that month, sorted by that month's integration. Clear the selection with × to return to all target rows.
- Select a target cell for its integration in seconds and recorded frame count. Search narrows target rows without changing the all-target monthly bars.
- Annual target totals appear at the right. The matrix has sticky month labels and a bounded scrolling area, with horizontal scrolling on narrow screens.

Only available, successfully indexed **RAW LIGHT** records contribute. Processed products, masters and calibration frames cannot inflate acquisition totals. The aggregation assigns each frame's complete exposure to the month of its **UTC acquisition start**, matching the existing annual dashboard; it is not grouped by local observing-night date and does not split a frame across a month boundary. Parallel trains accumulate integration independently of elapsed wall-clock time.

Missing acquisition dates are excluded and counted in a note. A target/month with unknown exposure remains visible as activity, marked `?`; partially known exposure is marked `+?`. Unknown durations are not invented as zero. All 12 months are retained even if no acquisition occurred. These views are computed from existing catalog metadata, so upgrading does not require a rescan solely for this feature.

## Targets and processed images

Open **Targets** to browse processed covers. **Choose cover** opens a visual picker for that target's processed images. Select an image and choose **Save cover** to use it as the target card and session target thumbnail. **Automatic selection** restores the default preference order. The choice is stored per target in the catalog database and survives rescans/restarts. If that file becomes unavailable or no longer matches the target, an automatic processed cover is shown while the original preference is retained. If the file returns with the same catalog identity, it becomes the cover again. Renamed/reordered assets may need to be selected again.

**Processed images** opens that target's gallery; **Sessions & graphs** opens its compact acquisition selector. Targets remain visible when no processed image exists, using a placeholder rather than a raw frame.

Association order is explicit `OBJECT` metadata first, then a unique known target name in the filename, then the nearest matching directory within registered roots. Catalog spellings such as M31 / M 31 and NGC7000 / NGC 7000 are normalized for matching. Token boundaries prevent M1 from matching M101. Multiple possible target matches are left unassigned. A filename/folder suggestion is only a display association; it does not create processing-lineage links or overwrite the original metadata. Covers label their association source.

To make an association explicit, add an adjacent sidecar such as `final.png.json` containing `{"OBJECT":"M 31"}`, then rescan. Processed FITS/XISF images must additionally have `"AVSTAGE":"PROCESSED"` when their embedded headers do not distinguish them. A sidecar applies to all indexed images in its container. Processed calibration files do not become target covers.

## Session and session-set graphs

Open **Sessions & campaigns**, choose a target (or All targets), then pick a session or campaign from the combo boxes. **Add session** adds that session to your statistics set. **Add campaign sessions** adds all sessions in the displayed campaign, once each. Use the × on a selected session chip to remove it, or **Clear set** to remove every session. Graphs update immediately. **Graph session** and **Graph campaign** preview one scope without changing your set. The statistics panel also retains its scope selector.

Search and date filters narrow the available choices; they do not remove existing selections. A campaign is added in full, including nights outside a narrower picker date filter. The selected-session area has a bounded scroll region. Custom statistics sets survive in-page navigation and catalog refreshes while their target/night/train identities remain valid; they are browser-session working state and are not saved across a browser reload or application restart. Cover preferences, in contrast, are stored in the database. Campaigns group the same target across consecutive nights; a custom selection can span arbitrary nights, targets and trains.

The filter and optical-train controls affect the plotted frames, range summaries and exposure bars together. Time-series dots represent available measurements at UTC acquisition times and are colored by filter/train combination. Dots are not connected across nights. Distributions pool the currently selected frames; use the filters for instrument/filter-specific comparisons. Units are imported when explicitly supplied (for example `FWHM Unit=Pixels` or `Arcseconds`, or `FWHMPixels`). Otherwise HFR/FWHM/guiding RMS are labeled **as recorded**. Distinct units are plotted and summarized separately, with no implicit conversion. Sensor temperature remains in °C, eccentricity dimensionless and star counts in counts.

A dashed vertical line in the time series marks a **meridian flip**: the mount changed the side of the pier (`PIERSIDE` in the header, written by N.I.N.A. and others) between two lights of the same target and night. The line stands in the middle of that gap, whichever filter is selected; point at it for the times. Without `PIERSIDE` no line is shown.

Missing measurements are omitted with an explicit measured/selected-frame count. Integration bars sum known raw-light exposures only; missing exposures are flagged. Processing outputs never add acquisition time. Time and frame series show at most 2,000 sampled points per metric, while summaries and histograms use all valid selected values. No missing HFR, seeing, guiding or weather measurements are calculated from pixels in this version.

## Large-image previews

The old `Preview limit: 80 megapixels per image` error is removed in v0.4.2. The output remains a small display preview; the source resolution does not change.

- **FITS:** sample the read-only primary image mapping, applying FITS scaling only to sampled values.
- **Uncompressed attached XISF:** map the selected image's samples, respecting byte order, planar/interleaved storage and supported checksums. The whole image is not copied into a NumPy allocation.
- **TIFF:** map compatible uncompressed image data directly. Compressed/tiled grayscale/RGB TIFFs decode into a temporary disk-backed array under the preview cache, with one decoder worker. This needs temporary disk space approximately equal to the decoded image size; temporary files are removed after rendering or failure. Codec segment buffers are checked against the memory estimate. TIFF MINISWHITE orientation and EXIF orientation are preserved for supported paths.
- **JPEG:** request a reduced-resolution decode before resizing and orientation handling.
- **PNG/other raster formats:** check mode/dimensions against the estimated decoding budget before loading pixels, then reduce before creating an orientation copy. These formats can still require a full decode.
- **Compressed/embedded XISF:** the general decoder still allocates full pixel/compression buffers; estimate their size and refuse a decode exceeding the budget with an actionable message.

Full-decode/codec estimates default to **1024 MiB**. If a particular compressed image requires more and your computer has enough RAM, restart with a larger budget, for example:

```bash
ASTROVAULT_PREVIEW_MEMORY_MB=2048 bash start.sh
```

This setting is an allocation estimate, not a process-wide RSS limit: libraries, operating-system mapping/page caches and codec internals also use memory. Mapped previews are not rejected solely for a large total pixel count. Arbitrary cubes/complex samples and unsupported encodings remain outside the supported preview formats. Only one source is decoded at a time by the preview service; previews are cached. No source pixels are rewritten, downscaled or converted on disk.

Regression tests include actual 100 MP TIFF, PNG, FITS and uncompressed XISF containers, compressed floating-point RGB TIFF, planar TIFF/orientation handling, checksum validation and early memory-budget rejection.

## When quality charts have no measurements

Version 0.4.0 only read a narrow set of header names; its overview also omitted star count and eccentricity. Version 0.4.1 corrects those gaps. A chart still needs actual recorded values: N.I.N.A. image-history or plugin measurements are not necessarily embedded in your raw image headers.

1. Upgrade and run **Scan archive** once to refresh the old metadata cache.
2. If values remain absent, place an existing N.I.N.A. image-history CSV or per-image Session Metadata export under a registered archive root. CSV files are considered automatically; JSON auto-discovery recognizes filenames containing `ImageMetaData` or `ImageHistory` (case-insensitive).
3. Alternatively register a CSV/JSON file explicitly under **Settings & import → Quality metadata exports**, then scan. Paths refer to the Linux server. The plugin's per-image JSON format is a top-level list of records, distinct from AstroVault's adjacent image-specific metadata sidecars.
4. Review the scan's quality report (matched/unmatched/ambiguous rows, conflicts) and **Browse images → preview → Metadata & relationships → Quality measurements** for the exact source/key/unit of each value.

Exports must identify images using `Filename`, `FilePath`, `ImageFilename`, `ImagePath` or `File`, and contain recognized metric columns. N.I.N.A. image-history `Filename`, `HFR`, `Stars`, `FWHM`, `HFR Unit` and `FWHM Unit`, and plugin `FilePath`, `DetectedStars`, `FWHM`, `Eccentricity` and guiding fields are recognized when present. Older exports may omit FWHM or eccentricity entirely.

Exact source paths (including paths relative to the export) are preferred. Windows paths can match a unique indexed basename after transfer to Linux. Duplicate basenames are not guessed. Multi-image containers need an explicit zero-based `ImageIndex` to disambiguate their member images. Embedded measurements take precedence; exports fill missing fields only. Conflicting export values/units remain unknown. Changed or removed exports rebuild their previously imported values on the next scan. Header keys, source filenames and unit labels are retained for inspection.

`STARFWHM` in N.I.N.A. represents an observing-conditions/weather measurement and is deliberately **not** substituted for the image's measured FWHM. Invalid/sentinel values such as NaN, negative star counts or nonpositive FWHM are excluded; a real zero star count is retained. No FWHM is derived from HFR, and no star detection or PSF fitting is performed by this release. If neither images nor exports contain a metric, it cannot be plotted yet; provide a representative header/export to extend source mappings.

Quality exports are bounded to 50 MiB and 100,000 rows per file. Flat per-image records are supported; arbitrary nested JSON, event logs, weather timelines and acquisition-summary reconstruction are not implemented.

## Metadata rules

Header values take priority over directory or filename assumptions. `OBJECT`, `IMAGETYP`, `DATE-OBS`, `EXPTIME`/`EXPOSURE`, `TELESCOP`, `INSTRUME`, `FILTER`, `GAIN`, `OFFSET`, `XBINNING`, `YBINNING`, `NAXIS1/2`, `CCD-TEMP` and `READMODE` are normalized. Quality keys include HFR/FWHM pixel variants, `ECCENTRI`/`ECCENTR`/`ECCENTRICITY`, `STARS`/`STARCNT`/`STAR_CNT`/`STARCOUNT`/`DetectedStars`, and `GUIDERMS` when present. Extended FITS `HIERARCH` names and scalar NINA/image/SubframeSelector XISF properties are supported for recognized quality keys. Adapter mappings and units must be validated against your real files before treating these as cross-source comparable quantities.

`DATE-OBS` without an offset is interpreted as UTC. No filesystem modification time is substituted for a missing acquisition date. HFR and FWHM remain separate measurements. Sensor temperature is not labeled as ambient temperature.

An adjacent sidecar `image.fits.json` or `final.tif.json` is an **AstroVault-specific** JSON object, not a generic N.I.N.A. plugin export. Example:

```json
{
  "OBJECT": "M 31",
  "IMAGETYP": "LIGHT",
  "AVSTAGE": "PROCESSED",
  "DATE-OBS": "2026-10-31T22:30:00Z",
  "FILTER": "RGB"
}
```

Sidecar fields override embedded fields for normalization. Keep original files and their sidecars together. `AVSTAGE` is an explicit AstroVault field with values `RAW`, `MASTER`, `PROCESSED`; `IMAGETYP=MASTER DARK` etc. also recognizes master status. FITS/XISF files default to raw unless explicitly marked otherwise or recognized as inferred calibration masters (see Stacked calibration library below). A processed FITS/XISF must therefore be marked with a sidecar if its header does not distinguish it. No inference from a filename alone establishes processing lineage.

### Calibration compatibility

Common checks: camera (names confirmed as one device in the equipment review count as the same), gain, offset, both binning axes, dimensions and readout mode. Darks additionally require matching exposure (absolute tolerance 0.001 seconds) and sensor temperature (configurable tolerance). Flats additionally compare filter and the assigned optical train. Flat candidates **always require manual review** for dust pattern, orientation and unchanged optical geometry. A named equipment configuration cannot prove these conditions. Date distance has a configurable maximum. Missing values produce an unknown/review flag; conflicting known values reject a suggestion. Bias candidates do not require matching exposure.

This version proposes calibration *candidates*, not a guarantee of calibration validity. It does not scale darks or create masters. Dark-flat assets are cataloged and can be linked manually; automatic flat-to-dark-flat/bias matching is a later step.

## Known limits and next iterations

This is an initial implementation, not the finished full archive system.

1. Validate import against representative N.I.N.A. FITS/XISF, Session Metadata plugin exports, image-history CSV and logs. Per-image CSV/JSON quality exports are supported; acquisition summaries, sequence files, weather logs, N.I.N.A. event logs and PHD2 logs are **not yet parsed**. FITS extension images, tiled/compressed FITS, general XISF-native acquisition-property normalization and camera-native raw formats are not supported yet (recognized scalar quality properties are supported). Multi-image XISF is supported: each top-level image has its own index, metadata, preview and catalog record; nested thumbnails/previews do not count as acquisitions.
2. Add explicit campaign/session editing, target aliases and coordinate-aware identity. Current sessions are computed views with no persistent IDs; same-target blocks on one night and train are grouped together. Session end currently means the last exposure's start, not its completion. True elapsed/active/overhead time is not calculated.
3. Add reviewed batch calibration assignment, master lineage import from processing records and optical-configuration validity intervals. Current links operate per image.
4. Add rejection flags, accepted/rejected exposure totals, additional plot types, analysis-algorithm provenance and quality-report export. Session/campaign time-series, distributions, filter-specific integration and custom session sets are implemented. Gallery previews are display derivatives capped at 384 px (tiles) or 1400 px (viewer), without the former 80-megapixel source-image cutoff. Large FITS/uncompressed attached XISF sources are mapped and sampled; TIFF sources are mapped directly where possible or decoded to a temporary mapped file. PNG/other raster and compressed/embedded XISF decoding remain subject to an estimated memory budget. Arbitrary cubes/complex samples are unsupported. CFA mosaics are shown in grayscale; there is no debayering or color calibration. Unsupported preview encodings leave metadata accessible and show an explanatory error when opened. Preview cache files may be deleted while the app is stopped; they are regenerated on demand. No cache size quota is implemented yet.
5. Add file hashing, duplicate-content handling, directory watch, resumable scan jobs and permission-error coverage. Incremental detection currently uses path, file size and modification time (plus sidecar modification time). Copies at different paths are separate records and can inflate integration. Mountpoints that exist but are empty cannot be distinguished reliably from intentionally emptied folders.
6. Add SQL-backed pagination and scalable aggregate queries before large production archives. Current API returns the whole catalog; gallery pagination shows 48 images per page, and the table renders at most 500 matching rows. The gallery is paginated in the browser, not in SQL. Quality summaries span the selected catalog globally and should not be interpreted as calibrated cross-instrument comparisons.
7. Add richer saved filters, charts, export, optional German localization, optional LAN authentication and a packaged systemd/Docker deployment.

No user dataset was available during implementation. Regression tests use synthetic headers and image pixels. Browser checks verify monthly year switching, target search, compact layout, exact cell details, month-to-target filtering and missing-exposure markers with synthetic data. Other browser checks also verify the overview summaries and session graphs for all three metrics recovered from a CSV when the image headers contain none. Other checks cover cover picking/saving, compact target/session/campaign selectors, set add/remove/clear behavior, processed target cards, target galleries, session/campaign/custom-set graphs, filter-specific distributions, gallery layout, preview/stretch controls, search and scan report using a synthetic API fixture; the real Python API is tested separately. Import compatibility with your actual files still needs validation.

## Validation

```bash
.venv/bin/python -m unittest discover -s tests -v
node --check astrovault/static/app.js
node --check astrovault/static/explorer.js
node --check astrovault/static/charts.js
node tests/test_charts.cjs
node --check astrovault/static/session-model.js
node tests/test_sessions.cjs
node --check astrovault/static/monthly.js
node --check astrovault/static/dashboard.js
node tests/test_monthly.cjs
```

The 114-test Python suite covers import/source preservation, metadata/quality provenance, units, sessions, exposure accounting, previews, target covers, file scoping, Todo reviews, equipment defaults, catalog coverage, strict asset-page eligibility, confirmed calibration ancestry, duplicate-verification invalidation and HTTP behavior. JavaScript checks cover charts, session sets, monthly summaries, target intervals, slideshow metadata and asset filters. Node is needed only for these checks, not to run AstroVault.

See `docs/architecture.md` for the domain model and development roadmap.

### Stacked calibration library

Calibration library shows only **MASTER** DARK, FLAT, BIAS and DARKFLAT records. Type filters are calibration-only; raw frames, light stacks and final processed outputs cannot be selected on this page. All original frames are still indexed. Masters can be anywhere beneath a registered root, including near lights under one night's folder; there is no requirement to duplicate them in each night of a campaign.

Explicit `AVSTAGE` overrides stage inference. `IMAGETYP`/`FRAME` containing MASTER identifies an explicit master. Otherwise calibration frames can be inferred as masters from `NCOMBINE`, `NSTACK` or `STACKCNT` (integer input count ≥2), a filename such as `masterFlat`, `dark_master`, `stacked_bias`, `integrated_flat` or `masterDarkFlat`, or an immediate folder named `master`, `masters`, `masterframes`, `mastercalibration` or `stackedcalibration`. Generic Darks/Flats/Bias folders alone do not imply a stack. Known LIGHT headers are never promoted by a calibration filename. A filename conflicting with a known calibration type leaves the stage unchanged. An unknown type can be inferred from a recognized master filename.

Inferred classifications are labeled in the table and explained in Details. Correct ambiguous names using an adjacent `image.ext.json` sidecar, for example `{"IMAGETYP":"FLAT","AVSTAGE":"MASTER"}`, then rescan. These hints identify assets; they do not prove their input lineage or calibration suitability. Candidate review still checks known equipment and acquisition metadata and allows reuse across different observing nights within the configured age limit. Folder proximity alone creates no links.


### Target acquisition interval search

In **Targets**, select **Calendar month** (for example November 2026) to fill **From (UTC)** and **Through (UTC)**, or set those dates directly for a custom inclusive interval. Either bound can be left open. **Clear dates** restores all acquisition dates. Search text and optical-train filters combine with the interval; an optical train must have matching acquisitions in the interval. An inverted interval shows a validation message. Filters remain selected when navigating away and back during the current page lifetime.

Only available, successfully indexed RAW LIGHT acquisitions with a timestamp establish a match. Processed-image creation dates, calibration dates, and undated lights are excluded from interval matching. Each frame is assigned by its UTC exposure-start date, consistent with the monthly dashboard, independently of the configurable observing-night boundary. Actual frame dates are checked: overlapping a target's first/last archive dates alone is insufficient. A selected month always includes a year.

Cards retain their chosen processed cover and archive totals, and show a separate **In interval** summary of matching raw integration, frame count, intersecting session count and acquisition dates. Unknown exposures are counted explicitly. Integration, recency and session sorting use the matching period when an interval is active. The Sessions & graphs button opens the target's full session history. No rescan is required when upgrading from v0.6.0 for these UI filters.

Run `node tests/test_target_interval.cjs` for acquisition-interval checks, including UTC month/year boundaries, leap years, gaps, equipment intersections and exclusion rules.


### Detected equipment and session-derived optical trains

### Equipment review (before optical trains)

Capture software sometimes reports one device under several names: `ASCOM ToupTek FilterWheel` and `ASCOM.ToupTek.FilterWheel`, a camera with `(USB2.0)` appended, or a focuser name cut off after 20 characters. Open **Equipment review** before **Optical trains** to confirm every reported name as a device:

* **Possible duplicates** groups names that are identical apart from case, punctuation, an ASCOM prefix or a connection suffix (very likely), where one name is a shortened form of the other (probably), or that share a model word (possibly; different serial numbers can mean two units). For cameras, the headers' pixel size, image size and Bayer pattern are compared too. Check the names that belong together, give the device a name and choose **Merge checked names as one device**, or **These are different devices** so the group is not suggested again.
* **Not reviewed yet** lists the remaining names with frame counts, nights and header evidence. Confirm a name as its own device, merge several selected names, or add them to an existing device.
* **Mounts reported as telescopes**: some capture software writes the mount into `TELESCOP`. Known mount names (HEQ5, EQ6-R, SkyGuider, AM5, NYX-101 and others) are listed under **Mounts** automatically, marked **Reported under Optical tubes**. For any other name in the wrong category, select it and use **Move selected**, or open **Merge or move** on a confirmed device. Optical trains follow the correction.
* **Merge or move** on a confirmed device also merges it into another device of the same category, for duplicates noticed only after confirming. The other device takes over the reported names and any specifications it lacks; values you entered are kept over AI suggestions. Saved optical trains and default trains keep working.
* Select a category heading to open or close it, or use **Expand all** and **Collapse all**. Categories with names left to review start open; your choice is remembered in this browser.
* **Split by camera** handles the opposite case: several devices that report the same name, such as two filter wheels of one brand. It lists the cameras used with the name and their sensor sizes, and you enter which device belongs to each camera. For filter wheels, a small wheel is proposed for the smallest sensor and a medium one for the others; this is a proposal only, so check it. Images from a camera added later show up as **New camera** until you assign it. **Undo split** returns the names to **Not reviewed yet**.
* **Capture software** and **Processing software** list the programs named by FITS `SWCREATE`/`PROGRAM`/`SOFTWARE`/`CREATOR` headers, the PixInsight processing history (which names tools such as BlurXTerminator) and the software tags of TIFF, JPEG and PNG images. Versions of one program are combined. Many programs, such as AutoStakkert!, often leave no trace in the files; add those by hand. Software is not part of an optical train.
* **Add a device** or **Add a program** records one that no image names. Added devices are also offered when configuring optical trains.
* **Confirmed devices** shows each device's reported names and specifications. Values come from the headers first (pixel size, image size, Bayer pattern, focal length, aperture; the focal ratio is calculated). **Suggest specifications with local AI** asks the Ask AI model (Ollama) for the fields the headers do not answer, such as manufacturer, sensor chip or optical design. A small local model is often wrong about niche equipment, so suggestions are marked **AI · unverified** until you **Accept** them, and values you enter always win. Nothing leaves the computer.

#### Guide scopes from PHD2 guide logs

Capture software rarely writes the guide scope into image headers. PHD2 guide logs (`PHD2_GuideLog_….txt`) state the equipment profile, guide camera and focal length of every guiding session. AstroVault finds these logs in the archive folders during a scan. If yours are kept elsewhere, add their folder under **Settings → Guiding logs (PHD2)**, by path or with **Browse…**; it is read at once, including subfolders, and again with every scan. The logs are only read. Debug logs are ignored.

* A raw light gets the setup that guided during its exposure. A light without guiding of its own takes the setup of its night when all guided lights of the same telescope and camera that night used the same one. Lights without either stay unknown, as do lights for which two setups guided at the same time. The record of an image says which of these applied.
* PHD2 knows no guide-scope model, so the **profile name** stands for the guide scope in **Equipment review → Guide scopes**. Merge profiles that used the same guide scope. Profiles with the same focal length are suggested as duplicates; two different scopes can share a focal length, so check them.
* A profile counts as **off-axis guiding** when its name says so (`OAG`, `off-axis`) or its focal length is that of the imaging telescope. Such profiles are suggested together under the name **Off-axis guider**. An `OAG` profile is never matched to lights taken at another focal length.
* Values in image headers always win. Names and focal lengths are those entered in PHD2, so they are as accurate as those entries. If a second setup without PHD2 was imaging at the same time, its lights can receive the guide scope of the first.
* Log times are local times. They are read in the **Observatory time zone** from Settings; rescan after changing it.

The guide setup is part of the detected optical-train configuration, so one telescope and camera used with two guide scopes appear as two configurations. They take over an existing default train unless that train names other guide equipment. A train that names no guide equipment fits every guide setup.

Optical-train detection then groups frames by confirmed device, so one setup reported under two camera names becomes one configuration. Names that are not reviewed keep working as before, and a merged configuration takes over the default train of its name variants. A camera sensor (mono or color) entered or accepted in the review counts as firm evidence when choosing a default train. Renaming a device does not change optical trains saved earlier; they keep matching through the reported names.

Open **Optical trains** to review equipment combinations detected in dated raw-light sessions. Select **Configure train from these sessions** to populate a new profile from its telescope, imaging camera, sensor type and reported accessories. Review its name and equipment, then save. The configuration form uses equipment selectors; **Add equipment missing from headers** adds an option for components not reported by your acquisition software. Saved profiles remain historical snapshots, and existing free-text profiles remain available.

Detection reads the normalized telescope/camera/filter fields and these optional header or sidecar keys (case-insensitive): `MOUNT`, `MOUNTNAME`, `MOUNT_NAME`; `FILTERWHEEL`, `FILTER_WHEEL`, `FWHEEL`, `FWNAME`; `GUIDESCOPE`, `GUIDE_SCOPE`, `GUIDETEL`; `GUIDECAM`, `GUIDECAMERA`, `GUIDE_CAMERA`; `FOCUSER`, `FOCUSERNAME`, `FOCNAME`; `ROTATOR`, `ROTATORNAME`, `ROTNAME`. Missing components stay unknown.

An optical train is either **monochrome** or **color** (one-shot color). Filters are not part of it: a mono train is used with many filters, and a color train can use a dual-band or no filter, so the filter stays a property of each light frame. A suggestion lists the filters used in its sessions for reference only. The sensor is detected from `BAYERPAT`, `BAYER_PATTERN` or `COLORTYP`: a Bayer pattern means color; no pattern means probably monochrome, because some capture software omits the keyword. Only a Bayer pattern blocks a default train marked monochrome. Change a saved train's sensor in its card under **Saved optical trains**. When upgrading, filter lists stored in older trains move to their notes, and each train's sensor is set from its raw lights. It does not infer unreported equipment from filenames, focal length or mount behavior.

Enable **Use as default** when saving a suggestion, or choose an existing compatible train in that suggestion's **Default optical train** selector and save the default. Defaults assign matching **unassigned RAW LIGHT** records immediately and at the end of subsequent scans. Master, calibration and processed records remain available for explicit train assignment. Existing nonempty assignments are never replaced. Removing a default stops future automatic assignments and retains existing assignments. Changing a default also retains already assigned frames; change raw-light assignments in Sessions & campaigns and processed/master assignments in their image inventories when needed.

Matching uses the exact reported equipment combination, including which components are missing. Additional reported equipment produces a different configuration. A signature does not contain filter selection, target or date. Thus two real setups with identical reported fields cannot be distinguished automatically: use separate profiles and manual assignment if geometry or unreported components differ. A default conflicting with a reported component is rejected.

**Remove train** on a saved optical train deletes it after a confirmation. Its images become unassigned and its default rules are deleted; image files and other trains are not changed. Assign the images to another train in Sessions & campaigns, or choose a new default.

### Objects in images

**Objects in images** answers which objects your stacks contain, including those you did not aim at. **Search stacks** goes through all stacked lights in XISF or FITS format that were not searched yet; the image viewer searches a single light, stack or processed XISF/FITS image.

1. The sky position comes from the astrometric solution in the file. Without one, PixInsight's image solver finds it, offline, with the Gaia DR3 or DR3/SP files selected in PixInsight's Gaia process. `ASTROVAULT_GAIA` names another folder with these files, `ASTROVAULT_PIXINSIGHT` another PixInsight program. Without PixInsight or Gaia files these images keep waiting.
2. All bundled objects in the field are listed: Messier, Caldwell, NGC, IC, Sharpless, Barnard, LDN, LBN, and PGC galaxies from about 0.5 arcminutes. Names of the same object are merged (M 101 = NGC 5457 = PGC 50063).
3. Each object is compared with up to 32 places around it. **Visible** stands out clearly, **uncertain** weakly, **not detected** not at all. **Not measured** objects are too large for the image, have their center outside it, or have no size in the catalogs. About 2% of empty places look visible by chance, and faint, extended nebulae are easily missed.

Choosing an image under **Show images** opens it with the object outlined at its catalog size and tilt; tiny objects get a ring with a crosshair. The outline stays while you step to the next image. **Mark** in the viewer also outlines all visible objects or all objects, and a click on a name in the list below the image marks that object.

Results are stored per image and repeated only when the file changes. They can be used outside the browser as well:

```bash
.venv/bin/python -m astrovault --find-objects
.venv/bin/python -m astrovault --object "NGC 5473"
```

In the database, the view `object_sightings` has one row per object and image:

```sql
SELECT object, title, target, night, path FROM object_sightings
WHERE type = 'galaxy' AND state = 'visible' ORDER BY contrast DESC;
```

Pixel positions `x`, `y` count from 0 at the first stored pixel. `tools/build_sky_objects.py` rebuilds the bundled object list.

### Sky

**Sky** shows all stacked images with a known sky position at their true place, size and orientation, in front of the bright stars and constellations. Drag to move and scroll or pinch to zoom; the **+** and **−** buttons on the map, the arrow keys and the **+** and **−** keys work as well. **⛶** or the **F** key fills the screen with the map; clicking a place then lists its images over the lower part. **Esc**, **F** or **⛶** returns. **Go to** jumps to a target, **Filter** shows the stacks of one filter only.

The checkboxes above the map show or hide **Frames**, **Constellations**, the **Equatorial grid** with right ascension and declination, the **Horizon** (the ground below it is shaded), the **Meridian** (dashed below the horizon) and the **Compass** points on the horizon. Your browser remembers the choice. The last three need your **Home position** in the settings. They show the sky of the moment and keep turning; **Time** picks another moment in the time zone of your computer, **Now** returns. The readout below the map then includes altitude and azimuth. The horizon is the ideal one, without refraction, trees or houses.

Where images overlap, smaller fields lie on top of larger ones, and among fields of similar size color images and long exposures come first. Click a place to list every image there. Choosing one puts it on top; **Open image** shows it in the viewer.

Tick **Hide** below an image in this list to leave it out of the sky. It stays in the list, dimmed, so you can untick it again, and a later click on the same place lists it last. **List hidden images** below the map shows all of them. The choice is saved in the catalog and applies to this page only; the image itself and all other pages stay as they are.

The positions come from **Objects in images**: search your stacks there first. Stacks without a solution and fields wider than 60° are left out. The first view of a place takes a few seconds per image, because the stacks have to be read; the previews are kept. Until then an image shows as a pale blue area, and a reddish one could not be read. AstroVault prepares the best image of every target in the background as soon as you open the page; **Prepare all in the background** does the same for the others. Drizzled stacks lie below normal ones of the same field, because they take much longer to read and look the same at this size. For this page every color channel gets the same dark background, so colors are balanced for display only.

### Moving objects

**Moving objects** searches the raw lights of one session for asteroids and comets. Choose a session and select **Search lights**; at least 6 lights in XISF or FITS format with their time are needed, and lights of different filters are used together. Every light is read twice, but the second time only the surroundings of possible objects are calculated. This takes one to a few minutes. The files are only read.

1. All point sources of each light are found, and the lights are aligned by their stars, also after a meridian flip. Warm pixels are recognized and left out, and the distortion of the optics is followed. Lights that cannot be aligned are left out and listed.
2. Sources that stay in place on the sky are stars, those that stay in place on the sensor are defects. Sources that move steadily along a line form a track.
3. Each track is checked in the pixels: added up along the track, the lights must show a dot, not a streak, in every third of the night. Its place must lie in the frame in at least half of the lights; otherwise a star that drifts into the image would look like a moving object. Lights in which the track passes a star do not count. The object must also
   - be as compact as the stars, so satellites, galaxy cores and nebulae drop out,
   - move on the sensor, which a defect does not,
   - move past the stars around it, which a badly aligned star does not,
   - show up in the other lights as well, also shortly before and after its detections, as far as the stars show that these lights are clear enough.
4. The sky position comes from one light, solved as described above. Without one, speeds are given in pixels.

In tests with artificial asteroids in real lights, those with a signal of 6 σ or more in a single light were nearly all found in a normal star field. In a dense Milky Way field, all with 12 σ and about half of those with 8 σ were found. Objects at the very limit are missed a little more often since the checks were made stricter. Not found are objects that move less than 8 pixels during the session or more than about 12 pixels during one exposure, and extended comets without a bright center. A single track may still be a coincidence, so look at its pictures.

**Make a movie** shows one object on its way: its lights aligned by the stars, with a circle around the object, its name and the time (UTC). Reading the lights again takes about a minute. If the object is faint in a single light, each picture adds up several neighboring lights, as many as its motion allows; the page says how many. Lights that show the stars better count more. Bright spots that appear in single lights only are removed, because warm pixels would otherwise wander through the picture as well; other fast objects can disappear with them. **Save movie** downloads the animated GIF, which browsers, messengers and forums can play. The movie is kept in the catalog database until the session is searched again.

Without a chosen session, the page lists everything found so far, and **Search … more sessions** goes through all sessions that were not searched yet. Results of an older version of the method are not listed until the session has been searched again. The image viewer circles the moving objects of a light; **Mark moving objects** turns the circles off.

**Look up names online** asks the [SkyBoT](https://ssp.imcce.fr/webservices/skybot/) service of the IMCCE (Paris Observatory) which known objects were in the field. A name is given if place and motion both fit. For each named object, the [Small-Body Database](https://ssd.jpl.nasa.gov/tools/sbdb_lookup.html) of NASA's Jet Propulsion Laboratory adds what it is: its type with a short explanation, size, orbit and discovery. Links lead to its pages there and at the Minor Planet Center. If its size was never measured, a range is estimated from its brightness, for a bright and a dark surface. This is the only step that uses the Internet, and it runs only when you select it. It sends the center and radius of the field and one time to SkyBoT, and the names of the objects found to the JPL, not your images or your location. Objects named by an earlier version show their type and the links at once; look up the names again for the rest.

### Catalog coverage

The new **Catalog coverage** page lists all numbered entries for the selected catalog, in numeric order, with processed-image covers for entries already present in your archive. Unimaged entries have placeholders. The full list is paged in groups of 48 and can be searched or filtered to imaged/missing entries. The header always reports the full catalog's entry count, imaged-entry count and coverage percentage, independently of these display filters:

`coverage = 100 × matched numbered entries / all numbered entries`.

With a home position in **Settings**, each badge also shows the number for the objects you can reach from there, such as `110 (90 from home)`. An object counts when its highest altitude, `90° − |latitude − declination|`, is at least the **lowest usable altitude** (20° by default). Season, night length and obstructions at your site are not considered, so raise the altitude if your horizon is blocked. The percentage from home is reachable imaged entries divided by reachable entries; objects imaged elsewhere that stay too low at home are not part of it. **Fill in from my images** proposes the site recorded on the most nights in the image headers. Only the latitude affects the result. Entries without a known position (7 in IC) are left out. M 102 uses the position of M 101; the other proposed identity, NGC 5866, differs by less than 2° in declination.

Ranges are Messier M 1–110 (110 entries), Caldwell C 1–109 (109), NGC 1–7840 (7840) and IC 1–5386 (5386). NGC/IC denominators retain original numbered slots, including duplicate, stellar and unidentified historical entries, rather than claiming a count of distinct physical deep-sky objects. An entry is imaged when at least one valid available raw light or processed asset is associated with an archive target whose designation matches it. Repeated sessions and aliases do not count the same catalog number twice. Missing exposures do not invalidate an acquisition's existence.

Matches accept explicit catalog identifiers in target names, with case, whitespace and leading-zero normalization (for example `M31`, `M 031`, `NGC0224`). Identifier boundaries prevent M 1 matching M 101 and prevent assigning NGC component suffixes such as NGC7000A to the base number. Bundled Messier/NGC/IC and Caldwell cross-identifications support alternate catalog names. Common names are resolved only when present as explicit bundled aliases (for example Pleiades or Hyades); arbitrary nicknames are not searched online. M 102 is retained as its numbered entry and requires an explicit Messier designation, avoiding an unannounced choice among disputed identities. A component identifier of a compound Caldwell entry can establish a designation match; this does not verify the full field or physical extent.

**Imaged** is an archive-designation criterion, not a quality/rejection assessment or an astrometric field-of-view test. Cards show matching recorded names, raw integration and image counts. Their Explore buttons open those targets, and processed previews reuse the existing preferred cover. Rebuild the view by refreshing; no additional scan is needed when upgrading from 0.6.x.

All catalog matching runs offline. Bundled data attribution and source definitions are in `astrovault/data/ATTRIBUTION.md`. The derived OpenNGC identifier subset is distributed under CC BY-SA 4.0; the included license applies to that data, not automatically to independently written application code.


### Registered folders and files

Each target card has **Folders & files**. On **Sessions & campaigns**, the same button opens the session currently selected in the session combo box; recent-session rows also have **Files**. The dialog shows a folder tree and a searchable list of registered image records, paged 100 at a time, including physical server paths, file availability, frame type/stage and a Details action. Multi-image XISF members are distinct records; the header separately counts physical files.

The target view includes its raw/calibration/processed records and display-associated processed assets. A session starts with its exact raw-light membership. **Include confirmed relationships** adds calibration/processing ancestors and confirmed derived processing descendants. A shared calibration master does not pull in its other sessions or targets. Unlinked nearby files are not guessed into a session. The view uses the catalog only: it does not browse arbitrary server directories, show unregistered sidecars/logs, open a desktop file manager, or modify source files.

This release also corrects target-card actions after date-interval filtering, so actions still refer to the original target when interval summaries are displayed.

### Todo review workflow

The new **Todo** page generates open review suggestions and supports manual tasks, notes, done/dismissed states, reopening closed tasks and status/type filters. Lists are paged 25 at a time. Decisions and notes persist in the existing SQLite database. Automatic suggestions no longer supported by current data become **resolved** when they have saved history. Done/dismissed decisions remain in history; an open condition is not silently completed by browsing it. Add a manual follow-up when a resolved suggestion needs further tracking.

Suggested categories:

* **Stack session / record processing output:** raw lights in the session lack confirmed `derived_from` lineage to a valid processed output. A target cover does not establish which sessions were stacked. Stack externally, then import the output and record processing links, or mark the task done with a note.
* **Review poor-quality image set:** at least the configured minimum number and fraction of raw lights fail one enabled limit. Defaults are eccentricity >0.75, star count <20 or FWHM >6 pixels, with at least 3 failing frames and a failing fraction of 0.5. FWHM is evaluated only when imported units explicitly match the chosen pixels/arcseconds unit. Unknown measurements/units do not fail, and zero disables a metric. These thresholds suggest review rather than asserting scientific rejection. Use session graphs to decide whether to keep or delete a set externally.
* **Review possible duplicate calibration files:** distinct calibration files share recorded settings and size. Raw calibration candidates must also have the same recorded acquisition timestamp. Master candidates can span nights. Multi-image members of the same XISF are not compared as separate physical copies. Large groups are split into batches of at most 32 files; this is candidate generation, not an exhaustive archive-wide duplicate search.
* **Import / assign a processed cover:** a target has no available associated processed cover. Register the processed-output directory, scan, supply correct OBJECT metadata/sidecars where needed, and choose a preferred cover on Targets.

**Compare file hashes** reads complete candidate physical files in chunks and reports SHA-256 byte-identical groups. Different file bytes, including different FITS/XISF headers or encodings, do not prove that pixels differ; semantic pixel-equivalence is not tested. Different sidecars are not hashed. The UI states that hashing can take time for large files. A changed candidate requires a rescan; cached verification is invalidated when the registered file version changes. Comparison does not delete, move, deduplicate or modify any source. Confirm required copies and provenance before cleaning up externally, then scan again.

Todo keys for sessions use the earliest registered raw-frame ID in a computed session. They survive ordinary incremental rescans and whole-session train assignment, but splitting/merging sessions can produce a different suggestion; saved history is retained. The Todo tables and quality preferences are added automatically on upgrade.

### Fullscreen cover slideshow / kiosk presentation

Select **▶ Cover slideshow** in the page header. All targets with available processed covers are shown in target-name order using their current chosen/automatic cover. Images are fit without cropping and displayed through the existing preview pipeline (up to 1400 px), rather than loading full scientific image arrays in the browser. The default interval is 15 seconds; choose 5–120 seconds, pause/play, or navigate previous/next. Arrow keys navigate, Space toggles pause and Escape exits. Controls appear on pointer movement or keyboard focus and fade during playback.

The slideshow requests native fullscreen from the button click. Browser support/permissions can deny it; a window-filling presentation remains available and reports that mode. The **Fullscreen** control retries from a user gesture. Exiting native fullscreen also closes the presentation. An independently configured browser kiosk can still use the window-filling view.

The overlay can occupy any of the four corners and always includes target name, acquisition date/range (UTC), known raw-light integration and optical trains/equipment. Missing dates, exposures or assignments are labeled. If the cover has explicit processing lineage to available raw lights, metadata comes from those linked sources. Otherwise the overlay is labeled **Target acquisition history · cover source lineage not recorded** and uses that target's raw acquisitions. It never claims that an unlinked processed cover contains the entire archive's integration. Multiple trains are listed where applicable. This is a presentation preview, not a color-managed scientific display or a full-resolution export.

Upgrade from v0.7.0 by restarting the app and refreshing the browser. No metadata rescan is required for these features. Existing catalog records, train defaults, cover choices and relationships are retained.

Additional JavaScript check: `node tests/test_archive_model.cjs` verifies slideshow source selection, missing metadata and session references.


### Separate image workspaces (v0.9.0)

The navigation names below are current; before 0.14.0 they were called **Image gallery** and **Image catalog**.

* **Browse images** is the visual browser for every indexed file, including raw frames, calibration frames and FITS. Open any image for the stretched/linear viewer, **Metadata & relationships** and classification fixes. It is for looking at images, not for bulk editing. When the stage filter is MASTER or PROCESSED, **Manage in Processed outputs →** (or **Manage in Calibration library →** for calibration masters) opens the matching inventory with the same filters; each inventory row has **Open viewer** to go the other way.
* **Processed outputs** is the inventory of stacked and processed outputs, with selection for assigning optical trains and sessions to several images at once. It includes only MASTER or PROCESSED records in XISF, PNG, JPG, JPEG, TIF/TIFF formats (TIFF is the combined display filter). No RAW record is included, including raster previews explicitly marked RAW. Processed/stacked records may retain `IMAGETYP=LIGHT`; stage, rather than the LIGHT keyword alone, distinguishes them from raw acquisitions. Processed FITS files remain accessible through Browse images and the registered-file views, but are excluded from this requested format list. Every row includes an actual preview thumbnail, metadata and equipment assignment; paging is 50 records at a time.
* **Calibration library** is the inventory of stacked calibration masters only, in every supported source format, including FITS. The available types are DARK, FLAT, BIAS and DARKFLAT. It has no raw/processed stage selector and cannot include LIGHT stacks or final images. Filter by type, camera, confirmed session association and duplicate status, then open **Sessions / duplicates** for details.

Calibration usage follows recorded calibration/processing ancestry from each session's raw lights. It is not inferred from common dates, filenames, folders or train assignment. A master can have confirmed links to several observing nights. **No confirmed session links** means exactly that, not that the file was never used. The review dialog links directly to the relevant session's folders/files and graphs.

Duplicate candidates reuse the Todo candidate rules, file batches and saved version-scoped comparisons. **Suspected copies** means matching recorded settings and size; **Byte-identical copies** means the full physical files were confirmed with SHA-256. **Compared: different bytes** is not a claim of different pixel content. Comparing hashes from this page updates the same review evidence used by Todo. Source files are never removed automatically. Missing or failed records remain visible as catalog history but cannot be selected for bulk train assignment.

Raw-light train assignment is available beside the session selector in **Sessions & campaigns**. The chosen train is applied to that selected session's light records; image/master assignments remain available in the processed and calibration inventories. This preserves acquisition-equipment editing without reintroducing raw frames into Processed outputs.

Upgrade from v0.8.0 with `git pull --ff-only`, restart AstroVault and refresh the browser. These are view/provenance changes, so no metadata rescan is needed. Existing master classification still depends on the imported metadata or explicit sidecars. Additional frontend validation: `node tests/test_asset_model.cjs`.

### Unregister archive folders (v0.9.1)

In **Settings & import → Archive folders**, select **Unregister folder** beside a path, or **Unregister all folders**. Unregistered images immediately leave browsing, sessions and statistics and are no longer scanned. Source files and database metadata (IDs, train assignments, cover preferences and relationships) are retained. Register the same folder again to restore its entries without rescanning; scan afterward to detect filesystem changes. Files covered by another registered parent/child folder remain visible. Offline folders can also be unregistered. Folder changes are blocked while a scan is running. This is a reversible removal of registrations, not a permanent catalog purge.

### Browse for archive folders (v0.9.2)

Select **Browse…** beside the archive path in **Settings & import**. The folder dialog browses directories on the AstroVault server, including hidden folders, with Home/filesystem/mount shortcuts, parent navigation, an editable path and a subfolder filter. Listings paginate by 100 folders. Choose **Select this folder**, then **Register folder**. No files are uploaded. Server filesystem permissions apply; when using another computer or tablet, this selects server folders rather than folders on that client.

### Register multiple folders (v0.9.3)

In **Settings & import → Browse…**, check the folders you want to add. **Select displayed folders** checks the current page; **Add current folder to selection** also lets you choose the directory currently open. The selection remains while navigating, filtering and paging, so you can include folders from different locations. Review the selected paths, remove individual entries or clear the selection, then choose **Register selected folders**. Registration validates the complete selection before saving anything; an invalid or unavailable folder leaves all registrations unchanged and keeps the dialog open for correction. Choose **Scan archive** afterward. Manual single-path registration is still available.

### Quality thresholds and stacking LIGHT sets (v0.10.0)

Open **Sessions & campaigns → Graph session / Graph campaign** (or choose a statistics set), then choose a **Filter**. Each HFR, Guiding RMS, FWHM, star-count and eccentricity chart has an enable checkbox, minimum/maximum direction and numeric cutoff. A new limit starts as a maximum for HFR, FWHM, eccentricity, Guiding RMS and trails and as a minimum for stars, so it rejects the poorer lights. **Minimum rejects strictly below; maximum rejects strictly above; equality passes.** You can reverse each direction. No rule is enabled automatically. Temperature charts display linked rejection but do not impose their own quality rule.

Enabled thresholds are red dashed lines. Drag them with the mouse to preview rejection across all charts, then release to save. Focus a line and use arrow keys for small adjustments (Shift for larger steps), or type the cutoff. Lines in time and frame series are horizontal; distribution lines are vertical, with individual frame markers overlaid on histogram bins. All measured quality-mode points are rendered so rejected frames are not hidden by the usual overview sampling. Selecting a plotted point opens that light's preview.

Any enabled rule can reject a frame: a rejected LIGHT is red with an outline in every chart where it has a measurement. Missing or unit-unmatched required measurements remain **unmeasured**, unless another known measurement rejects the frame. Review the accepted/rejected/unmeasured file table, including rejection reasons; lists paginate by 50. Units are kept separate without conversion. In **All filters**, rules already defined for each filter remain active; select a specific filter to enable new rules. Train filters narrow the displayed/exported frames but rules belong to the scope and filter, not the current train display filter.

Rules persist in SQLite independently for each session, campaign and exact custom session-set membership, plus filter/metric/unit. Session and campaign identities use their earliest registered frame ID rather than a UI row index. A custom set's identity hashes its sorted unique frame IDs. Sessions or campaigns regrouped by acquisition metadata, equipment reassignment or changed earliest membership may require reviewing rules in the resulting scope. Rules in a campaign do not automatically overwrite its individual sessions' rules, or vice versa.

Give the accepted selection a name and choose **Save stacking set**. This saves only available RAW LIGHTS in the displayed scope/filter/train, using server-side decisions. Missing required measurements are excluded unless you explicitly include them; frames with no enabled filter rules are identified as unreviewed and can be included. Sets save fixed frame IDs, physical paths, XISF image-member indices, source versions, rules and decisions. Later rule edits do not change a saved set. Saved sets are available from the statistics view after restarting AstroVault.

Download a **Path list** for ordinary single-image inputs, or a **JSON manifest** preserving full provenance and individual XISF members. These describe original server paths for your stacking workflow; they do not upload, copy, rename, delete or stack the source images. Plain path lists are refused for multi-image physical files because they would lose member selection, and for filenames containing line breaks. Export checks registered availability and recorded source/sidecar size/mtime against the filesystem; changed sources require rescanning and creating a fresh reviewed set. These are version checks, not content hashes.

### Assign completed processing and calibration (v0.10.1)

**Stacking status**, at the top of Sessions & campaigns, lists the sessions that still need stacking, one row per target. The evidence is judged per filter: a stack is proven when a WBPP log or your own assignment names its lights, and possible when only target, filter and night match. A session is partly stacked when a filter has no stack. **Already stacked** and **Won't stack** record your decision for a target or a single night; they are the Done and Dismissed states of its Todo task. Todo lists sessions without a stack or with a missing filter. If stacked or processed outputs of the target exist, the task says so: open **Assign processing & calibration** directly from that task, from the Sessions/Campaigns selectors, or **Assign sessions** beside an image in Processed outputs/Calibration library. The same action is in **Metadata & relationships**.

Choose the exact sessions, optionally a LIGHT filter, then check the stacked/processed target outputs and the stacked DARK/FLAT/BIAS/DARKFLAT masters you actually used. Image thumbnails and paths identify the files. Confirm the associations to update Todo and calibration session usage immediately. Session and campaign assignments can span multiple nights. Unchecking a selection does not delete existing relationships.

For screened data, select a saved stacking set as the actual inputs. The output is linked only to those accepted LIGHTS; separate session/filter processing confirmation records that the reviewed session was processed, including lights intentionally rejected before stacking. Only select sessions/filters covered by that stacking set. Without a set, all selected session/filter LIGHTS are recorded as inputs. Calibration-only assignments establish calibration usage without declaring the session processed. A confirmed MASTER LIGHT/UNKNOWN counts as a completed stack; a calibration master never does. If an output becomes unavailable, processing review reopens. Newly added raw lights need review again.

If an XISF/FITS master was scanned as RAW or otherwise misclassified, use **Browse images → preview → Metadata & relationships → Image classification** to choose **Stacked LIGHT**, **Processed target image**, or its stacked calibration type. The catalog override persists across scans and can be undone with **Restore detected classification**. No source headers or image pixels are modified. Then assign its sessions. Confirmed LIGHT ancestry can associate an otherwise unassigned output with its target. Filename/folder/thumbnail matches remain suggestions until you confirm the session.

### Interface themes (v0.11.0)

Open **Settings & import → Appearance → Theme** and choose **Dark**, **Light** or **Follow system**. Dark is the default. Changes apply immediately to navigation, forms, tables, dialogs, charts and status indicators. The selected appearance is saved in this browser and restored before the first page paint, so different computers/tablets can use their own preference. Follow system responds to device appearance changes; explicit Dark/Light choices stay fixed. Other open tabs on the same origin synchronize the preference. If browser storage is blocked, the current tab can still change themes, but a reload may reset the choice. Image previews keep neutral black mattes and kiosk overlays retain readable text. No catalog rescan or database migration is needed.

The shared palettes live in `astrovault/static/themes.css`; semantic CSS variables also control SVG chart colors. `theme.js` loads before the stylesheets so a saved light preference does not flash the dark palette first. Frontend checks cover preference persistence, system changes, cross-tab updates, unavailable storage and text/chart contrast for both palettes.

### Menu

**Settings & import → Menu** sets which pages the left menu shows and in which order. Drag an item or use its arrows, and clear the check mark to hide it. **Overview** is always first and **Settings & import** always last. Changes apply at once and are saved in the catalog, so every browser shows the same menu; open tabs follow when they reload. Hidden pages keep working: links on other pages still open them. **Reset menu** restores the default.

### Session contents, WBPP stacks and coordinates (v0.12.0)

**Sessions & campaigns** shows badges for every session and a **Session contents** table for all sessions, which starts collapsed; **Contents** and **Campaign contents** open the details. For each session AstroVault lists:

- **Calibration** per filter (flats) and per exposure (darks), with the evidence level: *Confirmed* (your stored links), *Documented* (named in a WBPP log of a stack containing these lights), *Automatic match* (one best candidate by metadata, folder and date), *Ambiguous* (several equally good candidates; choose one with **Assign processing & calibration**) or *Missing*. Bias and dark-flat frames appear when found.
- **Stacked images** with their identified input frames and **real integration time**. Inputs come from confirmed relationships, the WBPP log or WBPP registered frames on disk. When the input count matches `NCOMBINE`, the integration is the sum of input exposures. Otherwise it is `NCOMBINE × EXPTIME`, marked as an estimate. Several stacks for the same filter are flagged.
- **Processed images** (JPG, JPEG, PNG, GIF, TIFF, XISF): *Confirmed lineage* when relationships connect them to these lights or their stack; otherwise *Same target*.
- **WBPP logs** that reference the session's frames, and open questions such as an unknown target or unclear calibration.

WBPP `.log` files are read during scans. Paths are matched to your files even when the log was written on another computer or drive, and `_c`/`_cc`/`_r` intermediate names are traced back to the original frames. Lines that report a frame as rejected or excluded leave that frame out of the stack. The log format differs between WBPP versions; please report logs whose references are not recognized.

Lights without an `OBJECT` name are assigned to a target in your archive when their recorded pointing (`RA`/`DEC`, `OBJCTRA`/`OBJCTDEC`, WCS or XISF `Observation:Center`) lies within **Settings & import → Coordinate match radius** (default 1°) of exactly one target. Close calls and named frames that point at a different target are flagged. Automatic matches are never stored; confirm them with the existing assignment tools.

Scanning commits metadata in batches and shows progress from page load, including the missing-file check and WBPP log phases. While the catalog is built, the page shows **Loading catalog…** with the elapsed time.

### Best stack: measuring a session

**Best stack** works on one session at a time. Choose a target and a session, then select **Measure … lights**. AstroVault reads each image and measures it with the same method, whichever program recorded it:

Lights can also be measured without opening a session. Under **Settings & import → Image measurements**, switch on **Measure new lights after every scan** (off by default), or select **Measure … lights** for all raw lights that were never measured. Both run in the background with low priority, newest lights first, and pause during a scan and while you measure lights yourself. A large archive takes hours; it can be stopped at any time and continued later. Lights on a disk that is not connected are left out.

| Metric | Meaning |
|---|---|
| Transparency | Brightness of the same stars compared with the clearest frames of the same filter, exposure and gain (1 = clearest). Clouds and haze lower it. Frames may be shifted or turned, also after a meridian flip. |
| Sky noise | Pixel scatter around the local sky background |
| Sky background, gradient | Brightness of the sky including the camera offset, and the difference between its darkest and brightest parts. Raw lights include vignetting. |
| FWHM, eccentricity | Median width (pixels) and elongation of the brighter, unsaturated stars |
| Stars | Detected stars without hot pixels |

Levels use a 16-bit scale (0–65,535) for every camera. One-shot-color images are measured in their green pixels. On strongly trailed frames the star values, transparency included, are only approximate.

**Finished stacks** measures the stacked, unprocessed images (master lights) associated with the session, or all stacks of the target. Compare only stacks of the same size and scaling: drizzle, for example, changes star width and noise.

Measuring runs in the background while you use other pages. It needs about 0.5 seconds for a 9-megapixel image and one second for 26 megapixels, with up to about 4 GB of memory, and can be stopped at any time. Values are stored in the catalog and measured again only when a file changes. Only XISF and FITS images can be measured. The files are never changed, and recorded metrics are kept separately.

#### Predicting and playing

Once the lights are measured, AstroVault predicts the stack of any selection. Lights with the same filter, exposure, gain and image size form one stack.

- Drag the dashed horizontal line in a chart to reject lights beyond it. A dashed vertical line marks the meridian flip. **Plot type** switches between acquisition time and **Frame series**, where the lights are numbered in order of time; the browser remembers the choice. Arrow keys move a focused line (with Shift in larger steps), and a double-click removes the limit. Shift+click a dot, or use the checkboxes under **All values and single choices**, to keep or reject one light. Single choices win over limits.
- The **quality score** combines signal to noise and star shape: (star signal ÷ noise)² ÷ star area. All lights together are 100 %. The **goal** decides how much the star area counts: fully for fine detail, as its square root for balanced, not at all for faint signal. Signal to noise is squared because it then grows evenly with time: twice the exposure doubles the score. The minutes beside it tell how long you would need with only your best lights for the same result.
- **Best possible result by number of lights** shows how the result changes as the least useful lights are removed; the shaded band marks selections within 3 % of the best, which are practically equal. **Effect of the … limit** shows the result for every position of the line you moved last.
- **AstroVault** is its suggestion: the fewest lights that reach at least 99.5 % of the best prediction. Several files of the same exposure count once. Your saved stacking sets and your earlier stacks appear beside it if their lights are known from WBPP logs or assigned relationships. **Use** starts from that selection.

The prediction adds up the noise of the lights, weighted by (transparency / noise)², and fits the sum of their star profiles. Compared with real test stacks of three luminance and red sessions (seven selections each, simple alignment, no calibration), the predicted score agreed within about 1–5 % for sensible selections and within about 15 % for deliberately poor ones. Satellite trails, outlier rejection, gradients and calibration are not part of it, and your choices are kept in the browser only. Files are never moved or deleted.

#### Exporting a selection to PixInsight

**Export selection for WBPP** saves the lights you kept as a process icon file (`.xpsm`), so that you can stack them yourself with your own settings.

1. Drag the file onto the PixInsight workspace, or use **Process › Process Icons › Load Process Icons**.
2. Double-click the icon and select the round button (Apply Global) at the bottom of its window. **WeightedBatchPreprocessing** opens with these files; its settings stay as you last used them. The files replace the list that WBPP remembered.

With **Include calibration frames**, the darks or bias frames and the flats of your test stacks are added. Without test stacks, AstroVault adds the ones you chose there or the best fitting ones, and names them. WBPP decides by the image headers which calibration frames it uses for the lights, so check its **Calibration** tab. Flat darks are left out if the lights have no darks of their own, because WBPP would subtract them from the lights. It accepts masters only as XISF files; others are left out and named.

The file holds only the paths of the images, so PixInsight must see them under the same paths as AstroVault. PixInsight need not be installed on the computer running AstroVault. Tested with PixInsight 1.9.6 and WBPP 3.4.0 on Linux; WBPP 3.0.1 or later is needed.

#### Test stacks with PixInsight

If PixInsight is installed on the computer running AstroVault, **Best stack** can make real stacks of the selections you play with. AstroVault starts it in the background without a window, in its own instance (slot 9), so your PixInsight settings stay as they are and you can keep working in it.

1. **Set up test stacks…** lists darks, bias frames and flats that fit the lights of the chosen filter, nearest in time first. Frames you assigned to the lights come first and are marked, also when their headers name another camera; only frames that cannot work, such as another image size, gain or exposure, are refused. Headers alone do not reveal every wrong set, so AstroVault also compares pixel levels: a dark that is brighter than the sky of your lights is refused, although its headers may match. Raw flats are calibrated with matching flat darks or bias frames.
2. **Prepare** calibrates the lights, brings their stars to the same brightness and registers them on the sharpest clear light. This happens once per session and filter. Lights that cannot be registered are named and left out.
3. **Stack your selection** or **Stack AstroVault's suggestion** integrates that selection. All stacks use the same registered files, the weights of the prediction and the same settings, so they differ only in their lights. Large-scale rejection is on for all of them, because it removes the dim edges of trails, which are no outliers pixel by pixel. A selection that was stacked before is not stacked again; stacks from before large-scale rejection was used are marked **Older settings** and can be made again with one click. The first time, the stack of all lights is made as well, because the others are compared with it.

As an example, 37 lights of 8 megapixels took 25 seconds to prepare and about 7 seconds per stack. The **working folder** needs about 4 bytes per pixel, light and color channel, 1.5 GB in this example; the space is checked first. It must be outside the archive folders. **Remove working files** keeps the stacks, **Start over** deletes both. Archive files are only read. If PixInsight is installed in an unusual place, set `ASTROVAULT_PIXINSIGHT` to its program file. Tested with PixInsight 1.9.6 on Linux.

#### Leaderboard: measured, not predicted

Every test stack is measured as soon as it is finished, and the result is stored in the catalog. The leaderboard ranks the stacks of one session and filter and tells whether you beat AstroVault's suggestion.

- **SNR** is the brightness of the stars divided by the noise of the sky, relative to the stack of all lights. **FWHM** and **eccentricity** describe the stars, and **Quality score** combines them with the formula of the prediction. **Predicted** stands beside it, so you see how good the prediction was.
- Brightness and width are compared on the same stars in both stacks; a stack of fewer lights shows fewer faint stars, which would distort an average. Noise is measured in blocks of 2×2 pixels, because registration smooths single pixels by varying amounts.
- Stacks within 3 % share a place. The goal changes the score, so it can change the order.
- Trails and gradients do not change the score. Trails have their own column, described below; look at the stacks before you decide.

As a check, 11 stacks of M 108 (37 luminance lights) and 10 of M 96 (15 color lights) were made from very different selections: sharpest, haziest, random halves. Measured and predicted scores agreed within 5 % for nearly all of them. A stack of only 5 lights was 13 % worse than predicted. The left and right halves of an image gave the same score within about 1–2 % for sensible selections.

#### Satellite and airplane trails

AstroVault adds up the brightness along every straight line of a light, which reveals trails that are too faint for single pixels. It happens together with the other measurements; for lights measured before, select **Look for trails**. This takes about one second per light.

- The **Trails** chart rates every light: 0 is none, 1–3 barely visible, 10 a bright airplane. Its limit can be dragged like the others. Open a light to see its trails marked in the preview.
- The same chart is part of **Sessions & campaigns → Image statistics**, for single sessions, campaigns and session sets. Select **Look for trails** there, or measure the lights on the Best stack page; the result is the same. A trail threshold works like the others and is respected by saved stacking sets.
- Stacking removes most of a trail, because PixInsight rejects outlier pixels and, with large-scale rejection, their surroundings, so a light with a trail is often still worth keeping. Therefore AstroVault does not reject lights for their trails in its suggestion. Instead it looks in every finished test stack along each trail of its lights. **Trail left** names the lights whose trail can still be seen, and **Leave out** selects the same stack without them. **Faint trace** only shows up when the whole line is added up. **Clean** means nothing was found.
- A line that belongs to no trail is mostly a reflection or a star spike that is in all lights.

In 55 lights of M 108 and M 31 that were checked, 13 had trails and one more had long star streaks from a failed frame, which are reported as trails as well. Short trails (under about a fifth of the frame), curved trails, and lines exactly along the rows or columns of the sensor can be missed.

### Stacking proposal and AI assistant (v0.13.0)

**Statistics → Review LIGHTS** can propose exclusions: each raw light is compared with the median of lights from the same night, target, filter, exposure and camera, and is proposed for exclusion only when it is a clear outlier and clearly worse (fewer than 70 % of the usual stars, HFR or FWHM over 125 %, eccentricity over 130 %, guiding RMS over 160 %). Groups need at least 5 measured lights. **Include** and **Exclude** overrule any decision and are stored with the stacking set.

**✦ Ask AI** (bottom right, and in the image viewer) opens a chat with a local vision model served by [Ollama](https://ollama.com). It answers from read-only lookups in the catalog (targets, sessions, frames, quality metrics, the stacking proposal) and can look at a frame's preview. Nothing leaves the computer and nothing is changed. Setup:

```bash
ollama pull qwen3.5:9b   # about 7 GB; a GPU with 8 GB or more is recommended
bash start.sh
```

Environment variables, read at start: `ASTROVAULT_OLLAMA_URL` (default `http://127.0.0.1:11434`), `ASTROVAULT_AI_MODEL` (by default the first installed of `qwen3.5:9b`, `qwen3-vl:8b-instruct` and `qwen3-vl:8b`; must support tools, and vision is needed to look at images), `ASTROVAULT_AI_THINK` (`on` or `off`: whether a model that can reason does so before it answers; by default the model decides), `ASTROVAULT_AI_MAX_OUTPUT` (default 4096 tokens of reasoning and answer per step) and `ASTROVAULT_AI_CONTEXT` (default 16384 tokens). Conversations (up to 100, with the lookups behind each answer) are stored in the catalog database and can be reopened or deleted from the chat. Each question is sent with as much of its conversation as fits the model's context: older lookup results are shortened first, then the oldest exchanges are left out, and only the two most recent previews stay attached. The header shows how much of that memory the last answer used; raise `ASTROVAULT_AI_CONTEXT` if your GPU has room (16384 uses about 6 GB with `qwen3.5:9b`). One question is answered at a time; expect 15–60 s per answer on a mid-range GPU. Answers can be wrong: check numbers that matter in the catalog.

