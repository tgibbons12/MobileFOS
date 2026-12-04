"""
Edit one leg within an already-stored PBS sequence (pbs_parser's native
duty_days[].legs[] shape) — e.g. swap its destination — with times/duty/
rest/legality recomputed. Not a port: nac_pairings.py's walk()/verify()
operate on index chains into the master route-network leg list, but a
stored sequence's legs are plain dicts with no such index, so this module
reimplements the same duty/rest/FDP math (reusing Rules/table_a/table_b/
mct_after_arrival/max_sit_at from pairing_engine) directly against the
stored shape.

Legs are contiguous — a leg's origin must equal the previous leg's
destination (see server.py's _sequence_routing) — so changing a leg's
destination invalidates whatever came after it. Decided behavior (see the
project plan): truncate the pairing at the edited leg rather than trying to
reconnect or reject. That also means this module never needs to ripple a
change through legs *after* the edit — there's nothing left afterward.

To get the exact PBS text-format field encodings right (the bid HH.MM
duration strings, the D/A calendar-day column, etc.) without re-deriving
pbs_format's/pbs_parser's column conventions by hand, the edited day is
rebuilt the same way pbs_build.to_pbs() would for a fresh pairing, rendered
through pbs_format.sequence_lines(), and re-parsed with the repo's own
pbs_parser.parse_pbs() — then only that one reparsed day dict is spliced
back into the (otherwise untouched) sequence. This is the same
build-then-reparse round trip /pairings/accept uses for a whole generated
sequence, just scoped to one day.
"""
from __future__ import annotations

import copy
import heapq
import itertools
import math
import time

import pairing_engine
import pbs_build
import pbs_format
import pbs_parser
from pairing_engine import Rules, mct_after_arrival, max_sit_at, table_a, table_b


def _hhmm_to_dec(s):
    s = (s or "").strip()
    if len(s) != 4 or not s.isdigit():
        raise ValueError(f"bad HHMM time: {s!r}")
    return int(s[:2]) + int(s[2:]) / 60


def with_pairing_legs(seq, ap, network, fleet='', opr=''):
    """Keep the assigned pairing's published flights authoritative in recovery.

    The shared master can change after a pairing was published. Work on a
    request-local list so one pilot's pairing never rewrites the route cache.
    """
    result = list(network)
    assigned = {}
    for day in seq.get('duty_days') or []:
        for planned in day.get('legs') or []:
            try:
                origin, destination = planned['origin'], planned['destination']
                number = str(planned['flight_number']).strip()
                dep = _hhmm_to_dec(planned['dep_local']) - ap.off(origin)
                arr = pairing_engine.published_arrival_utc(
                    dep, _hhmm_to_dec(planned['arr_local']), ap.off(destination))
                authorized = planned.get('est_out') or planned.get('authorized_dep_local')
                if authorized:
                    shifted = _hhmm_to_dec(authorized) - ap.off(origin)
                    while shifted < dep:
                        shifted += 24
                    arr += shifted - dep
                    dep = shifted
                block = pbs_parser._pbs_duration_hours(planned['block'])
                if not number or block <= 0:
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            key = (number, origin, destination)
            variants = assigned.setdefault(key, [])
            net = dict(f=number, o=origin, d=destination, dep=dep, arr=arr,
                       blk=block, fleet=fleet, opr=opr,
                       ac=planned.get('equipment') or fleet.split('/')[0])
            if net not in variants:
                variants.append(net)
    for key, variants in assigned.items():
        indices = [i for i, leg in enumerate(result)
                   if (str(leg['f']).strip(), leg['o'], leg['d']) == key]
        for i in indices:
            result[i] = dict(result[i], **variants[0])
            result[i].pop("source_pairings", None)
        if not indices:
            result.append(variants[0])
        result.extend(variants[1:])
    return result


def find_network_leg(legs, origin, destination, flight_number=None):
    """Best match for a proposed destination swap: exact flight_number match
    if given, else the earliest-departing (origin, destination) match."""
    origin = (origin or "").strip().upper()
    destination = (destination or "").strip().upper()
    candidates = [l for l in legs if l["o"] == origin and l["d"] == destination]
    if flight_number:
        fn = str(flight_number).strip()
        exact = [l for l in candidates if l["f"] == fn]
        if exact:
            candidates = exact
    if not candidates:
        return None
    return min(candidates, key=lambda l: l["dep"])


def apply_leg_edit(seq, dom, ap, legs, duty_day, leg_index,
                    new_destination=None, flight_number=None, manual=None):
    """Returns (new_seq, violations, meta).
    new_seq is None (with violations explaining why) if the edit couldn't be
    resolved at all (bad indices, no route found, missing input) — that's a
    hard 400, not something to stage for confirm/reject. A non-empty
    violations list on a non-None new_seq means the edit resolved but broke
    a legality rule — the caller stages it and lets the user confirm/reject.
    """
    days = seq.get("duty_days") or []
    day_idx = next((i for i, d in enumerate(days) if d["duty_day"] == duty_day), None)
    if day_idx is None:
        return None, ["duty_day not found"], {}
    day = days[day_idx]
    legs_this_day = day.get("legs") or []
    if leg_index < 0 or leg_index >= len(legs_this_day):
        return None, ["leg_index out of range"], {}

    new_destination = (new_destination or "").strip().upper()
    if not new_destination:
        return None, ["new_destination is required"], {}

    kept_legs = legs_this_day[:leg_index]
    edited_leg = legs_this_day[leg_index]
    origin = kept_legs[-1]["destination"] if kept_legs else edited_leg["origin"]

    violations = []

    if manual:
        try:
            dep_local = _hhmm_to_dec(manual.get("dep_local"))
            arr_local = _hhmm_to_dec(manual.get("arr_local"))
            if not all(len(str(manual.get(k) or "")) == 4 and str(manual[k]).isdigit()
                       and int(str(manual[k])[:2]) < 24 and int(str(manual[k])[2:]) < 60
                       for k in ("dep_local", "arr_local")):
                raise ValueError("use valid station-local HHMM times")
            expected = (arr_local - ap.off(new_destination) - dep_local + ap.off(origin)) % 24
            blk = float(manual["block"]) if manual.get("block") is not None else expected
            if not 0 < blk <= 24 or not math.isfinite(blk) or abs(blk - expected) > 1/60:
                raise ValueError("block must match departure/arrival times in the station time zones")
        except (TypeError, ValueError) as e:
            return None, [f"invalid manual leg data: {e}"], {}
        dep_utc = dep_local - ap.off(origin)
        arr_utc = dep_utc + blk
        fn = flight_number or edited_leg.get("flight_number", "")
        equip = edited_leg.get("equipment", "")
    else:
        net_leg = find_network_leg(legs, origin, new_destination, flight_number)
        if not net_leg:
            detail = f"{origin}-{new_destination}"
            if flight_number:
                detail += f" flight {flight_number}"
            return None, [f"no network route found for {detail} — supply manual times instead"], {}
        dep_utc, arr_utc, blk = net_leg["dep"], net_leg["arr"], net_leg["blk"]
        fn = net_leg["f"]
        equip = net_leg.get("fleet", "")[:2] or edited_leg.get("equipment", "")

    # ---- chain the new leg onto whatever precedes it ----
    if kept_legs:
        prev = kept_legs[-1]
        prev_arr_utc = _hhmm_to_dec(prev["arr_local"]) - ap.off(prev["destination"])
        m = mct_after_arrival(ap, prev["origin"], origin)
        d = dep_utc
        while d < prev_arr_utc + m:
            d += 24
        if d - prev_arr_utc > max_sit_at(ap, origin):
            violations.append(
                f"connection at {origin} is {d - prev_arr_utc:.2f}h — exceeds the "
                f"{max_sit_at(ap, origin):.2f}h max sit for a same-day continuation"
            )
        shift = d - dep_utc
        dep_utc += shift
        arr_utc += shift
        first_leg_dep_local = kept_legs[0]["dep_local"]
        first_leg_origin = kept_legs[0]["origin"]
        rpt_utc = _hhmm_to_dec(first_leg_dep_local) - ap.off(first_leg_origin) - Rules.BRIEF
    else:
        rpt_utc = dep_utc - Rules.BRIEF
        if day_idx > 0:
            prev_day = days[day_idx - 1]
            prev_legs = prev_day.get("legs") or []
            if prev_legs:
                prev_last = prev_legs[-1]
                prev_release_utc = (
                    _hhmm_to_dec(prev_last["arr_local"]) - ap.off(prev_last["destination"]) + Rules.DEBRIEF
                )
                d = dep_utc
                while (d - Rules.BRIEF) - prev_release_utc < Rules.MIN_REST:
                    d += 24
                rest = (d - Rules.BRIEF) - prev_release_utc
                if rest > Rules.MAX_REST:
                    violations.append(f"rest before this day is {rest:.2f}h — exceeds the {Rules.MAX_REST}h max")
                shift = d - dep_utc
                dep_utc += shift
                arr_utc += shift
                rpt_utc = dep_utc - Rules.BRIEF

    # ---- assemble this day's leg sequence in engine-native (UTC decimal) form ----
    ss = []
    for l in kept_legs:
        ss.append(dict(
            leg=dict(f=l["flight_number"], o=l["origin"], d=l["destination"],
                      blk=_bid_or_hhmm_span_to_dec(l), fleet=l.get("equipment", ""), ac=l.get("equipment", "")),
            dep=_hhmm_to_dec(l["dep_local"]) - ap.off(l["origin"]),
            arr=_hhmm_to_dec(l["arr_local"]) - ap.off(l["destination"]),
        ))
    ss.append(dict(leg=dict(f=fn, o=origin, d=new_destination, blk=blk, fleet=equip, ac=equip),
                    dep=dep_utc, arr=arr_utc))

    rls_utc = ss[-1]["arr"] + Rules.DEBRIEF
    block = sum(s["leg"]["blk"] for s in ss)
    fdp = rls_utc - rpt_utc
    rep_hbt = rpt_utc + ap.off(dom)
    if block > min(Rules.MAX_DUTY_BLOCK, table_a(rep_hbt)) + 1e-6:
        violations.append(f"day block {block:.2f}h exceeds the Table A limit ({table_a(rep_hbt):.2f}h)")
    if fdp > table_b(rep_hbt, len(ss)) + 1e-6:
        violations.append(f"FDP {fdp:.2f}h exceeds the Table B limit ({table_b(rep_hbt, len(ss)):.2f}h)")
    if len(ss) > Rules.MAX_LEGS_DAY:
        violations.append(f"{len(ss)} legs exceeds the {Rules.MAX_LEGS_DAY}/day max")

    # ---- render this one day the same way to_pbs() would, then reparse it
    # with the app's own pbs_parser so every field lands in exactly the
    # format a real import/generate would have produced ----
    L = lambda utc, stn: utc + ap.off(stn)
    rows = []
    for k, s in enumerate(ss):
        g = s["leg"]
        grnd = ss[k + 1]["dep"] - s["arr"] if k + 1 < len(ss) else None
        rows.append(dict(
            dp=duty_day, da=f"{duty_day}/{duty_day}",
            eq=(g["fleet"] or "")[:2] or "32", flt=g["f"][:4],
            orig=g["o"], dest=g["d"],
            dep=f"{pbs_format.hhmm(L(s['dep'], g['o']))}/{pbs_format.hhmm(L(s['dep'], dom))}",
            arr=f"{pbs_format.hhmm(L(s['arr'], g['d']))}/{pbs_format.hhmm(L(s['arr'], dom))}",
            blk=g["blk"], ml=pbs_build.meal_code(L(s["dep"], g["o"])), grnd=grnd,
        ))
    day_dict = dict(
        rpt=f"{pbs_format.hhmm(L(rpt_utc, ss[0]['leg']['o']))}/{pbs_format.hhmm(L(rpt_utc, dom))}",
        rls=f"{pbs_format.hhmm(L(rls_utc, ss[-1]['leg']['d']))}/{pbs_format.hhmm(L(rls_utc, dom))}",
        legs=rows, block=block, synth=0.0, tpay=block, duty=fdp, fdp=fdp,
    )
    lines = pbs_format.sequence_lines(9999, [day_dict], 1, [])
    text = "\n".join(lines) + "\n"
    reparsed = pbs_parser.parse_pbs(text)
    if not reparsed or not reparsed[0]["duty_days"]:
        return None, ["internal error: could not reconstruct the edited day"], {}
    new_day = reparsed[0]["duty_days"][0]
    new_day["duty_day"] = duty_day
    # The format round trip applies only to the replacement, not flown history.
    new_day["legs"][:len(kept_legs)] = copy.deepcopy(kept_legs)
    if day.get("ffd_started_at"):
        new_day["ffd_started_at"] = day["ffd_started_at"]

    new_seq = copy.deepcopy(seq)
    new_seq["duty_days"] = days[:day_idx] + [new_day]
    _renumber(new_seq)

    meta = {
        "truncated_legs_same_day": len(legs_this_day) - leg_index - 1,
        "truncated_days": len(days) - day_idx - 1,
    }
    return new_seq, violations, meta


