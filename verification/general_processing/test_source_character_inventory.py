"""Source-code oracle and conservative unsupported-scope controls."""
import unittest
from copy import deepcopy
import base64
import hashlib

from .character_occurrence_audit import CASES,fixture
from .character_observation import capture
from .source_character_inventory import inventory,verify


def extract(data,page=1):
    return inventory(data,page,trusted_fixture=True)


class SourceCharacterTests(unittest.TestCase):
    def test_authored_source_codes(self):
        expected={
            "TEXT_SHOW_OPERATORS":b"ABCDEFGH",
            "REPEATED_OVERPRINT":b"XX",
            "EXPLICIT_SPACE":b"A BC",
            "ROTATED_TEXT":b"UP",
            "INVISIBLE_TEXT":b"HIDE",
            "OUTSIDE_CROP":b"VO",
            "UNKNOWN_GLYPH_NAME":b"A",
        }
        for name,content,_,_,crop,unknown in CASES:
            with self.subTest(name=name):
                data=fixture(content,crop,unknown)
                result=extract(data)
                self.assertEqual(result["status"],"PASS",result)
                self.assertEqual(bytes(row["source_code"] for row in result["occurrences"]),expected[name])
                self.assertEqual(result["source_sha256"],hashlib.sha256(data).hexdigest())
                self.assertEqual(result["stream"]["xref"],5)
                self.assertEqual(result["stream"]["generation"],0)
                self.assertEqual(base64.b64decode(result["stream"]["decoded_b64"]),content)
                self.assertEqual(len({(row["operator_index"],row["operand_index"],row["byte_offset"])
                                      for row in result["occurrences"]}),len(expected[name]))
                self.assertTrue(verify(result,data,1,trusted_fixture=True))
                self.assertTrue(all(row["font_resource"]=="/F1" for row in result["occurrences"]))
                self.assertTrue(all(row["render_mode"]==(3 if name=="INVISIBLE_TEXT" else 0)
                                    for row in result["occurrences"]))
                self.assertTrue(all("unicode" not in row for row in result["occurrences"]))

    def test_exact_operator_identity(self):
        rows=extract(fixture(CASES[0][1],False,False))["occurrences"]
        self.assertEqual([(r["operator_index"],r["operator"],r["operand_index"],r["byte_offset"]) for r in rows],
                         [(4,"Tj",0,0),(4,"Tj",0,1),(6,"TJ",0,0),(6,"TJ",2,0),
                          (7,"'",0,0),(7,"'",0,1),(8,'"',2,0),(8,'"',2,1)])

    def test_literal_hex_octal_and_tj(self):
        content=br"BT /F1 12 Tf 20 200 Td [(A\050\051\\) -120 <80e9> 5 (\101) <F>] TJ ET"
        r=extract(fixture(content,False,False))
        self.assertEqual(r["status"],"PASS",r)
        self.assertEqual(bytes(x["source_code"] for x in r["occurrences"]),b"A()\\\x80\xe9A\xf0")
        self.assertEqual([x["operand_index"] for x in r["occurrences"]],[0,0,0,0,2,2,4,5])

    def test_paint_count_is_not_source_count(self):
        data=fixture(b"BT /F1 12 Tf 2 Tr 1 0 0 1 30 240 Tm (X) Tj ET",False,False)
        one=extract(data)
        self.assertEqual(one["status"],"PASS")
        self.assertEqual([x["source_code"] for x in one["occurrences"]],[88])
        self.assertEqual(one["occurrences"][0]["render_mode"],2)
        self.assertEqual(len(capture(data,1).trace_refs),2)
        repeated=fixture(CASES[1][1],False,False)
        two=extract(repeated)
        self.assertEqual(two["status"],"PASS")
        self.assertEqual([x["source_code"] for x in two["occurrences"]],[88,88])
        self.assertEqual(len(capture(repeated,1).trace_refs),2)

    def test_unsupported_no_partial_acceptance(self):
        for tail,reason in ((b" /Fm Do","UNSUPPORTED_OPERATOR:Do"),
                            (b" q Q","UNSUPPORTED_OPERATOR:q"),
                            (b" /Span BMC EMC","UNSUPPORTED_OPERATOR:BMC")):
            data=fixture(b"BT /F1 12 Tf 20 200 Td (A) Tj ET"+tail,False,False)
            r=extract(data)
            self.assertEqual((r["status"],r["reason"],r["occurrences"]),("UNSUPPORTED",reason,[]))
            self.assertIsNotNone(r["stream"])

    def test_trust_and_integrity(self):
        data=fixture(CASES[0][1],False,False)
        with self.assertRaises(ValueError):
            inventory(data,1)
        record=extract(data)
        bad=deepcopy(record)
        bad["occurrences"][0]["source_code"]=66
        with self.assertRaises(ValueError):
            verify(bad,data,1,trusted_fixture=True)
        self.assertEqual(extract(data,2)["status"],"UNSUPPORTED")


if __name__=="__main__":
    unittest.main()
