"""Extract explicit operational runway callouts, excluding taxiway references."""
import re

_TOKEN = r'\d{1,2}[LRC]?'
_LIST = rf'({_TOKEN}(?:\s*(?:,|/|AND)\s*{_TOKEN})*)'


def normalize_runway(value):
    match = re.fullmatch(r'(\d{1,2})([LRC]?)', value.strip().upper())
    return f'{int(match[1]):02d}{match[2]}' if match else value.strip().upper()


def parse_atis_runways(text):
    text = text.upper()
    departures = set()
    arrivals = set()
    patterns = [
        (departures, rf'\b(?:DEPG|DEP(?:ART(?:ING|URE)S?)?)\s+(?:RWYS?|RUNWAYS?)?\s*{_LIST}'),
        (arrivals, rf'\b(?:LANDING|ARRIVING|ARRIVALS?)\s+(?:RWYS?|RUNWAYS?)?\s*{_LIST}'),
        (arrivals, rf'\b(?:APPROACH(?:ES)?|VISUAL|ILS|RNAV)\s+(?:RWYS?|RUNWAYS?)\s+{_LIST}'),
    ]
    for target, pattern in patterns:
        for match in re.finditer(pattern, text):
            target.update(normalize_runway(r) for r in re.findall(_TOKEN, match[1]))
    return departures, arrivals


def runway_confirmed(runway, callouts):
    runway = normalize_runway(runway)
    # A specific parallel does not imply its neighbour is open.
    return runway in callouts or runway[:2] in callouts
