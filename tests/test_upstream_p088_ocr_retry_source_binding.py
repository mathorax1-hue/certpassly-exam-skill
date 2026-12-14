"""Bounded tests for retry evidence. All OCR callbacks are offline fixtures."""
from collections import Counter
from pathlib import Path
import os, sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
runtime = Path(os.environ.get("CERTPASSLY_UPSTREAM") or ROOT / "vendor" / "certpassly-exam-pipeline").resolve()
scripts = runtime / "scripts"
if not (scripts / "ocr_retry.py").is_file():
    pytest.skip("no patched upstream OCR runtime", allow_module_level=True)

def _upstream_module(filename):
    import importlib.util
    name = "p088_test_" + filename
    spec = importlib.util.spec_from_file_location(name, scripts / (filename + ".py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(scripts))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(scripts))
    return module

R = _upstream_module("ocr_retry")
B = _upstream_module("build_technical_export")
F = _upstream_module("fidelity")

CFG={'fidelity':{'min_word_confidence':90,'min_overall_confidence':95,'require_pass_agreement':True,
                'passes':[{'id':'raw','psm':3},{'id':'otsu','psm':6}]}}
GATE={'ocr':CFG['fidelity']}
ITEM={'question_key':'q001','question_images':['one.png','two.png'],'pages':[1]}

def mk(name, a, b=None, conf=99):
    if b is None:b=a
    parts={key:{'text':' '.join(words),'word_count':len(words),'words':[{'text':w,'conf':conf} for w in words]}
           for key,words in [('raw',a),('otsu',b)]}
    return {'file':name,'passes':parts,'text':' '.join(a),'agree':Counter(a)==Counter(b),
            'word_count':len(a),'words':parts['raw']['words'],
            'mean_confidence':conf if a else None,'min_confidence':conf if a else None,'notes':[]}
OLD={'images':[mk('one.png',['Synthetic','one']),mk('two.png',['Synthetic','two'],['two'],21)],'agree':False,'confidence':60,'min_confidence':21}

@pytest.fixture
def env(tmp_path,monkeypatch):
    pdf=tmp_path/'source.pdf';pdf.write_bytes(b'synthetic')
    media=tmp_path/'media'/'src'; media.mkdir(parents=True)
    for n in ITEM['question_images']: (media/n).write_bytes(n.encode())
    def write_copy(src,dst,*_a,**_kw):
        p=Path(dst);p.write_bytes(Path(src).read_bytes());return str(p)
    boxes={x:{'page':1} for x in ITEM['question_images']}
    monkeypatch.setattr(R,'crop_raster_region', lambda src,box,dst,**kw:write_copy(src,dst))
    monkeypatch.setattr(R,'raster_page_cached', lambda *_:str(pdf))
    monkeypatch.setattr(R,'parse_pdftohtml_images',lambda _:boxes)
    monkeypatch.setattr(R,'enhance_image',write_copy)
    return pdf,media,boxes

def perform(stage, tmp_path,pdf,item=ITEM,older=OLD):
    if stage=='image':return R.retry_item(item,older,str(tmp_path),str(pdf),CFG)
    return R.retry_page_region(item,older,str(tmp_path),str(pdf),CFG,'synthetic.xml')

@pytest.mark.parametrize('stage',['image','region'])
@pytest.mark.parametrize('gap', ['missing_source','missing_previous','empty_image','empty_second_pass','word_moved','source_mutated',
                                   'source_mutated_while_preparing','earlier_source_mutated_late','derivative_mutated'])
def test_no_incomplete_recovery(env,tmp_path,monkeypatch,stage,gap):
    pdf,media,boxes=env; i=ITEM
    if gap=='missing_source':
        if stage=='image':(media/'two.png').unlink()
        else:boxes.pop('two.png')
    if gap=='missing_previous':i={**ITEM,'question_images':['one.png']}
    original_enhance=R.enhance_image
    def enhance(src,dst,cfg):
        result=original_enhance(src,dst,cfg)
        if gap=='source_mutated_while_preparing' and dst.endswith('one.png'):
            (media/'one.png').write_bytes(b'changed while preparing')
        return result
    monkeypatch.setattr(R,'enhance_image',enhance)
    def reader(_dir,name,_cfg,_role):
        one=name.endswith('one.png')
        if gap=='word_moved':return mk(name,['one'] if one else ['Synthetic','Synthetic','two']),[]
        if gap=='source_mutated' and one:(media/'one.png').write_bytes(b'changed bytes')
        if gap=='earlier_source_mutated_late' and not one:(media/'one.png').write_bytes(b'changed later')
        if gap=='derivative_mutated':(Path(_dir)/name).write_bytes(b'changed derivative')
        if not one and gap=='empty_image':return mk(name,[]),[]
        if not one and gap=='empty_second_pass':return mk(name,['Synthetic','two'],[]),[]
        return mk(name,['Synthetic','one' if one else 'two']),[]
    monkeypatch.setattr(R.O,'ocr_image',reader)
    now,log=perform(stage,tmp_path,pdf,i)
    assert now is OLD
    assert not F.check_image_ocr(now,GATE)['ok']
    assert log['outcome']=='still_held'
    assert any(x in log['notes'] for x in (
        'retry_source_coverage_incomplete','retry_image_read_incomplete',
        'retry_confident_source_words_lost','retry_source_bytes_unverified'))

@pytest.mark.parametrize('stage',['image','region'])
def test_complete_read_stays_bound_to_original_source(env,tmp_path,monkeypatch,stage):
    pdf,media,_=env
    monkeypatch.setattr(R.O,'ocr_image',lambda _dir,n,_cfg,_role:(mk(n,['Synthetic','one' if n.endswith('one.png') else 'two']),[]))
    r,log=perform(stage,tmp_path,pdf)
    assert r is not OLD and r['retry_applied'] and len(r['images'])==2
    assert F.check_image_ocr(r,GATE)['ok']
    assert B.alt_for(ITEM,r,'one.png')=='Synthetic one'
    assert B.alt_for(ITEM,r,'two.png')=='Synthetic two'
    assert not B.alt_for(ITEM,r,'missing.png')
    for row in r['images']:
        assert row['source_file']==row['file'] and row['retry_file']!=row['file']
        assert row['source_sha256']==R.file_sha256(media/row['file'])
        assert row['retry_sha256']==R.file_sha256(tmp_path/'media'/('retry' if stage=='image' else 'page-region')/row['retry_file'])
    assert log['outcome']=='still_held' # The caller's ordinary full gate still decides.

def test_partial_no_attachment_page_render_retains_old_read(env,tmp_path,monkeypatch):
    pdf,media,_=env
    def page(pdf,out,p,dpi,prefix):
        if p==2:return None
        dst=Path(out)/f'{prefix}-p{p}.png';dst.write_bytes(b'synthetic page');return dst.name
    monkeypatch.setattr(R.O,'raster_page',page)
    monkeypatch.setattr(R.O,'ocr_image',lambda _dir,n,_cfg,_role:(mk(n,['Synthetic','page']),[]))
    original={'images':[],'agree':False}
    r,log=R.retry_item({'question_key':'q123','pages':[1,2]},original,str(tmp_path),str(pdf),CFG)
    assert r is original and log['outcome']=='still_held'
    assert 'retry_source_coverage_incomplete' in log['notes']
