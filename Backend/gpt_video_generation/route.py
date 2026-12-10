import os
import re
import json
import uuid as uuid_lib
import base64
import tempfile
import shutil
import datetime
import asyncio
from typing import Any, Dict, List, Optional
import torch
import httpx
# from huggingface_hub import InferenceClient
from PIL import Image
from fastapi import APIRouter, Request, Depends
from fastapi.responses import JSONResponse
from fastapi.concurrency import run_in_threadpool
from utils.auth import RequestAuth, get_request_auth_required, get_request_auth_optional, get_effective_company_id, require_addon, get_request_auth_gradual, assert_module_access_if_known
from fastapi import HTTPException
from ai.ai_gateway import AI
from ai.cost_calculator import CostCalculator
from ai.model_manager import ModelManager
from ai.types import AIRequest, UsageLog
from ai.usage_tracker import UsageTracker

router = APIRouter(dependencies=[Depends(require_addon("lucid_studio_video"))])

# from supabase import create_client, Client
from utils.supabase_client import supabase, supabase_admin

from google.cloud import texttospeech

import ffmpeg  # ffmpeg-python
import subprocess
import shutil
# from diffusers import FluxPipeline
try:
    from diffusers import AutoPipelineForText2Image
except ImportError as exc:
    AutoPipelineForText2Image = None
    print(f"[VIDEO] diffusers image pipeline unavailable; using fallback backgrounds: {exc}")
from playwright.sync_api import sync_playwright

# ------------------------------------------------------------------
# FFMPEG PATH RESOLUTION
# ------------------------------------------------------------------
try:
    import static_ffmpeg
    FFMPEG_PATH, FFPROBE_PATH = static_ffmpeg.run.get_or_fetch_platform_executables_else_raise()
    print(f"[VIDEO] Using static-ffmpeg at: {FFMPEG_PATH}")
    print(f"[VIDEO] Using static-ffprobe at: {FFPROBE_PATH}")
except ImportError:
    try:
        import imageio_ffmpeg
        FFMPEG_PATH = imageio_ffmpeg.get_ffmpeg_exe()
        FFPROBE_PATH = shutil.which("ffprobe")
        print(f"[VIDEO] Using imageio-ffmpeg at: {FFMPEG_PATH}")
        if FFPROBE_PATH:
            print(f"[VIDEO] ffprobe found at: {FFPROBE_PATH}")
    except ImportError:
        FFMPEG_PATH = shutil.which("ffmpeg")
        FFPROBE_PATH = shutil.which("ffprobe")
        if FFMPEG_PATH:
            print(f"[VIDEO] Using system ffmpeg at: {FFMPEG_PATH}")

if not FFMPEG_PATH:
    print("[WARNING] ffmpeg not found. Install: pip install static-ffmpeg")
if not FFPROBE_PATH:
    print("[WARNING] ffprobe not found. Duration detection will use defaults.")

# ------------------------------------------------------------------
# NEXT CONFIG (equivalent)
# ------------------------------------------------------------------
runtime = "nodejs"
dynamic = "force-dynamic"

# ------------------------------------------------------------------
# SUPABASE INIT
# ------------------------------------------------------------------
# supabase: Client = create_client(
#     os.environ["NEXT_PUBLIC_SUPABASE_URL"],
#     os.environ["SUPABASE_SERVICE_ROLE_KEY"]
# )

BUCKET = "module-visuals"

# ------------------------------------------------------------------
# GOOGLE CREDS INIT
# ------------------------------------------------------------------
base64Key = os.environ.get("GOOGLE_TTS_JSON")
if base64Key:
    try:
        decoded = base64.b64decode(base64Key).decode("utf-8")
        tempPath = os.path.join(tempfile.gettempdir(), f"google-credentials-{int(datetime.datetime.now().timestamp()*1000)}.json")
        with open(tempPath, "w", encoding="utf-8") as f:
            f.write(decoded)

        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = tempPath
        print("[VIDEO API] Google credentials loaded")
    except Exception as e:
        print("[VIDEO API] Failed to decode/write GOOGLE_TTS_JSON:", e)
else:
    print("[VIDEO API] GOOGLE_TTS_JSON not set.")
    
# HF_CLIENT = InferenceClient(
#     provider="hf-inference",
#     api_key=os.environ.get("HF_TOKEN")
# )
if not os.environ.get("HF_TOKEN"):
    print("[FLUX] Warning: hf token not configured")

# ------------------------------------------------------------------
# FFmpeg PATH RESOLUTION (best effort mimic)
# ------------------------------------------------------------------
# In Node: ffmpeg-static, ffprobe-static.
# In Python: assumes ffmpeg/ffprobe are installed in system PATH.
# This keeps functionality same (pipeline works).
# ------------------------------------------------------------------


# ------------------------------------------------------------------
# HELPERS
# ------------------------------------------------------------------
IMAGE_PIPE = None

def get_image_pipeline():
    global IMAGE_PIPE

    if IMAGE_PIPE is None:

        if AutoPipelineForText2Image is None:
            print("[VIDEO] SDXL pipeline unavailable; using fallback background.")
            return None

        print("Loading SDXL Turbo...")

        try:
            IMAGE_PIPE = AutoPipelineForText2Image.from_pretrained(
                "stabilityai/sdxl-turbo",
                torch_dtype=torch.float32
            )
            IMAGE_PIPE.enable_attention_slicing()
        except Exception as exc:
            print(f"[VIDEO] SDXL pipeline load failed; using fallback backgrounds: {exc}")
            IMAGE_PIPE = False
            return None

        print("SDXL Loaded.")

    return IMAGE_PIPE

async def ensureBucketExists():
    try:
        # listBuckets equivalent
        buckets = supabase_admin.storage.list_buckets()
        if buckets is None:
            return {"ok": False, "error": "List buckets failed: empty response"}

        exists = False
        for b in buckets:
            if b.get("name") == BUCKET:
                exists = True
                break

        if exists:
            return {"ok": True}

        # createBucket equivalent
        # supabase-py storage API differs, but this tries to mimic behavior.
        supabase_admin.storage.create_bucket(BUCKET, options={
            "public": True,
            "file_size_limit": "200MB"
        })

        return {"ok": True}

    except Exception as e:
        return {"ok": False, "error": str(e) or "Unknown error creating bucket"}


