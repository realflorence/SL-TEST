#!/usr/bin/env python3


import argparse
import json
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional
import sys

# 添加项目根目录到路径
sys.path.insert(0, str(Path(__file__).parent))

from refiner.steps.step1_filter import TargetFunctionFilter
from refiner.steps.step2_redundancy import RedundancyEliminator
from refiner.steps.step3_simplify import ConstraintSimplifier
from refiner.steps.step4_path_semantics import PathSemanticsRefiner
from refiner.steps.step5_nl import NaturalLanguageGenerator
from refiner.steps.step6_prompt import PromptBuilder

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class KLEEAnalyzerPipeline:
    """KLEE分析器Pipeline"""

    STEPS = {
        1: ("Target Function Filtering", TargetFunctionFilter),
        2: ("Redundancy Elimination", RedundancyEliminator),
        3: ("Constraint Simplification", ConstraintSimplifier),
        4: ("Path Semantics Refinement", PathSemanticsRefiner),
        5: ("Natural Language Generation", NaturalLanguageGenerator),
        6: ("Prompt Building", PromptBuilder),
    }

    def __init__(self, output_dir: Path, save_intermediate: bool = True):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.save_intermediate = save_intermediate

        # 中间文件名映射
        self.intermediate_files = {
            0: "extracted_data.json",
            1: "filtered_data.json",
            2: "constraints_cleaned.json",
            3: "constraints_simplified.json",
            4: "path_semantics.json",
            5: "constraints_nl.json",
            6: "llm_prompt.json"
        }

    def run_step(self, step: int, data: Dict[str, Any], **kwargs) -> Dict[str, Any]:
        """运行单个步骤"""
        if step not in self.STEPS:
            raise ValueError(f"Invalid step: {step}")

        step_name, step_class = self.STEPS[step]
        logger.info(f"{'='*70}")
        logger.info(f"Step {step}: {step_name}")
        logger.info(f"{'='*70}")

        processor = step_class()
        result = processor.process(data, **kwargs)

        # 保存中间文件
        if self.save_intermediate:
            output_file = self.output_dir / self.intermediate_files[step]
            with open(output_file, 'w', encoding='utf-8') as f:
                json.dump(result, f, indent=2, ensure_ascii=False)
            logger.info(f"✅ Saved: {output_file}")

        return result

    def run_pipeline(self,
                     input_data: Dict[str, Any],
                     start_step: int = 1,
                     end_step: int = 6,
                     skip_steps: Optional[List[int]] = None,
                     **kwargs) -> Dict[str, Any]:
        """运行完整pipeline或部分步骤"""
        skip_steps = skip_steps or []
        data = input_data

        logger.info(f"\n{'='*70}")
        logger.info(f"🚀 KLEE Analyzer Pipeline")
        logger.info(f"{'='*70}")
        logger.info(f"Start step: {start_step}")
        logger.info(f"End step: {end_step}")
        logger.info(f"Skip steps: {skip_steps if skip_steps else 'None'}")
        logger.info(f"Output directory: {self.output_dir}")
        logger.info(f"{'='*70}\n")

        for step in range(start_step, end_step + 1):
            if step in skip_steps:
                logger.info(f"⏭️  Skipping Step {step}")
                continue

            try:
                data = self.run_step(step, data, **kwargs)
            except Exception as e:
                logger.error(f"❌ Step {step} failed: {e}")
                raise

        logger.info(f"\n{'='*70}")
        logger.info(f"✅ Pipeline completed successfully!")
        logger.info(f"{'='*70}\n")

        return data


def extract_sample_name(input_path: Path) -> Optional[str]:
    """从路径中提取sample_name"""
    # 路径格式: .../intermediate/<sample_name>/extracted_data.json
    parts = input_path.parts
    for i, part in enumerate(parts):
        if part == 'intermediate' and i + 1 < len(parts):
            return parts[i + 1]

    # 尝试从父目录名提取
    parent = input_path.parent.name
    if parent and parent != 'intermediate':
        return parent

    return None


