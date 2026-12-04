"""Scheduling equipment families and divisions from stored pack codes."""

_FAMILIES = {
    "A320": "320", "B737": "737", "E190": "190", "MD80": "S80", "MD8X": "S80",
    "B756": "756", "A330": "330", "A332": "330", "A333": "330", "A338": "330",
    "A339": "330", "B777": "777", "B772": "777", "B773": "777", "B77W": "777",
}


def scheduling_eqp(code):
    family, _, suffix = str(code or "").strip().upper().partition("/")
    if not suffix and len(family) >= 4 and family[-1] in {"D", "I"} and family[-2].isdigit():
        family, suffix = family[:-1], family[-1]
    return _FAMILIES.get(family, family), suffix if suffix in {"D", "I"} else ""
