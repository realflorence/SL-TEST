#!/usr/bin/env python3
# -*- coding: utf-8 -*-


import json
import logging
import argparse
from pathlib import Path
from typing import List
from concurrent.futures import ProcessPoolExecutor, as_completed

from .label_generator import LabelGenerator, FunctionLabel

logger = logging.getLogger(__name__)


class BatchLabelGenerator:
    """批量标注生成器"""
    
    def __init__(self, dataset_path: str, include_code: bool = True):
        """
        初始化批量标注生成器
        
        Args:
            dataset_path: 数据集路径
            include_code: 是否在标注中包含函数代码（默认True）
        """
        self.dataset_path = Path(dataset_path)
        self.include_code = include_code
        self.logger = logging.getLogger(__name__)
        
        if not self.dataset_path.exists():
            raise FileNotFoundError(f"数据集不存在: {dataset_path}")
    
    def find_all_samples(self) -> List[Path]:
        """
        查找数据集中的所有样本目录
        
        Returns:
            样本目录路径列表
        """
        samples = []
        
        # 查找所有包含manifest.sarif的目录
        for item in self.dataset_path.iterdir():
            if item.is_dir():
                sarif_file = item / 'manifest.sarif'
                if sarif_file.exists():
                    samples.append(item)
        
        self.logger.info(f"找到 {len(samples)} 个样本")
        return sorted(samples)
    
    def process_single_sample(self, sample_dir: Path) -> List[FunctionLabel]:
        """
        处理单个样本
        
        Args:
            sample_dir: 样本目录
            
        Returns:
            函数标注列表
        """
        try:
            generator = LabelGenerator(include_code=self.include_code)
            labels = generator.generate_labels_for_sample(str(sample_dir))
            return labels
        except Exception as e:
            self.logger.error(f"处理样本 {sample_dir.name} 失败: {e}")
            return []
    
    def process_all_samples(
        self,
        max_samples: int = None,
        parallel: int = 1
    ) -> List[FunctionLabel]:
        """
        批量处理所有样本
        
        Args:
            max_samples: 最大处理样本数（用于测试）
            parallel: 并行进程数
            
        Returns:
            所有函数标注列表
        """
        samples = self.find_all_samples()
        
        if max_samples:
            samples = samples[:max_samples]
            self.logger.info(f"限制处理前 {max_samples} 个样本")
        
        all_labels = []
        
        if parallel > 1:
            # 并行处理
            self.logger.info(f"使用 {parallel} 个进程并行处理")
            with ProcessPoolExecutor(max_workers=parallel) as executor:
                futures = {
                    executor.submit(self.process_single_sample, sample): sample
                    for sample in samples
                }
                
                completed = 0
                total = len(samples)
                for future in as_completed(futures):
                    sample = futures[future]
                    try:
                        labels = future.result()
                        all_labels.extend(labels)
                        completed += 1
                        self.logger.info(f"进度: {completed}/{total} ({completed/total*100:.1f}%)")
                    except Exception as e:
                        self.logger.error(f"样本 {sample.name} 处理异常: {e}")
                        completed += 1
        else:
            # 串行处理
            self.logger.info("串行处理样本")
            total = len(samples)
            for i, sample in enumerate(samples, 1):
                labels = self.process_single_sample(sample)
                all_labels.extend(labels)
                self.logger.info(f"进度: {i}/{total} ({i/total*100:.1f}%) - {sample.name}")
        
        self.logger.info(f"总共生成 {len(all_labels)} 个函数标注")
        return all_labels
    
    def save_combined_labels(
        self,
        labels: List[FunctionLabel],
        output_json: str,
        output_csv: str = None
    ):
        """
        保存合并的标注文件
        
        Args:
            labels: 所有函数标注
            output_json: JSON输出文件
            output_csv: CSV输出文件（可选）
        """
        generator = LabelGenerator(include_code=self.include_code)
        
        # 保存JSON（包含代码）
        generator.save_labels_json(labels, output_json, "OPENSSL_DATA", include_code=self.include_code)
        
        # 保存CSV（不包含代码，因为CSV不适合存储大文本）
        if output_csv:
            generator.save_labels_csv(labels, output_csv)
        
        # 打印统计信息
        self._print_statistics(labels)
    
    def _print_statistics(self, labels: List[FunctionLabel]):
        """打印统计信息"""
        total = len(labels)
        vulnerable = sum(1 for l in labels if l.has_vulnerability)
        
        # 按样本统计
        samples = set(l.sample_id for l in labels)
        
        # 按CWE类型统计
        cwe_counts = {}
        for label in labels:
            if label.has_vulnerability and label.vulnerability:
                cwe_id = label.vulnerability['cwe_id']
                cwe_counts[cwe_id] = cwe_counts.get(cwe_id, 0) + 1
        
        print("\n" + "="*60)
        print("批量标注统计")
        print("="*60)
        print(f"总样本数: {len(samples)}")
        print(f"总函数数: {total}")
        print(f"有漏洞函数: {vulnerable} ({vulnerable/total*100:.1f}%)")
        print(f"无漏洞函数: {total - vulnerable} ({(total-vulnerable)/total*100:.1f}%)")
        
        if cwe_counts:
            print(f"\nCWE类型分布:")
            for cwe_id, count in sorted(cwe_counts.items(), key=lambda x: x[1], reverse=True):
                print(f"  {cwe_id}: {count} 个函数")
        
        print("="*60)


def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='批量生成函数级别标注文件')
    parser.add_argument(
        '--dataset',
        required=True,
        help='数据集路径（如 datasets/OPENSSL_DATA）'
    )
    parser.add_argument(
        '--output-json',
        required=True,
        help='输出JSON文件路径'
    )
    parser.add_argument(
        '--output-csv',
        help='输出CSV文件路径（可选）'
    )
    parser.add_argument(
        '--max-samples',
        type=int,
        help='最大处理样本数（用于测试）'
    )
    parser.add_argument(
        '--parallel',
        type=int,
        default=1,
        help='并行进程数（默认为1，串行处理）'
    )
    parser.add_argument(
        '--include-code',
        action='store_true',
        default=True,
        help='在标注中包含函数代码（默认True）'
    )
    parser.add_argument(
        '--no-code',
        action='store_true',
        help='不包含函数代码（覆盖--include-code）'
    )
    
    args = parser.parse_args()
    
    # 确定是否包含代码
    include_code = args.include_code and not args.no_code
    
    # 配置日志
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s [%(levelname)s] [%(name)s] %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    # 创建批量生成器
    batch_generator = BatchLabelGenerator(args.dataset, include_code=include_code)
    
    # 处理所有样本
    all_labels = batch_generator.process_all_samples(
        max_samples=args.max_samples,
        parallel=args.parallel
    )
    
    if not all_labels:
        logger.error("未生成任何标注")
        return 1
    
    # 保存结果
    batch_generator.save_combined_labels(
        all_labels,
        args.output_json,
        args.output_csv
    )
    
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main())