def extract_target_function(sample_name: str) -> Optional[str]:
    """从sample_name提取目标函数名

    格式: <编号>-<版本>_<函数名>
    例如: 149263-v1.0.0_josee_thriftbox -> josee_thriftbox
    """
    if '_' in sample_name:
        # 取最后一个下划线之后的内容
        return sample_name.split('_', 1)[1] if sample_name.count('_') >= 1 else sample_name.rsplit('_', 1)[-1]
    return None


def main():
    parser = argparse.ArgumentParser(
        description='KLEE Analyzer Pipeline - 多步骤分析流程',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 运行全流程 (Step 1-6)
  python3 pipeline.py --input intermediate/sample/extracted_data.json --output-dir results/

  # 运行单步
  python3 pipeline.py --input extracted_data.json --step 1 --output filtered_data.json

  # 从Step 2开始（假设Step 1已完成）
  python3 pipeline.py --input filtered_data.json --start-step 2 --output-dir results/

  # 跳过某些步骤
  python3 pipeline.py --input extracted_data.json --skip-step 2,4 --output-dir results/

  # 指定目标函数（如果无法自动推断）
  python3 pipeline.py --input extracted_data.json --target-function josee_thriftbox
        """
    )

    parser.add_argument('--input', required=True, help='输入JSON文件路径')
    parser.add_argument('--output-dir', help='输出目录（默认：与输入文件同目录）')
    parser.add_argument('--step', type=int, help='只运行指定步骤（1-6）')
    parser.add_argument('--start-step', type=int, default=1, help='起始步骤（默认：1）')
    parser.add_argument('--end-step', type=int, default=6, help='结束步骤（默认：6）')
    parser.add_argument('--skip-step', help='跳过的步骤，逗号分隔（例如：2,3）')
    parser.add_argument('--target-function', help='目标函数名（自动从sample_name提取）')
    parser.add_argument('--language', default='cn', choices=['cn', 'en'],
                       help='自然语言输出语言（默认：cn）')
    parser.add_argument('--no-intermediate', action='store_true',
                       help='不保存中间文件，只输出最终结果')

    args = parser.parse_args()

    # 读取输入文件
    input_path = Path(args.input)
    if not input_path.exists():
        logger.error(f"输入文件不存在: {input_path}")
        sys.exit(1)

    with open(input_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    # 确定输出目录
    output_dir = Path(args.output_dir) if args.output_dir else input_path.parent

    # 提取sample_name和目标函数
    sample_name = extract_sample_name(input_path)
    target_function = args.target_function

    if not target_function and sample_name:
        target_function = extract_target_function(sample_name)
        if target_function:
            logger.info(f"📌 从sample_name提取目标函数: {target_function}")

    if not target_function:
        logger.warning("⚠️  无法自动推断目标函数名，将使用默认过滤策略")

    # 创建pipeline
    pipeline = KLEEAnalyzerPipeline(
        output_dir=output_dir,
        save_intermediate=not args.no_intermediate
    )

    # 解析跳过的步骤
    skip_steps = []
    if args.skip_step:
        skip_steps = [int(s.strip()) for s in args.skip_step.split(',')]

    # 运行pipeline
    try:
        if args.step:
            # 单步运行
            result = pipeline.run_step(
                args.step,
                data,
                target_function=target_function,
                language=args.language
            )
        else:
            # 多步运行
            result = pipeline.run_pipeline(
                data,
                start_step=args.start_step,
                end_step=args.end_step,
                skip_steps=skip_steps,
                target_function=target_function,
                language=args.language
            )

        logger.info("✅ 分析完成！")

    except Exception as e:
        logger.error(f"❌ Pipeline失败: {e}", exc_info=True)
        sys.exit(1)


if __name__ == '__main__':
    main()
