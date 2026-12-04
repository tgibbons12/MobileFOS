"""Extract normal dry flap-1 nomographs from the user-supplied Boeing FPPM.

Usage: .venv/bin/python scripts/import_b737_field_climb.py MANUAL.pdf OUTPUT.json
Refuses to overwrite an existing output. Runtime calculations do not need PDFs.
"""
import argparse
import hashlib
import json
from pathlib import Path


def linear(points, x):
    for (a,b),(c,d) in zip(points,points[1:]):
        if a <= x <= c:
            return b if c == a else b+(d-b)*(x-a)/(c-a)
    raise ValueError('Point outside curve')


def simplify(points, tolerance):
    if len(points)<=2:return points
    errors=[abs(y-linear([points[0],points[-1]],x)) for x,y in points[1:-1]]
    if max(errors,default=0)<=tolerance:return [points[0],points[-1]]
    split=errors.index(max(errors))+1
    return simplify(points[:split+1],tolerance)[:-1]+simplify(points[split:],tolerance)


def intersections(a,b):
    found=[]
    for (x1,y1),(x2,y2) in zip(a,a[1:]):
        for (x3,y3),(x4,y4) in zip(b,b[1:]):
            dx,dy=x2-x1,y2-y1;ex,ey=x4-x3,y4-y3
            den=dx*ey-dy*ex
            if abs(den)<1e-10:continue
            t=((x3-x1)*ey-(y3-y1)*ex)/den
            u=((x3-x1)*dy-(y3-y1)*dx)/den
            if -1e-8<=t<=1+1e-8 and -1e-8<=u<=1+1e-8:
                found.append((x1+t*dx,y1+t*dy))
    return found


