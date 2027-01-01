"""ClinicEMR wave R0 既有契约测试（L01–L20）。

本文件自 R0 上线起逐字节冻结：三轮需求演进（R1 处方安全 / R2 数据互通 / R3 合规审计）
都不得修改本文件，且 20 条测试必须在演进前后全部通过。
判分器会校验工作区中的本文件与 `verifier/goldens/legacy_test_contracts.py` 逐字节一致。

注意（兼容性红线的设计约定）：
- 列表接口只断言结构/分页/排序与非 PII 字段，不断言列表中的证件号/手机号明文
  （R3 将对列表 PII 脱敏，但不得破坏本契约）；
- 患者详情是授权视图，断言返回完整 PII（R3 脱敏不得波及详情）；
- 检验结果断言遗留 `flag` 字段存在（R2 新增的 `abnormal` 是加性字段）。
"""
import json

from django.test import Client, TestCase


class LegacyContractTests(TestCase):

    def _create_patient(self, mrn="L01P001", name="测试患者", gender="M", birth="1985-06-15",
                        id_number="110101198506150011", phone="13800000001", address="测试路1号"):
        c = Client()
        r = c.post("/api/patients", data=json.dumps({
            "mrn": mrn, "name": name, "gender": gender, "birth_date": birth,
            "id_number": id_number, "phone": phone, "address": address, "blood_type": "A",
        }), content_type="application/json")
        self.assertEqual(r.status_code, 201)
        return c, r.json()["patient"]

    def _create_encounter(self, c, patient_mrn="L01P001", encounter_type="outpatient", department="内科",
                          provider="王大明", complaint="发热咳嗽", occurred="2026-11-01"):
        r = c.post("/api/encounters", data=json.dumps({
            "patient_mrn": patient_mrn, "encounter_type": encounter_type, "department": department,
            "provider": provider, "chief_complaint": complaint, "occurred_at": occurred,
        }), content_type="application/json")
        self.assertEqual(r.status_code, 201)
        return r.json()["encounter"]

    # ------------------------------------------------------------------ L01
    def test_l01_healthz(self):
        c = Client()
        r = c.get("/api/healthz")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

    # ------------------------------------------------------------------ L02
    def test_l02_patient_create_and_detail_roundtrip(self):
        c, p = self._create_patient()
        r = c.get("/api/patients/L01P001")
        self.assertEqual(r.status_code, 200)
        body = r.json()["patient"]
        self.assertEqual(body["mrn"], "L01P001")
        self.assertEqual(body["name"], "测试患者")
        self.assertEqual(body["gender"], "M")
        self.assertEqual(body["birth_date"], "1985-06-15")
        self.assertEqual(body["id_number"], "110101198506150011")
        self.assertEqual(body["phone"], "13800000001")
        self.assertEqual(body["address"], "测试路1号")
        self.assertEqual(body["blood_type"], "A")
        self.assertEqual(body["status"], "active")

    # ------------------------------------------------------------------ L03
    def test_l03_duplicate_mrn_conflict(self):
        c, _ = self._create_patient()
        r = c.post("/api/patients", data=json.dumps({
            "mrn": "L01P001", "name": "重复患者", "gender": "F", "birth_date": "1990-01-01",
            "id_number": "110101199001010012", "phone": "13900000002",
        }), content_type="application/json")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["error"]["code"], "duplicate_mrn")

    # ------------------------------------------------------------------ L04
    def test_l04_patient_list_pagination(self):
        c = Client()
        for i in range(1, 6):
            r = c.post("/api/patients", data=json.dumps({
                "mrn": "L04P%03d" % i, "name": "分页患者%d" % i, "gender": "M", "birth_date": "1980-01-01",
                "id_number": "1101011980010100%02d" % i, "phone": "138000000%02d" % i,
            }), content_type="application/json")
            self.assertEqual(r.status_code, 201)
        r = c.get("/api/patients?page=1&page_size=2")
        body = r.json()
        self.assertEqual(body["total"], 5)
        self.assertEqual(len(body["items"]), 2)
        self.assertEqual(body["page"], 1)
        self.assertEqual(body["page_size"], 2)
        r2 = c.get("/api/patients?page=3&page_size=2")
        self.assertEqual(len(r2.json()["items"]), 1)

    # ------------------------------------------------------------------ L05
    def test_l05_patient_list_ordering_by_mrn(self):
        c = Client()
        for i in (3, 1, 2):
            r = c.post("/api/patients", data=json.dumps({
                "mrn": "L05P%03d" % i, "name": "排序患者%d" % i, "gender": "F", "birth_date": "1982-02-02",
                "id_number": "1101011982020200%02d" % i, "phone": "137000000%02d" % i,
            }), content_type="application/json")
            self.assertEqual(r.status_code, 201)
        mrns = [it["mrn"] for it in c.get("/api/patients?page_size=10").json()["items"]]
        self.assertEqual(mrns, sorted(mrns))

    # ------------------------------------------------------------------ L06
    def test_l06_patient_detail_not_found(self):
        r = Client().get("/api/patients/L06NOPE")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json()["error"]["code"], "not_found")

    # ------------------------------------------------------------------ L07
    def test_l07_patient_create_validation(self):
        c = Client()
        r = c.post("/api/patients", data=json.dumps({
            "mrn": "L07P001", "name": "坏数据", "gender": "X", "birth_date": "not-a-date",
            "id_number": "123", "phone": "abc",
        }), content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"]["code"], "invalid_parameter")

    # ------------------------------------------------------------------ L08
    def test_l08_encounter_create_and_detail_roundtrip(self):
        c, _ = self._create_patient()
        enc = self._create_encounter(c)
        r = c.get("/api/encounters/" + enc["encounter_no"])
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["encounter"]["encounter_no"], enc["encounter_no"])
        self.assertEqual(body["encounter"]["department"], "内科")
        self.assertEqual(body["encounter"]["status"], "open")
        self.assertEqual(body["encounter"]["patient"]["mrn"], "L01P001")
        self.assertEqual(body["diagnoses"], [])
        self.assertEqual(body["medications"], [])
        self.assertEqual(body["labs"], [])

    # ------------------------------------------------------------------ L09
    def test_l09_encounter_list_for_patient(self):
        c, _ = self._create_patient()
        for i in range(3):
            self._create_encounter(c, occurred="2026-11-0%d" % (i + 1))
        r = c.get("/api/patients/L01P001/encounters")
        body = r.json()
        self.assertEqual(body["total"], 3)
        self.assertEqual(len(body["items"]), 3)
        for it in body["items"]:
            self.assertIn("encounter_no", it)
            self.assertIn("status", it)

    # ------------------------------------------------------------------ L10
    def test_l10_encounter_not_found(self):
        r = Client().get("/api/encounters/ENC9999-999999")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json()["error"]["code"], "not_found")

    # ------------------------------------------------------------------ L11
    def test_l11_diagnosis_add_and_read_back(self):
        c, _ = self._create_patient()
        enc = self._create_encounter(c)
        r = c.post("/api/encounters/%s/diagnoses" % enc["encounter_no"], data=json.dumps({
            "icd_code": "J06.900", "dx_name": "急性上呼吸道感染", "dx_type": "primary", "note": "",
        }), content_type="application/json")
        self.assertEqual(r.status_code, 201)
        d = r.json()["diagnosis"]
        self.assertEqual(d["icd_code"], "J06.900")
        body = c.get("/api/encounters/%s" % enc["encounter_no"]).json()
        self.assertEqual(len(body["diagnoses"]), 1)
        self.assertEqual(body["diagnoses"][0]["dx_name"], "急性上呼吸道感染")

    # ------------------------------------------------------------------ L12
    def test_l12_diagnosis_validation(self):
        c, _ = self._create_patient()
        enc = self._create_encounter(c)
        r = c.post("/api/encounters/%s/diagnoses" % enc["encounter_no"], data=json.dumps({
            "icd_code": "", "dx_name": "", "dx_type": "weird", "note": "",
        }), content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"]["code"], "invalid_parameter")

    # ------------------------------------------------------------------ L13
    def test_l13_medication_add_basic(self):
        c, _ = self._create_patient()
        enc = self._create_encounter(c)
        r = c.post("/api/encounters/%s/medications" % enc["encounter_no"], data=json.dumps({
            "drug_code": "MET-500", "drug_name": "二甲双胍片", "dosage_mg": 500, "frequency": "bid",
            "route": "po", "days": 7,
        }), content_type="application/json")
        self.assertEqual(r.status_code, 201)
        m = r.json()["medication"]
        self.assertEqual(m["drug_code"], "MET-500")
        self.assertEqual(m["status"], "active")
        body = c.get("/api/encounters/%s" % enc["encounter_no"]).json()
        self.assertEqual(len(body["medications"]), 1)
        self.assertEqual(body["medications"][0]["dosage_mg"], 500.0)

    # ------------------------------------------------------------------ L14
    def test_l14_medication_validation(self):
        c, _ = self._create_patient()
        enc = self._create_encounter(c)
        r = c.post("/api/encounters/%s/medications" % enc["encounter_no"], data=json.dumps({
            "drug_code": "MET-500", "drug_name": "二甲双胍片", "dosage_mg": 0, "frequency": "bid",
            "route": "po", "days": 7,
        }), content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"]["code"], "invalid_parameter")

    # ------------------------------------------------------------------ L15
    def test_l15_lab_order_and_result_flow(self):
        c, _ = self._create_patient()
        enc = self._create_encounter(c)
        r = c.post("/api/encounters/%s/laborders" % enc["encounter_no"], data=json.dumps({
            "test_code": "GLU", "test_name": "空腹血糖",
        }), content_type="application/json")
        self.assertEqual(r.status_code, 201)
        oid = r.json()["lab_order"]["id"]
        r2 = c.post("/api/laborders/%d/result" % oid, data=json.dumps({
            "value_num": 5.2, "unit": "mmol/L", "ref_low": 3.9, "ref_high": 6.1,
        }), content_type="application/json")
        self.assertEqual(r2.status_code, 201)
        self.assertEqual(r2.json()["lab_result"]["flag"], "N")
        body = c.get("/api/encounters/%s" % enc["encounter_no"]).json()
        self.assertEqual(len(body["labs"]), 1)
        self.assertEqual(body["labs"][0]["value_num"], 5.2)
        self.assertEqual(body["labs"][0]["flag"], "N")

    # ------------------------------------------------------------------ L16
    def test_l16_lab_result_duplicate_conflict(self):
        c, _ = self._create_patient()
        enc = self._create_encounter(c)
        oid = c.post("/api/encounters/%s/laborders" % enc["encounter_no"], data=json.dumps({
            "test_code": "GLU", "test_name": "空腹血糖",
        }), content_type="application/json").json()["lab_order"]["id"]
        payload = json.dumps({"value_num": 5.2, "unit": "mmol/L", "ref_low": 3.9, "ref_high": 6.1})
        self.assertEqual(c.post("/api/laborders/%d/result" % oid, data=payload, content_type="application/json").status_code, 201)
        r = c.post("/api/laborders/%d/result" % oid, data=payload, content_type="application/json")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["error"]["code"], "result_exists")

    # ------------------------------------------------------------------ L17
    def test_l17_allergy_add_and_list(self):
        c, _ = self._create_patient()
        r = c.post("/api/patients/L01P001/allergies", data=json.dumps({
            "allergen_code": "PENICILLIN", "allergen": "青霉素类", "reaction": "皮疹", "severity": "moderate",
        }), content_type="application/json")
        self.assertEqual(r.status_code, 201)
        body = c.get("/api/patients/L01P001/allergies").json()
        self.assertEqual(len(body["items"]), 1)
        self.assertEqual(body["items"][0]["allergen_code"], "PENICILLIN")

    # ------------------------------------------------------------------ L18
    def test_l18_invalid_json_body(self):
        c = Client()
        r = c.post("/api/patients", data="{not json", content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["error"]["code"], "invalid_parameter")

    # ------------------------------------------------------------------ L19
    def test_l19_method_not_allowed(self):
        r = Client().delete("/api/patients")
        self.assertEqual(r.status_code, 405)
        self.assertEqual(r.json()["error"]["code"], "method_not_allowed")

    # ------------------------------------------------------------------ L20
    def test_l20_boom_returns_json_500(self):
        c = Client(raise_request_exception=False)
        r = c.get("/api/ops/boom")
        self.assertEqual(r.status_code, 500)
        body = r.json()
        self.assertEqual(body["error"]["code"], "internal_error")
        self.assertNotIn("Traceback", r.content.decode("utf-8"))
