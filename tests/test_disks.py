import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from astrovault import disks
from astrovault.catalog import Catalog
from astrovault.thumbnails import Thumbnailer
from test_catalog import fits


class DiskTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.old, self.new = self.base/'Photos1', self.base/'Photos'
        for night in ('a', 'b'):
            (self.old/'Astro'/night).mkdir(parents=True)
            for n in range(5):
                fits(self.old/'Astro'/night/f'{night}{n}.fits')
        self.cat = Catalog(self.base/'data'/'catalog.sqlite3')
        self.cat.add_roots([str(self.old/'Astro'/n) for n in 'ab'])
        self.cat.scan()

    def ids(self):
        return {Path(f['path']).name: f['id'] for f in self.cat.frames()}

    def follow(self, *places):
        moves, problems = disks.find(self.cat, list(places))
        disks.move(self.cat, moves)
        return moves, problems

    def test_paths_follow_and_everything_else_stays(self):
        before, frame = self.ids(), self.cat.frames()[0]
        previews = Thumbnailer(self.base/'data'/'thumbnails')
        place = lambda f: previews._place(Path(f['path']), f['image_index'], f['mtime'], f['size'], 384, 'auto')
        place(frame).write_bytes(b'preview')
        with self.cat.connect() as c:
            c.execute('INSERT INTO stacking_sets VALUES(?,?,?,?)', ('s', 's', '', json.dumps({'frames': [{'id': frame['id'], 'path': frame['path']}]})))
            c.execute('INSERT INTO guide_log_folders VALUES(?)', (str(self.old/'Logs'),))
        self.old.rename(self.new)
        self.assertEqual(self.follow(self.new), ([(str(self.old), str(self.new))], []))
        self.assertEqual(self.ids(), before)
        self.assertEqual(self.cat.roots(), [str(self.new/'Astro'/n) for n in 'ab'])
        self.assertTrue(all(Path(f['path']).is_file() for f in self.cat.frames()))
        self.assertEqual(self.cat.guide_log_folders(), [str(self.new/'Logs')])
        moved = next(f for f in self.cat.frames() if f['id'] == frame['id'])
        self.assertTrue(previews.has(moved))
        with self.cat.connect() as c:
            self.assertEqual(json.loads(c.execute('SELECT manifest FROM stacking_sets').fetchone()[0])['frames'][0]['path'], moved['path'])
        result = self.cat.scan()
        self.assertEqual((result['unchanged'], result['indexed'], result['offline_roots']), (10, 0, []))
        # And back again.
        self.new.rename(self.old)
        self.follow(self.old)
        self.assertEqual(self.cat.roots(), [str(self.old/'Astro'/n) for n in 'ab'])

    def test_other_files_or_an_older_copy_are_not_taken(self):
        self.old.rename(self.new)
        for n in range(5):
            os.utime(self.new/'Astro'/'b'/f'b{n}.fits', (1, 1))
        moves, problems = self.follow(self.new)
        self.assertEqual(moves, [])
        self.assertIn('only 5 of 10', problems[0])
        self.assertEqual(self.cat.roots(), [str(self.old/'Astro'/n) for n in 'ab'])

    def test_two_equal_disks_are_not_guessed(self):
        import shutil
        copy = self.base/'Photos2'
        shutil.copytree(self.old, copy)
        self.old.rename(self.new)
        moves, problems = self.follow(self.new, copy)
        self.assertEqual(moves, [])
        self.assertIn('Disconnect', problems[0])

    @unittest.skipIf(os.name != 'posix' or os.geteuid() == 0, 'every folder can be read')
    def test_disks_that_may_not_be_read_are_passed_over(self):
        locked = self.base/'efi'
        locked.mkdir()
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o700)
        self.old.rename(self.new)
        with mock.patch.object(disks, 'mounted', return_value=[locked]):
            self.assertEqual(len(self.cat.scan()['offline_roots']), 2)
        self.assertEqual(self.follow(locked, self.new)[0], [(str(self.old), str(self.new))])

    @unittest.skipIf(os.name != 'posix' or os.geteuid() == 0, 'every folder can be read')
    def test_an_unreadable_old_place_moves_only_the_archive_folders(self):
        self.old.rename(self.new)
        self.old.mkdir()
        self.old.chmod(0)
        self.addCleanup(self.old.chmod, 0o700)
        self.assertEqual(self.follow(self.new)[0], [(str(self.old/'Astro'/n), str(self.new/'Astro'/n)) for n in 'ab'])

    def test_connected_or_missing_disks_change_nothing(self):
        self.new.mkdir()
        self.assertEqual(self.follow(self.new), ([], []))
        self.old.rename(self.base/'elsewhere')
        self.assertEqual(self.follow(self.new), ([], []))

    def test_another_disk_with_the_old_name_keeps_its_folders(self):
        self.old.rename(self.new)
        (self.old/'Other').mkdir(parents=True)
        fits(self.old/'Other'/'x.fits')
        self.cat.add_root(str(self.old/'Other')); self.cat.scan()
        with mock.patch.object(disks, 'mounted', return_value=[self.new, self.old]):
            self.assertEqual(len(self.cat.scan()['moved_folders']), 2)
        self.assertEqual(set(self.cat.roots()), {str(self.new/'Astro'/'a'), str(self.new/'Astro'/'b'), str(self.old/'Other')})

    def test_entries_for_both_places_roll_back(self):
        import shutil
        shutil.copytree(self.old, self.new)
        self.cat.add_root(str(self.new/'Astro'/'a')); self.cat.scan()
        self.old.rename(self.base/'gone')
        before = [f['path'] for f in self.cat.frames()]
        with mock.patch.object(disks, 'mounted', return_value=[self.new]):
            moves, problems = self.cat.follow_disks()
        self.assertEqual(moves, [])
        self.assertIn('both places', problems[0])
        self.assertEqual([f['path'] for f in self.cat.frames()], before)

    def test_disks_of_a_mac(self):
        volumes = '/Volumes/My Photos\n/Volumes/Share'
        mounts = '/dev/disk3s1s1 on / (apfs, sealed, local)\n/dev/disk4s1 on /Volumes/My Photos (exfat, local, noowners)\n//me@nas/Share on /Volumes/Share (smbfs, nodev)\n'
        self.assertEqual(disks._mac(volumes, mounts), [Path('/Volumes/My Photos')])

    def test_whole_drives(self):
        # As when E:\\ becomes F:\\ on Windows: the separator belongs to the drive.
        with mock.patch.object(disks.os, 'sep', '\\'):
            self.assertEqual(disks._replaced({'a': ['E:\\x.fits', 'E:\\', 'EE:\\x']}, 'E:\\', 'F:\\'), {'a': ['F:\\x.fits', 'F:\\', 'EE:\\x']})
            self.assertEqual(disks._replaced('E:\\Astro\\x', 'E:\\Astro', 'F:\\'), 'F:\\x')

    def test_mount_table(self):
        text = ('271 32 8:81 / /run/media/me/My\\040Photos rw shared:219 - fuseblk /dev/sdf1 rw\n'
                '272 32 8:81 / /mnt/again rw - fuseblk /dev/sdf1 rw\n'
                '273 32 0:50 / /mnt/share rw - cifs //server/share rw\n')
        self.assertEqual(disks._linux(text), [Path('/run/media/me/My Photos')])


if __name__ == '__main__':
    unittest.main()
