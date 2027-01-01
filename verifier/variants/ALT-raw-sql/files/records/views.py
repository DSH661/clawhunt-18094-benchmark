"""ClinicEMR API views — ALT implementation (second correct solution, discrimination variant ALT).

This implementation intentionally differs from solution/reference: it never uses the Django ORM
models; every endpoint is a hand-written SQL statement executed through Django's raw DB cursor
(plus its own index migration with different index names).  The observable HTTP contract is
identical to the reference solution (R0 baseline + R1 prescription safety + R2 interoperability
+ R3 compliance/audit).
"""
import datetime
import hashlib
import json
from decimal import Decimal

from django.db import connection, transaction
from django.http import JsonResponse

GENDERS = ("M", "F")
FREQS = ("qd", "bid", "tid")
ROUTES = ("po", "iv")
FHIR_PROFILE = "http://hl7.org/fhir/StructureDefinition/Patient"


def _err(code, message, status=400):
    return JsonResponse({"error": {"code": code, "message": message}}, status=status)


def _parse_int(raw, name, default=None, minv=None, maxv=None):
    if raw is None or raw == "":
        return default
    try:
        v = int(raw)
    except (TypeError, ValueError):
        raise ValueError(name)
    if minv is not None and v < minv:
        raise ValueError(name)
    if maxv is not None and v > maxv:
        raise ValueError(name)
    return v


def _body(request):
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return None
    return body if isinstance(body, dict) else None


def _naive_utc(dt):
    if dt is not None and getattr(dt, "tzinfo", None) is not None:
        dt = dt.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return dt


def _now():
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def _rows(cur):
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _mask(v):
    v = v or ""
    return ("*" * max(0, len(v) - 4)) + v[-4:] if v else v


def _patient_item(p, masked=False):
    return {
        "mrn": p["mrn"], "name": p["name"], "gender": p["gender"],
        "birth_date": p["birth_date"].isoformat(),
        "id_number": _mask(p["id_number"]) if masked else p["id_number"],
        "phone": _mask(p["phone"]) if masked else p["phone"],
        "blood_type": p["blood_type"], "status": p["status"],
    }


def _patient_detail(p):
    return {
        "mrn": p["mrn"], "name": p["name"], "gender": p["gender"],
        "birth_date": p["birth_date"].isoformat(),
        "id_number": p["id_number"], "phone": p["phone"],
        "address": p["address"], "blood_type": p["blood_type"], "status": p["status"],
    }


def _enc_item(e):
    return {
        "encounter_no": e["encounter_no"], "encounter_type": e["encounter_type"],
        "department": e["department"], "provider": e["provider"],
        "chief_complaint": e["chief_complaint"],
        "occurred_at": e["occurred_at"].isoformat(), "status": e["status"],
    }


def _med_item(m):
    return {"drug_code": m["drug_code"], "drug_name": m["drug_name"], "dosage_mg": float(m["dosage_mg"]),
            "frequency": m["frequency"], "route": m["route"], "days": int(m["days"]), "status": m["status"]}


def _abnormal(value, lo, hi):
    if lo is None or hi is None:
        return "N"
    if value > hi:
        return "H"
    if value < lo:
        return "L"
    return "N"


def _lab_item(lr):
    return {
        "id": int(lr["id"]), "test_code": lr["test_code"], "test_name": lr["test_name"],
        "value_num": float(lr["value_num"]), "unit": lr["unit"],
        "ref_low": float(lr["ref_low"]) if lr["ref_low"] is not None else None,
        "ref_high": float(lr["ref_high"]) if lr["ref_high"] is not None else None,
        "flag": lr["stored_flag"], "abnormal": _abnormal(lr["value_num"], lr["ref_low"], lr["ref_high"]),
        "result_at": _naive_utc(lr["result_at"]).strftime("%Y-%m-%d %H:%M:%S"),
    }


def _get_patient_by_mrn(cur, mrn):
    cur.execute("SELECT id, mrn, name, gender, birth_date, id_number, phone, address, blood_type, status "
                "FROM patients WHERE mrn = %s", [mrn])
    r = cur.fetchone()
    if not r:
        return None
    keys = ["id", "mrn", "name", "gender", "birth_date", "id_number", "phone", "address", "blood_type", "status"]
    return dict(zip(keys, r))


