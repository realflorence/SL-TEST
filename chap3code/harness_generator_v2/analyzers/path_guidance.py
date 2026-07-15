
import re
from pathlib import Path
from typing import List, Tuple, Dict


class PathGuidanceInstrumentor:
    """路径引导插桩器"""

    def __init__(self):
        self.distance_var = "__vuln_distance"

    def analyze_path_to_vulnerability(
        self,
        source_file: str,
        func_start_line: int,
        func_end_line: int,
        vuln_lines: List[int]
    ) -> List[Tuple[int, str, int]]:
        """分析从函数入口到漏洞点的路径

        Returns:
            List of (line_num, code_type, distance)
            - line_num: 要插桩的行号
            - code_type: 代码类型 ('if', 'loop', 'call', etc.)
            - distance: 到漏洞的估计距离
        """
        source_path = Path(source_file)
        if not source_path.exists():
            return []

        with open(source_path, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()

        # 提取函数体
        func_lines = lines[func_start_line-1:func_end_line]
        first_vuln_line = min(vuln_lines)
        vuln_idx_in_func = first_vuln_line - func_start_line

        guidance_points = []

        # 扫描函数体，找到关键控制流点
        for i, line in enumerate(func_lines):
            absolute_line = func_start_line + i

            # 跳过漏洞行及其后面的代码
            if absolute_line >= first_vuln_line:
                break

            line_stripped = line.strip()

            # 计算相对距离（距离漏洞还有多少行）
            distance_to_vuln = vuln_idx_in_func - i

            # 检测 if 语句
            if re.match(r'\bif\s*\(', line_stripped):
                guidance_points.append((absolute_line, 'if', distance_to_vuln))

            # 检测循环
            elif re.match(r'\b(for|while)\s*\(', line_stripped):
                guidance_points.append((absolute_line, 'loop', distance_to_vuln))

            # 检测函数调用（非空行且包含函数调用特征）
            elif '(' in line_stripped and ')' in line_stripped and not line_stripped.startswith('//'):
                # 跳过一些常见的非函数调用语句
                if not any(keyword in line_stripped for keyword in ['if', 'while', 'for', 'switch', 'return']):
                    guidance_points.append((absolute_line, 'call', distance_to_vuln))

        return guidance_points

    def generate_guidance_code(
        self,
        code_type: str,
        distance: int,
        indent: str = ""
    ) -> str:
        """生成引导代码

        Args:
            code_type: 代码类型
            distance: 到目标的距离
            indent: 缩进字符串

        Returns:
            插桩代码
        """
        # 距离越小，越接近目标
        if code_type == 'if':
            return (
                f"{indent}/* [GUIDANCE] Distance to vuln: {distance} lines */\n"
                f"{indent}if ({self.distance_var} > {distance}) {self.distance_var} = {distance};\n"
            )
        elif code_type == 'loop':
            return (
                f"{indent}/* [GUIDANCE] Entering loop, distance: {distance} */\n"
                f"{indent}{self.distance_var} = {distance};\n"
            )
        elif code_type == 'call':
            # 函数调用后更新距离
            return (
                f"{indent}/* [GUIDANCE] After call, distance: {distance} */\n"
                f"{indent}{self.distance_var} = {distance};\n"
            )
        else:
            return f"{indent}{self.distance_var} = {distance};\n"

    def instrument_with_guidance(
        self,
        source_file: str,
        func_start_line: int,
        func_end_line: int,
        vuln_lines: List[int],
        output_file: str,
        insert_frequency: str = "sparse"  # "sparse", "medium", "dense"
    ) -> str:
        """使用路径引导进行插桩

        Args:
            source_file: 源文件路径
            func_start_line: 函数起始行
            func_end_line: 函数结束行
            vuln_lines: 漏洞行号列表
            output_file: 输出文件路径
            insert_frequency: 插桩频率
                - "sparse": 只在关键分支点插桩（推荐，开销小）
                - "medium": 在分支和循环点插桩
                - "dense": 在所有可能的点插桩（可能影响性能）

        Returns:
            插桩后的代码
        """
        source_path = Path(source_file)
        if not source_path.exists():
            raise FileNotFoundError(f"源文件不存在: {source_file}")

        with open(source_path, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()

        # 分析引导点
        guidance_points = self.analyze_path_to_vulnerability(
            source_file, func_start_line, func_end_line, vuln_lines
        )

        # 根据频率过滤引导点
        if insert_frequency == "sparse":
            # 只保留 if 语句
            guidance_points = [(l, t, d) for l, t, d in guidance_points if t == 'if']
        elif insert_frequency == "medium":
            # 保留 if 和 loop
            guidance_points = [(l, t, d) for l, t, d in guidance_points if t in ['if', 'loop']]
        # dense: 保留所有点

        # 按行号倒序插入（避免行号错位）
        for line_num, code_type, distance in sorted(guidance_points, reverse=True):
            idx = line_num - 1
            if 0 <= idx < len(lines):
                current_line = lines[idx]
                indent = ' ' * (len(current_line) - len(current_line.lstrip()))

                # 生成引导代码
                guidance_code = self.generate_guidance_code(code_type, distance, indent)

                # 插入到当前行之后（对于 if/loop，插入到分支内部）
                if code_type in ['if', 'loop']:
                    # 找到下一个 '{' 或语句
                    next_idx = idx + 1
                    if next_idx < len(lines):
                        next_line = lines[next_idx].strip()
                        if next_line.startswith('{'):
                            # 插入到 { 之后
                            lines.insert(next_idx + 1, guidance_code)
                        else:
                            # 单行语句，插入到当前行之后
                            lines.insert(next_idx, guidance_code)
                else:
                    # 插入到当前行之后
                    lines.insert(idx + 1, guidance_code)

        # 在漏洞点插入验证代码
        for line_num in sorted(vuln_lines, reverse=True):
            idx = line_num - 1
            if 0 <= idx < len(lines):
                current_line = lines[idx]
                indent = ' ' * (len(current_line) - len(current_line.lstrip()))

                vuln_code = (
                    f"{indent}/* === VULNERABILITY REACHED (GUIDED) === */\n"
                    f"{indent}{self.distance_var} = 0;  /* Mark as reached */\n"
                    f"{indent}klee_assert(0);  /* Verify */\n"
                )
                lines.insert(idx, vuln_code)

        # 添加头文件
        header = (
            "#include <klee/klee.h>\n"
            "\n"
            "/* Path guidance: distance to vulnerability */\n"
            f"static volatile int {self.distance_var} = 999;\n"
            "\n"
        )
        lines.insert(0, header)

        # 写入文件
        instrumented_code = ''.join(lines)
        output_path = Path(output_file)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(instrumented_code)

        print(f"✅ 路径引导插桩完成")
        print(f"   引导点数量: {len(guidance_points)}")
        print(f"   漏洞验证点: {len(vuln_lines)}")
        print(f"   输出文件: {output_file}")

        return instrumented_code


# 示例用法
if __name__ == "__main__":
    import sys
    from pathlib import Path

    # 添加父目录到路径
    sys.path.insert(0, str(Path(__file__).parent.parent))

    from analyzers.vulnerability_instrumentor import VulnerabilityInstrumentor

    # 获取漏洞信息
    instrumentor = VulnerabilityInstrumentor()
    vuln_info = instrumentor.get_vulnerability_info("149268-v1.0.0", "laders_bashlyks")

    if vuln_info:
        print(f"样本: {vuln_info.sample_id}")
        print(f"函数: {vuln_info.function_name} (L{vuln_info.line_start}-L{vuln_info.line_end})")
        print(f"漏洞行: {vuln_info.vulnerable_lines}")

        # 使用路径引导插桩
        source_file = Path("/home/data") / vuln_info.source_file
        if source_file.exists():
            guidance = PathGuidanceInstrumentor()
            guidance.instrument_with_guidance(
                str(source_file),
                vuln_info.line_start,
                vuln_info.line_end,
                vuln_info.vulnerable_lines,
                "/tmp/test_guidance.c",
                insert_frequency="sparse"
            )
