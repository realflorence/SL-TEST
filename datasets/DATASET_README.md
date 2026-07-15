# 数据集下载说明

本项目使用两个漏洞检测数据集。由于 GitHub 网页上传和普通 Git 上传存在单文件大小限制，数据集文件未直接上传到仓库。请按照以下方式下载并放置到 `datasets/` 目录。

---

## 数据集下载方式

### 方式1：网盘下载（推荐）

通过网盘分享的文件：datasets.rar
链接: https://pan.baidu.com/s/1lVUWSDxv4V2jWZwzaxIokw?pwd=twe9 提取码: twe9

包含文件：

- `full_data_vul_lines_all.csv` (~748 MB) - BigVul 数据集
- `2015-10-27-ffmpeg-v1-2-2.zip` (~114 MB) - FFmpeg v1.2.2 数据集
- `2015-10-27-openssl-v1-0-1e.zip` (~119 MB) - OpenSSL v1.0.1e 数据集

下载后放置位置：

```text
SL-TEST/datasets/
├── full_data_vul_lines_all.csv
├── 2015-10-27-ffmpeg-v1-2-2.zip
└── 2015-10-27-openssl-v1-0-1e.zip
```

---

### 方式2：从官方源下载

#### 1. BigVul 数据集

文件名：

```text
full_data_vul_lines_all.csv
```

大小：约 748 MB

官方源下载：

```bash
# 克隆 BigVul 数据集仓库
git clone https://github.com/ZeoVan/MSR_20_Code_vulnerability_CSV_Dataset.git

# 或下载原始 CSV 文件后重命名
# MSR_data_cleaned.csv -> full_data_vul_lines_all.csv
```

数据集信息：

- 函数总数：101,568
- 漏洞函数数：5,260
- 漏洞语句数：15,457
- 项目数量：348 个 C/C++ 开源项目
- 漏洞类型：91 种 CWE 类型

---

#### 2. FFmpeg + OpenSSL 数据集

文件名：

```text
2015-10-27-ffmpeg-v1-2-2.zip
2015-10-27-openssl-v1-0-1e.zip
```

官方源下载：

```bash
# FFmpeg v1.2.2
wget https://github.com/FFmpeg/FFmpeg/archive/refs/tags/n1.2.2.zip
mv n1.2.2.zip 2015-10-27-ffmpeg-v1-2-2.zip

# OpenSSL v1.0.1e
wget https://github.com/openssl/openssl/archive/refs/tags/OpenSSL_1_0_1e.zip
mv OpenSSL_1_0_1e.zip 2015-10-27-openssl-v1-0-1e.zip
```

数据集信息：

- FFmpeg：3,478 个源文件，637 个测试文件
- OpenSSL：2,203 个源文件，636 个测试文件
- 总函数数：4,762
- 漏洞函数数：1,044
- 漏洞来源：NVD 公开 CVE 条目

---

## 完整目录结构

下载完成后，`datasets/` 目录应包含：

```text
datasets/
├── full_data_vul_lines_all.csv           # BigVul 数据集
├── 2015-10-27-ffmpeg-v1-2-2.zip          # FFmpeg 源码数据集
├── 2015-10-27-openssl-v1-0-1e.zip        # OpenSSL 源码数据集
└── DATASET_README.md                     # 数据集说明文件
```

---

## 数据集用途

### BigVul

BigVul 数据集主要用于 `chap2code` 中的多粒度漏洞检测模型训练和评估，包括：

- 函数级漏洞检测；
- 语句级漏洞定位；
- 程序切片提取；
- 多粒度风险信息生成。

### FFmpeg + OpenSSL

FFmpeg 和 OpenSSL 数据集主要用于 `chap3code` 中的 S&L-TEST 方法验证，包括：

- 外部依赖分析；
- Stub 生成；
- Harness 生成；
- KLEE 符号执行；
- 路径约束和异常信息解析；
- SIR 构建；
- LLM 漏洞分析。

---

## 数据预处理

下载数据集后，可运行以下脚本进行预处理：

```bash
cd chap2code
python process_data/get_raw_data.py
python process_data/normalize.py
```

预处理后通常会生成训练、验证和测试数据：

```text
dataset/
├── train/
├── val/
└── test/
```

---

## BigVul CSV 格式说明

| 字段 | 说明 |
|---|---|
| `commit_id` | Git 提交 ID |
| `CWE ID` | CWE 漏洞类型 |
| `CVE ID` | CVE 编号 |
| `Summary` | 漏洞摘要 |
| `project` | 项目名称 |
| `vul` | 是否为漏洞函数，0 表示安全，1 表示漏洞 |
| `func_before` | 修复前函数代码 |
| `func_after` | 修复后函数代码 |
| `lines_before` | 修复前代码行 |
| `lines_after` | 修复后代码行 |
| `vul_lines` | 漏洞行号列表 |

---

## 常见问题

**Q: 为什么仓库中没有直接包含数据集文件？**

A: 数据集文件较大，其中 BigVul CSV 约 748 MB，两个压缩包均超过 100 MB。GitHub 普通上传不适合保存这些大文件，因此仅保留下载说明。

**Q: 可以使用 Git LFS 上传数据集吗？**

A: 可以。若需要使用 Git LFS，可执行：

```bash
git lfs install
git lfs track "datasets/*.csv"
git lfs track "datasets/*.zip"
git add .gitattributes datasets/
git commit -m "Add datasets with Git LFS"
git push
```

**Q: 如果只想运行代码，需要下载全部数据集吗？**

A: 不一定。若只查看代码或运行部分模块，可以先不下载数据集；若需要复现实验结果，则需要按照上述目录结构准备完整数据集。

---

## 数据集引用

如果使用 BigVul 数据集，请引用：

```bibtex
@inproceedings{fan2020ac,
  title={A C/C++ Code Vulnerability Dataset with Code Changes and CVE Summaries},
  author={Fan, Jiahao and Li, Yi and Wang, Shaohua and Nguyen, Tien N},
  booktitle={Proceedings of the 17th International Conference on Mining Software Repositories},
  year={2020}
}
```

FFmpeg 和 OpenSSL 漏洞样本来源于公开 CVE/NVD 漏洞条目。

---

## 获取帮助

如果数据集下载或预处理遇到问题，请检查：

1. 数据集文件名是否与本文档一致；
2. 数据集是否放置在 `SL-TEST/datasets/` 目录下；
3. 磁盘空间是否充足；
4. 依赖环境是否安装完成；
5. 是否已按照 `QUICKSTART.md` 中的步骤运行。

---

最后更新：2026年7月
