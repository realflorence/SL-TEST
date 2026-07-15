#!/usr/bin/env python3
"""
批量生成KLEE分析提示词
处理KLEE样本，为每个样本生成6个版本的提示词文件（v0-v5消融实验）
"""

import sys
import json
import logging
import argparse
import time
import multiprocessing as mp
from pathlib import Path
from typing import List, Dict, Any
from dataclasses import dataclass, asdict
import yaml

# 添加modules到路径
sys.path.insert(0, str(Path(__file__).parent))

from modules.sample_parser import SampleParser
from modules.klee_processor import KLEEProcessor
from modules.source_matcher import SourceMatcher
from modules.prompt_builder import PromptBuilder
from modules.statistics_logger import StatisticsLogger


@dataclass
class ProcessingResult:
    """单个样本的处理结果"""
    sample_name: str
    sample_id: str
    func_name: str
    func_id: str = None
    status: str = 'pending'  # 'success', 'failed', 'skipped'
    error_message: str = None
    prompts_generated: int = 0
    processing_time: float = 0.0


def setup_logging(config: dict):
    """设置日志"""
    log_config = config.get('logging', {})
    log_level = getattr(logging, log_config.get('level', 'INFO'))
    log_format = log_config.get('format', '%(asctime)s - %(levelname)s - %(message)s')

    # 配置root logger
    logging.basicConfig(
        level=log_level,
        format=log_format,
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_config.get('file', 'logs/main.log'), encoding='utf-8')
        ]
    )

    return logging.getLogger(__name__)


