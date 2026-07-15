#!/usr/bin/env python3

import json
import argparse
import sys
import time
import os
from pathlib import Path
from typing import Dict, List
import subprocess

# 添加项目根目录到 Python 路径
sys.path.insert(0, str(Path(__file__).parent.parent))

from core.harness_builder import HarnessBuilder
from utils.llvm_ir_parser import LLVMIRParser
from analyzers.source_parser import SourceParser
from analyzers.gep_analyzer import GEPAnalyzer
from analyzers.struct_extractor import StructExtractor


class BatchHarnessGenerator:
    """批量 Harness 生成器"""

    def __init__(self, output_dir: str):
        """
        初始化批量生成器

        Args:
            output_dir: 输出目录
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        self.builder = HarnessBuilder()
        self.parser = LLVMIRParser()
        self.source_parser = SourceParser()  # 源码解析器
        self.gep_analyzer = GEPAnalyzer()    # GEP 负偏移分析器
        self.struct_extractor = StructExtractor()  # 结构体提取器

        # 配置定义
        self.configurations = {
            'P0': {
                'enable_static_analysis': True,
                'enable_constraints': False,
                'description': '基准配置（GEP + 结构体）'
            },
            'P1_constraints': {
                'enable_static_analysis': True,
                'enable_constraints': True,
                'description': 'P0 + 约束生成'
            },
            # 'P1_full': {
            #     'enable_static_analysis': True,
            #     'enable_constraints': True,
            #     # 'enable_memory_analysis': True,  # 暂时注释掉，内存分析还在开发中
            #     'description': 'P0 + 约束 + 内存分析'
            # }
        }

        # 结果统计
        self.results = {
            'total_samples': 0,
            'total_configurations': 0,
            'successful': 0,
            'failed': 0,
            'samples': []
        }

    def extract_function_signature(self, bc_file: str, function_name: str) -> Dict:
        """
        提取函数签名（优先从源码，fallback到LLVM IR）

        Args:
            bc_file: BC 文件路径
            function_name: 函数名

        Returns:
            函数签名字典（包含负偏移信息）
        """
        # 策略1: 优先从源码提取（准确！）
        signature = None
        source_file = self.source_parser.find_source_file(bc_file, function_name)
        if source_file:
            print(f"   ✓ 找到源文件: {Path(source_file).name}")
            signature = self.source_parser.extract_function_signature(source_file, function_name)
            if signature:
                print(f"   ✓ 从源码提取签名成功")
            else:
                print(f"   ⚠ 源码解析失败，尝试LLVM IR")

        # 策略2: Fallback到LLVM IR提取
        if not signature:
            print(f"   ⚠ 使用LLVM IR提取（可能不够准确）")
            signature = self._extract_from_llvm_ir(bc_file, function_name)

        if signature:
            negative_offsets = self.gep_analyzer.analyze(bc_file, function_name)
            if negative_offsets:
                print(f"✓ 检测到负偏移: {negative_offsets}")
                signature['negative_offsets'] = negative_offsets
            else:
                signature['negative_offsets'] = {}

            struct_defs = self.struct_extractor.extract(bc_file, function_name)
            if struct_defs:
                print(f"✓ 提取到 {len(struct_defs)} 个结构体定义")
                signature['struct_definitions'] = struct_defs
            else:
                signature['struct_definitions'] = {}

        return signature

    def _extract_from_llvm_ir(self, bc_file: str, function_name: str) -> Dict:
        """
        从LLVM IR提取函数签名（fallback方法）

        Args:
            bc_file: BC 文件路径
            function_name: 函数名

        Returns:
            函数签名字典
        """
        try:
            # 读取 IR
            ir_text = self.parser.load_ir_text(bc_file)

            # 查找函数定义
            import re
            # 匹配: define ... @function_name(...) {
            pattern = rf'define\s+[^@]*@{re.escape(function_name)}\s*\(([^)]*)\)'
            match = re.search(pattern, ir_text)

            if not match:
                print(f"   ⚠️  未找到函数定义: {function_name}")
                return None

            params_str = match.group(1)

            # 解析参数
            params = []
            if params_str.strip():
                for i, param in enumerate(params_str.split(',')):
                    param = param.strip()
                    if not param:
                        continue

                    # 提取类型和名称
                    parts = param.split()
                    if len(parts) >= 2:
                        param_type = ' '.join(parts[:-1])
                        param_name = parts[-1]

                        # 转换 LLVM 类型到 C 类型（简化版）
                        c_type = self._llvm_type_to_c(param_type)

                        if c_type == 'void':
                            c_type = 'char*'
                            print(f"   ⚠ 参数 {i} 类型无法识别，使用 char* 替代")

                        # 使用合法的 C 标识符作为参数名
                        # LLVM IR 参数名如 %0, %1 不是合法的 C 标识符
                        params.append({
                            'name': f'arg{i}',  # 修复: 使用 arg0, arg1, arg2...
                            'type': c_type
                        })

            # 提取返回类型
            return_pattern = rf'define\s+([^@]*?)\s*@{re.escape(function_name)}'
            return_match = re.search(return_pattern, ir_text)

            if return_match:
                return_type = return_match.group(1).strip()
                c_return_type = self._llvm_type_to_c(return_type)
            else:
                c_return_type = 'void'

            signature = {
                'name': function_name,
                'return_type': c_return_type,
                'params': params,
                'is_variadic': False
            }

            return signature

        except Exception as e:
            print(f"   ❌ 提取函数签名失败: {e}")
            return None

    def _llvm_type_to_c(self, llvm_type: str) -> str:
        """
        将 LLVM 类型转换为 C 类型（简化版）

        Args:
            llvm_type: LLVM 类型

        Returns:
            C 类型
        """
        llvm_type = llvm_type.strip()

        # 移除 LLVM 属性（如 dso_local, linkonce_odr, local_unnamed_addr 等）
        llvm_attrs = [
            'dso_local', 'linkonce_odr', 'local_unnamed_addr',
            'weak', 'weak_odr', 'available_externally', 'linkonce',
            'common', 'appending', 'extern_weak', 'private', 'internal',
            'hidden', 'protected', 'default', 'unnamed_addr',
            'zeroext', 'signext', 'inreg', 'byval', 'sret',
            'noalias', 'nocapture', 'nest', 'returned', 'nonnull'
        ]
        for attr in llvm_attrs:
            llvm_type = llvm_type.replace(attr, '')
        llvm_type = ' '.join(llvm_type.split())  # 清理多余空格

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

        # 检查是否是指针
        if llvm_type.endswith('*'):
            base_type = llvm_type[:-1].strip()
            if base_type in type_map:
                return type_map[base_type] + '*'
            elif base_type.startswith('%'):
                # 结构体/联合体指针 - 移除%前缀并转换格式
                c_type = self._convert_struct_type(base_type)
                return c_type + '*'
            else:
                return 'void*'

        # 基本类型
        if llvm_type in type_map:
            return type_map[llvm_type]

        # 结构体/联合体
        if llvm_type.startswith('%'):
            return self._convert_struct_type(llvm_type)

        # 默认
        return 'int'

    def _convert_struct_type(self, llvm_type: str) -> str:
        """
        转换LLVM结构体/联合体类型为C类型

        Args:
            llvm_type: LLVM类型 (如 %struct.foo, %union.bar, %class.baz)

        Returns:
            C类型 (如 struct foo, union bar, struct baz)
        """
        # 移除 % 前缀
        if llvm_type.startswith('%'):
            llvm_type = llvm_type[1:]

        # 转换 %struct.xxx -> struct xxx
        if llvm_type.startswith('struct.'):
            return 'struct ' + llvm_type[7:]  # 去掉 "struct."
        # 转换 %union.xxx -> union xxx
        elif llvm_type.startswith('union.'):
            return 'union ' + llvm_type[6:]  # 去掉 "union."
        # 转换 %class.xxx -> struct xxx (C++的class在C中用struct)
        elif llvm_type.startswith('class.'):
            return 'struct ' + llvm_type[6:]  # 去掉 "class."
        else:
            # 未知的复合类型，当作struct处理
            return 'struct ' + llvm_type

    def generate_harness(
        self,
        sample: Dict,
        config_name: str,
        config: Dict
    ) -> Dict:
        """
        为单个样本生成 harness

        Args:
            sample: 样本信息
            config_name: 配置名称
            config: 配置字典

        Returns:
            生成结果
        """
        result = {
            'sample_id': sample['sample_id'],
            'function_name': sample['function_name'],
            'config': config_name,
            'success': False,
            'time': 0,
            'error': None,
            'harness_file': None
        }

        try:
            print(f"   🔧 生成 {config_name} 配置...")

            start_time = time.time()

            # 提取函数签名
            signature = self.extract_function_signature(
                sample['bc_file_full'],
                sample['function_name']
            )

            if not signature:
                result['error'] = '无法提取函数签名'
                return result

            # 生成 harness（过滤掉 description）
            build_params = {k: v for k, v in config.items() if k != 'description'}
            harness_code = self.builder.build(
                signature,
                bc_file=sample['bc_file_full'],
                **build_params
            )

            # 保存 harness
            output_file = self.output_dir / f"{sample['sample_id']}_{config_name}_harness.c"
            with open(output_file, 'w') as f:
                f.write(harness_code)

            result['success'] = True
            result['time'] = time.time() - start_time
            result['harness_file'] = str(output_file)

            print(f"      ✅ 生成成功 ({result['time']:.2f}s)")
            print(f"      📄 {output_file}")

        except Exception as e:
            result['error'] = str(e)
            result['time'] = time.time() - start_time
            print(f"      ❌ 生成失败: {e}")

        return result

    def process_sample(self, sample: Dict, configs: List[str]) -> Dict:
        """
        处理单个样本

        Args:
            sample: 样本信息
            configs: 配置列表

        Returns:
            样本处理结果
        """
        print(f"\n{'='*70}")
        print(f"📦 处理样本: {sample['function_name']}")
        print(f"   Sample ID: {sample['sample_id']}")
        print(f"   BC 文件: {sample['bc_file_full']}")

        if sample.get('has_vulnerability'):
            print(f"   🔴 有漏洞: {sample.get('cwe_id')} - {sample.get('cwe_name')}")
        else:
            print(f"   🟢 无漏洞")

        sample_result = {
            'sample_id': sample['sample_id'],
            'function_name': sample['function_name'],
            'has_vulnerability': sample.get('has_vulnerability', False),
            'cwe_id': sample.get('cwe_id', ''),
            'configurations': []
        }

        # 为每个配置生成 harness
        for config_name in configs:
            if config_name not in self.configurations:
                print(f"   ⚠️  未知配置: {config_name}")
                continue

            config = self.configurations[config_name]

            result = self.generate_harness(sample, config_name, config)
            sample_result['configurations'].append(result)

            if result['success']:
                self.results['successful'] += 1
            else:
                self.results['failed'] += 1

            self.results['total_configurations'] += 1

        return sample_result

    def process_all_samples(self, samples_file: str, configs: List[str]):
        """
        处理所有样本

        Args:
            samples_file: 样本 JSON 文件
            configs: 配置列表
        """
        print(f"📖 加载测试样本: {samples_file}")

        with open(samples_file, 'r') as f:
            data = json.load(f)

        all_samples = data['vulnerable'] + data['benign']
        self.results['total_samples'] = len(all_samples)

        print(f"\n✅ 加载了 {len(all_samples)} 个样本")
        print(f"   - 有漏洞: {len(data['vulnerable'])} 个")
        print(f"   - 无漏洞: {len(data['benign'])} 个")
        print(f"\n🎯 配置列表:")
        for config_name in configs:
            if config_name in self.configurations:
                print(f"   - {config_name}: {self.configurations[config_name]['description']}")

        # 处理每个样本
        for sample in all_samples:
            sample_result = self.process_sample(sample, configs)
            self.results['samples'].append(sample_result)

        # 保存结果
        results_file = self.output_dir / 'harness_generation_results.json'
        with open(results_file, 'w') as f:
            json.dump(self.results, f, indent=2)

        print(f"\n{'='*70}")
        print(f"📊 批量生成完成！")
        print(f"{'='*70}")
        print(f"总样本数: {self.results['total_samples']}")
        print(f"总配置数: {self.results['total_configurations']}")
        print(f"成功: {self.results['successful']}")
        print(f"失败: {self.results['failed']}")
        print(f"成功率: {self.results['successful'] / self.results['total_configurations'] * 100:.1f}%")
        print(f"\n💾 结果已保存到: {results_file}")


def main():
    parser = argparse.ArgumentParser(
        description='批量生成 harness 代码',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    parser.add_argument(
        '--samples',
        required=True,
        help='测试样本 JSON 文件'
    )
    parser.add_argument(
        '--output-dir',
        required=True,
        help='输出目录'
    )
    parser.add_argument(
        '--config',
        nargs='+',
        default=['all'],
        choices=['all', 'P0', 'P1_constraints', 'P1_full'],
        help='配置列表（默认: all）'
    )

    args = parser.parse_args()

    # 解析配置
    if 'all' in args.config:
        configs = ['P0', 'P1_constraints']  # P1_full 暂时注释掉
    else:
        configs = args.config

    # 创建生成器
    generator = BatchHarnessGenerator(args.output_dir)

    # 处理所有样本
    generator.process_all_samples(args.samples, configs)

    print(f"\n✅ 完成！")


if __name__ == '__main__':
    main()
