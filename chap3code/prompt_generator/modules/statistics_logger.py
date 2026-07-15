"""
统计数据记录器

负责提取KLEE分析各步骤的效果指标并保存到CSV文件
"""

import csv
import os
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional


class StatisticsLogger:
    """统计数据记录器"""

    def __init__(self, csv_path: str):
        """
        初始化统计记录器

        Args:
            csv_path: CSV文件保存路径
        """
        self.csv_path = Path(csv_path)
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)

        # CSV字段定义
        self.fields = [
            # 基础信息 (6列)
            'sample_name', 'sample_id', 'func_name', 'func_id',
            'processing_timestamp', 'total_time_sec',

            # Step 0 - 数据提取基础指标 (3列)
            'tests_count', 'total_queries', 'total_instructions',

            # Step 1 - 目标函数过滤效果 (4列)
            'original_nodes', 'filtered_nodes', 'overhead_removed_percent', 'step1_time_sec',

            # Step 2 - 冗余消除效果 (7列)
            'original_constraints', 'cleaned_constraints', 'reduction_percent',
            'tautologies_removed', 'contradictions_removed', 'implied_removed', 'step2_time_sec',

            # Step 3 - 约束简化效果 (5列)
            'complexity_before', 'complexity_after', 'complexity_reduction_percent',
            'patterns_found', 'step3_time_sec',

            # Step 4 - 路径语义效果 (5列)
            'max_risk_score', 'avg_coverage_score', 'avg_risk_score',
            'key_branches_count', 'step4_time_sec',

            # Step 5 - 自然语言化效果 (4列)
            'language', 'constraints_translated', 'named_expressions_count', 'step5_time_sec',

            # 提示词生成 (5列)
            'prompts_generated', 'total_prompt_size_kb',
            'prompt_step01_size_kb', 'prompt_step23_size_kb',
            'prompt_step4_size_kb', 'prompt_step5_size_kb'
        ]

        # 如果文件不存在，写入表头
        if not self.csv_path.exists():
            self._write_header()

    def _write_header(self):
        """写入CSV表头"""
        with open(self.csv_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=self.fields)
            writer.writeheader()

    def extract_statistics(
        self,
        sample_name: str,
        sample_id: str,
        func_name: str,
        func_id: str,
        step_results: Dict[str, Any],
        prompt_files: Dict[str, str],
        total_time: float
    ) -> Dict[str, Any]:
        """
        从处理结果中提取统计数据

        Args:
            sample_name: 样本名称
            sample_id: 样本ID
            func_name: 函数名
            func_id: 函数ID
            step_results: 各步骤的处理结果
            prompt_files: 生成的提示词文件路径
            total_time: 总处理时间（秒）

        Returns:
            统计数据字典
        """
        stats = {
            # 基础信息
            'sample_name': sample_name,
            'sample_id': sample_id,
            'func_name': func_name,
            'func_id': func_id,
            'processing_timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'total_time_sec': round(total_time, 2),
        }

        # Step 0 - 提取的数据
        step0 = step_results.get('step0', {})
        metadata = step0.get('metadata', {})
        statistics = metadata.get('statistics', {})

        stats['tests_count'] = len(step0.get('test_cases', []))
        stats['total_queries'] = statistics.get('total_queries', 0)
        stats['total_instructions'] = statistics.get('total_instructions', 0)

        # Step 1 - 过滤统计
        step1 = step_results.get('step1', {})
        filter_summary = step1.get('filter_summary', {})

        stats['original_nodes'] = filter_summary.get('original_nodes', 0)
        stats['filtered_nodes'] = filter_summary.get('filtered_nodes', 0)
        stats['overhead_removed_percent'] = round(
            filter_summary.get('runtime_overhead_removed', 0), 2
        )
        stats['step1_time_sec'] = round(step_results.get('step1_time', 0), 2)

        # Step 2 - 冗余消除统计（汇总所有test cases）
        step2 = step_results.get('step2', {})
        total_original = 0
        total_cleaned = 0
        total_tautologies = 0
        total_contradictions = 0
        total_implied = 0

        for tc in step2.get('test_cases', []):
            cleanup = tc.get('cleanup_summary', {})
            total_original += cleanup.get('original_count', 0)
            total_cleaned += cleanup.get('cleaned_count', 0)
            total_tautologies += cleanup.get('removed_tautologies', 0)
            total_contradictions += cleanup.get('removed_contradictions', 0)
            total_implied += cleanup.get('removed_implied', 0)

        reduction_pct = 0
        if total_original > 0:
            reduction_pct = 100 * (total_original - total_cleaned) / total_original

        stats['original_constraints'] = total_original
        stats['cleaned_constraints'] = total_cleaned
        stats['reduction_percent'] = round(reduction_pct, 2)
        stats['tautologies_removed'] = total_tautologies
        stats['contradictions_removed'] = total_contradictions
        stats['implied_removed'] = total_implied
        stats['step2_time_sec'] = round(step_results.get('step2_time', 0), 2)

        # Step 3 - 简化统计
        step3 = step_results.get('step3', {})
        simp_summary = step3.get('simplification_summary', {})

        stats['complexity_before'] = simp_summary.get('total_complexity_before', 0)
        stats['complexity_after'] = simp_summary.get('total_complexity_after', 0)
        stats['complexity_reduction_percent'] = round(
            simp_summary.get('complexity_reduction_percent', 0), 2
        )
        stats['patterns_found'] = simp_summary.get('total_patterns_found', 0)
        stats['step3_time_sec'] = round(step_results.get('step3_time', 0), 2)

        # Step 4 - 路径语义统计
        step4 = step_results.get('step4', {})
        path_summary = step4.get('path_semantics_summary', {})

        # 计算平均风险分数和覆盖分数
        execution_paths = step4.get('execution_paths', [])
        total_risk = 0
        total_coverage = 0
        total_branches = 0

        for ep in execution_paths:
            total_risk += ep.get('risk_score', 0)
            total_coverage += ep.get('coverage_score', 0)
            total_branches += len(ep.get('key_branches', []))

        num_paths = len(execution_paths) if execution_paths else 1

        stats['max_risk_score'] = path_summary.get('top_risk_score', 0)
        stats['avg_coverage_score'] = round(total_coverage / num_paths, 2) if num_paths > 0 else 0
        stats['avg_risk_score'] = round(total_risk / num_paths, 2) if num_paths > 0 else 0
        stats['key_branches_count'] = total_branches
        stats['step4_time_sec'] = round(step_results.get('step4_time', 0), 2)

        # Step 5 - 自然语言化统计
        step5 = step_results.get('step5', {})
        nl_summary = step5.get('nl_summary', {})

        stats['language'] = nl_summary.get('language', 'cn')
        stats['constraints_translated'] = nl_summary.get('total_constraints', 0)
        stats['named_expressions_count'] = nl_summary.get('total_variables', 0)
        stats['step5_time_sec'] = round(step_results.get('step5_time', 0), 2)

        # 提示词生成统计
        prompts_count = 0
        total_size = 0

        for version in ['step01', 'step23', 'step4', 'step5']:
            file_path = prompt_files.get(version)
            if file_path and os.path.exists(file_path):
                size_kb = os.path.getsize(file_path) / 1024
                stats[f'prompt_{version}_size_kb'] = round(size_kb, 2)
                total_size += size_kb
                prompts_count += 1
            else:
                stats[f'prompt_{version}_size_kb'] = 0

        stats['prompts_generated'] = prompts_count
        stats['total_prompt_size_kb'] = round(total_size, 2)

        return stats

    def append_record(self, stats: Dict[str, Any]):
        """
        追加一条统计记录

        Args:
            stats: 统计数据字典
        """
        with open(self.csv_path, 'a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=self.fields)
            writer.writerow(stats)

    def log_sample(
        self,
        sample_name: str,
        sample_id: str,
        func_name: str,
        func_id: str,
        step_results: Dict[str, Any],
        prompt_files: Dict[str, str],
        total_time: float
    ):
        """
        记录单个样本的统计数据

        Args:
            sample_name: 样本名称
            sample_id: 样本ID
            func_name: 函数名
            func_id: 函数ID
            step_results: 各步骤的处理结果
            prompt_files: 生成的提示词文件路径
            total_time: 总处理时间（秒）
        """
        stats = self.extract_statistics(
            sample_name, sample_id, func_name, func_id,
            step_results, prompt_files, total_time
        )
        self.append_record(stats)
