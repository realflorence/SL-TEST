"""
报告生成模块

负责生成各类JSON报告：
- stub_requirements.json：单样本stub需求清单
- summary_<dataset>.json：批量分析汇总报告
- global_stub_requirements.json：全局stub清单
"""

import json
from pathlib import Path
from datetime import datetime
from typing import List, Dict


def generate_stub_report(
    sample_id: str,
    classified_symbols: Dict[str, List[str]],
    output_path: str
) -> None:
    """生成单样本stub需求报告

    Args:
        sample_id: 样本ID
        classified_symbols: 分类后的符号字典
        output_path: 输出JSON文件路径
    """
    total_undefined = sum(len(v) for v in classified_symbols.values())

    report = {
        "sample_id": sample_id,
        "timestamp": datetime.now().isoformat(),
        "statistics": {
            "total_undefined": total_undefined,
            "libc": len(classified_symbols["libc"]),
            "third_party": len(classified_symbols["third_party"]),
            "project_internal": len(classified_symbols["project_internal"]),
            "ignored": len(classified_symbols["ignored"])
        },
        "symbols": classified_symbols
    }

    with open(output_path, 'w') as f:
        json.dump(report, f, indent=2)


def generate_summary_report(
    output_dir: str,
    results: List[tuple],
    summary_path: str
) -> None:
    """生成批量分析汇总报告

    Args:
        output_dir: 输出目录
        results: [(sample_id, success, error_msg), ...] 列表
        summary_path: 汇总报告输出路径
    """
    total_samples = len(results)
    success_samples = sum(1 for _, success, _ in results if success)
    failed_samples = total_samples - success_samples

    # 收集各样本的符号统计
    sample_stats = []

    for sample_id, success, error_msg in results:
        if not success:
            sample_stats.append({
                "sample_id": sample_id,
                "status": "failed",
                "error": error_msg
            })
            continue

        # 读取样本的stub_requirements.json
        json_path = Path(output_dir) / sample_id / "stub_requirements.json"

        if not json_path.exists():
            sample_stats.append({
                "sample_id": sample_id,
                "status": "failed",
                "error": "JSON文件不存在"
            })
            continue

        with open(json_path, 'r') as f:
            data = json.load(f)

        sample_stats.append({
            "sample_id": sample_id,
            "status": "success",
            "statistics": data["statistics"]
        })

    # 计算全局统计（累加）
    global_stats = {
        "total_libc": 0,
        "total_third_party": 0,
        "total_project_internal": 0,
        "total_ignored": 0
    }

    for stat in sample_stats:
        if stat["status"] == "success":
            s = stat["statistics"]
            global_stats["total_libc"] += s["libc"]
            global_stats["total_third_party"] += s["third_party"]
            global_stats["total_project_internal"] += s["project_internal"]
            global_stats["total_ignored"] += s["ignored"]

    # 生成汇总报告
    summary = {
        "timestamp": datetime.now().isoformat(),
        "dataset_summary": {
            "total_samples": total_samples,
            "success_samples": success_samples,
            "failed_samples": failed_samples,
            "success_rate": f"{success_samples/total_samples*100:.2f}%" if total_samples > 0 else "0.00%"
        },
        "global_statistics": global_stats,
        "sample_details": sample_stats
    }

    with open(summary_path, 'w') as f:
        json.dump(summary, f, indent=2)

    # 打印汇总信息
    print(f"\n数据集统计:")
    print(f"  总样本数: {total_samples}")
    print(f"  成功: {success_samples}")
    print(f"  失败: {failed_samples}")
    print(f"  成功率: {success_samples/total_samples*100:.2f}%" if total_samples > 0 else "0.00%")
    print(f"\n全局符号统计（累加）:")
    print(f"  libc: {global_stats['total_libc']}")
    print(f"  third_party: {global_stats['total_third_party']}")
    print(f"  project_internal: {global_stats['total_project_internal']}")
    print(f"  ignored: {global_stats['total_ignored']}")


def generate_global_stub_report(
    dataset_type: str,
    output_dir: str,
    results: List[tuple],
    output_path: str
) -> None:
    """生成全局stub需求清单（去重后的符号集合）

    Args:
        dataset_type: 数据集类型（openssl/ffmpeg）
        output_dir: 分析输出目录
        results: [(sample_id, success, error_msg), ...] 列表
        output_path: 全局清单输出路径
    """
    # 使用集合收集全局符号（自动去重）
    global_symbols = {
        "libc": set(),
        "third_party": set(),
        "project_internal": set(),
        "ignored": set()
    }

    success_count = 0

    # 遍历所有成功的样本，收集符号
    for sample_id, success, _ in results:
        if not success:
            continue

        json_path = Path(output_dir) / sample_id / "stub_requirements.json"
        if not json_path.exists():
            continue

        with open(json_path, 'r') as f:
            data = json.load(f)

        # 合并符号到全局集合
        for category in global_symbols:
            if category in data["symbols"]:
                global_symbols[category].update(data["symbols"][category])

        success_count += 1

    # 转换为排序后的列表（保证可重复性）
    global_symbols_list = {
        category: sorted(list(symbols))
        for category, symbols in global_symbols.items()
    }

    # 生成全局清单
    global_report = {
        "dataset": dataset_type,
        "timestamp": datetime.now().isoformat(),
        "total_samples": len(results),
        "success_samples": success_count,
        "symbols": global_symbols_list
    }

    with open(output_path, 'w') as f:
        json.dump(global_report, f, indent=2)

    # 打印统计信息
    print(f"\n全局stub清单统计（去重后）:")
    print(f"  libc: {len(global_symbols_list['libc'])} 个唯一符号")
    print(f"  third_party: {len(global_symbols_list['third_party'])} 个唯一符号")
    print(f"  project_internal: {len(global_symbols_list['project_internal'])} 个唯一符号")
    print(f"  ignored: {len(global_symbols_list['ignored'])} 个唯一符号")
    print(f"\n✓ 全局stub清单生成: {output_path}")
