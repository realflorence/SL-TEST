#!/usr/bin/env python3

import csv
import json
import argparse
import subprocess
import sys
import os
import time
import shlex
import gc
import signal
from pathlib import Path
from typing import List, Dict, Optional
from datetime import datetime

# 添加脚本路径
sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, '/home/exp2zsm/scripts')

from analyze_function_coverage import parse_istats, analyze_function, analyze_paths, count_test_cases


class E2ETestRunnerV2:
    """增强版端到端测试运行器"""

    LABEL_FILE = '/home/data/datasets/openssl_function_labels_llvm13.csv'
    WORK_DIR = '/home/exp2zsm/harness_generator_v2/test_results/e2e_tests'
    TEST_SCRIPT = '/home/exp2zsm/harness_generator_v2/scripts/test_single_func.sh'
    KLEE_RUNS_DIR = '/home/exp2zsm/harness_generator_v2/test_results/klee_runs'

    # 资源管理配置
    MEMORY_WARNING_THRESHOLD_GB = 10  # 可用内存低于此值时警告
    MEMORY_CRITICAL_THRESHOLD_GB = 6  # 可用内存低于此值时暂停并清理
    CLEANUP_INTERVAL = 10  # 每N个测试后清理一次
    MAX_KLEE_RUNS_GB = 5  # KLEE 运行目录最大大小

    def __init__(self, work_dir: str = None,
                 stub_type: str = 'baseline',
                 klee_max_time: int = 60,
                 klee_max_mem: int = 2048,
                 klee_timeout: int = 90,
                 klee_flags: str = '',
                 use_safe_wrapper: bool = True,  
                 cleanup_failed: bool = True,
                 cleanup_mode: str = 'compile_failed_only'):
        self.work_dir = Path(work_dir or self.WORK_DIR)
        self.work_dir.mkdir(parents=True, exist_ok=True)

        # KLEE配置
        self.stub_type = stub_type
        self.klee_max_time = klee_max_time
        self.klee_max_mem = klee_max_mem
        self.klee_timeout = klee_timeout
        self.klee_flags = klee_flags

        # 资源管理配置
        self.use_safe_wrapper = use_safe_wrapper
        self.cleanup_failed = cleanup_failed
        self.cleanup_mode = cleanup_mode  # none, compile_failed_only, no_testcase, all_failed
        self.test_count_since_cleanup = 0

        # 结果文件
        self.results_file = self.work_dir / 'e2e_results_v2.json'
        self.results_csv = self.work_dir / 'e2e_results_v2.csv'
        self.checkpoint_file = self.work_dir / 'checkpoint.json'
        self.error_log_file = self.work_dir / 'error_log.txt'

        # CSV 表头
        self.csv_headers = [
            'sample_id', 'function_name', 'has_vulnerability', 'cwe_id',
            'success', 'run_time_sec', 'test_cases', 'errors', 'path_count',
            'instruction_coverage', 'line_coverage', 'completed_paths', 'fork_points',
            'error_message', 'klee_out_dir', 'sample_dir', 'harness_file', 'stub_file',
            'command'
        ]

        # 测试结果
        self.results = {
            'start_time': None,
            'end_time': None,
            'total': 0,
            'success': 0,
            'failed': 0,
            'completed_samples': [],  # 已完成的样本ID列表
            'samples': []
        }

    def load_functions(self) -> List[Dict]:
        """加载函数标签数据"""
        print(f"📖 加载标签文件: {self.LABEL_FILE}")
        functions = []
        with open(self.LABEL_FILE, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                functions.append(row)
        print(f"   ✓ 加载 {len(functions)} 条函数标签")
        return functions

    def select_vulnerable_samples(self, functions: List[Dict], limit: int = None) -> List[Dict]:
        """选择所有漏洞样本（每个sample_id只选一个函数）"""
        print(f"\n🎯 选择漏洞样本...")

        vulnerable = [f for f in functions if f['has_vulnerability'] == 'True']
        print(f"   可选漏洞函数: {len(vulnerable)} 个")

        # 每个 sample_id 只选一个函数
        selected = []
        selected_samples = set()
        for func in vulnerable:
            sample_id = func['sample_id']
            if sample_id not in selected_samples:
                selected.append(func)
                selected_samples.add(sample_id)
                if limit and len(selected) >= limit:
                    break

        print(f"   ✓ 选择 {len(selected)} 个漏洞样本")
        return selected

    def select_samples(self, functions: List[Dict], num_vulnerable: int, num_safe: int) -> List[Dict]:
        """选择漏洞和安全样本"""
        print(f"\n🎯 选择测试样本: {num_vulnerable} 漏洞 + {num_safe} 安全")

        vulnerable = [f for f in functions if f['has_vulnerability'] == 'True']
        safe = [f for f in functions if f['has_vulnerability'] == 'False']

        selected = []
        selected_samples = set()

        # 选择漏洞样本
        for func in vulnerable:
            sample_id = func['sample_id']
            if sample_id not in selected_samples:
                selected.append(func)
                selected_samples.add(sample_id)
                if len(selected) >= num_vulnerable:
                    break

        # 选择安全样本
        for func in safe:
            sample_id = func['sample_id']
            if sample_id not in selected_samples:
                selected.append(func)
                selected_samples.add(sample_id)
                if len(selected) >= num_vulnerable + num_safe:
                    break

        print(f"   ✓ 选择 {len(selected)} 个样本")
        return selected

    def select_safe_samples(self, functions: List[Dict], limit: int = None) -> List[Dict]:
        """选择所有非漏洞样本（包含同一sample_id下的全部非漏洞函数）"""
        print(f"\n🎯 选择非漏洞样本...")

        safe = [f for f in functions if f['has_vulnerability'] == 'False']
        print(f"   可选非漏洞函数: {len(safe)} 个")

        if limit:
            safe = safe[:limit]

        print(f"   ✓ 选择 {len(safe)} 个非漏洞样本")
        return safe

    def load_checkpoint(self) -> Optional[Dict]:
        """加载断点"""
        if self.checkpoint_file.exists():
            with open(self.checkpoint_file, 'r') as f:
                return json.load(f)
        return None

    def save_checkpoint(self, completed: List[str], current_idx: int, total: int):
        """保存断点"""
        checkpoint = {
            'completed_samples': completed,
            'current_index': current_idx,
            'total': total,
            'timestamp': datetime.now().isoformat()
        }
        with open(self.checkpoint_file, 'w') as f:
            json.dump(checkpoint, f, indent=2)

    def log_error(self, sample_id: str, func_name: str, error_msg: str, details: str = ''):
        """记录错误到日志文件"""
        with open(self.error_log_file, 'a', encoding='utf-8') as f:
            f.write(f"\n{'='*60}\n")
            f.write(f"时间: {datetime.now().isoformat()}\n")
            f.write(f"样本: {sample_id}\n")
            f.write(f"函数: {func_name}\n")
            f.write(f"错误: {error_msg}\n")
            if details:
                f.write(f"详情:\n{details}\n")
            f.write(f"{'='*60}\n")

    def get_available_memory_gb(self) -> float:
        """获取可用内存（GB）"""
        try:
            with open('/proc/meminfo', 'r') as f:
                for line in f:
                    if line.startswith('MemAvailable:'):
                        # MemAvailable 单位是 kB
                        kb = int(line.split()[1])
                        return kb / (1024 * 1024)
        except:
            pass
        return 999  # 无法获取时返回大值，不触发清理

    def kill_orphan_processes(self):
        """终止残留的 KLEE/Python 进程"""
        try:
            # 查找并终止残留的 KLEE 进程
            result = subprocess.run(
                ['pgrep', '-f', 'klee.*--output-dir'],
                capture_output=True,
                text=True
            )
            if result.stdout.strip():
                pids = result.stdout.strip().split('\n')
                print(f"   🔪 发现 {len(pids)} 个残留 KLEE 进程，正在终止...")
                for pid in pids:
                    try:
                        os.kill(int(pid), signal.SIGKILL)
                    except:
                        pass
                time.sleep(1)

            # 清理超时的 timeout 进程
            result = subprocess.run(
                ['pgrep', '-f', 'timeout.*klee'],
                capture_output=True,
                text=True
            )
            if result.stdout.strip():
                pids = result.stdout.strip().split('\n')
                for pid in pids:
                    try:
                        os.kill(int(pid), signal.SIGKILL)
                    except:
                        pass
        except Exception as e:
            print(f"   ⚠ 进程清理失败: {e}")

    def cleanup_klee_runs(self, keep_successful: bool = True, max_size_gb: float = None,
                          cleanup_mode: str = 'compile_failed_only'):
        """清理 KLEE 运行目录以释放磁盘空间

        cleanup_mode:
            - 'none': 不清理任何目录
            - 'compile_failed_only': 只清理编译失败的（没有 klee-out 目录）
            - 'no_testcase': 清理没有生成测试用例的
            - 'all_failed': 清理所有失败的样本
        """
        if cleanup_mode == 'none':
            return

        max_size_gb = max_size_gb or self.MAX_KLEE_RUNS_GB
        klee_runs = Path(self.KLEE_RUNS_DIR)

        if not klee_runs.exists():
            return

        try:
            # 获取当前大小
            result = subprocess.run(
                ['du', '-sb', str(klee_runs)],
                capture_output=True,
                text=True
            )
            if result.returncode == 0:
                size_bytes = int(result.stdout.split()[0])
                size_gb = size_bytes / (1024**3)

                if size_gb > max_size_gb:
                    print(f"   🧹 KLEE 运行目录过大 ({size_gb:.1f}GB > {max_size_gb}GB)，清理中...")
                    print(f"      清理模式: {cleanup_mode}")

                    # 获取已完成的成功样本
                    successful_samples = set()
                    if keep_successful and self.results['samples']:
                        successful_samples = {
                            f"{s['sample_id']}_{s['function_name']}"
                            for s in self.results['samples'] if s['success']
                        }

                    # 清理目录
                    cleaned_count = 0
                    for run_dir in klee_runs.iterdir():
                        if run_dir.is_dir():
                            dir_name = run_dir.name

                            # 跳过成功的样本
                            if dir_name in successful_samples:
                                continue

                            should_clean = False
                            klee_out = run_dir / 'klee-out'

                            if cleanup_mode == 'compile_failed_only':
                                # 只清理没有 klee-out 目录的（编译失败）
                                should_clean = not klee_out.exists()
                            elif cleanup_mode == 'no_testcase':
                                # 清理没有生成测试用例的
                                if klee_out.exists():
                                    ktest_files = list(klee_out.glob('*.ktest'))
                                    should_clean = len(ktest_files) == 0
                                else:
                                    should_clean = True
                            elif cleanup_mode == 'all_failed':
                                # 清理所有失败的
                                should_clean = True

                            if should_clean:
                                try:
                                    subprocess.run(['rm', '-rf', str(run_dir)], check=True)
                                    cleaned_count += 1
                                except:
                                    pass

                    print(f"   ✓ 清理了 {cleaned_count} 个目录")
        except Exception as e:
            print(f"   ⚠ 目录清理失败: {e}")

    def periodic_cleanup(self, force: bool = False):
        """定期资源清理"""
        self.test_count_since_cleanup += 1

        # 检查是否需要清理
        need_cleanup = force or (self.test_count_since_cleanup >= self.CLEANUP_INTERVAL)
        available_mem = self.get_available_memory_gb()

        if available_mem < self.MEMORY_CRITICAL_THRESHOLD_GB:
            print(f"\n⚠️  可用内存紧张 ({available_mem:.1f}GB)，执行紧急清理...")
            need_cleanup = True
        elif available_mem < self.MEMORY_WARNING_THRESHOLD_GB and need_cleanup:
            print(f"\n📊 可用内存: {available_mem:.1f}GB")

        if need_cleanup:
            print("🧹 执行资源清理...")

            # 1. 终止残留进程
            self.kill_orphan_processes()

            # 2. 清理大目录（使用配置的清理模式）
            self.cleanup_klee_runs(cleanup_mode=self.cleanup_mode)

            # 3. Python 垃圾回收
            gc.collect()

            self.test_count_since_cleanup = 0

            # 如果内存仍然紧张，暂停一下
            available_mem = self.get_available_memory_gb()
            if available_mem < self.MEMORY_CRITICAL_THRESHOLD_GB:
                print(f"   ⏳ 内存仍然紧张 ({available_mem:.1f}GB)，等待 10 秒...")
                time.sleep(10)

            print(f"   ✓ 清理完成，当前可用内存: {self.get_available_memory_gb():.1f}GB\n")

    def calculate_coverage(self, klee_out_dir: str, func_name: str) -> Dict:
        """计算函数覆盖率"""
        coverage = {
            'instruction_coverage': 0,
            'line_coverage': 0,
            'total_instructions': 0,
            'covered_instructions': 0,
            'total_lines': 0,
            'covered_lines': 0,
            'fork_points': 0
        }

        istats_file = os.path.join(klee_out_dir, 'run.istats')
        if not os.path.exists(istats_file):
            return coverage

        try:
            data = parse_istats(istats_file)
            result = analyze_function(data, func_name)
            if result:
                coverage['instruction_coverage'] = round(result.get('instruction_coverage', 0), 2)
                coverage['line_coverage'] = round(result.get('line_coverage_pct', 0), 2)
                coverage['total_instructions'] = result.get('total_instructions', 0)
                coverage['covered_instructions'] = result.get('covered_instructions', 0)
                coverage['total_lines'] = result.get('total_lines', 0)
                coverage['covered_lines'] = result.get('covered_lines', 0)
                coverage['fork_points'] = len(result.get('fork_points', []))
        except Exception as e:
            print(f"      ⚠ 覆盖率计算失败: {e}")

        return coverage

    def run_test(self, func: Dict) -> Dict:
        """运行单个样本测试"""
        sample_id = func['sample_id']
        func_name = func['function_name']
        has_vuln = func['has_vulnerability'] == 'True'

        # 打印测试信息
        print("=" * 70)
        print(f"🧪 样本: {sample_id} / {func_name}")
        print(f"   状态: {'🔴 有漏洞' if has_vuln else '🟢 无漏洞'}", end='')
        if has_vuln:
            print(f" | CWE: {func['cwe_id']} | 漏洞行: {func['vulnerable_lines']}")
        else:
            print()
        print(f"   配置: stub={self.stub_type} | max-time={self.klee_max_time}s | max-mem={self.klee_max_mem}MB")
        print("-" * 70)

        # 路径配置
        work_dir = f"{self.KLEE_RUNS_DIR}/{sample_id}_{func_name}"
        klee_out_dir = f"{work_dir}/klee-out"
        sample_dir = f"/home/data/datasets/OPENSSL_DATA/{sample_id}"
        harness_file = f"{work_dir}/harness.c"
        stub_file = f"{work_dir}/{self.stub_type}_stubs.c"

        # 构建环境变量
        env = os.environ.copy()
        env['STUB_TYPE'] = self.stub_type
        env['KLEE_MAX_TIME'] = str(self.klee_max_time)
        env['KLEE_MAX_MEM'] = str(self.klee_max_mem)
        env['KLEE_TIMEOUT'] = str(self.klee_timeout)
        if self.klee_flags:
            env['KLEE_FLAGS'] = self.klee_flags
        # 启用安全包装器
        if self.use_safe_wrapper:
            env['USE_SAFE_WRAPPER'] = '1'

        # 构建可复现的命令
        env_prefix = f"STUB_TYPE={self.stub_type} KLEE_MAX_TIME={self.klee_max_time} KLEE_MAX_MEM={self.klee_max_mem} KLEE_TIMEOUT={self.klee_timeout}"
        if self.klee_flags:
            env_prefix += f" KLEE_FLAGS='{self.klee_flags}'"
        reproduce_cmd = f"{env_prefix} {self.TEST_SCRIPT} {sample_id} {func_name}"

        result = {
            'sample_id': sample_id,
            'function_name': func_name,
            'has_vulnerability': has_vuln,
            'cwe_id': func.get('cwe_id', ''),
            'cwe_name': func.get('cwe_name', ''),
            'vulnerable_lines': func.get('vulnerable_lines', ''),
            'success': False,
            # 三大指标
            'run_time_sec': 0,
            'path_count': 0,
            'instruction_coverage': 0,
            'line_coverage': 0,
            # 详细信息
            'test_cases': 0,
            'errors': 0,
            'instructions': 0,
            'completed_paths': 0,
            'error_paths': 0,
            'fork_points': 0,
            'error_locations': [],
            'error_message': None,
            'raw_output': '',
            # 路径信息（用于复现）
            'klee_out_dir': klee_out_dir,
            'sample_dir': sample_dir,
            'harness_file': harness_file,
            'stub_file': stub_file,
            'command': reproduce_cmd
        }

        try:
            # 记录开始时间
            start_time = time.time()

            # 执行测试脚本（传递环境变量）
            cmd = [self.TEST_SCRIPT, sample_id, func_name]
            process = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300,
                env=env
            )

            # 记录运行时间
            result['run_time_sec'] = round(time.time() - start_time, 2)

            output = process.stdout + process.stderr
            result['raw_output'] = output[-2000:] if len(output) > 2000 else output  # 保留最后2000字符

            if '✅ 成功' in output:
                result['success'] = True

                # 解析基本统计
                for line in output.split('\n'):
                    if '测试用例:' in line:
                        try:
                            parts = line.split(':')
                            if len(parts) > 1 and parts[1].strip():
                                result['test_cases'] = int(parts[1].strip())
                        except ValueError:
                            pass
                    elif '错误数:' in line:
                        try:
                            parts = line.split(':')
                            if len(parts) > 1 and parts[1].strip():
                                result['errors'] = int(parts[1].strip())
                        except ValueError:
                            pass
                    elif '指令数:' in line:
                        try:
                            parts = line.split(':')
                            if len(parts) > 1 and parts[1].strip():
                                result['instructions'] = int(parts[1].strip())
                        except ValueError:
                            pass
                    elif '完成路径:' in line:
                        try:
                            parts = line.split(':')
                            if len(parts) > 1 and parts[1].strip():
                                result['completed_paths'] = int(parts[1].strip())
                        except ValueError:
                            pass
                    elif line.strip().startswith('- ') and '.c:' in line:
                        result['error_locations'].append(line.strip()[2:])

                # 计算路径数
                if os.path.exists(klee_out_dir):
                    path_info = analyze_paths(klee_out_dir)
                    result['path_count'] = path_info['total_paths']
                    result['error_paths'] = path_info['error_paths']

                    # 计算覆盖率
                    coverage = self.calculate_coverage(klee_out_dir, func_name)
                    result['instruction_coverage'] = coverage['instruction_coverage']
                    result['line_coverage'] = coverage['line_coverage']
                    result['fork_points'] = coverage['fork_points']

                # 打印成功信息
                print(f"✅ 成功 | ⏱️ {result['run_time_sec']}s | 路径: {result['path_count']} | "
                      f"指令覆盖: {result['instruction_coverage']}% | 行覆盖: {result['line_coverage']}%")
                print(f"   测试用例: {result['test_cases']} | 错误: {result['errors']} | 分叉点: {result['fork_points']}")

                if result['error_locations']:
                    print(f"   错误位置: {result['error_locations'][0][:60]}...")

            else:
                # 提取错误信息
                error_msg = "未知错误"
                for line in output.split('\n'):
                    if '❌' in line:
                        error_msg = line.strip()
                        break

                result['error_message'] = error_msg
                print(f"❌ 失败: {error_msg[:80]}")

                # 记录错误日志
                self.log_error(sample_id, func_name, error_msg, output[-1000:])

        except subprocess.TimeoutExpired:
            result['run_time_sec'] = 300
            result['error_message'] = "测试超时（>5分钟）"
            print(f"⏱️ 超时")
            self.log_error(sample_id, func_name, "测试超时", "执行时间超过5分钟")

        except Exception as e:
            result['error_message'] = str(e)
            print(f"💥 异常: {e}")
            self.log_error(sample_id, func_name, str(e), '')

        print()
        return result

    def run_all(self, samples: List[Dict], resume_from: List[str] = None):
        """运行所有测试"""
        total = len(samples)
        completed = resume_from or []

        # 过滤已完成的样本
        if completed:
            samples = [s for s in samples if f"{s['sample_id']}_{s['function_name']}" not in completed]
            print(f"\n🔄 从断点继续，跳过 {len(completed)} 个已完成样本")

        if not self.results['start_time']:
            self.results['start_time'] = datetime.now().isoformat()

        print(f"\n🚀 开始测试")
        print(f"   总样本: {total} | 待测试: {len(samples)} | 已完成: {len(completed)}")
        print(f"   工作目录: {self.work_dir}")
        print(f"   安全模式: {'启用' if self.use_safe_wrapper else '禁用'}")
        print(f"   可用内存: {self.get_available_memory_gb():.1f}GB\n")

        # 开始前进行一次清理
        self.periodic_cleanup(force=True)

        for idx, func in enumerate(samples, len(completed) + 1):
            print(f"[{idx}/{total}] ", end='')

            result = self.run_test(func)

            self.results['total'] = total
            if result['success']:
                self.results['success'] += 1
            else:
                self.results['failed'] += 1

            self.results['samples'].append(result)
            completed.append(f"{func['sample_id']}_{func['function_name']}")
            self.results['completed_samples'] = completed

            # 保存断点和结果
            self.save_checkpoint(completed, idx, total)
            self._save_results()

            # 定期资源清理
            self.periodic_cleanup()

        # 完成
        self.results['end_time'] = datetime.now().isoformat()
        self._save_results()

        # 删除断点文件
        if self.checkpoint_file.exists():
            self.checkpoint_file.unlink()

        self._print_summary()

    def _save_results(self):
        """保存测试结果（JSON + CSV）"""
        # 保存JSON
        with open(self.results_file, 'w', encoding='utf-8') as f:
            json.dump(self.results, f, indent=2, ensure_ascii=False)

        # 保存CSV
        self._save_csv()

    def _save_csv(self):
        """保存CSV结果文件"""
        with open(self.results_csv, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=self.csv_headers)
            writer.writeheader()
            for sample in self.results['samples']:
                row = {
                    'sample_id': sample['sample_id'],
                    'function_name': sample['function_name'],
                    'has_vulnerability': sample['has_vulnerability'],
                    'cwe_id': sample.get('cwe_id', ''),
                    'success': sample['success'],
                    'run_time_sec': sample['run_time_sec'],
                    'test_cases': sample['test_cases'],
                    'errors': sample['errors'],
                    'path_count': sample['path_count'],
                    'instruction_coverage': sample['instruction_coverage'],
                    'line_coverage': sample['line_coverage'],
                    'completed_paths': sample['completed_paths'],
                    'fork_points': sample.get('fork_points', 0),
                    'error_message': sample.get('error_message', ''),
                    'klee_out_dir': sample.get('klee_out_dir', ''),
                    'sample_dir': sample.get('sample_dir', ''),
                    'harness_file': sample.get('harness_file', ''),
                    'stub_file': sample.get('stub_file', ''),
                    'command': sample.get('command', '')
                }
                writer.writerow(row)

    def _print_summary(self):
        """打印测试总结"""
        print("\n" + "=" * 70)
        print("📊 测试总结")
        print("=" * 70)

        total = self.results['total']
        success = self.results['success']
        failed = self.results['failed']

        print(f"总样本: {total} | ✅ 成功: {success} ({success/total*100:.1f}%) | ❌ 失败: {failed}")

        # 统计漏洞/安全样本
        vuln_samples = [s for s in self.results['samples'] if s['has_vulnerability']]
        safe_samples = [s for s in self.results['samples'] if not s['has_vulnerability']]
        vuln_success = sum(1 for s in vuln_samples if s['success'])
        safe_success = sum(1 for s in safe_samples if s['success'])

        print(f"\n漏洞样本: {vuln_success}/{len(vuln_samples)} 成功")
        print(f"安全样本: {safe_success}/{len(safe_samples)} 成功")

        # 三大指标统计
        successful = [s for s in self.results['samples'] if s['success']]
        if successful:
            avg_time = sum(s['run_time_sec'] for s in successful) / len(successful)
            avg_paths = sum(s['path_count'] for s in successful) / len(successful)
            avg_icov = sum(s['instruction_coverage'] for s in successful) / len(successful)
            avg_lcov = sum(s['line_coverage'] for s in successful) / len(successful)
            total_errors = sum(s['errors'] for s in successful)

            print(f"\n📈 指标统计 (成功样本)")
            print(f"   平均运行时间: {avg_time:.1f}s")
            print(f"   平均路径数: {avg_paths:.1f}")
            print(f"   平均指令覆盖率: {avg_icov:.1f}%")
            print(f"   平均行覆盖率: {avg_lcov:.1f}%")
            print(f"   总检测错误: {total_errors}")

        # 失败样本列表
        failed_samples = [s for s in self.results['samples'] if not s['success']]
        if failed_samples:
            print(f"\n❌ 失败样本 ({len(failed_samples)}个):")
            for s in failed_samples[:10]:
                print(f"   - {s['sample_id']} / {s['function_name']}: {s['error_message'][:50]}")
            if len(failed_samples) > 10:
                print(f"   ... 更多见 {self.error_log_file}")

        print(f"\n📁 结果文件: {self.results_file}")
        print(f"📁 CSV文件: {self.results_csv}")
        print(f"📁 错误日志: {self.error_log_file}")
        print("=" * 70)


