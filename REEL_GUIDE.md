# REEL_GUIDE.md: how this repo works and how Claude should make reels here

This file is the standing instruction for Claude (and anyone else) working in this repo.
When the owner says "make a reel" or gives just an idea or topic, Claude does everything below WITHOUT asking for the repo name, the workflow, or the format.

## What this repo is
`himani2acc-create/Stickman-simple-reels` (branch `main`, public). It turns a finished JSON "package" into a Hindi stick-figure Reel / YouTube Short and schedules it on Buffer. One GitHub Actions job does it all.

Pipeline (workflow `.github/workflows/shorts.yml`, name "Simple Stickman Reel"):
1. `pipeline/run_shorts.py` reads the package (`pipeline/package.py` validates it).
2. `run_hindi.py` starts the renderer (`render_hindi.py`):
   - voice: Gemini TTS (prebuilt voice Iapetus, delivery style from the package `voice_style`), keys `GEMINI_API_KEY`, `GEMINI_API_KEY_2`
   - word timing: forced alignment (WhisperX Hindi), Whisper fallback
   - images: Flux Schnell on Cloudflare (`CF_ACCOUNT_ID` / `CF_API_TOKEN` and the `_2` pair), one image per scene
   - look: always plain black background, small captions, NO music (`pipeline/look_patch.py`)
3. `pipeline/hosting.py` puts the mp4 on a GitHub Release of this repo (tag `reel-N`). Only that link goes to Buffer first. Free temporary hosts (litterbox, tmpfiles, 0x0.st, catbox, uguu) are used only if Buffer rejects the GitHub link. A browser downloading that link instead of playing it is normal.
4. `pipeline/buffer.py` posts through the Buffer API with the secret `BUFFER_TOKEN` only. NO channel ids are needed: it posts to ALL connected YouTube and Instagram channels (Facebook best effort). Optional overrides: variables `BUFFER_YOUTUBE_CHANNEL_ID`, `BUFFER_INSTAGRAM_CHANNEL_ID`, `BUFFER_FACEBOOK_CHANNEL_ID` (comma separated).
5. Posts are scheduled about 60 seconds after the render finishes. The run summary lists what was scheduled and any warnings.

## How to start a reel (default for "make a reel")
1. Pick or take the topic. Default language: Hindi. Default style: emotional life-lesson / relationship / family / mindset reels, like the earlier ones (silence in relationships, give your family time, stop comparing yourself).
2. Write the package JSON (format below).
3. Push it to `jobs/package.json` on `main` (GitHub MCP `create_or_update_file`; get the current file sha first with `get_file_contents`). Pushing a changed `jobs/package.json` starts the workflow automatically (the workflow only watches that path).
4. To RE-RUN the same package: push the same content with a small whitespace change (for example an extra trailing newline) so the file differs.
5. Tell the owner what topic was made and that the run started. Claude cannot see Actions logs, so the owner checks the Actions tab and sends the error line if something fails.
Manual alternative: Actions > Simple Stickman Reel > Run workflow, paste the package JSON.

## Package format (`jobs/package.json`)
```
{
  "title": "Hindi title, max 90 chars",
  "description": "Hindi description with a call to action, e.g. send this to someone",
  "hashtags": ["Hindi tags without #", "..., last one Reels"],     (#Shorts and #Hindi are added automatically)
  "hook": "opening line shown above the picture",
  "art_style": "stickman_sepia",
  "voice_style": "delivery style in Hindi, e.g. slow, emotional, warm like a close friend",
  "mood": "emotional",
  "scenes": [ {"narration": "Hindi in Devanagari", "image_prompt": "English prompt"}, ... ]
}
```
Rules (the parser fails the run otherwise):
- `narration` must be Devanagari only. NO Latin letters at all (write English words in Devanagari). End lines with punctuation (, or । ) because the voice takes its pauses from it.
- `image_prompt` is English, at least 40 characters. House style used so far: "A simple hand-drawn stickman ..., soft sepia pencil sketch style, plain solid black background, centered composition, vertical 9:16 frame".
- Usual size: 5 scenes, a short punchy script. Total voice must stay under about 178 seconds (the video must be 5 to 180 seconds and portrait).
- `art_style` options: `indian_storybook`, `sketchbook_doodle`, `whimsical_indian`, `editorial_pencil`, `stickman_sepia`, `village_storybook`. Default `stickman_sepia`.
- Script shape that worked: hook, problem, deeper truth, what to do now, emotional closing line.

## Reels made so far (do not repeat the topic)
- रिश्ते में चुप्पी सबसे बड़ा ज़हर है (silence in a relationship)
- अपनों को वक़्त दो, वरना वक़्त निकल जाएगा (give family time)
- तुलना करना सुकून का सबसे बड़ा दुश्मन है (comparison kills peace)

## Secrets the workflow needs
`GEMINI_API_KEY`, `GEMINI_API_KEY_2`, `CF_ACCOUNT_ID`, `CF_API_TOKEN`, `CF_ACCOUNT_ID_2`, `CF_API_TOKEN_2`, `BUFFER_TOKEN`. `GH_TOKEN` is passed from `github.token` by the workflow.

## Files
- `jobs/package.json` the current reel package (the trigger)
- `pipeline/package.py` package parser and rules
- `pipeline/run_shorts.py` orchestration, checks the video, publishes to Buffer
- `pipeline/buffer.py` Buffer GraphQL posting, channel lookup from the token
- `pipeline/hosting.py` GitHub Release hosting plus temporary-host fallback
- `pipeline/styles.py`, `look_patch.py`, `voice_patch.py`, `align_forced.py` look, voice and timing
- `run_hindi.py`, `render_hindi.py`, `render_hindi_overlay.py`, `hindi_fonts.py` the renderer

## Known notes
- Buffer needs a raw public file URL; it cannot take a file upload.
- Only one run at a time (workflow concurrency group); a new push waits for the running one.
- Releases: only the 20 newest are kept.
