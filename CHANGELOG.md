# Changelog

## Unreleased

- **Moving objects** now says what a named object is: its type with a short explanation, size, orbit, discovery and distance that night, with links to its pages at NASA JPL and the Minor Planet Center. Objects that already have a name show the type and the links at once; select **Look up names online** again for the rest. This sends the names of the objects to NASA JPL.
- Fix: searching for **moving objects** kept every light in memory and could use up all of it in a session with many large lights, so that the system ended AstroVault. Making a movie had the same fault. Each light is now freed as soon as it has been processed.

## 0.21.0

- **Installers for Linux, Windows and macOS.** One command installs AstroVault with its own Python and adds it to the application menu, from where it opens in the browser. The same command updates it, and an uninstaller removes it and keeps the catalog. The README shows the commands.
- **Windows and macOS (beta):** AstroVault runs on both. The functions that use PixInsight are untested there.
- AstroVault started from the menu can be reached from this computer only and has a **Quit** button at the top of the Settings page. `--open`, `--quit` and `--version` do the same from the command line.

## 0.20.2

- AstroVault is now licensed under the **GPL-3.0**.
- The Settings page asks you to say hello on GitHub if you use AstroVault. It is a link only; nothing is sent.

## 0.20.1

- Fix: with Python 3.11 or 3.12, a scan stopped with an error when an archive folder was missing and another disk, such as `/boot/efi`, may not be read by you. Such disks are passed over now.

## 0.20.0

- **Sky**: single images can be hidden. Click a place and tick **Hide** in the list below the map. **List hidden images** shows all hidden ones to bring them back. The choice is saved in the catalog.
- **Sky**: the zoom buttons are now on the map itself, next to a new button for a full screen view (key **F**).
- **Moving objects** reports far fewer false objects. Warm pixels no longer mislead the alignment of the lights, the distortion of the optics is taken into account, and every track has to be a dot that really moves, leaves its place and also shows in the lights in which it was not detected. Parts of one path are joined. Sessions searched before have to be searched again; until then their old results are not listed.
- **Movies of moving objects:** Make a movie shows an asteroid or comet on its way past the stars, in the aligned lights of the night and with a circle around it. The animated GIF can be saved and shared.
- Searching for moving objects takes about a third less time.
- **Archive disks that change their name** are recognized. When a disk is mounted at another place, such as `Photos` instead of `Photos1`, AstroVault compares file names, sizes and times and then follows with the archive folders. Measurements, assignments, results and previews are kept.

## 0.19.0

- **Objects in images**, a new page: AstroVault finds the Messier, Caldwell, NGC, IC, Sharpless, Barnard, LDN, LBN and PGC objects in your stacks and checks in the pixels whether each one shows. The results are saved in the catalog database and can be searched by object, type, visibility and target. The image viewer lists the objects of the open image and outlines them in it, and Ask AI can look them up.
- Stacks without a sky position are solved by PixInsight in the background, offline, with the Gaia files selected in PixInsight. Your images are only read.
- `--find-objects` and `--object NAME` do the same from the command line.
- **Moving objects**, a new page: AstroVault compares the raw lights of a session, finds asteroids and comets that move past the stars, and shows each one with its path, speed, sky position and its place in every light. On request, SkyBoT (IMCCE) is asked for the names of known objects. All sessions can be searched in one go, and the viewer circles the objects in each light.
- **Sky**, a new page: all stacked images at their true place, size and orientation among the stars, to pan and zoom. A click lists every image at that place. Equatorial grid, horizon, meridian and compass points can be shown or hidden, the last three for any time at your home position.
- **Export selection for WBPP** on the Best stack page: saves your selection as a process icon file. Opened in PixInsight, it starts WBPP with exactly these lights and, if you like, the matching calibration frames. Nothing is copied or moved.

## 0.18.0

- **Frame series**, a new plot type in the image statistics and on the Best stack page: the lights are numbered in order of time, so the hours or days between sessions take no room. Dates and separators mark the nights, and limits and meridian flips work as in the time series.
- New quality limits start in the useful direction: HFR, FWHM and eccentricity as a maximum, stars as a minimum. Before, they started the other way round and rejected the best lights. Limits you already saved keep their direction.

## 0.17.0

