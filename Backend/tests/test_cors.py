import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from utils.cors import build_cors_origin_regex, is_cors_origin_allowed


def test_build_cors_origin_regex_matches_subdomains_and_root_for_env_domains():
    pattern = re.compile(build_cors_origin_regex("workfloww.ai"))
    assert pattern.match("https://ey.workfloww.ai")
    assert pattern.match("https://thebeercafe.workfloww.ai")
    assert pattern.match("https://lucid.workfloww.ai")
    assert pattern.match("https://workfloww.ai")
    assert pattern.match("http://acme.localhost:3000")
    assert pattern.match("http://localhost:3000")


def test_build_cors_origin_regex_rejects_spoofed_or_untrusted_origins():
    pattern = re.compile(build_cors_origin_regex("workfloww.ai"))
    assert not pattern.match("https://workfloww.ai.evil.com")
    assert not pattern.match("https://evilworkfloww.ai")
    assert not pattern.match("http://ey.workfloww.ai")  # http not allowed for prod domain
    assert not pattern.match("https://a.b.workfloww.ai")  # multi-level subdomain rejected


def test_build_cors_origin_regex_supports_multiple_comma_separated_domains():
    pattern = re.compile(build_cors_origin_regex("workfloww.ai, *.example.com , https://custom.org/"))
    assert pattern.match("https://ey.workfloww.ai")
    assert pattern.match("https://app.example.com")
    assert pattern.match("https://custom.org")


def test_is_cors_origin_allowed_checks_exact_and_regex():
    pattern = re.compile(build_cors_origin_regex("workfloww.ai"))
    allowed = {"https://dev-lucid.vercel.app"}
    assert is_cors_origin_allowed("https://dev-lucid.vercel.app/", allowed, pattern)
    assert is_cors_origin_allowed("https://thebeercafe.workfloww.ai", allowed, pattern)
    assert not is_cors_origin_allowed("https://evil.com", allowed, pattern)
    assert not is_cors_origin_allowed("", allowed, pattern)
