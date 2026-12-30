import json
import os
import time
import sqlite3
import threading
import statistics
import uuid
from datetime import date
from pathlib import Path
from .metadata import SUPPORTED, metadata_records
from .targets import processed_target, processed_order
from .quality import METRICS, METADATA_REVISION, enrich
from .monthly import aggregate as monthly_summary
from . import guiding
from .equipment import COMPONENTS, GUIDE, SENSORS, canonical, component_conflicts, components, default_for, detected, header, placed, sensor_conflict, signature
from .sessions import associate, compatibility
from .software import RASTER
from .paths import within
from .coordinates import reference_positions, suggest, separation

DEFAULTS = {'timezone':'Europe/Berlin', 'night_boundary_hour':12, 'campaign_gap_days':1,
            'temperature_tolerance':2.0, 'calibration_age_days':90, 'coordinate_match_degrees':1.0,
            'home_latitude':None, 'home_longitude':None, 'min_altitude_degrees':20, 'menu':None, 'measure_new_lights':False}
TRAIL_UNIT = '0–10'
# Pages of the left menu that can be moved and hidden. Overview is always first, Settings & import always last.
MENU = {'targets','sky','coverage','objects','moving','sessions','best-stack','gallery','frames','calibration','todo','equipment','trains'}
FIELDS = 'path image_index image_name kind stage target observed night exposure camera telescope filter gain offset binx biny width height temperature readmode hfr fwhm eccentricity stars guiding_rms metric_meta calibration_meta ra dec coordinate_source train_id raw'.split()

