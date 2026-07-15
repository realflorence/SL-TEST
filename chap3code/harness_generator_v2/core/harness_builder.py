
from pathlib import Path
from typing import Dict, Optional
from jinja2 import Environment, FileSystemLoader
import sys

# 导入改进的组件
try:
    from .symbolic_input_gen import SymbolicInputGenerator
    from .ir_analyzer import IRAnalyzer, AnalysisResult
    from .constraint_generator import ConstraintGenerator
except ImportError:
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from core.symbolic_input_gen import SymbolicInputGenerator
    from core.ir_analyzer import IRAnalyzer, AnalysisResult
    from core.constraint_generator import ConstraintGenerator


class HarnessBuilder:
    """Harness构建器 - 改进版"""

    def __init__(self, template_dir: str = None):
        """初始化构建器

        Args:
            template_dir: 模板目录路径
        """
        if template_dir is None:
            # 优先使用新版本模板，回退到旧版本
            new_template = Path(__file__).parent.parent / "templates"
            old_template = Path(__file__).parent.parent.parent / "harness_generator" / "templates"

            if new_template.exists():
                template_dir = new_template
            elif old_template.exists():
                template_dir = old_template
            else:
                raise FileNotFoundError("找不到模板目录")

        # 初始化Jinja2环境
        self.env = Environment(
            loader=FileSystemLoader(str(template_dir)),
            trim_blocks=True,
            lstrip_blocks=True
        )
        self.template = self.env.get_template("harness_template.c.j2")

        # 初始化改进的符号输入生成器
        self.input_gen = SymbolicInputGenerator()

        # 初始化 IR 分析器
        self.ir_analyzer = IRAnalyzer()

        # 初始化约束生成器（P1 功能）
        self.constraint_gen = ConstraintGenerator()

    def build(
        self,
        function_signature: Dict,
        bc_file: Optional[str] = None,
        enable_static_analysis: bool = True,
        enable_constraints: bool = False  # P1 功能，默认关闭
    ) -> str:
        """构建harness代码（改进版）

        Args:
            function_signature: 函数签名（可能包含 negative_offsets 字段）
            bc_file: BC 文件路径（用于静态分析）
            enable_static_analysis: 是否启用静态分析
            enable_constraints: 是否启用智能约束生成（P1 功能，默认关闭）

        Returns:
            完整的harness C代码
        """
        func_name = function_signature['name']
        return_type = function_signature['return_type']
        params = function_signature['params']
        is_variadic = function_signature.get('is_variadic', False)

        # 如果 batch_harness_generator 已经运行了 GEP 分析，使用其结果
        negative_offset_info = function_signature.get('negative_offsets', {})

        struct_definitions = []
        if 'struct_definitions' in function_signature:
            struct_defs_dict = function_signature['struct_definitions']
            struct_definitions = [
                struct.c_definition
                for struct in struct_defs_dict.values()
            ]

        # 静态分析（如果提供了 BC 文件且没有预先提供的分析结果）
        analysis_result = None
        if bc_file and enable_static_analysis and not negative_offset_info:
            try:
                analysis_result = self.ir_analyzer.analyze_function(
                    bc_file,
                    func_name,
                    enable_gep_analysis=True,
                    enable_struct_extraction=True
                )
                if not analysis_result.analysis_success:
                    print(f"警告: 静态分析失败，使用默认 harness 生成")
                    analysis_result = None
            except Exception as e:
                print(f"警告: 静态分析出错: {e}，使用默认 harness 生成")
                analysis_result = None

        if analysis_result:
            # 如果没有预先提供的负偏移信息，使用分析结果中的
            if not negative_offset_info:
                negative_offset_info = analysis_result.negative_offset_info

            # 如果没有预先提供的结构体定义，使用分析结果中的
            if not struct_definitions:
                struct_definitions = [
                    struct.c_definition
                    for struct in analysis_result.struct_definitions.values()
                ]

        # 打印分析信息
        if negative_offset_info:
            print(f"✓ 使用负偏移信息: {negative_offset_info}")
        if struct_definitions:
            print(f"✓ 使用 {len(struct_definitions)} 个结构体定义")

        # 生成函数声明
        function_decl = self._gen_function_decl(func_name, return_type, params, is_variadic)

        # 生成符号输入（传递负偏移信息）
        declarations, symbolic_stmts = self.input_gen.generate(
            params,
            negative_offset_info=negative_offset_info
        )

        # 合并为单个列表（避免模板中的空行）
        all_symbolic_lines = declarations + [s for s in symbolic_stmts if s]

        # 生成函数调用语句
        call_statement = self._gen_call_statement(func_name, return_type, params)

        # 生成约束（P1 功能，可选启用）
        constraint_statements = []
        if enable_constraints and params:
            try:
                constraints = self.constraint_gen.generate(params)
                if constraints:
                    print(f"✓ 生成了 {len(constraints)} 个智能约束")
                    constraint_statements = [c.to_c_code() for c in constraints]
            except Exception as e:
                print(f"警告: 约束生成失败: {e}")

        # 填充模板
        harness_code = self.template.render(
            function_decl=function_decl,
            struct_definitions=struct_definitions,  # 新增：结构体定义
            all_symbolic_lines=all_symbolic_lines,
            constraint_statements=constraint_statements,  # 新增：约束语句
            call_statement=call_statement
        )

        return harness_code

    def _gen_function_decl(
        self,
        func_name: str,
        return_type: str,
        params: list,
        is_variadic: bool
    ) -> str:
        """生成函数声明"""
        # 规范化返回类型
        return_type = self._normalize_type(return_type)

        if not params:
            return f"{return_type} {func_name}(void)"

        param_strs = []
        for p in params:
            # 规范化参数类型
            ptype = self._normalize_type(p['type'])
            param_strs.append(f"{ptype} {p['name']}")

        if is_variadic:
            param_strs.append("...")

        params_str = ", ".join(param_strs)
        return f"{return_type} {func_name}({params_str})"

    def _gen_call_statement(
        self,
        func_name: str,
        return_type: str,
        params: list
    ) -> str:
        """生成函数调用语句"""
        # 规范化返回类型
        return_type = self._normalize_type(return_type)

        param_names = [p['name'] for p in params]
        args_str = ", ".join(param_names) if param_names else ""

        if return_type == 'void':
            return f"    {func_name}({args_str});"
        else:
            return f"    {return_type} ret = {func_name}({args_str});"

    def _normalize_type(self, type_str: str) -> str:
        """规范化类型字符串，处理 LLVM IR 格式"""
        if not type_str:
            return type_str

        type_str = ' '.join(type_str.split())

        # 处理 LLVM IR 格式的类型名（如 %struct.xxx -> struct xxx）
        type_str = type_str.replace('%struct.', 'struct ')
        type_str = type_str.replace('%union.', 'union ')

        # 移除其他 LLVM 前缀
        if type_str.startswith('%'):
            type_str = type_str[1:]

        return type_str

    def write_to_file(self, harness_code: str, output_path: str):
        """将harness代码写入文件"""
        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)

        with open(output_file, 'w') as f:
            f.write(harness_code)

        print(f"✓ 生成harness: {output_path}")


