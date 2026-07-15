"""
LLVM工具封装模块

提供LLVM工具链的Python接口：
- llvm-link：BC文件链接
- llvm-nm：符号提取
"""

import subprocess
from typing import List, Set


# LLVM工具路径配置
LLVM_LINK = "/tmp/llvm-130-install_O_D_A/bin/llvm-link"
LLVM_NM = "/tmp/llvm-130-install_O_D_A/bin/llvm-nm"


def run_llvm_link(bc_files: List[str], output_path: str, timeout: int = 300) -> bool:
    """使用llvm-link链接BC文件

    Args:
        bc_files: BC文件路径列表
        output_path: 输出文件路径
        timeout: 超时时间（秒），默认300秒

    Returns:
        成功返回True，失败返回False
    """
    if not bc_files:
        print("错误: 没有BC文件需要链接")
        return False

    cmd = [LLVM_LINK] + bc_files + ["-o", output_path]

    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout
        )

        if result.returncode != 0:
            return False

        return True

    except subprocess.TimeoutExpired:
        print(f"  ✗ llvm-link超时（{timeout}秒）")
        return False
    except Exception as e:
        print(f"  ✗ llvm-link执行错误: {e}")
        return False


def run_llvm_nm(bc_file: str, timeout: int = 60) -> str:
    """使用llvm-nm提取符号信息

    Args:
        bc_file: BC文件路径
        timeout: 超时时间（秒），默认60秒

    Returns:
        llvm-nm的输出文本，失败返回空字符串
    """
    try:
        result = subprocess.run(
            [LLVM_NM, bc_file],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout
        )

        if result.returncode != 0:
            print(f"llvm-nm失败: {result.stderr}")
            return ""

        return result.stdout

    except subprocess.TimeoutExpired:
        print(f"llvm-nm超时（{timeout}秒）")
        return ""
    except Exception as e:
        print(f"llvm-nm执行错误: {e}")
        return ""


def extract_undefined_symbols(bc_file: str) -> Set[str]:
    """从BC文件中提取未定义符号

    Args:
        bc_file: BC文件路径

    Returns:
        未定义符号集合（标记为'U'的符号）
    """
    nm_output = run_llvm_nm(bc_file)

    if not nm_output:
        return set()

    # 解析llvm-nm输出，提取 'U' 标记的符号
    undefined_symbols = set()
    for line in nm_output.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[0] == 'U':
            symbol = parts[1]
            undefined_symbols.add(symbol)

    return undefined_symbols
