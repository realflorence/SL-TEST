#!/usr/bin/env python3


import os
import subprocess
import json
import sys
from pathlib import Path

# 测试配置
SAMPLES = [
    {
        "id": "149268-v1.0.0",
        "name": "laders_bashlyks",
        "func": "laders_bashlyks",
        "target_bc": "/home/data/datasets/OPENSSL_DATA/149268-v1.0.0/src/crypto/engine/func_bc/func_laders_bashlyks.bc",
        "sample_dir": "/home/data/datasets/OPENSSL_DATA/149268-v1.0.0",
        "source_file": "/home/data/datasets/OPENSSL_DATA/149268-v1.0.0/src/crypto/engine/eng_table.c",
        "line_start": 459,
        "line_end": 491
    },
    {
        "id": "149263-v1.0.0",
        "name": "josee_thriftbox",
        "func": "josee_thriftbox",
        "target_bc": "/home/data/datasets/OPENSSL_DATA/149263-v1.0.0/src/crypto/evp/func_bc/func_josee_thriftbox.bc",
        "sample_dir": "/home/data/datasets/OPENSSL_DATA/149263-v1.0.0",
        "source_file": "/home/data/datasets/OPENSSL_DATA/149263-v1.0.0/src/crypto/evp/e_camellia.c",
        "line_start": 595,
        "line_end": 624
    },
    {
        "id": "152180-v1.0.0",
        "name": "nicols_peritrochal",
        "func": "nicols_peritrochal",
        "target_bc": "/home/data/datasets/OPENSSL_DATA/152180-v1.0.0/src/crypto/evp/func_bc/func_nicols_peritrochal.bc",
        "sample_dir": "/home/data/datasets/OPENSSL_DATA/152180-v1.0.0",
        "source_file": "/home/data/datasets/OPENSSL_DATA/152180-v1.0.0/src/crypto/evp/e_camellia.c",
        "line_start": 593,
        "line_end": 665
    },
    {
        "id": "152247-v1.0.0",
        "name": "ciscoes_unpreventative",
        "func": "ciscoes_unpreventative",
        "target_bc": "/home/data/datasets/OPENSSL_DATA/152247-v1.0.0/src/crypto/func_bc/func_ciscoes_unpreventative.bc",
        "sample_dir": "/home/data/datasets/OPENSSL_DATA/152247-v1.0.0",
        "source_file": "/home/data/datasets/OPENSSL_DATA/152247-v1.0.0/src/crypto/cryptlib.c",
        "line_start": 788,
        "line_end": 834
    }
]

# 工具路径
CLANG = "/tmp/llvm-130-install_O_D_A/bin/clang"
LLVM_LINK = "/tmp/llvm-130-install_O_D_A/bin/llvm-link"
KLEE = "/home/klee/klee_build/bin/klee"
KLEE_STATS = "/home/klee/klee_build/bin/klee-stats"
KTEST_TOOL = "/home/klee/klee_build/bin/ktest-tool"

# 工作目录
BASE_DIR = Path("/home/exp2zsm")
OUTPUT_DIR = BASE_DIR / "klee_test_results"
OUTPUT_DIR.mkdir(exist_ok=True)


def run_cmd(cmd, desc="", timeout=300):
    """执行命令并返回输出"""
    print(f"  → {desc if desc else ' '.join(cmd[:3])}")
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout
        )
        if result.returncode != 0:
            print(f"    ❌ 错误: {result.stderr[:200]}")
            return None
        return result.stdout
    except subprocess.TimeoutExpired:
        print(f"    ❌ 超时")
        return None
    except Exception as e:
        print(f"    ❌ 异常: {e}")
        return None


def step1_analyze_sample(sample):
    """步骤1: 运行 stub_analyzer"""
    print(f"\n[1/7] 分析样本: {sample['name']}")

    cmd = [
        "python3", "stub_analyzer/analyze_sample.py",
        "--sample-dir", sample["sample_dir"],
        "--sample-id", sample["id"],
        "--output-dir", str(OUTPUT_DIR),
        "--target-func-bc", sample["target_bc"]
    ]

    output = run_cmd(cmd, "运行 stub_analyzer", timeout=120)
    if output is None:
        return False

    # 检查输出文件
    stub_req = OUTPUT_DIR / sample["id"] / "stub_requirements.json"
    merged_bc = OUTPUT_DIR / sample["id"] / "merged.bc"

    if stub_req.exists() and merged_bc.exists():
        print(f"  ✅ 分析完成")
        return True
    else:
        print(f"  ❌ 输出文件缺失")
        return False


