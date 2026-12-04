"""Check source hash, retained vectors, climb reduction and drawn examples.

Usage: .venv/bin/python scripts/check_b737_field_climb_source.py MANUAL.pdf
"""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.import_b737_field_climb import extract,linear
from b737_field_climb import analyze_b737_field_climb,_atmosphere


def main():
    import pdfplumber
    source=Path(sys.argv[1]);root=Path(__file__).resolve().parents[1]
    data=json.loads((root/'b737_field_climb_tables.json').read_text())
    rebuilt=json.loads(json.dumps(extract(source)))
    assert rebuilt==data,'Source-derived data does not match the captured vectors'
    checked=0;largest_error=0
    with pdfplumber.open(source) as doc:
        for rating,field_page,climb_page,hi,lo in [('TO',25,35,90000,46000),
                ('TO1',67,77,82000,42000),('TO2',109,119,76000,40000)]:
            p=doc.pages[field_page-1]
            axes=[l for l in p.lines if l['linewidth']>=1.5 and l['top']>100]
            left=next(l for l in axes if 200<l['width']<220)
            right=next(l for l in axes if l['height']>300)
            x0,x1,x2=left['x0'],left['x1'],right['x0']
            # Independently follow the chart's printed worked-example arrows.
            trace=p.curves[59]['pts']
            oat=-60+(p.curves[56]['pts'][0][0]-x0)*130/(x1-x0)
            length=1200+(trace[0][0]-x1)*3000/(x2-x1)
            airport_y=p.curves[56]['pts'][1][1]
            errors=[abs(linear(c['pts'],p.curves[56]['pts'][0][0])-airport_y)
                    for c in p.curves[15:28]]
            pa=(-2+errors.index(min(errors)))*1000
            expected=40000+(right['bottom']-trace[-1][1])*48000/(right['bottom']-right['top'])
            answer=analyze_b737_field_climb(rating,120000,oat,pa,
                length/.3048,length/.3048,length/.3048,
                headwind_kts=20,slope_percent=1,lineup='NONE')
            assert answer['status']=='field_climb_only',answer
            field_error=abs(answer['field_limit_lbs']*.45359237-expected)
            assert field_error<100,(rating,field_error)
            q=doc.pages[climb_page-1]
            axes=[l for l in q.lines if l['linewidth']>=1.5 and l['top']>100]
            horizontal=next(l for l in axes if l['width']>200)
            vertical=next(l for l in axes if l['height']>400)
            curves=data['ratings'][rating]['climb']['curves']
            for i,alt in enumerate(range(-2000,10001,1000)):
                for x,y in q.curves[15+i]['pts']:
                    temp=-60+(x-horizontal['x0'])*130/horizontal['width']
                    expected=lo+(vertical['bottom']-y)*(hi-lo)/vertical['height']
                    actual=_atmosphere(curves,alt,temp)
                    assert actual is not None
                    error=abs(actual-expected);largest_error=max(largest_error,error)
                    assert error<=50.000001,(rating,alt,temp,error)
                    assert actual-50<=expected+1e-6
                    checked+=1
            print(rating,'worked field example deviation kg',round(field_error,2))
    print('All source vectors reproduce; checked',checked,'dense climb points; max deviation kg',round(largest_error,2))

if __name__=='__main__':main()
