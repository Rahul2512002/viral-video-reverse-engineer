import json
import os
import re
import tempfile
import time
from datetime import datetime
from pathlib import Path

import gradio as gr
import yt_dlp
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

client = genai.Client()

OUTPUT_ROOT = Path(os.getenv("BLUEPRINTS_DIR", "blueprints"))
PRIMARY_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-2.5-flash")

class SceneBreakdown(BaseModel):
    timestamp: str = Field(description="Exact start-end, e.g., 0:00 - 0:09")
    duration_seconds: float = Field(description="Numeric duration of this scene in seconds")
    cut_count: int = Field(description="Approximate number of visual cuts inside this scene")
    visual_action: str = Field(description="Only what is clearly visible; say 'unclear' if blurry")
    camera_and_lighting: str = Field(description="Camera movement, lens feel, lighting")
    audio_and_text: str = Field(
        description="Exact spoken words/translation, SFX, and visible on-screen text"
    )
    source_notes: str = Field(
        description=(
            "Specify whether product names/specs came from spoken audio, on-screen text, "
            "or visual inference; flag anything unverified"
        )
    )
    ai_video_prompt: str = Field(
        description="Exact prompt to recreate this shot in Veo/Sora/Kling"
    )

class ViralBlueprint(BaseModel):
    hook_analysis: str = Field(description="Why the first 3 seconds stop the scroll")
    retention_mechanics: list[str] = Field(
        description="Pacing, pattern interrupts, open loops used"
    )
    overall_aesthetic: str = Field(description="Color grading, aspect ratio, vibe, audio style")
    unverified_claims_or_specs: list[str] = Field(
        description=(
            "Any product names, chips, prices, or benchmark numbers mentioned that could not be "
            "clearly verified from the footage"
        )
    )
    reusable_script_template: str = Field(
        description="Fill-in-the-blank script for any niche"
    )
    scene_by_scene: list[SceneBreakdown]

class TanglishSceneScript(BaseModel):
    timestamp: str
    visual_cue: str
    on_screen_text: str
    tanglish_voiceover: str
    english_backup_line: str

class TanglishScriptPack(BaseModel):
    title_options: list[str]
    fact_check_warning: str
    tanglish_script: list[TanglishSceneScript]
    pinned_comment_cta: str

def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return slug[:40] or "video"

def _make_run_dir(source_label: str, output_root: Path = OUTPUT_ROOT) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = Path(output_root) / f"{stamp}_{_slugify(source_label)}"
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir

def generate_with_retry(contents, config, max_attempts: int = 4):
    models = []
    for name in (PRIMARY_MODEL, FALLBACK_MODEL):
        if name and name not in models:
            models.append(name)

    last_err = None
    for model_name in models:
        for attempt in range(1, max_attempts + 1):
            try:
                return client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
            except Exception as e:
                last_err = e
                msg = str(e)
                is_transient = (
                    "503" in msg
                    or "UNAVAILABLE" in msg
                    or "429" in msg
                    or "RESOURCE_EXHAUSTED" in msg
                )
                if not is_transient or attempt == max_attempts:
                    break
                sleep_s = min(2**attempt, 16)
                print(
                    f"[retry] {model_name} attempt {attempt}/{max_attempts} failed "
                    f"({msg}); sleeping {sleep_s}s"
                )
                time.sleep(sleep_s)

    raise last_err

def download_video(url: str, output_dir: str) -> str:
    output_path = os.path.join(output_dir, "video.mp4")
    ydl_opts = {
        "outtmpl": output_path,
        "format": "best[ext=mp4]/best",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])
    return output_path

