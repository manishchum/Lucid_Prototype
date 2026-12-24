"""Build a self-contained SCORM 1.2 package from an interactive course manifest."""
from __future__ import annotations

import json
import os
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict
from xml.sax.saxutils import escape

from interactive_video.models import CourseManifest


def _runtime() -> str:
    return r'''(function () {
  function findApi(win) {
    for (var i = 0; i < 8 && win; i += 1) {
      if (win.API) return win.API;
      if (win.parent === win) break;
      win = win.parent;
    }
    return null;
  }
  var api = findApi(window);
  var state = { location: 0, score: 0, completed: false };
  window.LucidScorm = {
    init: function () {
      if (!api) return false;
      api.LMSInitialize("");
      var saved = api.LMSGetValue("cmi.suspend_data");
      if (saved) try { state = JSON.parse(saved); } catch (_) {}
      return true;
    },
    save: function (patch) {
      Object.assign(state, patch || {});
      if (!api) return;
      api.LMSSetValue("cmi.core.lesson_location", String(state.location || 0));
      api.LMSSetValue("cmi.suspend_data", JSON.stringify(state));
      api.LMSCommit("");
    },
    complete: function (score) {
      state.score = Math.round(Number(score || 0) * 100);
      state.completed = true;
      if (!api) return;
      api.LMSSetValue("cmi.core.score.raw", String(state.score));
      api.LMSSetValue("cmi.core.lesson_status", "completed");
      api.LMSCommit("");
    },
    finish: function () { if (api) { api.LMSCommit(""); api.LMSFinish(""); } }
  };
  window.addEventListener("beforeunload", function () { window.LucidScorm.save(state); });
})();
'''


def _html(course: Dict[str, Any]) -> str:
    return r'''<!doctype html>
<html><head><meta charset="utf-8"><title>''' + escape(course.get("title", "Lucid Course")) + r'''</title>
<style>body{font-family:Arial,sans-serif;background:#0f172a;color:#fff;margin:0}main{max-width:1100px;margin:auto;padding:24px}video{width:100%;background:#000;border-radius:12px}.toolbar{display:flex;gap:8px;align-items:center;margin:12px 0}.actions{display:flex;gap:8px}button,select{padding:10px 16px;border:0;border-radius:8px;cursor:pointer}#quiz{background:#1e293b;padding:16px;border-radius:12px;margin-top:16px}</style>
</head><body><main><h1 id="title"></h1><div class="toolbar"><label for="language">Language:</label><select id="language"></select></div><video id="player" controls></video><div class="actions"><button id="back">Previous</button><button id="next">Next</button><button id="complete">Complete</button></div><div id="quiz"></div></main>
<script src="runtime.js"></script><script>
(async function(){
  var course = await fetch('course.json').then(function(r){return r.json()});
  var title=document.getElementById('title'), player=document.getElementById('player'), quiz=document.getElementById('quiz'), language=document.getElementById('language'), i=0;
  title.textContent=course.title;
  (course.languages || ['en']).forEach(function(code){var option=document.createElement('option'); option.value=code; option.textContent=code === 'en' ? 'English' : (code === 'hi' ? 'Hindi' : code.toUpperCase()); language.appendChild(option);});
  function show(){var seg=course.segments[i], code=language.value || 'en'; player.src=seg['video_url_'+code] || ''; quiz.innerHTML=''; if(seg.quiz && seg.quiz.questions){var q=seg.quiz.questions[0]; quiz.innerHTML='<h3>'+q.text+'</h3>'+q.options.map(function(o,n){return '<label><input type="radio" name="q" value="'+n+'"> '+o+'</label><br/>'}).join('');} window.LucidScorm.save({location:i});}
  language.onchange=show;
  document.getElementById('back').onclick=function(){i=Math.max(0,i-1);show()}; document.getElementById('next').onclick=function(){i=Math.min(course.segments.length-1,i+1);show()};
  document.getElementById('complete').onclick=function(){window.LucidScorm.complete(1); alert('Course completed')}; window.LucidScorm.init(); show();
})();</script></body></html>'''


def _manifest(course: Dict[str, Any], identifier: str, asset_names: list[str]) -> str:
    title = escape(course.get("title", "Lucid Course"))
    asset_files = "".join(f'<file href="assets/{escape(name)}"/>' for name in asset_names)
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<manifest identifier="{identifier}" version="1.0" xmlns="http://www.imsproject.org/xsd/imscp_rootv1p1p2" xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:schemaLocation="http://www.imsproject.org/xsd/imscp_rootv1p1p2 imscp_rootv1p1p2.xsd http://www.adlnet.org/xsd/adlcp_rootv1p2 adlcp_rootv1p2.xsd">
<metadata><schema>ADL SCORM</schema><schemaversion>1.2</schemaversion></metadata>
<organizations default="ORG1"><organization identifier="ORG1"><title>{title}</title><item identifier="ITEM1" identifierref="RES1"><title>{title}</title></item></organization></organizations>
<resources><resource identifier="RES1" type="webcontent" adlcp:scormtype="sco" href="index.html"><file href="index.html"/><file href="runtime.js"/><file href="course.json"/><file href="styles.css"/>{asset_files}</resource></resources>
</manifest>'''


def build_scorm_package(manifest: CourseManifest, output_dir: str) -> str:
    root = Path(output_dir) / "scorm"
    assets = root / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    course = manifest.model_dump(mode="json")
    package_segments = []
    asset_names = []
    languages = set()
    for segment in manifest.segments:
        copied = dict(segment.model_dump(mode="json"))
        paths = dict(getattr(segment, "video_paths", {}) or {})
        if not paths:
            paths = {"en": segment.video_en_path, "hi": segment.video_hi_path}
        for lang, source in paths.items():
            if source and os.path.exists(source):
                name = f"{segment.id}_{lang}.mp4"
                shutil.copyfile(source, assets / name)
                copied[f"video_url_{lang}"] = f"assets/{name}"
                languages.add(lang)
                asset_names.append(name)
        package_segments.append(copied)
    course["segments"] = package_segments
    course["languages"] = sorted(languages) or ["en"]
    (root / "course.json").write_text(json.dumps(course, ensure_ascii=False), encoding="utf-8")
    (root / "index.html").write_text(_html(course), encoding="utf-8")
    (root / "runtime.js").write_text(_runtime(), encoding="utf-8")
    (root / "styles.css").write_text("body{margin:0}", encoding="utf-8")
    (root / "imsmanifest.xml").write_text(_manifest(course, manifest.course_id, asset_names), encoding="utf-8")
    package_path = Path(output_dir) / f"{manifest.course_id}.scorm.zip"
    with zipfile.ZipFile(package_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in root.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(root).as_posix())
    return str(package_path)
