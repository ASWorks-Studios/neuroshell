"""Deterministic data contracts shared by local preparation and Kaggle training."""
import hashlib
import json
from collections import defaultdict


def split_records(records, catalog, seed=42):
    """Hold out entire paraphrase templates, keeping augmented variants together.

    Legacy rows without template provenance are rejected: a random row split
    would leak nearly identical synthetic text between training and validation.
    """
    actions = {r['action_id']: r for r in catalog}
    groups = defaultdict(list)
    seen = {}
    for row in records:
        action = actions.get(row.get('action_id'))
        query = str(row.get('query', '')).strip()
        template = row.get('template_id')
        if not action or not query or not template:
            raise ValueError('Every training row needs query, action_id, and template_id; regenerate legacy data')
        key = ' '.join(query.casefold().split())
        label = action['default_cmd']
        if key in seen:
            if seen[key] != label:
                raise ValueError(f'Conflicting labels for query: {query}')
            continue
        seen[key] = label
        groups[(label, template)].append(row)
    by_action = defaultdict(list)
    for group in groups:
        by_action[group[0]].append(group)
    train, validation = [], []
    for action_id, keys in sorted(by_action.items()):
        if len(keys) < 2:
            raise ValueError(f'{action_id} needs at least two distinct query templates')
        keys.sort(key=lambda key: hashlib.sha256(f'{seed}:{key}'.encode()).hexdigest())
        holdout = max(1, round(len(keys) * .2))
        for i, key in enumerate(keys):
            (validation if i < holdout else train).extend(groups[key])
    if not train or not validation:
        raise ValueError('Empty training or validation split')
    return train, validation


def read_jsonl(path):
    with path.open(encoding='utf-8') as stream:
        return [json.loads(line) for line in stream if line.strip()]
