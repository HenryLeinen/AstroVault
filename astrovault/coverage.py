"""Offline numbered-catalog coverage by explicit target designation, not sky footprint."""
import json
import re
from functools import lru_cache
from pathlib import Path

CATALOGS = {'messier':('Messier','M',110),'ngc':('NGC','NGC',7840),
            'caldwell':('Caldwell','C',109),'ic':('IC','IC',5386)}

def normal(text):
    return re.sub(r'[^a-z0-9]','',str(text).lower())

def identifiers(text):
    result=set()
    for prefix,n in re.findall(r'(?<![A-Z0-9])(?:((?:MESSIER|CALDWELL|NGC|IC|M|C)))[\s_-]*0*(\d+)(?![A-Z0-9])',str(text).upper()):
        prefix={'MESSIER':'M','CALDWELL':'C'}.get(prefix,prefix)
        result.add(prefix+str(int(n)))
    return result

@lru_cache(maxsize=1)
def reference():
    return json.loads((Path(__file__).parent/'data/catalog-aliases.json').read_text(encoding='utf-8'))

@lru_cache(maxsize=1)
def declinations():
    return json.loads((Path(__file__).parent/'data/catalog-declinations.json').read_text(encoding='utf-8'))['declinations']

def reachable(catalog,settings):
    """Which entries climb to the minimum altitude at home: ({number}, facts), or (None, None) without a home position.

    An object is highest when it crosses the meridian, at 90° minus the difference between its declination and the
    latitude. Horizon obstructions, season and the length of the night are not considered."""
    latitude=settings.get('home_latitude')
    if latitude is None:return None,None
    altitude=settings.get('min_altitude_degrees',0);values=declinations()[catalog]
    numbers={n for n,dec in enumerate(values,1) if dec is not None and 90-abs(latitude-dec)>=altitude}
    return numbers,{'min_altitude':altitude,'unknown':values.count(None),'dec_min':max(-90,latitude-90+altitude),'dec_max':min(90,latitude+90-altitude)}

@lru_cache(maxsize=4)
def entries(catalog):
    if catalog not in CATALOGS:raise ValueError('Unknown catalog')
    _,prefix,total=CATALOGS[catalog];data=reference();result=[]
    reverse={}
    for source,p in [('messier','M'),('caldwell','C')]:
        for n,refs in data[source].items():
            for ref in refs:reverse.setdefault(normal(ref),set()).add(normal(p+n))
    for number in range(1,total+1):
        label=f'{prefix} {number}';aliases=data.get(catalog,{}).get(str(number),[])
        tokens={normal(label)}|{normal(a) for a in aliases}
        # Direct cross-identifications only: do not merge different objects in a
        # compound Caldwell field via transitive alias closure.
        tokens |= set().union(*(reverse.get(token,set()) for token in list(tokens)))
        result.append({'number':number,'name':label,'aliases':aliases,'tokens':tokens})
    return result

def summarize(snapshot,catalog='messier',query='',status='',page=0):
    catalog=catalog.lower()
    if catalog not in CATALOGS:raise ValueError('Unknown catalog')
    if status not in {'','imaged','missing'}:raise ValueError('Unknown coverage status')
    if type(page) is not int or page<0:raise ValueError('Invalid coverage page')
    targets={t['name']:t for t in snapshot['targets'] if t['count'] or t.get('processed_count',0)}
    index={}
    for name,t in targets.items():
        tokens={normal(name)}|{normal(i) for i in identifiers(name)}
        for token in tokens:index.setdefault(token,set()).add(name)
    rows=[];covered=0;home,facts=reachable(catalog,snapshot.get('settings') or {});home_covered=0
    for entry in entries(catalog):
        names=sorted(set().union(*(index.get(token,set()) for token in entry['tokens'])))
        matched=[targets[n] for n in names];imaged=bool(matched);covered+=imaged
        home_covered+=bool(imaged and home and entry['number'] in home)
        if status=='imaged' and not imaged or status=='missing' and imaged:continue
        if query and normal(query) not in normal(' '.join([entry['name']]+entry['aliases']+names)):continue
        cover=next((t['cover_id'] for t in matched if t.get('cover_is_preferred') and t.get('cover_id')),None)
        if cover is None:cover=next((t['cover_id'] for t in matched if t.get('cover_id')),None)
        rows.append({k:v for k,v in entry.items() if k!='tokens'}|{'imaged':imaged,'targets':names,'cover_id':cover,
            'exposure':sum(t['exposure'] for t in matched),'raw_count':sum(t['count'] for t in matched),
            'processed_count':sum(t.get('processed_count',0) for t in matched)})
    total=CATALOGS[catalog][2];size=48;pages=max(1,(len(rows)+size-1)//size);page=min(page,pages-1)
    if facts:facts|={'total':len(home),'covered':home_covered,'percent':100*home_covered/len(home) if home else 0}
    return {'home':facts,'catalog':catalog,'label':CATALOGS[catalog][0],'total':total,'covered':covered,'percent':100*covered/total,
        'matching':len(rows),'page':page,'pages':pages,'page_size':size,'objects':rows[page*size:(page+1)*size],
        'sources':reference()['sources']}