def load_progress(progress_file: Path) -> dict:
    """加载进度"""
    if progress_file.exists():
        with open(progress_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {'completed': []}


def save_progress(progress: dict, progress_file: Path):
    """保存进度"""
    with open(progress_file, 'w', encoding='utf-8') as f:
        json.dump(progress, f, indent=2, ensure_ascii=False)


class PromptGeneratorPipeline:
    """提示词生成主控Pipeline"""

    def __init__(self, config_path: str = "config.yaml"):
        # 加载配置
        with open(config_path, 'r', encoding='utf-8') as f:
            self.config = yaml.safe_load(f)

        # 初始化日志
        self.logger = setup_logging(self.config)

        # 初始化组件
        self.sample_parser = SampleParser(self.config)
        self.klee_processor = KLEEProcessor(self.config)
        self.source_matcher = SourceMatcher(self.config)
        self.prompt_builder = PromptBuilder(self.config)

        # 初始化统计记录器
        statistics_file = self.config['paths'].get('statistics_file', 'statistics.csv')
        self.statistics_logger = StatisticsLogger(statistics_file)

        # 加载进度
        self.progress_file = Path('progress.json')
        self.progress = load_progress(self.progress_file)

        self.logger.info("="*70)
        self.logger.info("批量生成KLEE分析提示词 - Pipeline初始化完成")
        self.logger.info("="*70)

    def discover_samples(self) -> List[Dict[str, Any]]:
        """发现所有KLEE样本"""
        klee_dir = Path(self.config['paths']['klee_results'])
        samples = []

        for sample_dir in sorted(klee_dir.iterdir()):
            if not sample_dir.is_dir():
                continue

            # 解析样本名称：{sample_id}_{func_name}
            sample_info = self.sample_parser.parse_sample_name(sample_dir.name)
            if sample_info:
                sample_info['klee_path'] = sample_dir
                samples.append(sample_info)

        self.logger.info(f"发现 {len(samples)} 个KLEE样本")
        return samples

    def is_sample_completed(self, sample_name: str) -> bool:
        """检查样本是否已完成"""
        return sample_name in self.progress.get('completed', [])

    def process_sample(self, sample_info: Dict[str, Any]) -> ProcessingResult:
        """处理单个样本"""
        start_time = time.time()

        sample_name = sample_info['sample_name']
        sample_id = sample_info['sample_id']
        func_name = sample_info['func_name']

        # 简化输出：只显示正在处理的样本名称
        self.logger.info(f"[{sample_name}] 开始处理...")

        # 用于统计记录的数据
        step_results = {}
        prompt_files = {}
        func_id = None

        try:
            # 1. 检查是否已处理（断点续跑）
            if self.config['processing']['skip_existing']:
                if self.is_sample_completed(sample_name):
                    self.logger.info(f"[{sample_name}] 已完成，跳过")
                    return ProcessingResult(
                        sample_name=sample_name,
                        sample_id=sample_id,
                        func_name=func_name,
                        status='skipped'
                    )

            # 2. 匹配源代码
            source_info = self.source_matcher.find_source_code(sample_id, func_name)
            if not source_info:
                raise ValueError(f"无法找到函数源代码")

            func_id = source_info['func_id']
            source_code = source_info['source_code']
            line_mapping = source_info['meta'].get('line_mapping')

            # 3. 运行KLEE分析Pipeline（Step 0-5）
            klee_outputs = self.klee_processor.run_pipeline(
                sample_info['klee_path'],
                target_function=func_name,
                sample_name=sample_name
            )

            # 收集各步骤的结果和时间
            step_results = {
                'step0': klee_outputs.get('extracted_data', {}),
                'step1': klee_outputs.get('filtered_data', {}),
                'step2': klee_outputs.get('constraints_cleaned', {}),
                'step3': klee_outputs.get('constraints_simplified', {}),
                'step4': klee_outputs.get('path_semantics', {}),
                'step5': klee_outputs.get('constraints_nl', {}),
                'step1_time': klee_outputs.get('step1_time', 0),
                'step2_time': klee_outputs.get('step2_time', 0),
                'step3_time': klee_outputs.get('step3_time', 0),
                'step4_time': klee_outputs.get('step4_time', 0),
                'step5_time': klee_outputs.get('step5_time', 0),
            }

            # 4. 生成6个版本的提示词
            output_dir = Path(self.config['paths']['output_base']) / sample_id / 'funcs' / func_id
            output_dir.mkdir(parents=True, exist_ok=True)

            prompts_generated = 0

            # 构建补充信息：从filtered_data提取test_case级别的symbolic_objects和error_info
            # 后续步骤的test_cases丢失了这些字段，需要补回
            tc_extra = {}
            if 'filtered_data' in klee_outputs:
                for tc in klee_outputs['filtered_data'].get('test_cases', []):
                    tid = tc.get('test_id')
                    if tid:
                        tc_extra[tid] = {
                            'symbolic_objects': tc.get('symbolic_objects', []),
                            'error_info': tc.get('error_info'),
                        }

            def _enrich(klee_data):
                """将filtered_data中的symbolic_objects/error_info补充到后续步骤的test_cases中"""
                if not tc_extra or 'test_cases' not in klee_data:
                    return klee_data
                for tc in klee_data['test_cases']:
                    tid = tc.get('test_id')
                    if tid in tc_extra:
                        if 'symbolic_objects' not in tc:
                            tc['symbolic_objects'] = tc_extra[tid]['symbolic_objects']
                        if 'error_info' not in tc:
                            tc['error_info'] = tc_extra[tid]['error_info']
                return klee_data

            # 版本 → KLEE数据键的映射
            VERSION_DATA_MAP = {
                'v0_baseline': None,
                'v1_basic': 'filtered_data',
                'v2_constraints': 'constraints_simplified',
                'v3_paths': 'path_semantics',
                'v4_full': 'constraints_nl',
                'v5_comprehensive': 'constraints_nl',
            }

            for version_key, data_key in VERSION_DATA_MAP.items():
                config_entry = self.config['prompts'].get(version_key)
                if not config_entry:
                    continue

                if data_key is None:
                    klee_data = {}
                elif data_key in klee_outputs:
                    klee_data = _enrich(klee_outputs[data_key])
                else:
                    continue

                prompt = self.prompt_builder.build_prompt(
                    version=version_key,
                    source_code=source_code,
                    klee_data=klee_data,
                    config=config_entry,
                    line_mapping=line_mapping
                )
                out_path = output_dir / f'prompt_{version_key}.txt'
                out_path.write_text(prompt, encoding='utf-8')
                prompt_files[version_key] = str(out_path)
                prompts_generated += 1

            processing_time = time.time() - start_time

            # 记录统计数据到CSV
            self.statistics_logger.log_sample(
                sample_name=sample_name,
                sample_id=sample_id,
                func_name=func_name,
                func_id=func_id,
                step_results=step_results,
                prompt_files=prompt_files,
                total_time=processing_time
            )

            # 简化输出：只显示成功信息
            self.logger.info(f"[{sample_name}] ✅ 完成 ({prompts_generated}个提示词, {processing_time:.1f}s)")

            return ProcessingResult(
                sample_name=sample_name,
                sample_id=sample_id,
                func_name=func_name,
                func_id=func_id,
                status='success',
                prompts_generated=prompts_generated,
                processing_time=processing_time
            )

        except Exception as e:
            processing_time = time.time() - start_time
            self.logger.error(f"[{sample_name}] ❌ 失败: {e}")

            return ProcessingResult(
                sample_name=sample_name,
                sample_id=sample_id,
                func_name=func_name,
                status='failed',
                error_message=str(e),
                processing_time=processing_time
            )

    def run(self, limit: int = None):
        """运行完整Pipeline"""
        # 发现所有样本
        samples = self.discover_samples()

        # 限制处理数量
        if limit:
            samples = samples[:limit]
            self.logger.info(f"限制处理数量: {limit}")

        self.logger.info(f"开始批量处理 {len(samples)} 个样本\n")

        max_workers = self.config['processing'].get('max_workers', 1)
        results = []
        completed_count = mp.Value('i', 0)
        total = len(samples)

        if max_workers > 1:
            # 多进程：避免Z3 segfault（Z3不支持多线程）
            with mp.Pool(max_workers) as pool:
                for result in pool.imap_unordered(_process_sample_worker,
                        [(self.config, s) for s in samples]):
                    results.append(result)
                    with completed_count.get_lock():
                        completed_count.value += 1
                        print(f"\r进度: {completed_count.value}/{total}", end='', flush=True)
                    if result.status == 'success':
                        self.progress.setdefault('completed', []).append(result.sample_name)
                        save_progress(self.progress, self.progress_file)
        else:
            for sample_info in samples:
                result = self.process_sample(sample_info)
                results.append(result)
                completed_count.value += 1
                print(f"\r进度: {completed_count.value}/{total}", end='', flush=True)
                if result.status == 'success':
                    self.progress.setdefault('completed', []).append(result.sample_name)
                    save_progress(self.progress, self.progress_file)

        print()  # 换行

        # 生成摘要报告
        self._generate_summary(results)

    def _generate_summary(self, results: List[ProcessingResult]):
        """生成处理摘要"""
        total = len(results)
        success = sum(1 for r in results if r.status == 'success')
        failed = sum(1 for r in results if r.status == 'failed')
        skipped = sum(1 for r in results if r.status == 'skipped')

        avg_time = sum(r.processing_time for r in results) / total if total > 0 else 0
        total_prompts = sum(r.prompts_generated for r in results)

        summary = {
            'total_samples': total,
            'success': success,
            'failed': failed,
            'skipped': skipped,
            'success_rate': (success / total * 100) if total > 0 else 0,
            'total_prompts_generated': total_prompts,
            'average_processing_time': round(avg_time, 2),
            'results': [asdict(r) for r in results]
        }

        # 保存JSON摘要
        summary_file = Path('summary.json')
        with open(summary_file, 'w', encoding='utf-8') as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)

        # 保存失败样本
        failed_samples = [r for r in results if r.status == 'failed']
        if failed_samples:
            with open('logs/error_samples.json', 'w', encoding='utf-8') as f:
                json.dump([asdict(r) for r in failed_samples], f, indent=2, ensure_ascii=False)

        # 打印统计信息
        self.logger.info(f"\n{'='*70}")
        self.logger.info(f"批量处理完成")
        self.logger.info(f"{'='*70}")
        self.logger.info(f"总样本数: {total}")
        self.logger.info(f"成功: {success} ({success/total*100:.1f}%)")
        self.logger.info(f"失败: {failed}")
        self.logger.info(f"跳过: {skipped}")
        self.logger.info(f"生成提示词总数: {total_prompts}")
        self.logger.info(f"平均耗时: {avg_time:.2f}s")
        self.logger.info(f"{'='*70}")
        self.logger.info(f"摘要已保存: {summary_file}")


