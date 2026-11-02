"""Monthly acquired-light integration; timestamp semantics match the annual dashboard."""
import math
from datetime import datetime, timezone

def aggregate(frames):
    years={};undated=0
    def cells():return [{'exposure':0.0,'frames':0,'unknown_exposure':0} for _ in range(12)]
    for frame in frames:
        if frame['kind']!='LIGHT' or frame['stage']!='RAW' or not frame['present'] or frame['scan_error']:continue
        try:
            observed=datetime.fromisoformat(str(frame['observed']).replace('Z','+00:00'))
            if observed.tzinfo is None:observed=observed.replace(tzinfo=timezone.utc)
            observed=observed.astimezone(timezone.utc)
        except (TypeError,ValueError,OverflowError):undated+=1;continue
        name=frame['target'];year=f'{observed.year:04d}';month=observed.month-1
        group=years.setdefault(year,{'months':cells(),'targets':{},'exposure':0.0,'frames':0,'unknown_exposure':0})
        target=group['targets'].setdefault(name,{'name':name,'months':cells(),'exposure':0.0,'frames':0,'unknown_exposure':0})
        exposure=frame['exposure']
        known=isinstance(exposure,(int,float)) and not isinstance(exposure,bool) and math.isfinite(exposure) and exposure>=0
        for bucket in [group,target,group['months'][month],target['months'][month]]:
            bucket['frames']+=1
            if known:bucket['exposure']+=exposure
            else:bucket['unknown_exposure']+=1
    for group in years.values():
        group['targets']=sorted(group['targets'].values(),key=lambda row:(-row['exposure'],row['name']))
        for month,bucket in enumerate(group['months']):bucket['targets']=sum(target['months'][month]['frames']>0 for target in group['targets'])
        group['active_months']=sum(bucket['frames']>0 for bucket in group['months'])
    return {'years':dict(sorted(years.items())),'undated_frames':undated,'time_basis':'UTC acquisition start'}
