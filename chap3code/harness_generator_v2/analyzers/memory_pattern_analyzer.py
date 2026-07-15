
import re
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass
from pathlib import Path
import sys

# 导入 IR 解析器
try:
    from ..utils.llvm_ir_parser import LLVMIRParser
except ImportError:
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from utils.llvm_ir_parser import LLVMIRParser


@dataclass
class MemoryAccess:
    """单次内存访问记录"""
    instruction_type: str  # 'load', 'store', 'memcpy', 'memset', 'getelementptr'
    param_name: str        # 相关参数名
    access_size: int       # 访问大小（字节）
    offset: int           # 偏移量（字节）
    in_loop: bool         # 是否在循环中

    def __repr__(self):
        loop_str = " [循环]" if self.in_loop else ""
        return f"{self.instruction_type}({self.param_name}[{self.offset}], {self.access_size}B){loop_str}"


@dataclass
class MemoryPattern:
    """内存访问模式汇总"""
    param_name: str              # 参数名
    param_type: str              # 参数类型
    accesses: List[MemoryAccess] # 所有访问记录
    max_offset: int              # 最大偏移量
    total_size: int              # 总访问大小
    has_loop: bool               # 是否有循环访问
    recommended_size: int        # 推荐的缓冲区大小

    def __repr__(self):
        return (
            f"MemoryPattern({self.param_name}, "
            f"accesses={len(self.accesses)}, "
            f"max_offset={self.max_offset}, "
            f"recommended={self.recommended_size}B)"
        )


