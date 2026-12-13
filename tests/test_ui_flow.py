"""集成测试：真的把 GUI 建起来（隐藏窗口），走 run_merge 的完整流程"""
import os
import sys
import time
import shutil
import tempfile
import threading
import subprocess

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(PROJ)          # resource_path 在未打包时按当前目录找 bin/
sys.path.insert(0, PROJ)

# CI 的 Windows 控制台默认是 cp1252，直接 print 中文会 UnicodeEncodeError
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
import BiliMergeTool as M

FFMPEG = os.environ.get("BILI_FFMPEG") or os.path.join(PROJ, "Bin", "ffmpeg.exe")
failures = []


def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"  {extra}"))
    if not cond:
        failures.append(name)


def make_media(tmp):
    v = os.path.join(tmp, "src_v.mp4")
    a = os.path.join(tmp, "src_a.mp4")
    subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                    "-i", "testsrc2=size=320x240:rate=25", "-t", "4",
                    "-c:v", "libx264", "-preset", "ultrafast", "-f", "mp4",
                    "-movflags", "frag_keyframe+empty_moov", v], check=True)
    subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                    "-i", "sine=frequency=440:duration=4", "-c:a", "aac", "-b:a", "128k",
                    "-f", "mp4", "-movflags", "frag_keyframe+empty_moov", a], check=True)
    return v, a


def make_cache_dir(root, name, src_v, src_a):
    d = os.path.join(root, name)
    os.makedirs(d)
    for fn, src in (("777-1-30080.m4s", src_v), ("777-1-30280.m4s", src_a)):
        with open(os.path.join(d, fn), "wb") as f:
            f.write(b"000000000")
            f.write(open(src, "rb").read())
    return d


def drive(app, folder, out_name, opts, timeout=90):
    """脚本化执行一次 run_merge，并泵 Tk 事件循环（等日志队列排空）"""
    app.folder_path.set(folder)
    app.log_box.delete("1.0", "end")
    t = threading.Thread(target=app.run_merge, args=(folder, out_name, opts), daemon=True)
    t.start()
    deadline = time.time() + timeout
    while t.is_alive() and time.time() < deadline:
        app.update()
        time.sleep(0.03)
    # 线程结束后还要等 after(100) 把 log_queue 刷进控件
    settle = time.time() + 5
    while time.time() < settle:
        app.update()
        if "执行结束" in app.log_box.get("1.0", "end"):
            break
        time.sleep(0.05)
    app.update()
    return app.log_box.get("1.0", "end")


tmp = tempfile.mkdtemp(prefix="bili_it_")
app = None
try:
    src_v, src_a = make_media(tmp)

    app = M.BiliMergeApp()
    app.withdraw()
    app.show_notification = lambda *a, **k: None  # 测试时不弹系统通知

    print("== A. 普通合并（无弹幕）==")
    d = make_cache_dir(tmp, "case_a", src_v, src_a)
    log = drive(app, d, "集成测试A", {"danmaku": False, "audio_only": False, "to_download": False})
    out = os.path.join(d, "集成测试A.mp4")
    check("输出 mp4 存在", os.path.exists(out))
    check("日志含合并成功", "合并成功" in log, log[-300:])
    check("日志含执行结束", "执行结束" in log)
    check("临时目录已清理", not os.path.exists(os.path.join(d, ".bili_merge_tmp")))
    check("缓存目录没有残留 temp 文件", not [f for f in os.listdir(d) if f.startswith("temp_")])

    print("== B. 仅提取音频 ==")
    d = make_cache_dir(tmp, "case_b", src_v, src_a)
    log = drive(app, d, "集成测试B", {"danmaku": False, "audio_only": True, "to_download": False})
    out = os.path.join(d, "集成测试B.mp3")
    check("输出 mp3 存在", os.path.exists(out))
    check("音频文件非空", os.path.getsize(out) > 1000 if os.path.exists(out) else False)
    check("日志含提取成功", "提取成功" in log, log[-300:])

    print("== C. 弹幕勾选但找不到 CID（应降级为 mp4）==")
    d = make_cache_dir(tmp, "case_c", src_v, src_a)
    log = drive(app, d, "集成测试C", {"danmaku": True, "audio_only": False, "to_download": False})
    check("降级输出 mp4 存在", os.path.exists(os.path.join(d, "集成测试C.mp4")))
    check("日志提示未找到CID", "未找到CID" in log, log[-400:])
    check("日志含合并成功", "合并成功" in log, log[-300:])

    print("== D. 同名再跑一次不覆盖 ==")
    d = make_cache_dir(tmp, "case_d", src_v, src_a)
    drive(app, d, "重名", {"danmaku": False, "audio_only": False, "to_download": False})
    drive(app, d, "重名", {"danmaku": False, "audio_only": False, "to_download": False})
    check("生成了 重名 (1).mp4", os.path.exists(os.path.join(d, "重名 (1).mp4")))
    check("原文件仍在", os.path.exists(os.path.join(d, "重名.mp4")))

    print("== E. 输出到下载路径 ==")
    d = make_cache_dir(tmp, "case_e", src_v, src_a)
    target = os.path.join(tmp, "outdir")
    os.makedirs(target)
    app.download_dir.set(target)
    drive(app, d, "外部输出", {"danmaku": False, "audio_only": False,
                              "to_download": True, "out_dir": target})
    check("文件落在下载路径", os.path.exists(os.path.join(target, "外部输出.mp4")))
    check("缓存目录没有成品", not os.path.exists(os.path.join(d, "外部输出.mp4")))
finally:
    if app is not None:
        try:
            app.destroy()
        except Exception:
            pass
    shutil.rmtree(tmp, ignore_errors=True)

print()
if failures:
    print(f"FAILED {len(failures)}: {failures}")
    sys.exit(1)
print("ALL PASSED")
