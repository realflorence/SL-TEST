"""
实验数据收集器

用于收集插桩实验的数据，包括：
- 漏洞覆盖率
- KLEE 执行统计
- 对比实验数据
"""

import json
import csv
from pathlib import Path
from typing import Dict, List, Optional
from datetime import datetime
from dataclasses import dataclass, asdict


@dataclass
class ExperimentResult:
    """单次实验结果"""
    sample_id: str
    function_name: str
    cwe_id: str
    cwe_name: str
    severity: str

    # 漏洞信息
    vulnerable_lines: List[int]
    function_complexity: int  # 函数行数
    path_depth: int  # 路径深度
    branch_count: int  # 分支数
    loop_count: int  # 循环数

    # 插桩配置
    instrumentation_strategy: str  # klee_assert / klee_warning / counter
    instrumented: bool  # 是否插桩

    # KLEE 执行结果
    reached_vulnerability: bool  # 是否到达漏洞点
    test_cases_generated: int  # 生成的测试用例数
    errors_detected: int  # 检测到的错误数
    total_instructions: int  # 总指令数
    execution_time_sec: float  # 执行时间（秒）
    solver_time_percent: float  # Solver 时间占比

    # 实验元数据
    timestamp: str
    notes: str = ""


class ExperimentCollector:
    """实验数据收集器"""

    def __init__(self, output_dir: str = "/tmp/instrumentation_experiments"):
        """初始化

        Args:
            output_dir: 实验数据输出目录
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.results: List[ExperimentResult] = []

    def add_result(self, result: ExperimentResult):
        """添加实验结果"""
        self.results.append(result)

    def save_results(self, filename: str = None):
        """保存实验结果到文件

        Args:
            filename: 文件名（不指定则使用时间戳）
        """
        if filename is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"experiment_results_{timestamp}"

        # 保存为 JSON
        json_file = self.output_dir / f"{filename}.json"
        with open(json_file, 'w', encoding='utf-8') as f:
            json.dump(
                [asdict(r) for r in self.results],
                f,
                indent=2,
                ensure_ascii=False
            )
        print(f"✅ JSON 结果已保存: {json_file}")

        # 保存为 CSV
        csv_file = self.output_dir / f"{filename}.csv"
        if self.results:
            fieldnames = list(asdict(self.results[0]).keys())
            with open(csv_file, 'w', encoding='utf-8', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                for result in self.results:
                    writer.writerow(asdict(result))
            print(f"✅ CSV 结果已保存: {csv_file}")

        return json_file, csv_file

    def generate_summary_report(self) -> str:
        """生成汇总报告"""
        if not self.results:
            return "❌ 无实验数据"

        # 按是否插桩分组
        instrumented_results = [r for r in self.results if r.instrumented]
        baseline_results = [r for r in self.results if not r.instrumented]

        # 计算统计数据
        def calc_stats(results):
            if not results:
                return None
            return {
                'total': len(results),
                'reached': sum(1 for r in results if r.reached_vulnerability),
                'reach_rate': sum(1 for r in results if r.reached_vulnerability) / len(results) * 100,
                'avg_test_cases': sum(r.test_cases_generated for r in results) / len(results),
                'avg_errors': sum(r.errors_detected for r in results) / len(results),
                'avg_instructions': sum(r.total_instructions for r in results) / len(results),
                'avg_exec_time': sum(r.execution_time_sec for r in results) / len(results),
                'avg_solver_time': sum(r.solver_time_percent for r in results) / len(results),
            }

        baseline_stats = calc_stats(baseline_results)
        instrumented_stats = calc_stats(instrumented_results)

        report = f"""
╔══════════════════════════════════════════════════════════════
║ 漏洞插桩实验汇总报告
╠══════════════════════════════════════════════════════════════
║ 实验时间: {self.results[0].timestamp if self.results else 'N/A'}
║ 总样本数: {len(self.results)}
║   - 基线（无插桩）: {len(baseline_results)}
║   - 插桩版本: {len(instrumented_results)}
╠══════════════════════════════════════════════════════════════
"""

        if baseline_stats:
            report += f"""
║ 【基线实验】（无插桩）
║   样本数: {baseline_stats['total']}
║   到达漏洞点: {baseline_stats['reached']} / {baseline_stats['total']} ({baseline_stats['reach_rate']:.1f}%)
║   平均测试用例: {baseline_stats['avg_test_cases']:.1f}
║   平均检测错误: {baseline_stats['avg_errors']:.1f}
║   平均指令数: {baseline_stats['avg_instructions']:.0f}
║   平均执行时间: {baseline_stats['avg_exec_time']:.2f}s
║   Solver时间占比: {baseline_stats['avg_solver_time']:.1f}%
╠══════════════════════════════════════════════════════════════
"""

        if instrumented_stats:
            report += f"""
