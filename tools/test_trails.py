"""Tests for tools/trails.py. Each case is a mistake we made once: add one for every new kind.
Run: python3 -I tools/test_trails.py"""
import os, sys, unittest
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trails as t

# 0.01 deg of latitude is 0.69 mi
LINE = [[42.50 + k * .001, -71.30] for k in range(51)]          # 3.45 mi, due north


def entry(i='n1', **kw):
    e = dict(id=i, name='A', state='MA', miles=3.5, distMi=5, surface='Paved', lat=42.525, lng=-71.30, url='u', desc='d',
             parking=[dict(name='Lot', lat=42.50, lng=-71.3005)])
    e.update(kw)
    return e


def kinds(entries, geometry):
    return sorted({(i, k) for i, k, _ in t.check(entries, geometry, 6)})


def geo(segs=None, **kw):
    return dict(version=6, segments=segs or [LINE], **kw)


class Check(unittest.TestCase):
    def one(self, g=None, **kw):
        return [k for _, k in kinds([entry(**kw)], {'n1': g or geo()})]

    def test_good_trail_passes(self): self.assertEqual(self.one(), [])
    def test_planned_length_listed(self): self.assertEqual(self.one(miles=35), ['length'])
    def test_double_drawn_counts_once(self): self.assertEqual(self.one(geo([LINE, LINE[::-1]])), [])
    def test_road_is_not_trail_length(self): self.assertEqual(self.one(geo([LINE[:26]], roadSegments=[LINE[25:]])), ['length'])
    def test_shortcut_with_sharp_turn(self):
        bent = LINE[:26] + [[42.525, -71.29]] + [[42.525 + k * .001, -71.29] for k in range(1, 26)]
        self.assertEqual(self.one(geo([bent]), miles=4), ['jump'])
    def test_long_shortcut(self): self.assertIn('jump', self.one(geo([LINE[:11] + LINE[30:]])))
    def test_straight_railbed_is_fine(self): self.assertEqual(self.one(geo([LINE[:11] + LINE[19:]])), [])
    def test_parking_on_wrong_part_of_road(self): self.assertEqual(self.one(parking=[dict(name='L', lat=42.52, lng=-71.28)]), ['parking'])
    def test_point_and_distance_off(self): self.assertEqual(self.one(lat=42.70), ['distance', 'point'])
    def test_old_version_shows_as_dot(self): self.assertEqual(self.one(dict(version=5, segments=[LINE])), ['old-version'])
    def test_no_line(self): self.assertEqual(kinds([entry()], {}), [('n1', 'no-line')])
    def test_reused_id(self): self.assertIn(('n1', 'duplicate-id'), kinds([entry(), entry()], {'n1': geo()}))
    def test_line_without_entry(self): self.assertIn(('n9', 'orphan-line'), kinds([entry()], {'n1': geo(), 'n9': geo()}))
    def test_neighbours_draw_same_path(self):
        self.assertIn(('n1', 'overlap'), kinds([entry(), entry('n2')], {'n1': geo(), 'n2': geo()}))
    def test_neighbours_may_cross(self):
        across = [[42.525, -71.33 + k * .001] for k in range(61)]
        self.assertEqual(kinds([entry(), entry('n2', miles=3.1, parking=[dict(name='L', lat=42.525, lng=-71.33)])], {'n1': geo(), 'n2': geo([across])}), [])
    def test_far_trails_come_last(self):
        far = [[44.5 + k * .001, -71.30] for k in range(51)]
        e = entry('n2', distMi=142, lat=44.525, parking=[dict(name='L', lat=44.5, lng=-71.3)])
        self.assertEqual(kinds([e, entry()], {'n1': geo(), 'n2': geo([far])}), [('n1', 'order')])


class App(unittest.TestCase):
    def test_reads_the_real_app(self):
        entries, version = t.load_entries()
        self.assertGreater(len(entries), 100)
        self.assertGreaterEqual(version, 6)


if __name__ == '__main__':
    unittest.main()
