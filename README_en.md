[简体中文](README.md) | English

<p align="center"><img src="https://github.com/YaoFANGUK/video-subtitle-extractor/raw/main/design/icon_1024.png" alt="VSE Logo" width="128"/></p>

## Introduction

![License](https://img.shields.io/badge/License-Apache%202-red.svg)
![python version](https://img.shields.io/badge/Python-3.13-blue.svg)
![support os](https://img.shields.io/badge/OS-Windows/macOS/Linux-green.svg)

Video-subtitle-extractor (VSE) is a software that extracts hard-coded subtitles from videos into external subtitle files (SRT format).

Key features:

- Extract key frames from videos
- Detect text positions in video frames
- Recognize text content in video frames
- Filter out non-subtitle text regions
- [Remove watermarks, channel logos, and original hard-coded subtitles — use with: video-subtitle-remover (VSR)](https://github.com/YaoFANGUK/video-subtitle-remover/tree/main)
- Remove duplicate subtitle lines and generate SRT subtitle files / TXT text files
- Support **batch extraction** of video subtitles
- Multi-language: supports subtitle extraction in **87 languages**, including **Simplified Chinese (Chinese-English bilingual)**, **Traditional Chinese**, **English**, **Japanese**, **Korean**, **Vietnamese**, **Arabic**, **French**, **German**, **Russian**, **Spanish**, **Portuguese**, **Italian**, and more
- Multiple modes:
  - **Fast**: (Recommended) Uses a lightweight model for quick subtitle extraction. May miss a small number of subtitles and have minor typos.
  - **Auto**: (Recommended) Automatically selects the model — uses the lightweight model on CPU and the precise model on GPU. Slower extraction speed, may miss a small number of subtitles, but with almost no typos.
  - **Precise**: (Not recommended) Uses the precise model with frame-by-frame detection on GPU. No missed subtitles and almost no typos, but **very slow**.

> Please use Fast/Auto mode first. Only switch to Precise mode if the first two modes miss too many subtitle lines.

<p style="text-align:center;"><img src="design/demo.png" alt="demo.png"/></p>

**Highlights**:

- Uses local OCR recognition — no need to configure any API or connect to online OCR services such as Baidu or Alibaba
- Supports GPU acceleration for higher accuracy and faster extraction speed

**Usage Guide**:

- For questions, please join the discussion group (QQ Group): 210150985 (full), 806152575 (full), 816881808 (full), 295894827

- Click [Open] to select video files, adjust the subtitle area, then click [Run]
  - Single file extraction: Select **one** video file when opening
  - **Batch extraction**: Select **multiple** video files when opening. Ensure all videos have the same resolution and subtitle area

- Remove watermark text / Replace specific text:
> If specific text appears in the video that needs to be removed or replaced, edit the ``backend/configs/typoMap.json`` file and add your replacements

```json
{
	"l'm": "I'm",
	"l just": "I just",
	"Let'sqo": "Let's go",
	"Iife": "life",
	"威筋": "威胁",
  	"性感荷官在线发牌": ""
}
```

> This will replace all occurrences of "威筋" with "威胁" and delete all "性感荷官在线发牌" text

- If an older prebuilt release cannot open a path with spaces or non-ASCII characters, try a short ASCII path.

- Run this fork from source using the [uv setup](#run-from-source-with-uv). To update a source checkout, pull from this fork with Git and repeat the same sync command. For packaged builds, get updates from the channel you installed them from.

[Original project](https://github.com/YaoFANGUK/video-subtitle-extractor) · [Original project's packaged releases](https://github.com/YaoFANGUK/video-subtitle-extractor/releases)

> **Send feedback about this fork through its [Issues](https://github.com/Aesthermortis/video-subtitle-extractor/issues).**

> NVIDIA provides a list of compute capabilities for each GPU model. You can refer to [CUDA GPUs](https://developer.nvidia.com/cuda-gpus) to check which CUDA version is suitable for your GPU.

> NVIDIA 50-series GPUs require CUDA 12.8.0 or above, but Paddle 3.3.1 does not yet support it, so the DirectML universal version is recommended.

**Recognition Mode Selection**:

| Mode | GPU | OCR Model Size | Subtitle Detection Engine | Notes |
|------|-----|----------------|---------------------------|-------|
| Fast | Yes/No | Mini | VideoSubFinder | |
| Auto | Yes | Large | VideoSubFinder | Recommended |
| Auto | No | Mini | VideoSubFinder | Recommended |
| Precise | Yes/No | Large | VSE | Very slow |

> VideoSubFinder is the subtitle detection engine on Windows/Linux/macOS.

## Demo

- GUI version: [View the legacy GPU setup tutorial](https://www.bilibili.com/video/bv11L4y1Y7Tj)

<p style="text-align:center;"><img src="https://github.com/YaoFANGUK/video-subtitle-extractor/raw/main/design/demo.gif" alt="demo.gif"/></p>


## Run from source with uv

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run the commands below from the repository root. uv installs the Python 3.13 version pinned in `.python-version` and creates `.venv`. The interpreter does not need to be on PATH.

```sh
uv python install --no-bin
uv sync --locked --no-dev --group cpu
uv run --no-sync python -m backend.main
```

The CLI prompts for the video path and subtitle area. Choose one runtime profile when running `uv sync`. The examples use CPU.

| Profile | Platforms in the lockfile | Runtime |
| --- | --- | --- |
| `cpu` | Windows x64, Linux x86-64, macOS Apple Silicon | PaddlePaddle 3.3.1 on CPU |
| `cuda` | Windows x64, Linux x86-64 | PaddlePaddle GPU 3.3.1 from the official CUDA 12.9 index. Requires a [compatible NVIDIA driver](https://docs.nvidia.com/cuda/archive/12.9.0/cuda-toolkit-release-notes/index.html). |
| `directml` | Windows x64 | PaddlePaddle 3.3.1 on CPU with ONNX Runtime DirectML installed. VSE can detect the provider, but its OCR pipeline currently selects Paddle CPU or CUDA. |

To install and launch the Qt GUI, add `--extra gui` to the sync command for your chosen profile.

```sh
uv sync --locked --no-dev --group cpu --extra gui
uv run --no-sync python gui.py
```

To remove the GUI packages, sync again with the same runtime group and omit `--extra gui`.

For NVIDIA OCR, sync with `--group cuda` and enable **Hardware Acceleration** in VSE. Check GPU execution with:

```sh
uv run --no-sync python -c "import paddle; paddle.set_device('gpu:0'); result = paddle.ones([1]) + 1; print(result.place, result.numpy())"
```

`pyproject.toml` and `uv.lock` define the source environment. The existing `requirements*.txt` files belong to the legacy packaging workflow. The uv DirectML profile uses the Python 3.13 wheel for ONNX Runtime 1.20.1. The legacy Paddle2ONNX 1.3.1 dependency has no Python 3.13 wheel and is unused by the extractor.

The source environment uses PaddleOCR 3.8 with the bundled [PP-OCRv6 inference models](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/OCR.html). Fast uses small models and selects the medium recognizer for Traditional Chinese. Auto and Accurate use medium models. Languages outside PP-OCRv6 coverage use their bundled PP-OCRv5 recognizer where available. Builds using older PaddleOCR releases use the bundled PP-OCRv5 models.

### Development checks

Use a CPU environment without the GUI extra to verify both the installed packages and real AV1 extraction through the CLI. The installation tests run separately from the general engine suite.

```sh
uv sync --locked --no-dev --group cpu
uv run --no-sync python -m unittest discover -s test/installation -v
uv run --no-sync python -X utf8 -m unittest discover -s test -v
```

Install the GUI extra for the Qt tests. The default development group adds Ruff and ty for source checks.

```sh
uv sync --locked --group cpu --extra gui
uv run --no-sync python -m unittest discover -s test/gui -v
uv run --no-sync ruff check gui.py backend ui test
uv run --no-sync ruff format --check gui.py backend ui test
uv run --no-sync ty check gui.py backend ui test
```

The whole-tree lint, format, and type checks report pre-existing diagnostics. The legacy Sushi regression script requires its own compatible Python and fixtures.

On Windows with NVIDIA CUDA, the following PowerShell command enables the end-to-end test. It generates an AV1 clip with a Unicode name and verifies the SRT text and timing in Auto, Fast and Accurate.

```powershell
uv sync --locked --no-dev --group cuda
$env:VSE_TEST_CUDA = '1'
uv run --no-sync python -X utf8 -m unittest discover -s test -v
Remove-Item Env:VSE_TEST_CUDA
```

## FAQ

#### 1. Program not working / no results / CUDA and cuDNN issues

For the source environment, check the selected profile and run the GPU check above. For a prebuilt release, use the driver and runtime required by that release.

#### 2. 7z file extraction error

Solution: Upgrade 7-Zip to the latest version.

## Sponsor
<img src="https://github.com/YaoFANGUK/video-subtitle-extractor/raw/main/design/sponsor.png" width="600">
