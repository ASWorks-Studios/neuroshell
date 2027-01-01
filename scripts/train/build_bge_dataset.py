# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Build strictly English contrastive training dataset for BGE-Small INT8 ONNX (v2: 300+ actions).

Produces ``neuroshell/data/kaggle_bge_v1/`` with:
  - ``catalog.json``: Canonical action registry + English prototypes (300+ actions)
  - ``train_triplets.jsonl``: Hard-negative English triplets (clean + casual + typo/broken English)
  - ``cosine_pairs.jsonl``: Calibrated similarity targets for positive, sibling, and chatter pairs
  - ``eval_cases.json``: 60 unseen held-out English intent queries + chatter abstention checks
  - ``dataset-metadata.json``: Kaggle dataset upload metadata
"""
from __future__ import annotations

import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = ROOT / "scripts" / "train" / "action_catalog.json"
OUT_DIR = ROOT / "data" / "kaggle_bge_v1"

POLITE_PREFIXES = [
    "", "", "",
    "please ", "can you ", "could you ", "hey ", "just ", "show me how to ",
    "i want to ", "check ", "give me ", "help me ",
]

CASUAL_REPLACEMENTS: list[tuple[str, str]] = [
    ("show ", "display "),
    ("show ", "get "),
    ("show ", "print "),
    ("list ", "show all "),
    ("check ", "see "),
    ("current ", ""),
    ("all ", ""),
    ("directory", "folder"),
    ("memory", "ram"),
    ("processes", "apps"),
    ("repository", "repo"),
    ("pull requests", "prs"),
    ("pull request", "pr"),
    ("local device", "my pc"),
    ("on this machine", ""),
    ("in current directory", "here"),
    ("in human readable format", ""),
]

COMMON_TYPOS: dict[str, str] = {
    "address": "addres",
    "memory": "memroy",
    "process": "procss",
    "processes": "proceses",
    "repository": "repositry",
    "running": "runing",
    "directory": "directry",
    "listening": "listning",
    "check": "chk",
    "please": "pls",
    "files": "fiels",
    "delete": "delet",
    "branch": "brach",
    "docker": "dokcer",
    "kubernetes": "kubernets",
    "container": "containr",
    "battery": "batry",
    "status": "statu",
    "network": "netwrk",
    "github": "githb",
    "certificate": "certificat",
    "environment": "enviroment",
}

# Explicit high-confusion sibling groups across all 300+ actions so MNRL forces sharp cosine separation
SIBLING_GROUPS: list[list[str]] = [
    ["net_local_ip_address", "net_get_public_ip", "net_ipv6_addresses_show", "net_local_arp_devices", "net_default_gateway_only", "net_route_table"],
    ["net_wifi_status", "net_wifi_profiles", "net_wifi_scan_nearby", "net_adapters_mac_addresses", "net_interface_traffic_stats"],
    ["net_dns_lookup_domain", "net_reverse_dns_ip", "net_dns_mx_records", "net_dns_txt_records", "net_dns_servers_configured", "net_dns_cache_dump", "net_flush_dns_cache", "net_view_hosts_file"],
    ["net_http_response_headers", "net_http_get_body", "net_http_latency_timing", "net_download_url_file", "net_tls_cert_expiry", "net_curl_check_external_https", "net_proxy_env_check"],
    ["sysadmin_ss_listening_ports", "net_listening_udp_ports", "net_listening_port_count", "proc_find_port", "proc_kill_port", "net_open_connections", "net_test_port_connectivity", "net_test_https_443_domain", "sysadmin_port_pid_process_info"],
    ["proc_top_cpu", "proc_top_memory", "proc_list_all", "proc_count_running", "proc_tree_hierarchy", "sysadmin_top_thread_processes", "proc_find_by_name", "proc_command_line_args", "proc_memory_of_name", "proc_kill_by_name", "proc_kill_by_pid_exact"],
    ["sys_memory_usage", "sys_swap_pagefile_usage", "sys_ram_modules_hardware", "sys_cpu_hardware_info", "sys_gpu_info", "sys_bios_motherboard_info", "sys_system_overview_specs"],
    ["sys_free_disk_space", "sys_list_block_disks", "sys_mounted_filesystems", "sysadmin_disk_usage_top_folders", "fs_folder_size_summary", "fs_dir_total_size", "fs_find_large_files", "fs_find_files_larger_than", "fs_list_largest_15_files"],
    ["sys_usb_devices_list", "sys_pci_devices_list", "sys_audio_devices_list", "sys_display_resolution", "sys_loaded_drivers_modules", "sys_battery_status", "sys_power_plan_settings", "sys_thermal_sensors_check"],
    ["sys_os_kernel_version", "sys_hostname_whoami", "sys_date_time", "sys_last_boot_time", "sys_show_uptime_load", "sys_logged_in_sessions", "sys_user_groups_privileges", "sys_locale_encoding_info"],
    ["sys_firewall_status_readonly", "sys_security_protection_status", "sys_scheduled_tasks_list", "sys_startup_programs_list", "sys_installed_apps_list", "sys_os_updates_pending", "sys_clipboard_paste", "sys_open_cwd_gui"],
    ["sysadmin_list_running_services", "sysadmin_stopped_services_list", "sysadmin_service_status_one", "sysadmin_service_start_one", "sysadmin_service_stop_one", "sysadmin_systemctl_service_restart", "sysadmin_service_logs_one", "sys_brew_services_or_units"],
    ["sys_list_environment_vars", "sys_path_variable", "sysadmin_env_filter_pattern", "sysadmin_check_binary_path", "sys_recent_event_errors", "sysadmin_app_crash_logs", "sysadmin_open_fds_limits", "sysadmin_recent_ps_bash_history"],
    ["fs_search_text_in_files", "fs_search_text_in_single_file", "fs_search_case_insensitive_ext", "fs_find_files_by_name", "fs_list_by_extension", "fs_count_by_extension", "fs_count_lines_code", "fs_count_lines_in_file", "fs_count_words_in_file", "fs_count_files_in_dir"],
    ["fs_head_first_20_lines", "fs_tail_file", "fs_watch_tail_log", "fs_file_metadata_stat", "fs_file_acl_permissions", "fs_make_executable", "fs_check_file_encoding", "fs_pretty_print_json", "fs_preview_csv_table"],
    ["fs_list_hidden_dotfiles", "fs_list_subdirs_only", "fs_list_newest_files", "fs_find_empty_files", "fs_find_symlinks", "fs_tree_structure", "fs_list_files_in_dir_recursive", "fs_find_files_smaller_than_1mb", "fs_modified_last_1h", "fs_find_recently_modified_24h", "fs_modified_last_7d"],
    ["fs_compress_zip", "fs_extract_zip", "fs_list_zip_contents", "fs_compress_tar_gz", "fs_extract_tar_gz", "fs_list_targz_contents", "fs_sha256_checksum_file", "fs_sha1_checksum_file", "fs_md5_checksum_file", "fs_compare_two_backups"],
    ["git_status_short", "git_status_with_ignored", "git_list_untracked_files", "git_diff_unstaged", "git_show_staged_diff", "git_diff_stat_summary", "git_diff_against_main", "git_diff_names_only", "git_show_head_stat"],
    ["git_log_recent", "git_show_graph_oneline", "git_log_single_file", "git_log_search_grep", "git_shortlog_contributors", "git_commit_count_head", "git_reflog_inspect_history", "git_file_blame_history", "git_show_commit_hash"],
    ["git_switch_branch", "git_create_switch_branch", "git_delete_local_branch", "git_current_branch_name", "git_list_all_branches", "git_list_merged_branches", "git_list_remote_branches", "git_worktree_list"],
    ["git_init_repo", "git_clone_repo", "git_fetch_all_prune", "git_pull_rebase_remote", "git_pull_fast_forward_only", "git_push_origin", "git_push_force_with_lease", "git_push_all_tags", "git_create_tag_name"],
    ["git_undo_last_commit_keep_staged", "git_undo_last_commit_soft", "git_undo_last_commit_unstage", "git_discard_all_local_changes", "git_revert_commit_clean", "git_cherry_pick_commit", "git_unstage_file", "git_stash_wip", "git_stash_pop", "git_list_stashes"],
    ["gh_auth_status", "gh_repo_list", "gh_repo_view", "gh_repo_open_browser", "gh_repo_clone", "gh_cross_repo_status", "gh_ssh_keys_github", "gh_secret_list_repo", "gh_variable_list_repo", "gh_actions_cache_list"],
    ["gh_pr_list", "gh_pr_list_merged", "gh_pr_list_mine", "gh_pr_status", "gh_pr_checks", "gh_pr_create", "gh_pr_view_current", "gh_pr_diff_current", "gh_pr_view_browser", "gh_pr_checkout_num", "gh_pr_view_num"],
    ["gh_issue_list", "gh_issue_status_mine", "gh_issue_list_closed", "gh_run_list", "gh_run_watch", "gh_run_view_failed_logs", "gh_run_rerun_failed", "gh_workflow_list", "gh_release_list", "gh_release_view_latest", "gh_gist_list"],
    ["docker_list_running_containers", "docker_ps_all", "docker_stats_snapshot", "docker_system_disk_usage", "docker_version_check", "docker_system_info", "docker_inspect_container", "docker_top_processes", "docker_port_mappings", "docker_build_image_tag"],
    ["docker_compose_up_detached", "docker_compose_status", "docker_compose_logs", "docker_compose_pull", "docker_compose_build", "docker_compose_restart", "docker_compose_stop", "docker_compose_down_volumes", "docker_cleanup_stopped_and_unused_images", "docker_prune_containers_only", "docker_prune_images_only", "docker_prune_system_all"],
    ["k8s_get_nodes", "k8s_current_context", "k8s_get_all_resources", "k8s_get_namespaces", "k8s_get_pods_namespace", "k8s_get_pods_all_ns", "k8s_get_events_sorted", "k8s_top_pods_metrics", "k8s_top_nodes_metrics", "k8s_get_ingress_all", "k8s_cluster_info"],
    ["dev_python_version", "dev_pip_list_installed", "dev_pip_freeze_export", "dev_pip_check_conflicts", "pkg_pip_install", "polyglot_python_list_outdated", "polyglot_python_create_venv", "py_run_pytest", "dev_python_unittest_run", "py_run_ruff", "dev_ruff_format_check", "dev_mypy_typecheck", "dev_uv_version_check"],
    ["dev_node_npm_version", "dev_npm_list_top_level", "dev_npm_audit_check", "pkg_npm_install", "polyglot_node_outdated_packages", "pkg_winget_upgrade_list"],
    ["dev_cargo_test_rust", "dev_cargo_clippy_lint", "dev_cargo_check_rust", "dev_rust_toolchain_version", "polyglot_compile_rust", "dev_go_test_all", "dev_go_vet_static", "dev_go_mod_tidy", "dev_go_version_check", "polyglot_build_golang", "dev_cmake_version", "dev_java_version_check", "dev_dotnet_sdks_list"],
]

CHATTER_NEGATIVES: list[str] = [
    "please write a poem about the ocean",
    "tell me a joke about programmers",
    "explain how docker system prune works",
    "what does git reset hard do",
    "how do i write a binary tree in python",
    "why is the sky blue",
    "summarize what happened in yesterday's meeting",
    "write a recursive fibonacci function",
    "do not delete any docker containers or images",
    "show processes using port 8080 without killing them",
    "kill process if cpu goes over 90 percent",
    "delete branch",
    "create directory logs",
    "delete log files older than 7 days",
    "remove dangling docker images only",
    "what is kubernetes ingress",
    "explain the difference between tcp and udp",
    "hello good morning how are you",
    "purple elephant dancing on keyboard",
    "marble penguin velvet pancake",
]


def _fill_slots(text: str, params: dict[str, list[str]], rng: random.Random) -> str:
    out = text
    for key, vals in params.items():
        if f"{{{key}}}" in out and vals:
            out = out.replace(f"{{{key}}}", str(rng.choice(vals)))
    return " ".join(out.split())


def _augment_english(text: str, rng: random.Random, noisy: bool = True) -> str:
    s = text.strip()
    if noisy:
        for src, dst in rng.sample(CASUAL_REPLACEMENTS, k=min(3, len(CASUAL_REPLACEMENTS))):
            if src in s.lower() and rng.random() < 0.45:
                s = re.sub(re.escape(src), dst, s, count=1, flags=re.I)
        if rng.random() < 0.45:
            s = rng.choice(POLITE_PREFIXES) + s
        if rng.random() < 0.25:
            words = s.split()
            for idx, w in enumerate(words):
                low = w.lower()
                if low in COMMON_TYPOS and rng.random() < 0.45:
                    words[idx] = COMMON_TYPOS[low]
                    break
            s = " ".join(words)
    return " ".join(s.split())


def build_dataset(seed: int = 20261127) -> dict:
    rng = random.Random(seed)
    raw_catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    by_id = {entry["action_id"]: entry for entry in raw_catalog}

    # Build sibling hard-negative map
    sibling_map: dict[str, list[str]] = {aid: [] for aid in by_id}
    for group in SIBLING_GROUPS:
        valid = [aid for aid in group if aid in by_id]
        for aid in valid:
            sibling_map[aid].extend([other for other in valid if other != aid])

    # Catalog representation for BGE eval inside Kaggle
    bge_catalog = []
    for entry in raw_catalog:
        bge_catalog.append({
            "id": entry["action_id"],
            "category": entry["category"],
            "prototypes": list(dict.fromkeys([entry["canonical_nl"]] + list(entry.get("nl_templates", [])))),
        })

    # 60 curated unseen held-out English test queries across all 5 ecosystems & v2 categories
    held_out_eval = [
        {"query": "show mine device ip address", "intent": "net_local_ip_address"},
        {"query": "what is my internal wifi ip", "intent": "net_local_ip_address"},
        {"query": "what is my external internet ip", "intent": "net_get_public_ip"},
        {"query": "chk my public ip addres", "intent": "net_get_public_ip"},
        {"query": "show my default router gateway ip", "intent": "net_default_gateway_only"},
        {"query": "what dns server ips am i using", "intent": "net_dns_servers_configured"},
        {"query": "show mac hardware address of my network interfaces", "intent": "net_adapters_mac_addresses"},
        {"query": "check ssl tls certificate expiry for github.com", "intent": "net_tls_cert_expiry"},
        {"query": "list nearby wifi access points", "intent": "net_wifi_scan_nearby"},
        {"query": "show my local ssh public key files", "intent": "net_ssh_public_keys_list"},
        {"query": "show open udp sockets on this computer", "intent": "net_listening_udp_ports"},
        {"query": "test https port 443 connectivity to github.com", "intent": "net_test_https_443_domain"},
        {"query": "whats eating my memory", "intent": "proc_top_memory"},
        {"query": "which apps are consuming most cpu", "intent": "proc_top_cpu"},
        {"query": "how many processes are running right now", "intent": "proc_count_running"},
        {"query": "show process tree with parent process ids", "intent": "proc_tree_hierarchy"},
        {"query": "how much laptop battery charge left", "intent": "sys_battery_status"},
        {"query": "which graphics card gpu is installed", "intent": "sys_gpu_info"},
        {"query": "show attached hard drives and partitions", "intent": "sys_list_block_disks"},
        {"query": "when was my computer last booted", "intent": "sys_last_boot_time"},
        {"query": "list connected usb peripherals", "intent": "sys_usb_devices_list"},
        {"query": "check monitor screen resolution and refresh rate", "intent": "sys_display_resolution"},
        {"query": "is my firewall turned on", "intent": "sys_firewall_status_readonly"},
        {"query": "show windows defender or gatekeeper protection status", "intent": "sys_security_protection_status"},
        {"query": "who is currently signed into this computer", "intent": "sys_logged_in_sessions"},
        {"query": "open current directory in file explorer or finder", "intent": "sys_open_cwd_gui"},
        {"query": "how much disk space is remaining on drives", "intent": "sys_free_disk_space"},
        {"query": "how much free ram is available right now", "intent": "sys_memory_usage"},
        {"query": "show all open ports currently listening", "intent": "sysadmin_ss_listening_ports"},
        {"query": "who is using port 8080", "intent": "proc_find_port"},
        {"query": "kill process running on port 3000", "intent": "proc_kill_port"},
        {"query": "check status of service docker", "intent": "sysadmin_service_status_one"},
        {"query": "search for text TODO across files", "intent": "fs_search_text_in_files"},
        {"query": "find files bigger than 50MB", "intent": "fs_find_files_larger_than"},
        {"query": "show directory tree of this project", "intent": "fs_tree_structure"},
        {"query": "show first 20 lines of README.md", "intent": "fs_head_first_20_lines"},
        {"query": "count lines inside app.py", "intent": "fs_count_lines_in_file"},
        {"query": "show hidden dotfiles in current directory", "intent": "fs_list_hidden_dotfiles"},
        {"query": "list only subfolders in current folder", "intent": "fs_list_subdirs_only"},
        {"query": "what are the 15 largest files here", "intent": "fs_list_largest_15_files"},
        {"query": "compute md5 hash checksum of installer.exe", "intent": "fs_md5_checksum_file"},
        {"query": "pretty print and check json in package.json", "intent": "fs_pretty_print_json"},
        {"query": "find files modified in past hour", "intent": "fs_modified_last_1h"},
        {"query": "check git working directory status", "intent": "git_status_short"},
        {"query": "what git branch am i currently on", "intent": "git_current_branch_name"},
        {"query": "show diff summary stat of git changes", "intent": "git_diff_stat_summary"},
        {"query": "undo last commit keeping my changes staged", "intent": "git_undo_last_commit_keep_staged"},
        {"query": "rank git authors by commit count", "intent": "git_shortlog_contributors"},
        {"query": "show all open pull requests on github", "intent": "gh_pr_list"},
        {"query": "show my open github pull requests authored by me", "intent": "gh_pr_list_mine"},
        {"query": "view failed ci logs from latest github actions run", "intent": "gh_run_view_failed_logs"},
        {"query": "check github actions build run history", "intent": "gh_run_list"},
        {"query": "check open github issues in repo", "intent": "gh_issue_list"},
        {"query": "list my github repositories", "intent": "gh_repo_list"},
        {"query": "show active docker containers", "intent": "docker_list_running_containers"},
        {"query": "how much disk space is docker using", "intent": "docker_system_disk_usage"},
        {"query": "show kubernetes cluster nodes", "intent": "k8s_get_nodes"},
        {"query": "list all kubernetes namespaces", "intent": "k8s_get_namespaces"},
        {"query": "run python tests with pytest", "intent": "py_run_pytest"},
        {"query": "run cargo test suite for rust crate", "intent": "dev_cargo_test_rust"},
    ]
    valid_held_out = [row for row in held_out_eval if row["intent"] in by_id]
    if len(valid_held_out) != len(held_out_eval):
        missing = [r["intent"] for r in held_out_eval if r["intent"] not in by_id]
        raise ValueError(f"Invalid held_out_eval intents: {missing}")

    # Partition chatter negatives strictly into disjoint train vs held-out eval sets
    chatter_shuffled = list(CHATTER_NEGATIVES)
    rng.shuffle(chatter_shuffled)
    split_idx = max(1, int(len(chatter_shuffled) * 0.7))
    train_chatter = chatter_shuffled[:split_idx]
    eval_chatter = chatter_shuffled[split_idx:]
    if not eval_chatter:
        raise ValueError("eval_chatter split must be non-empty")

    def _norm(text: str) -> str:
        return " ".join(text.lower().split())

    eval_forbidden_texts = {_norm(r["query"]) for r in valid_held_out} | {_norm(c) for c in eval_chatter}

    # Per-action positive pool (strictly excluding any held-out eval text)
    positives_by_id: dict[str, list[str]] = {}
    for entry in raw_catalog:
        aid = entry["action_id"]
        params = entry.get("parameters", {})
        pool = [entry["canonical_nl"]] + list(entry.get("nl_templates", []))
        augmented = list(pool)
        for p in pool:
            augmented.append(_fill_slots(p, params, rng))
            for _ in range(4):
                augmented.append(_augment_english(_fill_slots(p, params, rng), rng, noisy=True))
        filtered = [x for x in dict.fromkeys(augmented) if x and _norm(x) not in eval_forbidden_texts]
        positives_by_id[aid] = filtered or [entry["canonical_nl"]]

    all_ids = list(by_id.keys())
    triplets: list[dict[str, str]] = []
    cosine_pairs: list[dict] = []

    for entry in raw_catalog:
        aid = entry["action_id"]
        pos_list = positives_by_id[aid]
        canon = _fill_slots(entry["canonical_nl"], entry.get("parameters", {}), rng)
        if _norm(canon) in eval_forbidden_texts:
            canon = pos_list[0]
        siblings = sibling_map.get(aid, [])
        same_cat = [o for o in all_ids if o != aid and by_id[o]["category"] == entry["category"]]
        other_cats = [o for o in all_ids if o != aid and by_id[o]["category"] != entry["category"]]

        # 90 high-signal triplets per action (~28,260 total across 314 actions + 1,200 NLI replay)
        for _ in range(90):
            anchor = rng.choice(pos_list)
            positive = rng.choice(pos_list)
            if siblings and rng.random() < 0.70:
                neg_id = rng.choice(siblings)
            elif same_cat and rng.random() < 0.65:
                neg_id = rng.choice(same_cat)
            else:
                neg_id = rng.choice(other_cats)
            negative = rng.choice(positives_by_id[neg_id])
            if anchor != positive and neg_id != aid:
                triplets.append({"anchor": anchor, "positive": positive, "negative": negative, "intent": aid})

        # Calibrated cosine similarity pairs (36 per action -> ~11,304 pairs)
        for _ in range(16):
            cosine_pairs.append({"s1": canon, "s2": rng.choice(pos_list), "score": 0.96})
        for _ in range(14):
            neg_pool = siblings or same_cat or other_cats
            neg_id = rng.choice(neg_pool)
            cosine_pairs.append({"s1": canon, "s2": rng.choice(positives_by_id[neg_id]), "score": 0.12})
        for _ in range(6):
            cosine_pairs.append({"s1": canon, "s2": rng.choice(train_chatter), "score": 0.0})

    rng.shuffle(triplets)
    rng.shuffle(cosine_pairs)

    # Zero-leakage invariant check between training data and held-out eval sets
    train_texts = (
        {_norm(t["anchor"]) for t in triplets}
        | {_norm(t["positive"]) for t in triplets}
        | {_norm(t["negative"]) for t in triplets}
        | {_norm(p["s1"]) for p in cosine_pairs}
        | {_norm(p["s2"]) for p in cosine_pairs}
    )
    leaked = train_texts & eval_forbidden_texts
    if leaked:
        raise AssertionError(f"BGE train/eval leakage detected ({len(leaked)} overlapping queries): {sorted(leaked)[:5]}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "catalog.json").write_text(json.dumps(bge_catalog, indent=2, ensure_ascii=False), encoding="utf-8")
    with (OUT_DIR / "train_triplets.jsonl").open("w", encoding="utf-8") as f:
        for row in triplets:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    with (OUT_DIR / "cosine_pairs.jsonl").open("w", encoding="utf-8") as f:
        for row in cosine_pairs:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    (OUT_DIR / "eval_cases.json").write_text(
        json.dumps({"intent_eval": valid_held_out, "chatter_negatives": eval_chatter}, indent=2),
        encoding="utf-8",
    )
    (OUT_DIR / "dataset-metadata.json").write_text(
        json.dumps(
            {
                "title": "neuroshell-bge-english-v1",
                "id": "abneeshsingh/neuroshell-bge-english-v1",
                "licenses": [{"name": "apache-2.0"}],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    stats = {
        "actions": len(bge_catalog),
        "triplets": len(triplets),
        "cosine_pairs": len(cosine_pairs),
        "held_out_eval": len(valid_held_out),
        "out_dir": str(OUT_DIR),
    }
    print(json.dumps(stats, indent=2))
    return stats


if __name__ == "__main__":
    build_dataset()