def extract(source):
    import pdfplumber
    result={'schema_version':1,'source_file':source.name,
            'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
            'aircraft':'737-800/CFM56-7B26','configuration':1,'surface':'DRY',
            'complete_takeoff_analysis':False,'ratings':{}}
    with pdfplumber.open(source) as doc:
        for rating,field_page,climb_page,climb_max,climb_min in [
                ('TO',25,35,90000,46000),('TO1',67,77,82000,42000),
                ('TO2',109,119,76000,40000)]:
            p=doc.pages[field_page-1];cs=p.curves
            assert len(cs)==68, (field_page,len(cs))
            axes=[l for l in p.lines if l['linewidth']>=1.5 and l['top']>100]
            left=next(l for l in axes if 200<l['width']<220)
            right=next(l for l in axes if l['height']>300)
            x0,x1,x2=left['x0'],left['x1'],right['x0']
            top,bottom=right['top'],right['bottom'];scale=(x2-x1)/3000
            tx=lambda x:-60+(x-x0)*130/(x1-x0)
            mass=lambda y:40000+(bottom-y)*48000/(bottom-top)
            def length(x):
                v=1200+(x-x1)/scale
                snap=round(v/200)*200
                return snap if abs(v-snap)<0.1 else v
            air={str(alt):[[tx(x),mass(y)] for x,y in cs[15+i]['pts']]
                 for i,alt in enumerate(range(-2000,10001,1000))}
            transfer=[[[length(x),mass(y)] for x,y in cs[i]['pts']] for i in range(29,42)]
            for curve in transfer:
                for pair in curve:
                    if abs(pair[1]-40000)<2:pair[1]=40000
                    if abs(pair[1]-88000)<2:pair[1]=88000
            env=[]
            for i,alt in enumerate(range(-2000,10001,1000)):
                hits=intersections(cs[15+i]['pts'],cs[28]['pts'])
                if not hits:
                    hits=[(x,y) for x,y in (cs[28]['pts'][0],cs[28]['pts'][-1])
                          if cs[15+i]['pts'][0][0]<=x<=cs[15+i]['pts'][-1][0]
                          and abs(linear(cs[15+i]['pts'],x)-y)<0.05]
                assert hits,(field_page,alt)
                env.append([alt,min(tx(x) for x,y in hits)])
            # Wind pane: source polylines are the 0..40 kt headwind guides.
            zero=cs[42]['pts'][0][1];head=cs[42]['pts'][-1][1]
            wind={}
            for curve in cs[42:56]:
                pts=[[40*(zero-y)/(zero-head),length(x)] for x,y in curve['pts']]
                ref=length(curve['pts'][0][0]);wind[ref]=pts
            thick=[l for l in p.lines if 0.5<l['linewidth']<0.7]
            slope_zero=next(l['top'] for l in thick if l['width']>200 and bottom+90<l['top']<bottom+100)
            # Same chart scaling: each 1% slope = width/30 PDF points.
            slope_scale=(x2-x1)/30
            slopes={}
            for l in thick:
                if l['height']<2 or l['width']<1:continue
                pts=[(l['x0'],l['top']),(l['x1'],l['bottom'])]
                # PDF line endpoints can run in either x direction.
                pts=[(l['pts'][0][0],l['pts'][0][1]),(l['pts'][1][0],l['pts'][1][1])]
                if min(y for x,y in pts)>=slope_zero-2*slope_scale-.02 and max(y for x,y in pts)<=slope_zero+2*slope_scale+.02:
                    zero_pts=[(x,y) for x,y in pts if abs(y-slope_zero)<.02]
                    if not zero_pts:continue
                    ref=length(zero_pts[0][0]);guide=slopes.setdefault(ref,[])
                    guide.extend([[-(y-slope_zero)/slope_scale,length(x)] for x,y in pts])
                if min(y for x,y in pts)>=zero-.02 and max(y for x,y in pts)<=zero+3*slope_scale+.02:
                    zero_pts=[(x,y) for x,y in pts if abs(y-zero)<.02]
                    if not zero_pts:continue
                    ref=length(zero_pts[0][0]);guide=wind.setdefault(ref,[])
                    guide.extend([[-(y-zero)/(2*slope_scale/10),length(x)] for x,y in pts])
            def guides(mapping):
                out=[]
                for ref,pts in sorted(mapping.items()):
                    if not 1199.9<=ref<=4200.1:continue
                    unique={round(x,5):y for x,y in pts}
                    out.append({'reference_length_m':ref,'points':sorted(unique.items())})
                return out
            q=doc.pages[climb_page-1];qc=q.curves;assert len(qc)==32
            axes=[l for l in q.lines if l['linewidth']>=1.5 and l['top']>100]
            horizontal=next(l for l in axes if l['width']>200)
            vertical=next(l for l in axes if l['height']>400)
            cx0,cx1=horizontal['x0'],horizontal['x1'];cy0,cy1=vertical['top'],vertical['bottom']
            ctx=lambda x:-60+(x-cx0)*130/(cx1-cx0)
            cmass=lambda y:climb_min+(cy1-y)*(climb_max-climb_min)/(cy1-cy0)
            climb={};full_count=reduced_count=0;max_error=0;climb_env=[]
            for i,alt in enumerate(range(-2000,10001,1000)):
                raw=[[ctx(x),cmass(y)] for x,y in qc[15+i]['pts']]
                reduced=simplify(raw,50.0)
                error=max(abs(y-linear(reduced,x)) for x,y in raw)
                assert error<=50.000001
                max_error=max(max_error,error);full_count+=len(raw);reduced_count+=len(reduced)
                climb[str(alt)]=reduced
                hits=intersections(qc[15+i]['pts'],qc[28]['pts'])
                if not hits:
                    hits=[(x,y) for x,y in (qc[28]['pts'][0],qc[28]['pts'][-1])
                          if qc[15+i]['pts'][0][0]<=x<=qc[15+i]['pts'][-1][0]
                          and abs(linear(qc[15+i]['pts'],x)-y)<0.05]
                assert hits,(climb_page,alt)
                climb_env.append([alt,min(ctx(x) for x,y in hits)])
            result['ratings'][rating]={
                'field':{'pdf_page':field_page,'airport_curves':air,'environment':env,
                         'transfer_curves':transfer,'reference_length_m':length(cs[29]['pts'][0][0]),
                         'wind_guides':guides(wind),'slope_guides':guides(slopes),
                         'chart_weight_min_kg':40000,'chart_weight_max_kg':88000,
                         'packs_off_add_kg':{'TO':350,'TO1':400,'TO2':450}[rating],
                         'engine_ai_sub_kg':{'TO':200,'TO1':200,'TO2':150}[rating],
                         'engine_wing_ai_sub_kg':{'TO':750,'TO1':750,'TO2':600}[rating]},
                'climb':{'pdf_page':climb_page,'curves':climb,'environment':climb_env,
                         'full_point_count':full_count,'reduced_point_count':reduced_count,
                         'max_vertical_reduction_error_kg':max_error,
                         'packs_off_add_kg':{'TO':1400,'TO1':1450,'TO2':1450}[rating],
                         'engine_ai_sub_kg':{'TO':250,'TO1':250,'TO2':200}[rating],
                         'engine_wing_ai_sub_kg':{'TO':1450,'TO1':1400,'TO2':1100}[rating]}}
    return result


def main():
    p=argparse.ArgumentParser();p.add_argument('manual',type=Path);p.add_argument('output',type=Path);args=p.parse_args()
    if args.output.exists():raise SystemExit('Output exists; back up and choose a new output path.')
    data=extract(args.manual);args.output.write_text(json.dumps(data,indent=2)+'\n')
    for rating,entry in data['ratings'].items():
        c=entry['climb'];print(rating,'climb points',c['full_point_count'],'->',c['reduced_point_count'],'max deviation kg',round(c['max_vertical_reduction_error_kg'],2))

if __name__=='__main__':main()
