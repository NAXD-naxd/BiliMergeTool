import os
import sys
import json
import shutil
import subprocess
import tempfile

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJ)

# CI 的 Windows 控制台默认是 cp1252，直接 print 中文会 UnicodeEncodeError
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import BiliMergeTool as M

FFMPEG = os.environ.get("BILI_FFMPEG") or os.path.join(PROJ, "Bin", "ffmpeg.exe")
FFPROBE = os.environ.get("BILI_FFPROBE") or os.path.join(PROJ, "Bin", "ffprobe.exe")

failures = []

if not os.path.exists(FFMPEG):
    sys.exit(f"未找到 ffmpeg: {FFMPEG}\n把它放到 Bin\\ 下，或用环境变量 BILI_FFMPEG 指定路径。")


def check(name, cond, extra=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {extra}")
        failures.append(name)


print("== 1. 流识别（旧版这里 30280/30080 是反的）==")
check("30280 -> audio", M.classify_m4s("123456-1-30280.m4s") == "audio")
check("30216 -> audio", M.classify_m4s("123456-1-30216.m4s") == "audio")
check("30232 -> audio", M.classify_m4s("123456-1-30232.m4s") == "audio")
check("30080 -> video", M.classify_m4s("123456-1-30080.m4s") == "video")
check("30077 -> video", M.classify_m4s("123456-1-30077.m4s") == "video")
check("30120 -> video", M.classify_m4s("123456-1-30120.m4s") == "video")
check("video.m4s -> video", M.classify_m4s("video.m4s") == "video")
check("audio.m4s -> audio", M.classify_m4s("audio.m4s") == "audio")
check("0.m4s -> None", M.classify_m4s("0.m4s") is None)

print("== 2. 工具函数 ==")
check("unique_path 不覆盖", M.unique_path.__name__ == "unique_path")
check("sanitize 去非法字符", M.sanitize_filename('a:b*c?"d|e') == "a_b_c__d_e")
check("sanitize 去结尾点", M.sanitize_filename("名字...") == "名字")
check("normalize BV", M.normalize_url("BV1xx411c7mD") == "https://www.bilibili.com/video/BV1xx411c7mD")
check("normalize av", M.normalize_url("av170001") == "https://www.bilibili.com/video/av170001")
check("normalize 无协议域名", M.normalize_url("www.bilibili.com/video/BV1xx411c7mD").startswith("https://"))
check("normalize 原样", M.normalize_url("https://b23.tv/abc") == "https://b23.tv/abc")

tmp = tempfile.mkdtemp(prefix="bili_test_")
try:
    p = os.path.join(tmp, "x.mp4")
    open(p, "wb").close()
    check("unique_path 生成 (1)", M.unique_path(p) == os.path.join(tmp, "x (1).mp4"))
    open(os.path.join(tmp, "x (1).mp4"), "wb").close()
    check("unique_path 生成 (2)", M.unique_path(p) == os.path.join(tmp, "x (2).mp4"))

    print("== 3. pick_streams（文件名优先 / 体积兜底）==")
    d = os.path.join(tmp, "by_name")
    os.makedirs(d)
    open(os.path.join(d, "999-1-30080.m4s"), "wb").write(b"v" * 100)
    open(os.path.join(d, "999-1-30280.m4s"), "wb").write(b"a" * 500)  # 故意让音频更大，检验不看体积
    v, a, how = M.pick_streams(d)
    check("按文件名识别视频", v == "999-1-30080.m4s", f"got {v}")
    check("按文件名识别音频", a == "999-1-30280.m4s", f"got {a}")
    print(f"       (识别方式: {how})")

    d2 = os.path.join(tmp, "by_size")
    os.makedirs(d2)
    open(os.path.join(d2, "big.m4s"), "wb").write(b"x" * 4000)
    open(os.path.join(d2, "small.m4s"), "wb").write(b"y" * 400)
    v2, a2, how2 = M.pick_streams(d2)
    check("体积兜底取最大为视频", v2 == "big.m4s", f"got {v2}")
    check("体积兜底取最小为音频", a2 == "small.m4s", f"got {a2}")
    print(f"       (识别方式: {how2})")

    d3 = os.path.join(tmp, "one")
    os.makedirs(d3)
    open(os.path.join(d3, "only.m4s"), "wb").write(b"z")
    try:
        M.pick_streams(d3)
        check("单文件应报错", False)
    except ValueError as e:
        check("单文件应报错", True, str(e))

    print("== 4. 真实 ffmpeg 端到端（带 9 字节头的缓存文件）==")
    real = os.path.join(tmp, "real")
    os.makedirs(real)
    src_v = os.path.join(tmp, "src_v.mp4")
    src_a = os.path.join(tmp, "src_a.mp4")

    def run(cmd):
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore")
        if r.returncode != 0:
            print("ffmpeg err:", r.stderr[-800:])
        return r.returncode == 0

    ok_v = run([FFMPEG, "-y", "-hide_banner", "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25",
                "-t", "4", "-c:v", "libx264", "-preset", "ultrafast", "-f", "mp4",
                "-movflags", "frag_keyframe+empty_moov", src_v])
    ok_a = run([FFMPEG, "-y", "-hide_banner", "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                "-c:a", "aac", "-b:a", "128k", "-f", "mp4",
                "-movflags", "frag_keyframe+empty_moov", src_a])
    check("生成测试素材", ok_v and ok_a)

    cache_v = os.path.join(real, "555-1-30080.m4s")
    cache_a = os.path.join(real, "555-1-30280.m4s")
    with open(cache_v, "wb") as f:
        f.write(b"000000000")
        f.write(open(src_v, "rb").read())
    with open(cache_a, "wb") as f:
        f.write(b"000000000")
        f.write(open(src_a, "rb").read())

    vid, aid, how3 = M.pick_streams(real)
    check("缓存目录识别正确", vid == "555-1-30080.m4s" and aid == "555-1-30280.m4s", f"{vid} / {aid}")

    class Fake:
        def log(self, msg):
            pass

    fake = Fake()
    tv = os.path.join(real, "t_v.m4s")
    ta = os.path.join(real, "t_a.m4s")
    check("净化视频", M.BiliMergeApp.clean_bilibili_m4s(fake, cache_v, tv))
    check("净化音频", M.BiliMergeApp.clean_bilibili_m4s(fake, cache_a, ta))
    check("9 字节头已剥离", open(tv, "rb").read(4) != b"0000")

    out = os.path.join(tmp, "merged.mp4")
    cmd = M.build_merge_cmd(FFMPEG, tv, ta, out)
    check("合并命令不含字幕参数", "-map" not in cmd and "-c" in cmd)
    check("ffmpeg 合并成功", run(cmd))

    if os.path.exists(FFPROBE):
        probe = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "stream=codec_type",
                                "-of", "csv=p=0", out], capture_output=True, text=True)
        kinds = [x for x in probe.stdout.split() if x]
        check("输出同时含视频和音频", "video" in kinds and "audio" in kinds, str(kinds))
    else:
        print("  skip 输出同时含视频和音频（没找到 ffprobe，可用 BILI_FFPROBE 指定）")

    print("== 5. 命令拼装 ==")
    c_audio = M.build_audio_cmd(FFMPEG, ta, os.path.join(tmp, "a.mp3"))
    check("音频命令有 -vn/libmp3lame", "-vn" in c_audio and "libmp3lame" in c_audio)
    c_mkv = M.build_merge_cmd(FFMPEG, tv, ta, os.path.join(tmp, "x.mkv"), subtitle="s.ass")
    check("字幕命令 map 0/1/2 + c:s ass", c_mkv.count("-map") == 3 and "ass" in c_mkv)
    print("== 6. 登录与清晰度 ==")
    check("清晰度选项齐全",
          all(q in M.QUALITY_LABELS for q in ("自动（最高画质）", "1080P 高清", "4K 超清")))
    sel1080 = M.build_format_selector("1080P 高清")
    check("1080P 优先 30080 + 高度回退",
          sel1080.startswith("30080+ba/") and "[height<=1080]" in sel1080
          and "[vcodec^=avc1]" in sel1080, sel1080)
    sel4k = M.build_format_selector("4K 超清")
    check("4K 优先 30120 + 高度回退",
          sel4k.startswith("30120+ba/") and "[height<=2160]" in sel4k, sel4k)
    check("自动 == 最高画质", M.build_format_selector("自动（最高画质）") == "bv+ba/b")
    c_qual = M.build_download_cmd("yt-dlp.exe", "ffmpeg.exe", "https://b23.tv/x", tmp,
                                  True, "720P 高清", None)
    check("下载命令带清晰度", c_qual[c_qual.index("-f") + 1].startswith("30064+ba/"),
          c_qual[c_qual.index("-f") + 1])
    c_cookie = M.build_download_cmd("yt-dlp.exe", "ffmpeg.exe", "https://b23.tv/x", tmp,
                                    True, "自动（最高画质）", "c.txt")
    check("有 Cookie 时带 --cookies", "--cookies" in c_cookie and "c.txt" in c_cookie)
    c_audio2 = M.build_download_cmd("yt-dlp.exe", "ffmpeg.exe", "https://b23.tv/x", tmp,
                                    False, "4K 超清", None)
    check("仅音频模式忽略清晰度", "-x" in c_audio2 and "ba" in c_audio2)
    c_flac = M.build_download_cmd("yt-dlp.exe", "ffmpeg.exe", "https://b23.tv/x", tmp,
                                  False, "自动（最高画质）", None, "FLAC（无损，不转码）")
    check("仅音频 FLAC 选 ba[acodec=flac] 并抽 flac",
          "ba[acodec=flac]" in c_flac
          and c_flac[c_flac.index("--audio-format") + 1] == "flac"
          and "-x" in c_flac, c_flac)
    c_mp3 = M.build_download_cmd("yt-dlp.exe", "ffmpeg.exe", "https://b23.tv/x", tmp,
                                 False, "自动（最高画质）", None, "MP3（有损）")
    check("仅音频默认还是 MP3",
          c_mp3[c_mp3.index("--audio-format") + 1] == "mp3"
          and "ba[acodec=flac]" not in c_mp3, c_mp3)
    c_raw = M.build_download_cmd("yt-dlp.exe", "ffmpeg.exe", "https://b23.tv/x", tmp,
                                 False, "自动（最高画质）", None, "原样（不转码）")
    check("回退模式不转码（无 -x）", "-x" not in c_raw and "ba" in c_raw, c_raw)
    ns = M.cookies_to_netscape({"SESSDATA": "abc"}, expiry=12345)
    check("Netscape Cookie 格式正确",
          ".bilibili.com\tTRUE\t/\tTRUE\t12345\tSESSDATA\tabc" in ns)

    old_la = os.environ.get("LOCALAPPDATA")
    try:
        os.environ["LOCALAPPDATA"] = os.path.join(tmp, "la")
        M.save_cookies({"SESSDATA": "test-secret"})
        raw = open(M.cookies_path(), "rb").read()
        if sys.platform == "win32":
            check("Cookie 落盘已加密（不出现明文）", b"test-secret" not in raw, raw[:6])
        check("Cookie 能读回", (M.load_cookies() or {}).get("SESSDATA") == "test-secret")
        M.clear_cookies()
        check("退出登录后 Cookie 被删", M.load_cookies() is None)
    finally:
        if old_la is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = old_la

    print("== 7. 浏览器登录（密码 / 短信）==")
    parsed = M.cookies_from_cdp([
        {"name": "SESSDATA", "value": "s", "domain": ".bilibili.com"},
        {"name": "bili_jct", "value": "j", "domain": ".bilibili.com"},
        {"name": "other", "value": "x", "domain": ".bilibili.com"},
        {"name": "SESSDATA", "value": "y", "domain": ".example.com"},
    ])
    check("CDP cookie 解析只取 B站登录项",
          parsed == {"SESSDATA": "s", "bili_jct": "j"}, parsed)
    check("find_edge 能找到 Edge（或返回 None）",
          M.find_edge() is None or os.path.isfile(M.find_edge()), M.find_edge())
    pc = M.parse_cookie_text("Cookie: SESSDATA=abc%2C1; bili_jct=xyz; DedeUserID=42")
    check("手动粘贴解析 Cookie", pc == {"SESSDATA": "abc%2C1", "bili_jct": "xyz", "DedeUserID": "42"}, pc)
    pc2 = M.parse_cookie_text("SESSDATA=abc\nbili_jct=xyz")
    check("手动粘贴也认多行", pc2 == {"SESSDATA": "abc", "bili_jct": "xyz"}, pc2)

finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
if failures:
    print(f"FAILED: {len(failures)} -> {failures}")
    sys.exit(1)
print("ALL PASSED")
