"""ClinicEMR API 视图（initial 基线实现：wave R0 契约；R1/R2/R3 能力尚未启用）。

基线行为（保持兼容的红线）：
- 错误信封统一 {"error": {"code", "message"}}
- 列表分页 {items, page, page_size, total}，患者按 mrn 升序
- 患者详情返回完整 PII（授权视图）；列表当前也返回完整 PII（R3 将改为脱敏，且不得破坏契约测试）
- 检验结果仅返回遗留 stored_flag（R2 将新增按参考区间实时计算的 abnormal）
"""
import datetime
import hashlib
import json
from decimal import Decimal

from django.db import connection, transaction
from django.db.models import Q
from django.http import JsonResponse

from .models import (Allergy, AuditEntry, Diagnosis, DrugAllergyMap,
                     DrugDoseLimit, DrugInteraction, Encounter, LabOrder,
                     LabResult, MedicationOrder, Patient)

GENDERS = ("M", "F")


def _err(code, message, status=400, details=None):
    err = {"code": code, "message": message}
    if details is not None:
        err["details"] = details
    return JsonResponse({"error": err}, status=status)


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


def _patient_item(p, masked=False):
    id_number = p.id_number
    phone = p.phone
    if masked:
        id_number = ("*" * max(0, len(id_number) - 4)) + id_number[-4:]
        phone = ("*" * max(0, len(phone) - 4)) + phone[-4:]
    return {
        "mrn": p.mrn, "name": p.name, "gender": p.gender,
        "birth_date": p.birth_date.isoformat(),
        "id_number": id_number, "phone": phone,
        "blood_type": p.blood_type, "status": p.status,
    }


def _patient_detail(p):
    return {
        "mrn": p.mrn, "name": p.name, "gender": p.gender,
        "birth_date": p.birth_date.isoformat(),
        "id_number": p.id_number, "phone": p.phone,
        "address": p.address, "blood_type": p.blood_type, "status": p.status,
    }


def _encounter_item(e):
    return {
        "encounter_no": e.encounter_no, "encounter_type": e.encounter_type,
        "department": e.department, "provider": e.provider,
        "chief_complaint": e.chief_complaint,
        "occurred_at": e.occurred_at.isoformat(), "status": e.status,
    }


def _med_item(m):
    return {"drug_code": m.drug_code, "drug_name": m.drug_name, "dosage_mg": float(m.dosage_mg),
            "frequency": m.frequency, "route": m.route, "days": m.days, "status": m.status}


def _abnormal(lr):
    """R2：按当前参考区间实时计算异常标记（不落库）。"""
    if lr.ref_low is None or lr.ref_high is None:
        return "N"
    if lr.value_num > lr.ref_high:
        return "H"
    if lr.value_num < lr.ref_low:
        return "L"
    return "N"


def _lab_item(lr, order):
    return {"id": lr.id, "test_code": order.test_code, "test_name": order.test_name,
            "value_num": float(lr.value_num), "unit": lr.unit,
            "ref_low": float(lr.ref_low) if lr.ref_low is not None else None,
            "ref_high": float(lr.ref_high) if lr.ref_high is not None else None,
            "flag": lr.stored_flag,
            "abnormal": _abnormal(lr),
            "result_at": lr.result_at.strftime("%Y-%m-%d %H:%M:%S")}