- **Meridian flips** in the image statistics and on the Best stack page: a dashed vertical line in every time series marks when the mount changed sides, taken from the pier side in the image headers. Point at it for the time.
- **Ask AI** and the equipment suggestions use `qwen3.5:9b` when it is installed, otherwise `qwen3-vl:8b-instruct` or `qwen3-vl:8b` as before. `ASTROVAULT_AI_THINK=on` or `off` sets whether the model reasons before it answers.
- Ask AI can tell how many nights you observed in a period or on a target; before, it could only count sessions.
- **Stacking status** in Sessions & campaigns lists what still needs stacking, one row per target with its nights, hours and filters. Sessions are proven stacked, possibly stacked, partly stacked (a filter is missing) or without a stack. **Already stacked** and **Won't stack** take a target or a single night off the list, and can be undone.
- **Todo** lists stacking tasks only for sessions without a stack or with a missing filter, by the same rules and decisions. Before, every session without a confirmed processed image was a task.

## 0.16.0

- **Best stack**, a new page for one session at a time. As a first step it measures the raw lights and the finished stacks from the pixels: sky background, gradient, noise, star width (FWHM), eccentricity and number of stars, plus the **transparency** of each light, which compares the brightness of the same stars between frames and so reveals clouds and haze. The measurement runs in the background, can be stopped, and is stored in the catalog. Image files and the values recorded by capture software stay unchanged. Image details show the measured values too.
- **Predict and play.** For each filter, Best stack predicts the **quality score** of a stack from its signal to noise and star shape, relative to the stack of all lights. Drag the limit in any chart, or keep and reject single lights, and the prediction follows at once. Charts show the best possible result for every number of lights and the effect of the limit you are moving. Compare your selection with the predicted best, all lights, your saved stacking sets and earlier stacks whose WBPP log names their lights. Goals: balanced, fine detail or faint signal.
- **Test stacks with PixInsight.** Best stack can stack your selection and AstroVault's suggestion for real. PixInsight runs in the background without a window: it calibrates and registers the lights of a filter once, then each selection takes only seconds, always with the same files, weights and settings. AstroVault proposes darks, bias frames and flats and compares their pixel levels with the lights, which reveals sets taken with another camera offset. The working folder can be chosen and cleaned up; archive files are only read.
- Test stacks offer the calibration frames you assigned to the lights first, also when their headers differ. Frames that cannot work, such as another image size, gain or exposure, are listed with the reason.
- Calibration frames match lights by the camera confirmed in the equipment review, so one camera reported under two names no longer counts as two.
- **Leaderboard.** Every test stack is measured when it is finished: SNR, star width and eccentricity, compared with the stack of all lights on the same stars. The leaderboard ranks your stacks and AstroVault's by the measured quality score for the chosen goal, shows the prediction beside it and tells who leads. Differences up to 3 % count as a draw.
- **Satellite and airplane trails.** Measuring lights now also finds trails, even faint ones. A new chart rates them from 0 to 10, and the preview marks them. The same chart, with thresholds, is part of the image statistics in Sessions & campaigns. Every test stack is checked along the trails of its lights: the leaderboard shows whether a trail is left and which light brought it, and selects the stack without that light on request. Test stacks use PixInsight's large-scale rejection, which removes most bright trails; older test stacks can be made again with one click.
- **Measuring in the background.** Settings → Image measurements can measure new lights after every scan (off by default), and all lights of the archive that were never measured. It runs with low priority, gives way to scans and your own measurements, and can be stopped and continued.
- **Filter colors.** Charts show each filter in its own color: red, green and blue for R, G and B, a pinker red for Ha, blue-green for Oiii and gray for L. Rejected lights are red with an outline.
- **Session contents** in Sessions & campaigns can be collapsed. It starts collapsed and shows how many sessions have open questions; the browser remembers what you open or close.
- **Configurable menu.** Under Settings → Menu, pages of the left menu can be hidden and reordered. Overview stays first and Settings & import last. The menu is saved in the catalog and can be reset.
- The menu scrolls when the window is too low to show all pages.
- **Guide scopes from PHD2 guide logs.** Image headers rarely name the guide scope, but PHD2 logs the equipment profile, guide camera and focal length of every guiding session. AstroVault reads these logs, matches them with raw lights by time, and lists the profiles under **Guide scopes** and the cameras under **Guide cameras** in Equipment review. Several profiles can be merged into one guide scope. Profiles that guide through the imaging telescope are recognized as off-axis guiding.
- Logs inside archive folders are found by a scan. For logs kept elsewhere, add their folder under **Settings → Guiding logs (PHD2)**.
- Sessions & campaigns shows the guide setup of each session. Optical trains are detected per guide setup; existing default trains carry over, and a train that names no guide equipment fits every guide setup.

