"""Compatibility entry point: download into staging and validate before activation."""
from scripts.train.kaggle_trainer import KaggleTrainer


def stream_download():
    if not KaggleTrainer.pull_model():
        raise RuntimeError("Model download or validation failed")


if __name__ == "__main__":
    stream_download()
