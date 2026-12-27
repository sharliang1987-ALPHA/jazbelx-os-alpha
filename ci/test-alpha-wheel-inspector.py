#!/usr/bin/env python3
"""Tests for bounded wheel inspection and RECORD integrity."""
import base64
import csv
import hashlib
import io
import sys
import zipfile
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
AGENT=ROOT/"alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
sys.path.insert(0,str(AGENT))
from alpha.wheel_inspector import inspect_wheel, WheelInspectionError

class WheelInspectorTests(unittest.TestCase):
    def make_wheel(self, *, tamper_record=False, metadata_name="sample_pkg"):
        files={
            "sample_pkg/__init__.py":b"VALUE = 1\\n",
            "sample_pkg-1.0.0.dist-info/METADATA":f"Metadata-Version: 2.1\\nName: {metadata_name}\\nVersion: 1.0.0\\nLicense-Expression: MIT\\n\\n".encode(),
            "sample_pkg-1.0.0.dist-info/WHEEL":b"Wheel-Version: 1.0\\nGenerator: test\\nRoot-Is-Purelib: true\\nTag: py3-none-any\\n\\n",
        }
        rows=[]
        for name,data in files.items():
            digest=base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            rows.append((name,"sha256="+digest,str(len(data))))
        if tamper_record:
            rows[0]=(rows[0][0],"sha256="+"A"*43,rows[0][2])
        rows.append(("sample_pkg-1.0.0.dist-info/RECORD","",""))
        out=io.BytesIO()
        with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
            for name,data in files.items(): z.writestr(name,data)
            record=io.StringIO(newline="")
            writer=csv.writer(record,lineterminator="\\n")
            writer.writerows(rows)
            z.writestr("sample_pkg-1.0.0.dist-info/RECORD",record.getvalue())
        return out.getvalue()

    def inspect(self, raw):
        return inspect_wheel(raw,expected_sha256=hashlib.sha256(raw).hexdigest(),expected_name="sample-pkg",expected_version="1.0.0")

    def test_valid_wheel_and_record_are_accepted(self):
        result=self.inspect(self.make_wheel())
        self.assertEqual(result.wheel_tags,("py3-none-any",))
        self.assertTrue(result.record_present)
        self.assertEqual(result.license_expression,"MIT")

    def test_record_hash_mismatch_is_rejected(self):
        with self.assertRaises(WheelInspectionError): self.inspect(self.make_wheel(tamper_record=True))

    def test_metadata_name_mismatch_is_rejected(self):
        with self.assertRaises(WheelInspectionError): self.inspect(self.make_wheel(metadata_name="other"))

    def test_archive_digest_mismatch_is_rejected(self):
        raw=self.make_wheel()
        with self.assertRaises(WheelInspectionError): inspect_wheel(raw,expected_sha256="0"*64,expected_name="sample-pkg",expected_version="1.0.0")

    def test_traversal_member_is_rejected(self):
        out=io.BytesIO()
        with zipfile.ZipFile(out,"w") as z: z.writestr("../escape",b"x")
        raw=out.getvalue()
        with self.assertRaises(WheelInspectionError): inspect_wheel(raw,expected_sha256=hashlib.sha256(raw).hexdigest(),expected_name="sample-pkg",expected_version="1.0.0")

if __name__=="__main__": unittest.main()
