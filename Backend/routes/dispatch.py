from utils.auth import RequestAuth, get_request_auth_required, assert_company_access_if_known, assert_module_access_if_known
from fastapi import APIRouter, HTTPException, Header, Query, Depends, Request
from pydantic import BaseModel
from typing import Optional, List, Any, Dict
from utils.audit_logger import log_audit_event
import google.generativeai as genai
import html
import os
import re
import json
import smtplib
import uuid
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart


from utils.db.dispatch_db import (
    get_sprints_by_company,
    get_sub_modules_by_sprint,
    get_assigned_users_for_sprint,
    get_sprint_image,
    get_dispatch_bootstrap,
)
from utils.db.whatsapp_db import (
    create_scheduled_whatsapp,
    create_whatsapp_dispatch_batch,
    get_users_for_module,
    get_module_content,
    update_dispatch_status,
    deactivate_scheduled_whatsapp,
)
from utils.db.email_db import (
    create_scheduled_email,
    update_email_status,
)
from utils.supabase_client import supabase, supabase_admin
from whatsapp.formatter import formatter
from whatsapp.service import whatsapp_service
from utils.dispatch_idempotency import DispatchIdempotency

router = APIRouter(prefix="/api/dispatch", tags=["dispatch"])

# Configure Gemini
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))


async def _resolve_company_id(auth_ctx: RequestAuth, module_id: Optional[str] = None) -> str:
    """Resolve effective company_id from auth context, user row, or module row."""
    if auth_ctx and auth_ctx.company_id:
        return str(auth_ctx.company_id)
    if auth_ctx and auth_ctx.user_id:
        try:
            user_data = (
                supabase_admin.table("users")
                .select("company_id")
                .eq("user_id", auth_ctx.user_id)
                .maybe_single()
                .execute()
            )
            if user_data and user_data.data and user_data.data.get("company_id"):
                return str(user_data.data["company_id"])
        except Exception:
            pass
    if module_id:
        try:
            mod_data = (
                supabase_admin.table("processed_modules")
                .select("company_id")
                .eq("processed_module_id", module_id)
                .maybe_single()
                .execute()
            )
            if mod_data and mod_data.data and mod_data.data.get("company_id"):
                return str(mod_data.data["company_id"])
        except Exception:
            pass
    return "unknown"


# ── Request Models ──────────────────────────────────────────────

class GenerateEmailRequest(BaseModel):
    sprint_title: str
    sub_module_titles: List[str]
    engagement_question: Optional[str] = None
    scheduled_date: Optional[str] = None
    scheduled_time: Optional[str] = None
    sprint_image_url: Optional[str] = None


class GenerateWhatsAppRequest(BaseModel):
    sprint_title: str
    sub_module_titles: List[str]
    engagement_question: Optional[str] = None
    scheduled_date: Optional[str] = None
    scheduled_time: Optional[str] = None


class SendEmailRequest(BaseModel):
    module_id: str
    subject: str
    body: str
    scheduled_date: Optional[str] = None
    scheduled_time: Optional[str] = None
    idempotency_key: Optional[str] = None


class ScheduleEmailRequest(BaseModel):
    module_id: str
    subject: str
    body: str
    scheduled_date: str   # "YYYY-MM-DD"
    scheduled_time: str   # "HH:MM"
    idempotency_key: Optional[str] = None


class NotifyEmailRequest(BaseModel):
    module_id: Optional[str] = None                           # For backward compatibility (single module)
    selected_content: List[str]   # e.g. ["flashcards", "audio"]
    scheduled_date: Optional[str] = None
    scheduled_time: Optional[str] = None
    customFlashcards: Optional[List[Dict[str, Any]]] = None   # overrides module flashcard_data
    customAudioUrl: Optional[str] = None                      # overrides module audio_url
    dry_run: bool = False                                     # True = build + return full HTML, no send
    blocks_only: bool = False                                 # True = return only the inner content block HTML
    module_ids: Optional[List[str]] = None                    # For multi-module: list of specific modules to include
    idempotency_key: Optional[str] = None


# ── WhatsApp Request Models ─────────────────────────────────

class NotifyWhatsAppRequest(BaseModel):
    """
    Schedule WhatsApp messages for content distribution.
   
    Supports:
    - Single or multiple modules
    - Single or multiple content types
    - One-time or recurring schedules
    - Multi-day spread: If admin selects 2 modules x 2 content types = 4 messages across 4 days
    """
    company_id: str
   
    # Module selection
    module_ids: List[str]  # List of processed_module_ids or sprint module_id
    sprint_id: Optional[str] = None  # Parent sprint ID (training_module id)
    user_ids: Optional[List[str]] = None  # Explicit recipient user IDs if specified
   
    # Content types to include
    selected_content: List[str]  # e.g. ["flashcards", "audio", "video"]
   
    # Scheduling
    schedule_type: str = "one_time"  # "one_time" or "recurring"
    scheduled_date: Optional[str] = None  # "YYYY-MM-DD" for one_time
    scheduled_time: str = "09:00"  # "HH:MM" format
    days_of_week: Optional[List[int]] = None  # [0,1,2,3,4] for recurring (0=Sun, 6=Sat)
   
    # Optional metadata & Immediate flag
    custom_message: Optional[str] = None
    customAudioUrl: Optional[str] = None
    custom_audio_url: Optional[str] = None
    is_immediate: Optional[bool] = None
    engagement_question: Optional[str] = None
    dry_run: bool = False  # True = return what would be sent without actually scheduling
    idempotency_key: Optional[str] = None


# ── Content-block email builder ─────────────────────────────────

def build_content_blocks(
    module: Dict[str, Any],
    selected_content: List[str],
    custom_flashcards: Optional[List[Dict[str, Any]]] = None,
    custom_audio_url: Optional[str] = None,
) -> str:
    """Return only the inner HTML content blocks (flashcards + audio) with no email wrapper.
    Uses table-only layout — no divs — for full Outlook compatibility."""
    # ── Flashcard block ───────────────────────────────────────
    flashcard_html = ""
    if "flashcards" in selected_content:
        flashcard_data = custom_flashcards if custom_flashcards is not None else (module.get("flashcard_data") or [])
        if flashcard_data:
            cards = ""
            for card in flashcard_data:
                heading = html.escape(str(card.get("heading", "")))
                points = card.get("points") or []
                items = "".join(
                    f'<li style="margin-top:0;margin-bottom:4px;font-size:14px;'
                    f'color:#555555;font-family:Arial,sans-serif;">{html.escape(str(p))}</li>'
                    for p in points
                )
                cards += (
                    '<table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%"'
                    ' style="border-collapse:collapse;margin-bottom:12px;">'
                    '<tr>'
                    '<td width="4" bgcolor="#7C6FFF"'
                    ' style="width:4px;background-color:#7C6FFF;font-size:1px;line-height:1px;">&nbsp;</td>'
                    '<td bgcolor="#F0EEFF"'
                    ' style="background-color:#F0EEFF;padding-top:16px;padding-bottom:16px;'
                    'padding-left:16px;padding-right:16px;">'
                    f'<p style="margin-top:0;margin-bottom:8px;font-size:15px;font-weight:700;'
                    f'color:#333333;font-family:Arial,sans-serif;">{heading}</p>'
                    f'<ul style="margin-top:0;margin-bottom:0;padding-left:18px;">{items}</ul>'
                    '</td>'
                    '</tr>'
                    '</table>'
                )
            flashcard_html = (
                '<p style="margin-top:0;margin-bottom:12px;font-size:16px;font-weight:700;'
                'color:#1E293B;font-family:Arial,sans-serif;">&#128218; Flashcards</p>'
                + cards
            )

    # ── Audio block ───────────────────────────────────────────
    audio_html = ""
    if "audio" in selected_content:
        audio_url = custom_audio_url if custom_audio_url is not None else module.get("audio_url", "")
        if audio_url:
            safe_audio_url = html.escape(str(audio_url), quote=True)
            audio_html = (
                '<table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%"'
                ' style="border-collapse:collapse;margin-bottom:16px;">'
                '<tr>'
                '<td bgcolor="#FEF3EC"'
                ' style="background-color:#FEF3EC;padding-top:16px;padding-bottom:16px;'
                'padding-left:16px;padding-right:16px;">'
                '<p style="margin-top:0;margin-bottom:6px;font-size:15px;font-weight:700;'
                'color:#333333;font-family:Arial,sans-serif;">&#127911; Audio Lesson</p>'
                '<p style="margin-top:0;margin-bottom:12px;font-size:13px;color:#666666;'
                'font-family:Arial,sans-serif;">Click below to listen to the full audio for this module.</p>'
                '<table role="presentation" border="0" cellpadding="0" cellspacing="0"'
                ' style="border-collapse:collapse;">'
                '<tr>'
                f'<td bgcolor="#E8824A"'
                f' style="background-color:#E8824A;padding-top:10px;padding-bottom:10px;'
                f'padding-left:20px;padding-right:20px;border-radius:6px;">'
                f'<a href="{safe_audio_url}"'
                f' style="font-size:14px;font-weight:700;color:#ffffff;'
                f'font-family:Arial,sans-serif;text-decoration:none;display:inline-block;">'
                f'&#9654; Play Audio</a>'
                f'</td>'
                '</tr>'
                '</table>'
                '</td>'
                '</tr>'
                '</table>'
            )

    return flashcard_html + audio_html


