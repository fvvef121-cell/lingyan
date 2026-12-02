# 灵言

灵言是一个 Windows 本地中文语音听写工具。录音时显示实时字幕，结束后可复制定稿，或写入其他窗口的文本框。支持电脑麦克风、G10S 音频输入和 WAV 回放，可选声纹筛选。

## 下载与安装

1. 在 [Releases](https://github.com/fvvef121-cell/lingyan/releases) 下载 `LingYan-Setup-Windows-x64.exe`，双击安装。支持 Windows 10／11 x64。
2. 安装后从开始菜单打开「灵言」。首次启动会自动下载 Python 组件、语音引擎和模型，并显示进度。需联网下载约 3.3 GB，建议预留至少 8 GB 空间。下载中断后可以在窗口里重试，或再次打开灵言继续。
3. 进入「听写」后即可离线使用。有兼容 NVIDIA 显卡时会尝试 CUDA，CPU 也可以运行，实时性取决于硬件。

安装包自带 Python。首次启动只把 7-Zip 的解包工具提取到临时目录。依赖来自 GitHub、Hugging Face 和 PyPI。

| 用途 | 下载来源 |
| --- | --- |
| 解包工具 | [7-Zip 26.06](https://github.com/ip7z/7zip/releases/tag/26.06) |
| 本地流式引擎 | [Light-Whisper v1.8.2](https://github.com/sypsyp97/light-whisper/releases/tag/v1.8.2) |
| 听写模型 | [Confucius4-R2T2 Q8_0](https://huggingface.co/davidxifeng/Confucius4-R2T2-gguf/blob/a8e6b385d7df7eae9519363e07034a209004797a/r2t2-q8_0.gguf)，约 2.48 GB。使用前请阅读[模型许可](https://huggingface.co/davidxifeng/Confucius4-R2T2-gguf/blob/main/LICENSE_zh)。 |
| 声纹筛选与录入 | [VoxLock v2 INT8](https://huggingface.co/arbazsiddiqui/voxlock/tree/1df3074af3359070ec1c08d9627f3a28d711b9b9/onnx/v2)、[ERes2NetV2](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models) 和 [Silero VAD](https://k2-fsa.github.io/sherpa/onnx/vad/silero-vad.html) |
| Python 组件 | [requirements.txt](requirements.txt) |

## 麦克风与遥控器

遥控器是可选的。已有 **Realtek 电脑麦克风**时，可以在「听写」选择「电脑麦克风」直接录音。也可用「回放 WAV」处理已有录音。

如果想用遥控器收音，本机验证过的是**带麦克风、配 USB 接收器的 G10S 2.4 GHz 语音遥控器**。把接收器插到电脑，确认 Windows 的声音输入里出现了 `Mic Device`，然后在灵言的「听写」页选择「G10S」，点击「开始录音」并对着遥控器说话。

当前 GitHub 版把 G10S 用作麦克风，通过灵言窗口按钮开始录音。其他遥控器型号尚未验证。

## 使用

- **首次听写**。在「听写」选「电脑麦克风」或已连接的 G10S。声纹分析默认开启，可先录入声纹，或到「设置」取消「声纹分析」并保存。点「开始录音」，说完后等待自动定稿，或点「停止并定稿」。也可以点「回放 WAV」处理现有录音。
- **写入其他窗口**。把「听写写入」选为「其他窗口」，点「开始录音」后在三秒倒计时内切到目标文本框并保持焦点。也可选「本窗口」，用「复制定稿」手动粘贴。
- **声纹**。点「管理声纹 → 录入新声纹」，输入名字，等界面提示后让该人独自说约 12 秒。可以切换、重命名或删除声纹。打开声纹分析时，按所选说话人的停顿自动停录。
- **设置**。默认最长录音 300 秒，静音停录 1.2 秒。可修改时间和字幕字号、位置及颜色，点「保存设置」后生效。字幕默认白字、深色描边、透明底，跟随目标窗口所在显示器。

麦克风音频和识别在本机处理。程序装在 `%LOCALAPPDATA%\Programs\LingYan`，模型、设置、运行日志和声纹数据库保存在 `%LOCALAPPDATA%\LingYan`。卸载程序时会保留这个数据目录，重装后可以继续使用。声纹数据库含本机录入的参考音频。

## 从源码打包

准备完整的 Python 3.13 x64（含 Tcl/Tk 和 ensurepip）及 [NSIS](https://nsis.sourceforge.io/Download)，在 PowerShell 中运行 `.\installer\build.ps1 -PythonHome <Python 目录> -MakeNsis <makensis.exe 路径>`。安装包默认生成在 `dist`。

依赖及素材来源见 [NOTICE.md](NOTICE.md)。
