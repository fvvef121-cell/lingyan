# 灵言

灵言是一个 Windows 本地中文语音听写工具。录音时显示实时字幕，结束后可复制定稿，或写入其他窗口的文本框。支持电脑麦克风、G10S 音频输入和 WAV 回放，可选声纹筛选。

## 下载与安装

1. 从本仓库的 [Releases](https://github.com/fvvef121-cell/lingyan/releases) 下载 `LingYan-Windows-x64.zip`，解压到自己有写入权限的文件夹。支持 Windows 10／11 x64。
2. 安装 [Python 3.13 x64](https://www.python.org/downloads/windows/)（保留 Python Launcher 和 Tcl/Tk）和 [7-Zip x64](https://www.7-zip.org/download.html)。
3. 双击 `Setup.cmd`，等待看到 `Setup complete`。首次需要访问 GitHub、Hugging Face 和 PyPI，下载约 3.3 GB，建议预留至少 8 GB 空间。
4. 双击 `Launch.cmd`。模型加载后即可使用，之后听写可离线运行。NVIDIA 显卡可用时会尝试 CUDA，CPU 也能运行，实时性取决于硬件。

安装脚本会创建目录内的 Python 环境，并从上游下载和校验下列文件。7-Zip 用于提取 Light-Whisper 的语音引擎，脚本不会运行它的安装器。

| 用途 | 下载来源 |
| --- | --- |
| 本地流式引擎 | [Light-Whisper v1.8.2](https://github.com/sypsyp97/light-whisper/releases/tag/v1.8.2) 的 `Whisper_1.8.2_x64-setup.exe` |
| 中文听写 | [Confucius4-R2T2 Q8_0](https://huggingface.co/davidxifeng/Confucius4-R2T2-gguf/blob/a8e6b385d7df7eae9519363e07034a209004797a/r2t2-q8_0.gguf)，约 2.48 GB |
| 声纹筛选与录入 | [VoxLock v2 INT8](https://huggingface.co/arbazsiddiqui/voxlock/tree/1df3074af3359070ec1c08d9627f3a28d711b9b9/onnx/v2)、[ERes2NetV2](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models) 和 [Silero VAD](https://k2-fsa.github.io/sherpa/onnx/vad/silero-vad.html) |
| Python 依赖 | [requirements.txt](requirements.txt)，由 pip 安装到 `.venv` |

如官方安装包已经单独下载，可在灵言目录打开终端运行 `.\Setup.cmd --installer "C:\Downloads\Whisper_1.8.2_x64-setup.exe"`。7-Zip 装在自定义位置时，可加 `--seven-zip` 并传入 `7z.exe` 的完整路径。下载出错后可重跑安装，已通过校验的权重会保留。

## 使用

- **首次听写**。在「听写」选「电脑麦克风」或已连接的 G10S。声纹分析默认开启，可先录入声纹，或到「设置」取消「声纹分析」并保存。点「开始录音」，说完后等待自动定稿，或点「停止并定稿」。也可以点「回放 WAV」处理现有录音。
- **写入其他窗口**。把「听写写入」选为「其他窗口」，点「开始录音」后在三秒倒计时内切到目标文本框并保持焦点。也可选「本窗口」，用「复制定稿」手动粘贴。G10S 在此版本作为输入设备使用，录音由窗口按钮触发。
- **声纹**。点「管理声纹 → 录入新声纹」，输入名字，等界面提示后让该人独自说约 12 秒。可以切换、重命名或删除声纹。打开声纹分析时，按所选说话人的停顿自动停录。
- **设置**。默认最长录音 300 秒，静音停录 1.2 秒。可修改时间和字幕字号、位置及颜色，点「保存设置」后生效。字幕默认白字、深色描边、透明底，跟随目标窗口所在显示器。

麦克风音频和识别在本机处理。设置存于 `settings.json`，声纹及录入参考音频存于 `voiceprints.db`，日志在 `logs/`。备份或分享程序时，请留意这些本机数据。

依赖及素材来源见 [NOTICE.md](NOTICE.md)。
