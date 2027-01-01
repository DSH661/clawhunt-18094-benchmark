"""ClinicEMR 基层诊所 EMR 平台 settings（initial 基线）。

配置全部来自环境变量（生产化默认值）：
  EMR_DB_NAME / EMR_DB_HOST / EMR_DB_PORT / EMR_DB_USER / EMR_DB_PASSWORD
  EMR_DEBUG（默认 0）、EMR_SECRET_KEY、EMR_ALLOWED_HOSTS（默认 *，本机验证用）
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get("EMR_SECRET_KEY", "dev-only-insecure-emr-key-change-me")
DEBUG = os.environ.get("EMR_DEBUG", "0") == "1"
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("EMR_ALLOWED_HOSTS", "*").split(",") if h.strip()] or ["*"]
INSTALLED_APPS = ["records"]
MIDDLEWARE = ["django.middleware.common.CommonMiddleware"]
ROOT_URLCONF = "emr_site.urls"
WSGI_APPLICATION = "emr_site.wsgi.application"
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("EMR_DB_NAME", "emr_dev"),
        "USER": os.environ.get("EMR_DB_USER", "postgres"),
        "PASSWORD": os.environ.get("EMR_DB_PASSWORD", ""),
        "HOST": os.environ.get("EMR_DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("EMR_DB_PORT", "54330"),
        "CONN_MAX_AGE": 0,
        "OPTIONS": {},
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = False
APPEND_SLASH = False
DATA_UPLOAD_MAX_MEMORY_SIZE = 1048576
