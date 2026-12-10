简体中文 | [English](README_en.md)

<p align="center"><img src="https://github.com/YaoFANGUK/video-subtitle-extractor/raw/main/design/icon_1024.png" alt="VSE Logo" width="128"/></p>

## 项目简介

![License](https://img.shields.io/badge/License-Apache%202-red.svg)
![python version](https://img.shields.io/badge/Python-3.13-blue.svg)
![support os](https://img.shields.io/badge/OS-Windows/macOS/Linux-green.svg)  

Video-subtitle-extractor (VSE) 是一款将视频中的硬字幕提取为外挂字幕文件(srt格式)的软件
主要实现了以下功能：

- 提取视频中的关键帧
- 检测视频帧中文本的所在位置
- 识别视频帧中文本的内容
- 过滤非字幕区域的文本
- 去除水印、台标文本、原视频硬字幕，可配合：[video-subtitle-remover (VSR) ](https://github.com/YaoFANGUK/video-subtitle-remover/tree/main)
- 去除重复字幕行，生成srt字幕文件/txt文本文件
- 支持视频字幕**批量提取**
- 多语言：支持**简体中文（中英双语）**、**繁体中文**、**英文**、**日语**、**韩语**、**越南语**、**阿拉伯语**、**法语**、**德语**、**俄语**、**西班牙语**、**葡萄牙语**、**意大利语**等**87种**语言的字幕提取
- 多模式：
  - **快速**：（推荐）使用轻量模型，快速提取字幕，可能丢少量字幕、存在少量错别字
  - **自动**：（推荐）自动判断模型，CPU下使用轻量模型；GPU下使用精准模型，提取字幕速度较慢，可能丢少量字幕、几乎不存在错别字
  - **精准**：（不推荐）使用精准模型，GPU下逐帧检测，不丢字幕，几乎不存在错别字，但速度**非常慢**

> 请优先使用快速/自动模式，如果前两种模式存在较多丢字幕轴情况时，再使用精准模式
 
<p style="text-align:center;"><img src="design/demo.png" alt="demo.png"/></p>

**项目特色**：

- 采用本地进行OCR识别，无需设置调用任何API，不需要接入百度、阿里等在线OCR服务即可本地完成文本识别
- 支持GPU加速，GPU加速后可以获得更高的准确率与更快的提取速度

**使用说明**：

- 有使用问题请加群讨论，QQ群：210150985（已满）、806152575（已满）、816881808（已满）、295894827

- 点击【打开】后选择视频文件，调整字幕区域，点击【运行】
  - 单文件提取：打开文件的时候选择**单个**视频
  - **批量提取**：打开文件的时候选择**多个**视频，确保每个视频的分辨率、字幕区域保持一致

- 去除水印文本/替换特定文本：
> 如果视频中出现特定的文本需要删除，或者特定的文本需要替换，可以编辑 ``backend/configs/typoMap.json``文件，加入你要替换或去除的内容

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

> 这样就可以把文本中出现的所有“威筋”替换为“威胁”，所有的“性感荷官在线发牌”文本删除

- 如果旧版预编译程序无法打开含空格或非 ASCII 字符的路径，可以尝试使用简短的 ASCII 路径。

- 运行此分支请参见[通过 uv 运行源码](#通过-uv-运行源码)。更新源码时，先用 Git 拉取此分支的变更，再重新执行原来的同步命令。预编译版本通过安装时所用的发布渠道更新。

[原项目](https://github.com/YaoFANGUK/video-subtitle-extractor) · [原项目的预编译版本](https://github.com/YaoFANGUK/video-subtitle-extractor/releases)

> **如对此分支有反馈，请在其 [Issues](https://github.com/Aesthermortis/video-subtitle-extractor/issues) 中提出。**

> NVIDIA官方提供了各GPU型号的计算能力列表，您可以参考链接: [CUDA GPUs](https://developer.nvidia.com/cuda-gpus) 查看你的GPU适合哪个CUDA版本

> NVIDIA 50系显卡需要使用cuda12.8.0及以上版本, 但Paddle3.3.1目前仍未支持，所以建议使用Directml通用版本

**识别模式选择说明**：
|    模式名称    | GPU | OCR模型尺寸 | 字幕检测引擎 | 备注 |
|---------------|-----|---------|------|------|
|    快速        | 有/无 | 迷你  | VideoSubFinder | |
|    自动  | 有| 大  | VideoSubFinder |  推荐   |
|    自动  | 无| 迷你  | VideoSubFinder |  推荐   |
|    精准        | 有/无| 大  | VSE | 非常慢 |
> Windows/Linux/MacOS环境下字幕检测引擎都是VideoSubFinder

## 演示

- GUI版：[查看旧版 GPU 安装教程](https://www.bilibili.com/video/bv11L4y1Y7Tj)

<p style="text-align:center;"><img src="https://github.com/YaoFANGUK/video-subtitle-extractor/raw/main/design/demo.gif" alt="demo.gif"/></p>


## 通过 uv 运行源码

安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，然后在仓库根目录执行以下命令。uv 根据 `.python-version` 安装指定的 Python 3.13 版本并创建 `.venv`，无需将 Python 加入 PATH。

```sh
uv python install --no-bin
uv sync --locked --no-dev --group cpu
uv run --no-sync python -m backend.main
```

命令行版本会提示输入视频路径和字幕区域。执行 `uv sync` 时，按系统和硬件选择一个运行环境组。示例使用 CPU。

| 运行环境组 | 锁文件覆盖的平台 | 推理环境 |
| --- | --- | --- |
| `cpu` | Windows x64、Linux x86-64、Apple Silicon macOS | PaddlePaddle 3.3.1 CPU 版 |
| `cuda` | Windows x64、Linux x86-64 | 从官方 CUDA 12.9 索引安装 PaddlePaddle GPU 3.3.1，需要[兼容的 NVIDIA 驱动](https://docs.nvidia.com/cuda/archive/12.9.0/cuda-toolkit-release-notes/index.html)。 |
| `directml` | Windows x64 | 安装 PaddlePaddle 3.3.1 CPU 版和 ONNX Runtime DirectML。VSE 能检测该执行提供程序，当前 OCR 流程使用 Paddle CPU 或 CUDA。 |

如需安装并启动 Qt 图形界面，在所选运行环境组的同步命令中添加 `--extra gui`。

```sh
uv sync --locked --no-dev --group cpu --extra gui
uv run --no-sync python gui.py
```

如需移除图形界面依赖，使用同一个运行环境组重新同步，省略 `--extra gui`。

使用 NVIDIA GPU 识别字幕时，以 `--group cuda` 同步环境，并在 VSE 中启用硬件加速。可以用下列命令检查 Paddle 能否在 GPU 上完成一次运算。

```sh
uv run --no-sync python -c "import paddle; paddle.set_device('gpu:0'); result = paddle.ones([1]) + 1; print(result.place, result.numpy())"
```

源码环境由 `pyproject.toml` 和 `uv.lock` 定义。现有的 `requirements*.txt` 用于旧版打包流程。uv 的 DirectML 组使用 ONNX Runtime 1.20.1 的 Python 3.13 wheel。旧版 Paddle2ONNX 1.3.1 没有 Python 3.13 wheel，当前提取器也不调用它。

源码环境使用 PaddleOCR 3.8 和仓库自带的 [PP-OCRv6 推理模型](https://www.paddleocr.ai/latest/version3.x/pipeline_usage/OCR.html)。快速模式使用 small 模型，其中繁体中文使用 medium 识别模型。自动和精准模式使用 medium 模型。对于 PP-OCRv6 未覆盖的语言，继续使用仓库中已有的对应 PP-OCRv5 识别模型。使用旧版 PaddleOCR 的构建会继续使用 PP-OCRv5 模型。

### 开发检查

使用未安装图形界面依赖的 CPU 环境，检查已安装的依赖，并通过命令行实际提取 AV1 视频的字幕。安装验证和常规引擎测试分开运行。

```sh
uv sync --locked --no-dev --group cpu
uv run --no-sync python -m unittest discover -s test/installation -v
uv run --no-sync python -X utf8 -m unittest discover -s test -v
```

运行 Qt 测试时需安装图形界面依赖。默认开发组会安装源码检查所需的 Ruff 和 ty。

```sh
uv sync --locked --group cpu --extra gui
uv run --no-sync python -m unittest discover -s test/gui -v
uv run --no-sync ruff check gui.py backend ui test
uv run --no-sync ruff format --check gui.py backend ui test
uv run --no-sync ty check gui.py backend ui test
```

全仓库的 lint、格式和类型检查会报告已有的问题。旧版 Sushi 回归脚本需要单独配置兼容的 Python 和测试数据。

在配有 NVIDIA CUDA 的 Windows 上，可以用 PowerShell 启用端到端测试。测试生成一个 Unicode 文件名的 AV1 短片，并在自动、快速和精准模式下验证 SRT 文本与时间。

```powershell
uv sync --locked --no-dev --group cuda
$env:VSE_TEST_CUDA = '1'
uv run --no-sync python -X utf8 -m unittest discover -s test -v
Remove-Item Env:VSE_TEST_CUDA
```

## 常见问题与解决方案

#### 1. 运行不正常/没有结果/cuda及cudnn问题

使用源码时，请检查所选运行环境组并执行上方的 GPU 检查命令。使用预编译版本时，请按该版本的要求配置驱动和运行库。

#### 2. 7z文件解压错误

解决方案：升级7-zip解压程序到最新版本

## 赞助
<img src="https://github.com/YaoFANGUK/video-subtitle-extractor/raw/main/design/sponsor.png" width="600">
<a href="https://curl.qcloud.com/EzqISIUA"><img src="https://dscache.tencent-cloud.cn/upload//IM%20%E8%81%8A%E5%A4%A9%E6%9C%BA%E5%99%A8%E4%BA%BA%20345_200-21ff97440b851f1df26d4f8866ac4dfa3ecf3933.png" width="300"></a>
<a href="https://curl.qcloud.com/fGvQee9x"><img src="https://dscache.tencent-cloud.cn/upload/nodir/01-e662c34e7f996071360fec3e9f5a1f0c2c3bea5d.jpg" width="300"></a>

