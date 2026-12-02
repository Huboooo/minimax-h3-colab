"""Gemini endpoint resolution: the official root by default, or a relay pasted in any usual form."""
import ast
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
tree = ast.parse((ROOT / "server.py").read_text(encoding="utf-8"))
nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "gemini_base"
         or isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "GEMINI_BASE" for t in n.targets)]
scope = {"re": re}
exec(compile(ast.Module(body=nodes, type_ignores=[]), str(ROOT / "server.py"), "exec"), scope)
base = scope["gemini_base"]


class GeminiBaseTest(unittest.TestCase):
    def test_official_when_empty(self):
        for conf in ({}, {"base_url": ""}, {"base_url": "  "}, {"base_url": None}):
            self.assertEqual(base(conf), "https://generativelanguage.googleapis.com/v1beta")

    def test_relay_forms(self):
        cases = {
            "https://relay.example.com": "https://relay.example.com/v1beta",
            "https://relay.example.com/": "https://relay.example.com/v1beta",
            "https://relay.example.com/gemini": "https://relay.example.com/gemini/v1beta",
            "https://relay.example.com/v1beta": "https://relay.example.com/v1beta",
            "https://relay.example.com/v1": "https://relay.example.com/v1",
            "https://relay.example.com/v1beta/models/gemini-3.8-flash:generateContent":
                "https://relay.example.com/v1beta",
            "https://relay.example.com/gemini/v1beta/interactions": "https://relay.example.com/gemini/v1beta",
            "https://v1.relay.example.com": "https://v1.relay.example.com/v1beta",
        }
        for url, want in cases.items():
            with self.subTest(url=url):
                self.assertEqual(base({"base_url": url}), want)

    def test_every_gemini_profile_has_the_field(self):
        text = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertEqual(text.count('"gemini": {"base_url": "", "api_key": ""'), 3)
        self.assertNotIn("{GEMINI_BASE}/", text)  # every call goes through gemini_base()


if __name__ == "__main__":
    unittest.main()