def step2_generate_stubs(sample):
    """步骤2: 生成 Baseline 和 Summary stubs"""
    print(f"\n[2/7] 生成 stubs: {sample['name']}")

    sample_dir = OUTPUT_DIR / sample["id"]
    stub_req = sample_dir / "stub_requirements.json"
    merged_bc = sample_dir / "merged.bc"

    # 生成 Baseline stubs
    cmd = [
        "python3", "stub_generator/core/baseline_generator.py",
        str(stub_req),
        str(merged_bc),
        "--output", str(sample_dir / "baseline_stubs.c"),
        "--target-bc", sample["target_bc"]
    ]

    if run_cmd(cmd, "生成 Baseline stubs") is None:
        return False

    # 生成 Summary stubs
    cmd = [
        "python3", "stub_generator/generate.py", "all",
        "--bc", str(merged_bc),
        "--output", str(sample_dir / "summary_stubs.c"),
        "--mode", "summary",
        "--symbols", str(stub_req),
        "--dataset-type", "openssl"
    ]

    if run_cmd(cmd, "生成 Summary stubs") is None:
        return False

    print(f"  ✅ Stubs 生成完成")
    return True


def step3_generate_harness(sample):
    """步骤3: 生成 Harness"""
    print(f"\n[3/7] 生成 Harness: {sample['name']}")

    sample_dir = OUTPUT_DIR / sample["id"]

    cmd = [
        "python3", "harness_generator/generate_harness.py",
        "--source", sample["source_file"],
        "--function", sample["func"],
        "--line-start", str(sample["line_start"]),
        "--line-end", str(sample["line_end"]),
        "--output", str(sample_dir / "harness.c")
    ]

    if run_cmd(cmd, "生成 harness") is None:
        return False

    print(f"  ✅ Harness 生成完成")
    return True


def step4_compile_stubs(sample):
    """步骤4: 编译 stubs 和 harness 到 BC"""
    print(f"\n[4/7] 编译 stubs 和 harness: {sample['name']}")

    sample_dir = OUTPUT_DIR / sample["id"]

    # 编译 harness
    harness_c = sample_dir / "harness.c"
    harness_bc = sample_dir / "harness.bc"

    cmd = [
        CLANG, "-c", "-emit-llvm",
        "-I/home/klee/klee_src/include",
        str(harness_c),
        "-o", str(harness_bc)
    ]

    if run_cmd(cmd, "编译 harness") is None:
        return False

    # 编译 stubs
    for stub_type in ["baseline", "summary"]:
        stub_c = sample_dir / f"{stub_type}_stubs.c"
        stub_bc = sample_dir / f"{stub_type}_stubs.bc"

        cmd = [
            CLANG, "-c", "-emit-llvm",
            "-I/home/klee/klee_src/include",
            str(stub_c),
            "-o", str(stub_bc)
        ]

        if run_cmd(cmd, f"编译 {stub_type} stubs") is None:
            return False

    print(f"  ✅ 编译完成")
    return True


def step5_link_bc(sample):
    """步骤5: 链接 BC 文件"""
    print(f"\n[5/7] 链接 BC 文件: {sample['name']}")

    sample_dir = OUTPUT_DIR / sample["id"]
    target_bc = sample["target_bc"]
    harness_bc = sample_dir / "harness.bc"

    for stub_type in ["baseline", "summary"]:
        stub_bc = sample_dir / f"{stub_type}_stubs.bc"
        linked_bc = sample_dir / f"linked_{stub_type}.bc"

        cmd = [
            LLVM_LINK,
            str(harness_bc),
            target_bc,
            str(stub_bc),
            "-o", str(linked_bc)
        ]

        if run_cmd(cmd, f"链接 {stub_type} BC") is None:
            return False

    print(f"  ✅ BC 文件链接完成")
    return True


def step6_run_klee(sample, timeout_sec=30):
    """步骤6: 运行 KLEE"""
    print(f"\n[6/7] 运行 KLEE: {sample['name']}")

    sample_dir = OUTPUT_DIR / sample["id"]

    for stub_type in ["baseline", "summary"]:
        linked_bc = sample_dir / f"linked_{stub_type}.bc"
        klee_out = sample_dir / f"klee_out_{stub_type}"

        # 删除旧输出
        if klee_out.exists():
            subprocess.run(["rm", "-rf", str(klee_out)], check=False)

        cmd = [
            KLEE,
            f"--output-dir={klee_out}",
            "--libc=uclibc",
            "--posix-runtime",
            f"--max-time={timeout_sec}",
            "--only-output-states-covering-new",
            "--search=dfs",
            str(linked_bc)
        ]

        if run_cmd(cmd, f"运行 KLEE ({stub_type})", timeout=timeout_sec + 10) is None:
            print(f"  ⚠️  KLEE 运行出错，但继续...")

    print(f"  ✅ KLEE 运行完成")
    return True


