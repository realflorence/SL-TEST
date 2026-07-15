"""
配置加载模块

负责加载和管理配置文件：
- libc_symbols.txt：C标准库函数白名单
- third_party_prefixes.txt：第三方库前缀规则
"""

from pathlib import Path
from typing import Set, List


class ConfigLoader:
    """配置加载器"""

    def __init__(self, config_dir: str):
        """初始化配置加载器

        Args:
            config_dir: 配置文件目录路径
        """
        self.config_dir = Path(config_dir)

    def load_libc_symbols(self) -> Set[str]:
        """加载libc函数白名单

        从 libc_symbols.txt 加载C标准库函数名称

        Returns:
            libc函数名称集合
        """
        symbols = set()
        libc_file = self.config_dir / "libc_symbols.txt"

        if not libc_file.exists():
            print(f"警告: libc符号文件不存在: {libc_file}")
            return symbols

        with open(libc_file, 'r') as f:
            for line in f:
                line = line.strip()
                # 跳过空行和注释
                if line and not line.startswith('#'):
                    symbols.add(line)

        print(f"加载了 {len(symbols)} 个libc符号")
        return symbols

    def load_third_party_prefixes(self) -> List[str]:
        """加载第三方库前缀规则

        从 third_party_prefixes.txt 加载前缀匹配规则

        Returns:
            前缀字符串列表
        """
        prefixes = []
        prefix_file = self.config_dir / "third_party_prefixes.txt"

        if not prefix_file.exists():
            print(f"警告: 前缀规则文件不存在: {prefix_file}")
            return prefixes

        with open(prefix_file, 'r') as f:
            for line in f:
                line = line.strip()
                # 跳过空行和注释
                if line and not line.startswith('#'):
                    prefixes.append(line)

        print(f"加载了 {len(prefixes)} 个第三方库前缀")
        return prefixes

    def load_all(self) -> tuple[Set[str], List[str]]:
        """加载所有配置

        Returns:
            (libc符号集合, 第三方库前缀列表)
        """
        libc_symbols = self.load_libc_symbols()
        third_party_prefixes = self.load_third_party_prefixes()
        return libc_symbols, third_party_prefixes
