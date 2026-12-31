"""Tests for tools/trails.py. Each case is a mistake we made once: add one for every new kind.
Run: python3 -I tools/test_trails.py"""
import os, sys, unittest
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import news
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


class Missing(unittest.TestCase):
    """Openings that were in the saved news but not on the map: n61 to Natick, n107 to Morrissey Blvd."""
    MORE = [[42.55 + k * .001, -71.30] for k in range(11)]

    def find(self, tags, line=None, skip=()):
        return [m[2] for m in t.missing([entry()], {'n1': geo()}, {7: (tags, line or self.MORE)}, skip)]

    def test_unnamed_piece_past_the_end(self): self.assertEqual(self.find({'highway': 'cycleway'}), [7])
    def test_named_piece_elsewhere(self): self.assertEqual(self.find({'highway': 'path', 'name': 'A'}, [[43, -71], [43.01, -71]]), [7])
    def test_covered_piece(self): self.assertEqual(self.find({'highway': 'cycleway', 'name': 'A'}, LINE[:20]), [])
    def test_left_out_on_purpose(self): self.assertEqual(self.find({'highway': 'cycleway'}, skip={'7': 'x'}), [])


class Watchlist(unittest.TestCase):
    ROWS = [('2027-01-15', 'n1', 'a'), ('2027-06-15', 'n2', 'b'), ('on hold', 'n3', 'c'), ('soon', 'n4', 'd')]

    def test_due_and_undated(self):
        due, bad = t.due_rows(self.ROWS, '2027-02-01')
        self.assertEqual(([r[1] for r in due], [r[1] for r in bad]), (['n1'], ['n4']))

    def test_every_real_row_has_a_date(self):
        with open(os.path.join(t.ROOT, 'docs', 'watchlist.md'), encoding='utf-8') as f:
            rows, _ = t.watch_rows(f.read())
        self.assertGreater(len(rows), 20)
        self.assertEqual(t.due_rows(rows, '2000-01-01'), ([], []))


class Notes(unittest.TestCase):
    """One trail's notes, without reading whole files. Missing a row here would hide an earlier decision."""
    TEXT = """| `n1` North | Kept. | 2026 |
| Parking pins | Moved `n1` and `n12`. | 2026 |
| 2027-06-15 | `n3` / `n1` | Open? |
| 2027-06-15 | Ware River | Sand |
Rows `n10`–`n20` were split."""

    def test_rows_about_the_trail(self):
        full, passing = t.notes_for(self.TEXT, 'n1')
        self.assertEqual((len(full), passing), (2, ['Parking pins']))
    def test_id_is_whole(self): self.assertEqual(t.notes_for('| `n12` X | y |', 'n1'), ([], []))
    def test_id_inside_a_range(self): self.assertEqual(t.notes_for(self.TEXT, 'n15')[0], ['Rows `n10`–`n20` were split.'])
    def test_place_name(self): self.assertEqual(len(t.notes_for(self.TEXT, 'ware river')[0]), 1)


class Surface(unittest.TestCase):
    """n27 was labelled Gravel for months although it is paved end to end."""
    LINE = [[42.0, -71.0], [42.02, -71.0]]

    def doubts(self, label, mapped):
        return [d[0] for d in t.surface_doubts([{'id': 'n1', 'surface': label}], {'n1': {'segments': [self.LINE]}}, {7: ({'surface': mapped}, self.LINE)})]

    def test_paved_trail_called_gravel(self): self.assertEqual(self.doubts('Gravel', 'asphalt'), ['n1'])
    def test_stone_dust_trail_called_paved(self): self.assertEqual(self.doubts('Paved', 'fine_gravel'), ['n1'])
    def test_right_labels_pass(self): self.assertEqual(self.doubts('Paved', 'asphalt') + self.doubts('Stone dust', 'fine_gravel') + self.doubts('Paved/Gravel', 'gravel'), [])


class News(unittest.TestCase):
    """Status pages change quietly: the Middleton FAQ, not a post, said n63's north end was unbuilt."""
    def test_page_text_skips_scripts(self): self.assertEqual(news.text('<script>x=1</script><p>Phase&nbsp;4: <b>TBD</b></p><p>Open</p>'), ['Phase 4: TBD', 'Open'])
    def test_changed_line(self): self.assertEqual(news.changes(['Phase 4: TBD', 'Rules'], ['Rules', 'Phase 4: open']), ['- Phase 4: TBD', '+ Phase 4: open'])
    def test_moved_line_is_not_news(self): self.assertEqual(news.changes(['One', 'Two'], ['Two', 'One']), [])
    def test_new_issue_link(self): self.assertEqual(news.links('<a href="/a.pdf">Nov</a><a href="/x">Home</a>', r'\.pdf'), ['Nov  /a.pdf'])
    def test_topic(self):
        self.assertTrue(news.TOPIC.search('a new shared-use path'))
        self.assertFalse(news.TOPIC.search('school committee vote'))


class App(unittest.TestCase):
    def test_reads_the_real_app(self):
        entries, version = t.load_entries()
        self.assertGreater(len(entries), 100)
        self.assertGreaterEqual(version, 6)


if __name__ == '__main__':
    unittest.main()