def save_blueprint_artifacts(
    blueprint_json_text: str,
    source_label: str = "",
    run_dir: Path | None = None,
) -> tuple[Path, Path, str]:
    """Saves blueprint.json and storyboard.md locally."""
    run_dir = run_dir or _make_run_dir(source_label)
    json_path = run_dir / "blueprint.json"
    md_path = run_dir / "storyboard.md"

    data = json.loads(blueprint_json_text)
    json_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    scenes = data.get("scene_by_scene", [])
    total_duration = sum(float(s.get("duration_seconds", 0) or 0) for s in scenes)
    total_cuts = sum(int(s.get("cut_count", 0) or 0) for s in scenes)

    safe_source = (
        f"<{source_label}>"
        if source_label.startswith("http")
        else (source_label or "local upload")
    )
    lines = [
        "# Viral Video Storyboard & Blueprint",
        "",
        f"- **Source:** {safe_source}",
        f"- **Generated:** {datetime.now().isoformat(timespec='seconds')}",
        f"- **Scenes:** {len(scenes)} | **Total Duration:** {total_duration:.1f}s | **Total Cuts:** {total_cuts}",
        "",
        "## Hook Analysis",
        data.get("hook_analysis", ""),
        "",
        "## Overall Aesthetic",
        data.get("overall_aesthetic", ""),
        "",
        "## Retention Mechanics",
    ]
    for item in data.get("retention_mechanics", []):
        lines.append(f"- {item}")

    unverified = data.get("unverified_claims_or_specs", [])
    lines.extend(["", "## Unverified Claims / Specs (Do Not State as Fact)"])
    if unverified:
        for item in unverified:
            lines.append(f"- {item}")
    else:
        lines.append("- None flagged.")

    lines.extend([
        "",
        "## Reusable Script Template",
        f"> {data.get('reusable_script_template', '')}",
        "",
        "## Scene-by-Scene Shooting Sheet",
    ])

    for idx, scene in enumerate(scenes, start=1):
        lines.extend([
            f"### Scene {idx}: {scene.get('timestamp', '')} ({scene.get('duration_seconds', 0)}s, ~{scene.get('cut_count', 0)} cuts)",
            f"- **Visual Action:** {scene.get('visual_action', '')}",
            f"- **Camera & Lighting:** {scene.get('camera_and_lighting', '')}",
            f"- **Audio & Text:** {scene.get('audio_and_text', '')}",
            f"- **Source Notes:** {scene.get('source_notes', '')}",
            f"- **AI Video Prompt:** {scene.get('ai_video_prompt', '')}",
            "",
        ])

    md_text = "\n".join(lines)
    md_path.write_text(md_text, encoding="utf-8")
    return json_path, md_path, md_text

def reverse_engineer(url: str, uploaded_file: str):
    url = (url or "").strip()
    if not url and not uploaded_file:
        msg = "Please paste a video URL or upload an MP4 file."
        return msg, msg, None, None, "", ""

    with tempfile.TemporaryDirectory() as tmpdir:
        if url:
            try:
                video_path = download_video(url, tmpdir)
                source_label = url
            except Exception as e:
                err = f"Failed to download video from URL: {e}"
                return err, err, None, None, "", ""
        else:
            video_path = uploaded_file
            source_label = Path(uploaded_file).name

        video_file = None
        try:
            video_file = client.files.upload(file=video_path)

            while video_file.state.name == "PROCESSING":
                time.sleep(2)
                video_file = client.files.get(name=video_file.name)

            if video_file.state.name == "FAILED":
                err = "Video processing failed inside Gemini API."
                return err, err, None, None, "", ""

            prompt = """
You are a viral content strategist and cinematographer. Reverse-engineer this video.
STRICT GROUNDING RULES:
- Only state product names, chipsets, prices, and benchmark numbers that are clearly legible on screen or explicitly spoken in the audio.
- If a detail is blurry, cut off, or ambiguous, write "unclear in footage" and list it in `unverified_claims_or_specs` instead of guessing.
- Include exact `duration_seconds` and `cut_count` for each scene so pacing can be audited.

Break down the hook, psychological retention triggers, camera work, lighting, and a
fill-in-the-blank script template, plus scene-by-scene AI video prompts.
""".strip()

            response = generate_with_retry(
                contents=[video_file, prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=ViralBlueprint,
                    temperature=0.2,
                ),
            )

            raw_json = response.text or "{}"
            run_dir = _make_run_dir(source_label)
            json_path, md_path, md_text = save_blueprint_artifacts(
                raw_json, source_label=source_label, run_dir=run_dir
            )
            parsed = json.loads(raw_json)
            total_dur = sum(
                float(s.get("duration_seconds", 0) or 0)
                for s in parsed.get("scene_by_scene", [])
            )
            print(
                f"[saved] {json_path}\n[saved] {md_path}\n"
                f"[audit] summed_duration={total_dur:.1f}s"
            )
            return raw_json, md_text, str(json_path), str(md_path), raw_json, str(run_dir)

        finally:
            if video_file is not None and getattr(video_file, "name", None):
                try:
                    client.files.delete(name=video_file.name)
                except Exception as cleanup_err:
                    print(f"[warn] Could not delete {video_file.name}: {cleanup_err}")

