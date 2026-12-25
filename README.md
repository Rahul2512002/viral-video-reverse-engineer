# Viral Video Reverse Engineer

A Gradio web app that takes a TikTok, Instagram Reel, YouTube Short URL, or local MP4 file, reverse-engineers its hook, pacing, and scene-by-scene structure using Gemini, and generates a grounded **Tanglish shooting script** with English backup lines.

## Features
- **Blueprint & Storyboard Export:** Saves structured `blueprint.json` and `storyboard.md` locally with timestamps, duration audits, cut counts, and AI video prompts (Veo/Sora/Kling).
- **Strict Grounding:** Flags unverified specs, prices, or benchmark numbers in `unverified_claims_or_specs` instead of stating them as fact.
- **Tanglish Script Generator:** Adapts any extracted blueprint into natural spoken Tanglish (Latin script) with fact-check guardrails and downloadable `script.md`.
- **Resilient Retries:** Automatic retry with exponential backoff and model fallback (`GEMINI_MODEL` → `GEMINI_FALLBACK_MODEL`) for transient `503`/`429` errors.

## Setup
```bash
pip install -r requirements.txt