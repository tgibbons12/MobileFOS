"""NAC position catalog and route qualification rules."""
POSITIONS = {
    '320I': dict(AUS=('EIQ','LA'), LAX=('EIQ','HI'), LGA=('LIQ','AE'),
                 MIA=('EIQ','LA'), PHX=('EIQ','HI'), RDU=('BIQ',), PHL=('BIQ',)),
    '737I': dict(AUS=('EIQ','LT'), LGA=('EIQ','LT'), RDU=('EIQ','LT'),
                 BOS=('EIQ','LA'), PHX=('EIQ','LA'), LAX=('EIQ','LA'),
                 MIA=('EIQ','LT')),
    'B756': dict(AUS=('LIQ','LA'), LGA=('LIQ','AE','LT'),
                 MIA=('LIQ','AE','LT'), PHX=('LIQ',)),
    'A339': dict(AUS=('LIQ','AE'), LAX=('LIQ','AE','AP'), LGA=('LIQ','AE','LA'),
                 MIA=('LIQ','AE','LA'), RDU=('LIQ','AE'), PHL=('LIQ','AE')),
}
LATIN_TERRAIN = frozenset('GUA TGU MEX SJO UIO BOG MDE'.split())
HAWAII = frozenset('HNL OGG KOA LIH ITO'.split())
ORDER = ('LT', 'LA', 'AE', 'AP', 'HI')


def position(base, fleet):
    return POSITIONS.get(fleet.upper().replace('/', ''), {}).get(base.upper())


def leg_tags(leg, tier):
    stations = {leg['o'], leg['d']}
    if stations & LATIN_TERRAIN:
        return {'LT'}
    region = leg.get('reg', '').strip().lower()
    if region in {'south america', 'central america'}:
        return {'LA'}
    if region == 'europe':
        return {'AE'}
    if region in {'asia', 'pacific', 'oceania', 'australia'}:
        return {'AP'}
    if stations & HAWAII and tier != 'LIQ':
        return {'HI'}
    return set()


def sequence_tags(legs, tier):
    tags = set().union(*(leg_tags(leg, tier) for leg in legs))
    if 'LT' in tags:
        tags.discard('LA')
    return [tag for tag in ORDER if tag in tags]


def can_cover(requirements, qualifications):
    held = set(qualifications)
    if 'LT' in held:
        held.update(('LA', 'EIQ'))
    if 'LIQ' in held:
        held.update(('EIQ', 'BIQ', 'HI'))
    if 'EIQ' in held:
        held.add('BIQ')
    return set(requirements) <= held

# Mainline list from FOM §21.9.3, excluding ASE per NAC policy.
AQ_STATIONS = frozenset('DCA ONT RNO SAN SFO TGU MEX LIH OGG UIO BOG STT SXM HKG EGE JAC GUA SJO MDE'.split())


def pairing_filter_fields(sequence):
    days = sequence['duty_days']
    legs = [leg for day in days for leg in day['legs']]
    stations = {leg[key] for leg in legs for key in ('origin', 'destination')}
    daytime_layover = any(
        inbound['destination'] == outbound['origin']
        and '0400' <= inbound['arr_local'] <= '1200'
        and '1600' <= outbound['dep_local'] <= '2359'
        for day, next_day in zip(days, days[1:])
        if day.get('hotel') and day['legs'] and next_day['legs']
        for inbound, outbound in [(day['legs'][-1], next_day['legs'][0])]
    )
    return {
        'leg_count': len(legs),
        'legs_per_day': len(legs) / max(1, len(days)),
        'aq_airports': sorted(stations & AQ_STATIONS),
        'split_duty': bool(sequence.get('split_duty') or daytime_layover),
    }
