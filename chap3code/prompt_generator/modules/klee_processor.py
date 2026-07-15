"""
KLEE数据处理器
负责调用klee_analyzer运行Step 0-5，生成中间JSON文件
"""

import sys
import json
import logging
from pathlib import Path
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)


class KLEEProcessor:
    """KLEE数据处理器"""

    def __init__(self, config: dict):
        self.config = config
        self.intermediate_dir = Path(config['paths']['intermediate_dir'])
        self.klee_analyzer_dir = Path(config['paths']['klee_analyzer'])
        self.intermediate_dir.mkdir(parents=True, exist_ok=True)

        # 添加klee_analyzer到Python路径
        if str(self.klee_analyzer_dir) not in sys.path:
            sys.path.insert(0, str(self.klee_analyzer_dir))

    def run_pipeline(self,
                     klee_output_dir: Path,
                     target_function: str,
                     sample_name: str) -> Dict[str, Any]:
        """
        运行KLEE分析Pipeline（Step 0-5）

        Args:
            klee_output_dir: KLEE输出目录（包含klee-out子目录）
            target_function: 目标函数名
            sample_name: 样本名称（用于中间文件存储）

        Returns:
            包含各步骤输出的字典:
            {
                'extracted_data': {...},          # Step 0
                'filtered_data': {...},           # Step 1
                'constraints_simplified': {...},  # Step 2-3
                'path_semantics': {...},          # Step 4
                'constraints_nl': {...}           # Step 5
            }
        """
        # Step 0: 提取原始数据（使用extractor）
        klee_out_dir = klee_output_dir / 'klee-out'
        if not klee_out_dir.exists():
            raise ValueError(f"klee-out目录不存在: {klee_out_dir}")

        # 中间文件存储目录
        sample_intermediate_dir = self.intermediate_dir / sample_name
        sample_intermediate_dir.mkdir(parents=True, exist_ok=True)

        # 检查是否已有extracted_data.json
        extracted_file = sample_intermediate_dir / 'extracted_data.json'
        if not extracted_file.exists():
            logger.info(f"  运行Step 0: 提取KLEE数据")
            self._run_extractor(klee_out_dir, extracted_file)
        else:
            logger.info(f"  跳过Step 0: extracted_data.json已存在")

        # 读取extracted_data
        with open(extracted_file, 'r', encoding='utf-8') as f:
            extracted_data = json.load(f)

        # 运行Step 1-5
        from pipeline import KLEEAnalyzerPipeline

        pipeline = KLEEAnalyzerPipeline(
            output_dir=sample_intermediate_dir,
            save_intermediate=True
        )

        skip_steps = self.config['klee_analyzer'].get('skip_steps', [])
        language = self.config['klee_analyzer'].get('language', 'cn')

        logger.info(f"  运行Step 1-5（skip_steps={skip_steps}）")
        try:
            pipeline.run_pipeline(
                input_data=extracted_data,
                start_step=1,
                end_step=5,
                skip_steps=skip_steps,
                target_function=target_function,
                language=language
            )
        except Exception as e:
            logger.error(f"  Pipeline运行失败: {e}")
            # 继续处理，返回已有的结果
            pass

        # 读取所有中间文件
        outputs = {
            'extracted_data': extracted_data
        }

        intermediate_files = {
            'filtered_data': 'filtered_data.json',
            'constraints_cleaned': 'constraints_cleaned.json',
            'constraints_simplified': 'constraints_simplified.json',
            'path_semantics': 'path_semantics.json',
            'constraints_nl': 'constraints_nl.json'
        }

        for key, filename in intermediate_files.items():
            file_path = sample_intermediate_dir / filename
            if file_path.exists():
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        outputs[key] = json.load(f)
                except Exception as e:
                    logger.warning(f"  读取{filename}失败: {e}")

        logger.info(f"  成功读取{len(outputs)}个中间文件")
        return outputs

    def _run_extractor(self, klee_out_dir: Path, output_file: Path):
        """运行extractor提取KLEE数据"""
        from extractor.cli import KLEEExtractor

        try:
            extractor = KLEEExtractor(str(klee_out_dir))
            data = extractor.extract()

            # 保存extracted_data.json
            with open(output_file, 'w', encoding='utf-8') as f:
                json.dump(data.to_dict(), f, indent=2, ensure_ascii=False)

            logger.info(f"  Step 0完成: {output_file}")
        except Exception as e:
            logger.error(f"  Extractor运行失败: {e}")
            raise