def generate_tanglish_script(
    blueprint_json_text: str, niche_override: str, run_dir_str: str
) -> tuple[str, str | None]:
    blueprint_json_text = (blueprint_json_text or "").strip()
    if not blueprint_json_text:
        return "Run **Reverse Engineer** first so there is a blueprint to adapt.", None

    niche_line = (
        f"Adapt the topic/niche to: {niche_override.strip()}"
        if (niche_override or "").strip()
        else (
            "Keep the tech/review framing, but replace any items listed in "
            "`unverified_claims_or_specs` with verified placeholders."
        )
    )

    prompt = f"""
Convert this viral video blueprint JSON into a punchy 9:16 short-form shooting script
in natural spoken Tanglish (Latin script only — do NOT use Tamil Unicode characters like சரி)
with English backup lines.
{niche_line}

STRICT ACCURACY RULES:
- Never present anything in `unverified_claims_or_specs` as verified fact; flag it in `fact_check_warning` and use safe placeholders like [VERIFIED PRODUCT] or [BENCHMARK].
- Only reference placeholders in `fact_check_warning` that actually appear in the script.
- Match the scene timestamps and pacing of the blueprint.

Blueprint JSON:
{blueprint_json_text}
""".strip()

    response = generate_with_retry(
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=TanglishScriptPack,
            temperature=0.4,
        ),
    )

    pack = json.loads(response.text or "{}")
    out = ["# Tanglish Shooting Script", ""]

    titles = pack.get("title_options", [])
    if titles:
        out.append("## Title Options")
        out.extend(f"- {t}" for t in titles)
        out.append("")

    warning = pack.get("fact_check_warning", "")
    if warning:
        out.extend(["## Fact-Check Guardrail", f"> {warning}", ""])

    for i, item in enumerate(pack.get("tanglish_script", []), start=1):
        out.extend([
            f"### Beat {i} ({item.get('timestamp', '')})",
            f"- **Visual:** {item.get('visual_cue', '')}",
            f"- **On-Screen Text:** {item.get('on_screen_text', '')}",
            f"- **Tanglish VO:** {item.get('tanglish_voiceover', '')}",
            f"- **English Backup:** {item.get('english_backup_line', '')}",
            "",
        ])

    cta = pack.get("pinned_comment_cta", "")
    if cta:
        out.extend(["## Pinned Comment / CTA", cta])

    script_md = "\n".join(out)
    run_dir = Path(run_dir_str) if run_dir_str else _make_run_dir("script")
    run_dir.mkdir(parents=True, exist_ok=True)
    script_path = run_dir / "script.md"
    script_path.write_text(script_md, encoding="utf-8")
    print(f"[saved] {script_path}")

    return script_md, str(script_path)

with gr.Blocks(title="One-Click Viral Video Reverse Engineer") as demo:
    gr.Markdown(
        "# One-Click Viral Video Reverse Engineer\n"
        "Paste a link or drop a video to extract its blueprint, download JSON/Markdown, "
        "and generate a downloadable Tanglish shooting script."
    )
    blueprint_state = gr.State("")
    run_dir_state = gr.State("")

    with gr.Row():
        with gr.Column(scale=1):
            url_input = gr.Textbox(label="Viral Video URL (TikTok, IG Reel, YouTube Short)")
            file_input = gr.Video(label="Or Upload Local Video File")
            with gr.Row():
                clear_btn = gr.ClearButton([url_input, file_input], value="Clear")
                run_btn = gr.Button("Reverse Engineer", variant="primary")
        with gr.Column(scale=2):
            with gr.Tabs():
                with gr.Tab("Blueprint & Storyboard"):
                    json_out = gr.Code(
                        label="Reverse-Engineered Blueprint (JSON)", language="json"
                    )
                    with gr.Row():
                        dl_json = gr.DownloadButton(label="Download blueprint.json")
                        dl_md = gr.DownloadButton(label="Download storyboard.md")
                    md_out = gr.Markdown(label="Shooting Sheet (storyboard.md)")
                with gr.Tab("Tanglish Script Generator"):
                    niche_input = gr.Textbox(
                        label="Optional Niche / Topic Override",
                        placeholder="e.g., Budget laptops under ₹75k for students (verified specs only)",
                    )
                    with gr.Row():
                        script_btn = gr.Button("Generate Tanglish Script", variant="secondary")
                        dl_script = gr.DownloadButton(label="Download script.md")
                    script_out = gr.Markdown()

    run_btn.click(
        fn=reverse_engineer,
        inputs=[url_input, file_input],
        outputs=[json_out, md_out, dl_json, dl_md, blueprint_state, run_dir_state],
    )

    script_btn.click(
        fn=generate_tanglish_script,
        inputs=[blueprint_state, niche_input, run_dir_state],
        outputs=[script_out, dl_script],
    )

if __name__ == "__main__":
    demo.launch()