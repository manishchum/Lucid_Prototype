import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"

load_dotenv(dotenv_path=ENV_PATH, override=True)





def clean_env_value(name: str, default: str = "") -> str:
    value = os.getenv(name, default) or ""
    value = value.strip().strip('"').strip("'")
    if value.lower().startswith("bearer "):
        value = value[7:].strip()
    return value

APP_ENV = clean_env_value("ENV", "development").lower()

IS_PRODUCTION = APP_ENV == "production"
IS_DEVELOPMENT = APP_ENV == "development"

# Server configuration
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8000"))

# Supabase configuration
SUPABASE_URL = os.getenv("NEXT_PUBLIC_SUPABASE_URL")
SUPABASE_KEY = os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY") or os.getenv("SUPABASE_ANON_KEY")

# Gemini configuration
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# Frontend URL & multi-tenant domains for CORS
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")
CORS_ALLOWED_DOMAINS = clean_env_value("CORS_ALLOWED_DOMAINS", "workfloww.ai")

# OpenAI configuration
OPENAI_API_KEY = clean_env_value("OPENAI_API_KEY")

OPENAI_ASSISTANT_ID = os.getenv("OPENAI_ASSISTANT_ID")
OPENAI_REALTIME_MODEL = os.getenv("OPENAI_REALTIME_MODEL")

# CloudConvert configuration
CLOUDCONVERT_API_KEY = os.getenv("CLOUDCONVERT_API_KEY")

# Internal API configuration
INTERNAL_API_BASE_URL = os.getenv("INTERNAL_API_BASE_URL")

# WhatsApp Business API configuration (Meta & DoveSoft)
WHATSAPP_BUSINESS_ACCOUNT_ID = os.getenv("WHATSAPP_BUSINESS_ACCOUNT_ID")
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
WHATSAPP_API_TOKEN = os.getenv("WHATSAPP_API_TOKEN")
WHATSAPP_API_VERSION = os.getenv("WHATSAPP_API_VERSION", "v18.0")
WHATSAPP_WEBHOOK_VERIFY_TOKEN = os.getenv("WHATSAPP_WEBHOOK_VERIFY_TOKEN", "verify_token_12345")

# DoveSoft WhatsApp API Configuration
DOVESOFT_WHATSAPP_URL = os.getenv("DOVESOFT_WHATSAPP_URL", "https://api.dovesoft.io/REST/directApi/message")
DOVESOFT_WABA_NUMBER = os.getenv("DOVESOFT_WABA_NUMBER", "918448555602")
DOVESOFT_API_KEY = clean_env_value("DOVESOFT_API_KEY")
DOVESOFT_WHATSAPP_DEFAULT_TEMPLATE = os.getenv("DOVESOFT_WHATSAPP_DEFAULT_TEMPLATE", "lucid_video")
DOVESOFT_WHATSAPP_TEXT_TEMPLATE = os.getenv("DOVESOFT_WHATSAPP_TEXT_TEMPLATE", "lucid_audio")
DOVESOFT_WHATSAPP_AUDIO_TEMPLATE = os.getenv("DOVESOFT_WHATSAPP_AUDIO_TEMPLATE", "lucid_audio1")
DOVESOFT_WHATSAPP_IMAGE_TEMPLATE = os.getenv("DOVESOFT_WHATSAPP_IMAGE_TEMPLATE", "lucid_image")
DOVESOFT_WHATSAPP_VIDEO_TEMPLATE = os.getenv("DOVESOFT_WHATSAPP_VIDEO_TEMPLATE", "lucid_video")

EMBEDDING_MODEL_NAME = "BAAI/bge-large-en-v1.5"
DEVICE = "cuda" if os.getenv("USE_CUDA", "false").lower() == "true" else "cpu"
TOP_K = 5

# Sarvam Voice Agents configuration (backend-only)
SARVAM_API_KEY = clean_env_value("SARVAM_API_KEY")
SARVAM_ORG_ID = clean_env_value("SARVAM_ORG_ID")
SARVAM_WORKSPACE_ID = clean_env_value("SARVAM_WORKSPACE_ID")
SARVAM_APPS_BASE_URL = clean_env_value("SARVAM_APPS_BASE_URL", "https://apps.sarvam.ai/api")
SARVAM_WEBHOOK_SIGNING_SECRET = clean_env_value("SARVAM_WEBHOOK_SIGNING_SECRET")
SARVAM_WEBHOOK_AUTH_TOKEN = clean_env_value("SARVAM_WEBHOOK_AUTH_TOKEN")
SARVAM_WEBHOOK_AUTH_MODE = clean_env_value("SARVAM_WEBHOOK_AUTH_MODE", "signed").lower()
SARVAM_WEBHOOK_MAX_BODY_BYTES = int(clean_env_value("SARVAM_WEBHOOK_MAX_BODY_BYTES", "1048576") or "1048576")
SARVAM_WEBHOOK_MAX_RETRIES = int(clean_env_value("SARVAM_WEBHOOK_MAX_RETRIES", "5") or "5")
