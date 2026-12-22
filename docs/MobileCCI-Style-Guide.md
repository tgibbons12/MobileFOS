# MobileCCI UI style guide

The look of every signed-in MobileCCI screen. `static/cci-shell.css` implements it; change the two together. 1 px here is 1 pt on the reference iPad.

**Rule:** what a reference shot shows is matched. What no shot shows is built from the same parts.

## Sources

| Source | Shows | Used for |
|---|---|---|
| Photos of mobileCCI 2.x, iPad landscape 1194 x 834 | Open sequence, loading state, tab bar | Header, tab bar, flight page, cards, rows, colours |
| App Store shots, 12.9" iPad portrait 1024 x 1366 | Overview, Schedule, Messages | Those three screens, large titles, calendar, agenda |

Where the two disagree the photos win, because they are the newer version. That affects the tab bar: five centred items in a grey pill, not four with side labels.

## Toby's calls that override the shots

- Blue is `#0062e0` in light mode and `#0a84ff` in dark.
- Card dividers run the full width of the card.
- The top-right capsule holds more, reload and settings.
- Flight pills are small.
- No line above the tab bar.
- External Apps starts just below the tab bar in iPad landscape.
- The scheduled time appears under an estimate only when it differs. Gates never move.
- Send to SimBrief is three columns with no notes.
- No explanatory lines and no warnings for minor things.

## Colour

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | `#f4f4f5` | `#000000` | Pane behind cards, days outside the month |
| `--card` | `#ffffff` | `#1c1c1e` | Header, pill strip, tab bar, cards |
| `--value` | `#1c1c1e` | `#ffffff` | Text |
| `--label` | `#8e8e93` | `#8e8e93` | Secondary text, values in card headers |
| `--blue` | `#0062e0` | `#0a84ff` | Links, gates, selected items |
| `--cci-late` | `#cf2036` | `#ff5a5f` | Late times, message badge |
| `--cci-early` | `#1f8a34` | `#3ecf5e` | On-time and early times |
| `--cal-trip` | `#0c2745` | `#2f5d92` | Trip bar, agenda sequence header |
| `--cal-flown` | `#c3c3c3` | `#48484a` | Finished trip |

Dark values are a guess: no shot shows dark mode.

## Type

System font (SF Pro on iPad).

| Token | Size / weight | Use |
|---|---|---|
| Large title | 34 / 700 | Tab roots: Hi name, month, Messages, Docs, More |
| `--t-code` | 29 / 800 | Station codes on the flight card |
| `--t-title` | 20 / 600 | Header title, card title, shortcut, agenda date |
| `--t-time` | 20 / 700 | Estimated times, gates |
| `--t-row` | 19 / 400 | List rows, values in card headers |
| `--t-sub` | 17 / 400 | Dates, struck times, agenda, message boxes |
| `--t-small` | 15 / 400 | Durations, second lines |
| Calendar | 13 / 400, 13 / 700 | Dates; station or release time |
| Tab label | 11 / 700 | Tab bar |

## Layout

| Part | Size |
|---|---|
| Centred header | 58 high, back chevron left, title centred |
| Large-title header | 102 high: account icon and capsule above, title below |
| Tab bar | 66 high, items 81 apart, selected pill 95 x 54 |
| Left pane | 360 on flight and trip pages, 350 on Overview, 375 on Messages |
| Agenda pane | 360, right of the calendar |
| Reading column | 600 wide, centred (640 for Overview shortcuts) |
| Card inset | 20 in the flight pane, 16 elsewhere |
| Card padding | 16 |
| Gap between cards | 16, or 32 between groups in the flight pane |

Panes sit side by side from 768 px. Below that they stack, and Messages opens a message as its own page. From 768 to 1000 px the flight pane is 340 and the agenda 320.

## Parts

- **Card.** White, radius 12, shadow `0 1px 2px rgba(0,0,0,.20)`. No border. No shadow in dark mode.
- **Card header.** 56 high, title left, grey value right.
- **Row.** 56 high. Optional 22 px icon, label, grey value, chevron.
- **Summary row.** A card of its own with a grey value and a down chevron; opens in place.
- **Pills.** Radius 16 on a white strip with a hairline below. Selected is blue with white text. Used for flights, trip lists, pairing tabs, fleet and settings choices.
- **Actions.** Blue text rows inside a card. Red text for Drop Trip and Sign Out. One filled blue button at most for a page's main action, radius 12.
- **Flight card.** Date, station, estimate, struck schedule, gate; duration between small arrows.
- **Loading.** Grey dim over the content only. Header and tab bar stay bright.

## Overview

- Title is "Hi" and the pilot's name.
- Left: today's date with today's flights, or "No events today". Then the current flight card.
- Right: "Shortcuts to", then 71 high cards: All saved docs, HI commands, Websites. Flight planning, Tools and Recent flights are ours and use the same card. Groups reopen the way they were left.

## Schedule

- Month grid, rows 104 high. Days outside the month are grey. The first of a month is spelled out in an outlined pill, today is a blue pill, the selected day has a blue frame.
- A trip bar runs from report to release, placed by time of day, and carries the report time. It is grey once flown. A bar continuing from the week before starts with an angle bracket.
- Bottom right of each trip day: the layover station, or the release time on the last day.
- Two trips on the same dates stack. A third shows in the agenda only.
- The agenda lists the selected day against a dotted time line: sequence header with HSS, each flight, the layover. Check In to Trip appears under a trip not yet signed in to.
- HSS opens the trip page with the bid sheet and every trip action.
- The blue bid-month line and the DFP and vacation bars in the shot are left out: MobileCCI has no data for them.

## Messages

| Box | Holds |
|---|---|
| Read & Acknowledge (red) | Disruptions and reassignments |
| Medium (amber) | Release no longer matches SimBrief |
| Low (blue) | New release available |
| Saved (flag) | Acknowledged messages |

The right pane says "Select a message" until one is picked. Opening a message never acknowledges it. HI6 and HISEND are left out: MobileCCI has neither, and the real app dropped HISEND in 2.4.

## Built without a shot

Docs, All Commands, Saved docs, More, Settings, Station clocks, Fleet, Pairings, HI117, trip page, Send to SimBrief, Disruption & Recovery, the Overview forms, all phone layouts and dark mode.