SUPPORTED_VIDEO_LANGUAGE_CODES = {
    "en",
    "hinglish",
    "de",
    "ru",
    "fr",
    "it",
    "es",
    "pl",
    "uk",
    "ro",
    "nl",
    "bn",
    "ta",
    "te",
    "mr",
    "kn",
    "pa",
    "gu",
    "ur",
    "or",
}

LANGUAGE_ALIAS_TO_CODE = {
    "english": "en",
    "en": "en",
    "hindi": "hinglish",
    "hi": "hinglish",
    "hinglish": "hinglish",
    "german": "de",
    "de": "de",
    "russian": "ru",
    "ru": "ru",
    "french": "fr",
    "fr": "fr",
    "italian": "it",
    "it": "it",
    "spanish": "es",
    "es": "es",
    "polish": "pl",
    "pl": "pl",
    "ukrainian": "uk",
    "uk": "uk",
    "romanian": "ro",
    "ro": "ro",
    "dutch": "nl",
    "nl": "nl",
    "bengali": "bn",
    "bn": "bn",
    "tamil": "ta",
    "ta": "ta",
    "telugu": "te",
    "te": "te",
    "marathi": "mr",
    "mr": "mr",
    "kannada": "kn",
    "kn": "kn",
    "punjabi": "pa",
    "pa": "pa",
    "gujarati": "gu",
    "gu": "gu",
    "urdu": "ur",
    "ur": "ur",
    "odia": "or",
    "or": "or",
}

LANGUAGE_CODE_TO_SUFFIX = {
    "en": "",
    "hinglish": "hinglish",
    "de": "german",
    "ru": "russian",
    "fr": "french",
    "it": "italian",
    "es": "spanish",
    "pl": "polish",
    "uk": "ukrainian",
    "ro": "romanian",
    "nl": "dutch",
    "bn": "bengali",
    "ta": "tamil",
    "te": "telugu",
    "mr": "marathi",
    "kn": "kannada",
    "pa": "punjabi",
    "gu": "gujarati",
    "ur": "urdu",
    "or": "odia",
}

LANGUAGE_CODE_TO_GOOGLE_TTS_LOCALE = {
    "en": "en-IN",
    "hinglish": "hi-IN",
    "de": "de-DE",
    "ru": "ru-RU",
    "fr": "fr-FR",
    "it": "it-IT",
    "es": "es-ES",
    "pl": "pl-PL",
    "uk": "uk-UA",
    "ro": "ro-RO",
    "nl": "nl-NL",
    "bn": "bn-IN",
    "ta": "ta-IN",
    "te": "te-IN",
    "mr": "mr-IN",
    "kn": "kn-IN",
    "pa": "pa-IN",
    "gu": "gu-IN",
    "ur": "ur-IN",
    "or": "or-IN",
}

LANGUAGE_CODE_TO_DISPLAY_NAME = {
    "en": "English",
    "hinglish": "Hinglish",
    "de": "German",
    "ru": "Russian",
    "fr": "French",
    "it": "Italian",
    "es": "Spanish",
    "pl": "Polish",
    "uk": "Ukrainian",
    "ro": "Romanian",
    "nl": "Dutch",
    "bn": "Bengali",
    "ta": "Tamil",
    "te": "Telugu",
    "mr": "Marathi",
    "kn": "Kannada",
    "pa": "Punjabi",
    "gu": "Gujarati",
    "ur": "Urdu",
    "or": "Odia",
}


def normalizeLanguageCode(language: str) -> str:
    if not language:
        return "en"
    normalized = str(language).strip().lower().replace("-", "_")
    return LANGUAGE_ALIAS_TO_CODE.get(normalized, "en")


def getLocalizedFieldSuffix(language: str) -> str:
    normalized = normalizeLanguageCode(language)
    return LANGUAGE_CODE_TO_SUFFIX.get(normalized, "")


def getLocalizedFieldName(language: str, kind: str) -> str:
    suffix = getLocalizedFieldSuffix(language)
    if kind == "video":
        return "video_url" if not suffix else f"video_url_{suffix}"
    return "video_url" if not suffix else f"video_url_{suffix}"


def getGoogleTtsVoiceName(language: str) -> Optional[str]:
    normalized = normalizeLanguageCode(language)
    if normalized == "en":
        return "en-US-Standard-J"
    if normalized == "hinglish":
        return "hi-IN-Neural2-B"
    return None


def getLanguageDisplayName(language: str) -> str:
    normalized = normalizeLanguageCode(language)
    return LANGUAGE_CODE_TO_DISPLAY_NAME.get(normalized, normalized.capitalize())


def isTranslationSuspicious(original: str, translated: str, target_language: str) -> bool:
    if not translated:
        return True

    normalized_target = normalizeLanguageCode(target_language)
    if normalized_target in {"kn", "bn", "ta", "te", "mr", "pa", "gu", "ur", "or", "uk", "ru", "fr", "de", "es", "it", "pl", "ro", "nl"}:
        # For non-English languages, ensure the translation is not purely ASCII when the script should use native characters.
        if not re.search(r"[^\u0000-\u007F]", translated):
            return True

    return False


# async def translateScriptToLanguage(script: str, target_language: str) -> str:
#     if not script:
#         return ""
#     language_name = getLanguageDisplayName(target_language)
#     api_key = os.environ.get("GEMINI_API_KEY")
#     if not api_key:
#         raise Exception("GEMINI_API_KEY is not configured for script translation")

#     async def request_translation(prompt_text: str) -> str:
#         async with httpx.AsyncClient(timeout=300) as client:
#             res = await client.post(
#                 f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-pro-preview:generateContent?key={api_key}",
#                 headers={"Content-Type": "application/json"},
#                 json={
#                     "contents": [
#                         {
#                             "role": "user",
#                             "parts": [{"text": prompt_text}]
#                         }
#                     ],
#                     "generationConfig": {
#                         "temperature": 0.0,
#                         "maxOutputTokens": 4096
#                     }
#                 }
#             )

