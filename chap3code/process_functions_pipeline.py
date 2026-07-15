#!/usr/bin/env python3


import os
import json
import subprocess
import datetime
import argparse
from clang.cindex import Index, Config

# 配置 libclang 路径（使用 LLVM 13 以匹配 KLEE）
Config.set_library_file("/usr/lib/llvm-13/lib/libclang.so.1")

# 使用 LLVM 13 工具以匹配 KLEE
LLVM_EXTRACT_BIN = "llvm-extract-13"

# 日志目录
LOG_DIR = "/root/chap2Exp/logs"

# ========== 工具函数 ==========

def load_jsonl(path):
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]

def append_jsonl(path, obj):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")

def ensure_dir(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)

# ========== Step 1: 提取函数签名 ==========

def extract_functions_from_c(c_path, include_dirs=None):
    index = Index.create()
    args = []
    if include_dirs:
        for inc in include_dirs:
            args.append(f"-I{inc}")
    args += ["-x", "c", "-std=c11", "-DOPENSSL_NO_ASM", "-DOPENSSL_NO_INLINE_ASM"]
    
    try:
        tu = index.parse(c_path, args=args)
    except Exception as e:
        print(f"[解析失败] {c_path}: {e}")
        return []

    functions = []
    for cursor in tu.cursor.get_children():
        if cursor.kind.name == "FUNCTION_DECL":
            # 仅收集定义（有body的）
            if not cursor.is_definition():
                continue
            name = cursor.spelling
            rtype = cursor.result_type.spelling if cursor.result_type else "unknown"
            params = [p.type.spelling for p in cursor.get_arguments()]
            line = cursor.location.line
            functions.append({
                "function": name,
                "return_type": rtype,
                "params": params,
                "line": line,
                "file": os.path.abspath(c_path)
            })
    return functions

# ========== Step 2: 调用 llvm-extract 提取函数 IR ==========

def extract_func_bc(file_bc, func_name, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"func_{func_name}.bc")
    cmd = [LLVM_EXTRACT_BIN, f"-func={func_name}", file_bc, "-o", out_path]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=60)
        return True, out_path
    except subprocess.CalledProcessError as e:
        return False, e.stderr
    except subprocess.TimeoutExpired:
        return False, "timeout"

# ========== 主逻辑 ==========

def main():
    # 解析命令行参数
    parser = argparse.ArgumentParser(
        description='函数级索引与IR提取流水线',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
示例:
  # 处理 OPENSSL 数据集
  python3 sos/process_functions_pipeline.py --dataset OPENSSL
  
  # 处理 FFMPEG 数据集
  python3 sos/process_functions_pipeline.py --dataset FFMPEG
        '''
    )
    parser.add_argument(
        '--dataset',
        type=str,
        required=True,
        choices=['OPENSSL', 'FFMPEG'],
        help='指定要处理的数据集名称'
    )
    
    args = parser.parse_args()
    dataset_name = args.dataset
    
    # 根据数据集名称生成日志文件路径
    compiled_success_path = os.path.join(LOG_DIR, f"compiled_success_{dataset_name.lower()}.jsonl")
    functions_index_path = os.path.join(LOG_DIR, f"functions_index_{dataset_name.lower()}.jsonl")
    extracted_func_log = os.path.join(LOG_DIR, f"extracted_functions_{dataset_name.lower()}.jsonl")
    
    print(f"=== 函数签名提取与函数级 IR 拆分流水线 ===")
    print(f"数据集: {dataset_name}")
    print(f"输入日志: {compiled_success_path}")
    print(f"输出日志: {functions_index_path}, {extracted_func_log}")
    print()

    # 检查输入文件是否存在
    if not os.path.exists(compiled_success_path):
        print(f"❌ 错误: 找不到编译成功日志文件: {compiled_success_path}")
        print(f"请先运行: python3 sos/batch_compile_asm_unified.py --dataset {dataset_name}")
        return
    
    compiled = load_jsonl(compiled_success_path)
    print(f"载入成功记录: {len(compiled)} 条")
    
    # 过滤出指定数据集的记录
    compiled = [rec for rec in compiled if rec.get("dataset") == dataset_name]
    print(f"匹配 {dataset_name} 数据集: {len(compiled)} 条\n")

    for i, rec in enumerate(compiled, 1):
        c_path = rec.get("c_file")
        bc_path = rec.get("bc_file")
        dataset = rec.get("dataset")
        test_case = rec.get("test_case")

        if not os.path.exists(c_path) or not os.path.exists(bc_path):
            continue

        print(f"[{i}/{len(compiled)}] {os.path.basename(c_path)}")

        # ---- Step 1: 提取函数签名 ----
        funcs = extract_functions_from_c(c_path)
        for f in funcs:
            entry = {
                "dataset": dataset,
                "test_case": test_case,
                **f,
                "timestamp": datetime.datetime.utcnow().isoformat() + "Z"
            }
            append_jsonl(functions_index_path, entry)

        # ---- Step 2: 提取函数 IR ----
        if not funcs:
            continue

        for f in funcs:
            func_name = f["function"]
            out_dir = os.path.join(os.path.dirname(bc_path), "func_bc")
            ok, msg = extract_func_bc(bc_path, func_name, out_dir)
            if ok:
                append_jsonl(extracted_func_log, {
                    "dataset": dataset,
                    "test_case": test_case,
                    "function": func_name,
                    "src_bc": bc_path,
                    "func_bc": msg,
                    "timestamp": datetime.datetime.utcnow().isoformat() + "Z"
                })
            else:
                append_jsonl(extracted_func_log, {
                    "dataset": dataset,
                    "test_case": test_case,
                    "function": func_name,
                    "src_bc": bc_path,
                    "error": msg,
                    "timestamp": datetime.datetime.utcnow().isoformat() + "Z"
                })

    print(f"\n提取完成 ✅")
    print(f"函数索引输出: {functions_index_path}")
    print(f"函数级 IR 记录: {extracted_func_log}")

if __name__ == "__main__":
    main()
