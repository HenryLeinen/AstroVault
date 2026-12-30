from . import processing
from . import selection
from .assistant import OLLAMA_URL, Assistant
from .folders import browse as browse_folders
import argparse
import gzip
import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from .catalog import Catalog
from .thumbnails import Thumbnailer
from .measurements import Measurements
from .stacking import Stacking
from .objects import Objects
from .movers import Movers
from . import __version__, desktop, disks
from . import skyview
from .coverage import summarize as catalog_coverage
from .archive import listing as registered_files

STATIC = Path(__file__).parent/'static'

def make_handler(catalog, allowed_hosts=()):
    configured_hosts = {h.lower().strip('[]') for h in allowed_hosts}
    lock = threading.Lock()
    state = {'running':False, 'result':None, 'progress':None}
    thumbnailer = Thumbnailer(Path(catalog.db).parent/'thumbnails')
    assistant = Assistant(catalog, thumbnailer)
    measurements = Measurements(catalog)
    measurements.busy = lambda: state['running']
    stacking = Stacking(catalog, measurements)
    objects = Objects(catalog, measurements)
    assistant.objects = objects
    movers = Movers(catalog, measurements)
    previews = skyview.Previews(catalog, thumbnailer)
    assistant_busy = threading.Lock()  # One conversation turn at a time: the local model shares one GPU.
    # Catalog-derived responses, keyed by request path and valid until the database changes.
    responses, responses_lock, boot = {}, threading.Lock(), os.urandom(4).hex()
    def follow_disks():
        """Follows a disk that is mounted under another name now. False while a scan is running, which does it itself."""
        with lock:
            if state['running']:return False
            moves,problems=catalog.follow_disks()
        for m in moves:print(f"Archive disk found under another name: {m['from']} is now {m['to']}",flush=True)
        for p in problems:print(p,file=sys.stderr,flush=True)
        return True
    def local_client(request):
        return request.client_address[0] in {'127.0.0.1','::1','::ffff:127.0.0.1'}
    class Handler(BaseHTTPRequestHandler):
        quit = None  # ends the server; set when it was started from a menu entry and has no terminal
        def accepts_gzip(self):
            return any(part.split(';')[0].strip()=='gzip' for part in self.headers.get('Accept-Encoding','').split(','))
        def respond(self, status, value, mime='application/json', etag=None, compressed=None):
            body = value if isinstance(value,(bytes,bytearray)) else json.dumps(value,allow_nan=False).encode()
            textual = mime.startswith('text/') or mime=='application/json'
            if status==304:
                payload, encoding = b'', None
            elif textual and len(body)>1024 and self.accepts_gzip():
                payload, encoding = compressed if compressed is not None else gzip.compress(body,5), 'gzip'
            else:
                payload, encoding = body, None
            self.send_response(status)
            self.send_header('Content-Type',mime+('; charset=utf-8' if textual else ''))
            if status!=304:
                self.send_header('Content-Length',str(len(payload)))
                # Uncompressed size lets the page show download progress of large responses.
                self.send_header('X-Content-Length',str(len(body)))
            if encoding:
                self.send_header('Content-Encoding',encoding)
                self.send_header('Vary','Accept-Encoding')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")
            if etag:
                # Revalidated on every use: unchanged catalog data is answered with 304 Not Modified.
                self.send_header('ETag',etag)
                self.send_header('Cache-Control','no-cache')
            else:
                self.send_header('Cache-Control','no-store')
            try:
                self.end_headers()
                if self.command!='HEAD':
                    self.wfile.write(payload)
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
                # The browser closed the connection (reload, navigation); nothing left to answer.
                self.close_connection=True
                self.log_message('client closed the connection before %s finished (%d bytes)',self.path,len(body))
        def respond_cached(self, build):
            """Serve a catalog-derived JSON response from cache while the catalog version is unchanged."""
            version = catalog.version()
            with responses_lock:
                entry = responses.get(self.path)
            if entry is None or entry['version']!=version:
                body = json.dumps(build(),allow_nan=False).encode()
                entry = {'version':version,'etag':f'"{boot}-{version}-{len(body)}"','body':body,'gzip':None}
                with responses_lock:
                    for key in [k for k,v in responses.items() if v['version']!=version]:
                        del responses[key]
                    if len(responses)>=64:
                        responses.clear()
                    responses[self.path] = entry
            if self.headers.get('If-None-Match')==entry['etag']:
                return self.respond(304,b'','application/json',entry['etag'])
            if self.accepts_gzip() and entry['gzip'] is None:
                entry['gzip'] = gzip.compress(entry['body'],5)
            return self.respond(200,entry['body'],'application/json',entry['etag'],entry['gzip'])
        def stream_assistant(self, data):
            """Answer one chat turn as newline-delimited JSON events while the local model works."""
            if not assistant_busy.acquire(blocking=False):
                return self.respond(409,{'error':'The assistant is still answering another question. Try again in a moment.'})
            try:
                self.send_response(200)
                self.send_header('Content-Type','application/x-ndjson; charset=utf-8')
                self.send_header('Cache-Control','no-store')
                self.send_header('X-Content-Type-Options','nosniff')
                self.send_header('Connection','close')
                self.end_headers()
                self.close_connection=True
                def emit(event):
                    self.wfile.write(json.dumps(event,ensure_ascii=False,default=str).encode()+b'\n')
                    self.wfile.flush()
                try:
                    assistant.chat(data,emit)
                except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
                    self.log_message('client closed the assistant stream')
                except Exception as error:
                    try: emit({'type':'error','text':str(error)})
                    except OSError: pass
            finally:
                assistant_busy.release()
        def allowed_host(self):
            hosts = self.headers.get_all('Host', [])
            if len(hosts) != 1:
                return False
            try:
                authority = urlparse('http://'+hosts[0])
                if authority.username or authority.password or authority.path or authority.query or authority.fragment:
                    return False
                hostname = authority.hostname
                port = authority.port if authority.port is not None else 80
                # The socket's local destination also covers the actual LAN address
                # when listening on all interfaces, without accepting arbitrary DNS.
                local = self.connection.getsockname()[0].lower()
                allowed = configured_hosts | {'localhost','127.0.0.1','::1',local,
                    socket.gethostname().lower(), socket.gethostname().split('.')[0].lower()}
                return hostname in allowed and port == self.server.server_port
            except ValueError:
                return False
        def do_GET(self):
            if not self.allowed_host():
                return self.respond(403,{'error':'Host is not allowed'})
            url=urlparse(self.path)
            try:
                if url.path=='/api/quality-selection':
                    return self.respond(200,selection.state(catalog,json.loads(parse_qs(url.query)['scope'][0])))
                if url.path=='/api/stacking-set':
                    query=parse_qs(url.query)
                    return self.respond(200,selection.export_set(catalog,query['id'][0],query.get('format',['json'])[0]))
                if url.path=='/api/folders':
                    query=parse_qs(url.query)
                    return self.respond(200,browse_folders(query.get('path',[None])[0],query.get('q',[''])[0],int(query.get('page',['0'])[0])))
                if url.path=='/api/catalog':
                    # Full raw headers are fetched per image (/api/frame-header); they dominate response size.
                    def catalog_view():
                        snapshot=dict(catalog.snapshot())
                        snapshot['frames']=[{k:v for k,v in f.items() if k!='raw'} for f in snapshot['frames']]
                        return snapshot
                    return self.respond_cached(catalog_view)
                if url.path=='/api/assistant-status':
                    return self.respond(200,assistant.status()|{'busy':assistant_busy.locked()})
                if url.path=='/api/assistant-conversations':
                    return self.respond(200,{'conversations':assistant.conversations()})
                if url.path=='/api/assistant-conversation':
                    return self.respond(200,assistant.conversation(parse_qs(url.query)['id'][0]))
                if url.path=='/api/equipment-review':
                    return self.respond(200,catalog.equipment_review())
                if url.path=='/api/frame-header':
                    return self.respond(200,catalog.frame_header(int(parse_qs(url.query)['id'][0])))
                if url.path=='/api/assets':
                    def asset_view():
                        value=dict(catalog.asset_library())
                        for key in ('masters','processed'):
                            value[key]=[{k:v for k,v in f.items() if k!='raw'} for f in value[key]]
                        return value
                    return self.respond_cached(asset_view)
                if url.path=='/api/todos':
                    return self.respond_cached(catalog.todos)
                if url.path=='/api/files':
                    query=parse_qs(url.query)
                    return self.respond_cached(lambda:registered_files(catalog.snapshot(),query.get('target',[None])[0],query.get('session',[None])[0],query.get('related',['1'])[0]!='0',query.get('folder',[''])[0],query.get('q',[''])[0],int(query.get('page',['0'])[0])))
                if url.path=='/api/app':
                    return self.respond(200,{'app':'AstroVault','version':__version__,'quit':Handler.quit is not None,**({'catalog':str(Path(catalog.db).resolve()),'program':sys.prefix} if local_client(self) else {})})
                if url.path=='/api/sites':
                    return self.respond_cached(catalog.sites)
                if url.path=='/api/coverage':
                    query=parse_qs(url.query)
                    return self.respond_cached(lambda:catalog_coverage(catalog.snapshot(),query.get('catalog',['messier'])[0],query.get('q',[''])[0],query.get('status',[''])[0],int(query.get('page',['0'])[0])))
                if url.path=='/api/scan':
                    with lock:
                        value=dict(state)
                    return self.respond(200,value)
                if url.path=='/api/objects-status':
                    return self.respond(200,objects.status())
                if url.path in {'/api/objects','/api/object-images'}:
                    query={k:v[0] for k,v in parse_qs(url.query).items()}
                    if url.path=='/api/object-images':
                        return self.respond(200,objects.images(query['object'],query.get('state','')))
                    return self.respond(200,objects.query(query.get('q',''),query.get('type',''),query.get('state',''),query.get('target',''),int(query.get('page','0'))))
                if url.path=='/api/image-objects':
                    return self.respond(200,objects.image(int(parse_qs(url.query)['id'][0]),outlines=True))
                if url.path=='/api/sky':
                    return self.respond(200,skyview.overview(catalog,thumbnailer))
                if url.path=='/api/sky-status':
                    return self.respond(200,previews.status())
                if url.path=='/api/sky-map':
                    return self.respond(200,(Path(__file__).parent/'data/sky-map.json').read_bytes())
                if url.path=='/api/moving':
                    return self.respond(200,movers.overview())
                if url.path=='/api/moving-session':
                    return self.respond(200,movers.session(parse_qs(url.query)['session'][0]))
                if url.path=='/api/moving-marks':
                    return self.respond(200,movers.marks(int(parse_qs(url.query)['id'][0])))
                if url.path=='/api/moving-status':
                    return self.respond(200,movers.status())
                if url.path=='/api/moving-picture':
                    query=parse_qs(url.query)
                    kind=query.get('kind',['picture'])[0]
                    payload=movers.picture(int(query['id'][0]),kind)
                    return self.respond(200,payload,'image/gif' if kind=='movie' else 'image/png') if payload else self.respond(404,{'error':'Not found'})
                if url.path=='/api/stacking':
                    return self.respond(200,stacking.status())
                if url.path=='/api/measure-waiting':
                    return self.respond(200,{'waiting':len(measurements.waiting())})
                if url.path=='/api/measure':
                    return self.respond(200,measurements.status())
                if url.path=='/api/thumbnail':
                    query = parse_qs(url.query)
                    frame_id = int(query['id'][0])
                    with catalog.connect() as c:
                        row = c.execute('SELECT * FROM frames WHERE id=?', (frame_id,)).fetchone()
                    if row is None:
                        return self.respond(404,{'error':'Unknown image'})
                    record = dict(row)
                    source = Path(record['path']).resolve()
                    if not record['present'] or not source.is_file():
                        return self.respond(404,{'error':'Image file is currently unavailable'})
                    if not any(source.is_relative_to(Path(root)) for root in catalog.roots()):
                        return self.respond(403,{'error':'Image is outside registered archive roots'})
                    try:
                        payload = thumbnailer.render(record,int(query.get('size',['384'])[0]),query.get('stretch',['auto'])[0])
                    except Exception as error:
                        return self.respond(422,{'error':str(error)})
                    return self.respond(200,payload,'image/jpeg')
                if url.path=='/api/candidates':
                    return self.respond(200,catalog.candidates(int(parse_qs(url.query)['id'][0])))
                assets={'/menu.js':'menu.js','/measuring.js':'measuring.js','/theme.js':'theme.js','/contents-model.js':'contents-model.js','/session-contents.js':'session-contents.js','/stack-status.js':'stack-status.js','/themes.css':'themes.css','/processing-ui.js':'processing-ui.js','/quality-model.js':'quality-model.js','/quality-ui.js':'quality-ui.js','/best-stack.js':'best-stack.js','/best-model.js':'best-model.js','/best-stacking.js':'best-stacking.js','/assistant-ui.js':'assistant-ui.js','/asset-model.js':'asset-model.js','/assets.js':'assets.js','/archive-model.js':'archive-model.js','/archive-ui.js':'archive-ui.js','/todos.js':'todos.js','/slideshow.js':'slideshow.js','/coverage.js':'coverage.js','/objects.js':'objects.js','/object-marks.js':'object-marks.js','/moving.js':'moving.js','/sky.js':'sky.js','/sky-model.js':'sky-model.js','/equipment.js':'equipment.js','/inventory.js':'inventory.js','/target-model.js':'target-model.js','/':'index.html','/app.js':'app.js','/style.css':'style.css','/charts.js':'charts.js','/explorer.js':'explorer.js','/session-model.js':'session-model.js','/monthly.js':'monthly.js','/dashboard.js':'dashboard.js'}
                if url.path not in assets:
                    return self.respond(404,{'error':'Not found'})
                name=assets[url.path]
                mime={'html':'text/html','js':'text/javascript','css':'text/css'}[name.split('.')[-1]]
                self.respond(200,(STATIC/name).read_bytes(),mime)
            except (ValueError,KeyError,OSError) as e:
                self.respond(400,{'error':str(e)})
        def do_POST(self):
            if not self.allowed_host():
                return self.respond(403,{'error':'Host is not allowed'})
            # JSON-only same-origin mutations; no CORS and no cross-origin forms.
            origin=self.headers.get('Origin')
            if origin and origin != 'http://'+self.headers.get('Host',''):
                return self.respond(403,{'error':'Cross-origin request rejected'})
            if self.headers.get('Content-Type','').split(';')[0]!='application/json':
                return self.respond(415,{'error':'JSON required'})
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=1024*1024:
                    raise ValueError('Invalid request size')
                data=json.loads(self.rfile.read(length))
                if not isinstance(data,dict):
                    raise ValueError('Expected JSON object')
                path=urlparse(self.path).path
                if path=='/api/assistant':
                    return self.stream_assistant(data)
                if path=='/api/quit':
                    if Handler.quit is None or not local_client(self):
                        return self.respond(403,{'error':'AstroVault can only be ended on the computer it runs on, in the terminal where it was started'})
                    self.respond(200,{'result':True})
                    threading.Thread(target=Handler.quit,daemon=True).start()
                    return
                if path in {'/api/roots','/api/unregister-roots'}:
                    with lock:
                        if state['running']:
                            return self.respond(409,{'error':'Wait for the current scan before changing archive folders'})
                        if path=='/api/roots':
                            if 'paths' in data and 'path' in data:
                                raise ValueError('Choose a single path or a folder list')
                            value=catalog.add_roots(data['paths']) if 'paths' in data else catalog.add_root(data['path'])
                        else:
                            value=catalog.unregister_roots(data.get('path'), data.get('all',False))
                elif path in {'/api/processing-assignment','/api/image-classification'}:
                    with lock:
                        if state['running']:
                            return self.respond(409,{'error':'Wait for the scan before assigning processing outputs'})
                        value=processing.assign(catalog,data) if path=='/api/processing-assignment' else processing.classify(catalog,data)
                elif path in {'/api/quality-thresholds','/api/stacking-sets'}:
                    with lock:
                        if state['running']:
                            return self.respond(409,{'error':'Wait for the current scan before saving quality selections'})
                        value=selection.update(catalog,data) if path=='/api/quality-thresholds' else selection.create_set(catalog,data)
                elif path=='/api/settings':
                    with lock:
                        if state['running']:
                            return self.respond(409,{'error':'Wait for the current scan before changing settings'})
                        value=catalog.configure(data)
                elif path=='/api/measurements': value=measurements.values(data.get('ids'))
                elif path=='/api/saved-selections': value=selection.saved_for(catalog,data.get('ids'))
                elif path=='/api/measure-all': value=measurements.measure_waiting()
                elif path=='/api/measure-all-cancel': value=measurements.cancel_background()
                elif path=='/api/objects-search':
                    with lock:
                        if state['running']:
                            return self.respond(409,{'error':'Wait for the current scan before searching images for objects'})
                        if data.get('all') is not True and 'ids' not in data:
                            raise ValueError('Choose images to search')
                        value=objects.start(None if data.get('all') is True else data['ids'],data.get('again') is True)
                elif path=='/api/objects-cancel': value=objects.cancel()
                elif path=='/api/moving-search':
                    with lock:
                        if state['running']:
                            return self.respond(409,{'error':'Wait for the current scan before searching for moving objects'})
                        value=movers.start(data.get('session'),data.get('all') is True)
                elif path=='/api/sky-prepare': value=previews.start(data.get('ids'))
                elif path=='/api/sky-hide': value=skyview.hide(catalog,data.get('id'),data.get('hidden'))
                elif path=='/api/sky-cancel': value=previews.cancel()
                elif path=='/api/moving-movie':
                    with lock:
                        if state['running']:
                            return self.respond(409,{'error':'Wait for the current scan before making a movie'})
                        value=movers.make_movie(data.get('id'))
                elif path=='/api/moving-cancel': value=movers.cancel()
                elif path=='/api/moving-names': value=movers.names(data.get('session'))
                elif path=='/api/measure-cancel': value=measurements.cancel()
                elif path=='/api/stacking': value=stacking.overview(data.get('ids'))
                elif path=='/api/stacking-calibration': value=stacking.calibration(data.get('ids'))
                elif path=='/api/stacking-export': value=stacking.export(data.get('ids'),data.get('use'),data.get('calibrate') is not False,data.get('chosen'))
                elif path=='/api/stacking-folder': value=stacking.set_folder(data.get('path'))
                elif path=='/api/stacking-prepare': value=stacking.prepare(data.get('ids'),data.get('dark'),data.get('flat'))
                elif path=='/api/stacking-stack': value=stacking.stack(data.get('set'),data.get('ids'),data.get('label',''))
                elif path=='/api/stacking-renew': value=stacking.renew(data.get('set'))
                elif path=='/api/stacking-measure': value=stacking.measure(data.get('set'))
                elif path=='/api/stacking-cancel': value=stacking.cancel()
                elif path=='/api/stacking-remove': value=stacking.remove(data.get('set'),data.get('what'),data.get('stack'))
                elif path=='/api/measure':
                    with lock:
                        if state['running']:
                            return self.respond(409,{'error':'Wait for the current scan before measuring images'})
                        value=measurements.start(data.get('ids'),data.get('again') is True)
                elif path=='/api/assistant-delete':
                    if assistant_busy.locked():
                        return self.respond(409,{'error':'Wait until the assistant has answered'})
                    value=assistant.delete(data.get('id'))
                elif path in {'/api/guide-log-folders','/api/guide-log-folder-remove'}:
                    with lock:
                        if state['running']:
                            return self.respond(409,{'error':'Wait for the current scan before changing guide log folders'})
                        value=catalog.add_guide_log_folder(data['path']) if path=='/api/guide-log-folders' else catalog.remove_guide_log_folder(data['path'])
                elif path=='/api/quality-exports': value=catalog.add_quality_export(data['path'])
                elif path=='/api/target-cover': value=catalog.set_target_cover(data['target'],data.get('frame_id'))
                elif path=='/api/todos': value=catalog.update_todo(data)
                elif path=='/api/session-stacking': value=catalog.decide_stacking(data)
                elif path=='/api/todo-settings': value=catalog.configure_todos(data)
                elif path=='/api/train-default': value=catalog.set_train_default(data)
                elif path=='/api/trains': value=catalog.add_train(data)
                elif path=='/api/train-remove':
                    with lock:
                        if state['running']:
                            return self.respond(409,{'error':'Wait for the current scan before removing an optical train'})
                        value=catalog.remove_train(data)
                elif path=='/api/train-sensor': value=catalog.set_train_sensor(data)
                elif path=='/api/equipment-review': value=catalog.review_equipment(data)
                elif path=='/api/equipment-research':
                    # The local model shares one GPU with Ask AI, so research waits for a free model.
                    status=assistant.status()
                    if not status['available']:return self.respond(503,{'error':status['error']})
                    if not assistant_busy.acquire(blocking=False):
                        return self.respond(409,{'error':'The local AI model is busy answering another question. Try again in a moment.'})
                    try:value=catalog.research_equipment(data.get('item_id'),OLLAMA_URL,status['model'])
                    finally:assistant_busy.release()
                elif path=='/api/assign': value=catalog.assign(data['ids'],data.get('train_id'))
                elif path=='/api/links': value=catalog.link(int(data['child_id']),int(data['parent_id']),data['relation'])
                elif path=='/api/scan':
                    with lock:
                        if state['running']:
                            return self.respond(409,{'error':'Scan already running'})
                        state.update(running=True,result=None,progress={'phase':'discovering','discovered':0,'processed':0,'total':None,'error_count':0})
                    def update_progress(value):
                        with lock: state['progress']=value
                    def work():
                        try:
                            before=measurements.waiting() if catalog.settings()['measure_new_lights'] else None
                            result=catalog.scan(progress=update_progress)
                            if before is not None:
                                # Read by the browser when the scan is finished; the scan itself stays successful.
                                try: result['measuring']=measurements.measure_waiting(before)['added']
                                except Exception as error: print('New lights could not be queued for measuring:',error,file=sys.stderr)
                        except Exception as e:
                            result={'error':str(e)}
                            with lock:
                                state['progress'] = dict(state['progress'] or {},phase='failed')
                        with lock: state.update(running=False,result=result)
                    threading.Thread(target=work,daemon=True).start()
                    value={'running':True}
                else: return self.respond(404,{'error':'Not found'})
                self.respond(200,{'result':value})
            except (ValueError,KeyError,TypeError,OSError) as e:
                self.respond(400,{'error':str(e)})
    Handler.follow_disks = staticmethod(follow_disks)
    return Handler

