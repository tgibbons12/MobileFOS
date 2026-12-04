"""Import numeric grids from the user-supplied AFM's pdftotext -layout output.

No manual PDF is redistributed. Keep source page provenance on every table.
"""
import json,re,sys
from pathlib import Path

def extract(text):
    out={'source':'AFM-2664, supplied 118-page performance extract','engine':'PW535E',
         'e1_applicability':'User-directed simulator assumption; not manufacturer-confirmed',
         'n1':[],'takeoff':[],'landing':[]}
    pages=text.split('\f')
    # N1 is in percent, at zero KIAS; retain missing cells, never extrapolate.
    for page_index,temps in [(0,[list(range(-40,1,5)),list(range(5,46,5))]),(1,[list(range(-35,-14,5)),list(range(-10,6,5))])]:
        groups=[];current=[]
        for line in pages[page_index].splitlines():
            tokens=line.split()
            if tokens and re.fullmatch(r'-?\d+',tokens[0]) and len(tokens)>2 and all(re.fullmatch(r'\d+\.\d|\-',t) for t in tokens[1:]):
                if tokens[0]=='-1000' and current:groups.append(current);current=[]
                current.append(tokens)
        if current:groups.append(current)
        assert len(groups)==2
        for group,columns in zip(groups,temps):
            for row in group:
                assert len(row)==len(columns)+1
                for temp,value in zip(columns,row[1:]):
                    out['n1'].append({'ice':bool(page_index),'altitude_ft':int(row[0]),'temperature_c':temp,'n1':None if value=='-' else float(value),'pdf_page':page_index+1})
    for page_index,page in enumerate(pages):
        if 'SIMPLIFIED TAKEOFF ANALYSIS' in page and 'TAKEOFF WEIGHT (kg)' in page:
            flap=re.search(r'FLAP\s+([12])',page);ice=re.search(r'ICE PROTECTION.*?\)\s+(OFF|ON)',page)
            alt=re.search(r'Airport Pressure Altitude:\s*(-?\d+)\s*ft',page)
            if not (flap and ice and alt):raise ValueError('Unrecognized takeoff heading on PDF page '+str(page_index+1))
            lines=page.splitlines();table={'flap':flap[1],'ice':ice[1]=='ON','altitude_ft':int(alt[1]),'pdf_page':page_index+1,'rows':[]}
            weights=[6000,6400,6800,7200,7600,8000,8340]
            for index,line in enumerate(lines[:-1]):
                tokens=line.split();speeds=lines[index+1].split()
                if len(tokens)==9 and re.fullmatch(r'-?\d+',tokens[0]) and -40<=int(tokens[0])<=52 and len(speeds)==7 and all(re.fullmatch(r'\d+/\d+/\d+|-',v) for v in speeds):
                    values=[None if v=='-' else int(v) for v in tokens[1:]]
                    for w,d,sp in zip(weights,values[:7],speeds):
                        table['rows'].append({'temperature_c':int(tokens[0]),'weight_kg':w,'distance_m':d,'speeds':None if sp=='-' else list(map(int,sp.split('/'))),'limited_weight_kg':values[-1]})
                if tokens[:1]==['VFS'] and len(tokens)==8:table['vfs']={str(w):(None if v=='-' else int(v)) for w,v in zip(weights,tokens[1:])}
            if not table['rows']:raise ValueError('Empty takeoff table at '+str(page_index+1))
            out['takeoff'].append(table)
        if 'UNFACTORED LANDING DISTANCE (m)' in page and 'PW535E ENGINES' in page:
            flap=re.search(r'FLAP\s+(FULL|3)',page)
            if not flap:raise ValueError('Missing landing flap')
            ice='WINGSTAB ON' in page
            altitudes=None
            for line in page.splitlines():
                values=re.findall(r'(-?\d+)\s*ft',line)
                if len(values)==2:altitudes=list(map(int,values))
                tokens=line.split()
                if altitudes and len(tokens)==9 and all(re.fullmatch(r'\d+',t) for t in tokens) and 5600<=int(tokens[0])<=8200:
                    for j,alt in enumerate(altitudes):
                        for k,wind in enumerate([-10,0,10,20]):out['landing'].append({'flap':flap[1],'wingstab_ice':ice,'altitude_ft':alt,'headwind_kt':wind,'weight_kg':int(tokens[0]),'distance_m':int(tokens[1+j*4+k]),'pdf_page':page_index+1})
    return out

if __name__=='__main__':
    data=extract(Path(sys.argv[1]).read_text())
    Path(sys.argv[2]).write_text(json.dumps(data,indent=2)+'\n')
    print('N1 cells:',len(data['n1']),'takeoff grids:',len(data['takeoff']),'landing cells:',len(data['landing']))
