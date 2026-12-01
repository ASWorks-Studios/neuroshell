"""
Kaggle GPU Training Kernel — NeuroShell BGE-Small INT8 (English 5-Ecosystem Router & RAG)
Fine-tunes BAAI/bge-small-en-v1.5 with hard-negative MultipleNegativesRankingLoss + CosineSimilarityLoss
on strictly English commands across PowerShell, CMD, Linux, macOS, Git, and GitHub CLI (gh).
Exports fused CLS+L2-Normalized ONNX quantized to QUInt8 (~32 MB) + WordPiece vocab.txt.
"""
import json
import subprocess
import sys
from pathlib import Path


def pip_install(*pkgs):
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", *pkgs])


subprocess.call([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"])
pip_install("sentence-transformers>=3.0.0", "onnx>=1.16.0", "onnxruntime>=1.18.0", "datasets>=2.19.0")

import numpy as np
import onnxruntime as ort
import torch
import torch.nn as nn
import torch.nn.functional as F
from datasets import Dataset
from onnxruntime.quantization import QuantType, quantize_dynamic
from sentence_transformers import (
    SentenceTransformer,
    SentenceTransformerTrainer,
    SentenceTransformerTrainingArguments,
    losses,
)
from transformers import AutoModel, AutoTokenizer

print("=== NeuroShell BGE-Small INT8 Training Kernel ===")
print("CUDA:", torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU")

DATA_DIR = Path("/kaggle/input/neuroshell-bge-english-v1")
if not DATA_DIR.exists():
    for p in Path("/kaggle/input").rglob("catalog.json"):
        DATA_DIR = p.parent
        break

OUT_DIR = Path("/kaggle/working")
HF_DIR = Path("/tmp/neuroshell_bge_hf")
HF_DIR.mkdir(parents=True, exist_ok=True)

CATALOG = json.loads((DATA_DIR / "catalog.json").read_text(encoding="utf-8"))
EVAL_DATA = json.loads((DATA_DIR / "eval_cases.json").read_text(encoding="utf-8"))


def load_jsonl(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


triplets = load_jsonl(DATA_DIR / "train_triplets.jsonl")
cos_pairs = load_jsonl(DATA_DIR / "cosine_pairs.jsonl")
print(f"Loaded {len(CATALOG)} actions, {len(triplets)} triplets, {len(cos_pairs)} cosine pairs")

# Add ~1,200 general English NLI replay triplets so general phrase similarity doesn't collapse
try:
    from datasets import load_dataset
    nli = load_dataset("sentence-transformers/all-nli", "triplet", split="train[:1200]")
    for row in nli:
        triplets.append({
            "anchor": row["anchor"],
            "positive": row["positive"],
            "negative": row["negative"],
            "intent": "general_replay",
        })
    print(f"Added 1,200 general English NLI replay triplets -> {len(triplets)}")
except Exception as exc:
    print("Skipping external NLI replay:", exc)

BASE_MODEL = "BAAI/bge-small-en-v1.5"
model = SentenceTransformer(BASE_MODEL, device="cuda" if torch.cuda.is_available() else "cpu")
model.max_seq_length = 128


def evaluate_st(st_model, label):
    proto_texts = [p for spec in CATALOG for p in spec["prototypes"]]
    proto_intents = [spec["id"] for spec in CATALOG for _ in spec["prototypes"]]
    proto_embs = st_model.encode(proto_texts, normalize_embeddings=True, batch_size=64, show_progress_bar=False)

    eval_queries = [c["query"] for c in EVAL_DATA["intent_eval"]]
    eval_truth = [c["intent"] for c in EVAL_DATA["intent_eval"]]
    q_embs = st_model.encode(eval_queries, normalize_embeddings=True, batch_size=64, show_progress_bar=False)
    sims = q_embs @ proto_embs.T
    correct = 0
    margins = []
    for i, truth in enumerate(eval_truth):
        best = {}
        for j, iid in enumerate(proto_intents):
            s = float(sims[i, j])
            if iid not in best or s > best[iid]:
                best[iid] = s
        ranked = sorted(best.items(), key=lambda kv: kv[1], reverse=True)
        if ranked[0][0] == truth:
            correct += 1
        margins.append(ranked[0][1] - ranked[1][1])

    chatter_embs = st_model.encode(EVAL_DATA["chatter_negatives"], normalize_embeddings=True, batch_size=64, show_progress_bar=False)
    chatter_sims = np.max(chatter_embs @ proto_embs.T, axis=1)
    res = {
        "label": label,
        "held_out_top1": round(correct / max(1, len(eval_truth)), 4),
        "held_out_hits": f"{correct}/{len(eval_truth)}",
        "avg_intent_margin": round(float(np.mean(margins)), 4),
        "chatter_mean_max_sim": round(float(np.mean(chatter_sims)), 4),
        "chatter_worst_sim": round(float(np.max(chatter_sims)), 4),
    }
    print(f"[EVAL {label}]", json.dumps(res))
    return res


baseline_eval = evaluate_st(model, "baseline_bge_small_fp32")

ds_trip = Dataset.from_list([
    {"anchor": r["anchor"], "positive": r["positive"], "negative": r["negative"]}
    for r in triplets
])
ds_cos = Dataset.from_list([
    {"sentence1": r["s1"], "sentence2": r["s2"], "score": float(r["score"])}
    for r in cos_pairs
])

mnrl_loss = losses.MultipleNegativesRankingLoss(model=model, scale=20.0)
cos_loss = losses.CosineSimilarityLoss(model=model)

args = SentenceTransformerTrainingArguments(
    output_dir="/tmp/bge_ckpt",
    num_train_epochs=6,
    per_device_train_batch_size=64,
    learning_rate=4e-5,
    warmup_steps=50,
    fp16=torch.cuda.is_available(),
    logging_steps=100,
    save_strategy="no",
    report_to="none",
    seed=42,
)

trainer = SentenceTransformerTrainer(
    model=model,
    args=args,
    train_dataset={"mnrl": ds_trip, "cosine": ds_cos},
    loss={"mnrl": mnrl_loss, "cosine": cos_loss},
)
trainer.train()

finetuned_eval = evaluate_st(model, "finetuned_bge_fp32")
model.save(str(HF_DIR))


class BgeOnnxWrapper(nn.Module):
    def __init__(self, encoder):
        super().__init__()
        self.encoder = encoder

    def forward(self, input_ids, attention_mask, token_type_ids):
        out = self.encoder(
            input_ids=input_ids,
            attention_mask=attention_mask,
            token_type_ids=token_type_ids,
        )
        cls_emb = out.last_hidden_state[:, 0, :]
        return F.normalize(cls_emb, p=2, dim=-1)


hf_encoder = AutoModel.from_pretrained(str(HF_DIR)).eval().cpu()
tokenizer = AutoTokenizer.from_pretrained(str(HF_DIR))
wrapper = BgeOnnxWrapper(hf_encoder).eval()

dummy = tokenizer("show local device ipv4 address", return_tensors="pt", padding="max_length", max_length=32, truncation=True)
fp32_onnx = Path("/tmp/bge_small_fp32.onnx")
int8_onnx = OUT_DIR / "bge_small_int8.onnx"

torch.onnx.export(
    wrapper,
    (dummy["input_ids"], dummy["attention_mask"], dummy["token_type_ids"]),
    str(fp32_onnx),
    input_names=["input_ids", "attention_mask", "token_type_ids"],
    output_names=["sentence_embedding"],
    dynamic_axes={
        "input_ids": {0: "batch", 1: "seq"},
        "attention_mask": {0: "batch", 1: "seq"},
        "token_type_ids": {0: "batch", 1: "seq"},
        "sentence_embedding": {0: "batch"},
    },
    opset_version=17,
    do_constant_folding=True,
    dynamo=False,
)

quantize_dynamic(
    model_input=str(fp32_onnx),
    model_output=str(int8_onnx),
    weight_type=QuantType.QUInt8,
)

vocab_items = sorted(tokenizer.get_vocab().items(), key=lambda kv: kv[1])
(OUT_DIR / "vocab.txt").write_text("\n".join(tok for tok, _ in vocab_items) + "\n", encoding="utf-8")

sess_fp32 = ort.InferenceSession(str(fp32_onnx), providers=["CPUExecutionProvider"])
sess_int8 = ort.InferenceSession(str(int8_onnx), providers=["CPUExecutionProvider"])


def ort_embed(sess, texts):
    embs = []
    for t in texts:
        enc = tokenizer(t, return_tensors="np", truncation=True, max_length=128)
        out = sess.run(None, {
            "input_ids": enc["input_ids"].astype(np.int64),
            "attention_mask": enc["attention_mask"].astype(np.int64),
            "token_type_ids": enc["token_type_ids"].astype(np.int64),
        })[0]
        embs.append(out[0])
    return np.stack(embs, axis=0)


test_texts = [c["query"] for c in EVAL_DATA["intent_eval"]]
e32 = ort_embed(sess_fp32, test_texts)
e8 = ort_embed(sess_int8, test_texts)
fidelity = float(np.mean(np.sum(e32 * e8, axis=1)))

report = {
    "base_model": BASE_MODEL,
    "bge_small_int8_mb": round(int8_onnx.stat().st_size / 1048576, 2),
    "fp32_vs_int8_cosine": round(fidelity, 5),
    "baseline": baseline_eval,
    "finetuned": finetuned_eval,
}
(OUT_DIR / "bge_eval_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
print("=== NEUROSHELL BGE TRAINING COMPLETE ===")
print(json.dumps(report, indent=2))
