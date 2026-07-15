

from pathlib import Path
from typing import List, Tuple

from utils.config import ConfigLoader
from utils.llvm_tools import extract_undefined_symbols
from utils.reporter import generate_stub_report
from core.classifier import SymbolClassifier
from core.bc_merger import BCMerger


class StubAnalyzer:
    """Stub需求分析器"""

    def __init__(self, config_dir: str):
        """初始化分析器

        Args:
            config_dir: 配置文件目录路径
        """
        # 加载配置
        config_loader = ConfigLoader(config_dir)
        self.libc_symbols, self.third_party_prefixes = config_loader.load_all()

        # 初始化子模块
        self.classifier = SymbolClassifier(self.libc_symbols, self.third_party_prefixes)
        self.bc_merger = BCMerger()

    def find_bc_files(self, sample_dir: str) -> Tuple[List[str], List[str]]:
        """扫描样本目录，查找BC文件

        Args:
            sample_dir: 样本目录路径

        Returns:
            (函数级BC列表, 文件级BC列表)
        """
        sample_path = Path(sample_dir)
        src_dir = sample_path / "src"

        if not src_dir.exists():
            raise FileNotFoundError(f"源码目录不存在: {src_dir}")

        # 查找所有BC文件
        all_bc_files = list(src_dir.rglob("*.bc"))

        # 分类：函数级 vs 文件级
        func_bc_files = [str(f) for f in all_bc_files if "/func_bc/" in str(f)]
        file_bc_files = [str(f) for f in all_bc_files if "/func_bc/" not in str(f)]

        print(f"找到 {len(func_bc_files)} 个函数级BC, {len(file_bc_files)} 个文件级BC")
        return func_bc_files, file_bc_files

    def analyze_sample(
        self,
        sample_dir: str,
        sample_id: str,
        output_dir: str,
        target_func_bc: str = None
    ) -> bool:
        """分析单个样本

        Args:
            sample_dir: 样本目录
            sample_id: 样本ID
            output_dir: 输出目录
            target_func_bc: 目标函数BC文件路径（可选）

        Returns:
            成功返回True，失败返回False
        """
        print(f"\n{'='*60}")
        print(f"分析样本: {sample_id}")
        print(f"样本目录: {sample_dir}")
        print(f"{'='*60}\n")

        # 创建输出目录
        sample_output_dir = Path(output_dir) / sample_id
        sample_output_dir.mkdir(parents=True, exist_ok=True)

        # 1. 查找BC文件
        try:
            func_bc_files, file_bc_files = self.find_bc_files(sample_dir)
        except Exception as e:
            print(f"查找BC文件失败: {e}")
            return False

        if not func_bc_files and not file_bc_files:
            print("错误: 未找到任何BC文件")
            return False

        # 2. 合并BC文件（智能策略）
        merged_bc_path = sample_output_dir / "merged.bc"

        if not self.bc_merger.merge(file_bc_files, func_bc_files, str(merged_bc_path)):
            return False

        # 3. 提取未定义符号
        print("正在提取未定义符号...")
        undefined_symbols = extract_undefined_symbols(str(merged_bc_path))

        if not undefined_symbols:
            print("警告: 未找到未定义符号")
        else:
            print(f"找到 {len(undefined_symbols)} 个未定义符号")

        # 4. 符号分类
        print("正在分类符号...")
        classified_symbols = self.classifier.classify(undefined_symbols)
        self.classifier.print_statistics(classified_symbols)

        # 5. ✅ 如果提供了目标函数BC，额外分析其依赖
        if target_func_bc:
            print(f"\n正在分析目标函数BC: {target_func_bc}")
            target_requirements = self._analyze_target_func_bc(target_func_bc)

            if target_requirements:
                classified_symbols = self._merge_requirements(classified_symbols, target_requirements)
                print(f"合并目标函数依赖: {len(target_requirements.get('string_constants', []))} 个字符串, "
                      f"{len(target_requirements.get('functions', []))} 个函数")

        # 6. 生成JSON报告
        json_path = sample_output_dir / "stub_requirements.json"
        generate_stub_report(sample_id, classified_symbols, str(json_path))
        print(f"生成报告: {json_path}")

        print(f"\n✓ 样本分析完成: {sample_id}\n")
        return True

    def _analyze_target_func_bc(self, target_bc: str) -> dict:
        """分析目标函数BC的符号依赖

        提取字符串常量和额外的函数依赖

        Args:
            target_bc: 目标函数BC文件路径

        Returns:
            {
                'string_constants': ['.str.5', '.str.6', ...],
                'functions': ['stonesoup_printf', ...]
            }
        """
        try:
            # 提取未定义符号
            undefined = extract_undefined_symbols(target_bc)

            if not undefined:
                print(f"  警告: 目标BC中未找到未定义符号")
                return {}

            # 分类：字符串常量 vs 函数/变量
            string_constants = [s for s in undefined if s.startswith('.str.')]
            functions = [s for s in undefined if not s.startswith('.str.')]

            print(f"  找到 {len(string_constants)} 个字符串常量")
            print(f"  找到 {len(functions)} 个函数/变量")

            return {
                'string_constants': string_constants,
                'functions': functions
            }

        except Exception as e:
            print(f"  错误: 分析目标函数BC失败: {e}")
            return {}

    def _merge_requirements(self, base_symbols: dict, target_requirements: dict) -> dict:
        """合并基础符号和目标函数依赖

        Args:
            base_symbols: 基础分类结果（来自merged.bc）
            target_requirements: 目标函数依赖（来自target_func_bc）

        Returns:
            合并后的分类结果
        """
        result = base_symbols.copy()

        # 合并字符串常量到 ignored 类别
        string_constants = target_requirements.get('string_constants', [])
        if string_constants:
            if 'ignored' not in result:
                result['ignored'] = []
            result['ignored'].extend(string_constants)
            # 去重
            result['ignored'] = list(set(result['ignored']))

        # 合并函数到 project_internal 类别（假设是项目内部函数）
        functions = target_requirements.get('functions', [])
        if functions:
            # 对这些函数进行分类
            classified = self.classifier.classify(set(functions))

            # 合并各类别
            for category, symbols in classified.items():
                if category not in result:
                    result[category] = []
                result[category].extend(symbols)
                # 去重
                result[category] = list(set(result[category]))

        return result
