import unittest
from pathlib import Path
from astrovault.archive import listing,scoped,session_ref

def native(path):
    return str(Path(path))

class ArchiveTests(unittest.TestCase):
    def fixture(self):
        frames=[{'id':i,'path':native(p),'image_index':index,'image_name':str(i),'target':target} for i,p,index,target in [
            (1,'/archive/M31/night1/light.fits',0,'M31'),(2,'/archive/M31/night2/light.fits',0,'M31'),
            (3,'/archive/masters/master.xisf',0,'Unassigned'),(4,'/archive/results/M31.xisf',0,'M31'),
            (5,'/archive/M42/light.fits',0,'M42'),(6,'/archive/results/M31.xisf',1,'M31'),(7,'/archive/results/M42.png',0,'M42')]]
        return {'roots':[native('/archive')],'frames':frames,'targets':[{'name':'M31'},{'name':'M42'}],
            'sessions':[{'target':'M31','night':'2026-10-01','train':'A','frame_ids':[1]}, {'target':'M31','night':'2026-10-02','train':'A','frame_ids':[2]}],
            'links':[{'child_id':1,'parent_id':3,'relation':'calibration'},{'child_id':5,'parent_id':3,'relation':'calibration'},
                {'child_id':4,'parent_id':1,'relation':'derived_from'},{'child_id':7,'parent_id':5,'relation':'derived_from'}]}
    def test_session_members_and_relationships_do_not_leak_other_sessions(self):
        snapshot=self.fixture();ref=session_ref(snapshot['sessions'][0]);label,rows=scoped(snapshot,session=ref)
        self.assertEqual({f['id'] for f in rows},{1,3,4});self.assertNotIn(5,[f['id'] for f in rows]);self.assertIn('M31',label)
        self.assertEqual([f['id'] for f in scoped(snapshot,session=ref,related=False)[1]],[1])
    def test_target_includes_all_sessions_processed_assets_and_xisf_members(self):
        result=listing(self.fixture(),target='M31');self.assertEqual(result['total'],5);self.assertEqual(result['physical_files'],4)
        self.assertEqual(listing(self.fixture(),target='M31',folder=native('/archive/results'))['matching'],2)
        self.assertEqual(listing(self.fixture(),target='M31',query='master')['matching'],1)
        self.assertIn(native('/archive/M31'),[d['path'] for d in result['directories']])
    def test_scope_and_folder_validation(self):
        for options in [{},{'target':'unknown'},{'session':'unknown'},{'target':'M31','folder':'/etc'}]:
            with self.assertRaises(ValueError):listing(self.fixture(),**options)
    def test_registered_only_pagination(self):
        snapshot=self.fixture();snapshot['frames']=[snapshot['frames'][0]|{'id':i,'path':native(f'/archive/M31/{i:04}.fits')} for i in range(1,206)]
        snapshot['links']=[];r=listing(snapshot,target='M31',page=1);self.assertEqual(r['total'],205);self.assertEqual(len(r['files']),100);self.assertEqual(r['pages'],3)
