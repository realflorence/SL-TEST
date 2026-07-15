#!/usr/bin/env python3


import re
import subprocess
from pathlib import Path
from typing import Dict, Set, Optional
from dataclasses import dataclass


@dataclass
class GEPOffsetInfo:
    """GEP 偏移信息"""
    param_name: str          # 参数名（arg0, arg1, ...）
    max_negative: int        # 最大负偏移（绝对值）
    min_positive: int        # 最小正偏移
    instruction_count: int   # 检测到的指令数


class GEPAnalyzer:
    """GEP 负偏移分析器"""
    
    def __init__(self, llvm_dis_path: str = '/tmp/llvm-130-install_O_D_A/bin/llvm-dis'):
        self.llvm_dis = llvm_dis_path
        
    def analyze(self, bc_file: str, function_name: str) -> Dict[str, int]:
        """分析函数中的 GEP 负偏移
        
        Args:
            bc_file: BC 文件路径
            function_name: 函数名
            
        Returns:
            {param_name: max_negative_offset}
            例如: {'arg0': 5} 表示参数 arg0 被访问了 -5 的偏移
        """
        try:
            # 1. 加载 LLVM IR
            ir_text = self._load_ir(bc_file)
            
            # 2. 提取函数体
            func_body = self._extract_function(ir_text, function_name)
            if not func_body:
                return {}
            
            # 3. 提取函数参数列表
            param_names = self._extract_params(ir_text, function_name)
            
            # 4. 分析 GEP 指令
            gep_info = self._analyze_gep_instructions(func_body, param_names)
            
            # 5. 返回只包含负偏移的结果（格式化为 'argN' 格式）
            result = {}
            for param, info in gep_info.items():
                if info.max_negative > 0:
                    # 将参数名格式化为 'arg0', 'arg1' 等
                    # param 可能是 '0', '1', 'arg0', 'arg1' 等格式
                    if param.isdigit():
                        formatted_param = f'arg{param}'
                    elif param.startswith('arg'):
                        formatted_param = param
                    else:
                        # 其他格式，保持原样
                        formatted_param = param

                    result[formatted_param] = info.max_negative

            return result
            
        except Exception as e:
            print(f"   ⚠ GEP 分析失败: {e}")
            return {}
    
    def _load_ir(self, bc_file: str) -> str:
        """加载 LLVM IR 文本"""
        try:
            with open(bc_file, 'rb') as f:
                bc_content = f.read()

            result = subprocess.run(
                [self.llvm_dis, '-', '-o', '-'],
                input=bc_content,
                capture_output=True,
                timeout=30
            )
            if result.returncode != 0:
                raise RuntimeError(f"llvm-dis 失败: {result.stderr.decode('utf-8', errors='ignore')}")
            return result.stdout.decode('utf-8', errors='ignore')
        except subprocess.TimeoutExpired:
            raise RuntimeError("llvm-dis 超时")
    
    def _extract_function(self, ir_text: str, function_name: str) -> Optional[str]:
        """提取函数体"""
        # 匹配函数定义到结束
        pattern = rf'define\s+[^@]*@{re.escape(function_name)}\s*\([^)]*\)[^{{]*\{{(.+?)\n\}}'
        match = re.search(pattern, ir_text, re.DOTALL)
        
        if match:
            return match.group(1)
        return None
    
    def _extract_params(self, ir_text: str, function_name: str) -> Set[str]:
        """提取函数参数名（如 %arg0, %arg1）"""
        # 匹配函数签名
        pattern = rf'define\s+[^@]*@{re.escape(function_name)}\s*\(([^)]*)\)'
        match = re.search(pattern, ir_text)
        
        if not match:
            return set()
        
        params_str = match.group(1)
        param_names = set()
        
        # 解析参数列表，提取变量名
        # 格式：type %name, type %name, ...
        for param in params_str.split(','):
            param = param.strip()
            if '%' in param:
                # 提取 % 后的名称
                parts = param.split()
                for part in parts:
                    if part.startswith('%'):
                        param_names.add(part)
                        
        return param_names
    
    def _analyze_gep_instructions(self, func_body: str, param_names: Set[str]) -> Dict[str, GEPOffsetInfo]:
        """分析 getelementptr 指令"""
        result = {}
        
        # 初始化参数信息
        for param in param_names:
            clean_name = param.strip('%')
            result[clean_name] = GEPOffsetInfo(
                param_name=clean_name,
                max_negative=0,
                min_positive=0,
                instruction_count=0
            )
        
        # 匹配 getelementptr 指令
        # 格式：%result = getelementptr ... type* %ptr, i64 offset
        gep_pattern = r'getelementptr\s+.*?,\s*[^,]*\s+(%\w+)(?:,\s*i\d+\s+([-+]?\d+))*'
        
        for line in func_body.split('\n'):
            if 'getelementptr' not in line:
                continue
                
            # 提取所有偏移量
            offsets = re.findall(r'i(?:32|64)\s+([-+]?\d+)', line)
            
            # 提取指针来源
            ptr_match = re.search(r'getelementptr[^%]*(%\w+)', line)
            if not ptr_match:
                continue
                
            ptr_var = ptr_match.group(1).strip('%')
            
            # 检查是否直接使用函数参数
            if ptr_var in [p.strip('%') for p in param_names]:
                for offset_str in offsets:
                    offset = int(offset_str)
                    info = result.get(ptr_var)
                    if info:
                        info.instruction_count += 1
                        if offset < 0:
                            info.max_negative = max(info.max_negative, abs(offset))
                        elif offset > 0:
                            if info.min_positive == 0:
                                info.min_positive = offset
                            else:
                                info.min_positive = min(info.min_positive, offset)
        
        # 数据流追踪：检查通过 load 指令使用参数的情况
        # 例如：%tmp = load %struct.xxx*, %struct.xxx** %arg0.addr
        #      %ptr = getelementptr ... %tmp, i64 -5
        result = self._trace_dataflow(func_body, param_names, result)
        
        return result
    
    def _trace_dataflow(self, func_body: str, param_names: Set[str], 
                       current_result: Dict[str, GEPOffsetInfo]) -> Dict[str, GEPOffsetInfo]:
        """简单的数据流追踪"""
        # 构建变量到参数的映射
        var_to_param = {}
        
        # 1. 查找 alloca 和 store（参数地址存储）
        #    %arg0.addr = alloca %struct.xxx*
        #    store %struct.xxx* %arg0, %struct.xxx** %arg0.addr
        for param in param_names:
            clean_param = param.strip('%')
            addr_pattern = rf'store\s+[^,]+\s+{re.escape(param)},\s+[^%]*(%\w+)'
            for match in re.finditer(addr_pattern, func_body):
                addr_var = match.group(1).strip('%')
                var_to_param[addr_var] = clean_param
        
        # 2. 查找 load（从参数地址加载）
        #    %tmp = load %struct.xxx*, %struct.xxx** %arg0.addr
        load_pattern = r'(%\w+)\s*=\s*load\s+[^,]+,\s+[^%]*(%\w+)'
        for match in re.finditer(load_pattern, func_body):
            tmp_var = match.group(1).strip('%')
            src_var = match.group(2).strip('%')
            
            if src_var in var_to_param:
                var_to_param[tmp_var] = var_to_param[src_var]
        
        # 3. 重新扫描 GEP 指令，使用变量映射
        for line in func_body.split('\n'):
            if 'getelementptr' not in line:
                continue
                
            # 提取偏移量
            offsets = re.findall(r'i(?:32|64)\s+([-+]?\d+)', line)
            
            # 提取指针来源
            ptr_match = re.search(r'getelementptr[^%]*(%\w+)', line)
            if not ptr_match:
                continue
                
            ptr_var = ptr_match.group(1).strip('%')
            
            # 检查是否通过数据流追踪到参数
            if ptr_var in var_to_param:
                param_name = var_to_param[ptr_var]
                info = current_result.get(param_name)
                
                if info:
                    for offset_str in offsets:
                        offset = int(offset_str)
                        info.instruction_count += 1
                        if offset < 0:
                            info.max_negative = max(info.max_negative, abs(offset))
        
        return current_result


# 命令行测试
if __name__ == "__main__":
    import sys
    
    if len(sys.argv) != 3:
        print("用法: python gep_analyzer.py <bc_file> <function_name>")
        sys.exit(1)
    
    bc_file = sys.argv[1]
    func_name = sys.argv[2]
    
    analyzer = GEPAnalyzer()
    result = analyzer.analyze(bc_file, func_name)
    
    print(f"\n✓ GEP 负偏移分析结果: {func_name}")
    if result:
        for param, offset in result.items():
            print(f"   参数 {param}: 最大负偏移 = {offset}")
    else:
        print("   未检测到负偏移访问")
