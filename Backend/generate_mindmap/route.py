import os
import re
import json
from typing import List, Dict, Any

from fastapi import APIRouter, Request, Depends
from fastapi.responses import JSONResponse
from ai.ai_gateway import AI
from ai.types import AIRequest
from utils.auth import RequestAuth, get_request_auth_required, get_effective_company_id, require_addon, get_request_auth_gradual, resolve_acting_identity
from fastapi import HTTPException
# import google.generativeai as genai

router = APIRouter(dependencies=[Depends(require_addon("lucid_studio_mindmap"))])

# genAI = genai.GenerativeModel("gemini-2.5-flash-lite") if (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")) else None


# ------------------------------------------------------------------
# TYPES
# ------------------------------------------------------------------

MindGraph = Dict[str, List[Dict[str, Any]]]


# ------------------------------------------------------------------
# STRIP HTML HELPER
# ------------------------------------------------------------------

def strip_html(text: str) -> str:
    if not text:
        return ""
    # Replace block-level tags with newlines to preserve structure/line breaks
    text = re.sub(r"</?(p|div|br|h[1-6]|li|tr|section|article|blockquote)[^>]*>", "\n", text, flags=re.I)
    # Strip all other HTML tags
    text = re.sub(r"<[^>]+>", " ", text)
    # Decode basic HTML entities
    text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
    # Clean up excess spaces but keep newlines
    lines = []
    for line in text.split("\n"):
        cleaned_line = re.sub(r"\s+", " ", line).strip()
        if cleaned_line:
            lines.append(cleaned_line)
    return "\n".join(lines)


# ------------------------------------------------------------------
# SPLIT INTO SECTIONS
# ------------------------------------------------------------------

def splitIntoSections(content: str):
    sections = []
    if not content or not content.strip():
        return sections

    cleaned = content.replace("\r", "\n")
    lines = cleaned.split("\n")

    currentTitle = ""
    buffer = []

    def pushBuffer():
        nonlocal buffer
        text = "\n".join(buffer).strip()
        if text:
            sections.append({"title": currentTitle or "Detail", "text": text})
        buffer = []

    for l in lines:
        l = l.strip()
        if not l:
            if buffer:
                buffer.append("")
            continue

        if re.match(r"^Learning Objectives?:", l, re.I):
            if buffer: pushBuffer()
            currentTitle = "Learning Objectives"
            continue

        if re.match(r"^Section\s+\d+", l, re.I):
            if buffer: pushBuffer()
            currentTitle = re.sub(r"^Section\s+\d+\s*:\s*", "", l, flags=re.I).strip() or l
            continue

        if re.match(r"^Activity\s+\d+", l, re.I):
            if buffer: pushBuffer()
            currentTitle = l
            continue

        if re.match(r"^Module Summary:", l, re.I):
            if buffer: pushBuffer()
            currentTitle = "Module Summary"
            continue

        if re.match(r"^Discussion Prompts?:", l, re.I):
            if buffer: pushBuffer()
            currentTitle = "Discussion Prompts"
            continue

        if re.match(r"^[A-Z][A-Z\s]{3,}:$", l) or l.endswith(":"):
            if buffer: pushBuffer()
            currentTitle = l.rstrip(":").strip()
            continue

        buffer.append(l)

    if buffer:
        pushBuffer()

    return sections


# ------------------------------------------------------------------
# TOP SENTENCES
# ------------------------------------------------------------------

def topSentences(text: str, max=3):
    if not text:
        return []
    s = re.findall(r"[^.!?]+[.!?]?", text.replace("\n", " "))
    return [t.strip().replace('"', '').replace("'", "").replace("`", "") for t in s[:max]]


# ------------------------------------------------------------------
# CREATE MIND GRAPH (HEURISTIC)
# ------------------------------------------------------------------

