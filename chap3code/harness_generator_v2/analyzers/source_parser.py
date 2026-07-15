"""
从C源代码提取函数签名

使用 pycparser 解析C代码，提取准确的类型信息
"""

import os
import re
from pathlib import Path
from typing import Dict, List, Optional
from pycparser import c_parser, c_ast, parse_file
from pycparser.c_generator import CGenerator


class SourceParser:
    """C源代码解析器"""

    # 数据集根目录配置
    DATASET_ROOTS = {
        'OPENSSL': Path('/home/data/datasets/OPENSSL_DATA'),
        'FFMPEG': Path('/home/data/datasets/FFMPEG_DATA'),
    }

    def __init__(self):
        self.parser = c_parser.CParser()
        self.generator = CGenerator()

    def find_source_file(self, bc_file: str, function_name: str) -> Optional[str]:
        """
        查找函数所在的源文件

        Args:
            bc_file: BC文件路径
            function_name: 函数名

        Returns:
            源文件路径，如果未找到返回None
        """
        # 从路径提取 sample ID（如 149263-v1.0.0）
        sample_id = self._extract_sample_id_from_path(Path(bc_file))
        if not sample_id:
            return None

        # 根据 sample ID 前缀判断数据集类型并查找源文件
        for dataset_name, dataset_root in self.DATASET_ROOTS.items():
            if not dataset_root.exists():
                continue

            src_dir = dataset_root / sample_id / 'src'
            if src_dir.exists():
                source = self._search_in_directory(src_dir, function_name)
                if source:
                    return source

        return None

    def _extract_sample_id_from_path(self, path: Path) -> Optional[str]:
        """从路径提取sample ID（如 149263-v1.0.0）"""
        import re
        # 匹配格式: 数字-v数字.数字.数字
        pattern = r'(\d{6}-v\d+\.\d+\.\d+)'
        for part in path.parts:
            match = re.match(pattern, part)
            if match:
                return match.group(1)
        return None

    def _search_in_directory(self, src_dir: Path, function_name: str) -> Optional[str]:
        """在目录中搜索包含函数的源文件"""
        for c_file in src_dir.rglob('*.c'):
            try:
                with open(c_file, 'r', encoding='utf-8', errors='ignore') as f:
                    content = f.read()
                    # 简单检查函数名是否存在
                    if f'{function_name}(' in content or f'{function_name} (' in content:
                        return str(c_file)
            except Exception:
                continue
        return None

    def extract_function_signature(self, source_file: str, function_name: str) -> Optional[Dict]:
        """
        从源文件提取函数签名

        Args:
            source_file: C源文件路径
            function_name: 函数名

        Returns:
            函数签名字典，格式：
            {
                'name': str,
                'return_type': str,
                'params': [{'name': str, 'type': str}, ...],
                'is_variadic': bool
            }
        """
        try:
            # 读取源文件
            with open(source_file, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()

            # 预处理：移除注释和预处理指令（简化处理）
            content = self._preprocess_simple(content)

            # 尝试解析整个文件
            try:
                ast = self.parser.parse(content, filename=source_file)
                signature = self._extract_from_ast(ast, function_name)
                if signature:
                    return signature
            except Exception as parse_error:
                # 如果整个文件解析失败，尝试只解析函数定义部分
                pass

            # Fallback: 提取函数定义片段再解析
            func_snippet = self._extract_function_snippet(content, function_name)
            if func_snippet:
                try:
                    # 添加最小的上下文让pycparser能解析
                    parseable = self._make_parseable(func_snippet)
                    ast = self.parser.parse(parseable)
                    signature = self._extract_from_ast(ast, function_name)
                    if signature:
                        return signature
                except:
                    pass

            return None

        except Exception as e:
            print(f"   ⚠ 源码解析失败: {e}")
            return None

    def _preprocess_simple(self, content: str) -> str:
        """简单预处理：移除注释和宏"""
        # 移除单行注释
        content = re.sub(r'//.*?$', '', content, flags=re.MULTILINE)
        # 移除多行注释
        content = re.sub(r'/\*.*?\*/', '', content, flags=re.DOTALL)
        # 移除预处理指令（保留typedef）
        lines = []
        for line in content.split('\n'):
            stripped = line.strip()
            if stripped.startswith('#') and not stripped.startswith('#include'):
                continue
            # 移除gcc/clang属性
            line = re.sub(r'__attribute__\s*\(\([^)]*\)\)', '', line)
            # 移除tracepoint
            if 'tracepoint(' in line:
                continue
            lines.append(line)
        return '\n'.join(lines)

    def _extract_function_snippet(self, content: str, function_name: str) -> Optional[str]:
        """提取函数定义片段（包括完整的参数列表）"""
        # 查找函数定义的开始
        # 匹配：返回类型 函数名(参数) {
        pattern = rf'[\w\s\*]+\s+{re.escape(function_name)}\s*\([^)]*\)'
        match = re.search(pattern, content)
        if match:
            return match.group(0)
        return None

    def _make_parseable(self, snippet: str) -> str:
        """将代码片段包装成可解析的形式"""
        # 如果是函数声明，添加分号
        if not snippet.strip().endswith(';'):
            snippet = snippet.strip() + ';'
        return snippet

    def _extract_from_ast(self, ast: c_ast.FileAST, function_name: str) -> Optional[Dict]:
        """从AST提取函数签名"""
        for node in ast.ext:
            # 检查函数定义
            if isinstance(node, c_ast.FuncDef):
                if node.decl.name == function_name:
                    return self._parse_func_decl(node.decl)

            # 检查函数声明
            elif isinstance(node, c_ast.Decl):
                if isinstance(node.type, c_ast.FuncDecl) and node.name == function_name:
                    return self._parse_func_decl(node)

        return None

    def _parse_func_decl(self, decl: c_ast.Decl) -> Dict:
        """解析函数声明节点"""
        func_decl = decl.type

        # 返回类型
        return_type = self._get_type_string(func_decl.type)

        # 参数列表
        params = []
        is_variadic = False

        if func_decl.args:
            for param in func_decl.args.params:
                if isinstance(param, c_ast.EllipsisParam):
                    is_variadic = True
                    continue

                param_name = param.name if param.name else f'arg{len(params)}'
                param_type = self._get_type_string(param.type)

                params.append({
                    'name': param_name,
                    'type': param_type
                })

        return {
            'name': decl.name,
            'return_type': return_type,
            'params': params,
            'is_variadic': is_variadic
        }

    def _get_type_string(self, type_node) -> str:
        """从类型节点生成类型字符串"""
        try:
            # 使用CGenerator生成类型字符串
            type_str = self.generator.visit(type_node)
            # 清理额外的空格
            type_str = ' '.join(type_str.split())
            return type_str
        except:
            # Fallback
            return self._get_type_string_fallback(type_node)

    def _get_type_string_fallback(self, type_node) -> str:
        """Fallback方法生成类型字符串"""
        if isinstance(type_node, c_ast.TypeDecl):
            base = self._get_type_string_fallback(type_node.type)
            return base

        elif isinstance(type_node, c_ast.PtrDecl):
            base = self._get_type_string_fallback(type_node.type)
            return f"{base}*"

        elif isinstance(type_node, c_ast.ArrayDecl):
            base = self._get_type_string_fallback(type_node.type)
            if type_node.dim:
                dim = self.generator.visit(type_node.dim)
                return f"{base}[{dim}]"
            return f"{base}[]"

        elif isinstance(type_node, c_ast.FuncDecl):
            # 函数指针，简化为void*
            return "void*"

        elif isinstance(type_node, c_ast.IdentifierType):
            return ' '.join(type_node.names)

        elif isinstance(type_node, c_ast.Struct):
            name = type_node.name if type_node.name else 'anonymous'
            return f"struct {name}"

        elif isinstance(type_node, c_ast.Union):
            name = type_node.name if type_node.name else 'anonymous'
            return f"union {name}"

        else:
            return "int"  # 默认


def test_parser():
    """测试解析器"""
    parser = SourceParser()

    # 测试代码
    test_code = """
    void josee_thriftbox(union recouping_mppd *spearman_mingiest) {
        // function body
    }

    int test_func(int a, char* b, struct foo* c) {
        return 0;
    }
    """

    # 写入临时文件
    import tempfile
    with tempfile.NamedTemporaryFile(mode='w', suffix='.c', delete=False) as f:
        f.write(test_code)
        temp_file = f.name

    try:
        # 测试提取
        sig1 = parser.extract_function_signature(temp_file, 'josee_thriftbox')
        print("josee_thriftbox:", sig1)

        sig2 = parser.extract_function_signature(temp_file, 'test_func')
        print("test_func:", sig2)
    finally:
        os.unlink(temp_file)


if __name__ == '__main__':
    test_parser()