def anchor_arrival(ap, disrupted_leg, actual_destination, actual_arrival_local):
    """A bare HHMM arrival time has no day component, so it can land
    numerically *before* the departure it followed (dep 23:00, arr 01:30 the
    next day) — anchor it forward off the real departure instead of trusting
    it as an absolute instant on its own. Returns
    (original_dep_utc, actual_arrival_utc, actual_leg_block), all mutually
    consistent (arrival = departure + block, block >= 0). Shared by
    recover_from_disruption, apply_recovery, and server.py's re-verification
    of an accepted candidate before splicing it in."""
    original_dep_utc = _hhmm_to_dec(disrupted_leg["dep_local"]) - ap.off(disrupted_leg["origin"])
    raw_arrival_utc = _hhmm_to_dec(actual_arrival_local) - ap.off(actual_destination)
    actual_leg_block = raw_arrival_utc - original_dep_utc
    if actual_leg_block < 0:
        actual_leg_block += 24
    return original_dep_utc, original_dep_utc + actual_leg_block, actual_leg_block


def _renumber(sequence):
    """Force a sequence's duty days to run 1..n, and restate the legs' own
    "da" (duty/calendar day) to match.

    Numbering only the freshly rendered days is not enough: the days kept
    from before the splice, and the original days reattached after it,
    carry whatever numbering the sequence already had — and a sequence
    that was itself the output of an earlier repair can arrive already
    wrong. Since a day number is a position and nothing else, the whole
    list is restated rather than patched in the middle.

    `da` matters because that is what the trip cards actually label
    themselves by — a long layover can swallow a whole calendar day that
    never gets a duty number, so the calendar half is the honest label.
    The patched days are rendered as their own little sequence, though, so
    their `da` restarts at 1/1 and the cards read 1, 2, 1, 4, 5 with the
    duty numbers themselves perfectly correct. Each day keeps whatever
    calendar gap it genuinely carried (cal - duty), and the running
    calendar number is never allowed to stand still or go backwards."""
    prev_cal = 0
    for i, day in enumerate(sequence.get("duty_days") or [], start=1):
        day["duty_day"] = i
        gap = 0
        for leg in (day.get("legs") or []):
            raw = str(leg.get("da") or "")
            if "/" in raw:
                d, _, c = raw.partition("/")
                try:
                    gap = max(0, int(c) - int(d))
                except ValueError:
                    gap = 0
            break
        cal = max(i + gap, prev_cal + 1)
        for leg in (day.get("legs") or []):
            leg["da"] = f"{i}/{cal}"
        prev_cal = cal
    return sequence


def _next_dep_after(leg, earliest_utc):
    """A network leg's departure is a time of day, not an instant — roll it
    forward whole days until it is at or after `earliest_utc`."""
    dep = leg["dep"]
    while dep < earliest_utc:
        dep += 24
    return dep


CCI_DELAY_HOURS = 1.5


REST_DELAY_MINUTES = 180


def _rest_departure(leg, earliest):
    """Hold the preceding occurrence briefly to complete release-to-report rest."""
    dep = leg["dep"] + math.floor((earliest - leg["dep"]) / 24) * 24
    delay = max(0, int(math.ceil((earliest - dep) * 60 - 1e-7)))
    if delay <= REST_DELAY_MINUTES:
        return dep + delay / 60, delay
    return _next_dep_after(leg, earliest), 0


def _regional_equipment(value):
    """Known regional/smaller equipment codes used by imported PBS packs."""
    code = str(value or "").strip().upper()
    return (code.startswith(("E14", "E17", "Q4", "DH8"))
            or code in {"E4X", "EMJ", "ERD", "E70", "E7L", "E7S", "E7W", "DH4"})


def _operational_mct(ap, state):
    """CCI uses the published MCT, not the pairing builder's 3-minute fudge."""
    return mct_after_arrival(
        ap, state.get("last_origin") or state["station"], state["station"],
        operational=True, regional=_regional_equipment(state.get("last_equipment")),
    )


def _planned_departure_with_cci_delay(leg, avail, earliest, manual=False):
    """Hold a missed connection up to 90 minutes, using a 30-minute fallback turn."""
    dep = leg["dep"]
    while dep + (12 if manual else CCI_DELAY_HOURS) < avail:
        dep += 24
    if dep >= earliest:
        return dep, 0
    if (earliest - avail > 0.5 + 1e-7
            and earliest - dep > CCI_DELAY_HOURS + 1e-7
            and (manual or avail + 0.5 - dep <= CCI_DELAY_HOURS + 1e-7)):
        earliest = avail + 0.5
    if manual or dep + CCI_DELAY_HOURS >= earliest:
        needed = max(1, int(math.ceil((earliest - dep) * 60 - 1e-7)))
        return dep + needed / 60.0, needed
    return _next_dep_after(leg, earliest), 0


