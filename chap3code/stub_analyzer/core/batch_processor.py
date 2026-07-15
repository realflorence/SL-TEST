

from pathlib import Path
from typing import List
from concurrent.futures import ProcessPoolExecutor, as_completed

from core.analyzer import StubAnalyzer
from utils.reporter import generate_summary_report, generate_global_stub_report


class BatchProcessor:
    """批量处理器"""

    def __init__(self, config_dir: str, output_dir: str):
        """初始化批处理器

        Args:
            config_dir: 配置文件目录
            output_dir: 输出目录
        """
        self.config_dir = config_dir
        self.output_dir = output_dir

    def find_samples(self, dataset_dir: str) -> List[tuple]:
        """查找数据集中的所有样本

        Args:
            dataset_dir: 数据集根目录

        Returns:
            [(sample_id, sample_dir), ...] 列表
        """
        dataset_path = Path(dataset_dir)

        if not dataset_path.exists():
            raise FileNotFoundError(f"数据集目录不存在: {dataset_dir}")

        samples = []

        # 查找所有样本目录（格式：数字-v版本号）
        for item in dataset_path.iterdir():
            if item.is_dir() and '-v' in item.name:
                sample_id = item.name
                sample_dir = str(item)
                samples.append((sample_id, sample_dir))

        samples.sort()  # 按样本ID排序
        return samples

    @staticmethod
    def _analyze_single_sample(args):
        """包装函数，用于并行处理

        Args:
            args: (sample_id, sample_dir, output_dir, config_dir)

        Returns:
            (sample_id, success, error_msg)
        """
        sample_id, sample_dir, output_dir, config_dir = args

        try:
            analyzer = StubAnalyzer(config_dir)
            success = analyzer.analyze_sample(sample_dir, sample_id, output_dir)
            return (sample_id, success, None)
        except Exception as e:
            return (sample_id, False, str(e))

    def process_serial(self, samples: List[tuple]) -> List[tuple]:
        """串行处理样本列表

        Args:
            samples: [(sample_id, sample_dir), ...] 列表

        Returns:
            [(sample_id, success, error_msg), ...] 结果列表
        """
        print("使用串行模式处理...")
        results = []

        for i, (sample_id, sample_dir) in enumerate(samples, 1):
            print(f"\n[{i}/{len(samples)}] 处理样本: {sample_id}")
            result = self._analyze_single_sample(
                (sample_id, sample_dir, self.output_dir, self.config_dir)
            )
            results.append(result)

            # 简单进度提示
            if result[1]:
                print(f"  ✓ 成功")
            else:
                print(f"  ✗ 失败: {result[2]}")

        return results

    def process_parallel(self, samples: List[tuple], workers: int) -> List[tuple]:
        """并行处理样本列表

        Args:
            samples: [(sample_id, sample_dir), ...] 列表
            workers: 并行worker数量

        Returns:
            [(sample_id, success, error_msg), ...] 结果列表
        """
        print(f"使用并行模式处理 (workers={workers})...")
        results = []

        task_args = [
            (sample_id, sample_dir, self.output_dir, self.config_dir)
            for sample_id, sample_dir in samples
        ]

        with ProcessPoolExecutor(max_workers=workers) as executor:
            futures = {
                executor.submit(self._analyze_single_sample, arg): arg[0]
                for arg in task_args
            }

            completed = 0
            for future in as_completed(futures):
                sample_id = futures[future]
                result = future.result()
                results.append(result)

                completed += 1
                print(f"[{completed}/{len(samples)}] {sample_id}: "
                      f"{'✓ 成功' if result[1] else '✗ 失败'}")

        return results

    def generate_reports(
        self,
        results: List[tuple],
        dataset_type: str
    ) -> None:
        """生成汇总报告和全局stub清单

        Args:
            results: 处理结果列表
            dataset_type: 数据集类型（openssl/ffmpeg）
        """
        print("\n" + "="*60)
        print("生成汇总报告...")
        print("="*60 + "\n")

        # 生成汇总统计报告
        summary_path = Path(self.output_dir) / f"summary_{dataset_type}.json"
        generate_summary_report(self.output_dir, results, str(summary_path))
        print(f"✓ 汇总报告生成: {summary_path}")

        # 生成全局stub需求清单
        global_stub_path = Path(self.output_dir) / "global_stub_requirements.json"
        generate_global_stub_report(dataset_type, self.output_dir, results, str(global_stub_path))