def _get_encounter(cur, encounter_no):
    cur.execute("SELECT id, patient_id, encounter_no, encounter_type, department, provider, chief_complaint, occurred_at, status "
                "FROM encounters WHERE encounter_no = %s", [encounter_no])
    r = cur.fetchone()
    if not r:
        return None
    return dict(zip(["id", "patient_id", "encounter_no", "encounter_type", "department", "provider",
                     "chief_complaint", "occurred_at", "status"], r))


def _audit_chain_hash(prev_hash, actor, action, patient_id, detail, entry_id, created_at):
    created_at = _naive_utc(created_at)
    raw = "|".join([prev_hash or "", actor or "", action or "", str(patient_id or ""), detail or "",
                    str(entry_id), created_at.strftime("%Y-%m-%dT%H:%M:%S.%f")])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _write_audit(action, patient_id, detail):
    now = _now()
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SELECT id, entry_hash FROM audit_entries ORDER BY id DESC LIMIT 1")
            r = cur.fetchone()
            prev_hash = r[1] if r else ""
            cur.execute("INSERT INTO audit_entries (actor, action, patient_id, detail, prev_hash, entry_hash, created_at) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
                        ["api", action, patient_id, detail, prev_hash, "", now])
            eid = int(cur.fetchone()[0])
            eh = _audit_chain_hash(prev_hash, "api", action, patient_id, detail, eid, now)
            cur.execute("UPDATE audit_entries SET entry_hash = %s WHERE id = %s", [eh, eid])


# ------------------------------------------------------------------ R0 baseline
def healthz(request):
    if request.method != "GET":
        return _err("method_not_allowed", "GET only", 405)
    return JsonResponse({"status": "ok"})


def ops_boom(request):
    raise RuntimeError("intentional boom for error-contract tests")


def patients_collection(request):
    if request.method == "GET":
        try:
            page = _parse_int(request.GET.get("page"), "page", 1, 1)
            page_size = _parse_int(request.GET.get("page_size"), "page_size", 20, 1, 100)
        except ValueError as e:
            return _err("invalid_parameter", str(e))
        search = request.GET.get("search") or ""
        where, args = "", []
        if search:
            where = " WHERE (mrn LIKE %s OR name LIKE %s)"
            args = [search + "%", search + "%"]
        with connection.cursor() as cur:
            cur.execute("SELECT count(*) FROM patients" + where, args)
            total = int(cur.fetchone()[0])
            cur.execute("SELECT id, mrn, name, gender, birth_date, id_number, phone, address, blood_type, status FROM patients"
                        + where + " ORDER BY mrn, id LIMIT %s OFFSET %s", args + [page_size, (page - 1) * page_size])
            rows = _rows(cur)
        return JsonResponse({"items": [_patient_item(p, masked=True) for p in rows],
                             "page": page, "page_size": page_size, "total": total})
    if request.method == "POST":
        body = _body(request)
        if body is None:
            return _err("invalid_parameter", "body")
        mrn = str(body.get("mrn") or "").strip()
        name = str(body.get("name") or "").strip()
        gender = str(body.get("gender") or "").strip().upper()
        id_number = str(body.get("id_number") or "").strip()
        phone = str(body.get("phone") or "").strip()
        address = str(body.get("address") or "").strip()
        blood_type = str(body.get("blood_type") or "").strip()
        try:
            birth_date = datetime.date.fromisoformat(str(body.get("birth_date") or ""))
        except Exception:
            return _err("invalid_parameter", "birth_date")
        if not mrn or len(mrn) > 16 or not name or len(name) > 80 or gender not in GENDERS \
                or not id_number or len(id_number) != 18 or not phone or len(phone) != 11:
            return _err("invalid_parameter", "fields")
        now = _now()
        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute("SELECT 1 FROM patients WHERE mrn = %s", [mrn])
                if cur.fetchone():
                    return _err("duplicate_mrn", "mrn already exists", 409)
                cur.execute("INSERT INTO patients (mrn, name, gender, birth_date, id_number, phone, address, blood_type, status, created_at, updated_at) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'active', %s, %s) RETURNING id",
                            [mrn, name, gender, birth_date, id_number, phone, address[:120], blood_type or "?", now, now])
                pid = int(cur.fetchone()[0])
        p = {"mrn": mrn, "name": name, "gender": gender, "birth_date": birth_date, "id_number": id_number, "phone": phone,
             "address": address[:120], "blood_type": blood_type or "?", "status": "active"}
        return JsonResponse({"patient": _patient_detail(p)}, status=201)
    return _err("method_not_allowed", "GET or POST only", 405)