#         if res.status_code < 200 or res.status_code >= 300:
#             raise Exception(f"Script translation failed: {res.status_code} {res.text}")

#         payload = res.json()
#         translated = (
#             (payload.get("candidates") or [{}])[0]
#             .get("content", {})
#             .get("parts", [{}])[0]
#             .get("text", "")
#         )
#         if not translated:
#             raise Exception("Script translation returned no text")

#         return translated.strip()

#     prompt = (
#         f"Translate the following English text into {language_name}. "
#         "Do not omit any sentences or shorten the text. "
#         "Use the target language script where applicable. "
#         "Return only a JSON object with a single field named \"translation\". "
#         "Do not include any extra explanation.\n\n"
#         f"Text:\n{script}"
#     )

#     translated = await request_translation(prompt)
#     if translated.startswith("{"):
#         try:
#             parsed = json.loads(translated)
#             translated = str(parsed.get("translation", "")).strip()
#         except Exception:
#             pass

#     if isTranslationSuspicious(script, translated, target_language):
#         fallback_prompt = (
#             f"Translate the entire English text below into {language_name}. "
#             "Do not omit any part of the source text. "
#             "Translate sentence by sentence and preserve the original meaning. "
#             "Return only a JSON object with key \"translation\" and no extra commentary.\n\n"
#             f"Text:\n{script}"
#         )
#         translated = await request_translation(fallback_prompt)
#         if translated.startswith("{"):
#             try:
#                 parsed = json.loads(translated)
#                 translated = str(parsed.get("translation", "")).strip()
#             except Exception:
#                 pass

#         if isTranslationSuspicious(script, translated, target_language):
#             raise Exception(
#                 f"Translation into {language_name} appears incomplete or invalid. "
#                 "Please check the GEMINI_API_KEY and the translation prompt."
#             )

#     return translated

async def translateScriptToLanguage(
    script: str,
    target_language: str,
    company_id: str,
    user_id: str,
) -> str:
    if not script:
        return ""

    language_name = getLanguageDisplayName(target_language)

    print(
        f"[VIDEO] Translating script via AI Gateway "
        f"(language: {language_name})..."
    )

    ai_response = await AI.execute(
        AIRequest(
            feature="video_script_translation",
            company_id=str(company_id),
            user_id=str(user_id),
            route="/gpt-video",
            prompt_type="default",
            variables={
                "languageName": language_name,
                "script": script,
            },
            response_format="text",
        )
    )

    if not ai_response or not ai_response.content:
        raise Exception(
            f"Video script translation returned empty response "
            f"for language {language_name}"
        )

    translated = str(ai_response.content).strip()

    print(
        "[VIDEO] Translation AI Gateway:",
        ai_response.provider,
        ai_response.model,
        "prompt_version=",
        ai_response.prompt_version,
    )

    print(
        "[VIDEO] Translation response length:",
        len(translated),
    )

    if translated.startswith("{"):
        try:
            parsed = json.loads(translated)
            translated = str(
                parsed.get("translation", "")
            ).strip()
        except Exception:
            pass

    if not translated:
        raise Exception(
            f"Video script translation returned empty translation "
            f"for language {language_name}"
        )

    if isTranslationSuspicious(
        script,
        translated,
        target_language,
    ):
        print(
            f"[VIDEO] Warning: translation for {language_name} "
            "appears suspicious"
        )

    return translated

async def getCompanySubscriptionAddonsForProcessedModule(processedModuleId: str) -> list:
    try:
        pm_res = (
            supabase
            .table("processed_modules")
            .select("original_module_id")
            .eq("processed_module_id", processedModuleId)
            .maybe_single()
            .execute()
        )
        pm_data = getattr(pm_res, "data", None)
        if not pm_data or not pm_data.get("original_module_id"):
            return []

        original_module_id = pm_data.get("original_module_id")
        tm_res = (
            supabase
            .table("training_modules")
            .select("company_id")
            .eq("module_id", original_module_id)
            .maybe_single()
            .execute()
        )
        tm_data = getattr(tm_res, "data", None)
        if not tm_data or not tm_data.get("company_id"):
            return []

        company_res = (
            supabase
            .table("companies")
            .select("subscription_addons")
            .eq("company_id", tm_data.get("company_id"))
            .maybe_single()
            .execute()
        )
        company_data = getattr(company_res, "data", None)
        return company_data.get("subscription_addons", []) if isinstance(company_data, dict) else []
    except Exception as e:
        print("[VIDEO] Failed to fetch company subscription addons:", e)
        return []


def getCompanyAllowedLanguageCodes(addons: list) -> set:
    if not isinstance(addons, list) or len(addons) == 0:
        return {"en", "hinglish"}

    normalized_codes = set()
    for addon in addons:
        if not addon:
            continue
        code = normalizeLanguageCode(str(addon))
        if code in SUPPORTED_VIDEO_LANGUAGE_CODES:
            normalized_codes.add(code)

    return normalized_codes if normalized_codes else {"en", "hinglish"}

# ------------------------------------------------------------------
# Scene:
# {
#   title: string;
#   spoken_script: string;
#   slide_bullets: string[];
#   visual_prompt: string;
# }
Scene = Dict[str, Any]


# ------------------------------------------------------------------
# 1. PLAN SCENES (OPENAI)
# ------------------------------------------------------------------
def extract_json_array(text: str):
    # Remove markdown code fences if present
    text = re.sub(r"```json|```", "", text).strip()

    # Find first [ and last ]
    start = text.find("[")
    end = text.rfind("]")

    if start == -1 or end == -1 or end <= start:
        return None

    json_str = text[start:end+1]

    try:
        return json.loads(json_str)
    except Exception as e:
        print("[JSON PARSE ERROR]", e)
        print("[BAD JSON STRING]", json_str[:1000])
        return None

# async def planScenes(content: str) -> List[Scene]:
#     async with httpx.AsyncClient(timeout=300) as client:
#         res = await client.post(
#     "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-pro-preview:generateContent",
#     params={"key": os.environ.get("GEMINI_API_KEY")},
#     headers={"Content-Type": "application/json"},
#     json={
#         "contents": [
#             {
#                 "role": "user",
#                 "parts": [{
#                     "text": f"""
# You are a master AI instructor specializing in NotebookLM-style deep dives. You synthesize complex information into engaging narratives.

