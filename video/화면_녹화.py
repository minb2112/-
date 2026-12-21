"""하나절 발표: '음성과 함께 재생' 화면을 그대로 녹화해 mp4로 만들기

방법
1) 화면 없는 Chrome으로 pitch/index.html?render 를 1920x1080으로 엶
2) 0초부터 1/30초마다 __render.seek(t)로 그 순간의 화면(움직임·자막·시간 막대)을 만들고 찍음
3) 찍은 장면을 FFmpeg으로 이어 붙이고, 같은 타이밍의 선희 음성(pitch/audio)을 합침

실행:  python video/화면_녹화.py            (전체)
       python video/화면_녹화.py --test 20  (앞 20초만 시험)
필요:  Chrome(또는 Edge), FFmpeg, python -m pip install aiohttp (edge-tts 설치 때 함께 깔림)
"""
import asyncio, base64, json, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

import aiohttp

ROOT = Path(__file__).resolve().parent.parent
DECK = ROOT / "pitch" / "index.html"
NARR = ROOT / "pitch" / "narration.js"
WORK = ROOT / "video" / "work"
OUT = ROOT / "video" / "하나절_발표_자막.mp4"
W, H, FPS, PORT = 1920, 1080, 30, 9333


def load_narration():
    txt = NARR.read_text(encoding="utf-8")
    return json.loads(re.search(r"window\.NARRATION\s*=\s*(\{.*\});", txt, re.S).group(1))


def find_chrome():
    for p in [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]:
        if Path(p).exists():
            return p
    sys.exit("Chrome이나 Edge를 찾지 못했어요.")


def make_audio(narr, total, out):
    """줄마다: 앞 여백 + 음성, 장면 길이에 딱 맞게 잘라 이어 붙인 전체 음성"""
    cmd, f = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"], []
    rows = narr["rows"]
    for r in rows:
        cmd += ["-i", str(ROOT / "pitch" / r["audio"])]
    for k, r in enumerate(rows):
        ms = int(r["lead"] * 1000)
        f.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={ms}|{ms},apad,"
                 f"atrim=0:{r['dur']:.3f},asetpts=N/SR/TB[a{k}]")
    f.append("".join(f"[a{k}]" for k in range(len(rows))) + f"concat=n={len(rows)}:v=0:a=1,atrim=0:{total:.3f}[out]")
    script = WORK / "audio_filter.txt"
    script.write_text(";\n".join(f), encoding="utf-8")
    subprocess.run(cmd + ["-/filter_complex", str(script), "-map", "[out]", "-c:a", "pcm_s16le", str(out)], check=True)


class CDP:
    def __init__(self, ws):
        self.ws, self.n = ws, 0

    async def call(self, method, **params):
        self.n += 1
        my = self.n
        await self.ws.send_json({"id": my, "method": method, "params": params})
        while True:
            msg = await self.ws.receive_json()
            if msg.get("id") == my:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    async def js(self, expr):
        r = await self.call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("text", "JS 오류") + " / " + str(r["exceptionDetails"].get("exception", {}).get("description", "")))
        return r.get("result", {}).get("value")


async def record(total, frames_out):
    prof = tempfile.mkdtemp(prefix="hanajeol_rec_")
    chrome = subprocess.Popen([find_chrome(), "--headless=new", f"--remote-debugging-port={PORT}", f"--user-data-dir={prof}",
                               "--hide-scrollbars", "--mute-audio", "--disable-gpu", f"--window-size={W},{H}",
                               "--force-device-scale-factor=1", "--no-first-run", "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    enc = subprocess.Popen(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS),
                            "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                            "-r", str(FPS), str(frames_out)], stdin=subprocess.PIPE)
    try:
        async with aiohttp.ClientSession() as s:
            pages = None
            for _ in range(100):
                try:
                    async with s.get(f"http://127.0.0.1:{PORT}/json/list") as r:
                        pages = [p for p in await r.json() if p.get("type") == "page"]
                    if pages:
                        break
                except Exception:
                    pass
                await asyncio.sleep(0.2)
            if not pages:
                sys.exit("Chrome에 연결하지 못했어요.")
            async with s.ws_connect(pages[0]["webSocketDebuggerUrl"], max_msg_size=0) as ws:
                c = CDP(ws)
                await c.call("Emulation.setDeviceMetricsOverride", width=W, height=H, deviceScaleFactor=1, mobile=False)
                await c.call("Page.enable")
                await c.call("Page.navigate", url=DECK.as_uri() + "?render=1#1")
                for _ in range(200):   # 그림과 글꼴이 다 불러와질 때까지
                    ok = await c.js("document.readyState==='complete'&&!!window.__render&&[...document.images].every(i=>i.complete)")
                    if ok:
                        break
                    await asyncio.sleep(0.1)
                await c.js("document.fonts.ready.then(()=>__render.setup())")
                n = int(round(total * FPS))
                t_start = time.time()
                for f in range(n):
                    t = f / FPS
                    await c.js(f"__render.seek({t:.4f})")
                    shot = await c.call("Page.captureScreenshot", format="jpeg", quality=93, fromSurface=True)
                    enc.stdin.write(base64.b64decode(shot["data"]))
                    if f % (FPS * 10) == 0:
                        el = time.time() - t_start
                        print(f"  {t:6.1f}초 / {total:.1f}초  (경과 {el:5.0f}초)", flush=True)
    finally:
        enc.stdin.close()
        enc.wait()
        chrome.terminate()
        try:
            chrome.wait(10)
        except Exception:
            chrome.kill()
        shutil.rmtree(prof, ignore_errors=True)


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    narr = load_narration()
    total = float(narr["total"])
    out = OUT
    if "--test" in sys.argv:
        total = float(sys.argv[sys.argv.index("--test") + 1])
        out = WORK / "시험_녹화.mp4"
    print(f"1) 음성 이어 붙이기 ({total:.2f}초)")
    wav = WORK / "narration_full.wav"
    make_audio(narr, total, wav)
    print(f"2) 화면 녹화 {W}x{H}, {FPS}fps")
    silent = WORK / "frames_only.mp4"
    asyncio.run(record(total, silent))
    print("3) 화면과 음성 합치기")
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(silent), "-i", str(wav),
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                    "-movflags", "+faststart", "-t", f"{total:.3f}", str(out)], check=True)
    print(f"완료: {out}")


if __name__ == "__main__":
    main()