## 0.15.0

- **Equipment review**, a new step before Optical trains. It lists every equipment name reported in the headers with frame counts, nights and header evidence, and suggests duplicates: names identical apart from case, punctuation, an ASCOM prefix or a connection suffix such as `(USB2.0)`, shortened names, and names sharing a model word (for cameras also comparing pixel size, image size and Bayer pattern). Merge names into one device, mark them as different devices, or confirm a name on its own.
- Each confirmed device collects specifications: from the headers first (pixel size, image size, sensor type, focal length, aperture, calculated focal ratio), then from values you enter, and on request from the local AI model for fields the headers do not answer. AI suggestions stay marked unverified until you accept them.
- Mounts that capture software writes into the telescope header (for example `SkyWatcher HEQ5` in `TELESCOP`) now appear under **Mounts** instead of Optical tubes, in the review and in optical trains. Any reported name or confirmed device can be moved to another category.
- New categories **Capture software** and **Processing software**, filled from FITS and XISF headers, the PixInsight processing history (including BlurXTerminator, NoiseXTerminator, StarXTerminator and GraXpert) and software tags in TIFF, JPEG and PNG images. Versions of one program count as one entry. The first scan after the upgrade reads the TIFF, JPEG and PNG files once more to collect their tags.
- Confirmed devices can be merged with another device of the same category; reported names, missing specifications, saved trains and default trains carry over. Devices and programs that no image names can be added by hand.
- Categories in the equipment review can be collapsed. Those with names left to review start open, and the browser remembers what you open or close.
- **Split by camera** in the equipment review, for devices that share one reported name, such as two filter wheels of one brand. Each camera is assigned to a device; for filter wheels a small and a medium one are proposed from the sensor size. Optical trains, defaults and future scans follow the rule.
- Optical-train detection groups frames by confirmed device, so one setup reported under two names becomes one configuration; it takes over the default train of its name variants, and defaults assign the frames of all variants. The Optical trains page shows which names are not reviewed yet. A camera sensor set in the review is firm evidence when choosing a default train.
- Saved optical trains can be removed on the Optical trains page. Images assigned to a removed train become unassigned, and its defaults are deleted.
- Sections on the Settings page can be collapsed. They start collapsed, and the browser remembers what you open or close.
- **Catalog coverage** shows in each badge how many objects can be reached from your home position, for example `110 (90 from home)`. Set the position and the lowest usable altitude (20° by default) in Settings, or fill the position in from your image headers. Object declinations from OpenNGC are bundled; nothing is looked up online.

## 0.14.0

- Optical trains no longer include filters. A train is now either **monochrome** or **color** (one-shot color); filters stay a property of each light frame, so one mono train covers all its filters. Detected configurations show the sensor (color when the headers carry a Bayer pattern, otherwise probably monochrome) and list the filters used only for reference. A default train marked monochrome is refused for a configuration with a Bayer pattern. Saved trains get a sensor selector. On upgrade, filter lists stored in existing trains move to their notes and each train's sensor is set from its raw lights.
- Ask AI can answer which calibration frames, stacks and processed results belong to a session (new session-contents lookup). Before, such questions ran for minutes without an answer, because calibration frames have no target name to search by.
- Ask AI now prefers `qwen3-vl:8b-instruct` when it is installed: on the same archive questions it was about 4× faster (51 s instead of 240 s for six questions) and as accurate. `qwen3-vl:8b` is still used when it is the only one installed, and `ASTROVAULT_AI_MODEL` overrides both.
- The model's reasoning per step is capped (`ASTROVAULT_AI_MAX_OUTPUT`, default 4096 tokens); a reply without an answer is retried once with a request to answer directly. Numbers in answers must come from a lookup, and searches accept a single night.
- Navigation: **Image gallery** is now **Browse images** and **Image catalog** is now **Processed outputs**, and both page descriptions say what each one is for (browse every file with the full viewer, or assign trains and sessions to stacked/processed outputs in bulk). Sessions & campaigns moved above them so the three image views are listed together.
- Browse images shows **Manage in Processed outputs →** when its stage filter is MASTER or PROCESSED (or **Manage in Calibration library →** for calibration masters). It opens that page with the same search, type, stage and optical-train filters. Rows in Processed outputs and Calibration library have an **Open viewer** button; clicking the thumbnail still works too.
- Fix: session contents showed the rejection maps stored inside WBPP master files as extra calibration frames, so each filter listed every master flat of the log and every master appeared twice. Only a master's integration image is used now.