# Create a deep-dive, conversational instructor-led video script based on the modules provided.

# For each scene, provide:
# 1. title
# 2. spoken_script (in English)
# 3. hinglish_script (in conversational Hinglish - a mix of Hindi and English written in Latin script)
# 4. slide_bullets (2-3 bullets)
# 5. visual_prompt (no text, no human faces)

# CRITICAL: Return JSON ONLY.
# [
#   {{
#     "title": "...",
#     "spoken_script": "...",
#     "hinglish_script": "...",
#     "slide_bullets": ["...", "..."],
#     "visual_prompt": "..."
#   }}
# ]

# CONTENT:
# {content}
# """
#                 }]
#             }
#         ],
#         "generationConfig": {
#             "temperature": 0.3,
#             "maxOutputTokens": 20486
#         }
#     }
# )

    
#     print(res)
#     if res.status_code < 200 or res.status_code >= 300:
#         raise Exception("OpenAI scene planning failed")

#     json_data = res.json()
#     rawText = ""
#     try:
#         rawText = (json_data.get("candidates") or [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "") or ""
#     except Exception:
#         rawText = ""

#     scenes = extract_json_array(rawText)

#     if not scenes:
#         print("[Gemini RAW OUTPUT]", rawText[:2000])
#         raise Exception("No JSON array found from Gemini response")

#     return scenes

async def planScenes(
    content: str,
    company_id: str,
    user_id: str,
) -> List[Scene]:

    print("[VIDEO] Calling AI Gateway for scene planning")

    ai_response = await AI.execute(
        AIRequest(
            feature="video_scene_generation",
            company_id=str(company_id),
            user_id=str(user_id),
            route="/gpt-video",
            prompt_type="default",
            variables={
                "content": content,
            },
            response_format="text",
        )
    )

    if not ai_response or not ai_response.content:
        raise Exception(
            "Video scene planning returned empty AI response."
        )

    raw_text = str(ai_response.content).strip()

    print(
        "[VIDEO] Scene planning AI Gateway:",
        ai_response.provider,
        ai_response.model,
        "prompt_version=",
        ai_response.prompt_version,
    )

    print(
        "[VIDEO] Scene planning response length:",
        len(raw_text),
    )

    scenes = extract_json_array(raw_text)

    if not scenes:
        print(
            "[VIDEO] Scene planning raw output:",
            raw_text[:2000]
        )
        raise Exception(
            "No valid JSON scene array returned from AI Gateway"
        )

    if not isinstance(scenes, list):
        raise Exception(
            "Video scene planner returned invalid scene structure"
        )

    return scenes

# ------------------------------------------------------------------
# 2. IMAGEN (Fallback to placeholder on failure)
# ------------------------------------------------------------------
# async def generateImagenImage(prompt: str, outFile: str):
#     try:
#         key = os.environ.get("GEMINI_API_KEY")
#         print(f"[IMAGEN] Generating with prompt: {prompt}")

#         # Try Gemini API first
#         async with httpx.AsyncClient(timeout=300) as client:
#             res = await client.post(
#                 f"https://generativelanguage.googleapis.com/v1/models/gemini-3.1-pro-preview:generateContent?key={key}",
#                 headers={"Content-Type": "application/json"},
#                 json={
#                     "contents": [{
#                         "parts": [{
#                             "text": f"Generate image: {prompt}. Respond with: IMAGE_GENERATION_NOT_AVAILABLE"
#                         }]
#                     }]
#                 }
#             )

#         if res.status_code >= 200 and res.status_code < 300:
#             # Since Gemini text models can't generate images, we'll create a placeholder
#             print("[IMAGEN] API not available, using placeholder")
#         else:
#             print(f"[IMAGEN] API call failed: {res.status_code}")
        
#         # Create placeholder image instead of failing
#         print(f"[IMAGEN] Creating placeholder for: {outFile}")
#         # Don't create file - let fallback system handle it
#         return

#     except Exception as e:
#         print(f"[IMAGEN] generation error: {e}")
#         # Don't create file - let fallback system handle it
#         return


async def generateImagenImage(prompt, outFile):
    pipe = get_image_pipeline()

    if not pipe:
        return False

    try:
        image = await run_in_threadpool(
            lambda: pipe(
                    prompt=(
                        prompt
                        + ", ultra realistic"
                        + ", corporate training"
                        + ", highly detailed"
                        + ", cinematic lighting"
                        + ", no text"
                        + ", 16:9"
                    ),
                    guidance_scale=0.0,
                    num_inference_steps=2,
                ).images[0]
        )

        image = image.resize((1280, 720))
        image.save(outFile)
        return True
    except Exception as exc:
        print(f"[VIDEO] Scene image generation failed; using fallback background: {exc}")
        return False
    
# ------------------------------------------------------------------
# FALLBACK ASSETS
# ------------------------------------------------------------------
def renderFallbackAssets_sync(dir: str):
    print("[Fallback] Generating fallback background and avatar...")
    bgPath = os.path.join(dir, "fallback-bg.png")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"]
        )
        try:
            page = browser.new_page()

            page.set_viewport_size({"width": 1280, "height": 720})
            page.set_content(
                "<body style=\"margin:0; background: linear-gradient(135deg, #f8fafc, #e2e8f0); width:1280px; height:720px;\"></body>"
            )
            page.screenshot(path=bgPath)
            print(f"[Fallback] Background saved: {bgPath}")

            page.set_viewport_size({"width": 1, "height": 1})
            page.set_content("<body style=\"margin:0; background: transparent;\"></body>")
            fallbackAvatar = os.path.join(dir, "fallback-av.png")
            page.screenshot(path=fallbackAvatar, omit_background=True)

            return {"bgPath": bgPath, "fallbackAvatar": fallbackAvatar}
        finally:
            browser.close()


async def renderFallbackAssets(dir: str):
    return await run_in_threadpool(renderFallbackAssets_sync, dir)


