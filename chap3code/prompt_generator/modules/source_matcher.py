"""
源代码匹配器
负责从pipeline/runs目录中查找对应函数的源代码（已去注释）
"""

import json
import logging
from pathlib import Path
from typing import Optional, Dict

logger = logging.getLogger(__name__)


class SourceMatcher:
    """源代码匹配器"""

    def __init__(self, config: dict):
        self.config = config
        self.pipeline_runs = Path(config['paths']['pipeline_runs'])

    def find_source_code(self, sample_id: str, func_name: str) -> Optional[Dict[str, str]]:
        """
        查找函数源代码（已去注释）

        Args:
            sample_id: 样本ID（如 149263-v1.0.0）
            func_name: 函数名（如 josee_thriftbox）

        Returns:
            {
                'func_id': 'openssl_149263-v1.0.0_josee_thriftbox',
                'source_code': '函数源代码内容（已去注释）',
                'source_file': '/path/to/funcs/{func_id}.txt',
                'meta': {...}  # 函数元数据
            }
        """
        # 1. 读取meta.json
        sample_dir = self.pipeline_runs / sample_id
        meta_file = sample_dir / 'meta.json'

        if not meta_file.exists():
            logger.error(f"meta.json不存在: {meta_file}")
            return None

        try:
            with open(meta_file, 'r', encoding='utf-8') as f:
                meta = json.load(f)
        except json.JSONDecodeError as e:
            logger.error(f"解析meta.json失败: {e}")
            return None

        # 2. 查找匹配的函数
        functions = meta.get('functions', [])
        matched_func = None

        for func in functions:
            if func.get('func_name') == func_name:
                matched_func = func
                break

        if not matched_func:
            logger.error(f"函数未找到: {func_name} (在{sample_id}中)")
            logger.debug(f"可用函数列表: {[f.get('func_name') for f in functions[:10]]}")
            return None

        # 3. 读取源代码
        func_id = matched_func['function_id']
        source_file = sample_dir / 'funcs' / f"{func_id}.txt"

        if not source_file.exists():
            logger.error(f"源代码文件不存在: {source_file}")
            return None

        try:
            source_code = source_file.read_text(encoding='utf-8')
        except Exception as e:
            logger.error(f"读取源代码失败: {e}")
            return None

        logger.info(f"成功匹配源代码: {func_id} ({len(source_code)}字符)")

        return {
            'func_id': func_id,
            'source_code': source_code,
            'source_file': str(source_file),
            'meta': matched_func
        }
