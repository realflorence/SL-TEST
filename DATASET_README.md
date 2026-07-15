# Dataset README

本目录保留与 S&L-TEST 论文实验相关的数据集。

## 文件列表

```text
datasets/
├── full_data_vul_lines_all.csv
├── 2015-10-27-ffmpeg-v1-2-2.zip
└── 2015-10-27-openssl-v1-0-1e.zip
```

## 1. BigVul 数据集

文件：

```text
full_data_vul_lines_all.csv
```

用途：

- 函数级漏洞检测训练与测试；
- 语句级漏洞定位训练与测试；
- 多粒度风险信息生成。

典型字段：

| 字段 | 含义 |
|---|---|
| `commit_id` | Git提交ID |
| `CWE ID` | CWE漏洞类型 |
| `CVE ID` | CVE编号 |
| `project` | 项目名称 |
| `vul` | 函数是否存在漏洞 |
| `func_before` | 修复前函数代码 |
| `func_after` | 修复后函数代码 |
| `vul_lines` | 漏洞行号列表 |

## 2. FFmpeg + OpenSSL 数据集

文件：

```text
2015-10-27-ffmpeg-v1-2-2.zip
2015-10-27-openssl-v1-0-1e.zip
```

用途：

- 函数级可执行环境构建；
- Stub 和 Harness 生成；
- KLEE 符号执行；
- 漏洞路径可达性验证；
- SIR 构建与 LLM 分析。

说明：

- 解压后通常包含源码、构建脚本、SARIF 标注和样本配置；
- OpenSSL 样本中常见 CWE-476 空指针解引用等漏洞类型；
- 该数据集适合用于验证 S&L-TEST 中符号执行与 LLM 联合分析流程。

## 数据使用建议

1. 使用 BigVul 训练或复现多粒度风险检测模型；
2. 使用 FFmpeg/OpenSSL 样本进行函数级符号执行实验；
3. 将多粒度检测输出的高危函数和高危语句作为 KLEE 定向探索目标；
4. 将 KLEE 输出解析为 SIR 后输入 LLM 进行漏洞检测与分析。
