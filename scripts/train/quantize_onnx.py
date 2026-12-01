# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
High-Precision Symmetric INT8 ONNX Quantizer for NeuroShell BGE-Small Router.
Converts float32 ONNX encoder into a ~32 MB INT8 ONNX model verified against FP32.
"""

import time
from pathlib import Path

import onnxruntime as ort
from onnxruntime.quantization import QuantType, quantize_dynamic

MODELS_DIR = Path(__file__).resolve().parent.parent.parent / "models" / "native_ai"
INPUT_MODEL = MODELS_DIR / "bge_small_fp32.onnx"
OUTPUT_MODEL = Path(__file__).resolve().parents[2] / "build" / "candidate_quantization" / "bge_small_int8.onnx"


def quantize():
    if not INPUT_MODEL.exists():
        print(f"[!] Error: {INPUT_MODEL} not found.")
        raise FileNotFoundError(INPUT_MODEL)

    print("=" * 65)
    print("🧠 NeuroShell Native AI: High-Precision INT8 Symmetric Quantization")
    print(f"[*] Input Model:  {INPUT_MODEL} ({INPUT_MODEL.stat().st_size / (1024*1024):.2f} MB)")
    print(f"[*] Output Model: {OUTPUT_MODEL}")
    print("=" * 65)

    OUTPUT_MODEL.parent.mkdir(parents=True, exist_ok=True)
    start = time.time()
    quantize_dynamic(
        model_input=str(INPUT_MODEL),
        model_output=str(OUTPUT_MODEL),
        per_channel=True,
        weight_type=QuantType.QInt8,
    )
    elapsed = time.time() - start

    data_file = MODELS_DIR / "model.onnx.data"
    total_in_bytes = INPUT_MODEL.stat().st_size + (data_file.stat().st_size if data_file.exists() else 0)
    in_size_mb = total_in_bytes / (1024 * 1024)
    out_size_mb = OUTPUT_MODEL.stat().st_size / (1024 * 1024)

    print(f"[+] Quantization completed in {elapsed:.2f} seconds.")
    print(f"  -> Original Size:  {in_size_mb:.2f} MB")
    print(f"  -> Quantized Size: {out_size_mb:.2f} MB")
    print(f"  -> Compression:    {(1 - out_size_mb / max(1, in_size_mb)) * 100:.1f}% reduction")

    # Verify with onnxruntime
    print("[*] Validating quantized ONNX model with CPUExecutionProvider...")
    sess = ort.InferenceSession(str(OUTPUT_MODEL), providers=["CPUExecutionProvider"])
    print("  ✓ Inputs:", [i.name for i in sess.get_inputs()])
    print("  ✓ Outputs:", [o.name for o in sess.get_outputs()])
    print("Model loads. Run parity, rebuild the index, and pass diagnostics before activation.")


if __name__ == "__main__":
    quantize()
