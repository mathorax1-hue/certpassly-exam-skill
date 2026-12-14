"""Native p090 OCR transport regressions using synthetic images only."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
LEGACY = "legacy"
CONFIGURED = "configured"
TEST_TXT = "Synthetic OCR check"
HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
GOOD = HEADER + "5\t1\t1\t1\t1\t1\t12\t10\t24\t8\t99.000000\tFixture\n"

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

RUNTIME = Path(os.environ.get("CERTPASSLY_UPSTREAM") or ROOT / "vendor" / "certpassly-exam-pipeline").resolve()
SCRIPTS = RUNTIME / "scripts"
if not (SCRIPTS / "vision_util.py").is_file():
    pytest.skip("no pinned upstream OCR runtime", allow_module_level=True)
TARGET = load(SCRIPTS / "vision_util.py", "p090_vision_util")


def load_ocr_pass(monkeypatch):
    import sys
    monkeypatch.syspath_prepend(str(SCRIPTS))
    monkeypatch.setitem(sys.modules, "vision_util", TARGET)
    return load(SCRIPTS / "ocr_extract.py", "p090_ocr_pass")


def run(module, route, path, **opts):
    if route==LEGACY:
        return module.ocr_lines(str(path),scale=2)
    return module.ocr_lines_configured(str(path),{'lang':'eng','scale':2,'tesseract_timeout_seconds':7,'min_word_confidence':90},
                                       psm=opts.pop('psm',3),preprocess=opts.pop('preprocess','none'),**opts)

@pytest.fixture
def source(tmp_path):
    image=np.full((90,520),255,np.uint8)
    cv2.putText(image,TEST_TXT,(20,55),cv2.FONT_HERSHEY_SIMPLEX,1.3,0,2,cv2.LINE_AA)
    fn=tmp_path/'synthetic.png'
    assert cv2.imwrite(str(fn),image)
    return fn

def finished(args, body=GOOD, code=0, **kw):
    text=kw.get('text',False)
    make=lambda x:x if text else x.encode()
    return subprocess.CompletedProcess(args,code,stdout=make(body),stderr=make('do not log private engine detail'))

@pytest.mark.parametrize('route',[LEGACY,CONFIGURED])
def test_stdin_no_sibling_and_existing_timeout_policy(route,source,monkeypatch):
    monkeypatch.setattr(shutil,'which',lambda _: '/fake/tesseract')
    monkeypatch.setattr(cv2,'imwrite',lambda *a: pytest.fail('OCR tried writing a sibling image'))
    def child(args,**kw):
        assert args[:3]==['/fake/tesseract','stdin','-'] and args[-1]=='tsv'
        assert bytes(kw['input'])[:8]==b'\x89PNG\r\n\x1a\n'
        assert kw['stderr']==subprocess.DEVNULL and not kw.get('text')
        assert kw['timeout']==(60 if route==LEGACY else 7)
        assert ('-l' in args)==(route==CONFIGURED)
        return finished(args,**kw)
    monkeypatch.setattr(subprocess,'run',child)
    assert [row['text'] for row in run(TARGET,route,source)[0]]==['Fixture']
    assert list(source.parent.iterdir())==[source]

@pytest.mark.parametrize('route',[LEGACY,CONFIGURED])
@pytest.mark.parametrize('failure,code',[('encode_false','ocr_input_encode_failed'),('encode_exception','ocr_input_encode_failed'),
                                       ('nonzero','ocr_engine_failed (exit 13)'),('unstartable','ocr_engine_start_failed'),
                                       ('timeout','ocr_engine_timeout'),('malformed','ocr_engine_invalid_tsv')])
def test_fail_closed_without_leaking_child_output(route,failure,code,source,monkeypatch):
    secret='synthetic hidden stderr and path'
    monkeypatch.setattr(shutil,'which',lambda _: '/fake/tesseract')
    if failure=='encode_false':
        monkeypatch.setattr(cv2,'imencode',lambda *a:(False,None))
    if failure=='encode_exception':
        def fail(*a):raise cv2.error(secret)
        monkeypatch.setattr(cv2,'imencode',fail)
    def child(args,**kw):
        if failure in ('encode_false','encode_exception'):pytest.fail('launched without complete PNG/engine')
        if failure=='nonzero':return finished(args,code=13,**kw)
        if failure=='unstartable':raise OSError(secret)
        if failure=='timeout':raise subprocess.TimeoutExpired(args,1,output=GOOD.encode(),stderr=secret.encode())
        if failure=='malformed':return finished(args,body='nonsense',**kw)
        raise AssertionError(failure)
    monkeypatch.setattr(subprocess,'run',child)
    with pytest.raises(RuntimeError) as err:
        run(TARGET,route,source)
    assert type(err.value).__name__=='OCRRuntimeError'
    assert str(err.value)==code and secret not in str(err.value)
    assert err.value.__suppress_context__ or err.value.__context__ is None
    assert list(source.parent.iterdir())==[source]

@pytest.mark.parametrize('route',[LEGACY,CONFIGURED])
def test_successful_no_text_is_not_engine_failure(route,source,monkeypatch):
    monkeypatch.setattr(shutil,'which',lambda _: '/fake/tesseract')
    monkeypatch.setattr(subprocess,'run',lambda args,**kw: finished(args,body=HEADER,**kw))
    assert run(TARGET,route,source)[0]==[]

@pytest.mark.skipif(not shutil.which('tesseract'),reason='no local Tesseract')
@pytest.mark.parametrize('route,opts',[(LEGACY,{}),(CONFIGURED,{}),(CONFIGURED,{'psm':6,'preprocess':'threshold'})])
def test_actual_tesseract_normal_decoded_records(route,opts,source):
    result=run(TARGET,route,source,**opts)
    lines,size=result[:2]
    assert TEST_TXT in ' '.join(row['text'] for row in lines)
    assert size==(520,90)
    assert all(0<=row['x']<row['x1']<=1 and 0<=row['y']<row['y1']<=1 for row in lines)
    assert all(row['words'] and row['minconf']>0 for row in lines)
    if route==CONFIGURED:
        assert result[2]>0
    assert list(source.parent.iterdir())==[source]

@pytest.mark.parametrize('route',[LEGACY,CONFIGURED])
def test_duplicate_retries_do_not_race_over_same_source_sibling(route,source,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    monkeypatch.setattr(shutil,'which',lambda _: '/fake/tesseract')
    def pair(module):
        barrier=Barrier(2,timeout=3)
        def child(args,**kw):
            barrier.wait()
            return finished(args,**kw)
        monkeypatch.setattr(subprocess,'run',child)
        def try_read():
            try:
                return run(module,route,source)[0][0]['text']
            except FileNotFoundError:
                return 'lost_temporary_file'
        with ThreadPoolExecutor(max_workers=2) as pool:
            return sorted(pool.map(lambda _:try_read(),range(2)))
    assert pair(TARGET)==['Fixture','Fixture']
    assert list(source.parent.iterdir())==[source]

def test_real_pass_boundary_propagates_failure(source,monkeypatch):
    outer=load_ocr_pass(monkeypatch)
    monkeypatch.setattr(shutil,'which',lambda _: '/fake/tesseract')
    monkeypatch.setattr(subprocess,'run',lambda args,**kw: finished(args,code=13,**kw))
    with pytest.raises(TARGET.OCRRuntimeError,match=r'^ocr_engine_failed \(exit 13\)$'):
        outer.ocr_pass(str(source), {'lang':'eng','tesseract_timeout_seconds':7}, {'id':'synthetic','psm':3})
    assert list(source.parent.iterdir())==[source]

@pytest.mark.parametrize("route",[LEGACY,CONFIGURED])
@pytest.mark.parametrize("bad_row",[
    b"5\t1\t1\t1\t1\t1\t12\t10\t24\t8\t99", # truncated
    b"5\t1\t1\t1\t1\t1\t12\t10\t24\t8\t99\tText\tExtra",
    b"5\t1\t1\t1\t1\t1\tBAD\t10\t24\t8\t99\tText",
    b"5\t1\t1\t1\t1\t1\t12\t10\t24\t8\tNaN\tText",
    b"5\t1\t1\t1\t1\t1\t12\t10\t24\t8\t99\t\xff",
])
def test_no_prefix_evidence_if_later_tsv_row_invalid(route,bad_row,source,monkeypatch):
    monkeypatch.setattr(shutil,"which",lambda _: "/fake/tesseract")
    result=GOOD.encode()+bad_row
    monkeypatch.setattr(subprocess,"run",lambda args,**kw:subprocess.CompletedProcess(args,0,result))
    with pytest.raises(TARGET.OCRRuntimeError,match=r"^ocr_engine_invalid_tsv$"):
        run(TARGET,route,source)


@pytest.mark.parametrize("route",[LEGACY,CONFIGURED])
def test_portable_crlf_is_not_an_invalid_tsv(route,source,monkeypatch):
    monkeypatch.setattr(shutil,"which",lambda _: "/fake/tesseract")
    result=GOOD.replace("\n","\r\n").encode()
    monkeypatch.setattr(subprocess,"run",lambda args,**kw:subprocess.CompletedProcess(args,0,result))
    assert [row["text"] for row in run(TARGET,route,source)[0]]==["Fixture"]


@pytest.mark.parametrize("route",[LEGACY,CONFIGURED])
def test_pixel_budget_enforced_before_any_resize_encode_or_launch(route,source,monkeypatch):
    def not_called(*args,**kwargs):
        pytest.fail("oversized image attempted resize/encode/engine")
    monkeypatch.setattr(shutil,"which",lambda _:"/fake/tesseract")
    monkeypatch.setattr(cv2,"resize",not_called)
    monkeypatch.setattr(cv2,"imencode",not_called)
    monkeypatch.setattr(subprocess,"run",not_called)
    with pytest.raises(TARGET.OCRRuntimeError,match=r"^ocr_input_exceeds_pixel_budget$"):
        if route==LEGACY:
            TARGET.ocr_lines(str(source),scale=10_000)
        else:
            TARGET.ocr_lines_configured(str(source),{"lang":"eng","scale":10_000})
    assert list(source.parent.iterdir())==[source]


def test_optional_engine_preflight_path_keeps_existing_explicit_flag_and_drafts(tmp_path,monkeypatch):
    outer=load_ocr_pass(monkeypatch)
    def not_called(*args,**kwargs):
        pytest.fail("optional-engine path attempted OCR or a launch")
    monkeypatch.setattr(outer,"ocr_image",not_called)
    monkeypatch.setattr(subprocess,"run",not_called)
    image={"question_key":"q001","question_images":["not-read.png"]}
    plain={"question_key":"q002","stem":"Synthetic","options":{"a":"One","b":"Two"}}
    img_report,img_item=outer.process_item(image,str(tmp_path),None,{},tess_ok=False)
    txt_report,txt_item=outer.process_item(plain,str(tmp_path),None,{},tess_ok=False)
    assert img_item is image and txt_item is plain
    assert img_report["missing_tesseract"] is True and img_report["images"]==[]
    assert txt_report["missing_tesseract"] is False and txt_report["images"]==[]


def test_unreadable_pdf_page_is_still_a_source_material_case(tmp_path,monkeypatch):
    outer=load_ocr_pass(monkeypatch)
    monkeypatch.setattr(outer,"raster_page",lambda *args,**kwargs:None)
    monkeypatch.setattr(outer,"_render_available",lambda:True)
    item={"question_key":"q001","pages":[3],"image_only":True}
    ocr,_=outer.process_item(item,str(tmp_path),"synthetic.pdf",{},tess_ok=True)
    assert ocr["unreadable_pages"]==[3]
    assert ocr["missing_tesseract"] is False

@pytest.mark.parametrize("route",[LEGACY,CONFIGURED])
def test_preflight_absence_preserves_legacy_empty_return(route,source,monkeypatch):
    def not_called(*args,**kwargs):
        pytest.fail("known absent engine attempted encode or launch")
    monkeypatch.setattr(shutil,"which",lambda _:None)
    monkeypatch.setattr(cv2,"resize",not_called)
    monkeypatch.setattr(cv2,"imencode",not_called)
    monkeypatch.setattr(subprocess,"run",not_called)
    result=run(TARGET,route,source)
    assert result[:2]==([], (520,90))
    if route==CONFIGURED:
        assert result[2] is None
    assert list(source.parent.iterdir())==[source]


def test_optional_preflight_continues_through_actual_extraction_and_layout(source,monkeypatch):
    import json
    outer=load_ocr_pass(monkeypatch)
    monkeypatch.setattr(outer.AV,"V",TARGET)
    monkeypatch.setattr(TARGET,"ensure_tesseract",lambda:(None,"synthetic preflight absence"))
    monkeypatch.setattr(shutil,"which",lambda _:None)
    def no_subprocess(*args,**kwargs):
        pytest.fail("known absent engine attempted a launch")
    monkeypatch.setattr(subprocess,"run",no_subprocess)
    out=source.parent/"synthetic-extract"
    media=out/"media"/"src"; media.mkdir(parents=True)
    image=media/"question.png"; image.write_bytes(source.read_bytes())
    extracted=out/"extracted"; extracted.mkdir()
    (extracted/"split.json").write_text(json.dumps({
        "q001":{"question_key":"q001","question_images":[image.name],"stem":"Synthetic visual"},
        "q002":{"question_key":"q002","stem":"Synthetic plain","options":{"a":"One","b":"Two"}},
    }))
    assert outer.main(["ocr_extract",str(out)])==0
    report=json.loads((extracted/"ocr.json").read_text())
    visual=json.loads((extracted/"visual_draft.json").read_text())
    assert report["tesseract"]=="" and report["items"]["q001"]["missing_tesseract"] is True
    assert not report["items"]["q002"]["missing_tesseract"] and visual["q001"]["ocr"]==[]
    assert list(media.iterdir())==[image]
