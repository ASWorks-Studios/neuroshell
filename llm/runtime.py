"""Stable LLM facade with immutable client snapshots during reconfiguration."""
from __future__ import annotations

import copy
import weakref

from llm.client import LLMClient


def _close_transports(*transports):
    for transport in transports:
        if transport is not None:
            try:
                transport.close()
            except Exception:
                pass


class LLMRuntime:
    """Existing components retain this facade while new calls select a new client.

    A bound method keeps its client alive until an in-flight call finishes.
    Retired transports close when that last reference goes away.
    """

    __slots__ = ('_factory', '_current')

    def __init__(self, config, *, client_factory=LLMClient):
        self._factory = client_factory
        self._current = self.prepare(config)

    def prepare(self, config):
        client = self._factory(copy.deepcopy(config))
        client._runtime_finalizer = weakref.finalize(client, _close_transports,
                         getattr(client, '_transport', None))
        return client

    def publish(self, client):
        self._current = client

    def __getattr__(self, name):
        if self._current is None:
            raise RuntimeError('Provider runtime is closed')
        return getattr(self._current, name)

    @staticmethod
    def discard(client):
        client._runtime_finalizer()

    def close(self):
        # Outstanding bound calls retain their client until they finish.
        self._current = None
