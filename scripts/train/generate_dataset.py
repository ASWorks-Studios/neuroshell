# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
NeuroShell High-Density Synthetic Dataset Generator.
Generates domain-specialized, strictly English natural-language to shell-command pairs/triplets
for fine-tuning NeuroShell's on-device BGE-Small INT8 router and Qwen2.5-Coder-0.5B SLM.
"""

import json
import random
import shutil
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Recipe:
    action_id: str
    category: str
    canonical_nl: str
    default_cmd: str
    powershell_cmd: str = ""
    cmd_exe: str = ""
    parameters: dict[str, list[str]] = field(default_factory=dict)
    nl_templates: list[str] = field(default_factory=list)
    hard_negatives: list[str] = field(default_factory=list)
    is_destructive: bool = False
    explanation: str = ""


# ══════════════════════════════════════════════════════════════════════════════
# MASTER CANONICAL ACTION RECIPES
# ══════════════════════════════════════════════════════════════════════════════

CATALOG_PATH = Path(__file__).with_name("action_catalog.json")
RECIPES = [Recipe(**item) for item in json.loads(CATALOG_PATH.read_text(encoding="utf-8"))]

# ══════════════════════════════════════════════════════════════════════════════
# SYNTHETIC DATASET BUILDER
# ══════════════════════════════════════════════════════════════════════════════

def generate_variations_for_recipe(recipe: Recipe, target_count: int = 50) -> list[dict]:
    """Generates synthetic training pairs and triplets for a single recipe."""
    results: list[dict] = []

    # Parameter substitution helpers
    param_keys = list(recipe.parameters.keys())

    def get_sample_params() -> dict[str, str]:
        p = {}
        for k, vals in recipe.parameters.items():
            p[k] = random.choice(vals)
        return p

    def safe_sub(text: str, p: dict[str, str]) -> str:
        res = text
        for k, v in p.items():
            res = res.replace(f"{{{k}}}", str(v))
        return res

    # 1. Base NL templates with parameter interpolation
    for template in recipe.nl_templates:
        if param_keys:
            # Sample multiple combinations
            for _ in range(max(1, target_count // len(recipe.nl_templates))):
                params = get_sample_params()
                query = safe_sub(template, params)
                pos_cmd = safe_sub(recipe.default_cmd, params)
                pwsh_cmd = safe_sub(recipe.powershell_cmd or recipe.default_cmd, params)
                cmd_cmd = safe_sub(recipe.cmd_exe or recipe.default_cmd, params)

                # Negative sampling
                neg = random.choice(recipe.hard_negatives) if recipe.hard_negatives else "echo 'invalid command'"

                results.append({
                    "action_id": recipe.action_id,
                    "category": recipe.category,
                    "query": query,
                    "template_id": template,
                    "target_cmd": pos_cmd,
                    "powershell_cmd": pwsh_cmd,
                    "cmd_cmd": cmd_cmd,
                    "hard_negative": safe_sub(neg, params),
                    "is_destructive": recipe.is_destructive,
                })
        else:
            neg = random.choice(recipe.hard_negatives) if recipe.hard_negatives else "echo 'invalid command'"
            results.append({
                "action_id": recipe.action_id,
                "category": recipe.category,
                "query": template,
                "template_id": template,
                "target_cmd": recipe.default_cmd,
                "powershell_cmd": recipe.powershell_cmd or recipe.default_cmd,
                "cmd_cmd": recipe.cmd_exe or recipe.default_cmd,
                "hard_negative": neg,
                "is_destructive": recipe.is_destructive,
            })

    # 2. Add conversational variations (e.g. please, how do i, can you, terminal command to)
    prefixes = ["", "please ", "can you ", "i want to ", "help me "]
    suffixes = ["", " please", " in terminal"]

    base_samples = list(results)
    if not base_samples:
        return []
    while len(results) < target_count:
        base = random.choice(base_samples)
        p = random.choice(prefixes)
        s = random.choice(suffixes)
        q = f"{p}{base['query']}{s}".strip()
        new_item = dict(base)
        new_item["query"] = q
        results.append(new_item)

    unique = {}
    for row in results:
        if "{" not in row["query"] and "{" not in row["target_cmd"]:
            unique.setdefault(row["query"], row)
    return list(unique.values())[:target_count]


# ══════════════════════════════════════════════════════════════════════════════
# MASTER 7-CATEGORY QUOTAS (Section 4.1 of Master Plan)
# ══════════════════════════════════════════════════════════════════════════════

MASTER_CATEGORY_MAPPING: dict[str, str] = {
    # 1. Standard Polyglot & Git (Plan: 120,000 pairs)
    "POLYGLOT_DEV": "POLYGLOT_DEV",
    "GIT": "POLYGLOT_DEV",
    "DOCKER": "POLYGLOT_DEV",
    "K8S": "POLYGLOT_DEV",

    # 2. Linux & SysAdmin Core (Plan: 80,000 pairs)
    "SYSADMIN_CORE": "SYSADMIN_CORE",
    "PROCESS": "SYSADMIN_CORE",
    "SYSTEM": "SYSADMIN_CORE",
    "FILESYSTEM": "SYSADMIN_CORE",
    "NETWORK": "SYSADMIN_CORE",

    # 3. Recon & Scanning (Plan: 60,000 pairs)
    "RECON_SCANNING": "RECON_SCANNING",

    # 4. Web Security & Fuzzing (Plan: 90,000 pairs)
    "WEB_SECURITY": "WEB_SECURITY",

    # 5. Privilege Escalation (Plan: 45,000 pairs)
    "PRIVESC": "PRIVESC",

    # 6. Password & Cryptography (Plan: 35,000 pairs)
    "CRACKING": "CRACKING",

    # 7. Multi-Step Orchestration (Plan: 70,000 pairs)
    "ORCHESTRATION": "ORCHESTRATION",
}

BASE_CATEGORY_QUOTAS: dict[str, int] = {
    "POLYGLOT_DEV": 120_000,
    "SYSADMIN_CORE": 80_000,
    "RECON_SCANNING": 60_000,
    "WEB_SECURITY": 90_000,
    "PRIVESC": 45_000,
    "CRACKING": 35_000,
    "ORCHESTRATION": 70_000,
}


def build_full_corpus(target_total_samples: int = 500000) -> tuple[list[dict], list[dict]]:
    """
    Builds the entire multi-domain synthetic dataset across all 7 Master Plan categories.
    Returns deduplicated synthetic variations; requested count is an upper target.
    """
    random.seed(42)
    corpus: list[dict] = []
    actions_catalog: list[dict] = []

    scale = target_total_samples / 500000.0
    cat_quotas = {k: int(v * scale) for k, v in BASE_CATEGORY_QUOTAS.items()}

    # Group recipes by master category
    grouped: dict[str, list[Recipe]] = {}
    for r in RECIPES:
        master_cat = MASTER_CATEGORY_MAPPING.get(r.category, "SYSADMIN_CORE")
        grouped.setdefault(master_cat, []).append(r)

    print("\n📊 7-Category Dataset Allocation Targets:")
    for master_cat, quota in cat_quotas.items():
        rec_count = len(grouped.get(master_cat, []))
        print(f"  • {master_cat:<18} Target: {quota:>7,} pairs ({rec_count} canonical recipes)")

    for master_cat, rec_list in grouped.items():
        quota = cat_quotas.get(master_cat, 50000)
        per_rec = max(50, quota // len(rec_list))

        for recipe in rec_list:
            actions_catalog.append({
                "action_id": recipe.action_id,
                "category": recipe.category,
                "master_category": master_cat,
                "canonical_nl": recipe.canonical_nl,
                "default_cmd": recipe.default_cmd,
                "powershell_cmd": recipe.powershell_cmd or recipe.default_cmd,
                "cmd_exe": recipe.cmd_exe or recipe.default_cmd,
                "is_destructive": recipe.is_destructive,
                "explanation": recipe.explanation,
            })

            variations = generate_variations_for_recipe(recipe, target_count=per_rec)
            corpus.extend(variations)

    random.shuffle(corpus)
    return corpus, actions_catalog


def main():
    import argparse
    parser = argparse.ArgumentParser(description="NeuroShell Synthetic Dataset Generator")
    parser.add_argument("--samples", type=int, default=500000, help="Target total training pairs (default: 500000)")
    args = parser.parse_args()

    print("=" * 70)
    print("🧠 NeuroShell Synthetic Dataset & Canonical Recipe Generator")
    print(f"Target Volume: {args.samples:,} samples across {len(RECIPES)} recipes")
    print("=" * 70)

    output_dir = Path(__file__).resolve().parent.parent.parent / "data" / "kaggle_dataset"
    output_dir.mkdir(parents=True, exist_ok=True)
    for source in (Path(__file__).with_name("training_contract.py"),
                   Path(__file__).with_name("requirements-training.txt"),
                   Path(__file__).resolve().parents[2] / "intelligence" / "model_artifacts.py"):
        shutil.copy2(source, output_dir / source.name)

    print(f"[*] Generating multi-domain corpus for {len(RECIPES)} canonical recipes...")
    corpus, catalog = build_full_corpus(target_total_samples=args.samples)
    print(f"[+] Successfully generated {len(corpus):,} training samples across {len(catalog)} canonical actions.")

    # 1. Save training JSONL
    train_file = output_dir / "neuroshell_train.jsonl"
    print(f"[*] Writing {len(corpus):,} training pairs to {train_file.name}...")
    with open(train_file, "w", encoding="utf-8") as f:
        for item in corpus:
            f.write(json.dumps(item) + "\n")
    print(f"[+] Saved training dataset: {train_file} ({train_file.stat().st_size / (1024*1024):.2f} MB)")

    # 2. Save Canonical Recipe Catalog JSON
    catalog_file = output_dir / "canonical_recipes.json"
    with open(catalog_file, "w", encoding="utf-8") as f:
        json.dump(catalog, f, indent=2)
    print(f"[+] Saved canonical catalog: {catalog_file} ({catalog_file.stat().st_size / 1024:.2f} KB)")

    # 3. Create Kaggle Dataset Metadata
    metadata_file = output_dir / "dataset-metadata.json"
    metadata = {
        "title": "neuroshell-command-corpus",
        "id": "abneeshsingh/neuroshell-command-corpus",
        "licenses": [{"name": "apache-2.0"}]
    }
    with open(metadata_file, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)
    print(f"[+] Saved Kaggle dataset metadata: {metadata_file}")

    print("=" * 70)
    print(f"✅ Phase 1 Dataset Generation Complete! Generated {len(corpus):,} samples.")
    print("=" * 70)


if __name__ == "__main__":
    main()