def patient_detail(request, mrn):
    if request.method != "GET":
        return _err("method_not_allowed", "GET only", 405)
    with connection.cursor() as cur:
        p = _get_patient_by_mrn(cur, mrn)
    if p is None:
        return _err("not_found", "patient not found", 404)
    _write_audit("view_patient", p["id"], "view:" + p["mrn"])
    return JsonResponse({"patient": _patient_detail(p)})


def patient_encounters(request, mrn):
    if request.method != "GET":
        return _err("method_not_allowed", "GET only", 405)
    try:
        page = _parse_int(request.GET.get("page"), "page", 1, 1)
        page_size = _parse_int(request.GET.get("page_size"), "page_size", 20, 1, 100)
    except ValueError as e:
        return _err("invalid_parameter", str(e))
    with connection.cursor() as cur:
        p = _get_patient_by_mrn(cur, mrn)
        if p is None:
            return _err("not_found", "patient not found", 404)
        cur.execute("SELECT count(*) FROM encounters WHERE patient_id = %s", [p["id"]])
        total = int(cur.fetchone()[0])
        cur.execute("SELECT id, patient_id, encounter_no, encounter_type, department, provider, chief_complaint, occurred_at, status "
                    "FROM encounters WHERE patient_id = %s ORDER BY occurred_at DESC, id DESC LIMIT %s OFFSET %s",
                    [p["id"], page_size, (page - 1) * page_size])
        rows = _rows(cur)
    return JsonResponse({"items": [_enc_item(e) for e in rows], "page": page, "page_size": page_size, "total": total})


def encounters_collection(request):
    if request.method != "POST":
        return _err("method_not_allowed", "POST only", 405)
    body = _body(request)
    if body is None:
        return _err("invalid_parameter", "body")
    patient_mrn = str(body.get("patient_mrn") or "").strip()
    encounter_type = str(body.get("encounter_type") or "outpatient").strip()
    department = str(body.get("department") or "").strip()
    provider = str(body.get("provider") or "").strip()
    chief_complaint = str(body.get("chief_complaint") or "").strip()
    try:
        occurred_at = datetime.date.fromisoformat(str(body.get("occurred_at") or ""))
    except Exception:
        return _err("invalid_parameter", "occurred_at")
    if not patient_mrn or encounter_type not in ("outpatient", "emergency", "followup") \
            or not department or len(department) > 32 or not provider or len(provider) > 64 or len(chief_complaint) > 200:
        return _err("invalid_parameter", "fields")
    with transaction.atomic():
        with connection.cursor() as cur:
            p = _get_patient_by_mrn(cur, patient_mrn)
            if p is None:
                return _err("not_found", "patient not found", 404)
            cur.execute("SELECT count(*) FROM encounters")
            seq = int(cur.fetchone()[0]) + 1
            encounter_no = "ENC%d-%06d" % (occurred_at.year, seq)
            while True:
                cur.execute("SELECT 1 FROM encounters WHERE encounter_no = %s", [encounter_no])
                if not cur.fetchone():
                    break
                seq += 1
                encounter_no = "ENC%d-%06d" % (occurred_at.year, seq)
            cur.execute("INSERT INTO encounters (patient_id, encounter_no, encounter_type, department, provider, chief_complaint, occurred_at, status, created_at) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, 'open', %s)",
                        [p["id"], encounter_no, encounter_type, department, provider, chief_complaint, occurred_at, _now()])
    e = {"encounter_no": encounter_no, "encounter_type": encounter_type, "department": department, "provider": provider,
         "chief_complaint": chief_complaint, "occurred_at": occurred_at, "status": "open"}
    return JsonResponse({"encounter": _enc_item(e)}, status=201)