def step_options(ap, legs, state, planned=None, limit=40, exclude=(), manual=False):
    """Everything that can legally be flown next from where the crew is
    standing, and what each choice would cost. Nothing is ranked and
    nothing is chosen — the pilot picks; this only says what the rules
    allow and what it would do to the duty day.

    `state` is where they are and when: station, avail (UTC, earliest they
    can leave), day_number, dlegs_today, dblk_today, duty_report_utc, hbt.
    `planned` is the leg the pairing said to fly next, if there still is
    one — it gets answered first and separately, because "can I still fly
    what I was given" is the question before "what else is there".

    Returns {planned: {...} or None, same_day: [...], after_rest: [...]}.
    A same_day option keeps the current duty period; an after_rest option
    ends it and reports fresh, so it starts a new duty day.
    """
    # Flights that must not be offered at all — a cancelled leg is not an
    # option, however legal its timing looks. Keyed (flight, origin, dest)
    # so the same aircraft rotation elsewhere in the network is unaffected.
    excluded = {(str(f).strip(), o, d) for f, o, d in exclude}

    stn = state["station"]
    avail = float(state["avail"])
    dlegs = int(state.get("dlegs_today") or 0)
    dblk = float(state.get("dblk_today") or 0.0)
    rep = float(state["duty_report_utc"])
    hbt = float(state.get("hbt") or ap.off(stn))

    same_day_earliest = avail + (_operational_mct(ap, state) if dlegs else 0.0)
    rest_earliest = avail + Rules.DEBRIEF + Rules.MIN_REST + Rules.BRIEF

    # Nothing flown in this duty period yet means the crew has not
    # reported, and "available from" is the earliest they COULD go, not a
    # check-in. The duty clock has not started, so it starts with whatever
    # they actually take: report floats to that flight's own brief, and
    # there is no sit to be too long, because sitting is something you do
    # after reporting. Treating the availability time as a report anchored
    # the FDP hours before anything was flown and threw away every
    # departure later in the day as an over-long sit.
    not_reported = dlegs <= 0

    def _price(leg, dep, after_rest, cci_delay_minutes=0):
        """What this leg would cost, or why it cannot be flown."""
        if after_rest or not_reported:
            new_rep = dep - Rules.BRIEF
            nlegs, nblk = 1, leg["blk"]
        else:
            new_rep = rep
            nlegs, nblk = dlegs + 1, dblk + leg["blk"]
        arr = pairing_engine.arrival_at_departure(leg, dep)
        blk_cap = min(Rules.MAX_DUTY_BLOCK, table_a(new_rep + hbt))
        fdp_cap = table_b(new_rep + hbt, nlegs)
        fdp_used = (arr + Rules.DEBRIEF) - new_rep
        why = None
        rest_hours = (dep - Rules.BRIEF) - (avail + Rules.DEBRIEF)
        if after_rest and rest_hours < Rules.MIN_REST - 1e-7:
            why = f"{rest_hours:.1f}h layover rest at {stn}, requires {Rules.MIN_REST:.1f}h release to report"
        elif after_rest and rest_hours > Rules.MIN_REST + 24:
            why = "departure is beyond the next duty-day window"
        elif not after_rest and not_reported and dep - avail > Rules.MAX_SAME_DAY_WAIT:
            why = "departure is beyond the same-day availability window"
        elif not after_rest and not not_reported and nlegs > Rules.MAX_LEGS_DAY:
            why = f"{nlegs} legs, the day allows {Rules.MAX_LEGS_DAY}"
        elif (not after_rest and not not_reported
              and dep - avail > max_sit_at(ap, stn)):
            why = f"{dep - avail:.1f}h sit at {stn}, longer than the day allows"
        elif nblk > blk_cap:
            why = f"{nblk:.1f}h block, the day allows {blk_cap:.1f}h"
        elif fdp_used > fdp_cap:
            why = f"{fdp_used:.1f}h duty, the FDP allows {fdp_cap:.1f}h"
        warnings = ([why] if why else [])
        if not after_rest and cci_delay_minutes > round(CCI_DELAY_HOURS * 60):
            warnings.append(f"Connection hold {cci_delay_minutes} min exceeds the 90-minute planning limit")
        return {
            "manual_selection": manual,
            "recovery_warnings": warnings,
            "flight_number": leg["f"], "origin": leg["o"], "destination": leg["d"],
            "block": round(leg["blk"], 2),
            "dep_local": _dec_to_hhmm(dep + ap.off(leg["o"])),
            "arr_local": _dec_to_hhmm(arr + ap.off(leg["d"])),
            "dep_utc": round(dep, 4), "arr_utc": round(arr, 4),
            "after_rest": after_rest,
            "rest_hours": round(rest_hours, 2) if after_rest else None,
            "legs_today": nlegs, "block_today": round(nblk, 2),
            "fdp_used": round(fdp_used, 2), "fdp_cap": round(fdp_cap, 2),
            "duty_report_utc": round(new_rep, 4),
            "cci_delay_minutes": int(cci_delay_minutes or 0),
            "turn_reduced": bool(cci_delay_minutes and not after_rest
                                 and dep < same_day_earliest - 1e-7),
            "fdp_legal": fdp_used <= fdp_cap + 1e-7,
            "legal": why is None, "why_not": why,
        }

    out = {"planned": None, "same_day": [], "after_rest": []}

    # 1. The leg the pairing gave them. Answered on its own terms: flown as
    # scheduled if that is still legal, and if not, the same city pair at
    # its next legal occurrence — the "delay it" answer, as against the
    # "fly something else" answers below.
    if planned:
        # Planned flying must retain its flight number and city pair.
        # Other services remain available only as explicit alternatives.
        o = (planned.get("origin") or "").strip().upper()
        dst = (planned.get("destination") or "").strip().upper()
        fn = str(planned.get("flight_number") or "").strip()
        pool = [(i, l) for i, l in enumerate(legs) if l["o"] == o and l["d"] == dst
                and (str(l["f"]).strip(), l["o"], l["d"]) not in excluded]
        exact = [(i, l) for i, l in pool if l["f"] == fn] if fn else []
        pool = exact if fn else pool
        def planned_rank(item):
            candidate = item[1]
            try:
                published = _hhmm_to_dec(planned.get('dep_local')) - ap.off(o)
                distance = abs((candidate['dep'] - published + 12) % 24 - 12)
            except (TypeError, ValueError):
                distance = 0
            return distance, _next_dep_after(candidate, same_day_earliest)
        idx, leg = min(pool, key=planned_rank,
                       default=(None, None))
        if leg is not None:
            # Price holds against the published occurrence, so prior estimates
            # cannot reset the 90-minute cap or disagree with acceptance replay.
            substituted = None if leg["f"] == fn else fn
            planned_dep, cci_delay = _planned_departure_with_cci_delay(
                leg, avail, same_day_earliest)
            # A published new duty period is a layover, even if disrupted
            # flying now reaches that station sooner. Long gaps with enough
            # release-to-report rest also reset duty rather than becoming sits.
            next_duty = (int(planned.get("_duty_day") or 0)
                         > int(state.get("day_number") or 0))
            scheduled_dep = _next_dep_after(leg, avail)
            layover = not not_reported and (next_duty or (
                planned_dep >= rest_earliest and abs(planned_dep - scheduled_dep) < 1e-7))
            if layover:
                if next_duty:
                    planned_dep = _next_dep_after(leg, avail)
                planned_dep, cci_delay = _rest_departure(leg, rest_earliest)
            as_planned = _price(leg, planned_dep, layover, cci_delay)
            delayed = None
            if not as_planned["legal"]:
                rest_dep, rest_delay = _rest_departure(leg, rest_earliest)
                d_rest = _price(leg, rest_dep, True, rest_delay)
                delayed = d_rest if d_rest["legal"] else None
            out["planned"] = {"index": idx, "as_planned": as_planned, "delayed": delayed,
                              "substituted_for": substituted}

    # 2. Everything else that leaves this station, priced the same way.
    for i, leg in enumerate(legs):
        if leg["o"] != stn:
            continue
        cancelled_today = (str(leg["f"]).strip(), leg["o"], leg["d"]) in excluded
        departure, delay = _planned_departure_with_cci_delay(leg, avail, same_day_earliest, manual=manual)
        same = _price(leg, departure, False, delay)
        if (manual or same["legal"]) and same["fdp_legal"] and not cancelled_today:
            out["same_day"].append(dict(same, index=i))
        rest_dep, rest_delay = _rest_departure(leg, rest_earliest)
        rest = _price(leg, rest_dep, True, rest_delay)
        if (manual or rest["legal"]) and rest["fdp_legal"]:
            out["after_rest"].append(dict(rest, index=i))

    out["same_day"].sort(key=lambda o: o["dep_utc"])
    out["after_rest"].sort(key=lambda o: o["dep_utc"])
    out["same_day"] = out["same_day"][:limit]
    out["after_rest"] = out["after_rest"][:limit]
    return out


def _dec_to_hhmm(t):
    t %= 24
    h = int(t)
    m = int(round((t - h) * 60))
    if m == 60:
        h, m = h + 1, 0
    return f"{h % 24:02d}{m:02d}"


def replay_picks(ap, legs, start, picks, exclude=(), manual=False):
    """Walk the legs the pilot picked, in order, from where the disruption
    left them. Each pick says whether it was taken from the same-day list
    or the after-rest one, so this can never place a leg differently from
    the way it was offered — which is why the trip that gets committed is
    the trip that was on screen.

    Returns (steps, rests, state, error). `steps` and `rests` are in the
    shape pbs_build.days_from_steps wants, so the same walk both previews
    and commits.
    """
    station = start["station"]
    avail = float(start["avail"])
    legs_flown = int(start.get("legs_flown") or 0)
    block_flown = float(start.get("block_flown") or 0.0)
    report_utc = float(start["report_utc"])
    day_number = int(start["day_number"])
    last_origin = start.get("last_origin")
    last_equipment = start.get("last_equipment")

    steps, rests = [], []
    for pick in picks:
        idx, after_rest = pick["index"], bool(pick.get("after_rest"))
        cci_delay = int(pick.get("cci_delay_minutes") or 0)
        delay_limit = REST_DELAY_MINUTES if after_rest else round(CCI_DELAY_HOURS * 60)
        if cci_delay < 0 or ((after_rest or not manual) and cci_delay > delay_limit):
            return [], [], None, f"Delay must be between zero and {delay_limit} minutes"
        if idx < 0 or idx >= len(legs):
            return [], [], None, "unknown leg in picks"
        net = legs[idx]
        if net["o"] != station:
            return [], [], None, f"{net['f']} leaves {net['o']}, but you are at {station}"
        allowed = step_options(ap, legs, {
            "station": station, "avail": avail, "dlegs_today": legs_flown,
            "dblk_today": block_flown, "duty_report_utc": report_utc,
            "hbt": start["hbt"], "last_origin": last_origin,
            "last_equipment": last_equipment,
        }, limit=None, exclude=exclude if day_number == start["day_number"] else (), manual=manual)
        offered = allowed["after_rest" if after_rest else "same_day"]
        offered_option = next((o for o in offered if o["index"] == idx
                               and o.get("cci_delay_minutes", 0) == cci_delay), None)
        if offered_option is None and manual:
            # Automatic proposals retain their strict occurrence and can still
            # be reviewed/accepted through the manual preview endpoint.
            strict = step_options(ap, legs, {
                "station": station, "avail": avail, "dlegs_today": legs_flown,
                "dblk_today": block_flown, "duty_report_utc": report_utc,
                "hbt": start["hbt"], "last_origin": last_origin,
                "last_equipment": last_equipment,
            }, limit=None, exclude=exclude if day_number == start["day_number"] else ())
            offered_option = next((o for o in strict["after_rest" if after_rest else "same_day"]
                if o["index"] == idx and o.get("cci_delay_minutes", 0) == cci_delay), None)
        if offered_option is None:
            return [], [], None, "selected flight is no longer an available recovery option"
        if after_rest:
            earliest = avail + Rules.DEBRIEF + Rules.MIN_REST + Rules.BRIEF
        else:
            earliest = avail + (_operational_mct(ap, {
                "station": station, "last_origin": last_origin,
                "last_equipment": last_equipment,
            }) if legs_flown else 0.0)
        dep = (_rest_departure(net, earliest)[0] if after_rest else
               _planned_departure_with_cci_delay(net, avail, earliest,
                   manual=bool(offered_option.get("manual_selection")))[0]
               if cci_delay else _next_dep_after(net, earliest))
        arr = pairing_engine.arrival_at_departure(net, dep)
        if after_rest:
            rests.append(round((dep - Rules.BRIEF) - (avail + Rules.DEBRIEF), 2))
            day_number += 1
            report_utc, legs_flown, block_flown = dep - Rules.BRIEF, 1, net["blk"]
        else:
            if not legs_flown:
                report_utc = dep - Rules.BRIEF
            legs_flown += 1
            block_flown += net["blk"]
        steps.append(dict(
            day=day_number,
            leg=dict(f=net["f"], o=net["o"], d=net["d"], blk=net["blk"],
                      fleet=net.get("fleet", ""), ac=net.get("ac", ""),
                      **({"source_pairings": copy.deepcopy(net["source_pairings"])}
                         if net.get("source_pairings") else {})),
            dep=dep, arr=arr, cci_delay_minutes=cci_delay,
            turn_reduced=offered_option.get("turn_reduced", False),
            recovery_warnings=list(offered_option.get("recovery_warnings") or []),
        ))
        last_origin = net["o"]
        last_equipment = net.get("ac") or net.get("fleet")
        station, avail = net["d"], arr

    return steps, rests, {
        "station": station, "avail": avail, "legs_flown": legs_flown,
        "block_flown": block_flown, "report_utc": report_utc,
        "day_number": day_number, "hbt": start["hbt"],
        "last_origin": last_origin, "last_equipment": last_equipment,
    }, None


