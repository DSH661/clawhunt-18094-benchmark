#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ClinicEMR 确定性合成数据生成器（seed=20270101）。

全部数据 100% 合成：姓名由固定字表组合、证件号/手机号按合成规则生成、
地址为虚构街道，不含任何真实患者信息 / 隐私 / 凭证。
历史数据一致性：wave R0 落库的处方不违反过敏/严重相互作用规则（规则在 R1 才启用，
历史数据本身干净，保证 R1 启用后既有数据无需改动、零破坏）。
"""
import datetime
import random
from decimal import Decimal

SEED = 20270101
PATIENTS = 20000
ENCOUNTERS = 30000
DIAGNOSES = 36000
MEDICATIONS = 30000
LAB_ORDERS = 24000
LAB_RESULTS = 20000
ALLERGIES = 7000

SURNAMES = ["张", "李", "王", "刘", "陈", "杨", "黄", "赵", "吴", "周", "徐", "孙", "马", "朱", "胡", "郭", "何", "高", "林", "罗"]
GIVEN = ["伟", "芳", "娜", "敏", "静", "丽", "强", "磊", "军", "洋", "勇", "艳", "杰", "娟", "涛", "明", "超", "秀", "霞", "平",
         "刚", "桂", "英", "华", "玉", "萍", "红", "梅", "兰", "凤", "建国", "志强", "晓燕", "海燕", "文博", "子涵", "浩然", "欣怡", "雨桐", "梓萱"]
BLOOD_TYPES = ["A", "B", "O", "AB"]

DEPARTMENTS = ["内科", "外科", "儿科", "妇产科", "中医科", "全科"]
PROVIDERS = ["王大明", "李晓华", "张卫东", "刘慧敏", "陈志远", "赵丽娟", "孙国平", "周文静"]
ENCOUNTER_TYPES = ["outpatient", "outpatient", "outpatient", "emergency", "followup"]
COMPLAINTS = ["发热咳嗽", "头晕乏力", "腹痛腹泻", "关节疼痛", "胸闷气短", "皮肤瘙痒", "咽痛咽干", "失眠多梦", "食欲不振", "复诊取药"]

ICD = [("J06.900", "急性上呼吸道感染"), ("I10.x05", "原发性高血压"), ("E11.900", "2型糖尿病"), ("K29.700", "慢性胃炎"),
       ("M54.562", "腰痛"), ("N39.0", "尿路感染"), ("J45.900", "支气管哮喘"), ("E78.5", "高脂血症"),
       ("H25.9", "老年性白内障"), ("R51", "头痛")]

# (drug_code, drug_name, 所属过敏类别; None 表示无类别)
DRUGS = [("AMOX-500", "阿莫西林胶囊", "PENICILLIN"), ("AMP-250", "氨苄西林片", "PENICILLIN"), ("SULF-TMP", "复方磺胺甲噁唑片", "SULFA"),
         ("ASA-100", "阿司匹林肠溶片", "ASPIRIN"), ("WARF-2.5", "华法林钠片", None), ("MET-500", "二甲双胍片", None),
         ("LIS-10", "赖诺普利片", None), ("CEF-250", "头孢克洛胶囊", "CEPHALOSPORIN"), ("IBU-400", "布洛芬片", None), ("SIM-20", "辛伐他汀片", None)]

ALLERGEN_CLASSES = [("PENICILLIN", "青霉素类"), ("SULFA", "磺胺类"), ("ASPIRIN", "阿司匹林"), ("CEPHALOSPORIN", "头孢类")]
ALLERGY_REACTIONS = ["皮疹瘙痒", "恶心呕吐", "呼吸困难", "过敏性休克", "腹泻"]
ALLERGY_SEVERITIES = ["mild", "moderate", "severe"]

DRUG_ALLERGY_MAP = [("PENICILLIN", "AMOX-500"), ("PENICILLIN", "AMP-250"), ("SULFA", "SULF-TMP"),
                    ("ASPIRIN", "ASA-100"), ("CEPHALOSPORIN", "CEF-250")]

DRUG_DOSE_LIMITS = [("AMOX-500", "3000.00"), ("AMP-250", "2000.00"), ("SULF-TMP", "1600.00"), ("ASA-100", "300.00"),
                    ("WARF-2.5", "10.00"), ("MET-500", "2000.00"), ("LIS-10", "40.00"), ("CEF-250", "1000.00"),
                    ("IBU-400", "1200.00"), ("SIM-20", "80.00")]

DRUG_INTERACTIONS = [
    ("WARF-2.5", "ASA-100", "severe", "华法林与阿司匹林联用显著增加出血风险"),
    ("WARF-2.5", "IBU-400", "severe", "华法林与布洛芬联用显著增加出血风险"),
    ("LIS-10", "IBU-400", "moderate", "布洛芬可能减弱赖诺普利的降压效果"),
    ("LIS-10", "SULF-TMP", "moderate", "磺胺类药物可能增强赖诺普利的高钾血症风险"),
    ("SIM-20", "CEF-250", "moderate", "头孢克洛可能增加辛伐他汀的肌病风险"),
    ("MET-500", "CEF-250", "moderate", "联合使用期间建议监测肾功能"),
]

LAB_TESTS = [("GLU", "空腹血糖", "mmol/L", "3.90", "6.10"), ("HGB", "血红蛋白", "g/L", "115.00", "150.00"),
             ("WBC", "白细胞计数", "10^9/L", "3.50", "9.50"), ("ALT", "谷丙转氨酶", "U/L", "7.00", "40.00"),
             ("CREA", "肌酐", "umol/L", "44.00", "133.00"), ("TC", "总胆固醇", "mmol/L", "2.80", "5.20")]

DRUG_BY_CODE = {d[0]: d for d in DRUGS}
ALLERGEN_BY_DRUG = {d[0]: d[2] for d in DRUGS if d[2]}
SEVERE_PAIRS = {frozenset((a, b)) for a, b, s, _ in DRUG_INTERACTIONS if s == "severe"}
LIMIT_BY_CODE = {c: Decimal(v) for c, v in DRUG_DOSE_LIMITS}

_CITY = ["朝阳区", "海淀区", "丰台区", "西城区", "东城区", "通州区", "昌平区", "大兴区"]
_STREET = ["人民路", "解放路", "建设路", "中山路", "和平街", "幸福街", "花园街", "文化路", "健康路", "团结路"]


def _rng(salt):
    return random.Random(SEED + salt)


def gen_patients(n):
    rng = _rng(7)
    rows = []
    base = datetime.datetime(2026, 1, 1)
    for i in range(1, n + 1):
        surname = SURNAMES[i % len(SURNAMES)]
        given = GIVEN[(i * 7 + 3) % len(GIVEN)]
        name = surname + given
        gender = "M" if i % 3 != 2 else "F"
        birth = datetime.date(1940 + (i * 13) % 81, (i % 12) + 1, (i % 28) + 1)
        id_no = "110101" + birth.strftime("%Y%m%d") + "%03d" % (i % 1000) + str(i % 10)
        phone = "1" + str(3 + (i % 7)) + "%09d" % ((i * 7919) % 1000000000)
        address = "%s%s%d号%d栋" % (_CITY[i % len(_CITY)], _STREET[(i // 3) % len(_STREET)], (i * 31) % 200 + 1, (i * 7) % 20 + 1)
        blood = BLOOD_TYPES[(i * 5) % 4]
        created = base + datetime.timedelta(minutes=i * 37)
        rows.append((i, "MRN%07d" % i, name, gender, birth, id_no, phone, address, blood, "active", created, created))
    return rows


def _encounter_salt(i):
    return 1000 + i


def gen_encounters(n, patients):
    rng = _rng(11)
    rows = []
    for i in range(1, n + 1):
        pid = 1 + (i * 2654435761) % patients
        year = 2024 + (i % 3)
        seq = i
        enc_no = "ENC%d-%06d" % (year, seq)
        etype = ENCOUNTER_TYPES[i % len(ENCOUNTER_TYPES)]
        dept = DEPARTMENTS[(i * 3) % len(DEPARTMENTS)]
        provider = PROVIDERS[(i * 5) % len(PROVIDERS)]
        complaint = COMPLAINTS[(i * 7) % len(COMPLAINTS)]
        occurred = datetime.date(year, (i % 12) + 1, (i % 28) + 1)
        created = datetime.datetime(2024, 1, 1) + datetime.timedelta(minutes=i * 19)
        rows.append((i, pid, enc_no, etype, dept, provider, complaint, occurred, "open", created))
    return rows


def gen_diagnoses(n, encounters, patients):
    rng = _rng(13)
    rows = []
    for i in range(1, n + 1):
        eid = 1 + (i * 40503) % encounters
        code, name = ICD[(i * 3) % len(ICD)]
        dtype = "primary" if i % 3 else "secondary"
        note = "" if i % 4 else "随访观察"
        rows.append((i, eid, code, name, dtype, note))
    return rows


def _patient_allergens(pid):
    """确定性返回患者 pid 的过敏类别集合（与 allergies 生成保持一致）：(pid*3 + j) % 11 == 0，j 为类别下标。"""
    return {ALLERGEN_CLASSES[j][0] for j in range(len(ALLERGEN_CLASSES)) if ((pid * 3 + j) % 11) == 0}


def gen_medications(n, encounters, patients):
    """历史处方：避开该患者的过敏类别药物与同就诊的严重相互作用对。"""
    rng = _rng(17)
    # encounter -> patient 映射（来自 encounter 生成规则）
    enc_patient = {i: 1 + (i * 2654435761) % patients for i in range(1, encounters + 1)}
    rows = []
    for i in range(1, n + 1):
        eid = 1 + (i * 65537) % encounters
        pid = enc_patient[eid]
        forbidden = {drug for (ac, drug) in DRUG_ALLERGY_MAP if ac in _patient_allergens(pid)}
        # 已在本就诊开出的药（同 eid 之前的行）
        prior = {r[2] for r in rows if r[1] == eid}
        candidates = []
        for code, name, cls in DRUGS:
            if code in forbidden:
                continue
            if any(frozenset((code, p)) in SEVERE_PAIRS for p in prior):
                continue
            candidates.append((code, name))
        if not candidates:
            candidates = [("MET-500", "二甲双胍片")]
        code, name = candidates[i % len(candidates)]
        dosage = Decimal("%s" % ((i * 7) % 500 + 1))
        freq = ["qd", "bid", "tid"][i % 3]
        route = ["po", "po", "po", "iv"][i % 4]
        days = (i % 14) + 1
        created = datetime.datetime(2024, 1, 1) + datetime.timedelta(minutes=i * 23)
        rows.append((i, eid, code, name, dosage, freq, route, days, "active", created))
    return rows


def gen_lab_orders(n, encounters):
    rng = _rng(19)
    rows = []
    for i in range(1, n + 1):
        eid = 1 + (i * 357913) % encounters
        code, name, unit, lo, hi = LAB_TESTS[i % len(LAB_TESTS)]
        status = "resulted" if i <= LAB_RESULTS else "ordered"
        ordered = datetime.datetime(2024, 1, 1) + datetime.timedelta(minutes=i * 29)
        rows.append((i, eid, code, name, status, ordered))
    return rows


def gen_lab_results(n, lab_orders, encounters, patients):
    """检验结果：80% 在参考区间附近，20% 偏出（确定性）。每 400 条把 stored_flag 相对参考区间翻转（遗留脏数据）。"""
    rng = _rng(23)
    enc_patient = {i: 1 + (i * 2654435761) % patients for i in range(1, encounters + 1)}
    lab_enc = {i: 1 + (i * 357913) % encounters for i in range(1, lab_orders + 1)}
    rows = []
    for i in range(1, n + 1):
        order_id = i  # 前 n 条 lab order 有结果
        eid = lab_enc[order_id]
        pid = enc_patient[eid]
        code, name, unit, lo_s, hi_s = LAB_TESTS[i % len(LAB_TESTS)]
        lo, hi = Decimal(lo_s), Decimal(hi_s)
        span = hi - lo
        case = i % 5
        if case == 0:
            value = hi + (span * Decimal("0.10") * (1 + (i % 3)))
        elif case == 4:
            value = lo - (span * Decimal("0.10") * (1 + (i % 3)))
        else:
            value = lo + span * Decimal("%d.%02d" % (0.1 + (i % 7) * 0.1, i % 100))
        value = value.quantize(Decimal("0.01"))
        computed = "H" if value > hi else ("L" if value < lo else "N")
        stored = computed
        if i % 400 == 0:  # 遗留脏数据：存储标志与参考区间不一致
            stored = {"H": "L", "L": "H", "N": "H"}[computed]
        result_at = datetime.datetime(2024, 1, 1) + datetime.timedelta(minutes=i * 29, hours=5)
        rows.append((i, order_id, eid, pid, value, unit, lo, hi, stored, result_at))
    return rows


def gen_allergies(n, patients):
    """约 1/7 的患者对某个过敏类别过敏（确定性）；每个过敏患者 1–2 条过敏记录。"""
    rng = _rng(29)
    rows = []
    rid = 1
    for pid in range(1, patients + 1):
        classes = sorted(_patient_allergens(pid))
        for j, ac in enumerate(classes):
            if rid > n:
                return rows
            allergen = dict(ALLERGEN_CLASSES)[ac]
            reaction = ALLERGY_REACTIONS[(pid + j) % len(ALLERGY_REACTIONS)]
            severity = ALLERGY_SEVERITIES[(pid + j) % len(ALLERGY_SEVERITIES)]
            rows.append((rid, pid, ac, allergen, reaction, severity, "active"))
            rid += 1
    return rows


def gen_reference_data():
    """drug_allergy_map / drug_interactions / drug_dose_limits 固定参考数据。"""
    dam = [(i + 1, a, d) for i, (a, d) in enumerate(DRUG_ALLERGY_MAP)]
    ddi = [(i + 1, a, b, s, desc) for i, (a, b, s, desc) in enumerate(DRUG_INTERACTIONS)]
    ddl = [(i + 1, c, Decimal(v)) for i, (c, v) in enumerate(DRUG_DOSE_LIMITS)]
    return dam, ddi, ddl
