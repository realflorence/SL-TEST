
import json
from pathlib import Path
from typing import List, Dict, Optional, Tuple


class SymbolicInputGenerator:
    """符号输入生成器 - 改进版"""

    def __init__(self, config_file: str = None):
        """初始化生成器

        Args:
            config_file: 类型规则配置文件路径
        """
        if config_file is None:
            # 尝试使用旧版本的配置文件
            old_config = Path(__file__).parent.parent.parent / "harness_generator" / "config" / "type_rules.json"
            if old_config.exists():
                config_file = str(old_config)
            else:
                # 使用默认配置
                config_file = None

        if config_file and Path(config_file).exists():
            with open(config_file, 'r') as f:
                self.config = json.load(f)
        else:
            # 默认配置
            self.config = {
                'scalar_types': ['int', 'long', 'short', 'char', 'float', 'double',
                                'unsigned int', 'unsigned long', 'unsigned short', 'unsigned char',
                                'long long', 'unsigned long long', '_Bool'],
                'pointer_buffer_size': 128,
                'type_normalizations': {}
            }

        self.scalar_types = set(self.config['scalar_types'])
        self.pointer_buffer_size = self.config['pointer_buffer_size']

    def generate(
        self,
        params: List[Dict],
        negative_offset_info: Optional[Dict[str, int]] = None,
        struct_definitions: Optional[Dict] = None
    ) -> Tuple[List[str], List[str]]:
        """生成符号输入代码（改进版）

        Args:
            params: 参数列表，每个元素包含 name 和 type
            negative_offset_info: GEP 负偏移信息 {参数名: 最大负偏移}
            struct_definitions: 结构体定义（未使用，为未来扩展）

        Returns:
            (声明语句列表, 符号化语句列表)
        """
        declarations = []
        symbolic_stmts = []

        negative_offset_info = negative_offset_info or {}

        for i, param in enumerate(params):
            param_name = param['name']
            param_type = param['type'].strip()

            # 检查该参数是否有负偏移
            # 参数名可能是 'arg0', 'arg1' 等
            canonical_param_name = f'arg{i}'
            negative_offset = negative_offset_info.get(canonical_param_name, 0)

            # 生成该参数的符号化代码
            if negative_offset > 0:
                # 使用负偏移数组分配
                decl, sym = self._generate_with_negative_offset(
                    param_name, param_type, negative_offset
                )
            else:
                # 常规生成
                decl, sym = self._generate_for_type(param_name, param_type)

            if decl:
                declarations.append(decl)
            if sym:
                symbolic_stmts.append(sym)

        return declarations, symbolic_stmts

    def _generate_with_negative_offset(
        self,
        name: str,
        type_str: str,
        offset: int
    ) -> Tuple[str, str]:
        """生成支持负偏移的数组分配

        例如：offset=5 时
            Type *array = malloc(128 * 6);  // 使用固定大小避免不完整类型问题
            klee_make_symbolic(array, 128 * 6, "array");
            Type *param = &array[5];  // 允许访问 param[-5] 到 param[0]

        Args:
            name: 参数名
            type_str: 类型字符串（必须是指针类型）
            offset: 最大负偏移值

        Returns:
            (声明, 符号化)
        """
        # 确保是指针类型
        if '*' not in type_str:
            # 不是指针，回退到常规处理
            return self._generate_for_type(name, type_str)

        # 计算需要的数组大小
        array_size = offset + 1  # 负偏移 5 需要 6 个元素

        # 提取基类型（去掉 *）
        base_type = type_str.rstrip('*').strip()

        # 生成数组名和参数名
        array_name = f"{name}_array"

        # ✅ 使用固定元素大小避免不完整类型问题
        # 对于 struct/union 指针，不使用 sizeof，而是使用固定大小
        element_size = self.pointer_buffer_size  # 默认 128 字节
        total_size = element_size * array_size

        # 声明和分配数组（使用字节数组，避免不完整类型问题）
        decl_lines = [
            f"    /* 参数 {name}: 支持负偏移 -{offset} (元素大小={element_size}字节) */",
            f"    char *{array_name} = (char*)malloc({total_size});",
            f"    klee_make_symbolic({array_name}, {total_size}, \"{array_name}\");",
            f"    {type_str} {name} = ({type_str})(&{array_name}[{offset * element_size}]);  /* 允许 {name}[-{offset}] 到 {name}[0] */"
        ]

        decl = '\n'.join(decl_lines)
        sym = ""  # 符号化已经在声明中完成

        return decl, sym

    def _generate_for_type(self, name: str, type_str: str) -> Tuple[str, str]:
        """为单个参数生成符号化代码（常规方式）

        Args:
            name: 参数名
            type_str: 类型字符串

        Returns:
            (声明语句, 符号化语句)
        """
        # 规范化类型
        type_str = self._normalize_type(type_str)

        # 1. 检查是否为标量类型
        if self._is_scalar(type_str):
            return self._gen_scalar(name, type_str)

        # 2. 检查是否为指针类型
        if '*' in type_str:
            return self._gen_pointer(name, type_str)

        # 3. 检查是否为struct/union
        if type_str.startswith('struct ') or type_str.startswith('union '):
            return self._gen_struct(name, type_str)

        # 4. 未知类型，生成默认处理
        print(f"警告: 未知类型 '{type_str}'，使用默认处理")
        return self._gen_default(name, type_str)

    def _normalize_type(self, type_str: str) -> str:
        """规范化类型字符串"""
        type_str = ' '.join(type_str.split())

        # ✅ 处理 LLVM IR 格式的类型名（如 %struct.xxx -> struct xxx）
        if type_str.startswith('%struct.'):
            type_str = type_str.replace('%struct.', 'struct ')
        elif type_str.startswith('%union.'):
            type_str = type_str.replace('%union.', 'union ')
        elif type_str.startswith('%'):
            # 其他 LLVM 类型，移除 % 前缀
            type_str = type_str[1:]

        # 处理指针类型中的 LLVM 格式
        type_str = type_str.replace('%struct.', 'struct ')
        type_str = type_str.replace('%union.', 'union ')

        for old, new in self.config.get('type_normalizations', {}).items():
            if type_str == old:
                type_str = new
        return type_str

    def _is_scalar(self, type_str: str) -> bool:
        """判断是否为标量类型"""
        return type_str in self.scalar_types

    def _gen_scalar(self, name: str, type_str: str) -> Tuple[str, str]:
        """生成标量类型的符号化代码"""
        decl = f"    {type_str} {name};"
        sym = f"    klee_make_symbolic(&{name}, sizeof({name}), \"{name}\");"
        return decl, sym

    def _gen_pointer(self, name: str, type_str: str) -> Tuple[str, str]:
        """生成指针类型的符号化代码（常规分配）"""
        size = self.pointer_buffer_size
        decl = f"    {type_str} {name} = ({type_str})malloc({size});"
        sym = f"    klee_make_symbolic({name}, {size}, \"{name}\");"
        return decl, sym

    def _gen_struct(self, name: str, type_str: str) -> Tuple[str, str]:
        """生成struct/union类型的符号化代码"""
        decl = f"    {type_str} {name};"
        sym = f"    klee_make_symbolic(&{name}, sizeof({name}), \"{name}\");"
        return decl, sym

    def _gen_default(self, name: str, type_str: str) -> Tuple[str, str]:
        """生成未知类型的默认处理"""
        if type_str == 'void':
            type_str = 'char*'
            print(f"   ⚠ 类型 'void' 无法作为变量类型，使用 char* 替代")

        decl = f"    {type_str} {name};"
        sym = f"    klee_make_symbolic(&{name}, sizeof({name}), \"{name}\");"
        return decl, sym


# 测试代码
if __name__ == "__main__":
    # 测试 1: 常规参数
    print("=" * 60)
    print("测试 1: 常规参数（无负偏移）")
    print("=" * 60)

    gen = SymbolicInputGenerator()
    params = [
        {'name': 'x', 'type': 'int'},
        {'name': 'ptr', 'type': 'char*'}
    ]

    decls, syms = gen.generate(params)
    print("\n声明:")
    for d in decls:
        print(d)
    print("\n符号化:")
    for s in syms:
        print(s)

    # 测试 2: 带负偏移的参数
    print("\n" + "=" * 60)
    print("测试 2: 带负偏移的参数（arg0 负偏移 5）")
    print("=" * 60)

    params2 = [
        {'name': 'spearman_mingiest', 'type': 'union recouping_mppd*'}
    ]

    negative_offset_info = {'arg0': 5}

    decls2, syms2 = gen.generate(params2, negative_offset_info)
    print("\n声明:")
    for d in decls2:
        print(d)
    print("\n符号化:")
    for s in syms2:
        if s:
            print(s)

    print("\n" + "=" * 60)
    print("测试完成!")
    print("=" * 60)