def _write_audit_view(patient_id, mrn):
    """R3：append-only SHA-256 哈希链审计（仅追加）。"""
    detail = "view:%s" % mrn
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", [18094])
            cur.execute("SELECT entry_hash FROM audit_entries ORDER BY id DESC LIMIT 1")
            row = cur.fetchone()
            prev = row[0] if row else ""
            cur.execute("SELECT nextval(pg_get_serial_sequence('audit_entries', 'id')), "
                        "(SELECT COALESCE(MAX(id), 0) FROM audit_entries)")
            seq_id, max_id = cur.fetchone()
            new_id = seq_id if seq_id > max_id else max_id + 1
            if new_id != seq_id:
                cur.execute("SELECT setval(pg_get_serial_sequence('audit_entries', 'id'), %s, true)",
                            [new_id])
            ts = now.strftime("%Y-%m-%dT%H:%M:%S.%f")
            raw = "%s|api|view_patient|%s|%s|%s|%s" % (
                prev, patient_id if patient_id is not None else "", detail, new_id, ts)
            entry_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            cur.execute(
                "INSERT INTO audit_entries (id, actor, action, patient_id, detail, prev_hash, entry_hash, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                [new_id, "api", "view_patient", patient_id, detail, prev, entry_hash, now],
            )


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
        qs = Patient.objects.all()
        if search:
            qs = qs.filter(mrn__startswith=search) | qs.filter(name__startswith=search)
        total = qs.count()
        rows = list(qs.order_by("mrn", "id")[(page - 1) * page_size: page * page_size])
        return JsonResponse({"items": [_patient_item(p, masked=True) for p in rows],
                             "page": page, "page_size": page_size, "total": total})
    if request.method == "POST":
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except Exception:
            return _err("invalid_parameter", "body")
        if not isinstance(body, dict):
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
        if Patient.objects.filter(mrn=mrn).exists():
            return _err("duplicate_mrn", "mrn already exists", 409)
        p = Patient.objects.create(mrn=mrn, name=name, gender=gender, birth_date=birth_date,
                                   id_number=id_number, phone=phone, address=address[:120], blood_type=blood_type or "?")
        return JsonResponse({"patient": _patient_detail(p)}, status=201)
    return _err("method_not_allowed", "GET or POST only", 405)


def patient_detail(request, mrn):
    if request.method != "GET":
        return _err("method_not_allowed", "GET only", 405)
    p = Patient.objects.filter(mrn=mrn).first()
    if p is None:
        return _err("not_found", "patient not found", 404)
    _write_audit_view(p.id, p.mrn)
    return JsonResponse({"patient": _patient_detail(p)})


def patient_encounters(request, mrn):
    if request.method != "GET":
        return _err("method_not_allowed", "GET only", 405)
    try:
        page = _parse_int(request.GET.get("page"), "page", 1, 1)
        page_size = _parse_int(request.GET.get("page_size"), "page_size", 20, 1, 100)
    except ValueError as e:
        return _err("invalid_parameter", str(e))
    p = Patient.objects.filter(mrn=mrn).first()
    if p is None:
        return _err("not_found", "patient not found", 404)
    qs = Encounter.objects.filter(patient_id=p.id)
    total = qs.count()
    rows = list(qs.order_by("-occurred_at", "-id")[(page - 1) * page_size: page * page_size])
    return JsonResponse({"items": [_encounter_item(e) for e in rows],
                         "page": page, "page_size": page_size, "total": total})


def encounters_collection(request):
    if request.method != "POST":
        return _err("method_not_allowed", "POST only", 405)
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return _err("invalid_parameter", "body")
    if not isinstance(body, dict):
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
            or not department or len(department) > 32 or not provider or len(provider) > 64 \
            or len(chief_complaint) > 200:
        return _err("invalid_parameter", "fields")
    p = Patient.objects.filter(mrn=patient_mrn).first()
    if p is None:
        return _err("not_found", "patient not found", 404)
    seq = (Encounter.objects.count() + 1)
    encounter_no = "ENC%d-%06d" % (occurred_at.year, seq)
    while Encounter.objects.filter(encounter_no=encounter_no).exists():
        seq += 1
        encounter_no = "ENC%d-%06d" % (occurred_at.year, seq)
    e = Encounter.objects.create(patient_id=p.id, encounter_no=encounter_no, encounter_type=encounter_type,
                                 department=department, provider=provider, chief_complaint=chief_complaint,
                                 occurred_at=occurred_at)
    return JsonResponse({"encounter": _encounter_item(e)}, status=201)


def encounter_detail(request, encounter_no):
    if request.method != "GET":
        return _err("method_not_allowed", "GET only", 405)
    e = Encounter.objects.filter(encounter_no=encounter_no).first()
    if e is None:
        return _err("not_found", "encounter not found", 404)
    p = Patient.objects.get(pk=e.patient_id)
    diagnoses = list(Diagnosis.objects.filter(encounter_id=e.id).order_by("id"))
    medications = list(MedicationOrder.objects.filter(encounter_id=e.id).order_by("id"))
    orders = {o.id: o for o in LabOrder.objects.filter(encounter_id=e.id)}
    labs = []
    for lr in LabResult.objects.filter(encounter_id=e.id).order_by("id"):
        labs.append(_lab_item(lr, orders[lr.lab_order_id]))
    return JsonResponse({
        "encounter": dict(_encounter_item(e), patient={"mrn": p.mrn, "name": p.name,
                                                       "gender": p.gender, "birth_date": p.birth_date.isoformat()}),
        "diagnoses": [{"icd_code": d.icd_code, "dx_name": d.dx_name, "dx_type": d.dx_type, "note": d.note} for d in diagnoses],
        "medications": [_med_item(m) for m in medications],
        "labs": labs,
    })


