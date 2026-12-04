"""Applied CG for the verified Rotate MD-80 XP11 mass model.

Constants verified against the installed MD-80-core findCG/adjustCGAndPayload
calculations. Cross-check applied masses AND physical zero-fuel CG before
returning a value. Never use the cockpit's pilot-entered trim CG.
See WebACARS/docs/research/ROTATE-MD80-DATAREFS.md.
"""
import math
EMPTY_KG = 35390.19921875
EMPTY_MOMENT = 844077.4375
LEMAC_M = 22.315093994140625
MAC_M = 4.026204586029053
ARMS = {
    'load_cargo_a_kg': 7.312659740447998,
    'load_cargo_b_kg': 11.696700096130371,
    'load_cargo_c_kg': 16.680179595947266,
    'load_cargo_d_kg': 29.23031997680664,
    'load_pass_fwd_kg': 12.552680015563965,
    'load_pass_aft_kg': 25.344120025634766,
}
FUEL_ARMS = (22.296119689941406, 23.97760009765625, 23.97760009765625)


LIMITS_LB={"F1":5837,"F2":3139,"A1":6383,"A2":3434}

LB_TO_KG=1/2.20462262
PAX_KG=87.56805419921875
FWD_SEATS,AFT_SEATS=85,80
# Native menu maxima; dispatch's effective four-zone limits also apply.
NATIVE_CARGO_KG=(1626.5880126953125,1531.3067626953125,3139.745849609375,3014.97265625)
CARGO_ARMS=tuple(ARMS['load_cargo_'+k+'_kg'] for k in 'abcd')
CAPS=tuple(min(native,LIMITS_LB[k]*LB_TO_KG) for native,k in zip(NATIVE_CARGO_KG,LIMITS_LB))


def _extreme(cargo,reverse):
    bins=[0.]*4
    for i in sorted(range(4),key=lambda i:CARGO_ARMS[i],reverse=reverse):
        bins[i]=min(cargo,CAPS[i]);cargo-=bins[i]
    return bins


def _moment(bins):return sum(m*a for m,a in zip(bins,CARGO_ARMS))


def _cargo_for_moment(cargo,wanted):
    # Start aft, then move only the mass needed to meet the requested moment.
    bins=_extreme(cargo,True)
    reduction=max(0.,_moment(bins)-wanted)
    for receiver in range(4):
        for donor in range(3,receiver,-1):
            gap=CARGO_ARMS[donor]-CARGO_ARMS[receiver]
            move=min(bins[donor],CAPS[receiver]-bins[receiver],reduction/gap)
            bins[donor]-=move;bins[receiver]+=move;reduction-=move*gap
    return bins


def _clamp(v):return max(0.,min(1.,v))


def gross_limits(kg):
    """Installed Rotate findGwCGLimits; not a universal MD-80 certification limit."""
    t=_clamp((kg-55353.90234375)/12931.03515625)
    return -.8+4.8*t,33.6-7.8*t


def zfw_limits(kg):
    """Installed Rotate findZfwCGLimits."""
    if kg>44500:
        t=_clamp((kg-44500)/10853.90234375)
        return 4-t,24-4.5*t
    t=_clamp((kg-31700)/12800)
    return 6-2*t,21+3*t


def plan(pax,cargo_lbs,fuel_lbs,target_tow_cg,preferred_fwd=None,tolerance=.1):
    values=[pax,cargo_lbs,fuel_lbs,target_tow_cg]
    if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in values):
        raise ValueError('Enter finite passenger/cargo/fuel and TOW aim CG values')
    if pax!=int(pax) or not 0<=pax<=FWD_SEATS+AFT_SEATS or cargo_lbs<0 or fuel_lbs<=0 or not 0<target_tow_cg<100:
        raise ValueError('Invalid Rotate loading request / TOW aim CG')
    if cargo_lbs>sum(LIMITS_LB.values()):raise ValueError('Cargo exceeds MD-80 WBD total limit')
    cargo=cargo_lbs*LB_TO_KG;fuel=fuel_lbs*LB_TO_KG
    if cargo>sum(CAPS)+1e-6:raise ValueError('Cargo exceeds supported Rotate/WBD compartment capacities')
    wing=min(4200.,fuel/2);tanks=(max(0.,fuel-2*wing),wing,wing)
    fuel_moment=sum(m*a for m,a in zip(tanks,FUEL_ARMS))
    zfw=EMPTY_KG+pax*PAX_KG+cargo;gw=zfw+fuel
    wanted=(LEMAC_M+MAC_M*target_tow_cg/100)*gw
    low=_moment(_extreme(cargo,False));high=_moment(_extreme(cargo,True))
    gw_low,gw_high=gross_limits(gw)
    z_low,z_high=zfw_limits(zfw)
    moment_low=max((LEMAC_M+MAC_M*gw_low/100)*gw,(LEMAC_M+MAC_M*z_low/100)*zfw+fuel_moment)
    moment_high=min((LEMAC_M+MAC_M*gw_high/100)*gw,(LEMAC_M+MAC_M*z_high/100)*zfw+fuel_moment)
    candidates=[]
    reachable=[]
    for fwd in range(max(0,int(pax)-AFT_SEATS),min(FWD_SEATS,int(pax))+1):
        aft=int(pax)-fwd
        base=EMPTY_MOMENT+PAX_KG*(fwd*ARMS['load_pass_fwd_kg']+aft*ARMS['load_pass_aft_kg'])+fuel_moment
        allowed_low=max(low,moment_low-base)
        allowed_high=min(high,moment_high-base)
        if allowed_low>allowed_high:continue
        reachable.extend([((base+x)/gw-LEMAC_M)/MAC_M*100 for x in (allowed_low,allowed_high)])
        cargo_moment=min(allowed_high,max(allowed_low,wanted-base))
        bins=_cargo_for_moment(cargo,cargo_moment)
        achieved=((base+_moment(bins))/gw-LEMAC_M)/MAC_M*100
        error=abs(achieved-target_tow_cg)
        zfw_cg=((base+_moment(bins)-fuel_moment)/zfw-LEMAC_M)/MAC_M*100
        candidates.append(dict(fwd=fwd,aft=aft,bins=bins,tanks=tanks,tow_cg=achieved,zfw_cg=zfw_cg,error=error))
    # Exact target first. Among equal CG solutions prefer aft cargo, then avoid
    # unnecessary passenger moves. No silent substitution of an unreachable aim.
    if not candidates:raise ValueError('No load solution inside Rotate GW/ZFW CG limits')
    preferred_fwd=pax/2 if preferred_fwd is None else preferred_fwd
    best=min(candidates,key=lambda c:(round(c['error'],7),-sum(c['bins'][2:]),-c['bins'][3],abs(c['fwd']-preferred_fwd)))
    if best['error']>tolerance:
        raise ValueError(f'TOW aim CG {target_tow_cg:.1f} unreachable with these loads; nearest {best["tow_cg"]:.1f}')
    best.update(target_tow_cg=target_tow_cg,pax_kg=PAX_KG,attainable_min=min(reachable),attainable_max=max(reachable))
    return best