def build_email_body(
    module: Dict[str, Any],
    selected_content: List[str],
    custom_flashcards: Optional[List[Dict[str, Any]]] = None,
    custom_audio_url: Optional[str] = None,
) -> str:
    """
    Build a fully Outlook/Gmail/Apple-Mail-compatible HTML email.
    Rules: tables only, inline styles, VML for rounded corners, no divs, no gradients.
    """
    raw_title = module.get("title", "Your Training Module")
    title = html.escape(str(raw_title))
    content_blocks = build_content_blocks(module, selected_content, custom_flashcards, custom_audio_url)

    if not content_blocks:
        content_blocks = (
            '<p style="margin-top:0;margin-bottom:0;color:#94A3B8;font-size:14px;'
            'text-align:center;font-family:Arial,sans-serif;">No additional content was selected.</p>'
        )

    html_content = f"""<!DOCTYPE html>
<html lang="en" xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1.0"/>
  <meta http-equiv="X-UA-Compatible" content="IE=edge"/>
  <!--[if mso]>
  <noscript><xml><o:OfficeDocumentSettings><o:PixelsPerInch>96</o:PixelsPerInch></o:OfficeDocumentSettings></xml></noscript>
  <![endif]-->
  <title>{title}</title>
</head>
<body style="margin:0;padding:0;background-color:#EEF2FF;">
<!--[if mso | IE]><table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" bgcolor="#EEF2FF"><tr><td><![endif]-->
<table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" bgcolor="#EEF2FF"
       style="background-color:#EEF2FF;border-collapse:collapse;">
  <tr>
    <td align="center" style="padding-top:40px;padding-bottom:40px;padding-left:16px;padding-right:16px;">

      <!-- OUTER WHITE CARD -->
      <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="760"
             style="background-color:#ffffff;border-collapse:collapse;width:600px;max-width:600px;">

        <!-- HEADER: Lucid logo -->
        <tr>
          <td bgcolor="#ffffff" style="background-color:#ffffff;padding-top:20px;padding-bottom:16px;
                                       padding-left:36px;padding-right:36px;
                                       border-bottom:2px solid #EEF2FF;">
            <table role="presentation" border="0" cellpadding="0" cellspacing="0">
              <tr>
                <!-- "L" icon box -->
                <td width="44" style="width:44px;">
                  <table role="presentation" border="0" cellpadding="0" cellspacing="0"
                         width="44" bgcolor="#EEF2FF"
                         style="background-color:#EEF2FF;width:44px;border-collapse:collapse;">
                    <tr>
                      <td width="44" height="44" align="center" bgcolor="#EEF2FF"
                          style="background-color:#EEF2FF;width:44px;height:44px;
                                 text-align:center;vertical-align:middle;">
                        <span style="font-size:26px;font-weight:900;color:#3B66F5;
                                     font-family:Arial,Helvetica,sans-serif;line-height:44px;">L</span>
                      </td>
                    </tr>
                  </table>
                </td>
                <!-- Brand name -->
                <td style="padding-left:10px;vertical-align:middle;">
                  <span style="font-size:22px;font-weight:800;color:#1E293B;
                               font-family:Arial,Helvetica,sans-serif;letter-spacing:-1px;">Lucid</span>
                </td>
              </tr>
            </table>
          </td>
        </tr>

        <!-- HERO: blue box with VML rounded corners for Outlook -->
        <tr>
          <td bgcolor="#ffffff" style="background-color:#ffffff;padding-top:16px;padding-bottom:16px;
                                       padding-left:24px;padding-right:24px;">
            <!--[if mso]>
            <v:roundrect xmlns:v="urn:schemas-microsoft-com:vml"
              xmlns:w="urn:schemas-microsoft-com:office:word"
              href="https://lucid.workfloww.ai"
              style="height:180px;v-text-anchor:middle;width:552px;"
              arcsize="5%" fillcolor="#3B66F5" strokecolor="#3B66F5">
            <w:anchorlock/>
            <center style="color:#ffffff;font-family:Arial,sans-serif;font-size:13px;">
            <![endif]-->
            <!--[if !mso]><!-->
            <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%"
                   bgcolor="#3B66F5"
                   style="background-color:#3B66F5;border-collapse:collapse;border-radius:16px;width:100%;">
              <tr>
                <td bgcolor="#3B66F5" style="background-color:#3B66F5;padding-top:28px;padding-bottom:28px;
                                             padding-left:32px;padding-right:32px;border-radius:16px;">
            <!--<![endif]-->

                  <!-- Badge pill -->
                  <table role="presentation" border="0" cellpadding="0" cellspacing="0"
                         style="border-collapse:collapse;margin-bottom:14px;">
                    <tr>
                      <td bgcolor="#5577FF"
                          style="background-color:#5577FF;padding-top:5px;padding-bottom:5px;
                                 padding-left:16px;padding-right:16px;border-radius:999px;">
                        <span style="font-size:11px;font-weight:700;color:#ffffff;
                                     font-family:Arial,sans-serif;letter-spacing:1px;
                                     text-transform:uppercase;">Learning Module</span>
                      </td>
                    </tr>
                  </table>

                  <!-- Sprint title -->
                  <p style="margin-top:0;margin-bottom:16px;font-size:24px;font-weight:800;
                             color:#ffffff;font-family:Arial,Helvetica,sans-serif;line-height:1.25;">
                    {title}
                  </p>

                  <!-- CTA button -->
                  <table role="presentation" border="0" cellpadding="0" cellspacing="0"
                         style="border-collapse:collapse;">
                    <tr>
                      <td bgcolor="#ffffff"
                          style="background-color:#ffffff;border-radius:999px;padding-top:11px;
                                 padding-bottom:11px;padding-left:24px;padding-right:24px;">
                        <a href="https://lucid.workfloww.ai"
                           style="font-size:14px;font-weight:700;color:#3B66F5;
                                  font-family:Arial,sans-serif;text-decoration:none;
                                  display:inline-block;">Start Exploring &#8594;</a>
                      </td>
                    </tr>
                  </table>

            <!--[if !mso]><!-->
                </td>
              </tr>
            </table>
            <!--<![endif]-->
            <!--[if mso]></center></v:roundrect><![endif]-->
          </td>
        </tr>

        <!-- CONTENT BLOCKS (flashcards / audio) -->
        <tr>
          <td bgcolor="#ffffff" style="background-color:#ffffff;
                                       padding-top:8px;padding-bottom:32px;
                                       padding-left:36px;padding-right:36px;">
            {content_blocks}
          </td>
        </tr>

        <!-- DIVIDER -->
        <tr>
          <td bgcolor="#ffffff" style="background-color:#ffffff;
                                       padding-left:36px;padding-right:36px;">
            <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%"
                   style="border-collapse:collapse;">
              <tr>
                <td height="1" bgcolor="#EEF2FF"
                    style="height:1px;font-size:1px;line-height:1px;background-color:#EEF2FF;">&nbsp;</td>
              </tr>
            </table>
          </td>
        </tr>

        <!-- FOOTER -->
        <tr>
          <td bgcolor="#ffffff" align="center"
              style="background-color:#ffffff;padding-top:20px;padding-bottom:28px;
                     padding-left:36px;padding-right:36px;text-align:center;">
            <p style="margin-top:0;margin-bottom:6px;font-size:12px;color:#94A3B8;
                      font-family:Arial,sans-serif;text-align:center;">
              You&#39;re receiving this because you are enrolled in a Sprint on Lucid.
            </p>
            <!-- COMMENTED OUT: Unsubscribe link functionality not yet working
            <a href="#" style="font-size:12px;color:#3B66F5;font-family:Arial,sans-serif;
                               text-decoration:none;">Unsubscribe</a>
            -->
          </td>
        </tr>

      </table>
      <!-- END OUTER WHITE CARD -->

    </td>
  </tr>
</table>
<!--[if mso | IE]></td></tr></table><![endif]-->
</body>
</html>"""
    return html_content

