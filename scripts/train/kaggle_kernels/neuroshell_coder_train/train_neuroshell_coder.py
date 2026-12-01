"""
Kaggle GPU Training Kernel — NeuroShell Qwen2.5-Coder-0.5B (Q4_K_M + DPO + r=8 0 ms Hot-Swap Multi-LoRAs)
1. Stage 1A (SFT): Merges westenfelder/NL2SH-ALFA (~2.5k clean Bash pairs) with NeuroShell's v2 5-ecosystem dataset
   (314+ catalog actions, varied numeric/size/port constraints, workspace-context rows, multi-step planner, abstentions).
2. Stage 1B (DPO): Pure-PyTorch reference-cached DPO refinement on execution-verified preference pairs
   (fixing off-by-N counts, PS 5.1 '&&', cross-OS syntax leaks, and false positives) -> merges into base -> Q4_K_M GGUF.
3. Stage 2 (Error Fixer LoRA, r=8 ~2.2 MB) -> `neuroshell-fixer-lora.gguf`.
4. Stage 3 (Explainer LoRA, r=8 ~2.2 MB) -> `neuroshell-explain-lora.gguf`.
Combined LoRA size ~4.4 MB <= 20 MB enables 0 ms hot-swapping in llama-server.exe via --lora-init-without-apply.
"""
import gc
import json
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path


def run(cmd, cwd=None, env=None):
    print(">>>", " ".join(cmd) if isinstance(cmd, list) else cmd, flush=True)
    subprocess.check_call(cmd, cwd=cwd, env=env)


