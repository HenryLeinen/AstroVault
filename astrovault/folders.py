"""Read-only server folder picker; never uploads or changes filesystem contents."""
import os
from pathlib import Path


def browse(path=None, query='', page=0):
    if type(page) is not int or page < 0:
        raise ValueError('Invalid folder page')
    current = Path(path).expanduser().resolve() if path else Path.home().resolve()
    if not current.is_dir():
        raise ValueError('Choose an existing server folder')
    folders = []
    with os.scandir(current) as entries:
        for entry in entries:
            try:
                if entry.is_dir() and query.casefold() in entry.name.casefold():
                    folders.append({'name':entry.name,'path':str(Path(entry.path))})
            except OSError:
                continue
    folders.sort(key=lambda f:(f['name'].casefold(),f['name']))
    pages = max(1,(len(folders)+99)//100)
    page = min(page,pages-1)
    shortcuts = []
    for label, folder in [('Home',Path.home()),('Filesystem',Path('/')),('Mounted drives',Path('/mnt')),('Media',Path('/media')),('User media',Path('/run/media'))]:
        if folder.is_dir():
            shortcuts.append({'name':label,'path':str(folder.resolve())})
    return {'path':str(current),'parent':str(current.parent) if current.parent!=current else None,
            'folders':folders[page*100:(page+1)*100], 'page':page,'pages':pages,'total':len(folders),'shortcuts':shortcuts}
