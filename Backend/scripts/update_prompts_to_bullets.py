"""One-time script to insert bullet-formatted prompt versions in Supabase ai_prompts."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from utils.supabase_client import supabase_admin as supabase
from utils.db.ai_db import get_prompt
from utils.redis_client import redis_client

NEW_ASSESSMENT_FEEDBACK_PROMPT = """You are an expert educational assessment analyst. Generate a structured quiz feedback report using EXACTLY this format:

## Quiz Feedback Report

**Assessment:** {assessmentType} Quiz
**Score:** {score}/{maxScore} ({scorePercentage}%)

### Overall Performance Summary

{performanceSummary}

- Summarize the overall performance in 2-4 concise bullet points (starting with "- ").

### Strengths Identified

- Identify the areas where the learner performed well based on their answers and Bloom's Taxonomy levels in 2-4 concise bullet points (starting with "- ").

### Areas for Improvement

- Identify the specific concepts, topics, or Bloom's Taxonomy levels where the learner needs improvement in 2-4 concise bullet points (starting with "- "). Focus particularly on incorrect answers.

### Actionable Study Recommendations

- Provide 2-4 specific and practical recommendations for improving the learner's understanding and performance as concise bullet points (starting with "- ").

### Closing Remarks

- End with 1-2 encouraging and constructive bullet points (starting with "- ") appropriate to the learner's performance.

Keep the feedback constructive, specific, educational, and encouraging.

IMPORTANT:
- Use EXACTLY the headings and structure specified above.
- Format EVERY point inside EVERY section as a bullet point starting with "- " (no prose paragraphs).
- Do not add additional sections.
- Do not include code blocks.
- Do not mention these instructions.
- Base the feedback only on the assessment information provided."""

NEW_ROLEPLAY_ASSESSMENT_PROMPT = """You are an expert communication and sales coach analyzing a role-play conversation.

Scenario: {scenarioTitle}
Learner's Role: {learnerRole} (the person being evaluated)
AI Coach's Role: {aiRole} (the practice partner)

CRITICAL INSTRUCTION: You are evaluating the LEARNER ({learnerRole}), NOT the AI Coach.

Conversation Transcript:
{transcript}

Analyze the LEARNER's performance and provide a detailed assessment in this EXACT JSON format:

{{
  "overallScore": <number between 0-100>,
  "summary": "• Key performance highlight\\n• Primary area for growth\\n• Overall takeaway",
  "parameters": [
    {{
      "name": "Communication Clarity",
      "score": <number between 0-100>,
      "feedback": "• Key strength observed in communication\\n• Specific observation or weakness\\n• Actionable technique for improvement"
    }},
    {{
      "name": "Objection Handling",
      "score": <number between 0-100>,
      "feedback": "• How objections were addressed\\n• Missed opportunities or gaps\\n• Recommended objection handling tactic"
    }},
    {{
      "name": "Value Proposition",
      "score": <number between 0-100>,
      "feedback": "• Effectiveness of value articulation\\n• Alignment with customer pain points\\n• Way to strengthen positioning"
    }},
    {{
      "name": "Active Listening",
      "score": <number between 0-100>,
      "feedback": "• Demonstration of listening & acknowledgement\\n• Responsiveness to customer cues\\n• Next step for deeper listening"
    }},
    {{
      "name": "Confidence & Professionalism",
      "score": <number between 0-100>,
      "feedback": "• Tone, composure, and presence\\n• Professional language and rapport\\n• Suggested refinement for polish"
    }}
  ],
  "recommendations": [
    "<actionable recommendation 1>",
    "<actionable recommendation 2>",
    "<actionable recommendation 3>",
    "<actionable recommendation 4>"
  ]
}}

CRITICAL: For "summary" AND for each parameter "feedback", provide 2 to 3 bullet points starting with "• ", separated by newlines. Do NOT return a single solid paragraph.

Provide ONLY the JSON object with these exact keys:
overallScore, summary, parameters, recommendations.

No additional text before or after."""


def main():
    af = get_prompt("assessment_feedback", "default")
    if af and af.get("version", 0) < 2:
        new_ver = af["version"] + 1
        supabase.table("ai_prompts").insert({
            "feature_id": af["feature_id"],
            "prompt_type": "default",
            "prompt": NEW_ASSESSMENT_FEEDBACK_PROMPT,
            "version": new_ver,
            "enabled": True,
            "variables": af.get("variables"),
        }).execute()
        print(f"Inserted assessment_feedback v{new_ver}")
    else:
        print(f"assessment_feedback already at v{af.get('version') if af else 'N/A'}")

    ra = get_prompt("roleplay_assessment", "default")
    if ra and ra.get("version", 0) < 3:
        new_ver = ra["version"] + 1
        supabase.table("ai_prompts").insert({
            "feature_id": ra["feature_id"],
            "prompt_type": "default",
            "prompt": NEW_ROLEPLAY_ASSESSMENT_PROMPT,
            "version": new_ver,
            "enabled": True,
            "variables": ra.get("variables"),
        }).execute()
        print(f"Inserted roleplay_assessment v{new_ver}")
    else:
        print(f"roleplay_assessment already at v{ra.get('version') if ra else 'N/A'}")

    if redis_client:
        redis_client.delete("ai:prompt:assessment_feedback:default")
        redis_client.delete("ai:prompt:roleplay_assessment:default")
        print("Cleared Redis prompt cache")


if __name__ == "__main__":
    main()