class MemoryPatternAnalyzer:
    """内存访问模式分析器"""

    def __init__(self):
        """初始化分析器"""
        self.ir_parser = LLVMIRParser()

        # 默认缓冲区大小
        self.default_buffer_size = 128

        # 类型大小映射（字节）
        self.type_sizes = {
            'i8': 1,
            'i16': 2,
            'i32': 4,
            'i64': 8,
            'float': 4,
            'double': 8,
            'ptr': 8,  # 64位指针
        }

    def analyze(
        self,
        func_ir: str,
        params: List[Dict],
        func_name: Optional[str] = None
    ) -> Dict[str, MemoryPattern]:
        """分析函数的内存访问模式

        Args:
            func_ir: 函数的 IR 文本
            params: 参数列表 [{'name': 'buf', 'type': 'char*'}, ...]
            func_name: 函数名（用于调试）

        Returns:
            {参数名: MemoryPattern 对象}
        """
        patterns = {}

        # 构建参数名集合
        param_names = {p['name'] for p in params}

        # 1. 提取参数的 SSA 变量映射
        param_ssa_map = self._build_param_ssa_map(func_ir, params)

        # 2. 检测循环（基于 label 和 br 指令）
        loop_blocks = self._detect_loops(func_ir)

        # 3. 分析每个参数的内存访问
        for param in params:
            param_name = param['name']
            param_type = param['type']

            # 只分析指针类型参数
            if '*' not in param_type:
                continue

            accesses = []

            # 收集该参数相关的所有 SSA 变量
            related_vars = self._get_related_vars(param_name, param_ssa_map)

            # 分析 load/store 指令
            accesses.extend(
                self._analyze_load_store(func_ir, related_vars, param_name, loop_blocks)
            )

            # 分析 getelementptr 指令
            accesses.extend(
                self._analyze_gep(func_ir, related_vars, param_name, loop_blocks)
            )

            # 分析 memcpy/memset 等内存函数
            accesses.extend(
                self._analyze_mem_intrinsics(func_ir, related_vars, param_name, loop_blocks)
            )

            if accesses:
                # 计算推荐大小
                pattern = self._compute_pattern(param_name, param_type, accesses)
                patterns[param_name] = pattern

        return patterns

    def _build_param_ssa_map(self, func_ir: str, params: List[Dict]) -> Dict[str, str]:
        """构建参数名到 SSA 变量的映射

        使用与 GEPAnalyzer 相同的策略
        """
        param_ssa_map = {}
        param_aliases = {}  # {SSA变量: 参数名}

        # 提取函数签名中的参数
        signature_pattern = r'define[^@]*@\w+\(([^)]*)\)'
        match = re.search(signature_pattern, func_ir)

        if not match:
            return param_ssa_map

        params_str = match.group(1).strip()
        if not params_str:
            return param_ssa_map

        # 解析参数：type %var
        param_pattern = r'([^,]+?)(%\w+)'
        ssa_params = []
        for match in re.finditer(param_pattern, params_str):
            ssa_var = match.group(2).strip()
            ssa_params.append(ssa_var)

        # 映射 SSA 变量到参数名
        for i, param in enumerate(params):
            if i < len(ssa_params):
                ssa_var = ssa_params[i]
                param_name = param['name']
                param_ssa_map[param_name] = ssa_var
                param_aliases[ssa_var] = param_name

        # 建立 store/load 映射
        stored_values = self._collect_store_load_mappings(func_ir)

        # 迭代传播映射关系
        max_iterations = 10
        for iteration in range(max_iterations):
            old_size = len(param_aliases)

            # 1. 追踪直接赋值
            assignment_pattern = r'(%\w+)\s*=\s*[^,\n]*?(%\w+)'
            for match in re.finditer(assignment_pattern, func_ir):
                lhs = match.group(1)
                rhs = match.group(2)
                if rhs in param_aliases and lhs not in param_aliases:
                    param_aliases[lhs] = param_aliases[rhs]

            # 2. 应用 store/load 映射
            for result_var, source_var in stored_values.items():
                if source_var in param_aliases and result_var not in param_aliases:
                    param_aliases[result_var] = param_aliases[source_var]

            if len(param_aliases) == old_size:
                break

        # 反向映射：参数名 -> [所有相关的SSA变量]
        for param_name in [p['name'] for p in params]:
            related_vars = {ssa for ssa, pname in param_aliases.items() if pname == param_name}
            if related_vars:
                param_ssa_map[param_name] = related_vars

        return param_ssa_map

    def _collect_store_load_mappings(self, func_ir: str) -> Dict[str, str]:
        """收集 store/load 指令建立的数据流映射"""
        store_map = {}  # {%ptr: %value}
        load_map = {}   # {%result: %value}

        # 收集 store 指令
        store_pattern = r'store\s+\S+\s+(%\w+),\s+\S+\s+(%\w+)'
        for match in re.finditer(store_pattern, func_ir):
            value_var = match.group(1)
            ptr_var = match.group(2)
            store_map[ptr_var] = value_var

        # 处理 load 指令
        load_pattern = r'(%\w+)\s*=\s*load\s+\S+,\s+\S+\s+(%\w+)'
        for match in re.finditer(load_pattern, func_ir):
            result_var = match.group(1)
            ptr_var = match.group(2)
            if ptr_var in store_map:
                load_map[result_var] = store_map[ptr_var]

        return load_map

    def _get_related_vars(self, param_name: str, param_ssa_map: Dict[str, set]) -> set:
        """获取参数相关的所有 SSA 变量"""
        if param_name in param_ssa_map:
            return param_ssa_map[param_name]
        return set()

    def _detect_loops(self, func_ir: str) -> set:
        """检测函数中的循环（基于 label 和 br 指令）"""
        loop_blocks = set()

        # 简化检测：查找包含回跳的基本块
        # label_pattern = r'^\s*(\w+):'
        # br_pattern = r'br.*label %(\w+)'

        # TODO: 实现完整的循环检测
        # 当前版本返回空集（保守估计）

        return loop_blocks

    def _analyze_load_store(
        self,
        func_ir: str,
        related_vars: set,
        param_name: str,
        loop_blocks: set
    ) -> List[MemoryAccess]:
        """分析 load/store 指令"""
        accesses = []

        # load 指令：%result = load type, type* %ptr
        load_pattern = r'(%\w+)\s*=\s*load\s+(i\d+|float|double),\s+\S+\s+(%\w+)'

        for match in re.finditer(load_pattern, func_ir):
            result_var = match.group(1)
            type_str = match.group(2)
            ptr_var = match.group(3)

            if ptr_var in related_vars:
                size = self._get_type_size(type_str)
                accesses.append(MemoryAccess(
                    instruction_type='load',
                    param_name=param_name,
                    access_size=size,
                    offset=0,  # 简化：假设偏移为 0
                    in_loop=False  # 简化：假设不在循环中
                ))

        # store 指令：store type %value, type* %ptr
        store_pattern = r'store\s+(i\d+|float|double)\s+%?\w+,\s+\S+\s+(%\w+)'

        for match in re.finditer(store_pattern, func_ir):
            type_str = match.group(1)
            ptr_var = match.group(2)

            if ptr_var in related_vars:
                size = self._get_type_size(type_str)
                accesses.append(MemoryAccess(
                    instruction_type='store',
                    param_name=param_name,
                    access_size=size,
                    offset=0,
                    in_loop=False
                ))

        return accesses

    def _analyze_gep(
        self,
        func_ir: str,
        related_vars: set,
        param_name: str,
        loop_blocks: set
    ) -> List[MemoryAccess]:
        """分析 getelementptr 指令以推断访问范围"""
        accesses = []

        # getelementptr: %result = getelementptr type, type* %ptr, i64 <index>
        gep_pattern = r'(%\w+)\s*=\s*getelementptr[^,]+,\s*[^,]+\s+(%\w+)(?:,\s*i\d+\s+([-\d]+))?'

        for match in re.finditer(gep_pattern, func_ir):
            result_var = match.group(1)
            ptr_var = match.group(2)
            index_str = match.group(3)

            if ptr_var in related_vars and index_str:
                try:
                    index = int(index_str)
                    # 假设元素大小为 1 字节（保守估计）
                    offset = abs(index)
                    accesses.append(MemoryAccess(
                        instruction_type='getelementptr',
                        param_name=param_name,
                        access_size=1,
                        offset=offset,
                        in_loop=False
                    ))
                except ValueError:
                    pass

        return accesses

    def _analyze_mem_intrinsics(
        self,
        func_ir: str,
        related_vars: set,
        param_name: str,
        loop_blocks: set
    ) -> List[MemoryAccess]:
        """分析 memcpy/memset 等内存函数调用"""
        accesses = []

        # memcpy: call void @llvm.memcpy.p0i8.p0i8.i64(i8* %dst, i8* %src, i64 <size>, ...)
        memcpy_pattern = r'call\s+\w+\s+@llvm\.memcpy[^(]+\([^,]+\s+(%\w+),\s*[^,]+\s+(%\w+),\s*i\d+\s+(\d+)'

        for match in re.finditer(memcpy_pattern, func_ir):
            dst_var = match.group(1)
            src_var = match.group(2)
            size_str = match.group(3)

            if dst_var in related_vars or src_var in related_vars:
                try:
                    size = int(size_str)
                    target = param_name
                    accesses.append(MemoryAccess(
                        instruction_type='memcpy',
                        param_name=target,
                        access_size=size,
                        offset=0,
                        in_loop=False
                    ))
                except ValueError:
                    pass

        # memset: call void @llvm.memset.p0i8.i64(i8* %dst, i8 %val, i64 <size>, ...)
        memset_pattern = r'call\s+\w+\s+@llvm\.memset[^(]+\([^,]+\s+(%\w+),\s*[^,]+,\s*i\d+\s+(\d+)'

        for match in re.finditer(memset_pattern, func_ir):
            dst_var = match.group(1)
            size_str = match.group(2)

            if dst_var in related_vars:
                try:
                    size = int(size_str)
                    accesses.append(MemoryAccess(
                        instruction_type='memset',
                        param_name=param_name,
                        access_size=size,
                        offset=0,
                        in_loop=False
                    ))
                except ValueError:
                    pass

        return accesses

    def _get_type_size(self, type_str: str) -> int:
        """获取 LLVM 类型的大小（字节）"""
        # 提取数字：i8 -> 8, i32 -> 32
        if type_str.startswith('i'):
            try:
                bits = int(type_str[1:])
                return bits // 8
            except ValueError:
                pass

        return self.type_sizes.get(type_str, 1)

    def _compute_pattern(
        self,
        param_name: str,
        param_type: str,
        accesses: List[MemoryAccess]
    ) -> MemoryPattern:
        """计算内存访问模式并推荐缓冲区大小"""

        if not accesses:
            # 没有访问信息，使用默认值
            return MemoryPattern(
                param_name=param_name,
                param_type=param_type,
                accesses=[],
                max_offset=0,
                total_size=0,
                has_loop=False,
                recommended_size=self.default_buffer_size
            )

        # 计算最大偏移和总大小
        max_offset = max(a.offset + a.access_size for a in accesses)
        total_size = sum(a.access_size for a in accesses)
        has_loop = any(a.in_loop for a in accesses)

        # 推荐大小策略
        if has_loop:
            # 循环访问：使用较大的缓冲区
            recommended = max(max_offset * 2, 256)
        elif total_size > 0:
            # 基于总访问大小
            recommended = max(max_offset, total_size)
            # 向上对齐到 2 的幂
            recommended = self._round_up_to_power_of_2(recommended)
        else:
            # 默认值
            recommended = self.default_buffer_size

        # 限制最大值
        recommended = min(recommended, 4096)

        return MemoryPattern(
            param_name=param_name,
            param_type=param_type,
            accesses=accesses,
            max_offset=max_offset,
            total_size=total_size,
            has_loop=has_loop,
            recommended_size=recommended
        )

    def _round_up_to_power_of_2(self, n: int) -> int:
        """向上对齐到 2 的幂"""
        if n <= 0:
            return 1

        # 找到大于等于 n 的最小 2 的幂
        power = 1
        while power < n:
            power *= 2

        return power

    def analyze_from_bc(
        self,
        bc_file: str,
        func_name: str,
        params: List[Dict]
    ) -> Dict[str, MemoryPattern]:
        """从 BC 文件分析函数（便捷方法）

        Args:
            bc_file: BC 文件路径
            func_name: 函数名
            params: 参数列表

        Returns:
            {参数名: MemoryPattern 对象}
        """
        try:
            # 加载 IR
            ir_text = self.ir_parser.load_ir_text(bc_file)
            if not ir_text:
                return {}

            # 提取函数 IR
            func_ir = self.ir_parser.extract_function_ir(ir_text, func_name)
            if not func_ir:
                return {}

            # 分析
            return self.analyze(func_ir, params, func_name)
        except (FileNotFoundError, RuntimeError):
            return {}


