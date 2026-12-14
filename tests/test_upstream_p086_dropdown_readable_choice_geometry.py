"""Synthetic tests for upstream dropdown geometry after OCR cleanup."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np


ROOT = Path(__file__).resolve().parents[1]


def _upstream_scripts():
    override = os.environ.get("CERTPASSLY_UPSTREAM")
    candidates = ([Path(override)] if override else []) + [
        ROOT / "vendor" / "certpassly-exam-pipeline",
    ]
    for candidate in candidates:
        scripts = (candidate / "scripts").resolve()
        if all((scripts / name).is_file()
               for name in ("answer_area.py", "analyze_visual.py")):
            return scripts
    return None


UPSTREAM_SCRIPTS = _upstream_scripts()
if UPSTREAM_SCRIPTS is not None:
    # Standalone: never rely on another test having configured sys.path.
    sys.path.insert(0, str(UPSTREAM_SCRIPTS))
    import answer_area as aa
    import analyze_visual as av
    for module in (aa, av):
        if Path(module.__file__).resolve().parent != UPSTREAM_SCRIPTS:
            raise ImportError("visual test must exercise the pinned upstream")

def line(t,y,x=.1):
    return dict(x=x,x1=x+.25,y=y,y1=y+.05,text=t,minconf=99,
                words=[dict(x=round(100*x),y=round(100*y),w=2,h=5,t=t,conf=99)])

@unittest.skipUnless(UPSTREAM_SCRIPTS, 'patched upstream checkout unavailable')
class DropdownPreGeometry(unittest.TestCase):
    def read(self, rows, boxes=((.1,.1,.5,.75),)):
        with patch.object(aa,'_gray',return_value=np.zeros((100,100),dtype='uint8')), \
             patch.object(aa,'list_boxes',return_value=list(boxes)):
            return aa.dropdown_layout(rows,'synthetic.png')

    def test_border_only_is_a_hold_not_an_exception(self):
        out, why = self.read([line('|',.2),line(']',.35)])
        self.assertIsNone(out)
        self.assertEqual(why,'drop-down list blank1 has fewer than two readable choices')

    def test_one_readable_choice_keeps_old_hold(self):
        out, why = self.read([line('Option Alpha',.2),line(']',.35)])
        self.assertIsNone(out)
        self.assertEqual(why,'drop-down list blank1 has fewer than two readable choices')

    def test_mixed_valid_and_empty_lists_hold_entire_layout(self):
        out, why=self.read([line('Alpha',.2),line('Beta',.35),line('|',.6),line('[',.75)],
                           ((.1,.1,.5,.35),(.1,.5,.5,.35)))
        self.assertIsNone(out)
        self.assertEqual(why,'drop-down list blank2 has fewer than two readable choices')

    def test_valid_layout_matches_exact_prior_geometry(self):
        out, why=self.read([line('Option Alpha',.2),line('Option Beta',.35)])
        self.assertIsNone(why)
        self.assertEqual(out['kind'],'dropdown_lists')
        self.assertEqual(out['blanks'],[{
            'id':'blank1','box':[.1,.1,.5,.75],'combo':[.1,-.01,.5,.11],
            'choices':['Option Alpha','Option Beta'],
            'choice_boxes':[[.1,.2,.35,.25],[.1,.35,.35,.39999999999999997]],
            'minconf':99,
        }])

    def test_visual_reader_reports_unreadable_layout_without_a_key(self):
        with patch.object(aa,'_gray',return_value=np.zeros((100,100),dtype='uint8')), \
             patch.object(aa,'list_boxes',return_value=[(.1,.1,.5,.75)]), \
             patch.object(aa,'matrix_layout',return_value=(None,'synthetic not matrix')):
            layouts,reasons=av._candidate_layouts({'kind':'dropdown'},
                    [line('|',.2),line(']',.35)],'synthetic.png',100,100,'dropdown',aa.DEFAULTS)
        self.assertEqual(layouts,[])
        self.assertIn('dropdown: drop-down list blank1 has fewer than two readable choices',reasons)

if __name__=='__main__':
    unittest.main()