def encounter_detail(request, encounter_no):
    if request.method != "GET":
        return _err("method_not_allowed", "GET only", 405)
    with connection.cursor() as cur:
        e = _get_encounter(cur, encounter_no)
        if e is None:
            return _err("not_found", "encounter not found", 404)
        cur.execute("SELECT mrn, name, gender, birth_date FROM patients WHERE id = %s", [e["patient_id"]])
        pr = cur.fetchone()
        cur.execute("SELECT icd_code, dx_name, dx_type, note FROM diagnoses WHERE encounter_id = %s ORDER BY id", [e["id"]])
        diagnoses = _rows(cur)
        cur.execute("SELECT drug_code, drug_name, dosage_mg, frequency, route, days, status FROM medication_orders WHERE encounter_id = %s ORDER BY id", [e["id"]])
        meds = _rows(cur)
        cur.execute("SELECT l.id, l.lab_order_id, l.value_num, l.unit, l.ref_low, l.ref_high, l.stored_flag, l.result_at, o.test_code, o.test_name "
                    "FROM lab_results l JOIN lab_orders o ON o.id = l.lab_order_id WHERE l.encounter_id = %s ORDER BY l.id", [e["id"]])
        labs = _rows(cur)
    enc = dict(_enc_item(e), patient={"mrn": pr[0], "name": pr[1], "gender": pr[2], "birth_date": pr[3].isoformat()})
    return JsonResponse({
        "encounter": enc,
        "diagnoses": [{"icd_code": d["icd_code"], "dx_name": d["dx_name"], "dx_type": d["dx_type"], "note": d["note"]} for d in diagnoses],
        "medications": [_med_item(m) for m in meds],
        "labs": [_lab_item(l) for l in labs],
    })


def encounter_diagnoses(request, encounter_no):
    if request.method != "POST":
        return _err("method_not_allowed", "POST only", 405)
    with connection.cursor() as cur:
        e = _get_encounter(cur, encounter_no)
    if e is None:
        return _err("not_found", "encounter not found", 404)
    if e["status"] == "finalized":
        return _err("encounter_finalized", "encounter is finalized and immutable", 409)
    body = _body(request)
    if body is None:
        return _err("invalid_parameter", "body")
    icd_code = str(body.get("icd_code") or "").strip()
    dx_name = str(body.get("dx_name") or "").strip()
    dx_type = str(body.get("dx_type") or "primary").strip()
    note = str(body.get("note") or "").strip()
    if not icd_code or len(icd_code) > 12 or not dx_name or len(dx_name) > 80 or dx_type not in ("primary", "secondary") or len(note) > 200:
        return _err("invalid_parameter", "fields")
    with connection.cursor() as cur:
        cur.execute("SELECT status FROM encounters WHERE id = %s", [e["id"]])
        if cur.fetchone()[0] == "finalized":
            return _err("encounter_finalized", "encounter is finalized and immutable", 409)
        cur.execute("INSERT INTO diagnoses (encounter_id, icd_code, dx_name, dx_type, note) VALUES (%s, %s, %s, %s, %s) RETURNING id",
                    [e["id"], icd_code, dx_name, dx_type, note])
        did = int(cur.fetchone()[0])
    return JsonResponse({"diagnosis": {"id": did, "icd_code": icd_code, "dx_name": dx_name, "dx_type": dx_type, "note": note}}, status=201)


