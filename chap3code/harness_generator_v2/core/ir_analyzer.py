
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any
from pathlib import Path
import sys

# 导入 IR 解析器
try:
    from ..utils.llvm_ir_parser import LLVMIRParser
except ImportError:
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from utils.llvm_ir_parser import LLVMIRParser


# ===== 分析结果数据结构 =====

@dataclass
class StructDefinition:
    """结构体/联合体定义"""
    kind: str  # 'struct' or 'union'
    name: str  # 结构体名称
    fields: List[Dict[str, str]]  # [{'type': 'int', 'name': 'field0'}, ...]
    ir_definition: str  # 原始 IR 定义
    c_definition: str  # 生成的 C 定义

    def __repr__(self):
        return f"StructDefinition(kind={self.kind}, name={self.name}, fields_count={len(self.fields)})"


@dataclass
class MemoryPattern:
    """内存访问模式"""
    instruction_type: str  # 'load', 'store', 'memcpy', 'memset'
    param_name: str  # 相关参数名
    access_size: Optional[int]  # 访问大小（字节）
    is_array: bool  # 是否是数组访问
    loop_detected: bool  # 是否在循环中

    def __repr__(self):
        return f"MemoryPattern({self.instruction_type}, {self.param_name}, size={self.access_size})"


@dataclass
class Constraint:
    """参数约束"""
    param_name: str  # 参数名
    constraint_type: str  # 'range', 'enum', 'semantic'
    expression: str  # C 表达式，如 "size > 0 && size < 1024"
    reason: str  # 约束原因

    def __repr__(self):
        return f"Constraint({self.param_name}: {self.expression})"


@dataclass
class AnalysisResult:
    """统一的分析结果对象"""

    # 函数基本信息
    function_name: str
    bc_file: str

    # GEP 负偏移分析结果
    # 格式: {参数名: 最大负偏移值}
    # 例如: {'arg0': 5} 表示函数访问了 arg0[-5]
    negative_offset_info: Dict[str, int] = field(default_factory=dict)

    # 结构体定义提取结果
    # 格式: {结构体名: StructDefinition对象}
    struct_definitions: Dict[str, StructDefinition] = field(default_factory=dict)

    # 内存访问模式分析结果
    memory_patterns: List[MemoryPattern] = field(default_factory=list)

    # 参数约束建议
    # 格式: {参数名: [Constraint对象列表]}
    param_constraints: Dict[str, List[Constraint]] = field(default_factory=dict)

    # 分析元数据
    analysis_success: bool = True
    analysis_warnings: List[str] = field(default_factory=list)
    analysis_errors: List[str] = field(default_factory=list)

    def __repr__(self):
        return (
            f"AnalysisResult(\n"
            f"  function={self.function_name},\n"
            f"  negative_offsets={self.negative_offset_info},\n"
            f"  structs={list(self.struct_definitions.keys())},\n"
            f"  patterns={len(self.memory_patterns)},\n"
            f"  constraints={sum(len(v) for v in self.param_constraints.values())}\n"
            f")"
        )

    def has_negative_offset(self) -> bool:
        """检查是否检测到负偏移"""
        return len(self.negative_offset_info) > 0

    def get_max_negative_offset(self, param_name: str) -> int:
        """获取指定参数的最大负偏移"""
        return self.negative_offset_info.get(param_name, 0)

    def add_warning(self, message: str):
        """添加警告信息"""
        self.analysis_warnings.append(message)

    def add_error(self, message: str):
        """添加错误信息"""
        self.analysis_errors.append(message)
        self.analysis_success = False


# ===== IR 分析协调器 =====