async def generateAvatarImage(dir: str) -> str:
    avatarPath = os.path.join(dir, "avatar.png")
    await generateImagenImage(
        "A professional, high-definition 3D render of a friendly AI instructor avatar, chest-up shot, wearing modern casual professional attire, soft studio lighting, solid neutral background",
        avatarPath
    )
    return avatarPath


# ------------------------------------------------------------------
# GOOGLE TTS
# ------------------------------------------------------------------
async def generateTTSAudio(
    script: str,
    outFile: str,
    language_code: str = "en-IN",
    voice_name: Optional[str] = None,
    company_id: Optional[str] = None,
    user_id: Optional[str] = None,
) -> float:
    start = asyncio.get_running_loop().time()
    ttsClient = texttospeech.TextToSpeechClient()

    voice_params: Dict[str, Any] = {"language_code": language_code}
    if voice_name:
        voice_params["name"] = voice_name

    response = ttsClient.synthesize_speech(
        input=texttospeech.SynthesisInput(text=script),
        voice=texttospeech.VoiceSelectionParams(**voice_params),
        audio_config=texttospeech.AudioConfig(
            audio_encoding=texttospeech.AudioEncoding.MP3,
            speaking_rate=1.0
        )
    )

    if not response.audio_content:
        raise Exception("TTS failed")

    if company_id and user_id:
        try:
            tts_model = ModelManager.get("video_tts_generation")
            input_units = len(script)
            cost_usd, cost_inr = CostCalculator.calculate(
                input_tokens=input_units,
                output_tokens=0,
                input_cost_per_million=tts_model.input_cost_per_million,
                output_cost_per_million=tts_model.output_cost_per_million,
            )
            UsageTracker.log(
                UsageLog(
                    company_id=str(company_id),
                    user_id=str(user_id),
                    feature_id=tts_model.feature_id,
                    provider=tts_model.provider,
                    model=tts_model.model,
                    route="/gpt-video/tts",
                    prompt_version=0,
                    input_tokens=input_units,
                    output_tokens=0,
                    total_tokens=input_units,
                    cost_usd=cost_usd,
                    cost_inr=cost_inr,
                    latency_ms=int((asyncio.get_running_loop().time() - start) * 1000),
                    status="success",
                )
            )
        except Exception as exc:
            print(f"[VIDEO] TTS usage log failed: {type(exc).__name__}: {exc}")

    with open(outFile, "wb") as f:
        f.write(response.audio_content)

    # ffprobe duration (exact equivalent)
    try:
        if not FFPROBE_PATH:
            duration = 5.0
        else:
            result = subprocess.run(
                [FFPROBE_PATH, "-v", "error", "-show_entries", "format=duration", "-of", "json", outFile],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
            d = json.loads(result.stdout or "{}")
            duration = float(d.get("format", {}).get("duration") or 5)
    except Exception:
        duration = 5.0

    if company_id and user_id:
        try:
            tts_model = ModelManager.get("video_tts_generation", use_cache=False)
            character_count = len(script)
            cost_usd, cost_inr = CostCalculator.calculate(
                input_tokens=character_count,
                output_tokens=0,
                input_cost_per_million=tts_model.input_cost_per_million,
                output_cost_per_million=tts_model.output_cost_per_million,
            )
            UsageTracker.log(
                UsageLog(
                    company_id=str(company_id),
                    user_id=str(user_id),
                    feature_id=tts_model.feature_id,
                    provider=tts_model.provider,
                    model=tts_model.model,
                    route="/gpt-video/tts",
                    prompt_version=0,
                    input_tokens=0,
                    output_tokens=0,
                    total_tokens=0,
                    cost_usd=cost_usd,
                    cost_inr=cost_inr,
                    latency_ms=int((asyncio.get_running_loop().time() - start) * 1000),
                    status="success",
                    usage_quantity=character_count,
                    usage_unit="characters",
                    duration_seconds=duration,
                )
            )
            print(
                f"[VIDEO] TTS usage logged: characters={character_count}, "
                f"duration_seconds={duration}, cost_usd={cost_usd}"
            )
        except Exception as exc:
            print(f"[VIDEO] TTS usage log failed: {type(exc).__name__}: {exc}")

    return duration


# ------------------------------------------------------------------
# SLIDE RENDER
# ------------------------------------------------------------------
def renderSlide_sync(scene: Scene, index: int, dir: str) -> str:
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"]
        )
        try:
            page = browser.new_page()
            page.set_viewport_size({"width": 1280, "height": 720})

            html = f"""
                <html>

                <head>

                <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;700;800&family=Outfit:wght@700;800&display=swap" rel="stylesheet">

                <style>

                *{{
                box-sizing:border-box;
                }}

                body{{
                margin:0;
                width:1280px;
                height:720px;
                font-family:Inter,sans-serif;
                background:transparent;
                overflow:hidden;
                }}

                .container{{
                position:relative;
                width:100%;
                height:100%;
                padding:70px;
                display:flex;
                flex-direction:column;
                justify-content:space-between;
                }}

                .title{{
                font-family:Outfit,sans-serif;
                font-size:60px;
                font-weight:800;
                line-height:1.1;
                color:white;
                text-shadow:0 4px 20px rgba(0,0,0,.5);
                margin-bottom:52px;
                max-width:1000px;
                }}

                .cards{{
                display:flex;
                flex-direction:column;
                gap:28px;
                width:100%;
                }}

                .card{{
                display:flex;
                align-items:center;

                padding:24px 32px;

                border-radius:24px;

                background:rgba(15,23,42,.45);

                backdrop-filter:blur(20px);
                -webkit-backdrop-filter:blur(20px);

                border:1px solid rgba(255,255,255,.25);

                box-shadow:
                0 20px 50px rgba(0,0,0,.40);

                color:white;

                font-size:27px;
                font-weight:600;

                overflow:hidden;
                position:relative;
                }}
                
                .card::before{{
                content:";
                position:absolute;
                left:0;
                top:0;
                width:100%
                height:1px;
                background:rgba(255,255,255,.35);
                opcity:.8;
                }}
                
                .icon{{
                width:16px;
                height:16px;
                border-radius:50%;
                background:linear-gradient(
                135deg,
                #60a5fa,
                #22d3ee
                );
                box-shadow:
                0 0 16px rgba(34,211,238,.55);
                margin-right:22px;
                flex-shrink:0;
                }}

                .progress{{
                width:100%;
                height:6px;
                border-radius:999px;
                background:rgba(255,255,255,.18);
                overflow:hidden;
                margin-top:40px;
                }}

                .progress-fill{{
                height:100%;
                width = ((index + 1) / totalScenes) * 100
                background:linear-gradient(
                90deg,
                #38bdf8,
                #6366f1
                );
                }}

                </style>

                </head>

                <body>

                <div class="container">

                <div>

                <div class="title">
                {scene.get("title","")}
                </div>

                <div class="cards">

                {
                "".join([
                f'''
                <div class="card">
                <div class="icon"></div>
                <div>{b}</div>
                </div>
                '''
                for b in scene.get("slide_bullets",[])
                ])
                }

                </div>

                </div>

                <div class="progress">

                <div class="progress-fill"></div>

                </div>

                </div>

                </body>

                </html>
                """
            page.set_content(html)
            img = os.path.join(dir, f"slide-{index}.png")
            page.screenshot(path=img, omit_background=True)
            return img
        finally:
            browser.close()


