"""하나절 발표 영상 만들기

순서: 대본.json → 줄마다 음성(edge-tts, 선희) → 줄마다 슬라이드 장면 캡처(Chrome) → FFmpeg으로 합치기
실행:  python -m pip install edge-tts  (한 번만)
       python video/영상_만들기.py            (전체)
       python video/영상_만들기.py --skip-tts (음성은 그대로 두고 다시 합치기)

타이밍 규칙
- 장면 길이 = 앞 여백 + 음성 길이 + 뒤 여백
- 같은 장 안에서 다음 단계로 갈 때는 짧게, 장이 바뀔 때는 조금 길게 쉼
- 장면 사이는 0.35초 동안 부드럽게 겹쳐 넘어감 (화살표로 하나씩 나타나는 느낌)
- 전체 목표: 2분 20초(140초) 안쪽
"""
import asyncio, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VIDEO = ROOT / "video"
WORK = VIDEO / "work"
AUDIO, FRAMES = WORK / "audio", WORK / "frames"
OUT = VIDEO / "하나절_발표.mp4"
DECK = ROOT / "pitch" / "index.html"

VOICE = "ko-KR-SunHiNeural"
RATE = os.environ.get("TTS_RATE", "+0%")      # 말 빠르기 (예: +5%)
LEAD = 0.15        # 장면이 바뀐 뒤 말하기 전 여백
GAP_STEP = 0.45    # 같은 장 안에서 다음 단계로 갈 때 쉼
GAP_SLIDE = 0.80   # 다음 장으로 넘어갈 때 쉼
END_HOLD = 2.0     # 마지막 장면을 남겨 두는 시간
XFADE = 0.35       # 장면 사이 겹쳐 넘어가는 시간
TARGET = 140.0
W, H, FPS = 1920, 1080, 30


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        sys.exit("실패: " + " ".join(map(str, cmd[:3])) + "\n" + r.stderr[-1500:])
    return r.stdout


def duration(p):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)]).strip())


async def make_audio(lines):
    import edge_tts
    AUDIO.mkdir(parents=True, exist_ok=True)
    meta = AUDIO / "만든_문장.json"   # 문장이 바뀐 줄만 다시 만들기
    done = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {}
    for k, ln in enumerate(lines, 1):
        out, key = AUDIO / f"{k:02d}.mp3", f"{VOICE}|{RATE}|{ln['text']}"
        if out.exists() and done.get(out.name) == key:
            continue
        for tryno in range(6):          # 서버가 바쁘면(503) 잠깐 쉬고 다시
            try:
                await edge_tts.Communicate(ln["text"], VOICE, rate=RATE).save(str(out))
                break
            except Exception as e:
                if tryno == 5:
                    raise
                print(f"  음성 {k:02d} 다시 시도 ({type(e).__name__})")
                await asyncio.sleep(2 + tryno * 2)
        done[out.name] = key
        meta.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  음성 {k:02d}/{len(lines)}  {ln['text']}")
        await asyncio.sleep(0.4)


def find_chrome():
    for p in [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]:
        if Path(p).exists():
            return p
    sys.exit("Chrome이나 Edge를 찾지 못했어요.")


def capture(lines):
    FRAMES.mkdir(parents=True, exist_ok=True)
    chrome, prof = find_chrome(), tempfile.mkdtemp(prefix="hanajeol_cap_")
    try:
        for k, ln in enumerate(lines, 1):
            out = FRAMES / f"{k:02d}.png"
            url = DECK.as_uri() + "?still=1#" + ln["frame"]
            run([chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--mute-audio",
                 f"--user-data-dir={prof}", f"--window-size={W},{H}", "--force-device-scale-factor=1",
                 "--virtual-time-budget=3000", f"--screenshot={out}", url])
            print(f"  장면 {k:02d}/{len(lines)}  #{ln['frame']}")
    finally:
        shutil.rmtree(prof, ignore_errors=True)


def plan(lines):
    """장면마다 보여 줄 시간 계산"""
    segs = []
    for k, ln in enumerate(lines):
        a = duration(AUDIO / f"{k+1:02d}.mp3")
        if k == len(lines) - 1:
            tail = END_HOLD
        elif lines[k + 1]["frame"].split(".")[0] != ln["frame"].split(".")[0]:
            tail = GAP_SLIDE
        else:
            tail = GAP_STEP
        segs.append({"audio": a, "dur": round(LEAD + a + tail, 3)})
    return segs