# 测试代码
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description='Harness Builder 测试')
    parser.add_argument('--test-149263', action='store_true', help='测试样本 149263')
    parser.add_argument('--test-152180', action='store_true', help='测试样本 152180')

    args = parser.parse_args()

    builder = HarnessBuilder()

    if args.test_149263:
        print("=" * 70)
        print("测试样本 149263 - josee_thriftbox (负偏移问题)")
        print("=" * 70)

        sig = {
            'name': 'josee_thriftbox',
            'return_type': 'void',
            'params': [
                {'name': 'spearman_mingiest', 'type': 'union recouping_mppd*'}
            ],
            'is_variadic': False
        }

        bc_file = "/home/data/datasets/OPENSSL_DATA/149263-v1.0.0/src/crypto/evp/func_bc/func_josee_thriftbox.bc"

        harness = builder.build(sig, bc_file=bc_file)
        print("\n生成的 Harness:")
        print(harness)

    elif args.test_152180:
        print("=" * 70)
        print("测试样本 152180 - nicols_peritrochal (结构体问题)")
        print("=" * 70)

        sig = {
            'name': 'nicols_peritrochal',
            'return_type': 'void',
            'params': [
                {'name': 'param', 'type': 'struct hermaphroditus_reengraving'}
            ],
            'is_variadic': False
        }

        bc_file = "/home/data/datasets/OPENSSL_DATA/152180-v1.0.0/src/crypto/evp/func_bc/func_nicols_peritrochal.bc"

        harness = builder.build(sig, bc_file=bc_file)
        print("\n生成的 Harness:")
        print(harness)

    else:
        print("使用 --test-149263 或 --test-152180 运行测试")