║ 【插桩实验】
║   样本数: {instrumented_stats['total']}
║   到达漏洞点: {instrumented_stats['reached']} / {instrumented_stats['total']} ({instrumented_stats['reach_rate']:.1f}%)
║   平均测试用例: {instrumented_stats['avg_test_cases']:.1f}
║   平均检测错误: {instrumented_stats['avg_errors']:.1f}
║   平均指令数: {instrumented_stats['avg_instructions']:.0f}
║   平均执行时间: {instrumented_stats['avg_exec_time']:.2f}s
║   Solver时间占比: {instrumented_stats['avg_solver_time']:.1f}%
╠══════════════════════════════════════════════════════════════
"""

        if baseline_stats and instrumented_stats:
            reach_rate_improvement = instrumented_stats['reach_rate'] - baseline_stats['reach_rate']
            instruction_increase = (instrumented_stats['avg_instructions'] - baseline_stats['avg_instructions']) / baseline_stats['avg_instructions'] * 100
            time_increase = (instrumented_stats['avg_exec_time'] - baseline_stats['avg_exec_time']) / baseline_stats['avg_exec_time'] * 100

            report += f"""
║ 【对比分析】
║   漏洞到达率提升: {reach_rate_improvement:+.1f}%
║   指令数增加: {instruction_increase:+.1f}%
║   执行时间增加: {time_increase:+.1f}%
╠══════════════════════════════════════════════════════════════
"""

        # 按 CWE 分类统计
        cwe_stats = {}
        for r in self.results:
            if r.cwe_id not in cwe_stats:
                cwe_stats[r.cwe_id] = {'total': 0, 'reached': 0}
            cwe_stats[r.cwe_id]['total'] += 1
            if r.reached_vulnerability:
                cwe_stats[r.cwe_id]['reached'] += 1

        report += "║ 【按 CWE 分类】\n"
        for cwe_id, stats in sorted(cwe_stats.items()):
            reach_rate = stats['reached'] / stats['total'] * 100
            report += f"║   {cwe_id}: {stats['reached']}/{stats['total']} ({reach_rate:.1f}%)\n"

        report += "╚══════════════════════════════════════════════════════════════\n"

        return report

    def load_results(self, json_file: str):
        """从 JSON 文件加载实验结果"""
        with open(json_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
            self.results = [ExperimentResult(**item) for item in data]
        print(f"✅ 加载了 {len(self.results)} 条实验结果")


def main():
    """示例：生成模拟数据"""
    collector = ExperimentCollector()

    # 模拟数据
    sample_data = [
        # 基线（无插桩）
        ExperimentResult(
            sample_id="149268-v1.0.0",
            function_name="laders_bashlyks",
            cwe_id="CWE-476",
            cwe_name="NULL Pointer Dereference",
            severity="high",
            vulnerable_lines=[478, 479, 480, 481],
            function_complexity=33,
            path_depth=2,
            branch_count=5,
            loop_count=1,
            instrumentation_strategy="none",
            instrumented=False,
            reached_vulnerability=False,  # 基线未到达
            test_cases_generated=12,
            errors_detected=0,
            total_instructions=52800,
            execution_time_sec=45.3,
            solver_time_percent=93.2,
            timestamp=datetime.now().isoformat(),
            notes="Baseline without instrumentation"
        ),
        # 插桩版本
        ExperimentResult(
            sample_id="149268-v1.0.0",
            function_name="laders_bashlyks",
            cwe_id="CWE-476",
            cwe_name="NULL Pointer Dereference",
            severity="high",
            vulnerable_lines=[478, 479, 480, 481],
            function_complexity=33,
            path_depth=2,
            branch_count=5,
            loop_count=1,
            instrumentation_strategy="klee_assert",
            instrumented=True,
            reached_vulnerability=True,  # 插桩后到达
            test_cases_generated=12,
            errors_detected=1,
            total_instructions=52850,
            execution_time_sec=46.1,
            solver_time_percent=93.5,
            timestamp=datetime.now().isoformat(),
            notes="With klee_assert instrumentation"
        )
    ]

    for result in sample_data:
        collector.add_result(result)

    # 保存结果
    json_file, csv_file = collector.save_results("demo_experiment")

    # 生成报告
    print(collector.generate_summary_report())


if __name__ == "__main__":
    main()
