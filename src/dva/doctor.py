"""`dva doctor`: report what is installed/configured and what will be used."""
from __future__ import annotations

import shutil
import subprocess


def doctor(pipe) -> int:
    cfg, db = pipe.cfg, pipe.db
    rows: list[tuple[str, bool, str]] = []

    def add(name, ok, detail=""):
        rows.append((name, bool(ok), detail))

    mode = cfg.get("workflow.mode", "prompt")
    inbox = cfg.path("prompt_mode.inbox_dir", "inbox").expanduser()
    add("mode", True, f"{mode} — " + ("you generate the video from daily prompts" if mode == "prompt"
                                       else "Blender renders the video here"))
    if mode == "prompt":
        add("inbox", True, str(inbox))
    ff = shutil.which("ffmpeg")
    ver = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.split("\n")[0] if ff else ""
    add("ffmpeg", ff, ver)
    from .render.runner import BlenderRenderer
    br = BlenderRenderer(cfg)
    add("blender", br.available() or mode == "prompt",
        " ".join(br.cmd or []) or ("not needed in prompt mode" if mode == "prompt"
                                   else "not found — fallback renderer will be used"))
    from .tts.engines import ENGINES
    needs_tts = mode == "full" or cfg.get("prompt_mode.generate_voiceover", False)
    for name in cfg.get("tts.engine_order", []) if needs_tts else []:
        eng = ENGINES[name](cfg.section(f"tts.{name}"), cfg.root)
        extra = str(eng.model_path()) if name == "piper" else ""
        add(f"tts:{name}", eng.available(), extra)
    if not needs_tts:
        add("tts", True, "not needed: you record the voiceover")
    llm = pipe.llm
    for p in llm.providers:
        used = db.quota_used(f"llm:{p.name}", pipe.today())
        add(f"llm:{p.name}", p.available(), f"{used}/{p.cfg.get('daily_request_limit')} requests today")
    add("telegram", pipe.telegram is not None, "approval via Telegram" if pipe.telegram else "set TELEGRAM_* in .env")
    from .publish.instagram import Instagram
    from .publish.youtube import YouTube
    add("youtube", YouTube(cfg).configured(), "secrets/youtube_token.json" if YouTube(cfg).configured()
        else "add client secret + run `dva auth-youtube`")
    add("instagram", Instagram(cfg, db).configured(), "" if Instagram(cfg, db).configured() else "set INSTAGRAM_* in .env")
    fonts = list(cfg.path("subtitles.fonts_dir", "assets/fonts").glob("*.ttf"))
    add("fonts", bool(fonts), ", ".join(f.name for f in fonts) or "run scripts/setup_mac.sh to fetch OFL fonts")
    for name, ok, detail in live_checks(pipe):
        add(name, ok, detail)
    width = max(len(r[0]) for r in rows)
    for name, ok, detail in rows:
        print(f"{'✅' if ok else '❌'} {name.ljust(width)}  {detail}")
    essential = {"ffmpeg"}
    return 0 if all(ok for n, ok, _ in rows if n in essential) else 1


def live_checks(pipe) -> list[tuple[str, bool, str]]:
    """Really log in to YouTube and Instagram (read-only calls) so a bad token is caught before publishing."""
    from .core.http import HttpClient
    from .publish.instagram import Instagram
    from .publish.youtube import API, YouTube
    cfg, db = pipe.cfg, pipe.db
    out: list[tuple[str, bool, str]] = []
    http = HttpClient(timeout=30)
    yt = YouTube(cfg)
    if yt.configured():
        try:
            r = http.session.get(f"{API}/channels", params={"part": "snippet", "mine": "true"},
                                 headers={"Authorization": f"Bearer {yt.access_token()}"}, timeout=30)
            items = (r.json().get("items") or []) if r.status_code == 200 else []
            if items:
                out.append(("youtube login", True, f"channel: {items[0]['snippet']['title']}"))
            elif r.status_code == 200 or "youtubeSignupRequired" in r.text:
                out.append(("youtube login", False, "this Google account has NO YouTube channel: redo the login and "
                                                    "pick your channel (./scripts/setup_cloud.sh --reauth)"))
            else:
                out.append(("youtube login", False, f"HTTP {r.status_code}: {r.text[:160]}"))
        except Exception as exc:  # noqa: BLE001
            out.append(("youtube login", False, f"{exc}"[:200]))
    ig = Instagram(cfg, db)
    if ig.configured():
        try:
            r = http.session.get(f"{ig.base}/me", params={"fields": "user_id,username", "access_token": ig.token()},
                                 timeout=30)
            d = r.json()
            if r.status_code == 200 and d.get("username"):
                same = str(d.get("user_id")) == str(ig.user_id())
                out.append(("instagram login", same, f"@{d['username']}" + ("" if same else
                            f"; but INSTAGRAM_USER_ID should be {d.get('user_id')}")))
            else:
                tok = ig.token()
                kind = ("looks like a Facebook token (starts with EAA): generate the Instagram one (IGAA…)"
                        if tok.startswith("EAA") else f"token starts with '{tok[:4]}…', length {len(tok)}")
                out.append(("instagram login", False, f"{d.get('error', {}).get('message', r.text[:120])}; {kind}"))
        except Exception as exc:  # noqa: BLE001
            out.append(("instagram login", False, f"{exc}"[:200]))
    return out