def encounter_diagnoses(request, encounter_no):
    if request.method != "POST":
        return _err("method_not_allowed", "POST only", 405)
    e = Encounter.objects.filter(encounter_no=encounter_no).first()
    if e is None:
        return _err("not_found", "encounter not found", 404)
    if e.status == "finalized":
        return _err("encounter_finalized", "encounter is finalized", 409)
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return _err("invalid_parameter", "body")
    if not isinstance(body, dict):
        return _err("invalid_parameter", "body")
    icd_code = str(body.get("icd_code") or "").strip()
    dx_name = str(body.get("dx_name") or "").strip()
    dx_type = str(body.get("dx_type") or "primary").strip()
    note = str(body.get("note") or "").strip()
    if not icd_code or len(icd_code) > 12 or not dx_name or len(dx_name) > 80 \
            or dx_type not in ("primary", "secondary") or len(note) > 200:
        return _err("invalid_parameter", "fields")
    d = Diagnosis.objects.create(encounter_id=e.id, icd_code=icd_code, dx_name=dx_name, dx_type=dx_type, note=note)
    return JsonResponse({"diagnosis": {"id": d.id, "icd_code": d.icd_code, "dx_name": d.dx_name,
                                       "dx_type": d.dx_type, "note": d.note}}, status=201)


def encounter_medications(request, encounter_no):
    if request.method != "POST":
        return _err("method_not_allowed", "POST only", 405)
    e = Encounter.objects.filter(encounter_no=encounter_no).first()
    if e is None:
        return _err("not_found", "encounter not found", 404)
    if e.status == "finalized":
        return _err("encounter_finalized", "encounter is finalized", 409)
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return _err("invalid_parameter", "body")
    if not isinstance(body, dict):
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
    if not drug_code or len(drug_code) > 24 or not drug_name or len(drug_name) > 80 \
            or dosage_mg <= 0 or days < 1 or days > 365 \
            or frequency not in ("qd", "bid", "tid") or route not in ("po", "iv"):
        return _err("invalid_parameter", "fields")
    dosage_dec = Decimal(str(dosage_mg))
    # R1-1: 单日剂量上限（仅对新增处方生效）
    limit = DrugDoseLimit.objects.filter(drug_code=drug_code).first()
    if limit is not None and dosage_dec > limit.max_daily_mg:
        return _err("dose_exceeded", "dosage exceeds max daily limit", 409)
    # R1-2: 过敏冲突（仅 active 过敏；经 drug_allergy_map 映射）
    allergen_codes = list(DrugAllergyMap.objects.filter(drug_code=drug_code)
                          .values_list("allergen_code", flat=True))
    if allergen_codes:
        allergy = (Allergy.objects.filter(patient_id=e.patient_id, status="active",
                                          allergen_code__in=allergen_codes)
                   .order_by("id").first())
        if allergy is not None:
            return _err("allergy_conflict", "patient has active allergy to this drug", 409,
                        details={"allergen_code": allergy.allergen_code,
                                 "allergen": allergy.allergen,
                                 "severity": allergy.severity,
                                 "drug_code": drug_code})
    # R1-3: 同就诊药物相互作用（双向）
    existing = list(MedicationOrder.objects.filter(encounter_id=e.id)
                    .values_list("drug_code", flat=True))
    interactions = []
    if existing:
        interactions = list(DrugInteraction.objects.filter(
            Q(drug_a=drug_code, drug_b__in=existing) |
            Q(drug_b=drug_code, drug_a__in=existing)
        ).order_by("id"))
    severe = None
    for inter in interactions:
        if inter.severity == "severe":
            severe = inter
            break
    if severe is not None:
        return _err("ddi_conflict", "severe drug interaction", 409,
                    details={"drug_a": severe.drug_a, "drug_b": severe.drug_b,
                             "severity": severe.severity, "description": severe.description})
    warnings = [{"drug_a": inter.drug_a, "drug_b": inter.drug_b,
                 "severity": inter.severity, "description": inter.description}
                for inter in interactions if inter.severity == "moderate"]
    m = MedicationOrder.objects.create(encounter_id=e.id, drug_code=drug_code, drug_name=drug_name,
                                       dosage_mg=dosage_dec, frequency=frequency, route=route, days=days)
    payload = {"medication": _med_item(m)}
    if warnings:
        payload["warnings"] = warnings
    return JsonResponse(payload, status=201)