def objects_command(catalog, args):
    objects=Objects(catalog,Measurements(catalog))
    if args.find_objects:
        job=objects.start()
        try:
            while job['running']:
                time.sleep(1)
                job=objects.job
                print(f"\r{job['done']} of {job['total']} images",end='',file=sys.stderr,flush=True)
        except KeyboardInterrupt:
            objects.cancel()
            while objects.running(): time.sleep(.2)
        print(file=sys.stderr)
        print(json.dumps(objects.status(),indent=2))
    if args.object:
        print(json.dumps(objects.images(args.object),indent=2))

def watch_disks(follow, wait=3):
    """Looks for the archive at the start and whenever a disk has been mounted or removed."""
    seen=None
    while True:
        now=disks.table()
        try:
            if now!=seen and follow():seen=now
        except Exception as error:  # such as a locked catalog; tried again
            print('Archive disks could not be checked:',error,file=sys.stderr,flush=True)
        time.sleep(wait)

def main():
    parser=argparse.ArgumentParser(description='AstroVault local astrophotography web catalog')
    parser.add_argument('--host','--bind',default=os.environ.get('ASTROVAULT_HOST'),
                        help='Listen address (default: ASTROVAULT_HOST or 0.0.0.0, all IPv4 interfaces, and 127.0.0.1 with --open; use 127.0.0.1 for this computer only)')
    parser.add_argument('--allowed-host',action='append',default=[],metavar='HOSTNAME',
                        help='Additional HTTP hostname, without scheme or port; repeat for aliases')
    parser.add_argument('--port',type=int,default=8787)
    parser.add_argument('--db',default=str(desktop.data_folder()/'catalog.sqlite3'))
    parser.add_argument('--open',action='store_true',help='Show AstroVault in the browser, and start it before if it does not run yet; used by the menu entry')
    parser.add_argument('--quit',action='store_true',help='End this AstroVault if it was started with --open, and exit')
    parser.add_argument('--version',action='version',version=f'AstroVault {__version__}')
    parser.add_argument('--scan',action='store_true',help='Scan registered roots and exit')
    parser.add_argument('--find-objects',action='store_true',help='Search all stacked lights that were not searched yet for catalog objects, and exit')
    parser.add_argument('--object',metavar='NAME',help='Print the images that contain a catalog object, for example "NGC 5473", and exit')
    args=parser.parse_args()
    if args.quit:
        raise SystemExit(0 if desktop.end(args.port) else 'AstroVault runs in a terminal. End it there with Ctrl+C.')
    args.host=args.host or ('127.0.0.1' if args.open else '0.0.0.0')
    if args.open:
        database=Path(args.db).expanduser().resolve()
        args.port=desktop.place(args.port,__version__,database)
        if args.port is None:
            return
        if sys.stdout is None or not sys.stdout.isatty():
            desktop.log_to(database.parent)
    catalog=Catalog(args.db)
    if args.find_objects or args.object:
        return objects_command(catalog,args)
    if args.scan:
        print(json.dumps(catalog.scan(),indent=2))
        return
    server_type = ThreadingHTTPServer
    if ':' in args.host:
        class IPv6HTTPServer(ThreadingHTTPServer):
            address_family = socket.AF_INET6
        server_type = IPv6HTTPServer
    allowed = args.allowed_host + ([args.host] if args.host not in {'0.0.0.0','::'} else [])
    handler=make_handler(catalog,allowed)
    server=server_type((args.host,args.port),handler)
    threading.Thread(target=watch_disks,args=(handler.follow_disks,),daemon=True).start()
    display_host = '['+args.host+']' if ':' in args.host else args.host
    print(f'AstroVault listening on {display_host}:{server.server_port}',flush=True)
    if args.host in {'0.0.0.0','::'}:
        print(f'Open http://localhost:{server.server_port} locally or use this machine’s LAN address. Trusted networks only; no authentication.',flush=True)
    else:
        print(f'AstroVault: http://{display_host}:{server.server_port}',flush=True)
    if args.open:
        handler.quit=staticmethod(server.shutdown)
        desktop.show(server.server_port)  # the socket listens already, so the page waits until it is served
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()

if __name__=='__main__': main()