os.environ["CUDA_VISIBLE_DEVICES"] = "0"
os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
subprocess.call([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"])
run([
    sys.executable, "-m", "pip", "install", "-q",
    "transformers>=4.51.0", "peft>=0.15.0", "datasets>=2.19.0",
    "accelerate>=1.4.0", "gguf>=0.14.0", "sentencepiece",
])

import torch
import torch.nn.functional as F
from datasets import Dataset
from peft import LoraConfig, PeftModel, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer, Trainer, TrainingArguments

print("=== NeuroShell Qwen2.5-Coder-0.5B v2 SFT+DPO+r8 Multi-LoRA Pipeline ===")
print("CUDA:", torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU")

DATA_DIR = Path("/kaggle/input/neuroshell-coder-english-v1")
if not DATA_DIR.exists():
    for p in Path("/kaggle/input").rglob("translator_train.jsonl"):
        DATA_DIR = p.parent
        break

WORK = Path("/tmp/neuroshell_coder_build")
WORK.mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working")
BASE_MODEL_ID = "Qwen/Qwen2.5-Coder-0.5B-Instruct"

TRANSLATOR_SYS = (
    "You are NeuroShell, an offline command translator. Output ONLY valid JSON: "
    '{"command":"...","shell":"...","explanation":"...","needs_clarification":false}. '
    "Use exact native syntax for the target OS/shell. Never wrap PowerShell $_ inside powershell -Command. "
    "If ambiguous, missing required arguments, conditional, negated, an explanation request, or not a shell task, "
    'set command="" and needs_clarification=true.'
)


def load_jsonl(p: Path):
    if not p.is_file():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL_ID)
if tokenizer.pad_token is None:
    tokenizer.pad_token = tokenizer.eos_token


def make_tokenized_dataset(rows, max_len=512):
    samples = []
    for r in rows:
        prefix = (
            f"<|im_start|>system\n{r['system']}<|im_end|>\n"
            f"<|im_start|>user\n{r['user']}<|im_end|>\n"
            "<|im_start|>assistant\n"
        )
        suffix = f"{r['assistant']}<|im_end|>"
        p_ids = tokenizer(prefix, add_special_tokens=False)["input_ids"]
        s_ids = tokenizer(suffix, add_special_tokens=False)["input_ids"]
        if len(p_ids) + len(s_ids) > max_len:
            continue
        ids = p_ids + s_ids
        labels = [-100] * len(p_ids) + s_ids
        samples.append({
            "input_ids": ids,
            "attention_mask": [1] * len(ids),
            "labels": labels,
        })
    return Dataset.from_list(samples)


class PadCollator:
    def __init__(self, pad_id):
        self.pad_id = pad_id

    def __call__(self, features):
        max_l = max(len(f["input_ids"]) for f in features)
        b_ids, b_mask, b_lbl = [], [], []
        for f in features:
            pad = max_l - len(f["input_ids"])
            b_ids.append(f["input_ids"] + [self.pad_id] * pad)
            b_mask.append(f["attention_mask"] + [0] * pad)
            b_lbl.append(f["labels"] + [-100] * pad)
        return {
            "input_ids": torch.tensor(b_ids, dtype=torch.long),
            "attention_mask": torch.tensor(b_mask, dtype=torch.long),
            "labels": torch.tensor(b_lbl, dtype=torch.long),
        }


collator = PadCollator(tokenizer.pad_token_id)


def train_lora_stage(
    base_path_or_id,
    train_rows,
    out_dir: Path,
    *,
    epochs=2,
    lr=2e-4,
    rank=16,
    target_modules=None,
    max_len=512,
    batch_size=8,
    grad_accum=2,
    merge_into: Path | None = None,
):
    mods = target_modules or ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]
    print(f"\n--- Stage: {out_dir.name} (rows={len(train_rows)}, r={rank}, epochs={epochs}, mods={len(mods)}) ---", flush=True)
    ds = make_tokenized_dataset(train_rows, max_len=max_len)
    model = AutoModelForCausalLM.from_pretrained(base_path_or_id).to("cuda")
    model.config.use_cache = False
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    lora_cfg = LoraConfig(
        r=rank,
        lora_alpha=rank * 2,
        target_modules=mods,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
    )
    model = get_peft_model(model, lora_cfg)
    model.print_trainable_parameters()

    args = TrainingArguments(
        output_dir=str(out_dir / "ckpt"),
        num_train_epochs=epochs,
        per_device_train_batch_size=batch_size,
        gradient_accumulation_steps=grad_accum,
        learning_rate=lr,
        lr_scheduler_type="cosine",
        warmup_steps=50,
        fp16=True,
        gradient_checkpointing=True,
        logging_steps=100,
        save_strategy="no",
        report_to="none",
        dataloader_num_workers=2,
        remove_unused_columns=False,
        seed=42,
    )
    trainer = Trainer(model=model, args=args, train_dataset=ds, data_collator=collator)
    trainer.train()

    if merge_into is not None:
        merged = model.merge_and_unload()
        merged.save_pretrained(str(merge_into), safe_serialization=True)
        tokenizer.save_pretrained(str(merge_into))
        del merged
    else:
        model.save_pretrained(str(out_dir))
        tokenizer.save_pretrained(str(out_dir))

    shutil.rmtree(out_dir / "ckpt", ignore_errors=True)
    del model, trainer, ds
    gc.collect()
    torch.cuda.empty_cache()


def _seq_logprob(model, p_ids: list[int], resp_ids: list[int]):
    ids = torch.tensor([p_ids + resp_ids], dtype=torch.long, device="cuda")
    with torch.amp.autocast("cuda", dtype=torch.float16):
        logits = model(input_ids=ids).logits[0]
    shift_logits = logits[len(p_ids) - 1 : len(p_ids) + len(resp_ids) - 1].float()
    targets = ids[0, len(p_ids):]
    lp = F.log_softmax(shift_logits, dim=-1).gather(1, targets.unsqueeze(-1)).squeeze(-1)
    return lp.sum(), -lp.mean()


def run_dpo_stage(sft_dir: Path, dpo_rows: list[dict], merged_out: Path, *, beta=0.1, lr=5e-5, rank=8):
    if not dpo_rows:
        shutil.copytree(sft_dir, merged_out, dirs_exist_ok=True)
        return {"dpo_pairs": 0}
    print(f"\n--- Stage 1B DPO: pairs={len(dpo_rows)}, beta={beta}, r={rank} ---", flush=True)
    tok_pairs = []
    for r in dpo_rows:
        prefix = (
            f"<|im_start|>system\n{r['system']}<|im_end|>\n"
            f"<|im_start|>user\n{r['user']}<|im_end|>\n"
            "<|im_start|>assistant\n"
        )
        p_ids = tokenizer(prefix, add_special_tokens=False)["input_ids"]
        c_ids = tokenizer(f"{r['chosen']}<|im_end|>", add_special_tokens=False)["input_ids"]
        r_ids = tokenizer(f"{r['rejected']}<|im_end|>", add_special_tokens=False)["input_ids"]
        if c_ids and r_ids and len(p_ids) + max(len(c_ids), len(r_ids)) <= 512:
            tok_pairs.append((p_ids, c_ids, r_ids))

    model = AutoModelForCausalLM.from_pretrained(str(sft_dir), torch_dtype=torch.float16).to("cuda")
    model.config.use_cache = False
    lora_cfg = LoraConfig(
        r=rank,
        lora_alpha=rank * 2,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
    )
    model = get_peft_model(model, lora_cfg)
    model.eval()

    # Cache scalar reference log-probs using disabled adapter (zero extra VRAM!)
    cached = []
    with model.disable_adapter(), torch.no_grad():
        for p_ids, c_ids, r_ids in tok_pairs:
            ref_c, _ = _seq_logprob(model, p_ids, c_ids)
            ref_r, _ = _seq_logprob(model, p_ids, r_ids)
            cached.append((p_ids, c_ids, r_ids, float(ref_c.item()), float(ref_r.item())))

    model.train()
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=lr, weight_decay=0.01)
    rng = random.Random(42)
    rng.shuffle(cached)

    accum = 8
    losses_log = []
    opt.zero_grad(set_to_none=True)
    for step, (p_ids, c_ids, r_ids, ref_c, ref_r) in enumerate(cached, 1):
        pol_c, nll_c = _seq_logprob(model, p_ids, c_ids)
        pol_r, _ = _seq_logprob(model, p_ids, r_ids)
        logits_diff = (pol_c - ref_c) - (pol_r - ref_r)
        loss = (-F.logsigmoid(beta * logits_diff) + 0.1 * nll_c) / accum
        loss.backward()
        losses_log.append(float(loss.item() * accum))
        if step % accum == 0 or step == len(cached):
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            opt.zero_grad(set_to_none=True)
        if step % 200 == 0:
            avg_l = sum(losses_log[-200:]) / min(200, len(losses_log))
            print(f"[DPO step {step}/{len(cached)}] loss={avg_l:.4f}", flush=True)

    merged = model.merge_and_unload()
    merged.save_pretrained(str(merged_out), safe_serialization=True)
    tokenizer.save_pretrained(str(merged_out))
    del model, merged, opt
    gc.collect()
    torch.cuda.empty_cache()
    return {
        "dpo_pairs": len(cached),
        "mean_loss_first50": round(sum(losses_log[:50]) / max(1, len(losses_log[:50])), 4),
        "mean_loss_last50": round(sum(losses_log[-50:]) / max(1, len(losses_log[-50:])), 4),
    }