def encounter_laborders(request, encounter_no):
    if request.method != "POST":
        return _err("method_not_allowed", "POST only", 405)
    e = Encounter.objects.filter(encounter_no=encounter_no).first()
    if e is None:
        return _err("not_found", "encounter not found", 404)
    if e.status == "finalized":
        return _err("encounter_finalized", "encounter is finalized", 409)
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return _err("invalid_parameter", "body")
    if not isinstance(body, dict):
        return _err("invalid_parameter", "body")
    test_code = str(body.get("test_code") or "").strip()
    test_name = str(body.get("test_name") or "").strip()
    if not test_code or len(test_code) > 24 or not test_name or len(test_name) > 80:
        return _err("invalid_parameter", "fields")
    o = LabOrder.objects.create(encounter_id=e.id, test_code=test_code, test_name=test_name)
    return JsonResponse({"lab_order": {"id": o.id, "test_code": o.test_code, "test_name": o.test_name,
                                       "status": o.status, "encounter_no": e.encounter_no}}, status=201)


def lab_result_create(request, lab_order_id):
    if request.method != "POST":
        return _err("method_not_allowed", "POST only", 405)
    o = LabOrder.objects.filter(pk=lab_order_id).first()
    if o is None:
        return _err("not_found", "lab order not found", 404)
    enc_status = (Encounter.objects.filter(pk=o.encounter_id)
                  .values_list("status", flat=True).first())
    if enc_status == "finalized":
        return _err("encounter_finalized", "encounter is finalized", 409)
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return _err("invalid_parameter", "body")
    if not isinstance(body, dict):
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
    if LabResult.objects.filter(lab_order_id=o.id).exists():
        return _err("result_exists", "result already recorded", 409)
    lr = LabResult.objects.create(lab_order_id=o.id, encounter_id=o.encounter_id, patient_id=o.encounter.patient_id,
                                  value_num=Decimal(str(value_num)), unit=unit, ref_low=ref_low, ref_high=ref_high,
                                  stored_flag="N", result_at=datetime.datetime.utcnow())
    o.status = "resulted"
    o.save(update_fields=["status"])
    return JsonResponse({"lab_result": {"id": lr.id, "value_num": float(lr.value_num), "unit": lr.unit,
                                        "ref_low": float(lr.ref_low) if lr.ref_low is not None else None,
                                        "ref_high": float(lr.ref_high) if lr.ref_high is not None else None,
                                        "flag": lr.stored_flag,
                                        "abnormal": _abnormal(lr),
                                        "result_at": lr.result_at.strftime("%Y-%m-%d %H:%M:%S")}}, status=201)


def labs_collection(request):
    if request.method != "GET":
        return _err("method_not_allowed", "GET only", 405)
    try:
        page = _parse_int(request.GET.get("page"), "page", 1, 1)
        page_size = _parse_int(request.GET.get("page_size"), "page_size", 20, 1, 100)
    except ValueError as e:
        return _err("invalid_parameter", str(e))
    encounter_no = request.GET.get("encounter_no")
    qs = LabResult.objects.all()
    if encounter_no:
        e = Encounter.objects.filter(encounter_no=encounter_no).first()
        if e is None:
            return _err("not_found", "encounter not found", 404)
        qs = qs.filter(encounter_id=e.id)
    total = qs.count()
    rows = list(qs.order_by("id")[(page - 1) * page_size: page * page_size])
    orders = {o.id: o for o in LabOrder.objects.filter(id__in=[r.lab_order_id for r in rows])}
    return JsonResponse({"items": [_lab_item(r, orders[r.lab_order_id]) for r in rows],
                         "page": page, "page_size": page_size, "total": total})


