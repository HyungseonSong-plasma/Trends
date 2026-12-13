"""Independent controls for native parser transport; not a production approval."""
import unittest
from .native_character_parser_probe import normalize,show_strings,callback_nul_probe
from .character_occurrence_audit import fixture,CASES
from .test_character_stream_inventory import fixture as stream_fixture,form
from .text_font_audit import stream


class NativeParserProbeTests(unittest.TestCase):
    def test_callback_disqualified_by_embedded_nul(self):
        data=fixture(b"BT /F1 12 Tf <410042> Tj ET",False,False)
        result=callback_nul_probe(data)
        self.assertEqual(result["errors"],0)
        self.assertEqual(result["rows"],[{"type":"str","value":"A","length":3}])
        print("NATIVE_CALLBACK_DISQUALIFIED: length 3, returned string length 1",flush=True)

    def test_binary_transport(self):
        content=br"""BT /F1 12 Tf <41004280e9> Tj [(A\050\051\\) 0 <80e9>] TJ (A) ' 0 0 <00FF> " ET"""
        expected=[(b"Tj",((0,b"A\x00B\x80\xe9"),)),
                  (b"TJ",((0,b"A()\\"),(2,b"\x80\xe9"))),
                  (b"'",((0,b"A"),)),(b'"',((2,b"\x00\xff"),))]
        self.assertEqual(show_strings(content),expected)
        data=fixture(content,False,False)
        for raw in (False,True):
            report=normalize(data,raw=raw)
            self.assertEqual(report["status"],"OBSERVED")
            self.assertEqual(show_strings(report["normalized_bytes"]),expected)
            self.assertNotEqual(report["normalized_bytes"],content)

    def test_prior_authored_show_operators(self):
        for name,content,_,_,crop,unknown in CASES:
            with self.subTest(name=name):
                data=fixture(content,crop,unknown)
                result=normalize(data)
                self.assertEqual(result["status"],"OBSERVED")
                self.assertEqual(show_strings(result["normalized_bytes"]),show_strings(content))

    def test_array_transport(self):
        data=stream_fixture(b"[5 0 R 6 0 R 7 0 R 7 0 R]",[
            stream(b"BT /F1 12 Tf (A) Tj"),stream(b"(B) Tj ET"),
            stream(b"BT (C) Tj ET")])
        result=normalize(data)
        self.assertEqual(result["status"],"OBSERVED")
        self.assertEqual(show_strings(result["normalized_bytes"]),
                         [(b"Tj",((0,c),)) for c in (b"A",b"B",b"C",b"C")])

    def test_form_reference_not_recursive_inventory(self):
        data=stream_fixture(b"5 0 R",[
            stream(b"BT /F1 12 Tf (A) Tj ET /Outer Do /Outer Do"),
            form(b"BT /F1 12 Tf (B) Tj ET",b"/Resources << /Font << /F1 3 0 R >> >>")],
            b"/Font << /F1 3 0 R >> /XObject << /Outer 6 0 R >>")
        result=normalize(data)
        self.assertEqual(result["status"],"OBSERVED")
        self.assertEqual(show_strings(result["normalized_bytes"]),[(b"Tj",((0,b"A"),))])
        self.assertEqual(result["normalized_bytes"].count(b"/Outer Do"),2)

    def test_error_cookie_blocks_partial_recovery(self):
        data=fixture(b"BT /F1 12 Tf (A) Tj ZZ (B) Tj ET",False,False)
        result=normalize(data)
        self.assertGreater(result["errors"],0)
        self.assertEqual(result["status"],"REJECTED")
        self.assertEqual(show_strings(result["normalized_bytes"]),[(b"Tj",((0,b"A"),)),(b"Tj",((0,b"B"),))])
        print("NATIVE_RECOVERY_REJECTED: partial normalized output despite parser errors",flush=True)


if __name__=="__main__":
    unittest.main()