class IRAnalyzer:
    """IR 分析协调器 - 统一管理所有分析器"""

    def __init__(self, llvm_dis_path: str = "/tmp/llvm-130-install_O_D_A/bin/llvm-dis"):
        """初始化分析器

        Args:
            llvm_dis_path: llvm-dis 工具路径
        """
        self.ir_parser = LLVMIRParser(llvm_dis_path)

        # 导入分析器（使用绝对导入）
        try:
            # 尝试相对导入
            from ..analyzers.gep_analyzer import GEPAnalyzer
            from ..analyzers.struct_extractor import StructExtractor
            from ..analyzers.memory_pattern_analyzer import MemoryPatternAnalyzer
        except (ImportError, ValueError):
            # 相对导入失败，尝试绝对导入
            try:
                sys.path.insert(0, str(Path(__file__).parent.parent))
                from analyzers.gep_analyzer import GEPAnalyzer
                from analyzers.struct_extractor import StructExtractor
                from analyzers.memory_pattern_analyzer import MemoryPatternAnalyzer
            except ImportError:
                # 都失败了，使用 None
                GEPAnalyzer = None
                StructExtractor = None
                MemoryPatternAnalyzer = None

        # 初始化分析器
        self.gep_analyzer = GEPAnalyzer() if GEPAnalyzer else None
        self.struct_extractor = StructExtractor() if StructExtractor else None
        self.memory_analyzer = MemoryPatternAnalyzer() if MemoryPatternAnalyzer else None  # P1功能
        self.constraint_generator = None  # P1功能（已在 HarnessBuilder 中实现）

    def analyze_function(
        self,
        bc_file: str,
        function_name: str,
        enable_gep_analysis: bool = True,
        enable_struct_extraction: bool = True,
        enable_memory_analysis: bool = False,  # P1功能，默认关闭
        enable_constraint_generation: bool = False  # P1功能，默认关闭
    ) -> AnalysisResult:
        """分析目标函数，返回所有分析结果

        Args:
            bc_file: BC 文件路径
            function_name: 函数名
            enable_gep_analysis: 是否启用 GEP 负偏移分析
            enable_struct_extraction: 是否启用结构体提取
            enable_memory_analysis: 是否启用内存模式分析
            enable_constraint_generation: 是否启用约束生成

        Returns:
            AnalysisResult 对象
        """
        result = AnalysisResult(
            function_name=function_name,
            bc_file=bc_file
        )

        try:
            # 1. 加载 IR 文本
            ir_text = self.ir_parser.load_ir_text(bc_file)
            if not ir_text:
                result.add_error(f"无法加载 IR 文本: {bc_file}")
                return result

            # 2. 提取函数 IR
            func_ir = self.ir_parser.extract_function_ir(ir_text, function_name)
            if not func_ir:
                result.add_error(f"无法找到函数 {function_name} 的 IR")
                return result

            # 3. 运行 GEP 负偏移分析（P0 - Week 1）
            if enable_gep_analysis:
                try:
                    negative_offsets = self._analyze_gep(func_ir, function_name)
                    result.negative_offset_info = negative_offsets
                    if negative_offsets:
                        result.add_warning(f"检测到负偏移: {negative_offsets}")
                except Exception as e:
                    result.add_warning(f"GEP 分析失败: {e}")

            # 4. 提取结构体定义（P0 - Week 1）
            if enable_struct_extraction:
                try:
                    struct_defs = self._extract_structs(ir_text)
                    result.struct_definitions = struct_defs
                    if struct_defs:
                        result.add_warning(f"提取到 {len(struct_defs)} 个结构体定义")
                except Exception as e:
                    result.add_warning(f"结构体提取失败: {e}")

            # 5. 分析内存访问模式（P1 - Week 2）
            if enable_memory_analysis:
                try:
                    patterns = self._analyze_memory_patterns(func_ir)
                    result.memory_patterns = patterns
                except Exception as e:
                    result.add_warning(f"内存模式分析失败: {e}")

            # 6. 生成参数约束（P1 - Week 2）
            if enable_constraint_generation:
                try:
                    constraints = self._generate_constraints(func_ir, function_name)
                    result.param_constraints = constraints
                except Exception as e:
                    result.add_warning(f"约束生成失败: {e}")

        except Exception as e:
            result.add_error(f"分析过程出错: {e}")

        return result

    # ===== 内部分析方法（占位符，将在后续实现）=====

    def _analyze_gep(self, func_ir: str, func_name: str) -> Dict[str, int]:
        """GEP 负偏移分析

        Args:
            func_ir: 函数 IR 文本
            func_name: 函数名

        Returns:
            {参数名: 最大负偏移值}
        """
        if self.gep_analyzer:
            # 使用真实的 GEP 分析器
            return self.gep_analyzer.analyze(func_ir, func_name)

        # 后备：简单的正则匹配
        import re
        negative_offsets = {}
        pattern = r'getelementptr[^,]+,[^,]+,\s*i\d+\s+(-\d+)'

        for match in re.finditer(pattern, func_ir):
            offset = abs(int(match.group(1)))
            param_name = 'arg0'  # 简化假设
            current_max = negative_offsets.get(param_name, 0)
            negative_offsets[param_name] = max(current_max, offset)

        return negative_offsets

    def _extract_structs(self, ir_text: str) -> Dict[str, StructDefinition]:
        """结构体定义提取

        Args:
            ir_text: 完整 IR 文本

        Returns:
            {结构体名: StructDefinition对象}
        """
        if self.struct_extractor:
            # 使用真实的结构体提取器
            return self.struct_extractor.extract(ir_text)

        # 后备：简单提取结构体名
        import re
        struct_defs = {}
        pattern = r'%(?P<kind>struct|union)\.(?P<name>\w+)\s*=\s*type\s*\{(?P<fields>[^}]+)\}'

        for match in re.finditer(pattern, ir_text):
            kind = match.group('kind')
            name = match.group('name')
            fields_str = match.group('fields')
            ir_def = match.group(0)

            # 简化字段解析
            fields = []
            for i, field_type in enumerate(fields_str.split(',')):
                field_type = field_type.strip()
                if field_type:
                    fields.append({'type': field_type, 'name': f'field{i}'})

            # 生成简化的 C 定义
            c_def = f"{kind} {name} {{\n    // TODO: 完整的字段定义\n}};"

            struct_defs[name] = StructDefinition(
                kind=kind,
                name=name,
                fields=fields,
                ir_definition=ir_def,
                c_definition=c_def
            )

        return struct_defs

    def _analyze_memory_patterns(self, func_ir: str) -> List[MemoryPattern]:
        """内存访问模式分析（占位符 - P1功能）

        Args:
            func_ir: 函数 IR 文本

        Returns:
            MemoryPattern 对象列表
        """
        # TODO: P1 Week 2 实现
        return []

    def _generate_constraints(self, func_ir: str, func_name: str) -> Dict[str, List[Constraint]]:
        """参数约束生成（占位符 - P1功能）

        Args:
            func_ir: 函数 IR 文本
            func_name: 函数名

        Returns:
            {参数名: [Constraint对象列表]}
        """
        # TODO: P1 Week 2 实现
        return {}

    def analyze_batch(
        self,
        bc_files: List[str],
        function_names: List[str]
    ) -> List[AnalysisResult]:
        """批量分析多个函数

        Args:
            bc_files: BC 文件路径列表
            function_names: 函数名列表（与 bc_files 一一对应）

        Returns:
            AnalysisResult 对象列表
        """
        results = []
        for bc_file, func_name in zip(bc_files, function_names):
            result = self.analyze_function(bc_file, func_name)
            results.append(result)
        return results

    def clear_cache(self):
        """清空 IR 文本缓存"""
        self.ir_parser.clear_cache()