async def renderSlide(scene: Scene, index: int, dir: str) -> str:
    return await run_in_threadpool(renderSlide_sync, scene, index, dir)


# ------------------------------------------------------------------
# COMPOSE SCENE
# ------------------------------------------------------------------
async def composeScene(
    background: str,
    overlay: str,
    # avatar: str,
    audio: str,
    out: str,
    fallbacks: Dict[str, str],
    duration: float
):
    bgExists = False
    try:
        if background and os.path.exists(background) and os.path.getsize(background) > 500:
            bgExists = True
    except Exception:
        pass

    # avatarExists = False
    # try:
    #     if avatar and os.path.exists(avatar) and os.path.getsize(avatar) > 500:
    #         avatarExists = True
    # except Exception:
    #     pass

    bgInput = background if bgExists else fallbacks["bgPath"]
    # avInput = avatar if avatarExists else fallbacks["fallbackAvatar"]
    
    # print(f"[Compose] Using bg: {bgInput}, avatar: {avInput}")

    if not FFMPEG_PATH:
        raise Exception("ffmpeg not found in PATH. Please install ffmpeg.")
    
    # Build exact ffmpeg filter graph
    filter_complex = [
        "[0:v]"
        "scale=1400:788,"
        "zoompan="
        "z='min(zoom+0.0005,1.15)':"
        "x='iw/2-(iw/zoom/2)+sin(on/30)*15':"
        "y='ih/2-(ih/zoom/2)+cos(on/40)*10':"
        "d=125:s=1280x720,"
        "eq="
        "contrast=1.08:"
        "brightness=0.02:"
        "saturation=1.15,"
        "vignette=PI/5"
        "[bgv]",

        "[1:v]"
        "scale=1280:720,"
        "format=rgba,"
        "fade=t=in:st=0:d=0.6:alpha=1"
        "[overv]",

        "[bgv][overv]"
        "overlay="
        "x=0:"
        "y='if(lt(t,0.6),20*(1-t/0.6),0)'"
        "[outv]",

        "[2:a]apad[a1]"
    ]

    cmd = [
        FFMPEG_PATH,
        "-y",
        "-loop", "1",
        "-i", bgInput,
        "-loop", "1",
        "-i", overlay,
        # "-loop", "1",
        # "-i", avInput,
        "-i", audio,
        "-filter_complex", ";".join(filter_complex),
        "-map", "[outv]",
        "-map", "[a1]",
        "-c:v", "libx264",
        "-c:a", "aac",
        "-pix_fmt", "yuv420p",
        "-t", str(duration),
        out
    ]


    print("[Compose] Running ffmpeg command...")
    
    def run_ffmpeg():
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )
        return result
    
    result = await run_in_threadpool(run_ffmpeg)
    
    print(f"[Compose] ffmpeg return code: {result.returncode}")
    if result.returncode != 0:
        raise Exception(result.stderr.decode("utf-8", errors="ignore")[:2000])
    
    print(f"[Compose] Scene composed successfully: {out}")

