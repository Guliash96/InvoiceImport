"""Offline role, privacy and fail-closed tests for 1.1.5."""
import base64
import json
import unittest
from unittest.mock import Mock
import pymupdf as pdf
from invoice_import import regions,segment

BUYER="0000000017"
SELLER="0000000023"
OTHER="0000000046"


def token(word,x,y,line):
    return f"5\t1\t1\t1\t{line}\t1\t{x}\t{y}\t120\t22\t95\t{word}"


def candidate(value):
    return dict(candidate=dict(finishReason="STOP",content=dict(parts=[dict(text=json.dumps(dict(value=value)))])))


class Checks(unittest.TestCase):
    def setUp(self):
        with pdf.open() as doc:
            p=doc.new_page(width=720,height=720)
            p.insert_text((360,125),"Nabywca")
            p.insert_text((360,150),"NIP "+BUYER)
            self.data=doc.tobytes()
        self.regions=[dict(page=1,field="buyer",box_2d=[198,510,211,590]),
                      dict(page=1,field="seller",box_2d=[198,100,211,160])]
        self.text="\n".join([token("Sprzedawca",200,380,1),token("Nabywca",1100,380,1),
                            token(BUYER,1140,438,2),token("NIPPL"+SELLER,220,440,3)])
        self.api=Mock()
        self.api.edge.return_value=candidate(BUYER)

    def verify(self,buyer=OTHER,owner=BUYER,ref=None):
        f=dict(buyer=buyer,seller=SELLER,ocrReview=[],ocrEvidence={k:[] for k in regions.FIELDS})
        result=dict(fields=f,issueCheck=dict(local=[],printed_ids=[BUYER,SELLER]),idPages={1:regions.ocr_ids(self.text)})
        return regions.verify(self.api,dict(nip=owner,id="test"),"a"*64,self.data,self.regions,result,ref)

    def test_blind_crop_and_valid_wrong_nip(self):
        result=self.verify()
        self.assertEqual(result["fields"]["buyer"],BUYER)
        self.assertEqual(result["issueCheck"]["cropConfirmed"],["buyer"])
        args,kw=self.api.edge.call_args
        self.assertEqual(args,("crop",))
        self.assertEqual(set(kw),{"document","firm","field","pdf"})
        self.assertEqual(kw["field"],"buyer")
        with pdf.open(stream=base64.b64decode(kw["pdf"]),filetype="pdf") as doc:
            self.assertEqual(len(doc),1)
            self.assertFalse(doc[0].get_text())
            self.assertEqual(len(doc[0].get_images()),1)
        hint=dict(number="",issue="",status="complete",buyer=OTHER,seller=SELLER)
        segment.compare(hint,result["fields"],result["issueCheck"])
        self.assertFalse(result["fields"]["ocrReview"])

    def test_agreement_no_charge(self):
        self.assertEqual(self.verify(BUYER)["status"],"ok")
        self.api.edge.assert_not_called()

    def test_mismatch_and_error(self):
        for val in (OTHER,"0000000000",""):
            self.api.edge.return_value=candidate(val)
            result=self.verify()
            self.assertIn("buyer",result["fields"]["ocrReview"])
            self.assertEqual(result["fields"]["buyer"],OTHER)
        self.api.edge.side_effect=ValueError("limit")
        self.assertEqual(self.verify()["status"],"review")

    def test_company_and_cards(self):
        self.assertEqual(self.verify(owner=OTHER)["status"],"review")
        self.assertEqual(self.verify(owner=SELLER,ref=({}, {BUYER:[12,13]}))["status"],"review")

    def test_invalid_regions(self):
        bad=[dict(page=1,field="buyer",box_2d=b) for b in ([2,3],[-1,0,1,1],[True,1,2,3],[2,5,1,4],[0,0,1000,1000])]
        self.assertEqual(regions.boxes(bad+self.regions*2,1),{})
        self.assertFalse(regions.boxes([dict(self.regions[0],page=3)],1))

    def test_ocr_never_swaps_columns(self):
        ids,labels=regions.ocr_ids(self.text)
        self.assertIsNone(regions.role_hit("seller",(1140,438,1260,460),ids,labels))
        self.assertEqual(regions.role_hit("buyer",(1140,438,1260,460),ids,labels)[0],BUYER)


if __name__=="__main__":
    unittest.main()
