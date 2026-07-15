# S&L-TEST: Symbolic Exec and LLM Software Testing

本仓库整理了论文 **S&L-TEST: Vulnerability Detection Based on Symbolic Execution and Large Language Models** 相关的数据集与方法代码。目录组织参考 GitHub 项目 `DualStream` 的公开仓库格式，便于后续实验复现、代码提交或论文补充材料整理。

## 项目概述

S&L-TEST 面向 C/C++ 软件漏洞检测，融合多粒度风险检测、行为模板语义摘要、函数级可执行驱动生成、风险引导定向符号执行、结构化中间表示（SIR）以及 LLM 漏洞分析。

整体流程包括：

1. 使用多粒度漏洞检测模型生成高危函数与高危语句；
2. 根据外部依赖行为模板生成 Stub 与 Harness；
3. 使用风险信息引导 KLEE 等符号执行工具优先探索高危路径；
4. 解析 KLEE 输出并构建结构化中间表示 SIR；
5. 将源代码、风险信息和 SIR 组织为提示词，交由 LLM 生成漏洞检测与分析报告。

## 目录结构

```text
SL-TEST/
├── chap2code/                  # 前期多粒度漏洞检测代码
│   ├── Coarse_level/            # 函数级漏洞检测模型
│   ├── linelevel/               # 语句级漏洞定位模型
│   ├── process_data/            # BigVul等数据预处理
│   ├── slice/                   # 程序切片提取
│   └── joernAnalysis/           # Joern AST/CFG/DFG提取
├── chap3code/                  # S&L-TEST核心方法代码
│   ├── stub_generator/          # 基于行为模板的Stub生成
│   ├── stub_analyzer/           # 外部依赖与Stub分析
│   ├── harness_generator_v2/    # 函数级Harness生成与符号化输入构造
│   ├── klee_analyzer/           # KLEE输出解析、约束清洗、SIR构建
│   ├── prompt_generator/        # LLM提示词构造与漏洞分析输入生成
│   ├── process_functions_pipeline.py
│   ├── run_klee_batch_test.py
│   └── analyze_klee_results.py
├── datasets/                   # 论文相关数据集
│   ├── full_data_vul_lines_all.csv
│   ├── 2015-10-27-ffmpeg-v1-2-2.zip
│   └── 2015-10-27-openssl-v1-0-1e.zip
├── README.md
├── QUICKSTART.md
├── DATASET_README.md
└── requirements.txt
```

## 代码模块说明

### 1. 多粒度风险检测代码：`chap2code`

该部分对应论文中的前置风险定位模块，用于生成 S&L-TEST 的风险先验。

- `Coarse_level/coarse_model.py`：函数级双流漏洞检测模型；
- `Coarse_level/coarse_train.py`：函数级模型训练；
- `linelevel/fine_model.py`：语句级漏洞定位模型；
- `linelevel/fine_train.py`：语句级模型训练；
- `linelevel/generate_coarse_cache.py`：生成函数级特征缓存，供语句级模型使用；
- `slice/get_func_slices.py`：基于敏感点提取程序切片；
- `joernAnalysis/joern_parse.py`：调用 Joern 提取程序依赖图。

### 2. S&L-TEST核心代码：`chap3code`

该部分对应论文方法主体。

- `stub_generator/`：对外部依赖进行行为分类，并生成对应 Stub；
- `harness_generator_v2/`：构造函数级可执行 Harness 和符号化输入；
- `stub_analyzer/`：分析外部调用、LLVM bitcode 和缺失依赖；
- `klee_analyzer/extractor/`：解析 KLEE 输出，包括 `.kquery`、`.err`、`.ktest`、`info`、`run.istats`；
- `klee_analyzer/refiner/`：对约束和执行轨迹进行过滤、去冗余、简化、语义重构和自然语言转换；
- `prompt_generator/`：根据源代码、SIR 和执行证据生成 LLM 漏洞分析提示词；
- `run_klee_batch_test.py`：批量运行 KLEE 实验；
- `analyze_klee_results.py`：统计符号执行结果。

## 数据集说明

本整理版保留与论文实验相关的数据集：

1. **BigVul 数据集**
   - 文件：`datasets/full_data_vul_lines_all.csv`
   - 内容：C/C++ 函数级与语句级漏洞标注数据；
   - 主要字段：`commit_id`、`CWE ID`、`CVE ID`、`project`、`vul`、`func_before`、`func_after`、`vul_lines`。

2. **FFmpeg + OpenSSL 数据集**
   - 文件：`datasets/2015-10-27-ffmpeg-v1-2-2.zip`
   - 文件：`datasets/2015-10-27-openssl-v1-0-1e.zip`
   - 内容：FFmpeg 和 OpenSSL 漏洞样本源码及相关标注，可用于符号执行、Harness生成和漏洞可达性验证。

## 环境依赖

推荐环境：

```bash
conda create -n sltest python=3.8
conda activate sltest
pip install -r requirements.txt
```

额外工具：

- LLVM/Clang 13；
- KLEE；
- Joern；
- CodeBERT 预训练模型 `microsoft/codebert-base`；
- 可选：Z3、Docker、Git LFS。

## 快速开始

详见 [QUICKSTART.md](QUICKSTART.md)。

## 论文对应关系

| 论文模块 | 代码目录 | 说明 |
|---|---|---|
| 多粒度风险定位 | `chap2code/Coarse_level`, `chap2code/linelevel` | 生成高危函数和高危语句 |
| 行为模板语义摘要 | `chap3code/stub_generator` | 外部依赖分类与Stub生成 |
| 函数级可执行环境 | `chap3code/harness_generator_v2` | Harness和符号输入生成 |
| 风险引导符号执行 | `chap3code/run_klee_batch_test.py`, `harness_generator_v2/analyzers/path_guidance.py` | 路径探索和目标导向 |
| KLEE输出解析 | `chap3code/klee_analyzer/extractor` | 解析约束、错误、测试用例和统计信息 |
| SIR构建 | `chap3code/klee_analyzer/refiner` | 约束净化、事件标注、自然语言转换 |
| LLM漏洞分析 | `chap3code/prompt_generator` | 构造结构化提示词和报告输入 |

## 说明

该文件夹是从原始目录 `张丝敏毕设数据集及代码` 中筛选整理得到，保留了与 S&L-TEST 论文直接相关的数据集和方法代码，并排除了 Python 缓存文件。
