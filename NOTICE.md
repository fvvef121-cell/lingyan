# 第三方依赖与素材

- Windows 安装包包含 [CPython](https://www.python.org/) 和 [pip](https://github.com/pypa/pip)。相关许可随内置运行时分发。首次启动从官方发布页下载并临时提取 [7-Zip](https://github.com/ip7z/7zip)。

- [Light-Whisper v1.8.2](https://github.com/sypsyp97/light-whisper/releases/tag/v1.8.2) 提供原生流式引擎。安装脚本从项目发布包提取引擎，并保留其中的许可文件。参见 [Light-Whisper 第三方声明](https://github.com/sypsyp97/light-whisper/blob/v1.8.2/THIRD_PARTY_NOTICES.md)。
- [Confucius4-R2T2](https://github.com/netease-youdao/Confucius4-R2T2) 来自网易有道；[GGUF 转换](https://huggingface.co/davidxifeng/Confucius4-R2T2-gguf) 由 davidxifeng 提供。模型适用 [网易有道模型使用许可](https://huggingface.co/davidxifeng/Confucius4-R2T2-gguf/blob/main/LICENSE_zh)。
- 声纹相关依赖由 [VoxLock](https://github.com/arbazsiddiqui/voxlock)、[3D-Speaker](https://github.com/modelscope/3D-Speaker)、[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 和 [Silero VAD](https://github.com/snakers4/silero-vad) 项目提供，分别遵循各组件及模型的上游许可。
- 发布版采用独立设计的声波图标。录音面板使用项目作者提供的 Muse 生成声波视频。
- 本地语音指令使用 [Ollama](https://github.com/ollama/ollama) 和 [Qwen3 4B](https://ollama.com/library/qwen3:4b)，通过上游渠道下载，并保留所附许可。
