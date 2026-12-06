import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import chat_attachments as a


def upload(name,content):
    return a.upload({"name":name,"data":base64.b64encode(content).decode("ascii")})


def png():
    def chunk(tag,body):
        return struct.pack(">I",len(body))+tag+body+struct.pack(">I",zlib.crc32(tag+body))
    w,h=200,100
    line=b"\0"+b"\xf1\x12\x12"*(w//2)+b"\x12\x21\xe8"*(w//2)
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))
            +chunk(b"IDAT",zlib.compress(line*h))+chunk(b"IEND",b""))


def pdf(line=b"Fixture invoice 8641"):
    stream=b"BT /F1 15 Tf 5 100 Td ("+line+b") Tj ET"
    objects=[b"<< /Type /Catalog /Pages 2 0 R >>",b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
             b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
             b"<< /Length "+str(len(stream)).encode()+b" >>\nstream\n"+stream+b"\nendstream"]
    result=b"%PDF-1.4\n"
    offsets=[]
    for i,body in enumerate(objects,1):
        offsets.append(len(result))
        result+=str(i).encode()+b" 0 obj\n"+body+b"\nendobj\n"
    xref=len(result)
    result+=b"xref\n0 6\n0000000000 65535 f \n"+b"".join(f"{off:010} 00000 n \n".encode() for off in offsets)
    return result+b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n"+str(xref).encode()+b"\n%%EOF"


