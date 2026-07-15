
import re
from typing import List, Tuple, Dict


def strip_comments_preserve_lines(text: str) -> Tuple[List[str], Dict[int, int]]:
    """
    去除 C/C++ 注释和空行，保留原始行号映射

    Args:
        text: 原始代码文本

    Returns:
        (cleaned_lines, line_mapping)
        - cleaned_lines: 清理后的代码行（非空）
        - line_mapping: {清理后行号(1-based): 原始行号(1-based)}
    """
    # 去除块注释和行注释
    no_block = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    no_line = re.sub(r"//.*", "", no_block)

    raw_lines = no_line.splitlines()

    cleaned_lines = []
    line_mapping = {}
    cleaned_idx = 1  # 清理后的行号（从1开始）

    for original_idx, line in enumerate(raw_lines, start=1):
        stripped = line.rstrip()
        if stripped:  # 非空行
            cleaned_lines.append(stripped)
            line_mapping[cleaned_idx] = original_idx
            cleaned_idx += 1

    return cleaned_lines, line_mapping


def format_code_with_line_numbers(lines: List[str],
                                   line_mapping: Dict[int, int],
                                   show_mapping: bool = True) -> str:
    """
    格式化代码，添加行号（显示原始行号）

    Args:
        lines: 清理后的代码行
        line_mapping: 行号映射表
        show_mapping: 是否显示映射关系（用于调试）

    Returns:
        格式化后的代码字符串
    """
    formatted = []

    for cleaned_idx, line in enumerate(lines, start=1):
        original_line = line_mapping.get(cleaned_idx, cleaned_idx)
        formatted.append(f"{original_line:4d} | {line}")

    return "\n".join(formatted)


def extract_code_snippet(text: str,
                        start_line: int,
                        end_line: int,
                        context_lines: int = 5) -> Tuple[str, Dict[int, int]]:
    """
    提取代码片段（带上下文），保留行号映射

    Args:
        text: 原始代码
        start_line: 起始行号（原始）
        end_line: 结束行号（原始）
        context_lines: 上下文行数

    Returns:
        (formatted_code, line_mapping)
    """
    lines = text.splitlines()

    # 计算范围（带上下文）
    actual_start = max(1, start_line - context_lines)
    actual_end = min(len(lines), end_line + context_lines)

    # 提取片段
    snippet = "\n".join(lines[actual_start-1:actual_end])

    # 清理注释
    cleaned_lines, line_mapping = strip_comments_preserve_lines(snippet)

    # 调整映射为全局行号
    adjusted_mapping = {
        cleaned_idx: original_idx + actual_start - 1
        for cleaned_idx, original_idx in line_mapping.items()
    }

    return format_code_with_line_numbers(cleaned_lines, adjusted_mapping), adjusted_mapping


if __name__ == '__main__':
    # 测试代码
    test_code = """// This is a comment
int foo() {
    /* Block comment */
    int x = 10; // inline comment

    return x;
}

// Another comment
int bar() {
    return 0;
}"""

    print("=== 测试1: 完整代码清理 ===")
    cleaned, mapping = strip_comments_preserve_lines(test_code)
    print(format_code_with_line_numbers(cleaned, mapping))
    print(f"\n行号映射: {mapping}")

    print("\n=== 测试2: 提取片段 ===")
    snippet, snippet_mapping = extract_code_snippet(test_code, 3, 6, context_lines=2)
    print(snippet)
    print(f"\n行号映射: {snippet_mapping}")
