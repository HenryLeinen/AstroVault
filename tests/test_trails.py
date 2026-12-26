import math
import unittest

try:
    import numpy as np
    from test_measure import HEIGHT, WIDTH, sky, stars
    READY = True
except ImportError:
    READY = False

from astrovault import measure, trails


def streak(image, line, height, width=1.2, gaps=0):
    """Adds a trail with a Gaussian cross-section; gaps is the length of its dashes."""
    x1, y1, x2, y2 = line
    yy, xx = np.mgrid[:image.shape[0], :image.shape[1]]
    length = math.hypot(x2-x1, y2-y1)
    along = ((xx-x1)*(x2-x1)+(yy-y1)*(y2-y1))/length
    across = ((xx-x1)*(y2-y1)-(yy-y1)*(x2-x1))/length
    on = (along >= 0) & (along <= length)
    if gaps:
        on &= (along//gaps) % 4 != 0
    return image+height*np.exp(-.5*(across/width)**2)*on


@unittest.skipUnless(READY, 'Image dependencies not installed')
class TrailTests(unittest.TestCase):
    def image(self, seed=1, **options):
        return sky(*stars(), seed=seed, gradient=200, **options)

    def assertLine(self, found, line, reach=6):
        ends = np.array(found['line']).reshape(2, 2)
        wanted = np.array(line, float).reshape(2, 2)
        off = min(np.abs(ends-w).max() for w in (wanted, wanted[::-1]))
        self.assertLess(off, reach, (found['line'], line))

    def test_lights_without_trails(self):
        for seed in range(3):
            self.assertEqual(trails.detect(self.image(seed)), [])
        self.assertEqual(trails.level([]), 0)
        # A galaxy with a sharp edge is no trail.
        yy, xx = np.mgrid[:HEIGHT, :WIDTH]
        galaxy = 3000*np.exp(-np.hypot((xx-350)/18, (yy-250)/90))
        self.assertEqual(trails.detect(self.image()+galaxy), [])

    def test_trails_in_every_direction(self):
        for line in ((0, 100, 699, 420), (0, 400, 699, 60), (200, 0, 330, 499), (420, 0, 260, 499)):
            # As bright as the noise: hard to see in single pixels.
            found = trails.detect(streak(self.image(), line, 15))
            self.assertEqual(len(found), 1, line)
            self.assertLine(found[0], line, 45)

    def test_ends_dashes_and_several_trails(self):
        short, dashed = (60, 80, 420, 330), (650, 20, 90, 480)
        found = trails.detect(streak(streak(self.image(), short, 60), dashed, 30, gaps=12))
        self.assertEqual(len(found), 2)
        self.assertLine(found[0], short, 30)
        self.assertGreater(trails.level(found), trails.level(found[1:]))
        self.assertLessEqual(trails.level([{'strength': 5000}]), 10)

    def test_bayer_images(self):
        line = (0, 100, 699, 420)
        image = streak(self.image(), line, 40)
        image[0::2, 0::2] *= .6
        image[1::2, 1::2] *= .5
        self.assertLine(trails.detect(image.astype(np.float32), 'RGGB')[0], line, 45)

    def test_what_is_left_in_a_stack(self):
        line, faint = (0, 100, 699, 420), (420, 0, 260, 499)
        lights = [self.image(seed) for seed in range(6)]
        with_trail, with_faint = streak(lights[0], line, 90), streak(lights[1], faint, 20)

        def member(i, image):
            return {'id': i, 'stars': measure.measure(image.astype(np.float32))[1], 'trails': trails.detect(image), 'height': HEIGHT}
        members = [member(1, with_trail), member(2, with_faint), member(3, lights[2])]
        self.assertEqual([len(m['trails']) for m in members], [1, 1, 0])

        def check(images, found):
            stack = (sum(images)/len(images)).astype(np.float32)
            return trails.left_over(stack, measure.measure_stack(stack)['shapes'], found)
        left = check([with_trail, with_faint, *lights[2:]], members)
        self.assertEqual([t['light'] for t in left], [1, 2])
        self.assertGreater(left[0]['signal'], 15)
        # The lights themselves without their trails: nothing is there.
        self.assertEqual(check(lights, members), [])
        # A line that no light explains, and a stack that is upside down.
        self.assertEqual([t['light'] for t in check([with_trail, *lights[1:]], [])], [None])
        turned = [image[::-1] for image in (with_trail, with_faint, *lights[2:])]
        self.assertEqual([t['light'] for t in check(turned, members)], [1, 2])


if __name__ == '__main__':
    unittest.main()