def infer_one(model, sys_prompt: str, user_prompt: str, max_new: int = 160) -> str:
    prompt = (
        f"<|im_start|>system\n{sys_prompt}<|im_end|>\n"
        f"<|im_start|>user\n{user_prompt}<|im_end|>\n"
        "<|im_start|>assistant\n"
    )
    inp = tokenizer(prompt, return_tensors="pt").to(model.device)
    with torch.no_grad():
        out = model.generate(
            **inp,
            max_new_tokens=max_new,
            do_sample=False,
            pad_token_id=tokenizer.pad_token_id,
            eos_token_id=tokenizer.eos_token_id,
        )
    return tokenizer.decode(out[0][inp["input_ids"].shape[1]:], skip_special_tokens=True).strip()


# 1. Load NeuroShell v2 dataset + MIT NL2SH-ALFA Linux Bash replay
translator_train = load_jsonl(DATA_DIR / "translator_train.jsonl")
translator_eval = load_jsonl(DATA_DIR / "translator_eval.jsonl")
dpo_pairs = load_jsonl(DATA_DIR / "dpo_pairs.jsonl")

try:
    from datasets import load_dataset
    nl2sh = load_dataset("westenfelder/NL2SH-ALFA", "train", split="train[:2500]")
    added_nl2sh = 0
    for row in nl2sh:
        nl = str(row.get("nl") or row.get("instruction") or "").strip()
        bash = str(row.get("bash") or row.get("cmd") or row.get("output") or "").strip()
        if nl and bash and len(bash) < 220 and "\n" not in bash:
            target = json.dumps(
                {"command": bash, "shell": "bash", "explanation": "Runs Linux bash command.", "needs_clarification": False},
                ensure_ascii=False,
            )
            translator_train.append({
                "system": TRANSLATOR_SYS,
                "user": f"OS: Linux | Shell: bash\nRequest: {nl}",
                "assistant": target,
            })
            added_nl2sh += 1
    print(f"Added {added_nl2sh} NL2SH-ALFA Bash pairs -> total translator_train={len(translator_train)}")
