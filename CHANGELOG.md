# 更新日志

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [3.1.0] - 2026-11-28

首个开源版本。相对于内部早期版本（v3.0）的主要变化：

### 修复

- **音视频流 ID 映射写反了**（最严重）。旧逻辑里 `30280 / 30216 / 30077` 被当成视频、`30232 / 30080` 当成音频，而 `30280` 是 192K 音频、`30080` 是 1080P 视频。只有在「最大文件 < 2×最小文件」（短视频、低码率）走体积兜底时才会踩到，此时会把音轨喂给视频轨，合出无声/黑屏或直接报错。
  现在改为 `classify_m4s()` + `pick_streams()`：先按文件名里的流 ID、再按 `video.m4s` 关键字、最后才按体积兜底，并把用了哪种识别方式写进日志。
  音频 ID：`30216 / 30232 / 30250 / 30251 / 30255 / 30280`；视频 ID：`30011 / 30016 / 30032 / 30064 / 30074 / 30077 / 30080 / 30112 / 30116 / 30120 / 30125 / 30126 / 30127`。
- **工作线程里读 Tk 变量**。`run_merge` 在子线程直接读 `StringVar`，会抛 `RuntimeError: main thread is not in main loop`，任务直接消失、按钮卡死。现在所有 Tk 变量都在主线程读好，通过参数传进线程。
- **两个工作线程没有兜底**。`run_merge` 只有 `finally`、`run_download` 连 `try` 都没有；一旦抛异常（ffmpeg 被杀、目录只读、磁盘满），窗口化的 exe 连 traceback 都看不到，界面永远停在「⏳ 处理中...」。现在都是 `try / except → 写日志 / finally → 恢复按钮 + 清进度条`。
- **同名文件被静默覆盖**。`ffmpeg -y` 会直接盖掉同名输出，现在 `unique_path()` 自动改成 `名字 (1).mp4`。
- **临时文件污染缓存目录**。旧版把 `temp_v.m4s / temp_a.m4s` 写在缓存目录里，它们同样以 `.m4s` 结尾，崩溃残留会被下一次扫描当成源文件。现在临时文件放 `缓存目录\.bili_merge_tmp\`，结束（含异常）必删，扫描时也跳过 `temp_` 开头的文件。
- **净化大文件时整文件读进内存**。`f_in.read()` 一次读 2 GB 会爆内存，改用 `shutil.copyfileobj` 分块复制。

### 新增

| 功能 | 说明 |
|---|---|
| 进度条 | ffmpeg 解析 `Duration` / `time=`，yt-dlp 解析 `[download] xx%` |
| 输出到下载路径 | 本地合并也能直接落到「下载路径」 |
| 打开目录 | 打开最近一次的输出目录 |
| 设置持久化 | 下载路径、三个勾选状态存到 `%LOCALAPPDATA%\BiliMergeTool\settings.json` |
| 关闭保护 | 任务进行中点 X 会先确认，并结束 ffmpeg / yt-dlp 子进程 |
| BV / av 号自动补全 | 只粘贴 `BV1xx411c7mD` 或 `av170001` 也能下载 |
| MKV 失败自动降级 | 带弹幕封装失败时，自动改用无弹幕 MP4 重试一次 |
| 下载失败可排查 | 打印 yt-dlp 的 `ERROR:` 行 |
| 窗口 / 任务栏图标 | `iconbitmap(favicon.ico)` + AppUserModelID，和 exe 图标统一 |
| 版本信息 | 文件属性页显示 3.1.0.0 |

### 打包

| 项 | 旧版 | 3.1.0 |
|---|---|---|
| exe 体积 | 129.7 MB | **80.7 MB** |
| 解压负载 | ~308 MB | ~172 MB（启动更快） |
| 是否带 `ffprobe.exe` | 带（代码从未调用，白占 38 MB） | 不带 |
| 是否带 numpy | 带（137 个模块 + 20 MB OpenBLAS，代码没 import） | 不带 |
| UPX | 开 | 关（省不了多少体积，反而更容易被杀软误报） |
| 版本资源 | 无 | 有 |
| `bin` 打包方式 | 整个目录 | 只收 ffmpeg / yt-dlp / DanmakuFactory |

### 测试

```powershell
python tests\test_core.py      # 26 项
python tests\test_ui_flow.py   # 17 项（A~E 五个场景）
```