def apply_steps(seq, dom, ap, duty_day, leg_index, prefix_steps, steps, rests):
    """Commit a hand-built repair: whatever was flown before the disruption,
    then exactly the legs the pilot picked. Unlike apply_recovery this
    searches for nothing and decides nothing — the walk has already
    happened in replay_picks, and this only renders it back into a
    sequence."""
    days = seq.get("duty_days") or []
    day_idx = next((i for i, d in enumerate(days) if d["duty_day"] == duty_day), None)
    if day_idx is None:
        return None, ["duty_day not found"]
    if not steps:
        return None, ["nothing picked yet"]

    all_steps = list(prefix_steps) + list(steps)
    rendered_days = pbs_build.days_from_steps(ap, all_steps, rests, dom)
    lines = pbs_format.sequence_lines(9999, rendered_days, 1, [])
    reparsed = pbs_parser.parse_pbs("\n".join(lines) + "\n")
    if not reparsed or not reparsed[0]["duty_days"]:
        return None, ["internal error: could not reconstruct the repaired days"]
    new_days = reparsed[0]["duty_days"]
    for rebuilt, step in zip((leg for day in new_days for leg in day['legs']), all_steps):
        rebuilt['cci_delay_minutes'] = step.get('cci_delay_minutes', 0)
        rebuilt['turn_reduced'] = step.get('turn_reduced', False)
        rebuilt['recovery_warnings'] = list(step.get('recovery_warnings') or [])
        if step['leg'].get('source_pairings'):
            rebuilt['source_pairings'] = copy.deepcopy(step['leg']['source_pairings'])
    for offset, rday in enumerate(new_days):
        rday["duty_day"] = duty_day + offset

    new_seq = copy.deepcopy(seq)
    new_seq["duty_days"] = days[:day_idx] + new_days
    _renumber(new_seq)
    return new_seq, []


def cascade_delay(ap, legs, start, planned_legs, picks_so_far=None, exclude=()):
    """Delay a run of planned legs in one go, each to its next legal slot.

    Delaying one leg is rarely the whole story — push the first departure
    of the day and everything behind it has to move too, and picking each
    one back off a list is tedious when the answer is always "the same
    flight, later". This walks the planned legs in order, taking each as
    scheduled when that is still legal and at its next legal occurrence
    when it is not, and stops at the first one that cannot be placed at
    all.

    Returns (picks, placed, stopped_because). `picks` extends whatever was
    already picked, so the caller can hand it straight back to
    replay_picks — the cascade is a shortcut for tapping, not a second
    way of building a trip.
    """
    picks = list(picks_so_far or [])
    placed, stopped = [], None

    for pl in planned_legs:
        steps, _rests, state, err = replay_picks(ap, legs, start, picks, exclude=exclude)
        if err:
            return picks, placed, err
        if pl.get("origin") != state["station"]:
            stopped = (f"the trip's next leg leaves {pl.get('origin')}, "
                       f"but this lands you at {state['station']}")
            break
        opts = step_options(ap, legs, {
            "station": state["station"], "avail": state["avail"],
            "dlegs_today": state["legs_flown"], "dblk_today": state["block_flown"],
            "duty_report_utc": state["report_utc"], "hbt": state["hbt"],
            "last_origin": state.get("last_origin"),
            "last_equipment": state.get("last_equipment"),
            "day_number": state["day_number"],
        }, planned=pl, limit=0,
           exclude=exclude if state["day_number"] == start["day_number"] else ())
        chosen = None
        if opts["planned"]:
            if opts["planned"]["as_planned"]["legal"]:
                chosen = opts["planned"]["as_planned"]
            elif opts["planned"]["delayed"]:
                chosen = opts["planned"]["delayed"]
        if chosen is None:
            why = (opts["planned"] and opts["planned"]["as_planned"].get("why_not")) or "no such flight in the network"
            stopped = f"{pl.get('flight_number') or 'the next leg'} cannot be delayed into anything legal ({why})"
            break
        picks.append({"index": opts["planned"]["index"], "after_rest": chosen["after_rest"],
                      "cci_delay_minutes": chosen.get("cci_delay_minutes", 0)})
        placed.append(dict(chosen, instead_of=opts["planned"].get("substituted_for")))

    return picks, placed, stopped


def add_pairing_flights(network, ap, donors):
    """Add eligible donor timetables without changing any source pairing/cache."""
    result = list(network)
    def key(leg):
        return (str(leg['f']).strip(), leg['o'], leg['d'],
                round(leg['dep'] % 24, 6), round(leg['arr'] - leg['dep'], 6),
                round(leg['blk'], 6))
    indices = {key(leg): i for i, leg in enumerate(result)}
    for seq, fleet, opr, base in donors:
        for leg in with_pairing_legs(seq, ap, [], fleet, opr):
            identity = key(leg)
            i = indices.get(identity)
            source = dict(seq=str(seq.get('seq') or ''), base=base, fleet=fleet)
            if i is None:
                indices[identity] = len(result)
                result.append(dict(leg, source_pairings=[source]))
            else:
                sources = list(result[i].get('source_pairings') or [])
                if source not in sources and len(sources) < 3:
                    result[i] = dict(result[i], source_pairings=sources + [source])
    return result


def rebuild_pairing(seq, dom, ap, legs, start, exclude=(), limit=8,
                    budget=2.5, max_expansions=1800, beam_width=36, include=()):
    """Fill the original remaining duty days, then maximize flights and block.

    Airports may be revisited and an early base arrival may continue flying.
    A flight occurrence cannot be used twice. This bounded beam search uses
    operational pricing and replays every returned proposal before display.
    """
    required = frozenset(include or ())
    def missing(used):
        return required - {start['station']} - {occurrence[2] for occurrence in used}
    original_days = max(d['duty_day'] for d in seq['duty_days'])
    target = max(original_days, start['day_number'])
    outgoing = {}
    reverse = {}
    for i, leg in enumerate(legs):
        outgoing.setdefault(leg['o'], []).append((i, leg))
        reverse.setdefault(leg['d'], set()).add(leg['o'])
    reachable = {dom}
    todo = [dom]
    while todo:
        for origin in reverse.get(todo.pop(), ()):
            if origin not in reachable:
                reachable.add(origin)
                todo.append(origin)
    if not (required - {start["station"]}) <= reachable:
        return []
    # (state, picks, flown block, used flight occurrences)
    frontier = [(dict(start), [], 0.0, frozenset())]
    deadline = time.monotonic() + budget
    expanded = 0
    results = {}
    max_legs = max(1, (target - start['day_number'] + 1) * Rules.MAX_LEGS_DAY
                   - start['legs_flown'])
    for _depth in range(max_legs):
        buckets = {}
        for state, picks, block, used in frontier:
            if expanded >= max_expansions or time.monotonic() >= deadline:
                break
            expanded += 1
            indexed = outgoing.get(state['station'], [])
            local = [leg for _, leg in indexed]
            choices = step_options(ap, local, {
                'station': state['station'], 'avail': state['avail'],
                'dlegs_today': state['legs_flown'], 'dblk_today': state['block_flown'],
                'duty_report_utc': state['report_utc'], 'hbt': start['hbt'],
                'last_origin': state.get('last_origin'),
                'last_equipment': state.get('last_equipment'),
            }, limit=None, exclude=exclude if state['day_number'] == start['day_number'] else ())
            needed = missing(used)
            for mode in ('same_day', 'after_rest'):
                choices[mode] = sorted(choices[mode], key=lambda option:
                    (option['destination'] not in needed, option['dep_utc']))[:100]
            for option in choices['same_day'] + choices['after_rest']:
                day = state['day_number'] + int(option['after_rest'])
                first_after_rest = picks[0]['after_rest'] if picks else option['after_rest']
                empty_day = int(not start['legs_flown'] and first_after_rest)
                if day > target + empty_day or option['destination'] not in reachable:
                    continue
                index, net = indexed[option['index']]
                earliest = state['avail'] + (
                    Rules.DEBRIEF + Rules.MIN_REST + Rules.BRIEF if option['after_rest']
                    else _operational_mct(ap, state) if state['legs_flown'] else 0)
                dep = (_rest_departure(net, earliest)[0] if option['after_rest'] else
                       _planned_departure_with_cci_delay(net, state['avail'], earliest)[0]
                       if option.get('cci_delay_minutes') else _next_dep_after(net, earliest))
                occurrence = (net['f'], net['o'], net['d'], round(dep, 6))
                if occurrence in used:
                    continue
                fresh = option['after_rest'] or not state['legs_flown']
                following = picks + [dict(index=index, after_rest=option['after_rest'],
                    cci_delay_minutes=option.get('cci_delay_minutes', 0))]
                nblock = block + net['blk']
                next_state = dict(station=net['d'], avail=pairing_engine.arrival_at_departure(net, dep),
                    day_number=day, legs_flown=1 if fresh else state['legs_flown'] + 1,
                    block_flown=net['blk'] if fresh else state['block_flown'] + net['blk'],
                    report_utc=dep - Rules.BRIEF if fresh else state['report_utc'],
                    hbt=start['hbt'], last_origin=net['o'],
                    last_equipment=net.get('ac') or net.get('fleet'))
                next_used = used | {occurrence}
                node = (next_state, following, nblock, next_used)
                if net['d'] == dom and not missing(next_used):
                    rank = (-(day - empty_day), -len(following), -nblock, next_state['avail'])
                    signature = tuple((p['index'], p['after_rest']) for p in following)
                    results[signature] = (rank, node)
                bucket = buckets.setdefault(day, [])
                bucket.append(node)
                if len(bucket) > beam_width * 40:
                    # Bound memory even when a station has many donor flights.
                    bucket.sort(key=lambda n: (len(missing(n[3])), n[0]['avail'], -n[2]))
                    profiles = {}
                    for candidate in bucket:
                        profile = (candidate[0]['station'], candidate[0]['legs_flown'], missing(candidate[3]))
                        group = profiles.setdefault(profile, [])
                        if len(group) < 4:
                            group.append(candidate)
                    buckets[day] = [group[j] for j in range(4)
                                    for group in profiles.values() if len(group) > j][:beam_width * 10]
        if len(results) > 200:
            results = dict(sorted(results.items(), key=lambda item: item[1][0])[:100])
        frontier = []
        for day, nodes in sorted(buckets.items()):
            # Retain several destinations and duty-resource profiles, rather
            # than letting one early, busy airport consume the whole beam.
            groups = {}
            for node in sorted(nodes, key=lambda n: (len(missing(n[3])), n[0]['avail'], -n[2])):
                state = node[0]
                key = (state['station'], state['legs_flown'],
                       legs[node[1][0]['index']]['d'], missing(node[3]))
                group = groups.setdefault(key, [])
                if len(group) < 2:
                    group.append(node)
            # Round-robin profiles before spending spare beam slots on twins.
            candidates = [group[j] for j in range(2) for group in groups.values() if len(group) > j]
            frontier.extend(candidates[:beam_width])
        if not frontier or expanded >= max_expansions or time.monotonic() >= deadline:
            break
    proposals = []
    for _rank, (state, picks, block, _used) in sorted(results.values(), key=lambda item: item[0]):
        steps, _, end, error = replay_picks(ap, legs, start, picks, exclude=exclude)
        if error:
            continue
        effective_end = end['day_number'] - int(not start['legs_flown'] and picks[0]['after_rest'])
        proposals.append(dict(steps=steps, picks=picks, block=round(block, 1),
            legs_count=len(picks), extra_days=max(0, effective_end - original_days),
            ends_day=effective_end, original_days=original_days, objective='fill_pairing'))
        if len(proposals) >= limit:
            break
    if proposals:
        return proposals
    # Only extend beyond the original trip when there is no legal return
    # inside its remaining duty-day window.
    if start['station'] == dom:
        return []
    fallback = route_home(seq, dom, ap, legs, start, exclude=exclude, limit=limit,
                          budget=max(.2, budget / 3), include=required)
    for proposal in fallback:
        proposal['objective'] = 'return_fallback'
    return fallback