## 0.13.0

- **✦ Ask AI**: a chat with a local vision model (Ollama, default `qwen3-vl:8b`) that answers questions about your archive from read-only catalog lookups and can look at frame previews. Open it from the corner button or from the image viewer to ask about that image. Answers stream in while the model works; nothing leaves the computer. Conversations are stored in the catalog database with the lookups behind each answer, so follow-up questions ("which of those nights…") reuse earlier results, and earlier chats can be reopened after a reload or from another device.
- Statistics → Review LIGHTS can propose exclusions. Each raw light is compared with the median of lights from the same night, target, filter, exposure and camera, and is proposed for exclusion only when it is a clear outlier and clearly worse (fewer stars, softer HFR/FWHM, elongated stars or poor guiding). The reason is shown for each frame, e.g. “stars 84 vs median 141 (60%)”. Include or Exclude overrules any decision. Stacking sets record whether the proposal was used, the manual choices and how many frames the proposal removed. Nothing is moved or deleted.
- Pages load much faster, especially over the network. Building the catalog view is about 4× faster (16 s → 4 s for a 26,000-image archive) and the result is reused until the database changes, including changes from a separate command-line scan. Switching to Image catalog, Calibration library, Todo or Catalog coverage no longer rebuilds it.
- API responses are gzip-compressed (the catalog shrinks from 36 MB to 1.9 MB) and revalidated with ETags, so reloading unchanged data transfers nothing. The image inventory no longer includes full raw headers (74 MB → 3.7 MB before compression).
- The loading bar shows whether the server is preparing data, the download percentage and size, or rendering. It covers the catalog, image inventories and Todo.

## 0.12.1

- Crop and drizzle variants of a stacked light (for example `masterLight_…_autocrop.xisf`) inherit the input frames of the master whose name they extend, so they appear in their sessions, report a real integration time and trigger the multiple-stacks warning.
- Sort stacked images in session contents by filter and name.
- Add README screenshots.

## 0.12.0

- Show session and campaign contents in Sessions & campaigns: calibration per filter (flats) and exposure (darks), stacked images, processed images and WBPP logs, each with an evidence level (confirmed, documented, automatic match, ambiguous, missing) and a list of open questions.
- Read PixInsight WBPP logs during scans. Referenced frames are matched to indexed files even when the log was written on another machine (Windows drive letters, other mount points) or names calibrated/registered intermediates.
- Determine the input frames of each stacked light from confirmed relationships, the WBPP log or WBPP intermediate files, and report its real integration time, checked against `NCOMBINE`. Without identified inputs, the integration is estimated from `NCOMBINE × EXPTIME` and labelled as an estimate.
- Flag several stacked images for the same filter in a session or campaign.
- Assign lights without an `OBJECT` name to an archive target from recorded coordinates (`RA`/`DEC`, `OBJCTRA`/`OBJCTDEC`, WCS, XISF `Observation:Center`); ambiguous or conflicting pointings are flagged. The radius is configurable in Settings (default 1°).
- Classify WBPP calibrated/registered frames as `INTERMEDIATE`, so they no longer count as raw acquisitions; classify XISF images without a frame type as processed; catalog GIF images.
- Scans are much faster: metadata is committed in batches (every 250 files or 2 s) instead of after every file; a broken file still affects only itself. 6,000 small FITS files: ~80 s → ~3 s.
- Scan progress is shown immediately on page load, with counts for the missing-file check and WBPP log phases and a final "Applying optical-train defaults" phase; a "Loading catalog…" indicator with elapsed time covers catalog building. The catalog is no longer fetched twice on every page load.
- The catalog response omits full raw headers (fetched per image via `/api/frame-header`) and keeps session calibration summaries compact.
- A browser that disconnects during a response is logged in one line instead of causing a second exception.
- Show the copyright notice below the AstroVault title.
- One metadata rescan is required (reader revision change).

