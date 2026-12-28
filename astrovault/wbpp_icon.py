"""A selection of frames as a process icon file (.xpsm) for PixInsight's WeightedBatchPreprocessing script (WBPP).

WBPP keeps its file list in its process icons and reads the header of every listed file again when an icon is opened.
So the paths and image types are enough; all settings that the icon does not name stay as they were last used.
"""
import base64
import json
import re
from xml.sax.saxutils import escape

SCRIPT = '$PXI_SRCDIR/scripts/BatchPreprocessing/WBPP.js'
VERSION = '3.1.0'         # of the stored data, not of the installed script: image types count from 1 since WBPP 3.0.1
TYPES = {'BIAS': 1, 'DARK': 2, 'DARKFLAT': 2, 'FLAT': 3, 'LIGHT': 4}
BEFORE_CALIBRATION = 1    # BPP.GroupingMode.PRE: the groups that hold the files the user added


def icon(name, files, note=''):
    """The content of the file. files are (kind, path); WBPP sorts them into groups itself."""
    groups = {}
    for kind, path in files:
        groups.setdefault(TYPES[kind], []).append(path)
    stored = [{'mode': BEFORE_CALIBRATION, 'imageType': t, 'fileItems': [{'filePath': p, 'imageType': t} for p in dict.fromkeys(paths)]} for t, paths in sorted(groups.items())]
    data = base64.b64encode(json.dumps(stored, ensure_ascii=False).encode('utf-8')).decode('ascii')
    label = re.sub(r'\W+', '_', name, flags=re.ASCII).strip('_') or 'Selection'
    if label[0].isdigit():
        label = '_'+label
    rows = ''.join(f'<tr><td id="id">{k}</td><td id="value">{v}</td></tr>' for k, v in (('VERSION', VERSION), ('groups', data)))
    # XML 1.0 has no way to write most control characters.
    note = escape(re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', ' ', note))
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<xpsm version="1.0" xmlns="http://www.pixinsight.com/xpsm" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:schemaLocation="http://www.pixinsight.com/xpsm http://pixinsight.com/xpsm/xpsm-1.0.xsd">
   <instance class="Script" version="256" id="{label}_instance">
      <parameter id="filePath">{SCRIPT}</parameter>
      <parameter id="md5sum"></parameter>
      <table id="parameters" rows="2">{rows}</table>
      <parameter id="information"></parameter>
      <description>{note}</description>
   </instance>
   <icon id="{label}" instance="{label}_instance" xpos="960" ypos="60"/>
</xpsm>
'''