def createMindGraph(content: str, title: str = "", branchCount=4) -> MindGraph:
    nodes = []
    edges = []

    rootId = "1"
    nodes.append({
        "id": rootId,
        "label": (title or "Study Material").strip()[:80] or "Study Material",
        "x": 250,
        "y": 0
    })

    sections = splitIntoSections(content)

    branchLabels = []
    for s in sections:
        if s["title"].strip() and len(branchLabels) < branchCount:
            branchLabels.append(s["title"].strip())

    for s in sections:
        if len(branchLabels) >= branchCount:
            break
        if not s["title"] or s["title"] == "Detail":
            head = topSentences(s["text"], 1)
            if head:
                branchLabels.append(head[0][:60])

    if len(branchLabels) < branchCount:
        paras = [p.strip() for p in re.split(r"\n\s*\n+", content) if p.strip()]
        for p in paras:
            if len(branchLabels) >= branchCount:
                break
            s = topSentences(p, 1)
            if s:
                branchLabels.append(s[0])

    if len(branchLabels) > 6:
        branchLabels = branchLabels[:6]
    while len(branchLabels) < 4:
        branchLabels.append("Key Concept")

    def estimateWidth(text: str):
        return max(80, min(360, len(text) * 7 + 40))

    branchInfos = []
    for label in branchLabels:
        matching = next((s for s in sections if s["title"].strip() == label), None)
        subSource = matching["text"] if matching else ""
        points = topSentences(subSource or label, 4)
        maxSub = min(4, max(2, len(points) or 2))
        subPoints = [p[:80] for p in points[:maxSub]]

        labelW = estimateWidth(label[:80])
        subW = max([estimateWidth(p) for p in subPoints], default=80)
        gap = 24
        subSpan = len(subPoints) * subW + (len(subPoints) - 1) * gap if subPoints else subW
        slotWidth = max(160, min(1200, max(labelW, subSpan) + 40))

        branchInfos.append({"label": label[:80], "subPoints": subPoints, "slotWidth": slotWidth})

    cursorX = 50

    for info in branchInfos:
        id = str(len(nodes) + 1)
        slotMid = round(cursorX + info["slotWidth"] / 2)
        nodes.append({"id": id, "label": info["label"], "x": slotMid, "y": 120})
        edges.append({"from": rootId, "to": id})

        subWidths = [estimateWidth(p) for p in info["subPoints"]]
        totalSubWidth = sum(subWidths)
        gaps = (len(subWidths) - 1) * 24 if len(subWidths) > 1 else 0
        startX = slotMid - round((totalSubWidth + gaps) / 2)

        sx = startX
        for p, w in zip(info["subPoints"], subWidths):
            sid = str(len(nodes) + 1)
            nodeMid = sx + round(w / 2)
            nodes.append({"id": sid, "label": p, "x": nodeMid, "y": 240})
            edges.append({"from": id, "to": sid})
            sx += w + 24

        cursorX += info["slotWidth"]

    return {"nodes": nodes, "edges": edges}

# ------------------------------------------------------------------
# AI MINDMAP GENERATION
# ------------------------------------------------------------------

async def generateMindGraphWithAI(
    content: str,
    title: str,
    company_id: str,
    user_id: str,
) -> MindGraph:

    print("[generate-mindmap] Calling AI Gateway")

    ai_response = await AI.execute(
        AIRequest(
            feature="mindmap_generation",
            company_id=str(company_id),
            user_id=str(user_id),
            route="/generate-mindmap",
            prompt_type="default",
            variables={
                "title": title,
                "content": content,
            },
            response_format="text",
        )
    )

    if not ai_response or not ai_response.content:
        raise Exception("Mindmap generation returned empty AI response.")

    text = str(ai_response.content).strip()

    print(
        "[generate-mindmap] AI Gateway:",
        ai_response.provider,
        ai_response.model,
        "prompt_version=",
        ai_response.prompt_version,
    )

    print(
        "[generate-mindmap] Raw AI response length:",
        len(text),
    )

    print(
        "[generate-mindmap] Raw AI response preview:",
        text[:1000],
    )

    jsonText = text

    jsonMatch = re.search(
        r"```json\s*([\s\S]*?)\s*```",
        text,
        re.IGNORECASE,
    ) or re.search(
        r"```\s*([\s\S]*?)\s*```",
        text,
    )

    if jsonMatch:
        jsonText = jsonMatch.group(1).strip()
    else:
        firstBrace = text.find("{")
        lastBrace = text.rfind("}")

        if firstBrace != -1 and lastBrace != -1:
            jsonText = text[firstBrace:lastBrace + 1]

    try:
        data = json.loads(jsonText)
    except Exception as parse_error:
        print(
            "[generate-mindmap] Failed to parse AI JSON:",
            parse_error,
        )
        raise Exception(
            "Could not parse the mindmap data returned by the AI model."
        )

    if not isinstance(data, dict):
        raise Exception("AI returned an invalid mindmap structure.")

    nodes = data.get("nodes")
    edges = data.get("edges")

    if not isinstance(nodes, list) or not nodes:
        raise Exception("AI returned an invalid mindmap nodes structure.")

    if not isinstance(edges, list):
        raise Exception("AI returned an invalid mindmap edges structure.")

    if not any(str(node.get("id")) == "1" for node in nodes):
        raise Exception("AI mindmap is missing the root node.")

    return data
