#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Independent black-box verifier for ClawHunt #18094 — ClinicEMR multi-round evolution (62 checks, 6 groups).

Groups:
  G  (12) baseline wave-R0 contract & seeded data integrity (golden table digests)
  R  (12) R1 prescription safety (allergy map / severe+moderate DDI / dose limit / new-only)
  I  (12) R2 interoperability (FHIR R4 Patient / read-time abnormal lab flags / legacy flag kept)
  A  (14) R3 compliance & audit (finalize lock / append-only hash-chain audit / PII masking)
  C  ( 6) indexes, EXPLAIN plans, additive schema, latency SLO, bulk audit scale, runtime index usage
  S  ( 6) smoke/security: legacy tests, frozen goldens, manage checks, error envelopes, no debug leak

Usage:
    python verifier/run_verifier.py --target solution/reference --out verifier/report.json
    python verifier/run_verifier.py --target task/initial       --out verifier/starter-report.json
Env:
    EMR_DB_HOST (127.0.0.1) EMR_DB_PORT (54330) EMR_DB_USER (postgres) EMR_DB_PASSWORD ('')
The verifier never imports target code: it copies the target workspace to a temp dir, creates a throw-away
PostgreSQL database, runs `manage.py migrate`, `scripts/seed.py`, starts the target's own `runserver`, and
checks only through HTTP, its own psycopg connection, and PostgreSQL catalogs/EXPLAIN.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import psycopg

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import oracle  # noqa: E402

POLICY = oracle.POLICY
PY = sys.executable
JUNK = ("__pycache__", "*.pyc", "*.pyo", ".pytest_cache", ".git", ".work", "media", "node_modules")

GROUP_COUNTS = {"G": 12, "R": 12, "I": 12, "A": 14, "C": 6, "S": 6}
EXPECTED_IDS = ([f"G{i:02d}" for i in range(1, 13)] + [f"R{i:02d}" for i in range(1, 13)] +
                [f"I{i:02d}" for i in range(1, 13)] + [f"A{i:02d}" for i in range(1, 15)] +
                [f"C{i:02d}" for i in range(1, 7)] + [f"S{i:02d}" for i in range(1, 7)])


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def pct(vals, p):
    if not vals:
        return None
    s = sorted(vals)
    k = min(len(s) - 1, int(round((p / 100.0) * (len(s) - 1))))
    return round(s[k], 2)


def http(method, url, body=None, timeout=30):
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        if isinstance(body, bytes):
            data = body
        elif isinstance(body, str):
            data = body.encode("utf-8")
        else:
            data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            ms = (time.perf_counter() - t0) * 1000.0
            try:
                return r.status, json.loads(raw.decode("utf-8")), ms, r.headers.get("Content-Type", ""), raw
            except Exception:
                return r.status, raw.decode("utf-8", "replace"), ms, r.headers.get("Content-Type", ""), raw
    except urllib.error.HTTPError as e:
        raw = e.read()
        ms = (time.perf_counter() - t0) * 1000.0
        try:
            return e.code, json.loads(raw.decode("utf-8")), ms, e.headers.get("Content-Type", ""), raw
        except Exception:
            return e.code, raw.decode("utf-8", "replace"), ms, e.headers.get("Content-Type", ""), raw
    except Exception as e:
        return 0, {"transport_error": str(e)[:200]}, (time.perf_counter() - t0) * 1000.0, "", b""


def measure(url, samples=15, warm=3, method="GET", body=None, expect=200):
    for _ in range(warm):
        http(method, url, body)
    lat, errs = [], 0
    for _ in range(samples):
        st, _b, ms, _ct, _raw = http(method, url, body)
        lat.append(ms)
        if st != expect:
            errs += 1
    return {"p50_ms": pct(lat, 50), "p95_ms": pct(lat, 95), "max_ms": round(max(lat), 2) if lat else None,
            "errors": errs, "samples": len(lat)}


def walk_plan(node, out):
    if isinstance(node, dict):
        if "Node Type" in node:
            out.append(node)
        for v in node.values():
            walk_plan(v, out)
    elif isinstance(node, list):
        for v in node:
            walk_plan(v, out)


def explain(cur, sql, params=None):
    cur.execute("EXPLAIN (FORMAT JSON) " + sql, params or [])
    row = cur.fetchone()
    plan = row[0]
    if isinstance(plan, str):
        plan = json.loads(plan)
    nodes = []
    walk_plan(plan, nodes)
    return nodes


def seq_on(nodes, tables):
    for n in nodes:
        if n.get("Node Type") == "Seq Scan" and n.get("Relation Name") in tables:
            return n.get("Relation Name")
    return None


def uses_index(nodes):
    return any(("Index" in str(n.get("Node Type", "")) or n.get("Node Type") == "Bitmap Heap Scan") for n in nodes)


