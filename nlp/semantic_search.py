"""Transactional local embedding search over command history."""
import threading
import time
from dataclasses import dataclass

import numpy as np

try:
    from sentence_transformers import SentenceTransformer
    HAS_SENTENCE_TRANSFORMERS = True
except Exception:
    SentenceTransformer = None  # type: ignore[assignment,misc]
    HAS_SENTENCE_TRANSFORMERS = False


@dataclass
class SearchResult:
    command: str
    similarity: float
    context: str = ''
    timestamp: float = 0


class SemanticSearch:
    def __init__(self, model_name: str = 'all-MiniLM-L6-v2', *, allow_download: bool = False):
        self._model_name = model_name
        self._allow_download = allow_download
        self._model: SentenceTransformer | None = None
        self._embeddings: np.ndarray | None = None
        self._commands: list[dict] = []
        self._loaded = False
        self._lock = threading.RLock()
        self._last_error = ''

    def initialize(self) -> bool:
        if not HAS_SENTENCE_TRANSFORMERS:
            return False
        with self._lock:
            try:
                self._model = SentenceTransformer(self._model_name, local_files_only=not self._allow_download)
                self._loaded = True
                self._last_error = ''
                return True
            except Exception as exc:
                self._last_error = str(exc)
                return False

    @property
    def is_available(self) -> bool:
        return self._loaded and self._model is not None

    @staticmethod
    def _text(entry: dict) -> str:
        command = entry.get('command', '')
        context = entry.get('context', '')
        return f'{command} ({context})' if context else command

    def _encode(self, texts: list[str]) -> np.ndarray:
        if self._model is None:
            raise RuntimeError('Embedding model unavailable')
        result = np.asarray(self._model.encode(texts, show_progress_bar=False, normalize_embeddings=True), dtype=np.float32)
        if result.ndim != 2 or result.shape[0] != len(texts) or not np.isfinite(result).all():
            raise ValueError('Embedding shape or values are invalid')
        norms = np.linalg.norm(result, axis=1, keepdims=True)
        if np.any(norms < 1e-9):
            raise ValueError('Embedding must be nonzero')
        return result / norms

    def index_commands(self, commands: list[dict]):
        with self._lock:
            if not commands:
                self._commands, self._embeddings = [], None
                return
            if not self.is_available:
                return
            try:
                entries = [dict(entry) for entry in commands]
                embeddings = self._encode([self._text(entry) for entry in entries])
                self._commands, self._embeddings = entries, embeddings
                self._last_error = ''
            except Exception as exc:
                self._last_error = str(exc)

    def add_command(self, command: str, context: str = '', timestamp: float = 0):
        with self._lock:
            if not self.is_available:
                return
            entry = {'command':command, 'context':context, 'timestamp':timestamp or time.time()}
            try:
                vector = self._encode([self._text(entry)])
                embeddings = np.vstack([self._embeddings, vector]) if self._embeddings is not None else vector
                self._commands, self._embeddings = [*self._commands, entry], embeddings
                self._last_error = ''
            except Exception as exc:
                self._last_error = str(exc)

    def search(self, query: str, top_k: int = 5, min_similarity: float = .3) -> list[SearchResult]:
        with self._lock:
            if not self.is_available or self._embeddings is None or not self._commands or top_k <= 0:
                return []
            try:
                vector = self._encode([query])
                scores = (self._embeddings @ vector.T).flatten()
                results = []
                for index in np.argsort(scores)[::-1][:top_k]:
                    score = float(scores[index])
                    if score < min_similarity:
                        break
                    entry = self._commands[index]
                    results.append(SearchResult(entry['command'], round(score,3),
                        entry.get('context',''), entry.get('timestamp',0)))
                return results
            except Exception as exc:
                self._last_error = str(exc)
                return []

    def find_similar(self, command: str, top_k: int = 3) -> list[SearchResult]:
        return self.search(command, top_k=top_k, min_similarity=.5)

    def get_stats(self) -> dict:
        with self._lock:
            return {'model_loaded':self.is_available, 'model_name':self._model_name,
                    'indexed_commands':len(self._commands),
                    'embedding_dim':self._embeddings.shape[1] if self._embeddings is not None else 0,
                    'last_error':self._last_error}
