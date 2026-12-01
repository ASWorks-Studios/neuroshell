"""Compatibility marker for retired cloud audio transcription."""


class WhisperBridge:
    def __init__(self, api_key: str | None = None):
        pass

    async def transcribe_audio(self, wav_path: str) -> str:
        raise RuntimeError("Cloud voice transcription is retired. Use typed local commands.")