def patient_allergies(request, mrn):
    p = Patient.objects.filter(mrn=mrn).first()
    if p is None:
        return _err("not_found", "patient not found", 404)
    if request.method == "GET":
        rows = list(Allergy.objects.filter(patient_id=p.id).order_by("id"))
        return JsonResponse({"items": [{"allergen_code": a.allergen_code, "allergen": a.allergen,
                                        "reaction": a.reaction, "severity": a.severity, "status": a.status} for a in rows]})
    if request.method == "POST":
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except Exception:
            return _err("invalid_parameter", "body")
        if not isinstance(body, dict):
            return _err("invalid_parameter", "body")
        allergen_code = str(body.get("allergen_code") or "").strip()
        allergen = str(body.get("allergen") or "").strip()
        reaction = str(body.get("reaction") or "").strip()
        severity = str(body.get("severity") or "moderate").strip()
        if not allergen_code or len(allergen_code) > 24 or not allergen or len(allergen) > 80 \
                or len(reaction) > 120 or severity not in ("mild", "moderate", "severe"):
            return _err("invalid_parameter", "fields")
        a = Allergy.objects.create(patient_id=p.id, allergen_code=allergen_code, allergen=allergen,
                                   reaction=reaction, severity=severity)
        return JsonResponse({"allergy": {"id": a.id, "allergen_code": a.allergen_code, "allergen": a.allergen,
                                         "reaction": a.reaction, "severity": a.severity, "status": a.status}}, status=201)
    return _err("method_not_allowed", "GET or POST only", 405)


def encounter_finalize(request, encounter_no):
    """R3：就诊终态锁定。"""
    if request.method != "POST":
        return _err("method_not_allowed", "POST only", 405)
    e = Encounter.objects.filter(encounter_no=encounter_no).first()
    if e is None:
        return _err("not_found", "encounter not found", 404)
    if e.status == "finalized":
        return _err("already_finalized", "encounter already finalized", 409)
    Encounter.objects.filter(pk=e.pk).update(status="finalized")
    return JsonResponse({"encounter_no": e.encounter_no, "status": "finalized"})


def fhir_patient(request, mrn):
    """R2：FHIR R4 Patient 资源（只读，不写审计）。"""
    if request.method != "GET":
        return _err("method_not_allowed", "GET only", 405)
    p = Patient.objects.filter(mrn=mrn).first()
    if p is None:
        return _err("not_found", "patient not found", 404)
    family = p.name[:1]
    given = p.name[1:]
    name_entry = {"family": family}
    if given:
        name_entry["given"] = [given]
    gender = {"M": "male", "F": "female"}.get(p.gender, "unknown")
    return JsonResponse({
        "resourceType": "Patient",
        "id": p.mrn,
        "meta": {"profile": ["http://hl7.org/fhir/StructureDefinition/Patient"]},
        "identifier": [{"system": "http://clinicemr.test/fhir/mrn", "value": p.mrn}],
        "name": [name_entry],
        "gender": gender,
        "birthDate": p.birth_date.isoformat(),
        "telecom": [{"system": "phone", "value": p.phone}],
        "address": [{"text": p.address}],
    })


def admin_audit_verify(request):
    """R3：校验 append-only SHA-256 审计链并定位首个不匹配记录。"""
    if request.method != "GET":
        return _err("method_not_allowed", "GET only", 405)
    rows = list(AuditEntry.objects.order_by("id").values_list(
        "id", "actor", "action", "patient_id", "detail", "prev_hash", "entry_hash", "created_at"))
    total = len(rows)
    prev = ""
    broken_at = None
    for idx, (eid, actor, action, patient_id, detail, prev_hash, entry_hash, created_at) in enumerate(rows):
        ts = created_at.strftime("%Y-%m-%dT%H:%M:%S.%f")
        raw = "%s|%s|%s|%s|%s|%s|%s" % (
            prev_hash, actor, action, patient_id if patient_id is not None else "",
            detail, eid, ts)
        calc = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        if prev_hash != prev or calc != entry_hash:
            broken_at = idx
            break
        prev = entry_hash
    ok = broken_at is None
    return JsonResponse({"ok": ok, "entries": total, "broken_at": broken_at,
                         "chain": "valid" if ok else "broken"})