# ------------------------------------------------------------------
# MAIN VIDEO PIPELINE
# ------------------------------------------------------------------
async def generateVideo(
    processedModuleId: str
) -> dict:
    print("Processed_Module_id:-", processedModuleId)

    module = None

    # 1) maybeSingle equivalent
    try:
        res = supabase_admin.table("processed_modules") \
            .select("content, title, processed_module_id, created_at, original_module_id") \
            .eq("processed_module_id", processedModuleId) \
            .execute()
        print("inside try 1")
        if res and res.data:
            module = res.data[0] if isinstance(res.data, list) else res.data
    except Exception:
        module = None

    # If module missing, fallback .single()
    if not module:
        try:
            res = supabase_admin.table("processed_modules") \
                .select("content, title, processed_module_id, created_at, original_module_id") \
                .eq("processed_module_id", processedModuleId) \
                .execute()
            if res and res.data:
                module = res.data[0] if isinstance(res.data, list) else res.data
            print("inside try 2")
        except Exception:
            module = None

    # fallback by original_module_id
    if not module:
        res = supabase_admin.table("processed_modules") \
            .select("content, title, processed_module_id, created_at, original_module_id") \
            .eq("original_module_id", processedModuleId) \
            .execute()

        if res and res.data:
            module = res.data[0] if isinstance(res.data, list) else res.data

    if not module:
        raise Exception("Module not found")

    actualId = module["processed_module_id"]

    # Resolve ownership context for AI Gateway usage tracking.
    try:
        context_res = (
            supabase_admin
            .table("training_modules")
            .select("company_id, uploaded_by")
            .eq(
                "module_id",
                module["original_module_id"]
            )
            .maybe_single()
            .execute()
        )

        context_data = getattr(
            context_res,
            "data",
            None
        )

        if not context_data:
            raise Exception(
                "Training module ownership context not found"
            )

        company_id = context_data.get("company_id")
        user_id = context_data.get("uploaded_by")

        if not company_id:
            raise Exception(
                "Company ID missing for video generation"
            )

        if not user_id:
            raise Exception(
                "Uploaded-by user ID missing for video generation"
            )

        print(
            f"[VIDEO] Resolved context: "
            f"company={company_id}, "
            f"uploaded_by={user_id}"
        )

    except Exception as e:
        print(
            "[VIDEO] Failed to resolve ownership context:",
            e
        )
        raise
    
    # Context
    userModules = None
    try:
        res_ctx = supabase_admin.table("processed_modules") \
            .select("title, content") \
            .eq("processed_module_id", actualId) \
            .order("created_at", desc=True) \
            .limit(3) \
            .execute()
        userModules = res_ctx.data
        print("inside try 3")
    except Exception:
        userModules = None

    # ... generate video files ...
    print("[VIDEO] Starting scene generation & video compilation...")

    # We call OpenAI/Gemini/FFmpeg/etc to generate the video scenes...
    # (Existing generation logic continues)


    context = "\n\n".join([f"### {m['title']}\n{m['content']}" for m in (userModules or [])]) or module["content"]

    print("[VIDEO] Planning scenes...")
    scenes = await planScenes(
        context,
        company_id,
        user_id,
    )
    print(f"[VIDEO] Planned {len(scenes)} scenes.")
    tmpDir = os.path.join(tempfile.gettempdir(), f"lucid-gen-{str(uuid_lib.uuid4())}")
    os.makedirs(tmpDir, exist_ok=True)

    print("[VIDEO] Preparing fallback assets...")
    fallbacks = await renderFallbackAssets(tmpDir)

    # print("[VIDEO] Generating AI instructor avatar...")
    # avatar = await generateAvatarImage(tmpDir)

    subscription_addons = await getCompanySubscriptionAddonsForProcessedModule(actualId)
    allowed_languages = sorted(getCompanyAllowedLanguageCodes(subscription_addons))
    print("[VIDEO] Allowed languages:", allowed_languages)

    sceneVideos_by_language: Dict[str, List[str]] = {lang: [] for lang in allowed_languages}
    timeline = 0

    for i in range(len(scenes)):
        scene = scenes[i]
        bg = os.path.join(tmpDir, f"bg-{i}.png")
        slide = await renderSlide(scene, i, tmpDir)

        print(f"[VIDEO] Generating visual and audio for scene {i + 1}/{len(scenes)}")
        print(f"Generating image {i}")
        await generateImagenImage(scene["visual_prompt"], bg)

        scene_max_duration = 0
        for language in allowed_languages:
            audio_path = os.path.join(tmpDir, f"audio-{language}-{i}.mp3")
            if language == "hinglish":
                script = scene.get("hinglish_script", "")
            elif language == "en":
                script = scene.get("spoken_script", "")
            else:
                script = await translateScriptToLanguage(scene.get("spoken_script", ""), language, company_id, user_id)

            language_code = LANGUAGE_CODE_TO_GOOGLE_TTS_LOCALE.get(language, "en-IN")
            voice_name = getGoogleTtsVoiceName(language)

            print(f"[VIDEO] Scene {i + 1} - {language} Script: {script[:120]}")
            duration = await generateTTSAudio(
                script,
                audio_path,
                language_code,
                voice_name,
                company_id,
                user_id,
            )
            scene_max_duration = max(scene_max_duration, duration)

            out_path = os.path.join(tmpDir, f"scene-{language}-{i}.mp4")
            await composeScene(bg, slide, audio_path, out_path, fallbacks, duration)
            sceneVideos_by_language[language].append(out_path)

        timeline += scene_max_duration

    list_files_by_language: Dict[str, str] = {}
    for language, videos in sceneVideos_by_language.items():
        list_file = os.path.join(tmpDir, f"scenes_{language}.txt")
        with open(list_file, "w", encoding="utf-8") as f:
            f.write("\n".join([f"file '{v.replace(chr(92), '/')}'" for v in videos]))
        list_files_by_language[language] = list_file

    final_videos_by_language: Dict[str, str] = {}
    if not FFMPEG_PATH:
        raise Exception("ffmpeg not found in PATH. Please install ffmpeg.")

    def concat_command(list_file: str, out_file: str):
        return [
            FFMPEG_PATH, "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", list_file,
            "-c", "copy",
            out_file
        ]

    def run_concat(cmd_list: List[str]):
        return subprocess.run(
            cmd_list,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )

    for language, list_file in list_files_by_language.items():
        suffix = getLocalizedFieldSuffix(language) or language
        final_path = os.path.join(tmpDir, f"final_{suffix}.mp4")
        cmd = concat_command(list_file, final_path)

        result = await run_in_threadpool(run_concat, cmd)
        if result.returncode != 0:
            raise Exception(result.stderr.decode("utf-8", errors="ignore")[:2000])

        final_videos_by_language[language] = final_path

    print("[VIDEO] Step 1: Ensuring bucket exists...")
    bucket_result = await ensureBucketExists()
    print(f"[VIDEO] Bucket check result: {bucket_result}")

    uploaded_urls: Dict[str, str] = {}
    for language, final_path in final_videos_by_language.items():
        with open(final_path, "rb") as f:
            buffer = f.read()

        suffix = getLocalizedFieldSuffix(language) or language
        upload_path = f"{actualId}/{str(uuid_lib.uuid4())}_notebooklm_video_{suffix}.mp4"

        try:
            supabase_admin.storage.from_(BUCKET).upload(
                path=upload_path,
                file=buffer,
                file_options={"content-type": "video/mp4", "upsert": "true"}
            )
        except Exception as e:
            raise Exception(f"Upload failed for {language}: {type(e).__name__}: {e}")

        public_url = supabase_admin.storage.from_(BUCKET).get_public_url(upload_path)
        if isinstance(public_url, dict):
            public_url = public_url.get("publicURL") or public_url.get("publicUrl") or public_url.get("signedURL")

        if not public_url or not isinstance(public_url, str):
            raise Exception(f"Failed to get public URL for {language}")

        uploaded_urls[language] = public_url

    if not uploaded_urls:
        raise Exception("No video files were uploaded")

    update_data: Dict[str, Any] = {}
    for language, public_url in uploaded_urls.items():
        field_name = getLocalizedFieldName(language, "video")
        update_data[field_name] = public_url

    update_data["video_generated_at"] = datetime.datetime.utcnow().isoformat()

    supabase_admin.table("processed_modules").update(update_data).eq("processed_module_id", actualId).execute()

    # cleanup
    try:
        shutil.rmtree(tmpDir, ignore_errors=True)
    except Exception:
        pass

    main_video_url = uploaded_urls.get("en") or next(iter(uploaded_urls.values()))
    return {
        "videoUrl": main_video_url,
        "videoUrls": uploaded_urls
    }


