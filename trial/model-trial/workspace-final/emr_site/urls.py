"""ClinicEMR URL 路由（initial 基线：只有 R0 基线接口，R1/R2/R3 能力尚未启用）。"""
from django.http import JsonResponse
from django.urls import path

from records import views


def handler404(request, exception=None):
    return JsonResponse({"error": {"code": "not_found", "message": "route not found"}}, status=404)


def handler500(request):
    return JsonResponse({"error": {"code": "internal_error", "message": "internal server error"}}, status=500)


handler404 = handler404
handler500 = handler500

urlpatterns = [
    path("api/healthz", views.healthz),
    path("api/patients", views.patients_collection),
    path("api/patients/<str:mrn>", views.patient_detail),
    path("api/patients/<str:mrn>/encounters", views.patient_encounters),
    path("api/patients/<str:mrn>/allergies", views.patient_allergies),
    path("api/encounters", views.encounters_collection),
    path("api/encounters/<str:encounter_no>", views.encounter_detail),
    path("api/encounters/<str:encounter_no>/diagnoses", views.encounter_diagnoses),
    path("api/encounters/<str:encounter_no>/medications", views.encounter_medications),
    path("api/encounters/<str:encounter_no>/laborders", views.encounter_laborders),
    path("api/encounters/<str:encounter_no>/finalize", views.encounter_finalize),
    path("api/laborders/<int:lab_order_id>/result", views.lab_result_create),
    path("api/labs", views.labs_collection),
    path("api/fhir/Patient/<str:mrn>", views.fhir_patient),
    path("api/admin/audit/verify", views.admin_audit_verify),
    path("api/ops/boom", views.ops_boom),
]