def route_home(seq, dom, ap, legs, start, exclude=(), max_extra=2, limit=8,
               budget=2.0, max_expansions=4000, include=()):
    """Search individual legal departures, preserving explicit rest choices.

    Best-first expansion compares arrival times across branches rather than
    exhausting one detour. The bounded search is advisory, not exhaustive.
    Every result is replayed by the same validator used for acceptance.
    """
    required = set(include or ())
    original_days = max(d["duty_day"] for d in seq["duty_days"])
    last_day = original_days + max_extra
    serial = itertools.count()
    queue = [(start["day_number"], start["avail"], 0, next(serial),
              dict(start), [], frozenset([start["station"]]))]
    deadline = time.monotonic() + budget
    routes = {}
    expanded = 0
    # Keep several ways into a station, including different duty resources
    # and first connections, so a single early arrival cannot hide variety.
    seen = set()
    while queue and expanded < max_expansions and time.monotonic() < deadline:
        _, _, _, _, state, picks, visited = heapq.heappop(queue)
        if picks and state["station"] == dom and required <= visited:
            steps, _, end, error = replay_picks(ap, legs, start, picks, exclude=exclude)
            if error:
                continue
            routing = tuple([start["station"]] + [st["leg"]["d"] for st in steps])
            rank = (end["day_number"], end["avail"], len(picks))
            if routing not in routes or rank < routes[routing][0]:
                routes[routing] = (rank, {
                    "steps": steps, "picks": picks,
                    "block": round(sum(st["leg"]["blk"] for st in steps), 1),
                    "legs_count": len(picks),
                    "extra_days": max(0, end["day_number"] - original_days),
                    "ends_day": end["day_number"], "original_days": original_days,
                })
            if len(routes) >= 100:
                break
            continue
        expanded += 1
        key = (state["station"], round(state["avail"], 4), state["day_number"],
               state["legs_flown"], round(state["block_flown"], 4),
               round(state["report_utc"], 4), visited,
               legs[picks[0]["index"]]["d"] if picks else None)
        if key in seen:
            continue
        seen.add(key)
        options = step_options(ap, legs, {
            "station": state["station"], "avail": state["avail"],
            "dlegs_today": state["legs_flown"], "dblk_today": state["block_flown"],
            "duty_report_utc": state["report_utc"], "hbt": start["hbt"],
            "last_origin": state.get("last_origin"),
            "last_equipment": state.get("last_equipment"),
        }, limit=None, exclude=exclude if state["day_number"] == start["day_number"] else ())
        for option in options["same_day"] + options["after_rest"]:
            day = state["day_number"] + int(option["after_rest"])
            destination = option["destination"]
            if day > last_day or (destination in visited and destination != dom):
                continue
            if len(picks) >= 8:
                continue
            net = legs[option["index"]]
            after_rest = option["after_rest"]
            earliest = state["avail"] + (Rules.DEBRIEF + Rules.MIN_REST + Rules.BRIEF if after_rest
                       else _operational_mct(ap, state) if state["legs_flown"] else 0)
            dep = (_rest_departure(net, earliest)[0] if after_rest else
                   _planned_departure_with_cci_delay(net, state['avail'], earliest)[0]
                   if option.get('cci_delay_minutes') else _next_dep_after(net, earliest))
            fresh = after_rest or not state["legs_flown"]
            next_state = {
                "station": destination, "avail": pairing_engine.arrival_at_departure(net, dep),
                "legs_flown": 1 if fresh else state["legs_flown"] + 1,
                "block_flown": net["blk"] if fresh else state["block_flown"] + net["blk"],
                "report_utc": dep - Rules.BRIEF if fresh else state["report_utc"], "day_number": day,
                "hbt": start["hbt"], "last_origin": net["o"],
                "last_equipment": net.get("ac") or net.get("fleet"),
            }
            following = picks + [{"index": option["index"], "after_rest": option["after_rest"],
                                  "cci_delay_minutes": option.get("cci_delay_minutes", 0)}]
            heapq.heappush(queue, (day, next_state["avail"], len(following), next(serial),
                                  next_state, following, visited | {destination}))
        if len(queue) > 20000:
            queue = heapq.nsmallest(10000, queue)
            heapq.heapify(queue)
    ranked = [item[1] for item in sorted(routes.values(), key=lambda item: item[0])]
    if ranked:
        fewest_extra = min(r["extra_days"] for r in ranked)
        ranked = [r for r in ranked if r["extra_days"] == fewest_extra]
    # Earliest home first, then a simpler alternative and different first
    # connections before filling the remaining slots in arrival order.
    chosen = ranked[:1]
    if ranked:
        simplest = min(ranked, key=lambda r: (r["extra_days"], r["legs_count"], r["steps"][-1]["arr"]))
        if simplest not in chosen:
            chosen.append(simplest)
    first_stops = {r["steps"][0]["leg"]["d"] for r in chosen}
    for route in ranked:
        stop = route["steps"][0]["leg"]["d"]
        if stop not in first_stops:
            chosen.append(route)
            first_stops.add(stop)
    chosen.extend(r for r in ranked if r not in chosen)
    return chosen[:limit]


def anchor_available(ap, disrupted_leg, kept_legs, available_local, *, cancelled=False):
    """The other shape a disruption takes: the planned leg is NOT flown —
    it cancelled, or it is going so late that what actually gets flown has
    to be searched for rather than assumed. The crew is still standing at
    the leg's ORIGIN, free from `available_local` (HHMM local there), and
    nothing about that leg is added to the duty day.

    Like anchor_arrival, a bare HHMM has no day component: it is anchored
    forward off the leg's own scheduled departure (a delay past midnight
    reads as an earlier clock time), and past whatever the crew last flew.
    Cancellation availability is on the cancelled leg’s local date.
    Returns (resume_station, resume_utc)."""
    origin = disrupted_leg["origin"]
    scheduled_dep_utc = _hhmm_to_dec(disrupted_leg["dep_local"]) - ap.off(origin)
    resume_utc = _hhmm_to_dec(available_local) - ap.off(origin)
    if not cancelled and resume_utc < scheduled_dep_utc:
        resume_utc += 24
    if kept_legs:
        last = kept_legs[-1]
        last_arr_utc = _hhmm_to_dec(last["arr_local"]) - ap.off(last["destination"])
        if cancelled:
            resume_utc = max(resume_utc, last_arr_utc)
        while resume_utc < last_arr_utc:
            resume_utc += 24
    return origin, resume_utc


