
import re
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass


@dataclass
class Constraint:
    """参数约束"""
    param_name: str         # 参数名
    constraint_type: str    # 'range', 'null_check', 'semantic'
    expression: str         # C 表达式
    reason: str            # 约束原因（用于注释）

    def to_c_code(self) -> str:
        """生成 C 代码（klee_assume 调用）"""
        return f"    klee_assume({self.expression});  /* {self.reason} */"

    def __repr__(self):
        return f"Constraint({self.param_name}: {self.expression})"


class ConstraintGenerator:
    """智能约束生成器"""

    def __init__(self):
        """初始化约束生成器"""
        # 语义规则：参数名模式 -> 约束生成函数
        self.semantic_rules = {
            # 大小相关
            r'.*size.*': self._gen_size_constraint,
            r'.*len(gth)?.*': self._gen_length_constraint,
            r'.*count.*': self._gen_count_constraint,

            # 索引相关
            r'.*idx.*': self._gen_index_constraint,
            r'.*index.*': self._gen_index_constraint,
            r'.*offset.*': self._gen_offset_constraint,

            # 标志相关
            r'.*flag(s)?.*': self._gen_flag_constraint,
            r'.*mode.*': self._gen_mode_constraint,

            # 文件描述符
            r'.*fd.*': self._gen_fd_constraint,

            # 缓冲区
            r'.*buf(fer)?.*': self._gen_buffer_constraint,
        }

        # 类型规则：类型模式 -> 约束生成函数
        self.type_rules = {
            r'.*\*': self._gen_pointer_constraint,    # 指针类型
            r'unsigned.*': self._gen_unsigned_constraint,  # 无符号类型
            r'char\*': self._gen_string_constraint,   # 字符串
        }

    def generate(
        self,
        params: List[Dict],
        enable_semantic: bool = True,
        enable_type_based: bool = True,
        enable_null_checks: bool = True
    ) -> List[Constraint]:
        """生成约束列表

        Args:
            params: 参数列表 [{'name': 'size', 'type': 'int'}, ...]
            enable_semantic: 启用语义约束（基于参数名）
            enable_type_based: 启用类型约束
            enable_null_checks: 启用指针 NULL 检查

        Returns:
            Constraint 对象列表
        """
        constraints = []

        for param in params:
            param_name = param['name']
            param_type = param['type']

            # 1. 语义约束（基于参数名）
            if enable_semantic:
                semantic_constraints = self._apply_semantic_rules(param_name, param_type)
                constraints.extend(semantic_constraints)

            # 2. 类型约束
            if enable_type_based:
                type_constraints = self._apply_type_rules(param_name, param_type)
                constraints.extend(type_constraints)

            # 3. NULL 检查（指针类型）
            if enable_null_checks and '*' in param_type:
                null_check = self._gen_null_check(param_name, param_type)
                if null_check:
                    constraints.append(null_check)

        return constraints

    def _apply_semantic_rules(self, param_name: str, param_type: str) -> List[Constraint]:
        """应用语义规则"""
        constraints = []

        # 匹配参数名模式
        for pattern, generator_func in self.semantic_rules.items():
            if re.match(pattern, param_name, re.IGNORECASE):
                constraint = generator_func(param_name, param_type)
                if constraint:
                    constraints.append(constraint)
                break  # 只匹配第一个规则

        return constraints

    def _apply_type_rules(self, param_name: str, param_type: str) -> List[Constraint]:
        """应用类型规则"""
        constraints = []

        # 匹配类型模式
        for pattern, generator_func in self.type_rules.items():
            if re.match(pattern, param_type, re.IGNORECASE):
                constraint = generator_func(param_name, param_type)
                if constraint:
                    constraints.append(constraint)
                # 注意：类型规则可以匹配多个（如 char* 同时匹配 pointer 和 string）

        return constraints

    # ===== 语义约束生成器 =====

    def _gen_size_constraint(self, param_name: str, param_type: str) -> Optional[Constraint]:
        """生成大小参数约束：size > 0 && size < 1024"""
        if 'int' in param_type.lower() or 'long' in param_type.lower():
            return Constraint(
                param_name=param_name,
                constraint_type='semantic',
                expression=f"{param_name} > 0 && {param_name} < 1024",
                reason=f"合理的 size 范围"
            )
        return None

    def _gen_length_constraint(self, param_name: str, param_type: str) -> Optional[Constraint]:
        """生成长度参数约束：len > 0 && len < 256"""
        if 'int' in param_type.lower() or 'long' in param_type.lower():
            return Constraint(
                param_name=param_name,
                constraint_type='semantic',
                expression=f"{param_name} > 0 && {param_name} < 256",
                reason=f"合理的 length 范围"
            )
        return None

    def _gen_count_constraint(self, param_name: str, param_type: str) -> Optional[Constraint]:
        """生成计数参数约束：count >= 0 && count <= 10"""
        if 'int' in param_type.lower() or 'long' in param_type.lower():
            return Constraint(
                param_name=param_name,
                constraint_type='semantic',
                expression=f"{param_name} >= 0 && {param_name} <= 10",
                reason=f"合理的 count 范围"
            )
        return None

    def _gen_index_constraint(self, param_name: str, param_type: str) -> Optional[Constraint]:
        """生成索引参数约束：idx >= 0 && idx < 100"""
        if 'int' in param_type.lower() or 'long' in param_type.lower():
            return Constraint(
                param_name=param_name,
                constraint_type='semantic',
                expression=f"{param_name} >= 0 && {param_name} < 100",
                reason=f"合理的 index 范围"
            )
        return None

    def _gen_offset_constraint(self, param_name: str, param_type: str) -> Optional[Constraint]:
        """生成偏移参数约束：offset >= 0 && offset < 512"""
        if 'int' in param_type.lower() or 'long' in param_type.lower():
            return Constraint(
                param_name=param_name,
                constraint_type='semantic',
                expression=f"{param_name} >= 0 && {param_name} < 512",
                reason=f"合理的 offset 范围"
            )
        return None

    def _gen_flag_constraint(self, param_name: str, param_type: str) -> Optional[Constraint]:
        """生成标志参数约束：flag >= 0 && flag < 16"""
        if 'int' in param_type.lower():
            return Constraint(
                param_name=param_name,
                constraint_type='semantic',
                expression=f"{param_name} >= 0 && {param_name} < 16",
                reason=f"常见 flag 值范围"
            )
        return None

    def _gen_mode_constraint(self, param_name: str, param_type: str) -> Optional[Constraint]:
        """生成模式参数约束：mode >= 0 && mode < 8"""
        if 'int' in param_type.lower():
            return Constraint(
                param_name=param_name,
                constraint_type='semantic',
                expression=f"{param_name} >= 0 && {param_name} < 8",
                reason=f"常见 mode 值范围"
            )
        return None

    def _gen_fd_constraint(self, param_name: str, param_type: str) -> Optional[Constraint]:
        """生成文件描述符约束：fd >= 0 && fd < 1024"""
        if 'int' in param_type.lower():
            return Constraint(
                param_name=param_name,
                constraint_type='semantic',
                expression=f"{param_name} >= 0 && {param_name} < 1024",
                reason=f"有效的文件描述符"
            )
        return None

    def _gen_buffer_constraint(self, param_name: str, param_type: str) -> Optional[Constraint]:
        """生成缓冲区指针约束（通常与 NULL 检查结合）"""
        # 缓冲区通常不需要额外约束，NULL 检查已足够
        return None

    # ===== 类型约束生成器 =====

    def _gen_pointer_constraint(self, param_name: str, param_type: str) -> Optional[Constraint]:
        """生成指针类型约束（暂时返回 None，由 NULL 检查处理）"""
        # 指针的主要约束是 NULL 检查，这里不重复
        return None

    def _gen_unsigned_constraint(self, param_name: str, param_type: str) -> Optional[Constraint]:
        """生成无符号类型约束：确保在合理范围内"""
        # 如果是指针类型，不生成值范围约束
        if '*' in param_type:
            return None

        # 无符号类型自然 >= 0，只需要上界
        if 'char' in param_type:
            max_val = 255
        elif 'short' in param_type:
            max_val = 1024
        elif 'int' in param_type:
            max_val = 10000
        else:
            return None

        return Constraint(
            param_name=param_name,
            constraint_type='range',
            expression=f"{param_name} < {max_val}",
            reason=f"无符号类型上界"
        )

    def _gen_string_constraint(self, param_name: str, param_type: str) -> Optional[Constraint]:
        """生成字符串约束（char* 类型）"""
        # 字符串的主要约束是 NULL 检查
        # 可以添加：确保字符串不为空、长度合理等
        return None

    # ===== 特殊约束 =====

    def _gen_null_check(self, param_name: str, param_type: str) -> Optional[Constraint]:
        """生成指针 NULL 检查"""
        if '*' in param_type:
            return Constraint(
                param_name=param_name,
                constraint_type='null_check',
                expression=f"{param_name} != ((void*)0)",
                reason=f"确保指针非 NULL"
            )
        return None