class AttachmentsTest(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        self.tmp=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ,GONGBANG_DATA=str(self.tmp)))

    def test_scoped_text_and_cleanup(self):
        data=b"A build completed at 10:42"
        item=upload("compile.log",data)
        self.assertEqual(a.metadata(item["id"]),item)
        ids=[item["id"]]
        blank=upload("empty.py",b"")
        a.bind([blank["id"]],"screen","blanks")
        self.assertIn("빈 텍스트",a.prepare([blank["id"]],"","screen","blanks"))
        self.assertEqual(a.bind(ids,"developer","mac/fixture"),[item])
        self.assertEqual(a.bind(ids,"developer","mac/fixture"),[item])
        self.assertEqual(a.raw(ids[0],"developer","mac/fixture"),(data,"text/plain","compile.log"))
        self.assertIn("10:42",a.prepare(ids,"build details?","developer","mac/fixture"))
        for kind,room in [("developer","other"),("manager","mac/fixture")]:
            with self.assertRaises(ValueError): a.raw(ids[0],kind,room)
            with self.assertRaises(ValueError): a.bind(ids,kind,room)
            with self.assertRaises(ValueError): a.prepare(ids,"?",kind,room)
            a.room_cleanup(kind,room)
        a.room_cleanup("developer","mac/fixture")
        with self.assertRaises(ValueError): a.metadata(ids[0])

    def test_batch_rollback_race_and_bad_inputs(self):
        a1=upload("note.md",b"safe")["id"]
        with self.assertRaises(ValueError): a.bind([a1,"0"*32],"screen","old")
        def claim(room):
            try:
                a.bind([a1],"screen",room)
                return room
            except ValueError:
                return None
        with ThreadPoolExecutor(2) as pool:
            claimed=list(pool.map(claim,["new","other"]))
        self.assertEqual(len([v for v in claimed if v]),1)
        for name,content in [("../README.md",b"hi"),(".env",b"a"),("keys.txt",b"ghp_"+b"x"*36),
                             ("a.txt",b"\0hello"),("x.py",b"\xff"),("lie.pdf",b"no"),("empty.png",b""),
                             ("a.txt",b"A"*(a.MAX_FILE+1))]:
            with self.subTest(name=name), self.assertRaises(ValueError): upload(name,content)
        for ids in ([a1]*2,[a1]*5,["../private"]):
            with self.assertRaises(ValueError): a.bind(ids,"screen","old")
        with self.assertRaises(ValueError): a.upload({"name":"a.txt","data":"??"})

    def test_quota_expiration_and_modes(self):
        old=upload("readme.txt",b"abcdefgh")["id"]
        bound=upload("notes.txt",b"hello")["id"]
        a.bind([bound],"personal","r")
        db=self.tmp/"chat-attachments"/"attachments.sqlite"
        self.assertEqual(db.stat().st_mode&0o777,0o600)
        self.assertEqual(db.parent.stat().st_mode&0o777,0o700)
        with patch.object(a,"QUOTA",25), self.assertRaises(ValueError): upload("next.txt",b"XX")
        with sqlite3.connect(db) as con:
            con.execute("UPDATE attachments SET created=?",(int(time.time())-a.ORPHAN_TTL-1,))
        with self.assertRaises(ValueError): a.metadata(old)
        with sqlite3.connect(db) as con:
            self.assertEqual(con.execute("SELECT count(*) FROM attachments").fetchone()[0],1)
        self.assertEqual(a.raw(bound,"personal","r")[0],b"hello")

    def test_symlink_storage_is_rejected(self):
        outside=self.tmp/"outside"
        outside.mkdir(mode=0o700)
        (self.tmp/"chat-attachments").symlink_to(outside,target_is_directory=True)
        with self.assertRaises((ValueError,OSError)): upload("f.txt",b"ok")
        self.assertFalse(list(outside.iterdir()))

    @unittest.skipUnless(sys.platform=="darwin","PDFKit and ImageIO on Mac")
    def test_pdf_text_and_validated_image_formats(self):
        ids=[upload("invoice.pdf",pdf())["id"]]
        a.bind(ids,"personal","r")
        self.assertIn("invoice 8641",a.prepare(ids,"total?","personal","r"))
        image=png()
        source=self.tmp/"fixture.png"
        source.write_bytes(image)
        jpg=self.tmp/"fixture.jpg"
        subprocess.run(["/usr/bin/sips","-s","format","jpeg",str(source),"--out",str(jpg)],check=True,capture_output=True)
        webp=base64.b64decode("UklGRiIAAABXRUJQVlA4IBYAAAAwAQCdASoBAAEAAUAmJQBOgCHwAP7+4AAAAA==")
        for name,payload in [("cols.png",image),("cols.jpg",jpg.read_bytes()),("patch.webp",webp)]:
            item=upload(name,payload)
            self.assertEqual(item["kind"],"image")
            a.bind([item["id"]],"screen","test")
            with patch.object(a,"_describe",return_value="실제 그림의 관찰") as model:
                self.assertIn("실제 그림의 관찰",a.prepare([item["id"]],"배치는?","screen","test"))
                self.assertTrue(model.call_args.args[0].startswith(b"\x89PNG"))
            with patch.object(a,"_describe") as model, self.assertRaises(ValueError):
                a.prepare([item["id"]],"배치는?","screen","other")
            model.assert_not_called()

    @unittest.skipUnless(sys.platform=="darwin","PDFKit and Vision on Mac")
    def test_detects_synthetic_credentials_in_pdf_and_rendered_screenshot(self):
        # Fictitious test string exercises both PDF extraction and local OCR before model transmission.
        token=b"Bearer "+b"abcDEF123456"*2
        document=pdf(token)
        with self.assertRaisesRegex(ValueError,"인증"):
            upload("report.pdf",document)
        source=self.tmp/"fixture.pdf"
        image=self.tmp/"fixture.png"
        source.write_bytes(document)
        subprocess.run(["/usr/bin/sips","-s","format","png",str(source),"--out",str(image)],check=True,capture_output=True)
        with patch.object(a,"_describe") as model, self.assertRaisesRegex(ValueError,"인증"):
            upload("screen.png",image.read_bytes())
        model.assert_not_called()

    @unittest.skipUnless(os.environ.get("GONGBANG_TEST_REAL_VISION")=="1","opt-in real multimodal Codex")
    def test_actual_image_without_ocr(self):
        ids=[upload("sample.png",png())["id"]]
        a.bind(ids,"personal","synthetic")
        described=a.prepare(ids,"그림 왼쪽과 오른쪽은 각각 어떤 색인가요?","personal","synthetic")
        self.assertRegex(described,r"빨[강간갛]|붉")
        self.assertRegex(described,r"파[랑란랗]|푸른")