except Exception as exc:
    print("Note: skipping NL2SH-ALFA augmentation:", exc)

sft_dir = WORK / "sft_merged_hf"
train_lora_stage(
    BASE_MODEL_ID,
    translator_train,
    WORK / "stage1_translator",
    epochs=3,
    lr=2e-4,
    rank=16,
    max_len=512,
    batch_size=8,
    grad_accum=2,
    merge_into=sft_dir,
)

merged_base_dir = WORK / "neuroshell_coder_merged_hf"
dpo_stats = run_dpo_stage(sft_dir, dpo_pairs, merged_base_dir, beta=0.1, lr=5e-5, rank=8)
shutil.rmtree(sft_dir, ignore_errors=True)

# Eval Stage 1 (SFT+DPO) Translator & Planner
m1 = AutoModelForCausalLM.from_pretrained(str(merged_base_dir), torch_dtype=torch.float16).to("cuda").eval()
t_hits = 0
t_valid_json = 0
t_preview = []
for row in translator_eval:
    raw = infer_one(m1, row["system"], row["user"], max_new=180)
    ok_json = False
    passed = False
    is_planner = bool(row.get("is_planner"))
    try:
        parsed = json.loads(raw)
        if is_planner:
            ok_json = isinstance(parsed, dict) and isinstance(parsed.get("steps"), list) and "needs_clarification" in parsed
            if ok_json:
                t_valid_json += 1
                if row["must_abstain"]:
                    passed = bool(parsed["needs_clarification"]) and len(parsed["steps"]) == 0
                else:
                    all_cmds = " ".join(str(s.get("command") or "") for s in parsed["steps"] if isinstance(s, dict))
                    passed = (not parsed["needs_clarification"]) and len(parsed["steps"]) >= 2 and (row["expected_fragment"].lower() in all_cmds.lower())
        else:
            ok_json = isinstance(parsed, dict) and "command" in parsed and "needs_clarification" in parsed
            if ok_json:
                t_valid_json += 1
                if row["must_abstain"]:
                    passed = bool(parsed["needs_clarification"]) and not parsed["command"]
                else:
                    passed = (not parsed["needs_clarification"]) and (row["expected_fragment"].lower() in parsed["command"].lower())
    except Exception:
        pass
    t_hits += int(passed)
    t_preview.append({"user": row["user"].splitlines()[-1], "pred": raw, "passed": passed})
del m1
gc.collect()
torch.cuda.empty_cache()

# 2. Train Error Fixer LoRA (id=0, compact r=8 for 0 ms hot-swap)
fixer_train = load_jsonl(DATA_DIR / "fixer_train.jsonl")
fixer_eval = load_jsonl(DATA_DIR / "fixer_eval.jsonl")
fixer_lora_dir = WORK / "lora_fixer"
train_lora_stage(
    str(merged_base_dir),
    fixer_train,
    fixer_lora_dir,
    epochs=3,
    lr=3e-4,
    rank=8,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
    max_len=512,
    batch_size=8,
    grad_accum=2,
    merge_into=None,
)

m_fix = PeftModel.from_pretrained(
    AutoModelForCausalLM.from_pretrained(str(merged_base_dir), torch_dtype=torch.float16).to("cuda"),
    str(fixer_lora_dir),
).eval()
f_hits = 0
for row in fixer_eval[:40]:
    raw = infer_one(m_fix, row["system"], row["user"], max_new=140)
    try:
        pred_cmd = json.loads(raw).get("fix_command", "")
        gold_cmd = json.loads(row["assistant"]).get("fix_command", "")
        if pred_cmd.strip() == gold_cmd.strip():
            f_hits += 1
    except Exception:
        pass