def main():
    parser = argparse.ArgumentParser(
        description='增强版E2E测试脚本 - 支持覆盖率、断点继续',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    # 样本选择参数
    parser.add_argument('--vulnerable-only', action='store_true',
                        help='只测试漏洞样本（全部）')
    parser.add_argument('--safe-only', action='store_true',
                        help='只测试非漏洞样本（全部）')
    parser.add_argument('--num-vulnerable', type=int, default=5,
                        help='漏洞样本数量（默认5）')
    parser.add_argument('--num-safe', type=int, default=5,
                        help='安全样本数量（默认5）')
    parser.add_argument('--limit', type=int, default=None,
                        help='限制漏洞样本数量（与--vulnerable-only配合）')

    # 断点继续
    parser.add_argument('--resume', type=str, default=None,
                        help='从断点文件继续')
    parser.add_argument('--work-dir', type=str, default=None,
                        help='工作目录')

    # KLEE配置参数
    parser.add_argument('--stub-type', type=str, default='baseline',
                        choices=['baseline', 'summary'],
                        help='Stub类型: baseline(默认) 或 summary')
    parser.add_argument('--klee-max-time', type=int, default=60,
                        help='KLEE最大运行时间(秒), 默认60')
    parser.add_argument('--klee-max-mem', type=int, default=2048,
                        help='KLEE最大内存(MB), 默认2048')
    parser.add_argument('--klee-timeout', type=int, default=90,
                        help='整体超时时间(秒), 默认90')
    parser.add_argument('--klee-flags', type=str, default='',
                        help='额外的KLEE参数')

    # 资源管理参数
    parser.add_argument('--no-safe-wrapper', action='store_true',
                        help='禁用安全KLEE包装器（默认启用）')
    parser.add_argument('--cleanup-interval', type=int, default=10,
                        help='每N个测试后清理一次资源（默认10）')
    parser.add_argument('--cleanup-mode', type=str, default='compile_failed_only',
                        choices=['none', 'compile_failed_only', 'no_testcase', 'all_failed'],
                        help='清理模式: none(不清理), compile_failed_only(默认,只清理编译失败), no_testcase(清理无测试用例), all_failed(清理所有失败)')

    # 重试失败样本
    parser.add_argument('--retry-failed', type=str, default=None,
                        help='从结果文件中重试失败的样本（指定 e2e_results_v2.json 路径）')
    parser.add_argument('--retry-error-type', type=str, default=None,
                        help='只重试特定错误类型的样本（如 "编译失败", "未知错误"）')

    args = parser.parse_args()

    # 创建测试运行器
    runner = E2ETestRunnerV2(
        work_dir=args.work_dir,
        stub_type=args.stub_type,
        klee_max_time=args.klee_max_time,
        klee_max_mem=args.klee_max_mem,
        klee_timeout=args.klee_timeout,
        klee_flags=args.klee_flags,
        use_safe_wrapper=not args.no_safe_wrapper,
        cleanup_mode=args.cleanup_mode
    )
    runner.CLEANUP_INTERVAL = args.cleanup_interval

    # 打印配置信息
    print(f"🔧 测试配置:")
    print(f"   Stub类型: {args.stub_type}")
    print(f"   KLEE时间: {args.klee_max_time}s | 内存: {args.klee_max_mem}MB | 超时: {args.klee_timeout}s")
    print(f"   安全包装器: {'禁用' if args.no_safe_wrapper else '启用'}")
    print(f"   清理间隔: 每 {args.cleanup_interval} 个测试")
    print(f"   清理模式: {args.cleanup_mode}")
    if args.klee_flags:
        print(f"   额外参数: {args.klee_flags}")

    functions = runner.load_functions()

    # 加载断点
    resume_from = None
    if args.resume:
        checkpoint_path = Path(args.resume)
        if checkpoint_path.exists():
            with open(checkpoint_path, 'r') as f:
                checkpoint = json.load(f)
                resume_from = checkpoint.get('completed_samples', [])
                print(f"🔄 从断点继续: {len(resume_from)} 个已完成")

    # 选择样本
    if args.retry_failed:
        # 从结果文件中加载失败的样本
        retry_path = Path(args.retry_failed)
        if not retry_path.exists():
            print(f"❌ 结果文件不存在: {args.retry_failed}")
            sys.exit(1)

        with open(retry_path, 'r') as f:
            prev_results = json.load(f)

        # 筛选失败样本
        failed_samples = []
        for s in prev_results.get('samples', []):
            if not s['success']:
                # 如果指定了错误类型过滤
                if args.retry_error_type:
                    error_msg = s.get('error_message', '') or ''
                    if args.retry_error_type not in error_msg:
                        continue

                # 查找对应的函数信息
                for func in functions:
                    if func['sample_id'] == s['sample_id'] and func['function_name'] == s['function_name']:
                        failed_samples.append(func)
                        break

        samples = failed_samples
        print(f"\n🔄 重试失败样本: {len(samples)} 个")
        if args.retry_error_type:
            print(f"   过滤错误类型: {args.retry_error_type}")

        # 重置结果（不继承之前的成功结果）
        runner.results = {
            'start_time': None,
            'end_time': None,
            'total': 0,
            'success': 0,
            'failed': 0,
            'completed_samples': [],
            'samples': []
        }
    elif args.vulnerable_only:
        samples = runner.select_vulnerable_samples(functions, limit=args.limit)
    elif args.safe_only:
        samples = runner.select_safe_samples(functions, limit=args.limit)
    else:
        samples = runner.select_samples(functions, args.num_vulnerable, args.num_safe)

    # 运行测试
    runner.run_all(samples, resume_from=resume_from)


if __name__ == '__main__':
    main()