# ------------------------------------------------------------------
# POST HANDLER (ONLY ENDPOINT YOU NEED)
# ------------------------------------------------------------------
# NOTE: this used to reassign `router = APIRouter()`, which silently dropped the router-level
# require_addon("lucid_studio_video") dependency (and with it authentication) from /gpt-video.
# Keep the dependency on the single router that main.py imports.
router = APIRouter(dependencies=[Depends(require_addon("lucid_studio_video"))])

# @router.post("/gpt-video")
# async def POST(req: Request):
#     print("[GPT-VIDEO] POST request received")
#     try:
#         body = await req.json()

#         # ✅ supports BOTH keys
#         moduleId = body.get("processed_module_id") or body.get("module_id")
#         if not moduleId:
#             return JSONResponse({"error": "Missing module ID"}, status_code=400)

#         print("[GPT-VIDEO] Starting generation for:", moduleId)

#         urls = await generateVideo(moduleId)

#         return JSONResponse({
#             "videoUrl": urls.get("videoUrl"),
#             "videoUrls": urls.get("videoUrls", {}),
#             "videoUrlHinglish": urls.get("videoUrls", {}).get("hinglish")
#         })
#     except Exception as e:
#         print("[GPT-VIDEO] Video generation failed:", e)
#         return JSONResponse({"error": str(e) or "Generation failed"}, status_code=500)

@router.post("/gpt-video")
async def POST(req: Request, auth_ctx: RequestAuth = Depends(get_request_auth_gradual)):
    print("[GPT-VIDEO] POST request received")

    try:
        body = await req.json()

        moduleId = (
            body.get("processed_module_id")
            or body.get("module_id")
        )

        if not moduleId:
            return JSONResponse(
                {"error": "Missing module ID"},
                status_code=400
            )

        try:
            await assert_module_access_if_known(auth_ctx, any_id=moduleId)  # `processed or legacy module_id`
        except HTTPException as http_exc:
            return JSONResponse({"error": http_exc.detail}, status_code=http_exc.status_code)

        print(
            "[GPT-VIDEO] Starting generation for:",
            moduleId
        )

        # ------------------------------------------------------------------
        # Day 9: Smart Multi-Tenant Video Dispatcher
        # ------------------------------------------------------------------
        from interactive_video.document_parser import parse_document_context
        ctx = await parse_document_context(moduleId)

        # Allow explicit override from body if present, else check company subscription_addons
        force_interactive = body.get("force_interactive")
        if force_interactive is not None:
            has_interactive = bool(force_interactive)
        else:
            has_interactive = (
                "lucid_studio_video_interactive" in ctx.subscription_addons
                or "interactive_video" in ctx.subscription_addons
            )

        if has_interactive:
            print(f"[GPT-VIDEO] Multi-tenant dispatch -> Interactive Video Pipeline (Module: {ctx.processed_module_id})")
            from interactive_video.pipeline import run_pipeline

            # Create job record for status tracking
            job_resp = supabase_admin.table("interactive_video_jobs").insert({
                "processed_module_id": ctx.processed_module_id,
                "status": "pending",
                "current_worker": 1
            }).execute()
            job_id = job_resp.data[0]["id"] if job_resp.data else str(uuid_lib.uuid4())

            success = await run_pipeline(job_id, ctx.processed_module_id)
            if not success:
                raise Exception("Interactive video pipeline failed to generate video course")

            # Fetch published URLs from interactive_video_courses or processed_modules
            course_resp = supabase_admin.table("interactive_video_courses").select("manifest").eq("processed_module_id", ctx.processed_module_id).maybe_single().execute()
            manifest = course_resp.data.get("manifest", {}) if course_resp.data else {}
            video_en = manifest.get("video_url") or ""
            video_hi = manifest.get("video_url_hinglish") or ""

            if not video_en:
                pm_resp = supabase_admin.table("processed_modules").select("video_url, video_url_hinglish").eq("processed_module_id", ctx.processed_module_id).maybe_single().execute()
                if pm_resp.data:
                    video_en = pm_resp.data.get("video_url") or ""
                    video_hi = pm_resp.data.get("video_url_hinglish") or ""

            # Exact response contract expected by worker and employee module pages
            return JSONResponse({
                "videoUrl": video_en,
                "videoUrls": {
                    "en": video_en,
                    "hi": video_hi,
                    "hinglish": video_hi,
                },
                "videoUrlHinglish": video_hi,
                "video_url": video_en,
                "video_url_hinglish": video_hi,
                "interactive": True,
                "course_id": manifest.get("course_id")
            })

        print(f"[GPT-VIDEO] Multi-tenant dispatch -> Standard Slides Video Engine (Module: {moduleId})")
        urls = await generateVideo(moduleId)

        main_url = urls.get("videoUrl") or ""
        urls_dict = urls.get("videoUrls", {})
        hi_url = urls_dict.get("hinglish") or urls_dict.get("hi") or ""

        # Exact response contract expected by worker and employee module pages
        return JSONResponse({
            "videoUrl": main_url,
            "videoUrls": urls_dict,
            "videoUrlHinglish": hi_url,
            "video_url": main_url,
            "video_url_hinglish": hi_url,
            "interactive": False
        })

    except Exception as e:
        print(
            "[GPT-VIDEO] Video generation failed:",
            e
        )

        return JSONResponse(
            {
                "error": str(e)
                or "Generation failed"
            },
            status_code=500
        )