# ===== 便捷函数 =====

def analyze_function(bc_file: str, function_name: str) -> AnalysisResult:
    """便捷函数：分析单个函数

    Args:
        bc_file: BC 文件路径
        function_name: 函数名

    Returns:
        AnalysisResult 对象
    """
    analyzer = IRAnalyzer()
    return analyzer.analyze_function(bc_file, function_name)


# ===== 测试代码 =====

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description='IR 分析器测试')
    parser.add_argument('bc_file', help='BC 文件路径')
    parser.add_argument('function_name', help='函数名')
    parser.add_argument('--gep', action='store_true', help='启用 GEP 分析')
    parser.add_argument('--struct', action='store_true', help='启用结构体提取')

    args = parser.parse_args()

    # 执行分析
    print(f"分析函数: {args.function_name} @ {args.bc_file}")
    print("=" * 60)

    analyzer = IRAnalyzer()
    result = analyzer.analyze_function(
        args.bc_file,
        args.function_name,
        enable_gep_analysis=args.gep or True,
        enable_struct_extraction=args.struct or True
    )

    # 打印结果
    print(result)
    print("\n详细信息:")

    if result.negative_offset_info:
        print(f"\n[GEP 负偏移分析]")
        for param, offset in result.negative_offset_info.items():
            print(f"  - {param}: 最大负偏移 = {offset}")

    if result.struct_definitions:
        print(f"\n[结构体定义]")
        for name, struct in result.struct_definitions.items():
            print(f"  - {struct.kind} {name}: {len(struct.fields)} 个字段")

    if result.analysis_warnings:
        print(f"\n[警告]")
        for warning in result.analysis_warnings:
            print(f"  - {warning}")

    if result.analysis_errors:
        print(f"\n[错误]")
        for error in result.analysis_errors:
            print(f"  - {error}")

    print("\n分析完成!")
