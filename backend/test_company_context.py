import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import HTTPException

from .app import company_context as company, context_loader


class CompanyContextTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(company, "STORE", Path(directory)))
        self.enterContext(patch.dict(os.environ, CONNECTOR_SECRET="test"))
        self.enterContext(patch.object(context_loader, "_schedule_status", return_value=""))
        self.enterContext(patch.object(context_loader, "_operational_data_blob", return_value=""))

    def test_upload_and_edit_replace_context_in_next_prompt(self):
        for filename, text in [("test.docx", "upload-example-137"), (None, "edit-example-889")]:
            previous = context_loader.build_analyst_system_prompt()
            self.assertNotIn(text, previous)
            company.save_section("products-services", company.Section(content=text, filename=filename), "test")
            files = company.company_sections("test")["files"]
            row = next(f for f in files if f["slug"] == "products-services")
            self.assertEqual((row["uploadInfo"] or {}).get("filename"), filename)
            self.assertEqual(row["content"], text)
            self.assertIn(text, context_loader.build_analyst_system_prompt())
        self.assertNotIn("upload-example-137", context_loader.build_analyst_system_prompt())

    def test_reject_invalid_writes(self):
        for slug, key in [("team", ""), ("metrics", "test"), ("../other", "test")]:
            with self.assertRaises(HTTPException):
                company.save_section(slug, company.Section(content="example"), key)
        self.assertFalse(list(company.STORE.iterdir()))
