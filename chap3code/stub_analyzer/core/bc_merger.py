

from typing import List
from utils.llvm_tools import run_llvm_link


class BCMerger:
    """BC文件合并器"""

    def merge(
        self,
        file_bc_files: List[str],
        func_bc_files: List[str],
        output_path: str
    ) -> bool:
        """合并BC文件（智能策略）

        策略：
        1. 优先使用文件级BC（更完整）
        2. 如果有符号冲突，只使用文件级BC
        3. 如果没有文件级BC，则使用函数级BC

        Args:
            file_bc_files: 文件级BC列表
            func_bc_files: 函数级BC列表
            output_path: 输出文件路径

        Returns:
            成功返回True，失败返回False
        """
        if not file_bc_files and not func_bc_files:
            print("错误: 没有BC文件需要合并")
            return False

        # 策略1: 先尝试合并文件级BC + 函数级BC
        if file_bc_files and func_bc_files:
            print(f"尝试合并 {len(file_bc_files)} 个文件级BC + {len(func_bc_files)} 个函数级BC...")
            all_bc_files = file_bc_files + func_bc_files

            if run_llvm_link(all_bc_files, output_path):
                print("  ✓ 合并成功!")
                return True

            print("  → 检测到符号冲突，仅使用文件级BC")

        # 策略2: 如果有冲突，只使用文件级BC
        if file_bc_files:
            print(f"合并 {len(file_bc_files)} 个文件级BC...")
            if run_llvm_link(file_bc_files, output_path):
                print("  ✓ 合并成功!")
                return True

        # 策略3: 如果文件级BC失败或不存在，使用函数级BC
        if func_bc_files:
            print(f"合并 {len(func_bc_files)} 个函数级BC...")
            if run_llvm_link(func_bc_files, output_path):
                print("  ✓ 合并成功!")
                return True

        print("错误: 所有链接策略均失败")
        return False
