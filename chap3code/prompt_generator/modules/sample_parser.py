"""
样本名称解析器
负责解析KLEE样本目录名称，提取sample_id和function_name
"""

import re
from typing import Optional, Dict
import logging

logger = logging.getLogger(__name__)


class SampleParser:
    """解析KLEE样本名称"""

    def __init__(self, config: dict):
        self.config = config

    def parse_sample_name(self, sample_name: str) -> Optional[Dict[str, str]]:
        """
        解析样本名称

        格式: {sample_id}_{function_name}
        例如: 149263-v1.0.0_josee_thriftbox

        Returns:
            {
                'sample_name': '149263-v1.0.0_josee_thriftbox',
                'sample_id': '149263-v1.0.0',
                'func_name': 'josee_thriftbox'
            }
        """
        # 匹配格式：{数字}-v{版本}_{函数名}
        pattern = r'^(\d+-v\d+\.\d+\.\d+)_(.+)$'
        match = re.match(pattern, sample_name)

        if match:
            return {
                'sample_name': sample_name,
                'sample_id': match.group(1),
                'func_name': match.group(2)
            }

        # 兜底：尝试按最后一个下划线分割
        if '_' in sample_name:
            parts = sample_name.rsplit('_', 1)
            if len(parts) == 2:
                logger.warning(f"样本名称格式不标准，使用兜底方案: {sample_name}")
                return {
                    'sample_name': sample_name,
                    'sample_id': parts[0],
                    'func_name': parts[1]
                }

        logger.error(f"无法解析样本名称: {sample_name}")
        return None