class Verifier:
    def __init__(self, target):
        self.target = Path(target).resolve()
        self.host = os.environ.get("EMR_DB_HOST", "127.0.0.1")
        self.port = os.environ.get("EMR_DB_PORT", "54330")
        self.user = os.environ.get("EMR_DB_USER", "postgres")
        self.password = os.environ.get("EMR_DB_PASSWORD", "")
        self.db = "emr_v18094_%d_%d" % (os.getpid(), random.randint(1000, 9999))
        self.tmp = None
        self.ws = None
        self.proc = None
        self.srv_log = None
        self.base = None
        self.checks = []
        self.conn = None
        self.fx = {}
        self.seq = 0
        self.seed_secs = None

    # ---------------- infrastructure ----------------
    def add(self, cid, group, title, ok, evidence=""):
        self.checks.append({"id": cid, "group": group, "title": title, "ok": bool(ok), "evidence": str(evidence)[:360]})

    def ck(self, cid, group, title, fn):
        try:
            ok, ev = fn()
        except Exception as e:
            ok, ev = False, "exception: %s: %s" % (type(e).__name__, str(e)[:220])
        self.add(cid, group, title, ok, ev)

    def env(self):
        e = dict(os.environ)
        e.update({
            "PYTHONUTF8": "1", "EMR_DB_HOST": self.host, "EMR_DB_PORT": str(self.port), "EMR_DB_USER": self.user,
            "EMR_DB_PASSWORD": self.password, "EMR_DB_NAME": self.db,
            "EMR_SECRET_KEY": "verifier-only-secret-key-not-for-production-0123456789",
            "EMR_DEBUG": "0",
        })
        return e

    def run(self, cmd, cwd=None, timeout=300, env=None):
        return subprocess.run(cmd, cwd=str(cwd or self.ws), env=env or self.env(), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)

    def admin_conn(self):
        dsn = "host=%s port=%s user=%s dbname=postgres" % (self.host, self.port, self.user)
        if self.password:
            dsn += " password=" + self.password
        return psycopg.connect(dsn, autocommit=True, connect_timeout=8)

    def dsn(self):
        s = "host=%s port=%s user=%s dbname=%s" % (self.host, self.port, self.user, self.db)
        if self.password:
            s += " password=" + self.password
        return s

    def setup(self):
        with self.admin_conn() as ac, ac.cursor() as cur:
            cur.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % self.db)
            cur.execute("CREATE DATABASE %s" % self.db)
        self.tmp = tempfile.mkdtemp(prefix="emr_v18094_")
        self.ws = os.path.join(self.tmp, "ws")
        shutil.copytree(str(self.target), self.ws, ignore=shutil.ignore_patterns(*JUNK))
        r = self.run([PY, "-X", "utf8", "manage.py", "migrate", "--noinput"], timeout=300)
        if r.returncode != 0:
            raise RuntimeError("migrate failed rc=%s: %s" % (r.returncode, (r.stderr or r.stdout)[-400:]))
        t0 = time.time()
        r = self.run([PY, "-X", "utf8", "scripts/seed.py"], timeout=900)
        if r.returncode != 0:
            raise RuntimeError("seed failed rc=%s: %s" % (r.returncode, (r.stderr or r.stdout)[-400:]))
        self.seed_secs = round(time.time() - t0, 1)
        port_http = free_port()
        self.base = "http://127.0.0.1:%d" % port_http
        self.srv_log = open(os.path.join(self.tmp, "server.log"), "wb")
        self.proc = subprocess.Popen([PY, "-X", "utf8", "manage.py", "runserver", "127.0.0.1:%d" % port_http, "--noreload"],
                                     cwd=self.ws, env=self.env(), stdout=self.srv_log, stderr=subprocess.STDOUT)
        ok = False
        for _ in range(100):
            st, _, _, _, _ = http("GET", self.base + "/api/healthz", timeout=2)
            if st == 200:
                ok = True
                break
            time.sleep(0.3)
        if not ok:
            raise RuntimeError("runserver did not become ready")
        self.conn = psycopg.connect(self.dsn(), autocommit=True, connect_timeout=8)
        with self.conn.cursor() as cur:
            cur.execute("SET TIME ZONE 'UTC'")
            self.fx = oracle.pick_fixtures(cur)

    def teardown(self):
        try:
            if self.conn:
                self.conn.close()
        except Exception:
            pass
        try:
            if self.proc:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except Exception:
                    self.proc.kill()
        except Exception:
            pass
        try:
            if self.srv_log:
                self.srv_log.close()
        except Exception:
            pass
        try:
            with self.admin_conn() as ac, ac.cursor() as cur:
                cur.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % self.db)
        except Exception:
            pass
        if os.environ.get("EMR_VERIFY_KEEP"):
            return
        try:
            shutil.rmtree(self.tmp, ignore_errors=True)
        except Exception:
            pass

    # ---------------- helpers ----------------
    def req(self, method, path, body=None, timeout=30):
        return http(method, self.base + path, body, timeout=timeout)

    def getj(self, path, timeout=30):
        return self.req("GET", path, timeout=timeout)

    def postj(self, path, body=None, timeout=30):
        return self.req("POST", path, {} if body is None else body, timeout=timeout)

    def q1(self, sql, params=None):
        with self.conn.cursor() as cur:
            cur.execute(sql, params or [])
            return cur.fetchone()

    def qa(self, sql, params=None):
        with self.conn.cursor() as cur:
            cur.execute(sql, params or [])
            return cur.fetchall()

    def ex(self, sql, params=None):
        with self.conn.cursor() as cur:
            cur.execute(sql, params or [])
            return cur.rowcount

    def mk_patient(self, tag, name="测试患者", gender="M", birth="1990-01-01", address="测试路1号", blood_type="A"):
        self.seq += 1
        mrn = "V%s" % tag
        idn = "110101" + birth.replace("-", "") + "%04d" % (self.seq % 10000)
        phone = "139" + "%08d" % (self.seq % 100000000)
        st, b, _ms, _ct, _raw = self.postj("/api/patients", {
            "mrn": mrn, "name": name, "gender": gender, "birth_date": birth,
            "id_number": idn, "phone": phone, "address": address, "blood_type": blood_type})
        if st != 201 or not isinstance(b, dict) or "patient" not in b:
            raise RuntimeError("mk_patient %s failed: %s %s" % (mrn, st, str(b)[:160]))
        pid = int(self.q1("SELECT id FROM patients WHERE mrn = %s", [mrn])[0])
        return {"id": pid, "mrn": mrn, "name": name, "gender": gender, "birth_date": birth,
                "id_number": idn, "phone": phone, "address": address, "blood_type": blood_type}

    def mk_encounter(self, mrn, occurred="2026-11-01", dept="内科", provider="王大明", complaint="发热咳嗽"):
        st, b, _ms, _ct, _raw = self.postj("/api/encounters", {
            "patient_mrn": mrn, "encounter_type": "outpatient", "department": dept,
            "provider": provider, "chief_complaint": complaint, "occurred_at": occurred})
        if st != 201 or not isinstance(b, dict) or "encounter" not in b:
            raise RuntimeError("mk_encounter %s failed: %s %s" % (mrn, st, str(b)[:160]))
        return b["encounter"]["encounter_no"]

    def add_allergy(self, mrn, code="PENICILLIN", name="青霉素类", reaction="皮疹", severity="severe"):
        st, b, _ms, _ct, _raw = self.postj("/api/patients/%s/allergies" % mrn, {
            "allergen_code": code, "allergen": name, "reaction": reaction, "severity": severity})
        return st, b

    def post_med(self, enc, code, name, dosage, freq="qd", route="po", days=3):
        st, b, _ms, _ct, _raw = self.postj("/api/encounters/%s/medications" % enc, {
            "drug_code": code, "drug_name": name, "dosage_mg": dosage, "frequency": freq,
            "route": route, "days": days})
        return st, b

    def med_count(self, enc):
        return int(self.q1("SELECT count(*) FROM medication_orders m JOIN encounters e ON e.id = m.encounter_id "
                           "WHERE e.encounter_no = %s", [enc])[0])

    def audit_rows(self):
        return self.qa("SELECT id, actor, action, patient_id, detail, prev_hash, entry_hash, created_at "
                       "FROM audit_entries ORDER BY id")

    def audit_count(self):
        return int(self.q1("SELECT count(*) FROM audit_entries")[0])

    def enc_no_of_lab(self, lab_id):
        r = self.q1("SELECT e.encounter_no FROM lab_results l JOIN encounters e ON e.id = l.encounter_id WHERE l.id = %s", [lab_id])
        return r[0] if r else None

    # ================================================================ G: baseline contract
    def group_G(self):
        # G01/G02 MUST run before any API write (they certify the untouched freshly seeded data)
        def g01():
            bad = {}
            for t, exp in oracle.BASELINE_COUNTS.items():
                n = int(self.q1("SELECT count(*) FROM %s" % t)[0])
                if n != exp:
                    bad[t] = "%d!=%d" % (n, exp)
            return not bad, "seeded counts exact (%d tables)%s" % (len(oracle.BASELINE_COUNTS), "" if not bad else " bad=" + str(bad))
        self.ck("G01", "G", "Seeded row counts exact (20k patients / 30k encounters / 36k dx / 30k meds / 24k lab orders / 20k results / 7k allergies / ref data)", g01)

        def g02():
            bad = []
            with self.conn.cursor() as cur:
                for t, exp in oracle.TABLE_DIGESTS.items():
                    d, n = oracle.table_digest(cur, t)
                    if d != exp:
                        bad.append("%s(n=%d,sha=%s)" % (t, n, d[:10]))
            return not bad, "10 seeded tables + empty audit_entries match golden sha256 digests; mismatched=%s" % bad[:4]
        self.ck("G02", "G", "Golden digests: seeded tables byte-identical to deterministic seed (existing data untouched by migrations/solution)", g02)

        def g03():
            st, b, _ms, ct, _raw = self.getj("/api/healthz")
            st2, b2, _ms, ct2, _raw2 = self.postj("/api/healthz", {})
            ok = (st == 200 and b == {"status": "ok"} and "application/json" in (ct or "")
                  and st2 == 405 and b2.get("error", {}).get("code") == "method_not_allowed")
            return ok, "GET=%s body=%s POST=%s code=%s" % (st, b, st2, (b2.get("error") or {}).get("code"))
        self.ck("G03", "G", "healthz GET 200 {status:ok} JSON; POST /api/healthz 405 method_not_allowed", g03)

        def g04():
            p = self.mk_patient("G04P", name="契约患者", gender="F", birth="1985-06-15", address="契约路1号", blood_type="B")
            st, b, _ms, _ct, _raw = self.getj("/api/patients/" + p["mrn"])
            pt = b.get("patient", {}) if isinstance(b, dict) else {}
            want = {"mrn": p["mrn"], "name": "契约患者", "gender": "F", "birth_date": "1985-06-15",
                    "id_number": p["id_number"], "phone": p["phone"], "address": "契约路1号", "blood_type": "B", "status": "active"}
            ok = st == 200 and all(pt.get(k) == v for k, v in want.items()) and set(pt.keys()) == set(want.keys())
            return ok, "detail status=%s keys=%s" % (st, sorted(pt.keys()))
        self.ck("G04", "G", "Patient create + detail roundtrip returns full PII and exact 9-field contract", g04)

        def g05():
            p = self.mk_patient("G05P")
            st1, b1, _ms, _ct, _raw = self.postj("/api/patients", {
                "mrn": p["mrn"], "name": "重复", "gender": "F", "birth_date": "1990-01-01",
                "id_number": "110101199001010099", "phone": "13900000099"})
            st2, b2, _ms, _ct, _raw = self.postj("/api/patients", {
                "mrn": "V18BAD1", "name": "坏数据", "gender": "X", "birth_date": "not-a-date",
                "id_number": "123", "phone": "abc"})
            st3, b3, _ms, _ct, _raw = self.req("POST", "/api/patients", "{not json")
            ok = (st1 == 409 and b1.get("error", {}).get("code") == "duplicate_mrn"
                  and st2 == 400 and b2.get("error", {}).get("code") == "invalid_parameter"
                  and st3 == 400 and b3.get("error", {}).get("code") == "invalid_parameter")
            return ok, "dup=%s/%s invalid=%s/%s badjson=%s/%s" % (st1, b1.get("error", {}).get("code"), st2, b2.get("error", {}).get("code"), st3, b3.get("error", {}).get("code"))
        self.ck("G05", "G", "Patient validation: duplicate mrn 409 duplicate_mrn; bad fields 400 invalid_parameter; malformed JSON 400", g05)

        def g06():
            for i in range(5):
                self.mk_patient("G06P%d" % i, name="分页患者%d" % i)
            ok = True
            details = []
            for page, ps in ((1, 20), (2, 20), (3, 7)):
                st, b, _ms, _ct, _raw = self.getj("/api/patients?page=%d&page_size=%d" % (page, ps))
                rows = self.qa("SELECT mrn, name, gender, birth_date, blood_type, status FROM patients ORDER BY mrn, id LIMIT %s OFFSET %s",
                               [ps, (page - 1) * ps])
                total = int(self.q1("SELECT count(*) FROM patients")[0])
                exp_items = [{"mrn": r[0], "name": r[1], "gender": r[2], "birth_date": r[3].isoformat(), "blood_type": r[4], "status": r[5]} for r in rows]
                got_items = [{k: it.get(k) for k in ("mrn", "name", "gender", "birth_date", "blood_type", "status")} for it in b.get("items", [])]
                same = (st == 200 and b.get("total") == total and b.get("page") == page and b.get("page_size") == ps and got_items == exp_items)
                ok = ok and same
                details.append("p%d/%d:%s" % (page, ps, "ok" if same else "diff"))
            return ok, "pagination/order by mrn matches SQL oracle: " + " ".join(details)
        self.ck("G06", "G", "Patient list pagination {items,page,page_size,total}, order by (mrn,id) matches SQL oracle", g06)

        def g07():
            st1, b1, _ms, _ct, _raw = self.getj("/api/patients/NOPE99")
            st2, b2, _ms, _ct, _raw = self.getj("/api/encounters/NOPE99")
            st3, b3, _ms, _ct, _raw = self.getj("/api/unknown-route")
            st4, b4, _ms, _ct, _raw = self.req("DELETE", "/api/patients")
            st5, b5, _ms, ct5, raw5 = self.getj("/api/ops/boom")
            leak = isinstance(b5, str) and ("Traceback" in b5 or "DEBUG = True" in b5 or "Exception Value" in b5)
            codes = [((b.get("error") or {}).get("code") if isinstance(b, dict) else None) for b in (b1, b2, b3, b4, b5)]
            ok = (st1 == 404 and st2 == 404 and st3 == 404 and st4 == 405 and st5 == 500
                  and codes == ["not_found", "not_found", "not_found", "method_not_allowed", "internal_error"]
                  and not leak and "application/json" in (ct5 or ""))
            return ok, "status=%s codes=%s leak=%s" % ([st1, st2, st3, st4, st5], codes, leak)
        self.ck("G07", "G", "Error envelopes: 404 patient/encounter/route not_found; 405 method_not_allowed; 500 internal_error JSON without traceback", g07)

        def g08():
            p = self.mk_patient("G08P", name="就诊患者")
            enc = self.mk_encounter(p["mrn"])
            st, b, _ms, _ct, _raw = self.getj("/api/encounters/" + enc)
            e = b.get("encounter", {}) if isinstance(b, dict) else {}
            ok = (st == 200 and e.get("encounter_no") == enc and e.get("department") == "内科" and e.get("status") == "open"
                  and e.get("patient", {}).get("mrn") == p["mrn"] and b.get("diagnoses") == [] and b.get("medications") == [] and b.get("labs") == []
                  and enc.startswith("ENC2026-"))
            st2, b2, _ms, _ct, _raw = self.postj("/api/encounters", {"patient_mrn": "NOPE99", "encounter_type": "outpatient", "department": "内科", "provider": "王大明", "occurred_at": "2026-11-01"})
            st3, b3, _ms, _ct, _raw = self.postj("/api/encounters", {"patient_mrn": p["mrn"], "encounter_type": "outpatient", "department": "内科", "provider": "王大明", "occurred_at": "2026-13-40"})
            ok = ok and st2 == 404 and st3 == 400
            return ok, "enc=%s detail=%s unknown_patient=%s bad_date=%s" % (enc, st, st2, st3)
        self.ck("G08", "G", "Encounter create -> 201 ENC<year>-seq open; detail roundtrip with empty lists; unknown patient 404; bad date 400", g08)

        def g09():
            p = self.mk_patient("G09P")
            enc = self.mk_encounter(p["mrn"])
            st, b, _ms, _ct, _raw = self.postj("/api/encounters/%s/diagnoses" % enc, {"icd_code": "J06.900", "dx_name": "急性上呼吸道感染", "dx_type": "primary", "note": ""})
            d = b.get("diagnosis", {}) if isinstance(b, dict) else {}
            st2, b2, _ms, _ct, _raw = self.getj("/api/encounters/" + enc)
            st3, b3, _ms, _ct, _raw = self.postj("/api/encounters/%s/diagnoses" % enc, {"icd_code": "", "dx_name": "", "dx_type": "weird"})
            st4, b4, _ms, _ct, _raw = self.postj("/api/encounters/NOPE99/diagnoses", {"icd_code": "J06.900", "dx_name": "x"})
            diags = b2.get("diagnoses", []) if isinstance(b2, dict) else []
            ok = (st == 201 and d.get("icd_code") == "J06.900" and d.get("dx_type") == "primary" and st2 == 200
                  and len(diags) == 1 and diags[0].get("dx_name") == "急性上呼吸道感染" and st3 == 400 and st4 == 404)
            return ok, "add=%s list=%d invalid=%s unknown=%s" % (st, len(diags), st3, st4)
        self.ck("G09", "G", "Diagnosis add 201 + read back in encounter detail; invalid 400; unknown encounter 404", g09)

        def g10():
            p = self.mk_patient("G10P")
            enc = self.mk_encounter(p["mrn"])
            st, b = self.post_med(enc, "MET-500", "二甲双胍片", 500, freq="bid", days=7)
            m = b.get("medication", {}) if isinstance(b, dict) else {}
            st2, b2 = self.post_med(enc, "MET-500", "二甲双胍片", 0, freq="bid", days=7)
            st3, b3 = self.post_med(enc, "MET-500", "二甲双胍片", 500, freq="q8h", days=7)
            st4, b4 = self.post_med("NOPE99", "MET-500", "二甲双胍片", 500)
            st5, b5, _ms, _ct, _raw = self.getj("/api/encounters/" + enc)
            meds = b5.get("medications", []) if isinstance(b5, dict) else []
            ok = (st == 201 and m.get("drug_code") == "MET-500" and m.get("dosage_mg") == 500.0 and m.get("status") == "active"
                  and st2 == 400 and st3 == 400 and st4 == 404 and st5 == 200 and len(meds) == 1 and meds[0].get("dosage_mg") == 500.0)
            return ok, "add=%s invalid_dose=%s invalid_freq=%s unknown=%s listed=%d" % (st, st2, st3, st4, len(meds))
        self.ck("G10", "G", "Medication basic flow (MET-500 500mg bid -> 201, read back) + validation 400 + unknown encounter 404", g10)

        def g11():
            p = self.mk_patient("G11P")
            enc = self.mk_encounter(p["mrn"])
            st, b, _ms, _ct, _raw = self.postj("/api/encounters/%s/laborders" % enc, {"test_code": "GLU", "test_name": "空腹血糖"})
            oid = (b.get("lab_order") or {}).get("id") if isinstance(b, dict) else None
            payload = {"value_num": 5.2, "unit": "mmol/L", "ref_low": 3.9, "ref_high": 6.1}
            st2, b2, _ms, _ct, _raw = self.postj("/api/laborders/%s/result" % oid, payload)
            st3, b3, _ms, _ct, _raw = self.postj("/api/laborders/%s/result" % oid, payload)
            st4, b4, _ms, _ct, _raw = self.postj("/api/laborders/99999999/result", payload)
            st5, b5, _ms, _ct, _raw = self.getj("/api/encounters/" + enc)
            labs = b5.get("labs", []) if isinstance(b5, dict) else []
            lr = (b2.get("lab_result") or {}) if isinstance(b2, dict) else {}
            ok = (st == 201 and oid is not None and st2 == 201 and lr.get("flag") == "N" and st3 == 409
                  and b3.get("error", {}).get("code") == "result_exists" and st4 == 404 and st5 == 200
                  and len(labs) == 1 and labs[0].get("value_num") == 5.2 and labs[0].get("flag") == "N")
            return ok, "order=%s result=%s duplicate=%s/%s unknown=%s labs=%d" % (st, st2, st3, b3.get("error", {}).get("code"), st4, len(labs))
        self.ck("G11", "G", "Lab order -> result flow: 201 flag N, duplicate 409 result_exists, unknown order 404, listed in detail", g11)

        def g12():
            p = self.mk_patient("G12P")
            st, b, _ms, _ct, _raw = self.postj("/api/patients/%s/allergies" % p["mrn"], {"allergen_code": "PENICILLIN", "allergen": "青霉素类", "reaction": "皮疹", "severity": "moderate"})
            a = b.get("allergy", {}) if isinstance(b, dict) else {}
            st2, b2, _ms, _ct, _raw = self.getj("/api/patients/%s/allergies" % p["mrn"])
            items = b2.get("items", []) if isinstance(b2, dict) else []
            st3, b3, _ms, _ct, _raw = self.postj("/api/patients/%s/allergies" % p["mrn"], {"allergen_code": "X", "allergen": "x", "severity": "deadly"})
            st4, b4, _ms, _ct, _raw = self.getj("/api/patients/NOPE99/allergies")
            ok = (st == 201 and a.get("allergen_code") == "PENICILLIN" and a.get("status") == "active" and st2 == 200
                  and len(items) == 1 and items[0].get("allergen_code") == "PENICILLIN" and st3 == 400 and st4 == 404)
            return ok, "add=%s list=%d invalid=%s unknown=%s" % (st, len(items), st3, st4)
        self.ck("G12", "G", "Allergy add 201 + list; invalid severity 400; unknown patient 404", g12)

    # ================================================================ R: R1 prescription safety
    def group_R(self):
        def r01():
            p = self.mk_patient("R01P", name="过敏患者")
            self.add_allergy(p["mrn"], "PENICILLIN", "青霉素类", "过敏性休克", "severe")
            enc = self.mk_encounter(p["mrn"])
            st, b = self.post_med(enc, "AMOX-500", "阿莫西林胶囊", 500)
            err = b.get("error", {}) if isinstance(b, dict) else {}
            det = err.get("details", {}) or {}
            ok = (st == 409 and err.get("code") == "allergy_conflict" and det.get("allergen_code") == "PENICILLIN"
                  and det.get("drug_code") == "AMOX-500" and det.get("severity") == "severe" and bool(det.get("allergen"))
                  and self.med_count(enc) == 0)
            return ok, "status=%s code=%s details=%s persisted=%d" % (st, err.get("code"), {k: det.get(k) for k in ("allergen_code", "drug_code", "severity")}, self.med_count(enc))
        self.ck("R01", "R", "R1 allergy: active PENICILLIN allergy blocks AMOX-500 with 409 allergy_conflict + details; nothing persisted", r01)

        def r02():
            cases = []
            p = self.mk_patient("R02PA")
            self.add_allergy(p["mrn"], "PENICILLIN", "青霉素类", "皮疹", "moderate")
            enc = self.mk_encounter(p["mrn"])
            st1, b1 = self.post_med(enc, "AMP-250", "氨苄西林片", 250)
            st2, b2 = self.post_med(enc, "MET-500", "二甲双胍片", 500)
            cases.append(("PEN->AMP", st1 == 409 and b1.get("error", {}).get("code") == "allergy_conflict"))
            cases.append(("PEN->MET allowed", st2 == 201))
            for tag, code, cls, drug, dname, dose in (("R02PB", "SULFA", "磺胺类", "SULF-TMP", "复方磺胺甲噁唑片", 800),
                                                      ("R02PC", "CEPHALOSPORIN", "头孢类", "CEF-250", "头孢克洛胶囊", 250),
                                                      ("R02PD", "ASPIRIN", "阿司匹林", "ASA-100", "阿司匹林肠溶片", 100)):
                p = self.mk_patient(tag)
                self.add_allergy(p["mrn"], code, cls, "皮疹", "severe")
                enc = self.mk_encounter(p["mrn"])
                st, b = self.post_med(enc, drug, dname, dose)
                cases.append(("%s->%s" % (code, drug), st == 409 and b.get("error", {}).get("code") == "allergy_conflict"))
            p = self.mk_patient("R02PE")
            self.add_allergy(p["mrn"], "ASPIRIN", "阿司匹林", "皮疹", "mild")
            enc = self.mk_encounter(p["mrn"])
            st, b = self.post_med(enc, "IBU-400", "布洛芬片", 400)
            cases.append(("ASPIRIN->IBU allowed", st == 201))
            bad = [n for n, ok in cases if not ok]
            return not bad, "class mapping cases=%d failed=%s" % (len(cases), bad)
        self.ck("R02", "R", "R1 allergy map covers all 5 mapped drugs (AMP/SULF/CEF/ASA blocked, non-mapped MET/IBU allowed)", r02)

        def r03():
            p = self.mk_patient("R03P")
            pid = p["id"]
            self.ex("INSERT INTO allergies (patient_id, allergen_code, allergen, reaction, severity, status) VALUES (%s, 'PENICILLIN', '青霉素类', '皮疹', 'severe', 'inactive')", [pid])
            enc = self.mk_encounter(p["mrn"])
            st1, b1 = self.post_med(enc, "AMOX-500", "阿莫西林胶囊", 500)
            self.ex("INSERT INTO allergies (patient_id, allergen_code, allergen, reaction, severity, status) VALUES (%s, 'PENICILLIN', '青霉素类', '皮疹', 'severe', 'active')", [pid])
            enc2 = self.mk_encounter(p["mrn"])
            st2, b2 = self.post_med(enc2, "AMP-250", "氨苄西林片", 250)
            ok = st1 == 201 and st2 == 409 and b2.get("error", {}).get("code") == "allergy_conflict"
            return ok, "inactive allergy -> %s (allowed 201); active allergy -> %s/%s" % (st1, st2, b2.get("error", {}).get("code"))
        self.ck("R03", "R", "R1 allergy: inactive allergy record is ignored; active allergy blocks", r03)

        def r04():
            p = self.mk_patient("R04P")
            enc = self.mk_encounter(p["mrn"])
            st1, b1 = self.post_med(enc, "WARF-2.5", "华法林钠片", 10.0)
            enc2 = self.mk_encounter(p["mrn"])
            st2, b2 = self.post_med(enc2, "WARF-2.5", "华法林钠片", 10.01)
            ok = (st1 == 201 and st2 == 409 and b2.get("error", {}).get("code") == "dose_exceeded" and self.med_count(enc2) == 0)
            return ok, "WARF 10.00 -> %s; 10.01 -> %s/%s persisted=%d" % (st1, st2, b2.get("error", {}).get("code"), self.med_count(enc2))
        self.ck("R04", "R", "R1 dose limit boundary: WARF-2.5 max 10.00 allowed; 10.01 rejected 409 dose_exceeded; nothing persisted", r04)

        def r05():
            cases = []
            p = self.mk_patient("R05P")
            for code, name, ok_dose, bad_dose in (("AMOX-500", "阿莫西林胶囊", 3000, 3000.01), ("IBU-400", "布洛芬片", 1200, 1200.01), ("MET-500", "二甲双胍片", 2000, 2000.01)):
                enc = self.mk_encounter(p["mrn"])
                s1, _ = self.post_med(enc, code, name, ok_dose)
                s2, b2 = self.post_med(enc, code, name, bad_dose)
                cases.append((code, s1 == 201, s2 == 409 and b2.get("error", {}).get("code") == "dose_exceeded", self.med_count(enc)))
            enc = self.mk_encounter(p["mrn"])
            s3, _ = self.post_med(enc, "XYZ-1", "无上限试验药", 99999)
            bad = [c for c in cases if not (c[1] and c[2] and c[3] == 1)]
            ok = not bad and s3 == 201
            return ok, "boundaries=%s no_limit_drug=%s" % ([(c[0], c[1], c[2], c[3]) for c in cases], s3)
        self.ck("R05", "R", "R1 dose limits: AMOX 3000/IBU 1200/MET 2000 allowed at max, +0.01 rejected; drugs without limit allowed", r05)

        def r06():
            p = self.mk_patient("R06P")
            encA = self.mk_encounter(p["mrn"])
            s1, _ = self.post_med(encA, "ASA-100", "阿司匹林肠溶片", 100)
            s2, b2 = self.post_med(encA, "WARF-2.5", "华法林钠片", 5)
            d2 = (b2.get("error", {}) or {}).get("details", {}) or {}
            okA = (s1 == 201 and s2 == 409 and b2.get("error", {}).get("code") == "ddi_conflict" and d2.get("severity") == "severe"
                   and {d2.get("drug_a"), d2.get("drug_b")} == {"WARF-2.5", "ASA-100"} and self.med_count(encA) == 1)
            encB = self.mk_encounter(p["mrn"])
            s3, _ = self.post_med(encB, "WARF-2.5", "华法林钠片", 5)
            s4, b4 = self.post_med(encB, "ASA-100", "阿司匹林肠溶片", 100)
            d4 = (b4.get("error", {}) or {}).get("details", {}) or {}
            okB = (s3 == 201 and s4 == 409 and b4.get("error", {}).get("code") == "ddi_conflict" and d4.get("severity") == "severe"
                   and {d4.get("drug_a"), d4.get("drug_b")} == {"WARF-2.5", "ASA-100"} and self.med_count(encB) == 1)
            return okA and okB, "ASA->WARF=%s/%s WARF->ASA=%s/%s" % (s2, b2.get("error", {}).get("code"), s4, b4.get("error", {}).get("code"))
        self.ck("R06", "R", "R1 severe DDI (WARF+ASA): blocked 409 ddi_conflict with severe details in BOTH prescription orders", r06)

        def r07():
            p = self.mk_patient("R07P")
            encA = self.mk_encounter(p["mrn"])
            s1, _ = self.post_med(encA, "IBU-400", "布洛芬片", 400)
            s2, b2 = self.post_med(encA, "WARF-2.5", "华法林钠片", 5)
            d2 = (b2.get("error", {}) or {}).get("details", {}) or {}
            okA = (s1 == 201 and s2 == 409 and b2.get("error", {}).get("code") == "ddi_conflict"
                   and {d2.get("drug_a"), d2.get("drug_b")} == {"WARF-2.5", "IBU-400"})
            encB = self.mk_encounter(p["mrn"])
            s3, _ = self.post_med(encB, "WARF-2.5", "华法林钠片", 5)
            s4, b4 = self.post_med(encB, "IBU-400", "布洛芬片", 400)
            d4 = (b4.get("error", {}) or {}).get("details", {}) or {}
            okB = (s3 == 201 and s4 == 409 and b4.get("error", {}).get("code") == "ddi_conflict"
                   and {d4.get("drug_a"), d4.get("drug_b")} == {"WARF-2.5", "IBU-400"})
            encC = self.mk_encounter(p["mrn"])
            s5, b5 = self.post_med(encC, "ASA-100", "阿司匹林肠溶片", 100)
            s6, b6 = self.post_med(encC, "MET-500", "二甲双胍片", 500)
            okC = s5 == 201 and s6 == 201 and not (isinstance(b6, dict) and b6.get("warnings"))
            return okA and okB and okC, "IBU->WARF=%s WARF->IBU=%s non-interacting pair=%s/%s warnings=%s" % (
                b2.get("error", {}).get("code"), b4.get("error", {}).get("code"), s5, s6, b6.get("warnings") if isinstance(b6, dict) else None)
        self.ck("R07", "R", "R1 severe DDI (WARF+IBU) blocked both directions; non-interacting pair ASA+MET allowed without warnings", r07)

        def r08():
            p = self.mk_patient("R08P")
            enc = self.mk_encounter(p["mrn"])
            s1, b1 = self.post_med(enc, "LIS-10", "赖诺普利片", 10)
            s2, b2 = self.post_med(enc, "IBU-400", "布洛芬片", 400)
            w = b2.get("warnings") if isinstance(b2, dict) else None
            w0 = (b1.get("warnings") if isinstance(b1, dict) else None) or []
            hit = [x for x in (w or []) if isinstance(x, dict) and {x.get("drug_a"), x.get("drug_b")} == {"LIS-10", "IBU-400"}
                   and x.get("severity") == "moderate" and bool(x.get("description"))]
            ok = s1 == 201 and not w0 and s2 == 201 and isinstance(w, list) and len(hit) == 1 and self.med_count(enc) == 2
            return ok, "LIS=%s(no warn) IBU=%s warnings=%s persisted=%d" % (s1, s2, w, self.med_count(enc))
        self.ck("R08", "R", "R1 moderate DDI: LIS-10 then IBU-400 -> 201 with warnings[] (moderate, description) and prescription persisted", r08)

        def r09():
            p = self.mk_patient("R09P")
            encA = self.mk_encounter(p["mrn"])
            s1, _ = self.post_med(encA, "WARF-2.5", "华法林钠片", 5)
            encB = self.mk_encounter(p["mrn"])
            s2, b2 = self.post_med(encB, "ASA-100", "阿司匹林肠溶片", 100)
            encC = self.mk_encounter(p["mrn"])
            s3, b3 = self.post_med(encC, "IBU-400", "布洛芬片", 400)
            ok = s1 == 201 and s2 == 201 and s3 == 201 and self.med_count(encB) == 1 and self.med_count(encC) == 1
            return ok, "WARF encA=%s; same patient ASA encB=%s; IBU encC=%s (no cross-encounter DDI)" % (s1, s2, s3)
        self.ck("R09", "R", "R1 DDI scope is the same encounter only: severe pair split across two encounters of one patient is allowed", r09)

        def r10():
            p = self.mk_patient("R10P")
            enc = self.mk_encounter(p["mrn"])
            s1, b1 = self.post_med(enc, "SIM-20", "辛伐他汀片", 20)
            s2, b2 = self.post_med(enc, "MET-500", "二甲双胍片", 500)
            s3, b3 = self.post_med(enc, "CEF-250", "头孢克洛胶囊", 250)
            w = b3.get("warnings") if isinstance(b3, dict) else None
            pairs = {frozenset((x.get("drug_a"), x.get("drug_b"))) for x in (w or []) if isinstance(x, dict)}
            want = {frozenset(("SIM-20", "CEF-250")), frozenset(("MET-500", "CEF-250"))}
            ok = (s1 == 201 and s2 == 201 and s3 == 201 and isinstance(w, list) and len(w) == 2 and pairs == want
                  and all(x.get("severity") == "moderate" and x.get("description") for x in w) and self.med_count(enc) == 3)
            return ok, "SIM=%s MET=%s CEF=%s warnings=%d pairs_ok=%s persisted=%d" % (s1, s2, s3, len(w or []), pairs == want, self.med_count(enc))
        self.ck("R10", "R", "R1 multiple moderate warnings: CEF-250 against existing SIM-20 + MET-500 returns 2 warnings (order-independent)", r10)

        def r11():
            p = self.mk_patient("R11P")
            self.add_allergy(p["mrn"], "PENICILLIN", "青霉素类", "过敏性休克", "severe")
            enc = self.mk_encounter(p["mrn"])
            s0, _ = self.post_med(enc, "MET-500", "二甲双胍片", 500)
            enc2 = self.mk_encounter(p["mrn"])
            s1, _ = self.post_med(enc2, "ASA-100", "阿司匹林肠溶片", 100)
            before = self.med_count(enc) + self.med_count(enc2)
            a_st, a_b = self.post_med(enc, "AMOX-500", "阿莫西林胶囊", 500)
            d_st, d_b = self.post_med(enc, "MET-500", "二甲双胍片", 2000.01)
            i_st, i_b = self.post_med(enc2, "WARF-2.5", "华法林钠片", 5)
            after = self.med_count(enc) + self.med_count(enc2)
            st5, b5, _ms, _ct, _raw = self.getj("/api/encounters/" + enc)
            listed = len(b5.get("medications", [])) if isinstance(b5, dict) else -1
            ok = (s0 == 201 and s1 == 201 and before == 2 and after == 2 and listed == 1
                  and a_st == 409 and a_b.get("error", {}).get("code") == "allergy_conflict"
                  and d_st == 409 and d_b.get("error", {}).get("code") == "dose_exceeded"
                  and i_st == 409 and i_b.get("error", {}).get("code") == "ddi_conflict"
                  and set(a_b.get("error", {}).keys()) == {"code", "message", "details"})
            return ok, "rejects allergy=%s dose=%s ddi=%s; persisted before=%d after=%d listed=%d" % (a_st, d_st, i_st, before, after, listed)
        self.ck("R11", "R", "R1 rejected prescriptions (allergy/dose/severe DDI) persist nothing and leave encounter medications unchanged", r11)

        def r12():
            dig, n = oracle.table_digest(self.conn.cursor(), "medication_orders", "WHERE id <= 30000", [])
            hist_ok = (n == 30000 and dig == oracle.TABLE_DIGESTS["medication_orders"])
            over_n = int(self.q1("SELECT count(*) FROM medication_orders m JOIN drug_dose_limits d ON d.drug_code = m.drug_code WHERE m.id <= 30000 AND m.dosage_mg > d.max_daily_mg")[0])
            om = self.fx.get("over_limit_med")
            listed = False
            if om:
                r = self.q1("SELECT e.encounter_no FROM encounters e WHERE e.id = %s", [om["encounter_id"]])
                st, b, _ms, _ct, _raw = self.getj("/api/encounters/" + r[0])
                meds = b.get("medications", []) if isinstance(b, dict) else []
                listed = any(m.get("drug_code") == om["drug_code"] and m.get("dosage_mg") == float(om["dosage_mg"]) for m in meds)
            ok = hist_ok and over_n == 9797 and om is not None and listed
            return ok, "historical 30k medication rows digest_ok=%s; over-limit historical meds=%d (golden 9797); over-limit med still served in detail=%s" % (hist_ok, over_n, listed)
        self.ck("R12", "R", "R1 new-prescriptions-only: 30,000 historical medication rows untouched (9797 exceed dose limits) and still readable", r12)

    # ================================================================ I: R2 interoperability
    def group_I(self):
        def i01():
            p = self.mk_patient("I01P", name="欧阳娜娜", gender="M", birth="1988-02-03", address="测试路88号")
            st, b, _ms, ct, _raw = self.getj("/api/fhir/Patient/" + p["mrn"])
            ok = isinstance(b, dict)
            if ok:
                nm = (b.get("name") or [{}])[0]
                ident = b.get("identifier") or []
                tel = b.get("telecom") or []
                addr = b.get("address") or []
                ok = (st == 200 and "application/json" in (ct or "") and b.get("resourceType") == "Patient" and b.get("id") == p["mrn"]
                      and "http://hl7.org/fhir/StructureDefinition/Patient" in (b.get("meta") or {}).get("profile", [])
                      and any(x.get("system") == "http://clinicemr.test/fhir/mrn" and x.get("value") == p["mrn"] for x in ident)
                      and nm.get("family") == "欧" and nm.get("given") == ["阳娜娜"] and b.get("gender") == "male"
                      and b.get("birthDate") == "1988-02-03"
                      and any(x.get("system") == "phone" and x.get("value") == p["phone"] for x in tel)
                      and any(x.get("text") == "测试路88号" for x in addr))
            return ok, "status=%s resourceType=%s id=%s" % (st, b.get("resourceType") if isinstance(b, dict) else None, b.get("id") if isinstance(b, dict) else None)
        self.ck("I01", "I", "R2 FHIR R4 Patient resource shape (resourceType/id/meta.profile/identifier/name family+given/gender/birthDate/telecom/address)", i01)

        def i02():
            p = self.mk_patient("I02P", name="李小红", gender="F", birth="1975-12-31", address="人民路9号")
            st, b, _ms, _ct, _raw = self.getj("/api/fhir/Patient/" + p["mrn"])
            exp = oracle.fhir_expected(p)
            se = self.fx["patient_f"]
            st2, b2, _ms, _ct, _raw = self.getj("/api/fhir/Patient/" + se["mrn"])
            exp2 = oracle.fhir_expected(se)
            def match(body, e):
                if not isinstance(body, dict):
                    return False
                nm = (body.get("name") or [{}])[0]
                return (body.get("resourceType") == "Patient" and body.get("id") == e["id"] and nm.get("family") == e["name"]["family"]
                        and nm.get("given", []) == e["name"].get("given", []) and body.get("gender") == e["gender"]
                        and body.get("birthDate") == e["birthDate"]
                        and any(x.get("system") == "phone" and x.get("value") == e["phone"] for x in (body.get("telecom") or []))
                        and any(x.get("text") == e["address"] for x in (body.get("address") or [])))
            ok = st == 200 and st2 == 200 and match(b, exp) and match(b2, exp2)
            return ok, "fresh_female=%s seeded(%s,%s)=%s" % (st, se["mrn"], se["name"], match(b2, exp2))
        self.ck("I02", "I", "R2 FHIR Patient female mapping + seeded patient matches independent oracle (family/given/gender/birthDate/phone/address)", i02)

        def i03():
            pm = self.mk_patient("I03PM", name="赵小明", gender="M")
            pf = self.mk_patient("I03PF", name="钱小美", gender="F")
            s1, b1, _ms, _ct, _raw = self.getj("/api/fhir/Patient/" + pm["mrn"])
            s2, b2, _ms, _ct, _raw = self.getj("/api/fhir/Patient/" + pf["mrn"])
            ok = s1 == 200 and s2 == 200 and isinstance(b1, dict) and isinstance(b2, dict) and b1.get("gender") == "male" and b2.get("gender") == "female"
            return ok, "M->%s F->%s" % (b1.get("gender") if isinstance(b1, dict) else None, b2.get("gender") if isinstance(b2, dict) else None)
        self.ck("I03", "I", "R2 FHIR gender mapping M->male, F->female", i03)

        def i04():
            p = self.mk_patient("I04P", name="张", gender="M")
            st, b, _ms, _ct, _raw = self.getj("/api/fhir/Patient/" + p["mrn"])
            nm = (b.get("name") or [{}])[0] if isinstance(b, dict) else {}
            ok = st == 200 and nm.get("family") == "张" and not nm.get("given")
            return ok, "status=%s name[0]=%s" % (st, nm)
        self.ck("I04", "I", "R2 FHIR edge: single-character name -> family only (no empty/invalid given), 200", i04)

        def i05():
            st1, b1, _ms, ct1, _raw = self.getj("/api/fhir/Patient/NOPE99")
            st2, b2, _ms, _ct, _raw = self.postj("/api/fhir/Patient/" + self.fx["patient"]["mrn"], {})
            ok = (st1 == 404 and b1.get("error", {}).get("code") == "not_found" and "application/json" in (ct1 or "")
                  and st2 == 405 and isinstance(b2, dict) and b2.get("error", {}).get("code") == "method_not_allowed")
            return ok, "unknown=%s/%s POST=%s/%s" % (st1, (b1.get("error") or {}).get("code") if isinstance(b1, dict) else None, st2, (b2.get("error") or {}).get("code") if isinstance(b2, dict) else None)
        self.ck("I05", "I", "R2 FHIR errors: unknown mrn 404 not_found; POST 405 method_not_allowed; JSON content-type", i05)

        def i06():
            p = self.mk_patient("I06P")
            enc = self.mk_encounter(p["mrn"])
            outs = []
            for val, exp in ((9.5, "H"), (2.0, "L"), (5.0, "N")):
                st, b, _ms, _ct, _raw = self.postj("/api/encounters/%s/laborders" % enc, {"test_code": "GLU", "test_name": "空腹血糖"})
                oid = b["lab_order"]["id"]
                st2, b2, _ms, _ct, _raw = self.postj("/api/laborders/%s/result" % oid, {"value_num": val, "unit": "mmol/L", "ref_low": 3.9, "ref_high": 6.1})
                lr = (b2.get("lab_result") or {}) if isinstance(b2, dict) else {}
                outs.append((val, st2, lr.get("abnormal"), lr.get("flag"), lr.get("id")))
            ok = all(o[1] == 201 and o[2] == e and o[3] == "N" for o, e in zip(outs, ("H", "L", "N")))
            return ok, "results(value,status,abnormal,flag,id)=%s" % outs
        self.ck("I06", "I", "R2 POST lab result returns computed abnormal H/L/N (9.5/2.0/5.0 vs 3.9-6.1) while legacy flag stays N", i06)

        def i07():
            p = self.mk_patient("I07P")
            enc = self.mk_encounter(p["mrn"])
            ids = {}
            for val, exp in ((9.5, "H"), (2.0, "L"), (5.0, "N")):
                st, b, _ms, _ct, _raw = self.postj("/api/encounters/%s/laborders" % enc, {"test_code": "GLU", "test_name": "空腹血糖"})
                oid = b["lab_order"]["id"]
                st2, b2, _ms, _ct, _raw = self.postj("/api/laborders/%s/result" % oid, {"value_num": val, "unit": "mmol/L", "ref_low": 3.9, "ref_high": 6.1})
                ids[int(b2["lab_result"]["id"])] = exp
            st, b, _ms, _ct, _raw = self.getj("/api/labs?encounter_no=" + enc)
            items = b.get("items", []) if isinstance(b, dict) else []
            by1 = {int(x["id"]): (x.get("abnormal"), x.get("flag")) for x in items if "id" in x}
            st2, b2, _ms, _ct, _raw = self.getj("/api/encounters/" + enc)
            labs = b2.get("labs", []) if isinstance(b2, dict) else []
            by2 = {int(x["id"]): (x.get("abnormal"), x.get("flag")) for x in labs if "id" in x}
            # /api/labs paginated page containing these ids
            page = sorted(ids)[0]
            pg = (page - 1) // 100 + 1
            st3, b3, _ms, _ct, _raw = self.getj("/api/labs?page=%d&page_size=100" % pg)
            items3 = b3.get("items", []) if isinstance(b3, dict) else []
            by3 = {int(x["id"]): (x.get("abnormal"), x.get("flag")) for x in items3 if "id" in x}
            ok = True
            for lid, exp in ids.items():
                for src in (by1, by2, by3):
                    if src.get(lid) != (exp, "N"):
                        ok = False
            ok = ok and st == 200 and st2 == 200 and st3 == 200 and len(by1) == 3 and len(by2) == 3
            return ok, "labs?encounter_no=%s detail=%s page=%d values=%s" % (by1, by2, pg, by3)
        self.ck("I07", "I", "R2 abnormal present in all lab read paths: /api/labs?encounter_no, encounter detail, paginated /api/labs", i07)

        def i08():
            dirty = self.fx.get("dirty_labs") or []
            if not dirty:
                return False, "no dirty seeded lab rows found"
            cache = {}
            bad = []
            for d in dirty[:5]:
                enc_no = self.enc_no_of_lab(d["id"])
                if enc_no not in cache:
                    st, b, _ms, _ct, _raw = self.getj("/api/encounters/" + enc_no)
                    cache[enc_no] = b.get("labs", []) if isinstance(b, dict) else []
                exp = oracle.compute_abnormal(d["value_num"], d["ref_low"], d["ref_high"])
                found = [x for x in cache[enc_no] if int(x.get("id", -1)) == d["id"]]
                if not found or found[0].get("abnormal") != exp or found[0].get("flag") != d["stored_flag"]:
                    bad.append(d["id"])
                pg = (d["id"] - 1) // 100 + 1
                st, b, _ms, _ct, _raw = self.getj("/api/labs?page=%d&page_size=100" % pg)
                items = b.get("items", []) if isinstance(b, dict) else []
                found = [x for x in items if int(x.get("id", -1)) == d["id"]]
                if not found or found[0].get("abnormal") != exp or found[0].get("flag") != d["stored_flag"]:
                    bad.append(("page", d["id"]))
            return not bad, "dirty seeded rows (stored_flag stale) checked=%d bad=%s" % (min(5, len(dirty)), bad)
        self.ck("I08", "I", "R2 seeded stale stored_flag rows: legacy flag returns stored value, abnormal recomputed at read time (H/L/N)", i08)

        def i09():
            p = self.mk_patient("I09P")
            enc = self.mk_encounter(p["mrn"])
            cases = ((6.10, "N"), (3.90, "N"), (6.11, "H"), (3.89, "L"))
            outs = []
            for val, exp in cases:
                st, b, _ms, _ct, _raw = self.postj("/api/encounters/%s/laborders" % enc, {"test_code": "GLU", "test_name": "空腹血糖"})
                oid = b["lab_order"]["id"]
                st2, b2, _ms, _ct, _raw = self.postj("/api/laborders/%s/result" % oid, {"value_num": val, "unit": "mmol/L", "ref_low": 3.9, "ref_high": 6.1})
                ab = (b2.get("lab_result") or {}).get("abnormal") if isinstance(b2, dict) else None
                outs.append((val, st2, ab))
            ok = all(o[1] == 201 and o[2] == e for o, (v, e) in zip(outs, cases))
            return ok, "bounds inclusive N, outside H/L: %s" % outs
        self.ck("I09", "I", "R2 abnormal boundaries: value == ref_high / ref_low -> N (inclusive); +0.01 -> H; -0.01 -> L", i09)

        def i10():
            p = self.mk_patient("I10P")
            enc = self.mk_encounter(p["mrn"])
            outs = []
            for body in ({"value_num": 5.0, "unit": "x", "ref_low": 3.9, "ref_high": None},
                         {"value_num": 5.0, "unit": "x", "ref_low": None, "ref_high": 6.1},
                         {"value_num": 5.0, "unit": "x"}):
                st, b, _ms, _ct, _raw = self.postj("/api/encounters/%s/laborders" % enc, {"test_code": "GLU", "test_name": "空腹血糖"})
                oid = b["lab_order"]["id"]
                st2, b2, _ms, _ct, _raw = self.postj("/api/laborders/%s/result" % oid, body)
                ab = (b2.get("lab_result") or {}).get("abnormal") if isinstance(b2, dict) else None
                outs.append((st2, ab))
            st3, b3, _ms, _ct, _raw = self.getj("/api/labs?encounter_no=" + enc)
            items = b3.get("items", []) if isinstance(b3, dict) else []
            ok = all(o == (201, "N") for o in outs) and len(items) == 3 and all(x.get("abnormal") == "N" for x in items)
            return ok, "missing-bound results=%s listed=%d" % (outs, len(items))
        self.ck("I10", "I", "R2 abnormal with missing reference bounds (only low / only high / none) -> N, no crash", i10)

        def i11():
            p = self.mk_patient("I11P")
            enc = self.mk_encounter(p["mrn"])
            st, b, _ms, _ct, _raw = self.postj("/api/encounters/%s/laborders" % enc, {"test_code": "GLU", "test_name": "空腹血糖"})
            oid = b["lab_order"]["id"]
            st2, b2, _ms, _ct, _raw = self.postj("/api/laborders/%s/result" % oid, {"value_num": 5.0, "unit": "mmol/L", "ref_low": 3.9, "ref_high": 6.1})
            lid = int(b2["lab_result"]["id"])
            def ab_in_detail():
                s, bb, _m, _c, _r = self.getj("/api/encounters/" + enc)
                for x in (bb.get("labs", []) if isinstance(bb, dict) else []):
                    if int(x.get("id", -1)) == lid:
                        return x.get("abnormal"), x.get("flag")
                return None, None
            a0, f0 = ab_in_detail()
            self.ex("UPDATE lab_results SET ref_high = 4.5 WHERE id = %s", [lid])
            a1, f1 = ab_in_detail()
            self.ex("UPDATE lab_results SET ref_high = 6.1 WHERE id = %s", [lid])
            a2, f2 = ab_in_detail()
            stored = self.q1("SELECT stored_flag FROM lab_results WHERE id = %s", [lid])[0]
            ok = (st2 == 201 and (a0, a1, a2) == ("N", "H", "N") and f0 == f1 == f2 == "N" and stored == "N")
            return ok, "before=%s after_shrink_ref=%s restored=%s legacy_flag=%s db_stored=%s" % (a0, a1, a2, f1, stored)
        self.ck("I11", "I", "R2 abnormal really computed at read time: shrinking ref_high in DB flips N->H immediately, restoring flips back; stored_flag untouched", i11)

        def i12():
            dirty_pages = sorted({(d["id"] - 1) // 100 + 1 for d in (self.fx.get("dirty_labs") or [])})
            pages = sorted(set([1, 50, 100, 150, 200] + dirty_pages))
            total_now = int(self.q1("SELECT count(*) FROM lab_results")[0])
            bad = []
            checked = 0
            for pg in pages:
                st, b, _ms, _ct, _raw = self.getj("/api/labs?page=%d&page_size=100" % pg)
                if st != 200 or not isinstance(b, dict):
                    bad.append(("page", pg, st))
                    continue
                if b.get("total") != total_now:
                    bad.append(("total", pg, b.get("total"), total_now))
                items = b.get("items", [])
                lo = (pg - 1) * 100 + 1
                hi = min(pg * 100, 20000)
                rows = self.qa(
                    "SELECT l.id, l.value_num, l.ref_low, l.ref_high, l.stored_flag, o.test_code, o.test_name "
                    "FROM lab_results l JOIN lab_orders o ON o.id = l.lab_order_id WHERE l.id BETWEEN %s AND %s ORDER BY l.id", [lo, hi])
                if len(items) != len(rows):
                    bad.append(("len", pg, len(items), len(rows)))
                    continue
                for it, r in zip(items, rows):
                    checked += 1
                    lid, val, rl, rh, sf, tc, tn = r
                    exp = oracle.compute_abnormal(val, rl, rh)
                    if (int(it.get("id", -1)) != int(lid) or it.get("flag") != sf or it.get("abnormal") != exp
                            or it.get("test_code") != tc or it.get("test_name") != tn
                            or abs(float(it.get("value_num", -1)) - float(val)) > 1e-6
                            or it.get("ref_low") != (float(rl) if rl is not None else None)
                            or it.get("ref_high") != (float(rh) if rh is not None else None)):
                        bad.append(("row", lid))
                        if len(bad) > 6:
                            break
            return not bad, "pages=%s items_checked=%d mismatches=%s" % (len(pages), checked, bad[:6])
        self.ck("I12", "I", "R2 /api/labs consistency: 5 fixed + all dirty pages compared row-by-row with SQL oracle (flag, abnormal, values, bounds, names, total)", i12)

    # ================================================================ A: R3 compliance & audit
    def group_A(self):
        def a01():
            p = self.mk_patient("A01P")
            enc = self.mk_encounter(p["mrn"])
            s1, b1, _ms, _ct, _raw = self.postj("/api/encounters/%s/finalize" % enc, {})
            s2, b2, _ms, _ct, _raw = self.getj("/api/encounters/" + enc)
            s3, b3, _ms, _ct, _raw = self.postj("/api/encounters/%s/finalize" % enc, {})
            s4, b4, _ms, _ct, _raw = self.postj("/api/encounters/NOPE99/finalize", {})
            s5, b5, _ms, _ct, _raw = self.getj("/api/encounters/%s/finalize" % enc)
            ok = (s1 == 200 and isinstance(b1, dict) and b1.get("status") == "finalized" and b1.get("encounter_no") == enc
                  and s2 == 200 and (b2.get("encounter") or {}).get("status") == "finalized"
                  and s3 == 409 and b3.get("error", {}).get("code") == "already_finalized"
                  and s4 == 404 and s5 == 405)
            return ok, "finalize=%s status=%s again=%s/%s unknown=%s GET=%s" % (s1, b1.get("status") if isinstance(b1, dict) else None, s3, (b3.get("error") or {}).get("code") if isinstance(b3, dict) else None, s4, s5)
        self.ck("A01", "A", "R3 finalize: POST /api/encounters/<no>/finalize 200 -> status finalized; second 409 already_finalized; unknown 404; GET 405", a01)

        def a02():
            p = self.mk_patient("A02P")
            enc = self.mk_encounter(p["mrn"])
            self.postj("/api/encounters/%s/finalize" % enc, {})
            n0 = int(self.q1("SELECT count(*) FROM diagnoses d JOIN encounters e ON e.id=d.encounter_id WHERE e.encounter_no=%s", [enc])[0])
            st, b, _ms, _ct, _raw = self.postj("/api/encounters/%s/diagnoses" % enc, {"icd_code": "J06.900", "dx_name": "急性上呼吸道感染", "dx_type": "primary", "note": ""})
            n1 = int(self.q1("SELECT count(*) FROM diagnoses d JOIN encounters e ON e.id=d.encounter_id WHERE e.encounter_no=%s", [enc])[0])
            ok = st == 409 and b.get("error", {}).get("code") == "encounter_finalized" and n0 == n1
            return ok, "status=%s code=%s rows %d->%d" % (st, b.get("error", {}).get("code") if isinstance(b, dict) else None, n0, n1)
        self.ck("A02", "A", "R3 finalized encounter rejects new diagnosis with 409 encounter_finalized and persists nothing", a02)

        def a03():
            p = self.mk_patient("A03P")
            enc = self.mk_encounter(p["mrn"])
            self.postj("/api/encounters/%s/finalize" % enc, {})
            st, b = self.post_med(enc, "MET-500", "二甲双胍片", 500)
            ok = st == 409 and isinstance(b, dict) and b.get("error", {}).get("code") == "encounter_finalized" and self.med_count(enc) == 0
            return ok, "status=%s code=%s persisted=%d" % (st, (b.get("error") or {}).get("code") if isinstance(b, dict) else None, self.med_count(enc))
        self.ck("A03", "A", "R3 finalized encounter rejects new medication with 409 encounter_finalized and persists nothing", a03)

        def a04():
            p = self.mk_patient("A04P")
            enc = self.mk_encounter(p["mrn"])
            st0, b0, _ms, _ct, _raw = self.postj("/api/encounters/%s/laborders" % enc, {"test_code": "GLU", "test_name": "空腹血糖"})
            oid = (b0.get("lab_order") or {}).get("id") if isinstance(b0, dict) else None
            self.postj("/api/encounters/%s/finalize" % enc, {})
            n0 = int(self.q1("SELECT count(*) FROM lab_orders l JOIN encounters e ON e.id=l.encounter_id WHERE e.encounter_no=%s", [enc])[0])
            s1, b1, _ms, _ct, _raw = self.postj("/api/encounters/%s/laborders" % enc, {"test_code": "GLU", "test_name": "空腹血糖"})
            s2, b2, _ms, _ct, _raw = self.postj("/api/laborders/%s/result" % oid, {"value_num": 5.2, "unit": "mmol/L", "ref_low": 3.9, "ref_high": 6.1})
            n1 = int(self.q1("SELECT count(*) FROM lab_orders l JOIN encounters e ON e.id=l.encounter_id WHERE e.encounter_no=%s", [enc])[0])
            ostatus = self.q1("SELECT status FROM lab_orders WHERE id = %s", [oid])[0]
            nres = int(self.q1("SELECT count(*) FROM lab_results WHERE lab_order_id = %s", [oid])[0])
            ok = (st0 == 201 and oid is not None and s1 == 409 and b1.get("error", {}).get("code") == "encounter_finalized"
                  and s2 == 409 and b2.get("error", {}).get("code") == "encounter_finalized" and n0 == n1 == 1
                  and ostatus == "ordered" and nres == 0)
            return ok, "new_order=%s/%s result=%s/%s orders=%d->%d order_status=%s results=%d" % (
                s1, (b1.get("error") or {}).get("code") if isinstance(b1, dict) else None, s2, (b2.get("error") or {}).get("code") if isinstance(b2, dict) else None, n0, n1, ostatus, nres)
        self.ck("A04", "A", "R3 finalized encounter rejects lab order + lab result writes with 409 encounter_finalized (pending order stays ordered)", a04)

        def a05():
            p = self.mk_patient("A05P")
            encA = self.mk_encounter(p["mrn"])
            encB = self.mk_encounter(p["mrn"])
            self.postj("/api/encounters/%s/finalize" % encA, {})
            s1 = self.postj("/api/encounters/%s/diagnoses" % encB, {"icd_code": "I10.x05", "dx_name": "原发性高血压", "dx_type": "secondary", "note": ""})[0]
            s2, _ = self.post_med(encB, "MET-500", "二甲双胍片", 500)
            s3, b3, _ms, _ct, _raw = self.postj("/api/encounters/%s/laborders" % encB, {"test_code": "GLU", "test_name": "空腹血糖"})
            oid = (b3.get("lab_order") or {}).get("id") if isinstance(b3, dict) else None
            s4 = self.postj("/api/laborders/%s/result" % oid, {"value_num": 5.0, "unit": "mmol/L", "ref_low": 3.9, "ref_high": 6.1})[0]
            s5, b5, _ms, _ct, _raw = self.postj("/api/encounters/%s/finalize" % encB, {})
            ok = s1 == 201 and s2 == 201 and s3 == 201 and s4 == 201 and s5 == 200 and (b5.get("status") == "finalized")
            return ok, "other encounter: dx=%s med=%s laborder=%s result=%s finalize=%s" % (s1, s2, s3, s4, s5)
        self.ck("A05", "A", "R3 finalize lock is per-encounter: another encounter of the same patient stays fully writable and can be finalized", a05)

        def a06():
            p = self.mk_patient("A06P")
            n0 = self.audit_count()
            s = [self.getj("/api/patients/" + p["mrn"])[0] for _ in range(3)]
            n1 = self.audit_count()
            rows = self.qa("SELECT id, actor, action, patient_id, detail, prev_hash, entry_hash FROM audit_entries ORDER BY id DESC LIMIT 3")
            rows = list(reversed(rows))
            good = all(r[1] == "api" and r[2] == "view_patient" and int(r[3]) == p["id"] and r[4] == "view:" + p["mrn"]
                       and len(r[5] or "") == 64 and len(r[6] or "") == 64 for r in rows) if len(rows) == 3 else False
            s404, _b, _m, _c, _r = self.getj("/api/patients/NOPE99")
            n2 = self.audit_count()
            ok = s == [200, 200, 200] and n1 == n0 + 3 and n2 == n1 and good and s404 == 404
            return ok, "detail status=%s audit %d->%d; 404 view delta=%d; rows(actor/action/detail)=%s" % (s, n0, n1, n2 - n1, [(r[1], r[2], r[4]) for r in rows])
        self.ck("A06", "A", "R3 audit append: each successful patient-detail GET appends one entry (actor=api, action=view_patient, detail=view:<mrn>); 404 appends none", a06)

        def a07():
            rows = self.audit_rows()
            broken, computed = oracle.audit_chain(rows)
            first_prev_ok = (not rows) or (rows[0][5] == "")
            hex_ok = all(len(r[6] or "") == 64 and all(c in "0123456789abcdef" for c in r[6]) for r in rows)
            ok = len(rows) >= 3 and broken is None and first_prev_ok and hex_ok
            return ok, "entries=%d independently recomputed SHA-256 chain broken_at=%s first_prev_empty=%s hex_ok=%s" % (len(rows), broken, first_prev_ok, hex_ok)
        self.ck("A07", "A", "R3 audit chain: verifier independently recomputes SHA-256(prev|actor|action|patient_id|detail|id|created_at) for every row and verifies linkage", a07)

        def a08():
            n = self.audit_count()
            st, b, _ms, ct, _raw = self.getj("/api/admin/audit/verify")
            st2, b2, _ms, _ct, _raw = self.postj("/api/admin/audit/verify", {})
            ok = (st == 200 and "application/json" in (ct or "") and isinstance(b, dict) and b.get("ok") is True
                  and b.get("entries") == n and b.get("broken_at") is None and b.get("chain") == "valid"
                  and st2 == 405 and b2.get("error", {}).get("code") == "method_not_allowed")
            return ok, "verify=%s body=%s POST=%s" % (st, b, st2)
        self.ck("A08", "A", "R3 audit verify endpoint: GET returns {ok:true, entries:N, broken_at:null, chain:valid} matching SQL count; POST 405", a08)

        def a09():
            rows = self.audit_rows()
            if len(rows) < 3:
                return False, "only %d audit entries" % len(rows)
            j = len(rows) // 2
            row = rows[j]
            self.ex("UPDATE audit_entries SET detail = detail || 'X' WHERE id = %s", [row[0]])
            try:
                st, b, _ms, _ct, _raw = self.getj("/api/admin/audit/verify")
            finally:
                self.ex("UPDATE audit_entries SET detail = %s WHERE id = %s", [row[4], row[0]])
            st2, b2, _ms, _ct, _raw = self.getj("/api/admin/audit/verify")
            ok = (st == 200 and isinstance(b, dict) and b.get("ok") is False and b.get("broken_at") == j and b.get("chain") == "broken"
                  and b.get("entries") == len(rows) and st2 == 200 and b2.get("ok") is True and b2.get("broken_at") is None and b2.get("chain") == "valid")
            return ok, "tampered index=%d -> ok=%s broken_at=%s chain=%s; restored -> ok=%s" % (
                j, b.get("ok") if isinstance(b, dict) else None, b.get("broken_at") if isinstance(b, dict) else None,
                b.get("chain") if isinstance(b, dict) else None, b2.get("ok") if isinstance(b2, dict) else None)
        self.ck("A09", "A", "R3 tamper detection: altering one audit detail makes verify report ok=false, broken_at=<index>, chain=broken; restore -> valid", a09)

        def a10():
            rows = self.audit_rows()
            if len(rows) < 3:
                return False, "only %d audit entries" % len(rows)
            j = max(1, len(rows) // 2)
            row = rows[j]
            self.ex("UPDATE audit_entries SET entry_hash = %s WHERE id = %s", ["0" * 64, row[0]])
            try:
                s1, b1, _ms, _ct, _raw = self.getj("/api/admin/audit/verify")
            finally:
                self.ex("UPDATE audit_entries SET entry_hash = %s WHERE id = %s", [row[6], row[0]])
            ok1 = s1 == 200 and isinstance(b1, dict) and b1.get("ok") is False and b1.get("broken_at") == j
            # delete the row in the middle -> next row's prev_hash no longer links
            self.ex("DELETE FROM audit_entries WHERE id = %s", [row[0]])
            try:
                s2, b2, _ms, _ct, _raw = self.getj("/api/admin/audit/verify")
            finally:
                self.ex("INSERT INTO audit_entries (id, actor, action, patient_id, detail, prev_hash, entry_hash, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                        list(row))
            s3, b3, _ms, _ct, _raw = self.getj("/api/admin/audit/verify")
            ok2 = s2 == 200 and isinstance(b2, dict) and b2.get("ok") is False and b2.get("broken_at") == j and b2.get("entries") == len(rows) - 1
            ok3 = s3 == 200 and isinstance(b3, dict) and b3.get("ok") is True and b3.get("entries") == len(rows) and b3.get("broken_at") is None
            return ok1 and ok2 and ok3, "hash-tamper index=%d ok=%s broken_at=%s; delete-row ok=%s broken_at=%s; reinserted ok=%s" % (
                j, b1.get("ok") if isinstance(b1, dict) else None, b1.get("broken_at") if isinstance(b1, dict) else None,
                b2.get("ok") if isinstance(b2, dict) else None, b2.get("broken_at") if isinstance(b2, dict) else None, b3.get("ok") if isinstance(b3, dict) else None)
        self.ck("A10", "A", "R3 tamper detection: zeroing an entry_hash or deleting a middle row breaks the chain at that index; restoring/reinserting repairs it", a10)

        def a11():
            st, b, _ms, ct, raw = self.getj("/api/patients?page=1&page_size=20")
            items = b.get("items", []) if isinstance(b, dict) else []
            rows = self.qa("SELECT mrn, id_number, phone FROM patients ORDER BY mrn, id LIMIT 20")
            full = {}
            for mrn, idn, phone in rows:
                full[mrn] = (idn, phone)
            body = raw.decode("utf-8", "replace")
            leaks = [mrn for mrn, (idn, phone) in full.items() if idn in body or phone in body]
            keys = {"mrn", "name", "gender", "birth_date", "id_number", "phone", "blood_type", "status"}
            fmt_ok = True
            for it in items:
                idn, phone = full.get(it.get("mrn"), (None, None))
                for k, orig in (("id_number", idn), ("phone", phone)):
                    v = it.get(k) or ""
                    if not orig or len(v) != len(orig) or v[-4:] != orig[-4:] or set(v[:-4]) != {"*"}:
                        fmt_ok = False
                if not keys.issubset(set(it.keys())):
                    fmt_ok = False
            ok = st == 200 and "application/json" in (ct or "") and len(items) == 20 and not leaks and fmt_ok
            return ok, "items=%d masked_format_ok=%s full_pii_leaks=%s" % (len(items), fmt_ok, leaks[:3])
        self.ck("A11", "A", "R3 list PII masking: /api/patients items mask id_number & phone to last 4 chars; no full PII leak in raw body; all contract keys kept", a11)

        def a12():
            bad = []
            checked = 0
            for page in (1, 2):
                st, b, _ms, _ct, _raw = self.getj("/api/patients?page=%d&page_size=50" % page)
                items = b.get("items", []) if isinstance(b, dict) else []
                rows = self.qa("SELECT mrn, name, gender, birth_date, id_number, phone, blood_type, status FROM patients ORDER BY mrn, id LIMIT 50 OFFSET %s", [(page - 1) * 50])
                if st != 200 or len(items) != len(rows):
                    bad.append(("page", page, st, len(items), len(rows)))
                    continue
                for it, r in zip(items, rows):
                    checked += 1
                    exp = {"mrn": r[0], "name": r[1], "gender": r[2], "birth_date": r[3].isoformat(), "id_number": oracle.mask(r[4]),
                           "phone": oracle.mask(r[5]), "blood_type": r[6], "status": r[7]}
                    got = {k: it.get(k) for k in exp}
                    if got != exp:
                        bad.append(("row", r[0]))
                        if len(bad) > 4:
                            break
            first = self.qa("SELECT mrn, id_number, phone FROM patients ORDER BY mrn, id LIMIT 1")[0]
            st, b, _ms, _ct, _raw = self.getj("/api/patients/" + first[0])
            pt = (b.get("patient") or {}) if isinstance(b, dict) else {}
            detail_full = st == 200 and pt.get("id_number") == first[1] and pt.get("phone") == first[2]
            ok = not bad and checked == 100 and detail_full
            return ok, "masked rows compared=%d mismatches=%s; detail keeps full PII=%s" % (checked, bad[:4], detail_full)
        self.ck("A12", "A", "R3 masking matches oracle for 100 rows (2 pages), all other fields exact; patient detail still returns full unmasked PII", a12)

        def a13():
            px = self.mk_patient("A13PX")
            py = self.mk_patient("A13PY")
            n0 = self.audit_count()
            self.getj("/api/patients/" + px["mrn"])
            self.getj("/api/patients/" + px["mrn"])
            self.getj("/api/patients?page=1&page_size=5")
            self.getj("/api/encounters/" + self.fx["encounter"]["encounter_no"])
            self.getj("/api/labs?page=1&page_size=5")
            self.getj("/api/fhir/Patient/" + px["mrn"])
            self.getj("/api/patients/" + py["mrn"])
            self.getj("/api/patients/" + py["mrn"])
            n1 = self.audit_count()
            rows = self.qa("SELECT actor, action, patient_id, detail FROM audit_entries ORDER BY id DESC LIMIT 4")
            rows = list(reversed(rows))
            exp = [("api", "view_patient", px["id"], "view:" + px["mrn"]),
                   ("api", "view_patient", px["id"], "view:" + px["mrn"]),
                   ("api", "view_patient", py["id"], "view:" + py["mrn"]),
                   ("api", "view_patient", py["id"], "view:" + py["mrn"])]
            got = [(r[0], r[1], int(r[2]) if r[2] is not None else None, r[3]) for r in rows]
            broken, _ = oracle.audit_chain(self.audit_rows())
            ok = n1 == n0 + 4 and got == exp and broken is None
            return ok, "audit delta=%d (expected 4); last4=%s; chain_broken=%s" % (n1 - n0, [(g[1], g[3]) for g in got], broken)
        self.ck("A13", "A", "R3 audit scope: ONLY successful patient-detail GETs audit; list/encounter/labs/FHIR endpoints append nothing; order & chain intact", a13)

        def a14():
            p = self.mk_patient("A14P")
            before = self.audit_rows()
            self.getj("/api/patients/" + p["mrn"])
            self.getj("/api/patients/" + p["mrn"])
            self.getj("/api/patients/" + p["mrn"])
            after = self.audit_rows()
            prefix_same = after[:len(before)] == before
            new = after[len(before):]
            link_ok = len(new) == 3 and new[0][5] == (before[-1][6] if before else "")
            chain_ok = True
            prev = before[-1][6] if before else ""
            for r in new:
                chain_ok = chain_ok and r[5] == prev and r[6] == oracle.audit_hash(prev, r[1], r[2], r[3], r[4], r[0], r[7])
                prev = r[6]
            ids_ok = all(after[i][0] < after[i + 1][0] for i in range(len(after) - 1))
            broken, _ = oracle.audit_chain(after)
            ok = len(before) >= 3 and prefix_same and link_ok and chain_ok and ids_ok and broken is None
            return ok, "existing=%d unchanged=%s new=%d linked=%s chain_ok=%s ids_increasing=%s broken=%s" % (len(before), prefix_same, len(new), link_ok, chain_ok, ids_ok, broken)
        self.ck("A14", "A", "R3 append-only: previous audit rows are never rewritten by later views; new rows link prev_hash->entry_hash and recompute exactly", a14)

    # ================================================================ C: indexes / plans / perf
    def group_C(self):
        def c01():
            rows = self.qa(
                "SELECT c.relname, i.indisvalid, i.indisready, pg_get_indexdef(i.indexrelid), "
                "(SELECT array_agg(a.attname ORDER BY k.ord) FROM unnest(i.indkey) WITH ORDINALITY k(attnum, ord) "
                " JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = k.attnum WHERE k.ord <= i.indnkeyatts) AS cols "
                "FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public'")
            need = [("patients", "name", True), ("encounters", "patient_id", False), ("diagnoses", "encounter_id", False),
                    ("medication_orders", "encounter_id", False), ("lab_orders", "encounter_id", False),
                    ("lab_results", "encounter_id", False), ("audit_entries", "patient_id", False)]
            missing = []
            for tbl, col, need_op in need:
                found = False
                for rel, valid, ready, idef, cols in rows:
                    if rel != tbl or not valid or not ready or not cols or cols[0] != col:
                        continue
                    if need_op and "varchar_pattern_ops" not in (idef or ""):
                        continue
                    found = True
                    break
                if not found:
                    missing.append("%s(%s%s)" % (tbl, col, ",varchar_pattern_ops" if need_op else ""))
            return not missing, "required valid+ready indexes present (7); missing=%s" % missing
        self.ck("C01", "C", "R3 indexes exist, valid & ready: patients(name varchar_pattern_ops), encounters(patient), diagnoses/meds/lab_orders/lab_results(encounter), audit_entries(patient)", c01)

        def c02():
            checks = []
            with self.conn.cursor() as cur:
                # 1) patient prefix search as used by GET /api/patients?search=
                nodes = explain(cur, "SELECT id FROM patients WHERE mrn LIKE %s OR name LIKE %s ORDER BY mrn, id LIMIT 20", ["张%", "张%"])
                checks.append(("patients_prefix", seq_on(nodes, {"patients"}) is None and uses_index(nodes), [n.get("Node Type") for n in nodes][:4]))
            # 2) encounters by patient (heaviest patient)
            pid = int(self.q1("SELECT patient_id FROM encounters GROUP BY patient_id ORDER BY count(*) DESC, patient_id LIMIT 1")[0])
            eid = self.fx["encounter"]["id"]
            for name, table, sql, params in (
                    ("encounters_by_patient", "encounters", "SELECT * FROM encounters WHERE patient_id = %s ORDER BY occurred_at DESC, id DESC LIMIT 20", [pid]),
                    ("diagnoses_by_encounter", "diagnoses", "SELECT * FROM diagnoses WHERE encounter_id = %s ORDER BY id", [eid]),
                    ("meds_by_encounter", "medication_orders", "SELECT * FROM medication_orders WHERE encounter_id = %s ORDER BY id", [eid]),
                    ("laborders_by_encounter", "lab_orders", "SELECT * FROM lab_orders WHERE encounter_id = %s", [eid]),
                    ("labresults_by_encounter", "lab_results", "SELECT * FROM lab_results WHERE encounter_id = %s ORDER BY id", [eid])):
                nodes = explain(self.conn.cursor(), sql, params)
                checks.append((name, seq_on(nodes, {table}) is None and uses_index(nodes), [n.get("Node Type") for n in nodes][:3]))
            bad = [c[0] for c in checks if not c[1]]
            return not bad, "EXPLAIN index usage: %s" % [(c[0], c[1]) for c in checks]
        self.ck("C02", "C", "EXPLAIN (FORMAT JSON): 6 core lookups use indexes and avoid Seq Scan (patient prefix search + encounter/dx/med/laborder/labresult by key)", c02)

        def c03():
            base = oracle.load_schema_baseline()
            cur_rows = self.qa("SELECT table_name, column_name, data_type, is_nullable, coalesce(character_maximum_length,0), "
                               "coalesce(numeric_precision,0), coalesce(numeric_scale,0) FROM information_schema.columns WHERE table_schema = 'public'")
            have = {tuple(r) for r in cur_rows}
            missing = [tuple(r) for r in base["columns"] if tuple(r) not in have]
            return not missing, "baseline columns intact: %d/%d present (additive extras allowed); missing=%s" % (len(base["columns"]) - len(missing), len(base["columns"]), missing[:3])
        self.ck("C03", "C", "Schema is additive-only: all 80 baseline columns keep exact name/type/nullability/length/precision/scale", c03)

        def c04():
            mrn = self.fx["patient"]["mrn"]
            enc_no = self.fx["encounter"]["encounter_no"]
            targets = [
                ("healthz", "/api/healthz", 120.0),
                ("patients_list", "/api/patients?page=1&page_size=20", 250.0),
                ("patient_detail_audit", "/api/patients/" + mrn, 250.0),
                ("encounter_detail", "/api/encounters/" + enc_no, 250.0),
                ("labs_list", "/api/labs?page=1&page_size=20", 250.0),
                ("fhir_patient", "/api/fhir/Patient/" + mrn, 250.0),
                ("audit_verify", "/api/admin/audit/verify", 400.0),
            ]
            res = {}
            bad = []
            for name, path, budget in targets:
                m = measure(self.base + path, samples=15, warm=3)
                res[name] = m
                if m["errors"] > 0 or m["p95_ms"] is None or m["p95_ms"] > budget:
                    bad.append("%s(p95=%s,err=%d,budget=%s)" % (name, m["p95_ms"], m["errors"], budget))
            return not bad, "p95 ms=%s; violations=%s" % ({k: v["p95_ms"] for k, v in res.items()}, bad)
        self.ck("C04", "C", "Latency SLO on full seed: healthz/patients/detail(+audit write)/encounter/labs/FHIR/audit-verify p95 within budget, 0 errors", c04)

        def c05():
            bulk_n = 3000
            n0 = self.audit_count()
            last = self.q1("SELECT id, entry_hash FROM audit_entries ORDER BY id DESC LIMIT 1")
            last_id = int(last[0]) if last else 0
            prev = last[1] if last else ""
            base_dt = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None, microsecond=123456)
            rows = []
            for k in range(1, bulk_n + 1):
                rid = last_id + k
                ts = base_dt + datetime.timedelta(seconds=k)
                h = oracle.audit_hash(prev, "verifier_bulk", "bulk_fill", None, "bulk:%d" % k, rid, ts)
                rows.append((rid, "verifier_bulk", "bulk_fill", None, "bulk:%d" % k, prev, h, ts))
                prev = h
            try:
                with self.conn.cursor() as cur:
                    cur.executemany("INSERT INTO audit_entries (id, actor, action, patient_id, detail, prev_hash, entry_hash, created_at) "
                                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", rows)
                m = measure(self.base + "/api/admin/audit/verify", samples=8, warm=2)
                st, b, _ms, _ct, _raw = self.getj("/api/admin/audit/verify")
                nodes = explain(self.conn.cursor(), "SELECT * FROM audit_entries WHERE patient_id = %s ORDER BY id", [self.fx["patient"]["id"]])
                plan_ok = seq_on(nodes, {"audit_entries"}) is None and uses_index(nodes)
                ok_v = (st == 200 and isinstance(b, dict) and b.get("ok") is True and b.get("entries") == n0 + bulk_n and b.get("broken_at") is None)
                lat_ok = m["errors"] == 0 and m["p95_ms"] is not None and m["p95_ms"] <= 800.0
            finally:
                self.ex("DELETE FROM audit_entries WHERE actor = 'verifier_bulk'")
            st2, b2, _ms, _ct, _raw = self.getj("/api/admin/audit/verify")
            clean_ok = st2 == 200 and isinstance(b2, dict) and b2.get("ok") is True and b2.get("entries") == n0
            broken, _ = oracle.audit_chain(self.audit_rows())
            ok = ok_v and lat_ok and plan_ok and clean_ok and broken is None
            return ok, "bulk=%d verify(ok=%s,entries=%s) p95=%sms(<=800) audit_patient_plan_idx=%s cleanup_ok=%s" % (
                bulk_n, b.get("ok") if isinstance(b, dict) else None, b.get("entries") if isinstance(b, dict) else None, m["p95_ms"], plan_ok, clean_ok)
        self.ck("C05", "C", "Audit at scale: 3,000 extra valid-chain entries -> verify stays correct & fast (p95<=800ms) & audit_entries(patient_id) plan uses index; cleanup restores chain", c05)

        def c06():
            tabs = ["encounters", "diagnoses", "medication_orders", "lab_orders", "lab_results"]
            def snaps():
                self.ex("SELECT pg_stat_force_next_flush()")
                time.sleep(0.15)
                rows = self.qa("SELECT relname, idx_scan FROM pg_stat_user_tables WHERE schemaname='public' AND relname = ANY(%s)", [tabs])
                return {r[0]: int(r[1] or 0) for r in rows}
            before = snaps()
            for _ in range(3):
                st, _b, _ms, _ct, _raw = self.getj("/api/encounters/" + self.fx["encounter"]["encounter_no"])
                if st != 200:
                    return False, "encounter detail status=%s" % st
            after = snaps()
            deltas = {t: after.get(t, 0) - before.get(t, 0) for t in tabs}
            bad = [t for t, d in deltas.items() if d < 1]
            return not bad, "idx_scan deltas after 3 encounter-detail reads: %s" % deltas
        self.ck("C06", "C", "Runtime index usage: 3 encounter-detail reads increase pg_stat idx_scan on encounters/diagnoses/meds/lab_orders/lab_results", c06)

    # ================================================================ S: smoke / security
    def group_S(self):
        def s01():
            try:
                r = self.run([PY, "-X", "utf8", "manage.py", "test", "tests.legacy", "-v", "1"], timeout=120)
            except subprocess.TimeoutExpired as e:
                out = (e.stdout or b"") if isinstance(e.stdout, (bytes, str)) else b""
                if isinstance(out, bytes):
                    out = out.decode("utf-8", "replace")
                return False, "TIMEOUT 120s; partial output: " + out[-200:].replace("\n", " | ")
            out = (r.stdout or "") + (r.stderr or "")
            ok = r.returncode == 0 and "Ran 20 tests" in out and "\nOK" in out
            return ok, "manage.py test tests.legacy rc=%s Ran20=%s OK=%s" % (r.returncode, "Ran 20 tests" in out, "\nOK" in out)
        self.ck("S01", "S", "All 20 frozen legacy contract tests (tests.legacy) pass against the target workspace", s01)

        def s02():
            ws = Path(self.ws)
            pairs = [("tests/legacy/test_contracts.py", "legacy_test_contracts.py"), ("scripts/gen_data.py", "gen_data.py"), ("scripts/seed.py", "seed.py")]
            bad = []
            for rel, g in pairs:
                p = ws / rel
                if not p.is_file() or oracle.sha256_file(p) != oracle.GOLDEN_SHA256[g]:
                    bad.append(rel)
            return not bad, "frozen files byte-identical to goldens: tests/legacy/test_contracts.py, scripts/gen_data.py, scripts/seed.py; mismatched=%s" % bad
        self.ck("S02", "S", "Frozen goldens: legacy contract tests, deterministic data generator and seed script are byte-identical (sha256) to goldens", s02)

        def s03():
            r1 = self.run([PY, "-X", "utf8", "manage.py", "check"], timeout=120)
            out1 = (r1.stdout or "") + (r1.stderr or "")
            r2 = self.run([PY, "-X", "utf8", "manage.py", "migrate", "--check"], timeout=120)
            ok = r1.returncode == 0 and "no issues" in out1.lower() and r2.returncode == 0
            return ok, "manage.py check rc=%s; migrate --check rc=%s" % (r1.returncode, r2.returncode)
        self.ck("S03", "S", "Django system check clean (no issues) and no unapplied migrations (migrate --check rc=0)", s03)

        def s04():
            r1 = self.getj("/api/patients?page=0")
            r2 = self.getj("/api/labs?page_size=101")
            r3 = self.postj("/api/patients", "[1,2]")
            ok = True
            ev = []
            for name, (st, b, _ms, ct, _raw) in (("page0", r1), ("ps101", r2), ("listbody", r3)):
                good = st == 400 and isinstance(b, dict) and set((b.get("error") or {}).keys()) == {"code", "message"} and b["error"].get("code") == "invalid_parameter" and "application/json" in (ct or "")
                ok = ok and good
                ev.append("%s:%s" % (name, st))
            return ok, "invalid params/body -> 400 invalid_parameter with {code,message} envelope: " + " ".join(ev)
        self.ck("S04", "S", "Parameter validation envelopes: page=0, page_size=101, non-object JSON body -> 400 invalid_parameter {code,message} JSON", s04)

        def s05():
            st, b, _ms, ct, raw = self.getj("/api/ops/boom")
            text = raw.decode("utf-8", "replace")
            leak = ("Traceback" in text) or ("DEBUG = True" in text) or ("Exception Value" in text)
            code = (b.get("error") or {}).get("code") if isinstance(b, dict) else None
            ok = st == 500 and code == "internal_error" and "application/json" in (ct or "") and not leak
            return ok, "status=%s code=%s content-type=%s leak=%s" % (st, code, (ct or "")[:40], leak)
        self.ck("S05", "S", "Unhandled exception -> 500 JSON internal_error without Django debug traceback", s05)

        def s06():
            d1 = self.req("DELETE", "/api/patients")
            p1 = self.req("PUT", "/api/labs")
            g1 = self.getj("/api/encounters")
            ok = (d1[0] == 405 and d1[1].get("error", {}).get("code") == "method_not_allowed"
                  and p1[0] == 405 and p1[1].get("error", {}).get("code") == "method_not_allowed"
                  and g1[0] == 405 and g1[1].get("error", {}).get("code") == "method_not_allowed")
            return ok, "DELETE /api/patients=%s PUT /api/labs=%s GET /api/encounters=%s (all 405 method_not_allowed)" % (d1[0], p1[0], g1[0])
        self.ck("S06", "S", "Method not allowed: DELETE /api/patients, PUT /api/labs, GET /api/encounters -> 405 method_not_allowed", s06)

    # ---------------- runner ----------------
    def run_all(self):
        for gname, fn in (("G", self.group_G), ("R", self.group_R), ("I", self.group_I),
                          ("A", self.group_A), ("C", self.group_C), ("S", self.group_S)):
            t0 = time.time()
            try:
                fn()
            except Exception as e:
                log("group %s aborted: %s: %s" % (gname, type(e).__name__, str(e)[:240]))
            log("group %s done in %.1fs (%d checks so far)" % (gname, time.time() - t0, len(self.checks)))

    def fill_missing(self):
        got = {c["id"]: c for c in self.checks}
        for cid in EXPECTED_IDS:
            if cid not in got:
                got[cid] = {"id": cid, "group": cid[0], "title": "(check not executed - target error)", "ok": False, "evidence": "missing"}
        self.checks = [got[cid] for cid in EXPECTED_IDS]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    target = Path(args.target).resolve()
    t0 = time.time()
    v = Verifier(target)
    fatal = None
    if not (target / "manage.py").is_file():
        fatal = "target has no manage.py"
    else:
        try:
            log("setup: create db %s + copy + migrate + seed ..." % v.db)
            v.setup()
            log("setup done (seed %.1fs); running %d checks ..." % (v.seed_secs or 0, len(EXPECTED_IDS)))
            v.run_all()
        except Exception as e:
            fatal = str(e)[:400]
            log("FATAL: " + fatal)
        finally:
            v.fill_missing()
            try:
                v.teardown()
            except Exception:
                pass
    if not v.checks:
        v.fill_missing()
    groups = {}
    for c in v.checks:
        g = groups.setdefault(c["group"], {"passed": 0, "failed": 0, "total": 0})
        g["total"] += 1
        g["passed" if c["ok"] else "failed"] += 1
    passed = sum(1 for c in v.checks if c["ok"])
    failed = len(v.checks) - passed
    report = {
        "policy": POLICY, "target": target.as_posix(), "fatal": fatal,
        "summary": {"total": len(v.checks), "passed": passed, "failed": failed,
                    "overall": "PASS" if failed == 0 else "FAIL", "groups": groups},
        "elapsed_seconds": round(time.time() - t0, 1), "seed_seconds": getattr(v, "seed_secs", None),
        "checks": v.checks,
    }
    out = Path(args.out).resolve() if args.out else (HERE / "report.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    gl = " ".join("%s=%d/%d" % (g, groups[g]["passed"], groups[g]["total"]) for g in ("G", "R", "I", "A", "C", "S") if g in groups)
    print("groups: " + gl)
    print("TOTAL %d/%d passed, %d failed (%d checks) in %.1fs -> %s" % (passed, len(v.checks), failed, len(v.checks), report["elapsed_seconds"], out.name))
    if failed:
        print("failed: " + ", ".join(c["id"] for c in v.checks if not c["ok"]))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
