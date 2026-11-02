"""Scoped, read-only views of registered files; never walks the live filesystem."""
from pathlib import PurePosixPath

def session_ref(session):
    return 'session-'+str(min(session['frame_ids']))

def scoped(snapshot,target=None,session=None,related=True):
    frames={f['id']:f for f in snapshot['frames']}
    if session:
        selected=next((s for s in snapshot['sessions'] if session_ref(s)==session),None)
        if selected is None:raise ValueError('Unknown session')
        seeds=set(selected['frame_ids']);label=f"{selected['target']} · {selected['night']} · {selected['train']}"
    elif target:
        if not any(t['name']==target for t in snapshot['targets']):raise ValueError('Unknown target')
        seeds={f['id'] for f in frames.values() if (f.get('display_target') or f['target'])==target};label=target
    else:raise ValueError('Choose a target or session')
    ids=set(seeds)
    if related:
        # Walk ancestors and descendants separately. A shared calibration ancestor
        # must not pull in its other child sessions or their processing outputs.
        for backwards in (True,False):
            seen=set(seeds);front=set(seeds)
            while front:
                next_ids=set()
                for link in snapshot['links']:
                    if backwards and link['child_id'] in front:next_ids.add(link['parent_id'])
                    if not backwards and link['relation']=='derived_from' and link['parent_id'] in front:next_ids.add(link['child_id'])
                front=next_ids-seen;seen|=front
            ids|=seen
    return label,[frames[i]|{'association':'Direct member' if i in seeds else 'Confirmed relationship'} for i in ids if i in frames]

def listing(snapshot,target=None,session=None,related=True,folder='',query='',page=0):
    if type(page) is not int or page<0:raise ValueError('Invalid file page')
    label,frames=scoped(snapshot,target,session,related)
    directories={}
    for f in frames:
        parent=PurePosixPath(f['path']).parent
        # Start at the longest registered archive root when possible.
        roots=[PurePosixPath(r) for r in snapshot['roots'] if parent.is_relative_to(PurePosixPath(r))]
        root=max(roots,key=lambda p:len(p.parts)) if roots else parent
        current=parent
        while True:
            value=directories.setdefault(str(current),{'path':str(current),'name':current.name or '/',
                'parent':str(current.parent) if current!=root else None,'count':0,'direct':0})
            value['count']+=1
            if current==parent:value['direct']+=1
            if current==root:break
            current=current.parent
    if folder and folder not in directories:raise ValueError('Folder is outside this object’s registered files')
    matched=[f for f in frames if (not folder or str(PurePosixPath(f['path']).parent)==folder)
             and (not query or query.lower() in (f['path']+' '+(f.get('image_name') or '')).lower())]
    matched.sort(key=lambda f:(f['path'],f['image_index']))
    size=100;pages=max(1,(len(matched)+size-1)//size);page=min(page,pages-1)
    return {'label':label,'total':len(frames),'physical_files':len({f['path'] for f in frames}),
        'directories':sorted(directories.values(),key=lambda d:d['path']),'matching':len(matched),
        'page':page,'pages':pages,'folder':folder,'files':matched[page*size:(page+1)*size]}