@router.get("/sprints/{company_id}")
async def list_sprints(
    company_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    user_id = auth_ctx.user_id
    await assert_company_access_if_known(auth_ctx, company_id)
    result = await get_sprints_by_company(company_id)
    if result["error"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"sprints": result["data"] or []}


@router.get("/sub-modules/{module_id}")
async def list_sub_modules(
    module_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    user_id = auth_ctx.user_id
    await assert_module_access_if_known(auth_ctx, module_id=module_id)
    result = await get_sub_modules_by_sprint(module_id)
    if result["error"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"sub_modules": result["data"] or []}


@router.get("/assigned-users/{module_id}")
async def list_assigned_users(
    module_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    user_id = auth_ctx.user_id
    await assert_module_access_if_known(auth_ctx, module_id=module_id)
    result = await get_assigned_users_for_sprint(module_id)
    if result["error"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"users": result["data"] or [], "count": len(result["data"] or [])}


@router.get("/sprint-image/{module_id}")
async def get_sprint_image_url(
    module_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    user_id = auth_ctx.user_id
    """Return the first available image URL for a sprint from vectordb_images."""
    await assert_module_access_if_known(auth_ctx, module_id=module_id)
    result = await get_sprint_image(module_id)
    if result["error"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return {"image_url": result["data"]}


@router.post("/generate-email")
async def generate_email(
    request: GenerateEmailRequest,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    user_id = auth_ctx.user_id
    """Use Gemini to draft a nudge / encouragement email."""
    sub_modules_text = "\n".join(f"  - {t}" for t in request.sub_module_titles)
    event_date = (
        f"{request.scheduled_date} at {request.scheduled_time}"
        if request.scheduled_date and request.scheduled_time
        else None
    )

    # ── Step 1: Ask Gemini ONLY for the text snippets (no HTML in JSON) ──────
    schedule_line = f"Scheduled for: {event_date}" if event_date else ""
    prompt = f"""You are a corporate learning & development assistant.
Generate content snippets for a training nudge email. Return ONLY a raw JSON object (no markdown fences, no explanation) with exactly these keys:

- "subject": a compelling email subject line (plain text, no quotes inside)
- "tagline": a short motivating subtitle for the sprint, e.g. "Your pathway to mastery starts here" (plain text, max 12 words)
- "intro": a warm 1-2 sentence opener referencing the sprint and its sub-modules (plain text, no HTML)
- "body": 2-3 encouraging sentences about why these sub-modules matter (plain text, no HTML)
- "engagement": if an engagement question is provided below, write it as a single plain-text sentence starting with "💡 Thought for today: ". Otherwise return an empty string "".

Sprint: {request.sprint_title}
Sub-modules covered:
{sub_modules_text}
{schedule_line}
Engagement question: {request.engagement_question or "none"}
"""

    try:
        model = genai.GenerativeModel("gemini-3.1-pro-preview")
        response = model.generate_content(prompt)
        text = response.text.strip()

        # Strip any markdown fences (```json ... ```)
        text = re.sub(r'^```[a-zA-Z]*\s*', '', text)
        text = re.sub(r'\s*```\s*$', '', text)
        text = text.strip()

        snippets = json.loads(text)
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=500, detail=f"AI returned invalid JSON: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate email content: {str(e)}")

    # ── Step 2: Build the HTML template in Python (no JSON encoding issues) ──
    subject = snippets.get("subject", f"Your training sprint is ready: {request.sprint_title}")
    tagline = snippets.get("tagline", "Your pathway to mastery starts here")
    intro = snippets.get("intro", "")
    body_text = snippets.get("body", "")
    engagement_text = snippets.get("engagement", "")

    # HTML-escape all user-controlled and LLM-generated strings to prevent XSS / HTML injection
    safe_subject = html.escape(str(subject))
    safe_title = html.escape(str(request.sprint_title))
    safe_tagline = html.escape(str(tagline))
    safe_intro = html.escape(str(intro))
    safe_body_text = html.escape(str(body_text))
    safe_engagement_text = html.escape(str(engagement_text))

    engagement_block = ""
    if engagement_text:
        engagement_block = f"""
            <tr>
              <td style="padding-top:0;padding-bottom:16px;padding-left:0;padding-right:0;">
                <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%"
                       style="border-collapse:collapse;">
                  <tr>
                    <td width="4" bgcolor="#3B66F5"
                        style="width:4px;background-color:#3B66F5;font-size:1px;line-height:1px;">&nbsp;</td>
                    <td bgcolor="#EEF2FF"
                        style="background-color:#EEF2FF;padding-top:14px;padding-bottom:14px;
                               padding-left:20px;padding-right:20px;">
                      <p style="margin-top:0;margin-bottom:0;font-size:14px;color:#1E3A8A;
                                 font-style:italic;font-family:Arial,sans-serif;font-weight:700;">
                        {safe_engagement_text}
                      </p>
                    </td>
                  </tr>
                </table>
              </td>
            </tr>"""

    # Build hero image column (if provided)
    if request.sprint_image_url:
        safe_image_url = html.escape(str(request.sprint_image_url), quote=True)
        hero_image_col = f"""
                  <td width="190" style="width:190px;vertical-align:bottom;text-align:right;padding:0;">
                    <img src="{safe_image_url}" alt="{safe_title}"
                         width="190" height="auto" border="0"
                         style="display:block;width:190px;max-width:190px;" />
                  </td>"""
        hero_text_width = 'width="370" style="width:370px;'
    else:
        hero_image_col = ""
        hero_text_width = 'width="552" style="width:552px;'

    date_row = ""
    if event_date:
        safe_event_date = html.escape(str(event_date))
        date_row = (f'<p style="margin-top:0;margin-bottom:20px;font-size:14px;color:#93C5FD;'
                    f'font-weight:600;font-family:Arial,sans-serif;">&#128197; {safe_event_date}</p>')

    html_body = f"""<!DOCTYPE html>
<html lang="en" xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1.0"/>
  <meta http-equiv="X-UA-Compatible" content="IE=edge"/>
  <!--[if mso]>
  <noscript><xml><o:OfficeDocumentSettings><o:PixelsPerInch>96</o:PixelsPerInch></o:OfficeDocumentSettings></xml></noscript>
  <![endif]-->
  <title>{safe_subject}</title>
</head>
<body style="margin:0;padding:0;background-color:#EEF2FF;">
<!--[if mso | IE]><table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" bgcolor="#EEF2FF"><tr><td><![endif]-->
<table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" bgcolor="#EEF2FF"
       style="background-color:#EEF2FF;border-collapse:collapse;">
  <tr>
    <td align="center" style="padding-top:40px;padding-bottom:40px;padding-left:16px;padding-right:16px;">

      <!-- OUTER WHITE CARD -->
      <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="600"
             bgcolor="#ffffff"
             style="background-color:#ffffff;border-collapse:collapse;width:600px;max-width:600px;">

        <!-- HEADER: Lucid logo -->
        <tr>
          <td bgcolor="#ffffff"
              style="background-color:#ffffff;padding-top:20px;padding-bottom:16px;
                     padding-left:36px;padding-right:36px;
                     border-bottom:2px solid #EEF2FF;">
            <table role="presentation" border="0" cellpadding="0" cellspacing="0"
                   style="border-collapse:collapse;">
              <tr>
                <td width="44" style="width:44px;">
                  <table role="presentation" border="0" cellpadding="0" cellspacing="0"
                         width="44" bgcolor="#EEF2FF"
                         style="background-color:#EEF2FF;width:44px;border-collapse:collapse;">
                    <tr>
                      <td width="44" height="44" align="center" bgcolor="#EEF2FF"
                          style="background-color:#EEF2FF;width:44px;height:44px;
                                 text-align:center;vertical-align:middle;">
                        <span style="font-size:26px;font-weight:900;color:#3B66F5;
                                     font-family:Arial,Helvetica,sans-serif;line-height:44px;">L</span>
                      </td>
                    </tr>
                  </table>
                </td>
                <td style="padding-left:10px;vertical-align:middle;">
                  <span style="font-size:22px;font-weight:800;color:#1E293B;
                               font-family:Arial,Helvetica,sans-serif;letter-spacing:-1px;">Lucid</span>
                </td>
              </tr>
            </table>
          </td>
        </tr>

        <!-- HERO: blue box, VML rounded corners for Outlook -->
        <tr>
          <td bgcolor="#ffffff"
              style="background-color:#ffffff;padding-top:16px;padding-bottom:16px;
                     padding-left:24px;padding-right:24px;">
            <!--[if mso]>
            <v:roundrect xmlns:v="urn:schemas-microsoft-com:vml"
              xmlns:w="urn:schemas-microsoft-com:office:word"
              href="https://lucid.workfloww.ai"
              style="height:190px;v-text-anchor:middle;width:552px;"
              arcsize="5%" fillcolor="#3B66F5" strokecolor="#3B66F5">
            <w:anchorlock/>
            <center style="color:#ffffff;font-family:Arial,sans-serif;">
            <![endif]-->
            <!--[if !mso]><!-->
            <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%"
                   bgcolor="#3B66F5"
                   style="background-color:#3B66F5;border-collapse:collapse;border-radius:16px;">
              <tr>
                <td {hero_text_width}padding-top:28px;padding-bottom:28px;
                              padding-left:32px;padding-right:32px;
                              vertical-align:top;border-radius:16px;">
            <!--<![endif]-->

                  <!-- Badge -->
                  <table role="presentation" border="0" cellpadding="0" cellspacing="0"
                         style="border-collapse:collapse;margin-bottom:14px;">
                    <tr>
                      <td bgcolor="#5577FF"
                          style="background-color:#5577FF;padding-top:5px;padding-bottom:5px;
                                 padding-left:16px;padding-right:16px;border-radius:999px;">
                        <span style="font-size:11px;font-weight:700;color:#ffffff;
                                     font-family:Arial,sans-serif;letter-spacing:1px;
                                     text-transform:uppercase;">Sprint</span>
                      </td>
                    </tr>
                  </table>

                  <!-- Title -->
                  <p style="margin-top:0;margin-bottom:8px;font-size:26px;font-weight:800;
                             color:#ffffff;font-family:Arial,Helvetica,sans-serif;line-height:1.2;">
                    {safe_title}
                  </p>
                  <!-- Tagline -->
                  <p style="margin-top:0;margin-bottom:20px;font-size:14px;font-weight:500;
                             color:#C7D7FD;font-family:Arial,sans-serif;">
                    {safe_tagline}
                  </p>
                  {date_row}
                  <!-- CTA button -->
                  <table role="presentation" border="0" cellpadding="0" cellspacing="0"
                         style="border-collapse:collapse;">
                    <tr>
                      <td bgcolor="#ffffff"
                          style="background-color:#ffffff;border-radius:999px;
                                 padding-top:11px;padding-bottom:11px;
                                 padding-left:24px;padding-right:24px;">
                        <a href="https://lucid.workfloww.ai"
                           style="font-size:14px;font-weight:700;color:#3B66F5;
                                  font-family:Arial,sans-serif;text-decoration:none;
                                  display:inline-block;">Start Exploring &#8594;</a>
                      </td>
                    </tr>
                  </table>

            <!--[if !mso]><!-->
                </td>
                {hero_image_col}
              </tr>
            </table>
            <!--<![endif]-->
            <!--[if mso]></center></v:roundrect><![endif]-->
          </td>
        </tr>

        <!-- EMAIL BODY TEXT -->
        <tr>
          <td bgcolor="#ffffff"
              style="background-color:#ffffff;padding-top:8px;padding-bottom:8px;
                     padding-left:36px;padding-right:36px;">
            <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%"
                   style="border-collapse:collapse;">
              <tr>
                <td style="padding-bottom:16px;">
                  <p style="margin-top:0;margin-bottom:0;font-size:15px;color:#334155;
                             font-family:Arial,sans-serif;line-height:1.75;">Hi there,</p>
                </td>
              </tr>
              <tr>
                <td style="padding-bottom:16px;">
                  <p style="margin-top:0;margin-bottom:0;font-size:15px;color:#334155;
                             font-family:Arial,sans-serif;line-height:1.75;">{safe_intro}</p>
                </td>
              </tr>
              <tr>
                <td style="padding-bottom:16px;">
                  <p style="margin-top:0;margin-bottom:0;font-size:15px;color:#334155;
                             font-family:Arial,sans-serif;line-height:1.75;">{safe_body_text}</p>
                </td>
              </tr>
              {engagement_block}
              <!-- Second CTA -->
              <tr>
                <td style="padding-top:12px;padding-bottom:28px;">
                  <table role="presentation" border="0" cellpadding="0" cellspacing="0"
                         style="border-collapse:collapse;">
                    <tr>
                      <td bgcolor="#3B66F5"
                          style="background-color:#3B66F5;border-radius:999px;
                                 padding-top:12px;padding-bottom:12px;
                                 padding-left:28px;padding-right:28px;">
                        <a href="https://lucid.workfloww.ai"
                           style="font-size:14px;font-weight:700;color:#ffffff;
                                  font-family:Arial,sans-serif;text-decoration:none;
                                  display:inline-block;">Start Exploring &#8594;</a>
                      </td>
                    </tr>
                  </table>
                </td>
              </tr>
            </table>
          </td>
        </tr>

        <!-- DIVIDER -->
        <tr>
          <td bgcolor="#ffffff" style="background-color:#ffffff;padding-left:36px;padding-right:36px;">
            <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%"
                   style="border-collapse:collapse;">
              <tr>
                <td height="1" bgcolor="#EEF2FF"
                    style="height:1px;font-size:1px;line-height:1px;background-color:#EEF2FF;">&nbsp;</td>
              </tr>
            </table>
          </td>
        </tr>

        <!-- FOOTER -->
        <tr>
          <td bgcolor="#ffffff" align="center"
              style="background-color:#ffffff;padding-top:20px;padding-bottom:28px;
                     padding-left:36px;padding-right:36px;text-align:center;">
            <p style="margin-top:0;margin-bottom:6px;font-size:12px;color:#94A3B8;
                      font-family:Arial,sans-serif;text-align:center;">
              You&#39;re receiving this because you are enrolled in a training sprint on Lucid.
            </p>
            <!-- COMMENTED OUT: Unsubscribe link functionality not yet working
            <a href="#" style="font-size:12px;color:#3B66F5;font-family:Arial,sans-serif;
                               text-decoration:none;">Unsubscribe</a>
            -->
          </td>
        </tr>

      </table>
      <!-- END OUTER WHITE CARD -->

    </td>
  </tr>
</table>
<!--[if mso | IE]></td></tr></table><![endif]-->
</body>
</html>"""

    return {"email": {"subject": subject, "body": html_body}}


@router.post("/generate-whatsapp")
async def generate_whatsapp(
    request: GenerateWhatsAppRequest,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    user_id = auth_ctx.user_id
    """Use Gemini to draft a nudge / encouragement WhatsApp message."""
    sub_modules_text = "\n".join(f"  - {t}" for t in request.sub_module_titles)
    event_date = (
        f"{request.scheduled_date} at {request.scheduled_time}"
        if request.scheduled_date and request.scheduled_time
        else None
    )

    # ── Ask Gemini for WhatsApp nudge message ──────────────────────────
    schedule_line = f"Scheduled for: {event_date}" if event_date else ""
    prompt = f"""You are a corporate learning & development assistant.
Generate a concise, engaging nudge message for WhatsApp. Return ONLY a raw JSON object (no markdown fences, no explanation) with exactly these keys:

- "nudge_message": a warm, encouraging 2-3 sentence WhatsApp message that nudges the user to engage with the training sprint (plain text, no HTML or special formatting, emojis are OK)
- "engagement": if an engagement question is provided below, write it as a single plain-text sentence. Otherwise return an empty string "".

CRITICAL FORMATTING RULES:
1. The WhatsApp message template ALREADY includes the greeting and user name (e.g. "Hii <Name>,").
2. Therefore, your generated "nudge_message" MUST NEVER contain or begin with any greeting or salutation such as "Hey there", "Hey there!", "Hey there,", "Hi there", "Hey", "Hi", "Hello", "Greetings", or the recipient's name.
3. Start IMMEDIATELY with the core content or an action-oriented hook (e.g. "Your training sprint is ready...", "Ready to level up your skills?...", "Take a few minutes to explore...").
4. Under NO circumstances include the phrase "Hey there" anywhere in the message.

Keep the message conversational, friendly, and action-oriented. Make it feel like a personal message from a supportive colleague, not corporate jargon.

Sprint: {request.sprint_title}
Sub-modules covered:
{sub_modules_text}
{schedule_line}
Engagement question: {request.engagement_question or "none"}
"""

    try:
        model = genai.GenerativeModel("gemini-3.1-pro-preview")
        response = model.generate_content(prompt)
        text = response.text.strip()

        # Strip any markdown fences
        text = re.sub(r'^```[a-zA-Z]*\s*', '', text)
        text = re.sub(r'\s*```\s*$', '', text)
        text = text.strip()

        snippets = json.loads(text)
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=500, detail=f"AI returned invalid JSON: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate WhatsApp content: {str(e)}")

    def clean_whatsapp_message(text: str) -> str:
        if not text:
            return ""
        import re
        # Remove any "hey there", "hi there", "hello there", "hey", "hi", "hello", "greetings" at the start
        cleaned = re.sub(r'^(?:hey\s+there|hi\s+there|hello\s+there|hey|hi|hello|greetings)[!,\.\s\-:]*', '', text, flags=re.IGNORECASE).strip()
        # Also remove any rogue "hey there" inside the message
        cleaned = re.sub(r'\bhey\s+there\b[,!.]*\s*', '', cleaned, flags=re.IGNORECASE).strip()
        if cleaned and cleaned[0].islower():
            cleaned = cleaned[0].upper() + cleaned[1:]
        return cleaned

    # ── Build the message ──
    fallback_nudge = f"Your training sprint '{request.sprint_title}' is ready. Let's dive in! 🚀"
    nudge_message = clean_whatsapp_message(snippets.get("nudge_message", fallback_nudge))
    if not nudge_message:
        nudge_message = fallback_nudge

    engagement_text = clean_whatsapp_message(snippets.get("engagement", ""))

    # Combine nudge message with engagement question if present
    full_message = nudge_message
    if engagement_text:
        full_message += f"\n\n{engagement_text}"

    return {"whatsapp": {"message": full_message}}


@router.post("/send-email")
async def send_email(
    request: SendEmailRequest,
    http_request: Request = None,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
):
    user_id = auth_ctx.user_id
    """Send the drafted email to all users assigned to the sprint.
    
    ⭐ IMPORTANT: Now integrated with GDPR/CAN-SPAM unsubscribe system.
    Unsubscribe links are injected into all emails.
    """
    company_id = await _resolve_company_id(auth_ctx, request.module_id)
    raw_key = request.idempotency_key or x_idempotency_key
    redis_key, ttl = DispatchIdempotency.build_key(
        channel="email",
        module_id=request.module_id,
        company_id=company_id,
        scheduled_date=request.scheduled_date,
        custom_key=raw_key,
    )

    replay = DispatchIdempotency.acquire(
        redis_key, ttl, {"user_id": user_id, "company_id": company_id, "action": "send_email"}
    )
    if replay is not None:
        return replay

    try:
        # Import unsubscribe functions
        from utils.unsubscribe_token import generate_token
        from utils.email_helper import inject_unsubscribe_link
        
        # 1. Get assigned users
        users_result = await get_assigned_users_for_sprint(request.module_id)
        if users_result["error"]:
            raise HTTPException(status_code=400, detail=users_result["error"])

        users = users_result["data"] or []
        if not users:
            raise HTTPException(status_code=404, detail="No users assigned to this sprint")

        # Filter to only include users who haven't unsubscribed
        subscribed_users = [u for u in users if not u.get("email_unsubscribed", False)]
        
        # Get list of email addresses
        recipient_emails = [(u["email"], u.get("id")) for u in subscribed_users if u.get("email")]
        if not recipient_emails:
            raise HTTPException(status_code=404, detail="No valid email addresses found or all users have unsubscribed")

        # 2. Send via SMTP
        smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
        smtp_port = int(os.getenv("SMTP_PORT", "587"))
        smtp_user = os.getenv("SMTP_USER", "")
        smtp_pass = os.getenv("SMTP_PASS", "")
        from_email = os.getenv("FROM_EMAIL", smtp_user)
        frontend_url = os.getenv("FRONTEND_URL", "https://lucid.workfloww.ai")

        if not smtp_user or not smtp_pass:
            raise HTTPException(status_code=500, detail="SMTP credentials not configured on server")

        sent_count = 0
        failed: List[str] = []

        try:
            server = smtplib.SMTP(smtp_host, smtp_port)
            server.starttls()
            server.login(smtp_user, smtp_pass)

            for email_addr, user_id_from_db in recipient_emails:
                try:
                    # 🔐 Generate unsubscribe token with user ID
                    unsubscribe_url = f"{frontend_url}/login"
                    try:
                        unsubscribe_token = generate_token(email_addr, str(user_id_from_db))
                        unsubscribe_url = f"{frontend_url}/api/unsubscribe?token={unsubscribe_token}"
                    except Exception:
                        pass

                    # 📧 Inject unsubscribe link into HTML body
                    email_body = inject_unsubscribe_link(
                        request.body,
                        unsubscribe_url
                    )
                    
                    # Create message
                    msg = MIMEMultipart("alternative")
                    msg["Subject"] = request.subject
                    msg["From"] = from_email
                    msg["To"] = email_addr
                    
                    # RFC 2369 / RFC 8058 List-Unsubscribe headers for email clients
                    msg["List-Unsubscribe"] = f"<{unsubscribe_url}>"
                    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click-Unsubscribe"
                    
                    msg.attach(MIMEText(email_body, "html"))
                    server.sendmail(from_email, email_addr, msg.as_string())
                    sent_count += 1
                except Exception as e:
                    failed.append(email_addr)
                    import logging
                    logging.error(f"Failed to send email to {email_addr}: {str(e)}")

            server.quit()
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"SMTP connection failed: {str(e)}")

        result = {
            "message": f"Email sent to {sent_count}/{len(recipient_emails)} users",
            "sent_count": sent_count,
            "failed": failed,
            "unsubscribed_users": len(users) - len(subscribed_users),
            "note": "All emails include unsubscribe links for GDPR/CAN-SPAM compliance"
        }

        # Audit log bulk email dispatch
        await log_audit_event(
            action="BULK_EMAIL_DISPATCHED",
            action_category="DISPATCH",
            target_type="dispatch",
            target_id=request.module_id,
            company_id=company_id,
            request=http_request,
            auth_ctx=auth_ctx,
            details={
                "module_id": request.module_id,
                "sent_count": sent_count,
                "failed_count": len(failed),
                "total_recipients": len(recipient_emails),
                "scheduled_date": request.scheduled_date,
            },
        )

        DispatchIdempotency.complete(redis_key, ttl, result)
        return result
    except Exception:
        DispatchIdempotency.release_on_failure(redis_key)
        raise


# ── Standalone SMTP helper (called by APScheduler — must be a plain function) ─

def send_smtp_job(recipient_emails: List[str], subject: str, body: str) -> None:
    """Send HTML email via SMTP. Designed to be called as an APScheduler job."""
    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_pass = os.getenv("SMTP_PASS", "")
    from_email = os.getenv("FROM_EMAIL", smtp_user)

    if not smtp_user or not smtp_pass:
        raise RuntimeError("SMTP credentials not configured on server")

    server = smtplib.SMTP(smtp_host, smtp_port)
    server.starttls()
    server.login(smtp_user, smtp_pass)

    for email_addr in recipient_emails:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = from_email
        msg["To"] = email_addr
        msg.attach(MIMEText(body, "html"))
        server.sendmail(from_email, email_addr, msg.as_string())

    server.quit()


@router.post("/schedule-email")
async def schedule_email(
    request: ScheduleEmailRequest,
    http_request: Request = None,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
):
    user_id = auth_ctx.user_id
    """
    Schedule the drafted email to be delivered at a future date/time (UTC).
    
    Instead of using APScheduler with a local database, this stores the email
    in the Supabase 'scheduled_emails' table. A cron job will query this table
    and send emails when the scheduled time arrives.
    
    This ensures:
    - No data loss on server restart
    - Multi-worker support (different instances can process emails)
    - Easier monitoring and management of scheduled emails
    """
    # 1. Parse and validate the run date
    try:
        run_dt = datetime.strptime(
            f"{request.scheduled_date} {request.scheduled_time}", "%Y-%m-%d %H:%M"
        )
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid date/time format. Expected YYYY-MM-DD and HH:MM",
        )

    from datetime import timezone as _tz
    if run_dt.replace(tzinfo=_tz.utc) <= datetime.now(_tz.utc):
        raise HTTPException(
            status_code=400,
            detail="Scheduled time must be in the future (UTC)",
        )

    # Resolve company_id from auth context or module
    company_id = await _resolve_company_id(auth_ctx, request.module_id)
    if not company_id or company_id == "unknown":
        raise HTTPException(status_code=400, detail="Could not determine company_id for user")

    # Idempotency acquisition before processing
    raw_key = request.idempotency_key or x_idempotency_key
    redis_key, ttl = DispatchIdempotency.build_key(
        channel="email_schedule",
        module_id=request.module_id,
        company_id=company_id,
        scheduled_date=request.scheduled_date,
        custom_key=raw_key,
    )
    replay = DispatchIdempotency.acquire(
        redis_key, ttl, {"user_id": user_id, "company_id": company_id, "action": "schedule_email"}
    )
    if replay is not None:
        return replay

    # DB Check for existing scheduled email with same (company_id, module_id, scheduled_date)
    existing_db = DispatchIdempotency.check_db_scheduled_email(
        company_id=company_id,
        module_id=request.module_id,
        scheduled_date=request.scheduled_date,
    )
    if existing_db:
        result = {
            "status": "scheduled",
            "scheduled_email_id": existing_db.get("scheduled_email_id"),
            "scheduled_at": f"{existing_db.get('scheduled_date')}T{existing_db.get('scheduled_time', '00:00')}:00",
            "scheduled_date": existing_db.get("scheduled_date"),
            "scheduled_time": existing_db.get("scheduled_time"),
            "recipient_count": 0,
            "message": "Email is already scheduled in database for this date.",
            "idempotent_replay": True,
            "idempotency_key": redis_key,
        }
        DispatchIdempotency.complete(redis_key, ttl, result)
        return result

    try:
        # 2. Get assigned users and their emails
        users_result = await get_assigned_users_for_sprint(request.module_id)
        if users_result["error"]:
            raise HTTPException(status_code=400, detail=users_result["error"])

        users_data = users_result["data"] or []
        if not users_data:
            raise HTTPException(status_code=404, detail="No users assigned to this sprint")

        recipient_emails = [u["email"] for u in users_data if u.get("email")]
        if not recipient_emails:
            raise HTTPException(status_code=404, detail="No valid email addresses found")

        # 3. Store in Supabase scheduled_emails table
        email_result = await create_scheduled_email(
            company_id=company_id,
            subject=request.subject,
            body=request.body,
            recipient_emails=recipient_emails,
            schedule_type="one_time",
            scheduled_date=request.scheduled_date,
            scheduled_time=request.scheduled_time,
            processed_module_id=request.module_id,
            content_types=[],  # For schedule-email, content types may not apply
            is_active=True,
            created_by=user_id,
        )

        if email_result["error"]:
            raise HTTPException(status_code=500, detail=f"Failed to schedule email: {email_result['error']}")

        email_record = email_result["data"]
        scheduled_email_id = email_record.get("scheduled_email_id")

        result = {
            "status": "scheduled",
            "scheduled_email_id": scheduled_email_id,
            "scheduled_at": run_dt.isoformat(),
            "scheduled_date": request.scheduled_date,
            "scheduled_time": request.scheduled_time,
            "recipient_count": len(recipient_emails),
            "message": "Email scheduled successfully. Will be sent via cron job at the scheduled time.",
        }

        # Audit log email dispatch scheduling
        await log_audit_event(
            action="EMAIL_DISPATCH_SCHEDULED",
            action_category="DISPATCH",
            target_type="dispatch",
            target_id=str(scheduled_email_id) if scheduled_email_id else request.module_id,
            company_id=company_id,
            request=http_request,
            auth_ctx=auth_ctx,
            details={
                "scheduled_email_id": scheduled_email_id,
                "module_id": request.module_id,
                "scheduled_at": run_dt.isoformat(),
                "recipient_count": len(recipient_emails),
            },
        )

        DispatchIdempotency.complete(redis_key, ttl, result)
        return result
    except Exception:
        DispatchIdempotency.release_on_failure(redis_key)
        raise



# ── Notify endpoint: selected-content email ────────────────────

@router.post("/notify-email")
async def notify_email(
    request: NotifyEmailRequest,
    http_request: Request = None,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
):
    user_id = auth_ctx.user_id
    """
    Build and send (or schedule) an email whose content blocks are
    determined by the admin's `selected_content` list.

    selected_content examples:
      ["flashcards", "audio"]  → both blocks
      ["audio"]                → audio only
      ["flashcards"]           → flashcards only
      []                       → header + footer only
   
    When module_ids are provided, only include flashcards/audio from those specific modules.
    When module_ids is None, use module_id (backward compatibility - aggregates all modules).
    """

    # Determine which module IDs to fetch content for
    target_module_ids = request.module_ids if request.module_ids else [request.module_id] if request.module_id else []
   
    if not target_module_ids:
        raise HTTPException(status_code=400, detail="Either module_id or module_ids must be provided")

    print(f"[NOTIFY-EMAIL] Request received for target_module_ids={target_module_ids}")

    # 1a. Fetch sprint title from training_modules
    first_module_id = target_module_ids[0]
    sprint_result = supabase_admin.table("processed_modules") \
        .select("title") \
        .eq("processed_module_id", first_module_id) \
        .maybe_single() \
        .execute()

    sprint_row = sprint_result.data if (sprint_result and getattr(sprint_result, "data", None)) else None
    if not sprint_row:
        raise HTTPException(status_code=404, detail="Module not found")

    # 1b. Fetch flashcard_data and audio_url ONLY from the specified modules
    combined_flashcards: List[Dict[str, Any]] = []
    audio_url_from_db = ""
   
    for target_id in target_module_ids:
        # If module_ids provided, fetch by processed_module_id; otherwise use original_module_id
        if request.module_ids:
            fc_result = supabase_admin.table("processed_modules") \
                .select("flashcard_data, audio_url, title") \
                .eq("processed_module_id", target_id) \
                .maybe_single() \
                .execute()
        else:
            fc_result = supabase_admin.table("processed_modules") \
                .select("flashcard_data, audio_url, title") \
                .eq("original_module_id", target_id) \
                .execute()
       
        # Aggregate flashcard_data and pick first audio_url
        if fc_result.data:
            if isinstance(fc_result.data, list):
                # Multiple rows
                for row in fc_result.data:
                    if row.get("flashcard_data"):
                        combined_flashcards.extend(row["flashcard_data"])
                    if not audio_url_from_db and row.get("audio_url"):
                        audio_url_from_db = row["audio_url"]
            else:
                # Single row
                if fc_result.data.get("flashcard_data"):
                    fc_list = fc_result.data["flashcard_data"]
                    combined_flashcards.extend(fc_list)
                if not audio_url_from_db and fc_result.data.get("audio_url"):
                    audio_url_from_db = fc_result.data["audio_url"]
                print(f"[NOTIFY-EMAIL DEBUG] Current audio_url_from_db: {audio_url_from_db or 'NONE'}")
        else:
            print(f"[NOTIFY-EMAIL DEBUG] No data found for {target_id}")

    print(f"\n[NOTIFY-EMAIL DEBUG] Total flashcards aggregated: {len(combined_flashcards)}")
    print(f"[NOTIFY-EMAIL DEBUG] Audio URL from DB: {audio_url_from_db or 'NONE'}")
   
    module = {
        "title": sprint_row.get("title", ""),
        "audio_url": audio_url_from_db,
        "flashcard_data": combined_flashcards,
    }

    # 2. Build the dynamic HTML body (use custom overrides when provided)
    html_body = build_email_body(
        module,
        request.selected_content,
        custom_flashcards=request.customFlashcards,
        custom_audio_url=request.customAudioUrl,
    )
    subject = f"Your training module is ready: {module.get('title', '')}"

    # blocks_only: return just the raw inner HTML snippet so the frontend
    # can inject it into the Gemini-generated email body
    if request.blocks_only:
        blocks = build_content_blocks(
            module,
            request.selected_content,
            custom_flashcards=request.customFlashcards,
            custom_audio_url=request.customAudioUrl,
        )
        return {"blocks_html": blocks}

    # Dry-run: return the full notify-style email HTML without sending
    if request.dry_run:
        return {"subject": subject, "body": html_body}

    # 3. Get assigned users (use first module's sprint info)
    sprint_id_for_users = request.module_id or target_module_ids[0]
    users_result = await get_assigned_users_for_sprint(sprint_id_for_users)
    if users_result["error"]:
        raise HTTPException(status_code=400, detail=users_result["error"])

    users_data = users_result["data"] or []
    if not users_data:
        raise HTTPException(status_code=404, detail="No users assigned to this module")

    recipient_emails = [u["email"] for u in users_data if u.get("email")]
    if not recipient_emails:
        raise HTTPException(status_code=404, detail="No valid email addresses found")

    # Resolve company_id
    company_id = await _resolve_company_id(auth_ctx, sprint_id_for_users)
    raw_key = request.idempotency_key or x_idempotency_key
    redis_key, ttl = DispatchIdempotency.build_key(
        channel="notify_email",
        module_id=sprint_id_for_users,
        company_id=company_id,
        scheduled_date=request.scheduled_date,
        custom_key=raw_key,
    )

    replay = DispatchIdempotency.acquire(
        redis_key, ttl, {"user_id": user_id, "company_id": company_id, "action": "notify_email"}
    )
    if replay is not None:
        return replay

    # 4a. Schedule for later if date/time provided
    if request.scheduled_date and request.scheduled_time:
        try:
            run_dt = datetime.strptime(
                f"{request.scheduled_date} {request.scheduled_time}", "%Y-%m-%d %H:%M"
            )
        except ValueError:
            DispatchIdempotency.release_on_failure(redis_key)
            raise HTTPException(
                status_code=400,
                detail="Invalid date/time format. Expected YYYY-MM-DD and HH:MM",
            )

        from datetime import timezone as _tz
        if run_dt.replace(tzinfo=_tz.utc) <= datetime.now(_tz.utc):
            DispatchIdempotency.release_on_failure(redis_key)
            raise HTTPException(
                status_code=400,
                detail="Scheduled time must be in the future (UTC)",
            )

        # Check DB for existing scheduled email with same (company_id, module_id, scheduled_date)
        existing_db = DispatchIdempotency.check_db_scheduled_email(
            company_id=company_id,
            module_id=sprint_id_for_users,
            scheduled_date=request.scheduled_date,
        )
        if existing_db:
            result = {
                "status": "scheduled",
                "scheduled_email_id": existing_db.get("scheduled_email_id"),
                "scheduled_at": f"{existing_db.get('scheduled_date')}T{existing_db.get('scheduled_time', '00:00')}:00",
                "scheduled_date": existing_db.get("scheduled_date"),
                "scheduled_time": existing_db.get("scheduled_time"),
                "recipient_count": 0,
                "message": "Email is already scheduled in database for this date.",
                "idempotent_replay": True,
                "idempotency_key": redis_key,
            }
            DispatchIdempotency.complete(redis_key, ttl, result)
            return result

        try:
            # Get module title for Supabase storage
            module_data = supabase_admin.table("processed_modules") \
                .select("title") \
                .eq("processed_module_id", sprint_id_for_users) \
                .maybe_single() \
                .execute()
            module_row = module_data.data if (module_data and getattr(module_data, "data", None)) else None

            # Store in Supabase scheduled_emails table
            email_result = await create_scheduled_email(
                company_id=company_id,
                subject=subject,
                body=html_body,
                recipient_emails=recipient_emails,
                schedule_type="one_time",
                scheduled_date=request.scheduled_date,
                scheduled_time=request.scheduled_time,
                processed_module_id=sprint_id_for_users,
                module_title=module_row.get("title") if module_row else None,
                content_types=request.selected_content,
                custom_flashcards=request.customFlashcards,
                custom_audio_url=request.customAudioUrl,
                is_active=True,
                created_by=user_id,
            )

            if email_result["error"]:
                raise HTTPException(status_code=500, detail=f"Failed to schedule email: {email_result['error']}")

            email_record = email_result["data"]
            scheduled_email_id = email_record.get("scheduled_email_id")

            result = {
                "status": "scheduled",
                "scheduled_email_id": scheduled_email_id,
                "scheduled_at": run_dt.isoformat(),
                "scheduled_date": request.scheduled_date,
                "scheduled_time": request.scheduled_time,
                "recipient_count": len(recipient_emails),
                "message": "Email scheduled successfully. Will be sent via cron job at the scheduled time.",
            }
            DispatchIdempotency.complete(redis_key, ttl, result)
            return result
        except Exception:
            DispatchIdempotency.release_on_failure(redis_key)
            raise

    # 4b. Send immediately
    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_pass = os.getenv("SMTP_PASS", "")
    from_email = os.getenv("FROM_EMAIL", smtp_user)

    if not smtp_user or not smtp_pass:
        DispatchIdempotency.release_on_failure(redis_key)
        raise HTTPException(status_code=500, detail="SMTP credentials not configured on server")

    sent_count = 0
    failed: List[str] = []

    try:
        server = smtplib.SMTP(smtp_host, smtp_port)
        server.starttls()
        server.login(smtp_user, smtp_pass)

        for email_addr in recipient_emails:
            try:
                msg = MIMEMultipart("alternative")
                msg["Subject"] = subject
                msg["From"] = from_email
                msg["To"] = email_addr
                msg.attach(MIMEText(html_body, "html"))
                server.sendmail(from_email, email_addr, msg.as_string())
                sent_count += 1
            except Exception:
                failed.append(email_addr)

        server.quit()
        result = {
            "message": f"Notify email sent to {sent_count}/{len(recipient_emails)} users",
            "sent_count": sent_count,
            "failed": failed,
            "selected_content": request.selected_content,
        }

        # Audit log notify-email dispatch
        await log_audit_event(
            action="BULK_NOTIFY_EMAIL_DISPATCHED",
            action_category="DISPATCH",
            target_type="dispatch",
            target_id=str(first_module_id),
            company_id=company_id,
            request=http_request,
            auth_ctx=auth_ctx,
            details={
                "module_ids": target_module_ids,
                "selected_content": request.selected_content,
                "sent_count": sent_count,
                "failed_count": len(failed),
                "total_recipients": len(recipient_emails),
            },
        )

        DispatchIdempotency.complete(redis_key, ttl, result)
        return result
    except Exception as e:
        DispatchIdempotency.release_on_failure(redis_key)
        raise HTTPException(status_code=500, detail=f"SMTP connection failed: {str(e)}")


# ── Multi-Module Staggered Schedule ───────────────────────────────────────────
# When the admin selects N modules and a recurring day/time, we schedule one
# job per module, each offset by 1 week:
#   Module 1 → first upcoming <day> at <time>
#   Module 2 → first upcoming <day> + 7 days
#   Module 3 → first upcoming <day> + 14 days  … and so on.

_DAY_MAP = {"Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6}


def _next_weekday(day_name: str, hour: int, minute: int) -> datetime:
    """Return the next future UTC datetime that falls on day_name at hour:minute UTC.

    Returns a timezone-aware UTC datetime so isoformat() always includes +00:00
    and APScheduler fires at the correct wall-clock UTC time regardless of the
    server's local timezone.
    """
    from datetime import timezone as _tz

    target_wd = _DAY_MAP.get(day_name, 0)
    now_utc = datetime.now(_tz.utc)

    # Build today's candidate at the requested HH:MM UTC (timezone-aware)
    candidate = now_utc.replace(hour=hour, minute=minute, second=0, microsecond=0)

    # How many days until target_wd? (weekday(): Mon=0 … Sun=6)
    days_ahead = (target_wd - now_utc.weekday()) % 7
    candidate += timedelta(days=days_ahead)

    # If the candidate is not strictly in the future, push one full week ahead
    if candidate <= now_utc:
        candidate += timedelta(weeks=1)

    return candidate


class ScheduleMultiModuleItem(BaseModel):
    """One entry: module + content type + scheduling info (recurring or one-time)."""
    module_id: str                                  # processed_module_id
    content_type: str                               # e.g. "flashcards" or "audio"
   
    # ── SCHEDULING: choose one ──
    day_of_week: Optional[str] = None               # For recurring: "Mon" | "Tue" | … | "Sun"
    scheduled_date: Optional[str] = None            # For one-time: "YYYY-MM-DD"
   
    customFlashcards: Optional[List[Dict[str, Any]]] = None  # Module-specific custom flashcards
    customAudioUrl: Optional[str] = None            # Module-specific custom audio URL


class ScheduleMultiModuleRequest(BaseModel):
    """Schedule emails with paired module-content-scheduling mappings.
   
    Supports TWO modes:
   
    1. RECURRING (day-of-week):
       - Each item has day_of_week: "Mon", "Tue", etc
       - scheduled_date is null/omitted
       - scheduled_time: shared time (e.g. "09:00")
       - Emails send on that day every week at that time
   
    2. ONE-TIME (specific date):
       - Each item has scheduled_date: "YYYY-MM-DD"
       - day_of_week is null/omitted
       - scheduled_time: shared time (e.g. "09:00")
       - Emails send once on that exact date/time

    Example 1 (Recurring):
      [
        {
          module_id: "A",
          content_type: "flashcards",
          day_of_week: "Tue"
        },
        {
          module_id: "B",
          content_type: "audio",
          day_of_week: "Tue"
        }
      ]
      scheduled_time: "09:00"
   
    Example 2 (One-time):
      [
        {
          module_id: "A",
          content_type: "flashcards",
          scheduled_date: "2026-03-20"
        },
        {
          module_id: "B",
          content_type: "audio",
          scheduled_date: "2026-03-20"
        }
      ]
      scheduled_time: "09:00"
    """
    schedule_items: List[ScheduleMultiModuleItem]   # module + content + day/date + per-module custom content pairings
    scheduled_time: str                             # "HH:MM" in UTC (applied to all items)
    idempotency_key: Optional[str] = None


@router.post("/schedule-multi-module")
async def schedule_multi_module(
    request: ScheduleMultiModuleRequest,
    http_request: Request = None,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
):
    user_id = auth_ctx.user_id
    """
    Schedule emails with paired module-content-scheduling mappings.
   
    Supports TWO modes:
   
    MODE 1 - RECURRING (day-of-week):
      All items have day_of_week (e.g., "Tue")
      Emails send on that day every week at scheduled_time
      Example:
        Module A → Flashcards → Every Tuesday 09:00 UTC
        Module B → Audio       → Every Tuesday 09:00 UTC
   
    MODE 2 - ONE-TIME (specific date):
      All items have scheduled_date (e.g., "2026-03-20")
      Emails send once on that date at scheduled_time
      Example:
        Module A → Flashcards → 2026-03-20 09:00 UTC (one-time)
        Module B → Audio       → 2026-03-20 09:00 UTC (one-time)
    """
    if not request.schedule_items:
        raise HTTPException(status_code=400, detail="schedule_items must not be empty")

    first_mod = request.schedule_items[0].module_id
    company_id = await _resolve_company_id(auth_ctx, first_mod)
    raw_key = request.idempotency_key or x_idempotency_key
    first_date = request.schedule_items[0].scheduled_date if request.schedule_items[0].scheduled_date else None
    redis_key, ttl = DispatchIdempotency.build_key(
        channel="multi_email_schedule",
        module_id=first_mod,
        company_id=company_id,
        scheduled_date=first_date,
        custom_key=raw_key,
    )

    replay = DispatchIdempotency.acquire(
        redis_key, ttl, {"user_id": user_id, "company_id": company_id, "action": "schedule_multi_module"}
    )
    if replay is not None:
        return replay

    try:
        try:
            hour, minute = [int(x) for x in request.scheduled_time.split(":")]
        except ValueError:
            raise HTTPException(status_code=400, detail="scheduled_time must be HH:MM")

        # ── Determine scheduling mode ──
        has_day_of_week = any(item.day_of_week for item in request.schedule_items)
        has_scheduled_date = any(item.scheduled_date for item in request.schedule_items)
       
        if has_day_of_week and has_scheduled_date:
            raise HTTPException(
                status_code=400,
                detail="Mixed scheduling: cannot mix day_of_week and scheduled_date. Choose one mode.",
            )
       
        if not has_day_of_week and not has_scheduled_date:
            raise HTTPException(
                status_code=400,
                detail="No scheduling provided: either all items need day_of_week (recurring) OR all need scheduled_date (one-time)",
            )
       
        is_recurring_mode = has_day_of_week
       
        print(f"\n[SCHEDULE DEBUG] {'='*80}")
        print(f"[SCHEDULE DEBUG] MODE: {'RECURRING (day-of-week)' if is_recurring_mode else 'ONE-TIME (specific date)'}")
        print(f"[SCHEDULE DEBUG] Total items: {len(request.schedule_items)}")
        print(f"[SCHEDULE DEBUG] Scheduled time: {request.scheduled_time} UTC")
        print(f"[SCHEDULE DEBUG] {'='*80}")

        scheduled_jobs = []

        for idx, item in enumerate(request.schedule_items):
            module_id = item.module_id
            content_type = item.content_type
           
            # ── Determine run_date based on mode ──
            if is_recurring_mode:
                # RECURRING MODE: day_of_week
                day_of_week = item.day_of_week
                if not day_of_week:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Item {idx}: day_of_week required in recurring mode",
                    )
               
                if day_of_week not in _DAY_MAP:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Item {idx}: day_of_week must be one of {list(_DAY_MAP.keys())}, got {day_of_week}",
                    )
               
                run_dt = _next_weekday(day_of_week, hour, minute)
                print(f"[SCHEDULE DEBUG] Item {idx}: {module_id} → Every {day_of_week} @ {hour:02d}:{minute:02d} UTC → Next: {run_dt}")
            else:
                # ONE-TIME MODE: scheduled_date
                scheduled_date = item.scheduled_date
                if not scheduled_date:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Item {idx}: scheduled_date required in one-time mode",
                    )
               
                try:
                    run_dt = datetime.strptime(
                        f"{scheduled_date} {request.scheduled_time}", "%Y-%m-%d %H:%M"
                    )
                    # Make timezone-aware (UTC)
                    from datetime import timezone as _tz
                    run_dt = run_dt.replace(tzinfo=_tz.utc)
                except ValueError:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Item {idx}: Invalid date/time. Expected scheduled_date='YYYY-MM-DD' and scheduled_time='HH:MM'",
                    )
               
                # Validate it's in the future
                from datetime import timezone as _tz
                if run_dt <= datetime.now(_tz.utc):
                    raise HTTPException(
                        status_code=400,
                        detail=f"Item {idx}: Scheduled time must be in the future (UTC)",
                    )
               
                print(f"[SCHEDULE DEBUG] Item {idx}: {module_id} → One-time on {scheduled_date} @ {hour:02d}:{minute:02d} UTC → {run_dt}")

                # Deduplication check in DB for one-time schedule
                existing_db = DispatchIdempotency.check_db_scheduled_email(
                    company_id=company_id,
                    module_id=module_id,
                    scheduled_date=scheduled_date,
                )
                if existing_db:
                    scheduled_jobs.append({
                        "module_id": module_id,
                        "content_type": content_type,
                        "scheduled_date": scheduled_date,
                        "run_date": run_dt.isoformat(),
                        "recipient_count": 0,
                        "scheduled_email_id": existing_db.get("scheduled_email_id"),
                        "note": "Existing schedule found in database",
                    })
                    continue

            # Validate content type
            if content_type not in ["flashcards", "audio"]:
                raise HTTPException(
                    status_code=400,
                    detail=f"Item {idx}: content_type must be 'flashcards' or 'audio', got {content_type}",
                )

            # ── Fetch processed_module row ──
            pm_result = supabase_admin.table("processed_modules") \
                .select("processed_module_id, title, flashcard_data, audio_url, original_module_id") \
                .eq("processed_module_id", module_id) \
                .maybe_single() \
                .execute()

            pm_row = pm_result.data if (pm_result and getattr(pm_result, "data", None)) else None
            if not pm_row:
                raise HTTPException(
                    status_code=404,
                    detail=f"Processed module {module_id} not found in processed_modules",
                )

            module_title = pm_row.get("title") or module_id
            original_module_id = pm_row.get("original_module_id")

            combined_flashcards: List[Dict[str, Any]] = pm_row.get("flashcard_data") or []
            audio_url_from_db: str = pm_row.get("audio_url") or ""

            module_data = {
                "title": module_title,
                "audio_url": audio_url_from_db,
                "flashcard_data": combined_flashcards,
            }

            # ── Build email with ONLY the paired content type ──
            selected_content = [content_type]  # Only include this specific content type
           
            html_body = build_email_body(
                module_data,
                selected_content,
                custom_flashcards=item.customFlashcards if content_type == "flashcards" else None,
                custom_audio_url=item.customAudioUrl if content_type == "audio" else None,
            )
            subject = f"Your training module is ready: {module_title}"

            # ── Fetch assigned users via the parent sprint ──
            lookup_id = original_module_id or module_id
            users_result = await get_assigned_users_for_sprint(lookup_id)
            if users_result["error"]:
                raise HTTPException(status_code=400, detail=users_result["error"])

            users_data = users_result["data"] or []
            recipient_emails = [u["email"] for u in users_data if u.get("email")]

            if not recipient_emails:
                # Still record the entry but flag no recipients
                scheduled_jobs.append({
                    "module_id": module_id,
                    "module_title": module_title,
                    "content_type": content_type,
                    "day_of_week": item.day_of_week if is_recurring_mode else None,
                    "scheduled_date": item.scheduled_date if not is_recurring_mode else None,
                    "run_date": run_dt.isoformat(),
                    "recipient_count": 0,
                    "scheduled_email_id": None,
                    "warning": "No users assigned to this module",
                })
                continue

            # ── Prepare days_of_week for recurring mode ──
            days_of_week_array = None
            if is_recurring_mode:
                day_name = item.day_of_week
                # Convert day name to weekday integer (0=Sun, 1=Mon, ..., 6=Sat)
                day_to_int = {"Sun": 0, "Mon": 1, "Tue": 2, "Wed": 3, "Thu": 4, "Fri": 5, "Sat": 6}
                days_of_week_array = [day_to_int.get(day_name, 0)]

            # ── Store in Supabase scheduled_emails table (not in APScheduler) ──
            email_result = await create_scheduled_email(
                company_id=company_id,
                subject=subject,
                body=html_body,
                recipient_emails=recipient_emails,
                schedule_type="recurring" if is_recurring_mode else "one_time",
                scheduled_date=item.scheduled_date if not is_recurring_mode else None,
                scheduled_time=request.scheduled_time,
                days_of_week=days_of_week_array,
                processed_module_id=module_id,
                original_module_id=original_module_id,
                module_title=module_title,
                content_types=[content_type],
                custom_flashcards=item.customFlashcards if content_type == "flashcards" else None,
                custom_audio_url=item.customAudioUrl if content_type == "audio" else None,
                is_active=True,
                created_by=user_id,
            )

            if email_result["error"]:
                raise HTTPException(
                    status_code=500,
                    detail=f"Item {idx}: Failed to schedule email: {email_result['error']}"
                )

            email_record = email_result["data"]
            scheduled_email_id = email_record.get("scheduled_email_id")

            scheduled_jobs.append({
                "module_id": module_id,
                "module_title": module_title,
                "content_type": content_type,
                "day_of_week": item.day_of_week if is_recurring_mode else None,
                "scheduled_date": item.scheduled_date if not is_recurring_mode else None,
                "run_date": run_dt.isoformat(),
                "recipient_count": len(recipient_emails),
                "scheduled_email_id": scheduled_email_id,
            })

        result = {
            "status": "multi_module_scheduled",
            "scheduled_time": request.scheduled_time,
            "total_items": len(request.schedule_items),
            "jobs": scheduled_jobs,
        }

        # Audit log multi-module dispatch scheduling
        await log_audit_event(
            action="MULTI_MODULE_DISPATCH_SCHEDULED",
            action_category="DISPATCH",
            target_type="dispatch",
            target_id=request.schedule_items[0].module_id if request.schedule_items else None,
            company_id=company_id,
            request=http_request,
            auth_ctx=auth_ctx,
            details={
                "total_items": len(request.schedule_items),
                "scheduled_time": request.scheduled_time,
                "job_count": len(scheduled_jobs),
            },
        )

        DispatchIdempotency.complete(redis_key, ttl, result)
        return result

    except HTTPException:
        DispatchIdempotency.release_on_failure(redis_key)
        raise  # re-raise FastAPI HTTP errors as-is (they already carry status codes)
    except Exception as exc:
        DispatchIdempotency.release_on_failure(redis_key)
        # Catch-all: log and return a proper 500 so CORS headers are always present
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"schedule-multi-module failed: {str(exc)}",
        )


