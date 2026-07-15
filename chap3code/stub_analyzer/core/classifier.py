

from typing import Set, List, Dict


class SymbolClassifier:
    """符号分类器"""

    def __init__(self, libc_symbols: Set[str], third_party_prefixes: List[str]):
        """初始化分类器

        Args:
            libc_symbols: libc函数白名单
            third_party_prefixes: 第三方库前缀规则
        """
        self.libc_symbols = libc_symbols
        self.third_party_prefixes = third_party_prefixes

    def classify(self, symbols: Set[str]) -> Dict[str, List[str]]:
        """符号分类

        分类规则：
        1. ignored: __开头、llvm.开头、.str开头（字符串常量）
        2. libc: 白名单匹配
        3. third_party: 前缀匹配
        4. project_internal: 其他（兜底）

        Args:
            symbols: 未定义符号集合

        Returns:
            分类后的符号字典
        """
        classified = {
            "libc": [],
            "third_party": [],
            "project_internal": [],
            "ignored": []
        }

        for symbol in symbols:
            # 1. ignored: __ 或 llvm. 开头，或字符串常量 .str*
            if (symbol.startswith("__") or
                symbol.startswith("llvm.") or
                symbol.startswith(".str")):
                classified["ignored"].append(symbol)

            # 2. libc: 白名单匹配
            elif symbol in self.libc_symbols:
                classified["libc"].append(symbol)

            # 3. third_party: 前缀匹配
            elif any(symbol.startswith(prefix) for prefix in self.third_party_prefixes):
                classified["third_party"].append(symbol)

            # 4. project_internal: 其他
            else:
                classified["project_internal"].append(symbol)

        # 排序（保证可重复性）
        for category in classified:
            classified[category].sort()

        return classified

    def print_statistics(self, classified: Dict[str, List[str]]) -> None:
        """打印分类统计信息

        Args:
            classified: 分类后的符号字典
        """
        print(f"  libc: {len(classified['libc'])}")
        print(f"  third_party: {len(classified['third_party'])}")
        print(f"  project_internal: {len(classified['project_internal'])}")
        print(f"  ignored: {len(classified['ignored'])}")
