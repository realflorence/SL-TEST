#!/usr/bin/env python3

import sys
import argparse
from pathlib import Path

from core.batch_processor import BatchProcessor


def main():
    """主函数：CLI入口"""
    parser = argparse.ArgumentParser(
        description="Stub需求自动分析工具 - 批量分析"
    )

    parser.add_argument(
        "--dataset-dir",
        required=True,
        help="数据集根目录 (例: /home/data/datasets/OPENSSL_DATA)"
    )

    parser.add_argument(
        "--dataset-type",
        default="openssl",
        choices=["openssl", "ffmpeg"],
        help="数据集类型 (默认: openssl)"
    )

    parser.add_argument(
        "--output-dir",
        default="/home/exp2zsm/stub_analyzer/analysis_output",
        help="输出目录 (默认: ./analysis_output)"
    )

    parser.add_argument(
        "--config-dir",
        default="/home/exp2zsm/stub_analyzer/config",
        help="配置文件目录 (默认: ./config)"
    )

    parser.add_argument(
        "--parallel",
        type=int,
        default=1,
        help="并行处理数量 (默认: 1，串行处理)"
    )

    parser.add_argument(
        "--sample-list",
        type=str,
        help="样本列表文件（每行一个样本ID，可选）"
    )

    parser.add_argument(
        "--limit",
        type=int,
        help="限制处理的样本数量（可选，用于测试）"
    )

    args = parser.parse_args()

    print("="*60)
    print("Stub需求批量分析工具")
    print("="*60)
    print(f"数据集: {args.dataset_dir}")
    print(f"类型: {args.dataset_type}")
    print(f"输出: {args.output_dir}")
    print(f"并行度: {args.parallel}")
    print("="*60 + "\n")

    # 创建批处理器
    processor = BatchProcessor(args.config_dir, args.output_dir)

    # 1. 查找样本
    print("正在扫描样本...")

    if args.sample_list:
        # 从文件读取样本列表
        with open(args.sample_list, 'r') as f:
            sample_ids = [line.strip() for line in f if line.strip()]

        samples = []
        for sample_id in sample_ids:
            sample_dir = Path(args.dataset_dir) / sample_id
            if sample_dir.exists():
                samples.append((sample_id, str(sample_dir)))
            else:
                print(f"警告: 样本不存在 {sample_id}")
    else:
        # 自动扫描所有样本
        samples = processor.find_samples(args.dataset_dir)

    if args.limit:
        samples = samples[:args.limit]

    print(f"找到 {len(samples)} 个样本\n")

    if not samples:
        print("错误: 未找到任何样本")
        sys.exit(1)

    # 2. 批量处理
    if args.parallel <= 1:
        results = processor.process_serial(samples)
    else:
        results = processor.process_parallel(samples, args.parallel)

    # 3. 生成报告
    processor.generate_reports(results, args.dataset_type)

    print(f"\n{'='*60}")
    print("批量分析完成!")
    print(f"{'='*60}\n")

    sys.exit(0)


if __name__ == "__main__":
    main()