def build(lines, segs):
    n = len(segs)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for k, s in enumerate(segs):   # 그림: 다음 장면과 겹칠 시간만큼 조금 더 길게
        cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{s['dur'] + (XFADE if k < n-1 else 0):.3f}",
                "-i", str(FRAMES / f"{k+1:02d}.png")]
    for k in range(n):
        cmd += ["-i", str(AUDIO / f"{k+1:02d}.mp3")]
    f = []
    for k in range(n):
        f.append(f"[{k}:v]scale={W}:{H},setsar=1,format=yuv420p,fps={FPS}[v{k}]")
    prev, t = "v0", 0.0
    for k in range(1, n):          # 장면 시작 시각 = 앞 장면들 길이의 합
        t += segs[k-1]["dur"]
        f.append(f"[{prev}][v{k}]xfade=transition=fade:duration={XFADE}:offset={t:.3f}[x{k}]")
        prev = f"x{k}"
    for k, s in enumerate(segs):   # 소리: 앞 여백 + 음성 + 뒤 여백을 장면 길이에 딱 맞춤
        ms = int(LEAD * 1000)
        f.append(f"[{n+k}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={ms}|{ms},"
                 f"apad,atrim=0:{s['dur']:.3f},asetpts=N/SR/TB[a{k}]")
    f.append("".join(f"[a{k}]" for k in range(n)) + f"concat=n={n}:v=0:a=1[aout]")
    script = WORK / "filter.txt"
    script.write_text(";\n".join(f), encoding="utf-8")
    cmd += ["-/filter_complex", str(script), "-map", f"[{prev}]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(OUT)]
    run(cmd)


def export_web(lines, segs):
    """발표 페이지(pitch)의 '음성과 함께 재생'용: 음성 파일 복사 + 타이밍 데이터"""
    web = ROOT / "pitch" / "audio"
    web.mkdir(parents=True, exist_ok=True)
    rows = []
    for k, (ln, s) in enumerate(zip(lines, segs), 1):
        shutil.copyfile(AUDIO / f"{k:02d}.mp3", web / f"{k:02d}.mp3")
        rows.append({"frame": ln["frame"], "text": ln["text"], "audio": f"audio/{k:02d}.mp3",
                     "lead": LEAD, "speech": round(s["audio"], 3), "dur": s["dur"]})
    js = ("// 영상_만들기.py가 만든 파일입니다. 직접 고치지 말고 video/대본.json을 고친 뒤 다시 실행하세요.\n"
          "window.NARRATION = " + json.dumps({"total": round(sum(s['dur'] for s in segs), 2), "rows": rows},
                                             ensure_ascii=False, indent=1) + ";\n")
    (ROOT / "pitch" / "narration.js").write_text(js, encoding="utf-8")
    print(f"  웹 재생용: pitch/audio/ {len(rows)}개, pitch/narration.js")


def main():
    lines = json.loads((VIDEO / "대본.json").read_text(encoding="utf-8"))
    WORK.mkdir(parents=True, exist_ok=True)
    if "--skip-tts" not in sys.argv:
        print("1) 음성 만들기"); asyncio.run(make_audio(lines))
    if "--skip-capture" not in sys.argv:
        print("2) 장면 캡처"); capture(lines)
    segs = plan(lines)
    total = sum(s["dur"] for s in segs)
    print("3) 타이밍")
    t = 0.0
    rows = []
    for k, (ln, s) in enumerate(zip(lines, segs), 1):
        rows.append({"no": k, "frame": ln["frame"], "start": round(t, 2), "audio": round(s["audio"], 2),
                     "dur": s["dur"], "text": ln["text"]})
        print(f"  {k:02d} #{ln['frame']:<4} {t:6.2f}초부터 {s['dur']:5.2f}초 (말 {s['audio']:.2f}초)")
        t += s["dur"]
    (WORK / "타이밍.json").write_text(json.dumps({"total": round(total, 2), "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  합계 {total:.2f}초 ({int(total//60)}분 {total%60:.1f}초) / 목표 {TARGET:.0f}초 안쪽")
    if total > TARGET:
        sys.exit("목표 시간을 넘었어요. TTS_RATE를 올리거나 대본을 줄여 주세요.")
    export_web(lines, segs)
    if "--web-only" in sys.argv:
        return
    print("4) 영상 합치기"); build(lines, segs)
    print(f"완료: {OUT}  길이 {duration(OUT):.2f}초")


if __name__ == "__main__":
    main()