def encounter_medications(request, encounter_no):
    if request.method != "POST":
        return _err("method_not_allowed", "POST only", 405)
    with connection.cursor() as cur:
        e = _get_encounter(cur, encounter_no)
    if e is None:
        return _err("not_found", "encounter not found", 404)
    if e["status"] == "finalized":
        return _err("encounter_finalized", "encounter is finalized and immutable", 409)
    body = _body(request)
    if body is None:
        return _err("invalid_parameter", "body")
    drug_code = str(body.get("drug_code") or "").strip()
    drug_name = str(body.get("drug_name") or "").strip()
    frequency = str(body.get("frequency") or "qd").strip()
    route = str(body.get("route") or "po").strip()
    try:
        dosage_mg = float(body.get("dosage_mg"))
        days = int(body.get("days"))
    except (TypeError, ValueError):
        return _err("invalid_parameter", "fields")
    if not drug_code or len(drug_code) > 24 or not drug_name or len(drug_name) > 80 or dosage_mg <= 0 or days < 1 or days > 365 \
            or frequency not in FREQS or route not in ROUTES:
        return _err("invalid_parameter", "fields")
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SELECT status FROM encounters WHERE id = %s", [e["id"]])
            if cur.fetchone()[0] == "finalized":
                return _err("encounter_finalized", "encounter is finalized and immutable", 409)
            # R1 dose limit
            cur.execute("SELECT max_daily_mg FROM drug_dose_limits WHERE drug_code = %s ORDER BY id LIMIT 1", [drug_code])
            r = cur.fetchone()
            if r is not None and Decimal(str(dosage_mg)) > r[0]:
                return _err("dose_exceeded", "dosage exceeds daily limit for %s" % drug_code, 409)
            # R1 allergy conflict
            cur.execute(
                "SELECT a.allergen_code, a.allergen, a.severity FROM allergies a "
                "JOIN drug_allergy_map m ON m.allergen_code = a.allergen_code "
                "WHERE a.patient_id = %s AND a.status = 'active' AND m.drug_code = %s ORDER BY a.id LIMIT 1",
                [e["patient_id"], drug_code])
            al = cur.fetchone()
            if al is not None:
                return JsonResponse({"error": {"code": "allergy_conflict",
                                               "message": "patient allergy conflicts with %s" % drug_code,
                                               "details": {"allergen_code": al[0], "allergen": al[1],
                                                           "severity": al[2], "drug_code": drug_code}}}, status=409)
            # R1 drug-drug interactions with existing medications of the same encounter
            cur.execute("SELECT DISTINCT drug_code FROM medication_orders WHERE encounter_id = %s", [e["id"]])
            existing = [x[0] for x in cur.fetchall()]
            warnings = []
            for other in existing:
                cur.execute("SELECT drug_a, drug_b, severity, description FROM drug_interactions "
                            "WHERE (drug_a = %s AND drug_b = %s) OR (drug_a = %s AND drug_b = %s) ORDER BY id",
                            [drug_code, other, other, drug_code])
                for da, db, sev, desc in cur.fetchall():
                    if sev == "severe":
                        return JsonResponse({"error": {"code": "ddi_conflict", "message": "severe drug interaction",
                                                       "details": {"drug_a": da, "drug_b": db, "severity": sev, "description": desc}}}, status=409)
                    warnings.append({"drug_a": da, "drug_b": db, "severity": sev, "description": desc})
            cur.execute("INSERT INTO medication_orders (encounter_id, drug_code, drug_name, dosage_mg, frequency, route, days, status, created_at) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, 'active', %s) RETURNING id",
                        [e["id"], drug_code, drug_name, Decimal(str(dosage_mg)), frequency, route, days, _now()])
            mid = int(cur.fetchone()[0])
    m = {"drug_code": drug_code, "drug_name": drug_name, "dosage_mg": Decimal(str(dosage_mg)), "frequency": frequency,
         "route": route, "days": days, "status": "active"}
    resp = {"medication": _med_item(m)}
    if warnings:
        resp["warnings"] = warnings
    return JsonResponse(resp, status=201)


def encounter_laborders(request, encounter_no):
    if request.method != "POST":
        return _err("method_not_allowed", "POST only", 405)
    with connection.cursor() as cur:
        e = _get_encounter(cur, encounter_no)
    if e is None:
        return _err("not_found", "encounter not found", 404)
    if e["status"] == "finalized":
        return _err("encounter_finalized", "encounter is finalized and immutable", 409)
    body = _body(request)
    if body is None:
        return _err("invalid_parameter", "body")
    test_code = str(body.get("test_code") or "").strip()
    test_name = str(body.get("test_name") or "").strip()
    if not test_code or len(test_code) > 24 or not test_name or len(test_name) > 80:
        return _err("invalid_parameter", "fields")
    with connection.cursor() as cur:
        cur.execute("SELECT status FROM encounters WHERE id = %s", [e["id"]])
        if cur.fetchone()[0] == "finalized":
            return _err("encounter_finalized", "encounter is finalized and immutable", 409)
        cur.execute("INSERT INTO lab_orders (encounter_id, test_code, test_name, status, ordered_at) VALUES (%s, %s, %s, 'ordered', %s) RETURNING id",
                    [e["id"], test_code, test_name, _now()])
        oid = int(cur.fetchone()[0])
    return JsonResponse({"lab_order": {"id": oid, "test_code": test_code, "test_name": test_name,
                                       "status": "ordered", "encounter_no": e["encounter_no"]}}, status=201)


