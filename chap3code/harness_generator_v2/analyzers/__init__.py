"""
Harness Generator V2 - 静态分析器模块

提供各种 LLVM IR 静态分析功能：
- GEP 负偏移分析
- 结构体依赖分析
- 内存访问模式分析
"""

from .gep_analyzer import GEPAnalyzer
from .struct_extractor import StructExtractor, StructDefinition

__all__ = ['GEPAnalyzer', 'StructExtractor', 'StructDefinition']
