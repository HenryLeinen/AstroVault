"""Recorded per-frame quality metrics, with explicit provenance and conservative joins."""
import os
import csv
import json
import math
import re
from collections import defaultdict
from pathlib import Path

METADATA_REVISION = 'sessions-association-1'
METRICS = {
    'hfr':['HFRPixels','HFRPixel','HFRPix','HFR'],
    'fwhm':['FWHMPixels','FWHMPixel','FWHMPix','FWHM'],
    'eccentricity':['Eccentricity','ECCENTRI','ECCENTR','ECCENT'],
    'stars':['DetectedStars','StarCount','STAR_CNT','STARCNT','STARS','NSTARS','NSTAR'],
    'guiding_rms':['GuidingRMSArcSec','GUIDERMS','GuidingRMS','Rms Total'],
    'temperature':['CCD-TEMP','SensorTemperature','CameraTemperature'],
}
FIXED_UNITS={'eccentricity':'dimensionless','stars':'count','temperature':'°C'}

def key(value):
    return re.sub(r'[^a-z0-9]','',str(value).casefold())

def numeric(value):
    if isinstance(value,bool):return None
    try:
        value=float(str(value).strip().strip("'").replace('D','E').replace('d','e'))
        return value if math.isfinite(value) else None
    except (TypeError,ValueError):return None

def unit(value):
    normalized=key(value)
    return 'px' if normalized in {'px','pixel','pixels'} else 'arcsec' if normalized in {'arcsec','arcsecs','arcsecond','arcseconds'} else 'as recorded'

def extract(header,source='embedded metadata'):
    # Accept explicit NINA/image/SubframeSelector namespaces, not arbitrary weather fields.
    lookup={}
    for original,value in header.items():
        name=str(original)
        if ':' in name or '.' in name:
            parts=re.split('[:.]',name)
            prefix=key(''.join(parts[:-1]))
            if prefix in {'nina','image','pclsubframeselector','subframeselector'}:name=parts[-1]
        lookup[key(name)]=(str(original),value)
    values,meta={},{}
    for field,aliases in METRICS.items():
        values[field]=None
        for alias in aliases:
            item=lookup.get(key(alias))
            if not item:continue
            original,raw=item;value=numeric(raw)
            if value is None:continue
            if field in {'hfr','fwhm'} and value<=0:continue
            if field=='eccentricity' and not 0<=value<=1:continue
            if field=='stars' and (value<0 or value!=int(value)):continue
            if field=='guiding_rms' and value<0:continue
            measured_unit=FIXED_UNITS.get(field,'as recorded')
            if field in {'hfr','fwhm'}:
                measured_unit='px' if 'pix' in key(alias) else unit(lookup.get(key(field+'unit'),('',None))[1])
            if field=='guiding_rms' and key(alias)=='guidingrmsarcsec':measured_unit='arcsec'
            values[field]=value
            meta[field]={'source':source,'key':original,'unit':measured_unit,'kind':'embedded'}
            break
    return values,meta

def read_export(path):
    path=Path(path)
    if path.stat().st_size>50*1024*1024:raise ValueError('Quality export exceeds 50 MiB')
    if path.suffix.lower()=='.csv':
        with path.open(encoding='utf-8-sig',newline='') as handle:
            sample=handle.read(8192);handle.seek(0)
            try:dialect=csv.Sniffer().sniff(sample,delimiters=',;\t')
            except csv.Error:dialect=csv.excel
            rows=list(csv.DictReader(handle,dialect=dialect))
    else:
        rows=json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(rows,list):return []
    if len(rows)>100000:raise ValueError('Quality export exceeds 100,000 rows')
    result=[]
    for row in rows:
        if not isinstance(row,dict):continue
        index={key(k):v for k,v in row.items()}
        image=next((index[k] for k in ['filepath','filename','imagefilename','imagepath','file'] if index.get(k)),None)
        if not isinstance(image,str):continue
        values,meta=extract(row,str(path))
        if not any(value is not None for value in values.values()):continue
        image_index=numeric(index.get('imageindex'))
        if image_index is not None and (image_index<0 or image_index!=int(image_index)):continue
        for entry in meta.values():entry['kind']='export'
        result.append({'image':image.replace('\\','/'),'image_index':image_index,'values':values,'meta':meta})
    return result

def enrich(catalog,paths,progress=None):
    report={'files':0,'rows':0,'matched_frames':0,'updated_frames':0,'ambiguous_rows':0,'unmatched_rows':0,'conflicting_values':0,'errors':[]}
    rows=[r for r in catalog.frames() if r['present'] and not r['scan_error'] and r['kind']=='LIGHT' and r['stage']=='RAW' and Path(r['path']).is_file()]
    by_path=defaultdict(list);by_name=defaultdict(list)
    for row in rows:
        by_path[row['path'].replace('\\','/') if os.sep=='\\' else row['path']].append(row);by_name[Path(row['path']).name.casefold()].append(row)
    candidates=defaultdict(lambda:defaultdict(list));matched=set()
    for path in sorted(set(map(str,paths))):
        if progress:progress(path)
        try:records=read_export(path)
        except (OSError,ValueError,csv.Error) as error:
            report['errors'].append({'path':path,'error':str(error)});continue
        if not records:continue
        report['files']+=1;report['rows']+=len(records)
        for entry in records:
            image=entry['image'];possibilities=by_path.get(image,[])
            if not possibilities and not re.match(r'^[A-Za-z]:/',image):
                possibilities=by_path.get((Path(path).parent/image).resolve().as_posix(),[])
            if not possibilities:possibilities=by_name.get(image.rsplit('/',1)[-1].casefold(),[])
            if entry['image_index'] is not None:possibilities=[r for r in possibilities if r['image_index']==entry['image_index']]
            if len(possibilities)!=1:
                report['ambiguous_rows' if possibilities else 'unmatched_rows']+=1;continue
            frame=possibilities[0];matched.add(frame['id'])
            for metric,value in entry['values'].items():
                if value is not None:candidates[frame['id']][metric].append((value,entry['meta'][metric]))
    report['matched_frames']=len(matched)
    with catalog.connect() as connection:
        for row in rows:
            info=dict(row.get('metric_meta') or {});changed=False;values={m:row[m] for m in METRICS}
            # Rebuild export values so changed/removed exports cannot leave stale measurements.
            for metric in METRICS:
                if info.get(metric,{}).get('kind')=='export':values[metric]=None;info.pop(metric,None)
                if values[metric] is not None:continue
                proposals=candidates[row['id']][metric]
                distinct={(value,entry['unit']) for value,entry in proposals}
                if len(distinct)==1:
                    values[metric],info[metric]=proposals[0]
                elif len(distinct)>1:report['conflicting_values']+=1
            if any(values[m]!=row[m] for m in METRICS) or info!=(row.get('metric_meta') or {}):
                connection.execute('UPDATE frames SET '+','.join(m+'=?' for m in METRICS)+',metric_meta=? WHERE id=?',list(values.values())+[json.dumps(info),row['id']])
                report['updated_frames']+=1
    return report