def step7_collect_stats(sample):
    """步骤7: 收集统计信息"""
    print(f"\n[7/7] 收集统计: {sample['name']}")

    sample_dir = OUTPUT_DIR / sample["id"]
    stats = {"sample": sample["name"]}

    for stub_type in ["baseline", "summary"]:
        klee_out = sample_dir / f"klee_out_{stub_type}"

        if not klee_out.exists():
            stats[stub_type] = {"error": "KLEE输出目录不存在"}
            continue

        # 运行 klee-stats
        cmd = [KLEE_STATS, str(klee_out)]
        output = run_cmd(cmd, f"收集 {stub_type} 统计")

        if output:
            # 解析 klee-stats 输出
            lines = output.strip().split('\n')
            if len(lines) >= 2:
                headers = lines[0].split('|')
                values = lines[1].split('|')

                stats[stub_type] = {
                    "Instrs": values[2].strip() if len(values) > 2 else "N/A",
                    "Time": values[3].strip() if len(values) > 3 else "N/A",
                    "ICov": values[4].strip() if len(values) > 4 else "N/A",
                    "BCov": values[5].strip() if len(values) > 5 else "N/A",
                    "Tests": values[7].strip() if len(values) > 7 else "N/A",
                }
        else:
            stats[stub_type] = {"error": "klee-stats 执行失败"}

    # 保存统计信息
    stats_file = sample_dir / "stats.json"
    with open(stats_file, 'w') as f:
        json.dump(stats, f, indent=2)

    print(f"  ✅ 统计收集完成: {stats_file}")
    return stats


def main():
    """主测试流程"""
    print("=" * 60)
    print("KLEE 批量测试 - Baseline vs Summary 对比")
    print("=" * 60)

    all_stats = []

    for i, sample in enumerate(SAMPLES, 1):
        print(f"\n\n{'=' * 60}")
        print(f"测试样本 {i}/4: {sample['name']} ({sample['id']})")
        print(f"{'=' * 60}")

        # 执行测试流程
        if not step1_analyze_sample(sample):
            print(f"❌ 样本 {sample['name']} 分析失败，跳过")
            continue

        if not step2_generate_stubs(sample):
            print(f"❌ 样本 {sample['name']} stub生成失败，跳过")
            continue

        if not step3_generate_harness(sample):
            print(f"❌ 样本 {sample['name']} harness生成失败，跳过")
            continue

        if not step4_compile_stubs(sample):
            print(f"❌ 样本 {sample['name']} 编译失败，跳过")
            continue

        if not step5_link_bc(sample):
            print(f"❌ 样本 {sample['name']} BC链接失败，跳过")
            continue

        if not step6_run_klee(sample, timeout_sec=30):
            print(f"❌ 样本 {sample['name']} KLEE运行失败，跳过")
            continue

        stats = step7_collect_stats(sample)
        all_stats.append(stats)

        print(f"\n✅ 样本 {sample['name']} 测试完成！")

    # 汇总报告
    print(f"\n\n{'=' * 60}")
    print("测试汇总报告")
    print(f"{'=' * 60}\n")

    for stats in all_stats:
        print(f"\n【{stats['sample']}】")
        if 'baseline' in stats and 'summary' in stats:
            baseline = stats['baseline']
            summary = stats['summary']

            print(f"  Baseline:")
            print(f"    - 指令数: {baseline.get('Instrs', 'N/A')}")
            print(f"    - 覆盖率: {baseline.get('ICov', 'N/A')}")
            print(f"    - 测试用例: {baseline.get('Tests', 'N/A')}")

            print(f"  Summary:")
            print(f"    - 指令数: {summary.get('Instrs', 'N/A')}")
            print(f"    - 覆盖率: {summary.get('ICov', 'N/A')}")
            print(f"    - 测试用例: {summary.get('Tests', 'N/A')}")

    # 保存汇总结果
    summary_file = OUTPUT_DIR / "test_summary.json"
    with open(summary_file, 'w') as f:
        json.dump(all_stats, f, indent=2)

    print(f"\n\n✅ 所有测试完成！")
    print(f"📊 详细结果保存在: {OUTPUT_DIR}")
    print(f"📊 汇总报告: {summary_file}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n⚠️  用户中断测试")
        sys.exit(1)
    except Exception as e:
        print(f"\n\n❌ 测试出错: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
