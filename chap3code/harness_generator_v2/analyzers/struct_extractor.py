
import re
from pathlib import Path
from typing import Dict, List, Set, Tuple, Optional
from dataclasses import dataclass
import subprocess


@dataclass
class StructDefinition:
    """结构体定义"""
    name: str  # 结构体名（不含 struct/union 前缀）
    kind: str  # 'struct' 或 'union'
    fields: List[Tuple[str, str]]  # [(类型, 字段名)]
    dependencies: Set[str]  # 依赖的其他结构体名称
    c_definition: str  # C 语言定义代码


class StructExtractor:
    """结构体定义提取器"""

    def __init__(self, llvm_dis_path: str = '/tmp/llvm-130-install_O_D_A/bin/llvm-dis'):
        self.llvm_dis = llvm_dis_path

        # 系统类型黑名单（这些类型已在系统头文件中定义）
        self.system_type_blacklist = {
            # pthread 相关
            'pthread_mutex_t', 'pthread_cond_t', 'pthread_rwlock_t', 'pthread_t',
            'pthread_attr_t', 'pthread_mutexattr_t', 'pthread_condattr_t',
            '__pthread_mutex_s', '__pthread_cond_s', '__pthread_rwlock_arch_t',
            # FILE 相关
            '_IO_FILE', '_IO_marker', '_IO_codecvt', '_IO_wide_data',
            # MySQL/数据库相关 (st_前缀的通用结构)
            'st_mem_root', 'st_mysql', 'st_mysql_res', 'st_mysql_field',
            # OpenSSL 常见内部结构
            'crypto_ex_data_st', 'stack_st', 'crypto_threadid_st',
            'ASN1_ENCODING_st', 'engine_st',
            # 其他系统类型
            'timespec', 'timeval', 'stat', 'sockaddr', 'sockaddr_in',
            'sigaction', 'sigset_t', 'jmp_buf', 'sigjmp_buf',
        }

        # 系统类型前缀（这些前缀开头的类型都是系统类型）
        self.system_type_prefixes = (
            '__pthread_', '__atomic_', '__sigset', '__jmp_',
            '_IO_', '__locale_', '__mbstate', '__libc_', '__gconv',
            'st_',  # MySQL等数据库结构
        )

    def extract(self, bc_file: str, function_name: Optional[str] = None) -> Dict[str, StructDefinition]:
        """从 BC 文件提取结构体定义

        Args:
            bc_file: BC 文件路径
            function_name: 函数名（可选，用于只提取相关结构体）

        Returns:
            {struct_name: StructDefinition} 字典，已按依赖关系排序
        """
        try:
            # 1. 加载 LLVM IR
            ir_text = self._load_ir(bc_file)

            # 2. 提取所有结构体定义
            structs = self._extract_all_structs(ir_text)

            # 3. 过滤系统类型
            structs = {name: struct for name, struct in structs.items()
                      if not self._is_system_type(name)}

            # 4. 如果指定了函数名，只保留函数相关的结构体
            if function_name:
                structs = self._filter_relevant_structs(ir_text, function_name, structs)

            # 5. 拓扑排序
            sorted_structs = self._topological_sort(structs)

            return sorted_structs

        except Exception as e:
            print(f"   ⚠ 结构体提取失败: {e}")
            return {}

    def _load_ir(self, bc_file: str) -> str:
        """加载 LLVM IR 文本"""
        try:
            # 先读取BC文件内容，然后通过stdin传递给llvm-dis
            with open(bc_file, 'rb') as f:
                bc_content = f.read()

            result = subprocess.run(
                [self.llvm_dis, '-', '-o', '-'],  # 使用 '-' 表示从stdin读取
                input=bc_content,
                capture_output=True,
                timeout=30
            )
            if result.returncode != 0:
                raise RuntimeError(f"llvm-dis 失败: {result.stderr.decode('utf-8', errors='ignore')}")
            return result.stdout.decode('utf-8', errors='ignore')
        except Exception as e:
            raise RuntimeError(f"无法加载 IR: {e}")

    def _extract_all_structs(self, ir_text: str) -> Dict[str, StructDefinition]:
        """提取所有结构体/联合体定义"""
        structs = {}

        # 匹配: %struct.xxx = type { fields }
        # 或:    %union.xxx = type { fields }
        pattern = r'%(?:(struct|union))\.([a-zA-Z0-9_\.]+)\s*=\s*type\s*\{([^}]*)\}'

        for match in re.finditer(pattern, ir_text):
            kind = match.group(1)  # 'struct' 或 'union'
            name = match.group(2)  # 结构体名
            fields_str = match.group(3)  # 字段列表

            # 解析字段
            fields, dependencies = self._parse_fields(fields_str)

            # 生成 C 定义
            c_def = self._generate_c_definition(kind, name, fields)

            structs[name] = StructDefinition(
                name=name,
                kind=kind,
                fields=fields,
                dependencies=dependencies,
                c_definition=c_def
            )

        return structs

    def _parse_fields(self, fields_str: str) -> Tuple[List[Tuple[str, str]], Set[str]]:
        """解析字段列表

        Returns:
            (fields, dependencies)
            fields: [(c_type, field_name)]
            dependencies: 依赖的结构体名称集合
        """
        fields = []
        dependencies = set()

        # C关键字列表 - 不能作为字段名
        c_keywords = {
            'auto', 'break', 'case', 'char', 'const', 'continue', 'default', 'do',
            'double', 'else', 'enum', 'extern', 'float', 'for', 'goto', 'if',
            'int', 'long', 'register', 'return', 'short', 'signed', 'sizeof', 'static',
            'struct', 'switch', 'typedef', 'union', 'unsigned', 'void', 'volatile', 'while',
            # C99
            'inline', 'restrict', '_Bool', '_Complex', '_Imaginary',
            # C++
            'class', 'private', 'public', 'protected', 'namespace', 'template',
            'typename', 'virtual', 'explicit', 'friend', 'mutable', 'operator',
            'this', 'throw', 'try', 'catch', 'new', 'delete', 'bool', 'true', 'false',
        }

        field_parts = self._split_fields_smart(fields_str)

        for i, part in enumerate(field_parts):
            part = part.strip()
            if not part:
                continue

            # 转换 LLVM IR 类型到 C 类型
            c_type = self._llvm_type_to_c(part)

            # 提取依赖的结构体
            if '%struct.' in part:
                dep_name = re.search(r'%struct\.([a-zA-Z0-9_\.]+)', part)
                if dep_name:
                    dependencies.add(dep_name.group(1))
            elif '%union.' in part:
                dep_name = re.search(r'%union\.([a-zA-Z0-9_\.]+)', part)
                if dep_name:
                    dependencies.add(dep_name.group(1))

            field_name = f'field{i}'
            # 如果字段类型包含关键字，使用下划线前缀
            if c_type.split()[0] in c_keywords:
                field_name = f'_{field_name}'

            fields.append((c_type, field_name))

        return fields, dependencies

    def _split_fields_smart(self, fields_str: str) -> List[str]:
        """智能分割字段字符串，正确处理函数指针中的括号和逗号

        Args:
            fields_str: 字段字符串，如 "i32, %struct.foo* (i32, i32)*, i8*"

        Returns:
            字段列表
        """
        parts = []
        current = []
        paren_count = 0

        for char in fields_str:
            if char == '(':
                paren_count += 1
                current.append(char)
            elif char == ')':
                paren_count -= 1
                current.append(char)
            elif char == ',' and paren_count == 0:
                # 在顶层遇到逗号，分割
                parts.append(''.join(current).strip())
                current = []
            else:
                current.append(char)

        # 添加最后一个字段
        if current:
            parts.append(''.join(current).strip())

        return [p for p in parts if p]  # 过滤空字符串

    def _llvm_type_to_c(self, llvm_type: str) -> str:
        """将 LLVM 类型转换为 C 类型"""
        llvm_type = llvm_type.strip()

        # 移除 LLVM 属性
        llvm_attrs = [
            'dso_local', 'linkonce_odr', 'local_unnamed_addr',
            'weak', 'weak_odr', 'available_externally', 'linkonce',
            'common', 'appending', 'extern_weak', 'private', 'internal',
            'hidden', 'protected', 'default', 'unnamed_addr',
        ]
        for attr in llvm_attrs:
            llvm_type = llvm_type.replace(attr, '')
        llvm_type = ' '.join(llvm_type.split())

        # 基本类型映射
        type_map = {
            'void': 'void',
            'i1': 'char',
            'i8': 'char',
            'i16': 'short',
            'i32': 'int',
            'i64': 'long long',
            'float': 'float',
            'double': 'double'
        }

        # ✅ 检查是否是函数指针类型 (例如: void (i8*)* 或 i32 (i8*, i32)*)
        # 函数指针特征：包含括号且以 * 结尾
        if '(' in llvm_type and ')' in llvm_type and llvm_type.endswith('*'):
            # 函数指针：统一转换为 void* 避免复杂的语法生成
            return 'void*'

        # 检查是否是指针
        if llvm_type.endswith('*'):
            base_type = llvm_type[:-1].strip()
            if base_type in type_map:
                return type_map[base_type] + '*'
            elif base_type.startswith('%struct.'):
                struct_name = base_type[8:]
                if self._is_system_type(struct_name):
                    return 'void*'  # 系统类型使用void*占位
                return 'struct ' + struct_name + '*'
            elif base_type.startswith('%union.'):
                union_name = base_type[7:]
                if self._is_system_type(union_name):
                    return 'void*'  # 系统类型使用void*占位
                return 'union ' + union_name + '*'
            else:
                return 'void*'

        # 基本类型
        if llvm_type in type_map:
            return type_map[llvm_type]

        # 结构体/联合体
        if llvm_type.startswith('%struct.'):
            struct_name = llvm_type[8:]
            if self._is_system_type(struct_name):
                return 'char'  # 非指针系统类型使用char占位
            return 'struct ' + struct_name
        if llvm_type.startswith('%union.'):
            union_name = llvm_type[7:]
            if self._is_system_type(union_name):
                return 'char'  # 非指针系统类型使用char占位
            return 'union ' + union_name

        # 默认
        return 'int'

    def _generate_c_definition(self, kind: str, name: str, fields: List[Tuple[str, str]]) -> str:
        """生成 C 语言结构体定义"""
        lines = [f"{kind} {name} {{"]

        if not fields:
            # 空结构体，添加占位字段
            lines.append("    char __placeholder;")
        else:
            for c_type, field_name in fields:
                lines.append(f"    {c_type} {field_name};")

        lines.append("};")
        return '\n'.join(lines)

    def _is_system_type(self, name: str) -> bool:
        """判断是否是系统类型"""
        if name in self.system_type_blacklist:
            return True
        if name.startswith(self.system_type_prefixes):
            return True
        return False

    def _filter_relevant_structs(
        self,
        ir_text: str,
        function_name: str,
        all_structs: Dict[str, StructDefinition]
    ) -> Dict[str, StructDefinition]:
        """过滤出函数相关的结构体

        策略：提取函数体中引用的所有结构体（包括间接依赖）
        """
        # 提取函数体
        pattern = rf'define\s+[^@]*@{re.escape(function_name)}\s*\([^)]*\)[^{{]*\{{(.+?)\n\}}'
        match = re.search(pattern, ir_text, re.DOTALL)

        if not match:
            # 如果找不到函数体，返回所有结构体
            return all_structs

        func_body = match.group(1)

        # 查找函数中引用的结构体
        referenced = set()
        for match in re.finditer(r'%(?:struct|union)\.([a-zA-Z0-9_\.]+)', func_body):
            struct_name = match.group(1)
            if struct_name in all_structs:
                referenced.add(struct_name)

        # 收集所有依赖（递归）
        result = {}
        to_process = list(referenced)
        processed = set()

        while to_process:
            name = to_process.pop()
            if name in processed or name not in all_structs:
                continue

            processed.add(name)
            struct = all_structs[name]
            result[name] = struct

            # 添加依赖
            for dep in struct.dependencies:
                if dep not in processed:
                    to_process.append(dep)

        return result

    def _topological_sort(self, structs: Dict[str, StructDefinition]) -> Dict[str, StructDefinition]:
        """拓扑排序结构体定义

        确保被依赖的结构体先定义。如果有循环依赖，使用前向声明。
        """
        # 构建依赖图
        in_degree = {name: 0 for name in structs}
        adj_list = {name: [] for name in structs}

        for name, struct in structs.items():
            for dep in struct.dependencies:
                if dep in structs:  # 只考虑需要定义的结构体
                    adj_list[dep].append(name)
                    in_degree[name] += 1

        # Kahn 算法拓扑排序
        queue = [name for name, degree in in_degree.items() if degree == 0]
        sorted_names = []

        while queue:
            name = queue.pop(0)
            sorted_names.append(name)

            for neighbor in adj_list[name]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        # 检查是否有循环依赖
        if len(sorted_names) < len(structs):
            # 有循环依赖，剩余的按原顺序添加
            remaining = [name for name in structs if name not in sorted_names]
            print(f"   ⚠ 检测到循环依赖: {remaining}，使用原顺序")
            sorted_names.extend(remaining)

        # 按排序后的顺序返回
        return {name: structs[name] for name in sorted_names}


# 测试代码
if __name__ == "__main__":
    import sys

    if len(sys.argv) < 3:
        print("用法: python3 struct_extractor.py <bc_file> <function_name>")
        sys.exit(1)

    bc_file = sys.argv[1]
    function_name = sys.argv[2]

    print(f"='*70)")
    print(f"测试结构体提取器")
    print(f"BC 文件: {bc_file}")
    print(f"函数: {function_name}")
    print(f"='*70)\n")

    extractor = StructExtractor()
    structs = extractor.extract(bc_file, function_name)

    if structs:
        print(f"✓ 提取到 {len(structs)} 个结构体定义:\n")
        for name, struct in structs.items():
            print(f"--- {struct.kind} {name} ---")
            print(struct.c_definition)
            if struct.dependencies:
                print(f"依赖: {struct.dependencies}")
            print()
    else:
        print("❌ 未提取到结构体定义")