class Catalog:
    def __init__(self, db):
        self.db = str(db)
        self._watch, self._watch_lock = None, threading.Lock()
        self._snapshot_cache, self._snapshot_lock = None, threading.Lock()
        Path(db).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS roots(path TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS trains(id INTEGER PRIMARY KEY, name TEXT NOT NULL, components TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS frames(id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL,
              kind TEXT, stage TEXT, target TEXT, observed TEXT, night TEXT, exposure REAL, camera TEXT,
              telescope TEXT, filter TEXT, gain REAL, offset REAL, binx REAL, biny REAL, width REAL, height REAL,
              temperature REAL, readmode TEXT, hfr REAL, fwhm REAL, eccentricity REAL, stars REAL, guiding_rms REAL,
              train_id INTEGER REFERENCES trains(id), raw TEXT, mtime INTEGER, size INTEGER, present INTEGER DEFAULT 1,
              scan_error TEXT);
            CREATE INDEX IF NOT EXISTS frames_target_night ON frames(target,night);
            CREATE TABLE IF NOT EXISTS links(child_id INTEGER REFERENCES frames(id), parent_id INTEGER REFERENCES frames(id),
              relation TEXT CHECK(relation IN ('calibration','derived_from')), PRIMARY KEY(child_id,parent_id,relation),
              CHECK(child_id!=parent_id));
            ''')
            if 'unregistered' not in {r[1] for r in c.execute('PRAGMA table_info(frames)')}:
                c.execute('ALTER TABLE frames ADD COLUMN unregistered INTEGER NOT NULL DEFAULT 0')
            c.execute('INSERT OR IGNORE INTO settings VALUES(1,?)', (json.dumps(DEFAULTS),))
            self._migrate_images(c)
            c.execute("CREATE TABLE IF NOT EXISTS target_covers(target TEXT PRIMARY KEY, frame_id INTEGER NOT NULL REFERENCES frames(id))")
            c.execute('CREATE TABLE IF NOT EXISTS sky_hidden(frame_id INTEGER PRIMARY KEY REFERENCES frames(id))')
            if 'metric_meta' not in {r[1] for r in c.execute('PRAGMA table_info(frames)')}:
                c.execute("ALTER TABLE frames ADD COLUMN metric_meta TEXT NOT NULL DEFAULT '{}'")
            if 'calibration_meta' not in {r[1] for r in c.execute('PRAGMA table_info(frames)')}:
                c.execute("ALTER TABLE frames ADD COLUMN calibration_meta TEXT NOT NULL DEFAULT '{}'")
            columns={r[1] for r in c.execute('PRAGMA table_info(frames)')}
            for name,kind in (('ra','REAL'),('dec','REAL'),('coordinate_source','TEXT')):
                if name not in columns:c.execute(f'ALTER TABLE frames ADD COLUMN {name} {kind}')
            from .selection import initialize as initialize_selection
            initialize_selection(c)
            from .measurements import initialize as initialize_measurements
            initialize_measurements(c)
            from .stacking import initialize as initialize_stacking
            initialize_stacking(c)
            from .objects import initialize as initialize_objects
            initialize_objects(c)
            from .movers import initialize as initialize_movers
            initialize_movers(c)
            c.execute('CREATE TABLE IF NOT EXISTS session_processing(session TEXT,output_id INTEGER REFERENCES frames(id),reviewed_ids TEXT NOT NULL,input_ids TEXT NOT NULL,PRIMARY KEY(session,output_id))')
            c.execute('CREATE TABLE IF NOT EXISTS frame_classifications(frame_id INTEGER PRIMARY KEY REFERENCES frames(id),kind TEXT NOT NULL,stage TEXT NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS catalog_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS quality_exports(path TEXT PRIMARY KEY)')
            c.execute("CREATE TABLE IF NOT EXISTS todo_state(key TEXT PRIMARY KEY,status TEXT NOT NULL,notes TEXT NOT NULL,task TEXT NOT NULL)")
            c.execute("CREATE TABLE IF NOT EXISTS todo_preferences(id INTEGER PRIMARY KEY CHECK(id=1),value TEXT NOT NULL)")
            c.execute('CREATE TABLE IF NOT EXISTS stack_logs(path TEXT PRIMARY KEY, mtime INTEGER NOT NULL, size INTEGER NOT NULL, data TEXT NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS train_defaults(signature TEXT PRIMARY KEY, train_id INTEGER NOT NULL REFERENCES trains(id))')
            self._migrate_train_filters(c)
            # Equipment review: confirmed items, the reported header names mapped to them, and name pairs marked as different.
            c.execute("CREATE TABLE IF NOT EXISTS equipment_items(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, specs TEXT NOT NULL DEFAULT '{}', UNIQUE(kind,name))")
            c.execute('CREATE TABLE IF NOT EXISTS equipment_aliases(kind TEXT NOT NULL, raw TEXT NOT NULL, item_id INTEGER NOT NULL REFERENCES equipment_items(id) ON DELETE CASCADE, PRIMARY KEY(kind,raw))')
            c.execute('CREATE TABLE IF NOT EXISTS equipment_distinct(kind TEXT NOT NULL, a TEXT NOT NULL, b TEXT NOT NULL, PRIMARY KEY(kind,a,b))')
            # Names reported in the wrong category (a mount in TELESCOP), and items added by hand without a reported name.
            c.execute('CREATE TABLE IF NOT EXISTS equipment_moves(source TEXT NOT NULL, raw TEXT NOT NULL, kind TEXT NOT NULL, PRIMARY KEY(source,raw))')
            if 'manual' not in {r[1] for r in c.execute('PRAGMA table_info(equipment_items)')}:
                c.execute('ALTER TABLE equipment_items ADD COLUMN manual INTEGER NOT NULL DEFAULT 0')
            # One reported name shared by several devices: the camera used with it tells which one it was.
            c.execute('CREATE TABLE IF NOT EXISTS equipment_splits(kind TEXT NOT NULL, raw TEXT NOT NULL, camera TEXT NOT NULL, item_id INTEGER NOT NULL REFERENCES equipment_items(id) ON DELETE CASCADE, PRIMARY KEY(kind,raw,camera))')
            # PHD2 guide logs: folders outside the archive folders, the parsed logs and the guide setup of each raw light.
            c.execute('CREATE TABLE IF NOT EXISTS guide_log_folders(path TEXT PRIMARY KEY)')
            c.execute('CREATE TABLE IF NOT EXISTS guide_logs(path TEXT PRIMARY KEY, mtime INTEGER NOT NULL, size INTEGER NOT NULL, data TEXT NOT NULL)')
            for name,kind in (('guide_profile','TEXT'),('guide_camera','TEXT'),('guide_focal','REAL'),('guide_match','TEXT')):
                if name not in columns:c.execute(f'ALTER TABLE frames ADD COLUMN {name} {kind}')
            # Images cataloged before their software tags were read: the next scan reads them again, other files stay unchanged.
            if c.execute("INSERT OR IGNORE INTO catalog_meta VALUES('image_software','1')").rowcount:
                c.execute('UPDATE frames SET mtime=-1 WHERE present=1 AND ('+' OR '.join('lower(path) LIKE ?' for _ in RASTER)+')',['%'+s for s in sorted(RASTER)])
            revision=c.execute("SELECT value FROM catalog_meta WHERE key='metadata_revision'").fetchone()
            if revision is None or revision[0]!=METADATA_REVISION:
                c.execute('UPDATE frames SET mtime=-1 WHERE present=1')
                c.execute("INSERT INTO catalog_meta VALUES('metadata_revision',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(METADATA_REVISION,))
    @staticmethod
    def _migrate_train_filters(c):
        """Trains used to list filters; they are per-frame data. Keep any entered list in the notes."""
        for train_id,raw in c.execute('SELECT id,components FROM trains').fetchall():
            components=json.loads(raw)
            if 'filters' not in components:continue
            filters=str(components.pop('filters') or '').strip()
            if filters:components['notes']='; '.join(x for x in (str(components.get('notes') or '').strip(),'Filters previously listed: '+filters) if x)
            if not components.get('sensor'):components['sensor']=Catalog._infer_sensor(c,train_id,components.get('camera') or '')
            c.execute('UPDATE trains SET components=? WHERE id=?',(json.dumps(components),train_id))
    @staticmethod
    def _infer_sensor(c,train_id,camera):
        """Color if the train's raw lights (or, failing that, its camera's) carry a Bayer pattern; mono if they carry none."""
        bayer="(raw LIKE '%\"BAYERPAT\"%' OR raw LIKE '%\"BAYER_PATTERN\"%' OR raw LIKE '%\"COLORTYP\"%')"
        for where,value in (('train_id=?',train_id),('camera=?',camera)):
            if where=='camera=?' and not camera:continue
            total,color=c.execute(f"SELECT COUNT(*),SUM({bayer}) FROM frames WHERE kind='LIGHT' AND stage='RAW' AND unregistered=0 AND {where}",(value,)).fetchone()
            if total:return 'color' if color else 'mono'
        return ''
    # --- equipment review ---------------------------------------------------------------------
    def _equipment_state(self,c):
        items={r['id']:{'id':r['id'],'kind':r['kind'],'name':r['name'],'manual':bool(r['manual']),'specs':json.loads(r['specs'] or '{}')} for r in c.execute('SELECT * FROM equipment_items')}
        aliases={}
        for r in c.execute('SELECT kind,raw,item_id FROM equipment_aliases'):aliases.setdefault(r['kind'],{})[r['raw']]=r['item_id']
        distinct={(r['kind'],r['a'],r['b']) for r in c.execute('SELECT kind,a,b FROM equipment_distinct')}
        moves={(r['source'],r['raw']):r['kind'] for r in c.execute('SELECT source,raw,kind FROM equipment_moves')}
        # A name confirmed as an optical tube, or given to one, is not taken for a mount.
        for name in [*aliases.get('telescope',{}),*(i['name'] for i in items.values() if i['kind']=='telescope')]:moves.setdefault(('telescope',name),'telescope')
        # Rules store reported camera names, so they survive renaming and merging of cameras.
        splits={};cameras={raw:items[i]['name'] for raw,i in aliases.get('camera',{}).items()}
        for r in c.execute('SELECT kind,raw,camera,item_id FROM equipment_splits ORDER BY rowid'):splits.setdefault(r['kind'],{}).setdefault(r['raw'],{})[cameras.get(r['camera'],r['camera'])]=r['item_id']
        return items,aliases,distinct,moves,splits
    def equipment_aliases(self):
        """For optical-train detection: {kind: {reported name: confirmed name}}, {confirmed camera name: sensor},
        {(reported as, name): category}, {kind: [confirmed names]} and {kind: {reported name: {camera: confirmed name}}}."""
        with self.connect() as c:items,aliases,_,moves,splits=self._equipment_state(c)
        names={kind:{raw:items[i]['name'] for raw,i in mapping.items()} for kind,mapping in aliases.items()}
        sensors={};known={}
        for item in items.values():
            known.setdefault(item['kind'],[]).append(item['name'])
            sensor=item['specs'].get('sensor') or {}
            if item['kind']=='camera' and (sensor.get('source')=='manual' or sensor.get('verified')) and sensor.get('value') in SENSORS:
                sensors[item['name']]=sensor['value']
        shared={kind:{raw:{camera:items[i]['name'] for camera,i in rules.items()} for raw,rules in raws.items()} for kind,raws in splits.items()}
        return names,sensors,moves,known,shared
    def equipment_review(self):
        from .inventory import review
        version=self.version()
        cached=getattr(self,'_review_cache',None)
        if cached and cached[0]==version:return cached[1]
        with self.connect() as c:items,aliases,distinct,moves,splits=self._equipment_state(c)
        value=review(self.frames(),items,aliases,distinct,moves,splits)
        self._review_cache=(version,value)
        return value
    def _configurations(self):
        """Raw-light configurations under the current review: ({unassigned frame id: signature}, {signature: signatures of its reported names})."""
        aliases,_,moves,_,splits=self.equipment_aliases();keys={};variants={}
        for f in self.frames():
            if not f['present'] or f['scan_error'] or f['kind']!='LIGHT' or f['stage']!='RAW':continue
            reported=components(f);key=signature(f,canonical(placed(reported,moves),aliases,splits))
            variants.setdefault(key,set()).add(signature(f,reported))
            if f['train_id'] is None:keys[f['id']]=key
        return keys,variants
    def _default_rules(self):return {r['signature']:r['train_id'] for r in self.train_defaults()}
    def review_equipment(self,data):
        """Apply one review action. Merging, moving or renaming devices changes how configurations are identified, so
        default trains are carried over to the configurations that replace the old ones."""
        rules=self._default_rules() if data.get('action') in ('confirm','unconfirm','rename','merge','move','delete','split','unsplit') else {}
        before={raw:train for key,variants in self._configurations()[1].items() for train in [default_for(rules,key,variants)] if train is not None for raw in variants} if rules else {}
        result=self._review_equipment(data)
        if before:
            rules=self._default_rules();carried=[]
            for key,variants in self._configurations()[1].items():
                trains={before[raw] for raw in variants if raw in before}
                if default_for(rules,key,variants) is None and len(trains)==1:carried.append((key,trains.pop()))
            with self.connect() as c:c.executemany('INSERT OR IGNORE INTO train_defaults VALUES(?,?)',carried)
        return result
    def _review_equipment(self,data):
        """Confirm reported names as one item, separate them, undo a confirmation, add an item, merge or move items,
        split a name shared by several devices, rename an item or edit its specifications."""
        from .inventory import REVIEW_KINDS,SPEC_FIELDS,SENSOR_VALUES
        from .equipment import SPLITTABLE
        from .software import SOFTWARE_KINDS
        action=data.get('action')
        reported={(r['kind'],r['name']):r['sources'] for r in self.equipment_review()['reported']} if action in ('move','add','unsplit') else {}
        with self.connect() as c:
            by_name=action in ('confirm','separate','unconfirm','split','unsplit') or action=='move' and data.get('item_id') is None
            if by_name or action=='add':
                kind=data.get('kind')
                if kind not in REVIEW_KINDS:raise ValueError('Unknown equipment type')
            if action=='move':
                to=data.get('to')
                if to not in REVIEW_KINDS:raise ValueError('Unknown equipment type')
            if by_name:
                names=[str(n) for n in data.get('names') or ([data['name']] if action=='unconfirm' and data.get('name') else [])]
                if not names or len(names)>100 or any(not n.strip() for n in names):raise ValueError('Choose at least one reported name')
                if action in ('confirm','move') and any(c.execute('SELECT 1 FROM equipment_splits WHERE kind=? AND raw=?',(kind,n)).fetchone() for n in names):
                    raise ValueError('This name is split by camera. Undo the split first.')
            if action=='confirm':
                label=str(data.get('label') or names[0]).strip()
                if not label or len(label)>200:raise ValueError('Give the equipment a name (up to 200 characters)')
                row=c.execute('SELECT id FROM equipment_items WHERE kind=? AND name=?',(kind,label)).fetchone()
                item_id=row['id'] if row else c.execute('INSERT INTO equipment_items(kind,name) VALUES(?,?)',(kind,label)).lastrowid
                c.executemany('INSERT INTO equipment_aliases VALUES(?,?,?) ON CONFLICT(kind,raw) DO UPDATE SET item_id=excluded.item_id',[(kind,n,item_id) for n in names])
                c.executemany('DELETE FROM equipment_distinct WHERE kind=? AND a=? AND b=?',[(kind,*sorted((a,b))) for a in names for b in names if a<b])
                result={'item_id':item_id}
            elif action=='add':
                label=str(data.get('label') or '').strip()
                if not label or len(label)>200:raise ValueError('Give the equipment a name (up to 200 characters)')
                if c.execute('SELECT id FROM equipment_items WHERE kind=? AND name=?',(kind,label)).fetchone():raise ValueError('This category already has an item with this name.')
                item_id=c.execute('INSERT INTO equipment_items(kind,name,manual) VALUES(?,?,1)',(kind,label)).lastrowid
                if (kind,label) in reported:c.execute('INSERT OR IGNORE INTO equipment_aliases VALUES(?,?,?)',(kind,label,item_id))
                result={'item_id':item_id}
            elif action=='move' and by_name:
                self._check_move(kind,to,SOFTWARE_KINDS)
                unknown=[n for n in names if (kind,n) not in reported]
                if unknown:raise ValueError('Not reported in this category: '+', '.join(unknown))
                self._move_names(c,kind,names,to,reported)
                c.executemany('DELETE FROM equipment_aliases WHERE kind=? AND raw=?',[(kind,n) for n in names])
                result={'moved':len(names)}
            elif action=='split':
                if kind not in SPLITTABLE:raise ValueError('This category cannot be split by camera')
                devices=data.get('devices')
                if not isinstance(devices,dict) or len(devices)>200:raise ValueError('Choose a device for each camera')
                devices={str(camera):str(label or '').strip() for camera,label in devices.items()}
                if not any(devices.values()):raise ValueError('Choose a device for at least one camera')
                if any(len(label)>200 for label in devices.values()):raise ValueError('Give the equipment a name (up to 200 characters)')
                raws={}
                for r in c.execute("SELECT a.raw,i.name FROM equipment_aliases a JOIN equipment_items i ON i.id=a.item_id WHERE a.kind='camera'"):raws.setdefault(r['name'],[]).append(r['raw'])
                # A train saved with the name of the device that is now split follows the camera as well.
                former={r['name'] for n in names for r in c.execute('SELECT i.name FROM equipment_aliases a JOIN equipment_items i ON i.id=a.item_id WHERE a.kind=? AND a.raw=?',(kind,n))}-set(devices.values())
                names=sorted({*names,*former})
                c.executemany('DELETE FROM equipment_splits WHERE kind=? AND raw=?',[(kind,n) for n in names])
                items={}
                for label in sorted(set(devices.values())-{''}):
                    row=c.execute('SELECT id FROM equipment_items WHERE kind=? AND name=?',(kind,label)).fetchone()
                    items[label]=row['id'] if row else c.execute('INSERT INTO equipment_items(kind,name) VALUES(?,?)',(kind,label)).lastrowid
                c.executemany('INSERT OR REPLACE INTO equipment_splits VALUES(?,?,?,?)',[(kind,n,raw,items[label]) for n in names for camera,label in devices.items() if label for raw in raws.get(camera,[camera])])
                c.executemany('DELETE FROM equipment_aliases WHERE kind=? AND raw=?',[(kind,n) for n in names])
                result={'devices':sorted(items)}
            elif action=='unsplit':
                # Former device names were split along with the reported ones; they go with them.
                items={r['item_id'] for n in names for r in c.execute('SELECT item_id FROM equipment_splits WHERE kind=? AND raw=?',(kind,n))}
                names+=sorted({r['raw'] for i in items for r in c.execute('SELECT raw FROM equipment_splits WHERE kind=? AND item_id=?',(kind,i)) if (kind,r['raw']) not in reported and r['raw'] not in names})
                c.executemany('DELETE FROM equipment_splits WHERE kind=? AND raw=?',[(kind,n) for n in names])
                result={'unsplit':len(names)}
            elif action=='separate':
                if len(names)<2:raise ValueError('Choose at least two names that are different devices')
                c.executemany('INSERT OR IGNORE INTO equipment_distinct VALUES(?,?,?)',[(kind,a,b) for a in names for b in names if a<b])
                result={'separated':len(names)}
            elif action=='unconfirm':
                c.executemany('DELETE FROM equipment_aliases WHERE kind=? AND raw=?',[(kind,n) for n in names])
                result={'unconfirmed':len(names)}
            elif action in ('rename','specs','accept','delete','merge','move'):
                item_id=data.get('item_id')
                if type(item_id) is not int:raise ValueError('Choose an equipment item')
                row=c.execute('SELECT * FROM equipment_items WHERE id=?',(item_id,)).fetchone()
                if row is None:raise ValueError('Unknown equipment item')
                specs=json.loads(row['specs'] or '{}');fields=dict(SPEC_FIELDS[row['kind']])
                if action=='rename':
                    label=str(data.get('label') or '').strip()
                    if not label or len(label)>200:raise ValueError('Give the equipment a name (up to 200 characters)')
                    if c.execute('SELECT id FROM equipment_items WHERE kind=? AND name=? AND id!=?',(row['kind'],label,item_id)).fetchone():
                        raise ValueError('Another item already has this name. Confirm the reported names under that item instead.')
                    c.execute('UPDATE equipment_items SET name=? WHERE id=?',(label,item_id))
                elif action=='merge':
                    into=data.get('into')
                    target=c.execute('SELECT * FROM equipment_items WHERE id=?',(into,)).fetchone() if type(into) is int else None
                    if target is None or into==item_id:raise ValueError('Choose another device to merge into')
                    if target['kind']!=row['kind']:raise ValueError('Only devices of the same category can be merged')
                    # The target's values win, but a value the user entered or accepted is never lost to an unverified suggestion.
                    rank=lambda s:0 if not s else 3 if s.get('source')=='manual' else 2 if s.get('verified') else 1
                    merged=json.loads(target['specs'] or '{}')
                    for field,value in specs.items():
                        if rank(value)>rank(merged.get(field)):merged[field]=value
                    for table in ('equipment_aliases','equipment_splits'):c.execute(f'UPDATE {table} SET item_id=? WHERE item_id=?',(into,item_id))
                    # Optical trains saved with the old device name keep matching.
                    c.execute('INSERT OR IGNORE INTO equipment_aliases VALUES(?,?,?)',(row['kind'],row['name'],into))
                    names=[r['raw'] for r in c.execute('SELECT raw FROM equipment_aliases WHERE item_id=?',(into,))]
                    c.executemany('DELETE FROM equipment_distinct WHERE kind=? AND a=? AND b=?',[(row['kind'],a,b) for a in names for b in names if a<b])
                    c.execute('UPDATE equipment_items SET specs=? WHERE id=?',(json.dumps(merged),into))
                    c.execute('DELETE FROM equipment_items WHERE id=?',(item_id,))
                    item_id=into
                elif action=='move':
                    self._check_move(row['kind'],to,SOFTWARE_KINDS)
                    if c.execute('SELECT 1 FROM equipment_splits WHERE item_id=?',(item_id,)).fetchone():raise ValueError('This device comes from a name split by camera. Undo the split first.')
                    if c.execute('SELECT id FROM equipment_items WHERE kind=? AND name=?',(to,row['name'])).fetchone():
                        raise ValueError('That category already has a device with this name. Rename one of them first, then merge them there.')
                    names=[r['raw'] for r in c.execute('SELECT raw FROM equipment_aliases WHERE item_id=?',(item_id,))]
                    self._move_names(c,row['kind'],{*names,row['name']},to,reported)
                    c.execute('UPDATE OR IGNORE equipment_aliases SET kind=? WHERE item_id=?',(to,item_id))
                    c.execute('DELETE FROM equipment_aliases WHERE item_id=? AND kind!=?',(item_id,to))
                    c.execute('UPDATE equipment_items SET kind=?,specs=? WHERE id=?',(to,json.dumps({f:v for f,v in specs.items() if f in dict(SPEC_FIELDS[to])}),item_id))
                elif action=='delete':
                    for table in ('equipment_aliases','equipment_splits'):c.execute(f'DELETE FROM {table} WHERE item_id=?',(item_id,))
                    c.execute('DELETE FROM equipment_items WHERE id=?',(item_id,))
                else:
                    changes=data.get('specs') if action=='specs' else {f:None for f in data.get('fields') or []}
                    if not isinstance(changes,dict):raise ValueError('Specifications must be an object')
                    for field,value in changes.items():
                        if field not in fields:raise ValueError(f'Unknown specification: {field}')
                        if action=='accept':
                            if (specs.get(field) or {}).get('source')!='ai':raise ValueError(f'No suggestion to accept for {fields[field]}')
                            specs[field]['verified']=True;continue
                        value='' if value is None else str(value).strip()
                        if len(value)>200:raise ValueError(f'{fields[field]} is too long')
                        if field=='sensor' and value not in ('',*SENSOR_VALUES):raise ValueError('Sensor must be mono or color')
                        if value:specs[field]={'value':value,'source':'manual'}
                        elif (specs.get(field) or {}).get('source')=='manual':specs.pop(field)  # an empty field keeps AI suggestions
                    c.execute('UPDATE equipment_items SET specs=? WHERE id=?',(json.dumps(specs),item_id))
                result={'item_id':item_id}
            else:raise ValueError('Unknown equipment review action')
            # Items whose names were all moved elsewhere or unconfirmed go away unless they hold entered specifications.
            c.execute("DELETE FROM equipment_items WHERE id NOT IN (SELECT item_id FROM equipment_aliases UNION SELECT item_id FROM equipment_splits) AND specs='{}' AND manual=0")
        return result
    @staticmethod
    def _check_move(kind,to,software):
        if kind==to:raise ValueError('Choose another category')
        if (kind in software)!=(to in software):raise ValueError('Devices and software cannot change places')
    @staticmethod
    def _move_names(c,kind,names,to,reported):
        c.executemany('INSERT INTO equipment_moves VALUES(?,?,?) ON CONFLICT(source,raw) DO UPDATE SET kind=excluded.kind',
                      [(source,name,to) for name in names for source in reported.get((kind,name),[kind])])
    def research_equipment(self,item_id,url,model):
        """Store the local model's specification suggestions for one item; entered and accepted values are kept."""
        from .inventory import research,header_specs,names
        if type(item_id) is not int:raise ValueError('Choose an equipment item')
        with self.connect() as c:
            items,aliases,_,moves,_=self._equipment_state(c)
        item=items.get(item_id)
        if item is None:raise ValueError('Unknown equipment item')
        reported=[n for n,i in aliases.get(item['kind'],{}).items() if i==item_id]
        found=names(self.frames(),moves)[item['kind']]
        suggestions=research(item,reported,header_specs([found[n] for n in reported if n in found]),url,model)
        with self.connect() as c:
            specs=json.loads(c.execute('SELECT specs FROM equipment_items WHERE id=?',(item_id,)).fetchone()['specs'] or '{}')
            for field,value in suggestions.items():
                current=specs.get(field) or {}
                if current.get('source')=='manual' or current.get('verified'):continue
                specs[field]=value
            c.execute('UPDATE equipment_items SET specs=? WHERE id=?',(json.dumps(specs),item_id))
        return {'item_id':item_id,'suggested':sorted(suggestions)}
    def set_train_sensor(self,data):
        train_id=data.get('train_id');sensor=str(data.get('sensor') or '')
        if type(train_id) is not int:raise ValueError('Choose an optical train')
        if sensor not in ('',*SENSORS):raise ValueError('Sensor must be mono, color or unknown')
        with self.connect() as c:
            row=c.execute('SELECT components FROM trains WHERE id=?',(train_id,)).fetchone()
            if row is None:raise ValueError('Unknown optical train')
            components=json.loads(row['components'])|{'sensor':sensor}
            c.execute('UPDATE trains SET components=? WHERE id=?',(json.dumps(components),train_id))
        return {'train_id':train_id,'sensor':sensor}
    def remove_train(self,data):
        """Delete one saved train. Its images become unassigned and its default rules go; image files are not touched."""
        train_id=data.get('train_id')
        if type(train_id) is not int:raise ValueError('Choose an optical train')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT name FROM trains WHERE id=?',(train_id,)).fetchone()
            if row is None:raise ValueError('Unknown optical train')
            frames=c.execute('UPDATE frames SET train_id=NULL WHERE train_id=?',(train_id,)).rowcount
            defaults=c.execute('DELETE FROM train_defaults WHERE train_id=?',(train_id,)).rowcount
            c.execute('DELETE FROM trains WHERE id=?',(train_id,))
        return {'name':row['name'],'unassigned':frames,'defaults':defaults}
    def _migrate_images(self, c):
        if 'image_index' in {r[1] for r in c.execute('PRAGMA table_info(frames)')}:
            return
        # Backup before the first upgrade of a populated 0.1 catalog.
        c.commit()
        backup = Path(self.db+'.pre-v0.2.sqlite3')
        if c.execute('SELECT COUNT(*) FROM frames').fetchone()[0] and not backup.exists():
            with sqlite3.connect(backup) as destination:
                c.backup(destination)
        sql = c.execute("SELECT sql FROM sqlite_master WHERE name='frames'").fetchone()[0]
        sql = sql.replace('CREATE TABLE frames', 'CREATE TABLE frames_new', 1)
        sql = sql.replace('path TEXT UNIQUE NOT NULL', 'path TEXT NOT NULL, image_index INTEGER NOT NULL DEFAULT 0, image_name TEXT')
        sql = sql.rsplit(')', 1)[0]+', UNIQUE(path,image_index))'
        columns = [r[1] for r in c.execute('PRAGMA table_info(frames)')]
        c.execute('PRAGMA foreign_keys=OFF')
        try:
            c.execute('BEGIN IMMEDIATE')
            c.execute(sql)
            names=','.join(columns)
            c.execute('INSERT INTO frames_new('+names+') SELECT '+names+' FROM frames')
            c.execute('DROP TABLE frames')
            c.execute('ALTER TABLE frames_new RENAME TO frames')
            c.execute('CREATE INDEX frames_target_night ON frames(target,night)')
            c.execute('UPDATE frames SET mtime=-1')
            if c.execute('PRAGMA foreign_key_check').fetchall():
                raise ValueError('Database migration found invalid relationships')
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.execute('PRAGMA foreign_keys=ON')

    def connect(self):
        c = sqlite3.connect(self.db, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('PRAGMA journal_mode=WAL')
        return c
    def settings(self):
        with self.connect() as c:
            return DEFAULTS|json.loads(c.execute('SELECT value FROM settings').fetchone()[0])
    def sites(self):
        from .coordinates import sites
        return sites(self.frames())
    def configure(self, data):
        from zoneinfo import ZoneInfo
        s = self.settings()
        if set(data) - set(DEFAULTS):
            raise ValueError('Unknown setting')
        old_settings = dict(s)
        s.update(data)
        ZoneInfo(s['timezone'])
        for k, low, high in [('night_boundary_hour',0,23),('campaign_gap_days',1,365),('calibration_age_days',1,3650),('temperature_tolerance',0,20),('coordinate_match_degrees',0.05,10),('home_latitude',-90,90),('home_longitude',-180,180),('min_altitude_degrees',0,89)]:
            if k.startswith('home_') and s[k] is None:continue
            if type(s[k]) not in (int,float) or not low <= s[k] <= high:
                raise ValueError('Invalid setting: '+k)
        if not isinstance(s['night_boundary_hour'], int) or not isinstance(s['campaign_gap_days'],int):
            raise ValueError('Night hour and campaign gap must be integers')
        if (s['home_latitude'] is None)!=(s['home_longitude'] is None):raise ValueError('Enter both latitude and longitude, or leave both empty')
        if type(s['measure_new_lights']) is not bool:raise ValueError('Invalid setting: measure_new_lights')
        if s['menu'] is not None:
            if not isinstance(s['menu'],dict) or set(s['menu'])!={'order','hidden'}:raise ValueError('Invalid menu')
            for ids in s['menu'].values():
                if not isinstance(ids,list) or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids) or set(ids)-MENU:raise ValueError('Invalid menu')
        with self.connect() as c:
            c.execute('UPDATE settings SET value=?', (json.dumps(s),))
            if any(s[k] != old_settings[k] for k in ('timezone','night_boundary_hour')):
                c.execute('UPDATE frames SET mtime=-1')
        return s
    def add_root(self, path):
        return self.add_roots([os.fspath(path) if isinstance(path,os.PathLike) else path])[0]
    def add_roots(self, paths):
        """Validate the entire selection before registering any folder."""
        if not isinstance(paths,list) or not 1 <= len(paths) <= 1000:
            raise ValueError('Choose between 1 and 1000 folders')
        selected = []
        for path in paths:
            if not isinstance(path,str) or not path.strip():
                raise ValueError('Folder paths must be nonempty strings')
            p = Path(path).expanduser().resolve()
            if not p.is_dir():
                raise ValueError('Root must be an existing directory on the computer running AstroVault: '+str(p))
            if p not in selected:
                selected.append(p)
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            c.executemany('INSERT OR IGNORE INTO roots VALUES(?)', [(str(p),) for p in selected])
            restored = [(r['id'],) for r in c.execute('SELECT id,path FROM frames WHERE unregistered=1')
                        if any(Path(r['path']).is_relative_to(p) for p in selected)]
            c.executemany('UPDATE frames SET unregistered=0 WHERE id=?', restored)
        return [str(p) for p in selected]
    def unregister_roots(self, path=None, all_roots=False):
        """Detach archive roots without deleting files or saved catalog metadata."""
        if type(all_roots) is not bool or (all_roots and path is not None) or (not all_roots and not isinstance(path, str)):
            raise ValueError('Choose one folder or all folders')
        with self.connect() as c:
            # Serialize registration changes and catalog visibility in one transaction.
            c.execute('BEGIN IMMEDIATE')
            roots = [r[0] for r in c.execute('SELECT path FROM roots')]
            selected = roots if all_roots else [str(Path(path).expanduser().resolve())]
            if not all_roots and selected[0] not in roots:
                raise ValueError('Folder is not registered')
            remaining = [Path(r) for r in roots if r not in selected]
            hidden = [(r['id'],) for r in c.execute('SELECT id,path FROM frames WHERE unregistered=0')
                      if (all_roots or any(Path(r['path']).is_relative_to(Path(root)) for root in selected))
                      and not any(Path(r['path']).is_relative_to(root) for root in remaining)]
            c.executemany('UPDATE frames SET unregistered=1 WHERE id=?', hidden)
            c.executemany('DELETE FROM roots WHERE path=?', [(r,) for r in selected])
        return {'unregistered_folders': len(selected), 'hidden_images': len(hidden)}
    def roots(self):
        with self.connect() as c:
            return [r[0] for r in c.execute('SELECT path FROM roots ORDER BY path')]
    def follow_disks(self):
        """Changes the paths of an archive disk that is mounted under another name now. Returns the changes and problems."""
        from . import disks
        moves,problems=disks.find(self,disks.mounted(disks.table()))
        try:disks.move(self,moves)
        except ValueError as error:return [],problems+[str(error)]
        return [{'from':old,'to':new} for old,new in moves],problems
    def add_quality_export(self,path):
        path=Path(path).expanduser().resolve()
        if not path.is_file() or path.suffix.lower() not in {'.csv','.json'}:raise ValueError('Choose an existing CSV or JSON export on the computer running AstroVault')
        with self.connect() as c:c.execute('INSERT OR IGNORE INTO quality_exports VALUES(?)',(str(path),))
        return str(path)
    def quality_exports(self):
        with self.connect() as c:return [r[0] for r in c.execute('SELECT path FROM quality_exports')]
    def scan(self, progress=None):
        settings = self.settings()
        started = time.monotonic()
        result = {'indexed':0, 'indexed_records':0, 'unchanged':0, 'errors':[], 'offline_roots':[]}
        files, online, seen, logs, guide_logs = [], [], set(), set(), set()
        quality_paths=set(self.quality_exports())
        processed = 0
        def emit(phase, current=None, done=None, total=None):
            if progress:
                progress({'phase':phase, 'discovered':len(files), 'total':None if phase=='discovering' else len(files) if total is None else total,
                          'processed':processed if done is None else done, 'indexed':result['indexed'], 'indexed_records':result['indexed_records'],
                          'unchanged':result['unchanged'], 'error_count':len(result['errors']), 'current':current,
                          'elapsed_seconds':round(time.monotonic()-started,1)})
        emit('discovering')
        result['moved_folders'],problems=self.follow_disks()
        result['errors']+=[{'path':'Archive folders','error':p} for p in problems]
        for root in self.roots():
            base = Path(root)
            if not base.is_dir():
                result['offline_roots'].append(root)
                continue
            online.append(base)
            def walk_error(error):
                result['errors'].append({'path':str(error.filename), 'error':str(error)})
            for directory, _, names in os.walk(base, onerror=walk_error, followlinks=False):
                for name in names:
                    p = Path(directory)/name
                    suffix=p.suffix.lower()
                    if suffix=='.csv' or (suffix=='.json' and any(part in p.stem.casefold() for part in ('imagemetadata','imagehistory'))):
                        if p.resolve().is_relative_to(base):quality_paths.add(str(p.resolve()))
                    if suffix=='.log':
                        try:
                            resolved=p.resolve()
                            if resolved.is_relative_to(base):logs.add(resolved)
                        except OSError:pass
                        continue
                    if guiding.is_log(p):
                        guide_logs.add(p);continue
                    if suffix not in SUPPORTED:continue
                    try:
                        resolved = str(p.resolve())
                        if resolved in seen or not Path(resolved).is_relative_to(base):
                            continue
                        seen.add(resolved)
                        files.append(Path(resolved))
                    except OSError as error:
                        result['errors'].append({'path':str(p), 'error':str(error)})
                emit('discovering', directory)
        emit('indexing')
        # One connection; commit in batches. Committing every file made disk syncs dominate scan time.
        c = self.connect()
        pending, last_commit = 0, time.monotonic()
        try:
            for p in files:
                resolved = str(p)
                emit('indexing', resolved)
                if not c.in_transaction:
                    c.execute('BEGIN')
                # Per-file savepoint: a failing file rolls back only its own partial changes.
                c.execute('SAVEPOINT scan_file')
                try:
                    stat = p.stat()
                    side = Path(str(p)+'.json')
                    mtime = max(stat.st_mtime_ns, side.stat().st_mtime_ns if side.exists() else 0)
                    old = c.execute('SELECT * FROM frames WHERE path=? ORDER BY image_index', (resolved,)).fetchall()
                    current = [r for r in old if r['mtime'] is not None and r['mtime'] >= 0]
                    unchanged = current and all(r['mtime']==mtime and r['size']==stat.st_size and not r['scan_error'] for r in current)
                    if unchanged:
                        c.execute('UPDATE frames SET present=1 WHERE path=? AND mtime=?', (resolved,mtime))
                        result['unchanged'] += 1
                    else:
                        records = metadata_records(p,settings)
                        previous = {r['image_index']:r for r in old}
                        # Retain stale image records for provenance, but exclude them from current totals.
                        c.execute('UPDATE frames SET present=0,mtime=-2 WHERE path=?', (resolved,))
                        for record in records:
                            prior = previous.get(record['image_index'])
                            if prior:
                                record['train_id'] = prior['train_id']
                            values = [record[k] for k in FIELDS] + [mtime,stat.st_size]
                            columns = FIELDS + ['mtime','size']
                            sql = 'INSERT INTO frames('+','.join(columns)+') VALUES('+','.join('?' for _ in columns)+') ON CONFLICT(path,image_index) DO UPDATE SET '+','.join(k+'=excluded.'+k for k in columns if k not in {'path','image_index'})+',present=1,scan_error=NULL'
                            c.execute(sql, values)
                        result['indexed'] += 1
                        result['indexed_records'] += len(records)
                    c.execute('RELEASE scan_file')
                except Exception as error:
                    c.execute('ROLLBACK TO scan_file')
                    c.execute('RELEASE scan_file')
                    result['errors'].append({'path':resolved, 'error':str(error)})
                    c.execute('UPDATE frames SET scan_error=? WHERE path=?', (str(error),resolved))
                processed += 1
                pending += 1
                if pending >= 250 or time.monotonic()-last_commit > 2:
                    c.commit()
                    pending, last_commit = 0, time.monotonic()
                emit('indexing', resolved)
            c.commit()
        finally:
            c.close()
        with self.connect() as c:
            rows=c.execute('SELECT id,path FROM frames').fetchall()
            emit('checking',None,0,len(rows))
            for number,row in enumerate(rows,1):
                if any(Path(row['path']).is_relative_to(base) for base in online) and not Path(row['path']).is_file():
                    c.execute('UPDATE frames SET present=0 WHERE id=?', (row['id'],))
                if number%500==0:emit('checking',row['path'],number,len(rows))
        emit('logs',None,0,len(logs))
        result['stack_logs']=self._index_logs(logs,online,result['errors'],lambda path,done:emit('logs',path,done,len(logs)))
        emit('quality')
        result['quality']=enrich(self,quality_paths,progress=lambda path:emit('quality',path))
        result['errors'].extend(result['quality']['errors'])
        emit('guiding',None,0,None)
        result['guiding']=self._read_guide_logs(guide_logs,online,result['errors'])
        emit('finishing',None,0,None)
        result['default_train_assignments']=self.apply_train_defaults()
        emit('complete')
        return result
    def _index_logs(self,paths,online,errors,progress):
        from .wbpp import is_log, parse
        report={'logs':0,'parsed':0}
        with self.connect() as c:
            known={r['path']:r for r in c.execute('SELECT path,mtime,size,data FROM stack_logs')}
            for done,path in enumerate(sorted(paths),1):
                key=str(path)
                if done%25==0:progress(key,done)
                try:
                    stat=path.stat()
                    old=known.get(key)
                    if old and old['mtime']==stat.st_mtime_ns and old['size']==stat.st_size:
                        report['logs']+=old['data']!='null';continue
                    # Non-WBPP logs are remembered as null so they are not re-read every scan.
                    wbpp=is_log(path)
                    if wbpp:progress(key,done)
                    c.execute('INSERT INTO stack_logs VALUES(?,?,?,?) ON CONFLICT(path) DO UPDATE SET mtime=excluded.mtime,size=excluded.size,data=excluded.data',
                              (key,stat.st_mtime_ns,stat.st_size,json.dumps(parse(path) if wbpp else None)))
                    if wbpp:report['logs']+=1;report['parsed']+=1
                except (OSError,ValueError) as error:
                    errors.append({'path':key,'error':'WBPP log: '+str(error)})
            current={str(p) for p in paths}
            for key in known:
                if key not in current and any(Path(key).is_relative_to(base) for base in online):
                    c.execute('DELETE FROM stack_logs WHERE path=?',(key,))
        return report
    # --- guide setup from PHD2 guide logs -------------------------------------------------------
    def guide_log_folders(self):
        with self.connect() as c:return [r[0] for r in c.execute('SELECT path FROM guide_log_folders ORDER BY path')]
    def add_guide_log_folder(self,path):
        folder=Path(str(path)).expanduser().resolve()
        if not folder.is_dir():raise ValueError('Choose an existing folder on the computer running AstroVault')
        if folder==Path(folder.anchor):raise ValueError('Choose the folder that holds the PHD2 logs, not the whole filesystem')
        if not self._find_guide_logs(folder):raise ValueError('This folder contains no PHD2 guide logs (PHD2_GuideLog_….txt)')
        with self.connect() as c:c.execute('INSERT OR IGNORE INTO guide_log_folders VALUES(?)',(str(folder),))
        return self.read_guide_logs()|{'path':str(folder)}
    def remove_guide_log_folder(self,path):
        with self.connect() as c:
            if not c.execute('DELETE FROM guide_log_folders WHERE path=?',(str(path),)).rowcount:raise ValueError('Unknown guide log folder')
        return self.read_guide_logs()
    def read_guide_logs(self):
        errors=[]
        return self._read_guide_logs(set(),[],errors)|{'errors':errors}
    @staticmethod
    def _find_guide_logs(folder):
        return {Path(directory)/name for directory,_,names in os.walk(folder) for name in names if guiding.is_log(name)}
    def guide_logs(self):
        """For Settings: registered folders and what the logs contain."""
        with self.connect() as c:logs=c.execute('SELECT COUNT(*) FROM guide_logs').fetchone()[0]
        return {'folders':self.guide_log_folders(),'logs':logs}
    def _read_guide_logs(self,found,online,errors):
        """Parse new and changed guide logs, then match all of them with the raw lights. Logs of offline folders are kept."""
        paths=set();online=list(online)
        for folder in map(Path,self.guide_log_folders()):
            if folder.is_dir():paths|=self._find_guide_logs(folder);online.append(folder)
        for path in found:
            try:
                resolved=path.resolve()
                if any(resolved.is_relative_to(base) for base in online):paths.add(resolved)
            except OSError:pass
        with self.connect() as c:
            known={r['path']:(r['mtime'],r['size']) for r in c.execute('SELECT path,mtime,size FROM guide_logs')}
            for path in sorted(paths):
                try:
                    stat=path.stat()
                    if known.get(str(path))==(stat.st_mtime_ns,stat.st_size):continue
                    c.execute('INSERT OR REPLACE INTO guide_logs VALUES(?,?,?,?)',(str(path),stat.st_mtime_ns,stat.st_size,json.dumps(guiding.parse(path))))
                except (OSError,ValueError) as error:errors.append({'path':str(path),'error':'PHD2 guide log: '+str(error)})
            current={str(p) for p in paths};bases=[Path(p) for p in (*self.roots(),*self.guide_log_folders())]
            for key in known:
                if key not in current and (any(within(key,base) for base in online) or not any(within(key,base) for base in bases)):
                    c.execute('DELETE FROM guide_logs WHERE path=?',(key,))
        return self._link_guiding()
    def _link_guiding(self):
        from zoneinfo import ZoneInfo
        with self.connect() as c:logs=[json.loads(r[0]) for r in c.execute('SELECT data FROM guide_logs')]
        lights=[f for f in self.frames() if f['present'] and not f['scan_error'] and f['kind']=='LIGHT' and f['stage']=='RAW']
        setups=guiding.match([(f['id'],f['observed'],f['exposure'],header(f).get('FOCALLEN'),f['night'],f['telescope'],f['camera']) for f in lights],logs,ZoneInfo(self.settings()['timezone']))
        columns=('guide_profile','guide_camera','guide_focal','guide_match');empty=(None,)*4
        changed=[(*setups.get(f['id'],empty),f['id']) for f in lights if setups.get(f['id'],empty)!=tuple(f[k] for k in columns)]
        if changed:
            rules=self._default_rules();before=self._light_configurations() if rules else None
            with self.connect() as c:c.executemany('UPDATE frames SET guide_profile=?,guide_camera=?,guide_focal=?,guide_match=? WHERE id=?',changed)
            if rules:self._carry_guided_defaults(rules,before)
        return {'logs':len(logs),'sessions':sum(map(len,logs)),'lights':len(lights),'matched':sum(s[3]=='time' for s in setups.values()),'same_night':sum(s[3]=='night' for s in setups.values())}
    def _light_configurations(self):
        """{raw light id: (signature, signature of its reported names, components)} under the current review."""
        aliases,_,moves,_,splits=self.equipment_aliases();result={}
        for f in self.frames():
            if not f['present'] or f['scan_error'] or f['kind']!='LIGHT' or f['stage']!='RAW':continue
            reported=components(f);values=canonical(placed(reported,moves),aliases,splits)
            result[f['id']]=(signature(f,values),signature(f,reported),values)
        return result
    def _carry_guided_defaults(self,rules,before):
        """Knowing the guide setup splits a configuration. The new ones take over its default train, unless that train names other guide equipment."""
        aliases,_,moves,_,splits=self.equipment_aliases()
        trains={t['id']:canonical(placed({k:v for k,v in t['components'].items() if k in COMPONENTS},moves),aliases,splits) for t in self.trains()}
        existing={key for key,_,_ in before.values()};variants={};former={};values={}
        for key,raw,_ in before.values():variants.setdefault(key,set()).add(raw)
        for light,(key,_,components_) in self._light_configurations().items():
            if key in existing or key in rules or light not in before:continue
            values[key]=components_;former.setdefault(key,set()).add(default_for(rules,before[light][0],variants[before[light][0]]))
        carried=[(key,next(iter(found))) for key,found in former.items() if len(found)==1 and None not in found]
        with self.connect() as c:c.executemany('INSERT OR IGNORE INTO train_defaults VALUES(?,?)',[(key,train) for key,train in carried if not any(k in GUIDE for k in component_conflicts(values[key],trains[train]))])
    def stack_logs(self):
        roots=[Path(r) for r in self.roots()]
        with self.connect() as c:
            rows=c.execute("SELECT path,data FROM stack_logs WHERE data!='null' ORDER BY path").fetchall()
        return [{'path':r['path']}|json.loads(r['data']) for r in rows if any(within(r['path'],base) for base in roots)]
    def frames(self):
        with self.connect() as c:
            overrides={r['frame_id']:dict(r) for r in c.execute('SELECT * FROM frame_classifications')}
            cameras={r['raw']:r['name'] for r in c.execute("SELECT a.raw,i.name FROM equipment_aliases a JOIN equipment_items i ON i.id=a.item_id WHERE a.kind='camera' AND a.raw!=i.name")}
            return [dict(r)|({'camera_device':cameras[r['camera']]} if r['camera'] in cameras else {})|{key:json.loads(r[key] or '{}') for key in ('metric_meta','calibration_meta')}|({'kind':overrides[r['id']]['kind'],'stage':overrides[r['id']]['stage'],'classification_override':True} if r['id'] in overrides else {}) for r in c.execute('SELECT frames.*, trains.name AS train_name FROM frames LEFT JOIN trains ON trains.id=frames.train_id WHERE frames.unregistered=0 ORDER BY observed DESC,path,image_index')]
    def frame_header(self,frame_id):
        with self.connect() as c:
            row=c.execute('SELECT id,raw FROM frames WHERE id=? AND unregistered=0',(frame_id,)).fetchone()
        if row is None:raise ValueError('Unknown frame')
        return {'id':row['id'],'raw':json.loads(row['raw'] or '{}')}
    def trains(self):
        with self.connect() as c:
            return [dict(r) | {'components':json.loads(r['components'])} for r in c.execute('SELECT trains.*,(SELECT COUNT(*) FROM frames WHERE train_id=trains.id AND unregistered=1) AS hidden_images FROM trains')]
    def add_train(self,data):
        if not str(data.get('name','')).strip():
            raise ValueError('An optical train needs a name')
        # Filters are not part of a train: they change between lights and are recorded per frame.
        keys = ['telescope','mount','camera','sensor','filter_wheel','guide_scope','guide_camera','focuser','rotator','notes']
        sensor=str(data.get('sensor') or '')
        if sensor not in ('',*SENSORS):raise ValueError('Sensor must be mono, color or unknown')
        with self.connect() as c:
            cursor = c.execute('INSERT INTO trains(name,components) VALUES(?,?)', (str(data['name']).strip(),json.dumps({k:str(data.get(k) or '') for k in keys})))
            return cursor.lastrowid
    def asset_library(self):
        from .assets import library
        with self.connect() as c:saved=[dict(r) for r in c.execute('SELECT key,task FROM todo_state')]
        return library(self.snapshot(),saved)
    def todo_settings(self):
        from .tasks import DEFAULTS
        with self.connect() as c:row=c.execute('SELECT value FROM todo_preferences WHERE id=1').fetchone()
        return DEFAULTS|(json.loads(row[0]) if row else {})
    def configure_todos(self,data):
        from .tasks import validate_settings
        values=validate_settings(self.todo_settings()|data)
        with self.connect() as c:c.execute('INSERT INTO todo_preferences VALUES(1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value',(json.dumps(values),))
        return values
    def todos(self):
        from .tasks import view
        return view(self)
    def update_todo(self,data):
        from .tasks import TYPES,STATES,verify
        action=data.get('action','update')
        if action=='create':
            kind=data.get('type','other');title=str(data.get('title','')).strip()
            if kind not in TYPES or not title or len(title)>200:raise ValueError('Choose a task type and a title (up to 200 characters)')
            task={'key':'manual-'+uuid.uuid4().hex,'type':kind,'title':title,'manual':True,'status':'open','frame_ids':[],'detail':'Manually created task.'}
            if data.get('target'):
                if not any(t['name']==data['target'] for t in self.snapshot()['targets']):raise ValueError('Unknown task target')
                task['target']=data['target']
        else:
            task=next((t for t in self.todos()['tasks'] if t['key']==data.get('key')),None)
            if task is None:raise ValueError('Unknown task; refresh the Todo page')
            task=dict(task)
        if action=='verify':
            if task['status']=='resolved':raise ValueError('These candidates are no longer current; refresh the Todo page')
            task['verification']=verify(self,task)
        elif action not in {'create','update'}:raise ValueError('Unknown task action')
        state=data.get('status',task['status']);notes=str(data.get('notes',task.get('notes','')))
        if state=='resolved' and task['status']=='resolved':state='open' # Still derived as resolved on the next view.
        if state not in STATES:raise ValueError('Choose open, done or dismissed')
        if len(notes)>10000:raise ValueError('Task notes exceed 10000 characters')
        task.update(status=state,notes=notes)
        with self.connect() as c:c.execute('INSERT INTO todo_state VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET status=excluded.status,notes=excluded.notes,task=excluded.task',(task['key'],state,notes,json.dumps(task)))
        return task
    def decide_stacking(self,data):
        from .stack_status import decide
        return decide(self,data)
    def train_defaults(self):
        with self.connect() as c:
            return [dict(r) for r in c.execute('SELECT * FROM train_defaults')]
    def equipment(self):
        return detected(self.frames(),self.trains(),self.train_defaults(),*self.equipment_aliases())
    def apply_train_defaults(self):
        rules=self._default_rules()
        if not rules:return 0
        # A configuration merged in the equipment review takes the default of its reported-name variants,
        # so the rule is resolved per configuration, as the Optical trains page shows it.
        keys,variants=self._configurations()
        trains={key:default_for(rules,key,raw) for key,raw in variants.items()}
        updates=[(trains[key],frame_id) for frame_id,key in keys.items() if trains[key] is not None]
        with self.connect() as c:
            c.executemany('UPDATE frames SET train_id=? WHERE id=? AND train_id IS NULL',updates)
        return len(updates)
    def set_train_default(self,data):
        key=data.get('signature')
        suggestion=next((g for g in self.equipment()['suggestions'] if g['signature']==key),None)
        if suggestion is None:raise ValueError('Unknown detected session configuration')
        train_id=data.get('train_id')
        with self.connect() as c:
            if train_id is None:
                c.execute('DELETE FROM train_defaults WHERE signature=?',(key,))
                return {'train_id':None,'assigned':0}
            if type(train_id) is not int:raise ValueError('Choose an optical train')
            train=c.execute('SELECT components FROM trains WHERE id=?',(train_id,)).fetchone()
            if train is None:raise ValueError('Unknown optical train')
            chosen=json.loads(train['components']);aliases,_,moves,_,splits=self.equipment_aliases();chosen=canonical(placed({k:v for k,v in chosen.items() if k!='sensor'},moves),aliases,splits)|{'sensor':chosen.get('sensor','')}
            conflicts=component_conflicts(suggestion['components'],chosen)+(['sensor'] if sensor_conflict(suggestion,chosen) else [])
            if conflicts:raise ValueError('Optical train conflicts with detected '+', '.join(conflicts))
            c.execute('INSERT INTO train_defaults VALUES(?,?) ON CONFLICT(signature) DO UPDATE SET train_id=excluded.train_id',(key,train_id))
        return {'train_id':train_id,'assigned':self.apply_train_defaults()}
    def assign(self,ids,train_id):
        if not isinstance(ids,list) or not ids or len(ids)>10000:
            raise ValueError('Select between 1 and 10000 frames')
        with self.connect() as c:
            if train_id is not None and not c.execute('SELECT id FROM trains WHERE id=?',(train_id,)).fetchone():
                raise ValueError('Unknown optical train')
            c.executemany('UPDATE frames SET train_id=? WHERE id=?', [(train_id,int(i)) for i in ids])
    def links(self):
        with self.connect() as c:
            return [dict(r) for r in c.execute('SELECT links.* FROM links JOIN frames child ON child.id=links.child_id JOIN frames parent ON parent.id=links.parent_id WHERE child.unregistered=0 AND parent.unregistered=0')]
    def link(self,child,parent,relation):
        if relation not in {'calibration','derived_from'} or child==parent:
            raise ValueError('Invalid relationship')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            rows = c.execute('SELECT id,kind FROM frames WHERE id IN (?,?)',(child,parent)).fetchall()
            if len(rows)!=2:
                raise ValueError('Unknown frame')
            if relation=='calibration' and next(r['kind'] for r in rows if r['id']==parent) not in {'FLAT','DARK','BIAS','DARKFLAT'}:
                raise ValueError('Calibration parent must be a calibration frame')
            # Directed graph must remain acyclic across both relationship types.
            reachable = c.execute('WITH RECURSIVE parents(id) AS (SELECT parent_id FROM links WHERE child_id=? UNION SELECT l.parent_id FROM links l JOIN parents p ON l.child_id=p.id) SELECT id FROM parents',(parent,)).fetchall()
            if child in [r[0] for r in reachable]:
                raise ValueError('Relationship would create a cycle')
            c.execute('INSERT OR IGNORE INTO links VALUES(?,?,?)',(child,parent,relation))
    def candidates(self,frame_id):
        rows = self.frames()
        light = next((r for r in rows if r['id']==frame_id),None)
        if not light:
            raise ValueError('Unknown frame')
        if light['kind']!='LIGHT' or light['stage']!='RAW':
            return []
        s = self.settings()
        results = []
        for r in rows:
            if r['kind'] not in {'FLAT','DARK','BIAS'} or not r['present'] or r['scan_error']:
                continue
            reasons, missing, conflicts = compatibility(light,r,s)
            if conflicts:
                continue
            results.append({'id':r['id'],'path':r['path'],'kind':r['kind'],'stage':r['stage'],
                            'matched':reasons,'unknown':missing,'status':'review' if missing else 'compatible metadata'})
        return sorted(results,key=lambda r:(r['stage']!='MASTER',len(r['unknown'])))
    def set_target_cover(self, target, frame_id):
        if not isinstance(target,str) or not target:
            raise ValueError('A target name is required')
        item = next((t for t in self.snapshot()['targets'] if t['name']==target),None)
        if item is None:
            raise ValueError('Unknown target')
        if frame_id is not None and (type(frame_id) is not int or frame_id not in item['processed_ids']):
            raise ValueError('Choose an available processed image associated with this target')
        with self.connect() as c:
            if frame_id is None:
                c.execute('DELETE FROM target_covers WHERE target=?',(target,))
            else:
                c.execute('INSERT INTO target_covers VALUES(?,?) ON CONFLICT(target) DO UPDATE SET frame_id=excluded.frame_id',(target,frame_id))
        return {'target':target,'preferred_cover_id':frame_id}

    @staticmethod
    def _coordinate_targets(valid,radius):
        """Suggest targets for unnamed lights from header pointing; flag named lights pointing elsewhere."""
        references=reference_positions(valid)
        if not references:return
        for r in valid:
            if r['kind']!='LIGHT' or r['stage'] not in {'RAW','MASTER'} or not r['position']:continue
            if r['target'] in (None,'','Unassigned'):
                name,distance,near=suggest(r['position'],references,radius)
                if name:
                    r['target']=name
                    r['target_source']={'source':'coordinates','reference':name,'separation':distance,'position_source':r['position']['source']}
                elif near:
                    r['target_source']={'source':'ambiguous coordinates','candidates':near}
            elif r['target'] in references and separation(r['position'],references[r['target']])>radius:
                name,distance,_=suggest(r['position'],references,radius)
                if name and name!=r['target']:
                    r['target_source']={'source':'coordinate conflict','nearest':name,'separation':distance,
                                        'own_separation':round(separation(r['position'],references[r['target']]),3)}
    def processing_records(self):
        with self.connect() as c:return [dict(r)|{'reviewed_ids':json.loads(r['reviewed_ids']),'input_ids':json.loads(r['input_ids'])} for r in c.execute('SELECT * FROM session_processing')]
    def _pier_sides(self):
        """'E' or 'W' for raw lights whose capture program recorded the side of the mount; it changes at the meridian flip."""
        with self.connect() as c:
            rows=c.execute("SELECT id,json_extract(raw,'$.PIERSIDE') FROM frames WHERE unregistered=0 AND json_extract(raw,'$.PIERSIDE') IS NOT NULL").fetchall()
        sides={i:str(v).strip().lower().removeprefix('pier') for i,v in rows}
        return {i:v[0].upper() for i,v in sides.items() if v in {'e','w','east','west'}}
    def _trails(self):
        """The trail rating of every light that was searched and has not changed since."""
        from . import measure,trails
        with self.connect() as c:
            return dict(c.execute('''SELECT f.id,json_extract(m.data,'$.trail') FROM measurements m JOIN frames f ON f.id=m.frame_id
                WHERE m.size=f.size AND f.mtime IN (m.mtime,-1) AND m.revision=? AND json_extract(m.data,'$.trail_revision')=?''',(measure.REVISION,trails.REVISION)).fetchall())
    def version(self):
        """Changes whenever any connection (this process or another, e.g. a CLI scan) commits to the catalog."""
        with self._watch_lock:
            if self._watch is None:
                self._watch = sqlite3.connect(self.db, timeout=30, check_same_thread=False)
            return self._watch.execute('PRAGMA data_version').fetchone()[0]
    def snapshot(self):
        """Derived catalog view, rebuilt only after the database changed. Callers must treat it as read-only."""
        version = self.version()
        with self._snapshot_lock:  # concurrent page requests share one build
            cached = self._snapshot_cache
            if cached is not None and cached[0] == version:
                return cached[1]
            value = self._build_snapshot()
            self._snapshot_cache = (version, value)
            return value
    def _build_snapshot(self):
        rows=self.frames()
        settings=self.settings();trail=self._trails();pier=self._pier_sides()
        for r in rows:
            if r['id'] in pier and r['kind']=='LIGHT' and r['stage']=='RAW':r['pier_side']=pier[r['id']]
            if trail.get(r['id']) is not None and r['kind']=='LIGHT' and r['stage']=='RAW':
                r['trail']=trail[r['id']];r['metric_meta']['trail']={'unit':TRAIL_UNIT,'source':'Measured by AstroVault'}
            r['position']={'ra':r['ra'],'dec':r['dec'],'source':r['coordinate_source']} if r['ra'] is not None and r['dec'] is not None else None
        valid=[r for r in rows if r['present'] and not r['scan_error']]
        self._coordinate_targets(valid,settings['coordinate_match_degrees'])
        lights=[r for r in valid if r['kind']=='LIGHT' and r['stage']=='RAW']
        sessions={}
        for r in lights:
            if not r['night']:
                continue
            # Inferred equipment is explicitly incomplete; users assign complete trains.
            train = str(r['train_id']) if r['train_id'] is not None else 'inferred:'+str(r['camera'])+'|'+str(r['telescope'])
            key=(r['target'],r['night'],train)
            g=sessions.setdefault(key,{'target':r['target'],'night':r['night'],'train':r['train_name'] or 'Unassigned · '+str(r['telescope'] or '?')+' / '+str(r['camera'] or '?'),'train_key':train,'frames':[]})
            g['frames'].append(r)
        sess=[]
        def metric(items,key):
            groups={}
            for item in items:
                if item.get(key) is not None:
                    measured_unit=item.get('metric_meta',{}).get(key,{}).get('unit','as recorded')
                    groups.setdefault(measured_unit,[]).append(item[key])
            if not groups:return None
            summaries={unit:{'min':min(v),'median':statistics.median(v),'max':max(v),'count':len(v),'unit':unit} for unit,v in groups.items()}
            if len(summaries)==1:return next(iter(summaries.values()))|{'by_unit':summaries}
            return {'min':None,'median':None,'max':None,'count':sum(len(v) for v in groups.values()),'unit':'mixed units','by_unit':summaries}
        for g in sessions.values():
            fr=g.pop('frames')
            g.update(frame_ids=[r['id'] for r in fr],count=len(fr),exposure=sum(r['exposure'] or 0 for r in fr),
                     start=min(r['observed'] for r in fr),end=max(r['observed'] for r in fr),
                     metrics={k:metric(fr,k) for k in [*METRICS,'trail']})
            sess.append(g)
        targets={}
        years={}
        for r in lights:
            g=targets.setdefault(r['target'],{'name':r['target'],'exposure':0,'count':0,'filters':set(),'trains':set(),'nights':set()})
            g['exposure']+=r['exposure'] or 0
            g['count']+=1
            if r['filter']: g['filters'].add(r['filter'])
            if r['night']: g['nights'].add(r['night'])
            g['trains'].add(r['train_name'] or 'Unassigned')
            if r['observed']:
                year=r['observed'][:4]
                years[year]=years.get(year,0)+(r['exposure'] or 0)
        # Processed-only objects are useful targets too. Display associations do not alter raw metadata.
        for r in valid:
            if r['stage']=='PROCESSED' and r['kind'] not in {'DARK','FLAT','BIAS','DARKFLAT'} and r['target']!='Unassigned':
                targets.setdefault(r['target'],{'name':r['target'],'exposure':0,'count':0,'filters':set(),'trains':set(),'nights':set()})
        processed = {}
        known_names,roots = list(targets),self.roots()
        from .processing import ancestry
        by_id={r['id']:r for r in rows}
        source_map=ancestry(rows,self.links())
        references=reference_positions(valid)
        for r in valid:
            names={by_id[i]['target'] for i in source_map.get(r['id'],set()) if by_id[i]['target']!='Unassigned'}
            match = (next(iter(names)),'Confirmed source relationships') if len(names)==1 else processed_target(r|{'stage':'PROCESSED'} if r['stage']=='MASTER' else r,known_names,roots)
            if not match and r['stage']=='PROCESSED' and r['kind'] not in {'DARK','FLAT','BIAS','DARKFLAT'} and r['position']:
                name,distance,_=suggest(r['position'],references,settings['coordinate_match_degrees'])
                if name:match=(name,f'coordinates ({distance:.2f}° from target centre)')
            if match:
                name,reason = match
                r['display_target'],r['target_association'] = name,reason
                if r['stage']=='PROCESSED':processed.setdefault(name,[]).append(r)
        with self.connect() as c:
            preferred_covers = dict(c.execute('SELECT target,frame_id FROM target_covers').fetchall())
        for name,g in targets.items():
            assets=sorted(processed.get(name,[]),key=processed_order)
            g['processed_ids']=[r['id'] for r in assets]
            g['processed_count']=len(assets)
            preferred=preferred_covers.get(name)
            g['preferred_cover_id']=preferred
            g['cover_is_preferred']=preferred in g['processed_ids']
            g['cover_id']=preferred if g['cover_is_preferred'] else assets[0]['id'] if assets else None
        for g in targets.values():
            for k in ['filters','trains','nights']: g[k]=sorted(g[k])
            g['first']=g['nights'][0] if g['nights'] else None
            g['last']=g['nights'][-1] if g['nights'] else None
            g['sessions']=sum(x['target']==g['name'] for x in sess)
        campaigns=[]
        gap=self.settings()['campaign_gap_days']
        for target in targets:
            nights=targets[target]['nights']
            groups=[]
            for n in nights:
                if not groups or (date.fromisoformat(n)-date.fromisoformat(groups[-1][-1])).days>gap:
                    groups.append([])
                groups[-1].append(n)
            for group in groups:
                members=[x for x in sess if x['target']==target and x['night'] in group]
                campaigns.append({'target':target,'first':group[0],'last':group[-1],'nights':len(group),
                                  'sessions':len(members),'exposure':sum(x['exposure'] for x in members),
                                  'frame_ids':[i for member in members for i in member['frame_ids']]})
        members=lambda c:[x for x in sess if x['target']==c['target'] and c['first']<=x['night']<=c['last']]
        # Guide setups by their confirmed names, for each session. PHD2 profiles of one scope count once.
        aliases,sensors,moves,known_equipment,splits=self.equipment_aliases();guides={}
        def guide(r):
            key=(r['guide_profile'],r['guide_camera'],r['camera'])
            if key not in guides:
                values=canonical({'guide_scope':key[0],'guide_camera':key[1] or '','camera':aliases.get('camera',{}).get(key[2],key[2])},aliases,splits)
                guides[key]=' / '.join(v for v in (values['guide_scope'],values['guide_camera']) if v)
            return guides[key]
        for g in sess:g['guiding']=sorted({guide(by_id[i]) for i in g['frame_ids'] if by_id[i]['guide_profile']})
        evidence=associate(rows,sess,campaigns,self.links(),self.stack_logs(),settings,self.roots(),source_map,members)
        value={'stack_logs':evidence['logs'],'equipment':detected(rows,self.trains(),self.train_defaults(),aliases,sensors,moves,known_equipment,splits),'guide_logs':self.guide_logs(),'quality_exports':self.quality_exports(),'settings':self.settings(),'roots':self.roots(),'trains':self.trains(),'frames':rows,'links':self.links(),'processing_records':self.processing_records(),
                'targets':list(targets.values()),'sessions':sorted(sess,key=lambda x:x['night'],reverse=True),'campaigns':campaigns,
                'stats':{'exposure':sum(r['exposure'] or 0 for r in lights),'raw_lights':len(lights),'sessions':len(sess),
                         'nights':len({r['night'] for r in lights if r['night']}),'targets':len(targets),'years':years,'monthly':monthly_summary(lights),
                         'missing_dates':sum(not r['night'] for r in lights),'metrics':{k:metric(lights,k) for k in [*METRICS,'trail']}}}
        from .stack_status import annotate
        with self.connect() as c:decisions=dict(c.execute("SELECT key,status FROM todo_state WHERE key LIKE 'stack-%'").fetchall())
        annotate(value,source_map,decisions)
        return value