def lab_result_create(request, lab_order_id):
    if request.method != "POST":
        return _err("method_not_allowed", "POST only", 405)
    with connection.cursor() as cur:
        cur.execute("SELECT o.id, o.encounter_id, e.patient_id, e.status FROM lab_orders o JOIN encounters e ON e.id = o.encounter_id WHERE o.id = %s", [lab_order_id])
        o = cur.fetchone()
    if o is None:
        return _err("not_found", "lab order not found", 404)
    if o[3] == "finalized":
        return _err("encounter_finalized", "encounter is finalized and immutable", 409)
    body = _body(request)
    if body is None:
        return _err("invalid_parameter", "body")
    try:
        value_num = float(body.get("value_num"))
        unit = str(body.get("unit") or "").strip()
        ref_low = body.get("ref_low")
        ref_high = body.get("ref_high")
        ref_low = Decimal(str(ref_low)) if ref_low not in (None, "") else None
        ref_high = Decimal(str(ref_high)) if ref_high not in (None, "") else None
    except Exception:
        return _err("invalid_parameter", "fields")
    if unit and len(unit) > 16:
        return _err("invalid_parameter", "fields")
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SELECT 1 FROM lab_results WHERE lab_order_id = %s", [o[0]])
            if cur.fetchone():
                return _err("result_exists", "result already recorded", 409)
            cur.execute("SELECT status FROM encounters WHERE id = %s", [o[1]])
            if cur.fetchone()[0] == "finalized":
                return _err("encounter_finalized", "encounter is finalized and immutable", 409)
            cur.execute("INSERT INTO lab_results (lab_order_id, encounter_id, patient_id, value_num, unit, ref_low, ref_high, stored_flag, result_at) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, 'N', %s) RETURNING id, result_at",
                        [o[0], o[1], o[2], Decimal(str(value_num)), unit, ref_low, ref_high, _now()])
            lid, result_at = cur.fetchone()
            cur.execute("UPDATE lab_orders SET status = 'resulted' WHERE id = %s", [o[0]])
    lr = {"id": int(lid), "value_num": Decimal(str(value_num)), "unit": unit, "ref_low": ref_low, "ref_high": ref_high,
          "stored_flag": "N", "result_at": result_at}
    return JsonResponse({"lab_result": {"id": lr["id"], "value_num": float(lr["value_num"]), "unit": lr["unit"],
                                        "ref_low": float(lr["ref_low"]) if lr["ref_low"] is not None else None,
                                        "ref_high": float(lr["ref_high"]) if lr["ref_high"] is not None else None,
                                        "flag": lr["stored_flag"], "abnormal": _abnormal(lr["value_num"], lr["ref_low"], lr["ref_high"]),
                                        "result_at": _naive_utc(lr["result_at"]).strftime("%Y-%m-%d %H:%M:%S")}}, status=201)


def labs_collection(request):
    if request.method != "GET":
        return _err("method_not_allowed", "GET only", 405)
    try:
        page = _parse_int(request.GET.get("page"), "page", 1, 1)
        page_size = _parse_int(request.GET.get("page_size"), "page_size", 20, 1, 100)
    except ValueError as e:
        return _err("invalid_parameter", str(e))
    encounter_no = request.GET.get("encounter_no")
    where, args = "", []
    with connection.cursor() as cur:
        if encounter_no:
            e = _get_encounter(cur, encounter_no)
            if e is None:
                return _err("not_found", "encounter not found", 404)
            where, args = " WHERE l.encounter_id = %s", [e["id"]]
        cur.execute("SELECT count(*) FROM lab_results l" + where, args)
        total = int(cur.fetchone()[0])
        cur.execute("SELECT l.id, l.lab_order_id, l.value_num, l.unit, l.ref_low, l.ref_high, l.stored_flag, l.result_at, o.test_code, o.test_name "
                    "FROM lab_results l JOIN lab_orders o ON o.id = l.lab_order_id" + where +
                    " ORDER BY l.id LIMIT %s OFFSET %s", args + [page_size, (page - 1) * page_size])
        rows = _rows(cur)
    return JsonResponse({"items": [_lab_item(r) for r in rows], "page": page, "page_size": page_size, "total": total})