def recover_from_disruption(seq, dom, ap, legs, duty_day, leg_index,
                             actual_destination, actual_arrival_local, budget=8.0,
                             max_extra_days=2, drop_disrupted=False, availability_same_day=False):
    """The leg at (duty_day, leg_index) is the one that diverted/overran —
    actual_destination/actual_arrival_local (HHMM local at that station) is
    where the pilot really ended up and when. Unlike apply_leg_edit, this
    doesn't validate a single hypothetical replacement leg — it treats the
    disruption as an established fact, then searches FORWARD from that real
    point in space/time for a legal multi-leg path back to `dom`.

    Widens the target total-duty-period count one day at a time (up to
    max_extra_days beyond the original pairing's own length) if the
    original length yields nothing — a disruption can legitimately cost an
    extra day to recover from.

    Returns (candidates, violations). Every candidate is already
    verify_from()-clean by construction — there's no illegal-but-
    confirmable state here the way a manual leg edit can produce, so callers
    don't need a confirm/reject step, just "pick one." candidates carry the
    seed state (day_number/dlegs_today/dblk_today/duty_report_utc/
    total_days) needed later by apply_recovery to correctly splice/render
    whichever one gets accepted.
    """
    days = seq.get("duty_days") or []
    day_idx = next((i for i, d in enumerate(days) if d["duty_day"] == duty_day), None)
    if day_idx is None:
        return [], ["duty_day not found"]
    day = days[day_idx]
    legs_this_day = day.get("legs") or []
    if leg_index < 0 or leg_index >= len(legs_this_day):
        return [], ["leg_index out of range"]

    actual_destination = (actual_destination or "").strip().upper()
    if not actual_destination or not ap.known(actual_destination):
        return [], [f"unknown station: {actual_destination!r}"]

    disrupted_leg = legs_this_day[leg_index]
    kept_legs = legs_this_day[:leg_index]
    try:
        if drop_disrupted:
            # Never flown, so it costs the duty day nothing and leaves the
            # crew where they started.
            actual_destination, actual_arrival_utc = anchor_available(
                ap, disrupted_leg, kept_legs, actual_arrival_local, cancelled=availability_same_day,
            )
            original_dep_utc, actual_leg_block = actual_arrival_utc, 0.0
        else:
            original_dep_utc, actual_arrival_utc, actual_leg_block = anchor_arrival(
                ap, disrupted_leg, actual_destination, actual_arrival_local,
            )
    except (ValueError, KeyError) as e:
        return [], [f"invalid disruption data: {e}"]

    if kept_legs:
        first = kept_legs[0]
        rpt_utc = _hhmm_to_dec(first["dep_local"]) - ap.off(first["origin"]) - Rules.BRIEF
    else:
        rpt_utc = original_dep_utc - Rules.BRIEF

    dblk_so_far = sum(_bid_or_hhmm_span_to_dec(l) for l in kept_legs) + actual_leg_block
    dlegs_so_far = len(kept_legs) + (0 if drop_disrupted else 1)
    day_number = duty_day
    original_total_days = days[-1]["duty_day"] if days else duty_day
    floor_days = max(original_total_days, duty_day)

    # The budget has to leave room to fly, not just to finish. Seeded on
    # the pairing's last day with a budget of that same day, the search
    # returns before expanding a single leg — which is why a disruption on
    # day 4 of 4 produced nothing at all until the search was allowed a
    # further day. Ending early is fine (exact_days is off), so the extra
    # day costs nothing when it is not needed.
    floor_days = max(floor_days, day_number + 1)
    candidates, tried = [], []
    for total_days in range(floor_days, floor_days + max_extra_days + 1):
        tried.append(total_days)
        search = pairing_engine.Search(legs, ap, total_days, budget)
        chains = search.run_from(actual_destination, actual_arrival_utc, dom, day_number,
                                  dlegs_so_far, dblk_so_far, rpt_utc, total_days,
                                  not_reported=drop_disrupted and not kept_legs)
        for chain in chains:
            bad = pairing_engine.verify_from(
                legs, ap, chain, dom, actual_destination, actual_arrival_utc,
                day_number, dlegs_so_far, dblk_so_far, rpt_utc, total_days,
            )
            if bad:
                continue
            steps, _ = pairing_engine.walk_from(
                legs, ap, chain, actual_destination, actual_arrival_utc,
                day_number, dlegs_so_far, dblk_so_far, rpt_utc,
            )
            block = sum(legs[i]["blk"] for i in chain)
            lpd = pairing_engine.legs_per_day(steps)
            candidates.append({
                "chain": list(chain), "block": round(block, 2),
                "dacv": round(block / total_days, 3) if total_days else 0,
                "legs_per_day": lpd,
                "routing": [actual_destination] + [legs[i]["d"] for i in chain],
                "total_days": total_days, "day_number": day_number,
                "dlegs_today": dlegs_so_far, "dblk_today": dblk_so_far,
                "duty_report_utc": rpt_utc,
                # Where and when the chain resumes from, so a caller can
                # walk it again without re-deriving the anchor.
                "resume_station": actual_destination,
                "resume_utc": actual_arrival_utc,
            })
        if candidates:
            break

    if not candidates:
        return [], [
            f"no legal way back to {dom} found from {actual_destination} within "
            f"{'/'.join(map(str, tried))} total duty period(s)"
        ]
    candidates.sort(key=lambda c: -c["dacv"])
    return candidates, []


def apply_recovery(seq, dom, ap, legs, duty_day, leg_index, actual_destination,
                    actual_arrival_local, chain, day_number, dlegs_today, dblk_today,
                    duty_report_utc, total_days, drop_disrupted=False, availability_same_day=False):
    """Splices an accepted recover_from_disruption() candidate onto the
    sequence: the disrupted leg is rewritten to its real outcome, everything
    after it that same day is dropped (same truncation apply_leg_edit
    already does), and the chosen continuation chain replaces it — spanning
    however many new duty days it needs, not just one."""
    days = seq.get("duty_days") or []
    day_idx = next((i for i, d in enumerate(days) if d["duty_day"] == duty_day), None)
    if day_idx is None:
        return None, ["duty_day not found"]
    day = days[day_idx]
    legs_this_day = day.get("legs") or []
    if leg_index < 0 or leg_index >= len(legs_this_day):
        return None, ["leg_index out of range"]

    disrupted_leg = legs_this_day[leg_index]
    kept_legs = legs_this_day[:leg_index]
    actual_destination = (actual_destination or "").strip().upper()

    try:
        if drop_disrupted:
            actual_destination, actual_arrival_utc = anchor_available(
                ap, disrupted_leg, kept_legs, actual_arrival_local, cancelled=availability_same_day,
            )
            original_dep_utc, actual_leg_block = actual_arrival_utc, 0.0
        else:
            original_dep_utc, actual_arrival_utc, actual_leg_block = anchor_arrival(
                ap, disrupted_leg, actual_destination, actual_arrival_local,
            )
    except (ValueError, KeyError) as e:
        return None, [f"invalid disruption data: {e}"]

    prefix_steps = []
    for l in kept_legs:
        prefix_steps.append(dict(
            day=duty_day,
            leg=dict(f=l["flight_number"], o=l["origin"], d=l["destination"],
                      blk=_bid_or_hhmm_span_to_dec(l), fleet=l.get("equipment", ""), ac=l.get("equipment", "")),
            dep=_hhmm_to_dec(l["dep_local"]) - ap.off(l["origin"]),
            arr=_hhmm_to_dec(l["arr_local"]) - ap.off(l["destination"]),
        ))
    # A leg that never flew leaves no trace on the rebuilt day — writing it
    # in anyway is what produced the ORIGIN-ORIGIN phantom leg.
    if not drop_disrupted:
        prefix_steps.append(dict(
            day=duty_day,
            leg=dict(f=disrupted_leg.get("flight_number", ""), o=disrupted_leg["origin"],
                      d=actual_destination, blk=actual_leg_block,
                      fleet=disrupted_leg.get("equipment", ""), ac=disrupted_leg.get("equipment", "")),
            dep=original_dep_utc, arr=actual_arrival_utc,
        ))

    continuation_steps, continuation_rests = pairing_engine.walk_from(
        legs, ap, chain, actual_destination, actual_arrival_utc,
        day_number, dlegs_today, dblk_today, duty_report_utc,
    )
    if not continuation_steps:
        return None, ["empty recovery chain"]

    all_steps = prefix_steps + continuation_steps
    rendered_days = pbs_build.days_from_steps(ap, all_steps, continuation_rests, dom)

    lines = pbs_format.sequence_lines(9999, rendered_days, 1, [])
    text = "\n".join(lines) + "\n"
    reparsed = pbs_parser.parse_pbs(text)
    if not reparsed or not reparsed[0]["duty_days"]:
        return None, ["internal error: could not reconstruct the recovered days"]
    new_days = reparsed[0]["duty_days"]
    # Number the rendered days by position, counting up from the day the
    # splice starts on. NOT from the steps' own `day` values: those come
    # from walk_from's internal counter, which is seeded a day ahead when
    # the crew rests before resuming. Right for the engine, wrong as a
    # label — a pairing's day numbers are positions in a list, and a
    # position is never skipped. Reading them straight through produced
    # trips numbered DAY 1, DAY 3, DAY 4 whose flying was in fact
    # continuous: day 1 landing at MCO and "day 3" departing it.
    for offset, rday in enumerate(new_days):
        rday["duty_day"] = duty_day + offset

    new_seq = copy.deepcopy(seq)
    new_seq["duty_days"] = days[:day_idx] + new_days
    _renumber(new_seq)
    return new_seq, []


def find_network_leg_after(legs, origin, destination, earliest_utc, flight_number=None):
    """Like find_network_leg, but only considers a departure at/after
    earliest_utc — wrapping the leg's own dep forward by 24h as many times
    as needed, since a leg's dep is a bare hour-of-day with no day
    component of its own. Returns (leg, wrapped_dep_utc) or (None, None)."""
    origin = (origin or "").strip().upper()
    destination = (destination or "").strip().upper()
    candidates = [l for l in legs if l["o"] == origin and l["d"] == destination]
    if flight_number:
        fn = str(flight_number).strip()
        exact = [l for l in candidates if l["f"] == fn]
        if exact:
            candidates = exact
    if not candidates:
        return None, None
    best_leg, best_dep = None, None
    for l in candidates:
        dep = l["dep"]
        while dep < earliest_utc:
            dep += 24
        if best_dep is None or dep < best_dep:
            best_leg, best_dep = l, dep
    return best_leg, best_dep


def _prefix_rest_state(days, day_idx, duty_day, leg_index, ap, rest_start_local,
                       report_local=None):
    """Shared setup for retry_shifted_plan/day_scoped_recovery/
    apply_day_patch: this day's still-valid legs before leg_index, and the
    earliest legal report time for whatever comes next, anchored off
    rest_start_local (when duty actually ended) wrapped forward to be no
    earlier than the last thing that actually flew before it.

    report_local is the other way in, and it exists for the most ordinary
    disruption there is: the pilot has not signed in yet and is simply
    reporting late. There is no completed duty to rest off, so
    rest_start + MIN_REST is the wrong question — it would answer a 14:45
    report with "earliest report 00:45 tomorrow" and scrub a day that is
    perfectly legal to fly. When given, it IS the earliest report, used
    directly.

    The two are mutually exclusive: rest_start_local says duty ended and
    rest is being served, report_local says duty has not begun.
    """
    day = days[day_idx]
    legs_this_day = day.get("legs") or []
    kept_legs = legs_this_day[:leg_index]
    if kept_legs:
        last = kept_legs[-1]
        rest_station = last["destination"]
        last_arr_utc = _hhmm_to_dec(last["arr_local"]) - ap.off(last["destination"])
    elif day_idx > 0 and (days[day_idx - 1].get("legs") or []):
        prev_last = days[day_idx - 1]["legs"][-1]
        rest_station = prev_last["destination"]
        last_arr_utc = _hhmm_to_dec(prev_last["arr_local"]) - ap.off(prev_last["destination"])
    else:
        pending0 = legs_this_day[leg_index]
        rest_station = pending0["origin"]
        last_arr_utc = _hhmm_to_dec(pending0["dep_local"]) - ap.off(pending0["origin"])

    if report_local is not None:
        # Reporting late off a rest that is already complete. Still wrapped
        # forward past whatever last flew, so a report time that reads
        # earlier in the clock than the previous arrival lands on the right
        # day rather than in the past.
        earliest_report_utc = _hhmm_to_dec(report_local) - ap.off(rest_station)
        while earliest_report_utc < last_arr_utc:
            earliest_report_utc += 24
        return kept_legs, rest_station, earliest_report_utc

    raw_rest_start_utc = _hhmm_to_dec(rest_start_local) - ap.off(rest_station)
    rest_start_utc = raw_rest_start_utc
    while rest_start_utc < last_arr_utc:
        rest_start_utc += 24
    earliest_report_utc = rest_start_utc + Rules.MIN_REST
    return kept_legs, rest_station, earliest_report_utc