## 0.11.1

- Listen on all IPv4 interfaces (`0.0.0.0`) by default so the UI is reachable on the LAN; use `--host 127.0.0.1` or `ASTROVAULT_HOST=127.0.0.1` for loopback-only operation.

## 0.11.0

- Add configurable Dark, Light and Follow system appearance in Settings & import.
- Persist browser preferences, apply before first paint and synchronize appearance across tabs.
- Theme application surfaces, dialogs, status colors and SVG chart palettes while retaining neutral image backgrounds.

## 0.10.1

- Recognize confirmed stacked LIGHT masters as completed processing and turn existing-output Todo suggestions into explicit session-assignment tasks.
- Add visual bulk assignment of sessions, processed/stacked outputs and calibration masters, with optional saved stacking-set inputs.
- Persist reviewed-session completion separately from exact accepted-input lineage; add reversible per-image classification overrides.

## 0.10.0

- Add persistent session/campaign/filter/unit quality thresholds, draggable red dashed cutoffs, numeric and keyboard controls.
- Highlight rejected LIGHTS across all charts with combined rules; distinguish missing measurements and review frame decisions.
- Save accepted LIGHT stacking sets and export source path lists or indexed JSON manifests, with availability/version validation.

## 0.9.3

- Add multi-folder selection, cross-location selection review, select-displayed and bulk registration to the archive chooser.
- Register folder lists atomically with validation, canonical path deduplication and metadata restoration.

## 0.9.2

- Add a server-side archive folder chooser with path navigation, mount shortcuts, search and pagination.
- Select folders into the registration form without uploads or filesystem changes.

## 0.9.1

- Add individual and all-folder unregister controls to Settings & import.
- Hide detached images from archive views and statistics while retaining files, frame identities, assignments and provenance for re-registration.
- Preserve overlapping-root coverage and block folder changes during scans.

## 0.9.0

- Restrict Calibration library to stacked DARK, FLAT, BIAS and DARKFLAT masters, with confirmed session usage and duplicate-status filters.
- Share metadata candidate grouping and version-scoped hash verification between Todo and calibration review.
- Restrict Image catalog to stacked/processed XISF, PNG, JPG, JPEG and TIFF outputs and add real thumbnails, paging and optical-train assignment.
- Keep raw-light optical-train assignment in Sessions & campaigns and visual acquisition previews in Image gallery.
- Add strict view/filter, calibration-ancestry, duplicate-evidence and API regression checks.

## 0.8.0

- Add registered folder trees and paged file lists for targets and sessions.
- Add Todo suggestions for session stacking, poor-quality sets, calibration copies and missing covers, with persistent notes and review states.
- Add configurable quality-task thresholds and full-file SHA-256 comparisons for calibration duplicate candidates.
- Add a fullscreen-capable processed-cover slideshow with acquisition metadata, corner selection, playback controls and a viewport fallback.
- Correct target-card actions when acquisition-interval filtering adds period summaries.

## 0.7.0

- Configure optical trains from detected equipment and session-derived suggestions.
- Apply reviewed default trains to matching unassigned raw lights, including future scans.
- Add offline Messier, NGC, Caldwell and IC coverage with numbered cards and catalog-wide percentages.

## 0.6.1

- Filter target acquisitions by calendar month or inclusive UTC date interval.
- Show matching-period integration and sessions alongside archive totals.

## 0.6.0

- Default the calibration library to stacked masters and label inferred master classifications.
- Recognize common calibration-master filenames and stacking metadata.
- Configure HTTP binding through command-line options or environment settings.

## 0.5.0

- Add monthly exposure totals and a compact target-by-month acquisition matrix.

## Earlier releases

Earlier iterations introduced the local catalog, session/campaign statistics, multi-image XISF indexing, image galleries and previews, quality-export imports, processed target covers and saved cover preferences. See the architecture and README for current behavior and limitations.

## Repository setup

The initial Git import includes the completed 0.8.0 application, CI configuration, contribution guidance, issue/PR templates and distribution checks. No personal image archive or catalog database is included.