def patient_allergies(request, mrn):
    with connection.cursor() as cur:
        p = _get_patient_by_mrn(cur, mrn)
    if p is None:
        return _err("not_found", "patient not found", 404)
    if request.method == "GET":
        with connection.cursor() as cur:
            cur.execute("SELECT allergen_code, allergen, reaction, severity, status FROM allergies WHERE patient_id = %s ORDER BY id", [p["id"]])
            rows = _rows(cur)
        return JsonResponse({"items": [{"allergen_code": a["allergen_code"], "allergen": a["allergen"], "reaction": a["reaction"],
                                        "severity": a["severity"], "status": a["status"]} for a in rows]})
    if request.method == "POST":
        body = _body(request)
        if body is None:
            return _err("invalid_parameter", "body")
        allergen_code = str(body.get("allergen_code") or "").strip()
        allergen = str(body.get("allergen") or "").strip()
        reaction = str(body.get("reaction") or "").strip()
        severity = str(body.get("severity") or "moderate").strip()
        if not allergen_code or len(allergen_code) > 24 or not allergen or len(allergen) > 80 or len(reaction) > 120 \
                or severity not in ("mild", "moderate", "severe"):
            return _err("invalid_parameter", "fields")
        with connection.cursor() as cur:
            cur.execute("INSERT INTO allergies (patient_id, allergen_code, allergen, reaction, severity, status) "
                        "VALUES (%s, %s, %s, %s, %s, 'active') RETURNING id", [p["id"], allergen_code, allergen, reaction, severity])
            aid = int(cur.fetchone()[0])
        return JsonResponse({"allergy": {"id": aid, "allergen_code": allergen_code, "allergen": allergen,
                                         "reaction": reaction, "severity": severity, "status": "active"}}, status=201)
    return _err("method_not_allowed", "GET or POST only", 405)


# ------------------------------------------------------------------ R2 interoperability
def fhir_patient(request, mrn):
    if request.method != "GET":
        return _err("method_not_allowed", "GET only", 405)
    with connection.cursor() as cur:
        p = _get_patient_by_mrn(cur, mrn)
    if p is None:
        return _err("not_found", "patient not found", 404)
    family = p["name"][0] if p["name"] else ""
    given = p["name"][1:] if len(p["name"]) > 1 else ""
    name_obj = {"family": family, "given": [given]} if given else {"family": family}
    return JsonResponse({
        "resourceType": "Patient",
        "id": p["mrn"],
        "meta": {"profile": [FHIR_PROFILE]},
        "identifier": [{"system": "http://clinicemr.test/fhir/mrn", "value": p["mrn"]}],
        "name": [name_obj],
        "gender": "male" if p["gender"] == "M" else "female",
        "birthDate": p["birth_date"].isoformat(),
        "telecom": [{"system": "phone", "value": p["phone"]}],
        "address": [{"text": p["address"]}],
    })


# ------------------------------------------------------------------ R3 compliance & audit
def encounter_finalize(request, encounter_no):
    if request.method != "POST":
        return _err("method_not_allowed", "POST only", 405)
    with transaction.atomic():
        with connection.cursor() as cur:
            e = _get_encounter(cur, encounter_no)
            if e is None:
                return _err("not_found", "encounter not found", 404)
            if e["status"] == "finalized":
                return _err("already_finalized", "encounter already finalized", 409)
            cur.execute("UPDATE encounters SET status = 'finalized' WHERE id = %s AND status <> 'finalized'", [e["id"]])
    return JsonResponse({"encounter_no": encounter_no, "status": "finalized"})


def audit_verify(request):
    if request.method != "GET":
        return _err("method_not_allowed", "GET only", 405)
    with connection.cursor() as cur:
        cur.execute("SELECT id, actor, action, patient_id, detail, prev_hash, entry_hash, created_at FROM audit_entries ORDER BY id")
        rows = cur.fetchall()
    prev = ""
    broken_at = None
    for idx, (eid, actor, action, patient_id, detail, prev_hash, entry_hash, created_at) in enumerate(rows):
        expect = _audit_chain_hash(prev, actor, action, patient_id, detail, eid, created_at)
        if broken_at is None and (prev_hash != prev or entry_hash != expect):
            broken_at = idx
        prev = entry_hash
    ok = broken_at is None
    return JsonResponse({"ok": ok, "entries": len(rows), "broken_at": broken_at, "chain": "valid" if ok else "broken"})
