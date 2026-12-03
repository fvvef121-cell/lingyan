# 灵言

灵言包含 Windows 本地语音助手和设置面板。后台负责听写和语音指令。灵言窗口负责调整录音、实时字幕和声纹参数，也提供录音测试。

## 下载与安装

1. 在 [Releases](https://github.com/fvvef121-cell/lingyan/releases) 下载 `LingYan-Setup-Windows-x64.exe`，双击安装。支持 Windows 10 22H2 或 Windows 11 x64。
2. 打开开始菜单里的「灵言」。首次启动自动下载语音引擎、模型和 Python 组件，约 **7.5 GB**。建议预留至少 **16 GB**。下载中断后可重试。
3. 准备完成后，后台助手立即可用。安装时可选「登录 Windows 时启动后台助手」。关闭设置窗口后仍可用遥控器。再点开始菜单里的「灵言」可重新打开设置。需要停止时，点设置里的「退出后台助手」。

安装包自带 Python，首次运行自动准备临时解包工具。下载完成后，听写和指令解析均在本机运行。兼容的 NVIDIA 显卡可以加速处理，CPU 也可运行。

## 遥控器与语音功能

后台按键触发已适配带麦克风、配 USB 接收器的 **G10S 2.4 GHz 语音遥控器**。插上接收器后，Windows 音频输入中会出现 `Mic Device`。如已有其他程序正在监听 G10S 语音键，先让其中一套退出，以免重复触发。

- **双按 G10S 语音键听写**。先点到目标文本框。快速按两次语音键，在字幕提示后说话。停声后定稿并写入原文本框。切换焦点时可回灵言的「录音测试」页查看定稿。
- **单按 G10S 语音键发指令**。比如说「打开记事本，然后把音量调到百分之三十五」。R2T2 转写后，Qwen3 4B 在本机解析。支持按序执行至多四个动作。语音关闭仅支持记事本，且需在弹窗确认。
- **用电脑麦克风或 WAV 测试**。打开「录音测试」，可用 Realtek 电脑麦克风、G10S 麦克风或已有 WAV 验证参数。

## 调整参数

在「设置」保存后，**下一次听写或语音指令**使用新值。默认单次录音上限 300 秒，静音停录 1.2 秒。字幕可选字号、颜色及目标窗口所在屏幕的顶部或底部。

首次使用声纹分析时，在「录音测试 → 管理声纹」选择麦克风、输入姓名，按提示让本人单独说约 12 秒。可以切换、重命名、删除声纹。打开声纹分析时，以所选人的语音刷新停录计时。需要让其他人直接用麦克风时，可以关闭声纹分析并保存。

## 自动下载的组件

| 用途 | 下载来源 |
| --- | --- |
| 引擎解包 | [7-Zip 26.06](https://github.com/ip7z/7zip/releases/tag/26.06) |
| 流式听写 | [Light-Whisper v1.8.2](https://github.com/sypsyp97/light-whisper/releases/tag/v1.8.2) 与 [Confucius4-R2T2 Q8](https://huggingface.co/davidxifeng/Confucius4-R2T2-gguf)。使用前请阅读[模型许可](https://huggingface.co/davidxifeng/Confucius4-R2T2-gguf/blob/main/LICENSE_zh)。 |
| 语音指令 | [Ollama v0.40.19 Windows 运行时](https://github.com/ollama/ollama/releases/tag/v0.40.19) 与 [Qwen3 4B](https://ollama.com/library/qwen3:4b) |
| 声纹与录入 | [VoxLock v2 INT8](https://huggingface.co/arbazsiddiqui/voxlock/tree/1df3074af3359070ec1c08d9627f3a28d711b9b9/onnx/v2)、[ERes2NetV2](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models) 和 [Silero VAD](https://k2-fsa.github.io/sherpa/onnx/vad/silero-vad.html) |
| Python 组件 | [requirements.txt](requirements.txt) |

程序装在 `%LOCALAPPDATA%\Programs\LingYan`。模型、设置、日志和声纹数据库存于 `%LOCALAPPDATA%\LingYan`，卸载时保留。声纹数据库含本机录入的参考音频。

## 从源码打包

准备完整的 Python 3.13 x64（含 Tcl/Tk 和 ensurepip）及 [NSIS](https://nsis.sourceforge.io/Download)，在 PowerShell 中运行 `.\installer\build.ps1 -PythonHome <Python 目录> -MakeNsis <makensis.exe 路径>`。安装包默认生成在 `dist`。

版权与依赖来源见 [NOTICE.md](NOTICE.md)。
