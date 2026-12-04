# Release Studio

A standalone release-format workspace, separate from CCI. **Original formats** uses the existing Python text composers and PDF renderers; **Custom layout experiments** retains the earlier generic grid builder. The original-format path is the default because generic grids do not reproduce the real release designs.

## Original formats — faithful rendering

Double-click **Open Release Studio.command**, or run `.venv/bin/python release-builder/serve.py` from the project root. Open the local address printed by the launcher (normally http://127.0.0.1:8931/). Keep the terminal open while editing. The launcher uses this project’s existing virtual environment and does not import or launch the CCI server. To stop it, press Ctrl+C in that terminal.

1. Choose FLIGHTKEYS (AA), JetPlan, FOS or Hawaiian.
2. Load the flight XML and choose **Generate original PDF**. The real PDF appears in the viewer and is available through **Download PDF**.
3. Add **Reusable text changes** for literal labels/text you want to replace after the original renderer composes each new flight. Export/import an **original template** to retain the format selection and replacement rules. Rules apply sequentially to all literal matches; changes to field widths can disturb fixed-width alignment. Rules have no expression execution.
4. Expand **Formatted source** for advanced, flight-specific edits and choose **Update PDF from source**. Preserve renderer markers in brackets. These direct source edits are not included in template export. Generating again from XML replaces direct edits.

Original template exports are `{version:1, engine:"original", format, replacements}`. Every new XML is composed afresh, including its variable-length navlog, weather and NOTAMs; the exported template does not freeze a sample flight’s values. Any personal text deliberately entered in replacement rules is part of the export. There is no automatic persistence of original-format XML, generated source or PDFs; download/export before closing.

XML is sent only to the loopback-only helper on this computer. Worker processes disable outbound DNS/network connections and keep PDF intermediates in temporary directories. The local API requires a same-origin request and a per-launch token; static serving is restricted to the editor assets. Legacy renderer diagnostics are suppressed because they can contain flight data. Existing renderer configuration/font/data files are read as usual. No CCI database or production release is changed.

This uses each renderer’s original text composition and `save_as_pdf`, preserving its font metrics, whitespace, navlog drawing and pagination rules. It is an offline rendering workspace, not the complete production packet wrapper: remote map downloads and packet-level inserts/separate W&B PDFs are unavailable, and Hawaiian source composition does not insert the generated performance PDF. Existing renderer behavior and limitations remain. Typography uses each renderer with its thin-Courier font choice. It is not yet a drag-and-drop editor for the original PDF geometry.

Opening index.html directly still provides the custom grid editor, but original rendering requires the launcher. The page explains that requirement.

## Custom layout experiments

The earlier static grid builder remains available through **Custom layout experiments**. Keep index.html, studio.css, studio.js, native.js, catalog.js and templates.js together. This mode’s saved layouts and template adaptations are separate from original-format templates. Its instructions follow.

1. Select **FLIGHTKEYS (AA)**, **JetPlan**, **FOS** or **Hawaiian** at the top and choose **Use template**, or choose **Add starter sections**, or choose a category and add a section from the field library.
2. Select **Add fields here** on the target section, then choose its fields from the library. Search matches labels, meanings and XML paths within the selected category.
3. Change labels and display formats; use the arrows to reorder fields/sections. Fields within a nested record stay grouped together. Choose **Start on a new page** for explicit print breaks.
4. Choose **Load flight XML** and select a SimBrief OFP XML, such as the supplied KLAX–PHLI ETOPS release. XML is parsed locally in memory; it is not uploaded or stored in the draft.
5. **Save draft** stores the current layout in this browser. **Export layout** downloads a portable JSON layout; import it in another browser to continue. Saving replaces the single saved draft, so export variants you want to keep. Local-file browser storage behavior varies; exported files are the durable copy.
6. **Print preview** opens the browser print dialog; select Save as PDF if desired. Printed output is a layout draft, not a production release.

The layout starts empty unless a saved draft exists. Undo/redo tracks this session's last 60 edits. No supplied XML values are embedded in the app. HTML and XML values render as plain text, including markup fields. Browser file-picker labels are keyboard-focusable through their associated inputs. XML inputs are limited to 15 MB; imported layouts to 1 MB, 60 sections and 200 fields per section. XML with DTD/entity declarations is unsupported.

## Limits

The field library is a snapshot of `docs/release_xml_catalog.json` (1,112 paths). Paths/labels with unresolved or proposed meanings are marked in the editor. Empty sample branches cannot be expanded until additional samples are cataloged. Repeated records retain their parent context; each record group previews up to 200 entries and displays a truncation notice. Root section selection also permits natural repeated child sections, such as navlog fixes and suitable airports.

The preview uses fixed-width Letter canvases scaled to the available space. Explicit page breaks create separate numbered draft page groups. These groups can grow beyond one physical page with long content; automatic overflow pagination remains the browser print dialog’s responsibility and may vary by browser. This is not a ReportLab/PDF.js preview. Source-data editing, production PDF rendering, drag-and-drop, automatic ETOPS section hiding, custom field expressions, a library of user-saved templates and cross-device sync are not implemented. Default field display is raw; alternate formats are optional proposals. Mass formatting requires recognized release units. No calculations, operational validation or recalculation of source performance data is performed.

The builder is separate from the CCI application. It does not alter server routes, databases, saved releases or deployment settings.

## Validation

From the project root:

- `node --check release-builder/studio.js`
- `node tests/release_builder.cjs`
- `.venv/bin/python -m unittest discover -s tests -p test_release_xml_catalog.py`

The Node checks use a minimal DOM model for editor logic; they are not visual browser tests. Browser visual QA was blocked by the available preview tool's local-file URL restriction. Manual checks remain: open index.html, load the ETOPS XML, inspect repeated diversion/airport rows, save/reload a draft, export/import a layout, and inspect print pagination.

`catalog.js` is a generated, value-free snapshot assigned to `window.RELEASE_CATALOG`. The Node tests compare it with the canonical JSON catalog. When that JSON changes, back up the existing snapshot and regenerate it as JavaScript using `json.dumps`, escaping `<` as `\u003c`; keep both catalogs in sync.

## Existing-format templates

The template picker provides four editable XML-backed adaptations:

| Template | Inspected source | Main organization |
| --- | --- | --- |
| FLIGHTKEYS (AA) | MASTERLOG.py | Release header, fuel requirements, weights, alternate/profile, ATC plan, navlog, crew, winds, ETOPS, weather, NOTAMs and source takeoff data |
| JetPlan | MASTERLOG_JetPlan.py | Dispatch cover information, weights/fuel/crew, flight-plan page, TIME/DIST/FUEL navlog, winds, ETOPS, weather, NOTAMs and source takeoff data |
| FOS | MASTERLOG_FOS.py | IFR release summary, alternate/ATC plan, navlog, weights/planning, fuel ladder, remarks/crew, winds, ETOPS, weather, NOTAMs and source takeoff data |
| Hawaiian | MASTERLOG_Hawaiian.py | IFR header, alternate, ramp/FUBO/weight summary, ATC plan, wind summary, fuel breakdown, briefing/crew, source takeoff data, weather and NOTAMs |

Choose **Use template** to replace the working layout with a copy; **Undo** restores the previous layout. The original template remains unchanged. Export variants to keep them. Loading a template does not replace the flight XML. Existing saved drafts still load. Text-size controls and record tables are retained through draft save and layout export/import; tables offer columns only for fields directly within the selected record. Nested collections remain grouped record fields.

Each template is also a portable JSON layout under `templates/`. `templates.js` embeds the same layouts for offline use. These are approximations of section order, labels, content choices and page grouping, not pixel-exact reproductions of the legacy PDF renderers. Generated calculations, custom fixed-width composition, handwritten signature areas, maps, DECS/operator attachments and performance PDF inserts are not converted. The included takeoff data binds the source XML; it is not a reconstructed TPS/TLR calculation. Hawaiian follows its existing dedicated renderer without adding an ETOPS page; add ETOPS fields from the library if desired. The generic preview labels do not imply certification of any airline's release.

To update these manually reviewed mappings, edit `release-builder/build_templates.py`, then run `python3 release-builder/build_templates.py` from the project root. The generator backs up changed existing outputs under timestamped `.backups/` directories, does not overwrite identical outputs, and does not execute legacy renderers. Record regeneration in CHANGELOG.md. Run `node tests/release_builder.cjs` afterward to check field bindings, all template loads, undo, old-draft compatibility and JSON/bundle parity.

## Page composition controls

Sections now have **Full page width**, **Half page width** and **Third page width** controls. Adjacent sections share a row when their widths fit. Each section can show label/value rows, two or three field columns, compact inline rows, or a table (for direct fields of a repeated record). These settings survive draft save/export/import. Nested collections remain grouped within their owning record. The root flight header resolves nested source fields into a compact grid in user-defined order.

Existing templates now set compact header grids, side-by-side summary blocks, appropriate fuel rows and tabular navlogs. Refresh the page and choose **Use template** again to load the revised composition; existing saved layouts are intentionally retained rather than automatically rewritten. Changing templates can be undone.

**Fit page** scales the page canvas without converting it into a narrow stacked list. **Focus preview** hides the library/editor for a larger view; choose **Show editor** to return. The canvas retains its column layout on small screens; zoom affects the preview, not printing. Field lists in the editor are collapsed unless their section is selected for adding fields.

The structural test suite checks separate page groups, column classes, table placement, XML record rendering and 50% fit scaling. Browser visual inspection remains outstanding. Layouts remain adaptations rather than exact reproductions of the legacy renderers.

## Native rendering validation

Run `.venv/bin/python -m unittest discover -s tests -p test_release_studio_native.py` and `node tests/release_native.cjs`. These check all four PDF engines, page breaks, reusable changes with two different flights, rejected input, XML/source editing requests and template exports without XML/source values. The supplied ETOPS XML was also rendered successfully through all four original engines, and the first page of each PDF was rasterized and visually inspected. Initial-page text bounds were checked against page dimensions. This does not constitute a full review of all generated pages. The local HTTP API was checked for working PDF generation, origin/token enforcement and restricted asset access. The browser viewer itself has not been visually inspected.


## North Jet — local release preview

Select **North Jet (local preview)** in **Original formats** and load `northjet-demo.xml` from this folder, or load a SimBrief OFP XML. Choose **Generate original PDF**. The included demo uses synthetic crew/flight/loading values and deliberately omits CG, station arms/moments and aircraft limits. A rendered sample is available at `output/pdf/North-Jet-local-preview.pdf` in the project root.

This local-only renderer follows the supplied NetJets release section structure with the supplied North Jet mountain/wordmark. It is not registered as a production CCI release format. The SVG is retained in `assets/north-jet.svg`; PDF output draws its mountain as vectors and uses the built-in Helvetica italic/bold family as an Arial substitute. Three base pages cover summary, loading/fuel and flight plan/navlog; long content flows onto additional pages with repeating table headers. Source weather is appended when available. NOTAMs, performance, maps and operational acceptance statements are not generated.

North Jet **Formatted source** is JSON, rather than fixed-width text. Edit JSON values and choose **Update PDF from source**; keep `preview: true`. Every page remains marked as a local preview. Regenerating from XML replaces source edits. Template export retains the format and literal replacement rules, not flight data. Replacement rules operate on serialized JSON and must preserve valid JSON.

Standard SimBrief fields supply aircraft, airports, crew, route, times, fuel, weights and navlog. Missing fields remain dashes and no CG/performance/limits are inferred. Fuel `min_takeoff` is labeled **Minimum Takeoff Fuel**, excluding taxi. Optional `OFP/northjet` fields supply regulation, operation, flight_type, operational_control, departure_fbo, destination_fbo, takeoff_alternate, second_alternate, adults, children, infants, cg, cg_forward, cg_aft and remarks. Optional `northjet/loading/item` records accept station, arm, weight and moment; the renderer displays these without balance calculations. Confirm source units and field meaning before expanding this preview into operational use.

Validation: `.venv/bin/python -m unittest discover -s tests -p test_northjet_release.py`, existing `test_release_studio_native.py`, `node --check release-builder/native.js`, and `node tests/release_native.cjs`. The sample PDF's three pages were rendered and visually inspected. A live loopback HTTP generation check passed; browser interaction itself was not visually tested.
