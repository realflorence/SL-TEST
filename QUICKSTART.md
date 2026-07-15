# Quick Start

本文档给出 S&L-TEST 相关代码的快速使用流程。实际运行时需根据本机路径、KLEE/LLVM/Joern 安装路径和数据集解压路径进行调整。

## 1. 环境准备

```bash
conda create -n sltest python=3.8
conda activate sltest
pip install -r requirements.txt
```

建议安装：

- LLVM/Clang 13
- KLEE
- Joern
- Z3
- Docker（可选）

## 2. 数据准备

数据位于：

```text
datasets/
├── full_data_vul_lines_all.csv
├── 2015-10-27-ffmpeg-v1-2-2.zip
└── 2015-10-27-openssl-v1-0-1e.zip
```

可将 FFmpeg 和 OpenSSL 压缩包解压后用于函数级符号执行实验。

## 3. 多粒度风险信息生成

进入前期风险检测代码目录：

```bash
cd chap2code
```

数据预处理：

```bash
python process_data/get_raw_data.py
python process_data/normalize.py
```

训练函数级模型：

```bash
cd Coarse_level
python coarse_train.py \
  --data_root ../../dataset \
  --output_dir ./output \
  --func_codebert_path microsoft/codebert-base \
  --slice_codebert_path microsoft/codebert-base \
  --batch_size 16 \
  --max_length 512 \
  --epochs 30 \
  --learning_rate 2e-5 \
  --k 3
```

生成函数级特征缓存并训练语句级模型：

```bash
cd ../linelevel
python generate_coarse_cache.py \
  --coarse_model_path ../Coarse_level/output/best_model/checkpoint.pt \
  --data_root ../../dataset \
  --output_dir ./coarse_cache

python fine_train.py \
  --data_root ../../dataset \
  --coarse_cache_dir ./coarse_cache \
  --output_dir ./output \
  --codebert_path microsoft/codebert-base \
  --batch_size 16 \
  --max_length 512 \
  --epochs 30 \
  --learning_rate 2e-5 \
  --context_window 2
```

输出的函数级风险评分和语句级高危位置可作为 S&L-TEST 的风险先验。

## 4. Stub 与 Harness 生成

进入方法代码目录：

```bash
cd chap3code
```

外部依赖 Stub 生成：

```bash
python stub_generator/generate.py
```

批量 Stub 生成：

```bash
python stub_generator/batch_generate_stub.py
```

函数级 Harness 生成：

```bash
python harness_generator_v2/batch_harness_generator.py
```

## 5. 风险引导符号执行

批量运行 KLEE：

```bash
python run_klee_batch_test.py
```

分析 KLEE 结果：

```bash
python analyze_klee_results.py
```

## 6. KLEE 输出解析与 SIR 构建

KLEE 输出解析与 SIR 构建代码位于：

```text
chap3code/klee_analyzer/
├── extractor/
└── refiner/
```

可使用：

```bash
python klee_analyzer/pipeline.py
```

该流程会解析路径约束、错误报告、测试用例和执行统计，并对原始输出进行过滤、约束简化、源码对齐和自然语言转换。

## 7. LLM 提示词生成

提示词生成模块位于：

```text
chap3code/prompt_generator/
```

运行：

```bash
python prompt_generator/main.py
```

该模块将源代码、风险信息和 SIR 组织为结构化提示词，用于 LLM 漏洞检测和安全分析报告生成。

## 注意

- 部分脚本中的路径来自原始实验服务器，需要根据本机环境修改；
- KLEE 相关脚本依赖 LLVM/KLEE 安装和 bitcode 编译环境；
- LLM 调用相关配置位于 `prompt_generator/config.yaml` 和 `stub_generator/core/llm_client.py`；
- 若只需要论文补充材料，可保留代码结构和数据说明，无需立即运行全部流程。