# ------------------------------------------------------------------
# ROUTE
# ------------------------------------------------------------------

# @router.post("/generate-mindmap")
# async def POST(req: Request):
#     try:
#         body = await req.json()
#         content = str(body.get("content") or "")
#         title = str(body.get("title") or "")

#         # Clean HTML tags preserving block structures
#         content = strip_html(content)

#         gemKey = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or os.getenv("GENAI_API_KEY")

#         if gemKey:
#             try:
#                 genai.configure(api_key=gemKey)
#                 model = genai.GenerativeModel("gemini-2.5-flash-lite")

#                 system = """You are a helpful assistant that converts study material into a compact mind-map JSON suitable for NotebookLM.
# Output ONLY valid JSON with two keys: nodes and edges. nodes is an array of { id, label, x, y } and edges is an array of { from, to }.
# Constraints: 1 root node (id "1") at y=0; 4 to 6 main branches (children of root) at y=120; each branch should have 2 to 4 sub-nodes at y=240.
# Keep labels short (<=80 chars), concise, and hierarchical. Do not include extra fields. Use numeric string ids ("1","2",...).
# If content is long, prioritize main concepts, section headings, and key bullets."""

#                 prompt = f"Title: {title}\n\nContent:\n{content}"
#                 result = model.generate_content(system + "\n\n" + prompt)
#                 aiText = result.text or ""

#                 try:
#                     firstChar = aiText.find("{")
#                     lastChar = aiText.rfind("}")
#                     jsonText = aiText[firstChar:lastChar + 1] if firstChar != -1 and lastChar != -1 else aiText
#                     parsed = json.loads(jsonText)
#                 except:
#                     parsed = None

#                 if parsed and isinstance(parsed.get("nodes"), list) and isinstance(parsed.get("edges"), list) and any(str(n.get("id")) == "1" for n in parsed["nodes"]):
#                     return JSONResponse(parsed)

#             except Exception as gemErr:
#                 print("Gemini mindmap generation failed:", gemErr)

#         graph = createMindGraph(content, title, 4)
#         return JSONResponse(graph)

#     except Exception as e:
#         return JSONResponse({"error": str(e)}, status_code=500)

# ------------------------------------------------------------------
# ROUTE
# ------------------------------------------------------------------

@router.post("/generate-mindmap")
async def POST(req: Request, auth_ctx: RequestAuth = Depends(get_request_auth_gradual)):
    try:
        body = await req.json()

        content = str(body.get("content") or "")
        title = str(body.get("title") or "")
        user_id, company_id = await resolve_acting_identity(auth_ctx, body.get("user_id"), body.get("company_id"))

        if not content:
            return JSONResponse(
                {"error": "Content is required"},
                status_code=400,
            )

        if not title:
            return JSONResponse(
                {"error": "Title is required"},
                status_code=400,
            )

        if not company_id:
            return JSONResponse(
                {"error": "Company ID is required"},
                status_code=400,
            )

        if not user_id:
            return JSONResponse(
                {"error": "User ID is required"},
                status_code=400,
            )

        print("[generate-mindmap] Generating mindmap for:", title)
        print("[generate-mindmap] Content length:", len(content))
        print("[generate-mindmap] Company ID:", company_id)
        print("[generate-mindmap] User ID:", user_id)

        # Clean HTML tags while preserving document structure.
        content = strip_html(content)

        try:
            mindmap = await generateMindGraphWithAI(
                content=content,
                title=title,
                company_id=str(company_id),
                user_id=str(user_id),
            )

            print(
                "[generate-mindmap] Successfully generated AI mindmap:",
                f"nodes={len(mindmap.get('nodes', []))},",
                f"edges={len(mindmap.get('edges', []))}",
            )

            return JSONResponse(mindmap)

        except Exception as ai_error:
            print(
                "[generate-mindmap] AI generation failed:",
                ai_error,
            )

            print(
                "[generate-mindmap] Falling back to heuristic mindmap generation"
            )

            graph = createMindGraph(
                content,
                title,
                4,
            )

            return JSONResponse(graph)

    except HTTPException:
        raise  # authorization answers (403/401/404) must not be rewritten as a 500
    except Exception as e:
        print("[generate-mindmap] Error:", e)

        return JSONResponse(
            {"error": str(e)},
            status_code=500,
        )