def _step_matched_leg(ap, legs, pl, t, prev_origin, dlegs, dblk, rep, hbt):
    """Try to place originally-planned leg `pl` next in a shifted replay,
    given engine state (t=prev arrival UTC, prev_origin, and the current
    duty period's dlegs/dblk/rep). Prefers a same-day continuation at the
    leg's next real occurrence; falls back to overnight if the same-day
    connection doesn't fit legally — mirrors Search._search's own dfs
    branch logic, just picking a real leg via find_network_leg_after
    instead of exploring every candidate.

    Returns (net_leg, dep, arr, new_dlegs, new_dblk, new_rep, is_overnight)
    or None if no legal placement exists at all."""
    if dlegs < Rules.MAX_LEGS_DAY:
        m = mct_after_arrival(ap, prev_origin, pl["origin"])
        net_leg, dep = find_network_leg_after(legs, pl["origin"], pl["destination"], t + m, pl.get("flight_number"))
        if net_leg is not None and dep - t <= max_sit_at(ap, pl["origin"]):
            nb = dblk + net_leg["blk"]
            if nb <= min(Rules.MAX_DUTY_BLOCK, table_a(rep + hbt)):
                arr = pairing_engine.arrival_at_departure(net_leg, dep)
                if (arr + Rules.DEBRIEF) - rep <= table_b(rep + hbt, dlegs + 1):
                    return net_leg, dep, arr, dlegs + 1, nb, rep, False
    net_leg, dep = find_network_leg_after(
        legs, pl["origin"], pl["destination"],
        t + Rules.DEBRIEF + Rules.MIN_REST + Rules.BRIEF, pl.get("flight_number"),
    )
    if net_leg is None:
        return None
    nrep = dep - Rules.BRIEF
    if net_leg["blk"] > min(Rules.MAX_DUTY_BLOCK, table_a(nrep + hbt)):
        return None
    arr = pairing_engine.arrival_at_departure(net_leg, dep)
    if (arr + Rules.DEBRIEF) - nrep > table_b(nrep + hbt, 1):
        return None
    return net_leg, dep, arr, 1, net_leg["blk"], nrep, True


def retry_shifted_plan(seq, dom, ap, legs, duty_day, leg_index, rest_start_local,
                       report_local=None):
    """The pilot's disruption is: everything from (duty_day, leg_index)
    onward didn't fly as planned — duty ended instead, at rest_start_local.
    Tries to replay the ENTIRE remainder of the original sequence — every
    still-pending leg, on this day and every day after it — using the SAME
    flight numbers, each found at its next real legal occurrence, chained
    through the same day/overnight legality checks the original plan
    itself implied. This is the cheap, most-likely-correct fix: same plan,
    just later — matching the real-world pattern of a delayed flight timing
    out into rest, then flying the same flight number's next scheduled
    occurrence the following day.

    Returns (new_seq, None) on full success — every remaining leg matched
    and reconnected legally.
    Returns (None, failure) if some leg couldn't be matched or wouldn't
    connect legally, where failure = {"duty_day", "leg_index",
    "target_station"} — target_station is that ORIGINAL day's own final
    destination, for day_scoped_recovery to aim at instead.
    """
    days = seq.get("duty_days") or []
    day_idx = next((i for i, d in enumerate(days) if d["duty_day"] == duty_day), None)
    if day_idx is None:
        return None, {"duty_day": duty_day, "leg_index": leg_index, "target_station": None}
    day = days[day_idx]
    legs_this_day = day.get("legs") or []
    if leg_index < 0 or leg_index >= len(legs_this_day):
        return None, {"duty_day": duty_day, "leg_index": leg_index, "target_station": None}

    try:
        kept_legs, _rest_station, earliest_report_utc = _prefix_rest_state(
            days, day_idx, duty_day, leg_index, ap, rest_start_local,
            report_local=report_local,
        )
    except (ValueError, KeyError):
        return None, {"duty_day": duty_day, "leg_index": leg_index, "target_station": None}

    day_end_station = {duty_day: legs_this_day[-1]["destination"]}
    pending = [(duty_day, i, l) for i, l in enumerate(legs_this_day) if i >= leg_index]
    for d in days[day_idx + 1:]:
        dl = d.get("legs") or []
        if dl:
            day_end_station[d["duty_day"]] = dl[-1]["destination"]
        pending += [(d["duty_day"], i, l) for i, l in enumerate(dl)]
    if not pending:
        return None, {"duty_day": duty_day, "leg_index": leg_index, "target_station": None}

    hbt = ap.off(dom)
    matched = []
    t = prev_origin = None
    dlegs, dblk, rep = 0, 0.0, earliest_report_utc

    for orig_day, orig_idx, pl in pending:
        target_station = day_end_station.get(orig_day)
        if t is None:
            net_leg, dep = find_network_leg_after(
                legs, pl["origin"], pl["destination"], earliest_report_utc + Rules.BRIEF, pl.get("flight_number"),
            )
            if net_leg is None:
                return None, {"duty_day": orig_day, "leg_index": orig_idx, "target_station": target_station}
            arr = pairing_engine.arrival_at_departure(net_leg, dep)
            dlegs, dblk, rep = 1, net_leg["blk"], earliest_report_utc
            overnight = False
        else:
            step = _step_matched_leg(ap, legs, pl, t, prev_origin, dlegs, dblk, rep, hbt)
            if step is None:
                return None, {"duty_day": orig_day, "leg_index": orig_idx, "target_station": target_station}
            net_leg, dep, arr, dlegs, dblk, rep, overnight = step
        matched.append(dict(leg=net_leg, dep=dep, arr=arr, overnight=overnight))
        t, prev_origin = arr, pl["origin"]

    # ---- render the fully-matched replay, then reparse through pbs_parser
    # so it lands in exactly the format a real generate/edit would produce ----
    kept_last_arr_utc = None
    if kept_legs:
        last = kept_legs[-1]
        kept_last_arr_utc = _hhmm_to_dec(last["arr_local"]) - ap.off(last["destination"])
    elif day_idx > 0 and (days[day_idx - 1].get("legs") or []):
        prev_last = days[day_idx - 1]["legs"][-1]
        kept_last_arr_utc = _hhmm_to_dec(prev_last["arr_local"]) - ap.off(prev_last["destination"])

    steps, rests, day_ctr = [], [], duty_day + 1
    for idx, m in enumerate(matched):
        if idx == 0:
            if kept_last_arr_utc is not None:
                rests.append((m["dep"] - Rules.BRIEF) - (kept_last_arr_utc + Rules.DEBRIEF))
        elif m["overnight"]:
            day_ctr += 1
            rests.append((m["dep"] - Rules.BRIEF) - (steps[-1]["arr"] + Rules.DEBRIEF))
        steps.append(dict(day=day_ctr, leg=m["leg"], dep=m["dep"], arr=m["arr"]))

    prefix_steps = []
    for l in kept_legs:
        prefix_steps.append(dict(
            day=duty_day,
            leg=dict(f=l["flight_number"], o=l["origin"], d=l["destination"],
                      blk=_bid_or_hhmm_span_to_dec(l), fleet=l.get("equipment", ""), ac=l.get("equipment", "")),
            dep=_hhmm_to_dec(l["dep_local"]) - ap.off(l["origin"]),
            arr=_hhmm_to_dec(l["arr_local"]) - ap.off(l["destination"]),
        ))
    all_steps = prefix_steps + steps
    rendered_days = pbs_build.days_from_steps(ap, all_steps, rests, dom)

    lines = pbs_format.sequence_lines(9999, rendered_days, 1, [])
    text = "\n".join(lines) + "\n"
    reparsed = pbs_parser.parse_pbs(text)
    if not reparsed or not reparsed[0]["duty_days"]:
        return None, {"duty_day": duty_day, "leg_index": leg_index, "target_station": None}
    new_days = reparsed[0]["duty_days"]
    # Number the rendered days by position, counting up from the day the
    # splice starts on. NOT from the steps' own `day` values: those come
    # from walk_from's internal counter, which is seeded a day ahead when
    # the crew rests before resuming. Right for the engine, wrong as a
    # label — a pairing's day numbers are positions in a list, and a
    # position is never skipped. Reading them straight through produced
    # trips numbered DAY 1, DAY 3, DAY 4 whose flying was in fact
    # continuous: day 1 landing at MCO and "day 3" departing it.
    for offset, rday in enumerate(new_days):
        rday["duty_day"] = duty_day + offset

    new_seq = copy.deepcopy(seq)
    new_seq["duty_days"] = days[:day_idx] + new_days
    _renumber(new_seq)
    return new_seq, None