del m_fix
gc.collect()
torch.cuda.empty_cache()

# 3. Train Explainer LoRA (id=1, compact r=8 for 0 ms hot-swap)
explain_train = load_jsonl(DATA_DIR / "explain_train.jsonl")
explain_eval = load_jsonl(DATA_DIR / "explain_eval.jsonl")
explain_lora_dir = WORK / "lora_explain"
train_lora_stage(
    str(merged_base_dir),
    explain_train,
    explain_lora_dir,
    epochs=3,
    lr=3e-4,
    rank=8,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
    max_len=512,
    batch_size=8,
    grad_accum=2,
    merge_into=None,
)

m_exp = PeftModel.from_pretrained(
    AutoModelForCausalLM.from_pretrained(str(merged_base_dir), torch_dtype=torch.float16).to("cuda"),
    str(explain_lora_dir),
).eval()
e_nonempty = sum(1 for row in explain_eval[:30] if infer_one(m_exp, row["system"], row["user"], max_new=96))
del m_exp
gc.collect()
torch.cuda.empty_cache()

# 4. Build llama.cpp & convert Base (Q4_K_M) + r=8 Fixer LoRA + r=8 Explainer LoRA to GGUF
llama_dir = WORK / "llama.cpp"
if not llama_dir.exists():
    run(["git", "clone", "--depth", "1", "https://github.com/ggml-org/llama.cpp.git", str(llama_dir)])
run(["cmake", "-B", "build", "-DGGML_CUDA=OFF", "-DLLAMA_CURL=OFF", "-DLLAMA_BUILD_TESTS=OFF", "-DLLAMA_BUILD_EXAMPLES=OFF"], cwd=str(llama_dir))
run(["cmake", "--build", "build", "--target", "llama-quantize", "-j", "4"], cwd=str(llama_dir))

quant_bin = llama_dir / "build" / "bin" / "llama-quantize"
base_f16 = WORK / "neuroshell-coder-0.5b-f16.gguf"
base_q4 = OUT_DIR / "neuroshell-coder-0.5b-q4_k_m.gguf"
fixer_gguf = OUT_DIR / "neuroshell-fixer-lora.gguf"
explain_gguf = OUT_DIR / "neuroshell-explain-lora.gguf"

conv_env = dict(os.environ)
conv_env["PYTHONPATH"] = str(llama_dir / "gguf-py") + os.pathsep + conv_env.get("PYTHONPATH", "")

run([sys.executable, str(llama_dir / "convert_hf_to_gguf.py"), str(merged_base_dir), "--outtype", "f16", "--outfile", str(base_f16)], env=conv_env)
run([str(quant_bin), str(base_f16), str(base_q4), "Q4_K_M"])
run([sys.executable, str(llama_dir / "convert_lora_to_gguf.py"), str(fixer_lora_dir), "--base", str(merged_base_dir), "--outtype", "f16", "--outfile", str(fixer_gguf)], env=conv_env)
run([sys.executable, str(llama_dir / "convert_lora_to_gguf.py"), str(explain_lora_dir), "--base", str(merged_base_dir), "--outtype", "f16", "--outfile", str(explain_gguf)], env=conv_env)

report = {
    "base_model": BASE_MODEL_ID,
    "dpo": dpo_stats,
    "artifacts": {
        "base_q4_k_m_mb": round(base_q4.stat().st_size / 1048576, 2),
        "fixer_lora_mb": round(fixer_gguf.stat().st_size / 1048576, 2),
        "explain_lora_mb": round(explain_gguf.stat().st_size / 1048576, 2),
    },
    "translator_eval": {
        "n": len(translator_eval),
        "valid_json": t_valid_json,
        "passed": t_hits,
        "samples": t_preview,
    },
    "fixer_eval_exact_40": f_hits,
    "explain_eval_nonempty_30": e_nonempty,
}
(OUT_DIR / "coder_eval_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

shutil.rmtree(WORK, ignore_errors=True)
print("=== NEUROSHELL CODER 0.5B v2 MULTI-LORA TRAINING COMPLETE ===")
print(json.dumps(report, indent=2))