# ===== 便捷函数 =====

def analyze_memory_patterns(
    bc_file: str,
    func_name: str,
    params: List[Dict]
) -> Dict[str, MemoryPattern]:
    """便捷函数：分析内存访问模式

    Args:
        bc_file: BC 文件路径
        func_name: 函数名
        params: 参数列表

    Returns:
        {参数名: MemoryPattern 对象}
    """
    analyzer = MemoryPatternAnalyzer()
    return analyzer.analyze_from_bc(bc_file, func_name, params)


# ===== 测试代码 =====

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description='内存访问模式分析器测试')
    parser.add_argument('--test-unit', action='store_true', help='运行单元测试')
    parser.add_argument('--bc-file', help='BC 文件路径')
    parser.add_argument('--function', help='函数名')

    args = parser.parse_args()

    if args.test_unit:
        print("=" * 70)
        print("内存访问模式分析器 - 单元测试")
        print("=" * 70)

        # 测试用例 1: 简单的 load/store
        print("\n[测试用例 1] 基本功能测试")

        test_ir = """
define void @test_function(i8* %buffer, i32 %size) {
entry:
  %0 = load i8, i8* %buffer
  store i8 42, i8* %buffer
  %1 = getelementptr i8, i8* %buffer, i64 10
  %2 = load i8, i8* %1
  ret void
}
"""

        params = [
            {'name': 'buffer', 'type': 'char*'},
            {'name': 'size', 'type': 'int'}
        ]

        analyzer = MemoryPatternAnalyzer()
        patterns = analyzer.analyze(test_ir, params, 'test_function')

        print(f"✓ 分析完成: 找到 {len(patterns)} 个参数的访问模式")
        for name, pattern in patterns.items():
            print(f"  {name}: {pattern}")
            print(f"    - 访问次数: {len(pattern.accesses)}")
            print(f"    - 推荐大小: {pattern.recommended_size} 字节")

        # 测试用例 2: 类型大小计算
        print("\n[测试用例 2] 类型大小计算")
        test_sizes = ['i8', 'i16', 'i32', 'i64', 'float', 'double']
        for type_str in test_sizes:
            size = analyzer._get_type_size(type_str)
            print(f"  {type_str}: {size} 字节")

        # 测试用例 3: 2 的幂对齐
        print("\n[测试用例 3] 2 的幂对齐")
        test_values = [1, 10, 15, 33, 100, 257]
        for val in test_values:
            aligned = analyzer._round_up_to_power_of_2(val)
            print(f"  {val} -> {aligned}")

        print("\n" + "=" * 70)
        print("单元测试完成!")

    elif args.bc_file and args.function:
        print("=" * 70)
        print(f"分析函数: {args.function}")
        print(f"BC 文件: {args.bc_file}")
        print("=" * 70)

        # 需要提供参数列表（这里使用占位符）
        params = [
            {'name': 'arg0', 'type': 'char*'},
            {'name': 'arg1', 'type': 'int'}
        ]

        analyzer = MemoryPatternAnalyzer()
        patterns = analyzer.analyze_from_bc(args.bc_file, args.function, params)

        if patterns:
            print(f"\n✓ 找到 {len(patterns)} 个参数的访问模式:")
            for name, pattern in patterns.items():
                print(f"\n[{name}] {pattern.param_type}")
                print(f"  访问次数: {len(pattern.accesses)}")
                print(f"  最大偏移: {pattern.max_offset} 字节")
                print(f"  总访问大小: {pattern.total_size} 字节")
                print(f"  是否在循环: {pattern.has_loop}")
                print(f"  推荐大小: {pattern.recommended_size} 字节")
        else:
            print("\n未检测到内存访问模式")

    else:
        print("使用 --test-unit 运行单元测试")
        print("或使用 --bc-file <file> --function <name> 分析指定函数")