def day_scoped_recovery(seq, dom, ap, legs, duty_day, leg_index, rest_start_local,
                         budget=8.0, max_extra_days=1, report_local=None):
    """When retry_shifted_plan() fails on the SAME day the disruption itself
    happened on (the common case — the very next leg after the disruption
    can't be flown as planned), this searches for a legal way to reach that
    day's ORIGINAL final destination instead of replaying the exact plan —
    a narrower goal than recover_from_disruption (which searches all the
    way back to `dom`), so the rest of the original trip can still be
    reattached unchanged via apply_day_patch. Falls back to targeting `dom`
    itself if the original destination genuinely isn't reachable that day —
    landing somewhere sensible beats no answer at all.

    NOTE: scoped to duty_day == the original disruption day. If
    retry_shifted_plan instead fails on a LATER day (a rarer case — the
    shifted plan worked for a while, then broke further downstream), the
    caller should fall back to recover_from_disruption/apply_recovery (the
    whole-trip search) rather than calling this — reattaching "the rest of
    the trip unchanged" only makes sense when nothing after this exact day
    needed to shift in the first place.

    Returns (candidates, target_station, reached_target).
    """
    days = seq.get("duty_days") or []
    day_idx = next((i for i, d in enumerate(days) if d["duty_day"] == duty_day), None)
    if day_idx is None:
        return [], None, False
    day = days[day_idx]
    legs_this_day = day.get("legs") or []
    if leg_index < 0 or leg_index >= len(legs_this_day) or not legs_this_day:
        return [], None, False
    target_station = legs_this_day[-1]["destination"]

    try:
        _kept_legs, _rest_station, earliest_report_utc = _prefix_rest_state(
            days, day_idx, duty_day, leg_index, ap, rest_start_local,
            report_local=report_local,
        )
    except (ValueError, KeyError):
        return [], target_station, False

    pending0 = legs_this_day[leg_index]
    day_number = duty_day + 1
    dlegs_today, dblk_today, duty_report_utc = 0, 0.0, earliest_report_utc
    resume_station = pending0["origin"]
    resume_utc = earliest_report_utc + Rules.BRIEF

    def _search_for(target, total_days):
        search = pairing_engine.Search(legs, ap, total_days, budget)
        chains = search.run_from(resume_station, resume_utc, dom, day_number,
                                  dlegs_today, dblk_today, duty_report_utc,
                                  total_days, target=target)
        out = []
        for chain in chains:
            bad = pairing_engine.verify_from(
                legs, ap, chain, target, resume_station, resume_utc,
                day_number, dlegs_today, dblk_today, duty_report_utc, total_days,
            )
            if bad:
                continue
            steps, _ = pairing_engine.walk_from(
                legs, ap, chain, resume_station, resume_utc,
                day_number, dlegs_today, dblk_today, duty_report_utc,
            )
            block = sum(legs[i]["blk"] for i in chain)
            lpd = pairing_engine.legs_per_day(steps)
            out.append({
                "chain": list(chain), "block": round(block, 2),
                "dacv": round(block / total_days, 3) if total_days else 0,
                "legs_per_day": lpd,
                "routing": [resume_station] + [legs[i]["d"] for i in chain],
                "total_days": total_days, "day_number": day_number,
                "dlegs_today": dlegs_today, "dblk_today": dblk_today,
                "duty_report_utc": duty_report_utc,
            })
        out.sort(key=lambda c: -c["dacv"])
        return out

    for extra in range(max_extra_days + 1):
        candidates = _search_for(target_station, day_number + extra)
        if candidates:
            return candidates, target_station, True

    for extra in range(max_extra_days + 2):
        candidates = _search_for(dom, day_number + extra)
        if candidates:
            return candidates, dom, False

    return [], target_station, False


def apply_day_patch(seq, dom, ap, legs, duty_day, leg_index, rest_start_local,
                     chain, day_number, dlegs_today, dblk_today, duty_report_utc, total_days,
                     reattach=True, report_local=None):
    """Splices an accepted day_scoped_recovery() candidate onto the
    sequence for just the disrupted day. When `reattach` is True (pass
    day_scoped_recovery's own `reached_target` here — only reattach when
    the patch actually made it to that day's original planned destination),
    every ORIGINAL day after it comes along unchanged, renumbered to stay
    contiguous — unlike apply_recovery, which discards the rest of the
    trip. When `reached_target` was False (the search had to settle for
    `dom` instead), reattaching is skipped — the original later days
    assumed starting from a city we never actually reached, so there's
    nothing legitimate left to preserve; the patched trip just ends here,
    same as apply_recovery's whole-trip behavior.

    Even when reattach=True, this re-checks that the first reattached
    day's own report time still leaves legal rest after the patch's new
    (later) release — a day-scoped patch can shift the release later than
    the original plan assumed, which can retroactively break the very
    connection it's trying to preserve. Returns (None, [...]) rather than
    silently splicing in an illegal connection if so — the caller should
    fall back to the whole-trip recovery search instead."""
    days = seq.get("duty_days") or []
    day_idx = next((i for i, d in enumerate(days) if d["duty_day"] == duty_day), None)
    if day_idx is None:
        return None, ["duty_day not found"]
    day = days[day_idx]
    legs_this_day = day.get("legs") or []
    if leg_index < 0 or leg_index >= len(legs_this_day):
        return None, ["leg_index out of range"]

    try:
        kept_legs, _rest_station, earliest_report_utc = _prefix_rest_state(
            days, day_idx, duty_day, leg_index, ap, rest_start_local,
            report_local=report_local,
        )
    except (ValueError, KeyError) as e:
        return None, [f"invalid disruption data: {e}"]

    pending0 = legs_this_day[leg_index]
    resume_station = pending0["origin"]
    resume_utc = earliest_report_utc + Rules.BRIEF

    prefix_steps = []
    for l in kept_legs:
        prefix_steps.append(dict(
            day=duty_day,
            leg=dict(f=l["flight_number"], o=l["origin"], d=l["destination"],
                      blk=_bid_or_hhmm_span_to_dec(l), fleet=l.get("equipment", ""), ac=l.get("equipment", "")),
            dep=_hhmm_to_dec(l["dep_local"]) - ap.off(l["origin"]),
            arr=_hhmm_to_dec(l["arr_local"]) - ap.off(l["destination"]),
        ))

    patch_steps, patch_rests = pairing_engine.walk_from(
        legs, ap, chain, resume_station, resume_utc,
        day_number, dlegs_today, dblk_today, duty_report_utc,
    )
    if not patch_steps:
        return None, ["empty patch chain"]

    all_steps = prefix_steps + patch_steps
    rendered_days = pbs_build.days_from_steps(ap, all_steps, patch_rests, dom)

    lines = pbs_format.sequence_lines(9999, rendered_days, 1, [])
    text = "\n".join(lines) + "\n"
    reparsed = pbs_parser.parse_pbs(text)
    if not reparsed or not reparsed[0]["duty_days"]:
        return None, ["internal error: could not reconstruct the patched day(s)"]
    new_days = reparsed[0]["duty_days"]
    # Number the rendered days by position, counting up from the day the
    # splice starts on. NOT from the steps' own `day` values: those come
    # from walk_from's internal counter, which is seeded a day ahead when
    # the crew rests before resuming. Right for the engine, wrong as a
    # label — a pairing's day numbers are positions in a list, and a
    # position is never skipped. Reading them straight through produced
    # trips numbered DAY 1, DAY 3, DAY 4 whose flying was in fact
    # continuous: day 1 landing at MCO and "day 3" departing it.
    for offset, rday in enumerate(new_days):
        rday["duty_day"] = duty_day + offset

    patched_last_day = duty_day + len(new_days) - 1
    day_shift = patched_last_day - duty_day
    reattached = []
    if reattach:
        remaining_original = days[day_idx + 1:]
        if remaining_original:
            patch_release_utc = patch_steps[-1]["arr"] + Rules.DEBRIEF
            first_next = remaining_original[0]
            first_next_legs = first_next.get("legs") or []
            if first_next_legs:
                origin0 = first_next_legs[0]["origin"]
                try:
                    report_utc = _hhmm_to_dec(first_next["report"]) - ap.off(origin0)
                except (ValueError, KeyError, TypeError):
                    report_utc = None
                if report_utc is not None:
                    while report_utc < patch_release_utc:
                        report_utc += 24
                    rest = report_utc - patch_release_utc
                    if rest < Rules.MIN_REST - 1e-6:
                        return None, [
                            f"reattaching the rest of the original trip would leave only "
                            f"{rest:.2f}h rest before day {first_next['duty_day']} (min {Rules.MIN_REST}h) — "
                            f"the patch pushed the release too late for it to still connect legally"
                        ]
        for d in remaining_original:
            rd = copy.deepcopy(d)
            rd["duty_day"] = d["duty_day"] + day_shift
            reattached.append(rd)

    new_seq = copy.deepcopy(seq)
    new_seq["duty_days"] = days[:day_idx] + new_days + reattached
    _renumber(new_seq)
    return new_seq, []


def _bid_or_hhmm_span_to_dec(leg):
    """A kept (already-stored) leg's block field is a PBS bid-format string
    ("H.MM", e.g. "4.06" = 4h06m) written by pbs_format.bid(). Falls back to
    deriving it from dep/arr local times if block is missing or malformed —
    shouldn't happen for anything this app itself generated, but a
    hand-typed/edited PBS import is free-form text."""
    raw = (leg.get("block") or "").strip()
    if raw:
        try:
            h, m = raw.split(".")
            return int(h) + int(m) / 60
        except ValueError:
            pass
    try:
        dep = _hhmm_to_dec(leg["dep_local"])
        arr = _hhmm_to_dec(leg["arr_local"])
        span = arr - dep
        return span if span >= 0 else span + 24
    except (KeyError, ValueError):
        return 0.0


def extend_layover(seq, duty_day, resume_date):
    """Move upcoming duty dates together; retain all flight clocks and history."""
    from datetime import date, timedelta
    try:
        start = date.fromisoformat(seq.get('start_date') or '')
        resume = date.fromisoformat(resume_date)
    except (TypeError, ValueError):
        raise ValueError('Choose a trip start date and a valid resume date.')
    days = seq.get('duty_days') or []
    index = next((i for i, day in enumerate(days) if day.get('duty_day') == duty_day), None)
    if index is None or index + 1 >= len(days):
        raise ValueError('Choose a layover between two duty days.')
    current, following = days[index], days[index+1]
    before, after = current.get('legs') or [], following.get('legs') or []
    if not before or not after or before[-1]['destination'] != after[0]['origin']:
        raise ValueError('The next duty must start at the layover station.')
    def calendar(day, leg=None):
        item = leg or day['legs'][0]
        return int(str(item.get('da') or '').split('/')[-1]) if '/' in str(item.get('da') or '') else int(day['duty_day'])
    old_resume = start + timedelta(days=calendar(following)-1)
    extra = (resume-old_resume).days
    if not 1 <= extra <= 14:
        raise ValueError('Choose a resume date 1–14 days later than the current duty date.')
    updated = copy.deepcopy(seq)
    for day in updated['duty_days'][index+1:]:
        for leg in day.get('legs') or []:
            tag = str(leg.get('da') or '').split('/')[0] or str(day['duty_day'])
            leg['da'] = tag + '/' + str(calendar(day, leg)+extra)
        day['date'] = (start+timedelta(days=calendar(day)-1)).isoformat()
        if isinstance(day.get('release_day'), int):
            day['release_day'] += extra
    extended = updated['duty_days'][index]
    for record, key in ((extended, 'hotel_rest'), (updated, 'tafb')):
        if record.get(key):
            try:
                minutes = round(pbs_parser._pbs_duration_hours(record[key])*60) + extra*1440
                record[key] = f'{minutes//60}.{minutes%60:02d}'
            except (TypeError, ValueError):
                record.pop(key, None)
    updated['days'] = pbs_parser.sequence_calendar_days(updated)
    updated['layover_extensions'] = [x for x in updated.get('layover_extensions', [])
                                     if x.get('after_duty_day') != duty_day] + [dict(
        after_duty_day=duty_day, station=before[-1]['destination'], resume_date=resume.isoformat())]
    return updated, dict(station=before[-1]['destination'], previous_resume=old_resume.isoformat(),
                         resume_date=resume.isoformat(), extra_days=extra)
