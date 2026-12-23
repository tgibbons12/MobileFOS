## 2026-12-23 — Deicing report follows the weather

- Purpose: the deicing report said ACTIVE at every station from October to April. Requested by Toby, along with leaving some stations out.
- Behavior: new deicing.py reads the METAR, the TAF at departure time and runway condition reports, and gives ACTIVE, STANDBY or NOT REQUIRED with the reason, including overnight frost. Fluids match the reason and the Type I mix matches the temperature. Departure stations also get the location, frequency and deicing NOTAMs; arrival and alternate get the need only. In warm months the page is left out unless the weather calls for it.
- Excluded stations: everything within 29 degrees of the equator, plus the list in `_WARM_STATIONS`. `station_ops` `deice.excluded` true or false overrides it. If one does get icing weather, its field report says deicing is not available. The `deice` keys type2 and type4 are no longer read.
- Not included: holdover times and deice duration.
- Files: deicing.py (new), field_report.py, tests/test_deicing.py (new), tests/test_field_report.py.
- Backup: c1efbdf in git is the prior version. Revert this commit to roll back.
- Validation: new and existing field report, Pilgrim, JetPlan, FOS and FlightKeys layout tests pass. Generated PHL-SYR in all four formats, plus snow, freezing rain and frost weather in JetPlan. Not run through MobileCCI with a saved leg. Not deployed.

## 2026-12-23 — One field report for every release format

- Purpose: fuller field and deicing reports in FlightKeys, FOS, JetPlan and Pilgrim, from one new module, field_report.py. The three separate copies in the generators are removed.
- Behavior: adds a report for each alternate, runway condition codes, closures and outages with the NOTAM text, ATIS runway and approach lines, ramp and deice pad closures, station hours from the route network, and equipment status. JetPlan and Pilgrim gain company and approach frequencies and the deicing report. Expired and future NOTAMs are ignored. Company frequencies, 555-01xx phones, equipment and agent names are generated from the station code, so they stay the same for a station. `station_ops` in config.json still overrides them, by ICAO or IATA code.
- Report times: DATE/TIME is when the release was generated, in station time. UPDATED is never earlier than the ATIS and NOTAMs the report quotes; otherwise it is generated within opening hours. Reports 3 or more hours old carry the REPORT LAST UPDATED banner from the regional reference. Deicing reports have their own UPDATED line.
- Files: field_report.py (new), MASTERLOG.py, MASTERLOG_FOS.py, MASTERLOG_JetPlan.py, MASTERLOG_Pilgrim.py, release_engine.py (field and deicing pages stay together through END DATA), tests/test_field_report.py (new).
- Backup: none kept locally (cloud session); 972bacd in git is the prior version. Revert this commit to roll back.
- Validation: 13 new tests pass; the other release tests match the prior commit, including its existing failures. Generated PGM 6360 PHL-SYR in all four formats from a real SimBrief file. Not run through MobileCCI with a saved leg.
- Not deployed, for the same reason as the entry below.

## 2026-12-23 — Pilgrim release matched to a real regional release
- Purpose: Toby supplied a real regional dispatch release as the reference for the PGM format. MASTERLOG_Pilgrim.py now follows its layout: Courier New 12 on a 13.6 pt line, release and acceptance text, fuel/weight block, navlog and spot wind columns, station weather, and NOTAMs by station and subject. Sections run on instead of each starting a page.
- Behavior: NOTAMs cover departure, destination and alternates only; en route center NOTAMs and ATIS text are no longer printed. T/OFUEL excludes extra fuel, which has its own row. Spot winds are for the planned level, +2000, -2000 and -4000 ft, interpolated by vector between SimBrief levels. The TLR keeps the shared Pioneer figures with Pilgrim headings and spacing. The telex address lines are fictional.
- Files: MASTERLOG_Pilgrim.py, release_engine.py (a Pilgrim page shared by two sections goes to both extracted documents), tests/test_pilgrim_release.py.
- Backup: none kept locally (cloud session); dba7563 in git is the prior version. Revert this commit to roll back.
- Validation: 7 Pilgrim tests pass. Generated PGM 6360 PHL-SYR from a real SimBrief file, 18 pages (57 before), and inspected every page. Not run through MobileCCI with a saved leg.
- Not deployed: production was uploaded from the Mac mini and is ahead of main, so deploying this branch would remove that work.

## 2026-12-20 — FlightKeys oceanic fixes and ORV

- MASTERLOG.py shares one inbound ORV grid across ETOPS and standalone routes, uses packet headers and corrects absolute index links. NW oceanic labels now use paired names and short identifiers, with aligned FPR and wind rows. Long names wrap and LEBL uses EL PRAT. README.md documents display scope. Updated tests/test_release_reference_layout.py.
- 38 local and 35 main-based targeted tests passed plus the ETOPS geometry check. Inspected rendered ORV and verified synthetic packet columns, page order and internal link targets. Used reconstructed NAC86 fixes and sample XML, not a live release. True course falls back to a great-circle calculation if absent.
- Backups including CHANGELOG.md in .backups/20261221T0019Z-orv/ with prior main files in production/. Intermediate copies in .backups/20261221T0024Z-orv/ and .backups/20261221T0026Z-orv/. Stage /tmp/fky-orv-stage. Revert this change on main to restore prior behavior.

## 2026-12-20 — FlightKeys dispatch packet and MobileCCI integration

- MASTERLOG.py adjusts the flight plan and navlog layout, adds estimated step climb points at 1,000 ft/min and handles missing runway assignments. simbrief_ofp.py, fos_pages.py, server.py and release_schedule.py share saved crews, station clocks and gates. New fil_apax.py resolves crew sources and same-tail continuations. Printed CNX values can be simulated and carry no footnote. See README.md for assumptions.
- Updated tests/test_release_reference_layout.py. Added tests/test_fky_cci.py and tests/test_fil_apax.py. 33 targeted checks passed against the main-based build, along with a mocked import, gate reassignment, reimport and PDF generation. No live flight tested. No database migration.
- Local backup .backups/20261221T000157Z-fil-final/production/ for the modified production files. Added files have no prior versions. Revert this commit to roll back.

## 2026-12-06 — CCI: one aim-CG / load packet for every fleet
- Purpose: CCI alone decides, per fleet, whether a flight gets an aim CG, its basis and %MAC range, and the load that goes with it. Receivers apply the packet or report "no target".
- New `cg_fleets.py`: fleet registry (A319/A320/A20N/A321/A21N and A333/A339 ZFW 20–34 generated; B736/B737/B738/B739/B38M TOW 18–24 planned; MD80 family TOW 8–19 master TPS; MD11 ZFW 9–35 loadplan; E170/E175/E190/E195 TOW 15–25 generated, as Toby chose). Fleet codes resolve through `fleet_codes.FLEET_TYPE_ICAO` (moved from server.py unchanged). One builder, `build_load_packet(record, payload)`. Every packet has `aim_cg {basis, unit, value, range}`, `wbd_load` when planned inputs are known, identity and `apply_loading: false`. An unlisted fleet, or an MD80 / MD-11 release without its master plan, gets `no_target: true` with a reason. schema_version stays 1/2/3 so installed receivers keep working.
- Callers: `aircraft_exchange.py` (loadPacket; no_target reason in loadError), `GET /api/plugin/aim-cg`, `GET /fos/<id>/load-target`, the TPS writer through `aim_cg.py` (737 TPS CG = packet aim CG; A32F/A339 and MD80 TPS values from the packet). Release generation stores the MD-11 `loadplan_balance` and the builder makes the packet; older cached MD-11/MD80 `aircraft_master_load` packets are served as before, with range added.
- `loadplan_payload.py`: cargo limit per fleet (MD-11F up to 250,000 lb), so MD-11 legs get a wbd_load.
- Unchanged values: A32F/A330, 737 and MD80 aim CG / wbd_load are identical to 9ba240b for the same flight (compared on OFP fixtures). MD-11 aim = round(loadplan ZFW MAC, 1), as before.
- Tests: new tests/test_cg_fleets.py (each family, fleet-code resolution, unknown fleet, exchange no-target); updated test_aim_cg, test_a330_load_packet, test_loadplan (aim_cg now carries range, MD-11 gets wbd_load) and exchange stubs. Full suite: 535 passed; the same 45 failures/7 collection errors as the unmodified tree, none new.
- Backup: not kept locally (cloud session); 9ba240b in git is the prior version. Roll back by reverting this commit and redeploying.

## 2026-12-06 — CCI aim CG for A319 / A320 / A20N
- Purpose: A319, A320 and A20N OFP loads never fetched the CCI aim CG / CCI load, so the ToLiSS loader had no ZFW target. The backend (aim_cg.build_a321_target, GET /api/plugin/aim-cg) already serves all three; the gate was in the installed plugin's NACCloseout/aircraft_identity.py (fixed in PythonPlugins, see WebACARS/CHANGELOG.md).
- Files: scripts/xppython/aim_cg_client.py (accepts A319/A320/A20N/A321/A21N/A333/A339, same set as the plugin; the installed plugin uses NACCloseout/aim_cg.py, so this copy is reference/tests only), tests/test_aim_cg.py (A319/A320/A20N packet case)
- Backup: none needed in git history; no server runtime change, so no redeploy changes behaviour.
- Validation: tests/test_aim_cg.py 6/6. Packets built for A319/A320/A20N with a planned load carry ZFW aim CG and wbd_load. Not tried in the sim.

## 2026-12-05 — Avio: every Preflight tile is a removable widget
- Purpose: Toby couldn't delete all widgets: Briefing cards, origin weather, Takeoff data, OFP and OOOI were fixed tiles. They are now widgets (default set for every pilot), so any tile can be removed, re-added or reordered, down to none. Saved lists get a "_v2" marker; older lists get the defaults put in front once.
- Files: aviobook/views.py (WIDGETS, DEFAULT_WIDGETS, pilot_widgets), aviobook/__init__.py, aviobook/templates/aviobook/preflight.html
- Backup: .backups/20261205T1858Z
- Validation: tests/test_aviobook_web.py; harness: defaults shown, remove all -> only +, re-add OFP + Duty clock.

## 2026-12-05 — Avio: Duty clock widget (Part 117 FDP)
- Purpose: Toby asked for one surprise feature. New opt-in Preflight widget "Duty clock": report time of the leg's duty day, max FDP from 14 CFR 117 Table B (report hour x segments), FDP end (local + Z), scheduled release and margin, live remaining time. Tile itself shows the live remaining FDP (or time to report) and turns amber under one hour.
- Files: aviobook/views.py (WIDGETS duty, fdp_limit, duty_clock), aviobook/__init__.py (_duty_for, day date in _trip_days), aviobook/templates/aviobook/preflight.html, aviobook/static/widgets.js (v=3), aviobook/static/avio.css (v=63), shell.html
- Backup: .backups/20261205T1850Z
- Validation: tests/test_aviobook_web.py; harness: KBNA report 06:45L, 3 seg -> 12:00 max, ends 18:45L/0045Z, release 2200Z, 2:45 margin.

## 2026-12-05 — Avio PDF: full markup bar
- Purpose: Toby asked for a full markup tool. Bar at the bottom (in place of the page strip while marking up), modelled on iPad Markup: undo, redo, pen, smart highlighter, eraser, text, line, arrow, box, circle, three widths, six colours plus a custom colour picker, clear page. Undo history per open document; ink still saved per page on the device.
- Files: aviobook/static/avio.js (v=21), aviobook/static/avio.css (v=61), aviobook/templates/aviobook/shell.html
- Backup: .backups/20261205T1837Z
- Validation: tests/test_aviobook_web.py; harness drew each tool, typed text, undo x2 then redo, clear page, portrait 820x1180.

## 2026-12-05 — Avio PDF scrubber: smaller, cyan current page
- Purpose: Toby: the page scrubber took too much of the page and the current-page outline should be cyan. Strip about 40% smaller (thumbnails 22x30, current 44 tall), outline cyan #7bdaff, bubble smaller; pages fit the extra height.
- Files: aviobook/static/avio.css (v=60), aviobook/static/avio.js (v=20), aviobook/templates/aviobook/shell.html
- Backup: .backups/20261205T1837Z
- Validation: harness scrub to 24 of 39 screenshot.

## 2026-12-05 — Avio PDF viewer: iPad-style scrubber, markup tools
- Purpose: Toby showed the iPad's own PDF scrubber and asked for a better pen: smart highlighter, colour selector, eraser. The page bar is a floating dark pill of small thumbnails sampled across the document, the current page raised and outlined, with an "n of N" bubble while dragging. The pen button opens a tools pill: Pen (red, blue, black, green), Highlight (yellow, green, pink, blue; snaps to the text line under the stroke using the PDF's text positions, or to a straight bar on scanned pages when the stroke is level), Eraser. Tool and colours are remembered on the device.
- Files: aviobook/static/avio.js (v=15), aviobook/static/avio.css (v=52), aviobook/templates/aviobook/shell.html
- Backup: .backups/20261205T1815Z (avio.js.pre-pen)
- Validation: tests/test_aviobook_web.py; harness: scrub to 24 of 39 with bubble; highlight over the release's first line snapped to the text; blue pen line; eraser cut through it.

## 2026-12-05 — Avio: PDF page scrubber, SEQ labels, navlog Undo Direct
- Purpose: Toby: the PDF preview bar should be a slim scroller of small page icons, pairings should read "SEQ", and navlog directs need an undo. PDF strip is now one small page icon per page (current page enlarged with its number); tap or drag along it to move. Pairing headers and cards show "SEQ <n>". Navlog long-press menu shows Undo Direct while a direct is active; it restores the skipped waypoints.
- Files: aviobook/static/{avio.js v=13, avio.css v=50, navlog-entry.js v=8}, aviobook/templates/aviobook/{_ui,pairings,pairing_library,ofp_navlog,shell}.html
- Backup: .backups/20261205T1815Z
- Validation: tests/test_aviobook_web.py; harness: scrubber tap -> page 3, Direct To skips 2 rows, Undo Direct shown and clears them.

## 2026-12-05 — Avio pairings: one look for My Pairings and the library, richer cards, plane points forward
- Purpose: Toby: the pairing library looked different from My Pairings (he prefers the 144745 layout), collapsed cards need legs, layovers, day count and RPT/RLS, and the plane icon faced backwards. Library sequence detail now uses the My Pairings header (routing, Credit/Block/TAFB/Legs/Days) and leg cards; both lists use one card: sequence, routing with layover stations highlighted, chips for days, legs, RPT, RLS, and a LAYOVERS line. Leg plane icon mirrored to point toward the destination.
- Files: aviobook/templates/aviobook/{_ui (pcard, pdays macros),pairings,pairing_library}.html, aviobook/static/avio.css (v=48)
- Backup: .backups/20261205T1815Z
- Validation: tests/test_aviobook_web.py; harness My Pairings screenshot; library rendered with a stubbed PFT DEN 320 pack (status 200, cards and detail checked by screenshot).

## 2026-12-05 — Avio Library, Briefing Cards to Library, widget order/remove
- Purpose: Toby asked for his briefing sheets in the Library sorted Airline > Fleet > Type (Pioneer > A320 > Briefing Guides), the Briefing Cards tile to open that folder, and a way to reorder and remove widgets. Library screen lists folders at left and documents as thumbnail cards that open in the PDF viewer. Briefing Cards opens the leg's airline (operator ICAO -> folder, PFT = Pioneer) and fleet (A320 family) Briefing Guides folder, else the Library. Widget picker now has an ordered ON PREFLIGHT list (up, down, remove) and an ADD list.
- Files: aviobook/library/Pioneer/A320/Briefing Guides/*.pdf (13, from Toby's aom-builder out/briefing_sheets), aviobook/__init__.py (/avio/library, /avio/library/file, _brief_folder), aviobook/views.py (leg.operator), aviobook/templates/aviobook/{library (new),preflight,shell}.html, aviobook/static/{avio.css v=47, widgets.js v=2}
- Backup: .backups/20261205T1815Z
- Validation: tests/test_aviobook_web.py; harness: Library renders 13 thumbnails; picker add/up/remove/save -> tiles Crosswind, Unit converter; NJT leg Briefing Cards -> Library root.

## 2026-12-05 — Avio PDF viewer: page per screen, swipe, page strip, pinch zoom, fit to screen
- Purpose: Toby: PDFs load fitted to the screen, swipe side to side with a preview bar below, and allow pinch zoom inside PDFs only. Pages fit the viewer (width and height), one per screen with scroll snap; a thumbnail strip below jumps to a page and follows the current one; pinch zooms the page in view (1-5x, sharp re-render), one finger pans while zoomed, double tap returns to fit. The rest of the app still never zooms.
- Files: aviobook/static/avio.js (v=12), aviobook/static/avio.css (v=45), aviobook/templates/aviobook/shell.html
- Backup: .backups/20261205T1815Z (avio.js.pre-pdf)
- Validation: harness 1180x820 with touch: 39-page release fits (468x605 in 1180x629), strip tap -> 3/39, prev -> 2/39, CDP two-finger pinch -> page 1375x1779.

## 2026-12-05 — Avio: navlog entry sits just above the keypad, delete key keeps the keypad, navlog header gap
- Purpose: Toby: the navlog entry box jumped to the top with dead space above the keypad, delete made the keypad vanish, and scrolled navlog rows showed through a gap above the column headers on iPad. Number-entry dialogs now sit just above the keypad (bottom-anchored, never move). Keypad keys act on press with touch default prevented (no focus loss, callouts or zoom); delete repeats when held. Navlog headers are sticky per cell with opaque fill over the row gaps (iPad Safari left a sticky thead's gaps see-through).
- Files: aviobook/static/avio.js (v=10), aviobook/static/avio.css (v=44), aviobook/templates/aviobook/shell.html
- Backup: .backups/20261205T1815Z
- Validation: harness with touch: CONFIRM dialog at y=145 bottom 514, keypad 522-810, unchanged through open/type; del,del,2,del leaves 35 with keypad still shown; navlog scrolled 40px shows opaque header.

## 2026-12-05 — Avio Preflight + widgets, header room, no dead space
- Purpose: Toby asked for optional widgets behind a + tile, saved to the pilot's profile. + opens a picker: calculator, origin/destination D-ATIS (datis.clowd.io, 2 min cache), destination weather, unit converter (kg/lb, L/USG, C/F, hPa/inHg, m/ft, km/nm), crosswind, W&B, navlog, destination airport. Chosen widgets follow the default tiles, + sits in the next slot. Also: times no longer clip the bottom of the header boxes, less empty space under the checklist, portrait tiles wrap five to a row.
- Files: models.py (users.avio_widgets), server.py (migration), aviobook/__init__.py (/avio/widgets, /avio/datis/<icao>), aviobook/views.py (WIDGETS, datis), aviobook/templates/aviobook/{preflight,_ui,shell}.html, aviobook/static/{avio.css v=42, widgets.js (new)}
- Backup: .backups/20261205T0925Z
- Validation: tests/test_aviobook_web.py; Playwright: picker saves and reloads with tiles, calculator 12x3=36, crosswind 27/300@20 = 10 kt from R, head 17; kg->lb. D-ATIS not reachable from the build container (shows "No D-ATIS" there).

## 2026-12-05 — Avio Preflight tiles left, UTC/LT toggle, STD countdown, shorter header
- Purpose: Toby's feedback on landscape Preflight. Tiles sit in a two-wide column at left with the checklist beside it; the three-box header is shorter (flatter swoop, tighter padding). UTC | LT pill on Preflight and Briefing swaps every leg time (header, swoop, Briefing ATC time), choice kept per device. Preflight gets the status pill in Briefing's spot: countdown to STD, +HH:MM past STD until OUT is recorded, then the usual ON TIME/DELAYED/ARRIVED.
- Files: aviobook/views.py (dual_times, _tz, leg.tz), aviobook/templates/aviobook/{_ui,preflight,briefing,shell}.html, aviobook/static/avio.css (v=41), aviobook/static/avio.js (v=8)
- Backup: .backups/20261205T0912Z
- Validation: tests/test_aviobook_web.py 16 passed; harness screenshots 1158x798 and portrait; toggle checked in Playwright (KBNA 13:45 LT -> 19:45Z, kept after reload and on Briefing).

## 2026-12-05 — Avio Preflight fits one landscape screen
- Purpose: Toby reported Preflight ran across several pages in iPad landscape. In landscape the header, swoop, phase tabs and tiles stay fixed and only the checklist scrolls; tiles 84px, rows 48px, tighter swoop padding. Portrait unchanged.
- Files: aviobook/templates/aviobook/preflight.html (main.pf), aviobook/static/avio.css (v=40), aviobook/templates/aviobook/shell.html
- Backup: .backups/20261205T0912Z
- Validation: harness at 1158x798 (iPad landscape): page height = viewport, checklist scrolls.

## 2026-12-05 — Pioneer PFT-117 manual zone report
- Purpose: Toby supplied Pioneer's Passenger Load Manifest / Manual Aircraft Zone Report (PFT-117). PFT legs on the A320 family now get it as their Cabin Zone Report: the scanned form with GSA name/ID, date, flight, city pair, zone row ranges and seats for the A320 or A321 line, adult/child/total/infant per zone (passengers split by zone seats), jumpseat zone, totals, total onboard and WCOB, handwritten in the CZR pen.
- Files: cabin_zone_report.py, server.py (_is_pioneer, _cabin_zone_allowed, CZR operator), assets/forms/pioneer-zone-report.jpg (new), tests/test_pioneer_zone_report.py
- Backup: .backups/20261205T0850Z
- Validation: new tests; rendered DEN-FLL A320 sample checked against the form. tests/test_cabin_zone_report.py fails identically before this change (assets/forms/cabin-zone-original.png is not in the repo).

## 2026-12-05 — Weight & balance as its own report (JetPlan)
- Purpose: Toby asked to drop the WEIGHT AND BALANCE DATA page from the JetPlan release and add an equivalent W&B report separately. JetPlan now writes it to -WBR.pdf (header with airline/flight/date/route/tail/type/RLS, the same load/limits/compartment/cabin table, plus ZFW/TOW/LDW margins, limiting weight and underload, trip burn and landing fuel). release_engine returns it through a new extras dict; the release payload stores wbr_pdf_b64; CCI's All Commands list shows it as WB "Weight & Balance" (download kind wbr); Avio's Flightbox lists it and the W&B nav item opens it.
- Files: MASTERLOG_JetPlan.py, release_engine.py, server.py, aviobook/views.py, aviobook/__init__.py, aviobook/templates/aviobook/shell.html, tests/test_jetplan_frontier_layout.py
- Backup: .backups/20261205T0850Z
- Validation: new test (release has no W&B page, WBR has it with margins); aviobook/delta/pdf_spacing/release_studio/northjet/calendar tests pass. test_release_leak and test_release_fmc_isolation fail identically without this change.

## 2026-12-05 — JetPlan flight plan: ATC FPL under fuel remaining
- Purpose: Toby asked the ATC flight plan block to sit directly under FUEL REMAINING AT DESTINATION on the JetPlan flight plan page.
- Files: MASTERLOG_JetPlan.py
- Backup: .backups/20261205T0840Z/MASTERLOG_JetPlan.pre-fpl.py
- Validation: tests/test_jetplan_frontier_layout.py; DEN-FLL sample checked.

## 2026-12-05 — Release METW from driftdown; aircraft status by type
- Purpose: Toby asked METW on the JetPlan release to use the engine-out driftdown calc (it printed structural MTOW) and the //AIRCRAFT STATUS// line to follow the fleet type instead of a fixed CAT IIIB. The OEI tables and interpolation moved out of MASTERLOG into oei_driftdown.py (MASTERLOG now imports them, same output); JetPlan METW = oei_driftdown.metw(); approach category table by ICAO type (unknown types CAT I).
- Files: oei_driftdown.py (new), MASTERLOG.py, MASTERLOG_JetPlan.py, tests/test_jetplan_frontier_layout.py
- Backup: .backups/20261205T0840Z
- Validation: new tests (category, METW with/without terrain); FlightKeys and JetPlan releases generate from the DEN-FLL fixture; aviobook/delta/pdf_spacing/release_studio/northjet tests pass.

## 2026-12-05 — JetPlan release matched to the Frontier dispatch release
- Purpose: Toby supplied a real Frontier release; JetPlan pages 1-2 brought in line: taxi burn in lbs, one SEATS figure, no CARGO line, calm wind 0000, QNH/temp from METARs when no TLR conditions, double rule after the signature; PLAN 002 / CI 04 padding, LIMIT column only real limits (SOW blank, TOW = structural), FOB = takeoff fuel, ramp row ---, fuel remaining in hundreds (0079), AVG W/COMP + average cruise OAT, ICAO FPL one field per line wrapped at 63; navlog origin airport row + rule, fuel/burn in hundreds of lbs, FL as tens (35), CL/DC in FL and GS during climb/descent, ZNT in minutes, TAS over GS and burn over FRMG. Header airline name already comes from the ICAO code.
- Files: MASTERLOG_JetPlan.py, tests/test_jetplan_frontier_layout.py, tests/fixtures/frontier_den_fll.xml
- Backup: .backups/20261205T0745Z (MASTERLOG_JetPlan.post-font.py)
- Validation: new layout tests; generated DEN-FLL release compared against the scan; aviobook/delta/pdf_spacing/release_studio/northjet tests pass.

## 2026-12-05 — JetPlan release in Courier New (the FOS face)
- Purpose: Toby asked the JetPlan release (Frontier-style, used by Avio) to use the font CCI's FOS release uses; default font choice now loads Courier New from assets/fonts/cour.ttf (installed by railpack build) instead of built-in Courier, falling back to Courier when absent.
- Files: MASTERLOG_JetPlan.py
- Backup: .backups/20261205T0745Z
- Validation: generated JetPlan release from tests/fixtures/northjet.xml embeds CourierNewPSMT; aviobook/delta/pdf_spacing/release_studio/northjet tests pass.

## 2026-12-05 — Aviobook live METAR/TAF
- Purpose: Toby asked for live weather. views.live_wx pulls current METAR/TAF from aviationweather.gov (5 min cache, 4 s timeout); Airports and Briefing > Weather show it with the observation time, OFP copy kept as fallback and shown below on Briefing.
- Files: aviobook/views.py, aviobook/__init__.py, aviobook/templates/aviobook/briefing.html, aviobook/templates/aviobook/airports.html, tests/test_aviobook_web.py
- Backup: .backups/20261205T0732Z
- Validation: tests/test_aviobook_web.py (new LiveWeather test); harness screenshots with mocked feed. Live feed itself unverifiable from the cloud container (proxy); check after deploy.

## 2026-12-05 — Aviobook plane icon opens current leg Preflight
- Purpose: Toby asked the bottom-nav plane icon to open the current leg's Preflight (on its current phase tab) rather than Flights; falls back to Flights when there is no current leg.
- Files: aviobook/templates/aviobook/shell.html
- Backup: .backups/20261205T0717Z
- Validation: tests/test_aviobook_web.py; harness check of the nav link.

## 2026-12-05 — Aviobook lighter font weights on all pages
- Purpose: Toby asked for the lighter Preflight weights everywhere: 700->600 and 800->700 across avio.css and Avio templates; b/strong/th 600.
- Files: aviobook/static/avio.css, aviobook/templates/aviobook/* (shell.html avio.css v=39)
- Backup: .backups/20261205T0710Z
- Validation: tests/test_aviobook_web.py; harness screenshots of Flights, Preflight, Fuel.

## 2026-12-05 — Aviobook Preflight lighter font weights
- Purpose: Toby said Preflight fonts were too heavy; weights lowered to match the device (box codes 600, names 500, tiles 600, rows 500, phase tabs 500, swoop text 600/700).
- Files: aviobook/static/avio.css, aviobook/templates/aviobook/_ui.html, aviobook/templates/aviobook/shell.html (avio.css v=38)
- Backup: .backups/20261205T0703Z
- Validation: local harness screenshots at 1180x820 and 820x1180.

## 2026-12-05 — Aviobook: Airports module, navlog waypoint tools, journey log, portrait tabs

- 2026-12-05 Aviobook Preflight arc: middle box shows FLIGHT TIME and GROUND DISTANCE (was FL), as on the device. File: _ui.html. Backup .backups/20261205T0703Z. Verified by screenshot.
- 2026-12-05 Aviobook Preflight closer to the device: header split into three rounded boxes (origin / flight / destination) with the arc running through them and the current phase's box outlined (preflight = origin, airborne = middle, landed = destination); larger '< FLIGHTS'; tiles fill the row with rounded corners; checklist rows taller with 10px gaps and rounded corners. Files: preflight.html, avio.css. Backup .backups/20261205T0703Z. Verified by screenshots at 1180x820 and 820x1180.
- 2026-12-05 Aviobook Preflight swoop: taller arc with wider plateau and larger labels (matches the Briefing reference proportions); airport name and gate lines bold white like the reference. Files: _ui.html (wide arc geometry), avio.css. Backup .backups/20261205T0654Z. Verified by screenshots at 1180x820 and 820x1180.
- 2026-12-05 Gates and SimBrief airline. aeroapi.get_suggestions takes the operator's ICAO: PFT looks up Frontier (FFT/F9) flights, everything else American's as before (CCI's lookup now sends its Airline field; messages name the carrier). Aviobook Preflight: tap either airport on the swoop to enter gates, Look up uses the saved AeroAPI key, Save goes through CCI's /fos/<id>/gates. SimBrief form now fills the airline ICAO from airline_icao, airline_iata (mapped) or the flight number's prefix (PFT4778 -> PFT / 4778). Files: aeroapi.py, server.py (aeroapi_suggest + CCI lookup JS), aviobook/__init__.py, views.py, preflight.html, avio.css, tests/test_aviobook_web.py. Backup .backups/20261205T0654Z. Verified: unit tests for PFT->F9 gate selection and airline parsing, local gate save, Aviobook tests 15/15. Live AeroAPI not reachable from here.
- 2026-12-05 Aviobook: standalone SimBrief load no longer opens the original Aviobook HTML. It creates/links a MobileCCI leg via the existing /generate import (pairing linkage included), stores the OFP on that leg and opens its Preflight screen; /avio/flight/<id> and /avio/ofp redirect to the leg screens; the standalone list links to those legs. Files: aviobook/__init__.py, flights.html, tests/test_aviobook_web.py. Backup .backups/20261205T0637Z. Verified: local harness load -> /avio/leg/N, Aviobook tests 13/13. Rollback: revert this commit.
- 2026-12-05 Aviobook: OFP button on a leg with no OFP opens a SimBrief generate form prefilled from the leg (origin/destination ICAO, type, tail, airline, flight, date, local dep time -> zulu, route); opens SimBrief dispatch, polls for the new plan and loads it into the leg. Files: aviobook/templates/aviobook/ofp_none.html, aviobook/views.py (simbrief_prefill), aviobook/__init__.py, avio.css. Backup .backups/20261205T0425Z. Verified locally: form prefill, dispatch URL (16:40 CST -> deph 22 depm 40), Aviobook tests 13/13. Live SimBrief round trip not testable from here.
- Aviobook: RVSD entry on Fuel and weights for ramp fuel, ZFW and payload (thousands accepted); revised values drive TXWT/FOB/TOW/LGW and become the navlog's planned baseline. Navlog keeps headers fixed and scrolls only the waypoint rows; larger FIR boundary bar; ATC page reverted to previous size. Backup .backups/20261205T0412Z.
- Aviobook: in-app numeric keypad for numeric fields (iPad has no number pad; dialog moves up while it shows); navlog fuel typed in thousands (23.3 -> 23,300); CONFIRM FL/time/fuel boxes same size; larger ATC flight plan bars. Backup .backups/20261205T0401Z.
- Aviobook: preflight swoop puts the airports above a full-width line (like Briefing); portrait fixes for the PDF bar (title no longer under the tools) and pairing rows (flight number under the route). Backup .backups/20261205T0356Z.
- Aviobook Flights: whole active pairing by duty day (DAY n · date, report/release), sticky day headers, legs not yet built shown greyed, later days dimmed, GROUND TIME between legs and OVERNIGHT bar between days; opens scrolled to the active leg's day. Backup .backups/20261205T0340Z.
- Aviobook navlog: iOS-style context menu and alert, swipe actions that slide the row (touch events so the table scroll can't swallow them), decimal keypad on numeric fields; server accepts decimal FL/fuel. Backup .backups/20261205T0335Z.
- Airports (bottom nav): flight-plan airports (DEP/DEST/ALTN with elevation, planned runway and VFR/MVFR/IFR/LIFR badge from the METAR) plus search over airportsdata. Detail shows ICAO - IATA, place, temperature/cloud/wind from the METAR, and INFO (local time with GMT offset, sunrise, sunset, curfew), WEATHER (METAR/TAF), NOTAMS (airport NOTAMs), ATC (planned runway, transition alt/level, ATIS). DOCS is greyed (no airport documents yet). New OFP loads keep per-airport weather/NOTAMs/ATIS (views.stations_from_xml); older OFPs fall back to the airport codes.
- Navlog: long press opens Divert / Edit route / Direct to / Add note / Confirm waypoint. Swipe right adds up to three check dots (fourth clears); swipe left confirms. Notes, added waypoints, direct-to (skipped fixes dimmed) and divert (row appended, remaining fixes struck) are kept on the device per plan. Validation banners: USING CONT FUEL, EST LDG FUEL BELOW MIN DIVERSION FUEL AT DEST, EST LDG FUEL BELOW FRES FUEL, INSUFFICIENT FUEL, DELAY UPON LANDING EST hh:mm; estimated landing weight turns red above MLW.
- Journey log (OFP rail, sample): navigation checks, rank IRS, altimeter check (flags >200 ft spread), compass check (deviation), two photo attachments, Clear and Final submit; kept on the device.
- Portrait: the OFP side menu becomes a thin top tab bar; the airports list stacks above the detail.
- Changed aviobook/__init__.py, views.py, templates (airports, ofp_journey new; shell, _ui, ofp_base, ofp_navlog), navlog-entry.js (v=5), avio.css (v=26); tests cover the new pages. Backup: .backups/20261205T0325Z.

## 2026-12-05 — Aviobook fuel and weights: roomier tables, MAX filled where SimBrief gives it

- Fuel/Weights rows 38px with 15px values (were 23px/12px), wider gaps. MAX column: ZFW, TOW (structural max first), LGW, and FOB (max fuel capacity) from the flight plan; the local test plan had no max weights, which is why the column looked empty. Changed aviobook/views.py, avio.css (v=24). Backup: .backups/20261205T0315Z.

## 2026-12-05 — Aviobook fuel and weights use the internal release's own labels

- When a flight has an internally generated release (JetPlan format, pinned for Aviobook), the Fuel and Weights tables label and order rows the way that release prints them: BURN, CONTNGNCY, ALTN, RESERVE, BRAKE RLS, EXTRA, TANKER, TAXI FUEL, RAMP FUEL; TXWT, SOW, PYLD, ZFW, FOB, TOW, BURN, LGW. Without a release the SimBrief labels stay. Briefing overview fuel follows the same rule. Changed aviobook/views.py (jetplan_fuel_rows, jetplan_weight_rows), aviobook/__init__.py, briefing.html. Backup: .backups/20261205T0315Z. Validation: tests/test_aviobook_web.py 13 passed; rendered in Chromium.

## 2026-12-05 — Aviobook: release lives under Briefing > Flightbox; navlog matched to device screenshots

- Release packet removed from the OFP side rail. The release documents are Flightbox attachments (four-up thumbnail cards, as in the AvioBook charts screen) with Generate/Regenerate beside the heading. Every link that went to the packet page (preflight tiles and checklist rows, W&B nav, OFP fuel buttons, bookmarks) now goes to Flightbox, opening the named document straight into the viewer; /avio/leg/<id>/packet[/<doc>] redirects there, so no page loops back through another. ofp_packet.html deleted.
- Navlog: rows back to 48px with idents the same size and weight as the values, 5px row gap, the confirm bar flush on the row's right edge, summary as one panel with four cells, waypoint column 40% wide. The PR's earlier extra spacing is removed.
- Changed aviobook/__init__.py, templates briefing/ofp_base/ofp_fuel/preflight/shell/ofp_navlog, avio.css (v=23); tests/test_aviobook_web.py needles for the redirect. Backup: .backups/20261205T0310Z. Validation: 13 passed; rendered in Chromium.

## 2026-12-05 — Aviobook header: flight info centred

- The flight info block (flight, tail, route, times) sits centred in the header; its two lines stay left-aligned with each other. Changed avio.css, shell.html (css v=22).

## 2026-12-05 — Aviobook viewer: title centred in the bar

- Document title sits centred in the viewer bar (per device photo). Changed avio.css, shell.html (css v=21).

## 2026-12-05 — Aviobook document viewer: thumbnail, inline, full screen

- Three steps: document thumbnail card, tap opens the document inline over everything below the top bar, full screen covers the top bar too and adds Export. The viewer bar shows the document title, then pen, bookmark, day/night and previous/next page with "n / N". Pen ink, bookmarks and night mode stay on the device (localStorage). Arrow keys page. Changed aviobook/static/avio.js, avio.css, templates shell.html, _ui.html (icons, export macro), ofp_packet.html, briefing.html. Backup: .backups/20261205T0300Z. Validation: tests/test_aviobook_web.py 13 passed; viewer driven in Chromium (paging, bookmark, night, pen stroke saved, full screen keeps the page and shows Export).

## 2026-12-05 — Aviobook: no PDF renders inline

- Release packet shows document cards (first-page thumbnail, title, code, Export) instead of an inline full-page viewer; tapping a card or list item opens the PDF window. The NOTAMs tab fallback is a card too. Takeoff data links (tile, phase checklists) open the TLR straight into the window. Changed ofp_packet.html, briefing.html, preflight.html, avio.js, avio.css, shell.html. Backup: .backups/20261205T0255Z. Validation: tests/test_aviobook_web.py 13 passed; rendered in Chromium.

## 2026-12-05 — Aviobook: PDF window, greyed dead links, roomier pairings and navlog

- Tapping a PDF (release packet viewer, Flightbox attachments) opens it in a large window with zoom and Enter full screen; Escape or the backdrop closes it. Changed aviobook/static/avio.js, avio.css, shell.html, briefing.html.
- Links with nothing behind them are greyed and inert: briefing tabs (weather, NOTAMs, ATC, bookmarks), OFP side rail without an OFP, preflight tiles and checklist rows (weather, takeoff data, ATC, navlog, NOTAMs). Changed aviobook/__init__.py, briefing.html, ofp_base.html, preflight.html, avio.css.
- Pairings detail rebuilt as one card per leg (route, local times, block, equipment, Build/Open) under a day header with report/release, a stats strip, and more spacing in the pairing list. Changed pairings.html, avio.css; test needle updated to the new Open button.
- Navlog: taller rows, wider gaps and padding, larger waypoint idents and summary values.
- Backups: .backups/20261205T0242Z, .backups/20261205T0250Z. Validation: tests/test_aviobook_web.py 13 passed; screens rendered in Chromium at 1180x820.

## 2026-12-05 — Aviobook header clears the iPad status-bar blur

- As a home-screen app the page runs under the iPad status bar, and its blur softened the first header line. The header now starts below it (safe-area inset plus 24px in standalone mode). Changed aviobook/static/avio.css, shell.html. Backup: .backups/20261205T0222Z/avio.css.

## 2026-12-05 — Aviobook preflight: working phase-of-flight checklist

- The PREFLIGHT / PUSH BACK / BEFORE TAKEOFF / TAKEOFF / ARRIVAL / POST FLIGHT tabs were dead links. Each now shows its own checklist and the screen opens on the phase the OOOI times put the flight in (no OUT: Preflight; OUT: Before takeoff; OFF: Takeoff; ON: Arrival; IN: Post flight).
- Preflight adds ATC - review. Push back: takeoff data, Flightbox, OUT. Before takeoff: ATC route, takeoff data, OFF. Takeoff: navlog waypoint log, destination weather, ON. Arrival: destination NOTAMs, IN. Post flight: OOOI complete, Flightbox, next flight. OOOI rows tick from the saved times; review rows tick once opened (kept on the device).
- Changed aviobook/templates/aviobook/preflight.html, aviobook/static/avio.css, shell.html. Backups: .backups/20261205T0222Z.
- Validation: tests/test_aviobook_web.py 13 passed; phases rendered in Chromium with and without OOOI times.

## 2026-12-05 — Aviobook preflight: FLIGHTS back link above the flight card

- The "‹ FLIGHTS" link was a column inside the preflight flight card. It is now a small link above the card, as in AvioBook, so the card runs full width. Changed aviobook/templates/aviobook/preflight.html, aviobook/static/avio.css, shell.html (stylesheet version). Backups: .backups/20261205T0201Z.
- The OOOI TIMES tile opened MobileCCI's FOS page. It now opens an OOOI page inside /avio (/avio/leg/<id>/oooi): one row per event with SCHED, ACTUAL and DIFF, times that save when changed, a totals line and Clear that saves through MobileCCI's /fos/<id>/completion, so the arc and flight cards pick up the actuals. New aviobook/templates/aviobook/oooi.html and aviobook/static/oooi.js; aviobook/views.py passes the saved actual times.
- Validation: tests/test_aviobook_web.py 13 passed; preflight rendered in Chromium at 1180×820, OUT and OFF saved by editing the times and shown on the arc as ATD/ATOT.

## 2026-12-05 — Aviobook screens matched to the AvioBook reference shots

- Navlog: FLIGHT LEVEL / OVERFLIGHT / FUEL ON BOARD column groups with MA, PLND, ACT/EST, TREND; plain rows with the cyan confirm bar on the right (green once logged); trends as "+ 00:03 ↑". Landing-estimate strip and an expand/collapse-all button. Long press, swipe left or the bar opens the CONFIRM waypoint popup in the reference layout (PLND FL/TIME/FUEL, ACTUAL inputs pre-filled from the plan, EST TIME AT NEXT WP, CANCEL / DONE).
- Fuel and weights: PLND / RVSD / TIME and PLND / RVSD / MAX tables, DISPATCH ADD, BALLAST and MAX PLND rows, Preflight Reference as the OFP text block.
- Briefing ATC: ATC flight plan form (ATC ID through POB) with COPY ROUTE. Flightbox: search, MARK ALL AS READ, Messages accordion, Attachments as page-one thumbnails.
- Flights: cards show ICAO - IATA with the airport name, plane icons over scheduled and actual/estimated times, block time; selected card keeps the cyan chevron edge.
- Pairings list shows the routing as BNA-CXO-AUS instead of a Python list. Thinner preflight checklist rows.
- Changed aviobook/views.py, aviobook/__init__.py, templates ofp_navlog, ofp_fuel, briefing, flights, pairings, _ui, shell, static avio.css, avio.js, navlog-entry.js, tests/test_aviobook_web.py. Backups: .backups/20261205T0200Z.
- Validation: tests/test_aviobook_web.py 13 passed; every screen rendered in Chromium at 1180×820 against a local database.

## 2026-12-05 — Aviobook test follows the live navlog headings

- tests/test_aviobook_web.py looked for the old static navlog's "FOB" column; the live navlog (999403a) labels it "Fuel on board". Test-only change. Backup: .backups/20261204T235106Z/test_aviobook_web.main.py.
- Validation: tests/test_aviobook_web.py 13 passed.

## 2026-12-04 — Aviobook: keep the old OFP page inside /avio

- Removed the "Full OFP" link from the OFP side menu: it opened the old rendered Avio OFP page, which the new Fuel and Weights, Navlog and Release Packet screens replace.
- The old OFP page (still used for SimBrief OFPs loaded from the Flights screen) had a back chevron pointing at "/", which on this server is MobileCCI. It now points at /avio/.
- Changed aviobook/__init__.py, aviobook/templates/aviobook/ofp_base.html, tests/test_aviobook_web.py. Backups: .backups/20261204T234750Z.
- Validation: tests/test_aviobook_web.py 13 passed.

## 2026-12-04 — Aviobook screens at /avio

- New Aviobook front end on MobileCCI's legs, releases, signing, messages and pairings: Flights list, Preflight (schedule arc, checklist rows for Fit for Duty, sign in, OFP load, weather, NOTAMs, release generation and OFP acceptance), OFP (fuel and weights, navlog, release packet with in-app PDF viewer), Briefing (overview, flightbox, weather, NOTAMs, ATC, bookmarks) and Pairings (build legs from a sequence). Every action calls MobileCCI's existing endpoints; releases stay pinned to JetPlan + TLR.
- New aviobook/views.py, aviobook/static/avio.css and avio.js, and templates _ui, shell, flights, preflight, ofp_*, briefing and pairings. Changed aviobook/__init__.py, models.py (avio_flights.ofp JSON column; the table is new on this branch and not yet in production, so no migration), server.py (registration passes the pairing helpers) and tests/test_aviobook_web.py.
- Backups: .backups/20261204T233115Z.
- Validation: tests/test_aviobook_web.py 13 passed. Full suite shows the same 44 failures and 7 collection errors with and without this change. Screens were rendered in Chromium against a local database with the sample JetPlan RLS and TLR PDFs, and FFD signing, OFP acceptance and sign in were exercised through the UI. Not deployed: the branch is unmerged and Railway changes wait for the owner's go-ahead.

## 2026-12-02 — One release control; stale release opens the regenerate page

- Generate Release and Regenerate Release & TPS are one control. An unforced request returns the cached release, so once one existed the Generate button did nothing while sitting beside the button that did — two controls for one decision. A single button now takes its label and its force flag from whether a release is on file ("Generate Release" / "Regenerate Release & TPS"), set on page load from the same metadata that paints the generated-at line.
- A release built from a superseded OFP now says so on Overview and opens the Release view, where the paste-perf and regenerate controls are, rather than leaving a document that reads as current. It only prompts: nothing is regenerated or discarded, which is the point of retaining releases rather than deleting them on sight. It fires at most once per page load and does nothing when SimBrief is unreachable.
- /simbrief-api/generated-at now returns the OFP's flight number, origin and destination alongside its timestamp, and the staleness prompt requires them to match this leg. A SimBrief account holds one OFP — whichever flight was dispatched last — so a timestamp-only comparison would have read the NEXT flight's plan as a replan of this one and sent the pilot to the regenerate page for every earlier leg. Same identity leak _ofp_is_this_leg() closes on the generation path.
- Changed server.py only. Backup: .backups/20261202T152725336784Z-release-retention/server.py.pre-buttons. No schema or data migration, no change to release generation, retention or invalidation.
- Validation: 18 resolver/multi-paste/packet-link checks and the CSRF client check pass locally and in the isolated production bundle; rendered template JavaScript passes; full scripts/check_all.py shows the same eleven pre-existing failures as the unmodified tree and no new ones. The freshness probe was exercised with the SimBrief fetch mocked and returns the identity fields. The merged control was verified in the rendered template: one generate button, no regenerate button, label switching present. The staleness prompt itself is NOT verified against live SimBrief state — it depends on a real replan of a leg whose release is on file, which no local test can produce.
- Stage /private/tmp/cci-onebtn-*, cci-onebtn-2026.12.02.1, over the verified cci-calendar-2026.11.30.1 baseline with task-only patches; the unfinished layover/rest editor is excluded by reverse-applying its three server.py hunks, verified by symbol.

Deployment verified: `4c7d2087-146d-4470-b412-6bb10c0f9288` Railway SUCCESS; public /health returned status ok and exact `cci-onebtn-2026.12.02.1`. Reload the app to pick up the client change. Rollback `7685a675-44ba-4a35-941c-a8a58d868a8e` restores cci-retention-2026.12.02.1 and keeps the release-retention work; `a5075042-b4c5-4aab-8407-c1b97a511753` returns to the pre-session baseline. Record backup: .backups/20261202T152725336784Z-release-retention.

## 2026-12-02 — Keep generated releases, TORA list, multi-result pastes, session-token refresh

- Generated releases no longer vanish on revisit. Rebuilding a leg onto an existing row dropped its cached release unconditionally, and opening any flight re-runs leg generation — so leaving a flight and coming back, or opening it on another device, threw away a release the pilot had already generated. Invalidation is now scoped to a change of flight IDENTITY (flight number, origin, destination, date), which is what the release is built from and what _ofp_is_this_leg() matches an OFP against; refreshed estimates, gates, turn times and signatures no longer discard it. Deliberate invalidations are unchanged: authorising a delay, Delete Flight and Clear Archive still remove the cached release. Releases already lost cannot be recovered.
- Release retention is 30 days as a FLOOR, not a read-time expiry: nothing filters what a lookup returns, so a release inside the window cannot disappear. A separate prune clears rows genuinely past the window, scoped to the signed-in pilot, and runs only on the generation path — never on a read, which is the class of bug above. It swallows its own errors so housekeeping cannot fail a generation.
- Declared TORA per intersection is listed under the runway picker and populated on load, so it is readable before leaving for SimBrief's takeoff performance calculator. No displacement is offered: CCI's full-length figure and SimBrief's differ by about 20 ft at KMIA 08R, and a displacement computed from the wrong one returns a TORA outside the 15 ft match tolerance, breaking the paste it would be setting up.
- Up to five calculator results may be pasted together, separated by their own TAKEOFF PERFORMANCE headers. Each is resolved and applied to its own row with its own thrust pass, since flex, N1/EPR and the SFP bump test all depend on that result's own OAT, QNH and assumed temperature. Each pasted intersection now claims its own TPS row; previously only the most restrictive intersection had one, so a second would have failed the release. Two results aimed at the same row are refused, as are more than five, a mismatched airport, and results at different thrust ratings — a TPS carries one rating, and without that guard the last paste silently re-rated the whole sheet.
- A full-length runway with no solution at the sheet's rating now shows its own pasted intersection's figures instead of only RQST NEW TPS, declared in AIRPORT NOTES as "RWY nn SHOWS nnX INTXN DATA". The substitution is only ever intersection to full length, never the reverse: those figures were computed on less runway and are conservative on more. A runway with no pasted intersection to borrow from still reads RQST NEW TPS, which remains correct — the rating equivalence search (equivalent N1 at a lower assumed temperature, or no assumed temperature) is unchanged, and at KMIA 22K tops out at 93.1 N1 where 08R needs 93.3 and 26R needs 94.1.
- "Your session changed or expired" is fixed. static/csrf.js captured the page token once at load, so when the session cookie lapsed and the remember-me cookie re-authenticated with a new token, every mutation from the open page failed until the pilot reloaded by hand. A stale-token 403 now fetches the live token from a new GET /csrf-token and retries once; a genuine authorization 403 is passed straight through and there is no retry loop. The endpoint is readable same-origin only — no CORS headers are set anywhere in this app.
- Generating a release now returns to Overview with a toast rather than waiting for a tap on Continue to Flight. The read-only path that runs after signing is excluded so it cannot move the view unexpectedly.
- Fixed a regression introduced with multi-result pastes: the packet-link check compared the whole list of pasted scenarios against a single row's scenario, so any paste was refused with "The overridden TPS could not be linked to this release's packet." It now requires every pasted result to be traceable to a row, which is stricter than the original single-match form.
- Changed server.py, write_tps_section.py, dispatch_tps_override.py, security.py, static/csrf.js, scripts/check_all.py and scripts/check_deploy_bundle.py. New tests/test_intersection_resolve.py, tests/takeoff_scenario_preview.cjs and the extended tests/csrf_client.cjs. Backups: .backups/20261202T014504985467Z-intersection-resolve, .backups/20261202T023244073690Z-override-link, .backups/20261202T152725336784Z-release-retention. No schema or data migration.
- scripts/check_deploy_bundle.py now refuses a bundle missing requirements.txt, Procfile or railway.json. It boot-checks against the local venv, where every dependency is installed, so it could not otherwise catch a bundle that would build an image without them — which took production down earlier (recorded below).
- Validation: 18 resolver/multi-paste/packet-link checks, the preview renderer check and the extended CSRF client check pass locally and in the isolated production bundle; rendered template JavaScript passes. Full scripts/check_all.py shows the same eleven pre-existing failures as the unmodified tree and no new ones. The release-retention behaviour was exercised directly against a temporary database: a revisit that changes only estimates, gate and FFD keeps the release; a changed city pair drops it; 29 days old survives the prune and 31 days does not. Signed-in production UI remains unexercised — no release was generated or TPS rendered against production.
- Stage /private/tmp/cci-release-retention-*, cci-retention-2026.12.02.1, built over the verified cci-calendar-2026.11.30.1 baseline with task-only patches. The unfinished layover/rest editor in the working tree is excluded: its three server.py hunks were reverse-applied out of the staged file (verified by symbol: propose_layover_edit, openLayoverEditor, trip-layover-editor and extend_layover are all absent), and the bundle's pairing_edit.py is the verified baseline copy. The release label was shortened from cci-release-retention-2026.12.02.1 because _resolve_app_version only accepts labels up to 32 characters and silently reported "dev" instead; caught by the bundle boot check before upload.

Deployment verified: `7685a675-44ba-4a35-941c-a8a58d868a8e` Railway SUCCESS; public /health returned status ok and exact `cci-retention-2026.12.02.1`. Preceded this session by `151be06e-ae65-4aa3-a6a1-588e58e9369d` (cci-tora-multi-2026.12.01.1) and `1436c668-78e7-44c5-9614-1e60036b9f28` (cci-override-link-2026.12.01.1), both SUCCESS and both verified against public /health at the time. Rollback `a5075042-b4c5-4aab-8407-c1b97a511753` restores cci-calendar-2026.11.30.1 and removes every change above; restoring source from the backup directories is the finer-grained alternative. Reload the app to pick up the client changes, and regenerate saved releases and TPS output for the intersection and multi-paste behaviour. Record backup: .backups/20261202T152725336784Z-release-retention.

## 2026-12-01 — Resolve shared-taxiway intersections and rebuild the scenario preview

- One intersection reached by several taxiways now resolves instead of reading as ambiguous. KMIA 08R has L2 and M2 entering the same point at the same 9,189.6 ft TORA, grouped as 08RX because they are interchangeable. calculator_intersection counted the (group, taxiway) pairs rather than the distinct groups, so a correct paste for that intersection looked like two candidates. Two different groups sharing a TORA (L3 in 08RY, M3 in 08RZ) still raise, and a taxiway in no group (JJ) is still refused.
- The pasted departure point is resolved whether or not a taxiway is picked. SimBrief writes the displacement into the RWY field, as "RWY 08R/-1316", which was parsed into runway_shift and then ignored because resolution only ran when the Intersection selector was set. The preview and the packet now use the same resolver, so a bad paste is refused at paste time rather than at generation.
- Consequence of both: the plan's full-length runway row is preserved. A resolved intersection scenario lands on the 08RX row and runway 08R keeps the planned 175.3T/V1 140; previously the scenario replaced the full-length row with intersection numbers while the real intersection row kept stale planned data. On production, where the binding is absent entirely, every pasted intersection silently took the full-length row.
- Scenario preview rebuilt. The departure point gets a header naming the resolved identifier, every taxiway reaching it, and the length used against the full runway with a proportional bar; remaining fields are grouped Weights/Speeds/Configuration/Conditions with a computed weight margin, and absent optional fields (VREF40, stop margin) are omitted rather than shown blank. The card states which TPS row the result applies to and that the full-length row keeps the plan — previously unstated, which is why a wrong match was invisible. Selector placeholders read "Detect from result". No change to the printed TPS sheet.
- /fos/<id>/takeoff-preview additionally returns full_lengths (TORA per runway) so the preview can show the intersection length against the whole runway without client-side arithmetic.
- Changed write_tps_section.py, server.py, dispatch_tps_override.py and scripts/check_all.py. New tests/test_intersection_resolve.py and tests/takeoff_scenario_preview.cjs have no prior version. Backups: .backups/20261202T014504985467Z-intersection-resolve (write_tps_section.py, server.py, dispatch_tps_override.py, CHANGELOG.md, DEPLOYMENT.md, .claude/launch.json). No schema or data migration. runway_index.dat is unchanged from the committed revision; production already carries the 12 KMIA 08R entries.
- Validation: 9 new resolver checks and 1 new renderer check pass locally and in the isolated production bundle; rendered template JavaScript passes. Full scripts/check_all.py run shows the same 11 pre-existing failures as the unmodified tree (10 Python suites needing untracked NACCloseout.operational_clock, plus pdf_pinch.cjs), with no new failures. Reproduced the original defect from the reported KMIA 08R paste before fixing and confirmed the corrected resolution for the bare shift and for L2 and M2 explicitly. Row-level behaviour asserted directly: full-length row retains planned MTOW and V-speeds. Signed-in production UI and on-device layout are unverified; no release was regenerated during validation.
- Stage /private/tmp/cci-intersection-sstTmChE, cci-intersection-2026.12.01.1, built over the verified cci-calendar-2026.11.30.1 baseline with task-only patches. The unfinished layover/rest editor present in the working tree is excluded: its four server.py hunks were reverse-applied out of the staged file, leaving exactly the ten in-scope hunks, and the bundle's pairing_edit.py is the verified baseline copy without extend_layover. Regenerate saved releases and TPS output to pick up the corrected intersection rows.
- Incident during this deployment: the first upload (11bc725a-57f8-44a8-b343-2b01898e24b9) CRASHED and production returned 502 for roughly four minutes. The bundle omitted requirements.txt, Procfile and railway.json because the previous stage directory was read as a complete deployable bundle; `railway up` uploads the bundle as the entire build context rather than overlaying the running image, so Railway built an image with no dependencies and gunicorn died on `import airportsdata`. check_deploy_bundle.py did not catch it: it boot-checks against the local venv, where every dependency is already installed. Recovered by copying the three build files into the bundle and redeploying as dcb97f75-6fb1-43ab-9504-faadcca73e78; all three predate the verified baseline (2026-10-25, 2026-08-17, 2026-10-19), so no build configuration changed. No data was written or lost during the outage; the database was untouched.
- scripts/check_deploy_bundle.py now refuses a bundle missing requirements.txt, Procfile or railway.json when the working tree has them, and notes when a bundled copy differs. Verified both ways: removing requirements.txt from the validated bundle raises, and the shipped bundle still passes.

Deployment verified: `dcb97f75-6fb1-43ab-9504-faadcca73e78` SUCCESS after the failed first attempt recorded above; public /health returned status ok and exact `cci-intersection-2026.12.01.1`. Nine new resolver checks and one new renderer check passed locally and in the isolated production bundle; rendered template JavaScript passed; full check_all.py showed the same eleven pre-existing failures as the unmodified tree and no new ones. Signed-in production UI was NOT exercised — the live app requires sign-in and no release was regenerated or TPS rendered on production, so the corrected intersection rows and the rebuilt preview card are unverified against a real signed-in session. Rollback `a5075042-b4c5-4aab-8407-c1b97a511753` (restores cci-calendar-2026.11.30.1 and removes this change) or restore source from .backups/20261202T014504985467Z-intersection-resolve. Record backup: .backups/20261202T014504985467Z-intersection-resolve.

Deployment verified: `a5075042-b4c5-4aab-8407-c1b97a511753` SUCCESS; public /health returned status ok and exact `cci-calendar-2026.11.30.1`. Four new regression checks passed locally and in the isolated production bundle; two existing rollover regressions and staged startup/version passed. Local preview restarted with the correction. Stage `/private/tmp/cci-calendar-release-xn9xv6g4` contains only the parser change, new tests, docs and version over the verified production baseline; unfinished rest-editor changes are excluded. No production pairing data was changed. Imported D/A text is preserved. Signed-in production UI not exercised. Rollback `97527b5f-c48e-413f-aec5-0cb299c12068`. Record backup: .backups/20261201T032614214630Z-calendar-verified.

## 2026-11-30 — Correct overnight release calendar label

- Follow station-local chronology between connected legs rather than counting an imported overnight marker and the same midnight again. Sequence 193484's MSP–TUS arrival and 01:21 release are on calendar day 2. First-leg day markers continue to preserve rest-day gaps. No pairing records, actual OOOI, rest durations or Overview UI changed.
- Changed pbs_parser.py, CHANGELOG.md and DEPLOYMENT.md; new tests/test_calendar_release.py has no prior version. Backups: .backups/20261201T032419645389Z-calendar-release. No schema migration. Restore pbs_parser.py from that backup or redeploy 97527b5f-c48e-413f-aec5-0cb299c12068 to roll back.
- Validation and deployment pending. The separate rest-duration editor remains local and is excluded from this release.

Deployment verified: `97527b5f-c48e-413f-aec5-0cb299c12068` Railway SUCCESS. Public health returned status ok and exact version `cci-pairing-n1-2026.11.30.1`. Final bundle startup and 53 focused staged checks passed; local editor review/apply retained recorded-flight count and regression tests retained exact OOOI. No signed-in production edits or release regeneration were performed. Reload the app for the editor; regenerate saved releases/TPS for the N1 correction. Existing MD-11 provisional-source limitation remains. Rollback: `7bf18e1b-43b2-42d1-96d8-f234fafaa79e`. Record backup: .backups/20261130T214939892625Z-pairing-n1-deployed/.

## 2026-11-30 — Pairing editor review and calculated A32F/MD-11 N1

- Pairing workspace adds Edit upcoming flight and Replan remaining pairing actions, recorded-flight count/locks and a responsive editor sheet. Timetable or station-local manual times lead to a revised-itinerary review, legality acknowledgement when needed, and explicit Apply. Changes invalidate the displayed preview; per-preview identity and pairing revision reject older proposals. Single-leg replacement still truncates subsequent planned flying, disclosed in the review; use Replan remaining pairing for a full replacement remainder. Upcoming-flight preparation skips locked flying. Missing home-base clocks no longer display undefined.
- Server guards preserve every recorded prefix, including partial OOOI, old records using the flight-number column, and conservative matching for ambiguous historical flights. Recheck at apply, guard both recovery-accept paths, lock trip date after recorded flying, and preserve kept-leg metadata/FFD day anchor through rebuild. No Leg history or actual OOOI is deleted or rewritten by pairing edits. Actual corrections remain in HI117.
- Performance paste now computes A32F/MD-11 thrust from pasted OAT, pressure altitude, selected temperature, bleed/APU, anti-ice and rating inputs through the existing thrust tables. Exact engine designation can be recovered from OFP XML or recognised pasted aircraft description. No pasted N1 is required or added to the parser. Provisional settings keep their star; unsupported combinations remain XXX. The existing MD-11 CF6 grid is provisional, not newly validated performance data. Regenerate saved TPS/releases to update stored output.
- Changed server.py, pairing_edit.py, dispatch_tps_override.py (provisional-format flag), write_tps_section.py, static/overview.css, tests/test_dispatch_tps_override.py, tests/pairing_edit_client.cjs, README.md, CHANGELOG.md and DEPLOYMENT.md. New tests/test_pairing_logged_edits.py has no prior version. Initial backups .backups/20261130T213519691309Z-pairing-n1/; subsequent timestamped editor-controls, pairing-validation, a32f-md11-n1, calculated-n1-only, n1-engine-resolution, legacy-log-identity and retained-leg-metadata directories preserve refinements. Docs .backups/20261130T214821579698Z-pairing-n1-docs/. No schema or data migration; no production flight mutations during verification. Overview layout remains unchanged.
- Validation: 63 local focused Python checks across separately isolated suites; 53 staged checks passed (6 log-preservation, 1 edit flow, 12 rebuild, 31 recovery, 1 trip-calendar, 2 A32F/MD-11 thrust paths). Real-table regressions cover A319/A320/A321/MD-11 without N1 in the paste; supported nonprovisional packet N1 checked. Existing provisional star handling in packet conversion is unchanged. Editor failure/success client checks and rendered JavaScript syntax passed. Local browser reviewed a 3-day sample, locked 2 recorded flights, opened manual editor, previewed and applied the final unrecorded leg, and showed both recordings retained. Physical-device layout, production edits and production regeneration are unverified.
- Stage /private/tmp/cci-pairing-n1-44u_r8wl, cci-pairing-n1-2026.11.30.1, based on verified cci-screen-style package with task-only patches. Production's earlier dispatcher signature lacks a locally pending intersection argument, so the provisional flag was added to its existing signature rather than deploy unrelated intersection changes. Pending local intersection/picker changes and timetable edits remain excluded. Staged startup/version passed. Deployment pending; rollback 7bf18e1b-43b2-42d1-96d8-f234fafaa79e or restore source backups.

Deployment verified: `7bf18e1b-43b2-42d1-96d8-f234fafaa79e` Railway SUCCESS. Public health reported status ok and `cci-screen-style-2026.11.30.1`; live overview.css matches the reviewed staged bytes. Source changes are confined to appended non-Overview CSS. Browser computed appearance of 207 flight Overview elements matched its pre-change baseline; Home/Overview launcher selectors are excluded. Local/staged checks passed as recorded below. Signed-in production layouts and physical-device breakpoints remain unverified. Rollback: `3c0e8090-49cd-4b9f-b8a1-4973d8bdd622`. Record backup: .backups/20261130T213126248940Z-screen-style-deployed/.

## 2026-11-30 — Reference controls and cards outside Overview

- Applied scoped CrewLogSync-reference styling to non-Overview screens: larger grouped cards, consistent row spacing/type, filled rounded fields, pill action buttons, and segmented Schedule/library tabs. Covers Settings, Schedule/Library/Layers/Network, Messages, Docs, More, fleet/station/recovery/release screens and rounded PDF toolbar controls. Existing HI117 design, blue release action and bottom FFD notices retain their specific styles. Theme uses existing semantic Light/Dark/Auto colours. No new subline explanations.
- Overview and the Home/Overview launcher are excluded. Existing stylesheet bytes are preserved as a prefix; all additions target non-Overview views. Browser comparison of 207 Overview elements in the same visible state found no computed appearance changes. No server logic, schema, data or navigation changes.
- Files: static/overview.css, README.md, CHANGELOG.md and DEPLOYMENT.md. Source/docs backup .backups/20261130T212811285515Z-nonoverview-ui/; refinement .backups/20261130T212905947819Z-overview-exclusion/; record backup .backups/20261130T213005668851Z-screen-style-docs/. Restore the prior CSS or redeploy 3c0e8090-49cd-4b9f-b8a1-4973d8bdd622 to roll back. No new project files.
- Validation: 11 focused Python checks, live FFD, pairing search and network client checks passed. Browser reviewed Settings, Schedule/library empty-state layouts, and dark semantic colours; original Light preference restored. Populated production trips, all responsive breakpoints and physical devices remain unverified. No production flight data was written.
- New scoped stage /private/tmp/cci-screen-style-1tbefpk4, cci-screen-style-2026.11.30.1, based on verified production package with only stylesheet and version changed. Final staged startup and deployment pending.

Final deployment verified: `3c0e8090-49cd-4b9f-b8a1-4973d8bdd622` Railway SUCCESS. Public health returned status ok and `cci-bottom-ffd-2026.11.30.1`. Isolated startup/version and eleven focused tests passed; rendered template syntax and live FFD client checks passed. Local browser confirmed the compact blue action and fixed bottom notice above navigation. Physical-device safe areas and signed-in production PDF opening remain unverified. No production flight data written. Record backup: .backups/20261130T212608350427Z-bottom-ffd-deployed/.

## 2026-11-30 — Compact blue release action; bottom FFD notices

- User refined the prior bar design: Generate / Regenerate Release is now 48px and blue. Red unsigned-FFD notices are fixed above bottom navigation in both All Commands and PDF screens. Reserved content padding keeps final rows/pages reachable. Existing signed-state visibility and download enforcement remain unchanged. Saved Release overview row remains removed.
- Changed server.py (stylesheet v17), static/overview.css, README.md, CHANGELOG.md and DEPLOYMENT.md. Backup .backups/20261130T212343876179Z-bottom-ffd/ and .backups/20261130T212453436663Z-bottom-ffd-docs/. No schema or production data changes.
- Validation: live FFD client checks passed. Browser measured blue button at 48px, red notice fixed with 16px separation above navigation, and PDF notice sharing fixed positioning. Rendered template syntax and isolated startup/focused checks recorded with final deployment. Actual PDF opening and physical-device safe areas remain unverified; prior PDF test mock limitation remains recorded above.
- Stage /private/tmp/cci-bottom-ffd-lmy4oosu, cci-bottom-ffd-2026.11.30.1, task-only patch on the prior scoped bundle. Deployment pending. Rollback to pre-bars production 45388109-a219-47be-a7cb-4497df8e2a2c or restore source backups.

## 2026-11-30 — Release action and FFD bars

- Removed the Saved Release row from Overview Preflight Docs. Saved Docs and All Commands remain; Open Saved Release remains in All Commands. Generate / Regenerate Release now uses a 64px green pill bar. Unsigned FFD notices in All Commands and the PDF viewer use matching red rounded bars and concise wording. Visibility and existing FFD/download enforcement are unchanged.
- Changed server.py, static/overview.css (cache version 16), README.md, CHANGELOG.md and DEPLOYMENT.md. Backups .backups/20261130T212140206797Z-release-bars/ and .backups/20261130T212254947467Z-release-bars-docs/. No schema or data migration.
- Validation: 11 focused Python checks, rendered template JavaScript syntax, and live FFD client checks passed. Browser confirmed removed overview row and green/red 64px rounded bars; PDF banner computed radius matches. Full PDF pinch script reports container.getBoundingClientRect missing in its render mock; reproduced against the unchanged pre-task server, so it is a pre-existing test-harness limitation. Actual PDF opening in the sample preview was not exercised. No production flight data written.
- Stage /private/tmp/cci-release-bars-gnofdg0y, cci-release-bars-2026.11.30.1, based on verified native-HI117 production package with task-only server patch and CSS. Final staged checks/deployment pending. Rollback deployment 45388109-a219-47be-a7cb-4497df8e2a2c or restore source backups.

Deployment verified: `45388109-a219-47be-a7cb-4497df8e2a2c` reached Railway SUCCESS. Public `/health` returned status ok and exact version `cci-hi117-native-2026.11.30.1`. Final isolated startup/version and 19 focused tests passed. Local browser verified the native page, appearance inheritance and aligned Limits & duty disclosure. Signed-in production visuals and physical-device scrolling were not exercised. No production flight data was written by these verification checks. Rollback: `46a05d9a-62fb-4749-8a2f-137d16aff0a5`. Final record backup: .backups/20261130T212028851589Z-hi117-native-deployed/.

## 2026-11-30 — Align the HI117 limits row

- Replaced the oversized, detached duty disclosure with a rounded “Limits & duty” row aligned to the monthly cards, smaller spacing and a chevron. Loading HI117 directly now initializes existing FAR117 metrics and correction controls as well as the monthly list.
- Changed server.py, static/flight_log.css, CHANGELOG.md and DEPLOYMENT.md. Backups .backups/20261130T211820745479Z-hi117-duty-row/ and .backups/20261130T211904664925Z-hi117-duty-record/. No schema changes. Browser verified native page, light appearance, revised label and working expanded metrics/OOOI controls. Nineteen focused tests and JavaScript syntax passed; final-stage checks/deployment pending. Physical-device layout remains unverified. Stage /private/tmp/cci-hi117-native-q38n1cs8, cci-hi117-native-2026.11.30.1. Rollback to deployment 46a05d9a-62fb-4749-8a2f-137d16aff0a5 for the prior iframe implementation, or restore source backups.

## 2026-11-30 — Keep the HI117 look; remove the embedded window

- Preserved the approved monthly-card/flight-list design and moved its markup into the normal HI117 screen. Removed the iframe, fixed viewport height and standalone HTML route/template. HI117 uses the page scroll and inherits MobileCCI Light/Dark/Auto colours. Scoped all flight-log CSS and event handling to #hi117-log; no app-wide restyling was introduced by this correction. LogTen remains absent. No schema/data migration.
- Changed server.py, flight_log.py, static/flight_log.js, static/flight_log.css, tests/test_flight_log.py, README.md, CHANGELOG.md and DEPLOYMENT.md; deleted templates/flight_log.html. Prior versions including deleted template: .backups/20261130T211613208908Z-native-hi117/; documentation: .backups/20261130T211757293005Z-hi117-native-docs/. Restore those files to roll back locally.
- Validation: 19 focused tests passed; regression asserts native markup with no HI117 iframe and no standalone logbook page. JavaScript syntax passed. Browser inspection verified one page, zero HI117 iframes, visible page overflow, light-mode background through existing Appearance controls; Auto restored. Physical-device scrolling remains unverified.
- New isolated bundle: /private/tmp/cci-hi117-native-q38n1cs8; version cci-hi117-native-2026.11.30.1. Based on the prior task bundle with only this correction overlaid; unrelated working changes and timetable remain excluded. Final staged checks and production verification pending.

## 2026-11-29 — Final HI117 reference layout; no LogTen

- User clarified that CrewLogSync is a graphical reference for MobileCCI, requested the HI117 scorecard itself use that page layout, and excluded LogTen. Replaced the extra popup launcher with the direct HI117 flight list: black background, segmented Home/Flights, month heading, rounded totals/flight cards and validation indicators. Actual/scheduled/greater-of counts show incomplete data only. OOOI detail sheets retain station-local alongside GMT, PF/PM, crew, aircraft, gates and notes. FAR 117 limits, legacy OOOI corrections and duty information remain expandable below. No separate companion navigation, LogTen controls, export routes, mappings or export-status fields remain in this implementation. Earlier rollout notes below are superseded. No production flight edits or database migrations were performed.
- Reduced explanatory sublines in Home, Settings, HI117 and release confirmation; shortened flight-log help while keeping warnings, UTC labels, limits and dynamic operational status. Files: server.py; new flight_log.py, templates/flight_log.html, static/flight_log.js, static/flight_log.css, tests/test_flight_log.py; README.md, CHANGELOG.md, DEPLOYMENT.md. Initial files have no previous project version; removed draft companion files remain locally recoverable. Source backup .backups/20261129T231732845306Z-companion/; revisions .backups/20261129T232604705687Z-remove-logten/, .backups/20261129T232734593317Z-hi117-direct-layout/, .backups/20261129T232804898494Z-concise-ui/ and latest timestamped row-polish backups; docs .backups/20261129T232901004428Z-hi117-final-docs/. Restore server and remove new files to roll back locally.
- Validation: 19 focused tests passed after removal of LogTen, including endpoint absence and account isolation. JavaScript syntax passed. Browser inspection showed the direct HI117 monthly view; detail inspection verified missing airborne/taxi values remain blank. Final staged tests/startup and deployment verification pending. Physical-device layout remains unverified; visual reference adaptation is not a pixel-for-pixel claim.
- Final stage /private/tmp/cci-hi117-reference-wn5sd9ws, version cci-hi117-ui-2026.11.29.3. Task-only server patch applied to the verified production baseline package, preserving its timetable and excluding unrelated working changes. General preflight's working-timetable comparison was intentionally not applied because this task does not change the timetable; isolated startup is checked separately. Rollback to pre-task production fc874470-f776-4eac-bd3c-f7f4319a029b.

## 2026-11-29 — HI117 flight log popup

- CrewLogSync's six supplied screenshots are UI references for MobileCCI, not a request for a separate app. Added an HI117 popup with structured account-owned flight retrieval, monthly actual/scheduled/per-leg greater-of block totals and known-count labels, editable OOOI through the existing correction endpoint, station-local dates beside GMT, PF/PM, crew, aircraft/type mappings, gates and LogTen preparation. No PDF import is required. Missing actual/airborne/taxi times stay unknown.
- Files: server.py; new flight_log.py, templates/flight_log.html, static/flight_log.css, static/flight_log.js, tests/test_flight_log.py; README.md, CHANGELOG.md, DEPLOYMENT.md. The temporary separate companion screen was removed before deployment. Original source/docs backup: .backups/20261129T231732845306Z-companion/; removed draft files and revised server: .backups/20261129T232325369425Z-hi117-scope/; record backup: .backups/20261129T232413221546Z-hi117-record/. New files have no prior project version. No schema change or migration.
- Validation: 19 focused Python tests passed, including existing OOOI/HI117 regressions, missing actuals, overnight block/air/taxi calculations, per-leg greater-of and account isolation. JavaScript syntax passed. Browser observation verified the popup inside HI117 and blank air/taxi with export disabled for missing OFF/ON. Physical-device layout and installed LogTen acceptance remain unverified.
- LogTen mechanism verified against https://github.com/Coradine/logten-api, v2.0.2: percent-encoded addEntities URL and persistent UUID flight_key for updates; autofill disabled. Saved status means prepared/unconfirmed, never confirmed imported. Export requires complete valid OOOI, crew, role, stations and aircraft. Locked LogTen flights cannot be updated. Aircraft mappings/name preferences remain browser-local; flight details are account-persisted in existing leg JSON. Gate values are editable; optional automatic gate/fuel remarks and crew-history notes are not implemented.
- Stage: /private/tmp/cci-hi117-flight-log-js6i1465, based on the currently live cci-standalone-tps-2026.11.28.1 bundle, preserving its timetable and excluding unrelated pending picker edits. The general bundle preflight rejected the older timetable versus the working workbook; we intentionally retain the production-baseline workbook rather than deploy an unrelated timetable change. Isolated final-stage checks and deployment pending. Rollback: fc874470-f776-4eac-bd3c-f7f4319a029b, or restore backed-up server and remove new files.

## 2026-11-28 — Select the departure intersection before pasting

- The takeoff editor filters taxiways by selected runway, shows the expected TORA, and validates the pasted calculator result against the choice. The same selection is used for preview and release generation. Browser drafts retain the runway, taxiway and pasted text.
- Updated `server.py`, `write_tps_section.py`, `tests/test_dispatch_tps_override.py`, `README.md`, `DEPLOYMENT.md` and `CHANGELOG.md`. Restore prior copies from `.backups/20261128T082544Z-tps-departure-picker/` to roll back. No schema change.
- Ten TPS and release checks and dispatch prefill passed in the isolated bundle. Rendered JavaScript syntax and selector, paste, reload and clear behavior passed locally. Staged `cci-tps-departure-picker-2026.11.28.1` at `/tmp/cci-tps-picker-upload.JGKj9b`. Railway could not resolve `backboard.railway.com`, so the upload stopped before transfer. Production health remains unverified.

## 2026-11-28 — Label pasted intersection takeoff solutions

- A pasted SDF 17L result from taxiway D prints as 17LX. Airport Notes identify D and the DECS takeoff configuration carries the exact taxiway and TORA. The calculator result replaces the intersection row and preserves the independently generated full-length runway solution.
- Updated `dispatch_tps_override.py`, `write_tps_section.py`, `takeoff_payload.py`, `tests/test_dispatch_tps_override.py`, `README.md`, `CHANGELOG.md`, and `DEPLOYMENT.md`. Restore prior copies from `.backups/20261128T082046Z-tps-intersection-override/` to roll back. Regenerate saved releases to update their TPS. No schema change.
- Nine calculator and release checks passed locally and in staging, including the SDF MD-11 example with explicit taxiway and indexed TORA. Staged `cci-tps-intersection-2026.11.28.1` at `/tmp/cci-intersection-upload.LBuDbr`. Railway upload stopped before transfer because `backboard.railway.com` did not resolve. Live health was unverified.

## 2026-11-28 — Stage standalone flight and takeoff editor deployment

- Prepared `cci-standalone-tps-2026.11.28.1` at `/tmp/cci-standalone-upload.2FzZGU` for Railway production `mobilefos`. The isolated bundle overlays the standalone workflow and current MD-11 release dependencies onto the prior package. Eight staged Python checks and dispatch prefill passed.
- Railway uploads stopped before transfer because `backboard.railway.com` could not resolve in the agent environment. No new deployment ID was returned and live health could not be verified.
- Recorded production deployment as the default for completed runtime changes in `AGENTS.md`. Updated `AGENTS.md`, `DEPLOYMENT.md` and `CHANGELOG.md`. Restore prior copies from `.backups/20261128T075503Z-standalone-deploy/` to roll back the documentation. The stage is new.

## 2026-11-28 — Create standalone flights and retain takeoff drafts

- Added **Create flight** on Home. Standalone flights can open in Overview or go directly to dispatch with the saved date, route, aircraft, and flight details. A matching SimBrief dispatch handoff keeps the same standalone record.
- Added a takeoff editor with indexed departure intersections and TORA, a paste action, a parsed result preview, and a per-flight browser draft. Release generation continues to use one SimBrief result and the existing runway override. The full OFP still uses SimBrief.
- Updated `server.py`, `README.md`, `tests/dispatch_time.cjs`, `tests/test_dispatch_tps_override.py`, and this changelog. Prior copies are in `.backups/20261128T075000Z-standalone-flight-tps/`. Restore those copies to roll back. No database schema change.
- Eight TPS and standalone API checks, duplicate flight numbers, dispatch prefill, release sync, DECS rendering, rendered JavaScript parsing, and the draft reload/clear check passed locally. The legacy release leakage check has the same failure on the prior server version because its mock rejects the `schedule` argument. Production deployment is pending.

## 2026-11-27 — Stage MD-11 TPS deployment

- Prepared `cci-md11-tps-2026.11.27.1` at `/tmp/cci-md11-upload.nVQzc9` from the current workspace runtime and timetable because the previous complete production stage was unavailable. The bundle includes current runtime changes.
- Isolated startup and health, six LOADPLAN checks, the CZR availability regression and the FMC isolation check passed. Railway upload from Codex stopped at DNS resolution. No production upload completed. Current production and rollback reference is `e5fa5199-17b4-4ba8-bd5e-32d0a892f49b`.
- Updated `CHANGELOG.md` and `DEPLOYMENT.md`. Prior copies are in `.backups/20261128T033238Z-md11-deploy-stage/`. The temporary deployment bundle is new.

## 2026-11-27 — Share MD-11 takeoff CG and speeds with the aircraft packet

- The TPS prints the planned LOADPLAN TOW MAC under THRUST / V-SPEED. The DECS and aircraft packets share that TOW CG, the VFR schedule by flap, VSR, and VCL. Usable TPS configurations also carry their supplemental speeds.
- Updated `loadplan_engine.py`, `server.py`, `write_tps_section.py`, `takeoff_payload.py`, `tests/test_loadplan.py`, `README.md`, and this changelog. Restore prior copies from `.backups/20261128T032041Z-md11-cg-speed-packet/` to roll back. Regenerate existing TPS releases to populate the new data. No database migration.
- Local release tests matched LOADPLAN and TPS PDF CG and verified the supplemental values and TOW basis in the DECS JSON, XML and FMC reference. Takeoff payload and packet regressions passed. Production deployment is pending.

## 2026-11-27 — Print MD-11 VFR by flap setting

- The MD-11 TPS prints one VFR entry per usable flap setting under THRUST / V-SPEED. Each entry uses the highest final runway V2 for that setting plus 10 knots. The runway table retains each row's own V2.
- Updated `write_tps_section.py`, `tests/test_tps_requested_fixes.py`, `README.md`, and this changelog. Restore prior copies from `.backups/20261128T030134Z-md11-vfr-by-flap/` to roll back. Regenerate saved releases to update the TPS. No schema changes.
- Local TPS, dispatch override, and PDF spacing tests passed. Verified multiple flap settings and the highest-V2 rule in FlightKeys and FOS PDFs. Production deployment is pending.

## 2026-11-27 — Add MD-11 TPS reference speeds

- CCI prints VFR, VSR, and VCL under THRUST / V-SPEED, in the same position as the MD-80 O/RET and MM block. VFR uses the selected runway's V2 + 10. VSR and VCL use planned takeoff weight and the KLM MD-11 FCOM Volume 4 Rev. 55 takeoff schedule. Values outside its 145–290 metric tonne range display `XXX`.
- Updated `SPEEDOTHER.py`, `write_tps_section.py`, `tests/test_tps_requested_fixes.py`, `README.md`, and this changelog. Restore from `.backups/20261128T025450Z-md11-tps-speeds/` to roll back. Regenerate a saved release to update its TPS. No schema changes.
- Local checks passed for MD-11 lookup, interpolation, pound and kilogram inputs, unavailable values, and placement in the FlightKeys and FOS PDFs. MD-80 and TPS layout regressions passed. Production deployment is pending.

## 2026-11-27 — Limit CZR to Embraer E-Jet flights

- CCI generates CZR from a validated E-Jet OFP. When the saved leg specifies equipment, it must also be an E-Jet. Older cached reports use the saved leg equipment, and CCI hides unsupported CZR entries in All Commands and Saved Docs and excludes them from release responses and downloads.
- Updated `server.py`, `README.md`, `tests/test_duplicate_flight_numbers.py`, `tests/test_release_fmc_isolation.py`, and this changelog. Restore prior copies from `.backups/20261128T002237Z-czr-ejet-only/` to roll back. Existing records require no migration.
- Authenticated local checks passed for fresh and cached E-Jet reports, non-E-Jet and ERJ-145 exclusions, missing and conflicting aircraft data, bookmarking, and downloads. Cabin PDF, FMC snapshot, Loadplan, and release sync checks also passed. Fresh release tests used OFP fixtures. Production deployment is pending.

## 2026-11-22 — Preserve second-leg timetable endpoints

- Network Search, the route map, and pairing generation now use the listed second-leg airports. Blank endpoint cells fall back to the reverse route.
- Updated `pairing_engine.py`, `network_search.py`, `CHANGELOG.md`, and `DEPLOYMENT.md`. Restore from `.backups/20261122T085340Z-triangle-legs/` to roll back.
- Verified all three segments of MIA–MAO–UIO–MIA against the saved workbook, plus seven Network tests and staged startup. Railway deployment `e5fa5199-17b4-4ba8-bd5e-32d0a892f49b` reached SUCCESS and health reported `cci-triangle-legs-2026.11.22.1`. Signed-in production behavior was not checked. Rollback is `88c05f04-d3d0-4bc4-902d-d95b89612792`.

## 2026-11-22 — Deploy saved pairing removal and route lookup

- Railway deployment `88c05f04-d3d0-4bc4-902d-d95b89612792` reached SUCCESS. Production health reported `cci-route-pairings-2026.11.22.1`, both network assets matched the verified stage, and the pairing lookup required sign-in. Signed-in checks ran locally.
- Rebuilt the runtime bundle from the workspace because the previous stage was unavailable. The bundle includes the current fallback timetable and cargo support. The first build failed because the Courier installer was missing from the stage. The retry included the installer. No workbook sync or schema change was performed.
- Rollback deployment is `395628e8-cc5a-4cad-9298-3d957df58032`. The deployment notes and changelog have prior copies in `.backups/20261122T084437Z-route-pairings-deploy/`.

## 2026-11-22 — Open flight schedules and pairings from the route map

- Tapping or selecting a map route loads both directions in Network Search. Flight detail links to published pairings by operator, flight number and direction and shows the matching duty days.
- Updated `server.py`, `network_search.py`, `static/network.js`, `static/network-map.js`, `README.md`, and `CHANGELOG.md`. Restore prior copies from `.backups/20261122T083737Z-map-flight-pairings/` to roll back. No schema changes.
- Network tests and authenticated local checks passed for both directions, exact-leg matching and saved bookmark removal. Railway health still serves the November 15 release. Deployment remains pending because the prior scoped production bundle is unavailable locally.

## 2026-11-22 — Remove saved pairing bookmarks

- Added a trash button to each Saved Pairings row in the Pairing Library. It removes the bookmark directly and updates the detail bookmark button.
- Updated `server.py`, `README.md`, and `CHANGELOG.md`. Restore from `.backups/20261122T083231Z-saved-pairing-remove/` to roll back. No schema changes.
- Authenticated local API checks passed for removal, repeated removal, retaining a second bookmark, and resaving. Production deployment pending.

## 2026-11-22 — Cargo pairing generation

- Added Northern Air Cargo / B756 to Generate Pairing. Acceptance uses the same operator and schedule and records the operator, fleet, and base on the saved pairing.
- Updated `server.py`, `README.md`, and `CHANGELOG.md`. Restore the prior versions from `.backups/20261122T082729Z-cargo-pairings/` to roll back. No schema changes.
- Local authenticated checks generated and accepted a two-day CVG cargo pairing, rejected a missing schedule revision, and confirmed cargo departures for Amazon, DHL, and UPS through the map endpoint. Production deployment pending.

## 2026-11-22 — Cargo brands in the route map

- Updated `network_map.py` and `CHANGELOG.md` to expose Amazon, DHL and UPS as Airline labels for CARGO departures. Verified all three codes have timed departures in the saved workbook. Local change. Restore prior files from `.backups/20261122T082607Z-cargo-brands/` to roll back.

## 2026-11-15 — Deploy TPS paste field fixes

- Stop margin accepts grouped digits and feet units. Unavailable optional stop margins no longer reject the paste. 757/767 engine identification can use the pasted aircraft description if the release engine is unrecognized. An explicit EPR takes precedence over the matching table for EPR-rated profiles. MTOW codes retain the first-letter fallback used by the normal TPS.
- Updated dispatch_tps_override.py, write_tps_section.py, tests/test_dispatch_tps_override.py, README.md, CHANGELOG.md and DEPLOYMENT.md. Prior copies are in `.backups/20261116T020759Z-tps-paste-fields/`. No schema changes.
- Nineteen local and eleven staged tests passed. Production health confirmed `cci-paste-fields-2026.11.15.1` after upload `395628e8-cc5a-4cad-9298-3d957df58032`. Signed-in production was not checked. Rollback is `0bbfef63-f439-458a-bdda-8d5bf07f3d94`.

## 2026-11-15 — Fix empty aircraft identifiers in FOS releases

- FOS displays `N/A` for a missing ship number or registration. A parser failure returns an error to CCI before writing any release or companion PDFs.
- Updated `MASTERLOG_FOS.py`, `README.md`, `DEPLOYMENT.md` and this log. Prior copies are in `.backups/20261115T230231Z-fos-tail-id/`. Added `tests/test_fos_release_aircraft_id.py`, which has no prior version. The release version changed in the stage only. No schema changes.
- Nine staged checks passed, including real PDF generation for empty ship number and registration, rejection before writing PDFs, font layout, and Cardinal regressions. Railway deployment `0bbfef63-f439-458a-bdda-8d5bf07f3d94` reached SUCCESS. Live health confirmed `cci-fos-aircraft-id-2026.11.15.1`. Signed-in generation was not exercised. Rollback is `b1c38124-f1d2-4f97-8881-ff24b7adb075`.

## 2026-11-14 — Deploy the FOS Courier New match

- Install the reference Courier New face during the CCI build. Railway downloads the original Core Fonts archive, verifies both checksums and extracts the regular font without running the archive as an installer.
- Added `railpack.json` and `scripts/install_fos_courier.py`, which have no previous copies. Updated `MASTERLOG_FOS.py`, `.gitignore`, `README.md`, `DEPLOYMENT.md` and this log. Prior copies are in `.backups/20261115T035418Z-fos-courier-deploy/`. The deployment also includes the earlier FOS font regression. No schema changes. Production rollback is `e2f100ef-fb48-4c25-838e-4e1e3248f422`.
- Staging verified the downloaded font, PDF embedding, health and six Cardinal regressions. Deployment `b1c38124-f1d2-4f97-8881-ff24b7adb075` succeeded. Production build logs verified font installation and live health reported `cci-fos-courier-2026.11.14.1`. Signed-in production release generation was not exercised.

## 2026-11-14 — Match Courier New in the B777 flight-plan reference

- Prefer the installed Courier New Regular face (`CourierNewPSMT`) in FOS. Its roughly 600-unit character advance matches the flight-plan reference. Use 10-point type in the default body and the same face in the ETOPS section. Read an exact face from `FOS_COURIER_NEW_PATH` or a system font location. The bundled face still serves hosts without the reference face.
- Updated `MASTERLOG_FOS.py`, `tests/test_fos_textual_notams.py`, `README.md` and this log. Restore prior copies from `.backups/20261115T035103Z-fos-reference-courier/` to roll back. No new project files, schema change or deployment.
- Verified the reference font metadata against the installed face, inspected a locally rendered sample at 10 points, and checked font embedding, bundled fallback and three Release Studio tests.

## 2026-11-14 — Restore the original FOS Courier New face

- Restored the renderer and print regression from before the built-in Courier trial. The FOS body uses the bundled Courier New again. Updated `MASTERLOG_FOS.py`, `tests/test_fos_textual_notams.py`, `README.md` and this log. Prior copies are in `.backups/20261115T034727Z-fos-restore-courier-new/`. No new project files, schema change or deployment.
- The Courier New regression and three Release Studio tests passed. A local comparison renders both faces and a lighter-ink Courier New sample for review.

## 2026-11-14 — Use thinner Courier for FOS releases

- Use built-in regular Courier for default FOS text, including weather, NOTAMs and the ETOPS/oceanic table body. Retain the existing point sizes, fixed-width columns and bold table headings.
- Updated `MASTERLOG_FOS.py`, `tests/test_fos_textual_notams.py`, `README.md` and this log. Restore prior files from `.backups/20261115T034041Z-fos-thin-courier/` to roll back. No new project files, schema change or deployment.
- The FOS font and portrait regression and three Release Studio tests passed. Rendered a 22-page FOS proof from the supplied XML with charts and bulk NOTAM data omitted. PDF inspection confirmed regular Courier in the release and both ETOPS pages. At 300 dpi the same sample line had about 14 percent less raster ink coverage than the previous bundled face.

## 2026-11-14 — Deploy the Cardinal (CRD) release format

- CCI displays the Delta-style dot-matrix format as **Cardinal**. It defaults to TLR for `CRD` legs when Settings follows the operator. The `RBD` and `YC` mappings still use JetPlan.
- Updated `MASTERLOG_Delta.py`, `release_engine.py`, `server.py`, `tests/test_delta_format.py`, `README.md`, `DEPLOYMENT.md` and this log. Prior copies are in `.backups/20261114T075016Z-cardinal-deploy/`. The version marker changed in the staging bundle only. The bundle includes the previously added font and license. No database migration.
- Eleven staged tests and startup passed. Deployment `e2f100ef-fb48-4c25-838e-4e1e3248f422` reached SUCCESS and live health confirmed `cci-cardinal-2026.11.14.1`. Signed-in production release generation was not exercised. Rollback is `04958ac1-743a-4d0b-b39a-a41285d32e6c`.

## 2026-11-14 — Use a dot-matrix print font for Delta

- Embed DotMatrix Regular in the Delta release and TLR PDFs. Match the existing six-point character advance so fixed-width columns and page breaks retain their spacing. The font is bundled with its SIL Open Font License.
- Updated `MASTERLOG_Delta.py`, `tests/test_delta_format.py`, `README.md` and this log. Prior copies are in `.backups/20261114T074554Z-delta-dotmatrix/`. Added `assets/fonts/dotmatrix/DotMatrix-Regular.ttf` and `assets/fonts/dotmatrix/OFL.txt`, which have no prior copies. Restore the prior files and remove the new assets to roll back. No schema change or deployment.
- Five focused tests passed, including the font-embedding check. Regenerated the EHAM–KMSP release and TLR, visually checked the navlog, and verified selectable text, the existing page count, all seven reports, nine reference charts, and separate weather and NOTAM downloads.

## 2026-11-14 — Schedule Delta position reports by cruise EET

- Place each hourly report at the first cruise fix at or after the corresponding elapsed hour from takeoff. For takeoff-to-TOD times under 60 minutes, use the cruise fix nearest the halfway point. Reports use structured navlog timing, with the last timed cruise fix as the fallback when TOD timing is missing. No blocks are placed during climb or descent.
- Updated `MASTERLOG_Delta.py`, `tests/test_delta_format.py`, `README.md` and this log. Restore prior copies from `.backups/20261114T074020Z-delta-cruise-reports/` to roll back. No new project files, schema changes or deployment.
- Five focused tests passed, including hourly cadence, the halfway rule and omission outside cruise. Regenerated the EHAM–KMSP release locally and verified seven hourly cruise blocks using structured XML with the preformatted plan removed. Report placement snaps to available cruise fixes, so sparse waypoints can delay or combine hourly milestones.

## 2026-11-14 — Restore Delta navlog position reports

- Render the reference's `<ICAO AIRLINE> POSN RPT` blocks after the matching fix. Extract position markers from the source plan and verify the three fix labels against the structured navlog. Use `general/icao_airline` for the banner and leave the manual-entry columns blank. An OFP without matching markers produces no blocks.
- Updated `MASTERLOG_Delta.py`, `tests/test_delta_format.py`, `README.md` and this log. Prior versions are in `.backups/20261114T073735Z-delta-position-report/`. Restore those copies to roll back. No new project files, schema changes or deployment.
- Three Delta tests passed. The supplied EHAM–KMSP XML produced all six reference blocks in order, including the top-of-descent estimate after DLH. Rendered and inspected the position-report layout. Verified that removing source markers yields no reports.

## 2026-11-14 — Add the Delta CCI release format

- Added **Settings → Release Format → Delta**. The fixed-width A4 packet follows the supplied Delta reference from acknowledgement through its chart appendix. It reuses FlightKeys OFP tags, schedule handling, and takeoff data export. Delta defaults to TLR. CCI separates weather and NOTAMs using section bookmarks. The packet omits SimBrief logos, running headers and footers.
- Added `MASTERLOG_Delta.py` and `tests/test_delta_format.py`, which have no prior copies. Updated `release_engine.py`, `server.py`, `README.md` and this log. To roll back, restore affected files from `.backups/20261114T071911Z-delta-cci/` and remove the two new files. No schema change or deployment.
- Verified locally with the supplied XML, rendered PDF pages, reference chart images substituted at the download step, three TLR pages, separate weather and NOTAM downloads, explicit TPS/W&B and structured takeoff output. Two Delta tests and 42 existing focused tests passed. Broad discovery also hit an existing release-leak test mock that rejects the schedule argument and affects later tests in the same process. The release-leak failure reproduced with the prior files and the schedule tests passed in isolation.
- Pagination depends on the source data. Dispatcher contacts, maintenance status and other fields absent from the XML stay blank or are marked unavailable. Live chart retrieval and signed-in production generation were not checked.

## 2026-11-13 — Restore EPR for generic B753 PW profiles

- Resolve a generic PW or Pratt marker on a 757-300 to its existing PW2040 EPR table when no recognized engine designation is present. WebACARS continues to use the existing EPR parameter and value.
- Updated write_tps_section.py, CHANGELOG.md and DEPLOYMENT.md. Prior copies are in `.backups/20261114T013056Z-b753-pw-profile/`. No schema changes or new project files. Rollback deployment is `abc49215-41ac-4c6d-a5ae-aea5c04c012c`.
- Eighteen staged tests passed before narrowing the generic PW match. A full TPS render after that refinement produced 1.43 EPR for a generic PW profile. Deployment `04958ac1-743a-4d0b-b39a-a41285d32e6c` reached SUCCESS and production health confirmed `cci-b753-pw-profile-2026.11.13.1`. The signed-in Mango release was not verified.

## 2026-11-13 — Deploy landing-limit display window and 757/767 fixes

- The shared TPS shows the landing-limited MTOW when planned landing weight is within twice the ATOW allowance of MLW, including 4,000 lb for a 2,000 lb allowance. Override PACKET retains the effective limit independently of the printed suffix. The build includes the PW2040 EPR and 757/767 full-TO normalization fixes.
- Updated write_tps_section.py, dispatch_tps_override.py, tests/test_dispatch_tps_override.py, README.md, CHANGELOG.md and DEPLOYMENT.md. Prior copies are in `.backups/20261114T011722Z-landing-display/`. The version marker was changed in the staging bundle only. No schema change.
- Eighteen staged tests passed including the 4,000/4,001 lb boundary. Deployment `abc49215-41ac-4c6d-a5ae-aea5c04c012c` reached SUCCESS and production health confirmed `cci-landing-window-2026.11.13.1`. Signed-in production release generation was not checked. Previous deployment was `2b469528-a69a-4a2c-9204-8c7037f2a7d0`.

## 2026-11-13 — Align 757/767 dispatch overrides and WebACARS thrust mode

- Apply the existing full-TO with assumed-temperature policy to 757/767 overrides and report TO for the calculated runway configuration in WebACARS. Use the matching engine's EPR or N1 table, with no rating mismatch notice. Missing table data retains the existing XXX display.
- Updated write_tps_section.py, dispatch_tps_override.py, README.md, and this log. Restore prior versions from `.backups/20261114T011354Z-757-767-rating/` to roll back. No new files or schema changes. Eighteen targeted local tests passed. Production has not been updated.

## 2026-11-13 — Restore 757-300 PW2040 EPR

- Recognize PW-2040 as PW2040 and calculate EPR for B753 PW2040 dispatch overrides through the existing thrust table using the pasted conditions. WebACARS should consume the existing EPR configuration fields.
- Updated SPEEDOTHER.py, dispatch_tps_override.py, write_tps_section.py, and this log. Restore copies from `.backups/20261114T011236Z-b753-pw-epr/` to roll back. Ten local tests and direct PW2040 lookup and override formatting checks passed. No deployment or schema changes.

## 2026-11-13 — Deploy SFP override weight rule

- Railway deployment `324dc952-16dd-438a-9e06-042b95d5637f` reached SUCCESS. Production health confirmed `cci-sfp-improved-2026.11.13.1`. Fifteen staged tests passed. Signed-in release generation was not verified. Rollback is `22c62abf-8d14-488d-9f58-1647c7ce277b`.
- Updated deployment notes and changelog. Prior copies are in `.backups/20261113T165822Z-sfp-deploy/`.

## 2026-11-13 — Select 27K bump for near-limit 737 SFP overrides

- A full 26K override on an eligible 737-800 SFP selects 27K bump and MAX-IMP when pasted PTOW is within 2,000 lb below effective MTOW. The two recognized SimBrief messages are accepted independently of the thrust decision. The pasted speeds and limit remain the basis for the overridden row.
- Updated `dispatch_tps_override.py`, `write_tps_section.py`, `tests/test_dispatch_tps_override.py`, `README.md`, and this log. Restore prior copies from `.backups/20261113T165457Z-sfp-improved/` to roll back the full change. Interim copies are in `.backups/20261113T165633Z-sfp-weight-rule/`. Fifteen targeted tests passed. No schema change.

## 2026-11-12 — Deploy final IN duty history correction

- Railway deployment `22c62abf-8d14-488d-9f58-1647c7ce277b` reached SUCCESS. Production health confirmed `cci-oooi-pdf-2026.11.12.3`. Rollback is `e7b46c46-4c41-4f5b-88d3-f78695323f3e`.
- Sixteen staged tests passed, including the final-leg OOOI fallback and blank duplicate handling. Signed-in production records were not inspected. No schema change. Prior copies of these deployment notes and the changelog are in `.backups/20261112T213620Z-final-in-deploy/`.

## 2026-11-12 — Use saved aircraft OOOI for duty-day final IN

- Duty history uses the same OOOI lookup as HI117 and searches matching records for the final leg for a valid OUT/IN pair. A blank duplicate or an arrival on an earlier leg does not substitute for final IN.
- Updated `server.py`, `tests/test_fdp_history.py`, and this log. Restore prior copies from `.backups/20261112T211206Z-final-in-history/`. Twelve targeted tests passed. No schema change or deployment.

## 2026-11-12 — Deploy HI117 saved aircraft OOOI fallback

- Railway deployment `e7b46c46-4c41-4f5b-88d3-f78695323f3e` reached SUCCESS. Production health confirmed `cci-oooi-pdf-2026.11.12.2`. Rollback is `7cad3a17-50d4-4bca-b68e-98403163d8e4`.
- Eighteen staged tests passed on the isolated production bundle. Signed-in production flight data was not inspected. No schema change. Updated `CHANGELOG.md` and `DEPLOYMENT.md`. Prior copies are in `.backups/20261112T211044Z-hi117-deploy/`.

## 2026-11-12 — Read saved aircraft events in HI117

- The HI117 picker, editor and scorecard fall back to saved aircraft OOOI when the flight has no separate history record. Explicitly cleared times stay cleared on refresh. This does not recover events that never reached CCI.
- Updated `server.py`, `tests/test_hi117.py` and this log. Rollback copies are in `.backups/20261112T210759Z-hi117-oooi/`. Seven targeted tests passed. No migration or deployment.

## 2026-11-12 — Show saved WebACARS OOOI in flight history and deploy PDF exports

- Recent flight history displays saved OUT, OFF, ON and IN times in Zulu. The archive API includes actual times, and the flight-time scorecard counts valid saved OUT and IN when a separate completion summary is absent. WebACARS events already received by CCI can appear without re-entry.
- Deployed the PDF attachment fix with the history changes. Updated `server.py`, `tests/test_hi117.py`, `CHANGELOG.md` and `DEPLOYMENT.md`. Prior copies are in `.backups/20261112T210259Z-oooi-history/`. The PDF change and its test have separate backups in `.backups/20261112T205408Z-release-pdf-export/`. No schema changes or new workspace files.
- Seventeen staged tests passed covering authenticated OOOI persistence, scorecard deduplication, PDF attachment export, and DECS PACKET. Production deployment `7cad3a17-50d4-4bca-b68e-98403163d8e4` reached SUCCESS, and health confirmed `cci-oooi-pdf-2026.11.12.1`. A live WebACARS device and iPad export were not exercised. Rollback is `c3d2af2b-a0ea-48b5-b1e5-a3fb54b64514`.

## 2026-11-12 — Serve release exports as PDF attachments

- Release document Download and the release review download links use one authenticated PDF attachment response with a .pdf filename. The endpoint serves the saved release and checks ownership and Fit for Duty.
- Updated `server.py`, `tests/test_dispatch_tps_override.py` and this log. Restore the prior copies in `.backups/20261112T205408Z-release-pdf-export/` to roll back. No new project files or schema changes.
- Twelve targeted tests and the release sync check passed. The export test verified PDF bytes, attachment filename, Fit for Duty enforcement and rejection of a TXT request. iPad download behavior was not reproduced locally. Production was not deployed.

## 2026-11-12 — Deploy SNA full-thrust AT and 737 N1 formatting

- Full-thrust overrides at SNA and other special airports show MAX-SPCL in the existing AT column. Other airports show MAX-WT. Whole-number 737 N1 values print without .0 in the TPS runway grid and MAX block.
- Updated `write_tps_section.py`, `tests/test_dispatch_tps_override.py`, `CHANGELOG.md` and `DEPLOYMENT.md`. Prior copies are in `.backups/20261112T205109Z-sna-tps-at/`. The pending override formatting changes use backups in `.backups/20261112T204923Z-tps-at-n1-format/`. No new project files or schema changes.
- Forty-three staged tests passed. Railway deployment `c3d2af2b-a0ea-48b5-b1e5-a3fb54b64514` reached SUCCESS and production health confirmed `cci-dispatch-tps-2026.11.12.1`. Signed-in generation was verified in staging. Regenerate an affected release once to update its saved TPS. Rollback deployment is `09458158-2327-4540-8bb2-d37392280b8b`.

## 2026-11-12 — Restore full-thrust AT and format 737 N1

- Full-thrust override rows use the existing MAX-WT label, or MAX-SPCL for special-airport bump thrust. The 737 TPS drops trailing .0 from whole N1 values in the runway grid and MAX block. PACKET retains numeric N1.
- Updated `dispatch_tps_override.py`, `write_tps_section.py`, `tests/test_dispatch_tps_override.py`, and this log. Restore prior copies from `.backups/20261112T204923Z-tps-at-n1-format/` to roll back. No new files or schema changes.
- Eighteen targeted tests passed, including the full-thrust AT label, whole-number N1 and fractional N1. Production was not deployed.

## 2026-11-11 — Restore TPS layout and match runway N1 at the selected rating

- Removed the added RATE column and runway suffix from the 737 TPS. When a 737 dispatch override selects a rating, CCI uses it in the existing header and MAX block. Rows originally calculated at another rating use the closest valid N1 at or above their source N1 and its corresponding whole-degree assumed temperature. A row whose source N1 exceeds the selected rating's maximum shows RQST NEW TPS.
- Updated `SPEEDOTHER.py`, `write_tps_section.py`, `tests/test_b737_sfp_bump.py`, `tests/test_dispatch_tps_override.py`, `README.md`, `CHANGELOG.md` and `DEPLOYMENT.md`. Prior copies are in `.backups/20261112T043217Z-tps-match-n1/`. The release marker changed in the isolated bundle only. No new project files or schema change.
- Forty-three staged Python tests, the DECS viewer check and rendered PDF text verification passed. The PHX fixture produced 89.2 N1 at 40C on 07R and an advisory on 25L, whose target of 93.0 exceeds the TO2 maximum of 92.9 in the fixture. The fallback workbook was byte-identical.
- Railway deployment `09458158-2327-4540-8bb2-d37392280b8b` from `/tmp/cci-tps-match-n1.UVAjmD` reached SUCCESS. Production health returned `cci-dispatch-tps-2026.11.11.4`. Signed-in production release generation was not exercised. Rebuild an affected release to update the saved PDF. Railway rollback is `8fcdc6f2-52dc-4493-bef1-f0d5f1526bf0`.

## 2026-11-11 — Deploy TPS override parsing, altitude, landing limit and 737 labels

- Railway deployment `8fcdc6f2-52dc-4493-bef1-f0d5f1526bf0` reached SUCCESS. Production health returned `cci-dispatch-tps-2026.11.11.3`. The release-summary and PACKET endpoints redirected signed-out requests to sign-in. Signed-in production generation was not exercised.
- The 737 TPS header names the planned runway. For a planned-runway override, it uses that scenario's rating and MAX N1 settings. Each usable runway row prints its own rating. This display change preserves the individual runway N1 and assumed temperature calculations.
- The isolated bundle `/tmp/cci-tps-rating.esnYN3` also includes the pending calculator paste variants, PACKET altitude fallback and landing-limited MTOW changes. Forty-three staged Python checks, the DECS viewer check and PDF text extraction passed. The fallback workbook was byte-identical. No schema change.
- Updated `write_tps_section.py`, `tests/test_b737_sfp_bump.py`, `tests/test_dispatch_tps_override.py`, `README.md`, `CHANGELOG.md`, and `DEPLOYMENT.md`. Prior copies are in `.backups/20261112T042848Z-tps-runway-thrust-rating/`. The version marker changed in the isolated bundle only. Railway rollback is `8786bf28-c46d-493a-bd9e-6eea66ec5f9f`.

## 2026-11-11 — Apply the release landing limit to dispatch overrides

- The TPS uses the lower of the calculator runway limit and the release landing-weight limit plus planned enroute burn. A binding landing limit prints with the L suffix. PACKET exports the effective MTOW and keeps the calculator limit for reference when the landing limit binds. A pasted takeoff weight over the effective limit produces the usual TPS advisory.
- Updated `dispatch_tps_override.py`, `write_tps_section.py`, `takeoff_payload.py`, `tests/test_dispatch_tps_override.py`, `README.md`, and this log. Prior copies are in `.backups/20261112T042632Z-override-landing-limit/`. Restore them to roll back. No new files or schema changes.
- Thirty-eight local tests passed. The PHX runway 08 fixture used the pasted 163.9 climb limit and verified 160.3L in TPS and 160,300 lb in PACKET with the supplied landing-limited release fixture. Production was not deployed.

## 2026-11-11 — Tolerate SimBrief paste formatting variations

- Dispatch TPS Override accepts aligned or single-spaced columns, tabs, case and line-ending differences, optional heading colons and field separators, spaces around slashes, and alternate stop-margin and selected-temperature labels. Stop margin and VREF40 may be omitted. Missing required fields, invalid values, duplicate labels and calculator warnings still produce errors.
- Updated `dispatch_tps_override.py`, `tests/test_dispatch_tps_override.py`, `README.md`, and this log. Prior copies are in `.backups/20261112T042435Z-simbrief-paste-variation/`. Restore them to roll back. No new files or schema changes.
- Thirty-two local tests passed, including the original PHX paste, whitespace and label variants, omitted optional fields, and invalid inputs. Production was not deployed.

## 2026-11-11 — Accept SimBrief's abbreviated stop margin label

- The Dispatch TPS Override parser accepts both `STOP MARGN` and `STOP MARGIN`. Errors for missing required fields identify the field or section.
- Updated `dispatch_tps_override.py`, `tests/test_dispatch_tps_override.py`, and this log. Prior copies are in `.backups/20261112T042334Z-simbrief-stop-margin-alias/`. Restore those files to roll back. No new files or schema changes.
- Thirty-two local tests passed, including the pasted PHX runway 08 result, the full label, and a missing stop margin. Production was not deployed.

## 2026-11-11 — Fill PACKET acceleration altitudes for overridden flaps

- PACKET uses the calculator's pasted elevation when the override configuration has no matching elevation in the release data. The existing airport heights supply thrust reduction, acceleration, and engine-out acceleration altitude in MSL. The TPS engine-out altitude display keeps its existing rounding.
- Updated `takeoff_payload.py`, `tests/test_dispatch_tps_override.py`, and this log. Prior copies are in `.backups/20261111T230825Z-override-accel-alt/`. Restore those files to roll back. No schema changes or new files.
- Thirty-one local tests passed. The DCA fixture confirmed 1,514 ft MSL for all three PACKET altitude fields with a 14 ft pasted elevation. The fallback requires the saved override to contain elevation. Production was not deployed.

## 2026-11-11 — Deploy 737 override N1, ATOW and saved-release access

- Railway deployment `8786bf28-c46d-493a-bd9e-6eea66ec5f9f` reached SUCCESS. Production health returned `cci-dispatch-tps-2026.11.11.2`. Flight and PACKET endpoints redirected signed-out requests to sign-in. Signed-in production generation and device retrieval were not exercised.
- The isolated bundle `/tmp/cci-dispatch-tps-refinement.SYAOy6` applied the 737 override and saved-release changes to the prior production bundle. Forty-one staged Python checks and both release-sync and DECS client checks passed. The fallback workbook was byte-identical. Rebuild an affected release once to update the TPS on file. No schema change.
- Updated `CHANGELOG.md` and `DEPLOYMENT.md`. Prior versions are in `.backups/20261111T224210Z-dispatch-tps-refinement-deploy/`. The release marker changed in the isolated bundle only. Railway rollback is `ff0403b9-209a-4e32-9f19-f270a3cbc723`.

## 2026-11-11 — Refine the 737 dispatch override and open saved releases

- 737 override rows use the existing simulator N1 tables with the pasted rating, OAT, elevation, QNH, selected temperature and bleed setting. The TPS omits the multi-line override note. PACKET retains the imported data and includes the calculated N1.
- An overridden 737 TPS caps displayed ATOW at the lowest usable full-length runway limit at or above both the planned and pasted takeoff weights. The DCA fixture uses runway 01's 163.4 limit.
- Added Saved Release shortcuts in Preflight Docs and All Commands. Saved Docs Sync and PDF Reload fetch the existing account release, including across devices. Overview SimBrief Sync and the explicit regeneration action still rebuild releases.
- Updated `dispatch_tps_override.py`, `write_tps_section.py`, `server.py`, `tests/test_dispatch_tps_override.py`, `tests/release_sync.cjs`, `README.md`, and this log. Backups are in `.backups/20261111T223935Z-tps-override-refinement/`. Restore those copies to roll back. No schema changes or new project files.
- Forty-four targeted Python tests and the release sync and DECS viewer client checks passed. The DCA test verified 97.1 N1 at a 33°C assumed temperature, 163.4 ATOW, and omission of the notes in a rendered TPS. Signed-in production and physical-device testing were not performed. Previously saved PDFs need one rebuild to receive the formatting and calculation changes.

## 2026-11-11 — Deploy Dispatch TPS Override

- Railway deployment `ff0403b9-209a-4e32-9f19-f270a3cbc723` reached SUCCESS. Production health returned `cci-dispatch-tps-2026.11.11.1`. The release-summary and PACKET endpoints redirected signed-out requests to sign-in. Signed-in production generation was not exercised.
- The isolated bundle `/tmp/cci-dispatch-tps.oiByif` applied the release review and TPS override changes to the previous production bundle. Thirty-seven staged Python checks and the DECS viewer check passed, including the DCA runway 19 PDF and PACKET round trip with a fixture. The fallback workbook was byte-identical to the prior bundle. No database migration.
- Updated `CHANGELOG.md` and `DEPLOYMENT.md`. Prior versions are in `.backups/20261111T223524Z-dispatch-tps-deploy/`. The version marker changed in the isolated bundle only. Railway rollback is `ea635a48-0041-43ab-925f-c6fa37259871`.

## 2026-11-11 — Dispatch TPS Override in release generation

- The release review shows scheduled and estimated times, planned zero-fuel, takeoff and landing weights, and route. It can read the current matching SimBrief plan without generating a release.
- The optional Dispatch TPS Override accepts one SimBrief calculator result in thousands of pounds. Generation replaces the existing active row for the pasted departure runway in the shared TPS renderer and exports the same scenario in DECS PACKET. The original dispatch and airport analysis remain available as references. Invalid pastes leave the cached release available.
- Updated `server.py`, `release_engine.py`, `write_tps_section.py`, `takeoff_payload.py`, `simbrief_ofp.py`, `README.md`, and this log. Prior versions are in `.backups/20261111T222733Z-dispatch-tps-override/`. Added `dispatch_tps_override.py` and `tests/test_dispatch_tps_override.py`, which have no prior versions. No schema change.
- The DCA runway 19 fixture passed through the release POST, PDF renderer, cache, and DECS JSON/XML with a mocked SimBrief OFP. It verified that the other runway and planned fuel were preserved, invalid pastes did not replace the cache, and a blank rebuild restored calculated performance. Forty targeted Python tests passed. The separate 737 suite ran 45 tests with one skipped. DECS viewer checks and inline JavaScript syntax passed. Live SimBrief and production deployment were outside this check.
- This override applies to a single generation and requires an existing runway row and calculator output with no messages. Numeric N1/EPR is unavailable when the paste supplies only a thrust mode. Clear the box and regenerate to restore calculated performance, or restore the backed-up files and remove the two new files to roll back the code.

## 2026-11-11 — Deploy the PACKET takeoff CG fix

- Railway deployment `ea635a48-0041-43ab-925f-c6fa37259871` reached SUCCESS. Production health returned `cci-737-packet-cg-2026.11.11.1` and the signed-out PACKET endpoint redirected to sign-in. Signed-in production viewing was not exercised.
- The isolated bundle `/tmp/cci-737-packet-cg.WBJ39g` applied the viewer and export changes, tests, and release marker to the prior production bundle. Thirteen staged Python tests and the PACKET viewer check passed. The fallback workbook was byte-identical to the prior release. No database migration.
- Updated `CHANGELOG.md` and `DEPLOYMENT.md`. Prior copies are in `.backups/20261111T220416Z-737-packet-cg-deploy/`. Rollback deployment is `c1e0e381-0fb6-4063-a175-1d7d70eff7a5`.

## 2026-11-11 — Show planned 737 takeoff CG in PACKET

- The DECS PACKET summary shows planned takeoff CG in % MAC. For a release-bound 737 takeoff snapshot missing structured CG, the JSON and XML exports recover the TOW CG from the saved TPS `*MAX*` block. Structured values take precedence. Releases with no takeoff snapshot still require regeneration.
- Updated `server.py`, `takeoff_payload.py`, `tests/decs_packet.cjs`, `tests/test_decs_packet.py`, `README.md`, and this log. Prior versions are in `.backups/20261111T220052Z-737-packet-cg/`. Restore these copies to roll back while preserving later edits. No new project files or schema changes.
- Local checks passed for the PACKET summary, release-bound JSON and XML, device parity, and TPS export. The Python suites ran 39 tests with one simulator plugin check skipped because the staged plugin was absent. Production was not deployed or exercised.

## 2026-11-11 — Progressive route-map filters

- Each map filter offers values that match the other selections. OPR, EQP or aircraft, airline, city, service, and directed From and To narrow one another. Clearing a selection restores compatible options.
- Updated `static/network-map.js`, `server.py`, `README.md`, `CHANGELOG.md`, and `DEPLOYMENT.md`. Backups are in `.backups/20261111T055213Z-map-progressive-filters/`. No new project files, schema changes, or workbook upload.
- Chrome and JavaScript checks using the saved timetable passed for OPR and fleet, Aurora codeshares, cross-filtering airport options, and clearing filters. Staged startup passed.
- Railway deployment `c1e0e381-0fb6-4063-a175-1d7d70eff7a5` reached SUCCESS. Production health returned `cci-map-facets-2026.11.11.1` and the live script matched the staged hash. Signed-in production interaction was not exercised. Rollback is `183e7ec3-923a-4169-a539-7321372123cd`.

## 2026-11-11 — Read the Smart Routes CS column

- The route map now reads the optional CS header immediately after OPR. An explicit carrier takes precedence over a combined OPR suffix. Standalone OPR values and workbooks without CS keep their prior interpretation.
- Updated `schedule_source.py`, `network_search.py`, `network_map.py`, `README.md`, `CHANGELOG.md`, and `DEPLOYMENT.md`. Backups are in `.backups/20261111T054812Z-codeshare-column/`. No new project files or schema changes.
- Ten Network and workbook tests passed. The saved local workbook produced 282 distinct SSX/Aurora departures across 90 airport pairs and all four EMY/NAC AUS–ABI legs. Staged startup and legacy fallback passed.
- Railway deployment `183e7ec3-923a-4169-a539-7321372123cd` reached SUCCESS, and production health returned `cci-cs-column-2026.11.11.1`. Rollback is `b1327b7f-4a76-4496-a986-f8658c54be03`. The release retained the production fallback workbook. No workbook upload or signed-in production data check.

## 2026-11-10 — Deploy normal 737 speeds to MobileCCI

- Railway deployment `b1327b7f-4a76-4496-a986-f8658c54be03` reached SUCCESS. Public health returned `status: ok` and `cci-737-normal-tps-2026.11.10.1`. Rollback target is `30ccee7d-a3f1-407d-ac17-45c7678ded61`.
- The isolated bundle `/tmp/cci-737-normal-tps.zKaYID` applied only the TPS renderer and normal-speed lookup changes, table data, regression test and release marker to the previous production bundle. All 77 staged checks passed, including the AUS-based TPS and PACKET JSON/XML test. Authenticated production generation was not exercised. Use Sync to regenerate cached TPS and PACKET data. No schema or production data changes.
- Updated `CHANGELOG.md` and `DEPLOYMENT.md`. Prior versions are in `.backups/20261111T033021095929Z-737-normal-tps-deploy/`. No new workspace files.

## 2026-11-10 — Use normal 737 speeds in CCI TPS and PACKET

- `write_tps_section.py` uses the normal V1/VR/V2 schedule at planned weight for supported dry standard B738 and NG-based simulator B38M runway rows governed by landing or structural weight. The selected flap, thrust and assumed temperature carry through. Field-limited and unsupported rows retain their source speeds. The existing PACKET export reads the rendered row.
- Added flaps 5 base speeds to `b737_fppm_speed_tables.json` from the existing source's TO, TO1 and TO2 pages and extended the lookup in `b737_speed_policy.py`. Updated `tests/test_b737_flap_selection.py`, `README.md` and this log. Prior versions are in `.backups/20261111T032530166757Z-737-normal-tps/`. Restore those copies to roll back. No new project files or database changes.
- Verified the reference file hash and cross-checked the extracted rows against the existing flaps 1 columns. Ran 85 focused checks, with 84 passing and the staged-plugin check skipped. The AUS regression uses a synthetic OFP based on the screenshot and verifies matching TPS and PACKET JSON/XML speeds, including source-speed fallback for a field-limited runway. Live flight data and deployed behavior were not exercised. The B38M schedule is an NG simulator adaptation. Regenerate cached releases after installation.

## 2026-11-10 — Map labels, deeper zoom, and regional codeshares

- Simplified the map toolbar, added independent airport and frequency labels, and replaced the 8× cap with a coordinate-precision limit. Shared CCI styles disable double-tap zoom while preserving deliberate map pinch zoom. The basemap uses fixed geographic detail.
- The map endpoint parses regional OPR values such as `SSX AUR` and `SSX NAC` into operating and marketing carriers. Airline and OPR filter independently. Duplicate rows for the same operating departure count once. Standalone regional codes keep their existing airline grouping.
- Updated `server.py`, `network_map.py`, `static/network-map.js`, `static/network-map.css`, `static/overview.css`, `README.md`, `CHANGELOG.md`, and `DEPLOYMENT.md`. Backups are in `.backups/20261111T024457Z-map-labels-codeshare/`. No new project files, workbook upload, or schema changes.
- Network regression tests and signed-in staging checks passed. A synthetic codeshare fixture and mobile Chrome checked OPR/airline filtering, deduplication, labels, deeper zoom, reset, double-tap suppression, and pinch. Physical iPad behavior was not tested.
- Railway deployment `30ccee7d-a3f1-407d-ac17-45c7678ded61` reached SUCCESS from `/tmp/cci-map-labels.VSV0Yg`. Production health returned `cci-map-labels-2026.11.10.1`, all three updated assets matched their staged hashes, and the map endpoint retained sign-in. Rollback is `43339b95-0530-4df0-9c82-3e9b2200accb`.

## 2026-11-10 — Route map navigation and reciprocal routes

- Added zoom buttons, pinch and keyboard zoom, pan, reset, full screen with an expanded fallback, and color modes for service, airline, and OPR. Removed the internal PHL/RDU and IAD views. Airport pairs now share one route line, with direction-specific departure counts in route inspection and directed From/To filters.
- Updated `static/network-map.js`, `static/network-map.css`, `server.py`, `README.md`, `CHANGELOG.md`, and `DEPLOYMENT.md`. Previous versions are in `.backups/20261111T023131Z-map-navigation/`. No new project files or schema changes.
- Existing Network Python and client tests passed. Chrome checked reciprocal grouping, directed filters, all color legends, zoom, touch pinch, mouse and keyboard pan, reset, expanded full-screen fallback, and 320 px layout. Native fullscreen was not exercised. Signed-in staging checks verified the schedule and map endpoint.
- Railway deployment `43339b95-0530-4df0-9c82-3e9b2200accb` reached SUCCESS from scoped stage `/tmp/cci-map-navigation.IoFxpU`. Production health returned `cci-map-navigation-2026.11.10.1`, both versioned assets matched the stage, and the endpoint retained sign-in. Rollback is `737129f6-dc0d-4b26-94f5-5397a5340c47`.

## 2026-11-10 — Interactive timetable route map deployed

- Railway deployment `737129f6-dc0d-4b26-94f5-5397a5340c47` reached SUCCESS. Production health returned `cci-network-map-2026.11.10.1`, all four served map and Network assets matched the staged hashes, and the map endpoint redirected signed-out requests to sign-in.
- The isolated bundle `/tmp/cci-network-map.HGZphi` overlays the route-map changes on the previous production build and retains its fallback workbook. Signed-in map and Network search checks passed in staging. The signed-in production map was not exercised. No workbook upload, pack reimport, or schema migration.
- Rollback deployment is `c4f21b1b-a74b-48e2-8bdc-e37672e24ca2`. Previous `CHANGELOG.md` and `DEPLOYMENT.md` are in `.backups/20261111T022728Z-network-map-deploy/`.

## 2026-11-10 — Interactive timetable route map

- Added **Schedule → Network → Show route map** with airline, city, directed airport pair, OPR, equipment family or aircraft code, and service filters. The map reads the same saved timetable as flight search through a signed-in endpoint. Published PHL/RDU and IAD, IAD consolidation, and the full network are available.
- Updated `network_search.py`, `server.py`, `static/network.js`, `README.md`, and `CHANGELOG.md`. Previous versions are in `.backups/20261111T021842Z-network-map/`. Added `network_map.py`, `static/network-map.js`, `static/network-map.css`, and `static/network-map-basemap.json` with no prior versions. Roll back by restoring the five backed-up files and removing the four additions.
- Verified the signed-in route and schedule assets using a temporary database. Existing timetable and workbook tests and the Network client test passed. Chrome verified combined filters, route inspection, scenario totals, empty results, and the 320 px layout using data from the saved workbook.
- The scenario transfers external Northern Airways and Corvus flying to IAD and preserves existing IAD departures. Counts represent listed timetable departures, with alternate equipment deduplicated. Operating days, retiming, and capacity are outside the model. No database migration or deployment.

## 2026-11-10 — FMC packet blocked by missing cabin assets

- Production logs showed `Aircraft release identity unavailable: TTFError`. The deployed cabin renderer lacked its font and original form. Updated `server.py` to build the FMC snapshot independently of the cabin report and show FMC status in the DECS viewer. Added the font/license, form and two logos to the staged bundle. Updated `scripts/check_deploy_bundle.py` to include those assets.
- Added `tests/test_release_fmc_isolation.py` with no previous version. Updated DECS viewer and deployment-bundle tests. Staged cabin, FMC and packet checks passed, including a forced cabin-rendering failure that retained release identity and FMC data. Cached releases missing the snapshot require regeneration.
- Railway deployment `c4f21b1b-a74b-48e2-8bdc-e37672e24ca2` reached SUCCESS. Public health confirmed `cci-fmc-packet-2026.11.10.1`. Rollback is `910f76b3-58ae-4e79-9067-e19d495cdeac`. Production verification used logs and public health.
- Source and documentation backups are in `.backups/20261110T214837Z-fmc-cabin-isolation/`. No schema migration. Automatic deployment review initially rejected the action, then accepted it after the linked service and existing backups were verified.

## 2026-11-10 — Hard FDP limits and rest-completing departure holds

- Updated `pairing_edit.py`, `server.py`, README and recovery/rebuild tests. Over-limit FDP choices are excluded and replay rejects them even in manual mode. After-rest flights can be held up to 180 minutes to meet 10 hours release-to-report rest. Search, preview and acceptance use the same departure calculation.
- Staged recovery tests (31), rebuild tests (12) and client checks passed. Regression coverage includes a six-minute rest shortfall, the 180-minute boundary, rejection of submitted over-limit picks and next-duty acceptance. The root workbook-dependent recovery checks encountered existing missing saved values for flight 2110; the production-baseline workbook tests passed.
- Railway deployment `910f76b3-58ae-4e79-9067-e19d495cdeac` reached SUCCESS. Public health confirmed `cci-legal-fdp-2026.11.10.1`. Rollback is `f18cc8c4-a4f9-404c-87d2-8da66977b1a6`. Production verification used public health.
- Local backups are in `.backups/20261110T203531Z-legal-fdp-rest/`. No schema migration.

## 2026-11-10 — Reassignment and remaining-trip splice

- Updated `server.py`, `pairing_edit.py`, README and the rebuild/client regression tests. Reassignment uses origin availability without cancellation exclusion. Manual picks can reconnect to a legal published suffix and preview the entire continuation. Holds over 180 minutes are folded in manual flight choices and ranked behind shorter holds before the display limit.
- Staged rebuild tests (12), recovery tests (30) and the disruption client checks passed. The acceptance regression retains the flown prefix, rejoins day-two published flights and preserves the source trip. Rejoin supports stations already reached by the selected replacement legs; it does not search a separate bridge to every possible rejoin point.
- Railway deployment `f18cc8c4-a4f9-404c-87d2-8da66977b1a6` reached SUCCESS and public health confirmed `cci-reassign-splice-2026.11.10.1`. Rollback is `871f91ea-3599-4540-b345-bfec226da990`. Production verification used public health.
- Local backups are in `.backups/20261110T201652Z-reassignment-splice/`. No schema migration.

## 2026-11-10 — Transfer bid draft to My Trip

- Updated `server.py`, README and `tests/test_workflow_fixes.py`. Drafts have Add Draft to My Trip. The endpoint validates sources, bid rules, dates and conflicts before copying dated sequences into the pilot's schedule. Identical retries preserve existing trips. The UI opens My Trip's inactive list.
- Eight focused tests and the staged pairing JavaScript test passed. Railway deployment `871f91ea-3599-4540-b345-bfec226da990` reached SUCCESS. Public health confirmed `cci-draft-live-2026.11.10.1`. Rollback is `141ab02f-f281-40a6-a871-197e94d70a70`.
- Local backups are in `.backups/20261110T201217Z-draft-to-schedule/`. No schema migration. Production verification used public health. The current schedule model permits one dated occurrence per sequence number.

## 2026-11-10 — Pairing Builder qualification alignment

- Updated `nac_qualifications.py`, `server.py`, `static/overview.css`, README and `tests/test_workflow_fixes.py`. Synced Scheduling's position catalog with Pairing Builder. Held qualifications are selected together and checked against the tier and route tags. An independent tag filter finds AP, including HND trips carrying multiple tags. LT covers LA and EIQ.
- Local and staged workflow tests passed. Railway deployment `141ab02f-f281-40a6-a871-197e94d70a70` reached SUCCESS. Public health confirmed `cci-builder-quals-2026.11.10.1`. Rollback is `3a8e3a47-fabc-4990-a29c-98ec42f09618`.
- Local backups are in `.backups/20261110T180910Z-builder-quals/`. No schema migration. Production verification used public health.

## 2026-11-10 — HND AP and held qualification

- Updated `server.py`, `nac_qualifications.py`, README and `tests/test_workflow_fixes.py`. NAC HND pairings show AP in results and details, including older imports without the tag. A qualification dropdown applies coverage, including LT for LA and EIQ. Saved exact rules retain their semantics. No pack reimport or schema migration.
- Seven focused tests and the staged pairing JavaScript test passed. Railway deployment `3a8e3a47-fabc-4990-a29c-98ec42f09618` reached SUCCESS and public health confirmed `cci-pbs-ap-2026.11.10.1`. Rollback is `8e7868eb-cc1f-4baa-8193-9d34ca0cfdec`. Production verification used public health.
- Restore the affected files from `.backups/20261110T180311Z-pbs-ap/` for local rollback.

## 2026-11-10 — Compact bid results

- Updated `server.py`, `static/overview.css` and README. Criteria counts and the draft collapse by default. Sort and search share a row when space allows.
- Staged workflow tests passed. Chrome fixtures verified expansion and moved the first result up 145 CSS pixels at 390 pixels wide and 179 pixels at 1024 pixels wide. Production verification used public health.
- Railway deployment `8e7868eb-cc1f-4baa-8193-9d34ca0cfdec` reached SUCCESS and served `cci-bid-results-2026.11.10.1`. Rollback target is `768fe3fd-9213-40f8-8da8-b98301724380`. Local backups are in `.backups/20261110T173453Z-compact-bid-results/`. No schema migration.

## 2026-11-10 — Midnight during pairing connections

- Updated `pbs_parser.py` and `tests/test_workflow_fixes.py`. Calendar-day inference walks connected legs and carries forward midnight even when the pack repeats the prior D/A day. Verified LAX 320/I sequences 303092, 303105 and 303112 as day-six releases and 303106 as a day-five release. Six focused tests passed locally and on the staged build.
- Railway deployment `768fe3fd-9213-40f8-8da8-b98301724380` reached SUCCESS and public health returned `cci-pbs-overnight-2026.11.10.1`. Rollback is `763aa011-2c31-4591-bc1b-38a34f5e5627`. Production verification used public health.
- Restore the affected files from `.backups/20261110T173150Z-overnight-connection/` for local rollback. No schema migration or pack reimport.

## 2026-11-10 — Compact EQP variants

- Updated `eqp_codes.py`, `server.py` and `tests/test_workflow_fixes.py` to group compact and slash-delimited division codes under one EQP. Source records were preserved.
- Staged pairing and network tests passed. Railway deployment `763aa011-2c31-4591-bc1b-38a34f5e5627` reached SUCCESS. Public health confirmed `cci-compact-eqp-2026.11.10.1`. Rollback target is `106f8876-9986-4662-9923-da8a9d561418`. Authenticated production UI was not exercised.
- Prior files and notes are in `.backups/20261110T172655Z-compact-eqp/`. Restore those files for local rollback. No schema migration.

## 2026-11-10 — Scheduling EQP and Division

- Updated `server.py`, `network_search.py`, `static/network.js`, README and the pairing and network regression tests. Scheduling groups stored codes into EQP families and offers a separate division filter based on the source code. Source packs and pairing records are unchanged. Network retains the legacy fleet API parameter. Existing browser Network filters reset with the new controls.
- Added `eqp_codes.py` for shared family normalization. It has no prior version. Local and staged workflow and network tests passed. Restore affected files from `.backups/20261110T172045Z-schedule-eqp/` and remove the new module for local rollback. No database migration. Railway deployment reached SUCCESS and public health confirmed the EQP release. See DEPLOYMENT.md for the rollback target and documentation backup.

## 2026-11-10 — Shared workspace styling and fleet browsing

- Updated `server.py`, `static/overview.css`, README and `tests/test_workflow_fixes.py`. Non-flight views share grouped controls, rows, navigation headings and tab styling. Bid cards place the AND/OR connector between cards. Pairing Library can browse fleet families across bases and airlines, with an optional division, trip length, search and sort. Bid Layers retains separate fleet and division scope controls.
- Local and staged workflow checks passed for all 737, international-only and domestic-only browsing, trip length and leg sorting. Chrome checked bid connectors and cross-pack drill-down plus Schedule, Settings, Docs, Messages and Fleet at phone width. Bid editor was also checked at 320 and 1024 pixels. The Flight fixture screenshots were pixel-identical at 390 pixels. Native Safari was not exercised.
- Local backups are in `.backups/20261110T171237Z-ui-consistency/`. Restore affected files for local rollback. No schema migration.
- Deployed to Railway and verified the live version. See DEPLOYMENT.md for release and rollback IDs.

## 2026-11-10 — SwiftUI-style non-flight views

- Updated `static/overview.css` and `server.py` for large navigation titles, grouped surfaces, segmented Schedule and Load Sequence tabs, and consistent pairing filters and bid controls. Refreshed Home and Settings spacing and applied the navigation title style to non-flight views including Messages, Documents, Fleet and Station Clocks. Kept Flight layout and behavior outside the new selectors.
- Headless Chrome fixtures passed at 320, 390 and 1024 CSS pixels across light and dark mode. Pairing Library and Settings were also checked at 390 pixels. The staged Flight Overview screenshots were pixel-identical before and after at 390 pixels. Focused pairing JavaScript and Python workflow tests passed. Native Safari and authenticated production interaction were not exercised.
- Local backups are in `.backups/20261110T170523Z-swiftui-views/`. Restore the affected files to roll back locally. No database migration.

## 2026-11-10 — Pairing release calendar rollover

- Updated `pbs_parser.py`, `server.py`, README and `tests/test_workflow_fixes.py`. Shared trip length now includes the local calendar day of final release. Bid matching, library filtering and draft occupancy use that span. Duty cards label releases that occur on a later calendar day.
- Focused local and staged tests passed for a day-five duty releasing at 01:08 on day six, release just after midnight following a same-day arrival, and westbound clock changes. The parser was also exercised against the November MIA 737/D and 737/I bid packs. The local-day inference uses the published clocks and assumes a timezone change of less than 12 hours across the final leg.
- Restore the affected files from `.backups/20261110T161454Z-pbs-rollover/` for local rollback. No database migration or pack reimport.
- Both changes reached SUCCESS on Railway and the final public health version was verified. See DEPLOYMENT.md for release and rollback IDs. Existing browser draft entries retain their stored end dates.

## 2026-11-10 — Separate PBS division and qualification

- Updated `server.py`, `pbs_parser.py`, README and `tests/test_workflow_fixes.py`. Bid scope now has separate Airline, Base, Fleet and Division controls. Qualification rules support an exact tier and subtier, such as `EIQ > LA`. Existing rule keys retain their previous behavior and are labeled legacy when editing.
- Added the existing production `nac_qualifications.py` catalog to the local workspace. It has no prior local version. Restore the affected files from `.backups/20261110T161326Z-pbs-scope/` and remove that local addition to roll back. No schema migration.
- Focused tests passed locally and on the production baseline. Coverage includes `737/I`, `737/ALL`, `ALL/I`, domestic exclusion and exact subtier matching.

## 2026-11-10 — PBS draft schedule

- Updated `server.py` and README. Bid matches can be placed on a dated draft, removed, and reviewed in start-date order. Qualification rules match sequence tags as well as pack suffixes. The draft uses browser tab storage and blocks overlapping calendar dates. The pilot enters operating dates. No schema or schedule data changes.
- Updated `tests/pairing_search.cjs` for date ranges and overlap checks. Focused server and client checks passed locally and on the isolated production baseline. Authenticated staged schedule render, inline JavaScript syntax, date pattern and health marker checks passed.
- Local pre-change copies, including deployment notes, are in `.backups/20261110T145126Z-pbs-draft/`. Restore those files to revert the draft locally. The preceding entry covers the underlying rules and filters.
- Railway deployment `0dd55fb3-9319-4ff0-bec9-df6b4e31074d` reached SUCCESS and public health returned `cci-pbs-draft-2026.11.10.1`. Rollback and scope are in DEPLOYMENT.md.

## 2026-11-10 — Pairing filters and bid alternatives

- Updated `server.py` and the README to add exact trip-length filtering, total-leg sorting and visible pack identity. Bid rules support division/operator and fleet qualification codes, inclusive minute-level time cutoffs and AND/OR alternatives. Saved criteria without separators use AND. No database migration.
- Extended `tests/test_workflow_fixes.py` and `tests/pairing_search.cjs`. The focused tests passed for a qualified fleet path, trip-length filtering, leg sorting, preview and saved-result parity, and overlapping alternatives. Rendered schedule JavaScript passed syntax checks. Visual layout was not checked in a browser. The separate pairing upload check stopped at its existing launcher assertion for `fleet_catalog.py`.
- To roll back locally, restore the five affected files from `.backups/20261110T144745Z-pairing-bids/`. Bids saved with OR require this version to preserve their matching behavior.

## 2026-11-10 — Pairing upload timetable sync

- Updated the uploader, launcher, server, schedule source and model to validate and save the timetable workbook with the pairing batch. Updated README workflow. Local source backups are in `.backups/workbook-sync-GVgkpa/`. Restore those files to revert locally.
- Isolated production-baseline startup and authenticated upload tests passed. Production deployment requires a consistent database backup before the new workbook table is created.

## 2026-11-09 — Bulk bid pack replacement

Updated server and uploader. Backup .backups/pbs-batch-replace-46BOfs. Python compilation passed.

## 2026-11-06 — FFD undo deployed

- Railway deployment `b48bb091-7023-4bc6-a6d0-0abdc52ba4ed` reports SUCCESS; public health confirms ok and `cci-unsign-ffd-2026.11.06.1`. Rollback: `bc7b555e-4660-440b-9618-330834195bee`.
- Scoped stage `/private/tmp/cci-unsign-ffd-20261106` adds the Unsign action without unrelated workspace changes. Open the affected flight → Preflight Docs → FFD → Unsign. No production signature or NC279 record was changed automatically.
- Validation: 13 focused tests passed locally and in stage; rendered JavaScript syntax, release-sync regression and simulated undo/cancel/cache/reload behavior passed. Live health/version verified; authenticated production undo and physical-device UI remain untested.
- Source/docs backups: `.backups/20261106T122240Z-unsign-ffd/`; prior changelog and deployment notes: `.backups/20261106T122611Z-unsign-ffd-validation/`. New regression file has no prior version. No migration. Restore source backups preserving later edits, or redeploy rollback target.

## 2026-11-06 — Undo a mistaken FFD signature

- `server.py` adds an owned-flight POST `/unsign-ffd` action and Unsign links in both rendered and newly signed FFD rows. Clears FFD signature, first-sign time, source/packet and current aircraft acceptance. Preserves eFlight Plan signature, acceptance ledger and SignatureLog. Recalculates only the affected duty day's anchor from surviving signatures, clearing it when none remain. Reload invalidates stale release availability.
- README documents the correction workflow. New `tests/test_unsign_ffd.py` covers repeat undo, duty-day recalculation, retained signatures/audit and other-account isolation; no prior backup applies to this new file.
- Existing source/docs backed up at `.backups/20261106T122240Z-unsign-ffd/`; `.backups/` is Git-ignored. No migration or direct production data edit. Roll back source from these backups while preserving later edits.
- Validation: 13 focused Python tests passed both locally and in the scoped deployment stage; release-sync JavaScript regression and rendered template JavaScript syntax passed. No authenticated production flight was cleared during testing.
- Scoped stage `/private/tmp/cci-unsign-ffd-20261106` derives from running deployment `bc7b555e-4660-440b-9618-330834195bee`, with only this task's server changes, release marker and focused test files overlaid. Stage prior server/marker backed up under its `.backups/20261106-unsign-ffd/`. Deployment verified in the entry above.

## 2026-11-05 — Free manual disruption selection deployed

- Railway deployment `bc7b555e-4660-440b-9618-330834195bee` reports SUCCESS; public health confirms ok / `cci-manual-pick-2026.11.05.1`. Rollback: `03a6893a-7dd8-4e5d-b9c6-c1409d8e7aa9`. Scoped new stage `/private/tmp/cci-manual-recovery-20261105` derives from that verified release, overlays pairing_edit.py and only this change’s server diff, release marker and tests.
- Manual choices retain flights despite delay, duty, block or sit planning issues; warnings are displayed and retained through preview/acceptance. Automatic recommendations retain strict validation. After-rest choices still place departures after minimum rest; station/source/cancellation and return-to-base checks remain.
- Validation: 30 recovery and 11 rebuild tests passed locally and in staging. Browser regression confirms a warned flight remains clickable and sends its 150-minute delay; API integration verifies the over-cap/duty-warning option, preview and accepted sequence retain matching clocks and warnings. Template JavaScript and startup/health passed. No production reassignment was accepted for testing; physical-device interaction remains unverified.
- Included latest saved shared workbook, SHA-256 `75111a302e986cda7cfa6e1f331cf17e8e5a5d516433dc13b5705c6f65d50bc2`; both NAC 737 and Airbus network loads passed, LGA–MSY remains 321R. Workbook was copied without edits. No database changes or historical trip rewrite.
- Source/docs/test backups in earlier manual-recovery entry; additional recovery and browser-test backups under `.backups/*-manual-recovery-tests/`. No new project files. Prior changelog and deployment notes: `.backups/20261105T201713Z-manual-recovery-deployed/`. Restore backups or redeploy rollback target while preserving later edits.

## 2026-11-05 — Make manual disruption flight selection independent of planning gates

- `pairing_edit.py` adds a separate manual mode: all non-canceled source flights from the current station are selectable, with adjusted departure/arrival times and warnings for planning-limit overruns. Over-90-minute holds can be manually selected; automatic recovery remains strict. Preview and acceptance use the same mode and preserve warning metadata.
- `server.py` enables manual mode only for manual options/replay/acceptance and displays warnings in options, selected trail and final review. Source-flight matching, station continuity, canceled-flight exclusion and return to base remain enforced. README describes daily occurrence handling and preserved minimum rest for after-rest choices.
- Changed source/docs and recovery tests have prior versions at `.backups/20261105T201303Z-manual-recovery/`. No new project files or database changes. Restore backups or redeploy prior release to roll back, preserving later edits. Validation/deployment pending.

## 2026-11-05 — Recovery connection holds deployed

- Deployment `03a6893a-7dd8-4e5d-b9c6-c1409d8e7aa9` completed; public health returns ok / `cci-recovery-hold-2026.11.05.2`. Supersedes intermediate `b8dafac2-0c45-47be-a214-7ea850c34c28`. Rollback target `e43fa7a7-7145-4b9c-91c8-390f62f1de31`.
- Scoped final stage `/private/tmp/cci-recovery-holds-final-20261105` is based on the prior verified recovery release, with pairing_edit.py, the scoped server diff, tests and release marker. Includes the newer saved root workbook (SHA-256 `923638b38428f13b77b828b0dff1537bdc1e5f9942600479307197942addef69`) found during preflight. Both 737 and Airbus recovery networks loaded successfully; LGA–MSY remains 321R. No workbook edits performed in this implementation.
- Validation: 28 recovery tests and 11 rebuild tests passed locally and in staging; disruption-controls JavaScript and template syntax checks passed. Tests cover a negative 20-minute MIA connection requiring a 50-minute hold, normal turns, conditional 30-minute turns at the 90-minute boundary, over-cap rejection, midnight, automatic routing, acceptance persistence and already-delayed flights. Published departures remain the delay baseline; estimates cannot reset the cap.
- No production reassignment accepted, no historical trips rewritten and no database migration. User’s complete SLC–PHL–BOS / BOS–MIA–SXM–MIA itinerary was not replayed against their account; normal duty/block/rest limits still apply. Standalone Schedule delay authorization retains its existing 15-minute cap.
- Source/test/workflow backups recorded in prior entry; additional snapshots under `.backups/*-recovery-auto-hold-tests/`, `*-recovery-hold-baseline/` and `*-hold-stage-workbook/`. Previous versions of this log and deployment notes: `.backups/20261105T194720Z-recovery-hold-deployed/`. Restore those backups or redeploy the rollback target while preserving subsequent changes.

## 2026-11-05 — Allow flagged recovery connection holds up to 90 minutes

- `pairing_edit.py` offers minimum-required connection holds on planned and alternate flights, up to 90 minutes per departure. Uses normal operational turn first, falling back to 30 minutes only when needed to stay within that cap. Carries adjusted arrival times, hold minutes and reduced-turn flags through manual picks, cascade, automatic route search, replay and accepted sequences. Duty/block/rest/cancellation constraints remain enforced.
- `server.py` passes delay picks and flags holds/reduced turns in options, route/cascade previews, selected trail and final review. Standalone Schedule departure-delay authorization remains capped at 15 minutes. Updated README and recovery tests.
- Original source/docs/test backups: `/Users/tobygibbons/Downloads/fos-backend/.backups/20261105T194127Z-recovery-90min/`; intermediate versions: `.backups/20261105T194238Z-recovery-hold-tests/`. No new project files or database migration. Restore backups while preserving later edits to roll back. Validation and deployment pending.

## 2026-11-05 — Disruption recovery fix deployed

- Railway deployment `e43fa7a7-7145-4b9c-91c8-390f62f1de31` reached SUCCESS; public health confirms ok / `cci-recovery-2026.11.05.1`. Rollback: `ccc4ea10-8ee4-4945-b19d-8672b6f09b6a`.
- New stage `/private/tmp/cci-recovery-empty-20261105` copies the verified workbook release and overlays only `pairing_engine.py`, the release label and regression test. Workbook unchanged. Runtime skips flight directions only when departure, arrival and block are all blank; malformed partial schedules still fail validation.
- Validation: 6 master-schedule, 25 recovery-route and 11 rebuild tests passed. Isolated staged recover-step replay with real workbook and synthetic NAC 737/I pairing returned HTTP 200. Staged startup/health passed. Live user disruption was not replayed or accepted during verification. No database migration or production trip mutation. Existing unrelated airports.json unclosed-file ResourceWarning remains.
- Previous documentation in `.backups/20261105T193448Z-recovery-empty-deployed/`; original source/test/workflow backups are in the earlier implementation entry. Restore those files or redeploy the rollback target, preserving subsequent edits.

## 2026-11-05 — Prevent blank planning routes from crashing disruption search

- Production recover-step traceback identified unscheduled NAC 737/I flight 914 MIA–BOG as the cause. `pairing_engine.py` now skips a direction only when departure, arrival and block are all blank. Partial/malformed schedules still raise validation errors. No times are invented or workbook values changed.
- Updated `tests/test_master_schedule_times.py` and `README.md`. Prior versions of these files and this log: `.backups/20261105T193234Z-unscheduled-recovery/`. No new project files or database changes. Restore backups to roll back, preserving later edits. Validation/deployment pending.

## 2026-11-05 — Shared workbook deployment verified

- Railway deployment `ccc4ea10-8ee4-4945-b19d-8672b6f09b6a` reached SUCCESS; public `/health` returned ok and exact version `cci-workbook-2026.11.05.1`. The initial rollout `6c381da5-b270-492a-ad08-f285f84a06dc` had an overlong release label and is superseded. Rollback: `2675f301-3018-4a4a-9426-df87f77c235c`.
- Deployed current root workbook (SHA-256 `0837a109da7eae32ac02efb913b101b8059b6d61de12593fff3d3ba44dafd992`). Isolated staged Network search confirms LGA–MSY 3968 is 320/D / 321R, replacing the prior deployed workbook’s 737/D / 738K. Canonical readers are unchanged from production. Startup/health preflight passed with exact final label.
- Pairing launcher defaults to deploying the workbook/app before pack upload. No pairing reimport, database migration or existing trip mutation performed. Authenticated live Network results were not exercised; remote SSH inspection was unavailable because no SSH identity is configured.
- Previous documentation: `.backups/20261105T190855Z-workbook-pairings-deployed/`. Marker prior version is in `.backups/20261105T190715Z-workbook-release-label/`; local source backups are recorded in the earlier workflow entry.

## 2026-11-05 — Deploy shared workbook with pairing workflow

- Prepared `/private/tmp/cci-workbook-pairings-20261105` from the verified production reserve-fuel bundle, overlaying only the canonical root workbook, pairing launcher and release marker `cci-workbook-pairings-2026.11.05.1`. Runtime readers are identical to production. LGA–MSY remains 320/D / 321R. No database changes or pairing reimport.
- Local launcher now defaults to workbook/app deployment before pack import. Deployment pending; rollback target `2675f301-3018-4a4a-9426-df87f77c235c`. Prior documentation: `.backups/20261105T190526Z-workbook-pairings-deploy/`. Stage is new; source backups recorded above.

## 2026-11-05 — Send the shared workbook with pairing uploads by default

- Restored `NAC SMART ROUTES.xlsx` exactly from the backup preceding the earlier 738 correction: LGA–MSY is correctly 320/D / 321R per user clarification.
- `upload_pairings.command` now defaults to option 2: deploy the current root workbook and app, wait for health, then import pairing packs. Explicit option 1 retains pack-only upload. This uses the existing deployment flow; no new schedule store or database migration.
- Updated `README.md` workflow and `tests/test_pairing_upload.py`. Backups of all five changed files: `.backups/20261105T190409Z-pairings-with-workbook/`; no new project files. Restore these versions to roll back while preserving later edits.
- Validation: launcher shell syntax and upload bundle assertions passed; all 3 master-workbook and 6 Network tests passed. Direct Network check reports LGA–MSY 320/D / 321R; restored workbook is byte-identical to its original backup. Validation-log prior version: `.backups/20261105T190423Z-pairing-upload-validation/CHANGELOG.md`. Production deployment was not run; launcher deployment still includes app code, and imported PBS snapshots are not rewritten from workbook data.

## 2026-11-05 — Align LGA–MSY with the requested Boeing 738 assignment

- Corrected `NAC SMART ROUTES.xlsx`, Smart Routes B1100/C1100, from 320/D / 321R to 737/D / 738 for flights 3968/3969, per user instruction. Network and pairing generation already share `schedule_source.py`; no alternate data source or override was added.
- `README.md` clarifies that pairing-only imports do not upload the workbook and that exported PBS packs must be regenerated to reflect changed assignments. Existing imported trips/packs remain published snapshots.
- Prior workbook, README and changelog: `.backups/20261105T190235Z-lga-msy-workbook/`. No new project files or database changes. Restore these backups to roll back; preserve later edits.
- Validation: 3 master-workbook and 6 Network tests passed. Direct checks verified both Network directions and pairing-engine legs report 737/D / 738. ZIP comparison verified only the two specified cells changed; every other workbook part and cached formula value is preserved. No formula recalculation was performed because no formula or schedule-time input changed.
- Local correction only; production workbook deployment and regeneration of existing PBS exports have not been performed.

## 2026-11-05 — Verify Boeing reserve-fuel correction in production

- Public health reports ok/`cci-boeing-resv-2026.11.05.1` for deployment `2675f301-3018-4a4a-9426-df87f77c235c`. Rollback target `c8a2ac81-b7c7-426c-ba26-6c7030b78bbb`.
- Refresh the packet to obtain Boeing reserves as alternate plus final reserve fuel. For supplied flight 3019 the components total 7,177 lb. Existing cached snapshots are corrected on read. Authenticated production packet content remains unverified.
- Prior changelog and deployment notes are in `.backups/20261105T182731Z-boeing-reserves-deployed/`. Source backups and twelve passing focused tests are recorded in the implementation entry. No database migration.

## 2026-11-05 — Correct Boeing FMC reserve fuel

- `fmc_uplink.py` computes Boeing `performance.reservesLbs` as alternate fuel plus final reserve fuel, excluding contingency. Preserves `finalReserveFuelLbs`, adds a readable label and exports aircraftType. Existing cached snapshots are normalized on read using their stored aircraft identity without double addition or cache mutation.
- Updated `tests/test_fmc_uplink.py` and `README.md`. No new project files. Backups are in `.backups/20261105T182416Z-boeing-reserves/`. Restore those files to roll back locally while preserving subsequent edits. No database migration.
- Five FMC tests and seven DECS tests passed locally and in staging. The supplied flight 3019 packet components yield 3,772 + 3,405 = 7,177 lb. Tests include a nonzero contingency amount and repeated/legacy cached reads. Production verification pending.

## 2026-11-05 — Verify the wind/atmosphere uplink rollout

- Railway deployment `c8a2ac81-b7c7-426c-ba26-6c7030b78bbb` reached SUCCESS. Public health reports ok/`cci-wind-uplink-2026.11.05.1`. Rollback target `98abb848-d6f1-4790-97bd-3c5f3f0dd85a`.
- Regenerate the release, then refresh the aircraft packet. Read `fmcUplink.winds.waypointProfiles`, `alternateWaypointProfiles` and `fmcUplink.atmosphere`. Older caches lack the new fields until regeneration. Staged replay/test results are in the implementation entry. Authenticated production release generation and packet viewing remain unverified.
- Prior log and deployment notes are in `.backups/20261105T181902Z-weather-uplink-deployed/`. No database migration.

## 2026-11-05 — Export complete available release wind and temperature profiles

- `fmc_uplink.py` adds normalized primary/alternate waypoint profiles with altitude levels, true winds, OAT, ISA deviation, tropopause and source shear value. Atmosphere includes available airport METAR/TAF reports, elevations, takeoff/landing conditions and route-average data. Existing route and winds.navlog fields remain available. Missing data stays null or an empty list.
- `decs_xml.py` supplies readable waypoint/level/airport/condition element names. Updated `tests/test_fmc_uplink.py` and `README.md`. No new workspace files. Backups are in `.backups/20261105T181455Z-weather-uplink/`.
- The production baseline lacked the locally existing FMC snapshot wiring. The stage adds the local `server.py` build_fmc_uplink release hook and `aircraft_exchange.py` released snapshot/view hook, plus the FMC module. Only those portions of the existing local logic are overlaid. Original deployed server/exchange files are backed up under `.backups/20261105T181455Z-weather-uplink/deployed-baseline/`.
- Four staged FMC tests and seven staged DECS tests passed. The supplied KSNA XML replay verified 30 primary profiles / 300 altitude levels, 12 alternate fixes without extra levels, three airport reports, altimeter units and parseable XML. Source shear units and performance-wind direction reference are unspecified and labeled accordingly.
- Regenerate the release for the new data. Existing caches are not supplemented with a newer live OFP. No database migration. Restore backed-up workspace files to revert locally; preserve later edits. Production verification pending.

## 2026-11-05 — Verify the restored CG target rollout

- Public production health reports ok/`cci-packet-cg-2026.11.05.1` for Railway deployment `98abb848-d6f1-4790-97bd-3c5f3f0dd85a`. Rollback target `0aa77cc2-b31d-4864-99d0-94ee907d3635`.
- Refresh the packet. WebACARS can read `takeoffData.balance.cgTarget` and its explicit basis/units. The KSNA replay target is TOW 18.2% MAC. Authenticated production packet viewing remains unverified.
- Prior log and deployment notes are in `.backups/20261105T181157Z-packet-cg-deployed/`. Source backup and validation results are recorded in the implementation entry.

## 2026-11-05 — Restore the CG target to the normalized performance packet

- `takeoff_payload.py` exposes `balance.cgTarget` with value, PERCENT_MAC units and explicit TOW/ZFW basis, planned TOW/ZFW CG and trim. Current configurations also carry takeoffCgPercentMac. The raw-debug removal had inadvertently hidden CG values. Older stored TPS values are used where available. Newly captured ZFW display values support the Airbus target basis.
- Updated `tests/test_takeoff_contract.py` and `README.md`. Backups are in `.backups/20261105T180910Z-packet-cg-target/`. No new project files or database migration. Restore those files to roll back, preserving later edits.
- Twenty-two takeoff tests passed locally and in staging. The supplied KSNA XML replay exports cgTarget 18.2% MAC on a TOW basis. Trim is absent in this replay and is represented as null. Production verification pending.

## 2026-11-05 — Verify the reorganized performance packet rollout

- Railway deployment `0aa77cc2-b31d-4864-99d0-94ee907d3635` reached SUCCESS and public health reports ok/`cci-perf-packet-2026.11.05.1`. Rollback target `baead743-e739-47f7-a421-a19643c86fdd`.
- Refresh DECS Packet for the cleaned public format. Regenerate TPS/release data to populate all new reference scenarios, airport-analysis estimates and known intersections. The supplied KSNA replay and staged tests are recorded in the implementation entry. Authenticated production packet viewing remains unverified.
- Previous changelog and deployment notes are in `.backups/20261105T180550Z-performance-packet-deployed/`. No database migration.

## 2026-11-05 — Organize the DECS performance packet by departure and scenario

- `takeoff_payload.py` replaces public SimBrief/calculation-debug dumps with labeled full-length and intersection departure groups, available length, units, conditions and weights. Existing current-TPS configuration fields remain usable. Separate reference scenarios cover dispatch solutions, dry/wet calm-wind weight brackets (including unavailable rows), computed alternate flap choices and airport-analysis estimates. Known taxiway departures without calculations have explicit status. Source-only data is labeled as reference. N1 and EPR have distinct parameter labels.
- `write_tps_section.py` captures each airport-analysis temperature/bleed-or-APU/improved row for normalized export. `decs_xml.py` labels scenario list elements. Updated `tests/test_takeoff_contract.py`, `tests/test_b737_sfp_bump.py` and `README.md`. No new project files. Earlier source backups in `.backups/20261105T175846Z-performance-packet/` and `.backups/20261105T180229Z-packet-analysis/`.
- Staged 21 takeoff tests passed; staged 737 suite ran 31 tests with 30 passing and one plugin-only skip. Seven local DECS and three FMC tests passed. Workspace 737 suite ran 45 tests with 44 passing and one skip. The supplied KSNA XML replay exports four full-length runways, dry/wet brackets, airport-analysis estimates and intersections E/F/J/K, with no public raw source/debug dump. XML parses successfully.
- Existing caches are reformatted at read time. New scenario details require TPS regeneration. No new performance calculations are made for uncalculated intersections. No database migration. Restore the backed-up files to roll back while preserving subsequent edits. Production verification pending.

## 2026-11-05 — Verify the AOM ATOW correction in production

- Public health reports ok/`cci-737-bump-2026.11.05.5` for rollout `baead743-e739-47f7-a421-a19643c86fdd`. Rollback source is the verified `8446f652-ee52-4340-b300-0fdff4e0dc17` bundle (version .3). The intermediate .4 rollout is superseded.
- The staged KSNA replay shows PTOW 149.4, STD/N/A and 20R MAX-SPCL runway MTOW 151.5. Regenerate the TPS and packet. Authenticated production flight output remains unverified. Source backups and focused-test results are recorded in the implementation entry. Previous notes/log are in `.backups/20261105T175620Z-737-aom-deployed/`.

## 2026-11-05 — Apply the supplied 737 AOM ATOW definition

- The supplied KSNA XML replay exposed a wind-handling error in the bump limit. `write_tps_section.py` now applies the 1,000 lb bump estimate to the wind-adjusted source limit when wind applies to that runway. For 20R, 150,536 lb plus 1,000 lb displays as runway MTOW 151.5.
- The user supplied the AOM definition of ATOW as PTOW plus 2,000 lb for assumed-temperature calculations, with STD N/A replacing ATOW when MAX/TOGA is required on all runways. Removed runway/structural/landing capping of the 737 assumed weight and reused the existing STD/N/A layout when all rows require full thrust. The exported display value is N/A. Runway limits remain separately calculated.
- `tests/test_b737_sfp_bump.py` checks the wind-adjusted bump limit and STD/N/A display. Final staged 737 suite ran 31 cases with 30 passing and one plugin-only skip. Replayed the supplied KSNA XML and verified PTOW 149.4, STD/N/A, 20R MTOW 151.5 and MAX-SPCL N1 102.0. Production verification pending.
- Source/test/log backups are in `.backups/20261105T175057Z-737-bump-wind/` and `.backups/20261105T175422Z-737-aom-std-na/`. Updated `README.md`. Restore the earlier snapshots to revert, preserving subsequent edits. No database migration.

## 2026-11-05 — Verify final SFP bump and ODM N1 deployment

- Railway rollout `8446f652-ee52-4340-b300-0fdff4e0dc17` reached SUCCESS. Public health reports ok/`cci-737-bump-2026.11.05.3`. The scoped stage overlays the previously deployed bump package with the shared 737 renderer wrapper and supplied 27K N1 grid/bleed correction. Rollback target `633e389d-da72-4eee-ac74-f2119effa606`.
- All 276 published table cells match the supplied PDF. Final staged tests ran 30 cases with 29 passing and one plugin-only skip. Local 44-case 737 suite had 43 passing and one skip. Regenerate the KSNA–KAUS TPS and DECS packet for the user's live test. Authenticated live generation remains unverified.
- Prior log and deployment notes are in `.backups/20261105T174510Z-737-27k-deployed/`. Source backups and the 737-900ER-to-737-800-SFP simulator adaptation are recorded in the implementation entries. No database migration.

## 2026-11-05 — Write the supplied ODM 27K N1 data

- `boeing_737_thrust_tables.py` replaces the 27K full-thrust grid with all 23 temperature rows and 12 published altitude columns from supplied B737-900ER ODM page 4-4 (10 Sep 2013, CFM56-7B27B1), plus its altitude-specific packs-off adjustments. The legacy -2000 ft matrix slot repeats the -1000 ft endpoint. `SPEEDOTHER.py` reads that grid for 27K, interpolates bleed adjustment and preserves published N1 above 101.5. The 27K lookup clamps below -1000 ft. The user's 737-800 SFP simulator policy applies this 737-900ER grid to bump.
- `tests/test_b737_n1.py` checks published samples, packs-off increments and the lower endpoint. Updated `README.md`. Backups are in `.backups/20261105T174140Z-737-27k-odm/`; restore those files to revert the table change. No new project files in this step.
- Workspace 737 suite ran 44 tests with 43 passing and one plugin-only skip. Final staged suite ran 30 tests with 29 passing and one plugin-only skip. The wrapper replay also verified flight 831's 24K/flaps 01 row. Deployment verification pending.

## 2026-11-05 — 737 bump rollout and supplied 27K table check

- Production health reports `cci-737-bump-2026.11.05.1` on rollout `633e389d-da72-4eee-ac74-f2119effa606`. Rollback target `3259cd1e-8723-457e-a219-f9a47abbd405`.
- A full OFP replay exposed a duplicate 737 TPS renderer in `write_tlr_section.py`. Local and staged code now delegate B738/B38M to the shared renderer. The staged flight 831 replay shows a 24K header, flaps 01 and N1 95.0. This follow-up is pending deployment. Backup of the wrapper is in `.backups/20261105T172825Z-737-sfp-bump/`.
- The supplied 737-900ER ODM page 4-4 specifies a different CFM56-7B27B1 full-thrust grid from the simulator's current 27K grid. At 25 C and sea level it gives 102.0 packs on and a +0.8 packs-off adjustment. Current software clips N1 to 101.5. Requested clarification of the user's desired normalization before altering the 27K grid or ceiling.
- A deployment command run from the staging folder accidentally created a separate temporary Railway project. The command was cancelled and Railway accepted deletion of that exact temporary project. The intended production project remains linked from the workspace. Prior log/notes at `.backups/20261105T174006Z-737-bump-status/`.

## 2026-11-05 — Add the 737-800 SFP bump policy and runway-specific N1

- Updated `write_tps_section.py` so the planned runway selects the header rating and each runway selects its own 26/24/22K N1 schedule at pressure altitude. SFP identification uses the 737-800 aircraft name. Bump is 27K full thrust with no assumed temperature, used at MAX-SPCL airports or when no displayed standard configuration supports PTOW. The operator's 1,000 lb takeoff/climb estimate is capped by structural and landing limits and carried into the analysis table. The fallback search considers displayed runway configurations.
- New `b737_thrust_policy.py` centralizes rating normalization and bump credit. New `tests/test_b737_sfp_bump.py` exercises planned-runway selection, per-row N1, special-airport bump, normal-solution priority, structural capping and the public packet. These new files have no prior version. `takeoff_payload.py` exports bump mode, rating, N1, assumed temperature and weight credit. Updated `README.md` with the workflow.
- Existing files backed up in `.backups/20261105T172825Z-737-sfp-bump/`. Restore those files and remove the two new files to roll back locally. No database migration. The weight credit is the user's simulator estimate.
- Validation before final ATOW adjustment passed 39 existing 737 tests (one plugin-only skip) and 20 takeoff/packet tests. After adjustment, the staged bundle ran 29 focused tests with 28 passing and one plugin-only skip. Production rollout pending.

## 2026-11-04 — Deploy the 737 mixed-bracket fix

- Railway deployment `3259cd1e-8723-457e-a219-f9a47abbd405` serves `cci-737-brackets-2026.11.04.1` and public health reports ok. Rollback target `b535e8ef-272c-4ce0-892d-62e92d01ca9a`. The isolated bundle overlays the parser, TPS renderer, regression test and release marker.
- Staging ran 25 focused tests with 24 passing and one plugin-only skip. The staged replay renders 08R with flaps 01. Regenerate cached TPS output. Authenticated production flight generation remains unverified.
- Prior deployment notes and changelog are in `.backups/20261105T013933Z-737-brackets-deployed/`. Source backups are recorded in the implementation entry.

## 2026-11-04 — Keep the supplied 737 row when TLR brackets change configuration

- `calm_wind_tlr.py` and `write_tps_section.py` use the structured runway record when the 737 calm-wind brackets differ in flap or thrust/bleed configuration. `tests/test_b737_tps_rounding.py` covers the mixed bracket.
- Replayed the supplied OFP locally. Runway 08R renders flaps 01, 155/156/162 and 31C. The focused suite ran 39 tests with 38 passing and one plugin-only skip. Production rollout remains pending.
- Restore the four affected files from `.backups/20261105T013613Z-737-tlr-brackets/` to roll back.

## 2026-11-04 — Deploy the 737 TLR parser fix

- Railway deployment `b535e8ef-272c-4ce0-892d-62e92d01ca9a` serves `cci-737-tlr-2026.11.04.1` with public health reporting ok. The isolated bundle overlays `calm_wind_tlr.py`, its regression test and the release marker on the previous production bundle. Rollback target `c5d8b861-a88a-49be-867d-ace2e427b675`.
- Staging ran 24 focused tests with 23 passing and one plugin-only skip. Regenerate the affected CCI TPS to replace cached output. Authenticated replay of the reported flight is unverified.
- Prior deployment notes and changelog are in `.backups/20261105T013215Z-737-tlr-deployed/`. Parser and test backups are recorded in the implementation entry.

## 2026-11-04 — Preserve supplied 737 flap settings in CCI TPS

- `calm_wind_tlr.py` accepts TLR limit labels such as STRUCT and CLIMB and closes calm-wind tables at the next section header. This lets CCI use the supplied calm-wind flap and speed data where its existing rebase applies.
- `tests/test_b737_tps_rounding.py` covers flap 1 with a structural limit and a following wind-additive table. The 737 suite ran 38 tests with 37 passing and one staged-plugin test skipped. The reported live release was unavailable for replay. This change supplies no new runway performance calculation and has not been deployed.
- Prior versions of both files and this log are in `.backups/20261105T013015Z-737-tlr/`. Restore those copies to roll back.

## 2026-11-04 — Fit OFP names and align the W&B station header

- `MASTERLOG.py` fits complete supplied fix names on the TO row while keeping distinct identifiers on their own row and preserving the step-marker layout. `write_tps_section.py` uses centered station columns for the W&B header, with a gutter between pressure altitude and flight/date. `tests/test_release_reference_layout.py` verifies a long fix name without an identifier stays on one line.
- Twelve local PDF and layout tests and 22 staged layout and pairing tests passed. Rendered and inspected a navlog and the BOG station header using pressure altitude 8034 and flight/date 963/4. Production flight PDFs and the authenticated itinerary were not exercised.
- Staged the PDF fixes and the prior CCI repair on the current cancellation release at `/private/tmp/cci-ofp-pairing.edgoX0`. The stage is new. Source and documentation backups are in `.backups/20261104T190908Z-ofp-layout/`, with the earlier server backup in `.backups/20261104T190604Z-cci-repaired-pairing/`. Railway reached SUCCESS and public health returned the expected release version. See `DEPLOYMENT.md` for the rollout and rollback details.

## 2026-11-04 — Show the active repaired pairing in CCI

- Updated `server.py` so Overview on a retained flight uses the active repair for sequence labels, leg navigation and the MOT log. Accept Reassignment now opens Schedule to refresh the trip display. Documented the workflow in `README.md`.
- All 16 FDP history and pairing rebuild unit tests passed, along with the disruption client check. The live account and its specific itinerary were not verified. Restore `server.py`, `README.md` and `CHANGELOG.md` from `.backups/20261104T190604Z-cci-repaired-pairing/` to roll back.

## 2026-11-04 — Match MAX 8 fan animation on both engines

- Updated objects/B38M_cfm_Leap1B_L.obj and objects/B38M_cfm_Leap1B_R.obj in the T7 and local X-Plane 115 Boeing 737-8 Max RTE2 TEST copies. Both now use per-engine N1 for visibility and matching two-sided fan rendering. Blades remain visible below 40% N1 and recede behind the blur mesh from 40% to 46%.
- Restore the original objects from .backups/20261104T175214161108Z/T7/ and .backups/20261104T175214161108Z/local/ to roll back. Changelog backup is at .backups/20261104T175222019509Z/CHANGELOG.md.
- Verified original hashes, installed file contents, and unchanged texture references, vertex/index data and draw ranges. Visual appearance and transition smoothness still need an in-simulator check after reloading the aircraft.

## 2026-11-04 — Add the Midwestern release format

- Added `MASTERLOG_Midwestern.py` and registered it in `release_engine.py` and `server.py`. Updated `README.md` and this log. The new module has no prior version. Restore existing files from `.backups/20261104T164329Z-midwestern/` and remove the new module to roll back.
- The supplied OFP XML generated a full release and companion W&B through the normal release engine. Verified planned Zulu and local arrival and block fuel in extracted text, and reviewed rendered images of all three new pages. Remote SimBrief charts were unavailable during the local run.
- The Delta-style formatting covers the acknowledgement, captain copy, and fuel plan. Later pages retain shared FOS layouts. Production deployment and authenticated Settings verification are pending.

## 2026-11-04 — Deploy same-date cancellation recovery

- Production health confirmed `cci-cancel-day-2026.11.04.1` on deployment `a38d8e26-2965-487d-82a9-7f0d65234619`. Overlaid the cancellation changes in `server.py` and `pairing_edit.py` and a staged release marker. Rollback target `72994791-8ef2-46cf-ae89-482ee4049ed7`. Documentation backups at `.backups/20261104T162937Z-cancel-deployed/`.
- 24 recovery tests and the client check passed in staging. The Phoenix route-order assertion failed identically on the previous package. Reload and run the cancellation search again. Authenticated trip results remain unverified.

## 2026-11-04 — Deploy Aircraft icon and OOOI editor fixes

- Production health confirmed `cci-oooi-icon-2026.11.04.1` on Railway deployment `72994791-8ef2-46cf-ae89-482ee4049ed7`. Staged `server.py`, `aircraft_exchange.py`, `static/overview.css` and the release marker overlay the release-sync package. Rollback target `2fa9ed5a-ac55-481b-9711-b401535350ee`. Documentation backup `.backups/20261104T162544Z-oooi-icon-deployed/`.
- Sixteen backend tests and four client checks passed in the production package. Reload MobileCCI for the compact editor, four-digit UTC entry, local preview, arrival guard and fixed chevron. Authenticated browser visuals and live OOOI editing remain unverified.

## 2026-11-04 — Deploy release PDF revision sync

- Production health reported ok and `cci-release-sync-2026.11.04.1` for Railway rollout `2fa9ed5a-ac55-481b-9711-b401535350ee`. The release package overlays the scoped `server.py` sync change and a release marker on the previous production build. Rollback target `e5ebfd64-37a7-4087-b41e-b684601f1fbd`. Documentation backups at `.backups/20261104T162156Z-release-sync-deployed/`.
- The release-sync client test passed in staging. The native release client test passed in the workspace and could not run in staging because the production package lacks its standalone builder fixture. Live authenticated cross-device verification is pending. Reload existing MobileCCI tabs to start the new revision checks.

## 2026-11-04 — Keep open release viewers on the saved revision

- Updated `server.py`, `tests/release_sync.cjs`, and this log. Visible release viewers check the saved revision every 15 seconds and refresh open release tabs from one response. The revision label follows the downloaded snapshot. Restore from `.backups/20261104T161935Z-release-view-sync/` to roll back.
- Release sync and native release client checks passed. This covers revision consistency within one MobileCCI deployment. Live cross-device validation and deployment are pending.

## 2026-11-04 — Size the Aircraft details chevron

- Updated `server.py` and this log. The Aircraft details button now centers its label and explicitly sizes the decorative chevron to 16 by 16 pixels. Restore from `.backups/20261104T161828Z-aircraft-chevron/` to roll back.
- Fleet navigation and scoped whitespace checks passed. Browser verification and deployment are pending.

## 2026-11-04 — Keep cancellation availability on the flight date

- Updated `server.py`, `pairing_edit.py`, `tests/test_recovery_routes.py`, and this log. Recovery preview and manual acceptance interpret cancellation availability on the cancelled leg’s local date and respect the preceding kept arrival. Restore from `.backups/20261104T161635Z-cancel-availability/` to roll back.
- The 20:00 MIA / 21:09 cancellation regression and 23 other recovery tests passed. The fleet qualification test could not load the master workbook because flight 919 lacks valid saved schedule values. The disruption client check passed. Production and the live trip were not changed.

## 2026-11-04 — Simplify the OOOI editor

- Updated `server.py`, `static/overview.css`, `tests/oooi_native.cjs`, and this log. The scorecard uses a narrower layout with aligned event rows and grouped actions. Enter four-digit UTC HHMM with a separate UTC date for each event. Restore prior files from `.backups/20261104T160800Z-oooi-hhmm/` to roll back.
- Two client checks and two backend tests passed. Scoped whitespace checks passed. Visual browser verification and deployment are pending.

## 2026-11-04 — Keep incomplete OOOI from driving arrival and rest

- Updated `server.py`, `aircraft_exchange.py`, `tests/test_arrival_block.py`, `tests/test_fdp_history.py`, and this log. Arrival, downstream projections, and final FDP status require IN to follow a dated OUT. Incomplete aircraft events stay available for review. Restore prior files from `.backups/20261104T160550Z-oooi-in-guard/` to roll back.
- Seventeen focused tests passed, including a 19:26Z IN without OUT that leaves the 02:26 local estimate in place. The live flight record and source of its timestamps remain unverified. No deployment or production record edits.

## 2026-11-04 — Deploy emergency SimBrief overnight fix

- MobileCCI production health confirmed `cci-overnight-2026.11.04.1` on deployment `e5ebfd64-37a7-4087-b41e-b684601f1fbd`. The isolated release overlaid the reviewed `server.py` and `simbrief_ofp.py` changes and set a release marker. All 14 focused tests passed from the staged bundle.
- Reload MobileCCI and regenerate the affected leg from SimBrief to save the dated estimates and recalculate downstream legs. The live authenticated trip and original OFP remain unverified. Rollback target `34e85981-315f-43cb-a302-942541234f40`. Prior documentation at `.backups/20261104T160308Z-overnight-deployed/`.

## 2026-11-04 — Preserve SimBrief estimated block across midnight

- Updated `simbrief_ofp.py`, `server.py`, `tests/test_arrival_block.py`, and this log. Generation keeps both dated UTC estimates and uses their elapsed block for pairing projections. Existing records without the estimates retain the prior block fallback. Restore files from `.backups/20261104T155938Z-simbrief-overnight/` to roll back.
- Fourteen focused tests passed. A synthetic NC 914 OFP timing fixture preserves 02:26 local and leaves the next two legs at 15:15 and 21:09. The original production OFP and exact source of the 12-hour discrepancy remain unverified. No deployment or database migration.

## 2026-11-04 — Preview OOOI arrival in destination local time

- Updated `server.py` and this log. The Flight time editor now previews destination-local IN date and AM/PM alongside the entered UTC time before saving. Restore files from `.backups/20261104T155824Z-oooi-local-preview/` to roll back.
- Nine backend tests and the native OOOI client check passed. A local replay using the NC 914 pairing clocks confirmed that a 14:26 arrival propagates rest and turn adjustments and that 02:26 restores NC 963 and NC 1648 to 15:15 and 21:09. Production OOOI and the original source of the PM value remain unverified. No deployment or database change.

## 2026-11-04 — Refresh the Overview arrival date with its time

- Updated `server.py` and this log. The completion response now supplies the arrival date so live polling and time corrections update both fields together. Restore prior files from `.backups/20261104T155625Z-arrival-card/` to roll back.
- Three arrival-block and OOOI tests passed. A local NC 914 fixture with a 02:26 estimate rendered 2:26 AM on NOV 05. Production's source estimate was unavailable for verification. No deployment or database change.

## 2026-11-03 — Record 737 flaps 1 handoff

## 2026-11-03 - Deploy the 737 TPS CG fix

- Updated this log and deployed `aim_cg.py`, `tps_layout.py`,
  `write_tps_section.py`, and a staged release marker over the previous
  production package. Log backup at `.backups/20261104T022935Z-737-cg-deployed/CHANGELOG.md`.
  Stage `/private/tmp/cci-737-tps-cg.ZNJBNV` was newly created.
- All 19 staged aim-CG and TPS tests passed. The first upload timed out
  before build. Retry `34e85981-315f-43cb-a302-942541234f40` reached SUCCESS
  and public health reported `cci-737-tps-cg-2026.11.03.1`.
- No database migration. Authenticated production TPS generation remains
  untested. Roll back to Railway deployment
  `0421db64-7960-4f7a-8b26-f31fd812e75d` if needed.


## 2026-11-03 - Set 737 planned TOW CG to 18–24% MAC

- Updated `aim_cg.py`, `README.md`, and this log. The triangular mode is
  21.6% MAC, preserving the approximate relative bias of the Airbus sampler.
- Passed five aim-CG tests and verified bounds and repeatability for 1,000 B738 flight numbers.
- Restore the prior files from `.backups/20261104T022045Z-737-cg-band/` to roll back.


## 2026-11-03 - Correct 737 release TPS CG fields

- Removed ZFW CG from the 737 TPS weight block. TOW CG uses an explicit
  value when supplied or the Airbus flight-seeded simulator selection
  applied directly to takeoff CG. The reused 20–34% MAC band is a planning
  assumption. Missing scheduled departure timestamps leave CG unavailable.
- Updated `aim_cg.py`, `tps_layout.py`, `write_tps_section.py`, `README.md`,
  and this log. Restore those files from
  `.backups/20261104T021839Z-737-tps-cg/` to roll back.
- Passed 21 existing aim-CG, TPS, and 737 rounding tests. A B738 render
  confirmed the omitted field, planned TOW CG, and explicit override.


- Added B737_FLAPS1_HANDOFF.md with missing performance checks, shared CCI and WebACARS acceptance criteria, and the flight 914 replay baseline from the DECS packet. The new file has no prior version. CHANGELOG.md backup is at .backups/20261104T014713955012Z/CHANGELOG.md.
- Checked the handoff against the DECS packet and reviewed the Markdown. Documentation only. No runtime tests or deployment. To roll back, remove the new note and restore the changelog backup or remove this entry if later entries exist.

## 2026-11-03 — Add saved gates to DECS and deploy gate lookup fix

- aircraft_exchange.py adds saved departure and arrival gates to the shared DECS packet. server.py displays both in the packet summary. README.md documents refresh behavior. Updated .release-version and DEPLOYMENT.md. Existing files were backed up under .backups/20261104T011403Z/, with the intermediate packet edits saved under .backups/20261104T011431Z/.
- Seven local DECS backend tests and the client renderer check passed. Staged fixtures verified gate values in JSON, XML and the WebACARS endpoint, plus access control and undated identity. The staged FMC uplink test expects fields missing from the prior production package too. The upload overlays only the gate changes on that package.
- Railway deployment 0421db64-7960-4f7a-8b26-f31fd812e75d reached SUCCESS. Public health returned ok with version cci-gate-packet-2026.11.03.1. Authenticated live packet and live FlightAware lookup were not exercised. No schema or data migration. Roll back to 80e333b1-fa92-4a0e-9db2-9e3cf9cceca1 while preserving subsequent user data.

## 2026-11-03 — Separate mainline and regional gate suggestions

- Updated aeroapi.py and server.py to filter both airport gate samples by the selected aircraft's service class and separate cached results by class. Unknown aircraft default to mainline. Route suggestions continue to use both classes. A missing suggestion leaves the saved gate at that end intact. README.md explains how to refresh saved suggestions.
- Backups of aeroapi.py, server.py, README.md and CHANGELOG.md are under .backups/20261104T011214Z/. Restore those copies to roll back the source changes.
- Mocked AeroAPI checks passed for B738, E190, E75L, an omitted aircraft, cache isolation, regional-only gate history and Eagle route retention. Both Python modules compiled. Live AeroAPI and deployed behavior were not exercised.

## 2026-11-03 — Deploy complete-custom-or-SimBrief policy to cloud and local

- User removed heuristic margins for full custom performance and prioritized deploying both environments before credits expire. New b737_takeoff_policy.py accepts a complete custom result only with exact flight/release/runway/environment/declared-distance context, explicit units, all seven verified limiting components, minimum-control/speed/thrust/configuration checks and valid SEL/full-thrust mode. No 10,000 lb/10% weight or 5 C temperature buffer remains. Exactly at the calculated weight limit and arbitrarily small valid SEL-OAT margin are covered by contract tests. Synthetic complete fixtures test the contract, not actual AFM performance.
- b737_speed_policy.py retires the margin-based flap swap. The compatibility hook now retains the complete source SimBrief/TLR performance row while the custom calculator remains field/climb-only. Missing, failed, incomplete or stale custom data falls back atomically, preserving original source flap, rating, SEL, MTOW, speeds and validity. No partial custom/source blend. Existing source/TLR interpolation remains; fallback is not a claim that invalid source data becomes valid.
- Changed SPEEDOTHER.py exports and scripts/sync_nac_closeout_thrust.py staging manifest, README.md, tests/test_b737_flap_selection.py, this log, deployment record and marker. New tests/test_b737_takeoff_policy.py and b737_takeoff_policy.py had no prior original versions; intermediate versions and every existing edited file backed up under timestamped .backups paths, retaining two most recent prior versions. No unrelated working changes reverted.
- Local: deployed and hash-verified b737_speed_policy.py plus new b737_takeoff_policy.py. Prior installed policy and manifest saved at /Users/tobygibbons/Downloads/X-Plane 115/Resources/plugins/PythonPlugins/.backups/20261103T215159701310Z/. Existing N1 fixes and newer renderer validation retained. WebACARS uses the same generator in a fresh worker per request; no separate formula or simulator reload. Saved-flight WebACARS request/direct installed TPS bodies match exactly and retain flap 05, N1 91.4, V1/VR/V2 153/156/163 while custom coverage is incomplete. No source OFP/TPS, aircraft loading or credential edits.
- Cloud: 80e333b1-fa92-4a0e-9db2-9e3cf9cceca1 reached SUCCESS on existing mobilefos production. Package /var/folders/y7/t71yw9_x4bx8p6zygj_0_gf80000gn/T/cci-737-custom-anztv0xr clones the prior verified production package, replaces the policy and marker, and includes supporting partial-analysis modules/tests; source backups remain local/upload-excluded. Rollback: 90dcd71a-92b0-41ff-b271-f97fbec5bde7. Version cci-737-custom-2026.11.03.1. No deliberate schema/account/flight-state migrations.
- Validation: isolated new cloud startup/health passed; 40 installed focused tests passed. Cloud/local numerical parity matched across 270 input combinations. Dedicated contract tests prove no-margin complete-result selection and whole-row fallback, including invalid-source flag preservation. No complete operational custom performance approval, authenticated live CCI generation or native in-simulator GUI verification claimed.
- Use: request fresh TPS in WebACARS and Sync/regenerate CCI cached output. Native simulator modules take effect after the next normal restart. Local rollback restores the prior policy before removing the new dependency; cloud rollback redeploys the named previous version while preserving subsequent data. Full custom output remains unavailable until obstacle/brake/tire and SEL coverage are completed.

## 2026-11-03 — Build independent rating-specific 737 field/climb chart review

- New b737_field_climb.py and b737_field_climb_tables.json implement local normal dry flap-1 field/climb checks from the supplied FPPM, separately for TO/26K, TO1/24K and TO2/22K. Captured field PDF pages 25/67/109 and climb pages 35/77/119, with source SHA-256 and page provenance. Dense runway/atmosphere/wind/slope vector curves are retained. Climb vectors reduce 1,684 points to 366; measured deviation <=49.49 kg, compensated by subtracting 50 kg from the returned climb limit. No fitted rating/thrust ratios or cross-rating borrowing.
- Handles shortest declared TORA/TODA/ASDA, published line-up losses, environmental boundaries, packs and anti-ice corrections, and optional independently supplied structural/landing caps. Outside-chart or missing inputs fail unavailable. Chart-top clipping is explicitly a conservative lower bound. Results always remain incomplete, with unresolved obstacle/brake-energy/tire-speed checks and assumed_temperature_validated=False; no authorization of a new rating or transfer of an old SEL is claimed.
- New scripts/import_b737_field_climb.py reproducibly extracts the supplied PDF, scripts/check_b737_field_climb_source.py audits vectors and worked examples, scripts/review_b737_takeoff.py performs a read-only saved-OFP comparison, and tests/test_b737_field_climb.py covers source examples, dense runway monotonicity, corrections, limits and unsupported inputs. New files had no original prior versions; intermediate versions retained under timestamped .backups paths. Updated SPEEDOTHER.py exports the one shared analyzer and scripts/sync_nac_closeout_thrust.py includes it and its data for future staging. README.md documents scope, units, execution and limitations.
- Existing source/export prior versions: .backups/20261103T214132699065Z/SPEEDOTHER.py and .backups/20261103T214132704089Z/scripts/sync_nac_closeout_thrust.py. Documentation prior versions: .backups/20261103T214440914454Z/README.md and .backups/20261103T214440929830Z/CHANGELOG.md. Two latest prior versions per edited file retained by parsed version timestamp, including prefixed version-directory names. Unrelated working changes preserved; no database/schema changes.
- Validation: all three independent printed field worked examples reproduced within 14 kg; source hash and full numeric capture reproduced exactly. Checked all 1,684 original climb vertices against reduced curves, including the downward allowance. Eight focused field/climb tests passed, including >500 valid dense runway-length monotonicity comparisons. Final focused speed/selection/thrust/rounding/TPS/contract suite ran 50 tests: 49 passed and one complete-local-plugin-only test was skipped in the repository-only environment. Visually inspected all six relevant chart pages and their footnotes. This is numerical/vector and sample visual validation, not certification or complete AFM performance validation.
- Saved JFK 22R review at 162,447 lb, 11 C, PA -387 ft, no headwind credit, -0.01% slope and 90-degree line-up: known partial cap TO 174,141 lb (landing-limited by supplied data), TO1 171,365 lb (8,918 lb headroom, below the current 10,000 lb selection threshold), TO2 160,484 lb (fails climb). The earlier 164,666 lb/16 C case likewise passes only TO/TO1 field-climb checks and fails TO2. These are NG-source simulator engineering results; the fake-MAX branch is an explicit adaptation, not actual MAX validation.
- Local development only: production CCI release, installed WebACARS/plugin, source OFP and existing live TPS rules remain unchanged. No automatic common rating, MTOW replacement or new SEL was deployed. Roll back by restoring the two export modules/docs from the named backups and removing new files after restoring imports. Preserve deployed source and unrelated work.

## 2026-11-03 — Deploy aligned 737 TPS to cloud CCI and local WebACARS

- User explicitly authorized deployment to both environments. CCI deployment 90dcd71a-92b0-41ff-b271-f97fbec5bde7 is SUCCESS; public /health returned HTTP 200/status ok/exact version cci-737-normal-2026.11.03.1. Rollback target: d3517dcd-9a3a-48e3-961b-fe05444428ea. Clean package /var/folders/y7/t71yw9_x4bx8p6zygj_0_gf80000gn/T/cci-737-deploy-8oi_usyq clones that production baseline and overlays only 737 calculations/selection, shared normal speed/N1 data, 737 rounding and marker/tests. Server, release generation, North Jet renderer and master timetable were hash-checked unchanged. No deliberate schema, account, flight-state or production-data changes.
- Installed and hash-verified eight files in local PythonPlugins/NACCloseout: fleet_performance.py, speedother.py, tps.py, pwb.py, boeing_737_thrust_tables.py, b737_speed_policy.py, b737_speed_tables.json and b737_fppm_speed_tables.json. The last four were new and had no prior installed versions. Existing file contents and deployment manifest saved before any replacements at /Users/tobygibbons/Downloads/X-Plane 115/Resources/plugins/PythonPlugins/.backups/20261103T211538758340Z/, retaining two prior versions. Existing file permissions retained; backup directory is private. Source files were patched surgically to preserve newer installed TpsOutput/validation/aircraft-identity behavior and other fleets, rather than replacing the renderer with an older overlay.
- WebACARS already imports NACCloseout.tps.generate_tps and starts a fresh worker per request, so no separate performance formula or live-process restart was added. Current-flight offline WebACARS request and direct installed generator bodies matched exactly. CCI cloud renderer matched flap 01, V1/VR/V2 154/156/159, N1 91.4, SEL50 and existing 174.1L for the saved flight snapshot. Found and corrected CCI's 737 SEL-rounding mismatch (51 C/91.1 vs local 50 C/91.4): calm_wind_tlr.py gains an opt-in conservative rounding mode, requested by write_tps_section.py for 737s; other fleet rounding remains unchanged.
- Validation: installed local 42 focused tests passed, two new rounding regressions passed, cloud stage 20 tests ran with 19 passing and the local-plugin-only test skipped, isolated cloud startup/health passed, 270 cloud/local input combinations matched exactly. Cloud /health confirms the new marker after rollout. Authenticated live CCI generation and in-simulator GUI behavior were not exercised. Test workers used saved OFP data without network or simulator commands; existing source flight files, loading state and credentials were unchanged. The tests do not establish independent flap 1 runway performance applicability; that limitation remains.
- Repository changes: calm_wind_tlr.py, write_tps_section.py, README.md, DEPLOYMENT.md, CHANGELOG.md, .release-version and the TPS overlay (now aligned to the deployed newer renderer). New tests/test_b737_tps_rounding.py has no previous version. Existing repository contents backed up under timestamped .backups directories before editing; two most recent prior versions retained. Cloud-stage source backups remain local and are excluded from upload by .railwayignore. No private OFP, credentials, runtime state or manuals were included in the cloud overlay.
- Use: request a fresh WebACARS TPS and Sync/regenerate cached CCI PDFs. Files in the native X-Plane plugin process take effect after the next normal simulator restart; no disruptive simulator reload was performed. Local rollback: restore the four prior modules from the named backup and remove the four new modules only after restoring old imports. Cloud rollback: redeploy the named previous production deployment, preserving subsequent user data. Preserve unrelated working changes during any source rollback.

## 2026-11-03 — Enable normal flap selection for the user's NG-based fake MAX

- At the user's explicit clarification, extended select_b737_normal_flaps and both TPS renderer call sites from B738 to B738/B38M. The B38M branch adapts the 737-800 FPPM speed schedule for the supplied NG-based fake MAX simulator; actual MAX applicability is not claimed. Converted rows carry simulator_icao and ng_based_max_adaptation audit fields. SFP and other types remain excluded, with unchanged IMP/temperature/weight/table-availability rules.
- Changed b737_speed_policy.py, write_tps_section.py, scripts/xppython/nac_closeout_update/NACCloseout/tps.py, tests/test_b737_flap_selection.py, README.md and this log. Previous contents saved under timestamped .backups directories, retaining two prior versions per file. No new project files this step.
- Validation: rechecked identical B738_calc_vspeed Lua functions in the supplied NG/fake MAX aircraft. All 42 focused policy/renderer/speed/N1/contract tests passed, including offline staged B38M ACARS conversion and IMP preservation. Current saved-flight backend test now prints 22R flap 01, V1/VR/V2 154/156/159, N1 91.1, SEL51, existing 174.1L limit after existing calm-table rebasing. This uses saved PTOW 162,447 lb and weather 11 C/30.32; it is not the earlier manually specified 164,666 lb / 16 C example. B738 IMP case still prints flap 05.
- Offline local source/preview only; saved source OFP/TPS, installed plugin, aircraft and production unchanged. Existing MTOW and SEL remain source flap-5 analysis values: no independent flaps-1 field/climb/obstacle verification has been added. Restore the affected modules from local backups as a set to roll back, preserving unrelated changes. No schema/data migration.

## 2026-11-03 — Select eligible 737 flap 5 rows for normal flap 1 TPS speeds

- Added shared select_b737_normal_flaps in b737_speed_policy.py and integrated it into write_tps_section.py and scripts/xppython/nac_closeout_update/NACCloseout/tps.py. Source IMP/FLD/X, absent/<=5 C assumed-temperature margin, weight within min(10,000 lb, 10% MTOW), maximum-thrust override, intersections, explicit alternate flaps, missing data and unavailable normal schedules preserve the original row. Uses the lowest existing capped MTOW and the original source improved status before display-code changes. Standard B738/dry only; SFP/MAX preserved.
- Successful selection atomically changes flap and normal FPPM speeds with source/audit metadata; source thrust/SEL/MTOW are retained. This is a margin-based simulator selection policy, not an independent flap 1 runway/assumed-temperature verification. The previous independent-field-check requirement is not implemented; it is not falsely marked passed. Dense field/climb/obstacle/tire/brake limits remain outstanding. Existing performance limits are not proven transferable between flap configurations.
- New tests/test_b737_flap_selection.py covers thresholds, boundaries, missing data, source-code preservation, source snapshots, actual backend rendering and offline ACARS printing. New file had no original backup; intermediate snapshots retained. Updated scripts/sync_nac_closeout_thrust.py compatibility exports to include _TAKEOFF_THRUST, required by the staged thrust fallback, and README.md. Prior versions of all existing changed files and this log saved under timestamped .backups directories; two latest prior versions retained. No unrelated changes reverted.
- Current-flight test read the latest saved flight 2976 OFP: B38M, planned JFK 22R, 11 C/30.32 inHg, planned 162,447 lb, TO/SEL53. MAX identity correctly preserves flap 5. Separate explicitly labelled B738 what-if using the same flight data converted; original IMP/X preserved flap 5. Existing calm-wind interpolation rebases SEL/speeds before selection. The saved OFP/TPS and installed plugin were unchanged. Original source private records were not copied into the repo.
- Validation: selector/speed/N1/shared/TPS focused tests passed; full current-flight backend render and B738 what-if passed. Offline staged ACARS tests prove normal conversion and IMP preservation, without mutating input runways. Seven existing plugin scenario regressions passed (source status, interpolation, A32F, intersection, 767). A first broad staging run exposed a missing compatibility export (fixed) plus unavailable main-loader test setup and an unrelated format failure; no claim that the complete simulator suite passed. Live simulator and production remain untested/unmodified.
- Rollback: restore the changed modules from their timestamped local backups as a set; remove the new test only if desired. Existing manual data files remain unchanged. Deploying the plugin requires a separate closed-simulator copy of shared modules plus the updated TPS overlay, then regeneration. No database/schema changes.

## 2026-11-03 — Add source-specific 737 normal flaps 1 lookup APIs

- New b737_speed_policy.py implements standard/SFP ODM lookups separately and a standard CFM56-7B26 FPPM normal dry flaps 1 lookup. New b737_fppm_speed_tables.json captures flaps 1 base speeds, temperature/altitude, slope, wind and V1(MCG) tables from supplied FPPM PDF pages 64/106/146 (manual 1.2.42/1.3.40/1.3.80), including blank cells and source hash. The prior b737_speed_tables.json supplies ODM grids. Source limitations remain explicit; no source substitution or extrapolation. FPPM supports negative PA where cells exist. Results do not certify runway performance.
- New tests/test_b737_speed_policy.py covers the user's three ODM cases, standard/SFP differences, interpolation, shaded/blank cells, invalid inputs, exact FPPM TO1 row, the negative-PA example, wind/slope adjustment and V1/VR cap. New files have no original prior versions; intermediate code/test snapshots retained under timestamped .backups directories.
- Changed SPEEDOTHER.py to expose both APIs; scripts/sync_nac_closeout_thrust.py stages the helper and both JSONs and exports the APIs through the plugin wrapper. README.md describes calls, units, defaults and limitations. Prior contents of changed files and this log saved under timestamped .backups directories (latest two prior versions retained). Unrelated working changes preserved.
- Validation: 25 focused tests passed (normal speed policy, 737 N1, shared fleet thrust, fallback and takeoff contract). Visually inspected all three FPPM normal speed pages; checked the TO1 75,000 kg row and the 164,666 lb / -307 ft / 16 C result 155/156/161. Standard ODM example matches the user's SimBrief report. Entire manual performance behavior and live cockpit/TPS integration remain unverified; the ODM full-grid transcription remains provisional outside reviewed sample pages.
- No automatic TPS flaps 5-to-1 replacement, installed plugin, aircraft, database or production change. Field/climb graphs and obstacle/tire/brake limits are not implemented; no complete flaps 1 runway weight or assumed-temperature calculation is claimed. Restore affected existing files from backups and remove new modules/data/tests after restoring imports to roll back; preserve unrelated work.

## 2026-11-03 — Inspect 737 standard/SFP normal flaps 1 speed schedules

- New b737_speed_tables.json records separate standard/SFP flaps 1 TO/TO1/TO2 dry-runway table values, source file hashes and page references from the two user-supplied ODMs. New file has no original prior version; intermediate extraction snapshots retained under timestamped .backups directories. No TPS renderer or lookup behavior changed in this inspection step.
- Captured 1,875 cells from 12 pages, preserving the blank standard TO/175,000 lb/8,000 ft/50 C cell and shaded limited-cell flags. Extracted values are provisional pending full visual/table regression validation. Visually checked standard pages 2-4 and 2-24 and SFP page 2-4; the standard 150,000 lb TO2/1 zero-altitude row is 148/149/155 at 10, 20 and 30 C.
- Manual applicability note pairs these schedules with manual ALM weight limits rather than optimized AWABS limits. SimBrief flaps 5 runway limits and assumed temperatures have not been recalculated for flaps 1. Tables begin at zero pressure altitude; below-sea-level use has not been established. No installed plugin, production or database changes. Remove the provisional new JSON to roll back; restore this log from its timestamped local backup if needed, preserving unrelated changes.

## 2026-11-03 — Correct 737 SPEEDOTHER N1 tables and OAT correction

- Replaced hand-adjusted reduced-N1 matrices with raw supplied aircraft tables and actual-OAT/SEL-minus-OAT correction; updated full-thrust grids, packs-off adjustment and 101.5 cap. Both aircraft source table/calculation blocks were identical. Missing OAT and unsupported 27K reduced schedule return unavailable. Existing Python one-decimal rounding retained.
- Changed SPEEDOTHER.py and fleet_thrust_tables.py; supplied OAT through write_tps_section.py, write_tlr_section.py, MASTERLOG_JetPlan.py, AERODATA.py and scripts/xppython/nac_closeout_update/NACCloseout/tps.py. Plugin TPS uses returned reduced packs-off setting. Updated scripts/sync_nac_closeout_thrust.py, tests/test_fleet_thrust_tables.py and plugin overlay README.md.
- New boeing_737_thrust_tables.py contains simulator numeric source tables; new tests/test_b737_n1.py covers correction, packs and unavailable inputs. New files have no prior backup. Prior contents of all changed existing files and this log saved under .backups/20261103T192419524315Z/; later edit snapshots also under timestamped .backups directories, with two latest prior versions retained per file. Unrelated working edits preserved.
- Validation: executed the extracted active Lua tables/functions for both supplied aircraft, comparing 900 cases each across OAT, pressure altitude, SEL, 22/24/26K and packs on/off; zero mismatches beyond 0.05 N1 rounding tolerance. All 43 focused tests passed (737, shared fleet/thrust, takeoff contract, 767 assumed temperature, TPS requested fixes/layout and ACARS format).
- Local source/overlay update only; no simulator installation, aircraft, database or production deployment changes. Source MAX inherits NG calculations; this is a simulator match. Live cockpit/plugin verification remains outstanding. Deploy the complete shared module set including the new table module and updated plugin TPS with X-Plane closed. Roll back affected files from local backups as a set; remove new modules only after restoring old imports, preserving unrelated changes.

Two-row navlog verification follow-up: original rollout 21888a94-2078-439a-a48f-ee3202e3756c is now REMOVED/superseded. Current production deployment d3517dcd-9a3a-48e3-961b-fe05444428ea is SUCCESS; public /health reports status ok/version cci-nj-perf-2026.10.31.1. Its saved deployment bundle carries the exact current MASTERLOG.py with two-row step climb/descent and navaid name/identifier rules. Focused two-row geometry regression passed again. No new deployment or application/data changes were needed; newer North Jet changes were preserved. Cached PDFs still require Sync/regeneration. Prior documentation saved at .backups/20261103T025113806380Z/.

Deployment verified: d3517dcd-9a3a-48e3-961b-fe05444428ea reached Railway SUCCESS; public /health returned status ok and exact cci-nj-perf-2026.10.31.1. Staged 44 tests/startup passed; staged 16-page RLS and two-page TLR text match reviewed previews. No authenticated live pilot generation performed. Reload CCI and Sync/regenerate PDFs. Rollback target: archived 225d1708-3681-46e8-b2c4-21fd5caa723f. Verification-document backups: .backups/20261031T143649363084Z/; no schema/data migration.

Deployment verification correction: first upload f85b6d5b-d492-4667-9b70-c839a450f10d reached SUCCESS but the 39-character marker exceeded the server 32-character limit, so /health displayed dev. Shortened marker to cci-nj-perf-2026.10.31.1; redeploy pending. Prior marker/docs saved at .backups/20261031T143528406114Z/; no application behavior or data changes.

## 2026-10-31 — Deploy North Jet weight cases and compact JetPlan layout

- User-authorized rollout of reviewed compact fuel ladder, IAS two-line navlog with dashed separators, BOW/OEW fallback and 12 AFM takeoff cases. Landing has reference temperature-row layout with only supplied target result populated; other temperature corrections and VAPP unavailable. Anti-ice uses source setting with existing table-range note.
- Updated .release-version to cci-northjet-weight-cases-2026.10.31.1. Prior marker and documentation saved at .backups/20261031T143252491999Z/. Clean stage /private/tmp/cci-northjet-weight-cases-deploy clones current deployed bundle and overlays only reviewed North Jet modules/data, two test files and marker; no new files beyond deployed baseline, private flight/manual source files not included.
- Bundle startup/health and 44 focused staged tests passed. Deployment pending; rollback target 225d1708-3681-46e8-b2c4-21fd5caa723f. No schema, account or preference writes. Preserve unrelated local changes and live data when rolling back. Reload CCI and Sync/regenerate cached PDFs after rollout.

## 2026-10-31 — BOW/OEW fallback and requested takeoff cases; landing layout correction

- MASTERLOG_NorthJet.py preserves separate weights/bow and weights/oew, falling back to the available value when either is absent. W&B displays OEW and BOW explicitly; supplied flight shows 12125 lb in both. Non-variable weight remains absent, baggage source remains 0 lb.
- phenom300_afm.py replaces seven-temperature takeoff sweep with 12 cases: flaps 1/2, OAT/+5 C, planned TOW +/-1000 lb and planned weight. Out-of-grid cases retained with empty results, no extrapolation. Existing source anti-ice selection unchanged; AI-ON tables above 5 C remain unavailable.
- northjet_reference.py shows flap in Comment and highlights the exact planned case. Reduced performance row padding to fit all cases; moved notes below the table. Landing uses reference temperature sweep and labels rather than dry/wet comparison, with target XML distance/VREF only. Missing temperature corrections/VAPP remain blank; removed separate baseline paragraph. This is a layout match, not a complete landing calculation across temperatures.
- Changed tests/test_phenom300_afm.py, tests/test_northjet_generator.py, README.md and this log. Initial backups: .backups/20261031T143124550858Z/; subsequent renderer/test prior versions also retained in timestamped .backups. New output/pdf/North-Jet-KSAF-KSDL-weight-cases-RLS.pdf and -TLR.pdf have no previous versions.
- Validation: 15 generator/AFM tests passed, including separate/fallback BOW/OEW and exact 12-case axes. Supplied KSAF-KSDL packet regenerated; W&B and both performance pages rendered and visually checked, including correction of a note/table overlap. Local preview only; CCI unchanged. Restore sources from initial backups for rollback; preserve unrelated changes. No schema/state writes.

## 2026-10-31 — Tighter fuel ladder and dashed navlog separators

- Brought fuel/time and planned/limit weight columns closer together without changing font size or values. Added dashed horizontal separators after each complete two-line navlog waypoint entry using ReportLab table rules that carry through pagination.
- Changed northjet_reference.py and README.md; backups of these files and this log: .backups/20261031T142802005106Z/. New output/pdf/North-Jet-KSAF-KSDL-JetPlan-dashed-RLS.pdf has no prior version. Previous archive and previews retained.
- Validation: 14 generator/AFM tests passed, including long-waypoint pagination; regenerated supplied KSAF-KSDL XML and visually checked flight-plan and navlog pages for alignment and separators. Local preview only; CCI unchanged. Restore affected sources from backup for rollback. No data/schema changes.

## 2026-10-31 — Tighten JetPlan fuel ladder and navlog spacing

- Reduced excess horizontal gaps in the fuel/weight ladder; narrowed the navlog from 528 to 450 points with closer columns, reduced row padding/leading and less space below its title. Kept 8-point Courier navlog data, IAS/TAS and all two-line fields.
- Changed northjet_reference.py and README.md; prior versions including this log saved at .backups/20261031T142616413786Z/. New output/pdf/North-Jet-KSAF-KSDL-JetPlan-compact-RLS.pdf has no previous version. Existing archived deployment and PDFs preserved.
- Validation: 14 generator/AFM tests passed, including long identifiers and multi-page navlog. Regenerated the supplied KSAF-KSDL release and visually inspected pages 3 and 4 for alignment, clipping and spacing. Local preview only; CCI unchanged. Restore affected files from this backup to roll back.

## 2026-10-31 — Archive current CCI build; copy JetPlan fuel ladder and navlog

- Archived the deployed cci-northjet-clean-2026.10.31.1 bundle, reviewed release/TLR PDFs and deployment manifest under /Users/tobygibbons/Downloads/fos-backend/.backups/20261031T142313547088Z/. Archive remains local; no database or user-state changes.
- Changed northjet_reference.py to use the project MASTERLOG_JetPlan fuel/time + PLAN/LIMIT weight ladder on the flight-plan page and the two-line Jeppesen TIME/DIST/FUEL navlog, retaining IAS with TAS, Mach/GS, course/heading, altitude/OAT, wind/ISA, leg/cumulative times and distance, leg burn/remaining fuel and actual TIME/FUEL entry space. Long waypoint identifiers wrap; continuation headers repeat. NetJets cover/W&B/performance styling remains.
- MASTERLOG_NorthJet.py now retains source Mach, leg fuel burn, fuel times, tanker and max ZFW; absent values remain dashes. Updated tests/test_northjet_generator.py and README.md. Initial prior versions at /Users/tobygibbons/Downloads/fos-backend/.backups/20261031T142313547088Z/; subsequent parser/test prior versions also saved under timestamped .backups directories. New output/pdf/North-Jet-KSAF-KSDL-JetPlan-RLS.pdf has no prior version.
- Validation: 14 generator/AFM tests passed including long-name pagination and source Mach/leg-fuel retention. Actual supplied KSAF-KSDL XML regenerated; changed flight-plan and navigation-log pages rendered and visually checked. This revision is local only; live CCI remains on the archived version. Roll back local sources using initial backup; preserve unrelated changes. CG and AFM limitations unchanged.

Deployment verified: 225d1708-3681-46e8-b2c4-21fd5caa723f reached Railway SUCCESS on existing mobilefos production. Public /health returned HTTP 200, status ok and exact version cci-northjet-clean-2026.10.31.1. Clean Phenom form, aligned one-page IAS navlog, profiles, editable 25.0% MAC target and manual-enhanced boxed performance tables are included. Staged startup, 42 focused tests, Hawaiian checks and actual-flight source/text/visual checks passed. No schema migration, user preference writes or authenticated live pilot generation performed. Reload CCI and Sync/regenerate cached release/TLR PDFs. Rollback: 59a31cdf-92b5-4041-beb1-b21e95150140; preserve subsequent flight/account data.

## 2026-10-31 — Clean Phenom release and prepare CCI rollout

- Removed simulator/source commentary from product pages, retained concise performance-condition notes, and replaced the Phenom navlog's concatenated ASCII stream with explicit columns and wrapped cells. Added computed ETA from scheduled OFF plus cumulative time; retained IAS, profiles, coordinates, MORA, route/frequency/FIR, actual-entry spaces and all fixes. Ten supplied KSAF–KSDL fixes now fit on one navlog page.
- Set the editable Aerobask CG target default to 25.0% MAC, preserving explicit northjet/cg values; target provenance is internal metadata. This is a selected simulator target, not station-derived CG or a verified envelope midpoint. No forward/aft envelope limits are invented.
- Changed MASTERLOG_NorthJet.py, northjet_reference.py, tests/test_northjet_generator.py, .release-version (cci-northjet-clean-2026.10.31.1), README.md and this log/DEPLOYMENT.md. New output/pdf/North-Jet-KSAF-KSDL-clean-RLS.pdf and clean-TLR.pdf have no prior versions. Initial backups: .backups/20261031T083911103718Z/. No schema/account/preference or simulator-state writes.
- Clean stage /private/tmp/cci-northjet-clean-deploy cloned from the previously deployed package, overlaying only task renderer/modules, AFM numeric dataset, tests and marker. Current server.py/release_engine.py hashes match that deployed baseline. Startup/health passed. Staged 42 focused tests passed (8 generator, 5 AFM, 6 ownership, 2 arrival, 15 schedule, 6 layout), plus Hawaiian checks. Actual-flight staged packet exactly matches reviewed local PDF text; 16-page RLS and two-page TLR. All packet pages rendered/inspected, changed pages at larger size; no text outside horizontal page bounds.
- Deployment pending. Rollback target 59a31cdf-92b5-4041-beb1-b21e95150140. No private XML, PDFs/manuals, config, database or backups are included in the upload. AFM/E1 assumptions and unimplemented runway/landing-limit corrections remain as documented; no claim of operational W&B validation. Restore task sources from backup for local rollback, preserving unrelated edits.

## 2026-10-31 — Generate North Jet packet from newly supplied KSAF–KSDL XML

- Used the user-supplied iCloud XML as read-only input through the current main North Jet generator. New output/pdf/North-Jet-KSAF-KSDL-RLS.pdf and North-Jet-KSAF-KSDL-TLR.pdf have no prior versions. Source retained in place; no deployment, database or preference changes.
- Source aircraft PW535E/E55P, operating weight 12,125 lb, payload 1,800 lb, fuel loaded 3,084 lb and ten navlog fixes. IAS and climb/cruise/descent profile strings are retained. Source AI is OFF at 9 C, conflicting with the requested below-15 AI-ON default. Updated northjet_reference.py to explicitly flag this conflict on the takeoff page; source AI-OFF results are not relabeled as AI-ON results, and above-5-C manual AI-ON data remains unavailable.
- Existing renderer/log backups: .backups/20261031T075511730058Z/. Validation: six generator tests passed; actual-flight identifiers, source weights/fuel, all ten fix identifiers and three profiles checked in PDF text. Generated 17-page packet and two-page TLR; all packet pages rendered and visually inspected in contact sheet. Rollback: restore renderer/log from backup and remove the new PDFs. No manufacturer/operational applicability or live NOTAM currency validation is claimed.

## 2026-10-31 — Populate available loading weights

- Updated MASTERLOG_NorthJet.py to derive passenger aggregate from consistent source payload minus baggage/cargo. Updated northjet_reference.py payload rows to show Passenger Payload and Baggage / Cargo rather than duplicate unavailable empty/non-variable split rows; retained aggregate totals despite absent station arms/moments. Added the missing Weight heading to the lower summary and fixed units/row spacing. No generic arm, CG or empty-weight split invented.
- Actual supplied flight: operating weight 11,354 lb, passenger aggregate 0, baggage/cargo 0 and payload 0. XML does not separately supply basic empty/non-variable weight. New output/pdf/North-Jet-Phenom-loading-weights.pdf has no prior version. Existing sources/docs/log backed up at .backups/20261031T073507086824Z/. No deployment/database/account changes; rollback by restoring these files and removing new preview.
- Validation: six generator tests passed; direct source mapping checks preserve unknown empty/non-variable split and known zero weights. Four-page preview generated; changed detail page rendered and visually inspected for alignment and legibility. Local only.

## 2026-10-31 — Add Phenom navlog IAS and flight profiles

- MASTERLOG_NorthJet.py now retains each fix's ind_airspeed and the source climb/cruise/descent profiles. northjet_reference.py displays IAS KT on the navlog's third line and the three profiles below the flight-plan wind summary. No calculated IAS or CG added; no loading/schema/account changes.
- New output/pdf/North-Jet-Phenom-navlog-IAS-profiles.pdf has no prior version. Updated README.md and this log. Existing-file backups: .backups/20261031T073223210941Z/. Rollback: restore changed sources/docs and remove the new preview. Local-only, not deployed.
- Validation: six generator tests passed. PDF text verifies IAS heading and actual source profiles (225/60, MCR, 70/275); four-page output produced, changed pages 3/4 rendered and visually inspected for fit/alignment. Aircraft-specific CG inputs remain required; no generic CG assumption is made.

## 2026-10-31 — Box every performance-table cell

- Updated northjet_reference.py performance_table styling with a complete black cell grid and heavier outer box for both takeoff and landing. Each heading/value/comment now has visible vertical and horizontal cell boundaries. No calculation/data changes.
- New output/pdf/North-Jet-Phenom-structured-performance.pdf has no prior version. Updated README.md and this log; backups .backups/20261031T071837005596Z/. No deployment, account or database changes. Rollback: restore changed source/docs from backup and remove the new PDF.
- Validation: six generator and five manual lookup tests passed; two-page actual-flight PDF generated, rendered and both pages visually inspected for cell borders, alignment and overflow. Local only.

## 2026-10-31 — Use real tables for Phenom performance report

- Replaced individually positioned takeoff/landing result strings in northjet_reference.py with ReportLab Table cells: fixed shared column widths, multi-line headings and comments, horizontal row rules, vertical alignment and shaded Target rows. Retained the requested V1 / VR / V2 / VREF / VAPP / Comment columns, VFS in Comment and empty unavailable takeoff VREF/VAPP cells. Calculation/data logic unchanged.
- New output/pdf/North-Jet-Phenom-performance-table.pdf has no prior version. Updated README.md and this log. Existing-file backups: .backups/20261031T071726346341Z/. No database, account or deployment changes. Rollback: restore renderer/docs from backup and remove new PDF.
- Validation: six generator tests and five manual-lookup tests passed. Generated the actual-flight two-page PDF, rendered and visually inspected both pages. Table geometry has a page-area overflow guard. Local review only; no deployment.

## 2026-10-31 — Build reference-style manual-enhanced performance report

- Changed northjet_reference.py to use the NetJets takeoff table headings (Temp, TOW, T/O Dist, T/O N1%, V1, VR, V2, VREF, VAPP, Comment), removing RWY as a table column and replacing the all-runway rows with the manual-derived seven-temperature sweep and Target marker. Kept runway identity/conditions in the top block. Manual assumptions and table-weight limit are distinguished from XML runway results/MATOW.
- Landing now follows reference labels Temp / Weight / Planned Rnwy Req. / VREF / VAPP / Comment, displaying source dry/wet factored requirements and actual distances, with the separate manual dry/unfactored baseline below. Normal report is two pages; no invented temperature-dependent landing data or missing speeds.
- New output/pdf/North-Jet-Phenom-performance-report.pdf has no prior version. Updated README.md and this log. Existing-file backups: .backups/20261031T071322505525Z/. No deployment, account or database changes. Rollback: restore changed source/docs from backup and remove new report.
- Validation: five manual lookup tests and six generator tests passed; two-page output generated from the supplied flight XML, rendered and visually inspected. Includes manual N1 and takeoff sweep; landing planned requirement remains XML-supplied because manual wet/regulatory/climb-limit corrections are not implemented. Simulator E1 applicability assumption remains recorded.

## 2026-10-31 — Incorporate supplied Phenom manual performance locally

- User clarified manual-derived performance is required, and explicitly directed treating PW535E tables as applicable to PW535E1. Recorded as a simulator assumption, not manufacturer confirmation. Implemented missing-N1 enrichment and a separate AFM baseline page in the local Phenom reference TLR; retained supplied XML performance and original thrust values. Approximate pressure altitude and interpolated N1 are identified. No deployment or source XML/database changes.
- New files: phenom300_afm.py, phenom300_afm_tables.json, scripts/import_phenom_afm.py, tests/test_phenom300_afm.py and output/pdf/North-Jet-Phenom-manual-performance.pdf. No prior versions at creation. Importer retains 396 N1 cells, 56 simplified takeoff grids and 3,136 unfactored landing cells with PDF-page provenance. Manual PDF is not copied into project/deployment. Changed MASTERLOG_NorthJet.py, northjet_reference.py, README.md and this log; initial backups .backups/20261031T070338935010Z/. Intermediate new files/output backed up under subsequent timestamp directories before amendments.
- Validation: five manual tests and six existing generator tests passed; compile checks passed. Printed takeoff example (0 ft, 20 C, 8,000 kg: 1,087 m, 107/107/118, VFS 135, limit 8,340 kg) and landing example (2,000 ft, 6,800 kg, 10 kt, flap 3: 748 m) reproduced exactly. Source N1/takeoff/landing pages visually checked; all three review pages rendered and inspected. Actual-flight manual-derived N1 is 87.7 percent; interpolated dry baseline takeoff 3,197 ft and unfactored zero-wind landing 2,376 ft. These are baseline values, not adjusted XML equivalents. Automated extraction has not been independently audited cell by cell.
- Limits: no extrapolation, obstacle/wind/slope takeoff corrections, wet landing correction, regulatory landing factors, shaded-cell/climb/structural landing validity analysis or manufacturer E1 applicability verification. Missing/out-of-envelope values stay absent. Rollback: restore existing files from backups and remove new module/dataset/importer/test/review PDF. Live CCI still runs the prior deployment.

## 2026-10-31 — Verify Phenom-specific NetJets reference format

- Inspected the existing local northjet_reference.py and MASTERLOG_NorthJet.py routing: E55P / Phenom 300 / Phenom 300E use the dedicated NetJets reference geometry for the release and normal TLR; complete raw-field appendices remain optional. Preserved these existing working changes without overwriting them.
- Generated new output/pdf/North-Jet-Phenom-NetJets-layout.pdf (four pages) and North-Jet-Phenom-NetJets-performance.pdf (two pages) from the supplied flight XML. No prior versions for these new review files. No deployment or database changes. Existing changelog backup: .backups/20261031T065803285063Z/CHANGELOG.md.
- Validation: all six North Jet generator tests passed; all six output pages rendered and visually inspected. Release follows the second reference's summary, W&B, flight-plan and navlog geometry; performance pages follow the first reference's condition blocks and results layout. Intentional differences: North Jet branding, weight-only labels, source-available results rather than invented temperature sweeps, missing fields as dashes and no copied operational attestations. Local-only; exact pixel identity is not claimed. Rollback: remove the two new review PDFs and restore this log from backup if needed.

## 2026-10-30 — Expand all source TLR data locally after successful rollout

- Following verified CCI deployment 59a31cdf-92b5-4041-beb1-b21e95150140, expanded local MASTERLOG_NorthJet.py with complete source-field appendices for every departure/landing runway, conditions and dry/wet landing result. Source field identifiers and unknown codes retained; missing values remain dashes. No new performance calculations or AFM-derived N1. Deployed initial two-page renderer/package remains unchanged.
- Updated tests/test_northjet_generator.py and README.md; new output/pdf/North-Jet-KBNA-KCXO-177-TLR-full-data.pdf has no prior version. Backups before expansion: .backups/20261031T024616163463Z/; later module/test/PDF/doc snapshots under subsequent timestamped .backups directories. No schema/data or account changes.
- Six local generator tests passed, including preservation of unknown vendor fields and every supplied XML field/value. Actual-flight field coverage verified for all 363 TLR fields. Rendered all 15 report pages and inspected contact sheet; corrected an orphaned landing-distance row with a dedicated distance-data page and re-inspected the changed pages. Initial coverage assertion was adjusted to normalize PDF line wrapping, preserving comparison of full source values. Final compile and whitespace checks passed. This expansion is not deployed; no live authenticated generation was performed.
- Rollback local expansion by restoring the pre-expansion module/test from the backup above. Production rollback remains a0691e12-746a-4ba0-bb46-2d0ac45ba9fc; live new basic release remains cci-northjet-tlr-2026.10.30.1.

Deployment verified: 59a31cdf-92b5-4041-beb1-b21e95150140 reached Railway SUCCESS on existing mobilefos production. Public /health returned HTTP 200, status ok and exact version cci-northjet-tlr-2026.10.30.1. Staged startup, 34 focused tests and Hawaiian checks passed; both actual-flight TLR pages visually inspected and source-value checked. North Jet is selectable through existing settings; automatic companion is TLR. No authenticated live pilot generation, schema migration or preference writes. Reload CCI, select North Jet / TLR and Sync existing cached releases. Rollback: a0691e12-746a-4ba0-bb46-2d0ac45ba9fc. Further XML-performance expansion is local-only after this deployment checkpoint.

## 2026-10-30 — Prepare North Jet main release and source TLR for CCI deployment

- Added source TLR parsing and a two-page Takeoff & Landing Report to MASTERLOG_NorthJet.py. Includes conditions, all departure runway speeds/weight limits, planned-runway distances and dry/wet landing results. Main RLS includes the TLR and the normal companion response returns -TLR.pdf. Explicit TPS retains the source-WB companion. No AFM extrapolation, engine substitution or new aircraft performance calculation.
- server.py now defaults North Jet's report choice to TLR; registry from this chat exposes North Jet in existing format settings. Updated tests/test_northjet_generator.py, README.md, .release-version (cci-northjet-tlr-2026.10.30.1), CHANGELOG.md and DEPLOYMENT.md. New output/pdf/North-Jet-KBNA-KCXO-177-TLR.pdf has no prior version. Existing-file backups: .backups/20261031T024148868373Z/. No schema migration, database writes or user preference changes.
- Prepared clean /private/tmp/cci-northjet-tlr-deploy from explicit current runtime sources, dependencies, assets and current single timetable/data. Excluded local config, databases, backups, manuals, generated output and Release Studio. Current timetable hash/source-match and private-artifact scans passed. Original running deployment a0691e12-746a-4ba0-bb46-2d0ac45ba9fc is the rollback target. Deployment pending; current production /health not yet verified for new version.
- Validation passed: staged startup/health and 34 focused tests (North Jet 5, arrival 2, document ownership 6, schedule 15, reference-layout 6), plus Hawaiian rendering checks. Source-value check and visual inspection of both actual-flight TLR pages passed. No authenticated live generation or physical-device validation. Initial stage arrival check lacked its test helper; included helper and reran successfully. Rollback: restore this task's files from backups or redeploy the recorded running version, preserving unrelated edits/data.

## 2026-10-30 — Remove mass wording from North Jet weight headings

- Changed MASTERLOG_NorthJet.py headings to WEIGHT and BALANCE / WEIGHT & BALANCE DETAIL and unit captions to Weight units. Updated the companion-page extraction marker and existing test expectation. Regenerated the current KBNA–KCXO RLS, corrected RLS and WB pages, preserving the existing briefing/charts. No calculations, schema or deployment changes.
- Backups: .backups/20261031T023225990594Z/, preserving relative paths for renderer, test, log and three existing PDFs. No new project files. Rollback: restore these files from that backup, preserving unrelated edits.
- Validation: all five main-generator tests passed; PDF text confirms updated headings and absence of / MASS. Rendered and inspected both changed pages. Packet remains 63 pages; remaining briefing/chart pages retained from the prior packet.

## 2026-10-30 — Correct North Jet NOTAM presentation and add full navlog

- Replaced the small seven-column navlog at the bottom of the flight-plan cover with a dedicated multi-line NAVIGATION LOG page. Source waypoint coordinates, frequency/FIR, airway, wind, TAS/GS, course/heading, altitude, temperature, shear, MORA, fuel and leg/cumulative times are retained. Remaining distance/time are derived from source legs/ETE and actual-entry fields stay blank. Long logs repeat their headers; source ATC flight-plan text follows.
- Replaced FOS line-printer weather/NOTAM pages with North Jet portrait Helvetica pages following the supplied NetJets reference: repeating flight/section header, station METAR/TAF/ATIS, RUNWAY/NAV/MISC groups, source notice bodies and validity/schedule metadata. All source station and top-level notices retained without validity/relevance filtering; source SIGMETs preserved. Shared wind/ETOPS/NAT/chart helpers retained without shared NOTAM typography.
- Changed MASTERLOG_NorthJet.py, tests/test_northjet_generator.py and README.md; updated this log and existing flight RLS/WB outputs. Backups before edits: .backups/20261031T022732213916Z/; intermediate module/test/PDF versions retained in later timestamped .backups directories. New output/pdf/North-Jet-KBNA-KCXO-177-corrected-RLS.pdf and North-Jet-KBNA-KCXO-177-NAVLOG.pdf have no prior versions. No schema, account preference or deployment changes.
- Validation passed: five main-generator tests, including 80-fix pagination/repeating headers, field/time/coordinate preservation, source notice/ATIS/SIGMET/schedule retention and portrait Helvetica rendering; compile check and diff whitespace check. Regenerated supplied flight through the main engine: 63-page final packet, navlog on page 4, weather/NOTAMs from page 5, chart downloads embedded. Verified all 513 source notice identifiers retained and no extracted text outside horizontal page bounds. Rendered all final packet pages; inspected navlog and first weather page at larger size and all pages in contact sheets. Extracted the navlog as a separate one-page review PDF.
- Limits: category grouping is heuristic; XML contains overlapping notice sources and no deduplication is applied. MORA is not relabeled MSA. Missing source values remain absent; no operational performance/CG or current NOTAM validation. Rollback: restore changed files/output from the backup and remove the two new review PDFs, preserving unrelated edits. Local testing only; not deployed.

## 2026-10-30 — Test North Jet with supplied SimBrief flight XML

- Generated new output/pdf/North-Jet-KBNA-KCXO-177-RLS.pdf and North-Jet-KBNA-KCXO-177-WB.pdf from the user-supplied SimBrief XML URL through the main generator command. New outputs have no prior versions; no code, schema, account or deployment changes. Source XML and rendering intermediates kept in temporary storage, not committed.
- Validation: main engine produced a 55-page RLS and one-page source WB. Checked source aircraft/airports and key weight/fuel values against PDF text. Rendered all RLS pages, inspected the three core pages at larger size and the complete packet in contact sheets; companion contains the same source-detail page. Initial restricted-network pass lacked chart images; final pass fetched and embedded the linked charts successfully.
- Limitations: source lacks CG, seat stations and operator-specific fields; these remain absent. Briefing retains existing FOS typography/pagination; NOTAM currency and aircraft performance were not independently validated. Not deployed. Rollback: delete these two generated outputs. Prior changelog backed up at .backups/20261031T022448590570Z/CHANGELOG.md.

## 2026-10-30 — Integrate North Jet as a main release generator

- Corrected scope: North Jet now has its own root MASTERLOG_NorthJet.py module, registered in release_engine.py beside AA/FOS/JetPlan/Hawaiian and automatically exposed through the existing settings/status selector. server.py maps its automatic report choice to TPS. Existing operator defaults remain unchanged. No deployment, schema migration or account preference writes.
- Normal SimBrief fetch/XML override and RLS/WB output workflow supported, plus a local XML command. Uses the supplied inline logo, dedicated summary/loading/fuel/flight-plan/navlog pages and shared source weather, NOTAM, forecast winds, ETOPS/NAT/chart helpers. Separate WB contains the North Jet source detail; no unsupported airline performance tables or DECS boilerplate. No Release Studio dependency or forced preview watermark in main output.
- New files (no prior backup): MASTERLOG_NorthJet.py, tests/test_northjet_generator.py, tests/fixtures/northjet.xml and output/pdf/North-Jet-RLS.pdf / North-Jet-WB.pdf. Updated release_engine.py, server.py, README.md and this log; backups: .backups/20261031T021627594572Z/. Intermediate module, test, fixture and PDF versions retained in later timestamp directories under .backups/. Existing unrelated edits preserved.
- Validation passed: three main-generator tests exercising real release_engine generation of both PDFs, main format discovery, source weather, missing limits, safe filenames and restoration after injected failure; existing Hawaiian format checks; compile checks and diff whitespace check. All four final RLS pages and the one-page WB rendered and visually inspected. Initial wholesale FOS reuse exposed unsupported-aircraft placeholders and an incomplete fixture; final implementation shares briefing helpers without running airline performance calculations. Earlier Release Studio test work remains experimental and is not required by the main generator.
- Limits: synthetic local test only; no live account/browser workflow or operational aircraft performance/CG validation. Missing inputs remain blank; WB is source detail rather than a recalculated load sheet. Shared briefing sections retain their existing FOS typography. Rollback: restore changed files from the backup and remove the new main North Jet module/tests/fixture/output, preserving unrelated work.

## 2026-10-30 — North Jet local release preview

- Built a local-only North Jet release based on the supplied second NetJets example: summary/crew/payload, calculated/changes weight table, station loading, fuel requirements, weight summary, flight plan and paginated navlog. Uses source values only; missing limits and CG remain absent. No CCI production registration, deployment, database or schema changes.
- New files (no prior versions): release-builder/northjet.py, assets/north-jet.svg, northjet-demo.xml; tests/test_northjet_release.py; output/pdf/North-Jet-local-preview.pdf. Demo is synthetic and all PDF pages are marked local previews. Supplied SVG retained; vector PDF wordmark uses a built-in font substitute.
- Updated release-builder/native_worker.py, native.js, index.html and README.md to support North Jet generation, editable JSON source and template import/export; updated CHANGELOG.md. Existing-file backups: .backups/20261031T021303751526Z/. Intermediate new renderer/PDF versions backed up under subsequent timestamp directories in .backups/. Backups ignored by Git; unrelated working changes preserved.
- Validation passed: four North Jet tests (source mapping/missing CG and limits, source-only roundtrip, markup escaping/160-fix pagination, preview flag); three existing native renderer tests; native JS syntax and workspace regression checks; authenticated local HTTP generation returning three PDF pages. Rendered and visually inspected every final sample page; corrected logo flowable sizing found in the initial render. Local server available on loopback port 8932 during review. Browser interaction itself not visually tested.
- Limitations: layout adaptation rather than pixel-exact replica; no performance or balance calculations, NOTAM retrieval, maps, operational certification text or production integration. Optional operator/loading fields require explicit source data. Rollback: restore changed files from backup and remove new North Jet files/output; stop the local server. Preserve unrelated changes.

## 2026-10-30 — Use original release renderers in standalone editor

- Corrected the earlier architectural mismatch: XML field grids were editable adaptations, not faithful format templates. Added a default Original formats workspace using the actual MASTERLOG, JetPlan, FOS and Hawaiian text composers and PDF renderers. Existing production renderer files were inspected and reused, not modified.
- New files (no original prior versions): release-builder/native_worker.py, serve.py, native.js, Open Release Studio.command; tests/test_release_studio_native.py and tests/release_native.cjs. Local-only helper serves a restricted asset set; same-origin/per-launch token protects rendering, isolated workers disable outbound network/DNS, no XML/source/PDF logging or persistence. Temporary render files are removed.
- Updated release-builder/index.html, studio.css, README.md and project README.md. The original-format editor supports PDF display/download, fresh XML composition, reusable literal text changes, original-template import/export and flight-specific formatted source editing. Generic builder remains under Custom layout experiments. Source edits are excluded from original-template export; rules reapply to each newly composed flight.
- Existing source/docs backups: .backups/20261030T203116739567Z/. Intermediate amendments to the new worker/client were also backed up under later timestamped .backups/ directories. No CCI runtime, database/schema, deployment or production release changes.
- Validation passed: supplied KLAX–PHLI ETOPS XML through all four original engines (57/54/83/12 pages); first page of each rasterized and visually inspected, with no nonblank text outside page bounds; focused native renderer tests (four original engines, page breaks, new-flight rule reuse, invalid XML/format rejection); native client logic tests (XML composition, source edits, export data exclusions, template import); existing grid-builder tests; local HTTP page/PDF API and origin/token/static-file checks. Initial loopback bind required execution approval, which was granted; helper is running at 127.0.0.1:8931.
- Limitations: visual PDF check covered first pages, not complete packets or browser viewer. Original offline rendering excludes remote maps and full packet-level performance inserts/separate W&B files; it retains existing renderer behaviors/configuration and is not yet a visual geometry editor. Direct source edits apply only to the current flight. Rollback: stop local helper, restore modified files from backup above and remove the six new files, preserving unrelated changes.

## 2026-10-30 — Replace stacked release preview with page composition

- Responded to stacked-list feedback: added persisted full/half/third section widths and label/value, two/three-column, inline and table presentations. Fixed-width Letter canvases use fit scaling and explicit page-break groups; added Focus preview. Collapsed editor field details outside the section selected for additions.
- Updated release-builder/studio.js, studio.css, index.html and build_templates.py. Regenerated templates.js and all four template JSON files with compact headers and side-by-side summary blocks. Updated tests/release_builder.cjs, builder README.md and project README.md. Existing saved drafts remain intact; reapply a template to adopt its new composition.
- Backups for existing source/docs/tests: .backups/20261030T202657801825Z/. Generator backed up changed template outputs under its timestamped .backups/ directory. Intermediate source edits also backed up before amendments. No new project files, schema changes, CCI runtime changes or deployment.
- Validation passed: JS syntax; regenerated template/path checks; expanded DOM-model tests for all template loads, retained column/width settings, explicit page groups, correctly placed table bodies, nested XML record rendering, old draft compatibility, rejection of invalid widths and 50% fit scaling. Added DOM cycle checks; corrected table-body variable shadowing discovered during code inspection before final validation.
- Limits: browser visual QA remains unverified because the preview tool previously blocked local-file navigation. Explicit page groups can overflow physical pages; browser print still handles long-content pagination. Legacy PDF layout fidelity remains approximate. Rollback: restore changed sources/docs/tests from the backup above and template outputs from generator backups, preserving unrelated work.

## 2026-10-30 — Add existing release formats as standalone builder templates

- Converted inspected XML-backed content and primary section order from MASTERLOG.py (FLIGHTKEYS/AA), MASTERLOG_JetPlan.py, MASTERLOG_FOS.py and MASTERLOG_Hawaiian.py into four editable layout adaptations (24/24/25/19 sections respectively). Legacy renderer files were inspected, not modified.
- New files: release-builder/templates/{masterlog,jetplan,fos,hawaiian}.json, templates.js and build_templates.py. No prior versions for new files. Generator stores value-free layouts, validates catalog paths during generation, and backs up changed outputs before writing.
- Updated release-builder/index.html, studio.js and studio.css with template selection, copy-on-load with undo, font size, record tables, repeat-aware table previews and validated persistence of display settings. Old layouts without display/presentation metadata remain accepted. Updated tests/release_builder.cjs and both READMEs.
- Existing-file backups: .backups/20261030T202440976414Z/, preserving current unrelated changes. Intermediate generator amendment backed up under a subsequent timestamp in .backups/. No schema/database or CCI runtime/deployment changes.
- Validation passed: deterministic template regeneration; JS syntax; DOM-model tests for all four templates, valid catalog bindings/formats, table previews, template immutability, undo restoration, save/import round-trip, invalid table rejection, old-draft compatibility and portable JSON/bundle parity; three field-catalog tests. Browser visual QA remains unverified due to the previously encountered local-file URL restriction.
- Limitations: editable adaptations, not exact legacy PDF composition. Calculated summaries, signatures, maps, DECS/operator configuration and generated TPS/TLR inserts are excluded; takeoff sections display XML values only. Hawaiian retains its renderer's lack of a dedicated ETOPS page. Rollback: restore changed files from the backup above and remove the six new template/generator files; preserve unrelated working changes.

## 2026-10-30 — Start standalone release format builder

- User clarified builder belongs outside CCI. Added release-builder/index.html, studio.css, studio.js, catalog.js and README.md; added tests/release_builder.cjs. All are new files, with no original prior versions. The application uses the existing value-free catalog and runs directly from a local HTML file without dependencies or a server. No CCI runtime, database, production release or deployment changes.
- Includes section/field selection, search, label/format settings, reordering, page breaks, starter ETOPS layout, XML preview with nested repeated records, undo/redo, browser draft save and layout import/export. Source XML stays in browser memory. Source HTML renders as escaped text; layout import validates field paths and formats.
- Updated project README.md. Existing README.md/CHANGELOG.md backups: .backups/20261030T202024898539Z/. Intermediate working versions of index.html, studio.js and the new test were backed up in timestamped .backups/ directories before amendments. Backups remain ignored by Git.
- Validation passed: JavaScript syntax; Node DOM-model editor tests covering startup, starter layout, draft save, undo/redo, invalid layout rejection, duration/numeric formatting, user field order, repeated-record isolation and embedded catalog parity; three existing field-catalog semantic tests. Initial synthetic repeat test used an absent XML path; corrected the fixture to the actual equal-time-point path and reran successfully.
- Limitations: no visual browser QA (preview tool blocks file URLs); no production PDF generator, PDF.js pagination, drag-and-drop, server persistence or automatic conditional section hiding. Browser print is draft output. Inspect actual XML/print pages manually before relying on layout. Rollback: remove new builder directory/test and revert only the README subsection and this entry, preserving unrelated working changes.

## 2026-10-30 — Define release-editor field metadata

- Enriched docs/release_xml_catalog.json and scripts/catalog_release_xml.py with proposed meanings, semantic types, units, display formats, binding controls, empty/invalid policies and related ETOPS paths. Added scripts/release_field_definitions.py and tests/test_release_xml_catalog.py; no prior versions for these new files. Corrected acronym label casing and distinguished aircraft identifiers from airport identifiers.
- Every path has metadata; semantic status counts: {"needs_confirmation": 761, "observed_structure": 145, "proposed": 191, "supported_by_inspected_code": 15}. Unresolved meanings remain explicitly unconfirmed; code evidence reflects inspection, not certified vendor semantics. Updated README.md with regeneration/validation procedures and limits.
- Existing-file backups: .backups/20261030T201636969276Z/; intermediate catalog backup: .backups/20261030T201728697227Z/. New definitions module amendment also backed up under .backups/20261030T201636969276Z/scripts/. Backups remain local and ignored.
- Validation: three semantic contract tests passed (ETOPS applicability vs fuel, aircraft vs airport codes, mass-unit dependency, durations vs timestamps, nested diversion collections, unknown branches, escaped markup and identifier preservation). Full source path coverage and metadata completeness passed for all 1,112 paths. No runtime, PDF, database or deployment changes.
- Limitations: proposed controls and formats are metadata only; unresolved units/codes/empty branches require review and additional samples. Rollback: restore changed files from the first backup above, remove the two new files, and preserve unrelated working changes.

## 2026-10-30 — Catalog release XML for custom format editor

- Added scripts/catalog_release_xml.py and docs/release_xml_catalog.json (new files; no prior backups apply). Inventories the supplied ETOPS XML without copying its values: 42 sections, 1,112 unique paths, 20,709 element instances; 13 proposed editor tabs. Retains empty sections, attributes, nested repetition and exact paths.
- Updated README.md with regeneration workflow and limitations. Existing README.md and CHANGELOG.md backed up to .backups/20261030T201543955667Z/. Existing unrelated working changes preserved; .backups/ already ignored by Git.
- Validation passed: independent exact-path coverage against source, deterministic regeneration, complete section grouping, ETOPS repetition, navlog collection context, empty-section handling; synthetic attribute/repetition/text preservation checks. No runtime changes or database migrations.
- Limitations: sample structure only, labels/grouping proposed; semantic meanings, units, coded values and absent branches unverified. Rollback: remove the two new files and revert only this entry and the README catalog subsection, preserving unrelated changes; prior documentation is in the backup above.

Deployment verified: arrival fix `a0691e12-746a-4ba0-bb46-2d0ac45ba9fc` reached Railway SUCCESS; public health HTTP 200/status ok/exact version `cci-arrival-block-2026.10.29.1`. Staged 46 focused backend tests and six turn integration tests passed. The screenshot reproduction yields 18:39 + 3h20 = 21:59 destination local on Oct 29, replacing a stale Oct 30 card date; timezone-crossing/overnight checks passed. An initial broader run exposed independent inbound-arrival estimates being overwritten; correction now applies only with a departure estimate/actual OUT or existing automatic turn, preserving independent inbound updates; all six integration tests then passed. Final date-rendering regression, template JS and isolated startup/health reran successfully after the display-date amendment. Four client regressions, workbook hash/source-match/clean-artifact checks passed. No authenticated live pilot record or Apple visuals inspected; no actual OOOI edits. Reload CCI. Rollback 25bb1844-93f4-481c-85f0-e0c922d386c8 preserving event corrections. Final documentation backups .backups/20261029T230028046591Z/.

## 2026-10-29 — Preserve block duration in turn-delayed arrival

- Screenshot showed PLS 18:39 → PHL 01:57 despite a displayed 3h20 block. Turn propagation independently shifted an already delayed arrival estimate, allowing departure and arrival delays to diverge. Uncompleted arrivals now use departure delay once plus dispatch block duration (published duration/clock fallback), with station timezone conversion. Save corrected arrival estimates even if no additional turn delay is needed; actual IN/completed records remain unchanged.
- Files: server.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; backups .backups/20261029T225730678269Z/. New tests/test_arrival_block.py has no prior version. No schema changes or bulk production event edits. Validation/deployment pending; live user's actual record uninspected. Rollback 25bb1844-93f4-481c-85f0-e0c922d386c8 preserving recorded corrections.

Deployment verified: MOT/block correction `25bb1844-93f4-481c-85f0-e0c922d386c8` reached Railway SUCCESS; public /health returned HTTP 200/status ok/exact version `cci-mot-block-2026.10.29.1`. Exact staged 44 backend tests passed, including PHL–PLS round-trip published blocks 3.10+3.14=384 minutes despite delayed clock spans, turns excluded from block, actual duration precedence and MOT remaining a time even if limit metadata is exceeded. Four client regressions, template JS, isolated startup/health, current master hash, source-match and clean-artifact checks passed. The 3.10/3.14 fixture reflects inspected legacy route data, not verified current production OOOI; no pilot events or workbook rows were changed. Reload CCI. Live authenticated/device visuals remain unverified. Rollback bebda269-46a3-4c25-addd-166b2bc61118 preserving user corrections. Final documentation backups .backups/20261029T225510260356Z/.

## 2026-10-29 — Restore MOT and use published block durations

- Removed projected/recorded flight-time warning text replacing MOT and the added daily flight-total label, as requested. MOT remains its dated local/Zulu time; limit metadata remains available without replacing the time.
- Unflown legs now use explicit published pairing block (H.MM), then dispatch flight_time, before paired clock fallback. Delayed estimated clock spans no longer override an existing block duration. Completed actual OUT–IN remains authoritative; 30-minute turns affect countdown only. Current master legacy row identifies PHL–PLS 3.10 and return 3.14 (6h24), matching user's approximate duration; production event totals were not directly inspected.
- Files: server.py, tests/test_fdp_history.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; backups .backups/20261029T225005635619Z/. No new files, schema changes or event edits. Validation/deployment pending. Rollback bebda269-46a3-4c25-addd-166b2bc61118, preserving event corrections.

Deployment verified: FDP/history fix `bebda269-46a3-4c25-addd-166b2bc61118` reached Railway SUCCESS; public /health HTTP 200/status ok/exact version `cci-fdp-history-2026.10.29.1`. Exact staged 43 backend tests passed, including completed-day IN comparisons, expired-day missing-IN status, genuine late IN, isolated delayed departure without 23-hour inflation, paired estimates, actual duration precedence and projected/recorded warning totals. Four existing client checks, template JS, isolated boot/health, master hash, source-match and clean-artifact scan passed. No production event edits or authenticated pilot record inspection; current PHL–PLS actual totals cannot be established from screenshot alone. Reload scorecard for recorded/planned breakdown. Apple visual QA remains unverified. Rollback `68b2d812-1f80-4462-8298-4c524b1010f0`, preserving event corrections. Final documentation backups .backups/20261029T224652459796Z/.

## 2026-10-29 — Correct historical FDP and explain flight-time warnings

- Screenshot showed old duty days accumulating 42h/15h over against the current clock. Signed-day scorecard now uses the same dated deadline as MOT, compares completed days to final recorded IN and labels expired days missing final IN without claiming a confirmed exceedance.
- Fixed mixed-source planned duration: a lone delayed OUT cannot combine with old scheduled IN and wrap a short flight toward 24h. Use paired estimates, paired schedules or pairing clocks. Flight warnings distinguish projected vs recorded totals and show the total/limit; day explanation shows actual plus planned components. No limits increased and no events invented.
- Files: server.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; backups .backups/20261029T224502942034Z/. New tests/test_fdp_history.py has no prior version. No database/schema/migration or bulk production edits. Local/staged validation/deployment pending; screenshot alone does not establish actual current-day flight totals. Rollback 68b2d812-1f80-4462-8298-4c524b1010f0, preserving event corrections.

Deployment verified: per-leg OOOI selector `68b2d812-1f80-4462-8298-4c524b1010f0` reached Railway SUCCESS. Public /health returned HTTP 200/status ok/exact version `cci-oooi-leg-picker-2026.10.29.1`. Exact staged 39 backend tests passed, including owner-filtered choices, correction/clear of an earlier flight, no changes to the current flight and denial of another owner's record. Four client checks (leg picker, native inputs, disruption controls, DECS), template JS, isolated startup/health, master hash, source match and clean-artifact scan passed. Live authenticated selection and Apple-device visuals remain unverified; no production flight events were edited. Reload and use View scorecard → Flight to correct. Only saved flight records are selectable. Rollback `afc045f6-ae09-43a4-ac64-710dfc6d3596`, preserving later user corrections. Final documentation backups .backups/20261029T224144854449Z/.

## 2026-10-29 — Select the exact flight for OOOI correction

- Added owner-filtered /flight-time/legs and a native Flight to correct select above the scorecard. Labels include event/departure date, flight, route, sequence, duty day and recorded state. The editor loads/saves/clears the selected flight, preserves selection after save/polling and updates Overview clocks only when editing the current flight. Includes all saved owned records, including earlier flights; unsaved pairing legs must first be generated.
- Files: server.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; backups .backups/20261029T223941978878Z/. New tests/test_oooi_leg_picker.py and tests/oooi_leg_picker.cjs have no prior version. No schema changes or bulk event edits. Validation/deployment pending; Apple-device visuals remain unverified. Rollback afc045f6-ae09-43a4-ac64-710dfc6d3596, preserving user event corrections.

Deployment verified: native OOOI editor `afc045f6-ae09-43a4-ac64-710dfc6d3596` reached Railway SUCCESS; public health returned HTTP 200/status ok/exact version `cci-native-oooi-2026.10.29.1`. Exact staged 38 backend tests passed, including prior-day OOOI correction replacing a 26-hour record with 2 hours without duplicate counting and rejection of invalid chronological edits. Native-editor, disruption-controls and DECS client checks passed; template JS, isolated bundle boot/health, current-workbook hash, source-match and clean-artifact checks passed. New files: tests/test_oooi_correction.py and tests/oooi_native.cjs. No authenticated live pilot events were edited; Apple-device appearance remains unverified. Reload CCI and open Flight time via MOT to correct each event's UTC day/time. Rollback `7a66c4b1-120e-4b03-80f2-83cc2631b738`; preserve user event corrections. Final documentation backups .backups/20261029T223314934955Z/.

## 2026-10-29 — Native OOOI date/time correction

- Changed server.py Flight time editor to native HTML date/time controls, providing platform pickers on Apple browsers. All four OOOI dates and times are editable and explicitly UTC; existing events load in UTC. Removed automatic IN-date rewriting so correcting yesterday cannot silently change another event's day. Unrecorded events default to the saved OUT day where available. Native change events mark edits dirty to protect them from polling refreshes. Existing owner/ordering/future validation remains enforced; save replaces actual/completed events and recalculates history.
- Files: server.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; backups .backups/20261029T223113195848Z/. New focused client/backend regression files have no prior versions. No schema/migration or bulk production event edits.
- Validation and deployment pending. Apple-device visual inspection unavailable; platform-native rendering is browser controlled. Rollback prior deployment 7a66c4b1-120e-4b03-80f2-83cc2631b738 or restore backups, preserving subsequent user corrections.

Deployment verified: Railway `7a66c4b1-120e-4b03-80f2-83cc2631b738` reached SUCCESS; public /health returned HTTP 200/status ok/exact version `cci-disruption-oooi-2026.10.29.1`. Both this OOOI/MOT fix and the preceding matching-SimBrief-date fix are included. Exact staged validation: 37 focused backend tests passed; DECS/disruption controls/pairing edit client checks, template JS, isolated boot/health, current-master hash, source-match and private-artifact checks passed. Simulator-only MTOW/A339 checks remain unavailable because local NACCloseout.operational_clock is missing; unrelated simulator files were not changed. No live authenticated OOOI record or SimBrief OFP was inspected; retained original records resolve on reload, while actually deleted events cannot be reconstructed. No schema migration, bulk data edit, flight signing or recovery acceptance in production. Rollback deployment `e9c5b32f-14a2-4ae6-8b1b-8d092303ca44`. Final documentation backup `.backups/20261029T222711144765Z/`; retained implementation snapshots `.backups/20261029T222439536213Z/` and `.backups/20261029T222502354684Z/` (older versions rotated to retain two).

## 2026-10-29 — Preserve disruption OOOI and MOT history

- Inspected cause: starred recovery sequences were excluded by exact sequence-number matching, hiding original retained-flight OOOI/FFD records and allowing blank duplicate generation. No evidence of deletion in recovery acceptance.
- Changed server.py: resolve original records only across the unchanged same-day flight/route prefix of a starred repair and same trip start date; regenerate retained flights into their original record; prioritize actual-event records over old blank duplicates; use active repaired duty on Overview; preserve recorded duty start on accepted recovery. Replacement flights and unrelated trips cannot inherit events. Existing repairs resolve retained records without migration.
- Files: server.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; new tests/test_disruption_oooi.py (no prior version). Initial backups .backups/20261029T222406490327Z/; intermediate backups .backups/20261029T222502354684Z/ and timestamped snapshots. No schema changes or bulk production data writes. Prior SimBrief-date fix remains included.
- Validation: focused retained-record, OOOI preservation, actual-block MOT, replacement/unrelated-flight exclusion and regeneration regression passed locally. Staged broader checks/deployment pending. Actual production pilot record has not been inspected; missing/deleted events are not invented. Restore prior source backup or prior deployment for rollback.

## 2026-10-29 — Use SimBrief date for undated disruption flights

- Production traceback identified a DECS viewer failure: strict flight identity raised ValueError for an undated pairing-generated flight, causing HTML 500. User requested using the SimBrief date.
- Owned-flight reads now fill a missing departure date from the configured account's matching SimBrief OFP (flight number plus normalized origin/destination). Existing dates stay intact. Only departure/date/source fields are filled; schedule clocks, assignment and signatures are preserved. Uses the existing 15-second OFP cache and briefly throttles failed lookups. No unrelated OFP date or computer-date fallback.
- DECS viewer handles genuinely undated flights as a read-only summary/XML with an explicit Sync notice and null date, suppressing takeoff/acceptance identity until dated. Aircraft connection creation validates the date before token mutation and returns 409 rather than 500; device exchange remains strict.
- Files: server.py, aircraft_exchange.py, tests/test_decs_packet.py, tests/decs_packet.cjs, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md. Initial prior versions `.backups/20261029T183358105670Z/`; subsequent steering snapshot retained in timestamped backups. New tests/test_simbrief_disruption_date.py has no prior version. No schema migration or bulk/administrator flight-data edits; missing-date enrichment runs only on subsequent owned-flight reads.
- Local checks: five SimBrief date integration tests and six DECS regressions passed (PHL–PLS missing-date reproduction, matching/mismatched OFP, dated-record preservation, failure throttling, owner boundary, strict device identity and no token mutation); DECS client and template JS passed. Exact staged exchange checks/deployment pending. No production signing, aircraft loading or SimBrief dispatch performed.
- New clean stage /private/tmp/fos-simbrief-date-deploy-20261029 derives from current verified disruption-controls production; preserves Include/manual picker, fresh-pairing recovery, latest single master/fleet and release format. Release cci-simbrief-date-2026.10.29.1; rollback `e9c5b32f-14a2-4ae6-8b1b-8d092303ca44`. Source rollback must preserve any subsequently enriched flight dates.

Deployment verified: disruption controls `e9c5b32f-14a2-4ae6-8b1b-8d092303ca44` reached Railway SUCCESS. Public `/health` returned HTTP 200/status ok/exact version `cci-disrupt-ui-2026.10.29.1`. Exact staged validation: all 11 fresh-builder/Include/manual-selection tests passed; 69/70 focused unittest cases passed overall, with only the previously documented legacy direct-route-order assertion failing. All 12 JavaScript regression files, template syntax, fleet/pairing launcher checks, isolated boot/health, current-master hash, source-match and private-artifact scans passed. Required-airport candidates are prioritized ahead of the bounded departure cap. No production recovery acceptance, flight-state writes, schema migration or authenticated/device visual verification performed. Reload CCI for the controls; the single updated master/fleet/release-format safeguards are retained. Rollback `1f608a65-8457-45bc-aa78-49e0a8b55929`. Final documentation backup `.backups/20261029T171239221689Z/`.

## 2026-10-29 — Include airports and searchable fresh-day flight choices

- Added optional Include airports to disruption recovery: accepts/deduplicates up to 12 IATA/ICAO codes; all requested airports must occur from the recovery start through the selected replacement flying. Required-airport progress is retained in beam profiles and enforced in fallback, preview and acceptance. Manual prefixes satisfy already visited requirements; unrelated completed flying does not. Unknown/malformed airports return a readable validation error.
- Manual choices now search the complete legal flight pool before a 100-per-duty-choice cap, with soonest departure/local clock/flight number/destination/block sorting. Options-only requests avoid rerunning the automatic rebuild. Debounced search updates the choices in place, ignores stale responses and keeps the input node. Selecting a leg clears the consumed search.
- Fresh-duty choices allow the next occurrence of every timetable departure clock after minimum rest, using a MIN_REST+24h search window instead of the old 30h heuristic cutoff. The first flight starts the new report/FDP clock; minimum rest, same-duty connection and flight/duty/block limits remain enforced. No timetable, database/schema or production flight-state edits.
- Files: server.py, pairing_edit.py, tests/test_rebuild_pairing.py, scripts/check_all.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md. Prior versions `.backups/20261029T170050600764Z/` and subsequent timestamped snapshots (check-runner snapshot printed during validation). New tests/disruption_controls.cjs has no prior version and is included in standard checks.
- Local validation: all eleven fresh-builder/Include/manual picker backend tests passed, including Include rejection/normalization/fallback/manual-prefix/acceptance, full-pool filtering and a 33.5h-rest fresh first flight; disruption and edit tests passed. New client regression verifies Include payloads, independent flight search, retained input, stale-response isolation, sort and acceptance payload. Template JS and prior recovery DOM harness passed. Existing large-network direct-route-order assertion remains the previously documented failure. Exact staged checks and rollout pending; no authenticated production/device UI verification.
- New clean stage /private/tmp/fos-disruption-controls-deploy-20261029 derives from current verified single-workbook production, retaining updated master/fleet/release-format and upload safeguards. Release cci-disrupt-ui-2026.10.29.1; rollback `1f608a65-8457-45bc-aa78-49e0a8b55929`. Restore source from backups or redeploy rollback while preserving subsequent edits.

Deployment verified: single-master release `1f608a65-8457-45bc-aa78-49e0a8b55929` reached Railway SUCCESS; public `/health` returned HTTP 200/status ok/exact version `cci-network-2026.10.29.1`. The uploaded root workbook exactly matches local SHA256 `3118c4330e1541d941e4e48101da8ae73b536af9f1fce41fe31ad377de8e0432`. Staged Network and route-handler checks returned 5,865 total entries and updated PHL–CMH 5454 0830–1020, PHL–SFO 3222 1100–1416, MIA–MTY 3306 1026–1153. All 22 focused unittest cases, fleet/pairing launcher checks, template JS, Network/pairing-search client checks, shell syntax, isolated boot/health, workbook hash and clean-artifact scans passed. Production container inspection via Railway SSH could not run because this host has no SSH key; no key or account permissions were changed. Live authenticated Network UI was not inspected. Reload CCI to request the updated timetable. No database/schema or live flight-state edits. Rollback: `8891cf34-b3b0-4293-a141-d68dfa689e96`. Final documentation backup: `.backups/20261029T165827697764Z/`.

## 2026-10-29 — One workbook and current Network timetable

- Root cause: recent clean runtime stages retained an older master workbook (2,949 populated Smart Routes rows/5,787 directional Network entries), while the current local workbook has 2,988 rows/5,865 entries. The updated saved timetable was missing from deployment, rather than from Network filtering.
- The root NAC SMART ROUTES.xlsx is now the only working master. Confirmed root/data copies have identical formula/value grids across all 12 worksheets, then backed up both and removed data/NAC SMART ROUTES.xlsx. Root workbook bytes remain unchanged. Legacy CSV files remain explicit legacy inputs only, not runtime fallbacks.
- Both fleet and pairing launchers now use the current-workbook/isolated-startup preflight. Missing/stale workbooks and duplicate data-folder workbooks stop publication. Pairing launcher also carries railway.json/Procfile and the shared dependency/bootstrap check.
- Files changed: scripts/check_deploy_bundle.py, tests/test_deploy_bundle.py, upload_pairings.command, tests/test_pairing_upload.py, tests/test_master_workbook.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; removed redundant data/NAC SMART ROUTES.xlsx. Backups `.backups/20261029T165531825647Z/`; prior initial preflight versions `.backups/20261029T165324845950Z/`. No new project files or database/schema changes. Restore the duplicate from backup only if rollback requires it.
- Validation: duplicate/stale/missing master gate tests and pairing launcher checks passed. Root/data workbook cells/formulas matched before deletion; Network returns 5,865 entries from the current master, and qualified NAC 320/737 and EMY E145/E175 loader checks passed. Six unscheduled entries with blank clocks remain unchanged in the workbook (all-fleet strict loader rejects them; no schedule times were invented). Exact staged checks/deployment pending. No production pairing/flight edits or saved-document regeneration.
- New clean stage /private/tmp/fos-network-master-deploy-20261029 derives from verified fresh-pairing production, overlaying current root master, preflight/launcher checks and marker/docs only. Release cci-network-2026.10.29.1; rollback `8891cf34-b3b0-4293-a141-d68dfa689e96` restores the prior timetable/runtime. No runtime UI/recovery implementation changes in this release.

Deployment verified: fresh-pairing release `8891cf34-b3b0-4293-a141-d68dfa689e96` reached Railway SUCCESS. Public `/health` returned HTTP 200/status ok/exact version `cci-fresh-pair-2026.10.29.1`. Exact staged checks: all six fresh-pairing tests passed, including both own imported and shared-library donor borrowing with source/cache preservation. In total 56/57 focused unittest cases passed; only the previously documented legacy direct-route-order assertion fails. Fleet validation, all 11 JavaScript regressions, template syntax, isolated bundle startup/health, clean-artifact and source-match scans passed. No database/schema changes, source pairing deletion, live crew allocation or production recovery acceptance performed; authenticated production/device UI remains unverified. Reload CCI and start a new preview. Rollback: `dfab121a-dc4d-4710-bd1b-e3939000fe38`. Final documentation prior versions: `.backups/20261029T164507266202Z/`.

## 2026-10-29 — Build a fresh, fuller pairing after disruption

- Purpose: prioritize remaining original duty days, then flight count, then block credit, instead of the quickest/simple route home. Searches can revisit airports and continue after an early base arrival; a flight occurrence cannot be used twice. Existing duty/rest/connection/block limits still apply, and all proposals are replayed before acceptance.
- Eligible donor flights come from the current pilot's other imported pairings and shared library packs for the same operator and fleet qualification, across bases. Pack filtering occurs before loading sequence JSON. Donor timetables are copied into a request-local network; donor records/shared cache remain unchanged. Source pairing references display on proposals and persist on accepted legs. Completed flying stays in place.
- UI: Build a fresh pairing is primary; original planned continuation remains secondary. Defaults to filling the original remaining duty-day window. A bounded search may return shorter options; the existing two-extra-period return fallback is used only when no legal return is found in that window. No live crew-allocation model or source pairing deletion is introduced.
- Files: server.py, pairing_edit.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md. Prior versions `.backups/20261029T163627807919Z/`. New tests/test_rebuild_pairing.py has no previous version. No database/schema changes.
- Local validation: six fresh-builder tests passed, covering day/flight/block ranking, revisits, duplicate occurrence protection, continuation from base, empty initial day, cancellation/fallback, qualified donor selection and authenticated preview/accept with donor/cache/prefix preservation. Master-network check returned 3 duty days/10 replacement flights in about 0.4 seconds. Template JavaScript, recovery DOM checks, disruption and pairing edit checks passed. Prior recovery-route suite retains its known unrelated direct-route-order assertion failure. Exact staged checks/deployment pending; production user acceptance/device visuals remain unverified.
- New clean stage `/private/tmp/fos-fresh-pair-deploy-20261029` derives from verified current recovery-fix production, preserving release-format, fleet and startup safeguards. Release cci-fresh-pair-2026.10.29.1; rollback `dfab121a-dc4d-4710-bd1b-e3939000fe38`. Restore backed-up files or redeploy rollback version, preserving any later changes.

Deployment verified: recovery fix `dfab121a-dc4d-4710-bd1b-e3939000fe38` reached Railway SUCCESS. Public `/health` returned HTTP 200/status ok/exact version `cci-recovery-fix-2026.10.29.1`; live shared stylesheet matches staged bytes. Latest release-format/two-row navlog and unchanged fleet roster/artwork were retained. Exact staged checks: 50/51 focused unittest cases passed (only the pre-existing large-network direct-route-order assertion fails), fleet launcher validation, all 11 JavaScript regressions, template syntax, isolated boot/health, shell syntax and private-artifact scans passed. Fleet validation helper `upload_fleet.py` was added unchanged to staging after an initial staged launcher test identified its absence; that check then passed. No database/schema or production flight-state writes; authenticated production recovery acceptance/device visuals remain untested. Reload CCI and start a fresh recovery preview. Rollback: complete restored deployment `cf5e6945-a4f4-470f-8372-de9f2ce46e49`. Final documentation backup: `.backups/20261029T163302113544Z/`.

## 2026-10-29 — Restore CCI and correct pairing recovery identities/clocks

- Incident: fleet upload `2ff28ebe-6b30-4b29-a92d-7a2f236955c5` crashed on missing `takeoff_payload.py`. Restored complete verified layout package as `cf5e6945-a4f4-470f-8372-de9f2ce46e49` (Railway SUCCESS); public HTTP 200/status ok/version `cci-layout-2026.10.29.2` verified. The same fleet roster/artwork is present in the complete package.
- Recovery now overlays the assigned pairing's flight/route/published clocks onto a request-local qualified network without changing shared caches. Published elapsed arrival time stays separate from block credit throughout recovery pricing, replay and automatic/legacy continuation. Authorized delays move that elapsed span. Planned-number fallback substitution is removed; planned flying appears before explicitly labeled alternatives.
- Fleet launcher now includes railway.json/Procfile and completes missing local import dependencies, then requires isolated startup/health before upload. Reproduced against the failed upload bundle: six missing runtime modules were restored and startup passed. New scripts/check_deploy_bundle.py and tests/test_deploy_bundle.py have no prior version.
- Changed: server.py, pairing_edit.py, upload_fleet.command, tests/test_recovery_routes.py, tests/test_fleet_upload.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; backups `.backups/20261029T162728911600Z/`. New clean stage `/private/tmp/fos-recovery-fix-deploy-20261029` starts from the complete verified layout package; source before this fix matches that package. No database/schema changes or live flight-state edits.
- Local validation: new authenticated preview/accept retains assigned flight 200 at 1300–1430 despite changed master clocks; pairing-cache isolation, authorized delay, published-arrival/credit separation and no silent substitution tests pass. Recovery suite: 23/24 pass, with only the previously reproduced direct-route-order assertion failing. Deployment-preflight repair/failed-boot tests, fleet launcher checks, template JS and recovery DOM interactions pass. Staged checks and final fix rollout pending. Rollback: complete restoration deployment above; authenticated production/device UI remains unverified.

## 2026-10-29 - Keep all navlog fixes to two rows

- Corrected the previous name wrapping: every fix occupies exactly two rows. Step labels split BOTTOM OF / STEP DESCENT and TOP OF / STEP CLIMB, suppressing a redundant separate SD/SC label. Navaids retain name on row one and identifier on row two; long names fit within the name cell by reducing that label's font, without affecting numeric columns. Ordinary TOC/TOD and airport identifiers remain on row two.
- Files: MASTERLOG.py, tests/test_release_reference_layout.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md. Prior versions: .backups/20261029T152517097859Z/. New output/pdf/navlog-two-row-QC.pdf is a reconstructed visual review; no prior version applies. Source PDF documents and live flight data remain unchanged.
- Validation: 12 focused row geometry/pagination/PDF checks passed; six-case preview visually inspected. Exact staged checks and deployment pending. Release cci-layout-2026.10.29.2; new clean stage /private/tmp/fos-layout-two-row-deploy-20261029 derives from the verified .1 package with only the above source/test/marker/docs overlaid. Rollback 876579e5-19cb-4de9-87dc-f795052cb451. No schema/data migration. Existing PDFs require Sync after deployment.

Deployment verified: 876579e5-19cb-4de9-87dc-f795052cb451 reached Railway SUCCESS. Railway healthcheck passed; public /health confirmed status ok/version cci-layout-2026.10.29.1. Exact staged 51 focused tests, startup/health, syntax and clean-package/source-match checks passed. Current disruption server, recovery source and CSS matched the previous successful production package and were preserved. Final four-page reconstructed layout review was rendered and inspected; no authenticated production PDF regeneration was performed. Reload CCI and Sync saved release/TPS PDFs. No schema/data migration or production flight-state edits. Rollback d789aff0-26cd-4940-8c1d-79beceda915e. Final documentation prior versions: .backups/20261029T124136402201Z/.

## 2026-10-29 - Map, NOTAM label and navigation log reference pass

- Compared supplied real release navlog p5, chart p8 and NOTAM p9 against the supplied PHL-PDX release. Map and NOTAM pages now use reference A4 landscape proportions. Chart mastheads include chart kind, flight, route, departure date, tail and explicitly labeled OFP issue time when available; imagery remains the supplied SimBrief image, without claiming to reproduce the reference chart provider.
- NOTAM pages carry flight identity and document timestamp even before an airport block, plus Page n of total section pages. Airport role/name positions follow the reference. Long notice bodies now continue across columns/pages with identity repeated, rather than being truncated; full header fields fit their cells. Running labels use portable Helvetica.
- Navlog uses explicit named columns from XML instead of token-length guesses: missing course, long elapsed times and remaining distances stay in their own cells. Full fix names wrap; numeric headings align with their values. Reference table margins/column proportions and real continuation-page counts replace earlier geometry/counting. Manual/image breaks no longer increment page numbers without turning a page.
- Files: MASTERLOG.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; new tests/test_release_reference_layout.py and output/pdf/release-map-notam-navlog-QC.pdf have no prior version at creation. Baseline backups .backups/20261029T123144905228Z/, including baseline.zip retained for rollback despite per-file two-version rotation. Later source/preview revisions are in timestamped .backups directories; latest preview prior version .backups/20261029T123857994012Z/.
- Validation: 51 focused local unittest checks passed, including five new column/continuation/identity/A4/map checks, plus Hawaiian renderer smoke. Four review pages were rendered and visually inspected; preview-only PDF merge retains source readers to preserve independent font resources. Exact staged checks and deployment pending. New release cci-layout-2026.10.29.1; clean stage /private/tmp/fos-layout-deploy-20261029 derives from verified disruption release, overlaying only MASTERLOG.py, focused tests, marker and docs. Rollback d789aff0-26cd-4940-8c1d-79beceda915e. No database/schema or live flight-state changes. Regenerate cached release PDFs with Sync after deployment.

Deployment verified: `d789aff0-26cd-4940-8c1d-79beceda915e` reached Railway SUCCESS. Public `/health` returned HTTP 200, status ok and exact version `cci-disruptions-2026.10.29.1`; live overview.css matches staged bytes (SHA256 a51fb20ddc56a80812446c2cbe6115574942760e400331054586e8170c3b14bb), and login requests stylesheet v9. Staged checks: 38 of 39 focused backend tests passed; only the previously reproduced large-network route-ordering assertion failed. All 11 JavaScript regression files, template syntax, startup/health and clean-package scan passed. No authenticated production acceptance or physical-device UI verification performed. Reload CCI to load the new interface. Rollback: `1ee6b6b0-7a45-42b2-90ad-7e9d72995151`. Final documentation backup: `.backups/20261029T122529582333Z/`.

## 2026-10-29 — Deploy disruption remainder builder and compact UI

- Prepared cci-disruptions-2026.10.29.1 for existing Railway mobilefos production. Full remaining planned pairing-day preview, automatic completion after manual choices, and compact accessible recovery UI. No database/schema changes or production flight mutation.
- Clean stage `/private/tmp/fos-disruptions-deploy-20261029` derives from verified production `cci-release-qc-2026.10.29.1`, overlaying only server.py, pairing_edit.py, static/overview.css, tests/test_recovery_routes.py, marker and workflow records. New stage has no prior version; private configuration, databases, backups and Git metadata are excluded.
- Release/record backups: `.backups/20261029T122328824171Z/`; implementation backups recorded above. Rollback deployment: `1ee6b6b0-7a45-42b2-90ad-7e9d72995151`. Staged verification and deployment pending. Known pre-existing large-network route-ordering assertion documented above; live authenticated/device UI verification remains unavailable.

## 2026-10-29 — Simplify the disruption recovery interface

- Purpose: reduce taps and visual clutter when finding and reviewing a recovery.
- Files: `server.py`, `static/overview.css`, `README.md`, `CHANGELOG.md`. Prior contents saved under `.backups/20261029T081552832548/` with matching relative paths. No new project files or database changes; unrelated working changes preserved.
- UI: compact change-flight disclosure; two-column event choices; direct Find recovery options action with secondary Save report only; first suggested route expanded; keyboard-accessible route and flight buttons; manual options grouped in a disclosure that opens when automatic choices are unavailable. Tighter spacing, wrapping route details, mobile layout rules and larger review checkbox. Acceptance review remains required. CSS asset version advanced to refresh cached styles.
- Validation: template JavaScript syntax check, existing pairing edit client check and disruption report test passed. Temporary Node DOM harness verified collapsed selected flight, four event choices, direct preview handler, route expansion attributes/toggling and automatic manual fallback. No permanent tests added for this reversible presentation change.
- Limits: browser visual verification could not run because local browser use is disabled in Work settings. No live deployment or production acceptance performed. Restore the affected files from the backup directory to roll back, preserving subsequent edits.

## 2026-10-29 — Auto-build the remaining disrupted pairing

- Purpose: rebuild all remaining published pairing days in one preview and allow automatic routes home after manual recovery selections.
- Files: `server.py`, `pairing_edit.py`, `tests/test_recovery_routes.py`, `README.md`, `CHANGELOG.md`. Prior working contents saved locally under `.backups/20261029T081308488516/` with matching relative paths; existing unrelated work preserved. No new project files or database changes.
- Behavior: planned continuation includes later duty days and layovers; partial continuation states where it stopped. Route-home suggestions extend existing picks. Cancellation exclusions remain enforced during cascade replay and expire after rest. Acceptance still replays and validates the entire selection.
- Validation: recovery suite ran 19 tests: 18 passed, including new multiday cascade/API preview and manual-prefix completion coverage. Existing `test_large_network_phx_has_domestic_recoveries` fails because the first route is PHX–AUS–SFO instead of direct PHX–SFO; reproduced with the backed-up pre-change `route_home` implementation. Disruption report test, pairing edit flow test, client regression, and template JavaScript checks passed.
- Limits: no live browser or production acceptance performed. Route-home search retains its existing time/expansion limits and may find no complete route; partial planned results require further recovery. Roll back by restoring the affected files from the backup directory (preserving any subsequent edits).

Deployment verified: 1ee6b6b0-7a45-42b2-90ad-7e9d72995151 reached SUCCESS. Railway healthcheck passed; public /health returned status ok and exact version cci-release-qc-2026.10.29.1. Exact staged 54 tests and in-memory startup/health passed; source syntax and scoped whitespace checks passed. FI reference preview was rendered and visually checked after removing its extra introductory page; intermediate preview backup .backups/20261029T112816477383Z/. Final documentation prior versions: .backups/20261029T112928912980Z/. No production flight mutation or saved-document regeneration performed. Reload CCI and use Sync to rebuild cached release/TPS PDFs. Rollback: 8f26a336-5245-47ca-9199-108dbec4f606.

## 2026-10-29 - Real-release comparison and combined QC deployment

- Compared supplied ENY3936 release (41 pages), including release/fuel/time analysis, FI, map and document boundaries. No TPS appears in this attachment; A321 TPS checks remain based on the earlier supplied PDFs and controlled tests. Reference values are examples, not runtime defaults.
- Fixed FI timing/fuel provenance: SKDBLK uses schedule, FLIPLN uses OFP planned air/block/taxi values, arrival fuel uses plan_landing. Recorded timezone-aware OOOI events populate actual clocks/durations; missing actuals, actual fuel, door-open and PREOFF data remain dashes. Planned passenger count is labeled PAX PLANNED. Removed invented delay offsets and actual load values. Retained prior map/TPS separation, heading and ATOW fixes.
- Files: fos_pages.py, release_schedule.py, tests/test_release_schedule.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md. Prior versions: .backups/20261029T112615813770Z/. New output/pdf/release-QC-reference-pass.pdf reconstructs FI plan values solely for review; no original release XML was available and no prior version applied at creation.
- Validation: 46 focused local tests passed, including reference schedule 02:22 versus plan 02:18, actual OOOI 02:09 and unknown/partial actuals. Exact staging checks and deployment pending. Release cci-release-qc-2026.10.29.1; clean stage /private/tmp/fos-release-qc-deploy-20261028; rollback 8f26a336-5245-47ca-9199-108dbec4f606. No database/schema changes or production flight mutation. Regenerate saved PDFs with Sync after deployment.

## 2026-10-28 - Deploy release QC fixes

- User authorized deployment of schedule SKDBLK, map/TPS separation, header alignment and planned-runway ATOW fixes. Release cci-release-qc-2026.10.28.1; rollback is current successful deployment 8f26a336-5245-47ca-9199-108dbec4f606. Preserve current DECS/dispatch runtime source.
- New clean package /private/tmp/fos-release-qc-deploy-20261028 uses current local runtime import graph, release formats, tables, fonts/static assets, fleet assets and saved timetable. Local databases, config.json, environment files, backups, PDFs and Git metadata excluded. No database/schema migration, account changes or saved-release regeneration.
- Files: .release-version, DEPLOYMENT.md, CHANGELOG.md. Prior versions: .backups/20261029T035738702648Z/. New staging package has no prior version. Previous 52 focused tests and rendered QC preview passed; exact staged checks and live deployment verification pending. Existing PDFs require Sync after deployment.

## 2026-10-28 - Release QC: published SKDBLK, map separation and ATOW

- Validation complete: 52 focused unittest cases passed (44 schedule/TPS/PDF/identity/contract, 8 redispatch/loadplan), plus the fixed-column script, Python compilation and launcher syntax checks. Offline full FlightKeys/FOS parses print SKDBLK 05:58 and preserve FLIPLN 05:51. The first map regression exposed an extra blank page; image start logic was corrected and the final four-page regression passes. No production OFP fetch or flight mutation performed.
- New output/pdf/PHL-PDX-release-QC-preview.pdf was reconstructed from supplied PDF values, a supported LEAP-1A33 test engine and the saved schedule; no original source XML was available. The controlled PHL case verifies 203.1 ATOW with a lower omitted candidate and restriction messages for 35/17. All three preview pages were rendered and visually inspected; final engine correction was re-rendered. This is a review artifact, not a regenerated dispatch release. No prior version applied at creation; intermediate preview backed up in .backups/20261029T035341872205Z/.
- Follow-up source/test backups: .backups/20261029T034919041938Z/ and .backups/20261029T035050553272Z/. Initial source/docs/test baseline is preserved in local .backups/20261029T034651289904Z/qc-baseline.zip for task rollback even after per-file two-version rotation. Final README/changelog prior versions: .backups/20261029T035453614709Z/; the subsequent log correction also retains a timestamped prior version. Restore the baseline archive and original launcher backups to roll back source changes. Fractional UTC offsets now retain minutes when printing local clocks. New schedule module is included in both launchers; fleet launcher also includes its schedule reader/workbook dependencies.

- Correct release schedule precedence to preserved pairing, unique saved master flight/route, stored schedule, then SimBrief. Keep dispatch estimates and original XML intact. FI uses the same scheduled block without its fabricated extra minute.
- Finish the landscape image page before switching to portrait TPS; center the A32F station/weight headings with explicit gutters. Cap ATOW against the planned runway plus structural/landing limits, rather than unrelated candidates that may later be omitted.
- Affected: new release_schedule.py and tests/test_release_schedule.py (no prior versions); MASTERLOG.py, MASTERLOG_FOS.py, MASTERLOG_JetPlan.py, release_engine.py, server.py, fos_pages.py, write_tps_section.py, tps_layout.py, tests/test_tps_requested_fixes.py, tests/test_tps_column_widths.py, tests/test_pdf_spacing.py, README.md, upload_pairings.command, upload_fleet.command and this log. Source/docs/test backups: .backups/20261029T034651289904Z/; launcher backups: .backups/20261029T034822762190Z/. Two prior versions retained per changed file.
- Inspected the relevant pages of the supplied 60-page RLS and 2-page WB: vertical profile overlaps TPS on release page 59; ATOW 162.2 is below PTOW 201.147; saved master flight 3200 PHL-PDX has 05:58 block, while the release prints 06:05. Runways below PTOW now receive restriction messages instead of numerical speeds.
- No database/schema changes, production deployment or installed simulator-plugin update. Original supplied PDFs remain unchanged. Rollback: restore backed-up files and remove the new schedule module/test; existing release caches require explicit Sync after deployment. Master lookup requires an unambiguous flight/route/operator match and explicit OFP UTC offsets.

Final deployment verified: 135e19f8-6f00-4c3c-a0f0-b6060eb75875 SUCCESS; public /health returns status ok/version cci-dispatch-2026.10.28.1. Shortened the initial oversized release label to fit the existing 32-character validator; also changed the JS digit regex to [0-9] to eliminate a Python invalid-escape warning. Node prefill and template JS checks passed again. Correction backups: .backups/20261028T170949554577Z/. Final stage: /private/tmp/fos-dispatch-schedule-20261028-final (new generated package, no prior version). No database migration or production SimBrief dispatch performed. Rollback: 50cdaf20-020a-4be4-a297-a1503a944f39.

Deployment verified: 8494ee27-88f4-417d-8eac-e17d4060d258 SUCCESS; public /health returned status ok but fell back to a73b41c because the release label exceeded 32 characters. Release/docs preparation backups: .backups/20261028T170816626160Z/; final documentation prior versions in matching timestamped backup. No production flight mutation, historical migration or live SimBrief dispatch performed. Reload CCI. Rollback: 50cdaf20-020a-4be4-a297-a1503a944f39.

## 2026-10-28 - Preserve schedule through delay and SimBrief redispatch

- Keep original internal scheduled and pairing clocks on import/merge; redispatch clocks remain estimates. SimBrief form now selects and normalizes the latest delayed estimate instead of retaining the prefilled schedule. Date-slip acknowledgement no longer replaces pairing clocks. Per user clarification, unsigned report/MOT can move; signed FFD anchor remains fixed.
- Files: server.py, README.md, CHANGELOG.md, DEPLOYMENT.md, .release-version; new tests/test_dispatch_schedule.py and tests/dispatch_time.cjs have no prior version. Source/docs backups .backups/20261028T170616474235Z/; release/docs backup is the timestamp printed for this deployment. No schema/data migration. Existing stored records normalize on next merge.
- Validation: 3 authenticated schedule/redispatch regressions, 8 display/report tests, 13 MOT tests, 5 turn integration tests, existing standalone reimport suite, four Node form checks and template JS passed. New package copies verified .2, overlaying source, marker, workflow documentation and focused tests. Live SimBrief generation not performed. Deployment pending. Rollback 50cdaf20-020a-4be4-a297-a1503a944f39.

Deployment verified: 50cdaf20-020a-4be4-a297-a1503a944f39 reached SUCCESS and Railway healthcheck passed. Public health reports cci-delay-mot-2026.10.28.2/status ok. Staged report-override and in-memory health checks passed. Release/document preparation backups: .backups/20261028T164842976758Z/. Final documentation prior versions retained in the timestamped backup from scripts/backup_files.py. Rollback: 7450aef3-e93a-49d7-a12f-f30d93e84603. Reload CCI; authenticated production signature/flight-card state remains unverified.

## 2026-10-28 - Follow-up: provisional MOT consumes every first-leg estimate

- Screenshot revealed noon departure with original 08:21 provisional MOT. _day_report_override incorrectly gated est_out on auto_turn; now reads the latest generated estimate, then pairing estimate, then generated schedule. Recorded FFD and legacy started-day protection remain authoritative.
- Files: server.py, tests/test_mobilecci_reference.py, .release-version, DEPLOYMENT.md, CHANGELOG.md. Source backups .backups/20261028T164807896047Z/; test correction backup .backups/20261028T164823317660Z/. Release/document backups are the matching timestamped backup printed for this rollout. New stage /private/tmp/fos-delay-mot-20261028-2 copies the prior clean package, overlaying server/test/marker only; no prior version.
- Validation: 8 display/report tests, 13 MOT tests and template JS passed. Noon unsigned departure reproduces report 11:00 and provisional MOT 14:11; signed report cannot move. First test expectation was corrected from 15:11 to 14:11 to match the existing table band. No schema/data migration or custom simulation-clock change. Deployment pending. Rollback: 7450aef3-e93a-49d7-a12f-f30d93e84603. Live signature state remains uninspected.

Deployment verified: 7450aef3-e93a-49d7-a12f-f30d93e84603 reached SUCCESS; public /health returned status ok and cci-delay-mot-2026.10.28.1. The first upload was interrupted after a final scan caught a disposable test database in staging; Railway recorded that attempt as FAILED (1f2e801d-be68-4a4b-a28a-122a5cc5f46c). Removed the generated test database/cache, rescanned successfully and deployed the cleaned package. No production database migration or flight-data edits performed. Final documentation prior versions: .backups/20261028T164457080238Z/. Authenticated flight-card/device verification remains unperformed; reload CCI to use the release. Rollback: redeploy 69149344-2f51-4431-9508-5a0c042f49e3.

## 2026-10-28 - Deploy delayed-time and MOT fixes

- Prepared cci-delay-mot-2026.10.28.1 for existing Railway mobilefos production. Fixes compact HHMM flight-card rendering/comparisons and PBS H.MM duration conversion in provisional MOT. Computer-clock simulation offsets are unchanged.
- Clean package /private/tmp/fos-delay-mot-20261028 created from Git archive plus current runtime import graph, launcher runtime assets and Smart Routes workbook; previous temporary release packages were unavailable. Local backups, config.json, environment files, Git metadata and databases excluded. No database migration or pairing upload.
- Validation: 26 focused local tests passed; staged 20 display/MOT tests, template JS and in-memory health/version passed. Deployment/live checks pending. Rollback deployment: 69149344-2f51-4431-9508-5a0c042f49e3.
- Files: .release-version, DEPLOYMENT.md, CHANGELOG.md; prior versions .backups/20261028T163831714899Z/. New temporary package has no prior version. Source-change backups are recorded in earlier entries. Authenticated production device behavior remains unverified.

## 2026-10-28 - Correct PBS duration units in provisional MOT

- Investigated sequence 549186 day 2: published duty 10.49 is 10h49m, but provisional MOT treated it as decimal hours, reproducing 08:41. Corrected duty, block and ground duration conversion in pbs_parser.py. Published provisional MOT now computes to 08:21; an unsigned day with first departure 09:51 and shifted report 08:51 computes to 13:02. Signed duty remains anchored to recorded FFD.
- Files: pbs_parser.py, new tests/test_mot_durations.py (no prior version), CHANGELOG.md. Backups: .backups/20261028T122053338942Z/ with matching paths. No schema or stored-data changes.
- Validation: all 13 MOT duration, absolute-deadline and FFD tests passed. Exact screenshot account/signature state was not inspected; these are local code reproductions, not a live account determination. Not deployed. Restore backed-up files after backing up current contents to roll back.

## 2026-10-28 - Format automatic delay clocks consistently

- Purpose: render compact HHMM estimates in flight cards as h:MM AM/PM and normalize clock comparisons for delay colour and superseded schedule labels. The reported 0951/1323 now render as 9:51 AM/1:23 PM.
- Files: server.py, tests/test_mobilecci_reference.py, CHANGELOG.md. Prior contents: .backups/20261028T121944168065Z/ with matching relative paths; two prior versions retained. No new files, schema changes or data migration.
- Validation: all 7 MobileCCI reference formatting tests and 6 turn projection tests passed, including the reported compact clocks, midnight/noon and equal clocks with different input formats.
- Limitations: no deployment or physical-device validation performed. Rollback: back up current contents and restore the matching prior files. Existing unrelated working changes preserved.

## 2026-10-27 - FFD refresh and CFM56-5 TPS aliases/fallback

- Backend receipt inspected: local bridge packet has ACARS acceptance matching its release. Open CCI polling previously omitted FFD; added signer/status to completion response and refreshes signed row, banner and cached/open document permission.
- CFM56-5 punctuation/short-form aliases normalize; missing variants use aircraft-specific reference CFM table with provisional metadata, starred values and a printed substitute note. Exact supported tables retain envelope limits.
- Files: server.py, SPEEDOTHER.py, thrust_fallback.py, write_tps_section.py, README.md, CHANGELOG.md. Backups: .backups/20261027T194341Z-ffd-cfm/. New regression files have no prior version. No schema migration or production flight mutation. Validation pending; no live FFD UI claim. Rollback by restoring backups. Saved TPS needs regeneration.

## 2026-10-27 - Connect aircraft OOOI to CCI actual times

- Purpose: publish validated inbound OOOI into actual_times, flight_status and completed_flight so HI117 and flight clocks consume them. Open flight polls every 10 seconds; unsaved HI117 edits are preserved.
- Files: aircraft_exchange.py, server.py, README.md; new tests/test_acars_oooi.py (no prior version). Backups: .backups/20261027T173436Z-acars-oooi/ (including prior CHANGELOG.md). No schema or database migration.
- Validation: 8 focused authenticated OOOI/FFD, HI117 and manual OOOI tests passed; embedded JavaScript checks passed; Miami/Salt Lake actual station clocks checked; scoped whitespace checks passed. Validation update backup: .backups/20261027T173509Z-oooi-validation/CHANGELOG.md. Limitation: no production receipt/deployment verified; existing stored aircraft-only events are not backfilled. Rollback: restore changed files from this backup.


## 2026-10-27 - Prepare iOS styling release

Prepared cci-ios-style-2026.10.27.1 from the last verified production package /private/tmp/fos-oneway-ffd-deploy, overlaying only server.py, static/overview.css and the release marker. Pre-styling server/CSS match that production package exactly. Icons and image assets are unchanged; this release applies shared web styles, not every Sketch symbol. No database changes. Rollback: e39f65ca-2a5a-4c40-90fb-914761eb9821. New clean stage: /private/tmp/fos-ios-style-deploy. Marker/docs backups: .backups/20261027T124422547362Z/. Local template JS, fleet navigation and six reference tests passed; dark sign-in visually inspected. Deployment and live hash validation pending. Full authenticated/device visual review remains outstanding.

Affected project files: .release-version, DEPLOYMENT.md, CHANGELOG.md. Restore matching backups to roll back local records.

## 2026-10-27 - Apply shared iOS styling throughout MobileCCI

- Purpose: use the supplied Apple iOS 27 UI Kit as the common interface reference. Sign-in and registration now load the shared stylesheet; Home and flight templates use the updated asset version. Fleet directory and sheets inherit system typography. Shared controls gain 44px minimum heights, larger form text, rounded surfaces, keyboard focus and reduced-motion/forced-color support. Operational monospace text and PDF content retain their formatting.
- Affected files: server.py, static/overview.css, README.md, CHANGELOG.md. Current prior contents backed up under .backups/20261027T124210185834Z/ with matching relative paths; helper retains two prior versions. No new project files or database changes.
- Validation: template JavaScript check passed; fleet navigation/race/focus regression passed; all six mobilecci reference-formatting tests passed. Rendered the actual authentication template with the shared stylesheet in a local browser and visually checked its dark appearance and focused username field. The Sketch component library was accessible in the browser and identified itself as Apple iOS 27 UI Kit.
- Limitations: this is a shared web styling implementation, not a pixel-exact reproduction of every Sketch symbol. Full authenticated-screen visual review, physical iPhone/iPad checks and deployment remain unverified. Roll back by restoring the matching backup files after backing up current contents. Preserve unrelated working changes.

## 2026-10-27 - Enable native pinch zoom

- Removed maximum-scale=1.0 from the flight page viewport so the browser can handle two-finger pinch zoom in the release PDF viewer. Native page zoom also scales the surrounding interface; PDF toolbar controls remain available.
- Affected files: server.py, README.md, CHANGELOG.md. Prior versions: .backups/20261027T113009559471Z/ with matching filenames. Restore these copies to roll back. No database changes.
- Validation: confirmed the flight viewport has no maximum-scale or user-scalable restriction. No gesture-prevention handlers were found in the viewer. Physical touch-device behavior and deployment have not been verified.

## 2026-10-27 - Add PDF viewer zoom

- Added zoom in/out, 50–300% presets and Fit Width to the shared release/company PDF viewer. Enlarged pages scroll horizontally and render at the selected resolution while retaining lazy page rendering.
- Affected files: server.py, README.md, CHANGELOG.md. Prior contents saved in .backups/20261027T112720867689Z/ with matching filenames. Restore these copies to roll back. No database changes.
- Validation: template JavaScript checks passed using .venv/bin/python; release sync regression passed; isolated zoom-control checks passed for steps, Fit Width, bounds and invalid input. System Python lacked airportsdata, so the template check used the project environment. Browser/device gesture and visual behavior have not been verified; pinch zoom continues to use the browser's existing behavior. Log validation update backed up at .backups/20261027T112743235767Z/CHANGELOG.md.


## 2026-10-25 - Use linked CCI EMP ID internally in WebACARS

CCI device setup now resolves the account's saved SimBrief identity to its verified numeric EMP ID, pins it at link time, and upgrades prior unbound device grants through the same owned account. No cockpit-supplied identity can replace a linked ID. Device status retains bearer authorization, expiry and owner scope. No schema change. WebACARS FROM/TO/FLT verifies the current leg; EMP ID remains an explicit release/FFD entry, with no visible SimBrief field.

Changed aircraft_exchange.py and release marker; new tests/test_cci_linked_emp.py has no prior version. Six isolated tests pass: owner alias resolution, numeric mismatch, link-time pinning, legacy upgrade, replacement-ID rejection and unauthorized access. Backups:/Users/tobygibbons/Downloads/fos-backend/.backups/20261026T013421-linked-emp. No database migration or aircraft writes. Existing bound devices retain their pinned identity. Restore the backed-up source/marker and redeploy f07f8475-af09-4c8f-80f4-c9cf450fa947 to roll back. Deployment/health verification recorded below when complete.

## 2026-10-25 - Separate WebACARS device authorization from flight initialization

- Added account-authenticated, CSRF-protected device setup without route or SimBrief entry. AOC Preflight supplies FROM, TO and numeric SimBrief ID; exact owned-flight validation binds the first verified ID to the device.
- Existing proof-key/single-use callback, 90-day expiry, flight ownership, token revocation and release acceptance remain enforced. Added a bearer-authenticated GET device-status check without an OFP fetch. No database schema change or migration.
- Affected source: aircraft_exchange.py and .release-version. Workflow/release documentation updated. Prior versions: .backups/20261025T204933641678Z/ (older backups retained).
- Validation: 6 new onboarding tests and 7 existing device regressions passed; complete staged startup/health passed. Release cci-device-2026.10.25.1 deployed successfully (c515d996-cc83-45ea-a7f3-c3a3021455a4); public health confirmed the release. The final .2 refinement refreshes the locked grant before first-ID binding so concurrent requests cannot overwrite a prior binding; 6 onboarding tests passed again. Final source backup: .backups/20261025T205352750505Z/. Production .2 rollout is pending.
- Rollback: restore backed-up files and redeploy 2b917a60-9406-4475-85ab-531e4d8f0759. New device setup requires an existing owned CCI flight as its storage anchor; authorization itself does not select or load that flight.

## 2026-10-25 - Deploy Smart Routes workbook reader

- Release cci-master-xlsx-2026.10.25.1; deployment 2b917a60-9406-4475-85ab-531e4d8f0759
  reached SUCCESS; public health confirmed status ok and the exact release.
  Builder/recovery and Network use saved Smart Routes workbook values; no CSV
  fallback or arrival rebuilding. Existing imported PBS records are unchanged.
- Rollback deployment b941e316-6863-45ec-a2db-f7be8aa20069. Clean stage:
  /private/tmp/fos-master-xlsx-deploy. Includes master workbook and openpyxl.
  No database/schema migration, pairing upload or production-variable changes.
- Source/marker/docs backup: .backups/20261025T204205499342Z. Validation: 30 focused tests passed
  in isolated runs; staged startup, health/version, workbook and Network checks passed.
  Live checks covered deployment status and public health/version; authenticated
  production scheduling was not exercised. Final documentation backup: .backups/20261025T204401973581Z/.

# Change log

## 2026-12-04 — Aviobook releases are JetPlan with TLR

- `aviobook/__init__.py`: `POST /avio/leg/<id>/release` runs MobileCCI's release generation with the layout pinned to JetPlan + TLR, whatever the operator default or the pilot's MobileCCI format setting.
- `server.py`: `_release_choice` honours a pinned layout (`g.release_choice`); a release now records its layout in the cached payload (`release_format`), and a pinned request does not serve a cached release made in another layout. MobileCCI's own `/fos/<id>/release` is unchanged.
- Validation: `tests/test_aviobook_web.py` (9 tests) and `tests/test_delta_format.py` pass; rest of suite unchanged.

## 2026-12-04 — Aviobook served at /avio on the MobileCCI backend

- Reverted the five Codex Aviobook commits (11b5101..a521d80): the `/aviobook` cookie switch, the after-request page rewrite, `static/aviobook.css` and the `templates/avio/` screens. MobileCCI pages return to their prior state.
- New `aviobook/` package: a Flask blueprint at `/avio` with Aviobook's own sign-in, launcher and OFP page. `aviobook/render.py` is the original `Aviobook.py` from the Avio repo, unchanged. Templates and icons come from the Avio repo; the manifest is scoped to `/avio/`.
- Shared backend: Aviobook signs in against MobileCCI's `users` table and keeps the SimBrief username in `users.default_simbrief_user`. The launcher lists the pilot's MobileCCI legs; opening one loads the current SimBrief OFP and requires it to match that leg's flight number, origin and destination.
- `models.py`: new `avio_flights` table (created by `create_all`, no change to existing tables). `server.py`: registers the blueprint, adds its public endpoints, and sends signed-out `/avio` pages to the Aviobook sign-in. `requirements.txt`: adds `pytz`, which the renderer imports.
- Backups: none locally; this change was made from a fresh clone and Git holds the prior versions. New files have no prior version.
- Validation: `tests/test_aviobook_web.py` (6 tests) passes. The rest of the Python suite shows the same 28 failures and 7 collection errors with and without this change. The launcher and OFP page were rendered in a local browser against the `tests/fixtures/northjet.xml` OFP. Not yet deployed.
- Rollback: revert this commit. The `avio_flights` table can be left in place or dropped.

## 2026-10-25 - Read the Smart Routes master workbook directly

- Builder/recovery and Network now read saved values from the Smart Routes tab
  in NAC SMART ROUTES.xlsx; no default CSV fallback. Published arrivals and
  departures remain authoritative, with block retained separately. Workbook
  replacement invalidates caches. Added openpyxl and included workbook/reader
  in the deployment launcher; updated README workflow.
- Affected: pairing_engine.py, network_search.py, requirements.txt,
  upload_pairings.command, README.md, CHANGELOG.md; new schedule_source.py and
  tests/test_master_workbook.py have no prior backup. Prior versions: .backups/20261025T203504535108Z/; subsequent
  checkpoints .backups/20261025T203544233734Z/ and .backups/20261025T203640061722Z/ .
- Validation: 29 focused workbook/master-clock/network/recovery tests passed;
  pairing-edit flow passed separately (the combined run hit shared test-database
  contamination). Default NAC and EMY E175 workbook loads passed (1170/296
  legs); launcher shell syntax passed. The example preserves a 30-minute turn;
  the current saved workbook instead publishes 1843 arrival/1914 departure.
  Reader rejects missing saved values on selected flight rows.
- No workbook edits, database migration, production
  deployment or imported-PBS rewrite. Restore backed-up files and remove new
  reader to roll back. Saved Excel formula results must be current.


## 2026-10-24 - Deploy A339 auxiliary/Trent correction

- Requested release cci-a339-tps-2026.10.24.2 includes the Trent engine override
  and extracted auxiliary tables. Updated release marker and DEPLOYMENT.md;
  prior versions in .backups/20261024T152438697247Z/. 27 focused tests and
  isolated staged startup/health passed; exact 14C/711ft TOGA returns 93.5 N1.
  Rollback target .1 recorded in DEPLOYMENT.md. No schema/data migration or
  automatic regeneration of existing TPS documents.
- Deployment 2cead12d-8799-4d48-9f50-d29455852d04 reached SUCCESS. Public health
  confirmed status ok and cci-a339-tps-2026.10.24.2. Existing documents need Sync.

## 2026-10-24 - A339 engine override and A330 ODM auxiliary extraction

- Per user instruction, write_tps_section.py and the NAC tps.py source overlay
  always use Trent 7000-72 for resolved A339 base profiles, ignoring stale engine
  text; genuine A333 remains separate. Exact regression: 14C/711 ft yields
  TOGA N1 93.5 and FLEX55 N1 89.6 with GE profile text. Added this to
  tests/test_cci_a339_identity.py. 27 focused tests passed.
- Added a330_odm_data.py and tests/test_a330_odm_data.py, transcribed from
  A330-300 GE ODM 30 Apr 2015 pp 3-9 (21 rows VLS/F/S/O, 330000-530000 lb)
  and 2-8 (26 CG/trim points, 16-41% MAC). Rendered source pages visually
  checked. SPEEDOTHER.py and TRIMSETTING.py delegate A333/A339 auxiliary
  lookups to these tables. A339 use is an explicit simulator proxy, not
  validated neo data. Linear interpolation, no extrapolation; trim is in
  nose-up units. Shared staging script includes the new module.
- New table/test files have no prior versions. Backups:
  .backups/20261024T152224909088Z/ and .backups/20261024T152321690915Z/.
  Restore changed modules and remove new imports/table to roll back.
  README documents coverage/proxy limits. No Railway deployment or installed
  plugin update in this change; no live simulator writes or verification.

## 2026-10-24 - Deploy A339 CCI TPS update

- Updated .release-version and DEPLOYMENT.md; submitted clean production package
  cci-a339-tps-2026.10.24.1 to existing Railway mobilefos. Backup locations,
  rollback deployment and package procedure are recorded in DEPLOYMENT.md.
  Prior versions: .backups/20261024T151218272908Z/.
- 23 focused tests and staged in-memory health/startup passed. No schema,
  pairing upload, simulator mutation or saved-document regeneration performed.
- Railway deployment df56ff13-ba73-4204-b3e5-bf8a5315fe56 reached SUCCESS;
  public health confirmed status ok and cci-a339-tps-2026.10.24.1. Existing
  documents still require Sync. Final documentation backup retained under
  .backups/ timestamp directories alongside the pre-deployment versions.

## 2026-10-24 - CCI A339 basetype with A333 ICAO

- Updated write_tps_section.py to honor explicit OFP aircraft/basetype or
  aircraft/base_type A339 on A333 profiles (runway basetype also accepted).
  A339 now renders MAX N1 without requiring an auxiliary speed table and
  selects its single captured Trent variant when the engine field is blank.
  Genuine A333 profiles remain unchanged. aim_cg.py now supports A339 planned
  simulator CG packets and the same OFP basetype identity. CCI's simulated
  ZFW target and +0.3 percent-MAC TOW proxy are paperwork estimates, not measured
  balance/envelope validation; no new A339 trim model was invented.
- Added tests/test_cci_a339_identity.py (new, no prior version): actual CCI
  rendering checks populated CG/MAX N1 and no substitution for genuine A333.
  These two tests and 21 existing thrust/CG/TPS tests passed. Live Railway
  output not verified; changes are local and not deployed.
- Backups: .backups/20261024T150835065520Z/. Restore the two source modules
  to roll back; no schema, simulator or deployment mutation.

## 2026-10-24 - Connect A339 N1 to NAC ACARS TPS

- Updated scripts/xppython/nac_closeout_update/NACCloseout/tps.py from the
  current installed renderer, preserving intervening changes. A339 now prints
  its captured MAX N1 independently of auxiliary F/S/green-dot data. Existing
  runway FLEX lookup uses the same Trent table. Engine designation falls back
  to the OFP engine field, or the single Trent 7000-72 variant when A339 is blank;
  explicit unsupported engines are not substituted.
- Added tests/test_a339_acars_tps.py; four focused tests passed including rendered
  ACARS MAX 92.3 and FLEX 88.8 at captured conditions. No live simulator test.
  Source/docs backups: .backups/20261024T142154272027Z/; test intermediate backup:
  .backups/20261024T142214053957Z/. Test is new with no pre-creation version.
- Disk-only local plugin install backs up its prior tps.py under
  PythonPlugins/.backups, retaining two prior versions. Restore with simulator
  closed to roll back; activate at next full start and regenerate ACARS TPS.
  No reload, Railway deployment or live aircraft writes.

## 2026-10-24 - Add captured ToLiss A339 N1

- Imported ToLiss_A330_Rating_20261017T060645Z_1.csv into new
  toliss_a330_thrust_tables.py/.json with SHA-256 provenance: 210 cells,
  six pressure altitudes (-1000 through 10000 ft), OAT 10/20/30/40C and
  measured FLEX points through 75C. Uses N1, not the accompanying EPR column.
- Updated importer, fleet_thrust_tables.py, SPEEDOTHER.py and shared-plugin
  staging script; Trent 7000 resolves only to the A339 captured grid. Existing
  A32F tables remain unchanged. Added tests/test_toliss_a330_thrust.py and README
  instructions. New files have no prior backup; existing prior files are in
  .backups/20261024T043532852797Z/. Restore those and remove new files to roll back.
- Validation: source coverage and all captured cells checked through the shared
  lookup; interpolation and unsupported aircraft/engine/range regression tests
  added. No live simulator operation or Railway deployment performed.
- All 13 focused A339/A32F/fleet tests passed. Synced the three runtime modules
  into local NACCloseout without reload; replaced files backed up under its
  PythonPlugins/.backups timestamp directory (two prior versions retained).
  Activate at next normal full simulator start; live behavior remains unverified.

## 2026-10-18 - CCI route tools, Apple-style utilities and PDF spacing

- Added Station Clocks with Zulu/live/fixed-time previews, IATA/ICAO lookup,
  DST/date indicators and up to four session-saved stations. Added Home/More
  entry points and direct route-clock comparison from Network flight details.
  UI uses native system fonts, grouped controls, restrained semantic colors
  and plain labels. New browser code: `static/station_clocks.js`.
- Network supports swap/return routes, inclusive overnight local departure
  windows, departure/block sorting, session recent searches, clear HH:MM and
  duration labels, top/bottom paging, retries and stale-response protection.
  Fleet navigation preserves filters, rejects late responses and restores/traps
  popup keyboard focus. Page titles follow the active view; unknown views fall
  back to a valid screen.
- TPS weight labels/values now share column right edges. New `pdf_text_layout.py`
  removes redundant page breaks and blank page-edge spacing, hides TPS/TLR split
  markers and keeps fixed-table headings with data in FlightKeys/FOS/JetPlan.
  No flight/performance calculation or database schema was changed.
- Existing changed files: `server.py`, `network_search.py`, `static/network.js`,
  `static/overview.css`, `tps_layout.py`, `MASTERLOG.py`, `MASTERLOG_FOS.py`,
  `MASTERLOG_JetPlan.py`, `scripts/check_all.py`, both deployment launchers,
  `tests/test_tps_column_widths.py`, both uploader tests, `.release-version`, `README.md`,
  `DEPLOYMENT.md` and this log. Launchers now include new runtime modules,
  aircraft exchange/security code and the existing bundled PDF font.
- Backups: session-start copies of the initial UI/runtime/docs files remain
  under `.backups/20261018T051737963181Z/session-baseline/`; renderer/TPS/launcher
  originals are under `.backups/20261018T053141084505Z/`. Further edits retain
  two timestamped prior versions per file under `.backups/`. New files have no
  prior versions: five feature test files, `tests/test_pdf_spacing.py`, both new
  runtime modules and `output/pdf/CCI-{TPS,release}-spacing-preview.pdf`.
- Validation: new route, station/API, DST/date, response-race, fleet navigation
  and PDF pagination checks passed; template JavaScript parses. Browser checks
  covered overnight filtering, return routes, filter restoration, route-clock
  links, light/dark appearance, 375px/1024px layouts and popup focus/Escape.
  A321 TPS and a 64-page FOS release were rendered and visually sampled; the
  release retained all nonblank text tokens (only null-only tokens disappeared).
  The 13 existing TPS integration checks and fixed-column checks passed.
- Final broader suite: 65 commands, 62 passing; three existing simulator/
  performance failures remained: incomplete `NACCloseout.thrust_fallback` bundle,
  Airbus table object-identity assertion and the Lua N1 logger test. Production
  release `cci-polish-2026.10.18.2` reached SUCCESS; public health and served
  asset hashes passed. Authenticated live Home/Station Clocks and airport
  lookups passed. Deployment/rollback details are in `DEPLOYMENT.md`.
- Rollback: back up current files before restoring the session/renderer originals
  and redeploy the prior production deployment. No data migration is required.
  Cached PDFs require explicit Sync to pick up renderer changes; physical
  printer output and the separately installed simulator plugin were not tested.

## 2026-10-17 - Deploy CCI scheduled-time labels

- Published release `cci-scheduled-time-2026.10.16.1` to existing Railway
  `mobilefos` production. Deployment `e4ea535a-663e-4ae1-b7cf-afce1dbbcbff`
  reached SUCCESS; public `/health` returned `status: ok` and that version.
- Used the deployment launcher's packaging procedure in isolated bundle
  `/private/tmp/fos-railway-4Rco8U`, without its pairing-upload step.
  Staged startup and six focused display tests passed. No backup directory,
  local database or config.json was present in the upload. Authenticated CCI
  browser behavior was not checked; no schema/data migration was performed.
- Updated `.release-version`, `DEPLOYMENT.md` and `CHANGELOG.md`; prior versions
  are in `.backups/20261017T035803229473Z/`. The new staging directory has no
  prior version. Roll back by redeploying previous deployment
  `aa644f47-85e6-405a-9a5c-f275dac1d14e` and restoring the release marker.

## 2026-10-16 - Keep CCI small time labels on the flight schedule

- CCI departure and arrival small labels now use the flight's scheduled time,
  with published pairing time only as a fallback. Actuals, projections and
  estimates update the larger time; the scheduled label stays visible on time.
- Affected files: `server.py`, `tests/test_mobilecci_reference.py`, `README.md`,
  and this log. Prior versions: `.backups/20261017T035543385209Z/` with matching
  relative paths. No database changes.
- Validation: all six mobileCCI reference tests passed, including differing
  pairing/flight schedules, on-time display, missing pairing, actual departure
  and projected arrival. Live browser/deployment behavior was not tested.
- Rollback: back up current files, then restore the matching prior versions.

## 2026-10-16 - Restore A319 CCI CG, KEGE TOGA and extrapolated cold N1

- Normalized detailed A319/A320/A321 subtype strings to their ICAO families
  before CCI CG, trim, speed and thrust selection. Extended the deterministic
  planned CCI balance fallback from A321 to supported A319/A320/A321 families.
- Special-airport policy now checks the XML ICAO origin as well as the printed
  IATA station. KEGE therefore forces `MAX-SPCL` and TOGA instead of retaining
  FLEX because `EGE` did not match the four-letter policy list.
- Added a narrowly scoped A319 CFM56-5B7 cold-TOGA fallback: below the captured
  10C grid it extends the local 10C-to-15C slope to actual OAT. It does not
  generate FLEX data or apply to unknown engines. The printed TPS adds no
  special marker; internal source metadata identifies the extrapolation so it
  can be replaced after the planned cold-N1 data run.
- Affected files: `write_tps_section.py`, `aim_cg.py`, `thrust_fallback.py`,
  `tests/test_tps_requested_fixes.py`, `tests/test_aim_cg.py`,
  `tests/test_thrust_fallback.py`, `README.md`, and this log. Prior versions
  are under `.backups/20261016T090000Z/`; no database change was required.
- Validation: 21 focused thrust/TPS tests and five CG/API tests passed. Exact
  replay of `KEGEKJFK_XML_1792142345.xml` produced ZFW CG 30.4, TOW CG 30.7,
  STAB N/D 0.1, extrapolated APU OFF/ON N1 93.6/94.2 without an asterisk,
  and `MAX-SPCL` on both runways.
  Railway deployment `734b6980-093c-4ace-a19e-0ad758fa5196` completed and the
  public production health endpoint returned `status: ok`. A newly generated
  authenticated production TPS remains a user check. Restore the recorded
  files and redeploy to roll back.

## 2026-10-15 - Use the original XML MTOW code for A32F speed selection

- CCI and ACARS now preserve the untouched SimBrief XML runway MTOW code
  before calm-table, structural, or landing-limit transformations. Only source
  `FLD`/`X` retains improved speeds; every other source code uses the normal
  AOM schedule when the aircraft/table identity is supported. A later displayed
  `L` suffix therefore does not turn a normal-speed case into an improved one.
- ACARS now prints `MAX-IMP` and APU ON for an original `FLD`/`X` case. Raw TLR
  shorthand `F` is normalized to the valid TPS suffix `T` instead of leaking
  into the finished TPS.
- Affected files: `write_tps_section.py`,
  `scripts/xppython/nac_closeout_update/NACCloseout/tps.py`, both focused TPS
  regression files, `README.md`, and this log. Prior versions are under
  `.backups/20261015T214600Z/`. No database change or migration was involved.
- Validation: 21 CCI speed-policy/requested-fix tests and 33 isolated full-plugin
  TPS/format tests passed. The new regressions cover an original `A` code that
  later displays `L`, and an original `FLD` code that retains improved speeds.
  Live CCI deployment and live simulator printing remain unverified. The tested
  ACARS source was installed with its prior version saved at
  `/Users/tobygibbons/Downloads/X-Plane 115/Resources/plugins/PythonPlugins/.backups/20261015T220000Z/NACCloseout/tps.py`;
  restore that file with X-Plane closed to roll back the plugin, and restore the
  recorded project files to roll back the source changes.

## 2026-10-15 - Match the reference A32F closeout and allow TPS during loading

- Replaced the wide right-aligned A32F stack with the supplied compact reference layout: leading-zero trim, `PCT` CG suffixes, compact separator/value spacing, and the revised-cargo notice. `R/A` always prints and defaults safely to `F-NO A-NO`; `L/A`, `W/B`, and `D/I` print only when their supplied forward/aft values are not both zero. Existing child count prints in the reference position when supplied.
- TPS generation is now available while gradual aircraft loading is active. It continues to use the selected planning/scenario inputs; closeout generation remains blocked until loading finishes.
- Affected files: `scripts/xppython/nac_closeout_update/PI_NACCloseout.py`, `scripts/xppython/nac_closeout_update/NACCloseout/closeout.py`, both staged loading-control tests, the closeout regression, `README.md`, the overlay README, and this log. Prior versions are under `.backups/20261016T011559Z/`.
- Validation: 21 focused tests passed in an isolated full-plugin staging copy, including TPS generation with an active loading task, populated special-load rows, and the zero/zero omission rule. A regenerated flight 1433 sample prints only `R/A F-NO A-NO` when no special loads are supplied. Installed source hashes match the tested files. Live simulator/ACARS printing remains unverified.
- Installed plugin backups: `/Users/tobygibbons/Downloads/X-Plane 115/Resources/plugins/PythonPlugins/.backups/20261016T011650Z/` for the TPS-gate/main-plugin change and `.../.backups/20261016T012507Z/` for the final closeout formatter. Roll back with X-Plane closed; no Railway or database change is required. Activate through the next normal X-Plane start.

## 2026-10-15 - ACARS TPS MTOW limit correction

- Updated scripts/xppython/nac_closeout_update/NACCloseout/tps.py to cap
  runway MTOW by structural/performance TOW and MLW plus enroute burn, regardless
  of proximity of the planned landing weight to MLW. The limiting suffix and
  airport analysis use the same capped runway value. Temperature margin unchanged.
- Added tests/test_acars_mtow_limits.py (new, no prior version); 120 offline
  plugin tests passed. Live simulator behavior remains unverified. Prior source
  and documentation: .backups/20261015T221312517230Z/. Installed plugin backup
  is under PythonPlugins/.backups; restore tps.py with X-Plane closed to roll back.
  Install is disk-only; regenerate TPS after a normal full simulator start.

## 2026-10-15 - Realistic ToLiss loading with instant option

- Added scripts/xppython/progressive_loading.py and tests/test_progressive_loading.py;
  updated the plugin main overlay and its README plus root README. Loading defaults
  to gradual concurrent pax/cargo/fuel changes from current onboard values.
  Advanced offers persisted Instant loading. Load Aircraft becomes Cancel loading;
  cancellation keeps the partial load. Pause suspends progress; aircraft changes,
  departure from ground, edited targets or external weight changes stop loading.
  Closeout and TPS generation are blocked until loading finishes.
- Simulator presets: 15 pax/min, 800 lb cargo/min total, 3,000 lb fuel/min.
  These are simulation pacing, not certified servicing rates.
- Prior project files: .backups/20261015T220534793088Z/. New helper/test have no
  prior versions. Local plugin installation backs up replaced files under its
  .backups timestamp directory, retaining two prior versions; restore with X-Plane
  closed to roll back. No simulator reload or live aircraft operation performed.
- Validation: 117 offline plugin tests passed with simulator doubles. Live timed
  loading remains unverified; activate at the next normal full simulator start.

## 2026-10-15 - CG handoff, closeout alignment and compact loading panel

- New scripts/xppython/loading_controls.py resolves displayed/TPS ZFW CG from
  live calculated CG, verified FMS/EFB state, then CCI's ZFW-basis target. The
  planned TPS path now passes that value rather than dropping it. CCI fallback
  is marked CCI in the field/status and is not accepted as measured MCDU CG.
- PI_NACCloseout main panel is 500 px high instead of 780. Advanced holds ZFW
  override, scenarios, conditions and Read Sim; runway/TPS/PWB controls stay
  on the main panel. New native window has its own close handler/lifecycle.
  Editable loading fields have +/-1 pax and +/-100 lb cargo/fuel buttons.
  Fuel edits enable its override; step changes invalidate the applied-load
  state and stale CG, without automatically writing aircraft loads.
- closeout.py aligns A32F values to one right-hand column; other fleets remain
  unchanged. Updated local tests and source overlay. New tests/test_loading_controls.py
  covers helper priority, CCI display safety, TPS handoff, step behavior and
  native-widget geometry/parenting. 109 complete offline plugin tests pass.
  Live UI appearance/aircraft operation remains unverified; no reload is run.
- Project backups: .backups/20261015T210420063752Z/ and source-overlay README
  .backups/20261015T211016366389Z/. New helper/closeout overlay/tests had no prior
  versions. Installer backs up existing local files and retains two versions.
  No Railway/DB change. Activate at full start and regenerate documents. Roll
  back by restoring existing files/removing new helper/test while closed.
  Installed backup: PythonPlugins/.backups/20261015T211052753574Z/; installed
  files byte-match the tested staging files. No live reload was performed.


## 2026-10-15 - Practical MCDU tolerance and direct known-CG upload

- NACCloseout/simdata.py uses +/-200 lb inclusive for INIT ZFW/BlockFuel
  acceptance and restoration, instead of 0.001 kg. ZFW CG tolerance is separately
  0.1 percentage point, not a mass tolerance. FUEL PRED final weight checks use
  the same 200 lb bound; physical load-change interference guards are unchanged.
- PI_NACCloseout skips FUEL PRED/scratchpad entirely when live calculated ZFW
  CG or an explicit/current ZFW CG field value is available for this loaded
  state. It directly uploads ZFW/ZFWCG/fuel and uses the shared completion path.
  Unknown ZFW CG still requires FUEL PRED GW-CG backfill; the exposed FMS GW-CG
  accessor is confirmed read-only in the installed x86_64 registration.
- 102 offline staged plugin tests pass, including the observed single-precision
  0.001953125 kg rounding, +/-200 versus +/-201 lb, and no scratchpad calls on
  the known-CG path. Live operation remains unverified; no reload/aircraft
  commands are run. Activate at a full simulator start. No Railway/DB change.
- Project backups: .backups/20261015T205501950105Z/. Installer backs up existing
  plugin files and retains two prior versions; restore while closed to roll back.


## 2026-10-15 - Match A32F ACARS TPS to AOM 1p.3.7

- New scripts/xppython/acars_tps_layout.py implements the AOM's narrow ACARS
  layout (1p-28): FLT header, fuel in its own block, interleaved MAX/CG/STAB,
  thrust/V-speed row and a separate RWY/AT/MTOW table. tps.py uses it only for
  A32F; wide CCI tps_layout.py and other-fleet layouts/calculations are unchanged.
  The ACARS PDF uses a 40-column minimum rather than the wide 56-column grid.
- New tests/test_acars_tps_format.py tests station/fuel/tables/MAX positioning,
  N1/EPR and MAX messages. Updated installed test_tps_scenario.py to assert the
  split runway tables. Source overlay gains tps.py, helper and corresponding
  tests. Existing project docs backups: .backups/20261015T204927263962Z/.
  New files have no previous versions; installer backs up existing plugin files.
- New output/pdf/A321_ACARS_TPS_layout_preview.pdf shows the supplied TPS's
  existing values in the corrected layout (not recalculated performance).
  Rendered preview and AOM reference visually inspected. Unknown CG remains
  XX.X rather than fabricated. 94 existing plugin tests and four new formatting
  tests pass; live printer output remains unverified. No reload, Railway or DB
  change. Activate at full start, regenerate TPS; original user files untouched.
  Restore backed-up tps.py/tests and remove new helper/test to roll back.
  Installed backup: PythonPlugins/.backups/20261015T205152067961Z/.
  All 98 offline staged plugin tests pass.


## 2026-10-15 - Correct INIT ZFW/BlockFuel accessors to kilograms

- Installed A321 x86_64 registration exposes internal gAFBWfZFW and
  gAFBWfBlockFuel kg globals directly. The prior upload wrongly wrote tonnes,
  producing near-zero INIT masses and invalid FUEL PRED CG back-calculation.
  NACCloseout/simdata.py now writes kg; tonnes remain display-only return fields.
- toliss_fuelpred.py verifies raw kg entries, not tonnes. Updated source helper,
  overlay, tests and workflow documentation. 94 offline staged tests pass;
  regression checks reject the old thousandfold-small upload. Live verification
  remains required. +/-200 lb cargo tolerance is unchanged.
- Backups: .backups/20261015T203017549305Z/. Installer snapshots prior plugin
  files and retains two versions. No live reload/aircraft commands, Railway or
  DB changes. Activate on full simulator start. Existing bad FMS entries are
  not repaired in the running session; verify/re-enter them manually if used.
  Restore plugin backups while X-Plane is closed to roll back.


## 2026-10-15 - Allow 200 lb cargo readback tolerance

- NACCloseout/simdata.py accepts an absolute requested/applied cargo difference
  of up to 200 lb inclusive, per user request. Larger differences still fail
  and use existing restoration. Actual loaded mass remains the reported value.
- Updated source overlay and test_simdata.py; 93 offline plugin tests pass,
  including +/-200 accepted, +/-201 rejected and the observed 7 lb difference.
  Project backups: .backups/20261015T202508693576Z/. Plugin installation backs
  up the prior files separately. No simulator reload or live aircraft writes.
  Activate at next full start; restore backups while closed to roll back.


## 2026-10-15 - Package the tested local ToLiss loader for Git push

- Added scripts/xppython/nac_closeout_update/ with the installed main plugin,
  simdata loader, regression tests and installation/rollback README. This is
  an overlay for an existing plugin, not a standalone distribution. The shared
  FUEL PRED helper and its tests are included in the same scoped commit.
- New bundle files had no previous versions; existing change log backed up
  under .backups/20261015T200752205998Z/.
  No simulator reload, aircraft operation, Railway deployment or DB migration.
- Source files byte-match the installed pounds-only fix. Complete offline
  staging suite: 92 passing tests; live aircraft behavior remains unverified.
  Unrelated workspace changes are excluded from the commit.

## 2026-10-15 - Keep CCI cargo loading explicitly in pounds

- Local NACCloseout/simdata.py no longer treats the optional ISCS unit
  preference enum as a boolean or lets it override the caller's cargo units.
  PI_NACCloseout explicitly supplies lb and replaces the kg checkbox with a
  pounds label. Only the separate kg interfaces (fuel/applied mass) convert.
- Failed payload checks now report requested/applied cargo and payload in lb,
  passenger count, control units and the diagnostic ISCS preference. No hidden
  cargo correction and no fallback trial loads were added.
- 92 offline staged plugin tests pass, including multiple ISCS preference
  values, exact pound bins, explicit metric helper calls and failure handling.
  Live loading remains unverified. No reload or live-aircraft command is run;
  installed files take effect on the next full simulator start.
- Project docs backups: .backups/20261015T200550749369Z/. Plugin installer
  backup: PythonPlugins/.backups/20261015T200657033282Z/. Installed files were
  byte-compared with the tested stage; the running plugin was not reloaded.
  snapshots existing files and retains two prior versions. Restore those
  backups while X-Plane is closed to roll back. No Railway/schema changes.


## 2026-10-15 - FUEL PRED GW-CG backfill for closeout

- New scripts/xppython/toliss_fuelpred.py is installed as
  NACCloseout/toliss_fuelpred.py. A nonblocking callback sequence opens MCDU1
  FUEL PRED, locates GW/CG from the displayed labels (no hardcoded LSK), enters
  actual GW CG via slash-only CG entry and verifies FMS GW CG, derived INIT
  ZFWCG, uploaded applied ZFW and fuel. The installed A321 FuelPred handler
  contains the fuel-moment back-calculation; live automation remains unverified.
- PI_NACCloseout uploads actual ZFW/fuel first and completes/writes closeout
  only after verified backfill. It then uses the derived ZFW CG and actual ZFW.
  Existing MCDU text is never cleared. Page changes, pilot typing, aircraft/load
  changes, rejected input and timeout stop the task with manual-verification
  instructions; uploaded weights may already be present. No GW CG is written
  directly into INIT ZFWCG. Existing variation/loading behavior is unchanged.
- New tests/test_toliss_fuelpred.py covers command sequencing and completion
  integration. All 91 staged plugin tests pass; no running aircraft was changed
  by tests. UI/live MCDU operation needs user validation. No Railway/DB change.
- Existing project docs backed up under .backups/20261015T195639701086Z/.
  Installed plugin backup: PythonPlugins/.backups/20261015T195927908845Z/;
  all 91 installed tests pass (simulator doubles, not live MCDU operation).
  New helper/test have no prior versions. Installer snapshots existing plugin
  files, keeps two prior versions, and records new files. Roll back by restoring
  main/docs and removing the new helper/test, then reload XPPython.


## 2026-10-15 - Upload applied ZFW and fuel to ToLiss MCDU

- Local simdata.sync_toliss_mcdu_weights uploads actual empty+payload ZFW and
  current tank fuel to INIT ZFW/BlockFuel in tonnes. Missing calculated ZFW CG
  no longer blocks weight upload; CG is left unchanged unless an independent
  calculated or explicitly entered EFB ZFW CG is available. GW CG is never
  written into INIT ZFWCG. Targets are preflighted, read back and restored
  best-effort after write failures. PI_NACCloseout reports weights and CG status.
- 79 staged plugin tests pass. Project documentation backups:
  .backups/20261015T194902409828Z/. Plugin installer backs up before replacement.
  Live MCDU entry remains unverified. No Railway/database changes.
- Incomplete requested work: initial CCI CG targeting and the claimed GW-CG
  backfill path need identification of the user's on-screen entry. Installed
  GW/current-CG refs are read-only, and INIT scalar writes do not invoke that
  UI path. No planned/actual loading sequence was changed pending that detail.
  Restore plugin backups and reload XPPython to roll back.


## 2026-10-15 - Correct ToLiss cargo units and separate GW/ZFW CG

- Local NACCloseout/simdata.py now converts cargo for the selected ISCS units,
  not unconditionally to kg. The optional imperial-selection API is preferred;
  when absent, the explicit UI setting defaults to pounds for this installation.
  WriteFOB fuel remains kg. Applied payload minus 100 kg per passenger verifies
  loaded cargo; mismatch triggers the existing restoration path. Live cargo
  reads also use applied mass, not the unit-sensitive requested cargo knobs.
- PI_NACCloseout.py labels GW CG separately, reads it after successful loading,
  and supplies a separate ZFW CG (EFB) input. No target is written to aircraft
  GW CG. Missing calculated ISCS CG is a non-Pro API limitation confirmed in
  the installed A321 registration guard; no Pro feature is enabled/bypassed.
  Explicit EFB ZFW CG can be used for the closeout/MCDU ZFWCG entry; GW CG is
  never substituted. Loading/fetching clears stale ZFW CG input.
- README and plugin workflow/change log updated. Project backups:
  .backups/20261015T194003977595Z/. Installer backs up existing plugin files
  before replacement, retaining two prior versions. No Railway/schema change.
- 78 staged and installed plugin tests pass, including metric/imperial cargo, applied-mass
  mismatch, CG separation and explicit EFB fallback. Live loading/UI rendering
  remains for user verification. Restore plugin backups/reload for rollback.
  Installed backup: PythonPlugins/.backups/20261015T194106085409Z/.


## 2026-10-15 - Share CCI planned cargo bins with the ToLiss loader

- MASTERLOG.py and new loadplan_payload.py use stable flight-scoped A32F
  bins that conserve exact OFP cargo pounds (no independent bin rounding).
  aim_cg.py/server.py attach a separate planned/actual A321/A21N load packet;
  printed planned values remain fixed. Actual variation is stable per flight:
  up to three passengers and three percent cargo, retaining the planned split.
- scripts/xppython/aim_cg_client.py validates identity and exact baseline weights.
  Upload launchers include the new module. No database/schema changes.
- Local PI_NACCloseout.py, NACCloseout/simdata.py and aim_cg.py use the packet
  automatically, pass explicit bins, display pounds, log ZFW readbacks, and
  preserve fuel override via the correct optional widget-exists argument and
  cached checkbox state. Missing A321 packet blocks loading rather than silently
  reverting to an unrelated half/half cargo load. No hidden ballast correction.
- Backups: .backups/20261015T190944957192Z/ and
  .backups/20261015T191740803327Z/; later test/version backups timestamped locally.
  New loadplan_payload.py and tests/test_loadplan_payload.py had no original
  version. Plugin installer creates separate local backups before copying.
- Validation: seven backend manifest/CG tests, 12 TPS layout/regression tests,
  and 73 staged and installed plugin tests pass. Installed plugin backup:
  PythonPlugins/.backups/20261015T191936630191Z/.
- Railway deployment d804ed0a-5f1f-4c67-aef1-8a9ad84791af reports SUCCESS;
  public health confirms cci-load-manifest-2026.10.15.1. Synthetic live packet
  confirms exact planned 6090 lb split 3245/2845, separate bounded actual load.
  live aircraft loading requires user verification. Existing WBD PDFs must be
  regenerated once; older random/rounded bins cannot be recovered from the OFP.
  Rollback: restore backed-up project/plugin files and redeploy prior release.


## 2026-10-15 - Fix local ToLiss Load Aircraft fuel compatibility

- NACCloseout/simdata.py: validates all writable payload/fuel targets and
  SetWeightAndCG before writes. Keeps ISCS setNewBlockFuel when available;
  falls back to AirbusFBW/WriteFOB (kg), verified as a writable float in the
  installed A321 arm64 plugin registration with SetFuelOnBoard callback.
- Rejects nonfinite/negative input. Snapshots payload settings and actual fuel,
  applies/reads back requested values, and attempts restoration/reapply on
  runtime failure. Restoration is checked; incomplete recovery requires manual
  verification. This is best-effort, not an atomic simulator transaction.
- Plugin test_simdata.py and local workflow/change logs updated; README.md
  documents the operating procedure. Backend docs backups:
  .backups/20261015T185537894825Z/. Plugin files are backed up before install.
- All70 staged plugin tests pass, including fuel fallback, read-only/missing
  targets, invalid input, write failure restoration and fuel clamping. Live
  X-Plane loading is not yet verified. No running aircraft was changed by tests,
  no checkbox code was changed, and no Railway/database changes are required.
  Roll back by restoring plugin backups and reloading XPPython.
- Installed plugin backup: PythonPlugins/.backups/20261015T190111092663Z/.
  All70 installed tests passed after installation.

## 2026-10-15 - Align TPS columns and share A32F CCI/ACARS presentation

- New tps_layout.py holds fixed 56-character A32F runway fields, right-aligned
  numeric headings/values, centered AT, common station/weight headers and the
  interleaved MAX/APU OFF/APU ON/CG/STAB/F/S/GRN DOT block. N1/EPR remains
  engine-specific. Backend write_tps_section.py and staged NAC Closeout TPS
  use identical formatter source. The backend keeps its public helper names.
- Tightened Airport Notes blank lines. Estimated improved-performance limits
  now appear under each RWY, with blank CLIMB and the existing gain applied to
  estimated ON limits. This is still estimated data, not certified analysis.
  No payload/cargo formatting, temperature policy or forced pagination change.
- ACARS uses the shared A32F headers and grid, removes a duplicate FLT line,
  aligns analysis/correction columns, and prints both MAX APU states. Receipt
  PDFs fit TPS columns rather than wrapping the final fields. Other fleets
  retain their Boeing bleed/rating, MD-80 MAX/RSV/retraction/EXT and E-Jet
  V215/VFS-specific branches. Existing message wrapping/print preferences stay.
- Files: write_tps_section.py, tps_layout.py (new; no prior version),
  scripts/sync_nac_closeout_thrust.py, both upload launchers,
  tests/test_tps_column_widths.py, tests/test_tps_requested_fixes.py,
  tests/test_tps_layout.py (new; no prior version), README.md, .release-version,
  DEPLOYMENT.md, CHANGELOG.md. Backups: .backups/20261015T183014300426Z/.
- Validation: 10 TPS integration tests, two shared-layout tests, character-grid
  regression and 64 staged plugin tests passed, including real CFM N1/IAE EPR,
  767 and MD-80 paths plus fixed/default receipt wrapping. Actual CCI exporter
  and ACARS receipt PDFs were rendered and visually inspected. Physical
  printer output remains untested; no database or simulator loading changes.
  Restore backed-up renderer/plugin files and redeploy/reload to roll back.
- Installed plugin backup: PythonPlugins/.backups/20261015T183622839643Z/.
  All64 installed tests passed; shared layout SHA256 matched backend/plugin.
  Deployment submitted: 836d36cb-4e96-470a-9357-6f33790bc2c7,
  tps-layout-2026.10.15.1.
- Railway reached SUCCESS for 836d36cb-4e96-470a-9357-6f33790bc2c7;
  live health confirmed status ok and tps-layout-2026.10.15.1.

## 2026-10-15 - Disable primary-flap matching without deleting its logic

- Added ENFORCE_AIRBUS_PRIMARY_FLAP=False in write_tps_section.py. Runways
  retain supplied flap/performance values; differing secondary flap data no
  longer generates FLAP N/A. Original source messages and missing-MTOW checks
  remain active. Matching/selection/asterisk logic remains behind the switch.
- STD N/A handling stays active independently of the disabled matching rule.
  Updated tests/test_tps_requested_fixes.py, README.md, .release-version and
  DEPLOYMENT.md. Backups: .backups/20261015T182239666905Z/.
- Validation: default differing-flap output and re-enabled restriction both
  tested, together with existing TPS/CG/temperature/STD regressions. No schema
  or plugin changes. Rollback: restore backed-up renderer or re-enable the
  switch and redeploy; this is not a mobile setting.
- Deployment `0f275c54-8ea5-4f35-862e-bfc062c374e8` reached SUCCESS;
  live health confirmed `tps-fixes-2026.10.15.3`, status ok. All10 TPS
  integration tests and the character-grid regression passed.

## 2026-10-15 - AOM logic corrections and CCI ZFW master CG

- ZFW CG is now the master target in schema2 packets. User explicitly
  authorized CCI-only nearby simulated TOW CG, computed as min(34, ZFW+0.3
  percentage points), with trim from the existing lookup. Normal TPS fields
  show these planned values; the unsolicited AIM line is removed. Simulator
  CG/loading and plugin closeout CG are not overwritten. Receiver supports
  schema1 TOW and schema2 ZFW, displaying the received basis.
- Normal A32F AOM V-speed lookups use PTOW, not ATOW. Explicit improved
  performance forces MAX-IMP/TOGA/APU ON, retaining source improved speeds.
  Source A remains A; TLR AFM maps to S. All-TOGA sheets use STD N/A. Primary
  flap selection uses available highest-FLEX source candidates with CONF2
  fallback; secondary rows keep that flap or report unavailable. Asterisk
  requires an actual better alternate-flap source row, not a VR difference.
- Unknown CG/trim/thrust use unavailable placeholders rather than invented
  zero values. Existing five-degree temperature margin and estimated Airport
  Analysis are retained at the user's explicit direction. CFM MAX APU deltas
  remain empirical TPS medians; no paired simulator bleed capture is claimed.
- Files: aim_cg.py, write_tps_section.py, scripts/xppython/aim_cg_client.py,
  tests/test_aim_cg.py, tests/test_tps_requested_fixes.py,
  tests/test_tps_column_widths.py, README.md, .release-version, DEPLOYMENT.md,
  CHANGELOG.md. Plugin main/status, packet receiver, TPS lookup and workflow
  documentation are staged separately with backups before installation.
- Prior versions: .backups/20261015T181047982893Z/,
  .backups/20261015T181226185857Z/, .backups/20261015T181433477277Z/.
  No schema/database migration. Restore prior files and reload the plugin
  to roll back. Live simulator loading remains untested and unchanged.
- Validation: nine TPS integration tests, three packet/auth/client tests,
  seven capture/low-FLEX/APU tests, four security tests, TPS character-grid
  regression, Sync client regression and embedded-JS check passed.
- All61 installed plugin tests passed after updating the two expectations
  that previously required ATOW-based AOM speeds. Plugin backup:
  PythonPlugins/.backups/20261015T181725781244Z/. Railway deployment submitted:
  `8c6be2bc-fedf-47cd-8eaa-1c4f4e9956b0`, version `tps-fixes-2026.10.15.2`;
  MAX-IMP change is Airbus-scoped. Prior deployment of the same version
  `6c35a8a0-2485-4f9f-a550-3e62a3597431` reached SUCCESS and the live packet
  confirmed schema2 ZFW master and CCI-only TOW/trim values, with no loading.
- Final deployment `8c6be2bc-fedf-47cd-8eaa-1c4f4e9956b0` reached SUCCESS;
  live health confirmed status ok and `tps-fixes-2026.10.15.2`.

## 2026-10-15 - Low FLEX, landing limits, CG target and simplified Sync

- Fixed the captured A32F low-FLEX gap when actual OAT lies between sample
  slices above 30C. Bridge actual-OAT TOGA to the first measured FLEX setting.
  A321 CFM56-5B3/P, OAT31, PA59, FLEX38 now returns 96.9 N1.
- Restored landing-limited runway MTOW (MLW + enroute burn, L suffix), without
  the former 1% excess-MLW allowance. ATOW is capped against all available
  runway limits, structural MTOW and landing-limited TOW, rounded downward;
  calm-wind/intersection rebasing is checked again before runway printing.
- A321 TPS prints the deterministic packet's AIM TOW CG and target trim
  separately from achieved CG. The target is not an actual load measurement.
- CFM MAX APU ON increments use existing collected TPS group medians: A319
  -5B6 +0.7, -5B7 +0.6, A320 -5B4 +0.7, A321 -5B3 +0.9 N1. These empirical
  corrections are not paired ToLiss captures and are not applied to FLEX.
  LEAP/IAE are unchanged pending matching condition-specific evidence.
- Removed separate Regenerate OFP docs buttons; explicit Sync rebuilds the
  documents. Background checks still retrieve saved documents without rebuilds.
- Files: SPEEDOTHER.py, fleet_thrust_tables.py, write_tps_section.py, aim_cg.py,
  server.py, README.md, .release-version, tests/test_toliss_a32f_thrust.py,
  tests/release_sync.cjs, tests/test_tps_requested_fixes.py (new; no prior backup).
  Backups: .backups/20261015T175920284735Z/, 20261015T180002546621Z/,
  20261015T180128183574Z/, 20261015T180237802666Z/ and subsequent version backups.
- Validation: seven capture/low-FLEX/APU tests, two full TPS integration tests,
  three packet/auth/client tests, TPS character-grid regression, Sync client
  regression and embedded-JS check passed. Live simulator behavior unverified.
  Restore backed-up files and reload plugin to roll back; no database migration.
- Shared modules installed in NAC Closeout; all 61 installed plugin tests
  passed. Plugin backup: NACCloseout/.backups/20261015T180444009736Z/.
  Deployment `6143e0fd-5051-4141-8152-4f83f6e8d26a` reached SUCCESS;
  live health confirmed `tps-fixes-2026.10.15.1` and status ok.

## 2026-10-15 - A321 aim-CG packet and NAC Closeout receiver

- Added `aim_cg.py`, an owner-authenticated flight packet endpoint and a public
  stateless synthetic-target endpoint that never reads private flight records.
  Both derive the same target from normalized flight identity. The packet
  identifies aircraft, flight/route/date, revision and TOW CG basis.
- Targets are deterministic per flight in the user-requested 20–34% MAC band,
  biased toward 28.3% using a triangular distribution. The existing A321 trim
  lookup is near zero at 28.3%; this is a preference, not a measured aircraft
  envelope. Packet flags require envelope validation before future loading.
- NAC Closeout automatically fetches on the existing OFP worker thread and validates
  flight identity before storing `aim_cg_packet` and displaying the aim. It
  leaves actual/printed CG, simulator loads and datarefs unchanged. MobileCCI
  remains on the iPad; no copied URL or credentials are needed.
- Added the receiver source `scripts/xppython/aim_cg_client.py` and
  `tests/test_aim_cg.py`; updated both deployment launchers to include the new
  backend module. These three new files had no prior versions.
- Validation: three packet/client/auth tests (including 1,000 stable targets),
  four security tests, 61 plugin tests and embedded-JS checks passed. Live
  simulator UI and authenticated production packet fetch remain unverified.
- Backend backups: `.backups/20261015T174630020175Z/`,
  `.backups/20261015T174916588664Z/` and `.backups/20261015T175115633952Z/`.
  Automatic receiver plugin backup: PythonPlugins/.backups/20261015T175733274320Z/.
  Rollback restores the prior server/plugin files and removes the new modules;
  reload XPPython afterward. No schema/database migration or simulator write.

- Automatic endpoint release `aim-cg-2026.10.15.2`, deployment
  `f894c84a-e4ab-42e2-b6fc-ef40b382bc5b`, reached Railway SUCCESS.

## 2026-10-15 - Complete A319 CFM56-5B6 and -5B7 capture coverage

- Deployed `docs-sync-2026.10.15.3` as
  `ec6ac1bb-71be-47ad-a3d6-4ab48dc60e5e`; Railway reported SUCCESS and live
  health confirmed status ok and the expected version. Includes the TPS
  alignment change. All 1,890 captured points matched backend and installed
  plugin outputs. Plugin backup: `.backups/20261015T173438747892Z/` inside
  its NACCloseout package.
- Added two complete manually selected A319 CFM passes from
  `Toliss_Rating_20261015T170454Z_1.csv` and
  `Toliss_Rating_20261015T171958Z_1.csv`, retaining source hashes and exact
  engine mappings. Nine capture sets now contain 1,890 points. At PA -1000 /
  OAT 10C their TOGA values differ: -5B6 84.5, -5B7 89.3 N1. No mislabeled
  earlier switching session was included. Both PW captures remain outstanding.
- Updated the common backend and NAC Closeout sources together. All 23 focused
  backend and 61 current plugin tests passed. An earlier staged plugin test
  run used stale simdata modules; rebuilding the stage from the current plugin
  resolved those harness errors without changing unrelated plugin behavior.
- Pre-change project files: `.backups/20261015T173329282553Z/`. Installed
  plugin changes have a separate package-local timestamped backup. Rollback
  restores those shared modules and reloads the plugin. No database changes.

## 2026-10-15 - Align Airbus TPS thrust values beneath their headings

- Initial alignment deployment `589ef52f-e680-4594-a2e0-6e12ad098257`
  succeeded as `docs-sync-2026.10.15.2`, followed by release `.3` above.
- Shifted runway N1/EPR values two characters right to column 19 and aligned
  both APU maximum-rating values at column 9 beneath the thrust heading.
  Speed, weight, assumed-temperature columns and the 56-character row width
  retain their positions. Numeric thrust calculations are unchanged.
- Validation: executable TPS column-position regression passed, including
  five-character N1, EPR and long assumed-temperature labels. Source compiled.
  Pre-change files: `.backups/20261015T173106980594Z/`. Rollback restores
  the prior renderer and release label.

## 2026-10-15 - Easier OFP regeneration and cross-device document refresh

- Deployed as `docs-sync-2026.10.15.1`, Railway deployment
  `678bc751-a587-42eb-b905-1479f25bd3d2` (`SUCCESS`). Live health returned
  status ok and the expected version. Rollback deployment is
  `2fee6368-4ecc-446e-a4c1-9c9f2b6ed1c0`.
- Exposed Regenerate OFP docs on Overview, Saved Docs and the viewer menu.
  These actions force regeneration even when SimBrief has no newer plan.
  A separate Sync action fetches the server's existing documents read-only.
- Added a small uncached release-metadata response and return-to-app checks
  on visibility, focus and page restoration. A newer release refreshes every
  open release tab's bytes/export metadata together while preserving company
  tabs. Slow earlier requests cannot replace a newer in-memory release.
  Reload Document now fetches the server copy instead of redrawing old bytes.
- Saved account SimBrief usernames now take priority over stale device-local
  values; the generation route also accepts the saved account username when
  no explicit user is supplied. Existing leg identity, ownership and FFD gates
  remain in place. No schema or database migration.
- Validation: client sync regression, release isolation/metadata checks,
  four security tests, eight FFD tests and embedded JavaScript checks passed.
  Added `tests/release_sync.cjs` (new, no previous backup) to the check runner.
  Backups: `.backups/20261015T171210764657Z/` and
  `.backups/20261015T171320010259Z/`. Rollback restores these files and the
  prior release `a32f-thrust-2026.10.15.3`. Real multi-device UI use remains
  unverified; behavioral checks use isolated browser-state mocks.

## 2026-10-15 - Remove legacy A32F ODM grids and incorporate A319 IAE

- Railway deployment `2fee6368-4ecc-446e-a4c1-9c9f2b6ed1c0` succeeded as
  `a32f-thrust-2026.10.15.3`; live health confirmed status ok and that version.
  Rollback is `fe16a0fd-a10b-4a6f-a3cc-883017ac521f` (release `.2`).
- Removed all legacy Airbus thrust dictionaries, including ODM -5A1/-5A3/-5A5
  and -5B3 grids and the generic V2500 fallback. Removed unused Airbus ODM
  hot-temperature and bleed-correction code. A32F speed tables remain separate.
- Incorporated the complete `Toliss_Rating_20261015T164548Z_1.csv` A319
  V2524-A5 pass with exact engine mapping and source hash. Seven capture sets
  now supply 1,470 points. Retained measured OATs, including the new pass's
  19.9/29.9/39.9C readings. A319 CFM and PW remain unavailable pending valid
  complete data. The known mislabeled -5B7 session was not imported.
- Validation: every captured TOGA/FLEX cell matched its active lookup result
  in the backend and installed NAC Closeout; four shared modules matched
  byte-for-byte. All 23 focused backend and 59 plugin tests passed. Updated
  plugin test fixtures from removed -5A1 to captured -5B4 and documentation.
- Backend backups: `.backups/20261015T170031624763Z/` and
  `.backups/20261015T170159858125Z/`. Plugin files and affected test were backed
  up in its `.backups/20261015T170132254368Z/`. Rollback restores these files
  and reloads the Python plugin. No source PDFs or unrelated data were deleted.

## 2026-10-15 - Share performance calculations with NAC Closeout

- Added `scripts/sync_nac_closeout_thrust.py` to stage byte-identical backend
  calculation, fleet table, captured Airbus table and TPS rating-policy modules
  for NAC Closeout. The installed calculation filename is `fleet_performance.py`
  to avoid the case-insensitive collision with the plugin's `speedother.py`.
  That compatibility wrapper retains only the MD-80 print helper and reexports
  all numerical functions. TPS/PWB call the shared TPS rating policy.
- Shared modules now support package-relative imports. The takeoff lookup
  normalizes numerical strings from plugin forms before comparing table bounds.
  Updated workflow documentation in both projects.
- Validation: all 59 plugin tests and 25 focused backend tests passed. Shared
  source files matched byte-for-byte and 7,350 backend/plugin comparisons
  matched. No live simulator reload or authenticated document generation was
  performed. Regenerate documents after reloading the Python plugin.
- Installed nine staged files into the existing NACCloseout package. Prior
  plugin files are in its `.backups/20261015T165910924232Z/`; the four shared
  modules are new, with no previous version. Backend backups are under
  `.backups/20261015T165651965166Z/`, `.backups/20261015T165656920951Z/` and
  `.backups/20261015T165823038018Z/`. The staging script is new this task.
  Rollback restores those backups and removes the newly installed modules.
  No Railway deployment, simulator dataref write or database change.

## 2026-10-15 - Standardize fleet thrust table storage and lookup

- Added `fleet_thrust_tables.py` as the common Python registry for all existing
  Airbus, 737, 757/767, MD-80 and MD-11 thrust tables, including aliases. Entries
  share parameter, TOGA/FLEX grids, ratings, axes, source and interpolation
  fields. Existing correction/procedure fields and aircraft aliases remain.
- Mechanically relocated existing thrust literals from `SPEEDOTHER.py`,
  preserving their values and the existing legacy calculation functions.
  Added 737 rating and MD-80 normal/max support to `get_takeoff_thrust` so
  those fleets can use the same result interface. Legacy speed APIs remain.
- Updated both upload launchers to package the shared registry and captured
  Airbus module. Added `THRUST_TABLE_FORMAT.md` and updated the README.
- Validation: 23,616 pre/post migration output comparisons matched, including
  interpolation, boundaries, FLEX, derates and corrections. Twenty-five
  focused schema, fleet thrust and TPS tests passed; launcher syntax and scoped
  whitespace checks passed. No numerical table expansion or database change.
- Backups of existing files are under `.backups/20261015T165139881261Z/`.
  The registry, format guide and `tests/test_fleet_thrust_tables.py` are new,
  with no prior version. Rollback restores those backups and removes the three
  new files. This migration has not yet been deployed to Railway.

## 2026-10-15 - Present A320/A321 thrust grids as native Python tables

- Added `toliss_a32f_thrust_tables.py` containing the six active A320/A321
  N1/EPR grids as ordinary Python dictionaries keyed by aircraft and engine,
  matching the native fleet-table pattern. `SPEEDOTHER.py` imports and merges
  this dictionary directly; production runtime no longer reads JSON.
- Extended `scripts/import_toliss_a32f_thrust.py` to deterministically generate
  either JSON provenance or the Python runtime module from the two captured
  CSVs. The existing JSON remains provenance/build input only.
- Validation: 21 focused thrust/TPS tests passed with three existing optional
  dependency skips; source compilation, deterministic regeneration and scoped
  whitespace checks passed. The Python table is new and had no prior version.
  Pre-change files are under `.backups/20261015T164806Z/`. Rollback restores
  those files and removes `toliss_a32f_thrust_tables.py`.

## 2026-10-15 - Disable unsafe A319 automatic engine switching

- Disabled all A319 engine-selector writes. A live −5B6 session started at
  engine index 1, then the automatic probe changed the index to 4 and moved the
  rating reference without loading the −5B7 engine package, causing −5B6 rows
  to be labeled −5B7. A319 now captures only the engine selected at startup and
  stops after its six-altitude pass; each engine requires manual selection or
  aircraft reload followed by a fresh Auto On.
- The affected `Toliss_Rating_20261015T164040Z_1.csv` is known mislabeled and
  must not be imported as −5B7 data. A320/A321 switching and PW priority remain.
- Lua regression and Python wrapper passed. Pre-change source, tests,
  documentation and installed logger are under `.backups/20261015T164220Z/`.
  Rollback restores that backup and reloads FlyWithLua. No TPS or Railway
  deployment change.

## 2026-10-15 - Prioritize PW in the A320/A321 engine switcher

- Added A320/A321 engine index 2 as the preferred startup target. A fresh Auto
  On still resets and retries transition directions, but now begins the full PW
  pass immediately when the switch and rating change are confirmed instead of
  scanning onward to another engine.
- Lua regression and the Python wrapper passed. Updated the logger guide and
  workflow documentation. Pre-change source, tests, documentation and installed
  logger are under `.backups/20261015T163937Z/`; rollback restores that backup
  and reloads FlyWithLua. No TPS or Railway deployment change.

## 2026-10-15 - Fill low-FLEX interval from the TOGA endpoint

- Deployed release `a32f-thrust-2026.10.15.2` to Railway production as
  `fe16a0fd-a10b-4a6f-a3cc-883017ac521f`. Railway reported `SUCCESS`; live
  `/health` returned `status: ok`, the expected version and 36 archived legs.
  Release `.1` (`b3a40085-ba3b-4d49-b94a-5bed49f3d4ae`) is the rollback point.
- Added the physically defined lower endpoint to every ToLiss FLEX curve: at an
  assumed temperature equal to actual OAT, the rating is TOGA. Values between
  that endpoint and the first captured FLEX point are now interpolated at any
  requested temperature, including each 1C step. This is interpolation between
  measured endpoints, not an extension beyond them.
- Corrected unavailable Airbus runway thrust display from numerical `0.0`/`0.00`
  to `XXX`. At A321 CFM56-5B3 OAT 27C / PA 19 ft, FLEX 35/36/37 now resolves to
  97.3/97.0/96.7 N1 instead of missing values.
- Validation: 21 focused thrust/TPS tests passed with three existing optional
  dependency skips; source compilation and scoped whitespace checks passed.
  Pre-change files are under `.backups/20261015T150622Z/`. Rollback restores
  that backup and redeploys `a32f-thrust-2026.10.15.1`.
- Clean deployment stage: `/private/tmp/fos-railway-a32f-lowflex-IqSeIG`.
  No database, schema, environment, account, flight or pairing-pack mutation
  was performed.

## 2026-10-15 - Add complete ToLiss A320/A321 TPS thrust grids

- Deployed release `a32f-thrust-2026.10.15.1` to Railway production as
  deployment `b3a40085-ba3b-4d49-b94a-5bed49f3d4ae`. Railway reported
  `SUCCESS`; live `/health` returned `status: ok`, the expected version and 36
  archived legs. The prior successful deployment
  `ff32347a-4aca-45a4-9dd2-f8ed6d7093b7` is the rollback point.
- Added 1,260 captured rating cells to the active TPS lookup: A320 CFM56-5B4,
  V2527-A5 and LEAP-1A26, plus A321 CFM56-5B3, V2533-A5 and LEAP-1A33. Each engine covers
  six pressure altitudes, four actual temperatures, TOGA and eight FLEX
  temperatures. IAE renders as EPR; CFM56 and LEAP render as N1.
- Added bounded three-dimensional FLEX interpolation across pressure altitude,
  actual OAT and FLEX temperature. Lookups outside captured altitude or
  temperature coverage return unavailable. The ToLiss grids supersede earlier
  matching tables, including the A321 CFM56-5B3 ODM table. No PW values were inferred; A320 PW1127G and
  A321 PW1130G remain unavailable pending complete captures.
- Added `scripts/import_toliss_a32f_thrust.py`, generated
  `toliss_a32f_thrust_tables.json` with source filenames and SHA-256 hashes, and
  added `tests/test_toliss_a32f_thrust.py`. Updated `SPEEDOTHER.py` and
  `README.md`. The three added files had no prior version.
- Validation: 20 focused thrust/TPS tests passed, with three existing optional
  dependency skips. Representative exact cells, interpolation bounds, engine
  identity, A321 CFM supersession and missing-PW behavior passed.
- Pre-change versions of `SPEEDOTHER.py`, `README.md`, `CHANGELOG.md` and the
  existing Airbus test are under `.backups/20261015T144843Z/`; the pre-rounding
  version of the new ToLiss test is under `.backups/20261015T145029Z/`.
  Rollback restores the first backup and removes the three new files; restore
  the second test backup only if retaining the new test during rollback.
- The initial five-engine implementation is preserved under
  `.backups/20261015T145220Z/` before A321 CFM56-5B3 was changed to supersede
  its ODM table. The prior ODM regression test is under
  `.backups/20261015T145305Z/`.
- Pre-deployment `.release-version`, change log and deployment record are under
  `.backups/20261015T145833Z/`. The clean staged package was
  `/private/tmp/fos-railway-a32f-thrust-4h7yST`; it overlaid only the active
  thrust lookup, captured table and release label on the verified prior bundle.

## 2026-10-15 - Always run after the startup engine scan

- Changed the initial engine scan from a collection gate into a diagnostic
  preflight. Successful transitions continue the startup scan from the reached
  engine; failed transitions are skipped as before. When no further untried
  transition is available, the currently selected engine always begins its
  complete altitude pass at PA -1,000 regardless of scan pass/fail results.
- Manual fallback remains only for uncaptured engines after a completed pass;
  a failed startup scan can no longer leave the logger waiting without data.
- Lua syntax and offline regression pass, including the all-failed startup case.
  Pre-change files and installed script are under
  `.backups/20261015T080303Z/`; the pre-install change log is under
  `.backups/20261015T080347Z/`. The active XP11 script is byte-identical to the
  tested source. Rollback restores the first backup and reloads FlyWithLua.

## 2026-10-15 - Search all engine-transition directions

- Changed adaptive engine selection into a directed transition search for every
  loaded A319/A320/A321. Uncaptured targets are tried first from the current
  engine. When direct transitions fail, already captured engines can be used as
  intermediate bridge states and the remaining targets are retried from there.
- Each source-to-target direction is attempted once per session, preventing
  loops. A bridge engine is never collected twice; only a newly reached engine
  starts another full altitude pass at PA -1,000. Manual fallback remains when
  all reachable directed transitions are exhausted.
- Live A321 observation: PWG, IAE and CFM56 could rotate automatically, while
  LEAP did not. The search therefore attempts LEAP from each reachable engine
  and requests a manual LEAP selection only after those directed attempts fail.
- Lua syntax and offline regression pass. Pre-change files and installed script
  are under `.backups/20261015T08M39Z/`; the pre-observation change log is under
  `.backups/20261015T080129Z/`. The active XP11 script is byte-identical to the
  tested source. Rollback restores the first backup and reloads FlyWithLua.

## 2026-10-15 - Probe engine transitions with manual fallback on all A32F

- Added adaptive startup and between-pass engine probes for A319, A320 and A321.
  Each candidate transition has ten seconds to change the engine index, produce
  a material N1/EPR change, and settle for two polls. Failed or hanging targets
  are skipped. Candidates are tried high-to-low, covering the user-observed
  working A319 5B7-to-V2500 direction.
- If no remaining engine passes the probe, the run keeps its CSV open and asks
  for a manual change. A different supported, uncaptured engine must then settle
  before its complete altitude pass automatically starts at PA -1,000. Engine
  restoration remains disabled for this adaptive/manual workflow; weather,
  pressure, temperature and FLEX are still restored.
- Lua syntax and offline regression pass, including adaptive engine changes,
  full altitude ordering and manual-detection behavior. Pre-change files and
  installed script are under `.backups/20261015T075415Z/`; the pre-install
  change log is under `.backups/20261015T075707Z/`. The active XP11 script is
  byte-identical to the tested source. Rollback restores the first backup and
  reloads FlyWithLua.

## 2026-10-15 - Run complete altitude passes per engine

- Reordered collection to finish one engine across absolute PA -1,000, 0,
  2,500, 5,000, 7,500 and 10,000 ft before advancing engines. Each engine now
  produces 210 rows; full totals are 630 for A319 and 840 for A320/A321.
- A319 remains manual because programmatic transitions are asymmetric. After
  each A319 engine pass, the same session and CSV wait for a different supported
  `EngineTypeIndex`. Once the manually selected engine and ratings settle, its
  pass automatically restarts at PA -1,000. Previously captured engines are
  ignored. A320/A321 retain automatic engine selection.
- A319 completion and Auto Off no longer try to force the original engine back,
  which fixes repeated incomplete-restore messages after a manual engine change.
  FLEX, temperature, pressure and real-weather restoration remain automatic.
- Lua syntax and offline regressions pass for absolute altitude sequencing,
  automatic A320/A321 cycling, manual A319 detection/restart, labels and full
  restoration. Pre-change files and installed script are under
  `.backups/20261015T075010Z/`; the pre-install change log is under
  `.backups/20261015T075131Z/`. The active XP11 script is byte-identical to the
  tested source. Rollback restores the first backup and reloads FlyWithLua.

## 2026-10-15 - Prevent unreliable automatic A319 engine transitions

- Disabled automatic engine switching for A319 after live testing showed that
  `EngineTypeIndex` can reach the requested value while the actual engine
  package fails to complete 5B6-to-IAE or 5B7-to-5B6 transitions. A319 now
  collects 105 rows—35 points at each of three PA slices—for only the engine
  manually selected before Auto On. A320/A321 automatic cycling is unchanged.
- The user manually completed the 5B7-to-5B6 selection before the PA 5,039
  captures, so those rows remain usable as 5B6 data. The PA is internally
  consistent: starting PA was 39 ft and the measured +5,000-ft slice remained
  5,039 ft. Slow altimeter movement is expected while sea-level pressure changes.
- Updated source and operating documentation. Pre-change files and installed
  script are under `.backups/20261015T074738Z/`; the pre-correction change log
  is under `.backups/20261015T074805Z/`. Lua syntax and offline regression pass,
  and the active XP11 script is byte-identical to the tested source. Rollback
  restores the first backup and reloads FlyWithLua.

## 2026-10-15 - Automate pressure-altitude rating slices

- Auto On now repeats the all-engine 35-point sweep at starting pressure
  altitude, +5,000 ft and +10,000 ft without moving the aircraft. It adjusts
  XP11 sea-level pressure, derives the requested station pressure, and waits for
  the read-only local pressure to confirm each target within 20 ft. Every CSV
  row retains measured rather than requested PA.
- Completion, Auto Off and abort restore starting sea-level pressure in addition
  to engine, FLEX, temperature and real-weather state. Existing parked/idle,
  context, timeout and restoration safeguards remain. Targets above 20,000 ft
  are rejected. Default totals are 315 rows for A319 and 420 for A320/A321.
- Documentation explicitly treats these as simulated-pressure slices requiring
  future comparison with independent TPS/ODM or real-airport data before curve
  fitting. No claim of PA-model accuracy is made by reaching the target alone.
- Lua syntax and offline regressions pass, including measured 0/5,000-ft rows,
  all-engine cycling and full restoration. Pre-change source, documentation,
  test and installed script are under `.backups/20261015T073545Z/`; the
  pre-install change log is under `.backups/20261015T073713Z/`. The active XP11
  script is byte-identical to the tested source. Rollback restores the first
  backup and reloads FlyWithLua.

## 2026-10-15 - Auto-cycle engines and restore the fast rating grid

- Restored the 35-point-per-engine grid: OAT 10/20/30/40 C with TOGA and valid
  FLEX 40/45/50/55/60/66/70/75 C. One Auto On now captures 105 points across
  the three supported A319 engines or 140 across the four A320/A321 engines.
- Auto On begins with the selected engine, writes `AirbusFBW/EngineType` for
  each remaining supported engine, verifies `EngineTypeIndex`, waits for rating
  values to settle, and labels rows using the aircraft-specific mapping. Auto
  Off, abort and completion restore the original engine along with FLEX and
  weather. Engine switching relies on the user's live confirmation that ToLiss
  permits it with engines running; live end-to-end cycling remains to be run.
- Updated documentation and regression coverage. Lua syntax and offline tests
  pass for all-engine cycling, exact labels, single-file output, restoration,
  existing guards and failure paths. Pre-change files are under
  `.backups/20261015T073113Z/`; the pre-install change log is under
  `.backups/20261015T073241Z/`. The active XP11 script is byte-identical to the
  tested source, and its previous version is in the `installed` subdirectory of
  the first backup. Reload FlyWithLua before running. Rollback restores those
  files and reloads FlyWithLua; existing CSVs are untouched.

## 2026-10-15 - Map supported ToLiss engines and densify rating capture

- Added exact aircraft-specific labels for all supported ToLiss A319, A320 and
  A321 engine choices. The installed sound configuration establishes family
  indexes 0 IAE, 1 CFM, 2 PW, 3 LEAP and 4 CFM2; official product engine lists
  identify the ratings. Unsupported shared-code slots remain raw rather than
  being mistaken for selectable engines.
- Replaced the 35-point starter grid with a 266-point single-altitude grid:
  OAT -10, 0 and every 5 C through 50; TOGA plus FLEX every 2 C from 30 through
  74 and FLEX 75, subject to the existing OAT+2 validity rule. Auto On/Off,
  two-poll settling, simultaneous N1/EPR capture and all safety/restoration
  guards are unchanged. Engine and altitude selection remain manual.
- Updated the logger guide, README and offline regression. Pre-change files are
  backed up under `.backups/20261015T071642Z/`; the pre-correction guide and
  change log are under `.backups/20261015T071720Z/`, and the pre-validation log
  under `.backups/20261015T071743Z/`. Lua syntax and the combined logger
  regression pass; an independent count confirms 266 valid default points.
  The active XP11 script is byte-identical to the verified source; its prior
  version is in `.backups/20261015T071642Z/installed/`. Reload FlyWithLua before
  collecting. Rollback restores those paths and reloads FlyWithLua.

## 2026-10-15 - Add A319 CFM56 5B7 engine mapping

- Added the user-confirmed mapping `a319_XP11.acf` engine index 4 to
  `A319 CFM56-5B7` in the compact ToLiss logger and guide. No collection grid,
  rating logic or existing CSV changed.
- Prior source, guide and installed script are backed up under
  `.backups/20261015T071301Z/`. Rollback restores that installed file and
  reloads FlyWithLua.

## 2026-10-15 - Correct A321 engine labels

- Applied the user's confirmed A321 `EngineTypeIndex` mapping: 0 IAE, 1 CFM56,
  2 PW and 3 LEAP. Future CSVs use these names; existing captures remain
  unchanged and can be relabelled from their preserved indexes.
- Recorded `AirbusFBW/EngineType` as the candidate selection control while
  retaining `EngineTypeIndex` as readback. Automatic engine switching was not
  implemented or tested; it needs parked engines-off validation and may require
  aircraft reload.
- Prior source, guide, documentation and installed script are backed up under
  `.backups/20261015T071049Z/`. Rollback restores the installed backup and
  reloads FlyWithLua.

## 2026-10-15 - Generalize fast logger across ToLiss A32F

- Updated the combined logger for ToLiss A319, A320 and A321 filenames. Removed
  the A321-only guard and read direct N1-named and EPR rating references
  simultaneously. Compact CSV is now `alt_ft,temp_c,engine,n1_ref,epr,flex_c`.
- Retained the same 35 planned OAT/FLEX points and fast two-poll settling. No
  performance or safety guards were removed. Invalid/missing rating references
  are blank; at least one must be usable. The N1-named reference is deliberately
  labelled `n1_ref` because IAE may expose normalized thrust there.
- Known mapping is limited to the user-confirmed A321 IAE session at raw index 1.
  Other combinations retain aircraft filename and raw engine index rather than
  guessing a variant. Direct N1/EPR values still require ECAM comparison.
- Lua syntax and offline regression validate six-column formatting, simultaneous
  100/1.601 capture, blank invalid EPR, A319/A320/A321 acceptance, unrelated
  aircraft refusal, fast capture, aborts and restoration. Live testing remains.
- Prior source, documentation, tests and installed script are backed up under
  `.backups/20261015T065349Z/`, preserving paths. Rollback: Auto Off, restore
  the installed backup and reload FlyWithLua.
- Installed the byte-matching v4 script into the active XP11 FlyWithLua Scripts
  directory. A FlyWithLua reload is still required before v4 becomes live.
  Pre-install CHANGELOG state is backed up under `.backups/20261015T065524Z/`.

## 2026-10-15 - Direct EPR and fast five column ToLiss capture

- Updated `scripts/flywithlua/Toliss_Rating_Logger.lua`, its guide, README and
  Lua regression. CSV output is now only pressure altitude, actual OAT, engine,
  direct N1/EPR rating and FLEX. Earlier CSV files are unchanged.
- The installed A321 plugin contains `AirbusFBW/THRRatingEPR`; the logger now
  reads it directly for the user-confirmed A321 IAE session. Defaults require
  `a321_XP11.acf` and observed engine index 1. Missing, wrong-scale or mismatched
  inputs refuse collection; normalized `THRRatingN1` never substitutes for EPR.
  The exact IAE subrating and live ECAM agreement remain unverified.
- Fast mode uses two stable polls, at least one second after FLEX changes, with
  parameter-specific tolerances. Existing context, timeout and restoration
  safeguards remain. Diagnostics moved to Log.txt; no TLA N1 is logged.
- Lua syntax and offline regression passed for direct 1.601 EPR despite a
  normalized value of 100, five-column formatting, source/engine rejection,
  fast capture, aborts and restoration. Live operation remains to be verified.
- Prior source, documentation, test and installed script are backed up under
  `.backups/20261015T064638Z/`, preserving paths. Rollback: Auto Off, confirm
  restoration, restore the installed backup and reload FlyWithLua.
- Installed the byte-matching v3 script in the active XP11 FlyWithLua Scripts
  directory after the prior 35-point run completed and restored its starting
  settings. The simulator still requires a FlyWithLua reload before v3 is live.
  Pre-install CHANGELOG state is under `.backups/20261015T065216Z/`.

## 2026-10-15 - Merge ToLiss collection into Auto On and Auto Off

- Created `scripts/flywithlua/Toliss_Rating_Logger.lua` and its guide, combining
  settled CSV capture and OAT/FLEX sweep with only two macros. No TLA N1 or
  actual engine N1 capture. Raw THRRatingN1 is not assumed to be N1: unconfirmed
  and EPR-normalized sessions leave physical N1/EPR columns blank. A real EPR
  rating dataref/mapping remains unavailable; normalized 100 is never converted
  to 1.601 or treated as N1. Exact engine identity requires user confirmation.
- Weather writes wait for asynchronous readback/convergence instead of failing
  immediately. Restoration retries during normal execution for 30 seconds.
  This fixes a synchronous-readback assumption, not a verified weather-provider
  diagnosis. Live weather/FLEX operation remains to be tested.
- Added `tests/lua/test_toliss_rating_logger.lua` and
  `tests/test_toliss_rating_logger.py`; updated README and both legacy guides.
  Offline checks passed for capture, CSV shape, restoration, idle guard,
  timeout, rejected FLEX, throttle abort, delayed weather and normalized-EPR
  exclusion. Lua syntax passed. Installed the byte-matching combined script
  in the active X-Plane FlyWithLua Scripts directory; Lua reload and live
  validation remain for the user. Moved the two old scripts, recoverably, to
  `Scripts (disabled)/ToLiss-legacy-20261015T063306Z/` under FlyWithLua.
- Prior documentation and initial new-file revisions backed up in
  `.backups/20261015T063306Z/` preserving paths; installed originals also in its
  `installed/` directory. The pre-install log revision is backed up under
  `.backups/20261015T063800Z/`. Newly created files otherwise
  have no prior version. Rollback: Auto Off, verify restoration, replace the
  combined script with the saved originals and reload Lua. Existing CSVs and
  aircraft files remain untouched; hard crashes cannot execute restoration.

## 2026-10-15 - Word test plan for ToLiss CFM N1 collection

- Created `output/Toliss_CFM_N1_Test_Regime.docx`: three-page variant matrix,
  main grid, bleed/anti-ice checks, boundary tests, held-out validation and
  collection procedure. Preserves the simulator-only scope and ±0.5 N1 target.
- Rendered all three pages and visually checked tables, text and pagination.
  No simulator testing or software behaviour changed. Exact selectable engine
  variants remain installation-dependent; current automation is XP11 OAT/FLEX
  only. New document had no prior version; initial layout revision and prior
  CHANGELOG saved under `.backups/20261015T061402Z/`. Rollback removes the new
  document and restores the prior change log if needed.

## 2026-10-15 - Automate parked-idle ToLiss OAT/FLEX collection

- Added `scripts/flywithlua/Toliss_N1_Sweep.lua` and `TOLISS_N1_SWEEP.md`:
  explicit-start XP11 temperature/FLEX sweep, settled rating-N1 CSV capture,
  idle/context guards, timeout, and starting-value restoration. Does not write
  throttle/bleeds/pressure or alter FOS calibration. Updated README and logger
  guide to distinguish this optional writer from the read-only logger.
- New offline tests: `tests/lua/test_toliss_n1_sweep.lua` and
  `tests/test_toliss_n1_sweep.py`. Lua syntax and mocked six-point run passed,
  including CSV width, completion/stop restoration, non-idle refusal, timeout,
  rejected FLEX writes and throttle abort. Live simulator writes are untested;
  XP12, altitude sweeps and engine selection are not supported.
- Existing documentation backed up under `.backups/20261015T060131Z/`, with
  relative paths preserved. New files have no prior versions. Original installed
  logger left untouched. Rollback: stop/restore, remove the sweep script from
  the simulator if installed; restore documentation from backups as needed.
  Hard crashes cannot execute restoration; original settings are in Log.txt.

## 2026-10-14 - Correct Hawaiian release data and embed TPS/TLR

- Corrected the Hawaiian release review items in `MASTERLOG_Hawaiian.py`:
  fuel/time and top-summary fields now use stable columns; the wind-level row
  is populated; taxi-out/in and scheduled departure/arrival times print as
  pairs; wind and temperature deviations use `P`/`M`; alternate routing prints
  its flight level; runway conditions, dispatcher, crew, and available phone
  data come from the OFP. The brief header now uses the existing operator-name
  mapping instead of a hard-coded Hawaiian name.
- Removed the synthetic Hawaiian takeoff-data reconstruction. The already
  generated TPS/TLR PDF is inserted intact after the release/briefing pages,
  retaining its own calculations and layout. When dispatcher remarks are not
  supplied, the briefing now gives a factual airport-weather overview and an
  enroute-advisory count from the OFP. SimBrief chart URLs remain handled by
  the shared generator; this offline preview could not download them because
  DNS/network access was unavailable.
- Updated `tests/test_hawaiian_format.py` and release label
  `.release-version`. Prior files and the prior preview are under
  `.backups/20261014T021500Z/`; no database or schema change was made.
- Validation: the Hawaiian focused regression and the complete isolated
  Python/JavaScript check suite passed. A 19-page representative packet was
  generated from the supplied DFW-CLT OFP; pages 1-3 were rendered and visually
  inspected, confirming aligned columns and the generated TPS beginning on
  page 3. Railway deployment `ff32347a-4aca-45a4-9dd2-f8ed6d7093b7`
  completed successfully. Public health returned `status: ok` and version
  `hawaiian-brief-2026.10.14.2`; startup logs show Gunicorn listening and its
  worker booting. The previous successful deployment
  `270a353b-09a7-45a7-9fa0-cb0bde27772a` is the rollback point. Rollback is
  also available from the backed-up source/test/version set above. Final
  documentation backups are under `.backups/20261014T190500-0400/`.

## 2026-10-14 - Add selectable Hawaiian release format

- Added `MASTERLOG_Hawaiian.py`, a separate fixed-width portrait renderer based
  on the post-cover pages of the DCA24LA034 Hawaiian Airlines release. It uses
  Courier New, historical upper-right brief pagination, matching page footers,
  and explicit fixed-width page breaks. The NTSB-inserted cover is excluded.
- `release_engine.py` and Settings now expose `Hawaiian` as an opt-in release
  format with TPS; it is not an automatic operator default. Updated `README.md`,
  `.release-version`, and added `tests/test_hawaiian_format.py`.
- The new module and test have no prior versions. Existing-file backups are
  under `.backups/20261014T150000-0400/`; the first wrapper revision and
  pre-validation change log are under `.backups/20261014T150100-0400/`.
  The focused renderer regression and complete local Python/JavaScript suite
  passed. A 74-page representative release was generated, its first four pages
  were rendered and visually inspected, and PDF resources confirm an embedded
  Courier New subset. The pre-validation change log is backed up under
  `.backups/20261014T150200-0400/`.
- The first deployed attempt reproduced only the Hawaiian page header/footer
  around the existing American/FOS document structure and was rejected as an
  inaccurate match. That wrapper, test, and change log are backed up under
  `.backups/20261014T184500-0400/`. Production rollback to the prior known-good
  `md8x-tps-2026.10.14.5` package was started immediately. The replacement
  builds the Hawaiian packet order directly from SimBrief XML: release/version
  identity, HAL-style fuel and weight grid, ICAO FPL, wind summary, delay-fuel
  breakdown, MEL/CDL and briefing blocks, takeoff/landing report heading,
  followed by weather and airport NOTAM sections. Replacement validation and
  deployment are pending; no database or schema change is involved.
- The second structural pass also translates the generated runway results into
  the Hawaiian TLR vocabulary and order (`TLR-2`, `/// TAKEOFF DATA ///`, the
  planned-runway summary, ACARS runway list, dry PTOW table, and landing-data
  handoff) instead of embedding the visually incompatible Masterlog TPS page.
  Its prior renderer and change log are under
  `.backups/20261014T185200-0400/`.
- Validation: the structured-format regression and complete local and isolated
  Python/JavaScript suites passed. The corrected 17-page representative release
  was rendered and visually compared with the Hawaiian reference; its release,
  fuel/wind, and TLR pages use the matching section order and fixed-width
  density, and PDF resources contain an embedded Courier New subset. The prior
  previews are under `.backups/20261014T185000-0400/` and
  `.backups/20261014T185300-0400/`; final source/test revisions are under
  `.backups/20261014T185400-0400/` and `.backups/20261014T185500-0400/`.
  Railway deployment `270a353b-09a7-45a7-9fa0-cb0bde27772a` completed
  successfully. Public health returned `status: ok` and version
  `hawaiian-brief-2026.10.14.1`; startup logs show Gunicorn listening and its
  worker booting. The tested package was
  `/private/tmp/fos-railway-hawaiian-structured-kAe63v` and contained no local
  database, backups, or generated output. Final documentation backups are under
  `.backups/20261014T185700-0400/`. No database or schema change was made.

## 2026-10-14 - Use Courier New for FOS releases

- `MASTERLOG_FOS.py` now selects the bundled regular Courier New face for the
  default/headless FOS release. `assets/fonts/CourierNew-Regular.ttf` is new and
  has no prior version to back up. JetPlan remains on built-in thin Courier.
- `README.md` documents the format-specific defaults. Prior source,
  documentation, deployment record, and release label are backed up under
  `.backups/20261014T113146-0400/`.
- `tests/test_fos_textual_notams.py` now verifies that the portrait FOS output
  embeds Courier New and does not fall back to built-in Courier or DIN. Its
  prior version and the pre-validation change log are backed up under
  `.backups/20261014T114000-0400/`; the replaced preview is under
  `.backups/20261014T113159-0400/`.
- Validation: the focused font/portrait regression and complete local and
  isolated-package Python/JavaScript suites passed. The representative release
  was rendered and visually inspected; PDF resources contain an embedded
  Courier New subset. Railway deployment
  `ebf84c3f-f9c0-4b22-a40d-d484918896bf` completed successfully, and public
  health returned `status: ok` with version `md8x-tps-2026.10.14.5`. Startup
  logs show Gunicorn listening and its worker booting. The tested package was
  `/private/tmp/fos-railway-fos-courier-new-clean-a1SiMu` and contained no
  backup directory, database, or generated output. Final documentation backups
  are under `.backups/20261014T114100-0400/`. Rollback by restoring the listed
  backups, removing the new font asset, and redeploying
  `9de0f56f-f917-4ff5-9e2c-b2a20470e267`; no database or schema changes are
  involved.

## 2026-10-14 - Restore legacy textual FOS NOTAMs

- `MASTERLOG_FOS.py` no longer sends weather and NOTAM blocks through the
  FlightKeys landscape card renderer. FOS now prints those blocks as continuous
  portrait Courier text and converts the decorative separator to ASCII for
  reliable PDF rendering. Masterlog and JetPlan behavior is unchanged.
- `README.md` documents the format boundary. Backups are under
  `.backups/20261014T111401-0400/`; `tests/test_fos_textual_notams.py` is new and
  therefore has no prior version to back up.
- Validation: the focused portrait-NOTAM PDF regression and complete
  Python/JavaScript suite passed. A 79-page representative FOS release was
  generated and its transition into portrait textual weather/NOTAMs was
  visually inspected; PDF resources contain only standard Courier and
  Helvetica, with no FlightKeys DIN/card font. Remote OFP chart images were
  unavailable during the offline preview and are unrelated to NOTAM layout.
  The isolated package passed the same suite and Railway deployment
  `9de0f56f-f917-4ff5-9e2c-b2a20470e267` completed successfully. Public health
  returned `status: ok` and version `md8x-tps-2026.10.14.4`; startup logs show
  Gunicorn listening and its worker booting. No authenticated production
  release was generated. Release/documentation backups are under
  `.backups/20261014T111550-0400/`; final deployment-record backups are under
  `.backups/20261014T112004-0400/`; the replaced preview is under
  `.backups/20261014T111430-0400/`. Rollback by restoring the listed backups;
  no database or schema changes are involved.

## 2026-10-14 - Use thin Courier for FOS and JetPlan

- `MASTERLOG_FOS.py` and `MASTERLOG_JetPlan.py` now select ReportLab's built-in
  regular Courier for default/headless output, avoiding host-specific Courier
  New or Courier Prime substitution while producing the requested thinner text.
- `release_engine.py` and `README.md` document that format choice `1` is the
  portable thin Courier default. Existing alternate font choices remain intact.
- Backups: `.backups/20261014T110852-0400/MASTERLOG_FOS.py`,
  `.backups/20261014T110852-0400/MASTERLOG_JetPlan.py`,
  `.backups/20261014T110852-0400/release_engine.py`,
  `.backups/20261014T110852-0400/README.md`, and
  `.backups/20261014T110852-0400/CHANGELOG.md`.
- Validation: generated and visually reviewed representative FOS and JetPlan
  release PDFs; PDF resource inspection confirmed both use standard Type 1
  `Courier` and do not substitute Courier New or Courier Prime. Python source
  compilation and the complete Python/JavaScript suite passed. The final
  validation-era change log is backed up at
  `.backups/20261014T111039-0400/CHANGELOG.md`. Remote OFP chart images were
  unavailable during the offline preview and are unrelated to font rendering.
  Rollback by restoring the listed backups; no database or schema changes are
  involved.

## 2026-10-14 - Separate MD-8x pressure altitude and flight/date

- `write_tps_section.py` gives the MD-8x station header a dedicated fixed-width
  grid and shifts the `PRES ALT` label two characters right. Four-character
  altitudes can no longer run into the flight/date value. Other fleet headers
  retain their existing positions.
- Updated `README.md` and `tests/test_md8x_epr.py`. Prior files and the previous
  PDF preview are under `.backups/20261014T110321-0400/`; the pre-validation
  change log is under `.backups/20261014T110430-0400/`; the final label-position
  adjustment is under `.backups/20261014T110945-0400/`. No database, schema,
  cached release or production deployment was modified.
- Validation: the focused four-character-altitude regression, Python
  compilation, and the complete Python/JavaScript suite passed. The regenerated
  two-page preview was rendered and visually inspected; `PRES ALT` and
  `FLT/DTE` have a clear gutter with aligned values and no clipping or overlap.
  Remote OFP chart images were unavailable during the offline preview and are
  unrelated to the W&B/TPS PDF. Restore the listed backups to roll back.

## 2026-10-14 - Repair mixed-version MD-80 release import

- `MASTERLOG.py` no longer requires the new MD-80 cargo allocator exports from
  `masterlog_core.py` at import time. It carries the same four effective limits
  and deterministic allocator locally, so release generation remains available
  if Railway briefly pairs the new renderer with a legacy shared core.
- Updated `.release-version` to `md8x-tps-2026.10.14.3`. Prior versions of the
  renderer, release label, change log and deployment record are under
  `.backups/20261014T094913-0400/`. No database or schema change is involved.
- Validation: Python compilation, the complete Python/JavaScript suite, and a
  compatibility smoke test all passed. The smoke test removed the new MD-80
  symbols from the loaded shared core before importing `MASTERLOG`, directly
  reproducing the production version skew while confirming the repair.
- Deployed as Railway deployment `a38df24e-10c5-4c97-bf5a-b6de6002e50b`.
  Railway reported `SUCCESS`; live health returned `status: ok`, version
  `md8x-tps-2026.10.14.3`, and 31 archived legs. Startup logs show Gunicorn and
  its worker starting without an import error. The authenticated release-status
  endpoint could not be queried anonymously, and Railway container SSH was
  unavailable without a configured key, so no live release was generated.
  Restore the listed backups or use deployment
  `5274bc9f-171e-413b-b25d-b19093c966fc` to roll back.

## 2026-10-14 - Correct MD-80 cargo capacity to dispatch maxima

- `masterlog_core.py` replaces the simulator-derived 7,164 lb four-zone cap
  with the historical dispatch compartment maxima F1 3,950 / F2 2,124 / MB
  6,075 / A1 4,320 / A2 2,324 lb. Because the requested WBD has only
  F1/F2/A1/A2, MB is apportioned proportionally into those four labels,
  yielding displayed maxima 5,837 / 3,139 / 6,383 / 3,434 lb. The effective
  limits total 18,793 lb, F2 and A1 are no longer mirrored, and aft capacity
  remains greater than forward capacity.
- Updated `README.md` and `tests/test_md8x_epr.py`; the previous files and PDF
  preview are under `.backups/20261014T020040-0400/`; the pre-validation
  change log is under `.backups/20261014T020215-0400/`. No database, schema,
  cached release or production deployment was modified.
- Validation: focused capacity/allocation tests, Python compilation, and the
  complete Python/JavaScript regression suite passed. The regenerated PDF was
  visually inspected and shows distinct four-zone limits totaling 18,793 lb;
  its 4,220 lb sample load is distributed F1 1,311 / F2 705 / A1 1,433 /
  A2 771 without clipping or overlap. Restore the listed backups to roll back.
- Deployed with the spacing changes as release `md8x-tps-2026.10.14.2`,
  Railway deployment `5274bc9f-171e-413b-b25d-b19093c966fc`. Railway reported
  `SUCCESS`; live health returned `status: ok`, the expected version, and 29
  archived legs. The clean package `/private/tmp/fos-railway-md8x-layout-355Txo`
  contained no database, backup, generated PDF, or local TPS output. No schema,
  environment, production account/flight, cached release, or pairing-pack
  mutation was performed. Release/documentation backups are under
  `.backups/20261014T020336-0400/`; rollback deployment is
  `0b8044ec-1850-4df9-9a12-c5846d77d607` (`md8x-tps-2026.10.14.1`).

## 2026-10-14 - Open up MD-8x runway-row spacing

- `write_tps_section.py` removes the redundant `STAB` column and per-runway
  trim placeholder from MD-8x rows. The released width is redistributed across
  FLP, A/C, EPR, V-speed, EXT, assumed-temperature and MTOW columns to match
  the more open historical TPS grid. The TOW CG/O/RET/MM summary also uses
  three distinct fixed-width columns instead of a compressed label/value run.
  Other aircraft formats are unchanged.
- Updated `README.md` and `tests/test_md8x_epr.py`. Prior versions are under
  `.backups/20261014T015616-0400/`; the pre-validation change log is under
  `.backups/20261014T015756-0400/`. The follow-up TOW-CG spacing backup,
  including the prior preview, is under `.backups/20261014T015839-0400/`.
  Created
  `output/pdf/MD8x-runway-spacing-preview.pdf`, which has no prior version.
  No database, schema, cached release or production deployment was modified.
- Validation: all focused MD-8x checks, Python compilation, and the complete
  Python/JavaScript regression suite passed. The supplied KDFW-KCLT XML was
  rendered to the two-page preview and both pages were visually inspected;
  the runway grid has no STAB/X.X column, all labels and values are aligned,
  and no text is clipped or overlapping. Remote OFP chart images were not
  available during this offline preview and are unrelated to the W&B/TPS PDF.
  Restore the listed backups and remove the new preview to roll back.
- Deployed together with the corrected MD-80 cargo limits as release
  `md8x-tps-2026.10.14.2`; deployment and rollback details are recorded above.

## 2026-10-14 - Match MD-8x TPS and W&B station format

- `SPEEDOTHER.py` adds the MD-88 ODM page 2-6 normal TO-rating EPR table while
  retaining page 2-8 maximum-rating EPR for FLEX and reserve thrust.
  `write_tps_section.py` follows the historical dispatch terminology: `MAX`
  displays normal-rating EPR, `RSV` displays maximum-rating EPR, each with
  A/C ON/OFF values. TOW CG now appears once, the runway bleed column is
  labeled `A/C`, and MD-8x rows add `EXT` as V2+5. The corrected KDFW-KCLT
  sample includes the updated TPS and W&B proof.
- `masterlog_core.py` defines four MD-80 cargo zones from the supplied Rotate
  load-manager image: F1/F2/A1/A2 limits of 551/1102/1102/4409 lb, converted
  from 250/500/500/2000 kg. `MASTERLOG.py` allocates actual MD-80 cargo
  proportionally to those limits, producing a deterministic aft bias without
  exceeding a zone or changing the cargo total. Cargo above combined capacity
  is explicitly reported as unallocated. Other aircraft retain their prior
  W&B distribution.
- Updated `README.md` and `tests/test_md8x_epr.py`. Existing-file backups are
  under `.backups/20261014T020500-0400/`; the prior sample and documentation
  are under `.backups/20261014T022500-0400/`. No database, schema, cached
  release or production deployment was modified.
- Validation: Python compilation, four focused rating/cargo tests, and an
  integrated parse of the supplied KDFW-KCLT XML passed. The output has one
  TOW CG label; MAX 2.00/2.02, RSV 2.05/2.07, five FLEX rows at 1.88 EPR with
  EXT equal to V2+5, and W&B loads F1 325 / F2 649 / A1 649 / A2 2597 for
  4,220 lb cargo. The clean deployment package then passed the complete Python
  and JavaScript suite and imported against an in-memory database.
- Deployed release `md8x-tps-2026.10.14.1` to Railway production as deployment
  `0b8044ec-1850-4df9-9a12-c5846d77d607`; Railway reported `SUCCESS` and live
  health returned `status: ok`, the expected version, and 113 archived legs.
  The clean package `/private/tmp/fos-railway-md8x-23kAsm` contained no backup
  directory, database, or locally generated TPS output. No schema, environment,
  production account/flight, cached release, or pairing-pack mutation was
  performed. Existing cached TPS releases require regeneration.
- Release/documentation backups are under
  `.backups/20261014T014030-0400/`. Restore the listed implementation backups
  or use Railway deployment `ddf7047b-55ed-4884-85f2-3d0f4065eea8`
  (`a32f-aom-speeds-2026.10.13.1`) to roll back.

## 2026-10-14 - Generate MD-83 sample TPS

- Created `output/tps/KDFW-KCLT_AAL1402_sample_TPS.txt` from the supplied
  KDFW-KCLT SimBrief XML. The sample retains the generated load-closeout
  warning, runway selection, V-speeds, airport notes and analysis data. At
  OAT 27C, pressure altitude 550 ft and assumed temperature 48C, its runway
  rows show 1.88 EPR from the corrected MD-8x maximum-rating table; the header
  shows 2.05 MAX EPR and 2.07 with packs off.
- The sample is new and has no prior version. The prior `CHANGELOG.md` is under
  `.backups/20261014T014000-0400/`; the validation-note revision is under
  `.backups/20261014T014500-0400/`. Validation: regenerated the TPS directly
  from the XML, confirmed five runway rows all show 1.88 EPR / 48C, and matched
  the saved file structurally apart from the renderer's current-time header.
  No database, cached release or production deployment was modified. Remove
  the sample file and restore the change log backup to roll back.

## 2026-10-14 - Base MD-8x FLEX EPR on the maximum-rating table

- `SPEEDOTHER.py` now uses only the MD-88 ODM page 2-8 JT8D-219 MAX RATING
  EPR cells for both maximum and assumed-temperature lookups. The prior
  below-12C rows were removed because the source publishes one `12 & below`
  row. MD80, MD83, MD88 and S80 identifiers now resolve to the supplied
  JT8D-219 table. `README.md` documents the lookup basis and corrections.
- Added `tests/test_md8x_epr.py`; it had no prior version. Existing-file
  backups are under `.backups/20261014T011700-0400/`; follow-up documentation
  backups are under `.backups/20261014T012300-0400/` and
  `.backups/20261014T012500-0400/`. No database, schema, stored flight, cached
  release or production deployment was modified.
- Validation: visually inspected the rendered source page and compared all
  retained cells with the extracted table; Python compilation passed; two
  focused regressions passed when invoked directly. The requested OAT 12C,
  pressure altitude 600 ft, assumed temperature 50C case returns 1.86 EPR.
  The repository-wide checker could not complete because this environment
  lacks pytest and several optional dependencies, and its per-file launcher
  does not retain the repository import path. The separate MAX CLIMB EPR floor
  noted on page 2-8 remains unmodeled because no max-climb schedule is loaded.
  Roll back by restoring
  `SPEEDOTHER.py`, `README.md` and `CHANGELOG.md` from the backup directory and
  removing `tests/test_md8x_epr.py`.

## 2026-10-13 - Align ETOPS critical-fuel page with SimBrief

- `MASTERLOG.py` now uses SimBrief-measured ETOPS table margins and fixed
  column anchors, separating the `SEQ` and `TYPE` headers and aligning the
  point, diversion-fuel, time, scenario, and weather-window fields. The title
  band and point/detail spacing also follow the supplied SimBrief OFP more
  closely without changing the separate oceanic-route title bands. Its page
  header now uses the OFP generation time (rather than scheduled departure)
  and displays an integer SimBrief release as `1.0`, matching the other pages.
- The ETOPS header preserves an XML-provided rule/maximum distance at source
  precision, with the former longest-diversion fallback for older XML.
  Diversion rows recognize additional SimBrief burn and required-fuel field
  names before falling back to point-level values, preventing one alternate's
  figures from being repeated for another.
- Added `tests/test_etops_layout.py`; it had no prior version. Prior versions
  of `MASTERLOG.py` and this change log are under
  `.backups/20261013T133938-0400/`. No database, schema, stored flight, or
  production release was modified.
- Validation: generated and rendered a synthetic KLAX-PHLI ETOPS page, visually
  compared it with the supplied SimBrief page, verified the extracted text and
  measured column coordinates with the new regression, and compiled both
  changed Python files. The local environment does not include `pytest`, so
  the regression function was invoked directly and passed. Roll back by
  restoring the two backed-up files and removing the new test file.

## 2026-10-13 - Omit registration from ForeFlight export

- `server.py` no longer appends the SimBrief tail number to the ForeFlight
  Maps link. ForeFlight therefore retains the user's selected/default aircraft
  instead of trying to match a dispatch registration and falling back to the
  wrong profile. `simbrief_ofp.py` translates SimBrief step climbs to
  ForeFlight waypoint altitude constraints. Route, TAS, fuel flow, initial
  cruise altitude, step climbs, and Zulu ETD remain.
- Updated `simbrief_ofp.py`, `tests/test_foreflight_export.py`, `README.md`, and
  `.release-version`. Prior versions are under
  `.backups/20261013T043000Z/`. No database, schema, stored flight, cached
  release, or production record was modified.
- Validation: the focused regression and the supplied JFK-LAX OFP verify both
  explicit and airway-contained step climbs (`MRB/F340`, `FSM/F360`) while
  omitting registration. Template JavaScript, compilation, and the complete
  isolated staged suite passed. The clean package
  `/private/tmp/fos-railway-foreflight-noreg-ZcItWB` contained no database or
  backup files. Railway deployment `00c86f3b-eda6-44ea-8287-278695923f61`
  reported `SUCCESS`/`RUNNING`; live health returned `status: ok`, version
  `foreflight-export-2026.10.13.2`, and 113 archived legs. No authenticated
  production ForeFlight export was performed. Final documentation backups are
  under `.backups/20261013T041948Z/`. Roll back from
  `.backups/20261013T043000Z/` or deployment
  `2b0ec0c9-ebcd-414f-aca1-5ca4ce71a90f`.

## 2026-10-13 - Expand ForeFlight route export

- `simbrief_ofp.py` now retains SimBrief cruise TAS, average fuel flow,
  initial cruise altitude, and Zulu estimated departure alongside the route
  and tail number. `server.py` appends valid available values to ForeFlight's
  documented Maps URL as knots, the OFP's pounds- or kilograms-per-hour fuel
  units, feet, aircraft profile, and ETD; malformed or absent optional values
  are omitted.
- Updated `README.md`, `.release-version`, and added
  `tests/test_foreflight_export.py`. The new test has no prior version;
  existing-file backups are under `.backups/20261013T072000Z/`. No database,
  schema, stored flight, cached release, or production record was modified.
- Validation: the focused SimBrief extraction/ForeFlight-order regression,
  template JavaScript parsing, compilation, and the complete isolated staged
  suite passed. The clean package `/private/tmp/fos-railway-foreflight-nkSe8M`
  contained no database or backup files. Railway deployment
  `2b0ec0c9-ebcd-414f-aca1-5ca4ce71a90f` reported `SUCCESS`/`RUNNING`; live
  health returned `status: ok`, version `foreflight-export-2026.10.13.1`, and
  113 archived legs. No authenticated production flight/export was performed.
  Existing saved legs need one SimBrief refresh to acquire the new fields.
  Final documentation backups are under `.backups/20261013T041216Z/`. Roll
  back existing files from `.backups/20261013T072000Z/`, remove the new test,
  or use deployment `501e7fbc-684f-4a0c-8f8c-276a57a1c83d`.

## 2026-10-13 - Refresh both Overview times without extra labels

- `server.py` removes the unrequested `Actual OUT` presentation label. A saved
  HI117 OUT now refreshes both the airport-local departure and its block-time
  arrival projection on the visible flight card; clearing the times restores
  both clocks through the normal estimate/schedule priority chain.
- Updated `tests/test_turn_integration.py`, `README.md`, and `.release-version`.
  Prior versions are backed up under `.backups/20261013T074000Z/`. No database,
  schema, stored flight, cached release, or production record was modified.
- Validation: focused HI117/turn integration, template JavaScript, compilation,
  and the complete isolated staged suite passed. The clean package
  `/private/tmp/fos-railway-arrival-pill-8pWU4V` contained no database or backup
  files. Railway deployment `501e7fbc-684f-4a0c-8f8c-276a57a1c83d` reported
  `SUCCESS`/`RUNNING`; live health returned `status: ok`, version
  `tps-layout-2026.10.12.4`, and 113 archived legs. No authenticated production
  HI117 edit was performed. Final documentation backups are under
  `.backups/20261013T070400Z/`. Roll back the implementation from
  `.backups/20261013T074000Z/` or use Railway deployment
  `1097acfe-1164-48bc-9172-c1e86b39e67b` (`tps-layout-2026.10.12.3`).

## 2026-10-12 - Refresh the departure time from HI117 actual OUT

- `server.py` now gives `actual_out_local` priority over estimated and scheduled
  departure clocks on the Overview flight card. Saving or clearing HI117 times
  returns the safely formatted departure display and updates the visible card
  immediately without a page reload; recorded values are labeled `Actual OUT`.
- Updated `tests/test_turn_integration.py`, `README.md`, and the release label.
  Prior versions are backed up under `.backups/20261013T072000Z/`. No database,
  schema, stored flight, cached release, or production record was modified.
- Validation: the OUT-only regression verifies the server-rendered 10:00 AM
  actual departure and the restored 9:00 AM schedule after clearing. The full
  isolated staged suite passed, including template JavaScript parsing.
- Deployed as `tps-layout-2026.10.12.3`, Railway deployment
  `1097acfe-1164-48bc-9172-c1e86b39e67b`; live health returned `status: ok`,
  the expected version, and 113 archived legs. The clean package
  `/private/tmp/fos-railway-out-pill-Nxz1OD` contained no database or backup
  files at upload. Final documentation backups are under
  `.backups/20261013T073000Z/`. Roll back through deployment
  `aae00f5e-05cb-44e3-afd1-1bb7b137098f` or restore the implementation files
  under `.backups/20261013T072000Z/`.

## 2026-10-12 - Apply marked TPS header, balance and note corrections

- `write_tps_section.py` now prints the scheduled UTC departure day in the
  legacy `FLT/DTE` token, restores the `ZFW CG` heading/value as the explicit
  unavailable-data placeholder `0.0`, and always renders the Airbus `STAB`
  column with `N/U 0.0` when no CG-derived setting is available. The runway
  EPR/V-speed grid remains character-for-character aligned with the historical
  load closeout.
- Airport Notes now list only usable intersection groups. Intersections below
  rejected-takeoff distance remain excluded from the five runway rows and no
  longer print as `NOT USABLE` options in the notes.
- HI117 now treats a manually saved OUT as operational immediately instead of
  waiting for IN. A late OUT marks the current flight delayed, projects arrival
  using the published block, and cascades required 30-minute-turn or rest delay
  to following legs; entering IN replaces the arrival projection, and clearing
  the times removes the derived delay.
- Updated `tests/test_tps_column_widths.py`,
  `tests/test_intersection_performance.py`, `tests/test_turn_integration.py`,
  `server.py`, `README.md`, and the release label. Prior versions are backed up
  under `.backups/20261013T064500Z/` and `.backups/20261013T070000Z/`. No
  database, schema, stored flight, cached release, or production record was
  modified.
- Validation: ten intersection tests, seven A32F policy/table tests, the exact
  historical-grid regression, five turn-integration tests, three HI117 tests,
  template JavaScript parsing, and Python compilation passed. The supplied
  JFK-LAX XML rendered `1/12`, `ZFW CG 0.0`, `STAB N/U 0.0`, and only the
  usable `31LX` and `04LX` intersection notes. An OUT-only regression verifies
  the current flight's delay, projected IN, and saved local display.
- Deployed as `tps-layout-2026.10.12.2`, Railway deployment
  `aae00f5e-05cb-44e3-afd1-1bb7b137098f`; live health returned `status: ok`,
  the expected version, and 113 archived legs. The isolated package
  `/private/tmp/fos-railway-tps-correction-0aQoqe` passed the full staged suite
  and contained no backup directory or SQLite database at upload. Final
  documentation backups are under `.backups/20261013T071000Z/`. Existing
  cached TPS releases require regeneration. Roll back through deployment
  `4f03240e-b8dc-480a-9f12-8880c67750d1` or restore the implementation files
  under `.backups/20261013T064500Z/` and `.backups/20261013T070000Z/`.

## 2026-10-13 - Match historical A32F TPS spacing

- `write_tps_section.py` now follows the historical load-closeout character
  positions for the station/flight header, indented aircraft banner, weight
  line, thrust/V-speed heading, A32F max-thrust summary, runway grid, row rules,
  Airport Notes heading and Airport Analysis heading. The unavailable ZFW-CG
  value is intentionally omitted while its space is reserved, preserving the
  surrounding layout.
- Updated `tests/test_tps_column_widths.py` to assert the legacy 56-character
  runway rows and exact header/AT column positions, plus `README.md`. Existing
  files are backed up under `.backups/20261013T002500Z/`; follow-up grid-test
  revisions are under `.backups/20261013T003000Z/`,
  `.backups/20261013T003500Z/`, and `.backups/20261013T003700Z/`; the final
  change-log revision is under `.backups/20261013T004000Z/`. No database,
  schema, stored flight, cached release, or deployment changed.
- Validation: the fixed-grid regression passed for EPR/N1, normal and long AT
  labels, and message rows; nine intersection tests and seven A32F policy/table
  tests passed; Python compilation and scoped whitespace checks passed. The
  supplied JFK-LAX XML reproduced the historical field positions and headings,
  retained five whole-runway rows, and kept unavailable intersections only in
  Airport Notes. Deployed in release `tps-layout-2026.10.12.1`, Railway
  deployment `4f03240e-b8dc-480a-9f12-8880c67750d1`; live health returned
  `status: ok`, the expected version, and 113 archived legs. Deployment-record
  backups are under `.backups/20261013T063000Z/`. Cached releases must be
  regenerated. Roll back through deployment
  `0595ca8e-e9f0-4237-ba05-5db201e675ee` or restore the four affected files
  from `.backups/20261013T002500Z/`.

## 2026-10-13 - Keep unavailable intersections out of runway rows

- `write_tps_section.py` now permits only the most restrictive usable
  intersection to consume one of the first five TPS runway slots. An
  intersection that is too short or cannot obtain a conservative estimate is
  omitted, allowing the reserved whole-runway alternative to fill the slot.
  Airport Notes again list all grouped intersections for displayed whole
  runways and mark groups below rejected-takeoff distance `NOT USABLE`.
- Updated `tests/test_intersection_performance.py` and `README.md`. Existing
  files are backed up under `.backups/20261013T001000Z/`; the final change-log
  revision is under `.backups/20261013T001500Z/`. No new project file,
  database, schema, stored flight, or cached release was created or changed.
- Validation: nine intersection tests and seven A32F policy/table tests passed,
  along with Python compilation and scoped whitespace checks. The supplied
  JFK-LAX XML rendered five whole-runway rows (`31L`, `13R`, `04L`, `22R`,
  `31R`) with no `INTXN N/A` row; Airport Notes retained `31LX`, `31LY` and
  `31LZ`, marking the latter two `NOT USABLE`. Deployed in release
  `tps-layout-2026.10.12.1`, Railway deployment
  `4f03240e-b8dc-480a-9f12-8880c67750d1`; live health returned `status: ok`,
  the expected version, and 113 archived legs. Deployment-record backups are
  under `.backups/20261013T063000Z/`. Cached releases must be regenerated.
  Roll back through deployment `0595ca8e-e9f0-4237-ba05-5db201e675ee` or by
  restoring the four affected files from the backup.

## 2026-10-12 - Create side-by-side TPS comparisons

- Created `output/pdf/TPS_side_by_side_comparisons.pdf`, a two-page 11x17
  landscape comparison of the current JFK-LAX TPS and the historical
  accident-flight load closeout. Page 1 aligns the flight, weight,
  thrust/V-speed, runway and airport-note blocks; page 2 aligns the airport
  analysis, structural limits, wind increments and runway-length tables.
- The final PDF is new and has no prior version. Temporary rendered source
  pages and the build helper were kept under `tmp/pdfs/tps_compare/` during
  production; the helper's pre-correction version is backed up under
  `.backups/20261012T234000Z/`. The prior change log is under
  `.backups/20261012T234500Z/`. No database, application behavior, or
  production deployment changed.
- Validation: both source TPS sections were visually inspected, the final PDF
  re-rendered as two PNG pages with readable aligned panels and no overlap or
  clipping, and PDF metadata confirmed two unencrypted 11x17 landscape pages.
  Embedded source pages remain raster snapshots for faithful layout rather than
  searchable text. Roll back by removing the new output PDF.

## 2026-10-12 — Prefer A32F normal speeds with ample runway margin

- Added `a32f_speed_policy.py`, the digitized `a32f_speed_tables.json`, and
  focused tests. `write_tps_section.py` now replaces SimBrief improved speeds
  with the supplied AOM normal speeds when `MTOW - ATOW` is strictly greater
  than the smaller of 10,000 lb or 10% of MTOW. The lookup uses ATOW—not PTOW—
  and interpolates by weight within the exact pressure-altitude, selected-
  temperature, surface and configuration panel. Equality and smaller margins
  retain SimBrief, including its limited-case wind adjustment.
- Exact mappings cover the supplied A319/A320/A321 engine and sharklet variants;
  A321neo aliases map together. A318, A20N (not included in the supplied AOM),
  ambiguous identities, and any out-of-table lookup fail closed to SimBrief.
  The renderer preserves the selected configuration rather than relabeling a
  CONF 2 speed schedule as CONF 1. Both deployment launchers now include the
  policy module and table data; cached releases require regeneration.
- Backups of existing files are under `.backups/20261012T222012Z/`; later
  documentation/test revisions are under `.backups/20261012T224500Z/`,
  `.backups/20261012T225000Z/`, and `.backups/20261012T225200Z/`. The policy,
  table and focused test were new at creation and had no prior version. No
  database, schema, stored flight, or cached release was modified. Release and
  deployment-document revisions are backed up under
  `.backups/20261012T230000Z/` and `.backups/20261012T231000Z/`.
- Validation: seven policy/table tests plus eight intersection tests passed;
  all 36 digitized panels have valid column references, and every one of the
  nine mapped table families resolves a representative lookup. Python
  compilation and scoped whitespace checks passed. The supplied JFK-LAX XML
  rendered the A321 IAE sharklet rows from AOM page 14 at ATOW 179.7 and kept
  the unusable `31LZ` intersection as `INTXN N/A-RQST NEW TPS`. The documented
  raw LAX A321neo lookup (ATOW 181.5, PA 157, selected 51C, CONF 1+F)
  produces `156/161/161` by ATOW interpolation. Its reported runway MTOW of
  189.6 leaves only 8.1 thousand lb, so the integrated threshold deliberately
  retains its SimBrief `156/160/160`; a structural limit of 206.1 would select
  the AOM result.
- Deployed as `a32f-speeds-2026.10.12.1`, Railway deployment
  `0595ca8e-e9f0-4237-ba05-5db201e675ee`. Live health returned the expected
  version, `status: ok`, and 113 archived legs. The clean staged package passed
  the current Python/JavaScript checks and contained no backup directory or
  SQLite database. No production TPS was generated during verification;
  regenerate cached releases to apply the change. Roll back through deployment
  `05ec6c02-35c8-4b8b-a90c-ae2716aa1984`.
- Limitation/rollback: digitized AOM data should receive operational review,
  especially high-altitude boundary cells, before flight use. Restore the
  listed backups, remove the three new A32F files, and restore the deployment
  launcher revisions to roll back.

## 2026-10-12 — Retain unavailable TPS intersections

- `write_tps_section.py` now keeps the selected departure-runway intersection
  visible when it is shorter than rejected-takeoff distance or lacks a usable
  estimate. The row prints `INTXN N/A-RQST NEW TPS` with no inherited V-speeds,
  and the taxiway note remains visible with `NOT USABLE`. E-jet intersection
  suppression and the five-row TPS limit are unchanged. `README.md` documents
  the behavior; `tests/test_intersection_performance.py` covers retention of a
  too-short group.
- Backups: `.backups/20261012T2158436NZ/` contains prior versions of
  `write_tps_section.py`, `README.md`, `CHANGELOG.md`, and the existing focused
  intersection test. No database, schema, stored flight, or cached release was
  modified.
- Validation: ten focused interpolation/intersection tests passed before the
  mixed-configuration experiment was reverted; the final eight intersection
  tests, Python compilation and scoped whitespace checks passed. The supplied
  JFK-LAX XML rendered `31LZ` as `INTXN N/A-RQST NEW TPS`, with no V-speeds, and
  retained `K/KD - NOT USABLE` in airport notes. Structurally limited speed
  selection is unchanged because the supplied XML does not contain an
  authoritative non-improved speed set. Regenerate cached releases after any
  deployment. Roll back from the listed backups.

## 2026-10-12 — Stationary trip sidebar

- Published as `ios-ui-2026.10.12.2`, deployment `05ec6c02-35c8-4b8b-a90c-ae2716aa1984`; live health and stylesheet hash match the verified release. Final log/deployment backups: `.backups/20261012T135100Z/`.

- `static/overview.css` makes the trip sidebar sticky on screens wider than 820px. It stays beneath the header, limits its height above the bottom navigation and independently scrolls tall calendar/day lists. Smaller layouts retain normal page scrolling. `server.py` advances the stylesheet URL to `v=6`; `.release-version` is `ios-ui-2026.10.12.2`. `README.md` documents the scrolling behavior.
- Backups of affected existing files and this log/deployment record: `.backups/20261012T134334Z/`; earlier versions remain retained. No database or schema changes. New local screenshot `tmp/ui/sticky-trip-sidebar.jpg` contains isolated fixture data and has no prior version; excluded from deployment.
- Verified in the isolated browser at 1280×854: sidebar top remained 64px while trip content moved from -662px to -1089px; inner sidebar scrolling reached 296.5px. At 390×844, sidebar position is static and overflow remains visible. Local and exact staged template syntax plus scoped whitespace checks passed. Actual iPadOS touch scrolling has not been tested. Documentation backups also retained at `.backups/20261012T134624Z/`. Restore backed-up CSS/server/release/docs or redeploy the prior release to roll back.

## 2026-10-12 — Restore consistent uploads and Apple-style trip navigation

- Published successfully as `ios-ui-2026.10.12.1`, deployment `364a187c-6478-4e8f-bdbd-57565c97f003`. Exact staged suite passed, live health is healthy and served CSS matches the tested file. Final new screenshot: `tmp/ui/schedule-ipad-light-final.jpg`. Final log/deployment backups: `.backups/20261012T045413Z/`. Full verification limits and rollback points are in `DEPLOYMENT.md`.

- Inspected production: deployment `4a54badf-8a90-47f5-8ccc-f3e9e0aebea1` was a pairing upload after the previous UI deployment. It served an older stylesheet without trip calendar rules despite the newer server/release label. Logs also showed an incompatible older release module rejecting the server's `pairing_seq` argument. This explains the raw calendar controls and a confirmed release failure; the exact user's Safari error was not reproduced on their account.
- Both `upload_pairings.command` and `upload_fleet.command` now copy current CSS/browser scripts and matching recovery, release and performance modules alongside the working server, preventing Git-archive versions from replacing them. Existing fleet/PBS upload actions remain unchanged.
- `server.py` and `static/overview.css` replace tiny pill controls with an inset grouped calendar, circular date selection, month chevrons, formatted dates, day list and flight picker. Wider iPad layouts place the calendar beside flying; narrower screens adapt without horizontal overflow. Schedule categories and active/inactive choices use segmented controls. Explicit native-control color schemes follow the app's Light/Dark override. Manual edit forms use the same grouped-control styling.
- Edited-trip detail, generation, edit proposal/confirmation and release generation now use readable response parsing. Failed edit confirmations retain the form and never show a success toast; successful saves reopen the edited sequence directly. No pairing legality algorithm, schema or data migration changed.
- Files: `server.py`, `static/overview.css`, both uploaders, `README.md`, `.release-version`, `CHANGELOG.md`, `DEPLOYMENT.md`, `scripts/check_all.py`, existing uploader regression tests. New `tests/test_pairing_edit_flow.py` and `tests/pairing_edit_client.cjs` have no prior backup at creation. Local fixture screenshots are new `tmp/ui/schedule-ipad-light.jpg` and `tmp/ui/schedule-ipad-dark.jpg`; they are excluded from deployment and contain only isolated test data.
- Backups: `.backups/20261012T042452Z/` preserves initial versions; `.backups/20261012T042800Z/`, `20261012T043300Z/`, `20261012T043553Z/`, `20261012T043950Z/`, and `20261012T044200Z/` preserve intermediate versions as applicable. Older backups and unrelated local work remain retained.
- Validation: full local suite passed; focused dated/repaired pairing propose-confirm flow and failed/successful confirmation behavior passed. Browser checks at 1280×854 and 390×844 verified a seven-column calendar, no horizontal overflow, correct native control appearance and month navigation. Light/dark iPad screenshots were visually inspected. Exact staged-package checks and live deployment verification are recorded below/ in `DEPLOYMENT.md` when completed.
- Release prepared as `ios-ui-2026.10.12.1`; no production account, flight, pairing-pack or settings mutation is part of deployment. Rollback uses the previous deployment and the recorded local backups. Browser checks used a temporary isolated SQLite fixture; real iPadOS picker rendering and authenticated production edits/releases remain unverified. Design references: Apple HIG Pickers, Segmented controls and Buttons (`developer.apple.com/design/human-interface-guidelines/`).

## 2026-10-11 — Layover-aware recovery and targeted workflow fixes

- Published successfully as `trips-2026.10.11.1`, Railway deployment `8bd798e2-4def-4ed1-a5d9-6e48eba4f497`. Live health/version and JavaScript/CSS hashes match the tested release. Final documentation backups: `.backups/20261012T035012Z/`; deployment details and limitations are in `DEPLOYMENT.md`.

- `pairing_edit.py` prices the next published duty period as a layover with release-to-report rest and a fresh duty clock. `server.py` follows the unflown published legs in order, including the next duty day after a disrupted final leg. Recovery preview and replay agree; genuine same-duty sit limits, minimum rest and CCI limits remain enforced. The planned-flight card displays rest explicitly.
- Recent Flights Clear All deletes uncompleted records and hides completed flights from the recent list while preserving HI117 history. Client failures now display an error. HI117 has responsive flight-time cards, available-time/usage indicators and aligned OUT/IN fields. Network results open a keyboard-accessible flight-detail dialog with airport names, cities, local times, timezones, fleet and block information.
- Pairing Library retains sort/search within its category, resets on exit, and accepts qualified fleet paths containing `/`. Bid Layers opens its saved-bid list without pack-wide counting; exact counts remain available when a bid opens. Funnel filtering no longer repeats earlier criteria, and same-scope summaries are reused within a request. Static asset versions were advanced for reloads.
- Changed: `server.py`, `pairing_edit.py`, `static/network.js`, `static/overview.css`, `README.md`, `.release-version`, this log, `DEPLOYMENT.md`, and existing tests `test_recovery_routes.py`, `test_hi117.py`, `test_fleet_catalog.py`, `pairing_search.cjs`. New `tests/test_workflow_fixes.py` has no prior version at creation. The fleet test now checks health against the running release label instead of an obsolete fixed version.
- Backups: `.backups/20261012T032934Z/` contains pre-change local versions; `.backups/20261012T033100Z/`, `20261012T033430Z/`, `20261012T034030Z/`, `20261012T034500Z/`, `20261012T034800Z/`, `20261012T034300Z/`, `20261012T034550Z/`, and `20261012T034703Z/` retain intermediate versions as applicable. Older backups and unrelated changes remain preserved. No schema or data migration is required.
- Validation: focused recovery, history isolation, slash-qualified pack routing, lazy bid navigation, funnel work-count and sort-state tests passed. Full project and exact staged-package Python/JavaScript suites passed with `PYTHONPATH=.`. Mobile browser checks verified calendar navigation, Network detail, HI117 layout, fast bid-list navigation, slash-qualified fleet selection and sort retained after sequence detail. Live authenticated recovery and SimBrief generation have not been exercised.
- Deployment prepared as `trips-2026.10.11.1`, based on the previously verified B764 runtime bundle, retaining the latest production timetable and fleet. Local databases, backups, PBS packs, company documents and editor settings were excluded; the isolated test database created during checks was moved out of the upload directory. Rollback uses prior Railway deployment `71215667-07f0-4357-bdd3-e40bee4fdc87` and the listed local backups. Deployment status and live checks are recorded in `DEPLOYMENT.md` after publication. Clearing uncompleted flights is irreversible through the app; completed history remains stored.

## 2026-10-11 — Trip calendar, active/inactive navigation and disruption review

- `server.py` adds a saved start-date picker and account-scoped date endpoint using existing sequence JSON, a real month calendar with duty/rest days, day shortcuts and a flight selector. Schedule opens the active sequence; All Trips separates checked-in active trips from inactive trips. Newly generated flights and existing undated records receive selected departure dates; matching SimBrief imports must match the selected date. Dated records block changing a trip's start date. Sequence detail recalculates calendar dates after pairing edits.
- Pencil actions now offer disruption reporting or deliberate manual editing. Disruptions have an event review before previewing recovery choices; reassignment acceptance remains explicit. Prepare All Flights now explains that it creates/reuses records rather than generating plans or PDFs.
- Affected files: `server.py`, `static/overview.css`, `README.md`, this log, and new `tests/test_trip_calendar.py` (no prior version at creation). Backups of existing local working versions: `.backups/20261012T031549Z/`; intermediate server/docs/log and calendar test: `.backups/20261012T032300Z/`; later server/log: `.backups/20261012T032500Z/`. Prior backups remain retained and ignored by Git. Unrelated changes preserved.
- Validation: calendar regression passes for input validation, account isolation, month boundaries, rest gaps, generated departure dates and date-change protection. Template JavaScript and whitespace checks pass. Full checks with `PYTHONPATH=.` pass except `test_fleet_catalog.py`, whose hard-coded `fleet-2026.09.29.1` release-label expectation differs from the existing local release. The plain runner also encountered existing import-path failures; rerunning with the project import path resolved those.
- Limitations: browser visual/interaction QA and live SimBrief behavior were not verified; arrival dates remain supplied by SimBrief. No deployment or database migration was performed. Rollback: restore affected existing files from the first backup and remove the new calendar test; chosen dates remain in sequence JSON and are ignored by the previous UI.

## 2026-10-11 — Prevent pairing uploads from deploying an incomplete app

- `upload_pairings.command` now includes the Fleet runtime module, roster, artwork, and release label in its clean Railway bundle. It imports the staged server before publishing, so a missing runtime dependency stops locally instead of replacing the healthy deployment with an app that cannot start; temporary staging files are also removed on exit.
- `tests/test_pairing_upload.py` covers the required Fleet bundle inputs, startup preflight, and staging cleanup. This test file is new, so no prior backup applies. No database schema or data migration is involved.
- Backups: the original launcher and change log are under `.backups/20261011T104506613700000Z/`; the first fix revision and new test are under `.backups/20261011T104551584369000Z/`; later pre-validation revisions are under `.backups/20261011T104606188681000Z/` and `.backups/20261011T104630276365000Z/`. Older versions remain retained. Unrelated working changes were preserved.
- Validation: the focused regression passed, shell syntax passed, the exact staged bundle imported `server` successfully with development-only preflight settings, and scoped whitespace checks passed. This change did not deploy or upload pairing packs. Restore the backed-up launcher and change log and remove the new test to roll back.

## 2026-10-10 — Correct B764 SimBrief engine mismatch and hide intersection estimate banner

- `SPEEDOTHER.py` recognizes `CF6-80C2B7F` as an N1-rated engine and, only for `B764`/`B764F`, corrects it to the installed `CF6-80C2B8F` before selecting the existing B764 grid. A warning records the source mismatch; other B7F aircraft remain unsupported rather than borrowing B8F data.
- The B764 now uses pressure-altitude interpolation and, temporarily, the published B763 CF6 assumed-temperature procedure for reduced thrust. The ordinary B764 TO grid remains separate. This is supported by identical shared ordinary-grid cells and the reported FMS cross-check at OAT 17C / AT 48C: 107.1 N1 without AT and 101.9 N1 with AT.
- `write_tps_section.py` no longer prints the `INTXN V1/THR ESTIMATED FROM COMPARABLE RWYS` banner. Intersection calculations, row markers and airport/taxiway notes are otherwise unchanged.
- `tests/test_thrust_fallback.py` covers the exact reported case: OAT 17C, upstream `D-TO`, assumed temperature 48C, and checks 107.1 N1 without AT plus 101.9 N1 with AT. No new project files or database changes.
- Backups: pre-change source, test and change log under `.backups/20261011T004521430161000Z/`; intermediate source/change log under `.backups/20261011T004624723966000Z/`; pre-banner-removal renderer, test, deployment record, release label and change log under `.backups/20261011T004913132053000Z/`; pre-pressure-altitude/ATM correction files under `.backups/20261011T005400131648000Z/`. Older versions retained; unrelated working changes preserved.
- Validation: 19 focused thrust/intersection tests, source compilation, scoped whitespace checks, supplied-OFP generation and the clean deployment-package full Python/JavaScript suite passed. The supplied OFP, forced to the exact `D-TO / 48C` case, rendered pressure altitude -519 ft, `*MAX* N1` 107.1 and runway N1 101.9/48C with no intersection estimate banner.
- Deployed version `b764-n1-2026.10.10.1` as Railway deployment `c44024ba-ae06-468b-b534-56b432d85313`; status is `SUCCESS`, and live `/health` returned status ok, the expected version and 93 archived legs. No database migration, environment change, pairing upload or cached-release regeneration was performed. Final documentation backup: `.backups/20261011T005627453799000Z/`.
- Limitation/rollback: this is a temporary source-profile correction; the preferred upstream resolution is to change the SimBrief B764 profile from B7F to B8F and obtain a B764/B8F-specific assumed-temperature source. Restore the files from the listed backups and redeploy to roll back; the prior Railway deployment was `83fb0ed3-ce1a-4ba5-afa6-eba454a1f50b`.

## 2026-10-10 — Deploy restored intersection matching

- Deployed `intersections-2026.10.10.1` to the existing MobileCCI production service. Railway deployment `83fb0ed3-ce1a-4ba5-afa6-eba454a1f50b` completed; live health returned status ok, the expected version and 92 archived legs.
- The clean upload overlaid only the estimator, focused test, README, changelog and release label on the prior successful ATM deployment package. No database, backup directory, production variable or unrelated working file was uploaded or changed.
- Validation: the staged full Python/JavaScript check suite passed. The supplied SFO XML with 28R selected in memory produced `28RX` from comparable 28L data and retained its taxiway note. Live verification covered health/version only; regenerate cached releases to see the intersection row.
- Deployment-record backup: `.backups/20261010T234945Z/`; release-label/pre-deploy record backup: `.backups/20261010T234724Z/`. Roll back through Railway deployment `934f7518-0bdc-4088-9499-16c1c322e39e` and restore the local files from the recorded backups.

## 2026-10-10 — Restore intersection rows with ranked runway matching

- `intersection_performance.py` replaces exact heading/VR/V2/slope/surface matching with ranked comparisons. Donors still require matching flap, bleed and thrust rating, a wind component within 3 kt, a combined VR/V2 difference no greater than 12 kt, a runway no longer than the intersection, and conservative V1/assumed-temperature direction. Parallel or same-direction runways rank first; another direction can supply the estimate when no suitable parallel exists.
- `tests/test_intersection_performance.py` adds realistic wind/speed differences, crosswind fallback and parallel preference. `README.md` documents the new matching rules.
- Backups: pre-change estimator, test and documentation under `.backups/20261010T2345576NZ/`; older versions retained. No database or schema changes. Unrelated working changes preserved.
- Validation: seven focused unit tests, Python compilation and whitespace checks passed. Using the supplied SFO XML with 28R selected in memory produced runway row `28RX`, sourced from comparable 28L data, and retained its intersection taxiway note. Full suite, PDF rendering and deployment were not run.
- Limitations: estimates remain simulator-only and require a real shorter donor from the same flight analysis; no extrapolation occurs. Cached releases require regeneration after deployment. Restore the estimator/test/docs from the backup directory to roll back.

## 2026-10-09 — Deploy 757/767 TO plus ATM policy

- Published `SPEEDOTHER.py`, `thrust_fallback.py` and `write_tps_section.py` over the prior successful runway release bundle, with documentation and focused tests. Version `atm-2026.10.09.1`. Deployment `934f7518-0bdc-4088-9499-16c1c322e39e` reported `SUCCESS`; live health returned status ok, expected version and 89 archived legs.
- Eleven focused policy/767 tests passed in the staged bundle. Backup/database exclusions verified before final upload; an initial upload attempt was interrupted when the copied staging test database was detected, then the database was removed from the staging copy. No production database or environment changes.
- Prior `.release-version`, `CHANGELOG.md` and `DEPLOYMENT.md` saved under `.backups/20261009T080131234765Z/`; older backups retained. No new project files. Unrelated local changes excluded.
- Live verification covers health/version and deployment status, not authenticated TPS generation. Regenerate cached releases. Source speeds/limits are not recomputed; simulator 767 N1 agreement remains unresolved. Rollback via prior Railway deployment `c99d56fd-63e4-4527-8524-67a5b5ed2be2`, and restore local release/docs from the backup if needed.

## 2026-10-09 — Use full TO with ATM on all 757/767 TPS rows

- Per operator instruction, `thrust_fallback.py` removes upstream fixed TO1/TO2 ratings for 757/767 (including freighter aliases) before lookup, retaining each selected assumed temperature, bleed, anti-ice and altitude input. Missing full-TO ATM data returns unavailable without reverting to actual OAT. `write_tps_section.py` always labels the 757/767 header TO. Existing OAT fallback for other aircraft remains unchanged.
- `README.md` documents the policy and limits. `tests/test_thrust_fallback.py` now checks PW2037 OAT 22C / AT 49C, TO1/TO2 normalization across aircraft aliases, condition preservation and missing-data behavior.
- Backups: pre-change renderer, helper, test, README and change log under `.backups/20261009T075935985967Z/`; older backups retained. No new files or database changes. Unrelated working changes preserved.
- Validation: five policy tests and six 767 assumed-temperature tests passed; TPS column-width regression, Python compilation and whitespace checks passed. No live generation or deployment performed.
- Limits: supplied V-speeds and weight limits are inherited from the upstream derated analysis, not recomputed for full TO plus ATM; no revised runway-performance analysis is claimed. Existing cached paperwork requires regeneration after deployment. Restore the listed files from the backup directory to roll back.

## 2026-10-08 — Deploy runway and EPR corrections

- Deployed final version `runway-2026.10.08.3` to existing MobileCCI production; Railway deployment `c99d56fd-63e4-4527-8524-67a5b5ed2be2` completed. Live health returned status ok, expected version and 88 archived legs. `DEPLOYMENT.md` records scope, intermediate uploads, checks and rollback. `.release-version` changed; pre-deploy backup is `.backups/20261009T041541628989Z/`, with subsequent prior labels retained.
- Documentation backed up under `.backups/20261009T042215825267Z/`. No database migration/environment changes. Unrelated local data/backups and today's separate SPEEDOTHER correction excluded from the upload.
- Validation: deployment-package full checks passed; final display correction passed supplied XML TPS and layout checks. Working-tree full checks had a stale unrelated fleet version assertion. Live authenticated generation/PDF rendering not tested; regenerate cached releases. Rollback: Railway deployment `12ce3b90-aad8-4bcc-9d7c-fd064d3bcc13`.

## 2026-10-08 — Retain existing TO header for EPR fallback

- Per user correction, `write_tps_section.py` removes MAX-TO labeling and the extra fallback note; the existing TO header remains. Full-TO fallback rows show actual OAT rather than the unused assumed temperature. `README.md` reflects this; `.release-version` is `runway-2026.10.08.3`.
- Backups: `.backups/20261009T042004511910Z/` contains prior renderer, documentation and release label; earlier snapshots retained. No database changes.
- Validation: supplied B752 XML TPS check passed (existing header, 1.41 EPR / 16C on fallback rows, no MAX-TO label); focused thrust and TPS layout checks passed. Deployment-package full checks passed before this display-only correction. Limits: speeds and weights remain inherited; full-TO fallback does not recalculate performance. Roll back from this backup and redeploy the previous version.

## 2026-10-08 — Allow full-TO EPR fallback for missing derate data

- User-authorized fail-up: new `thrust_fallback.py` tries the requested lookup, then supported full TO at actual OAT when a derated EPR lookup is missing. `write_tps_section.py` labels fallback rows MAX-TO and prints a full-TO note. N1 and supported lookups remain unchanged. `README.md` documents limits; new `tests/test_thrust_fallback.py` covers PW2037, supported values, missing data and preservation of condition inputs. New files have no prior version.
- Backups: renderer/README/changelog under `.backups/20261009T041749366360Z/`; intermediate renderer/test under `.backups/20261009T041823361643Z/`; release label and final pre-entry documentation under `.backups/20261009T041842582650Z/`. No database changes.
- Validation: four focused tests passed. Supplied B752/PW2037 XML produces 1.41 EPR / MAX-TO on 01R, 28L and 28R instead of XXX; existing 01L assumed-temperature result retained. Deployment package full check suite and live verification pending.
- Limits: speeds/weight limits inherited from original analysis, not recomputed for full TO; no new thrust table or numerical derate estimate. Roll back renderer/docs from the first backup and remove the new module/test; previous Railway deployment remains available.

## 2026-10-08 — Respect NOTAM effective and expiry timestamps in TPS closures

- Added `notam_validity.py`; `write_tps_section.py` now filters future/expired NOTAMs at scheduled departure before closure and daily-schedule parsing. `README.md` documents interval boundaries and fallback behavior. Created `tests/test_notam_validity.py`; new files have no prior backup.
- Backups: `.backups/20261009T041348411252Z/` contains prior renderer, README and changelog; older snapshots retained. No database changes.
- Validation: three validity test cases passed (interval boundaries, Unix timestamp, missing/malformed inputs). Supplied SFO XML generated TPS with 01L/01R/28L/28R without an ATIS override: A5073/26 starts 0700Z, after scheduled 0440Z departure. ATIS/intersection regression tests, syntax and whitespace checks passed.
- Correction: the earlier 28L exclusion was a timestamp-filtering bug, not verified airport closure at departure. Limitations: scheduled rather than actual departure; missing dates retain existing behavior, estimated expiry is not handled specially; full suite/PDF rendering not run, local only. Restore backed-up files and remove new module/test to roll back.

## 2026-10-08 — Recognize SFO arrival and abbreviated departure ATIS callouts

- New `atis_runways.py` parses explicit arrival/approach and departure callouts, including DEPG, and normalizes runway identifiers. `write_tps_section.py` uses both sets for existing ATIS closure overrides while keeping departure scoring separate; specific parallel callouts no longer confirm neighbouring parallels. `README.md` documents behavior. New `tests/test_atis_runways.py` has no prior backup.
- Backups: `.backups/20261009T041236068947Z/` contains pre-change renderer, README and changelog; earlier snapshots retained. No database changes. New module has no prior version.
- Validation: four ATIS tests passed, covering supplied SFO text, normalization, parallel isolation, taxiway exclusion and existing departure wording. TPS generation from supplied XML plus supplied ATIS confirms 28L closure override and inclusion of 01L/01R/28L/28R. Four intersection tests, existing column-width check, syntax and whitespace checks passed.
- Limitations: local only, not deployed; PDF rendering/full suite not run. Existing NOTAM date filtering and live ATIS freshness checks were not changed. Earlier result without ATIS reflected a parsed NOTAM, not verified airport status. Restore the three backed-up files and remove the new module/test to roll back.

## 2026-10-08 — Omit unavailable intersections and prioritize SFO departure runways

- `write_tps_section.py` omits intersections without estimates from TPS rows and taxiway availability notes, retains a spare whole-runway candidate, and applies the five-ID limit after eligibility. Four whole-runway choices precede an optional intersection. KSFO prioritizes 01L/01R/28L/28R (planned runway first), respecting closure filtering. `README.md` updates the workflow.
- Backups: `.backups/20261009T041056974854Z/` contains pre-change `write_tps_section.py`, `README.md`, `CHANGELOG.md`; prior snapshots retained. No database changes or new project files.
- Validation: generated TPS text from the supplied SFO XML; confirmed 28L omitted by existing NOTAM handling, and 01L/01R/28R prioritized. With NOTAM nodes removed in memory only, verified 01L/01R/28L/28R lead selection. Injected an unavailable intersection and verified omission, note suppression and five-row refill. Four estimator unit tests, existing TPS column-width regression, syntax and whitespace checks passed.
- Limitations: local only, not deployed; PDF rendering and the full suite were not run. NOTAM parser behavior was preserved, not independently validated against current airport status. Restore the three backed-up files and regenerate releases to roll back.

## 2026-10-08 — Estimate intersection V1 and thrust from existing runway analyses

- Added `intersection_performance.py` with bounded interpolation of V1 and assumed temperature from comparable shorter same-flight runway analyses. `write_tps_section.py` preserves donors before display selection, applies estimates after calm rebasing, retains full runway length, and labels estimates/unavailable data. Existing thrust routines calculate N1/EPR; no new performance tables or database changes.
- `README.md` documents matching, regeneration and limitations. Created `tests/test_intersection_performance.py`; new files have no prior backup. Existing-file backups: `.backups/20261009T035245608841Z/` (`write_tps_section.py`, `README.md`, `CHANGELOG.md`); older versions retained locally. Unrelated working changes preserved.
- Validation: four focused unittest cases passed (interpolation, bounds/missing data, incompatible/synthetic donors, nearest donor); existing TPS column-width regression and Python compilation passed. Full suite, live release generation and PDF rendering were not run.
- Limitations: simulator estimates only; matching VR/V2/configuration/wind proxies cannot isolate obstacle or slope effects when metadata is absent. No extrapolation, weight-limit recalculation, minimum-V1 calculation or fixed-derate transition. VR/V2 remain unchanged. Local only, not deployed. Roll back by restoring the three backed-up files and removing the two new files; regenerate cached releases.

## 2026-10-08 — Correct 767 CF6 assumed-temperature N1 procedure

- `SPEEDOTHER.py` adds the full-TO actual-OAT/assumed-temperature N1 table and altitude, bleed, minimum-temperature and minimum-N1 checks from cargo FCOM PI.10.13-.14 (PDF pages 17-18). The previous path incorrectly read ordinary takeoff tables at assumed temperature. B763 freighter aliases use the corrected procedure; ordinary TO/TO1/TO2 without assumed temperature and other aircraft remain unchanged. Unsupported TO1/TO2 plus assumed temperature now return no value (`XXX` on TPS), rather than a number from an unsuitable table.
- `README.md` documents coverage, unavailable cases, checks and release regeneration. New `tests/test_767_assumed_temperature.py` covers source examples, both temperature inputs, interpolation, altitude/bleeds, limits, missing derated procedure, aliases and 757 behavior; no prior backup applies to its creation.
- Backups: pre-change `SPEEDOTHER.py`, `README.md`, `CHANGELOG.md` under `.backups/20261009T034850168083Z/`; intermediate source/test snapshots under `.backups/20261009T034920962807Z/`. Older backups retained. No database changes; unrelated working changes preserved.
- Validation: visually inspected both complete FCOM pages; all 145 N1-limit, 55 altitude-adjustment and 121 minimum-N1 cells match extracted source. Six focused unittest cases and existing TPS column-width regression passed; source compilation and whitespace checks passed. Full suite and end-to-end release generation were not run.
- Limitations: local only, not deployed. At OAT 27C / AT 47C / PA 0 / packs on, the published procedure gives 103.9 N1; the reported simulator TO value 102.4 is not reproduced. No TO1/TO2 assumed-temperature table was found in the supplied manual, and no 757 calibration change is claimed. Restore existing files from the pre-change directory and remove the new test to roll back.

## 2026-10-03 — Correct FOS default to Courier New

- `MASTERLOG_FOS.py`: the default FOS body and oceanic table now explicitly select Courier New, rather than built-in Courier.
- Backups: pre-change files are under `.backups/20261004T050959Z/`; no database changes.
- Validation: local syntax and PDF font-resource checks pending deployment.

## 2026-10-03 — Deploy thinner FOS Courier

- Prepared the previous successful 767 TO-2 production bundle with only `MASTERLOG_FOS.py`, `README.md`, `CHANGELOG.md` and `.release-version` overlaid. Version: `fos-courier-2026.10.03.1`. Deployment verification pending.
- Backups: prior release label, changelog and deployment record under `.backups/20261004T045727080320Z/`; older versions retained. No database migration or production-variable changes. Rollback point: `beb7805d-5a27-4b23-8aeb-ad49ecddb54b`.
- Validation: local FOS sample PDF font-resource/text checks and syntax parsing passed. Cached releases require regeneration; authenticated production release generation not tested.

## 2026-10-03 — Use thinner Courier in FOS releases

- `MASTERLOG_FOS.py`: default FOS release body and weather/NOTAM text now use regular built-in Courier instead of machine-dependent Courier Prime/Liberation Mono; oceanic table body uses the same face. Existing sizes, spacing and bold table headings retained. `README.md` documents regeneration.
- Backups: pre-change versions of these files and `CHANGELOG.md` are under `.backups/20261004T045614375881Z/`; older backups retained. No new project files or database changes; unrelated working changes preserved.
- Validation: generated a one-page FOS proof PDF; PDF resource inspection confirmed regular Courier without substituted Courier Prime/Liberation/custom fonts, and text extraction preserved the sample content. Python syntax parsing passed. Pre-validation changelog saved at `.backups/20261004T045620022500Z/CHANGELOG.md`. Full release generation and visual rendering were not tested.
- Limitations/rollback: local change only; cached releases require regeneration. Restore the three files from the listed backup to roll back.

## 2026-10-03 — Deploy 767 TO-2 N1 update

- Published the verified `SPEEDOTHER.py` update to existing Railway `mobilefos` production; `.release-version` is `767-to2-2026.10.03.1`. `DEPLOYMENT.md` records deployment `beb7805d-5a27-4b23-8aeb-ad49ecddb54b`, upload scope and rollback.
- Backups: prior `.release-version`, `CHANGELOG.md` and `DEPLOYMENT.md` under `.backups/20261004T044443756343Z/`; older backups retained. No new project files, database migration or variable change.
- Validation: staged TO-1/TO-2 lookups passed; Railway reported `SUCCESS`; live health succeeded with status ok, expected release version and 83 archived legs. Detailed source-table validation is recorded below.
- Limitation: no authenticated production release generation tested. Regenerate cached releases to use TO-2. Roll back via Railway deployment `562c227e-3c27-48a2-87dc-c5963d0d8890`; restore local release/docs from the listed backup if needed. Unrelated working changes preserved.

## 2026-10-03 — Add 767 GE TO-2 takeoff N1 data

- `SPEEDOTHER.py` adds all 96 TO-2 N1 cells for B763 / CF6-80C2B6F from the supplied 767-300W cargo FCOM, PI.10.21 (PDF page 25). Verified all 96 existing TO-1 cells against PI.10.17 (PDF page 21); corrected the TO-1 and full-thrust source references to PI.10.17 and PI.10.12. Existing rating selection and packs-off corrections apply to TO-2.
- Backups: current pre-change `SPEEDOTHER.py` and `CHANGELOG.md` saved under `.backups/20261004T044312005294Z/`; older backups retained. No new project files or database changes. Unrelated working changes preserved.
- Validation: all 192 TO-1/TO-2 table-point function results match extracted FCOM values; visually inspected both source pages. Interpolation, packs-off corrections at 0/4000/8000 ft, TO2/TO-2/D-TO2 normalization, and unsupported engine/rating blank results passed. `python3 tests/test_tps_column_widths.py` passed. Pytest unavailable in system and bundled Python; the existing regression script was run directly.
- Limitations: local change only; no deployment or end-to-end generated release validation. Coverage applies only to this engine/type; speed and trim tables were not changed. Restore the two files from the backup directory to roll back.

## 2026-10-03 — Deploy automatic loadplans

- Published tested loadplan/application files to existing Railway `mobilefos` production; `.release-version` is now `loadplan-2026.10.03.1`. `DEPLOYMENT.md` records deployment `562c227e-3c27-48a2-87dc-c5963d0d8890`, clean upload scope and rollback. Local `upload_fleet.command` and `upload_pairings.command` now include `loadplan.py` and `loadplan_engine.py` when copying application source, preventing future uploads from omitting these imports.
- Backups: pre-deployment `.release-version`, `CHANGELOG.md` and `DEPLOYMENT.md` are under `.backups/20261004T043139931924Z/`; prior uploader versions under `.backups/20261004T043231973194Z/`. No new files in this deployment step and no database migration. Unrelated working changes were preserved.
- Validation: full regressions had passed; release-version test, 630-aircraft/25-PNG fleet validation and uploader shell syntax passed. Uploaded loadplan/server/release files matched tested local contents. Railway reported `SUCCESS`; live `/health` returned HTTP 200, status ok, new version and 83 archived legs. No live authenticated loadplan/SimBrief workflow was tested.
- Rollback via previous verified Railway deployment `1a0c2607-c1a3-4c5e-830d-9a1e79ac0fe2`; restore local release label and launcher files from the listed backups as needed. Existing cached releases need regeneration to add a loadplan.

## 2026-10-03 — Generate supported aircraft loadplans with CCI releases

- Added `loadplan.py` from the supplied 767LOADPLAN script, preserving its calculations and PDF drawing routines/text while omitting the desktop UI. Added `loadplan_engine.py` for timed SimBrief fetching, flight identity validation, pounds conversion for kilogram inputs, and in-memory PDF generation.
- `server.py` automatically generates the six-page document with releases/refreshed releases for B763/B752/MD11 and mapped equipment codes, stores it in the existing leg-specific release payload, and exposes All Commands, bookmarks, PDF tabs and the original export filename. `release_engine.py` accepts the same XML snapshot and serializes its mutable generator hooks, restoring the fetch hook even on failure. `README.md` records workflow and limitations; `.gitignore` now excludes local backups. Added `tests/test_loadplan.py`.
- Backups of existing files: `.backups/20261004T042814441565Z/` (`server.py`, `release_engine.py`, `README.md`, `CHANGELOG.md`, `.gitignore`). New modules/tests had no prior version; development revisions of the test and adapter are under `.backups/20261004T042948580327Z/` and `.backups/20261004T043004705392Z/`. The pre-validation-update changelog is backed up at `.backups/20261004T043055185195Z/CHANGELOG.md`. No database schema/data migration; tests use new temporary databases. Unrelated working changes preserved.
- Validation: Python compilation, five focused offline loadplan checks (three aircraft/six-page PDFs, kg conversion, wrong-flight refusal, automatic generation/cache/refresh and PDF row, fetch-hook restoration), existing release-leak regression and template JavaScript checks passed. The final complete regression run passed all checks. Source AST comparison confirmed all 29 retained functions exactly match the supplied script; whitespace checks passed. No live SimBrief/production generation or deployment verified.
- Rollback: restore the existing files from the listed initial backup and remove the new modules/test. Existing cached releases need regeneration to obtain a loadplan. Calculations/layout retain the supplied model's limitations and fixed configurations; cached old releases are unchanged until regenerated.

## 2026-09-29 — Apply Arial to the Fleet interface

- `server.py` now applies the existing `--font-non-apple: Arial, sans-serif` token to the Fleet directory, aircraft detail sheet, and image viewer. Other MobileCCI surfaces retain the native Apple/system stack. `README.md` records that scope, `tests/test_fleet_catalog.py` guards the applied selector, and `.release-version` advances to `fleet-2026.09.29.1`.
- Backups: pre-change implementation, test, documentation, changelog, and release label are under `.backups/20260929T154721785768Z/`; the pre-record `DEPLOYMENT.md` is under `.backups/20260929T155648607685Z/`. No database schema or data migration is involved.
- Validation: focused Fleet and uploader checks, Python compilation, template JavaScript parsing, and whitespace checks passed. The uploader validated 630 aircraft (531 NAC, 99 EMY) and 25 PNGs without warnings. Railway deployment `1a0c2607-c1a3-4c5e-830d-9a1e79ac0fe2` reported `SUCCESS`; live `/health` returned `status: ok`, version `fleet-2026.09.29.1`, and 75 archived legs. After a full production page refresh, browser-computed styles confirmed `Arial, sans-serif` on the Fleet directory and aircraft sheet.
- No production records, account settings, environment variables, pairing packs, or database structures were changed. Roll back the listed files from `.backups/20260929T154721785768Z/`, restore `DEPLOYMENT.md` from `.backups/20260929T155648607685Z/`, and redeploy. The previous production image digest was `sha256:19575070d25bd37af4c4b948dc34ad888656cb290be361d2afa4e846ff6fdcd3`.

## 2026-09-28 — Alias 321T artwork and establish non-Apple typography token

- `fleet_catalog.py` maps DECS EQ CODE `321T` to the supplied `321R.png` artwork, so all NAC/EMY fleet codes now resolve to an image and the fleet uploader no longer emits the previous missing-art warning.
- `server.py` adds the reusable `--font-non-apple: Arial, sans-serif` token and `.non-apple-ui` utility for future screens explicitly requested as non-Apple UI. The existing Apple-styled Fleet sheet remains on its native system stack. The supplied American Airlines reference was inspected; its table/body copy resolves to Arial, while its display face is proprietary and was not copied or hotlinked.
- `tests/test_fleet_catalog.py` and `tests/test_fleet_upload.py` cover the 321T alias, clean 630-aircraft validation, and the typography token. `.release-version` advances to `fleet-2026.09.28.4`.
- Backups: pre-change source, tests, uploader, documentation, changelog, and release label are under `.backups/20260929T021957647168Z/`; the pre-record `DEPLOYMENT.md` is under `.backups/20260929T022204882462Z/`. No database schema or data migration is involved.
- Validation: fleet validation passed with 630 aircraft and 25 PNGs and no warnings; focused fleet/uploader checks, Python compilation, template JavaScript parser, complete Python regression suite, standalone JavaScript checks, and browser-script checks passed. Railway deployment `87539fae-d1de-49aa-8569-5840f17d92f7` reported `Deploy complete`; the uploader's live `/health` wait completed successfully for version `fleet-2026.09.28.4` with 73 archived legs. Browser refresh verification was unavailable afterward because the session hit its automatic approval usage limit; no workaround was attempted.
- Roll back source files from `.backups/20260929T021957647168Z/` and redeploy. The previous production image digest was `sha256:407819e9ed669819b2f5a2355b4abd47acc9eec6731d9b0a8e56a08772493eb3`.

## 2026-09-28 — Strengthen Fleet attributes with a blue two-column layout

- `server.py` restyles the aircraft detail sheet to match the supplied visual direction: the aircraft identity, section heading, labels, and values use a stronger blue hierarchy and heavier weights; Additional Aircraft Attributes is a compact two-column grid on desktop and mobile. The grid now leads with Total Ship Cycles, Total Ship Time, Registration, SELCAL Code, Fleet, Sub Fleet, and Sceptre Fleet, while retaining DECS EQ CODE and the existing technical roster fields. Missing operational values display as an explicit dash rather than invented data.
- `fleet_catalog.py` recognizes named optional columns for those operational attributes in future fleet CSV exports. Existing roster fields remain at their stable positions. A321XLR fleet naming is derived from the supplied XLR variant/notes, Sub Fleet defaults to the DECS equipment code, and an active flight's live SimBrief SELCAL is passed into the detail sheet. `README.md` documents the behavior and `.release-version` advances to `fleet-2026.09.28.3`.
- `tests/test_fleet_catalog.py` covers the supplied example values (`14`, `59:45`, `KQBL`, `A321XLR`, `321X`, and Sceptre Fleet), XLR derivation, live SELCAL enrichment, the blue field labels, and the two-column CSS. Backups: pre-change implementation, documentation, release label, and tests are under `.backups/20260929T021015868363Z/`; the pre-record `DEPLOYMENT.md` is under `.backups/20260929T021355037099Z/`. No database schema or data migration is involved.
- Validation: the focused fleet/uploader checks, Python compilation, template JavaScript parser, complete Python regression suite, standalone JavaScript checks, and browser-script checks passed. The fleet uploader validated 630 aircraft and 25 PNGs, then Railway deployment `1fbcd2a5-f190-4ee4-ace9-3e601fb8b04a` reported `SUCCESS`; live `/health` returned HTTP 200, `status: ok`, version `fleet-2026.09.28.3`, and 73 archived legs. Authenticated production visual QA on A321XLR tail N800NY confirmed the bold blue two-column grid, correct Fleet/Sub Fleet values, and honest dashes for unavailable metrics.
- Limitation: the current CSV does not provide Total Ship Cycles, Total Ship Time, SELCAL Code, or Sceptre Fleet. Those cells remain dashes until a future fleet export supplies the named columns; active-flight SimBrief SELCAL is the only current live enrichment. Roll back from `.backups/20260929T021015868363Z/` and redeploy. The previous production image digest was `sha256:3fac686091a750fed4999c0eac8d0a92f9ae9ff60cc9e5ae009857c1217e4a70`.

## 2026-09-28 — Add Fleet drill-down, detail sheets, image viewer, and uploader

- `server.py` makes fleet artwork fully transparent, opens artwork in a full-screen viewer, drills a DECS equipment-code group into its individual aircraft, and presents tail details in a large on-screen sheet instead of navigating away. “Additional Aircraft Attributes” is now an Apple-style label/value table and the former Fleet Code label is “DECS EQ CODE.”
- `fleet_catalog.py` adds exact operator/equipment-code aircraft listing. New `upload_fleet.py` and `upload_fleet.command` validate the NAC/EMY CSV and PNG bundle, assemble a clean release, publish it to the current Railway `mobilefos` service, and wait for live health. `README.md` documents the interaction and upload workflow; `.release-version` advances to `fleet-2026.09.28.2`.
- `tests/test_fleet_catalog.py` covers exact fleet drill-down and the modal/lightbox presentation hooks. New `tests/test_fleet_upload.py` covers roster counts, the missing-image warning, current Railway targets, clean-bundle behavior, and the uploader's current-directory Railway invocation.
- Backups: the pre-change `server.py`, `fleet_catalog.py`, `tests/test_fleet_catalog.py`, `README.md`, `CHANGELOG.md`, and `.release-version` are under `.backups/20260928T211035591675Z/`; the pre-record `DEPLOYMENT.md` is under `.backups/20260929T015850745914Z/`. The uploader and its test are new, so no prior version applies. No database schema or data migration is involved.
- Validation: fleet validation found 630 aircraft (531 NAC, 99 EMY) and 25 valid PNGs; focused fleet/uploader checks, shell syntax, Python compilation, the complete Python regression suite, template JavaScript parser, standalone JavaScript checks, and browser-script checks passed. Railway deployment `ec65890d-8169-4902-91f6-bbc7093a676d` reported `SUCCESS`; live `/health` returned HTTP 200, `status: ok`, version `fleet-2026.09.28.2`, and 73 archived legs. Authenticated production visual QA verified transparent directory artwork, a 19-aircraft 319S drill-down, the non-navigating tail sheet, the DECS EQ CODE table row, and enlarged artwork.
- Limitation: no exact or aliased PNG was supplied for DECS EQ CODE `321T`, so those ten aircraft intentionally show their roster information without artwork and the uploader emits a warning. No production records, pairing packs, account settings, environment variables, or database structures were changed. Roll back source files from `.backups/20260928T211035591675Z/`, remove the two new uploader files and new uploader test, and redeploy; the previous production image digest was `sha256:5942eaeea6453d09307c1dacc0ab49d8d6356426982cba7dc4c88512454b998a`.

## 2026-09-28 — Correct production Fleet card and image sizing

- `server.py` adds the missing Fleet presentation rules: supplied aircraft artwork is constrained to compact thumbnails in the directory and a bounded hero on the detail page; row copy, chevrons, segmented operator control, search field, horizontal aircraft table, notes, and mobile breakpoints now render consistently instead of allowing intrinsic image dimensions to cover the page.
- `.release-version` advances to `fleet-2026.09.28.1`. `tests/test_fleet_catalog.py` verifies the release label and the two critical image-size rules so the production-only blank/oversized presentation cannot silently return.
- Backups: pre-change `server.py`, `.release-version`, `tests/test_fleet_catalog.py`, and `CHANGELOG.md` are under `.backups/20260928T205120307775Z/`; pre-deployment-record `CHANGELOG.md` and `DEPLOYMENT.md` are under `.backups/20260928T205431036754Z/`. No database schema or data migration is involved.
- Validation: the focused fleet regression, Python compilation, template JavaScript parser, scoped whitespace check, and complete project check suite passed. Railway deployment `2cea0ae9-6d91-4bdd-bc39-9c17af09a9da` reported `SUCCESS`; live `/health` returned HTTP 200, `status: ok`, version `fleet-2026.09.28.1`, and 73 archived legs. The authenticated production browser was reloaded and visually verified: directory rows show bounded thumbnails and readable fleet copy, and the aircraft detail page shows a bounded hero plus the complete horizontal table.
- No production records, account settings, environment variables, pairing packs, or database structures were changed. Roll back by restoring the four implementation files from `.backups/20260928T205120307775Z/` and redeploying, or by restoring Railway deployment `d4ad73da-f91d-4d52-a880-7077617e4e16`.

## 2026-09-28 — Expose Fleet from Home and label the deployed release

- `server.py` adds an authenticated, leg-independent `/fleet` page and a visible Fleet directory row on Home, so the complete NAC/EMY catalog no longer requires opening a flight first. The in-flight More → Fleet entry remains available; the standalone page's back control returns to Home.
- Added `.release-version` with `fleet-2026.09.28`. Direct archive deployments now prefer this explicit, validated label while Git-backed Railway deployments can continue using Railway's commit SHA. `README.md` documents both Fleet entry points, and `tests/test_fleet_catalog.py` covers the standalone route, Home link, back behavior, and health/UI version.
- Backups: pre-change files are under `.backups/20260928T200710870183Z/`. `.release-version` is new, so no prior backup applies. No database schema or data migration is involved.
- Validation: the complete Python and JavaScript check suite passed, including standalone Fleet routing, Home navigation, aircraft matching, release names, and the explicit version label. Railway production deployment `d4ad73da-f91d-4d52-a880-7077617e4e16` reported `SUCCESS`; live `/health` returned HTTP 200, `status: ok`, version `fleet-2026.09.28`, and 73 archived legs. `/fleet` redirects unauthenticated traffic to login as intended. No schema migration, environment-variable change, pairing upload, or authenticated production-data mutation was performed. Roll back by restoring `server.py`, `README.md`, `CHANGELOG.md`, and `tests/test_fleet_catalog.py` from `.backups/20260928T200710870183Z/`, removing `.release-version`, and redeploying; Railway deployment `5ab7fa1c-2fd4-436d-9b63-47c468919869` is the previous verified production baseline.

## 2026-09-28 — Add NAC/EMY fleet directory and aircraft details

- Added `fleet_catalog.py` to read the supplied `data/FLEET IMAGES/NAC FLEET - full.csv` without modifying it, restrict results to NAC/EMY, normalize the export's combined registration/tail cells in memory, and associate the supplied fleet artwork. Aircraft lookup follows the operational priority requested: SimBrief FIN/tail first, registration second, and the raw pairing fleet code last. Ambiguous tail numbers are resolved with registration/type and are never silently assigned to an arbitrary aircraft.
- `server.py` adds authenticated fleet catalog, match, and image endpoints; a horizontal aircraft detail panel one layer below the Overview aircraft accordion; and a searchable NAC/EMY Fleet Directory under More. Fleet-only fallbacks show group-level type, variant, configuration, engine, and aircraft count without presenting a specific registration. The original pairing fleet code is retained separately when SimBrief replaces the live type with an ICAO code. Existing release-name and release-document availability behavior was preserved.
- `pbs_parser.py` emits the raw pairing fleet code as `pairing_fleet_type`; `README.md` documents the matching and navigation workflow. Added `tests/test_fleet_catalog.py` for CSV counts, tail/registration/fleet fallbacks, duplicate-tail disambiguation, combined-cell normalization, protected endpoints, image delivery, view markup, pairing-code retention, and the existing release availability hook.
- Backups: pre-change `server.py` is at `.backups/20260928T033057266668Z/server.py`; the latest intermediate `server.py` and pre-change `pbs_parser.py` are at `.backups/20260928T153113915128Z/`; pre-change `README.md` and `CHANGELOG.md` are at `.backups/20260928T040500Z/`, with latest prior snapshots at `.backups/20260928T153241403569Z/`. `fleet_catalog.py` and `tests/test_fleet_catalog.py` are new, so no prior backup applies. The user-supplied CSV and images were not changed. No database schema or bulk data migration is involved; the additional JSON field is carried lazily with generated leg data.
- Validation: the focused fleet regression, Python compilation, template JavaScript parsing, scoped whitespace checks, and full project check suite passed, including the existing release-name and release-isolation regressions. Railway production deployment `5ab7fa1c-2fd4-436d-9b63-47c468919869` reported `SUCCESS`; the live `/health` response returned HTTP 200, `status: ok`, version `a73b41c`, and 73 archived legs. The clean archive overlay included only the tested fleet/release runtime files and the 25 supplied fleet images plus CSV; unrelated working documents, route data, and pairing packs were excluded. No schema migration, production-variable change, pairing upload, or authenticated production data mutation was performed. Browser/authenticated production visual QA was not completed; fleet code `321T` has no supplied matching or aliased image and therefore intentionally displays its information without an image.
- Rollback: restore `server.py`, `pbs_parser.py`, `README.md`, and `CHANGELOG.md` from the listed backups and remove `fleet_catalog.py` plus `tests/test_fleet_catalog.py`. Any already stored `pairing_fleet_type` JSON key is additive and harmless to older code.

## 2026-09-28 — Use live duty data in printed crew lists

- `server.py`, `release_engine.py`, `MASTERLOG.py`, and `fos_pages.py`: pass the active leg's pairing sequence and the same current MOT calculation displayed in Overview into the printable NSC crew page. This replaces the prior independently synthesized sequence number and `estimated out + 11 hours` MOT fallback whenever pairing/duty data is available; standalone releases retain the existing deterministic fallback.
- `simbrief_ofp.py`, `server.py`, and `fos_pages.py`: exclude Purser at source and defensively filter older stored crew lists before roster/count rendering, including the CCI-facing roster. Flight-attendant names now retain real full names, normalize all-caps source values for readability, and use normal-case full-name placeholders only when SimBrief did not provide a name.
- `tests/test_crew_full_names.py` and `tests/test_release_leak.py`: cover PU removal, full-name/case normalization, explicit NSC sequence/MOT values, and updated release-generator arguments. Existing test backup: `.backups/20260928T033155898144Z/tests/test_release_leak.py`; the crew test was new in the prior change.
- Backups: pre-change source files are under `.backups/20260928T033057266668Z/`; `.backups/20260928T033235621258Z/simbrief_ofp.py` preserves the parser before source filtering; `.backups/20260928T033258655781Z/CHANGELOG.md` preserves this entry before validation. No database schema or data migration is involved. Roll back by restoring the listed source files and their matching regression test.
- Validation: the full project check suite passed, including duty/MOT, release isolation, crew-name, template JavaScript, and browser-script regressions. No deployment or production-data change was performed.

## 2026-09-28 — Preserve full crew names in release lists

- `fos_pages.py`: retain the full dispatched crew name in both the release NSC crew list and the Overview roster, instead of converting names to surname-plus-initials. The NSC name column is widened and its downstream columns repositioned so full pilot names stay readable without colliding with employee, sequence, MOT, or LMT data.
- Added `tests/test_crew_full_names.py` for full-name retention in the UI roster and printable NSC page. This is a new file, so no prior backup applies.
- Visual review: rendered and inspected all pages of the supplied generated release against the supplied real dispatch release, plus a rendered full-name NSC proof page. Core release typography, navigation tables, routing headers, weather, NOTAMs, and FOS pages remain structurally consistent; the generated release remains A4 and includes operator-specific supplemental weather/chart pages, while the reference is letter-size. The supplied generated release had an unset captain field, so real names could not be verified in that specific source file; the proof page uses representative full pilot names to verify the changed layout.
- Backups: pre-change `fos_pages.py` and `CHANGELOG.md` are under `.backups/20260928T032448827507Z/`; `.backups/20260928T032712286357Z/CHANGELOG.md` preserves this entry before final validation. No database schema or data migration is involved. Roll back by restoring `fos_pages.py` and removing the new regression test.
- Validation: full project checks passed, including the new crew-name regression, release isolation tests, embedded-template and standalone JavaScript checks. No deployment or production-data change was performed.

## 2026-09-27 — Keep duplicate flight numbers separate and refresh document state

- `server.py`: make a leg's city pair part of exact-date identity matching, preventing two same-number legs on one duty day from overwriting each other. Fit for Duty signing now removes the unlock warning immediately, and All Commands shows only PDF files actually present in that leg's cached release; entries without a backing file, including the unimplemented G*L/SS page, stay hidden. A newly generated release refreshes that inventory without a page reload.
- Added `tests/test_duplicate_flight_numbers.py` to cover distinct same-number routes, stable same-route updates, cached-file visibility, unavailable-file hiding, and the immediate client refresh hooks. This is a new file, so no prior backup applies.
- Backups: pre-change `server.py` and `CHANGELOG.md` are under `.backups/20260927T213025175163Z/`; `.backups/20260927T213238512124Z/CHANGELOG.md` preserves the pre-validation entry. No database schema or data migration is involved. Roll back by restoring the first two files and deleting the new regression test.
- Validation: the full project check suite passed, including the new focused regression, all existing Python regressions, embedded-template and standalone JavaScript parsing, and browser-script behavior checks. No live deployment or production-data change was performed.

## 2026-09-25 — Authorize short delays from Schedule and keep recovery on the same day

- `pairing_edit.py`, `pairing_engine.py`, and `server.py`: separate the pairing builder's three-minute scheduling tolerance from operational recovery MCT. Pairing construction uses 27 minutes for a nominal 30-minute connection and 57 minutes for a nominal 60-minute mainline international arrival; regional international arrivals retain the shorter rule. CCI evaluates the full MCT and applies only the required delay, capped at 15 minutes. An explicitly authorized estimate is treated as the planned recovery occurrence instead of rolling the published network flight forward 24 hours.
- `server.py` and new `delay_codes.py`: add a visible Delay action to each Schedule flight row. The form calculates a minimum crew-connection delay, defaults to IATA code 95 RC, previews the exact `HHMM to HHMM L / HHMM to HHMM Z` authorization, and saves only after explicit authorization. The sequence leg and any generated `Leg` record permanently retain status, estimate, numeric/two-letter code, reason, author, timestamp and append-only history; later flight generation inherits these fields, and stale release cache is removed. Recovery opens only after the write succeeds. The catalog follows standard IATA AHM 730/731 codes rather than copying an incomplete third-party flash-card list. No schema migration is required because both records already use JSON data.
- `tests/test_recovery_routes.py`: cover the reported Day 5 MIA–AUS–MEX–AUS case. A 14:39 arrival followed by flight 1586 at 15:00 becomes 15:09, completes AUS–MEX–AUS on Day 5 without rest, and rejects a shortfall beyond CCI authority. Add preview/authorization persistence, generated-record synchronization, authorized-recovery-time, and builder-versus-operational-MCT coverage.
- `README.md`: document the schedule-first authorization workflow, standard-code behavior, durable audit fields, cache invalidation, and required-only CCI delay. The supplied fleet standard-turn matrix is not applied to an arbitrary crew connection without aircraft/tail continuity; this reported case uses the 30-minute crew MCT.
- Backups: the initial rule-change snapshots are under `.backups/20260925T041428317894Z/`, with follow-up snapshots at `.backups/20260925T041940386196Z/` and `.backups/20260925T042051188700Z/`. The schedule-authorization pre-change versions of `pairing_edit.py`, `server.py`, `tests/test_recovery_routes.py`, `README.md`, and `CHANGELOG.md` are under `.backups/20260925T043328857326Z/`. `delay_codes.py` is new and has no prior version. No database schema or data migration is involved.
- Validation: all project checks passed: 15 focused recovery tests, the complete Python regression suite, template JavaScript parsing, standalone JavaScript checks, and behavioral browser-script checks. `.backups/20260925T043931580747Z/CHANGELOG.md` preserves the pre-final-validation entry. Roll back by restoring the listed files together and deleting `delay_codes.py`; delay history already authorized in user data is additive and is not automatically removed by code rollback.

## 2026-09-24 — Restore Railway startup after SQLAlchemy 2.1 driver change

- `server.py`: explicitly select the installed `psycopg2` PostgreSQL driver for Railway's generic `postgres://` and `postgresql://` database URLs. This prevents SQLAlchemy 2.1 from selecting the uninstalled `psycopg` v3 driver and crashing every Gunicorn worker at startup.
- `requirements.txt`: constrain SQLAlchemy to the compatible 2.0 release line as defense against an implicit transitive upgrade changing the database driver again. `upload_pairings.command`: wait for the production `/health` response after deployment and cancel the pairing upload if the service does not become healthy within roughly two minutes.
- Backups: `.backups/20260924T221216Z/` contains the pre-change `server.py`, `requirements.txt`, `upload_pairings.command`, and `CHANGELOG.md`; `.backups/20260924T221340Z/` preserves the first readiness-check launcher revision; `.backups/20260924T221536Z/` preserves the pre-deployment-result changelog. Restore the four files from the first directory together to roll back. No database schema or data migration is involved.
- Validation: shell syntax, Python compilation, dependency consistency, scoped whitespace checks, and the full project regression/JavaScript check suite passed. The local environment uses SQLAlchemy 2.0.52 with psycopg2 2.9.12. Railway deployment `13c324d3-6dc3-4de3-b6dc-8ad6d86b06d6` installed SQLAlchemy 2.0.54, started Gunicorn successfully, and returned `status: ok` from `/health` with the production database reachable. The protected pairing-pack import was not rerun because it requires the operator to enter the account password locally.

## 2026-09-24 — Rebuild the WATRS reference guide

- Rebuilt `data/DOCS/NAC_WATRS_REF_GUIDE.pdf` as a compact three-page crew reference plus the existing landscape AIREP form. The operating content follows the supplied POSCON A32F South (Latin) America and WATRS guide (source revision 09 Sep 2021); the visual structure follows the B777 Training Guide reference-card section beginning on PDF page 43 / printed page 41. Sample X marks in the training document are represented as blank crew-use checkboxes.
- Added `scripts/build_watrs_guide.py` so the PDF can be regenerated consistently; this is a new file with no pre-change version. The supplied B777 guide and `data/DOCS/NAC_AIREP.pdf` were read as references and were not modified.
- Backups: `.backups/20260924T154707294834Z/` contains the pre-change WATRS PDF and changelog; `.backups/20260924T155020014013Z/` contains the first rebuilt PDF and first builder revision. Restore the original WATRS PDF from the earlier directory to roll back.
- Validation: reopened the generated four-page PDF, confirmed metadata and page count, extracted and checked the guide text, and rendered all pages at 150 DPI for visual review. No clipped or overlapping text was observed; the first three pages are letter portrait and the appended AIREP is letter landscape. This is a simulator reference based on the dated source and does not replace current company manuals, charts, clearances or NOTAMs.
- Follow-up visual-match pass: replaced the generic document treatment with the reference guide's Arial Narrow typography, compact two-column page grid, adjoining square section boxes, thin rules, black all-caps title bands, alternating page/department footers, page-one blue reference arrow, and page-three red dashed contingency highlights. Blank crew checkboxes remain blank. Additional pre-change snapshots are under `.backups/20260924T155540621214Z/` and `.backups/20260924T160015056280Z/`.
- Follow-up density/font correction: body copy now uses true Arial rather than Arial Narrow, with tighter leading, padding and section heights to better match the dense source card. Backup: `.backups/20260924T161203288676Z/`.
- Final typography adjustment: increased the embedded Arial body weight slightly while retaining the compact line spacing and card geometry. Backup: `.backups/20260924T161417321556Z/`.
- Screenshot-match correction: removed the non-source arrow and red dashed markup, changed the page title to centered Arial, retained title-case section ribbons, and added matching titles to the remaining guide pages. Backup: `.backups/20260924T161720085744Z/`.
- Final screenshot review: confirmed the centered title, embedded Arial/Arial Bold fonts, title-case ribbons, blank checkboxes, no arrow and no red annotation markup in the rendered four-page output. Backup: `.backups/20260924T161720085744Z/` remains the rollback point for this pass.
- Operations/circle-and-tick correction: rebuilt the Operations checklist with the 777-787 reference's dotted-leader structure and added drawn circle-with-slash and circle-with-X waypoint marks to the Oceanic Procedures section. Backup: `.backups/20260924T162244279877Z/`.
- Final render review: confirmed the 777-787-style Operations density, visible waypoint marks, centered title, Arial fonts and clean page geometry across the four-page output.
- Leader-row correction: converted the Operations leader rows to generated right-locked dot leaders so Crew List STA and similar values cannot wrap into the left checklist column; increased the leader row spacing to prevent crowding. Backup: `.backups/20260924T165519807064Z/`.
- Final checklist spacing correction: added one point of baseline separation to regular Operations rows to prevent adjacent labels from touching at print size. Backup: `.backups/20260924T165743830393Z/`.

## 2026-09-23 — MOT anchored to the day's first Fit for Duty signature

- `server.py`: save the first FFD timestamp on each sequence duty day, reuse it for every leg's MOT in Overview and the MOT log, and preserve it across later signatures. Convert the anchor to the first departure airport's timezone, retain first-signature evidence on the leg, and use the dated anchor for the FDP countdown. Update the displayed MOT immediately after signing and show the shared start time in the log. Trip check-in and eFlight Plan signing do not start this clock.
- Generated PBS legs now retain duty-day identity so repeated flights on different days can have separate anchors; same-flight SimBrief carry-forward retains this identity. `README.md` explains the workflow and legacy limits. New `tests/test_mot_ffd.py` covers shared anchors, independent days, repeated flight numbers, re-signing, legacy timestamps, midnight/timezone conversion, provisional unsigned days and account isolation; no prior version applies to the new test.
- Backups: `.backups/20260923T211816235277Z/` contains pre-change `server.py`, `README.md` and `CHANGELOG.md`. Restore those files together and remove the new test to roll back. Existing JSON storage is used; no schema migration or bulk data rewrite.
- Validation: eight targeted FFD/MOT tests passed; full-suite validation pending. HI117's View row was located in the supplied reference screenshots; its full scorecard is not implemented by this change. Legacy overwritten signatures cannot be recovered; older undated duplicate legs retain the existing route-matching fallback. Not deployed.

## 2026-09-22 — Pairing upload deploys recovery fixes first

- `upload_pairings.command`: deploy the current application code and route network to the existing `mobilefos` production service before uploading PBS packs, so pairing-library refreshes also publish recovery and timetable fixes. The existing Python pack uploader remains unchanged.
- Backup: `.backups/20260922T202226710173Z/upload_pairings.command` and `CHANGELOG.md`.
- Validation: shell syntax checked; no database/schema change.

## 2026-09-22 — Normalize compact library fleet qualifications

- `server.py`: recovery route loading now normalizes compact library keys such as `320I` and `737D` to the route-network forms `320/I` and `737/D`. This fixes “Nothing can legally be flown” after a cancellation or disruption when the source pairing came from the uploaded library pack.
- Backup: `.backups/20260922T194748906972Z/server.py` and `CHANGELOG.md`.
- Validation: Python compilation and recovery tests passed. No database schema change.

## 2026-09-22 — Clear stale active trip after PBS replacement

- `server.py`: full `/import-pbs` uploads now clear `active_seq` when the previously selected sequence is absent from the replacement file, preventing My Trip from continuing to display the old pairing. Existing sequence replacement behavior is unchanged.
- Backup: `.backups/20260922T191141952593Z/server.py` and `CHANGELOG.md`.
- Validation: Python compilation and the existing disruption/import regression checks passed. No database schema change.

## 2026-09-22 — Broader, qualification-aware disruption recoveries

- `pairing_edit.py`: replace the active complete-route suggestion search with bounded best-first expansion of individual legal legs and explicit rest choices. Offer up to eight distinct routes, favoring fewer extra duty periods, earlier returns, simpler paths and different connections. Search all next-leg options before display limits; keep cancellation exclusions within the affected duty period. Replay validates submitted picks, starts an unreported duty at the selected flight, and retains home-base time.
- `server.py`: suggest complete routes for late departures/arrivals as well as cancellations/diversions; carry the original departure-based report after an arrival; preserve duty-day labels after rest; require manual acceptance to end at base. Active recovery preview/acceptance and the older options endpoint use the source pack's operator/fleet: 320/737 `/I` includes domestic; `/D` excludes international. Missing qualification defaults to domestic. Update suggestion wording to describe a non-exhaustive search.
- `pairing_engine.py`: parameterize network loading and its cache by fleet/operator while preserving default behavior for other callers. `README.md` documents workflow, qualification assumptions and search limits. New `tests/test_recovery_routes.py` covers final-day and early returns, domestic connections, rest, cancellation, qualifications, carried duty state, PHX timetable results, rejected illegal picks and preview/acceptance round trips; no prior file existed before this work.
- Backups: original versions of all five changed existing files are in `.backups/20260922T183812077574Z/`; intermediate source versions are in `.backups/20260922T184112206368Z/`. Test revisions are in `.backups/20260922T184239368015Z/` and `.backups/20260922T184325729739Z/`. The final changelog validation update also has a timestamped prior snapshot under `.backups/`. Two latest prior versions retained where available. Restore the five original files together and remove the new test to roll back. No database/schema changes.
- Validation: ten new recovery tests passed, including the current PHX network returning domestic routes and an isolated-account acceptance preserving the original sequence and `/I` qualification. The full regression suite, template/standalone JavaScript checks and scoped whitespace checks passed. Search remains bounded and uses the existing timetable/duty model; the original pairing builder and legacy recovery algorithms are not rewritten. No production deployment or browser visual check performed; unrelated working data and documents remain untouched.

## 2026-09-22 — iPadOS visual tokens and controls

- `server.py` and `static/overview.css`: replace the former web blue/dark-blue pair with Apple system blue (`#007AFF` in light mode, `#0A84FF` in dark mode), and align grouped backgrounds, labels, separators and inactive colors with iPadOS semantic colors. The stylesheet cache key is now `v=3` so installed/open clients fetch the update.
- Network Search now uses inset grouped fields, native-sized controls, a filled primary Search action, plain secondary action, focus rings and pressed states. Overview, Schedule check-in and disruption cards share softer grouped-card surfaces and the same semantic tint. Flight-page layout and application behavior are unchanged.
- Backups: `.backups/20260922T172453340320Z/` contains the pre-change server, stylesheet and changelog; `.backups/20260922T172843828825Z/` contains the later server and changelog snapshot. Restore those files together to roll back.
- Validation: the full regression suite, template and standalone JavaScript checks, and whitespace checks passed. Disposable browser previews verified Network Search and Overview in light and dark appearances. Commit `adca9f3` was deployed to Railway production as deployment `3d1daa94-d933-4244-bd3d-902124d07165`; Railway reported success and `/health` returned `status: ok`, version `adca9f3`. Unrelated working files remained untouched.

## 2026-09-21 — Network search and clearer trip check-in

- Added `network_search.py`, `static/network.js` and `tests/test_network_checkin.py`: search both directions of the published network across all operators/fleets, exact airport/flight filters, 100-result paging, 700 ms typing debounce, composition handling and stale-response protection. New files have no pre-change versions.
- `server.py` and `static/overview.css`: add the Schedule Network tab and Overview link; show a trip summary before check-in and recorded time afterward; disable repeated button submissions and return the existing audit record for an already-active trip. No schema migration; crew-position and trip-date selection remain outside this change. Timetable results are not live availability.
- `README.md` documents both workflows; `scripts/check_all.py` includes the new script syntax check. Backups before edits: `.backups/20260922T044813590144Z/` (server, stylesheet, README, changelog) and `.backups/20260922T045205052499Z/` (server, network script, check runner). Two prior snapshots retained per existing file where available. Restore prior source files together and remove the new files to roll back.
- Validation: full regression suite passed, including operator/direction filters, empty results, paging, account isolation, check-in retry timestamp preservation and second-trip rejection. Browser verified MIA → SAN returns two matching flights in the disposable preview. JavaScript syntax checks passed. No live deployment or production account changes; unrelated working files preserved.

## 2026-09-21 — Shared overview styling and disruption reporting

- `static/overview.css` and `server.py`: align Overview and Report a Disruption with the flight page's card radius, typography, inset separators and 340px tablet side column; stack columns on narrow screens. Version the stylesheet URL to refresh cached styling. The supplied mobileCCI screenshots guide styling; eAML is a separate interface.
- `server.py`: add user-scoped disruption reports in Messages without replacing the pairing; validate local clock times and diversion airports, and deduplicate identical reports. Preserve in-page input drafts, discard stale previews, and require itinerary review before accepting a reassignment. Guard delayed completion navigation against a newly opened report. Existing database schema is unchanged.
- New `tests/test_disruptions.py` checks account isolation, invalid input, duplicate reports, diversion identity and unchanged trip data; no previous backup applies to this new file. `README.md` documents the workflow and its limits.
- Backups: stylesheet in `.backups/20260922T042831543797Z/`; server snapshots in `.backups/20260922T043240600191Z/` and `.backups/20260922T043938569566Z/`; README and changelog in `.backups/20260922T043938569566Z/`. The backup helper retains two prior snapshots per file. Restore the relevant prior files together to roll back.
- Validation: full local check suite passed, including the new disruption regression. Browser inspection confirmed the narrow overview and saving a report in a disposable local account; tablet DOM reported no page overflow. Full iPad visual fidelity and the complete recovery acceptance journey remain unverified. Drafts last only for the page session, and recovery retains the existing pairing-day/network model.
- Local changes only; not committed or deployed. Unrelated data and working files are preserved.

## 2026-09-21 — MobileCCI-inspired overview polish

- `server.py` and new `static/overview.css`: reshaped the Home/Overview screen for iPad around the supplied MobileCCI reference: centered Overview header, current-flight summary card, Documents and Schedule cards, compact recent-flight rows, and a collapsed Flight planning section. The flight-detail page remains structurally intact.
- Removed the exposed raw SVG text in Schedule pairing summaries by rendering the active indicator as a real DOM element. Renamed technical actions such as “Generate & Cache All Legs in Sequence” to “Prepare All Flights” while preserving their behavior.
- Added support for `/schedule?tab=library` and `/schedule?tab=layers` links from the Overview cards.
- Backup: `server.py` and `CHANGELOG.md` were backed up under `.backups/20260921T225621854293Z/`; a later pre-check snapshot of `server.py` is under `.backups/20260921T225737529408Z/`. The new stylesheet has no prior version.
- Validation: embedded template JavaScript check passed (`JS OK`), the full local check suite passed, and `git diff --check` passed for the changed source. A local Flask preview server could not bind in the restricted execution environment, so visual browser inspection remains outstanding.
- This is local, uncommitted work. It has not been deployed to Railway.

## 2026-09-21 — Railway deployment and archive version identity

- User authorized pushing/deploying. GitHub rejected the saved credentials; Railway browser sign-in succeeded. Deployed a clean archive of `efb1595` directly to the existing `mobilefos` production service, without including unrelated working changes.
- Deployment `6622e8af-3e34-4e53-b644-322965f7e519` started successfully and `/health` returned `ok`, but its version was `dev`: direct uploads omit GitHub's commit environment metadata and the `.git` directory.
- `server.py`, new `.gitattributes` and `.build-revision`: add an archive revision fallback, expanded automatically by `git archive`. No application workflow or database schema changes.
- New `tests/test_build_version.py`: verify Railway metadata, local Git, archive fallback and missing/unexpanded archive revisions. `README.md` documents the direct-upload procedure.
- Existing files backed up before this change under the timestamped `.backups/` directory; new files have no previous versions. The deployed prior version remains available in Railway deployment history.
- Follow-up deployment and verification will be recorded in `DEPLOYMENT.md`. GitHub authentication remains unresolved; direct deployment does not push the local commits to GitHub.

## 2026-09-21 — First stabilization pass and pairing search

- `server.py`: pairing-library and bid-layer searches wait for a 700 ms pause, support immediate Enter, and wait for text composition. Preserve the existing search pane while fetching; discard outdated responses after new typing or pane navigation. Wire in security initialization and local-only login destinations; enable the direct-run debugger only in explicit development mode.
- New `security.py` and `static/csrf.js`: require a configured production session secret, set HTTPS session/remember-cookie protections, inject session tokens into forms/pages, and validate tokens on mutations. Browser requests attach tokens only to the same origin. HTML is marked no-store.
- New `auth_client.py`; updated `upload_docs.py` and `bulk_import_packs.py`: obtain the token and cookies before CLI login so uploads continue to work with request protection.
- `tests/test_release_leak.py`: update generator doubles to the current arguments and stub the timestamp lookup. `tests/test_reimport_seq.py`: use the same token handshake as authenticated requests. Both use explicit development mode with isolated temporary databases.
- New `tests/test_security.py`: checks rejected production defaults, cookie settings, redirects, missing/invalid/other-session CSRF tokens, valid requests, and cross-account flight/cache read, mutation and deletion rejection.
- New `tests/pairing_search.cjs` and `tests/csrf_client.cjs`: exercise typing pause, Enter, composition, clearing, removed inputs, stale responses, navigation, header preservation and external-origin token isolation.
- `scripts/check_template_js.py`: isolate its database before importing the app so validation cannot migrate or initialize the user's local database.
- New `scripts/check_all.py` and `.github/workflows/checks.yml`: one local/CI command for Python regressions, template checks and JavaScript behavior checks.
- New `scripts/backup_files.py`: timestamped local snapshots, private backup file permissions and rotation to the latest two prior snapshots per file. A newly edited file has only one prior snapshot until another revision exists.
- New `README.md`: setup, required deployment configuration, upload client compatibility, validation, search behavior and backup/rollback procedures. Updated `IMPROVEMENTS.md` with completed and pending work.
- Backups: initial existing-file snapshots at `.backups/20260921T222420695386Z/`; `server.py` also has a pre-search snapshot at `.backups/20260921T222600085925Z/server.py`. A pre-adjustment snapshot of new `security.py` is at `.backups/20260921T222706709063Z/security.py`. Other new files had no earlier versions. Backup contents are Git-ignored.
- Validation: `.venv/bin/python scripts/check_all.py` passed all four Python test scripts, embedded JavaScript checks, standalone CSRF syntax and both JavaScript behavior suites. Scoped `git diff --check` passed for changed tracked source. Existing SQLAlchemy legacy-query warnings remain. No browser visual inspection, live upstream release generation, external upload, or hosted CI execution was performed.
- Compatibility: production now requires `SECRET_KEY` and HTTPS; local HTTP requires `FOS_ENV=development`. Reload open pages after updating so they receive CSRF tokens. Cookie-authenticated external clients must obtain a token first. No deployment, schema migration or edits to existing user data were performed.
- Rollback: select the initial snapshots for changed pre-existing files; preserve a copy of any desired older snapshot before another rotation. Back up the working versions before restoring, and remove the new runtime modules/workflow only after restoring their callers. Documentation records the rollback. The longer-term roadmap remains in `IMPROVEMENTS.md`.

## 2026-09-21 — Working rules and improvement roadmap

- Created `AGENTS.md` to persist the user's requirement to retain two prior backups and document every change.
- Created `.backups/.gitignore` so future local backup contents are excluded from Git.
- Created `IMPROVEMENTS.md` with prioritized proposals and the observed validation baseline.
- Created this change log for future implementation and operating changes.
- Backups: no previous versions exist for these newly created files. No existing application files were edited.
- Validation: documentation checked against the inspected source and preceding test outputs; no application behavior changed. No new application tests were needed for these documentation additions.
- Rollback: remove these newly created documentation files if this policy is superseded; preserve any future backup contents.
# 2026-09-23 — HI117 completed-flight scorecard

- Added HI117 View beneath MOT, completed-flight UTC OUT/IN entry and correction,
  rolling flight-time totals (7/28/365 days), and recorded available allowance
  for 672 hours and 365 UTC calendar days. Existing duty/MOT details remain.
- Files: server.py, README.md, new tests/test_hi117.py (no prior version), this log.
  Prior existing-file versions: `.backups/20260923T215640956986Z/` with matching paths;
  two prior versions retained. No database schema change or migration.
- Completion history is scoped to the pilot, excludes uncompleted/future entries,
  deduplicates identical flight records, and blocks destructive archive deletion
  until completion is explicitly cleared. No automatic inference from FFD or plans.
- Validation: three isolated database/calculation regressions passed, covering
  rolling boundaries, midnight, duplicates, annual cutoff, exceeded allowance,
  repeat saves, clearing, invalid/future times, deletion protection and ownership.
  Full `scripts/check_all.py` regression/template suite passed; template JavaScript
  was checked again after the final display adjustment. Changed-file whitespace
  checks passed. Browser visual review was not performed.
- Limits: manual actual block entry; incomplete history is labelled; 7-day flight
  time is informational. Cumulative duty/rest and recovery integration are not
  implemented. No deployment performed. Roll back code using the backup; stored
  completion JSON is additive and can remain without affecting older code.
# 2026-09-23 — Automatic minimum turns and deployment

- Added connecting-leg estimates enforcing 30 minutes after inbound arrival in
  the same duty day, cascading onward while retaining published times. Uses saved
  SimBrief/operational estimates or recorded completed arrival. Restores independent
  estimates when inbound improves; preserves completed legs and existing duty anchor.
- Updated server.py, README.md, CHANGELOG.md and deployment record; backups under
  `.backups/20260923T221201954744Z/` with matching paths. New turn_times.py,
  tests/test_turn_times.py and tests/test_turn_integration.py have no prior versions.
  No database schema migration. Roll back code from backups or prior Railway deployment.
- Validation: full existing suite and four projection tests passed; two additional
  isolated database integration tests passed (refresh/restoration and ungenerated
  projections). Final combined suite passed before deployment.
- Scope: clock-only undated PBS convention, same duty day, connected stations only;
  no background monitoring, no external flight-plan changes, no automatic extension
  of crew limits. HI117 and previous requested local recovery/network fixes included
  in the deployment bundle; unrelated local documents and PBS files excluded.
# 2026-09-24 — Production upload retry and launcher maintenance

- Rebuilt the deployment bundle excluding tracked `.backups` content; only
  application source and explicitly selected updates were uploaded. No backups,
  local database or credentials were included.
- Updated upload_pairings.command to include turn_times.py and explicitly target
  the existing production service/project IDs. Removed automatic new-project
  acceptance. Backups of launcher, this log and DEPLOYMENT.md are under
  `.backups/20260924T154004031788Z/` with matching paths.
- Validation: final full `scripts/check_all.py` passed before upload; launcher
  shell syntax and actual archive backup exclusion passed. Uploaded source files
  were compared with tested local files and matched. No database migration.
- Railway rollout details and verification are recorded in DEPLOYMENT.md.
  Rollback: previous successful Railway deployment, or restore the launcher backup.
# 2026-09-24 — Zulu OUT/IN entry and overnight cascade

- Replaced combined date/time pickers with HHMM Zulu fields, UTC dates, Now
  buttons, overnight date inference, block preview, inline save/error feedback
  and an affected-leg list. OUT-only saves do not count as completed flying.
- Extended the 30-minute connection projection across duty days using existing
  app rest rules and published report/release margins. Long rest absorbs delays;
  short rest delays the next departure and subsequent connections. Corrections
  and clearing times recalculate rather than compound delay. Completed legs and
  first-FFD anchors remain fixed; unsigned reports can follow adjusted departure.
- Changed server.py, turn_times.py, tests/test_turn_times.py,
  tests/test_turn_integration.py, README.md and this log. Backups:
  `.backups/20260924T222435713695Z/` with matching paths. No schema migration.
- Validation: six pure projection tests and four isolated database integration
  tests passed, including next-day rest, long layovers, correction/clear, OUT-only
  and malformed IN. Full suite passed before final styling. Local browser verified
  2300/0030 overnight inference, 1:30 block preview, successful save and totals.
- Limits: undated legacy patterns infer calendar alignment; app estimates are
  not external flight-plan changes or a full legality assessment. Rollback with
  file backups; additive actual_times JSON is compatible with prior code.
# 2026-09-24 — Correct home-base versus Zulu cascade error

- Reproduced PHL–SJU 1440 followed by SJU–MIA 3143 with actual OUT 1810Z,
  IN 2149Z and Central home-base columns. Legacy dep_z/arr_z fields are DHBT/AHBT,
  not UTC; treating them as UTC added five hours and produced 2319 local.
- server.py now builds planned instants from airport-local clocks and dated
  airport timezones. Correct result is SJU OUT 1819 local (2219Z), MIA IN 2119
  local. Opening an existing flight recalculates stale automatic estimates.
- Files: server.py, tests/test_turn_integration.py, README.md, CHANGELOG.md,
  DEPLOYMENT.md. Prior versions: `.backups/20260925T005529124872Z/` matching paths.
  No schema migration or historical actual-time modification.
- Validation: exact screenshot regression, repeated saves and stale-estimate
  repair on page opening; full suite passed before deployment. Railway deployment
  `55e9fe8a-2a29-44b1-8c3e-55011ca77f18` succeeded; live health confirmed the
  station-timezone feature marker. Calendar alignment
  for undated patterns remains inferred. Roll back via prior Railway deployment
  or local backup; re-open flights to recalculate derived estimates.
# 2026-09-25 — Dated MOT for signed duties

- Deployed successfully as `eae4138d-8839-47ad-9b72-6e9fb0166acb`; full local
  suite passed and live health confirmed `dated_signed_mot`. Deployment record
  updated; prior versions in `.backups/20260926T035024588567Z/`.

- Replaced signed-duty scheduled-slack MOT with a count-back from the immutable
  first FFD plus unaugmented Table B allowance. Uses actual/current estimated
  blocks and 30-minute turns; final IN is the FDP endpoint. Station timezone/date
  and Zulu are explicit. HI117 exposes the start, allowance, deadline and assumptions.
- Daily Table A overrun suppresses the displayed time. The distinct 2300 Table B
  row is handled in this calculation. Unsigned pairing estimates remain provisional.
- Changed server.py, README.md and CHANGELOG.md; backups under
  `.backups/20260925T232707808172Z/`. New tests/test_mot_absolute.py has no prior
  version. No schema migration or edit to stored signatures.
- Verified MIA–AUS–MEX–AUS starting 2026-09-25 2007Z: 12-hour FDP ends Sep 26
  0807Z; final 2:13 block gives 0554Z / Sep 25 2354 CST latest OUT. Different
  published duty totals do not move that limit. Eight first-FFD regressions passed.
- Limits: assumes home-base acclimation, unaugmented operation and 30-minute
  turns, not full contractual/reserve/extension/cumulative-duty legality. Uses
  existing recorded FFD as the user's requested report proxy. Roll back code from
  backups; no history migration required. GitHub push remains authentication-blocked.

# 2026-09-26 — Match MobileCCI Overview flight-card references

- `server.py`: show the mapped two-letter carrier IATA designator in flight tabs,
  convert ICAO-enriched stations back to three-letter IATA codes on the flight
  card, and render current/original card clocks in 12-hour time with AM/PM. Flight
  tabs now use regular/medium rather than bold text.
- The Mandatory Off Time value now sits at the right of its header in the compact
  `HH:MM (L)` form. The full dated timezone/Zulu calculation remains available in
  **HI117 → View**. HI117 labels render in normal dark text and its View action in
  blue. `README.md` documents the compact-versus-detailed presentation.
- Added `tests/test_mobilecci_reference.py` for airline/airport identifiers, clock
  conversion, font weights, scorecard colors, and MOT card structure. This file
  was new and had no pre-creation version; its first revision is preserved under
  `.backups/20260927T005052565136000Z/tests/`.
- Backups: pre-change `server.py`, `README.md`, and `CHANGELOG.md` are under
  `.backups/20260927T004837585315000Z/`. No database schema or stored data changed.
  Roll back by restoring those three files and removing the new test.
- Validation: scoped whitespace checks and Python compilation passed; four new
  reference-format tests, the dated-MOT test, and eight first-FFD/MOT regressions
  passed. The full project check suite passed, including all Python tests, template
  and standalone JavaScript parsing, and browser-script behavior checks. Visual
  requirements were compared against the supplied screenshots; no physical-iPad
  or authenticated production visual pass was performed.
- Railway deployment `e01f9ed2-e42c-4f33-8415-cb5f1c5749bd` succeeded from the
  clean `0e660fd` archive. Public health returned version `0e660fd`, status `ok`,
  all existing feature markers, and 60 archived legs. The prior deployment
  `3d72547c-22f1-4db0-b1d4-875608264c10` is the rollback point. Deployment-record
  backups are under `.backups/20260927T010151824864000Z/`.

## 2026-10-13 - Use A32F AOM speeds for structurally limited runways

- A32F runway rows whose displayed limit code is `S` now use the applicable
  normal AOM speed table even when the structural MTOW minus ATOW margin is not
  greater than the normal policy threshold. Non-structurally-limited rows keep
  the existing strict margin rule.
- Updated `a32f_speed_policy.py`, `write_tps_section.py`,
  `tests/test_a32f_speed_policy.py`, and `README.md`. Prior versions, including
  this change log, are backed up under `.backups/20261013T210000Z/`. No database,
  schema, stored flight, cached release, or production record was modified.
- Validation: all eight A32F policy/table tests and the standalone TPS
  column-width regression passed; Python compilation passed. Scoped diff
  whitespace validation passed. Existing cached TPS releases require
  regeneration after deployment. Roll back by restoring the files from the
  backup directory.

## 2026-10-13 - Start A321NA/A321NX N1 calibration map

- Added `a321neo_n1_samples.json` with the eight unique TPS observations
  supplied for aircraft 402, 425, 427, 432, 438, 445, 950, and 959. It records
  actual temperature, pressure altitude, APU-off/on maximum N1, and the runway
  selected-temperature/N1 combination without treating the duplicate flight
  0738 transcription as a second observation.
- Added `tests/test_a321neo_n1_samples.py` to validate sample uniqueness, the
  consistent +0.6 APU-on correction, six reduced-thrust observations, and both
  MAX-WT/APU-state cross-checks. The dataset and test are new and have no prior
  version to back up. Prior `README.md` and `CHANGELOG.md` versions are under
  `.backups/20261013T220000Z/`; no database or production record was modified.
- This is a calibration dataset, not an active thrust lookup. Aircraft-to-engine
  identity is absent from the supplied TPS text, so LEAP-1A and PW1100G points
  cannot yet be separated safely. Roll back by removing the two new files and
  restoring the documentation backup.
- Validation: all four calibration-data tests and the existing eight A32F
  policy/table tests passed. JSON parsing, Python compilation, and scoped diff
  whitespace validation passed.

## 2026-10-13 - Identify A321NA/A321NX calibration as LEAP-1A

- Per operator clarification, the A321NA/A321NX TPS designation identifies the
  LEAP-powered fleet. Updated the calibration metadata and documentation to
  identify all eight supplied observations as LEAP-1A and removed the prior
  engine-identity blocker.
- The dataset remains calibration-only because all supplied pressure altitudes
  lie between -427 and 213 ft; no higher-altitude behavior is inferred. Updated
  `a321neo_n1_samples.json`, `tests/test_a321neo_n1_samples.py`, `README.md`, and
  this change log. Prior versions are under `.backups/20261013T223000Z/`.
- Validation: all five calibration-data tests and the existing eight A32F
  policy/table tests passed. JSON parsing, Python compilation, and scoped diff
  whitespace validation passed. Roll back by restoring that backup directory.

## 2026-10-13 - Normalize displayed A32F configurations for AOM lookup

- Fixed the AOM speed lookup to accept the renderer's zero-padded `01` and `02`
  configuration values, optional `CONF` prefix, and selected-row `*` marker.
  Previously, the digitized panels' `1+F` and `2` keys did not match those
  display forms, so the lookup returned no result and retained upstream speeds.
- Added regression coverage for `01`, `CONF 01`, `01*`, `02`, `CONF 02`, and
  `02*`. Updated `a32f_speed_policy.py`, `tests/test_a32f_speed_policy.py`, and
  this change log; prior versions are under `.backups/20261013T231500Z/`. No
  database, schema, stored flight, cached release, or production record changed.
- Validation: all nine A32F policy/table tests and five A321neo calibration-data
  tests passed; Python compilation and scoped diff whitespace validation passed.
  Exact lookups for the supplied LAX rows now resolve to AOM values rather than
  `None`. Cached TPS releases require regeneration after deployment; restore the
  listed backups to roll back.
- Prepared production release `a32f-aom-speeds-2026.10.13.1`; the prior release
  label, change log, and deployment record are backed up under
  `.backups/20261013T234000Z/`.
- Deployed successfully to the existing `mobilefos` production service as
  deployment `ddf7047b-55ed-4884-85f2-3d0f4065eea8`. Public health returned the
  expected version, `status: ok`, and 113 archived legs. The prior production
  deployment `00c86f3b-eda6-44ea-8287-278695923f61` is the rollback point.
- The clean staged full suite passed and the uploaded package contained no
  database or backup directory. No production database/schema, environment,
  account/flight, or pairing-pack mutation was performed. Cached TPS releases
  require regeneration. Final documentation backups are under
  `.backups/20261013T235500Z/`.
- An initial upload from an unlinked staging directory created temporary
  Railway project `2f02effb-1a17-460c-a07f-c2100df66342` without touching
  production. Its deletion requires separate explicit authorization.

## 2026-10-14 - Extend A319/A320/A321 ODM takeoff N1 through 66C

- Verified the supplied A319 ODM 4-7 (PDF 55), A320 ODM 4-6/4-7
  (PDF 60/61), and A321 ODM 4-6 (PDF 56) by text extraction and full-page
  image inspection. All 1,038 stored takeoff cells match; the two existing
  excluded A319 cold-temperature printing errors remain excluded. Corrected
  the A321 table source date to 12 Feb 16.
- `SPEEDOTHER.py` now extends all four CFM takeoff grids through 66C using
  the two hottest published cells independently at every altitude, then
  interpolates across altitude. Published grids remain intact. Per user
  direction, these values use normal TPS formatting without an extrapolation
  flag. Above 66C returns no value; existing altitude guards remain.
- Added published full-takeoff packs-off and temperature-dependent engine
  and engine-plus-wing anti-ice corrections, using actual OAT and pressure
  altitude. APU-on/packs-off correction is applied once. FLEX, neo calibration,
  and unsupported engines are unchanged. The extension exceeds the published
  environmental envelope and is an estimate rather than ODM-certified data.
- Updated `README.md`; created `tests/test_airbus_odm_n1.py` (no prior file).
  Pre-change source, README, and change log: `.backups/20261015T033422Z/`.
  Intermediate source/test versions: `.backups/20261015T034500Z/`, preserving
  relative paths. No database changes. Roll back the three existing files
  from the first backup and remove the new test.
- Validation: five new tests passed, covering every published cell, all
  altitude columns at intermediate/hot temperatures, the 66C limit, altitude
  interpolation, no flags, bleed/ISA boundaries, and preserved FLEX/engine
  selection. Six 767 assumed-temperature tests, six thrust-fallback tests,
  TPS column-width regression, Python compilation, and scoped whitespace
  checks passed. An initial altitude-interpolation fixture had an incorrect
  expected value; it was corrected before the passing run. Full suite and
  production generation were not run. Local only; deployment and cached
  release regeneration are required before production reflects this change.

## 2026-10-14 - Begin logging Airframes TPS N1 observations

- Added three unique A321neo TPS observations to `a321neo_n1_samples.json`
  for N460AN, N424AN, and N462AA. The dataset now holds eleven observations,
  including nine FLEX rows. Logged message IDs, source search URL, station,
  displayed reception time, literal TPS issue time, aircraft banner/tail,
  and duplicate reception IDs. Source timezone remains unconfirmed; the
  N424AN TPS body flight 2115 differs from Airframes association AA2311 and
  both are recorded. The N462AA reception is partial after the required
  thrust/runway fields. Existing operator LEAP fleet identification applies.
- Updated `tests/test_a321neo_n1_samples.py` and `README.md`. Pre-change
  versions of all four affected files, including this log, are stored under
  `.backups/20261015T035856Z/` with matching relative paths. No new project
  files or database changes. Restore those backups to roll back.
- Validation: six sample-data tests, JSON parsing, and scoped whitespace
  checks passed. Collection is manual; no recurring job was configured.
  Calibration only, not connected to the active thrust lookup or deployed.

## 2026-10-15 - Log all observed A319 Airframes TPS results

- Created `a319_tps_samples.json` with the union of both observed browser
  result sets: 16 receptions grouped into 14 distinct TPS records. Seven
  have all calibration fields (six CFM N1, one IAE EPR); seven incomplete
  records retain available information for follow-up. Duplicate receptions
  are grouped; different issue-time revisions stay separate. Recorded tail,
  engine banner, literal issue/reception times, source message IDs, and
  search URL. Retained the printed 76C selected-temperature observation.
- `README.md` documents completeness, engine separation, and collection
  limits. The timeframe control showed three months while the URL said
  last-week; this is all observed results, not an exhaustive archive export.
  Reception timezone remains unconfirmed. No lookup or database changes.
- The JSON file is new with no prior backup. Previous README and change log
  are in `.backups/20261015T040142Z/`. Roll back by removing the new log and
  restoring those two files. Local only, no recurring collection/deployment.
- Validation: JSON parsing, unique reception/TPS identity checks, required
  calibration fields, selected-temperature/thrust consistency, and scoped
  whitespace checks passed. Manually compared transcriptions with browser
  message text. Existing A321neo calibration tests also passed.

## 2026-10-15 - Log all messages in the displayed MAX N1 search

- Created `airframes_tps_log.json` with all ten displayed receptions from
  the `*MAX*    n1 ` last-week search, grouped into eight records. Three
  usable thrust samples: A319 -5B6 N774XF (PA 18, OAT 26, FLEX 58/N1 84.2),
  A321neo N474AN (PA 55, OAT 19, FLEX 48/N1 84.4), and A321neo N421UW
  (PA 83, OAT 20, FLEX 45/N1 85.4). Five incomplete records retain every
  available calibration field and relevant weights/speeds. Two duplicate
  receptions are grouped, with the identity-absent N474AN fragment marked
  probable rather than confirmed. Source IDs, station, search URL, literal
  reception times, TPS identity, MEL/CDL remarks and reception errors remain
  recorded. No engine identity is invented for fragments.
- Updated `README.md`; backups of README and this log are under
  `.backups/20261015T040700Z/`. The JSON file is new and has no prior backup.
  Roll back by removing it and restoring those two documentation files.
  No database, active thrust lookup, deployment, or scheduled collection change.
- Validation: JSON parsing, all ten unique reception IDs, eight grouped
  records, required fields for three usable rows, selected-temperature and
  thrust consistency, and scoped whitespace checks passed. Transcriptions
  checked against visible browser text; source reception timezone unconfirmed.

## 2026-10-15 - Correct virtualized Airframes result undercount

- The earlier ten-message count covered only the browser's moving render
  window. Scrolled the MAX N1 list from top to bottom, accumulating 98 unique
  reception IDs. Created `airframes_tps_full_capture.json` with available
  identity, PA/OAT, aircraft banner, maximum thrust, runway/FLEX values,
  speeds, source station/time and remarks. Reception timezone is unconfirmed;
  no whole-archive completeness is claimed. Existing detailed logs overlap by
  source ID. Conflicting N306XR temperature/runway conditions under the same
  issue identity remain separate. A321NY engine identity is not inferred.
- Updated `airframes_tps_log.json` and `README.md` to correct coverage and
  link the full capture. Prior versions, including this log, are under
  `.backups/20261015T040946Z/`. The full capture is new, so no prior backup
  applies. Restore those files and remove the new capture to roll back.
- Validation: 98 unique saved IDs, count and summed numeric ID inventory
  matched the browser capture; 58 rows have source TPS identity. JSON parsing,
  structured-field checks and scoped whitespace checks passed. No database,
  active thrust lookup, production or recurring collection changes.

## 2026-10-15 - Consolidate A321NY / A321XLR N1 samples

- Created `a321xlr_n1_samples.json`, identifying A321NY as A321XLR per user
  clarification while leaving engine/rating unknown. Logged ten distinct
  user-supplied TPS observations from eleven receptions, grouping the exact
  September 7 duplicate and preserving separate issue-time revisions. Added
  four earlier browser condition sets with their seven source IDs: 14
  condition sets / 18 receptions total, eleven FLEX and three MAX rows.
  Reception timezone remains unknown; source IDs missing from pasted text
  remain empty. Two same-issue N306XR OAT variants remain unresolved
  alternatives, not independent validation. Existing logs overlap by source.
- Updated `README.md`. Prior README/change log are in
  `.backups/20261015T041603Z/`; the new JSON had no pre-creation version.
  Its initial revision is also retained there before a source-note correction.
  Roll back by removing the new JSON and restoring the two documentation
  files. No database, active thrust lookup or deployment changes.
- Validation: JSON parsing, 14 distinct condition records, eleven FLEX and
  three MAX rows, +0.7 APU maximum deltas, selected-temperature checks and
  MAX/APU agreement passed; scoped whitespace checks passed. All fourteen
  rows compared with supplied or previously captured source fields.

## 2026-10-15 - Identify XLR LEAP-1A33 and add supplemental TPS observations

- Updated `a321xlr_n1_samples.json` with the user's explicit identification:
  A321NY = A321-253NY (XLR), CFM LEAP-1A33. Added four new complete
  conditions from the pasted attachment: two N303NY MAX revisions, N301NY
  FLEX 49/N1 83.6, and N306XR FLEX 39/N1 88.1. Retained one incomplete
  EDI fragment without assigning the preceding unrelated reception header.
  Repeated earlier conditions do not add calibration points; the additional
  September 20 duplicate reception time is recorded on the existing row.
- Current log: 18 complete conditions (13 FLEX, five MAX) plus one fragment.
  Source attachment path, missing message IDs and same-issue conflicting
  October 13 conditions remain explicit. Updated `README.md`. Backups of
  dataset, README and this log: `.backups/20261015T041840Z/`. No new files,
  database changes, active lookup changes or deployment. Restore backups
  to roll back.
- Validation: JSON parsing, 19 distinct records, complete-field/mode checks,
  +0.7 maximum APU deltas, MAX/APU agreement, FLEX temperature/thrust checks,
  and scoped whitespace checks passed. Engine identity is user-confirmed,
  not independently verified against an external aircraft register.

## 2026-10-15 - Import expanded user TPS text collection

- Added `tps_transcription_import_20261015.json` from the supplied Dropbox
  text file. It preserves normalized source text, SHA-256, line references,
  and parsed fields. Parsed 84 source records, grouping eight repeated
  complete conditions into 76 records: 30 with complete thrust fields,
  46 incomplete. Seven complete conditions overlap the full browser capture
  and eleven overlap the XLR log at import; twelve match neither. These
  overlap markers are historical, not a live unique-sample count.
- Added `scripts/import_tps_transcriptions.py`, a read-only parser emitting
  JSON to stdout. It separates N1/EPR, preserves fragments and groups complete
  duplicates by source identity plus conditions. A second identity heading
  catches TPS fragments concatenated without a new FLT/reception header.
  Source text is data; no embedded instructions are executed.
- `a321xlr_n1_samples.json` adds N303NY at PA 175/OAT 17, MAX-WT 89.9 N1,
  bringing it to 19 complete conditions (13 FLEX/six MAX), plus its existing
  fragment. Updated `README.md`. No database, active lookup, or deployment.
- Prior README, XLR dataset and change log are in
  `.backups/20261015T043726Z/`. New import/parser had no pre-creation versions;
  their intermediate versions are retained there and under
  `.backups/20261015T043900Z/scripts/`. Restore existing files and remove
  the two new files to roll back. Input Dropbox file was not modified.
- Validation: parser replay, source hash/text equality, 84 source-record
  accounting, 76 grouped records, 30 complete records, mode/temperature/
  thrust checks for complete observations, N1/EPR separation, XLR counts and
  +0.7 APU delta checks, compilation and scoped whitespace checks passed.
  Headerless/incomplete messages remain for review; no curve fit is claimed.

## 2026-10-15 - Build offline CFM56 N1 calibration curves

- Added `scripts/fit_cfm_n1.py`, `cfm_n1_calibration.json`,
  `cfm_n1_calibration_report.md`, and `tests/test_cfm_calibration.py`.
  Engine-specific linear MAX/FLEX surfaces deduplicate overlapping source
  logs and repeated physical inputs, retain provenance and withhold identical
  predictor groups together during cross-validation. CFM56-5B3/-5B4/-5B6/-5B7
  are independent; LEAP and IAE are excluded. NumPy is optional offline
  tooling and is not added to application runtime dependencies.
- A319 -5B6: 13 FLEX conditions, holdout mean/worst errors 0.080/0.293 N1.
  A320 -5B4: six, errors 0.079/0.129. A319 -5B7 and A321 -5B3 have only four
  FLEX conditions each, insufficient for the four-parameter model. A321 MAX
  linear fit performs poorly (mean/worst 0.730/1.747). Fits are offline
  candidates, not replacements for ODM grids or independent validation.
- Updated `README.md`. Its previous version and this log are under
  `.backups/20261015T044229Z/`. New files have no pre-creation backup;
  intermediate fitter/test revisions are retained there with relative paths.
  Restore documentation and remove the four new files to roll back. No
  database, active TPS lookup or deployment changes.
- Validation: five calibration tests passed in the bundled NumPy analysis
  runtime; ordinary Python passed filtering/deduplication and explicitly
  skipped the three optional NumPy regression tests. Generated report
  reproduced from the fitter; JSON/source compilation and scoped whitespace
  checks passed. Existing five Airbus ODM extrapolation tests passed.

## 2026-10-15 - Build read-only ToLiss N1 collection script

- Added `scripts/flywithlua/Toliss_N1_Logger.lua` with manual capture,
  stable changed-condition auto capture, type-aware numeric dataref discovery,
  zero-based array support, overlay and keyboard-bindable commands. Logs both
  FLEX/N1 candidates, raw engine/mode/bleed/anti-ice states, OAT, local-pressure
  ISA pressure altitude, actual RPM and configured aircraft/engine/version
  labels. Missing refs stay blank; candidate refs are not called verified.
  No simulator datarefs are written and no automatic sweeps are performed.
- CSV files are created per session in the installed simulator's Output
  directory, using unused names and closing each row. Aircraft-file changes
  stop auto capture and clear identities/verified-ref configuration. Added
  `scripts/flywithlua/TOLISS_N1_LOGGER.md`, `tests/lua/test_toliss_n1_logger.lua`,
  `tests/test_toliss_n1_logger.py`; updated `README.md`. No automatic install,
  deployment, database, or TPS lookup changes.
- Pre-change README/change log: `.backups/20261015T053718Z/`. The four new
  files have no pre-creation versions. Intermediate Lua/logger-test revisions
  are retained in that directory with matching paths. Roll back by restoring
  documentation and removing the four new files. User simulator files were
  inspected read-only and not modified.
- Validation: Lua syntax, mocked numeric getters/array offsets, missing and
  late refs, OAT fallback, pressure-altitude calculation, stable auto capture
  deduplication, changed manual stability, CSV quoting and counts, diagnostic
  output, output failure handling, aircraft-change resets, and scoped
  whitespace checks passed. Live ECAM matching, switch encodings, mode values
  and installed ToLiss behavior remain unverified; verification guide supplied.

## 2026-10-15 - Record first live ToLiss N1 session confirmations

- Added `toliss_n1_session_20261015T054751Z.json`: user confirms the ECAM
  limit matches `AirbusFBW/THRRatingN1` for this A319 session. Data rows 1-10
  use displayed OAT 17.8C; row 11 begins the user-identified 30C batch. Row
  numbering excludes the CSV header. Preserve raw OAT and check it per row;
  exact engine/rating and ToLiss version remain unknown. No installed logger,
  CSV, active TPS lookup or database mutation.
- New metadata has no prior version. Previous change log is in
  `.backups/20261015T055900Z/`. Remove metadata and restore that log to roll back.
- Validation: source CSV parsed and session/batch metadata JSON parsed;
  confirmation is user-reported live ECAM comparison, not agent observation.
## 2026-10-15 - Publish the current Smart Routes network

- Replaced `data/route_network.csv` with the current Smart Routes CSV export so CCI network search and disruption recovery include the new MIA-LAX/LAX-MIA flying. Filled flight 701's missing inbound arrival as 1259 local, consistent with its 0500 LAX departure and 0459 block time.
- Affected files: `data/route_network.csv`, `CHANGELOG.md`. Prior versions are backed up under `.backups/20261015T222208Z/`.
- Validation: route parsing found all eight expected flights in each direction; flight 701 displays a 1259 arrival. The 18-test recovery suite passed. A combined network/recovery invocation exposed an existing shared-test database isolation collision (`MultipleResultsFound`); each affected suite passes independently. Railway deployment `40d5dbf0-0a76-4d1a-a403-6c0ace86b142` completed, and live health returned `status: ok` with version `cci-load-manifest-2026.10.15.1`.
- Rollback: restore both files from `.backups/20261015T222208Z/` and redeploy. No database schema or data migration is involved.


## 2026-10-17 — Approved CCI aircraft exchange
Added aircraft_exchange.py, flight-scoped pairing/download, authenticated packet/update API, shared release acceptance audit, aircraft state/reports and dated OOOI in Leg.data JSON; source metadata/load/fuel in ReleaseCache payload. Changed server.py/security.py/simbrief_ofp.py. Backups: /Users/tobygibbons/Downloads/fos-backend/.backups/20261017-015624-aircraft-exchange-approved. Tests: isolated exchange fixtures plus complete candidate application smoke test; live production round trip pending. No schema changes or database migration. Deployment separate. Setup and rollback: docs/CCI-AIRCRAFT-EXCHANGE.md.

### Existing release pairing
Pairing verifies cached OFP generation, flight/route/date and source revision to attach bridge metadata without regenerating paperwork. Existing eFlight Plan acceptance imports only with FFD and a signature after that OFP generation. Seven isolated exchange/metadata tests passed. Backup: /Users/tobygibbons/Downloads/fos-backend/.backups/20261017-020236-existing-release-pairing.

### 2026-10-17 — Bridge deployed
Verified cci-bridge-2026.10.17.3 production health, authenticated pairing, CCI W/B/planned fuel initialization into plugin and measured-state return. Existing release preserved. No physical aircraft load, fabricated signature or fabricated OOOI. Aircraft telemetry paused for user A330 N1 testing. Setup/rollback: docs/CCI-AIRCRAFT-EXCHANGE.md and DEPLOYMENT.md.

## 2026-10-17 File-free WebACARS login
Authenticated CCI form and single-use PKCE code replace per-flight file transfer. Numeric/username identifiers resolve to canonical SimBrief ID; exact flight/date/release required. Existing device credentials remain valid. Changed aircraft_exchange.py, security.py, server.py; backups .backups/20261017-023424-single-login. Isolated exchange/proof/replay tests pass. No database migration. Rollback: restore these backups and prior release.

## 2026-10-17 Approved persistent device login
Human explicitly approved 90-day device access for matching owned flights. Route + SimBrief ID/username login; scoped per-flight keys; revocation; no automatic FFD. 18 backend tests passed. Backups /Users/tobygibbons/Downloads/fos-backend/.backups/20261017-222851-device-approved. No DB schema migration.


## 2026-10-18 — MobileCCI document columns
- MASTERLOG.py: place component fuel in the same six-character slot as summary fuel so TIME/DIST align; reserve blank TIME slot for distance-only rows.
- tps_layout.py (backend and PythonPlugins copy): add explicit spacing between PRES ALT and FLT/DTE.
- Backups: .backups/20261018T173949/ (backend files); PythonPlugins copy saved there as plugin_tps_layout.py.
- Validation: Python syntax and column-position checks; existing documents need regeneration. Rollback by restoring these backups.


## 2026-10-18 — Restore Overview controls
- Removed Aircraft connection and Sync documents rows from Overview. Existing top-right reload now synchronizes SimBrief flight data and rebuilds release documents in place, with duplicate-click protection.
- Affected: server.py. Backups: .backups/20261018T174340/.
- Validation: Python syntax; targeted JavaScript sync checks. Live UI not yet verified. Restore backup to roll back.


## 2026-10-18 — Overview correction deployed
- Railway deployment 9bc212db-ef25-4564-abc0-a3864f5b7e29: complete and healthy. Initial attempt a7c53fdd-e013-477d-bd1f-44a8053027da crashed because startup configuration was omitted; corrected package includes railway.json and Procfile. Version cci-overview-2026.10.18.2.
- Removed Overview Aircraft connection and Sync documents rows; reload synchronizes flight and release documents. Includes TIME/DIST and TPS header spacing fixes.
- Candidate startup and targeted JavaScript checks passed. Public health verified; authenticated iPad UI not exercised. No database migration.
- Rollback deployment: 5ae1d7f5-6e72-4dad-886a-bf3cb9b77462. Deployment package: /tmp/cci-overview-deploy-20261018. Documentation backup: .backups/20261018T174807-deployment/ .


## 2026-10-19 — MD80 authoritative master TPS and loading
- Added md80_master.py/md80_balance.py and portable regression fixture/test (new files, no prior version). MASTERLOG, write_tps_section and aim_cg now derive TOW CG and loading instructions from one stable plan. Aircraft exchange serves only the packet cached with that release; old MD80 caches require Sync. server.py caches extracted master TPS text and refuses public unauthenticated MD80 target generation.
- Native WebACARS/Rotate receiver consumes exact instructions instead of locally choosing a target; related plugin source is maintained in PythonPlugins. README/DEPLOYMENT describe Sync/INIT/reload workflow.
- Validation: 29 existing backend regressions plus 2 master-plan/TPS consistency tests pass; 76 frontend tests and 19 native Rotate/master tests pass. Full live aircraft loading remains unverified for the new master packet.
- Backups: /Users/tobygibbons/Downloads/fos-backend/.backups/20261019-164926-md80-master. Other working edits preserved. Rollback requires restoring backed-up backend files and matching prior plugin/UI; no database schema migration. Old cached releases must not receive recomputed replacement targets.


## 2026-10-19 — Approved MD80 master deployment verified
User explicitly approved the prepared CCI backend source upload to the existing Railway production service. Deployment d8fc003b-9bff-456b-80dc-bb96329d1915 serves /health HTTP 200 with version cci-md80-master-2026.10.19.1. Initial package omitted the existing deployment entry-point config and failed with main-module startup errors; corrected package explicitly starts gunicorn server:app and requires /health success. railway.json now records the deployed Railpack configuration and health check; prior config/docs backed up under /Users/tobygibbons/Downloads/fos-backend/.backups/20261019-171105-deployment. No schema migration. Deployment verification does not validate live aircraft loading; plugin reload and CCI Sync/INIT are still required.

## 2026-10-25 — Pairing entry and OOOI events
- Purpose: add pasted PBS import, protect existing trips from unrecognized imports, and extend actual flight events to OFF/ON with chronological validation and status in HI117.
- Files: server.py, README.md, CHANGELOG.md; prior contents: `.backups/20261025T160647/` preserving relative paths. No schema changes.
- Validation: pending focused regression checks below.
- Limits: NACCloseout return format not supplied; automatic packet scanning and standalone SimBrief duty/MOT remain outstanding. Roll back by restoring these local backups.

- Launcher clarification: upload_pairings.command now defaults to upload only; option 2 retains deploy-and-upload. Launcher/README/changelog backed up under `.backups/20261025T161000/`.
- Validation: 4 focused unittest checks passed (existing HI117 plus new OOOI status/order and invalid PBS preservation); server.py compiles. New tests/test_oooi_events.py has no pre-creation backup; correction backup at `.backups/20261025T160800/tests/test_oooi_events.py`. No live deployment or UI browser verification performed.

## 2026-10-25 - Preserve published master schedule clocks

- pairing_engine.py now reads published arrival as well as departure, anchors UTC across midnight, and preserves schedule elapsed time through search and replay. Published block remains separate for flight-time limits/credit. Missing arrival fails explicitly.
- Added tests/test_master_schedule_times.py (new; no prior backup) for published clocks, 30-minute turn, block preservation, next-day rollover and missing arrival. Three tests passed; no pairing search/build run.
- README.md records source authority and regeneration limits. Backups of existing changed files: .backups/20261025T203248908628Z/. Restore from that directory to roll back; remove the new test if rolling back. Existing imports and route CSV unchanged. FOS CSV currently differs from the supplied sample, so code changes alone do not synchronize source data. No deployment performed.

Deployment follow-up:721d7d60-d85b-412c-98f3-b7e8c375dd45 reached SUCCESS. Public health verified status ok/version cci-linked-emp-2026.10.25.1. Six isolated staged identity tests and staged app health passed. Local WebACARS restarted separately; browser fixture verification confirmed no SimBrief field and explicit EMP/FFD requirement. No production flight acceptance, aircraft load, schema migration or print job performed.

## 2026-10-26 — A330 W/B packet availability

Added A333 to the existing Airbus ZFWCG packet family and allowed A333/A339 planned ZFW up to500000lb in packet transport, preserving the300000lb default for other models. These are input bounds, not certified aircraft CG/weight envelopes; native loading still validates the aircraft. Exchange now returns loadError when packet generation fails instead of silently returning null alone. Existing CCI release identity and ownership remain enforced. No schema/database changes. Backup: .backups/20261026-161526-a330-wb. New tests/test_a330_load_packet.py has no prior version. Validation pending.

Deployment verified:53de292b-774d-4a0d-a63d-cfac757ba6e9 SUCCESS; public health version cci-a330-wb-2026.10.26.1.18 focused backend checks passed (4 A330 authenticated exchange/limits,3 loadplan,6 linked identity,5 aim-CG), plus staged4 A330 checks/startup. Read-only live authenticated A333 flight1378 KRDU–KPHL packet now contains ZFWCG30.6%, plannedZFW364838lb and complete planned/actual WBD; loadError is null. Feeding this exact packet through WebACARS INIT yields loadReady=true/sourceCCI. No aircraft load, saved-document regeneration, release acceptance, print or database migration performed. Existing saved TPS may need Sync for document changes; actual A330 loading remains unverified. Cleanstage:/private/tmp/fos-a330-wb-deploy; rollback721d7d60-d85b-412c-98f3-b7e8c375dd45.

## 2026-10-27 - Deploy PDF zoom

Prepared cci-pdf-zoom-2026.10.27.1 for existing mobilefos production service. New clean package /private/tmp/fos-pdf-zoom-deploy copies the last verified A330 package, overlaying server.py and release marker only; included source is identical to that package except for this chat's PDF zoom changes. No database/schema or account mutations. Rollback deployment: 53de292b-774d-4a0d-a63d-cfac757ba6e9. Prior marker/documentation: .backups/20261027T113130199726Z/. New temporary package has no prior version. Template JS, release-sync regression and zoom-control checks passed locally; staged checks and deployment verification pending. Physical pinch gesture remains untested.

Deployment verified: ee58c187-1a22-42e6-b840-bb9afca6533c SUCCESS; public /health returned status ok and version cci-pdf-zoom-2026.10.27.1. Staged template JavaScript checks passed. Physical touch gesture remains unverified. Validation-log prior versions: .backups/20261027T113514823501Z/.

## 2026-10-27 - PDF-only pinch zoom correction

Removed the manual zoom toolbar and added PDF-scoped two-finger pinch handling with focal-point preservation, fit-width minimum and 4x fit-width maximum. Touch/gesture cancellation prevents app-wide browser zoom when pinching the PDF; Ctrl+wheel trackpad gestures use the same document scaling. Existing canvases resize during the gesture and rerender on release. New documents reset to fit width.

Affected files: server.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md. Previous versions: .backups/20261027T114124105426Z/. Restore those files or redeploy 53de292b-774d-4a0d-a63d-cfac757ba6e9 to roll back to the release before zoom changes. No database/schema changes. Validation and corrected deployment pending; physical touch-device behavior remains unverified.

Validation: template JavaScript checks, release-sync regression and new tests/pdf_pinch.cjs passed. The new test has no prior version; it covers gesture cancellation, focal-point inputs, single-finger scrolling, trackpad pinch, document-switch cancellation, resize preview, rerender on release and zoom bounds using simulated events/geometry. Added to scripts/check_all.py; source/docs prior versions at .backups/20261027T114214444595Z/. Physical iOS/Android gesture behavior is not verified.

Corrected package /private/tmp/fos-pdf-pinch-deploy deployed as 5222ae44-7617-46d8-ac3b-66d8857689b6: Railway SUCCESS. Staged template JS and PDF pinch/render tests passed. Production health/version validation recorded with rollout. No authenticated touch-device gesture was exercised. Documentation prior versions: .backups/20261027T114425965735Z/.

## 2026-10-27 - Keep unsigned-flight banner out of PDF zoom

Inspected the PDF pinch listeners: they were attached only to pdf-pages, so a gesture starting on the unsigned banner escaped to browser page zoom. Moved capture-phase gesture handling to the entire pdf-view, including banner and toolbar, with native pinch disabled by viewer touch-action. All three Safari gesture events are canceled; two-finger touch events also block native zoom during loading. PDF scaling still changes only pdf-slot widths.

Affected files: server.py, tests/pdf_pinch.cjs, README.md, CHANGELOG.md, DEPLOYMENT.md, .release-version. Prior versions: .backups/20261027T115146319760Z/. Restore these files or redeploy 5222ae44-7617-46d8-ac3b-66d8857689b6 to roll back this fix. No database/schema changes. Validation and deployment pending; physical-device gestures remain unverified.

Banner correction verified: local/staged template JS and PDF pinch/render checks passed; release-sync regression passed locally. New clean package /private/tmp/fos-pdf-pinch-banner-deploy (no previous version) deployed as fa4f0def-7613-4f84-a02b-224e6099468d SUCCESS. Public /health returned status ok and cci-pdf-pinch-2026.10.27.3. Tests simulate banner-origin gestures and capture-phase listeners; physical device behavior remains unverified. Documentation backup: .backups/20261027T115529193982Z/.

## 2026-10-27 — ACARS-to-CCI FFD

Aircraft acceptance packets explicitly sourced from ACARS now update CCI fit_for_duty, signed-at/by, first FFD time and an audit packet (direction ACARS → CCI, EMP, revision, release token, receipt). Existing eFlightPlan signatures remain unchanged; no handwriting image is synthesized. CCI's own signature remains a CCI attestation and does not sign ACARS. Exact flight/account/release/fit validators and idempotent repeat handling remain enforced.

Affected files: aircraft_exchange.py and new tests/test_acars_ffd.py; release marker and workflow docs. Backup: .backups/20261027T120139Z-oneway-ffd. No schema migration or existing-flight backfill. Existing accepted flights must be explicitly signed through ACARS to get the new provenance and visible CCI update. Tests: 3 authenticated/reducer checks plus 6 linked-ID regressions passed in the clean stage; startup/health passed. Local WebACARS 120 JavaScript checks passed. Production signing was not exercised. Stage /private/tmp/fos-oneway-ffd-deploy uses the successful cci-pdf-pinch-2026.10.27.3 package with only this receiver/test/marker change. Rollback fa4f0def-7613-4f84-a02b-224e6099468d.

Deployment verified: e39f65ca-2a5a-4c40-90fb-914761eb9821 SUCCESS. Public health confirms cci-acars-ffd-2026.10.27.1. The flight-signing POST was tested only with an isolated test database; no signature, release acceptance or flight-state backfill was submitted to production. Previous production flight attestations are retained.

Deployment verified: 1752f671-04bb-4f73-acfb-9d3d792e1d2a completed; public /health returned status ok and cci-ios-style-2026.10.27.1. Live overview.css, network.js, station_clocks.js, csrf.js and all three app icons match local bytes; icons were intentionally unchanged in this styling release. Live login includes stylesheet v8 and the auth layout. PDF pinch and release-sync regressions passed. Full authenticated-screen and physical-device visual review remains unverified. Final record backups: .backups/20261027T124422547362Z/ and the latest timestamped CHANGELOG.md/DEPLOYMENT.md snapshots.

## 2026-10-27 - Deploy ACARS OOOI display integration

Prepared cci-acars-oooi-2026.10.27.1 from verified iOS styling package, overlaying server.py, aircraft_exchange.py, marker and focused tests. Pre-fix server matches that package. Stage: /private/tmp/fos-acars-oooi-deploy (new directory, no prior backup). Backup: .backups/20261027T173602Z-oooi-deploy/. No schema change, migration or live flight mutation. Rollback: 1752f671-04bb-4f73-acfb-9d3d792e1d2a. Local 8 focused tests, station-clock checks and template JS passed; staged validation and deployment pending. Existing aircraft-only events are not backfilled.

Deployment verified: 856f1e12-0f08-46f8-a376-9b1bd41ef00f SUCCESS; public /health returned status ok and cci-acars-oooi-2026.10.27.1. Exact staged eight focused regression tests and template JS checks passed. Backups for this record update: .backups/20261027T173832Z-oooi-deployed/. Live authenticated OOOI receipt and physical-device UI remain unverified; no production flight data was written during verification. Reload open CCI pages to activate polling. Existing stored aircraft-only events remain unchanged until a subsequent OOOI packet publishes the aircraft timeline. Rollback: 1752f671-04bb-4f73-acfb-9d3d792e1d2a.

## 2026-10-27 - FFD live refresh and CFM56-5 fallback rollout

Version cci-ffd-cfm-2026.10.27.1. FFD status/signer/time now rides existing authenticated polling and updates signed row/banner and open release permission. CFM56-5 aliases retain exact tables; absent variants use aircraft-specific CFM reference with starred approximate values and substitute note. Saved TPS needs regeneration. No schema migration or production flight mutation. Local 44 focused tests passed plus 14 render/related checks (includes repeated helper tests), FFD JavaScript test, release-sync and template syntax checks. One broader table-inventory assertion fails because it omits existing A339 Trent table; reproduced identically against prior SPEEDOTHER.py. No table inventory was changed. Backups: .backups/20261027T194459Z-ffd-cfm-deploy/ plus .backups/20261027T194341Z-ffd-cfm/. New regression files have no prior version. Stage /private/tmp/fos-ffd-cfm-deploy is new, based on verified OOOI package; overlays only server.py, SPEEDOTHER.py, thrust_fallback.py, write_tps_section.py, marker and focused tests. Rollback 856f1e12-0f08-46f8-a376-9b1bd41ef00f. Deployment pending.

Exact stage validation: 20 core FFD/CFM/OOOI/history checks passed after including the missing test_thrust_fallback.py in the package; the initial staged invocation failed only because that test file was absent. Render checks and template JS passed in the stage; live FFD JavaScript test passed. New tests: tests/test_cfm_tps_fallback.py, tests/test_ffd_poll.py, tests/test_cfm_fallback_render.py, tests/ffd_live.cjs. Documentation snapshot: .backups/20261027T194559Z-ffd-cfm-validation/.

Deployment verified: 69149344-2f51-4431-9508-5a0c042f49e3 SUCCESS. Public /health confirms status ok and exact cci-ffd-cfm-2026.10.27.1. Record backups: .backups/20261027T194808Z-ffd-cfm-deployed/. Reload CCI once for FFD polling; regenerate saved TPS for alias/fallback changes. Live authenticated FFD UI and regenerated production TPS were not exercised; receipt-to-poll and rendered fallback behavior verified with isolated tests. No production signatures, flight data or saved releases were changed. Rollback 856f1e12-0f08-46f8-a376-9b1bd41ef00f.


## 2026-10-28 — Structured takeoff performance in aircraft JSON

- Purpose: export final TPS speeds plus original SimBrief takeoff speeds and
  available takeoff inputs/results with the cached release. Additive
  `takeoff_performance` includes flight/release/revision identity, runway rows,
  invalid reasons, candidate configurations, trim/CG, thrust, supplementary
  speeds, conditions/weights, airport altitudes, source takeoff trees and TPS text.
- Changed: `write_tps_section.py`, `MASTERLOG_JetPlan.py`, `release_engine.py`,
  `server.py`, `aircraft_exchange.py`, `README.md`, `CHANGELOG.md`.
  New: `takeoff_payload.py`, `tests/test_takeoff_payload.py` (no prior versions
  before creation). Context-local collection runs under the generation lock.
- Backups: `.backups/20261028T181240201064Z/` preserves pre-change existing files;
  `.backups/20261028T181351533042Z/` and
  `.backups/20261028T181408801463Z/` hold subsequent touched-file snapshots
  and the JetPlan pre-change backup. Backups remain local and ignored by Git.
- Validation: unittest discovery passed 16 export/renderer/scope checks,
  13 TPS regression checks, and 3 ACARS FFD checks. Python compilation passed
  for the new module and changed Python integration files. Pytest is absent;
  tests were run with unittest. Hawaiian test discovery found no unittest cases.
- Limitations: live authenticated polling and live SimBrief release generation
  were not exercised. Existing cached releases require regeneration; source
  availability varies by aircraft; advisory-only TPS returns have no structured
  object. Source leaf strings/display units are preserved, not inferred.
- Rollback: restore changed files from their local snapshots, remove the new
  module/test, and regenerate affected release caches. No schema migration.


## 2026-10-28 — Accessible release regeneration

- Added a visible Generate / Regenerate Release button in flight Overview >
  Preflight Docs, opening the existing confirmation screen. On entry that
  screen reads the cached release to expose the regeneration control.
- Changed `server.py`, `README.md`, `CHANGELOG.md`; pre-edit snapshots are in
  the latest timestamped `.backups/` directory, retaining two prior versions.
- Validation: Python compilation and focused source assertions passed for the
  overview entry and cached-only initialization. Browser interaction untested.
- Rollback: restore these files from their pre-edit snapshots. Local change;
  requires deployment/restart to appear in a running production instance.


## 2026-10-28 — Release action one level below Overview

- Moved Generate / Regenerate Release from Overview into All Commands, reached
  from Preflight Docs. Changed `server.py`, `README.md`, `CHANGELOG.md`.
- Backups: latest timestamped `.backups/` snapshots preserve pre-edit contents;
  two prior versions retained per file. Restore those snapshots to roll back.
- Validation: Python compilation and source assertions passed: action occurs
  once in All Commands and is absent from Overview. Browser interaction untested.


## 2026-10-28 — Production takeoff-packet deployment

- Prepared version `cci-dispatch-2026.10.28.2` from a Git archive plus the
  existing deployment-launcher overlays, structured-takeoff module, current
  performance dependencies/data, and Railway configuration. No local databases,
  backup files, or credentials included. Changed `.release-version` and this log;
  backups: `.backups/20261028T182033534232Z/`.
- Validation: staged application import and in-memory `/health` returned OK
  with the new version. Focused takeoff/TPS checks passed earlier in this chat.
- Deployment `f3d6ff31-fec4-4d2f-ae83-2fec039025d5` completed successfully.
  Production `/health` returned OK and version `cci-dispatch-2026.10.28.2`;
  served overview.css, network.js, station_clocks.js and csrf.js hashes matched
  the package. Authenticated flight UI/live TPS regeneration were not exercised.
- No database migration requested. Rollback: redeploy prior successful Railway
  deployment `135e19f8-6f00-4c3c-a0f0-b6060eb75875`; restore local snapshots
  if needed. Completion-log pre-edit contents are in the latest `.backups/` snapshot.


## 2026-10-28 — DECS Packet viewer and download

- Added All Commands > DECS Packet with release/revision, recorded CCI and
  aircraft timestamps, acceptance, takeoff availability, state/report/OOOI
  summaries, safe full-JSON display, refresh and full-packet download.
- Added owner-only signed-in GET `/fos/<leg_id>/decs-packet`, sharing the
  existing WebACARS serializer (including documents); added `sync` timestamps
  to that serializer. No write protocol or database schema changes.
- Changed: `aircraft_exchange.py`, `server.py`, `scripts/check_all.py`,
  `README.md`, `CHANGELOG.md`. New tests: `tests/test_decs_packet.py` and
  `tests/decs_packet.cjs`; no prior versions before creation.
- Backups: `.backups/20261028T182726244267Z/`,
  `.backups/20261028T182807916097Z/`, `.backups/20261028T182815556281Z/`
  and the latest scripts/check_all.py snapshot. Two prior versions retained.
- Validation: 3 ownership/serializer/download/missing-release tests passed;
  existing OOOI (1) and FFD (3) checks passed. Embedded-template JavaScript
  validation passed; Node viewer checks passed for rendering, safe text output,
  missing-data labels and stale content cleanup after errors.
- Limitations: manual refresh; timestamps describe recorded updates, not live
  device connectivity. Browser visual validation and production deployment not
  performed for this change. Rollback: restore touched files from backups and
  remove new test files. No migration.


## 2026-10-28 — Deploy DECS Packet view

- Bumped `.release-version` to `cci-dispatch-2026.10.28.3`. Built on the previous
  validated deployment package with current server, aircraft exchange and docs.
  Pre-edit backups: `.backups/20261028T183006813151Z/`.
- Validation: staged application startup and `/health` passed with .3;
  anonymous DECS packet access was blocked. Focused API/UI tests passed earlier.
- Production deployment `84a66dbf-811a-4b6b-9ccc-7646e8ae685e` completed.
  Live `/health` returned OK and version `cci-dispatch-2026.10.28.3`.
  Authenticated live-page visual inspection was not performed.
  Rollback target: prior successful deployment
  `f3d6ff31-fec4-4d2f-ae83-2fec039025d5`. No schema migration.


## 2026-10-28 — Compact takeoffData contract

- Replaced public `takeoff_performance` dump with the requested camelCase
  `takeoffData` contract, grouping configurations by runway/intersection,
  numeric speeds/weights/revision, parsed trim, FLEX and MSL altitudes.
  Preserve original speeds in `simbriefSpeeds` and `simbriefRunways`.
- Existing cached packets convert on read with release-token/revision checks;
  no migration. Stop capturing accidental full-release `atis_text` for new
  exports. Full shared DECS Packet sections remain present.
- Changed: `takeoff_payload.py`, `aircraft_exchange.py`, `server.py`,
  `tests/test_decs_packet.py`, `tests/decs_packet.cjs`, `README.md`, this log,
  and `.release-version` (deployment version). New `tests/test_takeoff_contract.py`
  has no previous version. Backups: `.backups/20261028T183603915284Z/` and
  the latest takeoff_payload.py snapshot; two prior versions retained.
- Validation: 3 contract tests and 3 packet-access/serializer tests passed;
  Node packet viewer and template JavaScript validation passed. Converting the
  supplied local packet reduced its JSON from 196841 to 15834 bytes, preserving
  separate final/SimBrief speeds. Clean local copy: `/tmp/DECS-packet-362-clean.json`.
- MSL conversion requires known elevation; missing values stay null. Existing
  consumers of the old public field must adopt `takeoffData`. Rollback via
  local backups or prior Railway deployment. Production deployment pending.


## 2026-10-28 — Preserve DECS calculation detail

- User clarification: keep calculation detail; omit only the accidental entire
  release under `calculated.atis_text`. Public `takeoffData` retains `calculated`
  and original `simbrief` fields alongside the normalized runway contract.
- Changed `takeoff_payload.py`, `tests/test_takeoff_contract.py`, `README.md`,
  `.release-version` (.5), and this log. Backups:
  `.backups/20261028T183813681525Z/`. No new files or database changes.
- Validation: contract, serializer/access and viewer tests rerun below; staged
  startup/production health to be verified. Rollback to prior Railway release
  or restore local backups. This supersedes removing calculation detail above.

- Deployment result: corrected version `cci-dispatch-2026.10.28.5`, Railway
  `7dee1b27-e70b-41b2-b7bf-48d27e352cbf`, completed successfully; production
  `/health` returned OK with .5. Contract/access/viewer tests and staged startup
  passed. Prior intermediate .4 deployment also completed and was superseded
  by .5. Existing caches convert on read; authenticated live download untested.


## 2026-10-28 — DECS XML display and download

- Added readable UTF-8 `DECSPacket` XML for the packet viewer and default
  download. Retains calculation/shared-state data; document content is replaced
  by availability metadata. WebACARS JSON write/read protocol unchanged.
- Changed `aircraft_exchange.py`, `server.py`, `tests/test_decs_packet.py`,
  `tests/decs_packet.cjs`, `README.md`, `.release-version` (.6), and this log.
  New `decs_xml.py` has no prior version. Pre-edit snapshots:
  `.backups/20261028T184309713108Z/` and latest touched-file backup directories.
- Validation: API/access/XML download tests and Node viewer checks run; XML
  escapes text, preserves arrays and nils, and omits binary document content.
  Embedded JS validation run. Deployment and final health verification pending.
- Limitations: XML is the user export format; WebACARS remains JSON-compatible.
  Explicit `format=json` remains available. No schema migration. Rollback via
  prior Railway deployment or local snapshots.

- XML deployment `1744eecc-dbfd-4036-8743-edb421911f36` completed as
  `cci-dispatch-2026.10.28.6`. Four API/access/XML tests, Node viewer checks,
  template JavaScript validation and staged startup passed. Supplied packet
  converted to valid XML in `/tmp/DECS-packet-362.xml`, without PDF blobs.
  Live authenticated visual inspection not performed.


## 2026-10-28 — Preserve issued DECS packets through actual-time updates

- Live owner DECS page for leg 362 showed no cached CCI release, while aircraft
  state/reports/OOOI existed. Inspected `_refresh_turn_estimates`: it deleted
  cached release data when actual-time projection fields changed, including
  completed flights. Fixed completed-flight and actual-OUT projection paths to
  preserve issued release/takeoff data; predeparture planned invalidation stays.
- Changed `server.py`, `tests/test_turn_integration.py`, `README.md`,
  `.release-version` (.7) and this log. Backups:
  `.backups/20261028T221956829143Z/`. No schema change or data migration.
- Validation: actual-OUT/completion retention regression added; turn integration
  checks run. Deployment health and live regeneration verification pending.
  Existing erased release cannot be recreated from aircraft telemetry; requires
  matching-flight release regeneration. Rollback via local snapshots or prior
  Railway deployment. Production database/SSH diagnosis unavailable; browser
  owner view used to verify missing cache instead.

- Result: six turn integration tests passed, including issued-packet retention
  through actual OUT and completion; template JavaScript check passed.
  Deployment `8f26a336-5245-47ca-9199-108dbec4f606` completed; live health OK
  on `cci-dispatch-2026.10.28.7`. Regenerated leg 362 using its signed-in CCI
  page, then reopened DECS Packet: Revision 1, Takeoff performance Included,
  aircraft state Received, two reports, all four OOOI events. The previously
  missing release now survives the subsequent full-page timing refresh.
  Direct WebACARS uplink execution was not exercised.

## 2026-11-03 — Release-bound CCI FMC uplink snapshot

- Add `fmc_uplink.py` and `tests/test_fmc_uplink.py` (new files; no prior version).
- Update `server.py`, `aircraft_exchange.py`, `tests/test_decs_packet.py`,
  `README.md` and this log. Backups: `.backups/fmc-uplink-20261103T143612675165Z/`.
- Cache route/PERF/wind data from the checked release snapshot, expose in JSON/XML
  only when flight and release identity match. Missing data stays unavailable.
- No schema migration, production deployment, regenerated release or aircraft
  integration. Rollback: restore these snapshots and remove the two new files.
- Validation: pending targeted tests.

- Scope refinement: explicit flight number and TAKEOFF REF from validated CCI TPS;
  added planned takeoff weight/taxi fuel and isolated optional snapshot failures
  from existing takeoff release generation. Follow-up backups: `.backups/fmc-uplink-refine-20261103T143724269900Z/`.
- Targeted validation before refinement: 3 snapshot, 7 packet and 5 release/loadplan
  tests passed. Refined tests pending. Deployment/MAX integration still pending.

- Final validation: all 15 targeted tests passed (3 snapshot/parser, 7 authenticated
  JSON/XML packet, 5 release/loadplan); Python AST checks passed. Restored older
  packet behavior for unavailable data; no live release or FMC execution claimed.
- Excluded `.backups/` from Git via `.gitignore`; prior contents and this log
  saved under `.backups/fmc-uplink-validation-20261103T143759288057Z/`. No unrelated changes reverted.
- Remaining: deploy backend, regenerate the intended CCI release, then implement
  and simulator-test the MAX's five request/load paths and pilot EXEC behavior.

## 2026-11-03 — Simulator 737 TPS flap selection

- Restored the previous dry-runway screening and NG schedule substitution for eligible flaps 5 rows, including the NG-based B38M, in b737_speed_policy.py and restored corresponding tests in tests/test_b737_flap_selection.py. The separate complete-result policy remains available.
- Prior versions saved in .backups/20261104T014239Z-restore-flap-selection. Restore these files to roll back.

## 2026-11-07 — CCI Cabin Zone Report
- Added `cabin_zone_report.py`, `tests/test_cabin_zone_report.py`, and supplied Embassy/Cardinal images in `assets/operator-logos/` (new files; no prior backups).
- Updated `server.py` to cache CZR with the validated release and expose viewing, bookmarking, restoring and refreshing alongside WBD. Existing cached releases need regeneration.
- Report uses OFP total passengers inclusive of children; three equal planned zones with children capped at floor(10% of each zone). Counts are planning allocations, not a seat manifest. Operator logo is top right opposite the aircraft / WB heading. Other operators show their name.
- Updated `README.md` with workflow and limitations. Original existing files backed up in `.backups/20261107-cabin-zone/`; report revisions in `.backups/20261107-cabin-zone-logo-right/` and `.backups/20261107-cabin-zone-header/`.
- Validation: eight cabin/loadplan tests passed; Python compilation passed. Final header adjustment checked by rerunning cabin tests. Live CCI generation and visual rendering not verified (local PDF renderer unavailable). Roll back changed existing files from backups and remove the newly created files to revert; no schema changes.

### Cabin report handwriting and deployment submission
- Changed filled values to embedded, freely licensed Caveat in blue with slight rotation; labels remain printed. Added `assets/fonts/caveat/Caveat.ttf` and `OFL.txt` (new files). Updated PDF text assertion for separate label/value drawing.
- Source/test backups: `.backups/20261107-cabin-pen/`; documentation backups: `.backups/20261107-cabin-deploy-record/`.
- Eight cabin/loadplan tests passed and isolated package startup/health passed. Embassy PDF rendered with Poppler and visually checked: logo opposite E175 / WB, readable blue values, no overlap.
- Submitted isolated package `/private/tmp/cci-cabin-zone-20261107` based on current live package, overlaying only this change. Deployment ID: `cd291b1f-5bf4-4b3f-8fc1-76f8fe776ceb`. Upload accepted; completion/public version not verified because automatic approval review could not run the status check due to account usage limit. No database migration or flight regeneration performed. Rollback deployment: `b48bb091-7023-4bc6-a6d0-0abdc52ba4ed`.

### Restored supplied cabin form
- Replaced the redesigned layout with the exact supplied transparent form as a full-page background (`assets/forms/cabin-zone-original.png`, new file), preserving printed labels, borders and entry lines. Operator logo sits opposite original E170/175 Weight and Balance heading. Blue Caveat values overlay the original blanks.
- ADULTS values exclude CHILDREN; both columns sum to the OFP inclusive passenger total. Children remain floor(10% of each zone). Missing infant/baggage inputs show dashes, not fabricated zeros; available baggage inputs use an equal planned forward/aft split and kg conversion where needed.
- Changed `cabin_zone_report.py` and its tests; backups in `.backups/20261107-restore-original-form/`. Three focused tests passed; filled original form rendered with Poppler for visual review. Correction has not been deployed; previous deployment completion remains unverified due to approval-review usage limit. Restore these backups to roll back.

### Half-letter cabin report
- Changed `cabin_zone_report.py` to true half-letter (396 × 612 pt / 5.5 × 8.5 inches), fitting the exact original form proportionally without cropping. Enlarged handwritten entries from 18 to 24 source points (about 15.5 points on the printed half-letter page).
- Added page-size regression assertion in `tests/test_cabin_zone_report.py`; all three focused tests passed. Poppler preview visually checked for alignment and legibility. Backups: `.backups/20261107-cabin-half-letter/`. Local only; deployment remains pending. Restore backup files to revert.

### Variable bag counts tied to SimBrief cargo
- Updated `cabin_zone_report.py`: simulate stable per-flight bag counts using 25–40 lb per bag; derive total and FWD/AFT weights from the same identity, ±3% variation, rounding and split as the existing closeout policy. FWD + AFT equals varied SimBrief cargo exactly; kg converted to lb. Counts do not reroll when reopened. Missing cargo displays dashes. This supersedes the previous use of bag_weight and equal baggage split.
- Updated README and tests; backups `.backups/20261107-cabin-baggage/`. Four focused tests passed, including exact comparison against existing closeout packet for zero/small/normal cargo in lb and kg, conservation and repeatability. No schema changes. Local only; deployment pending. Restore backups to revert.

### Corrected cabin report deployed
- Deployed isolated package `/private/tmp/cci-cabin-original-20261107`, based on the previously verified cabin deployment and overlaying only corrected report, original form asset, tests and release marker. Version `cci-cabin-original-2026.11.07.2`; deployment `dcb2d7d1-ffb0-47a0-af31-3fd6f15da338` reports SUCCESS. Public health confirms status ok and exact version.
- Four focused tests passed inside stage, staged startup/health passed, final populated half-letter PDF visually reviewed with baggage entries. Authenticated production report generation was not exercised; existing releases require regeneration. No schema changes or saved flight mutations. Documentation backups `.backups/20261107-cabin-final-deploy/`. Rollback: `cd291b1f-5bf4-4b3f-8fc1-76f8fe776ceb` (previous redesigned form), or `b48bb091-7023-4bc6-a6d0-0abdc52ba4ed` (before cabin report).


## 2026-11-07 - E170/E175 TLR high-row support

E170/E175 TPS now uses requested weight without adding a second 1,000 lb
headroom allowance. PTOW/PLUS table rows remain available for interpolation.
Other aircraft retain their existing allowance. Changed calm_wind_tlr.py and
write_tps_section.py; backups: .backups/20261107T224249-ejet-tlr-high-rows/.
Validated both modules compile; direct E170/E175/alias and unchanged-default
allowance checks passed. New test cases are in tests/test_ejet_tlr_allowance.py
(new file; no prior version). No Railway deployment performed. Restore the
backed-up files to roll back, preserving subsequent edits.

### 2026-11-08 — CZR controls, Cardinal logo and opening zoom

- Updated `server.py` to use the standard bookmark and eye icons for CZR and open the report at a whole-page zoom based on available viewer height and width. Pinch zoom remains available.
- Replaced `assets/operator-logos/RBD.png` with the supplied transparent Cardinal half-arc logo. Existing cached reports need release regeneration to use the new logo after deployment.
- Verified Python compilation, viewer JavaScript syntax, an exact logo file match, and four cabin report tests. Live viewer sizing has not been checked. Changes are local.
- Restore `server.py`, the previous logo, and this changelog from `.backups/20261109T005944Z-czr-icons-cardinal/` to revert all changes. The intermediate server version is in `.backups/20261109T010015Z-czr-fit-page/`.

### 2026-11-08 — Varied CZR child counts
- Updated `cabin_zone_report.py` to draw each zone's simulated child count independently from zero through floor(10% of zone passengers). Seeded by flight identity so reopening or regenerating the same flight keeps its counts. Children remain included in the passenger total.
- Updated `tests/test_cabin_zone_report.py` and README. Five report tests passed locally and in the staged package, and staged startup/health passed. Backups in `.backups/20261109T010110Z-czr-varied-children/`.
- Staged from the live baseline with the CZR icons, whole-page opening zoom and new Cardinal logo. The standard bundle check flagged a different local timetable. The isolated startup and report checks ran with the byte-identical production-baseline timetable to keep this deploy scoped to CZR.
- Deployed as `cci-czr-polish-2026.11.08.1`, Railway `c3fbfbe5-27cb-4ef1-8db5-9e77ec9eeed3`. Railway reported SUCCESS and public health confirmed the new version. Authenticated PDF generation and device sizing were not exercised. Regenerate an existing release for updated PDF content. Rollback `dcb2d7d1-ffb0-47a0-af31-3fd6f15da338`.
## 2026-11-27 — Publish MD-11 zero-fuel CG target

- The aircraft packet publishes the LOADPLAN ZFW MAC as the MD-11 CG target with basis ZFW. Older MD-11 releases without a ZFW value have no CG target. The existing takeoff CG field carries TOW MAC.
- Updated `loadplan_engine.py`, `server.py`, `write_tps_section.py`, `takeoff_payload.py`, `tests/test_loadplan.py`, `README.md`, and this changelog. Restore from `.backups/20261128T033830Z-md11-zfw-target/` to roll back. Regenerate older releases to capture the new target. No database migration.
- Isolated startup and six staged LOADPLAN tests passed, including matching the PDF with DECS JSON and XML. Updated bundle `/tmp/cci-md11-zfw-upload.gQmGky` is version `cci-md11-tps-2026.11.27.2`. Production deployment is pending.

## 2026-11-27 — Include the MD-11 loader aim CG in the paired packet

- New MD-11 releases store the LOADPLAN target in `loadPacket.aim_cg` with basis ZFW. This matches the planned ZFW CG in the TPS and DECS takeoff data.
- Updated `server.py`, `tests/test_loadplan.py`, `README.md`, and this changelog. Restore from `.backups/20261128T034658Z-md11-load-aim/` to roll back. Existing releases require regeneration.
- Staged startup and six LOADPLAN tests passed, including a bearer-authenticated aircraft packet request. Bundle `/tmp/cci-md11-aim-upload.zZiAJ0` is version `cci-md11-tps-2026.11.27.3`. Production deployment is pending.


## 2026-12-04 — Local source snapshot for GitHub

- Captured local application source, assets, and tests on a separate branch. Local backups, temporary output, working documents, pairing packs, workbook exports, and local release stamp were excluded. The original checkout, including its prior changelog, was preserved.
- Reviewed file scope and checked for common credential signatures. Runtime and deployment were not verified. The branch is a development snapshot, not a reproduction of the Railway release.