def _process_sample_worker(args):
    """多进程worker：每个子进程独立创建Pipeline实例处理一个样本"""
    config, sample_info = args
    pipeline = PromptGeneratorPipeline.__new__(PromptGeneratorPipeline)
    # 最小化初始化：只创建处理单个样本所需的组件
    pipeline.config = config
    pipeline.logger = logging.getLogger(f"worker-{sample_info['sample_name']}")
    pipeline.sample_parser = SampleParser(config)
    pipeline.klee_processor = KLEEProcessor(config)
    pipeline.source_matcher = SourceMatcher(config)
    pipeline.prompt_builder = PromptBuilder(config)
    statistics_file = config['paths'].get('statistics_file', 'statistics.csv')
    pipeline.statistics_logger = StatisticsLogger(statistics_file)
    pipeline.progress = {'completed': []}
    pipeline.progress_file = Path('progress.json')
    return pipeline.process_sample(sample_info)


def main():
    parser = argparse.ArgumentParser(description='批量生成KLEE分析提示词')
    parser.add_argument('--config', default='config.yaml', help='配置文件路径')
    parser.add_argument('--limit', type=int, default=None, help='限制处理样本数')
    parser.add_argument('--versions', nargs='+', default=None, help='只生成指定版本的提示词，如 v5_comprehensive')
    args = parser.parse_args()

    # 切换到脚本目录
    script_dir = Path(__file__).parent
    import os
    os.chdir(script_dir)

    pipeline = PromptGeneratorPipeline(args.config)
    if args.versions:
        pipeline.config['prompts'] = {
            k: v for k, v in pipeline.config['prompts'].items()
            if k in args.versions
        }
    pipeline.run(limit=args.limit)


if __name__ == '__main__':
    main()