# ===== 便捷函数 =====

def generate_constraints(params: List[Dict]) -> List[Constraint]:
    """便捷函数：生成约束

    Args:
        params: 参数列表

    Returns:
        Constraint 对象列表
    """
    generator = ConstraintGenerator()
    return generator.generate(params)


# ===== 测试代码 =====

if __name__ == "__main__":
    import json

    print("=" * 70)
    print("智能约束生成器 - 测试")
    print("=" * 70)

    # 测试用例 1: 常见参数名
    test_params_1 = [
        {'name': 'buffer', 'type': 'char*'},
        {'name': 'size', 'type': 'int'},
        {'name': 'count', 'type': 'unsigned int'},
        {'name': 'index', 'type': 'int'},
    ]

    print("\n[测试用例 1] 常见参数名")
    print("参数:", json.dumps(test_params_1, indent=2))

    generator = ConstraintGenerator()
    constraints = generator.generate(test_params_1)

    print(f"\n生成了 {len(constraints)} 个约束:")
    for c in constraints:
        print(c.to_c_code())

    # 测试用例 2: OpenSSL 风格参数
    test_params_2 = [
        {'name': 'ctx', 'type': 'struct evp_cipher_ctx*'},
        {'name': 'out', 'type': 'unsigned char*'},
        {'name': 'in', 'type': 'unsigned char*'},
        {'name': 'inl', 'type': 'size_t'},
    ]

    print("\n" + "=" * 70)
    print("[测试用例 2] OpenSSL 风格参数")
    print("参数:", json.dumps(test_params_2, indent=2))

    constraints = generator.generate(test_params_2)

    print(f"\n生成了 {len(constraints)} 个约束:")
    for c in constraints:
        print(c.to_c_code())

    # 测试用例 3: 选择性启用功能
    print("\n" + "=" * 70)
    print("[测试用例 3] 只启用 NULL 检查")

    constraints = generator.generate(
        test_params_2,
        enable_semantic=False,
        enable_type_based=False,
        enable_null_checks=True
    )

    print(f"\n生成了 {len(constraints)} 个约束:")
    for c in constraints:
        print(c.to_c_code())

    print("\n" + "=" * 70)
    print("测试完成!")