@router.get("/bootstrap/{module_id}")
async def dispatch_bootstrap(
    module_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    result = await get_dispatch_bootstrap(module_id)

    if result["error"]:
        raise HTTPException(
            status_code=400,
            detail=result["error"]
        )

    return result["data"]


# ── WhatsApp Notification Endpoint ──────────────────────────────
@router.post("/notify-whatsapp")
async def notify_whatsapp(
    request: NotifyWhatsAppRequest,
    http_request: Request = None,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
):
    """
    Schedule or immediately send WhatsApp messages for content distribution.
    - Resolves dynamic audio, video, flashcards, mindmaps, and infographics from the database.
    - Sends ONLY to users who are actively assigned to the sprint in learning_plan.
    """
    user_id = auth_ctx.user_id
    from datetime import datetime, timedelta, date as dt_date

    # Determine if this should be dispatched immediately or scheduled
    is_immediate = (
        request.is_immediate is True
        or (request.schedule_type == "one_time" and not request.scheduled_date)
    )

    # ── Validate Input ──
    if not request.module_ids:
        raise HTTPException(status_code=400, detail="At least one module_id is required")
   
    if not request.selected_content:
        raise HTTPException(status_code=400, detail="At least one content type is required")
   
    if request.schedule_type not in ["one_time", "recurring"]:
        raise HTTPException(status_code=400, detail="Invalid schedule_type")
   
    if not is_immediate and request.schedule_type == "one_time" and not request.scheduled_date:
        raise HTTPException(status_code=400, detail="scheduled_date is required for one_time schedule")
   
    if not is_immediate and request.schedule_type == "recurring" and not request.days_of_week:
        raise HTTPException(status_code=400, detail="days_of_week is required for recurring schedule")

    # ── Generate Message Schedule ──
    # Create a cartesian product of modules x content_types
    messages_to_create = []
    for i, module_id in enumerate(request.module_ids):
        for j, content_type in enumerate(request.selected_content):
            message_order = i * len(request.selected_content) + j
            messages_to_create.append({
                "module_id": module_id,
                "content_type": content_type,
                "order": message_order,
            })

    print(f"[NOTIFY-WHATSAPP DEBUG] Generated {len(messages_to_create)} message schedules (is_immediate={is_immediate})")

    # ── Dry Run: Return what would be created ──
    if request.dry_run:
        preview = []
        for msg_plan in messages_to_create:
            module_result = await get_module_content(msg_plan["module_id"])
            if not module_result.get("error") and module_result.get("data"):
                module = module_result["data"]
                preview.append({
                    "module_id": msg_plan["module_id"],
                    "module_title": module.get("title", ""),
                    "content_type": msg_plan["content_type"],
                    "day_offset": msg_plan["order"],
                })
       
        return {
            "status": "dry_run",
            "message_count": len(preview),
            "messages": preview,
        }

    # ── Distributed Idempotency Lock ──
    raw_key = request.idempotency_key or x_idempotency_key
    first_mod = request.module_ids[0] if request.module_ids else "all"
    redis_key, ttl = DispatchIdempotency.build_key(
        channel="whatsapp",
        module_id=first_mod,
        company_id=request.company_id,
        scheduled_date=request.scheduled_date,
        custom_key=raw_key,
    )
    replay = DispatchIdempotency.acquire(
        redis_key, ttl, {"user_id": user_id, "company_id": request.company_id, "action": "notify_whatsapp"}
    )
    if replay is not None:
        return replay

    try:
        print(f"[NOTIFY-WHATSAPP] Received request for company_id={request.company_id} modules={request.module_ids}")
       
        # ── Create Scheduled Messages and Dispatch Records ──
        created_schedules = []
        all_users_affected = set()
        total_sent_count = 0
        total_failed_count = 0

        for msg_plan in messages_to_create:
            target_module_id = msg_plan["module_id"]
            content_type = msg_plan["content_type"]
            day_offset = msg_plan["order"]

            # Fetch dynamic module content
            module_result = await get_module_content(target_module_id)
            if module_result.get("error") or not module_result.get("data"):
                print(f"[NOTIFY-WHATSAPP DEBUG] Error fetching module {target_module_id}: {module_result.get('error')}")
                continue

            module = module_result["data"]
            module_title = module.get("title", "Learning Module")
            original_module_id = module.get("original_module_id") or request.sprint_id or target_module_id
            processed_module_id = module.get("processed_module_id") or target_module_id

            if is_immediate:
                message_date = dt_date.today().strftime("%Y-%m-%d")
            elif request.schedule_type == "one_time":
                schedule_date = datetime.strptime(request.scheduled_date, "%Y-%m-%d")
                message_date = (schedule_date + timedelta(days=day_offset)).strftime("%Y-%m-%d")
            else:
                message_date = None

            # Deduplication: Check DB if future schedule already exists for same (company_id, module_id, message_date)
            if not is_immediate and request.schedule_type == "one_time" and message_date:
                existing_wa = DispatchIdempotency.check_db_scheduled_whatsapp(
                    company_id=request.company_id,
                    module_id=processed_module_id,
                    scheduled_date=message_date,
                )
                if existing_wa:
                    print(f"[NOTIFY-WHATSAPP] Skipping duplicate schedule for module {processed_module_id} on {message_date} (already in DB)")
                    created_schedules.append({
                        "scheduled_whatsapp_id": existing_wa.get("scheduled_whatsapp_id"),
                        "module_id": processed_module_id,
                        "module_title": module_title,
                        "content_type": content_type,
                        "day_offset": day_offset,
                        "recipient_count": 0,
                        "scheduled_date": message_date,
                        "note": "Existing schedule found in database",
                    })
                    continue

            # Dynamic extraction from DB
            dynamic_video_url = module.get("video_url")
            dynamic_audio_url = request.customAudioUrl or request.custom_audio_url or module.get("audio_url")
            dynamic_flashcards = module.get("flashcard_data") or []
            sprint_image_url = module.get("sprint_image_url")
            mindmap_url = (module.get("mindmap_data") or {}).get("image_url") if isinstance(module.get("mindmap_data"), dict) else None
            infographic_url = (module.get("infographic_data") or {}).get("image_url") if isinstance(module.get("infographic_data"), dict) else None

            media_url = None
            selected_template = None

            if content_type == "flashcards":
                # Always format flashcards dynamically from database
                if dynamic_flashcards:
                    fc_body = formatter.format_flashcards(module.get("title", "Flashcards"), dynamic_flashcards, module_title)
                else:
                    fc_body = f"📚 *{module_title}*\n\nReview your key learning points on the platform! ✨"

                if request.custom_message:
                    message_body = f"{request.custom_message}\n\n{fc_body}"
                else:
                    message_body = fc_body

                # Flashcards selected: use approved lucid_image template with sprint cover image header
                media_url = sprint_image_url or "https://rest.dovesoft.io//tempMediaFiles/image.jpeg"
                media_type = "image"
                selected_template = "lucid_image"

            elif content_type == "audio":
                if request.custom_message:
                    message_body = request.custom_message
                else:
                    message_body = formatter.format_audio_message(module_title, module.get("title", "Audio Lesson"))

                # NOTE: Do NOT append URLs to message_body.
                # Meta WhatsApp silently drops template messages when body parameters contain URLs.
                # The audio link should be delivered via a CTA button in the template, not in body text.

                # Audio selected: use approved lucid_audio1 template with CTA dynamic TinyURL button
                media_url = dynamic_audio_url
                media_type = "audio" if dynamic_audio_url else None
                selected_template = "lucid_audio1"

            elif content_type == "video":
                if request.custom_message:
                    message_body = request.custom_message
                else:
                    message_body = formatter.format_video_message(module_title, module.get("title", "Video Lesson"))

                # Only attach video when video is explicitly selected (attached to header, do NOT append raw URL to body)
                media_url = dynamic_video_url
                media_type = "video" if dynamic_video_url else None
                selected_template = "lucid_video"

            elif content_type in ["mindmap", "infographic"]:
                img_url = mindmap_url if content_type == "mindmap" else infographic_url
                message_body = request.custom_message or (
                    formatter.format_mindmap_message(module_title, "Mind Map")
                    if content_type == "mindmap"
                    else formatter.format_infographic_message(module_title, "Infographic")
                )
                media_url = img_url or sprint_image_url or "https://rest.dovesoft.io//tempMediaFiles/image.jpeg"
                media_type = "image" if media_url else None
                selected_template = "lucid_image"

            else:
                message_body = request.custom_message or f"Training update: {module_title}"
                media_url = None
                media_type = None
                selected_template = "lucid_audio"

            # Strip any URLs from message_body before sending via template
            # Meta WhatsApp SILENTLY DROPS template messages when body parameters contain URLs
            import re
            message_body = re.sub(r'https?://\S+', '', message_body).strip()
            message_body = re.sub(r'🎬\s*\*?Watch Video:\*?', '', message_body).strip()
            message_body = re.sub(r'🎧\s*\*?Listen to Audio Lesson:\*?', '', message_body).strip()

            # Create scheduled_whatsapp record with dynamic media and body
            schedule_result = await create_scheduled_whatsapp(
                company_id=request.company_id,
                message_body=message_body,
                schedule_type=request.schedule_type,
                scheduled_time=request.scheduled_time,
                processed_module_id=processed_module_id,
                original_module_id=original_module_id,
                scheduled_date=message_date if request.schedule_type == "one_time" else None,
                days_of_week=request.days_of_week if request.schedule_type == "recurring" else None,
                media_url=media_url,
                media_type=media_type,
                is_active=True,
            )

            if schedule_result.get("error"):
                print(f"[NOTIFY-WHATSAPP DEBUG] Error creating schedule: {schedule_result['error']}")
                continue

            scheduled_msg = schedule_result["data"]
            scheduled_whatsapp_id = scheduled_msg.get("scheduled_whatsapp_id")

            # Fetch ONLY active users assigned to this sprint / module
            target_sprint_id = request.sprint_id or original_module_id
            users_result = await get_users_for_module(
                module_id=target_sprint_id,
                company_id=request.company_id,
                specific_user_ids=request.user_ids,
            )
            if users_result.get("error"):
                print(f"[NOTIFY-WHATSAPP DEBUG] Error fetching users: {users_result['error']}")
                continue

            users_data = users_result.get("data", [])
            print(f"[NOTIFY-WHATSAPP DEBUG] Found {len(users_data)} active assigned users for sprint {target_sprint_id}")

            if not users_data:
                print(f"[NOTIFY-WHATSAPP DEBUG] No active assigned users with phone numbers for sprint {target_sprint_id}")
                continue

            # Create dispatch records
            dispatch_result = await create_whatsapp_dispatch_batch(
                scheduled_whatsapp_id,
                users_data,
            )

            if dispatch_result.get("error"):
                print(f"[NOTIFY-WHATSAPP DEBUG] Error creating dispatch: {dispatch_result['error']}")
                continue

            dispatch_records = dispatch_result.get("data", [])

            # If immediate send requested, dispatch right away via DoveSoft WhatsApp API
            if is_immediate:
                import asyncio
                for idx, user in enumerate(users_data):
                    u_phone = user.get("phone_number")
                    u_name = user.get("name") or "Learner"
                    u_id = user.get("user_id")

                    # Stagger sends with 1.5s delay to avoid DoveSoft/Meta rate-limiting drops
                    if idx > 0:
                        await asyncio.sleep(1.5)

                    # Find matching dispatch record
                    disp_rec = next((d for d in dispatch_records if d.get("user_id") == u_id), None)
                    disp_id = disp_rec.get("whatsapp_dispatch_id") if disp_rec else None

                    print(f"[NOTIFY-WHATSAPP] 🚀 Sending to {u_phone} ({u_name}) via template '{selected_template}' (media: {media_url})...")
                    send_res = await whatsapp_service.send_template_message(
                        recipient_phone=u_phone,
                        user_name=u_name,
                        message_body=message_body,
                        media_url=media_url,
                        media_type=media_type,
                        template_name=selected_template,
                    )
                    print(f"[NOTIFY-WHATSAPP] Response for {u_phone}: success={send_res.get('success')}, message_id={send_res.get('message_id')}, error={send_res.get('error')}")

                    if send_res.get("success"):
                        total_sent_count += 1
                        if disp_id:
                            await update_dispatch_status(
                                disp_id,
                                "sent",
                                whatsapp_message_id=send_res.get("message_id")
                            )
                    else:
                        total_failed_count += 1
                        if disp_id:
                            await update_dispatch_status(
                                disp_id,
                                "failed",
                                error_message=send_res.get("error")
                            )

                if scheduled_whatsapp_id:
                    try:
                        await deactivate_scheduled_whatsapp(scheduled_whatsapp_id)
                    except Exception as deact_err:
                        print(f"[NOTIFY-WHATSAPP] Note: could not deactivate immediate scheduled record: {deact_err}")

            for user in users_data:
                all_users_affected.add(user["user_id"])

            created_schedules.append({
                "scheduled_whatsapp_id": scheduled_whatsapp_id,
                "module_id": processed_module_id,
                "module_title": module_title,
                "content_type": content_type,
                "day_offset": day_offset,
                "recipient_count": len(users_data),
                "scheduled_date": message_date if request.schedule_type == "one_time" else None,
            })

        status_label = "sent" if is_immediate else "scheduled"
        result = {
            "status": status_label,
            "schedule_type": "immediate" if is_immediate else request.schedule_type,
            "scheduled_time": request.scheduled_time,
            "total_messages": len(created_schedules),
            "unique_recipients": len(all_users_affected),
            "sent_count": total_sent_count if is_immediate else 0,
            "failed_count": total_failed_count if is_immediate else 0,
            "messages": created_schedules,
        }

        # Audit log bulk WhatsApp dispatch
        await log_audit_event(
            action="BULK_WHATSAPP_DISPATCHED",
            action_category="DISPATCH",
            target_type="dispatch",
            target_id=str(request.company_id),
            company_id=str(request.company_id),
            request=http_request,
            auth_ctx=auth_ctx,
            details={
                "schedule_type": request.schedule_type,
                "scheduled_time": request.scheduled_time,
                "total_messages": len(created_schedules),
                "unique_recipients": len(all_users_affected),
                "module_ids": request.module_ids,
            },
        )

        DispatchIdempotency.complete(redis_key, ttl, result)
        return result

    except HTTPException:
        DispatchIdempotency.release_on_failure(redis_key)
        raise
    except Exception as exc:
        DispatchIdempotency.release_on_failure(redis_key)
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"notify-whatsapp failed: {str(exc)}",
        )
