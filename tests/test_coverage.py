import unittest
from astrovault.coverage import summarize,identifiers,reference

def target(name,count=1,processed=0,cover=None):
    return {'name':name,'count':count,'processed_count':processed,'exposure':300*count,'cover_id':cover,'cover_is_preferred':bool(cover)}
class CoverageTests(unittest.TestCase):
    def snapshot(self,*targets):return {'targets':list(targets)}
    def test_all_catalog_ranges_number_order_and_zero_state(self):
        for name,total in [('messier',110),('ngc',7840),('caldwell',109),('ic',5386)]:
            result=summarize(self.snapshot(),name);self.assertEqual(result['total'],total);self.assertEqual(result['covered'],0);self.assertEqual(result['percent'],0)
            self.assertEqual([r['number'] for r in result['objects']],list(range(1,49)))
            end=summarize(self.snapshot(),name,page=99999);self.assertEqual(end['objects'][-1]['number'],total)
    def test_messier_ngc_caldwell_ic_cross_identifications(self):
        s=self.snapshot(target('NGC0224',cover=5),target('M 31 result',processed=1),target('IC 342'))
        m=summarize(s,'messier');self.assertEqual(m['covered'],1);self.assertAlmostEqual(m['percent'],100/110)
        row=next(r for r in m['objects'] if r['number']==31);self.assertEqual(row['cover_id'],5);self.assertEqual(len(row['targets']),2)
        self.assertEqual(summarize(s,'ngc',query='NGC 224')['objects'][0]['imaged'],True)
        self.assertEqual(summarize(s,'caldwell',query='C 5')['objects'][0]['imaged'],True)
        self.assertEqual(summarize(s,'ic',query='IC 342')['objects'][0]['imaged'],True)
    def test_case_boundaries_and_number_padding(self):
        s=self.snapshot(target('m101'),target('NGC7000A'),target('M3100'),target('fooM31'))
        self.assertEqual(summarize(s,'messier')['covered'],1)
        self.assertEqual(summarize(s,'ngc',query='NGC 7000')['objects'][0]['imaged'],False)
        self.assertEqual(identifiers('m 001 / NGC0224'),{'M1','NGC224'})
    def test_real_frames_or_processed_assets_required(self):
        s=self.snapshot(target('M31',0,0),target('M42',0,1,cover=7))
        r=summarize(s);self.assertEqual(r['covered'],1);self.assertEqual(next(o for o in r['objects'] if o['number']==42)['cover_id'],7)
    def test_filters_keep_global_denominator_and_numerator(self):
        s=self.snapshot(target('M 31'),target('M42'))
        r=summarize(s,'messier',query='M 31',status='imaged');self.assertEqual(r['covered'],2);self.assertEqual(r['total'],110);self.assertEqual(r['matching'],1)
        missing=summarize(s,'messier',status='missing');self.assertEqual(missing['matching'],108);self.assertEqual(missing['covered'],2)
    def test_disputed_m102_not_silently_substituted_and_compounds_not_transitively_merged(self):
        s=self.snapshot(target('NGC5866'),target('NGC 869'))
        self.assertFalse(summarize(s,'messier',query='M 102')['objects'][0]['imaged'])
        self.assertTrue(summarize(s,'caldwell',query='C 14')['objects'][0]['imaged'])
        self.assertFalse(summarize(s,'ngc',query='NGC 884')['objects'][0]['imaged'])
    def test_reference_completeness(self):
        self.assertEqual(set(reference()['messier']),{str(n) for n in range(1,111)})
        self.assertEqual(set(reference()['caldwell']),{str(n) for n in range(1,110)})
    def test_validation(self):
        with self.assertRaises(ValueError):summarize(self.snapshot(),'other')
        with self.assertRaises(ValueError):summarize(self.snapshot(),status='other')
        with self.assertRaises(ValueError):summarize(self.snapshot(),page=-1)
